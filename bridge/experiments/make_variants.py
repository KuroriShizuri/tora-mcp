#!/usr/bin/env python3
"""Black-box experiment kit: resolve the unmapped header lines of the
TORA LP file format (L1, L2, L4, L6) WITHOUT Ghidra.

Method: take the known-good test.txt (Reddy Mikks, solution x1=3,
x2=1.5, z=21) and vary ONE header line at a time. Open each variant
in the REAL TORA on Windows (Main Menu -> Linear Programming ->
Select Existing File) and record: does it load? Any error message?
Does the solution change?

Variants (one line changed per file, everything else identical):
  L1 (was 3000): 7, 1, 99999        -> is it max iterations? magic?
  L2 (was 5):    1, 9              -> unknown role
  L4 (was 1):    2, 0              -> unknown role (objective count?)
  L6 (was 2):    1, 3, 4           -> unknown role (nvars repeat? type?)
  L3 (was 2):    1, 3              -> round 2: nvars repeat?
  L7 (was 4):    1, 3, 5           -> round 2: ncons repeat?
  combined: L1=7, L2=1, L4=2, L6=3 -> all changed at once

Round 1 results (run 46678761531): L1 validated (7/1/99999 rejected),
L6 = nvars PROVEN (1/3/4 rejected), L2 + L4 inert (1/9, 0/2 solved
same). Round 2 tests the last two unproven header lines, L3/L7.

Run: python make_variants.py   (works on Linux; files are for Windows)
Output: variants/*.txt + variants/MANIFEST.md (observation table).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tora_problem import LPProblem  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(HERE, "test-template.txt")
OUTDIR = os.path.join(HERE, "experiments", "variants")

VARIANTS = [
    ("L1-7", {"l1": "7"}),
    ("L1-1", {"l1": "1"}),
    ("L1-99999", {"l1": "99999"}),
    ("L2-1", {"l2": "1"}),
    ("L2-9", {"l2": "9"}),
    ("L4-2", {"l4": "2"}),
    ("L4-0", {"l4": "0"}),
    ("L6-1", {"l6": "1"}),
    ("L6-3", {"l6": "3"}),
    ("L6-4", {"l6": "4"}),
    ("L3-1", {"l3": "1"}),
    ("L3-3", {"l3": "3"}),
    ("L7-1", {"l7": "1"}),
    ("L7-3", {"l7": "3"}),
    ("L7-5", {"l7": "5"}),
    ("ALL", {"l1": "7", "l2": "1", "l4": "2", "l6": "3"}),
]


def main() -> int:
    base = LPProblem.from_file(TEMPLATE)
    os.makedirs(OUTDIR, exist_ok=True)
    rows = []
    for name, changes in VARIANTS:
        prob = LPProblem.from_file(TEMPLATE)
        for k, v in changes.items():
            setattr(prob, k, v)
        path = os.path.join(OUTDIR, f"variant-{name}.txt")
        prob.to_file(path)
        changed = ", ".join(f"{k}={base.__dict__[k]}->{v}" for k, v in changes.items())
        rows.append((f"variant-{name}.txt", changed))
        print(f"wrote {path}  ({changed})")
    manifest = os.path.join(OUTDIR, "MANIFEST.md")
    with open(manifest, "w", encoding="utf-8") as f:
        f.write("# Variant manifest — TORA LP header black-box experiment\n\n")
        f.write("Base file: test.txt (Reddy Mikks). Known solution: x1=3, x2=1.5, z=21.\n\n")
        f.write("| File | Changed | Loads? | Error message | Solution same? |\n")
        f.write("|---|---|---|---|---|\n")
        for fname, changed in rows:
            f.write(f"| {fname} | {changed} |  |  |  |\n")
        f.write("\nFill the last three columns per file after opening it in "
                "TORA on Windows. See ../EXPERIMENT.md for instructions.\n")
    print(f"wrote {manifest}")
    print(f"{len(VARIANTS)} variants ready in {OUTDIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
