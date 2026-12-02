#!/usr/bin/env python3
"""End-to-end Windows test for the TORA bridge (run ON the Windows box).

What it does (all against the REAL TORA.exe, never a solver):
  1. Checks Python version (>= 3.10), TORA.exe presence, pywinauto + mcp.
  2. Writes the Reddy Mikks LP from structured data (tora_problem.py)
     and checks the file is byte-identical to bridge/test-template.txt.
  3. Launches TORA.exe, drives the GUI (Main Menu -> Linear
     Programming -> Select Existing File -> Solve), reads the
     Output Summary, parses it.
  4. Verifies the KNOWN solution: x1 (Exterior) = 3, x2 (Interior) =
     1.5, z = 21. Prints PASS/FAIL and writes test_windows_result.json.

Usage (Windows PowerShell / cmd, inside the copied bridge/ folder):
  python test_windows.py [--tora-path "C:\\Program Files\\vbTora98\\tora.exe"]
                         [--keep-open]

Exit code 0 = PASS (solution matches). Anything else = FAIL, with the
step that failed printed (GUI step name + detail) so it can be fixed
from the log alone.

Prerequisites (see BRIDGE-TEST.md for the full checklist):
  - Windows 10/11, TORA installed (2006 build preferred; see below).
  - Python 3.10+: pip install mcp pywinauto
  - bridge/ folder copied to the box (this file lives inside it).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

EXPECTED = {"Exterior": 3.0, "Interior": 1.5}
EXPECTED_Z = 21.0

# sha256 of the two known builds (from FASE-1-INVENTORY.md).
KNOWN_BUILDS = {
    "9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe": "2006",
    "657b22231f0e4b95fcba5edda6e581c960d9bb22eb1de8a4a5939956c62187a5": "2002",
}


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    ap.add_argument("--keep-open", action="store_true",
                    help="do not close TORA after the test (debugging)")
    args = ap.parse_args()
    result: dict = {"checks": {}, "status": "FAIL"}
    ok = True

    def check(name: str, passed: bool, detail: str = ""):
        nonlocal ok
        result["checks"][name] = {"pass": passed, "detail": detail}
        print(f"[{'PASS' if passed else 'FAIL'}] {name} {detail}")
        if not passed:
            ok = False

    # 1. Environment.
    check("python>=3.10", sys.version_info >= (3, 10),
          f"running {sys.version.split()[0]}")
    check("platform-is-windows", sys.platform == "win32", sys.platform)
    try:
        import pywinauto  # noqa: F401
        check("pywinauto-installed", True, pywinauto.__version__)
    except ImportError:
        check("pywinauto-installed", False, "pip install pywinauto")
    try:
        import mcp  # noqa: F401
        check("mcp-installed", True, "mcp package present")
    except ImportError:
        check("mcp-installed", False, "pip install mcp")

    from tora_driver import ToraDriver, find_tora  # noqa: E402
    from tora_problem import LPProblem  # noqa: E402

    tora = find_tora(args.tora_path)
    check("tora-found", bool(tora), tora or "set --tora-path or TORA_EXE")
    build = "unknown"
    if tora:
        build = KNOWN_BUILDS.get(sha256_of(tora), "unknown")
        check("tora-build-known", build != "unknown",
              f"build={build} sha256={sha256_of(tora)[:12]}...")
    result["tora_path"] = tora
    result["tora_build"] = build

    # 2. File writing: structured Reddy Mikks -> byte-identical file.
    from test_bridge import REDDY  # noqa: E402  (reuse the same problem data)
    from tora_problem import LPConstraint  # noqa: E402
    problem = LPProblem(
        title=REDDY["title"], sense=REDDY["sense"],
        var_names=REDDY["variables"], objective=REDDY["objective"],
        constraints=[LPConstraint(c["coeffs"], c["sense"], c["rhs"])
                     for c in REDDY["constraints"]])
    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    driver = ToraDriver(tora_path=tora, workdir=workdir)
    written = driver.write_problem(problem, "win-test-problem.txt")
    with open(written, "rb") as f, \
            open(os.path.join(HERE, "test-template.txt"), "rb") as g:
        same = f.read() == g.read()
    check("problem-file-byte-identical", same, written)

    # 3. End-to-end solve through the real TORA GUI.
    if tora and sys.platform == "win32":
        try:
            solved = driver.solve_lp_file(os.path.abspath(written))
            result["solution"] = solved
            got_z = solved.get("objective_value")
            got_vars = solved.get("variables", {})
            check("solve-status-optimal",
                  solved.get("status") == "optimal",
                  f"status={solved.get('status')}")
            check("objective-z-21",
                  got_z is not None and abs(got_z - EXPECTED_Z) < 1e-6,
                  f"z={got_z}")
            for name, want in EXPECTED.items():
                got = got_vars.get(name)
                check(f"var-{name}-{want}",
                      got is not None and abs(got - want) < 1e-6,
                      f"{name}={got}")
        except Exception as e:  # noqa: BLE001 - report, don't crash
            check("solve-end-to-end", False, repr(e))
            result["solution_error"] = repr(e)
        finally:
            if not args.keep_open:
                driver.close()
    else:
        check("solve-end-to-end", False, "skipped: not Windows or no TORA")

    result["status"] = "PASS" if ok else "FAIL"
    out = os.path.join(HERE, "test_windows_result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(f"\n{result['status']} — full result in {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
