"""
EMERGENCY STOP  -  one big red button for Corruption Studio.

Double-click to open. Press the red button (or Ctrl+Alt+Shift+X anywhere in Windows) and it:
  1. force-kills the Minecraft game and Corruption Studio (and optionally RTC / FileStub)
  2. deletes the temporary files of the current attempt (test jars, temp worlds, crash dumps)
  3. deletes abnormally huge files (zip-bomb / runaway-file protection)
It never touches your saved runs unless one of them contains a file over the size limit.

Leave this window open while you run Corruption Studio: it also watches memory and disk
and presses the button for you if something runs away.

Instant, no-window version:  EMERGENCY_STOP_NOW.bat   (or run this file with --now)
"""
import ctypes
import json
import os
import queue
import sys
import threading
import time
import traceback
from ctypes import wintypes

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
from tkinter import ttk

HOTKEY_TEXT = "Ctrl+Alt+Shift+X"
DEFAULTS = {
    "studio": True, "rtc": True, "temp": True, "big": True, "extra": "",
    "auto": True, "proc_gb": 6.0, "disk_gb": 5.0, "work_gb": 8.0, "file_gb": 1.0, "ram_pct": 95,
}


def settings_path():
    return C.WORK_DIR / "emergency_settings.json"


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(settings_path().read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        pass
    return s


def save_settings(s):
    try:
        C.WORK_DIR.mkdir(parents=True, exist_ok=True)
        settings_path().write_text(json.dumps(s, indent=2), encoding="utf-8")
    except OSError:
        pass


def opts_from_settings(s):
    return {"studio": s["studio"], "rtc": s["rtc"], "temp": s["temp"], "big": s["big"],
            "big_gb": float(s["file_gb"]),
            "extra": [x.strip() for x in str(s["extra"]).split(",") if x.strip()]}


# ---------------------------- global hotkey ----------------------------
def hotkey_thread(q):
    """Ctrl+Alt+Shift+X works from anywhere in Windows, even when this window isn't focused."""
    try:
        user32 = ctypes.windll.user32
        mods = 0x0001 | 0x0002 | 0x0004 | 0x4000     # ALT | CTRL | SHIFT | NOREPEAT
        if not user32.RegisterHotKey(None, 1, mods, ord("X")):
            q.put(("hotkey", False))
            return
        q.put(("hotkey", True))
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:                # WM_HOTKEY
                q.put(("panic", "hotkey"))
    except Exception:  # noqa: BLE001
        q.put(("hotkey", False))


# ---------------------------- the window ----------------------------
class Panic:
    def __init__(self, root):
        self.root = root
        self.s = load_settings()
        self.q = queue.Queue()
        self.busy = False
        self.cooldown_until = 0
        self.closing = False
        self.snapshot = opts_from_settings(self.s)
        root.title("EMERGENCY STOP")
        root.geometry("500x760")
        root.attributes("-topmost", True)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.build()
        threading.Thread(target=self.sampler, daemon=True).start()
        if os.name == "nt":
            threading.Thread(target=hotkey_thread, args=(self.q,), daemon=True).start()
        root.after(300, self.poll)

    def build(self):
        pad = {"padx": 12}
        ttk.Label(self.root, text="If the game or your PC starts freezing, press the red button.",
                  wraplength=460, justify="center").pack(pady=(12, 6), **pad)
        self.btn = tk.Button(self.root, text="EMERGENCY STOP", bg="#d32f2f", fg="white",
                             activebackground="#8e0000", activeforeground="white",
                             font=("Segoe UI", 26, "bold"), height=2, relief="raised", bd=6,
                             command=lambda: self.panic("button"))
        self.btn.pack(fill="x", **pad)
        self.status = tk.StringVar(value="Ready")
        self.status_lbl = tk.Label(self.root, textvariable=self.status, font=("Segoe UI", 12, "bold"),
                                   fg="#2e7d32")
        self.status_lbl.pack(pady=6)
        self.hotkey_var = tk.StringVar(value=f"Hotkey {HOTKEY_TEXT}: starting...")
        ttk.Label(self.root, textvariable=self.hotkey_var, foreground="#555").pack()

        # live meters
        meters = ttk.LabelFrame(self.root, text="Live monitor (updates every 3 seconds)", padding=8)
        meters.pack(fill="x", padx=12, pady=8)
        self.m = {k: tk.StringVar(value="...") for k in ("procs", "big", "ram", "disk", "work", "file")}
        for i, (k, label) in enumerate([("procs", "Programs running"), ("big", "Biggest program"),
                                        ("ram", "PC memory in use"), ("disk", "Free disk space"),
                                        ("work", "Game working area"), ("file", "Biggest single file")]):
            ttk.Label(meters, text=label).grid(row=i, column=0, sticky="w")
            ttk.Label(meters, textvariable=self.m[k]).grid(row=i, column=1, sticky="w", padx=14)

        # what the button does
        opt = ttk.LabelFrame(self.root, text="What the button does", padding=8)
        opt.pack(fill="x", padx=12)
        ttk.Label(opt, text="Always: stops the Minecraft game.").pack(anchor="w")
        self.v = {}
        for key, text in [("studio", "Also close Corruption Studio"),
                          ("rtc", "Also close RTC / FileStub"),
                          ("temp", "Delete this attempt's temporary files"),
                          ("big", "Delete abnormally huge files (zip-bomb protection)")]:
            self.v[key] = tk.BooleanVar(value=self.s[key])
            ttk.Checkbutton(opt, text=text, variable=self.v[key]).pack(anchor="w")
        row = ttk.Frame(opt)
        row.pack(fill="x", pady=(4, 0))
        ttk.Label(row, text="Extra program names to close (comma separated):").pack(anchor="w")
        self.v["extra"] = tk.StringVar(value=self.s["extra"])
        ttk.Entry(row, textvariable=self.v["extra"]).pack(fill="x")
        ttk.Label(row, text="e.g. RTC.exe, BizHawk.exe", foreground="#777").pack(anchor="w")

        # watchdog
        wd = ttk.LabelFrame(self.root, text="Automatic trigger (watchdog)", padding=8)
        wd.pack(fill="x", padx=12, pady=8)
        self.v["auto"] = tk.BooleanVar(value=self.s["auto"])
        ttk.Checkbutton(wd, text="Press the button for me if any of these limits is passed:",
                        variable=self.v["auto"]).grid(row=0, column=0, columnspan=2, sticky="w")
        for i, (key, label) in enumerate([("proc_gb", "One program uses more than (GB of RAM)"),
                                          ("ram_pct", "PC memory in use above (%)"),
                                          ("disk_gb", "Free disk space below (GB)"),
                                          ("work_gb", "Game working area larger than (GB)"),
                                          ("file_gb", "Any single file larger than (GB)")], start=1):
            ttk.Label(wd, text=label).grid(row=i, column=0, sticky="w")
            self.v[key] = tk.StringVar(value=str(self.s[key]))
            ttk.Entry(wd, textvariable=self.v[key], width=7).grid(row=i, column=1, padx=8)

        self.logbox = tk.Text(self.root, height=7, state="disabled", font=("Consolas", 9))
        self.logbox.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.say("Watchdog is on. Keep this window open while you run Corruption Studio.")

    # ---- helpers ----
    def say(self, msg):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def collect(self):
        """Read the boxes (main thread only). Bad numbers fall back to the defaults."""
        for k in ("studio", "rtc", "temp", "big", "auto"):
            self.s[k] = bool(self.v[k].get())
        self.s["extra"] = self.v["extra"].get()
        for k in ("proc_gb", "disk_gb", "work_gb", "file_gb", "ram_pct"):
            try:
                self.s[k] = float(self.v[k].get())
            except ValueError:
                self.s[k] = DEFAULTS[k]
        save_settings(self.s)
        self.snapshot = opts_from_settings(self.s)
        return self.snapshot

    # ---- background sampling (no tk access in here) ----
    def sampler(self):
        tick = 0
        while not self.closing:
            try:
                o = self.snapshot
                procs = C.find_processes(o["studio"], o["rtc"], o["extra"])
                top = max(procs, key=lambda p: p["rss"], default=None)
                m = {"count": len(procs),
                     "top": (top["why"], top["rss"]) if top else None,
                     "ram": C.mem_percent(), "disk": C.free_disk_gb()}
                if tick % 3 == 0:
                    m["work"] = C.dir_size(C.WORK_DIR)
                    m["bigfile"] = C.biggest_file([C.WORK_DIR, C.ARCHIVE_DIR])
                self.q.put(("metrics", m))
            except Exception:  # noqa: BLE001
                pass
            tick += 1
            time.sleep(3)

    # ---- the action ----
    def panic(self, why):
        if self.busy:
            return
        self.busy = True
        opts = self.collect()
        self.say(f"EMERGENCY STOP triggered ({why}).")
        self.status.set("STOPPING...")
        self.status_lbl.config(fg="#c62828")
        self.btn.config(state="disabled")

        def work():
            try:
                summary = C.emergency_stop(opts, log=lambda m: self.q.put(("log", m)))
            except Exception:  # noqa: BLE001
                self.q.put(("log", traceback.format_exc()))
                summary = None
            self.q.put(("done", summary))

        threading.Thread(target=work, daemon=True).start()

    def evaluate(self, m):
        if not self.s["auto"] or self.busy or time.time() < self.cooldown_until:
            return
        top = m.get("top")
        s = self.s
        reason = None
        if top and top[1] / 1e9 > s["proc_gb"]:
            reason = f"{top[0]} is using {top[1] / 1e9:.1f} GB of RAM (limit {s['proc_gb']:g})"
        elif m["ram"] is not None and m["count"] and m["ram"] > s["ram_pct"]:
            reason = f"PC memory is {m['ram']}% full (limit {s['ram_pct']:g}%)"
        elif m["disk"] is not None and m["count"] and m["disk"] < s["disk_gb"]:
            reason = f"only {m['disk']:.1f} GB of disk space left (limit {s['disk_gb']:g})"
        elif m.get("work") and m["work"] / 1e9 > s["work_gb"]:
            reason = f"game working area grew to {m['work'] / 1e9:.1f} GB (limit {s['work_gb']:g})"
        elif m.get("bigfile") and m["bigfile"][1] / 1e9 > s["file_gb"]:
            reason = (f"a file reached {m['bigfile'][1] / 1e9:.1f} GB "
                      f"(limit {s['file_gb']:g}): {os.path.basename(m['bigfile'][0])}")
        if reason:
            self.panic("watchdog: " + reason)

    def show_metrics(self, m):
        self.m["procs"].set(str(m["count"]))
        self.m["big"].set(f"{m['top'][0]} - {C.fmt_size(m['top'][1])}" if m["top"] else "none")
        self.m["ram"].set(f"{m['ram']}%" if m["ram"] is not None else "n/a")
        self.m["disk"].set(f"{m['disk']:.1f} GB" if m["disk"] is not None else "n/a")
        if "work" in m:
            self.m["work"].set(C.fmt_size(m["work"]))
            bf = m["bigfile"]
            self.m["file"].set(f"{C.fmt_size(bf[1])} ({os.path.basename(bf[0])})" if bf else "none")

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.say(val)
                elif kind == "metrics":
                    self.collect_quiet()
                    self.show_metrics(val)
                    self.evaluate(val)
                elif kind == "panic":
                    self.panic(val)
                elif kind == "hotkey":
                    self.hotkey_var.set(f"Hotkey {HOTKEY_TEXT}: active" if val
                                        else f"Hotkey {HOTKEY_TEXT}: not available (in use elsewhere)")
                elif kind == "done":
                    self.busy = False
                    self.cooldown_until = time.time() + 60
                    self.btn.config(state="normal")
                    if val is None:
                        self.status.set("Finished with errors - see the log")
                        self.status_lbl.config(fg="#ef6c00")
                    else:
                        self.status.set(f"Stopped. Freed {C.fmt_size(val['freed'])}.")
                        self.status_lbl.config(fg="#2e7d32")
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(300, self.poll)

    def collect_quiet(self):
        """Keep the sampler's copy of the options fresh without writing the settings file."""
        try:
            self.snapshot = {
                "studio": bool(self.v["studio"].get()), "rtc": bool(self.v["rtc"].get()),
                "temp": bool(self.v["temp"].get()), "big": bool(self.v["big"].get()),
                "big_gb": self.snapshot["big_gb"],
                "extra": [x.strip() for x in self.v["extra"].get().split(",") if x.strip()]}
            self.s["auto"] = bool(self.v["auto"].get())
            for k in ("proc_gb", "disk_gb", "work_gb", "file_gb", "ram_pct"):
                try:
                    self.s[k] = float(self.v[k].get())
                except ValueError:
                    pass
            self.snapshot["big_gb"] = self.s["file_gb"]
        except Exception:  # noqa: BLE001
            pass

    def on_close(self):
        self.closing = True
        self.collect()
        self.root.destroy()


def run_now():
    """--now : no window, do everything immediately, then show a short summary."""
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    lines = []
    s = load_settings()
    summary = C.emergency_stop(opts_from_settings(s), log=lines.append)
    messagebox.showinfo("Emergency stop finished",
                        f"Stopped {summary['killed']} process(es).\n"
                        f"Freed {C.fmt_size(summary['freed'])}.\n\n" + "\n".join(lines[-12:]))


def main():
    if "--now" in sys.argv:
        return run_now()
    C.run_gui(Panic)


if __name__ == "__main__":
    main()
