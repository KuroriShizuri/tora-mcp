#!/usr/bin/env python3
"""Black-box format experiment, automated on the Windows runner.

For each variant in experiments/variants/ (plus the baseline
test-template.txt as a control), drive the REAL TORA through the
same GUI flow as the e2e test and record:
  - loads? (did the solve flow complete)
  - failing step + any error-dialog text (if it did not)
  - the solution (z, x1, x2) vs the baseline (3, 1.5, 21)

Variant failure is DATA, not script failure: the script exits 0
when every variant produced a recorded outcome. It exits 1 only
when the BASELINE fails (then the rig itself is broken and the
variant results are meaningless).

Usage (Windows, inside bridge/):
  python probe_format_variants.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/variants/):
  RESULTS.json, MANIFEST.md (filled), <variant>-print.txt,
  <variant>-failure.png (on failure), dump-*.txt (driver dumps)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BASELINE = {"z": 21.0, "variables": {"Exterior": 3.0, "Interior": 1.5}}
VARIANTS = ["L1-7", "L1-1", "L1-99999", "L2-1", "L2-9", "L4-2", "L4-0",
            "L6-1", "L6-3", "L6-4", "L3-1", "L3-3", "L7-1", "L7-3",
            "L7-5", "ALL"]
CHANGES = {
    "L1-7": "l1=3000->7", "L1-1": "l1=3000->1",
    "L1-99999": "l1=3000->99999",
    "L2-1": "l2=5->1", "L2-9": "l2=5->9",
    "L4-2": "l4=1->2", "L4-0": "l4=1->0",
    "L6-1": "l6=2->1", "L6-3": "l6=2->3", "L6-4": "l6=2->4",
    "L3-1": "l3=2->1", "L3-3": "l3=2->3",
    "L7-1": "l7=4->1", "L7-3": "l7=4->3", "L7-5": "l7=4->5",
    "ALL": "l1=3000->7, l2=5->1, l4=1->2, l6=2->3",
}
VARIANTS_DIR = os.path.join(HERE, "experiments", "variants")
RESULTS_JSON = os.path.join(VARIANTS_DIR, "RESULTS.json")
MANIFEST_MD = os.path.join(VARIANTS_DIR, "MANIFEST.md")


def verdict_for(outcome: dict) -> str:
    """Classify one variant outcome vs the baseline.

    same: solved optimal with the baseline numbers (line is inert
    for this problem). different: solved but with other numbers
    (line changes the problem). rejected: the flow failed before
    returning a solution (line is validated by TORA).
    solved-<status>: solved but TORA reported e.g. infeasible.
    """
    if not outcome.get("solved"):
        return "rejected"
    sol = outcome.get("solution", {})
    if sol.get("status") != "optimal":
        return f"solved-{sol.get('status', 'unknown')}"
    z = sol.get("objective_value")
    variables = sol.get("variables", {})
    if z is not None and abs(z - BASELINE["z"]) < 1e-6 and \
            all(abs(variables.get(k, 1e9) - v) < 1e-6
                for k, v in BASELINE["variables"].items()):
        return "same"
    return "different"


def render_manifest(results: list[dict]) -> str:
    """Filled MANIFEST.md table for the variant results."""
    lines = [
        "# Variant manifest — TORA LP header black-box experiment",
        "",
        "Base file: test.txt (Reddy Mikks). Known solution: "
        "x1=3, x2=1.5, z=21.",
        "",
        "Automated run on the GitHub Actions Windows runner "
        "(probe_format_variants.py): each variant was opened in the "
        "REAL TORA through the GUI and solved (ALL ITERATIONS); the "
        "solution was read from TORA's own print file.",
        "",
        "| File | Changed | Loads? | Error message | Solution same? |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        name = r["name"]
        loads = "yes" if r.get("solved") else "no"
        err = "-"
        if not r.get("solved"):
            err = (r.get("step", "?") + ": " +
                   (r.get("error", "") or "")[:200]).replace("|", "/")
            dialogs = r.get("dialogs") or []
            if dialogs:
                err += " | dialogs: " + " // ".join(dialogs)[:300]
        sol = r.get("solution", {})
        if not r.get("solved"):
            same = "-"
        elif r.get("verdict") == "same":
            same = "same"
        else:
            same = (f"{r.get('verdict')} "
                    f"(z={sol.get('objective_value')}, "
                    f"{sol.get('variables')})")
        lines.append(f"| variant-{name}.txt | {CHANGES[name]} | {loads} "
                     f"| {err} | {same} |")
    lines.append("")
    lines.append("Verdicts: same = line inert for this problem; "
                 "different = line changes the problem; rejected = "
                 "TORA refused the file (line is validated).")
    return "\n".join(lines) + "\n"


def dump_dialogs(pid: int) -> list[str]:
    """Readable texts of the TORA process's top-level windows.

    A VB6 MsgBox IS a real window whose text comes back via
    WM_GETTEXT (unlike the FlexGrid). Never raises.
    """
    texts: list[str] = []
    try:
        import win32gui
        import win32process

        def child_texts(hwnd):
            out = []

            def cb(h, _):
                try:
                    t = win32gui.GetWindowText(h)
                except Exception:
                    t = ""
                if t:
                    out.append(t)

            try:
                win32gui.EnumChildWindows(hwnd, cb, None)
            except Exception:
                pass
            return out

        def cb(hwnd, _):
            try:
                _, wpid = win32process.GetWindowThreadProcessId(hwnd)
            except Exception:
                return
            if wpid != pid:
                return
            try:
                title = win32gui.GetWindowText(hwnd)
                cls = win32gui.GetClassName(hwnd)
            except Exception:
                return
            parts = [p for p in [title] + child_texts(hwnd) if p]
            if parts:
                texts.append(f"{cls} {title!r}: {' | '.join(parts)}")

        win32gui.EnumWindows(cb, None)
    except Exception as e:
        texts.append(f"dialog dump failed: {e!r}")
    return texts


def screenshot(path: str) -> None:
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(path)
    except Exception:
        pass


def run_one(name: str, path: str, tora_path: str | None,
            workdir: str) -> dict:
    """Drive one file through TORA; record the outcome. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError
    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": name, "file": os.path.basename(path),
                     "solved": False}
    t0 = time.time()
    try:
        solved = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False)
        outcome["solved"] = True
        outcome["solution"] = {k: solved.get(k) for k in
                               ("status", "objective_value", "variables")}
        # The driver overwrites bridge/tora-output-print.txt on
        # every run — save this variant's copy now.
        src = os.path.join(HERE, "tora-output-print.txt")
        if os.path.exists(src):
            shutil.copy(src, os.path.join(VARIANTS_DIR,
                                          f"{name}-print.txt"))
    except ToraGuiStepError as e:
        outcome["step"] = e.step
        outcome["error"] = (e.detail or "")[:1000]
        outcome["dialogs"] = (dump_dialogs(driver.proc.pid)
                              if driver.proc else [])
        shot = os.path.join(HERE, f"{name}-failure.png")
        screenshot(shot)
        outcome["screenshot"] = os.path.basename(shot)
    except Exception as e:  # noqa: BLE001 - record, don't crash the run
        outcome["step"] = "unexpected"
        outcome["error"] = repr(e)[:1000]
    finally:
        driver.close()
    outcome["seconds"] = round(time.time() - t0, 1)
    outcome["verdict"] = verdict_for(outcome)
    print(f"[{outcome['verdict']}] {name} ({outcome['seconds']}s): "
          f"{outcome.get('solution') or outcome.get('step')}")
    return outcome


def save(results: list[dict]) -> None:
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(
            [r for r in results if r["name"] != "BASELINE"]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--only", default=None,
                    help="comma-separated variant names to run "
                         "(baseline always runs as control)")
    args = ap.parse_args()

    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(VARIANTS_DIR, exist_ok=True)

    results: list[dict] = []
    # Control first: the rig must reproduce the known solution.
    baseline = run_one("BASELINE", os.path.join(HERE, "test-template.txt"),
                       args.tora_path, workdir)
    results.append(baseline)
    save(results)
    if baseline.get("verdict") != "same":
        print("BASELINE FAILED — rig broken, variant results meaningless")
        return 1
    only = (set(args.only.split(",")) if args.only else None)
    for name in VARIANTS:
        if only is not None and name not in only:
            continue
        path = os.path.join(VARIANTS_DIR, f"variant-{name}.txt")
        results.append(run_one(name, path, args.tora_path, workdir))
        save(results)  # incremental: a crash keeps what ran
    print(f"\nDONE: {len(results) - 1} variants, "
          f"{sum(1 for r in results[1:] if r['verdict'] == 'same')} same, "
          f"{sum(1 for r in results[1:] if r['verdict'] == 'different')} "
          "different, "
          f"{sum(1 for r in results[1:] if r['verdict'] == 'rejected')} "
          "rejected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
