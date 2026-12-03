#!/usr/bin/env python3
"""P1 case 17 — handle-leak diagnosis (fork-only diagnostic).

Full 200 (run 47014417109) failed its TOTAL-handle gate: launcher
handles 147 -> 615 (+318%), tail +54.2% vs a 10% limit, slope
+2.04/solve, sawtooth +5-6/solve with a -38 release every ~15
solves. The smoke-10 "plateau" was a small-N artifact. This probe
identifies the accumulating handle TYPE instead of guessing:

Runs N sequential silent solves (default 40) in ONE probe process,
same problem rotation + per-solve workdirs as
probe_p1_17_endurance.py, and after EVERY solve records:
  * launcher TOTAL/GDI/USER handles (gui_resources, same as the
    endurance trace)
  * per-TYPE handle counts of the launcher pid via Sysinternals
    handle.exe -accepteula -p <pid> -s (downloaded once from
    https://live.sysinternals.com/handle.exe; if the download
    fails the probe still records totals + GC stats)
  * gc.get_count() + gc.get_stats() — does a gen2 collection
    coincide with a handle release?
  * len(tora_driver._PRINTER_SETUP_FLIGHTS) /
    len(tora_driver._PRINTER_READY_CACHE) — module dicts keyed by
    the per-solve workdir; a +1/solve growth here is a permanent
    leak (each flight holds a threading.Event)
  * threading.active_count()
Full handle.exe dumps (named handles) at solves 1, 14, 15, 16, 29,
30, 31, so a release boundary can be diffed by handle NAME.

Exit 0 always (diagnostic, not a gate) unless the run itself
crashes. Writes HANDLE-DIAG.json (+ handle-full-after-*.txt) to
--outdir. Windows-only.

Usage (Windows):
  python probe_p1_17_handle_diag.py --solves 40 --outdir <dir> --tora-path <exe>
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402
import tora_driver as td  # noqa: E402
from probe_p1_17_endurance import ROTATION  # noqa: E402

HANDLE_URL = "https://live.sysinternals.com/handle.exe"
FULL_DUMP_SOLVES = {1, 14, 15, 16, 29, 30, 31}
WALL_BUDGET_S = 50 * 60


def _fetch_handle_exe(outdir, log):
    """Download Sysinternals handle.exe; path or None."""
    dest = os.path.join(outdir, "handle.exe")
    if os.path.exists(dest) and os.path.getsize(dest) > 10000:
        log(f"handle.exe already present ({os.path.getsize(dest)} B)")
        return dest
    # curl first, PowerShell Invoke-WebRequest as fallback.
    for cmd in (
        ["curl.exe", "-L", "--fail", "-o", dest, HANDLE_URL],
        ["powershell", "-NoProfile", "-Command",
         f"Invoke-WebRequest -Uri '{HANDLE_URL}' -OutFile '{dest}'"],
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=90)
            if os.path.exists(dest) and os.path.getsize(dest) > 10000:
                log(f"handle.exe downloaded via {cmd[0]} "
                    f"({os.path.getsize(dest)} B)")
                return dest
            log(f"handle.exe download via {cmd[0]} failed: rc="
                f"{r.returncode} out={(r.stdout + r.stderr)[:200]!r}")
        except Exception as e:
            log(f"handle.exe download via {cmd[0]} raised: {e!r}")
    return None


_TYPE_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _\-\.]*?)\s*:\s*(\d+)\s*$")
_TOTAL_LINE = re.compile(r"total handles?\s*:?\s*(\d+)", re.I)


def _handle_summary(handle_exe, pid):
    """(per-type dict, total or None, raw text) via handle.exe -s."""
    if not handle_exe:
        return None, None, ""
    try:
        r = subprocess.run(
            [handle_exe, "-accepteula", "-p", str(pid), "-s"],
            capture_output=True, text=True, timeout=60)
        raw = r.stdout + r.stderr
        types = {}
        total = None
        for ln in raw.splitlines():
            m = _TOTAL_LINE.search(ln)
            if m:
                total = int(m.group(1))
                continue
            m = _TYPE_LINE.match(ln)
            if m:
                name = m.group(1).strip()
                if name.lower().startswith("handle v"):
                    continue
                types[name] = int(m.group(2))
        return types, total, raw
    except Exception:
        return None, None, ""


def _handle_full_dump(handle_exe, pid, path):
    """Full named-handle dump to path; True on success."""
    if not handle_exe:
        return False
    try:
        r = subprocess.run(
            [handle_exe, "-accepteula", "-p", str(pid)],
            capture_output=True, text=True, timeout=90)
        with open(path, "w", encoding="utf-8", errors="replace") as f:
            f.write(r.stdout)
            f.write(r.stderr)
        return True
    except Exception:
        return False


def _gc_snapshot():
    try:
        counts = gc.get_count()
        stats = gc.get_stats()
        return {
            "gen_counts": list(counts),
            "collections": [s.get("collections", 0) for s in stats],
            "collected": [s.get("collected", 0) for s in stats],
            "uncollectable": [s.get("uncollectable", 0) for s in stats],
        }
    except Exception:
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--solves", type=int, default=40)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--tora-path", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_17_handle_diag is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE

    def log(*a):
        print("[handle-diag]", *a, flush=True)

    handle_exe = _fetch_handle_exe(ns.outdir, log)
    log(f"handle.exe: {handle_exe or 'UNAVAILABLE (totals+GC only)'}")

    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    rows = []
    t_start = time.monotonic()
    try:
        pid = os.getpid()
        log(f"launcher pid={pid}")
        for i in range(1, ns.solves + 1):
            if time.monotonic() - t_start > WALL_BUDGET_S:
                log(f"wall budget reached at solve {i}; stopping")
                break
            name, build, module, mode, sub, fn, tn, expected = \
                ROTATION[(i - 1) % len(ROTATION)]
            tag = f"17-{i:03d}-{name}"
            rec = C.run_silent(tag, problem=build(), module=module,
                               solve_mode=mode, submodule=sub,
                               from_node=fn, to_node=tn,
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path, user_hwnd=user_hwnd)
            errs = C.silent_clean(rec)
            p = rec["parsed"]
            for key, want in expected.items():
                got = p.get(key)
                if got is None or abs(float(got) - float(want)) > 0.01:
                    errs.append(f"{key}: TORA {got} != expected {want}")
            if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
                errs.append(f"orphans: {rec['orphans']}")
            gdi, user, total = C.gui_resources(pid)
            types, htotal, raw = _handle_summary(handle_exe, pid)
            row = {
                "solve": i, "tag": tag,
                "passed": not errs, "errors": errs,
                "total_s": rec.get("total_s"),
                "gdi": gdi, "user": user, "total": total,
                "handle_exe_total": htotal,
                "handle_types": types,
                "gc": _gc_snapshot(),
                "flights": len(td._PRINTER_SETUP_FLIGHTS),
                "printer_cache": len(td._PRINTER_READY_CACHE),
                "threads": threading.active_count(),
                # Case 17 (fix round 3): desktop-handle evidence
                # per solve — Desktop must stay flat after the
                # pump-thread bind removal; hidden_ok must be
                # True on every solve.
                "desktop_ok": rec.get("desktop_ok"),
                "desktop_close": rec.get("desktop_close"),
            }
            if i in FULL_DUMP_SOLVES:
                dump_path = os.path.join(
                    ns.outdir, f"handle-full-after-{i:03d}.txt")
                row["full_dump"] = os.path.basename(dump_path)
                row["full_dump_ok"] = _handle_full_dump(
                    handle_exe, pid, dump_path)
            prev_total = rows[-1]["total"] if rows else None
            row["total_delta"] = (
                None if prev_total is None or total is None
                else total - prev_total)
            rows.append(row)
            log(f"{tag}: passed={row['passed']} total_s="
                f"{rec.get('total_s')} total={total} "
                f"delta={row['total_delta']} flights={row['flights']} "
                f"threads={row['threads']} gc={row['gc'].get('gen_counts')}"
                + (f" types={types}" if types else ""))
            # Atomic partial write after every solve (same rule as
            # the endurance probe: a timeout mid-run keeps evidence).
            tmp = os.path.join(ns.outdir, "HANDLE-DIAG.json.tmp")
            final = os.path.join(ns.outdir, "HANDLE-DIAG.json")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"rows": rows, "handle_exe": bool(handle_exe),
                           "launcher_pid": pid}, f, indent=1)
            os.replace(tmp, final)
        # ---- analysis: which type grows, and what releases?
        analysis = {"n_rows": len(rows)}
        if rows:
            first, last = rows[0], rows[-1]
            analysis["total_first"] = first["total"]
            analysis["total_last"] = last["total"]
            analysis["total_delta"] = (
                None if first["total"] is None or last["total"] is None
                else last["total"] - first["total"])
            analysis["flights_first"] = first["flights"]
            analysis["flights_last"] = last["flights"]
            if first.get("handle_types") and last.get("handle_types"):
                names = sorted(set(first["handle_types"])
                               | set(last["handle_types"]))
                analysis["type_delta_first_last"] = {
                    n: (last["handle_types"].get(n, 0)
                        - first["handle_types"].get(n, 0))
                    for n in names}
            # Biggest release step (most negative total_delta).
            rel = min(rows, key=lambda r: (r["total_delta"] is None,
                                           r["total_delta"] or 0))
            analysis["biggest_release"] = {
                "solve": rel["solve"], "delta": rel["total_delta"],
                "gc_before": (rows[rel["solve"] - 2]["gc"]
                              if rel["solve"] >= 2 else None),
                "gc_after": rel["gc"],
                "type_delta_across_release": None,
            }
            if (rel["solve"] >= 2 and rel.get("handle_types")
                    and rows[rel["solve"] - 2].get("handle_types")):
                prev = rows[rel["solve"] - 2]["handle_types"]
                cur = rel["handle_types"]
                analysis["biggest_release"]["type_delta_across_release"] = {
                    n: cur.get(n, 0) - prev.get(n, 0)
                    for n in sorted(set(prev) | set(cur))}
            analysis["release_solves"] = [
                r["solve"] for r in rows
                if r["total_delta"] is not None and r["total_delta"] <= -10]
        with open(os.path.join(ns.outdir, "HANDLE-DIAG.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "analysis": analysis,
                       "handle_exe": bool(handle_exe),
                       "launcher_pid": pid}, f, indent=1)
        log("ANALYSIS: " + json.dumps(analysis, indent=1))
        return 0
    finally:
        try:
            C.terminate_registered_helpers()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
