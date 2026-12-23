"""The record of a folder, and the comparison against it.

The record is a plain text file so that it can be read without this program:
one line per file, "sha256  size  mtime_ns  path", tab separated.
"""

import hashlib
import os
import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .formats import KEEPSAKES, problem

RECORD = ".stillhere.tsv"
ASIDE = ".stillhere-damaged"
# Files that operating systems rewrite on their own. Nobody keeps them on purpose.
SKIP_FILES = {".ds_store", "thumbs.db", "desktop.ini", ".localized"}
SKIP_FOLDERS = {
    ASIDE, "$RECYCLE.BIN", "System Volume Information", ".Trashes", ".Spotlight-V100",
    ".fseventsd", ".TemporaryItems", "lost+found",
}
PART = ".stillhere-part"
HEADER = "# stillhere 1: sha256, size in bytes, modified (ns since 1970), path\n"


END = "# end "


def _seal(body):
    return hashlib.sha256(body.encode("utf-8", "surrogateescape")).hexdigest()


class RecordError(Exception):
    pass


@dataclass(frozen=True)
class Entry:
    sha256: str
    size: int
    mtime_ns: int


@dataclass
class Report:
    damaged: dict = field(default_factory=dict)  # path -> reason
    missing: list = field(default_factory=list)
    unreadable: dict = field(default_factory=dict)  # path -> reason
    new: list = field(default_factory=list)
    edited: list = field(default_factory=list)
    changed: list = field(default_factory=list)  # photos, video, sound
    moved: list = field(default_factory=list)  # (old, new)
    unchanged: int = 0
    unsaved: str = ""  # why the record could not be written

    @property
    def bad(self):
        return bool(self.damaged or self.changed or self.missing or self.unreadable)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def walk(root, on_error):
    """Yield the relative path of every ordinary file. Links are not followed."""
    for folder, dirs, files in os.walk(root, onerror=on_error):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_FOLDERS)
        for name in sorted(files):
            if name.startswith(RECORD) or name.endswith(PART) or name.lower() in SKIP_FILES:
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
    if not path.exists():
        return {}
    record = {}
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    body, mark, seal = text.rpartition(END)
    if not mark or seal.strip() != _seal(body):
        raise RecordError(
            f"the record {path} is damaged or was edited by hand. The one before it "
            f"is {RECORD}.old: rename that to {RECORD} to use it"
        )
    for number, line in enumerate(body.split("\n"), 1):
        if not line or line.startswith("#"):
            continue
        try:
            sha, size, mtime, name = line.split("\t", 3)
            name = _unescape(name)
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError  # a record must not point outside its folder
            record[name] = Entry(sha, int(size), int(mtime))
        except ValueError:
            raise RecordError(f"line {number} of {path} is damaged") from None
    return record


def save(root, record):
    """Write the record in one step, keeping the previous one as .old."""
    path = Path(root, RECORD)
    temp = Path(root, RECORD + ".new")
    body = HEADER + "".join(
        f"{e.sha256}\t{e.size}\t{e.mtime_ns}\t{_escape(name)}\n"
        for name, e in sorted(record.items())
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
    as changed. In all these cases, and when a file is missing, the record keeps
    the good fingerprint, so the file can be repaired and is reported again until
    it is repaired or accepted.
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
            progress(len(seen))
        before = old.get(name)
        path = root / name
        try:
            stat = path.stat()
            now = Entry(digest(path), stat.st_size, stat.st_mtime_ns)
        except OSError as error:
            report.unreadable[name] = error.strerror
            continue
        if before and before.sha256 == now.sha256:
            report.unchanged += 1
            record[name] = now
        elif before and (before.size, before.mtime_ns) == (now.size, now.mtime_ns):
            report.damaged[name] = "its contents changed, but its size and date did not"
        elif before and before.size and not now.size:
            report.damaged[name] = "is now empty"
        elif reason := problem(path):
            report.damaged[name] = reason
        elif before and path.suffix.lower() in KEEPSAKES:
            report.changed.append(name)
        else:
            (report.edited if before else report.new).append(name)
            record[name] = now

    # A folder that could not be opened hides files; they are not "missing".
    hidden = tuple(f"{u}/" for u in report.unreadable)
    gone = [n for n in old if n not in seen and not n.startswith(hidden)]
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

    if write:
        try:
            save(root, record)
        except OSError as error:  # a locked card or a DVD: still say what was found
            report.unsaved = error.strerror or str(error)
    return report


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
            record[name] = Entry(digest(path), stat.st_size, stat.st_mtime_ns)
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


def verify(root, copy):
    """Compare a copy with the record of `root`, writing nothing.

    Returns (matching count, different, missing, not yet in the record).
    """
    root, copy = Path(root), Path(copy)
    _refuse_self(root, copy)
    record = load(root)
    if not record:
        raise RecordError(f"{root} has no record yet; run 'stillhere check' on it first")
    matching, different, missing = 0, [], []
    # An accented name can be stored two ways, and copying between systems (a Mac
    # and a USB disk, say) can switch from one to the other.
    spellings = None
    for name, entry in sorted(record.items()):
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
    return matching, different, missing, unrecorded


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
        if os.path.lexists(target):
            _move_aside(root, name)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    os.utime(target, ns=(want.mtime_ns, want.mtime_ns))
    return True


def repair(root, copy, include_changed=False):
    """Restore damaged and missing files from `copy`, only when the copy's bytes
    match the record exactly. Damaged files are moved aside, never deleted.

    Returns (restored, not_restored).
    """
    root, copy = Path(root), Path(copy)
    _refuse_self(root, copy)
    record = load(root)
    if not record:
        raise RecordError(f"{root} has no record yet; run 'stillhere check' on it first")
    report = check(root, write=False)
    by_hash = None
    restored, failed = [], []

    # A file the disk can no longer read is the most important one to bring back.
    wanted = [*report.damaged, *report.missing, *(n for n in report.unreadable if n in record)]
    if include_changed:
        wanted += report.changed
    for name in wanted:
        want = record.get(name)
        if want is None:
            failed.append(name)
            continue
        source = copy / name
        if not _holds(source, want.sha256):
            if by_hash is None:
                by_hash = {}
                for other in walk(copy, lambda error: None):
                    try:
                        size = (copy / other).stat().st_size
                    except OSError:  # the copy has bad spots of its own
                        continue
                    by_hash.setdefault(size, []).append(copy / other)
            source = next(
                (p for p in by_hash.get(want.size, []) if _holds(p, want.sha256)), None
            )
        if source is None:
            failed.append(name)
            continue
        try:
            done = _put_back(root, name, source, want)
        except OSError:  # one file that cannot be written must not stop the rest
            done = False
        (restored if done else failed).append(name)
    return restored, failed
