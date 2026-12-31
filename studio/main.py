"""Starts the Qt window. corruption_studio.py calls run()."""
import sys
import traceback
from pathlib import Path


def run(argv=None):
    # Qt must be set up before any module that changes how Windows scales this process.
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication(list(argv or sys.argv))
    app.setApplicationName("Corruption Studio")
    app.setStyle("Fusion")
    import cs_paths

    window = None

    def report(kind, value, tb):
        """An error in the window is logged and shown in the Log page, not a silent exit."""
        text = "".join(traceback.format_exception(kind, value, tb))
        try:
            cs_paths.WORK_DIR.mkdir(parents=True, exist_ok=True)
            path = cs_paths.WORK_DIR / "window_errors.log"
            if path.exists() and path.stat().st_size > (1 << 20):     # keep it small: start afresh
                path.unlink()
            with open(path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
        if window is not None:
            window.ctl.say("(Window problem, details in window_errors.log:\n" + text[-1200:] + ")", "bad")

    sys.excepthook = report
    try:
        from studio.window import MainWindow     # inside: a broken install is reported, not silent
        window = MainWindow()
    except Exception:  # noqa: BLE001
        text = traceback.format_exc()
        try:
            (Path(cs_paths.WORK_DIR) / "window_errors.log").write_text(text, encoding="utf-8")
        except OSError:
            pass
        QMessageBox.critical(None, "Corruption Studio couldn't start", text[-1500:])
        return 1
    window.show()
    return app.exec()
