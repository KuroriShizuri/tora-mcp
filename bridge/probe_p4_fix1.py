#!/usr/bin/env python3
"""P4 fix-1 — Focus-thief IDENTIFICATION probe (Opus fix #2, Failure 1).

6 LP solves (Reddy Mikks, z=21 — the case that stole in v3) in one
process, warm, via C.run_silent (strategy e3, no visible fallback).
This probe's purpose is IDENTIFICATION, not passing: exit 0 iff at
least one steal was observed AND identified with full thief detail
(HWND + class + title + PID + the step interval its timestamp falls
in). A run with 0 steals exits 1 ("nothing to identify" — either
re-run more solves or the leaking path is already gone).

v3 fingerprint hunted: steals_poll50=1, flash_s 10.5-21 s,
steals_winevent=0, flash_count=0, correct answer, no fallback; one
contiguous off-Notepad run per solve from ~3.5-6 s in until solve
end; warm 30/30 flash vs cold 7/10 clean. Prime suspects (NOT yet
proven — this probe decides): (1) the launcher-side printer-setup
PowerShell (subprocess.run, no creationflags) spawned per solve by
the driver's background warmup on the DEFAULT desktop; (2) the
worker console window (CreateProcessW flags 0, no CREATE_NO_WINDOW)
landing on the default desktop. The v3 detector gap was
pid-filtered classification — the bridge now records EVERY
foreground event regardless of pid (foreign_foreground_events) and
run_silent preserves the full steal entries + winevent raw events +
step timeline, so the thief cannot hide behind a non-TORA pid.

Usage (Windows):
  python probe_p4_fix1.py --outdir <dir> --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402

N_SOLVES = 6
SUSPECT_IMAGES = ("conhost.exe", "powershell.exe", "python.exe",
                  "taskkill.exe", "tora.exe")


def _tasklist_snapshot():
    """{image: [pids]} for the suspect images, via tasklist CSV."""
    out = {}
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, timeout=30)
        for row in csv.reader(io.StringIO(r.stdout)):
            if len(row) >= 2:
                img, pid = row[0].strip().lower(), row[1].strip()
                if img in SUSPECT_IMAGES:
                    out.setdefault(img, []).append(pid)
    except Exception as e:
        out = {"error": repr(e)}
    return out


def _top_windows(w32):
    """[(hwnd, pid, class, title)] for all top-level windows."""
    import ctypes
    user32 = w32["user32"]
    out = []

    @ts._WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        try:
            out.append((hwnd, ts._w32_pid(user32, hwnd),
                        ts._w32_class(user32, hwnd),
                        ts._w32_text(user32, hwnd)[:80]))
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, None)
    return out


def _step_for(timeline, t):
    """Step name whose [t0, t1] interval contains t (t1 None =
    open-ended); None when outside every interval."""
    for e in timeline or []:
        t0, t1 = e.get("t0"), e.get("t1")
        if t0 is None:
            continue
        if t >= t0 and (t1 is None or t <= t1):
            return e.get("step")
    return None


def _identify(rec):
    """Thief identifications for one record: one per sampler steal
    entry, with the step from the worker timeline + the nearest
    foreign winevent event. Complete iff HWND + class + PID +
    step are all present."""
    found = []
    tl = rec.get("step_timeline") or []
    foreign = rec.get("winevent_raw") or []
    foreign = [e for e in foreign
               if e.get("kind") in ("foreign", "steal", "flash")]
    for s in rec.get("steals_detail") or []:
        t = s.get("t")
        step = s.get("step") or _step_for(tl, t)
        nearest = None
        if t is not None and foreign:
            nearest = min(foreign,
                          key=lambda e: abs((e.get("t") or 0) - t))
        found.append({
            "t": t, "step": step,
            "fg_hwnd": s.get("fg_hwnd"), "fg_pid": s.get("fg_pid"),
            "fg_class": s.get("fg_class"),
            "fg_title": s.get("fg_title"),
            "nearest_foreign_winevent": nearest,
            "complete": bool(s.get("fg_hwnd") is not None
                             and s.get("fg_pid") is not None
                             and s.get("fg_class")
                             and step is not None),
        })
    return found


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p4_fix1 is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    snaps = {"start": {"tasklist": _tasklist_snapshot(),
                       "windows": _top_windows(w32)}}
    try:
        for i in range(1, N_SOLVES + 1):
            tag = f"p4-{i:02d}-reddy"
            rec = C.run_silent(tag, problem=C.lp_reddy(),
                               module="Linear Programming",
                               solve_mode="lp",
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path,
                               user_hwnd=user_hwnd)
            v = rec["parsed"].get("objective_value")
            if v is None or abs(v - 21.0) > 0.01:
                rec.setdefault("errors", []).append(
                    f"objective_value: TORA {v} != 21.0")
            rec["thieves"] = _identify(rec)
            rec["passed"] = bool(rec["thieves"]) and all(
                t["complete"] for t in rec["thieves"])
            records.append(rec)
            C.log("p4-fix1", f"{tag}: z={v} "
                  f"steals_poll50={rec['steals_poll50']} "
                  f"flash_s={rec['flash_s']} "
                  f"foreign_fg={rec.get('foreign_fg_winevent')} "
                  f"thieves={rec['thieves']}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    snaps["end"] = {"tasklist": _tasklist_snapshot(),
                    "windows": _top_windows(w32)}
    n_steals = sum(len(r.get("thieves") or []) for r in records)
    n_complete = sum(1 for r in records for t in r.get("thieves") or []
                     if t["complete"])
    identified = n_steals > 0 and n_complete == n_steals
    notes = [
        "F1 identification probe: 6 warm Reddy LP solves (z=21).",
        "Exit 0 iff >=1 steal observed AND every steal identified "
        "with HWND + class + title + PID + step interval.",
        f"Steals observed: {n_steals}; fully identified: {n_complete}.",
        "Prime suspects: launcher printer-setup PowerShell "
        "(no creationflags, default desktop) vs worker console "
        "window (CreateProcessW flags 0). The evidence decides; "
        "nothing is deleted on the strength of this probe alone.",
    ]
    C.write_results(ns.outdir, "p4-fix1",
                    "Focus-thief identification (Opus fix #2 F1)",
                    records, notes,
                    extra={"identified": identified,
                           "n_steals": n_steals,
                           "n_identified": n_complete,
                           "snapshots": snaps})
    C.log("p4-fix1", f"done: steals={n_steals} "
          f"identified={n_complete} -> identified={identified}")
    return 0 if identified else 1


if __name__ == "__main__":
    sys.exit(main())
