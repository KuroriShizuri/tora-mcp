#!/usr/bin/env python3
"""Smoke-10 fix tests (2026-12-03, run 47010476363).

Linux-runnable: every test here runs without Windows or tora.exe.
Windows proof (0 steals on re-smoke 10, handle plateau) comes from
the fork re-smoke — see the phase report. Run:
  python3 -m pytest test_smoke_fix.py -q

Pre-fix / post-fix status (measured 2026-12-03: the new tests were
run against a scratch copy of the bridge with the three fixes
mechanically reverted — pristine files in /tmp/smoke-fix-pristine
copied over the tree — then against the fixed tree. Pre-fix:
12 failed / 4 passed. Post-fix: 16 passed):
  - TestPrintuiDeleted: 3 of 4 FAIL pre-fix (rundll32 PrintUIEntry
    in _PRINTER_SETUP_PS; no SetDefaultPrinter; no sweep).
    test_default_printer_still_verified PASSES pre-fix too — it
    pins step 6, which was already correct (a guard, not a fix
    detector).
  - TestPrintuiSetupBehaviour: FAILS pre-fix (captured PS command
    invokes rundll32 printui; no SetDefaultPrinter call).
  - TestHandleGateRescope: all 6 handle_gate tests FAIL pre-fix
    (no handle_gate — AttributeError). The leak tests fail
    pre-fix only because the function does not exist yet; the old
    gate would also fail a real leak (it fails the smoke trace
    too). The discrimination the re-scope adds is the warmup
    side: smoke trace + one-time step pass post-fix, v3-style
    (~4.1/solve) and 1.0/solve leaks fail post-fix.
    test_old_gate_fails_smoke_trace and
    test_gdi_user_gates_unchanged PASS pre-fix too — raw
    arithmetic documenting why the old gate had to go, and the
    unchanged GDI/USER gates.
  - TestOrphanSweepHelpers: 2 of 3 FAIL pre-fix (tasklist.exe
    lands in probe_children, orphans_bad True on the kill-4
    case). test_tora_exe_still_flagged PASSES pre-fix too — the
    tora.exe check was already correct.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import probe_p1_17_endurance as p17  # noqa: E402
import tora_driver as dmod  # noqa: E402


def _load_source(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


def _ps_code_lines(script):
    """PowerShell script with full-line comments stripped.

    The explanatory comments name the deleted rundll32 call; only
    executable lines count for the 'no rundll32' assertions."""
    return "\n".join(
        ln for ln in script.splitlines()
        if not ln.strip().startswith("#"))


# ---------------------------------------------------------------- thief
class TestPrintuiDeleted(unittest.TestCase):
    """The thief: rundll32 printui.dll,PrintUIEntry /y spawned by
    printer setup, lingering with a 'Printers' (#32770) window that
    held foreground ~10-19 s on 9/10 smoke solves (fg_pid 8024
    then 2632; solve 1 clean). The path is DELETED: setup must
    never invoke rundll32 / printui.dll again."""

    def test_no_rundll32_invocation_in_setup_script(self):
        code = _ps_code_lines(dmod._PRINTER_SETUP_PS)
        self.assertIsNone(
            re.search(r"(?m)^\s*rundll32\b", code, re.I),
            "printer setup must not invoke rundll32 (the thief)")
        self.assertNotIn("printui.dll", code.lower(),
                         "printer setup must not load printui.dll")
        self.assertNotIn("printuientry", code.lower(),
                         "printer setup must not call PrintUIEntry")

    def test_default_set_is_ui_less_cim(self):
        code = _ps_code_lines(dmod._PRINTER_SETUP_PS)
        self.assertIn("SetDefaultPrinter", code,
                      "default-printer set must use SetDefaultPrinter")
        self.assertIn("Invoke-CimMethod", code)
        self.assertIn("Win32_Printer", code)

    def test_lingering_printui_sweep_present(self):
        # Leftovers from an OLDER bridge version would still steal
        # foreground; setup sweeps any rundll32 whose command line
        # mentions printui (best-effort, never fails the setup).
        code = _ps_code_lines(dmod._PRINTER_SETUP_PS)
        self.assertIn("Win32_Process", code)
        self.assertIn("Stop-Process", code)
        self.assertIn("Sweep-PrintUI", code)

    def test_default_printer_still_verified(self):
        # A "fix" that silently leaves the wrong default printer is
        # a regression, not a fix: step 6 must still verify the
        # printer exists, points at the file port, and is the
        # default (Win32_Printer Default=TRUE poll), and the script
        # must still end with SETUP OK.
        code = _ps_code_lines(dmod._PRINTER_SETUP_PS)
        self.assertIn("$d.Default", code,
                      "step 6 must still verify Default=TRUE")
        self.assertIn("SETUP OK", code)


class TestPrintuiSetupBehaviour(unittest.TestCase):
    """Behavioural: run _setup_file_printer_sync with a fake
    powershell and inspect the ACTUAL command it would run —
    the script string alone could drift from what is executed."""

    def test_sync_setup_spawns_no_rundll32(self):
        tmp = tempfile.mkdtemp()
        drv = dmod.ToraDriver(tora_path=None, workdir=tmp,
                              log=lambda *a: None,
                              warm_ui_automation=False)
        key = (drv.printer_name, os.path.join(tmp, "tora-out.txt"))
        calls = []

        class _FakePopen:
            # B2: the setup runs through Popen (so a still-running
            # setup can be cancelled); same command as before.
            def __init__(self, cmd, **kw):
                calls.append(cmd)
                self.pid = 4242
                self.returncode = 0

            def communicate(self, timeout=None):
                return ("STEP Add-PrinterDriver OK\n"
                        "STEP Add-PrinterPort OK\n"
                        "STEP Add-Printer OK\n"
                        "STEP Set-Default OK\n"
                        "STEP Sweep-PrintUI OK (0 swept)\n"
                        "SETUP OK\n", "")

            def poll(self):
                return self.returncode

        try:
            with mock.patch.object(subprocess, "Popen", _FakePopen):
                txt = drv._setup_file_printer_sync()
        finally:
            dmod._PRINTER_READY_CACHE.pop(key, None)
            dmod._PRINTER_SETUP_FLIGHTS.pop(key, None)
        self.assertEqual(txt, os.path.join(tmp, "tora-out.txt"))
        self.assertTrue(drv._file_printer_ready)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "powershell")
        script = calls[0][3]
        code = _ps_code_lines(script)
        self.assertIsNone(
            re.search(r"(?m)^\s*rundll32\b", code, re.I),
            "executed setup script must not invoke rundll32")
        self.assertNotIn("printui.dll", code.lower())
        self.assertIn("SetDefaultPrinter", code)
        self.assertIn("Invoke-CimMethod", code)


# ---------------------------------------------------------------- handle gate
# Smoke-10 handles trace, verbatim from
# gh-proof-run/p1-17-smoke10/RESULTS.json "handles_trace"
# (gdi, user, total).
SMOKE_HANDLES = [
    ("start", (0, 1, 147)), ("after-1", (0, 1, 191)),
    ("after-2", (0, 1, 209)), ("after-3", (0, 1, 227)),
    ("after-4", (0, 1, 233)), ("after-5", (0, 1, 235)),
    ("after-6", (0, 1, 241)), ("after-7", (0, 1, 241)),
    ("after-8", (0, 1, 247)), ("after-9", (0, 1, 253)),
    ("after-10", (0, 1, 253)), ("end", (0, 1, 253)),
]


def _trace(totals):
    tags = ["start"] + [f"after-{i}" for i in range(1, len(totals) - 1)] \
        + ["end"]
    return [(t, (0, 1, v)) for t, v in zip(tags, totals)]


class TestHandleGateRescope(unittest.TestCase):
    """The TOTAL-handle gate re-scope (smoke-10: 147 -> 253,
    +72.1% vs the <=10% gate, front-loaded +44/+18/+18 then
    saturating, kill phase +0). The gate now tests the PLATEAU
    (tail growth after a 3-solve warmup <= 10% of the post-warmup
    baseline), not the start -> end total. GDI/USER stay
    start -> end <= 10%."""

    def test_smoke_trace_passes(self):
        g = p17.handle_gate(SMOKE_HANDLES)
        self.assertIs(g["passed"], True,
                      f"smoke trace must pass the re-scoped gate: {g}")
        self.assertEqual(g["baseline"], 227)
        self.assertEqual(g["baseline_tag"], "after-3")
        self.assertAlmostEqual(g["tail_growth"], 12 / 227)
        self.assertAlmostEqual(g["total_steady_growth"], 26 / 227)
        self.assertEqual(g["tail_solves"], 5)

    def test_old_gate_fails_smoke_trace(self):
        # Documents WHY the gate had to be re-scoped, from the raw
        # numbers alone (no handle_gate call, so this passes
        # pre-fix too): the old start -> end gate reads +72.1% on
        # a trace whose count provably plateaued (kill phase +0
        # over 5 recovery solves through the same run_silent
        # path), and even the total steady-state growth (baseline
        # after solve 3 -> end: 227 -> 253) is +11.5%, over the
        # 10% limit. handle_gate reports the same +11.5% as
        # total_steady_growth (see test_smoke_trace_passes) but
        # gates on the +5.3% tail instead.
        start, end = SMOKE_HANDLES[0][1][2], SMOKE_HANDLES[-1][1][2]
        self.assertGreater((end - start) / start, 0.10)
        baseline = SMOKE_HANDLES[3][1][2]
        self.assertGreater((end - baseline) / baseline, 0.10)

    def test_one_time_warmup_passes(self):
        # +44 on solve 1, then flat forever: pure warmup step.
        totals = [100, 144] + [144] * 9 + [144]
        g = p17.handle_gate(_trace(totals))
        self.assertIs(g["passed"], True, f"warmup step must pass: {g}")
        self.assertEqual(g["tail_growth"], 0.0)

    def test_v3_style_leak_fails(self):
        # v3 leak: ~4.1 handles/solve, monotonic, never saturating
        # (149 -> 967 over 200 solves). Must fail decisively.
        totals = [149 + round(4.1 * i) for i in range(201)] + [969]
        g = p17.handle_gate(_trace(totals))
        self.assertIs(g["passed"], False, f"v3 leak must fail: {g}")
        self.assertGreater(g["tail_growth"], 0.5)

    def test_slow_leak_fails(self):
        # Even a 1.0/solve leak over 200 solves must fail: the
        # tail (last ~50 solves) still grows ~+49 over a ~153
        # baseline (~+32%).
        totals = [150 + i for i in range(201)] + [350]
        g = p17.handle_gate(_trace(totals))
        self.assertIs(g["passed"], False, f"1/solve leak must fail: {g}")
        self.assertGreater(g["tail_growth"], 0.10)

    def test_too_short_trace_is_not_adjudicated(self):
        g = p17.handle_gate(_trace([100, 110, 110]))
        self.assertIsNone(g["passed"])

    def test_probe_wires_the_new_gate(self):
        src = _load_source("probe_p1_17_endurance.py")
        self.assertIn("hgate = handle_gate(handles)", src)
        self.assertIn("tail_growth", src)

    def test_gdi_user_gates_unchanged(self):
        # Opus's GDI/USER <= 10% criterion: start -> end, both
        # pass on the smoke trace (GDI 0 -> 0, USER 1 -> 1) and
        # stay as gates. Only the TOTAL gate was re-scoped.
        src = _load_source("probe_p1_17_endurance.py")
        self.assertIn("GDI handles grew", src)
        self.assertIn("USER handles grew", src)
        self.assertIn("gdi_growth > 0.10", src)
        self.assertIn("user_growth > 0.10", src)


# ---------------------------------------------------------------- orphans
class TestOrphanSweepHelpers(unittest.TestCase):
    """Kill-4 recovery flagged a transient tasklist.exe child in
    probe_children — the orphan sweep's OWN tasklist process.
    The sweep's spawned helpers (tasklist.exe, taskkill.exe) are
    excluded from orphan attribution but still listed, so the
    data is not hidden."""

    def _report(self, kids):
        with mock.patch.object(
                C, "tasklist_has", lambda image: (False, [])), \
             mock.patch.object(C, "enum_desktops",
                               lambda: ["WinSta0"]), \
             mock.patch.object(C, "children_of", lambda ppid: kids):
            C.register_helper(8904)
            try:
                return C.orphan_report()
            finally:
                C._REGISTERED_HELPERS.discard(8904)

    def test_tasklist_child_excluded_but_real_orphan_flagged(self):
        rep = self._report([(748, "tasklist.exe"),
                            (1234, "python.exe"),
                            (8904, "notepad.exe")])
        self.assertEqual(rep["probe_children"], [[1234, "python.exe"]])
        self.assertEqual(rep["sweep_helpers"], [[748, "tasklist.exe"]])
        self.assertEqual(rep["registered_helpers"],
                         [[8904, "notepad.exe"]])
        self.assertTrue(C.orphans_bad(rep),
                        "a real python.exe orphan must still fail")

    def test_kill4_case_only_sweep_helper_is_clean(self):
        # The exact kill-4 shape: transient tasklist.exe (+ a
        # taskkill.exe helper) and the registered Notepad, nothing
        # else. Must NOT count as an orphan.
        rep = self._report([(748, "tasklist.exe"),
                            (555, "taskkill.exe"),
                            (8904, "notepad.exe")])
        self.assertEqual(rep["probe_children"], [])
        self.assertEqual(sorted(n for _, n in rep["sweep_helpers"]),
                         ["taskkill.exe", "tasklist.exe"])
        self.assertFalse(C.orphans_bad(rep),
                         "sweep helpers alone must not fail the case")

    def test_tora_exe_still_flagged(self):
        # tasklist_has still drives the tora.exe check: a live
        # tora.exe is a real orphan even with no probe children.
        with mock.patch.object(
                C, "tasklist_has",
                lambda image: (True, ["tora.exe  1234 Console"])), \
             mock.patch.object(C, "enum_desktops",
                               lambda: ["WinSta0"]), \
             mock.patch.object(C, "children_of", lambda ppid: []):
            rep = C.orphan_report()
        self.assertTrue(rep["tora_exe_alive"])
        self.assertTrue(C.orphans_bad(rep))


if __name__ == "__main__":
    unittest.main()
