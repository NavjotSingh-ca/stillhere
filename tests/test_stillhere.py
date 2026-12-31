import os
import shutil
import sys
import zipfile

import pytest
from PIL import Image

from stillhere import core
from stillhere.cli import main
from stillhere.core import (
    ASIDE,
    RECORD,
    RecordError,
    accept,
    check,
    load,
    repair,
    restore_record,
    verify,
)
from stillhere.formats import problem


def flip(path, offset=None):
    """Damage one bit the way a bad disk does: size and date stay the same."""
    stat = os.stat(path)
    data = bytearray(path.read_bytes())
    data[len(data) // 2 if offset is None else offset] ^= 1
    path.write_bytes(data)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "photos"
    (root / "2019").mkdir(parents=True)
    Image.effect_noise((64, 64), 60).save(root / "2019" / "cat.png")
    (root / "letter.txt").write_text("Dear all")
    check(root)
    return root


def test_quiet_when_nothing_changed(folder):
    report = check(folder)
    assert not report.bad
    assert report.unchanged == 2


def test_catches_one_flipped_bit_and_keeps_reporting_it(folder):
    good = load(folder)["letter.txt"]
    flip(folder / "letter.txt")
    for _ in range(2):
        assert "letter.txt" in check(folder).damaged
    assert load(folder)["letter.txt"] == good


def test_an_ordinary_edit_is_not_damage(folder):
    (folder / "letter.txt").write_text("Dear everyone")
    report = check(folder)
    assert report.edited == ["letter.txt"]
    assert not report.bad


def test_broken_new_file_is_reported_on_first_look(tmp_path):
    (tmp_path / "half.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    report = check(tmp_path)
    assert report.damaged == {"half.png": "ends too early"}
    assert "half.png" not in load(tmp_path)


def test_move_is_not_a_loss(folder):
    (folder / "letter.txt").rename(folder / "2019" / "letter.txt")
    report = check(folder)
    assert report.moved == [("letter.txt", "2019/letter.txt")]
    assert not report.bad


def test_repair_from_copy_keeps_the_damaged_file(folder, tmp_path):
    backup = tmp_path / "backup"
    shutil.copytree(folder, backup)
    original = (folder / "letter.txt").read_bytes()
    flip(folder / "letter.txt")
    broken = (folder / "letter.txt").read_bytes()
    (folder / "2019" / "cat.png").unlink()
    (backup / "2019" / "cat.png").rename(backup / "renamed.png")

    restored, failed = repair(folder, backup)

    assert sorted(restored) == ["2019/cat.png", "letter.txt"]
    assert failed == []
    assert (folder / "letter.txt").read_bytes() == original
    assert (folder / ASIDE / "letter.txt").read_bytes() == broken
    assert not check(folder).bad


def test_repair_never_uses_a_bad_copy(folder, tmp_path):
    backup = tmp_path / "backup"
    shutil.copytree(folder, backup)
    flip(folder / "letter.txt")
    flip(backup / "letter.txt", offset=0)
    broken = (folder / "letter.txt").read_bytes()
    assert repair(folder, backup) == ([], ["letter.txt"])
    assert (folder / "letter.txt").read_bytes() == broken


def test_dry_run_writes_nothing(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    check(tmp_path, write=False)
    assert not (tmp_path / RECORD).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows forbids these names")
def test_odd_names_survive_the_record(tmp_path):
    name = "a\tb\nc\\d é.txt"
    (tmp_path / name).write_text("x")
    check(tmp_path)
    assert list(load(tmp_path)) == [name]
    assert check(tmp_path).unchanged == 1


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights")
def test_links_are_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.write_text("secret")
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside)
    assert check(root).new == []


@pytest.mark.parametrize("name", ["a.zip", "a.docx"])
def test_zip_family_checksum(tmp_path, name):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("inside.txt", "hello " * 100)
    assert problem(path) is None
    flip(path, offset=60)
    assert problem(path)


def test_exit_codes(folder, capsys):
    assert main(["check", str(folder)]) == 0
    flip(folder / "letter.txt")
    assert main(["check", str(folder)]) == 1
    assert "DAMAGED" in capsys.readouterr().out
    (folder / RECORD).write_text("nonsense\n")
    assert main(["check", str(folder)]) == 2


def test_accept_a_deletion_and_a_change(folder):
    (folder / "2019" / "cat.png").unlink()
    flip(folder / "letter.txt")
    assert accept(folder, ["2019/cat.png", "letter.txt", "nope"]) == ["nope"]
    assert not check(folder).bad


def test_changed_photo_keeps_the_good_fingerprint(folder, tmp_path):
    backup = tmp_path / "backup"
    shutil.copytree(folder, backup)
    photo = folder / "2019" / "cat.png"
    good = load(folder)["2019/cat.png"]
    Image.new("RGB", (8, 8)).save(photo)  # a valid picture, but not the same one
    for _ in range(2):
        assert check(folder).changed == ["2019/cat.png"]
    assert load(folder)["2019/cat.png"] == good
    assert repair(folder, backup) == ([], [])  # an edit is not undone unasked
    assert repair(folder, backup, include_changed=True) == (["2019/cat.png"], [])


def test_emptied_file_is_damaged(folder):
    (folder / "letter.txt").write_text("")
    assert check(folder).damaged == {"letter.txt": "is now empty"}


def test_a_damaged_record_is_noticed(folder):
    flip(folder / RECORD, offset=(folder / RECORD).stat().st_size // 2)
    with pytest.raises(RecordError):
        check(folder)


def test_a_cut_off_record_is_noticed(folder):
    lines = (folder / RECORD).read_bytes().splitlines(keepends=True)
    (folder / RECORD).write_bytes(b"".join(lines[:2]))
    with pytest.raises(RecordError):
        load(folder)


def test_verify_writes_nothing(folder, tmp_path):
    backup = tmp_path / "backup"
    shutil.copytree(folder, backup)
    assert verify(folder, backup) == (2, [], [], [])
    flip(backup / "letter.txt")
    (backup / "2019" / "cat.png").unlink()
    (folder / "new.txt").write_text("n")
    before = (folder / RECORD).read_bytes()
    assert verify(folder, backup) == (0, ["letter.txt"], ["2019/cat.png"], ["new.txt"])
    assert (folder / RECORD).read_bytes() == before


def test_accept_all_never_accepts_damage_by_itself(folder, tmp_path, capsys):
    backup = tmp_path / "backup"
    shutil.copytree(folder, backup)
    flip(folder / "letter.txt")
    (folder / "2019" / "cat.png").unlink()

    assert main(["accept", str(folder), "--all"]) == 1
    assert "look damaged" in capsys.readouterr().out
    assert repair(folder, backup) == (["letter.txt"], [])


def test_accept_damaged_too_when_asked(folder):
    flip(folder / "letter.txt")
    assert main(["accept", str(folder), "--all", "--damaged-too"]) == 0
    assert main(["check", str(folder)]) == 0


def box(kind, body):
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def test_video_and_sound_cut_short(tmp_path):
    video = box(b"ftyp", b"isom") + box(b"mdat", bytes(100)) + box(b"moov", bytes(20))
    wav = b"RIFF" + (104).to_bytes(4, "little") + b"WAVE" + bytes(100)
    photo = video.replace(b"moov", b"meta")
    for name, data in [("a.mp4", video), ("a.heic", photo), ("a.wav", wav)]:
        path = tmp_path / name
        path.write_bytes(data)
        assert problem(path) is None, name
        path.write_bytes(data[:-10])
        assert problem(path) == "ends too early", name
    (tmp_path / "padded.mp4").write_bytes(video + bytes(12))
    assert problem(tmp_path / "padded.mp4") is None


def test_system_clutter_is_ignored(tmp_path):
    for name in [".DS_Store", "Thumbs.db", "x.jpg.stillhere-part"]:
        (tmp_path / name).write_bytes(b"x")
    assert check(tmp_path).new == []


def test_accept_a_whole_folder(folder):
    shutil.rmtree(folder / "2019")
    assert accept(folder, ["2019"]) == []
    assert list(load(folder)) == ["letter.txt"]


def test_repair_brings_back_a_file_the_disk_cannot_read(folder, tmp_path, monkeypatch):
    backup = tmp_path / "backup"
    shutil.copytree(folder, backup)
    real, bad = core.digest, folder / "letter.txt"
    original = bad.read_bytes()

    def digest(path):
        # Stands in for a bad sector: the file there now fails, its replacement reads.
        if path == bad and not (folder / ASIDE / "letter.txt").exists():
            raise OSError(5, "Input/output error")
        return real(path)

    monkeypatch.setattr(core, "digest", digest)
    assert repair(folder, backup) == (["letter.txt"], [])
    assert bad.read_bytes() == original


def test_zip_with_unsupported_packing_is_not_called_damaged(tmp_path, monkeypatch):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("inside.txt", "hello")

    def refuse(*args, **kwargs):
        raise NotImplementedError("compression type 9 (deflate64)")

    monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
    assert problem(path) is None


@pytest.mark.parametrize(
    "typed", ["full", "2019/../letter.txt", "./letter.txt", "from above", "."]
)
def test_accept_understands_how_people_type_paths(folder, monkeypatch, typed):
    flip(folder / "letter.txt")
    if typed == "full":
        typed = str(folder / "letter.txt")
    elif typed == "from above":
        monkeypatch.chdir(folder.parent)
        typed = "photos/letter.txt"
    assert accept(folder, [typed]) == []
    assert sorted(load(folder)) == ["2019/cat.png", "letter.txt"]
    assert not check(folder).bad


def test_accept_refuses_anything_outside_the_folder(folder, tmp_path):
    (tmp_path / "other.txt").write_text("x")
    before = (folder / RECORD).read_bytes()
    for typed in [str(tmp_path / "other.txt"), "../other.txt"]:
        assert accept(folder, [typed]) == [typed]
    assert (folder / RECORD).read_bytes() == before


def test_verify_accepts_the_other_spelling_of_an_accent(tmp_path):
    folder, backup = tmp_path / "folder", tmp_path / "backup"
    folder.mkdir()
    backup.mkdir()
    (folder / "caf\u00e9.txt").write_text("x")
    (backup / "cafe\u0301.txt").write_text("x")
    check(folder)
    assert verify(folder, backup) == (1, [], [], [])


def test_report_is_shown_when_the_record_cannot_be_saved(tmp_path, monkeypatch, capsys):
    (tmp_path / "bad.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    def refuse(*args):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(core, "save", refuse)
    assert main(["check", str(tmp_path)]) == 1
    said = capsys.readouterr().out
    assert "bad.png" in said and "Could not save the record" in said


def test_ctrl_c_is_not_a_traceback(tmp_path, monkeypatch, capsys):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(core, "digest", stop)
    (tmp_path / "a").write_text("a")
    assert main(["check", str(tmp_path)]) == 130
    assert "Stopped" in capsys.readouterr().err


@pytest.mark.parametrize("inside", ["", "2019"])
def test_a_folder_is_not_its_own_backup(folder, inside):
    for action in (verify, repair):
        with pytest.raises(RecordError, match="folder itself"):
            action(folder, folder / inside)


@pytest.mark.parametrize("name, start", [("old.bmp", b"BA(\0"), ("big.tif", b"MM\0+\0\x08")])
def test_formats_the_decoder_does_not_know_are_not_called_damaged(tmp_path, name, start):
    (tmp_path / name).write_bytes(start + bytes(100))
    assert problem(tmp_path / name) is None


def test_checking_again_keeps_the_way_back(folder):
    good = load(folder)["letter.txt"].sha256
    (folder / "letter.txt").write_text("a new letter")
    accept(folder, ["letter.txt"])
    check(folder)
    check(folder)
    assert good in (folder / (RECORD + ".old")).read_text()


def test_one_failing_entry_does_not_stop_the_check(folder, monkeypatch):
    (folder / "cursed").write_text("z")
    real = type(folder).is_file

    def is_file(self):
        if self.name == "cursed":
            raise OSError(5, "Input/output error")
        return real(self)

    real_digest = core.digest

    def digest(path):
        if path.name == "cursed":
            raise OSError(5, "Input/output error")
        return real_digest(path)

    monkeypatch.setattr(type(folder), "is_file", is_file)
    monkeypatch.setattr(core, "digest", digest)
    report = check(folder)
    assert list(report.unreadable) == ["cursed"]
    assert report.unchanged == 2


def test_restore_record_uses_the_earlier_one_and_keeps_the_damaged_one(folder):
    assert restore_record(folder) is None
    (folder / "second.txt").write_text("2")
    check(folder)
    (folder / RECORD).write_text("junk")
    assert restore_record(folder) == "earlier"
    assert "letter.txt" in load(folder)
    assert (folder / (RECORD + ".damaged")).read_text() == "junk"


def test_restore_record_with_nothing_earlier_starts_afresh(folder):
    (folder / RECORD).write_text("junk")
    assert restore_record(folder) == "fresh"
    assert check(folder).new
