"""A small window for people who would rather not type commands.

It runs the same commands as the terminal and shows the same words.
"""

import contextlib
import ctypes
import io
import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext

from .cli import LEFT_DAMAGED, main
from .core import protection

WELCOME = """1. Choose the folder with your photos or documents.
2. Press "Check". Do this before every backup.
3. If something is damaged, choose your backup and press "Repair".

No backup, or want a second safety net? Press "Make repair data" while your files
are healthy. It takes about an eighth more room, and lets "Repair" fix damaged
spots by itself. It is not a backup: it cannot help if the whole disk is lost.

Checking never changes your files. Nothing is sent over the internet.
"""


HOW_TO_FIX = """Do not copy this folder over your backup yet.
To bring files back, press "Repair" (choose your backup first, if you have one).
If you made these changes yourself, press "Those changes were on purpose"."""


WORDS = {
    "first": 'Press "Check" first.',
    "damaged record": "Nothing has been changed yet.",
}


WORKING = "Working. A large folder can take a while..."


def run(arguments, progress=None):
    """Run one command and return everything it would have printed."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            main(arguments, how_to_fix=HOW_TO_FIX, progress=progress, words=WORDS)
        except SystemExit:
            pass
        except Exception as error:  # show it: a window that just stops says nothing
            print(f"Something went wrong: {error}")
    # A file name need not be valid text, and the window can only show text.
    return out.getvalue().encode("utf-8", "backslashreplace").decode("utf-8").strip()


def memory_file():
    return Path.home() / ".stillhere-window.json"


class Window:
    def __init__(self, root, memory=None):
        self.root = root
        self.memory = memory or memory_file()
        self.results = queue.Queue()
        self.looked = 0
        root.title("stillhere")
        root.minsize(640, 420)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(3, weight=1)

        self.folder = self._chooser(0, "My files")
        self.backup = self._chooser(1, "My backup")

        bar = tk.Frame(root)
        bar.grid(row=2, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        self.buttons = []
        for label, action in [
            ("Check", self.check),
            ("Is my backup complete?", self.verify),
            ("Repair", self.repair),
            ("Make repair data", self.protect),
            ("Those changes were on purpose", self.accept),
        ]:
            button = tk.Button(bar, text=label, command=action)
            button.pack(side="left", padx=(0, 8))
            self.buttons.append(button)

        self.output = scrolledtext.ScrolledText(root, wrap="word", state="disabled")
        self.output.grid(row=3, column=0, columnspan=3, sticky="nsew", padx=8, pady=(4, 8))
        self.say(WELCOME)
        self.recall()

    def recall(self):
        """Fill in the folders used last time."""
        try:
            saved = json.loads(self.memory.read_text(encoding="utf-8"))
            self.folder.set(str(saved.get("folder", "")))
            self.backup.set(str(saved.get("backup", "")))
        except (OSError, ValueError, AttributeError):
            pass  # nothing saved yet, or not readable: start empty

    def remember(self, folder, backup):
        try:
            self.memory.write_text(
                json.dumps({"folder": folder, "backup": backup}), encoding="utf-8"
            )
        except (OSError, ValueError):
            pass  # only a convenience

    def _chooser(self, row, label):
        value = tk.StringVar()
        tk.Label(self.root, text=label).grid(row=row, column=0, sticky="w", padx=8, pady=4)
        tk.Entry(self.root, textvariable=value).grid(row=row, column=1, sticky="ew")

        def choose():
            chosen = filedialog.askdirectory(title=label, mustexist=True)
            if chosen:
                value.set(chosen)

        tk.Button(self.root, text="Choose...", command=choose).grid(row=row, column=2, padx=8)
        return value

    def say(self, text):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("end", text)
        self.output.configure(state="disabled")

    def check(self):
        self.start("check", needs_backup=False)

    def verify(self):
        self.start("verify", needs_backup=True)

    def repair(self):
        folder = self.folder.get().strip()
        self.start("repair", needs_backup=not (folder and protection(folder)))

    def protect(self):
        self.start("protect", needs_backup=False)

    def accept(self):
        if messagebox.askyesno(
            "Are you sure?",
            "Everything Check reported will be recorded as correct. Files that are "
            "gone will be forgotten.\n\nDo this only if you made those changes.",
        ):
            self.start("accept", needs_backup=False, extra=["--all"])

    def offer_damaged(self, text):
        """Ask separately before giving up the chance to repair a file."""
        if messagebox.askyesno(
            "Damaged files",
            "Some files look damaged, so they were not accepted. You can still repair "
            "them from your backup.\n\nAccept them anyway? Only say Yes if you opened "
            "them and they are right. After that they cannot be repaired.",
            default="no",
            icon="warning",
        ):
            self.start("accept", needs_backup=False, extra=["--all", "--damaged-too"])

    def offer_record(self):
        if messagebox.askyesno(
            "The record is damaged",
            "stillhere's own list of your files is damaged. Your files have not been "
            "touched.\n\nSet it aside and carry on with the earlier one?",
        ):
            self.start("restore-record", needs_backup=False)

    def start(self, command, needs_backup, extra=()):
        folder, backup = self.folder.get().strip(), self.backup.get().strip()
        if not folder or (needs_backup and not backup):
            self.say("Choose " + ("your files folder" if not folder else "your backup") + " first.")
            return
        if command in ("check", "verify"):
            extra = ["--all"]
        # A backup is used by "repair" whenever one is chosen and can be reached.
        use = needs_backup or (command == "repair" and backup and Path(backup).is_dir())
        arguments = [command, *extra, "--", folder, *([backup] if use else [])]
        self.remember(folder, backup)
        for button in self.buttons:
            button.configure(state="disabled")
        self.looked = 0
        self.say(WORKING)
        # Reading thousands of files takes time; keep the window alive meanwhile.

        def work():
            self.results.put(run(arguments, self.count))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self.wait)

    def count(self, looked):
        self.looked = looked  # called from the working thread; only stores a number

    def wait(self):
        try:
            text = self.results.get_nowait()
        except queue.Empty:
            if self.looked:
                self.say(f"{WORKING}\n\n{self.looked} files looked at so far.")
            self.root.after(100, self.wait)
            return
        self.say(text or "Done.")
        for button in self.buttons:
            button.configure(state="normal")
        if LEFT_DAMAGED in (text or ""):
            self.offer_damaged(text)
        elif WORDS["damaged record"] in (text or ""):
            self.offer_record()


def open_window():
    if sys.platform == "win32":  # otherwise Windows stretches the text until it blurs
        with contextlib.suppress(Exception):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    Window(root)
    root.mainloop()
