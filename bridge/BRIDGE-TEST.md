# BRIDGE-TEST — end-to-end Windows test (the one test that cannot run on the Linux VM)

> Status: RUN AND PASSING on GitHub Actions Windows runners
> (MCP-E2E9 run 46808097517, 11/11 checks; driver probes per
> module — see README.md "Verified on Windows"). This file is the
> exact procedure; it also runs on the USER'S WINDOWS LAPTOP (kit
> sent 2026-12-02; result pending).
> (Checked 2026-12-01 18:49 WIB: InstaBox cannot host it — the
> "Windows" box type is "Coming soon" and cannot be selected, so
> there is no InstaBox Windows box for this test. The user's laptop,
> where TORA already runs, is the other place.) Whoever runs it
> only has to follow the steps; the pass criteria are unambiguous.

## Pass criteria (all must hold)

| # | Check | Expected |
|---|---|---|
| 1 | `test_windows.py` exit code | 0, prints `PASS` |
| 2 | Problem file written from structured data | byte-identical to `bridge/test-template.txt` |
| 3 | TORA solves Reddy Mikks via the GUI driver | status `optimal` |
| 4 | Objective value | z = **21** |
| 5 | Variables | Exterior (x1) = **3**, Interior (x2) = **1.5** |

If any check fails, the run is FAIL — report the failing check + the
driver's step log (`test_windows_result.json` in `bridge/`). Do NOT
edit the expected values; they are the known solution of the Reddy
Mikks problem (FASE-2-DEEP.md §4).

## Step 0 — Get the files onto the Windows box

Copy from this VM (`~/workspace/custom-connectors/custom.tora/`):

- `bridge/` (whole folder: code + `test-template.txt` + configs +
  `experiments/` + this file + `test_windows.py`)
- `target/arsip-1/` — the 2006 installer (preferred, see Step 1)
- `target/arsip-2/` — the 2002 installer (fallback)

Do NOT copy `tools/` (Ghidra/JDK, Linux-only), `venv/` (Linux venv),
`checkpoints/` or `ghidra-project/` (analysis scratch).

## Step 1 — Install TORA (2006 build preferred)

The 2006 build is the one that was reverse-engineered (Ghidra,
strings, xrefs). Install it first:

1. On the Windows box, open `target\arsip-1\` and run `setup.exe`
   (26 Jan 2006). It installs from `tora.CAB` into
   `C:\Program Files\vbTora98\` (or `Program Files (x86)`).
2. Verify the installed binary: `tora.exe` should be 1,101,824 bytes,
   sha256 `9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`.
   (`test_windows.py` checks this hash and prints the build.)
3. Double-click `tora.exe` once: the TORA main menu must open. If
   Windows complains about a missing DLL/OCX, run the installer again
   as Administrator. If it still fails, note the exact error and use
   the fallback:
   - **Fallback (2002 build):** run `target\arsip-2\"TORA_HAMDY A. TAHA"\setup.exe`
     (13 Mar 2000) — or, if the installer fails but the loose
     `tora.exe` (26 Mar 2002, 1,097,728 bytes, sha256
     `657b22231f0e4b95fcba5edda6e581c960d9bb22eb1de8a4a5939956c62187a5`)
     is present, copy it into the installed `vbTora98` folder after
     installing the 2006 package (the OCXs it needs come from the
     installer). Record which build was used — the test script prints it.

## Step 2 — Install Python + bridge dependencies

1. Python 3.10+ for Windows (python.org, "Add python to PATH").
   Check: `python --version` → 3.10 or newer.
2. In PowerShell/cmd, inside the copied `bridge/` folder:
   ```
   pip install mcp pywinauto
   ```
   Exact dependencies (no others needed at runtime):
   - `mcp` — MCP server (stdio). Tested with 2.3.0 on Linux; on
     Windows install the latest 2.x (`pip install "mcp>=2"`).
     Note: `mcp` 2.x renamed `FastMCP` → `MCPServer`; the bridge
     already uses the 2.x name.
   - `pywinauto` — GUI driving (UI Automation backend). Latest
     version is fine.
   - Standard library only besides those two. No scipy, no numpy,
     no solver libraries anywhere in the bridge (by design).
3. Sanity: `python tora_cli.py status` → `"driver": "ready"`,
   `"tora_found": true`. If it says `unavailable_here`, the
   `tora_path` is wrong — pass it explicitly:
   `python tora_cli.py status --tora-path "C:\Program Files\vbTora98\tora.exe"`
   (or set the `TORA_EXE` environment variable).

## Step 3 — Baseline: open the problem in TORA by hand (once)

Before trusting the automation, confirm the manual flow works:

1. Double-click `tora.exe` → main menu.
2. Main Menu → Linear Programming → "Select Existing File" →
   open `bridge\test-template.txt`.
3. The input grid shows 2 variables (Exterior, Interior), 4
   constraints, objective 5 / 4. Click ALL ITERATIONS.
4. The Output Summary shows the solution: z = 21, Exterior = 3,
   Interior = 1.5.
5. Close TORA.

If this manual baseline fails, the bridge cannot work either —
report the exact error/message box text. If it works, the GUI
driver only has to repeat these clicks.

## Step 4 — Run the automated end-to-end test

In PowerShell/cmd, inside `bridge/`:

```
python test_windows.py
```

What it does: environment checks → writes the Reddy Mikks problem
from structured data → compares the file byte-for-byte with
`test-template.txt` → launches real TORA.exe → drives the GUI →
parses the Output Summary → checks z=21, x1=3, x2=1.5 → writes
`test_windows_result.json` and prints `PASS` or `FAIL`.

Expected runtime: under 1 minute (a solve takes ~13–27 s after the
2026-12-02 speed fix: readiness polling + fast win32 probes
instead of fixed sleeps).

## Step 5 — Also run the MCP check (optional, 1 minute)

```
python test_windows.py   (already covers the driver; this is the MCP layer)
```

To check the MCP server itself from Bash (PowerShell):

```powershell
@'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"bash-check","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
'@ | python tora_mcp_server.py
```
(Note: `protocolVersion` 2025-11-25 — the mcp 2.x default. With the
old 2024-11-05 this server answers initialize/tools/list but silently
drops tools/call; verified on Linux 2026-12-01.)

Expected: an initialize result naming the server `tora`, then a
tools/list result with 9 tools: `solve_linear_programming`,
`solve_integer_programming`, `solve_transportation`, `solve_game`,
`solve_network`, `solve_queuing`, `write_lp_file`, `list_modules`,
`tora_status`. (A proper MCP client — Claude Code CLI, Codex CLI,
Pi, OpenCode — does this handshake itself; see
`configs/agent-cli-configs.md`.)

## Step 6 — Report back

Send back to the parent agent:

- `test_windows_result.json` (the whole file), and
- whether the manual baseline (Step 3) worked, and
- which TORA build was installed (2006 or 2002), and
- the exact text of any error/message box, if the run failed.

## Troubleshooting (known failure modes, from the RE)

| Symptom | Likely cause | Fix |
|---|---|---|
| `tora.exe` won't start: missing `MSVBVM60.DLL` | VB6 runtime not installed | Re-run `setup.exe` as Administrator; the runtime ships with the installer |
| `tora.exe` won't start: missing OCX (`COMDLG32.OCX` / `MSFLXGRD.OCX` / `DBGRID32.OCX`) | OCXs not registered | Re-run `setup.exe` as Administrator |
| Driver: `GUI step failed: launch/wait-main-menu` | Main window title differs / slow startup | Re-run with `--keep-open` and inspect the open window; report the actual title |
| Driver: `solve/click-iterations` | Button text differs from `ALL ITERATIONS` / `NEXT ITERATION` | Report the window dump in the error; the driver prints it |
| Output Summary text is empty / unparsable | Summary lives in a different control | Report `test_windows_result.json` — the raw text is saved in it; the parser will be refined from that sample |
| Solution differs from 21 / 3 / 1.5 | Problem file mismatch or wrong build | Check the `problem-file-byte-identical` check first; if that passed, the difference is real TORA behavior — report it, do not "fix" the expectation |

## What this test does NOT prove

- CPM/PERT (type 8): not built — no tool, no driver path.
- Network Shortest is Floyd-only: Dijkstra has no reachable click
  path (proven 2026-12-02, run 46783388977).
- The black-box header experiments have run on the runner and
  resolved the LP header (L2/L3/L4 inert, L6=nvars, L7=ncons;
  runs 46678761531 + 46684505198); see `experiments/EXPERIMENT.md`.
  Everything else — all six modules + Network subtypes — is
  proven via the driver probes and the MCP e2e (see README.md
  "Verified on Windows" + `../OPUS-JAWABAN-MENU.md`).
