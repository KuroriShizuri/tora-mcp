"""Probe 2: deterministic output read — class dump, per-cell clipboard,
NativeOM (if MSFlexGrid), and Write to Printer with a file printer as
the DEFAULT printer (Opus prescriptions).

Findings from probe 1 (run 46673116006):
- TORA writes NO file when solving; clipboard Ctrl+A/Ctrl+C gave the
  INPUT grid (no 21.00); Write to Printer showed NO dialog but a
  VB6 "Run-time error '482': Printer error" — i.e. it prints DIRECTLY
  to the default printer, and the runner has no working one.
- The output Pane click DID select a cell (3.33 got a focus rect) —
  the output table is a selectable grid.

This probe, on the output screen:
  A. dump Win32 class names of all child windows (Opus step 0)
  B. if the panel class is MSFlexGridWndClass: try_native_om once
  C. per-cell clipboard: click a Value cell, Ctrl+C only, read clipboard
  D. install "Generic / Text Only" printer to a file port, set it as
     the DEFAULT printer, click Write to Printer, read the text file

Writes bridge/probe-output-save2-result.json, exits 0 unless the
output screen itself could not be reached.

Usage (Windows):
    python bridge\\probe_output_save2.py --tora-path C:\\tora-test\\tora.exe
"""

import argparse
import json
import os
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
except Exception:  # noqa: BLE001
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import ToraDriver, LPProblem  # noqa: E402
from tora_problem import LPConstraint  # noqa: E402
from test_bridge import REDDY  # noqa: E402

TXT_OUT = r"C:\tora-test\tora-out.txt"
PRINTER_NAME = "ToraTextOut"


def read_clipboard():
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, text=True, timeout=20)
        return r.stdout or ""
    except Exception as e:  # noqa: BLE001
        return f"<clipboard read failed: {e!r}>"


def run_ps(script, log):
    """Run PowerShell, return (rc, stdout+stderr head). Never raises."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, text=True, timeout=120)
        out = (r.stdout + r.stderr)[:800]
        log(f"ps rc={r.returncode}: {out!r}")
        return r.returncode, out
    except Exception as e:  # noqa: BLE001
        log(f"powershell failed: {e!r}")
        return -1, ""


def dump_classes(hwnd_top):
    """Opus step 0: (hwnd, class, rect, visible, vscroll, hscroll)."""
    import win32con
    import win32gui
    rows = []

    def cb(h, _):
        try:
            cls = win32gui.GetClassName(h)
            st = win32gui.GetWindowLong(h, win32con.GWL_STYLE)
            rows.append({"hwnd": hex(h), "class": cls,
                         "rect": list(win32gui.GetWindowRect(h)),
                         "visible": bool(st & win32con.WS_VISIBLE),
                         "vscroll": bool(st & win32con.WS_VSCROLL),
                         "hscroll": bool(st & win32con.WS_HSCROLL)})
        except Exception:  # noqa: BLE001
            pass
        return True

    win32gui.EnumChildWindows(hwnd_top, cb, None)
    return rows


def try_native_om(hwnd, log):
    """Opus try_native_om: AccessibleObjectFromWindow(OBJID_NATIVEOM)."""
    try:
        import ctypes
        import comtypes
        import comtypes.automation as ca
        from ctypes import POINTER, byref
        objid = ctypes.c_long(0xFFFFFFF0).value  # -16
        oleacc = ctypes.oledll.oleacc
        # NOTE: do NOT call comtypes.CoInitialize() here — pywinauto has
        # already initialized COM on this thread; a second init raises
        # RPC_E_CHANGED_MODE (-2147417850) and masks the real result.
        p = POINTER(ca.IDispatch)()
        oleacc.AccessibleObjectFromWindow(
            hwnd, objid, byref(ca.IDispatch._iid_), byref(p))
        d = comtypes.client.dynamic.Dispatch(p)
        rows, cols = int(d.Rows), int(d.Cols)
        log(f"NativeOM OK: Rows={rows} Cols={cols}")
        sample = [[d.TextMatrix(r, c) for c in range(min(cols, 5))]
                  for r in range(min(rows, 4))]
        log(f"NativeOM sample: {sample!r}")
        return {"ok": True, "rows": rows, "cols": cols, "sample": sample}
    except Exception as e:  # noqa: BLE001
        log(f"NativeOM failed: {e!r}")
        return {"ok": False, "error": repr(e)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=r"C:\tora-test\tora.exe")
    args = ap.parse_args()

    result = {"reached_output": False, "classes": [],
              "panel_class": "", "native_om": {},
              "cell_clipboard": [], "printer_installed": False,
              "printer_default": False, "txt_exists": False,
              "txt_head": "", "txt_has_21": False,
              "printer_error_dialog": False}
    logs = []

    def log(msg):
        print(f"[probe2] {msg}", flush=True)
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

    try:
        stopped = driver.solve_lp_file(os.path.abspath(written),
                                       stop_at_output=True)
        if stopped.get("status") != "at-output-screen":
            log(f"did NOT reach output screen: {stopped}")
            return 1
        result["reached_output"] = True
        app = stopped["app"]
        form = stopped["form"]
        log("on the output screen; TORA left running for experiments")

        # A. Class dump (Opus step 0).
        try:
            hwnd_top = int(form.handle)
            rows = dump_classes(hwnd_top)
            result["classes"] = rows
            with open(os.path.join(bridge_dir, "probe2-class-dump.txt"),
                      "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(f"{r}\n")
            vis = [r for r in rows if r["visible"]]
            log(f"child windows: {len(rows)} total, {len(vis)} visible")
            for r in vis:
                log(f"  visible: {r['class']} rect={r['rect']} "
                    f"vscroll={r['vscroll']} hscroll={r['hscroll']}")
            # The output Pane: largest visible child with scrollbars.
            cands = [r for r in vis if r["vscroll"] or r["hscroll"]]
            if cands:
                panel = max(cands, key=lambda r: (
                    r["rect"][2] - r["rect"][0]) * (
                    r["rect"][3] - r["rect"][1]))
                result["panel_class"] = panel["class"]
                result["panel_hwnd"] = panel["hwnd"]
                log(f"panel candidate: {panel['class']} {panel['hwnd']} "
                    f"rect={panel['rect']}")
        except Exception as e:  # noqa: BLE001
            log(f"class dump failed: {e!r}")

        # B. NativeOM once, only if the panel is an MSFlexGrid.
        if "FlexGrid" in result.get("panel_class", ""):
            try:
                pane_hwnd = int(result["panel_hwnd"], 16)
                result["native_om"] = try_native_om(pane_hwnd, log)
            except Exception as e:  # noqa: BLE001
                log(f"NativeOM setup failed: {e!r}")
        else:
            log("panel is not a FlexGrid class; skipping NativeOM")

        # C. Per-cell clipboard: click a Value cell, Ctrl+C only.
        # Pane-relative coords from the run-27 screenshot (1040x736):
        # "3.00" value cell ~ (377, 41); "1.50" ~ (377, 63);
        # sensitivity "3.33" ~ (560, 130) as a control.
        try:
            pane = form.child_window(control_type="Pane")
            for label, (cx, cy) in (
                    ("value-3.00", (377, 41)),
                    ("value-1.50", (377, 63)),
                    ("sens-3.33", (560, 130))):
                try:
                    pane.click_input(coords=(cx, cy))
                    time.sleep(0.5)
                    form.type_keys("^c")
                    time.sleep(1.0)
                    clip = read_clipboard()
                    entry = {"cell": label, "clipboard": clip[:200],
                             "chars": len(clip)}
                    result["cell_clipboard"].append(entry)
                    log(f"cell {label}: clipboard {len(clip)} chars: "
                        f"{clip[:120]!r}")
                except Exception as e:  # noqa: BLE001
                    log(f"cell {label} copy failed: {e!r}")
        except Exception as e:  # noqa: BLE001
            log(f"per-cell clipboard failed: {e!r}")
        try:
            img = form.capture_as_image()
            if img is not None:
                img.save(os.path.join(bridge_dir, "probe2-after-cellcopy.png"))
        except Exception:  # noqa: BLE001
            pass

        # D. File printer as DEFAULT, then Write to Printer.
        if os.path.exists(TXT_OUT):
            os.remove(TXT_OUT)
        run_ps(
            "Remove-Printer -Name 'ToraTextOut' -ErrorAction SilentlyContinue; "
            "Remove-PrinterPort -Name 'C:\\tora-test\\tora-out.txt' "
            "-ErrorAction SilentlyContinue", log)
        rc, _ = run_ps(
            "Add-PrinterDriver -Name 'Generic / Text Only'", log)
        rc2, _ = run_ps(
            "Add-PrinterPort -Name 'C:\\tora-test\\tora-out.txt'", log)
        rc3, out3 = run_ps(
            "Add-Printer -Name 'ToraTextOut' -DriverName 'Generic / Text Only' "
            "-PortName 'C:\\tora-test\\tora-out.txt'", log)
        result["printer_installed"] = (rc3 == 0)
        rc4, _ = run_ps(
            "rundll32 printui.dll,PrintUIEntry /y /n 'ToraTextOut'", log)
        rc5, out5 = run_ps(
            "(Get-Printer -Name 'ToraTextOut').Name", log)
        result["printer_default"] = ("ToraTextOut" in out5)
        log(f"printer installed={result['printer_installed']} "
            f"default={result['printer_default']}")
        try:
            form.child_window(title="Write to Printer",
                              control_type="Button").click_input()
            log("clicked Write to Printer (file printer is default)")
            time.sleep(3.0)
            try:
                img = form.capture_as_image()
                if img is not None:
                    img.save(os.path.join(bridge_dir, "probe2-after-print.png"))
            except Exception:  # noqa: BLE001
                pass
            # Error dialog? (probe 1: "Run-time error '482': Printer error")
            try:
                err = app.window(title="vbTora98")
                err.wait("exists", timeout=3)
                result["printer_error_dialog"] = True
                log("printer error dialog appeared; dismissing with OK")
                err.child_window(title="OK",
                                 control_type="Button").click_input()
                time.sleep(1.0)
            except Exception:  # noqa: BLE001
                log("no printer error dialog")
            result["txt_exists"] = os.path.exists(TXT_OUT)
            if result["txt_exists"]:
                with open(TXT_OUT, "r", encoding="utf-8",
                          errors="replace") as f:
                    text = f.read()
                result["txt_head"] = text[:800]
                result["txt_tail"] = text[-800:]
                result["txt_has_21"] = "21.00" in text
                result["txt_has_summary"] = "OUTPUT SUMMARY" in text
                result["txt_len"] = len(text)
                import re
                import shutil
                shutil.copy(TXT_OUT, os.path.join(workdir, "tora-out.txt"))
                shutil.copy(TXT_OUT, os.path.join(bridge_dir, "tora-out.txt"))
                # The Text Only driver splits positioned text char by
                # char ("Maximize" -> "M\nM\nMa\n..."), so check the
                # whitespace-stripped text too: split digits rejoin.
                compact = re.sub(r"\s+", "", text)
                result["compact_has_21"] = "21.00" in compact
                result["compact_has_300"] = "3.00" in compact
                result["compact_has_150"] = "1.50" in compact
                result["compact_has_obj"] = ("ObjectiveValue(Max)=21.00"
                                             in compact)
                nums = re.findall(r"-?\d+\.\d+", compact)
                result["compact_numbers"] = nums[:60]
                log(f"txt file: {len(text)} chars, has 21.00: "
                    f"{result['txt_has_21']}, has OUTPUT SUMMARY: "
                    f"{result['txt_has_summary']}")
                log(f"compact: 21.00={result['compact_has_21']} "
                    f"3.00={result['compact_has_300']} "
                    f"1.50={result['compact_has_150']} "
                    f"obj-line={result['compact_has_obj']}")
                log(f"compact numbers ({len(nums)}): {nums[:60]!r}")
                log(f"txt head: {text[:300]!r}")
                log(f"txt tail: {text[-300:]!r}")
            else:
                log("txt file was NOT created")
        except Exception as e:  # noqa: BLE001
            log(f"Write to Printer (file printer) failed: {e!r}")
    finally:
        driver.close()
        result["log"] = logs
        with open(os.path.join(bridge_dir,
                               "probe-output-save2-result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
