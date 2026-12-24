"""Click one item in one of DaVinci Resolve's menus, by name. Used to open the Console before a build is typed.

    python3 video/resolve/menu_click.py Workspace Console

It brings Resolve to the front, clicks the menu in the menu bar, moves down to the item in steps and clicks it, all
with a synthetic mouse, which is how the Console was opened for the build of 23 Dec 2026. Ask whoever is at the
keyboard first: it takes the screen and the pointer. It needs what type_line.py needs: macOS, a Python that has the
Quartz module (pyobjc) and Accessibility permission for the program that runs it.
"""
import subprocess, sys, time, Quartz

def osa(s):
    """Run one AppleScript and give up after 20 seconds."""
    return subprocess.run(["perl", "-e", "alarm 20; exec @ARGV", "osascript", "-e", s], capture_output=True, text=True).stdout.strip()

def center(path):
    """The middle of a menu or a menu item, in screen points."""
    out = osa(f'tell application "System Events" to tell (first process whose name is "Resolve")\nset p to position of {path}\nset s to size of {path}\nreturn ((item 1 of p) + (item 1 of s) / 2) & "|" & ((item 2 of p) + (item 2 of s) / 2)\nend tell')
    a, b = out.replace(",", "").replace(" ", "").split("|")[:2]
    return float(a), float(b)

def move(x, y):
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x, y), 0)); time.sleep(0.12)

def click(x, y):
    move(x, y)
    for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)); time.sleep(0.1)

def main(args):
    if len(args) != 2:
        print(__doc__)
        return 2
    top, item = args
    subprocess.run(["open", "-a", "DaVinci Resolve"]); time.sleep(1.2)
    W = f'menu bar item "{top}" of menu bar 1'
    p = center(W); print(top, "at", p); click(*p); time.sleep(0.9)
    I = f'menu item "{item}" of menu 1 of {W}'
    q = center(I); print(item, "at", q)
    for i in range(1, 9):
        move(p[0] + (q[0] - p[0]) * i / 8, p[1] + (q[1] - p[1]) * i / 8)
    time.sleep(0.3); click(*q); time.sleep(1.0)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
