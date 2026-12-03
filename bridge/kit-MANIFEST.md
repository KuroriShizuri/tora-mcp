# TORA laptop test kit — MANIFEST (rebuild 2026-12-02 ~10:24 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `b754d7b5d5f7ce7376250303f9f39b34b69f5b6ae842f4c464f9d1dcd570e1c7`
- Size: 8,446,864 bytes
- Files: 77 (previous kit: 77 files, 8,439,655 bytes, sha256
  `1772205894d856a3337d46fde36d51ad19f36a3935730316ec596182adffa157`)
- Uploaded to the PRIVATE proof repo: `kits/tora-laptop-test-kit.zip`
  in KuroriShizuri/tora-e2e-proof (never the public repo — the kit
  contains TORA binaries, commercial Pearson software).

## What changed vs the previous kit (2026-12-02 ~08:13 WIB)

The driver is now the **round-5c speed-fix driver** (MCP e2e run
46800864798, 11/11, total 130 s; per-tool LP 27.4 / IP 11.8 /
Transport 10.1 / Game 10.4 / Network 10.0 / Queuing 10.8 s):
polling instead of fixed sleeps, `Timings.fast()`, dumps behind a
debug flag, cached printer setup, fast win32 probes, win32 BM_CLICK
for the Option2 radio. `bridge/tora_driver.py` in this kit is
byte-identical to the validated public-repo blob `f25a517d…`
(git hash-object `f25a517da3881ab46614464772a9644564f06de6`,
sha256 `4b9b4913e4344ba56b0d600c0d100776bd7d13c613eb31986f1fdb77bf92cf53`).
Docs refreshed to the round-5c versions: `bridge/README.md`,
`bridge/BRIDGE-TEST.md`, `bridge/TEST-EVIDENCE.md` (10–27 s/solve).
All other bridge files refreshed from current `bridge/` (all
cmp-verified byte-identical). No files added or removed; vendor
files under `target/` untouched (tora.exe 2006 sha256
`9a6e4f75…0881fe` + 2002 sha256 `657b2223…187a5`, byte-identical).

Note: the working `bridge/tora_driver.py` on disk has since been
edited by the in-progress round-6 agent (printer PowerShell
collapse, unvalidated at kit-build time). This kit deliberately
ships the round-5c VALIDATED driver, not the round-6 work in
progress — recovered byte-exact from the public repo
(KuroriShizuri/tora-mcp, commit `820768a`, verified by blob hash)
because no local copy of the round-5c driver remained after the
round-6 sync overwrote `gh-proof/bridge/`.

## Verification (from the extracted zip, Linux)

- `python3 -m py_compile bridge/*.py` — OK.
- `python3 -m unittest discover -s bridge -p "test_*.py"` —
  **Ran 87 tests, OK (skipped=1)**.
- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- Extracted `bridge/tora_driver.py`: git hash-object
  `f25a517da3881ab46614464772a9644564f06de6`, 54 speed-fix marker
  matches (`Timings.fast` / `_PRINTER_READY_CACHE` / `_wait_for` /
  `_win32_click_option2` / `_ctypes_menu_command_id`); only
  `time.sleep` calls are the 0.1 s polling intervals; no round-6
  marker (`_PRINTER_SETUP_PS` absent).
- `setup-windows.ps1`, `README.md`, `CARA-JALANKAN-DI-LAPTOP.txt`
  present and current. `CARA-JALANKAN-DI-LAPTOP.txt` unchanged
  (no per-solve timing claim in it; the "di bawah 2 menit" line
  refers to the test run, still true).

Staging used for the rebuild: `/tmp/kit-rebuild2/staging`
(extract of the previous kit + refreshed files); verification
extract: `/tmp/kit-verify`.

---

## Previous kit (rebuild 2026-12-02 ~08:13 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `1772205894d856a3337d46fde36d51ad19f36a3935730316ec596182adffa157`
- Size: 8,439,655 bytes
- Files: 77 (old kit: 58 files, 8,369,271 bytes, sha256
  `43e1ea199b45b00c172761c7f53f470443d9dba4d3ddd61810dc7d5b5555f745`)

### What changed vs the old kit (2026-12-01 19:51)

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

### Verification (from the extracted zip, Linux)

- `python3 -m py_compile bridge/*.py` — OK.
- `python3 -m unittest discover -s bridge -p "test_*.py"` —
  **Ran 87 tests, OK (skipped=1)**.
- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `setup-windows.ps1`, `README.md`, `CARA-JALANKAN-DI-LAPTOP.txt`
  present and current.

Staging used for the rebuild: `/tmp/kit-rebuild/staging`
(extract of the old kit + refreshed files); verification extract:
`/tmp/kit-verify`.
