"""Check that a built download really works, including opening pictures.

Usage: python packaging/smoke.py path/to/program
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image


def main(program):
    program = str(Path(program).resolve())
    with tempfile.TemporaryDirectory() as folder:
        picture = Path(folder, "a.jpg")
        Image.effect_noise((64, 64), 60).convert("RGB").save(picture)

        def check():
            return subprocess.run([program, "check", folder], timeout=120).returncode

        assert check() == 0, "a good picture was not accepted"
        # Only a build that carries the picture decoder notices this.
        broken = Path(folder, "b.jpg")
        broken.write_bytes(picture.read_bytes()[:200])
        assert check() == 1, "a cut-off picture was not noticed"

    with tempfile.TemporaryDirectory() as folder:
        video = Path(folder, "a.bin")
        video.write_bytes(bytes(range(256)) * 400)
        for command in ("check", "protect"):
            assert subprocess.run([program, command, folder], timeout=120).returncode == 0
        # Damage as a disk does it: the bytes change, the date does not.
        stat = video.stat()
        video.write_bytes(b"ruined" + video.read_bytes()[6:])
        os.utime(video, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert subprocess.run([program, "repair", folder], timeout=120).returncode == 0
        assert video.read_bytes() == bytes(range(256)) * 400, "repair did not restore"
        with tempfile.TemporaryDirectory() as disk:
            assert subprocess.run([program, "backup", folder, disk], timeout=120).returncode == 0
            copy = Path(disk, Path(folder).name, "a.bin")
            assert copy.read_bytes() == video.read_bytes(), "the backup is not the same"

    # The window must open and stay open.
    window = subprocess.Popen([program])
    time.sleep(15)
    still_open = window.poll() is None
    window.kill()
    window.wait()
    assert still_open, "the window closed by itself"
    print("the download works")


if __name__ == "__main__":
    main(sys.argv[1])
