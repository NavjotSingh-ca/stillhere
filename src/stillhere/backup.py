"""A backup that never replaces a good file with a damaged one.

The folder is checked first, and only files that are as they should be are copied. Every
copy is read again and compared. A damaged copy in the backup is replaced by the good
file. Nothing is ever deleted from the backup: earlier versions are kept in
`.stillhere-old`, and files that are gone from the folder stay where they are.
"""

import hashlib
import os
import shutil
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .core import (
    OLD,
    PART,
    RECORD,
    Entry,
    RecordError,
    Report,
    _move_aside,
    _refuse_self,
    check,
    digest,
    load,
    restore_record,
    save,
    walk,
)

SPARE = 50 << 20  # room that is left free on the disk


class NoRoom(RecordError):
    pass


@dataclass
class Backup:
    report: Report
    copied: list = field(default_factory=list)  # were not in the backup yet
    updated: list = field(default_factory=list)  # edited since; the old one is kept
    healed: list = field(default_factory=list)  # the copy in the backup was damaged
    moved: list = field(default_factory=list)  # renamed in the backup too
    left_out: list = field(default_factory=list)  # damaged or changed here, so not copied
    failed: dict = field(default_factory=dict)  # name -> why it could not be copied
    same: int = 0
    unsaved: str = ""  # why the backup could not get a record of its own

    @property
    def total(self):
        return self.same + len(self.copied) + len(self.updated) + len(self.healed) + len(self.moved)


def place(root, chosen):
    """Where in the chosen folder the backup goes.

    Someone who chooses a USB disk does not want thousands of photos next to everything
    else on it, and someone who chooses an existing copy wants that one to be used.
    """
    root, chosen = Path(root), Path(chosen)
    name = root.resolve().name or "Files"
    if (chosen / RECORD).exists() or _looks_like_copy(root, chosen):
        return chosen
    try:
        empty = not any(chosen.iterdir())
    except OSError:
        empty = False
    return chosen if empty and chosen.name.lower() == name.lower() else chosen / name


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
    record = load(root)
    copy.mkdir(parents=True, exist_ok=True)
    restore_record(copy)
    theirs = load(copy)
    kept_out = {*report.damaged, *report.changed, *report.missing, *report.unreadable}
    done = Backup(report, left_out=sorted(kept_out))
    good = {n: e for n, e in record.items() if n not in kept_out and n not in set(report.online)}
    known = dict(theirs)
    spelled = _spellings(copy) if any(not n.isascii() for n in good) else {}

    try:
        todo = {}
        for number, (name, want) in enumerate(sorted(good.items()), 1):
            if progress:
                progress(number)
            there = _find(copy, name, spelled)
            state = _state(there, want, theirs.get(name), thorough)
            if state == "same":
                done.same += 1
                _note(known, copy, name, there, want)
            else:
                todo[name] = (there, state)
        _follow_moves(copy, good, theirs, known, todo, done)
        need = sum(good[name].size for name in todo)
        free = shutil.disk_usage(copy).free
        if need + SPARE > free:
            raise NoRoom(f"there is not enough room for the backup: it needs {_size(need)}, "
                         f"and {_size(max(0, free - SPARE))} is free")
        for number, (name, (there, state)) in enumerate(todo.items(), 1):
            if progress:
                progress(number)
            try:
                _copy(root, copy, name, good[name], there, state)
                _note(known, copy, name, copy / name, good[name])
            except OSError as error:
                done.failed[name] = error.strerror or str(error)
                continue
            {"new": done.copied, "old": done.updated, "bad": done.healed}[state].append(name)
    finally:  # also when stopped: what is there is there
        try:
            save(copy, known)
        except OSError as error:
            done.unsaved = error.strerror or str(error)
    return done


def _size(count):
    for unit in ("bytes", "KB", "MB"):
        if count < 1000:
            return f"{count:.0f} {unit}"
        count /= 1000
    return f"{count:.1f} GB"


def _spellings(copy):
    """An accented name can be stored in two ways, and disks differ in which they use."""
    return {unicodedata.normalize("NFC", n): n for n in walk(copy, lambda error: None)}


def _find(copy, name, spelled):
    if (copy / name).is_file():
        return copy / name
    other = spelled.get(unicodedata.normalize("NFC", name))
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


def _follow_moves(copy, good, theirs, known, todo, done):
    """What was moved or renamed here is moved there, instead of being copied again."""
    gone = {}
    for name, entry in theirs.items():
        if name not in good:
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
        os.utime(temp, ns=(want.mtime_ns, want.mtime_ns))
        if _read_back(temp) != want.sha256:
            raise OSError("the copy did not turn out the same. Is that disk failing?")
        if state == "bad":
            _move_aside(copy, there.relative_to(copy).as_posix())
        elif state == "old":
            _keep(copy, there)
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
