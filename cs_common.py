"""
Shared helpers for the Corruption Studio tools
(EMERGENCY_STOP, Uninstall_Corruption_Studio, Clean_Up_Old_Version).
Keep this file in the same folder as those tools.
"""
import ctypes
import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

# ---- where Corruption Studio keeps things (single source of truth: cs_paths.py) ----
from cs_paths import WORK_DIR, MC_DIR, FILESTUB_DIR, TARGET_JAR, ARCHIVE_DIR  # noqa: F401

PROGRAM_DIR = Path(__file__).resolve().parent

APP_VERSION = "2.0"
MADE_BY = "Claude Opus 5.5 and Claude Fable 5.2 (Anthropic)"
CREDIT = f"Corruption Studio {APP_VERSION}, made by {MADE_BY}"

# every file that ships in the program folder (the uninstaller deletes only these)
PROGRAM_FILES = [
    "corruption_studio.py", "cs_common.py", "cs_paths.py", "cs_theme.py", "cs_naming.py",
    "cs_hotkeys.py", "cs_win32.py", "cs_settings.py", "cs_engine.py", "cs_ui.py",
    "cs_worker.py", "cs_protocol.py", "cs_jobobject.py", "cs_library.py", "cs_patch.py", "cs_ui_tk.py",
    "cs_capture.py", "cs_pictures.py", "cs_rtc.py", "cs_title.py",
    "studio", "tests",
    "requirements.txt", "Start Corruption Studio.bat", "tools",
    "README.html", "README.md",
    "1_Install_Requirements.bat", "2_Start_Corruption_Studio.bat",
    "EMERGENCY_STOP.pyw", "EMERGENCY_STOP_NOW.bat",
    "Uninstall_Corruption_Studio.pyw", "Clean_Up_Old_Version.pyw",
    "__pycache__",
]

# Python add-ons that 1_Install_Requirements.bat installs (pillow and psutil are left
# alone because other programs commonly use them)
PIP_PACKAGES = ["minecraft-launcher-lib", "pyautogui", "pymsgbox", "pytweening",
                "pyscreeze", "pygetwindow", "pyrect", "mouseinfo", "pyperclip",
                "PySide6-Essentials", "shiboken6"]

RTC_NAME_HINTS = ["filestub", "rtcv", "rtc_launcher", "rtc launcher", "rtclauncher",
                  "processstub", "standalonertc"]   # StandaloneRTC.exe is RTC's main window
PY_NAMES = {"python.exe", "pythonw.exe", "py.exe", "pyw.exe"}
OLD_SCRIPT_MARKERS = ("mc_rtcv_automation", "mc_corruptor")

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# Python add-ons the app needs: {module to import: name to install}
ADDONS = {"PySide6": "PySide6-Essentials", "minecraft_launcher_lib": "minecraft-launcher-lib",
          "pyautogui": "pyautogui", "PIL": "pillow", "psutil": "psutil"}


def missing_addons():
    """Install names of the add-ons that aren't installed (checked without importing them)."""
    import importlib.util
    return [name for module, name in ADDONS.items() if importlib.util.find_spec(module) is None]


# ============================ formatting / sizes ============================
def fmt_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def dir_size(path):
    path = Path(path)
    try:
        if path.is_file():
            return path.stat().st_size
        if not path.is_dir():
            return 0
    except OSError:
        return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def biggest_file(roots):
    """(path, size) of the largest single file under the given folders, or None."""
    best = None
    for root in roots:
        if not Path(root).is_dir():
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                p = os.path.join(dirpath, f)
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    continue
                if best is None or sz > best[1]:
                    best = (p, sz)
    return best


def find_big_files(limit_bytes, roots=None):
    roots = roots or [WORK_DIR, ARCHIVE_DIR]
    found = []
    for root in roots:
        if not Path(root).is_dir():
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                p = os.path.join(dirpath, f)
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    continue
                if sz > limit_bytes:
                    found.append((Path(p), sz))
    return found


def free_disk_gb():
    try:
        base = WORK_DIR if WORK_DIR.exists() else Path.home()
        return shutil.disk_usage(base).free / 1e9
    except OSError:
        return None


class _MEMSTAT(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def mem_percent():
    """Percent of the PC's RAM currently in use (None if unknown)."""
    try:
        st = _MEMSTAT()
        st.dwLength = ctypes.sizeof(st)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return int(st.dwMemoryLoad)
    except Exception:  # noqa: BLE001
        return None


# ============================ safe deleting ============================
def is_within(child, parent):
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except (ValueError, OSError):
        return False


def assert_deletable(path, allowed):
    """Refuse to delete anything that isn't inside one of the allowed folders,
    and never delete a drive root or the user's main folders."""
    p = Path(path).resolve()
    if p.parent == p:
        raise ValueError(f"refusing to delete a drive root: {p}")
    home = Path.home().resolve()
    protected = {home} | {(home / n).resolve() for n in ("Desktop", "Documents", "Downloads")}
    if p in protected:
        raise ValueError(f"refusing to delete a protected folder: {p}")
    if not any(p == Path(a).resolve() or is_within(p, a) for a in allowed):
        raise ValueError(f"not inside a Corruption Studio folder: {p}")


def _fix_readonly(func, path, *_):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:  # noqa: BLE001
        pass


def force_rmtree(path):
    path = Path(path)
    if not path.exists():
        return True
    for _ in range(3):
        try:
            shutil.rmtree(path, onexc=_fix_readonly)
        except TypeError:                       # Python older than 3.12
            shutil.rmtree(path, onerror=_fix_readonly)
        except OSError:
            pass
        if not path.exists():
            return True
        time.sleep(0.7)
    return not path.exists()


def force_remove_file(path):
    path = Path(path)
    for _ in range(3):
        try:
            os.chmod(path, stat.S_IWRITE)
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.5)
    return not path.exists()


def delete_paths(paths, log=None, allowed=None):
    """Delete files/folders inside the allowed Corruption Studio folders.
    Returns the number of bytes freed."""
    allowed = allowed or [WORK_DIR, ARCHIVE_DIR]
    freed = 0
    for p in paths:
        p = Path(p)
        try:
            if not p.exists():
                continue
            assert_deletable(p, allowed)
            size = dir_size(p)
            ok = force_rmtree(p) if (p.is_dir() and not p.is_symlink()) else force_remove_file(p)
            if ok:
                freed += size
                if log:
                    log(f"  deleted {p.name} ({fmt_size(size)})")
            elif log:
                log(f"  could not delete {p} (in use?)")
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"  skipped {p}: {e}")
    return freed


# ============================ leftovers from attempts ============================
def find_temp_items():
    """Files and folders that only exist while an attempt is running (or crashed mid-way)."""
    items = []
    if FILESTUB_DIR.is_dir():
        items += [p for p in FILESTUB_DIR.rglob("*.jar") if p != TARGET_JAR]
    # "-c<name>" where <name> is either the old 6-10 hex digit id, the new
    # "codeword.word.word" three-part id (see corruption_studio.new_run_id()), or the
    # fixed "test00" suffix the "Test one blast" button uses.
    ID_SUFFIX = r"(?:[0-9a-f]{6,10}|[a-z0-9]+\.[a-z0-9]+\.[a-z0-9]+(?:-[0-9a-f]{4})?|test00|reference)"
    versions = MC_DIR / "versions"
    if versions.is_dir():
        items += [d for d in versions.iterdir()
                  if d.is_dir() and re.search(r"-c" + ID_SUFFIX + r"$", d.name)]
    # Game folders: the private one, and one per version older than 1.20 (cs_title.py), which
    # has its own saves, crash reports and Java crash files.
    older = MC_DIR / "older_versions"
    game_dirs = [MC_DIR] + (sorted(d for d in older.iterdir() if d.is_dir()) if older.is_dir() else [])
    for saves in (g / "saves" for g in game_dirs):
        if saves.is_dir():
            # corrupt_<id> during an attempt; play_corrupt_<id>/play_clean_<id> while
            # playing a saved run from the Runs page (see Engine.play_run())
            items += [d for d in saves.iterdir()
                      if d.is_dir() and re.fullmatch(r"(?:corrupt|play_corrupt|play_clean)_" + ID_SUFFIX, d.name)]
    if ARCHIVE_DIR.is_dir():
        items += [p for p in ARCHIVE_DIR.iterdir()
                  if p.name.startswith("_tmp_") or
                  (p.is_file() and p.name.startswith("_console_"))]
    for folder in (WORK_DIR / "rebuild", WORK_DIR / "reference_tmp"):
        if folder.is_dir():
            items += list(folder.iterdir()) if folder.name == "rebuild" else [folder]
    for crash in (g / "crash-reports" for g in game_dirs):
        if crash.is_dir():
            items += list(crash.iterdir())
    for folder in game_dirs + [FILESTUB_DIR]:
        if folder.is_dir():
            items += list(folder.glob("hs_err_pid*.log")) + list(folder.glob("*.hprof"))
    return items


def describe_temp_items(items):
    """One line per kind of leftover, e.g. '  • 52 corrupted jars left in FileStub's folder'."""
    kinds = {}
    for p in items:
        p = Path(p)
        if is_within(p, FILESTUB_DIR):
            k = "corrupted jars left in FileStub's folder"
        elif p.parent == MC_DIR / "versions":
            k = "temporary game versions"
        elif p.parent.name == "saves":
            k = "temporary worlds"
        elif p.parent == ARCHIVE_DIR:
            k = "unfinished run folders"
        elif p.parent.name == "crash-reports":
            k = "crash reports"
        elif is_within(p, WORK_DIR / "rebuild") or p == WORK_DIR / "reference_tmp":
            k = "temporary files"
        else:
            k = "Java crash files"
        kinds[k] = kinds.get(k, 0) + 1
    return [f"  • {n} {k}" for k, n in kinds.items()]


# ============================ processes ============================
def _list_procs_powershell():
    """Fallback when psutil isn't installed."""
    cmd = ["powershell", "-NoProfile", "-Command",
           "Get-CimInstance Win32_Process | "
           "Select-Object ProcessId,Name,CommandLine,WorkingSetSize | ConvertTo-Json -Compress"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                       creationflags=CREATE_NO_WINDOW)
    data = json.loads(r.stdout or "[]")
    if isinstance(data, dict):
        data = [data]
    return [{"pid": int(d["ProcessId"]), "name": d.get("Name") or "",
             "cmdline": d.get("CommandLine") or "", "rss": int(d.get("WorkingSetSize") or 0)}
            for d in data]


def list_procs():
    try:
        import psutil
    except ImportError:
        return _list_procs_powershell()
    out = []
    for p in psutil.process_iter(["pid", "name", "cmdline", "memory_info"]):
        try:
            i = p.info
            mi = i.get("memory_info")
            out.append({"pid": i["pid"], "name": i.get("name") or "",
                        "cmdline": " ".join(i.get("cmdline") or []),
                        "rss": mi.rss if mi else 0})
        except Exception:  # noqa: BLE001
            continue
    return out


def _norm(s):
    return (s or "").lower().replace("/", "\\")


def find_processes(studio=True, rtc=True, extra=(), old_scripts=False):
    """Processes that belong to Corruption Studio. Never returns this tool itself."""
    me = os.getpid()
    mc = _norm(str(MC_DIR))
    extra = [e.strip().lower() for e in extra if e and e.strip()]
    found = []
    for p in list_procs():
        if p["pid"] == me:
            continue
        name = p["name"].lower()
        cmd = _norm(p["cmdline"])
        why = None
        if name in ("java.exe", "javaw.exe") and mc in cmd:
            why = "Minecraft game"
        elif studio and name in PY_NAMES and ("corruption_studio.py" in cmd or "cs_worker.py" in cmd):
            why = "Corruption Studio app"
        elif old_scripts and name in PY_NAMES and any(m in cmd for m in OLD_SCRIPT_MARKERS):
            why = "old script"
        elif rtc and any(h in name for h in RTC_NAME_HINTS):
            why = "RTC / FileStub"
        elif name in extra:
            why = "extra program"
        if why:
            found.append({**p, "why": why})
    return found


def kill_tree(pid):
    """Force-kill a process and everything it started."""
    r = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                       text=True, creationflags=CREATE_NO_WINDOW)
    return r.returncode == 0


def stop_processes(procs, log=None):
    killed = 0
    procs = sorted(procs, key=lambda p: 0 if p["why"] == "Minecraft game" else 1)
    for p in procs:
        ok = kill_tree(p["pid"])
        killed += 1 if ok else 0
        if log:
            log(f"  {'stopped' if ok else 'could not stop'} {p['name']} "
                f"({p['why']}, {fmt_size(p['rss'])} RAM)")
    return killed


# ============================ the built-in watchdog ============================
def watchdog_problem(game_ram_gb, free_disk_gb, log_mb):
    """What is going wrong right now, or None: the game using too much memory, the disk
    nearly full, the PC's memory nearly full, or a game log growing out of control."""
    for p in list_procs():
        if p["name"].lower() in ("java.exe", "javaw.exe") and _norm(str(MC_DIR)) in _norm(p["cmdline"]):
            if p["rss"] > game_ram_gb * 1e9:
                return f"the game is using {p['rss'] / 1e9:.1f} GB of memory (the limit is {game_ram_gb} GB)"
    free = free_disk_gb_now()
    if free is not None and free < free_disk_gb:
        return f"only {free:.1f} GB of disk space is left (the limit is {free_disk_gb} GB)"
    mem = mem_percent()
    if mem is not None and mem >= 97:
        return f"the PC's memory is {mem}% full"
    logs = list(ARCHIVE_DIR.glob("_tmp_*/console.log")) + [WORK_DIR / "reference_tmp" / "console.log"]
    for log in logs:
        try:
            size = log.stat().st_size
        except OSError:
            continue
        if size > log_mb * 1024 * 1024:
            return f"the game's log has grown to {fmt_size(size)} (the limit is {log_mb} MB)"
    return None


def free_disk_gb_now():
    return free_disk_gb()


# ============================ the emergency stop itself ============================
def emergency_stop(opts, log=print):
    """opts: studio, rtc, temp, big (bools), big_gb (float), extra (list of exe names)."""
    summary = {"killed": 0, "freed": 0}
    extra = opts.get("extra", [])

    log("Stopping processes...")
    procs = find_processes(opts.get("studio", True), opts.get("rtc", True), extra)
    summary["killed"] += stop_processes(procs, log)
    time.sleep(1.0)                                       # let file locks release
    left = find_processes(opts.get("studio", True), opts.get("rtc", True), extra)
    if left:
        summary["killed"] += stop_processes(left, log)    # second sweep for stragglers

    if opts.get("temp", True):
        log("Deleting temporary attempt files...")
        summary["freed"] += delete_paths(find_temp_items(), log)

    if opts.get("big", True):
        limit = float(opts.get("big_gb", 1.0)) * 1e9
        log(f"Looking for abnormally huge files (over {limit / 1e9:.1f} GB)...")
        big = find_big_files(limit)
        if not big:
            log("  none found")
        summary["freed"] += delete_paths([p for p, _ in big], log)

    log(f"DONE. Stopped {summary['killed']} process(es), freed {fmt_size(summary['freed'])}.")
    return summary


# ============================ GUI helper ============================
def run_gui(build):
    """Run a Tk app; if it crashes, show the error instead of silently vanishing
    (these tools run without a console window)."""
    import tkinter as tk
    from tkinter import messagebox
    try:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass
        root = tk.Tk()
        build(root)
        root.mainloop()
    except Exception:  # noqa: BLE001
        import traceback
        text = traceback.format_exc()
        try:
            (Path.home() / "corruption_studio_tool_error.txt").write_text(text, encoding="utf-8")
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("Something went wrong",
                                 "The tool hit an error. Details were saved to "
                                 "corruption_studio_tool_error.txt in your user folder.\n\n"
                                 + text[-800:])
        except Exception:  # noqa: BLE001
            pass
