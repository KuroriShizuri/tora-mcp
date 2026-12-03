#!/usr/bin/env python3
"""Tests for the Opus #13 S1 echo-check follow-on: a minimization
print must pass _check_input_echo even though TORA's print
garbles the minus of a negative objective coefficient.

Live proof (fork run 47098549182, rundir gh-proof-run/min-ip-v6r8):
the min print reads "e5.00" for -5.00 -- the sense word
"Minimize" garbles over the objective row and displaces the
minus -- so the strict signed multiset match can never pass
for a minimization print with a negative first objective
coefficient. The fix (tora_silent._check_input_echo) retries, Minimize-only,
accepting the objective EITHER uniformly negated OR with only the
FIRST coefficient's minus lost (the sense word overlaps the
objective row — live prints read "e5.00" for -5.00 while -4.00
stays intact); constraints / RHS / bounds still exact, against
the ORIGINAL DATA part only (cut before the B&B TREE -- the
tree's optimum variables "x1 = 3" would otherwise pollute the
pool and let a wrong objective pass). A per-coefficient absolute
match is NOT used (Opus #14 B1): it would also accept a
mixed-sign objective with one flipped coefficient.

Pinned here on the REAL live prints (like test_gate_v6_record):
- both min prints pass against the min problem, with the
  sign-relaxed evidence string;
- the max v6r7 print still passes STRICT (no relaxation);
- a min print against the max problem still raises (title);
- a min print against a wrong min problem (objective -5,-3,
  same title) still raises -- the Minimize retry must NOT let a
  wrong objective through.
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_silent as ts  # noqa: E402
from probe_min_ip import ip_opus8_min  # noqa: E402
from probe_p0_cases import ip_opus8  # noqa: E402
from tora_problem import IPProblem, LPConstraint  # noqa: E402

RUN = os.path.join(HERE, "..", "gh-proof-run", "min-ip-v6r8",
                   "experiments", "experiments", "min-ip")
MAX_RUN = os.path.join(HERE, "..", "gh-proof-run", "p0-case8-v6r7",
                       "experiments", "experiments", "p0-case8")


def _read(tag, run=RUN):
    # Live prints live in the private proof workspace
    # (gh-proof-run/ rundirs). In a clean public clone they are
    # absent: skip (with reason) instead of failing -- the same
    # pattern the suite already uses for venv-missing /
    # Windows-only tests. Still runs where the fixtures exist.
    path = os.path.join(run, f"{tag}-print.txt")
    if not os.path.isfile(path):
        # Constant reason (no path): s3_make_patch.py matches skips
        # on (file, reason) pairs.
        raise unittest.SkipTest(
            "fixture absent (gh-proof-run/ live prints, "
            "private workspace only)")
    with open(path, encoding="cp1252", errors="replace") as f:
        return f.read()


def _write(problem, d, name):
    path = os.path.join(d, name)
    problem.to_file(path)
    return path


class TestMinIpEcho(unittest.TestCase):
    def test_min_prints_pass_sign_relaxed(self):
        with tempfile.TemporaryDirectory() as d:
            path = _write(ip_opus8_min(), d, "min.txt")
            for tag in ("c8-min-x1-first", "c8-min-x2-first"):
                ev = ts._check_input_echo(_read(tag), "ip", path)
                self.assertEqual(ev["title"], "matched 'IP B&B min'")
                self.assertIn("minus-lost", ev["numeric"])
                self.assertIn("constraints / RHS / bounds exact",
                              ev["numeric"])

    def test_max_print_still_passes_strict(self):
        with tempfile.TemporaryDirectory() as d:
            path = _write(ip_opus8(), d, "max.txt")
            ev = ts._check_input_echo(
                _read("c8-x1-first", MAX_RUN), "ip", path)
            self.assertEqual(ev["numeric"],
                             "ORIGINAL DATA multiset matched "
                             "(10 values)")
            self.assertNotIn("absolute value", ev["numeric"])

    def test_min_print_vs_max_problem_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = _write(ip_opus8(), d, "max.txt")
            with self.assertRaisesRegex(ValueError, "Title"):
                ts._check_input_echo(
                    _read("c8-min-x1-first"), "ip", path)

    def test_min_print_vs_wrong_min_problem_raises(self):
        # Same title, same constraints, objective -5,-3 instead
        # of -5,-4: the abs retry must NOT let it through --
        # there is no 3.00 in ORIGINAL DATA (the tree's "x1 = 3"
        # is cut off from the retry pool).
        wrong = IPProblem(
            title="IP B&B min", sense="Minimize",
            var_names=["x1", "x2"], objective=[-5.0, -3.0],
            constraints=[LPConstraint([1.0, 1.0], "<=", 5.0),
                         LPConstraint([10.0, 6.0], "<=", 45.0)],
            integer_flags=["y", "y"])
        with tempfile.TemporaryDirectory() as d:
            path = _write(wrong, d, "wrong.txt")
            with self.assertRaisesRegex(ValueError,
                                        "input-echo mismatch"):
                ts._check_input_echo(
                    _read("c8-min-x1-first"), "ip", path)


class TestMinRetryMatcher(unittest.TestCase):
    """Unit tests for the Minimize-only retry matcher itself
    (Opus #14 B1). The matcher returns the branch name or None;
    the sense gate lives in _check_input_echo, not here."""

    BASE = [1.0, 1.0, 5.0, 10.0, 6.0, 45.0, 0.0, 0.0]

    def test_uniform_negation_accepted(self):
        pool = [5.0, 4.0] + self.BASE
        expected = [-5.0, -4.0] + self.BASE
        self.assertEqual(
            ts._numbers_multiset_contains_min_retry(pool, expected, 2),
            "uniform-negation")

    def test_first_minus_lost_accepted(self):
        # Live min print pool: [5.0, -4.0, ...] vs [-5.0, -4.0,
        # ...] — only the first coefficient's minus is gone.
        pool = [5.0, -4.0] + self.BASE
        expected = [-5.0, -4.0] + self.BASE
        self.assertEqual(
            ts._numbers_multiset_contains_min_retry(pool, expected, 2),
            "first-minus-lost")

    def test_mixed_sign_one_flip_rejected(self):
        # B1 (a) at matcher level: [3,-2] vs print [3,2] — the
        # flipped coefficient is the second, so neither branch
        # accepts it.
        pool = [3.0, 2.0] + self.BASE
        expected = [3.0, -2.0] + self.BASE
        self.assertIsNone(
            ts._numbers_multiset_contains_min_retry(pool, expected, 2))

    def test_first_coeff_minus_gained_rejected(self):
        # [3,-2] vs print [-3,-2]: a minus GAINED on the first
        # coefficient is not the garbling (which only LOSES one).
        pool = [-3.0, -2.0] + self.BASE
        expected = [3.0, -2.0] + self.BASE
        self.assertIsNone(
            ts._numbers_multiset_contains_min_retry(pool, expected, 2))

    def test_wrong_magnitude_rejected(self):
        # A wrong objective magnitude fails even by retry.
        pool = [5.0, -4.0] + self.BASE
        self.assertIsNone(
            ts._numbers_multiset_contains_min_retry(
                pool, [-5.0, -3.0] + self.BASE, 2))

    def test_wrong_constraint_sign_rejected(self):
        # A wrong constraint sign fails: constraints stay exact.
        pool = [5.0, -4.0, -1.0, 1.0, 5.0, 10.0, 6.0, 45.0,
                0.0, 0.0]
        expected = [-5.0, -4.0] + self.BASE
        self.assertIsNone(
            ts._numbers_multiset_contains_min_retry(pool, expected, 2))


class TestMinRetryB1(unittest.TestCase):
    """Opus #14 B1 at the _check_input_echo level, on synthetic
    ORIGINAL DATA prints: (a) mixed-sign objective with one
    flipped coefficient must FAIL; (b) Maximize with uniformly
    negated objective must FAIL (retry is Minimize-only);
    (c) Minimize with uniformly negated objective must PASS."""

    def _problem(self, title, sense, objective):
        return IPProblem(
            title=title, sense=sense,
            var_names=["x1", "x2"], objective=objective,
            constraints=[LPConstraint([1.0, 1.0], "<=", 5.0),
                         LPConstraint([10.0, 6.0], "<=", 45.0)],
            integer_flags=["y", "y"])

    def _print(self, title, obj_row):
        # Synthetic ORIGINAL DATA print: title + objective row +
        # the same constraints / bounds as _problem above. Titles
        # carry no digits, so the title line adds no numbers to
        # the whole-print pool.
        return (
            f"Title: {title}\n\nORIGINAL DATA\n\n"
            "INTEGER PROGRAM -- ORIGINAL DATA\n\n"
            "x1 x2\n"
            f"{obj_row[0]:.2f} {obj_row[1]:.2f}\n"
            "Subject to\n"
            "( 1)   1.00    1.00      <=    5.00\n"
            "( 2)   10.00    6.00      <=   45.00\n"
            "Lower Bounds\n"
            "0.00 0.00\n")

    def test_b1_a_mixed_sign_second_flip_fails(self):
        p = self._problem("Min-A", "Minimize", [3.0, -2.0])
        raw = self._print("Min-A", [3.0, 2.0])
        with tempfile.TemporaryDirectory() as d:
            path = _write(p, d, "a.txt")
            with self.assertRaisesRegex(ValueError,
                                        "input-echo mismatch"):
                ts._check_input_echo(raw, "ip", path)

    def test_b1_a_first_coeff_minus_gained_fails(self):
        p = self._problem("Min-A-first", "Minimize", [3.0, -2.0])
        raw = self._print("Min-A-first", [-3.0, -2.0])
        with tempfile.TemporaryDirectory() as d:
            path = _write(p, d, "a2.txt")
            with self.assertRaisesRegex(ValueError,
                                        "input-echo mismatch"):
                ts._check_input_echo(raw, "ip", path)

    def test_b1_b_maximize_uniform_negation_fails(self):
        p = self._problem("Max-B", "Maximize", [3.0, -2.0])
        raw = self._print("Max-B", [-3.0, 2.0])
        with tempfile.TemporaryDirectory() as d:
            path = _write(p, d, "b.txt")
            with self.assertRaisesRegex(ValueError,
                                        "input-echo mismatch"):
                ts._check_input_echo(raw, "ip", path)

    def test_b1_c_minimize_uniform_negation_passes(self):
        p = self._problem("Min-C", "Minimize", [-5.0, -4.0])
        raw = self._print("Min-C", [5.0, 4.0])
        with tempfile.TemporaryDirectory() as d:
            path = _write(p, d, "c.txt")
            ev = ts._check_input_echo(raw, "ip", path)
            self.assertIn("uniform negation", ev["numeric"])
            self.assertIn("constraints / RHS / bounds exact",
                          ev["numeric"])


if __name__ == "__main__":
    unittest.main()
