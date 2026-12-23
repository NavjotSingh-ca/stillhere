"""Protect a real folder, damage 600 files four ways, repair, compare every byte.

    uv run python experiments/scale.py SOURCE_FOLDER SCRATCH_FOLDER

SOURCE_FOLDER is only read; the work is done on a copy inside SCRATCH_FOLDER.
"""

import collections
import hashlib
import os
import random
import shutil
import sys
import time
from pathlib import Path

from stillhere.core import check, load, protect, repair

KINDS = ["one bit", "bad patch of 5%", "scattered 3 bytes", "emptied"]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def used(folder):
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def damage(path, kind, rng):
    """Change bytes and keep the date, as a failing disk does (but not when emptying)."""
    stat = path.stat()
    data = bytearray(path.read_bytes())
    if kind == "one bit":
        data[rng.randrange(len(data))] ^= 1
    elif kind == "bad patch of 5%":
        length = max(1, len(data) // 20)
        start = rng.randrange(len(data) - length)
        data[start : start + length] = rng.randbytes(length)
    elif kind == "scattered 3 bytes":
        for _ in range(3):
            data[rng.randrange(len(data))] ^= 0xFF
    else:
        data = bytearray()
    path.write_bytes(data)
    if kind != "emptied":
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def main(source, scratch):
    work = Path(scratch, "stillhere-scale")
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(source, work, ignore=shutil.ignore_patterns(".git"), symlinks=True)

    started = time.time()
    check(work)
    record = load(work)
    print(f"{len(record)} files recorded in {time.time() - started:.0f} s")
    started = time.time()
    made, _, failed = protect(work)
    print(f"repair data for {made} files in {time.time() - started:.0f} s, {len(failed)} failed")
    extra = used(work / ".stillhere-recovery")
    print(f"extra room {extra / (used(work) - extra):.1%}")

    rng = random.Random(1)
    names = rng.sample(sorted(n for n, e in record.items() if e.size > 100), 600)
    kinds = {name: KINDS[i % len(KINDS)] for i, name in enumerate(names)}
    for name, kind in kinds.items():
        damage(work / name, kind, rng)

    started = time.time()
    restored, failed = repair(work)
    print(f"repair: {len(restored)} restored, {len(failed)} not, {time.time() - started:.0f} s")
    total = collections.Counter(kinds.values())
    good = collections.Counter(
        kind for name, kind in kinds.items() if digest(work / name) == record[name].sha256
    )
    for kind in KINDS:
        print(f"  {kind:20} {good[kind]}/{total[kind]} byte-for-byte")
    shutil.rmtree(work)


if __name__ == "__main__":
    main(*sys.argv[1:])
