#!/usr/bin/env python3
"""Linux-runnable regression tests for probe_p3_diag.py (round 3).

The solve-popup section died at dialog-commit on runs 46951641249
and 46953069067 because it passed RELATIVE problem paths to the
driver: the Open dialog resolves them against TORA's cwd
(C:\\tora-test), the file does not exist there, Open is disabled
(UIA 0x80040200 ELEMENTNOTENABLED) and all four commit mechanisms
fail — while stage1's full solves (abspath problem paths) reached
solve-problem. These tests assert every path the section builds is
absolute, and that the section uses the helper.

unittest style (like the other bridge tests): run with
`python bridge/test_probe_p3_diag.py` or pytest.
"""
import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import probe_p3_diag as p3  # noqa: E402


class TestSolvePopupPaths(unittest.TestCase):
    def test_absolute_from_relative_workdir(self):
        paths = p3._solve_popup_paths(
            os.path.join("bridge", "experiments", "p3-diag", "work"))
        self.assertTrue(os.path.isabs(paths["workdir"]), paths)
        for k, v in paths.items():
            self.assertTrue(os.path.isabs(v), (k, v))
            self.assertTrue(v.startswith(paths["workdir"]), (k, v))

    def test_absolute_from_absolute_workdir(self):
        # Build the input via abspath: os.path.join(os.sep, ...)
        # is drive-relative on Windows (abspath then prepends the
        # current drive, so equality would fail for the wrong
        # reason — the helper is correct to normalize it).
        wd = os.path.abspath(os.path.join("tmp", "p3"))
        self.assertTrue(os.path.isabs(wd))
        paths = p3._solve_popup_paths(wd)
        self.assertEqual(paths["workdir"], wd)
        self.assertTrue(paths["lp"].endswith("p3-solve-lp.txt"))
        self.assertTrue(paths["mst"].endswith("p3-solve-mst.txt"))
        self.assertTrue(paths["queue"].endswith("p3-solve-queue.txt"))
        self.assertTrue(paths["default"].endswith("p3-solve-default"))

    def test_stage2_solve_popup_uses_helper(self):
        src = inspect.getsource(p3.stage2_solve_popup)
        self.assertIn("_solve_popup_paths(workdir)", src)
        self.assertIn('workdir = paths["workdir"]', src)

    def test_stage1_solve_workdir_absolute(self):
        # Run 46957585558: stage1 solves 1-2 died at the print
        # step (Add-PrinterPort FAIL) because the per-solve
        # workdir was relative — the printer port name is the
        # txt path verbatim.
        wd = p3._stage1_solve_workdir(
            os.path.join("bridge", "experiments", "p3-diag", "work"), 1)
        self.assertTrue(os.path.isabs(wd), wd)
        self.assertTrue(wd.endswith("p3-diag-solve1"), wd)


if __name__ == "__main__":
    unittest.main()
