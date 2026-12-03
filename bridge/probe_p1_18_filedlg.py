#!/usr/bin/env python3
"""P1 case 18 — File dialog inputs (Opus Q2 P1).

LP Reddy Mikks (z=21) loaded from five awkward paths:
  18a path with spaces
  18b non-ASCII filename (cafe + Japanese)
  18c path longer than 260 characters
  18d UNC path (\\\\localhost\\C$\\...)
  18e file inside a read-only folder
Expect either success (correct z=21, silent) or a HARD structured
error raised promptly. FAIL on: a hidden "file not found" box that
hangs to the worker timeout, any fallback, any steal/flash, or a
wrong answer. An arm whose file cannot even be created on the
runner is reported as not_run (probe-setup limitation), not as a
TORA verdict.

Usage (Windows): python probe_p1_18_filedlg.py --outdir <dir>
  --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402


def _write(path, lines):
    with open(path, "w", encoding="ascii", newline="") as f:
        f.write("\r\n".join(lines) + "\r\n")


_STEP_ORDER = ("launch", "elect", "option2", "dialog-open",
               "dialog-commit", "grid", "save-dialog", "solve-problem",
               "submenu", "go-to-output", "output-combos",
               "all-iterations", "print", "parse-validate")


def _reached_dialog_commit(rec):
    """True when the step timeline shows dialog-commit (or a later
    step) COMPLETED (t1 set). Gap (h): a file-dialog verdict is
    only meaningful once the blind flow actually reached the file
    dialog — an early blind failure ("no SOLVE Menu popup",
    launch/elect/option2/dialog-open) is a bridge error, not
    evidence about the file dialog."""
    tl = rec.get("step_timeline") or []
    done = {e.get("step") for e in tl if e.get("t1") is not None}
    if not done:
        return False
    idx = _STEP_ORDER.index("dialog-commit")
    return any(_STEP_ORDER.index(s) >= idx for s in done
               if s in _STEP_ORDER)


def judge(rec, tag):
    """success | structured-error | inconclusive-bridge-error |
    FAIL-reason list."""
    errs = []
    if rec.get("fallback") is not None:
        errs.append(f"fallback={rec['fallback']!r}")
    if (rec.get("steals_poll50") or 0) > 0:
        errs.append(f"steals_poll50={rec['steals_poll50']}")
    if (rec.get("steals_winevent") or 0) > 0:
        errs.append(f"steals_winevent={rec['steals_winevent']}")
    if (rec.get("foreign_fg_winevent") or 0) > 0:
        errs.append(f"foreign_fg_winevent={rec['foreign_fg_winevent']}")
    if (rec.get("flash_count") or 0) > 0:
        errs.append(f"flash_count={rec['flash_count']}")
    if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
        errs.append(f"orphans: {rec['orphans']}")
    if rec.get("ok"):
        v = rec["parsed"].get("objective_value")
        if v is None or abs(v - 21.0) > 0.01:
            errs.append(f"objective_value: TORA {v} != 21.0")
        return errs, "success"
    if (rec.get("total_s") or 0) > 120:
        errs.append(f"error took {rec['total_s']}s (hang-like; a "
                    f"hidden dialog may have waited for the timeout)")
    # Gap (h): an early blind-step failure is NOT a structured
    # file-dialog error — it never exercised the file dialog, so
    # counting it as "structured-error" would be a vacuous pass
    # (v3 18b did exactly this with "no SOLVE Menu popup").
    if not _reached_dialog_commit(rec):
        errs.append("inconclusive: blind failed before dialog-commit "
                    f"(error={rec.get('blind_error')!r}); the file "
                    "dialog was never exercised")
        return errs, "inconclusive-bridge-error"
    return errs, "structured-error"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_18_filedlg is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    base = os.path.join(tempfile.gettempdir(), "tora-p1-18")
    os.makedirs(base, exist_ok=True)
    lines = C.lp_reddy().to_lines()
    try:
        # ---- 18a: path with spaces.
        d = os.path.join(base, "dir with spaces")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "my problem file.txt")
        _write(p, lines)
        # run_silent writes the file itself; for a custom path we
        # call solve_silent through a thin local wrapper instead.
        rec = _solve_at_path("18a-spaces", p, workdir, tora_path,
                             user_hwnd)
        rec["path"] = p
        errs, outcome = judge(rec, "18a")
        rec["outcome"] = outcome
        rec["errors"] = errs
        rec["passed"] = not errs
        records.append(rec)
        C.log("p1-18", f"18a: passed={rec['passed']} outcome={outcome} "
              f"total_s={rec['total_s']} errors={errs}")
        # ---- 18b: non-ASCII filename.
        p = os.path.join(base, "café-日本語.txt")
        try:
            _write(p, lines)
            rec = _solve_at_path("18b-nonascii", p, workdir, tora_path,
                                 user_hwnd)
            rec["path"] = p
            errs, outcome = judge(rec, "18b")
        except Exception as e:
            rec = {"tag": "18b-nonascii", "passed": None,
                   "total_s": None, "path": p,
                   "note": f"not_run: runner could not create the "
                           f"non-ASCII file: {e!r}"}
            errs, outcome = [], "not_run"
        rec["outcome"] = outcome
        rec["errors"] = errs
        if rec.get("passed") is None:
            rec["passed"] = None
        else:
            rec["passed"] = not errs
        records.append(rec)
        C.log("p1-18", f"18b: passed={rec['passed']} outcome={outcome} "
              f"errors={errs}")
        # ---- 18c: path longer than 260 characters.
        seg = "a" * 40
        d = base
        for _ in range(6):
            d = os.path.join(d, seg)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "deep-problem-file.txt")
        long_ok = True
        try:
            _write(p, lines)
        except OSError:
            try:
                _write("\\\\?\\" + p, lines)
            except OSError as e:
                long_ok = False
                rec = {"tag": "18c-longpath", "passed": None,
                       "total_s": None, "path": p,
                       "note": f"not_run: runner cannot create a "
                               f">260-char path even with \\\\?\\ "
                               f"prefix: {e!r}"}
        if long_ok:
            C.log("p1-18", f"18c path length: {len(p)} chars")
            rec = _solve_at_path("18c-longpath", p, workdir, tora_path,
                                 user_hwnd)
            rec["path"] = p
            errs, outcome = judge(rec, "18c")
            rec["outcome"] = outcome
            rec["errors"] = errs
            rec["passed"] = not errs
        else:
            rec["outcome"] = "not_run"
            rec["errors"] = []
        records.append(rec)
        C.log("p1-18", f"18c: passed={rec['passed']} "
              f"outcome={rec.get('outcome')} "
              f"total_s={rec.get('total_s')} errors={rec.get('errors')}")
        # ---- 18d: UNC path.
        home = os.path.expanduser("~")
        unc = None
        if len(home) > 2 and home[1] == ":":
            rel = home[2:].lstrip("\\")
            unc = "\\\\localhost\\" + home[0] + "$\\" + rel
        if unc:
            ud = os.path.join(unc, "tora-p1-18-unc")
            try:
                os.makedirs(ud, exist_ok=True)
                p = os.path.join(ud, "unc-problem.txt")
                _write(p, lines)
                rec = _solve_at_path("18d-unc", p, workdir, tora_path,
                                     user_hwnd)
                rec["path"] = p
                errs, outcome = judge(rec, "18d")
                rec["outcome"] = outcome
                rec["errors"] = errs
                rec["passed"] = not errs
            except Exception as e:
                rec = {"tag": "18d-unc", "passed": None,
                       "total_s": None, "path": unc,
                       "note": f"not_run: runner cannot write the UNC "
                               f"path {unc}: {e!r}", "outcome": "not_run",
                       "errors": []}
            records.append(rec)
            C.log("p1-18", f"18d: passed={rec['passed']} "
                  f"outcome={rec.get('outcome')} "
                  f"total_s={rec.get('total_s')} "
                  f"errors={rec.get('errors')}")
        else:
            records.append({"tag": "18d-unc", "passed": None,
                            "total_s": None, "outcome": "not_run",
                            "errors": [],
                            "note": "not_run: no drive-letter home to "
                                    "build a UNC path from"})
        # ---- 18e: read-only folder.
        d = os.path.join(base, "readonly-dir")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "ro-problem.txt")
        _write(p, lines)
        subprocess.run(["attrib", "+R", d], capture_output=True,
                       timeout=30)
        try:
            rec = _solve_at_path("18e-readonly", p, workdir, tora_path,
                                 user_hwnd)
        finally:
            subprocess.run(["attrib", "-R", d], capture_output=True,
                           timeout=30)
        rec["path"] = p
        errs, outcome = judge(rec, "18e")
        rec["outcome"] = outcome
        rec["errors"] = errs
        rec["passed"] = not errs
        records.append(rec)
        C.log("p1-18", f"18e: passed={rec['passed']} outcome={outcome} "
              f"total_s={rec['total_s']} errors={errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    decided = [r for r in records if r.get("passed") is not None]
    C.write_results(ns.outdir, 18, "File dialog inputs", records, [
        "Expect success or a hard structured error per arm; a "
        "hidden 'file not found' box waiting for the timeout fails.",
        "not_run arms (if any) are probe-setup limits on the "
        "runner, not TORA verdicts.",
    ])
    return 0 if all(r.get("passed") for r in decided) else 1


def _solve_at_path(tag, path, workdir, tora_path, user_hwnd):
    """solve_silent on an already-written problem file at an
    arbitrary path (bypasses run_silent's own file writing)."""
    import time as _time
    rec = {"tag": tag, "ok": False, "passed": False,
           "total_s": None, "steps_s": {}, "timings": {},
           "steals_poll50": None, "steals_detail": [],
           "steals_winevent": None, "foreign_fg_winevent": None,
           "winevent_raw": [], "step_timeline": [],
           "flash_count": None, "flash_s": None,
           "appstarting_cursor_s": None, "fg_null_poll": None,
           "fallback": None, "blind_error": None,
           "parsed": {}, "raw_len": None, "formfeeds": None,
           "orphans": None, "error": None}
    wd = os.path.abspath(os.path.join(workdir, f"work-{tag}"))
    os.makedirs(wd, exist_ok=True)
    t0 = _time.monotonic()
    try:
        parsed = ts.solve_silent(
            path, module="Linear Programming", solve_mode="lp",
            tora_path=tora_path, workdir=wd, strategy="e3",
            user_hwnd=user_hwnd, fallback_visible=False)
        sil = parsed.get("silent", {}) or {}
        rec["total_s"] = sil.get("total_seconds",
                                 round(_time.monotonic() - t0, 2))
        C._fill_silent_evidence(rec, sil)
        rec["parsed"] = {k: v for k, v in parsed.items()
                         if k not in ("silent", "raw_text")}
        raw = parsed.get("raw_text") or ""
        rec["raw_text"] = raw
        rec["raw_len"] = len(raw)
        rec["formfeeds"] = raw.count("\f")
        rec["ok"] = True
    except Exception as e:
        rec["total_s"] = round(_time.monotonic() - t0, 2)
        rec["error"] = repr(e)
        rec["blind_error"] = repr(e)
        # Gap (h): the step timeline travels with the error so
        # judge() can tell whether the file dialog was reached.
        rec["step_timeline"] = getattr(e, "step_timeline", None)
        dest = os.path.join(wd, f"p1-{tag}-raw-print.txt")
        txt = C._salvage_print(wd, dest)
        if txt is not None:
            rec["raw_text"] = txt
            rec["raw_len"] = len(txt)
            rec["formfeeds"] = txt.count("\f")
    try:
        rec["orphans"] = C.orphan_report()
    except Exception as e:
        rec["orphans"] = {"error": repr(e)}
    return rec


if __name__ == "__main__":
    sys.exit(main())
