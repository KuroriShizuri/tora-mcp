# TEST-EVIDENCE — TORA bridge, Linux-verifiable parts

> Date: 2026-12-01 ~18:5x WIB (this file); updated 2026-12-02.
> VM: Linux, Python 3.12.3 (system), venv `../venv` (Python
> 3.12.3, mcp 2.3.0). No Windows, no TORA on this VM — the
> Windows end-to-end tests HAVE since run on GitHub Actions
> Windows runners with the real TORA (see §7); the procedure is
> specified in `BRIDGE-TEST.md` (also runs on the user's Windows
> laptop, NOT InstaBox: Windows box type "Coming soon", verified
> 2026-12-01 18:49 WIB).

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

Update 2026-12-02: the suite has grown to **87 tests, OK
(skipped=1)** — `python3 -m unittest discover -s bridge -p
"test_*.py"` from the extracted laptop kit (test_bridge.py 55 +
test_parse_output.py 32). The 14-test transcript below is the
2026-12-01 snapshot of the same suite.

What the suite covers: LP format parse + byte-identical round-trip
of `test-template.txt` (44 lines, CRLF, quoted fields); fresh build
line-count formula `8 + 10*nvars + ncons*(nvars+2)` + re-parse;
validation rejects bad sense / bad constraint sense; CLI `--help`,
`status --json`, `modules`, `write-lp` byte-identical output,
`solve-lp` honest `unsupported_platform` refusal on Linux; driver
`ToraWindowsOnlyError` on Linux; MCP stdio handshake + 9 tools +
`tora_status` + `write_lp_file` bytes + `solve_linear_programming`
honest refusal — all through the real MCP SDK client; parser +
validator checks against 7 real TORA print fixtures
(`test-fixtures/`).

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
exactly 9 tools — `solve_linear_programming`,
`solve_integer_programming`, `solve_transportation`, `solve_game`,
`solve_network`, `solve_queuing`, `write_lp_file`, `list_modules`,
`tora_status`; `tora_status` and `write_lp_file` calls return
correct JSON; `solve_linear_programming` returns
`unsupported_platform` on Linux. (Covered by the unittest suite.)

Raw JSON-RPC from Bash (paced writes, 0.5–1 s apart):

- `protocolVersion 2025-11-25`: initialize + `tools/list` (9 tools)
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
(`ALL` differs in all four). They HAVE run — on the Windows runner
(format rounds 1–2, runs 46678761531 + 46684505198) — and resolved
the LP header: L2/L3/L4 PROVEN INERT, L6=nvars, L7=ncons (see
`experiments/EXPERIMENT.md` and `tora_problem.py` header comments).

## 7. Windows end-to-end — TESTED (2026-12-02, GitHub Actions runner, real TORA)

- Launching `TORA.exe` + GUI driving (menu clicks, file dialog,
  ALL ITERATIONS, Output Summary reading): PROVEN across all six
  modules via the driver probes and the MCP e2e.
- `parse_print_output` against real print files: PROVEN for all
  modules; 7 real print fixtures in `test-fixtures/`.
- End-to-end: `solve-lp` on `test.txt` → z=21, x1=3, x2=1.5: PASS
  (MCP-E2E9 run 46808097517, LP step 18.3 s).
- Full MCP e2e (run 46808097517, 62.3 s, 11/11 checks): LP z=21.0
  (18.3 s), IP z=20.0 (8.6 s), Transport cost 60.0 (8.0 s),
  Game value 2.0 (8.3 s), Network MST length 6.0 (8.9 s),
  Queuing M/M/1 Ls 2.0, Lq 1.33333, Ws 1.0, Wq 0.66667 (8.0 s).
  Speed-fixed driver: pre-fix e2e run 46788960181 took 595 s
  (LP 93.4 s, IP 90.7 s, Transport 87.8 s, Game 88.8 s,
  Network 88.6 s, Queuing 95.6 s) — 595 s → 62.3 s total (~9.5x
  faster) after readiness polling + fast win32 probes replaced
  fixed sleeps, the printer setup collapsed from 6 PowerShell
  calls into 1 script and then moved to a background warm-up
  thread (cold setup 7–9 s overlapped with the solve; the solve
  itself blocks ~0 s on the printer), the dead Path A menu
  attempt was deleted, the file-dialog path went all-win32
  (posted Label5 click, win32 ComboBox select), and LP is now
  elected explicitly (the menu form's option buttons are not
  enumerable until a module is elected — traces 46805446548 +
  46806330003). Per-step trace (run 46806682575): LP 14.1 s,
  IP 6.1 s, Transport 6.0 s, Game 6.5 s, Network 6.5 s,
  Queuing 5.5 s; mean Path B 1.8 s. The win32 Open-dialog fill
  was tried and REMOVED: BM_CLICK is a no-op on the Vista
  IFileDialog (neither IDOK nor the SplitButton closes it), so
  the fill stays UIA (real mouse click on the SplitButton).
- Driver probes per module, same runner: Network Shortest (Floyd)
  distance 3.0, route 1-2-3-4 (run 46808117079); Network Max
  Flow 14.0 (run 46808121720); AMDK Transport Rp1,631,128
  matching the journal optimum (run 46808129768, 16.3 s; Risop
  round 2 was run 46788079624, 132 s). LP generalization 8 cases
  incl. minimize z=0, SIZE3 z=6, INFEASIBLE, UNBOUNDED
  (run 46808101586, 129 s total, 8.8–10.3 s/case).
- Big-M rule (Risop rounds): M=10,000 works (max real cost 7,333);
  M=1,000,000 is KNOWN BAD — round 1 (run 46787284464) printed
  objective 0.000 with all-zero allocations and a scrambled basis,
  caught in-run by `validate_transport`.
- Full run log: `../OPUS-JAWABAN-MENU.md`.
