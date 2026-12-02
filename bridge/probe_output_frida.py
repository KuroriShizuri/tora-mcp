"""Probe 3: Frida GDI hook — read TORA's output text deterministically,
no OCR at all (user direction: avoid OCR, be creative).

Idea (Opus 5.5 prescription): whatever the output panel is (PictureBox
.Print, MSFlexGrid, form), its text finally passes through GDI
TextOut/ExtTextOut/DrawText. Hook those calls in-process with Frida and
capture the exact strings TORA formats — zero OCR ambiguity.

This injects a helper into the RUNNING TORA process's memory (Frida
agent); tora.exe on disk is NOT modified, no binary patching. Attach
happens right after launch, BEFORE any output is drawn (safe even if
the panel uses AutoRedraw).

Flow: launch TORA -> attach Frida -> run the GUI flow to the output
screen (stop_at_output) -> unload/detach -> reconstruct text from the
captured (x, y, string) records -> check for OUTPUT SUMMARY / 21.00.

Writes bridge/probe-output-frida-result.json + probe3-frida-records.json.

Usage (Windows):
    python bridge\\probe_output_frida.py --tora-path C:\\tora-test\\tora.exe
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import ToraDriver, LPProblem  # noqa: E402
from tora_problem import LPConstraint  # noqa: E402
from test_bridge import REDDY  # noqa: E402

JS = r"""
const WindowFromDC = new NativeFunction(
  Module.getExportByName('user32.dll','WindowFromDC'), 'pointer', ['pointer']);
function emit(fn, hdc, x, y, s) {
  if (s && s.trim().length)
    send({fn, hwnd: WindowFromDC(hdc).toInt32(), x, y, s});
}
function exp(dlls, name) {
  for (const d of dlls) { const a = Module.findExportByName(d, name); if (a) return a; }
  return null;
}
const G = ['gdi32full.dll','gdi32.dll'];
const hooks = {
  TextOutA:    [G, a => [a[1].toInt32(), a[2].toInt32(), a[3].readAnsiString(a[4].toInt32())]],
  TextOutW:    [G, a => [a[1].toInt32(), a[2].toInt32(), a[3].readUtf16String(a[4].toInt32())]],
  ExtTextOutA: [G, a => [a[1].toInt32(), a[2].toInt32(), a[5].isNull()?null:a[5].readAnsiString(a[6].toInt32())]],
  ExtTextOutW: [G, a => [a[1].toInt32(), a[2].toInt32(), a[5].isNull()?null:a[5].readUtf16String(a[6].toInt32())]],
  DrawTextA:   [['user32.dll'], a => [0, 0, a[1].readAnsiString(a[2].toInt32())]],
  DrawTextW:   [['user32.dll'], a => [0, 0, a[1].readUtf16String(a[2].toInt32())]],
};
for (const [name, [dlls, get]] of Object.entries(hooks)) {
  const addr = exp(dlls, name); if (!addr) continue;
  Interceptor.attach(addr, { onEnter(a) {
    try { const [x,y,s] = get(a); emit(name, a[0], x, y, s); } catch (e) {}
  }});
}
"""


def reconstruct(records):
    """records: list of (seq, fn, x, y, s). Returns (text, stats)."""
    # Dedupe identical (x, y, s) — ExtTextOutA often forwards to W.
    seen = set()
    uniq = []
    for seq, fn, x, y, s in records:
        key = (x, y, s)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((seq, fn, x, y, s))
    # Find where the output summary starts being drawn.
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
              "text": "", "stats": {},
              "has_summary": False, "has_21": False,
              "has_300": False, "has_150": False}
    logs = []

    def log(msg):
        print(f"[probe3] {msg}", flush=True)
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
                if message["type"] == "send":
                    p = message["payload"]
                    records.append((len(records), p.get("fn"),
                                    p.get("x"), p.get("y"), p.get("s")))

            script.on("message", on_message)
            script.load()
            result["attached"] = True
            log("frida attached, GDI hook live (before any output drawn)")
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
            with open(os.path.join(bridge_dir, "probe3-frida-records.json"),
                      "w", encoding="utf-8") as f:
                json.dump([{"seq": s, "fn": fn, "x": x, "y": y, "s": t}
                           for s, fn, x, y, t in records[:5000]], f)
        result["log"] = logs
        with open(os.path.join(bridge_dir,
                               "probe-output-frida-result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
