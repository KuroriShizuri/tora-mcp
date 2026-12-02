"""Probe 3b: Frida GDI hook WITH diagnostics — find out WHY probe 3
captured 0 records (hooks never installed? wrong functions? filter?).

Probe 3 (run 46674348527): frida 17.30.0 attached fine, hook live,
0 GDI text records across the whole flow (splash, menus, input,
output) — so either the hooks never installed or TORA draws text
through functions we did not hook. This probe reports, at startup:
which modules are loaded, which exports resolved (with an
enumerateExports fallback), and whether each Interceptor.attach
succeeded; counts RAW onEnter invocations (before any text filter)
plus a 5 s heartbeat; and hooks a wider set: TextOut, ExtTextOut,
DrawText, DrawTextEx, TabbedTextOut, PolyTextOut (count only) and
BitBlt (count only — detects blit-based rendering).

Writes bridge/probe-output-frida2-result.json.

Usage (Windows):
    python bridge\\probe_output_frida2.py --tora-path C:\\tora-test\\tora.exe
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
except Exception:  # noqa: BLE001
    pass

from tora_driver import ToraDriver, LPProblem  # noqa: E402
from tora_problem import LPConstraint  # noqa: E402
from test_bridge import REDDY  # noqa: E402

JS = r"""
const report = {modules: [], funcs: {}, bitblt: false};
try {
  report.modules = Process.enumerateModules()
    .filter(m => /gdi32|user32|msvbvm|msflx|oleaut/i.test(m.name))
    .map(m => m.name);
} catch (e) { report.modules_error = String(e); }
let rawCalls = 0, textCalls = 0;
function findExp(dll, name) {
  let a = null;
  try { a = Module.findExportByName(dll, name); } catch (e) {}
  if (a) return a;
  try {
    const ex = Module.enumerateExports(dll).find(e => e.name === name);
    if (ex) return ex.address;
  } catch (e) {}
  return null;
}
function exp(dlls, name) {
  for (const d of dlls) { const a = findExp(d, name); if (a) return {addr: a, dll: d}; }
  return null;
}
const G = ['gdi32full.dll','gdi32.dll'];
const U = ['user32.dll'];
const hooks = {
  TextOutA:      [G, a => [a[1].toInt32(), a[2].toInt32(), a[3].readAnsiString(a[4].toInt32())]],
  TextOutW:      [G, a => [a[1].toInt32(), a[2].toInt32(), a[3].readUtf16String(a[4].toInt32())]],
  ExtTextOutA:   [G, a => [a[1].toInt32(), a[2].toInt32(), a[5].isNull()?null:a[5].readAnsiString(a[6].toInt32())]],
  ExtTextOutW:   [G, a => [a[1].toInt32(), a[2].toInt32(), a[5].isNull()?null:a[5].readUtf16String(a[6].toInt32())]],
  DrawTextA:     [U, a => [0, 0, a[1].readAnsiString(a[2].toInt32())]],
  DrawTextW:     [U, a => [0, 0, a[1].readUtf16String(a[2].toInt32())]],
  DrawTextExA:   [U, a => [0, 0, a[1].readAnsiString(a[2].toInt32())]],
  DrawTextExW:   [U, a => [0, 0, a[1].readUtf16String(a[2].toInt32())]],
  TabbedTextOutA:[G, a => [a[1].toInt32(), a[2].toInt32(), a[3].readAnsiString(a[4].toInt32())]],
  TabbedTextOutW:[G, a => [a[1].toInt32(), a[2].toInt32(), a[3].readUtf16String(a[4].toInt32())]],
  PolyTextOutA:  [G, a => null],
  PolyTextOutW:  [G, a => null],
};
for (const [name, [dlls, get]] of Object.entries(hooks)) {
  const r = exp(dlls, name);
  if (!r) { report.funcs[name] = {found: false}; continue; }
  try {
    Interceptor.attach(r.addr, { onEnter(a) {
      rawCalls++;
      try { const v = get(a); if (v) { const [x,y,s] = v; if (s && s.trim().length) { textCalls++; send({fn: name, x, y, s}); } } } catch (e) {}
    }});
    report.funcs[name] = {found: true, dll: r.dll};
  } catch (e) { report.funcs[name] = {found: true, dll: r.dll, attach_error: String(e)}; }
}
try {
  const bb = exp(G, 'BitBlt');
  if (bb) { Interceptor.attach(bb.addr, { onEnter(a) { rawCalls++; } }); report.bitblt = true; }
} catch (e) { report.bitblt_error = String(e); }
send({type: 'report', report});
setInterval(() => send({type: 'heartbeat', raw: rawCalls, texts: textCalls}), 5000);
"""


def reconstruct(records):
    seen = set()
    uniq = []
    for seq, fn, x, y, s in records:
        key = (x, y, s)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((seq, fn, x, y, s))
    start = 0
    for i, (_seq, _fn, _x, _y, s) in enumerate(uniq):
        if "OUTPUT SUMMARY" in s:
            start = i
            break
    out = uniq[start:]
    positioned = [(x, y, s) for (_s, _f, x, y, s) in out if y and y > 0]
    floating = [s for (_s, _f, x, y, s) in out if not y]
    lines = {}
    for x, y, s in positioned:
        lines.setdefault(y, []).append((x, s))
    text_lines = [" ".join(s for _, s in sorted(v))
                  for _, v in sorted(lines.items())]
    if floating:
        text_lines.append("--- DrawText (no position) ---")
        text_lines.extend(floating)
    text = "\n".join(text_lines)
    stats = {"total_records": len(records), "unique": len(uniq),
             "from_summary": len(out), "lines": len(text_lines)}
    return text, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=r"C:\tora-test\tora.exe")
    args = ap.parse_args()

    result = {"reached_output": False, "frida_version": "",
              "attached": False, "hook_error": "",
              "diag": {}, "heartbeats": [],
              "text": "", "stats": {},
              "has_summary": False, "has_21": False,
              "has_300": False, "has_150": False}
    logs = []

    def log(msg):
        print(f"[probe3b] {msg}", flush=True)
        logs.append(msg)

    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    bridge_dir = HERE

    problem = LPProblem(
        title=REDDY["title"], sense=REDDY["sense"],
        var_names=REDDY["variables"], objective=REDDY["objective"],
        constraints=[LPConstraint(c["coeffs"], c["sense"], c["rhs"])
                     for c in REDDY["constraints"]])
    driver = ToraDriver(tora_path=args.tora_path, workdir=workdir)
    written = driver.write_problem(problem, "win-test-problem.txt")
    log(f"problem file: {written}")

    records = []
    session = None
    script = None
    try:
        import frida
        result["frida_version"] = getattr(frida, "__version__", "unknown")
        log(f"frida version: {result['frida_version']}")
    except Exception as e:  # noqa: BLE001
        result["hook_error"] = f"frida import failed: {e!r}"
        log(result["hook_error"])
    try:
        if not result["hook_error"]:
            app = driver.launch()
            log(f"TORA launched, pid={driver.proc.pid}")
            import frida
            session = frida.attach(driver.proc.pid)
            script = session.create_script(JS)

            def on_message(message, _data):
                if message["type"] != "send":
                    return
                p = message["payload"]
                if p.get("type") == "report":
                    result["diag"] = p["report"]
                    log(f"hook report: {json.dumps(p['report'])[:1500]}")
                elif p.get("type") == "heartbeat":
                    result["heartbeats"].append(
                        {"raw": p.get("raw"), "texts": p.get("texts")})
                    log(f"heartbeat: raw_calls={p.get('raw')} "
                        f"text_calls={p.get('texts')}")
                else:
                    records.append((len(records), p.get("fn"),
                                    p.get("x"), p.get("y"), p.get("s")))

            script.on("message", on_message)
            script.load()
            result["attached"] = True
            log("frida attached, diagnostic GDI hook live")
            stopped = driver._solve_lp_file_open(
                app, os.path.abspath(written), 120.0, stop_at_output=True)
            if stopped.get("status") != "at-output-screen":
                log(f"did NOT reach output screen: {stopped}")
                return 1
            result["reached_output"] = True
            time.sleep(2.0)
            log(f"captured {len(records)} GDI text records")
    except Exception as e:  # noqa: BLE001
        if not result["hook_error"]:
            result["hook_error"] = repr(e)
        log(f"probe flow failed: {e!r}")
    finally:
        try:
            if script is not None:
                script.unload()
            if session is not None:
                session.detach()
            log("frida detached")
        except Exception:  # noqa: BLE001
            pass
        driver.close()
        if records:
            text, stats = reconstruct(records)
            result["text"] = text[:4000]
            result["stats"] = stats
            result["has_summary"] = "OUTPUT SUMMARY" in text
            result["has_21"] = "21.00" in text
            result["has_300"] = "3.00" in text
            result["has_150"] = "1.50" in text
            log(f"reconstructed {stats['lines']} lines; "
                f"summary={result['has_summary']} 21.00={result['has_21']} "
                f"3.00={result['has_300']} 1.50={result['has_150']}")
            log(f"text head:\n{text[:600]}")
            with open(os.path.join(bridge_dir, "probe3b-frida-records.json"),
                      "w", encoding="utf-8") as f:
                json.dump([{"seq": s, "fn": fn, "x": x, "y": y, "t": t}
                           for s, fn, x, y, t in records[:5000]], f)
        result["log"] = logs
        with open(os.path.join(bridge_dir,
                               "probe-output-frida2-result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
