"""What can repair data put right, and what does it cost?

Makes a 20 MB file of random bytes, protects it at several strengths, damages it
and repairs it. Damage is either one unbroken run (a bad patch on a disk) or
single bytes scattered at random. Fixed seed.
"""

import hashlib
import random
import tempfile
import time
from pathlib import Path

from stillhere import recovery

SIZE = 20_000_000
TRIALS = 20


def survives(folder, data, parity_file, sha256, damaged):
    path = Path(folder, "damaged")
    path.write_bytes(damaged)
    return recovery.rebuild(parity_file, [path], Path(folder, "out"), sha256, len(data))


def main():
    rng = random.Random(1)
    data = rng.randbytes(SIZE)
    sha256 = hashlib.sha256(data).hexdigest()
    block = recovery.layout(SIZE, 10)[0]
    print(f"20 MB file, {block}-byte blocks, {TRIALS} trials for each kind of damage")
    print("| Strength | Extra room | Time to make | One bad run | Scattered bad bytes |")
    print("| --- | --- | --- | --- | --- |")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "file")
        source.write_bytes(data)
        for percent in (5, 10, 20):
            parity_file = Path(folder, f"{percent}.rs")
            started = time.time()
            assert recovery.make(source, parity_file, sha256, SIZE, percent)
            took = time.time() - started
            run = int(SIZE * percent / 100 * 0.9)
            scattered = SIZE // block * percent // 100 // 2
            results = []
            for kind in ("run", "scattered"):
                good = 0
                for _ in range(TRIALS):
                    damaged = bytearray(data)
                    if kind == "run":
                        start = rng.randrange(SIZE - run)
                        damaged[start : start + run] = bytes(run)
                    else:
                        for _ in range(scattered):
                            damaged[rng.randrange(SIZE)] ^= 0xFF
                    good += survives(folder, data, parity_file, sha256, damaged)
                results.append(good)
            extra = parity_file.stat().st_size / SIZE
            print(f"| {percent}% | {extra:.1%} | {took:.1f} s | "
                  f"{run / 1e6:.1f} MB: {results[0]}/{TRIALS} | "
                  f"{scattered} bytes: {results[1]}/{TRIALS} |")


if __name__ == "__main__":
    main()
