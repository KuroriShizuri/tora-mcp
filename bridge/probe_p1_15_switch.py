#!/usr/bin/env python3
"""P1 case 15 — Module switching + menu depth (Opus Q2 P1).

In one probe process: LP -> Transport -> Queuing -> Network (MST)
-> LP, including the deepest submenu path (LP: Solve Problem ->
Algebraic -> Final solution, two levels). Before each Enter the
bridge re-reads the caption at the live position and asserts the
item is enabled (holes 6/7); any mismatch/disabled item raises a
blind error, which fails the case here.

LIMITATION (recorded, not hidden): the bridge terminates tora.exe
after EVERY solve (tora_silent._close_proc: "there is NO process
reuse ... Sequential solves therefore carry no TORA state"), and
each solve_silent call spawns a fresh e3 worker + fresh hidden
desktop. A true single-TORA-instance switch (one TORA process
electing another module) is therefore NOT testable through the
current bridge — this case exercises the closest reachable form:
the same probe process driving the full module sequence, with
caption positions re-resolved from the live HMENU on every solve,
plus the deepest submenu path twice (first and last LP).

Usage (Windows): python probe_p1_15_switch.py --outdir <dir>
  --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402

SEQUENCE = [
    ("15-lp-1", C.lp_reddy, "Linear Programming", "lp", None, 1, None,
     {"objective_value": 21.0}),
    ("15-transport", C.transport_2x2, "Transportation model",
     "transport", None, 1, None, {"objective_value": 60.0}),
    ("15-queuing", C.queue_mm1, "Queuing analysis", "queuing", None, 1,
     None, {"ls": 2.0}),
    ("15-network-mst", C.mst_4, "Network models", "network",
     # Gap (i): the menu item is "Minimal Spanning Tree" — the old
     # "Spanning" submodule name never matches a menu item (v3
     # case 15 AND case 17 both failed elect on it, while case 14
     # passes with the full name). The bridge failing loudly on a
     # nonexistent submenu name is correct behavior.
     "Minimal Spanning Tree",
     1, None, {"length": 6.0}),
    ("15-lp-2", C.lp_reddy, "Linear Programming", "lp", None, 1, None,
     {"objective_value": 21.0}),
]


def _menu_steps(rec):
    return [s for s in (rec.get("steps_s") or {})
            if "submenu" in s or s in ("elect", "solve-problem")]


def _lp_submenu_ok(steps_s):
    """Opus fix #2, Failure 8: the driver records ONE "submenu"
    step (7.703 s in v3) wrapping both menu selections
    (Algebraic, then Final solution) — the probe's old
    "submenu-algebraic" + "submenu-final" names never existed.
    Accept the driver's actual step name with positive seconds;
    split the driver only if they are genuinely two different
    menu selections (they are not — one _solve_submenu call).
    """
    steps_s = steps_s or {}
    return "submenu" in steps_s and (steps_s.get("submenu") or 0) > 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_15_switch is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    try:
        for tag, build, module, mode, sub, fn, tn, expected in SEQUENCE:
            rec = C.run_silent(tag, problem=build(), module=module,
                               solve_mode=mode, submodule=sub,
                               from_node=fn, to_node=tn,
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            errs = C.silent_clean(rec)
            p = rec["parsed"]
            for key, want in expected.items():
                got = p.get(key)
                if got is None or abs(float(got) - float(want)) > 0.01:
                    errs.append(f"{key}: TORA {got} != expected {want}")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["menu_steps"] = _menu_steps(rec)
            # The deepest submenu path (LP Algebraic -> Final
            # solution) must appear on both LP solves — as the
            # driver's single "submenu" step (Failure 8).
            if mode == "lp" and not _lp_submenu_ok(
                    rec.get("steps_s")):
                errs.append("LP deepest submenu step 'submenu' "
                            f"missing; steps seen: "
                            f"{sorted(rec.get('steps_s') or {})}")
            rec["errors"] = errs
            rec["passed"] = not errs
            records.append(rec)
            C.log("p1-15", f"{tag}: passed={rec['passed']} "
                  f"total_s={rec['total_s']} "
                  f"menu_steps={rec['menu_steps']} errors={errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    C.write_results(ns.outdir, 15, "Module switching + menu depth",
                    records, [
                        "Sequence LP -> Transport -> Queuing -> "
                        "Network (MST) -> LP in one probe process.",
                        "LIMITATION: bridge kills tora.exe after every "
                        "solve (_close_proc: no process reuse), so a "
                        "true single-TORA-instance switch is not "
                        "testable via solve_silent; captions are "
                        "re-resolved from the live HMENU per solve.",
                        "LP deepest submenu path (Solve Problem -> "
                        "Algebraic -> Final solution) asserted on "
                        "both LP solves.",
                    ])
    return 0 if all(r.get("passed") for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
