#!/usr/bin/env python3
"""Game output recon probe ROUND 3, automated on the Windows runner.

Rounds 1-2 mapped the Game flow to the "Select Output Format"
screen, but clicking its "Go To Output Screen" button made the
'TORA ...' form UNFINDABLE (UIA title_re '^TORA ' failed, the
win32 fallback found a form but no 'Write to Printer' child,
dump_dialogs returned empty). This probe is RECON ONLY: it walks
the same path and, after the format-screen click, records
EVERYTHING about what exists afterwards -- all top-level windows
of the TORA process (hwnd/class/title via win32), whether the
process is still alive, and a full DESKTOP screenshot -- so the
real output screen (or crash) can be identified before the
driver path is built.

Usage (Windows, inside bridge/):
  python probe_game_output_recon.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/game-output-recon/):
  RESULTS.json, MANIFEST.md, GAME-RECON.txt,
  GAME-RECON-grid.png, GAME-RECON-format.png, GAME-RECON-desktop.png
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
from tora_problem import GameProblem  # noqa: E402

OUTDIR = os.path.join(HERE, "experiments", "game-output-recon")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

MODULE = "Zero-Sum Games"
NAME = "GAME-RECON"


def _shot_form(form, name: str) -> str | None:
    path = os.path.join(OUTDIR, name)
    try:
        img = form.capture_as_image()
        if img is not None:
            img.save(path)
            return os.path.basename(path)
    except Exception:  # noqa: BLE001
        pass
    return None


def _shot_desktop(name: str) -> str | None:
    path = os.path.join(OUTDIR, name)
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(path)
        return os.path.basename(path)
    except Exception:  # noqa: BLE001
        return None


def _win32_windows(pid: int | None) -> list[dict]:
    """All top-level windows (any process if pid is None)."""
    out: list[dict] = []
    try:
        import win32gui
    except ImportError:  # noqa: BLE001
        return out
    try:
        def _enum(hwnd, _):
            try:
                if pid is not None:
                    if win32gui.GetWindowThreadProcessId(hwnd)[1] != pid:
                        return True
                out.append({"hwnd": hwnd,
                            "class": win32gui.GetClassName(hwnd),
                            "title": win32gui.GetWindowText(hwnd),
                            "visible": bool(win32gui.IsWindowVisible(hwnd))})
            except Exception:  # noqa: BLE001
                pass
            return True
        win32gui.EnumWindows(_enum, None)
    except Exception:  # noqa: BLE001
        pass
    return out


def inspect(path: str, tora_path: str | None, workdir: str) -> dict:
    from tora_driver import ToraDriver, ToraGuiStepError

    driver = ToraDriver(tora_path=tora_path, workdir=workdir)
    outcome: dict = {"name": NAME, "file": os.path.basename(path)}
    t0 = time.time()
    try:
        result = driver.solve_lp_file(os.path.abspath(path),
                                      validate=False, stop_at_input=True,
                                      module=MODULE)
        form = result.get("form")
        app = result.get("app")
        outcome["reached_input_screen"] = True
        outcome["edits"] = read_edit_texts(form)
        outcome["screenshot"] = _shot_form(form, f"{NAME}-grid.png")
        form.child_window(title="SOLVE Menu",
                          control_type="Button").click_input()
        time.sleep(1.5)
        saved = None
        for where, finder in (
                ("top-level #32770",
                 lambda: app.window(class_name="#32770", title="Save?")),
                ("form child",
                 lambda: form.child_window(title="Save?",
                                           control_type="Window"))):
            try:
                dlg = finder()
                dlg.wait("visible", timeout=5)
                dlg.child_window(title="No",
                                 control_type="Button").click_input()
                saved = where
                break
            except Exception:  # noqa: BLE001
                continue
        outcome["save_dismissed_via"] = saved
        time.sleep(1.5)
        # Solve Problem (the only item in the live popup).
        form.child_window(title="Solve Problem", control_type="MenuItem",
                          found_index=0).click_input()
        outcome["solve_item_via"] = "Solve Problem (form MenuItem)"
        time.sleep(2.0)
        # Go To Output Format Screen (win32 -- UIA cannot see it).
        try:
            driver._click_button_win32("Go To Output Format Screen")
            outcome["clicked_go_to_format"] = "win32"
        except Exception as e:  # noqa: BLE001
            outcome["go_to_format_error"] = repr(e)
        time.sleep(2.0)
        try:
            fmt = app.window(title_re="^TORA ",
                             class_name="ThunderRT6FormDC")
            outcome["screenshot_format"] = _shot_form(
                fmt, f"{NAME}-format.png")
            driver._dump_identifiers(fmt, f"{NAME}-format")
        except Exception as e:  # noqa: BLE001
            outcome["format_screen_error"] = repr(e)
        # THE click under investigation.
        try:
            out_form = app.window(title_re="^TORA ",
                                  class_name="ThunderRT6FormDC")
            out_form.child_window(title="Go To Output Screen",
                                  control_type="Button").click_input()
            outcome["clicked_go_to_output_screen"] = True
        except Exception as e:  # noqa: BLE001
            outcome["go_to_output_screen_error"] = repr(e)
        time.sleep(3.0)
        pid = driver.proc.pid if driver.proc is not None else None
        outcome["pid"] = pid
        try:
            outcome["proc_poll"] = driver.proc.poll()
        except Exception as e:  # noqa: BLE001
            outcome["proc_poll_error"] = repr(e)
        outcome["dialogs_after_click"] = dump_dialogs(pid) if pid else []
        outcome["win32_windows"] = _win32_windows(pid)
        outcome["screenshot_desktop"] = _shot_desktop(
            f"{NAME}-desktop.png")
        # Can the form be resolved at all now?
        try:
            again = app.window(title_re="^TORA ",
                               class_name="ThunderRT6FormDC")
            again.wait("exists", timeout=3)
            outcome["form_resolvable_after_click"] = True
            driver._dump_identifiers(again, f"{NAME}-after-click")
            outcome["screenshot_after_click"] = _shot_form(
                again, f"{NAME}-after-click.png")
        except Exception as e:  # noqa: BLE001
            outcome["form_resolvable_after_click"] = False
            outcome["form_resolve_error"] = repr(e)
        outcome["pass"] = bool(outcome["form_resolvable_after_click"])
    except ToraGuiStepError as e:
        outcome["reached_input_screen"] = False
        outcome["step"] = e.step
        outcome["error"] = repr(e)
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        outcome["reached_input_screen"] = False
        outcome["error"] = repr(e)
    finally:
        try:
            driver.close()
        except Exception:  # noqa: BLE001
            pass
    outcome["seconds"] = round(time.time() - t0, 1)
    return outcome


def render_manifest(results: list[dict]) -> str:
    lines = ["# Game output recon probe ROUND 3 — MANIFEST", "",
             "Recon: what exists after clicking 'Go To Output Screen'",
             "on the Game format screen (round 2 lost the form here).", ""]
    for r in results:
        lines.append(f"- {r['name']}: input screen "
                     f"{'yes' if r.get('reached_input_screen') else 'NO'}, "
                     f"format screen clicked "
                     f"{r.get('clicked_go_to_format', '-')}, output clicked "
                     f"{r.get('clicked_go_to_output_screen', False)}, form "
                     f"resolvable after: "
                     f"{r.get('form_resolvable_after_click', False)}, "
                     f"proc poll: {r.get('proc_poll', '?')}, windows: "
                     f"{len(r.get('win32_windows', []))}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = args.workdir or os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    path = os.path.join(OUTDIR, f"{NAME}.txt")
    GameProblem(title="Game saddle",
                payoffs=[[2.0, 5.0], [1.0, 3.0]]).to_file(path)
    results = [inspect(path, args.tora_path, workdir)]
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(results, indent=1))
    return 0 if results[0].get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
