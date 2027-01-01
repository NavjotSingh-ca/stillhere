import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from stillhere import recovery
from stillhere.cli import main
from stillhere.core import (
    ASIDE,
    RecordError,
    check,
    checksums,
    protect,
    repair,
)


def make_folder(tmp_path, sizes, seed=0):
    rng = random.Random(seed)
    root = tmp_path / "files"
    root.mkdir()
    for number, size in enumerate(sizes):
        (root / f"{number}.bin").write_bytes(rng.randbytes(size))
    check(root)
    return root


def smash(path, start, length):
    """Overwrite a run of bytes, keeping size and date, as a bad spot would."""
    stat = path.stat()
    data = bytearray(path.read_bytes())
    for i in range(start, min(start + length, len(data))):
        data[i] ^= 0xA5
    path.write_bytes(data)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


@pytest.mark.parametrize("size", [1, 511, 512, 513, 5000, 70_000, 600_000, 2_000_000])
def test_repairs_without_any_backup(tmp_path, size):
    root = make_folder(tmp_path, [size])
    original = (root / "0.bin").read_bytes()
    assert protect(root) == (1, 0, [])
    smash(root / "0.bin", size // 3, max(1, size // 40))
    assert repair(root) == (["0.bin"], [])
    assert (root / "0.bin").read_bytes() == original
    assert (root / ASIDE / "0.bin").exists()
    assert not check(root).bad


@pytest.mark.parametrize("seed", range(150))
def test_random_damage_is_repaired_exactly_or_left_alone(tmp_path, seed):
    rng = random.Random(seed)
    size = rng.randrange(1, 90_000)
    root = make_folder(tmp_path, [size], seed)
    original = (root / "0.bin").read_bytes()
    protect(root, percent=rng.choice([1, 10, 50]))
    path = root / "0.bin"
    for _ in range(rng.randrange(1, 4)):
        kind = rng.choice(["run", "bit", "cut", "grow", "spoil repair data"])
        if kind == "run":
            smash(path, rng.randrange(size), rng.randrange(1, 4000))
        elif kind == "bit":
            smash(path, rng.randrange(max(1, path.stat().st_size)), 1)
        elif kind == "cut":
            path.write_bytes(path.read_bytes()[: rng.randrange(size)])
        elif kind == "grow":
            path.write_bytes(path.read_bytes() + b"extra")
        else:
            data = next((root / recovery.FOLDER).glob("*.rs"))
            smash(data, rng.randrange(data.stat().st_size), rng.randrange(1, 600))
    damaged = path.read_bytes()

    restored, failed = repair(root)

    if restored:
        assert path.read_bytes() == original
    else:
        assert path.read_bytes() == damaged  # never made worse
    if failed:
        assert failed == ["0.bin"]


def test_exactly_as_much_as_promised(tmp_path):
    size = 128 * 4096  # one group of 128 blocks
    root = make_folder(tmp_path, [size])
    protect(root, percent=10)
    block, _, groups, parity = recovery.layout(size, 10)
    assert (block, groups, parity) == (4096, 1, 13)
    path = root / "0.bin"
    for i in range(parity):
        smash(path, i * 9 * block, 1)
    good = path.read_bytes()
    assert repair(root) == (["0.bin"], [])
    for i in range(parity + 1):
        smash(path, i * 9 * block, 1)
    assert repair(root) == ([], ["0.bin"])
    assert good != path.read_bytes()


def test_a_long_bad_patch_is_shared_between_groups(tmp_path):
    size = 4_000_000
    root = make_folder(tmp_path, [size])
    protect(root, percent=10)
    smash(root / "0.bin", 1_000_000, 350_000)  # one unbroken run, 9% of the file
    assert repair(root) == (["0.bin"], [])


def test_unreadable_blocks_are_worked_around(tmp_path, monkeypatch):
    root = make_folder(tmp_path, [300_000])
    original = (root / "0.bin").read_bytes()
    protect(root)
    real = recovery._read

    def bad_sector(path, offset, length):
        if Path(path) == root / "0.bin" and 8192 <= offset < 16384:
            return None
        return real(path, offset, length)

    monkeypatch.setattr(recovery, "_read", bad_sector)
    smash(root / "0.bin", 8192, 8192)
    assert repair(root) == (["0.bin"], [])
    assert (root / "0.bin").read_bytes() == original


def test_two_damaged_copies_make_one_good_file(tmp_path):
    root = make_folder(tmp_path, [200_000])
    original = (root / "0.bin").read_bytes()
    protect(root, percent=1)  # far too little to fix either one alone
    backup = tmp_path / "backup"
    shutil.copytree(root, backup)
    smash(root / "0.bin", 0, 60_000)
    smash(backup / "0.bin", 100_000, 60_000)
    assert repair(root, backup) == (["0.bin"], [])
    assert (root / "0.bin").read_bytes() == original


def test_three_damaged_versions_vote_without_repair_data(tmp_path):
    root = make_folder(tmp_path, [100_000])
    original = (root / "0.bin").read_bytes()
    one, two = tmp_path / "one", tmp_path / "two"
    shutil.copytree(root, one)
    shutil.copytree(root, two)
    smash(root / "0.bin", 10, 5)
    smash(one / "0.bin", 5_000, 5)
    smash(two / "0.bin", 90_000, 5)
    assert repair(root, [one]) == ([], ["0.bin"])
    assert repair(root, [one, two]) == (["0.bin"], [])
    assert (root / "0.bin").read_bytes() == original


def test_nothing_to_repair_from_is_said_plainly(tmp_path):
    root = make_folder(tmp_path, [10])
    (root / "0.bin").unlink()
    with pytest.raises(RecordError, match="nothing to repair from"):
        repair(root)


def test_check_protects_new_files_and_drops_stale_data(tmp_path):
    root = make_folder(tmp_path, [1000])
    assert main(["protect", str(root)]) == 0
    (root / "new.txt").write_text("hello")
    (root / "0.bin").unlink()
    main(["accept", str(root), "0.bin"])
    main(["check", str(root)])
    # The automatic step only adds; tidying waits until 'protect' is asked for.
    assert len(list((root / recovery.FOLDER).glob("*.rs"))) == 2
    (root / "new.txt").write_text("hello again")
    main(["check", str(root)])
    (root / "new.txt").write_text("and once more")
    main(["check", str(root)])
    assert protect(root)[2] == []
    # Kept: the current version and the one the record before this one still names.
    assert len(list((root / recovery.FOLDER).glob("*.rs"))) == 2
    assert not check(root).new  # repair data is not counted as your files


def test_damaged_files_are_never_protected(tmp_path):
    root = make_folder(tmp_path, [1000])
    smash(root / "0.bin", 5, 1)
    assert protect(root) == (0, 0, ["0.bin"])


@pytest.mark.skipif(not shutil.which("sha256sum"), reason="no sha256sum here")
def test_export_is_read_by_sha256sum(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    names = ["plain.txt", "with space.txt"]
    if os.name != "nt":
        names += ["back\\slash", "new\nline"]
    for name in names:
        (root / name).write_text(name)
    check(root)
    listing = "".join(f"{line}\n" for line in checksums(root))
    done = subprocess.run(
        ["sha256sum", "-c", "-"], input=listing.encode(), cwd=root, capture_output=True
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("where", ["magic", "first length", "first index", "last length"])
def test_repair_data_survives_damage_to_its_own_index(tmp_path, where):
    root = make_folder(tmp_path, [20_000])
    protect(root)
    data = next((root / recovery.FOLDER).glob("*.rs"))
    size = data.stat().st_size
    start = {"magic": 0, "first length": len(recovery.MAGIC), "first index": 60,
             "last length": size - 4}[where]
    smash(data, start, 2)
    smash(root / "0.bin", 100, 50)
    assert repair(root) == (["0.bin"], [])


def only_data(root):
    (found,) = (root / recovery.FOLDER).glob("*.rs")
    return found


def test_asking_for_more_strength_takes_effect(tmp_path):
    root = make_folder(tmp_path, [50_000])
    protect(root, percent=10)
    before = only_data(root).stat().st_size
    assert protect(root, percent=50) == (1, 0, [])
    assert only_data(root).stat().st_size > before * 2
    assert protect(root, percent=50) == (0, 1, [])


def test_spoiled_repair_data_is_made_again(tmp_path):
    root = make_folder(tmp_path, [50_000])
    protect(root)
    good = only_data(root).read_bytes()
    smash(only_data(root), len(good) // 2, 100)
    assert protect(root) == (1, 0, [])
    assert only_data(root).read_bytes() == good


def test_spoiled_data_is_not_thrown_away_for_a_damaged_file(tmp_path):
    root = make_folder(tmp_path, [50_000])
    protect(root)
    smash(only_data(root), 3000, 100)
    left = only_data(root).read_bytes()
    smash(root / "0.bin", 40_000, 10)
    assert protect(root) == (0, 0, ["0.bin"])
    assert only_data(root).read_bytes() == left
    assert repair(root) == (["0.bin"], [])


@pytest.mark.parametrize("size", [1, 70_000, 2_000_000, 3_000_001])
def test_reading_in_several_passes_gives_the_same_data(tmp_path, monkeypatch, size):
    root = make_folder(tmp_path, [size])
    protect(root)
    in_one = only_data(root).read_bytes()
    only_data(root).unlink()
    monkeypatch.setattr(recovery, "MEMORY", 1)  # one group at a time
    assert protect(root) == (1, 0, [])
    assert only_data(root).read_bytes() == in_one


def test_a_full_disk_is_named(tmp_path, monkeypatch):
    root = make_folder(tmp_path, [1000])

    def full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(recovery, "make", full)
    assert protect(root)[2] == ["0.bin (No space left on device)"]


def test_the_older_record_can_still_be_repaired_from(tmp_path):
    root = make_folder(tmp_path, [20_000])
    original = (root / "0.bin").read_bytes()
    protect(root)
    (root / "0.bin").write_bytes(original[:15_000])  # looks like an edit: the date changed
    main(["check", str(root)])
    protect(root)  # tidying must not remove what the older record names
    shutil.copy(root / ".stillhere.tsv.old", root / ".stillhere.tsv")
    (root / "0.bin").unlink()
    assert len(list((root / recovery.FOLDER).glob("*.rs"))) == 2


def test_check_notices_and_remakes_spoiled_repair_data(tmp_path, capsys):
    root = make_folder(tmp_path, [50_000])
    protect(root)
    good = only_data(root).read_bytes()
    smash(only_data(root), len(good) // 2, 100)
    main(["check", str(root)])
    assert "spoiled data" in capsys.readouterr().out
    assert only_data(root).read_bytes() == good


def test_files_broken_from_the_start_are_not_called_failures(tmp_path, capsys):
    root = make_folder(tmp_path, [1000])
    (root / "half.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    protect(root)
    never = []
    assert repair(root, never_good=never) == ([], [])
    assert never == ["half.png"]
    assert main(["repair", str(root)]) == 1
    assert "already broken the first time" in capsys.readouterr().out


@pytest.mark.parametrize("seed", range(20))
def test_a_small_file_survives_three_scattered_bytes(tmp_path, seed):
    rng = random.Random(seed)
    root = make_folder(tmp_path, [rng.randrange(2000, 40_000)], seed)
    protect(root)
    original = (root / "0.bin").read_bytes()
    for _ in range(3):
        smash(root / "0.bin", rng.randrange(len(original)), 1)
    assert check(root).damaged == {} or repair(root)[0] == ["0.bin"]
    assert (root / "0.bin").read_bytes() == original
