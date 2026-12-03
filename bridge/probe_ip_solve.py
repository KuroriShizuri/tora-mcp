#!/usr/bin/env python3
"""IP solve probe, automated on the Windows runner.

The IP file format is now PROVEN (IP-GRID, run 46692094357:
header title=L5/nvars=L6/ncons=L7, data = (ncons+6)x(nvars+2)
rows row-major, file = 8 + (ncons+6)x(nvars+2) lines; the
IPProblem writer in tora_problem.py builds it and round-trips).
This probe asks whether the IP module SOLVES through the driver:
  BASELINE  — Reddy Mikks LP (control; must pass first, or the
              rig is broken)
  REDDY-IP  — the same Reddy Mikks problem as an IP (flags y/y):
              the LP optimum (3, 1.5) z=21 is fractional, so the
              B&B integer optimum must be (4, 0) z=20.

The driver runs solve_mode="ip": after "Solve Problem" the B&B
runs directly — no Algebraic / Final solution / Iterations
submenu (FASE-3-INTEGER §7) — and the result is read from
TORA's own print file, then validated (z = c.x + feasibility)
against the problem sent in.

Usage (Windows, inside bridge/):
  python probe_ip_solve.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/ip-solve/):
  RESULTS.json, MANIFEST.md, <case>-print.txt,
  <case>-failure.png (on failure)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from probe_format_variants import dump_dialogs, screenshot  # noqa: E402
from tora_problem import IPProblem, LPConstraint, LPProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "ip-solve")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE_IP = "Integer programming"


def build_cases() -> dict[str, object]:
    reddy_lp = LPProblem(
        title="Reddy Mikks", sense="Maximize",
        var_names=["Exterior", "Interior"], objective=[5.0, 4.0],
        constraints=[
            LPConstraint([6.0, 4.0], "<=", 24.0),
            LPConstraint([1.0, 2.0], "<=", 6.0),
            LPConstraint([-1.0, 1.0], "<=", 1.0),
            LPConstraint([0.0, 1.0], "<=", 2.0),
        ])
    reddy_ip = IPProblem(
        title="Reddy IP", sense="Maximize",
        var_names=["Exterior", "Interior"], objective=[5.0, 4.0],
        constraints=[
            LPConstraint([6.0, 4.0], "<=", 24.0),
            LPConstraint([1.0, 2.0], "<=", 6.0),
            LPConstraint([-1.0, 1.0], "<=", 1.0),
            LPConstraint([0.0, 1.0], "<=", 2.0),
        ])
    return {"BASELINE": reddy_lp, "REDDY-IP": reddy_ip}


EXPECT = {
    "BASELINE": {"status": "optimal", "z": 21.0,
                 "vars": {"Exterior": 3.0, "Interior": 1.5}},
    "REDDY-IP": {"status": "optimal", "z": 20.0,
                 "vars": {"Exterior": 4.0, "Interior": 0.0}},
}


def check_case(name: str, outcome: dict) -> dict:
    """Compare one outcome with its expectation.

    Returns {"pass": bool, "note": str, "expected": dict}. The
    "expected" value is recorded in the result so RESULTS.json
    is self-verifying (the extractor prints it; without it the
    evidence trail needs the probe source to check the
    assertion happened).
    """
    expect = EXPECT[name]
    if not outcome.get("solved"):
        return {"pass": False,
                "note": f"failed at {outcome.get('step', '?')}",
                "expected": expect}
    sol = outcome.get("solution", {})
    if sol.get("status") != expect["status"]:
        return {"pass": False,
                "note": f"status {sol.get('status')}, "
                        f"expected {expect['status']}",
                "expected": expect}
    z = sol.get("objective_value")
    if z is None or abs(z - expect["z"]) > 1e-6:
        return {"pass": False,
                "note": f"z={z}, expected {expect['z']}",
                "expected": expect}
    for k, v in expect["vars"].items():
        got = sol.get("variables", {}).get(k)
        if got is None or abs(got - v) > 1e-6:
            return {"pass": False,
                    "note": f"{k}={got}, expected {v}",
                    "expected": expect}
    return {"pass": True, "note": "matches expectation",
            "expected": expect}


def render_manifest(results: list[dict]) -> str:
    lines = [
        "# IP solve probe — MANIFEST",
        "",
        "Control: Reddy Mikks LP baseline (z=21, x1=3, x2=1.5) must",
        "pass first, or the rig is broken. REDDY-IP expects the B&B",
        "integer optimum (4, 0) z=20 — the LP optimum (3, 1.5) is",
        "fractional, so z=21 would mean the flags were ignored.",
        "",
        "| Case | Result | Note |",
        "|---|---|---|",
    ]
    for r in results:
        check = r.get("check", {})
        res = {True: "PASS", False: "FAIL", None: "OBSERVED"}.get(
            check.get("pass"), "?")
        lines.append(f"| {r['name']} | {res} | "
                     f"{(check.get('note', ''))} |")
    return "\n".join(lines) + "\n"


def run_one(name: str, problem, tora_path: str | None,
            workdir: str) -> dict:
    """Drive one case through TORA; record the outcome. Never raises."""
    from tora_driver import (ToraDriver, ToraGuiStepError,  # noqa: E402
                             validate_solution)
    path = os.path.join(OUTDIR, f"{name}.txt")
    problem.to_file(path)
    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": name, "file": os.path.basename(path),
                     "solved": False}
    t0 = time.time()
    try:
        kwargs = {"validate": False}
        if isinstance(problem, IPProblem):
            kwargs["module"] = MODULE_IP
            kwargs["solve_mode"] = "ip"
        solved = driver.solve_lp_file(os.path.abspath(path), **kwargs)
        outcome["solved"] = True
        outcome["solution"] = {k: solved.get(k) for k in
                               ("status", "objective_value", "variables")}
        if solved.get("status") == "optimal":
            try:
                validate_solution(problem, solved)
                outcome["validated"] = True
            except ValueError as e:
                outcome["validated"] = False
                outcome["validation_error"] = str(e)
        src = os.path.join(HERE, "tora-output-print.txt")
        if os.path.exists(src):
            shutil.copy(src, os.path.join(OUTDIR, f"{name}-print.txt"))
    except ToraGuiStepError as e:
        outcome["step"] = e.step
        outcome["error"] = (e.detail or "")[:1000]
        outcome["dialogs"] = (dump_dialogs(driver.proc.pid)
                              if driver.proc else [])
        shot = os.path.join(HERE, f"{name}-failure.png")
        screenshot(shot)
        outcome["screenshot"] = os.path.basename(shot)
    except Exception as e:  # noqa: BLE001 - record, don't crash the run
        outcome["step"] = "unexpected"
        outcome["error"] = repr(e)[:1000]
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    cases = build_cases()
    results = []
    for name, problem in cases.items():
        r = run_one(name, problem, args.tora_path, workdir)
        r["check"] = check_case(name, r)
        results.append(r)
        print(f"{name}: {r['check']}")
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    baseline = results[0]
    if baseline["check"].get("pass") is not True:
        print("BASELINE FAILED — rig broken, aborting")
        return 1
    if any(r["check"].get("pass") is False for r in results):
        print("SOME CASES FAILED")
        return 1
    print("ALL CASES PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
