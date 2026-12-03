#!/usr/bin/env python3
"""P1 case 16 — Cold vs warm timing (Opus Q2 P1).

10 cold fresh-runner calls + 30 warm calls, all LP Reddy Mikks
(z=21). Cold = one solve in a FRESH python process (subprocess
--one); warm = sequential solves in this process. Reports p50, p95,
max per step. FAIL if cold p95 total exceeds 60% of the 120 s blind
timeout (72 s), or any cold call falls back. This answers the
27.2 s (MCP cold) vs 12.59 s (standalone warm) question per step.

NOTE on "warm": the bridge spawns a FRESH worker + fresh tora.exe
per solve (_close_proc: no process reuse), so warm here means warm
OS / Python-import / printer caches only — never the same TORA
instance answering twice.

Usage (Windows):
  python probe_p1_16_coldwarm.py --outdir <dir> --tora-path <exe>
  python probe_p1_16_coldwarm.py --one --slot cold-3 --outdir <dir>
      --tora-path <exe>   (single cold call; writes <dir>/cold-3.json)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402

BLIND_TIMEOUT_S = 120.0
COLD_P95_LIMIT_S = 0.6 * BLIND_TIMEOUT_S  # 72 s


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
    if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
        errs.append(f"orphans: {rec['orphans']}")
    rec["errors"] = errs
    rec["passed"] = not errs
    with open(os.path.join(outdir, f"{slot}.json"), "w",
              encoding="utf-8") as f:
        json.dump(rec, f, indent=2, default=str)
    C.log("p1-16", f"{slot}: passed={rec['passed']} "
          f"total_s={rec['total_s']} errors={errs}")
    return 0 if rec["passed"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--one", action="store_true")
    ap.add_argument("--slot", default="cold-1")
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_16_coldwarm is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    if ns.one:
        return one_solve(ns.slot, ns.outdir, tora_path, workdir)
    # ---- main: 10 cold (fresh processes) + 30 warm (in-process).
    cold, warm = [], []
    for i in range(1, 11):
        slot = f"cold-{i}"
        out = os.path.join(ns.outdir, f"{slot}.json")
        r = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--one",
             "--slot", slot, "--outdir", ns.outdir,
             "--tora-path", tora_path, "--workdir", workdir],
            capture_output=True, text=True, timeout=300)
        print(r.stdout, end="")
        if r.stderr:
            print(r.stderr, end="")
        if os.path.exists(out):
            with open(out, encoding="utf-8") as f:
                cold.append(json.load(f))
        else:
            cold.append({"tag": slot, "passed": False,
                         "total_s": None,
                         "error": f"cold subprocess exit {r.returncode} "
                                  f"with no {slot}.json"})
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    try:
        for i in range(1, 31):
            slot = f"warm-{i}"
            rec = C.run_silent(slot, problem=C.lp_reddy(),
                               module="Linear Programming",
                               solve_mode="lp",
                               workdir=os.path.join(workdir,
                                                    f"work-{slot}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            errs = C.silent_clean(rec)
            v = rec["parsed"].get("objective_value")
            if v is None or abs(v - 21.0) > 0.01:
                errs.append(f"objective_value: TORA {v} != 21.0")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            warm.append(rec)
            C.log("p1-16", f"{slot}: passed={rec['passed']} "
                  f"total_s={rec['total_s']} errors={errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass

    def per_step(recs):
        names = set()
        for r in recs:
            names.update((r.get("steps_s") or {}).keys())
            names.update((r.get("timings") or {}).keys())
        out = {}
        for name in sorted(names):
            xs = []
            for r in recs:
                v = (r.get("steps_s") or {}).get(name)
                if v is None:
                    v = (r.get("timings") or {}).get(name)
                if v is not None:
                    xs.append(float(v))
            if xs:
                out[name] = C.stats(xs)
        return out

    cold_tot = [r["total_s"] for r in cold if r.get("total_s") is not None]
    warm_tot = [r["total_s"] for r in warm if r.get("total_s") is not None]
    summary = {
        "cold": {"n": len(cold), "total_s": C.stats(cold_tot),
                 "per_step": per_step(cold),
                 "passed": sum(1 for r in cold if r.get("passed")),
                 "any_fallback": any(r.get("fallback") is not None
                                     for r in cold)},
        "warm": {"n": len(warm), "total_s": C.stats(warm_tot),
                 "per_step": per_step(warm),
                 "passed": sum(1 for r in warm if r.get("passed")),
                 "any_fallback": any(r.get("fallback") is not None
                                     for r in warm)},
        "cold_p95_limit_s": COLD_P95_LIMIT_S,
        "blind_timeout_s": BLIND_TIMEOUT_S,
    }
    errs = []
    if summary["cold"]["total_s"]["p95"] is not None and \
            summary["cold"]["total_s"]["p95"] > COLD_P95_LIMIT_S:
        errs.append(f"cold p95 total "
                    f"{summary['cold']['total_s']['p95']}s > "
                    f"60% of blind timeout ({COLD_P95_LIMIT_S}s)")
    if summary["cold"]["any_fallback"]:
        errs.append("a cold call fell back to visible")
    if summary["cold"]["passed"] != len(cold):
        errs.append(f"cold passed {summary['cold']['passed']}/{len(cold)}")
    if summary["warm"]["passed"] != len(warm):
        errs.append(f"warm passed {summary['warm']['passed']}/{len(warm)}")
    summary["errors"] = errs
    summary["passed"] = not errs
    records = ([{**r, "kind": "cold"} for r in cold]
               + [{**r, "kind": "warm"} for r in warm])
    C.write_results(ns.outdir, 16, "Cold vs warm timing", records,
                    ["10 cold fresh-process calls + 30 warm calls, "
                     "LP Reddy Mikks (z=21).",
                     f"Cold p95 total {summary['cold']['total_s']['p95']}s "
                     f"(limit {COLD_P95_LIMIT_S}s = 60% of "
                     f"{BLIND_TIMEOUT_S}s blind timeout).",
                     "Warm = warm OS/Python/printer caches only: the "
                     "bridge spawns a fresh worker + fresh tora.exe "
                     "per solve (no process reuse)."],
                    extra={"summary": summary})
    C.log("p1-16", f"cold total {summary['cold']['total_s']} warm total "
          f"{summary['warm']['total_s']} errors={errs}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
