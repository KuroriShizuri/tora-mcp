#!/usr/bin/env python3
"""Case-17 fix round 2 tests (full-200 failures, run 47014417109).

Linux-runnable: every test here runs without Windows or tora.exe.
Windows proof (handle-type deltas, 0 orphans, gate at N=200) comes
from the GH probe battery — see the phase report. Run:
  python3 -m pytest test_case17_fix2.py -q

What these tests catch (all verified against the pre-fix tree by
inspection of the failing code paths):
  - TestRegistryEviction: the printer registries were uncapped
    module dicts keyed by the per-solve workdir, so every solve
    added one flight Event (a kernel handle) that was never
    released: +1 handle/solve of permanent leak in the long-lived
    launcher. _registry_put must cap both registries at
    _PRINTER_REGISTRY_MAX with FIFO eviction.
  - TestWorkerExitWait: _run_e3_worker returned as soon as the
    result file appeared, while the worker was still exiting, so
    the probe's orphan sweep caught the just-finished worker
    (4/200 solves flagged a transient python.exe child) and
    CloseDesktop ran while the worker was still attached to
    ToraHidden. The wait must exist with a bounded timeout.
  - TestDiagProbe: the handle-diagnosis probe must import on
    Linux and carry its measurement knobs (handle.exe download,
    per-type summary, GC snapshots, full dumps at release
    boundaries).
"""
from __future__ import annotations

import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_driver as td  # noqa: E402
import tora_silent as ts  # noqa: E402


class TestRegistryEviction:
    def test_cap_and_fifo(self):
        reg = {}
        for i in range(td._PRINTER_REGISTRY_MAX + 5):
            td._registry_put(reg, ("p", f"path-{i}"), i)
        assert len(reg) == td._PRINTER_REGISTRY_MAX
        # Oldest 5 evicted, newest kept, in insertion order.
        assert list(reg)[:1] == [("p", "path-5")]
        assert list(reg)[-1] == (
            "p", f"path-{td._PRINTER_REGISTRY_MAX + 4}")
        assert reg[("p", "path-5")] == 5

    def test_ready_cache_uses_same_cap(self):
        reg = {}
        for i in range(td._PRINTER_REGISTRY_MAX + 1):
            td._registry_put(reg, ("p", f"c-{i}"), True)
        assert len(reg) == td._PRINTER_REGISTRY_MAX
        assert ("p", "c-0") not in reg
        assert ("p", f"c-{td._PRINTER_REGISTRY_MAX}") in reg

    def test_no_unbounded_growth_simulation(self):
        # 200 solves, one fresh key each: the registry must stay
        # capped instead of holding 200 flight Events.
        reg = {}
        for i in range(200):
            td._registry_put(
                reg, ("ToraTextOut", f"work-{i}/tora-out.txt"),
                {"event": object(), "ok": True, "detail": ""})
        assert len(reg) == td._PRINTER_REGISTRY_MAX

    def test_update_existing_key_does_not_grow(self):
        reg = {}
        for i in range(td._PRINTER_REGISTRY_MAX):
            td._registry_put(reg, ("p", f"k-{i}"), i)
        td._registry_put(reg, ("p", "k-0"), 999)
        assert len(reg) == td._PRINTER_REGISTRY_MAX
        assert reg[("p", "k-0")] == 999


class TestWorkerExitWait:
    def test_constant_exists_and_bounded(self):
        w = ts.WORKER_EXIT_WAIT_S
        assert isinstance(w, (int, float)) and 0 < w <= ts.WORKER_TIMEOUT_S

    def test_run_e3_worker_waits_for_exit(self):
        import inspect
        src = inspect.getsource(ts.SilentToraDriver._run_e3_worker)
        assert "WORKER_EXIT_WAIT_S" in src
        assert "_process_exited(w32, hproc)" in src
        assert "worker did not exit within" in src
        # The wait happens BEFORE the result file is read, so the
        # orphan sweep can never see a half-dead worker.
        assert src.index("WORKER_EXIT_WAIT_S") < src.index(
            "_read_worker_result(result_path")
        # The exit wait is timed for the H11 step table.
        assert "worker_exit_wait_s" in src


class TestDiagProbe:
    def test_imports_and_knobs(self):
        mod = importlib.import_module("probe_p1_17_handle_diag")
        assert mod.HANDLE_URL.startswith("https://live.sysinternals.com/")
        assert mod.FULL_DUMP_SOLVES == {1, 14, 15, 16, 29, 30, 31}
        assert 0 < mod.WALL_BUDGET_S <= 3600
        assert callable(mod._handle_summary)
        assert callable(mod._gc_snapshot)
        assert callable(mod._fetch_handle_exe)

    def test_type_line_parser(self):
        mod = importlib.import_module("probe_p1_17_handle_diag")
        # _handle_summary with no binary returns Nones, never raises.
        assert mod._handle_summary(None, 1234) == (None, None, "")
        # The summary regex accepts "Event: 142" style lines.
        import re
        m = mod._TYPE_LINE.match("  Event          : 142")
        assert m and m.group(1).strip() == "Event"
        assert int(m.group(2)) == 142


# ---------------------------------------------------------------- fix round 3
# Diag run 47025013373 (HANDLE-DIAG.json): Desktop +39/40 solves
# (monotonic, never released) + Semaphore +88 net with GC-burst
# releases. The Desktop leak was the pump thread's OpenDesktopW
# handle: its CloseDesktop ran while the thread was still
# assigned to that desktop. The Semaphore sawtooth was the
# detector's ctypes callback cycle (detector -> _callback ->
# closure -> detector), freed only by cyclic GC.
import json as _json


class _FakeDetectorUser32:
    """Fake win32 for the winevent pump thread: records every
    desktop/handle call so the test can prove none is made."""

    def __init__(self):
        self.calls = []

    def GetThreadDesktop(self, tid):
        self.calls.append(("GetThreadDesktop", tid))
        return 0x1234

    def GetUserObjectInformationW(self, hdesk, index, buf, size, needed):
        self.calls.append(("GetUserObjectInformationW", hdesk, index))
        buf.value = "Default"
        return True

    def SetWinEventHook(self, *a):
        self.calls.append(("SetWinEventHook", a))
        return 0x9999

    def PeekMessageW(self, *a):
        return False

    def TranslateMessage(self, *a):
        return True

    def DispatchMessageW(self, *a):
        return 0

    def UnhookWinEvent(self, hook):
        self.calls.append(("UnhookWinEvent", hook))
        return True

    def OpenDesktopW(self, *a):
        self.calls.append(("OpenDesktopW", a))
        return 0x7777

    def SetThreadDesktop(self, h):
        self.calls.append(("SetThreadDesktop", h))
        return True

    def CloseDesktop(self, h):
        self.calls.append(("CloseDesktop", h))
        return True


class _FakeDetectorKernel32:
    def GetCurrentThreadId(self):
        return 4242


class _FakeDetectorW32(dict):
    def __init__(self):
        super().__init__()
        self["user32"] = _FakeDetectorUser32()
        self["kernel32"] = _FakeDetectorKernel32()


class TestPumpDesktopNoHandle:
    def test_pump_opens_no_desktop_handle(self):
        w32 = _FakeDetectorW32()
        det = ts.WinEventStealDetector(w32)
        assert det.start() is True
        det.stop()
        kinds = [c[0] for c in w32["user32"].calls]
        assert "OpenDesktopW" not in kinds
        assert "SetThreadDesktop" not in kinds
        assert "CloseDesktop" not in kinds
        # The binding is verified by NAME instead.
        assert det.desktop_verified is True
        assert det.desktop_ok is True
        assert det.desktop_detail == "thread desktop='Default'"

    def test_start_source_calls_no_desktop_bind(self):
        import inspect
        src = inspect.getsource(ts.WinEventStealDetector.start)
        assert "user32.OpenDesktopW(" not in src
        assert "user32.SetThreadDesktop(" not in src
        assert "_desktop_name(user32, h0)" in src

    def test_stop_clears_callback_and_thread(self):
        w32 = _FakeDetectorW32()
        det = ts.WinEventStealDetector(w32)
        assert det.start() is True
        assert det._callback is not None
        assert det._thread is not None
        det.stop()
        # Breaks the detector -> callback -> closure -> detector
        # cycle by refcount instead of waiting on cyclic GC.
        assert det._callback is None
        assert det._thread is None


class TestSamplerThreadCleared:
    def test_stop_clears_thread(self):
        s = ts.FocusSampler(None)
        s.start()
        assert s._thread is not None
        s.stop()
        assert s._thread is None


class TestAtomicResultWrite:
    def test_write_and_read_back(self, tmp_path):
        p = tmp_path / "silent-worker-result.json"
        ts._write_result_atomic(str(p), {"parsed": {"z": 21.0}})
        assert _json.loads(p.read_text()) == {"parsed": {"z": 21.0}}
        assert list(tmp_path.glob("*.tmp-*")) == []

    def test_overwrite_replaces(self, tmp_path):
        p = tmp_path / "silent-worker-result.json"
        p.write_text("stale")
        ts._write_result_atomic(str(p), {"parsed": {"z": 1.0}})
        assert _json.loads(p.read_text()) == {"parsed": {"z": 1.0}}


class TestRobustResultRead:
    def test_valid(self, tmp_path):
        p = tmp_path / "r.json"
        p.write_text('{"parsed": {"z": 21.0}}')
        assert ts._read_worker_result(str(p)) == {"parsed": {"z": 21.0}}

    def test_empty_file_is_structured_failure(self, tmp_path):
        p = tmp_path / "r.json"
        p.write_text("")
        try:
            ts._read_worker_result(str(p), tries=2, retry_s=0.001)
        except ts._SilentFail as e:
            assert "size=0" in str(e)
        else:
            raise AssertionError("empty result must raise _SilentFail")

    def test_partial_json_is_structured_failure(self, tmp_path):
        p = tmp_path / "r.json"
        p.write_text('{"parsed": ')
        try:
            ts._read_worker_result(str(p), tries=2, retry_s=0.001)
        except ts._SilentFail as e:
            assert "size=" in str(e) and "head=" in str(e)
        else:
            raise AssertionError("partial JSON must raise _SilentFail")

    def test_missing_file_is_structured_failure(self, tmp_path):
        try:
            ts._read_worker_result(str(tmp_path / "nope.json"),
                                   tries=2, retry_s=0.001)
        except ts._SilentFail as e:
            assert "size=None" in str(e)
        else:
            raise AssertionError("missing result must raise _SilentFail")

    def test_non_dict_json_is_structured_failure(self, tmp_path):
        p = tmp_path / "r.json"
        p.write_text("[1, 2]")
        try:
            ts._read_worker_result(str(p), tries=2, retry_s=0.001)
        except ts._SilentFail:
            pass
        else:
            raise AssertionError("non-dict JSON must raise _SilentFail")


class TestCloseDesktopRetry:
    def _flaky_w32(self, fails):
        class U:
            def __init__(self):
                self.calls = 0

            def CloseDesktop(self, h):
                self.calls += 1
                return self.calls > fails

        class K:
            def GetLastError(self):
                return 170

        return {"user32": U(), "kernel32": K()}

    def test_eventual_success(self):
        w32 = self._flaky_w32(fails=2)
        ok, attempts = ts.close_hidden_desktop(w32, 0x1234, retries=3)
        assert (ok, attempts) == (True, 3)

    def test_persistent_failure(self):
        w32 = self._flaky_w32(fails=99)
        ok, attempts = ts.close_hidden_desktop(w32, 0x1234, retries=2)
        assert (ok, attempts) == (False, 2)


class TestFix3Wiring:
    def test_run_e3_worker_uses_robust_read(self):
        import inspect
        src = inspect.getsource(ts.SilentToraDriver._run_e3_worker)
        assert "_read_worker_result(result_path" in src
        assert "self._desktop_close" in src

    def test_worker_main_writes_atomically(self):
        import inspect
        src = inspect.getsource(ts._worker_main)
        assert "_write_result_atomic(ns.result, payload)" in src
        assert "_write_result_atomic(result, {" in src

    def test_run_silent_carries_desktop_close(self):
        import inspect
        src = inspect.getsource(ts.SilentToraDriver.solve)
        assert '"desktop_close": self._desktop_close' in src

    def test_fill_silent_evidence_carries_desktop(self):
        import probe_p1_common as C
        rec = {}
        C._fill_silent_evidence(rec, {
            "winevent": {"desktop_ok": True,
                         "desktop_verified": True,
                         "desktop_detail": "thread desktop='Default'"},
            "desktop_close": {"hidden_ok": True,
                              "hidden_attempts": 1}})
        assert rec["desktop_ok"] is True
        assert rec["desktop_verified"] is True
        assert rec["desktop_detail"] == "thread desktop='Default'"
        assert rec["desktop_close"] == {"hidden_ok": True,
                                        "hidden_attempts": 1}
