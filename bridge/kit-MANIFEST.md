# TORA laptop test kit — MANIFEST (rebuild 2026-12-04 ~17:05 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `e837f6cb103ab50352c136e0ac7c2fb7aa33639247991b8c65573fe25ac82550`
- Size: 8,822,059 bytes
- Files: 124 (previous kit: 124 files, 8,819,360 bytes, sha256
  `91d8cf39510c151319f79cac0e6bdd22d08645cc2bd0e8cbe35eef6aa1afb6e3`)
- Uploaded to the PRIVATE proof repo: `kits/tora-laptop-test-kit.zip`
  in KuroriShizuri/tora-e2e-proof (never the public repo — the kit
  contains TORA binaries, commercial Pearson software).
  Upload blob SHA: `d3bb4576a24a2bd54f44d2e81d50e0450d802a85`
  (== `git hash-object` lokal, verified via Contents API).

## What changed vs the previous kit (2026-12-04 ~14:32 WIB)

The **E3 spooler fix, public HEAD `dbbd354…`** (Kiro laptop
commit `be79e2e`, Opus verdict B+B1+B2, P1 0/20 on all four arms).
6 bridge files changed inside the kit (old → new blob):
`bridge/tora_driver.py` `3472926b…` → `11435c49…` (the E3
launcher no longer runs its own printer setup — its worker does
it, via Popen with `cancel_printer_setup()`; no-flight means an
immediate synchronous setup instead of a 60 s dead wait),
`bridge/tora_silent.py` `f5b2d475…` → `c17f801f…`
(`warm_printer=(strategy != "e3")`), `bridge/test_case17_fix.py`
`f6644d75…` → `dc93bf3a…` (9 new tests), `bridge/test_smoke_fix.py`
`877dbb2f…` → `08d69a65…` (Popen mocks),
`bridge/SHA-MANIFEST.json` `c3135288…` → `1dfe7020…`,
`bridge/SHA-MANIFEST-PUBLIC.json` `2fafb55b…` → `63b50f6a…`.
All other public bridge files are byte-identical to the previous
kit; all kit-only extras unchanged. Vendor files under `target/`
untouched (tora.exe 2006 sha256 `9a6e4f75…0881fe` + 2002 sha256
`657b2223…187a5`, byte-identical).

`CARA-JALANKAN-DI-LAPTOP.txt` rewritten: the "what's new" paragraph
now names the E3 spooler fix + public HEAD `dbbd354` (was: CLI
restore + pathfix + HEAD `8754255`); the rest (silent default,
setup, baseline, CLI solve) unchanged. It also notes that
concurrent MCP solves are still unreliable (Case 9) — serialize
solves when reliability matters.

## Verification (from the extracted zip, Linux)

- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `venv/bin/python -m pytest bridge -q` from the extract —
  **335 passed, 16 skipped in 15.87s** (was 326/16 — the +9 are
  the new E3 spooler tests; 16 skips unchanged).
- Extracted tora.exe hashes: 2006
  `9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`,
  2002
  `657b22231f0e4b95fcba5edda6e581c960d9bb22eb1de8a4a5939956c62187a5`.
- Extracted key blobs (== pushed blobs): `bridge/tora_silent.py`
  `c17f801ff682092777af1dbe83d01d4817960f12`,
  `bridge/test_min_ip_echo.py` `ec387572…`,
  `bridge/SHA-MANIFEST.json`
  `1dfe702018a08c20a1e50345a37425fed2ef4a59`,
  `bridge/SHA-MANIFEST-PUBLIC.json`
  `63b50f6a953a835e4da98f4da1ca48462dc03643`,
  `bridge/tora_driver.py` `11435c4982d50f3ac5a8a9c20b46bed23c04dd86`,
  `bridge/tora_cli.py` `4bc51691…`, `bridge/tora_mcp_server.py`
  `1e657e9d…`.

Staging used for the rebuild: `/tmp/kit-rebuild6/staging`
(extract of the previous kit + refreshed files; build script
`kit-build8.py`); verification extract: `/tmp/kit-verify`.

## GitHub Actions smoke test (kit itself, fork akunlombadata)

Workflow `tora-kit-smoke.yml` (fork): checks out the fork, extracts
`kits/tora-laptop-test-kit.zip`, runs `bridge/setup-windows.ps1`,
one LP Reddy Mikks solve via CLI with the silent default, plus
`test_tora_problem.py` and `test_windows.py` from the kit.

**Run 47311712738 — conclusion SUCCESS (2026-12-04 ~17:01 WIB,
job wall ~82 s).** Semua langkah success:
- Extract kit: 124 files (workflow asserts 124).
- One-click setup from the kit: success.
- CLI solve LP Reddy Mikks, silent default: **optimal, z=21.0,
  Exterior=3.0, Interior=1.5, fully_silent=true,
  passed_zero_steal=true, fallback=null, steal_count=0**.
  Worker printer setup took 11.9 s and finished at the
  save-dialog step (before solve-problem) — the B behaviour:
  only the worker sets the printer up.
- `test_tora_problem.py`: **ALL TESTS PASSED**.
- `test_windows.py`: **PASS** (11/11 checks; Python 3.12.10,
  pywinauto 0.6.9, mcp present, tora.exe 2006 build
  `9a6e4f75fb82…`, z=21.0).
- Kit blob at the fork (synced from upstream before dispatch)
  verified == `d3bb4576…` (the uploaded new kit) — the smoke ran
  exactly this kit.
- Bukti: `gh-proof-run/kit-smoke-e3/` (RUN.json, artifact
  `tora-kit-smoke` — kit-solve-lp.json, kit-test-problem.txt,
  kit-test-windows.txt, test_windows_result.json).

---

## Previous kit (rebuild 2026-12-04 ~14:32 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `91d8cf39510c151319f79cac0e6bdd22d08645cc2bd0e8cbe35eef6aa1afb6e3`
- Size: 8,819,360 bytes
- Files: 124 (previous kit: 124 files, 8,819,027 bytes, sha256
  `2bf78fda349ee92f668fe947d196de552b75951fcddf7c0507bb0d35dde1e11a`)
- Uploaded to the PRIVATE proof repo: `kits/tora-laptop-test-kit.zip`
  in KuroriShizuri/tora-e2e-proof (never the public repo — the kit
  contains TORA binaries, commercial Pearson software).
  Upload blob SHA: `29a70bcaa5d57d0690429d5e29eb4bf575b98c98`
  (== `git hash-object` lokal, verified via Contents API).

## What changed vs the previous kit (2026-12-04 ~13:28 WIB)

The **CLI restore + pathfix patch, public HEAD `8754255…`** (Kiro
laptop commit `fbf1d1d`). 3 bridge files changed inside the kit
(old → new blob): `bridge/tora_silent.py` `4bb50cb8…` →
`f5b2d475…` (CLI silent solve restores the default printer in a
finally, in `solve_silent()` and in the E3 worker; both also call
`os.path.abspath()` on the problem path so relative paths with a
sub-folder resolve — the file printer itself, its setup and its
locks are unchanged), `bridge/SHA-MANIFEST.json` `f8a0a329…` →
`c3135288…`, `bridge/SHA-MANIFEST-PUBLIC.json` `a80bf917…` →
`6fcc7bef…`. All other public bridge files are byte-identical to
the previous kit; all kit-only extras unchanged. Vendor files
under `target/` untouched (tora.exe 2006 sha256 `9a6e4f75…0881fe`
+ 2002 sha256 `657b2223…187a5`, byte-identical).

`CARA-JALANKAN-DI-LAPTOP.txt` rewritten: the "what's new" paragraph
now names the CLI restore + pathfix patch + public HEAD `8754255`
(was: silent-shot patch + HEAD `3ca148d`); the rest (silent
default, setup, baseline, CLI solve) unchanged.

## Verification (from the extracted zip, Linux)

- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `venv/bin/python -m pytest bridge -q` from the extract —
  **326 passed, 16 skipped in 15.96s** (same numbers as the
  silent-shot kit — this patch adds no tests; 16 skips unchanged).
- Extracted tora.exe hashes: 2006
  `9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`,
  2002
  `657b22231f0e4b95fcba5edda6e581c960d9bb22eb1de8a4a5939956c62187a5`.
- Extracted key blobs (== pushed blobs): `bridge/tora_silent.py`
  `f5b2d475fb116d04d75d1cb541948873d2f34a83`,
  `bridge/test_min_ip_echo.py` `ec387572…`,
  `bridge/SHA-MANIFEST.json`
  `c3135288…`, `bridge/SHA-MANIFEST-PUBLIC.json`
  `6fcc7bef…`, `bridge/tora_driver.py` `3472926b…`,
  `bridge/tora_cli.py` `4bc51691…`, `bridge/tora_mcp_server.py`
  `1e657e9d…`.

Staging used for the rebuild: `/tmp/kit-rebuild6/staging`
(extract of the previous kit + refreshed files; build script
`kit-build7.py`); verification extract: `/tmp/kit-verify-new2`.

## GitHub Actions smoke test (kit itself, fork akunlombadata)

Workflow `tora-kit-smoke.yml` (fork): checks out the fork, extracts
`kits/tora-laptop-test-kit.zip`, runs `bridge/setup-windows.ps1`,
one LP Reddy Mikks solve via CLI with the silent default, plus
`test_tora_problem.py` and `test_windows.py` from the kit.

**Run 47289302150 — conclusion SUCCESS (2026-12-04 ~14:34 WIB,
job wall ~2 menit).** Semua langkah success:
- Extract kit: 124 files (workflow asserts 124).
- One-click setup from the kit: success.
- CLI solve LP Reddy Mikks, silent default: **optimal, z=21.0,
  Exterior=3.0, Interior=1.5, fully_silent=true,
  passed_zero_steal=true, fallback=null, steal_count=0**.
- `test_tora_problem.py`: **ALL TESTS PASSED**.
- `test_windows.py`: **PASS** (11/11 checks; Python 3.12.10,
  pywinauto 0.6.9, mcp present, tora.exe 2006 build
  `9a6e4f75fb82…`, z=21.0).
- Kit blob at the fork (synced from upstream before dispatch)
  verified == `29a70bca…` (the uploaded new kit) — the smoke ran
  exactly this kit.
- Bukti: log run 47289302150 (job log diunduh dan diperiksa
  langsung; artifact `tora-kit-smoke` tidak diunduh ulang karena
  isinya sama dengan run sebelumnya).

---

## Previous kit (rebuild 2026-12-04 ~13:28 WIB)

File: `tora-laptop-test-kit.zip`
- sha256: `2bf78fda349ee92f668fe947d196de552b75951fcddf7c0507bb0d35dde1e11a`
- Size: 8,819,027 bytes
- Files: 124 (previous kit: 124 files, 8,818,535 bytes, sha256
  `623910b9a329c8d247dbb50817a15b0e1af2c0060ae09b350ea741cdda361608`)
- Uploaded to the PRIVATE proof repo: `kits/tora-laptop-test-kit.zip`
  in KuroriShizuri/tora-e2e-proof (never the public repo — the kit
  contains TORA binaries, commercial Pearson software).
  Upload blob SHA: `158c52d1e20467a5f8377832d7d3e81e8cd8984a`
  (== `git hash-object` lokal, verified via Contents API).

## What changed vs the previous kit (2026-12-04 ~08:42 WIB)

The **OCX `tora_status` patch, public HEAD `161d3aa0…`** (Kiro
laptop commit `67c1e3c`). 5 bridge files changed inside the kit
(old → new blob): `bridge/tora_cli.py` `7852b402…` →
`4bc51691…` (regsvr32 hint text moved into the shared helper
`ocx_setup_hint()`; CLI output unchanged), `bridge/tora_mcp_server.py`
`caaa2bb8…` → `1e657e9d…` (`tora_status()` now reports
`ocx_registered` + driver `ready` / `needs_setup` /
`unavailable_here`, with `missing_ocx` + `next` when a control is
missing), `bridge/test_bridge.py` `e97d656f…` → `845f4b68…`
(new `TestToraStatusOcx`, 5 cases), `bridge/SHA-MANIFEST.json`
`a1bb662c…` → `a8b517ca…`, `bridge/SHA-MANIFEST-PUBLIC.json`
`b4b417bf…` → `9c3111ac…`. All other public bridge files are
byte-identical to the previous kit; all kit-only extras unchanged.
Vendor files under `target/` untouched (tora.exe 2006 sha256
`9a6e4f75…0881fe` + 2002 sha256 `657b2223…187a5`,
byte-identical). One pre-existing entry carried over from the old
kit unchanged: `bridge/experiments/__pycache__/make_variants.cpython-312.pyc`
(stale .pyc, was already in the 08:42 kit).

`CARA-JALANKAN-DI-LAPTOP.txt` rewritten: the "what's new" paragraph
now names the OCX `tora_status` patch + public HEAD `161d3aa0`
(was: laptop fix + HEAD `9beb4f5a`); the rest (silent default,
setup, baseline, CLI solve) unchanged.

NOTE: this `kit-MANIFEST.md` update is LOCAL ONLY for now (same
pattern as the laptop round) — the public repo still pins this
file's blob `7be724ae…` (the 08:42 kit). Push it with the next
public round (regenerate the public manifest then, so it pins the
new blob).

## Verification (from the extracted zip, Linux)

- `python3 bridge/test_tora_problem.py` — ALL TESTS PASSED.
- `venv/bin/python -m pytest bridge -q` from the extract —
  **326 passed, 16 skipped in 16.08s** (was 321/16 — the +5 are
  the new `TestToraStatusOcx` cases; 16 skips unchanged).
- Extracted tora.exe hashes: 2006
  `9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe`,
  2002
  `657b22231f0e4b95fcba5edda6e581c960d9bb22eb1de8a4a5939956c62187a5`.
- Extracted key blobs (== pushed blobs): `bridge/tora_silent.py`
  `850176a586d088a7eebe8cc944deee3bcc56be28`,
  `bridge/tora_driver.py`
  `3472926bc8666401e21f505527f63624f53557f8`,
  `bridge/tora_cli.py`
  `4bc51691f6b1536178d2e4fff470f0389d0b629b`,
  `bridge/tora_mcp_server.py`
  `1e657e9d4c2880e01dc3882678007891ee42fd65`,
  `bridge/test_bridge.py`
  `845f4b68eb47a4c2b8eef4519d5c30201983286d`,
  `bridge/SHA-MANIFEST.json`
  `a8b517ca939fef3fcc6f079cf7be78434a240ccd`,
  `bridge/SHA-MANIFEST-PUBLIC.json`
  `9c3111acf1434b3dbb02d77d077cae4f98487f28`.

Staging used for the rebuild: `/tmp/kit-rebuild5/staging`
(extract of the previous kit + refreshed files; build script
`kit-build5.py`, adapted from `kit-build4.py`: updated HEAD,
blob checks, and CARA text); verification extract:
`/tmp/kit-verify5`.

## GitHub Actions smoke test (kit itself, fork akunlombadata)

Workflow `tora-kit-smoke.yml` (fork): checks out the fork, extracts
`kits/tora-laptop-test-kit.zip`, runs `bridge/setup-windows.ps1`,
one LP Reddy Mikks solve via CLI with the silent default, plus
`test_tora_problem.py` and `test_windows.py` from the kit.

**Run 47260872165 — conclusion SUCCESS (2026-12-04 ~10:40 WIB,
job wall ~80 s).** Semua langkah success:
- Extract kit: 124 files (workflow asserts 124).
- One-click setup from the kit: success (OCX ter-register,
  `tora_cli.py status` ready).
- CLI solve LP Reddy Mikks, silent default: **optimal, z=21.0,
  Exterior=3.0, Interior=1.5, fully_silent=true,
  passed_zero_steal=true, fallback=null, steal_count=0**.
- `test_tora_problem.py`: **ALL TESTS PASSED**.
- `test_windows.py`: **PASS** (tora.exe 2006 build
  `9a6e4f75fb82…`, z=21.0).
- Kit blob at the fork smoke HEAD (`b430b496…`) verified ==
  `3fae5882…` (the uploaded new kit) — the smoke ran exactly
  this kit.
- Bukti: `gh-proof-run/kit-smoke-ocx/` (RUN.json, artifact
  `tora-kit-smoke` — kit-solve-lp.json, kit-test-problem.txt,
  kit-test-windows.txt).

---

## Previous kit (rebuild 2026-12-04 ~08:42 WIB)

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

NOTE: this `kit-MANIFEST.md` update was pushed to the public repo in commit `d26309a9…` (with `SHA-MANIFEST-PUBLIC.json` regenerated to pin it); the public repo previously pinned this file's blob `2c47a156…`. The `gh-proof/bridge/` copy was one generation behind (2026-12-02 version, blob `145bc617…`) and is now synced to this version too.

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
