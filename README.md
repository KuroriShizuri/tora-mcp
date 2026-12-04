# TORA MCP — let AI agents drive real TORA

An MCP server, CLI, and Windows GUI driver that lets AI agents solve
Operations Research problems through **real TORA** — Hamdy A. Taha's
Operations Research tutorial software — by writing a problem file,
driving TORA's own GUI, reading TORA's own print file, and
independently validating the printed numbers.

```
Agent ──stdio MCP──> tora_mcp_server.py ──> tora_driver.py
        └─CLI──────> tora_cli.py        ──>   write problem file
                                                launch TORA.exe
                                                drive GUI (pywinauto)
                                                parse Output Summary
                                                validate mathematically
```

## TORA itself is NOT included

This repository contains **only the bridge / MCP code**. TORA is
Hamdy A. Taha's commercial software (Pearson, shipped with the
textbook *Operations Research: An Introduction*). You must bring your
own licensed copy:

1. Install TORA on your Windows machine first (the usual location is
   `C:\Program Files\vbTora98\tora.exe`).
2. Then run the one-click setup below, which registers the
   VB6 runtime controls TORA needs and installs the Python
   dependencies.

Do not open issues asking for a copy of TORA — this repo cannot
provide one.

## Why this exists

TORA has no CLI, no COM/automation interface, and no registry
interface — proven by reverse engineering (import table, string
table, and black-box GUI experiments). The only programmatic path
into it is its problem file plus its GUI. This bridge turns that
into an API an agent can call.

There is **no solver replica** in this repository. Nothing here
computes a solution itself; every answer comes from the real
TORA executable, and every printed answer is checked against an
independent recomputation before it is returned.

## Tested status

All of the following were proven end-to-end on Windows through the
real TORA executable (GitHub Actions `windows-latest` runner),
each with its answer validated in-run by an independent
recomputation:

| Module | Proven result |
|---|---|
| Linear Programming | Reddy Mikks: z = 21 at (3, 1.5); also minimize, 3-variable, infeasible, and unbounded cases |
| Integer Programming | Branch & Bound: z = 20 at (4, 0) |
| Transportation | 2×2 problem: minimum cost 60 (S1→D1 10, S2→D1 5, S2→D2 15) |
| Zero-Sum Game | Saddle point, value of the game = 2 |
| Network — Minimal Spanning Tree | Length 6 (edges 1–2, 2–3, 1–4) |
| Network — Shortest Route | Distance 3, route 1-2-3-4 (via Floyd's algorithm) |
| Network — Max Flow | Value 14 (N1→N2 4, N1→N3 10, N2→N4 4, N3→N4 10) |
| Queuing Analysis | M/M/1, λ = 2, μ = 3: Ls = 2.0, Lq = 1.33333, Ws = 1.0, Wq = 0.66667 |

- Local test suite: **321 tests passing (16 skipped)** in a clean
  clone of this repo (`python -m pytest bridge -q`; the 16 skipped
  are 1 Windows-only test, 4 that need the local venv, and 11
  that read fixtures from the private proof workspace — including
  parser tests on real TORA print files in
  `bridge/test-fixtures/`). In the private workspace the same
  suite reports **339 passing (1 skipped)** — the extra tests
  read the live proof-run fixtures there.
- MCP end-to-end through the **silent default**: **11/11 checks
  green** via a real MCP SDK client on Windows — all 9 tools
  (`list_modules`, `solve_game`, `solve_integer_programming`,
  `solve_linear_programming`, `solve_network`, `solve_queuing`,
  `solve_transportation`, `tora_status`, `write_lp_file`) —
  every solve returning the correct, validated answer. Latest
  silent run 46920700533 finished in **109.1 seconds total**
  (LP 27.2 s cold, IP 14.2 s, Transport 14.7 s, Game 13.1 s,
  Network 12.2 s, Queuing 12.6 s), 6/6 solves stayed blind,
  **0 steals on blind runs**, 0.0 s flash.
- Endurance (case 17 v6r8r2, run 47105975202, 2026-12-03):
  **200/200 sequential solves passed** on the silent default —
  0 steals on blind runs, fallback rate 0, 0 blind errors,
  0.0 s flash, per-solve median 18.59 s / p95 23.22 s /
  min 14.56 s / max 33.64 s, p95 drift +0.043 (first 50 solves
  23.14 s, last 50 solves 24.14 s), kill trials 5/5,
  handle total 147→191 with steady-state tail growth 0.0
  (post-warmup baseline 188).
- Real-world case: a 3-source × 11-destination AMDK distribution
  problem from a published journal (10,275 dus, dummy column,
  Big-M 10,000) solved to the journal optimum **Rp1,631,128**,
  with allocations matching the journal's Table 3.2 exactly.

## Requirements

- **Windows** (the driver automates TORA's GUI; file writing and
  the CLI work on Linux too, but solving needs Windows).
- **Python 3.10+**
- **TORA installed** (see above).
- Python packages: `pip install mcp pywinauto`

## Setup

One-click (elevated PowerShell, from the repository root — it
verifies the TORA installation, registers the VB6 runtime controls,
installs the dependencies, and runs a status check):

```powershell
.\bridge\setup-windows.ps1
```

Manual equivalent:

```powershell
pip install mcp pywinauto
set TORA_EXE=C:\Program Files\vbTora98\tora.exe
python bridge\tora_mcp_server.py          # MCP server (stdio)
python bridge\tora_cli.py status          # check driver availability
```

## Administrator rights, display scaling and diagnostics

- **Admin is needed once**, only to register the three VB6 controls
  (`COMDLG32.OCX`, `DBGRID32.OCX`, `MSFLXGRD.OCX`) with the 32-bit
  `regsvr32` from an elevated PowerShell. Solving, the file printer
  and the MCP server run as a normal user. Without the controls TORA
  fails with `Run-time error '339'`; `tora_cli.py status` now reports
  `driver: needs_setup` and lists the missing controls instead of
  `ready`.
- **Display scaling.** The silent driver finds the "Select Existing
  File" radio by its VB6 caption (`Option2`), with the old 100%-scale
  pixel position as a fallback, so it does not depend on the display
  scale. The visible driver's menu clicks read item rectangles from
  the open popup menu (Solve Problem, Algebraic, Final solution), so
  they follow the real screen position at any scale. Verified on
  Windows 11, dark theme, 125% scaling (1920x1080). Other scales,
  resolutions and multi-monitor layouts are not verified.
- **Default printer.** The driver prints through a virtual
  `ToraTextOut` printer that must be the default while TORA prints.
  The setup remembers your previous default printer
  (`%LOCALAPPDATA%\tora-mcp\prev-default-printer.txt`) and restores it
  after each solve. Set `TORA_RESTORE_DEFAULT_PRINTER=0` to leave the
  file printer as the default (older behaviour). Creating the printer
  is idempotent: an existing `ToraTextOut` with the right port is
  reused. Only the process that prints sets the printer up: the E3
  launcher no longer runs its own setup (its worker does), a visible
  fallback sets its printer up on demand without a 60 s wait, and a
  setup still running when a solve ends is stopped before the default
  printer is restored.
- **Diagnostics.** Screenshots and UIA dumps are written to a
  `diagnostics/` folder next to the working directory (git-ignored).
- **`tora_cli.py diagnose [--file problem.txt]`** runs each check on
  its own and prints PASS/FAIL per step: Windows, `tora.exe` and its
  SHA-256, registered controls, Python modules, display scale, printer
  driver, current default printer and, with `--file`, one real solve.
  Attach its output when reporting a problem.

## Use with an MCP client

Point your client at the server with `TORA_EXE` set to your TORA
installation. Full examples are in
`bridge/configs/agent-cli-configs.md`.

Claude Code CLI (`~/.claude.json`):

```json
{
  "mcpServers": {
    "tora": {
      "command": "python",
      "args": ["C:\\path\\to\\tora-mcp\\bridge\\tora_mcp_server.py"],
      "env": { "TORA_EXE": "C:\\Program Files\\vbTora98\\tora.exe" }
    }
  }
}
```

Or from the CLI:

```bash
claude mcp add tora -- python C:\path\to\tora-mcp\bridge\tora_mcp_server.py
```

Codex CLI (`~/.codex/config.toml`):

```toml
[mcp_servers.tora]
command = "python"
args = ["C:\\path\\to\\tora-mcp\\bridge\\tora_mcp_server.py"]
[mcp_servers.tora.env]
TORA_EXE = "C:\\Program Files\\vbTora98\\tora.exe"
```

Pi (`~/.pi/agent/mcp.json`) and OpenCode (`opencode.jsonc`) use the
same command/args/env shape — see
`bridge/configs/agent-cli-configs.md`.

## CLI examples

```bash
# Write a TORA problem file (Reddy Mikks LP)
python bridge\tora_cli.py write-lp --title "Reddy Mikks" --sense Maximize \
  --vars Exterior,Interior --objective 5,4 \
  --constraints "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2" --out problem.txt

# Solve it through real TORA
python bridge\tora_cli.py solve-lp --file problem.txt --json
# {"status": "optimal", "objective_value": 21,
#  "variables": {"Exterior": 3, "Interior": 1.5}, ...}

# Other modules take a TORA problem file (see bridge/test-template.txt
# for the file format; writers live in bridge/tora_problem.py)
python bridge\tora_cli.py solve-ip --file problem-ip.txt --json
python bridge\tora_cli.py solve-transport --file problem-trans.txt --json
python bridge\tora_cli.py solve-game --file problem-game.txt --json
python bridge\tora_cli.py solve-network --file problem-net.txt --subtype mst --json
python bridge\tora_cli.py solve-network --file problem-net.txt --subtype shortest --from 1 --to 4 --json
python bridge\tora_cli.py solve-network --file problem-net.txt --subtype flow --json
python bridge\tora_cli.py solve-queuing --file problem-queue.txt --json
```

The MCP tools mirror the CLI: `solve_linear_programming`,
`solve_integer_programming`, `solve_transportation`, `solve_game`,
`solve_network` (`subtype`: `mst` / `shortest` / `flow`),
`solve_queuing`, plus `write_lp_file`, `list_modules`, and
`tora_status`.

## Guarantees

- **TORA is never modified.** `tora.exe` is never patched, and there
  is no memory injection of any kind. The driver only does what a
  normal user does: click menus, open files, and read what TORA
  itself shows or prints. The executable's hash is verified before
  every run.
- **No OCR.** TORA's answers are read from its own print file
  (a Generic / Text Only printer pointed at a file), never from
  screenshots. Every printed number is validated against an
  independent recomputation (objective = c·x plus constraint
  checks for LP/IP; flow conservation and capacity checks for
  transportation; Nash-equilibrium checks for games; Kruskal /
  Bellman-Ford / Edmonds-Karp recomputes for networks; the
  birth-death chain for queuing). A failed check raises an error
  instead of returning a wrong answer.
- **No solver code.** The bridge contains no LP/IP/network/queuing
  solver. The recomputations above only *verify* TORA's answers;
  they never produce them.

## Notes

- Queuing limits are written as the literal `infinity` when
  unbounded (TORA's file reader accepts it; empty limits are read
  as 0 and overflow the solver).
- GUI automation is inherently fragile (window titles, timing,
  TORA version). The driver logs every step and fails loudly with
  the step name; it never silently guesses.
- **Known flake — `dialog-commit` timeout:** when many solves run
  in parallel (observed 2 of 10 sub-solves timing out with 12
  Windows runners at once), a solve can fail with a `TimeoutError`
  at the `dialog-commit` step, before TORA even starts solving.
  It is a runner-timing flake, not a wrong answer — re-running
  the same solve on the same code succeeds with 0 timeouts. If
  you see it, just retry the solve.
- **Concurrent MCP solves are forbidden (Case 9):** solves MUST
  run one at a time, in a serial queue. The hidden-desktop name
  is shared across calls and the printer spooler is slow under
  concurrency, so parallel solves fail. Serial is still fast
  (~10-20 s per solve).
- **User-guided B&B (IP):** node choices use PostMessage to the
  grid hwnd with coordinates derived from the runtime RECT.
  Every choice must be verified by TORA state (caption, dialog,
  or print), and any mismatch ends in an error, never a silent
  continuation. Proven only for trees whose branching is decided
  at levels 0–1; a problem needing a level ≥ 2 click, or an
  assumed branch the print does not confirm, returns an explicit
  `unsupported` / `unverified` error — never a partial tree as a
  success. Documented example (Opus #12): case 8 x2-first leaves
  N31 (z=23.33 above the incumbent 23.0) unexpanded, so the driver
  returns `unsupported` — the complete tree has 7 nodes and needs a
  level-2 click, outside scope. (The x1-first order closes at
  5 nodes and is the proven case.)
- **Laptop-only (not proven on the runner):** multitasking by a
  real person; Win11 client build; lock/sleep/RDP/UAC; display
  scaling 125%/150%/200% (a guided-loop-specific risk — geometry
  is measured at 100%); resolutions other than 1024x768,
  multi-monitor, other TORA window sizes/positions;
  high-contrast themes or non-default system fonts; Windows 10;
  standard non-admin accounts; spooler/printer toasts;
  third-party antivirus; a real user default printer; system
  locale with reboot (only the user locale `id-ID` was tested).
  Only the TORA 2006 build with SHA-256
  `9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`
  is supported.

## Layout

| Path | What it is |
|---|---|
| `bridge/tora_mcp_server.py` | MCP server (stdio), 9 tools |
| `bridge/tora_cli.py` | Bash CLI wrapper |
| `bridge/tora_driver.py` | Windows driver: launch TORA, drive the GUI, parse + validate output |
| `bridge/tora_silent.py` | Silent driver (default): hidden-desktop worker + P2 keystrokes, 0 steals on blind runs |
| `bridge/tora_problem.py` | Problem models + TORA-format file reader/writer (LP, IP, Transport, Game, Network, Queuing) |
| `bridge/test_windows.py` | End-to-end Windows test (Reddy Mikks, z = 21) |
| `bridge/test_*.py` | Local test suite (321 tests passing, 16 skipped in a clean clone) |
| `bridge/test-fixtures/` | Real TORA print files used by the parser tests |
| `bridge/test-template.txt` | Reddy Mikks problem file (known solution) |
| `bridge/setup-windows.ps1` | One-click Windows setup |
| `bridge/configs/` | MCP client configs (Claude Code, Codex, Pi, OpenCode) |
| `bridge/probe_*.py` | The black-box probe scripts used to map TORA's behaviour |
| `bridge/gen_sha_manifest.py` | Regenerates the SHA manifests (private + `--public`) |
| `bridge/verify_code_sha.py` | Verifies bridge files against a SHA manifest |
| `bridge/SHA-MANIFEST.json` | Frozen evidence record from the private proof repo (137 files) — a record here, not a gate (see below) |
| `bridge/SHA-MANIFEST-PUBLIC.json` | Pins exactly the 47 bridge files pushed to this repo — verifiable here (see below) |
| `bridge/experiments/` | Black-box experiment records and file-format variants |

## Verifying the pushed code

- `bridge/SHA-MANIFEST-PUBLIC.json` pins exactly the 47 bridge
  files pushed to this repo. Verify them from the repo root with
  `python bridge/verify_code_sha.py --manifest
  bridge/SHA-MANIFEST-PUBLIC.json --allow-extra` — every pinned
  file must match its recorded blob. `--allow-extra` is needed
  because this repo also holds older bridge files from before
  this push, which the public manifest does not cover; those are
  covered by git history, not by this manifest.
- `bridge/SHA-MANIFEST.json` is the frozen evidence record from
  the private proof repo (137 files, including files deliberately
  not pushed here). It is a record in this repo, not a gate:
  running the verifier against it here FAILS by design, because
  the private files it pins are absent.

## License

MIT — see [LICENSE](LICENSE).
