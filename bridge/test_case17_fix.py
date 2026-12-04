#!/usr/bin/env python3
"""Case-17 fix tests (Opus Q3 + v4 regressions).

Linux-runnable: every test here runs without Windows or tora.exe.
Windows proof (per-solve <20 s, case-9 concurrency, GUI retries)
comes from the GH probe battery — see the phase report. Run:
  python3 -m pytest test_case17_fix.py -q

Pre-fix / post-fix status (measured 2026-12-03: the new tests were
run against a scratch copy of the tree with every fix mechanically
reverted — /tmp/case17-prefix/revert.py — then against the fixed
tree. Pre-fix: 20 failed / 6 passed. Post-fix: 26 passed):
  - TestWarmupThread: FAILS pre-fix (NameError, event never set).
  - TestFlightWaitBounded: FAILS pre-fix (wait timeout 120, not 60).
  - TestSetupOutsideMutex: FAILS pre-fix (setup inside the lock).
  - TestSolveBudget / TestWritePartialAtomic: FAIL pre-fix
    (no SolveBudget / write_partial — AttributeError).
  - TestWorkerTimeout: FAILS pre-fix (no WORKER_TIMEOUT_S use).
  - TestSolveQueuingAssignments: FAILS pre-fix (solve_queuing has
    neither assignment).
  - TestCheckTransportDummyRow: 11b-implicit + 11a-implicit FAIL
    pre-fix; printed-dummy-row, balanced, and wrong-shortfall
    pass both ways (guards: the old checker only broke on the
    IMPLICIT dummy, which is exactly the 11b case).
  - TestTwelveC2Refusal: FAILS pre-fix (no helper — AttributeError).
  - TestWorkflowTimeouts: FAILS pre-fix (180, no 95, no -u).
  - TestPrintMutexFakeWin32: PASSES pre-fix too — it proves the
    mutex primitive itself releases correctly. The bug was never
    the mutex: the flight wait held it for ~122 s. The flight
    tests above are the ones that catch the regression.
"""
import ast
import ctypes
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import probe_p1_12_queuing as p12  # noqa: E402
import probe_p1_17_endurance as p17  # noqa: E402
import tora_driver as dmod  # noqa: E402
import tora_silent as ts  # noqa: E402


def _load_source(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- root cause
class TestWarmupThread(unittest.TestCase):
    """v4 root cause: _background_warmup read bare
    `warm_ui_automation` (no module global; __init__ never stored
    it) -> NameError -> daemon thread died -> flight event never
    set -> every _setup_file_printer() waited out the full flight
    timeout (120 s) -> print step ~122 s on EVERY solve."""

    def _run_warmup(self, warm):
        tmp = tempfile.mkdtemp()
        drv = dmod.ToraDriver(tora_path=None, workdir=tmp,
                              log=lambda *a: None,
                              warm_ui_automation=warm)
        self.assertIs(drv.warm_ui_automation, warm,
                      "__init__ must store the flag")
        # Run the thread body directly (Linux never starts the
        # thread: is_windows() is False). On Linux the PowerShell
        # setup raises FileNotFoundError — _background_warmup must
        # catch it, record ok=False, AND set the event.
        done = threading.Event()
        box = {}

        def _run():
            try:
                drv._background_warmup()
            except Exception as e:  # noqa: BLE001
                box["error"] = e
            finally:
                done.set()

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        self.assertTrue(done.wait(timeout=15),
                        "_background_warmup hung")
        self.assertNotIn("error", box,
                         f"_background_warmup raised: {box.get('error')!r}")
        flight = dmod._PRINTER_SETUP_FLIGHTS.get(
            (drv.printer_name, os.path.join(tmp, "tora-out.txt")))
        self.assertIsNotNone(flight, "no flight recorded")
        self.assertTrue(flight["event"].is_set(),
                        "flight event never set — every later setup "
                        "would wait out the full flight timeout")
        self.assertIs(flight["ok"], False, "Linux setup must fail")
        return drv

    # Both warmup tests assert that the printer setup FAILS ("Linux
    # setup must fail": PowerShell does not exist there). On Windows
    # the setup succeeds, and it creates a real printer and changes
    # the default printer, so they only make sense on Linux.
    _LINUX_ONLY = unittest.skipUnless(
        sys.platform.startswith("linux"),
        "asserts a failing printer setup (Linux); on Windows the "
        "setup succeeds and touches the real printers")

    @_LINUX_ONLY
    def test_warmup_skip_sets_event(self):
        # e3 launcher path: warm_ui_automation=False.
        self._run_warmup(False)

    @_LINUX_ONLY
    def test_warmup_warm_sets_event(self):
        # e3-worker path: warm_ui_automation=True (pywinauto is not
        # installed here; the import failure is caught).
        self._run_warmup(True)


class _FakeEvent:
    """threading.Event stand-in that records the wait timeout."""

    def __init__(self):
        self.waits = []
        self._ev = threading.Event()

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self._ev.wait(timeout=0)

    def is_set(self):
        return self._ev.is_set()

    def set(self):
        self._ev.set()


class TestFlightWaitBounded(unittest.TestCase):
    """The flight wait itself must be bounded well under the 90 s
    per-solve timeout — and the fallback must run promptly when
    the wait expires."""

    def test_flight_wait_timeout_is_60_not_120(self):
        tmp = tempfile.mkdtemp()
        drv = dmod.ToraDriver(tora_path=None, workdir=tmp,
                              log=lambda *a: None,
                              warm_ui_automation=False)
        fake = _FakeEvent()
        key = (drv.printer_name, os.path.join(tmp, "tora-out.txt"))
        dmod._PRINTER_SETUP_FLIGHTS[key] = {"event": fake, "ok": None,
                                            "detail": ""}
        try:
            t0 = time.monotonic()
            with self.assertRaises(FileNotFoundError):
                # No PowerShell on Linux: the sync fallback raises
                # promptly instead of hanging.
                drv._setup_file_printer()
            dt = time.monotonic() - t0
        finally:
            dmod._PRINTER_SETUP_FLIGHTS.pop(key, None)
            dmod._PRINTER_READY_CACHE.pop(key, None)
        self.assertEqual(fake.waits, [60],
                         f"flight wait timeout must be 60 s, got "
                         f"{fake.waits} (v4 used 120 s)")
        self.assertLess(dt, 5.0, "setup fallback must return promptly")


class TestSetupOutsideMutex(unittest.TestCase):
    """Printer setup must run BEFORE the cross-process print mutex,
    which covers only click -> poll -> read. In v4 the setup sat
    inside the mutex, so every solve held it ~122 s and any
    concurrent solve timed out on it after 120 s (case 9)."""

    def test_setup_not_inside_print_lock(self):
        tree = ast.parse(_load_source("tora_silent.py"))
        blind = next(n for n in ast.walk(tree)
                     if isinstance(n, ast.FunctionDef)
                     and n.name == "_blind_flow")
        locks = [n for n in ast.walk(blind)
                 if isinstance(n, ast.With)
                 and any(isinstance(it.context_expr, ast.Call)
                         and isinstance(it.context_expr.func, ast.Name)
                         and it.context_expr.func.id == "_print_lock"
                         for it in n.items)]
        self.assertEqual(len(locks), 1, "exactly one _print_lock use")
        inside = [n for n in ast.walk(locks[0])
                  if isinstance(n, ast.Call)
                  and isinstance(n.func, ast.Attribute)
                  and n.func.attr == "_setup_file_printer"]
        self.assertEqual(inside, [],
                         "_setup_file_printer must not run inside "
                         "with _print_lock()")
        # The print step clock still covers setup: _begin_step
        # ("print") precedes the with.
        src_lines = _load_source("tora_silent.py").splitlines()
        begin_line = next(
            i for i, ln in enumerate(src_lines)
            if '_begin_step("print")' in ln)
        with_line = next(
            i for i, ln in enumerate(src_lines)
            if "with _print_lock():" in ln)
        self.assertLess(begin_line, with_line)


# ---------------------------------------------------------------- fake win32
# Plain module-level functions (not bound methods): _print_lock sets
# .argtypes/.restype attributes on them, and bound method objects
# reject attribute assignment.
_FAKE_MUTEX_LOCKS = {}
_FAKE_MUTEX_GUARD = threading.Lock()


def _fake_CreateMutexW(_sec, _own, name):
    with _FAKE_MUTEX_GUARD:
        _FAKE_MUTEX_LOCKS.setdefault(name, threading.Lock())
    return name


def _fake_WaitForSingleObject(handle, ms):
    with _FAKE_MUTEX_GUARD:
        lock = _FAKE_MUTEX_LOCKS.setdefault(handle, threading.Lock())
    ok = lock.acquire(timeout=ms / 1000.0)
    return 0x0 if ok else 0x102  # WAIT_OBJECT_0 / WAIT_TIMEOUT (258)


def _fake_ReleaseMutex(handle):
    with _FAKE_MUTEX_GUARD:
        lock = _FAKE_MUTEX_LOCKS[handle]
    lock.release()
    return True


def _fake_CloseHandle(_handle):
    return True


class TestPrintMutexFakeWin32(unittest.TestCase):
    """The mutex primitive itself must release: two simulated
    solves acquire in turn with no wait, and a contending acquire
    fails fast (not after ~120 s). Passes pre-fix too — the bug
    was the flight wait holding the mutex, not the mutex."""

    def setUp(self):
        self._old_is_windows = dmod.is_windows
        dmod.is_windows = lambda: True
        _FAKE_MUTEX_LOCKS.clear()
        import types
        self._fake_windll = types.SimpleNamespace()
        self._fake_windll.kernel32 = types.SimpleNamespace(
            CreateMutexW=_fake_CreateMutexW,
            WaitForSingleObject=_fake_WaitForSingleObject,
            ReleaseMutex=_fake_ReleaseMutex,
            CloseHandle=_fake_CloseHandle)
        self._had_windll = hasattr(ctypes, "windll")
        self._old_windll = getattr(ctypes, "windll", None)
        ctypes.windll = self._fake_windll

    def tearDown(self):
        dmod.is_windows = self._old_is_windows
        if self._had_windll:
            ctypes.windll = self._old_windll
        else:
            delattr(ctypes, "windll")

    def test_second_acquire_returns_immediately(self):
        with dmod._print_lock():
            pass  # solve 1: acquire + release
        t0 = time.monotonic()
        with dmod._print_lock():
            pass  # solve 2: must not wait
        self.assertLess(time.monotonic() - t0, 1.0,
                        "second mutex acquire must return immediately")

    def test_contended_acquire_fails_fast(self):
        with dmod._print_lock():
            t0 = time.monotonic()
            with self.assertRaises(RuntimeError) as cm:
                with dmod._print_lock(timeout_s=0.2):
                    pass
            dt = time.monotonic() - t0
        self.assertIn("258", str(cm.exception))
        self.assertLess(dt, 5.0, "contended acquire must fail fast")


# ---------------------------------------------------------------- Opus Q3
class TestWorkerTimeout(unittest.TestCase):
    def test_worker_timeout_is_90(self):
        self.assertEqual(ts.WORKER_TIMEOUT_S, 90.0)
        src = _load_source("tora_silent.py")
        self.assertIn("deadline = time.monotonic() + WORKER_TIMEOUT_S",
                      src)
        self.assertIn("worker timed out ({WORKER_TIMEOUT_S:.0f} s)",
                      src)


class _FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class TestSolveBudget(unittest.TestCase):
    def test_global_budget_75_min(self):
        clock = _FakeClock()
        b = p17.SolveBudget(clock=clock)
        self.assertTrue(b.can_start_solve())
        clock.now = 75 * 60 - 1
        self.assertTrue(b.can_start_solve())
        clock.now = 75 * 60
        self.assertFalse(b.can_start_solve())

    def test_three_consecutive_timeouts_abort(self):
        b = p17.SolveBudget(clock=_FakeClock())
        ok = {"tag": "x", "blind_error": None, "error": None,
              "passed": True}
        timeout = {"tag": "x",
                   "blind_error": "worker timed out (90 s)",
                   "error": None, "passed": False}
        self.assertFalse(b.note_result(ok))
        self.assertFalse(b.note_result(timeout))
        self.assertFalse(b.note_result(timeout))
        self.assertTrue(b.note_result(timeout))
        self.assertFalse(b.can_start_solve())

    def test_non_timeout_resets_counter(self):
        b = p17.SolveBudget(clock=_FakeClock())
        timeout = {"tag": "x",
                   "blind_error": "worker timed out (90 s)"}
        ok = {"tag": "x", "blind_error": None}
        b.note_result(timeout)
        b.note_result(timeout)
        b.note_result(ok)
        self.assertFalse(b.note_result(timeout))
        self.assertEqual(b.consec_timeouts, 1)

    def test_kill_budget_15_min(self):
        clock = _FakeClock()
        b = p17.SolveBudget(clock=clock)
        b.start_kill_phase()
        clock.now = 15 * 60 - 1
        self.assertFalse(b.kill_deadline_exceeded())
        clock.now = 15 * 60
        self.assertTrue(b.kill_deadline_exceeded())

    def test_is_timeout_record(self):
        self.assertTrue(p17.is_timeout_record(
            {"blind_error": "e3: worker timed out (90 s)"}))
        self.assertFalse(p17.is_timeout_record(
            {"blind_error": "solve-problem: no SOLVE Menu popup"}))
        self.assertFalse(p17.is_timeout_record({}))


class TestWritePartialAtomic(unittest.TestCase):
    def test_partial_written_atomically_per_solve(self):
        tmp = tempfile.mkdtemp()
        recs = [{"tag": "17-001-lp", "passed": True, "total_s": 17.1}]
        p17.write_partial(tmp, recs, [])
        dst = os.path.join(tmp, "RESULTS.partial.json")
        self.assertTrue(os.path.exists(dst))
        self.assertFalse(os.path.exists(dst + ".tmp"),
                         "tmp file must be replaced, not left behind")
        with open(dst, encoding="utf-8") as f:
            data = json.load(f)
        self.assertTrue(data["partial"])
        self.assertEqual(data["n_solves_done"], 1)
        self.assertEqual(data["records"], recs)


class TestKillTrialFixes(unittest.TestCase):
    """Opus Q3 kill-trial bugs: communicate(timeout=90) instead of
    stdout=PIPE + proc.wait(); taskkill /PID /T /F for the tree."""

    def test_communicate_and_tree_kill(self):
        src = _load_source("probe_p1_17_endurance.py")
        self.assertIn("proc.communicate(timeout=90)", src)
        self.assertIn('["taskkill", "/PID", str(proc.pid), "/T", "/F"]',
                      src)
        self.assertNotIn("proc.wait(timeout=90)", src)


# ---------------------------------------------------------------- regressions
class TestSolveQueuingAssignments(unittest.TestCase):
    """Fix-round-4 regression: solve_queuing referenced
    call_dir/printer without assigning them (NameError). All six
    solve_* tools must assign both before calling _solve()."""

    def test_all_six_tools_assign_call_dir_and_printer(self):
        tree = ast.parse(_load_source("tora_mcp_server.py"))
        tools = [n for n in tree.body
                 if isinstance(n, ast.FunctionDef)
                 and n.name.startswith("solve_")]
        self.assertEqual(len(tools), 6,
                         f"expected 6 solve_* tools, got "
                         f"{[t.name for t in tools]}")
        for fn in tools:
            assigns = [n for n in ast.walk(fn)
                       if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name)
                               and t.id in ("call_dir", "printer")
                               for t in n.targets)]
            names = {t.id for n in assigns for t in n.targets
                     if isinstance(t, ast.Name)}
            calls = [n for n in ast.walk(fn)
                     if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Name)
                     and n.func.id == "_solve"]
            self.assertTrue({"call_dir", "printer"} <= names,
                            f"{fn.name} must assign call_dir + printer")
            self.assertTrue(calls, f"{fn.name} must call _solve")
            self.assertLess(max(n.lineno for n in assigns),
                            min(n.lineno for n in calls),
                            f"{fn.name}: assignments must precede _solve")


class TestCheckTransportDummyRow(unittest.TestCase):
    """11b (demand>supply, z=35 correct): TORA prints NO dummy-row
    allocations, so the probe checker must accept received < demand
    with shortfall == imbalance, like the driver validator."""

    COSTS = [[2.0, 4.0], [3.0, 1.0]]

    def test_11b_implicit_dummy_row_passes(self):
        # S1->D1=10 @2, S2->D2=15 @1; z=20+15=35. Received D1=10
        # (<20), D2=15 (<30); shortfall 25 == imbalance.
        allocs = [{"source": "S1", "dest": "D1", "amount": 10.0,
                   "coeff": 2.0},
                  {"source": "S2", "dest": "D2", "amount": 15.0,
                   "coeff": 1.0}]
        errs = C.check_transport_allocs(
            allocs, self.COSTS, [10.0, 15.0], [20.0, 30.0], 35.0)
        self.assertEqual(errs, [], f"11b must pass: {errs}")

    def test_11b_printed_dummy_row_also_passes(self):
        allocs = [{"source": "S1", "dest": "D1", "amount": 10.0,
                   "coeff": 2.0},
                  {"source": "S2", "dest": "D2", "amount": 15.0,
                   "coeff": 1.0},
                  {"source": "DummyS", "dest": "D1", "amount": 10.0,
                   "coeff": 0.0},
                  {"source": "DummyS", "dest": "D2", "amount": 15.0,
                   "coeff": 0.0}]
        errs = C.check_transport_allocs(
            allocs, self.COSTS, [10.0, 15.0], [20.0, 30.0], 35.0)
        self.assertEqual(errs, [], f"printed dummy row must pass: {errs}")

    def test_11a_dummy_column_still_passes(self):
        # 11a printed DummyD legs (v4 passed); implicit also passes.
        allocs = [{"source": "S1", "dest": "D1", "amount": 10.0,
                   "coeff": 2.0},
                  {"source": "S2", "dest": "D2", "amount": 15.0,
                   "coeff": 1.0},
                  {"source": "S1", "dest": "DummyD", "amount": 20.0,
                   "coeff": 0.0},
                  {"source": "S2", "dest": "DummyD", "amount": 5.0,
                   "coeff": 0.0}]
        errs = C.check_transport_allocs(
            allocs, self.COSTS, [30.0, 20.0], [10.0, 15.0], 35.0)
        self.assertEqual(errs, [], f"11a must pass: {errs}")
        errs = C.check_transport_allocs(
            allocs[:2], self.COSTS, [30.0, 20.0], [10.0, 15.0], 35.0)
        self.assertEqual(errs, [], f"11a implicit dummy must pass: {errs}")

    def test_11c_balanced_still_exact(self):
        allocs = [{"source": "S1", "dest": "D1", "amount": 10.0,
                   "coeff": 2.0},
                  {"source": "S2", "dest": "D2", "amount": 20.0,
                   "coeff": 1.0}]
        errs = C.check_transport_allocs(
            allocs, self.COSTS, [10.0, 20.0], [10.0, 20.0], 40.0)
        self.assertEqual(errs, [], f"11c must pass: {errs}")

    def test_wrong_shortfall_still_fails(self):
        # D1 short by 15 (received 5), D2 short by 15: total
        # shortfall 30 != imbalance 25 — a genuinely wrong answer.
        allocs = [{"source": "S1", "dest": "D1", "amount": 5.0,
                   "coeff": 2.0},
                  {"source": "S2", "dest": "D2", "amount": 15.0,
                   "coeff": 1.0}]
        errs = C.check_transport_allocs(
            allocs, self.COSTS, [10.0, 15.0], [20.0, 30.0], 25.0)
        self.assertTrue(errs, "wrong shortfall must still fail")


class TestTwelveC2Refusal(unittest.TestCase):
    """12c2 must pass only on a TORA-side refusal, never on a
    bridge GUI error (v4 passed on 'no SOLVE Menu popup')."""

    def test_gui_error_is_not_a_refusal(self):
        rec = {"blind_error": "solve-problem: no SOLVE Menu popup",
               "step_timeline": [{"step": "solve-problem", "t0": 1,
                                  "t1": 2}]}
        self.assertFalse(p12._is_tora_side_refusal(rec))

    def test_hidden_dialog_is_a_refusal(self):
        rec = {"blind_error": "hidden-dialog: TORA showed an error "
               "dialog on the hidden desktop: System limit ...",
               "step_timeline": [{"step": "grid", "t0": 1, "t1": 2}]}
        self.assertTrue(p12._is_tora_side_refusal(rec))

    def test_validation_error_is_a_refusal(self):
        rec = {"blind_error": "queuing validation failed: ...",
               "step_timeline": [{"step": "parse-validate", "t0": 1,
                                  "t1": 2}]}
        self.assertTrue(p12._is_tora_side_refusal(rec))

    def test_reaching_parse_validate_is_a_refusal(self):
        rec = {"blind_error": "some late error",
               "step_timeline": [{"step": "parse-validate", "t0": 1,
                                  "t1": 2}]}
        self.assertTrue(p12._is_tora_side_refusal(rec))


class TestWorkflowTimeouts(unittest.TestCase):
    """Opus Q3 workflow: job 110, step 7 timeout 95 + python -u,
    step 8 if: always(), partial in the upload paths."""

    def test_workflow(self):
        path = os.path.join(HERE, "..", "gh-proof", ".github",
                            "workflows", "tora-p1-17-probe.yml")
        # The workflow lives in the private proof repo; a clean
        # public clone has no .github/ -- skip (with reason)
        # instead of failing. Still runs where the file exists.
        if not os.path.isfile(path):
            raise unittest.SkipTest(
                "workflow fixture absent (gh-proof/.github/workflows, "
                "private repo only)")
        with open(path, encoding="utf-8") as f:
            yml = f.read()
        self.assertIn("timeout-minutes: 110", yml)
        self.assertNotIn("timeout-minutes: 180", yml)
        self.assertIn("timeout-minutes: 95", yml)
        self.assertIn("python -u bridge\\probe_p1_17_endurance.py", yml)
        self.assertIn("if: always()", yml)
        self.assertIn("RESULTS.partial.json", yml)


class TestProbeLogFlush(unittest.TestCase):
    """Opus Q3: C.log must flush so the live Actions log is
    readable (already true; guard against regression)."""

    def test_log_flushes(self):
        import inspect
        self.assertIn("flush=True", inspect.getsource(C.log))


class _RecordingThread:
    """threading.Thread stand-in: records targets, never runs them."""
    started = []

    def __init__(self, target=None, name=None, daemon=None, **kw):
        self._target, self.name = target, name

    def start(self):
        _RecordingThread.started.append(self.name)


class TestE3LauncherNoPrinterWarmup(unittest.TestCase):
    """Opus B: the E3 launcher must not run a printer warm-up of its
    own. Its worker prints, and the visible fallback uses its own
    workdir, so a launcher warm-up only raced the worker's setup for
    the same (printer, txt path)."""

    def _threads_for(self, strategy):
        _RecordingThread.started = []
        tmp = tempfile.mkdtemp()
        with mock.patch.object(dmod, "is_windows", return_value=True), \
                mock.patch.object(dmod.threading, "Thread",
                                  _RecordingThread):
            drv = ts.SilentToraDriver(tora_path=None, workdir=tmp,
                                      strategy=strategy)
        key = (drv.driver.printer_name, os.path.join(tmp, "tora-out.txt"))
        flight = dmod._PRINTER_SETUP_FLIGHTS.pop(key, None)
        return list(_RecordingThread.started), flight, drv

    def test_e3_launcher_starts_no_warmup(self):
        started, flight, drv = self._threads_for("e3")
        self.assertNotIn("tora-warmup", started)
        self.assertIsNone(flight, "E3 launcher must register no flight")
        self.assertFalse(drv.driver.warm_printer)

    def test_e2_and_worker_still_warm_up(self):
        for strategy in ("e2", "e3-worker"):
            started, flight, drv = self._threads_for(strategy)
            self.assertIn("tora-warmup", started, strategy)
            self.assertIsNotNone(flight, strategy)
            self.assertTrue(drv.driver.warm_printer, strategy)


class TestNoFlightRunsSetupNow(unittest.TestCase):
    """B1: with no warm-up flight for the key, _setup_file_printer runs
    the setup at once. It used to create an event nobody would set and
    wait 60 s on it (every visible fallback paid that)."""

    def test_no_flight_calls_sync_without_waiting(self):
        tmp = tempfile.mkdtemp()
        drv = dmod.ToraDriver(tora_path=None, workdir=tmp,
                              log=lambda *a: None,
                              warm_ui_automation=False,
                              warm_printer=False)
        key = (drv.printer_name, os.path.join(tmp, "tora-out.txt"))
        dmod._PRINTER_SETUP_FLIGHTS.pop(key, None)
        dmod._PRINTER_READY_CACHE.pop(key, None)
        calls = []
        with mock.patch.object(drv, "_setup_file_printer_sync",
                               side_effect=lambda **kw: calls.append(kw)
                               or "x"), \
                mock.patch.object(dmod.threading.Event, "wait",
                                  side_effect=AssertionError(
                                      "must not wait")):
            t0 = time.monotonic()
            self.assertEqual(drv._setup_file_printer(), "x")
            dt = time.monotonic() - t0
        self.assertEqual(calls, [{}], "sync must run once, foreground")
        self.assertNotIn(key, dmod._PRINTER_SETUP_FLIGHTS,
                         "no orphan flight may be registered")
        self.assertLess(dt, 1.0)


class _FakeSetupProc:
    def __init__(self):
        self.pid = 777
        self.killed = False

    def poll(self):
        return 0 if self.killed else None

    def kill(self):
        self.killed = True


class TestCancelPrinterSetup(unittest.TestCase):
    """B2: a setup still running when the solve ends is killed, and a
    warm-up that has not started PowerShell yet never starts it."""

    def _driver(self):
        return dmod.ToraDriver(tora_path=None,
                               workdir=tempfile.mkdtemp(),
                               log=lambda *a: None,
                               warm_ui_automation=False,
                               warm_printer=False)

    def test_cancel_kills_in_flight_setup(self):
        drv = self._driver()
        proc = _FakeSetupProc()
        drv._setup_proc = proc
        drv.cancel_printer_setup()
        self.assertTrue(proc.killed)
        self.assertTrue(drv._setup_cancelled)

    def test_cancel_never_raises(self):
        drv = self._driver()
        drv._setup_proc = mock.Mock(poll=mock.Mock(return_value=None),
                                    kill=mock.Mock(side_effect=OSError))
        drv.cancel_printer_setup()  # must not raise

    def test_warmup_after_cancel_spawns_no_powershell(self):
        drv = self._driver()
        drv.cancel_printer_setup()
        with mock.patch.object(dmod.subprocess, "Popen",
                               side_effect=AssertionError(
                                   "PowerShell must not start")):
            with self.assertRaises(dmod.ToraGuiStepError):
                drv._setup_file_printer_sync(from_warmup=True)

    def test_foreground_setup_not_blocked_by_cancel(self):
        drv = self._driver()
        drv.cancel_printer_setup()
        spawned = []

        def _fake_popen(cmd, **kw):
            spawned.append(cmd)
            raise FileNotFoundError("no powershell in this test")

        with mock.patch.object(dmod.subprocess, "Popen", _fake_popen):
            with self.assertRaises(FileNotFoundError):
                drv._setup_file_printer_sync()
        self.assertEqual(len(spawned), 1, "foreground setup must run")

    def test_restore_calls_cancel_first(self):
        drv = self._driver()
        order = []
        with mock.patch.object(drv, "cancel_printer_setup",
                               side_effect=lambda: order.append("cancel")), \
                mock.patch.object(dmod, "is_windows",
                                  side_effect=lambda: order.append(
                                      "is_windows") or False):
            drv.restore_default_printer()
        self.assertEqual(order[0], "cancel")

    def test_restore_cancels_even_when_restore_disabled(self):
        drv = self._driver()
        called = []
        with mock.patch.dict(os.environ,
                             {"TORA_RESTORE_DEFAULT_PRINTER": "0"}), \
                mock.patch.object(dmod, "is_windows", return_value=True), \
                mock.patch.object(drv, "cancel_printer_setup",
                                  side_effect=lambda: called.append(1)):
            drv.restore_default_printer()
        self.assertEqual(called, [1])


if __name__ == "__main__":
    unittest.main()
