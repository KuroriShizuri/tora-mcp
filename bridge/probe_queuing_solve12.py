#!/usr/bin/env python3
"""Queuing solve probe ROUND 12 (MANUAL ENTRY), automated on the
Windows runner.

All FILE-based paths to classic M/M/1 have failed:
- Round 3: limits empty/empty -> "Run-time error '6': Overflow"
  when selecting Scenario1.
- Round 4: limits 100/100 -> finite-source saturation (Ls 98.50),
  valid but the wrong model.
- Round 5: system 100 + source empty -> TORA's own "Queue Data
  Error" validator rejects it, item (4) System Limit exceeds
  Source Limit (100 > 0), proving empty = 0, not infinity.
- Round 6: same empty limits but "Comparative Analysis" instead
  of Scenario1 -> STILL Overflow (screenshot proves it), so the
  Overflow lives in the shared computation/output path, not one
  display variant.

Round 12 (retry of round 11) tests the ONE untested path:
MANUAL ENTRY. Round 11's send_keys fallback fired for all three
cells, but the after-typing screenshot proves only the THIRD value
landed: Servers 1 -> "11" (appended!), Lambda/Mu stayed 0.00, and
the editor ended over System Limit (Enter moves the active cell
RIGHT). So send_keys DOES reach the editor -- but the first two
typed into "0.00" as appends ("0.002"/"0.003", displaying as
0.00) or were lost, and the validator still fired check (2) Both
Lambda and Mu = 0. Round 12 types REPLACE-style (^a select-all
first: "^a2{ENTER}" etc.), screenshots + reads the editor value
after EACH cell, so the next round can see exactly what landed
where. If ^a fails, the screenshots will show the append.
ENTRY. Round 8 taught the entry flow: electing the module does
NOT open the input screen -- it shows the mode frame on the main
form ("Select Input Mode": Enter New Problem / Select Existing
File) with a "Go to Input Screen" Button (auto_id 12). The input
screen opens only after clicking that button. Round 7 died on the
wrong main-form title ("TORA " one space vs "TORA  " two). -- typing the
problem into TORA's grid instead of loading a file. The new-problem
radio ("Read Exisiting file" = newProblemOption) is DEFAULT-selected
on the main form, so electing the Queuing module should open the
input screen directly, with no file dialog. If the GUI treats blank
limits differently from the file reader (a default, a different
stored value), selecting Scenario1 may work and print Ls 2.00.
If it overflows too, the finite-only verdict is airtight (two
independent paths agree). BONUS: if solving asks to SAVE the
manually-entered problem, saving it reveals what TORA itself
writes for blank limits.

Problem typed in: lambda=2, mu=3, c=1, System Limit BLANK,
Source Limit BLANK (classic M/M/1, rho=2/3) -> Ls = 2, Lq = 4/3,
Ws = 1, Wq = 2/3, Rho = 2/3. PASS = the print file holds Ls 2.00,
Lq 1.33 and Rho/Wq 0.67.

Grid typing is SELF-CALIBRATING: the first click uses column
fractions measured from QUEUE-SOLVE-grid.png (Lambda 0.252 of grid
width, row 1 at grid.top + 26 px); the in-place editor that appears
over the clicked cell gives the exact column width + row-1 y, and
the Mu/Servers clicks use the calibrated geometry.

Usage (Windows, inside bridge/):
  python probe_queuing_solve12.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/queuing-solve12/):
  RESULTS.json, MANIFEST.md, QUEUE-SOLVE12-grid.png,
  QUEUE-SOLVE12-after-typing.png, QUEUE-SOLVE12-print.txt
  (when reached), QUEUE-SOLVE12-manual.txt (when TORA saves it)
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

OUTDIR = os.path.join(HERE, "experiments", "queuing-solve12")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Queuing analysis"
NAME = "QUEUE-SOLVE12"
SOLVE_TITLES = ["Solve Problem"]
# Column center fractions of grid width, measured from the
# QUEUE-SOLVE-grid.png screenshot (grid x 165..880 of 1045).
COL_FRAC = {"Lambda": 0.252, "Mu": 0.42, "Servers": 0.587}
ROW1_DY = 26  # header ~17 px + half a row ~9 px, from grid top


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


def _find_grid(form) -> tuple[object | None, list[dict]]:
    """The visible MSFlexGrid on the input screen (largest by area).

    The shared form hosts several FlexGrids; only the input grid is
    visible and large. Returns (wrapper, all rects).
    """
    rects: list[dict] = []
    best = None
    best_area = -1
    try:
        grids = form.descendants(class_name="MSFlexGridWndClass")
    except Exception:  # noqa: BLE001
        return None, rects
    for g in grids:
        try:
            r = g.rectangle()
            vis = bool(g.is_visible())
            area = (r.right - r.left) * (r.bottom - r.top)
            rects.append({"rect": [r.left, r.top, r.right, r.bottom],
                          "visible": vis, "area": area})
            if vis and area > best_area:
                best, best_area = g, area
        except Exception:  # noqa: BLE001
            continue
    if best is None and rects:
        # No visible grid found; fall back to the largest rect.
        try:
            idx = max(range(len(rects)), key=lambda i: rects[i]["area"])
            best = grids[idx]
        except Exception:  # noqa: BLE001
            best = None
    return best, rects


def _find_editor(form, grid_rect) -> object | None:
    """The in-place cell editor: the Edit whose rect lies inside
    the grid rect (the title/N Edits sit above the grid). Uses
    children(), NOT descendants(): round 10 proved children() finds
    the editor (edits_after_commit: auto_id 9, "0.00") while
    descendants() returned nothing after every cell click."""
    try:
        edits = form.children(control_type="Edit")
    except Exception:  # noqa: BLE001
        return None
    for e in edits:
        try:
            r = e.rectangle()
            cx = (r.left + r.right) // 2
            cy = (r.top + r.bottom) // 2
            if (grid_rect.left <= cx <= grid_rect.right
                    and grid_rect.top <= cy <= grid_rect.bottom):
                return e
        except Exception:  # noqa: BLE001
            continue
    return None


def _type_cell(form, grid_rect, x: int, y: int, value: str,
               label: str, outcome: dict) -> dict | None:
    """Click a grid cell at absolute screen (x, y), find the editor
    that appears over it, type value + Enter. Returns the editor
    rect dict (for calibration) or None. Never raises."""
    from pywinauto import mouse
    from pywinauto.keyboard import send_keys
    info: dict = {"label": label, "clicked": [x, y]}
    try:
        mouse.click(coords=(x, y))
        time.sleep(1.0)
        editor = _find_editor(form, grid_rect)
        if editor is not None:
            r = editor.rectangle()
            info["editor_rect"] = [r.left, r.top, r.right, r.bottom]
            editor.click_input()
            time.sleep(0.3)
            editor.type_keys(f"^a{value}{{ENTER}}")
            info["typed"] = f"via editor ^a: {value}"
        else:
            # Fallback: the editor is focused after the cell click
            # (round 10 after-typing screenshot shows its cursor
            # over the Servers cell); type into the focused control,
            # REPLACE-style (^a select-all first).
            info["editor"] = None
            send_keys(f"^a{value}{{ENTER}}")
            info["typed"] = f"via send_keys ^a: {value}"
        time.sleep(0.5)
        # Observe after EACH cell: the editor (auto_id 9) now shows
        # the NEXT cell's value, and the screenshot shows the grid.
        info["editor_after"] = read_edit_texts(form)
        info["shot_after"] = _shot(
            form, f"{NAME}-after-{label.lower()}.png")
    except Exception as e:  # noqa: BLE001
        info["error"] = repr(e)
    outcome.setdefault("cell_types", []).append(info)
    return info.get("editor_rect")


def inspect(tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": NAME,
                     "expected": {"Ls": 2.0, "Lq": 4 / 3, "Ws": 1.0,
                                  "Wq": 2 / 3, "Rho": 2 / 3}}
    t0 = time.time()
    try:
        # ENTRY: launch, dismiss splash, elect Queuing -- NO file.
        # Mirror the driver's entry EXACTLY. Before the splash is
        # dismissed only the splash form "TORA" exists, so resolve
        # main by REGEX first; after the click, the main menu form
        # is "TORA  " (TWO trailing spaces -- the input screen is
        # "TORA " with ONE). Round 7 used "TORA " (one space) for
        # main and died here with ElementNotFoundError (run
        # 46776254483, job log: splash WAS dismissed via win32).
        app = driver.launch()
        main = app.window(title_re=".*TORA.*")
        driver._dismiss_splash(main)
        time.sleep(0.5)
        main = app.window(title="TORA  ",
                          class_name="ThunderRT6FormDC")
        try:
            main.wait("visible", timeout=10)
        except Exception as e:  # noqa: BLE001
            driver.log(f"main window not visible after splash: {e!r}")
        main.child_window(title="MainMenu",
                          control_type="MenuItem").click_input()
        driver.log("clicked MainMenu")
        time.sleep(0.5)
        driver._dump_identifiers(main, "after-mainmenu")
        main.child_window(title=MODULE, control_type="MenuItem",
                          found_index=0).click_input()
        driver.log(f"clicked {MODULE} menu (UIA)")
        time.sleep(2.0)
        driver._dump_identifiers(main, "after-module")
        outcome["screenshot_after_module"] = _shot(
            main, f"{NAME}-after-module.png")
        # Round 8 lesson: electing the module does NOT open the
        # input screen. It shows the mode frame on the main form
        # ("Select Input Mode": Enter New Problem / Select Existing
        # File) with a "Go to Input Screen" Button (auto_id 12).
        # Make sure Enter New Problem is selected, then click it.
        try:
            radio = main.child_window(title="Read Exisiting file",
                                      control_type="RadioButton")
            radio.click_input()
            outcome["new_problem_radio"] = "clicked"
        except Exception as e:  # noqa: BLE001
            outcome["new_problem_radio"] = f"failed: {e!r}"
        time.sleep(0.5)
        main.child_window(title="Go to Input Screen",
                          control_type="Button").click_input()
        driver.log("clicked Go to Input Screen")
        time.sleep(2.0)
        # The input screen is "TORA " (ONE trailing space) -- exact
        # match, so it cannot resolve to the main form "TORA  " (two).
        # NOTE (round 9): dump/screenshot on the OLD `main` spec
        # here -- the form rebuilt on the click, so `main` is stale
        # and both fail silently. Dump the FRESH form instead.
        form = app.window(title="TORA ",
                          class_name="ThunderRT6FormDC")
        form.wait("visible", timeout=10)
        outcome["reached_input_screen"] = True
        driver._dump_identifiers(form, "after-go-input-screen")
        outcome["screenshot_after_go_input"] = _shot(
            form, f"{NAME}-after-go-input.png")
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, f"{NAME}-grid")
        outcome["screenshot"] = _shot(form, f"{NAME}-grid.png")
        # Title + scenario count.
        try:
            form.child_window(auto_id="8",
                              control_type="Edit").set_text(
                                  "Queue M/M/1 manual")
            outcome["title_set"] = True
        except Exception as e:  # noqa: BLE001
            outcome["title_set"] = f"failed: {e!r}"
        # Round 9 lesson: a FRESH new problem has N EMPTY and NO
        # grid at all (screenshot: big empty blue area, no INPUT
        # TABLE). The grid is built only once N is COMMITTED -- and
        # set_text via ValuePattern does NOT fire the VB6 events
        # TORA's grid-builder listens to (round 9 set N="1" by
        # set_text and no grid ever appeared). Commit it the way a
        # user would: click the box, type 1, Tab away.
        try:
            n_edit = form.child_window(auto_id="10",
                                       control_type="Edit")
            n_edit.click_input()
            time.sleep(0.3)
            n_edit.type_keys("^a1{TAB}")
            outcome["scenarios_set"] = "typed 1 + Tab"
        except Exception as e:  # noqa: BLE001
            outcome["scenarios_set"] = f"failed: {e!r}"
        time.sleep(1.0)
        outcome["edits_after_commit"] = read_edit_texts(form)
        outcome["screenshot_after_commit"] = _shot(
            form, f"{NAME}-after-commit.png")
        # Grid geometry + self-calibrated typing. Poll: the grid
        # build may lag the commit by a moment.
        grid, grid_rects = None, []
        for _attempt in range(5):
            grid, grid_rects = _find_grid(form)
            if grid is not None:
                break
            time.sleep(1.0)
        outcome["grids"] = grid_rects
        if grid is None:
            outcome["pass"] = False
            outcome["error"] = ("no MSFlexGrid found on input screen "
                                "after committing N=1")
            outcome["seconds"] = round(time.time() - t0, 1)
            return outcome
        gr = grid.rectangle()
        grect = {"left": gr.left, "top": gr.top,
                 "right": gr.right, "bottom": gr.bottom}
        width = gr.right - gr.left
        lam_x = gr.left + int(COL_FRAC["Lambda"] * width)
        row1_y = gr.top + ROW1_DY
        ed = _type_cell(form, grect, lam_x, row1_y, "2", "Lambda",
                        outcome)
        if ed is not None:
            # Calibrated: editor rect IS the cell rect.
            lam_cx = (ed[0] + ed[2]) // 2
            row1_y = (ed[1] + ed[3]) // 2
            col_w = ed[2] - ed[0]
            mu_x = lam_cx + col_w
            srv_x = lam_cx + 2 * col_w
        else:
            mu_x = gr.left + int(COL_FRAC["Mu"] * width)
            srv_x = gr.left + int(COL_FRAC["Servers"] * width)
        _type_cell(form, grect, mu_x, row1_y, "3", "Mu", outcome)
        _type_cell(form, grect, srv_x, row1_y, "1", "Servers", outcome)
        # Limits intentionally left BLANK (the hypothesis under test).
        outcome["screenshot_after_typing"] = _shot(
            form, f"{NAME}-after-typing.png")
        driver._dump_identifiers(form, f"{NAME}-after-typing")
        # 1. SOLVE Menu.
        form.child_window(title="SOLVE Menu",
                          control_type="Button").click_input()
        outcome["clicked_solve_menu"] = True
        time.sleep(1.5)
        # 2. Save handling -- (a) "Save?" Yes/No dialog, (b) a
        # "Save As" Common Dialog. The Save As path is GOLD: what
        # TORA itself writes for blank limits.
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
        time.sleep(1.0)
        manual_path = os.path.join(OUTDIR, f"{NAME}-manual.txt")
        save_as = None
        try:
            dlg = app.window(class_name="#32770", title="Save As")
            dlg.wait("visible", timeout=5)
            fname = dlg.child_window(
                title="File name:",
                control_type="ComboBox").child_window(
                    control_type="Edit")
            fname.set_text(os.path.abspath(manual_path))
            clicked = None
            for ctl, title in (("SplitButton", "Save"),
                               ("Button", "Save")):
                try:
                    dlg.child_window(title=title,
                                     control_type=ctl).click_input()
                    clicked = f"{title} ({ctl})"
                    break
                except Exception:  # noqa: BLE001
                    continue
            save_as = {"dialog": "Save As", "clicked": clicked,
                       "path": os.path.abspath(manual_path)}
            time.sleep(1.5)
            if os.path.exists(manual_path):
                with open(manual_path, encoding="ascii",
                          errors="replace") as f:
                    save_as["lines"] = f.read().splitlines()
                outcome["manual_saved_lines"] = save_as["lines"]
        except Exception as e:  # noqa: BLE001
            save_as = {"dialog": None, "error": repr(e)}
        outcome["save_as"] = save_as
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
        # 4. Go To Output Screen (name varies by module).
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
        # 5. Output option: pick the VISIBLE ComboBox (auto_id 15),
        # record items, select "Scenario1" FIRST -- the hypothesis
        # test. (Round 6 already tried Comparative Analysis.)
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            combos = []
            for cb in out_form.descendants(control_type="ComboBox"):
                try:
                    r = cb.rectangle()
                    combos.append({
                        "auto_id": cb.element_info.automation_id,
                        "rect": [r.left, r.top, r.right, r.bottom],
                        "visible": bool(cb.is_visible()),
                        "text": cb.window_text(),
                    })
                except Exception:  # noqa: BLE001
                    continue
            outcome["comboboxes"] = combos
            vis = [c for c in combos if c["visible"]]
            outcome["visible_comboboxes"] = len(vis)
            if vis:
                combo = out_form.child_window(
                    auto_id=vis[0]["auto_id"],
                    control_type="ComboBox", found_index=0)
                combo.expand()
                time.sleep(1.0)
                items = []
                try:
                    for li in combo.descendants(control_type="ListItem"):
                        t = li.window_text()
                        if t:
                            items.append(t)
                except Exception:  # noqa: BLE001
                    pass
                outcome["output_option_items"] = sorted(set(items))
                pick = None
                for cand in ("Scenario1", "1", "Scenario 1"):
                    if cand in items:
                        pick = cand
                        break
                if pick is None:
                    real = [t for t in items if t not in ("?", "")]
                    pick = real[0] if real else None
                if pick is not None:
                    combo.select(pick)
                    outcome["output_option_picked"] = pick
                combo.collapse()
                time.sleep(2.0)
                driver._dump_identifiers(
                    out_form, f"{NAME}-after-output-option")
                outcome["screenshot_after_option"] = _shot(
                    out_form, f"{NAME}-after-output-option.png")
        except Exception as e:  # noqa: BLE001
            outcome["output_option_error"] = repr(e)
        time.sleep(1.0)
        # 6. Read TORA's own print file.
        if out_form is not None:
            text = driver._read_print_output(out_form)
            outcome["print_chars"] = len(text)
            with open(os.path.join(OUTDIR, f"{NAME}-print.txt"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            outcome["print_file"] = f"{NAME}-print.txt"
            outcome["ls_2_found"] = "2.00" in text
            outcome["lq_133_found"] = "1.33" in text
            outcome["rho_067_found"] = "0.67" in text
            outcome["pass"] = bool(outcome["ls_2_found"]
                                   and outcome["lq_133_found"]
                                   and outcome["rho_067_found"])
        else:
            outcome["pass"] = False
    except ToraGuiStepError as e:
        # Do NOT overwrite reached_input_screen: a late failure
        # (e.g. in _read_print_output) must not erase the fact the
        # probe got onto the input screen (round 10 artifact).
        outcome.setdefault("reached_input_screen", False)
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            outcome["dialogs"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome.setdefault("reached_input_screen", False)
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
    lines = ["# Queuing solve probe ROUND 12 (MANUAL ENTRY) — MANIFEST",
             "",
             "Known M/M/1 typed into the grid by hand (lambda=2,",
             "mu=3, c=1, limits BLANK): Ls=2, Lq=4/3, Ws=1, Wq=2/3,",
             "Rho=2/3. File-based paths all failed (rounds 3-6);",
             "this round tests whether the GUI treats blank limits",
             "differently from the file reader.", ""]
    lines.append("| Case | Input screen | Solve item via | "
                 "Go To Output | Ls 2.00 | Lq 1.33 | Rho 0.67 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('solve_item_via', '-')} | "
                     f"{r.get('clicked_go_to_output', '-')} | "
                     f"{r.get('ls_2_found', False)} | "
                     f"{r.get('lq_133_found', False)} | "
                     f"{r.get('rho_067_found', False)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    results = [inspect(args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0 if results[0].get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
