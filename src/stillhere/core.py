"""The record of a folder, and the comparison against it.

The record is a plain text file so that it can be read without this program:
one line per file, "sha256  size  mtime_ns  path", tab separated.
"""

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .formats import problem

RECORD = ".stillhere.tsv"
ASIDE = ".stillhere-damaged"
HEADER = "# stillhere 1: sha256, size in bytes, modified (ns since 1970), path\n"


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
    moved: list = field(default_factory=list)  # (old, new)
    unchanged: int = 0

    @property
    def bad(self):
        return bool(self.damaged or self.missing or self.unreadable)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def walk(root, on_error):
    """Yield the relative path of every ordinary file. Links are not followed."""
    for folder, dirs, files in os.walk(root, onerror=on_error):
        dirs[:] = sorted(d for d in dirs if d != ASIDE)
        for name in sorted(files):
            if name.startswith(RECORD):
                continue
            path = Path(folder, name)
            if path.is_symlink() or not path.is_file():
                continue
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
    for number, line in enumerate(text.split("\n"), 1):
        if not line or line.startswith("#"):
            continue
        try:
            sha, size, mtime, name = line.split("\t", 3)
            record[_unescape(name)] = Entry(sha, int(size), int(mtime))
        except ValueError:
            raise RecordError(f"line {number} of {path} is damaged") from None
    return record


def save(root, record):
    """Write the record in one step, keeping the previous one as .old."""
    path = Path(root, RECORD)
    temp = Path(root, RECORD + ".new")
    with open(temp, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        f.write(HEADER)
        for name, e in sorted(record.items()):
            f.write(f"{e.sha256}\t{e.size}\t{e.mtime_ns}\t{_escape(name)}\n")
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        shutil.copyfile(path, Path(root, RECORD + ".old"))
    os.replace(temp, path)


def check(root, write=True):
    """Compare `root` with its record.

    A file is damaged when its bytes changed but its size and date did not, or
    when it changed (or is new) and fails its own format's check. For a damaged
    or missing file the record keeps the good fingerprint, so that it can be
    repaired later and is reported again until it is.
    """
    root = Path(root)
    old = load(root)
    report, record, seen = Report(), dict(old), set()

    def walk_error(error):
        name = Path(error.filename).relative_to(root).as_posix()
        report.unreadable[name] = error.strerror

    for name in walk(root, walk_error):
        seen.add(name)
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
        elif reason := problem(path):
            report.damaged[name] = reason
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
        save(root, record)
    return report


def accept(root, names):
    """Record the named files as they are now: the way to say "I meant that".

    A name that no longer exists is removed from the record. Returns the names
    that are neither a file nor in the record.
    """
    root = Path(root)
    record, unknown = load(root), []
    for name in names:
        name = Path(name).as_posix()
        path = root / name
        inside = path.resolve().is_relative_to(root.resolve())
        if inside and path.is_file() and not path.is_symlink():
            stat = path.stat()
            record[name] = Entry(digest(path), stat.st_size, stat.st_mtime_ns)
        elif record.pop(name, None) is None:
            unknown.append(name)
    save(root, record)
    return unknown


def _holds(path, sha256):
    try:
        return path.is_file() and digest(path) == sha256
    except OSError:  # the copy may be on a failing disk
        return False


def repair(root, copy):
    """Restore damaged and missing files from `copy`, only when the copy's bytes
    match the record exactly. Damaged files are moved aside, never deleted.

    Returns (restored, not_restored).
    """
    root, copy = Path(root), Path(copy)
    record = load(root)
    if not record:
        raise RecordError(f"{root} has no record yet; run 'stillhere check' on it first")
    report = check(root, write=False)
    by_hash = None
    restored, failed = [], []

    for name in [*report.damaged, *report.missing]:
        want = record.get(name)
        if want is None:
            failed.append(name)
            continue
        source = copy / name
        if not _holds(source, want.sha256):
            if by_hash is None:
                by_hash = {}
                for other in walk(copy, lambda error: None):
                    by_hash.setdefault((copy / other).stat().st_size, []).append(copy / other)
            source = next(
                (p for p in by_hash.get(want.size, []) if _holds(p, want.sha256)), None
            )
        if source is None:
            failed.append(name)
            continue
        target = root / name
        if not target.parent.resolve().is_relative_to(root.resolve()):
            failed.append(name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".stillhere-part")
        shutil.copyfile(source, temp)
        if digest(temp) != want.sha256:
            temp.unlink()
            failed.append(name)
            continue
        if target.exists():
            aside = root / ASIDE / name
            number = 1
            while aside.exists():
                number += 1
                aside = root / ASIDE / f"{name}.{number}"
            aside.parent.mkdir(parents=True, exist_ok=True)
            os.replace(target, aside)
        os.replace(temp, target)
        os.utime(target, ns=(want.mtime_ns, want.mtime_ns))
        restored.append(name)
    return restored, failed
