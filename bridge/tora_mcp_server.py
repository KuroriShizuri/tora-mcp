#!/usr/bin/env python3
"""TORA MCP server (stdio) — the agent-facing API for the REAL TORA.

Run from Bash:
    python tora_mcp_server.py
(or: python -m tora_mcp_server from the bridge/ directory)

Transport: stdio JSON-RPC (MCP). No HTTP server, no Cursor-specific
anything — any Bash-based MCP client (Claude Code CLI, Codex CLI, Pi,
OpenCode) can spawn it; see configs/ for examples.

Solves run SILENT by default: the hidden-desktop worker (E3) +
P2 closed-loop keystrokes — 8/8 modules correct, 0 focus steals,
0.0 s flash, ~10-12 s/solve (GH runs 46913328613, 46914822280,
46915407603). The TORA window never appears on the user's screen,
so multitasking is never disturbed. Pass silent=false to a solve
tool for the visible driver instead (debugging); the silent path
itself retries once through the visible driver on blind failure,
logged in the result's "silent" evidence key.

Tools:
  solve_linear_programming  write LP file -> run REAL TORA.exe (Windows
                            GUI driver) -> parse Output Summary -> JSON.
                            On non-Windows the tool FAILS HONESTLY with
                            status=unsupported_platform and returns the
                            written problem file path, so a Windows run
                            can pick it up. It NEVER computes a solution
                            itself.
  solve_integer_programming same, for IP (B&B): writes an IP file (L1
                            5000), runs TORA with solve_mode="ip", picks
                            the "Automated B&B" output option, parses the
                            OPTIMAL SOLUTION block. Proven by IP-OUTPUT2
                            (run 46695408217): Reddy IP -> z=20, (4,0).
  solve_transportation      same, for Transportation (balanced only):
                            writes a Transport file (L1 4000), runs TORA
                            with solve_mode="transport", parses the
                            allocation table. Proven by TRANS-SOLVE2 (run
                            46695005779): 2x2 -> cost 60 at (10,0,5,15).
  solve_game                same, for a two-person zero-sum game: writes
                            a Game file (L1 9000), runs TORA with
                            solve_mode="game" (Solve Problem -> LP-based),
                            parses "Value of the game" + both mixes.
                            Proven by GAME-SOLVE4 (run 46773437829):
                            [[2,5],[1,3]] -> value 2.00, saddle (A1,B1).
  solve_network             same, for a Network model: MST (L1 7001,
                            solve_mode="network", submodule "Minimal Spanning Tree"),
                            Shortest Route Floyd (L1 7002,
                            solve_mode="shortest", submodule "Shortest Route",
                            From/To picked on the output screen), and
                            Max Flow (L1 7004, solve_mode="flow",
                            submodule "Maximal Flow", "Maximum flows" output
                            option). Proven by NET-SOLVE4 (run
                            46773444052): 4 nodes -> length 6.00, edges
                            1-2/2-3/1-4; NETWORK-SHORTEST-SOLVE2 (run
                            46782593334): N1->N4 = 3.00 via 1-2-3-4;
                            NETWORK-FLOW-SOLVE4 (run 46783803452):
                            Maximum flow = 14.00.
  solve_queuing             same, for a Queuing (M/M/c) model, ONE
                            scenario: writes a Queuing file (L1 6000),
                            runs TORA with solve_mode="queuing" (Solve
                            Problem -> Go To Output Screen -> select
                            the "Scenario1" output option), parses the
                            QUEUEING OUTPUT ANALYSIS. Proven by
                            QUEUE-SOLVE14 (run 46779693844): M/M/1
                            lambda=2, mu=3, c=1 -> Ls 2.00, Lq 1.33,
                            Ws 1.00, Wq 0.67, Rho 0.67. Limits default
                            to "infinity" (the literal TORA itself
                            uses); empty limits read as 0 and overflow
                            the solver, so they are refused.
  write_lp_file             write a TORA-format LP file from structured
                            input (works on any platform; the file is
                            byte-compatible with TORA's own test.txt).
  list_modules              TORA modules from RE + per-module driver status.
  tora_status               platform / tora.exe / driver availability.

Environment:
  TORA_EXE   path to tora.exe (default: C:\\Program Files\\vbTora98\\tora.exe)
  TORA_WORKDIR  directory for generated problem files (default: cwd)
"""
from __future__ import annotations

import os
import secrets
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.mcpserver import MCPServer  # mcp 2.x: FastMCP renamed  # noqa: E402

from tora_driver import (  # noqa: E402
    MODULES, ToraDriver, ToraError, ToraWindowsOnlyError, find_tora, is_windows,
)
from tora_problem import (GameProblem, IPProblem, LPConstraint,  # noqa: E402
                          LPProblem, NetworkProblem, QueuingProblem,
                          TransportProblem)
from tora_silent import SilentToraDriver  # noqa: E402
from tora_cli import _missing_ocx, ocx_setup_hint  # noqa: E402

mcp = MCPServer("tora")

# Default solve path: the PROVEN silent config — hidden-desktop worker
# (E3) + P2 closed-loop keystrokes: 8/8 modules correct, 0 focus
# steals, 0.0 s flash, ~10-12 s/solve (GH runs 46913328613,
# 46914822280, 46915407603). The visible driver stays as the fallback
# (silent=false) and as the silent module's own one automatic retry
# on blind failure (logged inside the "silent" evidence key).
SILENT_STRATEGY = "e3"
SILENT_MENU_MECH = "p2"


def _solve(path: str, module: str | None, solve_mode: str,
           submodule: str | None = None, from_node: int = 1,
           to_node: int | None = None, silent: bool = True,
           workdir: str | None = None,
           printer_name: str | None = None) -> dict:
    """Run one solve: silent (default) or the visible driver.

    module=None means LP: the visible driver elects "Linear
    Programming" itself for module=None, while the silent driver
    needs the name, so it gets it here. The returned dict is the
    visible driver's parsed result, plus a "silent" evidence key
    (strategy, per-step methods, seconds, steal count, fallback)
    on the silent path.

    Case 9 (v3 battery): `workdir` is the call's own fresh dir
    and `printer_name` its own printer — concurrent solves must
    share NEITHER, or they cross-contaminate silently (lp-B got
    36.0 for a 26.0 problem; transport got 36.0 for 60.0). The
    per-call printer is removed best-effort in the finally, once
    the solve (and its worker) is done, so printers do not
    accumulate on the machine.
    """
    wd = workdir or _workdir()
    inner = None
    try:
        if silent:
            # Log to stderr (never stdout: that is the MCP protocol
            # pipe). Without this the blind-failure reason is swallowed
            # by SilentToraDriver's no-op default log — run 46917578948
            # fell back to visible on all six calls with no diagnosable
            # reason anywhere.
            driver = SilentToraDriver(workdir=wd,
                                      strategy=SILENT_STRATEGY,
                                      menu_mech=SILENT_MENU_MECH,
                                      printer_name=printer_name,
                                      log=lambda *a: print(
                                          "[mcp-silent]", *a,
                                          file=sys.stderr, flush=True))
            inner = driver.driver
            return driver.solve(path, module=module or "Linear Programming",
                                solve_mode=solve_mode, submodule=submodule,
                                from_node=from_node, to_node=to_node)
        driver = ToraDriver(workdir=wd, printer_name=printer_name)
        inner = driver
        return driver.solve_lp_file(path, module=module,
                                    solve_mode=solve_mode,
                                    submodule=submodule, from_node=from_node,
                                    to_node=to_node)
    finally:
        if inner is not None:
            try:
                inner.restore_default_printer()
            except Exception:
                pass
        if inner is not None and printer_name is not None:
            try:
                inner.remove_file_printer()
            except Exception:
                pass


def _workdir() -> str:
    d = os.environ.get("TORA_WORKDIR") or os.getcwd()
    os.makedirs(d, exist_ok=True)
    return d


def _call_workdir() -> str:
    """Fresh per-call workdir under the base workdir (case 9).

    Each MCP solve gets its own directory, so concurrent solves
    never share tora-out.txt / problem files. The directory is
    NOT deleted after the solve — it holds the evidence
    (problem file + print copy) for the run.
    """
    return tempfile.mkdtemp(prefix="tora-call-", dir=_workdir())


def _call_printer_name() -> str:
    """Fresh per-call printer name (case 9).

    Each MCP solve gets its own Generic / Text Only printer +
    file port, so a concurrent solve's printer setup cannot
    remove or re-point another solve's printer mid-solve (v3
    case 9's transport 482: the shared printer was removed by a
    concurrent setup). Removed best-effort after the solve.
    """
    return "ToraTextOut-" + secrets.token_hex(4)


def _lp_from_args(title: str, sense: str, variables: list[str],
                  objective: list[float], constraints: list[dict],
                  lower_bounds=None, upper_bounds=None,
                  integer_flags=None) -> LPProblem:
    cons = [
        LPConstraint([float(x) for x in c["coeffs"]], c["sense"], float(c["rhs"]))
        for c in constraints
    ]
    return LPProblem(
        title=title, sense=sense, var_names=list(variables),
        objective=[float(x) for x in objective], constraints=cons,
        lower_bounds=lower_bounds, upper_bounds=upper_bounds,
        integer_flags=integer_flags,
    )


@mcp.tool()
def solve_linear_programming(title: str, sense: str, variables: list[str],
                             objective: list[float], constraints: list[dict],
                             lower_bounds: list[float] | None = None,
                             upper_bounds: list[str] | None = None,
                             integer_flags: list[str] | None = None,
                             filename: str = "problem.txt",
                             silent: bool = True) -> dict:
    """Solve an LP with the REAL TORA (Windows GUI driver).

    Input: structured LP. Output: {"status", "objective_value",
    "variables", "raw_text", "problem_file"} from TORA's Output Summary.
    Silent by default (hidden-desktop worker, 0 focus steals, ~10-12 s);
    pass silent=false for the visible driver (its window opens on the
    user's screen). On non-Windows: {"status": "unsupported_platform",
    ...} + the written problem file path. Never computes a solution
    itself.
    """
    try:
        problem = _lp_from_args(title, sense, variables, objective,
                                constraints, lower_bounds, upper_bounds,
                                integer_flags)
        call_dir = _call_workdir()
        printer = _call_printer_name()
        driver = ToraDriver(workdir=call_dir)
        path = driver.write_problem(problem, filename)
        if not is_windows():
            return {"status": "unsupported_platform",
                    "error": "TORA.exe is a Windows GUI app; this machine is "
                             f"{os.name}/{sys.platform}. Problem file written "
                             "and ready for a Windows run.",
                    "problem_file": path}
        return _solve(path, None, "lp", silent=silent, workdir=call_dir, printer_name=printer)
    except (ToraError, ValueError, RuntimeError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def solve_integer_programming(title: str, sense: str, variables: list[str],
                              objective: list[float], constraints: list[dict],
                              lower_bounds: list[float] | None = None,
                              upper_bounds: list[str] | None = None,
                              filename: str = "problem-ip.txt",
                              silent: bool = True) -> dict:
    """Solve an IP with the REAL TORA (Windows GUI driver, B&B).

    Same contract as solve_linear_programming, but the file is an IP
    file (L1 5000, integer flags default "y") and the driver runs
    solve_mode="ip" (no Algebraic submenu; "Automated B&B" output
    option picked before printing). Output: {"status",
    "objective_value", "variables", "raw_text", "problem_file"} from
    the B&B OPTIMAL SOLUTION block. Silent by default; pass
    silent=false for the visible driver. On non-Windows:
    {"status": "unsupported_platform", ...} + the written file path.
    Never computes a solution itself.
    """
    try:
        cons = [
            LPConstraint([float(x) for x in c["coeffs"]], c["sense"],
                         float(c["rhs"]))
            for c in constraints
        ]
        problem = IPProblem(
            title=title, sense=sense, var_names=list(variables),
            objective=[float(x) for x in objective], constraints=cons,
            lower_bounds=lower_bounds,
            upper_bounds=upper_bounds,
            integer_flags=["y"] * len(variables))
        call_dir = _call_workdir()
        printer = _call_printer_name()
        driver = ToraDriver(workdir=call_dir)
        path = driver.write_problem(problem, filename)
        if not is_windows():
            return {"status": "unsupported_platform",
                    "error": "TORA.exe is a Windows GUI app; this machine is "
                             f"{os.name}/{sys.platform}. Problem file written "
                             "and ready for a Windows run.",
                    "problem_file": path}
        return _solve(path, "Integer programming", "ip", silent=silent, workdir=call_dir, printer_name=printer)
    except (ToraError, ValueError, RuntimeError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def solve_transportation(title: str, sources: list[str],
                         destinations: list[str],
                         costs: list[list[float]], supply: list[float],
                         demand: list[float],
                         filename: str = "problem-trans.txt",
                         silent: bool = True) -> dict:
    """Solve a BALANCED Transportation problem with the REAL TORA.

    Same contract as solve_linear_programming, but the file is a
    Transport file (L1 4000, 7-line header, (m+2)x(n+2) data rows)
    and the driver runs solve_mode="transport" (Solve Problem ->
    Final solution, no Algebraic level). Output: {"status",
    "objective_value", "allocations", "raw_text", "problem_file"}
    from the TRANSPORTATION MODEL OUTPUT SUMMARY. Supply total must
    equal demand total (unbalanced problems are rejected by the
    writer). Silent by default; pass silent=false for the visible
    driver. On non-Windows: {"status": "unsupported_platform",
    ...} + the written file path. Never computes a solution itself.
    """
    try:
        problem = TransportProblem(
            title=title, source_names=list(sources),
            dest_names=list(destinations),
            costs=[[float(x) for x in row] for row in costs],
            supply=[float(x) for x in supply],
            demand=[float(x) for x in demand])
        call_dir = _call_workdir()
        printer = _call_printer_name()
        driver = ToraDriver(workdir=call_dir)
        path = driver.write_problem(problem, filename)
        if not is_windows():
            return {"status": "unsupported_platform",
                    "error": "TORA.exe is a Windows GUI app; this machine is "
                             f"{os.name}/{sys.platform}. Problem file written "
                             "and ready for a Windows run.",
                    "problem_file": path}
        return _solve(path, "Transportation model", "transport",
                      silent=silent, workdir=call_dir, printer_name=printer)
    except (ToraError, ValueError, RuntimeError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def solve_game(title: str, payoffs: list[list[float]],
               filename: str = "problem-game.txt",
               silent: bool = True) -> dict:
    """Solve a two-person zero-sum game with the REAL TORA.

    Same contract as solve_linear_programming, but the file is a
    Game file (L1 9000, 7-line header, m x n payoffs row-major)
    and the driver runs solve_mode="game" (Solve Problem ->
    LP-based, the general method; Graphical only works for 2xn /
    mx2 games). Output: {"status", "value", "a_mix", "b_mix",
    "payoffs", "raw_text", "problem_file"} from the TWO-PERSON
    ZERO-SUM GAME (LP SOLUTION) summary. The value + mixes are
    validated as a Nash equilibrium (no pure row/column beats the
    value). Silent by default; pass silent=false for the visible
    driver. On non-Windows: {"status": "unsupported_platform",
    ...} + the written file path. Never computes a solution itself.
    """
    try:
        problem = GameProblem(
            title=title,
            payoffs=[[float(x) for x in row] for row in payoffs])
        call_dir = _call_workdir()
        printer = _call_printer_name()
        driver = ToraDriver(workdir=call_dir)
        path = driver.write_problem(problem, filename)
        if not is_windows():
            return {"status": "unsupported_platform",
                    "error": "TORA.exe is a Windows GUI app; this machine is "
                             f"{os.name}/{sys.platform}. Problem file written "
                             "and ready for a Windows run.",
                    "problem_file": path}
        return _solve(path, "Zero-Sum Games", "game", silent=silent, workdir=call_dir, printer_name=printer)
    except (ToraError, ValueError, RuntimeError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def solve_network(title: str, weights: list[list[float]],
                  subtype: str = "mst",
                  from_node: int = 1, to_node: int | None = None,
                  filename: str = "problem-net.txt",
                  silent: bool = True) -> dict:
    """Solve a Network model (MINIMAL SPANNING TREE, SHORTEST
    ROUTE (Floyd), or MAXIMUM FLOW) with the REAL TORA.

    Same contract as solve_linear_programming, but the file is a
    Network file (L1 7001 for MST / 7002 for Shortest / 7004 for
    Max Flow, 6-line header, (n+1)x(n+1) matrix + one extra
    field). MST runs the driver with solve_mode="network" (module
    "Network models", submodule "Minimal Spanning Tree"). Output: {"status",
    "length", "edges", "raw_text", "problem_file"} from the
    MINIMAL SPANNING TREE OUTPUT SUMMARY. The length is validated
    against an independent Kruskal recompute. Shortest Route runs
    the driver with solve_mode="shortest" (module "Network
    models", submodule "Shortest Route", Solve Problem -> "Shortest
    routes" -> format screen -> pick From/To on the output
    screen). Output: {"status", "algorithm", "from_node",
    "to_node", "distance", "route", "raw_text", "problem_file"}
    from the SHORTEST ROUTES -- FLOYD'S OUTPUT SUMMARY. The
    distance + route are validated against an independent
    Bellman-Ford recompute. from_node defaults to 1, to_node to
    the last node. Max Flow runs the driver with
    solve_mode="flow" (module "Network models", submodule
    "Maximal Flow", Solve Problem -> format screen -> select the
    "Maximum flows" output option). Output: {"status", "value",
    "flows", "raw_text", "problem_file"} from the MAXIMUM FLOW
    -- OUTPUT SUMMARY. The value + flow matrix are validated
    against an independent Edmonds-Karp recompute. Source is
    always N1 and sink always Nn -- TORA's Flow output screen
    offers no source/sink selection, so from_node/to_node are
    ignored for subtype="flow". Proven by NET-SOLVE4 (run
    46773444052): 4 nodes -> length 6.00, edges 1-2/2-3/1-4; by
    NETWORK-SHORTEST-SOLVE2 (run 46782593334): N1->N4 = 3.00
    via 1-2-3-4; and by NETWORK-FLOW-SOLVE4 (run 46783803452):
    Maximum flow in network = 14.00 (flows N1->N2 4, N1->N3 10,
    N2->N4 4, N3->N4 10). The Dijkstra algorithm is NOT proven
    -- the "Shortest routes" click lands on the Floyd path. Silent
    by default; pass silent=false for the visible driver. On
    non-Windows: {"status": "unsupported_platform", ...} + the
    written file path. Never computes a solution itself.
    """
    try:
        if subtype not in ("mst", "shortest", "flow"):
            return {"status": "error",
                    "error": f"Network subtype {subtype!r} is not "
                             "supported yet: only 'mst' (Minimal "
                             "Spanning Tree), 'shortest' (Shortest "
                             "Route, Floyd) and 'flow' (Max Flow) are "
                             "proven end-to-end."}
        problem = NetworkProblem(
            title=title, subtype=subtype,
            weights=[[float(x) for x in row] for row in weights])
        n = problem.n
        if subtype == "shortest":
            if not (1 <= int(from_node) <= n):
                return {"status": "error",
                        "error": f"from_node {from_node} outside 1..{n}"}
            if to_node is not None and not (1 <= int(to_node) <= n):
                return {"status": "error",
                        "error": f"to_node {to_node} outside 1..{n}"}
        call_dir = _call_workdir()
        printer = _call_printer_name()
        driver = ToraDriver(workdir=call_dir)
        path = driver.write_problem(problem, filename)
        if not is_windows():
            return {"status": "unsupported_platform",
                    "error": "TORA.exe is a Windows GUI app; this machine is "
                             f"{os.name}/{sys.platform}. Problem file written "
                             "and ready for a Windows run.",
                    "problem_file": path}
        if subtype == "shortest":
            return _solve(path, "Network models", "shortest",
                          submodule="Shortest Route",
                          from_node=int(from_node),
                          to_node=(None if to_node is None
                                   else int(to_node)),
                          silent=silent, workdir=call_dir, printer_name=printer)
        if subtype == "flow":
            return _solve(path, "Network models", "flow",
                          submodule="Maximal Flow", silent=silent, workdir=call_dir, printer_name=printer)
        return _solve(path, "Network models", "network",
                      submodule="Minimal Spanning Tree", silent=silent, workdir=call_dir, printer_name=printer)
    except (ToraError, ValueError, RuntimeError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def solve_queuing(title: str, lambda_rate: float, mu: float,
                  servers: int = 1,
                  system_limit: float | str | None = None,
                  source_limit: float | str | None = None,
                  filename: str = "problem-queue.txt",
                  silent: bool = True) -> dict:
    """Solve a Queuing (M/M/c) model, ONE scenario, with the REAL TORA.

    Same contract as solve_linear_programming, but the file is a
    Queuing file (L1 6000, 6-line header, one row of 5 fields:
    Lambda, Mu, Nbr. of Servers, System Limit, Source Limit) and
    the driver runs solve_mode="queuing" (Solve Problem -> Go To
    Output Screen -> select the "Scenario1" output option). Output:
    {"status", "scenario", "model", "system_limit",
    "source_limit", "lambda", "mu", "lambda_eff", "rho", "ls",
    "lq", "ws", "wq", "pn", "pn_cum", "raw_text", "problem_file"}
    from the QUEUEING OUTPUT ANALYSIS. The metrics are validated
    against an independent M/M/c/K/N birth-death recompute.
    Limits default to "infinity" (the literal TORA itself uses --
    proven by QUEUE-SOLVE14, run 46779693844: M/M/1 lambda=2,
    mu=3, c=1 -> Ls 2.00, Lq 1.33, Ws 1.00, Wq 0.67, Rho 0.67).
    Pass a finite number for a finite limit; "infinity" (or None)
    for unbounded. Empty limits are NOT accepted -- TORA reads
    them as 0 and its solver overflows (rounds 3/5/6). A system
    limit above the source limit, and lambda >= mu*c with both
    limits infinite, are refused up front (TORA's own validator
    rejects them). Silent by default; pass silent=false for the
    visible driver. On non-Windows: {"status":
    "unsupported_platform", ...} + the written file path. Never
    computes a solution itself.
    """
    try:
        problem = QueuingProblem(
            title=title,
            scenarios=[[float(lambda_rate), float(mu), int(servers),
                        "infinity" if system_limit is None
                        else system_limit,
                        "infinity" if source_limit is None
                        else source_limit]])
        # Case 17 v4: per-call workdir + printer (fix-round-4
        # regression — the other five tools assign both, this one
        # referenced call_dir/printer in _solve() without ever
        # assigning them, so every call raised NameError).
        call_dir = _call_workdir()
        printer = _call_printer_name()
        driver = ToraDriver(workdir=call_dir)
        path = driver.write_problem(problem, filename)
        if not is_windows():
            return {"status": "unsupported_platform",
                    "error": "TORA.exe is a Windows GUI app; this machine is "
                             f"{os.name}/{sys.platform}. Problem file written "
                             "and ready for a Windows run.",
                    "problem_file": path}
        return _solve(path, "Queuing analysis", "queuing",
                      silent=silent, workdir=call_dir, printer_name=printer)
    except (ToraError, ValueError, RuntimeError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def write_lp_file(title: str, sense: str, variables: list[str],
                  objective: list[float], constraints: list[dict],
                  lower_bounds: list[float] | None = None,
                  upper_bounds: list[str] | None = None,
                  integer_flags: list[str] | None = None,
                  filename: str = "problem.txt") -> dict:
    """Write a TORA-format LP problem file from structured input.

    Works on any platform. The file is byte-compatible with TORA's own
    test.txt layout (verified round-trip). Returns the path + preview.
    """
    try:
        problem = _lp_from_args(title, sense, variables, objective,
                                constraints, lower_bounds, upper_bounds,
                                integer_flags)
        driver = ToraDriver(workdir=_workdir())
        path = driver.write_problem(problem, filename)
        with open(path, encoding="ascii") as f:
            preview = f.read()
        return {"status": "ok", "problem_file": path, "lines": len(preview.splitlines()),
                "preview": preview}
    except (ToraError, ValueError) as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def list_modules() -> dict:
    """TORA modules found by reverse engineering + driver status each."""
    return {"modules": MODULES}


@mcp.tool()
def tora_status() -> dict:
    """Platform / tora.exe / driver availability (no solving)."""
    tora = find_tora()
    try:
        import pywinauto  # noqa: F401
        pywinauto_ok = True
    except ImportError:
        pywinauto_ok = False
    # Same readiness rule as `tora_cli.py status`: the three VB6
    # controls must be registered, otherwise TORA dies with
    # "Run-time error '339'" and the driver is not usable yet.
    missing = _missing_ocx() if tora else []
    if not (is_windows() and tora and pywinauto_ok):
        driver = "unavailable_here"
    elif missing:
        driver = "needs_setup"
    else:
        driver = "ready"
    status = {"platform": sys.platform,
              "windows": is_windows(),
              "tora_path": tora,
              "tora_found": bool(tora),
              "pywinauto_installed": pywinauto_ok,
              "ocx_registered": not missing,
              "workdir": _workdir(),
              "driver": driver,
              "default_solve": "silent",
              "silent_strategy": SILENT_STRATEGY,
              "silent_menu_mech": SILENT_MENU_MECH,
              "notes": "GUI driving needs Windows + installed TORA + pywinauto. "
                       "File writing works on any platform. Solves run silent "
                       "by default (hidden desktop, 0 focus steals); pass "
                       "silent=false for the visible driver."}
    if missing:
        status["missing_ocx"] = missing
        status["next"] = ocx_setup_hint(missing)
    return status


if __name__ == "__main__":
    mcp.run()
