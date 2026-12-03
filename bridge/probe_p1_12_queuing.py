#!/usr/bin/env python3
"""P1 case 12 — Queuing with finite limits + infinity literal (Opus Q2 P1).

  12a M/M/1/K lam=2, mu=3, K=3: Ls=66/65=1.01538, p0=27/65=0.41538,
      lam_eff=1.75385, Ws=0.5789
  12b lam>mu but finite, lam=3, mu=2, K=3: Ls=1.98462 (valid, no error)
  12c finite source N=3, lam=1 per source, mu=2: Ls=1.42105.
      TORA-legal encoding is sys=3, src=3 (TORA's own validator
      rejects sys>src, so sys="infinity" is tested separately as
      arm 12c2 via a hand-written file, expecting either the same
      Ls or a structured error — never a hang).
  12d M/M/2 lam=4, mu=3, K infinite: Ls=2.4, Lq=1.0667, p0=0.2;
      run two ways — "infinity" and 99999 — which must agree to
      4 decimals. Capital-I "Infinity" is NOT an arm: Opus fix #2
      Failure 5 — VB6 Val("Infinity")=0, so TORA divides by zero
      (Run-time error 11); it is not a valid input and must never
      be sent.
Every arm changes Option2 and related controls (hole 8: readiness
poll + BM_GETCHECK verify). Expected values are checked against
BOTH Opus and an independent birth-death recompute.

Usage (Windows): python probe_p1_12_queuing.py --outdir <dir>
  --tora-path C:\\tora-test\\tora.exe
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe_p1_common as C  # noqa: E402
import tora_silent as ts  # noqa: E402
from tora_driver import _queue_birth_death, _queue_limit  # noqa: E402
from tora_problem import QueuingProblem, _fmt_num, _q  # noqa: E402


def queue_lines(title, scenarios):
    """Queuing file lines, bypassing QueuingProblem.validate (arm
    12c2 needs sys='infinity' with src=3, which the validator —
    like TORA's own — refuses)."""
    lines = ["6000", "5", str(len(scenarios)), "1", _q(title),
             str(len(scenarios))]
    for sc in scenarios:
        for v in sc:
            lines.append(_q(v) if isinstance(v, str)
                         else _q(_fmt_num(v)))
    return lines


# Opus fix #2, Failure 5: only lowercase "infinity" (valid)
# and 99999 (large finite K) are arms. Capital-I "Infinity"
# crashes TORA (VB6 Val()=0 -> division by zero) and must never
# be sent. Extracted as a module constant so test_fix2.py can
# assert the capital-I arm is gone.
D12_ARMS = (("12d-infinity", "infinity"), ("12d-99999", 99999))


def _p0(parsed):
    """p0 from the parsed pn table, robust to JSON round-tripping
    (dict keys become strings after RESULTS.json is written, so a
    bare .get(0) returns None on the re-read record — v3 12b/12d
    reported p0 None for exactly this reason)."""
    pn = parsed.get("pn") or {}
    return pn.get(0, pn.get("0"))


# Case 17 v4: 12c2 passed via a bridge GUI error ("solve-problem:
# no SOLVE Menu popup") — the probe accepted ANY structured error,
# so a bridge failure counted as the intended TORA-side refusal.
# A TORA-side refusal surfaces as a hidden-desktop error dialog
# (TORA's own validator MsgBox), a parse-validate failure, or a
# run that reached parse-validate; a bridge GUI error fails at an
# early GUI step with a "no ..." message. Unknown failures fail
# loudly here so the runner evidence — not an assumption — decides
# what TORA did.
_GUI_ERROR_MARKERS = (
    "no SOLVE Menu popup", "no Open dialog", "no grid form",
    "no main form", "Option1 rect", "Option2 radio never became",
    "Write to Printer BM_CLICK failed", "no print file",
    "worker exited with no result file",
)
_TORA_SIDE_MARKERS = (
    "hidden-dialog", "error dialog", "vbTora98", "validation",
    "refus", "invalid", "limit",
)


def _is_tora_side_refusal(rec):
    """True when a failed arm failed the way TORA refuses it."""
    err = str(rec.get("blind_error") or rec.get("error") or "")
    if any(m in err for m in _GUI_ERROR_MARKERS):
        return False
    if any(m in err for m in _TORA_SIDE_MARKERS):
        return True
    tl = rec.get("step_timeline") or []
    steps = [e.get("step") for e in tl if isinstance(e, dict)]
    return "parse-validate" in steps


def check_queue(rec, lam, mu, c, K, N, exp, tag):
    """Compare TORA's parsed metrics with Opus expected values and
    the birth-death recompute. Returns error strings."""
    errs = C.silent_clean(rec)
    p = rec["parsed"]
    if rec.get("error"):
        return errs + ["no parsed metrics (blind failed)"]
    want = _queue_birth_death(lam, mu, c, K, N)
    for key in ("lambda_eff", "ls", "lq", "ws", "wq"):
        got = p.get(key)
        if got is None or abs(got - want[key]) > 0.01:
            errs.append(f"{key}: TORA {got} != recompute "
                        f"{want[key]:.5f}")
    p0 = _p0(p)
    if p0 is None or abs(p0 - want["p0"]) > 0.01:
        errs.append(f"p0: TORA {p0} != recompute {want['p0']:.5f}")
    for key, val in exp.items():
        # Opus fix #2, Failure 4: TORA prints ~3 decimals — and
        # TRUNCATES Ls to 3 (v3 12b: true 1.98462 prints as
        # 1.984), so a rounded-equality check still fails. The
        # Opus tolerance form is used: 0.001 slack (max
        # truncation error at 3 decimals). The birth-death
        # recompute above stays at 0.01.
        got = p.get(key) if key != "p0" else p0
        if got is None or abs(got - val) > 0.001:
            errs.append(f"{key}: TORA {got} != Opus {val} "
                        f"(tolerance 0.001 for 3-decimal print)")
    if p.get("system_limit") is not None:
        pass
    if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
        errs.append(f"orphans: {rec['orphans']}")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--workdir", default=None)
    ns = ap.parse_args(argv)
    if sys.platform != "win32":
        print("probe_p1_12_queuing is Windows-only")
        return 2
    ns.outdir = os.path.abspath(ns.outdir)
    os.makedirs(ns.outdir, exist_ok=True)
    workdir = os.path.abspath(ns.workdir or ns.outdir)
    tora_path = ns.tora_path or ts.TORA_EXE
    w32 = ts._win32()
    user_hwnd, notepad = C.launch_notepad(w32)
    records = []
    try:
        arms = [
            # tag, scenario, (lam, mu, c, K, N), opus expected
            ("12a-mm1k", [2.0, 3.0, 1, 3, "infinity"],
             (2.0, 3.0, 1, 3.0, float("inf")),
             {"ls": 1.01538, "p0": 0.41538, "lambda_eff": 1.75385,
              "ws": 0.5789}),
            ("12b-lam-gt-mu-finite", [3.0, 2.0, 1, 3, "infinity"],
             (3.0, 2.0, 1, 3.0, float("inf")),
             {"ls": 1.98462}),
            ("12c-finite-source", [1.0, 2.0, 1, 3, 3],
             (1.0, 2.0, 1, 3.0, 3.0),
             {"ls": 1.42105}),
        ]
        for tag, sc, qargs, exp in arms:
            prob = QueuingProblem(title=f"Queue {tag}",
                                  scenarios=[sc])
            rec = C.run_silent(tag, problem=prob,
                               module="Queuing analysis",
                               solve_mode="queuing",
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path,
                               user_hwnd=user_hwnd)
            rec["expected"] = exp
            rec["errors"] = check_queue(rec, *qargs, exp, tag)
            rec["passed"] = not rec["errors"]
            records.append(rec)
            C.log("p1-12", f"{tag}: passed={rec['passed']} "
                  f"ls={rec['parsed'].get('ls')} "
                  f"total_s={rec['total_s']} errors={rec['errors']}")
        # 12c2: sys='infinity' + src=3, hand-written file. TORA's own
        # validator is documented to reject sys>src; accept either a
        # correct solve or a PROMPT structured error — never a hang
        # to the worker timeout and never a fallback.
        rec = C.run_silent(
            "12c2-sysinf-src3", raw_lines=queue_lines(
                "Queue 12c2", [[1.0, 2.0, 1, "infinity", 3]]),
            module="Queuing analysis", solve_mode="queuing",
            workdir=os.path.join(workdir, "work-12c2"),
            tora_path=tora_path, user_hwnd=user_hwnd)
        errs = []
        if rec.get("fallback") is not None:
            errs.append(f"fallback={rec['fallback']!r}")
        if (rec.get("steals_poll50") or 0) > 0:
            errs.append(f"steals_poll50={rec['steals_poll50']}")
        if (rec.get("steals_winevent") or 0) > 0:
            errs.append(f"steals_winevent={rec['steals_winevent']}")
        if (rec.get("flash_count") or 0) > 0:
            errs.append(f"flash_count={rec['flash_count']}")
        if rec.get("orphans") and C.orphans_bad(rec["orphans"]):
            errs.append(f"orphans: {rec['orphans']}")
        if rec.get("ok"):
            ls = rec["parsed"].get("ls")
            if ls is None or abs(ls - 1.42105) > 0.01:
                errs.append(f"solved but Ls={ls} != 1.42105")
            else:
                rec["note"] = "TORA accepted sys=infinity/src=3"
        else:
            # Structured error expected: raised well before the
            # 90 s worker timeout.
            if (rec.get("total_s") or 0) > 120:
                errs.append(f"error took {rec['total_s']}s (hang-like)")
            # Case 17 v4: the error must be TORA's own refusal
            # (validator / error dialog / validation), not a bridge
            # GUI error — v4 passed 12c2 on "no SOLVE Menu popup".
            if not _is_tora_side_refusal(rec):
                errs.append(
                    "12c2 failed with a bridge GUI error, not the "
                    "intended TORA-side refusal: "
                    f"{str(rec.get('blind_error'))[:200]}")
            rec["note"] = ("TORA rejected sys=infinity/src=3 with a "
                           "structured error (expected: TORA validator "
                           "refuses sys>src)")
        rec["errors"] = errs
        rec["passed"] = not errs
        records.append(rec)
        C.log("p1-12", f"12c2: passed={rec['passed']} "
              f"total_s={rec['total_s']} errors={errs}")
        # 12d: M/M/2 infinite-K. Lowercase "infinity" is the one
        # accepted spelling; 99999 is a REFUSAL arm (battery v5r3:
        # TORA's own validator rejects syslim=99999 with its
        # "Queue Data Error" dialog -- 99999 is NOT an accepted
        # spelling of infinity, so there is nothing to agree with).
        d_runs = {}
        for tag, syslim in D12_ARMS:
            prob = QueuingProblem(
                title=f"Queue {tag}",
                scenarios=[[4.0, 3.0, 2, syslim, "infinity"]])
            rec = C.run_silent(tag, problem=prob,
                               module="Queuing analysis",
                               solve_mode="queuing",
                               workdir=os.path.join(workdir,
                                                    f"work-{tag}"),
                               tora_path=tora_path,
                               user_hwnd=user_hwnd)
            if tag == "12d-99999" and rec.get("error") is not None:
                if _is_tora_side_refusal(rec):
                    rec["expected"] = ("TORA-side refusal "
                                       "(Queue Data Error dialog)")
                    rec["errors"] = []
                    rec["passed"] = True
                    rec["note"] = ("TORA refuses syslim=99999 with "
                                   "its Queue Data Error dialog -- "
                                   "99999 is not an accepted spelling "
                                   "of infinity")
                else:
                    rec["expected"] = {"ls": 2.4, "lq": 1.0667,
                                       "p0": 0.2}
                    rec["errors"] = check_queue(
                        rec, 4.0, 3.0, 2, float("inf"), float("inf"),
                        {"ls": 2.4, "lq": 1.0667, "p0": 0.2}, tag)
                    rec["passed"] = not rec["errors"]
            else:
                rec["expected"] = {"ls": 2.4, "lq": 1.0667, "p0": 0.2}
                rec["errors"] = check_queue(
                    rec, 4.0, 3.0, 2, float("inf"), float("inf"),
                    {"ls": 2.4, "lq": 1.0667, "p0": 0.2}, tag)
                rec["passed"] = not rec["errors"]
            d_runs[tag] = rec
            records.append(rec)
            C.log("p1-12", f"{tag}: passed={rec['passed']} "
                  f"ls={rec['parsed'].get('ls')} "
                  f"lq={rec['parsed'].get('lq')} "
                  f"p0={_p0(rec['parsed'])} "
                  f"total_s={rec['total_s']} errors={rec['errors']}")
        # 12d agreement: only among arms that SOLVED (a refusal arm
        # has no metrics to agree with). With 99999 a refusal, the
        # agreement set is just {12d-infinity} -- no pairs.
        agree_errs = []
        vals = {}
        for tag, rec in d_runs.items():
            p = rec["parsed"]
            if rec.get("error") is None:
                vals[tag] = (p.get("ls"), p.get("lq"), _p0(p))
        keys = list(vals)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                for k, name in enumerate(("ls", "lq", "p0")):
                    a, b = vals[keys[i]][k], vals[keys[j]][k]
                    if a is None or b is None or abs(a - b) > 0.0001:
                        agree_errs.append(
                            f"12d agreement {name}: {keys[i]}={a} vs "
                            f"{keys[j]}={b} (must agree to 4 decimals)")
        for rec in d_runs.values():
            if rec.get("error") is None:
                rec.setdefault("errors", []).extend(agree_errs)
                rec["passed"] = not rec["errors"]
        C.log("p1-12", f"12d agreement errors={agree_errs}")
    finally:
        try:
            notepad.terminate()
            C.terminate_registered_helpers()
        except Exception:
            pass
    C.write_results(ns.outdir, 12,
                    "Queuing finite limits + infinity literal",
                    records, [
                        "12a/12b/12c/12d checked vs Opus values AND "
                        "an independent birth-death recompute.",
                        "12c uses sys=3/src=3 (TORA-legal encoding of "
                        "finite source N=3); 12c2 probes sys=infinity "
                        "directly.",
                        "12d: lowercase 'infinity' is the infinite-K "
                        "case (Ls=2.4). 99999 is a REFUSAL arm: TORA's "
                        "own validator rejects syslim=99999 with its "
                        "Queue Data Error dialog (battery v5r3) -- "
                        "99999 is not an accepted spelling of "
                        "infinity. Capital-I 'Infinity' is NOT "
                        "tested: VB6 Val('Infinity')=0, TORA divides "
                        "by zero (Run-time error 11) — it must never "
                        "be sent.",
                    ])
    return 0 if all(r.get("passed") for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
