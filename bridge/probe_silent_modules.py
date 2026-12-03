#!/usr/bin/env python3
"""Blind (silent) solves for ALL modules under the 0-focus-steal bar.

For each canonical problem (the same set as the visible MCP e2e
battery), run tora_silent.solve_silent with fallback_visible=False
under each strategy (e2 off-screen + Invoke, e3 hidden-desktop
worker) while a Notepad "user window" stays in the foreground.
Pass = correct answer AND 0 focus steals. --repeats N runs each
case N times for the robustness rate.

Usage (Windows, inside bridge/):
  python probe_silent_modules.py --strategy e2,e3 --repeats 1 \
      --outdir bridge\\experiments\\silent-modules \
      --tora-path C:\\tora-test\\tora.exe
Output: RESULTS.json, MANIFEST.md in --outdir.
Exit code: 0 when every case passed with 0 steals, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_silent as ts  # noqa: E402
from tora_problem import (  # noqa: E402
    GameProblem,
    IPProblem,
    LPConstraint,
    LPProblem,
    NetworkProblem,
    QueuingProblem,
    TransportProblem,
)

REDDY_CONSTRAINTS = [
    ([6.0, 4.0], "<=", 24.0),
    ([1.0, 2.0], "<=", 6.0),
    ([-1.0, 1.0], "<=", 1.0),
    ([0.0, 1.0], "<=", 2.0),
]


def _lp():
    return LPProblem(
        title="Reddy Mikks", sense="Maximize",
        var_names=["Exterior", "Interior"],
        objective=[5.0, 4.0],
        constraints=[LPConstraint(c, s, r)
                     for c, s, r in REDDY_CONSTRAINTS])


def _ip():
    return IPProblem(
        title="Reddy IP", sense="Maximize",
        var_names=["Exterior", "Interior"],
        objective=[5.0, 4.0],
        constraints=[LPConstraint(c, s, r)
                     for c, s, r in REDDY_CONSTRAINTS],
        integer_flags=["y", "y"])


def _transport():
    return TransportProblem(
        title="Trans 2x2", source_names=["S1", "S2"],
        dest_names=["D1", "D2"], costs=[[1.0, 5.0], [4.0, 2.0]],
        supply=[10.0, 20.0], demand=[15.0, 15.0])


def _game():
    return GameProblem(title="Game saddle",
                       payoffs=[[2.0, 5.0], [1.0, 3.0]])


def _mst():
    return NetworkProblem(
        title="MST 4", subtype="mst",
        weights=[[0.0, 1.0, 4.0, 3.0],
                 [1.0, 0.0, 2.0, 5.0],
                 [4.0, 2.0, 0.0, 6.0],
                 [3.0, 5.0, 6.0, 0.0]])


def _shortest():
    return NetworkProblem(
        title="Shortest 4", subtype="shortest",
        weights=[[0.0, 1.0, 10.0, 10.0],
                 [1.0, 0.0, 1.0, 10.0],
                 [10.0, 1.0, 0.0, 1.0],
                 [10.0, 10.0, 1.0, 0.0]])


def _flow():
    return NetworkProblem(
        title="Flow 4", subtype="flow",
        weights=[[0.0, 10.0, 10.0, 0.0],
                 [0.0, 0.0, 2.0, 4.0],
                 [0.0, 0.0, 0.0, 10.0],
                 [0.0, 0.0, 0.0, 0.0]])


def _queuing():
    return QueuingProblem(
        title="Queue M/M/1",
        scenarios=[[2.0, 3.0, 1, "infinity", "infinity"]])


# name -> (builder, module, solve_mode, submodule, from_node, to_node,
#           {parsed_key: expected})
CASES = {
    "lp": (_lp, "Linear Programming", "lp", None, 1, None,
           {"objective_value": 21.0}),
    "ip": (_ip, "Integer programming", "ip", None, 1, None,
           {"objective_value": 20.0}),
    "transport": (_transport, "Transportation model", "transport",
                  None, 1, None, {"objective_value": 60.0}),
    "game": (_game, "Zero-Sum Games", "game", None, 1, None,
             {"value": 2.0}),
    "network": (_mst, "Network models", "network", "Spanning", 1, None,
                {"length": 6.0}),
    "shortest": (_shortest, "Network models", "shortest", "Shortest",
                 1, 4, {"distance": 3.0, "route": [1, 2, 3, 4]}),
    "flow": (_flow, "Network models", "flow", "Flow", 1, None,
            {"value": 14.0}),
    "queuing": (_queuing, "Queuing analysis", "queuing", None, 1, None,
                {"ls": 2.0}),
}


def _log(*a):
    print("[silent-modules]", *a, flush=True)


def _launch_notepad(w32):
    """The 'user window': Notepad in the foreground for the whole run."""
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
                 "measuring against the actual foreground instead")
            return ts._fg_hwnd(w32), proc
    except Exception as e:
        _log(f"notepad: SetForegroundWindow failed: {e!r}")
        return ts._fg_hwnd(w32), proc
    _log(f"notepad: user window hwnd={hwnd:#x} foreground")
    return hwnd, proc


def _check(parsed, expected):
    """True when every expected key matches (tolerance 0.01)."""
    for key, want in expected.items():
        got = parsed.get(key)
        if isinstance(want, list):
            if list(got or []) != want:
                return False
        elif got is None or abs(float(got) - float(want)) > 0.01:
            return False
    return parsed.get("status") == "optimal"


def _run_case(name, strategy, repeat, workdir, tora_path, user_hwnd,
              menu_mech=None):
    build, module, solve_mode, submodule, fn, tn, expected = CASES[name]
    result = {"module": name, "strategy": strategy, "repeat": repeat,
              "menu_mech": menu_mech,
              "passed": False, "passed_zero_steal": False,
              "value": None, "seconds": 0.0, "flash_seconds": 0.0,
              "steal_count": 0, "steals": [], "steps": [],
              "fallback": None, "notes": ""}
    t0 = time.monotonic()
    try:
        problem = build()
        # ABSOLUTE: same reason as probe_silent_click Fix 5 --
        # the Open dialog resolves against TORA's cwd.
        path = os.path.abspath(os.path.join(
            workdir, f"silent-{name}-{strategy}-r{repeat}.txt"))
        problem.to_file(path)
        parsed = ts.solve_silent(
            path, module=module, solve_mode=solve_mode,
            submodule=submodule, from_node=fn, to_node=tn,
            tora_path=tora_path, workdir=workdir, strategy=strategy,
            user_hwnd=user_hwnd, fallback_visible=False,
            menu_mech=menu_mech)
        silent = parsed.get("silent", {})
        result["steps"] = silent.get("steps", [])
        result["flash_seconds"] = round(
            sum(st.get("visible_s", 0.0) for st in result["steps"]), 2)
        result["steals"] = silent.get("steals", [])
        result["steal_count"] = silent.get("steal_count", 0)
        result["seconds"] = silent.get("total_seconds",
                                       round(time.monotonic() - t0, 2))
        result["fallback"] = silent.get("fallback")
        result["value"] = {k: parsed.get(k) for k in expected}
        ok = _check(parsed, expected)
        result["passed"] = bool(ok)
        result["passed_zero_steal"] = bool(
            ok and result["steal_count"] == 0
            and result["fallback"] is None)
        result["notes"] = (f"status={parsed.get('status')} "
                           f"value={result['value']} "
                           f"fallback={result['fallback']}")
    except Exception as e:
        result["seconds"] = round(time.monotonic() - t0, 2)
        result["notes"] = f"failed: {e!r}"
    _log(f"{name}/{strategy}/r{repeat}: passed={result['passed']} "
         f"zero-steal={result['passed_zero_steal']} "
         f"steals={result['steal_count']} "
         f"flash={result['flash_seconds']}s "
         f"{result['seconds']}s — {result['notes']}")
    return result


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="e2,e3",
                    help="comma list: e2,e3")
    ap.add_argument("--modules", default=",".join(CASES),
                    help="comma list of module names")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--menu-mech", default=None,
                    help="menu pick mechanism: m1,m2,o1,o2,o3 "
                         "(empty = default chain)")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_silent_modules is Windows-only")
        return 2
    # ABSOLUTE: same reason as probe_silent_click Fix 11 --
    # the file-printer port name is built from the workdir.
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    os.makedirs(workdir, exist_ok=True)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = _launch_notepad(w32)
    results = []
    try:
        for strategy in [s.strip() for s in ns.strategy.split(",")
                         if s.strip()]:
            for name in [m.strip() for m in ns.modules.split(",")
                         if m.strip()]:
                if name not in CASES:
                    _log(f"unknown module {name!r}; skipping")
                    continue
                for rep in range(1, ns.repeats + 1):
                    results.append(_run_case(
                        name, strategy, rep, workdir, tora_path,
                        user_hwnd,
                        menu_mech=ns.menu_mech or None))
    finally:
        try:
            notepad.terminate()
        except Exception:
            pass
    summary = {"experiments": results,
               "pass_zero_steal": [
                   f"{r['module']}/{r['strategy']}/r{r['repeat']}"
                   for r in results if r.get("passed_zero_steal")],
               "any_steal": [
                   f"{r['module']}/{r['strategy']}/r{r['repeat']}"
                   for r in results if r.get("steal_count", 0) > 0]}
    with open(os.path.join(ns.outdir, "RESULTS.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    lines = ["# Silent blind solves — all modules",
             "",
             "User window: Notepad foreground the whole run; "
             "FAIL = foreground ever left it.",
             "Each case: correct answer AND 0 focus steals, "
             "no visible fallback.",
             ""]
    for r in results:
        lines.append(f"- **{r['module']}/{r['strategy']}/r{r['repeat']}**: "
                     f"passed={r['passed']} "
                     f"zero-steal={r.get('passed_zero_steal')} "
                     f"steals={r.get('steal_count', 0)} "
                     f"flash={r.get('flash_seconds', 0.0)}s "
                     f"seconds={r['seconds']} — {r['notes']}")
    lines.append("")
    lines.append(f"Pass zero-steal: "
                 f"{', '.join(summary['pass_zero_steal']) or 'none'}.")
    with open(os.path.join(ns.outdir, "MANIFEST.md"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    _log("RESULTS.json + MANIFEST.md written to " + ns.outdir)
    return 0 if all(r.get("passed_zero_steal") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
