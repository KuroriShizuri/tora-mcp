# Black-box experiment: resolve TORA LP header lines (no Ghidra needed)

## Goal

Find out what lines 1, 2, 4, 6 of the TORA LP problem file mean.
They are the only unmapped lines left in the LP format
(`FASE-2-DEEP.md` §4). Values in the known-good file (`test.txt`,
Reddy Mikks): L1=`3000`, L2=`5`, L4=`1`, L6=`2`.

## Why Wine is not used here

Wine is NOT installed on the Linux VM used for reverse engineering
(`wine: command not found`, no `/usr/bin/wine*`, checked 2026-12-01).
Installing Wine + the VB6 runtime + TORA's OCXs under Wine is a
separate rabbit hole (winetricks `vb6run`, 32-bit multiarch, ~1 GB);
the experiment is therefore designed to run on the user's Windows
laptop where TORA already runs. (Future option, not attempted now:
`sudo dpkg --add-architecture i386 && sudo apt install wine32`,
then `winetricks vb6run`, then run TORA's `setup.exe` under Wine.)

## Preparation (on Windows)

1. Copy the whole `bridge/` folder to the Windows machine (or at
   least `experiments/variants/`).
2. Confirm TORA opens normally (double-click `tora.exe` in
   `C:\Program Files\vbTora98\`).
3. Baseline first: open the ORIGINAL `test-template.txt`
   (Main Menu → Linear Programming → "Select Existing File") and
   solve it. Expected: x1=3 (Exterior), x2=1.5 (Interior), z=21.
   If the baseline fails, stop — the experiment is invalid until
   the baseline works.

## Procedure (per variant file)

For each file in `experiments/variants/variant-*.txt`:

1. Main Menu → Linear Programming → "Select Existing File" → open
   the variant file.
2. Record in `variants/MANIFEST.md`:
   - **Loads?** — does the input grid appear with the right numbers
     (2 variables, 4 constraints, objective 5 / 4)?
   - **Error message** — copy the exact message box text, if any.
   - **Solution same?** — solve (ALL ITERATIONS) and record x1, x2,
     z. Same as baseline (3, 1.5, 21) or different?
3. Close TORA (or go back to the Main Menu) before the next file.

## How to interpret the results

- A variant that FAILS TO LOAD (error / wrong grid) → that line is
  validated by TORA (e.g. a magic, a count, or a type code). The
  error text usually names the expected value.
- A variant that loads but gives a DIFFERENT SOLUTION → that line
  changes the problem (e.g. L1 = iteration limit: a tiny value like
  1 or 7 may stop the simplex early and give a non-optimal answer).
- A variant that loads with the SAME SOLUTION → that line is inert
  for this problem (may still matter for other problem types).
- The `ALL` variant (all four lines changed) is the control for
  interaction effects.

## Report back

Send back the filled `MANIFEST.md` (or a photo/screenshot of the
error messages + solutions). Those observations, combined with the
Ghidra decompile of the file-reader function, will close the mapping.
