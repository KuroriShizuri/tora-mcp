#!/usr/bin/env python3
"""Windows driver: run the REAL TORA.exe and drive its GUI.

Flow (the only programmatic path the RE proved exists):
  1. Write the problem file with tora_problem.py (verified format).
  2. Launch TORA.exe (subprocess, Windows only).
  3. Drive the GUI with pywinauto / UI Automation:
     Main Menu -> Linear Programming -> "Select Existing File"
     -> type the file path -> Solve (ALL ITERATIONS)
     -> click TORA's own "Write to Printer" button with a
     Generic / Text Only printer set as the default, so TORA
     writes the "* OUTPUT SUMMARY" to a text file.
  4. Parse the print file into structured JSON and validate it
     against the problem (z = c.x + constraint feasibility) —
     a misread fails loudly instead of reaching the user.
     NO OCR anywhere: the output Pane is an MSFlexGrid whose
     text is exposed by no API (UIA / WM_GETTEXT / COM all
     dead, probes 1-3b), so the print file is the read path.

PLATFORM: Windows only. On Linux/macOS every GUI method raises
ToraWindowsOnlyError. The file-writing part (write_problem) works
everywhere, so a Linux agent can still produce a valid problem file
and hand it to a Windows run.

GUI CONTROL NAMES ARE NOT YET MAPPED. The driver locates windows and
controls by title/text taken from strings RE proved exist in the
binary (0x416f84 "Select Existing File", "INPUT GRID - LINEAR
PROGRAMMING/...", "* OUTPUT SUMMARY", "&Linear Programming") and by
pywinauto best-match on button text ("ALL ITERATIONS", "NEXT
ITERATION", "Solve"). Each step logs what it did and raises
ToraGuiStepError naming the failed step, so the first real Windows
run can be debugged from the log alone. Do NOT "fix" a failed step
by guessing silently — report the step + the window dump.

No solver code lives here. If TORA is not installed or the GUI flow
fails, the driver reports failure; it never computes a solution
itself.
"""
from __future__ import annotations

import math
import os
import platform
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tora_problem import LPProblem  # noqa: E402


class ToraError(Exception):
    """Base class for driver errors."""


class ToraWindowsOnlyError(ToraError):
    """Raised when a GUI step is attempted off Windows."""


class ToraNotFoundError(ToraError):
    """TORA.exe not found at the configured path."""


class ToraGuiStepError(ToraError):
    """A named GUI step failed; .step names it, .detail carries the dump."""

    def __init__(self, step: str, detail: str = ""):
        super().__init__(f"GUI step failed: {step}: {detail}")
        self.step = step
        self.detail = detail


# Menu / window strings proved present in tora.exe (Fase 1 + Fase 2).
MAIN_MENU_TITLE = "TORA"
LP_MENU_TEXT = "Linear Programming"
SELECT_EXISTING_FILE = "Select Existing File"
INPUT_GRID_TITLE = "INPUT GRID"
OUTPUT_SUMMARY_MARK = "OUTPUT SUMMARY"

DEFAULT_TORA_PATHS = [
    r"C:\Program Files\vbTora98\tora.exe",
    r"C:\Program Files (x86)\vbTora98\tora.exe",
]


# TORA modules found by reverse engineering (Fase 1 strings + Fase 2
# Ghidra). Kept here (not in the MCP server module) so the Bash CLI
# works without the `mcp` package installed.
MODULES = [
    {"name": "Linear Programming", "tool": "solve_linear_programming",
     "status": "ready", "notes": "file format mapped from test.txt (round-trip byte-identical)"},
    {"name": "Transportation model", "tool": "solve_transportation",
     "status": "ready",
     "notes": "16-field data layout proven by TRANS-SOLVE2 (run "
              "46695005779): optimum cost 60 at x=(10,0,5,15); "
              "writer TransportProblem + driver solve_mode=transport"},
    {"name": "Integer programming", "tool": "solve_integer_programming",
     "status": "ready",
     "notes": "IP writer + B&B output path proven by IP-OUTPUT2 "
              "(run 46695408217): Automated B&B -> OPTIMAL SOLUTION "
              "z=20 at (4,0); driver solve_mode=ip selects the "
              "ComboBox option before printing"},
    {"name": "Network models", "tool": "solve_network",
     "status": "ready",
     "notes": "MST subtype proven by NET-SOLVE4 (run 46773444052): "
              "Updated minimal tree length = 6.00, edges 1-2/2-3/1-4; "
              "writer NetworkProblem + driver solve_mode=network; "
              "Shortest Route (Floyd) proven by "
              "NETWORK-SHORTEST-SOLVE2 (run 46782593334): N1->N4 = "
              "3.00 via 1-2-3-4; driver solve_mode=shortest selects "
              "From/To ComboBoxes; Max Flow proven by "
              "NETWORK-FLOW-SOLVE4 (run 46783803452): Maximum flow "
              "in network = 14.00; driver solve_mode=flow selects "
              "the \"Maximum flows\" output option"},
    {"name": "Queuing analysis", "tool": "solve_queuing",
     "status": "ready",
     "notes": "literal \"infinity\" limits proven by QUEUE-SOLVE14 "
              "(run 46779693844): file with \"infinity\"/\"infinity\" "
              "prints true M/M/1 (Ls 2.00, Lq 1.33, Ws 1.00, Wq "
              "0.67); writer QueuingProblem + driver "
              "solve_mode=queuing selects the Scenario1 output "
              "option; empty limits read as 0 (rounds 3/5/6), "
              "finite source limits saturate (round 4)"},
    {"name": "Two-person zero-sum game", "tool": "solve_game",
     "status": "ready",
     "notes": "LP-based path proven by GAME-SOLVE4 (run 46773437829): "
              "Solve Problem -> LP-based -> value 2.00, saddle "
              "(A1,B1); writer GameProblem + driver solve_mode=game"},
]


def is_windows() -> bool:
    return platform.system() == "Windows"


def find_tora(preferred: str | None = None) -> str | None:
    """Return an existing tora.exe path, or None."""
    candidates = []
    if preferred:
        candidates.append(preferred)
    candidates += DEFAULT_TORA_PATHS
    env = os.environ.get("TORA_EXE")
    if env:
        candidates.insert(0, env)
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


# The print file is written by TORA itself when its own "Write to
# Printer" button is clicked with a Generic / Text Only printer set
# as the default (probe-2c, run 46676045467). It is the ONLY
# deterministic read path: no OCR, no COM, no injection, no
# clipboard. Real sample: gh-proof-run/probe2c/tora-out.txt (3142
# bytes, cp1252). Layout: ORIGINAL DATA section, then "LINEAR
# PROGRAMMING OUTPUT SUMMARY" (Title, Final Iteration No.,
# "Objective Value = 21" — the objective prints as an INTEGER,
# "21", while the screen shows "21.00"), the Variable table
# (Value / Obj Coeff / Obj Val Contrib), the Constraint slack
# table, then "***Sensitivity Analysis***". The Text Only driver
# mangles some HEADER words letter-by-letter ("Maximize" ->
# "M\nM\nMa\n..."), but every DATA row is clean, so the parser
# only trusts data rows.

PRINT_PRINTER_NAME = "ToraTextOut"

# SPEED (2026-12-02, profiling run 46793719270): one solve took
# 92.4 s, of which 25.5 s were fixed time.sleep() calls, 28.67 s
# pywinauto/UIA calls, 18.61 s identifier dumps and 8.78 s printer
# setup; the bound experiment (sleeps=0 + Timings.fast()) proved
# the same solve passes at 31.8 s. The driver below therefore
# polls for the real readiness condition (window visible + enabled
# + UI thread idle) instead of sleeping blind, keeps dumps behind
# a debug flag, and caches the printer setup per machine. Every
# wait still has a timeout and fails loudly -- a wait that never
# becomes ready raises ToraGuiStepError, never hangs.
_TORA_DEBUG_DUMPS = os.environ.get("TORA_DEBUG_DUMPS", "").lower() in (
    "1", "true", "yes", "on")

# Printer-setup cache (fix 3): the printer/port live on the
# machine, not in the driver, and the MCP server builds a fresh
# ToraDriver per tool call, so a per-instance flag re-ran the 6
# PowerShell setup calls on EVERY solve. Module-level, keyed by
# the txt path; every reuse re-verifies via win32print that
# ToraTextOut exists, is the default, and points at the same port.
def _norm_win32_title(text: str) -> str:
    """Normalize a win32 window text for matching.

    VB6 captions carry '&' accelerator markers that UIA/MSAA strips,
    so the win32 text '&No' and the UIA title 'No' must compare equal.
    (Regression fix: the Save? dialog's 'No' button was missed by an
    exact 'No' match, the dialog stayed open, and every later click
    failed with the menu blocked.)
    """
    return (text or "").replace("&", "").strip()


def _win32_descendants(parent_hwnd) -> list:
    """All descendant windows of parent_hwnd: [(hwnd, class, text)].

    Recursive: EnumChildWindows lists DIRECT children only, and VB6
    controls often sit inside Frames, so a flat walk misses buttons
    and radios nested one level down. Returns [] without win32.
    """
    try:
        import win32gui
    except ImportError:
        return []
    out: list = []

    def _cb(hwnd, children):
        children.append(hwnd)
        return True

    def _walk(hwnd):
        children: list = []
        try:
            win32gui.EnumChildWindows(hwnd, _cb, children)
        except Exception:
            return
        for child in children:
            try:
                out.append((child, win32gui.GetClassName(child),
                            win32gui.GetWindowText(child)))
            except Exception:
                pass
            _walk(child)

    _walk(parent_hwnd)
    return out


def _ctypes_menu_command_id(main_hwnd, path):
    """Walk the live HMENU tree via ctypes user32.

    Returns (cmd_id, reason, level, items): the leaf menu command
    id for `path` (e.g. ["MainMenu", "Linear Programming",
    "Select Existing File"]), or (None, reason, level,
    items-at-the-failed-level) when the walk cannot complete.
    `reason` is "ok" on success, else one of "ctypes-unavailable",
    "no-menu", "count-failed", "not-in-menu", "leaf-not-submenu",
    "no-command-id". Never raises: any ctypes/Windows failure
    yields (None, reason, level, []).

    The whole walk goes through ctypes because pywin32's
    win32gui.GetMenuString raises AttributeError on the runner
    (round-4 log diagnostic), so the win32 menu walk can never
    match "MainMenu" through pywin32. argtypes are set explicitly:
    without them ctypes truncates the 64-bit HMENU/HWND values
    to C int. GetMenuItemID returns UINT, so a submenu item's -1
    arrives as 0xFFFFFFFF.
    """
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetMenu.argtypes = [wintypes.HWND]
        user32.GetMenu.restype = wintypes.HMENU
        user32.GetMenuItemCount.argtypes = [wintypes.HMENU]
        user32.GetMenuItemCount.restype = ctypes.c_int
        user32.GetMenuStringW.argtypes = [
            wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR,
            ctypes.c_int, wintypes.UINT]
        user32.GetMenuStringW.restype = ctypes.c_int
        user32.GetSubMenu.argtypes = [wintypes.HMENU, ctypes.c_int]
        user32.GetSubMenu.restype = wintypes.HMENU
        user32.GetMenuItemID.argtypes = [wintypes.HMENU, ctypes.c_int]
        user32.GetMenuItemID.restype = ctypes.c_uint
    except Exception:
        return None, "ctypes-unavailable", 0, []
    MF_BYPOSITION = 0x400
    try:
        menu = user32.GetMenu(main_hwnd)
    except Exception:
        return None, "no-menu", 0, []
    if not menu:
        return None, "no-menu", 0, []
    cur = menu
    for level, want in enumerate(path):
        try:
            count = user32.GetMenuItemCount(cur)
        except Exception:
            return None, "count-failed", level, []
        if not count or count < 0:
            return None, "count-failed", level, []
        items = []
        matched = None
        for i in range(count):
            try:
                buf = ctypes.create_unicode_buffer(512)
                n = user32.GetMenuStringW(cur, i, buf, 512, MF_BYPOSITION)
                text = buf.value if n and n > 0 else ""
            except Exception:
                text = ""
            items.append(text)
            ntext, nwant = _norm_win32_title(text), want.strip()
            if ntext == nwant or nwant in ntext:
                matched = (i, text)
                break
        if matched is None:
            return None, "not-in-menu", level, items
        i, _text = matched
        try:
            sub = user32.GetSubMenu(cur, i)
        except Exception:
            sub = None
        if sub and level < len(path) - 1:
            cur = sub
            continue
        if level < len(path) - 1:
            return None, "leaf-not-submenu", level, items
        try:
            cmd_id = user32.GetMenuItemID(cur, i)
        except Exception:
            return None, "no-command-id", level, items
        if cmd_id in (0, 0xFFFFFFFF):
            return None, "no-command-id", level, items
        return cmd_id, "ok", level, items
    return None, "no-command-id", len(path) - 1, []


_PRINTER_READY_CACHE: dict[str, bool] = {}

# Speed round 7: single-flight registry for the background printer
# setup. One flight per txt path: {"event": threading.Event(),
# "ok": bool | None, "detail": str}. The FIRST driver for a path
# starts the warm-up thread (from __init__); later drivers (the
# MCP server builds a fresh driver per tool call) wait on the SAME
# event instead of starting a second PowerShell run. The thread
# sets "ok" BEFORE setting the event, so a waiter that sees the
# event also sees the outcome. Guarded by _PRINTER_SETUP_LOCK.
_PRINTER_SETUP_FLIGHTS: dict[str, dict] = {}
_PRINTER_SETUP_LOCK = threading.Lock()


# Speed round 6: the whole file-printer setup as ONE PowerShell script
# (was 6 separate `powershell -NoProfile` spawns, ~9.5 s cold start on
# the first solve). The script prints one STEP line per stage and
# "SETUP OK" at the end; any failure exits 1 with a "STEP <name> FAIL"
# line. The txt path arrives as $args[0] so no quoting of the Windows
# path is needed. __PRINTER__ is replaced with PRINT_PRINTER_NAME.
_PRINTER_SETUP_PS = r'''
$txtPath = '__TXTPATH__'
function Step-Fail($step, $msg) {
  $clean = ($msg -replace '\s+', ' ').Trim()
  Write-Output "STEP $step FAIL: $clean"
  exit 1
}
if (-not $txtPath) { Step-Fail 'Setup-Args' 'txt path argument missing' }
# 1. Remove leftovers from a previous run (ignore errors).
Remove-Printer -Name '__PRINTER__' -ErrorAction SilentlyContinue
Remove-PrinterPort -Name $txtPath -ErrorAction SilentlyContinue
# 2. Printer driver. Tolerate already-installed (the old code logged
#    the return code and continued); fail only when the driver is
#    genuinely missing afterwards.
try {
  Add-PrinterDriver -Name 'Generic / Text Only' -ErrorAction Stop
  Write-Output 'STEP Add-PrinterDriver OK'
} catch {
  if (Get-PrinterDriver -Name 'Generic / Text Only' -ErrorAction SilentlyContinue) {
    Write-Output 'STEP Add-PrinterDriver OK (already installed)'
  } else {
    Step-Fail 'Add-PrinterDriver' $_.Exception.Message
  }
}
# 3. File port. Tolerate already-existing, same as the driver step.
try {
  Add-PrinterPort -Name $txtPath -ErrorAction Stop
  Write-Output 'STEP Add-PrinterPort OK'
} catch {
  if ($txtPath -and (Get-PrinterPort -Name $txtPath -ErrorAction SilentlyContinue)) {
    Write-Output 'STEP Add-PrinterPort OK (already exists)'
  } else {
    Step-Fail 'Add-PrinterPort' $_.Exception.Message
  }
}
# 4. Printer (hard fail, as before).
try {
  Add-Printer -Name '__PRINTER__' -DriverName 'Generic / Text Only' -PortName $txtPath -ErrorAction Stop
  Write-Output 'STEP Add-Printer OK'
} catch {
  Step-Fail 'Add-Printer' $_.Exception.Message
}
# 5. Set default.
rundll32 printui.dll,PrintUIEntry /y /n '__PRINTER__'
# 6. Verify: printer exists, points at the file port, and is the
#    default (poll briefly for the default flag to settle). The old
#    code only checked the printer name, which the Get-Printer error
#    text itself contains -- so a missing printer could pass it.
$ok = $false
for ($i = 0; $i -lt 6; $i++) {
  $p = Get-Printer -Name '__PRINTER__' -ErrorAction SilentlyContinue
  $d = Get-CimInstance Win32_Printer -Filter "Name='__PRINTER__'" -ErrorAction SilentlyContinue
  if ($p -and $p.PortName -eq $txtPath -and $d -and $d.Default) { $ok = $true; break }
  Start-Sleep -Milliseconds 500
}
if (-not $ok) {
  $p = Get-Printer -Name '__PRINTER__' -ErrorAction SilentlyContinue
  $d = Get-CimInstance Win32_Printer -Filter "Name='__PRINTER__'" -ErrorAction SilentlyContinue
  $state = 'printer=' + $(if ($p) { 'present' } else { 'missing' }) + ' port=' + $(if ($p) { $p.PortName } else { '-' }) + ' default=' + $(if ($d) { "$($d.Default)" } else { '-' })
  Step-Fail 'Verify-Default' $state
}
Write-Output 'SETUP OK'
'''.replace("__PRINTER__", PRINT_PRINTER_NAME)


def parse_print_output(text: str) -> dict:
    """Parse TORA's print file into a structured solution.

    Returns {"status", "objective_value", "variables", "raw_text"}.
    "optimal" requires the OUTPUT SUMMARY section;
    "infeasible"/"unbounded" are checked first. Variable values
    come from the solution table only — the section ends at
    "***Sensitivity Analysis***", which repeats the same "xN: Name"
    lines with different numbers (Current Obj Coeff).
    """
    result: dict = {"status": "unknown", "objective_value": None,
                    "variables": {}, "raw_text": text}
    if not text:
        return result
    # The solution table lives between the summary header and the
    # sensitivity section; the ORIGINAL DATA section before it has
    # no "xN:" lines, but cut it off anyway so a stray match is
    # impossible.
    start = text.find("OUTPUT SUMMARY")
    if start < 0:
        return result
    section = text[start:]
    # B&B summaries (IP-OUTPUT2, run 46695408217) list intermediate
    # FEASIBLE SOLUTIONs before the OPTIMAL SOLUTION block -- the
    # first "Objective Value" and "xN:" lines belong to a feasible,
    # non-optimal solution (z=19 at (3,1)), not the optimum (z=20
    # at (4,0)). Restrict to the OPTIMAL SOLUTION block when present.
    opt = section.rfind("OPTIMAL SOLUTION:")
    if opt >= 0:
        section = section[opt:]
    end = section.find("Sensitivity Analysis")
    if end >= 0:
        section = section[:end]
    low = section.lower()
    if "infeasible" in low:
        result["status"] = "infeasible"
    elif "unbounded" in low:
        result["status"] = "unbounded"
    else:
        result["status"] = "optimal"
    m = re.search(r"Objective\s+Value\s*(?:\([^)]*\))?\s*=\s*"
                  r"(-?\d+(?:\.\d+)?)", section)
    if m:
        try:
            result["objective_value"] = float(m.group(1))
        except ValueError:
            pass
    # "x1: Exterior  3.00  5.00  15.00" — VALUE is the first number
    # after the name (Obj Coeff / Obj Val Contrib follow). The B&B
    # summary writes "x1: Exterior = 4" instead, so an optional
    # "=" is allowed between name and value. First occurrence wins.
    for line in section.splitlines():
        m = re.match(r"\s*x\d+:\s*([A-Za-z_][A-Za-z0-9_ ]*?)\s*=?\s+"
                     r"(-?\d+(?:\.\d+)?)\b", line)
        if m:
            name = m.group(1).strip()
            if name not in result["variables"]:
                try:
                    result["variables"][name] = float(m.group(2))
                except ValueError:
                    pass
    return result


def parse_transport_print_output(text: str) -> dict:
    """Parse TORA's Transportation print file.

    Returns {"status", "objective_value", "allocations", "raw_text"}.
    The summary (TRANS-SOLVE2, run 46695005779, 450 chars) is:
        TRANSPORTATION MODEL OUTPUT SUMMARY
        Objective Value (minimum cost) =60.00
        From  To  Amt Shipped  Obj Coeff  Obj Contrib
        S1: S1  D1: D1  10  1.00  10.00
    Allocation rows carry source/dest names + amount + coeff +
    contrib. "optimal" requires the OUTPUT SUMMARY section.
    """
    result: dict = {"status": "unknown", "objective_value": None,
                    "allocations": [], "raw_text": text}
    if not text:
        return result
    start = text.find("OUTPUT SUMMARY")
    if start < 0:
        return result
    section = text[start:]
    low = section.lower()
    if "infeasible" in low:
        result["status"] = "infeasible"
    elif "unbounded" in low:
        result["status"] = "unbounded"
    else:
        result["status"] = "optimal"
    m = re.search(r"Objective\s+Value\s*(?:\([^)]*\))?\s*=\s*"
                  r"(-?\d+(?:\.\d+)?)", section)
    if m:
        try:
            result["objective_value"] = float(m.group(1))
        except ValueError:
            pass
    for line in section.splitlines():
        m = re.match(r"\s*(\S+):\s+(\S+)\s+(\S+):\s+(\S+)\s+"
                     r"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+"
                     r"(-?\d+(?:\.\d+)?)\s*$", line)
        if m:
            result["allocations"].append({
                "source": m.group(2), "dest": m.group(4),
                "amount": float(m.group(5)), "coeff": float(m.group(6)),
                "contrib": float(m.group(7))})
    return result


def validate_transport(problem, solution: dict, tol: float = 0.01) -> None:
    """Check TORA's printed Transport numbers against the problem.

    Fail loudly when: the objective is missing; sum(amount*coeff)
    != objective; any source ships more than its supply; any
    destination receives less than its demand (balanced problems
    ship exactly the supply and meet exactly the demand); any
    amount is negative; an allocation names an unknown source/dest
    or a pair with a different cost than the problem's.
    """
    if solution.get("objective_value") is None:
        raise ValueError("no objective value in the print file")
    allocs = solution.get("allocations", [])
    if not allocs:
        raise ValueError("no allocation rows in the print file")
    src_names = set(problem.source_names)
    dst_names = set(problem.dest_names)
    cost = {(s, d): problem.costs[i][j]
            for i, s in enumerate(problem.source_names)
            for j, d in enumerate(problem.dest_names)}
    shipped: dict[str, float] = {s: 0.0 for s in src_names}
    received: dict[str, float] = {d: 0.0 for d in dst_names}
    total = 0.0
    for a in allocs:
        s, d = a["source"], a["dest"]
        if s not in src_names:
            raise ValueError(f"unknown source in allocation: {s!r}")
        if d not in dst_names:
            raise ValueError(f"unknown destination in allocation: {d!r}")
        if a["amount"] < -tol:
            raise ValueError(f"negative shipment {s}->{d}: {a['amount']}")
        if abs(a["coeff"] - cost[(s, d)]) > tol:
            raise ValueError(
                f"cost mismatch {s}->{d}: print {a['coeff']} vs "
                f"problem {cost[(s, d)]}")
        if abs(a["amount"] * a["coeff"] - a["contrib"]) > max(
                tol, 1e-6 * abs(a["contrib"])):
            raise ValueError(
                f"contrib mismatch {s}->{d}: {a['amount']}*{a['coeff']} "
                f"!= {a['contrib']}")
        shipped[s] += a["amount"]
        received[d] += a["amount"]
        total += a["amount"] * a["coeff"]
    z = solution["objective_value"]
    if abs(total - z) > max(tol, 1e-6 * abs(z)):
        raise ValueError(f"objective mismatch: sum amt*coeff {total} "
                         f"!= printed z {z}")
    for i, s in enumerate(problem.source_names):
        if abs(shipped[s] - problem.supply[i]) > tol:
            raise ValueError(
                f"source {s} shipped {shipped[s]} != supply "
                f"{problem.supply[i]}")
    for j, d in enumerate(problem.dest_names):
        if abs(received[d] - problem.demand[j]) > tol:
            raise ValueError(
                f"destination {d} received {received[d]} != demand "
                f"{problem.demand[j]}")


def parse_game_print_output(text: str) -> dict:
    """Parse TORA's Game (LP-based) print file.

    Real sample: GAME-SOLVE4 (run 46773437829, 537 chars):
        TWO-PERSON ZERO-SUM GAME (LP SOLUTION)
                       B1      B2
              A1    2.00    5.00
              A2    1.00    3.00
        Optimal Solution:
        Value of the game =2.00
        Player A's mix:
          A1 =  1.00
          A2 =  0.00
        Player B's mix:
          B1 =  1.00
          B2 =  0.00
    Returns {"status", "value", "a_mix", "b_mix", "payoffs",
    "raw_text"}. "optimal" requires the ZERO-SUM GAME header. Note
    the label is "Value of the game" (lowercase g) -- the round-4
    probe's loose check for "Value of the Game" missed it.
    """
    result: dict = {"status": "unknown", "value": None, "a_mix": {},
                    "b_mix": {}, "payoffs": [], "raw_text": text}
    if not text:
        return result
    start = text.find("ZERO-SUM GAME")
    if start < 0:
        return result
    section = text[start:]
    result["status"] = "optimal"
    m = re.search(r"Value of the game\s*=\s*(-?\d+(?:\.\d+)?)",
                  section)
    if m:
        try:
            result["value"] = float(m.group(1))
        except ValueError:
            pass
    for line in section.splitlines():
        m = re.match(r"\s*(A\d+)\s+((?:-?\d+(?:\.\d+)?\s*)+)$",
                     line)
        if m:
            result["payoffs"].append(
                [float(x) for x in m.group(2).split()])
    cur = None
    for line in section.splitlines():
        if "Player A's mix" in line:
            cur = "a_mix"
            continue
        if "Player B's mix" in line:
            cur = "b_mix"
            continue
        if cur:
            m = re.match(r"\s*([AB]\d+)\s*=\s*"
                         r"(-?\d+(?:\.\d+)?)", line)
            if m:
                try:
                    result[cur][m.group(1)] = float(m.group(2))
                except ValueError:
                    pass
    return result


def validate_game(problem, solution: dict, tol: float = 0.01) -> None:
    """Check TORA's printed Game numbers against the problem.

    Independent Nash-equilibrium check (no LP solved here): with
    the printed mixes, no pure row of A earns more than the value
    against B's mix, and no pure column of B holds A below the
    value against A's mix; both mixes sum to 1 and stay in [0, 1];
    the printed payoff matrix matches the problem. Any failure
    raises ValueError naming the check.
    """
    errors = []
    value = solution.get("value")
    if value is None:
        errors.append("no game value in the printed output")
    a_mix = solution.get("a_mix", {})
    b_mix = solution.get("b_mix", {})
    rows = [f"A{i + 1}" for i in range(len(problem.payoffs))]
    cols = [f"B{j + 1}" for j in range(len(problem.payoffs[0]))]
    if set(a_mix) != set(rows):
        errors.append(f"A mix keys {sorted(a_mix)} != rows {rows}")
    if set(b_mix) != set(cols):
        errors.append(f"B mix keys {sorted(b_mix)} != cols {cols}")
    for label, mix in (("A", a_mix), ("B", b_mix)):
        if mix:
            s = sum(mix.values())
            if abs(s - 1.0) > tol:
                errors.append(f"Player {label}'s mix sums to {s:.4f}, "
                              f"not 1")
            for k, v in mix.items():
                if v < -tol or v > 1.0 + tol:
                    errors.append(f"Player {label}'s mix {k}={v} "
                                  f"outside [0, 1]")
    printed = solution.get("payoffs", [])
    if len(printed) != len(problem.payoffs):
        errors.append(f"printed {len(printed)} payoff rows, problem "
                      f"has {len(problem.payoffs)}")
    else:
        for i, (prow, qrow) in enumerate(
                zip(problem.payoffs, printed)):
            for j, (a, b) in enumerate(zip(prow, qrow)):
                if abs(a - b) > tol:
                    errors.append(f"payoff A{i + 1}B{j + 1}: printed "
                                  f"{b}, problem {a}")
    if value is not None and set(a_mix) == set(rows) \
            and set(b_mix) == set(cols):
        bv = [b_mix[c] for c in cols]
        for i, row in enumerate(problem.payoffs):
            exp = sum(row[j] * bv[j] for j in range(len(cols)))
            if exp > value + tol:
                errors.append(f"row A{i + 1} earns {exp:.4f} vs B's "
                              f"mix, above the value {value}")
        av = [a_mix[r] for r in rows]
        for j in range(len(cols)):
            exp = sum(problem.payoffs[i][j] * av[i]
                      for i in range(len(rows)))
            if exp < value - tol:
                errors.append(f"column B{j + 1} holds A to {exp:.4f} "
                              f"vs A's mix, below the value {value}")
    if errors:
        raise ValueError("game validation failed: " + "; ".join(errors))


def parse_network_print_output(text: str) -> dict:
    """Parse TORA's Network (MST) print file.

    Real sample: NET-SOLVE4 (run 46773444052, 367 chars):
        MINIMAL SPANNING TREE -- OUTPUT SUMMARY
        Title: MST 4
        Updated minimal tree length = 6.00
         0.     Start at node N1
         1.     Connect N2 [0.00]  to N1 [0.00]:  Length = 1.00
         2.     Connect N3 [0.00]  to N2 [0.00]:  Length = 2.00
         3.     Connect N4 [0.00]  to N1 [0.00]:  Length = 3.00
    Returns {"status", "length", "edges", "raw_text"}; edges are
    [{from_node, to_node, length}]. The printed label is "Updated
    minimal tree length" -- the RE string "Minimal Spanning Tree
    Length = " (0x414608) is NOT what the print uses (the round-4
    probe's loose check for it missed).
    """
    result: dict = {"status": "unknown", "length": None, "edges": [],
                    "raw_text": text}
    if not text:
        return result
    start = text.find("MINIMAL SPANNING TREE")
    if start < 0:
        return result
    section = text[start:]
    result["status"] = "optimal"
    m = re.search(r"Updated minimal tree length\s*=\s*"
                  r"(-?\d+(?:\.\d+)?)", section)
    if m:
        try:
            result["length"] = float(m.group(1))
        except ValueError:
            pass
    for line in section.splitlines():
        m = re.match(r"\s*\d+\.\s+Connect N(\d+)\s*\[[\d.]+\]\s*"
                     r"to N(\d+)\s*\[[\d.]+\]:\s*Length\s*=\s*"
                     r"(-?\d+(?:\.\d+)?)", line)
        if m:
            result["edges"].append({
                "from_node": int(m.group(1)),
                "to_node": int(m.group(2)),
                "length": float(m.group(3))})
    return result


def validate_network(problem, solution: dict, tol: float = 0.01) -> None:
    """Check TORA's printed MST against the problem with Kruskal.

    Recomputes the MST length independently (union-find), compares
    it to the printed length, and checks the printed edges form a
    spanning tree whose per-edge lengths match the problem weights.
    MST subtype only. Any failure raises ValueError naming the
    check.
    """
    if getattr(problem, "subtype", "mst") != "mst":
        raise ValueError("network validation only supports the MST "
                         f"subtype, got {problem.subtype!r}")
    errors = []
    length = solution.get("length")
    if length is None:
        errors.append("no MST length in the printed output")
    n = len(problem.weights)
    parent = list(range(n + 1))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
            return True
        return False

    cand = sorted((problem.weights[i][j], i + 1, j + 1)
                  for i in range(n) for j in range(i + 1, n))
    mst_len = 0.0
    for w, u, v in cand:
        if union(u, v):
            mst_len += w
    if length is not None:
        if abs(mst_len - length) > max(tol, 1e-6 * abs(mst_len)):
            errors.append(f"MST length mismatch: printed {length}, "
                          f"Kruskal recompute {mst_len:.4f}")
    printed = solution.get("edges", [])
    if len(printed) != n - 1:
        errors.append(f"printed {len(printed)} edges, a spanning "
                      f"tree on {n} nodes needs {n - 1}")
    parent2 = list(range(n + 1))

    def find2(x):
        while parent2[x] != x:
            parent2[x] = parent2[parent2[x]]
            x = parent2[x]
        return x

    for e in printed:
        u, v = e["from_node"], e["to_node"]
        if not (1 <= u <= n and 1 <= v <= n):
            errors.append(f"edge {u}-{v} outside 1..{n}")
            continue
        w = problem.weights[u - 1][v - 1]
        if abs(w - e["length"]) > tol:
            errors.append(f"edge {u}-{v}: printed length "
                          f"{e['length']}, problem weight {w}")
        if find2(u) == find2(v):
            errors.append(f"edge {u}-{v} closes a cycle -- not a tree")
        parent2[find2(u)] = find2(v)
    if len(printed) == n - 1:
        roots = {find2(i) for i in range(1, n + 1)}
        if len(roots) != 1:
            errors.append("printed edges do not connect all nodes")
    if errors:
        raise ValueError("network validation failed: "
                         + "; ".join(errors))


def parse_shortest_print_output(text: str) -> dict:
    """Parse TORA's SHORTEST ROUTES print file.

    Real sample: NETWORK-SHORTEST-SOLVE2 (run 46782593334,
    196 bytes):
        SHORTEST ROUTES -- FLOYD'S OUTPUT SUMMARY
        Title: Shortest 4
        From   To  Distance      Route

        1-0.004-0.00   3.00   1- 2- 3- 4
    The From/To columns render as "N-0.00" (node number, dash,
    the cell's 2-decimal value), so From=1 / To=4 arrive glued
    as "1-0.004-0.00"; the route prints as bare node numbers
    joined by dashes. Returns {"status", "algorithm",
    "from_node", "to_node", "distance", "route", "raw_text"} or
    {"status": "unknown", "raw_text"} when the header/row is
    missing.
    """
    result: dict = {"status": "unknown", "raw_text": text}
    if not text:
        return result
    m = re.search(
        r"SHORTEST ROUTES -- (FLOYD|DIJKSTRA)'S OUTPUT SUMMARY", text)
    if m is None:
        return result
    section = text[m.start():]
    for line in section.splitlines():
        row = re.search(
            r"(\d+)-0\.00(\d+)-0\.00\s+(-?\d+(?:\.\d+)?)\s+"
            r"((?:\d+-\s*)+\d+)", line)
        if row:
            return {"status": "optimal",
                    "algorithm": m.group(1).lower(),
                    "from_node": int(row.group(1)),
                    "to_node": int(row.group(2)),
                    "distance": float(row.group(3)),
                    "route": [int(x) for x in
                              re.findall(r"\d+", row.group(4))],
                    "raw_text": text}
    return result


def validate_shortest(problem, solution: dict, tol: float = 0.01) -> None:
    """Check TORA's printed shortest route with Bellman-Ford.

    Recomputes the shortest distance independently (Bellman-Ford
    over directed arcs, so negative weights also validate), then
    checks the printed distance, the route endpoints, that the
    route is simple (no repeated node), that every consecutive
    pair is a real arc (off-diagonal 0 = no arc; diagonal
    ignored), and that the route's edge weights sum to the
    printed distance. Any failure raises ValueError naming the
    check.
    """
    errors = []
    n = len(problem.weights)
    src = solution.get("from_node")
    dst = solution.get("to_node")
    dist_printed = solution.get("distance")
    route = solution.get("route") or []
    if src is None or dst is None:
        errors.append("no from/to nodes in the printed output")
    if dist_printed is None:
        errors.append("no distance in the printed output")
    if not route:
        errors.append("no route in the printed output")
    if errors:
        raise ValueError("shortest validation failed: "
                         + "; ".join(errors))
    if not (1 <= src <= n and 1 <= dst <= n):
        errors.append(f"from/to {src}->{dst} outside 1..{n}")
    else:
        # Bellman-Ford from src (1-based nodes, 0-based matrix).
        inf = float("inf")
        d = [inf] * (n + 1)
        d[src] = 0.0
        neg_cycle = False
        for _ in range(n - 1):
            changed = False
            for u in range(1, n + 1):
                if d[u] == inf:
                    continue
                for v in range(1, n + 1):
                    if u == v:
                        continue
                    w = problem.weights[u - 1][v - 1]
                    if w == 0:
                        continue  # no arc
                    if d[u] + w < d[v] - 1e-12:
                        d[v] = d[u] + w
                        changed = True
            if not changed:
                break
        else:
            # The loop ran all n-1 rounds: one extra sweep -- any
            # improvement means a negative cycle is reachable, so
            # no shortest distance exists.
            for u in range(1, n + 1):
                if d[u] == inf:
                    continue
                for v in range(1, n + 1):
                    if u == v:
                        continue
                    w = problem.weights[u - 1][v - 1]
                    if w != 0 and d[u] + w < d[v] - 1e-12:
                        neg_cycle = True
                        break
                if neg_cycle:
                    break
        if neg_cycle:
            errors.append(f"negative cycle reachable from {src} "
                          f"-- shortest distance undefined")
        elif d[dst] == inf:
            errors.append(f"no path from {src} to {dst} in the problem")
        elif abs(dist_printed - d[dst]) > tol:
            errors.append(f"distance: printed {dist_printed}, "
                          f"recomputed {d[dst]:.2f}")
    if route[0] != src:
        errors.append(f"route starts at {route[0]}, expected {src}")
    if route[-1] != dst:
        errors.append(f"route ends at {route[-1]}, expected {dst}")
    if len(set(route)) != len(route):
        errors.append(f"route repeats a node: {route}")
    bad_nodes = [x for x in route if not (1 <= x <= n)]
    if bad_nodes:
        errors.append(f"route nodes outside 1..{n}: {bad_nodes}")
    else:
        total = 0.0
        for a, b in zip(route, route[1:]):
            w = problem.weights[a - 1][b - 1]
            if a != b and w == 0:
                errors.append(f"route step {a}->{b} is not an arc")
            total += w
        if abs(total - dist_printed) > tol:
            errors.append(f"route weights sum to {total:.2f}, printed "
                          f"distance {dist_printed}")
    if errors:
        raise ValueError("shortest validation failed: "
                         + "; ".join(errors))


def _edmonds_karp(cap: list[list[float]], src: int, dst: int) -> float:
    """Max-flow value by Edmonds-Karp (BFS augmenting paths).

    Independent of TORA's code. cap is the n x n capacity matrix
    (0-based, directed arcs; 0 = no arc). src/dst are 0-based.
    """
    n = len(cap)
    res = [[float(cap[i][j]) for j in range(n)] for i in range(n)]
    flow = 0.0
    while True:
        parent = [-1] * n
        parent[src] = src
        queue = [src]
        for u in queue:
            if parent[dst] >= 0:
                break
            for v in range(n):
                if parent[v] < 0 and res[u][v] > 1e-12:
                    parent[v] = u
                    queue.append(v)
        if parent[dst] < 0:
            break
        bottleneck = float("inf")
        v = dst
        while v != src:
            bottleneck = min(bottleneck, res[parent[v]][v])
            v = parent[v]
        v = dst
        while v != src:
            res[parent[v]][v] -= bottleneck
            res[v][parent[v]] += bottleneck
            v = parent[v]
        flow += bottleneck
    return flow


def parse_flow_print_output(text: str) -> dict:
    """Parse TORA's MAXIMUM FLOW print file.

    Real sample: NETWORK-FLOW-SOLVE4 (run 46783803452, 412 bytes):
        MAXIMUM FLOW -- OUTPUT SUMMARY
        Title: Flow 4
        Maximum flow in network =14.00  (solution completed in  3 itertions)
                  N1:0.00 N2:0.00 N3:0.00 N4:0.00
         N1:0.00            4.00   10.00       0
         N2:0.00       0               0    4.00
         N3:0.00       0       0           10.00
         N4:0.00       0       0       0
    ("itertions" is TORA's own typo.) The print spells it
    MAXIMUM FLOW, not MAXIMAL FLOW, and the value label is
    "Maximum flow in network =". Each data row is "Ni:<diag>"
    followed by the n-1 off-diagonal flows -- the label's colon
    value IS the diagonal i->i flow (0). The header row carries
    several "N<k>:" labels and is excluded by requiring exactly
    one such label per data row. Returns {"status", "value",
    "flows", "raw_text"} or {"status": "unknown", "raw_text"}
    when the header/value/matrix is missing.
    """
    result: dict = {"status": "unknown", "raw_text": text}
    if not text:
        return result
    if "MAXIMUM FLOW -- OUTPUT SUMMARY" not in text:
        return result
    m = re.search(r"Maximum flow in network\s*=\s*"
                  r"(-?\d+(?:\.\d+)?)", text)
    if m is None:
        return result
    rows: dict[int, list[float]] = {}
    for line in text.splitlines():
        if len(re.findall(r"N\d+:", line)) != 1:
            continue
        row = re.match(r"\s*N(\d+):(-?\d+(?:\.\d+)?)\s*(.*)$", line)
        if not row:
            continue
        vals = [float(row.group(2))]
        vals += [float(x) for x in
                 re.findall(r"-?\d+(?:\.\d+)?", row.group(3))]
        rows[int(row.group(1))] = vals
    if not rows:
        return result
    nodes = sorted(rows)
    if nodes != list(range(1, len(nodes) + 1)):
        return result
    flows = [rows[i] for i in nodes]
    if any(len(r) != len(flows) for r in flows):
        return result
    return {"status": "optimal", "value": float(m.group(1)),
            "flows": flows, "raw_text": text}


def validate_flow(problem, solution: dict, tol: float = 0.01) -> None:
    """Check TORA's printed max flow with Edmonds-Karp.

    Recomputes the max-flow value independently, then checks the
    printed value, that no arc carries more than its capacity,
    that no flow exists where the capacity is 0, flow
    conservation at every intermediate node, and that the source
    outflow and the sink inflow both equal the printed value.
    Source is N1, sink is Nn (TORA's Flow output screen offers
    no source/sink selection). Any failure raises ValueError
    naming the check.
    """
    errors = []
    n = len(problem.weights)
    value = solution.get("value")
    flows = solution.get("flows")
    if value is None:
        errors.append("no max-flow value in the printed output")
    if not flows:
        errors.append("no flow matrix in the printed output")
    if errors:
        raise ValueError("flow validation failed: " + "; ".join(errors))
    if len(flows) != n or any(len(r) != n for r in flows):
        errors.append(f"flow matrix is {len(flows)}x"
                      f"{len(flows[0]) if flows else 0}, problem has "
                      f"{n} nodes")
        raise ValueError("flow validation failed: " + "; ".join(errors))
    maxflow = _edmonds_karp(problem.weights, 0, n - 1)
    if value is not None and abs(value - maxflow) > tol:
        errors.append(f"max flow: printed {value}, recomputed "
                      f"{maxflow:.2f}")
    cap = problem.weights
    for i in range(n):
        for j in range(n):
            f = flows[i][j]
            if f < -tol:
                errors.append(f"arc {i + 1}->{j + 1}: negative flow {f}")
            elif f > cap[i][j] + tol:
                errors.append(f"arc {i + 1}->{j + 1}: flow {f} exceeds "
                              f"capacity {cap[i][j]}")
            if cap[i][j] == 0 and abs(f) > tol:
                errors.append(f"arc {i + 1}->{j + 1}: flow {f} where "
                              f"capacity is 0 (no arc)")
    for k in range(1, n - 1):
        inflow = sum(flows[i][k] for i in range(n))
        outflow = sum(flows[k][j] for j in range(n))
        if abs(inflow - outflow) > tol:
            errors.append(f"node N{k + 1}: inflow {inflow:.2f} != "
                          f"outflow {outflow:.2f} (conservation)")
    if n > 1:
        out_src = sum(flows[0][j] for j in range(n))
        in_sink = sum(flows[i][n - 1] for i in range(n))
        if value is not None and abs(out_src - value) > tol:
            errors.append(f"source outflow {out_src:.2f} != printed "
                          f"value {value}")
        if value is not None and abs(in_sink - value) > tol:
            errors.append(f"sink inflow {in_sink:.2f} != printed "
                          f"value {value}")
    if errors:
        raise ValueError("flow validation failed: " + "; ".join(errors))


def parse_queuing_print_output(text: str) -> dict:
    """Parse TORA's QUEUEING OUTPUT ANALYSIS print file.

    Proven on the REAL round-14 print (run 46779693844, M/M/1 with
    "infinity" limits: "Scenario 1-- (M/M/1):(GD/infinity/infinity)",
    Ls 2.000, Lq 1.33333, Ws 1.000, Wq 0.66667) and the round-4
    finite print (100/100: Ls 98.50, Lq 97.50, Ws 32.83, Wq 32.50).

    The metric labels are mangled/interleaved by the FlexGrid's
    letter-by-letter rendering: "Lambda", "Lambda eff", "Ls" and
    "Ws" print cleanly on one line, but "Mu", "Rho/c", "Lq" and
    "Wq" are split across lines ("M0" / "u0" / " = 3.00000") --
    so those four are read by scanning forward from the preceding
    clean line for the next line carrying "=". The Pn table prints
    two (n, Pn, cum) triples per line; it is parsed only from the
    lines after the Wq value, where no other numbers live.
    Returns {"status": "optimal", ...} or {"status": "unknown",
    "raw_text": text} when the header/metrics are missing.
    """
    if "QUEUEING OUTPUT ANALYSIS" not in text:
        return {"status": "unknown", "raw_text": text}
    m = re.search(
        r"Scenario\s+(\d+)--\s*\(([^)]+)\):\(GD/([^/]+)/([^)]+)\)", text)
    if m is None:
        return {"status": "unknown", "raw_text": text}
    lines = text.splitlines()

    def _clean(pat: str):
        for ln in lines:
            found = re.search(pat + r"\s*=\s*(-?\d+(?:\.\d+)?)", ln)
            if found:
                return float(found.group(1))
        return None

    def _after(anchor_pat: str):
        """Value on the first '=' line after the anchor line."""
        for i, ln in enumerate(lines):
            if re.search(anchor_pat, ln):
                for j in range(i + 1, len(lines)):
                    found = re.search(r"=\s*(-?\d+(?:\.\d+)?)",
                                      lines[j])
                    if found:
                        return float(found.group(1)), j
                return None, None
        return None, None

    lam = _clean(r"Lambda(?!\s*eff)")
    lam_eff = _clean(r"Lambda eff")
    ls = _clean(r"Ls")
    ws = _clean(r"Ws")
    # Mangled labels: the value sits on a later "=" line.
    mu, _ = _after(r"Lambda\s*=")
    rho, _ = _after(r"Lambda eff\s*=")
    lq, _ = _after(r"Ls\s*=")
    wq, wq_idx = _after(r"Ws\s*=")
    vals = {"lambda": lam, "mu": mu, "lambda_eff": lam_eff, "rho": rho,
            "ls": ls, "lq": lq, "ws": ws, "wq": wq}
    if any(v is None for v in vals.values()):
        return {"status": "unknown", "raw_text": text, **vals}
    # Pn table: triples (n, Pn, cumulative) in the lines after Wq.
    pn: dict[int, float] = {}
    pn_cum: dict[int, float] = {}
    tail = "\n".join(lines[wq_idx + 1:]) if wq_idx is not None else ""
    for n_s, p_s, c_s in re.findall(
            r"(\d+)\s+(\d+\.\d+)\s+(\d+\.\d+)", tail):
        pn[int(n_s)] = float(p_s)
        pn_cum[int(n_s)] = float(c_s)
    return {"status": "optimal",
            "scenario": int(m.group(1)), "model": m.group(2),
            "system_limit": m.group(3).strip(),
            "source_limit": m.group(4).strip(),
            **vals, "pn": pn, "pn_cum": pn_cum, "raw_text": text}


def _queue_birth_death(lam: float, mu: float, c: int,
                       K: float, N: float) -> dict:
    """Steady-state metrics of an M/M/c/K/N queue from first
    principles (birth-death chain), independent of TORA's code.

    K = system capacity (inf = unbounded), N = source population
    (inf = open arrivals). State n: birth rate lam*(N-n) [lam when
    N is inf], death rate min(n, c)*mu. a_n = P_n / P_0 is built
    iteratively (no factorials): a_n = a_{n-1} * birth / death.
    lam_eff = sum over states where arrivals are accepted
    (n < K and n < N) of birth_rate(n) * P_n.
    """
    rho_offered = lam / (mu * c)
    if math.isinf(K) and math.isinf(N) and rho_offered >= 1:
        raise ValueError("no steady state: lambda >= mu*c with "
                         "infinite system and infinite source")
    max_n = None
    if math.isfinite(K) and math.isfinite(N):
        max_n = int(min(K, N))
    elif math.isfinite(K):
        max_n = int(K)
    elif math.isfinite(N):
        max_n = int(N)
    a = [1.0]
    n = 0
    while True:
        n += 1
        if max_n is not None and n > max_n:
            break
        if n > 20000:
            break
        birth = lam * (N - (n - 1)) if math.isfinite(N) else lam
        death = min(n, c) * mu
        a.append(a[-1] * birth / death)
        if max_n is None and n > c and a[-1] < 1e-13 * sum(a):
            break
    total = sum(a)
    p = [x / total for x in a]
    ls = sum(i * p[i] for i in range(len(p)))
    lq = sum((i - c) * p[i] for i in range(c + 1, len(p)))
    lam_eff = 0.0
    for i, pi in enumerate(p):
        if (math.isinf(K) or i < K) and (math.isinf(N) or i < N):
            rate = lam * (N - i) if math.isfinite(N) else lam
            lam_eff += rate * pi
    if lam_eff <= 0:
        raise ValueError("no steady state: effective arrival rate "
                         "is zero")
    return {"lambda_eff": lam_eff, "rho": rho_offered, "ls": ls,
            "lq": lq, "ws": ls / lam_eff, "wq": lq / lam_eff,
            "p0": p[0], "p1": p[1] if len(p) > 1 else 0.0}


def _queue_limit(value) -> float:
    """A Queuing limit as a number: \"infinity\" (or inf) -> inf,
    \"\" -> 0.0 (TORA reads an empty limit as 0), else float."""
    if isinstance(value, str) and value.strip().lower() == "infinity":
        return math.inf
    if value == float("inf"):
        return math.inf
    if value == "":
        return 0.0
    return float(value)


def validate_queuing(problem, solution: dict, tol: float = 0.01) -> None:
    """Validate TORA's printed queuing metrics against an
    independent birth-death recompute (see _queue_birth_death).

    Checks, for the printed scenario (1-based): lambda_eff, rho
    (= lambda/(mu*c)), Ls, Lq, Ws, Wq within tol, and the Pn
    table's P0/P1 within 0.001. Works for every limit combination
    -- open M/M/c, finite system M/M/c/K, finite source
    (machine-repairman), and both finite -- because the recompute
    is the general M/M/c/K/N chain, not a special case. Raises
    ValueError naming the failed check.
    """
    errors: list[str] = []
    scen_no = solution.get("scenario", 1)
    try:
        sc = problem.scenarios[scen_no - 1]
    except (IndexError, TypeError):
        raise ValueError(f"queuing validation failed: no scenario "
                         f"{scen_no} in the problem")
    lam, mu, servers = float(sc[0]), float(sc[1]), int(sc[2])
    try:
        K = _queue_limit(sc[3])
        N = _queue_limit(sc[4])
    except (TypeError, ValueError):
        raise ValueError("queuing validation failed: limits must be "
                         "numbers or \"infinity\"")
    try:
        expect = _queue_birth_death(lam, mu, servers, K, N)
    except ValueError as e:
        raise ValueError(f"queuing validation failed: {e}")
    for key in ("lambda_eff", "rho", "ls", "lq", "ws", "wq"):
        got = solution.get(key)
        if got is None:
            errors.append(f"missing printed {key}")
            continue
        if abs(got - expect[key]) > tol:
            errors.append(f"{key}: printed {got}, recomputed "
                          f"{expect[key]:.5f}")
    pn = solution.get("pn") or {}
    for n, key in ((0, "p0"), (1, "p1")):
        if n in pn and abs(pn[n] - expect[key]) > 0.001:
            errors.append(f"P{n}: printed {pn[n]}, recomputed "
                          f"{expect[key]:.5f}")
    if errors:
        raise ValueError("queuing validation failed: " + "; ".join(errors))


def validate_solution(problem: LPProblem, solution: dict,
                      tol: float = 0.01) -> None:
    """Check TORA's printed numbers against the problem — fail loudly.

    This does NOT solve anything: it only proves the numbers read
    from the print file are self-consistent with the problem that
    was sent in. z must equal sum(c_i * x_i), every constraint must
    hold (within tol), every variable must sit inside its bounds.
    Any failure raises ValueError naming the check — a misread must
    never reach the user as a confident answer.
    """
    problem._defaults()
    errors = []
    variables = solution.get("variables", {})
    objective = solution.get("objective_value")
    if objective is None:
        errors.append("no objective value in the printed output")
    if set(variables) != set(problem.var_names):
        errors.append(
            f"variables {sorted(variables)} != problem vars "
            f"{sorted(problem.var_names)}")
    xs = [variables.get(name, 0.0) for name in problem.var_names]
    if objective is not None:
        z_calc = sum(c * x for c, x in zip(problem.objective, xs))
        z_tol = max(tol, 1e-6 * abs(z_calc))
        if abs(z_calc - objective) > z_tol:
            errors.append(
                f"objective mismatch: printed z={objective}, "
                f"sum(c*x)={z_calc:.4f}")
    for i, con in enumerate(problem.constraints):
        lhs = sum(a * x for a, x in zip(con.coeffs, xs))
        if con.sense == "<=" and lhs > con.rhs + tol:
            errors.append(f"constraint {i + 1} violated: "
                          f"{lhs:.4f} <= {con.rhs}")
        elif con.sense == ">=" and lhs < con.rhs - tol:
            errors.append(f"constraint {i + 1} violated: "
                          f"{lhs:.4f} >= {con.rhs}")
        elif con.sense == "=" and abs(lhs - con.rhs) > tol:
            errors.append(f"constraint {i + 1} violated: "
                          f"{lhs:.4f} = {con.rhs}")
    for name, x, lo, hi in zip(problem.var_names, xs,
                               problem.lower_bounds or [],
                               problem.upper_bounds or []):
        if x < lo - tol:
            errors.append(f"{name}={x} below lower bound {lo}")
        if hi != "infinity":
            try:
                if x > float(hi) + tol:
                    errors.append(f"{name}={x} above upper bound {hi}")
            except (TypeError, ValueError):
                pass
    if errors:
        raise ValueError("solution validation failed: " + "; ".join(errors))


def _default_log(*args) -> None:
    """Driver log goes to STDERR, never stdout.

    The MCP server speaks JSON-RPC on stdout; a single stray print
    there corrupts the stream for strict clients (observed 2026-12-01:
    "wrote problem file: ..." broke the client's JSON-RPC parse).
    The CLI also prints its own JSON to stdout, so driver chatter
    belongs on stderr everywhere.
    """
    print(*args, file=sys.stderr)


class ToraDriver:
    """Drive real TORA.exe on Windows. File writing works everywhere."""

    def __init__(self, tora_path: str | None = None, workdir: str | None = None,
                 log=_default_log):
        self.tora_path = tora_path or find_tora()
        self.workdir = workdir or os.getcwd()
        self.log = log
        self.proc: subprocess.Popen | None = None
        self._file_printer_ready = False
        # Speed round 7: background warm-up. The printer setup costs
        # ~6.8 s on the cold first solve (trace run 46803737435) --
        # starting it here lets it overlap the ~10 s of GUI work
        # (launch + menu + file open + solve) before the print step
        # needs the printer. Single-flight per txt path: only the
        # first driver starts a thread; later drivers (the MCP
        # server builds a fresh driver per tool call) wait on the
        # same flight event in _setup_file_printer(). Windows only;
        # on Linux no thread is started and the sync path is
        # unchanged. Daemon thread -- it never blocks process exit.
        if is_windows():
            txt_path = os.path.join(self.workdir, "tora-out.txt")
            with _PRINTER_SETUP_LOCK:
                flight = _PRINTER_SETUP_FLIGHTS.get(txt_path)
                start_thread = flight is None
                if start_thread:
                    _PRINTER_SETUP_FLIGHTS[txt_path] = {
                        "event": threading.Event(),
                        "ok": None, "detail": ""}
            if start_thread:
                threading.Thread(target=self._background_warmup,
                                 name="tora-warmup",
                                 daemon=True).start()

    # -- file part (works on any platform) -------------------------------
    def write_problem(self, problem: LPProblem, filename: str) -> str:
        path = os.path.join(self.workdir, filename)
        problem.to_file(path)
        self.log(f"wrote problem file: {path}")
        return path

    # -- Windows-only part ----------------------------------------------
    def _require_windows(self) -> None:
        if not is_windows():
            raise ToraWindowsOnlyError(
                "TORA.exe is a Windows GUI app; GUI driving needs Windows. "
                "Use write_problem() to produce the problem file on Linux, "
                "then run it on the Windows machine where TORA is installed."
            )

    def _require_tora(self) -> str:
        self._require_windows()
        if not self.tora_path or not os.path.isfile(self.tora_path):
            raise ToraNotFoundError(
                f"tora.exe not found (checked: {self.tora_path or DEFAULT_TORA_PATHS}). "
                "Install TORA (folder vbTora98) or set TORA_EXE / pass tora_path."
            )
        return self.tora_path

    def _pywinauto(self):
        try:
            from pywinauto import Application  # lazy: Windows-only package
        except ImportError as e:
            raise ToraError(
                "pywinauto is not installed. On the Windows machine: "
                "pip install pywinauto"
            ) from e
        # SPEED (fix 1): pywinauto's default Timings add hidden
        # sleeps after every click/menu/keypress and poll for
        # windows every 0.5 s; Timings.fast() zeroes the
        # after-* waits and is part of the bound experiment that
        # proved 31.8 s (run 46793719270). The driver's own waits
        # below are explicit readiness polls, not blind sleeps.
        try:
            from pywinauto.timings import Timings
            Timings.fast()
        except Exception:
            pass
        return Application

    def launch(self, timeout: float = 30.0):
        """Start TORA.exe and wait for its main menu window."""
        exe = self._require_tora()
        Application = self._pywinauto()
        self.log(f"launching: {exe}")
        self.proc = subprocess.Popen([exe], cwd=os.path.dirname(exe))
        app = Application(backend="uia").connect(
            process=self.proc.pid, timeout=timeout)
        try:
            main = app.window(title_re=f".*{re.escape(MAIN_MENU_TITLE)}.*")
            main.wait("visible", timeout=timeout)
        except Exception as e:
            raise ToraGuiStepError(
                "launch/wait-main-menu",
                f"main window did not appear in {timeout}s: {e}") from e
        self.log("main menu visible")
        return app

    def solve_lp_file(self, problem_path: str, timeout: float = 120.0,
                      stop_at_output: bool = False,
                      stop_at_input: bool = False,
                      module: str | None = None,
                      validate: bool = True,
                      solve_mode: str = "lp",
                      submodule: str | None = None,
                      from_node: int = 1,
                      to_node: int | None = None) -> dict:
        """Full flow for one LP problem file. Returns parsed solution.

        With stop_at_output=True the flow stops on the output screen
        (after clicking All Iterations) and returns the live handles
        {"status": "at-output-screen", "app": ..., "form": ...} WITHOUT
        closing TORA, so a probe can experiment on the output screen
        (print-to-file, clipboard). The caller must close the driver.
        With stop_at_input=True the flow stops earlier, on the input
        screen right after the file loads (grid visible), returning
        {"status": "at-input-screen", ...} — for black-box probes that
        only need to see how TORA lays a file out in its input grid
        (e.g. the Transportation 2x2 layout probe). The caller must
        close the driver.
        With module set (e.g. "Transportation model") the driver
        elects that module from the MainMenu before opening the file:
        the reader validates L1 against the ELECTED module at open
        time, and a 4000 file opened while LP is elected gets the
        "Target file does not match format of elected TORA module"
        warning (transport-grid run 46682882071). LP flows pass
        module=None, and _solve_lp_file_open elects LP_MENU_TEXT
        explicitly for them (round 7b: the radios are not
        enumerable until a module is elected -- "LP is the default
        elected module" only describes the reader's format default).
        With validate=False the printed numbers are returned WITHOUT
        the z = c.x + feasibility check — the black-box format
        experiment needs that, because a variant that changes the
        problem legitimately returns a different solution.
        solve_mode "ip" (FASE-3-INTEGER §7): after "Solve Problem"
        the B&B runs directly — no Algebraic / Final solution /
        Iterations submenu exists for IP — so those clicks are
        skipped and the flow goes straight to the output screen.
        Validation then parses the file as IPProblem.
        """
        self._require_windows()
        app = self.launch()
        try:
            return self._solve_lp_file_open(app, problem_path, timeout,
                                            stop_at_output, stop_at_input,
                                            module, validate, solve_mode,
                                            submodule, from_node, to_node)
        finally:
            if not stop_at_output and not stop_at_input:
                self.close()

    def _dismiss_splash(self, main) -> None:
        """Click the splash form's "Click Here" button, if present.

        TORA 2006 starts on a splash form (title "TORA", one
        ThunderRT6CommandButton "Click Here", HMENU 0x0) that never
        closes on its own. UIA first: the run-5 timeout dump proves UIA
        DOES see the button (auto_id="1", rect 451,630-572,651) — the
        earlier empty dump_tree() was misleading. Win32 second, with the
        VB6 class name: the first attempt (run 5) used control_type
        "Button" on the win32 backend, which does not match the class
        ThunderRT6CommandButton, so the wait timed out. If neither
        works, log and continue.
        """
        tried = []
        try:
            btn = main.child_window(title="Click Here",
                                    control_type="Button")
            btn.wait("exists", timeout=5)
            btn.click_input()
            self.log("clicked splash 'Click Here' (UIA)")
            # Wait for the REAL menu form (HMENU != 0; the splash
            # has HMENU 0x0) instead of a blind 2 s sleep.
            self._wait_for(self._win32_menu_form, timeout=5.0,
                           label="splash/real-menu-form",
                           raise_on_timeout=False)
            return
        except Exception as e:
            tried.append(f"UIA: {e!r}")
        try:
            from pywinauto import Application as App32
            app32 = App32(backend="win32").connect(
                process=self.proc.pid, timeout=10)
            win32_main = app32.window(
                title_re=f".*{re.escape(MAIN_MENU_TITLE)}.*")
            win32_main.wait("visible", timeout=10)
            btn = win32_main.child_window(
                title="Click Here",
                class_name="ThunderRT6CommandButton")
            btn.wait("exists", timeout=5)
            try:
                btn.click_input()
            except Exception:
                btn.click()  # BM_CLICK fallback, no coordinates needed
            self.log("clicked splash 'Click Here' (win32)")
            self._wait_for(self._win32_menu_form, timeout=5.0,
                           label="splash/real-menu-form",
                           raise_on_timeout=False)
            return
        except Exception as e:
            tried.append(f"win32: {e!r}")
        self.log(f"splash button not clicked ({'; '.join(tried)}); continuing")

    def _log_process_windows(self) -> None:
        """Log every top-level window of the TORA process with its HMENU.

        Pure win32 (pywin32); used after the splash so the log shows
        which window is the real menu form. Never raises.
        """
        try:
            import win32gui
            import win32process
            wins = []

            def cb(hwnd, _):
                if not win32gui.IsWindowVisible(hwnd):
                    return
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid == self.proc.pid:
                    wins.append((hwnd, win32gui.GetWindowText(hwnd),
                                 win32gui.GetClassName(hwnd),
                                 win32gui.GetMenu(hwnd)))

            win32gui.EnumWindows(cb, None)
            for hwnd, title, cls, hmenu in wins:
                self.log(f"proc window hwnd={hwnd:#x} class={cls!r} "
                         f"title={title!r} HMENU={hmenu:#x}")
            if not wins:
                self.log("no visible top-level windows for TORA process")
        except Exception as e:
            self.log(f"process-window enumeration failed: {e!r}")

    # -- fast readiness primitives (SPEED fixes 1, 4, 5) ---------------
    # pywinauto's exists(timeout=N) / wait() burn the whole timeout
    # in one COM call whenever the window is absent, and every
    # child_window resolution walks the UIA tree of a form with
    # ~50 hidden frames. The helpers below use raw win32
    # enumeration instead: one EnumWindows / EnumChildWindows pass
    # costs milliseconds, so polling at 100 ms is cheap and returns
    # the moment the condition is true.

    def _hwnd(self, wrapper):
        """HWND of a pywinauto wrapper (UIA element_info or win32 handle)."""
        try:
            h = wrapper.element_info.handle
            if h:
                return h
        except Exception:
            pass
        try:
            return wrapper.handle
        except Exception:
            return None

    def _wait_for(self, fn, timeout: float, interval: float = 0.1,
                  label: str = "condition",
                  raise_on_timeout: bool = True):
        """Poll fn() until truthy; return its value, or None / raise on timeout.

        fn() runs immediately, then every `interval` seconds.
        Exceptions from fn() are swallowed until the deadline (a
        control that does not exist yet raises on every poll) and
        reported only if the wait times out.
        """
        deadline = time.monotonic() + timeout
        last_exc: Exception | None = None
        while True:
            try:
                value = fn()
                if value:
                    return value
            except Exception as e:  # noqa: BLE001
                last_exc = e
            if time.monotonic() >= deadline:
                if raise_on_timeout:
                    raise ToraGuiStepError(
                        label,
                        f"not ready after {timeout}s"
                        + (f": {last_exc!r}" if last_exc is not None
                           else ""))
                return None
            time.sleep(interval)

    def _wait_idle(self, hwnd, timeout: float = 5.0) -> bool:
        """True when the window's UI thread is pumping messages.

        SendMessageTimeout(WM_NULL, SMTO_ABORTIFHUNG) is the best
        "idle" signal for a single-threaded VB6 app (Opus §2). The
        call returns in milliseconds when the thread is pumping;
        when the thread is hung it takes the full timeout, so the
        ELAPSED time (not the return value, which is 0 for WM_NULL
        either way) is the signal. False means "still busy after
        `timeout`" -- the caller decides whether that is fatal.

        Polling with a 500 ms cap per call: one long SendMessageTimeout
        blocked the FULL timeout when the thread was busy (measured:
        5 s burn after ESC with a menu popup open). Short capped
        probes return the moment the thread is idle and bound the
        worst case to the budget.
        """
        if not hwnd:
            return False
        try:
            import win32gui
        except ImportError:
            return False
        deadline = time.monotonic() + timeout
        while True:
            start = time.monotonic()
            try:
                win32gui.SendMessageTimeout(hwnd, 0x0000, 0, 0, 0x0002, 500)
            except Exception:
                return False
            if (time.monotonic() - start) < 0.45:
                return True
            if time.monotonic() >= deadline:
                return False

    def _wait_form_idle(self, wrapper, timeout: float = 5.0) -> None:
        """Idle-wait on a wrapper's window; log (never raise) if busy."""
        hwnd = self._hwnd(wrapper) if wrapper is not None else None
        if hwnd and not self._wait_idle(hwnd, timeout):
            self.log(f"form hwnd={hwnd:#x} still busy after {timeout}s; "
                     "continuing anyway")

    def _poll_uia_exists(self, win, title, control_type,
                         timeout: float = 3.0, found_index: int = 0) -> bool:
        """Poll a UIA child until it exists (or timeout); True if found.

        A bounded readiness poll for menu items only UIA can see
        (VB6 popup items are not win32 windows). Returns False
        instead of raising -- the caller logs and takes its
        fallback path, exactly as the old blind sleep + log did.
        """
        def probe():
            try:
                return win.child_window(
                    title=title, control_type=control_type,
                    found_index=found_index).exists(timeout=0)
            except Exception:
                return False

        return bool(self._wait_for(probe, timeout, label="uia exists",
                                   raise_on_timeout=False))

    def _win32_top_windows(self):
        """[(hwnd, title, class)] visible top-level windows of the TORA pid."""
        try:
            import win32gui
            import win32process
        except ImportError:
            return []
        pid = self.proc.pid if self.proc is not None else None
        out: list[tuple[int, str, str]] = []

        def cb(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                _, wpid = win32process.GetWindowThreadProcessId(hwnd)
                if pid is not None and wpid != pid:
                    return
                out.append((hwnd, win32gui.GetWindowText(hwnd),
                            win32gui.GetClassName(hwnd)))
            except Exception:
                pass

        try:
            win32gui.EnumWindows(cb, None)
        except Exception:
            pass
        return out

    def _win32_find_top(self, title: str | None = None,
                        title_re: str | None = None,
                        class_name: str | None = None,
                        timeout: float = 0.0,
                        interval: float = 0.1):
        """Poll for a top-level TORA window matching; return hwnd or None."""
        pat = re.compile(title_re) if title_re else None

        def probe():
            for hwnd, text, cls in self._win32_top_windows():
                if class_name and cls != class_name:
                    continue
                if title is not None and _norm_win32_title(text) != _norm_win32_title(title):
                    continue
                if pat is not None and not pat.search(text):
                    continue
                return hwnd
            return None

        return self._wait_for(probe, timeout, interval,
                              label="win32 top-level window",
                              raise_on_timeout=False)

    def _win32_find_child(self, parent_hwnd, title: str | None = None,
                          title_re: str | None = None,
                          class_name: str | None = None,
                          timeout: float = 0.0,
                          interval: float = 0.1):
        """Poll for a descendant window of parent_hwnd matching; hwnd or None.

        Recursive descent: EnumChildWindows is direct-children only
        and VB6 controls often sit inside Frames, so a flat walk
        misses buttons/radios nested one level down. Titles are
        '&'-normalized (see _norm_win32_title).
        """
        pat = re.compile(title_re) if title_re else None

        def probe():
            for hwnd, cls, text in _win32_descendants(parent_hwnd):
                if class_name and cls != class_name:
                    continue
                if title is not None and _norm_win32_title(text) != _norm_win32_title(title):
                    continue
                if pat is not None and not pat.search(text):
                    continue
                return hwnd
            return None

        return self._wait_for(probe, timeout, interval,
                              label="win32 child window",
                              raise_on_timeout=False)

    def _win32_menu_form(self):
        """HWND of the visible TORA form that has a menu, or None.

        The splash form has HMENU 0x0; the real main menu has one.
        Used to tell the two apart without a blind sleep.
        """
        try:
            import win32gui
        except ImportError:
            return None
        for hwnd, title, cls in self._win32_top_windows():
            if cls != "ThunderRT6FormDC":
                continue
            if not title.startswith("TORA "):
                continue
            try:
                if win32gui.GetMenu(hwnd):
                    return hwnd
            except Exception:
                continue
        return None

    def _win32_menu_command(self, main_hwnd, path: list[str],
                            timeout: float = 5.0) -> bool:
        """Post WM_COMMAND for a menu path; True if the Open dialog appears.

        Walks the live HMENU tree (VB6 builds the whole menu at
        form load, so no popup needs opening first) and posts
        WM_COMMAND with the leaf item's ID -- exactly the message a
        real menu click generates, so TORA's own menu handler runs
        (same class of action as the BM_CLICK fallback: no patch,
        no injection, no calculation touched). The walk itself goes
        through ctypes user32 (_ctypes_menu_command_id): pywin32's
        GetMenuString raises AttributeError on the runner, so the
        win32 menu walk can never match through pywin32. PostMessage
        stays win32gui (proven). Returns False, and the caller falls
        back to the UIA menu path, when any level does not match or
        the Open dialog does not appear within `timeout`. Never raises.
        """
        try:
            import win32gui
        except ImportError:
            return False
        try:
            cmd_id, reason, level, items = _ctypes_menu_command_id(
                main_hwnd, path)
            if cmd_id is None:
                if reason == "no-menu":
                    self.log("WM_COMMAND: main form has no menu")
                elif reason == "not-in-menu":
                    self.log(f"WM_COMMAND: {path[level]!r} not in menu "
                             f"level {items!r} (path so far: {path})")
                elif reason == "leaf-not-submenu":
                    self.log(f"WM_COMMAND: {path[level]!r} is a leaf, not "
                             "a submenu; falling back to UIA menu path")
                elif reason == "no-command-id":
                    self.log(f"WM_COMMAND: no command id for path {path}")
                else:
                    self.log(f"WM_COMMAND: menu walk failed ({reason}) "
                             f"for path {path}")
                return False
            win32gui.PostMessage(main_hwnd, 0x0111, cmd_id, 0)  # WM_COMMAND
            self.log(f"WM_COMMAND posted id={cmd_id} for "
                     + " -> ".join(path))
            found = self._win32_find_top(title_re=".*Open.*",
                                         timeout=timeout)
            if found:
                self.log("WM_COMMAND: Open dialog appeared")
                return True
            self.log("WM_COMMAND: no Open dialog after "
                     f"{timeout}s; falling back to UIA menu path")
            return False
        except Exception as e:
            self.log(f"WM_COMMAND attempt failed: {e!r}")
            return False

    def _dump_identifiers(self, win, tag: str) -> None:
        """Write a window's control identifiers to a file + log the head.

        dump_tree() returns '' for VB6 forms, but
        print_control_identifiers() produces the rich tree (the same
        one pywinauto includes in exception details — e.g. the run-9
        File-popup dump). Written to bridge/dump-<tag>.txt (NOT
        workdir/.win-test — the artifact upload of that hidden dir never
        carried the files, so dumps were unreachable in runs 1-13) and
        logged (first 8000 chars) so the next failure is diagnosable
        from the log alone. Never raises.

        SPEED (fix 2): the dump itself is the cost -- writing the
        full tree to a file and then reading it back (the tree can
        be megabytes, and on stale wrappers the call burns seconds;
        profiling run 46793719270: 18.61 s of dumps per solve,
        10.05 s of it FAILED dumps producing no file). Gated behind
        TORA_DEBUG_DUMPS=1 (default OFF); a failed run that needs
        diagnosis is re-dispatched with the flag on.
        """
        if not _TORA_DEBUG_DUMPS:
            return
        try:
            path = os.path.join(os.path.dirname(self.workdir),
                                f"dump-{tag}.txt")
            win.print_control_identifiers(filename=path)
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception:
                text = ""
            self.log(f"identifiers {tag} ({path}): {text[:8000]}")
        except Exception as e:
            self.log(f"identifiers {tag} failed: {e!r}")

    def _solve_lp_submenu(self, grid, app) -> None:
        """LP-only solve submenu: Algebraic -> Final solution
        (fallback Iterations -> ALL/NEXT ITERATION). Raises
        ToraGuiStepError("solve/click-iterations") when neither
        path works. IP has no such submenu (B&B runs directly),
        so the caller skips this method for solve_mode="ip".
        """
        # 'Solve Problem' opens a submenu: Graphical / Algebraic
        # (run-22 dump). Choose Algebraic (simplex); the
        # ALL/NEXT ITERATION choice comes after it. UIA lists each
        # submenu item TWICE (once flat under the form, once nested
        # under the 'Solve Problem' dialog node — same rect), so
        # disambiguate with found_index=0 (run 23).
        try:
            grid.child_window(title="Algebraic",
                              control_type="MenuItem",
                              found_index=0).click_input()
            self.log("clicked Algebraic")
        except Exception as e_alg:
            self.log(f"Algebraic click failed: {e_alg!r}")
        self._wait_form_idle(grid)
        self._poll_uia_exists(grid, "Final solution", "MenuItem",
                              timeout=3.0)
        self._log_process_windows()
        self._dump_identifiers(grid, "after-algebraic")
        # Algebraic submenu: 'Final solution' / 'Iterations'
        # (run-24 dump). There is NO literal "ALL ITERATIONS" menu
        # item anywhere — the iteration choice hides under
        # 'Iterations'. 'Final solution' jumps straight to the
        # optimal solution, which is what the E2E test asserts,
        # so click it first.
        clicked_final = False
        try:
            grid.child_window(title="Final solution",
                              control_type="MenuItem",
                              found_index=0).click_input()
            self.log("clicked Final solution")
            clicked_final = True
        except Exception as e_fs:
            self.log(f"Final solution click failed: {e_fs!r}")
        self._wait_form_idle(grid)
        self._log_process_windows()
        self._dump_identifiers(grid, "after-final-solution")
        if not clicked_final:
            # Fallback: Iterations -> ALL ITERATIONS / NEXT ITERATION.
            try:
                grid.child_window(title="Iterations",
                                  control_type="MenuItem",
                                  found_index=0).click_input()
                self.log("clicked Iterations")
            except Exception as e_it:
                self.log(f"Iterations click failed: {e_it!r}")
            self._poll_uia_exists(grid, "ALL ITERATIONS", "MenuItem",
                                  timeout=3.0)
            self._dump_identifiers(grid, "after-iterations")
            clicked = None
            for label in ("ALL ITERATIONS", "NEXT ITERATION"):
                for ctype in ("MenuItem", "Button"):
                    try:
                        grid.child_window(title_re=f".*{label}.*",
                                          control_type=ctype,
                                          found_index=0).click_input()
                        self.log(f"clicked {label} ({ctype}, on input screen)")
                        clicked = label
                        break
                    except Exception:
                        continue
                if clicked:
                    break
                # The solve menu may be a separate top-level #32768 popup.
                try:
                    popup = app.window(class_name="#32768")
                    popup.child_window(title_re=f".*{label}.*",
                                       control_type="MenuItem").click_input()
                    self.log(f"clicked {label} (MenuItem, in #32768 popup)")
                    clicked = label
                    break
                except Exception:
                    continue
            if not clicked:
                raise ToraGuiStepError(
                    "solve/click-iterations",
                    "neither Final solution nor ALL/NEXT ITERATION "
                    "found after Algebraic; see after-algebraic dump")

    def _solve_transport_submenu(self, grid, app) -> None:
        """Transport solve submenu: 'Solve Problem' opens a submenu
        with 'Final solution' / 'Iterations' directly -- there is NO
        Graphical / Algebraic level (TRANS-SOLVE, run 46694175609;
        TRANS-SOLVE2, run 46695005779). Clicking 'Final solution'
        lands on the output screen directly (no 'Go To Output
        Screen' button to press)."""
        try:
            grid.child_window(title="Final solution",
                              control_type="MenuItem",
                              found_index=0).click_input()
            self.log("clicked Final solution (Transport)")
        except Exception as e_fs:
            self.log(f"Final solution click failed (Transport): {e_fs!r}")
        self._wait_form_idle(grid)
        self._log_process_windows()
        self._dump_identifiers(grid, "after-final-solution")

    def _solve_shortest_submenu(self, grid, app) -> None:
        """Shortest Route solve submenu: 'Solve Problem' (already
        clicked by the caller) opens a submenu with 'Shortest
        routes' / 'Iterations' (NETWORK-SHORTEST-SOLVE2, run
        46782593334). Clicking 'Shortest routes' goes STRAIGHT
        to the output-format screen -- the Dijkstra/Floyd pick
        one level deeper is NOT needed: the click lands on the
        Floyd path (the round-2 print header is FLOYD'S)."""
        clicked = False
        try:
            grid.child_window(title="Shortest routes",
                              control_type="MenuItem",
                              found_index=0).click_input()
            self.log("clicked Shortest routes (form MenuItem)")
            clicked = True
        except Exception as e_sr:
            self.log(f"Shortest routes click failed: {e_sr!r}")
        if not clicked:
            try:
                app.window(class_name="#32768").child_window(
                    title="Shortest routes",
                    control_type="MenuItem").click_input()
                self.log("clicked Shortest routes (#32768 popup)")
                clicked = True
            except Exception as e_pop:
                self.log(f"Shortest routes popup click failed: {e_pop!r}")
        self._wait_form_idle(grid)
        self._log_process_windows()
        self._dump_identifiers(grid, "after-shortest-routes")

    def _solve_game_submenu(self, grid, app) -> None:
        """Game solve submenu: 'Solve Problem' (already clicked by
        the caller) opens a SECOND menu with 'Graphical' /
        'LP-based' (FASE-3-GAME §5.2). Rounds 1-3 never picked a
        method -- the output screen had nothing to show and TORA
        exited (GAME-RECON, run 46772563550, proc_poll 0).
        'LP-based' is the general method (Graphical only works for
        2xn / mx2 games); one click goes to the output-format screen
        (GAME-SOLVE4, run 46773437829)."""
        try:
            grid.child_window(title="LP-based",
                              control_type="MenuItem",
                              found_index=0).click_input()
            self.log("clicked LP-based (Game)")
        except Exception as e_lp:
            self.log(f"LP-based click failed (Game): {e_lp!r}")
        self._wait_form_idle(grid)
        self._log_process_windows()
        self._dump_identifiers(grid, "after-lp-based")

    def _elect_module(self, app, main, module: str,
                      submodule: str | None) -> None:
        """Elect a module (MainMenu -> module item, then Escape).

        Load-bearing for non-LP modules: the reader validates L1
        against the ELECTED module at open time, so a 4000 file
        opened while LP is elected gets the "Target file does not
        match format of elected TORA module" warning
        (transport-grid run 46682882071). LP is the default
        elected module, so LP flows never call this. Raises
        ToraGuiStepError("solve/elect-module") on failure.

        SPEED round 7: this used to be the fallback after the
        (dead) Path A menu attempt; the trace (run 46803737435)
        proved Path A never opens the dialog, so election is now
        the FIRST step for non-LP modules instead of a fallback.
        """
        # Logged FIRST so the trace probe can bound the menu-nav/
        # elect step at the election's start (the "elected module"
        # line fires at its end).
        self.log(f"electing module {module!r}"
                 + (f" / {submodule!r}" if submodule else ""))
        try:
            main.child_window(title="MainMenu",
                              control_type="MenuItem").click_input()
            self.log("clicked MainMenu (module election)")
            self._wait_form_idle(main)
            elected = False
            for _attempt in range(2):
                try:
                    main.child_window(title=module,
                                      control_type="MenuItem",
                                      found_index=0).click_input()
                    elected = True
                    break
                except Exception:
                    # The MainMenu click may have toggled the
                    # popup shut (trans2: 0 items found);
                    # reopen it once and retry.
                    main.child_window(
                        title="MainMenu",
                        control_type="MenuItem").click_input()
                    self._wait_form_idle(main)
            if not elected:
                raise ToraGuiStepError(
                    "solve/elect-module",
                    f"module item {module!r} not found after "
                    "reopening the MainMenu popup")
            self.log(f"elected module {module!r}")
            self._wait_form_idle(main)
            if submodule is not None:
                try:
                    main.child_window(
                        title_re=f".*{re.escape(submodule)}.*",
                        control_type="MenuItem",
                        found_index=0).click_input()
                    self.log(f"clicked submodule matching "
                             f"{submodule!r} (election)")
                    self._wait_form_idle(main)
                    self._dump_identifiers(main, "after-submodule")
                except Exception as e_sub:
                    self.log(f"submodule click failed (election, "
                             f"non-fatal): {e_sub!r}")
            try:
                from pywinauto.keyboard import send_keys
                send_keys("{ESC}")
            except Exception:
                pass
            # Short budget: after ESC the popup closes
            # asynchronously; a full idle-wait would burn its
            # whole budget on a thread that is merely busy
            # closing it (measured 5 s). The next click's
            # resolution retries anyway.
            self._wait_form_idle(main, timeout=1.0)
            self._dump_identifiers(main, "after-module-elect")
        except ToraGuiStepError:
            raise
        except Exception as e_mod:
            raise ToraGuiStepError(
                "solve/elect-module",
                f"could not elect module {module!r}: {e_mod!r}"
                ) from e_mod

    def _solve_lp_file_open(self, app, problem_path: str, timeout: float,
                            stop_at_output: bool = False,
                            stop_at_input: bool = False,
                            module: str | None = None,
                            validate: bool = True,
                            solve_mode: str = "lp",
                            submodule: str | None = None,
                            from_node: int = 1,
                            to_node: int | None = None) -> dict:
        try:
            main = app.window(title_re=f".*{re.escape(MAIN_MENU_TITLE)}.*")
            self._wait_form_idle(main)  # let the menu bar settle after launch
            # SPLASH: TORA 2006 opens a splash form titled "TORA" with a
            # single "Click Here" button and NO menu; it does NOT close on
            # its own (diag_tora.py, run 46649842259: splash still present
            # at 5 s and 10 s, HMENU 0x0, one child ThunderRT6CommandButton
            # "Click Here"). Opus 5.5 hypothesis (a) CONFIRMED. The real
            # main menu appears only after the button is clicked. UIA sees
            # zero descendants of the splash (empty dump_tree), so the
            # button is clicked via the win32 backend (real HWNDs).
            self._dismiss_splash(main)
            # Re-resolve the main window: the splash may have closed and
            # the real menu form may be a different window. Match the
            # main form EXACTLY — 'TORA  ' (TWO trailing spaces); the
            # input screen is 'TORA ' (ONE), and a ".*TORA.*" regex
            # matches both. Run 13's Path B resolved to the input screen,
            # which has no radios, so the Label5 path never ran.
            main = app.window(title="TORA  ", class_name="ThunderRT6FormDC")
            try:
                main.wait("visible", timeout=10)
            except Exception as e:
                self.log(f"main window not visible after splash: {e!r}")
            self._log_process_windows()
            # Full dump of the main form BEFORE any menu click: the run-11
            # screenshot shows the LP "Select Input Mode" group on this
            # form already, so its radio titles are the key evidence.
            self._dump_identifiers(main, "main-form")
            # PATH A SKIPPED BY DESIGN (SPEED round 7, speed-trace
            # run 46803737435): the menu tree holds no "Select
            # Existing File" item (it is the Option2 radio, not a
            # menu item), WM_COMMAND posts nothing, the UIA menu
            # path fails searching for the missing item (~1.1 s of
            # untimed resolution), win32 menu_select lies, and the
            # 1.0 s verify poll always fails -- 6/6 trace solves
            # opened the dialog via Path B. The dead attempt cost
            # ~3.0 s per solve, so it is gone. ELECTION (the reader
            # validates L1 against the elected module) now runs
            # first, directly -- for EVERY module including LP
            # (round 7b: the radios are not enumerable until a
            # module is elected; LP elects LP_MENU_TEXT).
            menu_errors = ["Path A skipped by design (proven dead: "
                           "DIALOG-TRIGGER.md + speed-trace 46803737435)"]
            # ELECTION IS LOAD-BEARING FOR EVERY MODULE, INCLUDING
            # LP (round 7b, traces 46805446548 + 46806330003): the
            # menu form's option buttons are not enumerable until a
            # module is elected -- both LP runs without an election
            # failed Path B outright (no Option2 radio in the UIA
            # tree, no visible option button in win32, even after
            # a 5.0 s poll), while every LP run in history that
            # elected first (via Path A) found the radios. "LP is
            # the default elected module" only means the READER
            # defaults to the LP format, not that the radios are
            # shown. So LP elects "Linear Programming" explicitly.
            self._elect_module(app, main,
                               module or LP_MENU_TEXT, submodule)
            opened = False
            if not opened:
                # PATH B (RE-proven, DIALOG-TRIGGER.md): the file dialog
                # opens ONLY from a click on the Label5 text ("Scientific
                # Notation (N.NNNNeDD)") — a windowless VB6 label UIA
                # cannot see. Radios, Go, menus never touch the reader
                # (runs 1-12 proved it the hard way). Two corrections
                # from the RE: (1) the REAL existing-file radio is UIA
                # title "Option2" — runs 7-12 clicked 'Read Exisiting
                # file', which is the ENTER-NEW-PROBLEM radio (captions
                # crossed vs control names); (2) Label5 must be clicked
                # by absolute screen coordinates, computed at runtime
                # from the lower "Option1" (Scientific) radio's rect.
                # The gate in FUN_00434970 may evaluate differently per
                # radio, so try Option2 first, then 'Read Exisiting
                # file', and report both outcomes.
                try:
                    # Match the main form EXACTLY — 'TORA  ' (TWO trailing
                    # spaces); the input screen is 'TORA ' (ONE). Run 13's
                    # Path B resolved via ".*TORA.*" to the input screen
                    # (its errors name parent 'TORA '), which has no
                    # radios — the Label5 path never ran. Prove which
                    # window we got from the process-windows log first.
                    self._log_process_windows()
                    main = app.window(title="TORA  ",
                                      class_name="ThunderRT6FormDC")
                    main.wait("visible", timeout=10)
                    self.log(f"Path B main form: {main.element_info.name!r}")
                    from pywinauto.keyboard import send_keys
                    try:
                        send_keys("{ESC}")
                        # Short budget (see after-module-elect): the popup
                        # closes asynchronously; do not burn 5 s here.
                        self._wait_form_idle(main, timeout=1.0)
                    except Exception:
                        pass
                    # Re-resolve the main form BEFORE the radio click:
                    # the ESC/popup close can replace the form, and a
                    # stale wrapper makes click_input burn seconds
                    # re-searching the dead UIA tree (measured ~8 s
                    # of the 10.7 s Path B radio section in the
                    # round-5 e2e LP solve). The post-click re-resolve
                    # below stays as the refresh.
                    try:
                        main = app.window(title_re="^TORA ",
                                          class_name="ThunderRT6FormDC")
                        main.wait("visible", timeout=3)
                    except Exception:
                        pass
                    # Wait for the radios to exist (SPEED round 7b,
                    # trace 46805446548 run 1): on the cold first
                    # solve the menu form is visible ~0.3 s before
                    # its option buttons are enumerable -- both the
                    # win32 lookup and the UIA radio resolution
                    # failed at t=3.2 s, failing LP outright. LP is
                    # the only module without an election step, so
                    # it is the only one that reaches Path B this
                    # early. Poll up to 5.0 s; on timeout log and
                    # try the click anyway (the loop fails loudly
                    # with the step name if the radios never appear).
                    if not self._win32_wait_option_buttons(timeout=5.0):
                        self.log("no option buttons after 5.0 s; "
                                 "trying the radio click anyway")
                    # Label5 coords, computed BEFORE the radio click
                    # (round 7b): the option buttons exist on the
                    # pre-click form but are NOT enumerable after
                    # the click -- the post-click lookup failed on
                    # all 11 runs so far (6 old trace + 5 new) and
                    # burned a 2.0 s poll each time. One-shot
                    # enumeration now; the hardcoded (524, 324)
                    # fallback stays (it equals right+100/mid-y of
                    # the Scientific radio in every run dump).
                    _lb_hwnd, _lb_rects = (
                        self._win32_option_button_rects(timeout=0.0))
                    if _lb_rects:
                        _l, _lb_top, _lb_right, _lb_bottom = max(
                            _lb_rects, key=lambda r: r[1])
                        label5_x = _lb_right + 100
                        label5_y = (_lb_top + _lb_bottom) // 2
                        self.log(f"Label5 coords from live Option1 "
                                 f"rect: ({label5_x}, {label5_y})")
                    else:
                        label5_x, label5_y = 524, 324
                        self.log("Label5 coords: no option-button "
                                 "rects pre-click; using known (524, 324)")
                    dialog_found = False
                    for attempt_no, radio_title in (
                            (1, "Option2"),
                            (2, "Read Exisiting file")):
                        try:
                            radio = main.child_window(title=radio_title,
                                                      control_type="RadioButton")
                            # Win32 BM_CLICK first for attempt 1
                            # (Option2): one EnumChildWindows pass,
                            # where the UIA click_input burned ~10 s
                            # re-searching the dead tree on a cold run
                            # (round-5b e2e LP: 13.4 s radio section).
                            # Falls back to UIA when the rect match
                            # fails; attempt 2 keeps the UIA click
                            # (its radio's rect is not documented).
                            clicked_hwnd = (
                                self._win32_click_option2(main)
                                if attempt_no == 1 else None)
                            if clicked_hwnd is None:
                                radio.click_input()
                            # Fresh-hwnd idle wait (SPEED round 7):
                            # the radio click REPLACES the main form,
                            # so the pre-click `main` wrapper is stale
                            # and _wait_form_idle(main) burns 3.5 s
                            # resolving its dead UIA tree (speed-trace
                            # run 46803737435: the _wait_idle probe
                            # itself returns in 0.0 s -- the thread is
                            # idle; the cost is _hwnd() on the stale
                            # wrapper). Wait on a FRESH win32 hwnd
                            # instead: the clicked radio (same UI
                            # thread) or the current top-level form
                            # (the find polls up to 1.0 s, which also
                            # rides out the form replacement). When
                            # no form hwnd exists yet, skip the wait
                            # -- the re-resolve below retries anyway.
                            _idle_hwnd = (clicked_hwnd or
                                          self._win32_find_top(
                                              title_re="^TORA ",
                                              class_name="ThunderRT6FormDC",
                                              timeout=1.0))
                            if _idle_hwnd:
                                self._wait_idle(_idle_hwnd, timeout=1.0)
                            else:
                                self.log("post-radio idle wait skipped "
                                         "(no current form hwnd yet)")
                            # Selection check WITHOUT a re-find: the
                            # wrapper used for the click can go stale
                            # (run 13: is_selected raised
                            # ElementNotFoundError on it, burning a
                            # full 5 s resolution). BM_GETCHECK on the
                            # clicked HWND is instant.
                            try:
                                radio_hwnd = (clicked_hwnd
                                              or self._hwnd(radio))
                                import win32gui
                                sel = (bool(win32gui.SendMessage(
                                    radio_hwnd, 0x00F0, 0, 0))
                                    if radio_hwnd else "unknown (no hwnd)")
                            except Exception as e:
                                sel = f"unknown ({e!r})"
                            self.log(f"attempt {attempt_no}: radio '{radio_title}' "
                                     f"is_selected: {sel}")
                        except Exception as e_r:
                            self.log(f"attempt {attempt_no}: radio click failed: {e_r!r}")
                            continue
                        # The win32 poll below already proves the new
                        # form exists (0.22 s on the cold LP run,
                        # trace 46807111144). Do NOT wait on the
                        # wrapper with UIA: the wait burned 5.14 s
                        # even with a 1 s timeout -- the freshly
                        # swapped UIA tree is slow to search and the
                        # wait retries past its nominal timeout.
                        # Resolution happens lazily on next use
                        # (screenshot/dump tolerate failure, and the
                        # fill section re-resolves).
                        self._win32_find_top(
                            title_re="^TORA ",
                            class_name="ThunderRT6FormDC", timeout=3.0)
                        main = app.window(title_re="^TORA ",
                                          class_name="ThunderRT6FormDC")
                        # Label5 coords were computed BEFORE the radio
                        # click (round 7b) -- the option buttons are
                        # not enumerable after the click, so no
                        # lookup happens here anymore.
                        x, y = label5_x, label5_y
                        from pywinauto import mouse
                        # Posted mouse messages first (SPEED round 7):
                        # VB6 hit-tests its windowless labels itself,
                        # so WM_LBUTTONDOWN/UP posted to the form hwnd
                        # at the label's client coords normally fires
                        # Label5_Click -- no UIA mouse round trip.
                        # Falls back to mouse.click when posting is
                        # unavailable; the dialog poll below retries
                        # with a real mouse click if the post did not
                        # open the dialog.
                        posted = self._post_label5_click(None, x, y)
                        if not posted:
                            mouse.click(coords=(x, y))
                        self.log(f"attempt {attempt_no}: clicked Label5 at "
                                 f"screen ({x}, {y})"
                                 f" ({'posted' if posted else 'mouse.click'})")
                        self._log_process_windows()
                        self._dump_identifiers(main, f"after-label5-{attempt_no}")
                        try:
                            shot = os.path.join(os.path.dirname(self.workdir),
                                                f"screenshot-after-label5-{attempt_no}.png")
                            img = main.capture_as_image()
                            if img is not None:
                                img.save(shot)
                                self.log(f"after-Label5 screenshot saved: {shot}")
                        except Exception as e:
                            self.log(f"after-Label5 screenshot failed: {e!r}")
                        # Fast win32 poll (fix 4): the old sleep(2.0) +
                        # exists(timeout=5) burned up to 7 s when the
                        # dialog never appeared; the poll returns the
                        # moment it shows (typically ~0.1 s after a
                        # working Label5 click -- trace 46803737435).
                        # A posted click gets a 1.5 s budget first; if
                        # the dialog still is not there, retry with a
                        # real mouse click (proven) and the remaining
                        # budget -- a failed post costs 1.5 s, not 5 s.
                        if self._win32_find_top(title_re=".*Open.*",
                                                timeout=1.5):
                            self.log(f"attempt {attempt_no}: Open dialog appeared")
                            dialog_found = True
                            break
                        if posted:
                            self.log(f"attempt {attempt_no}: no dialog after "
                                     "posted Label5 click; retrying with "
                                     "mouse.click")
                            mouse.click(coords=(x, y))
                            if self._win32_find_top(title_re=".*Open.*",
                                                    timeout=3.5):
                                self.log(f"attempt {attempt_no}: Open dialog "
                                         "appeared (mouse.click retry)")
                                dialog_found = True
                                break
                        self.log(f"attempt {attempt_no}: no Open dialog after "
                                 "Label5 click")
                    if not dialog_found:
                        raise ToraGuiStepError(
                            "solve-lp/no-file-dialog",
                            "menu path failed (" + "; ".join(menu_errors) + "); "
                            "Label5 click with Option2 and with 'Read Exisiting "
                            "file' both produced no Open dialog; see "
                            "after-label5 dumps")
                except ToraGuiStepError:
                    raise
                except Exception as e_b:
                    menu_errors.append(f"label5 path: {e_b!r}")
                    raise ToraGuiStepError(
                        "solve-lp/no-file-dialog",
                        "menu path failed (" + "; ".join(menu_errors) + "); "
                        "Label5 path failed: " + repr(e_b)
                    ) from e_b
            # Path B raises before reaching here, so the dialog must
            # be open at this point. Run 10: win32 menu_select
            # "worked" yet no "Open" dialog appeared in 10 s. Record
            # the actual state first: process windows (a dialog shows
            # up here with its title) + identifiers + screenshot,
            # then wait for the dialog.
            self._wait_form_idle(main)
            self._log_process_windows()
            self._dump_identifiers(main, "after-select-file")
            try:
                shot = os.path.join(os.path.dirname(self.workdir),
                                    "screenshot-after-menu.png")
                img = main.capture_as_image()
                if img is None:
                    self.log("after-menu screenshot: capture returned None")
                else:
                    img.save(shot)
                    self.log(f"after-menu screenshot saved: {shot}")
            except Exception as e:
                self.log(f"after-menu screenshot failed: {e!r}")
            # UIA fill (SPEED round 7b): the win32 fill was REMOVED
            # after three traces proved BM_CLICK cannot confirm this
            # dialog -- it is the Vista IFileDialog, and neither IDOK
            # nor the SplitButton responds to a posted BM_CLICK
            # (dialog never closed in 1.5 s, 6/6 runs each; traces
            # 46807111144, 46807556136). Only a real mouse click on
            # the SplitButton confirms it, which is what UIA
            # click_input does. The win32 WM_SETTEXT itself was
            # proven (read-back verified 6/6), but the click is the
            # load-bearing part, so the whole fill stays UIA.
            dlg = app.window(title_re=".*Open.*")
            dlg.wait("visible", timeout=10)
            # Dump the dialog first: run 14 proved it has FIVE Edit
            # controls, so an unscoped Edit search is ambiguous.
            self._dump_identifiers(dlg, "open-dialog")
            try:
                file_combo = dlg.child_window(title="File name:",
                                              control_type="ComboBox")
                filename_edit = file_combo.child_window(control_type="Edit")
            except Exception as e_c:
                self.log(f"File name combo not found ({e_c!r}); "
                         "falling back to the first Edit")
                filename_edit = dlg.child_window(control_type="Edit",
                                                 found_index=0)
            filename_edit.set_text(problem_path)
            # The real confirm control is the SplitButton 'Open' at the
            # bottom (L412,T429,R500,B455 in the run-15 dump); the two
            # Button 'Open' matches are the dropdown arrows of the
            # File name / Files of type combos.
            dlg.child_window(title="Open",
                             control_type="SplitButton").click_input()
            self.log(f"opened file in dialog: {problem_path}")
            # Wait for the dialog to CLOSE (the file was accepted)
            # instead of a blind 1 s sleep.
            self._wait_for(
                lambda: self._win32_find_top(title_re=".*Open.*",
                                             timeout=0.0) is None,
                timeout=5.0, label="open-dialog/close",
                raise_on_timeout=False)
            # The input screen IS the 'TORA ' form itself — but its
            # title MUTATES when a file loads: run 17's post-Open
            # process windows show it as 'TORA  <full file path>'
            # (TORA + 2 spaces + path), which is why the exact-title
            # wait timed out. Match by the 'TORA ' prefix instead;
            # only one ThunderRT6FormDC exists at this point.
            self._log_process_windows()
            grid = app.window(title_re="^TORA ",
                              class_name="ThunderRT6FormDC")
            grid.wait("visible", timeout=10)
            self.log("input screen visible")
            self._dump_identifiers(grid, "input-screen")
            try:
                shot = os.path.join(os.path.dirname(self.workdir),
                                    "screenshot-input-screen.png")
                img = grid.capture_as_image()
                if img is not None:
                    img.save(shot)
                    self.log(f"input screen screenshot saved: {shot}")
            except Exception as e:
                self.log(f"input screen screenshot failed: {e!r}")
            if stop_at_input:
                # Probe hook: stop here with TORA alive on the input
                # screen (grid visible). The caller screenshots the
                # grid / dumps the form and closes the driver itself.
                return {"status": "at-input-screen", "app": app,
                        "form": grid}
            # Solve: ALL ITERATIONS is NOT a button on the input screen
            # (run-18 dump: only Exit/MAIN/SOLVE Menu buttons exist) —
            # it lives under the SOLVE Menu button. Click it, dump the
            # menu, then click the ALL ITERATIONS MenuItem (fallback:
            # NEXT ITERATION, as MenuItem then as Button).
            try:
                grid.child_window(title="SOLVE Menu",
                                  control_type="Button").click_input()
                self.log("clicked SOLVE Menu")
            except Exception as e_s:
                raise ToraGuiStepError(
                    "solve/click-solve-menu",
                    f"SOLVE Menu button not clickable: {e_s!r}") from e_s
            self._wait_form_idle(grid)
            # Clicking SOLVE Menu first pops a "Save?" dialog ("Do you
            # wish to save data?", Yes/No/Cancel — run 19). It is a
            # CHILD of the input-screen form, not a top-level window:
            # run 20's app.window(title="Save?") timed out while the
            # dump (taken 1 s later) shows it under the form. Transport
            # (TRANS-FULL2, run 46693098806) pops it as a TOP-LEVEL
            # #32770 window instead. Either way: one fast win32 poll
            # (fix 4) checks both places on every tick -- the old code
            # burned up to 5 s + 5 s in UIA waits whenever the dialog
            # was absent. Answer No (data already matches the file)
            # with a BM_CLICK on the dialog's own button, and continue
            # to the solve menu.
            grid_hwnd = self._hwnd(grid)
            save_hwnd = None
            if grid_hwnd:
                save_hwnd = self._wait_for(
                    lambda: (self._win32_find_child(grid_hwnd,
                                                    title="Save?",
                                                    timeout=0.0)
                             or self._win32_find_top(title="Save?",
                                                     class_name="#32770",
                                                     timeout=0.0)),
                    timeout=3.0, label="save-dialog",
                    raise_on_timeout=False)
            if save_hwnd:
                answered = False
                try:
                    import win32gui
                    no_hwnd = self._win32_find_child(save_hwnd, title="No",
                                                     timeout=2.0)
                    if no_hwnd:
                        win32gui.PostMessage(no_hwnd, 0x00F5, 0, 0)
                        self.log("answered Save? with No (win32 BM_CLICK)")
                        answered = True
                except Exception as e_save:
                    self.log(f"Save? win32 answer failed: {e_save!r}")
                if not answered:
                    # Win32 missed the button (nested in a Frame, or a
                    # caption UIA strips); the UIA click is proven
                    # (run 19). Child of the form first, top-level
                    # #32770 second -- same two places as the poll.
                    try:
                        dlg = None
                        try:
                            dlg = grid.child_window(title="Save?",
                                                    control_type="Window")
                            dlg.wait("visible", timeout=2)
                        except Exception:
                            dlg = app.window(class_name="#32770",
                                           title="Save?")
                            dlg.wait("visible", timeout=2)
                        dlg.child_window(title="No",
                                         control_type="Button").click_input()
                        self.log("answered Save? with No (UIA fallback)")
                        answered = True
                    except Exception as e_uia:
                        self.log("Save? dialog found but no 'No' button "
                                 f"(win32 + UIA failed: {type(e_uia).__name__})")
                if answered:
                    self._wait_form_idle(grid)
            else:
                self.log("no Save? dialog appeared")
            self._dump_identifiers(grid, "after-solve-menu")
            # The SOLVE menu's items are: SOLVE/MODIFY (header),
            # 'Solve Problem', 'View/Modify Input Data', 'MAIN Menu',
            # 'Exit TORA' (run-21 dump) — NO iteration choice here.
            # Click 'Solve Problem' first; the ALL/NEXT ITERATION
            # choice comes after it.
            try:
                grid.child_window(title_re=".*Solve Problem.*",
                                  control_type="MenuItem").click_input()
                self.log("clicked Solve Problem")
            except Exception as e_sp:
                self.log(f"Solve Problem click failed: {e_sp!r}")
            self._wait_form_idle(grid)
            self._log_process_windows()
            self._dump_identifiers(grid, "after-solve-problem")
            # solve_mode "ip": NO Algebraic/Final solution/
            # Iterations submenu exists for IP (FASE-3-INTEGER
            # §7) — the B&B runs directly after "Solve Problem",
            # so skip straight to the output screen below.
            if solve_mode == "ip":
                self.log("IP solve mode: skipping Algebraic/Final solution")
                self._wait_form_idle(grid)
                self._log_process_windows()
                self._dump_identifiers(grid, "after-solve-problem-ip")
            elif solve_mode == "transport":
                self._solve_transport_submenu(grid, app)
            elif solve_mode == "game":
                self._solve_game_submenu(grid, app)
            elif solve_mode == "network":
                # MST: "Solve Problem" (already clicked) goes straight
                # to the format screen -- no submenu to pick
                # (NET-SOLVE4, run 46773444052). Shortest Route has
                # its own solve_mode="shortest" (it picks 'Shortest
                # routes' after Solve Problem); Max Flow has its own
                # solve_mode="flow" (no submenu either).
                self.log("Network (MST) solve mode: no submenu")
                self._wait_form_idle(grid)
                self._log_process_windows()
                self._dump_identifiers(grid, "after-solve-problem-net")
            elif solve_mode == "shortest":
                self._solve_shortest_submenu(grid, app)
            elif solve_mode == "flow":
                # Max Flow: "Solve Problem" (already clicked) runs
                # the solver directly -- the popup holds only "Solve
                # Problem" (NETWORK-FLOW-SOLVE4, run 46783803452),
                # no submenu.
                self.log("Network (Max Flow) solve mode: no submenu")
                self._wait_form_idle(grid)
                self._log_process_windows()
                self._dump_identifiers(grid, "after-solve-problem-flow")
            elif solve_mode == "queuing":
                # Queuing: "Solve Problem" (already clicked) runs the
                # solver directly -- the popup holds only "Solve
                # Problem" (QUEUE-SOLVE, run 46770986537), no submenu.
                self.log("Queuing solve mode: no submenu")
                self._wait_form_idle(grid)
                self._log_process_windows()
                self._dump_identifiers(grid, "after-solve-problem-queue")
            else:
                self._solve_lp_submenu(grid, app)
            # 'Final solution' opens a NEW screen with a 'Go To Output
            # Screen' button (run-25 dump); the input-screen wrapper
            # is stale now — re-resolve the (single) TORA form.
            # Transport skips this step: after Final solution the form
            # IS already the output screen (TRANS-SOLVE2).
            if solve_mode != "transport":
                try:
                    out_form = app.window(title_re="^TORA ",
                                          class_name="ThunderRT6FormDC")
                    out_form.wait("visible", timeout=10)
                    out_form.child_window(title="Go To Output Screen",
                                          control_type="Button").click_input()
                    self.log("clicked Go To Output Screen")
                except Exception as e_go:
                    self.log(f"Go To Output Screen click failed: {e_go!r}")
            self._wait_form_idle(locals().get("out_form"))
            self._log_process_windows()
            try:
                out_form2 = app.window(title_re="^TORA ",
                                       class_name="ThunderRT6FormDC")
                self._dump_identifiers(out_form2, "after-go-output-click")
            except Exception as e_d:
                self.log(f"after-go-output dump failed: {e_d!r}")
            self._wait_form_idle(locals().get("out_form2"))
            # IP output screen: a 'Select Output Option' ComboBox must
            # be picked before the B&B summary appears (IP-OUTPUT2,
            # run 46695408217: "Automated B&B" -> print file holds the
            # OPTIMAL SOLUTION). The ComboBox is auto_id 15 -- never
            # search it by title (50 hidden frames share the title).
            if solve_mode == "ip":
                try:
                    out_form_ip = app.window(
                        title_re="^TORA ", class_name="ThunderRT6FormDC")
                    combo = out_form_ip.child_window(
                        auto_id="15", control_type="ComboBox",
                        found_index=0)
                    combo.wait("visible", timeout=10)
                    if not self._select_combo_win32(combo,
                                                    "Automated B&B"):
                        combo.select("Automated B&B")
                    self.log("selected Automated B&B output option")
                except Exception as e_cb:
                    self.log(f"IP output-option select failed: {e_cb!r}")
                self._wait_form_idle(locals().get("out_form_ip"))
            # Queuing output screen: the SAME auto_id-15 ComboBox
            # must be picked before the scenario summary appears
            # (QUEUE-SOLVE round 1: unselected "?" prints zeros).
            # Unlike IP this selection is LOAD-BEARING -- without it
            # the print holds no metrics -- so a failure raises
            # instead of being logged and continued.
            if solve_mode == "queuing":
                try:
                    out_form_q = app.window(
                        title_re="^TORA ", class_name="ThunderRT6FormDC")
                    combo_q = out_form_q.child_window(
                        auto_id="15", control_type="ComboBox",
                        found_index=0)
                    combo_q.wait("visible", timeout=10)
                    if not self._select_combo_win32(combo_q, "Scenario1"):
                        combo_q.select("Scenario1")
                    self.log("selected Scenario1 output option")
                except Exception as e_cb:
                    raise ToraGuiStepError(
                        "solve/select-output-option",
                        f"Queuing output-option select failed: {e_cb!r}")
                self._wait_form_idle(locals().get("out_form_q"))
            # Shortest Route output screen: two ComboBoxes pick the
            # endpoints -- From (auto_id 13, parent "From node")
            # and To (auto_id 11, parent "To node") -- both start
            # on "?" (NETWORK-SHORTEST-SOLVE2, run 46782593334).
            # to_node defaults to the last node of the problem file.
            # The selection is LOAD-BEARING (no endpoints, no route
            # in the print), so a failure raises instead of being
            # logged and continued.
            if solve_mode == "shortest":
                try:
                    if to_node is None:
                        from tora_problem import NetworkProblem  # noqa: E402
                        to_node = NetworkProblem.from_file(
                            problem_path).n
                    out_form_s = app.window(
                        title_re="^TORA ", class_name="ThunderRT6FormDC")
                    combo_from = out_form_s.child_window(
                        auto_id="13", control_type="ComboBox",
                        found_index=0)
                    combo_from.wait("visible", timeout=10)
                    if not self._select_combo_win32(combo_from,
                                                    f"N{from_node}"):
                        combo_from.select(f"N{from_node}")
                    combo_to = out_form_s.child_window(
                        auto_id="11", control_type="ComboBox",
                        found_index=0)
                    combo_to.wait("visible", timeout=10)
                    if not self._select_combo_win32(combo_to, f"N{to_node}"):
                        combo_to.select(f"N{to_node}")
                    self.log(f"selected From N{from_node} / To N{to_node}")
                except Exception as e_cb:
                    raise ToraGuiStepError(
                        "solve/select-from-to",
                        f"Shortest From/To select failed: {e_cb!r}")
                self._wait_form_idle(locals().get("out_form_s"))
            # Max Flow output screen: the SAME auto_id-15 ComboBox
            # must be picked before the flow summary appears
            # (NETWORK-FLOW-SOLVE4, run 46783803452: its items are
            # "Maximum flows" and "Iterations", proven by win32
            # CB_GETCOUNT/CB_GETLBTEXT; with "?" selected there is
            # no Write to Printer button). The selection is
            # LOAD-BEARING, so a failure raises (same as queuing).
            if solve_mode == "flow":
                try:
                    out_form_f = app.window(
                        title_re="^TORA ", class_name="ThunderRT6FormDC")
                    combo_f = out_form_f.child_window(
                        auto_id="15", control_type="ComboBox",
                        found_index=0)
                    combo_f.wait("visible", timeout=10)
                    if not self._select_combo_win32(combo_f,
                                                    "Maximum flows"):
                        combo_f.select("Maximum flows")
                    self.log("selected Maximum flows output option")
                except Exception as e_cb:
                    raise ToraGuiStepError(
                        "solve/select-output-option",
                        f"Flow output-option select failed: {e_cb!r}")
                self._wait_form_idle(locals().get("out_form_f"))
            # The output screen IS the 'TORA <path>' form (run 26):
            # no separate window titled OUTPUT SUMMARY exists. Its
            # buttons are 'Next Iteration' / 'All Iterations' /
            # 'Write to Printer' — the real ALL ITERATIONS lives
            # here. Click it, screenshot the output, then read the
            # text via the win32 backend (UIA exposes no text control
            # inside the output Pane). Queuing has NO All Iterations
            # button (QUEUE-SOLVE round 1), so it is skipped there.
            if solve_mode != "queuing":
                try:
                    out_form3 = app.window(title_re="^TORA ",
                                           class_name="ThunderRT6FormDC")
                    out_form3.wait("visible", timeout=10)
                    out_form3.child_window(title="All Iterations",
                                           control_type="Button").click_input()
                    self.log("clicked All Iterations")
                except Exception as e_ai:
                    self.log(f"All Iterations click failed: {e_ai!r}")
            else:
                out_form3 = app.window(title_re="^TORA ",
                                       class_name="ThunderRT6FormDC")
                out_form3.wait("visible", timeout=10)
                self.log("Queuing: no All Iterations button, skipping")
            # Short budget (round 5c): on the FIRST solve the output
            # grid render can keep the UI thread busy and the 5 s
            # default burns in full (round-5b e2e LP: 13.4 s before
            # the printer setup even started). The print path below
            # retries after dismissing dialogs, so settling here is
            # not load-bearing.
            self._wait_form_idle(locals().get("out_form3"), timeout=1.0)
            if stop_at_output:
                # Probe hook: stop here with TORA alive on the output
                # screen. The caller experiments (print, clipboard)
                # and closes the driver itself.
                return {"status": "at-output-screen", "app": app,
                        "form": locals().get("out_form3")}
            try:
                shot = os.path.join(os.path.dirname(self.workdir),
                                    "screenshot-output-screen.png")
                img = out_form3.capture_as_image()
                if img is not None:
                    img.save(shot)
                    self.log(f"output screenshot saved: {shot}")
            except Exception as e:
                self.log(f"output screenshot failed: {e!r}")
            # READ PATH (probe-2c, run 46676045467): TORA's own
            # "Write to Printer" button with a Generic / Text Only
            # printer set as the default writes the whole OUTPUT
            # SUMMARY to a text file. No OCR, no COM, no injection
            # — the file is TORA's own output, and the numbers are
            # then validated against the problem (z = c.x +
            # feasibility) so a misread fails loudly instead of
            # reaching the user as a confident answer.
            text = self._read_print_output(out_form3)
            self.log(f"output print file read ({len(text)} chars)")
            self.log(f"print file head: {text[:2000]}")
            if solve_mode == "transport":
                parsed = parse_transport_print_output(text)
            elif solve_mode == "game":
                parsed = parse_game_print_output(text)
            elif solve_mode == "network":
                parsed = parse_network_print_output(text)
            elif solve_mode == "shortest":
                parsed = parse_shortest_print_output(text)
            elif solve_mode == "flow":
                parsed = parse_flow_print_output(text)
            elif solve_mode == "queuing":
                parsed = parse_queuing_print_output(text)
            else:
                parsed = parse_print_output(text)
            if validate and parsed.get("status") == "optimal":
                from tora_problem import (GameProblem, IPProblem,  # noqa: E402
                                          NetworkProblem,
                                          QueuingProblem,
                                          TransportProblem)
                if solve_mode == "ip":
                    problem = IPProblem.from_file(problem_path)
                    validate_solution(problem, parsed)
                elif solve_mode == "transport":
                    problem = TransportProblem.from_file(problem_path)
                    validate_transport(problem, parsed)
                elif solve_mode == "game":
                    problem = GameProblem.from_file(problem_path)
                    validate_game(problem, parsed)
                elif solve_mode == "network":
                    problem = NetworkProblem.from_file(problem_path)
                    validate_network(problem, parsed)
                elif solve_mode == "shortest":
                    problem = NetworkProblem.from_file(problem_path)
                    validate_shortest(problem, parsed)
                elif solve_mode == "flow":
                    problem = NetworkProblem.from_file(problem_path)
                    validate_flow(problem, parsed)
                elif solve_mode == "queuing":
                    problem = QueuingProblem.from_file(problem_path)
                    validate_queuing(problem, parsed)
                else:
                    problem = LPProblem.from_file(problem_path)
                    validate_solution(problem, parsed)
                self.log("solution validated: z = c.x and constraints hold")
            elif validate:
                # Non-optimal status (infeasible / unbounded): there
                # is no solution to validate — the status itself is
                # the answer, and validate_solution would raise on
                # the missing objective. The print file is the
                # evidence (raw_text is in the result).
                self.log(f"non-optimal status, validation skipped: "
                         f"{parsed.get('status')}")
            else:
                self.log("validation skipped (caller compares solutions)")
            parsed["problem_file"] = problem_path
            return parsed
        except ToraGuiStepError:
            raise
        except Exception as e:
            raise ToraGuiStepError("solve-lp", repr(e)) from e

    def _printer_ready_fast(self, txt_path: str) -> bool:
        """True when ToraTextOut already exists, is the default, and
        points at txt_path -- checked via win32print, no subprocess.

        One GetDefaultPrinter + one GetPrinter call: milliseconds,
        where the full PowerShell setup costs ~8.8 s (6 subprocess
        spawns). False whenever win32print is unavailable or the
        check fails -- the caller then runs the full setup.
        """
        try:
            import win32print
        except ImportError:
            return False
        try:
            if win32print.GetDefaultPrinter() != PRINT_PRINTER_NAME:
                return False
            handle = win32print.OpenPrinter(PRINT_PRINTER_NAME)
            try:
                info = win32print.GetPrinter(handle, 2)
            finally:
                win32print.ClosePrinter(handle)
            return info.get("pPortName") == txt_path
        except Exception:
            return False

    def _background_warmup(self) -> None:
        """Background warm-up thread (SPEED round 7, Windows only).

        Started once per txt path from __init__ (daemon,
        single-flight). Warms UIA (import pywinauto +
        Desktop(backend="uia")) and runs the printer setup, then
        signals the flight event. Best-effort: any failure is
        recorded in the flight dict -- the orchestrator falls back
        to the synchronous setup -- never raised here. The thread
        sets flight["ok"] BEFORE setting the event, so a waiter
        that sees the event also sees the outcome.
        """
        txt_path = os.path.join(self.workdir, "tora-out.txt")
        try:
            from pywinauto import Desktop
            Desktop(backend="uia")
            self.log("background UIA warm-up done")
        except Exception as e:
            self.log(f"background UIA warm-up failed: {e!r}")
        try:
            self._setup_file_printer_sync()
            ok, detail = True, ""
        except Exception as e:
            ok, detail = False, repr(e)
        with _PRINTER_SETUP_LOCK:
            flight = _PRINTER_SETUP_FLIGHTS.get(txt_path)
            if flight is None:
                flight = {"event": threading.Event(),
                          "ok": None, "detail": ""}
                _PRINTER_SETUP_FLIGHTS[txt_path] = flight
            flight["ok"] = ok
            flight["detail"] = detail
            flight["event"].set()
        self.log(f"background printer setup finished: ok={ok}"
                 + ("" if ok else f" ({detail!r})"))

    def _setup_file_printer(self) -> str:
        """Orchestrator: return the txt path, with the printer ready.

        Fast path first (cache + win32print re-verify, ms). Then
        wait on the background warm-up flight started at __init__
        (120 s cap = the PowerShell timeout); a finished-OK flight
        is re-verified via win32print before it is trusted. On
        failure, timeout, or a failed re-verify, fall back to the
        synchronous setup below -- the setup is idempotent, and a
        re-run is safer than failing a solve on a warm-up thread
        that died. Returns the txt path. (SPEED round 7.)
        """
        txt_path = os.path.join(self.workdir, "tora-out.txt")
        if _PRINTER_READY_CACHE.get(txt_path) and \
                self._printer_ready_fast(txt_path):
            self._file_printer_ready = True
            return txt_path
        with _PRINTER_SETUP_LOCK:
            flight = _PRINTER_SETUP_FLIGHTS.get(txt_path)
            if flight is None:
                flight = {"event": threading.Event(),
                          "ok": None, "detail": ""}
                _PRINTER_SETUP_FLIGHTS[txt_path] = flight
        done = flight["event"].wait(timeout=120)
        if done and flight["ok"]:
            if self._printer_ready_fast(txt_path):
                self._file_printer_ready = True
                _PRINTER_READY_CACHE[txt_path] = True
                return txt_path
            self.log("background printer setup reported OK but "
                     "win32print re-verify failed; retrying sync")
        elif done:
            self.log("background printer setup failed "
                     f"({flight['detail']!r}); retrying sync")
        else:
            self.log("background printer setup timed out after "
                     "120 s; retrying sync")
        return self._setup_file_printer_sync()

    def _setup_file_printer_sync(self) -> str:
        """Install a Generic / Text Only printer to a file port and
        make it the default, so TORA's "Write to Printer" writes the
        OUTPUT SUMMARY to a text file instead of erroring (probe 1:
        Run-time error 482 with no working default printer; probe 2:
        file created, no error, once the file printer was default).
        Cached per machine (fix 3): the printer/port live on the
        machine, not in the driver, and the MCP server builds a
        fresh driver per tool call -- a per-instance flag re-ran
        the setup on EVERY solve. The module-level cache is keyed
        by txt path and every reuse re-verifies via win32print;
        a changed workdir or a deleted printer falls back to the
        full setup. Returns the txt path.

        Speed round 6: the whole setup is ONE PowerShell script
        invocation (_PRINTER_SETUP_PS; was 6 separate powershell
        spawns, ~9.5 s cold start on the first solve). The script
        prints one STEP line per stage and SETUP OK at the end;
        any failure exits 1 with a STEP <name> FAIL line, which
        is raised here naming the failed step. Failure modes
        preserved: missing driver, bad port, Add-Printer failure,
        default-set failure, verification failure. The txt path is
        embedded as a single-quoted PowerShell literal (''-escaped,
        as the old 6-call code did) -- passing it via $args does
        NOT work with `powershell -Command <string>`: trailing
        args are appended to the command text and $args stays
        empty, which made every round-6 run fail at Add-Printer
        with a null PortName. The script also fails fast with a
        named Setup-Args step if the path is ever empty.
        """
        txt_path = os.path.join(self.workdir, "tora-out.txt")
        if _PRINTER_READY_CACHE.get(txt_path) and \
                self._printer_ready_fast(txt_path):
            self._file_printer_ready = True
            return txt_path

        script = _PRINTER_SETUP_PS.replace(
            "__TXTPATH__", txt_path.replace("'", "''"))
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=120)
        out = (r.stdout + r.stderr)[:500]
        self.log(f"printer setup rc={r.returncode}: {out!r}")
        if r.returncode != 0 or "SETUP OK" not in r.stdout:
            failed = [ln for ln in r.stdout.splitlines()
                      if ln.startswith("STEP ") and " FAIL: " in ln]
            detail = failed[-1] if failed else out
            raise ToraGuiStepError(
                "solve/setup-file-printer",
                f"printer setup failed (rc={r.returncode}): {detail}")
        self._file_printer_ready = True
        _PRINTER_READY_CACHE[txt_path] = True
        self.log(f"file printer {PRINT_PRINTER_NAME} ready -> {txt_path}")
        return txt_path

    def _win32_click_option2(self, main) -> int | None:
        """BM_CLICK the 'Select Existing File' radio (Option2) via win32.

        Returns the clicked HWND, or None when the radio cannot be
        found by rect (caller falls back to UIA click_input). Never
        raises.

        The UIA click_input burned ~10 s re-searching the dead tree
        on a cold run (round-5b e2e LP: 13.4 s radio section); the
        win32 path is one EnumChildWindows pass + one message.
        Option2's rect is L407,T254,R424,B271 in SCREEN coords with
        the form at L-8,T-8 (DIALOG-TRIGGER.md) -- i.e. relative top
        262 to the form. Match the visible option button whose rect,
        relative to the main form, has top nearest 262 (tolerance
        20 px; the neighbouring radios sit 48+ px away). Relative
        coords, so it holds wherever the form sits on screen.
        """
        try:
            import win32gui
        except ImportError:
            return None
        try:
            main_hwnd = self._win32_find_top(
                title_re="^TORA ", class_name="ThunderRT6FormDC",
                timeout=0.0) or self._hwnd(main)
            if not main_hwnd:
                return None
            form_rect = win32gui.GetWindowRect(main_hwnd)
            best = None
            for (ch, cls, _t) in _win32_descendants(main_hwnd):
                if cls != "ThunderRT6OptionButton":
                    continue
                if not win32gui.IsWindowVisible(ch):
                    continue
                try:
                    r = win32gui.GetWindowRect(ch)
                except Exception:
                    continue
                rel_top = r[1] - form_rect[1]
                dist = abs(rel_top - 262)
                if dist <= 20 and (best is None or dist < best[0]):
                    best = (dist, ch)
            if best is None:
                self.log("win32 Option2 lookup: no visible option "
                         "button near relative top 262; falling back "
                         "to UIA")
                return None
            target = best[1]
            win32gui.PostMessage(target, 0x00F5, 0, 0)  # BM_CLICK, async
            self.log(f"win32 Option2 BM_CLICK hwnd={target:#x}")
            return target
        except Exception as e:
            self.log(f"win32 Option2 click failed: {e!r}")
            return None

    def _win32_option_button_rects(self, timeout: float = 2.0):
        """(form_hwnd, rects) of the visible ThunderRT6OptionButton
        children of the CURRENT TORA form, polled until found.

        SPEED round 7: the radio click replaces the main form, and a
        single _win32_find_top can return the DYING form (whose
        children are already gone) -- the trace (run 46803737435)
        shows the one-shot lookup failing with "no
        ThunderRT6OptionButton children" on the cold LP solve, which
        then fell through to the UIA descendants walk and the
        hardcoded (524, 324) fallback. Polling every 100 ms across
        ALL matching top-level forms until one of them HAS option
        buttons rides out the replacement race. Returns
        (None, []) on timeout (caller falls back to UIA / known
        coords). Never raises.
        """
        import win32gui
        deadline = time.monotonic() + timeout
        while True:
            forms = [(hwnd, title) for hwnd, title, cls
                     in self._win32_top_windows()
                     if cls == "ThunderRT6FormDC"
                     and title.startswith("TORA ")]
            for form_hwnd, _title in forms:
                rects: list = []
                for (ch, cls, _t) in _win32_descendants(form_hwnd):
                    if cls != "ThunderRT6OptionButton":
                        continue
                    try:
                        if win32gui.IsWindowVisible(ch):
                            rects.append(win32gui.GetWindowRect(ch))
                    except Exception:
                        pass
                if rects:
                    return form_hwnd, rects
            if forms and time.monotonic() >= deadline:
                return forms[0][0], []
            if time.monotonic() >= deadline:
                return None, []
            time.sleep(0.1)

    def _win32_wait_option_buttons(self, timeout: float = 5.0) -> bool:
        """True when a visible ThunderRT6OptionButton exists on a
        current TORA form, polled until found. (SPEED round 7b.)

        On the cold first solve the menu form is visible before
        its option buttons are enumerable (trace 46805446548 run
        1: both the win32 lookup and the UIA radio resolution
        failed at t=3.2 s, failing LP outright -- LP is the only
        module without an election step, so it reaches Path B
        ~0.3 s after the splash dismiss, before the controls
        exist). Polling here rides out the control-creation lag;
        warm runs return immediately. Never raises.
        """
        import win32gui
        deadline = time.monotonic() + timeout
        while True:
            for hwnd, title, cls in self._win32_top_windows():
                if cls != "ThunderRT6FormDC":
                    continue
                if not title.startswith("TORA "):
                    continue
                for (ch, ccls, _t) in _win32_descendants(hwnd):
                    if ccls != "ThunderRT6OptionButton":
                        continue
                    try:
                        if win32gui.IsWindowVisible(ch):
                            return True
                    except Exception:
                        pass
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def _post_label5_click(self, form_hwnd, x: int, y: int) -> bool:
        """Post WM_LBUTTONDOWN/UP for the Label5 click to the form.

        VB6 labels are windowless, so there is no hwnd to message --
        but VB6 hit-tests its windowless controls itself, so mouse
        messages posted to the FORM hwnd at the label's CLIENT
        coords normally fire Label5_Click (Opus round 2). Screen
        coords are converted with ScreenToClient. Returns False
        when no usable form hwnd can be found (caller falls back
        to mouse.click). Never raises.
        """
        try:
            import win32gui
            if not form_hwnd:
                form_hwnd = self._win32_find_top(
                    title_re="^TORA ", class_name="ThunderRT6FormDC",
                    timeout=0.0)
            if not form_hwnd:
                return False
            cx, cy = win32gui.ScreenToClient(form_hwnd, (x, y))
            lparam = (cy << 16) | (cx & 0xFFFF)
            win32gui.PostMessage(form_hwnd, 0x0201, 1, lparam)
            win32gui.PostMessage(form_hwnd, 0x0202, 0, lparam)
            return True
        except Exception as e:
            self.log(f"posted Label5 click failed: {e!r}")
            return False

    def _select_combo_win32(self, combo_wrapper, value: str) -> bool:
        """Select a ComboBox item via win32. True = verified selected.

        SPEED round 7: UIA .select() costs ~1.1-1.2 s per ComboBox
        (trace run 46803737435 -- the resolve + Select pattern +
        wait). The win32 path is milliseconds: CB_FINDSTRINGEXACT
        (0x0158) -> CB_SETCURSEL (0x014E) -> verify CB_GETCURSEL
        (0x0147) -> post CBN_SELCHANGE (WM_COMMAND, 1 << 16 | id)
        to the parent form, so VB6 runs its ComboBox_Change
        handler exactly as if the user had picked the item.
        Returns False on ANY failure (caller falls back to UIA
        .select()). Never raises.
        """
        try:
            import win32gui
            combo_hwnd = self._hwnd(combo_wrapper)
            if not combo_hwnd:
                return False
            idx = win32gui.SendMessage(combo_hwnd, 0x0158, -1, value)
            if idx < 0:
                return False
            win32gui.SendMessage(combo_hwnd, 0x014E, idx, 0)
            cur = win32gui.SendMessage(combo_hwnd, 0x0147, 0, 0)
            if cur != idx:
                return False
            parent = win32gui.GetParent(combo_hwnd)
            ctrl_id = win32gui.GetDlgCtrlID(combo_hwnd)
            if parent:
                win32gui.PostMessage(
                    parent, 0x0111, (1 << 16) | ctrl_id, combo_hwnd)
            self.log(f"win32 combo select: {value!r} (idx {idx})")
            return True
        except Exception as e:
            self.log(f"win32 combo select failed: {e!r}")
            return False

    def _click_button_win32(self, title: str) -> None:
        """Post BM_CLICK to a button by its exact win32 text.

        Some TORA buttons exist as windows but are invisible to UIA
        (Visible=False) — the hidden 'Write to Printer' on
        non-optimal output screens, and the Transport post-solve
        screen's 'Go To Output Format Screen' (TRANS-SOLVE, run
        46694175609: UIA saw only Minimize/Restore/Close, win32
        listed the button). EnumChildWindows lists hidden windows,
        so BM_CLICK (0x00F5, async — never SendMessage, a modal
        TORA dialog must not hang the driver) runs TORA's own button
        handler, exactly what a user click runs. Windows-only;
        raises RuntimeError when win32gui is unavailable or no child
        with that exact text is found under a TORA form.
        """
        import win32gui
        import win32process

        pid = self.proc.pid if self.proc is not None else None
        if pid is None:
            raise RuntimeError("no TORA process handle to search under")
        forms: list[int] = []

        def top_cb(hwnd, _):
            try:
                _, wpid = win32process.GetWindowThreadProcessId(hwnd)
                if wpid != pid:
                    return
                if win32gui.GetClassName(hwnd) != "ThunderRT6FormDC":
                    return
                if not win32gui.GetWindowText(hwnd).startswith("TORA "):
                    return
                forms.append(hwnd)
            except Exception:  # noqa: BLE001
                pass

        win32gui.EnumWindows(top_cb, None)
        target: int | None = None
        for form_hwnd in forms:
            found: list[int] = []

            def child_cb(h, _):
                try:
                    if win32gui.GetWindowText(h) == title:
                        found.append(h)
                except Exception:  # noqa: BLE001
                    pass

            win32gui.EnumChildWindows(form_hwnd, child_cb, None)
            if found:
                target = found[0]
                break
        if target is None:
            raise RuntimeError(
                f"'{title}' button not found among the TORA "
                "form's win32 children")
        win32gui.PostMessage(target, 0x00F5, 0, 0)  # BM_CLICK, async

    def _click_print_button_win32(self) -> None:
        """Post BM_CLICK to the hidden 'Write to Printer' button
        (see _click_button_win32; proven by probe infwin32-2)."""
        self._click_button_win32("Write to Printer")


    def _dismiss_modal_dialogs(self) -> list[str]:
        """Click OK on any modal #32770 dialog owned by the TORA process.

        TORA pops informational dialogs that block the output
        screen's buttons while open -- e.g. Network's #32770
        'Optimum' ("Last row completes minimal spanning tree",
        NET-SOLVE runs 46770997091/46770997091 round 2). The dialog
        can appear AFTER the All Iterations click, so a single
        pre-print dismissal can miss it; _read_print_output calls
        this before the click and again on a no-file retry.
        Only buttons literally titled "OK" are clicked, and only
        on #32770 windows owned by the TORA process. Win32-only;
        never raises. Returns the titles dismissed.
        """
        dismissed: list[str] = []
        try:
            import win32gui
        except ImportError:  # noqa: BLE001
            return dismissed
        try:
            pid = self.proc.pid if self.proc is not None else None

            def _enum(hwnd, _):
                try:
                    if win32gui.GetClassName(hwnd) != "#32770":
                        return True
                    import win32process
                    _, wpid = win32process.GetWindowThreadProcessId(hwnd)
                    if pid is not None and wpid != pid:
                        return True
                    title = win32gui.GetWindowText(hwnd)

                    def _child(ch, _2):
                        try:
                            if win32gui.GetWindowText(ch) in ("OK", "&OK"):
                                win32gui.PostMessage(ch, 0x00F5, 0, 0)
                                dismissed.append(title or "#32770")
                        except Exception:  # noqa: BLE001
                            pass
                        return True

                    win32gui.EnumChildWindows(hwnd, _child, None)
                except Exception:  # noqa: BLE001
                    pass
                return True

            win32gui.EnumWindows(_enum, None)
        except Exception:  # noqa: BLE001
            pass
        if dismissed:
            self.log(f"dismissed modal dialog(s): {dismissed}")
        return dismissed

    def _click_print_and_wait(self, out_form,
                              timeout: float = 30.0) -> str | None:
        """One print attempt: click Write to Printer, then poll for
        the print file OR an error dialog, whichever comes first.

        Returns the decoded print text, or None when no file
        appeared and no error dialog showed (the caller retries
        once, then fails loudly). The old code slept a fixed 3.0 s
        after the click and then waited out a 3 s exists() for the
        error dialog; the poll below returns the moment the file
        is stable (~1 s of spooling, measured) and costs ~ms per
        tick when nothing has happened yet. A stale txt is deleted
        before the click so a leftover can never be mistaken for a
        fresh result. Raises ToraGuiStepError on an error dialog
        (its text is read first -- QUEUE-SOLVE3 proved the same
        vbTora98 child can carry a DIFFERENT error, "Run-time
        error '6': Overflow", not just printer error 482) or when
        the button itself is not clickable.
        """
        txt_path = os.path.join(self.workdir, "tora-out.txt")
        if os.path.exists(txt_path):
            os.remove(txt_path)
        # Modal informational dialogs (Network 'Optimum') block the
        # output screen's buttons while open -- dismiss first.
        self._dismiss_modal_dialogs()
        try:
            out_form.child_window(title="Write to Printer",
                                  control_type="Button").click_input()
            self.log("clicked Write to Printer (file printer is default)")
        except Exception as e_uia:
            # UIA cannot see the button when TORA hides it (non-optimal
            # statuses: infeasible / unbounded — probe infwin32-2, run
            # 46690429938). Fall back to a win32 BM_CLICK posted to the
            # hidden button's own hwnd: EnumChildWindows lists hidden
            # windows too, and PostMessage only invokes TORA's own
            # button handler — no patch, no injection, no calculation
            # touched (user's 22:09 no-tinkering rule).
            self.log(f"UIA Write to Printer click failed ({e_uia!r}); "
                     f"trying win32 BM_CLICK on the hidden button")
            try:
                self._click_print_button_win32()
                self.log("posted BM_CLICK to hidden Write to Printer "
                         "(win32 fallback)")
            except Exception as e_win:
                raise ToraGuiStepError(
                    "solve/print-to-file",
                    f"Write to Printer button not clickable: UIA "
                    f"{e_uia!r}, win32 {e_win!r}") from e_win
        form_hwnd = self._hwnd(out_form)
        deadline = time.monotonic() + timeout
        last_size = -1
        stable_since: float | None = None
        while True:
            # Error dialog? (child vbTora98 of the output form --
            # fast win32 pass; the old UIA exists(timeout=3) burned
            # the whole 3 s whenever there was no dialog, which is
            # the expected case.)
            err_hwnd = None
            if form_hwnd:
                err_hwnd = self._win32_find_child(form_hwnd,
                                                  title="vbTora98",
                                                  timeout=0.0)
            else:
                try:
                    if out_form.child_window(
                            title="vbTora98").exists(timeout=0):
                        err_hwnd = True
                except Exception:
                    err_hwnd = None
            if err_hwnd is not None:
                err_text = ""
                try:
                    err = out_form.child_window(title="vbTora98")
                    texts = [t for t in err.texts() if t]
                    err_text = " | ".join(texts)
                except Exception:
                    pass
                try:
                    err.child_window(title="OK",
                                     control_type="Button").click_input()
                except Exception:
                    pass
                raise ToraGuiStepError(
                    "solve/print-to-file",
                    f"TORA showed an error dialog (vbTora98): {err_text!r} "
                    f"-- if it says Run-time error '482' the default "
                    f"printer is not a working file printer")
            # Print file stable? (non-empty, size unchanged 300 ms,
            # and openable -- the file appears before the spooler
            # finishes writing it, so size alone is not enough.)
            if os.path.exists(txt_path):
                size = os.path.getsize(txt_path)
                if size > 0 and size == last_size:
                    if stable_since is None:
                        stable_since = time.monotonic()
                    elif time.monotonic() - stable_since >= 0.3:
                        try:
                            with open(txt_path, "rb") as f:
                                raw = f.read()
                        except OSError:
                            pass
                        else:
                            if not raw.strip():
                                raise ToraGuiStepError(
                                    "solve/print-to-file",
                                    f"print file at {txt_path} is empty")
                            return raw.decode("cp1252", errors="replace")
                else:
                    last_size = size
                    stable_since = None
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.1)

    def _read_print_output(self, out_form) -> str:
        """Click "Write to Printer" and read the file TORA prints.

        The file printer (see _setup_file_printer) must be the
        default first. Raises ToraGuiStepError on any failure —
        never returns a guessed or partial solution.
        """
        txt_path = self._setup_file_printer()
        text = self._click_print_and_wait(out_form)
        if text is None:
            # The click may have landed while a modal dialog (Network
            # 'Optimum') was still appearing -- dismiss and retry
            # once before failing loudly (NET-SOLVE round 2: the
            # dialog was not yet visible at the first dismissal).
            self.log("no print file after first click; dismissing "
                     "modal dialogs and retrying Write to Printer")
            self._dismiss_modal_dialogs()
            text = self._click_print_and_wait(out_form)
        if text is None:
            raise ToraGuiStepError(
                "solve/print-to-file",
                f"Write to Printer produced no file at {txt_path}")
        # Evidence copy next to the screenshot (bridge/, not the
        # hidden .win-test dir — the artifact upload skips dot-dirs).
        try:
            import shutil
            shutil.copy(txt_path,
                        os.path.join(os.path.dirname(self.workdir),
                                     "tora-output-print.txt"))
        except Exception as e:
            self.log(f"print file evidence copy failed: {e!r}")
        return text

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
