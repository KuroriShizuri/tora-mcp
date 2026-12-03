#!/usr/bin/env python3
"""Steal-detector POSITIVE CONTROL (Opus #11 §B-6 / Q3).

One silent Reddy LP solve (z=21) with a DELIBERATE foreground
thief raised mid-solve: a real console window (cmd.exe, NO
CREATE_NO_WINDOW -- the exact shape of the prime suspect for
the v3 thief, the worker console landing on the default
desktop), titled STEAL-CONTROL-THIEF, held in the foreground
for ~2 s, then removed. The detector MUST record it AND
identify it (HWND + class + title + PID + step interval, from
both the 50 ms poll sampler and the WinEvent hook).

Exit 0 iff the control passed: >= 1 steal observed whose
fg_pid is the thief console's pid, fully identified, AND the
solve itself still returned z=21. A detector that misses a
deliberate 2 s thief proves nothing about 0 steals; a
detector that catches it makes the 0-steal runs meaningful.

The thief is foregrounded naturally first (a new console
window usually takes foreground on its own); if it does not
within 0.5 s, the probe foregrounds it explicitly and records
which path was used -- the control tests the DETECTOR, not the
thief's ability to steal on its own.

Foreground-lock note (2026-12-03, v6r2 control run 47070180941):
on a headless runner the probe is a background process with no
foreground rights, so a plain SetForegroundWindow fails -- the
first control attempt ended foregrounded_by=FAILED with 0
steals, i.e. the thief never became foreground at all and the
detector was never exercised. The explicit path therefore uses
AttachThreadInput (attach this thread to the current foreground
thread, then SetForegroundWindow), the documented workaround;
tora_silent.py already binds both functions and uses the same
pattern for LockSetForegroundWindow.

Second failure (v6r3 control run 47073503757): FAILED again
with the attach path. The record could not say whether the
thief window was ever found (title race: the console exists
before its `title` command runs) or whether the attach /
SetForegroundWindow step failed, so the find and the force
steps now retry and record per-attempt diagnostics, and the
thief window is matched by OWNER PID as well as by title.

Third failure (v6r4 control run 47074171476): the diagnostics
finally pinned it -- find polled 25x over 5 s and matched
NOTHING, by pid or by title. The thief console window never
existed on the Default desktop at all. Two compounding causes:
(1) a child cmd.exe INHERITS the parent's console when the
parent has one, so no new window is created -- the fix is
CREATE_NEW_CONSOLE, which forces a fresh console window;
(2) `timeout /t 5` exits IMMEDIATELY when stdin is redirected
("Input redirection is not supported"), as it is on a runner,
so the thief would die in ~0.3 s even if a window appeared --
replaced by `ping -n 11 127.0.0.1 >nul` (~10 s, stdin-proof).
A side correction from the same diagnosis: console windows are
owned by conhost.exe, so GetWindowThreadProcessId on one never
returns the cmd.exe pid -- matching by owner pid can never
work and is dropped; title is the only match.

Fourth failure (v6r5 control run 47074624129): the find STILL
matched nothing -- but the POLL SAMPLER recorded a real steal
(steals_poll50=1, complete identification) whose window is
class CASCADIA_HOSTING_WINDOW_CLASS, title "Terminal", pid
9008, step dialog-commit. The console opened in WINDOWS
TERMINAL, not conhost: wrong class filter in the find, and the
WT window title never becomes the tab title. The detector
itself is PROVEN by this run -- it caught a deliberate
mid-solve console thief with full identification. What failed
was only the control's bookkeeping: the find must accept the
Cascadia class (matched as a NEW window vs a pre-spawn hwnd
snapshot), and the pass criterion must match the steal by
HWND, not by cmd pid (a console window's pid is its host's --
conhost or WindowsTerminal -- never the cmd.exe pid). The
WinEvent hook recorded nothing in this run either
(winevent_raw empty), consistent with every v3/v6 run on GH
runners: the 0-steal claims rest on the 50 ms poll sampler,
which this control validates; the hook contributes nothing
here.

Usage (Windows):
  python probe_steal_positive_control.py --outdir <dir> \
      --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402
from probe_p4_fix1 import _identify  # noqa: E402

THIEF_TITLE = "STEAL-CONTROL-THIEF"
THIEF_AT_S = 6.0      # seconds after solve start: mid-solve
THIEF_HOLD_S = 2.0    # seconds the thief stays foreground


def _fg_info(w32):
    user32 = w32["user32"]
    fg = ts._fg_hwnd(w32)
    if not fg:
        return None
    return {"hwnd": fg, "pid": ts._w32_pid(user32, fg),
            "class": ts._w32_class(user32, fg),
            "title": ts._w32_text(user32, fg)}


def _force_foreground(w32, hwnd, attempts=3):
    """SetForegroundWindow via AttachThreadInput, with retries.

    Attaches this thread's input to the current foreground
    thread, calls SetForegroundWindow, detaches, then checks
    the foreground window is really the target. Without the
    attach, a background process on a headless runner cannot
    take the foreground at all (foreground lock). Returns
    (ok, diag) where diag records every attempt's attach /
    SetForegroundWindow return and the fg window afterwards,
    so a failure is diagnosable from the record instead of a
    bare FAILED.
    """
    import ctypes
    user32 = w32["user32"]
    kernel32 = w32["kernel32"]
    diag = {"attempts": []}
    for _ in range(attempts):
        now = _fg_info(w32)
        if now and now.get("hwnd") == hwnd:
            diag["attempts"].append({"already": True})
            return True, diag
        fg = ts._fg_hwnd(w32)
        att = {"attached": False, "setfg": None,
               "fg_after": None, "fg_after_title": None}
        diag["attempts"].append(att)
        if not fg:
            att["setfg"] = bool(user32.SetForegroundWindow(hwnd))
        else:
            pid = ctypes.c_ulong(0)
            fg_thread = user32.GetWindowThreadProcessId(
                fg, ctypes.byref(pid))
            my_thread = kernel32.GetCurrentThreadId()
            attached = False
            try:
                attached = bool(user32.AttachThreadInput(
                    my_thread, fg_thread, True))
                att["attached"] = attached
                att["setfg"] = bool(
                    user32.SetForegroundWindow(hwnd))
            finally:
                if attached:
                    try:
                        user32.AttachThreadInput(
                            my_thread, fg_thread, False)
                    except Exception:
                        pass
        now = _fg_info(w32)
        if now:
            att["fg_after"] = now.get("hwnd")
            att["fg_after_title"] = now.get("title")
            if now.get("hwnd") == hwnd:
                return True, diag
        time.sleep(0.3)
    return False, diag


CONSOLE_CLASSES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")


def _top_hwnds(w32):
    """All current top-level window handles (pre-spawn snapshot)."""
    import ctypes
    user32 = w32["user32"]
    hwnds = set()

    @ts._WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        hwnds.add(hwnd)
        return True

    user32.EnumWindows(cb, None)
    return hwnds


def _find_thief_window(w32, before=None, timeout_s=5.0):
    """The console window of the thief.

    Polls up to timeout_s. A console window exists before its
    `title` command runs, so a single shot races console
    startup on a slow runner; and on this runner the console
    opens in WINDOWS TERMINAL (class
    CASCADIA_HOSTING_WINDOW_CLASS, window title "Terminal" --
    the `title` command sets the TAB title, not the window
    title), so the class filter must accept both console
    hosts. Matched as (a) a NEW top-level window of either
    console class (vs the pre-spawn snapshot), or (b) any
    window whose title contains THIEF_TITLE. Console windows
    are owned by their host (conhost / WindowsTerminal), so
    owner-pid matching can never work and is not used.
    Returns (hwnd_or_None, diag).
    """
    import ctypes
    user32 = w32["user32"]
    before = before or set()
    diag = {"polls": 0, "matched_by": None, "found_title": None,
            "found_class": None}
    deadline = time.monotonic() + timeout_s
    while True:
        diag["polls"] += 1
        found = []

        @ts._WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                         ctypes.c_void_p)
        def cb(hwnd, _):
            try:
                cls = ts._w32_class(user32, hwnd)
                title = ts._w32_text(user32, hwnd)
                if THIEF_TITLE in title:
                    found.append((hwnd, "title", title, cls))
                elif hwnd not in before and \
                        cls in CONSOLE_CLASSES:
                    found.append((hwnd, "new-console", title, cls))
            except Exception:
                pass
            return True

        user32.EnumWindows(cb, None)
        if found:
            hwnd, by, title, cls = found[0]
            diag["matched_by"] = by
            diag["found_title"] = title
            diag["found_class"] = cls
            return hwnd, diag
        if time.monotonic() >= deadline:
            return None, diag
        time.sleep(0.2)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_steal_positive_control is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user32 = w32["user32"]
    user_hwnd, notepad = C.launch_notepad(w32)
    holder: dict = {}

    def run_solve():
        t0 = time.monotonic()
        holder["t0"] = t0
        holder["rec"] = C.run_silent(
            "steal-control-reddy", problem=C.lp_reddy(),
            module="Linear Programming", solve_mode="lp",
            workdir=os.path.join(workdir, "work-steal-control"),
            tora_path=tora_path, user_hwnd=user_hwnd)

    th = threading.Thread(target=run_solve, daemon=True)
    th.start()
    # Wait until the solve is mid-flight (or done -- too fast).
    while "t0" not in holder:
        time.sleep(0.05)
    thief = {"pid": None, "foregrounded_by": None,
             "fg_before": _fg_info(w32)}
    try:
        dt = time.monotonic() - holder["t0"]
        if dt < THIEF_AT_S:
            time.sleep(THIEF_AT_S - dt)
        if not th.is_alive():
            thief["error"] = ("solve finished before the thief "
                              "could be raised")
        else:
            # The thief: a real console, no CREATE_NO_WINDOW.
            # CREATE_NEW_CONSOLE forces a FRESH console window:
            # a child otherwise inherits the parent's console
            # and no window ever appears (v6r4 lesson). The wait
            # is ping, not timeout: timeout exits instantly when
            # stdin is redirected, as it is on a runner.
            # Snapshot hwnds first: on this runner the console
            # opens in Windows Terminal, whose window title never
            # becomes the tab title -- the thief window is found
            # as a NEW console-class window.
            before = _top_hwnds(w32)
            proc = subprocess.Popen(
                ["cmd.exe", "/c",
                 f"title {THIEF_TITLE} & "
                 "ping -n 11 127.0.0.1 >nul"],
                creationflags=subprocess.CREATE_NEW_CONSOLE)
            thief["pid"] = proc.pid
            holder["thief_proc"] = proc
            hwnd, find_diag = _find_thief_window(w32, before)
            thief["find"] = find_diag
            if hwnd is None:
                thief["foregrounded_by"] = "FAILED"
            else:
                thief["hwnd"] = hwnd
                fg = _fg_info(w32)
                if fg and fg.get("hwnd") == hwnd:
                    thief["foregrounded_by"] = "self"
                else:
                    ok, force_diag = _force_foreground(w32, hwnd)
                    thief["force"] = force_diag
                    thief["foregrounded_by"] = ("probe-attach" if ok
                                                else "FAILED")
            time.sleep(THIEF_HOLD_S)
            try:
                _force_foreground(w32, user_hwnd)
            except Exception:
                pass
    finally:
        # Only the thief is cleaned up here -- Notepad (the user
        # window) must stay alive until the solve finishes, or
        # the sampler would record every later sample as a steal
        # against a dead user_hwnd.
        proc = holder.get("thief_proc")
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
    th.join(timeout=180)
    try:
        notepad.terminate()
        C.terminate_registered_helpers()
    except Exception:
        pass
    rec = holder.get("rec") or {}
    z = rec.get("parsed", {}).get("objective_value")
    thieves = _identify(rec)
    thief_pid = thief.get("pid")
    thief_hwnd = thief.get("hwnd")
    # Match the recorded steal to the thief window by HWND, not
    # by cmd pid: a console window belongs to its host process
    # (conhost / WindowsTerminal), never to the cmd.exe pid, so
    # a pid match could never succeed (v6r5 lesson).
    identified = [t for t in thieves
                  if t.get("complete") and (
                      (thief_hwnd is not None
                       and t.get("fg_hwnd") == thief_hwnd)
                      or t.get("fg_pid") == thief_pid)]
    # WinEvent side: any foreign event carrying the thief pid?
    winevent_hit = any(
        (e.get("pid") == thief_pid or e.get("hwnd") in
         [t.get("fg_hwnd") for t in thieves])
        for e in (rec.get("winevent_raw") or [])
        if isinstance(e, dict))
    rec["thief"] = thief
    rec["thieves"] = thieves
    rec["thief_identified"] = identified
    rec["winevent_hit"] = winevent_hit
    control_passed = bool(
        thief_pid is not None
        and thief.get("foregrounded_by") in ("self", "probe",
                                             "probe-attach")
        and identified
        and z is not None and abs(z - 21.0) < 0.01)
    rec["passed"] = control_passed
    notes = [
        "Opus #11 §B-6 / Q3 positive control: deliberate console "
        "thief (no CREATE_NO_WINDOW) raised mid-solve, held ~2 s.",
        f"Thief pid={thief_pid}, foregrounded_by="
        f"{thief.get('foregrounded_by')}; steals observed: "
        f"{rec.get('steals_poll50')} (poll) / "
        f"{rec.get('steals_winevent')} (winevent); identified with "
        f"thief pid: {len(identified)}; winevent saw thief: "
        f"{winevent_hit}; solve z={z} (want 21.0).",
        "Control PASSES iff the detector recorded AND identified "
        "the thief while the solve stayed correct. A passing "
        "control is what makes the 0-steal runs meaningful.",
    ]
    C.write_results(ns.outdir, "steal-positive-control",
                    "Steal-detector positive control (Opus #11 §B-6)",
                    [rec], notes,
                    extra={"control_passed": control_passed,
                           "thief_pid": thief_pid,
                           "thief_hwnd": thief_hwnd,
                           "thief_foregrounded_by":
                               thief.get("foregrounded_by"),
                           "n_steals": rec.get("steals_poll50"),
                           "n_identified": len(identified)})
    C.log("steal-control",
          f"done: control_passed={control_passed} "
          f"thief_pid={thief_pid} identified={len(identified)}")
    return 0 if control_passed else 1


if __name__ == "__main__":
    sys.exit(main())
