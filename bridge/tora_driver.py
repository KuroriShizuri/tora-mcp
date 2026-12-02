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
        warning (transport-grid run 46682882071). LP is the default
        elected module, so LP flows pass module=None.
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
            time.sleep(2.0)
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
            time.sleep(2.0)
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
        """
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
        time.sleep(1.0)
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
        time.sleep(2.0)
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
            time.sleep(1.0)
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
        time.sleep(2.0)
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
        time.sleep(2.0)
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
        time.sleep(2.0)
        self._log_process_windows()
        self._dump_identifiers(grid, "after-lp-based")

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
            time.sleep(1.0)  # let the menu bar settle after launch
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
            # PATH A (primary): menu navigation MainMenu -> <module> ->
            # "Select Existing File" (the string is proved in the
            # binary). The menu bar has ONE item, 'MainMenu'; popup
            # items ARE visible to UIA as descendants of the main
            # form (run-9 File-popup dump proves it). Dump identifiers
            # after each click so the log shows the popup contents.
            # menu_text is the LP caption by default; a caller that
            # elects another module (e.g. "Transportation model")
            # navigates that module's submenu instead — the reader
            # validates L1 against the ELECTED module at open time,
            # so a 4000 file needs the Transportation module elected
            # (transport-grid run 46682882071).
            menu_text = module if module is not None else LP_MENU_TEXT
            opened = False
            menu_errors = []
            try:
                main.child_window(title="MainMenu",
                                  control_type="MenuItem").click_input()
                self.log("clicked MainMenu")
                time.sleep(0.5)
                self._dump_identifiers(main, "after-mainmenu")
                # Exact title: the regex matched TWO "Linear Programming"
                # MenuItems in run 10 (ElementAmbiguousError) — the
                # popup items appear twice in the UIA tree (top-level
                # Menu + nested Dialog->Menu; trans2 dump proves it
                # for 'Transportation model' too). found_index=0 picks
                # the first, the same trick that worked for Algebraic
                # / Final solution (runs 23-24).
                main.child_window(title=menu_text,
                                  control_type="MenuItem",
                                  found_index=0).click_input()
                self.log(f"clicked {menu_text} menu (UIA)")
                time.sleep(0.5)
                self._dump_identifiers(main, "after-lp")
                # Submodule (e.g. Network -> "Spanning"): matched by
                # SUBSTRING, because the exact caption is unknown until
                # a probe dumps the popup. A failed submodule click is
                # NOT fatal -- the module may elect directly, and the
                # election fallback + Path B take over below.
                if submodule is not None:
                    try:
                        main.child_window(
                            title_re=f".*{re.escape(submodule)}.*",
                            control_type="MenuItem",
                            found_index=0).click_input()
                        self.log(f"clicked submodule matching "
                                 f"{submodule!r} (UIA)")
                        time.sleep(0.5)
                        self._dump_identifiers(main, "after-submodule")
                    except Exception as e_sub:
                        self.log(f"submodule click failed (non-fatal): "
                                 f"{e_sub!r}")
                main.child_window(title=SELECT_EXISTING_FILE,
                                  control_type="MenuItem").click_input()
                self.log("clicked Select Existing File (UIA)")
                opened = True
            except Exception as e_uia:
                menu_errors.append(f"UIA: {e_uia!r}")
                self.log(f"UIA menu path failed, trying win32 menu_select: {e_uia!r}")
                try:
                    from pywinauto import Application as App32
                    app32 = App32(backend="win32").connect(
                        process=self.proc.pid, timeout=10)
                    main32 = app32.window(title="TORA  ",
                                          class_name="ThunderRT6FormDC")
                    main32.wait("visible", timeout=10)
                    main32.menu_select(
                        f"MainMenu -> {menu_text} -> {SELECT_EXISTING_FILE}")
                    self.log(f"win32 menu_select worked: MainMenu -> {menu_text} -> Select Existing File")
                    opened = True
                except Exception as e32:
                    menu_errors.append(f"win32: {e32!r}")
                    self.log(f"win32 menu_select failed: {e32!r}")
                    if module is not None:
                        # No keyboard fallback for non-LP modules
                        # (Alt+L, S is LP-specific); the election
                        # fallback below + Path B take over.
                        self.log("no keyboard fallback for non-LP module")
                    else:
                        try:
                            from pywinauto.keyboard import send_keys
                            main.set_focus()
                            time.sleep(0.5)
                            send_keys("%l")
                            time.sleep(0.5)
                            send_keys("s")
                            time.sleep(1.0)
                            self.log("keyboard fallback Alt+L, S sent")
                            opened = True
                        except Exception as e_kb:
                            menu_errors.append(f"keyboard: {e_kb!r}")
                            self.log(f"keyboard fallback failed: {e_kb!r}")
            if opened:
                # Verify the menu path really opened the dialog — win32
                # menu_select "succeeds" without navigating (run 11: the
                # popup stayed open). If no dialog, fall back to Path B.
                time.sleep(1.0)
                if not app.window(title_re=".*Open.*").exists(timeout=3):
                    self.log("menu path claimed success but no Open dialog; "
                             "falling back to the radio path")
                    opened = False
            if not opened and module is not None:
                # Election fallback: Path A did not open the dialog,
                # so elect the module directly (MainMenu -> module
                # item, then Escape to close any submenu) and let
                # Path B open the file dialog with the module elected.
                # Failure here is fatal: without the election the
                # reader rejects the file (module-mismatch warning).
                try:
                    main.child_window(title="MainMenu",
                                      control_type="MenuItem").click_input()
                    self.log("clicked MainMenu (module election)")
                    time.sleep(0.5)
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
                            time.sleep(0.5)
                    if not elected:
                        raise ToraGuiStepError(
                            "solve/elect-module",
                            f"module item {module!r} not found after "
                            "reopening the MainMenu popup")
                    self.log(f"elected module {module!r}")
                    time.sleep(0.5)
                    if submodule is not None:
                        try:
                            main.child_window(
                                title_re=f".*{re.escape(submodule)}.*",
                                control_type="MenuItem",
                                found_index=0).click_input()
                            self.log(f"clicked submodule matching "
                                     f"{submodule!r} (election)")
                            time.sleep(0.5)
                            self._dump_identifiers(main, "after-submodule")
                        except Exception as e_sub:
                            self.log(f"submodule click failed (election, "
                                     f"non-fatal): {e_sub!r}")
                    try:
                        from pywinauto.keyboard import send_keys
                        send_keys("{ESC}")
                    except Exception:
                        pass
                    time.sleep(0.5)
                    self._dump_identifiers(main, "after-module-elect")
                except Exception as e_mod:
                    raise ToraGuiStepError(
                        "solve/elect-module",
                        f"could not elect module {module!r}: {e_mod!r}"
                        ) from e_mod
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
                        time.sleep(0.5)
                    except Exception:
                        pass
                    dialog_found = False
                    for attempt_no, radio_title in (
                            (1, "Option2"),
                            (2, "Read Exisiting file")):
                        try:
                            radio = main.child_window(title=radio_title,
                                                      control_type="RadioButton")
                            radio.click_input()
                            time.sleep(0.5)
                            # Re-find for the check: the wrapper used for
                            # the click can go stale (run 13: is_selected
                            # raised ElementNotFoundError on it).
                            try:
                                sel = main.child_window(
                                    title=radio_title,
                                    control_type="RadioButton").is_selected()
                            except Exception as e:
                                sel = f"unknown ({e!r})"
                            self.log(f"attempt {attempt_no}: radio '{radio_title}' "
                                     f"is_selected: {sel}")
                        except Exception as e_r:
                            self.log(f"attempt {attempt_no}: radio click failed: {e_r!r}")
                            continue
                        # Lower "Option1" radio = Scientific Notation;
                        # its label text (Label5) sits to its right.
                        try:
                            opts = main.descendants(title="Option1",
                                                    control_type="RadioButton")
                            sci = max(opts, key=lambda w: w.rectangle().top)
                            r = sci.rectangle()
                            x = r.right + 100
                            y = (r.top + r.bottom) // 2
                        except Exception as e_o:
                            # Fallback: known rects from DIALOG-TRIGGER.md
                            # (Scientific radio L407,T318,R424,B331; form
                            # geometry identical in every run dump).
                            self.log(f"attempt {attempt_no}: Option1 lookup "
                                     f"failed ({e_o!r}); using known Label5 "
                                     "coords (524, 324)")
                            x, y = 524, 324
                        from pywinauto import mouse
                        mouse.click(coords=(x, y))
                        self.log(f"attempt {attempt_no}: clicked Label5 at "
                                 f"screen ({x}, {y})")
                        time.sleep(2.0)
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
                        if app.window(title_re=".*Open.*").exists(timeout=5):
                            self.log(f"attempt {attempt_no}: Open dialog appeared")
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
            # Path A should have opened the file dialog directly.
            # (Path B raises before reaching here.)
            # Run 10: win32 menu_select "worked" yet no "Open" dialog
            # appeared in 10 s. Record the actual state first: process
            # windows (a dialog shows up here with its title) +
            # identifiers + screenshot, then wait for the dialog.
            time.sleep(1.0)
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
            time.sleep(1.0)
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
            time.sleep(1.0)
            # Clicking SOLVE Menu first pops a "Save?" dialog ("Do you
            # wish to save data?", Yes/No/Cancel — run 19). It is a
            # CHILD of the input-screen form, not a top-level window:
            # run 20's app.window(title="Save?") timed out while the
            # dump (taken 1 s later) shows it under the form. So find
            # it under grid. Answer No (data already matches the file)
            # and continue to the solve menu.
            try:
                save_dlg = grid.child_window(title="Save?",
                                             control_type="Window")
                save_dlg.wait("visible", timeout=5)
                save_dlg.child_window(title="No",
                                      control_type="Button").click_input()
                self.log("answered Save? with No")
                time.sleep(1.0)
            except Exception as e_save:
                self.log(f"no Save? dialog under the form: {e_save!r}")
                # Transport (TRANS-FULL2, run 46693098806) pops the
                # Save? dialog as a TOP-LEVEL #32770 window, not a
                # child of the input form. Try that before giving up.
                try:
                    top_save = app.window(class_name="#32770",
                                          title="Save?")
                    top_save.wait("visible", timeout=5)
                    top_save.child_window(title="No",
                                          control_type="Button").click_input()
                    self.log("answered top-level Save? with No")
                    time.sleep(1.0)
                except Exception as e_save2:
                    self.log(f"no top-level Save? either: {e_save2!r}")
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
            time.sleep(1.0)
            self._log_process_windows()
            self._dump_identifiers(grid, "after-solve-problem")
            # solve_mode "ip": NO Algebraic/Final solution/
            # Iterations submenu exists for IP (FASE-3-INTEGER
            # §7) — the B&B runs directly after "Solve Problem",
            # so skip straight to the output screen below.
            if solve_mode == "ip":
                self.log("IP solve mode: skipping Algebraic/Final solution")
                time.sleep(2.0)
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
                time.sleep(2.0)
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
                time.sleep(2.0)
                self._log_process_windows()
                self._dump_identifiers(grid, "after-solve-problem-flow")
            elif solve_mode == "queuing":
                # Queuing: "Solve Problem" (already clicked) runs the
                # solver directly -- the popup holds only "Solve
                # Problem" (QUEUE-SOLVE, run 46770986537), no submenu.
                self.log("Queuing solve mode: no submenu")
                time.sleep(2.0)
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
            time.sleep(2.0)
            self._log_process_windows()
            try:
                out_form2 = app.window(title_re="^TORA ",
                                       class_name="ThunderRT6FormDC")
                self._dump_identifiers(out_form2, "after-go-output-click")
            except Exception as e_d:
                self.log(f"after-go-output dump failed: {e_d!r}")
            time.sleep(2.0)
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
                    combo.select("Automated B&B")
                    self.log("selected Automated B&B output option")
                except Exception as e_cb:
                    self.log(f"IP output-option select failed: {e_cb!r}")
                time.sleep(2.0)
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
                    combo_q.select("Scenario1")
                    self.log("selected Scenario1 output option")
                except Exception as e_cb:
                    raise ToraGuiStepError(
                        "solve/select-output-option",
                        f"Queuing output-option select failed: {e_cb!r}")
                time.sleep(2.0)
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
                    combo_from.select(f"N{from_node}")
                    combo_to = out_form_s.child_window(
                        auto_id="11", control_type="ComboBox",
                        found_index=0)
                    combo_to.wait("visible", timeout=10)
                    combo_to.select(f"N{to_node}")
                    self.log(f"selected From N{from_node} / To N{to_node}")
                except Exception as e_cb:
                    raise ToraGuiStepError(
                        "solve/select-from-to",
                        f"Shortest From/To select failed: {e_cb!r}")
                time.sleep(2.0)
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
                    combo_f.select("Maximum flows")
                    self.log("selected Maximum flows output option")
                except Exception as e_cb:
                    raise ToraGuiStepError(
                        "solve/select-output-option",
                        f"Flow output-option select failed: {e_cb!r}")
                time.sleep(2.0)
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
            time.sleep(2.0)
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

    def _setup_file_printer(self) -> str:
        """Install a Generic / Text Only printer to a file port and
        make it the default, so TORA's "Write to Printer" writes the
        OUTPUT SUMMARY to a text file instead of erroring (probe 1:
        Run-time error 482 with no working default printer; probe 2:
        file created, no error, once the file printer was default).
        Idempotent per driver instance; returns the txt path.
        """
        txt_path = os.path.join(self.workdir, "tora-out.txt")
        if self._file_printer_ready:
            return txt_path

        def ps(script: str):
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, text=True, timeout=120)
            return r.returncode, (r.stdout + r.stderr)[:500]

        # Remove leftovers from a previous run (ignore errors).
        ps(f"Remove-Printer -Name '{PRINT_PRINTER_NAME}' "
           "-ErrorAction SilentlyContinue; "
           f"Remove-PrinterPort -Name '{txt_path}' "
           "-ErrorAction SilentlyContinue")
        rc, out = ps("Add-PrinterDriver -Name 'Generic / Text Only'")
        self.log(f"Add-PrinterDriver rc={rc}: {out!r}")
        rc, out = ps(f"Add-PrinterPort -Name '{txt_path}'")
        self.log(f"Add-PrinterPort rc={rc}: {out!r}")
        rc, out = ps(
            f"Add-Printer -Name '{PRINT_PRINTER_NAME}' "
            "-DriverName 'Generic / Text Only' "
            f"-PortName '{txt_path}'")
        self.log(f"Add-Printer rc={rc}: {out!r}")
        if rc != 0:
            raise ToraGuiStepError(
                "solve/setup-file-printer",
                f"Add-Printer failed (rc={rc}): {out}")
        ps("rundll32 printui.dll,PrintUIEntry /y /n "
           f"'{PRINT_PRINTER_NAME}'")
        _, out2 = ps(f"(Get-Printer -Name '{PRINT_PRINTER_NAME}').Name")
        if PRINT_PRINTER_NAME not in out2:
            raise ToraGuiStepError(
                "solve/setup-file-printer",
                f"could not set {PRINT_PRINTER_NAME} as default: {out2!r}")
        self._file_printer_ready = True
        self.log(f"file printer {PRINT_PRINTER_NAME} ready -> {txt_path}")
        return txt_path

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

    def _read_print_output(self, out_form) -> str:
        """Click "Write to Printer" and read the file TORA prints.

        The file printer (see _setup_file_printer) must be the
        default first. A stale txt is deleted before the click so a
        leftover can never be mistaken for a fresh result. A copy is
        saved next to the screenshot for the evidence artifact.
        Raises ToraGuiStepError on any failure — never returns a
        guessed or partial solution.
        """
        txt_path = self._setup_file_printer()
        if os.path.exists(txt_path):
            os.remove(txt_path)
        # Modal informational dialogs (Network 'Optimum') block the
        # output screen's buttons while open -- dismiss first.
        self._dismiss_modal_dialogs()
        time.sleep(0.5)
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
        time.sleep(3.0)
        # Error dialog? (probe 1: VB6 "Run-time error '482'" when no
        # working default printer existed.) Dismiss and fail loudly.
        # The dialog is a CHILD of the TORA form (title vbTora98),
        # not a top-level window. Read its text first: QUEUE-SOLVE3
        # proved the same vbTora98 child can carry a DIFFERENT error
        # ("Run-time error '6': Overflow" when the scenario was
        # selected) -- the old code mislabeled every such dialog
        # as a printer error.
        try:
            err = out_form.child_window(title="vbTora98")
            err.wait("exists", timeout=3)
            err_text = ""
            try:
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
        except ToraGuiStepError:
            raise
        except Exception:
            pass  # no error dialog — the expected case
        if not os.path.exists(txt_path):
            # The click may have landed while a modal dialog (Network
            # 'Optimum') was still appearing -- dismiss and retry
            # once before failing loudly (NET-SOLVE round 2: the
            # dialog was not yet visible at the first dismissal).
            self.log("no print file after first click; dismissing "
                     "modal dialogs and retrying Write to Printer")
            self._dismiss_modal_dialogs()
            time.sleep(0.5)
            try:
                out_form.child_window(title="Write to Printer",
                                      control_type="Button").click_input()
                self.log("retried Write to Printer (UIA)")
            except Exception:
                try:
                    self._click_print_button_win32()
                    self.log("retried Write to Printer (win32)")
                except Exception:
                    pass
            time.sleep(3.0)
        if not os.path.exists(txt_path):
            raise ToraGuiStepError(
                "solve/print-to-file",
                f"Write to Printer produced no file at {txt_path}")
        with open(txt_path, "rb") as f:
            raw = f.read()
        if not raw.strip():
            raise ToraGuiStepError(
                "solve/print-to-file",
                f"print file at {txt_path} is empty")
        text = raw.decode("cp1252", errors="replace")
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
