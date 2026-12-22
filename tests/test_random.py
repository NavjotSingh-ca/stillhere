"""Do random harm to a folder and its backup, then hold repair to its promises."""

import os
import random
import shutil

import pytest

from stillhere.core import check, digest, load, repair

NAMES = ["a.txt", "b.jpg", "one/c.txt", "one/two/d.bin", "e.mp4"]


def contents(folder):
    return {p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def harm(rng, folder):
    files = [p for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".stillhere")]
    if not files:
        return
    path = rng.choice(sorted(files))
    kind = rng.choice(["flip", "cut", "empty", "delete", "rename", "edit", "folder", "blocker"])
    stat = path.stat()
    if kind == "flip" and stat.st_size:
        data = bytearray(path.read_bytes())
        data[rng.randrange(len(data))] ^= 1
        path.write_bytes(data)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    elif kind == "cut":
        path.write_bytes(path.read_bytes()[: stat.st_size // 2])
    elif kind == "empty":
        path.write_bytes(b"")
    elif kind == "delete":
        path.unlink()
    elif kind == "rename":
        path.rename(path.with_name(f"r{rng.randrange(10**6)}{path.suffix}"))
    elif kind == "edit":
        path.write_bytes(rng.randbytes(rng.randrange(1, 40)))
    elif kind == "folder":  # a folder now sits where the file was
        path.unlink()
        path.mkdir()
        (path / "inside").write_bytes(rng.randbytes(8))
    elif kind == "blocker" and path.parent != folder:  # a file where its folder was
        parent = path.parent
        parent.rename(parent.with_name(f"moved{rng.randrange(10**6)}"))
        parent.write_bytes(rng.randbytes(8))


@pytest.mark.parametrize("seed", range(1000))
def test_repair_loses_nothing(tmp_path, seed):
    rng = random.Random(seed)
    folder, backup = tmp_path / "folder", tmp_path / "backup"
    for name in NAMES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(rng.randbytes(rng.randrange(20, 60)))
    check(folder)
    record = load(folder)
    shutil.copytree(folder, backup)
    for _ in range(rng.randrange(1, 6)):
        harm(rng, folder)
    for _ in range(rng.randrange(0, 3)):
        harm(rng, backup)
    before_folder, before_backup = contents(folder), contents(backup)

    report = check(folder, write=False)
    wanted = {*report.damaged, *report.changed, *report.missing}
    in_backup = {digest(p) for p in backup.rglob("*") if p.is_file()}

    repair(folder, backup, include_changed=True)

    # Every reported file that the backup still holds is back, byte for byte.
    for name in wanted & set(record):
        if record[name].sha256 in in_backup:
            assert digest(folder / name) == record[name].sha256, name

    # Nothing that existed is gone, and the backup was not touched.
    assert before_folder <= contents(folder)
    assert contents(backup) == before_backup
    # The record still remembers every good fingerprint it could be asked for.
    after = load(folder)
    assert after == record
