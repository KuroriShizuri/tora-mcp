#!/usr/bin/env python3
"""P1 case 11 — Unbalanced transportation (Opus Q2 P1).

Costs [[2,4],[3,1]] for all arms:
  11a supply>demand  supply [30,20], demand [10,15] -> z=35
      (S1->D1=10, S2->D2=15, dummy column absorbs 25)
  11b demand>supply  supply [10,15], demand [20,30] -> z=35
      (S1->D1=10, S2->D2=15, dummy row supplies 25)
  11c degenerate balanced supply [10,20], demand [10,20] -> z=40

The file stores the ORIGINAL dims (L6/L7 without dummy); TORA adds
the dummy internally at solve time (FASE-3-TRANSPORT §5.3). The
bridge's own validate_transport() assumes balanced problems, so a
correct TORA answer can still fail the bridge's parse-validate step:
this probe therefore ALSO validates TORA's salvaged raw printout
with the dummy-aware checker in probe_p1_common and reports both
layers separately. FAIL = wrong z/allocations, any steal/flash,
fallback, or orphan — including a bridge-validator rejection of a
correct TORA answer (the silent path cannot deliver the case).

Usage (Windows): python probe_p1_11_transport.py --outdir <dir>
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
from tora_driver import parse_transport_print_output  # noqa: E402
from tora_problem import _fmt_num, _q  # noqa: E402

COSTS = [[2.0, 4.0], [3.0, 1.0]]


def unbalanced_lines(title, supply, demand):
    """Transport file lines for an UNBALANCED problem (bypasses
    TransportProblem.validate, which rejects unbalanced). Layout is
    exactly the balanced writer's: 7 header lines + (m+2)x(n+2)
    fields; last field = total supply (TORA recomputes the balance
    and adds the dummy at solve time)."""
    m, n = len(supply), len(demand)
    lines = ["4000", "5", str(m), "1", _q(title), str(m), str(n)]
    lines += [_q("")] + [_q(f"D{j + 1}") for j in range(n)] + [_q("")]
    for i in range(m):
        lines += [_q(f"S{i + 1}")]
        lines += [_q(_fmt_num(v)) for v in COSTS[i]]
        lines += [_q(_fmt_num(supply[i]))]
    lines += [_q("")]
    lines += [_q(_fmt_num(v)) for v in demand]
    lines += [_q(_fmt_num(sum(supply)))]
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_11_transport is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    try:
        arms = [
            ("11a-supply-gt-demand", [30.0, 20.0], [10.0, 15.0], 35.0),
            ("11b-demand-gt-supply", [10.0, 15.0], [20.0, 30.0], 35.0),
        ]
        for tag, supply, demand, z_exp in arms:
            z_exact, _ = C.transport_optimum(COSTS, supply, demand)
            assert abs(z_exact - z_exp) < 1e-9, (tag, z_exact, z_exp)
            wd = os.path.join(workdir, f"work-{tag}")
            rec = C.run_silent(
                tag, raw_lines=unbalanced_lines(f"Trans {tag}", supply,
                                                 demand),
                module="Transportation model", solve_mode="transport",
                workdir=wd, tora_path=tora_path, user_hwnd=user_hwnd)
            rec["expected_z"] = z_exp
            rec["exact_z"] = z_exact
            # Independent check of TORA's numbers: bridge-parsed if
            # the blind run survived validation, else the salvaged
            # raw printout.
            errs = C.silent_clean(rec)
            raw = rec["parsed"].get("raw_text") or rec.get("raw_text")
            z_got, allocs = None, []
            if raw:
                parsed = parse_transport_print_output(raw)
                z_got = parsed.get("objective_value")
                allocs = parsed.get("allocations", [])
                errs += C.check_transport_allocs(
                    allocs, COSTS, supply, demand, z_got)
                if z_got is not None and abs(z_got - z_exp) > 0.01:
                    errs.append(f"z={z_got} != expected {z_exp}")
            else:
                errs.append("no raw printout available to validate")
            rec["z_got"] = z_got
            rec["allocations"] = allocs
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            records.append(rec)
            C.log("p1-11", f"{tag}: passed={rec['passed']} "
                  f"z={z_got} (exp {z_exp}) total_s={rec['total_s']} "
                  f"errors={errs}")
        # 11c degenerate balanced (normal writer path).
        from tora_problem import TransportProblem
        prob = TransportProblem(
            title="Trans degenerate", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=COSTS,
            supply=[10.0, 20.0], demand=[10.0, 20.0])
        z_exact, _ = C.transport_optimum(COSTS, [10.0, 20.0],
                                         [10.0, 20.0])
        rec = C.run_silent("11c-degenerate", problem=prob,
                           module="Transportation model",
                           solve_mode="transport",
                           workdir=os.path.join(workdir, "work-11c"),
                           tora_path=tora_path, user_hwnd=user_hwnd)
        rec["expected_z"] = 40.0
        rec["exact_z"] = z_exact
        errs = C.silent_clean(rec)
        z_got = rec["parsed"].get("objective_value")
        rec["z_got"] = z_got
        rec["allocations"] = rec["parsed"].get("allocations", [])
        if z_got is None or abs(z_got - 40.0) > 0.01:
            errs.append(f"z={z_got} != expected 40.0")
        if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
            errs.append(f"orphans: {rec['orphans']}")
        rec["errors"] = errs
        rec["passed"] = not errs
        records.append(rec)
        C.log("p1-11", f"11c: passed={rec['passed']} z={z_got} "
              f"total_s={rec['total_s']} errors={errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    C.write_results(ns.outdir, 11, "Unbalanced transportation",
                    records, [
                        "Costs [[2,4],[3,1]]; dummy cost 0; real and "
                        "dummy rows/columns validated separately.",
                        "Bridge validate_transport() assumes balanced "
                        "problems: a correct TORA answer can fail the "
                        "bridge step — both layers are reported.",
                    ])
    return 0 if all(r.get("passed") for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
