#!/usr/bin/env python3
"""Black-box probe: can the AI agent read an INFEASIBLE / UNBOUNDED
LP result out of TORA at all?

BACKGROUND (lp-general rounds 1-2, infeasible-screen probe run
46682301163): for non-optimal statuses TORA reaches the output
screen, but the UIA tree there lists ONLY Close / Exit TORA /
MAIN Menu / Minimize / Restore / View-Modify-Input-Data -- NO
'Write to Printer', NO 'All Iterations', NO 'Next Iteration'.
The win32 child-text dump DOES list those captions among the
form's children, so the buttons exist as windows but are NOT
exposed to UIA (most likely TORA hides them, Visible=False, for
non-optimal statuses). The print-file path -- the proven read
mechanism for optimal results -- is therefore blocked at the UIA
click. The driver currently cannot report infeasible/unbounded
statuses at all.

METHOD (per case, INFEASIBLE then UNBOUNDED -- the same problems
as probe_lp_general.build_cases):
  1. Drive to the output screen (stop_at_output hook) and record
     the UIA dump + screenshot (baseline recon).
  2. Read-only win32 recon: enumerate EVERY child window of the
     'TORA <path>' form with win32gui (EnumChildWindows lists
     hidden windows too) and record each one's text, visibility
     and rect -- including the hidden 'Write to Printer' button
     and any status label the UIA tree never shows.
  3. Click attempt WITHOUT touching TORA's code or memory: the
     file printer is installed as default (driver._setup_file_printer,
     the same setup the proven optimal path uses), the stale txt is
     removed, and a BM_CLICK message is POSTed (async, never
     SendMessage -- a modal TORA dialog must not hang the probe)
     to the hidden button's own hwnd. This only invokes TORA's own
     button handler, the same code a user click would run; it does
     not patch, inject, or alter any calculation.
  4. After 3 s: re-dump dialogs (a vbTora98 error box is itself a
     result -- dismiss its OK the same way), and check whether the
     print txt appeared and what it says (infeasible / unbounded /
     OUTPUT SUMMARY keywords).

OUTCOME DECIDES: if the txt appears with the status, the print-file
path extends to non-optimal statuses and the driver only needs a
win32 fallback click. If the button is absent, or the click errors,
or the txt never appears, the read path for these statuses needs a
different idea (e.g. the intermediate 'Select Output Format'
screen's win32 texts).

Usage (Windows, inside bridge/):
  python probe_infeasible_win32.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/infeasible-win32/):
  RESULTS.json, MANIFEST.md, INFEASIBLE.txt, UNBOUNDED.txt,
  <CASE>-grid.png, plus bridge/dump-*.txt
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

OUTDIR = os.path.join(HERE, "experiments", "infeasible-win32")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

BM_CLICK = 0x00F5
CASES = ["INFEASIBLE", "UNBOUNDED"]


def enum_form_children(pid: int) -> list[dict]:
    """Every child window of the 'TORA <path>' form: text, visible,
    rect. Hidden windows ARE listed (unlike UIA). Never raises."""
    try:
        import win32gui
        import win32process
    except Exception as e:  # noqa: BLE001
        return [{"error": f"win32gui unavailable: {e!r}"}]
    forms: list[int] = []

    def top_cb(hwnd, _):
        try:
            _, wpid = win32process.GetWindowThreadProcessId(hwnd)
            if wpid != pid:
                return
            if win32gui.GetClassName(hwnd) != "ThunderRT6FormDC":
                return
            if not win32gui.GetWindowText(hwnd).startswith("TORA "):
                return
            forms.append(hwnd)
        except Exception:  # noqa: BLE001
            pass

    try:
        win32gui.EnumWindows(top_cb, None)
    except Exception:  # noqa: BLE001
        pass
    out: list[dict] = []
    for form_hwnd in forms:
        def child_cb(h, _):
            try:
                text = win32gui.GetWindowText(h)
            except Exception:  # noqa: BLE001
                text = ""
            try:
                vis = bool(win32gui.IsWindowVisible(h))
            except Exception:  # noqa: BLE001
                vis = None
            try:
                rect = list(win32gui.GetWindowRect(h))
            except Exception:  # noqa: BLE001
                rect = None
            out.append({"hwnd": h, "text": text, "visible": vis,
                        "rect": rect,
                        "cls": _safe_class(h)})
        try:
            win32gui.EnumChildWindows(form_hwnd, child_cb, None)
        except Exception:  # noqa: BLE001
            pass
    return out


def _safe_class(hwnd) -> str:
    try:
        import win32gui
        return win32gui.GetClassName(hwnd)
    except Exception:  # noqa: BLE001
        return ""


def post_bm_click(hwnd: int) -> bool:
    """Async BM_CLICK to a button hwnd. Never raises."""
    try:
        import win32gui
        win32gui.PostMessage(hwnd, BM_CLICK, 0, 0)
        return True
    except Exception:  # noqa: BLE001
        return False


def dismiss_ok_dialogs(pid: int) -> list[str]:
    """Click OK on any vbTora98-style dialog (win32, sync BM_CLICK
    on a MsgBox OK button returns fast). Returns dismissed titles."""
    dismissed: list[str] = []
    try:
        import win32gui
        import win32process
    except Exception:  # noqa: BLE001
        return dismissed

    def top_cb(hwnd, _):
        try:
            _, wpid = win32process.GetWindowThreadProcessId(hwnd)
            if wpid != pid:
                return
            title = win32gui.GetWindowText(hwnd)
            if title not in ("vbTora98", "TORA"):
                return
            for child in _child_hwnds(hwnd):
                try:
                    if win32gui.GetWindowText(child) == "OK":
                        win32gui.SendMessage(child, BM_CLICK, 0, 0)
                        dismissed.append(title)
                        break
                except Exception:  # noqa: BLE001
                    continue
        except Exception:  # noqa: BLE001
            pass

    try:
        win32gui.EnumWindows(top_cb, None)
    except Exception:  # noqa: BLE001
        pass
    return dismissed


def _child_hwnds(hwnd) -> list[int]:
    import win32gui
    out: list[int] = []
    try:
        win32gui.EnumChildWindows(hwnd, lambda h, _: out.append(h), None)
    except Exception:  # noqa: BLE001
        pass
    return out


def inspect(name: str, problem, tora_path: str | None,
            workdir: str) -> dict:
    """Drive one non-optimal case to the output screen and try the
    hidden printer button via win32. Never raises."""
    from tora_driver import ToraDriver, ToraGuiStepError

    path = os.path.join(OUTDIR, f"{name}.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(problem.to_lines()))
        f.write("\r\n")
    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": name, "file": os.path.basename(path)}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_output=True)
        form = result.get("form")
        outcome["reached_output_screen"] = True
        driver._dump_identifiers(form, f"{name}-output")
        outcome["dump"] = f"dump-{name}-output.txt"
        shot_path = os.path.join(OUTDIR, f"{name}-grid.png")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(shot_path)
                outcome["screenshot"] = os.path.basename(shot_path)
        except Exception as e:  # noqa: BLE001
            outcome["screenshot_error"] = repr(e)
        outcome["dialogs_before"] = dump_dialogs(driver.proc.pid)
        children = enum_form_children(driver.proc.pid)
        outcome["win32_children"] = children
        btns = [c for c in children
                if c.get("text") == "Write to Printer"]
        outcome["printer_button_found"] = bool(btns)
        outcome["printer_button_visible"] = (
            btns[0].get("visible") if btns else None)
        if btns:
            txt_path = driver._setup_file_printer()
            try:
                os.remove(txt_path)
            except FileNotFoundError:
                pass
            outcome["bm_click_posted"] = post_bm_click(btns[0]["hwnd"])
            time.sleep(3)
            outcome["dialogs_after"] = dump_dialogs(driver.proc.pid)
            outcome["dismissed"] = dismiss_ok_dialogs(driver.proc.pid)
            time.sleep(1)
            outcome["dialogs_final"] = dump_dialogs(driver.proc.pid)
            if os.path.exists(txt_path):
                raw = open(txt_path, "rb").read()
                text = raw.decode("cp1252", errors="replace")
                outcome["print_txt_bytes"] = len(raw)
                low = text.lower()
                outcome["print_txt_has_summary"] = (
                    "output summary" in low)
                outcome["print_txt_keywords"] = [
                    k for k in ("infeasible", "unbounded", "optimal",
                                "no feasible", "objective value")
                    if k in low]
                outcome["print_txt_head"] = text[:400]
            else:
                outcome["print_txt_bytes"] = 0
                outcome["print_txt_keywords"] = []
    except ToraGuiStepError as e:
        outcome["reached_output_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
        try:
            outcome["dialogs_before"] = dump_dialogs(driver.proc.pid)
        except Exception:  # noqa: BLE001
            outcome["dialogs_before"] = []
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_output_screen"] = False
        outcome["error"] = repr(e)
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Infeasible/unbounded read probe (win32) — MANIFEST", "",
             "Question: can the hidden 'Write to Printer' button be",
             "invoked via a win32 BM_CLICK so the print-file path also",
             "works for non-optimal statuses?", ""]
    lines.append("| Case | Output screen | Button found | Visible | Print txt |")
    lines.append("|---|---|---|---|---|")
    for r in results:
        reached = "yes" if r.get("reached_output_screen") else "NO"
        found = r.get("printer_button_found", "-")
        vis = r.get("printer_button_visible", "-")
        txt = r.get("print_txt_bytes", "-")
        lines.append(f"| {r['name']} | {reached} | {found} | {vis} | {txt} |")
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
    results = [inspect(n, cases[n], args.tora_path, workdir)
               for n in CASES]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
