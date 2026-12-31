#!/usr/bin/env python3
"""
Corruption Studio 2.0  -  Minecraft x RTCV FileStub (Java Corruptor) automation, with a window.  Windows.
Made by Claude Opus 5.5 and Claude Fable 5.2 (Anthropic).

Install once:   py -m pip install -r requirements.txt   (or 1_Install_Requirements.bat)
Run:            py corruption_studio.py              the window
                py corruption_studio.py --classic    the older Tk window

Each loop it: clicks RTCV's Blast button -> picks up the new corrupted jar FileStub writes ->
PROVES the jar is really corrupted -> launches Minecraft into a fresh world using that jar ->
PROVES the game is running the corrupted jar and not the clean one -> takes screenshots while
chunks generate -> closes the game cleanly -> keeps the run if it worked or deletes it if not.

Where the code lives:
    studio/          the window (Qt): pages, theme, and the controller that talks to the worker
    cs_worker.py     runs one task (install, run, play...) in a process of its own
    cs_engine.py     what a task does: blast, launch, check, screenshot, keep
    cs_protocol.py   how the window and the worker talk
    cs_jobobject.py  makes Windows end the game whenever its worker or the window ends
    cs_library.py    the archive of kept runs
    cs_settings.py, cs_paths.py, cs_naming.py, cs_hotkeys.py, cs_theme.py, cs_win32.py, cs_common.py
    cs_ui_tk.py      the older Tk window (--classic)
    tests/           py -m unittest discover -s tests -v
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def qt_available():
    try:
        import PySide6.QtWidgets  # noqa: F401
        return True
    except ImportError:
        return False


def run_classic(note=None):
    import tkinter as tk
    from cs_ui_tk import App
    root = tk.Tk()
    app = App(root)
    if note:
        app.log(note)
    root.mainloop()
    return 0


def main():
    if os.name != "nt":
        raise SystemExit("Windows only.")
    if "--classic" in sys.argv:
        return run_classic()
    if not qt_available():
        return run_classic("ERROR: the new window needs PySide6, which isn't installed. Run "
                           "1_Install_Requirements.bat to get it. This is the classic window meanwhile.")
    from studio.main import run
    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
