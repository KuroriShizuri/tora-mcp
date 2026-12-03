#!/usr/bin/env python3
"""Opus #13 S1 live proof: minimization through User-guided B&B.

Runs the NEGATION of the Opus case-8 problem -- min z=-5x1-4x2,
x1+x2<=5, 10x1+6x2<=45, integer -- through the silent guided
loop, twice (branch x1 first, then x2 first), and records:

(i) the terminal text TORA prints for a node fathomed by bound
    under minimization: "z >= UBound" (the symmetric
    counterpart of the max "z <= LBound"), confirmed live in
    run 47098549182 and asserted on the x1-first tree;
(ii) how the gate judges each min tree: x1-first must PASS
     (complete 5-node tree, optimum (3,2), z=-23); x2-first
     must FAIL with "unsupported" naming N31 (z=-23.33 below
     the -23.0 incumbent, never branched) -- the S1 bug was
     that the old sense-blind rule (z > optimum) let that
     unfinished tree pass as optimal;
(iii) what the OLD (v6r7) sense-blind rule 3 would have done
      on the SAME parsed trees, computed by _old_rule3()
      replicating that rule exactly (childless non-terminal
      with z > optimum + 1e-9, terminal = integer /
      infeasible / "z <= LBound"). For x2-first the old rule
      is asserted NOT to flag N31 -- that is the live proof
      of the bug. For x1-first the old-rule outcome depends
      on the live fathom text, so it is recorded, not asserted.

The min optimum is proven independently: negating max
5x1+4x2 (optimum (3,2), z=23, proven by brute force in the
v6 runs) gives min -5x1-4x2 with optimum (3,2), z=-23; the
LP relaxations negate too (root -23.75 at (3.75,1.25)).

Usage (Windows, inside bridge/):
  python probe_min_ip.py --outdir bridge\\experiments\\min-ip \
      --tora-path C:\\tora-test\\tora.exe
Output: min-ip-result.json (+ raw print copies) in --outdir.
Exit code: 0 when the probe PASSES per the expectations above,
1 otherwise (a FAIL is a finding, not a crash -- the JSON
always carries the evidence).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_silent as ts  # noqa: E402
from tora_driver import parse_guided_bb_tree_print_output  # noqa: E402
from tora_problem import IPProblem, LPConstraint  # noqa: E402
from probe_p0_cases import (  # noqa: E402
    CaseCtx, MODULE_IP, check_no_steal, launch_notepad,
    orphan_diff, orphan_snapshot)


def ip_opus8_min():
    """Negation of the Opus case-8 problem: min -5x1-4x2, same
    constraints, integer. Optimum (3,2), z=-23 (negation of the
    max optimum z=23, brute-force proven in the v6 runs)."""
    return IPProblem(
        title="IP B&B min", sense="Minimize", var_names=["x1", "x2"],
        objective=[-5.0, -4.0],
        constraints=[LPConstraint([1.0, 1.0], "<=", 5.0),
                     LPConstraint([10.0, 6.0], "<=", 45.0)],
        integer_flags=["y", "y"])


def _old_rule3(nodes, opt_z):
    """Replicate the v6r7 sense-blind rule 3 EXACTLY, on a
    parsed tree: a childless node that is not an integer
    solution, not infeasible, and not "z <= LBound", whose z
    is above the optimum (z > opt_z + 1e-9), would have been
    flagged "unsupported". Returns (node_id, z) of the first
    node the old rule would flag, else None. This is the
    control arm of the live proof: it shows what the OLD
    gate would have done on the SAME live tree."""
    def _is_terminal_old(branching):
        b = (branching or "").strip().lower()
        return (b.startswith("none (integer solution)")
                or b == "infeasible"
                or b.replace(" ", "") == "z<=lbound")

    for n in nodes:
        nid = n.get("id")
        if any(c.get("parent") == nid for c in nodes):
            continue
        if _is_terminal_old(n.get("branching")):
            continue
        z = n.get("z")
        if z is not None and opt_z is not None \
                and z > opt_z + 1e-9:
            return (nid, z)
    return None


# Expected min trees: exact negations of the max case-8
# trees (verified by hand from the LP relaxations; the live
# run asserts z + structure, including the fathom text
# "z >= UBound", confirmed live in run 47098549182).
EXP_MIN_X1 = {"N10": {"z": -23.75, "branching": "x1=3.75",
                      "branches": ""},
              "N20": {"z": -23.0,
                      "branching": "None (integer solution)",
                      "branches": "x1<=3"},
              "N21": {"z": -23.33, "branching": "x2=0.83",
                      "branches": "x1>=4"},
              "N30": {"z": -22.5, "branching": "z >= UBound",
                      "branches": "x1>=4, x2<=0"},
              "N31": {"branching": "infeasible",
                      "branches": "x1>=4, x2>=1"}}


def run_probe(ctx):
    """Two guided solves (x1-first, x2-first) on the min
    problem; returns the result body."""
    before = orphan_snapshot()
    _, notepad = launch_notepad(ctx)
    ctx.user_hwnd, ctx.notepad_proc = _, notepad
    runs, problems = [], []
    for tag, order in (("min-x1-first", ["x1", "x2"]),
                       ("min-x2-first", ["x2", "x1"])):
        parsed, ev, raw, err = ctx.solve(
            ip_opus8_min(), f"c8-{tag}", MODULE_IP, "ip",
            ip_output_option="User-guided B&B",
            ip_branch_order=order)
        z = parsed.get("objective_value") if parsed else None
        xy = parsed.get("variables") if parsed else None
        steps = ev.get("steps_raw", [])
        methods = sorted({s.get("method") for s in steps
                          if s.get("method")})
        nodes = {n["id"]: n for n in parsed.get("nodes", [])} \
            if parsed else {}
        guided = parsed.get("guided") if parsed else None
        rec = {"run": tag, "expected": "z=-23 at (3,2)",
               "got_z": z, "got_xy": xy,
               "status": parsed.get("status") if parsed else None,
               "sense": parsed.get("sense") if parsed else None,
               "optimum_node": parsed.get("optimum_node")
               if parsed else None,
               "nodes": parsed.get("nodes") if parsed else None,
               "guided_visited": guided.get("visited") if guided
               else None,
               "guided_clicks": len(guided.get("clicks", []))
               if guided else None,
               "guided_dialogs": guided.get("dialogs") if guided
               else None,
               "error": repr(err) if err else None,
               "step_methods": methods,
               "steps": steps, "evidence": ev}
        ctx.log(f"min-ip {tag}: z={z} xy={xy} methods={methods} "
                f"opt_node={rec['optimum_node']}")
        # Re-parse the print the run left behind: the tree
        # evidence + the old-rule control arm come from here,
        # so they do not depend on the solve having succeeded.
        tree = parse_guided_bb_tree_print_output(raw or "")
        rec["tree_from_print"] = tree.get("nodes")
        rec["print_status"] = tree.get("status")
        nodes2 = {n["id"]: n for n in tree.get("nodes", [])}
        rec["old_rule3_would_flag"] = _old_rule3(
            tree.get("nodes", []), -23.0)
        n30 = nodes2.get("N30", {})
        rec["min_fathom_text"] = n30.get("branching")
        if tag == "min-x2-first":
            # Expected outcome: the NEW gate fails the run
            # with "unsupported" naming N31 (z=-23.33 below
            # the -23.0 incumbent, never branched).
            err_s = repr(err) if err is not None else ""
            if err is None:
                problems.append(
                    "min-x2-first: expected gate 'unsupported' "
                    "but the solve succeeded -- the tree must "
                    "be left open (Opus #13 S1)")
            elif ("unsupported" not in err_s or "N31" not in err_s
                    or "-23.33" not in err_s):
                problems.append(
                    f"min-x2-first raised {err!r}, expected gate "
                    "'unsupported' naming N31 + z=-23.33")
            if not nodes2.get("N10", {}).get("branching", "") \
                    .startswith("x2="):
                problems.append(
                    "min-x2-first re-parsed root branching "
                    f"{nodes2.get('N10', {}).get('branching')!r}, "
                    "expected it to start with 'x2=' "
                    "(order ['x2', 'x1'])")
            n31 = nodes2.get("N31", {})
            if n31.get("z") is None or abs(n31["z"] + 23.33) > 0.01:
                problems.append(
                    f"min-x2-first re-parsed N31 z={n31.get('z')}, "
                    "expected -23.33")
            if n31.get("branching") != "unknown":
                problems.append(
                    f"min-x2-first re-parsed N31 branching="
                    f"{n31.get('branching')!r}, expected "
                    "'unknown' (never branched)")
            # THE live proof of the S1 bug: the OLD sense-blind
            # rule does NOT flag N31 (z=-23.33 is not above
            # -23.0), so the old gate would have returned this
            # unfinished tree as optimal.
            if rec["old_rule3_would_flag"] is not None:
                problems.append(
                    "min-x2-first: old-rule control arm flagged "
                    f"{rec['old_rule3_would_flag']} -- the S1 "
                    "live proof needs the old rule to MISS N31")
            runs.append(rec)
            continue
        # min-x1-first: the complete tree must PASS the new gate.
        if err is not None:
            problems.append(f"min-x1-first raised {err!r}")
        elif z is None or abs(z + 23.0) > 0.01:
            problems.append(f"min-x1-first z={z}, expected -23")
        elif xy is not None and (
                abs(xy.get("x1", -999) - 3.0) > 0.01
                or abs(xy.get("x2", -999) - 2.0) > 0.01):
            problems.append(f"min-x1-first xy={xy}, expected (3,2)")
        if parsed is not None and nodes:
            root = nodes.get("N10", {})
            if "x1=" not in root.get("branching", ""):
                problems.append(
                    f"min-x1-first root branching "
                    f"{root.get('branching')!r}, expected it to "
                    "start with 'x1=' (order ['x1', 'x2'])")
            if len(nodes) != 5:
                problems.append(
                    f"min-x1-first tree has {len(nodes)} nodes, "
                    "expected exactly 5")
            if rec["optimum_node"] != "N20":
                problems.append(
                    f"min-x1-first optimum node "
                    f"{rec['optimum_node']!r}, expected 'N20'")
            for nid, exp in EXP_MIN_X1.items():
                got = nodes.get(nid)
                if got is None:
                    problems.append(
                        f"min-x1-first tree missing node {nid}")
                    continue
                for k, v in exp.items():
                    if k == "z":
                        if got.get("z") is None or \
                                abs(got["z"] - v) > 0.01:
                            problems.append(
                                f"min-x1-first node {nid} z="
                                f"{got.get('z')}, expected {v}")
                    elif got.get(k) != v:
                        problems.append(
                            f"min-x1-first node {nid} {k}="
                            f"{got.get(k)!r}, expected {v!r}")
            # The fathom text is asserted (not just recorded):
            # "z >= UBound" was confirmed live in run
            # 47098549182, and the tree text is TORA's literal,
            # stable across runs. It is also kept in the record
            # as min_fathom_text for the report.
            ctx.log(f"min-x1-first N30 branching text (live): "
                    f"{nodes.get('N30', {}).get('branching')!r}")
        if parsed is not None:
            problems += [f"min-x1-first: {p}"
                         for p in check_no_steal(ev)]
        coord_methods = [m for m in methods
                         if "click_input" in m
                         or "sendinput" in m.lower()
                         or "mouse" in m.lower()
                         or "coordinate" in m.lower()]
        if coord_methods:
            problems.append(
                f"min-{tag} used real-cursor methods "
                f"{coord_methods} -- cannot be silent")
        runs.append(rec)
    try:
        notepad.terminate()
    except Exception:
        pass
    after = orphan_snapshot()
    orph = orphan_diff(before, after)
    if orph["orphan"]:
        problems.append(f"orphans: {orph}")
    return {"probe": "min-ip-guided",
            "expected": "min -5x1-4x2 optimum z=-23 at (3,2); "
            "x1-first passes the sense-aware gate (complete "
            "5-node tree); x2-first returns gate 'unsupported' "
            "naming N31 (z=-23.33 below incumbent -23.0, never "
            "branched, Opus #13 S1); the old sense-blind rule "
            "does NOT flag the min x2-first N31 (live proof of "
            "the bug)",
            "runs": runs, "pass": not problems,
            "problems": problems, "orphans": orph}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_min_ip is Windows-only")
        return 2
    outdir = os.path.abspath(ns.outdir)
    workbase = os.path.abspath(os.path.join(outdir, "work"))
    tora_path = ns.tora_path or ts.TORA_EXE
    ctx = CaseCtx(8, outdir, tora_path, workbase)
    t0 = time.monotonic()
    result = {"probe": "min-ip-guided", "tora_path": tora_path,
              "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    # Opus #11 §B-1: fail before running anything when the code
    # on disk is not the frozen pinned code.
    try:
        import verify_code_sha as _vcs  # noqa: E402
        _ok, _ev = _vcs.verify()
        result["code_sha"] = _ev
        if not _ok:
            result.update({
                "pass": False,
                "problems": [
                    "code SHA mismatch vs SHA-MANIFEST.json: "
                    f"mismatches={_ev.get('mismatches')} "
                    f"missing={_ev.get('missing')} "
                    f"extra={_ev.get('extra')}; regenerate with "
                    "bridge/gen_sha_manifest.py"],
                "runs": []})
            result["total_s"] = round(time.monotonic() - t0, 2)
            result["log"] = ctx.log_lines
            with open(os.path.join(outdir, "min-ip-result.json"),
                      "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, default=str)
            print("min-ip: pass=False (code SHA mismatch)")
            return 1
    except Exception as e:  # noqa: BLE001 - fail closed, don't run
        result["code_sha"] = {"ok": False, "error": repr(e)}
        result.update({"pass": False,
                       "problems": [f"code SHA verify crashed: {e!r}"],
                       "runs": []})
        result["total_s"] = round(time.monotonic() - t0, 2)
        result["log"] = ctx.log_lines
        with open(os.path.join(outdir, "min-ip-result.json"),
                  "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, default=str)
        print("min-ip: pass=False (code SHA verify crashed)")
        return 1
    try:
        body = run_probe(ctx)
        result.update(body)
    except Exception:  # noqa: BLE001 - record, don't crash the run
        result.update({"pass": False,
                       "problems": ["probe harness crashed: "
                                    + traceback.format_exc()],
                       "runs": []})
    result["total_s"] = round(time.monotonic() - t0, 2)
    result["log"] = ctx.log_lines
    with open(os.path.join(outdir, "min-ip-result.json"),
              "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, default=str)
    print(f"min-ip: pass={result.get('pass')} "
          f"total_s={result['total_s']}")
    for p in result.get("problems", []):
        print(f"  PROBLEM: {p}")
    return 0 if result.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
