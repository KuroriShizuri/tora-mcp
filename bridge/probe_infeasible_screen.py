#!/usr/bin/env python3
"""Diagnostic probe: what does TORA's output screen look like for
infeasible / unbounded LPs?

LP-general probe run 46679500514: INFEASIBLE and UNBOUNDED loaded and
solved fine, but the driver failed at solve/print-to-file — the
'Write to Printer' button was not found on the form after clicking
'All Iterations'. Either the output screen for these statuses has
different buttons, or the solve ends on a different screen entirely.

This probe stops at the output screen (the driver's stop_at_output
hook, right after the 'All Iterations' click) with TORA still alive,
and records: the full control tree of the form, the list of all
button titles, whether 'Write to Printer' exists, any top-level
dialogs of the TORA process, and a screenshot OF THE FORM (not the
whole desktop — the lp-general failure screenshots caught the
runner's terminal because TORA had already closed).

Cases reuse the lp-general builders (INFEASIBLE, UNBOUNDED).
No solving verdict is asserted: the probe exits 0 when it ran;
RESULTS.json carries the findings.

Usage (Windows, inside bridge/):
  python probe_infeasible_screen.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/infeasible-screen/):
  RESULTS.json, MANIFEST.md, <case>-dump.txt, <case>-screen.png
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
from probe_lp_general import build_cases  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "infeasible-screen")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

CASES = ("INFEASIBLE", "UNBOUNDED")


def screen_summary(button_titles: list[str]) -> dict:
    """Pure: what the button list says about the screen."""
    titles = sorted(set(button_titles))
    return {
        "buttons": titles,
        "has_write_to_printer": "Write to Printer" in titles,
        "has_all_iterations": "All Iterations" in titles,
        "has_next_iteration": "Next Iteration" in titles,
        "has_exit_tora": "Exit TORA" in titles,
        "has_main_menu": "MAIN Menu" in titles,
        "has_solve_menu": "SOLVE Menu" in titles,
    }


def inspect_case(name: str, path: str, tora_path: str | None,
                 workdir: str) -> dict:
    """Drive one case to the output screen and record what is there.
    Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": name, "file": os.path.basename(path)}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_output=True)
        form = result.get("form")
        app = result.get("app")
        outcome["reached_output_screen"] = True
        # Full control tree of the live form, via the driver's own
        # dump (print_control_identifiers — plain print_identifiers
        # does not resolve on a WindowSpecification, infscr1).
        driver._dump_identifiers(form, f"{name}-screen")
        outcome["dump"] = f"dump-{name}-screen.txt"
        # Button titles on the form.
        try:
            titles = [b.window_text() for b in
                      form.descendants(control_type="Button")]
            outcome.update(screen_summary(titles))
        except Exception as e:
            outcome["buttons_error"] = repr(e)
        # Screenshot OF THE FORM while TORA is still alive.
        shot_path = os.path.join(OUTDIR, f"{name}-screen.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs"] = dump_dialogs(driver.proc.pid)
    except ToraGuiStepError as e:
        outcome["reached_output_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs"] = dump_dialogs(driver.proc.pid)
        except Exception:
            outcome["dialogs"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_output_screen"] = False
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
    lines = ["# Infeasible / unbounded output-screen probe — MANIFEST", "",
             "What is on TORA's output screen after 'All Iterations' for",
             "problems with no optimal solution?", ""]
    lines.append("| Case | Output screen | Write to Printer | Buttons |")
    lines.append("|---|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_output_screen") else "NO"
        printer = ("yes" if r.get("has_write_to_printer") else
                   ("no" if r.get("reached_output_screen") else "-"))
        buttons = ", ".join(r.get("buttons", [])) or r.get("error", "?")[:60]
        lines.append(f"| {r['name']} | {reached} | {printer} | {buttons} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    cases = build_cases()
    results = []
    for name in CASES:
        path = os.path.join(OUTDIR, f"{name}.txt")
        cases[name].to_file(path)
        results.append(inspect_case(name, path, args.tora_path, workdir))
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
