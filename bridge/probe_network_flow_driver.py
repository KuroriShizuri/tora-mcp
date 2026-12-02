#!/usr/bin/env python3
"""Network Max Flow driver probe, automated on the Windows runner.

Unlike probe_network_flow_solve4.py (manual steps), this probe drives
the KNOWN 4-node Max Flow through the DRIVER's own path -- the exact
path the MCP tool solve_network takes:
  driver.solve_lp_file(path, module="Network models",
                       submodule="Flow", solve_mode="flow")
That path clicks Solve Problem (no submenu for Flow), clicks Go To
Output Screen on the format screen, selects the "Maximum flows"
output option, clicks All Iterations, reads TORA's own print file,
parses the max-flow value + flow matrix, and validates them against
an independent Edmonds-Karp recompute. PASS = status optimal, value
14.00, validated in-run.

Problem: capacities [[0,10,10,0],[0,0,2,4],[0,0,0,10],[0,0,0,0]],
max flow N1->N4 = 14 (proven by NETWORK-FLOW-SOLVE4, run 46783803452;
the binding cut {N1,N2,N3}|{N4} is 14, not the 16 of the
{N1,N2}|{N3,N4} cut).

Usage (Windows, inside bridge/):
  python probe_network_flow_driver.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/network-flow-driver/):
  RESULTS.json, MANIFEST.md, NETWORK-FLOW-DRIVER.txt,
  NETWORK-FLOW-DRIVER-print.txt
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_problem import NetworkProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "network-flow-driver")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")


def build() -> NetworkProblem:
    return NetworkProblem(
        title="Flow 4", subtype="flow",
        weights=[[0.0, 10.0, 10.0, 0.0],
                 [0.0, 0.0, 2.0, 4.0],
                 [0.0, 0.0, 0.0, 10.0],
                 [0.0, 0.0, 0.0, 0.0]])


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "NET-FLOW-DRIVER", "file": os.path.basename(path),
                     "expected_value": 14.0}
    t0 = time.time()
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(path), module="Network models",
            submodule="Flow", solve_mode="flow")
        outcome["solved"] = True
        outcome["solution"] = {k: v for k, v in solved.items()
                               if k != "raw_text"}
        outcome["print_chars"] = len(solved.get("raw_text", ""))
        with open(os.path.join(OUTDIR, "NETWORK-FLOW-DRIVER-print.txt"),
                  "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "NETWORK-FLOW-DRIVER-print.txt"
        outcome["pass"] = bool(
            solved.get("status") == "optimal"
            and solved.get("value") == 14.0
            and solved.get("flows") == [[0.0, 4.0, 10.0, 0.0],
                                        [0.0, 0.0, 0.0, 4.0],
                                        [0.0, 0.0, 0.0, 10.0],
                                        [0.0, 0.0, 0.0, 0.0]])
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
    lines = ["# Network Max Flow driver probe — MANIFEST", "",
             "Known 4-node max flow via the driver's",
             "solve_mode=\"flow\" path (the MCP solve_network",
             "subtype=\"flow\" path). PASS = optimal, value",
             "14.00, validated in-run.", ""]
    lines.append("| Case | Solved | Status | Value | Flows | Validated |")
    lines.append("|---|---|---|---|---|")
    for r in results:
        sol = r.get("solution", {})
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('solved') else 'NO'} | "
                     f"{sol.get('status', '-')} | "
                     f"{sol.get('value', '-')} | "
                     f"{sol.get('flows', '-')} | "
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
    path = os.path.join(OUTDIR, "NETWORK-FLOW-DRIVER.txt")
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
