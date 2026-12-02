#!/usr/bin/env python3
"""Black-box probe: which file lines drive the Integer Programming
input screen? (IP-HDR -- the TRANS-HDR treatment for IP.)

BACKGROUND (IP load probe, run 46689079235): BOTH 48-line files
(IP-A/IP-B) loaded with NO mismatch warning -- but the screens
were IDENTICAL, and nothing like the FASE-3-INTEGER model:
  - Form "INTEGER PROGRAMMING" (module elected OK).
  - Boxes: Problem Title "2", Nbr. of Variables "0", No. of
    Constraints "1" -- for a file whose lines are 5000, 5, 2, 1,
    "Reddy IP", 2, 4, "Maximize", ...
  - Grid "INPUT GRID - INTEGER PROGRAMMING": 3 columns (label |
    "Enter <, >, or =" | R.H.S.), 8 rows (header + 7): Var. Name,
    (blank), Constr 1, Lower Bound, Upper Bound, Unrestr'd
    (y/n)?, Integer (y/n)?. The middle column holds lines
    5,6,7,8,9,10,11 ("Reddy IP","2","4","Maximize","Exterior",
    "Interior","") -- one field per row.
So the IP reader consumes FOUR header lines (L1-L4), displays
L3 in the title box and L4 in the constraints box, shows 0 in
the variables box, and starts the data at line 5. FASE-3-
INTEGER's claim (shared LP header reading, L6=nvars, L7=ncons,
grid (ncons+7)x(nvars+3), flags on the last row) is FALSIFIED
as a description of what the reader DOES -- exactly the way
the Transport static model was falsified. The IP-A/IP-B
distinction was invisible because both files share lines 5-11.

METHOD: one file with a DISTINCTIVE value on every header
line -- L2=11, L3=22, L4=4, L5="TITLE", L6=6, L7=9 -- plus
10x10 position-encoded data fields. Each box's value names
its source line (all values distinct); the grid's ROWS/COLS
name the dimension drivers (ROWS 11 if L4, 16 if L7, 13 if
L6; COLS 3 if fixed, 9 if L6-driven); the middle column's
values name the fill start and count. The grid is small
enough (11 rows) to fit on screen.

Usage (Windows, inside bridge/):
  python probe_ip_header.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/ip-header/):
  RESULTS.json, MANIFEST.md, IP-HDR.txt, IP-HDR-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "ip-header")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Integer programming"

# One distinctive value per header line. L4=4 keeps the grid
# small (ROWS ~11) so it fits on screen.
HDR = {"l1": "5000", "l2": "11", "l3": "22", "l4": "4",
       "title": "TITLE", "l6": "6", "l7": "9"}


def build_hdr_file() -> list[str]:
    """IP-HDR lines: 7 header lines + 10x10 position-encoded data."""
    lines = [HDR["l1"], HDR["l2"], HDR["l3"], HDR["l4"],
             f'"{HDR["title"]}"', HDR["l6"], HDR["l7"]]
    for r in range(1, 11):
        for c in range(1, 11):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file in TORA and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "IP-HDR", "file": os.path.basename(path),
                     "header_sent": HDR}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "IP-HDR-grid")
        outcome["dump"] = "dump-IP-HDR-grid.txt"
        shot_path = os.path.join(OUTDIR, "IP-HDR-grid.png")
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
    lines = ["# Integer Programming header probe — MANIFEST", "",
             "IP-HDR: L2=11, L3=22, L4=4, L5=\"TITLE\", L6=6, L7=9;",
             "data 10x10 position-encoded. Each box value names its",
             "source line; grid ROWS/COLS name the dimension",
             "drivers; middle-column values name the fill.", ""]
    lines.append("| Case | Input screen | Mismatch | Edits (top-to-bottom) |")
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
    path = os.path.join(OUTDIR, "IP-HDR.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(build_hdr_file()))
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
