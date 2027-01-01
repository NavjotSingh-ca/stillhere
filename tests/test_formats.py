"""Damage that a disk or a memory card does, found without knowing the file from before."""

import io
import random
import struct

import pytest

from stillhere.formats import SECTOR, problem

Image = pytest.importorskip("PIL.Image")


def photo(**more):
    out = io.BytesIO()
    Image.effect_noise((900, 700), 50).convert("RGB").save(out, "JPEG", quality=85, **more)
    return out.getvalue()


JPEG, PROGRESSIVE, RESTARTS = photo(), photo(progressive=True), photo(restart_marker_rows=1)


def say(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    return problem(tmp_path / name)


@pytest.mark.parametrize("data", [JPEG, PROGRESSIVE, RESTARTS], ids=["plain", "prog", "restart"])
@pytest.mark.parametrize("filler", [b"\0", b"\xff"], ids=["zeros", "ones"])
def test_one_lost_sector_of_a_photo_is_noticed(tmp_path, data, filler):
    assert say(tmp_path, "a.jpg", data) is None
    rng = random.Random(1)
    for _ in range(40):
        at = rng.randrange(4, len(data) // SECTOR - 1) * SECTOR
        broken = data[:at] + filler * SECTOR + data[at + SECTOR :]
        assert say(tmp_path, "a.jpg", broken)


@pytest.mark.parametrize("data", [JPEG, PROGRESSIVE], ids=["plain", "prog"])
def test_a_photo_with_something_else_in_the_middle(tmp_path, data):
    rng = random.Random(1)
    for _ in range(20):
        at = rng.randrange(1, len(data) // 4096 - 1) * 4096
        broken = data[:at] + rng.randbytes(4096) + data[at + 4096 :]
        assert say(tmp_path, "a.jpg", broken)


def test_zeros_that_are_part_of_a_healthy_photo(tmp_path):
    # A blank page packed as small as possible is little else than zeros.
    for size in ((3000, 2000), (5000, 7000)):
        for mode in ("L", "RGB"):
            out = io.BytesIO()
            Image.new(mode, size, "white").save(out, "JPEG", optimize=True)
            assert say(tmp_path, "a.jpg", out.getvalue()) is None
    # Cameras leave empty room in the notes before the picture, and phones put things behind it.
    notes = b"\xff\xe1" + (9002).to_bytes(2, "big") + bytes(9000)
    padded = JPEG[:2] + notes + JPEG[2:] + bytes(8192) + b"anything"
    assert say(tmp_path, "a.jpg", padded) is None


def test_a_photo_from_an_iphone(tmp_path):
    def box(kind, content):
        return (len(content) + 8).to_bytes(4, "big") + kind + content

    data = random.Random(1).randbytes(20000)
    start = box(b"ftyp", b"heic") + box(b"meta", bytes(3000))
    whole = start + box(b"mdat", data)
    assert say(tmp_path, "a.heic", whole) is None
    at = 20 * SECTOR
    assert say(tmp_path, "a.heic", whole[:at] + bytes(SECTOR) + whole[at + SECTOR :])
    assert say(tmp_path, "a.heic", box(b"ftyp", b"heic") + box(b"mdat", data))
    # A film without its index cannot be played.
    assert say(tmp_path, "a.mov", box(b"ftyp", b"qt  ") + box(b"mdat", data)) == \
        "has lost the part that says what is in it"


@pytest.mark.parametrize("order", ["<", ">"])
def test_a_raw_photo(tmp_path, order):
    pixels = random.Random(1).randbytes(300_000)
    entries = [(0x0111, 4, 1, 200), (0x0117, 4, 1, len(pixels))]
    head = (b"II" if order == "<" else b"MM") + struct.pack(order + "HI", 42, 8)
    table = struct.pack(order + "H", len(entries)) + b"".join(
        struct.pack(order + "HHII", *entry) for entry in entries) + bytes(4)
    whole = (head + table).ljust(200, b"\0") + pixels
    assert say(tmp_path, "a.nef", whole) is None
    assert say(tmp_path, "a.nef", whole[:-1000]) == "ends too early"
    assert say(tmp_path, "a.nef", whole[:100_352] + bytes(len(whole) - 100_352)) == \
        "the last part is empty"
    assert say(tmp_path, "a.nef", bytes(5000) + whole[5000:]) == "the first part is empty"
    assert say(tmp_path, "a.raf", b"FUJIFILMCCD-RAW " * 9000) is None  # another kind of raw
    assert say(tmp_path, "a.nef", b"no camera at all" * 9000) == "does not start like a raw photo"


def test_songs_and_silence(tmp_path):
    song = (b"\xff\xfb\x90\x64" + random.Random(1).randbytes(413)) * 720
    assert say(tmp_path, "a.mp3", song) is None
    assert say(tmp_path, "a.mp3", song + bytes(100)) is None
    assert say(tmp_path, "a.mp3", song[:102_400] + bytes(200_000)) == "the last part is empty"
    size = 300_000
    quiet = b"RIFF" + struct.pack("<I", size + 4) + b"WAVE" + bytes(size)
    assert say(tmp_path, "a.wav", quiet) is None
