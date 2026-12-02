# TORA Bridge — agent API for the REAL TORA.exe

> Status: 2026-12-02. Bridge code written; Linux-verifiable parts
> VERIFIED (see below) AND the Windows GUI-driving part TESTED on
> a GitHub Actions Windows runner with the real TORA.exe: all six
> modules + Network subtypes proven end-to-end (MCP 9-tool e2e
> 11/11, run 46808097517, 62.3 s; local suite 87 tests OK).
> Speed-fixed driver (2026-12-02): readiness polling + fast win32
> probes instead of fixed sleeps, the printer setup collapsed
> from 6 PowerShell calls into 1 script and then moved to a
> background warm-up thread, and the file-dialog path went
> all-win32 (posted Label5 click, win32 ComboBox select; the dead
> Path A menu attempt was deleted) — e2e total 595 s → 62.3 s
> (run 46788960181 → run 46808097517). Nothing here computes a solution itself; every solve
> goes through the real TORA.

## What this is

TORA (Hamdy Taha, Operations Research tutorial software, VB6 32-bit)
has no CLI, no COM/automation, no registry interface — proven by
reverse engineering (`../FASE-2-DEEP.md` §2, §5). The only programmatic
path is its problem file + GUI. This bridge turns that into an API an
agent can call from Bash:

```
Agent Bash ──stdio MCP──> tora_mcp_server.py ──> tora_driver.py
        └─CLI wrapper───> tora_cli.py        ──>   write file (tora_problem.py)
                                                    launch TORA.exe
                                                    drive GUI (pywinauto)
                                                    parse Output Summary
```

The parked replica solver (`../bin/tora_mcp_server.py`, scipy-based)
is NOT used and NOT touched — this bridge contains no solver code.

## Layout

| File | What it does |
|---|---|
| `tora_problem.py` | LP problem model + TORA-format file reader/writer |
| `tora_driver.py` | Windows driver: launch TORA.exe, drive GUI, parse output |
| `tora_mcp_server.py` | MCP server (stdio), 9 tools: `solve_linear_programming`, `solve_integer_programming`, `solve_transportation`, `solve_game`, `solve_network`, `solve_queuing`, `write_lp_file`, `list_modules`, `tora_status` |
| `tora_cli.py` | Bash CLI, 9 subcommands: `status`, `modules`, `write-lp`, `solve-lp`, `solve-ip`, `solve-transport`, `solve-game`, `solve-network`, `solve-queuing` |
| `test-template.txt` | Reddy Mikks test.txt (known solution x1=3, x2=1.5, z=21) |
| `test_tora_problem.py` | Round-trip test (Linux-verifiable) |
| `configs/agent-cli-configs.md` | Claude Code CLI / Codex CLI / Pi / OpenCode configs |
| `experiments/` | Black-box probe kit (header/format experiments that mapped the file layouts; see `experiments/EXPERIMENT.md`) |

## Verified on Linux (2026-12-01, this VM)

```
python3 test_tora_problem.py
# round-trip: BYTE-IDENTICAL (44 lines, CRLF, quoted fields)
# fresh build: OK (48 lines, re-parse matches)
# ALL TESTS PASSED
```

- `tora_problem.py` parses `test.txt` and rewrites it byte-identically.
- `tora_cli.py write-lp` produces valid files (same writer).
- `tora_mcp_server.py` stdio handshake + `tools/list` verified
  (run the check in "Verification" below).
- `solve-lp` on Linux correctly refuses with
  `unsupported_platform` + the written file path.

## Verified on Windows (2026-12-02, GitHub Actions runner, real TORA)

- Launching TORA.exe + GUI flow (menu clicks, file dialog, Solve,
  Output Summary reading) — PROVEN across all six modules; the
  driver logs every step and fails loudly with the step name.
- `parse_print_output` — validated against real TORA print files
  from all modules (fixtures in `test-fixtures/`; 7 prints).
- End-to-end via the MCP server (run 46808097517, 62.3 s, 11/11
  checks): LP z=21 (Exterior 3, Interior 1.5); IP z=20 (4, 0);
  Transport cost 60; Game value 2.0; Network MST length 6.0;
  Queuing M/M/1 Ls 2.0, Lq 1.33333, Ws 1.0, Wq 0.66667.
  Per-tool: LP 18.3 s, IP 8.6 s, Transport 8.0 s, Game 8.3 s,
  Network 8.9 s, Queuing 8.0 s.
- Driver probes per module also passed on the runner: Network
  Shortest (Floyd) distance 3.0 route 1-2-3-4 (run 46808117079),
  Network Max Flow 14.0 (run 46808121720), AMDK Transport
  Rp1,631,128 matching the journal optimum (run 46808129768,
  16.3 s), LP generalization 8 cases incl. minimize z=0, SIZE3 z=6,
  INFEASIBLE, UNBOUNDED (run 46808101586, 129 s total, 8.8–10.3 s/case).
- Full run log: `../OPUS-JAWABAN-MENU.md`.

## Setup (Windows machine with TORA)

One-click (elevated PowerShell, from the kit root — it copies the
vendor files, verifies the tora.exe hash, registers the OCXs,
installs deps, and runs the status check):

```
.\bridge\setup-windows.ps1
```

Manual equivalent:

```
pip install mcp pywinauto
set TORA_EXE=C:\Program Files\vbTora98\tora.exe
python tora_mcp_server.py          # MCP server (stdio)
python tora_cli.py status          # check driver availability
python tora_cli.py solve-lp --file test-template.txt --json
```

Exact runtime dependencies (nothing else):

| Package | Why | Version note |
|---|---|---|
| `mcp` | MCP server (stdio) | 2.x (`pip install "mcp>=2"`). **2.x renamed `FastMCP` → `MCPServer`** — the bridge already uses the 2.x name. Tested with 2.3.0 on Linux. |
| `pywinauto` | GUI driving (UI Automation backend) | Latest (`pip install pywinauto`). Windows-only; the bridge imports it lazily so file writing + CLI still work on Linux. |
| Python | 3.10+ | `test_windows.py` enforces `>= 3.10`. |

No scipy, no numpy, no solver libraries anywhere in the bridge —
by design: every solution comes from the real TORA.exe.

Windows end-to-end test (cannot run on this Linux VM): see
`BRIDGE-TEST.md` + `test_windows.py`. It installs TORA (2006 build
preferred, from `../target/arsip-1/`; 2002 fallback from
`../target/arsip-2/`), runs the Reddy Mikks problem through the real
GUI, and checks z=21, x1=3, x2=1.5. It has run and passed on GitHub
Actions Windows runners (MCP-E2E9 run 46808097517) and it runs on
the user's Windows laptop — NOT on InstaBox (Windows box type is
"Coming soon", verified 2026-12-01 18:49 WIB).

## Verification (run these; expected results in brackets)

```bash
# 1. Unit tests (Linux OK) — canonical suite, stdlib unittest
#    (from the repo root of this checkout, or from bridge/)
python3 -m unittest discover -s bridge -p "test_*.py" -v
#    [Ran 87 tests — OK (skipped=1); verified 2026-12-02 from the
#     extracted laptop kit; test_bridge.py 55 + test_parse_output.py 32]
# 2. MCP handshake from Bash (Linux OK; use the venv python here —
#    system python has no `mcp` package; on Windows use plain `python`
#    after `pip install mcp`)
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"bash-check","version":"1"}}}' \
  | ../venv/bin/python tora_mcp_server.py  # [JSON-RPC result, server "tora"]
# NOTE: use protocolVersion 2025-11-25 (the mcp 2.x SDK default).
# With the old 2024-11-05, this server answers initialize and
# tools/list but silently drops tools/call (verified 2026-12-01).
# Real MCP clients negotiate a modern version, so this does not
# affect Claude Code CLI / Codex / Pi / OpenCode.
# 3. CLI status (Linux: driver unavailable_here; Windows: ready)
python tora_cli.py status --json        # [see "driver" field]
# 4. Write an LP file (Linux OK)
python tora_cli.py write-lp --title "Reddy Mikks" --sense Maximize \
  --vars Exterior,Interior --objective 5,4 \
  --constraints "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2" --out problem.txt
# 5. End-to-end solve (Windows ONLY; verified on the runner,
#    MCP-E2E9 run 46781605568)
python tora_cli.py solve-lp --file test-template.txt --json
#    [expected: {"status": "optimal", "objective_value": 21,
#     "variables": {"Exterior": 3, "Interior": 1.5}, ...}]
```

## Known limits (honest)

- All six module file formats are mapped and proven on Windows
  (LP, IP, Transportation, Game, Network MST/Shortest-Floyd/Flow,
  Queuing). CPM/PERT (type 8) is NOT built. Network Shortest is
  Floyd-only — Dijkstra has no reachable click path (proven
  2026-12-02, run 46783388977: clicking "Shortest routes" goes
  straight to Floyd).
- LP header fully mapped (black-box format experiments, runs
  46678761531 + 46684505198): L1 magic, L2/L3/L4 PROVEN INERT (any
  value works — L2=1 and L2=9 solve the same; L3=1 and L3=3 solve
  the same; L4=0 and L4=2 solve the same), L5 title, L6=nvars,
  L7=ncons. The writer copies the observed test.txt values
  (`5`, `1`, `2`, `4`) — inert, so the values don't matter.
- Header line L1 IS mapped: file-type magic = problem-type × 1000
  (LP = 3 → 3000; 5000 also accepted). The writer writes 3000 for LP
  (copied from test.txt, which matches the magic).
- GUI automation is inherently fragile (window titles, timing,
  TORA version). The driver logs every step and fails with the step
  name; it never silently guesses.
