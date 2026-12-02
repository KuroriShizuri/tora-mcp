#!/usr/bin/env python3
"""Network driver probe (MST), automated on the Windows runner.

Unlike probe_network_solve4.py (manual steps), this probe drives
the KNOWN 4-node MST through the DRIVER's own path -- the exact
path the MCP tool solve_network takes:
  driver.solve_lp_file(path, module="Network models",
                       submodule="Spanning", solve_mode="network")
That path clicks Solve Problem (no submenu for MST), clicks Go To
Output Screen on the format screen, dismisses the 'Optimum'
dialog (driver _dismiss_modal_dialogs), reads TORA's own print
file, parses the MST length + edges, and validates them against
an independent Kruskal recompute. PASS = status optimal, length
6.00, validated in-run.

Problem: weights [[0,1,4,3],[1,0,2,5],[4,2,0,6],[3,5,6,0]], MST
edges 1-2 (1), 2-3 (2), 1-4 (3), length 6 (proven by NET-SOLVE4,
run 46773444052).

Usage (Windows, inside bridge/):
  python probe_transport_driver.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/network-driver/):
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

from tora_problem import NetworkProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "network-shortest-driver")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")


def build() -> NetworkProblem:
    return NetworkProblem(
        title="Shortest 4", subtype="shortest",
        weights=[[0.0, 1.0, 10.0, 10.0],
                 [1.0, 0.0, 1.0, 10.0],
                 [10.0, 1.0, 0.0, 1.0],
                 [10.0, 10.0, 1.0, 0.0]])


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "NET-SHORTEST-DRIVER", "file": os.path.basename(path),
                     "expected_distance": 3.0}
    t0 = time.time()
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(path), module="Network models",
            submodule="Shortest", solve_mode="shortest",
            from_node=1, to_node=4)
        outcome["solved"] = True
        outcome["solution"] = {k: v for k, v in solved.items()
                               if k != "raw_text"}
        outcome["print_chars"] = len(solved.get("raw_text", ""))
        with open(os.path.join(OUTDIR, "NETWORK-SHORTEST-DRIVER-print.txt"),
                  "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "NETWORK-SHORTEST-DRIVER-print.txt"
        outcome["pass"] = bool(
            solved.get("status") == "optimal"
            and solved.get("distance") == 3.0
            and solved.get("route") == [1, 2, 3, 4])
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
    lines = ["# Network Shortest Route driver probe (Floyd) — MANIFEST", "",
             "Known 4-node shortest route via the driver's",
             "solve_mode=\"shortest\" path (the MCP solve_network",
             "subtype=\"shortest\" path). PASS = optimal, distance",
             "3.00 via 1-2-3-4, validated in-run.", ""]
    lines.append("| Case | Solved | Status | Distance | Route | Validated |")
    lines.append("|---|---|---|---|---|")
    for r in results:
        sol = r.get("solution", {})
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('solved') else 'NO'} | "
                     f"{sol.get('status', '-')} | "
                     f"{sol.get('distance', '-')} | "
                     f"{sol.get('route', '-')} | "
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
    path = os.path.join(OUTDIR, "NETWORK-SHORTEST-DRIVER.txt")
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
