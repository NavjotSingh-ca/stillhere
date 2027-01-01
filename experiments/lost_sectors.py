"""Is damage noticed at the first look, when nothing is known about a file from before?

    git clone --depth 1 https://github.com/ianare/exif-samples
    git clone --depth 1 https://github.com/drewnoakes/metadata-extractor-images
    uv run python experiments/lost_sectors.py exif-samples metadata-extractor-images

Every healthy file is damaged once in each way, somewhere in its last three quarters.
Then each JPEG loses one sector twice more, counted by whether that hit the picture itself.
"""

import collections
import random
import re
import sys
import tempfile
from pathlib import Path

from stillhere.formats import KEEPSAKES, _end_of_scan, problem

BROKEN_ON_PURPOSE = re.compile(r"ImageTestSuite|bmpsuite|pngsuite", re.I)
WAYS = ("cut off", "512 zeros", "4096 zeros", "4096 other bytes", "zeros to the end")


def harm(data, way, rng):
    at = rng.randrange(len(data) // 4096 // 4, (len(data) - 4200) // 4096) * 4096
    if way == "cut off":
        return data[: rng.randrange(len(data) // 10, len(data))]
    if way == "zeros to the end":
        return data[:at] + bytes(len(data) - at)
    size = int(way.split()[0])
    filler = rng.randbytes(size) if "other" in way else bytes(size)
    return data[:at] + filler + data[at + size :]


def picture_part(data):
    """Where the picture itself begins and ends in a JPEG, without the notes around it."""
    at, start = 2, None
    while at + 4 <= len(data) and data[at + 1] != 0xD9:
        scan = data[at + 1] == 0xDA
        at += 2 + int.from_bytes(data[at + 2 : at + 4], "big")
        if scan:
            start = start or at
            at = _end_of_scan(data, at)
    return start, at


def main(roots):
    rng, sectors = random.Random(1), collections.Counter()
    tried, noticed, flagged, files = collections.Counter(), collections.Counter(), [], 0
    with tempfile.TemporaryDirectory() as temp:
        for path in sorted(p for root in roots for p in Path(root).rglob("*")):
            kind = path.suffix.lower()
            if kind not in KEEPSAKES or ".git" in path.parts or not path.is_file() \
                    or BROKEN_ON_PURPOSE.search(str(path)):
                continue
            files += 1
            if why := problem(path):
                flagged.append(f"{path}: {why}")
                continue
            data = path.read_bytes()
            if not 60_000 < len(data) < 40_000_000:
                continue
            tried[kind] += 1
            for way in WAYS:
                copy = Path(temp, "a" + kind)
                copy.write_bytes(harm(data, way, rng))
                noticed[kind, way] += problem(copy) is not None
            if kind != ".jpg":
                continue
            start, end = picture_part(data)
            for _ in range(2):
                at = rng.randrange(len(data) // 4096 // 4, (len(data) - 4200) // 4096) * 4096
                copy.write_bytes(data[:at] + bytes(512) + data[at + 512 :])
                inside = start <= at and at + 512 <= end
                sectors["in" if inside else "outside", problem(copy) is not None] += 1
    print("| Type | Files | " + " | ".join(WAYS) + " |")
    print("| --- " * (len(WAYS) + 2) + "|")
    for kind in sorted(tried):
        print(f"| {kind[1:]} | {tried[kind]} | "
              + " | ".join(str(noticed[kind, way]) for way in WAYS) + " |")
    for where in ("in", "outside"):
        yes, no = sectors[where, True], sectors[where, False]
        print(f"\nOne sector of zeros {where} the picture of a JPEG: {yes} of {yes + no} noticed")
    print(f"\n{files} files, {len(flagged)} flagged as they are:")
    print("\n".join(flagged))


if __name__ == "__main__":
    main(sys.argv[1:])
