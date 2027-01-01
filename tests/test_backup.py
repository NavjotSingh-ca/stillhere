import os
import random
import shutil
from types import SimpleNamespace

import pytest

from stillhere import backup as module
from stillhere import core
from stillhere.backup import NoRoom, backup, place, same_disk
from stillhere.core import ASIDE, OLD, RECORD, RecordError, accept, check, load, online_only, repair


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "Photos"
    (root / "2019").mkdir(parents=True)
    for name in ("a.txt", "b.txt", "2019/c.txt", "2019/\u00e9t\u00e9.txt"):
        (root / name).write_text(f"{name} " * 200, encoding="utf-8")
    return root


@pytest.fixture
def copy(root, tmp_path):
    copy = tmp_path / "usb" / "Photos"
    assert len(backup(root, copy).copied) == 4
    return copy


def ruin(path):
    stat = path.stat()
    path.write_bytes(b"RUINED" + path.read_bytes()[6:])
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def files(folder):
    return {n: (folder / n).read_bytes() for n in core.walk(folder, lambda error: None)}


def test_the_backup_is_exact_and_is_itself_watched_over(root, copy):
    assert files(copy) == files(root)
    assert (copy / "a.txt").stat().st_mtime_ns == (root / "a.txt").stat().st_mtime_ns
    assert not check(copy).bad and check(copy).unchanged == 4
    again = backup(root, copy)
    assert (again.same, again.copied, again.total) == (4, [], 4)


def test_a_damaged_file_never_replaces_the_good_copy(root, copy):
    good = (root / "a.txt").read_bytes()
    ruin(root / "a.txt")
    (root / "b.txt").unlink()
    done = backup(root, copy, thorough=True)
    assert done.left_out == ["a.txt", "b.txt"] and done.report.bad
    assert (copy / "a.txt").read_bytes() == good and (copy / "b.txt").exists()
    assert repair(root, copy) == (["a.txt", "b.txt"], [])


def test_a_changed_photo_waits_until_someone_says_it_was_meant(root, copy):
    (root / "p.bmp").write_bytes(b"BA" + bytes(100))
    backup(root, copy)
    (root / "p.bmp").write_bytes(b"BA" + bytes(200))
    assert backup(root, copy).left_out == ["p.bmp"]
    assert len((copy / "p.bmp").read_bytes()) == 102
    accept(root, ["p.bmp"])
    assert backup(root, copy).updated == ["p.bmp"]


def test_damage_in_the_backup_is_healed_from_the_good_file(root, copy):
    ruin(copy / "a.txt")
    assert backup(root, copy).same == 4  # a quick look trusts size and date
    done = backup(root, copy, thorough=True)
    assert done.healed == ["a.txt"] and files(copy) == files(root)
    assert (copy / ASIDE / "a.txt").read_bytes().startswith(b"RUINED")


def test_a_copy_cut_short_is_healed_without_a_thorough_look(root, copy):
    (copy / "a.txt").write_bytes(b"a.t")
    assert backup(root, copy).healed == ["a.txt"]


def test_an_edited_file_is_updated_and_the_old_one_kept(root, copy):
    old = (root / "a.txt").read_bytes()
    for text in ("new " * 400, "newer " * 400):
        (root / "a.txt").write_text(text)
        assert backup(root, copy).updated == ["a.txt"]
    assert (copy / "a.txt").read_text() == "newer " * 400
    kept = sorted(p.read_bytes() for p in (copy / OLD).rglob("a.txt"))
    assert kept == sorted([old, b"new " * 400])
    assert not check(copy).bad  # what is kept aside is not counted


def test_a_renamed_file_is_not_copied_again(root, copy):
    (root / "2019").rename(root / "Summer")
    done = backup(root, copy)
    assert sorted(done.moved) == ["Summer/c.txt", "Summer/\u00e9t\u00e9.txt"] and not done.copied
    assert files(copy) == files(root)


def test_nothing_is_ever_deleted_from_the_backup(root, copy):
    (copy / "mine.txt").write_text("somebody else's")
    (root / "a.txt").unlink()
    accept(root, ["a.txt"])
    backup(root, copy, thorough=True)
    assert (copy / "a.txt").exists() and (copy / "mine.txt").read_text() == "somebody else's"


def test_a_file_already_there_from_before_is_kept(root, tmp_path):
    copy = tmp_path / "old copy"
    shutil.copytree(root, copy)
    (copy / "a.txt").write_text("an earlier version")
    done = backup(root, copy)
    assert (done.same, done.updated) == (3, ["a.txt"])
    assert next((copy / OLD).rglob("a.txt")).read_text() == "an earlier version"


def test_a_failing_disk_is_noticed_while_copying(root, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "_read_back", lambda path: "0" * 64)
    done = backup(root, tmp_path / "b")
    assert len(done.failed) == 4 and "failing" in done.failed["a.txt"]
    assert files(tmp_path / "b") == {}
    monkeypatch.undo()
    assert len(backup(root, tmp_path / "b").copied) == 4


def test_a_file_that_changes_while_it_is_copied(root, tmp_path):
    report = check(root)
    (root / "a.txt").write_text("written to just now")
    done = backup(root, tmp_path / "b", report=report)
    assert list(done.failed) == ["a.txt"] and not (tmp_path / "b" / "a.txt").exists()


def test_not_enough_room_is_said_before_anything_is_copied(root, tmp_path, monkeypatch):
    monkeypatch.setattr(module.shutil, "disk_usage", lambda path: SimpleNamespace(free=1000))
    with pytest.raises(NoRoom, match="not enough room"):
        backup(root, tmp_path / "b")
    assert files(tmp_path / "b") == {}


def test_stopping_keeps_what_is_done(root, tmp_path):
    calls = []

    def stop(number):
        calls.append(number)
        if len(calls) == 11:  # 4 checked, 4 compared, the third copy
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        backup(root, tmp_path / "b", progress=stop)
    assert len(files(tmp_path / "b")) == 2 == len(load(tmp_path / "b"))
    done = backup(root, tmp_path / "b")
    assert (done.same, len(done.copied)) == (2, 2)


def test_a_damaged_list_in_the_backup_is_no_obstacle(root, copy):
    (copy / RECORD).write_text("junk")
    (copy / (RECORD + ".old")).unlink(missing_ok=True)
    assert backup(root, copy).same == 4
    assert len(load(copy)) == 4


@pytest.mark.parametrize("where", [".", "2019", ".."])
def test_a_backup_must_be_somewhere_else(root, where):
    with pytest.raises(RecordError):
        backup(root, root / where)
    assert not any(root.parent.glob("*/" + ASIDE))


def test_links_do_not_lead_out_of_the_backup(root, tmp_path):
    copy, outside = tmp_path / "b", tmp_path / "outside"
    copy.mkdir()
    outside.mkdir()
    try:
        (copy / "2019").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("links need extra rights")
    assert len(backup(root, copy).failed) == 2
    assert not list(outside.iterdir())


def test_where_the_backup_goes(root, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    assert place(root, usb) == usb / "Photos"
    (usb / "photos").mkdir()
    assert place(root, usb / "photos") == usb / "photos"  # made for it, and empty
    (usb / "photos").rmdir()
    copy = shutil.copytree(root, tmp_path / "my copy")
    assert place(root, copy) == copy
    (usb / "something else.doc").write_text("x")
    assert place(root, usb) == usb / "Photos"
    backup(root, usb / "Photos")
    assert place(root, usb / "Photos") == usb / "Photos"


def test_the_same_disk_is_noticed(root, tmp_path, monkeypatch):
    assert same_disk(root, tmp_path / "not" / "made yet")
    assert not same_disk(root, "/proc") if os.path.isdir("/proc") else True


@pytest.mark.parametrize("seed", range(150))
def test_random_harm_on_both_sides(tmp_path, seed):
    """Whatever breaks on either side, a good version of every file is still somewhere."""
    rng = random.Random(seed)
    root, copy = tmp_path / "Photos", tmp_path / "b"
    root.mkdir()
    good = {f"{n}.txt": rng.randbytes(rng.randrange(1, 3000)) for n in range(6)}
    for name, data in good.items():
        (root / name).write_bytes(data)
    backup(root, copy)
    for _ in range(4):
        for name in good:
            side = rng.choice([root, copy, None, None])
            other = copy if side is root else root
            if side is None or not (other / name).exists() or \
                    (other / name).read_bytes() != good[name]:
                continue
            if rng.random() < 0.3 and side is root:
                (side / name).unlink(missing_ok=True)
            elif (side / name).exists():
                data = bytearray((side / name).read_bytes())
                data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
                stat = (side / name).stat()
                (side / name).write_bytes(data)
                os.utime(side / name, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        backup(root, copy, thorough=True)
        repair(root, copy)
        assert files(root) == good == files(copy)


def test_files_that_only_the_cloud_has_are_left_alone(root, copy, monkeypatch):
    opened = []
    real = core.digest
    monkeypatch.setattr(core, "online_only", lambda stat: stat.st_size == 1)
    monkeypatch.setattr(core, "digest", lambda path: opened.append(path.name) or real(path))
    (root / "a.txt").write_text("1")  # was here before, now only its name is
    (root / "new.txt").write_text("1")
    done = backup(root, copy)
    assert done.report.online == ["a.txt", "new.txt"] and not done.report.bad
    assert "a.txt" not in opened and "new.txt" not in opened
    assert "a.txt" in load(root) and "new.txt" not in load(root)
    assert (copy / "a.txt").stat().st_size > 1
    core.protect(root)
    assert repair(root, copy) == ([], [])


def test_how_cloud_files_are_recognised():
    assert online_only(SimpleNamespace(st_file_attributes=0x400020))
    assert online_only(SimpleNamespace(st_flags=0x40000000))
    assert not online_only(SimpleNamespace(st_file_attributes=0x20, st_flags=0x8000))
    assert not online_only(os.stat("."))


def test_an_apple_photos_library(tmp_path):
    library = tmp_path / "Pictures" / "Mine.photoslibrary"
    for name in ("originals/A/1.txt", "database/Photos.sqlite", "resources/derivatives/x.txt"):
        (library / name).parent.mkdir(parents=True, exist_ok=True)
        (library / name).write_text(name)
    (tmp_path / "Pictures" / "Catalog Previews.lrdata").mkdir()
    (tmp_path / "Pictures" / "Catalog Previews.lrdata" / "p.txt").write_text("p")
    root = tmp_path / "Pictures"
    assert check(root).new == ["Mine.photoslibrary/originals/A/1.txt"]
    # A record made before this was known does not cry about the rest.
    record = load(root)
    entry = next(iter(record.values()))
    record["Mine.photoslibrary/database/Photos.sqlite"] = entry
    record["Catalog Previews.lrdata/gone.txt"] = entry
    core.save(root, record)
    assert not check(root).bad and len(load(root)) == 1
    (library / "originals/A/1.txt").unlink()
    assert check(root).missing == ["Mine.photoslibrary/originals/A/1.txt"]


def test_new_tags_are_not_a_changed_photo(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    path = tmp_path / "a.jpg"
    Image.effect_noise((300, 200), 60).convert("RGB").save(path, quality=90)
    check(tmp_path)
    data = path.read_bytes()
    note = b"\xff\xe1" + (2002).to_bytes(2, "big") + b"five stars".ljust(2000)
    path.write_bytes(data[:2] + note + data[2:])
    report = check(tmp_path)
    assert report.tagged == ["a.jpg"] and not report.bad
    assert check(tmp_path).unchanged == 1
    # Another picture, or this one saved anew, is still a change.
    Image.effect_noise((300, 200), 60).convert("RGB").save(path, quality=80)
    assert check(tmp_path).changed == ["a.jpg"]
    accept(tmp_path, ["a.jpg"])
    path.write_bytes(path.read_bytes()[:2] + note + path.read_bytes()[2:])
    assert check(tmp_path).tagged == ["a.jpg"]


def test_a_record_from_before_learns_the_pictures_by_itself(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    Image.effect_noise((300, 200), 60).convert("RGB").save(tmp_path / "a.jpg")
    check(tmp_path)
    record = {n: core.Entry(e.sha256, e.size, e.mtime_ns) for n, e in load(tmp_path).items()}
    core.save(tmp_path, record)
    assert not load(tmp_path)["a.jpg"].picture
    check(tmp_path)
    assert load(tmp_path)["a.jpg"].picture


def test_an_already_broken_photo_is_better_than_none(root, tmp_path):
    (root / "b.pdf").write_bytes(b"not a pdf")
    copy = tmp_path / "b"
    done = backup(root, copy)
    assert (done.left_out, done.as_is) == (["b.pdf"], ["b.pdf"])
    assert (copy / "b.pdf").read_bytes() == b"not a pdf"
    assert backup(root, copy).as_is == []  # once is enough
    (root / "b.pdf").write_bytes(b"%PDF-1.4 whole again %%EOF")
    assert backup(root, copy).updated == ["b.pdf"]
    assert len(list((copy / OLD).rglob("b.pdf"))) == 1


def test_a_damaged_file_that_the_backup_never_had(root, tmp_path):
    check(root)
    ruin(root / "a.txt")
    copy = tmp_path / "b"
    assert backup(root, copy).as_is == ["a.txt"]
    assert repair(root, copy) == ([], ["a.txt"])  # never mistaken for a good copy


def test_a_locked_memory_card_is_copied_all_the_same(root, tmp_path, monkeypatch):
    real = core.save

    def locked(folder, record):
        if folder == root:
            raise OSError(30, "Read-only file system")
        real(folder, record)

    monkeypatch.setattr(core, "save", locked)
    done = backup(root, tmp_path / "b")
    assert len(done.copied) == 4 and files(tmp_path / "b") == files(root)
    assert place(root, tmp_path / "b") == tmp_path / "b"


def test_two_folders_with_the_same_name_do_not_share_a_backup(tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    homes = [tmp_path / n / "Photos" for n in ("one", "two", "three")]
    for home in homes:
        home.mkdir(parents=True)
        (home / "IMG_1.txt").write_text(f"{home.parent.name:9}")
        backup(home, place(home, usb))
    for home, name in zip(homes, ("Photos", "Photos 2", "Photos 3"), strict=True):
        assert place(home, usb) == usb / name
        assert files(usb / name) == files(home)
    with pytest.raises(RecordError, match="another folder"):
        backup(homes[0], usb / "Photos 2")
    # On a new computer, or in a new place, the files tell whose it is.
    homes[0].rename(tmp_path / "Photos")
    assert place(tmp_path / "Photos", usb) == usb / "Photos"


def test_a_file_and_a_folder_trade_places(root, copy):
    shutil.rmtree(root / "2019")
    (root / "2019").write_text("now a file")
    (root / "a.txt").unlink()
    (root / "a.txt").mkdir()
    (root / "a.txt" / "k.txt").write_text("k")
    accept(root, ["2019/c.txt", "2019/\u00e9t\u00e9.txt", "a.txt"])
    before = {p.read_bytes() for p in copy.rglob("*.txt") if p.is_file()}
    assert not backup(root, copy).failed
    assert files(copy) == files(root)
    assert before <= {p.read_bytes() for p in copy.rglob("*.txt") if p.is_file()}


def test_a_duplicate_does_not_take_the_place_of_a_damaged_file(root, copy):
    shutil.copy2(root / "a.txt", root / "again.txt")
    ruin(root / "a.txt")
    done = backup(root, copy)
    assert done.moved == [] and (copy / "a.txt").exists() and (copy / "again.txt").exists()


def test_a_disk_pulled_out_leaves_nothing_on_the_wrong_one(root, tmp_path):
    usb, calls = tmp_path / "usb", []
    usb.mkdir()

    def pull(number):
        calls.append(number)
        if len(calls) == 10:
            usb.rename(tmp_path / "pulled out")

    with pytest.raises(module.Gone):
        backup(root, usb / "Photos", progress=pull)
    assert not usb.exists()
    (tmp_path / "pulled out").rename(usb)
    assert backup(root, usb / "Photos").total == 4


def test_notes_that_macos_leaves_on_a_usb_disk(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "._a.jpg").write_bytes(b"\0\5\x16\7" + bytes(100))
    assert check(tmp_path).new == ["a.txt"]


def test_an_earlier_version_can_be_brought_back(root, copy):
    (root / "p.bmp").write_bytes(b"BA" + bytes(100))
    backup(root, copy)
    record = load(root)
    (root / "p.bmp").write_bytes(b"BA" + bytes(200))
    accept(root, ["p.bmp"])
    backup(root, copy)
    core.save(root, record)  # it was not meant after all
    assert repair(root, copy, include_changed=True) == (["p.bmp"], [])
    assert len((root / "p.bmp").read_bytes()) == 102


@pytest.mark.skipif(os.name == "nt" or os.uname().sysname == "Darwin", reason="ignores capitals")
def test_names_that_differ_only_in_capitals(root, tmp_path, monkeypatch):
    (root / "A.txt").write_text("another")
    assert not backup(root, tmp_path / "b").failed  # this disk can tell them apart
    monkeypatch.setattr(module, "_lands_on", lambda copy, first, second: True)
    done = backup(root, tmp_path / "c")
    assert "capitals" in done.failed["a.txt"] and (tmp_path / "c" / "A.txt").exists()


def test_odd_dates_do_not_stop_a_backup(root, tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise OverflowError("date out of range")

    monkeypatch.setattr(os, "utime", refuse)
    assert len(backup(root, tmp_path / "b").copied) == 4
    assert backup(root, tmp_path / "b").same == 4


@pytest.mark.skipif(os.name == "nt", reason="Windows does not make such names")
def test_a_disk_that_changes_names(tmp_path, monkeypatch):
    """As FAT does with a dot at the end, and macOS with accents."""
    root, copy = tmp_path / "Photos", tmp_path / "b"
    root.mkdir()
    names = ["caf\u00e9.txt", "the end."]
    for name in names:
        (root / name).write_text(name)
    backup(root, copy)
    (copy / names[0]).rename(copy / "cafe\u0301.txt")
    (copy / names[1]).rename(copy / "the end")
    core.save(copy, {})
    read = []
    real = module.digest
    monkeypatch.setattr(module, "digest", lambda path: read.append(path) or real(path))
    for _ in range(3):
        done = backup(root, copy)
        assert (done.same, done.copied, done.moved) == (2, [], [])
        report = check(copy)
        assert not (report.bad or report.new or report.moved) and report.unchanged == 2
    assert len(read) == 2  # only the first time, when the list was empty
