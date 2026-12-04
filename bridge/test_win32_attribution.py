"""Regression tests for Win32 DLL attribution in tora_silent.py.

Background (2026-12-03, P1 battery): the "13 holes fixed" tora_silent.py
attributed ``GetConsoleWindow`` to user32 at two sites
(``_win32()``'s argtypes table and ``flash_foreground_window``).
``GetConsoleWindow`` is a **kernel32** export, so on real Windows every
solve path crashed at probe startup with::

    AttributeError: function 'GetConsoleWindow' not found

The Linux suite never caught it because it never calls ``_win32()``
(it uses fake win32 objects) and never executes a real ``ctypes.windll``
attribute lookup. These tests close that hole two ways, both runnable
on Linux:

1. Source-level attribution check: every ``<dll>.<Func>`` and
   ``w32["<dll>"].<Func>`` reference in tora_silent.py must name a
   function the DLL actually exports (fail-closed: an unknown
   function for its DLL fails the test).
2. Behavioural check with strict fake DLLs: fake ``ctypes.windll``
   objects that raise ``AttributeError`` exactly like real WinDLL
   objects do for a missing export, then actually call ``_win32()``
   and ``flash_foreground_window()`` against them. This reproduces
   the Windows crash on Linux.

Run: python3 -m pytest test_win32_attribution.py -q
"""
import ast
import ctypes
import inspect
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tora_silent as ts  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SILENT_SRC = os.path.join(HERE, "tora_silent.py")

# Known exports, audited 2026-12-03 against the Win32 API (MSDN):
# every function tora_silent.py references, keyed by the DLL that
# actually exports it. Keep in sync with the module: adding a new
# win32 call means adding it here (and to the right DLL).
KNOWN_EXPORTS = {
    "user32": {
        "AttachThreadInput", "CloseDesktop", "CreateDesktopW",
        "CreateWindowExW", "DefWindowProcW", "DestroyWindow",
        "DispatchMessageW", "EnumChildWindows", "EnumThreadWindows",
        "EnumWindows", "GetClassNameW", "GetCursorInfo", "GetCursorPos",
        "GetDlgCtrlID", "GetForegroundWindow", "GetGUIThreadInfo",
        "GetMenu", "GetMenuItemCount", "GetMenuItemID",
        "GetMenuItemInfoW", "GetMenuItemRect", "GetMenuState",
        "GetMenuStringW", "GetParent", "GetSubMenu", "GetThreadDesktop",
        "GetUserObjectInformationW", "GetWindowDC",
        "GetWindowLongW", "GetWindowRect", "GetWindowTextLengthW",
        "GetWindowTextW", "GetWindowThreadProcessId", "IsWindow",
        "IsWindowEnabled", "IsWindowVisible", "LoadCursorW",
        "LockSetForegroundWindow", "OpenDesktopW", "PeekMessageW",
        "PostMessageW", "PrintWindow", "RegisterClassExW",
        "ReleaseDC", "ScreenToClient", "SendMessageTimeoutW",
        "SendMessageW", "SetActiveWindow", "SetForegroundWindow",
        "SetThreadDesktop", "SetWinEventHook",
        "SetWindowLongW", "SetWindowPos", "ShowWindow",
        "TranslateMessage", "UnhookWinEvent",
    },
    "kernel32": {
        "CloseHandle", "CreateProcessW", "GetConsoleWindow",
        "GetCurrentThreadId", "GetLastError", "GetModuleHandleW",
        "OpenProcess", "TerminateProcess", "WaitForSingleObject",
    },
    "gdi32": {
        "BitBlt", "CreateCompatibleBitmap", "CreateCompatibleDC",
        "CreateDCW", "DeleteDC", "DeleteObject", "GetDIBits",
        "SelectObject",
    },
}

# The DLL that actually exports each function (inverse of above);
# used for a helpful failure message.
_EXPORTED_BY = {fn: dll for dll, fns in KNOWN_EXPORTS.items()
                for fn in fns}

_DLL_REF_RE = re.compile(
    r"(?:(user32|kernel32|gdi32)\.|"
    r"w32\[\"(user32|kernel32|gdi32)\"\]\.)"
    r"([A-Za-z][A-Za-z0-9_]*)")


def _dll_references(source):
    """Yield (dll, func, lineno) for every DLL function reference."""
    for m in _DLL_REF_RE.finditer(source):
        dll = m.group(1) or m.group(2)
        yield dll, m.group(3), source.count("\n", 0, m.start()) + 1


class TestDllAttributionSource(unittest.TestCase):
    def test_every_reference_names_a_real_export(self):
        with open(SILENT_SRC, encoding="utf-8") as f:
            source = f.read()
        refs = list(_dll_references(source))
        # The check is only meaningful if it actually sees references.
        self.assertGreater(len(refs), 50,
                           "regex found too few DLL references; "
                           "the check may have gone blind")
        bad = []
        for dll, func, lineno in refs:
            if func not in KNOWN_EXPORTS.get(dll, ()):  # fail-closed
                hint = (" (real home: %s)" % _EXPORTED_BY[func]
                        if func in _EXPORTED_BY else " (unknown export)")
                bad.append(f"tora_silent.py:{lineno}: "
                           f"{dll}.{func} is not a {dll} export{hint}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_get_console_window_is_kernel32(self):
        # The exact regression: GetConsoleWindow must never be
        # attributed to user32 anywhere in the module.
        with open(SILENT_SRC, encoding="utf-8") as f:
            source = f.read()
        for dll, func, lineno in _dll_references(source):
            if func == "GetConsoleWindow":
                self.assertEqual(
                    dll, "kernel32",
                    f"tora_silent.py:{lineno}: GetConsoleWindow "
                    f"attributed to {dll}, must be kernel32")

    def test_win32_structures_defined_once(self):
        # P3 (run 46944002300): _win32() defined RECT/POINT fresh
        # on EVERY call and rebound the shared user32 argtypes to
        # them, so two live contexts disagreed and GetWindowRect
        # raised ArgumentError ("expected LP_RECT instance instead
        # of pointer to RECT"). The Structure classes must be
        # defined once at module level and reused by _win32().
        src = inspect.getsource(ts._win32)
        self.assertNotIn("class RECT", src,
                         "_win32() redefines RECT per call")
        self.assertNotIn("class POINT", src,
                         "_win32() redefines POINT per call")
        self.assertIn('RECT = _WIN32_STRUCTURES["RECT"]', src)
        self.assertIn('POINT = _WIN32_STRUCTURES["POINT"]', src)
        # The registry itself is built once at import: the same
        # class object every time, so any two contexts agree.
        self.assertIsInstance(
            ts._WIN32_STRUCTURES["RECT"](), ctypes.Structure)


class _StrictFunc:
    """Stand-in for one WinDLL function: callable, and argtypes /
    restype assignable (as _win32() requires)."""

    def __init__(self, dll, name, ret=None):
        self._dll = dll
        self._name = name
        self._ret = ret
        self.argtypes = None
        self.restype = None
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self._ret


class _StrictDLL:
    """Fake WinDLL that raises AttributeError for a missing export,
    exactly like a real ctypes.WinDLL does on Windows."""

    def __init__(self, name, ret_by_func=None):
        self._name = name
        self._exports = KNOWN_EXPORTS[name]
        self._ret_by_func = ret_by_func or {}
        self._funcs = {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._exports:
            raise AttributeError(f"function '{name}' not found")
        if name not in self._funcs:
            self._funcs[name] = _StrictFunc(
                self._name, name, self._ret_by_func.get(name))
        return self._funcs[name]


class _StrictWindll:
    def __init__(self, ret_by_func=None):
        ret_by_func = ret_by_func or {}
        self.user32 = _StrictDLL("user32", ret_by_func.get("user32", {}))
        self.kernel32 = _StrictDLL("kernel32",
                                   ret_by_func.get("kernel32", {}))
        self.gdi32 = _StrictDLL("gdi32", ret_by_func.get("gdi32", {}))


def _win32_table_entries():
    """(dll, func) pairs from _win32()'s argtypes table, parsed
    from the source with ast (no execution). The table is the
    `for _fn, _args, _ret in [...]` list inside _win32()."""
    tree = ast.parse(inspect.getsource(ts._win32))
    entries = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.For):
            continue
        it = node.iter
        if not isinstance(it, ast.List):
            continue
        for elt in it.elts:
            if not isinstance(elt, ast.Tuple) or not elt.elts:
                continue
            first = elt.elts[0]
            if isinstance(first, ast.Attribute) and isinstance(
                    first.value, ast.Name):
                entries.append((first.value.id, first.attr))
    return entries


def _check_table_guard(testcase, w32, entries):
    """Opus fix #2, Failure 9 (stronger guard): every declared
    table entry resolves, its owner DLL matches the declared DLL,
    and argtypes + restype are SET on the function object. A
    missing argtypes (e.g. a 64-bit HANDLE passed as c_int) is
    the truncation class that broke _kill_process_tree's
    OpenProcess verification (gap f) — the guard catches it at
    build time instead of on the runner."""
    testcase.assertGreater(
        len(entries), 40,
        "table guard saw too few entries; it may have gone blind")
    bad = []
    for dll, func in entries:
        if func not in KNOWN_EXPORTS.get(dll, ()):
            hint = (" (real home: %s)" % _EXPORTED_BY[func]
                    if func in _EXPORTED_BY else " (unknown export)")
            bad.append(f"{dll}.{func} is not a {dll} export{hint}")
            continue
        fn = getattr(w32[dll], func, None)
        if fn is None:
            bad.append(f"{dll}.{func} did not resolve")
            continue
        if getattr(fn, "argtypes", None) is None:
            bad.append(f"{dll}.{func}: argtypes not set")
        if getattr(fn, "restype", None) is None:
            bad.append(f"{dll}.{func}: restype not set")
    testcase.assertEqual(bad, [], "\n".join(bad))


class TestWin32WithStrictFakes(unittest.TestCase):
    def test_win32_table_builds_without_attribute_error(self):
        # Reproduces the P1 crash on Linux: on the buggy module the
        # tuple (user32.GetConsoleWindow, [], _VP) raises
        # AttributeError while _win32() builds its argtypes table.
        fake = _StrictWindll()
        with mock.patch.object(ctypes, "windll", fake, create=True):
            w32 = ts._win32()
        self.assertIn("kernel32", w32)
        self.assertIn("user32", w32)
        self.assertIn("gdi32", w32)
        # The table entry must have resolved against kernel32.
        self.assertIn("GetConsoleWindow",
                      fake.kernel32._funcs,
                      "GetConsoleWindow was never resolved via kernel32")

    def test_win32_table_guard_strict_fakes(self):
        # Failure 9, stronger guard, on strict fakes (Linux):
        # every table entry resolves to the declared DLL and has
        # argtypes + restype set after _win32() runs.
        entries = _win32_table_entries()
        fake = _StrictWindll()
        with mock.patch.object(ctypes, "windll", fake, create=True):
            w32 = ts._win32()
        _check_table_guard(self, w32, entries)

    def test_win32_table_guard_new_failure1_funcs(self):
        # The Failure 1 watchdog functions must be in the table
        # with declared types (they are the new surface).
        have = _win32_table_entries()
        for dll, func in (("user32", "OpenDesktopW"),
                          ("user32", "SetThreadDesktop"),
                          ("user32", "GetThreadDesktop"),
                          ("user32", "SendMessageTimeoutW"),
                          ("user32", "SetActiveWindow")):
            self.assertIn(
                (dll, func), have,
                f"{dll}.{func} missing from the _win32() table")

    def test_positive_control_uses_own_gui_window(self):
        # P3 (case 6, run 46933936803): flash_foreground_window
        # used to flash the CONSOLE window — the GH runner's probe
        # process has no console, so the control could never run.
        # It now creates its OWN GUI window (RegisterClassExW +
        # CreateWindowExW) and destroys it after. Pin that: the
        # flash must call CreateWindowExW + DestroyWindow and must
        # NEVER call GetConsoleWindow.
        fake = _StrictWindll({
            "user32": {"GetForegroundWindow": 111,
                       "RegisterClassExW": 7,
                       "CreateWindowExW": 333,
                       "SetForegroundWindow": True},
            "kernel32": {"GetModuleHandleW": 444},
        })
        w32 = {"user32": fake.user32, "kernel32": fake.kernel32,
               "gdi32": fake.gdi32}
        ts._FLASH_CLASS_REGISTERED = False  # fresh registration
        try:
            self.assertTrue(ts.flash_foreground_window(w32, 0))
        finally:
            ts._FLASH_CLASS_REGISTERED = False
        self.assertEqual(
            len(fake.user32._funcs["CreateWindowExW"].calls), 1,
            "flash did not create its own window")
        self.assertEqual(
            len(fake.user32._funcs["DestroyWindow"].calls), 1,
            "flash did not destroy its window")
        self.assertNotIn("GetConsoleWindow", fake.kernel32._funcs,
                         "flash still depends on the console window")


@unittest.skipUnless(sys.platform == "win32",
                     "Windows-only: calls the real _win32()")
class TestWin32RealSmoke(unittest.TestCase):
    def test_win32_smoke_real_dlls(self):
        # Opus fix #2, Failure 9: the smoke test the Linux suite
        # could never run — call the real _win32() on Windows and
        # apply the same table guard to the real DLL functions.
        # A wrong-DLL attribution raises AttributeError here
        # (real WinDLL), exactly as it did in the P1 battery.
        w32 = ts._win32()
        entries = _win32_table_entries()
        _check_table_guard(self, w32, entries)


if __name__ == "__main__":
    unittest.main(verbosity=2)
