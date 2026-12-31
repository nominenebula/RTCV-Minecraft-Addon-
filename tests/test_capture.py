"""Picture checks and background capture: what counts as a useless picture, retakes,
falling back to the old way, and Windows copying a covered window's picture."""
import random
import subprocess
import sys
import time
import unittest
from unittest import mock

import sandbox  # noqa: F401  (must come first)
import cs_capture
import cs_pictures
from PIL import Image


def noise(colour, spread=12, size=(320, 180), seed=1, block=8):
    """A textured picture around one colour, in blocks like Minecraft's textures (pixel-sized
    noise would average away when the checks shrink the picture)."""
    rng = random.Random(seed)
    img = Image.new("RGB", size)
    for by in range(0, size[1], block):
        for bx in range(0, size[0], block):
            c = tuple(max(0, min(255, ch + rng.randint(-spread, spread))) for ch in colour)
            img.paste(c, (bx, by, bx + block, by + block))
    return img


def scene(seed=1):
    """Something worth looking at: sky over darker ground, with texture."""
    img = noise((110, 160, 230), 20, seed=seed)
    img.paste(noise((60, 110, 40), 30, (320, 100), seed=seed + 1), (0, 80))
    return img


class Pictures(unittest.TestCase):
    def test_useless_pictures_are_recognised(self):
        self.assertEqual(cs_pictures.problem(Image.new("RGB", (320, 180))), "black")
        self.assertEqual(cs_pictures.problem(Image.new("RGB", (320, 180), (20, 20, 160))), "a single colour")
        self.assertEqual(cs_pictures.problem(noise((34, 24, 17), 8)), "a loading screen")

    def test_dark_corrupted_terrain_is_kept(self):
        # measured on real runs: these looked like dirt to a looser test
        self.assertIsNone(cs_pictures.problem(noise((32, 7, 6), 16)))          # deep red
        diagonal = Image.new("RGB", (320, 180))
        diagonal.putdata([(200, 120, 20) if (x + y) % 120 < 60 else (5, 5, 5)
                          for y in range(180) for x in range(320)])
        self.assertIsNone(cs_pictures.problem(diagonal))                     # orange and black
        self.assertIsNone(cs_pictures.problem(scene()))

    def test_same_picture(self):
        a = scene(1)
        self.assertTrue(cs_pictures.same_picture(a, a.copy()))
        self.assertFalse(cs_pictures.same_picture(a, scene(5)))


class CaptureLogic(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.logged = []
        self.cap = cs_capture.Capture(log=self.logged.append, sleep=lambda s: None)

    def test_a_bad_picture_is_taken_again(self):
        frames = iter([Image.new("RGB", (320, 180)), scene()])
        with mock.patch.object(cs_capture, "window_image", lambda h: next(frames)), \
                mock.patch.object(cs_capture, "focus_window", lambda h: False):
            img, problem = self.cap.take(1, sandbox.ROOT / "shot_1.png")
        self.assertIsNone(problem)
        self.assertIsNone(cs_pictures.problem(Image.open(sandbox.ROOT / "shot_1.png")))

    def test_still_bad_after_the_retake_is_reported(self):
        dirt = noise((34, 24, 17), 8)
        with mock.patch.object(cs_capture, "window_image", lambda h: dirt), \
                mock.patch.object(cs_capture, "focus_window", lambda h: False):
            _img, problem = self.cap.take(1, sandbox.ROOT / "shot_1.png")
        self.assertEqual(problem, "a loading screen")

    def test_an_unchanged_picture_is_noticed(self):
        same = scene()
        with mock.patch.object(cs_capture, "window_image", lambda h: same.copy()):
            _img, problem = self.cap.take(1, sandbox.ROOT / "shot_2.png", previous=same)
        self.assertEqual(problem, "the same as the one before")

    def test_falls_back_to_the_screen_when_windows_cant_copy_the_game(self):
        with mock.patch.object(cs_capture, "window_image", lambda h: Image.new("RGB", (320, 180))), \
                mock.patch.object(cs_capture, "screen_image", lambda h: scene()), \
                mock.patch.object(cs_capture, "focus_window", lambda h: True):
            img = self.cap.grab(1)
            self.assertIsNone(cs_pictures.problem(img))
            self.assertFalse(self.cap.background)
            self.assertEqual(len(self.logged), 1)
            self.cap.grab(1)
            self.assertEqual(len(self.logged), 1, "the fallback is reported once")

    def test_a_frame_that_just_changed_is_not_a_failure(self):
        # seen with the real game: the copy caught the last black frame, the screen a moment
        # later showed terrain, and copying again also showed terrain -> background copy works
        copies = iter([Image.new("RGB", (320, 180)), scene()])
        with mock.patch.object(cs_capture, "window_image", lambda h: next(copies)), \
                mock.patch.object(cs_capture, "screen_image", lambda h: scene()), \
                mock.patch.object(cs_capture, "focus_window", lambda h: True):
            self.assertIsNone(cs_pictures.problem(self.cap.grab(1)))
        self.assertTrue(self.cap.background)
        self.assertEqual(self.logged, [])

    def test_a_loading_screen_copy_is_believed(self):
        dirt = noise((34, 24, 17), 8)
        with mock.patch.object(cs_capture, "window_image", lambda h: dirt), \
                mock.patch.object(cs_capture, "focus_window", lambda h: self.fail("brought the game forward")):
            self.assertEqual(cs_pictures.problem(self.cap.grab(1)), "a loading screen")

    def test_keys_fall_back_when_the_game_ignores_them(self):
        pressed = []
        with mock.patch.object(cs_capture, "post_key", lambda h, k: None), \
                mock.patch.object(cs_capture, "window_image", lambda h: scene()), \
                mock.patch.object(cs_capture, "focus_window", lambda h: True), \
                mock.patch.object(cs_capture.pyautogui, "press", pressed.append):
            self.cap.hide_hud(1)                       # the picture didn't change: not hidden
        self.assertEqual(pressed, ["f1"])
        self.assertFalse(self.cap.post_keys)

    def test_keys_posted_to_the_window_when_they_work(self):
        frames = iter([scene(1), scene(9)])            # the hotbar area changes after F1
        posted = []
        with mock.patch.object(cs_capture, "post_key", lambda h, k: posted.append(k)), \
                mock.patch.object(cs_capture, "window_image", lambda h: next(frames)), \
                mock.patch.object(cs_capture.pyautogui, "press", lambda k: self.fail("used the keyboard")):
            self.cap.hide_hud(1)
        self.assertEqual(posted, ["f1"])
        self.assertTrue(self.cap.post_keys)


WINDOW = r"""
import tkinter as tk
root = tk.Tk()
root.title("capture test")
root.attributes("-toolwindow", True)
root.geometry("200x100+-32000+-32000")
c = tk.Canvas(root, width=200, height=100, highlightthickness=0)
c.pack()
c.create_rectangle(0, 0, 100, 100, fill="#ff0000", outline="")
c.create_rectangle(100, 0, 200, 100, fill="#00ff00", outline="")
root.after(15000, root.destroy)
root.mainloop()
"""


class RealWindow(unittest.TestCase):
    def test_a_window_off_screen_is_still_copied(self):
        proc = subprocess.Popen([sys.executable, "-c", WINDOW], creationflags=0x08000000)
        try:
            from cs_win32 import game_windows
            end, hwnd = time.time() + 10, None
            while time.time() < end and not hwnd:
                hwnd = next((h for h, t in game_windows(proc.pid) if t == "capture test"), None)
                time.sleep(0.2)
            self.assertTrue(hwnd, "the test window never appeared")
            time.sleep(0.5)
            img = cs_capture.window_image(hwnd)
            self.assertIsNotNone(img)
            self.assertEqual(img.size, (200, 100))
            self.assertEqual(img.getpixel((50, 50)), (255, 0, 0))
            self.assertEqual(img.getpixel((150, 50)), (0, 255, 0))
        finally:
            proc.kill()


if __name__ == "__main__":
    unittest.main()
