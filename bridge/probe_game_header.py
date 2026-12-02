#!/usr/bin/env python3
"""Black-box probe: Game header layout -- what REALLY drives the
"No. of Strategies A/B" boxes and the grid size? See FASE-3-GAME.
File: L1=9000, L2=11, L3=22, L4=33, distinctive values so any box
they land in is visible; payoff fields position-encoded ("rc.00").
Layout: 7 header lines (L1-L7, NO L8) + m x n payoff fields.
EXPECTED if the model is right: title="GTITLE", A="2", B="3",
grid 3 rows x 4 cols (rows = Player A, cols = Player B).

Usage (Windows, inside bridge/):
  python probe_game_header.py [--tora-path C:\tora-test\tora.exe]
Output (bridge/experiments/game-header/):
  RESULTS.json, MANIFEST.md, GAME-HDR.txt, GAME-HDR-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "game-header")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

EXTRA_ARGS = {}
MODULE = "Zero-Sum Games"

HDR = {"l1": "9000", "l2": "11", "l3": "22", "l4": "33",
       "title": "GTITLE", "l6": "2", "l7": "3"}


def build_vary_file() -> list[str]:
    """GAME-HDR lines: 7 header lines + 2x3 position-encoded payoffs."""
    lines = [HDR["l1"], HDR["l2"], HDR["l3"], HDR["l4"],
             f'"{HDR["title"]}"', HDR["l6"], HDR["l7"]]
    for r in range(1, 3):
        for c in range(1, 4):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file in TORA and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "GAME-HDR", "file": os.path.basename(path),
                     "header_sent": HDR}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE, **EXTRA_ARGS)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "GAME-HDR-grid")
        outcome["dump"] = "dump-GAME-HDR-grid.txt"
        shot_path = os.path.join(OUTDIR, "GAME-HDR-grid.png")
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
    lines = ["# GAME-HDR header probe — MANIFEST", "",
             "GAME-HDR: L1=9000, L2=11, L3=22, L4=33, L5=\"GTITLE\", L6=2, L7=3;",
             "payoffs 2x3 position-encoded (r*10+c). Decides what",
             "drives the No. of Strategies A/B boxes / grid size",
             "and whether rows = Player A, cols = Player B.", ""]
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
    path = os.path.join(OUTDIR, "GAME-HDR.txt")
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
