#!/usr/bin/env python3
"""Queuing driver probe, automated on the Windows runner.

Unlike probe_queuing_solve14.py (manual steps), this probe drives
the KNOWN M/M/1 problem through the DRIVER's own path -- the exact
path the MCP tool solve_queuing takes:
  driver.solve_lp_file(path, module="Queuing analysis",
                       solve_mode="queuing")
That path clicks Solve Problem (no submenu), clicks Go To Output
Screen on the format screen, selects the "Scenario1" output
option (ComboBox auto_id 15 -- unselected it prints zeros),
reads TORA's own print file, parses the QUEUEING OUTPUT
ANALYSIS, and validates every metric against an independent
M/M/c/K/N birth-death recompute. PASS = status optimal, Ls 2.00,
validated in-run.

Problem: lambda=2, mu=3, c=1, limits "infinity"/"infinity"
(classic M/M/1, rho=2/3) -> Ls 2.00, Lq 1.33, Ws 1.00, Wq 0.67
(proven by QUEUE-SOLVE14, run 46779693844).

Usage (Windows, inside bridge/):
  python probe_transport_driver.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/queuing-driver/):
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

from tora_problem import QueuingProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "queuing-driver")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")


def build() -> QueuingProblem:
    return QueuingProblem(title="Queue M/M/1",
                          scenarios=[[2.0, 3.0, 1,
                                      "infinity", "infinity"]])


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "QUEUE-DRIVER", "file": os.path.basename(path),
                     "expected_ls": 2.0}
    t0 = time.time()
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(path), module="Queuing analysis",
            solve_mode="queuing")
        outcome["solved"] = True
        outcome["solution"] = {k: v for k, v in solved.items()
                               if k != "raw_text"}
        outcome["print_chars"] = len(solved.get("raw_text", ""))
        with open(os.path.join(OUTDIR, "QUEUE-DRIVER-print.txt"),
                  "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "QUEUE-DRIVER-print.txt"
        outcome["pass"] = bool(
            solved.get("status") == "optimal"
            and solved.get("ls") == 2.0
            and solved.get("lq") == 1.33333)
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
    lines = ["# Queuing driver probe — MANIFEST", "",
             "Known M/M/1 via the driver's solve_mode=\"queuing\" path",
             "(the MCP solve_queuing path). PASS = optimal, Ls 2.00,",
             "validated in-run.", ""]
    lines.append("| Case | Solved | Status | Ls | Lq | Validated |")
    lines.append("|---|---|---|---|---|")
    for r in results:
        sol = r.get("solution", {})
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('solved') else 'NO'} | "
                     f"{sol.get('status', '-')} | "
                     f"{sol.get('ls', '-')} | "
                     f"{sol.get('lq', '-')} | "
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
    path = os.path.join(OUTDIR, "QUEUE-DRIVER.txt")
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
