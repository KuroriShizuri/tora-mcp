#!/usr/bin/env python3
"""P1 case 14 — Large networks (Opus Q2 P1).

Step 1 — discovery: seeded random graphs (random.seed(14)) at
TORA's maximum node count. MST solves at n=10, 20, 30, 40, 50,
stopping at the first failure; max_n = last success, max+1 = the
failing n. Weights in {1,2,3} (dense symmetric) to force tied
weights: MST is judged on TOTAL WEIGHT (Kruskal), never the edge set.
Step 2 — at max_n: shortest route 1->n (tied routes: the route must
be valid and its length correct, not a specific route) and max flow.
Step 3 — edge cases at n=10: shortest with an unreachable node,
and zero max flow (source has no outgoing capacity).
Watch: multi-page printouts with form feeds (\\f) and repeated page
headers mid-table — the parser hole. total_s vs node count and spool
(raw printout) size are recorded per solve.

Usage (Windows): python probe_p1_14_network.py --outdir <dir>
  --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402
from tora_problem import NetworkProblem  # noqa: E402


def sym_weights(n, rng, lo=1, hi=3):
    w = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            v = float(rng.randint(lo, hi))
            w[i][j] = v
            w[j][i] = v
    return w


def asym_weights(n, rng, lo=1, hi=9):
    w = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                w[i][j] = float(rng.randint(lo, hi))
    return w


def cap_matrix(n, rng, lo=1, hi=9):
    w = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                w[i][j] = float(rng.randint(lo, hi))
    return w


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_14_network is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    discovery = []
    try:
        rng = random.Random(14)
        # ---- Step 1: max-node discovery via MST.
        max_n, fail_n = None, None
        for n in (10, 20, 30, 40, 50):
            w = sym_weights(n, rng)
            total_exp, _ = C.kruskal_total(w)
            prob = NetworkProblem(title=f"MST n={n}", subtype="mst",
                                  weights=w)
            rec = C.run_silent(f"14-mst-n{n}", problem=prob,
                               module="Network models",
                               solve_mode="network", submodule="Minimal Spanning Tree",
                               workdir=os.path.join(workdir, f"work-mst{n}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            rec["n"] = n
            rec["expected_length"] = total_exp
            errs = C.silent_clean(rec)
            got = rec["parsed"].get("length")
            rec["length_got"] = got
            if got is None or abs(got - total_exp) > 0.01:
                errs.append(f"MST total: TORA {got} != Kruskal "
                            f"{total_exp}")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            records.append(rec)
            discovery.append({"n": n, "passed": rec["passed"],
                              "total_s": rec["total_s"],
                              "raw_len": rec.get("raw_len"),
                              "formfeeds": rec.get("formfeeds"),
                              "length_got": got,
                              "expected": total_exp})
            C.log("p1-14", f"mst-n{n}: passed={rec['passed']} "
                  f"len={got} (exp {total_exp}) total_s={rec['total_s']} "
                  f"raw_len={rec.get('raw_len')} "
                  f"formfeeds={rec.get('formfeeds')} errors={errs}")
            if rec["passed"]:
                max_n = n
            else:
                fail_n = n
                break
        # ---- Step 2: shortest + flow at max_n.
        if max_n is not None:
            w = asym_weights(max_n, rng)
            dist_exp, _route_exp = C.bellman_ford(w, 0, max_n - 1)
            prob = NetworkProblem(title=f"Shortest n={max_n}",
                                  subtype="shortest", weights=w)
            rec = C.run_silent(f"14-shortest-n{max_n}", problem=prob,
                               module="Network models",
                               solve_mode="shortest",
                               submodule="Shortest Route",
                               from_node=1, to_node=max_n,
                               workdir=os.path.join(
                                   workdir, f"work-short{max_n}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            rec["n"] = max_n
            rec["expected_distance"] = dist_exp
            errs = C.silent_clean(rec)
            p = rec["parsed"]
            d = p.get("distance")
            route = p.get("route")
            rec["distance_got"] = d
            rec["route_got"] = route
            if d is None or abs(d - dist_exp) > 0.01:
                errs.append(f"distance: TORA {d} != Bellman-Ford "
                            f"{dist_exp}")
            if route:
                # Route validity: consecutive arcs exist, weights sum
                # to the printed distance.
                s = 0.0
                bad = False
                for a, b in zip(route, route[1:]):
                    wij = w[a - 1][b - 1]
                    if wij == 0:
                        bad = True
                        errs.append(f"route uses non-arc {a}->{b}")
                    s += wij
                if route[0] != 1 or route[-1] != max_n:
                    bad = True
                    errs.append(f"route endpoints {route[0]}->{route[-1]} "
                                f"!= 1->{max_n}")
                if not bad and d is not None and abs(s - d) > 0.01:
                    errs.append(f"route weights sum {s} != printed "
                                f"distance {d}")
            else:
                errs.append("no route in parsed output")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            records.append(rec)
            C.log("p1-14", f"shortest-n{max_n}: passed={rec['passed']} "
                  f"d={d} (exp {dist_exp}) route={route} "
                  f"total_s={rec['total_s']} raw_len={rec.get('raw_len')} "
                  f"formfeeds={rec.get('formfeeds')} errors={errs}")
            cap = cap_matrix(max_n, rng)
            flow_exp = C.edmonds_karp(cap, 0, max_n - 1)
            prob = NetworkProblem(title=f"Flow n={max_n}",
                                  subtype="flow", weights=cap)
            rec = C.run_silent(f"14-flow-n{max_n}", problem=prob,
                               module="Network models",
                               solve_mode="flow", submodule="Maximal Flow",
                               workdir=os.path.join(workdir,
                                                    f"work-flow{max_n}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            rec["n"] = max_n
            rec["expected_value"] = flow_exp
            errs = C.silent_clean(rec)
            v = rec["parsed"].get("value")
            rec["value_got"] = v
            if v is None or abs(v - flow_exp) > 0.01:
                errs.append(f"max flow: TORA {v} != Edmonds-Karp "
                            f"{flow_exp}")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            rec["errors"] = errs
            rec["passed"] = not errs
            records.append(rec)
            C.log("p1-14", f"flow-n{max_n}: passed={rec['passed']} "
                  f"value={v} (exp {flow_exp}) "
                  f"total_s={rec['total_s']} raw_len={rec.get('raw_len')} "
                  f"formfeeds={rec.get('formfeeds')} errors={errs}")
        # ---- Step 3: unreachable node + zero max flow at n=10.
        w = asym_weights(10, rng)
        for j in range(10):
            w[j][9] = 0.0  # nothing enters node 10
            w[9][j] = 0.0  # node 10 has no outgoing arcs either
        prob = NetworkProblem(title="Shortest unreachable",
                              subtype="shortest", weights=w)
        rec = C.run_silent("14-shortest-unreachable", problem=prob,
                           module="Network models",
                           solve_mode="shortest", submodule="Shortest Route",
                           from_node=1, to_node=10,
                           workdir=os.path.join(workdir,
                                                "work-short-unreach"),
                           tora_path=tora_path, user_hwnd=user_hwnd)
        errs = []
        if rec.get("fallback") is not None:
            errs.append(f"fallback={rec['fallback']!r}")
        if (rec.get("steals_poll50") or 0) > 0:
            errs.append(f"steals_poll50={rec['steals_poll50']}")
        if (rec.get("steals_winevent") or 0) > 0:
            errs.append(f"steals_winevent={rec['steals_winevent']}")
        if (rec.get("flash_count") or 0) > 0:
            errs.append(f"flash_count={rec['flash_count']}")
        if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
            errs.append(f"orphans: {rec['orphans']}")
        p = rec["parsed"]
        raw = rec.get("raw_text") or ""
        if rec.get("ok"):
            d = p.get("distance")
            route = p.get("route")
            # A finite route to an isolated node is WRONG; anything
            # else (no route / infinite / structured status) is
            # reported verbatim.
            if d is not None:
                errs.append(f"unreachable node printed finite "
                            f"distance {d} route={route}")
            rec["note"] = ("TORA outcome for unreachable node: "
                           f"status={p.get('status')} distance={d} "
                           f"route={route}; raw_len={len(raw)}")
        else:
            if (rec.get("total_s") or 0) > 120:
                errs.append(f"error took {rec['total_s']}s (hang-like)")
            rec["note"] = ("unreachable node: structured error "
                           f"({str(rec.get('blind_error'))[:200]})")
        rec["errors"] = errs
        rec["passed"] = not errs
        records.append(rec)
        C.log("p1-14", f"shortest-unreachable: passed={rec['passed']} "
              f"errors={errs} note={rec.get('note')}")
        cap = cap_matrix(10, rng)
        for j in range(10):
            cap[0][j] = 0.0  # source 1 has no outgoing capacity
        prob = NetworkProblem(title="Flow zero", subtype="flow",
                              weights=cap)
        rec = C.run_silent("14-flow-zero", problem=prob,
                           module="Network models", solve_mode="flow",
                           submodule="Maximal Flow",
                           workdir=os.path.join(workdir, "work-flow-zero"),
                           tora_path=tora_path, user_hwnd=user_hwnd)
        errs = C.silent_clean(rec)
        v = rec["parsed"].get("value")
        rec["value_got"] = v
        if v is None or abs(v - 0.0) > 0.01:
            errs.append(f"zero max flow: TORA {v} != 0")
        if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
            errs.append(f"orphans: {rec['orphans']}")
        rec["errors"] = errs
        rec["passed"] = not errs
        records.append(rec)
        C.log("p1-14", f"flow-zero: passed={rec['passed']} value={v} "
              f"total_s={rec['total_s']} errors={errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    C.write_results(ns.outdir, 14, "Large networks",
                    records, [
                        f"Max node count found: {max_n} (first "
                        f"failure at n={fail_n}); seeded RNG (seed 14).",
                        "MST judged on total weight (tied weights); "
                        "shortest judged on route validity + length.",
                        "raw_len/formfeeds recorded per solve "
                        "(multi-page printout parser hole).",
                    ], extra={"max_nodes": max_n, "first_fail_n": fail_n,
                              "discovery": discovery})
    return 0 if all(r.get("passed") for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
