"""Draw the icon, and write what Windows shows about the program.

Usage: python packaging/assets.py build      (makes icon.ico, icon.icns, version.txt)
       python packaging/assets.py --package  (draws src/stillhere/icon.png again)
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
BLUE, SKY, SUN, FAR, NEAR = "#2457a6", "#dbe8fb", "#ffc94d", "#7fa6dd", "#2f66b8"


def icon(size=1024):
    """A photo with hills and a sun, and a tick: it is still here."""
    big = 4 * 256
    picture = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)
    draw.rounded_rectangle((40, 40, big - 40, big - 40), 200, fill=BLUE)
    frame = (150, 200, big - 150, big - 220)
    draw.rounded_rectangle(frame, 60, fill="#ffffff")
    inside = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    scene = ImageDraw.Draw(inside)
    scene.rectangle(frame, fill=SKY)
    scene.ellipse((270, 300, 410, 440), fill=SUN)
    scene.polygon([(150, 700), (430, 460), (640, 660), (760, 560), (900, 700), (900, 900),
                   (150, 900)], fill=FAR)
    scene.polygon([(150, 800), (330, 640), (560, 800), (150, 860)], fill=NEAR)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((185, 235, big - 185, big - 255), 34, fill=255)
    picture.paste(inside, (0, 0), mask)
    draw.ellipse((560, 540, 960, 940), fill="#ffffff")
    draw.ellipse((590, 570, 930, 910), fill="#1b7743")
    draw.line([(675, 745), (735, 810), (850, 675)], fill="#ffffff", width=52, joint="curve")
    for x, y in ((675, 745), (850, 675)):
        draw.ellipse((x - 26, y - 26, x + 26, y + 26), fill="#ffffff")
    return picture.resize((size, size), Image.LANCZOS)


VERSION = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Navjot Singh'),
    StringStruct('FileDescription', 'stillhere'),
    StringStruct('FileVersion', '{version}'),
    StringStruct('LegalCopyright', 'MIT licence'),
    StringStruct('OriginalFilename', 'stillhere.exe'),
    StringStruct('ProductName', 'stillhere'),
    StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""


def main(out):
    if out == "--package":
        icon(128).save(HERE.parent / "src/stillhere/icon.png", optimize=True)
        return
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    icon(256).save(out / "icon.ico", sizes=sizes)
    icon(1024).save(out / "icon.icns")
    source = (HERE.parent / "src/stillhere/__init__.py").read_text(encoding="utf-8")
    version = source.split('"')[1]
    numbers = tuple([*map(int, version.split(".")), 0, 0, 0][:4])
    (out / "version.txt").write_text(VERSION.format(version=version, numbers=numbers))


if __name__ == "__main__":
    main(sys.argv[1])
