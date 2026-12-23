# stillhere

[![tests](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/tests.yml/badge.svg)](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/tests.yml)
[![download](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/download.yml/badge.svg)](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/download.yml)

**Find out your photos and documents are damaged while you still have a good copy.**

For people who keep a folder of things they cannot replace, and a backup of it.

Files can break without any warning: a failing disk, a bad cable, an interrupted
copy. You find out years later, after the damaged file has replaced the good one
in every backup.

```console
$ stillhere check ~/Photos
DAMAGED (1):
  2019/cat.jpg: its contents changed, but its size and date did not

2 unchanged, 0 new.
Do not copy this folder over your backup yet. To bring files back:
  stillhere repair FOLDER BACKUP
If you changed or deleted a file on purpose:
  stillhere accept FOLDER FILE     (or --all)

$ stillhere repair ~/Photos /media/backup/Photos
Restored (1):
  2019/cat.jpg
```

## Why opening the file is not enough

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

## Get it

**Without installing anything else:** download the file for Windows, macOS or
Linux from the [latest release](https://github.com/NavjotSingh-ca/stillhere/releases/latest), unpack it and open `stillhere`. It is
not signed with a paid certificate, so your computer may warn you the first time;
`HOW-TO-OPEN.txt` inside says what to do.

![The stillhere window after a check found a damaged photo](docs/window.png)

1. Choose your folder and press **Check**. Do this before every backup.
2. If something is damaged, choose your backup and press **Repair**.

**With Python 3.10 or newer**, from a copy of this repository:

```sh
pip install '.[photos]'
stillhere window                  # the window above
stillhere check FOLDER            # run it before every backup
stillhere verify FOLDER BACKUP    # is the backup complete and exact?
stillhere repair FOLDER BACKUP    # bring back damaged or missing files
stillhere accept FOLDER FILE      # "I changed or deleted that on purpose"
```

Without `[photos]` it has no dependencies, and only skips opening pictures other
than PNG. Nothing is sent anywhere.

## What it reports

| It says | Meaning |
| --- | --- |
| DAMAGED | Bytes changed but size and date did not, the file became empty, or it fails its own format's check |
| CHANGED | A photo, video or sound file is different. These are rarely edited in place, so look at it |
| MISSING | A recorded file is gone (moved and renamed files are recognised) |
| Changed on purpose | Another kind of file was edited normally. It is recorded as it is now |

`repair` leaves CHANGED files alone unless you add `--changed`. `accept` also takes
a folder name. `accept --all` does not accept a damaged file that could still be
repaired; that takes its name, or `--damaged-too` (the window asks a second time). Files that the operating system rewrites by itself, such as
`.DS_Store` and `Thumbs.db`, are ignored.

## What it promises

- `check` never changes your files. It writes one record, `.stillhere.tsv`, in
  the folder and keeps the one from before the last change as `.stillhere.tsv.old`.
- `repair` only uses a copy whose bytes match the record exactly. The damaged
  file is moved to `.stillhere-damaged/`, not deleted.
  A test does random harm to a folder and its backup 1,000 times and checks that
  nothing is lost and everything the backup still holds comes back.
- The record ends with its own fingerprint, so a damaged record is noticed
  instead of being believed.
- The record is plain text, so you can check it without this program.

## What it cannot do

- Damage that happened before the first `check` is only found if the file's own
  format shows it.
- It cannot repair anything without a good copy, and it cannot tell whether your
  backup is on a different disk. Keep it on one.
- Files that a cloud service keeps "online only" are downloaded when checked.
- It has not been tried on an Apple Photos library, where many files are rewritten
  by the app itself. Expect noise there.
- A program that edits a file and puts the old date back looks like damage.
- A photo app that writes tags into your pictures will make them show as CHANGED.
- PDF checks only notice a wrong start or a missing end. MP4, MOV, HEIC, WAV and
  AVI checks only notice a file that is cut short or starts wrongly.
- Password-protected files inside a zip are not opened.

## Speed

On the development machine (4 cores), with the files already in memory, a 2.9 GB
collection of 10,911 pictures and other files took 75 seconds the first time,
when every new file is also opened, and 4 seconds the next time. 100,000 small
unchanged files took under 6 seconds. Every file is read in full each time, so
for large libraries the speed of your disk decides.

## Should you use this?

Recording fingerprints to catch damage is an old and good idea, and other tools
do it. If you are at home in a terminal, look at
[chkbit](https://github.com/laktak/chkbit), a maintained tool for exactly that,
or [hashdeep](https://github.com/jessek/hashdeep).
[par2](https://github.com/Parchive/par2cmdline) can rebuild a damaged file
without a second copy.

`stillhere` is for when you want one small thing that says in plain words what is
wrong, holds on to the good fingerprint until you say a change was meant, brings
files back from your backup only when they match exactly, and has a window with
buttons. It is new, and has not yet been used on many people's libraries. Keep
your backups.

## Help

Something flagged that is fine, or missed that is broken? That is the most useful
report there is: [open an issue](https://github.com/NavjotSingh-ca/stillhere/issues/new/choose).
See [CONTRIBUTING.md](CONTRIBUTING.md). MIT licence.
