"""Ask a file whether it is whole, using only what the file itself holds.

Each checker returns None (nothing wrong found) or a short reason.
None does not mean "undamaged": most formats cannot prove that. See
experiments/measure.py for how much each one misses.
"""

import contextlib
import gzip
import os
import struct
import warnings
import zipfile
import zlib
from pathlib import Path

ZIP_TYPES = {".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub"}
PIL_TYPES = {".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".webp", ".bmp"}
BOX_TYPES = {".mp4", ".mov", ".m4v", ".m4a", ".3gp", ".heic", ".heif", ".avif", ".cr3"}
RIFF_TYPES = {".wav", ".avi"}
CHUNK = 1 << 20

# Photos, video and sound: files that people keep and seldom change in place.
KEEPSAKES = (PIL_TYPES | BOX_TYPES | RIFF_TYPES) | {
    ".png", ".mts", ".mp3", ".flac", ".aac", ".ogg", ".mkv",
    ".dng", ".cr2", ".nef", ".arw", ".orf", ".rw2", ".raf",
}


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
            try:
                with z.open(info) as member:
                    while member.read(CHUNK):
                        pass
            except NotImplementedError:  # packed in a way Python cannot unpack
                continue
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


def _boxes(path):
    """MP4, MOV and HEIC files are a chain of parts that each state their length."""
    size = path.stat().st_size
    at = 0
    with open(path, "rb") as f:
        while size - at >= 8:
            f.seek(at)
            length, kind = struct.unpack(">I4s", f.read(8))
            if at == 0 and kind not in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}:
                return "does not start like a video or photo of this type"
            if length == 0:  # "runs to the end of the file"
                return None
            smallest = 8
            if length == 1:
                extended = f.read(8)
                if len(extended) < 8:
                    return "ends too early"
                length, smallest = struct.unpack(">Q", extended)[0], 16
            if length < smallest:
                # Padding after the last part is common and harmless.
                if at and not kind.strip(b"\0"):
                    return None
                return "has a part with an impossible size"
            if at + length > size:
                return "ends too early"
            at += length
    return None if at else "ends too early"


def _riff(path):
    with open(path, "rb") as f:
        head = f.read(8)
    if len(head) < 8 or head[:4] not in (b"RIFF", b"RF64"):
        return "does not start like a file of this type"
    stated = struct.unpack("<I", head[4:])[0]
    # Files over 4 GB cannot state their length here, so only smaller ones are checked.
    if head[:4] == b"RIFF" and path.stat().st_size < 2**32 and stated + 8 > path.stat().st_size:
        return "ends too early"
    return None


# Real kinds of BMP and TIFF that the picture decoder does not know.
UNSUPPORTED = (b"BA", b"MM\x00+")


@contextlib.contextmanager
def _quiet():
    """Keep the decoder's own complaints off the screen. Ours say what matters."""
    try:
        keep = os.dup(2)
    except OSError:  # no console to protect
        yield
        return
    try:
        with open(os.devnull, "w") as nowhere:
            os.dup2(nowhere.fileno(), 2)
        yield
    finally:
        os.dup2(keep, 2)
        os.close(keep)


def _picture(path):
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        return None
    try:
        with _quiet(), warnings.catch_warnings():
            warnings.simplefilter("ignore")  # odd metadata is not damage
            with Image.open(path) as im:
                for frame in range(getattr(im, "n_frames", 1)):
                    im.seek(frame)
                    im.load()
    except Image.DecompressionBombError:
        return None  # very large, not broken
    except UnidentifiedImageError:
        with open(path, "rb") as f:
            if f.read(4).startswith(UNSUPPORTED):
                return None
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
    elif ext in BOX_TYPES:
        check = _boxes
    elif ext in RIFF_TYPES:
        check = _riff
    else:
        return None
    try:
        if path.stat().st_size == 0:
            return "is empty"
        return check(path)
    except Exception:  # a damaged file can make a parser fail in any way
        return "cannot be read all the way through"
