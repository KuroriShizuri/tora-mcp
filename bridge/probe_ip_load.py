#!/usr/bin/env python3
"""Black-box probe: does TORA's Integer Programming module accept
the 48-line file the RE groundwork predicts?

BACKGROUND (FASE-3-INTEGER, read-only RE): IP = type 5, L1 =
5000 PROVEN (writer type*1000; reader case 3/5 accepts 3000/
5000). Reader/writer/filter SAME as LP. L6 = nvars, L7 = ncons
PROVEN (reader + writer + ncons-recovery agree; L7 since
confirmed live by the LP format round 2). IP grid =
(ncons+7)x(nvars+3) vs LP (ncons+6)x(nvars+3); IP file = 8 +
(ncons+6)x(nvars+2) lines (48 for the Reddy shape vs LP's 44).
Flags live on the LAST grid row (DAT_0050b2b4 = ncons+6), so the
extra row sits somewhere BEFORE the flags row -- its content
and exact position are OPEN. The LP module IGNORES the integer
flag (lpgen2: INTFLAG/INTFLAG_N both z=1.5, X=1.5), so integer
problems must go through the IP module.

METHOD: two 48-line Reddy-shape files, both L1=5000, L6=2,
L7=4, flags ["y","y"]:
  IP-A: extra row (all empty) between the upper-bounds row and
    the flags row -- rows: names, obj, lower, upper, EXTRA,
    cons x4, flags. Flags land on the last row, as FASE-3 says.
  IP-B: extra row between the flags row and the constraints --
    rows: names, obj, lower, upper, flags, EXTRA, cons x4.
    Flags on row 5, contradicting FASE-3; the fallback if A fails.
Each is loaded with module="Integer programming" and stopped on
the input screen (stop_at_input hook). A "does not match format"
warning in the dialogs = rejection; a clean load + the grid
screenshot showing the Reddy values and the "y" flags = the
format is confirmed (and the screenshot shows WHERE the extra
row and the flags landed).

Usage (Windows, inside bridge/):
  python probe_ip_load.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/ip-load/):
  RESULTS.json, MANIFEST.md, IP-A.txt, IP-B.txt, *-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "ip-load")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Integer programming"

# Reddy Mikks as an IP problem. LP optimum (3, 1.5) z=21; the
# integer optimum is (4, 0) z=20 -- a later solve probe can check
# the IP module actually respects the flags.
NAMES = ["Exterior", "Interior"]
OBJ = ["5.00", "4.00"]
LOWER = ["0.00", "0.00"]
UPPER = ["infinity", "infinity"]
FLAGS = ["y", "y"]
CONS = [
    (["6.00", "4.00"], "<=", "24.00"),
    (["1.00", "2.00"], "<=", "6.00"),
    (["-1.00", "1.00"], "<=", "1.00"),
    (["0.00", "1.00"], "<=", "2.00"),
]
EXTRA = ["", "", "", ""]
HEADER = ["5000", "5", "2", "1", '"Reddy IP"', "2", "4", "Maximize"]


def _row(values: list[str]) -> list[str]:
    """One grid row in the file: nvars values + 2 empty fields."""
    return values + ["", ""]


def build_case(extra_position: str) -> list[str]:
    """48 lines. extra_position: 'A' = extra row before the flags
    row (flags last); 'B' = extra row after the flags row."""
    rows = [_row(NAMES), _row(OBJ), _row(LOWER), _row(UPPER)]
    if extra_position == "A":
        rows.append(EXTRA)
        for coeffs, sense, rhs in CONS:
            rows.append(coeffs + [sense, rhs])
        rows.append(_row(FLAGS))
    else:
        rows.append(_row(FLAGS))
        rows.append(EXTRA)
        for coeffs, sense, rhs in CONS:
            rows.append(coeffs + [sense, rhs])
    lines = list(HEADER)
    for r in rows:
        lines.extend(f'"{v}"' for v in r)
    return lines


def inspect(name: str, path: str, tora_path: str | None,
            workdir: str) -> dict:
    """Load one IP file and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": name, "file": os.path.basename(path),
                     "lines": len(open(path, encoding="utf-8").readlines())}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, f"{name}-grid")
        outcome["dump"] = f"dump-{name}-grid.txt"
        shot_path = os.path.join(OUTDIR, f"{name}-grid.png")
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
    lines = ["# Integer Programming load probe — MANIFEST", "",
             "IP-A: extra row before flags (flags last). IP-B: extra",
             "row after flags. Both 48 lines, L1=5000, L6=2, L7=4,",
             "flags [y,y]. A clean load = the IP file format is",
             "confirmed; the screenshot shows where the extra row",
             "and the flags landed.", ""]
    lines.append("| Case | Input screen | Mismatch warning | Edits |")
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
    results = []
    for name in ("IP-A", "IP-B"):
        path = os.path.join(OUTDIR, f"{name}.txt")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write("\r\n".join(build_case(name[-1])))
            f.write("\r\n")
        results.append(inspect(name, path, args.tora_path, workdir))
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
