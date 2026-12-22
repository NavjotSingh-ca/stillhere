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
        window = Window(root)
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
    finally:
        root.destroy()
