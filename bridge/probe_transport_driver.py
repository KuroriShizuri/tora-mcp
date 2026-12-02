#!/usr/bin/env python3
"""Transport driver probe, automated on the Windows runner.

Unlike probe_transport_solve2.py (manual steps), this probe drives
the KNOWN 2x2 problem through the DRIVER's own path -- the exact
path the MCP tool solve_transportation takes:
  driver.solve_lp_file(path, module="Transportation model",
                       solve_mode="transport")
That path uses _solve_transport_submenu (Solve Problem -> Final
solution, no Algebraic level), skips the Go To Output Screen click,
reads TORA's own print file, parses the allocation table and
validates it (cost = sum amt*coeff, supply/demand balance).
PASS = status optimal, objective 60, validated in-run.

Problem: costs [[1,5],[4,2]], supply [10,20], demand [15,15],
optimum cost 60 at x=(10,0,5,15) (proven by TRANS-SOLVE2, run
46695005779).

Usage (Windows, inside bridge/):
  python probe_transport_driver.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-driver/):
  RESULTS.json, MANIFEST.md, TRANS-DRIVER.txt, TRANS-DRIVER-print.txt
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_problem import TransportProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "transport-driver")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")


def build() -> TransportProblem:
    return TransportProblem(
        title="Trans 2x2", source_names=["S1", "S2"],
        dest_names=["D1", "D2"], costs=[[1.0, 5.0], [4.0, 2.0]],
        supply=[10.0, 20.0], demand=[15.0, 15.0])


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-DRIVER", "file": os.path.basename(path),
                     "expected_optimum": 60.0}
    t0 = time.time()
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(path), module="Transportation model",
            solve_mode="transport")
        outcome["solved"] = True
        outcome["solution"] = {k: v for k, v in solved.items()
                               if k != "raw_text"}
        outcome["print_chars"] = len(solved.get("raw_text", ""))
        with open(os.path.join(OUTDIR, "TRANS-DRIVER-print.txt"),
                  "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "TRANS-DRIVER-print.txt"
        outcome["pass"] = bool(
            solved.get("status") == "optimal"
            and solved.get("objective_value") == 60.0)
    except ToraGuiStepError as e:
        outcome["solved"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        outcome["pass"] = False
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["solved"] = False
        outcome["error"] = repr(e)
        outcome["pass"] = False
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Transport driver probe — MANIFEST", "",
             "Known 2x2 via the driver's solve_mode=\"transport\" path",
             "(the MCP solve_transportation path). PASS = optimal,",
             "objective 60, validated in-run.", ""]
    lines.append("| Case | Solved | Status | Objective | Validated |")
    lines.append("|---|---|---|---|---|")
    for r in results:
        sol = r.get("solution", {})
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('solved') else 'NO'} | "
                     f"{sol.get('status', '-')} | "
                     f"{sol.get('objective_value', '-')} | "
                     f"{r.get('pass', False)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "TRANS-DRIVER.txt")
    build().to_file(path)
    results = [inspect(path, args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0 if results[0].get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
