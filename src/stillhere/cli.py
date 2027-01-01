import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .backup import backup, place, same_disk
from .core import (
    OLD,
    RECORD,
    DamagedRecord,
    NoRecord,
    RecordError,
    accept,
    check,
    checksums,
    load,
    protect,
    protection,
    repair,
    restore_record,
    verify,
)
from .formats import can_decode_pictures

HOW_TO_ACCEPT_DAMAGED = (
    "Repair them from your backup. If you are certain you changed them yourself, "
    "name them, or add --damaged-too."
)

HOW_TO_FIX = """Do not copy this folder over your backup yet. To bring files back:
  stillhere repair FOLDER BACKUP
If you changed or deleted a file on purpose:
  stillhere accept FOLDER FILE     (or --all)"""


def show(title, lines, limit=20):
    if not lines:
        return
    print(f"\n{title} ({len(lines)}):")
    for line in lines[:limit]:
        print(f"  {line}")
    if len(lines) > limit:
        print(f"  ... and {len(lines) - limit} more (use --all to see them)")


def counter():
    """Show that a long look is still going, but only to a person at a terminal."""
    if not sys.stderr.isatty():
        return None

    def progress(count):
        if count % 25 == 0:
            print(f"\r{count} files looked at...", end="", file=sys.stderr, flush=True)

    return progress


def run_check(args):
    first = not Path(args.folder, RECORD).exists()
    progress = counter()
    report = check(args.folder, write=not args.dry_run, progress=progress)
    if progress:
        print("\r\033[K", end="", file=sys.stderr)
    limit = sys.maxsize if args.all else 20
    show("DAMAGED", [f"{n}: {why}" for n, why in report.damaged.items()], limit)
    show("CHANGED photos, video or sound, or much shorter documents (did you mean to?)",
         report.changed, limit)
    show("MISSING", report.missing, limit)
    show("COULD NOT READ", [f"{n}: {why}" for n, why in report.unreadable.items()], limit)
    show("Edited (date or size changed too)", report.edited, limit)
    show("New tags or notes, same picture", report.tagged, limit)
    show("Only in the cloud, not looked at", report.online, limit)
    show("Moved or renamed", [f"{a} -> {b}" for a, b in report.moved], limit)
    print(f"\n{report.unchanged} unchanged, {len(report.new)} new.")
    if not can_decode_pictures():
        print("Note: pictures other than PNG were not opened. Install 'stillhere[photos]'.")
    if report.unsaved:
        print(f"Could not save the record in this folder ({report.unsaved}).")
        print("Changes made after today will not be noticed.")
    elif first and not args.dry_run:
        print("This was the first look. Run it again later to catch changes.")
    percent = protection(args.folder)
    if percent and not args.dry_run and not report.unsaved:
        made, _, _ = protect(args.folder, percent, progress, upkeep=False)
        if made:
            print(f"Made repair data for {made} files that were new, changed or had spoiled data.")
    if report.bad:
        if len(report.missing) >= 20 and len(report.missing) > report.unchanged:
            print("Most of the files are gone. Is this the right disk and the right folder?")
        print(HOW_TO_FIX)
        return 1
    if not report.record and not report.online:
        print("This folder is empty. If it is on a USB or network disk, is that connected?")
        return 2
    print("Nothing damaged or missing was found.")
    return 2 if report.unsaved else 0


def run_protect(args):
    progress = counter()
    if not load(args.folder):
        check(args.folder, progress=progress)  # the first look comes first
    made, had, failed = protect(args.folder, args.percent, progress)
    if progress:
        print("\r\033[K", end="", file=sys.stderr)
    show("Not protected (damaged, changed, gone, or no room)", failed, sys.maxsize)
    print(f"Repair data made for {made} files; {had} already had it.")
    print("'check' will now protect new files by itself.")
    return 1 if failed else 0


def run_export(args):
    out = getattr(sys.stdout, "buffer", None)
    for line in checksums(args.folder):
        if out:  # byte for byte: a file name need not be valid text
            out.write(f"{line}\n".encode("utf-8", "surrogateescape"))
        else:
            print(line)
    if out:
        out.flush()
    return 0


def run_repair(args):
    never_good = []
    restored, failed = repair(
        args.folder, args.copy, include_changed=args.changed, never_good=never_good
    )
    show("Restored", restored, sys.maxsize)
    show("Could not restore (no exact copy found, or writing failed)", failed, sys.maxsize)
    if never_good:
        print(
            f"\n{len(never_good)} other files were already broken the first time they were "
            "seen, so there is no good version to bring back. 'check' lists them."
        )
    if not restored and not failed and not never_good:
        print("Nothing needed repair.")
    return 1 if failed or never_good else 0


def run_backup(args):
    progress = counter()
    where = place(args.folder, args.copy)
    done = backup(args.folder, where, args.thorough, progress)
    if progress:
        print("\r\033[K", end="", file=sys.stderr)
    limit = sys.maxsize if args.all else 20
    show("Copied", done.copied, limit)
    show(f"Updated (the earlier version is in {OLD})", done.updated, limit)
    show("Moved or renamed", done.moved, limit)
    show("Damaged in the backup, now replaced", done.healed, limit)
    show("LEFT OUT: damaged, changed or missing here", done.left_out, sys.maxsize)
    show("Damaged, but copied because the backup had nothing better", done.as_is, sys.maxsize)
    show("COULD NOT COPY", [f"{n}: {why}" for n, why in done.failed.items()], sys.maxsize)
    if done.report.online:
        print(f"\n{len(done.report.online)} files are only in the cloud, and were not read.")
    print(f"\n{done.total} files are safe in {where}")
    if same_disk(args.folder, where):
        print("But it is on the same disk as your files. If that disk dies, both are gone.")
    if done.left_out:
        print("Your backup still has what it had of the files that were left out. To see why, "
              "run 'stillhere check'.")
    return 1 if done.left_out or done.failed else 0


def run_verify(args):
    matching, different, missing, unrecorded = verify(args.folder, args.copy)
    limit = sys.maxsize if args.all else 20
    show("DIFFERENT in the copy", different, limit)
    show("MISSING from the copy", missing, limit)
    show("Not checked: new since the last 'check'", unrecorded, limit)
    print(f"\n{matching} files in the copy match exactly.")
    if not (different or missing or unrecorded):
        print("Your backup is complete.")
    elif different or missing:
        print("Your backup is NOT complete.")
    else:
        print("Run 'check' again, then ask once more.")
    return 1 if different or missing or unrecorded else 0


LEFT_DAMAGED = "Left as they were, because they look damaged"


def run_accept(args):
    left = []
    if args.all:
        report = check(args.folder, write=False)
        # A damaged file with a good fingerprint can still be repaired. Accepting
        # it would throw that away, so it takes a second, deliberate step.
        good = load(args.folder)
        left = [] if args.damaged_too else [n for n in report.damaged if n in good]
        files = [n for n in [*report.damaged, *report.changed, *report.missing] if n not in left]
    else:
        files = args.files
    if not files and not args.all:
        print("stillhere: name the files, or use --all", file=sys.stderr)
        return 2
    if not load(args.folder):
        raise NoRecord(f"{args.folder} has no record yet")
    unknown = accept(args.folder, files)
    for name in unknown:
        print(f"stillhere: {name} is not a file in this folder or its record", file=sys.stderr)
    if args.all:
        print(f"{len(files)} accepted." if files else "There was nothing to accept.")
    show(LEFT_DAMAGED, left, sys.maxsize)
    if left:
        print(HOW_TO_ACCEPT_DAMAGED)
    return 2 if unknown else 1 if left else 0


def run_window(args):
    try:
        from .window import open_window

        open_window()
    except Exception as error:  # no tkinter, or no screen
        print(f"stillhere: cannot open a window here ({error})", file=sys.stderr)
        return 2
    return 0


def run_weekly(args):
    from . import weekly

    folder = str(Path(args.which).resolve()) if args.which else None
    if args.what == "run":  # started by the computer, with nobody watching
        def tell(folder, found):
            from .window import open_window

            open_window(found=(folder, found))

        for name, what in weekly.run(tell).items():
            print(f"{name}: {what}")
        return 0
    if args.what == "on":
        if not folder or not Path(folder).is_dir():
            print("stillhere: say which folder: stillhere weekly on FOLDER", file=sys.stderr)
            return 2
        try:
            weekly.add(folder)
        except weekly.CannotSchedule as error:
            print(f"stillhere: this computer did not accept it: {error}", file=sys.stderr)
            return 2
    elif args.what == "off":
        weekly.drop(folder)
    chosen = weekly.folders()
    if not chosen:
        print("No folder is checked by itself.")
    for name in chosen:
        last = weekly.last_check(name)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "not yet"
        print(f"{name} is checked once a week. Last time: {when}.")
    if chosen and not weekly.is_on():
        print("But this computer no longer starts it. Switch it on again.")
        return 1
    return 0


def run_restore_record(args):
    used = restore_record(args.folder)
    if used is None:
        print("The record is fine. Nothing was changed.")
        return 0
    print("The damaged record was set aside.")
    if used == "earlier":
        print("The one from before the last change is in use again.")
    else:
        print("There was no earlier one, so the next check starts afresh.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="stillhere",
        description="Find out your photos and documents are damaged while you still "
        "have a good copy.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="look at a folder and compare it with last time")
    c.add_argument("folder")
    c.add_argument("--dry-run", action="store_true", help="write nothing")
    c.add_argument("--all", action="store_true", help="list every file")
    c.set_defaults(run=run_check)

    r = sub.add_parser("repair", help="restore damaged or missing files from a copy")
    r.add_argument("folder")
    r.add_argument(
        "copy", nargs="*", help="one or more backups; none if the folder is protected"
    )
    r.add_argument("--changed", action="store_true", help="also restore changed photos and video")
    r.set_defaults(run=run_repair)

    v = sub.add_parser("verify", help="is a copy complete and exact? writes nothing")
    v.add_argument("folder")
    v.add_argument("copy")
    v.add_argument("--all", action="store_true", help="list every file")
    v.set_defaults(run=run_verify)

    a = sub.add_parser("accept", help="say that a change or deletion was on purpose")
    a.add_argument("folder")
    a.add_argument("files", nargs="*", help="paths as 'check' prints them")
    a.add_argument("--all", action="store_true", help="everything 'check' complains about")
    a.add_argument(
        "--damaged-too", action="store_true", help="with --all, accept damaged files as well"
    )
    a.set_defaults(run=run_accept)

    p = sub.add_parser("protect", help="make repair data, to fix damage without a backup")
    p.add_argument("folder")
    p.add_argument(
        "--percent", type=int, choices=range(1, 101), default=10, metavar="1-100",
        help="how much can be lost, roughly (default 10; takes that much more room)",
    )
    p.set_defaults(run=run_protect)

    e = sub.add_parser("export", help="print the fingerprints for use with sha256sum -c")
    e.add_argument("folder")
    e.set_defaults(run=run_export)

    s = sub.add_parser("restore-record", help="carry on after the record itself is damaged")
    s.add_argument("folder")
    s.set_defaults(run=run_restore_record)

    b = sub.add_parser("backup", help="copy what is new and healthy, and heal the backup")
    b.add_argument("folder")
    b.add_argument("copy", metavar="backup", help="a disk, or the folder with the backup")
    b.add_argument("--thorough", action="store_true", help="also read every byte in the backup")
    b.add_argument("--all", action="store_true", help="list every file")
    b.set_defaults(run=run_backup)

    k = sub.add_parser("weekly", help="check a folder once a week by itself")
    k.add_argument("what", choices=["on", "off", "status", "run"], nargs="?", default="status")
    k.add_argument("which", metavar="folder", nargs="?")
    k.set_defaults(run=run_weekly)

    w = sub.add_parser("window", help="open a window with buttons")
    w.set_defaults(run=run_window)

    args = parser.parse_args(argv)
    for name in ("folder", "copy"):
        given = getattr(args, name, None)
        for value in given if isinstance(given, list) else [given]:
            if value is not None and not Path(value).is_dir():
                print(f"{value} is not a folder that can be opened.", file=sys.stderr)
                print("If it is on a USB or network disk, is that connected?", file=sys.stderr)
                return 2
    # File names need not be valid text; printing them must not crash.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        return args.run(args)
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again when you are ready.", file=sys.stderr)
        return 130
    except NoRecord as error:
        print(f"stillhere: {error}. Run 'stillhere check' on this folder first.", file=sys.stderr)
        return 2
    except DamagedRecord as error:
        print(f"stillhere: {error}. To carry on: stillhere restore-record FOLDER", file=sys.stderr)
        return 2
    except (RecordError, OSError) as error:
        print(f"stillhere: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
