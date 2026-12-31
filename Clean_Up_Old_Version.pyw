"""
Clean Up Old Version  -  removes the older scripts you downloaded earlier so you can start
fresh with Corruption Studio.

It looks in Downloads, Desktop, Documents and your user folder for the old files
(mc_corruptor.py, mc_rtcv_automation.py), plus leftovers they made in C:\\mc_corrupt.
Everything found is shown in a list. Nothing is deleted until you press the red button.

By default it KEEPS the game download and template world (Corruption Studio reuses them,
saving you a long re-download) and your saved runs. Two optional boxes let you wipe those too.
"""
import os
import queue
import re
import sys
import threading
import traceback
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import cs_common as C
except ImportError:
    import tkinter
    from tkinter import messagebox
    _r = tkinter.Tk()
    _r.withdraw()
    messagebox.showerror("Missing file", "cs_common.py must be in the same folder as this tool.")
    raise SystemExit

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

OLD_NAME = re.compile(r"^(mc_corruptor|mc_rtcv_automation)[\w.\s()\-]*\.(py|pyc)$", re.I)
SKIP_DIRS = {"appdata", "node_modules", ".git", ".minecraft", "windows", "program files",
             "program files (x86)", "$recycle.bin", "site-packages"}
OLD_ROOT_FILES = ["rtcv_calibration.json", "target.jar", "corrupted.jar"]   # in C:\mc_corrupt


def find_old_scripts(root, max_depth):
    root = Path(root)
    if not root.is_dir():
        return []
    found = []
    base = len(root.parts)
    for dirpath, dirs, files in os.walk(root):
        depth = len(Path(dirpath).parts) - base
        dirs[:] = ([d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
                   if depth < max_depth else [])
        if C.is_within(dirpath, C.PROGRAM_DIR):
            continue
        for f in files:
            if OLD_NAME.match(f):
                found.append(Path(dirpath) / f)
    return found


class Cleaner:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.busy = False
        self.entries = []                 # list of (kind, Path, size)
        self.extra_roots = []
        root.title("Clean Up Old Version")
        root.geometry("720x720")

        ttk.Label(root, text="Clean up the old version", font=("Segoe UI", 16, "bold")
                  ).pack(pady=(14, 2))
        ttk.Label(root, wraplength=680, justify="center", foreground="#555", text=(
            "These are the older files from before Corruption Studio. Select what to delete "
            "(everything is pre-selected), then press the red button.")).pack()

        frame = ttk.Frame(root, padding=(14, 8))
        frame.pack(fill="both", expand=True)
        sb = ttk.Scrollbar(frame)
        sb.pack(side="right", fill="y")
        self.listbox = tk.Listbox(frame, selectmode="extended", height=12, yscrollcommand=sb.set,
                                  font=("Consolas", 9), activestyle="none")
        self.listbox.pack(fill="both", expand=True)
        sb.config(command=self.listbox.yview)

        btns = ttk.Frame(root)
        btns.pack(fill="x", padx=14)
        ttk.Button(btns, text="Rescan", command=self.start_scan).pack(side="left")
        ttk.Button(btns, text="Search another folder...", command=self.add_folder
                   ).pack(side="left", padx=6)
        ttk.Button(btns, text="Select all",
                   command=lambda: self.listbox.select_set(0, "end")).pack(side="left")
        ttk.Button(btns, text="Select none",
                   command=lambda: self.listbox.select_clear(0, "end")).pack(side="left", padx=6)
        self.scan_lbl = ttk.Label(btns, text="", foreground="#0a5")
        self.scan_lbl.pack(side="right")

        fresh = ttk.LabelFrame(root, text="Optional: start completely fresh", padding=8)
        fresh.pack(fill="x", padx=14, pady=10)
        self.fresh_work = tk.BooleanVar(value=False)
        self.fresh_archive = tk.BooleanVar(value=False)
        ttk.Checkbutton(fresh, variable=self.fresh_work, text=(
            f"Also delete the old game download and template world ({C.WORK_DIR})")
        ).pack(anchor="w")
        ttk.Label(fresh, foreground="#777", wraplength=650, text=(
            "Leave this OFF to save a 5-15 minute re-download: the new app reuses it.")
        ).pack(anchor="w", padx=24)
        ttk.Checkbutton(fresh, variable=self.fresh_archive, text=(
            f"Also delete old saved runs ({C.ARCHIVE_DIR})")).pack(anchor="w", pady=(6, 0))
        ttk.Label(fresh, foreground="#c62828", wraplength=650, text=(
            "This permanently deletes any worlds and screenshots you kept. Leave OFF to keep them."
        )).pack(anchor="w", padx=24)

        self.go = tk.Button(root, text="Delete selected", bg="#c62828", fg="white",
                            activebackground="#8e0000", activeforeground="white",
                            font=("Segoe UI", 13, "bold"), command=self.confirm)
        self.go.pack(fill="x", padx=14)
        self.log = tk.Text(root, height=8, state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", padx=14, pady=10)

        root.after(200, self.poll)
        self.start_scan()

    # ---- scanning ----
    def start_scan(self):
        self.scan_lbl.config(text="scanning...")
        self.listbox.delete(0, "end")
        self.entries = []
        threading.Thread(target=self.scan, daemon=True).start()

    def scan(self):
        home = Path.home()
        roots = [(home / "Downloads", 3), (home / "Desktop", 3), (home / "Documents", 3), (home, 1)]
        for od in home.glob("OneDrive*"):
            roots += [(od / "Downloads", 3), (od / "Desktop", 3), (od / "Documents", 3), (od, 1)]
        roots += [(Path(r), 3) for r in self.extra_roots]
        seen, entries = set(), []
        for root, depth in roots:
            for p in find_old_scripts(root, depth):
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    entries.append(("old script", p, C.dir_size(p)))
        for name in OLD_ROOT_FILES:
            p = C.WORK_DIR / name
            if p.is_file():
                entries.append(("old leftover", p, C.dir_size(p)))
        for p in C.find_temp_items():
            entries.append(("temp leftover", p, C.dir_size(p)))
        self.q.put(("scan", entries))

    def add_folder(self):
        folder = filedialog.askdirectory(title="Pick a folder to search")
        if folder:
            self.extra_roots.append(folder)
            self.start_scan()

    # ---- deleting ----
    def confirm(self):
        if self.busy:
            return
        picked = [self.entries[i] for i in self.listbox.curselection()]
        if not picked and not (self.fresh_work.get() or self.fresh_archive.get()):
            return messagebox.showinfo("Nothing selected", "Select at least one item first.")
        text = f"This will permanently delete {len(picked)} listed item(s)"
        if self.fresh_work.get():
            text += f",\nplus the whole folder {C.WORK_DIR}"
        if self.fresh_archive.get():
            text += f",\nplus ALL saved runs in {C.ARCHIVE_DIR}"
        text += ".\n\nAny running old script or game will be closed first.\n\nContinue?"
        if not messagebox.askyesno("Confirm", text, icon="warning"):
            return
        self.busy = True
        self.go.config(state="disabled")
        opts = (self.fresh_work.get(), self.fresh_archive.get())
        threading.Thread(target=self.run, args=(picked, *opts), daemon=True).start()

    def out(self, msg):
        self.q.put(("log", msg))

    def run(self, picked, fresh_work, fresh_archive):
        try:
            os.chdir(os.path.expanduser("~"))
            self.out("Closing old scripts / the game if they are running...")
            C.stop_processes(C.find_processes(studio=True, rtc=False, old_scripts=True), self.out)

            for kind, path, size in picked:
                if kind == "old script":
                    if OLD_NAME.match(path.name) and C.force_remove_file(path):
                        self.out(f"  deleted {path}")
                    else:
                        self.out(f"  could not delete {path}")
                else:
                    C.delete_paths([path], self.out, allowed=[C.WORK_DIR, C.ARCHIVE_DIR])
            if fresh_work:
                self.out(f"Deleting {C.WORK_DIR} ...")
                C.delete_paths([C.WORK_DIR], self.out, allowed=[C.WORK_DIR])
            if fresh_archive:
                self.out(f"Deleting {C.ARCHIVE_DIR} ...")
                C.delete_paths([C.ARCHIVE_DIR], self.out, allowed=[C.ARCHIVE_DIR])
            self.out("\nAll done. Next: double-click 1_Install_Requirements.bat, "
                     "then 2_Start_Corruption_Studio.bat.")
        except Exception:  # noqa: BLE001
            self.out("ERROR:\n" + traceback.format_exc())
        self.q.put(("finished", None))

    # ---- ui plumbing ----
    def say(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.say(val)
                elif kind == "scan":
                    self.entries = val
                    self.listbox.delete(0, "end")
                    for k, p, sz in val:
                        self.listbox.insert("end", f"[{k}]  {p}  ({C.fmt_size(sz)})")
                    self.listbox.select_set(0, "end")
                    self.scan_lbl.config(text=f"{len(val)} item(s) found" if val
                                         else "nothing old found")
                elif kind == "finished":
                    self.busy = False
                    self.go.config(state="normal")
                    self.start_scan()
        except queue.Empty:
            pass
        self.root.after(200, self.poll)


if __name__ == "__main__":
    C.run_gui(Cleaner)
