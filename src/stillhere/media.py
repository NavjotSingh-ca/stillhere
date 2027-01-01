"""Checks for songs, films, archives and Photoshop files that go by what is inside them.

Like those in `formats`, each returns None (nothing wrong found) or a short reason, and
gives the file the benefit of the doubt wherever healthy files are known to be odd.
"""

import struct
import zlib

MUCH = 1 << 28  # larger files are not read whole, only their structure is looked at
MIRROR = bytes(int(f"{n:08b}"[::-1], 2) for n in range(256))


def seven_zip(path):
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(32)
        if head[:6] != b"7z\xbc\xaf\x27\x1c":
            return "does not start like a 7z archive"
        check, start = struct.unpack("<I", head[8:12])[0], head[12:32]
        if zlib.crc32(start) != check:
            return "its beginning fails its own checksum"
        where, length, check = struct.unpack("<QQI", start)
        if 32 + where + length > size:
            return "ends too early"
        if length < MUCH:
            f.seek(32 + where)
            if zlib.crc32(f.read(length)) != check:
                return "its table of contents fails its own checksum"
    return None


def _number(data, at):
    """A number as RAR 5 writes it: seven bits at a time."""
    value = shift = 0
    while True:
        byte = data[at]
        value |= (byte & 0x7F) << shift
        at += 1
        shift += 7
        if not byte & 0x80:
            return value, at


def rar(path):
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(8)
        if head[:7] == b"Rar!\x1a\x07\x00":
            return _rar4(f, size)
        if head != b"Rar!\x1a\x07\x01\x00":
            return "does not start like a RAR archive"
        at = 8
        while at < size:
            f.seek(at)
            block = f.read(1 << 16)
            check = struct.unpack("<I", block[:4])[0]
            length, start = _number(block, 4)
            if start + length > len(block):
                if at + start + length > size:
                    return "ends too early"
                f.seek(at)
                block = f.read(start + length)
            if zlib.crc32(block[4 : start + length]) != check:
                return "a part of it fails its own checksum"
            kind, spot = _number(block, start)
            flags, spot = _number(block, spot)
            if flags & 1:
                _, spot = _number(block, spot)
            more = _number(block, spot)[0] if flags & 2 else 0
            at += start + length + more
            if kind in (4, 5):  # the rest is encrypted, or this was the end
                return None
    return "ends too early"


def _rar4(f, size):
    at = 7
    while at + 7 <= size:
        f.seek(at)
        block = f.read(11)
        kind, flags, length = struct.unpack("<BHH", block[2:7])
        if not 0x72 <= kind <= 0x7B or length < 7:
            return "a part of it is overwritten" if at > 7 else "does not start like a RAR archive"
        more = struct.unpack("<I", block[7:11])[0] if flags & 0x8000 or kind == 0x74 else 0
        if kind == 0x74 and flags & 0x100:  # a file of over 4 GB
            f.seek(at + 32)
            more += struct.unpack("<I", f.read(4))[0] << 32
        if kind == 0x7B or (kind == 0x73 and flags & 0x80):  # the end, or encrypted from here
            return None
        at += length + more
    return "ends too early" if at > size else None


def _ogg_checksum(data):
    # The same checksum as zip files use, but with the bits of every byte the other way round.
    found = zlib.crc32(data.translate(MIRROR), 0xFFFFFFFF) ^ 0xFFFFFFFF
    return int(f"{found:032b}"[::-1], 2)


def ogg(path):
    if path.stat().st_size > MUCH:
        return None
    data, at = path.read_bytes(), 0
    if data[:4] != b"OggS":
        return "does not start like an Ogg file"
    while at < len(data):
        if data[at : at + 4] != b"OggS":
            return "a part of it is overwritten" if data[at:].strip(b"\0") else None
        if at + 27 > len(data) or at + 27 + data[at + 26] > len(data):
            return "ends too early"
        start = at + 27 + data[at + 26]
        stop = start + sum(data[at + 27 : start])
        if stop > len(data):
            return "ends too early"
        check = struct.unpack("<I", data[at + 22 : at + 26])[0]
        if _ogg_checksum(data[at : at + 22] + bytes(4) + data[at + 26 : stop]) != check:
            return "a part of it fails its own checksum"
        at = stop
    return None


def _after_tags(data):
    """Where the sound begins: songs may have a title, a cover and so on in front."""
    at = 0
    while data[at : at + 3] == b"ID3" and at + 10 <= len(data):
        a, b, c, d = data[at + 6 : at + 10]
        at += 10 + (a << 21 | b << 14 | c << 7 | d) + (10 if data[at + 5] & 0x10 else 0)
    return at


def _flac_frame(data, at):
    """(number, samples in it, is the number a count of samples?) of a frame, or None."""
    head = data[at : at + 16]
    if len(head) < 16 or head[0] != 0xFF or head[1] & 0xFE != 0xF8 or head[3] & 1:
        return None
    first = head[4]
    more = 0 if first < 0x80 else next((n for n in range(1, 7) if not first << (n + 1) & 0x80), 7)
    number = first if first < 0x80 else first & (0x3F >> more)
    spot = 5
    for _ in range(more):
        number, spot = number << 6 | head[spot] & 0x3F, spot + 1
    sizes, rates = head[2] >> 4, head[2] & 15
    if sizes in (6, 7):
        count = int.from_bytes(head[spot : spot + sizes - 5], "big") + 1
        spot += sizes - 5
    else:
        count = {1: 192, **{n: 576 << (n - 2) for n in range(2, 6)}}.get(
            sizes, 256 << (sizes - 8) if sizes >= 8 else 0)
    spot += {12: 1, 13: 2, 14: 2}.get(rates, 0)
    check = 0
    for byte in head[:spot]:
        check ^= byte
        for _ in range(8):
            check = (check << 1 ^ 0x07) & 0xFF if check & 0x80 else check << 1
    return (number, count, head[1] & 1) if spot < 16 and check == head[spot] else None


def flac(path):
    """Does the last frame reach the end that the beginning promises?"""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(1 << 16)
        f.seek(_after_tags(head))
        head = f.read(42)
        if head[:4] != b"fLaC":
            return "does not start like a FLAC file"
        largest = int.from_bytes(head[10:12], "big")
        total = int.from_bytes(head[21:26], "big") & (1 << 36) - 1
        if not total:
            return None
        reach = min(size, 1 << 20)  # a frame is far smaller
        f.seek(size - reach)
        end = f.read(reach)
    at = len(end)
    while (at := end.rfind(b"\xff", 0, at)) >= 0:
        if frame := _flac_frame(end, at):
            number, count, samples = frame
            reached = (number if samples else number * largest) + count
            return "ends too early" if reached < total else None
    return "the last part holds no sound"


def mkv(path):
    """Matroska and WebM say how long they are."""
    size = path.stat().st_size

    def length(data, at):
        first = data[at]
        more = next((n for n in range(8) if first & 0x80 >> n), 8)
        value = int.from_bytes(data[at : at + more + 1], "big") & (1 << 7 * (more + 1)) - 1
        unknown = value == (1 << 7 * (more + 1)) - 1
        return None if unknown else value, at + more + 1

    with open(path, "rb") as f:
        head = f.read(4096)
    if head[:4] != b"\x1a\x45\xdf\xa3":
        return "does not start like a film of this type"
    first, at = length(head, 4)
    at += first or 0
    if head[at : at + 4] != b"\x18\x53\x80\x67":
        return None
    whole, at = length(head, at + 4)
    return "ends too early" if whole is not None and at + whole > size else None


RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}
KBITS = {  # by (is it MPEG 1?, layer)
    (True, 3): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (True, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (True, 1): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (False, 3): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (False, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (False, 1): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}


def _mp3_frame(data, at):
    """The length of the piece of sound that starts here, or 0."""
    if at + 4 > len(data) or data[at] != 0xFF or data[at + 1] & 0xE0 != 0xE0:
        return 0
    kind, layer = data[at + 1] >> 3 & 3, data[at + 1] >> 1 & 3
    bits, rate, extra = data[at + 2] >> 4, data[at + 2] >> 2 & 3, data[at + 2] >> 1 & 1
    if kind == 1 or not layer or bits in (0, 15) or rate == 3:
        return 0
    kbits = KBITS[kind == 3, layer][bits] * 1000
    if layer == 3:
        return (12 * kbits // RATES[kind][rate] + extra) * 4
    return (72 if layer == 1 and kind != 3 else 144) * kbits // RATES[kind][rate] + extra


def mp3(path):
    size = path.stat().st_size
    with open(path, "rb") as f:
        start = _after_tags(f.read(10))
        f.seek(start)
        data = f.read(1 << 18)
    at = -1
    while (at := data.find(b"\xff", at + 1)) >= 0:
        length = _mp3_frame(data, at)
        if length and (_mp3_frame(data, at + length) or start + at + length >= size):
            break
    else:
        # Random bytes look like this too, but so does a very short or very odd song.
        return "holds no sound" if size > 50_000 else None
    for spot in (at + 36, at + 21, at + 13):  # where most programs note the length
        if data[spot : spot + 4] in (b"Xing", b"Info"):
            flags = int.from_bytes(data[spot + 4 : spot + 8], "big")
            if flags & 2:
                spot += 12 if flags & 1 else 8
                noted = int.from_bytes(data[spot : spot + 4], "big")
                if start + at + noted * 0.98 > size:
                    return "ends too early"
            break
    return None


def photoshop(path):
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(26)
        if head[:4] != b"8BPS" or head[4:6] not in (b"\0\1", b"\0\2"):
            return "does not start like a Photoshop file"
        at = 26
        for wide in (4, 4, 8 if head[5] == 2 else 4):
            f.seek(at)
            length = f.read(wide)
            at += wide + int.from_bytes(length, "big")
            if len(length) < wide or at > size:
                return "ends too early"
    return "ends too early" if at + 2 > size else None
