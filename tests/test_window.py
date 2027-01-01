import gc
import os
import shutil
import sys
import time

import pytest

tk = pytest.importorskip("tkinter")

from stillhere import story, weekly  # noqa: E402
from stillhere.core import RECORD, check  # noqa: E402
from stillhere.window import Window  # noqa: E402

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"), reason="no screen"
)


@pytest.fixture(scope="module")
def screen():
    """Starting Tk again and again in one program makes it crash on macOS."""
    try:
        screen = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    screen.withdraw()
    yield screen
    screen.destroy()


@pytest.fixture
def root(screen):
    root = tk.Toplevel(screen)
    yield root
    root.destroy()
    del root
    gc.collect()  # here, and not by chance in a working thread, which Tk does not allow


@pytest.fixture
def window(screen, root, tmp_path, monkeypatch):
    # A question nobody expected must fail the test, not wait for an answer.
    for module, name in (("messagebox", "askyesno"), ("messagebox", "showinfo"),
                         ("filedialog", "askdirectory")):
        def unexpected(*args, name=name, **kwargs):
            raise AssertionError(f"{name}: {args}")

        monkeypatch.setattr(f"tkinter.{module}.{name}", unexpected)
    monkeypatch.setattr("stillhere.window.pictures_folder", lambda: None)
    # Tk only prints what goes wrong in a callback.
    monkeypatch.setattr(screen, "report_callback_exception", lambda *a: trouble.append(a))
    trouble = []
    window = Window(root, memory=tmp_path / "memory.json")
    root.update()
    yield window
    assert not trouble


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "files"
    (folder / "sub").mkdir(parents=True)
    for name in ("a.txt", "b.txt", "sub/c.txt"):
        (folder / name).write_text(f"{name} " * 100)
    return folder


@pytest.fixture
def backup(folder, tmp_path):
    check(folder)
    return shutil.copytree(folder, tmp_path / "backup")


def ruin(path):
    """Damage as a disk does it: the bytes change, the date does not."""
    stat = path.stat()
    path.write_bytes(b"RUINED" + path.read_bytes()[6:])
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def finish(window):
    end = time.time() + 20
    window.root.update()
    while window.job:
        assert time.time() < end, window.story
        window.root.update()
        time.sleep(0.01)
    window.root.update()
    return window.story


def until(window, true):
    end = time.time() + 20
    while not true():
        assert time.time() < end
        window.root.update()
        time.sleep(0.01)


def use(window, folder, backup=""):
    window.folder.set(str(folder))
    window.backup.set(str(backup))
    window.home()


def answer(monkeypatch, name, value, asked=None):
    def reply(*args, **kwargs):
        if asked is not None:
            asked.append(args)
        return value

    module = "filedialog" if name == "askdirectory" else "messagebox"
    monkeypatch.setattr(f"tkinter.{module}.{name}", reply)


def test_from_the_first_look_to_a_repair(window, folder, monkeypatch, tmp_path):
    assert window.main["text"].startswith("Choose my folder")
    answer(monkeypatch, "askdirectory", str(folder))
    window.main.invoke()
    assert window.main["text"] == "Look now"
    window.main.invoke()
    assert finish(window).tone == story.GOOD and "3 files" in window.story.headline
    assert window.tiles.winfo_ismapped() and not window.listing.winfo_ismapped()

    # The next thing to do is a backup, on a disk that has other things on it too.
    usb = tmp_path / "usb"
    usb.mkdir()
    (usb / "letter.doc").write_text("x")
    answer(monkeypatch, "askdirectory", str(usb))
    assert window.main["text"].startswith("Make a backup")
    window.main.invoke()
    assert finish(window).headline == "Your backup is up to date: 3 files"
    assert "same disk" in window.story.text
    assert (usb / "files" / "sub" / "c.txt").exists()
    assert window.backup.get() == str(usb / "files")
    monkeypatch.setattr(weekly, "turn_on", lambda: ["x"])
    monkeypatch.setattr(weekly, "command", lambda: ["x"])
    assert window.main["text"] == "Do this every week"
    window.main.invoke()
    until(window, lambda: window.story.headline.startswith("Done."))
    assert weekly.folders(tmp_path / "memory.json") == [str(folder)] and window.weekly.get()
    window.home()
    assert "Last backup just now" in window.story.text

    good = (folder / "a.txt").read_bytes()
    ruin(folder / "a.txt")
    (folder / "sub/c.txt").unlink()
    window.main.invoke()
    said = finish(window)
    assert said.headline == "Backup made, without 2 files" and said.main[1] == "repair"
    assert window.listing.winfo_ismapped() and not window.tiles.winfo_ismapped()
    assert window.tree.get_children() == ("0", "1")

    window.main.invoke()
    assert finish(window).headline == "2 files are back, exactly as before"
    assert (folder / "a.txt").read_bytes() == good and (folder / "sub/c.txt").exists()
    assert window.tiles.winfo_ismapped()


def test_repair_asks_for_the_backup_and_goes_on(window, folder, backup, monkeypatch, tmp_path):
    use(window, folder)
    ruin(folder / "a.txt")
    window.check()
    assert finish(window).tone == story.BAD
    # Even a folder that is laid out in another way will do.
    other = tmp_path / "other"
    (other / "deep").mkdir(parents=True)
    (backup / "a.txt").rename(other / "deep" / "x.txt")
    answer(monkeypatch, "askdirectory", str(other))
    window.main.invoke()
    assert finish(window).headline == "1 file is back, exactly as before"


def test_an_unplugged_backup_is_not_made_anew_somewhere_else(window, folder, tmp_path):
    disk = tmp_path / "disk"
    disk.mkdir()
    use(window, folder, disk)
    window.save()
    assert finish(window).headline.startswith("Your backup is up to date")
    disk.rename(tmp_path / "unplugged")
    window.save()
    assert window.job is None and window.story.headline == "Your backup is not connected"
    assert not disk.exists()
    (tmp_path / "unplugged").rename(disk)
    window.main.invoke()
    assert finish(window).tone != story.BAD and "up to date" in window.story.headline


def test_a_disk_pulled_out_in_the_middle(window, folder, tmp_path, monkeypatch):
    disk = tmp_path / "disk"
    disk.mkdir()
    use(window, folder, disk)
    real, calls = window.count, []

    def pull(looked):
        calls.append(looked)
        if len(calls) == 8:
            disk.rename(tmp_path / "pulled")
        real(looked)

    monkeypatch.setattr(window, "count", pull)
    window.save()
    assert finish(window).headline == "Your backup disk was pulled out"
    assert not weekly.last_backup(folder, window.memory)
    (tmp_path / "pulled").rename(disk)
    window.main.invoke()
    assert finish(window).headline == "Your backup is up to date: 3 files"


def test_a_damaged_backup_is_fixed(window, folder, tmp_path):
    use(window, folder, tmp_path / "copy")
    window.save()
    finish(window)
    ruin(tmp_path / "copy" / "a.txt")
    window.verify()
    assert finish(window).rows[0].kind == "differs" and window.main["text"] == "Fix my backup"
    window.main.invoke()
    assert "1 copy in your backup was damaged and is replaced" in finish(window).text
    window.verify()
    assert finish(window).headline == "Your backup is complete"


def test_the_pictures_folder_is_suggested(window, folder, monkeypatch):
    monkeypatch.setattr("stillhere.window.pictures_folder", lambda: folder)
    window.home()
    assert window.main["text"] == "Look after my Pictures folder"
    window.main.invoke()
    assert window.folder.get() == str(folder) and window.main["text"] == "Look now"


def test_one_file_at_a_time(window, folder, backup):
    use(window, folder, backup)
    ruin(folder / "a.txt")
    ruin(folder / "b.txt")
    window.check()
    finish(window)
    window.tree.selection_set("1")
    window.root.update()
    assert window.fix["text"] == "Bring it back"
    window.fix.invoke()
    said = finish(window)
    assert [row.name for row in said.rows] == ["a.txt"] and said.tone == story.WARN
    assert (folder / "b.txt").read_bytes() == (backup / "b.txt").read_bytes()
    assert (folder / "a.txt").read_bytes().startswith(b"RUINED")


def test_a_damaged_file_is_kept_only_after_a_yes(window, folder, backup, monkeypatch):
    use(window, folder, backup)
    ruin(folder / "a.txt")
    window.check()
    finish(window)
    asked = []
    answer(monkeypatch, "askyesno", False, asked)
    window.keep.invoke()
    assert window.job is None and "cannot be repaired" in asked[0][1]
    assert check(folder, write=False).damaged
    answer(monkeypatch, "askyesno", True)
    window.keep.invoke()
    assert finish(window).tone == story.GOOD
    assert not check(folder, write=False).bad


def test_several_files_are_forgotten_together(window, folder, backup, monkeypatch):
    use(window, folder, backup)
    (folder / "a.txt").unlink()
    (folder / "b.txt").unlink()
    window.check()
    finish(window)
    assert window.keep["text"] == "Forget it"
    window.tree.selection_set("0", "1")
    window.root.update()
    assert window.fix["text"] == "Bring 2 back" and window.keep["text"] == "Keep 2 as now"
    answer(monkeypatch, "askyesno", True)
    window.keep.invoke()
    assert finish(window).tone == story.GOOD


def test_is_my_backup_complete(window, folder, backup, monkeypatch):
    use(window, folder)
    answer(monkeypatch, "askdirectory", str(backup))
    window.verify()
    assert finish(window).headline == "Your backup is complete"
    (backup / "a.txt").unlink()
    window.verify()
    assert finish(window).tone == story.WARN and window.story.rows[0].name == "a.txt"
    assert not window.fix.winfo_ismapped() and not window.keep.winfo_ismapped()


def test_a_document_edited_since_is_not_called_complete(window, folder, backup):
    use(window, folder, backup)
    (folder / "a.txt").write_text("a.txt " * 100 + "and one more line")
    window.verify()
    assert finish(window).headline == "1 file not in your backup yet"
    window.main.invoke()  # back up now
    assert finish(window).headline.startswith("Your backup is up to date")
    window.verify()
    assert finish(window).headline == "Your backup is complete"


def test_the_folder_itself_is_no_backup(window, folder, backup):
    use(window, folder, folder)
    window.verify()
    assert finish(window).headline == "That backup cannot be used"
    assert window.main["text"].startswith("Choose another backup")


def test_repair_data_instead_of_a_backup(window, folder):
    use(window, folder)
    good = (folder / "a.txt").read_bytes()
    window.protect()
    assert finish(window).headline == "Repair data is ready"
    ruin(folder / "a.txt")
    window.check()
    finish(window)
    window.main.invoke()
    assert finish(window).tone == story.GOOD
    assert (folder / "a.txt").read_bytes() == good


def test_stop_leaves_everything_as_it_was(window, folder, monkeypatch):
    use(window, folder)
    real = window.count

    def slow(looked):
        time.sleep(0.2)
        real(looked)

    monkeypatch.setattr(window, "count", slow)
    window.check()
    assert window.main["text"] == "Stop"
    assert str(window.path_buttons["folder"]["state"]) == "disabled"
    window.main.invoke()
    assert finish(window).headline == "Stopped"
    assert not (folder / RECORD).exists()
    assert str(window.path_buttons["folder"]["state"]) == "normal"


def test_a_damaged_list_and_a_missing_disk(window, folder, backup, tmp_path):
    (folder / RECORD).write_text("junk")
    use(window, folder)
    assert window.story.headline == "My own list of your files is damaged or gone"
    window.main.invoke()
    assert finish(window).main == ("Look now", "check")
    folder.rename(tmp_path / "unplugged")
    window.check()
    assert window.story.headline == "This folder is not here"
    (tmp_path / "unplugged").rename(folder)
    window.main.invoke()
    assert finish(window).tone == story.GOOD


def test_pictures_are_shown_side_by_side(window, folder, tmp_path):
    Image = pytest.importorskip("PIL.Image")
    Image.effect_noise((640, 480), 60).convert("RGB").save(folder / "p.jpg")
    check(folder)
    backup = shutil.copytree(folder, tmp_path / "backup")
    data = (folder / "p.jpg").read_bytes()
    (folder / "p.jpg").write_bytes(data[: len(data) // 2])
    use(window, folder, backup)
    window.check()
    assert finish(window).headline == "1 photo is damaged"
    until(window, lambda: len(window.pictures) == 2)
    (folder / "p.jpg").unlink()
    window.look()
    until(window, lambda: len(window.pictures) == 1)
    assert window.views[0].itemcget("all", "text") == "Gone"


def test_it_remembers_the_folders_and_the_last_check(window, folder, backup, root, tmp_path,
                                                     monkeypatch):
    for chosen, choose in ((folder, window.choose), (backup, window.choose_backup)):
        answer(monkeypatch, "askdirectory", str(chosen))
        choose()
    window.check()
    finish(window)
    again = Window(tk.Toplevel(root), memory=tmp_path / "memory.json")
    assert (again.folder.get(), again.backup.get()) == (str(folder), str(backup))
    assert "Last checked just now" in again.story.text


def test_every_week_by_itself(window, folder, backup, tmp_path, monkeypatch):
    memory = tmp_path / "memory.json"
    monkeypatch.setattr(weekly, "turn_on", lambda: ["x"])
    monkeypatch.setattr(weekly, "turn_off", lambda: None)
    use(window, folder)
    def press_and_expect(folders):
        window.tile_buttons[0].invoke()
        until(window, lambda: str(window.tile_buttons[0]["state"]) == "normal")
        assert weekly.folders(memory) == folders

    press_and_expect([str(folder)])
    press_and_expect([])

    def refuse():
        raise weekly.CannotSchedule("Move it first")

    monkeypatch.setattr(weekly, "turn_on", refuse)
    asked = []
    answer(monkeypatch, "showinfo", "ok", asked)
    window.tile_buttons[0].invoke()
    until(window, lambda: asked)
    assert "Move it first" in asked[0] and not window.weekly.get()


def test_the_weekly_check_opens_with_what_it_found(window, folder, backup):
    ruin(folder / "a.txt")
    window.show_found(str(folder), check(folder))
    assert window.story.tone == story.BAD and window.rows[0].name == "a.txt"
    (folder / RECORD).write_text("junk")
    window.show_found(str(folder), None)
    assert window.story.headline == "My own list of your files is damaged or gone"


def test_closing_waits_until_files_are_back(window, folder, backup):
    use(window, folder, backup)
    ruin(folder / "a.txt")
    window.repair()
    window.close()
    until(window, lambda: (folder / "a.txt").read_bytes() == (backup / "a.txt").read_bytes()
          if (folder / "a.txt").exists() else False)
    until(window, lambda: not window.root.winfo_exists())


def test_a_name_that_is_not_text(window, tmp_path):
    if sys.platform != "linux":
        pytest.skip("such names exist only on Linux")
    folder = tmp_path / "odd"
    folder.mkdir()
    bad = os.fsencode(str(folder)) + b"/a\xff.txt"
    with open(bad, "w") as f:
        f.write("x")
    check(folder)
    os.unlink(bad)
    use(window, folder)
    window.check()
    assert finish(window).rows[0].kind == "missing"
