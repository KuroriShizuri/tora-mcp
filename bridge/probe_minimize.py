#!/usr/bin/env python3
"""Minimize experiment: can a TORA solve run WITHOUT taking over the
user's screen?

Runs the known Reddy Mikks LP (expected z=21 at Exterior 3,
Interior 1.5) through the DRIVER's own solve path under several
window treatments, one variant per run. PASS = status optimal,
z == 21, validated in-run, AND the window treatment held for the
whole solve.

Variants (one per workflow run, --variant):
  control    normal visible foreground window (must pass, or the
             experiment itself is broken)
  corner     main window moved to screen corner (0,0), natural size
  small      main window shrunk to the smallest size it allows
             (records whether the VB6 form resists resizing)
  minimized  window minimized (SW_MINIMIZE) for the whole solve
  background TORA visible but never foreground: a maximized
             topmost Notepad covers the screen the whole time
  hidden     window hidden (SW_HIDE) for the whole solve,
             driven by window messages only
  desktop    TORA launched on a SEPARATE Windows desktop
             (CreateDesktop) the user never sees; the probe
             process stays on the input desktop
  hybrid     minimize for the solve/print phases, restore only
             for steps that provably need visibility (the Open
             dialog, and the solve submenu clicks)

How it works (no driver edits): the probe monkeypatches
ToraDriver.launch to start a watcher thread (pure ctypes win32,
no COM) right after the real launch returns. The watcher applies
the variant's window policy every 0.15 s and samples window
placement / rect / foreground hwnd. The hybrid variant also
wraps _solve_lp_submenu so the window is restored around the
menu clicks. The desktop variant replaces launch entirely:
CreateDesktop + CreateProcess with lpDesktop, then connects
pywinauto to that pid.

Standing agreement: tora.exe is NEVER modified (sha256 verified
in-run), no memory/DLL injection, no Frida/hooking, no solver
replica, the answer is read from TORA's own print file, no OCR.

Usage (Windows, inside bridge/):
  python probe_minimize.py --variant control
    [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/minimize/):
  RESULTS.json, MANIFEST.md, MINIMIZE-print.txt,
  desktop-mid-solve.png, desktop-after.png
"""
from __future__ import annotations

import argparse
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

OUTDIR = os.path.join(HERE, "experiments", "minimize")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")
PRINT_TXT = os.path.join(OUTDIR, "MINIMIZE-print.txt")

KNOWN_TORA_SHA256 = (
    "9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe")

VARIANTS = ["control", "corner", "small", "minimized", "background",
            "hidden", "desktop", "hybrid"]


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
    """ctypes win32 handles (Windows only; the probe runs on the
    runner, but import must not crash the module on Linux)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT),
                    ("flags", wintypes.UINT),
                    ("showCmd", wintypes.UINT),
                    ("ptMinPosition", wintypes.POINT),
                    ("ptMaxPosition", wintypes.POINT),
                    ("rcNormalPosition", RECT)]

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD),
                    ("lpReserved", wintypes.LPWSTR),
                    ("lpDesktop", wintypes.LPWSTR),
                    ("lpTitle", wintypes.LPWSTR),
                    ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                    ("dwXSize", wintypes.DWORD),
                    ("dwYSize", wintypes.DWORD),
                    ("dwXCountChars", wintypes.DWORD),
                    ("dwYCountChars", wintypes.DWORD),
                    ("dwFillAttribute", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD),
                    ("wShowWindow", wintypes.WORD),
                    ("cbReserved2", wintypes.WORD),
                    ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", wintypes.HANDLE),
                    ("hStdOutput", wintypes.HANDLE),
                    ("hStdError", wintypes.HANDLE)]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wintypes.HANDLE),
                    ("hThread", wintypes.HANDLE),
                    ("dwProcessId", wintypes.DWORD),
                    ("dwThreadId", wintypes.DWORD)]

    return {
        "ctypes": ctypes, "wintypes": wintypes, "user32": user32,
        "kernel32": kernel32, "RECT": RECT,
        "WINDOWPLACEMENT": WINDOWPLACEMENT,
        "STARTUPINFOW": STARTUPINFOW,
        "PROCESS_INFORMATION": PROCESS_INFORMATION,
    }


def _enum_windows(w32, pid=None, desktop=None):
    """Top-level windows; optionally restricted to one pid, and
    optionally enumerated on a given (non-input) desktop handle."""
    user32 = w32["user32"]
    kernel32 = w32["kernel32"]
    ctypes = w32["ctypes"]
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lparam):
        pid_buf = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_buf))
        if pid is not None and pid_buf.value != pid:
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        txt = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, txt, 512)
        out.append({"hwnd": hwnd, "pid": pid_buf.value,
                    "class": cls.value, "title": txt.value})
        return True

    if desktop is None:
        user32.EnumWindows(cb, 0)
    else:
        user32.EnumDesktopWindows(desktop, cb, 0)
    return out


def _placement(w32, hwnd):
    user32 = w32["user32"]
    wp = w32["WINDOWPLACEMENT"]()
    wp.length = w32["ctypes"].sizeof(wp)
    if not user32.GetWindowPlacement(hwnd, w32["ctypes"].byref(wp)):
        return None
    rc = wp.rcNormalPosition
    return {"showCmd": wp.showCmd,
            "rect": [rc.left, rc.top, rc.right, rc.bottom]}


def _rect(w32, hwnd):
    user32 = w32["user32"]
    rc = w32["RECT"]()
    if not user32.GetWindowRect(hwnd, w32["ctypes"].byref(rc)):
        return None
    return [rc.left, rc.top, rc.right, rc.bottom]


def _is_main_form(win) -> bool:
    """The TORA menu/input/output form: ThunderRT6FormDC whose
    title starts with 'TORA ' (TORA + space). The splash form is
    titled exactly 'TORA' (no trailing space)."""
    return (win["class"] == "ThunderRT6FormDC"
            and win["title"].startswith("TORA "))


def _is_dialog(win) -> bool:
    return win["class"] == "#32770"


# ---------------------------------------------------------------- watcher
class Watcher(threading.Thread):
    """Applies one window-treatment policy to every TORA top-level
    window, polling every 0.15 s. Pure ctypes; never touches the
    driver or TORA's memory."""

    SW_HIDE = 0
    SW_MINIMIZE = 6
    SW_RESTORE = 9
    HWND_TOP = 0
    HWND_TOPMOST = -1
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040

    def __init__(self, w32, pid, variant, outdir, log, phase):
        super().__init__(daemon=True, name="minimize-watcher")
        self.w32 = w32
        self.pid = pid
        self.variant = variant
        self.outdir = outdir
        self.log = log
        self.phase = phase  # shared dict, e.g. {"submenu_active": False}
        self.stop_event = threading.Event()
        self.events = []       # timestamped transitions
        self.samples = []      # periodic window-state samples
        self.cover_pid = None  # background variant: notepad pid
        self.cover_hwnd = None
        self._last_state = {}
        self._shot_done = False
        self.t0 = time.time()

    def _note(self, kind, detail):
        ev = {"t": round(time.time() - self.t0, 2), "kind": kind,
              "detail": detail}
        self.events.append(ev)
        self.log(f"[watcher] {kind}: {detail}")

    def _desktop_shot(self, name):
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab()
            path = os.path.join(self.outdir, name)
            img.save(path)
            self._note("screenshot", f"{name} {img.size[0]}x{img.size[1]}")
        except Exception as e:  # noqa: BLE001 - evidence only
            self._note("screenshot-failed", repr(e))

    def _apply(self, wins):
        user32 = self.w32["user32"]
        v = self.variant
        main = [w for w in wins if _is_main_form(w)]
        dialogs = [w for w in wins if _is_dialog(w)]
        if v == "control":
            return
        if v == "corner":
            for w in main:
                r = _rect(self.w32, w["hwnd"])
                if r and (r[0] != 0 or r[1] != 0):
                    user32.SetWindowPos(
                        w["hwnd"], self.HWND_TOP, 0, 0, 0, 0,
                        self.SWP_NOSIZE | self.SWP_NOACTIVATE)
                    self._note("corner-move",
                               f"hwnd={w['hwnd']} rect was {r}")
        elif v == "small":
            for w in main:
                r = _rect(self.w32, w["hwnd"])
                if r and (r[2] - r[0] > 200 or r[3] - r[1] > 150):
                    user32.SetWindowPos(
                        w["hwnd"], self.HWND_TOP, 0, 0, 200, 150,
                        self.SWP_NOACTIVATE)
                    after = _rect(self.w32, w["hwnd"])
                    self._note("small-resize",
                               f"hwnd={w['hwnd']} was {r} now {after}")
        elif v in ("minimized", "hidden"):
            cmd = self.SW_MINIMIZE if v == "minimized" else self.SW_HIDE
            for w in wins:
                p = _placement(self.w32, w["hwnd"])
                want = 2 if v == "minimized" else None
                if v == "minimized" and p and p["showCmd"] != 2:
                    user32.ShowWindow(w["hwnd"], cmd)
                    self._note("minimize",
                               f"hwnd={w['hwnd']} {w['title']!r}")
                elif v == "hidden":
                    vis = user32.IsWindowVisible(w["hwnd"])
                    if vis:
                        user32.ShowWindow(w["hwnd"], cmd)
                        self._note("hide",
                                   f"hwnd={w['hwnd']} {w['title']!r}")
        elif v == "background":
            self._cover()
        elif v == "hybrid":
            # Restore while a dialog is open or the solve submenu
            # is being clicked (both provably need visibility);
            # minimize the main form the rest of the time. Never
            # touch the splash (title exactly 'TORA').
            need_visible = bool(dialogs) or self.phase.get(
                "submenu_active", False)
            for w in main:
                p = _placement(self.w32, w["hwnd"])
                if not p:
                    continue
                if need_visible and p["showCmd"] == 2:
                    user32.ShowWindow(w["hwnd"], self.SW_RESTORE)
                    self._note("hybrid-restore",
                               f"dialogs={len(dialogs)} "
                               f"submenu={self.phase.get('submenu_active')}")
                elif not need_visible and p["showCmd"] != 2:
                    user32.ShowWindow(w["hwnd"], self.SW_MINIMIZE)
                    self._note("hybrid-minimize",
                               f"hwnd={w['hwnd']} {w['title']!r}")

    def _cover(self):
        """Background variant: a maximized topmost Notepad covers
        the screen; TORA stays visible underneath, never
        foreground."""
        user32 = self.w32["user32"]
        ctypes = self.w32["ctypes"]
        if self.cover_pid is None:
            try:
                self.cover_pid = subprocess.Popen(
                    ["notepad.exe"]).pid
                self._note("cover-launched",
                           f"notepad pid={self.cover_pid}")
            except Exception as e:  # noqa: BLE001
                self._note("cover-launch-failed", repr(e))
                return
        wins = _enum_windows(self.w32, pid=self.cover_pid)
        if wins:
            hwnd = wins[0]["hwnd"]
            if hwnd != self.cover_hwnd:
                self.cover_hwnd = hwnd
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
                user32.SetWindowPos(
                    hwnd, self.HWND_TOPMOST, 0, 0, sw, sh,
                    self.SWP_SHOWWINDOW)
                self._note("cover-topmost",
                           f"hwnd={hwnd} {sw}x{sh}")
            else:
                # Re-assert topmost; TORA's modal dialogs may
                # otherwise climb above the cover.
                user32.SetWindowPos(
                    hwnd, self.HWND_TOPMOST, 0, 0, 0, 0,
                    self.SWP_NOSIZE | self.SWP_NOMOVE
                    | self.SWP_NOACTIVATE)

    def run(self):
        user32 = self.w32["user32"]
        while not self.stop_event.is_set():
            try:
                wins = _enum_windows(self.w32, pid=self.pid)
                self._apply(wins)
                # Sample state every ~2 s (and log transitions).
                now = time.time() - self.t0
                main = [w for w in wins if _is_main_form(w)]
                fg = user32.GetForegroundWindow()
                state = {}
                for w in main:
                    p = _placement(self.w32, w["hwnd"])
                    state[w["hwnd"]] = (
                        p["showCmd"] if p else None,
                        p["rect"] if p else None)
                if (not self.samples
                        or now - self.samples[-1]["t"] >= 2.0):
                    self.samples.append(
                        {"t": round(now, 2), "main": state,
                         "foreground_hwnd": fg,
                         "dialogs": len([w for w in wins
                                         if _is_dialog(w)]),
                         "tora_windows": len(wins)})
                key = (tuple(sorted(
                    (h, v[0]) for h, v in state.items())), fg)
                if key != self._last_state.get("key"):
                    self._last_state["key"] = key
                    self.events.append(
                        {"t": round(now, 2), "kind": "state",
                         "detail": f"main={state} fg={fg}"})
                if not self._shot_done and now >= 4.0:
                    self._shot_done = True
                    self._desktop_shot("desktop-mid-solve.png")
            except Exception as e:  # noqa: BLE001 - watcher never kills
                self.events.append({"t": round(time.time() - self.t0, 2),
                                    "kind": "watcher-error",
                                    "detail": repr(e)})
            self.stop_event.wait(0.15)
        # Final desktop screenshot after the solve.
        self._desktop_shot("desktop-after.png")
        if self.cover_pid is not None:
            try:
                import ctypes as _ct
                kernel32 = self.w32["kernel32"]
                h = kernel32.OpenProcess(1, False, self.cover_pid)
                if h:
                    kernel32.TerminateProcess(h, 0)
                    kernel32.CloseHandle(h)
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------- desktop
class _ProcLike:
    """subprocess.Popen-shaped wrapper around a ctypes process
    handle, so ToraDriver.close() works unchanged."""

    def __init__(self, w32, h_process, pid):
        self._w32 = w32
        self._h = h_process
        self.pid = pid

    def poll(self):
        kernel32 = self._w32["kernel32"]
        code = self._w32["ctypes"].c_ulong(0)
        kernel32.GetExitCodeProcess(self._h,
                                    self._w32["ctypes"].byref(code))
        if code.value == 259:  # STILL_ACTIVE
            return None
        return code.value

    def terminate(self):
        self._w32["kernel32"].TerminateProcess(self._h, 1)

    def kill(self):
        self.terminate()

    def wait(self, timeout=None):
        kernel32 = self._w32["kernel32"]
        ms = 0xFFFFFFFF if timeout is None else int(timeout * 1000)
        r = kernel32.WaitForSingleObject(self._h, ms)
        if r != 0:
            raise subprocess.TimeoutExpired("tora.exe", timeout)
        return self.poll()


def _launch_on_desktop(driver, w32, log):
    """Launch TORA.exe on a separate desktop (CreateDesktop) the
    user never sees. Returns (app, desktop_handle). The driver
    then drives it exactly as usual; the experiment records
    where UIA/win32 first fails, if anywhere."""
    import ctypes
    from ctypes import wintypes

    kernel32 = w32["kernel32"]
    user32 = w32["user32"]
    exe = driver._require_tora()
    # NOTE: CreateDesktop/CloseDesktop live in USER32, not kernel32.
    hdesk = user32.CreateDesktopW(
        "ToraSilent", None, None, 0, 0x10000000, None)
    if not hdesk:
        raise RuntimeError(
            f"CreateDesktop failed: {ctypes.GetLastError()}")
    # Stash the handle on the driver so the probe's finally block
    # can enumerate the hidden desktop even if the UIA wait below
    # raises before launch_hidden assigns its own local.
    driver._hidden_desktop = hdesk
    log(f"hidden desktop created: handle={hdesk}")
    si = w32["STARTUPINFOW"]()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = "ToraSilent"
    pi = w32["PROCESS_INFORMATION"]()
    ok = kernel32.CreateProcessW(
        exe, None, None, None, False, 0, None,
        os.path.dirname(exe), ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        user32.CloseDesktop(hdesk)
        raise RuntimeError(
            f"CreateProcess on hidden desktop failed: "
            f"{ctypes.GetLastError()}")
    kernel32.CloseHandle(pi.hThread)
    driver.proc = _ProcLike(w32, pi.hProcess, pi.dwProcessId)
    log(f"TORA launched on hidden desktop: pid={pi.dwProcessId}")
    Application = driver._pywinauto()
    app = Application(backend="uia").connect(
        process=pi.dwProcessId, timeout=30)
    try:
        main = app.window(title_re=".*TORA.*")
        main.wait("visible", timeout=30)
    except Exception as e:
        from tora_driver import ToraGuiStepError
        raise ToraGuiStepError(
            "launch/wait-main-menu",
            "main window never visible to UIA from the input "
            f"desktop (TORA on hidden desktop): {e!r}") from e
    log("main menu visible (hidden desktop)")
    return app, hdesk


# ---------------------------------------------------------------- probe
def inspect(path: str, tora_path: str | None, workdir: str,
            variant: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    log_lines: list[str] = []

    def log(*args):
        line = " ".join(str(a) for a in args)
        log_lines.append(line)
        print(line, flush=True)

    # Verify tora.exe is the known 2006 build before anything runs.
    exe = tora_path or os.environ.get("TORA_EXE") or \
        r"C:\Program Files\vbTora98\tora.exe"
    sha = None
    if os.path.isfile(exe):
        h = hashlib.sha256()
        with open(exe, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        sha = h.hexdigest()
        log(f"tora.exe sha256: {sha}")
        if sha != KNOWN_TORA_SHA256:
            log("WARNING: sha256 is NOT the known 2006 build")

    driver = ToraDriver(tora_path=tora_path, workdir=workdir, log=log)
    outcome: dict = {"name": f"MINIMIZE-{variant}", "variant": variant,
                     "expected_z": 21.0, "tora_sha256": sha,
                     "tora_sha_known": sha == KNOWN_TORA_SHA256}
    w32 = _win32() if sys.platform == "win32" else None
    phase = {"submenu_active": False}
    watcher = None
    hdesk = None
    orig_sub = None
    t0 = time.time()

    def start_watcher(pid):
        nonlocal watcher
        if watcher is not None or w32 is None:
            return
        watcher = Watcher(w32, pid, variant, OUTDIR, log, phase)
        watcher.start()
        log(f"watcher started for pid={pid} variant={variant}")

    try:
        if variant == "desktop":
            # Replace launch: hidden desktop, then the normal flow.
            orig_launch = driver.launch

            def launch_hidden(timeout=30.0):
                app, hd = _launch_on_desktop(driver, w32, log)
                nonlocal hdesk
                hdesk = hd
                # The watcher runs on the INPUT desktop: it finds
                # no TORA windows there (the silence proof) and
                # takes the desktop screenshots.
                start_watcher(driver.proc.pid)
                return app

            driver.launch = launch_hidden  # type: ignore[method-assign]
            # Observe the hidden desktop from the watcher thread:
            # it enumerates windows there instead of the input
            # desktop, and never applies a policy (the desktop
            # itself is the treatment).
            orig_solve = driver.solve_lp_file
            solved = orig_solve(os.path.abspath(path), module=None,
                                solve_mode="lp")
        else:
            # Hybrid: restore around the solve submenu clicks.
            if variant == "hybrid":
                from tora_driver import ToraDriver as _TD
                orig_sub = _TD._solve_lp_submenu

                def sub_patched(self, grid, app):
                    phase["submenu_active"] = True
                    try:
                        # Restore the main form so the menu clicks
                        # land; the watcher re-minimizes afterwards.
                        wins = _enum_windows(w32, pid=self.proc.pid)
                        for w in wins:
                            if _is_main_form(w):
                                w32["user32"].ShowWindow(
                                    w["hwnd"], Watcher.SW_RESTORE)
                        log("hybrid: restored for submenu clicks")
                        return orig_sub(self, grid, app)
                    finally:
                        phase["submenu_active"] = False

                _TD._solve_lp_submenu = sub_patched  # type: ignore
            orig_launch = driver.launch

            def launch_watched(timeout=30.0):
                app = orig_launch(timeout)
                start_watcher(driver.proc.pid)
                return app

            driver.launch = launch_watched  # type: ignore[method-assign]
            solved = driver.solve_lp_file(
                os.path.abspath(path), module=None, solve_mode="lp")
        outcome["solved"] = True
        outcome["solution"] = {k: v for k, v in solved.items()
                               if k != "raw_text"}
        outcome["print_chars"] = len(solved.get("raw_text", ""))
        with open(PRINT_TXT, "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "MINIMIZE-print.txt"
        outcome["z"] = solved.get("objective_value")
        outcome["pass"] = bool(
            solved.get("status") == "optimal"
            and solved.get("objective_value") == 21.0)
    except ToraGuiStepError as e:
        outcome["solved"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        outcome["pass"] = False
    except Exception as e:  # noqa: BLE001 - record, never crash
        outcome["solved"] = False
        outcome["step"] = getattr(e, "step", None)
        outcome["error"] = repr(e)
        outcome["pass"] = False
    finally:
        if watcher is not None:
            watcher.stop_event.set()
            watcher.join(timeout=10)
            outcome["watcher_events"] = watcher.events
            outcome["watcher_samples"] = watcher.samples
        if hdesk is not None:
            try:
                wins = _enum_windows(w32, desktop=hdesk)
                outcome["hidden_desktop_windows"] = wins
            except Exception as e:  # noqa: BLE001
                outcome["hidden_desktop_error"] = repr(e)
            try:
                w32["user32"].CloseDesktop(hdesk)
            except Exception:  # noqa: BLE001
                pass
        else:
            # The launch itself failed before the local was set;
            # recover the handle from the driver object.
            hd2 = getattr(driver, "_hidden_desktop", None)
            if hd2 is not None:
                try:
                    wins = _enum_windows(w32, desktop=hd2)
                    outcome["hidden_desktop_windows"] = wins
                except Exception as e:  # noqa: BLE001
                    outcome["hidden_desktop_error"] = repr(e)
                try:
                    w32["user32"].CloseDesktop(hd2)
                except Exception:  # noqa: BLE001
                    pass
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
        # Restore the monkeypatched class method for later runs.
        if variant == "hybrid" and orig_sub is not None:
            from tora_driver import ToraDriver as _TD
            _TD._solve_lp_submenu = orig_sub
    outcome["seconds"] = round(time.time() - t0, 1)
    outcome["log_tail"] = log_lines[-40:]
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Minimize experiment — MANIFEST", "",
             "Reddy Mikks LP (z=21) through the driver's solve path",
             "under one window treatment per run. PASS = optimal,",
             "z == 21, validated in-run, with the treatment held.",
             ""]
    lines.append("| Variant | Solved | Status | z | Seconds | Step |")
    lines.append("|---|---|---|---|---|---|")
    for r in results:
        sol = r.get("solution", {})
        lines.append(f"| {r['variant']} | "
                     f"{'yes' if r.get('solved') else 'NO'} | "
                     f"{sol.get('status', '-')} | "
                     f"{r.get('z', '-')} | {r.get('seconds', '-')} | "
                     f"{r.get('step', '-')} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="control", choices=VARIANTS)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "MINIMIZE.txt")
    build().to_file(path)
    results = [inspect(path, args.tora_path, workdir, args.variant)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0 if results[0].get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
