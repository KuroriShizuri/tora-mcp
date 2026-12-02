# TEST-EVIDENCE — TORA bridge, Linux-verifiable parts

> Date: 2026-12-01 ~18:5x WIB. VM: Linux, Python 3.12.3 (system),
> venv `../venv` (Python 3.12.3, mcp 2.3.0). No Windows, no TORA
> on this VM — the Windows end-to-end test is specified in
> `BRIDGE-TEST.md` (runs on the user's Windows laptop, NOT InstaBox:
> Windows box type "Coming soon", verified 2026-12-01 18:49 WIB).

## 1. Unit tests — `python3 -m unittest test_bridge -v`

```
test_help (TestCli) ... ok
test_modules (TestCli) ... ok
test_solve_lp_refuses_honestly_on_linux (TestCli) ... ok
test_status_json (TestCli) ... ok
test_write_lp_byte_identical (TestCli) ... ok
test_write_lp_rejects_bad_sense (TestCli) ... ok
test_solve_raises_on_linux (TestDriverGuard) ... ok
test_write_problem_works_on_linux (TestDriverGuard) ... ok
test_stdio_handshake_and_tools (TestMcpServer) ... ok
test_fresh_build_line_count_and_reparse (TestProblemFormat) ... ok
test_parse_template_fields (TestProblemFormat) ... ok
test_roundtrip_byte_identical (TestProblemFormat) ... ok
test_validation_rejects_bad_constraint_sense (TestProblemFormat) ... ok
test_validation_rejects_bad_sense (TestProblemFormat) ... ok
----------------------------------------------------------------------
Ran 14 tests in 13.606s
OK
```

**Result: 14/14 PASS.** (Run 2026-12-01 11:44 UTC, after the
FastMCP→MCPServer migration and the stderr-log fix.)

What the suite covers: LP format parse + byte-identical round-trip
of `test-template.txt` (44 lines, CRLF, quoted fields); fresh build
line-count formula `8 + 10*nvars + ncons*(nvars+2)` + re-parse;
validation rejects bad sense / bad constraint sense; CLI `--help`,
`status --json`, `modules`, `write-lp` byte-identical output,
`solve-lp` honest `unsupported_platform` refusal on Linux; driver
`ToraWindowsOnlyError` on Linux; MCP stdio handshake + 4 tools +
`tora_status` + `write_lp_file` bytes + `solve_linear_programming`
honest refusal — all through the real MCP SDK client.

Earlier standalone run: `python3 test_tora_problem.py` →
`round-trip: BYTE-IDENTICAL`, `fresh build: OK (48 lines)`,
`ALL TESTS PASSED` (its checks are now inside `test_bridge.py`).

## 2. CLI spot checks (manual, same results as the suite)

```
$ python3 tora_cli.py status --json
{"status": "ok", "platform": "linux", "windows": false,
 "tora_path": null, "tora_found": false,
 "pywinauto_installed": false, "driver": "unavailable_here"}

$ python3 tora_cli.py write-lp --title "Reddy Mikks" --sense Maximize \
    --vars Exterior,Interior --objective 5,4 \
    --constraints "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2" \
    --out /tmp/tora-test-problem.txt --json
{"status": "ok", "problem_file": "/tmp/tora-test-problem.txt", "lines": 44}
$ diff /tmp/tora-test-problem.txt test-template.txt
WRITE-LP == test.txt (byte-identical)

$ python3 tora_cli.py solve-lp --file test-template.txt --json
{"status": "unsupported_platform",
 "error": "TORA.exe is a Windows GUI app; this machine is linux.",
 "problem_file": ".../bridge/test-template.txt",
 "next": "Copy the file to the Windows machine with TORA and run: tora-mcp solve-lp --file <path>"}
(exit 1)
```

## 3. MCP server — stdio handshake (raw JSON-RPC + SDK client)

SDK client (authoritative): `initialize` → `tools/list` returns
exactly 4 tools — `solve_linear_programming`, `write_lp_file`,
`list_modules`, `tora_status`; `tora_status` and `write_lp_file`
calls return correct JSON; `solve_linear_programming` returns
`unsupported_platform` on Linux. (Covered by the unittest suite.)

Raw JSON-RPC from Bash (paced writes, 0.5–1 s apart):

- `protocolVersion 2025-11-25`: initialize + `tools/list` (4 tools)
  + `tools/call tora_status` ALL ANSWERED.
- `protocolVersion 2024-11-05`: initialize and `tools/list` answered,
  but `tools/call` gets NO response (verified twice, 3 s wait, server
  alive, empty stderr). This is an mcp 2.x server quirk with the old
  protocol version — real MCP clients negotiate a modern version
  (the SDK sends 2025-11-25), so it does not affect actual use.
  README + BRIDGE-TEST.md use 2025-11-25 in their examples.

## 4. Stdout cleanliness (MCP stdio must carry only JSON-RPC)

Bug found 2026-12-01: the driver's default log was `print` (stdout),
so `write_lp_file` emitted `wrote problem file: ...` onto the
JSON-RPC stream — the SDK client logged `Failed to parse JSONRPC
message from server ... input_value='wrote problem file: ...'`.
Fixed: driver log now writes to **stderr** (`_default_log` in
`tora_driver.py`); the CLI's JSON stays clean.

Verification after the fix (raw JSON-RPC, `write_lp_file` call):

```
non-JSON stdout lines: 0   (2 stdout lines total, both JSON)
stderr: "wrote problem file: .../bridge/stdout-check.txt"
```

## 5. Compile check

```
$ python3 -m py_compile tora_problem.py tora_driver.py \
    tora_mcp_server.py tora_cli.py test_bridge.py test_windows.py \
    experiments/make_variants.py
ALL COMPILE OK
```

## 6. Black-box experiment kit — generated files

```
$ python3 experiments/make_variants.py
11 variants ready in experiments/variants/
(variant-L1-7, L1-1, L1-99999, L2-1, L2-9, L4-2, L4-0,
 L6-1, L6-3, L6-4, ALL + MANIFEST.md)
```

Each variant differs from `test.txt` in exactly one header line
(`ALL` differs in all four). They are NOT yet run — they need the
Windows box (see `experiments/EXPERIMENT.md`).

## 7. NOT tested here (needs Windows + real TORA)

- Launching `TORA.exe`, GUI driving (menu clicks, file dialog,
  ALL ITERATIONS, Output Summary reading).
- `parse_print_output` against the real print file (probe-2c
  tora-out.txt: z=21, x1=3.00, x2=1.50, sensitivity clean).
- End-to-end: `solve-lp` on `test.txt` → z=21, x1=3, x2=1.5.
- Specified with exact steps + pass criteria in `BRIDGE-TEST.md`
  and runnable via `test_windows.py` on the user's Windows laptop.
