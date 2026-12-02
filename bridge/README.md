# TORA Bridge — agent API for the REAL TORA.exe

> Status: 2026-12-01 ~18:40 WIB. Bridge code written; Linux-verifiable
> parts VERIFIED (see below). The Windows GUI-driving part is written
> but UNTESTED — it can only run where TORA.exe runs (user's Windows
> laptop). Nothing here computes a solution itself; every solve goes
> through the real TORA.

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
| `tora_mcp_server.py` | MCP server (stdio): `solve_linear_programming`, `write_lp_file`, `list_modules`, `tora_status` |
| `tora_cli.py` | Bash CLI: `status`, `modules`, `write-lp`, `solve-lp` |
| `test-template.txt` | Reddy Mikks test.txt (known solution x1=3, x2=1.5, z=21) |
| `test_tora_problem.py` | Round-trip test (Linux-verifiable) |
| `configs/agent-cli-configs.md` | Claude Code CLI / Codex CLI / Pi / OpenCode configs |
| `experiments/` | Black-box kit for the unmapped header lines L1/L2/L4/L6 |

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

## NOT yet verified (needs Windows)

- Launching TORA.exe + GUI flow (menu clicks, file dialog, Solve,
  Output Summary reading) — control names are located by title/text
  from RE strings; the first real Windows run will confirm or correct
  them from the driver's step log.
- `parse_print_output` — parses TORA's own print file (Write to
  Printer + Generic/Text Only file printer, probe-2c); validated
  against the problem (z = c.x). No OCR.
- End-to-end: `solve-lp` on test.txt returning x1=3, x2=1.5, z=21.
  That test is the acceptance criterion (`../FASE-2-DEEP.md` §6.5).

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

Windows end-to-end test (the one test that cannot run on this Linux
VM): see `BRIDGE-TEST.md` + `test_windows.py`. It installs TORA
(2006 build preferred, from `../target/arsip-1/`; 2002 fallback from
`../target/arsip-2/`), runs the Reddy Mikks problem through the real
GUI, and checks z=21, x1=3, x2=1.5. It runs on the user's Windows
laptop — NOT on InstaBox (Windows box type is "Coming soon", verified
2026-12-01 18:49 WIB).

## Verification (run these; expected results in brackets)

```bash
# 1. Unit tests (Linux OK) — canonical suite, stdlib unittest
python3 -m unittest test_bridge -v     # [Ran 14 tests — OK]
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
# 5. End-to-end solve (Windows ONLY)
python tora_cli.py solve-lp --file test-template.txt --json
#    [expected: {"status": "optimal", "objective_value": 21,
#     "variables": {"Exterior": 3, "Interior": 1.5}, ...}]
```

## Known limits (honest)

- Only the LP module's file format is mapped. Transportation /
  Integer / Network / Queuing / Game formats are not yet mapped
  (need Ghidra decompile of their readers + Windows experiments).
- Header lines L2/L4/L6/L7 of the LP file are hypotheses, not proven
  (strong decompile evidence: L2 = grid rows = ncons+1, L4 = number
  of objectives, L6 = nvars, L7 = ncons — see FASE-2-DEEP.md §5.11).
  The writer copies the observed test.txt values (`5`, `1`, `2`, `4`)
  until the Windows black-box experiment confirms them.
- Header line L1 IS mapped: file-type magic = problem-type × 1000
  (LP = 3 → 3000; 5000 also accepted). The writer writes 3000 for LP
  (copied from test.txt, which matches the magic).
- GUI automation is inherently fragile (window titles, timing,
  TORA version). The driver logs every step and fails with the step
  name; it never silently guesses.
