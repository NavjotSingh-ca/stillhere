"""What the window says: a result of the program, turned into words and choices.

Nothing here draws anything or changes a file, so all of it can be tested without a
screen.
"""

import time
from dataclasses import dataclass, field

PHOTO = {
    ".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp", ".heic", ".heif", ".avif",
    ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf",
}
VIDEO = {".mp4", ".mov", ".m4v", ".3gp", ".avi", ".mkv", ".mts"}

# Tones: the window has a colour and a sign for each.
CALM, GOOD, WARN, BAD, BUSY = "calm", "good", "warn", "bad", "busy"


@dataclass
class Row:
    """One file in the list. `can` holds what may be done about it."""

    name: str
    kind: str  # damaged, missing, changed, unreadable, broken, differs, lacks, new, bare, failed
    why: str
    can: tuple = ()


@dataclass
class Story:
    tone: str
    headline: str
    text: str = ""
    main: tuple = ()  # (label, action) of the big button
    other: tuple = ()  # (label, action) of a second, quiet one
    rows: list = field(default_factory=list)


def number(count):
    return f"{count:,}"


def many(count, one, more=None):
    return f"{number(count)} {one if count == 1 else more or one + 's'}"


def ending(name):
    dot = name.rfind(".")
    return name[dot:].lower() if dot > name.rfind("/") else ""


def called(names):
    """The right word for these files: photos, videos or just files."""
    endings = {ending(name) for name in names}
    word = "photo" if endings <= PHOTO else "video" if endings <= VIDEO else "file"
    return many(len(names), word)


def is_are(count):
    return "is" if count == 1 else "are"


def ago(then, now=None):
    seconds = max(0, (time.time() if now is None else now) - then)
    if seconds < 90:
        return "just now"
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            return many(int(seconds // size), word) + " ago"
    return "just now"


def short(path, most=46):
    """The end of a long path says more than its start."""
    return path if len(path) <= most else "\u2026" + path[-(most - 1):]


def welcome(pictures=False):
    """`pictures`: there is a Pictures folder with something in it to suggest."""
    choose = ("Choose my folder\u2026", "choose")
    suggest = ("Look after my Pictures folder", "pictures")
    return Story(
        CALM, "Are your photos still OK?",
        "Files can break without any warning, and you only notice years later. Choose the "
        "folder that you cannot replace, and stillhere will watch over it.",
        suggest if pictures else choose,
        ("Choose another folder\u2026", "choose") if pictures else (),
    )


STALE = 60 * 86400


def ready(folder, known, last=None, now=None, backed=None):
    """A folder is chosen, and nothing is going on. `known` is how many files the record has,
    `last` and `backed` are when it was last checked and backed up."""
    if not known:
        return Story(
            CALM, "Ready for the first look",
            "It learns what your files look like now, so that it can tell later if one of them "
            "breaks. It does not change your files, and nothing leaves this computer.",
            ("Look now", "check"),
        )
    now = time.time() if now is None else now
    if backed and now - backed > STALE:
        return Story(
            WARN, f"Your last backup was {ago(backed, now)}",
            "What came in since then exists only once. Connect your backup, and bring it up "
            "to date.", ("Back up now", "save"), ("Check now", "check"))
    when = f"Last checked {ago(last, now)}. " if last else ""
    if backed:
        return Story(CALM, f"Watching over {many(known, 'file')}",
                     f"{when}Last backup {ago(backed, now)}.",
                     ("Back up now", "save"), ("Only check", "check"))
    return Story(
        CALM, f"Watching over {many(known, 'file')}",
        f"{when}Check again before you make a backup, so that a broken file never replaces "
        "a good one.",
        ("Check now", "check"),
    )


WORDS = {
    "check": "Checking your files", "save": "Making your backup",
    "repair": "Bringing your files back",
    "verify": "Comparing with your backup", "protect": "Making repair data",
    "accept": "Remembering your files", "record": "Going back to the earlier list",
}


def left(seconds):
    if seconds < 50:
        return "Less than a minute left."
    if seconds < 100 * 60:
        return f"About {many(round(seconds / 60), 'minute')} left."
    return f"About {many(round(seconds / 3600), 'hour')} left."


def working(action, looked=0, known=0, seconds=0):
    """`seconds` is how long it took to look at so many files."""
    text = "You can keep using your computer."
    if looked:
        of = f" of about {number(known)}" if known >= looked else ""
        text = f"{number(looked)}{of} files looked at. {text}"
        if of and seconds > 8:
            text = f"{left(seconds / looked * (known - looked))} {text}"
    return Story(BUSY, WORDS.get(action, "Working") + "\u2026", text, ("Stop", "stop"))


def stopped():
    return Story(CALM, "Stopped", "Nothing was lost. You can go on whenever you like.",
                 ("Check again", "check"))


def rows_of(report, record):
    rows = [
        Row(name, "damaged" if name in record else "broken", why,
            ("repair", "keep") if name in record else ("keep",))
        for name, why in report.damaged.items()
    ]
    rows += [Row(name, "missing", "this file is gone", ("repair", "keep"))
             for name in report.missing]
    rows += [
        Row(name, "unreadable", f"it cannot be read ({why})", ("repair",) if name in record else ())
        for name, why in report.unreadable.items()
    ]
    short = set(report.shorter)
    rows += [Row(name, "changed", "it is less than half as long as last time" if name in short
                 else "it is not the same as last time", ("old", "keep"))
             for name in report.changed]
    return rows


def checked(report, record, first=False, backup=False, protected=False):
    """After a check. `backup` and `protected` say what there is to repair from."""
    rows = rows_of(report, record)
    if not rows:
        return _fine(report, first, backup)
    lost = [row.name for row in rows if row.kind in ("damaged", "missing", "unreadable")
            and "repair" in row.can]
    broken = [row.name for row in rows if row.kind in ("broken", "unreadable")
              and "repair" not in row.can]
    if strange := _all_at_once(report, rows, _looked_at(report)):
        return strange
    if lost:
        kinds = {row.kind for row in rows if row.name in set(lost)}
        what = "missing" if kinds == {"missing"} else (
            "damaged" if "missing" not in kinds else "damaged or missing")
        head = f"{called(lost)} {is_are(len(lost))} {what}"
        if backup:
            text = "Your backup may still have good copies. "
        elif protected:
            text = "Your repair data can probably fix small damage. "
        else:
            text = "Connect your backup, and good copies can be put back. "
        text += "Until then, do not copy this folder over your backup."
        main = ("Bring them back" if len(lost) > 1 else "Bring it back", "repair")
        return Story(BAD, head, text, main, ("Check again", "check"), rows)
    if report.changed:
        count = len(report.changed)
        return Story(
            WARN, f"{called(report.changed)} {'has' if count == 1 else 'have'} changed",
            ("This is much shorter than it was. " if report.shorter == report.changed else
             "Photos and videos hardly ever change by themselves. ")
            + "Click on one to look at it. "
            "If you edited it, say so. If not, bring the old one back.",
            ("Check again", "check"), (), rows,
        )
    does, was = ("does", "it was") if len(broken) == 1 else ("do", "they were")
    return Story(
        WARN, f"{called(broken)} {does} not open properly",
        f"{was.capitalize()} like this the first time {was} seen, so no good version is known. "
        "If you have an older backup, look for a better one there.",
        ("Check again", "check"), (), rows,
    )


def _all_at_once(report, rows, fine):
    """When most of a folder is suddenly different, the cause is not a failing disk."""
    gone, other = len(report.missing), len(report.changed) + len(report.damaged)
    if gone >= 20 and gone > fine:
        return Story(
            BAD, f"{number(gone)} files are gone from here",
            "That is most of this folder. Is the right disk connected, and is this the right "
            "folder? If you did not move them yourself, your backup can bring them back.",
            ("Check again", "check"), ("Bring them back", "repair"), rows)
    if other >= 20 and other > fine:
        return Story(
            BAD, f"{number(other)} files are different, all at once",
            "That is most of this folder, and hardly ever happens by itself. A program may have "
            "changed them all, and harmful programs do that too. If this was not you, disconnect "
            "your backup before you do anything else.",
            ("Check again", "check"), ("Bring them back", "repair"), rows)
    return None


def _looked_at(report):
    return (report.unchanged + len(report.new) + len(report.edited) + len(report.moved)
            + len(report.tagged))


def _elsewhere(report):
    """A sentence about files that only a cloud service has."""
    count = len(report.online)
    if not count:
        return ""
    return (f" {many(count, 'file')} {is_are(count)} only in the cloud (OneDrive or iCloud, for "
            "example) and could not be looked at.")


def _fine(report, first, backup):
    total = _looked_at(report)
    if report.online and not total:
        return Story(
            WARN, "These files are only in the cloud",
            "OneDrive, iCloud or a similar service keeps them, and this computer has nothing but "
            "their names. To have them checked, tell that service to keep them on this device.",
            ("Check again", "check"), ("Choose another folder\u2026", "choose"))
    save = ("Back up now" if backup else "Make a backup\u2026", "save")
    again = ("Check again", "check")
    if not total:
        return Story(CALM, "This folder is empty", "Choose the folder that holds your files.",
                     ("Choose another folder\u2026", "choose"))
    if report.unsaved:
        return Story(
            WARN, "Your files look fine, but this cannot be remembered",
            f"The list could not be saved in this folder ({report.unsaved}), so changes from "
            "today on will not be noticed.", ("Check again", "check"))
    if first:
        return Story(
            GOOD, f"{many(total, 'file')} looked at, and nothing seems broken",
            "From now on stillhere will notice if one of them breaks. To bring it back then, it "
            "needs a backup: a USB disk is enough." + _elsewhere(report), save, again)
    news = []
    if report.new:
        news.append(many(len(report.new), "new file"))
    if report.edited:
        news.append(f"{number(len(report.edited))} that you edited")
    if report.moved:
        news.append(f"{number(len(report.moved))} moved or renamed")
    if report.tagged:
        news.append(f"{many(len(report.tagged), 'photo')} with new tags or notes")
    return Story(
        GOOD, f"All {number(total)} files are fine" if total > 1 else "Your file is fine",
        "Nothing is damaged or missing." + (f" Also seen: {', '.join(news)}." if news else "")
        + _elsewhere(report), save, again)


def saved(done, record, where, same_disk=False, weekly=True):
    """After a backup. `done` is what `backup` returned, `where` the folder it is in, and
    `weekly` whether this already happens every week."""
    rows = rows_of(done.report, record)
    news = []
    if done.copied:
        news.append(f"{many(len(done.copied), 'file')} copied")
    if done.updated:
        news.append(f"{many(len(done.updated), 'file')} updated, with the earlier version kept")
    if done.moved:
        news.append(f"{number(len(done.moved))} moved or renamed")
    text = ". ".join(news) + "." if news else "Nothing new had to be copied."
    if done.copied or done.updated:
        text += " Each copy was read again to make sure."
    if done.healed:
        one = len(done.healed) == 1
        text += (f" {many(len(done.healed), 'copy', 'copies')} in your backup "
                 f"{'was' if one else 'were'} damaged and {'is' if one else 'are'} replaced.")
    text += _elsewhere(done.report)
    if same_disk:
        text += (" But it is on the same disk as your files. If that disk dies, both are gone: "
                 "use another one.")
    if done.failed:
        rows = [Row(name, "failed", f"it was not copied: {why}")
                for name, why in done.failed.items()] + rows
        return Story(WARN, f"{many(len(done.failed), 'file')} could not be copied",
                     f"The rest of the backup is fine. {text}", ("Try again", "save"),
                     ("Choose another backup\u2026", "backup"), rows)
    lost = [row for row in rows if "repair" in row.can]
    if done.as_is:
        text += (f" {many(len(done.as_is), 'file')} went in as {is_are(len(done.as_is))}, because "
                 "the backup had nothing better.").replace("in as is", "in as it is").replace(
                 "in as are", "in as they are")
    if not done.total and not rows:
        return Story(WARN, "There was nothing to back up", "No files were found in your folder."
                     + _elsewhere(done.report), ("Check again", "check"),
                     ("Choose another folder\u2026", "choose"))
    if set(done.left_out) == set(done.as_is) and rows and not lost:
        return Story(
            WARN, f"Backup made. {called([row.name for row in rows])} in it "
            f"{'needs' if len(rows) == 1 else 'need'} a look", text,
            ("Back up again", "save"), ("Check again", "check"), rows)
    if rows:
        head = f"Backup made, without {called([row.name for row in rows])}"
        why = ("Damaged or missing files were left out, so that the good copies in your backup "
               "stay." if lost else "Look at what is below first. Until then your backup keeps "
               "what it has.")
        return Story(WARN, head, f"{why} {text}",
                     ("Bring them back" if len(lost) > 1 else "Bring it back", "repair") if lost
                     else ("Back up again", "save"), ("Check again", "check"), rows)
    if done.unsaved:
        text += f" (No list could be saved there: {done.unsaved}.)"
    return Story(WARN if same_disk else GOOD,
                 f"Your backup is up to date: {many(done.total, 'file')}", text,
                 ("Done", "home") if weekly else ("Do this every week", "weekly"),
                 ("Compare every byte", "heal"))


def every_week(backed):
    what = "checked, and your backup is brought up to date" if backed else "checked"
    return Story(GOOD, "Done. You can forget about it now",
                 f"Once a week this folder is {what}, if its disk is connected. You only hear "
                 "from stillhere if something needs you. It does not have to be open.",
                 ("Close stillhere", "close"), ("Check now", "check"))


def backup_away(where):
    return Story(WARN, "Your backup is not connected",
                 f"{where}\nConnect that disk and try again.", ("Try again", "again"),
                 ("Choose another backup\u2026", "backup"))


def pulled_out():
    return Story(WARN, "Your backup disk was pulled out",
                 "What was copied until then is safe. Connect it again and go on: files that are "
                 "there already are not copied twice.", ("Go on", "again"),
                 ("Choose another backup\u2026", "backup"))


def no_room(message):
    return Story(WARN, "Your backup disk is full",
                 f"{message[:1].upper()}{message[1:]}. Nothing was copied. Use a larger disk, or "
                 "make room on this one.", ("Try again", "again"),
                 ("Choose another backup\u2026", "backup"))


def repaired(restored, failed, rows, backup=False):
    """After a repair. `rows` is the list from before."""
    back = set(restored)
    left = [row for row in rows if row.name not in back]
    if not restored and not failed:
        return Story(GOOD if not left else WARN, "Nothing needed to be repaired", "",
                     ("Check again", "check"), (), left)
    if not failed:
        count = len(restored)
        text = "What was there before was moved to the folder .stillhere-damaged, not deleted."
        if left:
            text = f"{many(len(left), 'file')} left to look at. {text}"
        return Story(WARN if left else GOOD,
                     f"{called(restored)} {is_are(count)} back, exactly as before", text,
                     ("Check again", "check"), (), left)
    some = f"{called(restored)} {is_are(len(restored))} back, but " if restored else ""
    count = len(failed)
    head = f"{some}{called(failed)} could not be brought back"
    text = ("No good copy was found in the backup you chose, or another program has the file "
            "open. Do you have an older backup, or another disk?"
            if backup else
            "The damage is too large for the repair data. Connect your backup and try again.")
    return Story(BAD, head[0].upper() + head[1:], text,
                 ("Choose another backup\u2026" if backup else "Choose my backup\u2026", "backup"),
                 ("Check again", "check"), left)


def compared(matching, different, missing, unrecorded):
    rows = [Row(name, "differs", "the file in the backup is not the same") for name in different]
    rows += [Row(name, "lacks", "it is not in the backup") for name in missing]
    rows += [Row(name, "new", "it is new, or was edited since the last check")
             for name in unrecorded]
    if different or missing:
        count = len(different) + len(missing)
        return Story(
            WARN, f"Your backup lacks {many(count, 'file')}",
            f"{many(matching, 'file')} in it {'is' if matching == 1 else 'are'} exact. The rest "
            "can be put right now, if your files here are fine.",
            ("Fix my backup", "heal"), ("Compare again", "verify"), rows)
    if unrecorded:
        return Story(
            WARN, f"{many(len(unrecorded), 'file')} not in your backup yet",
            f"New or edited since the last check. The other {number(matching)} are all in your "
            "backup.",
            ("Back up now", "save"), ("Check my files", "check"), rows)
    return Story(GOOD, "Your backup is complete",
                 f"All {number(matching)} files are in it, exactly as they are here."
                 if matching != 1 else "Your file is in it, exactly as it is here.",
                 ("Check my files", "check"))


def protected(made, had, failed):
    if failed:
        return Story(
            WARN, f"{many(len(failed), 'file')} could not be protected",
            f"{many(made + had, 'file')} can now be repaired without a backup. The others are "
            "damaged or gone, or there was not enough room.", ("Check my files", "check"), (),
            [Row(name, "bare", "it has no repair data") for name in failed])
    return Story(
        GOOD, "Repair data is ready",
        "Small damage can now be fixed without a backup, and new files are added with each "
        "check. It is not a backup: it cannot help if the disk is lost.",
        ("Check my files", "check"))


def accepted(rows, names):
    """After the user said that some changes were meant."""
    left = [row for row in rows if row.name not in set(names)]
    if not left:
        return Story(GOOD, "All sorted out", "stillhere remembers your files as they are now.",
                     ("Check again", "check"))
    return Story(BAD if any("repair" in row.can for row in left) else WARN,
                 f"{many(len(left), 'file')} left to look at",
                 "The others are remembered as they are now.", ("Check again", "check"), (), left)


def record_damaged():
    return Story(
        WARN, "My own list of your files is damaged or gone",
        "Your files have not been touched. The list from before can be used instead.",
        ("Use the earlier list", "record"))


def away(folder):
    return Story(
        WARN, "This folder is not here",
        f"{folder}\nIf it is on a USB disk, a memory card or a network, connect it and try "
        "again.", ("Try again", "again"), ("Choose another folder\u2026", "choose"))


def wrong_backup(message):
    return Story(WARN, "That backup cannot be used", message,
                 ("Choose another backup\u2026", "backup"), ("Check my files", "check"))


def trouble(message):
    return Story(WARN, "That did not work", message, ("Try again", "again"),
                 ("Choose another folder\u2026", "choose"))


LABELS = {"repair": "Bring it back", "old": "Bring the old one back",
          "keep": "Keep it as it is now"}


def sure(rows):
    """The question before files are remembered as they are now, or None if there is none to ask."""
    lost = [row for row in rows if row.kind in ("damaged", "missing", "unreadable")]
    if not lost:
        return None
    gone = [row for row in lost if row.kind == "missing"]
    if len(gone) == len(lost):
        return (f"Forget {called([row.name for row in gone])}?",
                "Say Yes only if you deleted or moved them yourself. After that they cannot be "
                "brought back from here.")
    return (f"Keep {called([row.name for row in lost])} as now?",
            "They look damaged. Say Yes only if you opened them and they are right. After that "
            "they cannot be repaired.")
