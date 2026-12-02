#!/usr/bin/env python3
"""Black-box probe: how does TORA lay a Transportation problem out
in its input grid?

RE groundwork (FASE-3-TRANSPORT.md, PROVEN): Transportation = type 4,
L1 = 4000; same reader FUN_00453cc0 / writer FUN_00453220 as LP;
header L1=4000, L2/L3/L4 = the same three globals as LP (first guess
5/2/1, copied from test.txt), L5 = title, L6 = #sources, L7 =
#destinations; data section row-major, one quoted field per grid
cell; grid ROWS = sources+3, COLS = destinations+3.

What is OPEN: the exact data-section field count and where
supply/demand cells sit in the grid. This probe writes a 2x2
Transportation file whose 25 data fields are position-encoded
distinct numbers (row r, col c -> r*10+c, i.e. 11..55), loads it in
the REAL TORA, and stops on the input screen (stop_at_input hook)
with a screenshot OF THE FORM plus a full control dump. Where each
number lands on the grid IS the cell map. A rejection dialog is
also a result: it is recorded verbatim (it would mean the
L2/L3/L4 guess or the field count is wrong).

One case only: TRANS-2x2 (balanced: supply 100+200, demand
150+150 — the numbers are only labels here; the probe asserts
nothing about solving).

Usage (Windows, inside bridge/):
  python probe_transport_grid.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-grid/):
  RESULTS.json, MANIFEST.md, TRANS-2x2.txt, TRANS-2x2-dump.txt,
  TRANS-2x2-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "transport-grid")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

# Menu caption of the Transportation module (FASE-3 §1: control
# mnuTansportation, caption "&Transportation model"). The driver
# elects this module before opening the file: the reader validates
# L1 against the ELECTED module, and a 4000 file opened while LP is
# elected gets the module-mismatch warning (run 46682882071).
MODULE = "Transportation model"


def grid_dims(sources: int, destinations: int) -> tuple[int, int]:
    """Grid ROWS/COLS for a Transportation problem (FASE-3 §4.1)."""
    return sources + 3, destinations + 3


def build_transport_file(sources: int, destinations: int, title: str,
                         l2: str = "5", l3: str = "2",
                         l4: str = "1") -> list[str]:
    """Lines of a Transportation problem file.

    Header per FASE-3 §5.1; data section = full grid row-major, one
    quoted field per cell, position-encoded (r*10+c) so the grid
    screenshot reveals the cell map.
    """
    rows, cols = grid_dims(sources, destinations)
    lines = ["4000", l2, l3, l4, f'"{title}"', str(sources),
             str(destinations)]
    for r in range(1, rows + 1):
        for c in range(1, cols + 1):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def inspect_grid(path: str, tora_path: str | None,
                 workdir: str) -> dict:
    """Load the file in TORA and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-2x2", "file": os.path.basename(path)}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        # Full control tree of the live form, via the driver's own
        # dump (print_control_identifiers — plain print_identifiers
        # does not resolve on a WindowSpecification, transgrid1).
        driver._dump_identifiers(form, "TRANS-2x2-grid")
        outcome["dump"] = "dump-TRANS-2x2-grid.txt"
        shot_path = os.path.join(OUTDIR, "TRANS-2x2-grid.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
    except ToraGuiStepError as e:
        outcome["reached_input_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:
            outcome["dialogs"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_input_screen"] = False
        outcome["error"] = repr(e)
        outcome["dialogs"] = []
    finally:
        try:
            driver.close()
        except Exception:
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Transportation grid-layout probe — MANIFEST", "",
             "2x2 Transportation file, 25 position-encoded data fields",
             "(row r, col c -> r*10+c). Where each number lands on the",
             "input grid IS the cell map.", ""]
    lines.append("| Case | Input screen | Grid screenshot | Note |")
    lines.append("|---|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_input_screen") else "NO"
        shot = r.get("screenshot", "-")
        note = r.get("error", "grid visible — read the cell map")[:60]
        lines.append(f"| {r['name']} | {reached} | {shot} | {note} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "TRANS-2x2.txt")
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\r\n".join(build_transport_file(2, 2, "TransTest 2x2")))
        f.write("\r\n")
    results = [inspect_grid(path, args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
