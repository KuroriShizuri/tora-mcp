#!/usr/bin/env python3
"""Network SHORTEST ROUTE solve probe ROUND 3 (Dijkstra), automated
on the Windows runner.

ROUND 2 (run 46782593334) PASSED via FLOYD: print "SHORTEST
ROUTES -- FLOYD'S OUTPUT SUMMARY", distance 3.00, route 1-2-3-4
(the known answer). But Dijkstra was never picked: after "Solve
Problem" the submenu holds 'Shortest routes' + 'Iterations';
clicking "Shortest routes" navigated straight to the format
screen, and the Dijkstra/Floyd items were never observed
(menu_items_after_shortest_routes = ['System'] only -- the dump
ran after navigation). So the open question: does a
Dijkstra/Floyd choice live in a #32768 popup that appears
immediately after the "Shortest routes" click, or is "Shortest
routes" itself the Floyd entry (with Dijkstra reachable some
other way)?

ROUND 3 = round 2 + capture the popup before navigation: right
after clicking "Shortest routes", dump the #32768 popup's
MenuItem children (titles + auto_ids) and screenshot it, before
any sleep. If "Dijkstra's algorithm" appears, click it in the
popup and continue the proven round-2 tail. If no Dijkstra/Floyd
items appear (or no popup appears at all), record that precisely
and stop with pass=false: "Shortest routes" is itself the Floyd
entry and Dijkstra has no reachable click path from this menu.

  weights (complete graph, 0 diagonal):
    N1: 1,10,10 | N2: 1,1,10 | N3: 10,1,1 | N4: 10,10,1
  Shortest N1 -> N4 = 3 via N1-N2-N3-N4 (direct edge is 10,
  via N2 alone is 11). NetworkProblem subtype="shortest"
  (L1 7002, Dijkstra).

Flow (manual, not the driver's LP flow): stop at the input screen
(module "Network models", submodule "Shortest") -> SOLVE Menu ->
Save? (top-level #32770 first, form child second; click No) ->
click "Solve Problem" -> click "Shortest routes" (form MenuItem
by title, auto_id 29 if ambiguous, #32768 popup fallback) ->
IMMEDIATELY dump the #32768 popup (titles + auto_ids) ->
click "Dijkstra's algorithm" (popup first, form fallback) ->
Go To Output Screen (UIA) -> output screen (From/To pick) ->
print. PASS = the print header says DIJKSTRA'S and distance is
3.00.

"No arc" encoding (0 vs a large sentinel) is NOT tested this
round -- a complete graph avoids it; follow-up round.

Usage (Windows, inside bridge/):
  python probe_network_shortest_solve3.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/network-shortest-solve3/):
  RESULTS.json, MANIFEST.md, NETWORK-SHORTEST-SOLVE3.txt,
  NETWORK-SHORTEST-SOLVE3-grid.png,
  NETWORK-SHORTEST-SOLVE3-print.txt (when reached),
  NETWORK-SHORTEST-SOLVE3-after-save-no.png,
  NETWORK-SHORTEST-SOLVE3-output.png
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

OUTDIR = os.path.join(HERE, "experiments", "network-shortest-solve3")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Network models"
NAME = "NETWORK-SHORTEST-SOLVE3"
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


class _StopProbe(Exception):
    """Round-3 early stop: the popup held no algorithm choice, so
    the question is answered and no other path is forced."""


def _popup_items(popup) -> list[dict]:
    """The #32768 popup menu's MenuItem children (title + auto_id).
    Empty list when the popup has no MenuItem descendants."""
    items: list[dict] = []
    try:
        for it in popup.descendants(control_type="MenuItem"):
            try:
                title = it.window_text()
            except Exception:  # noqa: BLE001
                title = None
            try:
                auto_id = it.element_info.automation_id
            except Exception:  # noqa: BLE001
                auto_id = None
            if title:
                items.append({"title": title, "auto_id": auto_id})
    except Exception:  # noqa: BLE001
        pass
    return items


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
        # ROUND 3: capture the #32768 popup IMMEDIATELY -- before
        # any sleep/navigation -- this is the whole point of the
        # round (round 2's dump ran after navigation, when the
        # submenu was already gone).
        popup_win = None
        try:
            popup_win = app.window(class_name="#32768")
            popup_win.wait("exists", timeout=2)
            outcome["popup_exists"] = True
        except Exception:  # noqa: BLE001
            popup_win = None
            outcome["popup_exists"] = False
        if popup_win is not None:
            outcome["popup_items_after_shortest_routes"] = (
                _popup_items(popup_win))
            outcome["popup_screenshot"] = _shot(
                popup_win, f"{NAME}-popup.png")
        else:
            outcome["popup_items_after_shortest_routes"] = None
            outcome["popup_screenshot"] = None
        time.sleep(2.0)
        outcome["dialogs_after_shortest_routes"] = dump_dialogs(
            driver.proc.pid)
        outcome["menu_items_after_shortest_routes"] = _menu_items(form)
        driver._dump_identifiers(form, f"{NAME}-after-shortest-routes")
        # ROUND 3 decision point: the popup capture above answers
        # the open question. If no Dijkstra/Floyd choice was
        # observed, "Shortest routes" is itself the Floyd entry
        # and Dijkstra has no reachable click path from this menu
        # -- record the finding and stop; do NOT force other paths.
        _titles = [p["title"] for p in
                   (outcome.get("popup_items_after_shortest_routes")
                    or [])]
        outcome["dijkstra_in_popup"] = any("Dijkstra" in t
                                           for t in _titles)
        outcome["floyd_in_popup"] = any("Floyd" in t for t in _titles)
        if (not outcome["dijkstra_in_popup"]
                and not outcome["floyd_in_popup"]):
            outcome["finding"] = (
                "No Dijkstra/Floyd choice in the popup after "
                "'Shortest routes' (popup items: "
                f"{outcome.get('popup_items_after_shortest_routes')}); "
                "'Shortest routes' is itself the Floyd entry and "
                "Dijkstra has no reachable click path from this menu")
            outcome["pass"] = False
            raise _StopProbe
        # 3c. Dijkstra's algorithm, one level deeper (form
        # MenuItem first, #32768 popup second).
        dijkstra_via = None
        for where, click in (
                ("#32768 popup",
                 lambda: app.window(
                     class_name="#32768").child_window(
                         title_re=".*Dijkstra.*",
                         control_type="MenuItem").click_input()),
                ("form MenuItem",
                 lambda: form.child_window(
                     title_re=".*Dijkstra.*",
                     control_type="MenuItem",
                     found_index=0).click_input())):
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
            outcome["pass"] = bool(
                outcome.get("dijkstra_label_found")
                and outcome["distance_3_found"])
        else:
            outcome["pass"] = False
    except _StopProbe:
        # Finding already recorded in outcome; pass=False set.
        pass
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
    lines = ["# Network Shortest Route solve probe ROUND 3 — MANIFEST", "",
             "Known 4-node shortest route (complete graph, 0 diagonal):",
             "N1->N4 = 3 via N1-N2-N3-N4 (direct 10, via N2 alone 11).",
             "Round 2 (run 46782593334): PASSED via FLOYD, but Dijkstra",
             "was never picked. Round 3 captures the #32768 popup",
             "immediately after 'Shortest routes' to find where the",
             "Dijkstra/Floyd choice lives.",
             ""]
    lines.append("| Case | Input screen | Shortest routes via | "
                 "Popup items | Dijkstra in popup | "
                 "Dijkstra via | Go To Output | From/To | "
                 "DIJKSTRA label | Distance 3.00 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('shortest_routes_via', '-')} | "
                     f"{r.get('popup_items_after_shortest_routes', '-')} | "
                     f"{r.get('dijkstra_in_popup', '-')} | "
                     f"{r.get('dijkstra_via', '-')} | "
                     f"{r.get('clicked_go_to_output', '-')} | "
                     f"{r.get('from_to_selected', '-')} | "
                     f"{r.get('dijkstra_label_found', False)} | "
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
