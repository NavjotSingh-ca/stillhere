# stillhere

[![tests](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/tests.yml/badge.svg)](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/tests.yml)

**A backup that never replaces a good photo with a broken one.**

Files can break without any warning: a failing disk, a bad cable, an interrupted copy.
Most backup programs then copy the broken file over the good one, and you find out years
later. stillhere looks at your photos first. It tells you what broke, shows you, and puts it
back. It is free, works without an account, and sends nothing anywhere.

![stillhere found a damaged photo. It shows the damaged one next to the good one in the backup.](docs/window.png)

## Get it

[**Download the latest release**](https://github.com/NavjotSingh-ca/stillhere/releases/latest)

| Your computer | File |
| --- | --- |
| Windows | `stillhere-windows-setup.exe` |
| Mac with an Apple chip (M1 or newer) | `stillhere-mac-apple-silicon.dmg` |
| Mac with an Intel chip | `stillhere-mac-intel.dmg` |
| Linux | `stillhere-linux.tar.gz` |

It is not signed with a paid certificate, so your computer will warn you the first time.
[What to do then](packaging/HOW-TO-OPEN.txt).

1. Choose your photos and press **Look now**.
2. Press **Make a backup** and choose a USB disk.
3. Press **Do this every week**. That is all. You hear nothing unless something is wrong.

If a photo breaks, a window opens and shows it. **Bring it back** gets the good one from your
backup. If a copy in the backup breaks, it is replaced by the good one from your computer.

A new computer? Your backup is an ordinary folder. Copy it back, and choose it in stillhere.

No backup disk? **Make repair data** takes about an eighth more room and can fix small damage
by itself. It is not a backup: it cannot help if the disk dies or is stolen.

If you prefer to type: [all commands](docs/commands.md).

## What it promises

- Checking never changes your files. It adds its own list, `.stillhere.tsv`, to the folder.
- A photo that is damaged, or changed in a way you did not confirm, is never copied over the
  one in your backup.
- Every copy is read again and compared before it counts.
- A file is only put back if it is exactly the same as before, down to the last bit.
- Nothing is deleted. Damaged files go to `.stillhere-damaged`, and when you edit a file, the
  backup keeps the earlier version in `.stillhere-old`.

Tests do random harm to a folder and its backup, over a thousand times, and check that
nothing is lost.

## What it notices

**From the first look on:** photos that were already broken. We wiped 512 bytes, the smallest
piece a disk can lose, inside the picture of real JPEGs from many cameras: 667 of 668 times,
stillhere noticed. Of 666 real photos, videos and songs it flagged four, and all four really
are broken.

**From the second look on:** silent damage to any file, even one wrong bit in a photo that
still opens. It keeps a fingerprint of every file, and that changes when anything does. New
tags, stars and titles in a JPEG are recognised, and do not worry you.

[All measurements](docs/measurements.md)

## What it cannot do

- It cannot know of damage from before the first look that the file itself does not show. One
  wrong bit in a JPEG usually does not show.
- It cannot look at files that are only in the cloud (OneDrive, iCloud). It says how many, and
  does not download them.
- Links to other folders are not followed. What is behind them is not checked or backed up.
- It is not a history of your whole computer. It looks after the folders you choose.
- It cannot know if two disks are really parts of one. Keep the backup on a separate disk, and
  best of all in another building.
- In an Apple Photos library it looks at the originals. This has not been tried on many real
  libraries yet. macOS may ask you to allow it.

It is new, and has not yet been used on many people's photos. Do not make it your only copy.

## Others

- [FreeFileSync](https://freefilesync.org/) and similar programs copy folders well, but copy
  a broken file just as well as a good one.
- [Bad Peggy](https://www.coderslagoon.com/#/product/badpeggy) finds photos that do not open
  properly. It keeps no fingerprints, so it cannot notice that a photo changed.
- [chkbit](https://github.com/laktak/chkbit) and
  [hashdeep](https://github.com/jessek/hashdeep) keep fingerprints, for people at home in a
  terminal.
- [par2](https://github.com/Parchive/par2cmdline) makes repair data with many more options.
- [Immich](https://immich.app/) is a whole photo server, and checks its own files.

stillhere does the few things a family needs, in one window, in plain words.

## Help

Something flagged that is fine, or missed that is broken? That is the most useful report
there is: [open an issue](https://github.com/NavjotSingh-ca/stillhere/issues/new/choose).
See [CONTRIBUTING.md](CONTRIBUTING.md). To check that a download was built from this
source: `gh attestation verify FILE --repo NavjotSingh-ca/stillhere`. MIT licence.
