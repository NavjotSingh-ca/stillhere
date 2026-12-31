# stillhere

[![tests](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/tests.yml/badge.svg)](https://github.com/NavjotSingh-ca/stillhere/actions/workflows/tests.yml)

**Find out your photos are damaged while you still have a good copy.**

Files can break without any warning: a failing disk, a bad cable, an interrupted copy.
You find out years later, after the damaged file has replaced the good one in every
backup. stillhere looks after the folder you cannot replace. It tells you what broke,
shows you, and puts it back.

![stillhere found a damaged photo. It shows the damaged one next to the good one in the backup.](docs/window.png)

## Get it

**[Download it for Windows, macOS or Linux](https://github.com/NavjotSingh-ca/stillhere/releases/latest)**,
unpack it and open `stillhere`. It is not signed with a paid certificate, so your computer
may warn you the first time. `HOW-TO-OPEN.txt` inside says what to do.

1. Choose your folder and press **Look now**. It learns what your files look like.
2. Tick **Check it every week**. You hear nothing unless something is wrong.
3. If a file breaks, press **Bring it back**. It comes from your backup.

No backup? Press **Make repair data** while your files are healthy. It takes about an
eighth more room and can fix small damage by itself. It is not a backup: it cannot help
if the disk dies or is stolen.

If you prefer to type: [all commands](docs/commands.md).

## What it promises

- Checking never changes your files. It adds its own list, `.stillhere.tsv`, to the folder.
- A file is only ever put back if it is exactly the same as before, down to the last bit.
- The damaged version is moved to `.stillhere-damaged/`, not deleted.
- Nothing is sent anywhere. There is no account.

A test does random harm to a folder and its backup 1,000 times, and checks that nothing is
lost and that everything the backup still holds comes back.

## Why not just open the photos?

Because most damaged photos still open. We flipped one random bit in a JPEG, 1,000 times.
Only 23 of those times could the file itself show that something was wrong. stillhere
keeps a fingerprint of every file, and that changes when any bit does.
[All measurements](docs/measurements.md)

## What it cannot do

- It cannot know about damage from before the first look, unless the file no longer opens.
- Without a backup it can only repair what you protected, and only so much of each file.
- It cannot tell whether your backup is on another disk. Keep it on one.
- Files that a cloud service keeps "online only" are downloaded when they are checked.
- A photo app that writes tags into your pictures makes them show as changed. An Apple
  Photos library has not been tried.
- PDF, video, HEIC and sound files are only checked for a wrong start or a missing end at
  the first look. After that, the fingerprint shows silent damage to them too.

It is new, and has not yet been used on many people's libraries. Keep your backups.

## Others

If you are at home in a terminal, look at [chkbit](https://github.com/laktak/chkbit) or
[hashdeep](https://github.com/jessek/hashdeep). For repair data with many more options,
look at [par2](https://github.com/Parchive/par2cmdline). stillhere is for when you want one
small window that says in plain words what is wrong and fixes it.

## Help

Something flagged that is fine, or missed that is broken? That is the most useful report
there is: [open an issue](https://github.com/NavjotSingh-ca/stillhere/issues/new/choose).
See [CONTRIBUTING.md](CONTRIBUTING.md). To check that a download was built from this
source: `gh attestation verify FILE --repo NavjotSingh-ca/stillhere`. MIT licence.
