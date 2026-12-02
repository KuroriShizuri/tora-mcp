# TORA laptop test kit — MANIFEST (rebuild 2026-12-02 ~08:13 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `1772205894d856a3337d46fde36d51ad19f36a3935730316ec596182adffa157`
- Size: 8,439,655 bytes
- Files: 77 (old kit: 58 files, 8,369,271 bytes, sha256
  `43e1ea199b45b00c172761c7f53f470443d9dba4d3ddd61810dc7d5b5555f745`)

## What changed vs the old kit (2026-12-01 19:51)

Refreshed from current `bridge/` (all cmp-verified byte-identical):
`tora_driver.py`, `tora_mcp_server.py`, `tora_cli.py`,
`tora_problem.py`, `diag_tora.py`, `test_windows.py`,
`test_bridge.py`, `test_tora_problem.py`, `test_parse_output.py`,
`README.md`, `BRIDGE-TEST.md`, `TEST-EVIDENCE.md`,
`test-template.txt`, `configs/agent-cli-configs.md`,
`experiments/make_variants.py`, `experiments/variants/*`
(incl. 5 new round-2 variant files L3-1/L3-3/L7-1/L7-3/L7-5 +
updated MANIFEST.md).

Added (not in the old kit):
- `bridge/setup-windows.ps1` — one-click setup, validated on real
  Windows (run 46694359227).
- `bridge/test_parse_output.py` — parser/validator tests.
- `bridge/diag_tora.py` — diagnostics.
- `bridge/test-fixtures/` — 7 real TORA print fixtures
  (Reddy Mikks, Game, Network MST, Network Shortest Floyd,
  Network Flow, Queuing M/M/1, Queuing finite-100).
- `bridge/probe_format_variants.py`,
  `bridge/probe_infeasible_screen.py`,
  `bridge/probe_lp_general.py`, `bridge/probe_transport_grid.py`
  — REQUIRED by current `test_bridge.py` (it imports CHANGES /
  VARIANTS / build_cases / check_case / build_transport_file from
  them at module level). The old kit predates those imports, so
  the old kit did not need them. Without these four files the
  kit's test suite fails to import (found during verification:
  `ModuleNotFoundError: No module named 'probe_format_variants'`).
  They only depend on stdlib + `tora_driver` / `tora_problem`.
  No other probe scripts are included (63 exist in `bridge/`).

Removed: none. Vendor files under `target/` untouched
(tora.exe 2006 + 2002, OCXs, DLLs — byte-identical to the old kit).

`CARA-JALANKAN-DI-LAPTOP.txt` rewritten: all 6 modules now work
via MCP (LP, IP, Transport, Game, Network MST + Shortest Route
via Floyd + Max Flow, Queuing); setup-windows.ps1 is the primary
path; manual baseline + test_windows.py steps kept; paths fixed
to `target/arsip-1/...` (the old text said `arsip-1/...`).

## Verification (from the extracted zip, Linux)

- `python3 -m py_compile bridge/*.py` — OK.
- `python3 -m unittest discover -s bridge -p "test_*.py"` —
  **Ran 87 tests, OK (skipped=1)**.
- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `setup-windows.ps1`, `README.md`, `CARA-JALANKAN-DI-LAPTOP.txt`
  present and current.

Staging used for the rebuild: `/tmp/kit-rebuild/staging`
(extract of the old kit + refreshed files); verification extract:
`/tmp/kit-verify`.
