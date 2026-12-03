#!/usr/bin/env python3
"""Shared helpers for P1 stress cases 11-18 (Opus silent validation).

Windows-only at RUN time (tora.exe); import-safe on Linux.

Every record carries the Opus evidence set: total_s, per-step seconds,
steals_winevent, steals_poll50, flash_s, appstarting_cursor_s,
fallback, blind_error, plus orphan / handle checks where applicable.

Independent validators live here (no trust in the bridge's own
validate_*): exact transport optimum by vertex enumeration with
Fractions (dummy-aware), Nash check, birth-death queuing recompute
(via tora_driver._queue_birth_death), Kruskal / Bellman-Ford /
Edmonds-Karp for networks.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import subprocess
import sys
import time
from fractions import Fraction
from itertools import combinations

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_silent as ts  # noqa: E402
import verify_code_sha  # noqa: E402
from tora_driver import _queue_birth_death  # noqa: E402
from tora_problem import (  # noqa: E402
    GameProblem,
    IPProblem,
    LPConstraint,
    LPProblem,
    NetworkProblem,
    QueuingProblem,
    TransportProblem,
    _fmt_num,
    _q,
)

# ---------------------------------------------------------------- code SHA
# Opus #11 §B-1: per-run proof of WHICH code executed. The
# git-blob SHA of every *.py under bridge/ (computed from the file
# bytes this process really imported) must match
# bridge/SHA-MANIFEST.json, the pinned list of the frozen final
# blobs. Checked once per probe process; any mismatch raises
# loudly (fail-closed: the case fails with a clear message
# instead of running on unknown code). Regenerate the manifest
# with bridge/gen_sha_manifest.py after any bridge edit.
_CODE_SHA = {"done": False, "evidence": None, "error": None}


def code_sha_evidence():
    """SHA evidence for the code this process runs (cached)."""
    if _CODE_SHA["done"]:
        if _CODE_SHA["error"] is not None:
            raise RuntimeError(_CODE_SHA["error"])
        return _CODE_SHA["evidence"]
    try:
        ok, ev = verify_code_sha.verify()
    except Exception as e:  # noqa: BLE001
        _CODE_SHA.update(
            done=True,
            error=f"code SHA verify crashed: {e!r}")
        raise RuntimeError(_CODE_SHA["error"])
    _CODE_SHA["done"] = True
    _CODE_SHA["evidence"] = ev
    if not ok:
        _CODE_SHA["error"] = (
            "code SHA mismatch vs SHA-MANIFEST.json: "
            f"mismatches={ev.get('mismatches')} "
            f"missing={ev.get('missing')} extra={ev.get('extra')}; "
            "regenerate with bridge/gen_sha_manifest.py")
        raise RuntimeError(_CODE_SHA["error"])
    return ev


# ---------------------------------------------------------------- canonical
REDDY_CONSTRAINTS = [
    ([6.0, 4.0], "<=", 24.0),
    ([1.0, 2.0], "<=", 6.0),
    ([-1.0, 1.0], "<=", 1.0),
    ([0.0, 1.0], "<=", 2.0),
]


def lp_reddy():
    return LPProblem(
        title="Reddy Mikks", sense="Maximize",
        var_names=["Exterior", "Interior"],
        objective=[5.0, 4.0],
        constraints=[LPConstraint(c, s, r)
                     for c, s, r in REDDY_CONSTRAINTS])


def transport_2x2():
    return TransportProblem(
        title="Trans 2x2", source_names=["S1", "S2"],
        dest_names=["D1", "D2"], costs=[[1.0, 5.0], [4.0, 2.0]],
        supply=[10.0, 20.0], demand=[15.0, 15.0])


def game_saddle():
    return GameProblem(title="Game saddle",
                       payoffs=[[2.0, 5.0], [1.0, 3.0]])


def mst_4():
    return NetworkProblem(
        title="MST 4", subtype="mst",
        weights=[[0.0, 1.0, 4.0, 3.0],
                 [1.0, 0.0, 2.0, 5.0],
                 [4.0, 2.0, 0.0, 6.0],
                 [3.0, 5.0, 6.0, 0.0]])


def queue_mm1():
    return QueuingProblem(
        title="Queue M/M/1",
        scenarios=[[2.0, 3.0, 1, "infinity", "infinity"]])


def log(tag, *a):
    print(f"[{tag}]", *a, flush=True)


# ---------------------------------------------------------------- user window
# P3 fix: the probe's own helper (Notepad, the "user window") is
# intentionally alive during every solve, so orphan_report() after
# a solve used to list it in probe_children and every P1 case
# flagged a stray notepad.exe. Helpers register their pid here;
# orphan_report() excludes them (but reports them transparently
# as registered_helpers). terminate_registered_helpers() ends the
# helpers AND clears the registry, so a final sweep after the
# case still catches a helper that failed to die.
_REGISTERED_HELPERS = set()


# The orphan sweep's own helpers (smoke-10, 2026-12-03): tasklist.exe
# is spawned by tasklist_has() above and taskkill.exe by the kill
# verification / terminate_registered_helpers(). Either can still
# show up as a transient child in the Toolhelp snapshot — an
# exited helper whose handle is still being reaped — and is NOT an
# orphan of the solve (kill-4 recovery flagged exactly one such
# transient tasklist.exe child). They are excluded from
# probe_children (and therefore from orphans_bad) but listed
# separately as sweep_helpers, so the data is not hidden. A real
# orphan is never named tasklist.exe / taskkill.exe: the bridge
# never launches either as part of a solve.
_SWEEP_HELPER_IMAGES = {"tasklist.exe", "taskkill.exe"}


def register_helper(pid):
    _REGISTERED_HELPERS.add(pid)


def terminate_registered_helpers():
    """Terminate all registered helpers, then clear the registry.

    Clearing matters: after the case ends, a helper that survived
    termination must show up as a genuine orphan in a later sweep.
    """
    pids = list(_REGISTERED_HELPERS)
    _REGISTERED_HELPERS.clear()
    if sys.platform != "win32":
        return
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=30)
        except Exception:
            pass


def launch_notepad(w32):
    """The 'user window': Notepad in the foreground for the whole run."""
    user32 = w32["user32"]
    proc = subprocess.Popen(["notepad.exe"])
    register_helper(proc.pid)
    hwnd = None
    for _ in range(50):
        time.sleep(0.1)
        hwnd = ts._find_top_raw(w32, proc.pid, class_name="Notepad")
        if hwnd:
            break
    if not hwnd:
        log("p1-common", "notepad: no window found; using current foreground")
        return ts._fg_hwnd(w32), proc
    try:
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)
    except Exception as e:
        log("p1-common", f"notepad: SetForegroundWindow failed: {e!r}")
    return hwnd, proc


# ---------------------------------------------------------------- orphans
def tasklist_has(image):
    """True when a process named `image` is alive (tasklist /FI)."""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image}"],
            capture_output=True, text=True, timeout=30)
        lines = [ln for ln in out.stdout.splitlines()
                 if image.lower() in ln.lower()]
        return len(lines) > 0, lines
    except Exception as e:
        return None, [f"tasklist failed: {e!r}"]


def children_of(ppid):
    """PIDs whose parent is ppid (Toolhelp32 snapshot)."""
    if sys.platform != "win32":
        return []
    k32 = ctypes.windll.kernel32
    TH32CS_SNAPPROCESS = 0x2

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", ctypes.c_ulong),
                    ("cntUsage", ctypes.c_ulong),
                    ("th32ProcessID", ctypes.c_ulong),
                    ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                    ("th32ModuleID", ctypes.c_ulong),
                    ("cntThreads", ctypes.c_ulong),
                    ("th32ParentProcessID", ctypes.c_ulong),
                    ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", ctypes.c_ulong),
                    ("szExeFile", ctypes.c_wchar * 260)]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == -1:
        return []
    kids = []
    try:
        pe = PE()
        pe.dwSize = ctypes.sizeof(pe)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.th32ParentProcessID == ppid:
                kids.append((pe.th32ProcessID, pe.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return kids


def enum_desktops():
    """Names of desktops on the current window station (win32 only)."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    names = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_wchar_p,
                            ctypes.c_void_p)

    def cb(name, _param):
        names.append(name)
        return True

    user32.EnumDesktopsW(None, CB(cb), None)
    return names


def gui_resources(pid):
    """(gdi_handles, user_handles, handle_count) for pid, or Nones."""
    if sys.platform != "win32":
        return (None, None, None)
    k32 = ctypes.windll.kernel32
    u32 = ctypes.windll.user32
    PROCESS_QUERY_INFORMATION = 0x0400
    h = k32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if not h:
        return (None, None, None)
    try:
        gdi = u32.GetGuiResources(h, 0)
        user = u32.GetGuiResources(h, 1)
        cnt = ctypes.c_ulong(0)
        ok = k32.GetProcessHandleCount(h, ctypes.byref(cnt))
        return (gdi, user, cnt.value if ok else None)
    finally:
        k32.CloseHandle(h)


def orphan_report():
    """Orphan sweep after a solve: tora.exe alive? ToraHidden desktop
    still open? Any child processes of this probe still alive?
    Registered helpers (the probe's own Notepad user window) are
    excluded from probe_children — they are alive on purpose —
    but listed separately as registered_helpers. The sweep's own
    spawned helpers (tasklist.exe / taskkill.exe) are likewise
    excluded, but listed separately as sweep_helpers."""
    tora_alive, tora_lines = tasklist_has("tora.exe")
    desks = enum_desktops()
    kids = children_of(os.getpid())
    helpers = [k for k in kids if k[0] in _REGISTERED_HELPERS]
    sweep = [k for k in kids
             if k[1].lower() in _SWEEP_HELPER_IMAGES]
    return {
        "tora_exe_alive": bool(tora_alive),
        "tora_tasklist_lines": tora_lines,
        "desktops": desks,
        "hidden_desktop_open": "ToraHidden" in desks,
        "probe_children": [[p, n] for p, n in kids
                           if p not in _REGISTERED_HELPERS
                           and n.lower() not in _SWEEP_HELPER_IMAGES],
        "registered_helpers": [[p, n] for p, n in helpers],
        "sweep_helpers": [[p, n] for p, n in sweep],
    }


def orphans_bad(rep):
    return bool(rep.get("tora_exe_alive")
                or rep.get("hidden_desktop_open")
                or rep.get("probe_children"))


# ---------------------------------------------------------------- percentiles
def pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    i = min(len(s) - 1, max(0, int(math.ceil(q * len(s))) - 1))
    return s[i]


def stats(xs):
    if not xs:
        return {"n": 0, "p50": None, "p95": None, "max": None, "min": None}
    return {"n": len(xs), "p50": pct(xs, 0.5), "p95": pct(xs, 0.95),
            "max": max(xs), "min": min(xs)}


# ---------------------------------------------------------------- silent run
def _steps_seconds(steps):
    out = {}
    for st in steps or []:
        name = st.get("step")
        if name is None:
            continue
        out[name] = round(float(st.get("seconds") or 0.0), 3)
    return out


def _salvage_print(workdir, dest_path):
    """Best-effort raw printout recovery after a blind failure."""
    cands = [os.path.join(workdir, "tora-out.txt"),
             os.path.join(os.path.dirname(workdir),
                          "tora-output-print.txt")]
    for c in cands:
        try:
            if os.path.exists(c):
                with open(c, encoding="utf-8", errors="replace") as f:
                    txt = f.read()
                if txt.strip():
                    if dest_path:
                        with open(dest_path, "w", encoding="utf-8") as f:
                            f.write(txt)
                    return txt
        except Exception:
            continue
    return None


def _fill_silent_evidence(rec, sil):
    """Copy the bridge's silent evidence into a probe record.

    Failure 1 (v3 lesson): the v3 probes recorded only COUNTS
    (steals_poll50=1, winevent=0) and dropped the bridge's steal
    entries — that is why the thief stayed unidentified. The
    entries (HWND + class + title + PID + timestamp) and the
    winevent raw events + step timeline are the identification
    evidence; they must survive into RESULTS.json. Used by
    run_silent and by probe_p1_18's _solve_at_path (same shape).
    """
    rec["steps_s"] = _steps_seconds(sil.get("steps"))
    rec["timings"] = sil.get("timings", {}) or {}
    rec["steals_poll50"] = sil.get("steal_count")
    rec["steals_detail"] = sil.get("steals") or []
    we = sil.get("winevent", {}) or {}
    rec["steals_winevent"] = we.get("steal_count_winevent")
    rec["flash_count"] = we.get("flash_count")
    rec["flash_s"] = sil.get("flash_seconds_launcher")
    rec["foreign_fg_winevent"] = we.get("foreign_foreground_count")
    rec["winevent_raw"] = we.get("raw_events") or []
    rec["step_timeline"] = sil.get("step_timeline") or []
    rec["appstarting_cursor_s"] = sil.get("appstarting_cursor_s")
    rec["fg_null_poll"] = sil.get("fg_null_count_poll")
    rec["fallback"] = sil.get("fallback")
    rec["blind_error"] = sil.get("blind_error")
    # Case 17 (fix round 3): desktop-handle evidence travels with
    # the solve — the pump thread's Default-desktop verification
    # and the hidden-desktop close result. The driver log is
    # discarded by the probe, so without these fields a failing
    # close (or a blind hook) would be invisible again.
    rec["desktop_ok"] = we.get("desktop_ok")
    rec["desktop_verified"] = we.get("desktop_verified")
    rec["desktop_detail"] = we.get("desktop_detail")
    rec["desktop_close"] = sil.get("desktop_close")
    return rec


def run_silent(tag, problem=None, raw_lines=None, module=None,
               solve_mode=None, submodule=None, from_node=1, to_node=None,
               workdir=None, tora_path=None, user_hwnd=None,
               filename=None):
    """One blind solve (strategy e3, NO visible fallback).

    problem: a tora_problem object with .to_file(), or None when
    raw_lines (already-quoted file lines) are written instead.
    Returns a flat evidence record (never raises).
    """
    rec = {"tag": tag, "ok": False, "passed": False,
           "total_s": None, "steps_s": {}, "timings": {},
           "steals_poll50": None, "steals_detail": [],
           "steals_winevent": None, "foreign_fg_winevent": None,
           "winevent_raw": [], "step_timeline": [],
           "flash_count": None, "flash_s": None,
           "appstarting_cursor_s": None, "fg_null_poll": None,
           "fallback": None, "blind_error": None,
           "parsed": {}, "raw_len": None, "formfeeds": None,
           "orphans": None, "error": None, "raw_path": None}
    workdir = os.path.abspath(workdir)
    os.makedirs(workdir, exist_ok=True)
    fname = filename or f"p1-{tag}.txt"
    path = os.path.abspath(os.path.join(workdir, fname))
    t0 = time.monotonic()
    try:
        # Opus #11 §B-1: fail this solve (and therefore the case)
        # when the code on disk is not the frozen pinned code.
        rec["code_sha"] = code_sha_evidence()
        if raw_lines is not None:
            with open(path, "w", encoding="ascii", newline="") as f:
                f.write("\r\n".join(raw_lines) + "\r\n")
        else:
            problem.to_file(path)
        parsed = ts.solve_silent(
            path, module=module, solve_mode=solve_mode,
            submodule=submodule, from_node=from_node, to_node=to_node,
            tora_path=tora_path, workdir=workdir, strategy="e3",
            user_hwnd=user_hwnd, fallback_visible=False)
        sil = parsed.get("silent", {}) or {}
        rec["total_s"] = sil.get("total_seconds",
                                 round(time.monotonic() - t0, 2))
        _fill_silent_evidence(rec, sil)
        rec["parsed"] = {k: v for k, v in parsed.items()
                         if k not in ("silent", "raw_text")}
        raw = parsed.get("raw_text") or ""
        rec["raw_text"] = raw
        rec["raw_len"] = len(raw)
        rec["formfeeds"] = raw.count("\f")
        rec["ok"] = True
    except Exception as e:
        rec["total_s"] = round(time.monotonic() - t0, 2)
        rec["error"] = repr(e)
        rec["blind_error"] = repr(e)
        # Failure 3 / gap (h): the step timeline travels with the
        # error (the bridge attaches it to the raised exception),
        # so a failed arm can still say WHICH step it reached —
        # an early-blind-step error must not count as the intended
        # condition's evidence.
        rec["step_timeline"] = getattr(e, "step_timeline", None)
        # Salvage the raw printout for independent validation even
        # when the bridge's own validator rejected the answer.
        dest = os.path.join(workdir, f"p1-{tag}-raw-print.txt")
        txt = _salvage_print(workdir, dest)
        if txt is not None:
            rec["raw_path"] = dest
            rec["raw_len"] = len(txt)
            rec["formfeeds"] = txt.count("\f")
            rec["raw_text"] = txt
    try:
        rec["orphans"] = orphan_report()
    except Exception as e:
        rec["orphans"] = {"error": repr(e)}
    return rec


def silent_clean(rec):
    """Opus fail gates that apply to every case: no fallback, no
    steal (either counter), no flash, no blind error."""
    bad = []
    if rec.get("fallback") is not None:
        bad.append(f"fallback={rec['fallback']!r}")
    if (rec.get("steals_poll50") or 0) > 0:
        bad.append(f"steals_poll50={rec['steals_poll50']}")
    if (rec.get("steals_winevent") or 0) > 0:
        bad.append(f"steals_winevent={rec['steals_winevent']}")
    # Failure 1: a foreign foreground event (pid outside the
    # TORA/worker set) is a steal even when the pid-filtered
    # counters are 0 — the v3 thief hid exactly here.
    if (rec.get("foreign_fg_winevent") or 0) > 0:
        bad.append(f"foreign_fg_winevent={rec['foreign_fg_winevent']}")
    if (rec.get("flash_count") or 0) > 0 or (rec.get("flash_s") or 0) > 0:
        bad.append(f"flash count={rec['flash_count']} s={rec['flash_s']}")
    if rec.get("blind_error"):
        bad.append(f"blind_error={rec['blind_error']}")
    if rec.get("error"):
        bad.append(f"error={rec['error']}")
    return bad


# ---------------------------------------------------------------- transport
def _solve_linear_frac(rows, rhs):
    """Gaussian elimination over Fractions. rows: n x n, rhs: n.
    Returns solution list or None when singular."""
    n = len(rows)
    a = [[Fraction(rows[i][j]) for j in range(n)] + [Fraction(rhs[i])]
         for i in range(n)]
    for col in range(n):
        piv = None
        for r in range(col, n):
            if a[r][col] != 0:
                piv = r
                break
        if piv is None:
            return None
        a[col], a[piv] = a[piv], a[col]
        pv = a[col][col]
        a[col] = [v / pv for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0:
                f = a[r][col]
                a[r] = [v - f * w for v, w in zip(a[r], a[col])]
    return [a[i][n] for i in range(n)]


def transport_optimum(costs, supply, demand):
    """Exact min-cost transport optimum (Fractions), dummy-aware:
    balances with a zero-cost dummy row/col, then enumerates basic
    feasible solutions. Returns (z_float, allocs {(i,j): float})."""
    m, n = len(costs), len(costs[0])
    cs = [list(map(Fraction, r)) for r in costs]
    sup = list(map(Fraction, supply))
    dem = list(map(Fraction, demand))
    ts, td = sum(sup), sum(dem)
    if ts > td:
        cs = [r + [Fraction(0)] for r in cs]
        dem = dem + [ts - td]
        n += 1
    elif td > ts:
        cs = cs + [[Fraction(0)] * n]
        sup = sup + [td - ts]
        m += 1
    # Equality constraints: m row sums + (n-1) col sums (last col is
    # implied by the totals). Basic size = m + n - 1.
    cells = [(i, j) for i in range(m) for j in range(n)]
    k = m + n - 1
    best = None
    best_alloc = None
    for basic in combinations(range(len(cells)), k):
        nonbasic = [c for c in range(len(cells)) if c not in basic]
        # Unknowns: the k basic cells. Equations: rows (m) + cols (n-1).
        eqs = []
        rhs = []
        for i in range(m):
            eqs.append([1 if cells[b][0] == i else 0 for b in basic])
            rhs.append(sup[i])
        for j in range(n - 1):
            eqs.append([1 if cells[b][1] == j else 0 for b in basic])
            rhs.append(dem[j])
        sol = _solve_linear_frac(eqs, rhs)
        if sol is None:
            continue
        if any(v < 0 for v in sol):
            continue
        alloc = {cells[b]: sol[t] for t, b in enumerate(basic)}
        alloc.update({cells[c]: Fraction(0) for c in nonbasic})
        z = sum(alloc[(i, j)] * cs[i][j]
                for i in range(m) for j in range(n))
        if best is None or z < best:
            best, best_alloc = z, alloc
    if best is None:
        raise ValueError("transport_optimum: no feasible BFS found")
    return float(best), {(i, j): float(v)
                         for (i, j), v in best_alloc.items() if v > 0}


def check_transport_allocs(allocs, costs, supply, demand, z_printed,
                           tol=0.01):
    """Validate TORA's printed transport allocations against the
    problem, dummy-aware. allocs: list of dicts with source/dest/
    amount/coeff (source/dest names as printed). Dummy rows/cols
    (any name not in the problem) must have coeff 0. Returns a list
    of error strings (empty = valid)."""
    errs = []
    src_names = [f"S{i + 1}" for i in range(len(supply))]
    dst_names = [f"D{j + 1}" for j in range(len(demand))]
    cost = {(s, d): costs[i][j]
            for i, s in enumerate(src_names)
            for j, d in enumerate(dst_names)}
    shipped = {s: 0.0 for s in src_names}
    received = {d: 0.0 for d in dst_names}
    # Real-to-real totals only (dummy legs excluded): the dummy is
    # usually IMPLICIT (TORA prints no dummy rows at all), so the
    # real totals, not the printed dummy legs, carry the balance
    # proof — mirroring tora_driver.validate_transport (Opus fix #2
    # F6). Case 17 v4: this checker still demanded
    # received[d] == demand[j] per destination AND
    # dummy_received == imbalance for the dummy-ROW direction, so
    # 11b failed ("D1 received 10.0 < demand 20.0") with z=35
    # correct. TORA prints no dummy-row allocations (unlike 11a's
    # DummyD column legs), so the shortfall IS the imbalance.
    real_shipped = {s: 0.0 for s in src_names}
    real_received = {d: 0.0 for d in dst_names}
    dummy_shipped = 0.0
    dummy_received = 0.0
    total = 0.0
    for a in allocs:
        s, d = a["source"], a["dest"]
        amt, cf = float(a["amount"]), float(a["coeff"])
        if amt < -tol:
            errs.append(f"negative shipment {s}->{d}: {amt}")
        if s in src_names and d in dst_names:
            if abs(cf - cost[(s, d)]) > tol:
                errs.append(f"cost mismatch {s}->{d}: print {cf} vs "
                            f"problem {cost[(s, d)]}")
            shipped[s] += amt
            received[d] += amt
            real_shipped[s] += amt
            real_received[d] += amt
        elif s not in src_names and d in dst_names:
            if abs(cf) > tol:
                errs.append(f"dummy source {s}->{d} coeff {cf} != 0")
            dummy_received += amt
            received[d] += amt
        elif s in src_names and d not in dst_names:
            if abs(cf) > tol:
                errs.append(f"dummy dest {s}->{d} coeff {cf} != 0")
            dummy_shipped += amt
            shipped[s] += amt
        else:
            errs.append(f"allocation with two dummy ends: {s}->{d}")
        total += amt * cf
    if z_printed is None:
        errs.append("no objective value in the print file")
    elif abs(total - z_printed) > max(tol, 1e-6 * abs(z_printed)):
        errs.append(f"objective mismatch: sum amt*coeff {total} != "
                    f"printed z {z_printed}")
    for i, s in enumerate(src_names):
        if shipped[s] > supply[i] + tol:
            errs.append(f"source {s} shipped {shipped[s]} > supply "
                        f"{supply[i]}")
    ts, td = sum(supply), sum(demand)
    if abs(ts - td) <= tol:
        # Balanced: every source ships exactly its supply, every
        # destination receives exactly its demand.
        for i, s in enumerate(src_names):
            if abs(shipped[s] - supply[i]) > tol:
                errs.append(f"source {s} shipped {shipped[s]} != "
                            f"supply {supply[i]}")
        for j, d in enumerate(dst_names):
            if abs(received[d] - demand[j]) > tol:
                errs.append(f"destination {d} received {received[d]} "
                            f"!= demand {demand[j]}")
    elif td > ts:
        # Dummy row supplies (demand - supply): real sources ship
        # all their supply to REAL destinations, real destinations
        # receive at most their demand, and the total shortfall is
        # exactly the imbalance. The dummy leg itself is usually
        # implicit (TORA prints no dummy row): dummy_received is
        # then 0 and the shortfall is td - ts by the real totals
        # alone. If TORA does print the dummy leg, it must equal
        # the imbalance exactly.
        imbalance = td - ts
        for i, s in enumerate(src_names):
            if abs(real_shipped[s] - supply[i]) > tol:
                errs.append(f"source {s} shipped {real_shipped[s]} "
                            f"!= supply {supply[i]}")
        for j, d in enumerate(dst_names):
            if received[d] > demand[j] + tol:
                errs.append(f"destination {d} received {received[d]} "
                            f"> demand {demand[j]}")
        if abs(sum(real_received.values()) - ts) > tol:
            errs.append(f"real destinations received "
                        f"{sum(real_received.values()):.4f}, not total "
                        f"supply {ts} (dummy row should supply "
                        f"{imbalance})")
        if not (abs(dummy_received) <= tol
                or abs(dummy_received - imbalance) <= tol):
            errs.append(f"dummy row supplied {dummy_received}, "
                        f"expected 0 (implicit) or {imbalance}")
    else:
        # Dummy column absorbs (supply - demand): real destinations
        # receive exactly their demand from REAL sources, real
        # sources ship at most their supply, and the total excess
        # is exactly the imbalance. The dummy leg is usually
        # implicit (no dummy column printed): dummy_shipped is then
        # 0; if printed (11a's DummyD legs), it must equal the
        # imbalance exactly.
        imbalance = ts - td
        for j, d in enumerate(dst_names):
            if abs(real_received[d] - demand[j]) > tol:
                errs.append(f"destination {d} received "
                            f"{real_received[d]} != demand "
                            f"{demand[j]}")
        for i, s in enumerate(src_names):
            if shipped[s] > supply[i] + tol:
                errs.append(f"source {s} shipped {shipped[s]} > "
                            f"supply {supply[i]}")
        if abs(sum(real_shipped.values()) - td) > tol:
            errs.append(f"real sources shipped "
                        f"{sum(real_shipped.values()):.4f}, not total "
                        f"demand {td} (dummy column should absorb "
                        f"{imbalance})")
        if not (abs(dummy_shipped) <= tol
                or abs(dummy_shipped - imbalance) <= tol):
            errs.append(f"dummy column absorbed {dummy_shipped}, "
                        f"expected 0 (implicit) or {imbalance}")
    return errs


# ---------------------------------------------------------------- game
def nash_check(payoffs, value, a_mix, b_mix, tol=0.01):
    """Independent Nash check. a_mix/b_mix: dicts A1../B1.. -> float.
    Returns error strings (empty = equilibrium at `value`).

    Opus fix #2, Failure 7: the flat tol=0.01 was too strict for
    TORA's 2-decimal mixes (13a sums 0.99/1.00, 13b 0.99) and the
    Nash deviation check must scale with the payoff magnitudes.
    Mix sums use tol 0.02; each row/column deviation uses
    0.005 * sum(|payoffs|) (Opus's per-row tolerance). The `tol`
    parameter is kept for callers that pass an explicit value.
    """
    errs = []
    m, n = len(payoffs), len(payoffs[0])
    rows = [f"A{i + 1}" for i in range(m)]
    cols = [f"B{j + 1}" for j in range(n)]
    if set(a_mix) != set(rows):
        errs.append(f"A mix keys {sorted(a_mix)} != {rows}")
    if set(b_mix) != set(cols):
        errs.append(f"B mix keys {sorted(b_mix)} != {cols}")
    sum_tol = 0.02
    nash_tol = 0.005 * sum(abs(v) for row in payoffs for v in row)
    for label, mix in (("A", a_mix), ("B", b_mix)):
        s = sum(mix.values())
        if abs(s - 1.0) > sum_tol:
            errs.append(f"Player {label}'s mix sums to {s:.4f}")
        for k, v in mix.items():
            if v < -sum_tol or v > 1.0 + sum_tol:
                errs.append(f"Player {label}'s mix {k}={v} outside [0,1]")
    if value is None:
        errs.append("no game value")
        return errs
    bv = [b_mix.get(c, 0.0) for c in cols]
    for i, row in enumerate(payoffs):
        exp = sum(row[j] * bv[j] for j in range(n))
        if exp > value + nash_tol:
            errs.append(f"row A{i + 1} earns {exp:.4f} vs B's mix, "
                        f"above value {value}")
    av = [a_mix.get(r, 0.0) for r in rows]
    for j in range(n):
        exp = sum(payoffs[i][j] * av[i] for i in range(m))
        if exp < value - nash_tol:
            errs.append(f"column B{j + 1} holds A to {exp:.4f}, below "
                        f"value {value}")
    return errs


# ---------------------------------------------------------------- networks
def kruskal_total(weights):
    """MST total weight (undirected; 0 off-diagonal = no edge)."""
    n = len(weights)
    edges = []
    for i in range(n):
        for j in range(i + 1, n):
            w = weights[i][j]
            if w != 0:
                edges.append((w, i, j))
    edges.sort()
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    total, used = 0.0, 0
    for w, i, j in edges:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj
            total += w
            used += 1
    return total, used


def bellman_ford(weights, s, t):
    """Shortest directed path (0 off-diagonal = no arc, except the
    diagonal). Returns (dist, route) or (None, None) if unreachable."""
    n = len(weights)
    INF = float("inf")
    dist = [INF] * n
    prev = [None] * n
    dist[s] = 0.0
    for _ in range(n - 1):
        changed = False
        for i in range(n):
            if dist[i] == INF:
                continue
            for j in range(n):
                if i != j and weights[i][j] != 0:
                    nd = dist[i] + weights[i][j]
                    if nd < dist[j] - 1e-9:
                        dist[j] = nd
                        prev[j] = i
                        changed = True
        if not changed:
            break
    if dist[t] == INF:
        return None, None
    route, cur = [], t
    while cur is not None:
        route.append(cur + 1)
        cur = prev[cur]
    return dist[t], list(reversed(route))


def edmonds_karp(cap, s, t):
    """Max flow value (0 = no arc)."""
    n = len(cap)
    res = [[float(cap[i][j]) for j in range(n)] for i in range(n)]
    flow = 0.0
    while True:
        parent = [-1] * n
        parent[s] = s
        queue = [s]
        for u in queue:
            for v in range(n):
                if parent[v] == -1 and res[u][v] > 0:
                    parent[v] = u
                    queue.append(v)
                    if v == t:
                        break
            if parent[t] != -1:
                break
        if parent[t] == -1:
            return flow
        aug = float("inf")
        v = t
        while v != s:
            aug = min(aug, res[parent[v]][v])
            v = parent[v]
        v = t
        while v != s:
            res[parent[v]][v] -= aug
            res[v][parent[v]] += aug
            v = parent[v]
        flow += aug


# ---------------------------------------------------------------- output
def write_results(outdir, case_no, title, records, notes,
                  extra=None):
    os.makedirs(outdir, exist_ok=True)
    summary = {"case": case_no, "title": title,
               "records": records, "notes": notes}
    # Opus #11 §B-1: the SHA evidence travels with the results so
    # the extractor can print it per run. A failed check is
    # recorded, not raised, here -- the solves already failed.
    try:
        summary["code_sha"] = code_sha_evidence()
    except Exception as e:  # noqa: BLE001
        summary["code_sha"] = {"ok": False, "error": repr(e)}
    if extra:
        summary.update(extra)
    with open(os.path.join(outdir, "RESULTS.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, indent=2, default=str)
    lines = [f"# P1 case {case_no} — {title}", ""]
    for n in notes:
        lines.append(f"- {n}")
    lines.append("")
    for r in records:
        lines.append(
            f"- **{r.get('tag')}**: passed={r.get('passed')} "
            f"total_s={r.get('total_s')} "
            f"steals_winevent={r.get('steals_winevent')} "
            f"steals_poll50={r.get('steals_poll50')} "
            f"flash_s={r.get('flash_s')} "
            f"appstarting={r.get('appstarting_cursor_s')} "
            f"fallback={r.get('fallback')} "
            f"blind_error={str(r.get('blind_error'))[:160]}")
    with open(os.path.join(outdir, "MANIFEST.md"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return summary
