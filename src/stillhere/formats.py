"""Ask a file whether it is whole, using only what the file itself holds.

Each checker returns None (nothing wrong found) or a short reason.
None does not mean "undamaged": most formats cannot prove that. See
experiments/measure.py for how much each one misses.
"""

import gzip
import struct
import zipfile
import zlib
from pathlib import Path

ZIP_TYPES = {".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub"}
PIL_TYPES = {".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".webp", ".bmp"}
CHUNK = 1 << 20


def _png(path):
    with open(path, "rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            return "does not start like a PNG picture"
        while True:
            head = f.read(8)
            if len(head) < 8:
                return "ends too early"
            length, kind = struct.unpack(">I4s", head)
            crc = zlib.crc32(kind)
            left = length
            while left:
                block = f.read(min(left, CHUNK))
                if not block:
                    return "ends too early"
                crc = zlib.crc32(block, crc)
                left -= len(block)
            stored = f.read(4)
            if len(stored) < 4:
                return "ends too early"
            if struct.unpack(">I", stored)[0] != crc:
                return "a part of the picture fails its own checksum"
            if kind == b"IEND":
                return None


def _zip(path):
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.flag_bits & 1:  # password protected: cannot look inside
                continue
            with z.open(info) as member:
                while member.read(CHUNK):
                    pass
    return None


def _gzip(path):
    with gzip.open(path) as f:
        while f.read(CHUNK):
            pass
    return None


def _pdf(path):
    with open(path, "rb") as f:
        if b"%PDF-" not in f.read(1024):
            return "does not start like a PDF"
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 2048))
        if b"%%EOF" not in f.read():
            return "ends too early"
    return None


def _picture(path):
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        return None
    try:
        with Image.open(path) as im:
            for frame in range(getattr(im, "n_frames", 1)):
                im.seek(frame)
                im.load()
    except Image.DecompressionBombError:
        return None  # very large, not broken
    except UnidentifiedImageError:
        return "cannot be opened as a picture"
    return None


def can_decode_pictures():
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def problem(path):
    """Return why the file at `path` is broken, or None if nothing was found."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".png":
        check = _png
    elif ext in ZIP_TYPES:
        check = _zip
    elif ext in {".gz", ".tgz"}:
        check = _gzip
    elif ext == ".pdf":
        check = _pdf
    elif ext in PIL_TYPES:
        check = _picture
    else:
        return None
    try:
        if path.stat().st_size == 0:
            return "is empty"
        return check(path)
    except Exception as error:  # a damaged file can make a parser fail in any way
        return f"cannot be read ({type(error).__name__})"
