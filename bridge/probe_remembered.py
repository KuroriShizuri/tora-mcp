#!/usr/bin/env python3
"""REMEMBERED LOCATIONS probe: can a TORA solve be driven BLIND?

User idea: remember the locations of every control the driver touches,
then hide/minimize TORA's window and drive the whole solve from the
cached coordinates + win32 messages only -- NO UIA lookups at all
during the hidden run (UIA is what failed in the hidden/minimized
variants of the minimize experiment).

Two phases, one workflow run, one Reddy Mikks LP (expected z=21 at
Exterior 3, Interior 1.5):

  Phase A (VISIBLE cache run): drive the LP solve with UIA (the
  proven visible path) and record, for every control the flow
  touches, its identity (window class / text / index among siblings)
  and its CLIENT coordinates relative to its parent window -- plus
  the exact keyboard sequence that selects each menu item (mnemonic
  or Down/Enter), validated live in the visible run. The cache is
  saved as bridge/experiments/remembered/CACHE.json. PASS = z == 21,
  validated in-run.

  Phase B (HIDDEN blind run): fresh TORA, window hidden the moment
  it appears (watcher thread, SW_HIDE -- the popup menus #32768 are
  deliberately NOT hidden, see below), and the same solve driven
  ONLY from the cache + win32 messages: raw EnumChildWindows finds
  (no IsWindowVisible gate -- hidden children still enumerate),
  BM_CLICK on real buttons, posted WM_KEYDOWN for menu mnemonics /
  arrows, posted WM_LBUTTONDOWN/UP for the windowless Label5 and
  (first attempt) for the Open dialog's SplitButton, WM_SETTEXT for
  the filename. NO UIA lookups at all in the blind path. Each step
  records its method; a step that cannot be done by message falls
  back to a brief restore + real UIA click, and the flash (restore
  to re-hide, in seconds) is measured and recorded.

Known blocker tested explicitly: the Open dialog's confirm needs a
real mouse click (BM_CLICK is a no-op on the Vista IFileDialog --
round 7, 3 traces). This probe tests whether a POSTED mouse
message pair (WM_LBUTTONDOWN/UP) to the SplitButton hwnd closes it
while hidden -- a different mechanism from BM_CLICK -- and if not,
measures exactly how long the window must be visible for the one
real click.

Why popups are not hidden: hiding a #32768 menu window while its
modal TrackPopupMenu loop is running risks cancelling the tracking.
The popups are ~200x250 px near the taskbar (the minimized owner's
position), visible for well under a second per menu step; the main
form and the file dialog stay hidden. The screenshots record what
was actually visible.

Standing agreement: tora.exe is NEVER modified (sha256 verified
in-run), no memory/DLL injection, no Frida/hooking, no solver
replica, the answer is read from TORA's own print file, no OCR.

Usage (Windows, inside bridge/):
  python probe_remembered.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/remembered/):
  RESULTS.json, MANIFEST.md, CACHE.json, REMEMBERED-print.txt,
  desktop-launch.png, desktop-mid-blind.png, desktop-after.png,
  flash-*.png (only if a restore fallback ran)
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_problem import LPConstraint, LPProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "remembered")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")
CACHE_JSON = os.path.join(OUTDIR, "CACHE.json")
PRINT_TXT = os.path.join(OUTDIR, "REMEMBERED-print.txt")

KNOWN_TORA_SHA256 = (
    "9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe")


def build() -> LPProblem:
    return LPProblem(
        title="Reddy Mikks", sense="Maximize",
        var_names=["Exterior", "Interior"],
        objective=[5, 4],
        constraints=[
            LPConstraint([6, 4], "<=", 24),
            LPConstraint([1, 2], "<=", 6),
            LPConstraint([-1, 1], "<=", 1),
            LPConstraint([0, 1], "<=", 2),
        ],
    )


# ---------------------------------------------------------------- win32
def _win32():
    """ctypes win32 handles (Windows only; import must not crash on Linux)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), (("top", wintypes.LONG)),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT),
                    ("flags", wintypes.UINT),
                    ("showCmd", wintypes.UINT),
                    ("ptMinPosition", POINT),
                    ("ptMaxPosition", POINT),
                    ("rcNormalPosition", RECT)]

    return {
        "ctypes": ctypes, "wintypes": wintypes, "user32": user32,
        "kernel32": kernel32, "RECT": RECT, "POINT": POINT,
        "WINDOWPLACEMENT": WINDOWPLACEMENT,
    }


# Win32 constants used by the blind run (message-only, no UIA).
SW_HIDE = 0
SW_MAXIMIZE = 3
SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9
HWND_TOP = 0
SWP_SHOWWINDOW = 0x0040
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
BM_CLICK = 0x00F5
BM_GETCHECK = 0x00F0
WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_SYSCOMMAND = 0x0112
SC_KEYMENU = 0xF100
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
VK_F10 = 0x79
VK_MENU = 0x12
VK_DOWN = 0x28
VK_UP = 0x26
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B


def _w32_text(user32, hwnd):
    # create_unicode_buffer, NOT a chr(0)*N string: ctypes refuses to
    # convert a str containing NULs (ArgumentError "embedded null
    # character") -- remembered run 3 died exactly here, on the first
    # dialog-recon call.
    buf = ctypes.create_unicode_buffer(512)
    n = user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value if n > 0 else ""


def _w32_class(user32, hwnd):
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClassNameW(hwnd, buf, 256)
    return buf.value if n > 0 else ""


def _w32_rect(user32, RECT, hwnd):
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return [r.left, r.top, r.right, r.bottom]


def _w32_client_rect(user32, RECT, hwnd):
    r = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    return [r.left, r.top, r.right, r.bottom]


def _w32_pid(user32, hwnd):
    pid = (ctypes.c_ulong)(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _enum_top_raw(w32, pid=None):
    """All top-level windows (NO visibility filter) as (hwnd, title, class).

    Unlike the driver's _win32_top_windows this does NOT skip hidden
    windows -- a hidden TORA form and its hidden dialogs still
    enumerate; that is the whole point of the blind run.
    """
    import ctypes
    user32 = w32["user32"]
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        try:
            if pid is not None and _w32_pid(user32, hwnd) != pid:
                return True
            out.append((hwnd, _w32_text(user32, hwnd),
                        _w32_class(user32, hwnd)))
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, None)
    return out


def _descendants_raw(w32, parent):
    """(hwnd, class, text) of every descendant (NO visibility filter).

    Recursive: EnumChildWindows is direct-children only and VB6
    controls often sit inside Frames.
    """
    import ctypes
    user32 = w32["user32"]
    out = []

    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def walk(h):
        @CB
        def cb(hwnd, _):
            try:
                out.append((hwnd, _w32_class(user32, hwnd),
                            _w32_text(user32, hwnd)))
            except Exception:
                pass
            return True

        before = len(out)
        user32.EnumChildWindows(h, cb, None)
        for (ch, _c, _t) in out[before:]:
            walk(ch)

    walk(parent)
    return out


def _find_top_raw(w32, pid, title_re=None, class_name=None, title=None):
    import re
    pat = re.compile(title_re) if title_re else None
    for hwnd, text, cls in _enum_top_raw(w32, pid):
        if class_name and cls != class_name:
            continue
        if title is not None and text != title:
            continue
        if pat is not None and not pat.search(text):
            continue
        return hwnd
    return None


def _find_child_raw(w32, parent, class_name=None, text=None, text_re=None,
                    index=0):
    """Nth descendant of parent matching (class/text); None if absent.

    No visibility filter: hidden children of a hidden form enumerate.
    """
    import re
    pat = re.compile(text_re) if text_re else None
    found = []
    for hwnd, cls, t in _descendants_raw(w32, parent):
        if class_name and cls != class_name:
            continue
        if text is not None and t != text:
            continue
        if pat is not None and not pat.search(t):
            continue
        found.append(hwnd)
    return found[index] if len(found) > index else None


def _wait_raw(fn, timeout, interval=0.1):
    deadline = time.monotonic() + timeout
    while True:
        v = fn()
        if v:
            return v
        if time.monotonic() >= deadline:
            return None
        time.sleep(interval)


def _post_key(w32, hwnd, vk, sys_key=False):
    user32 = w32["user32"]
    down = WM_SYSKEYDOWN if sys_key else WM_KEYDOWN
    up = WM_SYSKEYUP if sys_key else WM_KEYUP
    user32.PostMessageW(hwnd, down, vk, 0)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, up, vk, 0xC0000001)


def _post_click(w32, hwnd, cx, cy):
    """Post WM_LBUTTONDOWN/UP to hwnd at CLIENT coords (cx, cy)."""
    user32 = w32["user32"]
    lparam = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1, lparam)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam)


def _bm_click(w32, hwnd):
    w32["user32"].PostMessageW(hwnd, BM_CLICK, 0, 0)


def _set_text(w32, hwnd, text):
    w32["user32"].SendMessageW(hwnd, WM_SETTEXT, 0, text)


def _get_text(w32, hwnd):
    user32 = w32["user32"]
    buf = ctypes.create_unicode_buffer(1024)
    n = user32.SendMessageW(hwnd, WM_GETTEXT, 1024, buf)
    return buf.value if n > 0 else ""


def _screen_to_client(w32, hwnd, x, y):
    import ctypes
    pt = w32["POINT"](x, y)
    w32["user32"].ScreenToClient(hwnd, ctypes.byref(pt))
    return [pt.x, pt.y]


def _client_to_screen(w32, hwnd, x, y):
    import ctypes
    pt = w32["POINT"](x, y)
    w32["user32"].ClientToScreen(hwnd, ctypes.byref(pt))
    return [pt.x, pt.y]


def _placement(w32, hwnd):
    import ctypes
    wp = w32["WINDOWPLACEMENT"]()
    wp.length = ctypes.sizeof(wp)
    if not w32["user32"].GetWindowPlacement(hwnd, ctypes.byref(wp)):
        return None
    r = wp.rcNormalPosition
    return [wp.showCmd, [r.left, r.top, r.right, r.bottom]]


def _grab_png(path):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        img.save(path)
        return f"{img.size[0]}x{img.size[1]}"
    except Exception as e:  # noqa: BLE001
        return f"failed: {e!r}"

# ---------------------------------------------------------------- phase A
# Visible cache run: drive the LP solve with UIA (the proven path) and
# record every control's identity + client coordinates + the keyboard
# sequence that selects each menu item (validated live). The cache is
# what phase B drives from, with no UIA at all.

MAINMENU_ITEMS = ["             MAIN", "", "Linear Equations",
                  "Linear Programming", "Transportation model",
                  "Integer programming", "Network models",
                  "Project Planning", "Queuing analysis",
                  "Zero-Sum Games", "", "EXIT TORA"]
SOLVEMODIFY_ITEMS = ["   SOLVE/MODIFY", "Solve Problem",
                     "View/Modify Input Data", "MAIN Menu", "Exit TORA"]
ALGEBRAIC_ITEMS = ["Graphical", "Algebraic"]
FINAL_ITEMS = ["Final solution", "Iterations"]


def _uia_rect(el):
    r = el.rectangle()
    return [r.left, r.top, r.right, r.bottom]


def _rel_rect(screen_rect, parent_screen_rect):
    return [screen_rect[0] - parent_screen_rect[0],
            screen_rect[1] - parent_screen_rect[1],
            screen_rect[2] - parent_screen_rect[0],
            screen_rect[3] - parent_screen_rect[1]]


def _win32_path(w32, root_hwnd, target_hwnd):
    """Chain of (class, index-among-same-class-siblings) from root to target.

    A reproducible win32 identity for phase B: re-walk the same chain
    (no hwnd is ever cached -- hwnds die when TORA replaces its form).
    Returns None when the target is not under root.
    """
    import ctypes
    user32 = w32["user32"]

    def children(h):
        out = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def cb(hwnd, _):
            try:
                out.append((hwnd, _w32_class(user32, hwnd),
                            _w32_text(user32, hwnd)))
            except Exception:
                pass
            return True

        user32.EnumChildWindows(h, cb, None)
        return out

    def walk(h, chain):
        for (ch, cls, _t) in children(h):
            # index among siblings with the same class
            sibs = [c for (c, cc, _tt) in children(h) if cc == cls]
            idx = sibs.index(ch) if ch in sibs else 0
            step = {"class": cls, "index": idx}
            if ch == target_hwnd:
                return chain + [step]
            deeper = walk(ch, chain + [step])
            if deeper is not None:
                return deeper
        return None

    return walk(root_hwnd, [])


def _resolve_path(w32, root_hwnd, path):
    """Re-find a control by a _win32_path chain; None when it moved."""
    import ctypes
    user32 = w32["user32"]
    h = root_hwnd
    for step in path or []:
        out = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def cb(hwnd, _):
            try:
                out.append((hwnd, _w32_class(user32, hwnd)))
            except Exception:
                pass
            return True

        user32.EnumChildWindows(h, cb, None)
        sibs = [c for (c, cc) in out if cc == step["class"]]
        if len(sibs) <= step["index"]:
            return None
        h = sibs[step["index"]]
    return h


def _popup_items_uia(form, titles):
    """{title: screen_rect} for the currently open menu popup's items."""
    items = {}
    for t in titles:
        if not t.strip():
            continue
        try:
            el = form.child_window(title=t, control_type="MenuItem",
                                   found_index=0)
            if el.exists(timeout=0):
                items[t] = _uia_rect(el)
        except Exception:
            continue
    return items


def _enabled_index(form, titles, target):
    """1-based position of target among the ENABLED popup items.

    The first Down press selects the first enabled item, so the Down
    count for the target is its enabled position. Returns None when
    the target is not found or is_enabled() is unavailable.
    """
    pos = 0
    for t in titles:
        if not t.strip():
            continue
        try:
            el = form.child_window(title=t, control_type="MenuItem",
                                   found_index=0)
            if not el.exists(timeout=0):
                continue
            try:
                enabled = el.is_enabled()
            except Exception:
                enabled = True
            if not enabled:
                continue
            pos += 1
            if t == target:
                return pos
        except Exception:
            continue
    return None


def _record_button(cache, key, el, form_hwnd, w32, form_rect):
    rect = _uia_rect(el)
    try:
        from tora_driver import ToraDriver  # noqa: F401  (hwnd helper)
    except Exception:
        pass
    hwnd = None
    try:
        hwnd = el.element_info.handle
    except Exception:
        pass
    rec = {"screen_rect": rect,
           "client_rect": _rel_rect(rect, form_rect),
           "hwnd": hwnd,
           "win32_path": (_win32_path(w32, form_hwnd, hwnd)
                          if hwnd else None)}
    cache["controls"][key] = rec
    return rec


def run_visible(driver, w32, problem_path, tora_path):
    """Phase A: visible UIA solve that records the cache. Returns cache."""
    import re
    import tora_driver as dmod
    from pywinauto import Application as UIAApp
    from pywinauto.keyboard import send_keys

    log = driver.log
    cache = {"problem": "Reddy Mikks", "screen": [1024, 768],
             "controls": {}, "menus": {}, "keys": {}, "steps": []}
    steps = cache["steps"]

    def step(name, method, detail=""):
        steps.append({"step": name, "method": method, "detail": detail})
        log(f"[A] {name}: {method} {detail}")

    # --- launch (driver.launch: Popen + UIA connect + main-menu wait)
    app = driver.launch()
    pid = driver.proc.pid
    step("launch", "uia", f"pid={pid}")
    user32 = w32["user32"]
    RECT = w32["RECT"]

    # --- splash: record the Click Here button, then click it (UIA)
    splash = app.window(title="TORA", class_name="ThunderRT6FormDC")
    splash.wait("visible", timeout=10)
    splash_hwnd = driver._win32_find_top(
        title="TORA", class_name="ThunderRT6FormDC", timeout=5.0)
    splash_rect = _w32_rect(user32, RECT, splash_hwnd)
    btn = splash.child_window(title="Click Here", control_type="Button")
    btn.wait("exists", timeout=5)
    btn_rect = _uia_rect(btn)
    cache["controls"]["splash_button"] = {
        "class": "ThunderRT6CommandButton", "text": "Click Here",
        "screen_rect": btn_rect,
        "client_rect": _rel_rect(btn_rect, splash_rect),
        "win32_path": _win32_path(w32, splash_hwnd,
                                  btn.element_info.handle)}
    step("splash", "uia-click", f"button rect {btn_rect}")
    btn.click_input()
    driver._wait_for(driver._win32_menu_form, timeout=5.0,
                     label="splash/real-menu-form", raise_on_timeout=False)
    main_hwnd = driver._win32_find_top(
        title_re="^TORA ", class_name="ThunderRT6FormDC", timeout=5.0)
    main_rect = _w32_rect(user32, RECT, main_hwnd)
    place = _placement(w32, main_hwnd)
    cache["form_normal_rect"] = place[1] if place else None
    cache["form_screen_rect"] = main_rect
    step("main-form", "uia", f"hwnd={main_hwnd:#x} rect={main_rect}")

    # --- election: MainMenu popup, record items, validate the key
    main = app.window(title="TORA  ", class_name="ThunderRT6FormDC")
    main.wait("visible", timeout=10)
    mm = main.child_window(title="MainMenu", control_type="MenuItem")
    mm_rect = _uia_rect(mm)
    cache["controls"]["mainmenu_bar"] = {
        "screen_rect": mm_rect,
        "client_rect": _rel_rect(mm_rect, main_rect)}
    step("elect/open-mainmenu", "uia-click", f"bar rect {mm_rect}")
    mm.click_input()
    popup_hwnd = _wait_raw(
        lambda: _find_top_raw(w32, pid, class_name="#32768"), 3.0)
    popup_rect = _w32_rect(user32, RECT, popup_hwnd) if popup_hwnd else None
    items = _popup_items_uia(main, MAINMENU_ITEMS)
    cache["menus"]["mainmenu"] = {
        "popup_rect": popup_rect,
        "items": [{"index": MAINMENU_ITEMS.index(t), "text": t,
                   "screen_rect": r,
                   "client_rect_rel_popup": (
                       _rel_rect(r, popup_rect) if popup_rect else None)}
                  for t, r in items.items()]}
    # Validate the election key live: mnemonic 'L' first.
    elect_method = None
    try:
        send_keys("l")
        if driver._win32_wait_option_buttons(timeout=3.0):
            elect_method = {"method": "mnemonic", "key": "L"}
    except Exception:
        pass
    if elect_method is None:
        n = _enabled_index(main, MAINMENU_ITEMS, "Linear Programming") or 2
        try:
            for _ in range(n):
                send_keys("{DOWN}")
                time.sleep(0.15)
            send_keys("{ENTER}")
            if driver._win32_wait_option_buttons(timeout=3.0):
                elect_method = {"method": "arrows",
                                "keys": (["Down"] * n + ["Enter"])}
        except Exception:
            pass
    if elect_method is None:
        # Fall back to the proven UIA click; this step is uia-only.
        try:
            main.child_window(title="Linear Programming",
                              control_type="MenuItem",
                              found_index=0).click_input()
            driver._win32_wait_option_buttons(timeout=3.0)
        except Exception as e:
            raise dmod.ToraGuiStepError(
                "remembered/elect", f"election failed: {e!r}") from e
        elect_method = {"method": "uia-only"}
    cache["keys"]["elect"] = elect_method
    step("elect", elect_method["method"], str(elect_method))
    try:
        send_keys("{ESC}")
        driver._wait_form_idle(main, timeout=1.0)
    except Exception:
        pass

    # --- option buttons + Label5 coords (win32, as the driver does)
    if not driver._win32_wait_option_buttons(timeout=5.0):
        raise dmod.ToraGuiStepError(
            "remembered/option-buttons", "no option buttons after 5 s")
    form_hwnd, rects = driver._win32_option_button_rects(timeout=0.0)
    cache["controls"]["option_buttons"] = [
        {"screen_rect": list(r),
         "rel_rect": [r[0] - main_rect[0], r[1] - main_rect[1],
                      r[2] - main_rect[0], r[3] - main_rect[1]]}
        for r in rects]
    low = max(rects, key=lambda r: r[1])
    label5_x, label5_y = low[2] + 100, (low[1] + low[3]) // 2
    label5_client = _screen_to_client(w32, form_hwnd, label5_x, label5_y)
    cache["controls"]["label5"] = {
        "screen": [label5_x, label5_y], "client": label5_client}
    step("option-buttons", "win32-enum",
         f"{len(rects)} radios; Label5 screen ({label5_x},{label5_y}) "
         f"client {label5_client}")

    # --- Option2 radio: BM_CLICK via the driver's win32 path
    clicked = driver._win32_click_option2(main)
    if clicked is None:
        main.child_window(title="Option2",
                          control_type="RadioButton").click_input()
        step("radio-option2", "uia-click", "win32 lookup missed")
    else:
        step("radio-option2", "bm-click", f"hwnd={clicked:#x}")
    try:
        import win32gui
        sel = bool(win32gui.SendMessage(clicked, BM_GETCHECK, 0, 0)) \
            if clicked else "unknown"
    except Exception:
        sel = "unknown"
    cache["controls"]["option2"] = {"rel_top": 262, "selected": sel}

    # --- post-radio form replacement (driver round-7 sequence): the
    # radio click REPLACES the main form, so the pre-click wrapper is
    # stale. Wait on a FRESH win32 hwnd (idle), then poll up to 3 s
    # for the new form to exist and re-resolve `main`. Without this
    # the Label5 post below fails its 0-timeout form lookup mid-swap
    # (remembered run 2: posted=False, no dialog).
    _idle_hwnd = (clicked or driver._win32_find_top(
        title_re="^TORA ", class_name="ThunderRT6FormDC", timeout=1.0))
    if _idle_hwnd:
        driver._wait_idle(_idle_hwnd, timeout=1.0)
    driver._win32_find_top(title_re="^TORA ",
                           class_name="ThunderRT6FormDC", timeout=3.0)
    main = app.window(title_re="^TORA ", class_name="ThunderRT6FormDC")

    # --- Label5: posted click (driver's path), dialog must appear.
    # Mirror the driver exactly: post; if the post is unavailable,
    # real mouse.click immediately; poll for the dialog; retry once
    # with a real mouse click if the post did not open it.
    posted = driver._post_label5_click(None, label5_x, label5_y)
    if not posted:
        from pywinauto import mouse as _mouse0
        _mouse0.click(coords=(label5_x, label5_y))
    step("label5", "posted" if posted else "mouse.click",
         f"screen ({label5_x},{label5_y})")
    dlg_hwnd = driver._win32_find_top(title_re=".*Open.*", timeout=1.5)
    if not dlg_hwnd:
        from pywinauto import mouse as _mouse
        _mouse.click(coords=(label5_x, label5_y))
        dlg_hwnd = driver._win32_find_top(title_re=".*Open.*", timeout=3.5)
        step("label5-retry", "mouse.click", "posted click opened no dialog")
    if not dlg_hwnd:
        raise dmod.ToraGuiStepError(
            "remembered/no-file-dialog", "Label5 produced no Open dialog")
    dlg_rect = _w32_rect(user32, RECT, dlg_hwnd)
    cache["controls"]["dialog"] = {"class": "#32770", "title": "Open",
                                   "screen_rect": dlg_rect}

    # --- dialog recon (UIA identities + win32 paths) + fill
    dlg = app.window(title_re=".*Open.*")
    dlg.wait("visible", timeout=10)
    file_combo = dlg.child_window(title="File name:",
                                  control_type="ComboBox")
    filename_edit = file_combo.child_window(control_type="Edit")
    fe_rect = _uia_rect(filename_edit)
    fe_hwnd = filename_edit.element_info.handle
    cache["controls"]["filename_edit"] = {
        "class": "Edit", "screen_rect": fe_rect,
        "client_rect": _rel_rect(fe_rect, dlg_rect),
        "win32_path": _win32_path(w32, dlg_hwnd, fe_hwnd)}
    open_btn = dlg.child_window(title="Open", control_type="SplitButton")
    ob_rect = _uia_rect(open_btn)
    ob_hwnd = open_btn.element_info.handle
    ob_client = _rel_rect(ob_rect, dlg_rect)
    cache["controls"]["open_button"] = {
        "class": _w32_class(user32, ob_hwnd), "text": "Open",
        "screen_rect": ob_rect, "client_rect": ob_client,
        "center_client": [(ob_client[0] + ob_client[2]) // 2,
                          (ob_client[1] + ob_client[3]) // 2],
        "win32_path": _win32_path(w32, dlg_hwnd, ob_hwnd)}
    try:
        cancel_btn = dlg.child_window(title="Cancel", control_type="Button")
        cb_rect = _uia_rect(cancel_btn)
        cache["controls"]["cancel_button"] = {
            "screen_rect": cb_rect,
            "client_rect": _rel_rect(cb_rect, dlg_rect),
            "win32_path": _win32_path(
                w32, dlg_hwnd, cancel_btn.element_info.handle)}
    except Exception:
        pass
    step("dialog-recon", "uia+win32",
         f"edit path {cache['controls']['filename_edit']['win32_path']}; "
         f"open path {cache['controls']['open_button']['win32_path']}")
    filename_edit.set_text(problem_path)
    open_btn.click_input()
    step("dialog-fill", "uia-set-text+click", problem_path)
    closed = driver._wait_for(
        lambda: driver._win32_find_top(title_re=".*Open.*",
                                       timeout=0.0) is None,
        timeout=5.0, label="open-dialog/close", raise_on_timeout=False)
    if not closed:
        raise dmod.ToraGuiStepError(
            "remembered/dialog-close", "Open dialog did not close")

    # --- input screen: SOLVE Menu button, Save? poll, Solve Problem
    grid = app.window(title_re="^TORA ", class_name="ThunderRT6FormDC")
    grid.wait("visible", timeout=10)
    grid_hwnd = driver._win32_find_top(
        title_re="^TORA ", class_name="ThunderRT6FormDC", timeout=5.0)
    grid_rect = _w32_rect(user32, RECT, grid_hwnd)
    smb = grid.child_window(title="SOLVE Menu", control_type="Button")
    _record_button(cache, "solve_menu_button", smb, grid_hwnd, w32, grid_rect)
    step("solve-menu-button", "uia-record", f"rect {_uia_rect(smb)}")
    smb.click_input()
    # Save? dialog (usually absent for LP) -- driver's combined poll.
    save_hwnd = None
    if grid_hwnd:
        save_hwnd = driver._wait_for(
            lambda: (driver._win32_find_child(grid_hwnd, title="Save?",
                                              timeout=0.0)
                     or driver._win32_find_top(title="Save?",
                                               class_name="#32770",
                                               timeout=0.0)),
            timeout=3.0, label="save-dialog", raise_on_timeout=False)
    cache["save_dialog"] = bool(save_hwnd)
    if save_hwnd:
        try:
            import win32gui
            no_hwnd = driver._win32_find_child(save_hwnd, title="No",
                                               timeout=2.0)
            if no_hwnd:
                win32gui.PostMessage(no_hwnd, BM_CLICK, 0, 0)
                step("save-dialog", "bm-click-no", "")
        except Exception as e:
            step("save-dialog", "failed", repr(e))
    # Settle after the Save? dismissal: the UIA tree goes stale here
    # (remembered run 4) -- idle-wait + re-resolve before any popup
    # lookup, mirroring the driver's _wait_form_idle(grid) after it.
    try:
        driver._wait_form_idle(grid, timeout=1.0)
    except Exception:
        pass
    grid = app.window(title_re="^TORA ", class_name="ThunderRT6FormDC")
    # Solve Problem popup: record items, validate the arrow keys.
    sm_popup = _wait_raw(
        lambda: _find_top_raw(w32, pid, class_name="#32768"), 3.0)
    sm_rect = _w32_rect(user32, RECT, sm_popup) if sm_popup else None
    driver.log(f"[A] solvemodify popup hwnd={sm_popup:#x} rect={sm_rect}"
               if sm_popup else "[A] solvemodify popup: no #32768 found")
    sm_items = _popup_items_uia(grid, SOLVEMODIFY_ITEMS)
    driver.log(f"[A] solvemodify items found: {sorted(sm_items)}")
    cache["menus"]["solvemodify"] = {
        "popup_rect": sm_rect,
        "items": [{"index": SOLVEMODIFY_ITEMS.index(t), "text": t,
                   "screen_rect": r,
                   "client_rect_rel_popup": (
                       _rel_rect(r, sm_rect) if sm_rect else None)}
                  for t, r in sm_items.items()]}
    sp_method = _validate_menu_keys(
        driver, w32, pid, grid, SOLVEMODIFY_ITEMS, "Solve Problem")
    if sp_method is None:
        sp_method = {"method": "uia-only"}
    grid, _sp_el = _wait_menu_item(driver, app, grid,
                                   title_re=".*Solve Problem.*")
    _sp_el.click_input()
    cache["keys"]["solve_problem"] = sp_method
    step("solve-problem", sp_method["method"], str(sp_method))

    # --- Algebraic submenu, then Final solution submenu
    alg_popup = _wait_raw(
        lambda: _find_top_raw(w32, pid, class_name="#32768"), 3.0)
    alg_rect = _w32_rect(user32, RECT, alg_popup) if alg_popup else None
    driver.log(f"[A] algebraic popup hwnd={alg_popup:#x} rect={alg_rect}"
               if alg_popup else "[A] algebraic popup: no #32768 found")
    alg_items = _popup_items_uia(grid, ALGEBRAIC_ITEMS)
    driver.log(f"[A] algebraic items found: {sorted(alg_items)}")
    cache["menus"]["algebraic"] = {
        "popup_rect": alg_rect,
        "items": [{"index": ALGEBRAIC_ITEMS.index(t), "text": t,
                   "screen_rect": r,
                   "client_rect_rel_popup": (
                       _rel_rect(r, alg_rect) if alg_rect else None)}
                  for t, r in alg_items.items()]}
    alg_method = _validate_menu_keys(
        driver, w32, pid, grid, ALGEBRAIC_ITEMS, "Algebraic")
    if alg_method is None:
        alg_method = {"method": "uia-only"}
    grid, _alg_el = _wait_menu_item(driver, app, grid,
                                    title="Algebraic")
    _alg_el.click_input()
    cache["keys"]["algebraic"] = alg_method
    step("algebraic", alg_method["method"], str(alg_method))

    fin_popup = _wait_raw(
        lambda: _find_top_raw(w32, pid, class_name="#32768"), 3.0)
    fin_rect = _w32_rect(user32, RECT, fin_popup) if fin_popup else None
    driver.log(f"[A] final popup hwnd={fin_popup:#x} rect={fin_rect}"
               if fin_popup else "[A] final popup: no #32768 found")
    fin_items = _popup_items_uia(grid, FINAL_ITEMS)
    driver.log(f"[A] final items found: {sorted(fin_items)}")
    cache["menus"]["final"] = {
        "popup_rect": fin_rect,
        "items": [{"index": FINAL_ITEMS.index(t), "text": t,
                   "screen_rect": r,
                   "client_rect_rel_popup": (
                       _rel_rect(r, fin_rect) if fin_rect else None)}
                  for t, r in fin_items.items()]}
    fin_method = _validate_menu_keys(
        driver, w32, pid, grid, FINAL_ITEMS, "Final solution")
    if fin_method is None:
        fin_method = {"method": "uia-only"}
    grid, _fin_el = _wait_menu_item(driver, app, grid,
                                    title="Final solution")
    _fin_el.click_input()
    cache["keys"]["final_solution"] = fin_method
    step("final-solution", fin_method["method"], str(fin_method))

    # --- Go To Output Screen, All Iterations, print
    out_form = app.window(title_re="^TORA ", class_name="ThunderRT6FormDC")
    out_form.wait("visible", timeout=10)
    out_hwnd = driver._win32_find_top(
        title_re="^TORA ", class_name="ThunderRT6FormDC", timeout=5.0)
    out_rect = _w32_rect(user32, RECT, out_hwnd)
    go_btn = out_form.child_window(title="Go To Output Screen",
                                   control_type="Button")
    _record_button(cache, "goto_output_button", go_btn, out_hwnd, w32,
                   out_rect)
    go_btn.click_input()
    step("goto-output", "uia-click", "")
    out_form3 = app.window(title_re="^TORA ", class_name="ThunderRT6FormDC")
    out_form3.wait("visible", timeout=10)
    out3_hwnd = driver._win32_find_top(
        title_re="^TORA ", class_name="ThunderRT6FormDC", timeout=5.0)
    out3_rect = _w32_rect(user32, RECT, out3_hwnd)
    try:
        ai_btn = out_form3.child_window(title="All Iterations",
                                        control_type="Button")
        _record_button(cache, "all_iterations_button", ai_btn, out3_hwnd,
                       w32, out3_rect)
        ai_btn.click_input()
        step("all-iterations", "uia-click", "")
    except Exception as e:
        step("all-iterations", "failed", repr(e))
    wp_btn = out_form3.child_window(title="Write to Printer",
                                    control_type="Button")
    _record_button(cache, "write_printer_button", wp_btn, out3_hwnd, w32,
                   out3_rect)
    text = driver._read_print_output(out_form3)
    step("print", "uia-click+poll", f"{len(text)} chars")
    parsed = dmod.parse_print_output(text)
    if parsed.get("status") == "optimal":
        problem = LPProblem.from_file(problem_path)
        dmod.validate_solution(problem, parsed)
    z = parsed.get("objective_value")
    cache["phase_a"] = {"z": z, "status": parsed.get("status"),
                        "validated": parsed.get("status") == "optimal"}
    step("validate", "parse+validate", f"z={z} status={parsed.get('status')}")
    if z != 21.0 or parsed.get("status") != "optimal":
        raise dmod.ToraGuiStepError(
            "remembered/phase-a", f"phase A did not solve: z={z}")
    with open(os.path.join(OUTDIR, "PHASEA-print.txt"), "w",
              encoding="utf-8") as f:
        f.write(text)
    return cache


def _popup_gone_or_changed(w32, pid, old_popup):
    cur = _find_top_raw(w32, pid, class_name="#32768")
    return cur is None or cur != old_popup


def _go_button_present(form):
    try:
        return form.child_window(
            title="Go To Output Screen",
            control_type="Button").exists(timeout=0)
    except Exception:
        return False


def _validate_menu_keys(driver, w32, pid, form, titles, target):
    """Validate the arrow-key sequence WITHOUT committing a selection.

    Sends Down xN (N = the target's 1-based position among enabled
    items), then checks the target is the highlighted (keyboard-focused)
    item, and leaves the popup open for the caller's UIA click. Returns
    the key record (Down xN + Enter -- Enter activates the highlighted
    item, standard menu behavior), or None when the count model is
    wrong. Never presses Enter here: on a wrong count Enter would
    select the wrong item and navigate away, closing the popup and
    poisoning the fallback (remembered run 6: keys probably selected
    the wrong item, the popup closed, and the 5 s poll found nothing
    even though all five items had been enumerated moments before).
    """
    from pywinauto.keyboard import send_keys
    n = _enabled_index(form, titles, target)
    if not n:
        return None
    try:
        for _ in range(n):
            send_keys("{DOWN}")
            time.sleep(0.15)
        for t in titles:
            if not t.strip():
                continue
            try:
                el = form.child_window(title=t, control_type="MenuItem",
                                       found_index=0)
                if not el.exists(timeout=0):
                    continue
                focused = False
                try:
                    focused = bool(
                        el.element_info.element.CurrentHasKeyboardFocus)
                except Exception:
                    try:
                        focused = bool(el.is_selected())
                    except Exception:
                        pass
                if focused and t == target:
                    return {"method": "arrows",
                            "keys": (["Down"] * n + ["Enter"])}
                if focused:
                    return None  # wrong item highlighted: count model wrong
            except Exception:
                continue
    except Exception:
        pass
    return None

def _wait_menu_item(driver, app, form, title=None, title_re=None,
                    timeout=5.0):
    """Poll until a popup MenuItem exists in the UIA tree, re-resolving
    the form each tick. The popup needs time to appear after the Save?
    dismissal, and the tree goes stale right after it (remembered
    runs 4-5: single-shot lookups failed even though the popup was
    open in the driver's slower flow). Returns (form, wrapper)."""
    kw = {"control_type": "MenuItem"}
    if title is not None:
        kw["title"] = title
    if title_re is not None:
        kw["title_re"] = title_re
    if kw.get("title") in ("Algebraic", "Final solution"):
        kw["found_index"] = 0
    deadline = time.monotonic() + timeout
    last_exc = None
    while time.monotonic() < deadline:
        try:
            el = form.child_window(**kw)
            if el.exists(timeout=0):
                return form, el
        except Exception as e:
            last_exc = e
        time.sleep(0.5)
        try:
            form = app.window(title_re="^TORA ",
                              class_name="ThunderRT6FormDC")
        except Exception:
            pass
    import tora_driver as dmod
    raise dmod.ToraGuiStepError(
        "remembered/menu-item-timeout",
        f"MenuItem {title or title_re} never appeared in {timeout}s: "
        f"{last_exc!r}")


def _uia_menu_click(driver, app, form, title=None, title_re=None):
    """Click a MenuItem via UIA, retrying once after a form re-resolve
    + idle wait. The UIA tree goes stale right after the Save? dialog
    is dismissed (remembered run 4: ElementNotFoundError on the first
    'Solve Problem' lookup even though the popup was open); the retry
    rides that out. Raises on the second failure."""
    kw = {"control_type": "MenuItem"}
    if title is not None:
        kw["title"] = title
    if title_re is not None:
        kw["title_re"] = title_re
    if "title" in kw and kw.get("title") in ("Algebraic", "Final solution"):
        kw["found_index"] = 0
    try:
        form.child_window(**kw).click_input()
        return form
    except Exception:
        form2 = app.window(title_re="^TORA ",
                           class_name="ThunderRT6FormDC")
        try:
            driver._wait_form_idle(form2, timeout=1.0)
        except Exception:
            pass
        form2.child_window(**kw).click_input()
        return form2


# ---------------------------------------------------------------- phase B
# Hidden blind run: fresh TORA, window hidden the moment it appears,
# driven ONLY from the cache + win32 messages. No UIA lookups in the
# blind path. A step that cannot be done by message falls back to a
# brief restore + real UIA click, and the flash is measured.

class _BlindFail(Exception):
    def __init__(self, step, detail=""):
        super().__init__(f"{step}: {detail}")
        self.step = step
        self.detail = detail


def _raw_option_buttons(w32, form_hwnd):
    """ThunderRT6OptionButton descendants, NO visibility gate."""
    return [h for (h, cls, _t) in _descendants_raw(w32, form_hwnd)
            if cls == "ThunderRT6OptionButton"]


def _raw_find_button(w32, form_hwnd, text, class_name=None):
    """First descendant button with exact text (no visibility gate)."""
    for (h, cls, t) in _descendants_raw(w32, form_hwnd):
        if t != text:
            continue
        if class_name and cls != class_name:
            continue
        return h
    return None


def _resolve_button(w32, form_hwnd, controls, key, text, class_name=None):
    """Re-find a cached button by its win32 path (deterministic
    identity), verifying the resolved hwnd's text matches; fall back
    to the first text match. The plain text search can land on a
    hidden duplicate -- the form carries ~50 hidden frames with
    same-text controls -- and a BM_CLICK on the wrong button silently
    does nothing (remembered run 12: SOLVE Menu BM_CLICK fired, but
    no Save? dialog and no popup followed)."""
    user32 = w32["user32"]
    rec = (controls or {}).get(key) or {}
    path = rec.get("win32_path")
    if path:
        h = _resolve_path(w32, form_hwnd, path)
        if h and _w32_text(user32, h) == text:
            return h
    return _raw_find_button(w32, form_hwnd, text, class_name)


def _rect_match(a, b, tol=5):
    if a is None or b is None:
        return None
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def run_blind(driver, w32, problem_path, cache, launch_hidden=False,
              tag="B"):
    """One blind run. Returns a result dict with per-step records."""
    import tora_driver as dmod
    from pywinauto import Application as UIAApp

    log = driver.log
    user32 = w32["user32"]
    RECT = w32["RECT"]
    t_start = time.monotonic()
    steps = []
    flash_total = 0.0
    phase = {"allow_visible": False, "stop": False}
    outcome = {"tag": tag, "launch_hidden": launch_hidden, "pass": False,
               "z": None, "seconds": 0.0, "flash_total_s": 0.0,
               "steps": steps, "watcher_events": [],
               "watcher_samples": []}

    def rec(step, method, detail="", flash=0.0):
        steps.append({"step": step, "method": method, "detail": detail,
                      "flash_s": round(flash, 3)})
        log(f"[{tag}] {step}: {method} {detail}"
            + (f" flash={flash:.2f}s" if flash else ""))

    # --- launch (plain Popen, or STARTUPINFO SW_HIDE when asked)
    exe = driver._require_tora()
    if launch_hidden:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = SW_HIDE
        proc = subprocess.Popen([exe], cwd=os.path.dirname(exe),
                                startupinfo=si)
        rec("launch", "startupinfo-hide", f"pid={proc.pid}")
    else:
        proc = subprocess.Popen([exe], cwd=os.path.dirname(exe))
        rec("launch", "popen+watcher-hide", f"pid={proc.pid}")
    driver.proc = proc
    pid = proc.pid
    outcome["pid"] = pid

    # --- watcher: hide every TORA form/dialog on sight (NOT #32768
    # popups -- hiding a menu window mid-TrackPopupMenu risks
    # cancelling the tracking). Skipped while a restore fallback
    # holds the window visible.
    def watcher():
        hidden = set()
        t0 = time.monotonic()
        shot_done = {"launch": False, "mid": False}
        while not phase["stop"]:
            try:
                if not phase["allow_visible"]:
                    for hwnd, title, cls in _enum_top_raw(w32, pid):
                        if cls in ("ThunderRT6FormDC", "#32770") \
                                and hwnd not in hidden:
                            user32.ShowWindow(hwnd, SW_HIDE)
                            hidden.add(hwnd)
                            outcome["watcher_events"].append({
                                "t": round(time.monotonic() - t0, 2),
                                "kind": "hide",
                                "detail": f"hwnd={hwnd} {title!r} {cls}"})
                now = time.monotonic() - t0
                if not shot_done["launch"] and now >= 0.5:
                    _grab_png(os.path.join(
                        OUTDIR, f"desktop-launch-{tag}.png"))
                    shot_done["launch"] = True
                if not shot_done["mid"] and now >= 4.0:
                    _grab_png(os.path.join(
                        OUTDIR, f"desktop-mid-blind-{tag}.png"))
                    shot_done["mid"] = True
                if int(now) % 2 == 0 and (
                        not outcome["watcher_samples"]
                        or now - outcome["watcher_samples"][-1]["t"] >= 2):
                    form = _find_top_raw(w32, pid, title_re="^TORA ",
                                         class_name="ThunderRT6FormDC")
                    outcome["watcher_samples"].append({
                        "t": round(now, 2),
                        "main": (_placement(w32, form)
                                 if form else None),
                        "foreground_hwnd": user32.GetForegroundWindow(),
                        "dialogs": len([
                            1 for _h, _t, c in _enum_top_raw(w32, pid)
                            if c == "#32770"]),
                        "tora_windows": len(_enum_top_raw(w32, pid))})
            except Exception:
                pass
            time.sleep(0.1)

    th = threading.Thread(target=watcher, daemon=True)
    th.start()

    # --- UIA app for restore fallbacks only (connected by pid; the
    # blind path itself never touches it).
    uia_app = None

    def uia():
        nonlocal uia_app
        if uia_app is None:
            uia_app = UIAApp(backend="uia").connect(process=pid, timeout=10)
        return uia_app

    def restore_flash(action, shot_name=None):
        """Restore the form, run the UIA action, re-hide. Returns flash s."""
        nonlocal flash_total
        t0 = time.monotonic()
        phase["allow_visible"] = True
        try:
            form_hwnd = _find_top_raw(
                w32, pid, title_re="^TORA ", class_name="ThunderRT6FormDC")
            if not form_hwnd:
                form_hwnd = _find_top_raw(
                    w32, pid, title="TORA", class_name="ThunderRT6FormDC")
            if form_hwnd:
                # Maximize (not 1024x700): the cache was recorded with
                # the form maximized ([-8,-8,1032,728]), and a 700-tall
                # restore clips the bottom buttons (SOLVE Menu sits at
                # client y~700) -- remembered run 13's restore click
                # landed below the form.
                user32.ShowWindow(form_hwnd, SW_MAXIMIZE)
            # ALSO restore any #32770 dialog of this pid. The watcher
            # hides them, and a UIA click on a hidden dialog's button
            # cannot land -- remembered run 9: the dialog-open restore
            # restored only the form, the Open dialog stayed hidden,
            # and the UIA click on its SplitButton did nothing
            # ("dialog still open after restore click"). The modal
            # dialog is brought to the front so the click lands on it.
            for hwnd, _t, cls in _enum_top_raw(w32, pid):
                if cls == "#32770":
                    user32.ShowWindow(hwnd, SW_RESTORE)
                    user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0,
                                        SWP_NOMOVE | SWP_NOSIZE |
                                        SWP_SHOWWINDOW)
            time.sleep(0.4)
            if shot_name:
                _grab_png(os.path.join(OUTDIR, shot_name))
            action()
        finally:
            try:
                fh = _find_top_raw(w32, pid, title_re="^TORA ",
                                   class_name="ThunderRT6FormDC")
                if fh:
                    user32.ShowWindow(fh, SW_HIDE)
                for hwnd, _t, cls in _enum_top_raw(w32, pid):
                    if cls == "#32770":
                        user32.ShowWindow(hwnd, SW_HIDE)
            except Exception:
                pass
            phase["allow_visible"] = False
        flash = time.monotonic() - t0
        flash_total += flash
        return flash

    def find_form():
        return _wait_raw(lambda: _find_top_raw(
            w32, pid, title_re="^TORA ", class_name="ThunderRT6FormDC"), 5.0)

    def find_popup(exclude=None):
        def probe():
            h = _find_top_raw(w32, pid, class_name="#32768")
            return h if h is not None and h != exclude else None
        return _wait_raw(probe, 3.0)

    try:
        # --- B1 splash: raw find + BM_CLICK (message-only)
        splash_hwnd = _wait_raw(lambda: _find_top_raw(
            w32, pid, title="TORA", class_name="ThunderRT6FormDC"), 5.0)
        if not splash_hwnd:
            raise _BlindFail("splash", "no splash form in 5 s")
        splash_btn = _find_child_raw(
            w32, splash_hwnd, class_name="ThunderRT6CommandButton",
            text="Click Here")
        if not splash_btn:
            raise _BlindFail("splash", "no Click Here button (raw enum)")
        _bm_click(w32, splash_btn)
        rec("splash", "bm-click", f"button hwnd={splash_btn:#x}")
        main_hwnd = _wait_raw(lambda: _find_top_raw(
            w32, pid, title_re="^TORA ", class_name="ThunderRT6FormDC"),
            5.0)
        if not main_hwnd:
            fl = restore_flash(lambda: uia().window(
                title="TORA",
                class_name="ThunderRT6FormDC").child_window(
                title="Click Here", control_type="Button").click_input(),
                shot_name=f"flash-splash-{tag}.png")
            rec("splash", "restore+uia-click", "", flash=fl)
            main_hwnd = find_form()
            if not main_hwnd:
                raise _BlindFail("splash", "main form never appeared")
        else:
            rec("splash-main-form", "message",
                f"main hwnd={main_hwnd:#x}")

        # --- B2 election: F10/Alt/SC_KEYMENU, then the cached key
        elect = cache["keys"].get("elect") or {"method": "uia-only"}
        popup = None
        method_open = None
        for name, fn in (
                ("F10", lambda: _post_key(w32, main_hwnd, VK_F10)),
                ("Alt", lambda: _post_key(w32, main_hwnd, VK_MENU,
                                          sys_key=True)),
                ("SC_KEYMENU", lambda: user32.PostMessageW(
                    main_hwnd, WM_SYSCOMMAND, SC_KEYMENU, 0))):
            fn()
            popup = _wait_raw(lambda: _find_top_raw(
                w32, pid, class_name="#32768"), 1.5)
            if popup:
                method_open = name
                break
        if not popup:
            fl = restore_flash(lambda: _uia_elect(uia(), elect),
                               shot_name=f"flash-elect-{tag}.png")
            rec("elect", "restore+uia-click", "", flash=fl)
        else:
            rec("elect/open-menu", "message", f"opened by {method_open}")
            if elect["method"] == "mnemonic":
                _post_key(w32, popup, ord(elect["key"]))
            elif elect["method"] == "arrows":
                for k in elect["keys"]:
                    _post_key(w32, popup,
                              VK_DOWN if k == "Down" else VK_RETURN)
                    time.sleep(0.15)
            else:
                popup = None  # uia-only: go to the fallback below
            if popup:
                # Re-find the form: the election may have swapped it.
                main_hwnd = _find_top_raw(
                    w32, pid, title_re="^TORA ",
                    class_name="ThunderRT6FormDC") or main_hwnd
                ok = _wait_raw(lambda: _raw_option_buttons(
                    w32, main_hwnd), 3.0)
                if ok:
                    rec("elect", "message-keys",
                        f"menu via {method_open}, key {elect}")
                else:
                    popup = None
            if not popup:
                fl = restore_flash(lambda: _uia_elect(uia(), elect),
                                   shot_name=f"flash-elect-{tag}.png")
                rec("elect", "restore+uia-click", "", flash=fl)
        # Re-find the form: election may have replaced it.
        main_hwnd = find_form()
        if not main_hwnd:
            raise _BlindFail("elect", "no main form after election")

        # --- B3 option buttons + Option2 radio (BM_CLICK)
        radios = _wait_raw(lambda: _raw_option_buttons(w32, main_hwnd),
                           5.0)
        if not radios:
            fl = restore_flash(lambda: uia().window(
                title="TORA  ",
                class_name="ThunderRT6FormDC").child_window(
                title="Option2", control_type="RadioButton").click_input(),
                shot_name=f"flash-radio-{tag}.png")
            rec("radio-option2", "restore+uia-click", "", flash=fl)
            radios = _raw_option_buttons(w32, main_hwnd)
        else:
            form_rect = _w32_rect(user32, RECT, main_hwnd)
            best = None
            for ch in radios:
                r = _w32_rect(user32, RECT, ch)
                if not r:
                    continue
                rel_top = r[1] - form_rect[1]
                dist = abs(rel_top - 262)
                if dist <= 20 and (best is None or dist < best[0]):
                    best = (dist, ch)
            if best is None:
                raise _BlindFail("radio-option2",
                                 "no radio near rel top 262")
            _bm_click(w32, best[1])
            import ctypes as _ct
            sel = bool(user32.SendMessageW(best[1], BM_GETCHECK, 0, 0))
            rec("radio-option2", "bm-click",
                f"hwnd={best[1]:#x} selected={sel}")
        # The radio click REPLACES the main form -- re-find it before
        # the Label5 post (posting to the dead hwnd opens nothing).
        main_hwnd = find_form()
        if not main_hwnd:
            raise _BlindFail("radio-option2", "no form after radio click")

        # --- B4 Label5: posted click at the cached CLIENT coords
        lc = cache["controls"]["label5"]["client"]
        _post_click(w32, main_hwnd, lc[0], lc[1])
        dlg_hwnd = _wait_raw(lambda: _find_top_raw(
            w32, pid, title_re=".*Open.*", class_name="#32770"), 1.5)
        if not dlg_hwnd:
            _post_click(w32, main_hwnd, lc[0], lc[1])
            dlg_hwnd = _wait_raw(lambda: _find_top_raw(
                w32, pid, title_re=".*Open.*", class_name="#32770"), 1.5)
        if not dlg_hwnd:
            def _uia_label5():
                app = uia()
                m = app.window(title="TORA  ",
                               class_name="ThunderRT6FormDC")
                from pywinauto import mouse as _mouse
                sx, sy = cache["controls"]["label5"]["screen"]
                _mouse.click(coords=(sx, sy))
            fl = restore_flash(_uia_label5,
                               shot_name=f"flash-label5-{tag}.png")
            rec("label5", "restore+mouse-click", "", flash=fl)
            dlg_hwnd = _wait_raw(lambda: _find_top_raw(
                w32, pid, title_re=".*Open.*", class_name="#32770"), 3.0)
            if not dlg_hwnd:
                raise _BlindFail("label5", "no Open dialog after restore")
        else:
            rec("label5", "posted-click", f"client {lc}")
        dlg_rect = _w32_rect(user32, RECT, dlg_hwnd)

        # --- B5 dialog: WM_SETTEXT + posted mouse on the Open button
        fe_path = cache["controls"]["filename_edit"]["win32_path"]
        fe_hwnd = _resolve_path(w32, dlg_hwnd, fe_path)
        if not fe_hwnd:
            raise _BlindFail("dialog-edit",
                             f"filename edit not found by path {fe_path}")
        fe_rect = _w32_rect(user32, RECT, fe_hwnd)
        fe_client = _rel_rect(fe_rect, dlg_rect)
        match = _rect_match(
            fe_client, cache["controls"]["filename_edit"]["client_rect"])
        _set_text(w32, fe_hwnd, problem_path)
        back = _get_text(w32, fe_hwnd)
        if back != problem_path:
            raise _BlindFail("dialog-edit",
                             f"read-back mismatch: {back!r}")
        rec("dialog-edit", "wm-settext",
            f"rect-match={match} read-back ok")
        ob_path = cache["controls"]["open_button"]["win32_path"]
        ob_hwnd = _resolve_path(w32, dlg_hwnd, ob_path)
        if not ob_hwnd:
            raise _BlindFail("dialog-open",
                             f"Open button not found by path {ob_path}")
        cc = cache["controls"]["open_button"]["center_client"]
        _post_click(w32, ob_hwnd, cc[0], cc[1])
        closed = _wait_raw(lambda: not user32.IsWindow(dlg_hwnd), 1.5)
        if not closed:
            # Second posted attempt, then the brief restore fallback.
            _post_click(w32, ob_hwnd, cc[0], cc[1])
            closed = _wait_raw(lambda: not user32.IsWindow(dlg_hwnd), 1.5)
        if closed:
            rec("dialog-open", "posted-mouse",
                "dialog closed by posted WM_LBUTTONDOWN/UP")
        else:
            def _uia_open():
                app = uia()
                d = app.window(title_re=".*Open.*")
                d.wait("visible", timeout=5)
                # Re-set the filename via UIA (the driver's proven
                # path) before clicking Open: the hidden WM_SETTEXT
                # gets the folder right (the dialog navigated there)
                # but the filename field shows empty in the flash
                # screenshot, so the dialog may not commit the name
                # from the raw window text. UIA set_text is what the
                # visible driver flow uses and it works.
                fe = d.child_window(
                    title="File name:",
                    control_type="ComboBox").child_window(
                    control_type="Edit")
                fe.set_text(problem_path)
                ob = d.child_window(title="Open",
                                    control_type="SplitButton")
                driver.log(f"[B{tag}] open-button live rect: "
                           f"{ob.rectangle()}")
                ob.click_input()
                # After-click screenshot, still inside the flash
                # (before re-hide): shows whether a dropdown menu
                # opened, whether the filename field is populated, etc.
                time.sleep(0.5)
                try:
                    _grab_png(os.path.join(
                        OUTDIR, f"flash-dialog-after-{tag}.png"))
                except Exception:
                    pass
            fl = restore_flash(_uia_open,
                               shot_name=f"flash-dialog-{tag}.png")
            rec("dialog-open", "restore+uia-click", "", flash=fl)
            closed = _wait_raw(lambda: not user32.IsWindow(dlg_hwnd), 3.0)
            if not closed:
                raise _BlindFail("dialog-open",
                                 "dialog still open after restore click")

        # --- B6 grid + SOLVE Menu (BM_CLICK)
        grid_hwnd = find_form()
        if not grid_hwnd:
            raise _BlindFail("grid", "no input form after dialog")
        smb_hwnd = _resolve_button(
            w32, grid_hwnd, cache["controls"], "solve_menu_button",
            "SOLVE Menu", "ThunderRT6CommandButton")
        if not smb_hwnd:
            fl = restore_flash(lambda: uia().window(
                title_re="^TORA ",
                class_name="ThunderRT6FormDC").child_window(
                title="SOLVE Menu",
                control_type="Button").click_input(),
                shot_name=f"flash-solvemenu-{tag}.png")
            rec("solve-menu", "restore+uia-click", "", flash=fl)
        else:
            _bm_click(w32, smb_hwnd)
            rec("solve-menu", "bm-click", f"hwnd={smb_hwnd:#x}")
        # Save? dialog (usually absent for LP). NOTE: on a hidden form
        # the BM_CLICK handler is slow -- the dialog only appears
        # ~5 s after the click (remembered run 14's dump shows it at
        # ~5 s while the 2 s poll missed it). Poll long.
        save_hwnd = _wait_raw(lambda: (
            _find_child_raw(w32, grid_hwnd, text="Save?")
            or _find_top_raw(w32, pid, title="Save?",
                             class_name="#32770")), 8.0)
        if save_hwnd:
            no_hwnd = _find_child_raw(w32, save_hwnd, text="No")
            if no_hwnd:
                _bm_click(w32, no_hwnd)
                rec("save-dialog", "bm-click-no", "")
        sm_popup = find_popup()
        if not sm_popup:
            # Message-only path did not produce a popup (the Save?
            # dialog may be open but hidden, blocking it). Do the
            # whole SOLVE Menu + Save? sequence via UIA inside ONE
            # flash -- the driver's proven visible path -- with a
            # window dump logged first for diagnosis.
            tops = [(h, t, c) for (h, t, c) in _enum_top_raw(w32, pid)]
            driver.log(f"[B{tag}] top windows before solve flash: "
                       f"{[(hex(h), t, c) for (h, t, c) in tops]}")

            def _uia_solve_menu():
                app = uia()
                form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")

                def _save_dialog():
                    # Two places, like the driver: child of the form
                    # first, top-level #32770 second (a modal dialog
                    # is a top-level owned window, not always a UIA
                    # child -- remembered run 14: the child lookup
                    # missed a dialog the raw dump showed plainly).
                    try:
                        d = form.child_window(title="Save?",
                                              control_type="Window")
                        if d.exists(timeout=0):
                            return d
                    except Exception:
                        pass
                    try:
                        d = app.window(class_name="#32770",
                                       title="Save?")
                        if d.exists(timeout=0):
                            return d
                    except Exception:
                        pass
                    return None

                def _answer_save(tag):
                    d = _save_dialog()
                    if d is not None:
                        d.child_window(title="No",
                                       control_type="Button").click_input()
                        driver.log(f"[B] Save? answered No ({tag})")
                        return True
                    return False
                # Save? may already be open (from the BM_CLICK): answer
                # No. After that the SolveModify popup opens on its
                # own -- do NOT click SOLVE Menu again (the BM_CLICK
                # already fired it; a second click on a stale form
                # wrapper raises ElementNotFoundError -- run 15).
                if _answer_save("pre"):
                    return
                # No Save? open: the BM_CLICK may not have registered.
                # Click SOLVE Menu via UIA on a FRESH form wrapper,
                # then answer Save? if it appears.
                form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
                form.child_window(title="SOLVE Menu",
                                  control_type="Button").click_input()
                t_end = time.monotonic() + 3.0
                while time.monotonic() < t_end:
                    if _answer_save("post"):
                        break
                    time.sleep(0.5)
            fl = restore_flash(_uia_solve_menu,
                               shot_name=f"flash-solvemenu-{tag}.png")
            rec("solve-menu", "restore+uia-click", "", flash=fl)
            sm_popup = find_popup()
        if not sm_popup:
            raise _BlindFail("solve-menu-popup",
                             "no SolveModify popup after SOLVE Menu")

        # --- B7/B8/B9 menu keys (replay the validated sequences)
        sm_popup = _menu_keys_or_fallback(
            driver, w32, pid, uia, restore_flash, rec, tag,
            sm_popup, cache["keys"].get("solve_problem"),
            "solve-problem",
            lambda: _find_top_raw(w32, pid, class_name="#32768") not in (
                None, sm_popup),
            lambda: _uia_click_menu_item(uia(), "^TORA ", "Solve Problem"))
        alg_popup = _wait_raw(lambda: _find_top_raw(
            w32, pid, class_name="#32768"), 2.0)
        alg_popup = _menu_keys_or_fallback(
            driver, w32, pid, uia, restore_flash, rec, tag,
            alg_popup, cache["keys"].get("algebraic"), "algebraic",
            lambda: _find_top_raw(w32, pid, class_name="#32768") not in (
                None, alg_popup),
            lambda: _uia_click_menu_item(uia(), "^TORA ", "Algebraic"))
        fin_popup = _wait_raw(lambda: _find_top_raw(
            w32, pid, class_name="#32768"), 2.0)
        fin_popup = _menu_keys_or_fallback(
            driver, w32, pid, uia, restore_flash, rec, tag,
            fin_popup, cache["keys"].get("final_solution"),
            "final-solution",
            lambda: _raw_find_button(
                w32, _find_top_raw(w32, pid, title_re="^TORA ",
                                   class_name="ThunderRT6FormDC"),
                "Go To Output Screen") is not None,
            lambda: _uia_click_menu_item(uia(), "^TORA ",
                                         "Final solution"))

        # --- B10 Go To Output Screen (BM_CLICK). The button only
        # appears after TORA finishes the solve and switches to the
        # solution view -- poll for it (run 16: the immediate lookup
        # raced the transition and found nothing).
        out_hwnd = find_form()
        go_hwnd = _wait_raw(lambda: _resolve_button(
            w32, find_form(), cache["controls"], "goto_output_button",
            "Go To Output Screen", "ThunderRT6CommandButton"), 8.0)
        if not go_hwnd:
            def _uia_goto():
                app = uia()
                form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
                btn = form.child_window(title="Go To Output Screen",
                                        control_type="Button")
                btn.wait("exists", timeout=8)
                btn.click_input()
            fl = restore_flash(_uia_goto,
                               shot_name=f"flash-goto-{tag}.png")
            rec("goto-output", "restore+uia-click", "", flash=fl)
        else:
            _bm_click(w32, go_hwnd)
            rec("goto-output", "bm-click", f"hwnd={go_hwnd:#x}")

        # --- B11 All Iterations (BM_CLICK, non-fatal)
        out3_hwnd = find_form()
        ai_hwnd = _resolve_button(
            w32, out3_hwnd, cache["controls"], "all_iterations_button",
            "All Iterations", "ThunderRT6CommandButton")
        if ai_hwnd:
            _bm_click(w32, ai_hwnd)
            rec("all-iterations", "bm-click", f"hwnd={ai_hwnd:#x}")
        else:
            rec("all-iterations", "not-found",
                "continuing to print (driver tolerates this)")

        # --- B12 print (BM_CLICK + file poll, driver helpers reused)
        txt_path = driver._setup_file_printer()
        if os.path.exists(txt_path):
            os.remove(txt_path)
        # The output screen (and its Write to Printer button) appears
        # only after the Go To Output transition; wait for it.
        _wait_raw(lambda: _resolve_button(
            w32, find_form(), cache["controls"], "write_printer_button",
            "Write to Printer", "ThunderRT6CommandButton"), 8.0)
        driver._click_print_button_win32()
        rec("print-click", "bm-click", "Write to Printer")
        text = _poll_print_file(driver, w32, out3_hwnd, txt_path, 30.0)
        if text is None:
            driver._dismiss_modal_dialogs()
            driver._click_print_button_win32()
            text = _poll_print_file(driver, w32, out3_hwnd, txt_path, 30.0)
        if text is None:
            raise _BlindFail("print", "no print file after retry")
        with open(PRINT_TXT, "w", encoding="utf-8") as f:
            f.write(text)
        parsed = dmod.parse_print_output(text)
        if parsed.get("status") == "optimal":
            problem = LPProblem.from_file(problem_path)
            dmod.validate_solution(problem, parsed)
        z = parsed.get("objective_value")
        rec("print+validate", "parse+validate",
            f"z={z} status={parsed.get('status')}")
        outcome["z"] = z
        outcome["status"] = parsed.get("status")
        outcome["pass"] = (z == 21.0 and parsed.get("status") == "optimal")
    except _BlindFail as e:
        outcome["pass"] = False
        outcome["step"] = e.step
        outcome["error"] = f"{e.step}: {e.detail}"
        log(f"[{tag}] BLIND FAIL at {e.step}: {e.detail}")
    except dmod.ToraGuiStepError as e:
        outcome["pass"] = False
        outcome["step"] = getattr(e, "step", "?")
        outcome["error"] = repr(e)
        log(f"[{tag}] BLIND FAIL (driver step): {e!r}")
    except Exception as e:  # noqa: BLE001
        outcome["pass"] = False
        outcome["step"] = "blind"
        outcome["error"] = repr(e)
        log(f"[{tag}] BLIND FAIL (unexpected): {e!r}")
    finally:
        phase["stop"] = True
        time.sleep(0.3)
        _grab_png(os.path.join(OUTDIR, f"desktop-after-{tag}.png"))
        try:
            driver.close()
        except Exception:
            pass
        outcome["seconds"] = round(time.monotonic() - t_start, 1)
        outcome["flash_total_s"] = round(flash_total, 3)
    return outcome


def _uia_elect(uia_app, elect):
    """UIA fallback for the election (retries once if the first
    MainMenu click toggled a still-open popup shut)."""
    from pywinauto.keyboard import send_keys
    main = uia_app.window(title="TORA  ", class_name="ThunderRT6FormDC")
    for _attempt in range(2):
        try:
            main.child_window(title="MainMenu",
                              control_type="MenuItem").click_input()
            main.child_window(title="Linear Programming",
                              control_type="MenuItem",
                              found_index=0).click_input()
            break
        except Exception:
            if _attempt == 1:
                raise
            continue
    send_keys("{ESC}")


def _uia_click_menu_item(uia_app, form_title_re, title):
    """Click a popup menu item via UIA. Prefer the item inside the
    top-level #32768 popup (the real rendered menu window); fall back
    to the form's flattened UIA tree (the driver's path). The form
    tree lists each submenu item twice (flat + nested under the
    Solve Problem node) and the flat duplicate's rect can be stale,
    so a click through it can miss while the menu stays open
    (remembered run 17: 'Final solution' clicked via the form tree,
    menu chain still open afterwards)."""
    try:
        popup = uia_app.window(class_name="#32768")
        popup.child_window(title=title, control_type="MenuItem",
                           found_index=0).click_input()
        return
    except Exception:
        pass
    form = uia_app.window(title_re=form_title_re,
                          class_name="ThunderRT6FormDC")
    form.child_window(title=title, control_type="MenuItem",
                      found_index=0).click_input()


def _menu_keys_or_fallback(driver, w32, pid, uia, restore_flash, rec, tag,
                           popup_hwnd, keys, name, done_fn, uia_fallback):
    """Replay a validated arrow sequence on an open popup (message-only).

    Returns the popup hwnd on success. On failure restores + UIA-clicks
    the item and returns None (the caller re-finds the next popup).
    """
    if popup_hwnd and keys and keys.get("method") == "arrows":
        for k in keys["keys"]:
            _post_key(w32, popup_hwnd,
                      VK_DOWN if k == "Down" else VK_RETURN)
            time.sleep(0.15)
        time.sleep(0.5)
        if _wait_raw(done_fn, 3.0):
            rec(name, "message-keys", str(keys))
            return popup_hwnd
    fl = restore_flash(uia_fallback, shot_name=f"flash-{name}-{tag}.png")
    rec(name, "restore+uia-click", "", flash=fl)
    if done_fn is not None and not _wait_raw(done_fn, 2.0):
        # The click may have missed (stale duplicate rect): one more
        # restore + click before giving up (remembered run 17).
        fl2 = restore_flash(uia_fallback,
                            shot_name=f"flash-{name}-retry-{tag}.png")
        rec(name, "restore+uia-click-retry", "", flash=fl2)
    return None


def _poll_print_file(driver, w32, form_hwnd, txt_path, timeout):
    """Poll for the print file (stable 300 ms + openable) or an error dialog.

    Mirrors the driver's _click_print_and_wait poll, but with raw
    win32 only (no UIA wrapper needed in the blind run).
    """
    import ctypes
    user32 = w32["user32"]
    deadline = time.monotonic() + timeout
    last_size = -1
    stable_since = None
    while True:
        err_hwnd = None
        if form_hwnd:
            err_hwnd = _find_child_raw(w32, form_hwnd, text="vbTora98")
        if err_hwnd is not None:
            texts = [t for (_h, _c, t) in _descendants_raw(w32, err_hwnd)
                     if t]
            raise _BlindFail("print",
                             f"vbTora98 error dialog: {' | '.join(texts)}")
        if os.path.exists(txt_path):
            size = os.path.getsize(txt_path)
            if size > 0 and size == last_size:
                if stable_since is None:
                    stable_since = time.monotonic()
                elif time.monotonic() - stable_since >= 0.3:
                    try:
                        with open(txt_path, "rb") as f:
                            raw = f.read()
                    except OSError:
                        pass
                    else:
                        if raw.strip():
                            return raw.decode("cp1252", errors="replace")
            else:
                last_size = size
                stable_since = None
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.1)

# ---------------------------------------------------------------- driver
def inspect(tora_path, workdir):
    """Run phase A (visible cache) then phase B (blind) twice:
    once hidden by the watcher, once launched via STARTUPINFO
    SW_HIDE. Returns the outcome dict."""
    import tora_driver as dmod
    from tora_driver import ToraDriver

    os.makedirs(OUTDIR, exist_ok=True)
    os.makedirs(workdir, exist_ok=True)
    log_lines = []

    def log(*args):
        line = " ".join(str(a) for a in args)
        log_lines.append(line)
        print(line, file=sys.stderr)

    # Problem file (double-CR rule: newline="" + \r\n join + trailing).
    problem = build()
    problem_path = os.path.join(OUTDIR, "REMEMBERED.txt")
    problem.to_file(problem_path)
    log(f"wrote problem file: {problem_path}")

    # tora.exe sha256 (in-run; the workflow checks it too).
    exe = ToraDriver(tora_path=tora_path, workdir=workdir,
                     log=log)._require_tora()
    with open(exe, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    sha_ok = sha == KNOWN_TORA_SHA256
    log(f"tora.exe sha256: {sha} (known={sha_ok})")
    if not sha_ok:
        raise SystemExit(f"tora.exe sha256 mismatch: {sha}")

    w32 = _win32()
    outcome = {"variant": "remembered", "tora_sha_known": sha_ok,
               "phase_a": None, "phase_b": None, "phase_b2": None}

    # --- phase A: visible cache run
    driver_a = ToraDriver(tora_path=tora_path, workdir=workdir, log=log)
    try:
        cache = run_visible(driver_a, w32, problem_path, tora_path)
        outcome["phase_a"] = {"pass": True, "z": cache["phase_a"]["z"],
                              "status": cache["phase_a"]["status"],
                              "steps": cache["steps"]}
        with open(CACHE_JSON, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=1)
        log(f"cache saved: {CACHE_JSON}")
    except Exception as e:  # noqa: BLE001
        outcome["phase_a"] = {"pass": False, "error": repr(e),
                              "steps": []}
        log(f"phase A FAILED: {e!r}")
        outcome["log_tail"] = log_lines[-40:]
        return outcome
    finally:
        try:
            driver_a.close()
        except Exception:
            pass

    # --- phase B: blind, hidden by the watcher
    driver_b = ToraDriver(tora_path=tora_path, workdir=workdir, log=log)
    try:
        outcome["phase_b"] = run_blind(driver_b, w32, problem_path, cache,
                                       launch_hidden=False, tag="B")
    finally:
        try:
            driver_b.close()
        except Exception:
            pass

    # --- phase B2: blind, launched via STARTUPINFO SW_HIDE
    driver_c = ToraDriver(tora_path=tora_path, workdir=workdir, log=log)
    try:
        outcome["phase_b2"] = run_blind(driver_c, w32, problem_path, cache,
                                        launch_hidden=True, tag="B2")
    finally:
        try:
            driver_c.close()
        except Exception:
            pass

    outcome["log_tail"] = log_lines[-40:]
    return outcome


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    t0 = time.monotonic()
    try:
        outcome = inspect(args.tora_path, workdir)
    except SystemExit as e:
        print(f"remembered probe aborted: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        outcome = {"variant": "remembered", "pass": False,
                   "error": repr(e), "seconds": round(time.monotonic() - t0, 1)}
    outcome["seconds_total"] = round(time.monotonic() - t0, 1)
    os.makedirs(OUTDIR, exist_ok=True)
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump([outcome], f, indent=1)
    pa = outcome.get("phase_a") or {}
    pb = outcome.get("phase_b") or {}
    pb2 = outcome.get("phase_b2") or {}
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write("# Remembered-locations probe\n\n")
        f.write(f"variant: remembered (Reddy Mikks LP, expected z=21)\n\n")
        f.write(f"- phase A (visible cache): pass={pa.get('pass')} "
                f"z={pa.get('z')} status={pa.get('status')}\n")
        f.write(f"- phase B (blind, watcher-hide): pass={pb.get('pass')} "
                f"z={pb.get('z')} seconds={pb.get('seconds')} "
                f"flash_total_s={pb.get('flash_total_s')} "
                f"step={pb.get('step')} error={pb.get('error')}\n")
        f.write(f"- phase B2 (blind, STARTUPINFO SW_HIDE): "
                f"pass={pb2.get('pass')} z={pb2.get('z')} "
                f"seconds={pb2.get('seconds')} "
                f"flash_total_s={pb2.get('flash_total_s')} "
                f"step={pb2.get('step')} error={pb2.get('error')}\n")
        for tag, ph in (("B", pb), ("B2", pb2)):
            for s in (ph.get("steps") or []):
                f.write(f"- [{tag}] {s['step']}: {s['method']} "
                        f"{s.get('detail', '')} "
                        f"flash={s.get('flash_s', 0)}s\n")
        f.write(f"\ntotal: {outcome['seconds_total']}s\n")
    print(f"phase A: pass={pa.get('pass')} z={pa.get('z')}")
    print(f"phase B: pass={pb.get('pass')} z={pb.get('z')} "
          f"flash={pb.get('flash_total_s')}s step={pb.get('step')}")
    print(f"phase B2: pass={pb2.get('pass')} z={pb2.get('z')} "
          f"flash={pb2.get('flash_total_s')}s step={pb2.get('step')}")
    ok = bool(pa.get("pass") and pb.get("pass"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
