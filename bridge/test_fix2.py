#!/usr/bin/env python3
"""Fix-round-4 tests (Opus fix #2, Failures 1-9 + v3 extra gaps).

Linux-runnable: every test here runs without Windows or tora.exe.
Windows proof (steal identification, blind solves, printer setup)
comes from the GH probe battery (p4-fix1, p1-11/12/13/15) — see the
phase report. Run: python3 -m pytest test_fix2.py -q
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_driver as dmod  # noqa: E402
import tora_silent as ts  # noqa: E402
from tora_problem import (GameProblem, LPProblem,  # noqa: E402
                          NetworkProblem, QueuingProblem,
                          TransportProblem)

V3 = os.path.join(HERE, "..", "gh-proof-run")


def _read_v3(rel):
    # Fixtures live in the private proof workspace (gh-proof-run/
    # v3 run artifacts). In a clean public clone they are absent:
    # skip (with reason) instead of failing -- the same pattern
    # the suite already uses for venv-missing / Windows-only
    # tests. The tests still run and pass where the fixtures exist.
    path = os.path.join(V3, rel)
    if not os.path.isfile(path):
        # Constant reason (no path): s3_make_patch.py matches skips
        # on (file, reason) pairs.
        raise unittest.SkipTest(
            "fixture absent (gh-proof-run/ v3 artifacts, "
            "private workspace only)")
    with open(path, encoding="cp1252",
              errors="replace") as f:
        return f.read()


# ---------------------------------------------------------------- F1
class TestFailure1Detector(unittest.TestCase):
    def test_foreign_foreground_is_recorded_not_dropped(self):
        # v3 gap: the detector counted ONLY worker/tora pids, so a
        # conhost/powershell thief classified as "other" and
        # steal_count stayed 0 while poll saw 1.
        det = ts.WinEventStealDetector(None, pids={999})
        kind = det.record_event({
            "t": 1.0, "event": ts.EVENT_SYSTEM_FOREGROUND,
            "fg_hwnd": 100, "fg_pid": 4242,
            "fg_class": "ConsoleWindowClass",
            "fg_title": r"C:\Windows\system32\cmd.exe"})
        self.assertEqual(kind, "foreign")
        summ = det.summary()
        self.assertEqual(summ["foreign_foreground_count"], 1)
        self.assertEqual(summ["steal_count_winevent"], 0)
        ev = summ["foreign_foreground_events"][0]
        self.assertEqual(ev["fg_pid"], 4242)
        self.assertEqual(ev["fg_class"], "ConsoleWindowClass")

    def test_user_window_is_user_not_foreign(self):
        det = ts.WinEventStealDetector(None, pids={999})
        det.set_user_hwnd(777)
        kind = det.record_event({
            "t": 1.0, "event": ts.EVENT_SYSTEM_FOREGROUND,
            "fg_hwnd": 777, "fg_pid": 111, "fg_class": "Notepad"})
        self.assertEqual(kind, "user")
        self.assertEqual(det.summary()["foreign_foreground_count"], 0)

    def test_sampler_steal_carries_fg_pid(self):
        # The thief's PID is the evidence — v3 dropped it.
        sam = ts.FocusSampler(None, user_hwnd=777)
        sam.record({"t": 5.0, "fg_hwnd": 100, "fg_pid": 4242,
                    "fg_class": "ConsoleWindowClass",
                    "fg_title": "cmd.exe"})
        self.assertEqual(len(sam.steals), 1)
        self.assertEqual(sam.steals[0]["fg_pid"], 4242)
        self.assertEqual(sam.steals[0]["fg_class"],
                         "ConsoleWindowClass")

    def test_attribute_sampler_steps_maps_steal_to_interval(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        sam = ts.FocusSampler(None, user_hwnd=777)
        sam.record({"t": 12.5, "fg_hwnd": 100, "fg_pid": 4242,
                    "fg_class": "ConsoleWindowClass",
                    "fg_title": "cmd.exe"})
        drv._sampler = sam
        timeline = [{"step": "launch", "t0": 10.0, "t1": 11.0},
                    {"step": "dialog-commit", "t0": 11.0, "t1": 13.0},
                    {"step": "solve-problem", "t0": 13.0, "t1": None}]
        drv._attribute_sampler_steps(timeline)
        self.assertEqual(sam.steals[0]["step"], "dialog-commit")


# ---------------------------------------------------------------- F3
class TestFailure3Steps(unittest.TestCase):
    def test_begin_step_writes_sentinel_immediately(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        drv._begin_step("launch")
        self.assertEqual(len(drv._step_timeline), 1)
        entry = drv._step_timeline[0]
        self.assertEqual(entry["step"], "launch")
        self.assertIsNone(entry["t1"])  # sentinel: step still open
        drv._end_step("ok", "done")
        self.assertIsNotNone(drv._step_timeline[0]["t1"])

    def test_step_timeout_names_step_and_elapsed(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        drv._begin_step("output-combos")
        drv._step_deadline = time.monotonic() - 1.0  # already past
        with self.assertRaises(ts.StepTimeout) as cm:
            drv._check_step_deadline()
        self.assertEqual(cm.exception.step, "output-combos")
        self.assertGreater(cm.exception.elapsed, 0)
        # A step inside its deadline does not raise.
        drv._step_deadline = time.monotonic() + 60.0
        drv._check_step_deadline()


# ---------------------------------------------------------------- F6
class TestFailure6TransportValidator(unittest.TestCase):
    # Real arms from probe_p1_11_transport.py: COSTS=[[2,4],[3,1]].
    # 11a supply [30,20] > demand [10,15] -> z=35 (S1->D1=10 @2,
    # S2->D2=15 @1, dummy absorbs 25). 11b supply [10,15] <
    # demand [20,30] -> z=35 (same legs, dummy row supplies 25).
    # 11c balanced [10,20]/[10,20] -> z=40.
    def test_11b_unbalanced_dummy_implicit(self):
        # v3 11b: z=35 correct but the OLD validator rejected it
        # ("destination D1 received 10.0 != demand 20.0").
        prob = TransportProblem(
            title="T11b", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=[[2, 4], [3, 1]],
            supply=[10, 15], demand=[20, 30])
        parsed = {"status": "optimal", "objective_value": 35.0,
                  "allocations": [
                      {"source": "S1", "dest": "D1", "amount": 10.0,
                       "coeff": 2.0, "contrib": 20.0},
                      {"source": "S2", "dest": "D2", "amount": 15.0,
                       "coeff": 1.0, "contrib": 15.0}]}
        dmod.validate_transport(prob, parsed)  # must not raise

    def test_11a_unbalanced_ok(self):
        prob = TransportProblem(
            title="T11a", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=[[2, 4], [3, 1]],
            supply=[30, 20], demand=[10, 15])
        parsed = {"status": "optimal", "objective_value": 35.0,
                  "allocations": [
                      {"source": "S1", "dest": "D1", "amount": 10.0,
                       "coeff": 2.0, "contrib": 20.0},
                      {"source": "S2", "dest": "D2", "amount": 15.0,
                       "coeff": 1.0, "contrib": 15.0}]}
        dmod.validate_transport(prob, parsed)

    def test_11c_balanced_with_zero_leg(self):
        # v3 11c record: S1->D1=10 @2, S1->D2=0 @4, S2->D2=20 @1.
        prob = TransportProblem(
            title="T11c", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=[[2, 4], [3, 1]],
            supply=[10, 20], demand=[10, 20])
        parsed = {"status": "optimal", "objective_value": 40.0,
                  "allocations": [
                      {"source": "S1", "dest": "D1", "amount": 10.0,
                       "coeff": 2.0, "contrib": 20.0},
                      {"source": "S1", "dest": "D2", "amount": 0.0,
                       "coeff": 4.0, "contrib": 0.0},
                      {"source": "S2", "dest": "D2", "amount": 20.0,
                       "coeff": 1.0, "contrib": 20.0}]}
        dmod.validate_transport(prob, parsed)

    def test_printed_dummy_leg_accepted(self):
        prob = TransportProblem(
            title="T11b", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=[[2, 4], [3, 1]],
            supply=[10, 15], demand=[20, 30])
        parsed = {"status": "optimal", "objective_value": 35.0,
                  "allocations": [
                      {"source": "S1", "dest": "D1", "amount": 10.0,
                       "coeff": 2.0, "contrib": 20.0},
                      {"source": "S2", "dest": "D2", "amount": 15.0,
                       "coeff": 1.0, "contrib": 15.0},
                      {"source": "Dummy", "dest": "D1",
                       "amount": 10.0, "coeff": 0.0, "contrib": 0.0},
                      {"source": "Dummy", "dest": "D2",
                       "amount": 15.0, "coeff": 0.0, "contrib": 0.0}]}
        dmod.validate_transport(prob, parsed)

    def test_short_shipment_rejected(self):
        prob = TransportProblem(
            title="T11b", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=[[2, 4], [3, 1]],
            supply=[10, 15], demand=[20, 30])
        parsed = {"status": "optimal", "objective_value": 30.0,
                  "allocations": [
                      {"source": "S1", "dest": "D1", "amount": 10.0,
                       "coeff": 2.0, "contrib": 20.0},
                      {"source": "S2", "dest": "D2", "amount": 10.0,
                       "coeff": 1.0, "contrib": 10.0}]}
        with self.assertRaises(ValueError):
            dmod.validate_transport(prob, parsed)

    def test_nonzero_dummy_coeff_rejected(self):
        prob = TransportProblem(
            title="T11b", source_names=["S1", "S2"],
            dest_names=["D1", "D2"], costs=[[2, 4], [3, 1]],
            supply=[10, 15], demand=[20, 30])
        parsed = {"status": "optimal", "objective_value": 35.0,
                  "allocations": [
                      {"source": "S1", "dest": "D1", "amount": 10.0,
                       "coeff": 2.0, "contrib": 20.0},
                      {"source": "S2", "dest": "D2", "amount": 15.0,
                       "coeff": 1.0, "contrib": 15.0},
                      {"source": "Dummy", "dest": "D1",
                       "amount": 10.0, "coeff": 5.0}]}
        with self.assertRaises(ValueError):
            dmod.validate_transport(prob, parsed)


# ---------------------------------------------------------------- F7
class TestFailure7GameSolver(unittest.TestCase):
    def test_13a_exact(self):
        # Real arm: [[3,-1],[-2,1]] -> v=1/7, A (3/7,4/7),
        # B (2/7,5/7).
        value, a, b = dmod._solve_zero_sum_game([[3, -1], [-2, 1]])
        self.assertEqual(value, dmod.Fraction(1, 7))
        self.assertEqual([float(x) for x in a], [3 / 7, 4 / 7])
        self.assertEqual([float(x) for x in b], [2 / 7, 5 / 7])

    def test_saddle_exact(self):
        value, a, b = dmod._solve_zero_sum_game(
            [[2, 5], [1, 3]])
        self.assertEqual(value, 2)
        self.assertEqual([float(x) for x in a], [1.0, 0.0])
        self.assertEqual([float(x) for x in b], [1.0, 0.0])

    def test_rps_exact(self):
        value, a, b = dmod._solve_zero_sum_game(
            [[0, -1, 1], [1, 0, -1], [-1, 1, 0]])
        self.assertEqual(value, 0)
        for mix in (a, b):
            self.assertTrue(all(abs(float(x) - 1 / 3) < 1e-9
                                for x in mix))

    def test_13c_exact(self):
        # Real arm: [[3,1,1],[1,2,2],[0,0,0]] -> v=5/3. A3 is
        # strictly dominated; B2/B3 identical. The solver returns
        # A (1/3,2/3,0), B (1/3,2/3,0) — TORA's own printed mix.
        value, a, b = dmod._solve_zero_sum_game(
            [[3, 1, 1], [1, 2, 2], [0, 0, 0]])
        self.assertEqual(value, dmod.Fraction(5, 3))
        self.assertEqual([float(x) for x in a], [1 / 3, 2 / 3, 0.0])
        self.assertEqual([float(x) for x in b], [1 / 3, 2 / 3, 0.0])

    def test_validate_game_v3_rounded_prints(self):
        # v3 printed values (2-decimal mixes) must now PASS.
        # 13a/13b failed in the v3 BRIDGE validator ("row A1 earns
        # 0.1600 vs B's mix, above the value 0.14"; "mix sums to
        # 0.9900, not 1"); 13c passed in v3 and must still pass.
        cases = [
            ([[3, -1], [-2, 1]], 0.14, {"A1": 0.43, "A2": 0.57},
             {"B1": 0.29, "B2": 0.71}),
            ([[0, -1, 1], [1, 0, -1], [-1, 1, 0]], 0.0,
             {"A1": 0.33, "A2": 0.33, "A3": 0.33},
             {"B1": 0.33, "B2": 0.33, "B3": 0.33}),
            ([[3, 1, 1], [1, 2, 2], [0, 0, 0]], 1.67,
             {"A1": 0.33, "A2": 0.67, "A3": 0.0},
             {"B1": 0.33, "B2": 0.67, "B3": 0.0}),
        ]
        for payoffs, value, a_mix, b_mix in cases:
            prob = GameProblem(title="G", payoffs=payoffs)
            parsed = {"status": "optimal", "value": value,
                      "a_mix": a_mix, "b_mix": b_mix,
                      "payoffs": payoffs}
            dmod.validate_game(prob, parsed)  # must not raise

    def test_validate_game_wrong_value_rejected(self):
        prob = GameProblem(title="G", payoffs=[[3, -1], [-2, 1]])
        parsed = {"status": "optimal", "value": 0.5,
                  "a_mix": {"A1": 0.43, "A2": 0.57},
                  "b_mix": {"B1": 0.29, "B2": 0.71},
                  "payoffs": [[3, -1], [-2, 1]]}
        with self.assertRaises(ValueError):
            dmod.validate_game(prob, parsed)


# ---------------------------------------------------------------- F4/F5
class TestFailure4and5Queuing(unittest.TestCase):
    def test_check_queue_v3_12b_passes(self):
        import probe_p1_12_queuing as p12
        # v3 12b record values (ls truncated to 3 decimals by
        # TORA's print; lq/p0 at full precision).
        rec = {"parsed": {"ls": 1.984, "lq": 1.10769,
                          "lambda_eff": 1.75385, "ws": 1.13158,
                          "wq": 0.63158,
                          "pn": {"0": 0.12308, "1": 0.18462}},
               "error": None, "orphans": None}
        errs = p12.check_queue(rec, 3.0, 2.0, 1, 3.0, float("inf"),
                               {"ls": 1.98462}, "12b")
        self.assertEqual(errs, [])

    def test_check_queue_str_keys_p0(self):
        import probe_p1_12_queuing as p12
        # JSON round-trip: pn keys become strings.
        rec = {"parsed": {"ls": 2.4, "lq": 1.06667,
                          "lambda_eff": 4.0, "ws": 0.6,
                          "wq": 0.26667,
                          "pn": {"0": 0.2, "1": 0.26667}},
               "error": None, "orphans": None}
        errs = p12.check_queue(rec, 4.0, 3.0, 2, float("inf"),
                               float("inf"),
                               {"ls": 2.4, "lq": 1.0667, "p0": 0.2},
                               "12d")
        self.assertEqual(errs, [])

    def test_d12_arms_no_capital_infinity(self):
        import probe_p1_12_queuing as p12
        self.assertEqual(p12.D12_ARMS,
                         (("12d-infinity", "infinity"),
                          ("12d-99999", 99999)))
        for _tag, syslim in p12.D12_ARMS:
            self.assertNotEqual(syslim, "Infinity")


# ---------------------------------------------------------------- F8
class TestFailure8SubmenuName(unittest.TestCase):
    def test_lp_submenu_ok(self):
        import probe_p1_15_switch as p15
        self.assertTrue(p15._lp_submenu_ok({"submenu": 7.703}))
        self.assertFalse(p15._lp_submenu_ok({"elect": 1.0}))
        self.assertFalse(p15._lp_submenu_ok({"submenu": 0}))
        self.assertFalse(p15._lp_submenu_ok({}))


# ------------------------------------------------------- locale (b/d)
class TestLocaleParsers(unittest.TestCase):
    def test_f_comma_decimals(self):
        self.assertEqual(dmod._f("1,50"), 1.5)
        self.assertEqual(dmod._f("0,66667"), 0.66667)
        self.assertEqual(dmod._f("10000.00"), 10000.0)
        self.assertEqual(dmod._f("1.631.128"), 1631128.0)
        self.assertEqual(dmod._f("-1,00"), -1.0)
        self.assertEqual(dmod._f("2,000"), 2.0)

    def test_queuing_id_id_print(self):
        raw = _read_v3("p0-case10-v3/experiments/p0-case10/"
                       "c10-QUEUE-print.txt")
        p = dmod.parse_queuing_print_output(raw)
        self.assertAlmostEqual(p["rho"], 0.66667, places=5)
        self.assertAlmostEqual(p["ls"], 2.0)
        self.assertAlmostEqual(p["lq"], 1.33333, places=5)
        self.assertAlmostEqual(p["wq"], 0.66667, places=5)
        self.assertAlmostEqual((p.get("pn") or {}).get(0), 0.33333,
                               places=5)

    def test_queuing_en_us_12d_print(self):
        raw = _read_v3("p1-12-v3/experiments/p1-12-queuing/"
                       "tora-output-print.txt")
        p = dmod.parse_queuing_print_output(raw)
        self.assertAlmostEqual(p["ls"], 2.4)
        self.assertAlmostEqual(p["lq"], 1.06667, places=5)
        self.assertAlmostEqual((p.get("pn") or {}).get(0), 0.2)

    def test_lp_sensitivity_id_id_print(self):
        raw = _read_v3("p0-case10-v3/experiments/p0-case10/"
                       "c10-B-print.txt")
        sens = ts.parse_lp_sensitivity(raw)
        self.assertIsNotNone(sens)
        self.assertEqual(sens["dual_prices"], {1: 2.0, 2: 0.0,
                                               3: 1.0})

    def test_lp_parse_id_id_reddy(self):
        raw = _read_v3("p0-case10-v3/experiments/p0-case10/"
                       "c10-REDDY-1.5-print.txt")
        p = dmod.parse_print_output(raw)
        self.assertAlmostEqual(p["objective_value"], 21.0)
        self.assertAlmostEqual(p["variables"]["Interior"], 1.5)

    def test_echo_whole_print_fallback_klee(self):
        raw = _read_v3("p0-case7-v3/experiments/p0-case7/"
                       "c7-klee-print.txt")
        ev = ts._check_input_echo(
            raw, "lp", os.path.join(
                V3, "p0-case7-v3/experiments/p0-case7/c7-klee.txt"))
        self.assertIn("recovered from the whole printout",
                      ev["numeric"])


# ------------------------------------------------------- flow (c)
class TestFlowParserBlocks(unittest.TestCase):
    def test_flow_zero_real_print(self):
        raw = _read_v3("p1-14-v3/experiments/p1-14-network/"
                       "tora-output-print.txt")
        p = dmod.parse_flow_print_output(raw)
        self.assertEqual(p["status"], "optimal")
        self.assertEqual(p["value"], 0.0)
        self.assertEqual(len(p["flows"]), 10)
        self.assertTrue(all(v == 0.0 for r in p["flows"] for v in r))

    def test_flow_blocked_synthetic_n10(self):
        cap = [[0.0] * 10 for _ in range(10)]
        cap[0][1] = 5.0
        cap[1][9] = 5.0
        lines = ["MAXIMUM FLOW -- OUTPUT SUMMARY", "Title: Flow x",
                 "Maximum flow in network =5.00  (solution "
                 "completed in  1 itertions)"]
        for cols in (list(range(1, 7)), list(range(7, 11))):
            lines.append(" ".join(f"N{c}:0.00" for c in cols))
            for i in range(1, 11):
                off = [cap[i - 1][c - 1] for c in cols if c != i]
                lines.append(f"N{i}:0.00 " +
                             " ".join(f"{v:.2f}" for v in off))
        p = dmod.parse_flow_print_output("\n".join(lines))
        self.assertEqual(p["status"], "optimal")
        self.assertEqual(p["value"], 5.0)
        self.assertEqual(p["flows"][0][1], 5.0)
        self.assertEqual(p["flows"][1][9], 5.0)
        prob = NetworkProblem(title="Flow x", subtype="flow",
                              weights=cap)
        dmod.validate_flow(prob, p)  # must not raise


# ------------------------------------------------------- case 9 / MCP
class TestCase9PerCall(unittest.TestCase):
    def test_printer_plumbing_silent_driver(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp(),
                                  strategy="e3",
                                  printer_name="ToraTextOut-deadbeef")
        self.assertEqual(drv.printer_name, "ToraTextOut-deadbeef")
        self.assertEqual(drv.driver.printer_name,
                         "ToraTextOut-deadbeef")
        # e3 launcher must NOT warm UIA (case 17 handle leak).
        drv2 = ts.SilentToraDriver(workdir=tempfile.mkdtemp(),
                                   strategy="e2")
        self.assertEqual(drv2.printer_name,
                         dmod.PRINT_PRINTER_NAME)

    def test_print_lock_noop_on_linux(self):
        with dmod._print_lock():
            pass  # must not raise on Linux

    def test_kill_process_tree_linux(self):
        k, v, detail = ts._kill_process_tree(1234)
        self.assertEqual((k, v), (False, False))
        self.assertIn("non-Windows", detail)

    @unittest.skipUnless(importlib.util.find_spec("mcp") is not None,
                         "mcp SDK not installed")
    def test_mcp_per_call_helpers_distinct(self):
        import tora_mcp_server as m
        d1, d2 = m._call_workdir(), m._call_workdir()
        self.assertNotEqual(d1, d2)
        self.assertTrue(os.path.isdir(d1) and os.path.isdir(d2))
        p1, p2 = m._call_printer_name(), m._call_printer_name()
        self.assertNotEqual(p1, p2)
        self.assertTrue(p1.startswith("ToraTextOut-"))
        r = m.solve_linear_programming(
            "T-LP", "Maximize", ["x", "y"], [3.0, 5.0],
            [{"coeffs": [1.0, 0.0], "sense": "<=", "rhs": 4.0},
             {"coeffs": [0.0, 2.0], "sense": "<=", "rhs": 12.0},
             {"coeffs": [3.0, 2.0], "sense": "<=", "rhs": 18.0}])
        self.assertEqual(r["status"], "unsupported_platform")
        self.assertIn("tora-call-", r["problem_file"])
        self.assertTrue(os.path.isfile(r["problem_file"]))


# ------------------------------------------------------- gap (h)
class TestGapHInconclusive(unittest.TestCase):
    def test_p18_early_failure_is_inconclusive(self):
        import probe_p1_18_filedlg as p18
        rec = {"ok": False, "total_s": 25.0,
               "blind_error": "no SOLVE Menu popup",
               "step_timeline": []}
        errs, outcome = p18.judge(rec, "18b")
        self.assertEqual(outcome, "inconclusive-bridge-error")
        self.assertTrue(errs)

    def test_p18_late_failure_is_structured(self):
        import probe_p1_18_filedlg as p18
        rec = {"ok": False, "total_s": 25.0,
               "blind_error": "print: no print file",
               "step_timeline": [
                   {"step": "launch", "t0": 1.0, "t1": 1.1},
                   {"step": "dialog-commit", "t0": 2.0, "t1": 5.0},
                   {"step": "print", "t0": 6.0, "t1": None}]}
        errs, outcome = p18.judge(rec, "18x")
        self.assertEqual(outcome, "structured-error")
        self.assertEqual(errs, [])

    def test_p0_timeline_reached(self):
        import probe_p0_cases as p0
        self.assertTrue(p0._timeline_reached(
            [{"step": "print", "t0": 1.0, "t1": None}], "print"))
        self.assertFalse(p0._timeline_reached(
            [{"step": "elect", "t0": 1.0, "t1": 2.0}], "print"))
        self.assertFalse(p0._timeline_reached(None, "print"))


# ------------------------------------------------------- gap (f)
class TestGapFKillReport(unittest.TestCase):
    def test_close_proc_reports(self):
        class FakeProc:
            def __init__(self):
                self.pid = 4242
                self.terminated = False

            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0 if self.terminated else None

        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        proc = FakeProc()
        drv.proc = proc
        report = drv._close_proc()
        self.assertTrue(proc.terminated)
        self.assertIsNone(drv.proc)
        self.assertEqual(report["pid"], 4242)
        self.assertTrue(report["verified"])
        self.assertEqual(report["method"], "terminate")

    def test_kill_blind_tree_prefers_close_report(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        drv._e3_worker_pid = None
        drv._tora_pid_reported = None
        drv.proc = None
        drv._close_report = {"pid": 4242, "killed": True,
                             "verified": True, "method": "terminate"}
        # No pids at all -> empty report, verified True.
        rep = drv._kill_blind_tree()
        self.assertEqual(rep["pids"], [])
        self.assertTrue(rep["verified"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
