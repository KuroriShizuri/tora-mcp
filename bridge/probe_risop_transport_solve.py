#!/usr/bin/env python3
"""Risop AMDK transport solve probe, automated on the Windows runner.

Solves the user's OWN Risop journal problem (AMDK distribution,
CV. Prasarana Fortuna Prima, Dewi dkk. 2019, docx Tabel 1.1) through
the DRIVER's own path -- the exact path the MCP tool
solve_transportation takes:
  driver.solve_lp_file(path, module="Transportation model",
                       solve_mode="transport")
PASS = status optimal, objective Rp1,631,128 (the journal's optimum,
verified by HiGHS in the journal), validated in-run by the driver's
own validate_transport.

Problem: 3 sources x 11 destinations, BALANCED (total 10,275 dus).
Sources: KL 1293, KA 4764, MA 4218. Destinations: TB 100, TS 450,
TC 272, TM 90, CM 65, SJ 1205, SW 705, SM 450, TA 457, TK 255,
D (dummy) 6226. Costs Rp/dus; M = forbidden route (Big-M = 1,000,000).
Expected optimal allocations (journal Tabel 3.2):
  KL: TB 100, TS 450, TC 272, TM 90, CM 65, D 316
  KA: SJ 1205, SM 450, TK 255, D 2854
  MA: SW 705, TA 457, D 3056

Usage (Windows, inside bridge/):
  python probe_risop_transport_solve.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/risop-transport/):
  RESULTS.json, MANIFEST.md, RISOP-TRANSPORT.txt,
  RISOP-TRANSPORT-print.txt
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

OUTDIR = os.path.join(HERE, "experiments", "risop-transport")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

BIG_M = 1000000.0
EXPECTED_OBJECTIVE = 1631128.0

EXPECTED_ALLOCATIONS = {
    ("KL", "TB"): 100.0, ("KL", "TS"): 450.0, ("KL", "TC"): 272.0,
    ("KL", "TM"): 90.0, ("KL", "CM"): 65.0, ("KL", "D"): 316.0,
    ("KA", "SJ"): 1205.0, ("KA", "SM"): 450.0, ("KA", "TK"): 255.0,
    ("KA", "D"): 2854.0,
    ("MA", "SW"): 705.0, ("MA", "TA"): 457.0, ("MA", "D"): 3056.0,
}


def build() -> TransportProblem:
    return TransportProblem(
        title="AMDK Transport",
        source_names=["KL", "KA", "MA"],
        dest_names=["TB", "TS", "TC", "TM", "CM", "SJ", "SW", "SM",
                    "TA", "TK", "D"],
        costs=[
            [17.0, 27.0, 82.0, 7333.0, 6250.0,
             BIG_M, BIG_M, BIG_M, BIG_M, BIG_M, 0.0],
            [BIG_M, BIG_M, BIG_M, BIG_M, BIG_M,
             18.0, 352.0, 520.0, 278.0, 507.0, 0.0],
            [BIG_M, BIG_M, BIG_M, BIG_M, BIG_M,
             457.0, 73.0, 600.0, 202.0, 694.0, 0.0],
        ],
        supply=[1293.0, 4764.0, 4218.0],
        demand=[100.0, 450.0, 272.0, 90.0, 65.0, 1205.0, 705.0,
                450.0, 457.0, 255.0, 6226.0])


def compare_allocations(allocations: list[dict]) -> dict:
    """Compare parsed allocations against the journal's Tabel 3.2.

    Zero allocations are ignored (TORA may print degenerate 0 cells).
    Returns {"match": bool, "mismatches": [str, ...]}.
    """
    actual: dict[tuple[str, str], float] = {}
    for a in allocations or []:
        amt = float(a.get("amount", 0.0))
        if amt > 0.01:
            actual[(a.get("source"), a.get("dest"))] = amt
    mismatches: list[str] = []
    for key, exp in EXPECTED_ALLOCATIONS.items():
        got = actual.get(key)
        if got is None:
            mismatches.append(f"missing {key[0]}->{key[1]} "
                              f"(expected {exp})")
        elif abs(got - exp) > 0.01:
            mismatches.append(f"{key[0]}->{key[1]}: got {got}, "
                              f"expected {exp}")
    for key, got in actual.items():
        if key not in EXPECTED_ALLOCATIONS:
            mismatches.append(f"unexpected {key[0]}->{key[1]}: {got}")
    return {"match": not mismatches, "mismatches": mismatches}


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "RISOP-TRANSPORT",
                     "file": os.path.basename(path),
                     "expected_objective": EXPECTED_OBJECTIVE}
    t0 = time.time()
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(path), module="Transportation model",
            solve_mode="transport")
        outcome["solved"] = True
        outcome["solution"] = {k: v for k, v in solved.items()
                               if k != "raw_text"}
        outcome["print_chars"] = len(solved.get("raw_text", ""))
        with open(os.path.join(OUTDIR, "RISOP-TRANSPORT-print.txt"),
                  "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "RISOP-TRANSPORT-print.txt"
        obj = solved.get("objective_value")
        outcome["objective_matches_journal"] = bool(
            obj is not None and abs(obj - EXPECTED_OBJECTIVE) <= 0.01)
        outcome["allocations_check"] = compare_allocations(
            solved.get("allocations", []))
        outcome["pass"] = bool(
            solved.get("status") == "optimal"
            and outcome["objective_matches_journal"]
            and outcome["allocations_check"]["match"])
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
    lines = ["# Risop AMDK transport solve — MANIFEST", "",
             "The user's own Risop journal problem (AMDK, CV. Prasarana",
             "Fortuna Prima, Dewi dkk. 2019, Tabel 1.1) through the",
             "driver's solve_mode=\"transport\" path (the MCP",
             "solve_transportation path). PASS = optimal, objective",
             "Rp1,631,128 (journal optimum, HiGHS-verified), allocations",
             "matching journal Tabel 3.2, validated in-run.", ""]
    for r in results:
        sol = r.get("solution", {})
        lines.append(f"- pass: {r.get('pass')}, solved: "
                     f"{r.get('solved')}, status: {sol.get('status')}, "
                     f"objective: {sol.get('objective_value')}, "
                     f"expected: {r.get('expected_objective')}, "
                     f"allocations match journal: "
                     f"{r.get('allocations_check', {}).get('match')}, "
                     f"seconds: {r.get('seconds')}")
        if r.get("allocations_check", {}).get("mismatches"):
            lines.append("  mismatches: "
                         + "; ".join(r["allocations_check"]["mismatches"]))
        if r.get("error"):
            lines.append(f"  error: {r['error']}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "RISOP-TRANSPORT.txt")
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
