#!/usr/bin/env python3
"""LP generalization probe, automated on the Windows runner.

The e2e proof covers ONE problem (Reddy Mikks, Maximize, 2 vars,
4 constraints, optimal). This probe asks whether the bridge holds
for the LP cases an AI agent will actually meet:
  MINIMIZE   — same Reddy Mikks, Minimize (expect z=0 at x=0,0)
  INFEASIBLE — contradictory constraints (expect status infeasible)
  UNBOUNDED  — maximize with an unbounded direction (expect unbounded)
  SIZE3      — 3 vars, 3 constraints (expect x=1,2,3, z=6)
  INTFLAG    — 1 var with the integer flag "y" (OBSERVED ONLY:
               z=1.5 means the LP module ignores the flag,
               z=1.0 means it respects it)

Each case is built from structured data (tora_problem.py), opened
in the REAL TORA through the GUI, solved, and read from TORA's own
print file. The baseline (Reddy Mikks) runs first as a control;
the script exits 1 only when the baseline fails.

L2 note: the writer's default L2 ("5", from the Reddy file) is
overridden per case to ncons+1, per the old L2 hypothesis. The
format experiment (run 46678761531) PROVED L2 inert (1 and 9 both
solved same), so the overrides are shape variety only, not load
requirements. L6 is now derived from nvars by the writer (PROVEN).

Usage (Windows, inside bridge/):
  python probe_lp_general.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/lp-general/):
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
from tora_problem import LPConstraint, LPProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "lp-general")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")


def build_cases() -> dict[str, LPProblem]:
    """Case name -> problem.

    Round 1 (run 46679500514): BASELINE + MINIMIZE passed; SIZE3
    failed because the writer wrote a stale L6="2" default for a
    3-var problem — L6 = nvars is now PROVEN (format experiment run
    46678761531) and the writer derives it, so SIZE3 needs no
    override. INTFLAG (1 var, flag "y") failed with an input-data
    error despite a correct L6 — round 2 isolates whether the "y"
    flag (INTFLAG_N) or the 1-var shape (INTFLAG_2VAR) is the cause.
    L2 overrides are kept for shape variety; L2 is PROVEN inert.
    """
    reddy = LPProblem(
        title="Reddy Mikks", sense="Minimize",
        var_names=["Exterior", "Interior"], objective=[5.0, 4.0],
        constraints=[
            LPConstraint([6.0, 4.0], "<=", 24.0),
            LPConstraint([1.0, 2.0], "<=", 6.0),
            LPConstraint([-1.0, 1.0], "<=", 1.0),
            LPConstraint([0.0, 1.0], "<=", 2.0),
        ])
    infeasible = LPProblem(
        title="Infeasible test", sense="Maximize",
        var_names=["A", "B"], objective=[1.0, 1.0],
        constraints=[
            LPConstraint([1.0, 0.0], "<=", 1.0),
            LPConstraint([1.0, 0.0], ">=", 2.0),
            LPConstraint([0.0, 1.0], "<=", 5.0),
        ], l2="4")
    unbounded = LPProblem(
        title="Unbounded test", sense="Maximize",
        var_names=["A", "B"], objective=[1.0, 1.0],
        constraints=[LPConstraint([0.0, 1.0], "<=", 1.0)],
        l2="2")
    size3 = LPProblem(
        title="Three var test", sense="Maximize",
        var_names=["A", "B", "C"], objective=[1.0, 1.0, 1.0],
        constraints=[
            LPConstraint([1.0, 0.0, 0.0], "<=", 1.0),
            LPConstraint([0.0, 1.0, 0.0], "<=", 2.0),
            LPConstraint([0.0, 0.0, 1.0], "<=", 3.0),
        ], l2="4")
    intflag = LPProblem(
        title="Integer flag test", sense="Maximize",
        var_names=["X"], objective=[1.0],
        constraints=[LPConstraint([2.0], "<=", 3.0)],
        integer_flags=["y"], l2="2", l6="1")
    intflag_n = LPProblem(
        title="Integer flag n test", sense="Maximize",
        var_names=["X"], objective=[1.0],
        constraints=[LPConstraint([2.0], "<=", 3.0)],
        integer_flags=["n"], l2="2")
    intflag_2var = LPProblem(
        title="Integer flag 2var test", sense="Maximize",
        var_names=["X", "Y"], objective=[1.0, 1.0],
        constraints=[LPConstraint([2.0, 1.0], "<=", 3.0)],
        integer_flags=["y", "n"], l2="2")
    return {"MINIMIZE": reddy, "INFEASIBLE": infeasible,
            "UNBOUNDED": unbounded, "SIZE3": size3, "INTFLAG": intflag,
            "INTFLAG_N": intflag_n, "INTFLAG_2VAR": intflag_2var}


EXPECT = {
    "MINIMIZE": {"status": "optimal", "z": 0.0,
                 "vars": {"Exterior": 0.0, "Interior": 0.0}},
    "INFEASIBLE": {"status": "infeasible"},
    "UNBOUNDED": {"status": "unbounded"},
    "SIZE3": {"status": "optimal", "z": 6.0,
              "vars": {"A": 1.0, "B": 2.0, "C": 3.0}},
    "INTFLAG": None,  # observed only, no assertion
    "INTFLAG_N": {"status": "optimal", "z": 1.5, "vars": {"X": 1.5}},
    # INTFLAG_2VAR observed only: z=1.5 means the LP module ignores
    # the "y" flag (LP optimum x1=1.5, x2=0); z=2.0 means it respects
    # it (x1=1 integer, x2=1).
    "INTFLAG_2VAR": None,
}


def check_case(name: str, outcome: dict) -> dict:
    """Compare one outcome with its expectation.

    Returns {"pass": True/False/None, "note": str}. None means
    "observed, no assertion" (INTFLAG).
    """
    expect = EXPECT[name]
    if not outcome.get("solved"):
        return {"pass": False,
                "note": f"failed at {outcome.get('step', '?')}"}
    sol = outcome.get("solution", {})
    if expect is None:
        return {"pass": None,
                "note": f"observed z={sol.get('objective_value')}, "
                        f"vars={sol.get('variables')}"}
    if sol.get("status") != expect["status"]:
        return {"pass": False,
                "note": f"status {sol.get('status')}, "
                        f"expected {expect['status']}"}
    if "z" in expect:
        z = sol.get("objective_value")
        if z is None or abs(z - expect["z"]) > 1e-6:
            return {"pass": False,
                    "note": f"z={z}, expected {expect['z']}"}
        for k, v in expect["vars"].items():
            got = sol.get("variables", {}).get(k)
            if got is None or abs(got - v) > 1e-6:
                return {"pass": False,
                        "note": f"{k}={got}, expected {v}"}
    return {"pass": True, "note": "matches expectation"}


def render_manifest(results: list[dict]) -> str:
    lines = [
        "# LP generalization probe — MANIFEST",
        "",
        "Control: Reddy Mikks baseline (z=21, x1=3, x2=1.5) must pass "
        "first, or the rig is broken.",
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


def run_one(name: str, problem: LPProblem, tora_path: str | None,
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
        solved = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False)
        outcome["solved"] = True
        outcome["solution"] = {k: solved.get(k) for k in
                               ("status", "objective_value", "variables")}
        # Second check where it applies: the printed numbers must
        # be self-consistent with the problem sent in.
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
        driver.close()
    outcome["seconds"] = round(time.time() - t0, 1)
    outcome["check"] = check_case(name, outcome)
    print(f"[{outcome['check']['pass']}] {name} "
          f"({outcome['seconds']}s): {outcome['check']['note']}")
    return outcome


def save(results: list[dict]) -> None:
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(
            [r for r in results if r["name"] != "BASELINE"]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    args = ap.parse_args()

    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(OUTDIR, exist_ok=True)

    results: list[dict] = []
    # Control first: the rig must reproduce the known solution.
    from tora_driver import ToraDriver  # noqa: E402
    driver = ToraDriver(tora_path=args.tora_path, workdir=workdir)
    baseline: dict = {"name": "BASELINE", "solved": False}
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(os.path.join(HERE, "test-template.txt")),
            validate=False)
        baseline["solved"] = True
        baseline["solution"] = {k: solved.get(k) for k in
                                ("status", "objective_value", "variables")}
    except Exception as e:  # noqa: BLE001
        baseline["step"] = "baseline"
        baseline["error"] = repr(e)[:1000]
    finally:
        driver.close()
    baseline["check"] = {
        "pass": baseline.get("solved") and
        baseline.get("solution", {}).get("objective_value") == 21.0 and
        baseline.get("solution", {}).get("variables")
        == {"Exterior": 3.0, "Interior": 1.5},
        "note": "baseline must be z=21, x=3/1.5"}
    results.append(baseline)
    save(results)
    if baseline["check"]["pass"] is not True:
        print("BASELINE FAILED — rig broken, case results meaningless")
        return 1
    for name, problem in build_cases().items():
        results.append(run_one(name, problem, args.tora_path, workdir))
        save(results)  # incremental: a crash keeps what ran
    n_pass = sum(1 for r in results[1:]
                 if r["check"]["pass"] is True)
    n_fail = sum(1 for r in results[1:]
                 if r["check"]["pass"] is False)
    print(f"\nDONE: {n_pass} pass, {n_fail} fail, "
          f"{len(results) - 1 - n_pass - n_fail} observed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
