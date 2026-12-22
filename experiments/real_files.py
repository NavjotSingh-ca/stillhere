"""How do the format checks do on files from real cameras and phones?

    git clone --depth 1 https://github.com/ianare/exif-samples
    git clone --depth 1 https://github.com/drewnoakes/metadata-extractor-images
    uv run python experiments/real_files.py exif-samples metadata-extractor-images

Folders of deliberately broken images are left out. Each file that passes is
then cut at a random point (keeping at least a tenth) and checked again.
"""

import collections
import random
import re
import sys
import tempfile
from pathlib import Path

from stillhere.formats import BOX_TYPES, PIL_TYPES, RIFF_TYPES, problem

CHECKED = PIL_TYPES | BOX_TYPES | RIFF_TYPES | {".png"}
BROKEN_ON_PURPOSE = re.compile(r"ImageTestSuite|bmpsuite|pngsuite", re.I)


def main(roots):
    rng = random.Random(1)
    seen, cut_noticed, flagged = collections.Counter(), collections.Counter(), []
    whole = collections.Counter()
    with tempfile.TemporaryDirectory() as temp:
        for root in roots:
            for path in sorted(Path(root).rglob("*")):
                kind = path.suffix.lower()
                if kind not in CHECKED or ".git" in path.parts or not path.is_file():
                    continue
                if BROKEN_ON_PURPOSE.search(str(path)):
                    continue
                seen[kind] += 1
                if why := problem(path):
                    flagged.append(f"{path}: {why}")
                    continue
                data = path.read_bytes()
                copy = Path(temp, "cut" + kind)
                copy.write_bytes(data[: rng.randrange(len(data) // 10, len(data))])
                whole[kind] += 1
                cut_noticed[kind] += problem(copy) is not None
    print("| Type | Files | Flagged | Cut copies noticed |")
    print("| --- | --- | --- | --- |")
    for kind in sorted(seen):
        print(f"| {kind[1:]} | {seen[kind]} | {seen[kind] - whole[kind]} | "
              f"{cut_noticed[kind]} of {whole[kind]} |")
    print(f"| all | {sum(seen.values())} | {len(flagged)} | "
          f"{sum(cut_noticed.values())} of {sum(whole.values())} |")
    print("\n".join(flagged))


if __name__ == "__main__":
    main(sys.argv[1:])
