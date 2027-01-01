"""Songs, films and archives, built here piece by piece."""

import random
import struct
import zlib

import pytest

from stillhere import media
from stillhere.formats import problem

NOISE = random.Random(1).randbytes(60_000)


def seven_zip():
    table = b"a table of contents"
    start = struct.pack("<QQI", len(NOISE), len(table), zlib.crc32(table))
    head = b"7z\xbc\xaf\x27\x1c\0\4" + struct.pack("<I", zlib.crc32(start)) + start
    return head + NOISE + table


def rar5():
    def block(kind, data=b""):
        body = bytes([kind, 2 if data else 0]) + (number(len(data)) if data else b"")
        rest = number(len(body)) + body
        return struct.pack("<I", zlib.crc32(rest)) + rest + data

    def number(value):
        out = b""
        while value > 0x7F:
            out, value = out + bytes([value & 0x7F | 0x80]), value >> 7
        return out + bytes([value])

    return b"Rar!\x1a\x07\x01\x00" + block(1) + block(2, NOISE) + block(5)


def rar4():
    def block(kind, data=b""):
        rest = struct.pack("<BHHI", kind, 0x8000, 11, len(data))
        return struct.pack("<H", zlib.crc32(rest) & 0xFFFF) + rest + data

    return b"Rar!\x1a\x07\x00" + block(0x73) + block(0x74, NOISE) + block(0x7B)


def ogg():
    out = b""
    for number in range(4):
        data = NOISE[number * 9000 : number * 9000 + 255 * 30 + 10]
        page = struct.pack("<4sBBqIIIB", b"OggS", 0, 0, number, 7, number, 0, 31)
        page += bytes([255] * 30 + [10]) + data
        out += page[:22] + struct.pack("<I", media._ogg_checksum(page)) + page[26:]
    return out


def flac():
    def frame(number):
        head = bytes([0xFF, 0xF8, 0xC9, 0x18, number])
        check = 0
        for byte in head:
            check ^= byte
            for _ in range(8):
                check = (check << 1 ^ 7) & 0xFF if check & 0x80 else check << 1
        sound = NOISE[number * 700 : number * 700 + 700].replace(b"\xff", b"\xfe")
        return head + bytes([check]) + sound

    count = 60 * 4096
    about = struct.pack(">HH", 4096, 4096) + bytes(6) + (44100 << 44 | count).to_bytes(8, "big")
    return b"fLaC\x80\0\0\x22" + about + bytes(16) + b"".join(map(frame, range(60)))


def mkv():
    return (b"\x1a\x45\xdf\xa3\x84junk" + b"\x18\x53\x80\x67\x01"
            + len(NOISE).to_bytes(7, "big") + NOISE)


def mp3():
    frame = b"\xff\xfb\x90\x64" + NOISE[:413].replace(b"\xff", b"\xfe")
    note = frame[:36] + b"Xing" + struct.pack(">III", 3, 200, 417 * 200) + frame[52:]
    return b"ID3\4\0\0\0\0\1\0" + bytes(128) + note + frame * 199 + b"TAG" + bytes(125)


def photoshop():
    part = struct.pack(">I", 20_000) + NOISE[:20_000]
    return b"8BPS\0\1" + bytes(20) + bytes(4) + part + part + b"\0\0" + NOISE[:9]


MADE = {
    "a.7z": seven_zip(), "five.rar": rar5(), "four.rar": rar4(), "a.ogg": ogg(), "a.flac": flac(),
    "a.mkv": mkv(), "a.mp3": mp3(), "a.psd": photoshop(),
}


@pytest.mark.parametrize("name", MADE)
def test_whole_cut_and_something_else(tmp_path, name):
    path, data = tmp_path / name, MADE[name]
    path.write_bytes(data)
    assert problem(path) is None
    for part in (0.2, 0.6, 0.9):
        path.write_bytes(data[: int(len(data) * part)])
        assert problem(path), part
    path.write_bytes(NOISE)
    assert problem(path)


@pytest.mark.parametrize("name, at", [("a.ogg", 15_000), ("a.7z", 20), ("a.7z", -5),
                                      ("five.rar", 12)])
def test_one_wrong_bit_where_the_file_has_a_checksum(tmp_path, name, at):
    data = bytearray(MADE[name])
    data[at] ^= 4
    (tmp_path / name).write_bytes(data)
    assert "checksum" in problem(tmp_path / name)
