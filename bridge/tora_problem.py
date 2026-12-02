#!/usr/bin/env python3
"""TORA LP problem file: reader + writer for the plain-text format.

Format (reverse-engineered from test.txt, Reddy Mikks LP, 44 lines,
CRLF, quoted fields) — build 2006, tora.exe sha256 9a6e4f75...:

  L1   "3000"            PROVEN (format experiment run 46678761531):
                         file-type magic = type x 1000; LP = 3000.
                         L1=7/1/99999 rejected by TORA.
  L2   "5"               PROVEN INERT (same run): L2=1 and L2=9 both
                         solved same. Copied verbatim, never validated.
  L3   "2"               PROVEN INERT (format round 2, run
                         46684505198): L3=1 and L3=3 both solved same.
                         Written as str(nvars) when unset, but any
                         value works; the old "L3 = nvars" hypothesis
                         is dead.
  L4   "1"               PROVEN INERT (same run): L4=0 and L4=2 both
                         solved same.
  L5   "title"           problem title (quoted)
  L6   nvars             PROVEN (same run: L6-1/3/4 rejected for the
                         2-var Reddy file; FASE-3-INTEGER reader +
                         writer agree). Written as str(nvars).
  L7   ncons             PROVEN (FASE-3-INTEGER + format round 2,
                         run 46684505198: L7=1/3/5 rejected for the
                         4-constraint Reddy file). Written as
                         str(ncons).
  L8   "Maximize"        sense (quoted; "Maximize" | "Minimize" —
                         read into an 8-char fixed field, §5.11)
  then the DATA section: (ncons+5) grid rows x (nvars+2) fields,
  row-major (FASE-3-INTEGER §5.2/§5.5 — the grid model; the input
  grid is (ncons+6) rows x (nvars+3) cols including its header
  row/col, and the file stores all but the header):
       row 1: var names (nvars) + "" + ""
       row 2: objective coefficients (nvars) + "" + ""
       rows 3..ncons+2: one per constraint:
              coefficients (nvars) + sense + RHS
       row ncons+3: lower bounds (nvars) + "" + ""
       row ncons+4: upper bounds (nvars) + "" + ""
       row ncons+5: integer flags (nvars) + "" + ""
  (The 2 trailing fields of a non-constraint row are the grid's
  sense/RHS columns, empty there. Earlier versions of this module
  misread them as five separate "" aux blocks of nvars lines each
  — that layout only coincides with the grid model at nvars=2.)

Total lines = 8 + (ncons+5)*(nvars+2). Verified: 2 vars, 4 cons ->
44 lines, byte-identical to test.txt. The OLD formula
8 + 10*nvars + ncons*(nvars+2) is wrong by 5*(nvars-2) fields for
nvars != 2 — exactly the SIZE3 (+5) / INTFLAG (-5) failures of
lp-general run 46679500514. Round-trip (parse test.txt -> write ->
diff) is byte-identical; see test_bridge.py.

The black-box experiment kit in experiments/make_variants.py
varies L1/L2/L3/L4/L6/L7 — all resolved: round 1 (run 46678761531)
L1/L2/L4/L6, round 2 (run 46684505198) L3/L7. LP header fully
mapped: L1 magic, L2/L3/L4 inert, L5 title, L6=nvars, L7=ncons,
L8 sense.

Integer Programming (IPProblem, below) uses the SAME layout
with L1 = "5000" and ONE extra data row — the unrestr'd flags —
between the upper bounds and the integer flags, so the data
section is (ncons+6) rows x (nvars+2) fields and the total is
8 + (ncons+6)*(nvars+2) lines (48 for the Reddy shape). PROVEN
by black box (IP-GRID, run 46692094357): a 2-var, 2-constraint
file with 32 position-encoded data fields filled the 9x5 grid
row-major — names, objective (row label = the L8 sense string),
constraints, lower, upper, unrestr'd, integer — and the header
boxes showed title=L5, nvars=L6, ncons=L7. The IP solve menu is
a single "Solve Problem" (no Algebraic/Final solution submenu),
so the driver needs a module-specific solve path; the writer is
ready.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

# Defaults copied verbatim from test.txt (Reddy Mikks). These are
# OBSERVED values, not understood semantics.
DEFAULT_L1 = "3000"
DEFAULT_L2 = "5"
DEFAULT_L4 = "1"


def _q(value: str) -> str:
    """Quote one field the way TORA writes it: double quotes around it."""
    return f'"{value}"'


def _uq(line: str) -> str:
    """Unquote one line: strip surrounding double quotes if present."""
    line = line.rstrip("\r\n")
    if len(line) >= 2 and line.startswith('"') and line.endswith('"'):
        return line[1:-1]
    return line


def _num(text: str) -> float:
    return float(text.strip())


def _fmt_num(value: float) -> str:
    return f"{value:.2f}"


def _limit_value(value) -> float:
    """A Queuing limit as a number: \"infinity\" (or float inf) -> inf,
    \"\" -> 0.0 (TORA reads an empty limit as 0 -- rounds 3/5/6),
    anything else -> float(value)."""
    if isinstance(value, str) and value.strip().lower() == "infinity":
        return math.inf
    if value == float("inf"):
        return math.inf
    if value == "":
        return 0.0
    return float(value)


@dataclass
class LPConstraint:
    coeffs: list[float]
    sense: str  # "<=", ">=", "="
    rhs: float


@dataclass
class LPProblem:
    title: str
    sense: str  # "Maximize" | "Minimize"
    var_names: list[str]
    objective: list[float]
    constraints: list[LPConstraint]
    lower_bounds: list[float] | None = None
    upper_bounds: list[str] | None = None  # "infinity" or numeric string
    integer_flags: list[str] | None = None  # "n" | "y" (presumed)
    # Unmapped raw fields, preserved verbatim for round-trip fidelity.
    l1: str = DEFAULT_L1
    l2: str = DEFAULT_L2
    l4: str = DEFAULT_L4
    # Header lines derived from the problem when left unset: L3 =
    # str(nvars) (any value works -- L3 is PROVEN INERT, format
    # round 2 run 46684505198), L6 = nvars, L7 = ncons. L6 = nvars
    # is PROVEN by the format experiment (run 46678761531: L6-1/3/4
    # rejected, L6=2 accepted for the 2-var Reddy file; SIZE3 failed
    # in lpgen1 precisely because the stale default L6="2" was
    # written for a 3-var problem). L7 = ncons is PROVEN by static
    # proof + format round 2 (L7=1/3/5 rejected). Set explicitly to
    # vary them in experiments (from_file always sets them from the
    # file).
    l3: str | None = None
    l6: str | None = None
    l7: str | None = None

    @property
    def nvars(self) -> int:
        return len(self.var_names)

    @property
    def ncons(self) -> int:
        return len(self.constraints)

    def _defaults(self) -> None:
        n = self.nvars
        if self.lower_bounds is None:
            self.lower_bounds = [0.0] * n
        if self.upper_bounds is None:
            self.upper_bounds = ["infinity"] * n
        if self.integer_flags is None:
            self.integer_flags = ["n"] * n

    def validate(self) -> list[str]:
        errors: list[str] = []
        n = self.nvars
        if n == 0:
            errors.append("no variables")
        if self.sense not in ("Maximize", "Minimize"):
            errors.append(f"sense must be Maximize|Minimize, got {self.sense!r}")
        if len(self.objective) != n:
            errors.append("objective length != nvars")
        for i, c in enumerate(self.constraints):
            if len(c.coeffs) != n:
                errors.append(f"constraint {i}: coeffs length != nvars")
            if c.sense not in ("<=", ">=", "="):
                errors.append(f"constraint {i}: bad sense {c.sense!r}")
        for name in ("lower_bounds", "upper_bounds", "integer_flags"):
            v = getattr(self, name)
            if v is not None and len(v) != n:
                errors.append(f"{name} length != nvars")
        return errors

    def to_lines(self) -> list[str]:
        self._defaults()
        errors = self.validate()
        if errors:
            raise ValueError("invalid LPProblem: " + "; ".join(errors))
        n = self.nvars
        lines: list[str] = [
            self.l1,
            self.l2,
            self.l3 if self.l3 is not None else str(n),
            self.l4,
            _q(self.title),
            self.l6 if self.l6 is not None else str(n),
            self.l7 if self.l7 is not None else str(self.ncons),
            _q(self.sense),
        ]
        # Data section: (ncons+5) grid rows x (nvars+2) fields.
        # A non-constraint row is nvars values + 2 empty fields
        # (the grid's sense/RHS columns).
        def row(values) -> list[str]:
            return [_q(v) for v in values] + [_q(""), _q("")]

        lines += row(self.var_names)
        lines += row([_fmt_num(v) for v in self.objective])
        for c in self.constraints:
            lines += [_q(_fmt_num(v)) for v in c.coeffs]
            lines += [_q("        " + c.sense)]
            lines += [_q(_fmt_num(c.rhs))]
        lines += row([_fmt_num(v) for v in self.lower_bounds])
        lines += row(self.upper_bounds)
        lines += row(self.integer_flags)
        return lines

    def to_file(self, path: str) -> str:
        """Write CRLF text file exactly like TORA's own files."""
        with open(path, "w", encoding="ascii", newline="") as f:
            f.write("\r\n".join(self.to_lines()) + "\r\n")
        return path

    @classmethod
    def from_lines(cls, raw_lines: list[str]) -> "LPProblem":
        lines = [ln.rstrip("\r\n") for ln in raw_lines if ln.strip() != "" or True]
        # Keep empty lines: the format has quoted "" lines, never truly
        # empty lines. Drop a trailing empty line from a final newline.
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) < 8:
            raise ValueError(f"file too short: {len(lines)} lines")
        l1, l2 = _uq(lines[0]), _uq(lines[1])
        l3 = _uq(lines[2])
        nvars = int(l3)
        l4 = _uq(lines[3])
        title = _uq(lines[4])
        l6 = _uq(lines[5])
        l7 = _uq(lines[6])
        ncons = int(l7)
        sense = _uq(lines[7])
        pos = 8

        def take(k: int) -> list[str]:
            nonlocal pos
            chunk = [_uq(lines[pos + i]) for i in range(k)]
            pos += k
            return chunk

        # Data section: (ncons+5) rows x (nvars+2) fields. A
        # non-constraint row carries nvars values + 2 empty fields
        # (the grid's sense/RHS columns); take_row returns the
        # values, ignoring the 2 empties.
        def take_row() -> list[str]:
            return take(nvars + 2)[:nvars]

        var_names = take_row()
        objective = [_num(v) for v in take_row()]
        constraints: list[LPConstraint] = []
        for _ in range(ncons):
            chunk = take(nvars + 2)
            coeffs = [_num(v) for v in chunk[:nvars]]
            c_sense = chunk[nvars].strip()
            rhs = _num(chunk[nvars + 1])
            constraints.append(LPConstraint(coeffs, c_sense, rhs))
        lower = [_num(v) for v in take_row()]
        upper = take_row()
        int_flags = take_row()
        if pos != len(lines):
            raise ValueError(
                f"trailing lines: parsed {pos} of {len(lines)} "
                f"(nvars={nvars}, ncons={ncons})"
            )
        return cls(
            title=title, sense=sense, var_names=var_names,
            objective=objective, constraints=constraints,
            lower_bounds=lower, upper_bounds=upper,
            integer_flags=int_flags,
            l1=l1, l2=l2, l3=l3, l4=l4, l6=l6, l7=l7,
        )

    @classmethod
    def from_file(cls, path: str) -> "LPProblem":
        with open(path, encoding="ascii") as f:
            return cls.from_lines(f.read().splitlines())


@dataclass
class IPProblem:
    """Integer Programming problem file — same layout as LPProblem
    with L1 = "5000" and one extra data row.

    Data section: (ncons+6) grid rows x (nvars+2) fields,
    row-major (IP-GRID, run 46692094357):
         row 1: var names (nvars) + "" + ""
         row 2: objective coefficients (nvars) + "" + ""
                (the grid labels this row with the L8 sense string)
         rows 3..ncons+2: one per constraint:
                coefficients (nvars) + sense + RHS
         row ncons+3: lower bounds (nvars) + "" + ""
         row ncons+4: upper bounds (nvars) + "" + ""
         row ncons+5: unrestr'd flags (nvars) + "" + ""
         row ncons+6: integer flags (nvars) + "" + ""
    Total lines = 8 + (ncons+6)*(nvars+2). Defaults: integer
    flags "y" (it is an integer program), unrestr'd flags "n".
    """

    title: str
    sense: str  # "Maximize" | "Minimize"
    var_names: list[str]
    objective: list[float]
    constraints: list[LPConstraint]
    lower_bounds: list[float] | None = None
    upper_bounds: list[str] | None = None  # "infinity" or numeric string
    unrestrd_flags: list[str] | None = None  # "n" | "y"
    integer_flags: list[str] | None = None  # "n" | "y"
    l1: str = "5000"
    l2: str = DEFAULT_L2
    l4: str = DEFAULT_L4
    l3: str | None = None
    l6: str | None = None
    l7: str | None = None

    @property
    def nvars(self) -> int:
        return len(self.var_names)

    @property
    def ncons(self) -> int:
        return len(self.constraints)

    def _defaults(self) -> None:
        n = self.nvars
        if self.lower_bounds is None:
            self.lower_bounds = [0.0] * n
        if self.upper_bounds is None:
            self.upper_bounds = ["infinity"] * n
        if self.unrestrd_flags is None:
            self.unrestrd_flags = ["n"] * n
        if self.integer_flags is None:
            self.integer_flags = ["y"] * n

    def validate(self) -> list[str]:
        errors: list[str] = []
        n = self.nvars
        if n == 0:
            errors.append("no variables")
        if self.sense not in ("Maximize", "Minimize"):
            errors.append(f"sense must be Maximize|Minimize, got {self.sense!r}")
        if len(self.objective) != n:
            errors.append("objective length != nvars")
        for i, c in enumerate(self.constraints):
            if len(c.coeffs) != n:
                errors.append(f"constraint {i}: coeffs length != nvars")
            if c.sense not in ("<=", ">=", "="):
                errors.append(f"constraint {i}: bad sense {c.sense!r}")
        for name in ("lower_bounds", "upper_bounds",
                     "unrestrd_flags", "integer_flags"):
            v = getattr(self, name)
            if v is not None and len(v) != n:
                errors.append(f"{name} length != nvars")
        return errors

    def to_lines(self) -> list[str]:
        self._defaults()
        errors = self.validate()
        if errors:
            raise ValueError("invalid IPProblem: " + "; ".join(errors))
        n = self.nvars
        lines: list[str] = [
            self.l1,
            self.l2,
            self.l3 if self.l3 is not None else str(n),
            self.l4,
            _q(self.title),
            self.l6 if self.l6 is not None else str(n),
            self.l7 if self.l7 is not None else str(self.ncons),
            _q(self.sense),
        ]

        def row(values) -> list[str]:
            return [_q(v) for v in values] + [_q(""), _q("")]

        lines += row(self.var_names)
        lines += row([_fmt_num(v) for v in self.objective])
        for c in self.constraints:
            lines += [_q(_fmt_num(v)) for v in c.coeffs]
            lines += [_q("        " + c.sense)]
            lines += [_q(_fmt_num(c.rhs))]
        lines += row([_fmt_num(v) for v in self.lower_bounds])
        lines += row(self.upper_bounds)
        lines += row(self.unrestrd_flags)
        lines += row(self.integer_flags)
        return lines

    def to_file(self, path: str) -> str:
        """Write CRLF text file exactly like TORA's own files."""
        with open(path, "w", encoding="ascii", newline="") as f:
            f.write("\r\n".join(self.to_lines()) + "\r\n")
        return path

    @classmethod
    def from_lines(cls, raw_lines: list[str]) -> "IPProblem":
        lines = [ln.rstrip("\r\n") for ln in raw_lines]
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) < 8:
            raise ValueError(f"file too short: {len(lines)} lines")
        l1, l2 = _uq(lines[0]), _uq(lines[1])
        l3 = _uq(lines[2])
        nvars = int(l3)
        l4 = _uq(lines[3])
        title = _uq(lines[4])
        l6 = _uq(lines[5])
        l7 = _uq(lines[6])
        ncons = int(l7)
        sense = _uq(lines[7])
        pos = 8

        def take(k: int) -> list[str]:
            nonlocal pos
            chunk = [_uq(lines[pos + i]) for i in range(k)]
            pos += k
            return chunk

        def take_row() -> list[str]:
            return take(nvars + 2)[:nvars]

        var_names = take_row()
        objective = [_num(v) for v in take_row()]
        constraints: list[LPConstraint] = []
        for _ in range(ncons):
            chunk = take(nvars + 2)
            coeffs = [_num(v) for v in chunk[:nvars]]
            c_sense = chunk[nvars].strip()
            rhs = _num(chunk[nvars + 1])
            constraints.append(LPConstraint(coeffs, c_sense, rhs))
        lower = [_num(v) for v in take_row()]
        upper = take_row()
        unrestrd = take_row()
        int_flags = take_row()
        if pos != len(lines):
            raise ValueError(
                f"trailing lines: parsed {pos} of {len(lines)} "
                f"(nvars={nvars}, ncons={ncons})"
            )
        return cls(
            title=title, sense=sense, var_names=var_names,
            objective=objective, constraints=constraints,
            lower_bounds=lower, upper_bounds=upper,
            unrestrd_flags=unrestrd, integer_flags=int_flags,
            l1=l1, l2=l2, l3=l3, l4=l4, l6=l6, l7=l7,
        )

    @classmethod
    def from_file(cls, path: str) -> "IPProblem":
        with open(path, encoding="ascii") as f:
            return cls.from_lines(f.read().splitlines())




@dataclass
class QueuingProblem:
    """Queuing (M/M/c) problem file — type 6, L1 = "6000".

    Header: 6 lines only (L1–L6, NO L7/L8):
         L1 = "6000" (magic), L2 = "5", L3 = #scenarios (inert,
         written like LP's L3), L4 = "1", L5 = title,
         L6 = #scenarios N.
    Data section: N x 5 fields, row-major (QUEUE-HDR, run
    46769962777): one row per scenario, columns Lambda, Mu,
    Nbr. of Servers, System Limit, Source Limit. Empty System /
    Source Limit ("") does NOT mean infinite -- REFUTED by the
    solve probes (rounds 3/5/6: empty reads as 0; 0/0 overflows
    on any output selection). The GUI's own word for a blank
    limit is "infinity" (round 10: the grid displays "infinity";
    round 13: manual entry with those limits prints true M/M/1,
    Ls=2.00). A limit may therefore be the literal string
    "infinity" (written verbatim, preserved on re-parse); round
    14 PROVED the file reader accepts that literal (run
    46779693844: prints true M/M/1, Ls=2.00).
    Total lines = 6 + N*5 (21 for N=3).
    """

    title: str
    scenarios: list[list]  # each: [lambda, mu, servers, sys_limit, src_limit]
    l1: str = "6000"
    l2: str = DEFAULT_L2
    l4: str = DEFAULT_L4
    l3: str | None = None
    l6: str | None = None

    @property
    def nscen(self) -> int:
        return len(self.scenarios)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.nscen == 0:
            errors.append("need at least one scenario")
        for i, sc in enumerate(self.scenarios):
            if len(sc) != 5:
                errors.append(f"scenario {i}: need 5 fields")
                continue
            lam, mu, servers = sc[0], sc[1], sc[2]
            if not (lam > 0):
                errors.append(f"scenario {i}: lambda must be > 0")
            if not (mu > 0):
                errors.append(f"scenario {i}: mu must be > 0")
            if not (isinstance(servers, (int, float)) and servers >= 1):
                errors.append(f"scenario {i}: servers must be >= 1")
            # TORA's own validator (dialog "Queue Data Error",
            # checklist string 0x411e0c) rejects these BEFORE solving,
            # so fail fast here with the same reason instead of
            # driving TORA into a dialog:
            # (4) System Limit exceeds Source Limit;
            # (3) Lambda >= mu*c in an infinite queue (infinite
            # system AND infinite source -- a finite system cap has
            # a steady state at any rho, so it is not checked).
            try:
                sys_n = _limit_value(sc[3])
                src_n = _limit_value(sc[4])
            except (TypeError, ValueError):
                errors.append(f"scenario {i}: limits must be numbers "
                              f"or \"infinity\"")
                continue
            if sys_n > src_n:
                errors.append(f"scenario {i}: system limit exceeds "
                              f"source limit (TORA rejects this)")
            if (math.isinf(src_n) and math.isinf(sys_n)
                    and not (lam < mu * servers)):
                errors.append(f"scenario {i}: lambda >= mu*c with "
                              f"infinite system and infinite source "
                              f"(no steady state; TORA rejects this)")
        return errors

    def to_lines(self) -> list[str]:
        errors = self.validate()
        if errors:
            raise ValueError("invalid QueuingProblem: " + "; ".join(errors))
        n = self.nscen
        lines: list[str] = [
            self.l1,
            self.l2,
            self.l3 if self.l3 is not None else str(n),
            self.l4,
            _q(self.title),
            self.l6 if self.l6 is not None else str(n),
        ]
        for sc in self.scenarios:
            for v in sc:
                # A limit may be the literal string "infinity"
                # (the GUI's own word, round 10) or float("inf");
                # both are written verbatim as "infinity".
                if isinstance(v, str):
                    lines.append(_q(v))
                elif v == float("inf"):
                    lines.append(_q("infinity"))
                else:
                    lines.append(_q(_fmt_num(v)))
        return lines

    def to_file(self, path: str) -> str:
        """Write CRLF text file exactly like TORA's own files."""
        with open(path, "w", encoding="ascii", newline="") as f:
            f.write("\r\n".join(self.to_lines()) + "\r\n")
        return path

    @classmethod
    def from_lines(cls, raw_lines: list[str]) -> "QueuingProblem":
        lines = [ln.rstrip("\r\n") for ln in raw_lines]
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) < 6:
            raise ValueError(f"file too short: {len(lines)} lines")
        l1, l2 = _uq(lines[0]), _uq(lines[1])
        l3 = _uq(lines[2])
        nscen = int(l3)
        l4 = _uq(lines[3])
        title = _uq(lines[4])
        l6 = _uq(lines[5])
        pos = 6
        scenarios: list[list] = []
        for _ in range(nscen):
            row = []
            for _ in range(5):
                v = _uq(lines[pos])
                pos += 1
                # Preserve the "infinity" literal as a string
                # (round 14); "" stays "", numbers parse as float.
                if v == "" or v.strip().lower() == "infinity":
                    row.append(v if v == "" else "infinity")
                else:
                    row.append(_num(v))
            scenarios.append(row)
        if pos != len(lines):
            raise ValueError(
                f"trailing lines: parsed {pos} of {len(lines)} "
                f"(scenarios={nscen})"
            )
        return cls(title=title, scenarios=scenarios,
                   l1=l1, l2=l2, l3=l3, l4=l4, l6=l6)

    @classmethod
    def from_file(cls, path: str) -> "QueuingProblem":
        with open(path, encoding="ascii") as f:
            return cls.from_lines(f.read().splitlines())


@dataclass
class GameProblem:
    """Two-person zero-sum game file — type 9, L1 = "9000".

    Header: 7 lines only (L1–L7, NO L8 sense line):
         L1 = "9000" (magic), L2 = "5", L3 = #strategies A (inert,
         written like LP's L3), L4 = "1", L5 = title,
         L6 = #strategies Player A (rows), L7 = #strategies
         Player B (cols).
    Data section: m x n payoff fields, row-major (GAME-HDR, run
    46769969829): A1 row first, B1..Bn columns; payoffs are from
    Player A's point of view. The 2x3 probe CONFIRMED rows =
    Player A, cols = Player B (grid B1..B3 x A1..A2, values
    11/12/13 over 21/22/23).
    Total lines = 7 + m*n (13 for 2x3).
    """

    title: str
    payoffs: list[list[float]]  # m rows (A) x n cols (B)
    l1: str = "9000"
    l2: str = DEFAULT_L2
    l4: str = DEFAULT_L4
    l3: str | None = None
    l6: str | None = None
    l7: str | None = None

    @property
    def m(self) -> int:
        return len(self.payoffs)

    @property
    def n(self) -> int:
        return len(self.payoffs[0]) if self.payoffs else 0

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.m == 0 or self.n == 0:
            errors.append("need at least one strategy each side")
        if any(len(r) != self.n for r in self.payoffs):
            errors.append("payoff rows must all have the same length")
        return errors

    def to_lines(self) -> list[str]:
        errors = self.validate()
        if errors:
            raise ValueError("invalid GameProblem: " + "; ".join(errors))
        m, n = self.m, self.n
        lines: list[str] = [
            self.l1,
            self.l2,
            self.l3 if self.l3 is not None else str(m),
            self.l4,
            _q(self.title),
            self.l6 if self.l6 is not None else str(m),
            self.l7 if self.l7 is not None else str(n),
        ]
        for row in self.payoffs:
            lines += [_q(_fmt_num(v)) for v in row]
        return lines

    def to_file(self, path: str) -> str:
        """Write CRLF text file exactly like TORA's own files."""
        with open(path, "w", encoding="ascii", newline="") as f:
            f.write("\r\n".join(self.to_lines()) + "\r\n")
        return path

    @classmethod
    def from_lines(cls, raw_lines: list[str]) -> "GameProblem":
        lines = [ln.rstrip("\r\n") for ln in raw_lines]
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) < 7:
            raise ValueError(f"file too short: {len(lines)} lines")
        l1, l2 = _uq(lines[0]), _uq(lines[1])
        l3 = _uq(lines[2])
        m = int(l3)
        l4 = _uq(lines[3])
        title = _uq(lines[4])
        l6 = _uq(lines[5])
        l7 = _uq(lines[6])
        n = int(l7)
        pos = 7
        payoffs: list[list[float]] = []
        for _ in range(m):
            row = [_num(_uq(lines[pos + j])) for j in range(n)]
            pos += n
            payoffs.append(row)
        if pos != len(lines):
            raise ValueError(
                f"trailing lines: parsed {pos} of {len(lines)} "
                f"(m={m}, n={n})"
            )
        return cls(title=title, payoffs=payoffs,
                   l1=l1, l2=l2, l3=l3, l4=l4, l6=l6, l7=l7)

    @classmethod
    def from_file(cls, path: str) -> "GameProblem":
        with open(path, encoding="ascii") as f:
            return cls.from_lines(f.read().splitlines())


@dataclass
class NetworkProblem:
    """Network problem file — type 7, L1 = 7001 MST / 7002 Shortest
    / 7004 Max Flow (subtype PROVEN both directions).

    Header: 6 lines only (L1–L5 + L6 = #nodes, NO L7/L8):
         L1 = subtype magic, L2 = "5", L3 = #nodes (inert, written
         like LP's L3), L4 = "1", L5 = title, L6 = #nodes.
    Data section: (n+1) x (n+1) fields row-major + ONE extra field
    (NET-HDR, run 46769975224): the matrix fills grid rows 1..n+1
    x cols 0..n -- each row's FIRST field lands in the row-label
    column (consumed, painted over by the N1..Nn labels) and the
    remaining n fields are that row's node-to-node weights. The
    extra field's destination is OPEN (it was "77.00" in the probe
    and did not appear in any visible cell or Edit); the writer
    sends it last with a caller-chosen value (default "0").
    The caller supplies the n x n adjacency matrix; the writer
    emits the extra row (all zeros) + one label-column field
    ("0") per node row + the matrix rows.
    Total lines = 6 + (n+1)*(n+1) + 1 (32 for n=4).
    """

    title: str
    subtype: str  # "mst" | "shortest" | "flow"
    weights: list[list[float]]  # n x n adjacency matrix
    extra: str = "0"
    l1: str | None = None
    l2: str = DEFAULT_L2
    l4: str = DEFAULT_L4
    l3: str | None = None
    l6: str | None = None

    SUBTYPE_L1 = {"mst": "7001", "shortest": "7002", "flow": "7004"}

    @property
    def n(self) -> int:
        return len(self.weights)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.subtype not in self.SUBTYPE_L1:
            errors.append(f"unknown subtype: {self.subtype!r}")
        if self.n == 0:
            errors.append("need at least one node")
        if any(len(r) != self.n for r in self.weights):
            errors.append("weight rows must all have length n")
        return errors

    def _l1(self) -> str:
        return self.l1 if self.l1 is not None else self.SUBTYPE_L1[self.subtype]

    def to_lines(self) -> list[str]:
        errors = self.validate()
        if errors:
            raise ValueError("invalid NetworkProblem: " + "; ".join(errors))
        n = self.n
        lines: list[str] = [
            self._l1(),
            self.l2,
            self.l3 if self.l3 is not None else str(n),
            self.l4,
            _q(self.title),
            self.l6 if self.l6 is not None else str(n),
        ]
        # Extra row (grid row 1, unlabeled): label-col field + n zeros.
        lines += [_q("0")] + [_q("0.00")] * n
        for i in range(n):
            lines += [_q("0")]
            lines += [_q(_fmt_num(v)) for v in self.weights[i]]
        lines.append(_q(self.extra))
        return lines

    def to_file(self, path: str) -> str:
        """Write CRLF text file exactly like TORA's own files."""
        with open(path, "w", encoding="ascii", newline="") as f:
            f.write("\r\n".join(self.to_lines()) + "\r\n")
        return path

    @classmethod
    def from_lines(cls, raw_lines: list[str]) -> "NetworkProblem":
        lines = [ln.rstrip("\r\n") for ln in raw_lines]
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) < 6:
            raise ValueError(f"file too short: {len(lines)} lines")
        l1, l2 = _uq(lines[0]), _uq(lines[1])
        l3 = _uq(lines[2])
        n = int(l3)
        l4 = _uq(lines[3])
        title = _uq(lines[4])
        l6 = _uq(lines[5])
        pos = 6
        # Skip the extra row (n+1 fields).
        pos += n + 1
        weights: list[list[float]] = []
        for _ in range(n):
            pos += 1  # label-column field
            weights.append([_num(_uq(lines[pos + j])) for j in range(n)])
            pos += n
        extra = _uq(lines[pos]) if pos < len(lines) else "0"
        pos += 1
        if pos != len(lines):
            raise ValueError(
                f"trailing lines: parsed {pos} of {len(lines)} (n={n})"
            )
        subtype = {v: k for k, v in cls.SUBTYPE_L1.items()}.get(l1, "mst")
        return cls(title=title, subtype=subtype, weights=weights,
                   extra=extra, l1=l1, l2=l2, l3=l3, l4=l4, l6=l6)

    @classmethod
    def from_file(cls, path: str) -> "NetworkProblem":
        with open(path, encoding="ascii") as f:
            return cls.from_lines(f.read().splitlines())




@dataclass
class TransportProblem:
    """Transportation problem file — type 4, L1 = "4000".

    Header: 7 lines only (L1–L7, NO L8 sense line):
         L1 = "4000" (magic, type*1000), L2 = "5", L3 = #sources
         (inert, written like LP's L3), L4 = "1", L5 = title,
         L6 = #sources, L7 = #destinations.
    Data section: (nsources+2) rows x (ndests+2) fields, row-major
    into the grid's data area (TRANS-FULL2, run 46693098806;
    solved end-to-end by TRANS-SOLVE2, run 46695005779, optimum
    cost 60 at x=(10,0,5,15) for costs [[1,5],[4,2]], supply
    [10,20], demand [15,15]):
         row 1: "" + dest names + ""        (destination names row)
         rows 2..nsources+1: one per source:
                source name + costs + supply
         row nsources+2: "" + demands + total supply (= total demand)
    Total lines = 7 + (nsources+2)*(ndests+2) (23 for 2x2).
    Only BALANCED problems are supported (supply total must equal
    demand total — TORA adds a dummy row/col for unbalanced ones,
    which this writer does not emit yet).
    """

    title: str
    source_names: list[str]
    dest_names: list[str]
    costs: list[list[float]]  # nsources x ndests
    supply: list[float]  # nsources
    demand: list[float]  # ndests
    l1: str = "4000"
    l2: str = DEFAULT_L2
    l4: str = DEFAULT_L4
    l3: str | None = None
    l6: str | None = None
    l7: str | None = None

    @property
    def nsources(self) -> int:
        return len(self.source_names)

    @property
    def ndests(self) -> int:
        return len(self.dest_names)

    def validate(self) -> list[str]:
        errors: list[str] = []
        m, n = self.nsources, self.ndests
        if m == 0 or n == 0:
            errors.append("need at least one source and one destination")
        if len(self.costs) != m or any(len(r) != n for r in self.costs):
            errors.append(f"costs must be {m}x{n}")
        if len(self.supply) != m:
            errors.append(f"supply must have {m} entries")
        if len(self.demand) != n:
            errors.append(f"demand must have {n} entries")
        if any(v < 0 for row in self.costs for v in row):
            errors.append("costs must be >= 0")
        if any(v < 0 for v in self.supply + self.demand):
            errors.append("supply/demand must be >= 0")
        if abs(sum(self.supply) - sum(self.demand)) > 1e-9:
            errors.append(
                f"unbalanced: supply total {sum(self.supply)} != "
                f"demand total {sum(self.demand)} (dummy row/col not "
                f"supported yet)")
        return errors

    def to_lines(self) -> list[str]:
        errors = self.validate()
        if errors:
            raise ValueError("invalid TransportProblem: " + "; ".join(errors))
        m, n = self.nsources, self.ndests
        lines: list[str] = [
            self.l1,
            self.l2,
            self.l3 if self.l3 is not None else str(m),
            self.l4,
            _q(self.title),
            self.l6 if self.l6 is not None else str(m),
            self.l7 if self.l7 is not None else str(n),
        ]
        lines += [_q("")] + [_q(v) for v in self.dest_names] + [_q("")]
        for i in range(m):
            lines += [_q(self.source_names[i])]
            lines += [_q(_fmt_num(v)) for v in self.costs[i]]
            lines += [_q(_fmt_num(self.supply[i]))]
        lines += [_q("")]
        lines += [_q(_fmt_num(v)) for v in self.demand]
        lines += [_q(_fmt_num(sum(self.supply)))]
        return lines

    def to_file(self, path: str) -> str:
        """Write CRLF text file exactly like TORA's own files."""
        with open(path, "w", encoding="ascii", newline="") as f:
            f.write("\r\n".join(self.to_lines()) + "\r\n")
        return path

    @classmethod
    def from_lines(cls, raw_lines: list[str]) -> "TransportProblem":
        lines = [ln.rstrip("\r\n") for ln in raw_lines]
        while lines and lines[-1] == "":
            lines.pop()
        if len(lines) < 7:
            raise ValueError(f"file too short: {len(lines)} lines")
        l1, l2 = _uq(lines[0]), _uq(lines[1])
        l3 = _uq(lines[2])
        nsources = int(l3)
        l4 = _uq(lines[3])
        title = _uq(lines[4])
        l6 = _uq(lines[5])
        l7 = _uq(lines[6])
        ndests = int(l7)
        pos = 7

        def take(k: int) -> list[str]:
            nonlocal pos
            chunk = [_uq(lines[pos + i]) for i in range(k)]
            pos += k
            return chunk

        row1 = take(ndests + 2)
        dest_names = row1[1:-1]
        source_names: list[str] = []
        costs: list[list[float]] = []
        supply: list[float] = []
        for _ in range(nsources):
            chunk = take(ndests + 2)
            source_names.append(chunk[0])
            costs.append([_num(v) for v in chunk[1:-1]])
            supply.append(_num(chunk[-1]))
        last = take(ndests + 2)
        demand = [_num(v) for v in last[1:-1]]
        if pos != len(lines):
            raise ValueError(
                f"trailing lines: parsed {pos} of {len(lines)} "
                f"(sources={nsources}, dests={ndests})"
            )
        return cls(
            title=title, source_names=source_names, dest_names=dest_names,
            costs=costs, supply=supply, demand=demand,
            l1=l1, l2=l2, l3=l3, l4=l4, l6=l6, l7=l7,
        )

    @classmethod
    def from_file(cls, path: str) -> "TransportProblem":
        with open(path, encoding="ascii") as f:
            return cls.from_lines(f.read().splitlines())


def load_template() -> LPProblem:
    """Load the shipped Reddy Mikks test.txt as the format template."""
    here = os.path.dirname(os.path.abspath(__file__))
    template = os.path.join(here, "test-template.txt")
    return LPProblem.from_file(template)
