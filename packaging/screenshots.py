"""Take pictures of the window in its main states, with made-up photos.

Usage: python packaging/screenshots.py FOLDER_FOR_THE_PICTURES
"""

import os
import random
import shutil
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageGrab

from stillhere import window as look
from stillhere.window import Window


def landscape(seed):
    """A sunset over hills, so that nobody's real photo is needed."""
    chance = random.Random(seed)
    width, height = 1200, 900
    picture = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(picture)
    top, low = [tuple(chance.randint(*r) for r in rgb) for rgb in
                (((40, 90), (70, 130), (150, 210)), ((230, 255), (150, 200), (110, 160)))]
    for y in range(height):
        part = y / height
        mix = tuple(round(a + (b - a) * part) for a, b in zip(top, low, strict=True))
        draw.line([(0, y), (width, y)], fill=mix)
    x, y = chance.randint(300, 900), chance.randint(280, 420)
    draw.ellipse([x - 70, y - 70, x + 70, y + 70], fill=(255, 240, 200))
    for layer in range(4):
        level, shade = 480 + layer * 95, 95 - layer * 22
        points = [(0, height)]
        for step in range(0, width + 100, 100):
            points.append((step, level + chance.randint(-60, 60)))
        draw.polygon([*points, (width, height)], fill=(shade, shade + 25, shade + 30))
    return picture.filter(ImageFilter.GaussianBlur(2))


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    place = Path(tempfile.mkdtemp())
    folder, backup = Path.home() / "Photos", Path.home() / "USB disk" / "Photos"
    if folder.exists() or backup.parent.exists():
        sys.exit("This makes folders called Photos and USB disk, and you have one already.")
    for number in range(24):
        path = folder / f"20{18 + number % 6}" / f"IMG_{4100 + number * 7}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        landscape(number).save(path, quality=88)

    root = tk.Tk()
    root.report_callback_exception = lambda kind, error, trace: sys.exit(repr(error))
    window = Window(root, memory=place / "memory.json")

    root.geometry("880x620+40+10")

    def shoot(name):
        end = time.time() + 1.5
        while time.time() < end or window.job:
            root.update()
            time.sleep(0.01)
        root.lift()
        root.update()
        x, y = root.winfo_rootx(), root.winfo_rooty()
        box = (x, y, x + root.winfo_width(), y + root.winfo_height())
        ImageGrab.grab(box).convert("RGB").save(out / f"{name}.png")
        print(name, window.story.headline)

    shoot("1-welcome")
    window.folder.set(str(folder))
    window.home()
    shoot("2-ready")
    window.check()
    shoot("3-fine")
    backup.parent.mkdir()
    window.backup.set(str(backup))
    look.same_disk = lambda *both: False  # the picture is of someone with a real USB disk
    window.save()
    shoot("4-backup")
    files = sorted(folder.rglob("*.jpg"))
    data = files[3].read_bytes()
    stat = files[3].stat()
    files[3].write_bytes(data[: len(data) // 2] + bytes(len(data) - len(data) // 2))
    os.utime(files[3], ns=(stat.st_atime_ns, stat.st_mtime_ns))
    files[9].unlink()
    landscape(99).save(files[14])
    window.check()
    shoot("5-damaged")
    window.main.invoke()
    shoot("6-repaired")
    root.destroy()
    for made in (place, folder, backup.parent):
        shutil.rmtree(made)


if __name__ == "__main__":
    main(sys.argv[1])
