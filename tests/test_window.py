import os
import shutil
import sys
import time

import pytest

tk = pytest.importorskip("tkinter")

from stillhere.core import check  # noqa: E402
from stillhere.window import Window, run  # noqa: E402

needs_screen = pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"), reason="no screen"
)


def test_run_returns_what_the_terminal_would_show(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    assert "Nothing damaged" in run(["check", "--", str(tmp_path)])
    assert "not a folder" in run(["check", "--", str(tmp_path / "nope")])


def finish(root, window):
    end = time.time() + 20
    while str(window.buttons[0]["state"]) == "disabled":
        assert time.time() < end
        root.update()
        time.sleep(0.02)
    return window.output.get("1.0", "end")


@needs_screen
def test_check_verify_and_repair_with_buttons(tmp_path):
    folder, backup = tmp_path / "files", tmp_path / "backup"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    check(folder)
    shutil.copytree(folder, backup)
    (folder / "a.txt").unlink()
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    try:
        window = Window(root, memory=tmp_path / "memory.json")
        window.verify()
        assert "Choose your files folder first" in window.output.get("1.0", "end")
        window.folder.set(str(folder))
        window.backup.set(str(backup))
        window.check()
        said = finish(root, window)
        assert "MISSING" in said
        assert 'press "Repair"' in said and "stillhere repair" not in said
        window.repair()
        assert "Restored" in finish(root, window)
        window.verify()
        assert "1 files in the copy match" in finish(root, window)
        again = Window(tk.Toplevel(root), memory=tmp_path / "memory.json")
        assert (again.folder.get(), again.backup.get()) == (str(folder), str(backup))
    finally:
        root.destroy()


def test_progress_reaches_the_window(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.txt").write_text("b")
    seen = []
    run(["check", "--", str(tmp_path)], progress=seen.append)
    assert seen == [1, 2]


@needs_screen
def test_the_window_asks_twice_before_giving_up_on_damage(tmp_path, monkeypatch):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "a.txt").write_text("abc")
    check(folder)
    stat = (folder / "a.txt").stat()
    (folder / "a.txt").write_text("abd")
    os.utime(folder / "a.txt", ns=(stat.st_atime_ns, stat.st_mtime_ns))
    answers, asked = [True, False], []

    def ask(title, *args, **kwargs):
        asked.append(title)
        return answers.pop(0)

    monkeypatch.setattr("tkinter.messagebox.askyesno", ask)
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    try:
        window = Window(root, memory=tmp_path / "memory.json")
        window.folder.set(str(folder))
        window.accept()
        assert "look damaged" in finish(root, window)
        assert asked == ["Are you sure?", "Damaged files"]
    finally:
        root.destroy()
    assert "DAMAGED" in run(["check", "--", str(folder)])


@needs_screen
def test_protect_then_repair_with_no_backup(tmp_path):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "a.txt").write_text("hello " * 100)
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    try:
        window = Window(root, memory=tmp_path / "memory.json")
        window.folder.set(str(folder))
        window.repair()
        assert "Choose your backup first" in window.output.get("1.0", "end")
        window.protect()
        assert "Repair data made for 1" in finish(root, window)
        (folder / "a.txt").write_text("")
        window.repair()
        assert "Restored" in finish(root, window)
    finally:
        root.destroy()
    assert (folder / "a.txt").read_text() == "hello " * 100


def test_the_window_never_talks_about_commands(tmp_path):
    folder = tmp_path / "files"
    folder.mkdir()
    for command in (["verify", "--", str(folder), str(tmp_path)], ["accept", "--all", "--",
                    str(folder)]):
        said = run(command)
        assert 'Press "Check" first' in said and "stillhere check" not in said
    said = run(["check", "--", str(tmp_path / "unplugged")])
    assert "is that connected?" in said and "usage:" not in said


@needs_screen
def test_the_window_offers_to_carry_on_after_a_damaged_record(tmp_path, monkeypatch):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    check(folder)
    (folder / ".stillhere.tsv").write_text("junk")
    monkeypatch.setattr("tkinter.messagebox.askyesno", lambda *a, **k: True)
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    try:
        window = Window(root, memory=tmp_path / "memory.json")
        window.folder.set(str(folder))
        window.check()
        finish(root, window)
        assert "set aside" in finish(root, window)
    finally:
        root.destroy()
    assert "Nothing damaged" in run(["check", "--", str(folder)])
    assert (folder / ".stillhere.tsv.damaged").read_text() == "junk"
