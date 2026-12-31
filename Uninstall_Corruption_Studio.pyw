"""
Uninstall Corruption Studio  -  double-click, tick what you want gone, press Uninstall.

Nothing is deleted until you confirm. Your saved corrupted runs are NOT ticked by default.
It never touches your normal Minecraft, Prism, Python itself, or RTC.
"""
import os
import queue
import subprocess
import sys
import threading
import traceback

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
from tkinter import messagebox, ttk


class Uninstaller:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.busy = False
        root.title("Uninstall Corruption Studio")
        root.geometry("640x700")
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        self.vars, self.size_lbls = {}, {}

        ttk.Label(root, text="Uninstall Corruption Studio", font=("Segoe UI", 16, "bold")
                  ).pack(pady=(14, 2))
        ttk.Label(root, wraplength=590, justify="center", foreground="#555",
                  text="Tick what you want removed, then press Uninstall. "
                       "Nothing is deleted until you confirm.").pack()

        box = ttk.Frame(root, padding=12)
        box.pack(fill="x")
        self.items = [
            ("work", "Game files and working area",
             f"{C.WORK_DIR}  -  the private Minecraft copy the app downloaded, the target jar, "
             "your settings, the saved button position, gallery thumbnails and clean reference "
             "pictures. You can re-download the game later.", True),
            ("archive", "Your saved corrupted runs",
             f"{C.ARCHIVE_DIR}  -  every world, screenshot and corruption you kept. "
             "THIS CANNOT BE UNDONE. Leave unticked if you want to keep them.", False),
            ("program", "Corruption Studio program files",
             f"{C.PROGRAM_DIR}  -  the app, these tools and the README. "
             "Only the files that came with Corruption Studio are removed.", True),
            ("pip", "Python add-ons installed for it",
             "PySide6 (the window), minecraft-launcher-lib and pyautogui, plus their small "
             "helpers. Python itself, Pillow and psutil are left alone.", False),
        ]
        for key, title, desc, default in self.items:
            self.vars[key] = tk.BooleanVar(value=default)
            item = ttk.Frame(box)
            item.pack(fill="x", pady=6)
            row = ttk.Frame(item)
            row.pack(fill="x")
            ttk.Checkbutton(row, text=title, variable=self.vars[key]).pack(side="left")
            self.size_lbls[key] = ttk.Label(row, text="checking size...", foreground="#0a5")
            self.size_lbls[key].pack(side="left", padx=10)
            ttk.Label(item, text=desc, wraplength=570, foreground="#555", justify="left"
                      ).pack(anchor="w", padx=24)

        ttk.Label(root, wraplength=590, justify="left", foreground="#555", text=(
            "Not removed by this tool: Python, RTC / the RTC Launcher, and your normal Minecraft "
            "or Prism. Remove those from Windows Settings > Apps if you want them gone."
        )).pack(padx=16, pady=(4, 2), anchor="w")
        ttk.Button(root, text="Open Windows Apps settings",
                   command=lambda: os.startfile("ms-settings:appsfeatures")).pack(pady=2)

        self.go = tk.Button(root, text="Uninstall selected", bg="#c62828", fg="white",
                            activebackground="#8e0000", activeforeground="white",
                            font=("Segoe UI", 13, "bold"), command=self.confirm)
        self.go.pack(fill="x", padx=16, pady=10)
        self.log = tk.Text(root, height=9, state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        threading.Thread(target=self.measure, daemon=True).start()
        root.after(200, self.poll)

    # ---- sizes ----
    def measure(self):
        sizes = {
            "work": C.dir_size(C.WORK_DIR) if C.WORK_DIR.exists() else None,
            "archive": C.dir_size(C.ARCHIVE_DIR) if C.ARCHIVE_DIR.exists() else None,
            "program": sum(C.dir_size(C.PROGRAM_DIR / f) for f in C.PROGRAM_FILES
                           if (C.PROGRAM_DIR / f).exists()),
            "pip": -1,
        }
        self.q.put(("sizes", sizes))

    def say(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---- confirm + run ----
    def confirm(self):
        if self.busy:
            return
        chosen = [k for k, v in self.vars.items() if v.get()]
        if not chosen:
            return messagebox.showinfo("Nothing selected", "Tick at least one item first.")
        names = {k: t for k, t, _d, _x in self.items}
        text = "This will permanently delete:\n\n" + "\n".join(f"  - {names[k]}" for k in chosen)
        if "archive" in chosen:
            text += ("\n\nWARNING: this includes ALL your saved corrupted runs "
                     "(worlds, screenshots, jars). That cannot be undone.")
        text += "\n\nAny running game / Corruption Studio window will be closed first.\n\nContinue?"
        if not messagebox.askyesno("Confirm uninstall", text, icon="warning"):
            return
        self.busy = True
        self.go.config(state="disabled")
        threading.Thread(target=self.run, args=(chosen,), daemon=True).start()

    def out(self, msg):
        self.q.put(("log", msg))

    def run(self, chosen):
        try:
            os.chdir(os.path.expanduser("~"))       # never sit inside a folder we delete
            self.out("Closing Corruption Studio and the game if they are running...")
            C.stop_processes(C.find_processes(studio=True, rtc=False, old_scripts=True), self.out)

            if "work" in chosen:
                self.out(f"Deleting {C.WORK_DIR} ...")
                C.delete_paths([C.WORK_DIR], self.out, allowed=[C.WORK_DIR])
                self.out("  done." if not C.WORK_DIR.exists() else "  some files could not be removed.")
            if "archive" in chosen:
                self.out(f"Deleting {C.ARCHIVE_DIR} ...")
                C.delete_paths([C.ARCHIVE_DIR], self.out, allowed=[C.ARCHIVE_DIR])
                self.out("  done." if not C.ARCHIVE_DIR.exists() else "  some files could not be removed.")
            if "pip" in chosen:
                self.out("Uninstalling Python add-ons (this takes a few seconds)...")
                exe = sys.executable.replace("pythonw.exe", "python.exe")
                r = subprocess.run([exe, "-m", "pip", "uninstall", "-y", *C.PIP_PACKAGES],
                                   capture_output=True, text=True, creationflags=C.CREATE_NO_WINDOW)
                self.out("  done." if r.returncode == 0 else "  pip reported a problem:\n" + r.stderr[-300:])
            if "program" in chosen:
                self.remove_program()
            self.out("\nFinished. You can close this window.")
        except Exception:  # noqa: BLE001
            self.out("ERROR:\n" + traceback.format_exc())
        self.q.put(("finished", None))

    def remove_program(self):
        self.out(f"Removing program files from {C.PROGRAM_DIR} ...")
        leftovers = []
        for name in C.PROGRAM_FILES:
            p = C.PROGRAM_DIR / name
            if not p.exists():
                continue
            if p.is_dir():
                ok = C.force_rmtree(p)
            else:
                ok = C.force_remove_file(p)
            if not ok:
                leftovers.append(p)
        try:
            C.PROGRAM_DIR.rmdir()                    # only succeeds if the folder is now empty
            self.out("  program folder removed.")
        except OSError:
            if leftovers:
                self.out("  a few files are still in use; scheduling them for deletion...")
                self.schedule(leftovers)
            else:
                self.out("  (the folder still holds other files of yours, so it was left in place)")

    @staticmethod
    def schedule(paths):
        cmds = " & ".join(f'del /f /q "{p}"' for p in paths)
        subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & {cmds} & rmdir "{C.PROGRAM_DIR}"',
                         creationflags=C.CREATE_NO_WINDOW, shell=True)

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.say(val)
                elif kind == "sizes":
                    for k, v in val.items():
                        lbl = self.size_lbls[k]
                        if v is None:
                            lbl.config(text="not found", foreground="#888")
                            self.vars[k].set(False)
                        elif v < 0:
                            lbl.config(text="")
                        else:
                            lbl.config(text=C.fmt_size(v))
                elif kind == "finished":
                    self.busy = False
                    self.go.config(state="normal")
        except queue.Empty:
            pass
        self.root.after(200, self.poll)


if __name__ == "__main__":
    C.run_gui(Uninstaller)
