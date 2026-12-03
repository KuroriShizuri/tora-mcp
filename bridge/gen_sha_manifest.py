#!/usr/bin/env python3
"""Regenerate bridge/SHA-MANIFEST.json from the current tree.

Run this AFTER every bridge edit and BEFORE pushing, as part of
the freeze: the manifest pins the exact blobs the battery
workflows will verify (see verify_code_sha.py). A stale manifest
fails every workflow by design -- regenerate, don't hand-edit.

Usage (from the tora root):
  python3 bridge/gen_sha_manifest.py            # private manifest
  python3 bridge/gen_sha_manifest.py --public   # public manifest

The public manifest (bridge/SHA-MANIFEST-PUBLIC.json, Opus #12 §4)
pins EXACTLY the 45 bridge files pushed to the public repo
(allowlist from OPUS-PAKET-12.md §6) so the verifier can run in
the public repo. It excludes itself, like the private manifest
excludes itself. Regenerate the PRIVATE manifest first, then the
public one -- the public manifest pins bridge/SHA-MANIFEST.json's
blob, so the order matters. Verify in the public repo with:
  python bridge/verify_code_sha.py --manifest bridge/SHA-MANIFEST-PUBLIC.json --allow-extra
(--allow-extra because the public tree also holds older bridge
files the public manifest does not cover.)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import verify_code_sha as vcs  # noqa: E402

PRIVATE_MANIFEST = "bridge/SHA-MANIFEST.json"
PUBLIC_MANIFEST = "bridge/SHA-MANIFEST-PUBLIC.json"

# Exactly the bridge files pushed to the public repo
# (OPUS-PAKET-12.md §6: 10 changed + 37 new = 47 files, of which
# 45 are under bridge/; README.md and skills/tora/SKILL.md are
# the other two). The public manifest pins all 45, including the
# two non-.py files (SHA-MANIFEST.json, kit-MANIFEST.md); it
# excludes only itself (SHA-MANIFEST-PUBLIC.json), like the
# private manifest excludes itself.
PUBLIC_ALLOWLIST = [
    "bridge/SHA-MANIFEST.json",
    "bridge/gen_sha_manifest.py",
    "bridge/kit-MANIFEST.md",
    "bridge/probe_ip_solve.py",
    "bridge/probe_lp_general.py",
    "bridge/probe_mcp_e2e9.py",
    "bridge/probe_menu_tree.py",
    "bridge/probe_min_ip.py",
    "bridge/probe_minimize.py",
    "bridge/probe_p0_cases.py",
    "bridge/probe_p1_11_transport.py",
    "bridge/probe_p1_12_queuing.py",
    "bridge/probe_p1_13_game.py",
    "bridge/probe_p1_14_network.py",
    "bridge/probe_p1_15_switch.py",
    "bridge/probe_p1_16_coldwarm.py",
    "bridge/probe_p1_17_endurance.py",
    "bridge/probe_p1_17_handle_diag.py",
    "bridge/probe_p1_18_filedlg.py",
    "bridge/probe_p1_common.py",
    "bridge/probe_p3_diag.py",
    "bridge/probe_p4_fix1.py",
    "bridge/probe_remembered.py",
    "bridge/probe_risop_transport_solve.py",
    "bridge/probe_risop_transport_solve2.py",
    "bridge/probe_silent_click.py",
    "bridge/probe_silent_modules.py",
    "bridge/probe_speed_profile.py",
    "bridge/probe_speed_trace.py",
    "bridge/probe_steal_positive_control.py",
    "bridge/test_bridge.py",
    "bridge/test_case17_fix.py",
    "bridge/test_case17_fix2.py",
    "bridge/test_fix2.py",
    "bridge/test_guided_limits.py",
    "bridge/test_min_ip_echo.py",
    "bridge/test_probe_p3_diag.py",
    "bridge/test_q4_dialogs.py",
    "bridge/test_silent.py",
    "bridge/test_silent_holes.py",
    "bridge/test_smoke_fix.py",
    "bridge/test_win32_attribution.py",
    "bridge/tora_cli.py",
    "bridge/tora_driver.py",
    "bridge/tora_mcp_server.py",
    "bridge/tora_silent.py",
    "bridge/verify_code_sha.py",
]


def pin_files(root: str, rels: list[str]) -> dict[str, str] | None:
    """Return {rel: git-blob SHA} for rels, or None on refusal.

    Refuses (prints why, returns None, writes nothing) when a
    file is missing or contains CRLF. The manifest pins LF
    bytes and the repo's .gitattributes forces LF checkouts; a
    CRLF file pinned here would mismatch on EVERY runner.
    Fail at generation time, loudly, instead of shipping a
    manifest that fails the whole battery (battery v6 wave 1,
    2026-12-03: a Windows checkout converted LF -> CRLF and all
    28 runs failed their SHA check).
    """
    files = {}
    for rel in rels:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            print(f"REFUSING: {rel} is missing -- not writing a "
                  f"partial manifest")
            return None
        # CRLF guard (battery v6 wave 1, 2026-12-03): the manifest
        # pins LF bytes and the repo's .gitattributes forces LF
        # checkouts; a CRLF file pinned here would mismatch on
        # EVERY runner. Fail at generation time, loudly, instead
        # of shipping a manifest that fails the whole battery.
        with open(path, "rb") as f:
            if b"\r\n" in f.read():
                print(f"REFUSING: {rel} contains CRLF -- convert "
                      f"to LF before regenerating the manifest")
                return None
        files[rel] = vcs.git_blob_sha(path)
    return files


def write_manifest(out: str, files: dict[str, str], note: str) -> None:
    manifest = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": note,
        "files": files,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"wrote {out}: {len(files)} files")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--public", action="store_true",
                    help="write bridge/SHA-MANIFEST-PUBLIC.json "
                         "pinning exactly the 45 pushed bridge files")
    ns = ap.parse_args(argv)
    if ns.public:
        # Regenerate the private manifest FIRST (see module
        # docstring): this manifest pins
        # bridge/SHA-MANIFEST.json's blob.
        files = pin_files(ROOT, PUBLIC_ALLOWLIST)
        if files is None:
            return 1
        assert PUBLIC_MANIFEST not in files  # excludes itself
        write_manifest(
            os.path.join(ROOT, PUBLIC_MANIFEST), files,
            "Public manifest (Opus #12 §4): pins exactly the 45 "
            "bridge files pushed to the public repo "
            "(OPUS-PAKET-12.md §6). Verify in the public repo "
            "with: python bridge/verify_code_sha.py --manifest "
            "bridge/SHA-MANIFEST-PUBLIC.json --allow-extra. "
            "Regenerate AFTER bridge/SHA-MANIFEST.json -- this "
            "manifest pins its blob. Never hand-edit.")
        return 0
    rels = [rel for rel in vcs.list_bridge_py(ROOT)
            if rel != PRIVATE_MANIFEST]
    files = pin_files(ROOT, rels)
    if files is None:
        return 1
    write_manifest(
        os.path.join(ROOT, PRIVATE_MANIFEST), files,
        "Pinned bridge blobs for the Opus #11 §B-1 per-run "
        "SHA evidence. Regenerate with gen_sha_manifest.py "
        "after any bridge edit; never hand-edit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
