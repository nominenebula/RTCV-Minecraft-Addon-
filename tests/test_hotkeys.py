"""The Start/Stop hotkey listener can be stopped and started again at once (changing the keys
in Settings) without the old one still holding them."""
import queue
import time
import unittest

import sandbox  # noqa: F401  (keeps the real folders out of reach)
import cs_hotkeys

# an unusual combo, so a real program is unlikely to own it
COMBO = (cs_hotkeys.MOD_CONTROL | cs_hotkeys.MOD_ALT | cs_hotkeys.MOD_SHIFT | cs_hotkeys.MOD_NOREPEAT, ord("J"))


class Hotkeys(unittest.TestCase):
    def test_restarting_the_listener_registers_the_keys_again(self):
        q = queue.Queue()
        ok = []
        for _ in range(3):
            listener = cs_hotkeys.HotkeyListener({cs_hotkeys.HOTKEY_ID_START: (*COMBO, "start")}, q)
            end = time.time() + 3
            while not ok[len(ok):] and time.time() < end:
                try:
                    kind, val = q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if kind == "hotkey_status":
                    ok.append(val[1])
                    break
            listener.stop()
            self.assertFalse(listener._thread.is_alive())
        self.assertEqual(ok, [True, True, True])


if __name__ == "__main__":
    unittest.main()
