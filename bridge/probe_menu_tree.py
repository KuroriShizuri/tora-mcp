#!/usr/bin/env python3
"""TORA menu-tree diagnostic probe (Windows runner only).

Round-5 finding: the ctypes WM_COMMAND walk matches "MainMenu" ->
"Linear Programming" by string, but GetSubMenu returns NULL for the
module item -- the module items are LEAF commands in the HMENU, so
the second-level popup ("Select Existing File") is NOT a Win32
submenu of the menu bar. This probe dumps the FULL menu tree
(every top-level item incl. hidden ones, every submenu, every
command id) and runs two decisive experiments:

  E1: post WM_COMMAND with the module item's own command id and
      watch whether the second popup appears (UIA "Select Existing
      File" becomes findable). If yes, Path A can be: post module
      id -> UIA-click the popup item.
  E2: if any (hidden) top-level menu holds "Select Existing File"
      as a leaf, post ITS command id directly and watch whether
      the Open dialog appears. If yes, Path A can skip both
      popups entirely.

Outcome: bridge/experiments/menu-tree/RESULTS.json with the tree +
experiment results. Exit 0 when the tree was dumped; the
experiments are recorded, not asserted (diagnostic, not a gate).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tora_driver import (  # noqa: E402
    MAIN_MENU_TITLE,
    ToraDriver,
    _ctypes_menu_command_id,
    _norm_win32_title,
)

OUTDIR = os.path.join(HERE, "experiments", "menu-tree")
RESULTS_JSON = os.path.join(OUTDIR, "RESULTS.json")

MF_BYPOSITION = 0x400


def setup_user32():
    """ctypes user32 with explicit argtypes (64-bit handles)."""
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetMenu.argtypes = [wintypes.HWND]
    user32.GetMenu.restype = wintypes.HMENU
    user32.GetMenuItemCount.argtypes = [wintypes.HMENU]
    user32.GetMenuItemCount.restype = ctypes.c_int
    user32.GetMenuStringW.argtypes = [
        wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR,
        ctypes.c_int, wintypes.UINT]
    user32.GetMenuStringW.restype = ctypes.c_int
    user32.GetSubMenu.argtypes = [wintypes.HMENU, ctypes.c_int]
    user32.GetSubMenu.restype = wintypes.HMENU
    user32.GetMenuItemID.argtypes = [wintypes.HMENU, ctypes.c_int]
    user32.GetMenuItemID.restype = ctypes.c_uint
    return user32


def dump_menu(user32, hmenu, depth=0, max_depth=4):
    """Full recursive dump: [{index, text, has_submenu, cmd_id, children}]."""
    try:
        count = user32.GetMenuItemCount(hmenu)
    except Exception:
        return []
    if not count or count < 0:
        return []
    items = []
    for i in range(count):
        try:
            buf = ctypes.create_unicode_buffer(512)
            n = user32.GetMenuStringW(hmenu, i, buf, 512, MF_BYPOSITION)
            text = buf.value if n and n > 0 else ""
        except Exception:
            text = ""
        try:
            sub = user32.GetSubMenu(hmenu, i)
        except Exception:
            sub = None
        try:
            cmd = user32.GetMenuItemID(hmenu, i)
        except Exception:
            cmd = None
        entry = {
            "index": i,
            "text": text,
            "has_submenu": bool(sub),
            "cmd_id": cmd if cmd not in (None, 0, 0xFFFFFFFF) else None,
        }
        if sub and depth < max_depth:
            entry["children"] = dump_menu(user32, sub, depth + 1, max_depth)
        items.append(entry)
    return items


def find_item(tree, want_norm, trail=()):
    """Find (trail, cmd_id) for the first item whose norm text matches."""
    for entry in tree:
        ntext = _norm_win32_title(entry["text"])
        here = trail + (entry["text"],)
        if ntext == want_norm and entry["cmd_id"] is not None:
            return here, entry["cmd_id"]
        if entry.get("children"):
            hit = find_item(entry["children"], want_norm, here)
            if hit:
                return hit
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tora-path", default=None)
    args = ap.parse_args()
    os.makedirs(OUTDIR, exist_ok=True)
    workdir = os.path.join(HERE, ".win-test")
    os.makedirs(workdir, exist_ok=True)

    outcome: dict = {"name": "MENU-TREE", "pass": False, "tree": [],
                     "top_windows": [], "experiments": {}}
    driver = ToraDriver(tora_path=args.tora_path, workdir=workdir)
    try:
        app = driver.launch()
        main = app.window(title_re=f".*{re.escape(MAIN_MENU_TITLE)}.*")
        driver._wait_form_idle(main)
        driver._dismiss_splash(main)
        main = app.window(title="TORA  ", class_name="ThunderRT6FormDC")
        main.wait("visible", timeout=10)

        import win32gui
        user32 = setup_user32()
        main_hwnd = driver._win32_menu_form()
        outcome["main_hwnd"] = main_hwnd and hex(main_hwnd)
        outcome["top_windows"] = [
            {"hwnd": hex(h), "title": t, "class": c,
             "hmenu": hex(win32gui.GetMenu(h)) if win32gui.GetMenu(h) else None}
            for h, t, c in driver._win32_top_windows()
        ]
        if not main_hwnd:
            outcome["error"] = "no TORA form with a menu found"
            print("[FAIL] no menu form", flush=True)
            return 0
        bar = user32.GetMenu(main_hwnd)
        outcome["menu_bar"] = hex(bar) if bar else None
        outcome["tree"] = dump_menu(user32, bar)
        outcome["pass"] = True
        print(f"[TREE] top-level items: "
              f"{[e['text'] for e in outcome['tree']]}", flush=True)
        for e in outcome["tree"]:
            print(f"[TREE]   {e['text']!r} submenu={e['has_submenu']} "
                  f"cmd={e['cmd_id']} "
                  f"children={[c['text'] for c in e.get('children', [])]}",
                  flush=True)

        # Sanity: the driver's own walk verdicts for the known paths.
        for label, path in (
                ("lp", ["MainMenu", "Linear Programming",
                        "Select Existing File"]),
                ("ip", ["MainMenu", "Integer programming",
                        "Select Existing File"]),
                ("transport", ["MainMenu", "Transportation model",
                               "Select Existing File"])):
            cmd, reason, level, items = _ctypes_menu_command_id(
                main_hwnd, path)
            outcome["experiments"][f"walk_{label}"] = {
                "cmd_id": cmd, "reason": reason, "level": level,
                "items": items}
            print(f"[WALK] {label}: cmd={cmd} reason={reason} "
                  f"level={level}", flush=True)

        # E1: post the module item's own command id; does the
        # second popup appear (UIA "Select Existing File")?
        mod = find_item(outcome["tree"], "Linear Programming")
        if mod:
            trail, cmd_id = mod
            win32gui.PostMessage(main_hwnd, 0x0111, cmd_id, 0)
            print(f"[E1] posted module cmd {cmd_id} ({trail})",
                  flush=True)
            time.sleep(0.5)
            found = driver._poll_uia_exists(
                main, "Select Existing File", "MenuItem", timeout=3.0)
            outcome["experiments"]["e1_module_post"] = {
                "cmd_id": cmd_id, "popup_item_found": bool(found)}
            print(f"[E1] popup item found: {bool(found)}", flush=True)
            try:
                from pywinauto.keyboard import send_keys
                send_keys("{ESC}")
                time.sleep(0.5)
            except Exception:
                pass
        else:
            outcome["experiments"]["e1_module_post"] = {
                "error": "Linear Programming item not found in tree"}

        # E2: direct post of "Select Existing File" wherever it
        # lives in the tree (incl. hidden top-level menus).
        sel = find_item(outcome["tree"], "Select Existing File")
        if sel:
            trail, cmd_id = sel
            win32gui.PostMessage(main_hwnd, 0x0111, cmd_id, 0)
            print(f"[E2] posted Select Existing File cmd {cmd_id} "
                  f"({trail})", flush=True)
            found = driver._win32_find_top(title_re=".*Open.*", timeout=5.0)
            outcome["experiments"]["e2_direct_post"] = {
                "trail": list(trail), "cmd_id": cmd_id,
                "open_dialog": bool(found)}
            print(f"[E2] Open dialog appeared: {bool(found)}", flush=True)
            if found:
                try:
                    from pywinauto.keyboard import send_keys
                    send_keys("{ESC}")
                    time.sleep(0.5)
                except Exception:
                    pass
        else:
            outcome["experiments"]["e2_direct_post"] = {
                "error": "Select Existing File not found anywhere "
                         "in the menu tree"}
            print("[E2] Select Existing File NOT in tree", flush=True)

        # E3: E1 may have failed only because it polled the popup
        # through a possibly-STALE UIA wrapper (the module click
        # can replace the main form). Re-post the module cmd, but
        # detect the popup via win32 (#32768 is the standard menu
        # popup class), re-resolve the main form FRESH, and only
        # then UIA-click "Select Existing File". If the Open dialog
        # appears, Path A via module-cmd post works.
        mod3 = find_item(outcome["tree"], "Linear Programming")
        e3: dict = {"cmd_id": mod3[1] if mod3 else None,
                    "popup_hwnd": None, "main_hwnd_before": None,
                    "main_hwnd_after": None, "form_replaced": None,
                    "select_clicked": False, "select_error": None,
                    "open_dialog": False}
        if mod3:
            _trail, cmd_id3 = mod3
            e3["main_hwnd_before"] = (
                hex(driver._win32_menu_form())
                if driver._win32_menu_form() else None)
            win32gui.PostMessage(main_hwnd, 0x0111, cmd_id3, 0)
            print(f"[E3] posted module cmd {cmd_id3}", flush=True)
            popup_hwnd = None
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                for h, _t, c in driver._win32_top_windows():
                    if c == "#32768":
                        popup_hwnd = h
                        break
                if popup_hwnd:
                    break
                time.sleep(0.1)
            e3["popup_hwnd"] = hex(popup_hwnd) if popup_hwnd else None
            after = driver._win32_menu_form()
            e3["main_hwnd_after"] = hex(after) if after else None
            e3["form_replaced"] = (
                e3["main_hwnd_before"] != e3["main_hwnd_after"])
            print(f"[E3] popup_hwnd={e3['popup_hwnd']} "
                  f"form_replaced={e3['form_replaced']}", flush=True)
            if popup_hwnd:
                try:
                    main3 = app.window(
                        title="TORA  ", class_name="ThunderRT6FormDC")
                    main3.wait("visible", timeout=3)
                    main3.child_window(
                        title="Select Existing File",
                        control_type="MenuItem").click_input()
                    e3["select_clicked"] = True
                    print("[E3] clicked Select Existing File",
                          flush=True)
                except Exception as e_sel:
                    e3["select_error"] = repr(e_sel)[:300]
                    print(f"[E3] select click failed: {e_sel!r}",
                          flush=True)
                dlg3 = driver._win32_find_top(title_re=".*Open.*",
                                              timeout=5.0)
                e3["open_dialog"] = bool(dlg3)
                print(f"[E3] Open dialog appeared: {bool(dlg3)}",
                      flush=True)
                if dlg3:
                    try:
                        from pywinauto.keyboard import send_keys
                        send_keys("{ESC}")
                        time.sleep(0.5)
                    except Exception:
                        pass
            else:
                try:
                    from pywinauto.keyboard import send_keys
                    send_keys("{ESC}")
                    time.sleep(0.5)
                except Exception:
                    pass
        else:
            e3["error"] = "Linear Programming item not found in tree"
        outcome["experiments"]["e3_module_post_win32_popup"] = e3
    except Exception as e:  # noqa: BLE001 - record, don't crash the run
        outcome["error"] = repr(e)[:1000]
        print(f"[FAIL] {e!r}", flush=True)
    finally:
        driver.close()
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(outcome, f, indent=2)
    print(f"[{'PASS' if outcome['pass'] else 'FAIL'}] menu tree: "
          f"{json.dumps(outcome['experiments'], indent=1)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
