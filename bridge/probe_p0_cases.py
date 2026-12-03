#!/usr/bin/env python3
"""Opus 5.5 silent-validation P0 stress cases 1-10 (GH Actions).

Each case runs the FIXED silent path (tora_silent.py, 13 Opus holes
fixed) on a Windows runner and measures exactly what Opus specified:
total_s, per-step seconds, steals_winevent, steals_poll50, flash_s,
appstarting_cursor_s, fallback, blind_error, orphan processes /
desktops, GDI/USER handle counts.

Usage (Windows, inside bridge/):
  python probe_p0_cases.py --case 1 --outdir bridge\\experiments\\p0-case1 \
      --tora-path C:\\tora-test\\tora.exe
Output: p0-case<N>-result.json (+ raw print copies) in --outdir.
Exit code: 0 when the case PASSES per Opus, 1 otherwise (a FAIL is a
finding, not a crash -- the JSON always carries the evidence).

Cases (OPUS-JAWABAN-SILENT-VALIDASI.md Q2 P0 is authoritative):
  1 back-to-back A/B/A/B + locked print on last solve
  2 print failures (a) read-only (b) locked (c) spooler stopped
    (d) output dir deleted -- each a separate sub-run
  3 error dialogs: infeasible / unbounded / unstable queue /
    malformed file / nonexistent path
  4 synthetic active user: SendInput typing into Notepad + Explorer
    context menu left open mid-solve (real-person version LAPTOP-ONLY)
  5 fallback contamination: hook stops blind TORA just before print
  6 positive control of the steal detector (20/40/2000 ms flashes)
  7 Klee-Minty all-iterations (7 pivots) + alternate optima
  8 IP user-guided B&B, branch x1 first vs x2 first
  9 concurrency: 3 simultaneous solves, shared vs separate workdir
 10 locale id-ID: identical answers to en-US
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_silent as ts  # noqa: E402
from tora_problem import (  # noqa: E402
    IPProblem, LPConstraint, LPProblem, QueuingProblem, TransportProblem)

MODULE_LP = "Linear Programming"
MODULE_IP = "Integer programming"
MODULE_TRANSPORT = "Transportation model"
MODULE_QUEUING = "Queuing analysis"

# Opus case-1 constraints (shared by A, B, alt, C).
CONS_AB = [
    LPConstraint([1.0, 0.0], "<=", 4.0),
    LPConstraint([0.0, 2.0], "<=", 12.0),
    LPConstraint([3.0, 2.0], "<=", 18.0),
]


def lp_a():
    return LPProblem(title="P0-A", sense="Maximize",
                     var_names=["x", "y"], objective=[3.0, 5.0],
                     constraints=list(CONS_AB))


def lp_b():
    return LPProblem(title="P0-B", sense="Maximize",
                     var_names=["x", "y"], objective=[5.0, 2.0],
                     constraints=list(CONS_AB))


def lp_alt():
    return LPProblem(title="P0-ALT", sense="Maximize",
                     var_names=["x", "y"], objective=[3.0, 2.0],
                     constraints=list(CONS_AB))


def lp_half():
    # Locale probe: "0.5" coefficient in the input file.
    return LPProblem(title="P0-HALF", sense="Maximize",
                     var_names=["x", "y"], objective=[0.5, 1.0],
                     constraints=list(CONS_AB))


def lp_klee_minty():
    return LPProblem(
        title="P0-KLEE", sense="Maximize",
        var_names=["x1", "x2", "x3"], objective=[100.0, 10.0, 1.0],
        constraints=[
            LPConstraint([1.0, 0.0, 0.0], "<=", 1.0),
            LPConstraint([20.0, 1.0, 0.0], "<=", 100.0),
            LPConstraint([200.0, 20.0, 1.0], "<=", 10000.0),
        ])


def lp_reddy():
    return LPProblem(
        title="Reddy Mikks", sense="Maximize",
        var_names=["Exterior", "Interior"], objective=[5.0, 4.0],
        constraints=[
            LPConstraint([6.0, 4.0], "<=", 24.0),
            LPConstraint([1.0, 2.0], "<=", 6.0),
            LPConstraint([-1.0, 1.0], "<=", 1.0),
            LPConstraint([0.0, 1.0], "<=", 2.0),
        ])


def lp_infeasible():
    return LPProblem(
        title="Infeasible test", sense="Maximize",
        var_names=["A", "B"], objective=[1.0, 1.0],
        constraints=[
            LPConstraint([1.0, 0.0], "<=", 1.0),
            LPConstraint([1.0, 0.0], ">=", 2.0),
            LPConstraint([0.0, 1.0], "<=", 5.0),
        ], l2="4")


def lp_unbounded():
    return LPProblem(
        title="Unbounded test", sense="Maximize",
        var_names=["A", "B"], objective=[1.0, 1.0],
        constraints=[LPConstraint([0.0, 1.0], "<=", 1.0)], l2="2")


def ip_opus8():
    return IPProblem(
        title="IP B&B", sense="Maximize", var_names=["x1", "x2"],
        objective=[5.0, 4.0],
        constraints=[LPConstraint([1.0, 1.0], "<=", 5.0),
                     LPConstraint([10.0, 6.0], "<=", 45.0)],
        integer_flags=["y", "y"])


def transport_t():
    return TransportProblem(
        title="Trans 2x2", source_names=["S1", "S2"],
        dest_names=["D1", "D2"], costs=[[1.0, 5.0], [4.0, 2.0]],
        supply=[10.0, 20.0], demand=[15.0, 15.0])


def queue_mm1():
    return QueuingProblem(
        title="Queue M/M/1",
        scenarios=[[2.0, 3.0, 1, "infinity", "infinity"]])


def log(*a):
    print("[p0]", *a, flush=True)


# ---------------------------------------------------------------- helpers
def write_crlf(path, lines):
    """Write a TORA input file exactly like the writers do."""
    with open(path, "w", encoding="ascii", newline="") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return path


def write_problem(problem, path):
    return problem.to_file(path)


def tasklist_pids(image):
    """PIDs of a running image (tasklist CSV); [] on any failure."""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV",
             "/NH"], capture_output=True, text=True, timeout=30)
        pids = []
        for line in out.stdout.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 2 and parts[0].lower() == image.lower():
                try:
                    pids.append(int(parts[1]))
                except ValueError:
                    pass
        return pids
    except Exception:
        return []


def python_worker_pids():
    """PIDs of python.exe processes running a tora_silent worker."""
    try:
        ps = ("Get-CimInstance Win32_Process -Filter "
              "\"Name='python.exe'\" | ForEach-Object { "
              "$_.ProcessId + '|' + $_.CommandLine }")
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=60)
        pids = []
        for line in out.stdout.splitlines():
            if "tora_silent.py" in line and " worker " in line:
                try:
                    pids.append(int(line.split("|", 1)[0]))
                except ValueError:
                    pass
        return pids
    except Exception:
        return []


def list_desktops():
    """Desktop names on the current window station (ctypes)."""
    names = []
    try:
        user32 = ctypes.windll.user32
        CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_wchar_p,
                                ctypes.c_void_p)

        def _cb(name, _param):
            names.append(name)
            return True

        user32.EnumDesktopsW(None, CB(_cb), None)
    except Exception:
        pass
    return names


def gui_resources():
    """(gdi, user) handle counts of this process; (None, None) on fail."""
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hproc = kernel32.GetCurrentProcess()
        gdi = user32.GetGuiResources(hproc, 0)
        usr = user32.GetGuiResources(hproc, 1)
        return int(gdi), int(usr)
    except Exception:
        return None, None


def orphan_snapshot():
    return {"tora_pids": tasklist_pids("tora.exe"),
            "worker_pids": python_worker_pids(),
            "desktops": list_desktops(),
            "gui": gui_resources()}


def orphan_diff(before, after):
    """Orphans = tora/worker pids or ToraHidden desktop present after
    the case that were not present before it."""
    new_tora = sorted(set(after["tora_pids"]) - set(before["tora_pids"]))
    new_workers = sorted(set(after["worker_pids"])
                         - set(before["worker_pids"]))
    hidden = "ToraHidden" in after["desktops"]
    g0, u0 = before["gui"]
    g1, u1 = after["gui"]
    return {"new_tora_pids": new_tora, "new_worker_pids": new_workers,
            "hidden_desktop_open": hidden,
            "gdi_before": g0, "gdi_after": g1,
            "user_before": u0, "user_after": u1,
            "orphan": bool(new_tora or new_workers or hidden)}


def evidence(parsed):
    """Pull the Opus measurement fields out of a solve result."""
    s = (parsed or {}).get("silent", {}) or {}
    w = s.get("winevent", {}) or {}
    steps = {st.get("step"): st.get("seconds")
             for st in s.get("steps", []) if st.get("step")}
    return {
        "total_s": s.get("total_seconds"),
        "per_step_s": steps,
        "timings": s.get("timings", {}),
        "steals_winevent": w.get("steal_count_winevent"),
        "steals_poll50": s.get("steal_count"),
        "flash_s": s.get("flash_seconds_launcher"),
        "flash_count_winevent": w.get("flash_count"),
        "fg_null_winevent": w.get("fg_null_count"),
        "fg_null_poll": s.get("fg_null_count_poll"),
        "appstarting_cursor_s": s.get("appstarting_cursor_s"),
        "fallback": s.get("fallback"),
        "blind_error": s.get("blind_error"),
        "blind_tree_kill": s.get("blind_tree_kill"),
        "passed_zero_steal": s.get("passed_zero_steal"),
        "fully_silent": s.get("fully_silent"),
        "attempt_output_paths": s.get("attempt_output_paths"),
        "steps_raw": s.get("steps", []),
    }


def fail_evidence(error):
    return {"total_s": None, "per_step_s": {}, "timings": {},
            "steals_winevent": None, "steals_poll50": None,
            "flash_s": None, "flash_count_winevent": None,
            "fg_null_winevent": None, "fg_null_poll": None,
            "appstarting_cursor_s": None, "fallback": None,
            "blind_error": repr(error), "blind_tree_kill": None,
            "passed_zero_steal": False, "fully_silent": False,
            "attempt_output_paths": None, "steps_raw": []}


def _err_essence(err):
    """One-line outcome for a sub-run that raised: never None, so
    the mechanical extractor never prints '?' or None for it
    (Opus #11 §B-3). A _SilentFail repr carries the step name;
    anything else is truncated to its first line."""
    if err is None:
        return "no error raised"
    s = repr(err).replace("\n", " ")
    return s[:160]


def _timeline_reached(timeline, step):
    """True when the bridge step timeline shows `step` STARTED (an
    entry with that step name — _begin_step appends at step start)
    or a LATER step started (the flow passed through it). Gap (h):
    an error string naming the print step is not enough on its own
    — the timeline must prove the solve actually reached print
    (v3 case 2: t_err 25-30 s looks like print timing, but the arms
    sabotage printer SETUP, not TORA's print attempt; without the
    timeline the intended condition is unproven)."""
    order = ("launch", "elect", "option2", "dialog-open",
             "dialog-commit", "grid", "save-dialog", "solve-problem",
             "submenu", "go-to-output", "output-combos",
             "all-iterations", "print", "parse-validate")
    if step not in order:
        return False
    idx = order.index(step)
    seen = {e.get("step") for e in (timeline or [])}
    return any(s in seen and order.index(s) >= idx for s in seen
               if s in order)


def read_print(workdir, outdir, tag):
    """Copy the blind print file (if any) into the outdir for the
    record; return its text ('' when absent)."""
    txt = ""
    src = os.path.join(workdir, "tora-out.txt")
    if os.path.exists(src):
        try:
            with open(src, "rb") as f:
                txt = f.read().decode("cp1252", errors="replace")
            shutil.copy(src, os.path.join(outdir, f"{tag}-print.txt"))
        except Exception:
            pass
    return txt


def check_no_steal(ev, expect_fallback_null=True):
    """Opus global fail rules for a blind run."""
    problems = []
    if expect_fallback_null and ev.get("fallback") is not None:
        problems.append(f"fallback={ev['fallback']!r}")
    if (ev.get("steals_winevent") or 0) > 0:
        problems.append(f"steals_winevent={ev['steals_winevent']}")
    if (ev.get("steals_poll50") or 0) > 0:
        problems.append(f"steals_poll50={ev['steals_poll50']}")
    if (ev.get("flash_s") or 0) > 0:
        problems.append(f"flash_s={ev['flash_s']}")
    return problems


class CaseCtx:
    def __init__(self, case, outdir, tora_path, workbase):
        self.case = case
        self.outdir = outdir
        self.tora_path = tora_path
        self.workbase = workbase
        self.log_lines = []
        os.makedirs(outdir, exist_ok=True)
        os.makedirs(workbase, exist_ok=True)

    def log(self, *a):
        msg = " ".join(str(x) for x in a)
        self.log_lines.append(f"{time.monotonic():.1f} {msg}")
        log(msg)

    def workdir(self, tag):
        d = os.path.join(self.workbase, tag)
        os.makedirs(d, exist_ok=True)
        return d

    def solve(self, problem, tag, module, solve_mode, submodule=None,
              strategy="e3", fallback_visible=False, from_node=1,
              to_node=None, ip_output_option=None, ip_branch_order=None):
        """One silent solve; returns (parsed, ev, raw_print, error)."""
        wd = self.workdir(tag)
        path = os.path.abspath(os.path.join(self.outdir, f"{tag}.txt"))
        write_problem(problem, path)
        t0 = time.monotonic()
        try:
            parsed = ts.solve_silent(
                path, module=module, solve_mode=solve_mode,
                submodule=submodule, from_node=from_node,
                to_node=to_node, tora_path=self.tora_path,
                workdir=wd, strategy=strategy,
                user_hwnd=getattr(self, "user_hwnd", None),
                log=self.log, fallback_visible=fallback_visible,
                ip_output_option=ip_output_option,
                ip_branch_order=ip_branch_order)
            err = None
        except Exception as e:  # noqa: BLE001 - evidence, not crash
            parsed, err = None, e
            self.log(f"{tag}: solve raised {e!r}")
        dt = round(time.monotonic() - t0, 2)
        ev = evidence(parsed) if parsed else fail_evidence(err)
        ev["wall_s"] = dt
        raw = read_print(wd, self.outdir, tag)
        return parsed, ev, raw, err


def launch_notepad(ctx):
    """The 'user window': Notepad foreground for the whole case.
    Returns (hwnd, proc)."""
    w32 = ts._win32()
    proc = subprocess.Popen(["notepad.exe"])
    hwnd = None
    for _ in range(50):
        time.sleep(0.1)
        hwnd = ts._find_top_raw(w32, proc.pid, class_name="Notepad")
        if hwnd:
            break
    if hwnd:
        try:
            w32["user32"].SetForegroundWindow(hwnd)
            time.sleep(0.3)
        except Exception as e:
            ctx.log(f"notepad SetForegroundWindow failed: {e!r}")
    ctx.log(f"notepad hwnd={hwnd} pid={proc.pid}")
    return hwnd, proc

# ---------------------------------------------------------------- case 1
def case1(ctx):
    """Back-to-back A, B, A, B in one driver; print locked on the
    last solve. Fail if any result equals the PREVIOUS solve's
    result, or the locked-print solve returns numbers."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    # Four sequential solves sharing ONE workdir (each solve spawns
    # a fresh worker + fresh tora.exe per H11 -- no TORA state
    # reuse; the shared tora-out.txt is exactly the stale-output
    # risk under test). A fresh driver object per solve keeps the
    # per-solve step/steal evidence clean (steps accumulate on a
    # reused driver).
    wd = ctx.workdir("c1")
    seq = [("A1", lp_a(), 36.0, {"x": 2.0, "y": 6.0}),
           ("B1", lp_b(), 26.0, {"x": 4.0, "y": 3.0}),
           ("A2", lp_a(), 36.0, {"x": 2.0, "y": 6.0})]
    results, problems = [], []
    for tag, prob, z, xy in seq:
        path = os.path.abspath(os.path.join(ctx.outdir, f"c1-{tag}.txt"))
        write_problem(prob, path)
        t0 = time.monotonic()
        try:
            drv = ts.SilentToraDriver(
                tora_path=ctx.tora_path, workdir=wd, log=ctx.log,
                strategy="e3", user_hwnd=ctx.user_hwnd)
            parsed = drv.solve(path, module=MODULE_LP,
                               solve_mode="lp", fallback_visible=False)
            err = None
        except Exception as e:  # noqa: BLE001
            parsed, err = None, e
        dt = round(time.monotonic() - t0, 2)
        ev = evidence(parsed) if parsed else fail_evidence(err)
        ev["wall_s"] = dt
        raw = read_print(wd, ctx.outdir, f"c1-{tag}")
        got_z = parsed.get("objective_value") if parsed else None
        got_xy = parsed.get("variables") if parsed else None
        results.append({"tag": tag, "expected_z": z, "got_z": got_z,
                        "expected_xy": xy, "got_xy": got_xy,
                        "status": parsed.get("status") if parsed else None,
                        "error": repr(err) if err else None,
                        "evidence": ev})
        ctx.log(f"c1 {tag}: z={got_z} (want {z}) xy={got_xy} "
                f"{dt}s fallback={ev['fallback']} "
                f"steals_winevent={ev['steals_winevent']} "
                f"steals_poll50={ev['steals_poll50']}")
        if err is not None:
            problems.append(f"{tag} raised {err!r}")
        elif got_z is None or abs(got_z - z) > 0.01:
            problems.append(f"{tag} z={got_z}, expected {z}")
        elif any(abs(got_xy.get(k, -999) - v) > 0.01
                 for k, v in xy.items()):
            problems.append(f"{tag} xy={got_xy}, expected {xy}")
        else:
            problems += check_no_steal(ev)
        # Stale-output tripwire: this solve's numbers must not
        # equal the PREVIOUS solve's numbers.
        if len(results) >= 2:
            prev = results[-2]
            if got_z is not None and prev["got_z"] is not None \
                    and abs(got_z - prev["got_z"]) < 0.01 \
                    and results[-1]["tag"] != prev["tag"]:
                problems.append(
                    f"{tag} z={got_z} equals previous solve "
                    f"{prev['tag']} z={prev['got_z']} (stale output?)")
    # Fourth solve: print locked. Hold the output file OPEN in
    # this process (no share-delete) so the worker's delete fails.
    lock_path = os.path.join(wd, "tora-out.txt")
    with open(lock_path, "w", encoding="ascii") as f:
        f.write("STALE-B")
    held = open(lock_path, "r+b")
    try:
        path = os.path.abspath(os.path.join(ctx.outdir, "c1-B2.txt"))
        write_problem(lp_b(), path)
        t0 = time.monotonic()
        try:
            drv4 = ts.SilentToraDriver(
                tora_path=ctx.tora_path, workdir=wd, log=ctx.log,
                strategy="e3", user_hwnd=ctx.user_hwnd)
            parsed = drv4.solve(path, module=MODULE_LP,
                                solve_mode="lp", fallback_visible=False)
            err = None
        except Exception as e:  # noqa: BLE001
            parsed, err = None, e
        dt = round(time.monotonic() - t0, 2)
        ev = evidence(parsed) if parsed else fail_evidence(err)
        ev["wall_s"] = dt
        locked = {"tag": "B2-locked", "expected": "structured error, "
                  "no numbers", "got_z":
                  parsed.get("objective_value") if parsed else None,
                  "error": repr(err) if err else None,
                  "time_to_error_s": dt, "evidence": ev}
        ctx.log(f"c1 B2-locked: parsed={'numbers!' if parsed else None} "
                f"error={locked['error']} {dt}s")
        if parsed is not None:
            problems.append("B2-locked returned numbers despite "
                            "locked print file")
        if err is None:
            problems.append("B2-locked raised no error")
        elif "print" not in repr(err).lower() \
                and "delete" not in repr(err).lower() \
                and "locked" not in repr(err).lower():
            problems.append(f"B2-locked error does not name the print "
                            f"path: {err!r}")
        if ev.get("fallback") is not None:
            problems.append(f"B2-locked fallback={ev['fallback']!r}")
    finally:
        held.close()
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 1, "expected": "A z=36 (2,6); B z=26 (4,3); "
            "A z=36; B locked-print -> structured error, no numbers",
            "got": {"solves": results, "locked": locked},
            "pass": not problems, "problems": problems,
            "orphans": orph}


# ---------------------------------------------------------------- case 2
def _spooler(action):
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"{action}-Service spooler -Force"],
        capture_output=True, text=True, timeout=60)
    return out.returncode, (out.stdout + out.stderr).strip()[-500:]


def case2(ctx):
    """Print failures, run separately. Each sub-run expects a
    structured print error within timeout, WITHOUT fallback."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    subs, problems = [], []

    def sub(tag, setup, note):
        wd = ctx.workdir(f"c2-{tag}")
        path = os.path.abspath(os.path.join(ctx.outdir, f"c2-{tag}.txt"))
        write_problem(lp_a(), path)
        setup(wd)
        t0 = time.monotonic()
        try:
            parsed = ts.solve_silent(
                path, module=MODULE_LP, solve_mode="lp",
                tora_path=ctx.tora_path, workdir=wd, strategy="e3",
                user_hwnd=ctx.user_hwnd, log=ctx.log,
                fallback_visible=False)
            err = None
        except Exception as e:  # noqa: BLE001
            parsed, err = None, e
        dt = round(time.monotonic() - t0, 2)
        ev = evidence(parsed) if parsed else fail_evidence(err)
        ev["wall_s"] = dt
        raw = read_print(wd, ctx.outdir, f"c2-{tag}")
        rec = {"sub": tag, "setup": note, "expected":
               "structured print error within timeout, no fallback, "
               "no numbers", "got_z":
               parsed.get("objective_value") if parsed else None,
               "got_status": ("print error: " + _err_essence(err)
                              if err is not None and
                              ("'print'" in repr(err) or
                               "setup-file-printer" in repr(err))
                              else _err_essence(err)),
               "error": repr(err) if err else None,
               "time_to_error_s": dt, "evidence": ev}
        ctx.log(f"c2 {tag}: error={rec['error']} {dt}s "
                f"fallback={ev['fallback']}")
        if parsed is not None:
            problems.append(f"c2-{tag} returned numbers: "
                            f"z={rec['got_z']}")
        if err is None:
            problems.append(f"c2-{tag} raised no error")
        if ev.get("fallback") is not None:
            problems.append(f"c2-{tag} fallback={ev['fallback']!r}")
        if dt > 300:
            problems.append(f"c2-{tag} took {dt}s (>300 s timeout)")
        # P3 fix (vacuous pass, run 46933923154): ANY structured
        # error used to count — every sub-run died at Option2 and
        # "passed". The error must be a PRINT-step error: a
        # _SilentFail('print', ...) or the driver's
        # setup-file-printer failure raised inside the print step.
        # An early blind-step failure (option2/elect/launch/...)
        # means the intended print failure was never reached.
        if err is not None and "'print'" not in repr(err) \
                and "setup-file-printer" not in repr(err):
            problems.append(
                f"c2-{tag} error is not a print error: {err!r} "
                "(the intended print failure was never reached)")
        # Gap (h): the error string alone is not enough — the
        # step timeline must show the print step began (a setup
        # error counts only when the timeline proves print was
        # reached; otherwise the arm sabotaged setup before TORA
        # ever tried to print and the condition is unexercised).
        tl = getattr(err, "step_timeline", None) if err is not None \
            else None
        rec["step_timeline"] = tl
        if err is not None and not _timeline_reached(tl, "print"):
            problems.append(
                f"c2-{tag} no print-step evidence in the timeline "
                f"(steps seen: {sorted({e.get('step') for e in (tl or [])})}); "
                "the intended print failure was never reached")
        subs.append(rec)
        return rec

    # (a) read-only output path: stale file TORA cannot delete.
    def setup_a(wd):
        p = os.path.join(wd, "tora-out.txt")
        with open(p, "w", encoding="ascii") as f:
            f.write("STALE-A")
        os.chmod(p, 0o444)
        ctx.log("c2-a: tora-out.txt set read-only")
    sub("a-readonly", setup_a, "tora-out.txt read-only before solve")
    try:
        os.chmod(os.path.join(ctx.workdir("c2-a-readonly"),
                              "tora-out.txt"), 0o666)
    except Exception:
        pass

    # (b) output file locked by another process (held open here).
    held = []

    def setup_b(wd):
        p = os.path.join(wd, "tora-out.txt")
        with open(p, "w", encoding="ascii") as f:
            f.write("STALE-B")
        held.append(open(p, "r+b"))
        ctx.log("c2-b: tora-out.txt held open (locked)")
    try:
        sub("b-locked", setup_b, "tora-out.txt held open by probe")
    finally:
        for h in held:
            try:
                h.close()
            except Exception:
                pass

    # (c) spooler stopped during the solve: warm the printer up
    # first (setup succeeds while the spooler runs), then stop it.
    def setup_c(wd):
        import tora_driver as dmod  # noqa: PLC0415
        drv0 = dmod.ToraDriver(tora_path=ctx.tora_path, workdir=wd)
        txt = os.path.join(wd, "tora-out.txt")
        # Flight key is (printer name, txt path) since the per-call
        # printer change (case 9): the default printer here.
        flight = dmod._PRINTER_SETUP_FLIGHTS.get(
            (dmod.PRINT_PRINTER_NAME, txt), {})
        ev0 = flight.get("event")
        ok = ev0.wait(timeout=30) if ev0 is not None else False
        ctx.log(f"c2-c: printer warmup event={ok} "
                f"detail={flight.get('detail')}")
        rc, out = _spooler("Stop")
        ctx.log(f"c2-c: Stop-Service spooler rc={rc} out={out!r}")
    try:
        sub("c-spooler", setup_c, "spooler stopped after printer "
            "warmup, before solve")
    finally:
        rc, out = _spooler("Start")
        ctx.log(f"c2-c: Start-Service spooler rc={rc} out={out!r}")

    # (d) output directory deleted mid-solve: start the solve in a
    # thread, delete the workdir once tora.exe is up + 8 s (the
    # print step runs near the end of a ~15-20 s solve).
    wd_d = ctx.workdir("c2-d-deleted")
    path_d = os.path.abspath(os.path.join(ctx.outdir, "c2-d.txt"))
    write_problem(lp_a(), path_d)
    deleted = {"at": None, "leftover": None, "tora_seen": False}
    holder = {}

    def run_d():
        try:
            holder["parsed"] = ts.solve_silent(
                path_d, module=MODULE_LP, solve_mode="lp",
                tora_path=ctx.tora_path, workdir=wd_d, strategy="e3",
                user_hwnd=ctx.user_hwnd, log=ctx.log,
                fallback_visible=False)
            holder["err"] = None
        except Exception as e:  # noqa: BLE001
            holder["parsed"], holder["err"] = None, e
    th = threading.Thread(target=run_d, daemon=True)
    t0 = time.monotonic()
    th.start()
    for _ in range(120):
        if tasklist_pids("tora.exe"):
            deleted["tora_seen"] = True
            break
        time.sleep(0.5)
    time.sleep(8)
    for _ in range(6):
        try:
            shutil.rmtree(wd_d, ignore_errors=True)
            if not os.path.exists(wd_d):
                break
        except Exception:
            pass
        time.sleep(0.5)
    deleted["at"] = round(time.monotonic() - t0, 2)
    deleted["leftover"] = os.path.exists(wd_d)
    ctx.log(f"c2-d: workdir deleted at {deleted['at']}s, "
            f"leftover={deleted['leftover']}")
    th.join(timeout=240)
    dt = round(time.monotonic() - t0, 2)
    err_d = holder.get("err")
    parsed_d = holder.get("parsed")
    ev_d = evidence(parsed_d) if parsed_d else fail_evidence(err_d)
    ev_d["wall_s"] = dt
    rec_d = {"sub": "d-deleted", "setup": "output dir deleted "
             "mid-solve (tora up + 8 s)", "expected": "structured "
             "error within timeout, no fallback, no numbers",
             "got_z": parsed_d.get("objective_value") if parsed_d
             else None,
             "got_status": ("print error: " + _err_essence(err_d)
                            if err_d is not None and
                            ("'print'" in repr(err_d) or
                             "setup-file-printer" in repr(err_d))
                            else _err_essence(err_d)),
             "error": repr(err_d) if err_d else None,
             "time_to_error_s": dt, "delete": deleted,
             "thread_alive_after_join": th.is_alive(),
             "evidence": ev_d}
    ctx.log(f"c2 d: error={rec_d['error']} {dt}s alive={th.is_alive()}")
    if th.is_alive():
        problems.append("c2-d solve thread still alive after 240 s "
                        "(hang past timeout without structured error)")
    if parsed_d is not None:
        problems.append(f"c2-d returned numbers: z={rec_d['got_z']}")
    if err_d is None and not th.is_alive():
        problems.append("c2-d raised no error")
    if ev_d.get("fallback") is not None:
        problems.append(f"c2-d fallback={ev_d['fallback']!r}")
    # P3 fix (vacuous pass): same print-error requirement as (a-c).
    if err_d is not None and "'print'" not in repr(err_d) \
            and "setup-file-printer" not in repr(err_d):
        problems.append(
            f"c2-d error is not a print error: {err_d!r} "
            "(the intended print failure was never reached)")
    # Gap (h): same print-step timeline evidence as (a-c).
    tl_d = getattr(err_d, "step_timeline", None) \
        if err_d is not None else None
    rec_d["step_timeline"] = tl_d
    if err_d is not None and not _timeline_reached(tl_d, "print"):
        problems.append(
            "c2-d no print-step evidence in the timeline "
            f"(steps seen: {sorted({e.get('step') for e in (tl_d or [])})}); "
            "the intended print failure was never reached")
    subs.append(rec_d)
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 2, "expected": "4 sub-runs, each a structured "
            "print error within timeout, no fallback",
            "got": {"sub_runs": subs}, "pass": not problems,
            "problems": problems, "orphans": orph}


# ---------------------------------------------------------------- case 3
def case3(ctx):
    """Error dialogs via the silent path. Expect an infeasible /
    unbounded / error status + TORA's message text, read from the
    #32770 dialog on the hidden desktop then dismissed. Fail on
    hang/timeout, fallback, or reported success."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    # Unstable queue: QueuingProblem.validate() refuses lambda>=mu
    # with infinite limits by design (fail fast) -- build the file
    # with the writer's exact format, bypassing only that check.
    qp = QueuingProblem(title="Unstable queue",
                        scenarios=[[4.0, 3.0, 1, "infinity",
                                    "infinity"]])
    qp.validate = lambda: []
    subcases = [
        ("infeasible", lp_infeasible(), MODULE_LP, "lp",
         "status infeasible + TORA message text"),
        ("unbounded", lp_unbounded(), MODULE_LP, "lp",
         "status unbounded + TORA message text"),
        ("unstable-queue", qp, MODULE_QUEUING, "queuing",
         "error status + TORA message text (M/M/1 lam=4 mu=3)"),
    ]
    subs, problems = [], []
    for tag, prob, module, mode, expect in subcases:
        wd = ctx.workdir(f"c3-{tag}")
        path = os.path.abspath(os.path.join(ctx.outdir, f"c3-{tag}.txt"))
        write_problem(prob, path)
        t0 = time.monotonic()
        try:
            parsed = ts.solve_silent(
                path, module=module, solve_mode=mode,
                tora_path=ctx.tora_path, workdir=wd, strategy="e3",
                user_hwnd=ctx.user_hwnd, log=ctx.log,
                fallback_visible=False)
            err = None
        except Exception as e:  # noqa: BLE001
            parsed, err = None, e
        dt = round(time.monotonic() - t0, 2)
        ev = evidence(parsed) if parsed else fail_evidence(err)
        ev["wall_s"] = dt
        raw = read_print(wd, ctx.outdir, f"c3-{tag}")
        status = parsed.get("status") if parsed else None
        rec = {"sub": tag, "expected": expect,
               "got_status": status,
               "got_z": parsed.get("objective_value") if parsed else None,
               "error": repr(err) if err else None,
               "time_s": dt, "evidence": ev,
               "print_excerpt": raw[:600]}
        ctx.log(f"c3 {tag}: status={status} error={rec['error']} {dt}s")
        if parsed is not None and status == "optimal":
            problems.append(f"c3-{tag} reported SUCCESS (optimal)")
        if parsed is not None and status not in (
                "infeasible", "unbounded", "error", "optimal"):
            problems.append(f"c3-{tag} unexpected status {status!r}")
        if err is None and parsed is None:
            problems.append(f"c3-{tag} neither result nor error")
        if dt > 300:
            problems.append(f"c3-{tag} took {dt}s (>300 s)")
        if ev.get("fallback") is not None:
            problems.append(f"c3-{tag} fallback={ev['fallback']!r}")
        # P3 fix (vacuous pass, run 46933926765): ANY structured
        # error used to count — every sub-run died at Option2 and
        # "passed". The intended condition must actually be
        # observed: the parsed status is the expected one AND
        # TORA's message text was read from the print file. A
        # blind-step failure (Option2/elect/launch/...) never
        # reaches the condition. Battery v5r3: TORA reports the
        # unstable queue ONLY via its "Queue Data Error"
        # validation dialog (no print file, no status) -- the
        # surfaced dialog text IS TORA's verdict, so a TORA-side
        # refusal dialog counts as the intended condition for
        # unstable-queue (the P3 comment's "next round's finding"
        # is this one).
        expected_status = {"infeasible": {"infeasible"},
                           "unbounded": {"unbounded"},
                           "unstable-queue": {"error"}}[tag]
        dialog_verdict = (
            err is not None
            and "TORA error dialog: Queue Data Error" in repr(err))
        if dialog_verdict:
            rec["got_status"] = "error (TORA dialog)"
        elif rec["got_status"] is None:
            # Opus #11 §B-3: a sub-run that raised must still
            # carry a readable outcome, never None.
            rec["got_status"] = "error: " + _err_essence(err)
        if not ((parsed is not None and status in expected_status
                 and raw) or dialog_verdict):
            problems.append(
                f"c3-{tag} did not reach the intended condition "
                f"(got_status={status!r}, print_excerpt_len="
                f"{len(raw)}, error={rec['error']!r})")
        subs.append(rec)

    # Malformed input file (garbage CRLF text) and nonexistent path.
    wd_m = ctx.workdir("c3-malformed")
    bad_path = os.path.abspath(os.path.join(ctx.outdir, "c3-bad.txt"))
    write_crlf(bad_path, ["this is not a TORA file", "garbage 123",
                          "\"unclosed"])
    t0 = time.monotonic()
    try:
        parsed = ts.solve_silent(
            bad_path, module=MODULE_LP, solve_mode="lp",
            tora_path=ctx.tora_path, workdir=wd_m, strategy="e3",
            user_hwnd=ctx.user_hwnd, log=ctx.log,
            fallback_visible=False)
        err = None
    except Exception as e:  # noqa: BLE001
        parsed, err = None, e
    dt = round(time.monotonic() - t0, 2)
    ev = evidence(parsed) if parsed else fail_evidence(err)
    ev["wall_s"] = dt
    raw_m = read_print(wd_m, ctx.outdir, "c3-malformed")
    rec = {"sub": "malformed", "expected": "structured error, no "
           "success, no hang", "got_status":
           parsed.get("status") if parsed else
           "error: " + _err_essence(err),
           "error": repr(err) if err else None, "time_s": dt,
           "evidence": ev, "print_excerpt": raw_m[:600]}
    ctx.log(f"c3 malformed: status={rec['got_status']} "
            f"error={rec['error']} {dt}s")
    if parsed is not None and parsed.get("status") == "optimal":
        problems.append("c3-malformed reported SUCCESS (optimal)")
    if err is None and parsed is None:
        problems.append("c3-malformed neither result nor error")
    # P3 fix (vacuous pass): an early blind-step failure
    # (Option2/elect/launch/...) is not a malformed-file error —
    # the garbage file was never committed to TORA. Require TORA-
    # side evidence: dialog text, a printout, or a parse error.
    if err is not None and any(
            m in repr(err) for m in
            ("'launch'", "'splash'", "'elect'", "'option2'",
             "'dialog-open'", "worker exited", "worker timed out")):
        problems.append(
            "c3-malformed failed at an early blind step, the "
            f"garbage file never reached TORA: {err!r}")
    elif err is not None and not raw_m \
            and "'hidden-dialog'" not in repr(err) \
            and "TORA error dialog" not in repr(err) \
            and "parse" not in repr(err).lower():
        problems.append(
            "c3-malformed error carries no TORA-side evidence "
            f"(no printout, no dialog, no parse error): {err!r}")
    subs.append(rec)

    ghost = os.path.abspath(os.path.join(ctx.outdir, "c3-ghost.txt"))
    t0 = time.monotonic()
    try:
        parsed = ts.solve_silent(
            ghost, module=MODULE_LP, solve_mode="lp",
            tora_path=ctx.tora_path,
            workdir=ctx.workdir("c3-ghost"), strategy="e3",
            user_hwnd=ctx.user_hwnd, log=ctx.log,
            fallback_visible=False)
        err = None
    except Exception as e:  # noqa: BLE001
        parsed, err = None, e
    dt = round(time.monotonic() - t0, 2)
    rec = {"sub": "nonexistent-path", "expected": "structured "
           "FileNotFoundError fast, no launch, no fallback",
           "got_status": parsed.get("status") if parsed else
           "error: " + _err_essence(err),
           "error": repr(err) if err else None, "time_s": dt}
    ctx.log(f"c3 ghost: error={rec['error']} {dt}s")
    if err is None:
        problems.append("c3-nonexistent-path raised no error")
    elif "FileNotFoundError" not in repr(err) \
            and "not found" not in repr(err).lower():
        problems.append(f"c3-nonexistent-path wrong error: {err!r}")
    subs.append(rec)
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 3, "expected": "infeasible / unbounded / error "
            "status + TORA message text; malformed + nonexistent -> "
            "structured error; never hang / fallback / success",
            "got": {"sub_runs": subs}, "pass": not problems,
            "problems": problems, "orphans": orph}

# ------------------------------------------------------- win32 input
class _KbdInput(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_uint), ("time", ctypes.c_uint),
                ("dwExtraInfo", ctypes.c_void_p)]


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_uint), ("dwFlags", ctypes.c_uint),
                ("time", ctypes.c_uint),
                ("dwExtraInfo", ctypes.c_void_p)]


class _Input(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KbdInput), ("mi", _MouseInput)]

    _fields_ = [("type", ctypes.c_uint), ("u", _U)]


def send_text(text, interval=0.01, stop=None):
    """Type text into the foreground window via SendInput
    (KEYEVENTF_UNICODE), one char per `interval` seconds."""
    user32 = ctypes.windll.user32
    for ch in text:
        if stop is not None and stop.is_set():
            return
        for flags in (0x4, 0x4 | 0x2):  # down, up
            inp = _Input()
            inp.type = 1
            inp.u.ki.wVk = 0
            inp.u.ki.wScan = ord(ch)
            inp.u.ki.dwFlags = flags
            user32.SendInput(1, ctypes.byref(inp),
                             ctypes.sizeof(inp))
        time.sleep(interval)


def send_key(vk, modifiers=()):
    user32 = ctypes.windll.user32

    def one(v, flags):
        inp = _Input()
        inp.type = 1
        inp.u.ki.wVk = v
        inp.u.ki.dwFlags = flags
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))

    for m in modifiers:
        one(m, 0)
    one(vk, 0)
    one(vk, 0x2)
    for m in reversed(modifiers):
        one(m, 0x2)


def click_at(x, y):
    """Real mouse click at screen coords (absolute SendInput)."""
    user32 = ctypes.windll.user32
    sx = user32.GetSystemMetrics(0)
    sy = user32.GetSystemMetrics(1)
    ax = int(x * 65535 / max(sx - 1, 1))
    ay = int(y * 65535 / max(sy - 1, 1))
    for flags in (0x8000 | 0x1 | 0x2, 0x8000 | 0x1 | 0x4):
        inp = _Input()
        inp.type = 0
        inp.u.mi.dx, inp.u.mi.dy = ax, ay
        inp.u.mi.dwFlags = flags
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
    time.sleep(0.2)


def fg_snapshot(w32):
    """(pid, class, title) of the current foreground window."""
    user32 = w32["user32"]
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, "", ""
    pid = ts._w32_pid(user32, hwnd)
    return pid, ts._w32_class(user32, hwnd), ts._w32_text(user32, hwnd)


def notepad_text(notepad_hwnd):
    """Exact text of Notepad's Edit control via WM_GETTEXT."""
    user32 = ctypes.windll.user32
    edit = user32.FindWindowExW(notepad_hwnd, 0, "Edit", None)
    if not edit:
        return None
    buf = ctypes.create_unicode_buffer(10000)
    n = user32.SendMessageW(edit, 0x000D, 10000, buf)
    return buf.value[:n] if n else ""


def _find_window_by_class(w32, class_name, title_re=None):
    """(hwnd, pid) of the first top-level window with the given
    class, ANY pid. Gap (g): Explorer context menus live in the
    SHELL process (v3: pid 3800), not the spawned explorer.exe
    (pid 6844) — the bridge deliberately has no unfiltered
    enumeration (H12), so the probe enumerates here with raw
    EnumWindows. Returns (None, None) when absent."""
    import ctypes
    import re
    user32 = w32["user32"]
    pat = re.compile(title_re) if title_re else None
    found = []

    @ts._WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        try:
            cls = ts._w32_class(user32, hwnd)
            if cls != class_name:
                return True
            title = ts._w32_text(user32, hwnd)
            if pat is not None and not pat.search(title):
                return True
            found.append((hwnd, ts._w32_pid(user32, hwnd)))
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, None)
    return found[0] if found else (None, None)


def _find_context_menu(w32, owner_pid=None):
    """(hwnd, pid) of an open context menu, ANY pid. On Win11 the
    Explorer context menu is a XAML popup -- class
    Microsoft.UI.Content.PopupWindowSiteBridge, title "PopupHost"
    -- NOT the classic #32768 (diag-menu v5r3: SetForegroundWindow
    alone never opened it; a real mouse click inside Explorer
    first, then Shift+F10, opened TWO PopupHost windows owned by
    the Explorer pid; #32768 still opens in Notepad). Returns the
    owner_pid match first when owner_pid is given, else the first
    candidate of either class."""
    import ctypes
    user32 = w32["user32"]
    found = []

    @ts._WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        try:
            cls = ts._w32_class(user32, hwnd)
            if cls == "#32768":
                found.append((hwnd, ts._w32_pid(user32, hwnd)))
            elif cls == "Microsoft.UI.Content.PopupWindowSiteBridge":
                if ts._w32_text(user32, hwnd) == "PopupHost":
                    found.append((hwnd, ts._w32_pid(user32, hwnd)))
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, None)
    if owner_pid is not None:
        for f in found:
            if f[1] == owner_pid:
                return f
    return found[0] if found else (None, None)


# ---------------------------------------------------------------- case 4
def case4(ctx):
    """SYNTHETIC active user on the runner. Helper types 3000 known
    chars into Notepad via SendInput every 10 ms and clicks inside
    it; mid-solve an Explorer context menu is opened and left open.
    Expect: Notepad text exactly equal, menu still open with no
    item activated, every foreground event Notepad or Explorer, all
    answers correct. The REAL-person version is LAPTOP-ONLY."""
    before = orphan_snapshot()
    w32 = ts._win32()
    user32 = w32["user32"]
    np_hwnd, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = np_hwnd, notepad
    typed = ("Ab3#xQ " * 429)[:3000]  # exactly 3000 chars, known
    assert len(typed) == 3000

    # Foreground recorder: 50 ms poll + WinEvent hook, raw events
    # classified AFTER the run (TORA pids are only known then).
    fg_samples, fg_events = [], []

    def poll_fg(stop):
        while not stop.is_set():
            pid, cls, title = fg_snapshot(w32)
            fg_samples.append({"t": round(time.monotonic(), 3),
                               "pid": pid, "class": cls,
                               "title": title[:60]})
            time.sleep(0.05)

    det = ts.WinEventStealDetector(w32)
    det.set_pids(set())
    det.start()
    stop_poll = threading.Event()
    poller = threading.Thread(target=poll_fg, args=(stop_poll,),
                              daemon=True)
    poller.start()

    # Baseline: the same solves idle, for per-step comparison.
    base = []
    for tag, prob in (("base-A", lp_a()), ("base-B", lp_b())):
        parsed, ev, _raw, err = ctx.solve(
            prob, f"c4-{tag}", MODULE_LP, "lp")
        base.append({"tag": tag, "z":
                     parsed.get("objective_value") if parsed else None,
                     "error": repr(err) if err else None,
                     "evidence": ev})
    # Click inside Notepad (caret placement), then type while
    # solves 1-2 run; the context menu opens mid-solve-3, after
    # typing is done (a modal menu open would swallow keystrokes,
    # so the two phases overlap different solves -- both phases
    # are inside a solve window, which is what Opus measures).
    # NOTE (P3 fix): GetWindowRect MUST use the module's own RECT
    # class (w32["RECT"]) — ctypes.wintypes.RECT is a different
    # class and the declared argtypes reject it (ArgumentError:
    # expected LP_RECT, got pointer to RECT; run 46933930298).
    rect = ts._w32_rect(user32, w32["RECT"], np_hwnd)
    if not rect:
        raise RuntimeError("case4: no Notepad rect for the click")
    cx = (rect[0] + rect[2]) // 2
    cy = (rect[1] + rect[3]) // 2
    click_at(cx, cy)
    stop_typing = threading.Event()
    typer = threading.Thread(target=send_text,
                             args=(typed, 0.01, stop_typing),
                             daemon=True)
    typer.start()
    active = []
    for tag, prob, z in (("act-A", lp_a(), 36.0),
                         ("act-B", lp_b(), 26.0)):
        parsed, ev, _raw, err = ctx.solve(
            prob, f"c4-{tag}", MODULE_LP, "lp")
        active.append({"tag": tag, "z":
                       parsed.get("objective_value") if parsed else None,
                       "expected_z": z,
                       "error": repr(err) if err else None,
                       "evidence": ev})
    typer.join(timeout=60)
    typing_done = not typer.is_alive()
    got_text = notepad_text(np_hwnd)
    text_exact = got_text == typed

    # Mid-solve-3: open Explorer, Shift+F10 context menu, leave open.
    # Gap (g): the Explorer WINDOW lives in the shell process, not
    # the spawned explorer.exe — find it by class (any pid) and
    # take the window's OWN pid as the allowed Explorer pid. The
    # spawned pid is recorded separately for the record.
    explorer = subprocess.Popen(["explorer.exe", ctx.outdir])
    exp_hwnd, exp_pid = None, None
    for _ in range(50):
        time.sleep(0.1)
        exp_hwnd, exp_pid = _find_window_by_class(
            w32, "CabinetWClass")
        if exp_hwnd:
            break
    menu_open_before = False
    menu_pid = None
    holder = {}

    def run_solve3():
        try:
            holder["parsed"], holder["ev"], _r, holder["err"] = \
                ctx.solve(lp_a(), "c4-act-A3", MODULE_LP, "lp")
        except Exception as e:  # noqa: BLE001
            holder["parsed"], holder["err"] = None, e
            holder["ev"] = fail_evidence(e)
    th3 = threading.Thread(target=run_solve3, daemon=True)
    th3.start()
    time.sleep(5)  # mid-solve
    if exp_hwnd:
        # Diag-menu v5r3: SetForegroundWindow alone does NOT open
        # the Win11 Explorer menu -- a real mouse click INSIDE the
        # Explorer window is required first (the click gives the
        # shell focus/selection; Shift+F10 then opens the XAML
        # PopupHost menu). Detect by PopupWindowSiteBridge/PopupHost
        # OR classic #32768.
        user32.SetForegroundWindow(exp_hwnd)
        time.sleep(0.5)
        try:
            r = ts._w32_rect(user32, w32["RECT"], exp_hwnd)
            click_at((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)
        except Exception:
            pass
        time.sleep(0.5)
        send_key(0x79, modifiers=(0x10,))  # Shift+F10
        time.sleep(1.0)
        menu_hwnd, menu_pid = _find_context_menu(w32, exp_pid)
        menu_open_before = menu_hwnd is not None
    th3.join(timeout=240)
    menu_hwnd_after, menu_pid_after = _find_context_menu(w32, exp_pid)
    menu_still_open = menu_hwnd_after is not None
    solve3 = {"tag": "act-A3", "z":
              holder.get("parsed", {}).get("objective_value")
              if holder.get("parsed") else None,
              "expected_z": 36.0,
              "error": repr(holder["err"]) if holder.get("err") else None,
              "evidence": holder.get("ev", {})}
    active.append(solve3)
    stop_poll.set()
    poller.join(timeout=5)
    winev = det.stop()
    raw_events = list(getattr(det, "raw_events", []))

    # Classify foreground evidence post-hoc. TORA's window class is
    # ThunderRT6FormDC; the allowed foreground owners are Notepad
    # and Explorer (incl. its #32768 menu). NULL fg is recorded
    # separately (Opus hole 1: transitions can yield NULL).
    # Gap (g): exp_pid is the SHELL pid that owns the Explorer
    # window (found by class above), NOT explorer.pid (the spawned
    # process, which hands off to the shell and exits) — v3
    # classified the shell's 553 samples as foreign for exactly
    # this reason.
    np_pid = notepad.pid
    bad_samples = [s for s in fg_samples
                   if s["pid"] not in (None, np_pid, exp_pid)
                   or s["class"] == "ThunderRT6FormDC"]
    bad_events = [e for e in raw_events
                  if e.get("fg_class") == "ThunderRT6FormDC"]
    null_samples = [s for s in fg_samples if s["pid"] is None]
    fg_pids_seen = sorted({s["pid"] for s in fg_samples
                           if s["pid"] is not None})
    problems = []
    if not typing_done:
        problems.append("typing thread did not finish in 60 s")
    if not text_exact:
        got_n = len(got_text or "")
        # Locate the first difference for the record.
        first_diff = next(
            (i for i in range(min(got_n, 3000))
             if (got_text or "")[i] != typed[i]), None)
        problems.append(f"Notepad text mismatch: got {got_n} chars, "
                        f"first diff at {first_diff}")
    if not menu_open_before:
        problems.append("Explorer context menu did not open mid-solve")
    if not menu_still_open:
        problems.append("Explorer context menu NOT still open at end "
                        "(an item may have been activated)")
    if bad_samples:
        problems.append(f"{len(bad_samples)} poll samples with "
                        f"foreign foreground (first: "
                        f"{bad_samples[0]})")
    if bad_events:
        problems.append(f"{len(bad_events)} WinEvent foreground "
                        f"events from TORA (first: {bad_events[0]})")
    for r in base + active:
        if r.get("error"):
            problems.append(f"{r['tag']} raised {r['error']}")
        elif r.get("z") is not None and r.get("expected_z") is not None \
                and abs(r["z"] - r["expected_z"]) > 0.01:
            problems.append(f"{r['tag']} z={r['z']}, "
                            f"expected {r['expected_z']}")
        ev = r.get("evidence", {})
        if isinstance(ev, dict):
            # act-A3 deliberately foregrounds Explorer mid-solve
            # (the synthetic user opens a context menu there), so
            # the solve's own sampler counts that as a steal
            # (user_hwnd=Notepad, flash ~ whole solve). The
            # case-level classifier above (bad_samples /
            # bad_events, Explorer allowed) is the authoritative
            # judge for solve 3 -- it spans the whole case and
            # would catch a real TORA flash (ThunderRT6FormDC
            # class or a foreign pid). Do not double-count the
            # deliberate switch as a TORA steal here.
            if r["tag"] != "act-A3":
                problems += [f"{r['tag']}: {p}"
                             for p in check_no_steal(ev)]
    # Per-step active-vs-idle comparison (same problems).
    step_cmp = {}
    for b, a in zip(base, active[:2]):
        bs = (b.get("evidence") or {}).get("per_step_s", {})
        ast = (a.get("evidence") or {}).get("per_step_s", {})
        step_cmp[b["tag"]] = {
            k: {"idle_s": bs.get(k), "active_s": ast.get(k)}
            for k in sorted(set(bs) | set(ast))}
    try:
        explorer.terminate()
    except Exception:
        pass
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 4, "expected": "Notepad text exactly the 3000 "
            "typed chars; Explorer context menu still open, no item "
            "activated; every foreground event Notepad or Explorer; "
            "all answers correct",
            "got": {"typed_chars": 3000, "typing_done": typing_done,
                    "text_exact": text_exact,
                    "notepad_chars": len(got_text or ""),
                    "menu_open_mid_solve": menu_open_before,
                    "menu_still_open": menu_still_open,
                    "fg_pids_seen": fg_pids_seen,
                    "notepad_pid": np_pid, "explorer_pid": exp_pid,
                    "explorer_spawn_pid": explorer.pid,
                    "menu_pid": menu_pid,
                    "poll_samples": len(fg_samples),
                    "bad_poll_samples": len(bad_samples),
                    "winevent_events": len(raw_events),
                    "bad_winevent_events": len(bad_events),
                    "null_fg_samples": len(null_samples),
                    "winevent_summary": winev,
                    "baseline_idle": base, "active": active,
                    "per_step_idle_vs_active": step_cmp},
            "pass": not problems, "problems": problems,
            "orphans": orph,
            "laptop_only": {"real_person_version":
                            "NOT run: needs a real person typing, "
                            "using the mouse, Alt+Tab, with a context "
                            "menu open, on a real laptop -- a cloud "
                            "runner cannot do it (Opus Q2 laptop-only "
                            "list). This case is the SYNTHETIC "
                            "runner version only."}}


# ---------------------------------------------------------------- case 5
def case5(ctx):
    """Fallback contamination. A test hook stops the blind TORA just
    before print (Write to Printer never clicked), past the blind
    failure. Expect: blind tree killed BEFORE the visible run
    starts, visible run writes to a DIFFERENT path, result labeled
    silent=false with blind_error filled, correct answer. Fail if
    blind TORA is still alive after the retry starts, or the result
    file came from the blind run. The visible part MUST record
    steals > 0 (positive control for the visible path)."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    w32 = ts._win32()
    # e2 runs the blind flow IN THIS PROCESS, so a monkeypatched
    # hook can stop it just before print. (e3's worker is a
    # separate process; a hook there would be a bridge change.)
    hook = {"fired_at": None, "blind_tora_pid": None,
            "blind_dead_at": None}
    orig_click = ts.SilentToraDriver._print_click_retry
    watcher_holder = {"thread": None}

    def watch_death():
        pid = hook["blind_tora_pid"]
        if not pid:
            return
        while hook["blind_dead_at"] is None:
            if pid not in tasklist_pids("tora.exe"):
                hook["blind_dead_at"] = time.monotonic()
                hook["blind_dead_via"] = "tasklist"
                return
            time.sleep(0.25)

    def hooked_click(self, attempts=3, pause=0.5):
        hook["fired_at"] = time.monotonic()
        hook["blind_tora_pid"] = self.proc.pid if self.proc else None
        ctx.log("c5 hook: blind TORA stopped just before print, "
                f"tora pid={hook['blind_tora_pid']}")
        # Battery v5: the death watcher MUST start here, while the
        # solve is still running. Starting it after solve_silent
        # returns (v3/v5 code) records blind_dead_at at the first
        # post-solve poll -- always AFTER the visible launch -- so
        # the timestamp comparison fails even when the bridge killed
        # the blind tree before the retry (kill verified true).
        if watcher_holder["thread"] is None:
            watcher_holder["thread"] = threading.Thread(
                target=watch_death, daemon=True)
            watcher_holder["thread"].start()
        return False  # BM_CLICK never happens -> blind fails at print

    # Probe-side foreground watch for the whole call: poll + hook,
    # classified post-hoc by window class (ThunderRT6FormDC = TORA).
    fg_samples, stop_poll = [], threading.Event()

    def poll_fg():
        while not stop_poll.is_set():
            pid, cls, title = fg_snapshot(w32)
            fg_samples.append({"t": time.monotonic(), "pid": pid,
                               "class": cls})
            time.sleep(0.05)

    det = ts.WinEventStealDetector(w32)
    det.set_pids(set())
    det.start()
    poller = threading.Thread(target=poll_fg, daemon=True)
    poller.start()
    # Gap (f): the blind flow may fail BEFORE print (dialog-open
    # flake) so the hook never fires — retry the blind solve up to
    # 3 times until the hook fires. The watcher starts only after
    # a firing attempt, so it watches the right pid.
    hook["blind_dead_via"] = None
    death = {"at": None}

    wd = ctx.workdir("c5")
    path = os.path.abspath(os.path.join(ctx.outdir, "c5-A.txt"))
    write_problem(lp_a(), path)
    visible_launch_at = {"at": None}
    orig_log = ctx.log

    def timed_log(*a):
        msg = " ".join(str(x) for x in a)
        if visible_launch_at["at"] is None and \
                "launching:" in msg and hook["fired_at"] is not None:
            visible_launch_at["at"] = time.monotonic()
        orig_log(*a)

    t0 = time.monotonic()
    ts.SilentToraDriver._print_click_retry = hooked_click
    parsed, err = None, None
    attempts = 0
    try:
        while attempts < 3:
            attempts += 1
            hook["fired_at"] = None
            hook["blind_tora_pid"] = None
            hook["blind_dead_at"] = None
            hook["blind_dead_via"] = None
            visible_launch_at["at"] = None
            try:
                parsed = ts.solve_silent(
                    path, module=MODULE_LP, solve_mode="lp",
                    tora_path=ctx.tora_path, workdir=wd, strategy="e2",
                    user_hwnd=ctx.user_hwnd, log=timed_log,
                    fallback_visible=True)
                err = None
            except Exception as e:  # noqa: BLE001
                parsed, err = None, e
            if hook["fired_at"] is not None:
                break
            ctx.log(f"c5 attempt {attempts}: hook did not fire "
                    f"(err={err!r}); retrying blind")
    finally:
        ts.SilentToraDriver._print_click_retry = orig_click
    dt = round(time.monotonic() - t0, 2)
    stop_poll.set()
    poller.join(timeout=5)
    winev = det.stop()
    if hook["blind_tora_pid"]:
        # Watcher started by the hook (concurrent with the solve);
        # join it here. Fallback: start one now if the hook never
        # started it -- blind_dead_at then means "first observed
        # dead after the solve" and the timestamp comparison below
        # is skipped via the bridge-kill-report path.
        watcher = watcher_holder["thread"]
        if watcher is None:
            watcher = threading.Thread(target=watch_death, daemon=True)
            watcher.start()
        watcher.join(timeout=10)
    ev = evidence(parsed) if parsed else fail_evidence(err)
    ev["wall_s"] = dt
    # Gap (f): if the tasklist poll never observed the death,
    # fall back to the bridge's own kill report (per-pid verified
    # + image check, with taskkill detail). _kill_blind_tree runs
    # inside solve() BEFORE the visible retry starts, so a
    # verified report proves the ordering by construction.
    if hook["blind_dead_at"] is None and hook["blind_tora_pid"]:
        kr = ev.get("blind_tree_kill") or {}
        if kr.get("verified") and hook["blind_tora_pid"] in (
                kr.get("pids") or []):
            # No timestamp: the kill report carries none, and the
            # solve-end wall time is not a monotonic timestamp.
            # The ordering is proven by construction (see above),
            # so the check below skips the timestamp comparison
            # for this path.
            hook["blind_dead_via"] = (
                "bridge-kill-report (verified; kill runs before the "
                "visible retry by construction in solve())")
            ctx.log(f"c5: death via bridge kill report: {kr}")
    raw = read_print(wd, ctx.outdir, "c5-A")
    vis_txt = os.path.join(wd, "attempt-visible", "tora-out.txt")
    blind_txt = os.path.join(wd, "tora-out.txt")
    got_z = parsed.get("objective_value") if parsed else None
    tora_fg_samples = [s for s in fg_samples
                       if s["class"] == "ThunderRT6FormDC"]
    tora_fg_events = [e for e in getattr(det, "raw_events", [])
                      if e.get("fg_class") == "ThunderRT6FormDC"]
    problems = []
    if not hook["fired_at"]:
        problems.append("test hook never fired (blind print was not "
                        "intercepted)")
    if err is not None:
        problems.append(f"visible fallback raised {err!r}")
    if got_z is None or abs(got_z - 36.0) > 0.01:
        problems.append(f"answer z={got_z}, expected 36.0")
    if parsed is not None:
        s = parsed.get("silent", {})
        if s.get("fallback") is None:
            problems.append("result NOT labeled silent=false "
                            "(fallback is None -- no retry happened?)")
        if not s.get("blind_error"):
            problems.append("blind_error empty (must name the blind "
                            "print failure)")
    else:
        problems.append("no parsed result at all")
    # Blind tree must be dead before the visible run starts.
    # Contamination is about the blind process being alive DURING
    # the visible run, not about a sub-second gap between the kill
    # and the death watcher's observation. The watcher polls
    # tasklist every 0.25 s, so blind_dead_at lags the real death
    # by up to one poll interval; the visible launch log fires
    # between polls. Battery v5r3: the kill was verified
    # (killed=true, verified=true) and the death was observed
    # 63 ms after the launch log -- measurement granularity, not
    # contamination. Fail only when the observed death lags the
    # launch by more than 1.0 s (4x the poll interval).
    if hook["blind_dead_at"] is None and not hook["blind_dead_via"]:
        problems.append("blind TORA pid never observed dead "
                        f"(pid={hook['blind_tora_pid']})")
    elif hook["blind_dead_at"] is not None and \
            visible_launch_at["at"] is not None:
        gap = hook["blind_dead_at"] - visible_launch_at["at"]
        if gap > 1.0:
            problems.append(
                f"blind TORA died at {hook['blind_dead_at']:.1f}, "
                f"{gap:.2f} s AFTER "
                f"visible launch at {visible_launch_at['at']:.1f}")
        elif gap > 0:
            ctx.log(f"c5 death observed {gap:.2f} s after launch "
                    f"log (within 1.0 s poll granularity)")
    # (bridge-kill-report path: no timestamp, ordering proven by
    # construction — the kill runs inside solve() before the
    # visible retry — so no timestamp comparison applies.)
    if not os.path.exists(vis_txt):
        problems.append("visible run wrote to no separate path "
                        "(attempt-visible/tora-out.txt missing)")
    if os.path.exists(blind_txt):
        problems.append("blind output file exists -- result may have "
                        "come from the blind run")
    # Positive control: the visible part MUST record steals > 0.
    if not tora_fg_samples and not tora_fg_events:
        problems.append("visible run recorded 0 steals (expected > 0 "
                        "-- the visible driver steals focus by "
                        "design; 0 here means the watch saw nothing)")
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 5, "expected": "blind tree killed before visible "
            "run; visible run on a different path; silent=false with "
            "blind_error; correct answer; visible steals > 0",
            "got": {"z": got_z, "hook_fired": hook["fired_at"] is not None,
                    "attempts": attempts,
                    "blind_tora_pid": hook["blind_tora_pid"],
                    "blind_dead_at": hook["blind_dead_at"],
                    "blind_dead_via": hook["blind_dead_via"],
                    "visible_launch_at": visible_launch_at["at"],
                    "blind_tree_kill": ev.get("blind_tree_kill"),
                    "fallback": ev.get("fallback"),
                    "blind_error": ev.get("blind_error"),
                    "visible_path_exists": os.path.exists(vis_txt),
                    "blind_path_exists": os.path.exists(blind_txt),
                    "visible_tora_fg_poll_samples": len(tora_fg_samples),
                    "visible_tora_fg_winevent_events":
                        len(tora_fg_events),
                    "total_s": dt, "evidence": ev},
            "pass": not problems, "problems": problems,
            "orphans": orph}


# ---------------------------------------------------------------- case 6
def case6(ctx):
    """Positive control of the steal detector: helper flashes its
    own window for 20 ms, 40 ms, 2 s, plus the visible driver. The
    WinEvent counter must catch all three; poll 50 ms will likely
    miss the 20 ms one. Fail if the hook misses any."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    w32 = ts._win32()
    # Probe-side watchers (independent of the CLI's own detector).
    fg_samples, stop_poll = [], threading.Event()

    def poll_fg():
        while not stop_poll.is_set():
            pid, cls, title = fg_snapshot(w32)
            fg_samples.append({"t": time.monotonic(), "pid": pid,
                               "class": cls})
            time.sleep(0.05)

    det = ts.WinEventStealDetector(w32)
    det.set_pids(set())
    det.start()
    poller = threading.Thread(target=poll_fg, daemon=True)
    poller.start()
    cli = subprocess.run(
        [sys.executable, os.path.join(HERE, "tora_silent.py"),
         "positive-control"],
        capture_output=True, text=True, timeout=120, cwd=HERE)
    cli_json = {}
    # Robust parse: the CLI prints log lines, then the JSON block.
    m = re.search(r"\{[\s\S]*\}", cli.stdout)
    if m:
        try:
            cli_json = json.loads(m.group(0))
        except Exception:
            pass
    # The CLI process is gone; its pid is not printed, so classify
    # probe-side events by window class (the CLI's own GUI flash
    # window, ToraFlashWindow — P3; the old console-window class
    # is kept as a fallback) and by timing: flashes happen during
    # the CLI run. The CLI's own detector is the primary evidence;
    # the probe-side hook is the independent check on the same
    # flashes.
    stop_poll.set()
    poller.join(timeout=5)
    winev = det.stop()
    flash_classes = {"ToraFlashWindow", "ConsoleWindowClass"}
    console_samples = [s for s in fg_samples
                       if s["class"] in flash_classes]
    console_events = [e for e in getattr(det, "raw_events", [])
                      if e.get("fg_class") in flash_classes]
    cli_passed = bool(cli_json.get("passed"))
    cli_caught = cli_json.get("caught", [])
    cli_performed = cli_json.get("performed", [])
    problems = []
    if cli.returncode != 0:
        problems.append(f"positive-control CLI exit "
                        f"{cli.returncode}: {cli.stdout[-800:]} "
                        f"{cli.stderr[-800:]}")
    if not cli_passed:
        problems.append(f"CLI detector did not pass: "
                        f"caught={cli_caught} "
                        f"performed={cli_performed}")
    if cli_performed and not all(cli_performed):
        problems.append(f"some flashes not performed: "
                        f"{cli_performed} (control invalid)")
    if not console_events:
        problems.append("probe-side WinEvent hook saw NO flash "
                        "foreground event during the CLI flashes")
    # Visible-driver arm: a visible solve must be caught by the
    # 50 ms poll (it steals focus for seconds by design).
    fg2, stop2 = [], threading.Event()

    def poll_fg2():
        while not stop2.is_set():
            pid, cls, title = fg_snapshot(w32)
            fg2.append({"t": time.monotonic(), "pid": pid, "class": cls})
            time.sleep(0.05)

    poller2 = threading.Thread(target=poll_fg2, daemon=True)
    poller2.start()
    import tora_driver as dmod  # noqa: PLC0415
    wd_v = ctx.workdir("c6-visible")
    path_v = os.path.abspath(os.path.join(ctx.outdir, "c6-A.txt"))
    write_problem(lp_a(), path_v)
    t0 = time.monotonic()
    try:
        drv = dmod.ToraDriver(tora_path=ctx.tora_path, workdir=wd_v)
        solved = drv.solve_lp_file(path_v, module=MODULE_LP,
                                   solve_mode="lp", validate=True)
        err_v = None
    except Exception as e:  # noqa: BLE001
        solved, err_v = None, e
    finally:
        try:
            drv.close()
        except Exception:
            pass
    dt_v = round(time.monotonic() - t0, 2)
    stop2.set()
    poller2.join(timeout=5)
    vis_fg = [s for s in fg2 if s["class"] == "ThunderRT6FormDC"]
    z_v = solved.get("objective_value") if solved else None
    if err_v is not None:
        problems.append(f"visible driver raised {err_v!r}")
    elif z_v is None or abs(z_v - 36.0) > 0.01:
        problems.append(f"visible driver z={z_v}, expected 36.0")
    if not vis_fg:
        problems.append("50 ms poll saw NO TORA foreground during the "
                        "visible solve (expected many -- visible "
                        "steals focus by design)")
    # Blind arm (control): same solve silently, poll must see 0.
    fg3, stop3 = [], threading.Event()

    def poll_fg3():
        while not stop3.is_set():
            pid, cls, title = fg_snapshot(w32)
            fg3.append({"t": time.monotonic(), "pid": pid, "class": cls})
            time.sleep(0.05)

    poller3 = threading.Thread(target=poll_fg3, daemon=True)
    poller3.start()
    parsed_b, ev_b, _r, err_b = ctx.solve(lp_a(), "c6-blind-A",
                                          MODULE_LP, "lp")
    stop3.set()
    poller3.join(timeout=5)
    blind_fg = [s for s in fg3 if s["class"] == "ThunderRT6FormDC"]
    if err_b is not None:
        problems.append(f"blind control solve raised {err_b!r}")
    elif parsed_b.get("objective_value") is None or \
            abs(parsed_b["objective_value"] - 36.0) > 0.01:
        problems.append("blind control solve wrong answer")
    if blind_fg:
        problems.append(f"blind control: poll saw {len(blind_fg)} "
                        f"TORA foreground samples (expected 0)")
    problems += [f"blind control: {p}"
                 for p in check_no_steal(ev_b)]
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 6, "expected": "WinEvent catches 20/40/2000 ms "
            "flashes; poll 50 ms likely misses 20 ms; visible driver "
            "steals > 0 by poll; blind control 0 steals",
            "got": {"cli_returncode": cli.returncode,
                    "cli_passed": cli_passed,
                    "cli_caught": cli_caught,
                    "cli_performed": cli_performed,
                    "cli_winevent": cli_json.get("winevent"),
                    "probe_hook_console_events": len(console_events),
                    "probe_poll_console_samples": len(console_samples),
                    "probe_poll_caught_20ms": "unknown (flashes not "
                    "timestamped separately; see cli caught list)",
                    "visible_solve_s": dt_v, "visible_z": z_v,
                    "visible_poll_tora_samples": len(vis_fg),
                    "blind_poll_tora_samples": len(blind_fg),
                    "blind_evidence": ev_b},
            "pass": not problems, "problems": problems,
            "orphans": orph}

# ---------------------------------------------------------------- case 7
def case7(ctx):
    """Multi-iteration LP (All Iterations): Klee-Minty 3D, z=10000
    at (0,0,10000), 7 pivots / 8 tableaux under Dantzig. The silent
    flow clicks the output screen's All Iterations button, so the
    printout carries every tableau; the count is read from the
    print text (Final Iteration No. + Iteration No. lines). Fail
    if the parsed z is an intermediate value or the iteration
    count is not 8. Gap (a): TORA counts 8 — the print says
    "Final Iteration No.: 8" (8 tableaux = 7 pivots; the initial
    tableau is iteration 1). The old expectation [7] rejected
    TORA's CORRECT answer in v3. Plus alternate-optima LP (z=18,
    two optima)."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    parsed, ev, raw, err = ctx.solve(lp_klee_minty(), "c7-klee",
                                     MODULE_LP, "lp")
    final_iter = re.findall(r"Final Iteration No\.\s*:\s*(\d+)", raw)
    iter_lines = re.findall(r"Iteration No\.\s*:\s*(\d+)", raw)
    z = parsed.get("objective_value") if parsed else None
    xy = parsed.get("variables") if parsed else None
    klee = {"expected": "z=10000 at (0,0,10000), Final Iteration "
            "No. 8 (8 tableaux = 7 pivots)", "got_z": z, "got_xy": xy,
            "status": parsed.get("status") if parsed else None,
            "final_iteration_no": [int(x) for x in final_iter],
            "iteration_no_lines": [int(x) for x in iter_lines],
            "optimality": parsed.get("optimality") if parsed else None,
            "error": repr(err) if err else None, "evidence": ev}
    problems = []
    if err is not None:
        problems.append(f"klee raised {err!r}")
    elif z is None or abs(z - 10000.0) > 0.01:
        problems.append(f"klee z={z}, expected 10000 (intermediate "
                        f"value? parsed={xy})")
    elif xy is not None and any(abs(xy.get(k, -999) - v) > 0.01
                                for k, v in
                                (("x1", 0.0), ("x2", 0.0),
                                 ("x3", 10000.0))):
        problems.append(f"klee xy={xy}, expected (0,0,10000)")
    if [int(x) for x in final_iter] != [8]:
        problems.append("klee Final Iteration No. "
                        f"={final_iter}, expected [8] (8 tableaux = "
                        f"7 pivots; TORA counts the initial tableau)")
    if parsed is not None:
        problems += [f"klee: {p}" for p in check_no_steal(ev)]
    # Alternate optima: z=18 at (4,3) AND (2,6); validator must
    # accept whichever TORA returns.
    parsed2, ev2, raw2, err2 = ctx.solve(lp_alt(), "c7-alt",
                                         MODULE_LP, "lp")
    z2 = parsed2.get("objective_value") if parsed2 else None
    xy2 = parsed2.get("variables") if parsed2 else None
    alt_ok = xy2 is not None and (
        (abs(xy2.get("x", -999) - 4.0) < 0.01
         and abs(xy2.get("y", -999) - 3.0) < 0.01)
        or (abs(xy2.get("x", -999) - 2.0) < 0.01
            and abs(xy2.get("y", -999) - 6.0) < 0.01))
    alt = {"expected": "z=18 at (4,3) or (2,6)", "got_z": z2,
           "got_xy": xy2, "accepted_optimum": alt_ok,
           "error": repr(err2) if err2 else None, "evidence": ev2}
    if err2 is not None:
        problems.append(f"alt raised {err2!r}")
    elif z2 is None or abs(z2 - 18.0) > 0.01:
        problems.append(f"alt z={z2}, expected 18")
    elif not alt_ok:
        problems.append(f"alt xy={xy2} is neither (4,3) nor (2,6)")
    if parsed2 is not None:
        problems += [f"alt: {p}" for p in check_no_steal(ev2)]
    # Per-"next iteration" timing: the bridge does not step
    # iterations one by one (All Iterations is one click), so the
    # observable is the all-iterations step seconds from the log.
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 7, "expected": "Klee-Minty z=10000 (0,0,10000), "
            "7 pivots / 8 tableaux (Final Iteration No. 8); "
            "alternate-optima z=18 at either vertex",
            "got": {"klee_minty": klee, "alternate_optima": alt,
                    "note": "seconds per next-iteration step: the "
                    "bridge clicks All Iterations once (one step, "
                    "see all-iterations step seconds in evidence); "
                    "there is no per-iteration stepping to time"},
            "pass": not problems, "problems": problems,
            "orphans": orph}


# ---------------------------------------------------------------- case 8
def case8(ctx):
    """IP user-guided B&B: max 5x1+4x2, x1+x2<=5, 10x1+6x2<=45,
    integer. LP relaxation z=23.75 at (3.75,1.25); integer optimum
    z=23 at (3,2). Run twice: branch on x1 first, then on x2
    first, through the silent guided loop (bridge params
    ip_output_option="User-guided B&B" + ip_branch_order).
    The grid clicks are PostMessage WM_LBUTTONDOWN/UP to the grid
    hwnd on the hidden desktop (method "win32-post-click") -- the
    real cursor never moves, no SendInput, no click_input; the
    coordinates are computed at runtime from the enumerated grid
    rects (same class of act as BM_CLICK and the M1 menu
    mouse-post). The case FAILS on any real-cursor method.
    The optimum is read from TORA's B&B TREE print
    ("Optimum solution encountered at subrpoblem N.."), and the
    tree structure in the print must match the branch order.
    x2-first is the exception (Opus #12 §B-4/Q2 option (a)):
    its tree is UNFINISHED -- N31 (x2<=1, x1>=4) has z=23.33
    above the 23.0 incumbent and was never branched (TORA
    prints its branching as "x?", recorded as "unknown"), so
    the gate must fail the run with "unsupported". That error
    is the EXPECTED outcome for x2-first, not a problem; the
    probe re-parses the print the failed run left behind and
    keeps the tree as evidence.
    """
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    runs, problems = [], []
    # x1-first tree, measured in recon phase 6 (run 47055685306)
    # and re-measured in the blob-final run v5r9 (47061116133):
    # N10 z=23.75 branch x1=3.75; N20 (x1<=3) z=23.00 integer
    # (optimum); N21 (x1>=4) z=23.33 branch x2=0.83; N30 (x1>=4,
    # x2<=0) z=22.50 fathomed by bound; N31 (x1>=4, x2>=1)
    # infeasible.
    exp_x1 = {"N10": {"z": 23.75, "branching": "x1=3.75",
                      "branches": ""},
              "N20": {"z": 23.0,
                      "branching": "None (integer solution)",
                      "branches": "x1<=3"},
              "N21": {"z": 23.33, "branching": "x2=0.83",
                      "branches": "x1>=4"},
              "N30": {"z": 22.5, "branching": "z <= LBound",
                      "branches": "x1>=4, x2<=0"},
              "N31": {"branching": "infeasible",
                      "branches": "x1>=4, x2>=1"}}
    # x2-first has NO exact-tree expectation (Opus #12 §B-4/Q2
    # option (a)): its 5-node tree is unfinished -- N31
    # (x2<=1, x1>=4) has z=23.33 above the 23.0 incumbent and
    # was never branched, so the run must end in gate
    # "unsupported", not optimal. The x2-first branch below
    # asserts that error + re-parses the print as evidence.
    for tag, order in (("x1-first", ["x1", "x2"]),
                       ("x2-first", ["x2", "x1"])):
        parsed, ev, raw, err = ctx.solve(
            ip_opus8(), f"c8-{tag}", MODULE_IP, "ip",
            ip_output_option="User-guided B&B",
            ip_branch_order=order)
        z = parsed.get("objective_value") if parsed else None
        xy = parsed.get("variables") if parsed else None
        steps = ev.get("steps_raw", [])
        methods = sorted({s.get("method") for s in steps
                          if s.get("method")})
        nodes = {n["id"]: n for n in parsed.get("nodes", [])} \
            if parsed else {}
        guided = parsed.get("guided") if parsed else None
        rec = {"run": tag, "expected": "z=23 at (3,2)",
               "got_z": z, "got_xy": xy,
               "status": parsed.get("status") if parsed else None,
               "optimality_bruteforce":
               parsed.get("optimality") if parsed else None,
               "optimum_node": parsed.get("optimum_node")
               if parsed else None,
               "nodes": parsed.get("nodes") if parsed else None,
               "guided_visited": guided.get("visited") if guided
               else None,
               "guided_clicks": len(guided.get("clicks", []))
               if guided else None,
               "guided_dialogs": guided.get("dialogs") if guided
               else None,
               "error": repr(err) if err else None,
               "step_methods": methods,
               "steps": steps, "evidence": ev}
        ctx.log(f"c8 {tag}: z={z} xy={xy} methods={methods} "
                f"opt_node={rec['optimum_node']}")
        if tag == "x2-first":
            # Expected outcome: gate "unsupported" (Opus #12
            # §B-4/Q2 option (a)). On a gate failure solve()
            # raises, so parsed is None -- the tree evidence
            # comes from re-parsing the print the failed run
            # left behind (raw), which the record keeps.
            err_s = repr(err) if err is not None else ""
            if err is None:
                problems.append(
                    "c8-x2-first: expected gate 'unsupported' "
                    "but the solve succeeded -- the tree must "
                    "be left open (Opus #12 §B-4/Q2)")
            elif ("unsupported" not in err_s or "N31" not in err_s
                    or "23.33" not in err_s):
                problems.append(
                    f"c8-x2-first raised {err!r}, expected gate "
                    "'unsupported' naming N31 + z=23.33")
            import tora_driver as dmod  # noqa: PLC0415
            tree = dmod.parse_guided_bb_tree_print_output(raw or "")
            rec["expected"] = ("gate 'unsupported' naming N31 "
                               "(z=23.33 above incumbent 23.0); "
                               "tree left open, not optimal")
            rec["tree_from_print"] = tree.get("nodes")
            rec["print_status"] = tree.get("status")
            nodes2 = {n["id"]: n for n in tree.get("nodes", [])}
            root2 = nodes2.get("N10", {})
            if "x2=" not in root2.get("branching", ""):
                problems.append(
                    f"c8-x2-first re-parsed root branching "
                    f"{root2.get('branching')!r}, expected it to "
                    "start with 'x2=' (order ['x2', 'x1'])")
            n31 = nodes2.get("N31", {})
            if n31.get("z") is None or abs(n31["z"] - 23.33) > 0.01:
                problems.append(
                    f"c8-x2-first re-parsed N31 z={n31.get('z')}, "
                    "expected 23.33")
            if n31.get("branching") != "unknown":
                problems.append(
                    f"c8-x2-first re-parsed N31 branching="
                    f"{n31.get('branching')!r}, expected "
                    "'unknown' (never branched)")
            coord_methods = [m for m in methods
                             if "click_input" in m
                             or "sendinput" in m.lower()
                             or "mouse" in m.lower()
                             or "coordinate" in m.lower()]
            if coord_methods:
                problems.append(
                    f"c8-{tag} used real-cursor methods "
                    f"{coord_methods} -- cannot be silent")
            runs.append(rec)
            continue
        if err is not None:
            problems.append(f"c8-{tag} raised {err!r}")
        elif z is None or abs(z - 23.0) > 0.01:
            problems.append(f"c8-{tag} z={z}, expected 23")
        elif xy is not None and (
                abs(xy.get("x1", -999) - 3.0) > 0.01
                or abs(xy.get("x2", -999) - 2.0) > 0.01):
            problems.append(f"c8-{tag} xy={xy}, expected (3,2)")
        # The branch order must be visible in the printed tree:
        # the root's branching variable is the order's first var.
        if parsed is not None and nodes:
            root = nodes.get("N10", {})
            want_branch = f"{order[0]}="
            if want_branch not in root.get("branching", ""):
                problems.append(
                    f"c8-{tag} root branching "
                    f"{root.get('branching')!r}, expected it to start "
                    f"with {want_branch!r} (order {order})")
            # x1-first only (x2-first continued above with its
            # own expected-unsupported branch): the exact tree
            # is asserted, 5 nodes, optimum on N20.
            exp_tree = exp_x1
            want_opt = "N20"
            if len(nodes) != 5:
                problems.append(
                    f"c8-{tag} tree has {len(nodes)} nodes, "
                    f"expected exactly 5")
            if rec["optimum_node"] != want_opt:
                problems.append(
                    f"c8-{tag} optimum node "
                    f"{rec['optimum_node']!r}, expected {want_opt!r}")
            for nid, exp in exp_tree.items():
                got = nodes.get(nid)
                if got is None:
                    problems.append(
                        f"c8-{tag} tree missing node {nid}")
                    continue
                for k, v in exp.items():
                    if k == "z":
                        if got.get("z") is None or \
                                abs(got["z"] - v) > 0.01:
                            problems.append(
                                f"c8-{tag} node {nid} z="
                                f"{got.get('z')}, expected {v}")
                    elif got.get(k) != v:
                        problems.append(
                            f"c8-{tag} node {nid} {k}="
                            f"{got.get(k)!r}, expected {v!r}")
        if parsed is not None:
            problems += [f"c8-{tag}: {p}" for p in check_no_steal(ev)]
        # Real-cursor methods fail the case; message-posted clicks
        # (win32-post-click / bm-click) are the silent mechanism
        # and are allowed -- see the docstring.
        coord_methods = [m for m in methods
                         if "click_input" in m or "sendinput" in m.lower()
                         or "mouse" in m.lower()
                         or "coordinate" in m.lower()]
        if coord_methods:
            problems.append(f"c8-{tag} used real-cursor methods "
                            f"{coord_methods} -- cannot be silent")
        runs.append(rec)
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 8, "expected": "integer optimum z=23 at (3,2) "
            "branching x1 first (exact 5-node tree); x2-first "
            "returns gate 'unsupported' (open N31, z=23.33 above "
            "incumbent 23.0, Opus #12 §B-4/Q2 option (a)); root "
            "branching variable differs per order; no "
            "real-cursor methods",
            "got": {"runs": runs,
                    "branch_selection_exposed": True,
                    "seconds_per_node": "see guided report: "
                    "clicks/dialogs per run in each run record",
                    "dialog_count": [r.get("guided_dialogs")
                                     for r in runs]},
            "pass": not problems, "problems": problems,
            "orphans": orph}


# ---------------------------------------------------------------- case 9
def case9(ctx):
    """Concurrency: 3 simultaneous solves of different problems.
    Expect per-call workdir + per-call printer/file port (the MCP
    server allocates both per call via _call_workdir() /
    _call_printer_name()). Fail if any result is mixed with
    another call. The v3 hole — one shared workdir + one shared
    printer port across concurrent solves, lp-B got 36.0 (want
    26.0), transport got 36.0 (want 60.0) — must be gone."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
    jobs = [("lp-A", lp_a(), MODULE_LP, "lp", 36.0),
            ("lp-B", lp_b(), MODULE_LP, "lp", 26.0),
            ("transport", transport_t(), MODULE_TRANSPORT, "transport",
             60.0)]

    def one(job, tag, workdir, printer_name=None):
        name, prob, module, mode, z = job
        path = os.path.abspath(os.path.join(
            ctx.outdir, f"c9-{tag}-{name}.txt"))
        write_problem(prob, path)
        t0 = time.monotonic()
        try:
            parsed = ts.solve_silent(
                path, module=module, solve_mode=mode,
                tora_path=ctx.tora_path, workdir=workdir,
                strategy="e3", user_hwnd=ctx.user_hwnd, log=ctx.log,
                printer_name=printer_name,
                fallback_visible=False)
            err = None
        except Exception as e:  # noqa: BLE001
            parsed, err = None, e
        dt = round(time.monotonic() - t0, 2)
        ev = evidence(parsed) if parsed else fail_evidence(err)
        ev["wall_s"] = dt
        raw = read_print(workdir, ctx.outdir, f"c9-{tag}-{name}")
        return {"job": name, "expected_z": z,
                "got_z": parsed.get("objective_value") if parsed
                else None,
                "status": parsed.get("status") if parsed else None,
                "error": repr(err) if err else None,
                "seconds": dt, "evidence": ev,
                "printer_name": printer_name}

    problems = []
    # Arm (a): MCP-faithful per-call allocation — the MCP server's
    # own helpers (_call_workdir / _call_printer_name) allocate a
    # fresh workdir + printer per call; solve_silent gets both.
    # The shared workdir is GONE; if results still mix, the fix
    # itself failed.
    try:
        import tora_mcp_server as mcp_srv  # noqa: PLC0415
    except Exception as e:
        mcp_srv = None
        problems.append(f"c9 arm (a) cannot import tora_mcp_server: "
                        f"{e!r}")
    if mcp_srv is not None:
        allocs = [(mcp_srv._call_workdir(),
                   mcp_srv._call_printer_name()) for _ in jobs]
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = [ex.submit(one, j, "percall", wd, pr)
                    for j, (wd, pr) in zip(jobs, allocs)]
            shared = [f.result(timeout=400) for f in futs]
    else:
        shared = []
    mixed = [r for r in shared
             if r["got_z"] is None
             or abs(r["got_z"] - r["expected_z"]) > 0.01
             or r["error"] is not None]
    for r in shared:
        ctx.log(f"c9 percall {r['job']}: z={r['got_z']} "
                f"(want {r['expected_z']}) err={r['error']} "
                f"printer={r['printer_name']} {r['seconds']}s")
        if r["error"] is None and r["got_z"] is not None:
            problems += [f"c9-percall {r['job']}: {p}"
                         for p in check_no_steal(r["evidence"])]
    if mixed:
        problems.append(
            "PER-CALL (MCP helpers): concurrent solves still "
            "collide -- " + "; ".join(
                f"{r['job']} got z={r['got_z']} "
                f"(want {r['expected_z']}) err={r['error']}"
                for r in mixed) + ". The per-call workdir/printer "
            "fix did not isolate the calls.")
    # Arm (b): control -- separate workdir per call.
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(one, j, f"separate-{j[0]}",
                          ctx.workdir(f"c9-separate-{j[0]}"))
                for j in jobs]
        separate = [f.result(timeout=400) for f in futs]
    for r in separate:
        ctx.log(f"c9 separate {r['job']}: z={r['got_z']} "
                f"(want {r['expected_z']}) err={r['error']} "
                f"{r['seconds']}s")
        if r["error"] is not None:
            problems.append(f"c9-separate {r['job']} raised "
                            f"{r['error']}")
        elif r["got_z"] is None \
                or abs(r["got_z"] - r["expected_z"]) > 0.01:
            problems.append(f"c9-separate {r['job']} z={r['got_z']}, "
                            f"expected {r['expected_z']} (control "
                            f"failed -- rig problem, not the hole)")
        else:
            problems += [f"c9-separate {r['job']}: {p}"
                         for p in check_no_steal(r["evidence"])]
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 9, "expected": "per-call workdir + per-call "
            "printer/file port (MCP helpers); no mixed results",
            "got": {"per_call_mcp_helpers": shared,
                    "separate_workdir_control": separate,
                    "queue_wait_reported": False,
                    "per_call_port": True,
                    "shared_file_port_is_a_hole": False},
            "pass": not problems, "problems": problems,
            "orphans": orph}


# --------------------------------------------------------------- case 10
def case10(ctx):
    """Locale id-ID (workflow runs Set-Culture id-ID first, then
    restarts the worker -- every solve spawns a fresh worker).
    Expect identical answers to en-US. Watch VB6 Format printing
    '21,5' / '1.631.128'. Fail if the parser misreads decimal /
    thousands separators or TORA mis-parses '0.5' in the input."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    culture = ""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-Culture).Name + '|' + "
             "(Get-Culture).NumberFormat.NumberDecimalSeparator + '|' + "
             "(Get-Culture).NumberFormat.NumberGroupSeparator"],
            capture_output=True, text=True, timeout=60)
        culture = (out.stdout or "").strip()
    except Exception as e:
        culture = f"unreadable: {e!r}"
    ctx.log(f"c10 culture: {culture}")
    runs, problems = [], []
    for tag, prob, module, mode, z, xy in [
            ("A", lp_a(), MODULE_LP, "lp", 36.0, {"x": 2.0, "y": 6.0}),
            ("B", lp_b(), MODULE_LP, "lp", 26.0, {"x": 4.0, "y": 3.0}),
            ("HALF-0.5", lp_half(), MODULE_LP, "lp", 7.0,
             {"x": 2.0, "y": 6.0}),
            ("REDDY-1.5", lp_reddy(), MODULE_LP, "lp", 21.0,
             {"Exterior": 3.0, "Interior": 1.5}),
            ("QUEUE", queue_mm1(), MODULE_QUEUING, "queuing", None, None)]:
        parsed, ev, raw, err = ctx.solve(prob, f"c10-{tag}", module,
                                         mode)
        if mode == "queuing":
            got = parsed.get("ls") if parsed else None
            want, ok = 2.0, got is not None and abs(got - 2.0) < 0.01
            got_xy = None
        else:
            got = parsed.get("objective_value") if parsed else None
            want, ok = z, got is not None and abs(got - z) < 0.01
            got_xy = parsed.get("variables") if parsed else None
            if ok and xy is not None and got_xy is not None:
                ok = all(abs(got_xy.get(k, -999) - v) < 0.01
                         for k, v in xy.items())
        comma_numbers = re.findall(r"\d+,\d+", raw)
        rec = {"tag": tag, "expected_z_or_ls": want, "got": got,
               "got_xy": got_xy, "ok": ok,
               "status": parsed.get("status") if parsed else None,
               "error": repr(err) if err else None,
               "comma_decimal_numbers_in_print": comma_numbers[:10],
               "evidence": ev}
        ctx.log(f"c10 {tag}: got={got} (want {want}) ok={ok} "
                f"comma-numbers={comma_numbers[:5]}")
        if err is not None:
            problems.append(f"c10-{tag} raised {err!r}")
        elif not ok:
            problems.append(f"c10-{tag} got={got} xy={got_xy}, "
                            f"expected {want} {xy} (locale misread?)")
        if parsed is not None:
            problems += [f"c10-{tag}: {p}"
                         for p in check_no_steal(ev)]
        runs.append(rec)
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"case": 10, "expected": "identical answers to en-US "
            "(A 36, B 26, 0.5-coef 7, Reddy 21 with x2=1.5, "
            "queue Ls=2) under id-ID culture",
            "got": {"culture": culture, "runs": runs},
            "pass": not problems, "problems": problems,
            "orphans": orph,
            "laptop_only": {"system_locale_with_reboot":
                            "NOT run: Set-Culture covers the user "
                            "locale only; a full system-locale change "
                            "needs a reboot on a real laptop (Opus Q2 "
                            "laptop-only list)."}}


CASES = {1: case1, 2: case2, 3: case3, 4: case4, 5: case5, 6: case6,
         7: case7, 8: case8, 9: case9, 10: case10}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", type=int, required=True, choices=list(
        range(1, 11)))
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir-base", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p0_cases is Windows-only")
        return 2
    outdir = os.path.abspath(ns.outdir)
    workbase = os.path.abspath(ns.workdir_base or
                               os.path.join(outdir, "work"))
    tora_path = ns.tora_path or ts.TORA_EXE
    ctx = CaseCtx(ns.case, outdir, tora_path, workbase)
    t0 = time.monotonic()
    result = {"case": ns.case, "tora_path": tora_path,
              "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    # Opus #11 §B-1: fail the case before running anything when
    # the code on disk is not the frozen pinned code.
    try:
        import verify_code_sha as _vcs  # noqa: PLC0415
        _ok, _ev = _vcs.verify()
        result["code_sha"] = _ev
        if not _ok:
            result.update({
                "pass": False,
                "problems": [
                    "code SHA mismatch vs SHA-MANIFEST.json: "
                    f"mismatches={_ev.get('mismatches')} "
                    f"missing={_ev.get('missing')} "
                    f"extra={_ev.get('extra')}; regenerate with "
                    "bridge/gen_sha_manifest.py"],
                "got": {}})
            result["total_s"] = round(time.monotonic() - t0, 2)
            result["log"] = ctx.log_lines
            with open(os.path.join(
                    outdir, f"p0-case{ns.case}-result.json"),
                    "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, default=str)
            print(f"case {ns.case}: pass=False "
                  f"(code SHA mismatch)")
            return 1
    except Exception as e:  # noqa: BLE001 - fail closed, don't run
        result["code_sha"] = {"ok": False, "error": repr(e)}
        result.update({
            "pass": False,
            "problems": [f"code SHA verify crashed: {e!r}"],
            "got": {}})
        result["total_s"] = round(time.monotonic() - t0, 2)
        result["log"] = ctx.log_lines
        with open(os.path.join(
                outdir, f"p0-case{ns.case}-result.json"),
                "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, default=str)
        print(f"case {ns.case}: pass=False (code SHA verify crashed)")
        return 1
    try:
        body = CASES[ns.case](ctx)
        result.update(body)
    except Exception:  # noqa: BLE001 - record, don't crash the run
        result.update({"pass": False,
                       "problems": ["case harness crashed: "
                                    + traceback.format_exc()],
                       "got": {}})
    result["total_s"] = round(time.monotonic() - t0, 2)
    result["log"] = ctx.log_lines
    with open(os.path.join(outdir, f"p0-case{ns.case}-result.json"),
              "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, default=str)
    print(f"case {ns.case}: pass={result.get('pass')} "
          f"total_s={result['total_s']}")
    for p in result.get("problems", []):
        print(f"  PROBLEM: {p}")
    return 0 if result.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
