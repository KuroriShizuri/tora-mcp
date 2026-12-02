#!/usr/bin/env python3
"""Network solve probe (MAXIMAL FLOW) ROUND 2, automated on the
Windows runner.

NET-HDR (run 46769975224) proved the header (L5 title, L6 = #nodes,
L1 per subtype) and the matrix fill (row-major, each row's first
field in the label column, remaining fields = node-to-node
weights). NET-SOLVE rounds 1-4 proved the MST solve flow
(SOLVE Menu -> Save? No -> "Solve Problem" -> Go To Output Screen
-> All Iterations -> dismiss the modal 'Optimum' dialog -> read
TORA's own print file). This probe sends a KNOWN 4-node Max Flow
problem and explores the Flow solve flow, which is UNMAPPED:

  capacities (0 = no arc), source N1, sink N4:
    N1 -> N2: 10, N1 -> N3: 10, N2 -> N3: 2, N2 -> N4: 4,
    N3 -> N4: 10
  Max flow N1 -> N4 = 16 (min cut {N1,N2}|{N3,N4}: arcs 1->3 (10)
  + 2->3 (2) + 2->4 (4) = 16).
  This problem itself tests the 0 = no-arc reading (absent arcs
  are 0 in the matrix).

Round 1 (run 46781684505) mapped the whole flow but produced
NO print: the file loads ("INPUT GRID - MAXIMAL FLOW", matrix
exactly right, 0 = no arc), SOLVE Menu -> Save? (form child, No)
-> "Solve Problem" via form MenuItem (the popup holds ONLY
"Solve Problem", no submenu), format screen -> "Go To Output
Screen" (UIA) -> output screen "MAXIMUM FLOW OUTPUT SUMMARY"
(TORA spells it MAXIMUM here) with the 'Select Output Option'
ComboBox (auto_id 15) sitting on "?". With "?" selected, 'All
Iterations' does not exist and 'Write to Printer' is not in the
UIA tree, so the print read failed. No source/sink selection is
required (source N1 / sink N4 implicit). The combo's items were
NEVER enumerated: cb.item_texts() does not exist on
ComboBoxWrapper in the runner's pywinauto version.

Round 2 = round 1 + the ONE missing piece: enumerate the
auto_id-15 ComboBox the QUEUE-SOLVE3 way (enumerate descendants,
find the ONE visible ComboBox, expand it via ExpandCollapsePattern,
read the ListItems), then pick an option and print.
PASS = the print file shows max flow 16 ("16.00" or "16").

The raw print file is the evidence for the exact output format
(the parser + validator are built from it).

Usage (Windows, inside bridge/):
  python probe_network_flow_solve.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/network-flow-solve2/):
  RESULTS.json, MANIFEST.md, NETWORK-FLOW-SOLVE2.txt,
  NETWORK-FLOW-SOLVE2-grid.png, NETWORK-FLOW-SOLVE2-print.txt
  (when reached), NETWORK-FLOW-SOLVE2-after-save-no.png,
  NETWORK-FLOW-SOLVE2-output.png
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

OUTDIR = os.path.join(HERE, "experiments", "network-flow-solve2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Network models"
NAME = "NETWORK-FLOW-SOLVE2"
EXTRA_ARGS = {"submodule": "Flow"}
SOLVE_TITLES = ["Solve Problem"]


def build() -> NetworkProblem:
    return NetworkProblem(title="Flow 4", subtype="flow",
                          weights=[[0.0, 10.0, 10.0, 0.0],
                                   [0.0, 0.0, 2.0, 4.0],
                                   [0.0, 0.0, 0.0, 10.0],
                                   [0.0, 0.0, 0.0, 0.0]])


def _menu_items(form) -> list[str]:
    try:
        items = form.descendants(control_type="MenuItem")
        return sorted({i.window_text() for i in items if i.window_text()})
    except Exception:  # noqa: BLE001
        return []


def _popup_items(app) -> list[str]:
    """MenuItem captions of a live #32768 popup window, if any."""
    try:
        pop = app.window(class_name="#32768")
        if not pop.exists(timeout=2):
            return []
        items = pop.descendants(control_type="MenuItem")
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


def _dump_contains(tag: str, needle: str) -> bool:
    """Does bridge/dump-<tag>.txt contain the needle?"""
    try:
        with open(os.path.join(HERE, f"dump-{tag}.txt"),
                  encoding="utf-8", errors="replace") as f:
            return needle in f.read()
    except Exception:  # noqa: BLE001
        return False


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": NAME, "file": os.path.basename(path),
                     "expected": {"max_flow": 16.0,
                                  "min_cut": ["1->3 (10)",
                                              "2->3 (2)", "2->4 (4)"]}}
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
        outcome["input_grid_title_maxflow"] = _dump_contains(
            f"{NAME}-grid", "MAXIMAL FLOW")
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
        # 3b. Did a submenu pop up after "Solve Problem"? (FASE-3
        # §5.1 menu items would list here.) If the popup is still
        # open and holds "Solve Problem" again, click it -- that is
        # the direct-solve item. Anything else is recorded only.
        outcome["submenu_items_after_solve"] = _popup_items(app)
        if ("Solve Problem" in outcome["submenu_items_after_solve"]
                and solved_via is not None
                and "(#32768 popup)" not in solved_via):
            try:
                app.window(class_name="#32768").child_window(
                    title="Solve Problem",
                    control_type="MenuItem").click_input()
                outcome["solve_item_via"] = (
                    f"{solved_via} + Solve Problem (#32768 popup)")
                time.sleep(2.0)
            except Exception as e:  # noqa: BLE001
                outcome["submenu_resolve_error"] = repr(e)
        # 4. Go To Output Screen (name varies by module) -> output
        # screen. (Flow may show the format screen first, like Game.)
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
        # NEW (round 2): enumerate the 'Select Output Option'
        # ComboBox the QUEUE-SOLVE3 way. Round 1 proved the output
        # screen holds it (auto_id 15) sitting on "?" -- with
        # nothing selected there is no 'All Iterations' button and
        # no 'Write to Printer' in the UIA tree, so the print read
        # fails. The combo's items were never enumerated in round 1
        # because cb.item_texts() does not exist on ComboBoxWrapper
        # in the runner's pywinauto version; read the ListItems
        # from the EXPANDED dropdown instead.
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            driver._dump_identifiers(out_form, f"{NAME}-output-screen")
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
                # Prefer the auto_id-15 combo (round 1), else the
                # single visible one.
                target_id = None
                for c in vis:
                    if str(c["auto_id"]) == "15":
                        target_id = c["auto_id"]
                        break
                if target_id is None:
                    target_id = vis[0]["auto_id"]
                outcome["output_combo_auto_id"] = target_id
                combo = out_form.child_window(
                    auto_id=target_id,
                    control_type="ComboBox", found_index=0)
                expanded_via = None
                for how, fn in (
                        ("iface_expand_collapse.Expand",
                         lambda: combo.iface_expand_collapse.Expand()),
                        ("expand",
                         lambda: combo.expand())):
                    try:
                        fn()
                        expanded_via = how
                        break
                    except Exception:  # noqa: BLE001
                        continue
                outcome["combo_expanded_via"] = expanded_via
                time.sleep(1.0)
                driver._dump_identifiers(
                    out_form, f"{NAME}-after-output-option-open")
                outcome["screenshot_after_option_open"] = _shot(
                    out_form, f"{NAME}-after-output-option-open.png")
                items = []
                try:
                    for li in combo.descendants(control_type="ListItem"):
                        t = li.window_text()
                        if t:
                            items.append(t)
                except Exception:  # noqa: BLE001
                    pass
                outcome["combo_items"] = sorted(set(items))
                real = [t for t in items if t not in ("?", "")]
                pick = None
                if len(real) == 1:
                    pick = real[0]
                elif len(real) > 1:
                    for cand in real:
                        if ("flow" in cand.lower()
                                or "max" in cand.lower()):
                            pick = cand
                            break
                    if pick is None:
                        pick = real[0]
                if pick is not None:
                    combo.select(pick)
                    outcome["output_option_picked"] = pick
                collapsed_via = None
                for how, fn in (
                        ("iface_expand_collapse.Collapse",
                         lambda: combo.iface_expand_collapse.Collapse()),
                        ("collapse",
                         lambda: combo.collapse())):
                    try:
                        fn()
                        collapsed_via = how
                        break
                    except Exception:  # noqa: BLE001
                        continue
                outcome["combo_collapsed_via"] = collapsed_via
                time.sleep(2.0)
                driver._dump_identifiers(
                    out_form, f"{NAME}-after-output-option")
                outcome["screenshot_after_option"] = _shot(
                    out_form, f"{NAME}-after-output-option.png")
        except Exception as e:  # noqa: BLE001
            outcome["output_option_error"] = repr(e)

        try:
            out_form.child_window(title="All Iterations",
                                  control_type="Button").click_input()
            outcome["clicked_all_iterations"] = True
        except Exception as e:  # noqa: BLE001
            outcome["all_iterations_error"] = repr(e)
        time.sleep(2.0)
        outcome["screenshot_output"] = _shot(
            out_form, f"{NAME}-output.png") if out_form else None
        # 5. Dismiss any modal dialog the solve left open (MST had
        # an 'Optimum' modal; Flow's is unknown) before printing.
        try:
            dismissed = driver._dismiss_modal_dialogs()
            outcome["modal_dialogs_dismissed"] = dismissed
        except Exception as e:  # noqa: BLE001
            outcome["modal_dismiss_error"] = repr(e)
        # 6. Read TORA's own print file.
        if out_form is not None:
            text = driver._read_print_output(out_form)
            outcome["print_chars"] = len(text)
            with open(os.path.join(OUTDIR, f"{NAME}-print.txt"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            outcome["print_file"] = f"{NAME}-print.txt"
            outcome["maximal_flow_label"] = (
                "MAXIMAL FLOW" in text.upper())
            outcome["flow_16_found"] = ("16.00" in text
                                        or " 16 " in text
                                        or "\n16" in text)
            m = re.search(
                r"(?i)(?:max(?:imal)?\s+flow|total\s+flow|flow\s+value)"
                r"\s*[:=]?\s*(-?\d+(?:\.\d+)?)", text)
            outcome["flow_value_regex"] = m.group(1) if m else None
            outcome["pass"] = bool(outcome["flow_16_found"])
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
    lines = ["# Network flow solve probe (MAXIMAL FLOW) ROUND 2 — MANIFEST", "",
             "Known 4-node Max Flow (source N1, sink N4; capacities",
             "N1->N2 10, N1->N3 10, N2->N3 2, N2->N4 4, N3->N4 10):",
             "max flow 16 (min cut {N1,N2}|{N3,N4} = 10+2+4).", "",
             "Round 1 mapped the flow; round 2 enumerates the",
             "output-option ComboBox and picks an option.", ""]
    lines.append("| Case | Input screen | Grid MAXIMAL FLOW | Solve item via | "
                 "Go To Output | Output option | Flow 16 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'} | "
                     f"{r.get('input_grid_title_maxflow', '-')} | "
                     f"{r.get('solve_item_via', '-')} | "
                     f"{r.get('clicked_go_to_output', '-')} | "
                     f"{r.get('output_option_picked', '-')} | "
                     f"{r.get('flow_16_found', False)} |")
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
