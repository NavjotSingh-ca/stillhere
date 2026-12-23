"""Repair data: what is needed to put a damaged file right without a second copy.

A file is cut into blocks, and extra "parity" blocks are computed from them with
Reed-Solomon arithmetic (a Cauchy matrix over GF(256)). In a group of k data
blocks with m parity blocks, any m blocks may be lost. Block i belongs to group
i % groups, so damage to neighbouring blocks, which is how disks tend to fail,
is shared out between the groups.

One recovery file holds, in order: MAGIC, the header (length, JSON, SHA-256 of
the JSON), the parity blocks, and the header again with its length last, so that
a bad spot at either end leaves one header readable. The header carries a short
hash of every block, which is how damaged blocks are found.
"""

import hashlib
import json
import os
import shutil
import struct
import tempfile
from pathlib import Path

FOLDER = ".stillhere-recovery"
MAGIC = b"stillhere-recovery 1\n"
GROUP = 128  # most data blocks in one group; with parity, at most 256
HASH = 16  # bytes of SHA-256 kept per block
MEMORY = 256 << 20  # most parity held at once while making repair data


def _tables():
    exp, log = [0] * 512, [0] * 256
    x = 1
    for i in range(255):
        exp[i], log[x] = x, i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    times = [bytes(256)]
    for a in range(1, 256):
        times.append(bytes([0] + [exp[log[a] + log[b]] for b in range(1, 256)]))
    inverse = [0] + [exp[255 - log[a]] for a in range(1, 256)]
    return times, inverse


# TIMES[a] turns a whole block into a times that block, at the speed of C.
TIMES, INVERSE = _tables()


def _factor(parity, data):
    """The Cauchy matrix: how much of data block `data` goes into parity `parity`."""
    return INVERSE[(GROUP + parity) ^ data]


def _short(block):
    return hashlib.sha256(block).digest()[:HASH]


def _number(block):
    return int.from_bytes(block, "little")


def layout(size, percent):
    """Return (block size, data blocks, groups, parity blocks per group)."""
    if size <= GROUP * 4096:
        block = max(1, -(-size // (GROUP * 512))) * 512
    else:
        block = max(8, -(-size // (16384 * 512))) * 512
    count = -(-size // block)
    groups = -(-count // GROUP)
    largest = -(-count // max(1, groups))
    parity = max(4, -(-largest * percent // 100))
    return block, count, groups, parity


def where(root, sha256):
    return Path(root, FOLDER, sha256 + ".rs")


def make(source, target, sha256, size, percent):
    """Write recovery data for `source`, which must still hold `sha256`.

    Returns False, writing nothing, if it does not.
    """
    block, count, groups, parity = layout(size, percent)
    # A huge file is read several times, a few groups each time, so that a long
    # video does not need gigabytes of memory.
    at_once = max(1, MEMORY // (parity * block))
    hashes, parity_hashes, whole = [], [], hashlib.sha256()
    target = Path(target)
    target.parent.mkdir(exist_ok=True)
    # Finished parity waits on disk, not in memory, until the header can be written.
    with tempfile.TemporaryFile(dir=target.parent) as spool, open(source, "rb") as f:
        for first in range(0, max(1, groups), at_once):
            chosen = range(first, min(first + at_once, groups))
            sums = {group: [0] * parity for group in chosen}
            if first == 0:
                wanted = range(count)  # the first time, every block is hashed
            else:
                wanted = (
                    i for start in range(0, count, groups or 1)
                    for i in range(start + chosen.start, min(start + chosen.stop, count))
                )
            for i in wanted:
                f.seek(i * block)
                data = f.read(block)
                if first == 0:
                    whole.update(data)
                data = data.ljust(block, b"\0")
                if first == 0:
                    hashes.append(_short(data))
                group, place = i % groups, i // groups
                if group in sums:
                    for j in range(parity):
                        sums[group][j] ^= _number(data.translate(TIMES[_factor(j, place)]))
            if first == 0:
                f.seek(size)
                if f.read(1) or whole.hexdigest() != sha256:
                    return False
            for group in chosen:
                for total in sums[group]:
                    finished = total.to_bytes(block, "little")
                    parity_hashes.append(_short(finished))
                    spool.write(finished)
        # Later readings are only good if the file held still.
        if at_once < groups:
            f.seek(0)
            again = hashlib.sha256()
            while data := f.read(1 << 20):
                again.update(data)
            if again.hexdigest() != sha256:
                return False
        _write(target, sha256, size, block, parity, hashes, parity_hashes, spool)
    return True


def _write(target, sha256, size, block, parity, hashes, parity_hashes, spool):
    header = json.dumps(
        {
            "sha256": sha256,
            "size": size,
            "block": block,
            "parity": parity,
            "data_hashes": b"".join(hashes).hex(),
            "parity_hashes": b"".join(parity_hashes).hex(),
        }
    ).encode()
    length = struct.pack("<I", len(header))
    sealed = header + hashlib.sha256(header).digest()
    temp = target.with_suffix(".new")
    try:
        with open(temp, "wb") as out:
            out.write(MAGIC + length + sealed)
            spool.seek(0)
            shutil.copyfileobj(spool, out, 1 << 20)
            out.write(sealed + length)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _header(f, ends=(False, True)):
    """Read whichever of the two headers is intact. Returns (header, parity start).

    `ends` says which to try: the one at the start (False), at the end (True).
    """
    end = f.seek(0, os.SEEK_END)
    for at_end in ends:
        place = end - 4 if at_end else len(MAGIC)
        if place < 0:
            break
        f.seek(place)
        raw = f.read(4)
        if len(raw) < 4:
            continue
        length = struct.unpack("<I", raw)[0]
        if length > end:
            continue  # this length is damaged
        if at_end:
            if place - 32 - length < 0:
                continue
            f.seek(place - 32 - length)
        text, seal = f.read(length), f.read(32)
        if hashlib.sha256(text).digest() == seal:
            return json.loads(text), len(MAGIC) + 4 + length + 32
    return None, 0


def sound(recovery, size, percent):
    """Is this repair data whole, and of the strength asked for?"""
    block, _, groups, parity = layout(size, percent)
    try:
        with open(recovery, "rb") as f:
            header, start = _header(f, ends=(False,))
            spare, _ = _header(f, ends=(True,))
            if not header or header != spare:
                return False  # one of the two copies of the index is spoiled
            if header["block"] != block or header["parity"] != parity:
                return False
            hashes = _split(header["parity_hashes"])
            f.seek(start)
            return len(hashes) == groups * parity and all(
                _short(f.read(block)) == expected for expected in hashes
            )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _split(text):
    raw = bytes.fromhex(text)
    return [raw[i : i + HASH] for i in range(0, len(raw), HASH)]


def _read(path, offset, length):
    """One block of a file, or None if the disk cannot give it."""
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            return f.read(length)
    except OSError:
        return None


def _invert(matrix):
    """Gauss-Jordan over GF(256). Every square part of a Cauchy matrix can be inverted."""
    n = len(matrix)
    rows = [bytes(row) + bytes(i == j for j in range(n)) for i, row in enumerate(matrix)]
    for column in range(n):
        pivot = next(r for r in range(column, n) if rows[r][column])
        rows[column], rows[pivot] = rows[pivot], rows[column]
        rows[column] = rows[column].translate(TIMES[INVERSE[rows[column][column]]])
        for r in range(n):
            if r != column and rows[r][column]:
                scaled = rows[column].translate(TIMES[rows[r][column]])
                rows[r] = (_number(rows[r]) ^ _number(scaled)).to_bytes(2 * n, "little")
    return [row[n:] for row in rows]


def rebuild(recovery, sources, target, sha256, size):
    """Put a file back together from whatever is still good.

    Blocks are taken from any of `sources` (the damaged file itself, copies of
    it) that has them intact, and the rest are computed from the parity blocks.
    Returns True only if `target` ends up with exactly the bytes of `sha256`.
    """
    try:
        with open(recovery, "rb") as parity_file:
            header, start = _header(parity_file)
            if not header or header["sha256"] != sha256 or header["size"] != size:
                return False
            block, parity = int(header["block"]), int(header["parity"])
            hashes, parity_hashes = _split(header["data_hashes"]), _split(header["parity_hashes"])
            count = len(hashes)
            groups = -(-count // GROUP)
            if not (
                512 <= block <= 1 << 28
                and 0 < parity <= GROUP
                and count == -(-size // block)
                and len(parity_hashes) == groups * parity
            ):
                return False
            with open(target, "w+b") as out:
                lost = [[] for _ in range(groups)]
                for i in range(count):
                    for source in sources:
                        data = _read(source, i * block, block)
                        if data is not None and _short(data.ljust(block, b"\0")) == hashes[i]:
                            out.seek(i * block)
                            out.write(data.ljust(block, b"\0"))
                            break
                    else:
                        lost[i % groups].append(i // groups)
                for group, missing in enumerate(lost):
                    if not missing:
                        continue
                    good = []
                    for j in range(parity):
                        if len(good) == len(missing):
                            break
                        number = group * parity + j
                        parity_file.seek(start + number * block)
                        data = parity_file.read(block)
                        if _short(data) == parity_hashes[number]:
                            good.append((j, _number(data)))
                    if len(good) < len(missing):
                        return False  # more is lost than the parity can make up
                    rows = [j for j, _ in good]
                    sums = [value for _, value in good]
                    for place in range(-(-(count - group) // groups)):
                        if place in missing:
                            continue
                        out.seek((place * groups + group) * block)
                        data = out.read(block).ljust(block, b"\0")
                        for k, j in enumerate(rows):
                            sums[k] ^= _number(data.translate(TIMES[_factor(j, place)]))
                    solve = _invert([[_factor(j, place) for place in missing] for j in rows])
                    raw = [value.to_bytes(block, "little") for value in sums]
                    for row, place in zip(solve, missing, strict=True):
                        value = 0
                        for factor, part in zip(row, raw, strict=True):
                            value ^= _number(part.translate(TIMES[factor]))
                        out.seek((place * groups + group) * block)
                        out.write(value.to_bytes(block, "little"))
                out.truncate(size)
                out.seek(0)
                whole = hashlib.sha256()
                while data := out.read(1 << 20):
                    whole.update(data)
        return whole.hexdigest() == sha256
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return False


def vote(sources, target, sha256, size):
    """With three or more damaged copies, let each bit be what most of them say.

    This works when the copies are damaged in different places.
    """
    readable = []
    for source in sources:
        try:
            if os.path.getsize(source) == size:
                readable.append(source)
        except OSError:
            continue
    if len(readable) < 3:
        return False
    a, b, c = readable[:3]
    whole = hashlib.sha256()
    try:
        with open(a, "rb") as x, open(b, "rb") as y, open(c, "rb") as z, open(target, "wb") as out:
            while first := x.read(1 << 20):
                p, q, r = _number(first), _number(y.read(1 << 20)), _number(z.read(1 << 20))
                agreed = ((p & q) | (p & r) | (q & r)).to_bytes(len(first), "little")
                whole.update(agreed)
                out.write(agreed)
    except (OSError, OverflowError):
        return False
    return whole.hexdigest() == sha256
