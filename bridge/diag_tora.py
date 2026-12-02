# diag_tora.py — enumerate ALL top-level windows, dump menus, probe TORA.
# Prescribed by Claude Opus 5.5 (2026-12-01, session "TORA Menu Invisible — Opus",
# 1.74 Kiro credits) to settle why the TORA main window shows no menu.
# Usage on the runner: python diag_tora.py 5   (launches nothing itself;
# the workflow starts tora.exe first, then runs this, then kills TORA.)
import sys
import time

import win32con
import win32gui
import win32process


def enum_windows():
    wins = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        cls = win32gui.GetClassName(hwnd)
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        wins.append((hwnd, title, cls, pid))

    win32gui.EnumWindows(cb, None)
    return wins


def dump_submenu(hmenu, indent):
    n = win32gui.GetMenuItemCount(hmenu)
    for i in range(n):
        try:
            text = win32gui.GetMenuString(hmenu, i, win32con.MF_BYPOSITION)
            sid = win32gui.GetMenuItemID(hmenu, i)
            sub = win32gui.GetSubMenu(hmenu, i)
            print("  " * indent + f"[{i}] id={sid} text={text!r} submenu={sub:#x}")
            if sub:
                dump_submenu(sub, indent + 1)
        except Exception as e:
            print("  " * indent + f"[{i}] ERROR {e}")


def dump_menu(hwnd, indent=0):
    hmenu = win32gui.GetMenu(hwnd)
    print("  " * indent + f"HMENU = {hmenu:#x}")
    if not hmenu:
        return
    n = win32gui.GetMenuItemCount(hmenu)
    print("  " * indent + f"items = {n}")
    for i in range(n):
        try:
            text = win32gui.GetMenuString(hmenu, i, win32con.MF_BYPOSITION)
            sid = win32gui.GetMenuItemID(hmenu, i)
            sub = win32gui.GetSubMenu(hmenu, i)
            print("  " * indent + f"[{i}] id={sid} text={text!r} submenu={sub:#x}")
            if sub:
                dump_submenu(sub, indent + 1)
        except Exception as e:
            print("  " * indent + f"[{i}] ERROR {e}")


def probe():
    print("=== ALL VISIBLE TOP-LEVEL WINDOWS ===")
    for hwnd, title, cls, pid in enum_windows():
        print(f"hwnd={hwnd:#x} pid={pid} class={cls!r} title={title!r}")
    print()
    print("=== TORA WINDOWS (title contains 'TORA', case-insensitive) ===")
    tora = [(h, t, c, p) for h, t, c, p in enum_windows()
            if "tora" in t.lower()]
    if not tora:
        print("NO TORA WINDOW FOUND")
        return
    for hwnd, title, cls, pid in tora:
        print(f"--- hwnd={hwnd:#x} pid={pid} class={cls!r} title={title!r} ---")
        dump_menu(hwnd)
        parent = win32gui.GetParent(hwnd)
        print(f"    parent = {parent:#x}")
        children = []
        win32gui.EnumChildWindows(hwnd, lambda ch, _: children.append(ch), None)
        print(f"    child window count = {len(children)}")
        for ch in children[:20]:
            print(f"      child hwnd={ch:#x} class={win32gui.GetClassName(ch)!r} "
                  f"text={win32gui.GetWindowText(ch)!r}")
        print()


if __name__ == "__main__":
    wait = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    print(f"Waiting {wait}s after launch before probing...")
    time.sleep(wait)
    probe()
    print()
    print("=== PROBE AGAIN AFTER 5 MORE SECONDS (splash may have closed) ===")
    time.sleep(5)
    probe()
