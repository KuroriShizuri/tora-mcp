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

- Local test suite: **87 tests, all passing**
  (`python -m unittest discover -s bridge -p "test_*.py"`,
  including parser tests on real TORA print files in
  `bridge/test-fixtures/`).
- MCP end-to-end: **11/11 checks green** via a real MCP SDK client
  on Windows — all 9 tools (`list_modules`, `solve_game`,
  `solve_integer_programming`, `solve_linear_programming`,
  `solve_network`, `solve_queuing`, `solve_transportation`,
  `tora_status`, `write_lp_file`) — every solve returning the
  correct, validated answer. Latest run 46808097517 finished in
  **62.3 seconds total**, about **8–18 seconds per solve**
  (LP slowest at 18.3 s, Transport fastest at 8.0 s).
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

## Known limits (honest)

- Shortest Route solves via **Floyd's algorithm**: clicking
  "Shortest routes" in TORA runs Floyd directly — Dijkstra has no
  clickable path in TORA's menu (verified by experiment).
- Max Flow always runs from node N1 to the last node Nn: TORA's
  Flow output screen offers no source/sink selection.
- Queuing limits are written as the literal `infinity` when
  unbounded (TORA's file reader accepts it; empty limits are read
  as 0 and overflow the solver).
- GUI automation is inherently fragile (window titles, timing,
  TORA version). The driver logs every step and fails loudly with
  the step name; it never silently guesses.

## Layout

| Path | What it is |
|---|---|
| `bridge/tora_mcp_server.py` | MCP server (stdio), 9 tools |
| `bridge/tora_cli.py` | Bash CLI wrapper |
| `bridge/tora_driver.py` | Windows driver: launch TORA, drive the GUI, parse + validate output |
| `bridge/tora_problem.py` | Problem models + TORA-format file reader/writer (LP, IP, Transport, Game, Network, Queuing) |
| `bridge/test_windows.py` | End-to-end Windows test (Reddy Mikks, z = 21) |
| `bridge/test_*.py` | Local test suite (87 tests) |
| `bridge/test-fixtures/` | Real TORA print files used by the parser tests |
| `bridge/test-template.txt` | Reddy Mikks problem file (known solution) |
| `bridge/setup-windows.ps1` | One-click Windows setup |
| `bridge/configs/` | MCP client configs (Claude Code, Codex, Pi, OpenCode) |
| `bridge/probe_*.py` | The black-box probe scripts used to map TORA's behaviour |
| `bridge/experiments/` | Black-box experiment records and file-format variants |

## License

MIT — see [LICENSE](LICENSE).
