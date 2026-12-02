#!/usr/bin/env python3
"""Black-box probe: where does the Integer Programming data section
land in the grid? (IP-GRID.)

BACKGROUND: IP-HDR (run 46690443820, CLEAN file) vindicated the
FASE-3 header model -- title=L5, nvars=L6, ncons=L7, grid
(ncons+7)x(nvars+3) -- but the data fill stayed a puzzle: with
L6=6, L7=9 and 100 data fields, only ONE value ("11.00", the
first data field) appeared, in row 2's label column. The file
was also 20 fields short of the (ncons+6)x(nvars+2) = 120 the
model predicts, so the fill may have aborted on EOF. This probe
sends a SMALL COMPLETE file and watches every field land.

FILE (40 lines): L1=5000, L2=5, L3=2, L4=1, L5="IP Grid 2x2",
L6=2, L7=2, L8="Maximize", then (ncons+6)x(nvars+2) = 8x4 = 32
position-encoded data fields ("11.00".."84.00", row r col c =
r*10+c). Grid should be (2+7)x(2+3) = 9 rows x 5 cols:
header + Var.Name + obj + Constr 1-2 + Lower + Upper +
Unrestr'd + Integer. The screenshot shows exactly where each
field lands (row-major? stride-2? which rows hold names/obj/
bounds/flags/constraints?).

Usage (Windows, inside bridge/):
  python probe_ip_grid.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/ip-grid/):
  RESULTS.json, MANIFEST.md, IP-GRID.txt, IP-GRID-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "ip-grid")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Integer programming"
HEADER = ["5000", "5", "2", "1", '"IP Grid 2x2"', "2", "2", "Maximize"]


def build_file() -> list[str]:
    """40 lines: 8 header + 8x4 position-encoded data fields."""
    lines = list(HEADER)
    for r in range(1, 9):
        for c in range(1, 5):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "IP-GRID", "file": os.path.basename(path),
                     "header_sent": {"l1": "5000", "l5": "IP Grid 2x2",
                                     "l6": "2", "l7": "2", "l8": "Maximize"},
                     "data_fields": 32}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "IP-GRID-grid")
        outcome["dump"] = "dump-IP-GRID-grid.txt"
        shot_path = os.path.join(OUTDIR, "IP-GRID-grid.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:  # noqa: BLE001
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        outcome["mismatch_warning"] = any(
            "does not match format" in (d or "") for d in outcome["dialogs"])
    except ToraGuiStepError as e:
        outcome["reached_input_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            outcome["dialogs"] = []
        outcome["mismatch_warning"] = any(
            "does not match format" in (d or "") for d in outcome["dialogs"])
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_input_screen"] = False
        outcome["error"] = repr(e)
        outcome["dialogs"] = []
        outcome["mismatch_warning"] = False
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Integer Programming grid probe — MANIFEST", "",
             "IP-GRID: 2 vars, 2 constraints, 8 header lines, 32",
             "position-encoded data fields (8x4). The screenshot",
             "shows where each field lands in the 9x5 grid.", ""]
    lines.append("| Case | Input screen | Mismatch | Edits |")
    lines.append("|---|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_input_screen") else "NO"
        edits = "; ".join(
            str(e.get("value_pattern", e.get("window_text", "?")))
            for e in r.get("edits", []))
        lines.append(f"| {r['name']} | {reached} | "
                     f"{r.get('mismatch_warning')} | {edits} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "IP-GRID.txt")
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
