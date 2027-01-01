"""The window: one answer, one button, and the pictures it is about.

`story` decides what is said and offered. This file draws it, runs the work on the side
so that the window stays alive, and asks before anything that cannot be taken back.
"""

import contextlib
import ctypes
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import unicodedata
from importlib import resources
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from . import story, weekly
from .backup import Backup, Gone, NoRoom, backup, place, same_disk
from .core import (
    RECORD,
    DamagedRecord,
    NoRecord,
    RecordError,
    Report,
    accept,
    check,
    load,
    protect,
    protection,
    repair,
    restore_record,
    verify,
    walk,
)
from .pictures import small

PAGE, CARD, INK, QUIET, LINE = "#f4f5f7", "#ffffff", "#1c2430", "#566173", "#d5dae1"
BLUE = "#2457a6"
TONES = {  # strong colour, light colour, sign
    story.CALM: (BLUE, "#e9f0fa", "i"),
    story.BUSY: (BLUE, "#e9f0fa", "\u2026"),
    story.GOOD: ("#1b7743", "#e6f4ec", "\u2713"),
    story.WARN: ("#8f5a00", "#fdf2da", "!"),
    story.BAD: ("#b0261e", "#fcebea", "!"),
}
KINDS = {
    "damaged": "Damaged", "missing": "Gone", "changed": "Changed", "unreadable": "Cannot be read",
    "broken": "Does not open", "differs": "Different there", "lacks": "Not there",
    "new": "Not checked yet", "bare": "Not protected", "failed": "Not copied",
}
# Work that is not cut off when the window closes. (A backup can be cut off anywhere.)
FINISH = {"repair", "accept", "record"}


class Stopped(Exception):
    pass


def text(name):
    """A file name need not be valid text, and the window can only show text."""
    return name.encode("utf-8", "backslashreplace").decode("utf-8")


def pictures_folder():
    """The Pictures folder of this user, if there is something in it."""
    found = Path.home() / "Pictures"
    try:
        if sys.platform == "win32":  # OneDrive likes to move it
            import winreg

            place = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, place) as key:
                found = Path(os.path.expandvars(winreg.QueryValueEx(key, "My Pictures")[0]))
        elif sys.platform != "darwin":
            settings = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            for line in (settings / "user-dirs.dirs").read_text(encoding="utf-8").splitlines():
                if line.startswith("XDG_PICTURES_DIR="):
                    named = line.split("=", 1)[1].strip().strip('"')
                    found = Path(named.replace("$HOME", str(Path.home())))
    except (OSError, ValueError):
        pass
    try:
        own = {"desktop.ini", ".localized", ".ds_store"}
        some = found != Path.home() and any(p.name.lower() not in own for p in found.iterdir())
    except OSError:
        some = False
    return found if some else None


def in_backup(backup, name):
    """Where this file should be in the backup, whichever way its accents are stored."""
    for form in (name, unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name)):
        if (Path(backup) / form).is_file():
            return Path(backup) / form
    return None


class Window:
    def __init__(self, root, memory=None):
        self.root, self.memory = root, memory
        self.results = queue.Queue()
        self.job = None  # the name of the work that is going on
        self.stopping = False
        self.closing = False
        self.looked = self.known = 0
        self.again = None
        self.after_backup = "repair"
        self.rows = []
        # Windows does not let a file be replaced while a preview is still reading it.
        self.reading = threading.Lock()
        self.shown = 0  # counts previews, so that a late one is not put in the wrong place
        self.pictures = []  # Tk forgets a picture that nobody holds
        self.story = None

        root.title("stillhere")
        root.configure(background=PAGE)
        with contextlib.suppress(tk.TclError, OSError):
            data = (resources.files("stillhere") / "icon.png").read_bytes()
            self.icon = tk.PhotoImage(data=data, master=root)
            if sys.platform != "darwin":  # there the program itself has the icon
                root.iconphoto(True, self.icon)
        root.protocol("WM_DELETE_WINDOW", self.close)
        # Tk counts in dots, and a dot is small on a sharp screen.
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        wide = min(self.px(940), root.winfo_screenwidth() - 40)
        high = min(self.px(620), root.winfo_screenheight() - 100)
        root.geometry(f"{wide}x{high}")
        root.minsize(min(self.px(760), wide), min(self.px(600), high))
        self._styles()
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        saved = weekly.recall(memory)
        self.folder = tk.StringVar(value=self._path(saved.get("folder")))
        self.backup = tk.StringVar(value=weekly.backup_of(self.folder.get(), memory))
        self.weekly = tk.BooleanVar()
        self._folders()
        self._card()
        self._tiles()
        self._list()
        self.home()
        self._poll()
        self._keep_weekly_working()

    # ── Drawing ──

    def px(self, number):
        return round(number * self.scale)

    @staticmethod
    def _path(saved):
        return saved if isinstance(saved, str) else ""

    def _styles(self):
        px = self.px
        normal = font.nametofont("TkDefaultFont").copy()
        size = max(10, abs(normal.actual("size")))
        normal.configure(size=size)
        self.fonts = {"normal": normal}
        for name, more, weight in (("big", 8, "bold"), ("bold", 0, "bold"), ("sign", 12, "bold")):
            self.fonts[name] = normal.copy()
            self.fonts[name].configure(size=size + more, weight=weight)
        style = ttk.Style(self.root)
        style.theme_use("clam")  # the one theme that takes these colours everywhere
        style.configure(".", background=PAGE, foreground=INK, font=normal, focuscolor=INK)
        style.configure(
            "TButton", background=CARD, bordercolor="#9aa5b4", lightcolor=CARD, darkcolor=CARD,
            padding=(px(12), px(6)),
        )
        style.map("TButton", background=[("disabled", PAGE), ("active", "#e8ecf2")],
                  bordercolor=[("disabled", LINE)],
                  foreground=[("disabled", "#8b95a3")])
        style.configure(
            "Main.TButton", background=BLUE, foreground="#ffffff", bordercolor=BLUE,
            lightcolor=BLUE, darkcolor=BLUE, focuscolor="#ffffff", font=self.fonts["bold"],
            padding=(px(18), px(9)),
        )
        style.map("Main.TButton", background=[("disabled", "#9fb3d1"), ("active", "#1b4687")],
                  foreground=[("disabled", "#ffffff")])
        style.configure("Tile.TCheckbutton", background=CARD, foreground=INK,
                        indicatorsize=px(16), indicatormargin=px(4))
        style.map("Tile.TCheckbutton", background=[("active", CARD)])
        style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=INK,
                        rowheight=normal.metrics("linespace") + px(12), bordercolor=LINE)
        style.map("Treeview", background=[("selected", "#d3e2f7")],
                  foreground=[("selected", INK)])
        style.configure("Treeview.Heading", background=PAGE, foreground=QUIET, relief="flat",
                        font=normal, padding=(px(6), px(4)))
        style.configure("Vertical.TScrollbar", background="#c3cad4", troughcolor=PAGE,
                        bordercolor=PAGE, lightcolor="#c3cad4", darkcolor="#c3cad4",
                        arrowcolor=QUIET, gripcount=0)
        style.configure("Horizontal.TProgressbar", background=BLUE, troughcolor="#cfdcf0",
                        bordercolor="#cfdcf0", lightcolor=BLUE, darkcolor=BLUE)

    def _label(self, parent, words="", style="normal", ink=INK, **more):
        return tk.Label(
            parent, text=words, font=self.fonts[style], foreground=ink,
            background=parent["background"], anchor="w", justify="left", **more,
        )

    def _wrap(self, label, holder, less=0):
        """Text that breaks its lines where the window ends."""
        holder.bind(
            "<Configure>",
            lambda event: label.configure(wraplength=max(self.px(120), event.width - less)),
            add="+",
        )

    def _folders(self):
        px = self.px
        box = tk.Frame(self.root, background=PAGE)
        box.grid(row=0, column=0, sticky="ew", padx=px(20), pady=(px(16), px(6)))
        box.columnconfigure(1, weight=1)
        self.path_labels, self.path_buttons = {}, {}
        for row, (what, title, choose) in enumerate(
            (("folder", "My files", self.choose), ("backup", "My backup", self.choose_backup))
        ):
            self._label(box, title, "bold").grid(row=row, column=0, sticky="w", pady=px(3))
            shown = self._label(box, ink=QUIET)
            shown.grid(row=row, column=1, sticky="ew", padx=px(14))
            button = ttk.Button(box, text="Choose\u2026", command=choose)
            button.grid(row=row, column=2, pady=px(3))
            self.path_labels[what], self.path_buttons[what] = shown, button

    def _card(self):
        px = self.px
        self.card = tk.Frame(self.root, background=CARD)
        self.card.grid(row=1, column=0, sticky="ew", padx=px(20), pady=px(8))
        self.card.columnconfigure(1, weight=1)
        side = px(46)
        self.sign = tk.Canvas(self.card, width=side, height=side, highlightthickness=0)
        self.sign.grid(row=0, column=0, rowspan=2, sticky="n", padx=px(20), pady=px(22))
        self.headline = self._label(self.card, style="big")
        self.headline.grid(row=0, column=1, sticky="ew", padx=(0, px(20)), pady=(px(20), px(4)))
        self.words = self._label(self.card)
        self.words.grid(row=1, column=1, sticky="ew", padx=(0, px(20)))
        for label in (self.headline, self.words):
            self._wrap(label, self.card, px(110))
        self.progress = ttk.Progressbar(self.card, style="Horizontal.TProgressbar")
        self.progress.grid(row=2, column=1, sticky="ew", padx=(0, px(20)), pady=(px(12), 0))
        self.choices = tk.Frame(self.card)
        self.choices.grid(row=3, column=1, sticky="w", pady=(px(14), px(20)))
        self.main = ttk.Button(self.choices, style="Main.TButton")
        self.other = ttk.Button(self.choices)
        self.main.pack(side="left")

    def _tiles(self):
        px = self.px
        self.tiles = tk.Frame(self.root, background=PAGE)
        self.tiles.grid(row=2, column=0, sticky="new", padx=px(20), pady=(px(4), px(16)))
        self.tile_buttons = []
        for column, (title, words, label, command) in enumerate((
            ("Every week", "Looks at this folder once a week and updates your backup, if it is "
             "connected. Stays quiet unless something is wrong.", "Do it every week",
             self.set_weekly),
            ("Your backup", "Compares every file with your backup, so that you know it can be "
             "relied on.", "Is my backup complete?", self.verify),
            ("Without a backup", "Makes repair data that can fix small damage. It takes about an "
             "eighth more room.", "Make repair data", self.protect),
        )):
            self.tiles.columnconfigure(column, weight=1, uniform="tile")
            tile = tk.Frame(self.tiles, background=CARD, highlightthickness=1,
                            highlightbackground=LINE)
            tile.grid(row=0, column=column, sticky="nsew",
                      padx=(px(6) * column, px(6) * (2 - column)))
            tile.columnconfigure(0, weight=1)
            tile.rowconfigure(1, weight=1)
            self._label(tile, title, "bold").grid(sticky="ew", padx=px(16), pady=(px(14), px(4)))
            about = self._label(tile, words, ink=QUIET)
            about.grid(sticky="new", padx=px(16))
            self._wrap(about, tile, px(36))
            if column:
                button = ttk.Button(tile, text=label, command=command)
            else:
                button = ttk.Checkbutton(tile, text=label, command=command,
                                         variable=self.weekly, style="Tile.TCheckbutton")
            button.grid(sticky="w", padx=px(16), pady=px(14))
            self.tile_buttons.append(button)

    def _list(self):
        px = self.px
        self.listing = tk.Frame(self.root, background=PAGE)
        self.listing.grid(row=2, column=0, sticky="nsew", padx=px(20), pady=(px(4), px(16)))
        self.listing.rowconfigure(0, weight=1)
        self.listing.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(self.listing, columns=("kind",), selectmode="extended")
        self.tree.heading("#0", text="File", anchor="w")
        self.tree.heading("kind", text="What is wrong", anchor="w")
        self.tree.column("#0", width=px(150), minwidth=px(100))
        self.tree.column("kind", width=px(130), minwidth=px(90), stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(self.listing, command=self.tree.yview)

        def moved(first, last):  # a bar only if there is something to scroll to
            if float(first) <= 0 and float(last) >= 1:
                bar.grid_remove()
            else:
                bar.grid(row=0, column=1, sticky="ns")
            bar.set(first, last)

        self.tree.configure(yscrollcommand=moved)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self.look())

        side = tk.Frame(self.listing, background=CARD, highlightthickness=1,
                        highlightbackground=LINE)
        side.grid(row=0, column=2, sticky="nsew", padx=(px(12), 0))
        self.box = (px(200), px(140))
        self.views = []
        for column, title in enumerate(("Now", "In your backup")):
            self._label(side, title, "bold").grid(
                row=0, column=column, sticky="w", padx=px(12), pady=(px(10), px(4)))
            view = tk.Canvas(side, width=self.box[0], height=self.box[1], background=PAGE,
                             highlightthickness=0)
            view.grid(row=1, column=column, padx=px(12))
            self.views.append(view)
        self.about = self._label(side)
        self.about.grid(row=2, column=0, columnspan=2, sticky="new", padx=px(12), pady=px(8))
        self._wrap(self.about, side, px(28))
        side.rowconfigure(2, weight=1)
        row = tk.Frame(side, background=CARD)
        row.grid(row=3, column=0, columnspan=2, sticky="w", padx=px(12), pady=(0, px(12)))
        self.fix = ttk.Button(row, command=self.fix_these)
        self.keep = ttk.Button(row, text=story.LABELS["keep"], command=self.keep_these)
        self.find = ttk.Button(row, text="Show in folder", command=self.show_in_folder)

    def tell(self, said):
        """Show a story: the card, and below it the list or the three tiles."""
        self.story = said
        strong, light, sign = TONES[said.tone]
        for part in (self.card, self.sign, self.headline, self.words, self.choices):
            part.configure(background=light)
        self.sign.delete("all")
        side = self.px(46)
        self.sign.create_oval(1, 1, side - 2, side - 2, fill=strong, outline=strong)
        self.sign.create_text(side // 2, side // 2, text=sign, fill="#ffffff",
                              font=self.fonts["sign"])
        self.headline.configure(text=text(said.headline))
        self.words.configure(text=text(said.text))
        self.root.title(f"{text(said.headline)} \u2013 stillhere")
        for button, choice in ((self.main, said.main), (self.other, said.other)):
            button.pack_forget()
            if choice:
                button.configure(text=choice[0], state="normal",
                                 command=lambda act=choice[1]: self.act(act))
                button.pack(side="left", padx=(0, self.px(10)))
        busy = said.tone == story.BUSY
        if busy:
            self.progress.grid()
        else:
            self.progress.stop()
            self.progress.grid_remove()
        for button in (*self.path_buttons.values(), *self.tile_buttons,
                       self.fix, self.keep, self.find):
            button.configure(state="disabled" if busy else "normal")
        for button in self.tile_buttons:
            if not self.folder.get():
                button.configure(state="disabled")
        self._show_paths()
        if busy:
            return
        self.rows = said.rows
        self.tree.delete(*self.tree.get_children())
        for number, row in enumerate(said.rows):
            self.tree.insert("", "end", iid=str(number), text=text(row.name),
                             values=(KINDS[row.kind],))
        if said.rows:
            self.tiles.grid_remove()
            self.listing.grid()
            self.tree.selection_set("0")
            self.tree.focus("0")
            self.look()  # macOS does not report a selection made before the list is seen
        else:
            self.listing.grid_remove()
            self.tiles.grid()
        self.main.focus_set()

    def _show_paths(self):
        for what, value in (("folder", self.folder.get()), ("backup", self.backup.get())):
            gone = value and not Path(value).is_dir()
            if what == "backup" and gone and not weekly.last_backup(self.folder.get(), self.memory):
                gone = not Path(value).parent.is_dir()  # it will be made there
            self.path_labels[what].configure(
                text=text(story.short(value, 70)) + ("  (not connected)" if gone else "")
                if value else "Not chosen yet")
            self.path_buttons[what].configure(text="Change\u2026" if value else "Choose\u2026")
        self.weekly.set(self.folder.get() in weekly.folders(self.memory))

    # ── What the buttons do ──

    def act(self, action):
        {
            "choose": self.choose, "check": self.check, "stop": self.stop,
            "pictures": lambda: self.use(pictures_folder()), "home": self.home,
            "close": self.close, "weekly": self.start_weekly,
            "save": self.save, "heal": lambda: self.save(thorough=True),
            "repair": self.repair, "verify": self.verify, "record": self.earlier_record,
            "backup": lambda: self.choose_backup(go_on=True),
            "again": lambda: (self.again or self.check)(),
        }[action]()

    def home(self):
        folder = self.folder.get()
        if not folder:
            return self.tell(story.welcome(bool(pictures_folder())))
        if not Path(folder).is_dir():
            return self.tell(story.away(folder))
        try:
            known = len(load(folder))
        except DamagedRecord:
            return self.tell(story.record_damaged())
        except OSError as error:
            return self.tell(story.trouble(str(error)))
        self.known = known
        self.tell(story.ready(folder, known, weekly.last_check(folder, self.memory),
                              backed=weekly.last_backup(folder, self.memory)))

    def choose(self):
        chosen = filedialog.askdirectory(
            parent=self.root, title="The folder with your files", mustexist=True,
            initialdir=self.folder.get() or str(Path.home()))
        if chosen:
            self.use(chosen)

    def use(self, folder):
        self.folder.set(str(Path(folder)) if folder else "")
        self.backup.set(weekly.backup_of(self.folder.get(), self.memory))
        weekly.remember(self.memory, folder=self.folder.get(), backup=self.backup.get())
        self.home()

    def choose_backup(self, go_on=False):
        chosen = filedialog.askdirectory(
            parent=self.root, title="A USB disk, or the folder that holds your backup",
            mustexist=True, initialdir=self.backup.get() or str(Path.home()))
        if not chosen:
            return False
        folder, where = self.folder.get(), Path(chosen)
        if folder:
            where = place(folder, chosen)
            if go_on and self.after_backup != "save" and not where.is_dir():
                where = Path(chosen)  # good copies can be found anywhere in it
        self.backup.set(str(where))
        weekly.set_backup(folder, self.backup.get(), self.memory)
        self._show_paths()
        if go_on:
            {"verify": self.verify, "save": self.save, "repair": self.repair}[self.after_backup]()
        elif self.rows:
            self.look()
        return True

    def has_backup(self):
        return bool(self.backup.get()) and Path(self.backup.get()).is_dir()

    def check(self):
        folder, backup = self.folder.get(), self.has_backup()

        def work():
            first = not Path(folder, RECORD).exists()
            if first:  # how many there are is quickly found out, and says how long it takes
                self.known = sum(1 for _ in walk(folder, lambda error: None))
            report = check(folder, progress=self.count)
            if not Path(folder).is_dir():  # pulled out in the middle: nothing is known
                return story.away(folder)
            percent = protection(folder)
            if percent and not report.unsaved:
                protect(folder, percent, self.count, upkeep=False)
            weekly.note_check(folder, self.memory)
            return story.checked(report, load(folder), first, backup, bool(percent))

        self.start("check", work, self.check)

    def save(self, thorough=False):
        """Bring the backup up to date."""
        self.after_backup = "save"
        folder, where = self.folder.get(), self.backup.get()
        if not where:
            return self.choose_backup(go_on=True)
        made_before = weekly.last_backup(folder, self.memory)
        if not made_before and Path(where).is_dir():
            where = str(place(folder, where))
            self.backup.set(where)
            weekly.set_backup(folder, where, self.memory)
        # Where the disk was, there may be nothing now. A backup is not made on thin air.
        if not (Path(where, RECORD).exists() if made_before else Path(where).parent.is_dir()):
            self.again = lambda: self.save(thorough)
            return self.tell(story.backup_away(where))

        def work():
            try:
                done = backup(folder, where, thorough, self.count)
            except NoRoom as error:
                return story.no_room(str(error))
            except Gone:
                return story.pulled_out()
            weekly.note_check(folder, self.memory)
            if not done.failed and not done.unsaved:
                weekly.note_backup(folder, self.memory, thorough=thorough)
            return story.saved(done, load(folder), where, same_disk(folder, where),
                               folder in weekly.folders(self.memory))

        self.start("save", work, lambda: self.save(thorough))

    def verify(self):
        self.after_backup = "verify"
        if not self.has_backup():
            return self.choose_backup(go_on=True)
        folder, backup = self.folder.get(), self.backup.get()
        self.start("verify", lambda: story.compared(*verify(folder, backup, self.count)),
                   self.verify)

    def repair(self, only=None):
        self.after_backup = "repair"
        folder, backup, rows = self.folder.get(), self.backup.get(), self.rows
        have = self.has_backup()
        if not have and protection(folder) is None:
            return self.choose_backup(go_on=True)

        def work():
            restored, failed = repair(folder, [backup] if have else [], only=only,
                                      progress=self.count)
            return story.repaired(restored, failed, rows, have)

        self.start("repair", work, lambda: self.repair(only))

    def protect(self):
        folder = self.folder.get()

        def work():
            if not load(folder):
                check(folder, progress=self.count)  # the first look comes first
            return story.protected(*protect(folder, progress=self.count))

        self.start("protect", work, self.protect)

    def earlier_record(self):
        folder = self.folder.get()

        def work():
            restore_record(folder)
            return story.ready(folder, len(load(folder)))

        self.start("record", work, self.earlier_record)

    def fix_these(self):
        self.repair([r.name for r in self.selected() if "repair" in r.can or "old" in r.can])

    def keep_these(self):
        rows = [row for row in self.selected() if "keep" in row.can]
        question = story.sure(rows)
        if question and not messagebox.askyesno(
            question[0], question[1], parent=self.root, icon="warning", default="no"
        ):
            return
        folder, names, all_rows = self.folder.get(), [row.name for row in rows], self.rows

        def work():
            accept(folder, names)
            return story.accepted(all_rows, names)

        self.start("accept", work, None)

    def start_weekly(self):
        self.main.configure(state="disabled")
        self.weekly.set(True)
        self.set_weekly(say_so=True)

    def set_weekly(self, say_so=False):
        folder, on = self.folder.get(), self.weekly.get()
        self.tile_buttons[0].configure(state="disabled")

        def work():
            try:
                weekly.add(folder, self.memory) if on else weekly.drop(folder, self.memory)
            except weekly.CannotSchedule as error:
                return str(error)
            return ""

        self._aside(work, lambda problem: self._weekly_set(problem, say_so))

    def _weekly_set(self, problem, say_so):
        if self.job is None:
            self.tile_buttons[0].configure(state="normal")
        self._show_paths()
        if problem:
            messagebox.showinfo("This could not be switched on", problem, parent=self.root)
        if say_so and self.job is None:
            self.main.configure(state="normal")
            if not problem:
                self.tell(story.every_week(weekly.last_backup(self.folder.get(), self.memory)))

    def _keep_weekly_working(self):
        """The program may have been moved since the weekly check was switched on."""
        if weekly.folders(self.memory):
            self._aside(lambda: weekly.follow(self.memory), lambda _: None)

    def show_in_folder(self):
        rows = self.selected()
        path = Path(self.folder.get(), rows[0].name) if rows else Path(self.folder.get())
        while not path.exists() and path != path.parent:
            path = path.parent
        with contextlib.suppress(OSError):
            if sys.platform == "win32":
                subprocess.Popen(f'explorer /select,"{path}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])

    # ── The list and the pictures ──

    def selected(self):
        return [self.rows[int(number)] for number in self.tree.selection()
                if int(number) < len(self.rows)]

    def look(self):
        """Show the chosen file as it is now and as it is in the backup."""
        rows = self.selected()
        self.shown += 1
        self.pictures.clear()
        for button in (self.fix, self.keep, self.find):
            button.pack_forget()
        for view in self.views:
            view.delete("all")
        if not rows:
            self.about.configure(text="")
            return
        row = rows[0]
        fixable = [r for r in rows if "repair" in r.can or "old" in r.can]
        keepable = [r for r in rows if "keep" in r.can]
        gap = (0, self.px(8))
        if fixable:
            label = story.LABELS["old" if "old" in fixable[0].can else "repair"]
            if len(fixable) > 1:
                label = f"Bring {len(fixable)} back"
            self.fix.configure(text=label)
            self.fix.pack(side="left", padx=gap)
        if keepable:
            one = "Forget it" if keepable[0].kind == "missing" else story.LABELS["keep"]
            self.keep.configure(text=one if len(keepable) == 1 else f"Keep {len(keepable)} as now")
            self.keep.pack(side="left", padx=gap)
        if len(rows) > 1:
            self.about.configure(text=f"{len(rows)} files selected")
            return
        self.find.pack(side="left")
        self.about.configure(text=text(f"{row.name}\n{row.why[:1].upper()}{row.why[1:]}."))
        for view in self.views:
            self._note(view, "\u2026")
        folder, name = self.folder.get(), row.name
        backup = self.backup.get() if self.has_backup() else ""
        size, turn = self.box, self.shown

        def work():
            now = Path(folder, name)
            if not now.is_file():
                left = (None, "Gone")
            else:
                left = (small(now, *size), "Cannot be shown")
            if not backup:
                return left, (None, "No backup chosen")
            there = in_backup(backup, name)
            if there is None:
                return left, (None, "Not at the same place")
            return left, (small(there, *size), "It is there, but\ncannot be shown")

        def when_free():
            with self.reading:
                return work() if turn == self.shown else None

        self._aside(when_free, lambda found: self._put_pictures(turn, found))

    def _put_pictures(self, turn, found):
        if turn != self.shown or not found:
            return  # another file was chosen meanwhile
        for view, (picture, words) in zip(self.views, found, strict=True):
            view.delete("all")
            try:
                image = tk.PhotoImage(data=picture, master=self.root) if picture else None
            except tk.TclError:
                image = None
            if image is None:
                self._note(view, words)
            else:
                self.pictures.append(image)
                view.create_image(self.box[0] // 2, self.box[1] // 2, image=image)

    def _note(self, view, words):
        view.delete("all")
        view.create_text(self.box[0] // 2, self.box[1] // 2, text=words, fill=QUIET,
                         font=self.fonts["normal"], justify="center", width=self.box[0] - 8)

    # ── Working on the side ──

    def count(self, looked):
        """Called from the working thread, before each file."""
        if looked < self.looked:  # the next round of the same work
            self.since = time.monotonic()
        self.looked = looked
        if self.stopping:
            raise Stopped

    def stop(self):
        self.stopping = True
        self.main.configure(state="disabled", text="Stopping\u2026")

    def start(self, name, work, again):
        if self.job:
            return
        folder = self.folder.get()
        if not folder:
            return self.tell(story.welcome())
        if not Path(folder).is_dir():
            self.again = again
            return self.tell(story.away(folder))
        self.job, self.again, self.stopping, self.looked = name, again, False, 0
        self.since = time.monotonic()
        try:
            self.known = len(load(folder))
        except (RecordError, OSError):
            self.known = 0
        self.tell(story.working(name))
        if self.known:
            self.progress.configure(mode="determinate", maximum=self.known, value=0)
        else:
            self.progress.configure(mode="indeterminate")
            self.progress.start(15)

        def guarded():
            try:
                with weekly.one_at_a_time(self.memory) as mine:
                    if not mine:
                        return story.trouble("stillhere is already checking, perhaps the weekly "
                                             "check. Try again in a while.")
                    with self.reading:
                        return work()
            except Stopped:
                return story.stopped()
            except DamagedRecord:
                return story.record_damaged()
            except NoRecord:
                return story.ready(folder, 0)
            except RecordError as error:
                words = str(error)
                return story.wrong_backup(words[:1].upper() + words[1:] + ".")
            except Exception as error:  # show it: a window that just stops says nothing
                return story.trouble(str(error) or type(error).__name__)

        self._aside(guarded, self._finished)

    def _finished(self, said):
        self.job = None
        if self.closing:
            self.root.destroy()
            return
        self.tell(said)

    def _aside(self, work, then):
        threading.Thread(target=lambda: self.results.put((then, work())), daemon=True).start()

    def _poll(self):
        while True:
            try:
                then, result = self.results.get_nowait()
            except queue.Empty:
                break
            then(result)
            if self.closing and self.job is None:
                return
        if self.job and self.looked:
            took = time.monotonic() - self.since
            said = story.working(self.job, self.looked, self.known, took)
            self.words.configure(text=said.text)
            if self.known:
                self.progress.stop()
                self.progress.configure(mode="determinate", maximum=self.known,
                                        value=min(self.looked, self.known))
        self.root.after(80, self._poll)

    def close(self):
        """Files that are being put back are finished first."""
        if self.job in FINISH:
            self.closing = True
            self.root.withdraw()
        else:
            self.closing, self.stopping = True, True
            self.root.destroy()

    def show_found(self, folder, report):
        """Opened by the weekly check: start with what it found."""
        self.use(folder)
        self.again = self.check
        if isinstance(report, NoRoom):
            self.again = self.save
            self.tell(story.no_room(str(report)))
        elif isinstance(report, Backup):
            self.tell(story.saved(report, load(folder), self.backup.get()))
        elif isinstance(report, RecordError):
            self.tell(story.wrong_backup(str(report)))
        elif isinstance(report, Report):
            self.tell(story.checked(report, load(folder), False, self.has_backup(),
                                    bool(protection(folder))))



def open_window(found=None):
    if sys.platform == "win32":  # otherwise Windows stretches the text until it blurs
        with contextlib.suppress(Exception):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()
    window = Window(root)
    if found:
        window.show_found(*found)
        root.lift()
    root.mainloop()
