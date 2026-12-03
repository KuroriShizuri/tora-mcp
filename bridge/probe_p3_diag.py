#!/usr/bin/env python3
"""PHASE 3 FIX ROUND 2 — diagnostic probe (Windows-only at RUN time).

One small targeted run that diagnoses all four P2 blockers BEFORE any
fix is applied, so the fixes address root causes instead of guesses:

  B1 Option2  — instrumented LP elect + Option2 click: every
                ThunderRT6OptionButton (hwnd, rel-top, enabled,
                visible, text, BM_GETCHECK) before/after the click,
                PostMessage BM_CLICK vs SendMessage BM_CLICK, sibling
                states over time, form header/model text.
  B2 Network  — live HMENU dump (raw + normalized captions, cmd id,
                disabled, submenu) + what _menu_command_id_exact
                returns vs the old substring walk for every module
                and every Network submodule; elect attempts per
                mechanism with logs.
  B3 WinEvent — detector start/flash/stop in the launcher process
                with a self-created GUI flash window (no console
                needed): 20/40/2000 ms flashes, raw events vs
                summary, plus a lazy-classification check (pids set
                AFTER the flashes).
  B4 handles  — USER/GDI/total handle counts of THIS process
                before/after each launcher phase: detector
                start/stop x20, CreateDesktop/CloseDesktop x20,
                FocusSampler start/stop x20, full solve_silent e3 x3.

FIX ROUND 3 — stage2_solve_popup (runs in the stage-2 worker):
  the round-2 verification got past Option2/dialog/grid and died
  at solve-problem ("invoke, WM_COMMAND and arrows all failed")
  on all three full solves. This section dumps the live SOLVE
  popup (every item: position, raw caption, ID, state), runs
  exact-vs-substring resolution for "Solve Problem", records the
  UIA MenuItem names (the invoke step's precondition) and the
  pre-highlight state, then tests each pure menu mechanism
  (p2/p1/m1/m2/o2) as a full blind solve, and proves the winner
  with LP (z=36) + Network MST (length 6.0) + Queuing M/M/1
  (Ls 2.0) full blind solves.

Two stages: stage 1 runs on the default desktop (launcher); stage 2
is spawned on the hidden desktop (ToraHidden) and does the TORA-side
work (menu dump, Network elect, Option2 instrumentation). Both write
into one JSON report: <outdir>/p3-diag-result.json.

Usage (Windows, inside bridge/):
  python probe_p3_diag.py --outdir bridge\\experiments\\p3-diag \
      --tora-path C:\\tora-test\\tora.exe
Exit code: 0 when the probe itself ran to completion (diagnosis, not
pass/fail); 1 when the probe crashed before writing the report.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tora_silent as ts  # noqa: E402
from tora_driver import _ctypes_menu_command_id  # noqa: E402
from tora_problem import (LPConstraint, LPProblem, NetworkProblem,  # noqa: E402
                          QueuingProblem)

MODULE_LP = "Linear Programming"
MODULE_IP = "Integer programming"
MODULE_TRANSPORT = "Transportation model"
MODULE_QUEUING = "Queuing analysis"
MODULE_NETWORK = "Network models"
MODULE_GAME = "Zero-Sum Games"

MODULE_PATHS = [
    ("LP", [MODULE_LP]),
    ("IP", [MODULE_IP]),
    ("Transport", [MODULE_TRANSPORT]),
    ("Queuing", [MODULE_QUEUING]),
    ("Game", [MODULE_GAME]),
    ("Network/Spanning", [MODULE_NETWORK, "Minimal Spanning Tree"]),
    ("Network/Shortest", [MODULE_NETWORK, "Shortest Route"]),
    ("Network/Flow", [MODULE_NETWORK, "Maximal Flow"]),
    ("Project Planning", ["Project Planning"]),
]


def log(*a):
    print("[p3-diag]", *a, flush=True)


def gui_resources(pid):
    """(gdi, user, total-handles) for pid, or (None, None, None)."""
    if sys.platform != "win32":
        return (None, None, None)
    k32 = ctypes.windll.kernel32
    u32 = ctypes.windll.user32
    h = k32.OpenProcess(0x0400, False, pid)  # QUERY_INFORMATION
    if not h:
        return (None, None, None)
    try:
        gdi = u32.GetGuiResources(h, 0)
        user = u32.GetGuiResources(h, 1)
        cnt = ctypes.c_ulong(0)
        ok = k32.GetProcessHandleCount(h, ctypes.byref(cnt))
        return (gdi, user, cnt.value if ok else None)
    finally:
        k32.CloseHandle(h)


def lp_a():
    return LPProblem(title="P0-A", sense="Maximize",
                     var_names=["x", "y"], objective=[3.0, 5.0],
                     constraints=[
                         LPConstraint([1.0, 0.0], "<=", 4.0),
                         LPConstraint([0.0, 2.0], "<=", 12.0),
                         LPConstraint([3.0, 2.0], "<=", 18.0)])


# ---------------------------------------------------------------- menu dump
def dump_menu_tree(w32, main_hwnd, depth=0, hmenu=None, out=None):
    """Recursive live HMENU dump: [{level, index, raw, norm, cmd_id,
    disabled, submenu}]. Never raises."""
    import ctypes
    if out is None:
        out = []
    user32 = w32["user32"]
    try:
        if hmenu is None:
            user32.GetMenu.argtypes = [ctypes.c_void_p]
            user32.GetMenu.restype = ctypes.c_void_p
            hmenu = user32.GetMenu(main_hwnd)
        if not hmenu or depth > 3:
            return out
        user32.GetMenuItemCount.argtypes = [ctypes.c_void_p]
        user32.GetMenuItemCount.restype = ctypes.c_int
        count = user32.GetMenuItemCount(hmenu)
        for i in range(max(0, count or 0)):
            try:
                buf = ctypes.create_unicode_buffer(512)
                n = user32.GetMenuStringW(hmenu, i, buf, 512, 0x400)
                raw = buf.value if n and n > 0 else ""
            except Exception:
                raw = ""
            try:
                sub = user32.GetSubMenu(hmenu, i)
            except Exception:
                sub = None
            try:
                cmd = user32.GetMenuItemID(hmenu, i)
            except Exception:
                cmd = None
            disabled, _st = ts._menu_item_state(w32, hmenu, i)
            out.append({"level": depth, "index": i, "raw": raw,
                        "norm": ts.normalize_menu_caption(raw),
                        "cmd_id": cmd if cmd not in (None, 0xFFFFFFFF)
                        else None,
                        "disabled": bool(disabled),
                        "submenu": bool(sub)})
            if sub:
                dump_menu_tree(w32, main_hwnd, depth + 1, sub, out)
    except Exception as e:  # noqa: BLE001
        out.append({"level": depth, "error": repr(e)})
    return out


# ---------------------------------------------------------------- flash window
_FLASH_CB = None  # keep the WndProc alive
_FLASH_CLASS_REGISTERED = False  # RegisterClassExW once per process


def make_flash_window(w32, title):
    """A small GUI window owned by THIS process (no console needed).

    Returns (hwnd, cleanup_fn) or (None, None). The window is the
    positive-control flash target: SetForegroundWindow on it must
    produce EVENT_SYSTEM_FOREGROUND on the hook.
    """
    global _FLASH_CB, _FLASH_CLASS_REGISTERED
    import ctypes
    from ctypes import wintypes
    user32 = w32["user32"]
    kernel32 = w32["kernel32"]
    try:
        WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

        @WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint,
                     ctypes.c_void_p, ctypes.c_void_p)
        def _wndproc(hwnd, msg, wp, lp):
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        _FLASH_CB = _wndproc
        user32.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                          ctypes.c_void_p, ctypes.c_void_p]
        user32.DefWindowProcW.restype = ctypes.c_long

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint),
                        ("style", ctypes.c_uint),
                        ("lpfnWndProc", ctypes.c_void_p),
                        ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int),
                        ("hInstance", ctypes.c_void_p),
                        ("hIcon", ctypes.c_void_p),
                        ("hCursor", ctypes.c_void_p),
                        ("hbrBackground", ctypes.c_void_p),
                        ("lpszMenuName", ctypes.c_wchar_p),
                        ("lpszClassName", ctypes.c_wchar_p),
                        ("hIconSm", ctypes.c_void_p)]

        kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = ctypes.c_ulong
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "ToraP3Flash"
        if not _FLASH_CLASS_REGISTERED:
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = ctypes.cast(_wndproc, ctypes.c_void_p)
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW.argtypes = [
                ctypes.POINTER(WNDCLASSEXW)]
            user32.RegisterClassExW.restype = wintypes.ATOM
            atom = user32.RegisterClassExW(ctypes.byref(wc))
            if not atom:
                # 1410 = class already exists (another registration
                # in this process); anything else is a real failure.
                err = kernel32.GetLastError()
                if err != 1410:
                    log(f"flash window: RegisterClassExW failed, "
                        f"GetLastError={err}")
                    return None, None
            _FLASH_CLASS_REGISTERED = True
        user32.CreateWindowExW.argtypes = [
            ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p,
            ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p]
        user32.CreateWindowExW.restype = ctypes.c_void_p
        hwnd = user32.CreateWindowExW(
            0, cls_name, title, 0xCF0000, 100, 100, 320, 200,
            None, None, hinst, None)
        if not hwnd:
            log(f"flash window: CreateWindowExW failed, "
                f"GetLastError={kernel32.GetLastError()}")
            return None, None
        user32.ShowWindow(hwnd, 1)  # SW_SHOWNORMAL
        user32.UpdateWindow(hwnd)

        def cleanup():
            try:
                user32.DestroyWindow(hwnd)
            except Exception:
                pass
            # Class unregister happens once, at process exit; a
            # second window in this process reuses the class.

        return hwnd, cleanup
    except Exception as e:  # noqa: BLE001
        log(f"flash window creation failed: {e!r}")
        return None, None

# ---------------------------------------------------------------- stage 2
def _option_button_dump(w32, form_hwnd):
    """Every ThunderRT6OptionButton under the form: hwnd, rel-top,
    enabled, visible, text, BM_GETCHECK. Never raises."""
    import ctypes
    user32 = w32["user32"]
    RECT = w32["RECT"]
    form_rect = ts._w32_rect(user32, RECT, form_hwnd)
    if not form_rect:
        return [], None
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_void_p, ctypes.c_void_p]
    user32.SendMessageW.restype = ctypes.c_void_p
    out = []
    for (ch, cls, t) in ts._descendants_raw(w32, form_hwnd):
        if cls != "ThunderRT6OptionButton":
            continue
        r = ts._w32_rect(user32, RECT, ch)
        if not r:
            continue
        try:
            enabled = bool(user32.IsWindowEnabled(ch))
        except Exception:
            enabled = None
        try:
            visible = bool(user32.IsWindowVisible(ch))
        except Exception:
            visible = None
        try:
            state = user32.SendMessageW(ch, ts.BM_GETCHECK, 0, 0)
        except Exception as e:  # noqa: BLE001
            state = f"error:{e!r}"
        out.append({"hwnd": ch, "rel_top": r[1] - form_rect[1],
                    "rect": r, "enabled": enabled, "visible": visible,
                    "text": t, "bm_getcheck": state})
    return out, form_rect


def _getcheck(w32, hwnd):
    import ctypes
    user32 = w32["user32"]
    user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_void_p, ctypes.c_void_p]
    user32.SendMessageW.restype = ctypes.c_void_p
    return user32.SendMessageW(hwnd, ts.BM_GETCHECK, 0, 0)


def stage2(result_path, workdir, tora_path):
    """Runs ON the hidden desktop: menu dump, Network elect, Option2
    instrumentation. Writes the JSON report. Never raises."""
    rep = {"stage": 2, "menu_dump": [], "menu_match": [],
           "network_elect": {}, "option2": {}, "error": None}
    w32 = ts._win32()
    user32 = w32["user32"]
    driver = None
    proc = None
    try:
        driver = ts.SilentToraDriver(
            tora_path=tora_path, workdir=workdir,
            log=lambda *a: log(*a), strategy="e3-worker")
        proc = subprocess.Popen([tora_path],
                                cwd=os.path.dirname(tora_path))
        driver.proc = proc
        log(f"stage2: tora pid={proc.pid}")
        form = driver._dismiss_splash_raw(w32)
        if not form:
            rep["error"] = "no main form after splash dismiss"
            return rep
        driver._log(f"stage2: main form hwnd={form:#x}")
        main_hwnd = driver._find_form(timeout=5.0)
        if not main_hwnd:
            rep["error"] = "no main form via _find_form"
            return rep

        # ---- B2: live menu dump + exact vs substring match ----
        rep["menu_dump"] = dump_menu_tree(w32, main_hwnd)
        log(f"stage2: menu dump {len(rep['menu_dump'])} items")
        for name, path in MODULE_PATHS:
            exact_id, exact_err = ts._menu_command_id_exact(
                w32, main_hwnd, ["MainMenu"] + path, log=None)
            sub_id, sub_reason, sub_level, _items = \
                _ctypes_menu_command_id(main_hwnd, ["MainMenu"] + path)
            rep["menu_match"].append({
                "name": name, "path": ["MainMenu"] + path,
                "exact_cmd_id": exact_id, "exact_err": exact_err,
                "substring_cmd_id": sub_id,
                "substring_reason": sub_reason,
                "substring_level": sub_level})
            log(f"stage2: match {name}: exact={exact_id} "
                f"err={exact_err!r} substring={sub_id} "
                f"reason={sub_reason!r}")

        # ---- B2: Network elect, mechanism by mechanism ----
        net = {}
        t0 = time.monotonic()
        try:
            method = driver._elect(MODULE_NETWORK, "Minimal Spanning Tree")
            net["elect_spanning"] = {"ok": True, "method": method,
                                     "seconds": round(
                                         time.monotonic() - t0, 3)}
        except Exception as e:  # noqa: BLE001
            net["elect_spanning"] = {"ok": False, "error": repr(e),
                                     "seconds": round(
                                         time.monotonic() - t0, 3)}
        log(f"stage2: network elect: {net['elect_spanning']}")
        rep["network_elect"] = net
    except Exception as e:  # noqa: BLE001
        rep["error"] = f"stage2 crashed: {e!r}"
        import traceback
        rep["traceback"] = traceback.format_exc()
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
    # ---- B1: fresh TORA, LP elect, instrumented Option2 ----
    proc2 = None
    o2 = {}
    try:
        driver2 = ts.SilentToraDriver(
            tora_path=tora_path, workdir=workdir,
            log=lambda *a: log(*a), strategy="e3-worker")
        proc2 = subprocess.Popen([tora_path],
                                 cwd=os.path.dirname(tora_path))
        driver2.proc = proc2
        log(f"stage2: tora#2 pid={proc2.pid}")
        form2 = driver2._dismiss_splash_raw(w32)
        if not form2:
            o2["error"] = "no main form (tora#2)"
            rep["option2"] = o2
            return rep
        main2 = driver2._find_form(timeout=5.0)
        o2 = {"tora_pid": proc2.pid, "form_hwnd": main2}
        t0 = time.monotonic()
        try:
            method = driver2._elect(MODULE_LP, None)
            o2["elect_lp"] = {"ok": True, "method": method,
                              "seconds": round(time.monotonic() - t0, 3)}
        except Exception as e:  # noqa: BLE001
            o2["elect_lp"] = {"ok": False, "error": repr(e),
                              "seconds": round(time.monotonic() - t0, 3)}
            rep["option2"] = o2
            return rep
        log(f"stage2: LP elect ok via {o2['elect_lp']['method']}")
        # Full button dump BEFORE the click.
        buttons, form_rect = _option_button_dump(w32, main2)
        o2["buttons_before"] = buttons
        o2["form_rect"] = form_rect
        near = [b for b in buttons
                if abs(b["rel_top"] - 262) <= 20]
        o2["near_262_count"] = len(near)
        o2["near_262"] = near
        log(f"stage2: {len(buttons)} option buttons, "
            f"{len(near)} near rel-top 262")
        if not near:
            o2["error"] = "no option button near rel-top 262"
            rep["option2"] = o2
            return rep
        # The fix-round pick: smallest dist, first enabled.
        near_sorted = sorted(near, key=lambda b: abs(b["rel_top"] - 262))
        pick = None
        for b in near_sorted:
            if b["enabled"]:
                pick = b
                break
        if pick is None:
            pick = near_sorted[0]
        o2["pick"] = pick
        o2["pick_getcheck_before"] = _getcheck(w32, pick["hwnd"])
        # Sibling states before the click.
        o2["siblings_before"] = {
            f"{b['hwnd']:#x}": b["bm_getcheck"] for b in buttons}
        # (a) PostMessage BM_CLICK (the production mechanism),
        # then poll BM_GETCHECK for 5 s exactly like
        # _wait_option2_ready does.
        user32.PostMessageW(pick["hwnd"], ts.BM_CLICK, 0, 0)
        log(f"stage2: PostMessage BM_CLICK hwnd={pick['hwnd']:#x}")
        poll_a = []
        t_end = time.monotonic() + 5.0
        while time.monotonic() < t_end:
            st = _getcheck(w32, pick["hwnd"])
            poll_a.append({"t": round(time.monotonic() - t0, 2),
                           "state": st})
            if st == ts.BST_CHECKED:
                break
            time.sleep(0.1)
        o2["post_click_poll"] = poll_a
        o2["post_click_checked"] = bool(
            poll_a and poll_a[-1]["state"] == ts.BST_CHECKED)
        sibs_a, _ = _option_button_dump(w32, main2)
        o2["siblings_after_post"] = {
            f"{b['hwnd']:#x}": b["bm_getcheck"] for b in sibs_a}
        log(f"stage2: PostMessage poll: "
            f"{len(poll_a)} reads, checked={o2['post_click_checked']}, "
            f"states={[p['state'] for p in poll_a[:8]]}...")
        # (b) SendMessage BM_CLICK (synchronous) on the same
        # control, then poll again for 3 s.
        if not o2["post_click_checked"]:
            import ctypes as _ct
            user32.SendMessageW.argtypes = [
                _ct.c_void_p, _ct.c_uint, _ct.c_void_p, _ct.c_void_p]
            user32.SendMessageW.restype = _ct.c_void_p
            sm = user32.SendMessageW(pick["hwnd"], ts.BM_CLICK, 0, 0)
            o2["send_click_return"] = sm
            log(f"stage2: SendMessage BM_CLICK returned {sm!r}")
            poll_b = []
            t_end = time.monotonic() + 3.0
            while time.monotonic() < t_end:
                st = _getcheck(w32, pick["hwnd"])
                poll_b.append({"t": round(time.monotonic() - t0, 2),
                               "state": st})
                if st == ts.BST_CHECKED:
                    break
                time.sleep(0.1)
            o2["send_click_poll"] = poll_b
            o2["send_click_checked"] = bool(
                poll_b and poll_b[-1]["state"] == ts.BST_CHECKED)
            sibs_b, _ = _option_button_dump(w32, main2)
            o2["siblings_after_send"] = {
                f"{b['hwnd']:#x}": b["bm_getcheck"] for b in sibs_b}
            log(f"stage2: SendMessage poll: {len(poll_b)} reads, "
                f"checked={o2['send_click_checked']}")
        # Form header / model text after the click(s).
        labels = []
        for (h, cls, t) in ts._descendants_raw(w32, main2):
            if cls in ("ThunderRT6Label", "ThunderRT6Frame"):
                labels.append({"hwnd": h, "class": cls, "text": t})
        o2["labels"] = labels[:40]
        o2["form_title"] = ts._w32_text(user32, main2)
        o2["form_rect_after"] = ts._w32_rect(user32, w32["RECT"], main2)
        rep["option2"] = o2
    except Exception as e:  # noqa: BLE001
        # Preserve the partial record (elect outcome, button dump)
        # — run 2 lost it by overwriting with a fresh dict.
        o2["error"] = f"crashed: {e!r}"
        import traceback
        o2["traceback"] = traceback.format_exc()
        rep["option2"] = o2
    finally:
        if proc2 is not None:
            try:
                proc2.terminate()
                proc2.wait(timeout=5)
            except Exception:
                try:
                    proc2.kill()
                except Exception:
                    pass
    # NOTE (round 3, run 46951641249): the solve-popup section used
    # to run here, in-process — its default solve died at
    # dialog-commit (all four commit mechanisms failed) while the
    # same flow succeeds in a fresh e3 worker. It now runs in its
    # own fresh worker process, spawned by stage1 (see below).
    try:
        with open(result_path, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2, default=str)
    except Exception as e:  # noqa: BLE001
        log(f"stage2: could not write {result_path}: {e!r}")
    return rep


# ------------------------------------------------------- solve-popup (round 3)
def _uia_menu_names(driver, popup_hwnd):
    """UIA MenuItem names under the popup (what .invoke() can see).

    Records the raw UIA names plus whether the EXACT title and the
    visible driver's title_re exist — the invoke step's
    precondition, tested directly instead of inferred from its
    failure log line. Never raises.
    """
    out = {"popup": [], "exact_title_exists": None,
           "regex_title_exists": None, "error": None}
    try:
        app = driver._uia()
        pop = app.window(handle=popup_hwnd)
        try:
            for d in pop.descendants(control_type="MenuItem"):
                try:
                    out["popup"].append(d.element_info.name)
                except Exception:
                    pass
        except Exception as e:  # noqa: BLE001
            out["error"] = f"descendants: {e!r}"
        for key, kw in (("exact_title_exists",
                         {"title": "Solve Problem"}),
                        ("regex_title_exists",
                         {"title_re": ".*Solve Problem.*"})):
            try:
                out[key] = bool(pop.child_window(
                    control_type="MenuItem", found_index=0,
                    **kw).exists(timeout=0))
            except Exception as e:  # noqa: BLE001
                out[key] = f"error:{e!r}"
    except Exception as e:  # noqa: BLE001
        out["error"] = repr(e)
    return out


def _solve_popup_paths(workdir):
    """Absolute paths for the solve-popup section (round 3).

    The driver passes problem_path VERBATIM to the Open dialog
    (WM_SETTEXT + read-back); a relative path resolves against
    TORA's cwd (C:\\tora-test), where the file does not exist, so
    the dialog disables Open (UIA 0x80040200 ELEMENTNOTENABLED)
    and all four commit mechanisms fail — runs 46951641249 and
    46953069067 both died at dialog-commit this way while
    stage1's full solves (abspath problem paths) reached
    solve-problem. The printer port name is the txt path too, so
    a relative workdir also fails Add-PrinterPort. One abspath
    at the top covers every derived path.
    """
    wd = os.path.abspath(workdir)
    return {"workdir": wd,
            "lp": os.path.join(wd, "p3-solve-lp.txt"),
            "mst": os.path.join(wd, "p3-solve-mst.txt"),
            "queue": os.path.join(wd, "p3-solve-queue.txt"),
            "default": os.path.join(wd, "p3-solve-default")}


def _stage1_solve_workdir(workdir, i):
    """Absolute per-solve workdir for stage1's full solves.

    Same relative-path class as _solve_popup_paths (round 3):
    _setup_file_printer_sync embeds workdir/tora-out.txt VERBATIM
    as the printer port name, so a relative workdir makes
    Add-PrinterPort fail at the print step — runs 46957585558's
    stage1 solves 1-2 died exactly there while the absolute-
    workdir proofs printed fine. (The problem path was already
    abspath; only the workdir was relative.)
    """
    return os.path.abspath(os.path.join(workdir, f"p3-diag-solve{i}"))


def stage2_solve_popup(workdir, tora_path):
    """FIX ROUND 3 diagnosis: dump the live SOLVE popup, then test
    each menu mechanism in isolation.

    Runs ON the hidden desktop (stage-2 worker). (1) A full blind
    LP solve with the DEFAULT chain, with _menu_pick monkeypatched
    to dump the popup the first time "Solve Problem" is picked:
    every item's position / raw caption / ID / state, exact-vs-
    substring resolution, popup_menu_command_id, the live Down
    count, the pre-highlight state, _find_popup_with_item's
    verdict, and the UIA MenuItem names. (2) If the default chain
    fails at solve-problem, one full blind solve per pure
    mechanism arm (p2, p1, m1, m2, o2) — each is a fresh TORA, so
    a mechanism's verdict is clean. (3) With the first winning
    mechanism, one LP + one Network (MST 4, length 6.0) + one
    Queuing (M/M/1, Ls 2.0) full blind solve as proof the fix is
    not LP-specific. Never raises (records the error instead).
    """
    rep = {"dump": None, "resolution": {}, "uia": {},
           "default_chain": {}, "mech_arms": [],
           "proof_solves": {}, "error": None}
    try:
        # Absolute paths (see _solve_popup_paths): a relative
        # problem path dies at dialog-commit (runs 46951641249,
        # 46953069067) because the Open dialog resolves it against
        # TORA's cwd. Rebind workdir once; every join below is
        # then absolute, including the per-arm/per-proof workdirs.
        paths = _solve_popup_paths(workdir)
        workdir = paths["workdir"]
        lp_path = paths["lp"]
        lp_a().to_file(lp_path)
        mst_path = paths["mst"]
        NetworkProblem(
            title="MST 4", subtype="mst",
            weights=[[0.0, 1.0, 4.0, 3.0],
                     [1.0, 0.0, 2.0, 5.0],
                     [4.0, 2.0, 0.0, 6.0],
                     [3.0, 5.0, 6.0, 0.0]]).to_file(mst_path)
        q_path = paths["queue"]
        QueuingProblem(
            title="Queue M/M/1",
            scenarios=[[2.0, 3.0, 1, "infinity",
                        "infinity"]]).to_file(q_path)

        # ---- (1) default chain, dump on first Solve Problem pick --
        logs: list[str] = []

        def collect(*a):
            logs.append(" ".join(str(x) for x in a))

        wd0 = paths["default"]
        os.makedirs(wd0, exist_ok=True)
        drv = ts.SilentToraDriver(
            tora_path=tora_path, workdir=wd0, log=collect,
            strategy="e3-worker")
        dumped = {"done": False}
        orig_pick = drv._menu_pick

        def patched_pick(popup_hwnd, owner_hwnd, target, done_fn,
                         step):
            if target == "Solve Problem" and not dumped["done"]:
                dumped["done"] = True
                w32 = drv._w32ctx()
                try:
                    items = ts.menu_dump(w32, popup_hwnd, log=None)
                    rep["dump"] = items
                    texts = [it.get("text", "") for it in items]
                    want, err = ts.menu_find_unique(
                        items, "Solve Problem")
                    rep["resolution"]["exact_unique"] = {
                        "id": want["id"] if want else None,
                        "index": want["index"] if want else None,
                        "flags": want["flags"] if want else None,
                        "error": err}
                    rep["resolution"]["raw_strip_hits"] = [
                        i for i, t in enumerate(texts)
                        if t.strip() == "Solve Problem"]
                    rep["resolution"]["substring_hits"] = [
                        i for i, t in enumerate(texts)
                        if "Solve Problem" in t]
                    rep["resolution"]["normalized_substring_hits"] = [
                        i for i, t in enumerate(texts)
                        if "solve problem" in
                        ts.normalize_menu_caption(t).lower()]
                    cid, _items = ts.popup_menu_command_id(
                        w32, popup_hwnd, "Solve Problem")
                    rep["resolution"]["popup_menu_command_id"] = cid
                    try:
                        rep["resolution"]["arrows_count"] = \
                            drv._menu_arrows_count(popup_hwnd,
                                                   "Solve Problem")
                    except Exception as e:  # noqa: BLE001
                        rep["resolution"]["arrows_count"] = \
                            f"error:{e!r}"
                    try:
                        hmenu = items[0]["hmenu"] if items else None
                        rep["resolution"]["highlighted_index"] = \
                            ts._menu_highlighted_index(
                                w32, hmenu, len(items)) \
                            if hmenu else None
                    except Exception as e:  # noqa: BLE001
                        rep["resolution"]["highlighted_index"] = \
                            f"error:{e!r}"
                    try:
                        found = drv._find_popup_with_item(
                            "Solve Problem", timeout=0.5)
                        rep["resolution"]["find_popup_with_item"] = \
                            found
                    except Exception as e:  # noqa: BLE001
                        rep["resolution"]["find_popup_with_item"] = \
                            f"error:{e!r}"
                    try:
                        pops = [h for h, _t, c in ts._enum_top_raw(
                            w32, drv.proc.pid) if c == "#32768"]
                        rep["resolution"]["popup_count"] = len(pops)
                        rep["resolution"]["popup_hwnds"] = pops
                    except Exception as e:  # noqa: BLE001
                        rep["resolution"]["popup_count"] = \
                            f"error:{e!r}"
                    rep["uia"] = _uia_menu_names(drv, popup_hwnd)
                    log("stage2: SOLVE popup dumped: "
                        f"{len(items)} items")
                except Exception as e:  # noqa: BLE001
                    rep["resolution"]["dump_error"] = repr(e)
                    import traceback
                    rep["resolution"]["dump_traceback"] = \
                        traceback.format_exc()
            return orig_pick(popup_hwnd, owner_hwnd, target, done_fn,
                             step)

        drv._menu_pick = patched_pick
        t0 = time.monotonic()
        try:
            parsed = drv.solve(lp_path, module=MODULE_LP,
                               solve_mode="lp", fallback_visible=False)
            rep["default_chain"] = {
                "ok": True, "seconds": round(time.monotonic() - t0, 2),
                "parsed": parsed}
        except Exception as e:  # noqa: BLE001
            rep["default_chain"] = {
                "ok": False, "seconds": round(time.monotonic() - t0, 2),
                "error": repr(e)}
        rep["default_chain"]["solve_problem_logs"] = [
            ln for ln in logs if "Solve Problem" in ln]
        # Full log, not just the tail: run 46951641249's default
        # solve died at dialog-commit and the tail alone hid the
        # dialog-fill lines.
        rep["default_chain"]["log"] = logs
        log(f"stage2: default chain: {rep['default_chain']['ok']} "
            f"in {rep['default_chain']['seconds']}s "
            f"err={rep['default_chain'].get('error', '')[:120]}")

        # ---- (2) pure-mechanism arms (only if default failed) -----
        default_err = rep["default_chain"].get("error", "")
        need_arms = (not rep["default_chain"]["ok"]
                     and "solve-problem" in default_err)
        winner = None
        if rep["default_chain"]["ok"]:
            winner = None  # default works; proofs use menu_mech=None
            log("stage2: default chain solved; no mech arms needed")
        elif not need_arms:
            log("stage2: default failed elsewhere than "
                "solve-problem; no mech arms run")
        else:
            for mech in ("p2", "p1", "m1", "m2", "o2"):
                arm_logs: list[str] = []
                wd = os.path.join(workdir, f"p3-solve-{mech}")
                os.makedirs(wd, exist_ok=True)

                def arm_collect(*a, _l=arm_logs):
                    _l.append(" ".join(str(x) for x in a))

                d = ts.SilentToraDriver(
                    tora_path=tora_path, workdir=wd, log=arm_collect,
                    strategy="e3-worker", menu_mech=mech)
                t0 = time.monotonic()
                try:
                    parsed = d.solve(lp_path, module=MODULE_LP,
                                     solve_mode="lp",
                                     fallback_visible=False)
                    arm = {"mech": mech, "ok": True,
                           "seconds": round(time.monotonic() - t0, 2),
                           "parsed": parsed,
                           "passed_solve_problem": True}
                    if winner is None:
                        winner = mech
                except Exception as e:  # noqa: BLE001
                    err = repr(e)
                    arm = {"mech": mech, "ok": False,
                           "seconds": round(time.monotonic() - t0, 2),
                           "error": err,
                           "passed_solve_problem":
                               "solve-problem" not in err}
                arm["solve_problem_logs"] = [
                    ln for ln in arm_logs if "Solve Problem" in ln]
                rep["mech_arms"].append(arm)
                log(f"stage2: mech {mech}: ok={arm['ok']} "
                    f"passed_sp={arm['passed_solve_problem']} "
                    f"{arm['seconds']}s "
                    f"err={arm.get('error', '')[:120]}")

        # ---- (3) proof solves with the winning mechanism ----------
        if rep["default_chain"]["ok"] or winner is not None:
            cases = [
                # P0-A optimum is 36.0 at (2,6) — NOT 21: vertices
                # (4,3)=27, (2,6)=36, (0,6)=30; run 46955545953
                # returned 36.0 with dual objective 36.0 (strong
                # duality). The old "z=21" was a different problem.
                ("lp", lp_path, MODULE_LP, "lp", None, 36.0),
                ("mst", mst_path, MODULE_NETWORK, "network",
                 "Minimal Spanning Tree", 6.0),
                ("queue", q_path, MODULE_QUEUING, "queuing", None, 2.0),
            ]
            for tag, path, module, mode, sub, expected in cases:
                wd = os.path.join(workdir, f"p3-proof-{tag}")
                os.makedirs(wd, exist_ok=True)
                d = ts.SilentToraDriver(
                    tora_path=tora_path, workdir=wd,
                    log=lambda *a: None, strategy="e3-worker",
                    menu_mech=winner)
                t0 = time.monotonic()
                try:
                    parsed = d.solve(path, module=module,
                                     solve_mode=mode, submodule=sub,
                                     fallback_visible=False)
                    rep["proof_solves"][tag] = {
                        "ok": True,
                        "seconds": round(time.monotonic() - t0, 2),
                        "parsed": parsed, "expected": expected}
                except Exception as e:  # noqa: BLE001
                    rep["proof_solves"][tag] = {
                        "ok": False,
                        "seconds": round(time.monotonic() - t0, 2),
                        "error": repr(e), "expected": expected}
                pr = rep["proof_solves"][tag]
                log(f"stage2: proof {tag}: ok={pr['ok']} "
                    f"{pr['seconds']}s "
                    f"err={pr.get('error', '')[:120]}")
    except Exception as e:  # noqa: BLE001
        rep["error"] = f"stage2_solve_popup crashed: {e!r}"
        import traceback
        rep["traceback"] = traceback.format_exc()
    return rep


# ---------------------------------------------------------------- stage 1
def stage1_handles(w32, workdir, tora_path):
    """Per-phase USER/GDI/total handle deltas in THIS process."""
    pid = os.getpid()
    rep = {"pid": pid, "phases": {}}
    base = gui_resources(pid)
    rep["baseline"] = base
    log(f"stage1: handle baseline gdi/user/total={base}")

    def phase(name, fn):
        before = gui_resources(pid)
        fn()
        after = gui_resources(pid)
        d = tuple((a - b) if (a is not None and b is not None) else None
                  for b, a in zip(before, after))
        rep["phases"][name] = {"before": before, "after": after,
                               "delta": d}
        log(f"stage1: handles {name}: {before} -> {after} "
            f"delta={d}")
        return d

    # (a) WinEvent detector start/stop x20.
    def _det_cycle():
        det = ts.WinEventStealDetector(w32)
        det.start()
        det.stop()

    phase("detector_start_stop_x20",
          lambda: [_det_cycle() for _ in range(20)])
    # (b) Hidden desktop create/close x20.
    def _desk_cycle():
        h = ts.create_hidden_desktop(w32)
        if h:
            ts.close_hidden_desktop(w32, h)

    phase("desktop_create_close_x20",
          lambda: [_desk_cycle() for _ in range(20)])
    # (c) FocusSampler start/stop x20.
    def _sampler_cycle():
        s = ts.FocusSampler(w32, user_hwnd=None)
        s.start()
        time.sleep(0.05)
        s.stop()

    phase("sampler_start_stop_x20",
          lambda: [_sampler_cycle() for _ in range(20)])
    # (d) Full silent solves x3 through the DEFAULT chain — the
    # fix verification for round 3 (they used to die at
    # solve-problem; a solve that gets past it and prints is the
    # proof). NOTE (probe bug, run 46943367814): the per-solve
    # workdir must exist BEFORE solve_silent — the worker writes
    # its result JSON there and FileNotFoundError aborts it with
    # no result file. NOTE (probe bug, run 46957585558): the
    # workdir must be ABSOLUTE — the printer port name is the
    # workdir-relative txt path, and a relative port name fails
    # Add-PrinterPort at the print step.
    prob_path = os.path.abspath(os.path.join(workdir, "p3-diag-lp.txt"))
    lp_a().to_file(prob_path)
    solves = []
    for i in range(3):
        solve_wd = _stage1_solve_workdir(workdir, i)
        os.makedirs(solve_wd, exist_ok=True)
        before = gui_resources(pid)
        t0 = time.monotonic()
        try:
            ts.solve_silent(prob_path, module=MODULE_LP,
                            solve_mode="lp", tora_path=tora_path,
                            workdir=solve_wd,
                            strategy="e3", user_hwnd=None,
                            fallback_visible=False)
            err = None
        except Exception as e:  # noqa: BLE001
            err = repr(e)
        after = gui_resources(pid)
        d = tuple((a - b) if (a is not None and b is not None) else None
                  for b, a in zip(before, after))
        solves.append({"i": i, "seconds": round(time.monotonic() - t0, 2),
                       "error": (err or "")[:200],
                       "before": before, "after": after, "delta": d})
        log(f"stage1: solve {i}: {round(time.monotonic() - t0, 2)}s "
            f"delta={d} err={(err or '')[:120]}")
    rep["phases"]["full_solves_x3"] = solves
    # (e) Bisection: spawn a TRIVIAL worker on the hidden desktop
    # (no TORA, no solve) x5 — isolates CreateProcessW-on-desktop
    # + wait + CloseHandle + CloseDesktop from the solve itself.
    def _trivial_worker_cycle():
        h = ts.create_hidden_desktop(w32)
        if not h:
            return
        try:
            cmd = subprocess.list2cmdline(
                [sys.executable, "-c", "import time; time.sleep(1)"])
            created = ts._create_process_on_desktop(
                w32, cmd, ts.HIDDEN_DESKTOP_NAME)
            if created is None:
                return
            hproc, _ht, _wpid = created
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if ts._process_exited(w32, hproc):
                    break
                time.sleep(0.2)
            try:
                w32["kernel32"].CloseHandle(hproc)
            except Exception:
                pass
        finally:
            ts.close_hidden_desktop(w32, h)

    phase("trivial_worker_spawn_x5",
          lambda: [_trivial_worker_cycle() for _ in range(5)])
    # (f) Bisection: LONG-LIVED detector (5 s alive, pump running)
    # x3 — the x20 cycle above never lets the pump thread run long.
    def _det_long():
        det = ts.WinEventStealDetector(w32)
        det.start()
        time.sleep(5)
        det.stop()

    phase("detector_longlived_5s_x3",
          lambda: [_det_long() for _ in range(3)])
    # (g) Bisection: LONG-LIVED sampler (5 s sampling) x3.
    def _sampler_long():
        s = ts.FocusSampler(w32, user_hwnd=None)
        s.start()
        time.sleep(5)
        s.stop()

    phase("sampler_longlived_5s_x3",
          lambda: [_sampler_long() for _ in range(3)])
    # (h) Bisection: DRIVER CONSTRUCTION x5 (fresh workdir each
    # time, like a solve — starts one printer warm-up flight per
    # driver). Settle 10 s so the warm-up threads finish before
    # the after-measurement.
    def _driver_construct():
        for i in range(5):
            wd = os.path.join(workdir, f"p3-diag-drv{i}")
            os.makedirs(wd, exist_ok=True)
            drv = ts.SilentToraDriver(
                tora_path=tora_path, workdir=wd,
                log=lambda *a: None, strategy="e3")
            del drv
        time.sleep(10)

    phase("driver_construct_x5", _driver_construct)
    # (i) Bisection: KILL-TREE x5 (spawn a dummy sleeper, kill via
    # the bridge's own _kill_process_tree, like the blind-failure
    # path does). taskkill + OpenProcess polling per cycle.
    def _kill_cycle():
        for _ in range(5):
            p = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"])
            ts._kill_process_tree(p.pid, log=lambda *a: None)
            try:
                p.wait(timeout=10)
            except Exception:
                pass

    phase("kill_tree_x5", _kill_cycle)
    rep["end"] = gui_resources(pid)
    return rep


def stage1_winevent(w32):
    """Flash a self-created GUI window; check the hook sees it.

    Two detectors: one with the pid set BEFORE the flashes (the
    CLI's configuration), one with the pid set only AFTER (the
    lazy-classification check — events recorded while the pid was
    unknown must still classify at stop()).
    """
    import ctypes
    user32 = w32["user32"]
    rep = {"detectors": {}, "flashes": [], "error": None}
    flash_hwnd, flash_cleanup = make_flash_window(w32, "TORA P3 flash")
    other_hwnd, other_cleanup = make_flash_window(w32, "TORA P3 other")
    if not flash_hwnd or not other_hwnd:
        rep["error"] = "could not create flash windows"
        return rep
    try:
        det_early = ts.WinEventStealDetector(w32)
        det_early.set_pids({os.getpid()})
        det_late = ts.WinEventStealDetector(w32)
        det_late.set_pids(set())
        ok_early = det_early.start()
        ok_late = det_late.start()
        rep["detectors"]["early_started"] = ok_early
        rep["detectors"]["late_started"] = ok_late
        log(f"stage1: detectors started early={ok_early} late={ok_late}")
        time.sleep(0.3)
        # Establish foreground ownership on the "other" window first.
        user32.SetForegroundWindow(other_hwnd)
        time.sleep(0.3)
        for dur in (0.02, 0.04, 2.0):
            before_fg = user32.GetForegroundWindow()
            rc = user32.SetForegroundWindow(flash_hwnd)
            time.sleep(0.05)
            fg_now = user32.GetForegroundWindow()
            performed = bool(rc) and fg_now == flash_hwnd
            time.sleep(max(0.0, dur - 0.05))
            back = before_fg or other_hwnd
            user32.SetForegroundWindow(back)
            # P3: 1.2 s, not 0.5 s — record_event dedupes identical
            # (event, hwnd) repeats within 1 s, so flashes 0.5 s
            # apart collapse into one record.
            time.sleep(1.2)  # let the hook pump deliver
            rep["flashes"].append({
                "duration_s": dur, "setforeground_rc": bool(rc),
                "fg_became_flash": fg_now == flash_hwnd,
                "performed": performed,
                "fg_before": before_fg, "fg_after_flash": fg_now})
            log(f"stage1: flash {dur * 1000:.0f} ms performed="
                f"{performed} rc={bool(rc)} fg={fg_now == flash_hwnd}")
        # Lazy check: the late detector learns the pid only now.
        det_late.set_pids({os.getpid()})
        summ_early = det_early.stop()
        summ_late = det_late.stop()
        rep["detectors"]["early"] = summ_early
        rep["detectors"]["late"] = summ_late
        rep["detectors"]["early_raw"] = det_early.raw_events
        rep["detectors"]["late_raw"] = det_late.raw_events
        log(f"stage1: early detector: "
            f"{summ_early.get('steal_count_winevent')} steals, "
            f"{summ_early.get('flash_count')} flashes, "
            f"{summ_early.get('events')} raw events")
        log(f"stage1: late detector: "
            f"{summ_late.get('steal_count_winevent')} steals, "
            f"{summ_late.get('flash_count')} flashes, "
            f"{summ_late.get('events')} raw events")
    except Exception as e:  # noqa: BLE001
        rep["error"] = f"winevent phase crashed: {e!r}"
        import traceback
        rep["traceback"] = traceback.format_exc()
    finally:
        if flash_cleanup:
            flash_cleanup()
        if other_cleanup:
            other_cleanup()
    return rep


def stage1(outdir, tora_path):
    os.makedirs(outdir, exist_ok=True)
    workdir = os.path.join(outdir, "work")
    os.makedirs(workdir, exist_ok=True)
    rep = {"stage": 1, "handles": {}, "winevent": {}, "stage2": {}}
    if sys.platform != "win32":
        rep["error"] = "Windows-only probe"
        return rep
    w32 = ts._win32()
    rep["handles"] = stage1_handles(w32, workdir, tora_path)
    rep["winevent"] = stage1_winevent(w32)
    # ---- stage 2 on the hidden desktop ----
    result2 = os.path.join(outdir, "p3-diag-stage2.json")
    hdesk = ts.create_hidden_desktop(w32, log=lambda *a: log(*a))
    if not hdesk:
        rep["stage2"] = {"error": "CreateDesktop failed"}
        return rep
    try:
        cmd = (f"{sys.executable} {os.path.join(HERE, 'probe_p3_diag.py')} "
               f"--worker --result \"{result2}\" "
               f"--workdir \"{workdir}\" --tora-path \"{tora_path}\"")
        created = ts._create_process_on_desktop(
            w32, cmd, ts.HIDDEN_DESKTOP_NAME, log=lambda *a: log(*a))
        if created is None:
            rep["stage2"] = {"error": "CreateProcessW failed"}
            return rep
        hproc, _hthread, worker_pid = created
        log(f"stage1: stage2 worker pid={worker_pid}")
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            if os.path.exists(result2):
                break
            if ts._process_exited(w32, hproc) and not os.path.exists(
                    result2):
                rep["stage2"] = {"error": "worker exited, no result"}
                break
            time.sleep(0.5)
        else:
            rep["stage2"] = {"error": "worker timed out (300 s)"}
        try:
            w32["kernel32"].CloseHandle(hproc)
        except Exception:
            pass
        if os.path.exists(result2):
            with open(result2, encoding="utf-8") as f:
                rep["stage2"] = json.load(f)
        # ---- ROUND 3: solve-popup worker (FRESH process) ----
        # Runs stage2_solve_popup in its own process on the hidden
        # desktop: the in-process call (run 46951641249) died at
        # dialog-commit with all four commit mechanisms failing
        # while the same flow succeeds in a fresh e3 worker, so
        # the diagnosis now runs under exactly the same conditions
        # as stage1's full solves.
        result3 = os.path.join(outdir, "p3-diag-solve-popup.json")
        cmd3 = (f"{sys.executable} {os.path.join(HERE, 'probe_p3_diag.py')} "
                f"--solve-popup --result \"{result3}\" "
                f"--workdir \"{workdir}\" --tora-path \"{tora_path}\"")
        created3 = ts._create_process_on_desktop(
            w32, cmd3, ts.HIDDEN_DESKTOP_NAME, log=lambda *a: log(*a))
        if created3 is None:
            rep["stage2"]["solve_popup"] = {
                "error": "solve-popup CreateProcessW failed"}
        else:
            hproc3, _ht3, wpid3 = created3
            log(f"stage1: solve-popup worker pid={wpid3}")
            status3 = None
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                if os.path.exists(result3):
                    status3 = "done"
                    break
                if ts._process_exited(w32, hproc3):
                    status3 = "worker exited, no result"
                    break
                time.sleep(0.5)
            else:
                status3 = "worker timed out (600 s)"
            try:
                w32["kernel32"].CloseHandle(hproc3)
            except Exception:
                pass
            if os.path.exists(result3):
                with open(result3, encoding="utf-8") as f:
                    rep["stage2"]["solve_popup"] = json.load(f)
            else:
                rep["stage2"]["solve_popup"] = {"error": status3}
    finally:
        ts.close_hidden_desktop(w32, hdesk, log=lambda *a: log(*a))
    return rep


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--outdir", default=None)
    p.add_argument("--tora-path", required=True)
    p.add_argument("--worker", action="store_true")
    p.add_argument("--solve-popup", action="store_true")
    p.add_argument("--result", default=None)
    p.add_argument("--workdir", default=None)
    ns = p.parse_args(argv)
    if ns.solve_popup:
        # Fresh process ON the hidden desktop; the JSON file is the
        # report (stdout goes to the launcher's pipes, invisible).
        if not ns.result or not ns.workdir:
            p.error("--solve-popup needs --result and --workdir")
        rep = stage2_solve_popup(ns.workdir, ns.tora_path)
        with open(ns.result, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2, default=str)
        return 0
    if ns.worker:
        # Runs ON the hidden desktop; stdout goes to the launcher's
        # pipes (invisible) — the JSON file is the report.
        # (--outdir is a stage-1-only argument; requiring it here
        # killed run 46943367814's stage-2 worker at argparse.)
        rep = stage2(ns.result, ns.workdir, ns.tora_path)
        return 0
    if sys.platform != "win32":
        print("p3-diag is Windows-only")
        return 2
    if not ns.outdir:
        p.error("--outdir is required (stage-1 mode)")
    os.makedirs(ns.outdir, exist_ok=True)
    rep = stage1(ns.outdir, ns.tora_path)
    out = os.path.join(ns.outdir, "p3-diag-result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2, default=str)
    print(f"[p3-diag] report: {out}")
    # Human-readable digest on stdout.
    try:
        h = rep.get("handles", {}).get("phases", {})
        for name, ph in h.items():
            if isinstance(ph, dict) and "delta" in ph:
                print(f"[p3-diag] handles {name}: delta={ph['delta']}")
        w = rep.get("winevent", {})
        for key in ("early", "late"):
            s = w.get("detectors", {}).get(key, {})
            print(f"[p3-diag] winevent {key}: "
                  f"steals={s.get('steal_count_winevent')} "
                  f"flashes={s.get('flash_count')} "
                  f"raw={s.get('events')}")
        for m in rep.get("stage2", {}).get("menu_match", []):
            print(f"[p3-diag] menu {m['name']}: exact={m['exact_cmd_id']} "
                  f"err={m['exact_err']!r} substring={m['substring_cmd_id']} "
                  f"({m['substring_reason']})")
        o2 = rep.get("stage2", {}).get("option2", {})
        print(f"[p3-diag] option2: near262={o2.get('near_262_count')} "
              f"post_checked={o2.get('post_click_checked')} "
              f"send_checked={o2.get('send_click_checked')}")
        sp = rep.get("stage2", {}).get("solve_popup", {})
        if sp:
            dflt = sp.get("default_chain", {})
            print(f"[p3-diag] solve-popup: dump="
                  f"{None if sp.get('dump') is None else len(sp['dump'])} "
                  f"default_ok={dflt.get('ok')} "
                  f"arms={[(a['mech'], a['ok'], a.get('passed_solve_problem')) for a in sp.get('mech_arms', [])]} "
                  f"proofs={ {k: v.get('ok') for k, v in sp.get('proof_solves', {}).items()} }")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
