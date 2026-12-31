# In the terminal

With Python 3.10 or newer and [pipx](https://pipx.pypa.io/):

```sh
pipx install 'stillhere[photos] @ git+https://github.com/NavjotSingh-ca/stillhere'
```

Without `[photos]` it has no dependencies, and only skips opening pictures other than PNG.

```sh
stillhere check FOLDER            # run it before every backup
stillhere repair FOLDER BACKUP    # bring back damaged or missing files (several backups work)
stillhere verify FOLDER BACKUP    # is the backup complete and exact?
stillhere weekly on FOLDER        # check it once a week by itself (also: off, status)
stillhere protect FOLDER          # make repair data; --percent 20 for more
stillhere accept FOLDER FILE      # "I changed or deleted that on purpose"
stillhere restore-record FOLDER   # carry on if stillhere's own record is damaged
stillhere export FOLDER           # fingerprints for `sha256sum -c`, without stillhere
stillhere window                  # the window
```

```console
$ stillhere check ~/Photos
DAMAGED (1):
  2019/cat.jpg: its contents changed, but its size and date did not

2 unchanged, 0 new.

$ stillhere repair ~/Photos /media/backup/Photos
Restored (1):
  2019/cat.jpg
```

`check` ends with 0 if all is well and 1 if something is damaged, changed or missing.

## What `check` reports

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

## How the weekly check works

Your computer starts `stillhere weekly run` once a day: a task on Windows, a launch agent
on macOS, a systemd timer (or, without systemd, a login entry) on Linux. If the last check
is a week old, it checks. If something is wrong, it opens the window. If the folder's disk
is not connected, it tries again the next day, and after a month it says so.
`stillhere weekly off` removes all of it. Your choice of folders is kept in
`~/.stillhere-window.json`.
