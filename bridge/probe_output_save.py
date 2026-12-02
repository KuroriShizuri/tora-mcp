"""Probe: can TORA's output be saved to a file (or clipboard) — no OCR?

Drives the REAL TORA.exe to the LP output screen (Reddy Mikks) and
then experiments, in order:
  A. workdir / TORA-dir file listing diff (does solving write anything?)
  B. clipboard: click the output Pane, Ctrl+A, Ctrl+C, read clipboard
  C. "Write to Printer" button -> print dialog -> Microsoft Print to PDF
     -> "Save Print Output As" -> output.pdf -> extract text with pypdf
  D. Ctrl+P fallback if the button opened no dialog

Every step is logged and screenshotted; one step failing never kills
the probe. Writes bridge/probe-output-save-result.json and exits 0
unless the output screen itself could not be reached.

Usage (Windows):
    python bridge\\probe_output_save.py --tora-path C:\\tora-test\\tora.exe
"""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import ToraDriver, LPProblem  # noqa: E402
from tora_problem import LPConstraint  # noqa: E402
from test_bridge import REDDY  # noqa: E402


def snapshot_tree(root):
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                out[os.path.relpath(p, root)] = os.path.getsize(p)
            except OSError:
                pass
    return out


def read_clipboard():
    """Windows clipboard text via PowerShell (no extra dependency)."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, text=True, timeout=20)
        return r.stdout or ""
    except Exception as e:  # noqa: BLE001 - probe must not die here
        return f"<clipboard read failed: {e!r}>"


def top_window_titles(app):
    try:
        return [w.window_text() for w in app.windows()]
    except Exception as e:  # noqa: BLE001
        return [f"<list failed: {e!r}>"]


def screenshot(form, path, log):
    try:
        img = form.capture_as_image()
        if img is not None:
            img.save(path)
            log(f"screenshot saved: {path}")
            return True
    except Exception as e:  # noqa: BLE001
        log(f"screenshot failed ({path}): {e!r}")
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=r"C:\tora-test\tora.exe")
    args = ap.parse_args()

    result = {"reached_output": False, "new_files_after_solve": [],
              "clipboard_chars": 0, "clipboard_head": "",
              "clipboard_has_21": False,
              "print_dialog_found": False, "print_dialog_title": "",
              "pdf_printer_offered": False, "pdf_path": "",
              "pdf_exists": False, "pdf_text_head": "",
              "pdf_has_21": False, "ctrlp_dialog_found": False}
    logs = []

    def log(msg):
        print(f"[probe] {msg}", flush=True)
        logs.append(msg)

    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)
    bridge_dir = HERE
    pdf_path = os.path.join(workdir, "tora-output.pdf")
    result["pdf_path"] = pdf_path

    problem = LPProblem(
        title=REDDY["title"], sense=REDDY["sense"],
        var_names=REDDY["variables"], objective=REDDY["objective"],
        constraints=[LPConstraint(c["coeffs"], c["sense"], c["rhs"])
                     for c in REDDY["constraints"]])
    driver = ToraDriver(tora_path=args.tora_path, workdir=workdir)
    written = driver.write_problem(problem, "win-test-problem.txt")
    before = snapshot_tree(workdir)
    tora_dir = os.path.dirname(os.path.abspath(args.tora_path))
    before_tora = snapshot_tree(tora_dir)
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

        # A. Did solving write any file?
        after = snapshot_tree(workdir)
        after_tora = snapshot_tree(tora_dir)
        new_files = sorted(set(after) - set(before))
        new_tora = sorted(set(after_tora) - set(before_tora))
        result["new_files_after_solve"] = new_files + [
            f"tora-dir:{n}" for n in new_tora]
        log(f"new files after solve: {result['new_files_after_solve']}")
        screenshot(form, os.path.join(bridge_dir, "probe-output-screen.png"),
                   log)

        # B. Clipboard: click Pane, Ctrl+A, Ctrl+C.
        try:
            pane = form.child_window(control_type="Pane")
            pane.click_input()
            time.sleep(0.5)
            form.type_keys("^a")
            time.sleep(0.5)
            form.type_keys("^c")
            time.sleep(1.0)
            clip = read_clipboard()
            result["clipboard_chars"] = len(clip)
            result["clipboard_head"] = clip[:500]
            result["clipboard_has_21"] = "21.00" in clip
            log(f"clipboard: {len(clip)} chars, has 21.00: "
                f"{result['clipboard_has_21']}")
            log(f"clipboard head: {clip[:300]!r}")
        except Exception as e:  # noqa: BLE001
            log(f"clipboard experiment failed: {e!r}")
        screenshot(form, os.path.join(bridge_dir, "probe-after-clipboard.png"),
                   log)

        # C. "Write to Printer" -> print dialog -> Print to PDF.
        try:
            form.child_window(title="Write to Printer",
                              control_type="Button").click_input()
            log("clicked Write to Printer")
            time.sleep(2.0)
            screenshot(form, os.path.join(bridge_dir, "probe-print-dialog.png"),
                       log)
            titles = top_window_titles(app)
            log(f"top windows after Write to Printer: {titles}")
            dlg = None
            for t in titles:
                if "print" in t.lower():
                    dlg = app.window(title=t)
                    result["print_dialog_found"] = True
                    result["print_dialog_title"] = t
                    break
            if dlg is not None:
                log(f"print dialog found: {t!r}")
                try:
                    driver._dump_identifiers(dlg, "print-dialog")
                except Exception as e:  # noqa: BLE001
                    log(f"print dialog dump failed: {e!r}")
                # Try to pick "Microsoft Print to PDF" in the printer box.
                try:
                    combo = dlg.child_window(control_type="ComboBox")
                    combo.click_input()
                    time.sleep(0.5)
                    combo.type_keys("Microsoft Print to PDF",
                                    with_spaces=True)
                    time.sleep(1.0)
                    cur = combo.window_text()
                    log(f"printer combo now: {cur!r}")
                    result["pdf_printer_offered"] = \
                        "Microsoft Print to PDF" in cur
                except Exception as e:  # noqa: BLE001
                    log(f"printer combo select failed: {e!r}")
                # Print / OK button.
                clicked_print = False
                for btn_title in ("Print", "OK"):
                    try:
                        dlg.child_window(title=btn_title,
                                         control_type="Button").click_input()
                        log(f"clicked {btn_title} in print dialog")
                        clicked_print = True
                        break
                    except Exception:  # noqa: BLE001
                        continue
                if not clicked_print:
                    log("no Print/OK button found in print dialog")
                time.sleep(2.0)
                # "Save Print Output As" file dialog?
                titles2 = top_window_titles(app)
                log(f"top windows after Print: {titles2}")
                save_dlg = None
                for t in titles2:
                    if "save print output" in t.lower():
                        save_dlg = app.window(title=t)
                        break
                if save_dlg is not None:
                    log("Save Print Output As dialog found")
                    try:
                        edit = save_dlg.child_window(
                            title="File name:",
                            control_type="ComboBox").child_window(
                                control_type="Edit")
                    except Exception:  # noqa: BLE001
                        edit = save_dlg.child_window(control_type="Edit")
                    edit.set_text(pdf_path)
                    save_dlg.child_window(title="Save",
                                          control_type="Button").click_input()
                    log(f"saved print output to {pdf_path}")
                    time.sleep(3.0)
                else:
                    log("no Save Print Output As dialog appeared")
                result["pdf_exists"] = os.path.exists(pdf_path)
                log(f"pdf exists: {result['pdf_exists']}")
                if result["pdf_exists"]:
                    try:
                        from pypdf import PdfReader  # noqa: E402
                        text = "\n".join(
                            (p.extract_text() or "")
                            for p in PdfReader(pdf_path).pages)
                        result["pdf_text_head"] = text[:800]
                        result["pdf_has_21"] = "21.00" in text
                        log(f"pdf text head: {text[:300]!r}")
                        log(f"pdf has 21.00: {result['pdf_has_21']}")
                    except Exception as e:  # noqa: BLE001
                        log(f"pdf text extract failed: {e!r}")
            else:
                log("no Print dialog appeared after Write to Printer")
        except Exception as e:  # noqa: BLE001
            log(f"Write to Printer experiment failed: {e!r}")

        # D. Ctrl+P fallback (only if C found no print dialog).
        if not result["print_dialog_found"]:
            try:
                form.type_keys("^p")
                time.sleep(2.0)
                screenshot(form, os.path.join(bridge_dir, "probe-ctrlp.png"),
                           log)
                titles = top_window_titles(app)
                log(f"top windows after Ctrl+P: {titles}")
                result["ctrlp_dialog_found"] = any(
                    "print" in t.lower() for t in titles)
            except Exception as e:  # noqa: BLE001
                log(f"Ctrl+P experiment failed: {e!r}")
    finally:
        driver.close()
        result["log"] = logs
        with open(os.path.join(bridge_dir,
                               "probe-output-save-result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
