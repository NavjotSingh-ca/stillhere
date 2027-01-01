"""Faults that a careful outside look found. Each of them was repeated before it was fixed."""

import gzip
import io
import os
import shutil
import struct

import pytest

from stillhere import story
from stillhere.cli import main
from stillhere.core import (
    RECORD,
    DamagedRecord,
    check,
    load,
    protect,
    repair,
    restore_record,
    verify,
)
from stillhere.formats import problem


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "Photos"
    (root / "sub").mkdir(parents=True)
    (root / "will.txt").write_text("To my children. " * 300)
    (root / "a.txt").write_text("a" * 50)
    return root


def test_a_backup_is_not_complete_if_a_document_was_edited_since(root, tmp_path):
    check(root)
    copy = shutil.copytree(root, tmp_path / "b")
    os.utime(root / "a.txt")  # only touched: still the same
    assert verify(root, copy) == (2, [], [], [])
    (root / "a.txt").write_text("a" * 50 + " and a line more")
    found = verify(root, copy)
    assert found == (1, [], [], ["a.txt"])
    assert story.compared(*found).tone == story.WARN


def test_a_document_that_was_cut_off_raises_an_alarm(root):
    check(root)
    whole = load(root)["will.txt"]
    (root / "will.txt").write_text("To my children. ")
    report = check(root)
    assert (report.changed, report.edited) == (["will.txt"], [])
    assert load(root)["will.txt"] == whole
    said = story.checked(report, load(root))
    assert "much shorter" in said.text and "half as long" in said.rows[0].why
    (root / "will.txt").write_text("To my children. " * 290)  # an ordinary edit
    assert check(root).edited == ["will.txt"]


def test_a_list_that_is_gone_is_mentioned(root, capsys):
    check(root)
    (root / "b.txt").write_text("b")
    check(root)
    (root / RECORD).unlink()
    with pytest.raises(DamagedRecord, match="is gone"):
        check(root)
    assert main(["check", str(root)]) == 2
    assert restore_record(root) == "earlier"
    assert check(root).new == ["b.txt"]


def test_a_twin_in_the_same_folder_is_used(root):
    shutil.copy(root / "a.txt", root / "sub" / "same.txt")
    check(root)
    (root / "a.txt").unlink()
    assert repair(root) == (["a.txt"], [])


def test_a_file_that_was_moved_and_damaged_then(root):
    check(root)
    protect(root)
    data = bytearray((root / "will.txt").read_bytes())
    data[100:130] = b"?" * 30
    (root / "will.txt").unlink()
    (root / "sub" / "will.txt").write_bytes(data)
    shutil.copytree(root, root.parent / "again")
    assert repair(root) == (["will.txt"], [])
    assert (root / "will.txt").read_text() == "To my children. " * 300
    # Also if it was taken for a new file in between.
    check(root.parent / "again")
    assert repair(root.parent / "again") == (["will.txt"], [])


@pytest.mark.skipif(os.name == "nt", reason="Windows does this in another way")
def test_a_private_file_stays_private(root, tmp_path):
    from stillhere.backup import backup

    (root / "a.txt").chmod(0o600)
    backup(root, tmp_path / "b")
    assert (tmp_path / "b" / "a.txt").stat().st_mode & 0o777 == 0o600
    (tmp_path / "b" / "a.txt").chmod(0o644)
    (root / "a.txt").write_text("b" * 50)
    repair(root, tmp_path / "b", include_changed=True, only=["a.txt"])
    (root / "a.txt").write_text("")
    assert repair(root, tmp_path / "b")[1] == []
    assert (root / "a.txt").stat().st_mode & 0o777 == 0o600


def test_stopping_the_first_look_keeps_what_was_looked_at(root):
    for number in range(20):
        (root / f"{number}.txt").write_text(str(number))

    def stop(count):
        if count == 11:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        check(root, progress=stop)
    assert len(load(root)) == 10
    report = check(root)
    assert report.unchanged == 10 and len(report.new) == 12 and not report.bad


def test_stopping_later_forgets_nothing(root):
    check(root)
    before = load(root)
    (root / "a.txt").unlink()
    (root / "0.txt").write_text("new")

    def stop(count):
        if count == 2:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        check(root, progress=stop)
    assert before.items() <= load(root).items()
    assert check(root).missing == ["a.txt"]


def test_an_empty_folder_is_not_called_fine(tmp_path, capsys):
    assert main(["check", str(tmp_path)]) == 2
    assert "is that connected?" in capsys.readouterr().out


def test_when_most_of_a_folder_changes_at_once(root):
    for number in range(40):
        (root / f"{number}.bmp").write_bytes(b"BA" + bytes([number] * 50))
    check(root)
    for number in range(40):
        (root / f"{number}.bmp").write_bytes(b"BA" + b"locked" * 9)
    said = story.checked(check(root), load(root), backup=True)
    assert said.headline == "40 files are different, all at once"
    assert "disconnect your backup" in said.text and said.main[1] == "check"
    for number in range(40):
        (root / f"{number}.bmp").unlink()
    assert story.checked(check(root), load(root)).headline == "40 files are gone from here"


def test_files_that_office_makes_while_a_document_is_open(root):
    (root / "~$will.docx").write_bytes(b"\x05Navjot" + bytes(155))
    (root / ".~lock.will.odt#").write_text(",navjot,")
    assert sorted(check(root).new) == ["a.txt", "will.txt"]


def picture(kind):
    Image = pytest.importorskip("PIL.Image")
    out = io.BytesIO()
    Image.effect_noise((200, 150), 50).convert("RGB").save(out, kind)
    return out.getvalue()


@pytest.mark.parametrize("name, make", [
    ("locked.docx", lambda: bytes.fromhex("d0cf11e0a1b11ae1") + bytes(9000)),
    ("photo.png", lambda: picture("JPEG")),
    ("photo.jpg", lambda: picture("PNG")),
    ("photo.heic", lambda: picture("JPEG")),
    ("photo.jpeg", lambda: picture("WEBP")),
    ("padded.pdf", lambda: b"%PDF-1.4 something %%EOF\n" + bytes(70_000)),
    ("more.gz", lambda: gzip.compress(b"x" * 999) + b"something else"),
    ("live.wav", lambda: b"RIFF\xff\xff\xff\xffWAVE" + struct.pack("<I", 9) * 90),
])
def test_healthy_files_that_look_odd(tmp_path, name, make):
    (tmp_path / name).write_bytes(make())
    assert problem(tmp_path / name) is None


def test_damage_is_still_seen_under_the_wrong_ending(tmp_path):
    data = picture("JPEG")
    (tmp_path / "a.png").write_bytes(data[: len(data) // 2])
    assert problem(tmp_path / "a.png")
    whole = gzip.compress(os.urandom(9000))
    (tmp_path / "a.gz").write_bytes(whole[:5000])
    assert problem(tmp_path / "a.gz")


def test_the_time_that_is_left():
    assert story.left(20) == "Less than a minute left."
    assert story.left(170) == "About 3 minutes left."
    assert story.left(5 * 3600) == "About 5 hours left."
    assert "left" not in story.working("check", 10, 100, 2).text  # too early to tell
    assert story.working("check", 10, 100, 60).text.startswith("About 9 minutes left.")


@pytest.mark.skipif(os.name == "nt" or os.uname().sysname == "Darwin", reason="only on Linux")
def test_an_exported_name_that_is_not_text(root, capfdbinary):
    with open(os.fsencode(root) + b"/b\xff.txt", "w") as f:
        f.write("x")
    check(root)
    capfdbinary.readouterr()
    assert main(["export", str(root)]) == 0
    assert b"  b\xff.txt\n" in capfdbinary.readouterr().out
