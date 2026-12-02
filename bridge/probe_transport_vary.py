#!/usr/bin/env python3
"""Black-box probe: what REALLY drives the Transportation "No. of
Sources" box and the grid size?

BACKGROUND (TRANS-HDR run 46686249814 + TRANS-SMALL run
46687384551): the boxes show title=L3, dests=L4, but sources=0
in BOTH probes -- even in TRANS-SMALL where L5="2" is NUMERIC.
So sources is NOT Val(L5) (that theory is DEAD: Val("2")=2, yet
the box showed 0). Both probes also had L6=3, so three models
remain live: sources is a constant 0; sources = L6 (and 3 happens
to display as 0??); sources = L6-3 (3-3=0 in both probes).
The data fill (TRANS-SMALL, fully visible 3x7 grid) placed
exactly 5 fields -- lines 5,6,7 at row 1 cols 2,4,6 and lines
8,9 at row 2 cols 2,4 -- then stopped with (2,6) empty. 5 could
be L7, or (sources+1)*(dests+1), or (ROWS-2)*(COLS-2); the
HDR probe (36 cols) placed >=21 fields with row 2 starting at
col 3, consistent with a col+=2 wrap rule (col -= COLS-1 at row
end), which also explains SMALL's row 2 starting at col 2.

METHOD: TRANS-VARY changes the two lines both probes held
fixed -- L5="9" (different numeric) and L6=6, L7=9 -- while
keeping L4=4 (COLS=7, grid fits on screen). Predictions:
  sources box: 0 (constant) / 6 (L6) / 3 (L6-3) / 9 (Val(L5))
  grid ROWS:   3 / 9 / 6 / 12
  fields placed: 5 (L7 was 5 in SMALL; now L7=9) / 9 (L7) /
    35 ((sources+1)*(dests+1) if sources=6)
One screenshot + the live Edit values decide all of them.

Usage (Windows, inside bridge/):
  python probe_transport_vary.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-vary/):
  RESULTS.json, MANIFEST.md, TRANS-VARY.txt, TRANS-VARY-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "transport-vary")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Transportation model"

# Vary what both earlier probes held fixed: L5 (numeric "9") and
# L6=6, L7=9. L4=4 keeps COLS=7 so the grid fits on screen.
HDR = {"l1": "4000", "l2": "11", "l3": "22", "l4": "4",
       "title": "9", "l6": "6", "l7": "9"}


def build_vary_file() -> list[str]:
    """TRANS-VARY lines: 7 header lines + 5x7 position-encoded data."""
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
    outcome: dict = {"name": "TRANS-VARY", "file": os.path.basename(path),
                     "header_sent": HDR}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "TRANS-VARY-grid")
        outcome["dump"] = "dump-TRANS-VARY-grid.txt"
        shot_path = os.path.join(OUTDIR, "TRANS-VARY-grid.png")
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
    lines = ["# Transportation vary probe — MANIFEST", "",
             "TRANS-VARY: L2=11, L3=22, L4=4, L5=\"9\", L6=6, L7=9;",
             "data 5x7 position-encoded (r*10+c). Decides what drives",
             "the sources box / grid ROWS and how many data fields",
             "the reader places.", ""]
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
    path = os.path.join(OUTDIR, "TRANS-VARY.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(build_vary_file()))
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
