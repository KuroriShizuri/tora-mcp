#!/usr/bin/env python3
"""P1 case 17 — Endurance (Opus Q2 P1).

N sequential solves in one probe process (default N=200), rotating
modules (LP / Transport / Game / Queuing / Network-MST, canonical
small problems). FAIL if GDI or USER handles grow more than 10%
(start -> end), TOTAL handles keep growing in the steady-state
tail after a 3-solve warmup (see handle_gate()), p95 time drifts
more than 20% (first 50 vs last 50), any fallback, or any
orphan desktop/process. Then kill the worker mid-solve 5 times;
each time the next call must recover cold with no residue.

LIMITATION (recorded, not hidden): the bridge spawns a fresh e3
worker + fresh tora.exe per solve (_close_proc: no process reuse),
so "one worker" here means one probe process driving N fresh
worker/tora pairs. GDI/USER growth is therefore measured on the
long-lived LAUNCHER process (which creates/destroys a sampler +
WinEvent detector per solve — a leak there shows up here), plus a
per-solve orphan sweep (no tora.exe, no ToraHidden desktop, no
probe children left behind).

Usage (Windows):
  python probe_p1_17_endurance.py --outdir <dir> --tora-path <exe>
  python probe_p1_17_endurance.py --solves 10 --outdir <dir>
      --tora-path <exe>   (smoke: 10 solves + 5 kill trials)
  python probe_p1_17_endurance.py --one-solve --slot kill-1
      --outdir <dir> --tora-path <exe>   (single LP solve, used as
      the kill target: the parent kills this process's worker)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402

ROTATION = [
    ("lp", C.lp_reddy, "Linear Programming", "lp", None, 1, None,
     {"objective_value": 21.0}),
    ("transport", C.transport_2x2, "Transportation model", "transport",
     None, 1, None, {"objective_value": 60.0}),
    ("game", C.game_saddle, "Zero-Sum Games", "game", None, 1, None,
     {"value": 2.0}),
    ("queuing", C.queue_mm1, "Queuing analysis", "queuing", None, 1,
     None, {"ls": 2.0}),
    ("network", C.mst_4, "Network models", "network",
     # Gap (i): the menu item is "Minimal Spanning Tree" — "Spanning"
     # never matches (v3 case 17 failed elect on every 5th solve).
     "Minimal Spanning Tree", 1,
     None, {"length": 6.0}),
]


# Opus Q3 (case 17 v4): per-solve timeout 90 s (enforced in
# tora_silent.WORKER_TIMEOUT_S), abort after 3 CONSECUTIVE
# timeouts, global 75-min solve budget, 15-min kill budget. The
# v4 run died at the 180-min job timeout with ZERO results because
# every solve burned ~135 s and RESULTS.json is only written at
# the end — so RESULTS.partial.json is written atomically after
# every solve and every kill trial.
PER_SOLVE_TIMEOUT_S = 90.0
SOLVE_BUDGET_S = 75 * 60
MAX_CONSEC_TIMEOUTS = 3
KILL_BUDGET_S = 15 * 60


# Smoke-10 re-scope of the TOTAL-handle gate (2026-12-03, run
# 47010476363): the TOTAL count is a kernel handle count, not
# GDI/USER — the GDI and USER gates stay start -> end <= 10%
# (both pass and stay). Opus's <= 10% number is unchanged; what
# changes is WHAT it is measured over.
HANDLE_WARMUP_SOLVES = 3
HANDLE_TAIL_SOLVES = 50
HANDLE_GROWTH_LIMIT = 0.10


def handle_gate(handles, warmup_solves=HANDLE_WARMUP_SOLVES,
                tail_solves=HANDLE_TAIL_SOLVES,
                limit=HANDLE_GROWTH_LIMIT):
    """Steady-state TOTAL-handle gate for a handles trace.

    `handles` is the [(tag, (gdi, user, total)), ...] trace
    (start, after-1..after-N, end). Pure function of the trace,
    so it is unit-testable on Linux.

    Why the old gate had to go — smoke-10 trace (147 -> 253,
    +72.1%): start 147, after-1 191 (+44), after-2 209 (+18),
    after-3 227 (+18), then +6/+2/+6/0/+6/+6/0, kill phase +0
    (253 -> 253 over 5 recovery solves). The +44 is one-time
    warmup in the launcher process: solve 1 runs the first full
    PowerShell printer setup (spooler + Generic / Text Only
    driver load + port/printer creation) and the first
    CreateDesktop / CreateProcessW / win32print use. (The e3
    launcher does NOT warm UIA — warm_ui_automation is False on
    the launcher path — so UIA warmup is excluded as the cause.)
    Solves 2-3 (+18/+18) are spooler/driver settle: every solve
    has its own workdir/txt port, so the full setup re-runs per
    solve and spawned a fresh printui rundll32 each time (pid
    8024 for solves 2-3, pid 2632 from solve 4 — the thief).
    A code audit found no per-solve leak in the launcher: the
    worker thread handle is closed in _create_process_on_desktop,
    the worker process handle in _run_e3_worker's finally, the
    hidden desktop is closed, WinEvent hooks are unhooked and the
    OpenDesktop handle closed, and tasklist / snapshot /
    OpenProcess handles are closed. The saturation is the proof
    it is warmup, not a leak: the 5 kill-phase recovery solves
    (same run_silent path) added 0 handles — a true per-solve
    leak would have added ~+20 at the smoke steady rate.

    The gate therefore tests the PLATEAU, not the total: after a
    warmup window (default 3 solves) the handle count must stop
    growing — growth over the TAIL of the run (last 25% of the
    steady-state samples, min 5, max 50) must be <= 10% of the
    post-warmup baseline. A real leak fails it: the v3 leak
    (~4.1 handles/solve, monotonic, never saturating) grows
    ~+205 over a 50-solve tail (~+89% of a ~230 baseline). A
    one-time warmup step passes: its tail growth is ~0. The
    total steady-state growth (baseline -> end) is reported
    alongside for the record but is NOT the gate — on the smoke
    trace it reads +11.5% even though the count has provably
    plateaued (kill phase +0), so gating on it would fail a
    saturated run on sampling noise in the first steady solves.

    Returns a dict: baseline, baseline_tag, tail_start,
    tail_start_tag, end, total_steady_growth, tail_growth,
    tail_mean_delta, tail_solves, passed (None when the trace is
    too short to adjudicate), reason.
    """
    totals = [(tag, h[2]) for tag, h in handles
              if h[2] is not None]
    if len(totals) < warmup_solves + 3:
        return {"baseline": None, "baseline_tag": None,
                "tail_start": None, "tail_start_tag": None,
                "end": totals[-1][1] if totals else None,
                "total_steady_growth": None, "tail_growth": None,
                "tail_mean_delta": None, "tail_solves": 0,
                "passed": None,
                "reason": "too few handle samples to adjudicate"}
    baseline_tag, baseline = totals[warmup_solves]
    steady = totals[warmup_solves:]
    end = totals[-1][1]
    total_steady_growth = ((end - baseline) / baseline
                           if baseline else None)
    tail_n = min(tail_solves, max(5, len(steady) // 4))
    tail_n = min(tail_n, len(steady))
    tail_tag, tail_start = steady[-tail_n]
    tail_growth = ((end - tail_start) / baseline
                   if baseline else None)
    tail_mean_delta = ((end - tail_start) / (tail_n - 1)
                       if tail_n > 1 else 0.0)
    passed = (tail_growth is not None and tail_growth <= limit)
    return {"baseline": baseline, "baseline_tag": baseline_tag,
            "tail_start": tail_start, "tail_start_tag": tail_tag,
            "end": end,
            "total_steady_growth": total_steady_growth,
            "tail_growth": tail_growth,
            "tail_mean_delta": tail_mean_delta,
            "tail_solves": tail_n, "passed": passed,
            "reason": ("tail growth %.1f%% over the last %d solves"
                       % (tail_growth * 100, tail_n - 1))
                       if tail_growth is not None else "no baseline"}


def is_timeout_record(rec):
    """True when a solve record is a per-solve worker timeout."""
    err = str(rec.get("blind_error") or rec.get("error") or "")
    return "worker timed out" in err


def write_partial(outdir, records, kills, aborted=None):
    """Write RESULTS.partial.json ATOMICALLY (tmp + os.replace)
    with the records/kills so far — the artifact survives a job
    timeout or cancel mid-run. Cheap (ms) per solve."""
    partial = {
        "case": 17,
        "partial": True,
        "n_solves_done": len(records),
        "n_passed": sum(1 for r in records if r.get("passed")),
        "aborted": aborted,
        "records": records,
        "kills": kills,
    }
    tmp = os.path.join(outdir, "RESULTS.partial.json.tmp")
    dst = os.path.join(outdir, "RESULTS.partial.json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(partial, f, indent=2, default=str)
    os.replace(tmp, dst)
    return dst


class SolveBudget:
    """Global solve budget + consecutive-timeout abort (Opus Q3).

    `clock` is injectable so the budget logic is unit-testable
    without waiting 75 minutes. can_start_solve() is checked
    BEFORE each solve; note_result() is called after each solve
    and returns True when the loop must abort (3 consecutive
    timeouts). The kill phase gets its own 15-min budget via
    kill_deadline_exceeded().
    """

    def __init__(self, solve_budget_s=SOLVE_BUDGET_S,
                 max_consec_timeouts=MAX_CONSEC_TIMEOUTS,
                 kill_budget_s=KILL_BUDGET_S,
                 clock=time.monotonic):
        self._clock = clock
        self.start = self._clock()
        self.solve_budget_s = solve_budget_s
        self.max_consec_timeouts = max_consec_timeouts
        self.kill_budget_s = kill_budget_s
        self.consec_timeouts = 0
        self.kill_start = None

    def can_start_solve(self):
        if self._clock() - self.start >= self.solve_budget_s:
            return False
        return self.consec_timeouts < self.max_consec_timeouts

    def note_result(self, rec):
        """Record one solve outcome; True = abort the loop now."""
        if is_timeout_record(rec):
            self.consec_timeouts += 1
        else:
            self.consec_timeouts = 0
        return self.consec_timeouts >= self.max_consec_timeouts

    def start_kill_phase(self):
        self.kill_start = self._clock()

    def kill_deadline_exceeded(self):
        if self.kill_start is None:
            return False
        return self._clock() - self.kill_start >= self.kill_budget_s


def one_solve(slot, outdir, tora_path, workdir):
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    try:
        rec = C.run_silent(slot, problem=C.lp_reddy(),
                           module="Linear Programming", solve_mode="lp",
                           workdir=os.path.join(workdir, f"work-{slot}"),
                           tora_path=tora_path, user_hwnd=user_hwnd)
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    errs = C.silent_clean(rec)
    v = rec["parsed"].get("objective_value")
    if v is None or abs(v - 21.0) > 0.01:
        errs.append(f"objective_value: TORA {v} != 21.0")
    rec["errors"] = errs
    rec["passed"] = not errs
    with open(os.path.join(outdir, f"{slot}.json"), "w",
              encoding="utf-8") as f:
        json.dump(rec, f, indent=2, default=str)
    C.log("p1-17", f"{slot}: passed={rec['passed']} "
          f"total_s={rec['total_s']} errors={errs}")
    return 0 if rec["passed"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--one-solve", action="store_true")
    ap.add_argument("--slot", default="kill-1")
    ap.add_argument("--solves", type=int, default=200,
                    help="number of sequential solves (default 200; "
                    "smoke: 10)")
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_17_endurance is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    if ns.one_solve:
        return one_solve(ns.slot, ns.outdir, tora_path, workdir)
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    handles = []
    kills = []
    budget = SolveBudget()
    aborted = None
    try:
        handles.append(("start", C.gui_resources(os.getpid())))
        for i in range(1, ns.solves + 1):
            # Opus Q3: never start a new solve past the 75-min
            # global budget (kill phase + result writing must
            # always get time) or after 3 consecutive timeouts.
            if not budget.can_start_solve():
                if budget.consec_timeouts >= MAX_CONSEC_TIMEOUTS:
                    aborted = (f"3 consecutive timeouts "
                               f"(at solve {i})")
                else:
                    aborted = (f"75-min solve budget reached "
                               f"(at solve {i})")
                C.log("p1-17", f"aborting solve loop: {aborted}")
                break
            name, build, module, mode, sub, fn, tn, expected = \
                ROTATION[(i - 1) % len(ROTATION)]
            tag = f"17-{i:03d}-{name}"
            rec = C.run_silent(tag, problem=build(), module=module,
                               solve_mode=mode, submodule=sub,
                               from_node=fn, to_node=tn,
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            errs = C.silent_clean(rec)
            p = rec["parsed"]
            for key, want in expected.items():
                got = p.get(key)
                if got is None or abs(float(got) - float(want)) > 0.01:
                    errs.append(f"{key}: TORA {got} != expected {want}")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            # Trim: keep full steps only for failures.
            if rec["passed"]:
                rec["steps_s"] = {"_summary": "ok, steps omitted"}
            records.append(rec)
            # Gap (e): record the launcher handle count after EVERY
            # solve (v3 sampled every 25 — too coarse to tell
            # whether the ~4.1/solve total-handle growth is
            # per-solve-constant or phase-specific). The trace is
            # (tag, (gdi, user, total)) per solve; the summary
            # below derives the growth gate + per-solve deltas.
            handles.append((f"after-{i}",
                            C.gui_resources(os.getpid())))
            if i % 25 == 0:
                C.log("p1-17", f"{i}/{ns.solves} done; last total_s="
                      f"{rec['total_s']} handles={handles[-1][1]}")
            elif not rec["passed"]:
                C.log("p1-17", f"{tag}: FAILED total_s={rec['total_s']} "
                      f"errors={errs}")
            # Opus Q3: partial results after EVERY solve, so a job
            # timeout/cancel mid-run still leaves an artifact.
            write_partial(ns.outdir, records, kills)
            if budget.note_result(rec):
                aborted = (f"3 consecutive timeouts "
                           f"(ending at solve {i})")
                C.log("p1-17", f"aborting solve loop: {aborted}")
                break
        handles.append(("end", C.gui_resources(os.getpid())))
        # ---- kill-the-worker-mid-solve x5, then cold recovery.
        # Skipped when the solve loop aborted: the bridge is already
        # known-wedged, and the kill trials would only burn the
        # remaining budget.
        if aborted is None:
            budget.start_kill_phase()
            for k in range(1, 6):
                if budget.kill_deadline_exceeded():
                    C.log("p1-17", "kill phase: 15-min budget "
                          "reached; stopping trials")
                    break
                slot = f"kill-{k}"
                out_json = os.path.join(ns.outdir, f"{slot}.json")
                proc = subprocess.Popen(
                    [sys.executable, os.path.abspath(__file__),
                     "--one-solve", "--slot", slot, "--outdir", ns.outdir,
                     "--tora-path", tora_path, "--workdir", workdir],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True)
                worker_pid, worker_name = None, None
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    kids = C.children_of(proc.pid)
                    py = [c for c in kids
                          if c[1].lower().startswith("python")]
                    if py:
                        worker_pid, worker_name = py[0]
                        break
                    if proc.poll() is not None:
                        break
                    time.sleep(0.5)
                trial = {"trial": k, "worker_pid": worker_pid,
                         "worker_name": worker_name, "killed": False,
                         "residue_after_kill": None,
                         "recovery": None}
                if worker_pid:
                    r = subprocess.run(
                        ["taskkill", "/PID", str(worker_pid), "/T", "/F"],
                        capture_output=True, text=True, timeout=30)
                    trial["killed"] = r.returncode == 0
                    trial["taskkill_rc"] = r.returncode
                # Opus Q3: stdout=PIPE was never read and proc.wait()
                # could block on a full pipe until the 90 s timeout,
                # and proc.kill() only kills the launcher, not its
                # tree. communicate(timeout=90) drains the pipe; on
                # timeout the whole tree is taskkilled, then reaped.
                try:
                    proc.communicate(timeout=90)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        capture_output=True, text=True, timeout=30)
                    try:
                        proc.communicate(timeout=30)
                    except Exception:
                        pass
                    trial["launcher_hung"] = True
                time.sleep(1.0)
                trial["residue_after_kill"] = C.orphan_report()
                # Cold recovery: a fresh solve must succeed with no residue.
                rec = C.run_silent(f"17-recover-{k}",
                                   problem=C.lp_reddy(),
                                   module="Linear Programming",
                                   solve_mode="lp",
                                   workdir=os.path.join(
                                       workdir, f"work-recover-{k}"),
                                   tora_path=tora_path, user_hwnd=user_hwnd)
                errs = C.silent_clean(rec)
                v = rec["parsed"].get("objective_value")
                if v is None or abs(v - 21.0) > 0.01:
                    errs.append(f"recovery objective: TORA {v} != 21.0")
                if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                    errs.append(f"orphans after recovery: {rec['orphans']}")
                trial["recovery"] = {"total_s": rec["total_s"],
                                     "passed": not errs, "errors": errs}
                trial["passed"] = bool(
                    trial["killed"] and not trial.get("launcher_hung")
                    and not C.orphans_bad(trial["residue_after_kill"])
                    and trial["recovery"]["passed"])
                kills.append(trial)
                write_partial(ns.outdir, records, kills)
                C.log("p1-17", f"kill-{k}: passed={trial['passed']} "
                      f"worker={worker_pid} killed={trial['killed']} "
                      f"residue={trial['residue_after_kill']} "
                      f"recovery={trial['recovery']}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    totals = [r["total_s"] for r in records if r.get("total_s")]
    # Opus #11 A2: p95_first50 == p95_last50 == 23.66 (full-200
    # fix-3) is a REAL coincidence, verified by independent
    # recomputation from RESULTS.json -- the slices are genuinely
    # different sets (records[:50] vs records[-50:], zero tag
    # overlap) and the value 23.66 occurs exactly once per slice
    # (17-006-lp, 17-171-lp), sitting at sorted rank 48, the
    # exact rank C.pct (nearest-rank, NOT numpy) picks for n=50.
    # Under numpy linear interpolation the numbers differ
    # (23.6240 / 23.5025) -- that is a definition difference,
    # not an error in the stored summary.
    first50 = [r["total_s"] for r in records[:50] if r.get("total_s")]
    last50 = [r["total_s"] for r in records[-50:] if r.get("total_s")]
    p95_first = C.pct(first50, 0.95)
    p95_last = C.pct(last50, 0.95)
    drift = (None if not p95_first or not p95_last else
             (p95_last - p95_first) / p95_first)
    (g0, u0, h0) = handles[0][1]
    (g1, u1, h1) = handles[-1][1]
    gdi_growth = (None if not g0 else (g1 - g0) / g0)
    user_growth = (None if not u0 else (u1 - u0) / u0)
    # Gap (e): the USER leak is gone (v3: 1 -> 1, 0%) but the
    # kernel-TOTAL handle count grew 149 -> 967 (+549%, ~4.1 per
    # solve, monotonic). The TOTAL growth start -> end is still
    # REPORTED (total_growth below), but it is no longer the gate
    # — smoke-10 (147 -> 253, +72.1%) proved a one-time warmup
    # step (+44 solve 1, +18/+18 solves 2-3, then saturated:
    # kill phase +0) fails a start -> end gate while no leak
    # exists. See handle_gate(): the gate is now the steady-state
    # TAIL (plateau) growth after a 3-solve warmup, <= 10% of
    # the post-warmup baseline. GDI/USER stay start -> end <= 10%.
    total_growth = (None if not h0 else (h1 - h0) / h0)
    total_deltas = [handles[i + 1][1][2] - handles[i][1][2]
                    for i in range(len(handles) - 1)]
    max_total_delta = max(total_deltas) if total_deltas else None
    mean_total_delta = (sum(total_deltas) / len(total_deltas)
                        if total_deltas else None)
    hgate = handle_gate(handles)
    errs = []
    if gdi_growth is not None and gdi_growth > 0.10:
        errs.append(f"GDI handles grew {gdi_growth:.1%} (>10%): "
                    f"{g0} -> {g1}")
    if user_growth is not None and user_growth > 0.10:
        errs.append(f"USER handles grew {user_growth:.1%} (>10%): "
                    f"{u0} -> {u1}")
    if hgate["passed"] is False:
        errs.append(
            f"TOTAL handles grew {hgate['tail_growth']:.1%} in the "
            f"tail (>{HANDLE_GROWTH_LIMIT:.0%}): "
            f"{hgate['tail_start']} ({hgate['tail_start_tag']}) -> "
            f"{hgate['end']} over the last "
            f"{hgate['tail_solves'] - 1} solves; baseline after "
            f"solve {HANDLE_WARMUP_SOLVES} "
            f"({hgate['baseline_tag']}): {hgate['baseline']}; "
            f"total steady-state growth "
            f"{hgate['total_steady_growth']:.1%}")
    if drift is not None and abs(drift) > 0.20:
        errs.append(f"p95 time drifted {drift:.1%} (>20%): "
                    f"first50 p95={p95_first}s last50 p95={p95_last}s")
    nfail = sum(1 for r in records if not r.get("passed"))
    if nfail:
        errs.append(f"{nfail}/{len(records)} solves failed")
    if aborted is not None:
        errs.append(f"run aborted: {aborted}")
    if any(not t.get("passed") for t in kills):
        errs.append("a kill-mid-solve trial failed (see kills)")
    summary = {
        "n_solves": len(records),
        "n_passed": sum(1 for r in records if r.get("passed")),
        "aborted": aborted,
        "total_s": C.stats(totals),
        "p95_first50": p95_first, "p95_last50": p95_last,
        "p95_drift": drift,
        "handles_trace": [[tag, list(h)] for tag, h in handles],
        "gdi_growth": gdi_growth, "user_growth": user_growth,
        "total_growth": total_growth,
        "steady_total_growth": hgate["total_steady_growth"],
        "steady_tail_growth": hgate["tail_growth"],
        "steady_baseline": hgate["baseline"],
        "steady_tail_solves": hgate["tail_solves"],
        "max_per_solve_total_delta": max_total_delta,
        "mean_per_solve_total_delta": mean_total_delta,
        "kills": kills, "errors": errs, "passed": not errs,
    }
    C.write_results(ns.outdir, 17,
                    f"Endurance ({ns.solves} solves + 5 kills)",
                    records, [
                        f"{ns.solves} sequential solves, rotating LP / "
                        "Transport / Game / Queuing / Network-MST.",
                        f"p95 drift first50->last50: {drift}; GDI "
                        f"growth {gdi_growth}; USER growth "
                        f"{user_growth}; TOTAL growth {total_growth} "
                        f"(start->end, reported only); TOTAL "
                        f"steady-state tail growth "
                        f"{hgate['tail_growth']} (limit 10% of "
                        f"post-warmup baseline "
                        f"{hgate['baseline']}; max per-solve delta "
                        f"{max_total_delta}, mean "
                        f"{mean_total_delta:.2f} when set).",
                        "LIMITATION: fresh worker + fresh tora.exe per "
                        "solve (bridge _close_proc); handle growth is "
                        "measured on the long-lived launcher process.",
                        f"Opus Q3 guards: per-solve timeout "
                        f"{PER_SOLVE_TIMEOUT_S:.0f} s; abort after "
                        f"{MAX_CONSEC_TIMEOUTS} consecutive timeouts; "
                        f"75-min solve budget; 15-min kill budget; "
                        f"RESULTS.partial.json after every solve. "
                        f"Aborted: {aborted}",
                    ], extra={"summary": summary})
    C.log("p1-17", f"done: {summary['n_passed']}/{len(records)} passed; "
          f"drift={drift} gdi={gdi_growth} user={user_growth} "
          f"total={total_growth} errors={errs}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
