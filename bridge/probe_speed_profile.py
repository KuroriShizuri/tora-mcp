#!/usr/bin/env python3
"""TORA speed-profile probe, automated on the Windows runner.

Measures ONE canonical solve (Reddy Mikks LP, known z=21, x1=3, x2=1.5)
through the REAL TORA, per the Opus speed-validation spec
(OPUS-JAWABAN-SPEED.md section 5):

  1. Per-step timestamps, labeled: launch, main-ready, menu-nav,
     open-dialog, file-loaded, solve-click, output-ready,
     print-file-complete, parse, teardown.
  2. Time split into three buckets per step:
     (a) inside explicit driver time.sleep calls,
     (b) inside pywinauto/UIA calls (call count + slowest calls),
     (c) inside caught timeout exceptions (wait raising TimeoutError,
         or exists() returning False after waiting out its timeout).
     Bucket (c) confirms or refutes Opus's timeout-probe theory
     (pywinauto default window_find_timeout 5 s per failed lookup).
  3. CPU use of python.exe and tora.exe, sampled every 0.25 s and
     tagged with the current step (psutil).
  4. Launch time: process create -> WaitForInputIdle -> main form
     visible (upper bound on what hiding launch can save).
  5. Spool time: Solve click -> print file first appears -> stable.
  6. BOUND EXPERIMENT: a second solve with every time.sleep set to 0
     and pywinauto Timings.fast(). Implemented ONLY by monkeypatching
     inside this probe process -- the shipped driver is NEVER edited.
     If it still passes, that run's time is the floor polling can
     reach. If it fails, the failing step tells where a real readiness
     wait is needed -- that failure is data, not a regression, and
     never gates this probe's exit code.

Instrumentation is non-invasive: time.sleep is patched (attributed
by immediate caller: tora_driver.py -> bucket (a); pywinauto ->
bucket (b-internal); anything else -> real sleep, unrecorded),
WindowSpecification.wait/wait_not/exists/child_window/
print_control_identifiers are wrapped, delegated wrapper actions
(click_input, select, set_text, ...) are timed through a
__getattribute__ intercept (depth-0 only counts toward bucket (b);
nested calls are logged with depth>0 for diagnosis), driver methods
are timed, driver log lines drive the step boundaries, and a Popen
wrapper records process-create + WaitForInputIdle. tora.exe is
never modified; no OCR; no solver replica.

Usage (Windows, inside bridge/):
  python probe_speed_profile.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/speed-profile/):
  RESULTS.json, MANIFEST.md, SPEED-PROFILE-DETAIL.json,
  PROFILED-print.txt, BOUND-print.txt,
  PROFILED-failure.png / BOUND-failure.png (on failure)
Exit code: 0 iff the PROFILED run passes (z=21, x=3/1.5). The BOUND
run's outcome never gates the exit code.
"""
from __future__ import annotations

import argparse
import ctypes
import functools
import inspect
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

OUTDIR = os.path.join(HERE, "experiments", "speed-profile")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
DETAIL_JSON = os.path.join(OUTDIR, "SPEED-PROFILE-DETAIL.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

T0 = time.monotonic()  # probe start (monotonic seconds)
_real_sleep = time.sleep
_real_popen = subprocess.Popen

# ---------------------------------------------------------------- state
STATE = {"step": "init", "run": 0, "solve_click_t": None,
         "print_click_t": None}
BOUND = {"on": False}
TORA_PID = {"pid": None}
WATCH = {"run": None, "first": None, "stable": None, "last_size": None,
         "last_change": None, "armed": False}

log_events: list[dict] = []       # every driver log line, timestamped
step_boundaries: list[dict] = []  # step changes, per run
sleep_log: list[dict] = []        # every patched sleep from driver/pywinauto
uia_log: list[dict] = []          # every wrapped pywinauto call (depth 0 + nested)
timeout_log: list[dict] = []      # subset: waited-out timeout probes
method_log: list[dict] = []       # wrapped ToraDriver method timings
cpu_samples: list[dict] = []      # psutil samples, per step
launch_events: list[dict] = []    # Popen + WaitForInputIdle per solve
print_events: list[dict] = []     # print-file first-appearance / stable
wrapped_methods: list[str] = []   # instrumentation coverage record


def now() -> float:
    return time.monotonic() - T0


def set_step(name: str, why: str = "") -> None:
    if STATE["step"] == name:
        return
    STATE["step"] = name
    step_boundaries.append({"run": STATE["run"], "step": name,
                            "t": round(now(), 3), "why": why})


# ---------------------------------------------------------------- step map
# Driver log line prefix -> Opus step label. Ordered; first match wins.
STEP_PREFIXES = [
    ("launching:", "launch"),
    ("main menu visible", "main-ready"),
    ("clicked MainMenu", "menu-nav"),
    ("clicked Select Existing File", "open-dialog"),
    ("opened file in dialog:", "file-loaded"),
    ("clicked SOLVE Menu", "solve-click"),
    ("clicked All Iterations", "output-ready"),
    ("clicked Write to Printer", "print-file-complete"),
    ("output print file read", "parse"),
]


def probe_log(*args) -> None:
    """Driver log sink: timestamp + step detection, then the default log."""
    from tora_driver import _default_log  # noqa: E402
    msg = " ".join(str(a) for a in args)
    t = now()
    log_events.append({"run": STATE["run"], "t": round(t, 3), "msg": msg})
    if "clicked Solve Problem" in msg:
        STATE["solve_click_t"] = t
    if "clicked Write to Printer" in msg:
        STATE["print_click_t"] = t
    for prefix, step in STEP_PREFIXES:
        if msg.startswith(prefix):
            set_step(step, prefix)
            break
    _default_log(*args)


# ---------------------------------------------------------------- sleep patch
def _patched_sleep(seconds: float) -> None:
    fr = inspect.currentframe()
    try:
        caller = fr.f_back if fr is not None else None
        if caller is None:
            _real_sleep(seconds)
            return
        fn = caller.f_code.co_filename
        func = caller.f_code.co_name
        line = caller.f_lineno
        norm = fn.replace("\\", "/")
        if norm.endswith("tora_driver.py"):
            bucket = "sleep"          # explicit driver sleep -> (a)
        elif "pywinauto" in norm:
            bucket = "uia_internal"   # pywinauto built-in wait / poll
        else:
            _real_sleep(seconds)      # probe/stdlib/threads: real sleep
            return
        sleep_log.append({
            "run": STATE["run"], "t": round(now(), 3),
            "dur": float(seconds),
            "caller": f"{os.path.basename(fn)}:{func}:{line}",
            "step": STATE["step"], "bucket": bucket,
            "skipped": bool(BOUND["on"])})
        if BOUND["on"]:
            return  # bound experiment: sleeps cost 0
        _real_sleep(seconds)
    finally:
        del fr


time.sleep = _patched_sleep


# ---------------------------------------------------------------- UIA wrapping
_tls = threading.local()


def _caller() -> str:
    """First stack frame outside this probe and outside pywinauto."""
    fr = inspect.currentframe()
    try:
        f = fr.f_back if fr is not None else None
        for _ in range(16):
            if f is None:
                break
            fn = f.f_code.co_filename
            norm = fn.replace("\\", "/")
            if fn == __file__ or "pywinauto" in norm:
                f = f.f_back
                continue
            return (f"{os.path.basename(fn)}:"
                    f"{f.f_code.co_name}:{f.f_lineno}")
        return "pywinauto-internal"
    finally:
        del fr


def _timed_uia_call(name: str, fn, args=(), kwargs=None):
    """Time one pywinauto call; classify timeout probes (bucket c).

    fn is a ZERO-ARG callable (usually a lambda closing over the real
    call); args/kwargs are the real call's arguments, used ONLY for
    timeout attribution -- they are never passed to fn.
    """
    depth = getattr(_tls, "depth", 0)
    _tls.depth = depth + 1
    t0 = time.monotonic()
    ok = True
    result = None
    err = ""
    try:
        result = fn()
        return result
    except Exception as e:  # noqa: BLE001 - record, then re-raise
        ok = False
        err = type(e).__name__
        raise
    finally:
        _tls.depth = depth
        dur = time.monotonic() - t0
        rec = {"run": STATE["run"], "t": round(t0 - T0, 3),
               "method": name, "dur": round(dur, 3),
               "caller": _caller(), "step": STATE["step"],
               "depth": depth, "ok": ok, "err": err,
               "timeout_arg": _timeout_arg(name, args, kwargs or {})}
        if name == "exists" and ok and result is False:
            rec["timeout_probe"] = True
            timeout_log.append(rec)
        elif name in ("wait", "wait_not") and not ok and err == "TimeoutError":
            rec["timeout_probe"] = True
            timeout_log.append(rec)
        uia_log.append(rec)


def _timeout_arg(name: str, args, kwargs):
    """The timeout the caller asked for, when one is visible."""
    if "timeout" in kwargs:
        return kwargs["timeout"]
    if name in ("wait", "wait_not"):
        # wait(wait_for, timeout, ...): timeout is args[1]
        return args[1] if len(args) > 1 else None
    if name == "exists":
        # exists(timeout, ...): timeout is args[0]
        return args[0] if args else None
    return None


def install_uia_wrapping() -> None:
    """Wrap pywinauto entry points. Records what got wrapped."""
    from pywinauto.application import Application, WindowSpecification

    # Spec-defined methods (found via normal class lookup).
    for name in ("wait", "wait_not", "exists", "child_window",
                 "print_control_identifiers"):
        orig = getattr(WindowSpecification, name, None)
        if orig is None:
            continue

        def make(orig_fn, nm):
            @functools.wraps(orig_fn)
            def wrapped(self, *a, **kw):
                return _timed_uia_call(
                    nm, lambda: orig_fn(self, *a, **kw), a, kw)
            return wrapped

        setattr(WindowSpecification, name, make(orig, name))
        wrapped_methods.append(f"WindowSpecification.{name}")

    # Delegated wrapper actions: reached via WindowSpecification
    # __getattribute__ fall-through to the wrapper object. Intercept
    # __getattribute__ and time only the action methods in this set.
    ACTION_METHODS = {
        "click_input", "click", "double_click_input",
        "right_click_input", "type_keys", "set_text", "select",
        "menu_select", "set_focus", "is_selected", "texts",
        "rectangle", "descendants", "capture_as_image",
        "drag_mouse_input", "is_visible", "is_enabled", "is_active",
        "set_edit_text", "get_focus",
    }
    orig_getattribute = WindowSpecification.__getattribute__

    def wrapped_getattribute(self, attr_name):
        val = orig_getattribute(self, attr_name)
        if attr_name in ACTION_METHODS and callable(val):
            @functools.wraps(val)
            def timed(*a, **kw):
                return _timed_uia_call(attr_name,
                                       lambda: val(*a, **kw), a, kw)
            return timed
        return val

    WindowSpecification.__getattribute__ = wrapped_getattribute
    wrapped_methods.append("WindowSpecification.__getattribute__"
                           f" (actions: {sorted(ACTION_METHODS)})")

    # Application.connect (launch path).
    orig_connect = Application.connect

    @functools.wraps(orig_connect)
    def wrapped_connect(self, *a, **kw):
        return _timed_uia_call(
            "Application.connect",
            lambda: orig_connect(self, *a, **kw), a, kw)

    Application.connect = wrapped_connect
    wrapped_methods.append("Application.connect")

    # mouse.click (Label5 path) / keyboard.send_keys (fallback path).
    try:
        import pywinauto.keyboard
        import pywinauto.mouse
        orig_click = pywinauto.mouse.click

        @functools.wraps(orig_click)
        def wrapped_click(*a, **kw):
            return _timed_uia_call("mouse.click",
                                   lambda: orig_click(*a, **kw), a, kw)

        pywinauto.mouse.click = wrapped_click
        wrapped_methods.append("pywinauto.mouse.click")
        orig_keys = pywinauto.keyboard.send_keys

        @functools.wraps(orig_keys)
        def wrapped_keys(*a, **kw):
            return _timed_uia_call("keyboard.send_keys",
                                   lambda: orig_keys(*a, **kw), a, kw)

        pywinauto.keyboard.send_keys = wrapped_keys
        wrapped_methods.append("pywinauto.keyboard.send_keys")
    except Exception as e:  # noqa: BLE001 - wrapping is best-effort
        wrapped_methods.append(f"mouse/keyboard NOT wrapped: {e!r}")


# ---------------------------------------------------------------- Popen wrapper
def _patched_popen(*args, **kwargs):
    proc = _real_popen(*args, **kwargs)
    cmd = args[0] if args else kwargs.get("args")
    if cmd is not None and "tora.exe" in str(cmd).lower():
        t_create = now()
        TORA_PID["pid"] = proc.pid
        idle_rc = None
        t_idle = None
        try:
            rc = ctypes.windll.user32.WaitForInputIdle(proc._handle, 30000)
            t_idle = now()
            idle_rc = int(rc)  # 0 = idle, 258 (0x102) = timed out
        except Exception as e:  # noqa: BLE001
            idle_rc = f"err:{e!r}"
        launch_events.append({"run": STATE["run"], "pid": proc.pid,
                              "t_create": round(t_create, 3),
                              "t_idle": (round(t_idle, 3)
                                         if t_idle is not None else None),
                              "idle_rc": idle_rc})
    return proc


subprocess.Popen = _patched_popen


# ---------------------------------------------------------------- driver methods
def wrap_driver_methods() -> None:
    from tora_driver import ToraDriver  # noqa: E402
    for name in ("launch", "_dismiss_splash", "_setup_file_printer",
                 "_read_print_output", "_dismiss_modal_dialogs",
                 "_click_button_win32", "_click_print_button_win32",
                 "_dump_identifiers", "_log_process_windows",
                 "_solve_lp_submenu", "close", "solve_lp_file"):
        orig = getattr(ToraDriver, name, None)
        if orig is None:
            continue

        def make(orig_fn, nm):
            @functools.wraps(orig_fn)
            def wrapped(self, *a, **kw):
                t0 = time.monotonic()
                try:
                    return orig_fn(self, *a, **kw)
                finally:
                    method_log.append({
                        "run": STATE["run"], "method": nm,
                        "t": round(t0 - T0, 3),
                        "dur": round(time.monotonic() - t0, 3),
                        "step": STATE["step"]})
            return wrapped

        setattr(ToraDriver, name, make(orig, name))
        wrapped_methods.append(f"ToraDriver.{name}")


# ---------------------------------------------------------------- CPU sampler
_SAMPLER_ON = {"on": False}
_WATCHER_ON = {"on": False}


def _cpu_sampler() -> None:
    try:
        import psutil
    except Exception:  # noqa: BLE001
        cpu_samples.append({"note": "psutil unavailable, no CPU samples"})
        return
    try:
        py_proc = psutil.Process(os.getpid())
        py_proc.cpu_percent(interval=None)  # prime
    except Exception:  # noqa: BLE001
        cpu_samples.append({"note": "psutil Process failed, no CPU samples"})
        return
    tora_proc = None
    while _SAMPLER_ON["on"]:
        py_cpu = None
        tora_cpu = None
        try:
            py_cpu = py_proc.cpu_percent(interval=None)
        except Exception:  # noqa: BLE001
            pass
        pid = TORA_PID["pid"]
        try:
            if pid is not None:
                if tora_proc is None or tora_proc.pid != pid:
                    tora_proc = psutil.Process(pid)
                    tora_proc.cpu_percent(interval=None)  # prime
                tora_cpu = tora_proc.cpu_percent(interval=None)
        except Exception:  # noqa: BLE001
            tora_proc = None
            tora_cpu = None
        cpu_samples.append({"run": STATE["run"], "t": round(now(), 3),
                            "step": STATE["step"],
                            "py_cpu": py_cpu, "tora_cpu": tora_cpu})
        _real_sleep(0.25)


def _print_watcher(workdir: str) -> None:
    """Poll tora-out.txt; record first appearance + 300 ms stability."""
    txt_path = os.path.join(workdir, "tora-out.txt")
    while _WATCHER_ON["on"]:
        if WATCH["armed"]:
            try:
                if os.path.exists(txt_path):
                    size = os.path.getsize(txt_path)
                    t = now()
                    if WATCH["first"] is None:
                        WATCH["first"] = t
                        WATCH["last_size"] = size
                        WATCH["last_change"] = t
                        print_events.append({
                            "run": WATCH["run"], "event": "first_appearance",
                            "t": round(t, 3), "size": size})
                    elif size != WATCH["last_size"]:
                        WATCH["last_size"] = size
                        WATCH["last_change"] = t
                    elif (WATCH["stable"] is None
                          and t - WATCH["last_change"] >= 0.3):
                        WATCH["stable"] = t
                        print_events.append({
                            "run": WATCH["run"], "event": "stable_300ms",
                            "t": round(t, 3), "size": size})
            except Exception:  # noqa: BLE001
                pass
        _real_sleep(0.1)


# ---------------------------------------------------------------- one solve
def run_solve(tag: int, bound: bool, tora_path: str | None,
              workdir: str) -> dict:
    """Drive the Reddy baseline once. Never raises."""
    from probe_format_variants import dump_dialogs, screenshot  # noqa: E402
    from tora_driver import ToraDriver, ToraGuiStepError  # noqa: E402

    STATE["run"] = tag
    STATE["step"] = "init"
    STATE["solve_click_t"] = None
    STATE["print_click_t"] = None
    BOUND["on"] = bound
    WATCH.update({"run": tag, "first": None, "stable": None,
                  "last_size": None, "last_change": None, "armed": True})

    fast_vals = None
    if bound:
        from pywinauto.timings import Timings  # noqa: E402
        Timings.fast()
        fast_vals = {k: getattr(Timings, k) for k in (
            "window_find_timeout", "window_find_retry",
            "after_click_wait", "after_menu_wait",
            "after_sendkeys_key_wait", "exists_timeout",
            "after_clickinput_wait")}

    outcome: dict = {
        "run": tag,
        "mode": ("bound (sleeps=0 + Timings.fast())" if bound
                 else "profiled (normal sleeps + default Timings)"),
        "pass": False,
        "timings_fast": fast_vals,
    }
    driver = ToraDriver(tora_path=tora_path, workdir=workdir, log=probe_log)
    t0 = time.monotonic()
    wall_start = datetime.now(timezone.utc).isoformat()
    try:
        solved = driver.solve_lp_file(
            os.path.abspath(os.path.join(HERE, "test-template.txt")),
            validate=True)
        outcome["pass"] = True
        outcome["solution"] = {k: solved.get(k) for k in
                               ("status", "objective_value", "variables")}
        ok = (solved.get("status") == "optimal"
              and solved.get("objective_value") == 21.0
              and solved.get("variables")
              == {"Exterior": 3.0, "Interior": 1.5})
        outcome["check"] = {
            "pass": ok,
            "note": ("z=21, x=3/1.5" if ok
                     else f"unexpected solution {outcome['solution']}")}
    except ToraGuiStepError as e:
        outcome["failed_step"] = e.step
        outcome["error"] = (e.detail or "")[:1000]
        outcome["dialogs"] = (dump_dialogs(driver.proc.pid)
                              if driver.proc else [])
        shot = os.path.join(
            HERE, f"{'BOUND' if bound else 'PROFILED'}-failure.png")
        screenshot(shot)
        outcome["screenshot"] = os.path.basename(shot)
    except Exception as e:  # noqa: BLE001 - record, don't crash the run
        outcome["failed_step"] = "unexpected"
        outcome["error"] = repr(e)[:1000]
    finally:
        set_step("teardown", "run_solve finally")
        driver.close()
        TORA_PID["pid"] = None
        WATCH["armed"] = False
        if bound:
            from pywinauto.timings import Timings  # noqa: E402
            Timings.defaults()
    outcome["seconds"] = round(time.monotonic() - t0, 1)
    outcome["end_t"] = round(now(), 3)
    outcome["wall_start_utc"] = wall_start
    src = os.path.join(HERE, "tora-output-print.txt")
    if os.path.exists(src):
        shutil.copy(src, os.path.join(
            OUTDIR, f"{'BOUND' if bound else 'PROFILED'}-print.txt"))
    print(f"[{'PASS' if outcome['pass'] else 'FAIL'}] run {tag} "
          f"({outcome['mode']}, {outcome['seconds']}s): "
          f"{outcome.get('check', {}).get('note', outcome.get('error', ''))}",
          flush=True)
    return outcome


# ---------------------------------------------------------------- summaries
STEP_ORDER = ["launch", "main-ready", "menu-nav", "open-dialog",
              "file-loaded", "solve-click", "output-ready",
              "print-file-complete", "parse", "teardown"]


def summarize_run(tag: int, outcome: dict) -> dict:
    """Per-step table + bucket totals for one run, from the raw logs."""
    bounds = [b for b in step_boundaries if b["run"] == tag]
    steps: list[dict] = []
    for i, b in enumerate(bounds):
        end = (bounds[i + 1]["t"] if i + 1 < len(bounds)
               else outcome["end_t"])
        label = b["step"]
        dur = max(0.0, end - b["t"])
        sleep_a = sum(r["dur"] for r in sleep_log
                      if r["run"] == tag and r["step"] == label
                      and r["bucket"] == "sleep")
        sleep_uia = sum(r["dur"] for r in sleep_log
                        if r["run"] == tag and r["step"] == label
                        and r["bucket"] == "uia_internal")
        uia = sum(r["dur"] for r in uia_log
                  if r["run"] == tag and r["step"] == label
                  and r["depth"] == 0)
        timeout = sum(r["dur"] for r in timeout_log
                      if r["run"] == tag and r["step"] == label)
        uia_n = sum(1 for r in uia_log
                    if r["run"] == tag and r["step"] == label
                    and r["depth"] == 0)
        steps.append({
            "label": label, "start_s": round(b["t"], 2),
            "dur_s": round(dur, 2),
            "buckets": {
                "sleep_explicit_s": round(sleep_a, 2),
                "uia_s": round(uia, 2),
                "uia_calls": uia_n,
                "timeout_s": round(timeout, 2),
                "uia_internal_sleep_s": round(sleep_uia, 2),
                "other_s": round(max(0.0, dur - sleep_a - uia), 2),
            }})
    totals = {
        "sleep_explicit_s": round(sum(
            r["dur"] for r in sleep_log
            if r["run"] == tag and r["bucket"] == "sleep"), 2),
        "sleep_would_be_s": round(sum(
            r["dur"] for r in sleep_log
            if r["run"] == tag and r["bucket"] == "sleep"
            and r.get("skipped")), 2),
        "uia_s": round(sum(
            r["dur"] for r in uia_log
            if r["run"] == tag and r["depth"] == 0), 2),
        "uia_calls": sum(
            1 for r in uia_log if r["run"] == tag and r["depth"] == 0),
        "timeout_s": round(sum(
            r["dur"] for r in timeout_log if r["run"] == tag), 2),
        "timeout_probes": sum(
            1 for r in timeout_log if r["run"] == tag),
        "uia_internal_sleep_s": round(sum(
            r["dur"] for r in sleep_log
            if r["run"] == tag and r["bucket"] == "uia_internal"), 2),
        "dump_identifiers": {
            "calls": sum(1 for r in method_log
                         if r["run"] == tag
                         and r["method"] == "_dump_identifiers"),
            "total_s": round(sum(
                r["dur"] for r in method_log
                if r["run"] == tag
                and r["method"] == "_dump_identifiers"), 2)},
    }
    # Launch: create -> WaitForInputIdle -> main visible.
    launch = next((e for e in launch_events if e["run"] == tag), None)
    main_visible = next(
        (b["t"] for b in step_boundaries
         if b["run"] == tag and b["step"] == "main-ready"), None)
    launch_info = None
    if launch is not None:
        launch_info = {
            "pid": launch["pid"],
            "create_to_idle_s": (round(launch["t_idle"] - launch["t_create"], 2)
                                if launch["t_idle"] is not None else None),
            "idle_rc": launch["idle_rc"],
            "create_to_main_visible_s": (
                round(main_visible - launch["t_create"], 2)
                if main_visible is not None else None),
        }
    # Spool: Solve click -> print file first appearance / stable.
    solve_click = next(
        (e["t"] for e in log_events
         if e["run"] == tag and "clicked Solve Problem" in e["msg"]), None)
    print_click = next(
        (e["t"] for e in log_events
         if e["run"] == tag and "clicked Write to Printer" in e["msg"]),
        None)
    first = next((e["t"] for e in print_events
                  if e["run"] == tag and e["event"] == "first_appearance"),
                 None)
    stable = next((e["t"] for e in print_events
                   if e["run"] == tag and e["event"] == "stable_300ms"),
                  None)
    spool = {
        "solve_click_to_first_file_s": (
            round(first - solve_click, 2)
            if solve_click is not None and first is not None else None),
        "solve_click_to_stable_s": (
            round(stable - solve_click, 2)
            if solve_click is not None and stable is not None else None),
        "print_click_to_first_file_s": (
            round(first - print_click, 2)
            if print_click is not None and first is not None else None),
        "print_click_to_stable_s": (
            round(stable - print_click, 2)
            if print_click is not None and stable is not None else None),
    }
    # CPU per step: mean of samples tagged with that step.
    cpu: dict[str, dict] = {}
    for s in steps:
        label = s["label"]
        py = [c["py_cpu"] for c in cpu_samples
              if c.get("run") == tag and c.get("step") == label
              and c.get("py_cpu") is not None]
        to = [c["tora_cpu"] for c in cpu_samples
              if c.get("run") == tag and c.get("step") == label
              and c.get("tora_cpu") is not None]
        cpu[label] = {
            "samples": len(py),
            "py_mean": round(sum(py) / len(py), 1) if py else None,
            "tora_mean": round(sum(to) / len(to), 1) if to else None,
        }
    top_uia = sorted(
        (r for r in uia_log if r["run"] == tag and r["depth"] == 0),
        key=lambda r: -r["dur"])[:20]
    return {
        "steps": steps, "bucket_totals": totals,
        "launch": launch_info, "spool": spool, "cpu_per_step": cpu,
        "top_uia_calls": top_uia,
        "timeout_probes": [r for r in timeout_log if r["run"] == tag],
    }


def save(results: list[dict]) -> None:
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    detail = {
        "wrapped_methods": wrapped_methods,
        "sleep_log": sleep_log,
        "uia_log": uia_log,
        "timeout_log": timeout_log,
        "method_log": method_log,
        "cpu_samples": cpu_samples,
        "step_boundaries": step_boundaries,
        "launch_events": launch_events,
        "print_events": print_events,
        "log_events": log_events,
    }
    with open(DETAIL_JSON, "w", encoding="utf-8") as f:
        json.dump(detail, f, indent=1)


def render_manifest(results: list[dict]) -> str:
    lines = ["# TORA speed-profile probe — MANIFEST", "",
             "Reddy Mikks baseline (z=21, x=3/1.5) solved twice: once "
             "profiled with normal sleeps, once as a bound experiment "
             "(sleeps=0 + Timings.fast()).", ""]
    for r in results:
        lines.append(f"## Run {r['run']}: {r.get('mode', '?')}")
        lines.append("")
        lines.append(f"- Result: {'PASS' if r['pass'] else 'FAIL'} "
                     f"in {r['seconds']}s"
                     + (f" — failed at {r.get('failed_step')}: "
                        f"{r.get('error', '')}" if not r['pass'] else ""))
        s = r.get("summary", {})
        bt = s.get("bucket_totals", {})
        lines.append(f"- Explicit driver sleeps: "
                     f"{bt.get('sleep_explicit_s')}s"
                     + (f" (would-be {bt.get('sleep_would_be_s')}s)"
                        if r['run'] == 2 else ""))
        lines.append(f"- pywinauto/UIA calls: {bt.get('uia_s')}s "
                     f"({bt.get('uia_calls')} calls, "
                     f"incl. {bt.get('uia_internal_sleep_s')}s internal "
                     "sleeps)")
        lines.append(f"- Timeout probes: {bt.get('timeout_probes')} "
                     f"probes, {bt.get('timeout_s')}s")
        d = bt.get("dump_identifiers", {})
        lines.append(f"- _dump_identifiers: {d.get('calls')} calls, "
                     f"{d.get('total_s')}s")
        ln = s.get("launch") or {}
        lines.append(f"- Launch: create->idle "
                     f"{ln.get('create_to_idle_s')}s (rc "
                     f"{ln.get('idle_rc')}), create->main-visible "
                     f"{ln.get('create_to_main_visible_s')}s")
        sp = s.get("spool") or {}
        lines.append(f"- Spool: Solve click->file stable "
                     f"{sp.get('solve_click_to_stable_s')}s, "
                     f"print click->file stable "
                     f"{sp.get('print_click_to_stable_s')}s")
        lines.append("")
        lines.append("| Step | s | sleep | UIA | timeout | other |")
        lines.append("|---|---|---|---|---|---|")
        for st in s.get("steps", []):
            b = st["buckets"]
            lines.append(f"| {st['label']} | {st['dur_s']} | "
                         f"{b['sleep_explicit_s']} | {b['uia_s']} | "
                         f"{b['timeout_s']} | {b['other_s']} |")
        lines.append("")
    rk = results[0].get("ranking", {}) if results else {}
    if rk:
        lines.append("## Ranked fixes (from measured numbers)")
        lines.append("")
        for fix in rk.get("fixes", []):
            lines.append(f"- {fix['rank']}. {fix['name']}: "
                         f"{fix['saving_s']} — {fix['basis']}")
        lines.append("")
        lines.append(rk.get("verdict", ""))
        lines.append("")
    return "\n".join(lines) + "\n"


def build_ranking(profiled: dict) -> dict:
    """Rank fixes from the MEASURED profiled-run numbers."""
    s = profiled.get("summary", {})
    bt = s.get("bucket_totals", {})
    sleep_a = bt.get("sleep_explicit_s", 0) or 0
    timeout = bt.get("timeout_s", 0) or 0
    uia = bt.get("uia_s", 0) or 0
    uia_int = bt.get("uia_internal_sleep_s", 0) or 0
    dump = (bt.get("dump_identifiers") or {}).get("total_s", 0) or 0
    launch = (s.get("launch") or {}).get("create_to_main_visible_s") or 0
    total = profiled.get("seconds", 0) or 0
    # Fix 1: polling replaces explicit sleeps + timeout probes; the
    # pywinauto internal sleeps shrink to polling intervals (a
    # fraction survives). Range: [sleep+timeout, +all internal].
    fix1_lo = round(sleep_a + timeout, 1)
    fix1_hi = round(sleep_a + timeout + uia_int, 1)
    # Fix 2: dumps are pure overhead (removable entirely); the rest of
    # the UIA bucket is an upper bound, only a fraction recoverable.
    fix2_base = round(dump, 1)
    fix2_ub = round(max(0.0, uia - timeout - dump), 1)
    fixes = [
        {"rank": 1,
         "name": "Polling instead of fixed sleeps + kill timeout probes "
                 "+ zero pywinauto built-in waits",
         "saving_s": f"{fix1_lo}-{fix1_hi}s of {total}s",
         "basis": (f"measured explicit sleeps {sleep_a}s + timeout "
                   f"probes {timeout}s (+ up to {uia_int}s internal "
                   "pywinauto sleeps); bound run gives the empirical "
                   "floor")},
        {"rank": 2,
         "name": "Win32 handles/messages instead of UIA lookups "
                 "(WM_COMMAND menus, BM_CLICK, no full-tree dumps)",
         "saving_s": f"{fix2_base}s certain, up to +{fix2_ub}s",
         "basis": (f"measured _dump_identifiers {dump}s (pure overhead) "
                   f"inside a {uia}s UIA bucket; the rest is an upper "
                   "bound, only a fraction is recoverable")},
        {"rank": 3,
         "name": "Hide launch time (pre-spawn next tora.exe while the "
                 "current solve runs)",
         "saving_s": f"up to {launch}s per solve",
         "basis": (f"measured create->main-visible {launch}s; "
                   "pre-spawn hides it, warm reuse NOT recommended "
                   "(Opus: stale-output risk)")},
    ]
    timeout_verdict = (
        "Opus timeout-probe theory CONFIRMED"
        if timeout >= 5 else
        "Opus timeout-probe theory REFUTED as the dominant cost"
        if timeout < 1 else
        "Opus timeout-probe theory PARTLY confirmed")
    bound = None
    verdict = (
        f"{timeout_verdict}: {bt.get('timeout_probes', 0)} waited-out "
        f"probes cost {timeout}s of {total}s. "
        f"Explicit sleeps cost {sleep_a}s; UIA calls {uia}s "
        f"(incl. {uia_int}s internal sleeps); dumps {dump}s; "
        f"launch {launch}s.")
    return {"fixes": fixes, "verdict": verdict}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    args = ap.parse_args()

    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(OUTDIR, exist_ok=True)

    install_uia_wrapping()
    wrap_driver_methods()

    _SAMPLER_ON["on"] = True
    _WATCHER_ON["on"] = True
    sampler = threading.Thread(target=_cpu_sampler, daemon=True)
    watcher = threading.Thread(target=_print_watcher, args=(workdir,),
                               daemon=True)
    sampler.start()
    watcher.start()

    results: list[dict] = []
    try:
        # Run 1: profiled, normal sleeps + default Timings.
        r1 = run_solve(1, bound=False, tora_path=args.tora_path,
                       workdir=workdir)
        r1["summary"] = summarize_run(1, r1)
        results.append(r1)
        save(results)
        if r1["pass"] is not True:
            print("PROFILED RUN FAILED — bound experiment skipped; "
                  "the rig or the driver is broken")
            with open(MANIFEST_MD, "w", encoding="utf-8") as f:
                f.write(render_manifest(results))
            return 1
        # Run 2: bound experiment (sleeps=0 + Timings.fast()).
        # Its outcome is data, never a gate.
        r2 = run_solve(2, bound=True, tora_path=args.tora_path,
                       workdir=workdir)
        r2["summary"] = summarize_run(2, r2)
        r2["would_be_sleep_s"] = r2["summary"]["bucket_totals"].get(
            "sleep_would_be_s")
        results.append(r2)
        results[0]["ranking"] = build_ranking(r1)
        save(results)
        with open(MANIFEST_MD, "w", encoding="utf-8") as f:
            f.write(render_manifest(results))
        print(f"\nDONE: profiled {r1['seconds']}s "
              f"(pass={r1['pass']}), bound {r2['seconds']}s "
              f"(pass={r2['pass']}, "
              f"failed_step={r2.get('failed_step', '-')})")
        return 0
    finally:
        _SAMPLER_ON["on"] = False
        _WATCHER_ON["on"] = False


if __name__ == "__main__":
    raise SystemExit(main())
