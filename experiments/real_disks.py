"""Make backups on a real disk with another file system, and pull it out in the middle.

Usage: python experiments/real_disks.py DISK PULL PLUG [--large]

DISK is where the (empty, small, throw-away) disk is. PULL and PLUG are commands that take it
away and bring it back. --large also tries a file that is too large for FAT32.
"""

import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from stillhere import backup as module
from stillhere.backup import Gone, NoRoom, _plain, backup, place
from stillhere.core import PART, check, digest, repair, walk

SUMMER = "\u00e9t\u00e9/\u0a2b\u0a4b\u0a1f\u0a4b.txt"  # accents, and Punjabi for "photo"
ORDINARY = [
    "a.txt", SUMMER, "\U0001f389 party/1.txt", "x" * 180 + ".txt",
    "deep/" * 12 + "end.txt", "with 'quotes' & %signs% #1.txt", ".hidden.txt", "spaces  in  it.txt",
]
ODD = ["what?.txt", "10:30.txt", "ends with a dot.", "Same.txt", "same.txt", "CON.txt", "tab\t.txt"]


def files(folder):
    return {n: digest(folder / n) for n in walk(folder, lambda error: None)}


def make(root, sizes=(10, 40_000)):
    rng = random.Random(1)
    made = []
    for name in ORDINARY + ODD:
        path = root / name
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                continue  # this computer ignores capitals itself
            path.write_bytes(rng.randbytes(rng.randrange(*sizes)))
            made.append(name)
        except OSError:
            continue  # this computer does not allow it either
    (root / "empty.txt").touch()
    for name, year in (("a.txt", 1975), (".hidden.txt", 2150)):
        try:
            os.utime(root / name, (0, (year - 1970) * 31_557_600))
        except (OSError, OverflowError):
            print("no date in", year, "here")
    return made


def ruin(path):
    stat = path.stat()
    data = path.read_bytes()
    path.write_bytes(b"RUIN" + data[4:])
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def everyday(disk, home):
    root = home / "Photos"
    root.mkdir()
    make(root)
    copy = place(root, disk)
    done = backup(root, copy)
    for name, why in done.failed.items():
        print("  not possible here:", ascii(name), "-", why)
    assert set(done.failed) <= set(ODD), done.failed
    ours, theirs = files(root), files(copy)
    wanted = {n: h for n, h in ours.items() if n not in done.failed}
    differ = {_plain(n) for n in wanted.keys() ^ theirs.keys()}
    print("  named in another way there:", sorted(map(ascii, differ)))
    assert {_plain(n): h for n, h in theirs.items()} == {_plain(n): h for n, h in wanted.items()}
    again = backup(root, place(root, disk))
    assert not (again.copied or again.updated or again.healed or again.moved), again
    assert set(again.failed) == set(done.failed)
    for _ in range(2):  # the backup as a folder of its own, in turns with new backups
        report = check(copy)
        assert not (report.bad or report.moved or report.new), report
        assert not backup(root, copy).copied
    full = backup(root, copy, thorough=True)
    assert not (full.copied or full.updated or full.healed), full

    ruin(copy / "a.txt")
    ruin(root / SUMMER)
    (root / "spaces  in  it.txt").rename(root / "renamed.txt")
    with open(root / ".hidden.txt", "ab") as f:
        f.write(b"edited")
    done = backup(root, copy, thorough=True)
    assert (done.healed, done.moved, done.updated) == \
        (["a.txt"], ["renamed.txt"], [".hidden.txt"]), done
    assert repair(root, copy)[1] == []
    assert files(root)["a.txt"] == files(copy)["a.txt"] == ours["a.txt"]
    print("ok: everyday use")


def too_full(disk, home):
    root = home / "Many"
    root.mkdir()
    free = shutil.disk_usage(disk).free
    rng = random.Random(2)
    for number in range(12):
        (root / f"{number}.txt").write_bytes(rng.randbytes(free // 10))
    try:
        backup(root, place(root, disk))
        raise AssertionError("it did not notice that the disk is too small")
    except NoRoom as error:
        print("  it says:", error)
    # And if the disk fills up in another way, in the middle.
    usage, spare = module.shutil.disk_usage, module.SPARE
    module.SPARE = 0
    module.shutil.disk_usage = lambda path: shutil._ntuple_diskusage(1 << 50, 0, 1 << 50)
    try:
        done = backup(root, place(root, disk))
    finally:
        module.shutil.disk_usage, module.SPARE = usage, spare
    assert done.failed and done.copied, done
    print("  full in the middle:", set(done.failed.values()))
    copy = place(root, disk)
    ours = files(root)
    assert all(ours[n] == h for n, h in files(copy).items())
    assert not list(copy.rglob("*" + PART)), "half a file was left behind"
    shutil.rmtree(copy)
    print("ok: a full disk")


def pulled_out(disk, home, pull, plug):
    root = home / "Trip"
    root.mkdir()
    rng = random.Random(3)
    for number in range(60):
        (root / f"{number}.txt").write_bytes(rng.randbytes(300_000))
    copy = place(root, disk)
    calls = [0]

    def progress(number):
        calls[0] += 1
        if calls[0] == 60 + 60 + 20:
            print("  pulled out:", subprocess.run(pull, shell=True).returncode)
            time.sleep(1)

    try:
        done = backup(root, copy, progress=progress)
        raise AssertionError(f"it did not notice: {len(done.failed)} failed")
    except Gone as error:
        print("  it says:", error)
    leaked = [p for p in disk.rglob("*")] if disk.is_dir() else []
    assert not leaked, f"files went to the wrong disk: {leaked[:3]}"
    assert subprocess.run(plug, shell=True).returncode == 0
    time.sleep(2)
    done = backup(root, copy)
    assert not done.failed and files(copy) == files(root), done
    print(f"ok: pulled out and put back ({done.same} were there, {len(done.copied)} were copied)")


def too_large(disk, home):
    root = home / "Film"
    root.mkdir()
    with open(root / "film.txt", "wb") as f:
        f.truncate((4 << 30) + 5000)
    (root / "a.txt").write_text("small")
    done = backup(root, place(root, disk))
    print("  over 4 GB:", done.failed or "copied")
    assert done.copied and not list(place(root, disk).rglob("*" + PART))
    print("ok: a very large file")


def main(disk, pull, plug, *more):
    disk = Path(disk)
    bad = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        home = Path(home)
        tries = [lambda: everyday(disk, home), lambda: too_full(disk, home),
                 lambda: pulled_out(disk, home, pull, plug)]
        if "--large" in more:
            tries.insert(1, lambda: too_large(disk, home))
        for one in tries:
            try:
                one()
            except Exception:
                traceback.print_exc()
                bad += 1
    sys.exit(bad)


if __name__ == "__main__":
    main(*sys.argv[1:])
