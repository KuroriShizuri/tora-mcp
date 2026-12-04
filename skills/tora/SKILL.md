---
name: tora
version: 1.1.0
description: |
  Solve Operations Research problems with the real TORA (Hamdy Taha) through the MCP bridge: linear programming, integer programming, transportation, zero-sum games, network models (minimal spanning tree, shortest route Floyd, max flow), and queuing. Every answer is computed by the genuine TORA.exe on Windows and validated independently. Use it when the user wants TORA's own result, a TORA-format problem, or a check against TORA.
license: MIT
compatibility: claude-code codex muse opencode
---

# TORA Skill

Solve Operations Research problems with the real TORA, not a reimplementation. TORA is the tutorial software from Hamdy Taha's Operations Research textbook. It is a VB6 32-bit Windows program with no command line, no COM or automation interface, and no API. That was proven by reverse engineering, not assumed. The bridge in this workspace writes a TORA problem file, launches the real `tora.exe`, drives its GUI with pywinauto, and reads the answer from TORA's own print file. Nothing in the bridge computes a solution itself.

## Guarantees that never bend

- `tora.exe` is never modified. No patching, no memory injection, no edits to its calculation. Only the clicks a normal user makes, plus reading what TORA itself shows and prints.
- No OCR anywhere. The answer is read from TORA's print file through a Generic/Text Only printer on a file port.
- No solver replica. The parked scipy-based draft at `~/workspace/custom-connectors/custom.tora/bin/tora_mcp_server.py` is not used and must stay untouched.
- Validation fails loudly. Every solve parses TORA's print output and recomputes the answer independently (feasibility plus objective for LP and IP, supply and demand plus cost for Transport, Nash equilibrium for Game, Kruskal for MST, Bellman-Ford for Shortest, Edmonds-Karp for Flow, birth-death for Queuing). A bad answer raises an error with the failed check named. Never present a TORA answer whose validation did not pass.

## When to use

Use this skill when the user asks to solve an Operations Research problem with TORA, hands you a TORA problem file, asks for a result that matches TORA, or wants a textbook problem checked against TORA. It covers six modules: Linear Programming, Integer Programming, Transportation, Zero-Sum Games, Network models, and Queuing analysis.

## When not to use

Do not use it when the user wants a fast or headless answer. TORA needs a Windows machine (a live desktop session; no Windows, no solve) and takes about 15 to 35 seconds per solve on a GitHub Actions runner (median 18.59 s in the 200-solve endurance run v6r8r2, 2026-12-03), most of it GUI waits. Solves run silent by default — on a hidden desktop, 0 steals on blind runs (fallback rate 0 in that run), so the user's screen and multitasking are never disturbed. For a quick check, a batch of many problems, or a machine with no Windows desktop, use a plain solver such as HiGHS or scipy and say so. Do not use it for CPM/PERT, Matrix Inverse, or Simultaneous Equations: their type codes are mapped but no writer or driver path exists for them yet.

## Setup

The code lives in the public repo at https://github.com/KuroriShizuri/tora-mcp (bridge and MCP only, MIT license; TORA itself is not included, bring your own licensed copy). The working copy is at `~/workspace/custom-connectors/custom.tora/bridge/`.

- One-click setup on Windows, from the kit root, in an elevated PowerShell: run `.\bridge\setup-windows.ps1`. It copies the vendor files, verifies `tora.exe` is the known 2006 build by sha256 (`9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`), registers the OCX controls, installs the Python dependencies, and runs a status check. It never downloads anything and never modifies `tora.exe`.
- Manual setup: Python 3.10 or newer, then `pip install mcp pywinauto`. The `mcp` package must be 2.x. The bridge imports pywinauto lazily, so file writing and the CLI still work on Linux, but solving needs Windows.
- Environment: `TORA_EXE` is the path to `tora.exe` (default `C:\Program Files\vbTora98\tora.exe`), `TORA_WORKDIR` is the directory for generated problem files (default is the current directory).
- MCP client configs for Claude Code CLI, Codex CLI, Pi, and OpenCode are in `~/workspace/custom-connectors/custom.tora/bridge/configs/agent-cli-configs.md`.
- Check readiness first: run `python tora_cli.py status --json` from the bridge directory and read the `driver` field. It says `ready` only on Windows with TORA found, pywinauto installed, and the three VB6 controls registered. When the controls are missing it says `needs_setup` and reports `ocx_registered: false` with the missing controls listed (`missing_ocx`) and the admin `regsvr32` command to run (`next`) — registering the controls once from an elevated PowerShell fixes it. On any other platform it says `unavailable_here` and the solve tools fail honestly with `unsupported_platform` while still returning the written problem file path.

## The nine MCP tools

The server is `~/workspace/custom-connectors/custom.tora/bridge/tora_mcp_server.py` (stdio, MCP 2.x). It never computes a solution itself. Every solve tool writes the problem file, runs the real TORA on Windows, parses the print output, validates the answer, and returns JSON with `status`, the answer fields, `raw_text` (TORA's print text), and `problem_file`. Solves run SILENT by default (hidden-desktop worker E3 + P2 keystrokes, 0 steals on blind runs); every solve tool takes an optional `silent` parameter (default true) — pass `silent=false` for the visible driver. The silent result also carries a `silent` evidence key (strategy, per-step methods, seconds, steal count, fallback used).

- `solve_linear_programming(title, sense, variables, objective, constraints, lower_bounds, upper_bounds, integer_flags, filename, silent)` solves an LP. Constraints are objects with `coeffs`, `sense` (`<=`, `>=`, `=`), and `rhs`. Returns `status`, `objective_value`, `variables`, `raw_text`, `problem_file`. Proven: Reddy Mikks, z = 21 at Exterior 3, Interior 1.5.
- `solve_integer_programming(title, sense, variables, objective, constraints, lower_bounds, upper_bounds, filename, silent)` solves an IP by branch and bound (Automated B and B). Integer flags default to `y` for every variable. Returns the same shape as the LP tool. Proven: Reddy IP, z = 20 at (4, 0).
- User-guided B&B (IP, Opus case 8 — requirement ratified by Opus #11, not the default solve path): node choices use PostMessage to the grid hwnd with coordinates derived from the runtime RECT. Every choice must be verified by TORA state (caption, dialog, or print), and any mismatch ends in an error, never a silent continuation. Proven only for trees whose branching is decided at levels 0–1; a problem needing a level ≥ 2 click, or an assumed branch the print does not confirm, returns an explicit `unsupported` / `unverified` error — never a partial tree as a success. Documented example (Opus #12): case 8 x2-first leaves N31 (z=23.33 above the incumbent 23.0) unexpanded, so the driver returns `unsupported` — the complete tree has 7 nodes and needs a level-2 click, outside scope. (The x1-first order closes at 5 nodes and is the proven case.)
- `solve_transportation(title, sources, destinations, costs, supply, demand, filename, silent)` solves a balanced Transportation problem. Supply total must equal demand total; the writer rejects unbalanced problems. Returns `status`, `objective_value`, `allocations`, `raw_text`, `problem_file`. Proven: 2 by 2, cost 60 at (10, 0, 5, 15).
- `solve_game(title, payoffs, filename, silent)` solves a two-person zero-sum game by the LP-based method. Payoffs are from Player A's point of view, rows are Player A, columns are Player B. Returns `status`, `value`, `a_mix`, `b_mix`, `payoffs`, `raw_text`, `problem_file`. Proven: [[2, 5], [1, 3]] gives value 2.00, saddle at (A1, B1).
- `solve_network(title, weights, subtype, from_node, to_node, filename, silent)` solves a Network model. Subtype is `mst` (Minimal Spanning Tree), `shortest` (Shortest Route, Floyd), or `flow` (Max Flow). For `shortest`, `from_node` defaults to 1 and `to_node` defaults to the last node. For `flow`, source is always N1 and sink is always Nn; TORA offers no source or sink selection. Proven: MST length 6.00 on 4 nodes; Shortest N1 to N4 is 3.00 via 1-2-3-4; Max Flow is 14.00 for capacities [[0, 10, 10, 0], [0, 0, 2, 4], [0, 0, 0, 10], [0, 0, 0, 0]].
- `solve_queuing(title, lambda_rate, mu, servers, system_limit, source_limit, filename, silent)` solves one M/M/c scenario. Limits default to the literal string `infinity`. Returns `status`, `scenario`, `model`, `system_limit`, `source_limit`, `lambda`, `mu`, `lambda_eff`, `rho`, `ls`, `lq`, `ws`, `wq`, `pn`, `pn_cum`, `raw_text`, `problem_file`. Proven: M/M/1 with lambda 2, mu 3, c 1 gives Ls 2.00, Lq 1.33, Ws 1.00, Wq 0.67, Rho 0.67.
- `write_lp_file(title, sense, variables, objective, constraints, lower_bounds, upper_bounds, integer_flags, filename)` writes a TORA-format LP file. It works on any platform and returns the path plus a preview.
- `list_modules()` returns the six modules with their driver status and notes.
- `tora_status()` returns platform, `tora_path`, `tora_found`, `pywinauto_installed`, `ocx_registered`, `workdir`, `driver`, and the silent default (`default_solve`, `silent_strategy`, `silent_menu_mech`). `driver` follows `tora_cli.py status`: `ready`, `needs_setup` when a VB6 control is not registered (then `ocx_registered` is false and `missing_ocx` and `next` carry the missing controls and the admin `regsvr32` command), or `unavailable_here`.

In a clean clone of the public repo the suite reports 321 passed, 16 skipped (pytest bridge -q on Linux, 14.26 s): the 16 skipped are TestWin32RealSmoke.test_win32_smoke_real_dlls (Windows-only: calls the real _win32()) and 4 MCP server tests in test_bridge.py (TestMcpServer, TestMcpSilentSwitch -- skipped unless bridge/../venv/bin/python exists, and the venv is local-only); and 11 tests that read fixture files outside the repo (6 in test_fix2.py from gh-proof-run/ v3 run artifacts, 1 in test_case17_fix.py from gh-proof/.github/workflows, 4 in test_min_ip_echo.py from gh-proof-run/ live prints) -- skipped in a clean public clone, they pass in the private workspace. The local workspace suite passes 339 tests (1 skipped) -- it also runs the local-only test_gate_v6_record.py (3 tests) and has the venv and gh-proof-run/ fixtures.

## The CLI

`~/workspace/custom-connectors/custom.tora/bridge/tora_cli.py` wraps the same driver for Bash use. All solve commands accept `--file` and `--json`, run silent by default (hidden desktop, 0 steals on blind runs), and take `--visible` for the visible driver plus debug `--strategy` (default `e3`) and `--menu-mech` (default `p2`). On non-Windows they fail honestly with `unsupported_platform` and print the problem file path.

- `python tora_cli.py status --json` checks driver readiness.
- `python tora_cli.py diagnose [--file problem.txt] [--json]` runs one environment check at a time and prints PASS/FAIL per step: Windows, `tora.exe` found and its SHA-256 (must be the supported 2006 build), VB6 controls registered, Python modules (`pywinauto`, `win32gui`, `mcp`), display scale, printer driver, current default printer, and with `--file` one real LP solve. Attach its output when reporting a problem. On the laptop all 10 environment steps PASS (11 with `--file`, which adds one solve).
- `python tora_cli.py modules --json` lists the six modules.
- `python tora_cli.py write-lp --title "Reddy Mikks" --sense Maximize --vars Exterior,Interior --objective 5,4 --constraints "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2" --out problem.txt` writes an LP file. Constraints are semicolon separated, each one comma separated as coefficients, sense, rhs.
- `python tora_cli.py solve-lp --file test-template.txt --json` solves an LP file. Expected: `{"status": "optimal", "objective_value": 21, "variables": {"Exterior": 3, "Interior": 1.5}}`.
- `--output-shot` on the silent driver's own CLI (`python tora_silent.py solve --file problem.txt --module "Linear Programming" --solve-mode lp --output-shot`) writes a silent screenshot of the output screen to `<workdir>/silent-shot-output-*.png` after All Iterations, before print. Default off; it is evidence only — the result is still read from TORA's print file, never from the image. Caveat: a silent capture cannot render the title block (Title, Final Iteration No., Objective Value) — those are lightweight VB controls TORA paints itself, so they come out blank; take the title and objective value from the solve result. For a case-study screenshot that must show the title, a visible capture is allowed (the window may appear briefly); the visible path shows the full output including the title.
- `python tora_cli.py solve-ip --file problem-ip.txt --json` solves an IP file.
- `python tora_cli.py solve-transport --file problem-trans.txt --json` solves a Transport file.
- `python tora_cli.py solve-game --file problem-game.txt --json` solves a Game file.
- `python tora_cli.py solve-network --file problem-net.txt --subtype mst --json` solves a Network file. Subtype is `mst`, `shortest`, or `flow`; `shortest` also takes `--from` (default 1) and `--to` (default is the last node).
- `python tora_cli.py solve-queuing --file problem-queue.txt --json` solves a Queuing file.

## The Python driver

`~/workspace/custom-connectors/custom.tora/bridge/tora_driver.py` holds `ToraDriver` and the `MODULES` list. `~/workspace/custom-connectors/custom.tora/bridge/tora_problem.py` holds the problem classes. The pattern is always the same: build the problem object, write it with `driver.write_problem(problem, filename)`, then solve it with `driver.solve_lp_file(path, module=..., solve_mode=...)`. Close the driver in a finally block.

Reddy Mikks LP, the canonical example:

```python
from tora_driver import ToraDriver
from tora_problem import LPConstraint, LPProblem

problem = LPProblem(
    title="Reddy Mikks", sense="Maximize",
    var_names=["Exterior", "Interior"],
    objective=[5, 4],
    constraints=[
        LPConstraint([6, 4], "<=", 24),
        LPConstraint([1, 2], "<=", 6),
        LPConstraint([-1, 1], "<=", 1),
        LPConstraint([0, 1], "<=", 2),
    ],
)
driver = ToraDriver(workdir=".")
path = driver.write_problem(problem, "problem.txt")
result = driver.solve_lp_file(path)  # z=21, Exterior 3, Interior 1.5
```

Transportation, the second canonical example (balanced 2 by 2, cost 60):

```python
from tora_problem import TransportProblem

problem = TransportProblem(
    title="Transport 2x2",
    source_names=["S1", "S2"], dest_names=["D1", "D2"],
    costs=[[1, 5], [4, 2]],
    supply=[10, 20], demand=[15, 15],
)
path = driver.write_problem(problem, "problem-trans.txt")
result = driver.solve_lp_file(path, module="Transportation model",
                              solve_mode="transport")
```

The other constructors, same pattern:

- `IPProblem(title, sense, var_names, objective, constraints, lower_bounds, upper_bounds, unrestrd_flags, integer_flags)` with integer flags defaulting to `y`. Solve with `module="Integer programming"`, `solve_mode="ip"`.
- `GameProblem(title, payoffs)` with payoffs as an m by n list of lists. Solve with `module="Zero-Sum Games"`, `solve_mode="game"`.
- `QueuingProblem(title, scenarios)` with each scenario as `[lambda, mu, servers, system_limit, source_limit]`. Solve with `module="Queuing analysis"`, `solve_mode="queuing"`.
- `NetworkProblem(title, subtype, weights, extra="0")` with subtype `mst`, `shortest`, or `flow` and weights as an n by n adjacency matrix. Solve with `module="Network models"`, `submodule="Spanning"` and `solve_mode="network"` for MST, `submodule="Shortest"` and `solve_mode="shortest"` (plus `from_node` and `to_node`) for Shortest, `submodule="Flow"` and `solve_mode="flow"` for Max Flow.

## Problem file formats

Every TORA problem file is plain ASCII text, one field per line, fields double quoted, lines joined with CRLF. Line 1 is a type magic equal to the problem type times 1000. The header lines L2, L3, and L4 are inert for TORA's own solver (proven by black-box format experiments; any value solves the same). L6 and L7 carry counts TORA checks: L6 is nvars, sources, scenarios, or nodes depending on the type, and L7 is ncons or destinations. The writer's own reader still uses L3 as the count when parsing, so keep L3 consistent with the data even though TORA ignores it. Copy the writer's defaults; do not hand-edit header lines.

Type map, from the reverse engineering:

- 1 Matrix Inverse, L1 1000. No writer yet.
- 2 Simultaneous Equations, L1 2000. No writer yet.
- 3 Linear Programming, L1 3000.
- 4 Transportation, L1 4000.
- 5 Integer Programming, L1 5000.
- 6 Queuing, L1 6000.
- 7 Network, L1 7001 for MST, 7002 for Shortest, 7004 for Max Flow.
- 8 CPM/PERT, L1 8001 and 8002. Not built.
- 9 Game, L1 9000.

Per-type layout:

- LP: 8 header lines. L5 is the title, L6 is nvars, L7 is ncons, L8 is the sense (`Maximize` or `Minimize`). Data is (ncons + 5) grid rows by (nvars + 2) fields: variable names, objective coefficients, one row per constraint (coefficients, sense, rhs), lower bounds, upper bounds, integer flags. Total lines are 8 + (ncons + 5) * (nvars + 2). Reddy Mikks (2 vars, 4 constraints) is 44 lines. The shipped template is `~/workspace/custom-connectors/custom.tora/bridge/test-template.txt`.
- IP: same as LP plus one extra data row, the unrestr'd flags, between the upper bounds and the integer flags. Total lines are 8 + (ncons + 6) * (nvars + 2).
- Transport: 7 header lines, no L8. L6 is the number of sources, L7 is the number of destinations. Data is (sources + 2) rows by (destinations + 2) fields: destination names, one row per source (source name, costs, supply), then demands plus the total supply. Total lines are 7 + (sources + 2) * (destinations + 2). Only balanced problems are supported.
- Game: 7 header lines, no L8. L6 is Player A strategies (rows), L7 is Player B strategies (columns). Data is m by n payoffs, row-major. Total lines are 7 + m * n.
- Queuing: 6 header lines, no L7 or L8. L6 is the number of scenarios. Data is one row of 5 fields per scenario: Lambda, Mu, number of Servers, System Limit, Source Limit. Total lines are 6 + N * 5.
- Network: 6 header lines, no L7 or L8. L6 is the number of nodes. Data is (n + 1) by (n + 1) fields plus one extra field: an extra all-zero row first, then one row per node whose first field lands in the row-label column and is consumed, followed by that node's weights. Total lines are 6 + (n + 1) * (n + 1) + 1. For n = 4 that is 32 lines.

Write TORA files only the way `to_file` does it:

```python
with open(path, "w", encoding="ascii", newline="") as f:
    f.write("\r\n".join(lines) + "\r\n")
```

This is the double-CR rule, and it is not optional. Writing with `newline="\r\n"` double-translates every line ending to `\r\r\n`, which misaligns all of TORA's VB6 `Input #` readers and manufactures false anomalies. That bug once made a correct Transport header and a correct IP grid look broken. Always write with `newline=""` plus an explicit `"\r\n"` join and a trailing `"\r\n"`.

## Big-M for forbidden routes

Confirmed by two runs on 2026-12-02, on the same AMDK transportation problem (3 sources by 11 destinations with a dummy column, largest real cost 7,333, expected optimum Rp1,631,128).

- Use a small Big-M just above the largest real cost in the problem. M = 10,000 is CONFIRMED working when the largest real cost is 7,333, about 1.4 times the max real cost.
- M = 1,000,000 is KNOWN BAD. Round 1, run 46787284464, used it on the forbidden cells and TORA printed objective value 0.000 with all allocations zero and a scrambled basis (one destination row repeated six times). The driver's `validate_transport` caught it in the run, so no wrong answer was passed off. The input file was proven correct, so the failure is a solver-side reaction to the Big-M value, not a file or driver error.
- Round 2, run 46788079624, used M = 10,000 and solved correctly: objective 1,631,128.000, matching the journal's Rp1,631,128, with allocations matching Table 3.2 exactly (KL sends TB 100, TS 450, TC 272, TM 90, CM 65, D 316; KA sends SJ 1205, SM 450, TK 255, D 2854; MA sends SW 705, TA 457, D 3056). Evidence: `~/workspace/custom-connectors/custom.tora/gh-proof-run/risop2/experiments/risop-transport2/RESULTS.json` (`objective_matches_journal: true`, `allocations_check.match: true`).
- Do not generalize past what was tested. 10,000 worked at a max real cost of 7,333. For a problem with a much larger max real cost, scale the Big-M to stay just above it. Never use 1,000,000.

## Limits

- Windows only. No headless mode: TORA needs a live Windows desktop session, and the machine must stay awake and unlocked while the agent works. Solves run silent by default — on a hidden desktop, so the TORA window never appears on the user's screen and multitasking is never disturbed (0 steals on blind runs, fallback rate 0 in the 200-solve endurance run, 0.0 s flash). Pass `silent=false` (MCP) or `--visible` (CLI) for the visible driver, where the window does open and click.
- About 15 to 35 seconds per solve on a GitHub Actions runner through the silent default (endurance run 47105975202, v6r8r2: median 18.59 s, p95 23.22 s, max 33.64 s, min 14.56 s; p95 drift +0.043 over 200 solves). The math is instant; the time is GUI waits. The visible fallback is about 8 to 18 seconds per solve (LP slowest at 18.3 s, Transport fastest at 8.0 s, MCP e2e run 46808097517). There is no Bash or CLI path inside TORA itself; the bridge is the only path.
- Known flake: under heavy parallel load a solve can fail with a `TimeoutError` at the `dialog-commit` step, before TORA starts solving (observed 2 of 10 sub-solves with 12 Windows runners at once). It is a runner-timing flake, not a wrong answer — re-running the same solve on the same code succeeds. If you see it, just retry the solve.
- Real laptop, proven 2026-12-04: Windows 11, dark theme, 125% scaling (1920x1080) — LP plus all seven modules (IP, transport, game, MST, shortest, flow, queuing) solve through silent and visible with the expected values, 0 steals on silent runs, and the MCP server passes 11/11 through a real MCP client. Other scales, resolutions, and multi-monitor layouts are NOT verified.
- Display scaling: the silent worker finds the "Select Existing File" radio by its VB6 caption (`Option2`), not by a fixed 262 px offset from the form top (the DPI-scaled geometry is only a fallback, and a failure now logs every radio on the form). The visible driver reads popup menu item rectangles through `MN_GETHMENU` and clicks their centres, with UIA as fallback. One fixed number remains: the Label5 click offset (+100 px) is not scaled — only 125% scaling is verified.
- Printer: the driver prints through a virtual `ToraTextOut` printer that must be the default while TORA prints. Printer creation is idempotent (an existing printer with the right port is reused), and the setup remembers the previous default printer and restores it after each solve. Set `TORA_RESTORE_DEFAULT_PRINTER=0` to leave the file printer as the default (older behaviour). Only the process that prints sets the printer up: the E3 launcher no longer runs its own setup (its worker does), a visible fallback sets its printer up on demand without a 60 s wait, and a setup still running when a solve ends is stopped before the default printer is restored.
- Solves MUST run one at a time, in a serial queue. Never run concurrent MCP solves: the hidden-desktop name is shared across calls and the printer spooler is slow under concurrency, so parallel solves fail (Case 9). Serial is still fast (~10-20 s per solve).
- Diagnostics: screenshots and UIA dumps go to a `diagnostics/` folder next to the working directory (git-ignored). Attach it, and the output of `tora_cli.py diagnose`, when reporting a problem.
- Network Shortest is Floyd only. Clicking `Shortest routes` goes straight to Floyd's output summary. Dijkstra has no reachable click path in the GUI.
- Network Max Flow is N1 to Nn only. TORA offers no source or sink selection on the output screen.
- Queuing limits use the literal string `infinity` for unbounded. An empty limit is read by TORA as 0, which overflows the solver on any output selection. A finite system limit above the source limit is rejected, and lambda at or above mu times servers with both limits infinite has no steady state and is rejected.
- Transport is balanced only. The writer raises on unbalanced supply and demand. A dummy row or column must be part of the balanced model, as a real destination or source with zero cost.
- The output screen is one shared form for all modules, with about 50 hidden frames for other modules on it. Controls are located by their automation id, never by group title. Non-optimal LP statuses hide the print and iteration buttons from UI Automation, but they still exist as win32 children and the driver's BM_CLICK fallback reaches them.
- The Open dialog opens only by clicking the `Scientific Notation (N.NNNNeDD)` label, which is windowless and invisible to UI Automation. The driver clicks it by coordinates derived from the live rect of the lower `Option1` radio, with a proven fallback at (524, 324).

## Verification discipline

- Trust a solve only when its `status` is `optimal` (or the module's equivalent) and the driver's independent validation passed in the run. The validator names the failed check when it does not pass.
- When a solve fails, report the exact error and the step where it failed. Do not guess a corrected answer, do not re-run with a silently changed input, and do not present a partial print as a result.
- Keep a baseline control. The Reddy Mikks file at `~/workspace/custom-connectors/custom.tora/bridge/test-template.txt` must always solve to z = 21 at Exterior 3, Interior 1.5. If the baseline fails, the environment is broken, not the problem.
- For a case-study answer with images: open every image and check its table against the solve result, and open the Word document in Word to check the layout, before reporting it done. Never report an image or a document as verified without opening it.
- When testing a new problem shape on Windows, run it through the GitHub Actions proof repo first (private repo `KuroriShizuri/tora-e2e-proof`, workflows in `~/workspace/custom-connectors/custom.tora/gh-proof/.github/workflows/`), with a probe script modeled on `~/workspace/custom-connectors/custom.tora/bridge/probe_transport_driver.py`. After every bridge edit, copy the changed file into `gh-proof/bridge/` and byte-compare before pushing, or the run silently ships the old code.

## Where to find deeper detail

- `~/workspace/custom-connectors/custom.tora/bridge/README.md` is the bridge overview, setup, and verification commands.
- `~/workspace/custom-connectors/custom.tora/bridge/BRIDGE-TEST.md` holds the Windows end-to-end test procedure and pass criteria.
- `~/workspace/custom-connectors/custom.tora/FASE-2-DEEP.md` holds the reverse engineering: the type map, the reader and writer functions, the no-CLI proof, and the format experiments.
- `~/workspace/custom-connectors/custom.tora/FASE-3-TRANSPORT.md`, `~/workspace/custom-connectors/custom.tora/FASE-3-INTEGER.md`, `~/workspace/custom-connectors/custom.tora/FASE-3-GAME.md`, `~/workspace/custom-connectors/custom.tora/FASE-3-QUEUING.md`, and `~/workspace/custom-connectors/custom.tora/FASE-3-NETWORK.md` hold the per-module format and GUI findings.
- `~/workspace/custom-connectors/custom.tora/bridge/test-fixtures/` holds seven real TORA print files used by the parser tests.
- `~/workspace/custom-connectors/custom.tora/OPUS-JAWABAN-MENU.md` is the run log: every proof run, its id, and what it proved or broke.
