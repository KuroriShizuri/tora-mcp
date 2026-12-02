#!/usr/bin/env python3
"""Network SHORTEST ROUTE solve probe ROUND 2, automated on the
Windows runner.

ROUND 1 (run 46781707692) proved the file loads (L1 7002,
"INPUT GRID - SHORTEST ROUTE", matrix exactly right) and "Solve
Problem" clicks -- but the solve menu is THREE levels, not two:
after "Solve Problem" the submenu holds exactly 'Shortest
routes' (auto_id 29) and 'Iterations' -- NO Dijkstra/Floyd item
at that level. Dijkstra/Floyd live one level deeper, under
"Shortest routes" (consistent with FASE-3-NETWORK §5.1). With no
algorithm picked, the form stayed on the input screen, so "Go To
Output Screen" did not exist there; the probe fell through to
the format screen (via win32 "Go To Output Format Screen") and
died at the print read. The output screen was never reached, so
From/To node selection was never tested.

ROUND 2 = round 1 + the three-level navigation: Solve Problem ->
Shortest routes -> Dijkstra's algorithm -> Go To Output Format
Screen (win32) -> Go To Output Screen (UIA) -> output screen
(From/To pick) -> print. The grid-title UIA check is dropped:
the title is a windowless VB6 label UIA can never see; the grid
screenshot is the evidence.

  weights (complete graph, 0 diagonal):
    N1: 1,10,10 | N2: 1,1,10 | N3: 10,1,1 | N4: 10,10,1
  Shortest N1 -> N4 = 3 via N1-N2-N3-N4 (direct edge is 10,
  via N2 alone is 11). NetworkProblem subtype="shortest"
  (L1 7002, Dijkstra).

Flow (manual, not the driver's LP flow): stop at the input screen
(module "Network models", submodule "Shortest" -- the driver
picks the submodule by SUBSTRING, "Shortest" -> 'Shortest Route '
with trailing space) -> SOLVE Menu -> Save? (top-level #32770
first, form child second; click No) -> click "Solve Problem" ->
click "Shortest routes" (form MenuItem by title, auto_id 29 if
ambiguous, #32768 popup fallback) -> dump the submenu items ->
click "Dijkstra's algorithm" -> Go To Output Format Screen
(win32) -> Go To Output Screen (UIA, auto_id 6 on the format
screen) -> the output screen needs a From/To node selection
(shared form has "Find shortest route " / "From node" / "To
node" frames); dump identifiers, enumerate the VISIBLE
ComboBoxes, and pick From=N1, To=N4, recording the control
auto_ids -> All Iterations (log-only) -> read TORA's own print
file. PASS = the print shows shortest distance 3.00.

"No arc" encoding (0 vs a large sentinel) is NOT tested this
round -- a complete graph avoids it; follow-up round.

Usage (Windows, inside bridge/):
  python probe_network_shortest_solve2.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/network-shortest-solve2/):
  RESULTS.json, MANIFEST.md, NETWORK-SHORTEST-SOLVE.txt,
  NETWORK-SHORTEST-SOLVE-grid.png,
  NETWORK-SHORTEST-SOLVE-print.txt (when reached),
  NETWORK-SHORTEST-SOLVE-after-save-no.png,
  NETWORK-SHORTEST-SOLVE-output.png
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

from probe_format_variants import dump_dialogs  # noqa: E402
from probe_transport_header import read_edit_texts  # noqa: E402
from tora_problem import NetworkProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "network-shortest-solve2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Network models"
NAME = "NETWORK-SHORTEST-SOLVE2"
EXTRA_ARGS = {"submodule": "Shortest"}
SOLVE_TITLES = ["Solve Problem"]


def build() -> NetworkProblem:
    return NetworkProblem(title="Shortest 4", subtype="shortest",
                          weights=[[0.0, 1.0, 10.0, 10.0],
                                   [1.0, 0.0, 1.0, 10.0],
                                   [10.0, 1.0, 0.0, 1.0],
                                   [10.0, 10.0, 1.0, 0.0]])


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


def _visible_combos(form) -> tuple[list[dict], list]:
    """Visible ComboBoxes on the form: (JSON-safe records, wrappers).
    Records carry auto_id, texts, current value, and the parent
    control text (the From/To/Starting Node frame the combo sits
    in, when the hierarchy exposes it)."""
    records: list[dict] = []
    wrappers: list = []
    try:
        combos = form.descendants(control_type="ComboBox")
    except Exception:  # noqa: BLE001
        return records, wrappers
    for cb in combos:
        try:
            if not cb.is_visible():
                continue
        except Exception:  # noqa: BLE001
            continue
        rec: dict = {}
        try:
            rec["auto_id"] = cb.element_info.automation_id
        except Exception:  # noqa: BLE001
            rec["auto_id"] = None
        try:
            rec["texts"] = cb.texts()
        except Exception:  # noqa: BLE001
            rec["texts"] = []
        try:
            rec["value"] = cb.iface_value.CurrentValue
        except Exception:  # noqa: BLE001
            rec["value"] = None
        try:
            parent = cb.element_info.parent
            rec["parent_text"] = parent.name if parent else None
        except Exception:  # noqa: BLE001
            rec["parent_text"] = None
        records.append(rec)
        wrappers.append(cb)
    return records, wrappers


def _select_combo(wrapper, values: list[str]) -> str | None:
    """Select the first value that works on this ComboBox wrapper.
    Returns the value selected, or None."""
    for v in values:
        try:
            wrapper.select(v)
            return v
        except Exception:  # noqa: BLE001
            continue
    return None


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": NAME, "file": os.path.basename(path),
                     "expected": {"from_node": "N1", "to_node": "N4",
                                  "distance": 3.0,
                                  "path": ["N1", "N2", "N3", "N4"]}}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE, **EXTRA_ARGS)
        form = result.get("form")
        app = result.get("app")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, f"{NAME}-grid")
        outcome["screenshot"] = _shot(form, f"{NAME}-grid.png")
        # Grid title: the title is a windowless VB6 label -- UIA
        # can never see it (round 1: grid_title_seen False even
        # though the file loaded fine). The grid screenshot is the
        # evidence; no UIA check is attempted.
        outcome["grid_title_seen"] = None
        outcome["grid_title_note"] = (
            "windowless VB6 label; grid screenshot is the evidence")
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
        outcome["menu_items_after_solve"] = _menu_items(form)
        driver._dump_identifiers(form, f"{NAME}-after-solve")
        # 3b. THREE-LEVEL menu (round 1, run 46781707692): after
        # "Solve Problem" the submenu holds exactly 'Shortest
        # routes' (auto_id 29) and 'Iterations' -- NO Dijkstra/
        # Floyd item at that level. Dijkstra/Floyd live one level
        # deeper, under "Shortest routes" (FASE-3-NETWORK §5.1).
        shortest_routes_via = None
        for where, click in (
                ("form MenuItem",
                 lambda: form.child_window(
                     title="Shortest routes", control_type="MenuItem",
                     found_index=0).click_input()),
                ("form MenuItem auto_id 29",
                 lambda: form.child_window(
                     auto_id="29", control_type="MenuItem",
                     found_index=0).click_input()),
                ("#32768 popup",
                 lambda: app.window(
                     class_name="#32768").child_window(
                         title="Shortest routes",
                         control_type="MenuItem").click_input())):
            try:
                click()
                shortest_routes_via = f"Shortest routes ({where})"
                break
            except Exception:  # noqa: BLE001
                continue
        outcome["shortest_routes_via"] = shortest_routes_via
        time.sleep(2.0)
        outcome["dialogs_after_shortest_routes"] = dump_dialogs(
            driver.proc.pid)
        outcome["menu_items_after_shortest_routes"] = _menu_items(form)
        driver._dump_identifiers(form, f"{NAME}-after-shortest-routes")
        # 3c. Dijkstra's algorithm, one level deeper (form
        # MenuItem first, #32768 popup second).
        dijkstra_via = None
        for where, click in (
                ("form MenuItem",
                 lambda: form.child_window(
                     title_re=".*Dijkstra.*",
                     control_type="MenuItem",
                     found_index=0).click_input()),
                ("#32768 popup",
                 lambda: app.window(
                     class_name="#32768").child_window(
                         title_re=".*Dijkstra.*",
                         control_type="MenuItem").click_input())):
            try:
                click()
                dijkstra_via = f"Dijkstra ({where})"
                break
            except Exception:  # noqa: BLE001
                continue
        outcome["dijkstra_via"] = dijkstra_via
        time.sleep(2.0)
        outcome["dialogs_after_dijkstra"] = dump_dialogs(driver.proc.pid)
        driver._dump_identifiers(form, f"{NAME}-after-dijkstra")
        # 4. Output navigation (round 1 lesson): with no algorithm
        # picked the form stayed on the input screen, so "Go To
        # Output Screen" did not exist there; the probe fell
        # through to the format screen via win32 "Go To Output
        # Format Screen" and died at the print read. Round 2
        # (Dijkstra picked in 3c) tries UIA "Go To Output Screen"
        # first (it exists if Dijkstra already landed us on the
        # format screen), else win32 "Go To Output Format Screen"
        # then UIA "Go To Output Screen" (title, then auto_id 6
        # on the format screen).
        out_form = None
        clicked_go = None
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            out_form.wait("visible", timeout=10)
            out_form.child_window(title="Go To Output Screen",
                                  control_type="Button").click_input()
            clicked_go = "Go To Output Screen (UIA)"
        except Exception:  # noqa: BLE001
            clicked_go = None
        if clicked_go is None:
            try:
                driver._click_button_win32("Go To Output Format Screen")
                clicked_go = "Go To Output Format Screen (win32)"
                time.sleep(2.0)
            except Exception as e:  # noqa: BLE001
                outcome["go_to_output_win32_error"] = repr(e)
            if clicked_go is not None:
                try:
                    out_form = app.window(
                        title_re="^TORA ", class_name="ThunderRT6FormDC")
                    out_form.wait("visible", timeout=10)
                    out_form.child_window(title="Go To Output Screen",
                                          control_type="Button").click_input()
                    clicked_go += " -> Go To Output Screen (UIA)"
                except Exception:  # noqa: BLE001
                    try:
                        out_form.child_window(
                            auto_id="6",
                            control_type="Button").click_input()
                        clicked_go += (" -> Go To Output Screen "
                                       "(UIA auto_id 6)")
                    except Exception as e2:  # noqa: BLE001
                        outcome["go_to_output_screen_error"] = repr(e2)
        outcome["clicked_go_to_output"] = clicked_go
        time.sleep(2.0)
        if out_form is not None:
            driver._dump_identifiers(out_form, f"{NAME}-output-screen")
            combo_records, combo_wrappers = _visible_combos(out_form)
            outcome["visible_combos"] = combo_records
            # From/To selection: match each visible combo to its
            # parent frame text ("From node" / "To node"); fall back
            # to position order (first combo = From, second = To)
            # when the hierarchy exposes no parent text.
            from_to: dict = {}
            combos = combo_records
            from_idx = next((i for i, c in enumerate(combos)
                             if (c.get("parent_text") or "")
                             .strip().lower().startswith("from")),
                            0 if combos else None)
            to_idx = next((i for i, c in enumerate(combos)
                           if (c.get("parent_text") or "")
                           .strip().lower().startswith("to")),
                          1 if len(combos) > 1 else None)
            if from_idx is not None:
                picked = _select_combo(combo_wrappers[from_idx],
                                       ["N1", "1"])
                from_to["from"] = picked
                from_to["from_auto_id"] = combos[from_idx].get("auto_id")
                from_to["from_parent"] = combos[from_idx].get("parent_text")
            if to_idx is not None and to_idx != from_idx:
                picked = _select_combo(combo_wrappers[to_idx],
                                       ["N4", "4"])
                from_to["to"] = picked
                from_to["to_auto_id"] = combos[to_idx].get("auto_id")
                from_to["to_parent"] = combos[to_idx].get("parent_text")
            outcome["from_to_selected"] = from_to
            time.sleep(1.0)
            driver._dump_identifiers(out_form,
                                     f"{NAME}-output-screen-after-fromto")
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
        # Dismiss any modal dialog (MST had an 'Optimum' dialog
        # after All Iterations) before printing -- log-only; the
        # driver's _read_print_output dismisses modals too.
        try:
            dlg = app.window(class_name="#32770", title="Optimum")
            dlg.wait("visible", timeout=5)
            dlg.child_window(title="OK",
                             control_type="Button").click_input()
            outcome["optimum_dialog_dismissed"] = True
            time.sleep(1.0)
        except Exception as e:  # noqa: BLE001
            outcome["optimum_dialog_error"] = repr(e)
        # 5. Read TORA's own print file.
        if out_form is not None:
            text = driver._read_print_output(out_form)
            outcome["print_chars"] = len(text)
            with open(os.path.join(OUTDIR, f"{NAME}-print.txt"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            outcome["print_file"] = f"{NAME}-print.txt"
            outcome["shortest_label_found"] = "SHORTEST ROUTE" in text
            outcome["dijkstra_label_found"] = "DIJKSTRA" in text
            outcome["distance_3_found"] = "3.00" in text
            outcome["path_nodes_found"] = {
                n: (n in text) for n in ("N1", "N2", "N3", "N4")}
            outcome["pass"] = bool(outcome["distance_3_found"])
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
    lines = ["# Network Shortest Route solve probe ROUND 2 — MANIFEST", "",
             "Known 4-node shortest route (complete graph, 0 diagonal):",
             "N1->N4 = 3 via N1-N2-N3-N4 (direct 10, via N2 alone 11).",
             "Round 1 (run 46781707692): file loads, Solve Problem clicks,",
             "but the menu is THREE levels -- 'Shortest routes' then",
             "Dijkstra. Round 2 adds that navigation + From/To pick.",
             ""]
    lines.append("| Case | Input screen | Shortest routes via | "
                 "Dijkstra via | Go To Output | From/To | "
                 "Shortest label | Distance 3.00 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('shortest_routes_via', '-')} | "
                     f"{r.get('dijkstra_via', '-')} | "
                     f"{r.get('clicked_go_to_output', '-')} | "
                     f"{r.get('from_to_selected', '-')} | "
                     f"{r.get('shortest_label_found', False)} | "
                     f"{r.get('distance_3_found', False)} |")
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
