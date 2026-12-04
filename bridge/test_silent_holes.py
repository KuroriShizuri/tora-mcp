"""Opus 5.5 silent-validation hole tests (H1-H13).

Linux-safe unit tests for tora_silent.py's hole fixes — no
Windows, no TORA, no GUI. Windows-only paths (real hook install,
real Option2 poll, real process-tree kill) are covered by
construction + the GH Windows battery; what is tested here is
the logic that must hold on either platform: classification,
normalization, uniqueness, dual/brute-force proofs, echo/model
checks, and the pid filter.

Run: python3 -m pytest test_silent_holes.py -q
"""
import ctypes
import inspect
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tora_silent as ts  # noqa: E402
from tora_problem import (  # noqa: E402
    GameProblem, IPProblem, LPConstraint, LPProblem, QueuingProblem,
    TransportProblem)

HERE = os.path.dirname(os.path.abspath(__file__))
PRINT_FIXTURE = os.path.join(HERE, "test-fixtures",
                             "tora-print-reddy-mikks.txt")


def _read_print_fixture():
    with open(PRINT_FIXTURE, "rb") as f:
        return f.read().decode("cp1252", errors="replace")


def _lp_reddy():
    return LPProblem.from_file(os.path.join(HERE, "test-template.txt"))


# ---------------------------------------------------------------- H1
class TestWinEventDetector(unittest.TestCase):
    def test_foreground_tora_pid_is_a_steal(self):
        det = ts.WinEventStealDetector(None, pids={999})
        kind = det.record_event({"t": 1.0,
                                 "event": ts.EVENT_SYSTEM_FOREGROUND,
                                 "fg_hwnd": 200, "fg_pid": 999,
                                 "fg_class": "ThunderRT6FormDC"})
        self.assertEqual(kind, "steal")
        self.assertEqual(det.summary()["steal_count_winevent"], 1)

    def test_show_tora_pid_is_a_flash(self):
        det = ts.WinEventStealDetector(None, pids={999})
        kind = det.record_event({"t": 1.0,
                                 "event": ts.EVENT_OBJECT_SHOW,
                                 "fg_hwnd": 200, "fg_pid": 999,
                                 "fg_class": "ThunderRT6FormDC"})
        self.assertEqual(kind, "flash")
        self.assertEqual(det.summary()["flash_count"], 1)

    def test_foreground_null_is_an_event_not_a_non_sample(self):
        det = ts.WinEventStealDetector(None, pids={999})
        kind = det.record_event({"t": 1.0,
                                 "event": ts.EVENT_SYSTEM_FOREGROUND,
                                 "fg_hwnd": 0, "fg_pid": None,
                                 "fg_class": ""})
        self.assertEqual(kind, "null")
        self.assertEqual(det.summary()["fg_null_count"], 1)

    def test_other_pid_is_not_a_steal(self):
        # Opus fix #2, Failure 1 (v3 correction): a FOREGROUND
        # event for a pid OUTSIDE the worker/tora set is no longer
        # "other" — it is "foreign", recorded in
        # foreign_foreground_events and counted in
        # passed_zero_steal. The v3 thief (a conhost/powershell
        # window) hid exactly here: winevent 0 while poll saw 1.
        # It is still NOT a pid-attributed steal (steal_count 0).
        det = ts.WinEventStealDetector(None, pids={999})
        kind = det.record_event({"t": 1.0,
                                 "event": ts.EVENT_SYSTEM_FOREGROUND,
                                 "fg_hwnd": 100, "fg_pid": 1,
                                 "fg_class": "Notepad"})
        self.assertEqual(kind, "foreign")
        self.assertEqual(det.summary()["steal_count_winevent"], 0)
        self.assertEqual(
            det.summary()["foreign_foreground_count"], 1)
        self.assertEqual(
            len(det.summary()["foreign_foreground_events"]), 1)

    def test_rapid_events_are_all_recorded(self):
        # The point of the hook: three events 20 ms apart are all
        # recorded, where a 50 ms poll would see at most one.
        det = ts.WinEventStealDetector(None, pids={999})
        for i, t in enumerate((1.000, 1.020, 1.040)):
            det.record_event({"t": t,
                              "event": ts.EVENT_SYSTEM_FOREGROUND,
                              "fg_hwnd": 200 + i, "fg_pid": 999,
                              "fg_class": "ThunderRT6FormDC"})
        self.assertEqual(det.summary()["events"], 3)
        self.assertEqual(det.summary()["steal_count_winevent"], 3)

    def test_identical_repeat_within_1s_dedupes(self):
        det = ts.WinEventStealDetector(None, pids={999})
        for t in (1.0, 1.5):
            det.record_event({"t": t,
                              "event": ts.EVENT_OBJECT_FOCUS,
                              "fg_hwnd": 200, "fg_pid": 999,
                              "fg_class": "ThunderRT6FormDC"})
        self.assertEqual(det.summary()["events"], 1)

    def test_start_noop_without_win32(self):
        det = ts.WinEventStealDetector(None, pids={999})
        self.assertFalse(det.start())
        self.assertEqual(det.stop()["steal_count_winevent"], 0)

    def test_late_pid_is_classified_at_stop(self):
        # P3 (case 5): the TORA pid is only added via set_pids()
        # AFTER the events were recorded — a kind frozen at
        # record time loses them. Classification is lazy: an
        # event recorded before the pid was known must count as
        # a steal once the pid is added.
        det = ts.WinEventStealDetector(None)
        det.record_event({"t": 1.0,
                          "event": ts.EVENT_SYSTEM_FOREGROUND,
                          "fg_hwnd": 200, "fg_pid": 999,
                          "fg_class": "ThunderRT6FormDC"})
        self.assertEqual(det.summary()["steal_count_winevent"], 0)
        det.set_pids({999})
        self.assertEqual(det.summary()["steal_count_winevent"], 1)
        self.assertEqual(det.summary()["events"], 1)

    def test_hooks_installed_on_pump_thread(self):
        # P3 (case 5, run 46933933395): hooks installed on the
        # caller thread + pump on another thread = 0 events.
        # SetWinEventHook must run on the pump thread itself.
        import threading

        class FakeUser32:
            def __init__(self):
                self.install_thread = None
                self.unhooked = []

            def SetWinEventHook(self, *a):
                self.install_thread = threading.get_ident()
                return 4242

            def PeekMessageW(self, *a):
                return 0

            def TranslateMessage(self, *a):
                return True

            def DispatchMessageW(self, *a):
                return 0

            def UnhookWinEvent(self, hook):
                self.unhooked.append(hook)
                return True

        fake = FakeUser32()
        det = ts.WinEventStealDetector({"user32": fake})
        self.assertTrue(det.start())
        try:
            self.assertNotEqual(
                fake.install_thread, threading.get_ident(),
                "hooks installed on the caller thread, not the "
                "pump thread")
            self.assertEqual(det.started, True)
        finally:
            det.stop()
        # 4 hooks now: FOREGROUND + SHOW + FOCUS + CREATE (Failure 1).
        self.assertEqual(fake.unhooked, [4242] * 4)
        self.assertFalse(det.started)


class TestNetworkSubmoduleCaptions(unittest.TestCase):
    def test_submodule_names_are_exact_menu_captions(self):
        # P3 (case 14, run 46944002300): the live Network submenu
        # captions are "Minimal Spanning Tree" / "Shortest Route"
        # / "Maximal Flow" — the short names ("Spanning" /
        # "Shortest" / "Flow") match nothing under the exact
        # matcher, so Network elect failed at every n. Every
        # caller must pass the exact caption.
        import re
        exact = {"Minimal Spanning Tree", "Shortest Route",
                 "Maximal Flow"}
        short = {"Spanning", "Shortest", "Flow"}
        for fname in ("tora_mcp_server.py", "tora_cli.py",
                      "probe_p1_14_network.py"):
            path = os.path.join(HERE, fname)
            with open(path, encoding="utf-8") as f:
                src = f.read()
            found = re.findall(r'submodule="([^"]+)"', src)
            self.assertTrue(found, f"{fname}: no submodule= found")
            for name in found:
                self.assertIn(
                    name, exact,
                    f"{fname}: submodule {name!r} is not an exact "
                    f"Network submenu caption")
                self.assertNotIn(name, short)

    def test_positive_control_not_performed_without_win32(self):
        det = ts.WinEventStealDetector(None, pids={999})
        res = ts.run_steal_positive_control(det, None,
                                            durations=(0.02,))
        self.assertEqual(res["performed"], [False])
        self.assertFalse(res["passed"])  # not performed != caught


class TestFocusSamplerNullAndCursor(unittest.TestCase):
    def test_foreground_null_recorded_as_event(self):
        fs = ts.FocusSampler(None, tora_pid=999, user_hwnd=100)
        fs.record({"t": 1.0, "fg_hwnd": 0, "fg_pid": None,
                   "fg_class": "", "cursor": [10, 10]})
        fs.record({"t": 1.05, "fg_hwnd": 0, "fg_pid": None,
                   "fg_class": "", "cursor": [10, 10]})
        fs.record({"t": 1.1, "fg_hwnd": 100, "fg_pid": 1,
                   "fg_class": "Notepad", "cursor": [10, 10]})
        self.assertEqual(len(fs.null_events), 1)  # contiguous = 1
        self.assertEqual(fs.steals, [])

    def test_appstarting_seconds_from_samples(self):
        fs = ts.FocusSampler(None, tora_pid=999, user_hwnd=100,
                             interval=0.05)
        for i in range(4):
            fs.record({"t": 1.0 + i * 0.05, "fg_hwnd": 100, "fg_pid": 1,
                       "fg_class": "Notepad", "cursor": [10, 10],
                       "appstarting": i < 2})
        out = fs.stop()
        self.assertEqual(out["appstarting_samples"], 2)
        self.assertAlmostEqual(out["appstarting_seconds"], 0.1)


# ---------------------------------------------------------------- H2
class TestFeedbackFlag(unittest.TestCase):
    def test_forceofffeedback_constant(self):
        self.assertEqual(ts.STARTF_FORCEOFFFEEDBACK, 0x80)

    def test_cursor_info_noop_without_win32(self):
        self.assertEqual(ts._cursor_info(None), (None, False, False))


# ---------------------------------------------------------------- H3/H4
class TestKillTreeAndStaleOutput(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32",
                     "Linux-only: on Windows _kill_process_tree "
                     "verifies absence, so a nonexistent pid "
                     "returns (False, True) — and whether pid 1234 "
                     "exists on the runner is luck (run 46943367814 "
                     "passed, 46944869098 failed on the same code)")
    def test_kill_tree_noop_on_linux(self):
        killed, verified, detail = ts._kill_process_tree(1234)
        self.assertEqual((killed, verified), (False, False))
        self.assertIn("non-Windows", detail)

    def test_delete_output_file_removes_stale(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        path = os.path.join(drv.workdir, "tora-out.txt")
        with open(path, "w") as f:
            f.write("stale A")
        drv._delete_output_file(path)
        self.assertFalse(os.path.exists(path))

    def test_delete_output_file_missing_is_fine(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        drv._delete_output_file(
            os.path.join(drv.workdir, "tora-out.txt"))  # must not raise


# ---------------------------------------------------------------- H5
class TestLPDuality(unittest.TestCase):
    def test_sensitivity_parse_real_fixture(self):
        sens = ts.parse_lp_sensitivity(_read_print_fixture())
        self.assertEqual(sens["dual_prices"],
                         {1: 0.75, 2: 0.5, 3: 0.0, 4: 0.0})
        self.assertEqual(sens["reduced_costs"],
                         {"Exterior": 0.0, "Interior": 0.0})

    def test_optimality_proved_on_real_fixture(self):
        from tora_driver import parse_print_output
        parsed = parse_print_output(_read_print_fixture())
        out = ts.validate_lp_optimality(_lp_reddy(), parsed,
                                        _read_print_fixture())
        self.assertEqual(out["dual_objective"], 21.0)
        self.assertFalse(out["bound_dual_active"])

    def test_tampered_dual_price_caught(self):
        from tora_driver import parse_print_output
        raw = _read_print_fixture()
        parsed = parse_print_output(raw)
        raw2 = raw.replace("36.00        0.75", "36.00        0.50")
        with self.assertRaises(ValueError):
            ts.validate_lp_optimality(_lp_reddy(), parsed, raw2)

    def test_feasible_nonoptimal_vertex_caught(self):
        # (4,0) with z=20 is feasible and z == c.x — the OLD
        # validator passes it. The dual check must not.
        from tora_driver import parse_print_output, validate_solution
        parsed = parse_print_output(_read_print_fixture())
        parsed["variables"] = {"Exterior": 4.0, "Interior": 0.0}
        parsed["objective_value"] = 20.0
        validate_solution(_lp_reddy(), parsed)  # old check passes
        with self.assertRaises(ValueError):
            ts.validate_lp_optimality(_lp_reddy(), parsed,
                                      _read_print_fixture())

    def test_missing_sensitivity_section_fails(self):
        from tora_driver import parse_print_output
        parsed = parse_print_output(_read_print_fixture())
        with self.assertRaises(ValueError):
            ts.validate_lp_optimality(
                _lp_reddy(), parsed,
                "LINEAR PROGRAMMING OUTPUT SUMMARY\nObjective Value = 21\n")


class TestOptimalityRecomputedReducedCosts(unittest.TestCase):
    """validate_lp_optimality must recompute reduced costs from
    the REQUEST's objective (rc_j = c_j - sum_i a_ij*y_i), not
    trust the print's reduced costs (Opus review of the
    _echo_numbers fix: request (20000, 100000) on the A-B print
    passes echo + strong duality with printed rc 0,0).
    """

    def _problem_ab(self, obj):
        return LPProblem(title="Produksi A B", sense="Maximize",
                         var_names=["A", "B"], objective=list(obj),
                         constraints=[LPConstraint([2.0, 1.0], "<=", 100.0),
                                      LPConstraint([1.0, 2.0], "<=", 80.0)])

    def _raw_ab(self):
        return "\n".join([
            "LINEAR PROGRAMMING OUTPUT SUMMARY",
            "Title: Produksi A B",
            "Objective Value =  2800000",
            "                          ***Sensitivity Analysis***",
            "  Variable               Current Obj Coef Min Obj Coef Max Obj Coeff Reduced Cost",
            "          x1: A           50000,00    20000,00    80000,00        0,00",
            "          x2: B           40000,00    25000,00   100000,00        0,00",
            "          Constraint   Current RHS     Min RHS     Max RHS  Dual Price",
            "          1 (<)             100,00       40,00      160,00    20000,00",
            "          2 (<)              80,00       50,00      200,00    10000,00"])

    def _parsed_ab(self):
        return {"variables": {"A": 40.0, "B": 20.0},
                "objective_value": 2800000.0}

    def test_true_objective_passes_with_zero_recomputed_rc(self):
        out = ts.validate_lp_optimality(
            self._problem_ab([50000.0, 40000.0]),
            self._parsed_ab(), self._raw_ab())
        self.assertEqual(out["reduced_costs"], {"A": 0.0, "B": 0.0})
        self.assertEqual(out["dual_objective"], 2800000.0)

    def test_wrong_objective_20000_100000_rejected(self):
        # Recomputed rc are [-30000, 60000]: not dual-feasible,
        # although echo + strong duality both pass.
        with self.assertRaises(ValueError):
            ts.validate_lp_optimality(
                self._problem_ab([20000.0, 100000.0]),
                self._parsed_ab(), self._raw_ab())

    def test_swapped_objective_rejected(self):
        # Recomputed rc are [-10000, 10000]: B is dual-infeasible.
        with self.assertRaises(ValueError):
            ts.validate_lp_optimality(
                self._problem_ab([40000.0, 50000.0]),
                self._parsed_ab(), self._raw_ab())

    def test_missing_dual_price_raises_value_error(self):
        # A print missing one dual price must raise ValueError
        # ("dual prices missing"), not KeyError from the
        # recompute loop (re-review condition, Putaran 2).
        raw = "\n".join(
            line for line in self._raw_ab().split("\n")
            if "2 (<)" not in line)
        with self.assertRaisesRegex(ValueError, "dual prices missing"):
            ts.validate_lp_optimality(
                self._problem_ab([50000.0, 40000.0]),
                self._parsed_ab(), raw)


def _ip_opus_case8():
    return IPProblem(
        title="IP B&B", sense="Maximize", var_names=["x1", "x2"],
        objective=[5.0, 4.0],
        constraints=[LPConstraint([1.0, 1.0], "<=", 5.0),
                     LPConstraint([10.0, 6.0], "<=", 45.0)])


class TestIPBruteForce(unittest.TestCase):
    def test_opus_case8_optimum_proved(self):
        parsed = {"status": "optimal", "objective_value": 23.0,
                  "variables": {"x1": 3.0, "x2": 2.0}}
        out = ts.validate_ip_bruteforce(_ip_opus_case8(), parsed)
        self.assertTrue(out["checked"])
        self.assertEqual(out["best_z"], 23.0)
        self.assertEqual(out["best_x"], [3, 2])
        self.assertEqual(out["combos"], 30)

    def test_suboptimal_claim_caught(self):
        parsed = {"status": "optimal", "objective_value": 19.0,
                  "variables": {"x1": 3.0, "x2": 1.0}}
        with self.assertRaises(ValueError):
            ts.validate_ip_bruteforce(_ip_opus_case8(), parsed)

    def test_noninteger_claim_caught(self):
        parsed = {"status": "optimal", "objective_value": 23.75,
                  "variables": {"x1": 3.75, "x2": 1.25}}
        with self.assertRaises(ValueError):
            ts.validate_ip_bruteforce(_ip_opus_case8(), parsed)

    def test_underivable_bounds_skip_is_recorded(self):
        # A >= constraint gives no upper bound from <= rows, and
        # there is no usable <= row: brute force must SKIP loudly.
        p = IPProblem(title="T", sense="Maximize", var_names=["x"],
                      objective=[1.0],
                      constraints=[LPConstraint([1.0], ">=", 1.0)])
        parsed = {"status": "optimal", "objective_value": 1.0,
                  "variables": {"x": 1.0}}
        out = ts.validate_ip_bruteforce(p, parsed)
        self.assertFalse(out["checked"])
        self.assertIn("underivable", out["reason"])


@unittest.skipUnless(
    __import__("importlib").util.find_spec("scipy") is not None,
    "scipy not installed")
class TestScipyComparison(unittest.TestCase):
    """H5 test-time check: TORA's optimum vs scipy/HiGHS."""

    def test_reddy_matches_highs(self):
        from scipy.optimize import linprog
        p = _lp_reddy()
        res = linprog([-c for c in p.objective],
                      A_ub=[c.coeffs for c in p.constraints],
                      b_ub=[c.rhs for c in p.constraints],
                      bounds=[(0, None)] * p.nvars, method="highs")
        self.assertTrue(res.success)
        self.assertAlmostEqual(-res.fun, 21.0, places=6)

    def test_klee_minty_matches_highs(self):
        # Opus case 7: 3-dim Klee-Minty cube, 7 pivots, z=10000.
        from scipy.optimize import linprog
        res = linprog([-100.0, -10.0, -1.0],
                      A_ub=[[1, 0, 0], [20, 1, 0], [200, 20, 1]],
                      b_ub=[1, 100, 10000],
                      bounds=[(0, None)] * 3, method="highs")
        self.assertTrue(res.success)
        self.assertAlmostEqual(-res.fun, 10000.0, places=6)
        self.assertAlmostEqual(res.x[2], 10000.0, places=6)


# ---------------------------------------------------------------- H6
class TestMenuStateAndWait(unittest.TestCase):
    def _fake_w32_getmenustate(self, state):
        user32 = mock.Mock()
        user32.GetMenuItemInfoW.side_effect = RuntimeError("no info")
        user32.GetMenuState.return_value = state
        return {"user32": user32, "kernel32": mock.Mock(),
                "gdi32": mock.Mock()}

    def test_disabled_item_detected_via_getmenustate(self):
        w32 = self._fake_w32_getmenustate(ts.MFS_DISABLED)
        disabled, state = ts._menu_item_state(w32, 123, 0)
        self.assertTrue(disabled)

    def test_enabled_item_not_disabled(self):
        w32 = self._fake_w32_getmenustate(0)
        disabled, _state = ts._menu_item_state(w32, 123, 0)
        self.assertFalse(disabled)

    def test_assert_enabled_raises_on_disabled(self):
        w32 = self._fake_w32_getmenustate(ts.MFS_GRAYED)
        with self.assertRaises(ts._SilentFail):
            ts._assert_menu_item_enabled(w32, 123, 0, "Solve Problem")

    def test_wait_expected_window_success(self):
        self.assertTrue(ts._wait_expected_window(lambda: True, 1.0,
                                                 "a popup", "menu-p2"))

    def test_wait_expected_window_raises_naming_window(self):
        with self.assertRaises(ts._SilentFail) as cm:
            ts._wait_expected_window(lambda: None, 0.05,
                                     "the output screen", "menu-p2")
        self.assertIn("the output screen", str(cm.exception))


# ---------------------------------------------------------------- H7
class TestCaptionNormalization(unittest.TestCase):
    def test_single_ampersand_dropped(self):
        self.assertEqual(ts.normalize_menu_caption("&Final solution"),
                         "Final solution")

    def test_double_ampersand_becomes_one(self):
        self.assertEqual(ts.normalize_menu_caption("&&Save"), "&Save")

    def test_shortcut_after_tab_dropped(self):
        self.assertEqual(ts.normalize_menu_caption("Solve\tF5"), "Solve")
        self.assertEqual(ts.normalize_menu_caption("&Open\tCtrl+O"),
                         "Open")

    def test_no_prefix_or_substring_match(self):
        self.assertFalse(ts._menu_text_equal("Solve Problem", "Solve"))
        self.assertFalse(ts._menu_text_equal("Solve", "Solve Problem"))
        self.assertTrue(ts._menu_text_equal("&Final solution",
                                            "Final solution"))

    def test_unique_match_ok(self):
        items = [{"index": 0, "text": "Algebraic"},
                 {"index": 1, "text": "&Final solution"},
                 {"index": 2, "text": ""}]
        item, err = ts.menu_find_unique(items, "Final solution")
        self.assertIsNone(err)
        self.assertEqual(item["index"], 1)

    def test_zero_matches_is_an_error(self):
        item, err = ts.menu_find_unique([{"index": 0, "text": "A"}], "B")
        self.assertIsNone(item)
        self.assertIn("no menu item matches", err)

    def test_two_matches_is_ambiguous(self):
        items = [{"index": 0, "text": "Solve"},
                 {"index": 2, "text": "&Solve"}]
        item, err = ts.menu_find_unique(items, "Solve")
        self.assertIsNone(item)
        self.assertIn("ambiguous", err)
        self.assertIn("[0, 2]", err)

    def test_separator_never_matches(self):
        items = [{"index": 0, "text": ""},
                 {"index": 1, "text": "Solve Problem"}]
        item, err = ts.menu_find_unique(items, "Solve Problem")
        self.assertEqual(item["index"], 1)


def _fake_menu_w32(rows):
    """Fake win32 whose popup menu is `rows` = [(text, id, state)].

    rows are the RAW HMENU positions, separators included.
    """
    user32 = mock.Mock()
    hmenu = 0xABCD
    user32.SendMessageW.return_value = hmenu
    user32.GetMenuItemCount.return_value = len(rows)
    user32.GetMenuItemID.side_effect = lambda h, i: rows[i][1]

    def _get_str(h, i, buf, n, flags):
        buf.value = rows[i][0]
        return len(rows[i][0])

    user32.GetMenuStringW.side_effect = _get_str
    user32.GetMenuState.side_effect = lambda h, i, f: rows[i][2]
    return {"user32": user32, "kernel32": mock.Mock(),
            "gdi32": mock.Mock()}


class TestMenuDumpSeparators(unittest.TestCase):
    def test_indices_include_separators(self):
        # Positions: 0 Solve Problem, 1 SEPARATOR, 2 Algebraic.
        # MN_SELECTITEM wParam is the raw position, so Algebraic
        # is 2, not 1 — a dump that skipped separators would pick
        # the separator.
        rows = [("Solve Problem", 101, 0), ("", 0, ts.MF_SEPARATOR),
                ("Algebraic", 102, 0)]
        w32 = _fake_menu_w32(rows)
        items = ts.menu_dump(w32, 0x1234)
        self.assertEqual([it["index"] for it in items], [0, 1, 2])
        self.assertIn("SEPARATOR", items[1]["flags"])
        item, err = ts.menu_find_unique(items, "Algebraic")
        self.assertIsNone(err)
        self.assertEqual(item["index"], 2)

    def test_popup_command_id_normalized_match(self):
        rows = [("&Final solution", 77, 0)]
        w32 = _fake_menu_w32(rows)
        cmd, items = ts.popup_menu_command_id(w32, 0x1234,
                                              "Final solution")
        self.assertEqual(cmd, 77)

    def test_popup_command_id_ambiguous_returns_none(self):
        rows = [("Solve", 1, 0), ("&Solve", 2, 0)]
        w32 = _fake_menu_w32(rows)
        cmd, _items = ts.popup_menu_command_id(w32, 0x1234, "Solve")
        self.assertIsNone(cmd)


# ---------------------------------------------------------------- H3/H4/H8
class TestEchoAndModelType(unittest.TestCase):
    def _print_for(self, title, obj, cons):
        lines = ["TORA Optimization System",
                 "LINEAR PROGRAM -- ORIGINAL DATA",
                 f"Title: {title}",
                 " ".join(f"{v:.2f}" for v in obj)]
        for i, (coeffs, sense, rhs) in enumerate(cons, start=1):
            lines.append(f"( {i})   " +
                         "    ".join(f"{c:.2f}" for c in coeffs) +
                         f"      {sense}   {rhs:.2f}")
        lines += ["Lower Bound 0.00    0.00",
                  "LINEAR PROGRAMMING OUTPUT SUMMARY",
                  f"Title: {title}",
                  "Objective Value =  36"]
        return "\n".join(lines)

    def _problem_files(self, d, obj):
        p = LPProblem(title="T", sense="Maximize", var_names=["x", "y"],
                      objective=obj,
                      constraints=[LPConstraint([1.0, 0.0], "<=", 4.0),
                                   LPConstraint([0.0, 2.0], "<=", 12.0),
                                   LPConstraint([3.0, 2.0], "<=", 18.0)])
        path = os.path.join(d, "p.txt")
        p.to_file(path)
        return path

    def test_echo_passes_for_matching_problem(self):
        # Opus case 1, problem A: max 3x+5y, z=36 at (2,6).
        with tempfile.TemporaryDirectory() as d:
            path = self._problem_files(d, [3.0, 5.0])
            raw = self._print_for("T", [3.0, 5.0],
                                  [([1.0, 0.0], "<=", 4.0),
                                   ([0.0, 2.0], "<=", 12.0),
                                   ([3.0, 2.0], "<=", 18.0)])
            ev = ts._check_input_echo(raw, "lp", path)
            self.assertIn("matched", ev["numeric"])

    def test_echo_fails_for_other_objective_same_constraints(self):
        # Opus case 1, problem B's print answering A's request:
        # same constraints, different objective — the OLD code
        # would validate B's numbers against A only if z matched;
        # the echo check must catch the swap outright.
        with tempfile.TemporaryDirectory() as d:
            path = self._problem_files(d, [3.0, 5.0])  # request A
            raw = self._print_for("T", [5.0, 2.0],  # printout of B
                                  [([1.0, 0.0], "<=", 4.0),
                                   ([0.0, 2.0], "<=", 12.0),
                                   ([3.0, 2.0], "<=", 18.0)])
            with self.assertRaises(ValueError):
                ts._check_input_echo(raw, "lp", path)

    def test_echo_fails_on_title_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._problem_files(d, [3.0, 5.0])
            raw = self._print_for("OTHER", [3.0, 5.0],
                                  [([1.0, 0.0], "<=", 4.0),
                                   ([0.0, 2.0], "<=", 12.0),
                                   ([3.0, 2.0], "<=", 18.0)])
            with self.assertRaises(ValueError):
                ts._check_input_echo(raw, "lp", path)

    def test_model_type_mismatch_fails(self):
        raw = ("TRANSPORTATION MODEL OUTPUT SUMMARY\n"
               "Objective Value (minimum cost) =60.00\n")
        with self.assertRaises(ValueError):
            ts._check_model_type(raw, "lp")

    def test_model_type_ok(self):
        self.assertEqual(
            ts._check_model_type(_read_print_fixture(), "lp"),
            {"model_header": "LINEAR PROGRAM"})

    def test_real_fixture_echo_passes(self):
        ev = ts._check_input_echo(_read_print_fixture(), "lp",
                                  os.path.join(HERE, "test-template.txt"))
        self.assertIn("matched", ev["title"])
        self.assertIn("matched", ev["numeric"])


# ---------------------------------------------------------------- H3/H4
# (Case 7b: wide objective coefficients)
class TestEchoWideObjectiveCoefficients(unittest.TestCase):
    """Line 16 of the A-B blind print (run2): TORA prints
    "Maximize" vertically over the objective-coefficient column,
    so 50000,00 + 40000,00 merge into the unconvertible token
    "0,0040000,00". _echo_numbers must skip it (not raise) and
    the Case 7 whole-print re-check must decide. The line is
    stored verbatim in test-fixtures (extracted mechanically
    from the Opus package, never retyped).
    """
    LINE16 = os.path.join(HERE, "test-fixtures",
                          "echo-wide-objective-line16.txt")

    def _line16(self):
        with open(self.LINE16, "rb") as f:
            return f.read().decode("latin-1")

    def _print_ab(self, title="Produksi A B"):
        lines = ["TORA Optimization System",
                 "LINEAR PROGRAM -- ORIGINAL DATA",
                 f"Title: {title}",
                 self._line16(),
                 "( 1)   2,00    1,00      <=  100,00",
                 "( 2)   1,00    2,00      <=   80,00",
                 "Lower Bound 0.00    0.00",
                 "LINEAR PROGRAMMING OUTPUT SUMMARY",
                 f"Title: {title}",
                 "Final Iteration No.:  3",
                 "Objective Value =  2800000",
                 "Variable           Value   Obj Coeff  Obj Val Contrib",
                 "        x1: A              40,00    50000,00  2000000,00",
                 "        x2: B              20,00    40000,00   800000,00"]
        return "\n".join(lines)

    def _problem_ab(self, d, obj):
        p = LPProblem(title="Produksi A B", sense="Maximize",
                      var_names=["A", "B"], objective=list(obj),
                      constraints=[LPConstraint([2.0, 1.0], "<=", 100.0),
                                   LPConstraint([1.0, 2.0], "<=", 80.0)])
        path = os.path.join(d, "case-ab.txt")
        p.to_file(path)
        return path

    def test_line16_does_not_raise(self):
        # The merged token "0,0040000,00" used to raise
        # ValueError in _f; it is now skipped.
        out = ts._echo_numbers(self._line16())
        self.assertEqual(out, [5.0, 0.0, 0.0, 0.0])

    def test_ab_case_passes_with_two_recovered(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._problem_ab(d, [50000.0, 40000.0])
            ev = ts._check_input_echo(self._print_ab(), "lp", path)
            self.assertIn("2 of 10 values recovered", ev["numeric"])

    def test_absent_objective_still_rejected(self):
        # 60000 appears nowhere in the print: fail-closed.
        with tempfile.TemporaryDirectory() as d:
            path = self._problem_ab(d, [60000.0, 40000.0])
            with self.assertRaises(ValueError):
                ts._check_input_echo(self._print_ab(), "lp", path)


# ---------------------------------------------------------------- H12
class TestPidFilter(unittest.TestCase):
    def test_enum_requires_pid(self):
        sig = inspect.signature(ts._enum_top_raw)
        self.assertNotIn("pid", [p for p, v in sig.parameters.items()
                                 if v.default is not inspect._empty])

    def _fake_enum_w32(self):
        # Windows: hwnd 11/12 belong to tora pid 999, hwnd 13 to
        # the user's Explorer (pid 7) with an open context menu.
        wins = {11: (999, "TORA ", "ThunderRT6FormDC"),
                12: (999, "", "#32768"),
                13: (7, "", "#32768")}
        user32 = mock.Mock()

        def _enum(cb, _):
            for hwnd in wins:
                cb(hwnd, None)
            return True

        user32.EnumWindows.side_effect = _enum
        user32.GetWindowThreadProcessId.side_effect = (
            lambda hwnd, p: (ctypes.cast(
                p, ctypes.POINTER(ctypes.c_ulong)).__setitem__(0, wins[hwnd][0]), 1)[1])
        user32.GetWindowTextW.side_effect = (
            lambda hwnd, buf, n: (setattr(buf, "value", wins[hwnd][1]),
                                  len(wins[hwnd][1]))[1])
        user32.GetClassNameW.side_effect = (
            lambda hwnd, buf, n: (setattr(buf, "value", wins[hwnd][2]),
                                  len(wins[hwnd][2]))[1])
        return {"user32": user32, "kernel32": mock.Mock(),
                "gdi32": mock.Mock()}

    def test_enum_returns_only_tora_pid(self):
        w32 = self._fake_enum_w32()
        got = ts._enum_top_raw(w32, 999)
        self.assertEqual(sorted(h for h, _t, _c in got), [11, 12])

    def test_find_popup_ignores_user_context_menu(self):
        w32 = self._fake_enum_w32()
        got = ts._find_top_raw(w32, 999, class_name="#32768")
        self.assertEqual(got, 12)  # the TORA popup, not Explorer's


# ---------------------------------------------------------------- H13
class TestHiddenDialogScan(unittest.TestCase):
    def _fake_dialog_w32(self, dialogs):
        """dialogs: [(hwnd, title, [child texts], has_vb_child)]."""
        user32 = mock.Mock()
        by_hwnd = {h: (t, texts, vb) for h, t, texts, vb in dialogs}
        texts_by_hwnd = {}
        for hwnd, _t, texts, vb in dialogs:
            for i, t in enumerate(texts):
                texts_by_hwnd[1000 + i] = ("ThunderRT6Label", t)
            if vb:
                texts_by_hwnd[1999] = ("vbTora98",
                                       "Run-time error '482'")

        def _enum(cb, _):
            for hwnd, _t, _texts, _vb in dialogs:
                cb(hwnd, None)
            return True

        user32.EnumWindows.side_effect = _enum
        user32.GetWindowThreadProcessId.side_effect = (
            lambda hwnd, p: (ctypes.cast(
                p, ctypes.POINTER(ctypes.c_ulong)).__setitem__(0, 999),
                1)[1])

        def _get_text(hwnd, buf, n):
            if hwnd in texts_by_hwnd:
                val = texts_by_hwnd[hwnd][1]
            elif hwnd in by_hwnd:
                val = by_hwnd[hwnd][0]
            else:
                val = ""
            buf.value = val
            return len(val)

        def _get_class(hwnd, buf, n):
            if hwnd in texts_by_hwnd:
                val = texts_by_hwnd[hwnd][0]
            else:
                val = "#32770"
            buf.value = val
            return len(val)

        user32.GetWindowTextW.side_effect = _get_text
        user32.GetClassNameW.side_effect = _get_class

        def _children(hwnd, cb, _):
            if hwnd not in by_hwnd:
                return True  # leaves have no children
            _t, texts, vb = by_hwnd[hwnd]
            for i, _tt in enumerate(texts):
                cb(1000 + i, None)
            if vb:
                cb(1999, None)
            return True

        user32.EnumChildWindows.side_effect = _children
        return {"user32": user32, "kernel32": mock.Mock(),
                "gdi32": mock.Mock()}

    def test_error_dialog_surfaces_with_text(self):
        w32 = self._fake_dialog_w32(
            [(50, "TORA", ["Run-time error '482': printer error"], True)])
        err = ts._scan_hidden_dialog_errors(w32, 999)
        self.assertIsNotNone(err)
        self.assertIn("482", err)

    def test_open_dialog_is_ignored(self):
        w32 = self._fake_dialog_w32(
            [(50, "Open", ["File name:"], False)])
        self.assertIsNone(ts._scan_hidden_dialog_errors(w32, 999))

    def test_no_dialog_is_none(self):
        w32 = self._fake_dialog_w32([])
        self.assertIsNone(ts._scan_hidden_dialog_errors(w32, 999))

    def test_watchdog_check_raises_on_persistent_error(self):
        wd = ts._HiddenDialogWatchdog(None, 999)
        self.assertFalse(wd.start())  # no win32 on Linux
        wd.error = "TORA: Run-time error '482'"
        with self.assertRaises(ts._SilentFail):
            wd.check()
        wd.error = None
        wd.check()  # no error -> no raise


# ---------------------------------------------------------------- H11
class TestFreshProcessPerSolve(unittest.TestCase):
    def test_close_proc_terminates_and_clears(self):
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
        self.assertIs(drv._close_report, report)

    def test_timings_dict_present(self):
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        self.assertEqual(drv._timings, {})
        self.assertIsNone(drv._winevent)


class TestWorkerResultMakedirs(unittest.TestCase):
    def test_worker_writes_result_into_missing_workdir(self):
        # P3 (diag run 46943367814): the probe never pre-created
        # the per-solve workdir, so the worker crashed with
        # FileNotFoundError writing silent-worker-result.json and
        # the launcher could only say "worker exited with no
        # result file". The worker must create the result's parent
        # dir itself. On Linux the solve fails (no TORA) — the
        # point is the error payload still lands in the file.
        import json
        base = tempfile.mkdtemp()
        missing_wd = os.path.join(base, "does", "not", "exist")
        result = os.path.join(missing_wd, "silent-worker-result.json")
        prob = os.path.join(HERE, "test-template.txt")
        rc = ts._worker_main([
            "--problem", prob, "--module", "Linear Programming",
            "--solve-mode", "lp", "--result", result,
            "--workdir", missing_wd,
            "--tora-path", os.path.join(base, "no-tora.exe")])
        self.assertEqual(rc, 0)
        with open(result, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)


# ---------------------------------------------------------------- P3: B1/B3
class TestOption2NavigationVerify(unittest.TestCase):
    """P3 B1: a successful Option2 click DESTROYS the button (the
    click navigates — diag run 46944869098 follow-up: pick,
    siblings, form title and form rect ALL gone after one posted
    BM_CLICK). The verification must accept the navigation, not
    poll the dead button for BST_CHECKED forever."""

    def _driver_with_fake_win32(self, is_window_after_click):
        import threading

        # Plain closure attributes (not bound methods): the
        # bridge assigns .argtypes/.restype on SendMessageW and
        # IsWindow, which a bound method would reject.
        class FakeUser32:
            def __init__(self):
                self.clicked = False
                self.clicks = 0
                state = {"clicked": False}

                def post(hwnd, msg, wp, lp):
                    state["clicked"] = True
                    self.clicked = True
                    self.clicks += 1
                    return True

                def send(hwnd, msg, wp, lp):
                    return 0  # BM_GETCHECK: unchecked

                def iswindow(hwnd):
                    return not (state["clicked"]
                                and is_window_after_click is False)

                self.IsWindowEnabled = lambda hwnd: True
                self.PostMessageW = post
                self.SendMessageW = send
                self.IsWindow = iswindow

        fake = FakeUser32()
        w32 = {"user32": fake, "RECT": object}
        drv = ts.SilentToraDriver(workdir=tempfile.mkdtemp())
        drv._w32ctx = lambda: w32
        drv._check_hidden_dialogs = lambda: None
        drv._log = lambda *a: None

        class FakeProc:
            def poll(self):
                return None  # TORA alive

        drv.proc = FakeProc()
        drv._find_form = lambda timeout=2.0: 999  # new form
        orig_desc = ts._descendants_raw
        orig_rect = ts._w32_rect
        ts._descendants_raw = lambda w, h: [(200,
                                              "ThunderRT6OptionButton",
                                              "Option2")]
        ts._w32_rect = lambda u, r, h: ([0, 0, 1000, 700] if h == 100
                                        else [0, 262, 17, 279])
        self.addCleanup(lambda: setattr(ts, "_descendants_raw",
                                       orig_desc))
        self.addCleanup(lambda: setattr(ts, "_w32_rect", orig_rect))
        return drv, fake

    def test_navigating_click_passes(self):
        drv, fake = self._driver_with_fake_win32(
            is_window_after_click=False)
        got = drv._wait_option2_ready(100, timeout=5.0)
        self.assertEqual(got, 200)
        self.assertEqual(fake.clicks, 1)

    def test_click_that_leaves_button_alive_unchecked_fails(self):
        # Button stays alive and unchecked for the whole 5 s
        # check window: the click genuinely missed.
        drv, fake = self._driver_with_fake_win32(
            is_window_after_click=True)
        with self.assertRaises(ts._SilentFail) as cm:
            drv._wait_option2_ready(100, timeout=5.0)
        self.assertIn("never read BST_CHECKED", str(cm.exception))


class TestWinEventDrainOnStop(unittest.TestCase):
    """P3 B3: WinEvents posted just before stop() must be in
    stop()'s summary. Without a drain, the pump exits with the
    backlog still queued and the report sees 0 steals (diag run
    46944869098 follow-up: 9 events in a burst AFTER stop())."""

    def test_stop_drains_queued_event(self):
        import threading

        det = ts.WinEventStealDetector(None, pids={999})

        class FakeUser32:
            def __init__(self):
                self.drained = False

            def SetWinEventHook(self, *a):
                return 4242

            def PeekMessageW(self, *a):
                # No message while pumping; one queued message
                # appears once stop() has been requested — the
                # drain (and only the drain) delivers it.
                if det._stop.is_set() and not self.drained:
                    self.drained = True
                    return 1
                return 0

            def TranslateMessage(self, *a):
                return True

            def DispatchMessageW(self, *a):
                det.record_event(
                    {"t": 1.0, "event": ts.EVENT_SYSTEM_FOREGROUND,
                     "fg_hwnd": 200, "fg_pid": 999,
                     "fg_class": "ThunderRT6FormDC"})
                return 0

            def UnhookWinEvent(self, hook):
                return True

        det._w32 = {"user32": FakeUser32()}
        self.assertTrue(det.start())
        summ = det.stop()
        self.assertEqual(summ["steal_count_winevent"], 1)
        self.assertEqual(summ["events"], 1)
