# What was measured

Every table here can be made again with the scripts in `experiments/`.

## Why opening a file is not enough

We flipped one random bit in a file, 1000 times per file type, and asked
whether the file could tell from its own contents:

| File type | One flipped bit noticed, out of 1000 |
| --- | --- |
| png | 1000 |
| gz | 997 |
| docx | 992 |
| gif | 438 |
| webp | 379 |
| jpg | 23 |
| tif | 1 |
| bmp | 0 |

So most damaged JPEG photos still open without complaint. That is why
`stillhere` also keeps a fingerprint (SHA-256) of every file, which changes when
any bit does. Reproduce the table with `uv run python experiments/measure.py`
(one synthetic sample per type, fixed seed; real files and other decoder
versions will give different numbers).

Files that were cut off, as an interrupted copy leaves them, are easier: in the
same experiment all 1000 cut copies of every type above were noticed.

On files from real cameras and phones (two public collections, deliberately
broken test images left out), 596 pictures and videos were checked. Three were
flagged: a cut-off JPEG, a file that had crashed another program, and one unusual
JPEG that the picture library cannot open. Of copies cut at a random point, 551
of 593 were noticed. Most of the misses were TIFFs, and JPEGs where the cut only
took extra data the camera had added after the picture; the fingerprint record
catches those. Reproduce with `experiments/real_files.py`.

## How much repair data can fix

It uses Reed-Solomon arithmetic, as CDs and
[PAR2](https://en.wikipedia.org/wiki/Parchive) do. Bad spots on disks tend to come
[close together](https://pages.cs.wisc.edu/~remzi/Classes/739/Fall2015/Papers/latent-sigmetrics07.pdf),
so neighbouring blocks are put in different groups.

A 20 MB file, 20 tries for each kind of damage (`experiments/repair.py`):

| Strength | Extra room | One unbroken bad patch | Bad bytes scattered everywhere |
| --- | --- | --- | --- |
| 5% | 7% | 0.9 MB: 20/20 fixed | 122 bytes: 12/20 fixed |
| 10% (default) | 12% | 1.8 MB: 20/20 fixed | 244 bytes: 16/20 fixed |
| 20% | 23% | 3.6 MB: 20/20 fixed | 488 bytes: 20/20 fixed |

A repair is only used if the result matches the recorded fingerprint exactly.

On 10,495 files from a public collection of camera and test files, protected at
10%, the repair data took 12.8% more room. 600 files were then damaged and
repaired (`experiments/scale.py`):

| Damage, 150 files each | Restored byte for byte |
| --- | --- |
| One flipped bit | 150 |
| A bad patch of 5% of the file | 150 |
| Three bytes, scattered | 150 |
| Emptied | 76 (small files only; a large one needs a backup) |

If you have backups too, `repair` uses them first, takes the good blocks from a
damaged backup when that is all there is, and with three damaged versions of a
file and no repair data takes what most of them say.

Making repair data takes time: a 1 GB file took about 20 seconds and a 5 GB file about
100 on the development machine, using under 300 MB of memory.

## Speed

On the development machine (4 cores), with the files already in memory, a 2.9 GB
collection of 10,911 pictures and other files took 75 seconds the first time,
when every new file is also opened, and 4 seconds the next time. 100,000 small
unchanged files took under 6 seconds. Every file is read in full each time, so
for large libraries the speed of your disk decides.
