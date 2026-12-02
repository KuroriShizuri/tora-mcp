#!/usr/bin/env python3
"""Black-box probe: which file lines does TORA's Transportation reader
actually put into the title / #sources / #destinations boxes?

BACKGROUND (run 46685014431, trans3): the module election now works
("Transportation model" elected via found_index=0) and the 2x2 file
loads WITHOUT the module-mismatch warning -- L1=4000 is accepted.
BUT the header lands wrong: the form showed Problem Title "2",
No. of Sources "0", No. of Dest'ns "1", while the file says
L5="TransTest 2x2", L6=2, L7=2 -- and the title string itself
appeared in grid cell (1,2). That contradicts the static model
(FASE-3-TRANSPORT.md §5.1/§5.2: common header reads L1..L5, then
case 4 reads L6/L7 as lines 6/7). The black box wins over the
decompile reading; the mapping is OPEN until this probe answers it.

METHOD: one file, TRANS-HDR, with a DISTINCTIVE value on EVERY
header line (L2=11, L3=22, L4=33, L5="TITLE", L6=3, L7=4) and
position-encoded data fields (10x10, r*10+c -> 11..110). Whatever
the three textboxes show, the line it came from is identified by
value alone. The probe also reads the Edit controls' live text
through UIA (ValuePattern first, window_text/texts as fallback) so
the answer is in RESULTS.json, not only in the screenshot -- plus
the form screenshot as visual backup.

Usage (Windows, inside bridge/):
  python probe_transport_header.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/transport-header/):
  RESULTS.json, MANIFEST.md, TRANS-HDR.txt, TRANS-HDR-grid.png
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

OUTDIR = os.path.join(HERE, "experiments", "transport-header")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Transportation model"

# Distinctive header values: every line identifiable by value alone.
HDR = {"l1": "4000", "l2": "11", "l3": "22", "l4": "33",
       "title": "TITLE", "l6": "3", "l7": "4"}


def build_header_file() -> list[str]:
    """TRANS-HDR lines: 7 header lines + 10x10 position-encoded data."""
    lines = [HDR["l1"], HDR["l2"], HDR["l3"], HDR["l4"],
             f'"{HDR["title"]}"', HDR["l6"], HDR["l7"]]
    for r in range(1, 11):
        for c in range(1, 11):
            lines.append(f'"{r * 10 + c}.00"')
    return lines


def read_edit_texts(form) -> list[dict]:
    """Live text of every Edit on the form, best-effort, several
    accessors each (UIA ValuePattern first). Never raises."""
    edits: list[dict] = []
    try:
        children = form.children(control_type="Edit")
    except Exception as e:  # noqa: BLE001
        return [{"error": repr(e)}]
    for w in children:
        info: dict = {}
        try:
            info["auto_id"] = w.element_info.automation_id
        except Exception:  # noqa: BLE001
            pass
        try:
            r = w.rectangle()
            info["rect"] = [r.left, r.top, r.right, r.bottom]
        except Exception:  # noqa: BLE001
            pass
        for accessor in ("value_pattern", "window_text", "texts"):
            try:
                if accessor == "value_pattern":
                    info[accessor] = w.iface_value.CurrentValue
                elif accessor == "window_text":
                    info[accessor] = w.window_text()
                else:
                    info[accessor] = w.texts()
            except Exception as e:  # noqa: BLE001
                info[accessor + "_error"] = repr(e)[:120]
        edits.append(info)
    # Top-to-bottom = title, sources, dests (labels sit left of them).
    edits.sort(key=lambda e: (e.get("rect") or [0, 0])[1])
    return edits


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    """Load the file in TORA and stop on the input screen. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": "TRANS-HDR", "file": os.path.basename(path),
                     "header_sent": HDR}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        driver._dump_identifiers(form, "TRANS-HDR-grid")
        outcome["dump"] = "dump-TRANS-HDR-grid.txt"
        shot_path = os.path.join(OUTDIR, "TRANS-HDR-grid.png")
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
    lines = ["# Transportation header-mapping probe — MANIFEST", "",
             "TRANS-HDR: L2=11, L3=22, L4=33, L5=\"TITLE\", L6=3, L7=4;",
             "data 10x10 position-encoded (r*10+c). Whichever value each",
             "textbox shows identifies the file line it came from.", ""]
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
    path = os.path.join(OUTDIR, "TRANS-HDR.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(build_header_file()))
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
