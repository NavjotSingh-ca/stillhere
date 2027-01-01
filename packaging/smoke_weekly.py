"""Let the computer itself start the weekly check of a built download.

Usage: python packaging/smoke_weekly.py path/to/program

It really switches the check on and off for whoever runs it, so it is meant for a
computer that is thrown away afterwards. On Linux it needs systemd for users.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

NAME, LABEL = "stillhere weekly check", "io.github.navjotsingh-ca.stillhere"
MEMORY = Path.home() / ".stillhere-window.json"


def ask(*words):
    done = subprocess.run(words, capture_output=True, text=True, timeout=60)
    return done.stdout + done.stderr


def start_now():
    if sys.platform == "win32":
        print(ask("schtasks", "/Run", "/TN", NAME))
    elif sys.platform == "linux":
        assert "stillhere.timer" in ask("systemctl", "--user", "list-timers"), "no timer"
        ask("systemctl", "--user", "import-environment", "DISPLAY", "XAUTHORITY")
        print(ask("systemctl", "--user", "start", "--no-block", "stillhere.service"))
    else:
        print(ask("launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"))


def still_running():
    if sys.platform == "win32":
        return "Running" in ask("schtasks", "/Query", "/TN", NAME, "/FO", "LIST")
    if sys.platform == "linux":
        state = ask("systemctl", "--user", "show", "-p", "ActiveState", "stillhere.service")
        return "activating" in state or "=active" in state
    return "state = running" in ask("launchctl", "print", f"gui/{os.getuid()}/{LABEL}")


def wait_for(what, true, seconds=90):
    end = time.time() + seconds
    while not true():
        assert time.time() < end, f"waited in vain: {what}"
        time.sleep(0.5)
    print("ok:", what)


def last(folder):
    return json.loads(MEMORY.read_text(encoding="utf-8")).get("checked", {}).get(folder, 0)


def main(program):
    program = str(Path(program).resolve())
    with tempfile.TemporaryDirectory() as folder:
        folder = str(Path(folder).resolve())
        file = Path(folder, "a.txt")
        file.write_text("hello")
        assert subprocess.run([program, "weekly", "on", folder], timeout=120).returncode == 0
        try:
            start_now()
            wait_for("the first check was made", lambda: last(folder))
            wait_for("it said nothing", lambda: not still_running())

            stat = file.stat()
            file.write_text("jello")
            os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            saved = json.loads(MEMORY.read_text(encoding="utf-8"))
            before = saved["checked"][folder] = time.time() - 8 * 86400
            MEMORY.write_text(json.dumps(saved), encoding="utf-8")
            start_now()
            wait_for("the damage was found", lambda: last(folder) > before)
            time.sleep(10)
            assert still_running(), "the window did not open, or closed by itself"
            print("ok: the window opened and stayed open")
        finally:
            if sys.platform == "win32":
                ask("schtasks", "/End", "/TN", NAME)
            elif sys.platform == "linux":
                print(ask("systemctl", "--user", "stop", "stillhere.service"))
            subprocess.run([program, "weekly", "off"], timeout=120)
            time.sleep(2)
    assert not json.loads(MEMORY.read_text(encoding="utf-8"))["weekly"]
    print("the weekly check works")


if __name__ == "__main__":
    main(sys.argv[1])
