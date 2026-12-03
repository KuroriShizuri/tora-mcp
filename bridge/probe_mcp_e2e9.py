#!/usr/bin/env python3
"""End-to-end MCP test of the CURRENT 9-tool server with a REAL MCP
client (not a raw handshake).

Spawns bridge/tora_mcp_server.py as a subprocess over stdio using
the official `mcp` SDK client (ClientSession + stdio_client) --
the same protocol any real MCP host (Claude Code CLI, Codex CLI,
Pi, OpenCode) speaks -- and drives it through the full tool
surface: initialize -> tools/list (9 tools) -> tora_status ->
list_modules (all six "ready") -> write_lp_file -> and every
solve tool with a KNOWN problem through the REAL TORA:
  solve_linear_programming    Reddy Mikks, z=21, (3, 1.5)
  solve_integer_programming   Reddy IP, z=20, (4, 0)
  solve_transportation        Trans 2x2, cost 60
  solve_game                  [[2,5],[1,3]], value 2.00
  solve_network               MST 4 nodes, length 6.00
  solve_queuing               M/M/1 lam=2 mu=3 c=1, Ls 2.00
PASS = every check passes. Each check records its outcome in
RESULTS.json and a failure never aborts the remaining checks.

The six solve calls use the server default (silent=true): the
hidden-desktop worker (E3) + P2, so the probe also proves the
silent wiring end-to-end through a real MCP client — per-tool
steals/flash land in the manifest's "Silent evidence" section.
One extra call repeats solve_linear_programming with
silent=false to prove the visible fallback still works.

The earlier probe (probe_mcp_e2e.py, run 46691212062) proved the
4-tool server this way; this one re-runs the e2e against the
current 9-tool server.

Usage (Windows, inside bridge/):
  python probe_mcp_e2e9.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/mcp-e2e9/):
  RESULTS.json, MANIFEST.md
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

OUTDIR = os.path.join(HERE, "experiments", "mcp-e2e9")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

EXPECTED_TOOLS = ["list_modules", "solve_game",
                  "solve_integer_programming",
                  "solve_linear_programming", "solve_network",
                  "solve_queuing", "solve_transportation",
                  "tora_status", "write_lp_file"]

EXPECTED_MODULES = ["Linear Programming", "Transportation model",
                    "Integer programming", "Network models",
                    "Queuing analysis", "Two-person zero-sum game"]

REDDY = {
    "title": "Reddy Mikks",
    "sense": "Maximize",
    "variables": ["Exterior", "Interior"],
    "objective": [5.0, 4.0],
    "constraints": [
        {"coeffs": [6.0, 4.0], "sense": "<=", "rhs": 24.0},
        {"coeffs": [1.0, 2.0], "sense": "<=", "rhs": 6.0},
        {"coeffs": [-1.0, 1.0], "sense": "<=", "rhs": 1.0},
        {"coeffs": [0.0, 1.0], "sense": "<=", "rhs": 2.0},
    ],
}

REDDY_IP = dict(REDDY, title="Reddy IP")

TRANS_2X2 = {
    "title": "Trans 2x2",
    "sources": ["S1", "S2"],
    "destinations": ["D1", "D2"],
    "costs": [[1.0, 5.0], [4.0, 2.0]],
    "supply": [10.0, 20.0],
    "demand": [15.0, 15.0],
}

GAME_SADDLE = {
    "title": "Game saddle",
    "payoffs": [[2.0, 5.0], [1.0, 3.0]],
}

MST_4 = {
    "title": "MST 4",
    "weights": [[0.0, 1.0, 4.0, 3.0],
                [1.0, 0.0, 2.0, 5.0],
                [4.0, 2.0, 0.0, 6.0],
                [3.0, 5.0, 6.0, 0.0]],
}

MM1 = {
    "title": "Queue M/M/1",
    "lambda_rate": 2.0,
    "mu": 3.0,
    "servers": 1,
}


def _tool_payload(result) -> dict | str:
    """Unpack a CallToolResult into a dict (tools return JSON text)."""
    if result is None:
        return {}
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict) and structured:
        return structured
    texts = []
    for block in getattr(result, "content", []) or []:
        t = getattr(block, "text", None)
        if isinstance(t, str):
            texts.append(t)
    if not texts:
        return {}
    try:
        return json.loads(texts[0])
    except Exception:  # noqa: BLE001
        return {"raw_text": texts[0]}


def _check(name: str, payload: dict):
    """(ok, detail) for one tool call's payload."""
    if name == "tora_status":
        ok = (payload.get("windows") is True
              and payload.get("tora_found") is True
              and payload.get("driver") == "ready")
        return ok, (f"windows={payload.get('windows')} "
                    f"tora_found={payload.get('tora_found')} "
                    f"driver={payload.get('driver')}")
    if name == "list_modules":
        mods = payload.get("modules", [])
        by_name = {m.get("name"): m.get("status") for m in mods}
        ok = (len(mods) == 6
              and all(by_name.get(n) == "ready"
                      for n in EXPECTED_MODULES))
        return ok, ", ".join(f"{n}={by_name.get(n)}"
                             for n in EXPECTED_MODULES)
    if name == "write_lp_file":
        ok = payload.get("status") == "ok" and payload.get("lines") == 44
        return ok, (f"status={payload.get('status')} "
                    f"lines={payload.get('lines')}")
    if name == "solve_linear_programming":
        ok = (payload.get("status") == "optimal"
              and payload.get("objective_value") == 21
              and payload.get("variables") == {
                  "Exterior": 3.0, "Interior": 1.5})
        return ok, (f"status={payload.get('status')} "
                    f"z={payload.get('objective_value')} "
                    f"vars={payload.get('variables')}")
    if name == "solve_integer_programming":
        ok = (payload.get("status") == "optimal"
              and payload.get("objective_value") == 20
              and payload.get("variables") == {
                  "Exterior": 4.0, "Interior": 0.0})
        return ok, (f"status={payload.get('status')} "
                    f"z={payload.get('objective_value')} "
                    f"vars={payload.get('variables')}")
    if name == "solve_transportation":
        ok = (payload.get("status") == "optimal"
              and payload.get("objective_value") == 60)
        return ok, (f"status={payload.get('status')} "
                    f"cost={payload.get('objective_value')} "
                    f"allocs={payload.get('allocations')}")
    if name == "solve_game":
        ok = (payload.get("status") == "optimal"
              and payload.get("value") == 2.0)
        return ok, (f"status={payload.get('status')} "
                    f"value={payload.get('value')} "
                    f"a_mix={payload.get('a_mix')} "
                    f"b_mix={payload.get('b_mix')}")
    if name == "solve_network":
        ok = (payload.get("status") == "optimal"
              and payload.get("length") == 6.0)
        return ok, (f"status={payload.get('status')} "
                    f"length={payload.get('length')} "
                    f"edges={payload.get('edges')}")
    if name == "solve_queuing":
        ok = (payload.get("status") == "optimal"
              and payload.get("ls") == 2.0
              and payload.get("lq") == 1.33333)
        return ok, (f"status={payload.get('status')} "
                    f"ls={payload.get('ls')} "
                    f"lq={payload.get('lq')} "
                    f"ws={payload.get('ws')} "
                    f"wq={payload.get('wq')}")
    return False, "unknown tool"


async def run(tora_path: str | None) -> list[dict]:
    """Drive the server through the SDK client. Never raises."""
    from mcp.client.session import ClientSession
    try:
        from mcp.client.stdio import StdioServerParameters, stdio_client
    except ImportError:  # older SDK layout
        from mcp import StdioServerParameters  # type: ignore[no-redef]
        from mcp.client.stdio import stdio_client

    steps: list[dict] = []
    workdir = os.path.join(OUTDIR, "work")
    os.makedirs(workdir, exist_ok=True)
    env = dict(os.environ)
    if tora_path:
        env["TORA_EXE"] = tora_path
    env["TORA_WORKDIR"] = workdir
    params = StdioServerParameters(
        command=sys.executable,
        args=[os.path.join(HERE, "tora_mcp_server.py")],
        env=env,
    )
    t0 = time.time()
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                t_init = time.time()
                await session.initialize()
                steps.append({"step": "initialize", "ok": True,
                              "seconds": round(time.time() - t_init, 1)})
                tools = await session.list_tools()
                names = sorted(t.name for t in tools.tools)
                steps.append({"step": "tools/list",
                              "ok": names == EXPECTED_TOOLS,
                              "tools": names,
                              "has_all_nine": names == EXPECTED_TOOLS})
                # (label, tool, args, timeout). The six solve calls use
                # the server default (silent=true); the last call
                # proves the visible fallback still works (silent=false).
                for label, name, args, timeout in [
                        ("tora_status", "tora_status", {}, 60),
                        ("list_modules", "list_modules", {}, 60),
                        ("write_lp_file", "write_lp_file",
                         dict(REDDY, filename="mcp-reddy.txt"), 60),
                        ("solve_linear_programming",
                         "solve_linear_programming",
                         dict(REDDY, filename="mcp-reddy.txt"), 300),
                        ("solve_integer_programming",
                         "solve_integer_programming",
                         dict(REDDY_IP, filename="mcp-reddy-ip.txt"),
                         300),
                        ("solve_transportation", "solve_transportation",
                         dict(TRANS_2X2, filename="mcp-trans.txt"), 300),
                        ("solve_game", "solve_game",
                         dict(GAME_SADDLE, filename="mcp-game.txt"), 300),
                        ("solve_network", "solve_network",
                         dict(MST_4, filename="mcp-net.txt"), 300),
                        ("solve_queuing", "solve_queuing",
                         dict(MM1, filename="mcp-queue.txt"), 300),
                        ("solve_linear_programming (visible fallback)",
                         "solve_linear_programming",
                         dict(REDDY, filename="mcp-reddy-vis.txt",
                              silent=False), 300)]:
                    ts = time.time()
                    try:
                        res = await session.call_tool(
                            name, args,
                            read_timeout_seconds=timeout)
                        payload = _tool_payload(res)
                        ok, detail = _check(name, payload)
                        step = {"step": f"call/{label}",
                                "ok": ok,
                                "seconds": round(time.time() - ts, 1),
                                "is_error": bool(
                                    getattr(res, "isError", False)),
                                "detail": detail,
                                "payload": payload}
                        # Silent evidence (present on silent solves):
                        # strategy, seconds, steal count, flash, fallback.
                        sil = payload.get("silent")
                        if isinstance(sil, dict):
                            step["silent"] = {
                                "strategy": sil.get("strategy"),
                                "total_seconds": sil.get("total_seconds"),
                                "steal_count": sil.get("steal_count"),
                                "passed_zero_steal":
                                    sil.get("passed_zero_steal"),
                                "flash_seconds_launcher":
                                    sil.get("flash_seconds_launcher"),
                                "fallback": sil.get("fallback"),
                                "blind_error": sil.get("blind_error"),
                            }
                        steps.append(step)
                    except Exception as e:  # noqa: BLE001
                        steps.append({"step": f"call/{label}", "ok": False,
                                      "seconds": round(time.time() - ts, 1),
                                      "error": repr(e)})
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        steps.append({"step": "client_session", "ok": False,
                      "error": repr(e)})
    for s in steps:
        s["total_seconds"] = round(time.time() - t0, 1)
    return steps


def render_manifest(results: list[dict]) -> str:
    lines = ["# MCP end-to-end 9 tools (real SDK client) — MANIFEST", "",
             "Client: mcp SDK ClientSession over stdio. Server:",
             "bridge/tora_mcp_server.py (9 tools). Every solve step",
             "drives the REAL TORA and must return its known answer",
             "(LP z=21, IP z=20, Transport cost 60, Game value 2.00,",
             "MST length 6.00, Queuing Ls 2.00).", ""]
    lines.append("| Step | OK | Detail |")
    lines.append("|---|---|---|")
    for r in results:
        detail = r.get("detail", "")
        if r["step"] == "tools/list":
            detail = ", ".join(r.get("tools", []))
        elif "error" in r:
            detail = str(r["error"])[:120]
        lines.append(f"| {r['step']} | {r.get('ok')} | {detail} |")
    lines.append("")
    lines.append("## Silent evidence (default solve path)")
    lines.append("")
    lines.append("The six solve calls above run silent by default "
                 "(hidden-desktop worker E3 + P2). The last call is "
                 "the visible fallback (silent=false) and carries no "
                 "silent evidence by design.")
    lines.append("")
    lines.append("| Tool | Seconds | Steals | 0-steal | Flash (s) | "
                 "Fallback |")
    lines.append("|---|---|---|---|---|---|")
    for r in results:
        sil = r.get("silent")
        if not isinstance(sil, dict):
            continue
        tool = r["step"].replace("call/", "")
        lines.append(f"| {tool} | {sil.get('total_seconds')} | "
                     f"{sil.get('steal_count')} | "
                     f"{sil.get('passed_zero_steal')} | "
                     f"{sil.get('flash_seconds_launcher')} | "
                     f"{sil.get('fallback')} |")
    lines.append("")
    lines.append("## Blind errors (empty = blind path succeeded)")
    lines.append("")
    any_err = False
    for r in results:
        sil = r.get("silent")
        if not isinstance(sil, dict):
            continue
        err = sil.get("blind_error")
        if err:
            any_err = True
            lines.append(f"- {r['step'].replace('call/', '')}: {err}")
    if not any_err:
        lines.append("- none: every silent call stayed blind, no "
                     "visible fallback was used.")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    try:
        import mcp  # noqa: F401
        sdk_version = getattr(mcp, "__version__", "unknown")
    except Exception:  # noqa: BLE001
        sdk_version = "import-failed"
    results = asyncio.run(run(args.tora_path))
    all_ok = bool(results) and all(r.get("ok") for r in results)
    doc = {"name": "MCP-E2E9", "mcp_sdk_version": sdk_version,
           "pass": all_ok, "steps": results}
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(doc, indent=1))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
