"""Type one line into DaVinci Resolve's Console (Workspace > Console), and only there.

The free version of Resolve takes no script from outside the app, so the film is built by typing the lines of
console.lua into its Console. This types one line with synthetic keystrokes and is careful about where they land:
before the click, between every 90 characters and before Return it checks that Resolve is the app in front, that the
Console window is open and that no Command, Control or Option key is down, and it stops the moment one is not so.
A line it stops in the middle of is left in the Console's input, not run.

    python3 video/resolve/type_line.py --check                              # looks only: types and clicks nothing
    python3 video/resolve/type_line.py 'print(resolve:GetVersionString())'  # types it, presses Return, waits 2 s
    python3 video/resolve/type_line.py 'LINE' 8 console.png                 # waits 8 s, then photographs the Console

Ask whoever is at the keyboard first. If Resolve is not in front, this brings it there, which pulls them out of what
they were doing, and whatever they type meanwhile goes to Resolve. Open the Console before the first line
(menu_click.py Workspace Console) and leave it at the size it opens at: it is recognised as Resolve's one untitled
window between 500 and 900 wide and 350 and 700 high.

It needs macOS, a Python that has the Quartz module (pyobjc) and Accessibility permission for the program that runs
it. Exit codes: 0 typed (with --check: a line could be typed now), 3 stopped before typing, 4 stopped part of the way
through the line, 5 stopped before Return.
"""
import subprocess, sys, time, Quartz

def osa(s):
    """Run one AppleScript and give up after 20 seconds, so a dialog in the way cannot hang the build."""
    return subprocess.run(["perl", "-e", "alarm 20; exec @ARGV", "osascript", "-e", s], capture_output=True, text=True).stdout.strip()

def front():
    return osa('tell application "System Events" to get name of first process whose frontmost is true')

def running():
    return osa('tell application "System Events" to (name of processes) contains "Resolve"') == "true"

def console():
    """The Console window's position and size, or None."""
    out = osa('tell application "System Events" to tell (first process whose name is "Resolve")\nset r to ""\nrepeat with w in windows\nset p to position of w\nset s to size of w\nset r to r & (name of w) & "|" & (item 1 of p) & "|" & (item 2 of p) & "|" & (item 1 of s) & "|" & (item 2 of s) & "\n"\nend repeat\nreturn r\nend tell')
    for line in out.splitlines():
        parts = line.split("|")
        if len(parts) == 5:
            name, x, y, w, h = parts[0], *[int(float(v)) for v in parts[1:]]
            if name.strip() in ("", "missing value") and 500 <= w <= 900 and 350 <= h <= 700:
                return x, y, w, h
    return None

def post(kind, x, y):
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)); time.sleep(0.1)

def typ(s):
    """Each character as its own key press with no modifier: flags are set to 0 on every event."""
    for ch in s:
        for down in (True, False):
            e = Quartz.CGEventCreateKeyboardEvent(None, 0, down); Quartz.CGEventKeyboardSetUnicodeString(e, len(ch), ch); Quartz.CGEventSetFlags(e, 0); Quartz.CGEventPost(Quartz.kCGHIDEventTap, e); time.sleep(0.006)

MODS = Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate

def held():
    """Is Command, Control or Option down, for real or left down by an earlier synthetic key?"""
    return bool(Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateCombinedSessionState) & MODS)

def ok():
    return front() == "Resolve" and console() is not None and not held()

def main(args):
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    if args[0] == "--check":
        win, mod = console(), held()
        print("in front:", front() or "(could not tell)")
        print("Resolve running:", running())
        print("Console window:", win or "not open")
        print("modifier key down:", mod)
        return 0 if win and not mod else 3
    line, wait = args[0], float(args[1]) if len(args) > 1 else 2.0
    shot = args[2] if len(args) > 2 else None
    if front() != "Resolve":
        subprocess.run(["open", "-a", "DaVinci Resolve"]); time.sleep(2.0)
    win = console()
    if front() != "Resolve" or win is None or held():
        print("STOPPED before typing: front =", front(), "console =", win)
        return 3
    x, y, w, h = win
    cx, cy = x + w / 2, y + h - 12          # the Console's input line, along its bottom edge
    for kind in (Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        post(kind, cx, cy)
    time.sleep(0.25)
    for i in range(0, len(line), 90):
        if not ok():
            print(f"STOPPED after {i} characters: front =", front(), "console =", console())
            return 4
        typ(line[i:i + 90])
    time.sleep(0.3)
    if not ok():
        print("STOPPED before Return: front =", front())
        return 5
    for down in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, 36, down); Quartz.CGEventSetFlags(e, 0); Quartz.CGEventPost(Quartz.kCGHIDEventTap, e); time.sleep(0.05)
    time.sleep(wait)
    if shot:
        subprocess.run(["screencapture", "-x", f"-R{x},{y},{w},{h}", shot])
    print("typed", len(line), "characters; console at", win)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
