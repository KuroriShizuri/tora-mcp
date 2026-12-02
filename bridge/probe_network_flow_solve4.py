#!/usr/bin/env python3
"""Network solve probe (MAXIMAL FLOW) ROUND 4, automated on the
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

Round 2 (run 46782416914) failed at the same place as round 1:
the output screen's 'Select Output Option' ComboBox (auto_id 15)
sits on "?", and UIA Expand() was a SILENT NO-OP -- the dropdown
never opened in the form's UIA tree (screenshot shows "?"
highlighted, no list below; combo.descendants(ListItem) found
nothing; combo_items = []). The QUEUE-SOLVE3 enumeration pattern
does not transfer: on this Flow combo, reading ListItems from
descendants is a dead end. (The driver never needs enumeration --
IP's combo.select("Automated B&B") and Queuing's
combo.select("Scenario1") work directly -- but for Flow the item
NAMES are unknown, so they must be discovered first.)

Round 3 (run 46783093041) failed at the combo again, but the
win32 read WORKED: CB_GETCOUNT = 2, CB_GETCURSEL = 4294967295
(CB_ERR = no selection, consistent with "?"), and the items came
back as ["M", "I"] -- only the FIRST CHARACTER of each, because
SendMessage resolved to the W variant (CB_GETLBTEXTW) and the
probe split the buffer on a single b"\x00", keeping one
UTF-16LE letter. The two real items start with M and I -- most
plausibly "Maximum Flow" and "Iterations". The probe then took
real[0] = "M", combo.select("M") raised IndexError("item 'M'
not found"), and the blind-select fallback NEVER RAN because it
only runs when pick is None. No option was picked, no print.

Round 4 = round 3 + the decoding + fallback fixes: (1) decode
the CB_GETLBTEXT buffer as UTF-16LE up to the double NUL (with
a cp1252 fallback); (2) treat any item of length <= 1 as
TRUNCATED and go straight to blind select; (3) a
combo.select(pick) failure FALLS THROUGH to the blind-select
fallback instead of aborting the pick block; (4) "Iterations"
added to the blind-select candidates. PASS = the print file
shows max flow 16 ("16.00" or "16").

The raw print file is the evidence for the exact output format
(the parser + validator are built from it).

Usage (Windows, inside bridge/):
  python probe_network_flow_solve4.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/network-flow-solve4/):
  RESULTS.json, MANIFEST.md, NETWORK-FLOW-SOLVE4.txt,
  NETWORK-FLOW-SOLVE4-grid.png, NETWORK-FLOW-SOLVE4-print.txt
  (when reached), NETWORK-FLOW-SOLVE4-after-save-no.png,
  NETWORK-FLOW-SOLVE4-output.png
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

OUTDIR = os.path.join(HERE, "experiments", "network-flow-solve4")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Network models"
NAME = "NETWORK-FLOW-SOLVE4"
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


def _decode_cb_text(raw: bytes) -> str:
    """Decode one CB_GETLBTEXT buffer.

    SendMessage resolves to the W variant (CB_GETLBTEXTW), so the
    buffer holds UTF-16LE: ASCII text has a zero high byte at every
    odd offset ("M\\x00a\\x00x..."). Round 3 split the raw bytes on
    a single b"\\x00" and kept one letter ("M", "I"). Decode as
    UTF-16LE up to the double NUL when the pattern matches; fall
    back to the old cp1252 single-byte decode otherwise.
    """
    if len(raw) >= 2 and raw[1] == 0:
        try:
            return raw.decode("utf-16le").split("\x00", 1)[0]
        except Exception:  # noqa: BLE001
            pass
    return raw.split(b"\x00", 1)[0].decode("cp1252", errors="replace")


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
        # NEW (round 3): read the 'Select Output Option'
        # ComboBox items with WIN32 messages on its HWND. Round 2
        # proved UIA Expand() is a SILENT NO-OP on this combo (the
        # dropdown never opened; combo.descendants(ListItem) found
        # nothing) -- the QUEUE-SOLVE3 enumeration pattern does not
        # transfer. The VB6 combo is a native Win32 control, so
        # CB_GETCOUNT (0x0146) / CB_GETLBTEXT (0x0148) /
        # CB_GETCURSEL (0x0147) work directly. If that yields no
        # items, fall back to blind select() over candidates,
        # checking after each that the value moved off "?" AND
        # 'Write to Printer' appears in the UIA tree.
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
                # --- win32 item discovery on the combo HWND ---
                win32_items: list[str] = []
                win32_error = None
                try:
                    import win32gui  # noqa: E402
                    hwnd = combo.handle
                    outcome["combo_hwnd"] = int(hwnd)
                    count = win32gui.SendMessage(hwnd, 0x0146, 0, 0)
                    outcome["combo_count_win32"] = int(count)
                    cur = win32gui.SendMessage(hwnd, 0x0147, 0, 0)
                    outcome["combo_cursel_win32"] = int(cur)
                    for k in range(int(count)):
                        buf = win32gui.PyMakeBuffer(512)
                        win32gui.SendMessage(hwnd, 0x0148, k, buf)
                        # Round 4: decode as UTF-16LE (CB_GETLBTEXTW);
                        # round 3's single-NUL split kept one letter.
                        win32_items.append(_decode_cb_text(bytes(buf)))
                except Exception as e:  # noqa: BLE001
                    win32_error = repr(e)
                outcome["combo_items_win32"] = win32_items
                outcome["combo_win32_error"] = win32_error
                # --- best-effort UIA expand, then top-level window
                # enumeration (catches a separate ComboLBox popup
                # if one exists) ---
                try:
                    combo.expand()
                    outcome["combo_expand_attempt"] = "expand() called"
                except Exception as e:  # noqa: BLE001
                    outcome["combo_expand_attempt"] = repr(e)
                time.sleep(0.5)
                try:
                    outcome["top_level_after_expand"] = dump_dialogs(
                        driver.proc.pid)
                except Exception as e:  # noqa: BLE001
                    outcome["top_level_after_expand_error"] = repr(e)
                outcome["screenshot_after_option_open"] = _shot(
                    out_form, f"{NAME}-after-output-option-open.png")
                # --- pick an item ---
                pick = None
                # Items of length <= 1 are TRUNCATED win32 reads
                # (round 3: the CB_GETLBTEXTW buffer split on a
                # single NUL kept one letter, "M"/"I") -- never
                # select them; go straight to blind select.
                real = [x for x in win32_items
                        if x not in ("?", "") and len(x) > 1]
                if real:
                    for cand in real:
                        if ("flow" in cand.lower()
                                or "max" in cand.lower()):
                            pick = cand
                            break
                    if pick is None:
                        pick = real[0]
                if pick is not None:
                    try:
                        combo.select(pick)
                        outcome["output_option_picked"] = pick
                        outcome["output_option_pick_via"] = \
                            "win32 discovery"
                    except Exception as e:  # noqa: BLE001
                        # Round 4: a failed select FALLS THROUGH to
                        # blind select instead of aborting the pick
                        # (round 3 died here on select("M")).
                        outcome["win32_pick_error"] = repr(e)
                        pick = None
                if pick is None:
                    # FALLBACK: blind select() over candidates.
                    attempts = []
                    for cand in ("Maximum Flow", "Max Flow",
                                 "Flow", "Iterations", "Scenario1",
                                 "Comparative Analysis"):
                        try:
                            combo.select(cand)
                            time.sleep(0.5)
                            try:
                                cur_val = combo.iface_value.CurrentValue
                            except Exception:  # noqa: BLE001
                                cur_val = None
                            try:
                                has_printer = out_form.child_window(
                                    title="Write to Printer",
                                    control_type="Button").exists(timeout=2)
                            except Exception:  # noqa: BLE001
                                has_printer = False
                            attempts.append({"candidate": cand,
                                           "current_value": cur_val,
                                           "write_to_printer":
                                               bool(has_printer)})
                            if (cur_val not in ("?", "", None)
                                    and has_printer):
                                pick = cand
                                outcome["output_option_picked"] = cand
                                outcome["output_option_pick_via"] = \
                                    "blind select"
                                break
                        except Exception as e:  # noqa: BLE001
                            attempts.append({"candidate": cand,
                                           "error": repr(e)})
                            continue
                    outcome["select_attempts"] = attempts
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
    lines = ["# Network flow solve probe (MAXIMAL FLOW) ROUND 4 — MANIFEST", "",
             "Known 4-node Max Flow (source N1, sink N4; capacities",
             "N1->N2 10, N1->N3 10, N2->N3 2, N2->N4 4, N3->N4 10):",
             "max flow 16 (min cut {N1,N2}|{N3,N4} = 10+2+4).", "",
             "Round 3 proved the win32 CB_GETCOUNT/CB_GETLBTEXT read",
             "works (count 2) but decoded the UTF-16LE buffer as",
             "single bytes (\"M\"/\"I\") and died on select(\"M\");",
             "round 4 decodes UTF-16LE, treats 1-char items as",
             "truncated, falls through to blind select on a failed",
             "select, and adds \"Iterations\" to the candidates.", ""]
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
