#!/usr/bin/env python3
"""IP output-option probe round 2, automated on the Windows runner.

IP-SOLVE (run 46693572329) failed at solve/print-to-file: after
"Solve Problem" + "Go To Output Screen" the IP output screen is
NOT the LP output screen -- it shows a 'Select Output Option'
ComboBox and NO grid, NO 'All Iterations', NO 'Write to Printer'
in the UIA tree. The output appears only after an option is
picked (FASE-3-INTEGER §7: B&B OUTPUT SUMMARY vs B&B TREE).

ROUND 1 (run 46694645254) failed on a lookup quirk, not on TORA:
searching the GroupBox by title matched 50 hidden frames
(the shared output form hosts one per module). This round finds
the ComboBox by its auto_id (15, unique in the dump) and reads
its items via win32 CB_GETCOUNT/CB_GETLBTEXT. The screen shows
the ComboBox currently on "2"; this round tries "1" first and
falls back to "2", printing after each pick. The win32 child dump
proved 'Write to Printer' DOES exist on this form (hidden), so the
print path is reachable once an option is picked.

Usage (Windows, inside bridge/):
  python probe_ip_output2.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/ip-output/):
  RESULTS.json, MANIFEST.md, REDDY-IP.txt,
  IP-OUTPUT-print.txt (when reached),
  IP-OUTPUT-*.png (screenshots)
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
from tora_problem import IPProblem, LPConstraint  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "ip-output2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE_IP = "Integer programming"


def build_ip() -> IPProblem:
    return IPProblem(
        title="Reddy IP", sense="Maximize",
        var_names=["Exterior", "Interior"], objective=[5.0, 4.0],
        constraints=[
            LPConstraint([6.0, 4.0], "<=", 24.0),
            LPConstraint([1.0, 2.0], "<=", 6.0),
            LPConstraint([-1.0, 1.0], "<=", 1.0),
            LPConstraint([0.0, 1.0], "<=", 2.0),
        ])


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


def _combo_items_win32(hwnd: int) -> list[str]:
    """Read a ComboBox's items via CB_GETCOUNT/CB_GETLBTEXT."""
    import win32gui
    import win32con
    n = win32gui.SendMessage(hwnd, win32con.CB_GETCOUNT, 0, 0)
    items = []
    for i in range(n):
        buf = win32gui.PyMakeBuffer(512)
        win32gui.SendMessage(hwnd, win32con.CB_GETLBTEXT, i, buf)
        items.append(bytes(buf).split(b"\x00")[0].decode("cp1252",
                                                         errors="replace"))
    return items


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "IP-OUTPUT2", "file": os.path.basename(path),
                     "expected": {"z": 20.0,
                                  "vars": {"Exterior": 4.0,
                                           "Interior": 0.0}}}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(
            os.path.abspath(path), validate=False, stop_at_output=True,
            module=MODULE_IP, solve_mode="ip")
        form = result.get("form")
        app = result.get("app")
        outcome["reached_output_screen"] = True
        driver._dump_identifiers(form, "IP-OUTPUT-screen")
        outcome["screenshot_screen"] = _shot(
            form, "IP-OUTPUT-screen.png")
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        # The output-option ComboBox -- by auto_id (15), NOT by
        # title: the shared form hosts ~50 hidden "Select Output
        # Option" frames and a title search is ambiguous (round 1).
        combo = form.child_window(auto_id="15", control_type="ComboBox",
                                  found_index=0)
        combo.wait("visible", timeout=10)
        outcome["combo_found"] = True
        try:
            edit = form.child_window(auto_id="1001",
                                     control_type="Edit", found_index=0)
            outcome["combo_current"] = edit.iface_value.CurrentValue
        except Exception as e:  # noqa: BLE001
            outcome["combo_current_error"] = repr(e)
        items: list[str] = []
        try:
            combo.expand()
            time.sleep(1.0)
            children = combo.descendants(control_type="ListItem")
            items = [c.window_text() for c in children if c.window_text()]
            outcome["combo_items_uia"] = items
        except Exception as e:  # noqa: BLE001
            outcome["combo_expand_error"] = repr(e)
        if not items:
            try:
                hwnd = combo.element_info.handle
                items = _combo_items_win32(hwnd)
                outcome["combo_items_win32"] = items
            except Exception as e:  # noqa: BLE001
                outcome["combo_win32_error"] = repr(e)
        outcome["combo_items"] = items
        # Try each item in turn ("1" first, then "2"): pick it,
        # print, and stop at the first one whose print file holds
        # the B&B OUTPUT SUMMARY with the optimum.
        outcome["pass"] = False
        for idx, it in enumerate(items):
            outcome.setdefault("attempts", []).append(
                {"item": it, "index": idx})
            try:
                combo.select(it)
                outcome["attempts"][-1]["select_via"] = "uia select(text)"
            except Exception:
                try:
                    combo.select(idx)
                    outcome["attempts"][-1]["select_via"] = \
                        "uia select(index)"
                except Exception as e:  # noqa: BLE001
                    outcome["attempts"][-1]["select_error"] = repr(e)
                    continue
            time.sleep(2.0)
            driver._dump_identifiers(
                form, f"IP-OUTPUT2-after-select-{idx}")
            outcome["attempts"][-1]["screenshot"] = _shot(
                form, f"IP-OUTPUT2-after-select-{idx}.png")
            try:
                text = driver._read_print_output(form)
            except Exception as e:  # noqa: BLE001
                outcome["attempts"][-1]["print_error"] = repr(e)
                continue
            fname = f"IP-OUTPUT2-print-{idx}.txt"
            with open(os.path.join(OUTDIR, fname),
                      "w", encoding="utf-8") as f:
                f.write(text)
            attempt = outcome["attempts"][-1]
            attempt["print_file"] = fname
            attempt["print_chars"] = len(text)
            attempt["has_bb_summary"] = ("B&B" in text
                                         and "OUTPUT SUMMARY" in text)
            attempt["optimum_20_found"] = ("Objective Value" in text
                                           and "20" in text)
            if attempt["has_bb_summary"] and attempt["optimum_20_found"]:
                outcome["pass"] = True
                outcome["has_bb_summary"] = True
                outcome["optimum_20_found"] = True
                outcome["print_file"] = fname
                break
    except ToraGuiStepError as e:
        outcome["reached_output_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            outcome["dialogs"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_output_screen"] = False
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
    lines = ["# IP output-option probe — MANIFEST", "",
             "REDDY-IP driven to the output screen; the 'Select Output",
             "Option' ComboBox must be picked before the B&B summary",
             "appears. PASS = B&B OUTPUT SUMMARY with optimum z=20.", ""]
    lines.append("| Case | Output screen | Combo items | Picked | "
                 "B&B summary | z=20 |")
    lines.append("|---|---|---|---|---|---|")
    for r in results:
        lines.append(f"| {r['name']} | "
                     f"{'yes' if r.get('reached_output_screen') else 'NO'} | "
                     f"{r.get('combo_items', '-')} | "
                     f"{r.get('picked', '-')} | "
                     f"{r.get('has_bb_summary', False)} | "
                     f"{r.get('optimum_20_found', False)} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "REDDY-IP.txt")
    build_ip().to_file(path)
    results = [inspect(path, args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0 if results[0].get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
