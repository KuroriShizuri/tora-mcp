#!/usr/bin/env python3
"""Black-box probe: does a COMPLETE small Transportation file fill
the grid? (TRANS-FULL.)

BACKGROUND: TRANS-L2 (run 46690437217, CLEAN file) vindicated the
FASE-3 header model -- title=L5, sources=L6, dests=L7, grid
(sources+3)x(dests+3) with row labels S1..Sn + Demand and column
labels D1..Dn + Supply. But the grid's DATA cells stayed EMPTY:
the file sent only 35 data fields for a 6x9 problem, while the
reader expects the full data section -- (sources+1)x(dests+1)
fields -- and on EOF leaves the grid blank (all-or-nothing fill;
the misaligned double-CR files placed 5 fields only because their
misread grid was 3x7 with a 5-field expectation). So this probe
sends a small 2x2 problem with the COMPLETE 9-field data section
and checks the grid fills.

PROBLEM (balanced 2x2, unique optimum): costs [[1,5],[4,2]],
supply [10,20], demand [15,15]. Optimum cost 60 at
x=(10,0,5,15) -- a later solve probe will check it.

FILE (16 lines): L1=4000, L2=5, L3=2, L4=1, L5="Trans 2x2",
L6=2, L7=2, then 9 data fields row-major over the data area
(costs + supply per source row, then demands + total):
  1.00 5.00 10.00 | 4.00 2.00 20.00 | 15.00 15.00 30.00

The probe also recons the Transport SOLVE menu (the driver's
LP-style flow -- Algebraic -> Final solution -- may not apply
here): after the input screen it clicks SOLVE Menu, dumps the
popup, clicks Solve Problem, and dumps again, recording the
submenu items. It does NOT guess further clicks.

Usage (Windows, inside bridge/):
  python probe_transport_full.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-full/):
  RESULTS.json, MANIFEST.md, TRANS-FULL.txt, TRANS-FULL-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "transport-full")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Transportation model"
HEADER = ["4000", "5", "2", "1", '"Trans 2x2"', "2", "2"]
# Row-major over the 3x3 data area: costs+supply per source row,
# then demands + total.
DATA = ["1.00", "5.00", "10.00",
        "4.00", "2.00", "20.00",
        "15.00", "15.00", "30.00"]


def build_file() -> list[str]:
    lines = list(HEADER)
    lines.extend(f'"{v}"' for v in DATA)
    return lines


def _menu_items(form) -> list[str]:
    """MenuItem titles under the form (best effort)."""
    try:
        items = form.descendants(control_type="MenuItem")
        return sorted({i.window_text() for i in items if i.window_text()})
    except Exception:  # noqa: BLE001
        return []


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file, screenshot the grid, recon the SOLVE menu."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-FULL", "file": os.path.basename(path),
                     "header_sent": {"l1": "4000", "l5": "Trans 2x2",
                                     "l6": "2", "l7": "2"},
                     "data_fields": len(DATA)}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        app = result.get("app")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "TRANS-FULL-grid")
        outcome["dump"] = "dump-TRANS-FULL-grid.txt"
        shot_path = os.path.join(OUTDIR, "TRANS-FULL-grid.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:  # noqa: BLE001
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        # SOLVE-menu recon (best effort, never fails the probe).
        recon: dict = {}
        try:
            form.child_window(title="SOLVE Menu",
                              control_type="Button").click_input()
            time.sleep(1.5)
            driver._dump_identifiers(form, "TRANS-FULL-solve-menu")
            recon["solve_menu_dump"] = "dump-TRANS-FULL-solve-menu.txt"
            recon["solve_menu_items"] = _menu_items(form)
            try:
                form.child_window(title="Solve Problem",
                                  control_type="MenuItem").click_input()
                time.sleep(1.5)
                driver._dump_identifiers(
                    form, "TRANS-FULL-solve-problem")
                recon["solve_problem_dump"] = \
                    "dump-TRANS-FULL-solve-problem.txt"
                recon["solve_problem_items"] = _menu_items(form)
            except Exception as e:  # noqa: BLE001
                recon["solve_problem_error"] = repr(e)
        except Exception as e:  # noqa: BLE001
            recon["solve_menu_error"] = repr(e)
        outcome["solve_recon"] = recon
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
    lines = ["# Transportation full-file probe — MANIFEST", "",
             "TRANS-FULL: 2x2 balanced (costs [[1,5],[4,2]], supply",
             "[10,20], demand [15,15]), 9-field data section. A",
             "filled grid confirms the data layout; the SOLVE-menu",
             "recon shows how the driver must continue to solve.", ""]
    lines.append("| Case | Input screen | Edits | Solve menu items |")
    lines.append("|---|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_input_screen") else "NO"
        edits = "; ".join(
            str(e.get("value_pattern", e.get("window_text", "?")))
            for e in r.get("edits", []))
        items = "; ".join(
            r.get("solve_recon", {}).get("solve_menu_items", []))
        lines.append(f"| {r['name']} | {reached} | {edits} | {items} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "TRANS-FULL.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(build_file()))
        f.write("\r\n")
    results = [inspect(path, args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
