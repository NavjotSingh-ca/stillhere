"""A backup that never replaces a good file with a damaged one.

The folder is checked first. Files that are as they should be are copied, and every copy is
read again and compared. A damaged file is only copied if the backup has nothing in its
place, because a damaged photo is better than none. A damaged copy in the backup is replaced
by the good file. Nothing is ever deleted from the backup: earlier versions are kept in
`.stillhere-old`, and files that are gone from the folder stay where they are.
"""

import errno
import hashlib
import os
import platform
import shutil
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .core import (
    BACKUP_OF,
    OLD,
    PART,
    WORK,
    Entry,
    RecordError,
    Report,
    _move_aside,
    _refuse_self,
    check,
    digest,
    keep_private,
    load,
    restore_record,
    save,
    set_date,
    walk,
)

SPARE = 50 << 20  # room that is left free on the disk


class NoRoom(RecordError):
    pass


class Gone(RecordError):
    """The disk with the backup was pulled out."""


@dataclass
class Backup:
    report: Report
    copied: list = field(default_factory=list)  # were not in the backup yet
    updated: list = field(default_factory=list)  # edited since; the old one is kept
    healed: list = field(default_factory=list)  # the copy in the backup was damaged
    moved: list = field(default_factory=list)  # renamed in the backup too
    left_out: list = field(default_factory=list)  # damaged, changed or missing here
    as_is: list = field(default_factory=list)  # of those: copied, as the backup had nothing
    failed: dict = field(default_factory=dict)  # name -> why it could not be copied
    same: int = 0
    unsaved: str = ""  # why the backup could not get a record of its own

    @property
    def total(self):
        return self.same + len(self.copied) + len(self.updated) + len(self.healed) + len(self.moved)


def place(root, chosen):
    """Where in the chosen folder the backup goes.

    Someone who chooses a USB disk does not want thousands of photos next to everything
    else on it, and someone who chooses an existing copy wants that one to be used. Two
    folders that are both called Photos must not end up in one backup.
    """
    root, chosen = Path(root), Path(chosen)
    if _belongs(root, chosen):
        return chosen
    name = root.resolve().name or "Files"
    if chosen.name.lower() == name.lower() and _empty(chosen):
        return chosen
    number, place = 1, chosen / name
    while place.exists() and not (_empty(place) or _belongs(root, place)):
        number += 1
        place = chosen / f"{name} {number}"
    return place


def _empty(folder):
    try:
        return not any(folder.iterdir())
    except OSError:
        return False


def _whose(root):
    return f"{platform.node()}: {Path(root).resolve()}"


def _belongs(root, copy, ours=None):
    """Is this a backup of that very folder?"""
    try:
        theirs = load(copy)
    except (RecordError, OSError):
        theirs = {}
    try:
        lines = (copy / BACKUP_OF).read_text(encoding="utf-8", errors="replace").splitlines()
        if _whose(root) in lines:
            return True
    except OSError:
        pass
    if not theirs:
        return _looks_like_copy(root, copy)
    # The folder may have been moved, or another computer used: then the files tell.
    try:
        ours = ours or load(root)
    except (RecordError, OSError):
        ours = {}
    if ours:
        return any(n in theirs and theirs[n].sha256 == e.sha256 for n, e in ours.items())
    some = [name for name in walk(root, lambda error: None) if name in theirs][:5]
    try:
        return any(digest(root / name) == theirs[name].sha256 for name in some)
    except OSError:
        return False


def _looks_like_copy(root, chosen):
    """Do the first files of the folder exist at the same place, with the same size?"""
    seen = found = 0
    for name in walk(root, lambda error: None):
        try:
            there = chosen / name
            found += there.is_file() and there.stat().st_size == (root / name).stat().st_size
        except OSError:
            pass
        seen += 1
        if seen == 20:
            break
    return bool(found) and found * 2 >= seen


def same_disk(root, copy):
    """Is the backup on the very disk it should protect against?"""
    copy = Path(copy)
    while not copy.exists() and copy != copy.parent:
        copy = copy.parent
    try:
        return Path(root).stat().st_dev == copy.stat().st_dev
    except OSError:
        return False


def backup(root, copy, thorough=False, progress=None, report=None):
    """Bring the backup of `root` in `copy` up to date.

    Copies that have the size and date they were left with are taken to be fine, unless
    `thorough`: then every byte in the backup is read.
    """
    root, copy = Path(root), Path(copy)
    if copy.exists():
        _refuse_self(root, copy)
    if root.resolve().is_relative_to(copy.resolve()):
        raise RecordError(
            "your files are inside the folder you chose for the backup. Choose another disk")
    report = report or check(root, progress=progress)
    record = report.record  # not from the disk: a locked memory card has none
    copy.mkdir(parents=True, exist_ok=True)
    restore_record(copy)
    theirs = load(copy)
    if theirs and not _belongs(root, copy, record):
        raise RecordError(
            f"{copy} holds the backup of another folder. Choose the disk itself, or a new folder")
    disk = copy.stat().st_dev
    kept_out = {*report.damaged, *report.changed, *report.missing, *report.unreadable}
    done = Backup(report, left_out=sorted(kept_out))
    good = {n: e for n, e in record.items() if n not in kept_out and n not in set(report.online)}
    known = dict(theirs)
    # An accented name can be stored in two ways, some disks drop a dot at the end, and the
    # disk decides. So the backup's files are found by a plain form of their names.
    odd = any(not n.isascii() or _plain(n) != n for n in good)
    spelled = _spellings(copy) if odd else {}
    noted = {_plain(n): e for n, e in theirs.items()}
    for name in _same_names(copy, good):
        del good[name]
        done.failed[name] = "this disk cannot hold it next to a file that has the same name " \
            "but for capitals"

    try:
        todo = {}
        for number, (name, want) in enumerate(sorted(good.items()), 1):
            if progress:
                progress(number)
            there = _find(copy, name, spelled)
            state = _state(there, want, noted.get(_plain(name)), thorough)
            if state == "same":
                done.same += 1
                _note(known, copy, name, there, want)
            else:
                todo[name] = (there, state)
        _follow_moves(copy, good, theirs, known, todo, done, {*kept_out, *report.online})
        need = sum(good[name].size for name in todo)
        free = shutil.disk_usage(copy).free
        if need + SPARE > free:
            old = sum(p.stat().st_size for p in (copy / OLD).rglob("*") if p.is_file())
            raise NoRoom(
                f"there is not enough room for the backup: it needs {_size(need)}, "
                f"and {_size(max(0, free - SPARE))} is free"
                + (f". Earlier versions of edited files take {_size(old)}. You can delete them: "
                   f"they are in the hidden folder {OLD} there" if old > need / 2 else ""))
        for number, (name, (there, state)) in enumerate(todo.items(), 1):
            if progress:
                progress(number)
            _still_there(copy, disk)
            try:
                _copy(root, copy, name, good[name], there, state)
                _note(known, copy, name, copy / name, good[name])
            except OSError as error:
                _still_there(copy, disk)
                done.failed[name] = _why(error, good[name].size)
                continue
            {"new": done.copied, "old": done.updated, "bad": done.healed}[state].append(name)
        theirs_too = {_plain(n) for n in known}
        for name in [n for n in done.left_out if _plain(n) not in theirs_too]:
            _copy_as_is(root, copy, name, known, done)
    finally:  # also when stopped: what is there is there
        try:
            _still_there(copy, disk)
            save(copy, _as_listed(copy, known) if odd else known)
            note = f"stillhere keeps a backup of this folder here:\n{_whose(root)}\n"
            (copy / BACKUP_OF).write_text(note, encoding="utf-8")
        except (OSError, Gone) as error:
            done.unsaved = getattr(error, "strerror", None) or str(error)
    return done


def _still_there(copy, disk):
    """Where a disk was mounted, an ordinary folder may appear once it is pulled out."""
    try:
        if copy.stat().st_dev == disk:
            return
    except OSError:
        pass
    raise Gone("the disk with the backup was pulled out, or stopped answering")


def _why(error, size):
    too_large = size >= 1 << 32 and error.errno in (errno.EINVAL, errno.ENOSPC)
    if error.errno == errno.EFBIG or too_large:
        return "it is too large for the way this disk is formatted (FAT32). exFAT can hold it"
    if error.errno == errno.EINVAL or getattr(error, "winerror", None) == 123:
        return "this disk does not allow a name like that"
    if error.errno == errno.ENOSPC:
        return "the disk is full"
    return error.strerror or str(error)


def _same_names(copy, good):
    """Names that would land on one another: many disks ignore capitals, for example."""
    seen, twice = {}, []
    for name in sorted(good):
        first = seen.setdefault(_plain(name).casefold(), name)
        if first != name and _lands_on(copy, first, name):
            twice.append(name)
    return twice


def _lands_on(copy, first, second):
    probe = copy / WORK
    try:
        for one, other in zip(first.split("/"), second.split("/"), strict=False):
            if one != other:
                probe.mkdir(exist_ok=True)
                (probe / one).touch()
                same = (probe / other).exists()
                (probe / one).unlink()
                if not same:
                    return False
        return True
    except OSError:
        return False
    finally:
        shutil.rmtree(probe, ignore_errors=True)


def _copy_as_is(root, copy, name, known, done):
    """A damaged photo is better than none, but only where the backup has nothing at all."""
    if os.path.lexists(copy / name) or not (root / name).is_file():
        return
    try:
        stat = (root / name).stat()
        now = Entry(digest(root / name), stat.st_size, stat.st_mtime_ns)
        _copy(root, copy, name, now, copy / name, "new")
        _note(known, copy, name, copy / name, now)
    except OSError:
        return  # it cannot be read any more; it is in the list of what is wrong already
    done.as_is.append(name)


def _size(count):
    for unit in ("bytes", "KB", "MB"):
        if count < 1000:
            return f"{count:.0f} {unit}"
        count /= 1000
    return f"{count:.1f} GB"


def _plain(name):
    name = unicodedata.normalize("NFC", name)
    return "/".join(part.rstrip(". ") or part for part in name.split("/"))


def _spellings(copy):
    return {_plain(n): n for n in walk(copy, lambda error: None)}


def _as_listed(copy, known):
    """The backup's own list, with the names as its disk gives them."""
    spelled = _spellings(copy)
    return {spelled.get(_plain(name), name): entry for name, entry in known.items()}


def _find(copy, name, spelled):
    if (copy / name).is_file():
        return copy / name
    other = spelled.get(_plain(name))
    return copy / other if other else copy / name


def _state(there, want, noted, thorough):
    """same, new (not there), old (an earlier version) or bad (damaged)."""
    try:
        stat = there.stat()
    except OSError:
        return "new"
    untouched = noted and (noted.size, noted.mtime_ns) == (stat.st_size, stat.st_mtime_ns)
    if untouched and not thorough:
        return "same" if noted.sha256 == want.sha256 else "old"
    try:
        found = digest(there)
    except OSError:
        return "bad"
    if found == want.sha256:
        return "same"
    if noted:
        # The copy is what it was when it was made: then the file here was edited since.
        return "old" if found == noted.sha256 else "bad"
    return "old"  # from before stillhere made this backup; keep it, to be sure


def _note(known, copy, name, there, want):
    stat = there.stat()
    known[name] = Entry(want.sha256, stat.st_size, stat.st_mtime_ns, want.picture)


def _follow_moves(copy, good, theirs, known, todo, done, still_wanted):
    """What was moved or renamed here is moved there, instead of being copied again."""
    gone, here = {}, {_plain(n) for n in (*good, *still_wanted)}
    for name, entry in theirs.items():
        if _plain(name) not in here:
            gone.setdefault(entry.sha256, name)
    for name in [n for n, (_, state) in todo.items() if state == "new"]:
        before = gone.pop(good[name].sha256, None)
        if before is None:
            continue
        try:
            if digest(copy / before) != good[name].sha256:
                continue
            _inside(copy, name)
            os.replace(copy / before, copy / name)
        except OSError:
            continue
        del todo[name]
        known.pop(before, None)
        _note(known, copy, name, copy / name, good[name])
        done.moved.append(name)


def _inside(copy, name):
    target = copy / name
    parts = Path(name).parts
    for depth in range(1, len(parts)):  # a file may sit where a folder should be now
        above = copy.joinpath(*parts[:depth])
        if above.is_file():
            _keep(copy, above)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.parent.resolve().is_relative_to(copy.resolve()):
        raise OSError("a link leads out of the backup")
    return target


def _copy(root, copy, name, want, there, state):
    target = _inside(copy, name)
    temp = target.with_name(target.name + PART)
    seen = hashlib.sha256()
    try:
        with open(root / name, "rb") as source, open(temp, "wb") as out:
            while block := source.read(1 << 20):
                seen.update(block)
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if seen.hexdigest() != want.sha256:
            raise OSError("it changed while it was being copied")
        keep_private(root / name, temp)
        set_date(temp, want.mtime_ns)
        if _read_back(temp) != want.sha256:
            raise OSError("the copy did not turn out the same. Is that disk failing?")
        if state == "bad":
            _move_aside(copy, there.relative_to(copy).as_posix())
        elif state == "old":
            _keep(copy, there)
        elif target.is_dir():  # the other way round: a folder where the file should be
            _keep(copy, target)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _read_back(path):
    """The fingerprint of what is on the disk, where possible not of what is in memory."""
    seen = hashlib.sha256()
    with open(path, "rb") as f:
        try:
            if hasattr(os, "posix_fadvise"):
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            elif os.name == "posix":
                import fcntl

                fcntl.fcntl(f.fileno(), 48, 1)  # F_NOCACHE of macOS
        except OSError:
            pass
        while block := f.read(1 << 20):
            seen.update(block)
    return seen.hexdigest()


def _keep(copy, there):
    """Move an earlier version to .stillhere-old/DATE, over nothing."""
    name = there.relative_to(copy)
    day, number = time.strftime("%Y-%m-%d"), 1
    while True:
        kept = copy / OLD / (day if number == 1 else f"{day} {number}") / name
        if not os.path.lexists(kept):
            break
        number += 1
    kept.parent.mkdir(parents=True, exist_ok=True)
    os.replace(there, kept)
