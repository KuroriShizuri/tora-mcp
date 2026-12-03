#!/usr/bin/env python3
"""P1 case 13 — Games with no saddle point (Opus Q2 P1).

  13a [[3,-1],[-2,1]]: v=1/7, row (3/7, 4/7), col (2/7, 5/7)
  13b rock-paper-scissors [[0,-1,1],[1,0,-1],[-1,1,0]]: v=0,
      uniform strategies; degenerate, has negative entries
  13c 3x3 [[3,1,1],[1,2,2],[0,0,0]]: v=5/3. Row A3 is strictly
      dominated by A1; B2/B3 are identical columns, so B has a
      continuum of optimal mixes. Validated with the Nash check,
      NOT by comparing strategies exactly.

Usage (Windows): python probe_p1_13_game.py --outdir <dir>
  --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402
from tora_problem import GameProblem  # noqa: E402

ARMS = [
    ("13a-nosaddle-2x2", [[3.0, -1.0], [-2.0, 1.0]], 1.0 / 7.0,
     {"A1": 3 / 7, "A2": 4 / 7}, {"B1": 2 / 7, "B2": 5 / 7}),
    ("13b-rps", [[0.0, -1.0, 1.0], [1.0, 0.0, -1.0],
                 [-1.0, 1.0, 0.0]], 0.0,
     {"A1": 1 / 3, "A2": 1 / 3, "A3": 1 / 3},
     {"B1": 1 / 3, "B2": 1 / 3, "B3": 1 / 3}),
    ("13c-dominated-multi", [[3.0, 1.0, 1.0], [1.0, 2.0, 2.0],
                             [0.0, 0.0, 0.0]], 5.0 / 3.0,
     None, None),  # Nash check only — strategies are non-unique
]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_13_game is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    try:
        for tag, payoffs, v_exp, a_exp, b_exp in ARMS:
            prob = GameProblem(title=f"Game {tag}", payoffs=payoffs)
            rec = C.run_silent(tag, problem=prob,
                               module="Zero-Sum Games",
                               solve_mode="game",
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path,
                               user_hwnd=user_hwnd)
            rec["expected_v"] = v_exp
            errs = C.silent_clean(rec)
            p = rec["parsed"]
            v = p.get("value")
            if v is None or abs(v - v_exp) > 0.01:
                errs.append(f"value: TORA {v} != expected {v_exp}")
            errs += C.nash_check(payoffs, v, p.get("a_mix", {}),
                                 p.get("b_mix", {}))
            if a_exp is not None:
                for k, want in a_exp.items():
                    got = (p.get("a_mix") or {}).get(k)
                    # Opus fix #2, Failure 7 (preferred method):
                    # TORA's mix must be within 0.5*10^-k per
                    # component of the exact mix (k=2 decimals).
                    if got is None or abs(got - want) > 0.005 + 1e-9:
                        errs.append(f"row mix {k}: TORA {got} != "
                                    f"expected {want:.4f}")
            if b_exp is not None:
                for k, want in b_exp.items():
                    got = (p.get("b_mix") or {}).get(k)
                    if got is None or abs(got - want) > 0.005 + 1e-9:
                        errs.append(f"col mix {k}: TORA {got} != "
                                    f"expected {want:.4f}")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            records.append(rec)
            C.log("p1-13", f"{tag}: passed={rec['passed']} v={v} "
                  f"(exp {v_exp}) total_s={rec['total_s']} "
                  f"errors={errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    C.write_results(ns.outdir, 13, "Games with no saddle point",
                    records, [
                        "13a/13b: value + exact mixes checked; "
                        "13c: Nash check only (dominated row A3, "
                        "identical B columns -> non-unique B mix).",
                        "Negative payoffs present in 13a/13b.",
                    ])
    return 0 if all(r.get("passed") for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
