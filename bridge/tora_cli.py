#!/usr/bin/env python3
"""tora-mcp — Bash CLI wrapper around the TORA bridge.

Usage (from any Bash, with or without an MCP client):
  python tora_cli.py status [--json]
  python tora_cli.py modules [--json]
  python tora_cli.py write-lp --title "Reddy Mikks" --sense Maximize \
      --vars Exterior,Interior --objective 5,4 \
      --constraints "6,4,<=,24;1,2,<=,6;-1,1,<=,1;0,1,<=,2" \
      [--out problem.txt] [--json]
  python tora_cli.py solve-lp --file problem.txt [--tora-path ...] [--json]

solve-lp runs the REAL TORA.exe via the Windows GUI driver; on
non-Windows it fails honestly (status=unsupported_platform) and prints
the problem-file path. It never computes a solution itself.

Solves run SILENT by default: the hidden-desktop worker (E3) + P2
closed-loop keystrokes — 8/8 modules correct, 0 focus steals,
0.0 s flash, ~10-12 s/solve (GH runs 46913328613, 46914822280,
46915407603). The TORA window never appears on the user's screen.
Pass --visible for the visible driver instead (debugging); the
silent path itself retries once through the visible driver on blind
failure, logged in the result's "silent" evidence key.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tora_driver import MODULES, ToraDriver, ToraError, find_tora, is_windows  # noqa: E402
from tora_problem import LPProblem  # noqa: E402
from tora_silent import SilentToraDriver  # noqa: E402

# Proven silent default (same as the MCP server): hidden-desktop
# worker (E3) + P2 closed-loop keystrokes.
SILENT_STRATEGY = "e3"
SILENT_MENU_MECH = "p2"
SILENT_STRATEGIES = ("e2", "e3")
SILENT_MENU_MECHS = ("m1", "m2", "o1", "o2", "o3", "p0", "p1", "p2")


def _add_solve_args(p) -> None:
    """--visible / --strategy / --menu-mech on a solve subcommand."""
    p.add_argument("--visible", action="store_true",
                   help="use the visible driver (default is silent)")
    p.add_argument("--strategy", default=SILENT_STRATEGY,
                   choices=list(SILENT_STRATEGIES),
                   help="silent strategy (default e3)")
    p.add_argument("--menu-mech", default=SILENT_MENU_MECH,
                   choices=list(SILENT_MENU_MECHS),
                   help="silent menu mechanism (default p2)")


def _emit(obj: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(obj, indent=1))
    else:
        for k, v in obj.items():
            print(f"{k}: {v}")
    return 0 if obj.get("status") in ("ok", "optimal", "solved", "ready") else 1


def _parse_constraints(spec: str) -> list[dict]:
    out = []
    for part in spec.split(";"):
        part = part.strip()
        if not part:
            continue
        fields = [f.strip() for f in part.split(",")]
        *coeffs, sense, rhs = fields
        out.append({"coeffs": [float(x) for x in coeffs],
                    "sense": sense, "rhs": float(rhs)})
    return out


def cmd_status(args) -> int:
    tora = find_tora(args.tora_path)
    try:
        import pywinauto  # noqa: F401
        py_ok = True
    except ImportError:
        py_ok = False
    return _emit({
        "status": "ok",
        "platform": sys.platform,
        "windows": is_windows(),
        "tora_path": tora,
        "tora_found": bool(tora),
        "pywinauto_installed": py_ok,
        "driver": "ready" if (is_windows() and tora and py_ok) else "unavailable_here",
        "default_solve": "silent",
        "silent_strategy": SILENT_STRATEGY,
        "silent_menu_mech": SILENT_MENU_MECH,
    }, args.json)


def cmd_modules(args) -> int:
    if args.json:
        print(json.dumps({"modules": MODULES}, indent=1))
    else:
        for m in MODULES:
            print(f"- {m['name']}: {m['status']} ({m['notes']})")
    return 0


def cmd_write_lp(args) -> int:
    from tora_problem import LPConstraint
    problem = LPProblem(
        title=args.title, sense=args.sense,
        var_names=[v.strip() for v in args.vars.split(",")],
        objective=[float(x) for x in args.objective.split(",")],
        constraints=[LPConstraint(c["coeffs"], c["sense"], c["rhs"])
                     for c in _parse_constraints(args.constraints)],
    )
    driver = ToraDriver(workdir=args.workdir or os.getcwd())
    try:
        path = driver.write_problem(problem, args.out)
    except (ToraError, ValueError) as e:
        return _emit({"status": "error", "error": str(e)}, args.json)
    return _emit({"status": "ok", "problem_file": path,
                  "lines": len(problem.to_lines())}, args.json)


def _solve_file(args, module, solve_mode, submodule=None,
                from_node=None, to_node=None) -> int:
    """Solve one problem file: silent (default) or visible (--visible).

    module=None means LP: the visible driver elects "Linear
    Programming" itself for module=None, while the silent driver
    needs the name, so it gets it here. The silent path's own one
    automatic visible retry on blind failure stays on (logged in
    the result's "silent" evidence key).
    """
    try:
        if not is_windows():
            return _emit({
                "status": "unsupported_platform",
                "error": "TORA.exe is a Windows GUI app; this machine is "
                         f"{sys.platform}.",
                "problem_file": os.path.abspath(args.file),
                "next": "Copy the file to the Windows machine with TORA "
                        f"and run: tora-mcp {args.cmd} --file <path>",
            }, args.json)
        kwargs: dict = {}
        if from_node is not None:
            kwargs["from_node"] = from_node
        if to_node is not None:
            kwargs["to_node"] = to_node
        if getattr(args, "visible", False):
            driver = ToraDriver(tora_path=args.tora_path,
                                workdir=args.workdir)
            result = driver.solve_lp_file(os.path.abspath(args.file),
                                          module=module,
                                          solve_mode=solve_mode,
                                          submodule=submodule,
                                          **kwargs)
        else:
            driver = SilentToraDriver(
                tora_path=args.tora_path, workdir=args.workdir,
                strategy=getattr(args, "strategy", SILENT_STRATEGY),
                menu_mech=getattr(args, "menu_mech", SILENT_MENU_MECH))
            result = driver.solve(
                os.path.abspath(args.file),
                module=module or "Linear Programming",
                solve_mode=solve_mode, submodule=submodule, **kwargs)
    except (ToraError, ValueError, RuntimeError) as e:
        return _emit({"status": "error", "error": str(e)}, args.json)
    return _emit(result, args.json)


def cmd_solve_lp(args) -> int:
    return _solve_file(args, None, "lp")


def cmd_solve_ip(args) -> int:
    return _solve_file(args, "Integer programming", "ip")


def _solve_via_driver(args, module, solve_mode, submodule=None,
                      from_node=None, to_node=None) -> int:
    return _solve_file(args, module, solve_mode, submodule=submodule,
                       from_node=from_node, to_node=to_node)


def cmd_solve_game(args) -> int:
    return _solve_via_driver(args, "Zero-Sum Games", "game")


def cmd_solve_network(args) -> int:
    if args.subtype == "flow":
        return _solve_via_driver(args, "Network models", "flow",
                                 submodule="Maximal Flow")
    if args.subtype == "shortest":
        return _solve_via_driver(args, "Network models", "shortest",
                                 submodule="Shortest Route",
                                 from_node=args.from_node,
                                 to_node=args.to_node)
    return _solve_via_driver(args, "Network models", "network",
                             submodule="Minimal Spanning Tree")


def cmd_solve_queuing(args) -> int:
    return _solve_via_driver(args, "Queuing analysis", "queuing")


def cmd_solve_transport(args) -> int:
    return _solve_file(args, "Transportation model", "transport")


def main() -> int:
    p = argparse.ArgumentParser(prog="tora-mcp")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.add_argument("--tora-path", default=None, help="path to tora.exe")
    p.add_argument("--workdir", default=None, help="working directory")
    sub = p.add_subparsers(dest="cmd", required=True)

    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    st.add_argument("--tora-path", default=None, help="path to tora.exe")
    mo = sub.add_parser("modules")
    mo.add_argument("--json", action="store_true")
    mo.add_argument("--tora-path", default=None, help="path to tora.exe")

    w = sub.add_parser("write-lp")
    w.add_argument("--json", action="store_true")
    w.add_argument("--tora-path", default=None, help="path to tora.exe")
    w.add_argument("--workdir", default=None, help="working directory")
    w.add_argument("--title", required=True)
    w.add_argument("--sense", default="Maximize", choices=["Maximize", "Minimize"])
    w.add_argument("--vars", required=True, help="comma-separated names")
    w.add_argument("--objective", required=True, help="comma-separated coeffs")
    w.add_argument("--constraints", required=True,
                   help="; separated: a1,a2,...,sense,rhs")
    w.add_argument("--out", default="problem.txt")

    s = sub.add_parser("solve-lp")
    s.add_argument("--json", action="store_true")
    s.add_argument("--tora-path", default=None, help="path to tora.exe")
    s.add_argument("--workdir", default=None, help="working directory")
    s.add_argument("--file", required=True, help="TORA problem file (.txt)")
    _add_solve_args(s)

    si = sub.add_parser("solve-ip")
    si.add_argument("--json", action="store_true")
    si.add_argument("--tora-path", default=None, help="path to tora.exe")
    si.add_argument("--workdir", default=None, help="working directory")
    si.add_argument("--file", required=True, help="TORA IP problem file (.txt)")
    _add_solve_args(si)

    st2 = sub.add_parser("solve-transport")
    st2.add_argument("--json", action="store_true")
    st2.add_argument("--tora-path", default=None, help="path to tora.exe")
    st2.add_argument("--workdir", default=None, help="working directory")
    st2.add_argument("--file", required=True,
                     help="TORA Transportation problem file (.txt)")
    _add_solve_args(st2)

    sg = sub.add_parser("solve-game")
    sg.add_argument("--json", action="store_true")
    sg.add_argument("--tora-path", default=None, help="path to tora.exe")
    sg.add_argument("--workdir", default=None, help="working directory")
    sg.add_argument("--file", required=True,
                    help="TORA zero-sum game problem file (.txt)")
    _add_solve_args(sg)

    sn = sub.add_parser("solve-network")
    sn.add_argument("--json", action="store_true")
    sn.add_argument("--tora-path", default=None, help="path to tora.exe")
    sn.add_argument("--workdir", default=None, help="working directory")
    sn.add_argument("--file", required=True,
                    help="TORA network problem file (.txt)")
    _add_solve_args(sn)
    sn.add_argument("--subtype", choices=["mst", "shortest", "flow"],
                    default="mst",
                    help="network subtype (default mst)")
    sn.add_argument("--from", dest="from_node", type=int, default=1,
                    help="shortest-route start node (default 1)")
    sn.add_argument("--to", dest="to_node", type=int, default=None,
                    help="shortest-route end node (default: last node)")

    sq = sub.add_parser("solve-queuing")
    sq.add_argument("--json", action="store_true")
    sq.add_argument("--tora-path", default=None, help="path to tora.exe")
    sq.add_argument("--workdir", default=None, help="working directory")
    sq.add_argument("--file", required=True,
                    help="TORA queuing problem file (.txt)")
    _add_solve_args(sq)

    args = p.parse_args()
    fn = {"status": cmd_status, "modules": cmd_modules,
          "write-lp": cmd_write_lp, "solve-lp": cmd_solve_lp,
          "solve-ip": cmd_solve_ip,
          "solve-transport": cmd_solve_transport,
          "solve-game": cmd_solve_game,
          "solve-network": cmd_solve_network,
          "solve-queuing": cmd_solve_queuing}[args.cmd]
    return fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
