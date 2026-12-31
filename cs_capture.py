"""
Taking the game's pictures without taking over the PC.

Windows can copy a window's content even while it is behind other windows (PrintWindow
with PW_RENDERFULLCONTENT), and keys can be posted straight to a window, so screenshots,
F1 (hide the hotbar), F3 (proof screen) and the chat command no longer need the game in
front. Each of those checks that it worked by comparing pictures; if not, it falls back to
the old way for the rest of the task: bring the game forward, press keys, grab the screen.
Engine-side only (imports cs_win32, which makes the process DPI aware).
"""
import ctypes
import time
from ctypes import wintypes

import pyautogui
from PIL import Image, ImageGrab

import cs_pictures
from cs_win32 import focus_window, user32

gdi32 = ctypes.windll.gdi32
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

PW_CLIENTONLY, PW_RENDERFULLCONTENT = 1, 2
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
KEYS = {"f1": (0x70, 0x3B), "f3": (0x72, 0x3D), "t": (0x54, 0x14), "enter": (0x0D, 0x1C), "esc": (0x1B, 0x01)}


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def client_size(hwnd):
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    return rect.right, rect.bottom


def window_image(hwnd):
    """The window's own picture, even when covered. None if Windows can't provide it."""
    w, h = client_size(hwnd)
    if w <= 0 or h <= 0:
        return None
    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        if not user32.PrintWindow(hwnd, mem, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            return None
        info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                biPlanes=1, biBitCount=32, biCompression=0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(info), 0):
            return None
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)


def screen_image(hwnd):
    """The old way: what is on screen where the window is (the window must be in front)."""
    w, h = client_size(hwnd)
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return ImageGrab.grab(bbox=(pt.x, pt.y, pt.x + w, pt.y + h), all_screens=True)


def post_key(hwnd, key):
    vk, scan = KEYS[key]
    down = 1 | (scan << 16)
    user32.PostMessageW(hwnd, WM_KEYDOWN, vk, down)
    time.sleep(0.06)
    user32.PostMessageW(hwnd, WM_KEYUP, vk, down | (1 << 30) | (1 << 31))


def post_text(hwnd, text, keyed=False):
    """Type text into the game. keyed: send each character as a full key press (down,
    character, up). Minecraft up to 1.12 (LWJGL 2) needs that; 1.8 drops a character that
    comes without a key press."""
    for ch in text:
        if keyed:
            vk = user32.VkKeyScanW(ord(ch)) & 0xFF
            vk = 0x20 if vk == 0xFF else vk                 # no key for it: any key carries the character
            down = 1 | (user32.MapVirtualKeyW(vk, 0) << 16)
            user32.PostMessageW(hwnd, WM_KEYDOWN, vk, down)
            user32.PostMessageW(hwnd, WM_CHAR, ord(ch), down)
            user32.PostMessageW(hwnd, WM_KEYUP, vk, down | (1 << 30) | (1 << 31))
            time.sleep(0.03)
        else:
            user32.PostMessageW(hwnd, WM_CHAR, ord(ch), 1)
            time.sleep(0.01)


def hotbar(img):
    """The bottom middle of the picture, where the hotbar is."""
    w, h = img.size
    return img.crop((int(w * 0.3), int(h * 0.86), int(w * 0.7), h))


class Capture:
    """Screenshots and key presses for one task. `log` reports a fallback once."""

    def __init__(self, log=print, sleep=time.sleep):
        self.log, self.sleep = log, sleep
        self.background = True       # pictures without bringing the game forward
        self.post_keys = True        # keys straight to the game's window

    def _old_way(self, why):
        if self.background or self.post_keys:
            self.log(f"   ({why}; bringing the game window to the front for pictures from now on)")
        self.background = self.post_keys = False

    def grab(self, hwnd):
        if self.background:
            img = window_image(hwnd)
            problem = cs_pictures.problem(img) if img is not None else "nothing"
            if problem in (None, "a loading screen"):
                return img                      # that is what the game is showing
            # Black, flat or nothing: either the game shows that, or Windows can't copy this
            # window. Look at the screen, then copy the window again at the same moment, so a
            # frame that just changed (loading screen -> terrain) isn't mistaken for a failure.
            if not focus_window(hwnd):
                return img if img is not None else screen_image(hwnd)
            shown = screen_image(hwnd)
            again = window_image(hwnd)
            if cs_pictures.problem(shown) is None:
                if again is None or cs_pictures.problem(again) is not None:
                    self._old_way("Windows couldn't copy the game's picture in the background")
                return shown
            return again if again is not None else shown
        focus_window(hwnd)
        return screen_image(hwnd)

    def press(self, hwnd, key, check=None):
        """Press a key in the game. check(before, after) says whether it worked; if posting
        the key didn't do anything, the key is pressed the old way."""
        if self.post_keys:
            before = self.grab(hwnd) if check else None
            post_key(hwnd, key)
            if not check:
                return
            self.sleep(0.5)
            if check(before, self.grab(hwnd)):
                return
            self._old_way("the game didn't react to keys sent in the background")
        if focus_window(hwnd):
            pyautogui.press(key)
            self.sleep(0.4)

    def hide_hud(self, hwnd):
        self.press(hwnd, "f1", check=lambda a, b: cs_pictures.difference(hotbar(a), hotbar(b)) > 0.01)

    def proof(self, hwnd, path):
        """A picture with the F3 debug screen open (it shows the run's own version name)."""
        self.press(hwnd, "f3", check=lambda a, b: cs_pictures.difference(a, b) > 0.02)
        self.sleep(0.7)
        self.grab(hwnd).save(path)
        self.press(hwnd, "f3")
        self.sleep(0.3)

    def chat_command(self, hwnd, command, keyed=False):
        if self.post_keys:
            post_key(hwnd, "t")
            self.sleep(0.4)
            post_text(hwnd, command, keyed)
            self.sleep(0.2)
            post_key(hwnd, "enter")
            return
        if not focus_window(hwnd):
            raise RuntimeError("couldn't bring the game window forward")
        pyautogui.press("t")
        self.sleep(0.3)
        pyautogui.typewrite(command, interval=0.02)
        self.sleep(0.2)
        pyautogui.press("enter")

    def take(self, hwnd, path, previous=None, retry_after=1.0):
        """Save a picture to `path`. A black, loading-screen or unchanged picture is taken
        once more after `retry_after` seconds. Returns (image, problem or None)."""
        img = self.grab(hwnd)
        problem = cs_pictures.problem(img)
        if problem is None and previous is not None and cs_pictures.same_picture(img, previous):
            problem = "the same as the one before"
        if problem:
            self.sleep(retry_after)
            again = self.grab(hwnd)
            p2 = cs_pictures.problem(again)
            if p2 is None and previous is not None and cs_pictures.same_picture(again, previous):
                p2 = "the same as the one before"
            if p2 is None or problem == "the same as the one before":
                img, problem = again, p2
        img.save(path)
        return img, problem
