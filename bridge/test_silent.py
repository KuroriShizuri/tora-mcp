"""Linux-safe unit tests for tora_silent.py.

No Windows, no TORA, no GUI: only the platform-independent parts
are exercised (constants, FocusSampler with injected samples,
dialog-commit with a fake win32, capture no-ops, entry-point guards).
Run: python3 test_silent.py
"""
import ctypes
import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tora_silent as ts  # noqa: E402


class FakeUser32:
    """Minimal win32 stand-in: every call 'fails' like the real thing
    would on a dead dialog, so try_dialog_commit must return
    (None, False) instead of raising."""

    def __init__(self):
        self.calls = []

    def IsWindow(self, hwnd):
        return False  # dialog already gone -> _closed() True

    def PostMessageW(self, *a):
        self.calls.append(("PostMessageW", a))
        return True

    def GetDlgCtrlID(self, hwnd):
        return 1

    def SendMessageW(self, *a):
        self.calls.append(("SendMessageW", a))
        return 0


class FakeW32(dict):
    def __init__(self):
        super().__init__()
        self["user32"] = FakeUser32()
        self["gdi32"] = object()


class TestConstants(unittest.TestCase):
    def test_win32_constants(self):
        self.assertEqual(ts.SW_HIDE, 0)
        self.assertEqual(ts.SW_SHOWNA, 8)
        self.assertEqual(ts.WS_EX_NOACTIVATE, 0x08000000)
        self.assertEqual(ts.MN_GETHMENU, 0x01E1)
        self.assertEqual(ts.WM_COMMAND, 0x0111)
        self.assertEqual(ts.BN_CLICKED, 0)
        self.assertEqual(ts.CDM_SETCONTROLTEXT, 0x0400 + 1005)
        self.assertEqual(ts.OFFSCREEN_X, -10000)
        self.assertEqual(ts.HIDDEN_DESKTOP_NAME, "ToraHidden")

    def test_entry_points_exist(self):
        self.assertTrue(callable(ts.solve_silent))
        self.assertTrue(callable(ts.SilentToraDriver))
        self.assertTrue(callable(ts.try_dialog_commit))
        self.assertTrue(callable(ts.capture_window))
        self.assertTrue(callable(ts.post_menu_command))
        self.assertTrue(callable(ts.popup_menu_command_id))
        self.assertTrue(callable(ts.invoke_or_click))
        self.assertTrue(callable(ts.launch_hidden_startupinfo))
        self.assertTrue(callable(ts.create_hidden_desktop))
        self.assertTrue(callable(ts.move_offscreen_noactivate))


class TestFocusSampler(unittest.TestCase):
    def test_steal_events_not_samples(self):
        fs = ts.FocusSampler(None, tora_pid=999, user_hwnd=100)
        fs.set_step("dialog-open")
        for _ in range(40):  # 40 samples = one 2 s steal, not 40 steals
            fs.record({"t": 1.0, "fg_hwnd": 200, "fg_pid": 999,
                       "fg_class": "ThunderRT6FormDC",
                       "cursor": [10, 10]})
        fs.record({"t": 2.0, "fg_hwnd": 100, "fg_pid": 1,
                   "fg_class": "Notepad", "cursor": [10, 10]})
        self.assertEqual(len(fs.steals), 1)
        self.assertEqual(fs.steals[0]["step"], "dialog-open")

    def test_second_steal_is_a_second_event(self):
        fs = ts.FocusSampler(None, tora_pid=999, user_hwnd=100)
        fs.set_step("elect")
        fs.record({"t": 1.0, "fg_hwnd": 200, "fg_pid": 999,
                   "fg_class": "#32768", "cursor": [10, 10]})
        fs.record({"t": 1.1, "fg_hwnd": 100, "fg_pid": 1,
                   "fg_class": "Notepad", "cursor": [10, 10]})
        fs.set_step("submenu")
        fs.record({"t": 2.0, "fg_hwnd": 200, "fg_pid": 999,
                   "fg_class": "ThunderRT6FormDC", "cursor": [10, 10]})
        self.assertEqual(len(fs.steals), 2)
        self.assertEqual([s["step"] for s in fs.steals],
                         ["elect", "submenu"])

    def test_no_steal_when_foreground_stays(self):
        fs = ts.FocusSampler(None, tora_pid=999, user_hwnd=100)
        for _ in range(10):
            fs.record({"t": 1.0, "fg_hwnd": 100, "fg_pid": 1,
                       "fg_class": "Notepad", "cursor": [10, 10]})
        self.assertEqual(fs.steals, [])

    def test_step_stamped_on_samples(self):
        fs = ts.FocusSampler(None, tora_pid=999, user_hwnd=100)
        fs.set_step("print")
        fs.record({"t": 1.0, "fg_hwnd": 100, "fg_pid": 1,
                   "fg_class": "Notepad", "cursor": [10, 10]})
        self.assertEqual(fs.samples[0]["step"], "print")


class TestDialogCommitFake(unittest.TestCase):
    def test_closed_dialog_returns_enter(self):
        # FakeUser32.IsWindow returns False -> dialog already closed,
        # so the first attempt (enter) "closes" it.
        w32 = FakeW32()
        method, closed = ts.try_dialog_commit(w32, 1, 2, 3, "C:\\x.txt")
        self.assertEqual((method, closed), ("enter", True))

    def test_only_restricts_attempts(self):
        w32 = FakeW32()
        method, closed = ts.try_dialog_commit(w32, 1, 2, 3, "C:\\x.txt",
                                              only="cdm")
        self.assertEqual((method, closed), ("cdm", True))
        kinds = [c[0] for c in w32["user32"].calls]
        self.assertNotIn("PostMessageW", kinds)

    def test_never_raises_with_broken_win32(self):
        class Broken(dict):
            def __getitem__(self, k):
                raise RuntimeError("no win32 here")
        method, closed = ts.try_dialog_commit(Broken(), 1, 2, 3, "x")
        self.assertEqual((method, closed), (None, False))


class TestCaptureAndGuards(unittest.TestCase):
    def test_capture_no_w32_returns_false(self):
        ok, blank = ts.capture_window(None, 123, "printwindow",
                                      "/tmp/nope.png")
        self.assertEqual((ok, blank), (False, 1.0))

    def test_popup_menu_command_id_no_w32(self):
        cmd, items = ts.popup_menu_command_id(None, 123, "Solve Problem")
        self.assertEqual((cmd, items), (None, []))

    def test_solve_silent_windows_only(self):
        if sys.platform == "win32":
            # On Windows the platform check passes; the call must
            # still refuse before launching anything (no TORA binary
            # in this environment).
            from tora_driver import ToraNotFoundError
            with self.assertRaises(ToraNotFoundError):
                ts.solve_silent("/tmp/x.txt", module="Linear Programming",
                                solve_mode="lp")
        else:
            with self.assertRaises(RuntimeError):
                ts.solve_silent("/tmp/x.txt", module="Linear Programming",
                                solve_mode="lp")

    def test_silent_fail_message(self):
        e = ts._SilentFail("dialog-open", "no Open dialog")
        self.assertIn("dialog-open", str(e))
        self.assertIn("no Open dialog", str(e))


# Live SOLVE popup dump (fix round 3, run 46955545953) — the LP
# grid's SOLVE Menu popup, verbatim: (raw text, GetMenuItemID).
# 'Solve Problem' is a SUBMENU header (MF_POPUP, id 0xFFFFFFFF),
# not a leaf command — that is the whole root cause.
LIVE_SOLVE_POPUP = [
    ("   SOLVE/MODIFY", 2),
    ("", 3),
    ("Solve Problem", 0xFFFFFFFF),
    ("&View/Modify Input Data", 34),
    ("", 35),
    ("&MAIN Menu", 36),
    ("", 37),
    ("&Exit TORA", 38),
]


class FakePopupUser32:
    """Fake win32 replaying LIVE_SOLVE_POPUP through MN_GETHMENU.

    The callables are plain functions (not bound methods) because
    popup_menu_command_id assigns .argtypes/.restype on them, which
    bound methods reject.
    """

    def __init__(self, items):
        self._items = items

        def send(hwnd, msg, wparam, lparam):
            if msg == ts.MN_GETHMENU:
                return 0x1234  # fake HMENU (truthy)
            return 0

        def count(hmenu):
            return len(self._items)

        def menu_string(hmenu, index, buf, n, flags):
            text = self._items[index][0]
            buf.value = text
            return len(text)

        def item_id(hmenu, index):
            return self._items[index][1]

        self.SendMessageW = send
        self.GetMenuItemCount = count
        self.GetMenuStringW = menu_string
        self.GetMenuItemID = item_id


class TestSolveProblemPopup(unittest.TestCase):
    """Round-3 regression: 'Solve Problem' is a submenu header.

    The exact matcher was suspected, but the live dump proved it
    resolves 'Solve Problem' uniquely under exact, raw-strip AND
    substring matching alike. The failure is structural: a submenu
    header has no command ID (0xFFFFFFFF), InvokePattern on it is
    a silent no-op, and a blind Down-count overshoots when the
    item is already highlighted. The default chain must therefore
    use P2 closed-loop keystrokes, never WM_COMMAND / blind arrows.
    """

    def test_exact_match_resolves_popup_item_uniquely(self):
        items = [{"index": i, "text": t, "id": cid,
                  "flags": (["POPUP"] if i == 2 else [])}
                 for i, (t, cid) in enumerate(LIVE_SOLVE_POPUP)]
        want, err = ts.menu_find_unique(items, "Solve Problem")
        self.assertIsNone(err)
        self.assertEqual(want["index"], 2)
        self.assertEqual(want["id"], 0xFFFFFFFF)
        self.assertIn("POPUP", want["flags"])

    def test_no_command_id_for_submenu_header(self):
        w32 = {"user32": FakePopupUser32(LIVE_SOLVE_POPUP)}
        cmd_id, items = ts.popup_menu_command_id(
            w32, 0x999, "Solve Problem")
        # No ID exists to post: WM_COMMAND can never dispatch it.
        self.assertIsNone(cmd_id)
        self.assertEqual(items, [t for t, _ in LIVE_SOLVE_POPUP])

    def test_default_chain_uses_p2_not_wm_command_or_arrows(self):
        src = inspect.getsource(ts.SilentToraDriver._menu_pick)
        self.assertIn("_menu_try_p2", src)
        # The dead steps (WM_COMMAND post + blind Down-count) must
        # not come back: their log strings are gone with them.
        self.assertNotIn("WM_COMMAND id=", src)
        self.assertNotIn("arrows Down x", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
