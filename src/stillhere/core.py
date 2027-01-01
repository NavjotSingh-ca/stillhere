"""The record of a folder, and the comparison against it.

The record is a plain text file so that it can be read without this program:
one line per file, "sha256  size  mtime_ns  path", tab separated.
"""

import contextlib
import hashlib
import os
import re
import shutil
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import recovery
from .formats import KEEPSAKES, picture_print, problem

RECORD = ".stillhere.tsv"
ASIDE = ".stillhere-damaged"
OLD = ".stillhere-old"  # in a backup: earlier versions of files that were edited
WORK = ".stillhere-work"  # where a file is put together before it is trusted
# Files that operating systems rewrite on their own. Nobody keeps them on purpose.
SKIP_FILES = {".ds_store", "thumbs.db", "desktop.ini", ".localized"}
SKIP_FOLDERS = {
    ASIDE, OLD, WORK, recovery.FOLDER, "$RECYCLE.BIN", "System Volume Information", ".Trashes",
    ".Spotlight-V100", ".fseventsd", ".TemporaryItems", "lost+found",
}
PART = ".stillhere-part"
# An Apple Photos library is a folder. Only these parts of it hold what people put in; the
# rest is remade by the program all the time. The same goes for Lightroom's previews.
LIBRARIES, ORIGINALS = (".photoslibrary", ".photolibrary"), {"originals", "Masters"}
REMADE = ".lrdata"
PICTURE = "# picture\t"
# macOS puts the first next to every file on a disk that is not its own kind. Office and
# LibreOffice make the others while a document is open.
PASSING = ("._", "~$", ".~lock.")
BACKUP_OF = ".stillhere-backup-of.txt"  # in a backup: which folder it belongs to
HEADER = "# stillhere 1: sha256, size in bytes, modified (ns since 1970), path\n"


END = "# end "
SHA = re.compile("[0-9a-f]{64}")


def _seal(body):
    return hashlib.sha256(body.encode("utf-8", "surrogateescape")).hexdigest()


class RecordError(Exception):
    pass


class NoRecord(RecordError):
    pass


class DamagedRecord(RecordError):
    pass


@dataclass(frozen=True)
class Entry:
    sha256: str
    size: int
    mtime_ns: int
    picture: str = ""  # for JPEGs: the fingerprint of the picture without its tags


@dataclass
class Report:
    damaged: dict = field(default_factory=dict)  # path -> reason
    missing: list = field(default_factory=list)
    unreadable: dict = field(default_factory=dict)  # path -> reason
    new: list = field(default_factory=list)
    edited: list = field(default_factory=list)
    changed: list = field(default_factory=list)  # photos, video, sound; and what is in `shorter`
    shorter: list = field(default_factory=list)  # documents that lost more than half
    tagged: list = field(default_factory=list)  # photos with other tags but the same picture
    online: list = field(default_factory=list)  # kept by a cloud service, not on this disk
    moved: list = field(default_factory=list)  # (old, new)
    unchanged: int = 0
    unsaved: str = ""  # why the record could not be written
    record: dict = field(default_factory=dict, repr=False)  # as it is after this check

    @property
    def bad(self):
        return bool(self.damaged or self.changed or self.missing or self.unreadable)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def online_only(stat):
    """Is this only the name of a file that OneDrive or iCloud keeps elsewhere?

    Reading it would download it, and a whole collection may not even fit on the disk.
    """
    windows = getattr(stat, "st_file_attributes", 0)
    return bool(windows & 0x441000 or getattr(stat, "st_flags", 0) & 0x40000000)


def _remade(name):
    """Does a program remake this file by itself, so that nobody needs to keep it?"""
    *folders, last = name.split("/")
    if last.startswith(PASSING):
        return True
    for number, folder in enumerate(folders):
        if folder.endswith(REMADE):
            return True
        if folder.endswith(LIBRARIES):
            return folders[number + 1 : number + 2] not in [[part] for part in ORIGINALS]
    return False


def walk(root, on_error):
    """Yield the relative path of every ordinary file. Links are not followed."""
    for folder, dirs, files in os.walk(root, onerror=on_error):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_FOLDERS and not d.endswith(REMADE))
        if folder.endswith(LIBRARIES):
            dirs[:], files = [d for d in dirs if d in ORIGINALS], []
        for name in sorted(files):
            if name.startswith((RECORD, BACKUP_OF)) or name.endswith(PART):
                continue
            if name.lower() in SKIP_FILES or name.startswith(PASSING):
                continue
            path = Path(folder, name)
            try:
                if path.is_symlink() or not path.is_file():
                    continue
            except OSError:
                pass  # a failing disk: pass it on, so it is reported as unreadable
            yield path.relative_to(root).as_posix()


def _escape(name):
    return name.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def _unescape(text):
    out, chars = [], iter(text)
    for c in chars:
        if c == "\\":
            c = next(chars, "")
            c = {"t": "\t", "n": "\n", "r": "\r"}.get(c, c)
        out.append(c)
    return "".join(out)


def load(root):
    path = Path(root, RECORD)
    if path.exists():
        return _parse(path)
    if Path(root, RECORD + ".old").exists():  # starting afresh would hide what broke since
        raise DamagedRecord(f"the record {path} is gone, but the one from before is there")
    return {}


def restore_record(root):
    """Get going again after the record itself is damaged or gone.

    The damaged one is set aside, not deleted. Returns "earlier" if the record
    from before the last change could be used, "fresh" if there was none, and
    None if nothing was wrong.
    """
    path = Path(root, RECORD)
    try:
        load(root)
        return None
    except DamagedRecord:
        pass
    before = Path(root, RECORD + ".old")
    try:
        usable = before.exists() and _parse(before) is not None
    except DamagedRecord:
        usable = False
    aside, number = Path(root, RECORD + ".damaged"), 1
    while aside.exists():
        number += 1
        aside = Path(root, f"{RECORD}.damaged.{number}")
    if path.exists():
        os.replace(path, aside)
    if not usable and before.exists():
        os.replace(before, Path(root, aside.name.replace(".damaged", ".old.damaged")))
    if usable:
        shutil.copyfile(before, path)
    return "earlier" if usable else "fresh"


def _parse(path):
    record, pictures = {}, {}
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    body, mark, seal = text.rpartition(END)
    if not mark or seal.strip() != _seal(body):
        raise DamagedRecord(f"the record {path} is damaged or was edited by hand")
    for number, line in enumerate(body.split("\n"), 1):
        if line.startswith(PICTURE):
            _, picture, name = line.split("\t", 2)
            pictures[_unescape(name)] = picture
        if not line or line.startswith("#"):
            continue
        try:
            sha, size, mtime, name = line.split("\t", 3)
            name = _unescape(name)
            if name.startswith("/") or ".." in name.split("/") or not SHA.fullmatch(sha):
                raise ValueError  # a record must not point outside its folder
            record[name] = Entry(sha, int(size), int(mtime))
        except ValueError:
            raise DamagedRecord(f"line {number} of {path} is damaged") from None
    for name in pictures.keys() & record.keys():
        record[name] = replace(record[name], picture=pictures[name])
    return record


def save(root, record):
    """Write the record in one step, keeping the previous one as .old."""
    path = Path(root, RECORD)
    temp = Path(root, RECORD + ".new")
    body = HEADER + "".join(
        f"{e.sha256}\t{e.size}\t{e.mtime_ns}\t{_escape(name)}\n"
        for name, e in sorted(record.items())
    )
    # Versions before 0.4 skip these lines, as they do every line that starts with "#".
    body += "".join(
        f"{PICTURE}{e.picture}\t{_escape(name)}\n"
        for name, e in sorted(record.items())
        if e.picture
    )
    text = f"{body}{END}{_seal(body)}\n"
    # Writing the same record again would replace .old, the one way back.
    if path.exists() and path.read_bytes() == text.encode("utf-8", "surrogateescape"):
        return
    with open(temp, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        shutil.copyfile(path, Path(root, RECORD + ".old"))
    os.replace(temp, path)


def check(root, write=True, progress=None):
    """Compare `root` with its record.

    A file is damaged when its bytes changed but its size and date did not, when
    it became empty, or when it changed (or is new) and fails its own format's
    check. A photo, video or sound file that changed in any other way is reported
    as changed, unless only its tags are different. In all these cases, and when a
    file is missing, the record keeps the good fingerprint, so the file can be
    repaired and is reported again until it is repaired or accepted. The same goes
    for a document that lost more than half of its length.

    If this is stopped by an exception from `progress`, new files that were looked at
    are recorded, so that a first look at many files need not start over.
    """
    root = Path(root)
    old = load(root)
    report, record, seen = Report(), dict(old), set()

    def walk_error(error):
        name = Path(error.filename).relative_to(root).as_posix()
        report.unreadable[name] = error.strerror

    for name in walk(root, walk_error):
        seen.add(name)
        if progress:
            try:
                progress(len(seen))
            except BaseException:
                if write and report.new:
                    with contextlib.suppress(OSError):
                        save(root, {**old, **{n: record[n] for n in report.new}})
                raise
        before = old.get(name)
        path = root / name
        try:
            stat = path.stat()
            if online_only(stat):
                report.online.append(name)
                continue
            now = Entry(digest(path), stat.st_size, stat.st_mtime_ns)
        except OSError as error:
            report.unreadable[name] = error.strerror
            continue
        if before and before.sha256 == now.sha256:
            report.unchanged += 1
            record[name] = replace(now, picture=before.picture or _picture_of(path))
        elif before and (before.size, before.mtime_ns) == (now.size, now.mtime_ns):
            report.damaged[name] = "its contents changed, but its size and date did not"
        elif before and before.size and not now.size:
            report.damaged[name] = "is now empty"
        elif reason := problem(path):
            report.damaged[name] = reason
        else:
            now = replace(now, picture=_picture_of(path))
            if before and before.picture and before.picture == now.picture:
                report.tagged.append(name)
            elif before and path.suffix.lower() in KEEPSAKES:
                report.changed.append(name)
                continue
            elif before and before.size >= 1000 and now.size * 2 < before.size:
                report.changed.append(name)
                report.shorter.append(name)
                continue
            else:
                (report.edited if before else report.new).append(name)
            record[name] = now

    # A folder that could not be opened hides files; they are not "missing".
    hidden = tuple(f"{u}/" for u in report.unreadable)
    gone = [n for n in old if n not in seen and not n.startswith(hidden)]
    for name in [n for n in gone if _remade(n)]:  # recorded by a version that did not know
        gone.remove(name)
        del record[name]
    arrived = {}
    for name in report.new:
        arrived.setdefault(record[name].sha256, []).append(name)
    for name in gone:
        matches = arrived.get(old[name].sha256)
        if matches:
            target = matches.pop(0)
            report.moved.append((name, target))
            report.new.remove(target)
            del record[name]
        else:
            report.missing.append(name)

    report.record = record
    if write:
        try:
            save(root, record)
        except OSError as error:  # a locked card or a DVD: still say what was found
            report.unsaved = error.strerror or str(error)
    return report


def _picture_of(path):
    try:
        return picture_print(path) or ""
    except OSError:
        return ""


def accept(root, names):
    """Record the named files as they are now: the way to say "I meant that".

    A name that no longer exists is removed from the record. Returns the names
    that are neither a file nor in the record.
    """
    root = Path(root)
    record, unknown = load(root), []
    expanded = []
    for given in names:
        name = _inside(root, given, record)
        if name is None:
            unknown.append(str(given))
            continue
        path = root / name
        if path.is_dir() or (name not in record and not path.exists()):
            # A folder stands for everything in it, recorded or present now.
            prefix = "" if name == "." else f"{name}/"
            found = {n for n in record if n.startswith(prefix)}
            if path.is_dir():
                found |= {prefix + n for n in walk(path, lambda error: None)}
            if found:
                expanded += sorted(found)
                continue
        expanded.append(name)
    for name in expanded:
        path = root / name
        if path.is_file() and not path.is_symlink():
            stat = path.stat()
            record[name] = Entry(digest(path), stat.st_size, stat.st_mtime_ns, _picture_of(path))
        elif record.pop(name, None) is None:
            unknown.append(name)
    save(root, record)
    return unknown


def _inside(root, given, record):
    """Turn what a person typed into a name relative to `root`, or None.

    Accepts a name as 'check' prints it, a full path, or a path from where the
    person is standing. Nothing outside the folder gets through.
    """
    given = Path(given)
    top = root.resolve()
    if not given.is_absolute():
        plain = given.as_posix()
        if plain in record:
            return plain
        # "photos/cat.jpg", typed from the folder above "photos".
        if not os.path.lexists(root / given) and os.path.lexists(given):
            given = given.absolute()
    full = given if given.is_absolute() else top / given
    # Resolve the folders but not a final link, then check it is still inside.
    full = Path(os.path.normpath(full))
    full = full.parent.resolve() / full.name if full != top else full
    if not full.is_relative_to(top):
        return None
    return full.relative_to(top).as_posix()


def _holds(path, sha256):
    try:
        return path.is_file() and digest(path) == sha256
    except OSError:  # the copy may be on a failing disk
        return False


def _refuse_self(root, copy):
    """A folder is not a backup of itself, nor is a folder inside it."""
    top = root.resolve()
    if any(os.path.samefile(p, top) for p in [copy, *copy.resolve().parents]):
        raise RecordError(
            "the backup you chose is the folder itself, or inside it. Choose the "
            "copy you keep somewhere else"
        )


def verify(root, copy, progress=None):
    """Compare a copy with the record of `root`, writing nothing.

    Returns (matching count, different, missing, not compared). The last are files that
    are new or were edited since the last check, so that the record does not know them.
    """
    root, copy = Path(root), Path(copy)
    _refuse_self(root, copy)
    record = load(root)
    if not record:
        raise NoRecord(f"{root} has no record yet")
    matching, different, missing, edited = 0, [], [], []
    # An accented name can be stored two ways, and copying between systems (a Mac
    # and a USB disk, say) can switch from one to the other.
    spellings = None
    for number, (name, entry) in enumerate(sorted(record.items()), 1):
        if progress:
            progress(number)
        if _edited_since(root / name, entry):
            edited.append(name)
            continue
        path = copy / name
        if not path.is_file() and not name.isascii():
            if spellings is None:
                spellings = {
                    unicodedata.normalize("NFC", n): n for n in walk(copy, lambda error: None)
                }
            path = copy / spellings.get(unicodedata.normalize("NFC", name), name)
        if _holds(path, entry.sha256):
            matching += 1
        elif path.is_file():
            different.append(name)
        else:
            missing.append(name)
    unrecorded = [n for n in walk(root, lambda error: None) if n not in record]
    return matching, different, missing, sorted(edited + unrecorded)


def _edited_since(path, entry):
    try:
        stat = path.stat()
        if (stat.st_size, stat.st_mtime_ns) == (entry.size, entry.mtime_ns) or online_only(stat):
            return False
        return digest(path) != entry.sha256
    except OSError:  # gone or unreadable: then the copy is all there is, and it is compared
        return False


def protect(root, percent=10, progress=None, upkeep=True):
    """Make repair data for every recorded file that is still as recorded.

    Repair data is itself read through, and made again from the healthy file if it
    is missing, spoiled or of another strength. With `upkeep`, data that nothing
    refers to any more is also removed; the automatic step after a check never
    takes anything away.

    Returns (newly protected, already protected, names that could not be).
    """
    root = Path(root)
    record = load(root)
    if not record:
        raise NoRecord(f"{root} has no record yet")
    (root / recovery.FOLDER).mkdir(exist_ok=True)
    (root / recovery.FOLDER / "percent").write_text(f"{percent}\n", encoding="ascii")
    made, had, failed = 0, 0, []
    for number, (name, entry) in enumerate(sorted(record.items()), 1):
        if progress:
            progress(number)
        target = recovery.where(root, entry.sha256)
        if not entry.size or recovery.sound(target, entry.size, percent):
            had += 1
            continue
        try:
            if online_only((root / name).stat()):
                continue
            if recovery.make(root / name, target, entry.sha256, entry.size, percent):
                made += 1
            else:
                failed.append(name)
        except OSError as error:  # a full disk, most likely
            failed.append(f"{name} ({error.strerror})")
        except MemoryError:
            failed.append(f"{name} (not enough memory)")
    if upkeep:
        _drop_unused(root, record)
    return made, had, failed


def _drop_unused(root, record):
    """Remove repair data that neither the record nor the one before it mentions."""
    wanted = {entry.sha256 for entry in record.values()}
    try:
        before = Path(root, RECORD + ".old").read_text(encoding="utf-8", errors="replace")
        wanted |= set(SHA.findall(before))
    except FileNotFoundError:
        pass
    except OSError:
        return  # cannot tell what is still needed, so keep everything
    for old in (root / recovery.FOLDER).glob("*.rs"):
        if old.stem not in wanted:
            old.unlink()


def protection(root):
    """The percentage this folder is protected with, or None if it is not."""
    try:
        text = Path(root, recovery.FOLDER, "percent").read_text(encoding="ascii")
        return min(100, max(1, int(text)))
    except (OSError, ValueError):
        return None


def checksums(root):
    """The record in the form that `sha256sum -c` reads, for use without stillhere."""
    for name, entry in sorted(load(root).items()):
        safe = name.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
        yield f"{chr(92) if safe != name else ''}{entry.sha256}  {safe}"


def _move_aside(root, name):
    """Move whatever is at `name` into the folder for damaged files, over nothing."""
    number = 1
    while True:
        base = root / ASIDE if number == 1 else root / ASIDE / str(number)
        aside = base / name
        blocked = any(p.is_file() for p in aside.parents if p.is_relative_to(root))
        if not blocked and not os.path.lexists(aside):
            break
        number += 1
    aside.parent.mkdir(parents=True, exist_ok=True)
    os.replace(root / name, aside)


def _put_back(root, name, source, want):
    target = root / name
    if not target.parent.resolve().is_relative_to(root.resolve()):
        return False  # a link leads out of the folder
    # A file may now sit where one of the folders used to be.
    parts = Path(name).parts
    for depth in range(1, len(parts)):
        above = Path(*parts[:depth])
        if (root / above).is_file():
            _move_aside(root, above)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + PART)
    try:
        shutil.copyfile(source, temp)
        if digest(temp) != want.sha256:
            return False
        keep_private(target if target.is_file() else source, temp)
        if os.path.lexists(target):
            _move_aside(root, name)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    set_date(target, want.mtime_ns)
    return True


def keep_private(before, path):
    """A file that only its owner may open must stay that way."""
    if os.name == "posix":
        with contextlib.suppress(OSError):
            os.chmod(path, before.stat().st_mode & 0o777 | 0o200)


def set_date(path, mtime_ns):
    """The date is good to have, but some disks cannot hold every date (before 1980, say)."""
    with contextlib.suppress(OSError, OverflowError, ValueError):
        os.utime(path, ns=(mtime_ns, mtime_ns))


def repair(
    root, copies=(), include_changed=False, never_good=None, only=None, progress=None
):
    """Restore damaged and missing files, only ever to exactly the recorded bytes.

    An exact copy in any of `copies`, or elsewhere in the folder itself, is used first.
    Failing that, the file is put
    together from repair data (see `protect`) and the good parts of what is left,
    or by majority between three damaged versions. Damaged files are moved aside,
    never deleted.

    `only` limits this to the named files, and then a changed file counts too.

    Returns (restored, not_restored). Files that were already broken when first
    seen have no good version to return to; they are added to `never_good`.
    """
    root = Path(root)
    if copies is None:
        copies = ()
    elif isinstance(copies, (str, os.PathLike)):
        copies = (copies,)
    copies = [Path(c) for c in copies]
    for copy in copies:
        _refuse_self(root, copy)
    record = load(root)
    if not record:
        raise NoRecord(f"{root} has no record yet")
    report = check(root, write=False, progress=progress)
    by_hash = {}
    restored, failed = [], []

    # A file the disk can no longer read is the most important one to bring back.
    wanted = [*report.damaged, *report.missing, *(n for n in report.unreadable if n in record)]
    if include_changed or only is not None:
        wanted += report.changed
    if only is not None:
        chosen = set(only)
        wanted = [name for name in wanted if name in chosen]
    twins = {}  # the same file may be in the folder twice
    for name, entry in report.record.items():
        twins.setdefault(entry.sha256, []).append(name)
    unknown = {}  # not known by that name: perhaps moved first, and damaged then
    for name in [*report.damaged, *report.new]:
        if name not in record:
            unknown.setdefault((root / name).stat().st_size, []).append(root / name)
    lost = [name for name in wanted if name in record]
    helps = copies or protection(root) is not None
    if lost and not helps and not any(len(twins[record[n].sha256]) > 1 for n in lost):
        raise RecordError(
            "there is nothing to repair from. Choose a backup. (Repair data can be "
            "made with 'protect', but only while files are still healthy)"
        )
    for name in wanted:
        want = record.get(name)
        if want is None:
            if never_good is not None:
                never_good.append(name)
            continue
        try:
            others = [root / n for n in twins.get(want.sha256, ()) if n != name]
            source = next((p for p in others if _holds(p, want.sha256)), None)
            if source is None:
                source = _find_copy(copies, name, want, by_hash)
            if source is None:
                # A copy that was moved and damaged may have been recorded under its new name.
                namesakes = [
                    root / n for n, e in report.record.items() if e.size == want.size
                    and n != name and n.rpartition("/")[2] == name.rpartition("/")[2]
                ]
                source = _reconstruct(
                    root, copies, name, want, [*unknown.get(want.size, ()), *namesakes])
            done = source is not None and _put_back(root, name, source, want)
        except OSError:  # one file that cannot be written must not stop the rest
            done = False
        finally:
            shutil.rmtree(root / WORK, ignore_errors=True)
        (restored if done else failed).append(name)
    return restored, failed


def _find_copy(copies, name, want, by_hash):
    """A file in one of the copies holding exactly the recorded bytes, or None."""
    for copy in copies:
        if _holds(copy / name, want.sha256):
            return copy / name
    if not by_hash:  # it may have another name there: list the copies once
        by_hash[None] = []
        # The earlier versions that a backup keeps count too.
        for copy in [*copies, *(c / OLD for c in copies if (c / OLD).is_dir())]:
            for other in walk(copy, lambda error: None):
                try:
                    size = (copy / other).stat().st_size
                except OSError:  # the copy has bad spots of its own
                    continue
                by_hash.setdefault(size, []).append(copy / other)
    return next((p for p in by_hash.get(want.size, []) if _holds(p, want.sha256)), None)


def _reconstruct(root, copies, name, want, others=()):
    """Build the recorded bytes out of damaged pieces. Returns a path, or None."""
    sources = [p for p in [root / name, *(c / name for c in copies), *others] if p.is_file()]
    data = recovery.where(root, want.sha256)
    # The copies may carry repair data too, in case ours is what broke.
    datas = [p for p in [data, *(recovery.where(c, want.sha256) for c in copies)] if p.is_file()]
    if not datas and len(sources) < 3:
        return None
    (root / WORK).mkdir(exist_ok=True)
    built = root / WORK / "rebuilt"
    for data in datas:
        if recovery.rebuild(data, sources, built, want.sha256, want.size):
            return built
    if recovery.vote(sources, built, want.sha256, want.size):
        return built
    return None
