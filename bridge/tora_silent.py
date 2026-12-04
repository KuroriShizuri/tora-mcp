#!/usr/bin/env python3
"""Dedicated SILENT driver path for real TORA.exe (Windows).

This module is the silent process's own code — NOT a flag on the
visible flow. Its entire job is solving with NO clicks on the
user's screen and ZERO focus steals, so TORA can be put aside
while the user multitasks in other windows.

Acceptance bar (user refinement, 2026-12-02): during a blind solve
the TORA window must NEVER become the foreground window and NEVER
steal keyboard/mouse focus from the user's active window. A Notepad
"user window" stays foreground for the whole solve; the focus
sampler logs GetForegroundWindow() + cursor position at every step
and the run FAILS if the foreground ever leaves the user window —
even if the solve itself passes. The remembered-locations variant
(run 46878209486: blind LP z=21 in 30.7 s, hidden ~65%) FAILS this
bar: its 5 restores use SW_MAXIMIZE + HWND_TOP + click_input (real
mouse) = 5 focus steals per solve. It is NOT adopted here.

Strategies (SILENT-CLICK-RESEARCH.md):
  E2 — off-screen + Invoke (cheapest): SW_HIDE launch, SetWindowPos
       to (-10000,-10000), SW_SHOWNA + WS_EX_NOACTIVATE on form and
       dialogs, LockSetForegroundWindow(LSFW_LOCK) held, UIA patterns
       only (.invoke()/.click()/.set_text()), never click_input().
  E3 — hidden-desktop worker (best on the real bar): CreateDesktop
       "ToraHidden", launch a worker copy of this driver ON it
       (STARTUPINFO.lpDesktop), drive with UIA patterns only.
       Zero steals by construction — a window on a non-input desktop
       can never own the session foreground window.
  E4 — Virtual Display Driver, only if E2+E3 fail (partial proof on
       the runner; full proof needs the laptop).

Mechanisms tried first everywhere (message/pattern only, never
activating): WM_COMMAND with live HMENU IDs (election), posted
arrow keys on #32768 popups, MN_GETHMENU to read a popup's menu,
BM_CLICK on real buttons, WM_SETTEXT + commit tricks on the Open
dialog (posted VK_RETURN, WM_COMMAND BN_CLICKED, UIA .invoke(),
CDM_SETCONTROLTEXT), win32 ComboBox selects. A step whose
message/pattern mechanisms all fail ABORTS the blind run — there is
no restore+UIA-click fallback here (that is the focus steal). The
whole solve then retries once via the proven visible driver
(ToraDriver.solve_lp_file) and the fallback is logged; if visible
also fails, the error is raised loudly. Never a wrong answer.

Screenshots are evidence only and must ALSO be silent: capture uses
PrintWindow / WM_PRINT / BitBlt from the window DC (tested per
method — a method returning blank/black on a hidden window is
recorded, not used). The result still comes from TORA's own print
file; no OCR anywhere.

Standing agreement: tora.exe is NEVER modified (sha256 verified
in-run), no memory/DLL injection, no calling TORA internals, no
solver replica, print-file read only. Window-management calls
(SW_HIDE, SetWindowPos, WS_EX_NOACTIVATE, LockSetForegroundWindow,
CreateDesktop) move/hide TORA's own windows the way a user could —
they do not touch the binary, its memory, or its calculations.

Opus 5.5 silent-validation fixes (2026-12-03, session 26d17b68):
the 13 holes from OPUS-JAWABAN-SILENT-VALIDASI.md are closed in
this file as follows — H1 WinEventStealDetector + positive control
(flash_foreground_window / run_steal_positive_control); H2
STARTF_FORCEOFFFEEDBACK on every worker spawn + app-starting
cursor measurement in FocusSampler; H3 blind tree killed before
any visible retry (_kill_blind_tree), per-attempt output paths,
mtime + input-echo checks; H4 output file deleted before every
solve + echo check; H5 LP dual-feasibility / complementary
slackness / strong duality from the printed Sensitivity Analysis
(validate_lp_optimality) + IP brute-force for small instances
(validate_ip_bruteforce) + test-time scipy/HiGHS comparison;
H6 menu-item state checked with GetMenuItemInfo before Enter
(fail hard when disabled) + post-Enter waits for the expected
next window (_wait_expected_window); H7 caption normalization
('&' handling, drop after '\\t'), exactly-one-match rule
(menu_find_unique), live HMENU re-derivation, separator-aware
positions, caption re-read right before Enter; H8 Option2 polled
until the control exists AND is enabled, BM_GETCHECK verified,
printed model type checked against the REQUESTED mode;
H9 every UI-set field confirmed by another means (see FIELD
PROVENANCE below); H10 screenshots only on failure, after the
step completes; H11 per-step timing instrumentation + the
warm-reuse answer (a fresh tora.exe is spawned per solve — see
_close_proc; warm speed is OS/printer cache, never a reused
TORA instance, so sequential solves carry no TORA state);
H12 every menu lookup runs in the worker, filtered by
GetWindowThreadProcessId == tora_pid (_enum_top_raw requires a
pid); H13 hidden-desktop MsgBox/error dialogs surface as
structured _SilentFail errors via _HiddenDialogWatchdog instead
of hanging silently.

FIELD PROVENANCE (H9) — file-sourced vs UI-set:
  file-sourced (safe as-is, TORA reads them from the problem file
  it opens): every problem datum — LP/IP objective + constraints
  + bounds, Transport costs/supplies/demands, Game payoffs,
  Network edges, Queuing scenarios. No number is ever typed into
  the grid by the driver.
  UI-set (each confirmed by another means):
  - Open-dialog filename Edit (WM_SETTEXT): read back with
    WM_GETTEXT in _dialog_fill; mismatch fails the step.
  - Option2 radio (BM_CLICK): polled until enabled, then
    BM_GETCHECK == BST_CHECKED verified (_wait_option2_ready);
    the printed model type is checked against the request.
  - Output-screen ComboBoxes (win32 CB_SETCURSEL or UIA
    .select()): win32 path verifies CB_GETCURSEL itself; the UIA
    fallback is read back with CB_GETCURSEL/CB_GETLBTEXT
    (_verify_combo_selection) and fails on mismatch.
  - Label5 posted click, SOLVE Menu / Go To Output / All
    Iterations / Write to Printer BM_CLICKs: triggers, not
    values — the next window / dialog / print file appearing is
    the confirmation (each step's done_fn / wait).
  - Menu picks: the item's caption is re-read at its live
    position right before Enter (H7) and the expected next
    window is waited for (H6).

PLATFORM: Windows only for solves. On Linux/macOS every solve
raises ToraWindowsOnlyError (same as the visible driver); the
module still imports, and the focus sampler / capture helpers
degrade to no-ops so unit tests can run.
"""
from __future__ import annotations

import ctypes
import hashlib
import itertools
import json
import math
import os
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tora_driver as dmod  # noqa: E402
from tora_driver import (  # noqa: E402
    KNOWN_INFORMATIONAL_DIALOG_TITLES,
    LP_MENU_TEXT,
    MAIN_MENU_TITLE,
    PRINT_PRINTER_NAME,
    ToraDriver,
    ToraGuiStepError,
    ToraWindowsOnlyError,
    _NUM,
    _dialog_action,
    _f,
    _print_lock,
    is_windows,
    parse_flow_print_output,
    parse_game_print_output,
    parse_guided_bb_tree_print_output,
    parse_network_print_output,
    parse_print_output,
    parse_queuing_print_output,
    parse_shortest_print_output,
    parse_transport_print_output,
    validate_flow,
    validate_game,
    validate_network,
    validate_queuing,
    validate_shortest,
    validate_solution,
    verify_guided_tree_complete,
    validate_transport,
)
from tora_problem import (  # noqa: E402
    GameProblem,
    IPProblem,
    LPProblem,
    NetworkProblem,
    QueuingProblem,
    TransportProblem,
)

KNOWN_TORA_SHA256 = (
    "9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe")

# Default TORA path (env TORA_EXE first, else the standard install
# locations) — resolved once at import; None when absent. The probes
# and the capture-test CLI fall back to this when --tora-path is
# omitted; the driver still fails loudly via _require_tora when it
# is None.
TORA_EXE = dmod.find_tora()


def _fg_hwnd(w32):
    """Current foreground window handle (0 when none)."""
    try:
        return w32["user32"].GetForegroundWindow()
    except Exception:
        return 0


# EnumWindows-style callbacks: WINFUNCTYPE (stdcall) on Windows,
# CFUNCTYPE on POSIX where WINFUNCTYPE does not exist. The alias
# keeps the Linux unit tests (fake win32) working without
# changing Windows behaviour — WINFUNCTYPE is preferred whenever
# it exists.
_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

# ---------------------------------------------------------------- win32
# Raw ctypes constants (message-only, no UIA). Ported from the
# remembered probe (bridge/probe_remembered.py) — proven code.
SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOW = 5
SW_MINIMIZE = 6
SW_SHOWNOACTIVATE = 4
SW_SHOWNA = 8
SW_RESTORE = 9
SW_MAXIMIZE = 3
HWND_TOP = 0
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_VISIBLE = 0x10000000
BM_CLICK = 0x00F5
BM_GETCHECK = 0x00F0
WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_COMMAND = 0x0111
WM_SYSCOMMAND = 0x0112
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_PRINT = 0x0317
WM_MOUSEACTIVATE = 0x0021
SC_KEYMENU = 0xF100
VK_F10 = 0x79
VK_MENU = 0x12
VK_DOWN = 0x28
VK_UP = 0x26
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
BN_CLICKED = 0
MN_GETHMENU = 0x01E1
# WinEvent hook event ids (H1): foreground / focus / show.
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_FOCUS = 0x8005
EVENT_OBJECT_SHOW = 0x8002
# Opus fix #2, Failure 1: also watch window CREATION on the
# default desktop — a thief that creates its window and takes
# foreground between two polls still leaves a CREATE event.
EVENT_OBJECT_CREATE = 0x8000
WINEVENT_OUTOFCONTEXT = 0x0000
# SendMessageTimeoutW flags (Failure 1: bounded title read in
# the hook callback — plain WM_GETTEXT cross-thread can block
# the pump for seconds on a busy foreign window).
SMTO_ABORTIFHUNG = 0x0002
# WM_ACTIVATE (Failure 2: activate the owner top-level window
# on the hidden desktop before acting on its controls).
WM_ACTIVATE = 0x0006
WA_ACTIVE = 1
WM_QUIT = 0x0012
# GetCursorInfo (H2): CURSOR_SHOWING + the app-starting cursor id.
CURSOR_SHOWING = 0x00000001
IDC_APPSTARTING = 32650
# CreateProcess STARTUPINFO flag (H2): do not show the
# app-starting (hourglass) cursor while the worker spawns.
STARTF_FORCEOFFFEEDBACK = 0x00000080
# BM_GETCHECK result (H8) + menu-item state bits (H6/H7).
BST_CHECKED = 0x0001
MFS_GRAYED = 0x00000001
MFS_DISABLED = 0x00000003
MFS_CHECKED = 0x00000008
MIIM_STATE = 0x00000001
# ComboBox messages for read-back verification (H9).
CB_GETCURSEL = 0x0147
CB_GETLBTEXT = 0x0148
CB_GETLBTEXTLEN = 0x0149
# NOTE: MN_SELECTITEM is NOT hard-coded here on purpose -- its value
# (believed 0x1E5) is verified at runtime from win32con by
# _mn_selectitem_value; posting a remembered value would be trusting
# memory. See Rank 2 in SILENT-CLICK-INTERNET.md.
WM_MOUSEMOVE = 0x0200
MK_LBUTTON = 0x0001
MF_BYPOSITION = 0x0400
MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_DISABLED = 0x0002
MF_CHECKED = 0x0008
MF_POPUP = 0x0010
MF_HILITE = 0x0080
MF_SEPARATOR = 0x0800
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_RIGHT = 0x27
# MN_* menu-window messages (Opus 5.5, session f0a07fe9 -- values
# cross-checked at runtime against win32con by _mn_constants;
# wParam is the item POSITION, not the command ID).
MN_OPENHIERARCHY = 0x01E3
MN_SELECTITEM = 0x01E5
MN_CANCELMENUS = 0x01E6
MN_BUTTONUP = 0x01EF
# GetGUIThreadInfo flags.
GUI_INMENUMODE = 0x0004
GUI_POPUPMENUMODE = 0x0010
CDM_SETCONTROLTEXT = 0x0400 + 1005  # WM_USER+1005, old-style dialogs
LSFW_LOCK = 1
LSFW_UNLOCK = 2
# WM_PRINT flags.
PRF_CHECKVISIBLE = 0x00000001
PRF_NONCLIENT = 0x00000002
PRF_CLIENT = 0x00000004
PRF_ERASEBKGND = 0x00000008
PRF_CHILDREN = 0x00000010
PRF_OWNED = 0x00000020
PW_RENDERFULLCONTENT = 0x00000002

# Off-screen home for E2: far enough that no pixel is on any monitor.
OFFSCREEN_X = -10000
OFFSCREEN_Y = -10000
HIDDEN_DESKTOP_NAME = "ToraHidden"


class _SilentFail(Exception):
    """A blind step failed; abort the blind run (visible fallback)."""

    def __init__(self, step, detail=""):
        super().__init__(f"{step}: {detail}")
        self.step = step
        self.detail = detail


class StepTimeout(_SilentFail):
    """A blind step exceeded its per-step deadline (Opus fix #2,
    Failure 3). Raised with the step NAME and elapsed seconds so
    a hang is diagnosable instead of surfacing as a bare
    TimeoutError('timed out') from a nested wait."""

    def __init__(self, step, elapsed, detail=""):
        super().__init__(
            step,
            f"step deadline exceeded after {elapsed:.1f}s"
            + (f": {detail}" if detail else ""))
        self.elapsed = elapsed


# Opus fix #2, Failure 3: per-step deadlines (seconds), each well
# below the global solve timeout (120 s blind / 90 s worker).
# A step that runs past its deadline is named by StepTimeout at
# the next enforcement point, and the step timeline (see
# _begin_step) always shows the open step with end=None.
STEP_DEADLINES = {
    "launch": 30.0, "elect": 20.0, "option2": 15.0,
    "dialog-open": 15.0, "dialog-commit": 30.0, "grid": 15.0,
    "save-dialog": 10.0, "solve-problem": 60.0, "submenu": 30.0,
    "go-to-output": 15.0, "output-combos": 30.0, "guided-bb": 60.0,
    "all-iterations": 15.0, "print": 60.0, "parse-validate": 15.0,
}


# Opus Q3 (case 17 v4): per-solve worker timeout. The launcher waits
# at most this long for the worker's result file, then kills the
# worker tree and records a timeout failure. 90 s is 2.8x the v3 max
# (32.3 s) and 4x the v3 p95 — room for v4 overhead, but a bound:
# at v4's ~135 s/solve the old 180 s wait let 200 solves need
# ~7.8 h against the 180-min job cap. The probe aborts after 3
# consecutive timeouts and never starts a new solve past 75 min.
WORKER_TIMEOUT_S = 90.0

# Case 17 (full 200, run 47014417109): how long the launcher waits
# for the worker process to actually EXIT after its result file
# appears, before reading the result and adjudicating orphans.
# The worker writes the file as its last act and exits within ~1 s;
# 30 s is generous. Without this wait the launcher returned while
# the worker was still exiting, so the probe's orphan sweep caught
# the just-finished worker (4/200 solves flagged a transient
# python.exe child) and CloseDesktop ran while the worker was still
# attached to ToraHidden (a failing close leaks the desktop handle).
WORKER_EXIT_WAIT_S = 30.0


def _win32_structures():
    """The win32 Structure classes, defined ONCE at module level.

    P3-diag run 2 proved why this matters: _win32() used to define
    RECT/POINT fresh on EVERY call and rebind the shared
    ctypes.windll.user32 argtypes to them, so two live contexts in
    one process disagreed — GetWindowRect called through the older
    context raised ArgumentError ("expected LP_RECT instance
    instead of pointer to RECT"). The same mechanism is behind
    probe_p0_cases.py case 4 (wintypes.RECT vs the module's RECT).
    One class per structure, shared by every context, makes the
    rebinding harmless. Linux-safe: defining ctypes Structures
    needs no Windows DLL.
    """
    import ctypes
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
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

    class CURSORINFO(ctypes.Structure):
        # H1/H2: GetCursorInfo reads the CURRENT cursor handle so
        # the sampler can tell the app-starting cursor apart from
        # a plain move (compare hCursor against
        # LoadCursorW(None, IDC_APPSTARTING)).
        _fields_ = [("cbSize", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("hCursor", wintypes.HANDLE),
                    ("ptScreenPos", POINT)]

    return {"RECT": RECT, "POINT": POINT,
            "WINDOWPLACEMENT": WINDOWPLACEMENT,
            "CURSORINFO": CURSORINFO}


_WIN32_STRUCTURES = _win32_structures()


def _win32():
    """ctypes win32 handles (Windows only; import must not crash on Linux)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    gdi32 = ctypes.windll.gdi32

    RECT = _WIN32_STRUCTURES["RECT"]
    POINT = _WIN32_STRUCTURES["POINT"]
    WINDOWPLACEMENT = _WIN32_STRUCTURES["WINDOWPLACEMENT"]
    CURSORINFO = _WIN32_STRUCTURES["CURSORINFO"]

    # Central argtypes: without them ctypes passes every HWND/HDC as
    # a 32-bit c_int and truncates 64-bit handles. (SendMessageW is
    # deliberately left undeclared: _set_text passes a Python str as
    # lParam, which a c_void_p declaration would reject — the
    # remembered probe proved the untyped call works.)
    _VP = ctypes.c_void_p
    _B = ctypes.c_bool
    _I = ctypes.c_int
    _U = ctypes.c_uint
    _L = ctypes.c_long
    _UL = ctypes.c_ulong
    for _fn, _args, _ret in [
        (user32.IsWindow, [_VP], _B),
        (user32.IsWindowVisible, [_VP], _B),
        (user32.GetForegroundWindow, [], _VP),
        (user32.GetWindowThreadProcessId,
         [_VP, ctypes.POINTER(_UL)], _UL),
        (user32.GetWindowTextW, [_VP, _VP, _I], _I),
        (user32.GetWindowTextLengthW, [_VP], _I),
        (user32.GetClassNameW, [_VP, _VP, _I], _I),
        (user32.GetWindowRect, [_VP, ctypes.POINTER(RECT)], _B),
        (user32.PostMessageW, [_VP, _U, _VP, _VP], _B),
        (user32.GetDlgCtrlID, [_VP], _I),
        (user32.SetWindowPos, [_VP, _VP, _I, _I, _I, _I, _U], _B),
        (user32.ShowWindow, [_VP, _I], _B),
        (user32.SetWindowLongW, [_VP, _I, _L], _L),
        (user32.GetWindowLongW, [_VP, _I], _L),
        (user32.LockSetForegroundWindow, [_U], _B),
        (kernel32.GetLastError, [], _UL),
        (user32.AttachThreadInput, [_UL, _UL, _B], _B),
        (kernel32.GetCurrentThreadId, [], _UL),
        (user32.CloseDesktop, [_VP], _B),
        (user32.GetCursorPos, [ctypes.POINTER(POINT)], _B),
        (user32.IsWindowEnabled, [_VP], _B),
        (user32.LoadCursorW, [_VP, _VP], _VP),
        (user32.GetCursorInfo,
         [ctypes.c_void_p], _B),  # PCURSORINFO; CURSORINFO above
        (user32.SetWinEventHook,
         [_U, _U, _VP, _VP, _U, _U, _U], _VP),
        (user32.UnhookWinEvent, [_VP], _B),
        # Opus fix #2, Failure 1: the watchdog pump thread binds
        # itself to the Default desktop explicitly and verifies it.
        (user32.OpenDesktopW, [_VP, _VP, _B, _UL], _VP),
        (user32.SetThreadDesktop, [_VP], _B),
        (user32.GetThreadDesktop, [_UL], _VP),
        # Case 17: desktop-name verification (no handle allocated)
        # for the winevent pump thread — UOI_NAME = 2.
        (user32.GetUserObjectInformationW,
         [_VP, _I, _VP, _UL, ctypes.POINTER(_UL)], _B),
        # Opus fix #2, Failure 1: bounded title read for a
        # foreground event (SendMessageTimeoutW, not WM_GETTEXT).
        (user32.SendMessageTimeoutW,
         [_VP, _U, _VP, _VP, _U, _U, ctypes.POINTER(_VP)], _VP),
        # Opus fix #2, Failure 2: activate the owner top-level
        # window on the hidden desktop before acting on controls.
        (user32.SetActiveWindow, [_VP], _VP),
        (user32.PeekMessageW,
         [ctypes.c_void_p, _VP, _U, _U, _U], _B),
        (user32.TranslateMessage, [ctypes.c_void_p], _B),
        (user32.DispatchMessageW, [ctypes.c_void_p], _L),
        (kernel32.GetConsoleWindow, [], _VP),
        (user32.GetMenuItemInfoW,
         [_VP, _U, _B, ctypes.c_void_p], _B),
        (kernel32.OpenProcess, [_UL, _B, _UL], _VP),
        (kernel32.CloseHandle, [_VP], _B),
        (kernel32.WaitForSingleObject, [_VP, _UL], _UL),
        (user32.GetWindowDC, [_VP], _VP),
        (user32.ReleaseDC, [_VP, _VP], _I),
        (user32.ScreenToClient, [_VP, ctypes.POINTER(POINT)], _B),
        (user32.GetMenuItemCount, [_VP], _I),
        (user32.GetMenuStringW, [_VP, _U, _VP, _I, _U], _I),
        (user32.GetMenuItemID, [_VP, _U], _U),
        (user32.GetMenuState, [_VP, _U, _U], _U),
        (user32.SetForegroundWindow, [_VP], _B),
        (user32.PrintWindow, [_VP, _VP, _U], _B),
        (user32.CreateDesktopW,
         [ctypes.c_wchar_p, ctypes.c_wchar_p, _VP, _UL, _UL, _VP], _VP),
        (gdi32.CreateDCW,
         [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, _VP],
         _VP),
        (gdi32.CreateCompatibleDC, [_VP], _VP),
        (gdi32.CreateCompatibleBitmap, [_VP, _I, _I], _VP),
        (gdi32.SelectObject, [_VP, _VP], _VP),
        (gdi32.DeleteObject, [_VP], _B),
        (gdi32.DeleteDC, [_VP], _B),
        (gdi32.BitBlt,
         [_VP, _I, _I, _I, _I, _VP, _I, _I, _UL], _B),
        (gdi32.GetDIBits,
         [_VP, _VP, _U, _U, _VP, _VP, _U], _I),
    ]:
        try:
            _fn.argtypes = _args
            _fn.restype = _ret
        except Exception:
            pass  # Linux: windll attributes are dummies; ignore.

    return {
        "ctypes": ctypes, "wintypes": wintypes, "user32": user32,
        "kernel32": kernel32, "gdi32": gdi32, "RECT": RECT,
        "POINT": POINT, "WINDOWPLACEMENT": WINDOWPLACEMENT,
        "CURSORINFO": CURSORINFO,
    }


def _cursor_info(w32):
    """(hCursor, showing, is_appstarting) or (None, False, False).

    H2: GetCursorInfo().hCursor compared against the
    IDC_APPSTARTING cursor handle — the sampler's evidence for
    whether the worker spawn showed the app-starting cursor.
    Never raises; None when win32 is unavailable.
    """
    try:
        import ctypes
        user32 = w32["user32"]
        info = w32["CURSORINFO"]()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetCursorInfo(ctypes.byref(info)):
            return None, False, False
        showing = bool(info.flags & CURSOR_SHOWING)
        try:
            appstarting = user32.LoadCursorW(None, IDC_APPSTARTING)
        except Exception:
            appstarting = None
        return (info.hCursor, showing,
                bool(appstarting) and info.hCursor == appstarting)
    except Exception:
        return None, False, False


def _w32_text(user32, hwnd):
    import ctypes
    buf = ctypes.create_unicode_buffer(512)
    n = user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value if n > 0 else ""


def _w32_class(user32, hwnd):
    import ctypes
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClassNameW(hwnd, buf, 256)
    return buf.value if n > 0 else ""


def _w32_rect(user32, RECT, hwnd):
    import ctypes
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return [r.left, r.top, r.right, r.bottom]


def _w32_pid(user32, hwnd):
    import ctypes
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _enum_top_raw(w32, pid):
    """All top-level windows of ONE pid (NO visibility filter).

    H12: `pid` is REQUIRED — every menu/window lookup runs in
    the worker and is filtered by GetWindowThreadProcessId ==
    tora_pid, so a #32768 context menu open on the user's desktop
    can never be mistaken for a TORA menu. There is deliberately
    no unfiltered enumeration anywhere in this module.
    Returns [(hwnd, title, class)].
    """
    import ctypes
    user32 = w32["user32"]
    out = []

    @_WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        try:
            if _w32_pid(user32, hwnd) != pid:
                return True
            out.append((hwnd, _w32_text(user32, hwnd),
                        _w32_class(user32, hwnd)))
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, None)
    return out


def _descendants_raw(w32, parent):
    """(hwnd, class, text) of every descendant (NO visibility filter)."""
    import ctypes
    user32 = w32["user32"]
    out = []

    CB = _WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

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


def _option_buttons_raw(w32, main_hwnd):
    """Unique ThunderRT6OptionButton descendants of the form.

    Returns [dict(hwnd, rel_top, rel_left, text, visible, enabled,
    parent_class, order)] in enumeration (creation/z) order, each
    hwnd once. Never raises.
    """
    import ctypes
    user32 = w32["user32"]
    RECT = w32["RECT"]
    out = []
    seen = set()
    try:
        form_rect = _w32_rect(user32, RECT, main_hwnd)
        if not form_rect:
            return out
        for (ch, cls, txt) in _descendants_raw(w32, main_hwnd):
            if cls != "ThunderRT6OptionButton" or ch in seen:
                continue
            seen.add(ch)
            r = _w32_rect(user32, RECT, ch)
            if not r:
                continue
            try:
                parent = user32.GetParent(ch)
                pcls = _w32_class(user32, parent) if parent else ""
            except Exception:
                pcls = ""
            try:
                vis = bool(user32.IsWindowVisible(ch))
                ena = bool(user32.IsWindowEnabled(ch))
            except Exception:
                vis = ena = False
            out.append({
                "hwnd": ch, "rel_top": r[1] - form_rect[1],
                "rel_left": r[0] - form_rect[0], "text": txt or "",
                "visible": vis, "enabled": ena, "parent_class": pcls,
                "order": len(out)})
    except Exception:
        pass
    return out


def _dpi_scale(w32):
    """Display scale factor (1.0 at 96 DPI, 1.25 at 120 DPI). Never raises."""
    try:
        user32 = w32["user32"]
        fn = getattr(user32, "GetDpiForSystem", None)
        if fn is not None:
            dpi = int(fn())
            if dpi >= 48:
                return dpi / 96.0
    except Exception:
        pass
    return 1.0


def _pick_option2_raw(w32, main_hwnd):
    """Choose the 'Select Existing File' radio (Option2).

    The reference geometry (relative top 262 px, tolerance 20 px)
    was measured at 100% display scaling, so both numbers are
    multiplied by the display scale factor. When nothing matches
    the scaled window, the candidates are still reported so a
    failure names every radio that WAS on the form instead of
    'candidate_seen=False'.

    Returns (hwnd | None, diag: str). Never raises.
    """
    scale = _dpi_scale(w32)
    opts = _option_buttons_raw(w32, main_hwnd)
    listing = "; ".join(
        f"{o['hwnd']:#x} top={o['rel_top']} left={o['rel_left']} "
        f"text={o['text']!r} vis={int(o['visible'])} "
        f"ena={int(o['enabled'])} parent={o['parent_class']}"
        for o in opts) or "none"
    diag = (f"scale={scale:.2f}, {len(opts)} option button(s): "
            f"{listing}")
    best = None
    # 1) Caption first: DPI-independent. The VB6 caption of the
    # radio is literally 'Option2' (UIA name 'Option2'); some builds
    # expose 'Read Exisiting file' instead. Only visible+enabled
    # buttons count; ties go to the one nearest the 100%-scale
    # reference position.
    def _norm(s):
        return re.sub(r"[&\s]", "", s or "").lower()

    for wanted in ("option2", "readexisitingfile", "readexistingfile"):
        cands = [o for o in opts
                 if _norm(o["text"]) == wanted
                 and o["visible"] and o["enabled"]]
        if cands:
            cands.sort(key=lambda o: abs(o["rel_top"] - 262 * scale))
            return cands[0]["hwnd"], diag + f" [picked by caption {wanted!r}]"
    # 2) Geometry fallback (reference measured at 100% scaling).
    for scale_try in (scale, 1.0):
        want = 262 * scale_try
        tol = 20 * max(scale_try, 1.0)
        for o in opts:
            dist = abs(o["rel_top"] - want)
            if dist <= tol and (best is None or dist < best[0]):
                best = (dist, o["hwnd"])
        if best is not None:
            break
    if best is None:
        return None, "no option button near relative top " \
                     f"{262 * scale:.0f} ({diag})"
    return best[1], diag


def _find_top_raw(w32, pid, title_re=None, class_name=None, title=None):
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
    """Nth descendant of parent matching (class/text); None if absent."""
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
    """Post WM_LBUTTONDOWN/UP to hwnd at CLIENT coords (cx, cy).

    Returns True only when both posts were accepted (Opus fix #2,
    Failure 2: verify the post return; a False return + the
    caller's GetLastError is a failed act, not a silent no-op).
    """
    user32 = w32["user32"]
    lparam = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    ok_down = bool(user32.PostMessageW(hwnd, WM_LBUTTONDOWN, 1,
                                       lparam))
    time.sleep(0.05)
    ok_up = bool(user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam))
    return ok_down and ok_up


def _bm_click(w32, hwnd):
    """Post BM_CLICK; returns the PostMessageW result (Failure 2:
    callers must verify the post landed — the done_fn/wait after
    each click is the verify-after-act)."""
    return bool(w32["user32"].PostMessageW(hwnd, BM_CLICK, 0, 0))


def _set_text(w32, hwnd, text):
    w32["user32"].SendMessageW(hwnd, WM_SETTEXT, 0, text)


def _get_text(w32, hwnd):
    import ctypes
    user32 = w32["user32"]
    buf = ctypes.create_unicode_buffer(1024)
    n = user32.SendMessageW(hwnd, WM_GETTEXT, 1024, buf)
    return buf.value if n > 0 else ""


def _resolve_path(w32, root_hwnd, path):
    """Re-find a control by a win32 (class, index) chain; None if moved."""
    import ctypes
    user32 = w32["user32"]
    h = root_hwnd
    for step in path or []:
        out = []

        @_WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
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


def _screen_to_client(w32, hwnd, x, y):
    import ctypes
    pt = w32["POINT"](x, y)
    w32["user32"].ScreenToClient(hwnd, ctypes.byref(pt))
    return [pt.x, pt.y]


def _set_noactivate(w32, hwnd):
    """Add WS_EX_NOACTIVATE to a window (window management, not a patch).

    Returns True when the style bit is set. A no-activate window can
    be shown without becoming the foreground window; it is the
    primary defense against focus steals in strategy E2.
    """
    try:
        import ctypes
        user32 = w32["user32"]
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long
        cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if cur & WS_EX_NOACTIVATE:
            return True
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, cur | WS_EX_NOACTIVATE)
        return bool(user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                    & WS_EX_NOACTIVATE)
    except Exception:
        return False


def _lock_foreground(w32, lock=True):
    """LockSetForegroundWindow: disable SetForegroundWindow calls.

    Must be called by the foreground process to take effect (the
    probe measures whether it holds); returns the raw BOOL so the
    caller can record it. Belt-and-braces behind WS_EX_NOACTIVATE.
    """
    try:
        return bool(w32["user32"].LockSetForegroundWindow(
            LSFW_LOCK if lock else LSFW_UNLOCK))
    except Exception:
        return False


def _lock_foreground_attached(w32, lock=True, log=None):
    """LockSetForegroundWindow from an input-attached thread.

    The plain lock only takes effect when called by the FOREGROUND
    process; the probe is a background process, so it is a no-op
    (all steals in run 46893985501 are step "launch", and the
    dialog still took fg during dialog-commit with the "lock"
    held). AttachThreadInput joins this thread's input to the
    foreground thread's, which makes the lock call effective, then
    detaches. No focus change, no mouse, no code in any other
    process: the attach is between the probe's thread and the
    user's (Notepad) window thread. Returns the raw BOOL; logs
    each step when log is given.
    """
    import ctypes
    user32 = w32["user32"]
    kernel32 = w32["kernel32"]
    try:
        fg = user32.GetForegroundWindow()
        pid = ctypes.c_ulong(0)
        fg_thread = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        my_thread = kernel32.GetCurrentThreadId()
        attached = bool(user32.AttachThreadInput(my_thread, fg_thread,
                                                 True))
        if log is not None:
            log(f"fg-lock: attach to fg thread {fg_thread} -> {attached}")
        try:
            ok = bool(user32.LockSetForegroundWindow(
                LSFW_LOCK if lock else LSFW_UNLOCK))
        finally:
            if attached:
                user32.AttachThreadInput(my_thread, fg_thread, False)
        if log is not None:
            log(f"fg-lock: LockSetForegroundWindow({lock}) -> {ok}")
        return ok
    except Exception as e:
        if log is not None:
            log(f"fg-lock: failed: {e!r}")
        return False

# ---------------------------------------------------------------- focus
class FocusSampler:
    """Sample the foreground window + cursor; attribute steals to steps.

    The acceptance bar is ZERO focus steals: the foreground window
    must stay the user's window (the hwnd recorded at sampler start)
    for the whole solve. A sample whose foreground hwnd belongs to
    the TORA pid (any of its windows, including #32768 popups and
    #32770 dialogs) is a steal event, attributed to the step whose
    time interval contains the sample. A cursor move without restore
    is recorded the same way. On Linux the sampler is a no-op that
    records nothing (unit tests drive it with fake data via record()).
    """

    def __init__(self, w32, tora_pid=None, user_hwnd=None, interval=0.05):
        self._w32 = w32
        self.tora_pid = tora_pid
        self.user_hwnd = user_hwnd
        self.interval = interval
        self.samples = []  # {t, fg_hwnd, fg_pid, fg_class, cursor}
        self.steals = []  # {t, step, fg_hwnd, fg_class, detail}
        # H1: foreground-NULL transitions are events too (during a
        # desktop/UAC switch GetForegroundWindow() returns NULL and
        # a poll-only sampler would miss the gap entirely).
        self.null_events = []  # {t, step}
        self._in_null = False
        self._stop = threading.Event()
        self._thread = None
        self._step = None
        self._step_start = None
        self._lock = threading.Lock()
        self._cursor_start = None

    def _sample_once(self):
        if self._w32 is None:
            return None
        try:
            user32 = self._w32["user32"]
            fg = user32.GetForegroundWindow()
            pid = _w32_pid(user32, fg) if fg else None
            cls = _w32_class(user32, fg) if fg else ""
            import ctypes
            pt = self._w32["POINT"]()
            user32.GetCursorPos(ctypes.byref(pt))
            title = _w32_text(user32, fg) if fg else ""
            # H2: the cursor HANDLE (not just its position) — an
            # app-starting (IDC_APPSTARTING) cursor is the visible
            # side effect of a worker spawn even when no window
            # ever becomes foreground.
            _hcur, _showing, appstarting = _cursor_info(self._w32)
            return {"t": time.monotonic(), "fg_hwnd": fg, "fg_pid": pid,
                    "fg_class": cls, "fg_title": title,
                    "cursor": [pt.x, pt.y], "step": self._step,
                    "appstarting": appstarting}
        except Exception:
            return None

    def start(self):
        if self._w32 is not None:
            first = self._sample_once()
            if first is not None:
                self._cursor_start = first["cursor"]
                if self.user_hwnd is None:
                    self.user_hwnd = first["fg_hwnd"]

        def loop():
            while not self._stop.is_set():
                s = self._sample_once()
                if s is not None:
                    with self._lock:
                        self.samples.append(s)
                        self._check(s)
                self._stop.wait(self.interval)

        self._thread = threading.Thread(target=loop, daemon=True,
                                        name="focus-sampler")
        self._thread.start()

    def _check(self, s):
        fg = s["fg_hwnd"]
        if not fg:
            # H1: foreground NULL is an event, not a non-sample.
            # One event per contiguous NULL run (same collapsing
            # rule as steals); NULL while already in a steal is
            # part of that steal, not a second event.
            if getattr(self, "_in_steal", False) or self._in_null:
                return
            self._in_null = True
            self.null_events.append({"t": round(s["t"], 3),
                                     "step": self._step})
            return
        self._in_null = False
        if self.user_hwnd is not None and fg == self.user_hwnd:
            self._in_steal = False
            return
        # One steal EVENT per contiguous run (not one entry per
        # 50 ms sample): a 2 s steal is one steal, not forty.
        if getattr(self, "_in_steal", False):
            return
        self._in_steal = True
        if self.tora_pid is not None and s["fg_pid"] == self.tora_pid:
            self.steals.append({
                "t": round(s["t"], 3),
                "step": self._step,
                "fg_hwnd": fg,
                "fg_pid": s.get("fg_pid"),
                "fg_class": s["fg_class"],
                "fg_title": s.get("fg_title", ""),
                "detail": "foreground left the user window for a "
                          "TORA window"})
        elif self.user_hwnd is not None:
            # Foreground left the user window for something else —
            # record it too (a steal by definition of the bar, even
            # if the thief is not TORA). Opus fix #2, Failure 1:
            # the thief's PID is the evidence — v3 dropped it.
            self.steals.append({
                "t": round(s["t"], 3),
                "step": self._step,
                "fg_hwnd": fg,
                "fg_pid": s.get("fg_pid"),
                "fg_class": s["fg_class"],
                "fg_title": s.get("fg_title", ""),
                "detail": "foreground left the user window"})

    def set_step(self, name):
        with self._lock:
            self._step = name
            self._step_start = time.monotonic()

    def record(self, sample):
        """Inject a sample (unit tests / non-Windows use)."""
        with self._lock:
            sample = dict(sample)
            sample.setdefault("step", self._step)
            self.samples.append(sample)
            self._check(sample)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        # Case 17: the poll loop is a closure over self, so
        # sampler -> _thread -> closure -> sampler is a reference
        # cycle; CPython deletes Thread._target on exit, but
        # clearing the reference here makes the release
        # deterministic instead of waiting on cyclic GC.
        self._thread = None
        cursor_end = None
        if self.samples:
            cursor_end = self.samples[-1]["cursor"]
        # H2: seconds the app-starting cursor was showing, sampled
        # at `interval` — 0.0 when STARTF_FORCEOFFFEEDBACK held.
        n_app = sum(1 for s in self.samples if s.get("appstarting"))
        return {
            "samples": len(self.samples),
            "steals": self.steals,
            "steal_count": len(self.steals),
            "cursor_moved": (self._cursor_start is not None
                             and cursor_end is not None
                             and cursor_end != self._cursor_start),
            "cursor_start": self._cursor_start,
            "cursor_end": cursor_end,
            "appstarting_samples": n_app,
            "appstarting_seconds": round(n_app * self.interval, 3),
            "fg_null_events": self.null_events,
            "fg_null_count": len(self.null_events),
        }


# ---------------------------------------------------------------- winevent
# H1: a 50 ms poll can miss a 20 ms flash, so the poll sampler is
# NOT the proof — this hook is. SetWinEventHook(EVENT_SYSTEM_
# FOREGROUND / EVENT_OBJECT_FOCUS / EVENT_OBJECT_SHOW,
# WINEVENT_OUTOFCONTEXT) fires on every foreground/focus/show
# transition, including ones that start and end between two poll
# samples. The hooks are installed ON THE PUMP THREAD (the thread
# running the PeekMessage loop): for WINEVENT_OUTOFCONTEXT the
# callback is delivered to the installing thread's message queue,
# so installing on the caller and pumping elsewhere records 0
# events (P3, run 46933933395). A hook only sees its own desktop,
# so any event carrying a tora/worker pid IS proof a TORA window
# appeared on the user's desktop. The hook runs in the launcher
# process (input desktop); the worker's own desktop is hidden, so
# a worker-side hook would see nothing the user could see. Pids
# are classified LAZILY at stop(): the launcher learns the
# worker's tora pid only when the result arrives, after the
# events were recorded — raw events carry the pid, classification
# happens against the final pid set.
class WinEventStealDetector:
    """WinEvent-hook steal detector (H1) + positive control.

    On Linux start() is a no-op returning False and every method
    degrades gracefully, so unit tests drive it via record_event()
    with injected events. On Windows start() installs four
    SetWinEventHook hooks on a pump thread (PeekMessage loop) and
    stop() returns the summary. Events are recorded RAW
    (t, event, hwnd, pid, class, title); steals/flashes are
    classified at stop() against set_pids().

    Opus fix #2, Failure 1 (the detector was blind): a hook only
    sees the desktop its installing thread is bound to, so the
    pump thread VERIFIES it is on the Default desktop (by NAME,
    via GetThreadDesktop + GetUserObjectInformationW — desktop_ok
    in the summary) BEFORE installing any hook, and runs its own
    message loop. A fresh thread starts on its creator's desktop,
    so no OpenDesktopW + SetThreadDesktop bind is needed — and
    case 17 proved that bind leaked: its CloseDesktop failed
    while the pump thread was still assigned to that desktop
    (+1 Desktop handle per solve, diag run 47025013373). The
    hook is global
    (idProcess=0, idThread=0) for FOREGROUND / FOCUS / SHOW /
    CREATE. Every event carries a high-resolution timestamp, hwnd,
    PID, class, title (foreground events only, via bounded
    SendMessageTimeoutW) and desktop_is_default (via the event
    thread's desktop). Classification is by PID set AND by the
    user window: a foreground event for a TORA/worker pid is a
    "steal"; a foreground event for ANY other pid (a conhost
    console, a helper, anything) while the user's window should
    hold foreground is a "foreign" foreground event — recorded
    separately, never silently dropped as "other", because v3
    proved steals_poll50=1 with steals_winevent=0 exactly when
    the thief was NOT a TORA/worker pid. Step-boundary markers
    come from the caller via set_step() (the launcher maps worker
    step intervals onto event timestamps after the run).
    """

    HOOK_EVENTS = (EVENT_SYSTEM_FOREGROUND, EVENT_OBJECT_FOCUS,
                   EVENT_OBJECT_SHOW, EVENT_OBJECT_CREATE)

    # Raw-event store cap: CREATE events on a busy desktop are
    # numerous; past the cap the oldest are dropped and
    # raw_dropped counts them (the summary never silently lies
    # about how many events it saw).
    MAX_RAW_EVENTS = 20000

    def __init__(self, w32, pids=(), user_hwnd=None):
        self._w32 = w32
        self._pids = set(pids)
        self.user_hwnd = user_hwnd
        self._lock = threading.Lock()
        self.raw_events = []
        self.raw_dropped = 0
        self._seen = {}  # (event, hwnd) -> last t (1 s dedup)
        self._hooks = []
        self._callback = None
        self._thread = None
        self._stop = threading.Event()
        self.started = False
        # Failure 1: desktop binding verification, set by start().
        self.desktop_verified = False
        self.desktop_ok = False
        self.desktop_detail = ""
        self._step = None

    def set_pids(self, pids):
        with self._lock:
            self._pids.update(pids)

    def set_user_hwnd(self, hwnd):
        with self._lock:
            self.user_hwnd = hwnd

    def set_step(self, name):
        with self._lock:
            self._step = name

    def _kind_for(self, event, pids):
        """Classify one raw event against a pid set + user window.

        P3 fix: kind was frozen at record time against the
        then-current pid set, but the TORA pid is only added
        later via set_pids() — early events were frozen as
        "other" and lost. Classification is now LAZY: raw events
        carry the pid, kind is computed against the FINAL pid
        set (see _classify), as the class docstring always said.

        Failure 1: a foreground event for a pid OUTSIDE the
        TORA/worker set is "foreign", not "other" — it still
        stole the user's foreground, and the v3 thief was
        exactly such a pid (steals_poll50=1, winevent 0).
        """
        ev = event.get("event")
        hwnd = event.get("fg_hwnd")
        pid = event.get("fg_pid")
        user_hwnd = event.get("user_hwnd", self.user_hwnd)
        if ev == EVENT_SYSTEM_FOREGROUND and not hwnd:
            return "null"
        if ev == EVENT_SYSTEM_FOREGROUND and user_hwnd is not None \
                and hwnd == user_hwnd:
            return "user"
        if pid is not None and pid in pids:
            if ev == EVENT_OBJECT_SHOW:
                return "flash"
            if ev == EVENT_OBJECT_CREATE:
                return "create"
            return "steal"
        if ev == EVENT_SYSTEM_FOREGROUND:
            return "foreign"
        if ev == EVENT_OBJECT_SHOW:
            return "other-show"
        if ev == EVENT_OBJECT_CREATE:
            return "other-create"
        return "other"

    def record_event(self, event):
        """Inject/record one raw event (tests + the hook callback).

        Returns the kind against the CURRENT pid set (live
        feedback only). The stored record keeps NO frozen kind —
        _classify() recomputes it against the final pid set at
        stop()/summary() time. Identical (event, hwnd) repeats
        within 1 s are one event, not many. The user_hwnd in
        force at record time is snapshotted onto the record so
        lazy classification stays stable if it is set later.
        Past MAX_RAW_EVENTS the oldest records are dropped and
        raw_dropped counts them.
        """
        ev = event.get("event")
        hwnd = event.get("fg_hwnd")
        with self._lock:
            pids = set(self._pids)
            event = dict(event)
            event.setdefault("user_hwnd", self.user_hwnd)
            event.setdefault("step", self._step)
        kind = self._kind_for(event, pids)
        key = (ev, hwnd)
        now = event.get("t", time.monotonic())
        with self._lock:
            last = self._seen.get(key)
            if last is not None and now - last < 1.0:
                return kind
            self._seen[key] = now
            self.raw_events.append(event)
            if len(self.raw_events) > self.MAX_RAW_EVENTS:
                del self.raw_events[0]
                self.raw_dropped += 1
        return kind

    def _classify(self):
        """(steals, flashes, nulls, foreign, creates) vs FINAL pids.

        Kinds are recomputed here (not frozen at record time)
        and stamped onto the stored records, so callers reading
        raw_events after a summary() see the final kinds.
        """
        with self._lock:
            pids = set(self._pids)
            events = list(self.raw_events)
        steals, flashes, nulls, foreign, creates = [], [], [], [], []
        for e in events:
            kind = self._kind_for(e, pids)
            e["kind"] = kind
            if kind == "steal":
                steals.append(e)
            elif kind == "flash":
                flashes.append(e)
            elif kind == "null":
                nulls.append(e)
            elif kind == "foreign":
                foreign.append(e)
            elif kind == "create":
                creates.append(e)
        return steals, flashes, nulls, foreign, creates

    def summary(self):
        steals, flashes, nulls, foreign, creates = self._classify()
        return {
            "events": len(self.raw_events),
            "raw_dropped": self.raw_dropped,
            "steals_winevent": steals,
            "steal_count_winevent": len(steals),
            "flash_events": flashes,
            "flash_count": len(flashes),
            "fg_null_events": nulls,
            "fg_null_count": len(nulls),
            # Failure 1: foreground stolen by a pid OUTSIDE the
            # TORA/worker set (v3's thief) — counted separately
            # so a 0 steal_count can never again hide a steal.
            "foreign_foreground_events": foreign,
            "foreign_foreground_count": len(foreign),
            "create_events": creates,
            "create_count": len(creates),
            # Failure 1: was the pump thread verified on the
            # Default desktop before the hooks were installed?
            "desktop_verified": self.desktop_verified,
            "desktop_ok": self.desktop_ok,
            "desktop_detail": self.desktop_detail,
        }

    def start(self):
        """Install the hooks on a pump thread. False when unavailable.

        P3 fix (run 46933933395: 3 performed flashes, 0 raw
        events): the hooks were installed on the CALLER thread
        while the pump loop ran on a SEPARATE thread. For
        WINEVENT_OUTOFCONTEXT the callback fires on the
        INSTALLING thread's message queue — the installer must
        be the pumper, or the callback never fires. The pump
        thread now installs the hooks itself, then pumps; start()
        waits for the install to report before returning.

        Opus fix #2, Failure 1: a hook only sees the desktop its
        installing thread is bound to. The pump thread therefore
        VERIFIES it is on the Default desktop FIRST — by NAME
        (GetThreadDesktop + GetUserObjectInformationW, desktop_ok
        in the summary) — and only then installs the hooks. A
        fresh thread starts on its creator's desktop, so no
        OpenDesktopW + SetThreadDesktop bind is needed; case 17
        proved that bind leaked (its CloseDesktop failed while
        the thread was still assigned to that desktop, +1 Desktop
        handle per solve). A failure is recorded (desktop_ok
        False), not fatal: the hooks are still installed and the
        summary says the binding was unverified.
        """
        if self._w32 is None:
            return False
        try:
            import ctypes
            user32 = self._w32["user32"]

            def _title_and_desktop(hwnd, event):
                """(title, desktop_is_default) for one event hwnd.

                Title only for FOREGROUND/SHOW events, via bounded
                SendMessageTimeoutW (100 ms, abort-if-hung) — the
                P3 rule stands: plain WM_GETTEXT cross-thread can
                block the pump for seconds. Desktop via the hwnd's
                thread id (GetThreadDesktop takes a TID).
                """
                title, desk_ok = "", None
                if event not in (EVENT_SYSTEM_FOREGROUND,
                                 EVENT_OBJECT_SHOW):
                    return title, desk_ok
                try:
                    buf = ctypes.create_unicode_buffer(256)
                    res = ctypes.c_void_p(0)
                    user32.SendMessageTimeoutW(
                        hwnd, WM_GETTEXT, 256,
                        ctypes.cast(buf, ctypes.c_void_p),
                        SMTO_ABORTIFHUNG, 100, ctypes.byref(res))
                    title = buf.value or ""
                except Exception:
                    title = ""
                try:
                    pid_v = ctypes.c_ulong(0)
                    tid = user32.GetWindowThreadProcessId(
                        hwnd, ctypes.byref(pid_v))
                    if tid:
                        # Case 17: compare desktop NAMES, not
                        # handles — the pump thread no longer opens
                        # a Default handle (its close leaked +1 per
                        # solve), and GetThreadDesktop handles are
                        # distinct opens of the same object, so a
                        # handle comparison would always be False.
                        h = user32.GetThreadDesktop(tid)
                        desk_ok = (_desktop_name(user32, h)
                                   == "Default") if h else None
                except Exception:
                    desk_ok = None
                return title, desk_ok

            @_WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint,
                                ctypes.c_void_p, ctypes.c_long,
                                ctypes.c_long, ctypes.c_uint,
                                ctypes.c_uint)
            def _cb(_hook, event, hwnd, _id_obj, _id_child,
                    _tid, _ms):
                try:
                    pid = _w32_pid(user32, hwnd) if hwnd else None
                    cls = _w32_class(user32, hwnd) if hwnd else ""
                except Exception:
                    pid, cls = None, ""
                title, desk_ok = "", None
                if hwnd:
                    try:
                        title, desk_ok = _title_and_desktop(hwnd,
                                                            event)
                    except Exception:
                        title, desk_ok = "", None
                self.record_event({"t": time.monotonic(),
                                   "event": event, "fg_hwnd": hwnd,
                                   "fg_pid": pid, "fg_class": cls,
                                   "fg_title": title,
                                   "desktop_is_default": desk_ok})

            self._callback = _cb  # keep alive: ctypes would free it
            self._installed = threading.Event()
            self._install_ok = False

            def _pump():
                # Failure 1: verify THIS thread is on the Default
                # desktop before it owns any window or hook. A
                # fresh thread starts on its creator's desktop, so
                # no OpenDesktopW + SetThreadDesktop bind is needed
                # — case 17 proved that bind leaked (CloseDesktop
                # failed while this thread was still assigned to
                # that desktop, +1 Desktop handle per solve in the
                # long-lived launcher; diag run 47025013373). The
                # binding is verified by NAME, which allocates no
                # handle and therefore cannot leak.
                try:
                    kernel32 = self._w32.get("kernel32")
                    tid0 = kernel32.GetCurrentThreadId()
                    h0 = user32.GetThreadDesktop(tid0)
                    name0 = _desktop_name(user32, h0) if h0 else None
                    self.desktop_verified = name0 is not None
                    self.desktop_ok = (name0 == "Default")
                    self.desktop_detail = f"thread desktop={name0!r}"
                except Exception as e:
                    # Fake/partial win32 (unit tests): binding is
                    # unverifiable here — record that, keep going.
                    self.desktop_verified = False
                    self.desktop_ok = False
                    self.desktop_detail = f"desktop bind skipped: {e!r}"
                # Install ON THIS THREAD (the pumping thread).
                for ev in self.HOOK_EVENTS:
                    hook = user32.SetWinEventHook(
                        ev, ev, None, _cb, 0, 0,
                        WINEVENT_OUTOFCONTEXT)
                    if hook:
                        self._hooks.append(hook)
                self._install_ok = bool(self._hooks)
                self._installed.set()
                msg = ctypes.create_string_buffer(48)
                try:
                    while not self._stop.is_set():
                        try:
                            if user32.PeekMessageW(
                                    ctypes.byref(msg), None,
                                    0, 0, 1):  # PM_REMOVE
                                user32.TranslateMessage(
                                    ctypes.byref(msg))
                                user32.DispatchMessageW(
                                    ctypes.byref(msg))
                        except Exception:
                            pass
                        self._stop.wait(0.005)
                finally:
                    # Drain: deliver any WinEvents posted before
                    # stop() was requested. Without this, stop()'s
                    # summary is taken while the backlog is still
                    # queued and the report sees 0 steals even
                    # though the events arrive a moment later
                    # (P3 run 46944869098 follow-up: 9 events in
                    # a burst after stop()). Bounded: until the
                    # queue is empty or 1 s elapses.
                    drain_deadline = time.monotonic() + 1.0
                    try:
                        while time.monotonic() < drain_deadline:
                            if not user32.PeekMessageW(
                                    ctypes.byref(msg), None,
                                    0, 0, 1):  # PM_REMOVE
                                break
                            user32.TranslateMessage(
                                ctypes.byref(msg))
                            user32.DispatchMessageW(
                                ctypes.byref(msg))
                    except Exception:
                        pass
                    # Unhook on the installing thread.
                    for hook in self._hooks:
                        try:
                            user32.UnhookWinEvent(hook)
                        except Exception:
                            pass
                    self._hooks = []
                    # Case 17: no desktop handle to close any
                    # more — _pump no longer opens one (see the
                    # bind verification above). The old
                    # OpenDesktopW handle was closed HERE, in this
                    # finally, while the thread was still assigned
                    # to that desktop, so CloseDesktop failed and
                    # the handle leaked +1 per solve.

            self._thread = threading.Thread(target=_pump, daemon=True,
                                            name="winevent-pump")
            self._thread.start()
            self._installed.wait(timeout=2.0)
            self.started = self._install_ok
            return self.started
        except Exception:
            return False

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        # The pump thread unhooks in its finally; nothing to
        # unhook here (UnhookWinEvent on an already-unhooked
        # handle would be a no-op at best).
        self._hooks = []
        self.started = False
        # Case 17: the ctypes callback closes over self
        # (record_event), so detector -> _callback -> closure ->
        # detector is a reference cycle holding ~5 kernel
        # semaphores (pump-thread Events/Locks) until cyclic GC
        # runs — the sawtooth in the full-200 handle trace. The
        # hook already released its reference when it unhooked,
        # so clearing ours here breaks the cycle by refcount the
        # moment the pump thread has exited.
        self._callback = None
        self._thread = None
        return self.summary()


# The flash window's class is registered once per process
# (RegisterClassExW returns 1410 on the second call — tolerated).
_FLASH_CLASS = "ToraFlashWindow"
_FLASH_CLASS_REGISTERED = False
_FLASH_WNDPROC = None


def _flash_window_class(user32, kernel32):
    """Register the flash window class once; return True on success."""
    global _FLASH_CLASS_REGISTERED, _FLASH_WNDPROC
    if _FLASH_CLASS_REGISTERED:
        return True
    import ctypes
    from ctypes import wintypes

    user32.DefWindowProcW.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p,
        ctypes.c_void_p]
    user32.DefWindowProcW.restype = ctypes.c_void_p
    WNDPROC = _WINFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
        ctypes.c_void_p, ctypes.c_void_p)

    def _wndproc(hwnd, msg, wparam, lparam):
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    _FLASH_WNDPROC = WNDPROC(_wndproc)  # keep alive: ctypes frees it

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint),
                    ("style", ctypes.c_uint),
                    ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HANDLE),
                    ("hIcon", wintypes.HANDLE),
                    ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HANDLE),
                    ("lpszMenuName", ctypes.c_wchar_p),
                    ("lpszClassName", ctypes.c_wchar_p),
                    ("hIconSm", wintypes.HANDLE)]

    user32.RegisterClassExW.argtypes = [ctypes.c_void_p]
    user32.RegisterClassExW.restype = wintypes.ATOM
    kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetModuleHandleW.restype = wintypes.HANDLE
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = _FLASH_WNDPROC
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.lpszClassName = _FLASH_CLASS
    atom = user32.RegisterClassExW(ctypes.byref(wc))
    if not atom:
        err = kernel32.GetLastError()
        if err == 1410:  # ERROR_CLASS_ALREADY_EXISTS
            _FLASH_CLASS_REGISTERED = True
            return True
        return False
    _FLASH_CLASS_REGISTERED = True
    return True


def flash_foreground_window(w32, duration_s, log=None):
    """Positive-control flash (H1): bring a window of THIS process
    to the foreground for `duration_s`, then restore the previous
    foreground window. The detector MUST record it — a detector
    that misses this flash proves nothing about 0 steals.

    P3 fix (case 6, run 46933936803): the old version flashed
    the CONSOLE window — the GH runner's probe process has no
    console, so GetConsoleWindow() returned NULL and the control
    could never run ("no console window to flash",
    performed=[F,F,F]). This version creates its OWN GUI window
    (RegisterClassExW + CreateWindowExW) and destroys it after,
    so it works in any host process. Returns True when the flash
    was actually performed; False when it could not be (the
    control then reports "not performed", never "detector missed
    it"). NEVER call during a solve — it steals focus by design.
    """
    try:
        import ctypes
        user32 = w32["user32"]
        kernel32 = w32["kernel32"]
        if not _flash_window_class(user32, kernel32):
            if log is not None:
                log("positive-control: flash class registration "
                    "failed")
            return False
        before = user32.GetForegroundWindow()
        kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        user32.CreateWindowExW.argtypes = [
            ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p,
            ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p]
        user32.CreateWindowExW.restype = ctypes.c_void_p
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.DestroyWindow.argtypes = [ctypes.c_void_p]
        WS_OVERLAPPEDWINDOW = 0x00CF0000
        hwnd = user32.CreateWindowExW(
            0, _FLASH_CLASS, "ToraFlash", WS_OVERLAPPEDWINDOW,
            100, 100, 200, 100, None, None,
            kernel32.GetModuleHandleW(None), None)
        if not hwnd:
            if log is not None:
                log("positive-control: CreateWindowExW failed")
            return False
        try:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
            if not user32.SetForegroundWindow(hwnd):
                if log is not None:
                    log("positive-control: SetForegroundWindow "
                        "refused")
                return False
            time.sleep(duration_s)
            return True
        finally:
            try:
                if before:
                    user32.SetForegroundWindow(before)
            except Exception:
                pass
            try:
                user32.DestroyWindow(hwnd)
            except Exception:
                pass
    except Exception as e:
        if log is not None:
            log(f"positive-control flash failed: {e!r}")
        return False


def run_steal_positive_control(detector, w32, durations=(0.02, 0.04, 2.0),
                               log=None):
    """Run the H1 positive control: flash 20 ms, 40 ms and 2 s.

    The 20 ms flash is the point — the 50 ms poll sampler is
    EXPECTED to miss it, and the WinEvent hook is expected to
    catch it. Returns {"durations", "caught", "performed",
    "passed"}; passed is True only when every PERFORMED flash
    was caught by the hook. A flash that could not be performed
    is reported, not counted as a detector miss.
    """
    caught, performed = [], []
    for dur in durations:
        # Count via summary() (lazy classification against the
        # final pid set) — raw events carry no frozen kind.
        s0 = detector.summary()
        base = (s0["steal_count_winevent"] + s0["flash_count"])
        did = flash_foreground_window(w32, dur, log=log)
        performed.append(did)
        # P3: 1.2 s, not 0.5 s — record_event dedupes identical
        # (event, hwnd) repeats within 1 s, so flashes 0.5 s
        # apart collapse into one record and per-flash attribution
        # is impossible. 1.2 s keeps each flash individually
        # attributable AND gives the pump time to deliver.
        time.sleep(1.2)
        s1 = detector.summary()
        hit = did and ((s1["steal_count_winevent"]
                        + s1["flash_count"]) > base)
        caught.append(bool(hit))
        if log is not None:
            log(f"positive-control: flash {dur * 1000:.0f} ms "
                f"performed={did} caught={hit}")
    passed = all(c for c, d in zip(caught, performed) if d) and \
        any(performed)
    return {"durations": list(durations), "caught": caught,
            "performed": performed, "passed": passed}


# ---------------------------------------------------------------- capture
def capture_window(w32, hwnd, method, path):
    """Capture a window WITHOUT showing or activating it.

    Methods (tested per method; a method returning blank/black on a
    hidden window is recorded, not used):
      printwindow — PrintWindow(hwnd, hdc, PW_RENDERFULLCONTENT):
        asks the window to render itself into a DC; works for many
        apps even when hidden/minimized.
      wm_print — SendMessage WM_PRINT with PRF_CLIENT|PRF_CHILDREN|
        PRF_ERASEBKGND|PRF_NONCLIENT: the older equivalent.
      bitblt — GetWindowDC + BitBlt: reads the screen DC; a hidden
        window usually yields black/stale pixels (control case).
    Returns (ok, blank_score): ok=True when a non-blank image was
    saved to path; blank_score = fraction of sampled pixels that are
    near-black (1.0 = fully black). Never raises. Screenshots are
    evidence only — the result still comes from the print file.
    """
    try:
        from PIL import Image
    except Exception:
        return False, 1.0
    if w32 is None:
        return False, 1.0
    import ctypes
    user32 = w32["user32"]
    gdi32 = w32["gdi32"]
    RECT = w32["RECT"]
    rect = _w32_rect(user32, RECT, hwnd)
    if not rect:
        return False, 1.0
    width = max(1, rect[2] - rect[0])
    height = max(1, rect[3] - rect[1])
    try:
        hdc_screen = gdi32.CreateDCW("DISPLAY", None, None, None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
        old = gdi32.SelectObject(hdc_mem, hbmp)
        ok = False
        if method == "printwindow":
            user32.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_uint]
            user32.PrintWindow.restype = ctypes.c_bool
            ok = bool(user32.PrintWindow(hwnd, hdc_mem,
                                         PW_RENDERFULLCONTENT))
        elif method == "wm_print":
            flags = (PRF_CLIENT | PRF_CHILDREN | PRF_ERASEBKGND
                     | PRF_NONCLIENT)
            user32.SendMessageW(hwnd, WM_PRINT, hdc_mem, flags)
            ok = True
        elif method == "bitblt":
            src_dc = user32.GetWindowDC(hwnd)
            try:
                ok = bool(gdi32.BitBlt(hdc_mem, 0, 0, width, height,
                                       src_dc, 0, 0, 0x00CC0020))  # SRCCOPY
            finally:
                user32.ReleaseDC(hwnd, src_dc)
        else:
            raise ValueError(f"unknown capture method {method!r}")
        try:
            from PIL import Image as _Image
            bmp_info = _bitmap_to_image(gdi32, hbmp, width, height)
            if bmp_info is None:
                return False, 1.0
            img, blank = bmp_info
            img.save(path)
            return bool(ok), blank
        finally:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            gdi32.DeleteDC(hdc_screen)
    except Exception:
        return False, 1.0


def _bitmap_to_image(gdi32, hbmp, width, height):
    """Read an HBITMAP into (PIL Image, blank_score). None on failure."""
    import ctypes

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32),
                    ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long),
                    ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long),
                    ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                    ("bmiColors", ctypes.c_uint32 * 3)]

    try:
        from PIL import Image
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # top-down
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        buf_len = width * height * 4
        buf = ctypes.create_string_buffer(buf_len)
        hdc_tmp = gdi32.CreateDCW("DISPLAY", None, None, None)
        try:
            lines = gdi32.GetDIBits(hdc_tmp, hbmp, 0, height, buf,
                                    ctypes.byref(info), 0)
        finally:
            gdi32.DeleteDC(hdc_tmp)
        if not lines:
            return None
        img = Image.frombytes("RGBA", (width, height), bytes(buf),
                              "raw", "BGRA")
        # Blank score: sample up to 2000 pixels, fraction near-black.
        px = img.convert("RGB").resize((40, 30))
        data = list(px.getdata())
        dark = sum(1 for (r, g, b) in data
                   if r < 12 and g < 12 and b < 12)
        return img.convert("RGB"), (dark / max(1, len(data)))
    except Exception:
        return None

# ---------------------------------------------------------------- dialog
def try_dialog_commit(w32, dlg_hwnd, fe_hwnd, ob_hwnd, problem_path,
                      uia_dialog=None, log=None, only=None):
    """Try to commit the Open dialog WITHOUT a real mouse click.

    Attempts in order (each returns True when the dialog closed):
      enter — post VK_RETURN to the filename Edit after WM_SETTEXT.
      bn_clicked — post WM_COMMAND/BN_CLICKED with the Open button's
        control ID (GetDlgCtrlID) to the dialog window.
      invoke — UIA InvokePattern on the Open SplitButton (needs the
        uia_dialog wrapper; no mouse movement, but the dialog must
        be visible on its own desktop / off-screen).
      cdm — CDM_SETCONTROLTEXT (old-style dialogs; expected to fail
        on the Vista IFileDialog — one cheap SendMessage to confirm).
    `only` restricts the attempts to one method (or a list of them)
    — the E1 experiment harness uses it to test each trick alone.
    WM_SETTEXT itself is done by the caller (read-back verified).
    Returns (method, closed) — method is None when nothing closed it.
    Never raises; a failed attempt is a recorded experiment, not an
    error. These are the E1 experiments; the silent solve tries them
    in this order and aborts to the visible fallback if none works.
    """
    import ctypes
    try:
        user32 = w32["user32"]
    except Exception:
        return None, False

    def _wanted(name):
        if only is None:
            return True
        if isinstance(only, (list, tuple, set)):
            return name in only
        return name == only

    def _closed():
        return not user32.IsWindow(dlg_hwnd)

    def _note(m, detail=""):
        if log is not None:
            log(f"dialog-commit {m}: {detail}")

    # (a) posted VK_RETURN to the filename Edit.
    if _wanted("enter"):
        try:
            user32.PostMessageW(fe_hwnd, WM_KEYDOWN, VK_RETURN, 0)
            time.sleep(0.05)
            user32.PostMessageW(fe_hwnd, WM_KEYUP, VK_RETURN, 0xC0000001)
            time.sleep(0.5)
            if _closed():
                _note("enter", "dialog closed by posted VK_RETURN")
                return "enter", True
            _note("enter", "dialog still open")
        except Exception as e:
            _note("enter", f"failed: {e!r}")
    # (b) WM_COMMAND / BN_CLICKED with the Open button's control ID.
    if _wanted("bn_clicked"):
        try:
            user32.GetDlgCtrlID.argtypes = [ctypes.c_void_p]
            user32.GetDlgCtrlID.restype = ctypes.c_int
            ctrl_id = user32.GetDlgCtrlID(ob_hwnd)
            wparam = (BN_CLICKED << 16) | (ctrl_id & 0xFFFF)
            user32.PostMessageW(dlg_hwnd, WM_COMMAND, wparam, ob_hwnd)
            time.sleep(0.5)
            if _closed():
                _note("bn_clicked",
                      f"dialog closed by WM_COMMAND BN_CLICKED id={ctrl_id}")
                return "bn_clicked", True
            _note("bn_clicked", f"dialog still open (id={ctrl_id})")
        except Exception as e:
            _note("bn_clicked", f"failed: {e!r}")
    # (c) UIA InvokePattern on the Open SplitButton (no mouse).
    if _wanted("invoke") and uia_dialog is not None:
        try:
            ob = uia_dialog.child_window(title="Open",
                                         control_type="SplitButton")
            ob.invoke()
            time.sleep(0.5)
            if _closed():
                _note("invoke", "dialog closed by InvokePattern")
                return "invoke", True
            _note("invoke", "dialog still open after InvokePattern")
        except Exception as e:
            _note("invoke", f"failed: {e!r}")
    # (d) CDM_SETCONTROLTEXT (expected to fail on Vista dialogs).
    if _wanted("cdm"):
        try:
            user32.SendMessageW(dlg_hwnd, CDM_SETCONTROLTEXT, 0,
                                problem_path)
            time.sleep(0.3)
            if _closed():
                _note("cdm", "dialog closed by CDM_SETCONTROLTEXT")
                return "cdm", True
            _note("cdm", "dialog still open (expected)")
        except Exception as e:
            _note("cdm", f"failed: {e!r}")
    return None, False


# ---------------------------------------------------------------- menus
def post_menu_command(w32, main_hwnd, path, log=None):
    """Post WM_COMMAND for a menu path; True when the command posted.

    Walks the live HMENU tree via _menu_command_id_exact (H7:
    normalized EXACT match, exactly one hit per level, disabled
    leaf refused) and posts WM_COMMAND with the leaf's ID —
    exactly the message a real menu click generates, so TORA's
    own menu handler runs. No popup opens, no window activates:
    this is the focus-free way to elect a module (path
    ["MainMenu", <module>]) when it works. Returns False when the
    path is not in the menu tree (caller falls through to the
    next mechanism). Never raises.
    """
    try:
        cmd_id, err = _menu_command_id_exact(w32, main_hwnd, path,
                                             log=log)
        if cmd_id is None:
            if log is not None:
                log(f"menu-command {' -> '.join(path)}: not in menu "
                    f"({err})")
            return False
        w32["user32"].PostMessageW(main_hwnd, WM_COMMAND, cmd_id, 0)
        if log is not None:
            log(f"menu-command {' -> '.join(path)}: posted id={cmd_id}")
        return True
    except Exception as e:
        if log is not None:
            log(f"menu-command {' -> '.join(path)}: failed: {e!r}")
        return False


def popup_menu_command_id(w32, popup_hwnd, want_text):
    """(cmd_id, items) for a #32768 popup via MN_GETHMENU.

    SendMessage MN_GETHMENU returns the popup's HMENU; the item
    whose text matches want_text yields its command ID, which the
    caller posts as WM_COMMAND to the popup's OWNER window. This
    attacks submenu picks (e.g. Final solution) without arrow keys
    and without a UIA click. Returns (None, items) when the menu
    cannot be read. Never raises.
    """
    import ctypes
    try:
        user32 = w32["user32"]
    except Exception:
        return None, []
    try:
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p]
        user32.SendMessageW.restype = ctypes.c_void_p
        hmenu = user32.SendMessageW(popup_hwnd, MN_GETHMENU, 0, 0)
        if not hmenu:
            return None, []
        user32.GetMenuItemCount.argtypes = [ctypes.c_void_p]
        user32.GetMenuItemCount.restype = ctypes.c_int
        user32.GetMenuStringW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                          ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_uint]
        user32.GetMenuStringW.restype = ctypes.c_int
        user32.GetMenuItemID.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetMenuItemID.restype = ctypes.c_uint
        count = user32.GetMenuItemCount(hmenu)
        items = []
        for i in range(max(0, count)):
            buf = ctypes.create_unicode_buffer(512)
            n = user32.GetMenuStringW(hmenu, i, buf, 512, 0x400)
            text = buf.value if n and n > 0 else ""
            items.append(text)
        # H7: normalized EXACT match, exactly one hit. A raw
        # strip-compare would miss '&Final solution' and would
        # silently take the first of two same-caption items.
        want = normalize_menu_caption(want_text)
        hits = [i for i, t in enumerate(items)
                if normalize_menu_caption(t) == want]
        if len(hits) != 1:
            return None, items
        found = user32.GetMenuItemID(hmenu, hits[0])
        if found in (None, 0, 0xFFFFFFFF):
            return None, items
        return found, items
    except Exception:
        return None, []


def menu_dump(w32, popup_hwnd, log=None):
    """[(index, text, cmd_id, state)] for a #32768 popup.

    One MN_GETHMENU walk: GetMenuString (caption, including any
    '\\t' shortcut part), GetMenuItemID, GetMenuState. Logs every
    item with its flags (MF_POPUP = submenu header, MF_SEPARATOR,
    MF_HILITE, MF_GRAYED/DISABLED, MF_CHECKED). Returns [] when the
    menu cannot be read. Never raises. This is the evidence base
    for O1 (shortcut after \\t) and O2 (is the leaf id a command?).
    H7: `index` is the RAW HMENU position — separators ARE counted
    (MN_SELECTITEM positions include them), so an index from this
    dump is directly usable as an MN_SELECTITEM wParam.
    """
    import ctypes
    try:
        user32 = w32["user32"]
    except Exception:
        return []
    try:
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p]
        user32.SendMessageW.restype = ctypes.c_void_p
        hmenu = user32.SendMessageW(popup_hwnd, MN_GETHMENU, 0, 0)
        if not hmenu:
            return []
        user32.GetMenuItemCount.argtypes = [ctypes.c_void_p]
        user32.GetMenuItemCount.restype = ctypes.c_int
        user32.GetMenuStringW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                          ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_uint]
        user32.GetMenuStringW.restype = ctypes.c_int
        user32.GetMenuItemID.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetMenuItemID.restype = ctypes.c_uint
        count = user32.GetMenuItemCount(hmenu)
        items = []
        for i in range(max(0, count)):
            buf = ctypes.create_unicode_buffer(512)
            n = user32.GetMenuStringW(hmenu, i, buf, 512, MF_BYPOSITION)
            text = buf.value if n and n > 0 else ""
            cmd_id = user32.GetMenuItemID(hmenu, i)
            state = user32.GetMenuState(hmenu, i, MF_BYPOSITION)
            if state == 0xFFFFFFFF:
                state = 0
                flags = ["?"]
            else:
                flags = []
                if state & MF_POPUP:
                    flags.append("POPUP")
                if state & MF_SEPARATOR:
                    flags.append("SEPARATOR")
                if state & MF_HILITE:
                    flags.append("HILITE")
                if state & (MF_GRAYED | MF_DISABLED):
                    flags.append("DISABLED")
                if state & MF_CHECKED:
                    flags.append("CHECKED")
            items.append({"index": i, "text": text, "id": cmd_id,
                          "state": state, "flags": flags,
                          "hmenu": hmenu})
            if log is not None:
                short = ""
                if "\t" in text:
                    short = text.split("\t", 1)[1]
                log(f"menu-dump: [{i}] id={cmd_id} state=0x{state:04x} "
                    f"flags={','.join(flags) or '-'} text={text!r} "
                    f"shortcut={short!r}")
        return items
    except Exception:
        return []


def normalize_menu_caption(text):
    """Canonical menu caption (H7 — Opus 5.5's exact rule).

    '&&' -> '&' first (an escaped ampersand), then every single
    '&' (VB6 mnemonic marker) is dropped, then everything after
    '\\t' (the accelerator text, e.g. "Solve\\tF5") is dropped,
    then strip. "&&Save" -> "&Save"; "&Final solution" ->
    "Final solution"; "Solve\\tF5" -> "Solve".
    """
    if text is None:
        return ""
    out = text.replace("&&", "\x00")
    out = out.replace("&", "")
    out = out.replace("\x00", "&")
    return out.split("\t", 1)[0].strip()


def _menu_text_equal(text, target):
    """Menu caption match: normalized EXACT equality only.

    No prefix/substring matching (H7): "Solve" must not match
    "Solve Problem". The old implementation stripped '&' but kept
    the '\\t' shortcut part and compared raw text; the new one
    normalizes both sides with normalize_menu_caption.
    """
    return (normalize_menu_caption(text)
            == normalize_menu_caption(target))


def menu_find_unique(items, target):
    """(item, error) for `target` among menu-dump dicts (H7).

    Exactly ONE normalized match is required: 0 matches -> error
    "no match", 2+ -> error "ambiguous" naming the positions.
    Separators (empty caption) never match a non-empty target.
    Callers that pick MUST fail hard on error; probes may treat
    error as "not found".
    """
    want = normalize_menu_caption(target)
    if not want:
        return None, "empty target caption"
    hits = [it for it in items
            if normalize_menu_caption(it.get("text", "")) == want]
    if not hits:
        return None, (f"no menu item matches {target!r} "
                      f"(normalized {want!r})")
    if len(hits) > 1:
        pos = [it.get("index") for it in hits]
        return None, (f"ambiguous menu caption {target!r} "
                      f"(normalized {want!r}): {len(hits)} matches "
                      f"at positions {pos}")
    return hits[0], None


def _reread_caption_at(w32, hmenu, index, log=None):
    """Caption at live HMENU position `index`, or None (H7).

    Read right before Enter: VB6 rebuilds HMENU entries when a
    module hides items (Visible=False removes them), so a position
    derived a moment ago can already point at a different item.
    """
    import ctypes
    try:
        user32 = w32["user32"]
        buf = ctypes.create_unicode_buffer(512)
        n = user32.GetMenuStringW(hmenu, index, buf, 512, MF_BYPOSITION)
        return buf.value if n and n > 0 else ""
    except Exception as e:
        if log is not None:
            log(f"caption re-read at pos {index} failed: {e!r}")
        return None


def _menu_item_state(w32, hmenu, index, log=None):
    """(disabled, state) for a live HMENU position (H6).

    GetMenuItemInfo (MIIM_STATE) first, per Opus 5.5; GetMenuState
    as fallback when the struct call fails. `disabled` is True
    when MFS_GRAYED or MFS_DISABLED is set. Never raises.
    """
    import ctypes
    try:
        user32 = w32["user32"]

        class MENUITEMINFOW(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint),
                        ("fMask", ctypes.c_uint),
                        ("fType", ctypes.c_uint),
                        ("fState", ctypes.c_uint),
                        ("wID", ctypes.c_uint),
                        ("hSubMenu", ctypes.c_void_p),
                        ("hbmpChecked", ctypes.c_void_p),
                        ("hbmpUnchecked", ctypes.c_void_p),
                        ("dwItemData", ctypes.c_void_p),
                        ("dwTypeData", ctypes.c_void_p),
                        ("cch", ctypes.c_uint),
                        ("hbmpItem", ctypes.c_void_p)]

        info = MENUITEMINFOW()
        info.cbSize = ctypes.sizeof(MENUITEMINFOW)
        info.fMask = MIIM_STATE
        if user32.GetMenuItemInfoW(hmenu, index, True,
                                   ctypes.byref(info)):
            state = info.fState
            return bool(state & (MFS_GRAYED | MFS_DISABLED)), state
    except Exception as e:
        if log is not None:
            log(f"GetMenuItemInfo failed ({e!r}); using GetMenuState")
    try:
        state = w32["user32"].GetMenuState(hmenu, index, MF_BYPOSITION)
        if state == 0xFFFFFFFF:
            return False, 0
        return bool(state & (MF_GRAYED | MF_DISABLED)), state
    except Exception:
        return False, 0


def _assert_menu_item_enabled(w32, hmenu, index, target, log=None):
    """Fail hard when the live menu item is disabled (H6).

    A disabled item silently swallows MN_SELECTITEM + Enter: the
    run times out and falls back to visible (which steals focus).
    Raises _SilentFail naming the item and its state.
    """
    disabled, state = _menu_item_state(w32, hmenu, index, log=log)
    if disabled:
        raise _SilentFail(
            "menu-disabled",
            f"menu item {target!r} at live position {index} is "
            f"DISABLED (state=0x{state:04x}); refusing Enter")
    return state


def _wait_expected_window(fn, timeout, what, step, log=None):
    """Wait for the EXPECTED next window (H6) — not a fixed delay.

    `fn` returns truthy when the expected window exists (a new
    popup, the output screen, ...). Raises _SilentFail naming
    what was expected when the timeout expires, so a silent
    no-op Enter fails loudly instead of drifting into the next
    step on a stale window.
    """
    if _wait_raw(fn, timeout):
        return True
    raise _SilentFail(step, f"expected next window never appeared: "
                            f"{what} (waited {timeout}s after Enter)")


def _menu_command_id_exact(w32, main_hwnd, path, log=None):
    """Leaf command id via a live HMENU walk, exact match only (H7).

    The silent-side replacement for tora_driver's
    _ctypes_menu_command_id, whose walk accepts a SUBSTRING match
    (`nwant in ntext`) — "Solve" would match "Solve Problem".
    This walk requires normalize_menu_caption equality AND exactly
    one match per level, and refuses a disabled leaf. Returns
    (cmd_id, error); error is None on success. Never raises.
    """
    import ctypes
    try:
        user32 = w32["user32"]
        user32.GetMenu.argtypes = [ctypes.c_void_p]
        user32.GetMenu.restype = ctypes.c_void_p
        user32.GetSubMenu.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetSubMenu.restype = ctypes.c_void_p
        menu = user32.GetMenu(main_hwnd)
    except Exception as e:
        return None, f"menu walk unavailable: {e!r}"
    if not menu:
        return None, "no menu on main form"
    cur = menu
    for level, want in enumerate(path):
        try:
            count = user32.GetMenuItemCount(cur)
        except Exception:
            return None, f"count failed at level {level}"
        if not count or count < 0:
            return None, f"count failed at level {level}"
        items = []
        for i in range(count):
            try:
                buf = ctypes.create_unicode_buffer(512)
                n = user32.GetMenuStringW(cur, i, buf, 512,
                                          MF_BYPOSITION)
                text = buf.value if n and n > 0 else ""
            except Exception:
                text = ""
            items.append({"index": i, "text": text})
        item, err = menu_find_unique(items, want)
        if err:
            return None, f"level {level} ({want!r}): {err}"
        i = item["index"]
        try:
            sub = user32.GetSubMenu(cur, i)
        except Exception:
            sub = None
        if sub and level < len(path) - 1:
            cur = sub
            continue
        if level < len(path) - 1:
            return None, (f"level {level} ({want!r}): leaf is not "
                          "a submenu")
        disabled, _state = _menu_item_state(w32, cur, i, log=log)
        if disabled:
            return None, (f"leaf {want!r} is DISABLED at live "
                          f"position {i}")
        try:
            cmd_id = user32.GetMenuItemID(cur, i)
        except Exception:
            return None, f"no command id for {want!r}"
        if cmd_id in (0, 0xFFFFFFFF):
            return None, f"no command id for {want!r}"
        return cmd_id, None
    return None, "empty menu path"


def _parse_shortcut(text):
    """(vk, [modifier VKs]) for a menu shortcut string.

    Handles 'F9', 'Ctrl+S', 'Ctrl+F5', 'Alt+X', 'Shift+F9' (and
    combos). Returns (None, []) when the string is empty or
    unparseable. The VK for a letter/digit is its ASCII code.
    """
    if not text:
        return None, []
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if not parts:
        return None, []
    mods = []
    for p in parts[:-1]:
        pl = p.lower()
        if pl in ("ctrl", "control"):
            mods.append(VK_CONTROL)
        elif pl == "alt":
            mods.append(VK_MENU)
        elif pl == "shift":
            mods.append(VK_SHIFT)
        else:
            return None, []
    key = parts[-1].upper()
    if key.startswith("F") and key[1:].isdigit():
        n = int(key[1:])
        if 1 <= n <= 12:
            return 0x70 + n - 1, mods
        return None, []
    if len(key) == 1 and key.isalnum():
        return ord(key), mods
    return None, []


def _post_keystroke(w32, hwnd, vk, modifiers=()):
    """Post modifier-downs, key down/up, modifier-ups to hwnd."""
    user32 = w32["user32"]
    for m in modifiers:
        user32.PostMessageW(hwnd, WM_KEYDOWN, m, 0)
        time.sleep(0.05)
    user32.PostMessageW(hwnd, WM_KEYDOWN, vk, 0)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, WM_KEYUP, vk, 0xC0000001)
    time.sleep(0.05)
    for m in reversed(modifiers):
        user32.PostMessageW(hwnd, WM_KEYUP, m, 0xC0000001)
        time.sleep(0.05)


def _menu_click_item(w32, popup_hwnd, target, log=None):
    """M1: post MOUSEMOVE -> LBUTTONDOWN -> LBUTTONUP to the #32768
    menu window itself, at the target item's CENTER in CLIENT
    coords (VBForums 2014; Wine PopupMenuWndProc handles
    WM_LBUTTONDOWN via MenuButtonDown and posts WM_COMMAND to the
    owner after selection).

    GetMenuItemRect returns SCREEN coords; the click lParam needs
    CLIENT coords, so the item center is run through
    ScreenToClient (which accounts for the menu window's border --
    the forum snippet's raw rct.Left/Top is wrong). Posts a hover
    first (WM_MOUSEMOVE), then DOWN/UP. Returns True when the three
    messages were posted; the caller checks done_fn. Never raises.
    """
    import ctypes
    try:
        user32 = w32["user32"]
    except Exception:
        return False
    try:
        items = menu_dump(w32, popup_hwnd, log=log)
        # H7: exactly one normalized match, else refuse (a
        # first-match pick could click the wrong same-caption item).
        want, err = menu_find_unique(items, target)
        if err:
            if log is not None:
                log(f"m1: {err}")
            return False
        hmenu = want["hmenu"]
        idx = want["index"]
        user32.GetMenuItemRect.argtypes = [ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_uint,
                                           ctypes.POINTER(w32["RECT"])]
        user32.GetMenuItemRect.restype = ctypes.c_bool
        rect = w32["RECT"]()
        if not user32.GetMenuItemRect(popup_hwnd, hmenu, idx,
                                      ctypes.byref(rect)):
            if log is not None:
                log(f"m1: GetMenuItemRect failed for index {idx}")
            return False
        cx_s = (rect.left + rect.right) // 2
        cy_s = (rect.top + rect.bottom) // 2
        pt = w32["POINT"](cx_s, cy_s)
        user32.ScreenToClient(popup_hwnd, ctypes.byref(pt))
        cx, cy = pt.x, pt.y
        if log is not None:
            log(f"m1: item {target!r} screen rect "
                f"({rect.left},{rect.top})-({rect.right},{rect.bottom}) "
                f"center screen ({cx_s},{cy_s}) -> client ({cx},{cy})")
        lparam = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
        user32.PostMessageW(popup_hwnd, WM_MOUSEMOVE, 0, lparam)
        time.sleep(0.3)
        user32.PostMessageW(popup_hwnd, WM_LBUTTONDOWN, MK_LBUTTON,
                            lparam)
        time.sleep(0.15)
        user32.PostMessageW(popup_hwnd, WM_LBUTTONUP, 0, lparam)
        return True
    except Exception as e:
        if log is not None:
            log(f"m1: failed: {e!r}")
        return False


def _mn_selectitem_value(log=None):
    """MN_SELECTITEM verified at runtime from win32con.

    Returns the constant, or None when it cannot be verified.
    Cross-checks MN_GETHMENU == 0x1E1 (proven in our own code, so
    a win32con that disagrees there is not trusted). NEVER posts a
    remembered value: if win32con is missing or lacks the constant,
    M2 is skipped, not guessed.
    """
    try:
        import win32con
    except Exception as e:
        if log is not None:
            log(f"m2: win32con unavailable ({e!r}); MN_SELECTITEM "
                "unverified -- M2 skipped")
        return None
    geth = getattr(win32con, "MN_GETHMENU", None)
    sel = getattr(win32con, "MN_SELECTITEM", None)
    if log is not None:
        log(f"m2: win32con MN_GETHMENU={geth} MN_SELECTITEM={sel}")
    if geth != MN_GETHMENU or sel is None:
        if log is not None:
            log("m2: win32con values do not cross-check; M2 skipped")
        return None
    if sel != MN_SELECTITEM:
        if log is not None:
            log(f"m2: win32con MN_SELECTITEM={sel:#x} DISAGREES with "
                f"Opus 5.5 {MN_SELECTITEM:#x}; using win32con")
    return sel


def _menu_select_item(w32, popup_hwnd, target, log=None):
    """M2: post MN_SELECTITEM to the #32768 menu window, then
    VK_RETURN to execute. Tries the item POSITION index first,
    then the command ID (the message's wParam semantics are not
    documented well enough to trust one reading); selection is
    verified after each try via GetMenuState MF_HILITE. Returns
    True when a selection was confirmed and Return was posted; the
    caller checks done_fn. Raises _SilentFail (H6) when the item
    is DISABLED — an Enter there is a silent no-op, never a pick.
    """
    try:
        user32 = w32["user32"]
    except Exception:
        return False
    sel_msg = _mn_selectitem_value(log=log)
    if sel_msg is None:
        return False
    try:
        items = menu_dump(w32, popup_hwnd, log=log)
        # H7: exactly one normalized match, else refuse.
        want, err = menu_find_unique(items, target)
        if err:
            if log is not None:
                log(f"m2: {err}")
            return False
        hmenu = want["hmenu"]
        for label, wparam in (("index", want["index"]),
                              ("id", want["id"])):
            user32.PostMessageW(popup_hwnd, sel_msg, wparam, 0)
            time.sleep(0.3)
            state = user32.GetMenuState(hmenu, want["index"],
                                        MF_BYPOSITION)
            hilite = bool(state != 0xFFFFFFFF
                          and (state & MF_HILITE))
            if log is not None:
                log(f"m2: MN_SELECTITEM by {label}={wparam}: "
                    f"state=0x{state:08x} hilite={hilite}")
            if hilite:
                # H6: fail hard on a disabled item instead of
                # posting an Enter that does nothing. H7: re-read
                # the caption at this live position right before
                # Enter — the HMENU may have shifted since the dump.
                _assert_menu_item_enabled(w32, hmenu, want["index"],
                                          target, log=log)
                live = _reread_caption_at(w32, hmenu, want["index"],
                                          log=log)
                if live is None or not _menu_text_equal(live, target):
                    if log is not None:
                        log(f"m2: caption at live pos "
                            f"{want['index']} is {live!r}, not "
                            f"{target!r}; refusing Enter")
                    return False
                _post_key(w32, popup_hwnd, VK_RETURN)
                return True
        if log is not None:
            log("m2: neither index nor id selected the item")
        return False
    except _SilentFail:
        # H6: a disabled-item refusal is a HARD failure, not a
        # "try the next mechanism" signal — it must reach the
        # blind-run abort, not be swallowed into a False.
        raise
    except Exception as e:
        if log is not None:
            log(f"m2: failed: {e!r}")
        return False


def _mn_constants(log=None):
    """MN_* values: win32con when available, Opus 5.5 otherwise.

    Opus 5.5 (session f0a07fe9) gave MN_OPENHIERARCHY 0x01E3,
    MN_SELECTITEM 0x01E5 (wParam = item POSITION), MN_CANCELMENUS
    0x01E6, MN_BUTTONUP 0x01EF. win32con is the ground truth for
    the runner's build -- when it is available its values win and
    any discrepancy vs Opus is logged (a finding, not a silent
    override). Returns {selectitem, openhierarchy, buttonup,
    cancelmenus}.
    """
    opus = {"selectitem": MN_SELECTITEM, "openhierarchy":
            MN_OPENHIERARCHY, "buttonup": MN_BUTTONUP,
            "cancelmenus": MN_CANCELMENUS}
    try:
        import win32con
    except Exception as e:
        if log is not None:
            log(f"P1: win32con unavailable ({e!r}); using Opus 5.5 "
                f"MN_* values {opus}")
        return opus
    out = {}
    for key, attr in (("selectitem", "MN_SELECTITEM"),
                      ("openhierarchy", "MN_OPENHIERARCHY"),
                      ("buttonup", "MN_BUTTONUP"),
                      ("cancelmenus", "MN_CANCELMENUS")):
        v = getattr(win32con, attr, None)
        out[key] = v if v is not None else opus[key]
        if log is not None and v is not None and v != opus[key]:
            log(f"P1: win32con {attr}={v:#x} DISAGREES with Opus "
                f"5.5 {opus[key]:#x}; using win32con")
    if log is not None:
        log(f"P1: MN_* in use: {out}")
    return out


def _gui_thread_info(w32, tid, log=None):
    """(flags, hwnd_menu_owner) from GetGUIThreadInfo, or (None, None).

    flags carries GUI_INMENUMODE (0x4) and GUI_POPUPMENUMODE (0x10).
    """
    import ctypes
    try:
        user32 = w32["user32"]

        class GUITHREADINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong),
                        ("flags", ctypes.c_ulong),
                        ("hwndActive", ctypes.c_void_p),
                        ("hwndFocus", ctypes.c_void_p),
                        ("hwndCapture", ctypes.c_void_p),
                        ("hwndMenuOwner", ctypes.c_void_p),
                        ("hwndMoveSize", ctypes.c_void_p),
                        ("hwndCaret", ctypes.c_void_p)]
        user32.GetGUIThreadInfo.argtypes = [ctypes.c_ulong,
                                            ctypes.POINTER(GUITHREADINFO)]
        user32.GetGUIThreadInfo.restype = ctypes.c_bool
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        if not user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
            # Run 46910598003: the call returned FALSE for the whole
            # 3 s poll with no exception -- log the error code so
            # the cause (cross-desktop? bad tid?) is diagnosable.
            try:
                err = w32["kernel32"].GetLastError()
            except Exception:
                err = None
            if log is not None:
                log(f"GetGUIThreadInfo(tid={tid}) returned FALSE; "
                    f"GetLastError={err}")
            return None, None
        return info.flags, info.hwndMenuOwner
    except Exception as e:
        if log is not None:
            log(f"GetGUIThreadInfo failed: {e!r}")
        return None, None


def _wait_popup_mode(w32, owner_hwnd, timeout=0.5, log=None):
    """True when the app thread's GUI_POPUPMENUMODE bit is set.

    Polls GetGUIThreadInfo until the menu loop is in popup mode
    (Opus 5.5 P1 step 2). Logs the final flags + menu owner.

    Timeout is deliberately short (0.5 s): popup-mode is
    DIAGNOSTIC-only -- P1/P2 proceed regardless and verify via the
    highlight check -- and on the hidden desktop
    GetGUIThreadInfo never confirms it, so a long timeout was
    pure overhead (~2.5 s per menu pick, ~9 s per LP solve).
    0.5 s is ~5 polls at the 0.1 s interval, enough to catch the
    flag whenever it ever sets.
    """
    try:
        tid = w32["user32"].GetWindowThreadProcessId(owner_hwnd, None)
    except Exception as e:
        if log is not None:
            log(f"popup-mode wait: thread id failed: {e!r}")
        return False
    deadline = time.monotonic() + timeout
    flags = None
    owner = None
    while time.monotonic() < deadline:
        flags, owner = _gui_thread_info(w32, tid, log=log)
        if flags is not None and (flags & GUI_POPUPMENUMODE):
            break
        time.sleep(0.1)
    ok = flags is not None and bool(flags & GUI_POPUPMENUMODE)
    if log is not None:
        if flags is None:
            log("popup-mode wait: GetGUIThreadInfo returned nothing")
        else:
            log(f"popup-mode wait: flags=0x{flags:04x} "
                f"menu_owner={owner} popup_mode={ok}")
    return ok


def _enum_thread_windows(w32, tid):
    """[hwnd] owned by a thread (EnumThreadWindows). Never raises."""
    import ctypes
    try:
        user32 = w32["user32"]
        out = []

        @_WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                            ctypes.c_void_p)
        def cb(hwnd, _):
            try:
                out.append(hwnd)
            except Exception:
                pass
            return True

        user32.EnumThreadWindows.argtypes = [ctypes.c_ulong,
                                             ctypes.c_void_p,
                                             ctypes.c_void_p]
        user32.EnumThreadWindows.restype = ctypes.c_bool
        user32.EnumThreadWindows(tid, cb, None)
        return out
    except Exception:
        return []


def _top_menu_window(w32, tid, hmenu, log=None):
    """The thread's #32768 window whose MN_GETHMENU == hmenu.

    Opus 5.5 P1 step 3: find the top-level menu window by matching
    the known SOLVE HMENU. Returns None when no thread window
    matches. Never raises.
    """
    import ctypes
    try:
        user32 = w32["user32"]
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p]
        user32.SendMessageW.restype = ctypes.c_void_p
        for hwnd in _enum_thread_windows(w32, tid):
            try:
                if _w32_class(user32, hwnd) != "#32768":
                    continue
                if user32.SendMessageW(hwnd, MN_GETHMENU, 0, 0) == hmenu:
                    if log is not None:
                        log(f"top-menu: thread window {hwnd:#x} "
                            f"matches hmenu {hmenu:#x}")
                    return hwnd
            except Exception:
                continue
        return None
    except Exception:
        return None


def _menu_highlighted_index(w32, hmenu, count):
    """Index of the MF_HILITE item, or None (GetMenuState scan)."""
    try:
        user32 = w32["user32"]
        for i in range(max(0, count)):
            state = user32.GetMenuState(hmenu, i, MF_BYPOSITION)
            if state != 0xFFFFFFFF and (state & MF_HILITE):
                return i
        return None
    except Exception:
        return None


def invoke_or_click(wrapper, log=None, what="element"):
    """Click a UIA element WITHOUT moving the real mouse.

    Tries InvokePattern (.invoke()) first, then pywinauto's .click()
    (also pattern-based, no mouse movement). NEVER click_input()
    (real mouse = focus steal). Returns the method that worked
    ("invoke" / "click"). Raises on failure so the caller can record
    the step as failed. This is the E2/E3 click primitive.
    """
    try:
        wrapper.invoke()
        if log is not None:
            log(f"invoke {what}: InvokePattern OK")
        return "invoke"
    except Exception as e_inv:
        if log is not None:
            log(f"invoke {what}: InvokePattern failed ({e_inv!r}); "
                "trying .click()")
    try:
        wrapper.click()
        if log is not None:
            log(f"invoke {what}: .click() OK")
        return "click"
    except Exception as e_click:
        raise _SilentFail("invoke",
                          f"{what}: InvokePattern and .click() both "
                          f"failed: {e_click!r}") from e_click


# ---------------------------------------------------------------- launch
def launch_hidden_startupinfo(exe, log=None):
    """Launch TORA with STARTUPINFO SW_HIDE (proven in probe B2).

    The window is created hidden and processes all messages; it
    never becomes foreground. Returns the Popen object.
    """
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    # H2: STARTF_FORCEOFFFEEDBACK — spawning the worker must not
    # show the app-starting (hourglass) cursor on the user's
    # desktop while TORA starts (up to ~5 s on a cold launch).
    si.dwFlags |= STARTF_FORCEOFFFEEDBACK
    si.wShowWindow = SW_HIDE
    proc = subprocess.Popen([exe], cwd=os.path.dirname(exe),
                            startupinfo=si)
    if log is not None:
        log(f"launch: STARTUPINFO SW_HIDE pid={proc.pid}")
    return proc


def move_offscreen_noactivate(w32, hwnd, log=None):
    """Move a window off-screen and make it no-activate (E2).

    SetWindowPos to (-10000,-10000) + SW_SHOWNA (show without
    activating) + WS_EX_NOACTIVATE. The window is visible to UIA
    (off-screen, not hidden) but never on any monitor and never
    foreground. Returns True when the style stuck.
    """
    try:
        user32 = w32["user32"]
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, OFFSCREEN_X,
                            OFFSCREEN_Y, 0, 0,
                            SWP_NOSIZE | SWP_SHOWWINDOW | SWP_NOACTIVATE)
        ok = _set_noactivate(w32, hwnd)
        if log is not None:
            log(f"offscreen-noactivate hwnd={hwnd:#x} ok={ok}")
        return ok
    except Exception as e:
        if log is not None:
            log(f"offscreen-noactivate failed: {e!r}")
        return False


def create_hidden_desktop(w32, name=HIDDEN_DESKTOP_NAME, log=None):
    """CreateDesktop a hidden desktop (E3). Returns the HDESK or None.

    Window management only (same class as SW_HIDE/SetWindowPos) —
    no injection, no binary change. The desktop has no shell; a
    worker process runs on it via STARTUPINFO.lpDesktop.
    """
    import ctypes
    try:
        user32 = w32["user32"]
        kernel32 = w32["kernel32"]
    except Exception:
        if log is not None:
            log("CreateDesktop failed: no win32 context")
        return None
    try:
        user32.CreateDesktopW.argtypes = [ctypes.c_wchar_p,
                                          ctypes.c_wchar_p,
                                          ctypes.c_void_p,
                                          ctypes.c_ulong,
                                          ctypes.c_ulong,
                                          ctypes.c_void_p]
        user32.CreateDesktopW.restype = ctypes.c_void_p
        # DESKTOP_CREATEWINDOW 0x0002 | DESKTOP_READOBJECTS 0x0001 |
        # DESKTOP_WRITEOBJECTS 0x0080 | DESKTOP_SWITCHDESKTOP 0x0100
        access = 0x0002 | 0x0001 | 0x0080 | 0x0100
        hdesk = user32.CreateDesktopW(name, None, None, 0, access, None)
        if not hdesk:
            err = kernel32.GetLastError()
            if log is not None:
                log(f"CreateDesktop {name!r} failed, GetLastError={err}")
            return None
        if log is not None:
            log(f"CreateDesktop {name!r} ok hdesk={hdesk:#x}")
        return hdesk
    except Exception as e:
        if log is not None:
            log(f"CreateDesktop failed: {e!r}")
        return None


def _create_process_on_desktop(w32, cmdline, desktop_name, log=None):
    """CreateProcessW with STARTUPINFO.lpDesktop set (E3, Fix 12).

    subprocess.Popen(startupinfo=...) CANNOT do this: CPython's
    STARTUPINFO has no lpDesktop field, so si.lpDesktop is silently
    ignored and the child lands on the default desktop (run
    46898068895 proved it: the worker's TORA was foreground on the
    input desktop for the whole solve). A real CreateProcessW with
    a STARTUPINFOW carrying lpDesktop is the supported way to
    start a process on another desktop. Returns
    (hProcess, hThread, pid) or None.
    """
    import ctypes
    try:
        kernel32 = w32["kernel32"]
    except Exception:
        if log is not None:
            log("create-on-desktop failed: no win32 context")
        return None

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("lpReserved", ctypes.c_wchar_p),
            ("lpDesktop", ctypes.c_wchar_p),
            ("lpTitle", ctypes.c_wchar_p),
            ("dwX", ctypes.c_ulong),
            ("dwY", ctypes.c_ulong),
            ("dwXSize", ctypes.c_ulong),
            ("dwYSize", ctypes.c_ulong),
            ("dwXCountChars", ctypes.c_ulong),
            ("dwYCountChars", ctypes.c_ulong),
            ("dwFillAttribute", ctypes.c_ulong),
            ("dwFlags", ctypes.c_ulong),
            ("wShowWindow", ctypes.c_ushort),
            ("cbReserved2", ctypes.c_ushort),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", ctypes.c_void_p),
            ("hStdOutput", ctypes.c_void_p),
            ("hStdError", ctypes.c_void_p),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", ctypes.c_void_p),
            ("hThread", ctypes.c_void_p),
            ("dwProcessId", ctypes.c_ulong),
            ("dwThreadId", ctypes.c_ulong),
        ]

    try:
        kernel32.CreateProcessW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_bool, ctypes.c_ulong,
            ctypes.c_void_p, ctypes.c_wchar_p,
            ctypes.POINTER(STARTUPINFOW),
            ctypes.POINTER(PROCESS_INFORMATION)]
        kernel32.CreateProcessW.restype = ctypes.c_bool
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        si.lpDesktop = desktop_name
        # H2: STARTF_FORCEOFFFEEDBACK — no app-starting cursor on
        # the user's desktop while the worker (and TORA under it)
        # starts.
        si.dwFlags = STARTF_FORCEOFFFEEDBACK
        pi = PROCESS_INFORMATION()
        ok = kernel32.CreateProcessW(None, cmdline, None, None, False,
                                     0, None, None,
                                     ctypes.byref(si), ctypes.byref(pi))
        if not ok:
            err = kernel32.GetLastError()
            if log is not None:
                log(f"CreateProcessW on {desktop_name!r} failed, "
                    f"GetLastError={err}")
            return None
        kernel32.CloseHandle(pi.hThread)
        return (pi.hProcess, pi.hThread, pi.dwProcessId)
    except Exception as e:
        if log is not None:
            log(f"create-on-desktop failed: {e!r}")
        return None


def _tasklist_image(pid):
    """Image name (e.g. 'tora.exe') of a live pid via tasklist CSV,
    or None when the pid is gone / tasklist fails. Windows only.
    Never raises. Used to verify a kill by identity, so a reused
    pid (different image) cannot fake 'alive'."""
    if sys.platform != "win32" or not pid:
        return None
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}",
                            "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, timeout=15)
        for line in r.stdout.splitlines():
            parts = [p.strip().strip('"') for p in line.split('","')]
            if len(parts) >= 2 and parts[1].strip('"') == str(pid):
                return parts[0].strip('"')
    except Exception:
        pass
    return None


def _kill_process_tree(pid, log=None, timeout=5.0, image=None):
    """Kill a process tree, then verify it is gone (H3).

    Windows: taskkill /F /T /PID (kills the process AND its
    children — the blind tora.exe under a blind worker, or the
    blind worker itself). Afterwards the pid is polled via
    OpenProcess until it no longer exists (up to `timeout`).
    Returns (killed, verified, detail): killed is True when
    taskkill reported success, verified is True when the pid is
    gone, detail is taskkill's output (truncated) so a failure
    says WHY (v3 case 5: killed:false verified:false with no
    reason at all). When `image` is given (e.g. "tora.exe"),
    verification ALSO checks the image name: a pid that was
    reused by a different image counts as gone, so pid-reuse
    cannot fake "alive" — and a live pid with the WRONG image
    means the original is already dead. On Linux returns
    (False, False, "non-Windows") — the blind run cannot exist
    there anyway. Never raises.

    Gap (f): the old code called OpenProcess/CloseHandle via
    ctypes.windll.kernel32 with NO argtypes/restype, so on
    64-bit Windows the HANDLE return was truncated to c_int —
    a live process could read as "gone" (or vice versa). The
    declarations below are the fix.
    """
    if sys.platform != "win32" or not pid:
        return False, False, "non-Windows or no pid"
    killed = False
    detail = ""
    try:
        r = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, text=True, timeout=15)
        killed = r.returncode == 0
        detail = (r.stdout + r.stderr).strip()[:300]
        if log is not None:
            log(f"kill-tree pid={pid}: taskkill rc={r.returncode} "
                f"{detail[:200]}")
    except Exception as e:
        detail = f"taskkill failed: {e!r}"
        if log is not None:
            log(f"kill-tree pid={pid} failed: {e!r}")
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [wintypes.DWORD,
                                         wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            h = kernel32.OpenProcess(0x0400, False, pid)  # QUERY_INFO
            if not h:
                return killed, True, detail or "pid gone (OpenProcess)"
            kernel32.CloseHandle(h)
            if image is not None:
                live = _tasklist_image(pid)
                if live is None:
                    return killed, True, detail or "pid gone (tasklist)"
                if live.lower() != image.lower():
                    return killed, True, (
                        f"pid {pid} now runs {live!r}, not {image!r} "
                        f"(original dead; pid reused)")
            time.sleep(0.2)
        live = _tasklist_image(pid)
        return killed, False, (
            detail or f"pid {pid} still alive"
            + (f" as {live!r}" if live else ""))
    except Exception as e:
        return killed, False, detail or f"verify failed: {e!r}"


def _process_exited(w32, hprocess):
    """True when the handle's process has exited (WAIT_OBJECT_0)."""
    try:
        return w32["kernel32"].WaitForSingleObject(hprocess, 0) == 0
    except Exception:
        return False


def _terminate_process(w32, hprocess):
    try:
        w32["kernel32"].TerminateProcess(hprocess, 1)
    except Exception:
        pass


def _desktop_name(user32, hdesk):
    """Desktop NAME (e.g. "Default") for a desktop handle, or None.

    Uses GetUserObjectInformationW(UOI_NAME). Allocates no handle
    and closes nothing — the handle is only read. Never raises
    (fake/partial win32 in unit tests returns None).
    """
    import ctypes
    try:
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_ulong(0)
        ok = user32.GetUserObjectInformationW(
            hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed))
        if ok:
            return buf.value or None
        return None
    except Exception:
        return None


# Case 17 (full 200, run 47014417109): bounded retries for a
# worker result that is empty or half-written; a persistent
# failure is a structured _SilentFail (with size + head bytes),
# never a bare JSONDecodeError (diag 17-036-lp).
RESULT_READ_TRIES = 5
RESULT_READ_RETRY_S = 0.5


def _read_worker_result(result_path, log=None, tries=RESULT_READ_TRIES,
                        retry_s=RESULT_READ_RETRY_S):
    """Read the E3 worker's result JSON (robust). Returns the dict.

    The worker writes atomically now (see _write_result_atomic),
    so a visible file is normally complete; the retries cover a
    worker killed mid-write and exotic filesystem lag. Raises
    _SilentFail with the file size + first bytes on persistent
    failure, so the probe can adjudicate it as a worker failure.
    """
    last_err = None
    size = None
    head = b""
    for attempt in range(1, tries + 1):
        try:
            size = os.path.getsize(result_path)
            with open(result_path, encoding="utf-8") as f:
                payload = json.load(f)
            if not isinstance(payload, dict):
                raise ValueError("result JSON is not an object")
            return payload
        except (OSError, ValueError) as e:
            last_err = e
            try:
                with open(result_path, "rb") as f:
                    head = f.read(80)
            except OSError:
                head = b""
            if attempt < tries:
                if log is not None:
                    log(f"worker result read attempt {attempt} "
                        f"failed ({e!r}); retrying")
                time.sleep(retry_s)
    raise _SilentFail("e3", "worker result unreadable after "
                            f"{tries} tries (size={size}, "
                            f"head={head!r}): {last_err!r}")


def _write_result_atomic(path, payload):
    """Write the worker result JSON atomically (tmp + os.replace).

    Case 17 (diag 17-036-lp): the launcher breaks out of its wait
    loop as soon as the result file EXISTS — with a direct open()
    + json.dump() the file is observable while still empty, so a
    fast launcher read fails with JSONDecodeError. After an atomic
    rename, existence implies completeness.
    """
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def close_hidden_desktop(w32, hdesk, log=None, retries=3):
    """CloseDesktop with bounded retries. Returns (ok, attempts).

    Case 17: the close runs in _run_e3_worker's finally after the
    worker has exited, but window destruction can lag process exit
    by a moment — a first CloseDesktop can fail while TORA windows
    still exist on the desktop. Retry briefly and LOG every
    attempt: the old code swallowed the result, so a failing close
    was invisible (and a failing close leaks the desktop handle).
    """
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            ok = bool(w32["user32"].CloseDesktop(hdesk))
        except Exception as e:
            ok = False
            last_err = e
        if ok:
            if log is not None:
                log(f"CloseDesktop ok=True attempt={attempt}")
            return True, attempt
        try:
            last_err = w32["kernel32"].GetLastError()
        except Exception:
            pass
        if log is not None:
            log(f"CloseDesktop ok=False attempt={attempt} "
                f"err={last_err!r}")
        if attempt < retries:
            time.sleep(0.5)
    return False, retries

# ---------------------------------------------------------------- dialogs
# H13: a MsgBox / error dialog on the HIDDEN desktop blocks TORA
# invisibly — the blind run used to hang until the outer timeout
# with no diagnosis. This watchdog polls the worker's own desktop
# for #32770 dialogs owned by the tora pid and turns a persistent
# one into a structured _SilentFail (title + texts) at the next
# step boundary, instead of a silent hang. The expected dialogs
# ("Open" file dialog, "Save?") are excluded by title.
_HIDDEN_DIALOG_IGNORE_TITLES = ("Open", "Save?")
_HIDDEN_DIALOG_ERROR_RE = re.compile(
    r"run-time error|error|overflow|infeasible|unbounded|"
    r"does not match|not found|failed|invalid",
    re.IGNORECASE)


def _scan_hidden_dialog_errors(w32, tora_pid):
    """Error text of any unexpected #32770 dialog of tora_pid.

    Returns a structured string ("<title>: <texts>") for the
    first dialog that looks like an error (has a vbTora98 child
    or error-like title/text), else None. Expected dialogs
    ("Open", "Save?") are skipped. Never raises.
    """
    try:
        for hwnd, title, cls in _enum_top_raw(w32, tora_pid):
            if cls != "#32770":
                continue
            if title in _HIDDEN_DIALOG_IGNORE_TITLES:
                continue
            texts = [t for (_h, _c, t)
                     in _descendants_raw(w32, hwnd) if t]
            has_vb = any(_c == "vbTora98" for (_h, _c, _t)
                         in _descendants_raw(w32, hwnd))
            blob = " ".join([title] + texts)
            if has_vb or _HIDDEN_DIALOG_ERROR_RE.search(blob):
                detail = " | ".join(texts) if texts else "(no text)"
                return f"{title or '#32770'}: {detail}"
        return None
    except Exception:
        return None


class _HiddenDialogWatchdog:
    """Poll for unexpected #32770 dialogs of the tora pid (H13).

    Runs on a thread while the blind flow runs; check() raises
    _SilentFail with the dialog's title + texts once a dialog has
    persisted >= `persist_s` (transients under that are ignored).
    Linux-safe: start() is a no-op without a win32 context.
    """

    def __init__(self, w32, tora_pid, persist_s=2.0, interval=0.5):
        self._w32 = w32
        self.tora_pid = tora_pid
        self.persist_s = persist_s
        self.interval = interval
        self._stop = threading.Event()
        self._thread = None
        self._first_seen = {}  # dialog text -> monotonic t
        self.error = None

    def start(self):
        if self._w32 is None or not self.tora_pid:
            return False

        def _poll():
            while not self._stop.is_set():
                try:
                    err = _scan_hidden_dialog_errors(self._w32,
                                                     self.tora_pid)
                except Exception:
                    err = None
                if err:
                    now = time.monotonic()
                    first = self._first_seen.setdefault(err, now)
                    if self.error is None and \
                            now - first >= self.persist_s:
                        self.error = err
                self._stop.wait(self.interval)

        self._thread = threading.Thread(target=_poll, daemon=True,
                                        name="hidden-dialog-watchdog")
        self._thread.start()
        return True

    def check(self):
        if self.error is not None:
            raise _SilentFail("hidden-dialog",
                              "TORA showed an error dialog on the "
                              f"hidden desktop: {self.error}")

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        # Case 17: same cycle-breaking as FocusSampler.stop —
        # the poll loop closes over self.
        self._thread = None


# ---------------------------------------------------------------- validation
# H3/H4/H5/H8 — print-file validation beyond the driver's
# feasibility+objective check. All pure (Linux-testable); the
# blind flow calls them from _parse_and_validate. They raise
# ValueError on a mismatch — a misread fails loudly instead of
# reaching the user — and return evidence dicts on success.
MODEL_HEADER = {
    # Grounded in the parsers' own docstrings / real printouts:
    # LP fixture ("LINEAR PROGRAM -- ORIGINAL DATA"), transport
    # ("TRANSPORTATION MODEL OUTPUT SUMMARY"), game ("TWO-PERSON
    # ZERO-SUM GAME"), network ("MINIMAL SPANNING TREE --
    # OUTPUT SUMMARY"), shortest ("SHORTEST ROUTES -- FLOYD'S
    # OUTPUT SUMMARY"), flow ("MAXIMUM FLOW -- OUTPUT SUMMARY"),
    # queuing ("QUEUEING OUTPUT ANALYSIS"). IP prints a B&B
    # summary; it also carries the LP header when the relaxation
    # is shown, so either marker is accepted.
    "lp": ("LINEAR PROGRAM",),
    "ip": ("LINEAR PROGRAM", "B&B"),
    "transport": ("TRANSPORTATION MODEL",),
    "game": ("ZERO-SUM GAME",),
    "network": ("MINIMAL SPANNING TREE",),
    "shortest": ("SHORTEST ROUTES",),
    "flow": ("MAXIMUM FLOW",),
    "queuing": ("QUEUEING OUTPUT ANALYSIS",),
}


def _check_model_type(raw, solve_mode):
    """The print must be for the REQUESTED model (H8).

    Compares the print's model header against the requested
    solve_mode — never against TORA's echo of the mode. A
    Transport printout answering an LP request fails here even
    when its numbers would validate against some other problem.
    Raises ValueError when the header is absent.
    """
    headers = MODEL_HEADER.get(solve_mode, ())
    if headers and not any(h in raw for h in headers):
        raise ValueError(
            f"model-type mismatch: printout for solve_mode "
            f"{solve_mode!r} has none of the expected headers "
            f"{list(headers)} — the wrong TORA model answered")
    return {"model_header": next((h for h in headers if h in raw),
                                 None)}


def _numbers_multiset_contains(pool, expected, tol=0.005):
    """True when every expected number occurs in pool (with counts).

    Greedy consumption with tolerance: TORA prints 2 decimals,
    so 5.0 matches 5.00. A leftover pool is fine (the echo also
    carries headers/dates); a missing expected value is not.
    """
    rest = list(pool)
    for want in expected:
        hit = None
        for i, got in enumerate(rest):
            if abs(got - want) <= tol:
                hit = i
                break
        if hit is None:
            return False
        rest.pop(hit)
    return True


def _numbers_multiset_contains_min_retry(pool, expected, n_obj,
                                           tol=0.005):
    """Minimize-only last-resort echo match (Opus #14 B1).

    Returns "uniform-negation" or "first-minus-lost" when the pool
    matches, else None. The caller gates on sense == "Minimize".

    Accepts the objective coefficients iff EITHER:
      (i) uniform negation: the pool contains -c for every objective
          coefficient c (signed-exact as a multiset) — TORA printing
          a minimization as the max of -z; or
      (ii) first-minus-lost: the pool contains abs(c0) for the FIRST
          objective coefficient c0 < 0 and the remaining objective
          coefficients signed-exact. Live proof (min-ip prints):
          the sense word "Minimize" overlaps the objective row and
          displaces the minus of the first coefficient only — the
          print reads "e5.00" for -5.00 while -4.00 stays intact.
    Constraints / RHS / bounds (expected[n_obj:]) stay signed-exact
    in both branches. Greedy consumption, same tolerance as
    _numbers_multiset_contains.

    Strictly tighter than the per-coefficient absolute match this
    replaces (Opus #14 B1): a mixed-sign objective with one flipped
    coefficient (3x1-2x2 vs 3x1+2x2) fails both branches, a minus
    gained on the first coefficient fails branch (ii), and a
    Maximize problem never reaches this matcher at all.
    """
    neg = [-v for v in expected[:n_obj]] + list(expected[n_obj:])
    if _numbers_multiset_contains(pool, neg, tol):
        return "uniform-negation"
    if n_obj >= 1 and expected[0] < 0:
        first_lost = [abs(expected[0])] + list(expected[1:])
        if _numbers_multiset_contains(pool, first_lost, tol):
            return "first-minus-lost"
    return None


def _numbers_missing_count(pool, expected, tol=0.005):
    """How many expected numbers have no match in pool (greedy,
    same tolerance as _numbers_multiset_contains). Used by the
    echo fallback to count values recovered outside ORIGINAL
    DATA."""
    rest = list(pool)
    missing = 0
    for want in expected:
        hit = None
        for i, got in enumerate(rest):
            if abs(got - want) <= tol:
                hit = i
                break
        if hit is None:
            missing += 1
        else:
            rest.pop(hit)
    return missing


def _echo_numbers(section):
    """Floats in an echoed-input section, minus spurious digits.

    Variable labels ("x1:", "x2:") and constraint indices
    ("( 1)", "( 2)") carry digits that are NOT data — leaving
    them in the pool could mask a genuinely missing value (the
    "1" in "x1" standing in for a missing coefficient 1.00).
    Everything else in the section is a printed number.
    Locale-aware (id-ID, case 10): TORA prints "1,50" for 1.50
    under an id-ID locale, so the tokeniser is the driver's
    comma-decimal _NUM and values go through _f.
    """
    clean = re.sub(r"x\d+\s*:", " ", section)
    clean = re.sub(r"\(\s*\d+\)", " ", clean)
    clean = re.sub(r"x\d+", " ", clean)
    # A token _f cannot convert is skipped, not raised: two wide
    # objective coefficients can merge under the vertical sense
    # word ("0,0040000,00" from 50000,00 + 40000,00). Skipping it
    # leaves the value missing from the pool, so the caller's
    # whole-print re-check (Case 7) decides, as for any garble.
    out = []
    for x in re.findall(_NUM, clean):
        try:
            out.append(_f(x))
        except ValueError:
            continue
    return out


def _load_problem(solve_mode, problem_path):
    if solve_mode == "ip":
        return IPProblem.from_file(problem_path)
    if solve_mode == "transport":
        return TransportProblem.from_file(problem_path)
    if solve_mode == "game":
        return GameProblem.from_file(problem_path)
    if solve_mode in ("network", "shortest", "flow"):
        return NetworkProblem.from_file(problem_path)
    if solve_mode == "queuing":
        return QueuingProblem.from_file(problem_path)
    return LPProblem.from_file(problem_path)


def _check_input_echo(raw, solve_mode, problem_path):
    """TORA's echoed input must match the REQUEST (H3/H4).

    The print file echoes the input in its ORIGINAL DATA section
    (LP fixture: Title + objective row + constraint rows). A
    stale file from solve A answering request B fails here even
    when B's validator would accept A's numbers (same
    constraints, different objective — Opus case 1). Raises
    ValueError on a mismatch. Returns evidence describing what
    was checked; modes whose printout does not echo the full
    input (network/shortest/flow list only the SELECTED
    edges/routes) check the title + model header only, and say so.
    """
    problem = _load_problem(solve_mode, problem_path)
    evidence = {"title": None, "numeric": None}
    titles = re.findall(r"(?m)^\s*Title:\s*(.*?)\s*$", raw)
    if titles:
        for t in titles:
            if t != problem.title:
                raise ValueError(
                    f"input-echo mismatch: printout Title is "
                    f"{t!r} but the request was {problem.title!r}")
        evidence["title"] = f"matched {problem.title!r}"
    else:
        # Game prints carry no Title line (GAME-SOLVE4 sample) —
        # the title check is vacuous there, not a failure.
        evidence["title"] = "no Title line in printout (mode prints none)"
    section = None
    m = re.search(r"ORIGINAL DATA", raw)
    if m:
        end = raw.find("OUTPUT SUMMARY", m.start())
        section = raw[m.start(): end if end >= 0 else len(raw)]
    if solve_mode in ("lp", "ip"):
        if section is None:
            evidence["numeric"] = ("skipped: no ORIGINAL DATA "
                                   "section in printout")
            return evidence
        problem._defaults()
        pool = _echo_numbers(section)
        expected = list(problem.objective)
        for con in problem.constraints:
            expected.extend(con.coeffs)
            expected.append(con.rhs)
        for lo in problem.lower_bounds or []:
            expected.append(float(lo))
        for hi in problem.upper_bounds or []:
            if hi != "infinity":
                expected.append(float(hi))
        if not _numbers_multiset_contains(pool, expected):
            # Case 7 (v3): wide numbers in ORIGINAL DATA garble
            # by print-column overlap ("100.00" reads as "e0.00")
            # while the same values appear intact in OUTPUT
            # SUMMARY / Sensitivity. Re-check the whole print
            # before rejecting; pass only if EVERY expected value
            # is recovered there, and say so in the evidence.
            whole_pool = _echo_numbers(raw)
            if not _numbers_multiset_contains(whole_pool, expected):
                # Opus #13 S1 follow-on (live proof, run
                # 47098549182): the sense word garbles over the
                # objective row and displaces the minus of a
                # NEGATIVE objective coefficient -- the min print
                # reads "e5.00" for -5.00, so NO minimization
                # print with a negative first objective
                # coefficient can ever match its signed values.
                # Last resort, Minimize-only (Opus #14 B1): accept
                # the objective EITHER uniformly negated (TORA
                # printing min as max of -z) OR with only the
                # FIRST coefficient's minus lost (live proof: the
                # print reads "e5.00   -4.00" -- the second
                # coefficient stays signed). Constraints / RHS /
                # bounds stay exact, against the ORIGINAL DATA
                # part ONLY (cut before the B&B TREE / OUTPUT
                # SUMMARY -- the tree's optimum variables, "x1
                # = 3", would otherwise pollute the pool and let
                # a wrong objective pass). A per-coefficient
                # absolute match is NOT used here: it would also
                # accept a mixed-sign objective with one flipped
                # coefficient, i.e. a wrong print for this
                # problem. (A detached "-" was considered as
                # extra evidence of the garbling, but the print
                # headers themselves contain "--", so it proves
                # nothing and is not used.)
                echo_end = len(section)
                for marker in ("INTEGER PROGRAMMING B&B TREE",
                               "OUTPUT SUMMARY"):
                    i = section.find(marker)
                    if i >= 0:
                        echo_end = min(echo_end, i)
                echo_pool = _echo_numbers(section[:echo_end])
                # Opus #14 B1: the retry runs only for Minimize
                # (unknown sense fails closed, like the S1 gate);
                # a Maximize print never reaches the matcher, so a
                # uniformly negated Maximize objective cannot pass.
                branch = None
                if getattr(problem, "sense", None) == "Minimize":
                    branch = _numbers_multiset_contains_min_retry(
                        echo_pool, expected, len(problem.objective))
                if branch is not None:
                    if branch == "uniform-negation":
                        how = ("objective matched by uniform "
                               "negation")
                    else:
                        how = ("objective matched by first-"
                               "coefficient minus-lost")
                    evidence["numeric"] = (
                        "ORIGINAL DATA garbled (sense word "
                        "displaced the minus of a negative "
                        "objective coefficient): " + how +
                        ", constraints / RHS / bounds exact")
                    return evidence
                raise ValueError(
                    "input-echo mismatch: the ORIGINAL DATA numbers "
                    "do not contain the requested objective / "
                    "constraint / bound values — the printout is not "
                    "for this problem (whole-print re-check also "
                    "failed)")
            recovered = _numbers_missing_count(pool, expected)
            evidence["numeric"] = (
                f"ORIGINAL DATA garbled (print-column overlap): "
                f"{recovered} of {len(expected)} values recovered "
                f"from the whole printout")
            return evidence
        evidence["numeric"] = (f"ORIGINAL DATA multiset matched "
                               f"({len(expected)} values)")
    elif solve_mode == "transport":
        if section is None:
            evidence["numeric"] = ("skipped: no ORIGINAL DATA "
                                   "section in printout")
            return evidence
        pool = _echo_numbers(section)
        expected = [c for row in problem.costs for c in row]
        expected.extend(problem.supply)
        expected.extend(problem.demand)
        if not _numbers_multiset_contains(pool, expected):
            raise ValueError(
                "input-echo mismatch: the ORIGINAL DATA numbers "
                "do not contain the requested costs / supplies / "
                "demands")
        evidence["numeric"] = (f"ORIGINAL DATA multiset matched "
                               f"({len(expected)} values)")
    elif solve_mode == "game":
        head = raw.split("Optimal Solution")[0]
        pool = [_f(x) for x in re.findall(_NUM, head)]
        expected = [v for row in problem.payoffs for v in row]
        if not _numbers_multiset_contains(pool, expected):
            raise ValueError(
                "input-echo mismatch: the printed payoff table "
                "does not contain the requested payoffs")
        evidence["numeric"] = (f"payoff multiset matched "
                               f"({len(expected)} values)")
    elif solve_mode == "queuing":
        sc = problem.scenarios[0]
        pool = [_f(x) for x in re.findall(_NUM, raw)]
        expected = [float(sc[0]), float(sc[1]), float(sc[2])]
        if not _numbers_multiset_contains(pool, expected):
            raise ValueError(
                "input-echo mismatch: the printout does not contain "
                "the requested lambda / mu / servers")
        evidence["numeric"] = "scenario-1 values present"
    else:
        evidence["numeric"] = ("not applicable: this mode's printout "
                               "lists only the selected edges/routes, "
                               "not the full input")
    return evidence


def parse_lp_sensitivity(raw):
    """Dual prices + reduced costs from the Sensitivity Analysis (H5).

    TORA prints, per constraint, "N (<) RHS MinRHS MaxRHS Dual
    Price" and, per variable, "xN: Name CurObj MinObj MaxObj
    ReducedCost" (real LP fixture: duals 0.75/0.50/0.00/0.00,
    reduced costs 0.00/0.00). Returns {"dual_prices": {i: float},
    "reduced_costs": {name: float}} or None when the section is
    absent. Never raises.
    """
    try:
        i = raw.find("Sensitivity Analysis")
        if i < 0:
            return None
        section = raw[i:]
        duals, rcs = {}, {}
        for line in section.splitlines():
            m = re.match(
                r"\s*(\d+)\s*\(([<>=])\)\s+(" + _NUM + r")\s+"
                r"(" + _NUM + r"|infinity)\s+"
                r"(" + _NUM + r"|infinity)\s+(" + _NUM + r")\s*$",
                line)
            if m:
                duals[int(m.group(1))] = _f(m.group(6))
                continue
            m = re.match(
                r"\s*x\d+:\s*([A-Za-z_][A-Za-z0-9_ ]*?)\s+"
                r"(" + _NUM + r")\s+(" + _NUM + r"|infinity)\s+"
                r"(" + _NUM + r"|infinity)\s+(" + _NUM + r")\s*$",
                line)
            if m:
                rcs[m.group(1).strip()] = _f(m.group(5))
        if not duals and not rcs:
            return None
        return {"dual_prices": duals, "reduced_costs": rcs}
    except Exception:
        return None


def validate_lp_optimality(problem, parsed, raw, tol=0.01):
    """Prove an LP optimum is OPTIMAL, not just feasible (H5).

    Feasibility + z == c.x (the driver's validate_solution) is
    satisfied by ANY feasible vertex whose printed z matches —
    e.g. an intermediate tableau read as the final one (Opus
    case 7: an 8-tableau Klee-Minty run). This checks the KKT
    conditions from the dual prices TORA itself prints in the
    Sensitivity Analysis: dual-sign per constraint sense,
    complementary slackness y_i * slack_i == 0, reduced-cost
    sign (with the finite-upper-bound exception: a variable at
    its upper bound may carry a reduced cost of the "wrong"
    sign, absorbed by the bound dual), x_j * rc_j == 0 off the
    bound, and strong duality b^T y == z when no bound dual is
    active. Reduced costs are RECOMPUTED from the request's
    objective (rc_j = c_j - sum_i a_ij * y_i) with the print's
    dual prices — the printed reduced costs belong to the
    print's own objective and are not trusted (a wrong request
    objective otherwise passes when the echo check falls back
    to the position-blind whole-print re-check, Case 7).
    Tolerances are widened by the 2-decimal print
    rounding (0.005 per printed dual price). Raises ValueError
    on any violation; returns evidence on success. Requires the
    Sensitivity Analysis section — its absence is itself a
    failure (optimality cannot be proved without it).
    """
    problem._defaults()
    sens = parse_lp_sensitivity(raw)
    if sens is None:
        raise ValueError(
            "LP optimality check: no Sensitivity Analysis section "
            "in the printout — dual prices unavailable, optimality "
            "cannot be proved")
    duals = sens["dual_prices"]
    rcs = sens["reduced_costs"]
    ncons = len(problem.constraints)
    if sorted(duals) != list(range(1, ncons + 1)):
        raise ValueError(
            "LP optimality check: dual prices missing for some "
            f"constraints (have {sorted(duals)}, need 1..{ncons})")
    # Recomputed reduced costs from the REQUEST's objective and
    # the print's dual prices (see docstring): trusting the
    # printed reduced costs lets a wrong request objective pass
    # (request (20000, 100000) on the A-B print: printed rc
    # 0,0, recomputed [-30000, 60000] — not dual-feasible).
    # This runs AFTER the dual-completeness check above: a
    # missing dual must raise ValueError, not KeyError.
    rc_recomputed = {}
    for j, name in enumerate(problem.var_names):
        rc_recomputed[name] = (
            problem.objective[j]
            - sum(con.coeffs[j] * duals[i + 1]
                  for i, con in enumerate(problem.constraints)))
    variables = parsed.get("variables", {})
    xs = [variables.get(name, 0.0) for name in problem.var_names]
    z = parsed.get("objective_value")
    if z is None:
        raise ValueError("LP optimality check: no objective value")
    maximize = problem.sense == "Maximize"
    errors = []
    # (1) Dual sign per constraint sense (TORA prints shadow
    # prices: dy = dz/db).
    for i, con in enumerate(problem.constraints, start=1):
        y = duals[i]
        if con.sense == "<=" and maximize and y < -tol:
            errors.append(f"dual price y{i}={y} < 0 for a <="
                          " constraint of a max problem")
        if con.sense == ">=" and maximize and y > tol:
            errors.append(f"dual price y{i}={y} > 0 for a >="
                          " constraint of a max problem")
        if con.sense == "<=" and not maximize and y > tol:
            errors.append(f"dual price y{i}={y} > 0 for a <="
                          " constraint of a min problem")
        if con.sense == ">=" and not maximize and y < -tol:
            errors.append(f"dual price y{i}={y} < 0 for a >="
                          " constraint of a min problem")
    # (2) Complementary slackness on the constraints (slacks
    # computed from x, not from TORA's printed slack column,
    # whose trailing '-' sign is ambiguous in the print file).
    for i, con in enumerate(problem.constraints, start=1):
        lhs = sum(a * x for a, x in zip(con.coeffs, xs))
        if con.sense == "<=":
            slack = con.rhs - lhs
        elif con.sense == ">=":
            slack = lhs - con.rhs
        else:
            slack = 0.0
        tol_cs = tol + 0.005 * abs(slack)
        if abs(duals[i] * slack) > tol_cs:
            errors.append(f"complementary slackness violated at "
                          f"constraint {i}: y={duals[i]}, "
                          f"slack={slack:.4f}")
    # (3) Reduced costs: sign, and x_j * rc_j == 0 off a finite
    # upper bound (a variable AT its upper bound may carry a
    # reduced cost of the "wrong" sign — the bound dual absorbs
    # it, so neither the sign nor the product is enforced there).
    bound_active = False
    for j, name in enumerate(problem.var_names):
        rc = rc_recomputed[name]
        hi = problem.upper_bounds[j] if problem.upper_bounds else \
            "infinity"
        at_ub = hi != "infinity" and abs(xs[j] - float(hi)) <= tol
        if at_ub and abs(rc) > tol:
            bound_active = True
            continue
        tol_rc = tol + 0.005 * sum(abs(a) for a in
                                   [c.coeffs[j] for c in
                                    problem.constraints])
        if maximize and rc > tol_rc:
            errors.append(f"reduced cost of {name} is {rc} > 0 "
                          "for a max problem (dual-infeasible)")
        if not maximize and rc < -tol_rc:
            errors.append(f"reduced cost of {name} is {rc} < 0 "
                          "for a min problem (dual-infeasible)")
        if abs(xs[j] * rc) > tol_rc * max(1.0, abs(xs[j])):
            errors.append(f"complementary slackness violated for "
                          f"{name}: x={xs[j]}, reduced cost={rc}")
    # (4) Strong duality b^T y == z — only when no bound dual is
    # active (an active bound dual contributes terms the printed
    # constraint duals do not carry).
    dual_obj = sum(duals[i + 1] * con.rhs for i, con in
                   enumerate(problem.constraints))
    tol_sd = tol + 0.005 * sum(abs(con.rhs) for con in
                               problem.constraints)
    strong_duality = None
    if not bound_active:
        if abs(dual_obj - z) > tol_sd:
            errors.append(f"strong duality violated: b.y={dual_obj:.4f} "
                          f"!= z={z}")
        strong_duality = round(dual_obj, 4)
    if errors:
        raise ValueError("LP optimality check failed: "
                         + "; ".join(errors))
    return {"dual_prices": duals, "reduced_costs": rc_recomputed,
            "reduced_costs_printed": rcs,
            "dual_objective": strong_duality,
            "bound_dual_active": bound_active}


def _ip_var_bounds(problem):
    """(los, his) for brute force, or None when underivable (H5).

    A finite upper bound is taken as-is; an "infinity" upper is
    derived only from <= constraints whose OTHER coefficients are
    all >= 0 (then the other terms are minimal at their lower
    bounds, so the bound is sound). Anything else -> None
    (brute force is skipped with a recorded reason, never run on
    a wrong box).
    """
    problem._defaults()
    n = problem.nvars
    los = [float(x) for x in problem.lower_bounds]
    his = []
    for j in range(n):
        ub = problem.upper_bounds[j]
        if ub != "infinity":
            his.append(float(ub))
            continue
        best = None
        for con in problem.constraints:
            if con.sense != "<=":
                continue
            if con.coeffs[j] <= 0:
                continue
            if any(con.coeffs[k] < 0 for k in range(n) if k != j):
                continue
            others = sum(con.coeffs[k] * los[k] for k in range(n)
                         if k != j)
            rem = con.rhs - others
            if rem < 0:
                continue
            cand = rem / con.coeffs[j]
            best = cand if best is None else min(best, cand)
        if best is None:
            return None
        his.append(best)
    return los, his


def validate_ip_bruteforce(problem, parsed, max_combos=200000,
                           tol=0.01):
    """Brute-force an IP optimum for small instances (H5).

    Enumerates every integer point in the derived box, checks
    feasibility + integrality, and requires TORA's z to equal the
    best feasible integer z. Raises ValueError when a better
    feasible integer point exists or TORA's point is infeasible /
    non-integer. Returns evidence; {"checked": False} with a
    reason when the instance is not enumerable (non-integer
    variables, underivable bounds, or > max_combos points) — the
    caller records the skip, it is not a pass.
    """
    problem._defaults()
    if any(f != "y" for f in (problem.integer_flags or [])):
        return {"checked": False,
                "reason": "mixed-integer variables present"}
    bounds = _ip_var_bounds(problem)
    if bounds is None:
        return {"checked": False,
                "reason": "finite upper bounds underivable from "
                          "the constraints"}
    los, his = bounds
    ranges = []
    total = 1
    for lo, hi in zip(los, his):
        r = range(int(math.ceil(lo)),
                  int(math.floor(hi)) + 1)
        if len(r) == 0:
            return {"checked": False,
                    "reason": "empty derived box (infeasible bounds)"}
        total *= len(r)
        ranges.append(r)
        if total > max_combos:
            return {"checked": False,
                    "reason": f"{total}+ combinations exceed the "
                              f"{max_combos} cap"}
    maximize = problem.sense == "Maximize"
    best_z, best_x = None, None
    for xs in itertools.product(*ranges):
        ok = True
        for con in problem.constraints:
            lhs = sum(a * x for a, x in zip(con.coeffs, xs))
            if con.sense == "<=" and lhs > con.rhs + tol:
                ok = False
                break
            if con.sense == ">=" and lhs < con.rhs - tol:
                ok = False
                break
            if con.sense == "=" and abs(lhs - con.rhs) > tol:
                ok = False
                break
        if not ok:
            continue
        z = sum(c * x for c, x in zip(problem.objective, xs))
        if best_z is None or (maximize and z > best_z) or \
                (not maximize and z < best_z):
            best_z, best_x = z, xs
    if best_z is None:
        raise ValueError("IP brute-force: no feasible integer point "
                         "exists, but TORA reported an optimum")
    variables = parsed.get("variables", {})
    xs = [variables.get(name, 0.0) for name in problem.var_names]
    for j, x in enumerate(xs):
        if abs(x - round(x)) > tol:
            raise ValueError("IP brute-force: TORA's "
                             f"{problem.var_names[j]}={x} is not "
                             "integer")
    z = parsed.get("objective_value")
    if z is None or abs(z - best_z) > max(tol, 1e-6 * abs(best_z)):
        raise ValueError(
            f"IP brute-force: TORA z={z} != brute-force optimum "
            f"z={best_z} at {best_x}")
    return {"checked": True, "combos": total, "best_z": best_z,
            "best_x": list(best_x)}


# ---------------------------------------------------------------- driver
class SilentToraDriver:
    """Silent solves of real TORA: no clicks on the user's screen.

    Strategies:
      "e2" — off-screen + no-activate + LockSetForegroundWindow.
      "e3" — hidden-desktop worker (this process is the launcher;
             the solve runs in a worker on the hidden desktop).
      "e3-worker" — the worker side of E3: runs on the hidden
             desktop, windows visible there, patterns only.
    The visible driver (ToraDriver.solve_lp_file) is the automatic
    fallback: one retry on any blind failure, logged; a second
    failure raises loudly. The visible driver is never modified by
    this module — it is only called.
    """

    def __init__(self, tora_path=None, workdir=None, log=None,
                 strategy="e2", user_hwnd=None, debug_shots=False,
                 menu_mech=None, printer_name=None, output_shot=False):
        self.tora_path = tora_path
        self.workdir = workdir or os.getcwd()
        self.log = log or (lambda *a: None)
        self.strategy = strategy
        self.menu_mech = menu_mech
        self.user_hwnd = user_hwnd
        self.debug_shots = debug_shots
        # Opt-in: silent shot of the LP/IP output screen (see the
        # "output-shot" hook in _blind_flow). Evidence only.
        self.output_shot = output_shot
        # Opus #11 Q4(c): every dialog the generic dismisser
        # OK-dismisses is recorded here and attached to the silent
        # evidence as "dialogs_dismissed" (reset per solve in
        # _blind_flow). _dialogs_answered records the expected
        # "Save?" dialog answered No (Q4 audit #9) the same way.
        self._dialogs_dismissed: list[str] = []
        self._dialogs_answered: list[str] = []
        # Case 9 (v3): per-call printer name (default = the shared
        # "ToraTextOut"). Threaded through to the ToraDriver so
        # each solve sets up + prints with its own printer.
        self.printer_name = printer_name or PRINT_PRINTER_NAME
        # Case 17 (v3): the e3 LAUNCHER never drives GUI in-process
        # (the worker does), so its driver must NOT warm UIA — the
        # warmup spins up COM/UIAutomation in the long-lived
        # launcher and is the prime suspect for the ~4-handle/solve
        # growth. e2 and e3-worker drive GUI in-process: warm.
        self.driver = ToraDriver(
            tora_path=tora_path, workdir=self.workdir, log=self.log,
            printer_name=self.printer_name,
            warm_ui_automation=(strategy in ("e2", "e3-worker")),
            warm_printer=(strategy != "e3"))
        # Resolve the path the same way ToraDriver does: the E3
        # launcher passes self.tora_path to the worker as a
        # command-line arg (list2cmdline raises TypeError on None)
        # and the E2/e3-worker paths launch it directly, so a bare
        # caller None must not survive here. Run 46919253072
        # (mcpe2e-silent2) fell back to visible on all six calls
        # with exactly this TypeError: the MCP server constructs
        # the driver without tora_path. (Still None only when TORA
        # is not found at all — _check_tora then raises loudly
        # before any blind attempt.)
        self.tora_path = self.driver.tora_path
        self.proc = None
        self._uia_app = None
        self._w32 = None
        self._sampler = None
        self._steps = []  # {step, method, detail, visible_s, steals}
        # Opus fix #2, Failure 3: the step TIMELINE — every step
        # writes its start (name + t0, monotonic) the moment it
        # begins, with end=None as the sentinel until it succeeds.
        # A hang inside a step therefore leaves a named open step
        # in the evidence instead of silence. The launcher maps
        # its sampler/winevent timestamps onto these intervals
        # (same machine, same monotonic clock) so a thief's
        # timestamp falls inside exactly one step interval.
        self._step_timeline = []  # {step, t0, t1}
        self._step_deadline = None  # monotonic deadline of open step
        self._close_report = None  # _close_proc outcome (gap f)
        self._option2_diag = None  # last _raw_click_option2 failure
        self._step_t0 = None
        self._step_name = None
        self._hdesk = None
        self._desktop_close = None  # case 17 evidence (see _run_e3_worker)
        self._timings = {}  # H11: per-phase seconds (worker spawn,
        # CreateDesktop, tora launch, worker wait)
        self._winevent = None  # H1: WinEventStealDetector (solve scope)
        self._dialog_watchdog = None  # H13: hidden-dialog watchdog
        self._e3_worker_pid = None  # H3: launcher-side worker pid
        self._tora_pid_reported = None  # H1/H3: worker's tora pid

    # -- small utilities ------------------------------------------------
    def _w32ctx(self):
        if self._w32 is None:
            self._w32 = _win32()
        return self._w32

    def _log(self, *args):
        self.log(" ".join(str(a) for a in args))

    def _begin_step(self, name):
        # H13: a hidden-desktop error dialog must surface at the
        # next step boundary, never hang silently into the timeout.
        self._check_hidden_dialogs()
        # Failure 3: enforce the PREVIOUS step's deadline first —
        # a step that ran past its deadline is named here instead
        # of surfacing later as a bare TimeoutError.
        self._check_step_deadline()
        self._step_name = name
        self._step_t0 = time.monotonic()
        # Failure 3: the start is written to the timeline NOW,
        # end=None sentinel — a hang inside this step still leaves
        # a named trace.
        self._step_timeline.append({"step": name,
                                    "t0": round(self._step_t0, 3),
                                    "t1": None})
        self._step_deadline = (self._step_t0
                               + STEP_DEADLINES.get(name, 60.0))
        if self._sampler is not None:
            self._sampler.set_step(name)
        if self._winevent is not None:
            self._winevent.set_step(name)
        self._log(f"[silent:{self.strategy}] step {name} ...")

    def _check_step_deadline(self):
        """Raise StepTimeout when the open step ran past deadline.

        Called at every step boundary (and from the hidden-dialog
        check, which runs inside the readiness polls). Never raises
        when no step is open or the deadline has not passed.
        """
        if self._step_name is None or self._step_deadline is None:
            return
        now = time.monotonic()
        if now <= self._step_deadline:
            return
        elapsed = now - (self._step_t0 or now)
        raise StepTimeout(self._step_name, elapsed,
                          "per-step deadline "
                          f"{STEP_DEADLINES.get(self._step_name, 60.0)}s "
                          "exceeded")

    def _end_step(self, method, detail=""):
        dt = time.monotonic() - (self._step_t0 or time.monotonic())
        # Failure 3: fill the timeline sentinel on success.
        if self._step_timeline and self._step_timeline[-1]["step"] \
                == self._step_name:
            self._step_timeline[-1]["t1"] = round(
                time.monotonic(), 3)
        self._step_deadline = None
        steals = [s for s in (self._sampler.steals if self._sampler
                              else [])
                  if s.get("step") == self._step_name]
        # Visible seconds for this step: sampled time the foreground
        # was a TORA window (0.0 by construction in E2/E3 unless a
        # step stole focus — the sampler is the evidence).
        vis = 0.0
        if self._sampler is not None and self._sampler.samples:
            iv = self._sampler.interval
            vis = sum(iv for s in self._sampler.samples
                      if s.get("step") == self._step_name
                      and s.get("fg_pid") == self._sampler.tora_pid)
        rec = {"step": self._step_name, "method": method,
               "detail": detail, "seconds": round(dt, 3),
               "visible_s": round(vis, 3),
               "steals": len(steals)}
        self._steps.append(rec)
        self._log(f"[silent:{self.strategy}] {self._step_name}: "
                  f"{method} {detail} ({dt:.2f}s, visible "
                  f"{vis:.2f}s, steals {len(steals)})")
        return rec

    def _fail(self, step, detail):
        raise _SilentFail(step, detail)

    def _ensure_owner_active(self, w32, top_hwnd):
        """Make a top-level window the ACTIVE window on THIS desktop.

        Opus fix #2, Failure 2: a VB6 menu/form needs its owner
        form active before its controls respond — and on the hidden
        desktop "active" is judged by that desktop's own
        foreground window (GetForegroundWindow() in the worker
        process reads the hidden desktop, never the user's). Try
        SetActiveWindow, then WM_ACTIVATE; return True only when
        the foreground window really is the owner afterwards.
        Never raises (callers treat False as "not ready").
        """
        if not top_hwnd:
            return False
        try:
            user32 = w32["user32"]
            if user32.GetForegroundWindow() == top_hwnd:
                return True
            try:
                user32.SetActiveWindow(top_hwnd)
            except Exception:
                pass
            if user32.GetForegroundWindow() == top_hwnd:
                return True
            try:
                user32.PostMessageW(top_hwnd, WM_ACTIVATE, WA_ACTIVE, 0)
            except Exception:
                pass
            time.sleep(0.05)
            return user32.GetForegroundWindow() == top_hwnd
        except Exception:
            return False

    def _wait_control_ready(self, w32, find_fn, timeout, what, step,
                            owner_hwnd=None):
        """Poll until a control exists AND is visible AND enabled
        AND its owner top-level window is active on this desktop.

        Opus fix #2, Failure 2: readiness is a conjunction, not a
        single existence check, with a bounded deadline and
        backoff (0.05 s growing to 0.2 s). The failure names the
        last observed state and distinguishes "not ready" (the
        prerequisites were still converging when the deadline hit)
        from "never" (prerequisites met and stable — control
        visible, enabled, owner active — but the target still
        missing past the deadline), so the caller can hard-fail
        with captured state instead of retrying blindly.
        Returns the hwnd. Raises _SilentFail naming the state.
        """
        user32 = w32["user32"]
        deadline = time.monotonic() + timeout
        pause = 0.05
        last_state = "control never found"
        saw_control = False
        while time.monotonic() < deadline:
            self._check_hidden_dialogs()
            try:
                hwnd = find_fn()
            except Exception:
                hwnd = None
            if not hwnd:
                last_state = "control never found"
                time.sleep(pause)
                pause = min(0.2, pause * 1.5)
                continue
            saw_control = True
            try:
                visible = bool(user32.IsWindowVisible(hwnd))
            except Exception:
                visible = False
            try:
                enabled = bool(user32.IsWindowEnabled(hwnd))
            except Exception:
                enabled = False
            active = True
            if owner_hwnd:
                active = self._ensure_owner_active(w32, owner_hwnd)
            if visible and enabled and active:
                return hwnd
            last_state = (f"control found but visible={visible} "
                          f"enabled={enabled} owner_active={active}")
            time.sleep(pause)
            pause = min(0.2, pause * 1.5)
        if saw_control:
            raise _SilentFail(
                step, f"{what} never became ready within {timeout}s "
                      f"(prerequisites stable but target missing: "
                      f"{last_state})")
        raise _SilentFail(
            step, f"{what} not ready within {timeout}s ({last_state}; "
                  f"prerequisites still converging)")

    def _uia(self):
        """UIA Application connected to the blind TORA pid (discovery only)."""
        if self._uia_app is None:
            from pywinauto import Application as UIAApp
            self._uia_app = UIAApp(backend="uia").connect(
                process=self.proc.pid, timeout=10)
        return self._uia_app

    def _find_form(self, timeout=5.0):
        w32 = self._w32ctx()
        return _wait_raw(lambda: _find_top_raw(
            w32, self.proc.pid, title_re="^TORA ",
            class_name="ThunderRT6FormDC"), timeout)

    def _find_popup(self, timeout=3.0, exclude=None):
        w32 = self._w32ctx()

        def probe():
            h = _find_top_raw(w32, self.proc.pid, class_name="#32768")
            return h if h is not None and h != exclude else None

        return _wait_raw(probe, timeout)

    def _visible_button(self, form_hwnd, text, class_name=None):
        """First VISIBLE descendant button with exact text.

        The form carries ~50 hidden frames with same-text controls;
        filtering on IsWindowVisible (the duplicates are hidden)
        identifies the live button without a cached win32 path.
        """
        w32 = self._w32ctx()
        user32 = w32["user32"]
        for (h, cls, t) in _descendants_raw(w32, form_hwnd):
            if t != text:
                continue
            if class_name and cls != class_name:
                continue
            try:
                if user32.IsWindowVisible(h):
                    return h
            except Exception:
                continue
        return None

    def _raw_button(self, form_hwnd, text, class_name=None):
        """First descendant button with exact text (NO visibility filter).

        Same as _visible_button but without the IsWindowVisible
        gate. On a SW_HIDE-launched window every descendant reports
        not-visible, so the visible filter returns nothing even for
        the live button. The first raw match is used: on the input
        screens the live button is the only one with that text on
        the current form.
        """
        w32 = self._w32ctx()
        for (h, cls, t) in _descendants_raw(w32, form_hwnd):
            if t != text:
                continue
            if class_name and cls != class_name:
                continue
            return h
        return None

    def _dismiss_splash_raw(self, w32):
        """Dismiss the TORA splash form without any visibility check.

        TORA starts on a splash form (title "TORA", one
        ThunderRT6CommandButton "Click Here", HMENU 0x0). The real
        menu form ("TORA  ", trailing spaces) only appears after
        the splash button is clicked. The button is found by RAW
        descendant enum (no IsWindowVisible filter -- the window is
        hidden) and clicked with BM_CLICK (message-only; proven by
        the remembered probe, run 46878209486). Returns the main
        form hwnd, or None when it never appeared.
        """
        splash = _wait_raw(lambda: _find_top_raw(
            w32, self.proc.pid, title="TORA",
            class_name="ThunderRT6FormDC"), 10.0)
        if splash is None:
            # No splash: the main form may already be up.
            return _wait_raw(lambda: _find_top_raw(
                w32, self.proc.pid, title_re="^TORA ",
                class_name="ThunderRT6FormDC"), 5.0)
        btn = _find_child_raw(w32, splash,
                              class_name="ThunderRT6CommandButton",
                              text="Click Here")
        if btn is None:
            raise _SilentFail("splash",
                              "no Click Here button (raw enum)")
        _bm_click(w32, btn)
        self._log("splash: BM_CLICK on Click Here (raw enum)")
        return _wait_raw(lambda: _find_top_raw(
            w32, self.proc.pid, title_re="^TORA ",
            class_name="ThunderRT6FormDC"), 10.0)

    def _raw_option_button_rects(self, timeout=2.0):
        """(form_hwnd, rects) of ThunderRT6OptionButton children of
        current TORA forms, WITHOUT the IsWindowVisible filter.

        Mirror of the visible driver's _win32_option_button_rects,
        which returns nothing on a SW_HIDE-launched window (every
        descendant reports not-visible). Same form-race handling:
        poll every 100 ms across ALL matching top-level forms until
        one HAS option buttons. Returns (None, []) on timeout.
        Never raises.
        """
        w32 = self._w32ctx()
        user32 = w32["user32"]
        RECT = w32["RECT"]
        deadline = time.monotonic() + timeout
        while True:
            forms = [(hwnd, title) for hwnd, title, cls
                     in _enum_top_raw(w32, self.proc.pid)
                     if cls == "ThunderRT6FormDC"
                     and title.startswith("TORA ")]
            for form_hwnd, _title in forms:
                rects = []
                for (ch, cls, _t) in _descendants_raw(w32, form_hwnd):
                    if cls != "ThunderRT6OptionButton":
                        continue
                    r = _w32_rect(user32, RECT, ch)
                    if r:
                        rects.append(r)
                if rects:
                    return form_hwnd, rects
            if forms and time.monotonic() >= deadline:
                return forms[0][0], []
            if time.monotonic() >= deadline:
                return None, []
            time.sleep(0.1)

    def _wait_raw_option_buttons(self, timeout=5.0):
        """True when a ThunderRT6OptionButton exists (raw enum) on a
        current TORA form, polled until found.

        Mirror of the visible driver's _win32_wait_option_buttons,
        which gates on IsWindowVisible and so returns False forever
        on a hidden window -- elect would fail even when the
        WM_COMMAND worked. Never raises.
        """
        deadline = time.monotonic() + timeout
        while True:
            _f, rects = self._raw_option_button_rects(timeout=0.0)
            if rects:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def _raw_click_option2(self, main_hwnd):
        """BM_CLICK the 'Select Existing File' radio (Option2), raw.

        Mirror of the visible driver's _win32_click_option2 minus
        the IsWindowVisible filter (which returns nothing on a
        hidden window). Option2's rect is relative top 262 to the
        form (tolerance 20 px; neighbours sit 48+ px away).
        Returns the clicked HWND, or None when not found.
        Never raises.
        """
        w32 = self._w32ctx()
        user32 = w32["user32"]
        RECT = w32["RECT"]
        try:
            if not main_hwnd:
                self._option2_diag = "no form hwnd"
                return None
            form_rect = _w32_rect(user32, RECT, main_hwnd)
            if not form_rect:
                self._option2_diag = "no form rect"
                return None
            best, diag = _pick_option2_raw(w32, main_hwnd)
            if best is None:
                self._option2_diag = diag
                self._log("raw Option2 lookup: " + self._option2_diag)
                return None
            target = best
            user32.PostMessageW(target, BM_CLICK, 0, 0)
            self._log(f"raw Option2 BM_CLICK hwnd={target:#x}")
            return target
        except Exception as e:
            self._log(f"raw Option2 click failed: {e!r}")
            return None

    def _invoke_uia(self, window, title=None, title_re=None,
                    control_type=None, what="element", auto_id=None):
        """Find a UIA element and activate it WITHOUT the real mouse.

        Returns the method ("invoke"/"click"). Raises _SilentFail
        when the element is missing or neither pattern works.
        """
        kw = {}
        if title is not None:
            kw["title"] = title
        if title_re is not None:
            kw["title_re"] = title_re
        if control_type is not None:
            kw["control_type"] = control_type
        if auto_id is not None:
            kw["auto_id"] = auto_id
        try:
            el = window.child_window(**kw)
            el.wait("exists", timeout=5)
        except Exception as e:
            # Failure 3: a pywinauto TimeoutError('timed out')
            # names nothing — re-raise as the CURRENT step's
            # StepTimeout so the hang is attributed.
            if isinstance(e, TimeoutError) or "timed out" in str(e):
                raise StepTimeout(
                    self._step_name or "invoke",
                    5.0, f"{what} never appeared: {e!r}") from e
            self._fail("invoke", f"{what} not found: {e!r}")
        return invoke_or_click(el, log=self._log, what=what)

    def _popup_has_item(self, popup_hwnd, target):
        """True when the #32768 popup's menu contains target."""
        _cmd_id, items = popup_menu_command_id(
            self._w32ctx(), popup_hwnd, target)
        return target.strip() in [i.strip() for i in items]

    def _menu_arrows_count(self, popup_hwnd, target):
        """Down-press count for target among the popup's ENABLED items.

        Derived live from the HMENU (MN_GETHMENU + GetMenuState),
        not from a cache: the first Down selects the first enabled
        item, so the count is the target's 1-based enabled position.
        Returns None when the target is not in the menu. Raises
        _SilentFail (H7) when two ENABLED items share the target's
        normalized caption — a Down-count cannot disambiguate them.
        """
        import ctypes
        w32 = self._w32ctx()
        user32 = w32["user32"]
        try:
            user32.SendMessageW.argtypes = [ctypes.c_void_p,
                                            ctypes.c_uint,
                                            ctypes.c_void_p,
                                            ctypes.c_void_p]
            user32.SendMessageW.restype = ctypes.c_void_p
            hmenu = user32.SendMessageW(popup_hwnd, MN_GETHMENU, 0, 0)
            if not hmenu:
                return None
            user32.GetMenuItemCount.argtypes = [ctypes.c_void_p]
            user32.GetMenuItemCount.restype = ctypes.c_int
            user32.GetMenuStringW.argtypes = [ctypes.c_void_p,
                                              ctypes.c_uint,
                                              ctypes.c_void_p,
                                              ctypes.c_int, ctypes.c_uint]
            user32.GetMenuStringW.restype = ctypes.c_int
            user32.GetMenuState.argtypes = [ctypes.c_void_p,
                                            ctypes.c_uint, ctypes.c_uint]
            user32.GetMenuState.restype = ctypes.c_uint
            count = user32.GetMenuItemCount(hmenu)
            pos = 0
            hits = []
            for i in range(max(0, count)):
                buf = ctypes.create_unicode_buffer(512)
                n = user32.GetMenuStringW(hmenu, i, buf, 512, 0x400)
                text = buf.value if n and n > 0 else ""
                if not text.strip():
                    continue
                state = user32.GetMenuState(hmenu, i, 0x400)
                if state & 0x00000003:  # MF_GRAYED | MF_DISABLED
                    continue
                pos += 1
                if _menu_text_equal(text, target):
                    hits.append(pos)
            if len(hits) > 1:
                raise _SilentFail(
                    "menu-ambiguous",
                    f"menu item {target!r}: {len(hits)} enabled "
                    f"matches at Down-counts {hits}")
            return hits[0] if hits else None
        except _SilentFail:
            raise
        except Exception:
            return None

    def _uia_menu_item_exists(self, title):
        """True when a UIA MenuItem `title` exists under the grid form
        or any #32768 popup of this pid.

        Mirrors the visible driver's _poll_uia_exists(grid, ...):
        VB6 submenu items are visible to UIA under the FORM, while
        MN_GETHMENU cannot read a submenu that is not in tracking
        mode (E2, run 46895643123: "Algebraic" invoked OK, but no
        popup with "Final solution" was ever found by menu handle).
        Never raises.
        """
        try:
            app = self._uia()
            try:
                form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
                if form.child_window(title=title,
                                     control_type="MenuItem",
                                     found_index=0).exists(timeout=0):
                    return True
            except Exception:
                pass
            w32 = self._w32ctx()
            for hwnd, _t, cls in _enum_top_raw(w32, self.proc.pid):
                if cls != "#32768":
                    continue
                try:
                    pop = app.window(handle=hwnd)
                    if pop.child_window(title=title,
                                        control_type="MenuItem",
                                        found_index=0).exists(timeout=0):
                        return True
                except Exception:
                    continue
            return False
        except Exception:
            return False

    def _find_popup_with_item(self, target, timeout=3.0):
        """#32768 popup of this pid whose menu contains target.

        After a submenu pick, TWO popups can be open (parent menu +
        submenu) and first-match resolves to the wrong one -- the
        parent does not contain the submenu item (E2, run
        46894859610: "Algebraic" not found in the SOLVE popup).
        MN_GETHMENU items discriminate: a popup no longer in
        tracking returns no items. Returns None when no popup
        matches (caller falls back to the given popup).
        """
        w32 = self._w32ctx()

        def probe():
            for hwnd, _t, cls in _enum_top_raw(w32, self.proc.pid):
                if cls != "#32768":
                    continue
                _cid, items = popup_menu_command_id(w32, hwnd, target)
                if target.strip() in [i.strip() for i in items]:
                    return hwnd
            # Second pass (UIA): MN_GETHMENU cannot read a submenu
            # that is not in tracking mode -- UIA can still see its
            # items (visible driver: _poll_uia_exists on the grid).
            try:
                app = self._uia()
                for hwnd, _t, cls in _enum_top_raw(w32, self.proc.pid):
                    if cls != "#32768":
                        continue
                    try:
                        pop = app.window(handle=hwnd)
                        if pop.child_window(
                                title=target, control_type="MenuItem",
                                found_index=0).exists(timeout=0):
                            return hwnd
                    except Exception:
                        continue
            except Exception:
                pass
            return None

        return _wait_raw(probe, timeout)

    def _menu_try_m1(self, popup_hwnd, target, done_fn, label="M1"):
        """M1/O3 pick: mouse messages to the #32768 window itself."""
        w32 = self._w32ctx()
        if not _menu_click_item(w32, popup_hwnd, target, log=self._log):
            return False
        if _wait_raw(done_fn, 3.0):
            self._log(f"menu {target!r}: {label} mouse-post to "
                      "#32768 OK")
            return True
        self._log(f"menu {target!r}: {label} posted but done_fn not "
                  "satisfied")
        return False

    def _menu_try_m2(self, popup_hwnd, target, done_fn):
        """M2 pick: MN_SELECTITEM to the #32768 window, then Return."""
        w32 = self._w32ctx()
        if not _menu_select_item(w32, popup_hwnd, target,
                                 log=self._log):
            return False
        # H6: wait for the EXPECTED next window, not a fixed delay.
        _wait_expected_window(done_fn, 3.0,
                              f"next window after picking {target!r}",
                              "menu-m2", log=self._log)
        self._log(f"menu {target!r}: M2 MN_SELECTITEM OK")
        return True

    def _menu_try_o1(self, popup_hwnd, owner_hwnd, target, done_fn):
        """O1 pick: SKIP THE MENU -- dump the popup, find the target
        item's shortcut after '\\t', Esc out of the popup, send the
        keystroke to the form. VB6 dispatches menu shortcuts via the
        form's message-pump accelerator check, independent of menu
        visibility and mostly independent of foreground. Returns
        False (with the dump as evidence) when the item has no
        shortcut -- that IS the O1 finding for that item.
        """
        w32 = self._w32ctx()
        items = menu_dump(w32, popup_hwnd, log=self._log)
        want, err = menu_find_unique(items, target)
        if err:
            self._log(f"menu {target!r}: O1 {err}")
            return False
        short = ""
        if "\t" in want["text"]:
            short = want["text"].split("\t", 1)[1].strip()
        if not short:
            self._log(f"menu {target!r}: O1 no shortcut in caption "
                      f"{want['text']!r} -- menu cannot be skipped "
                      "for this item")
            return False
        vk, mods = _parse_shortcut(short)
        if vk is None:
            self._log(f"menu {target!r}: O1 shortcut {short!r} "
                      "unparseable")
            return False
        self._log(f"menu {target!r}: O1 shortcut {short!r} -> "
                  f"vk=0x{vk:02x} mods={mods}; Esc + keystroke to form")
        _post_key(w32, popup_hwnd, VK_ESCAPE)
        time.sleep(0.3)
        _post_keystroke(w32, owner_hwnd, vk, mods)
        if _wait_raw(done_fn, 3.0):
            self._log(f"menu {target!r}: O1 keystroke {short!r} OK")
            return True
        self._log(f"menu {target!r}: O1 keystroke posted but done_fn "
                  "not satisfied")
        return False

    def _menu_try_o2(self, popup_hwnd, owner_hwnd, target, done_fn):
        """O2 pick: WM_COMMAND salvage -- (a) verify the packing
        wParam=MAKEWPARAM(id,0), lParam=0; (b) check the leaf id is
        really a command (MF_POPUP / MF_SEPARATOR means it is a
        submenu header or separator, not a dispatch ID); (c) SEND
        (not post) WM_COMMAND while the popup is OPEN. No Esc
        before the done_fn check -- the command must fire while
        tracking is live.
        """
        import ctypes
        w32 = self._w32ctx()
        items = menu_dump(w32, popup_hwnd, log=self._log)
        want, err = menu_find_unique(items, target)
        if err:
            self._log(f"menu {target!r}: O2 {err}")
            return False
        if "POPUP" in want["flags"]:
            self._log(f"menu {target!r}: O2 id={want['id']} carries "
                      "MF_POPUP -- submenu header, not a command ID; "
                      "WM_COMMAND cannot dispatch it")
            return False
        if "SEPARATOR" in want["flags"]:
            self._log(f"menu {target!r}: O2 item is a separator")
            return False
        cmd_id = want["id"]
        wparam = cmd_id & 0xFFFF  # MAKEWPARAM(id, 0): HIWORD must be 0
        self._log(f"menu {target!r}: O2 packing wParam=0x{wparam:04x} "
                  f"(id={cmd_id}, HIWORD=0) lParam=0; SendMessage "
                  "WM_COMMAND while popup open")
        try:
            user32 = w32["user32"]
            user32.SendMessageW.argtypes = [ctypes.c_void_p,
                                            ctypes.c_uint, ctypes.c_void_p,
                                            ctypes.c_void_p]
            user32.SendMessageW.restype = ctypes.c_void_p
            ret = user32.SendMessageW(owner_hwnd, WM_COMMAND, wparam, 0)
            self._log(f"menu {target!r}: O2 SendMessage returned "
                      f"{ret}")
        except Exception as e:
            self._log(f"menu {target!r}: O2 SendMessage failed: {e!r}")
            return False
        if _wait_raw(done_fn, 3.0):
            self._log(f"menu {target!r}: O2 SendMessage WM_COMMAND OK")
            _post_key(w32, popup_hwnd, VK_ESCAPE)
            return True
        self._log(f"menu {target!r}: O2 sent but done_fn not satisfied")
        _post_key(w32, popup_hwnd, VK_ESCAPE)
        return False

    def _menu_try_p0(self, popup_hwnd, owner_hwnd, target, done_fn):
        """P0 pick: SKIP THE MENU via an F-key shortcut (Opus 5.5).

        Dump the popup, find the target's shortcut after '\\t'. A
        posted WM_KEYDOWN does NOT update GetKeyState(VK_CONTROL),
        so only shortcuts WITHOUT modifiers (F-keys) can work this
        way -- a Ctrl/Alt/Shift shortcut is reported and fails the
        step (that IS the P0 finding). Esc out, send the F-key to
        the form, wait done_fn.
        """
        w32 = self._w32ctx()
        items = menu_dump(w32, popup_hwnd, log=self._log)
        want, err = menu_find_unique(items, target)
        if err:
            self._log(f"menu {target!r}: P0 {err}")
            return False
        short = ""
        if "\t" in want["text"]:
            short = want["text"].split("\t", 1)[1].strip()
        if not short:
            self._log(f"menu {target!r}: P0 no shortcut in caption "
                      f"{want['text']!r}")
            return False
        vk, mods = _parse_shortcut(short)
        if vk is None:
            self._log(f"menu {target!r}: P0 shortcut {short!r} "
                      "unparseable")
            return False
        if mods:
            self._log(f"menu {target!r}: P0 shortcut {short!r} has "
                      f"modifiers {mods} -- a posted keystroke does "
                      "not update GetKeyState, so P0 cannot use it")
            return False
        self._log(f"menu {target!r}: P0 shortcut {short!r} -> "
                  f"vk=0x{vk:02x}; Esc + F-key to form")
        _post_key(w32, popup_hwnd, VK_ESCAPE)
        time.sleep(0.3)
        _post_keystroke(w32, owner_hwnd, vk, ())
        if _wait_raw(done_fn, 3.0):
            self._log(f"menu {target!r}: P0 keystroke {short!r} OK")
            return True
        self._log(f"menu {target!r}: P0 keystroke posted but done_fn "
                  "not satisfied")
        return False

    def _p1_select(self, w32, top, want, consts, count):
        """SendMessage MN_SELECTITEM (position); verify MF_HILITE."""
        import ctypes
        try:
            user32 = w32["user32"]
            user32.SendMessageW.argtypes = [ctypes.c_void_p,
                                            ctypes.c_uint, ctypes.c_void_p,
                                            ctypes.c_void_p]
            user32.SendMessageW.restype = ctypes.c_void_p
            user32.SendMessageW(top, consts["selectitem"],
                                want["index"], 0)
        except Exception as e:
            self._log(f"P1 MN_SELECTITEM failed: {e!r}")
            return False
        time.sleep(0.3)
        hi = _menu_highlighted_index(w32, want["hmenu"], count)
        self._log(f"P1 MN_SELECTITEM pos={want['index']}: "
                  f"highlighted={hi}")
        return hi == want["index"]

    def _p1_log_menu_mode(self, w32, owner_hwnd):
        """Step (6): log whether GUI_INMENUMODE cleared."""
        try:
            tora_tid = w32["user32"].GetWindowThreadProcessId(
                owner_hwnd, None)
            flags, _owner = _gui_thread_info(w32, tora_tid)
            if flags is None:
                self._log("P1 menu-mode check: GetGUIThreadInfo "
                          "returned nothing")
                return
            self._log(f"P1 menu-mode check: flags=0x{flags:04x} "
                      f"in_menu={bool(flags & GUI_INMENUMODE)} "
                      f"popup_mode={bool(flags & GUI_POPUPMENUMODE)}")
        except Exception as e:
            self._log(f"P1 menu-mode check failed: {e!r}")

    def _menu_try_p1(self, popup_hwnd, owner_hwnd, target, done_fn):
        """P1 pick: drive the #32768 window with MN_* (Opus 5.5).

        (2) poll GetGUIThreadInfo until GUI_POPUPMENUMODE; (3) find
        the top menu window via EnumThreadWindows + MN_GETHMENU
        match; (4) SendMessage MN_SELECTITEM (position) then
        MN_OPENHIERARCHY for submenu items (returns the new #32768
        window, else enumerate again); (5) for leaves, post
        VK_RETURN (0x001C0001/0xC01C0001), fallback MN_BUTTONUP;
        (6) confirm GUI_INMENUMODE clears. Returns per done_fn.
        """
        import ctypes
        w32 = self._w32ctx()
        consts = _mn_constants(log=self._log)
        # Popup-mode is DIAGNOSTIC, not a gate (run 46910598003:
        # GetGUIThreadInfo returned FALSE for the whole poll, so
        # gating here meant the MN_* sends were never attempted).
        # Log the wait result and proceed; the highlight check
        # after MN_SELECTITEM is the real verification.
        if not _wait_popup_mode(w32, owner_hwnd, timeout=0.5,
                                log=self._log):
            self._log(f"menu {target!r}: P1 popup-mode unconfirmed "
                      "(GetGUIThreadInfo failed); proceeding anyway")
        try:
            tora_tid = w32["user32"].GetWindowThreadProcessId(
                owner_hwnd, None)
        except Exception as e:
            self._log(f"menu {target!r}: P1 thread id failed: {e!r}")
            return False
        items = menu_dump(w32, popup_hwnd, log=self._log)
        want, err = menu_find_unique(items, target)
        if err:
            self._log(f"menu {target!r}: P1 {err}")
            return False
        top = _top_menu_window(w32, tora_tid, want["hmenu"],
                               log=self._log)
        if top is None:
            top = popup_hwnd
        elif top != popup_hwnd:
            self._log(f"menu {target!r}: P1 top menu window "
                      f"{top:#x} (was {popup_hwnd:#x})")
        if not self._p1_select(w32, top, want, consts, len(items)):
            return False
        if "POPUP" in want["flags"]:
            # Submenu item: open the hierarchy; the new #32768 is
            # the return value, else enumerate again.
            try:
                user32 = w32["user32"]
                user32.SendMessageW.argtypes = [
                    ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p,
                    ctypes.c_void_p]
                user32.SendMessageW.restype = ctypes.c_void_p
                ret = user32.SendMessageW(top, consts["openhierarchy"],
                                          0, 0)
            except Exception as e:
                self._log(f"menu {target!r}: P1 MN_OPENHIERARCHY "
                          f"failed: {e!r}")
                return False
            new = None
            if ret:
                try:
                    if (w32["user32"].IsWindow(ret)
                            and _w32_class(w32["user32"], ret)
                            == "#32768"):
                        new = ret
                except Exception:
                    new = None
            if new is not None:
                self._log(f"menu {target!r}: P1 MN_OPENHIERARCHY "
                          f"returned new popup {new:#x}")
            else:
                for _ in range(10):
                    time.sleep(0.2)
                    new = self._find_popup(timeout=0.0, exclude=top)
                    if new is not None:
                        break
                self._log(f"menu {target!r}: P1 MN_OPENHIERARCHY "
                          f"returned {ret}; enumerate found {new}")
            if _wait_raw(done_fn, 3.0):
                self._log(f"menu {target!r}: P1 MN_OPENHIERARCHY OK")
                return True
            self._log(f"menu {target!r}: P1 hierarchy opened but "
                      "done_fn not satisfied")
            return False
        # Leaf: post Return (not send -- the Click handler may open
        # a modal dialog), fallback MN_BUTTONUP. H6: refuse Enter
        # on a disabled item (silent no-op -> timeout -> visible
        # fallback stealing focus). H7: re-read the caption at
        # this live position right before Enter.
        _assert_menu_item_enabled(w32, want["hmenu"], want["index"],
                                  target, log=self._log)
        live = _reread_caption_at(w32, want["hmenu"], want["index"],
                                  log=self._log)
        if live is None or not _menu_text_equal(live, target):
            self._log(f"menu {target!r}: P1 caption at live pos "
                      f"{want['index']} is {live!r}; refusing Enter")
            return False
        user32 = w32["user32"]
        user32.PostMessageW(top, WM_KEYDOWN, VK_RETURN, 0x001C0001)
        time.sleep(0.05)
        user32.PostMessageW(top, WM_KEYUP, VK_RETURN, 0xC01C0001)
        if _wait_raw(done_fn, 3.0):
            self._log(f"menu {target!r}: P1 posted Return OK")
            self._p1_log_menu_mode(w32, owner_hwnd)
            return True
        self._log(f"menu {target!r}: P1 Return did not satisfy "
                  "done_fn; trying MN_BUTTONUP fallback")
        user32.PostMessageW(top, consts["buttonup"], want["index"], 0)
        if _wait_raw(done_fn, 3.0):
            self._log(f"menu {target!r}: P1 MN_BUTTONUP OK")
            self._p1_log_menu_mode(w32, owner_hwnd)
            return True
        self._log(f"menu {target!r}: P1 leaf pick failed")
        self._p1_log_menu_mode(w32, owner_hwnd)
        raise _SilentFail("menu-p1",
                          f"picking {target!r}: Return and "
                          "MN_BUTTONUP both posted but the expected "
                          "next window never appeared")

    def _menu_try_p2(self, popup_hwnd, owner_hwnd, target, done_fn):
        """P2 pick: keystroke-only fallback (Opus 5.5).

        After the menu loop is in POPUPMENUMODE, post VK_DOWN until
        the target item is HIGHLIGHTED (verified via GetMenuState,
        closed-loop -- the old blind Down-count failed because the
        popup starts with nothing selected), then VK_RIGHT for
        submenu items or VK_RETURN for leaves.
        """
        w32 = self._w32ctx()
        # Popup-mode is DIAGNOSTIC, not a gate (see P1 note above).
        if not _wait_popup_mode(w32, owner_hwnd, timeout=0.5,
                                log=self._log):
            self._log(f"menu {target!r}: P2 popup-mode unconfirmed "
                      "(GetGUIThreadInfo failed); proceeding anyway")
        items = menu_dump(w32, popup_hwnd, log=self._log)
        want, err = menu_find_unique(items, target)
        if err:
            self._log(f"menu {target!r}: P2 {err}")
            return False
        hmenu = want["hmenu"]
        count = len(items)
        # The target may already be highlighted (run 46911467923:
        # '&Final solution' was HILITE before any key) -- a blind
        # first Down would move AWAY from it. Check first.
        hi = _menu_highlighted_index(w32, hmenu, count)
        for _ in range(count + 1):
            if hi == want["index"]:
                break
            _post_key(w32, popup_hwnd, VK_DOWN)
            time.sleep(0.15)
            hi = _menu_highlighted_index(w32, hmenu, count)
        self._log(f"menu {target!r}: P2 highlighted={hi} "
                  f"(want {want['index']})")
        if hi != want["index"]:
            self._log(f"menu {target!r}: P2 Down never highlighted "
                      "the target")
            return False
        # H6: refuse Enter/Right on a disabled item. H7: re-read
        # the caption at this live position right before Enter.
        _assert_menu_item_enabled(w32, hmenu, want["index"], target,
                                  log=self._log)
        live = _reread_caption_at(w32, hmenu, want["index"],
                                  log=self._log)
        if live is None or not _menu_text_equal(live, target):
            self._log(f"menu {target!r}: P2 caption at live pos "
                      f"{want['index']} is {live!r}; refusing Enter")
            return False
        if "POPUP" in want["flags"]:
            _post_key(w32, popup_hwnd, VK_RIGHT)
            if _wait_raw(done_fn, 3.0):
                self._log(f"menu {target!r}: P2 Down+Right OK")
                return True
            self._log(f"menu {target!r}: P2 Right did not satisfy "
                      "done_fn")
            return False
        _post_key(w32, popup_hwnd, VK_RETURN)
        # H6: wait for the EXPECTED next window, not a fixed delay.
        _wait_expected_window(done_fn, 3.0,
                              f"next window after picking {target!r}",
                              "menu-p2", log=self._log)
        self._log(f"menu {target!r}: P2 Down+Return OK")
        return True

    def _menu_pick(self, popup_hwnd, owner_hwnd, target, done_fn, step):
        """Pick a popup menu item with NO real mouse and NO UIA click.

        Order: (1) UIA .invoke() on the MenuItem inside the #32768
        popup; (2) P2 closed-loop keystrokes (Down until the target
        is HIGHLIGHTED, verified via GetMenuState, then Right for
        submenu items / Return for leaves). The old (2) WM_COMMAND
        + (3) blind-arrows steps are gone: the live SOLVE popup
        dump (round 3, run 46955545953) proved 'Solve Problem' is
        a SUBMENU header (MF_POPUP, GetMenuItemID 0xFFFFFFFF), so
        there is no command ID for WM_COMMAND, InvokePattern on it
        is a silent no-op, and the blind Down-count overshoots by
        one when the item is already highlighted. Returns True
        when done_fn() is satisfied afterwards.
        Raises _SilentFail when all mechanisms fail.
        """
        w32 = self._w32ctx()
        # Resolve the popup BY CONTENT first: after a submenu pick,
        # two #32768 windows can be open and first-match finds the
        # parent menu, which does not contain the target (E2, run
        # 46894859610). Fall back to the given popup when no popup
        # matches (MN_GETHMENU unreadable).
        resolved = self._find_popup_with_item(target, timeout=3.0)
        if resolved is not None:
            if resolved != popup_hwnd:
                self._log(f"menu {target!r}: resolved popup "
                          f"{resolved:#x} (was {popup_hwnd:#x})")
            popup_hwnd = resolved
        # Mechanism experiments (menu_mech): pure arms -- exactly
        # one mechanism is tried; a failure fails the step so the
        # result attributes cleanly. P0: F-key shortcut keystroke.
        # P1: MN_* drive of the #32768 window. P2: closed-loop
        # Down/Right/Return keystrokes. M1: mouse messages to the
        # #32768 window (P3). M2: MN_SELECTITEM. O1: shortcut
        # keystroke (any modifiers). O2: WM_COMMAND salvage
        # (packing + flags + SendMessage while open). O3: ordered
        # sequence -- its opener (dummy/attach) was DROPPED per
        # Opus 5.5; the pick half is M1. Default (None): the proven
        # chain (invoke -> WM_COMMAND -> arrows).
        if self.menu_mech == "p0":
            if self._menu_try_p0(popup_hwnd, owner_hwnd, target,
                                 done_fn):
                return True
            self._fail(step, f"menu item {target!r}: P0 shortcut "
                             "keystroke failed")
        if self.menu_mech == "p1":
            if self._menu_try_p1(popup_hwnd, owner_hwnd, target,
                                 done_fn):
                return True
            self._fail(step, f"menu item {target!r}: P1 MN_* drive "
                             "failed")
        if self.menu_mech == "p2":
            if self._menu_try_p2(popup_hwnd, owner_hwnd, target,
                                 done_fn):
                return True
            self._fail(step, f"menu item {target!r}: P2 keystroke "
                             "fallback failed")
        if self.menu_mech == "m1":
            if self._menu_try_m1(popup_hwnd, target, done_fn):
                return True
            self._fail(step, f"menu item {target!r}: M1 mouse-post "
                             "to #32768 failed")
        if self.menu_mech == "m2":
            if self._menu_try_m2(popup_hwnd, target, done_fn):
                return True
            self._fail(step, f"menu item {target!r}: M2 "
                             "MN_SELECTITEM failed")
        if self.menu_mech == "o1":
            if self._menu_try_o1(popup_hwnd, owner_hwnd, target,
                                 done_fn):
                return True
            self._fail(step, f"menu item {target!r}: O1 shortcut "
                             "keystroke failed")
        if self.menu_mech == "o2":
            if self._menu_try_o2(popup_hwnd, owner_hwnd, target,
                                 done_fn):
                return True
            self._fail(step, f"menu item {target!r}: O2 WM_COMMAND "
                             "salvage failed")
        if self.menu_mech == "o3":
            if self._menu_try_m1(popup_hwnd, target, done_fn,
                                 label="O3"):
                return True
            self._fail(step, f"menu item {target!r}: O3 ordered "
                             "sequence failed")
        # (1) UIA InvokePattern on the MenuItem: the resolved popup
        # first, then the grid form (the visible driver resolves
        # submenu items under the form -- UIA lists them twice, flat
        # + nested; found_index=0 disambiguates).
        try:
            app = self._uia()
            cands = [("popup", app.window(handle=popup_hwnd))]
            try:
                cands.append(("grid", app.window(
                    title_re="^TORA ", class_name="ThunderRT6FormDC")))
            except Exception:
                pass
            invoked = False
            for label, win in cands:
                try:
                    el = win.child_window(title=target,
                                          control_type="MenuItem",
                                          found_index=0)
                    el.wait("exists", timeout=3)
                    invoke_or_click(el, log=self._log,
                                    what=f"menu {target!r}")
                    invoked = True
                    break
                except Exception as e_c:
                    self._log(f"menu {target!r}: invoke via {label} "
                              f"failed: {e_c!r}")
                    continue
            if invoked:
                if _wait_raw(done_fn, 3.0):
                    return True
                self._log(f"menu {target!r}: invoke did not satisfy "
                          f"done_fn")
            else:
                self._log(f"menu {target!r}: invoke failed on all "
                          f"windows")
        except Exception as e:
            self._log(f"menu {target!r}: invoke failed: {e!r}")
        # (2) P2 closed-loop keystrokes (Opus 5.5) — replaces the
        # old WM_COMMAND + blind-arrows steps. The live SOLVE
        # popup dump (round 3, run 46955545953) proved why those
        # two could never pick 'Solve Problem': it is a SUBMENU
        # header (MF_POPUP, GetMenuItemID 0xFFFFFFFF), so there
        # is no command ID for WM_COMMAND (popup_menu_command_id
        # correctly returns None), and InvokePattern on it is a
        # silent no-op (returns OK, expands nothing — that is
        # ExpandCollapsePattern's job). The blind Down-count then
        # overshoots by one whenever the item is already
        # highlighted (invoke leaves it highlighted). P2 verifies
        # the highlight closed-loop before posting any Down, then
        # posts Right for submenu items / Return for leaves, with
        # the H6 disabled check and H7 caption re-read. Proven:
        # 8/8 P2 battery, 6/6 MCP e2e, round-3 proofs LP/MST/Queue.
        # The matcher is untouched (H7 exact+unique stands — the
        # dump resolves 'Solve Problem' to index 2 uniquely under
        # exact, raw-strip AND substring matching alike).
        try:
            if self._menu_try_p2(popup_hwnd, owner_hwnd, target,
                                 done_fn):
                return True
        except _SilentFail as e_p2:
            self._log(f"menu {target!r}: P2 failed: {e_p2!r}")
        self._fail(step, f"menu item {target!r}: invoke and P2 "
                         "closed-loop keystrokes all failed")

    def _elect(self, module, submodule):
        """Elect a module with no popup opening and no mouse.

        (1) WM_COMMAND with the live HMENU ID for ["MainMenu",
        module] (+ submodule path); success = option buttons appear.
        (2) UIA .invoke() on the MainMenu bar item, then .invoke()
        on the module item (and submodule item).
        (3) One round of posted F10 / Alt / SC_KEYMENU (0.5 s each)
        + mnemonic/arrows on the popup. There is NO restore+UIA-click
        fallback here — a failed election aborts the blind run.
        """
        w32 = self._w32ctx()
        main_hwnd = self._find_form(timeout=5.0)
        if not main_hwnd:
            self._fail("elect", "no main form")
        self.driver.proc = self.proc

        path = ["MainMenu", module]
        if submodule:
            path.append(submodule)
        if post_menu_command(w32, main_hwnd, path, log=self._log):
            if self._wait_raw_option_buttons(timeout=3.0):
                return "wm-command"
            self._log("elect: WM_COMMAND posted but no option buttons")
        # (2) UIA InvokePattern on the menu bar + module item.
        try:
            app = self._uia()
            main = app.window(title_re="^TORA ",
                              class_name="ThunderRT6FormDC")
            self._invoke_uia(main, title="MainMenu",
                             control_type="MenuItem",
                             what="MainMenu bar")
            self._invoke_uia(main, title=module,
                             control_type="MenuItem", what=module)
            if submodule:
                self._invoke_uia(main, title_re=f".*{re.escape(submodule)}.*",
                                 control_type="MenuItem",
                                 what=f"submodule {submodule!r}")
            if self._wait_raw_option_buttons(timeout=3.0):
                return "invoke"
            self._log("elect: invoke clicked but no option buttons")
        except Exception as e:
            self._log(f"elect: invoke failed: {e!r}")
        # (3) One round of posted menu openers, then the mnemonic.
        try:
            popup = None
            for name, fn in (
                    ("F10", lambda: _post_key(w32, main_hwnd, VK_F10)),
                    ("Alt", lambda: _post_key(w32, main_hwnd, VK_MENU,
                                              sys_key=True)),
                    ("SC_KEYMENU", lambda: w32["user32"].PostMessageW(
                        main_hwnd, WM_SYSCOMMAND, SC_KEYMENU, 0))):
                fn()
                popup = self._find_popup(timeout=0.5)
                if popup:
                    self._log(f"elect: menu opened by {name}")
                    break
            if popup:
                key = module[0].upper()
                _post_key(w32, popup, ord(key))
                if self._wait_raw_option_buttons(timeout=3.0):
                    return "posted-keys"
                self._log("elect: posted mnemonic did not elect")
            else:
                self._log("elect: no opener produced a popup")
        except Exception as e:
            self._log(f"elect: posted openers failed: {e!r}")
        self._fail("elect", f"module {module!r}: WM_COMMAND, invoke and "
                            "posted openers all failed")

    def _dialog_fill(self, problem_path):
        """Fill the Open dialog and commit it — no real mouse.

        UIA finds the controls (discovery only); WM_SETTEXT sets the
        filename (read-back verified); try_dialog_commit tries Enter,
        WM_COMMAND BN_CLICKED, UIA .invoke(), CDM_SETCONTROLTEXT.
        Raises _SilentFail when the dialog will not close.
        """
        w32 = self._w32ctx()
        dlg_hwnd = _wait_raw(lambda: _find_top_raw(
            w32, self.proc.pid, title_re=".*Open.*",
            class_name="#32770"), 5.0)
        if not dlg_hwnd:
            self._fail("dialog", "no Open dialog")
        app = self._uia()
        dlg = app.window(title_re=".*Open.*")
        # "exists", not "visible": the dialog is off-screen (E2) or
        # on a hidden desktop (E3) — UIA IsOffscreen is true either
        # way, and a wait("visible") would time out before the
        # pattern call is even attempted.
        dlg.wait("exists", timeout=10)
        try:
            file_combo = dlg.child_window(title="File name:",
                                          control_type="ComboBox")
            filename_edit = file_combo.child_window(control_type="Edit")
            filename_edit.wait("exists", timeout=5)
            fe_hwnd = filename_edit.element_info.handle
        except Exception:
            filename_edit = dlg.child_window(control_type="Edit",
                                             found_index=0)
            filename_edit.wait("exists", timeout=5)
            fe_hwnd = filename_edit.element_info.handle
        try:
            open_btn = dlg.child_window(title="Open",
                                        control_type="SplitButton")
            open_btn.wait("exists", timeout=5)
            ob_hwnd = open_btn.element_info.handle
        except Exception as e:
            self._fail("dialog", f"Open SplitButton not found: {e!r}")
        _set_text(w32, fe_hwnd, problem_path)
        back = _get_text(w32, fe_hwnd)
        if back != problem_path:
            self._fail("dialog-edit", f"WM_SETTEXT read-back mismatch: "
                                      f"{back!r}")
        method, closed = try_dialog_commit(
            w32, dlg_hwnd, fe_hwnd, ob_hwnd, problem_path,
            uia_dialog=dlg, log=self._log)
        if not closed:
            self._fail("dialog-open", "Enter, WM_COMMAND BN_CLICKED, "
                                      "InvokePattern and CDM all failed "
                                      "to close the dialog")
        return method


    def _solve_submenu(self, solve_mode, grid_hwnd, done_output):
        """Drive the post-Solve-Problem submenu per solve_mode.

        done_output(): True when the output screen is reachable
        (Go To Output Screen resolvable). Mirrors the visible
        driver's _solve_*_submenu dispatch, with _menu_pick.

        Failure 2 note: module/menu selection uses WM_COMMAND
        where a command ID exists (elect: post_menu_command with
        the live HMENU ID, tried first). These SUBMENU picks are
        the exception the rule allows: the popup items dispatch
        ONLY via TrackPopupMenu's return — Fixes 14/15/16/17
        proved a posted WM_COMMAND is ignored for them (the live
        SOLVE popup dump showed 'Solve Problem' is a submenu
        header, MF_POPUP, with no command ID at all). So the
        submenu picks stay on _menu_pick (UIA .invoke() first,
        then closed-loop keystrokes), never on a WM_COMMAND that
        cannot fire.
        """
        if solve_mode == "ip":
            return  # B&B runs directly; no submenu.
        if solve_mode in ("network", "flow", "queuing"):
            return  # No submenu after Solve Problem.
        if solve_mode == "transport":
            popup = self._find_popup(timeout=3.0)
            if not popup:
                self._fail("submenu", "no Transport submenu popup")
            self._menu_pick(popup, grid_hwnd, "Final solution",
                            done_output, "submenu-transport")
            return
        if solve_mode == "game":
            popup = self._find_popup(timeout=3.0)
            if not popup:
                self._fail("submenu", "no Game submenu popup")
            self._menu_pick(popup, grid_hwnd, "LP-based",
                            done_output, "submenu-game")
            return
        if solve_mode == "shortest":
            popup = self._find_popup(timeout=3.0)
            if not popup:
                self._fail("submenu", "no Shortest submenu popup")
            self._menu_pick(popup, grid_hwnd, "Shortest routes",
                            done_output, "submenu-shortest")
            return
        # LP: Algebraic -> Final solution.
        popup = self._find_popup(timeout=3.0)
        if not popup:
            self._fail("submenu", "no Algebraic submenu popup")
        self._menu_pick(popup, grid_hwnd, "Algebraic",
                        lambda: self._uia_menu_item_exists("Final solution"),
                        "submenu-algebraic")
        popup2 = self._find_popup(timeout=3.0)
        if not popup2:
            self._fail("submenu", "no Final-solution submenu popup")
        self._menu_pick(popup2, grid_hwnd, "Final solution",
                        done_output, "submenu-final")

    def _output_combos(self, solve_mode, from_node, to_node,
                       problem_path):
        """Pick output-screen ComboBoxes via win32 (messages only).

        Falls back to UIA .select() (pattern-based) when the win32
        select fails; the focus sampler records any steal the
        fallback causes. Load-bearing selections raise on failure
        (same as the visible driver).
        """
        app = self._uia()

        def _pick(auto_id, value, fatal, what):
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            combo = out_form.child_window(auto_id=auto_id,
                                          control_type="ComboBox",
                                          found_index=0)
            # "exists", not "visible" (same reason as the dialog:
            # off-screen / hidden-desktop windows are IsOffscreen).
            try:
                combo.wait("exists", timeout=10)
            except Exception as e:
                # Failure 3: the v3 12a hang surfaced as a bare
                # TimeoutError('timed out') from this wait, with
                # no step named. Prime suspects per Opus: the
                # scenario/Option2 selection never committed, so
                # the output combo was never populated. Name it.
                if isinstance(e, TimeoutError) or "timed out" in str(e):
                    raise StepTimeout(
                        "output-combos", 10.0,
                        f"{what} ComboBox never existed: {e!r} "
                        f"(scenario/Option2 selection probably never "
                        f"committed)") from e
                raise
            if self.driver._select_combo_win32(combo, value):
                self._log(f"combo {what}: win32 select {value!r} OK")
                return "win32"
            try:
                combo.select(value)
                # H9: UIA .select() does NOT verify — read the
                # selection back with CB_GETCURSEL/CB_GETLBTEXT
                # and fail on a mismatch (a no-op select must
                # not pass as a selected output option).
                try:
                    combo_hwnd = self.driver._hwnd(combo)
                except Exception:
                    combo_hwnd = None
                if combo_hwnd and self._verify_combo_selection(
                        combo_hwnd, value):
                    self._log(f"combo {what}: UIA .select() "
                              f"{value!r} OK (read-back verified)")
                    return "uia-select"
                raise RuntimeError(
                    "UIA .select() returned but the read-back "
                    f"selection is not {value!r}")
            except Exception as e:
                if fatal:
                    self._fail("select-output-option",
                               f"{what} select failed: {e!r}")
                self._log(f"combo {what}: select failed (non-fatal): "
                          f"{e!r}")
                return "failed"

        if solve_mode == "ip":
            _pick("15", getattr(self, "_ip_output_option", None)
                  or "Automated B&B", False, "IP output option")
        elif solve_mode == "queuing":
            _pick("15", "Scenario1", True, "Queuing output option")
        elif solve_mode == "flow":
            _pick("15", "Maximum flows", True, "Flow output option")
        elif solve_mode == "shortest":
            if to_node is None:
                to_node = NetworkProblem.from_file(problem_path).n
            _pick("13", f"N{from_node}", True, "Shortest From")
            _pick("11", f"N{to_node}", True, "Shortest To")

    def _silent_shot(self, tag):
        """Capture the current TORA form silently (evidence only).

        Tries printwindow, then wm_print (never bitblt: it reads the
        screen and leaks the user's desktop); records the method +
        blank score. A method returning blank on a hidden
        window is recorded, not used. Never raises, never activates.
        """
        if self.proc is None:
            return None
        w32 = self._w32ctx()
        form_hwnd = _find_top_raw(w32, self.proc.pid, title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
        if not form_hwnd:
            return None
        # bitblt is deliberately absent: it reads the screen DC and
        # captures the user's real desktop around the TORA form.
        for method in ("printwindow", "wm_print"):
            path = os.path.join(self.workdir,
                                f"silent-shot-{tag}-{method}.png")
            ok, blank = capture_window(w32, form_hwnd, method, path)
            self._log(f"silent shot {tag}: {method} ok={ok} "
                      f"blank={blank:.2f}")
            if ok and blank < 0.9:
                return {"method": method, "blank": round(blank, 3),
                        "path": path}
        return {"method": "none-blank", "blank": 1.0, "path": None}

    def _parse_and_validate(self, raw, solve_mode, problem_path,
                            from_node, to_node):
        """Parse the print text + validate, mirroring the visible
        driver (tora_driver._solve_lp_file_open, same dispatch).
        Parsers are per-mode. H8/H3/H4: the model-type header and
        the input echo are checked for EVERY status (a wrong-model
        or stale printout must fail even when its status is not
        optimal). Validation runs only when the status is optimal
        (a non-optimal status is itself the answer); H5 adds the
        LP dual-optimality proof and the IP brute-force proof on
        top of the driver's feasibility+objective check. Raises
        ValueError from the validators on a mismatch — a misread
        fails loudly instead of reaching the user.
        """
        if solve_mode == "transport":
            parsed = parse_transport_print_output(raw)
        elif solve_mode == "game":
            parsed = parse_game_print_output(raw)
        elif solve_mode == "network":
            parsed = parse_network_print_output(raw)
        elif solve_mode == "shortest":
            parsed = parse_shortest_print_output(raw)
        elif solve_mode == "flow":
            parsed = parse_flow_print_output(raw)
        elif solve_mode == "queuing":
            parsed = parse_queuing_print_output(raw)
        elif solve_mode == "ip" and getattr(
                self, "_ip_output_option", None) == "User-guided B&B":
            # Guided print is the B&B TREE, not the OUTPUT SUMMARY:
            # "Optimum solution encountered at subrpoblem N20" +
            # one block per subproblem (recon phase 6).
            parsed = parse_guided_bb_tree_print_output(raw)
            # Opus #13 S1: thread the optimization sense from
            # the problem file into the parsed tree -- the gate
            # (verify_guided_tree_complete) needs it, because
            # the open-node rule flips with the direction
            # (Maximize: z > optimum; Minimize: z < optimum).
            # The print CANNOT supply it: the input-echo
            # section is garbled (the sense word reads as
            # overlapping fragments). A missing sense fails
            # the gate as "unverified" (fail-closed).
            parsed["sense"] = IPProblem.from_file(problem_path).sense
        else:
            parsed = parse_print_output(raw)
        # H8: the print must be for the REQUESTED model; H3/H4:
        # TORA's echoed input must match the request. Both run
        # regardless of status — a stale file from solve A must
        # not answer request B, optimal-looking or not.
        parsed["model_check"] = _check_model_type(raw, solve_mode)
        parsed["echo_check"] = _check_input_echo(raw, solve_mode,
                                                 problem_path)
        self._log(f"model + echo checks OK: {parsed['model_check']} "
                  f"{parsed['echo_check']}")
        if parsed.get("status") == "optimal":
            try:
                if solve_mode == "ip":
                    validate_solution(IPProblem.from_file(problem_path),
                                      parsed)
                elif solve_mode == "transport":
                    validate_transport(
                        TransportProblem.from_file(problem_path), parsed)
                elif solve_mode == "game":
                    validate_game(GameProblem.from_file(problem_path),
                                  parsed)
                elif solve_mode == "network":
                    validate_network(
                        NetworkProblem.from_file(problem_path), parsed)
                elif solve_mode == "shortest":
                    validate_shortest(
                        NetworkProblem.from_file(problem_path), parsed)
                elif solve_mode == "flow":
                    validate_flow(NetworkProblem.from_file(problem_path),
                                  parsed)
                elif solve_mode == "queuing":
                    validate_queuing(
                        QueuingProblem.from_file(problem_path), parsed)
                else:
                    validate_solution(LPProblem.from_file(problem_path),
                                      parsed)
            except Exception as e:
                # Failure 6: salvage the parsed output on a
                # validation failure (e.g. a "balance failure") —
                # the caller/probe can still read what TORA
                # printed instead of losing it to the exception.
                try:
                    e.parsed = parsed
                except Exception:
                    pass
                raise
            self._log("solution validated: z = c.x and constraints hold")
            # H5: feasibility is not optimality. LP: KKT proof
            # from TORA's own printed dual prices. IP: brute
            # force for small instances (a skip is recorded, not
            # a pass).
            if solve_mode == "lp":
                parsed["optimality"] = validate_lp_optimality(
                    LPProblem.from_file(problem_path), parsed, raw)
                self._log("LP optimality proved (dual feasibility + "
                          "complementary slackness + strong duality): "
                          f"{parsed['optimality']}")
            elif solve_mode == "ip":
                parsed["optimality"] = validate_ip_bruteforce(
                    IPProblem.from_file(problem_path), parsed)
                self._log("IP brute-force check: "
                          f"{parsed['optimality']}")
        else:
            self._log(f"non-optimal status, validation skipped: "
                      f"{parsed.get('status')}")
        parsed["problem_file"] = problem_path
        return parsed

    def _delete_output_file(self, txt_path):
        """Delete the print output file before a solve (H4).

        A stale file must never pass as fresh. A file that cannot
        be deleted (locked by another process — Opus case 1's
        locked-print trigger) fails the step HERE with a clear
        error instead of letting the poll read the leftover.
        """
        if not os.path.exists(txt_path):
            return
        try:
            os.remove(txt_path)
            self._log(f"print: deleted stale output file {txt_path}")
        except OSError as e:
            raise _SilentFail(
                "print",
                f"stale output file {txt_path} cannot be deleted "
                f"(locked?): {e}; refusing to solve into a file "
                "whose freshness cannot be established")

    def _print_click_retry(self, attempts=3, pause=0.5):
        """BM_CLICK Write to Printer with retries (print-step flake).

        _click_print_button_win32 raises when the button lookup
        finds nothing -- on a cold start the button is sometimes
        not yet enumerated (LP print flake, battery run 46904149770:
        the whole solve failed on a lookup that would have worked
        a moment later). Retry the lookup+click a few times before
        failing. Returns True on success, False after all attempts.
        """
        for _n in range(attempts):
            try:
                self.driver._click_print_button_win32()
                return True
            except Exception as e:
                self._log(f"print: Write to Printer attempt {_n + 1}/"
                          f"{attempts} failed: {e!r}")
                time.sleep(pause)
        return False

    def _check_hidden_dialogs(self):
        """Raise when the watchdog saw a persistent error dialog (H13)."""
        wd = getattr(self, "_dialog_watchdog", None)
        if wd is not None:
            wd.check()
        # Failure 3: this runs inside the readiness polls as well
        # as at step boundaries, so it is also the per-step
        # deadline enforcement point for steps that poll.
        self._check_step_deadline()

    def _dismiss_or_surface_dialogs(self):
        """Dismiss KNOWN informational #32770 dialogs; SURFACE or
        FAIL on the rest (H13, Opus #11 Q4).

        Replaces the visible driver's _dismiss_modal_dialogs() in
        the silent flow: that helper used to click OK on ANY #32770,
        including a real error dialog — swallowing the error text
        the user needs. Here an error-like dialog (vbTora98 child
        or error-like title/text) raises _SilentFail with its
        title + texts; a KNOWN informational dialog (only
        "Optimum" in all evidence -- see KNOWN_INFORMATIONAL_
        DIALOG_TITLES in tora_driver.py) is OK-dismissed so the
        output screen's buttons unblock; "Open" / "Save?" are
        left alone (dedicated handlers own them); ANY other
        TORA-owned #32770 raises _SilentFail with a dump
        (title + texts) -- it is never silently dismissed, and
        "Open FileSave As Warning" is never answered with an
        automatic overwrite confirmation. Returns the dismissed
        titles (also appended to self._dialogs_dismissed for the
        silent evidence). Never raises except for the error-dialog
        / unknown-dialog _SilentFail.
        """
        w32 = self._w32ctx()
        err = _scan_hidden_dialog_errors(w32, self.proc.pid)
        if err is not None:
            raise _SilentFail("hidden-dialog",
                              "TORA showed an error dialog on the "
                              f"hidden desktop: {err}")
        dismissed = []
        for hwnd, title, cls in _enum_top_raw(w32, self.proc.pid):
            if cls != "#32770":
                continue
            action = _dialog_action(title)
            if action == "ignore":
                continue
            if action == "fail":
                texts = [t for (_h, _c, t)
                         in _descendants_raw(w32, hwnd) if t]
                raise _SilentFail(
                    "hidden-dialog",
                    "unknown dialog on the hidden desktop "
                    f"(not dismissed): {title!r}: "
                    f"{' | '.join(texts) if texts else '(no text)'}")
            for (h, _c, t) in _descendants_raw(w32, hwnd):
                if t in ("OK", "&OK"):
                    _bm_click(w32, h)
                    dismissed.append(title or "#32770")
                    break
        if dismissed:
            self._log(f"dismissed informational dialog(s): {dismissed}")
            self._dialogs_dismissed.extend(dismissed)
        return dismissed

    def _wait_option2_ready(self, main_hwnd, timeout=10.0):
        """Poll until Option2 exists AND is enabled, then click (H8).

        The old code retried a blind lookup 3x at 0.5 s — a fixed
        delay, not a readiness check; on a slow cold start it gave
        up after 1.5 s and fell back to visible. Now: poll every
        0.1 s until the radio (relative top 262, tolerance 20 px)
        exists and IsWindowEnabled is true, with a 10 s deadline.
        After the click, verify the click LANDED — BM_CLICK can
        "succeed" without VB6's Click handler ever updating the
        model. Returns the clicked HWND. Raises _SilentFail on
        timeout or on a failed check-read.

        P3 (diag run 46944869098 follow-up): a SUCCESSFUL Option2
        click DESTROYS the option-button frame — the click is a
        navigation action, not a state toggle (the bridge's own
        Fix 19 note says the form is "mid-transition" 3 ms after
        the click; the instrumented probe found the pick, its
        siblings, the form title and the form rect ALL gone after
        one posted BM_CLICK). Polling BM_GETCHECK on the dead
        window reads 0 forever, so the old verification failed
        every successful click. The verification now accepts
        EITHER: (a) BM_GETCHECK reads BST_CHECKED while the
        button still lives, OR (b) the button is gone AND TORA
        is still alive AND a post-transition form exists — the
        click navigated, which is the positive evidence. A click
        that misses leaves the button alive and unchecked, which
        still fails.
        """
        import ctypes
        w32 = self._w32ctx()
        user32 = w32["user32"]
        RECT = w32["RECT"]
        # Failure 2: the owner form must be ACTIVE on the hidden
        # desktop before its radio can respond. Best effort here
        # (a form that never activates is itself the failure, and
        # the poll below names it); the readiness loop re-checks
        # it on every pass via _wait_control_ready semantics.
        if main_hwnd and not self._ensure_owner_active(w32, main_hwnd):
            self._log("option2: owner form not active yet; polling "
                      "will re-check before acting")
        deadline = time.monotonic() + timeout
        target = None
        saw_candidate = False
        saw_enabled = False
        while time.monotonic() < deadline:
            self._check_hidden_dialogs()
            if not main_hwnd:
                time.sleep(0.1)
                continue
            form_rect = _w32_rect(user32, RECT, main_hwnd)
            if not form_rect:
                time.sleep(0.1)
                continue
            best, self._option2_diag = _pick_option2_raw(w32, main_hwnd)
            if best is not None:
                saw_candidate = True
                cand = best
                try:
                    if user32.IsWindowEnabled(cand):
                        saw_enabled = True
                        target = cand
                        break
                except Exception:
                    pass
            time.sleep(0.1)
        if target is None:
            # Failure 2: "not ready" (no candidate ever appeared —
            # prerequisites still converging) vs "never" (a
            # candidate existed and was enabled-stable, yet the
            # target never resolved — hard-fail with state).
            if saw_candidate and saw_enabled:
                raise _SilentFail(
                    "option2",
                    f"Option2 radio never became ready within "
                    f"{timeout}s (candidate seen and enabled, but "
                    f"the target never resolved — prerequisites met "
                    f"and stable)")
            raise _SilentFail(
                "option2",
                f"Option2 radio never became ready within {timeout}s "
                f"({getattr(self, '_option2_diag', '?')}; "
                f"candidate_seen={saw_candidate} "
                f"enabled_seen={saw_enabled} — not ready, "
                f"prerequisites still converging)")
        # Verify the click LANDED. SendMessageW with a c_void_p
        # restype returns None for a 0 result — normalize to 0 so
        # the check reads as an integer state, not a None.
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.IsWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindow.restype = ctypes.c_bool

        def _getcheck(hwnd):
            try:
                return user32.SendMessageW(hwnd, BM_GETCHECK, 0, 0) or 0
            except Exception:
                return None

        if _getcheck(target) == BST_CHECKED:
            self._log("option2: already BST_CHECKED before click")
            return target
        # Failure 2: verify the post return + GetLastError — a
        # rejected BM_CLICK post is a failed act, not a click.
        posted = bool(user32.PostMessageW(target, BM_CLICK, 0, 0))
        if not posted:
            try:
                err = w32["kernel32"].GetLastError()
            except Exception:
                err = "?"
            raise _SilentFail(
                "option2",
                f"BM_CLICK post rejected, GetLastError={err}")
        self._log(f"raw Option2 BM_CLICK hwnd={target:#x}")
        check_deadline = time.monotonic() + 5.0
        while time.monotonic() < check_deadline:
            state = _getcheck(target)
            if state == BST_CHECKED:
                self._log("option2: BM_GETCHECK == BST_CHECKED")
                return target
            # A dead window reads 0 from BM_GETCHECK, so a plain
            # 0 is ambiguous — IsWindow is the discriminator. A
            # successful click navigates and destroys the button:
            # confirm the navigation, don't poll a dead window.
            # TORA alive + a post-transition form present = the
            # click landed.
            if not user32.IsWindow(target):
                if self.proc is not None \
                        and self.proc.poll() is None:
                    nxt = self._find_form(timeout=2.0)
                    if nxt:
                        self._log(
                            "option2: button destroyed by the "
                            "click, TORA alive, new form "
                            f"{nxt:#x} present (navigated)")
                        return target
                raise _SilentFail(
                    "option2",
                    "Option2 button vanished but no "
                    "post-transition form (TORA may have died)")
            time.sleep(0.1)
        raise _SilentFail(
            "option2",
            "BM_CLICK posted but BM_GETCHECK never read BST_CHECKED "
            "and the button stayed alive (VB6 Click handler did "
            "not update the model)")

    def _verify_combo_selection(self, combo_hwnd, value):
        """Read a ComboBox's selected text back (H9).

        The win32 select path verifies CB_GETCURSEL itself; this
        is the read-back for the UIA .select() fallback, which does
        not verify. Returns True when the selected text equals
        `value`. Never raises.
        """
        import ctypes
        try:
            w32 = self._w32ctx()
            user32 = w32["user32"]
            user32.SendMessageW.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p,
                ctypes.c_void_p]
            user32.SendMessageW.restype = ctypes.c_void_p
            idx = user32.SendMessageW(combo_hwnd, CB_GETCURSEL, 0, 0)
            if idx is None or idx < 0:
                return False
            n = user32.SendMessageW(combo_hwnd, CB_GETLBTEXTLEN, idx, 0)
            if n is None or n < 0:
                return False
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.SendMessageW(combo_hwnd, CB_GETLBTEXT, idx, buf)
            return buf.value == value
        except Exception:
            return False

    def _poll_print_file(self, txt_path, timeout=30.0,
                         attempt_start_wall=None):
        """Poll for the print file (stable 300 ms + openable) or error.

        Raw win32 only (ported from the remembered probe): mirrors
        the driver's _click_print_and_wait poll without a UIA wrapper.
        H3: when `attempt_start_wall` (time.time() at the print
        click) is given, the file's mtime MUST be newer than the
        attempt start — a file left over from an earlier attempt
        (e.g. the delete failed because it was locked) fails here
        instead of passing as a fresh result. H13: hidden-desktop
        error dialogs are scanned every second inside the poll, so
        a MsgBox surfaces as a structured error instead of a
        30 s silent wait.
        """
        w32 = self._w32ctx()
        deadline = time.monotonic() + timeout
        last_size = -1
        stable_since = None
        last_dialog_scan = 0.0
        while True:
            form_hwnd = _find_top_raw(w32, self.proc.pid,
                                      title_re="^TORA ",
                                      class_name="ThunderRT6FormDC")
            if form_hwnd:
                err_hwnd = _find_child_raw(w32, form_hwnd,
                                           text="vbTora98")
                if err_hwnd is not None:
                    texts = [t for (_h, _c, t)
                             in _descendants_raw(w32, err_hwnd) if t]
                    raise _SilentFail(
                        "print",
                        "vbTora98 error dialog: " + " | ".join(texts))
            if time.monotonic() - last_dialog_scan >= 1.0:
                last_dialog_scan = time.monotonic()
                err = _scan_hidden_dialog_errors(w32, self.proc.pid)
                if err is not None:
                    raise _SilentFail(
                        "hidden-dialog",
                        "TORA showed an error dialog on the hidden "
                        f"desktop: {err}")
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
                                if attempt_start_wall is not None:
                                    mtime = os.path.getmtime(txt_path)
                                    if mtime <= attempt_start_wall:
                                        raise _SilentFail(
                                            "print",
                                            "print file mtime "
                                            f"{mtime:.1f} is not "
                                            "newer than this "
                                            "attempt's start "
                                            f"{attempt_start_wall:.1f} "
                                            "— stale output from "
                                            "an earlier attempt")
                                return raw.decode("cp1252",
                                                  errors="replace")
                else:
                    last_size = size
                    stable_since = None
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.1)

    # -- the blind flow --------------------------------------------------
    def _answer_save_dialog(self, grid_hwnd, timeout=3.0):
        """Answer a Save? dialog with No (raw enum, no visibility).

        The dialog ("Do you wish to save data?", Yes/No/Cancel)
        appears after the SOLVE Menu click (and, for some modules,
        after the grid loads). It is a CHILD of the grid form, or a
        top-level #32770 window (Transport). It is modal: the SOLVE
        popup cannot appear until it is answered -- the blind flow
        used to wait for the popup only and timed out here (E2, run
        46893174568). Returns True when a dialog was found and
        answered. Never raises; logs.
        """
        w32 = self._w32ctx()
        save_hwnd = None
        if grid_hwnd:
            save_hwnd = _wait_raw(lambda: _find_child_raw(
                w32, grid_hwnd, text="Save?"), timeout)
        if save_hwnd is None:
            save_hwnd = _wait_raw(lambda: _find_top_raw(
                w32, self.proc.pid, title="Save?",
                class_name="#32770"), 0.5)
        if save_hwnd is None:
            self._log("save-dialog: none appeared")
            return False
        no_btn = None
        for (h, _c, t) in _descendants_raw(w32, save_hwnd):
            if t in ("No", "&No"):
                no_btn = h
                break
        if no_btn is None:
            self._log("save-dialog: Save? has no No button")
            return False
        _bm_click(w32, no_btn)
        time.sleep(0.3)
        self._log("save-dialog: answered No (bm-click)")
        # Q4 audit #9: the answer is recorded in the result, not
        # just a log line.
        self._dialogs_answered.append("Save?: No")
        return True

    def _raw_button_any_form(self, text):
        """(form_hwnd, btn_hwnd) of the first live TORA form whose
        descendants include a button with exact `text` (raw enum).

        "Final solution" opens a NEW screen (new form); the
        input-screen hwnd is stale (visible driver run-25). Scanning
        all live forms is robust to the replacement -- the old
        single-form lookups checked a dead form and never found the
        button (E2, run 46896396133). Returns (None, None) when no
        form has the button.
        """
        w32 = self._w32ctx()
        for hwnd, _t, cls in _enum_top_raw(w32, self.proc.pid):
            if cls != "ThunderRT6FormDC":
                continue
            btn = self._raw_button(hwnd, text)
            if btn is not None:
                return hwnd, btn
        return None, None

    def _goto_output_resolvable(self, grid_hwnd=None):
        # Any live form: "Final solution" opens a NEW screen, so the
        # grid hwnd passed in is stale (visible driver run-25).
        return self._raw_button_any_form(
            "Go To Output Screen")[0] is not None

    def _output_screen_ready(self):
        # Any live form (same replacement reason as above).
        return self._raw_button_any_form(
            "Write to Printer")[0] is not None

    def _log_solve_popup_state(self, w32, grid_hwnd, label):
        """Dump the TORA window state when the SOLVE popup is missing.

        Battery v5: the popup miss recurs on inputs TORA rejects
        (queuing sys>src, malformed LP). Logs every top-level
        window of the TORA pid, the SOLVE Menu button + enabled
        state, the hidden-dialog watchdog error, and any TORA
        error dialog. Returns the dialog text when one is present
        (the caller fails with it as the TORA-side refusal),
        else None. Never raises.
        """
        try:
            tops = _enum_top_raw(w32, self.proc.pid)
            summary = "; ".join(
                f"{h:#x}/{c}/{t[:40]!r}" for h, t, c in tops)
            self._log(f"{label}: top windows: {summary or '(none)'}")
        except Exception as e:  # noqa: BLE001
            self._log(f"{label}: top-window enum failed: {e!r}")
        try:
            btn = self._raw_button(grid_hwnd, "SOLVE Menu")
            if btn is None:
                self._log(f"{label}: SOLVE Menu button not found")
            else:
                enabled = bool(w32["user32"].IsWindowEnabled(btn))
                self._log(f"{label}: SOLVE Menu btn={btn:#x} "
                          f"enabled={enabled}")
        except Exception as e:  # noqa: BLE001
            self._log(f"{label}: SOLVE button check failed: {e!r}")
        try:
            wd = getattr(self, "_dialog_watchdog", None)
            if wd is not None and getattr(wd, "error", None):
                self._log(f"{label}: watchdog error: {wd.error}")
        except Exception:
            pass
        try:
            dlg = _scan_hidden_dialog_errors(w32, self.proc.pid)
            if dlg is not None:
                self._log(f"{label}: TORA error dialog: {dlg}")
            return dlg
        except Exception as e:  # noqa: BLE001
            self._log(f"{label}: dialog scan failed: {e!r}")
            return None

    def _solve_problem_via_menu(self, w32, grid_hwnd, solve_mode,
                                done_output):
        """Steps (7)+(8) via the SOLVE Menu (the default path).

        Click SOLVE Menu (Save? first), pick Solve Problem from
        the popup, then the per-mode submenu. The Fix-14/15 leaf
        jumps are removed (proven dead -- see _blind_flow note).
        menu_mech selects the pick mechanism (p0/p1/p2/m1/m2/o1/
        o2/o3); o1/p0 skip the menu via a shortcut keystroke.
        No foreground prerequisite here: Opus 5.5 showed the popup
        DOES open on the hidden desktop and menu activation does
        not depend on foreground -- the dummy-window +
        AttachThreadInput approach is DROPPED.
        """
        # No foreground prerequisite: Opus 5.5 (session f0a07fe9)
        # showed the popup DOES open on the hidden desktop -- the
        # dummy window + AttachThreadInput approach is DROPPED
        # (AttachThreadInput fails across desktops and solves a
        # problem we don't have). The SOLVE click below is a plain
        # posted BM_CLICK.
        solve_btn = self._raw_button(grid_hwnd, "SOLVE Menu")
        if solve_btn is not None:
            posted = _bm_click(w32, solve_btn)
            self._log(f"solve-problem: BM_CLICK posted={posted} "
                      f"btn={solve_btn:#x}")
            method = "bm-click"
        else:
            app = self._uia()
            main = app.window(title_re="^TORA ",
                              class_name="ThunderRT6FormDC")
            method = self._invoke_uia(main, title="SOLVE Menu",
                                      control_type="Button",
                                      what="SOLVE Menu")
        # Clicking SOLVE Menu FIRST pops the modal Save? dialog
        # (visible driver): the popup cannot appear until it is
        # answered No. Waiting for the popup only timed out here
        # (E2, run 46893174568).
        self._answer_save_dialog(grid_hwnd, timeout=3.0)
        popup = self._find_popup(timeout=3.0)
        if not popup:
            # Battery v5 (12c2/12d-99999, c3-unstable/malformed):
            # the popup miss recurs on inputs TORA itself rejects
            # (sys>src, malformed file). A TORA error/validation
            # dialog is modal: it swallows the SOLVE click AND is
            # the TORA-side refusal the probes need. Surface it
            # instead of re-clicking blindly, and dump the window
            # state so the cause is diagnosable from the job log.
            dlg = self._log_solve_popup_state(
                w32, grid_hwnd, "solve-problem: first popup miss")
            if dlg is not None:
                self._fail("solve-problem",
                           f"TORA error dialog: {dlg}")
            # Case 17 v4 (12d-99999 "no SOLVE Menu popup"): the
            # Save? dialog is modal — if it appears AFTER the 3 s
            # answer window above, the popup wait runs while the
            # modal dialog blocks the popup and fails even though
            # the SOLVE click landed. Answer it late and re-click
            # once (same retry philosophy as dialog-open Fix 19)
            # before failing.
            self._log("solve-problem: no popup; re-answering Save? "
                      "and re-clicking SOLVE Menu once")
            self._answer_save_dialog(grid_hwnd, timeout=3.0)
            solve_btn = self._raw_button(grid_hwnd, "SOLVE Menu")
            if solve_btn is not None:
                posted = _bm_click(w32, solve_btn)
                self._log(f"solve-problem: retry BM_CLICK "
                          f"posted={posted} btn={solve_btn:#x}")
            else:
                try:
                    app = self._uia()
                    main = app.window(title_re="^TORA ",
                                      class_name="ThunderRT6FormDC")
                    self._invoke_uia(main, title="SOLVE Menu",
                                     control_type="Button",
                                     what="SOLVE Menu")
                except Exception as e:
                    # Best-effort re-click: a failed re-click falls
                    # through to the popup re-check + named fail
                    # below instead of masking it.
                    self._log(f"solve-problem: retry re-click failed: "
                              f"{e!r}")
            self._answer_save_dialog(grid_hwnd, timeout=3.0)
            popup = self._find_popup(timeout=3.0)
        if not popup:
            dlg = self._log_solve_popup_state(
                w32, grid_hwnd, "solve-problem: retry popup miss")
            if dlg is not None:
                self._fail("solve-problem",
                           f"TORA error dialog: {dlg}")
            self._fail("solve-problem", "no SOLVE Menu popup")
        if solve_mode == "transport":
            done_output = lambda: self._output_screen_ready()
        else:
            done_output = lambda: self._goto_output_resolvable(grid_hwnd)
        # No popup leaf jump here: Fix 15 is proven dead -- the
        # popup HMENU walk finds the leaf ID, but the posted
        # WM_COMMAND is ignored (popup items dispatch only via
        # TrackPopupMenu's return; Fixes 15/16/17). The jump used to
        # burn ~6 s/solve (1 s Save? wait + 5 s done_fn wait) before
        # the menu chain ran. The chain below is the only path.
        if solve_mode in ("lp", "transport", "game", "shortest"):
            # A submenu follows ("Algebraic", "Final solution",
            # "LP-based", "Shortest routes"): success = a NEW popup
            # appeared, not the one just used. "Go To Output Screen"
            # only exists after the submenu (step 8) -- using it here
            # failed all three pick methods (E2, run 46893985501).
            done_step7 = (lambda: self._find_popup(
                timeout=0.0, exclude=popup) is not None)
        else:
            # IP / network / flow / queuing: no submenu; the pick
            # leads straight to the output screen.
            done_step7 = done_output
        # (The foreground prerequisite ran BEFORE the SOLVE Menu
        # click above -- a late dummy here would miss
        # TrackPopupMenu's modal loop entirely.)
        self._menu_pick(popup, grid_hwnd, "Solve Problem", done_step7,
                        "solve-problem")
        self._end_step(method, "Solve Problem picked")
        # (8) Submenu (LP Algebraic -> Final; Transport/Game/Shortest).
        self._begin_step("submenu")
        self._solve_submenu(solve_mode, grid_hwnd, done_output)
        self._end_step("menu-pick", solve_mode)

    def _label5_coords(self, timeout=3.0):
        """Live Label5 click coords from the Option1 rect, or None.

        Opus fix #2, Failure 2: coordinates are re-asked LIVE on
        every attempt, never posted to a cached/fallback rect. The
        known (524, 324) is a DIAGNOSTIC ONLY — it names where the
        label used to be, and must never be a post target (a post
        there clicks empty space when the form moved). Returns
        (x, y) in screen coords, or None when no live rects
        appear within `timeout`.
        """
        _lb_hwnd, _lb_rects = self._raw_option_button_rects(
            timeout=timeout)
        if not _lb_rects:
            return None
        _l, _lb_top, _lb_right, _lb_bottom = max(
            _lb_rects, key=lambda r: r[1])
        return (_lb_right + 100, (_lb_top + _lb_bottom) // 2)

    def _guided_bb_loop(self, branch_order, nvars):
        """Drive TORA's User-guided B&B tree (Opus case 8).

        Message-only: every act is a PostMessage WM_LBUTTONDOWN/UP
        to a grid hwnd on the hidden desktop (_post_click) -- the
        real cursor never moves, no SendInput, no click_input. The
        coordinates are computed at runtime from the ENUMERATED
        grid rects. Layout (recon phases 3-6, 1024x768 runner
        desktop): tree-grid rows ~21 px, 4 rows per tree level,
        level-0 header at grid top + 12; branch grid Value row
        frac 0.625; var columns share the grid width after a ~40%
        label column (2 vars measured: x1 0.558, x2 0.854).
        The frame title is the ground truth after every node
        click, in either of its two captions (ug7): "Click
        BRANCHING variable (Nxx)" (branchable node) or
        "Subproblem Nxx -- Best Bound" (the incumbent node,
        which needs no branching -- the frame is matched by
        its rect [399, 193, 625, 293], never by caption). A
        branch is verified by finding a NEW node title at the
        expected child position (level 0 only -- level >= 1
        branches are recorded as ASSUMED, no child-click verify).
        A variable click TORA rejects ("Target variable is
        already integer" dialog, or no children appear) falls
        through to the next variable in branch_order. Scans
        levels 0-1 ONLY (level-2 nodes are never expanded: the
        x1-first tree completes at 5 nodes, while the x2-first
        tree leaves N31 open and the driver returns unsupported;
        the grid auto-scrolls
        horizontally after deeper branches, which invalidates
        the x-fraction model for L2 clicks). Opus #11 Q2: the
        loop NEVER returns a partial tree as a success -- after
        the print is read, the caller runs
        verify_guided_tree_complete(), which fails loudly with
        "unsupported" (tree needs a level>=2 click) or
        "unverified" (a recorded branch is not confirmed by the
        print, or no optimum block). Returns the visited report;
        raises _SilentFail("guided-bb", ...) loudly on any
        unexpected state.
        """
        w32 = self._w32ctx()
        user32 = w32["user32"]
        form = self._find_form(timeout=5.0)
        if form is None:
            self._fail("guided-bb", "no output form")
        report = {"order": list(branch_order), "nvars": nvars,
                  "visited": {}, "clicks": [], "dialogs": []}
        visited = {}  # node id -> {"branched": var or None}
        seen_pos = {}  # (level, idx) -> node id (learned)
        empty_pos = set()  # (level, idx) with no node after both row tries
        level_row = {}  # level -> row-center offset from grid top

        def children():
            out = []
            for (hwnd, cls, text) in _descendants_raw(w32, form):
                r = _w32_rect(user32, w32["RECT"], hwnd)
                out.append({"hwnd": hwnd, "class": cls, "text": text,
                            "rect": r})
            return out

        def branch_frame(ch):
            """The frame that holds the branch grid. It is ALWAYS
            at [399, 193, 625, 293] -- match by RECT, not by
            caption: ug7 proved the SAME frame switches caption
            between "Click BRANCHING variable (Nxx)" (branchable
            node selected) and "Subproblem Nxx -- Best Bound"
            (the incumbent node selected). Matching by caption
            made the frame 'vanish' (v5r6/v5r7) whenever the
            incumbent was clicked."""
            for c in ch:
                if c["class"] != "ThunderRT6Frame" or not c["rect"]:
                    continue
                r = c["rect"]
                if abs(r[0] - 399) <= 5 and abs(r[1] - 193) <= 5 and \
                        abs(r[2] - 625) <= 5 and abs(r[3] - 293) <= 5:
                    return c
            for c in ch:
                if c["class"] == "ThunderRT6Frame" and \
                        c["text"].startswith("Click BRANCHING variable"):
                    return c
            return None

        def frame_title(ch):
            f = branch_frame(ch)
            return f["text"] if f else None

        def node_id(title):
            if not title:
                return None
            m = re.search(r"\((N\d+)\)", title)
            if m:
                return m.group(1)
            m = re.search(r"Subproblem (N\d+)", title)
            return m.group(1) if m else None

        def is_complete_title(title):
            """A 'Subproblem Nxx -- ...' caption means the node
            needs no branching (incumbent / best bound /
            fathomed / infeasible -- ug7: clicking N20, the
            integer optimum, shows 'Subproblem N20 -- Best
            Bound' instead of the branching prompt)."""
            return bool(title) and title.startswith("Subproblem")

        def tree_grid(ch):
            best = None
            for c in ch:
                if c["class"] != "MSFlexGridWndClass" or not c["rect"]:
                    continue
                h = c["rect"][3] - c["rect"][1]
                if best is None or h > best[1]:
                    best = (c, h)
            return best[0] if best else None

        def branch_grid(ch):
            # The grid inside the branch frame. In 'Subproblem'
            # mode the same grid shows the subproblem's data, not
            # branching variables -- callers must only use it
            # when the frame is in branching mode (checked via
            # is_complete_title), so this stays a pure lookup.
            frame = branch_frame(ch)
            if frame is None:
                return None
            frame = frame["rect"]
            for c in ch:
                if c["class"] != "MSFlexGridWndClass" or not c["rect"]:
                    continue
                r = c["rect"]
                if (r[0] >= frame[0] and r[1] >= frame[1]
                        and r[2] <= frame[2] + 5
                        and r[3] <= frame[3] + 5):
                    return c
            return None

        def post_click_at(hwnd, sx, sy):
            cx, cy = _screen_to_client(w32, hwnd, sx, sy)
            ok = _post_click(w32, hwnd, cx, cy)
            report["clicks"].append(
                {"hwnd": hex(hwnd), "screen": [sx, sy],
                 "client": [cx, cy], "posted": ok})
            self._log(f"guided-bb post-click screen=({sx},{sy}) "
                      f"client=({cx},{cy}) posted={ok}")
            return ok

        def wait_title(old, timeout=2.0):
            """Wait until the frame title is a node title
            DIFFERENT from old, or the timeout expires. A
            transient redraw title (no node id) must NOT end
            the wait early: v5r6 showed the title flickering
            to a no-node value within 0.1 s of a click that
            actually selected the node, and the old 'any change
            returns' rule threw the selection away (the L1/L2
            scan then found nothing after a good branch)."""
            deadline = time.monotonic() + timeout
            last = frame_title(children())
            while time.monotonic() < deadline:
                t = frame_title(children())
                last = t
                if t != old and node_id(t) is not None:
                    return t
                time.sleep(0.1)
            return last

        def check_dialog():
            """A #32770 after a variable click. Returns
            "already-integer" (dismissed), another text (caller
            fails), or None (no dialog)."""
            for (hwnd, title, cls) in _enum_top_raw(w32, self.proc.pid):
                if cls != "#32770":
                    continue
                texts = [t for (_h, _c, t) in
                         _descendants_raw(w32, hwnd)]
                joined = " ".join(texts)
                if "already integer" in joined:
                    for (h, _c, t) in _descendants_raw(w32, hwnd):
                        if t in ("OK", "&OK"):
                            _bm_click(w32, h)
                            break
                    report["dialogs"].append(
                        "Target variable is already integer")
                    self._log("guided-bb: variable already integer "
                              "(dialog dismissed)")
                    return "already-integer"
                if texts:
                    return f"unexpected dialog: {title!r} {texts[:3]!r}"
            return None

        def var_col_frac(var):
            try:
                j = int(var[1:]) - 1
            except Exception:
                self._fail("guided-bb", f"bad variable name {var!r}")
            # Label column ~40%; the var columns share the rest.
            return 0.40 + (j + 0.5) * (0.60 / max(nvars, 1))

        def click_node(level, idx):
            """Click a candidate node-header position; return
            (node id, complete) or (None, False). 'complete'
            means the frame shows 'Subproblem Nxx -- ...': the
            node needs no branching (ug7). Tries the learned
            row offset, then +21 px (a node block is 4-5 rows).
            The -21 fallback is GONE: v5r7 showed a click 21 px
            ABOVE the header landing on the connector/empty
            area and killing the frame; +21 stays inside the
            node's bar (v5r7: (450, 440) re-selected N20 fine).
            The grid is re-enumerated before EVERY attempt: v5r6
            showed the tree grid moving between clicks (it widens
            as children appear), so a rect read once per call
            goes stale mid-loop.
            Re-clicking an ALREADY-SELECTED node returns None
            under the old 'title must change' rule (v5r8: the
            scan re-clicked N20 after the verify and concluded
            the position was empty, so try_branch(N20) never
            ran). So: if the frame ALREADY names this
            position's recorded node, return it at once."""
            base = level_row.get(level, {0: 10, 1: 102, 2: 192}[level])
            title_before = frame_title(children())
            nid_before = node_id(title_before)
            if nid_before is not None and \
                    seen_pos.get((level, idx)) == nid_before:
                return nid_before, is_complete_title(title_before)
            for dy in (0, 21):
                ch = children()
                grid = tree_grid(ch)
                if grid is None:
                    self._fail("guided-bb", "no tree grid")
                r = grid["rect"]
                w = r[2] - r[0]
                x = r[0] + int(w * (2 * idx + 1) / (2 * (2 ** level)))
                y = r[1] + int(base + dy)
                self._log(f"guided-bb click_node L{level} idx{idx} "
                          f"grid={r} -> ({x},{y})")
                if not post_click_at(grid["hwnd"], x, y):
                    continue
                title = wait_title(title_before, timeout=1.0)
                self._log(f"guided-bb click_node L{level} idx{idx} "
                          f"title after click: {title!r}")
                nid = node_id(title)
                if nid is not None and title != title_before:
                    level_row[level] = base + dy
                    seen_pos[(level, idx)] = nid
                    return nid, is_complete_title(title)
            empty_pos.add((level, idx))
            return None, False

        def try_branch(nid, level, idx):
            """Try variables in order at the selected node nid.
            Returns the branched variable, or None when the node
            needs no branching (integer / infeasible)."""
            for var in branch_order:
                ch = children()
                bg = branch_grid(ch)
                if bg is None:
                    # The branch grid empties when the node is
                    # deselected (v5r6: after a failed verify the
                    # frame lost its grid, so the next variable
                    # failed before clicking). Re-select the node
                    # once; only fail if the grid is still gone.
                    self._log(f"guided-bb: no branch grid at {nid}; "
                              f"re-selecting node")
                    click_node(level, idx)
                    ch = children()
                    bg = branch_grid(ch)
                if bg is None:
                    grids = [(c["class"], c["rect"]) for c in ch
                             if c["class"] == "MSFlexGridWndClass"]
                    self._fail("guided-bb",
                               f"no branch grid at {nid} "
                               f"(grids={grids})")
                r = bg["rect"]
                x = r[0] + int((r[2] - r[0]) * var_col_frac(var))
                y = r[1] + int((r[3] - r[1]) * 0.625)
                self._log(f"guided-bb branch {nid} var={var} "
                          f"grid={r} -> ({x},{y})")
                title_before = frame_title(ch)
                if not post_click_at(bg["hwnd"], x, y):
                    continue
                # The "already integer" dialog can arrive up to ~1 s
                # after the click; poll for it instead of one shot.
                dlg = None
                for _ in range(5):
                    time.sleep(0.2)
                    dlg = check_dialog()
                    if dlg is not None:
                        break
                if dlg == "already-integer":
                    continue
                if dlg is not None:
                    self._fail("guided-bb", dlg)
                if level == 0:
                    # Verify: the left child must appear. Click
                    # its header position (same row-fallback
                    # machinery) and look for a NEW node title.
                    # A 'Subproblem' title also confirms the
                    # branch (the child is the incumbent -- ug7)
                    # and the scan will mark it complete instead
                    # of branching it.
                    child, _complete = click_node(level + 1, 2 * idx)
                    if child is not None and child != nid:
                        self._log(f"guided-bb: {nid} branched on "
                                  f"{var} -> child {child}")
                        return var
                else:
                    # Level >= 1: NO child-click verify. The L2
                    # row is unproven (v5r8: y=503 lands in the
                    # L1 band) and the grid auto-scrolls
                    # horizontally after deeper branches, which
                    # invalidates the x-fraction model. A branch
                    # click with no rejecting dialog is recorded
                    # as assumed; the PRINT is the ground truth
                    # for the full tree (the probe asserts from
                    # it, not from this report).
                    self._log(f"guided-bb: {nid} branched on {var} "
                              f"(assumed, no dialog; print judges)")
                    return var
                # No children: the variable was rejected silently
                # (or the child row is off) -- re-select the node
                # and try the next variable.
                self._log(f"guided-bb: {var} at {nid} produced no "
                          f"child; trying next variable")
                click_node(level, idx)
            return None

        for _round in range(30):
            self._check_step_deadline()
            progressed = False
            # Levels 0-1 ONLY. Level-2 nodes are leaves in the
            # asserted case-8 trees (their children, if any,
            # are not asserted -- the print judges the full
            # tree), and the grid auto-scrolls horizontally
            # after deeper branches (ug6b screenshot: N10/N20
            # scrolled off-screen), which invalidates the
            # x-fraction model for L2 clicks. This is a
            # documented limitation of the guided loop, not a
            # claim about TORA.
            for level in range(0, 2):
                for idx in range(2 ** level):
                    if (level, idx) in empty_pos:
                        continue
                    if seen_pos.get((level, idx)) in visited:
                        continue
                    nid, complete = click_node(level, idx)
                    if nid is None or nid in visited:
                        continue
                    if complete:
                        # 'Subproblem Nxx -- ...': the node needs
                        # no branching (ug7: the incumbent shows
                        # its details instead of the prompt).
                        visited[nid] = {"branched": None,
                                        "level": level, "idx": idx,
                                        "complete": True,
                                        "assumed": False}
                        progressed = True
                        break
                    branched = try_branch(nid, level, idx)
                    # Opus #11 Q2: level-0 branches are verified
                    # by the child click inside try_branch;
                    # level>=1 branches are ASSUMED (no child
                    # verify) and must be confirmed by the print
                    # in verify_guided_tree_complete().
                    visited[nid] = {"branched": branched,
                                    "level": level, "idx": idx,
                                    "assumed": bool(
                                        branched is not None
                                        and level >= 1)}
                    progressed = True
                    break
                if progressed:
                    break
            if not progressed:
                break
        report["visited"] = visited
        self._log(f"guided-bb done: visited={visited}")
        if not visited:
            self._fail("guided-bb", "no node was ever selected")
        return report

    def _blind_flow(self, problem_path, module, solve_mode, submodule,
                    from_node, to_node):
        """The full silent solve. Returns the parsed result dict.

        Step order mirrors the visible driver's _solve_lp_file_open:
        launch (hidden/off-screen) -> splash -> elect -> Option2 ->
        Label5 -> dialog fill/commit -> Save? -> Solve Problem ->
        submenu -> Go To Output -> output combos -> All Iterations
        -> print -> parse + validate. Every activation is a message
        or a UIA pattern; the real mouse is never used.
        """
        w32 = self._w32ctx()
        t0 = time.monotonic()
        self.driver.proc = self.proc
        # H4: delete any stale print output BEFORE this solve
        # starts (a leftover tora-out.txt from a previous solve
        # must not exist when the print step runs). A locked file
        # is only logged here — the print step deletes again and
        # fails hard if it still cannot.
        _stale = os.path.join(self.driver.workdir, "tora-out.txt")
        if os.path.exists(_stale):
            try:
                os.remove(_stale)
                self._log(f"blind flow: deleted stale {_stale}")
            except OSError as e:
                self._log(f"blind flow: stale output {_stale} could "
                          f"not be deleted yet ({e}); the print step "
                          "will fail hard if it still cannot")
        # (1) Launch + splash. TORA starts on the splash form
        # (title "TORA"); the real menu form ("TORA  ") only appears
        # after its "Click Here" button is BM_CLICKed. The splash
        # button is found by RAW descendant enum (no IsWindowVisible
        # filter -- the window is hidden) and clicked with BM_CLICK
        # (message only; proven by the remembered probe, run
        # 46878209486). The old code looked for the main form
        # ("^TORA ") BEFORE dismissing the splash, so it waited 10 s
        # on a form that could never appear (E1d, run 46891190938).
        self._begin_step("launch")
        form = self._dismiss_splash_raw(w32)
        if not form:
            self._fail("launch", "no main form after splash dismiss")
        if self.strategy == "e2":
            if not move_offscreen_noactivate(w32, form, log=self._log):
                self._log("launch: offscreen move failed; continuing "
                          "(window is SW_HIDE-launched)")
            _lock_foreground_attached(w32, True, log=self._log)
        self._end_step("splash-bm-click", "")
        # (2) Elect the module.
        self._begin_step("elect")
        method = self._elect(module, submodule)
        self._end_step(method, f"{module!r}")
        # Label5 coords BEFORE the Option2 click: the option buttons
        # are not enumerable after the click (visible driver round
        # 7b), so the live Option1 rect is read now. Failure 2: the
        # coords are re-asked LIVE (see _label5_coords); when no
        # live rect appears the step FAILS with the (524, 324)
        # fallback named as a diagnostic only — it is never posted
        # to, because a post there clicks empty space when the form
        # moved (the v3 "no Open dialog" failures).
        _label5 = self._label5_coords(timeout=3.0)
        if _label5 is None:
            self._fail("dialog-open",
                       "no live Option1 rect within 3 s; refusing "
                       "to post to the fallback (524, 324) — it is "
                       "a diagnostic only, never a post target")
        label5_x, label5_y = _label5
        self._log(f"Label5 coords from live Option1 rect: "
                  f"({label5_x}, {label5_y})")
        # (3) Option2 (Select Existing File). H8: poll until the
        # radio exists AND IsWindowEnabled is true (10 s deadline),
        # then BM_CLICK and verify the click landed: BM_GETCHECK
        # == BST_CHECKED while the button lives, OR the button is
        # destroyed by the click and a post-transition form appears
        # (P3: a successful click navigates — polling the dead
        # button reads 0 forever). The old 3x/0.5 s blind retry
        # gave up on a slow cold start and never verified the
        # click landed.
        self._begin_step("option2")
        clicked = self._wait_option2_ready(form, timeout=10.0)
        self._end_step("bm-click+getcheck", "Option2")
        # (4) Label5 -> Open dialog (posted click at live coords).
        # NO mouse.click fallback here: a real mouse click would
        # move the cursor and risk stealing focus — the blind run
        # aborts to the visible fallback instead.
        self._begin_step("dialog-open")
        # Failure 2: the owner form must be active on the hidden
        # desktop before the post, and the coords are re-asked
        # LIVE on every attempt (never a cached rect).
        _form = self._find_form(timeout=5.0)
        if _form and not self._ensure_owner_active(w32, _form):
            self._log("dialog-open: owner form not active yet; "
                      "posting anyway, the wait below is the "
                      "verify-after-act")
        # Fix 19: _post_label5_click does a zero-timeout single
        # form probe and returns False when that one pass misses
        # (run 46903169189: 3 ms after the Option2 click, form
        # mid-transition). Retry the post once after 0.5 s before
        # failing -- same retry philosophy as the no-dialog retry
        # below.
        if not self.driver._post_label5_click(None, label5_x,
                                              label5_y):
            self._log("dialog-open: first post returned False; "
                      "retrying once after 0.5 s with live coords")
            time.sleep(0.5)
            _retry = self._label5_coords(timeout=2.0)
            if _retry is not None:
                label5_x, label5_y = _retry
            if not self.driver._post_label5_click(None, label5_x,
                                                  label5_y):
                self._fail("dialog-open", "Label5 posted click failed")
        dlg = _wait_raw(lambda: _find_top_raw(
            w32, self.proc.pid, title_re=".*Open.*",
            class_name="#32770"), 0.5)
        if not dlg:
            self._log("dialog-open: first posted click produced no "
                      "dialog; retrying once with live coords")
            _retry = self._label5_coords(timeout=2.0)
            if _retry is not None:
                label5_x, label5_y = _retry
            if not self.driver._post_label5_click(None, label5_x,
                                                  label5_y):
                self._fail("dialog-open", "Label5 retry post failed")
            dlg = _wait_raw(lambda: _find_top_raw(
                w32, self.proc.pid, title_re=".*Open.*",
                class_name="#32770"), 1.0)
            if not dlg:
                self._fail("dialog-open", "no Open dialog after two "
                                          "posted Label5 clicks")
        self._end_step("posted-click",
                       f"label5 ({label5_x}, {label5_y})")
        # (5) Dialog fill + commit (E1 mechanisms).
        self._begin_step("dialog-commit")
        method = self._dialog_fill(problem_path)
        self._end_step(method, "dialog closed")
        # (6) Grid form + Save? dialog.
        self._begin_step("grid")
        grid_hwnd = _wait_raw(lambda: _find_top_raw(
            w32, self.proc.pid, title_re="^TORA ",
            class_name="ThunderRT6FormDC"), 8.0)
        if not grid_hwnd:
            self._fail("grid", "no grid form after dialog commit")
        if self.debug_shots:
            self._silent_shot("grid")
        self._end_step("wait", "")
        self._begin_step("save-dialog")
        if self._answer_save_dialog(grid_hwnd, timeout=1.0):
            self._end_step("bm-click", "Save? No")
        else:
            self._end_step("skipped", "no Save? dialog")
        # (7) Solve Problem from the SOLVE Menu.
        self._begin_step("solve-problem")
        grid_hwnd = self._find_form(timeout=5.0)
        if not grid_hwnd:
            self._fail("solve-problem", "no grid form")
        if solve_mode == "transport":
            done_output = lambda: self._output_screen_ready()
        else:
            done_output = lambda: self._goto_output_resolvable(grid_hwnd)
        # No leaf jump here: Fix 14 (form-HMENU walk) and Fix 15
        # (popup-HMENU WM_COMMAND) are proven dead -- the SOLVE menu
        # is a button-opened VB6 PopupMenu (no menu-bar entry), and
        # popup items dispatch only via TrackPopupMenu's return, never
        # from a raw WM_COMMAND (Fixes 14/15/16/17). The menu chain
        # below is the only path; the jumps used to burn ~6 s/solve
        # waiting on a done_fn that could never fire.
        self._solve_problem_via_menu(w32, grid_hwnd, solve_mode,
                                     done_output)
        # (9) Go To Output Screen (skipped for Transport).
        if solve_mode != "transport":
            self._begin_step("go-to-output")
            _goto_form, goto_btn = self._raw_button_any_form(
                "Go To Output Screen")
            if goto_btn is not None:
                _bm_click(w32, goto_btn)
                method = "bm-click"
            else:
                app = self._uia()
                main = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
                method = self._invoke_uia(main, title="Go To Output "
                                          "Screen", control_type="Button",
                                          what="Go To Output Screen")
            if not _wait_raw(self._output_screen_ready, 8.0):
                self._fail("go-to-output", "no output screen")
            self._end_step(method, "")
        # (10) Output-screen combos.
        self._begin_step("output-combos")
        self._output_combos(solve_mode, from_node, to_node,
                            problem_path)
        self._end_step("win32+uia", solve_mode)
        # (10b) User-guided B&B (Opus case 8): when the output
        # option is "User-guided B&B" and a branch order is given,
        # drive the tree by message-posted grid clicks instead of
        # "All Iterations" (whose guided-mode behavior is unknown;
        # recon phase 4 showed "Next Iteration" does nothing
        # without a selected branch variable). The loop returns the
        # visited-node report, attached to the parsed result.
        guided_report = None
        guided = (solve_mode == "ip"
                  and getattr(self, "_ip_output_option", None)
                  == "User-guided B&B"
                  and getattr(self, "_ip_branch_order", None))
        if guided:
            self._begin_step("guided-bb")
            guided_report = self._guided_bb_loop(
                self._ip_branch_order,
                IPProblem.from_file(problem_path).nvars)
            self._end_step("win32-post-click",
                           f"nodes={len(guided_report['visited'])}")
        # (11) All Iterations (except Queuing; skipped in guided
        # mode -- the loop above does the branching).
        if solve_mode != "queuing" and not guided:
            self._begin_step("all-iterations")
            out_hwnd = self._find_form(timeout=5.0)
            all_btn = self._raw_button(out_hwnd, "All Iterations")
            if all_btn is not None:
                _bm_click(w32, all_btn)
                self._end_step("bm-click", "")
            else:
                self._end_step("not-found", "non-fatal; print continues")
        # (11b) Opt-in output-screen shot. The solve is finished and
        # All Iterations has been clicked, so no modal menu loop is
        # running; PrintWindow/WM_PRINT never activate the
        # window. Evidence only: _silent_shot never raises and the
        # result is not read by the parse below.
        if self.output_shot:
            time.sleep(0.5)
            self._silent_shot("output")
        # (12) H10: NO screenshot here. Screenshots are captured
        # only on failure, after the step completes (see
        # _capture_failure_shot, called from solve() on blind
        # failure) — a PrintWindow/WM_PRINT message sent to the
        # TORA thread mid-solve can disturb a modal menu loop, and
        # on a non-composited desktop it can return black. The
        # debug_shots opt-in still takes the grid shot above for
        # explicit diagnosis.
        # (13) Print to file + parse + validate. Mirrors the visible
        # driver's _read_print_output: dismiss modal dialogs, BM_CLICK
        # Write to Printer (message only — the driver's UIA
        # click_input first would move the real mouse), poll for the
        # file, retry once after dismissing, then fail loudly.
        # _click_print_button_win32 returns None on success and
        # RAISES RuntimeError when the button is not found.
        # H4: the output file is deleted before THIS solve's print
        # click (a stale file must never pass as fresh); a locked
        # file that cannot be deleted fails here, not later.
        # H3: the poll also checks the file mtime is newer than
        # this attempt's start. H13: dialogs are surfaced, not
        # OK-dismissed blindly.
        # Case 17 v4: printer setup runs BEFORE the mutex — the
        # setup waits on the background warm-up flight (up to 60 s
        # when the warm-up thread is stuck) and must never hold the
        # cross-process print mutex while it waits. In v4 the setup
        # sat INSIDE the mutex AND the warm-up thread died with a
        # NameError before ever setting the flight event, so every
        # solve held the mutex ~122 s — and any concurrent solve
        # timed out on the mutex after 120 s (case 9 v4). The mutex
        # now covers only click -> poll -> read (~1-2 s), so
        # concurrent prints serialize instead of failing.
        self._begin_step("print")
        txt_path = self.driver._setup_file_printer()
        self._delete_output_file(txt_path)
        # Fail fast with the step named when setup alone blew the
        # 60 s print deadline: the deadline is otherwise only
        # enforced at step boundaries/polls, never inside the
        # blocking setup wait — which is how v4 recorded 122 s
        # print steps against a 60 s deadline without ever firing
        # it.
        self._check_step_deadline()
        with _print_lock():
            # Case 9 (v3): the default printer is machine-global,
            # so the print-click -> poll -> read span holds the
            # cross-process print mutex. A concurrent solve with
            # its own per-call printer cannot switch the default
            # mid-print. _fail raises inside the with and releases
            # via its finally.
            self._dismiss_or_surface_dialogs()
            attempt_start_wall = time.time()
            if not self._print_click_retry():
                self._fail("print", "Write to Printer BM_CLICK failed "
                                    "after 3 attempts")
            raw = self._poll_print_file(txt_path, timeout=30.0,
                                        attempt_start_wall=attempt_start_wall)
            if raw is None:
                self._log("no print file after first click; dismissing "
                          "modal dialogs and retrying Write to Printer")
                self._dismiss_or_surface_dialogs()
                self._delete_output_file(txt_path)
                attempt_start_wall = time.time()
                if not self._print_click_retry():
                    self._fail("print", "retry BM_CLICK failed after "
                                        "3 attempts")
                raw = self._poll_print_file(
                    txt_path, timeout=30.0,
                    attempt_start_wall=attempt_start_wall)
            if raw is None:
                self._fail("print", "no print file within 30 s (after "
                                    "one retry)")
            try:
                import shutil
                shutil.copy(txt_path,
                            os.path.join(os.path.dirname(self.workdir),
                                         "tora-output-print.txt"))
            except Exception as e:
                self._log(f"print file evidence copy failed: {e!r}")
        self._end_step("bm-click+poll", f"{len(raw)} chars")
        self._begin_step("parse-validate")
        parsed = self._parse_and_validate(raw, solve_mode,
                                          problem_path, from_node,
                                          to_node)
        if guided_report is not None:
            parsed["guided"] = guided_report
            # Opus #11 Q2: fail loudly (unsupported / unverified)
            # when the guided loop left a partial tree -- never
            # return it as a success.
            try:
                parsed["guided_check"] = verify_guided_tree_complete(
                    guided_report, parsed)
            except ValueError as e:
                self._fail("guided-bb", str(e))
        # Case 17 v4 (14-shortest-unreachable): the 15 s
        # parse-validate deadline was never enforced — it is the
        # last step, so no later boundary ever checked it. A slow
        # validation now fails here with the step named instead of
        # returning a result after an unbounded wait.
        self._check_step_deadline()
        self._end_step("parse", f"status={parsed.get('status')}")
        self._log(f"[silent:{self.strategy}] blind flow done in "
                  f"{time.monotonic() - t0:.1f}s "
                  f"status={parsed.get('status')}")
        return parsed

    # -- public entry ----------------------------------------------------
    def solve(self, problem_path, module, solve_mode, submodule=None,
              from_node=1, to_node=None, validate=True,
              timeout=120.0, fallback_visible=True,
              ip_output_option=None, ip_branch_order=None):
        """Solve silently; fall back to the visible driver once.

        Returns the parsed result dict with a "silent" key holding
        the evidence report (strategy, per-step methods, seconds,
        visible seconds, steal counts from BOTH the poll sampler
        and the WinEvent hook, fallback usage). Raises loudly when
        both paths fail. H1: the WinEvent detector runs only for
        the BLIND run — it is stopped before any visible retry,
        which steals focus by design. H3: the blind tree is
        killed and the visible retry writes to a FRESH output
        path (workdir/attempt-visible/tora-out.txt) before the
        retry starts. H10: a failure screenshot is captured after
        the blind run unwound.
        """
        if sys.platform != "win32":
            raise RuntimeError("tora_silent is Windows-only "
                               "(tora.exe runs on Windows)")
        self._check_tora(problem_path)
        # Opus #11 Q4(c): per-solve record of OK-dismissed dialogs
        # and of expected dialogs answered (Save? -> No).
        self._dialogs_dismissed = []
        self._dialogs_answered = []
        t0 = time.monotonic()
        parsed = None
        fallback = None
        blind_error = None
        kill_report = None
        failure_shot = None
        winevent = None
        # User-guided B&B (Opus case 8): the output option + branch
        # order ride as attributes so both the E2 in-process flow
        # and the E3 worker flow see them (the worker gets them via
        # argv -- see _run_e3_worker / _worker_main).
        self._ip_output_option = ip_output_option
        self._ip_branch_order = (list(ip_branch_order)
                                 if ip_branch_order else None)
        w32 = self._w32ctx()
        # H1: hook detector on the input desktop for the blind run.
        self._winevent = WinEventStealDetector(
            w32, user_hwnd=self.user_hwnd)
        winevent_started = self._winevent.start()
        blind_txt = os.path.join(self.workdir, "tora-out.txt")
        visible_txt = None
        try:
            parsed = self._run_blind(problem_path, module, solve_mode,
                                     submodule, from_node, to_node)
        except Exception as e_blind:
            blind_error = repr(e_blind)
            # Failure 3: the step timeline travels with the error
            # so the probe can tell which step failed (a timeout
            # with no timeline is not diagnosable). _run_e3_worker
            # already attaches the worker timeline to its own
            # _SilentFail; every other path gets the launcher's.
            if not hasattr(e_blind, "step_timeline"):
                e_blind.step_timeline = self._step_timeline
            self._log(f"[silent:{self.strategy}] blind failed: "
                      f"{e_blind!r}")
            # Stop the hook BEFORE the visible retry: visible
            # steals focus by design and must not pollute the
            # blind evidence.
            winevent = self._winevent.stop()
            # H10: failure screenshot, after the step completed.
            failure_shot = self._capture_failure_shot()
            # H3: kill the blind tree BEFORE the visible retry.
            kill_report = self._kill_blind_tree()
            if not fallback_visible:
                raise
            fallback = "blind failed, retrying visible once"
            self._log(f"[silent] {fallback}")
            # H3: per-attempt output path — the visible retry
            # gets its own printer port/file, never the blind
            # run's tora-out.txt.
            vis_dir = os.path.join(self.workdir, "attempt-visible")
            os.makedirs(vis_dir, exist_ok=True)
            self.driver.workdir = vis_dir
            visible_txt = os.path.join(vis_dir, "tora-out.txt")
            try:
                parsed = self.driver.solve_lp_file(
                    problem_path, module=module, solve_mode=solve_mode,
                    submodule=submodule, from_node=from_node,
                    to_node=to_node, validate=validate)
            except Exception as e_vis:
                raise RuntimeError(
                    f"silent blind failed ({e_blind!r}) AND visible "
                    f"fallback failed ({e_vis!r})") from e_vis
        else:
            winevent = self._winevent.stop()
        # Validation already happened inside the blind flow
        # (_parse_and_validate) and inside the visible fallback
        # (solve_lp_file with validate=True) — no second pass here.
        total = time.monotonic() - t0
        steals = self._sampler.steals if self._sampler else []
        sampler_summary = getattr(self, "_sampler_summary", None) or {}
        # Fix 12 (E3 honesty): the worker's per-step visible_s is
        # measured on the hidden desktop, where IsWindowVisible is
        # True -- it is NOT what the user saw (run 46898068895
        # reported flash 8.55 s for a worker that was in fact fully
        # visible, and a truly hidden worker would still report
        # >0). The honest E3 flash is what the LAUNCHER sampler saw
        # on the input desktop: samples whose fg was not the user's
        # window, times the sample interval.
        flash_launcher = None
        if self.strategy == "e3" and self._sampler is not None:
            iv = getattr(self._sampler, "interval", 0.05) or 0.05
            n_off = sum(
                1 for s in self._sampler.samples
                if s.get("fg_hwnd") is not None
                and s.get("fg_hwnd") != self._sampler.user_hwnd)
            flash_launcher = round(n_off * iv, 2)
        winevent = winevent or {}
        passed_zero_steal = (
            len(steals) == 0
            and winevent.get("steal_count_winevent", 0) == 0
            and winevent.get("flash_count", 0) == 0
            # Failure 1: a foreground event for a pid OUTSIDE the
            # TORA/worker set is still a stolen foreground — the
            # v3 thief hid exactly here (poll 1, winevent 0).
            and winevent.get("foreign_foreground_count", 0) == 0)
        parsed["silent"] = {
            "strategy": self.strategy,
            "total_seconds": round(total, 2),
            "steps": self._steps,
            # Failure 3: the step timeline (start/end per step,
            # end=None while open) — the thief's timestamp falls
            # inside exactly one of these intervals.
            "step_timeline": self._step_timeline,
            "timings": self._timings,
            "desktop_close": self._desktop_close,
            "steals": steals,
            "steal_count": len(steals),
            "winevent": winevent,
            "winevent_started": winevent_started,
            "appstarting_cursor_s":
                sampler_summary.get("appstarting_seconds"),
            "appstarting_samples":
                sampler_summary.get("appstarting_samples"),
            "fg_null_count_poll":
                sampler_summary.get("fg_null_count"),
            "fallback": fallback,
            "blind_error": blind_error,
            "blind_tree_kill": kill_report,
            "dialogs_dismissed": list(self._dialogs_dismissed),
            "dialogs_answered": list(self._dialogs_answered),
            "failure_shot": failure_shot,
            "attempt_output_paths": {"blind": blind_txt,
                                     "visible": visible_txt},
            "passed_zero_steal": passed_zero_steal,
            "fully_silent": fallback is None and passed_zero_steal,
            "flash_seconds_launcher": flash_launcher,
        }
        return parsed

    def _run_blind(self, problem_path, module, solve_mode, submodule,
                   from_node, to_node):
        if self.strategy == "e3":
            return self._run_e3_worker(problem_path, module, solve_mode,
                                       submodule, from_node, to_node)
        w32 = self._w32ctx()
        user_hwnd = self.user_hwnd
        if user_hwnd is None:
            user_hwnd = _fg_hwnd(w32)
        self._sampler = FocusSampler(w32, user_hwnd=user_hwnd)
        self._sampler.start()
        try:
            # H11: time the tora spawn itself (worker-spawn /
            # CreateDesktop are timed in _run_e3_worker).
            _t_launch = time.monotonic()
            if self.strategy == "e3-worker":
                # Normal launch: the worker runs ON the hidden
                # desktop, so a visible window there is still
                # invisible to the user — and visibility is what
                # makes _visible_button / UIA discovery work at
                # all. A SW_HIDE launch here would make every
                # IsWindowVisible filter return nothing.
                self.proc = subprocess.Popen(
                    [self.tora_path], cwd=os.path.dirname(self.tora_path))
                self._log(f"launch: normal on hidden desktop "
                          f"pid={self.proc.pid}")
            else:
                # Pre-lock BEFORE launch: the splash takes fg at
                # startup (all steals in run 46893985501 are step
                # "launch", fg "TORA" -> "TORA  "). The plain lock
                # is a no-op from a background process; attach first.
                _lock_foreground_attached(w32, True, log=self._log)
                self.proc = launch_hidden_startupinfo(self.tora_path,
                                                      log=self._log)
            self._timings["tora_launch_s"] = round(
                time.monotonic() - _t_launch, 3)
            self._sampler.tora_pid = self.proc.pid
            # H1/H3: report the tora pid to the hook detector
            # (classification at stop) and to the kill report.
            self._tora_pid_reported = self.proc.pid
            if self._winevent is not None:
                self._winevent.set_pids({self.proc.pid})
            # H13: watch for hidden-desktop error dialogs for the
            # whole blind flow.
            self._dialog_watchdog = _HiddenDialogWatchdog(
                w32, self.proc.pid)
            self._dialog_watchdog.start()
            return self._blind_flow(problem_path, module, solve_mode,
                                    submodule, from_node, to_node)
        finally:
            if self.strategy == "e2":
                _lock_foreground_attached(w32, False, log=self._log)
            if self._dialog_watchdog is not None:
                self._dialog_watchdog.stop()
                self._dialog_watchdog = None
            if self._sampler is not None:
                self._sampler_summary = self._sampler.stop()
            self._close_proc()

    def _attribute_sampler_steps(self, timeline):
        """Tag launcher sampler/winevent entries with the worker step.

        Failure 1 + 3: sampler samples/steals and winevent raw
        events carry time.monotonic() timestamps — the same clock
        the worker's step timeline uses (same machine, different
        processes) — so each entry falls inside exactly one step
        interval [t0, t1] (t1 None = the step was still open when
        the worker finished/failed). Entries outside every
        interval (before launch / after worker exit) keep step
        None. The sampler thread may still be appending while this
        runs, so the sampler lock is held; winevent raw events are
        iterated over a copy.
        """
        def _step_at(t):
            for entry in timeline:
                t0 = entry.get("t0")
                t1 = entry.get("t1")
                if t0 is not None and t >= t0 and (
                        t1 is None or t <= t1):
                    return entry.get("step")
            return None

        sampler = getattr(self, "_sampler", None)
        if sampler is not None:
            with sampler._lock:
                for coll in (sampler.samples, sampler.steals,
                             sampler.null_events):
                    for entry in coll:
                        t = entry.get("t")
                        if t is not None and entry.get("step") is None:
                            entry["step"] = _step_at(t)
        detector = getattr(self, "_winevent", None)
        if detector is not None:
            for entry in list(getattr(detector, "raw_events", [])):
                t = entry.get("t")
                if t is not None and entry.get("step") is None:
                    entry["step"] = _step_at(t)

    def _run_e3_worker(self, problem_path, module, solve_mode, submodule,
                       from_node, to_node):
        """E3: spawn the worker on the hidden desktop, poll its result.

        The launcher's sampler measures the INPUT desktop (the user's
        Notepad must stay foreground the whole time — that is the
        proof). The worker writes {parsed, silent} to a result JSON.
        """
        w32 = self._w32ctx()
        result_path = os.path.join(self.workdir,
                                   "silent-worker-result.json")
        # P3: the worker writes the result file itself — a missing
        # workdir must not turn the run into "worker exited with no
        # result file" (diag run 46943367814).
        os.makedirs(self.workdir, exist_ok=True)
        if os.path.exists(result_path):
            os.remove(result_path)
        _t_desk = time.monotonic()
        hdesk = create_hidden_desktop(w32, log=self._log)
        if not hdesk:
            raise _SilentFail("e3", "CreateDesktop failed")
        # H11: per-phase timings (worker spawn, CreateDesktop,
        # tora launch inside the worker, worker wait).
        self._timings["create_desktop_s"] = round(
            time.monotonic() - _t_desk, 3)
        self._hdesk = hdesk
        user_hwnd = self.user_hwnd
        if user_hwnd is None:
            user_hwnd = _fg_hwnd(w32)
        self._sampler = FocusSampler(w32, user_hwnd=user_hwnd)
        self._sampler.start()
        # Failure 1: the hook detector must know the user window
        # so a foreign foreground event is classified "foreign"
        # instead of vanishing into "other".
        if self._winevent is not None:
            self._winevent.set_user_hwnd(self._sampler.user_hwnd)
        hproc = None
        try:
            cmd = [sys.executable, os.path.abspath(__file__), "worker",
                   "--problem", problem_path, "--module", module,
                   "--solve-mode", solve_mode,
                   "--from-node", str(from_node),
                   "--result", result_path,
                   "--workdir", self.workdir,
                   "--tora-path", self.tora_path]
            if submodule:
                cmd += ["--submodule", submodule]
            if to_node is not None:
                cmd += ["--to-node", str(to_node)]
            if self.menu_mech:
                cmd += ["--menu-mech", self.menu_mech]
            if getattr(self, "_ip_output_option", None):
                cmd += ["--ip-output-option", self._ip_output_option]
            if getattr(self, "_ip_branch_order", None):
                cmd += ["--branch-order",
                        ",".join(self._ip_branch_order)]
            cmd += ["--printer-name", self.printer_name]
            if self.output_shot:
                cmd += ["--output-shot"]
            # Fix 12: real CreateProcessW with lpDesktop -- Popen
            # silently ignores si.lpDesktop (run 46898068895).
            _t_spawn = time.monotonic()
            created = _create_process_on_desktop(
                w32, subprocess.list2cmdline(cmd), HIDDEN_DESKTOP_NAME,
                log=self._log)
            if created is None:
                raise _SilentFail("e3",
                                  "CreateProcessW on hidden desktop failed")
            hproc, _hthread, worker_pid = created
            self._timings["worker_spawn_s"] = round(
                time.monotonic() - _t_spawn, 3)
            self._e3_worker_pid = worker_pid
            if self._winevent is not None:
                self._winevent.set_pids({worker_pid})
            self._log(f"[silent:e3] worker pid={worker_pid} on "
                      f"{HIDDEN_DESKTOP_NAME}")
            _t_wait = time.monotonic()
            deadline = time.monotonic() + WORKER_TIMEOUT_S
            while time.monotonic() < deadline:
                if os.path.exists(result_path):
                    break
                if _process_exited(w32, hproc) and not os.path.exists(
                        result_path):
                    raise _SilentFail("e3",
                                      "worker exited with no result file")
                time.sleep(0.5)
            self._timings["worker_wait_s"] = round(
                time.monotonic() - _t_wait, 3)
            if not os.path.exists(result_path):
                # H3/H13: kill the whole worker TREE on timeout
                # (a lone TerminateProcess on the worker would
                # orphan its tora.exe on the hidden desktop).
                _kill_process_tree(worker_pid, log=self._log)
                raise _SilentFail(
                    "e3",
                    f"worker timed out ({WORKER_TIMEOUT_S:.0f} s)")
            # Case 17 (full 200): wait for the worker to actually
            # exit before reading the result — see
            # WORKER_EXIT_WAIT_S. A worker that never exits is
            # killed and fails loudly instead of being adjudicated
            # half-dead by the probe's orphan sweep.
            _t_exit = time.monotonic()
            _exit_deadline = _t_exit + WORKER_EXIT_WAIT_S
            while time.monotonic() < _exit_deadline:
                if _process_exited(w32, hproc):
                    break
                time.sleep(0.2)
            self._timings["worker_exit_wait_s"] = round(
                time.monotonic() - _t_exit, 3)
            if not _process_exited(w32, hproc):
                _kill_process_tree(worker_pid, log=self._log)
                raise _SilentFail(
                    "e3",
                    f"worker did not exit within "
                    f"{WORKER_EXIT_WAIT_S:.0f} s after writing result")
            # Case 17 (diag 17-036-lp): the result file is written
            # atomically by the worker now, but a read can still
            # meet an empty file if the worker was killed
            # mid-write — retry briefly, then fail structured.
            payload = _read_worker_result(result_path, log=self._log)
            if payload.get("error"):
                # Failure 3: the worker's step timeline travels
                # with the error (gap h needs it to tell a print-
                # step failure from an early blind failure), so the
                # probe can require the intended condition's
                # evidence instead of counting a bare bridge error.
                err = _SilentFail("e3", f"worker error: "
                                        f"{payload['error']}")
                err.step_timeline = payload.get("step_timeline", [])
                raise err
            # H1/H3: the worker reports its tora pid so the
            # launcher's hook detector can classify events and
            # the kill report can name the tree.
            self._tora_pid_reported = payload.get("tora_pid")
            if self._winevent is not None and self._tora_pid_reported:
                self._winevent.set_pids({worker_pid,
                                         self._tora_pid_reported})
            worker_steps = payload.get("parsed", {}).get("silent", {}) \
                .get("steps", [])
            self._steps = worker_steps
            # Failure 1 + 3: the worker's step timeline (monotonic
            # timestamps — same clock as the launcher on this
            # machine) attributes every launcher sampler sample and
            # winevent event to exactly one step interval.
            worker_timeline = payload.get("step_timeline", [])
            if worker_timeline:
                self._step_timeline = worker_timeline
                self._attribute_sampler_steps(worker_timeline)
            # H11: launcher phases join the per-step table so the
            # cold/warm breakdown is complete in one place.
            for name in ("create_desktop_s", "worker_spawn_s",
                         "worker_wait_s", "worker_exit_wait_s"):
                self._steps.append(
                    {"step": name.replace("_s", ""), "method": "timing",
                     "detail": "launcher phase (H11)",
                     "seconds": self._timings.get(name, 0.0),
                     "visible_s": 0.0,
                     "steals": 0})
            return payload["parsed"]
        finally:
            if self._sampler is not None:
                self._sampler_summary = self._sampler.stop()
            if hproc is not None:
                try:
                    w32["kernel32"].CloseHandle(hproc)
                except Exception:
                    pass
            if self._hdesk is not None:
                ok, attempts = close_hidden_desktop(
                    w32, self._hdesk, log=self._log)
                # Case 17 evidence: the hidden-desktop close
                # result travels with the solve (the driver log
                # is discarded by the probe, so an unlogged
                # failing close would be invisible again).
                self._desktop_close = {"hidden_ok": ok,
                                       "hidden_attempts": attempts}
                self._hdesk = None

    def _kill_blind_tree(self):
        """Kill the blind process tree before any visible retry (H3).

        The blind tora.exe (or the blind worker, whose child it
        is) must be dead before the visible driver starts, or the
        two runs can write the same output file and the visible
        run can read the blind run's answer. Returns
        {"pids": [...], "killed": bool, "verified": bool,
        "detail": {pid: str}} for the evidence. Never raises.

        Gap (f): when _close_proc already verified a handle-kill
        (it runs in _run_blind's finally, before this), that pid
        is NOT re-killed via taskkill — a second kill of a dead
        pid reports failure and used to overwrite a verified kill
        with killed:false verified:false. Remaining pids are
        taskkilled with their expected image name (worker =
        python.exe, TORA = tora.exe) so verification is by
        identity, not by pid alone.
        """
        images = {}
        if self._e3_worker_pid:
            images[self._e3_worker_pid] = "python.exe"
        if self._tora_pid_reported:
            images[self._tora_pid_reported] = "tora.exe"
        if self.proc is not None:
            images[self.proc.pid] = "tora.exe"
        pids = sorted(set(p for p in images if p))
        killed, verified = False, True
        detail = {}
        close = getattr(self, "_close_report", None) or {}
        for pid in pids:
            if close.get("pid") == pid and close.get("verified"):
                killed = True
                detail[pid] = (f"already killed by _close_proc "
                               f"({close.get('method')}); verified")
                continue
            k, v, d = _kill_process_tree(pid, log=self._log,
                                         image=images[pid])
            killed = killed or k
            verified = verified and v
            detail[pid] = d
        self._log(f"kill-blind-tree pids={pids} killed={killed} "
                  f"verified={verified} detail={detail}")
        return {"pids": pids, "killed": killed, "verified": verified,
                "detail": detail}

    def _capture_failure_shot(self):
        """Capture the TORA form ONCE, after a failed step (H10).

        Screenshots are failure-only evidence: the blind flow has
        already unwound when this runs, so no PrintWindow message
        can disturb a live menu loop. Returns the shot dict or
        None (form already gone). Never raises.
        """
        if self.proc is None or sys.platform != "win32":
            return None
        try:
            w32 = self._w32ctx()
            form_hwnd = _find_top_raw(
                w32, self.proc.pid, title_re="^TORA ",
                class_name="ThunderRT6FormDC")
            if not form_hwnd:
                return None
            path = os.path.join(self.workdir,
                                "silent-shot-failure-printwindow.png")
            ok, blank = capture_window(w32, form_hwnd, "printwindow",
                                       path)
            self._log(f"failure shot: printwindow ok={ok} "
                      f"blank={blank:.2f}")
            if ok and blank < 0.9:
                return {"method": "printwindow",
                        "blank": round(blank, 3), "path": path}
            return {"method": "none-blank", "blank": round(blank, 3),
                    "path": None}
        except Exception as e:
            self._log(f"failure shot failed: {e!r}")
            return None

    def _close_proc(self):
        # H11 (warm-reuse answer): there is NO process reuse. Every
        # solve spawns a FRESH tora.exe (Popen here, or a fresh
        # worker + fresh tora.exe per _run_e3_worker call) and this
        # terminates it when the solve ends — a warm call is fast
        # because of OS/file/printer caches, never because the same
        # TORA instance answered twice. Sequential solves therefore
        # carry no TORA state.
        # Gap (f): the outcome is reported, not swallowed — the
        # handle-based terminate/kill runs in _run_blind's finally
        # BEFORE solve()'s except calls _kill_blind_tree, so a
        # verified handle-kill must not be re-killed (and
        # re-reported as failed) by taskkill afterwards. Returns
        # the report and stores it as self._close_report.
        if self.proc is None:
            report = {"pid": None, "killed": False, "verified": True,
                      "method": "no-proc"}
            self._close_report = report
            return report
        pid = self.proc.pid
        method = "terminate"
        try:
            self.proc.terminate()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
            verified = self.proc.poll() is not None
        except Exception:
            try:
                self.proc.kill()
                method = "kill"
            except Exception:
                pass
            try:
                self.proc.wait(timeout=5)
            except Exception:
                pass
            verified = self.proc.poll() is not None
        self.proc = None
        report = {"pid": pid, "killed": True, "verified": bool(verified),
                  "method": method}
        self._close_report = report
        return report

    def _check_tora(self, problem_path):
        self.driver._require_tora()
        if not os.path.isfile(problem_path):
            raise FileNotFoundError(f"problem file not found: "
                                    f"{problem_path}")

# ---------------------------------------------------------------- entry
def solve_silent(problem_path, module, solve_mode, submodule=None,
                 from_node=1, to_node=None, tora_path=None,
                 workdir=None, strategy="e2", user_hwnd=None,
                 log=None, debug_shots=False, fallback_visible=True,
                 menu_mech=None, printer_name=None,
                 ip_output_option=None, ip_branch_order=None,
                 output_shot=False):
    """One-shot silent solve. See SilentToraDriver.solve."""
    # TORA's Open dialog resolves a relative name against ITS OWN
    # working directory, not the caller's, so a relative path with a
    # sub-folder (bridge\test-template.txt) never matches and the
    # dialog stays open. Always hand the driver (and the E3 worker)
    # an absolute path.
    problem_path = os.path.abspath(problem_path)
    driver = SilentToraDriver(tora_path=tora_path, workdir=workdir,
                              log=log, strategy=strategy,
                              user_hwnd=user_hwnd,
                              debug_shots=debug_shots,
                              menu_mech=menu_mech,
                              printer_name=printer_name,
                              output_shot=output_shot)
    try:
        return driver.solve(problem_path, module=module,
                            solve_mode=solve_mode, submodule=submodule,
                            from_node=from_node, to_node=to_node,
                            fallback_visible=fallback_visible,
                            ip_output_option=ip_output_option,
                            ip_branch_order=ip_branch_order)
    finally:
        # The file printer is only needed while TORA prints; put the
        # user's default printer back on success, failure and
        # exception alike (same pattern as tora_cli.py).
        try:
            driver.driver.restore_default_printer()
        except Exception:
            pass


def _worker_main(args):
    """E3 worker: runs on the hidden desktop, writes the result JSON."""
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--problem", required=True)
    p.add_argument("--module", required=True)
    p.add_argument("--solve-mode", required=True)
    p.add_argument("--submodule", default=None)
    p.add_argument("--from-node", type=int, default=1)
    p.add_argument("--to-node", type=int, default=None)
    p.add_argument("--result", required=True)
    p.add_argument("--workdir", required=True)
    p.add_argument("--tora-path", required=True)
    p.add_argument("--menu-mech", default=None)
    p.add_argument("--printer-name", default=None)
    p.add_argument("--ip-output-option", default=None)
    p.add_argument("--branch-order", default=None)
    p.add_argument("--output-shot", action="store_true")
    try:
        ns = p.parse_args(args)
    except SystemExit as e:
        # Argparse failure exits before the try block below, so no
        # result file would ever be written and the launcher could
        # only say "worker exited with no result file". Recover
        # --result from the raw argv and report the failure there.
        raw = list(args)
        result = None
        if "--result" in raw:
            i = raw.index("--result")
            if i + 1 < len(raw):
                result = raw[i + 1]
        if result:
            try:
                # P3: the result's parent dir may not exist (the
                # probe's per-solve workdir is created by the
                # launcher, not the worker) — create it, or the
                # recovery write itself fails silently and the
                # launcher can only say "no result file".
                _write_result_atomic(result, {
                    "error": "worker argparse failed "
                             f"(exit {e.code}): argv={raw!r}"})
            except Exception:
                pass
        raise

    # Absolute path, in case the worker is started directly (see
    # solve_silent): TORA resolves a relative name against its own cwd.
    ns.problem = os.path.abspath(ns.problem)

    def log(*a):
        print("[silent-worker]", *a, flush=True)

    try:
        driver = None
        driver = SilentToraDriver(tora_path=ns.tora_path,
                                  workdir=ns.workdir, log=log,
                                  strategy="e3-worker",
                                  menu_mech=ns.menu_mech,
                                  printer_name=ns.printer_name,
                                  output_shot=ns.output_shot)
        try:
            parsed = driver.solve(ns.problem, module=ns.module,
                                  solve_mode=ns.solve_mode,
                                  submodule=ns.submodule,
                                  from_node=ns.from_node,
                                  to_node=ns.to_node,
                                  fallback_visible=False,
                                  ip_output_option=ns.ip_output_option,
                                  ip_branch_order=(
                                      ns.branch_order.split(",")
                                      if ns.branch_order else None))
        finally:
            # Restore the user's default printer before this process
            # ends, whether the solve succeeded or raised.
            try:
                driver.driver.restore_default_printer()
            except Exception:
                pass
        # H1/H3: report the worker's tora pid so the launcher can
        # classify hook events and name the tree to kill.
        # Failure 1 + 3: the worker's step timeline lets the
        # launcher attribute every sampler/winevent timestamp to
        # exactly one step interval.
        payload = {"parsed": parsed,
                   "tora_pid": driver._tora_pid_reported,
                   "step_timeline": driver._step_timeline}
    except Exception as e:
        payload = {"error": repr(e),
                   "step_timeline": (driver._step_timeline
                                     if driver is not None else [])}
    # P3: same makedirs hardening as the argparse-recovery write
    # above — a missing workdir must not turn a solved (or failed)
    # run into "worker exited with no result file". The write is
    # atomic (tmp + os.replace): the launcher treats a visible
    # result file as complete (case 17, diag 17-036-lp).
    _write_result_atomic(ns.result, payload)
    return 0


def _cli_main(argv=None):
    """CLI: solve / worker / capture-test."""
    import argparse
    p = argparse.ArgumentParser(
        description="Silent TORA solve — no clicks on the user's screen")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("solve", help="solve a problem file silently")
    s.add_argument("--file", required=True)
    s.add_argument("--module", required=True,
                   help='e.g. "Linear Programming"')
    s.add_argument("--solve-mode", required=True,
                   choices=["lp", "ip", "transport", "game", "network",
                            "shortest", "flow", "queuing"])
    s.add_argument("--submodule", default=None)
    s.add_argument("--from-node", type=int, default=1)
    s.add_argument("--to-node", type=int, default=None)
    s.add_argument("--tora-path", default=None)
    s.add_argument("--workdir", default=None)
    s.add_argument("--strategy", default="e2", choices=["e2", "e3"])
    s.add_argument("--menu-mech", default=None,
                   choices=["m1", "m2", "o1", "o2", "o3",
                            "p0", "p1", "p2"],
                   help="menu pick mechanism: p0 F-key shortcut, "
                        "p1 MN_* drive, p2 closed-loop keystrokes, "
                        "m1 mouse-post to #32768, m2 MN_SELECTITEM, "
                        "o1 shortcut keystroke, o2 WM_COMMAND "
                        "salvage, o3 ordered sequence (pick = M1)")
    s.add_argument("--no-fallback", action="store_true",
                   help="do not fall back to the visible driver")
    s.add_argument("--debug-shots", action="store_true")
    s.add_argument("--output-shot", action="store_true",
                   help="silent shot of the output screen to "
                        "<workdir>/silent-shot-output-*.png")
    c = sub.add_parser("capture-test",
                       help="test silent capture methods on a hidden "
                            "TORA window (no solve)")
    c.add_argument("--tora-path", default=None)
    c.add_argument("--workdir", default=None)
    w = sub.add_parser("worker",
                       help="E3 worker: solve on the hidden desktop, "
                            "write the result JSON (spawned by the "
                            "launcher, not run by hand)")
    w.add_argument("--problem", required=True)
    w.add_argument("--module", required=True)
    w.add_argument("--solve-mode", required=True)
    w.add_argument("--submodule", default=None)
    w.add_argument("--from-node", type=int, default=1)
    w.add_argument("--to-node", type=int, default=None)
    w.add_argument("--result", required=True)
    w.add_argument("--workdir", required=True)
    w.add_argument("--tora-path", required=True)
    # NOTE: _worker_main has its own parser too -- every worker flag
    # must be added in BOTH places. Missing --menu-mech here killed
    # run 46909398960's o1/o2/m1/m2/o3 arms in 0.5 s (argparse error,
    # "worker exited with no result file").
    w.add_argument("--menu-mech", default=None)
    w.add_argument("--printer-name", default=None)
    w.add_argument("--ip-output-option", default=None)
    w.add_argument("--branch-order", default=None)
    w.add_argument("--output-shot", action="store_true")
    pc = sub.add_parser(
        "positive-control",
        help="H1: flash this process's own GUI window to the "
             "foreground for 20/40/2000 ms and check the WinEvent "
             "hook catches every flash (Windows-only; steals focus "
             "by design — never run during a solve)")
    ns = p.parse_args(argv)
    if ns.cmd == "positive-control":
        if sys.platform != "win32":
            print("positive-control is Windows-only")
            return 2
        w32 = _win32()
        det = WinEventStealDetector(w32)
        det.set_pids({os.getpid()})
        if not det.start():
            print("WinEvent hook could not be installed")
            return 1
        try:
            res = run_steal_positive_control(
                det, w32, log=lambda *a: print(*a))
        finally:
            summ = det.stop()
        print(json.dumps({**res, "winevent": summ}, indent=2,
                         default=str))
        return 0 if res["passed"] else 1
    if ns.cmd == "worker":
        return _worker_main(sys.argv[2:])
    if ns.cmd == "capture-test":
        if sys.platform != "win32":
            print("capture-test is Windows-only")
            return 2
        w32 = _win32()
        tora = ns.tora_path or TORA_EXE
        workdir = ns.workdir or os.getcwd()
        proc = launch_hidden_startupinfo(tora,
                                         log=lambda *a: print(*a))
        try:
            form = _wait_raw(lambda: _find_top_raw(
                w32, proc.pid, title_re="^TORA ",
                class_name="ThunderRT6FormDC"), 10.0)
            if not form:
                print("no TORA form found")
                return 1
            move_offscreen_noactivate(w32, form,
                                      log=lambda *a: print(*a))
            for method in ("printwindow", "wm_print", "bitblt"):
                path = os.path.join(workdir,
                                    f"capture-test-{method}.png")
                ok, blank = capture_window(w32, form, method, path)
                print(f"{method}: ok={ok} blank={blank:.3f} path={path}")
        finally:
            proc.terminate()
            proc.wait(timeout=5)
        return 0
    # solve
    def log(*a):
        print("[silent]", *a, flush=True)

    try:
        result = solve_silent(ns.file, module=ns.module,
                              solve_mode=ns.solve_mode,
                              submodule=ns.submodule,
                              from_node=ns.from_node,
                              to_node=ns.to_node,
                              tora_path=ns.tora_path,
                              workdir=ns.workdir,
                              strategy=ns.strategy, log=log,
                              debug_shots=ns.debug_shots,
                              menu_mech=ns.menu_mech,
                              fallback_visible=not ns.no_fallback,
                              output_shot=ns.output_shot)
    except Exception as e:
        print(f"FAILED: {e!r}", flush=True)
        return 1
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(_cli_main())
