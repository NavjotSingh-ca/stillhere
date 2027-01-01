# Changes

## 0.4.0

- **Backup.** One button copies what is new to a USB disk or another folder. A damaged file
  never replaces a good copy, every copy is read again, damaged copies are healed, and
  earlier versions are kept. (`stillhere backup` in the terminal.)
- **A new window.** It says in one line whether your files are fine, shows a damaged photo
  next to the good one in your backup, and has one button for what to do next.
- **Every week by itself.** It checks, and brings your backup up to date if it is connected.
  It is silent if all is well, and opens the window if not. (`stillhere weekly`)
- **Sees much more at the first look.** Photos in which a disk lost a sector, films without
  their index, and raw photos that are cut off are now noticed.
- **Installers** for Windows and Mac, also for Macs with an Intel chip.
- "Is my backup complete?" now compares with your files as they are, not as they were at the
  last check.
- A document that lost more than half of its length raises an alarm, as a changed photo does.
- Songs (MP3, FLAC, Ogg), films (MKV), archives (7z, RAR), Photoshop files and raw photos are
  checked by what is inside them.
- Fewer false alarms: photos saved under the wrong ending, Office files with a password, files
  that macOS and Office leave behind, padded PDFs and recordings of unknown length are fine.
- If most of a folder is suddenly gone or different, it says so, and warns about your backup.
- If its own list is gone, it says so and offers the one from before, instead of starting anew.
- Repair also uses a second copy in the same folder, and finds a file that was moved and then
  damaged. A private file stays private.
- Stopping the first look keeps what was looked at. The window says how much time is left.
- Files that only OneDrive or iCloud has are no longer downloaded to be checked.
- In an Apple Photos library, only the originals are looked at.
- New tags, stars or titles in a JPEG no longer count as a changed photo.
- You can bring back, or keep, one file at a time, and stop any work that is going on.

## 0.3.3

- If the program's own record is damaged, the window now offers to carry on with
  the earlier one (`restore-record` in the terminal).
- A disconnected disk gets a plain message instead of command-line help.
- The window never tells you to type a command.
- "Is my backup complete?" now answers yes or no.

## 0.3.2

- `check` now reads repair data too, and makes it again if it has spoiled.
- Downloads come with checksums and a signed record of which source built them.
- Small files get at least four repair blocks, so scattered damage beats them
  far less often.
- `repair` no longer lists files that were broken when first seen as failures.

## 0.3.1

- `protect --percent` now takes effect on files already protected.
- `protect` makes spoiled repair data again.
- Very large files no longer need memory in proportion to their size.
- The automatic step after `check` only adds repair data, and `protect` keeps
  what the previous record still needs.
- A full disk is named as the reason when repair data cannot be written.

## 0.3.0

- `protect` makes repair data, so damaged spots can be fixed without a backup.
- `repair` accepts several backups, combines the good parts of damaged copies,
  and no longer needs a backup for protected folders.
- `export` writes the fingerprints in the form `sha256sum -c` reads.
- The window has a "Make repair data" button.

## 0.2.0

- "Accept everything" no longer accepts damaged files that could still be
  repaired. It takes a second, deliberate step (`--damaged-too`).
- Checking twice no longer overwrites the earlier record kept as `.old`.
- One entry the disk cannot read no longer stops a check or a repair.
- The window is sharp on high-resolution Windows screens.

## 0.1.1

- Old OS/2 bitmaps and big-endian BigTIFF files are no longer called damaged.
- Unreadable files are described in plain words.
- The picture decoder's own error messages no longer appear on screen.

## 0.1.0

First release.
