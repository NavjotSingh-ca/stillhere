"""Checking by itself once a week.

The computer starts `stillhere weekly run` once a day. That looks at each folder the
user chose, if its last check is a week ago, and says nothing if all is well. If not,
it opens the window, which shows what is wrong. A disk that is not connected is tried
again the next day, and after a month the window says so.

Windows: a task. macOS: a launch agent. Linux: a timer of systemd, or, without it, an
entry that runs when the user logs in.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

NAME = "stillhere weekly check"
LABEL = "io.github.navjotsingh-ca.stillhere"
MONTH = 30 * 86400
STALE = 2 * MONTH
WEEK = 7 * 86400 - 6 * 3600  # a little less, so that the day of the week stays the same


class CannotSchedule(Exception):
    pass


# ── What the window and the weekly check both remember ──


def memory_file():
    return Path.home() / ".stillhere-window.json"


def recall(memory=None):
    try:
        saved = json.loads((memory or memory_file()).read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(memory=None, **changes):
    """Only a convenience, so it never fails."""
    path = memory or memory_file()
    with contextlib.suppress(OSError, ValueError):
        new = path.with_name(path.name + ".new")
        new.write_text(json.dumps({**recall(path), **changes}), encoding="utf-8")
        os.replace(new, path)


def _noted(what, folder, memory):
    times = recall(memory).get(what)
    found = times.get(str(folder)) if isinstance(times, dict) else None
    return found if isinstance(found, (int, float)) else None


def _note(what, folder, memory, when):
    times = recall(memory).get(what)
    times = times if isinstance(times, dict) else {}
    remember(memory, **{what: {**times, str(folder): when}})


def last_check(folder, memory=None):
    return _noted("checked", folder, memory) or None


def note_check(folder, memory=None, now=None):
    _note("checked", folder, memory, time.time() if now is None else now)


def backup_of(folder, memory=None):
    """The folder with the backup of this one, or "" if none was chosen."""
    saved = recall(memory)
    chosen = saved.get("backups")
    found = chosen.get(str(folder)) if isinstance(chosen, dict) else None
    if found is None and saved.get("folder") == str(folder):
        found = saved.get("backup")  # as versions before 0.4 noted it
    return found if isinstance(found, str) else ""


def set_backup(folder, backup, memory=None):
    chosen = recall(memory).get("backups")
    chosen = chosen if isinstance(chosen, dict) else {}
    remember(memory, backups={**chosen, str(folder): str(backup)})


def last_backup(folder, memory=None):
    return _noted("saved", folder, memory) or None


def note_backup(folder, memory=None, now=None, thorough=False):
    now = time.time() if now is None else now
    _note("saved", folder, memory, now)
    if thorough or not _noted("compared", folder, memory):
        _note("compared", folder, memory, now)  # the first backup was read back anyway


def folders(memory=None):
    """The folders that are checked every week."""
    chosen = recall(memory).get("weekly")
    return [f for f in chosen if isinstance(f, str)] if isinstance(chosen, list) else []


def add(folder, memory=None):
    folder = str(folder)
    program = turn_on()
    others = [f for f in folders(memory) if f != folder]
    remember(memory, weekly=[*others, folder], program=program)


def drop(folder=None, memory=None):
    """Without a folder: all of them."""
    left = [f for f in folders(memory) if folder is not None and f != str(folder)]
    remember(memory, weekly=left)
    if not left:
        turn_off()


def follow(memory=None):
    """Register again if the program was moved or updated to another place."""
    with contextlib.suppress(CannotSchedule):
        if folders(memory) and (recall(memory).get("program") != command() or not is_on()):
            remember(memory, program=turn_on())


# ── The run itself ──


def due(folder, memory=None, now=None):
    last = last_check(folder, memory)
    now = time.time() if now is None else now
    return last is None or now - last > WEEK or last > now + 86400  # a clock that was wrong


def run(show, memory=None, now=None):
    """Checks each chosen folder if it is time for it.

    A folder that was backed up before is backed up again, if its backup is connected.
    Calls show(folder, found) only if something is wrong. What was found is a Report, a
    Backup or an error, or None if the list of the folder is damaged, or its disk or its
    backup were not there for a long time. Returns what was done with each folder, in a word.
    """
    with contextlib.suppress(OSError, AttributeError):
        os.nice(10)  # nobody waits for this
    done, wrong = {}, []
    for folder in folders(memory):
        done[folder], report = _look(folder, memory, time.time() if now is None else now)
        if done[folder] in ("trouble", "away"):
            wrong.append((folder, report))
    for folder, _ in wrong[1:]:
        _note("checked", folder, memory, 0)  # one window a day is enough
    if wrong:
        folder, report = wrong[0]
        try:
            show(folder, report)
        except Exception:
            _note("checked", folder, memory, 0)  # nobody saw it, so try again tomorrow
            raise
    return done


def _look(folder, memory, now):
    from .core import RECORD, DamagedRecord, check, protect, protection

    last = last_check(folder, memory)
    # An empty folder where the disk should be is not a folder that lost everything.
    here = Path(folder).is_dir() and (
        last is None or any(Path(folder, RECORD + end).exists() for end in ("", ".old")))
    if not here:
        if last and now - last > MONTH and _remind(folder, memory, now):
            return "away", None
        return "not connected", None
    if not due(folder, memory, now):
        return "not yet", None
    with one_at_a_time(memory) as mine:
        if not mine:
            return "busy", None
        try:
            report = check(folder)
            percent = protection(folder)
            if percent and not report.unsaved:
                protect(folder, percent, upkeep=False)
            saved = _save(folder, report, memory, now)
        except DamagedRecord:
            report = saved = None
        except OSError:  # the disk went away in the middle
            return "not connected", None
    if not Path(folder).is_dir():
        return "not connected", None
    note_check(folder, memory, now)
    if report is None or report.bad or report.unsaved:
        return "trouble", report
    if saved is not None:
        return "trouble", saved
    backed = last_backup(folder, memory)
    if backed and now - backed > STALE and _remind(folder, memory, now):
        return "away", None
    return "fine", report


def _remind(folder, memory, now):
    """Something that is not urgent is said once a month."""
    if now - (_noted("reminded", folder, memory) or 0) < MONTH:
        return False
    _note("reminded", folder, memory, now)
    return True


def _save(folder, report, memory, now):
    """Bring the backup up to date. Returns what went wrong, or None."""
    from .backup import Gone, backup
    from .core import RECORD, RecordError

    copy = backup_of(folder, memory)
    # Only a backup that the user has made before, and only if its disk is here.
    if not (copy and last_backup(folder, memory) and Path(copy, RECORD).exists()):
        return None
    thorough = now - (_noted("compared", folder, memory) or 0) > MONTH
    try:
        done = backup(folder, copy, thorough, report=report)
    except Gone:
        return None
    except RecordError as error:
        return error
    except OSError:  # pulled out in the middle
        return None
    if done.failed or done.unsaved:
        return done
    note_backup(folder, memory, now, thorough)
    return None


@contextlib.contextmanager
def one_at_a_time(memory=None):
    """Two checks of one folder at the same time would get in each other's way."""
    path = memory or memory_file()
    try:
        file = open(path.with_name(path.name + ".lock"), "a+b")
    except OSError:
        yield True  # no place for a lock: go on, as before there was one
        return
    try:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        yield False
        return
    try:
        yield True
    finally:
        file.close()


# ── Asking the computer to start it ──


def command():
    """How to start this program again, as a list."""
    if getattr(sys, "frozen", False):
        if "/AppTranslocation/" in sys.executable:
            raise CannotSchedule(
                "Move stillhere into your Applications folder first, and open it from there. "
                "macOS runs a freshly downloaded program from a temporary place."
            )
        return [sys.executable, "weekly", "run"]
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")  # without a black window
    return [str(quiet if quiet.exists() else python), "-m", "stillhere", "weekly", "run"]


def turn_on():
    """Returns how the program will be started."""
    program = command()
    if sys.platform == "win32":
        _windows(program)
    elif sys.platform == "darwin":
        _mac(program)
    else:
        _linux(program)
    return program


def turn_off():
    if sys.platform == "win32":
        _run("schtasks", "/Delete", "/TN", NAME, "/F", check=False)
    elif sys.platform == "darwin":
        _run("launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}", check=False)
        _agent().unlink(missing_ok=True)
    else:
        if shutil.which("systemctl"):
            _run("systemctl", "--user", "disable", "--now", "stillhere.timer", check=False)
        for path in (*_units(), _login()):
            path.unlink(missing_ok=True)


def is_on():
    if sys.platform == "win32":
        return _run("schtasks", "/Query", "/TN", NAME, check=False)
    if sys.platform == "darwin":
        return _agent().exists()
    return _units()[1].exists() or _login().exists()


def _run(*words, check=True):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(words, capture_output=True, timeout=30, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as error:
        if check:
            raise CannotSchedule(str(error)) from None
        return False
    if done.returncode and check:
        said = (done.stderr or done.stdout).decode(errors="replace").strip()
        raise CannotSchedule(said or f"{words[0]} did not accept it")
    return done.returncode == 0


def _write(path, text):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise CannotSchedule(str(error)) from None


def windows_task(program):
    arguments = escape(subprocess.list2cmdline(program[1:]))
    # StartWhenAvailable: a computer that was asleep at noon does it later.
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Checks your files for damage once a week.</Description>
  </RegistrationInfo>
  <Triggers><CalendarTrigger><StartBoundary>2026-01-01T12:00:00</StartBoundary>
    <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>7</Priority></Settings>
  <Actions><Exec><Command>{escape(program[0])}</Command>
    <Arguments>{arguments}</Arguments></Exec></Actions>
</Task>
"""


def _windows(program):
    path = memory_file().with_name(".stillhere-task.xml")
    try:
        path.write_text(windows_task(program), encoding="utf-16")
        _run("schtasks", "/Create", "/TN", NAME, "/XML", str(path), "/F")
    except OSError as error:
        raise CannotSchedule(str(error)) from None
    finally:
        path.unlink(missing_ok=True)


def _agent():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def mac_agent(program):
    words = "".join(f"<string>{escape(word)}</string>" for word in program)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{LABEL}</string>
<key>ProgramArguments</key><array>{words}</array>
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>12</integer><key>Minute</key><integer>0</integer></dict>
<key>ProcessType</key><string>Background</string>
</dict></plist>
"""


def _mac(program):
    _write(_agent(), mac_agent(program))
    place = f"gui/{os.getuid()}"
    _run("launchctl", "bootout", f"{place}/{LABEL}", check=False)
    # If this fails, the agent still starts at the next login.
    _run("launchctl", "bootstrap", place, str(_agent()), check=False)


def _config():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _units():
    folder = _config() / "systemd/user"
    return folder / "stillhere.service", folder / "stillhere.timer"


def _login():
    return _config() / "autostart/stillhere.desktop"


def _quoted(word):
    """For systemd and for desktop entries alike: `%` and `$` would mean something."""
    for old, new in (("\\", "\\\\"), ('"', '\\"'), ("%", "%%")):
        word = word.replace(old, new)
    return f'"{word}"'


def _linux(program):
    line = " ".join(map(_quoted, program))
    if shutil.which("systemctl") and _run("systemctl", "--user", "show-environment", check=False):
        service, timer = _units()
        _write(service, "[Unit]\nDescription=stillhere: check files for damage\n\n[Service]\n"
               f"Type=oneshot\nExecStart={line.replace('$', '$$')}\n")
        _write(timer, "[Unit]\nDescription=stillhere: once a day, see if a check is due\n\n"
               "[Timer]\nOnCalendar=*-*-* 12:00\nPersistent=true\n\n"
               "[Install]\nWantedBy=timers.target\n")
        _run("systemctl", "--user", "daemon-reload", check=False)
        if _run("systemctl", "--user", "enable", "--now", "stillhere.timer", check=False):
            _login().unlink(missing_ok=True)
            return
        service.unlink(missing_ok=True)
        timer.unlink(missing_ok=True)
    for sign in "$`":
        line = line.replace(sign, "\\\\" + sign)
    _write(_login(), "[Desktop Entry]\nType=Application\nName=stillhere\n"
           "Comment=Checks your files for damage once a week\n"
           f"Exec={line}\nTerminal=false\n")
