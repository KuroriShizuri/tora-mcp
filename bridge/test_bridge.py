#!/usr/bin/env python3
"""Bridge test suite (stdlib unittest — no pytest on this VM).

Run:  python3 -m unittest test_bridge -v
Covers what CAN be verified on Linux (no Windows, no TORA here):
  - LP file format: parse test.txt, round-trip byte-identical, fresh
    build, validation errors.
  - CLI: --help, status, write-lp (byte-identical output), invalid
    input handling, solve-lp honest refusal on Linux.
  - MCP server (stdio, via the real MCP SDK client): initialize,
    tools/list (4 tools), tora_status, write_lp_file (bytes match
    the template), solve_linear_programming honest refusal on Linux,
    and no stray stdout corrupting the JSON-RPC stream.
  - Driver platform guard: GUI methods raise ToraWindowsOnlyError.

NOT covered here (needs Windows + real TORA): launching TORA.exe,
GUI driving, and clicking Write to Printer. Print-file parsing is
covered below against the real probe-2c printout, with pass
criteria x1=3, x2=1.5, z=21.
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import (ToraDriver, ToraWindowsOnlyError,  # noqa: E402
                         parse_print_output, validate_solution)
from probe_format_variants import CHANGES, VARIANTS  # noqa: E402
from probe_format_variants import render_manifest, verdict_for  # noqa: E402
from probe_infeasible_screen import render_manifest as \
    render_infeasible_manifest  # noqa: E402
from probe_infeasible_screen import screen_summary  # noqa: E402
from probe_lp_general import build_cases, check_case  # noqa: E402
from probe_ip_solve import check_case as check_case_ip  # noqa: E402
from probe_transport_grid import MODULE as TRANSPORT_MODULE  # noqa: E402
from probe_transport_grid import build_transport_file, grid_dims  # noqa: E402
from tora_problem import LPConstraint, LPProblem  # noqa: E402

TEMPLATE = os.path.join(HERE, "test-template.txt")
VENV_PY = os.path.join(HERE, "..", "venv", "bin", "python")
SERVER = os.path.join(HERE, "tora_mcp_server.py")
CLI = os.path.join(HERE, "tora_cli.py")

REDDY = {
    "title": "Reddy Mikks", "sense": "Maximize",
    "variables": ["Exterior", "Interior"],
    "objective": [5.0, 4.0],
    "constraints": [
        {"coeffs": [6.0, 4.0], "sense": "<=", "rhs": 24.0},
        {"coeffs": [1.0, 2.0], "sense": "<=", "rhs": 6.0},
        {"coeffs": [-1.0, 1.0], "sense": "<=", "rhs": 1.0},
        {"coeffs": [0.0, 1.0], "sense": "<=", "rhs": 2.0},
    ],
}


def _lp(**over):
    kw = dict(REDDY)
    kw.update(over)
    return LPProblem(
        title=kw["title"], sense=kw["sense"], var_names=kw["variables"],
        objective=kw["objective"],
        constraints=[LPConstraint(c["coeffs"], c["sense"], c["rhs"])
                     for c in kw["constraints"]])


class TestProblemFormat(unittest.TestCase):
    def test_parse_template_fields(self):
        p = LPProblem.from_file(TEMPLATE)
        self.assertEqual(p.title, "Reddy Mikks")
        self.assertEqual(p.sense, "Maximize")
        self.assertEqual(p.var_names, ["Exterior", "Interior"])
        self.assertEqual(p.objective, [5.0, 4.0])
        self.assertEqual(len(p.constraints), 4)
        self.assertEqual(p.constraints[0].coeffs, [6.0, 4.0])
        self.assertEqual(p.constraints[0].sense, "<=")
        self.assertEqual(p.constraints[0].rhs, 24.0)
        self.assertEqual(p.lower_bounds, [0.0, 0.0])
        self.assertEqual(p.upper_bounds, ["infinity", "infinity"])
        self.assertEqual(p.integer_flags, ["n", "n"])
        self.assertEqual((p.l1, p.l2, p.l4, p.l6), ("3000", "5", "1", "2"))

    def test_roundtrip_byte_identical(self):
        with open(TEMPLATE, "rb") as f:
            original = f.read()
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "rt.txt")
            LPProblem.from_file(TEMPLATE).to_file(out)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), original)

    def test_fresh_build_line_count_and_reparse(self):
        p = LPProblem(title="T", sense="Minimize", var_names=["x1", "x2", "x3"],
                      objective=[1.0, 2.0, 3.0],
                      constraints=[LPConstraint([1, 1, 1], "<=", 10.0),
                                   LPConstraint([2, 0, 1], ">=", 4.0)])
        lines = p.to_lines()
        # Grid model (FASE-3-INTEGER §5.5): 8 + (ncons+5)*(nvars+2)
        # = 8 + 7*5 = 43 — NOT the old 8 + 10*nvars + ncons*(nvars+2).
        self.assertEqual(len(lines), 8 + (2 + 5) * (3 + 2))
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "fresh.txt")
            p.to_file(out)
            back = LPProblem.from_file(out)
        self.assertEqual(back.title, "T")
        self.assertEqual(back.constraints[1].sense, ">=")
        self.assertEqual((back.l1, back.l2, back.l4, back.l6),
                         ("3000", "5", "1", "3"))

    def test_validation_rejects_bad_sense(self):
        with self.assertRaises(ValueError):
            _lp(sense="Maximise").to_lines()

    def test_validation_rejects_bad_constraint_sense(self):
        bad = dict(REDDY)
        bad["constraints"] = [{"coeffs": [1, 1], "sense": "!=", "rhs": 1}]
        with self.assertRaises(ValueError):
            _lp(**bad).to_lines()


class TestCli(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, CLI, *args],
                              capture_output=True, text=True, timeout=60)

    def test_help(self):
        r = self._run("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("write-lp", r.stdout)
        self.assertIn("solve-lp", r.stdout)

    def test_status_json(self):
        r = self._run("status", "--json")
        self.assertEqual(r.returncode, 0)
        obj = json.loads(r.stdout)
        self.assertEqual(obj["platform"], "linux")
        self.assertFalse(obj["windows"])
        self.assertEqual(obj["driver"], "unavailable_here")

    def test_modules(self):
        r = self._run("modules")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Linear Programming: ready", r.stdout)
        # Data sections proven by black box + solved end-to-end:
        # Transport by TRANS-SOLVE2 (optimum 60), IP by IP-OUTPUT2
        # (OPTIMAL SOLUTION z=20 at (4,0)).
        self.assertIn("Transportation model: ready", r.stdout)
        self.assertIn("Integer programming: ready", r.stdout)
        # Game by GAME-SOLVE4 (LP-based, value 2.00, saddle (A1,B1));
        # Network MST by NET-SOLVE4 (length 6.00, edges 1-2/2-3/1-4).
        self.assertIn("Network models: ready", r.stdout)
        self.assertIn("Two-person zero-sum game: ready", r.stdout)
        # Queuing by QUEUE-SOLVE14 (infinity limits -> true M/M/1,
        # Ls 2.00, validated in-run by the birth-death recompute).
        self.assertIn("Queuing analysis: ready", r.stdout)

    def test_write_lp_byte_identical(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "problem.txt")
            r = self._run("write-lp", "--title", "Reddy Mikks",
                          "--sense", "Maximize", "--vars", "Exterior,Interior",
                          "--objective", "5,4",
                          "--constraints",
                          "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2",
                          "--out", out, "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            obj = json.loads(r.stdout)  # stdout must be pure JSON
            self.assertEqual(obj["status"], "ok")
            with open(out, "rb") as f, open(TEMPLATE, "rb") as g:
                self.assertEqual(f.read(), g.read())

    def test_write_lp_rejects_bad_sense(self):
        r = self._run("write-lp", "--title", "T", "--sense", "Maximise",
                      "--vars", "x", "--objective", "1",
                      "--constraints", "1,<=,1", "--out", "/tmp/x.txt")
        self.assertNotEqual(r.returncode, 0)

    def test_solve_lp_refuses_honestly_on_linux(self):
        r = self._run("solve-lp", "--file", TEMPLATE, "--json")
        self.assertNotEqual(r.returncode, 0)
        obj = json.loads(r.stdout)
        self.assertEqual(obj["status"], "unsupported_platform")
        self.assertIn("problem_file", obj)

    def test_solve_lp_visible_flag_refuses_honestly_on_linux(self):
        r = self._run("solve-lp", "--file", TEMPLATE, "--json", "--visible")
        self.assertNotEqual(r.returncode, 0)
        obj = json.loads(r.stdout)
        self.assertEqual(obj["status"], "unsupported_platform")
        self.assertIn("problem_file", obj)

    def test_solve_help_mentions_silent_flags(self):
        r = self._run("solve-lp", "--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--visible", r.stdout)
        self.assertIn("--strategy", r.stdout)
        self.assertIn("--menu-mech", r.stdout)
        self.assertIn("default is silent", r.stdout)


class TestDriverGuard(unittest.TestCase):
    def test_solve_raises_on_linux(self):
        d = ToraDriver(workdir=tempfile.mkdtemp())
        with self.assertRaises(ToraWindowsOnlyError):
            d.solve_lp_file(TEMPLATE)

    def test_write_problem_works_on_linux(self):
        with tempfile.TemporaryDirectory() as d:
            drv = ToraDriver(workdir=d)
            path = drv.write_problem(_lp(), "p.txt")
            with open(path, "rb") as f, open(TEMPLATE, "rb") as g:
                self.assertEqual(f.read(), g.read())


@unittest.skipUnless(os.path.isfile(VENV_PY), "venv python with mcp SDK missing")
class TestMcpServer(unittest.TestCase):
    def test_stdio_handshake_and_tools(self):
        sys.path.insert(0, os.path.join(HERE, "..", "venv", "lib",
                                        "python3.12", "site-packages"))
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def run():
            params = StdioServerParameters(
                command=os.path.abspath(VENV_PY),
                args=[os.path.abspath(SERVER)],
                env=dict(os.environ),
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    names = sorted(t.name for t in tools.tools)
                    self.assertEqual(names, ["list_modules",
                                             "solve_game",
                                             "solve_integer_programming",
                                             "solve_linear_programming",
                                             "solve_network",
                                             "solve_queuing",
                                             "solve_transportation",
                                             "tora_status", "write_lp_file"])
                    st = await session.call_tool("tora_status", {})
                    self.assertFalse(st.is_error)
                    status = json.loads(st.content[0].text)
                    self.assertEqual(status["platform"], "linux")
                    self.assertEqual(status["driver"], "unavailable_here")
                    with tempfile.TemporaryDirectory() as d:
                        env = dict(os.environ, TORA_WORKDIR=d)
                        params2 = StdioServerParameters(
                            command=os.path.abspath(VENV_PY),
                            args=[os.path.abspath(SERVER)], env=env)
                        async with stdio_client(params2) as (r2, w2):
                            async with ClientSession(r2, w2) as s2:
                                await s2.initialize()
                                args = dict(REDDY, filename="mcp-check.txt")
                                res = await s2.call_tool("write_lp_file", args)
                                self.assertFalse(res.is_error)
                                payload = json.loads(res.content[0].text)
                                self.assertEqual(payload["status"], "ok")
                                with open(payload["problem_file"], "rb") as f, \
                                        open(TEMPLATE, "rb") as g:
                                    self.assertEqual(f.read(), g.read())
                                res = await s2.call_tool(
                                    "solve_linear_programming", dict(REDDY))
                                self.assertFalse(res.is_error)
                                payload = json.loads(res.content[0].text)
                                self.assertEqual(payload["status"],
                                                 "unsupported_platform")
                                self.assertIn("problem_file", payload)
            return True

        self.assertTrue(asyncio.run(run()))


@unittest.skipUnless(os.path.isfile(VENV_PY), "venv python with mcp SDK missing")
class TestMcpSilentSwitch(unittest.TestCase):
    """Silent is the default solve path (E3+P2); visible is opt-in.

    Linux-safe: the platform check fires before any dispatch, so
    both modes refuse honestly here. Windows proof is the GH MCP
    e2e run (silent default) + one visible-mode call.
    """

    def test_solve_tools_have_silent_default_true(self):
        sys.path.insert(0, os.path.join(HERE, "..", "venv", "lib",
                                        "python3.12", "site-packages"))
        import inspect
        import tora_mcp_server as m
        for name in ("solve_linear_programming",
                     "solve_integer_programming", "solve_transportation",
                     "solve_game", "solve_network", "solve_queuing"):
            sig = inspect.signature(getattr(m, name))
            self.assertIn("silent", sig.parameters, name)
            self.assertIs(sig.parameters["silent"].default, True, name)

    def test_solve_lp_refuses_honestly_both_modes(self):
        sys.path.insert(0, os.path.join(HERE, "..", "venv", "lib",
                                        "python3.12", "site-packages"))
        import tora_mcp_server as m
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("TORA_WORKDIR")
            os.environ["TORA_WORKDIR"] = d
            try:
                for silent in (True, False):
                    res = m.solve_linear_programming(silent=silent, **REDDY)
                    self.assertEqual(res["status"], "unsupported_platform")
                    self.assertIn("problem_file", res)
            finally:
                if old is None:
                    del os.environ["TORA_WORKDIR"]
                else:
                    os.environ["TORA_WORKDIR"] = old

    def test_tora_status_reports_silent_default(self):
        sys.path.insert(0, os.path.join(HERE, "..", "venv", "lib",
                                        "python3.12", "site-packages"))
        import tora_mcp_server as m
        st = m.tora_status()
        self.assertEqual(st["default_solve"], "silent")
        self.assertEqual(st["silent_strategy"], "e3")
        self.assertEqual(st["silent_menu_mech"], "p2")


class TestToraStatusOcx(unittest.TestCase):
    """tora_status() reports the VB6 controls like `tora_cli.py status`.

    The OCX registry check, tora.exe lookup, platform and pywinauto are
    all patched, so these run the same on any platform and never touch
    the real registry or TORA.
    """

    def _status(self, *, missing, windows=True, tora="C:\\tora\\tora.exe",
                pywinauto=True):
        try:
            import tora_mcp_server as m
        except ImportError as e:  # mcp SDK not installed in this env
            self.skipTest(f"mcp server not importable: {e}")
        from unittest import mock
        mods = {"pywinauto": mock.MagicMock()} if pywinauto else {
            "pywinauto": None}
        with mock.patch.object(m, "_missing_ocx", return_value=missing), \
                mock.patch.object(m, "find_tora", return_value=tora), \
                mock.patch.object(m, "is_windows", return_value=windows), \
                mock.patch.dict(sys.modules, mods):
            return m.tora_status(), m

    def test_all_controls_registered_is_ready(self):
        st, _m = self._status(missing=[])
        self.assertIs(st["ocx_registered"], True)
        self.assertEqual(st["driver"], "ready")
        self.assertNotIn("missing_ocx", st)
        self.assertNotIn("next", st)

    def test_missing_control_needs_setup(self):
        st, m = self._status(missing=["COMDLG32.OCX", "MSFLXGRD.OCX"])
        self.assertIs(st["ocx_registered"], False)
        self.assertEqual(st["driver"], "needs_setup")
        self.assertEqual(st["missing_ocx"], ["COMDLG32.OCX", "MSFLXGRD.OCX"])
        self.assertIn("regsvr32", st["next"])
        self.assertIn("COMDLG32.OCX", st["next"])
        # Same text as `tora_cli.py status` (one shared helper).
        import tora_cli
        self.assertEqual(st["next"], tora_cli.ocx_setup_hint(
            ["COMDLG32.OCX", "MSFLXGRD.OCX"]))

    def test_not_windows_stays_unavailable(self):
        st, _m = self._status(missing=[], windows=False)
        self.assertEqual(st["driver"], "unavailable_here")

    def test_tora_not_found_stays_unavailable(self):
        st, _m = self._status(missing=[], tora=None)
        self.assertEqual(st["driver"], "unavailable_here")
        self.assertFalse(st["tora_found"])

    def test_pywinauto_missing_stays_unavailable(self):
        st, _m = self._status(missing=[], pywinauto=False)
        self.assertEqual(st["driver"], "unavailable_here")
        self.assertFalse(st["pywinauto_installed"])


PRINT_FIXTURE = os.path.join(HERE, "test-fixtures",
                             "tora-print-reddy-mikks.txt")


def _read_print_fixture() -> str:
    """The real print file TORA wrote in probe-2c (run 46676045467):
    cp1252 bytes, read the same way the driver reads them."""
    with open(PRINT_FIXTURE, "rb") as f:
        return f.read().decode("cp1252", errors="replace")


class TestPrintOutput(unittest.TestCase):
    """parse_print_output + validate_solution.

    The fixture is the genuine TORA printout (Generic / Text Only
    file printer), not a hand-made sample: ORIGINAL DATA, OUTPUT
    SUMMARY ("Objective Value = 21" — integer, while the screen
    shows "21.00"), Variable table, slack table, Sensitivity
    Analysis with clean numbers.
    """

    def test_parse_real_print_file(self):
        parsed = parse_print_output(_read_print_fixture())
        self.assertEqual(parsed["status"], "optimal")
        self.assertEqual(parsed["objective_value"], 21.0)
        self.assertEqual(parsed["variables"],
                         {"Exterior": 3.0, "Interior": 1.5})

    def test_sensitivity_section_must_not_overwrite(self):
        # The Sensitivity Analysis repeats the same "xN: Name" lines
        # with Current Obj Coeff values (Exterior 5.00, Interior
        # 4.00) — the solution values (3.00, 1.50) must win.
        parsed = parse_print_output(_read_print_fixture())
        self.assertEqual(parsed["variables"]["Exterior"], 3.0)
        self.assertEqual(parsed["variables"]["Interior"], 1.5)

    def test_validation_passes_for_real_print(self):
        parsed = parse_print_output(_read_print_fixture())
        validate_solution(_lp(), parsed)  # must not raise

    def test_validation_rejects_tampered_objective(self):
        parsed = parse_print_output(_read_print_fixture())
        parsed["objective_value"] = 22.0
        with self.assertRaises(ValueError):
            validate_solution(_lp(), parsed)

    def test_validation_rejects_tampered_variable(self):
        parsed = parse_print_output(_read_print_fixture())
        parsed["variables"]["Exterior"] = 3.5
        with self.assertRaises(ValueError):
            validate_solution(_lp(), parsed)

    def test_validation_rejects_missing_variable(self):
        parsed = parse_print_output(_read_print_fixture())
        del parsed["variables"]["Interior"]
        with self.assertRaises(ValueError):
            validate_solution(_lp(), parsed)

    def test_parse_minimal_synthetic(self):
        text = (
            "LINEAR PROGRAMMING OUTPUT SUMMARY\n"
            "Title: Tiny\n"
            "Final Iteration No.:  1\n"
            "Objective Value (Max) = 10.50\n"
            "Variable           Value   Obj Coeff\n"
            "x1: Only        3.50        3.00\n"
            "***Sensitivity Analysis***\n"
            "x1: Only        3.00        2.00        4.00        0.00\n"
        )
        parsed = parse_print_output(text)
        self.assertEqual(parsed["status"], "optimal")
        self.assertEqual(parsed["objective_value"], 10.5)
        self.assertEqual(parsed["variables"], {"Only": 3.5})
        tiny = LPProblem(title="Tiny", sense="Maximize", var_names=["Only"],
                         objective=[3.0],
                         constraints=[LPConstraint([1.0], "<=", 3.5)])
        validate_solution(tiny, parsed)

    def test_parse_empty_returns_unknown(self):
        parsed = parse_print_output("")
        self.assertEqual(parsed["status"], "unknown")
        self.assertIsNone(parsed["objective_value"])
        self.assertEqual(parsed["variables"], {})


class TestFormatExperiment(unittest.TestCase):
    """verdict_for + render_manifest (pure logic, runs on Linux)."""

    def test_verdict_same(self):
        out = {"solved": True, "solution": {
            "status": "optimal", "objective_value": 21.0,
            "variables": {"Exterior": 3.0, "Interior": 1.5}}}
        self.assertEqual(verdict_for(out), "same")

    def test_verdict_different(self):
        out = {"solved": True, "solution": {
            "status": "optimal", "objective_value": 18.0,
            "variables": {"Exterior": 3.0, "Interior": 1.5}}}
        self.assertEqual(verdict_for(out), "different")

    def test_verdict_rejected(self):
        out = {"solved": False, "step": "solve-lp/no-file-dialog",
               "error": "no dialog"}
        self.assertEqual(verdict_for(out), "rejected")

    def test_verdict_solved_infeasible(self):
        out = {"solved": True, "solution": {
            "status": "infeasible", "objective_value": None,
            "variables": {}}}
        self.assertEqual(verdict_for(out), "solved-infeasible")

    def test_render_manifest_rows(self):
        results = [
            {"name": "L1-7", "solved": False,
             "step": "solve-lp/no-file-dialog", "error": "no dialog",
             "dialogs": [], "verdict": "rejected"},
            {"name": "L6-3", "solved": True, "solution": {
                "status": "optimal", "objective_value": 21.0,
                "variables": {"Exterior": 3.0, "Interior": 1.5}},
             "verdict": "same"},
        ]
        md = render_manifest(results)
        self.assertIn("variant-L1-7.txt", md)
        self.assertIn("l1=3000->7", md)
        self.assertIn("variant-L6-3.txt", md)
        self.assertIn("same", md)


class TestLPGeneral(unittest.TestCase):
    """check_case + build_cases (pure logic, runs on Linux)."""

    def _solved(self, status="optimal", z=0.0, variables=None):
        return {"solved": True, "solution": {
            "status": status, "objective_value": z,
            "variables": variables or {}}}

    def test_minimize_pass(self):
        out = self._solved(z=0.0, variables={"Exterior": 0.0,
                                             "Interior": 0.0})
        self.assertTrue(check_case("MINIMIZE", out)["pass"])

    def test_minimize_wrong_z_fails(self):
        out = self._solved(z=5.0, variables={"Exterior": 0.0,
                                             "Interior": 0.0})
        self.assertFalse(check_case("MINIMIZE", out)["pass"])

    def test_infeasible_pass(self):
        out = self._solved(status="infeasible", z=None, variables={})
        self.assertTrue(check_case("INFEASIBLE", out)["pass"])

    def test_infeasible_but_optimal_fails(self):
        out = self._solved(z=1.0, variables={"A": 1.0, "B": 0.0})
        self.assertFalse(check_case("INFEASIBLE", out)["pass"])

    def test_unbounded_pass(self):
        out = self._solved(status="unbounded", z=None, variables={})
        self.assertTrue(check_case("UNBOUNDED", out)["pass"])

    def test_intflag_asserted_ignores_flag(self):
        # Opus #11 A2: INTFLAG is asserted now (z=1.5 proves the
        # LP module ignores the "y" flag); z=1.0 would mean it
        # respects it.
        out = self._solved(z=1.5, variables={"X": 1.5})
        self.assertTrue(check_case("INTFLAG", out)["pass"])
        out = self._solved(z=1.0, variables={"X": 1.0})
        self.assertFalse(check_case("INTFLAG", out)["pass"])

    def test_not_solved_fails(self):
        out = {"solved": False, "step": "solve-lp/no-file-dialog"}
        self.assertFalse(check_case("SIZE3", out)["pass"])

    def test_build_cases_write_and_reparse(self):
        # The case files must round-trip through the LP reader:
        # a file TORA cannot parse is a broken probe, not a result.
        import tempfile
        cases = build_cases()
        self.assertEqual(set(cases), {"MINIMIZE", "INFEASIBLE",
                                      "UNBOUNDED", "SIZE3", "INTFLAG",
                                      "INTFLAG_N", "INTFLAG_2VAR"})
        for name, problem in cases.items():
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, f"{name}.txt")
                problem.to_file(path)
                back = LPProblem.from_file(path)
                self.assertEqual(back.var_names, problem.var_names)
                self.assertEqual(back.objective, problem.objective)
                self.assertEqual(len(back.constraints),
                                 len(problem.constraints))


class TestInfeasibleScreen(unittest.TestCase):
    """screen_summary + render_manifest (pure logic, runs on Linux)."""

    def test_summary_finds_printer(self):
        s = screen_summary(["All Iterations", "Next Iteration",
                            "Write to Printer", "Exit TORA", "MAIN Menu"])
        self.assertTrue(s["has_write_to_printer"])
        self.assertTrue(s["has_all_iterations"])
        self.assertTrue(s["has_exit_tora"])

    def test_summary_no_printer(self):
        s = screen_summary(["Next Iteration", "Exit TORA", "MAIN Menu"])
        self.assertFalse(s["has_write_to_printer"])
        self.assertFalse(s["has_all_iterations"])
        self.assertTrue(s["has_main_menu"])

    def test_summary_dedupes_and_sorts(self):
        s = screen_summary(["Write to Printer", "Exit TORA",
                            "Write to Printer"])
        self.assertEqual(s["buttons"], ["Exit TORA", "Write to Printer"])

    def test_render_manifest_marks_missing_printer(self):
        md = render_infeasible_manifest(
            [{"name": "INFEASIBLE", "reached_output_screen": True,
              "has_write_to_printer": False, "buttons": ["Exit TORA"]}])
        self.assertIn("| INFEASIBLE | yes | no | Exit TORA |", md)


class TestTransportGrid(unittest.TestCase):
    """build_transport_file + grid_dims (pure logic, runs on Linux)."""

    def test_grid_dims_2x2(self):
        self.assertEqual(grid_dims(2, 2), (5, 5))

    def test_grid_dims_3x2(self):
        self.assertEqual(grid_dims(3, 2), (6, 5))

    def test_file_2x2_shape(self):
        lines = build_transport_file(2, 2, "TransTest 2x2")
        self.assertEqual(lines[0], "4000")
        self.assertEqual(lines[1:4], ["5", "2", "1"])
        self.assertEqual(lines[4], '"TransTest 2x2"')
        self.assertEqual(lines[5], "2")  # L6 = sources
        self.assertEqual(lines[6], "2")  # L7 = destinations
        self.assertEqual(len(lines), 7 + 25)
        self.assertEqual(lines[7], '"11.00"')  # row 1, col 1
        self.assertEqual(lines[11], '"15.00"')  # row 1, col 5
        self.assertEqual(lines[-1], '"55.00"')  # row 5, col 5

    def test_file_3x2_field_count(self):
        lines = build_transport_file(3, 2, "T")
        self.assertEqual(len(lines), 7 + 6 * 5)

    def test_transport_module_caption(self):
        self.assertEqual(TRANSPORT_MODULE, "Transportation model")


class TestHeaderDerivation(unittest.TestCase):
    """L3/L6/L7 derived from the problem when left unset.

    L6 = nvars PROVEN by the format experiment (run 46678761531).
    """

    def _problem(self, nvars, ncons):
        return LPProblem(
            title="T", sense="Maximize",
            var_names=[f"V{i}" for i in range(nvars)],
            objective=[1.0] * nvars,
            constraints=[LPConstraint([0.0] * nvars, "<=", 1.0)
                         for _ in range(ncons)])

    def test_l6_derived_from_nvars(self):
        self.assertEqual(self._problem(3, 2).to_lines()[5], "3")
        self.assertEqual(self._problem(1, 1).to_lines()[5], "1")

    def test_l3_l7_derived(self):
        lines = self._problem(3, 2).to_lines()
        self.assertEqual(lines[2], "3")  # L3 = nvars
        self.assertEqual(lines[6], "2")  # L7 = ncons

    def test_explicit_l6_kept(self):
        p = self._problem(3, 2)
        p.l6 = "2"
        self.assertEqual(p.to_lines()[5], "2")

    def test_explicit_l3_l7_kept(self):
        p = self._problem(3, 2)
        p.l3, p.l7 = "1", "5"
        lines = p.to_lines()
        self.assertEqual((lines[2], lines[6]), ("1", "5"))

    def test_round_trip_preserves_header(self):
        p = self._problem(3, 2)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.txt")
            p.to_file(path)
            back = LPProblem.from_file(path)
        self.assertEqual((back.l3, back.l6, back.l7), ("3", "3", "2"))

    def test_line_counts_grid_model(self):
        # 8 + (ncons+5)*(nvars+2): SIZE3 shape 48, INTFLAG shape 26.
        self.assertEqual(len(self._problem(3, 3).to_lines()), 48)
        self.assertEqual(len(self._problem(1, 1).to_lines()), 26)
        self.assertEqual(len(self._problem(2, 4).to_lines()), 44)


class TestFormatVariantsRound2(unittest.TestCase):
    """Round-2 variants (L3/L7) registered in the format probe."""

    def test_round2_variants_listed(self):
        for name in ("L3-1", "L3-3", "L7-1", "L7-3", "L7-5"):
            self.assertIn(name, VARIANTS)
            self.assertIn(name, CHANGES)

    def test_round2_variant_files_build(self):
        # The variant files are built by editing header lines of the
        # Reddy template; the writer must apply explicit overrides.
        base = LPProblem.from_file(os.path.join(HERE, "test-template.txt"))
        base.l3 = "1"
        self.assertEqual(base.to_lines()[2], "1")
        base.l7 = "5"
        self.assertEqual(base.to_lines()[6], "5")


class TestLPGeneralRound2(unittest.TestCase):
    """INTFLAG_N / INTFLAG_2VAR expectations (Opus #11 A2: the LP
    module ignores the integer flag -- both arms are asserted
    on the PROVEN behavior, z=1.5 / z=3.0)."""

    def _solved(self, status="optimal", z=0.0, variables=None):
        return {"solved": True, "solution": {
            "status": status, "objective_value": z,
            "variables": variables or {}}}

    def test_intflag_n_pass(self):
        out = self._solved(z=1.5, variables={"X": 1.5})
        self.assertTrue(check_case("INTFLAG_N", out)["pass"])

    def test_intflag_n_wrong_z_fails(self):
        out = self._solved(z=1.0, variables={"X": 1.0})
        self.assertFalse(check_case("INTFLAG_N", out)["pass"])

    def test_intflag_y_ignores_flag(self):
        # Flag "y" gives the same fractional optimum as "n".
        out = self._solved(z=1.5, variables={"X": 1.5})
        self.assertTrue(check_case("INTFLAG", out)["pass"])

    def test_intflag_y_respecting_would_fail(self):
        # z=1.0 is what a flag-respecting LP module would return.
        out = self._solved(z=1.0, variables={"X": 1.0})
        self.assertFalse(check_case("INTFLAG", out)["pass"])

    def test_intflag_2var_asserted(self):
        out = self._solved(z=3.0, variables={"X": 0.0, "Y": 3.0})
        self.assertTrue(check_case("INTFLAG_2VAR", out)["pass"])

    def test_intflag_2var_wrong_z_fails(self):
        # A wrong value fails -- but NOTE this does NOT test flag
        # behavior: (0,3) is integer, so the flag-respecting
        # optimum of INTFLAG_2VAR is also z=3.0, not z=2.0
        # (an earlier comment wrongly claimed z=2.0 at X=1,
        # Y=1). The flag-ignoring proof is INTFLAG vs INTFLAG_N.
        out = self._solved(z=2.0, variables={"X": 1.0, "Y": 1.0})
        self.assertFalse(check_case("INTFLAG_2VAR", out)["pass"])

    def test_check_case_records_expected(self):
        # §B-2 audit fix: the asserted expectation must be in
        # the result so RESULTS.json is self-verifying.
        out = self._solved(z=1.5, variables={"X": 1.5})
        chk = check_case("INTFLAG", out)
        self.assertEqual(chk["expected"],
                         {"status": "optimal", "z": 1.5,
                          "vars": {"X": 1.5}})
        bad = self._solved(z=1.0, variables={"X": 1.0})
        self.assertEqual(check_case("INTFLAG", bad)["expected"],
                         {"status": "optimal", "z": 1.5,
                          "vars": {"X": 1.5}})

    def test_ip_check_case_records_expected(self):
        out = self._solved(z=20.0, variables={"Exterior": 4.0,
                                              "Interior": 0.0})
        chk = check_case_ip("REDDY-IP", out)
        self.assertTrue(chk["pass"])
        self.assertEqual(chk["expected"],
                         {"status": "optimal", "z": 20.0,
                          "vars": {"Exterior": 4.0,
                                   "Interior": 0.0}})


if __name__ == "__main__":
    unittest.main()
