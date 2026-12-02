#!/usr/bin/env python3
"""Transportation solve probe round 2, automated on the Windows runner.

TRANS-FULL2 (run 46693098806) proved the data section is
(sources+2)x(dests+2) = 16 fields for 2x2, row-major into the
grid's data area (rows 1..4 x cols 1..4): the blank row, S1, S2,
Demand. This probe sends a KNOWN 2x2 problem in that layout and
SOLVES it:

  costs [[1, 5], [4, 2]], supply [10, 20], demand [15, 15]
  (balanced, total 30) -> unique optimum cost 60 at
  x = (10, 0, 5, 15).

Layout sent (16 fields, row-major):
  row 1 (blank): "", "D1", "D2", ""      (destination names)
  S1: "S1", 1.00, 5.00, 10.00
  S2: "S2", 4.00, 2.00, 20.00
  Demand: "", 15.00, 15.00, 30.00

ROUND 1 (run 46694175609) taught the missing steps: "Solve
Problem" opens a SUBMENU (Final solution / Iterations) -- the
probe never clicked Final solution -- and the output navigation
button is "Go To Output Format Screen" (not LP's "Go To Output
Screen"); it exists as a win32 child but not in the UIA tree,
so this round clicks it via the driver's _click_button_win32
fallback when UIA cannot see it. The solve flow is driven
MANUALLY (not the driver's LP flow): SOLVE Menu -> Save? No ->
Solve Problem -> Final solution -> Go To Output Format Screen
-> All Iterations -> read TORA's own print file. PASS = the
OUTPUT SUMMARY is present and the optimum cost 60 is found in
the print text.

Usage (Windows, inside bridge/):
  python probe_transport_solve2.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-solve/):
  RESULTS.json, MANIFEST.md, TRANS-SOLVE.txt,
  TRANS-SOLVE-grid.png, TRANS-SOLVE-print.txt (when reached),
  TRANS-SOLVE-after-save-no.png, TRANS-SOLVE-output.png
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from probe_format_variants import dump_dialogs  # noqa: E402
from probe_transport_header import read_edit_texts  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "transport-solve2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Transportation model"
HEADER = ["4000", "5", "2", "1", '"Trans 2x2"', "2", "2"]
# 16 fields, row-major over the 4x4 data area.
DATA = ["", "D1", "D2", "",
        "S1", "1.00", "5.00", "10.00",
        "S2", "4.00", "2.00", "20.00",
        "", "15.00", "15.00", "30.00"]


def build_file() -> list[str]:
    lines = list(HEADER)
    lines.extend(f'"{v}"' for v in DATA)
    return lines


def _menu_items(form) -> list[str]:
    try:
        items = form.descendants(control_type="MenuItem")
        return sorted({i.window_text() for i in items if i.window_text()})
    except Exception:  # noqa: BLE001
        return []


def _shot(form, name: str) -> str | None:
    path = os.path.join(OUTDIR, name)
    try:
        img = form.capture_as_image()
        if img is not None:
            img.save(path)
            return os.path.basename(path)
    except Exception:  # noqa: BLE001
        pass
    return None


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-SOLVE2", "file": os.path.basename(path),
                     "header_sent": {"l1": "4000", "l5": "Trans 2x2",
                                     "l6": "2", "l7": "2"},
                     "data_fields": 16, "expected_optimum": 60.0}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        app = result.get("app")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "TRANS-SOLVE2-grid")
        outcome["screenshot"] = _shot(form, "TRANS-SOLVE2-grid.png")
        # 1. SOLVE Menu.
        form.child_window(title="SOLVE Menu",
                          control_type="Button").click_input()
        outcome["clicked_solve_menu"] = True
        time.sleep(1.5)
        # 2. Save? -- top-level #32770 first, form child second.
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
        outcome["save_dismissed_via"] = saved
        time.sleep(1.5)
        outcome["dialogs_after_save_no"] = dump_dialogs(driver.proc.pid)
        driver._dump_identifiers(form, "TRANS-SOLVE2-after-save-no")
        outcome["screenshot_after_save_no"] = _shot(
            form, "TRANS-SOLVE2-after-save-no.png")
        outcome["menu_items_after_save_no"] = _menu_items(form)
        # 3. Solve Problem -- form MenuItem first, #32768 popup next.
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
        outcome["solve_problem_via"] = solved_via
        time.sleep(2.0)
        outcome["dialogs_after_solve_problem"] = dump_dialogs(
            driver.proc.pid)
        driver._dump_identifiers(form, "TRANS-SOLVE2-after-solve-problem")
        # 3b. "Solve Problem" opens a SUBMENU (Final solution /
        # Iterations) -- round 1 stopped here. Click Final solution.
        try:
            form.child_window(title="Final solution",
                              control_type="MenuItem",
                              found_index=0).click_input()
            outcome["clicked_final_solution"] = True
        except Exception as e:  # noqa: BLE001
            outcome["final_solution_error"] = repr(e)
        time.sleep(2.0)
        driver._dump_identifiers(form, "TRANS-SOLVE2-after-final-solution")
        # 4. "Go To Output Format Screen" (Transport's name for LP's
        # "Go To Output Screen") -> All Iterations. The button is a
        # win32 child but invisible to UIA (round 1), so fall back to
        # the driver's BM_CLICK helper.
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
                outcome["go_to_output_error"] = repr(e)
        outcome["clicked_go_to_output_via"] = go_via
        time.sleep(2.0)
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            out_form.child_window(title="All Iterations",
                                  control_type="Button").click_input()
            outcome["clicked_all_iterations"] = True
        except Exception as e:  # noqa: BLE001
            outcome["all_iterations_error"] = repr(e)
        time.sleep(2.0)
        outcome["screenshot_output"] = _shot(
            out_form, "TRANS-SOLVE2-output.png") if out_form else None
        # 5. Read TORA's own print file.
        if out_form is not None:
            text = driver._read_print_output(out_form)
            outcome["print_chars"] = len(text)
            with open(os.path.join(OUTDIR, "TRANS-SOLVE2-print.txt"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            outcome["print_file"] = "TRANS-SOLVE2-print.txt"
            has_summary = ("TRANSPORTATION" in text
                           and "OUTPUT SUMMARY" in text)
            outcome["has_output_summary"] = has_summary
            outcome["optimum_60_found"] = ("60" in text)
            outcome["pass"] = bool(has_summary
                                   and outcome["optimum_60_found"])
        else:
            outcome["pass"] = False
    except ToraGuiStepError as e:
        # reached_input_screen stays as set above (True once the
        # file loaded); the failure happened later in the flow.
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            outcome["dialogs"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["error"] = repr(e)
        outcome["dialogs"] = []
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Transportation solve probe — MANIFEST", "",
             "Known 2x2 problem (costs [[1,5],[4,2]], supply [10,20],",
             "demand [15,15]) in the TRANS-FULL2 16-field layout.",
             "Optimum cost 60 at x=(10,0,5,15).", ""]
    lines.append("| Case | Input screen | Solve Problem via | "
                 "Final solution | Go To Output Format | Optimum 60 |")
    lines.append("|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('solve_problem_via', '-')} | "
                     f"{r.get('clicked_final_solution', False)} | "
                     f"{r.get('clicked_go_to_output_via', '-')} | "
                     f"{r.get('optimum_60_found', False)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "TRANS-SOLVE2.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(build_file()))
        f.write("\r\n")
    results = [inspect(path, args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0 if results[0].get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
