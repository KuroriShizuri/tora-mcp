#!/usr/bin/env python3
"""Queuing solve probe ROUND 14 ("infinity" FILE), automated on
the Windows runner.

ROUND 13 BREAKTHROUGH: manual entry with the GUI's blank
limits (displayed as "infinity") printed TRUE M/M/1 -- Ls
2.000, Lq 1.33333, Ws 1.000, Wq 0.66667, Rho/c 0.66667, header
"(M/M/1):(GD/infinity/infinity)", Pn table exactly geometric.
The GUI's infinity IS the infinite model. Round 14 asks whether
the FILE reader accepts the same word: the file carries the
literal "infinity" in both limit fields (writer extended +
tested: the literal is written verbatim and preserved on
re-parse). If this prints Ls 2.00, the MCP tool can stay
FILE-based for Queuing (much simpler + more robust than grid
typing). If it overflows / errors, the tool must drive grid
entry for infinite limits (file path for finite ones).

This probe sends a KNOWN M/M/1 problem and SOLVES it:

  lambda=2, mu=3, c=1, System Limit="infinity",
  Source Limit="infinity"
  (classic M/M/1, rho=2/3) -> Ls = 2, Lq = 4/3, Ws = 1,
  Wq = 2/3, Rho = 2/3.

The solve flow is driven MANUALLY (not the driver's LP flow)
because Queuing's is unmapped: SOLVE Menu -> Save? dialog ->
recon the solve menu (form MenuItems + the #32768 popup) ->
click "Solve Problem" -> Go To Output Screen (UIA, then win32
"Go To Output Screen" / "Go To Output Format Screen") ->
All Iterations -> read TORA's own print file. Round 1 (run 46770986537) SOLVED but printed zeros: the output screen has a 'Select Output Option' ComboBox that sat on "?" (no option selected). Round 2 failed to find it: the shared form carries FIFTY hidden 'Select Output Option' Groups (same trap as IP-OUTPUT round 1), so a title lookup is ambiguous. Round 3 enumerates ALL ComboBoxes on the output form and picks the VISIBLE one, expands it, records its items and selects scenario "1". PASS = the print file holds Ls 2.00, Lq 1.33 and Rho 0.66667.
(Note: round 13 printed Rho/c = 0.66667, so the old "0.67"
check was wrong -- TORA never prints 0.67.)

Usage (Windows, inside bridge/):
  python probe_queuing_solve14.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/queuing-solve14/):
  RESULTS.json, MANIFEST.md, QUEUE-SOLVE14.txt,
  QUEUE-SOLVE14-grid.png, QUEUE-SOLVE14-print.txt (when reached),
  QUEUE-SOLVE14-after-save-no.png, QUEUE-SOLVE14-output.png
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
from tora_problem import QueuingProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "queuing-solve14")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Queuing analysis"
NAME = "QUEUE-SOLVE14"
SOLVE_TITLES = ["Solve Problem"]


def build() -> QueuingProblem:
    return QueuingProblem(title="Queue M/M/1 inf",
                          scenarios=[[2.0, 3.0, 1,
                                      "infinity", "infinity"]])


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
                     "expected": {"Ls": 2.0, "Lq": 4 / 3, "Ws": 1.0,
                                  "Wq": 2 / 3, "Rho": 2 / 3}}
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
        # NEW (round 3): enumerate ALL ComboBoxes on the output
        # form and pick the VISIBLE one -- the shared form has 50
        # hidden 'Select Output Option' Groups, so a title lookup
        # is ambiguous (round 2). Expand it, record its items,
        # select scenario "1".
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
                for cand in ("1", "Scenario 1"):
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
        # 5. Read TORA's own print file.
        if out_form is not None:
            text = driver._read_print_output(out_form)
            outcome["print_chars"] = len(text)
            with open(os.path.join(OUTDIR, f"{NAME}-print.txt"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            outcome["print_file"] = f"{NAME}-print.txt"
            outcome["ls_2_found"] = "2.00" in text
            outcome["lq_133_found"] = "1.33" in text
            outcome["rho_066667_found"] = "0.66667" in text
            outcome["pass"] = bool(outcome["ls_2_found"]
                                   and outcome["lq_133_found"]
                                   and outcome["rho_066667_found"])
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
    lines = ["# Queuing solve probe ROUND 14 (\"infinity\" FILE) — MANIFEST", "",
             "Known M/M/1 (lambda=2, mu=3, c=1): Ls=2, Lq=4/3,",
             "Ws=1, Wq=2/3, Rho=2/3.", ""]
    lines.append("| Case | Input screen | Solve item via | "
                 "Go To Output | Ls 2.00 | Lq 1.33 | Rho 0.66667 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('solve_item_via', '-')} | "
                     f"{r.get('clicked_go_to_output', '-')} | "
                     f"{r.get('ls_2_found', False)} | "
                     f"{r.get('lq_133_found', False)} | "
                     f"{r.get('rho_066667_found', False)} |")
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
