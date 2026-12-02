#!/usr/bin/env python3
"""Black-box probe: is the Transportation data section the FULL
grid, row-major? (TRANS-FULL2.)

BACKGROUND: TRANS-FULL (run 46692086334) sent a 2x2 file with
the 9-field data section (costs + supply + demand + total) and
the grid stayed EMPTY. FASE-3-TRANSPORT §5.4 says the reader
loop is row-major, one field per cell, over the grid's rows/cols
(`__vbaRedim` 2D array sized by the grid) -- i.e. the data
section may be the FULL (sources+3)x(dests+3) grid = 25 fields
for 2x2, labels included. This probe sends exactly that: 25
position-encoded fields ("11.00".."55.00", 5 rows x 5 cols).
The grid screenshot shows which fields land where (or none):
if the header row shows 11.00/12.00/..., the file's fields ARE
the grid cells; if D1/D2/Supply survive, the labels are
generated and the data starts elsewhere.

The probe also recons the Transport SOLVE menu properly: after
the input screen it clicks SOLVE Menu, then dumps ALL top-level
windows (the popup may live outside the form) + a screenshot +
the form dump. TRANS-FULL's recon only scanned the form's
descendants and found just File/EditGrid/System -- the popup
(if any) was not in the form tree.

Usage (Windows, inside bridge/):
  python probe_transport_full2.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-full2/):
  RESULTS.json, MANIFEST.md, TRANS-FULL2.txt, TRANS-FULL2-grid.png,
  TRANS-FULL2-solve-menu.png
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

OUTDIR = os.path.join(HERE, "experiments", "transport-full2")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Transportation model"
HEADER = ["4000", "5", "2", "1", '"Trans 2x2"', "2", "2"]


def build_file() -> list[str]:
    """32 lines: 7 header + 5x5 position-encoded data fields."""
    lines = list(HEADER)
    for r in range(1, 6):
        for c in range(1, 6):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file, screenshot the grid, recon the SOLVE menu."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-FULL2",
                     "file": os.path.basename(path),
                     "header_sent": {"l1": "4000", "l5": "Trans 2x2",
                                     "l6": "2", "l7": "2"},
                     "data_fields": 25}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "TRANS-FULL2-grid")
        outcome["dump"] = "dump-TRANS-FULL2-grid.txt"
        shot_path = os.path.join(OUTDIR, "TRANS-FULL2-grid.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:  # noqa: BLE001
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        # SOLVE-menu recon: the popup may be a top-level window,
        # so dump ALL top-level dialogs + a screenshot, not just
        # the form's descendants.
        recon: dict = {}
        try:
            form.child_window(title="SOLVE Menu",
                              control_type="Button").click_input()
            time.sleep(2.0)
            recon["dialogs_after_solve_menu"] = dump_dialogs(
                driver.proc.pid)
            driver._dump_identifiers(form, "TRANS-FULL2-solve-menu")
            recon["solve_menu_dump"] = "dump-TRANS-FULL2-solve-menu.txt"
            shot2 = os.path.join(OUTDIR, "TRANS-FULL2-solve-menu.png")
            try:
                img = form.capture_as_image()
                if img is not None:
                    img.save(shot2)
                    recon["screenshot"] = os.path.basename(shot2)
            except Exception as e:  # noqa: BLE001
                recon["screenshot_error"] = repr(e)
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
    lines = ["# Transportation full-grid probe — MANIFEST", "",
             "TRANS-FULL2: 2x2, 25 position-encoded data fields",
             "(5x5, the full grid row-major). The grid screenshot",
             "shows the cell map; the SOLVE recon dumps every",
             "top-level window after the SOLVE Menu click.", ""]
    lines.append("| Case | Input screen | Edits | Dialogs after SOLVE Menu |")
    lines.append("|---|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_input_screen") else "NO"
        edits = "; ".join(
            str(e.get("value_pattern", e.get("window_text", "?")))
            for e in r.get("edits", []))
        dlgs = "; ".join(
            d.split(":")[0] for d in
            r.get("solve_recon", {}).get("dialogs_after_solve_menu", []))
        lines.append(f"| {r['name']} | {reached} | {edits} | {dlgs} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, "TRANS-FULL2.txt")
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
