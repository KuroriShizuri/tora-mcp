#!/usr/bin/env python3
"""Game solve probe ROUND 2, automated on the Windows runner.

GAME-HDR (run 46769969829) proved the header (L5 title, L6 = A,
L7 = B) and the payoff fill (row-major, rows = Player A, cols =
Player B). This probe sends a KNOWN 2x2 game with a saddle point
and SOLVES it via the LP-based path:

  payoffs [[2, 5], [1, 3]]  (rows A1/A2, cols B1/B2)
  Row minima: 2, 1 -> maximin 2 (A1). Column maxima: 2, 5 ->
  minimax 2 (B1). Saddle point at (A1, B1), value of the game 2.

The solve flow is driven MANUALLY (not the driver's LP flow)
because Game's is unmapped: SOLVE Menu -> Save? dialog -> recon
the solve menu (form MenuItems + the #32768 popup) -> click
"LP-based" (fallback "Solve Problem") -> Go To Output Screen
(UIA, then win32) -> All Iterations -> read TORA's own print
file. PASS = the print file holds "Value of the Game" with 2.00.
Round 1 (run 46770992011) stopped one screen early: after
"Solve Problem" TORA shows a "Select Output Format" screen
(Decimal/Scientific, N=5, D=2) with a "Go To Output Screen"
button -- the probe never clicked it, so no output screen and
no Write to Printer existed yet. Round 2 clicks through.
The raw print file is the evidence for the exact output format
(the parser + validator are built from it).

Usage (Windows, inside bridge/):
  python probe_game_solve.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/game-solve/):
  RESULTS.json, MANIFEST.md, GAME-SOLVE.txt,
  GAME-SOLVE-grid.png, GAME-SOLVE-print.txt (when reached),
  GAME-SOLVE-after-save-no.png, GAME-SOLVE-output.png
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
from tora_problem import GameProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "game-solve2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Zero-Sum Games"
NAME = "GAME-SOLVE2"
SOLVE_TITLES = ["LP-based", "Solve Problem"]


def build() -> GameProblem:
    return GameProblem(title="Game saddle",
                       payoffs=[[2.0, 5.0], [1.0, 3.0]])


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
    outcome: dict = {"name": NAME, "file": os.path.basename(path),
                     "expected": {"value": 2.0, "saddle": ["A1", "B1"]}}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        app = result.get("app")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, f"{NAME}-grid")
        outcome["screenshot"] = _shot(form, f"{NAME}-grid.png")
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
        driver._dump_identifiers(form, f"{NAME}-after-save-no")
        outcome["screenshot_after_save_no"] = _shot(
            form, f"{NAME}-after-save-no.png")
        outcome["menu_items_after_save_no"] = _menu_items(form)
        # 3. Solve item -- form MenuItem first, #32768 popup next.
        solved_via = None
        for title in SOLVE_TITLES:
            for where, click in (
                    ("form MenuItem",
                     lambda t=title: form.child_window(
                         title=t, control_type="MenuItem",
                         found_index=0).click_input()),
                    ("#32768 popup",
                     lambda t=title: app.window(
                         class_name="#32768").child_window(
                             title=t,
                             control_type="MenuItem").click_input())):
                try:
                    click()
                    solved_via = f"{title} ({where})"
                    break
                except Exception:  # noqa: BLE001
                    continue
            if solved_via:
                break
        outcome["solve_item_via"] = solved_via
        time.sleep(2.0)
        outcome["dialogs_after_solve"] = dump_dialogs(driver.proc.pid)
        driver._dump_identifiers(form, f"{NAME}-after-solve")
        # 4. Go To Output Screen (name varies by module) -> All Iterations.
        out_form = None
        clicked_go = None
        for title in ("Go To Output Screen", "Go To Output Format Screen"):
            try:
                out_form = app.window(title_re="^TORA ",
                                      class_name="ThunderRT6FormDC")
                out_form.wait("visible", timeout=10)
                out_form.child_window(title=title,
                                      control_type="Button").click_input()
                clicked_go = f"{title} (UIA)"
                break
            except Exception:  # noqa: BLE001
                continue
        if clicked_go is None:
            for title in ("Go To Output Screen",
                          "Go To Output Format Screen"):
                try:
                    driver._click_button_win32(title)
                    clicked_go = f"{title} (win32)"
                    out_form = app.window(
                        title_re="^TORA ", class_name="ThunderRT6FormDC")
                    break
                except Exception as e:  # noqa: BLE001
                    outcome["go_to_output_win32_error"] = repr(e)
                    continue
        outcome["clicked_go_to_output"] = clicked_go
        time.sleep(2.0)
        # NEW (round 2): the "Go To Output Format Screen" button
        # lands on a format-selection screen; the REAL output
        # screen is one more click away ("Go To Output Screen").
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            out_form.child_window(title="Go To Output Screen",
                                  control_type="Button").click_input()
            outcome["clicked_go_to_output_screen"] = True
        except Exception as e:  # noqa: BLE001
            outcome["go_to_output_screen_error"] = repr(e)
        time.sleep(2.0)
        driver._dump_identifiers(out_form, f"{NAME}-after-format")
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
            out_form, f"{NAME}-output.png") if out_form else None
        # 5. Read TORA's own print file.
        if out_form is not None:
            text = driver._read_print_output(out_form)
            outcome["print_chars"] = len(text)
            with open(os.path.join(OUTDIR, f"{NAME}-print.txt"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            outcome["print_file"] = f"{NAME}-print.txt"
            outcome["value_label_found"] = "Value of the Game" in text
            outcome["value_2_found"] = "2.00" in text
            outcome["pass"] = bool(outcome["value_label_found"]
                                   and outcome["value_2_found"])
        else:
            outcome["pass"] = False
    except ToraGuiStepError as e:
        outcome["reached_input_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            outcome["dialogs"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_input_screen"] = False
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
    lines = ["# Game solve probe ROUND 2 — MANIFEST", "",
             "Known 2x2 game [[2,5],[1,3]]: saddle (A1,B1), value 2.",
             "Solved via the LP-based path.", ""]
    lines.append("| Case | Input screen | Solve item via | "
                 "Go To Output | Value label | Value 2.00 |")
    lines.append("|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('solve_item_via', '-')} | "
                     f"{r.get('clicked_go_to_output', '-')} | "
                     f"{r.get('value_label_found', False)} | "
                     f"{r.get('value_2_found', False)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, f"{NAME}.txt")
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
