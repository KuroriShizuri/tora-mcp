#!/usr/bin/env python3
"""End-to-end MCP test with a REAL MCP client (not a raw handshake).

Spawns bridge/tora_mcp_server.py as a subprocess over stdio using
the official `mcp` SDK client (ClientSession + stdio_client) --
the same protocol any real MCP host (Claude Code CLI, Codex CLI,
Pi, OpenCode) speaks -- and drives it through the full tool
surface: initialize -> tools/list -> tora_status -> list_modules
-> write_lp_file -> solve_linear_programming (REAL TORA on the
runner). The solve must return the known Reddy Mikks solution
(status optimal, z=21, Exterior=3.0, Interior=1.5).

This is the "MCP e2e via a real client on Windows" leg of the
100% definition. The raw-handshake smoke check in tora-e2e.yml
only proved initialize/tools/list; it never called a tool, and
with the wrong protocolVersion the server silently dropped
tools/call (verified on Linux 2026-12-01). The SDK client
negotiates the protocol version itself, so this test exercises
the real path an agent host takes.

Usage (Windows, inside bridge/):
  python probe_mcp_e2e.py [--tora-path C:\\tora-test\\tora.exe]
Output (bridge/experiments/mcp-e2e/):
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

OUTDIR = os.path.join(HERE, "experiments", "mcp-e2e")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")
MANIFEST_MD = os.path.join(OUTDIR, "MANIFEST.md")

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
                steps.append({"step": "initialize",
                              "ok": True,
                              "seconds": round(time.time() - t_init, 1)})
                tools = await session.list_tools()
                names = sorted(t.name for t in tools.tools)
                steps.append({"step": "tools/list", "ok": True,
                              "tools": names,
                              "has_all_four": set(names) == {
                                  "solve_linear_programming",
                                  "write_lp_file", "list_modules",
                                  "tora_status"}})
                for name, args, timeout in [
                        ("tora_status", {}, 60),
                        ("list_modules", {}, 60),
                        ("write_lp_file",
                         dict(REDDY, filename="mcp-reddy.txt"), 60),
                        ("solve_linear_programming",
                         dict(REDDY, filename="mcp-reddy.txt"), 300)]:
                    ts = time.time()
                    try:
                        res = await session.call_tool(
                            name, args,
                            read_timeout_seconds=timeout)
                        payload = _tool_payload(res)
                        entry: dict = {"step": f"call/{name}", "ok": True,
                                       "seconds": round(time.time() - ts, 1),
                                       "is_error": bool(
                                           getattr(res, "isError", False)),
                                       "payload": payload}
                        if name == "solve_linear_programming":
                            entry["solution_matches_reddy"] = (
                                payload.get("status") == "optimal"
                                and payload.get("objective_value") == 21
                                and payload.get("variables") == {
                                    "Exterior": 3.0, "Interior": 1.5})
                        steps.append(entry)
                    except Exception as e:  # noqa: BLE001
                        steps.append({"step": f"call/{name}", "ok": False,
                                      "seconds": round(time.time() - ts, 1),
                                      "error": repr(e)})
    except Exception as e:  # noqa: BLE001 - record, never crash the probe
        steps.append({"step": "client_session", "ok": False,
                      "error": repr(e)})
    for s in steps:
        s["total_seconds"] = round(time.time() - t0, 1)
    return steps


def render_manifest(results: list[dict]) -> str:
    lines = ["# MCP end-to-end (real SDK client) — MANIFEST", "",
             "Client: mcp SDK ClientSession over stdio. Server:",
             "bridge/tora_mcp_server.py. The solve step drives the",
             "REAL TORA and must return Reddy Mikks (z=21, x=3/1.5).", ""]
    lines.append("| Step | OK | Detail |")
    lines.append("|---|---|---|")
    for r in results:
        detail = ""
        if r["step"] == "tools/list":
            detail = ", ".join(r.get("tools", []))
        elif r["step"] == "call/solve_linear_programming":
            p = r.get("payload", {})
            detail = (f"status={p.get('status')} "
                      f"z={p.get('objective_value')} "
                      f"vars={p.get('variables')} "
                      f"match={r.get('solution_matches_reddy')}")
        elif "error" in r:
            detail = str(r["error"])[:120]
        lines.append(f"| {r['step']} | {r.get('ok')} | {detail} |")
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
    doc = {"mcp_sdk_version": sdk_version, "steps": results}
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    with open(MANIFEST_MD, "w", encoding="utf-8") as f:
        f.write(render_manifest(results))
    print(json.dumps(doc, indent=1))
    solved = any(r.get("step") == "call/solve_linear_programming"
                 and r.get("solution_matches_reddy") for r in results)
    return 0 if solved else 1


if __name__ == "__main__":
    raise SystemExit(main())
