"""Silent-click experiments E1-E4 (GH runner, Reddy LP, z=21).

Acceptance test (applies to EVERY experiment): a Notepad "user
window" stays in the foreground during the whole run; GetForegroundWindow
+ cursor position are logged at every step (50 ms sampling). FAIL if
the foreground ever leaves the user window. A solve passes only with
z correct AND 0 focus steals. A restore that grabs focus is a failure
even if the solve passes.

  E1 — dialog commit tricks, one run each (cheap, unblocks everything):
    e1a posted VK_RETURN to the filename Edit after WM_SETTEXT
    e1b WM_COMMAND BN_CLICKED to the dialog (Open button control ID)
    e1c UIA .invoke() on the Open SplitButton (off-screen first; if
        that fails, one SW_SHOWNA no-activate restore + invoke, the
        steal count decides whether the restore is acceptable)
    e1d CDM_SETCONTROLTEXT (expected to fail on the Vista dialog)
  E2 — off-screen + Invoke: SW_HIDE launch -> SetWindowPos off-screen
       -> SW_SHOWNA + WS_EX_NOACTIVATE -> LockSetForegroundWindow ->
       UIA patterns only, never click_input(). Full silent LP solve.
  E3 — hidden-desktop worker: CreateDesktop + worker on it, full
       silent LP solve. Zero steals by construction. The worker
       foregrounds a dummy window BEFORE the SOLVE click (DW).
  E3-M1 — M1: post MOUSEMOVE/LBUTTONDOWN/LBUTTONUP to the #32768
       menu window itself, at the item-center CLIENT coords.
  E3-M2 — M2: MN_SELECTITEM to #32768 (constant verified at runtime
       from win32con), then VK_RETURN.
  E3-O1 — O1: SKIP THE MENU — dump the popup, send the target's
       shortcut keystroke (after \\t) to the form.
  E3-O2 — O2: WM_COMMAND salvage — packing check, MF_POPUP /
       MF_SEPARATOR flag check, SendMessage while the popup is open.
  E3-O3 — O3: ordered sequence — AttachThreadInput ->
       SetForegroundWindow(TORA form) -> opener click -> VERIFY
       #32768 persists -> M1 click. (Opener DROPPED per Opus 5.5;
       the pick half is M1.)
  E3-P0 — P0: F-key shortcut keystroke (skip the menu). Only
       modifier-free shortcuts can work via posted keys.
  E3-P1 — P1: drive #32768 with MN_SELECTITEM / MN_OPENHIERARCHY /
       MN_BUTTONUP, gated on GUI_POPUPMENUMODE (Opus 5.5).
  E3-P2 — P2: closed-loop Down/Right/Return keystrokes (highlight
       verified via GetMenuState before acting).
  E4 — VDD only (VirtualDrivers/Virtual-Display-Driver via winget):
       partial proof on the runner; full proof needs the laptop.

Each experiment reports: z/value, seconds, flash seconds (0 by
construction in the silent path — anything visible on the user's
screen is a steal, not a flash), steal count + which step stole.
Per experiment: RESULTS.json + the driver's step log; top level:
RESULTS.json + MANIFEST.md. Screenshots are evidence only; the
result still comes from the print file (no OCR anywhere).

Windows-only. Run from the bridge directory:
  python probe_silent_click.py --experiments e1a,e1b,e1c,e1d,e2,e3
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tora_problem import LPConstraint, LPProblem  # noqa: E402
import tora_silent as ts  # noqa: E402

# Reddy Mikks — the canonical LP (same as the visible e2e battery):
# max 5x1 + 4x2 s.t. 6x1+4x2<=24, x1+2x2<=6, -x1+x2<=1, x2<=2
# -> z=21 at (3, 1.5).
REDDY = {
    "objective": [5.0, 4.0],
    "constraints": [[6.0, 4.0], [1.0, 2.0], [-1.0, 1.0], [0.0, 1.0]],
    "rhs": [24.0, 6.0, 1.0, 2.0],
    "senses": ["<=", "<=", "<=", "<="],
    "maximize": True,
}
EXPECTED_Z = 21.0


def _log(*a):
    print("[silent-probe]", *a, flush=True)


def _write_reddy(workdir):
    prob = LPProblem(
        title="Reddy Mikks", sense="Maximize",
        var_names=["Exterior", "Interior"],
        objective=REDDY["objective"],
        constraints=[LPConstraint(c, s, r) for c, s, r in zip(
            REDDY["constraints"], REDDY["senses"], REDDY["rhs"])])
    # ABSOLUTE: the Open dialog resolves the filename against
    # TORA's cwd (C:\tora-test); a relative path never resolves
    # there and Open fails for every commit method (run 46892486461).
    path = os.path.abspath(os.path.join(workdir, "reddy-silent.txt"))
    prob.to_file(path)
    return path


def _launch_notepad(w32):
    """The 'user window': Notepad in the foreground for the whole run.

    Returns its hwnd, or the current foreground hwnd when
    SetForegroundWindow cannot be used (the bar is still measured
    against whatever was foreground at start).
    """
    import ctypes
    user32 = w32["user32"]
    proc = subprocess.Popen(["notepad.exe"])
    hwnd = None
    for _ in range(50):
        time.sleep(0.1)
        hwnd = ts._find_top_raw(w32, proc.pid, class_name="Notepad")
        if hwnd:
            break
    if not hwnd:
        _log("notepad: no window found; using current foreground")
        return ts._fg_hwnd(w32), proc
    try:
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)
        if ts._fg_hwnd(w32) != hwnd:
            _log("notepad: SetForegroundWindow did not take; "
                 "foreground is another window — measuring against "
                 "the actual foreground instead")
            return ts._fg_hwnd(w32), proc
    except Exception as e:
        _log(f"notepad: SetForegroundWindow failed: {e!r}")
        return ts._fg_hwnd(w32), proc
    _log(f"notepad: user window hwnd={hwnd:#x} foreground")
    return hwnd, proc


def _e1_prefix(driver, w32, problem_path):
    """Launch hidden -> splash -> elect LP -> Option2 -> Label5 dialog.

    Returns (dlg_hwnd, fe_hwnd, ob_hwnd, uia_dialog) or raises
    _SilentFail naming the prefix step that failed. The dialog is
    left open with the filename already WM_SETTEXT'd (read-back
    verified) so the caller can try exactly one commit method.
    """
    driver._begin_step("launch")
    # Pre-lock BEFORE launch (Fix 7): the splash takes fg at startup.
    ts._lock_foreground_attached(w32, True, log=driver.log)
    driver.proc = ts.launch_hidden_startupinfo(driver.tora_path,
                                               log=driver.log)
    driver._sampler.tora_pid = driver.proc.pid
    # Splash first: TORA starts on the splash form (title
    # "TORA"); the main form ("TORA  ") only appears after its
    # "Click Here" button is BM_CLICKed (raw enum, no visibility
    # filter -- the window is hidden). The old prefix looked for
    # the main form first and waited 10 s on a form that could
    # never appear (E1d, run 46891190938).
    form = driver._dismiss_splash_raw(w32)
    if not form:
        raise ts._SilentFail("e1-prefix", "no main form after launch")
    driver._end_step("splash-bm-click", "")
    ts.move_offscreen_noactivate(w32, form, log=driver.log)
    ts._lock_foreground_attached(w32, True, log=driver.log)
    driver._begin_step("elect")
    method = driver._elect("Linear Programming", None)
    driver._end_step(method, "Linear Programming")
    driver.log(f"e1-prefix: elect via {method}")
    driver._begin_step("option2")
    # Label5 coords BEFORE the Option2 click (unenumerable after).
    _lb_hwnd, _lb_rects = \
        driver._raw_option_button_rects(timeout=0.0)
    if _lb_rects:
        _l, _lb_top, _lb_right, _lb_bottom = max(
            _lb_rects, key=lambda r: r[1])
        label5_x = _lb_right + 100
        label5_y = (_lb_top + _lb_bottom) // 2
    else:
        label5_x, label5_y = 524, 324
    if not driver._raw_click_option2(form):
        raise ts._SilentFail("e1-prefix", "Option2 BM_CLICK failed")
    driver._end_step("bm-click", "Option2")
    driver._begin_step("dialog-open")
    if not driver.driver._post_label5_click(None, label5_x, label5_y):
        raise ts._SilentFail("e1-prefix", "Label5 posted click failed")
    dlg_hwnd = ts._wait_raw(lambda: ts._find_top_raw(
        w32, driver.proc.pid, title_re=".*Open.*",
        class_name="#32770"), 1.0)
    if not dlg_hwnd:
        driver.driver._post_label5_click(None, label5_x, label5_y)
        dlg_hwnd = ts._wait_raw(lambda: ts._find_top_raw(
            w32, driver.proc.pid, title_re=".*Open.*",
            class_name="#32770"), 1.0)
    if not dlg_hwnd:
        raise ts._SilentFail("e1-prefix", "no Open dialog")
    driver._end_step("posted-click",
                     f"label5 ({label5_x}, {label5_y})")
    # UIA dialog lookup. Non-fatal: on a cold start UIA can fail
    # to see the dialog within 10 s even though the raw Win32 enum
    # found it (E1a, run 46895643123: TimeoutError). Fall back to
    # raw-enum hwnds; invoke is unavailable then (uia_dialog=None)
    # but enter / bn_clicked / cdm run on raw hwnds.
    fe_hwnd = None
    ob_hwnd = None
    dlg = None
    try:
        app = driver._uia()
        dlg = app.window(title_re=".*Open.*")
        # "exists", not "visible": the dialog is off-screen (E2) --
        # UIA IsOffscreen is true and wait("visible") would time out.
        dlg.wait("exists", timeout=10)
        try:
            file_combo = dlg.child_window(title="File name:",
                                          control_type="ComboBox")
            filename_edit = file_combo.child_window(control_type="Edit")
            filename_edit.wait("exists", timeout=5)
            fe_hwnd = filename_edit.element_info.handle
        except Exception:
            filename_edit = dlg.child_window(control_type="Edit",
                                             found_index=0)
            filename_edit.wait("exists", timeout=5)
            fe_hwnd = filename_edit.element_info.handle
        open_btn = dlg.child_window(title="Open",
                                    control_type="SplitButton")
        open_btn.wait("exists", timeout=5)
        ob_hwnd = open_btn.element_info.handle
    except Exception as e_uia:
        driver.log(f"e1-prefix: UIA dialog lookup failed ({e_uia!r}); "
                   f"raw fallback")
        dlg = None
    if fe_hwnd is None or ob_hwnd is None:
        for (h, cls, t) in ts._descendants_raw(w32, dlg_hwnd):
            if cls == "Edit" and fe_hwnd is None:
                fe_hwnd = h
            if t == "Open" and ob_hwnd is None:
                ob_hwnd = h
        if fe_hwnd is None or ob_hwnd is None:
            raise ts._SilentFail(
                "e1-prefix",
                "no filename Edit / Open button (raw enum)")
    ts._set_text(w32, fe_hwnd, problem_path)
    back = ts._get_text(w32, fe_hwnd)
    if back != problem_path:
        raise ts._SilentFail("e1-prefix", "WM_SETTEXT read-back "
                                          f"mismatch: {back!r}")
    return dlg_hwnd, fe_hwnd, ob_hwnd, dlg


def _run_e1(name, method, problem_path, tora_path, workdir, user_hwnd):
    """One E1 dialog-commit experiment. Returns a result dict."""
    t0 = time.monotonic()
    w32 = ts._win32()
    driver = ts.SilentToraDriver(tora_path=tora_path, workdir=workdir,
                                 log=_log, strategy="e2",
                                 user_hwnd=user_hwnd)
    driver._sampler = ts.FocusSampler(w32, user_hwnd=user_hwnd)
    driver._sampler.start()
    result = {"experiment": name, "method": method, "passed": False,
              "seconds": 0.0, "flash_seconds": 0.0, "steals": [],
              "steal_count": 0, "notes": ""}
    try:
        dlg_hwnd, fe_hwnd, ob_hwnd, dlg = _e1_prefix(
            driver, w32, problem_path)
        driver._begin_step("dialog-commit")
        used, closed = ts.try_dialog_commit(
            w32, dlg_hwnd, fe_hwnd, ob_hwnd, problem_path,
            uia_dialog=dlg, log=_log, only=method)
        driver._end_step(used or "none",
                         "closed" if closed else "still open")
        if closed:
            # Did the grid form appear (i.e. did TORA accept the file)?
            grid = ts._wait_raw(lambda: ts._find_top_raw(
                w32, driver.proc.pid, title_re="^TORA ",
                class_name="ThunderRT6FormDC"), 3.0)
            result["passed"] = grid is not None
            result["notes"] = (f"dialog closed by {used}; "
                               f"grid appeared: {grid is not None}")
        else:
            result["notes"] = f"dialog did NOT close via {method}"
        if name == "e1c" and not closed:
            # Sub-variant: one SW_SHOWNA no-activate restore + invoke.
            try:
                user32 = w32["user32"]
                user32.ShowWindow(dlg_hwnd, ts.SW_SHOWNA)
                time.sleep(0.5)
                used2, closed2 = ts.try_dialog_commit(
                    w32, dlg_hwnd, fe_hwnd, ob_hwnd, problem_path,
                    uia_dialog=dlg, log=_log, only="invoke")
                if closed2:
                    grid = ts._wait_raw(lambda: ts._find_top_raw(
                        w32, driver.proc.pid, title_re="^TORA ",
                        class_name="ThunderRT6FormDC"), 3.0)
                    result["passed"] = grid is not None
                    result["notes"] = ("dialog closed by invoke after "
                                       "SW_SHOWNA restore; "
                                       f"grid appeared: {grid is not None}")
                else:
                    result["notes"] += "; SW_SHOWNA restore + invoke " \
                        "also failed"
            except Exception as e:
                result["notes"] += f"; SW_SHOWNA variant failed: {e!r}"
    except Exception as e:
        result["notes"] = f"prefix/experiment failed: {e!r}"
    finally:
        ts._lock_foreground_attached(w32, False, log=driver.log)
        if driver._sampler is not None:
            driver._sampler.stop()
        driver._close_proc()
    result["seconds"] = round(time.monotonic() - t0, 2)
    result["steals"] = driver._sampler.steals if driver._sampler else []
    result["steal_count"] = len(result["steals"])
    _samples = driver._sampler.samples if driver._sampler else []
    # Full fg timeline (auditable; step summaries alone could not
    # resolve the dialog-commit visible_s puzzle, run 46893985501).
    result["samples"] = _samples
    _tora_pid = driver._sampler.tora_pid if driver._sampler else None
    result["flash_seconds"] = round(
        sum(driver._sampler.interval for s in _samples
            if _tora_pid is not None
            and s.get("fg_pid") == _tora_pid), 2)
    result["passed_zero_steal"] = (result["passed"]
                                   and result["steal_count"] == 0)
    _log(f"{name}: passed={result['passed']} "
         f"steals={result['steal_count']} "
         f"{result['seconds']}s — {result['notes']}")
    return result


def _run_full(name, strategy, problem_path, tora_path, workdir,
              user_hwnd, menu_mech=None):
    """One full silent LP solve (E2/E3). Returns a result dict."""
    t0 = time.monotonic()
    result = {"experiment": name, "strategy": strategy,
              "menu_mech": menu_mech, "passed": False,
              "z": None, "seconds": 0.0, "flash_seconds": 0.0,
              "steals": [], "steal_count": 0, "steps": [],
              "notes": ""}
    driver = None
    try:
        driver = ts.SilentToraDriver(tora_path=tora_path,
                                     workdir=workdir, log=_log,
                                     strategy=strategy,
                                     user_hwnd=user_hwnd,
                                     debug_shots=True,
                                     menu_mech=menu_mech)
        parsed = driver.solve(problem_path, module="Linear Programming",
                              solve_mode="lp", fallback_visible=False)
        result["z"] = parsed.get("objective_value")
        result["steps"] = parsed.get("silent", {}).get("steps", [])
        # Fix 12: for e3 the worker's visible_s is hidden-desktop
        # time, not user-visible flash -- prefer the launcher's
        # input-desktop measurement when present.
        flash_launcher = parsed.get("silent", {}).get(
            "flash_seconds_launcher")
        if flash_launcher is not None:
            result["flash_seconds"] = flash_launcher
        else:
            result["flash_seconds"] = round(
                sum(st.get("visible_s", 0.0)
                    for st in result["steps"]), 2)
        result["steals"] = parsed.get("silent", {}).get("steals", [])
        result["steal_count"] = parsed.get("silent", {}).get(
            "steal_count", 0)
        if driver is not None and driver._sampler is not None:
            result["samples"] = driver._sampler.samples
        result["seconds"] = parsed.get("silent", {}).get(
            "total_seconds", round(time.monotonic() - t0, 2))
        ok = (parsed.get("status") == "optimal"
              and result["z"] is not None
              and abs(result["z"] - EXPECTED_Z) < 0.01)
        result["passed"] = bool(ok)
        result["passed_zero_steal"] = bool(ok
                                           and result["steal_count"] == 0)
        result["notes"] = (f"status={parsed.get('status')} "
                           f"z={result['z']} "
                           f"fallback={parsed.get('silent', {}).get('fallback')}")
    except Exception as e:
        result["seconds"] = round(time.monotonic() - t0, 2)
        result["notes"] = f"failed: {e!r}"
        # A failure used to report steals=[] / steps=[] (defaults,
        # NOT measurements -- E2 run 46893174568). Keep the real
        # evidence from the driver when it exists.
        if driver is not None:
            if driver._sampler is not None:
                result["steals"] = driver._sampler.steals
                result["steal_count"] = len(result["steals"])
                result["samples"] = driver._sampler.samples
            result["steps"] = list(driver._steps)
    _log(f"{name}: passed={result['passed']} z={result['z']} "
         f"steals={result['steal_count']} {result['seconds']}s — "
         f"{result['notes']}")
    return result


def _run_e4(problem_path, tora_path, workdir, user_hwnd):
    """E4: Virtual Display Driver — partial proof only."""
    result = {"experiment": "e4", "passed": False, "seconds": 0.0,
              "flash_seconds": 0.0, "steals": [], "steal_count": 0,
              "notes": ""}
    t0 = time.monotonic()
    try:
        r = subprocess.run(["winget", "--version"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            result["notes"] = "winget not available on this runner"
            return result
        r = subprocess.run(
            ["winget", "install", "--id",
             "VirtualDrivers.Virtual-Display-Driver", "-e",
             "--accept-source-agreements", "--accept-package-agreements"],
            capture_output=True, text=True, timeout=300)
        _log(f"e4 winget rc={r.returncode}: "
             f"{(r.stdout + r.stderr)[-500:]}")
        if r.returncode != 0:
            result["notes"] = "VDD install failed (see log); E4 " \
                "unproven on this runner"
            return result
        result["notes"] = "VDD installed; a virtual display + a full " \
            "solve on it still needs the laptop (session-wide " \
            "foreground is shared) — E4 partial only"
    except Exception as e:
        result["notes"] = f"e4 failed: {e!r}"
    finally:
        result["seconds"] = round(time.monotonic() - t0, 2)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--experiments", default="e1a,e1b,e1c,e1d,e2,e3",
                    help="comma list: e1a,e1b,e1c,e1d,e2,e3,e4,"
                         "e3-m1,e3-m2,e3-o1,e3-o2,e3-o3,"
                         "e3-p0,e3-p1,e3-p2")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_silent_click is Windows-only")
        return 2
    # ABSOLUTE: the file-printer port name is built from the
    # workdir; a relative port name fails Add-PrinterPort (run
    # 46897075165 -- same relative-path class of bug as Fix 5).
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    os.makedirs(workdir, exist_ok=True)
    tora_path = ns.tora_path or ts.TORA_EXE
    problem_path = _write_reddy(workdir)
    _log(f"problem: {problem_path} (Reddy LP, expected z=21)")
    w32 = ts._win32()
    user_hwnd, notepad = _launch_notepad(w32)
    results = []
    try:
        for name in [e.strip() for e in ns.experiments.split(",") if
                     e.strip()]:
            if name == "e1a":
                results.append(_run_e1("e1a", "enter", problem_path,
                                       tora_path, workdir, user_hwnd))
            elif name == "e1b":
                results.append(_run_e1("e1b", "bn_clicked", problem_path,
                                       tora_path, workdir, user_hwnd))
            elif name == "e1c":
                results.append(_run_e1("e1c", "invoke", problem_path,
                                       tora_path, workdir, user_hwnd))
            elif name == "e1d":
                results.append(_run_e1("e1d", "cdm", problem_path,
                                       tora_path, workdir, user_hwnd))
            elif name == "e2":
                results.append(_run_full("e2", "e2", problem_path,
                                         tora_path, workdir, user_hwnd))
            elif name == "e3":
                results.append(_run_full("e3", "e3", problem_path,
                                         tora_path, workdir, user_hwnd))
            elif name == "e3-m1":
                results.append(_run_full("e3-m1", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="m1"))
            elif name == "e3-m2":
                results.append(_run_full("e3-m2", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="m2"))
            elif name == "e3-o1":
                results.append(_run_full("e3-o1", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="o1"))
            elif name == "e3-o2":
                results.append(_run_full("e3-o2", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="o2"))
            elif name == "e3-o3":
                results.append(_run_full("e3-o3", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="o3"))
            elif name == "e3-p0":
                results.append(_run_full("e3-p0", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="p0"))
            elif name == "e3-p1":
                results.append(_run_full("e3-p1", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="p1"))
            elif name == "e3-p2":
                results.append(_run_full("e3-p2", "e3", problem_path,
                                         tora_path, workdir, user_hwnd,
                                         menu_mech="p2"))
            elif name == "e4":
                results.append(_run_e4(problem_path, tora_path, workdir,
                                       user_hwnd))
            else:
                _log(f"unknown experiment {name!r}; skipping")
    finally:
        try:
            notepad.terminate()
        except Exception:
            pass
    summary = {"expected_z": EXPECTED_Z,
               "experiments": results,
               "pass_zero_steal": [r["experiment"] for r in results
                                   if r.get("passed_zero_steal")],
               "any_steal": [r["experiment"] for r in results
                             if r.get("steal_count", 0) > 0]}
    with open(os.path.join(ns.outdir, "RESULTS.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    lines = ["# Silent-click experiments (E1-E4)",
             "",
             f"Problem: Reddy LP, expected z={EXPECTED_Z}.",
             "User window: Notepad foreground the whole run; "
             "FAIL = foreground ever left it.",
             ""]
    for r in results:
        lines.append(f"- **{r['experiment']}**: passed={r['passed']} "
                     f"zero-steal={r.get('passed_zero_steal')} "
                     f"steals={r.get('steal_count', 0)} "
                     f"seconds={r['seconds']} — {r['notes']}")
    lines.append("")
    lines.append(f"Pass zero-steal: "
                 f"{', '.join(summary['pass_zero_steal']) or 'none'}.")
    with open(os.path.join(ns.outdir, "MANIFEST.md"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    _log("RESULTS.json + MANIFEST.md written to " + ns.outdir)
    return 0 if summary["pass_zero_steal"] else 1


if __name__ == "__main__":
    sys.exit(main())
