#!/usr/bin/env python3
"""Risop AMDK transport solve probe ROUND 2, automated on the Windows runner.

ROUND 1 (run 46787284464): TORA printed Objective Value (minimum
cost) = 0.000 with ALL allocations zero; the driver's
validate_transport rejected it in-run ("source KL shipped 0.0 !=
supply 1293.0"). The input file is PROVEN correct (72 lines,
round-trip exact, balanced 10275; input-screen screenshot shows
the grid right). Leading hypothesis: Big-M = 1,000,000 breaks
TORA's transport solver (the NWC initial solution contains an
M cell, KL->SJ 316 x 1e6). ROUND 2 changes ONE variable: M =
10,000.00. If objective == 1631128.0 and validated in-run ->
PASS, root cause = Big-M magnitude. If it still fails, the probe
does a manual Iterations recon in the SAME run (see recon()).

Round 1 gap fixed: the probe copies the driver's evidence print
(bridge/tora-output-print.txt) into OUTDIR on both success and
failure, and the workflow uploads it too.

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
Output (bridge/experiments/risop-transport2/):
  RESULTS.json, MANIFEST.md, RISOP-TRANSPORT2.txt,
  RISOP-TRANSPORT2-print.txt (driver evidence copy),
  RISOP-TRANSPORT2-recon-print.txt (if recon ran)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_problem import TransportProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "risop-transport2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

BIG_M = 10000.0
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
    outcome: dict = {"name": "RISOP-TRANSPORT2",
                     "big_m": BIG_M,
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
        with open(os.path.join(OUTDIR, "RISOP-TRANSPORT2-print.txt"),
                  "w", encoding="utf-8") as f:
            f.write(solved.get("raw_text", ""))
        outcome["print_file"] = "RISOP-TRANSPORT2-print.txt"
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
        # Evidence fix (round-1 gap): copy the driver's evidence
        # print (bridge/tora-output-print.txt, written before
        # parsing) into OUTDIR on BOTH success and failure.
        try:
            import shutil
            src_print = os.path.join(HERE, "tora-output-print.txt")
            if os.path.exists(src_print):
                shutil.copy(src_print, os.path.join(
                    OUTDIR, "RISOP-TRANSPORT2-print.txt"))
                outcome["print_evidence_copied"] = True
            else:
                outcome["print_evidence_copied"] = False
        except Exception as e:  # noqa: BLE001
            outcome["print_evidence_copied"] = repr(e)
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    # If the driver solve did not pass, do the manual Iterations
    # recon in the SAME run (do not end on the first failure).
    if not outcome.get("pass"):
        try:
            outcome["recon"] = recon(path, tora_path, workdir)
        except Exception as e:  # noqa: BLE001
            outcome["recon"] = {"error": repr(e)}
    return outcome


def recon(path: str, tora_path: str | None, workdir: str) -> dict:
    """Manual recon: load the file, click Iterations, read the print.

    SOLVE Menu -> Save? No (top-level #32770 first, form child
    second) -> "Solve Problem" -> "Iterations" (initial solution)
    -> dump + screenshot -> Go To Output Format Screen (win32) ->
    Go To Output Screen (UIA) -> All Iterations -> print file.
    Records, never raises.
    """
    from probe_format_variants import dump_dialogs  # noqa: E402
    from probe_transport_header import read_edit_texts  # noqa: E402
    from tora_driver import ToraDriver  # noqa: E402

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    out: dict = {"name": "RISOP-TRANSPORT2-RECON"}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(
            os.path.abspath(path), validate=False, stop_at_input=True,
            module="Transportation model")
        form = result.get("form")
        app = result.get("app")
        out["reached_input_screen"] = True
        form.child_window(title="SOLVE Menu",
                          control_type="Button").click_input()
        out["clicked_solve_menu"] = True
        time.sleep(1.5)
        saved = None
        for where, finder in (
                ("top-level #32770",
                 lambda: app.window(class_name="#32770", title="Save?")),
                ("form child",
                 lambda: form.child_window(title="Save?",
                                           control_type="Window"))):
            try:
                dlg = finder()
                dlg.wait("visible", timeout=5)
                dlg.child_window(title="No",
                                 control_type="Button").click_input()
                saved = where
                break
            except Exception:  # noqa: BLE001
                continue
        out["save_dismissed_via"] = saved
        time.sleep(1.5)
        out["dialogs_after_save_no"] = dump_dialogs(driver.proc.pid)
        # "Solve Problem" -- form MenuItem first, #32768 popup next.
        solved_via = None
        for where, click in (
                ("form MenuItem",
                 lambda: form.child_window(title="Solve Problem",
                                           control_type="MenuItem",
                                           found_index=0).click_input()),
                ("#32768 popup",
                 lambda: app.window(class_name="#32768").child_window(
                     title="Solve Problem",
                     control_type="MenuItem").click_input())):
            try:
                click()
                solved_via = where
                break
            except Exception:  # noqa: BLE001
                continue
        out["solve_problem_via"] = solved_via
        time.sleep(2.0)
        # "Iterations" shows the initial solution (not Final solution).
        try:
            form.child_window(title="Iterations",
                              control_type="MenuItem",
                              found_index=0).click_input()
            out["clicked_iterations"] = True
        except Exception as e:  # noqa: BLE001
            out["iterations_error"] = repr(e)
        time.sleep(2.0)
        driver._dump_identifiers(form, "RISOP-TRANSPORT2-iterations")
        out["iterations_dump"] = "dump-RISOP-TRANSPORT2-iterations.txt"
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(os.path.join(
                    OUTDIR, "RISOP-TRANSPORT2-iterations.png"))
                out["initial_solution_seen"] = \
                    "RISOP-TRANSPORT2-iterations.png"
        except Exception as e:  # noqa: BLE001
            out["initial_solution_seen"] = repr(e)
        try:
            out["iterations_edits"] = read_edit_texts(form)
        except Exception as e:  # noqa: BLE001
            out["iterations_edits"] = repr(e)
        # Output navigation: Format Screen via win32, Output Screen
        # via UIA, then All Iterations (log-only), then the print.
        out_form = None
        go_via = None
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            out_form.wait("visible", timeout=10)
            out_form.child_window(title="Go To Output Format Screen",
                                  control_type="Button").click_input()
            go_via = "uia Button"
        except Exception:
            try:
                driver._click_button_win32("Go To Output Format Screen")
                go_via = "win32 BM_CLICK"
            except Exception as e:  # noqa: BLE001
                out["go_to_format_error"] = repr(e)
        out["clicked_go_to_format_via"] = go_via
        time.sleep(2.0)
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            out_form.wait("visible", timeout=10)
            out_form.child_window(title="Go To Output Screen",
                                  control_type="Button").click_input()
            out["clicked_go_to_output"] = True
        except Exception as e:  # noqa: BLE001
            out["go_to_output_error"] = repr(e)
        time.sleep(2.0)
        try:
            out_form.child_window(title="All Iterations",
                                  control_type="Button").click_input()
            out["clicked_all_iterations"] = True
        except Exception as e:  # noqa: BLE001
            out["all_iterations_error"] = repr(e)
        time.sleep(2.0)
        if out_form is not None:
            text = driver._read_print_output(out_form)
            out["recon_print_chars"] = len(text)
            with open(os.path.join(
                    OUTDIR, "RISOP-TRANSPORT2-recon-print.txt"),
                    "w", encoding="utf-8") as f:
                f.write(text)
            out["recon_print_file"] = "RISOP-TRANSPORT2-recon-print.txt"
            m = re.search(r"Objective Value\s*(?:\([^)]*\))?\s*=\s*"
                          r"(-?\d+(?:\.\d+)?)", text)
            out["recon_objective"] = float(m.group(1)) if m else None
    except Exception as e:  # noqa: BLE001 - record, never crash
        out["error"] = repr(e)
        try:
            out["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            out["dialogs"] = []
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    out["seconds"] = round(time.time() - t0, 1)
    return out


def render_manifest(results: list[dict]) -> str:
    lines = ["# Risop AMDK transport solve ROUND 2 — MANIFEST", "",
             "The user's own Risop journal problem (AMDK, CV. Prasarana",
             "Fortuna Prima, Dewi dkk. 2019, Tabel 1.1) through the",
             "driver's solve_mode=\"transport\" path (the MCP",
             "solve_transportation path). ROUND 2 changes ONE variable",
             "vs round 1: Big-M = 10,000 (was 1,000,000 -- round 1",
             "printed objective 0.000 with all allocations zero).",
             "PASS = optimal, objective Rp1,631,128 (journal optimum,",
             "HiGHS-verified), allocations matching journal Tabel 3.2,",
             "validated in-run.", ""]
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
    path = os.path.join(OUTDIR, "RISOP-TRANSPORT2.txt")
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
