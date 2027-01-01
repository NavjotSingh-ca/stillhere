"""Ask a file whether it is whole, using only what the file itself holds.

Each checker returns None (nothing wrong found) or a short reason.
None does not mean "undamaged": most formats cannot prove that. See
experiments/measure.py for how much each one misses.
"""

import contextlib
import hashlib
import os
import struct
import warnings
import zipfile
import zlib
from pathlib import Path

from . import media

ZIP_TYPES = {".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub"}
PIL_TYPES = {".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".webp", ".bmp"}
BOX_TYPES = {".mp4", ".mov", ".m4v", ".m4a", ".3gp", ".heic", ".heif", ".avif", ".cr3"}
RIFF_TYPES = {".wav", ".avi"}
RAW_TYPES = {".cr2", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf"}
CHUNK = 1 << 20
SECTOR = 512  # the smallest piece that a disk or a memory card loses

# Photos, video and sound: files that people keep and seldom change in place.
KEEPSAKES = (PIL_TYPES | BOX_TYPES | RIFF_TYPES) | {
    ".png", ".mts", ".mp3", ".flac", ".aac", ".ogg", ".opus", ".mkv", ".webm",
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
    with open(path, "rb") as f:
        if f.read(8) == LOCKED and path.suffix.lower() not in {".zip", ".epub"}:
            return None  # an Office file with a password is another kind of file altogether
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
    """Every part must be whole. Something else may follow; programs pass over that."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        data, first = f.read(CHUNK), True
        while first or data.startswith(b"\x1f\x8b"):
            unpack = zlib.decompressobj(wbits=31)  # checks the checksum too
            while not unpack.eof:
                if not data:
                    return "ends too early" if size > 2 else "is empty"
                unpack.decompress(data, CHUNK)
                while unpack.unconsumed_tail and not unpack.eof:
                    unpack.decompress(unpack.unconsumed_tail, CHUNK)
                data = unpack.unused_data if unpack.eof else f.read(CHUNK)
            data, first = data if len(data) > 1 else data + f.read(CHUNK), False
    return None


def _pdf(path):
    with open(path, "rb") as f:
        if b"%PDF-" not in f.read(1024):
            return "does not start like a PDF"
        at = f.seek(0, 2)
        end = b""
        # Some programs fill up the end with zeros, which do not count.
        while at and len(end.rstrip(b"\0")) < 2048:
            at = max(0, at - CHUNK)
            f.seek(at)
            end = f.read(CHUNK) + end
            if len(end) > 8 * CHUNK:
                break
        if b"%%EOF" not in end.rstrip(b"\0")[-2048:]:
            return "ends too early"
    return None


def _emptied(data, start, end):
    """Did a disk lose whole sectors of data[start:end]?

    A bad sector, or a copy that was cut off, often leaves nothing but zeros (on memory
    cards: ones), from one sector's edge to another's. Compressed pictures do hold runs
    of zeros now and then, but those start and stop anywhere.
    """
    for filler in (b"\0", b"\xff"):
        run = filler * SECTOR
        at = data.find(run, start, end)
        while at >= 0:
            stop = at + SECTOR
            while data.startswith(run, stop) and stop < end:
                stop += SECTOR
            while stop < end and data[stop] == filler[0]:
                stop += 1
            stop = min(stop, end)
            edge = -(-at // SECTOR) * SECTOR
            if edge - at <= 3 and stop - edge >= SECTOR and (stop == end or stop % SECTOR <= 3):
                return True
            at = data.find(run, stop, end)
    return False


def _empty_end(path):
    """Is the last part of a compressed file nothing but zeros, from a sector's edge on?"""
    size = path.stat().st_size
    if size < 2 * LONG_END:
        return False
    with open(path, "rb") as f:
        f.seek(size - LONG_END)
        if f.read(LONG_END).strip(b"\0"):
            return False
        # Find where the zeros begin.
        at = size - LONG_END
        while at > 0:
            step = min(at, LONG_END)
            f.seek(at - step)
            block = f.read(step).rstrip(b"\0")
            if block:
                start = at - step + len(block)
                return -start % SECTOR <= 3
            at -= step
    return True


LONG_END = 1 << 16


def _jpeg(path):
    if reason := _picture(path):
        return reason
    data = path.read_bytes()
    at, start = 2, None  # start: where the picture itself begins
    while at + 2 <= len(data):
        if data[at] != 0xFF:
            # Between the parts there is nothing else, but only damage to the picture
            # itself counts: odd things before it do not hurt.
            return "a part of the picture is overwritten" if start else None
        mark = data[at + 1]
        if mark == 0xFF:
            at += 1
            continue
        if mark == 0xD9:
            break
        if start and mark not in PARTS:
            return "a part of the picture is overwritten"
        if mark == 0x01 or 0xD0 <= mark <= 0xD7:
            at += 2
            continue
        at += 2 + int.from_bytes(data[at + 2 : at + 4], "big")
        if mark == 0xDA:
            start = start or at
            at = _end_of_scan(data, at)
    if start and _emptied(data, start, min(at, len(data))):
        return "a part of the picture is empty"
    return None


def picture_print(path):
    """A fingerprint of a JPEG's picture alone, without the notes around it.

    Photo programs write tags, titles and stars into the file. That changes the file,
    but not what this covers. None if it is not a JPEG, or an unusual one.
    """
    if path.suffix.lower() not in {".jpg", ".jpeg"}:
        return None
    data = path.read_bytes()
    if data[:2] != b"\xff\xd8":
        return None
    seen, at = hashlib.sha256(), 2
    while at + 2 <= len(data) and data[at] == 0xFF:
        mark = data[at + 1]
        if mark == 0xFF:
            at += 1
            continue
        if mark == 0xD9:
            return seen.hexdigest()
        stop = at + 2 + int.from_bytes(data[at + 2 : at + 4], "big")
        if mark == 0xDA:
            stop = _end_of_scan(data, stop)
        if mark != 0xFE and not 0xE0 <= mark <= 0xEF:  # not a note
            seen.update(data[at:stop])
        at = stop
    return None


# What may follow a piece of picture data: tables, the next piece, notes.
PARTS = {0xC4, 0xCC, 0xDA, 0xDB, 0xDC, 0xDD, 0xFE, *range(0xE0, 0xF0)}


def _end_of_scan(data, at):
    while (at := data.find(b"\xff", at)) >= 0 and at + 1 < len(data):
        after = data[at + 1]
        if after == 0xFF:
            at += 1
        elif after == 0 or 0xD0 <= after <= 0xD7:
            at += 2
        else:
            return at
    return len(data)


def _raw(path):
    """Most raw photos are TIFF files: a list says where each piece of the picture is."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(8)
        order = {b"II": "<", b"MM": ">"}.get(head[:2])
        if not head.strip(b"\0"):
            return "the first part is empty"
        if not order:
            return None if head.startswith(OTHER_RAW) else "does not start like a raw photo"
        if struct.unpack(order + "H", head[2:4])[0] == 43:
            return None  # one of over 4 GB
        lists, seen = [struct.unpack(order + "I", head[4:])[0]], set()
        while lists and len(seen) < 50:
            at = lists.pop()
            if at in seen or not at:
                continue
            seen.add(at)
            if at + 2 > size:
                return "ends too early"
            f.seek(at)
            count = struct.unpack(order + "H", f.read(2))[0]
            entries = f.read(12 * count + 4)
            if len(entries) < 12 * count:
                return "ends too early"
            kinds = [struct.unpack_from(order + "H", entries, n * 12 + 2)[0] for n in range(count)]
            if any(kind > 18 for kind in kinds):
                continue  # not a list after all: some cameras point to other things
            places = {}
            for number in range(count):
                tag, kind, many = struct.unpack_from(order + "HHI", entries, number * 12)
                if tag not in PLACES or kind not in (3, 4, 13) or many > 100_000:
                    continue
                form = f"{order}{many}{'H' if kind == 3 else 'I'}"
                length = struct.calcsize(form)
                if length <= 4:
                    places[tag] = struct.unpack_from(form, entries, number * 12 + 8)
                    continue
                where = struct.unpack_from(order + "I", entries, number * 12 + 8)[0]
                f.seek(where)
                block = f.read(length)
                if len(block) < length:
                    return "ends too early"
                places[tag] = struct.unpack(form, block)
            lists += places.get(SUBLISTS, ())
            if len(entries) == 12 * count + 4:
                lists.append(struct.unpack_from(order + "I", entries, 12 * count)[0])
            for starts, lengths in PIECES:
                pairs = zip(places.get(starts, ()), places.get(lengths, ()), strict=False)
                if any(start < size < start + length for start, length in pairs):
                    return "ends too early"
                if any(size <= start < NOWHERE for start in places.get(starts, ())):
                    return "ends too early"
    return None


LOCKED = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
OTHER_RAW = (b"FUJIFILM", b"FOVb", b"\0MRM", b"IIII")
SUBLISTS, NOWHERE = 0x014A, 0xFFFFFFFF
PIECES = ((0x0111, 0x0117), (0x0144, 0x0145), (0x0201, 0x0202))  # strips, tiles, preview
PLACES = {SUBLISTS, *(tag for pair in PIECES for tag in pair)}


def _boxes(path):
    """MP4, MOV and HEIC files are a chain of parts that each state their length."""
    with open(path, "rb") as f:
        kinds, pictures = set(), f.read(12)[8:] in {b"heic", b"heix", b"mif1", b"msf1", b"hevc"}
    index = {b"meta"} if pictures else {b"moov", b"moof", b"meta"}
    size = path.stat().st_size
    at = 0
    with open(path, "rb") as f:
        while size - at >= 8:
            f.seek(at)
            length, kind = struct.unpack(">I4s", f.read(8))
            if at == 0 and kind not in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}:
                return "does not start like a video or photo of this type"
            if not kind.strip(b"\0"):  # padding after the last part is common and harmless
                break
            kinds.add(kind)
            if length == 0:  # "runs to the end of the file"
                break
            smallest = 8
            if length == 1:
                extended = f.read(8)
                if len(extended) < 8:
                    return "ends too early"
                length, smallest = struct.unpack(">Q", extended)[0], 16
            if length < smallest:
                return "has a part with an impossible size"
            if at + length > size:
                return "ends too early"
            if pictures and kind == b"mdat" and length <= MOST_AT_ONCE:
                f.seek(at + smallest)
                before = (at + smallest) % SECTOR  # keep the edges of the sectors in place
                if _emptied(b"." * before + f.read(length - smallest), before,
                            before + length - smallest):
                    return "a part of the picture is empty"
            at += length
    if not at:
        return "ends too early"
    return None if kinds & index else "has lost the part that says what is in it"


MOST_AT_ONCE = 1 << 28


def _riff(path):
    with open(path, "rb") as f:
        head = f.read(8)
    if len(head) < 8 or head[:4] not in (b"RIFF", b"RF64"):
        return "does not start like a file of this type"
    stated = struct.unpack("<I", head[4:])[0]
    if stated > 0xFFFFFF00:  # noted before the recording was over, and never put right
        return None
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


def _nothing(path):
    return None


OTHERS = {
    ".7z": media.seven_zip, ".rar": media.rar, ".ogg": media.ogg, ".oga": media.ogg,
    ".opus": media.ogg, ".flac": media.flac, ".mkv": media.mkv, ".webm": media.mkv,
    ".mp3": media.mp3, ".psd": media.photoshop, ".psb": media.photoshop,
}


def _really(path, ext):
    """What kind of picture or film this is, whatever its name says.

    Phones, chat programs and websites often save a photo under the wrong ending.
    """
    if ext not in PIL_TYPES | BOX_TYPES | RAW_TYPES | {".png"}:
        return ext
    with open(path, "rb") as f:
        head = f.read(12)
    if head[4:8] == b"ftyp":
        return ext if ext in BOX_TYPES else ".heic"
    if head[:4] == b"RIFF" and head[8:] == b"WEBP":
        return ".webp"
    for start, kind in ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG", ".png"), (b"GIF8", ".gif")):
        if head.startswith(start):
            return ".jpg" if kind == ".jpg" and ext == ".jpeg" else kind
    return ext


def problem(path):
    """Return why the file at `path` is broken, or None if nothing was found."""
    path = Path(path)
    try:
        ext = _really(path, path.suffix.lower())
    except OSError:
        return "cannot be read all the way through"
    if ext in OTHERS:
        check = OTHERS[ext]
    elif ext == ".png":
        check = _png
    elif ext in ZIP_TYPES:
        check = _zip
    elif ext in {".gz", ".tgz"}:
        check = _gzip
    elif ext == ".pdf":
        check = _pdf
    elif ext in {".jpg", ".jpeg"}:
        check = _jpeg
    elif ext in PIL_TYPES:
        check = _picture
    elif ext in RAW_TYPES:
        check = _raw
    elif ext in BOX_TYPES:
        check = _boxes
    elif ext in RIFF_TYPES:
        check = _riff
    elif ext in KEEPSAKES:
        check = _nothing
    else:
        return None
    try:
        if path.stat().st_size == 0:
            return "is empty"
        if reason := check(path):
            return reason
        # Black pictures and silence are zeros too, but only where nothing is compressed.
        if ext in KEEPSAKES - {".bmp", ".tif", ".tiff", ".wav", ".avi"} and _empty_end(path):
            return "the last part is empty"
        return None
    except Exception:  # a damaged file can make a parser fail in any way
        return "cannot be read all the way through"
