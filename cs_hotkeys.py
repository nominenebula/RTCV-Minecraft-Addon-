"""
Global hotkeys for Start/Stop (and the combo EMERGENCY_STOP.pyw already owns).
Same RegisterHotKey + dedicated-message-loop-thread pattern as EMERGENCY_STOP.pyw's
hotkey_thread(), generalised to register more than one key and to be restartable
when the user edits the combo in Settings.
"""
import ctypes
import re
import threading
from ctypes import wintypes

# Plain ctypes, not cs_win32: importing cs_win32 changes how Windows scales the whole
# process, which must not happen in the Qt window (Qt sets that itself).
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
EMERGENCY_HOTKEY = (MOD_CONTROL | MOD_ALT | MOD_SHIFT, ord("X"))   # EMERGENCY_STOP.pyw's Ctrl+Alt+Shift+X
HOTKEY_ID_START = 101
HOTKEY_ID_STOP = 102

DEFAULT_HOTKEYS = {
    "enabled": True,
    "start": "Ctrl+Alt+Shift+S",
    "stop": "Ctrl+Alt+Shift+P",
}

_VK_NAMED = {"space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B}


def parse_hotkey(spec):
    """'Ctrl+Alt+Shift+S' -> (mods, vk). Raises ValueError with a human-readable
    reason for anything it can't turn into a RegisterHotKey() call."""
    parts = [p.strip() for p in (spec or "").split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError("needs at least one modifier and a key, e.g. Ctrl+Alt+Shift+S")
    *mod_names, key = parts
    mods = 0
    for m in mod_names:
        ml = m.lower()
        if ml in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif ml == "alt":
            mods |= MOD_ALT
        elif ml == "shift":
            mods |= MOD_SHIFT
        elif ml in ("win", "windows"):
            mods |= MOD_WIN
        else:
            raise ValueError(f"unknown modifier '{m}'")
    kl = key.lower()
    if kl in _VK_NAMED:
        vk = _VK_NAMED[kl]
    elif re.fullmatch(r"f(1[0-9]|2[0-4]|[1-9])", kl):
        vk = 0x70 + int(kl[1:]) - 1               # VK_F1 .. VK_F24
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())                     # VK codes for '0'-'9'/'A'-'Z' match ASCII
    else:
        raise ValueError(f"unknown key '{key}'")
    return mods | MOD_NOREPEAT, vk


def hotkey_thread(bindings, q):
    """bindings: {hotkey_id: (mods, vk, tag)}. Registers each, reports what worked
    back through q, then runs this thread's own message loop (required by
    RegisterHotKey) until it's sent WM_QUIT. Always unregisters on the way out."""
    user32 = _user32
    registered = []
    try:
        for hk_id, (mods, vk, tag) in bindings.items():
            ok = bool(user32.RegisterHotKey(None, hk_id, mods, vk))
            if ok:
                registered.append(hk_id)
            q.put(("hotkey_status", (tag, ok)))
        q.put(("hotkey_thread_id", _kernel32.GetCurrentThreadId()))
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY and msg.wParam in bindings:
                q.put(("hotkey", bindings[msg.wParam][2]))
    except Exception:  # noqa: BLE001
        pass
    finally:
        for hk_id in registered:
            user32.UnregisterHotKey(None, hk_id)


def stop_hotkey_thread(thread_id):
    """Ends a hotkey_thread (it unregisters its keys on the way out)."""
    if thread_id:
        try:
            _user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
        except OSError:
            pass


class HotkeyListener:
    """One hotkey_thread that can be stopped for sure. stop() waits until the thread has let
    go of its keys, so new ones (the user changed them in Settings) can be registered
    straight after; asking a thread to stop via an id it reports later could miss it, and
    then the old thread kept the keys and the new ones failed."""

    def __init__(self, bindings, q):
        self.thread_id = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(bindings, q), daemon=True)
        self._thread.start()

    def _run(self, bindings, q):
        self.thread_id = _kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # gives the thread its message queue
        self._ready.set()
        hotkey_thread(bindings, q)

    def stop(self, timeout=2.0):
        self._ready.wait(timeout)
        stop_hotkey_thread(self.thread_id)
        self._thread.join(timeout)


def binding_problems(spec_start, spec_stop):
    """(bindings, problems) for the Start/Stop combos, refusing Emergency Stop's combo
    and two identical combos. Shared by both windows."""
    bindings, problems = {}, []
    for hk_id, tag, spec in ((HOTKEY_ID_START, "start", spec_start), (HOTKEY_ID_STOP, "stop", spec_stop)):
        try:
            mods, vk = parse_hotkey(spec)
            if (mods & ~MOD_NOREPEAT, vk) == EMERGENCY_HOTKEY:
                raise ValueError("that's the Emergency Stop hotkey (Ctrl+Alt+Shift+X)")
            bindings[hk_id] = (mods, vk, tag)
        except ValueError as e:
            problems.append(f"{tag.title()}: {e}")
    if HOTKEY_ID_START in bindings and HOTKEY_ID_STOP in bindings and \
            bindings[HOTKEY_ID_START][:2] == bindings[HOTKEY_ID_STOP][:2]:
        problems.append("Start and Stop can't use the same combo")
        del bindings[HOTKEY_ID_STOP]
    return bindings, problems
