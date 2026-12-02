#!/usr/bin/env python3
"""Black-box probe: Transportation file layout on a SMALL grid that
fits entirely on screen.

BACKGROUND (TRANS-HDR, run 46686249814): with L2=11, L3=22, L4=33,
L5="TITLE", L6=3, L7=4 the form showed title "22", sources "0",
dests "33", and the grid was 3 rows x 36 cols (sources+3 x dests+3
with sources=Val(L5)=0, dests=L4=33). The data fields landed on a
CHECKERBOARD: row 1 at cols 2,4,6,(8/9) = lines 5,6,7,8 and the
Demand row at cols 3,5,7 = lines 23,24,25 -- but most of the grid
was off-screen behind the horizontal scrollbar, so the pattern
could not be confirmed in full, and the "11.00" column (8 vs 9)
was ambiguous.

METHOD: TRANS-SMALL uses L4=4 (dests=4 -> COLS=7, fits on screen)
and a NUMERIC L5="2" (sources=2 -> ROWS=5, fits on screen), with
L3=22 and L6=3, L7=5 as controls. If the TRANS-HDR model holds,
the boxes show title "22" / sources "2" / dests "4", the grid is
5x7, and the data fields (lines 5,6,7,...) land on the checkerboard
(row 1: cols 2,4,6; row 2: cols 3,5; row 3: cols 2,4,6; Demand
row: cols 3,5). If instead the static model holds (title=L5,
sources=L6, dests=L7), the boxes show "2" / 3 / 5 and the grid is
6x8. Either way one screenshot decides everything: the whole grid
is visible, every cell readable.

Usage (Windows, inside bridge/):
  python probe_transport_small.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-small/):
  RESULTS.json, MANIFEST.md, TRANS-SMALL.txt, TRANS-SMALL-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "transport-small")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Transportation model"

# Small-grid header: L4=4 -> COLS=7; L5="2" -> sources=2 -> ROWS=5.
HDR = {"l1": "4000", "l2": "11", "l3": "22", "l4": "4",
       "title": "2", "l6": "3", "l7": "5"}


def build_small_file() -> list[str]:
    """TRANS-SMALL lines: 7 header lines + 5x7 position-encoded data."""
    lines = [HDR["l1"], HDR["l2"], HDR["l3"], HDR["l4"],
             f'"{HDR["title"]}"', HDR["l6"], HDR["l7"]]
    for r in range(1, 6):
        for c in range(1, 8):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file in TORA and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-SMALL", "file": os.path.basename(path),
                     "header_sent": HDR}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "TRANS-SMALL-grid")
        outcome["dump"] = "dump-TRANS-SMALL-grid.txt"
        shot_path = os.path.join(OUTDIR, "TRANS-SMALL-grid.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:  # noqa: BLE001
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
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
    lines = ["# Transportation small-grid probe — MANIFEST", "",
             "TRANS-SMALL: L2=11, L3=22, L4=4, L5=\"2\", L6=3, L7=5;",
             "data 5x7 position-encoded (r*10+c). Whole grid fits on",
             "screen: one screenshot shows every cell.", ""]
    lines.append("| Case | Input screen | Edits (top-to-bottom) |")
    lines.append("|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_input_screen") else "NO"
        edits = "; ".join(
            str(e.get("value_pattern", e.get("window_text", "?")))
            for e in r.get("edits", []))
        lines.append(f"| {r['name']} | {reached} | {edits} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "TRANS-SMALL.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(build_small_file()))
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
