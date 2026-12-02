#!/usr/bin/env python3
"""Black-box probe: Network header layout -- what REALLY drives
the "How many N?" box and the grid size? See FASE-3-NETWORK.
File: L1=7001 (MST), L2=11, L3=22, L4=33, distinctive values;
data fields position-encoded ("rc.00"), extra field "77.00".
Layout: 6 header lines (L1-L5 + L6 = nodes, NO L7/L8) +
(dim+1)x(dim+1) matrix fields + ONE extra field.
EXPECTED if the model is right: title="NETTITLE", N="4",
grid 6 rows x 6 cols. The "Network models" menu opens a subtype
submenu; the driver picks it by substring ("Spanning").

Usage (Windows, inside bridge/):
  python probe_network_header.py [--tora-path C:\tora-test\tora.exe]
Output (bridge/experiments/network-header/):
  RESULTS.json, MANIFEST.md, NET-HDR.txt, NET-HDR-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "network-header")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

EXTRA_ARGS = {"submodule": "Spanning"}
MODULE = "Network models"

HDR = {"l1": "7001", "l2": "11", "l3": "22", "l4": "33",
       "title": "NETTITLE", "l6": "4"}


def build_vary_file() -> list[str]:
    """NET-HDR lines: 6 header lines + 5x5 matrix fields + extra."""
    lines = [HDR["l1"], HDR["l2"], HDR["l3"], HDR["l4"],
             f'"{HDR["title"]}"', HDR["l6"]]
    for r in range(1, 6):
        for c in range(1, 6):
            lines.append(f'"{r * 10 + c}.00"')
    lines.append('"77.00"')
    return lines


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file in TORA and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "NET-HDR", "file": os.path.basename(path),
                     "header_sent": HDR}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE, **EXTRA_ARGS)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "NET-HDR-grid")
        outcome["dump"] = "dump-NET-HDR-grid.txt"
        shot_path = os.path.join(OUTDIR, "NET-HDR-grid.png")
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
    lines = ["# NET-HDR header probe — MANIFEST", "",
             "NET-HDR: L1=7001, L2=11, L3=22, L4=33, L5=\"NETTITLE\", L6=4;",
             "matrix 5x5 position-encoded (r*10+c) + extra 77.00.",
             "Decides what drives the How many N? box / grid size",
             "and where the extra field lands.", ""]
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
    path = os.path.join(OUTDIR, "NET-HDR.txt")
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
