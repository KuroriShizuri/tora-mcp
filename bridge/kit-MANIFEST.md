# TORA laptop test kit — MANIFEST (rebuild 2026-12-04 ~08:42 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `718b06a6dacbe47781947c5e6bfd9d8f8eeb6bdbd37e5464182ad3a5bde687d1`
- Size: 8,817,514 bytes
- Files: 124 (previous kit: 124 files, 8,810,449 bytes, sha256
  `64466fcf00f207b3277d0ff37050b8b508963b08f912cf5200b22d0d34dc4325`)
- Uploaded to the PRIVATE proof repo: `kits/tora-laptop-test-kit.zip`
  in KuroriShizuri/tora-e2e-proof (never the public repo — the kit
  contains TORA binaries, commercial Pearson software).
  Upload blob SHA: `02a9fb9c1ffeb8b2b438e14ebcebfbf3d1eaa0c6`
  (== `git hash-object` lokal, verified via Contents API).

## What changed vs the previous kit (2026-12-04 ~06:15 WIB)

The **laptop fix, public HEAD `9beb4f5a…`** (12 files pushed) —
the exact code that passed on the laptop (LP + 7 modules silent
and visible, MCP 11/11). 8 bridge files changed inside the kit
(old → new blob): `bridge/tora_silent.py` `96179fba…` →
`850176a5…` (Option2 silent dicari lewat caption VB6, tahan
display scaling), `bridge/tora_driver.py` `a85e3786…` →
`3472926b…` (menu visible via HMENU, Add-Printer idempoten +
printer default dipulihkan), `bridge/tora_cli.py` `a05241df…` →
`7852b402…` (perintah baru `diagnose`, status laporkan
`ocx_registered` / `needs_setup`), `bridge/tora_mcp_server.py`
`ef4c8998…` → `caaa2bb8…`, `bridge/test_case17_fix.py`
`2f046ecc…` → `f6644d75…`, `bridge/test_win32_attribution.py`
`71360f2c…` → `3b5854c5…`, `bridge/SHA-MANIFEST.json`
`536af869…` → `a1bb662c…`, `bridge/SHA-MANIFEST-PUBLIC.json`
`d4ec8626…` → `b4b417bf…`. All other public bridge files are
byte-identical to the previous kit; all kit-only extras unchanged
(`setup-windows.ps1` still `9c05d01e…`, `cab-extracted` fallback
at line 63; `BRIDGE-TEST.md`, `README.md`, `TEST-EVIDENCE.md`,
`diag_tora.py`, `test-template.txt`, probes, `test_windows.py`,
`configs/`, `experiments/`, `test-fixtures/`). Vendor files under
`target/` untouched (tora.exe 2006 sha256 `9a6e4f75…0881fe` +
2002 sha256 `657b2223…187a5`, byte-identical).

`CARA-JALANKAN-DI-LAPTOP.txt` rewritten: the "what's new" paragraph
now names the laptop fix + public HEAD `9beb4f5a` (was: freeze
v6r8r3); the rest (silent default, setup, baseline, CLI solve)
unchanged.

NOTE: this `kit-MANIFEST.md` update is deliberately NOT pushed to
the public repo and NO `SHA-MANIFEST` was regenerated — the public
repo is currently consistent with its manifest pinning this file's
previous blob `2c47a156…`; the manifest update rides along with
the next public push. The `gh-proof/bridge/` copy was one
generation behind (2026-12-02 version, blob `145bc617…`) and is
now synced to this version too.

## Verification (from the extracted zip, Linux)

- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `venv/bin/python -m pytest bridge -q` from the extract —
  **321 passed, 16 skipped in 16.29s** (same numbers as the
  previous kit and the S3 sim).
- Extracted tora.exe hashes: 2006
  `9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`,
  2002
  `657b22231f0e4b95fcba5edda6e581c960d9bb22eb1de8a4a5939956c62187a5`.
- Extracted key blobs (== pushed blobs): `bridge/tora_silent.py`
  `850176a586d088a7eebe8cc944deee3bcc56be28`,
  `bridge/tora_driver.py`
  `3472926bc8666401e21f505527f63624f53557f8`,
  `bridge/tora_cli.py`
  `7852b402c7219b6c92cd61e935c595c064a34cc0`,
  `bridge/tora_mcp_server.py`
  `caaa2bb88557b53f6d3ec458bf6e3d4dfa4c5228`,
  `bridge/SHA-MANIFEST-PUBLIC.json`
  `b4b417bf0d826805f7ee2a62445bdafaca83f80d`,
  `bridge/SHA-MANIFEST.json`
  `a1bb662c6f92841eb044558793d671b2585fb150`.
  `skills/tora/SKILL.md` blob `59117aed327c641b73d3cad29d63e475e6265f51`
  verified from `public-root/skills/tora/SKILL.md` (== pushed blob);
  it is NOT shipped inside the zip, same as the old kit (the kit
  ships `bridge/` + `target/` + the CARA file only).
- `setup-windows.ps1` present in the zip, `cab-extracted`
  fallback at line 63. `CARA-JALANKAN-DI-LAPTOP.txt` present and
  current.

Staging used for the rebuild: `/tmp/kit-rebuild4/staging`
(extract of the previous kit + refreshed files; build script
`kit-build4.py`, adapted from `kit-build3.py`: writes
`tora-laptop-test-kit-NEW.zip` first, updated blob checks);
verification extract: `/tmp/kit-verify4`.

## GitHub Actions smoke test (kit itself, fork akunlombadata)

NOT run for this rebuild — parent runs it after the fork sync
(same workflow `tora-kit-smoke.yml` as the previous kit).

---

## Previous kit (rebuild 2026-12-04 ~06:15 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `64466fcf00f207b3277d0ff37050b8b508963b08f912cf5200b22d0d34dc4325`
- Size: 8,810,449 bytes
- Files: 124 (previous kit: 77 files, 8,446,864 bytes, sha256
  `b754d7b5d5f7ce7376250303f9f39b34b69f5b6ae842f4c464f9d1dcd570e1c7`)
- Uploaded to the PRIVATE proof repo: `kits/tora-laptop-test-kit.zip`
  in KuroriShizuri/tora-e2e-proof (never the public repo — the kit
  contains TORA binaries, commercial Pearson software).

## What changed vs the previous kit (2026-12-02 ~10:24 WIB)

The driver is now the **silent E3+P2 build, freeze v6r8r3** — the
exact code pushed to the public repo (KuroriShizuri/tora-mcp, HEAD
`5566877a…`, tree 154 blobs; Opus #15 B1 closed, post-push
validation 3/3). Silent is the DEFAULT in every solve (MCP + CLI);
`--visible` only if you want to watch TORA's window. Key blobs
inside the kit (== pushed blobs): `bridge/tora_silent.py`
`96179fba…`, `bridge/test_min_ip_echo.py` `ec387572…`,
`bridge/SHA-MANIFEST.json` `536af869…`,
`bridge/SHA-MANIFEST-PUBLIC.json` `d4ec8626…`,
`bridge/tora_driver.py` `a85e3786…`, `bridge/tora_problem.py`
`238e0314…` (unchanged since the visible era, same blob as public).

Kit contents = the full public bridge (47 manifest files) + kit-only
extras from local `bridge/`: `BRIDGE-TEST.md`, `README.md`,
`TEST-EVIDENCE.md`, `diag_tora.py`, `setup-windows.ps1`,
`test-template.txt`, `probe_format_variants.py`,
`probe_infeasible_screen.py`, `probe_transport_grid.py`,
`test_parse_output.py`, `test_tora_problem.py`, `test_windows.py`,
`configs/`, `experiments/`, `test-fixtures/` (7 prints). New in this
kit vs the old one: `tora_silent.py` + the stress-test probes and
tests (`test_silent*.py`, `test_guided_limits.py`,
`test_q4_dialogs.py`, `test_min_ip_echo.py`, `test_case17_fix*.py`,
`test_fix2.py`, `test_win32_attribution.py`, `test_smoke_fix.py`,
`probe_p0_cases.py`, `probe_p1_*.py`, `probe_min_ip.py`,
`probe_silent_*.py`, `gen_sha_manifest.py`, `verify_code_sha.py`,
`SHA-MANIFEST*.json`). Vendor files under `target/` untouched
(tora.exe 2006 sha256 `9a6e4f75…0881fe` + 2002 sha256
`657b2223…187a5`, byte-identical to the old kit).

One fix in this kit (not yet in the public repo):
`bridge/setup-windows.ps1` now also looks for the vendor files in
`target/arsip-1/cab-extracted/` (the kit's layout) before falling
back to the kit root. Previously the script only checked `vendor/`
and the kit root, so it could not find TORA inside the kit as
shipped. The proof-repo usage is unaffected (`vendor/` is still
checked first).

`CARA-JALANKAN-DI-LAPTOP.txt` rewritten: silent is the default, the
CLI silent solve is documented, and the result file is
`bridge\test_windows_result.json`. The user will NOT run this kit
on their laptop (their call, 2026-12-04 06:11 WIB) — the kit is
validated instead by the GitHub Actions smoke test below.

## Verification (from the extracted zip, Linux)

- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `venv/bin/python -m pytest bridge -q` from the extract —
  **321 passed, 16 skipped in 17.27s** (exactly the S3 sim numbers;
  16 skips = 1 Windows-only + 4 venv + 11 fixture-absent).
- `python3 -m unittest discover -s bridge -p "test_*.py"` —
  **Ran 304 tests, OK (skipped=17)** (previous kit: 87).
- Extracted `bridge/tora_silent.py`: git hash-object
  `96179fba54b3d33627bf273fb0d55ecebc6fbade` (== pushed blob).
- `setup-windows.ps1` present, contains the `cab-extracted`
  fallback. `CARA-JALANKAN-DI-LAPTOP.txt` present and current.

Staging used for the rebuild: `/tmp/kit-rebuild3/staging`
(extract of the previous kit + refreshed files; build script
`kit-build3.py`); verification extract: `/tmp/kit-verify3`.

## GitHub Actions smoke test (kit itself, fork akunlombadata)

Workflow `tora-kit-smoke.yml` (fork): checks out the fork, extracts
`kits/tora-laptop-test-kit.zip`, runs `bridge/setup-windows.ps1`,
one LP Reddy Mikks solve via CLI with the silent default, plus
`test_tora_problem.py` and `test_windows.py` from the kit.

**Run 47225646172 — conclusion SUCCESS (2026-12-04 ~06:16 WIB,
job wall 65 s, ~2,2 menit tertagih).** Semua langkah success:
- Extract kit: 124 files.
- One-click setup from the kit: success (23 dtk — vendor files
  ditemukan via fallback `target/arsip-1/cab-extracted/` yang baru,
  OCX ter-register, pip install, `tora_cli.py status` ready).
- CLI solve LP Reddy Mikks, silent default: **optimal, z=21.0,
  Exterior=3.0, Interior=1.5, 19,06 dtk, fully_silent=true,
  passed_zero_steal=true, fallback=null**.
- `test_tora_problem.py`: **ALL TESTS PASSED**.
- `test_windows.py`: **PASS** (11/11 checks; Python 3.12.10,
  pywinauto 0.6.9, mcp present, tora.exe 2006 build
  `9a6e4f75fb82…`, z=21.0).
- Bukti: `gh-proof-run/kit-smoke/` (RUN.json, artifact
  `tora-kit-smoke` — kit-solve-lp.json, kit-test-problem.txt,
  kit-test-windows.txt, test_windows_result.json).

Catatan: log solve mencatat `Add-Printer FAIL: The specified
printer already exists` dari background printer warm-up (printer
sudah dibuat setup-windows.ps1 beberapa detik sebelumnya) — tidak
mengganggu solve (exit 0, jawaban benar, 0 steal). Juga
`GetGUIThreadInfo returned FALSE` yang sudah diketahui (diagnostik
popup-mode saja, P2 tetap jalan).

---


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
