"""How often can a damaged file tell on itself?

Makes files of several types, flips one random bit in each copy, and asks the
format check (not the record) whether anything is wrong. Fixed seed.
"""

import gzip
import io
import random
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

from stillhere.formats import problem

TRIALS = 1000


def samples():
    picture = Image.merge(
        "RGB", [Image.effect_mandelbrot((256, 256), (-2, -1.5, 1, 1.5), q) for q in (20, 60, 100)]
    )
    for ext, kind in [("png", "PNG"), ("jpg", "JPEG"), ("gif", "GIF"), ("tif", "TIFF"),
                      ("bmp", "BMP"), ("webp", "WEBP")]:
        out = io.BytesIO()
        picture.save(out, kind)
        yield ext, out.getvalue()
    text = b"".join(b"%d: the quick brown fox\n" % i for i in range(3000))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", text)
    yield "docx", out.getvalue()
    yield "gz", gzip.compress(text, mtime=0)


def main():
    rng = random.Random(1)
    print(f"| File type | One flipped bit noticed, out of {TRIALS} |")
    print("| --- | --- |")
    with tempfile.TemporaryDirectory() as folder:
        for ext, data in samples():
            path = Path(folder, "sample." + ext)
            path.write_bytes(data)
            assert problem(path) is None, ext
            caught = 0
            for _ in range(TRIALS):
                damaged = bytearray(data)
                damaged[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
                path.write_bytes(damaged)
                caught += problem(path) is not None
            print(f"| {ext} | {caught} |")
        print(f"\n| File type | Cut-off file noticed, out of {TRIALS} |")
        print("| --- | --- |")
        for ext, data in samples():
            path = Path(folder, "sample." + ext)
            caught = 0
            for _ in range(TRIALS):
                path.write_bytes(data[: rng.randrange(1, len(data))])
                caught += problem(path) is not None
            print(f"| {ext} | {caught} |")


if __name__ == "__main__":
    main()
