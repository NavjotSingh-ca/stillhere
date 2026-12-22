# stillhere

**Find out your photos and documents are damaged while you still have a good copy.**

Files can break without any warning: a failing disk, a bad cable, an interrupted
copy. You find out years later, after the damaged file has replaced the good one
in every backup.

```console
$ stillhere check ~/Photos
DAMAGED (1):
  2019/cat.jpg: its contents changed, but its size and date did not

4211 unchanged, 12 new.
Do not copy this folder over your backup. Repair it first:
  stillhere repair FOLDER BACKUP
If you changed or deleted a file on purpose:
  stillhere accept FOLDER FILE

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

## Use

Needs Python 3.10 or newer. From a copy of this repository:

```sh
pip install '.[photos]'
stillhere check FOLDER            # run it before every backup
stillhere repair FOLDER BACKUP    # bring back damaged or missing files
stillhere accept FOLDER FILE      # "I changed or deleted that on purpose"
```

Without `[photos]` it has no dependencies, and only skips opening pictures other
than PNG. Nothing is sent anywhere.

## What it promises

- `check` never changes your files. It writes one record, `.stillhere.tsv`, in
  the folder and keeps the previous one as `.stillhere.tsv.old`.
- `repair` only uses a copy whose bytes match the record exactly. The damaged
  file is moved to `.stillhere-damaged/`, not deleted.
- The record is plain text, so you can check it without this program.

## What it cannot do

- Damage that happened before the first `check` is only found if the file's own
  format shows it.
- It cannot repair anything without a good copy.
- A program that edits a file and puts the old date back looks like damage.
- PDF checks only notice a wrong start or a missing end.
- Password-protected files inside a zip are not opened.

## Related tools

[hashdeep](https://github.com/jessek/hashdeep) records and audits fingerprints;
[par2](https://github.com/Parchive/par2cmdline) can rebuild damaged files from
recovery data. `stillhere` aims to be the plain-words version for a family folder
and its backup.

MIT licence.
