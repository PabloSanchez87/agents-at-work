"""Fake pointer input for an isolated my-try test window (`my-try hover|click|scroll`), Linux/WSL only.

Pointer only (motion, buttons, wheel), never keys. The target is the X11 window whose _NET_WM_PID is the
herdr-app process running with HERDR_APP_HOME=<app folder> and HC_SESSION=my-try-<its name> (the isolated
launch of try.sh), on that process's own DISPLAY. Right after moving there, and again before every button or
wheel event, it checks that the top-level window under the pointer is that window's frame, and stops (exit 3)
otherwise, so nothing else on the desktop is ever clicked. Coordinates are window pixels.
Accepted: another window can still appear in the instant between that check and the press.
Accepted: an active pointer grab by another X client gets the events, wherever the pointer is.

Inspired by herdr-app's scripts/sandbox-input.py (herdrdev/herdr-app, Apache-2.0); no code copied.

  try_input.py <app folder> hover <x> <y> [<seconds>]   move there and stay (default 2 s; Xwayland drops the hover
                                                         when the connection closes, so take the shot meanwhile)
  try_input.py <app folder> click <x> <y> [right]
  try_input.py <app folder> scroll <x> <y> [<n>]         n wheel notches, down if > 0, up if < 0 (default 3)
Exit: 0 done, 1 no such window, 2 bad arguments or outside the window, 3 another window under the pointer.
"""
import os
import sys
import time

USAGE = "usage: try_input.py <app folder> hover|click|scroll <x> <y> [seconds|right|n]"


def app_process(home, proc="/proc"):
    """(pid, DISPLAY) of the herdr-app running with HERDR_APP_HOME=home and HC_SESSION=my-try-<its name>, or None."""
    want = ("HERDR_APP_HOME=" + home).encode()
    session = ("HC_SESSION=my-try-" + os.path.basename(home.rstrip("/"))).encode()
    for pid in os.listdir(proc):
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(proc, pid, "comm"), "rb") as f:
                if f.read().strip() != b"herdr-app":
                    continue
            with open(os.path.join(proc, pid, "environ"), "rb") as f:
                env = f.read().split(b"\0")
        except OSError:
            continue
        if want in env and session in env:
            disp = [e[8:].decode() for e in env if e.startswith(b"DISPLAY=")]
            return int(pid), (disp[0] if disp else None)
    return None


def parse(args):
    if len(args) < 3 or args[0] not in ("hover", "click", "scroll"):
        raise ValueError(USAGE)
    cmd, x, y, rest = args[0], int(args[1]), int(args[2]), args[3:]
    if len(rest) > 1:
        raise ValueError(USAGE)
    if cmd == "hover":
        extra = float(rest[0]) if rest else 2.0
        if not 0 <= extra <= 60:
            raise ValueError("hover: seconds between 0 and 60")
    elif cmd == "click":
        if rest and rest[0] != "right":
            raise ValueError("click: the only option is right")
        extra = 3 if rest else 1
    else:
        extra = int(rest[0]) if rest else 3
        if extra == 0 or abs(extra) > 50:
            raise ValueError("scroll: n between -50 and 50, not 0")
    return cmd, x, y, extra


def run(home, args, proc="/proc", sleep=time.sleep):
    try:
        cmd, x, y, extra = parse(args)
    except ValueError as e:
        print(f"my-try: {e}", file=sys.stderr)
        return 2
    found = app_process(home, proc)
    if not found or not found[1]:
        print("my-try: no herdr-app with this app folder on an X display", file=sys.stderr)
        return 1
    pid, disp = found
    from Xlib import X, display
    from Xlib.ext import xtest
    d = display.Display(disp)
    root = d.screen().root
    atom = d.intern_atom("_NET_WM_PID")

    def find(w):
        p = w.get_full_property(atom, X.AnyPropertyType)
        if p and p.value and p.value[0] == pid and w.get_attributes().map_state == X.IsViewable:
            return w
        for c in w.query_tree().children:
            r = find(c)
            if r:
                return r
        return None

    win = find(root)
    if win is None:
        print(f"my-try: herdr-app {pid} has no mapped X11 window on {disp} (was it opened with --isolated?)", file=sys.stderr)
        return 1
    frame = win
    while frame.query_tree().parent.id != root.id:
        frame = frame.query_tree().parent
    geo = win.get_geometry()
    if not (0 <= x < geo.width and 0 <= y < geo.height):
        print(f"my-try: ({x}, {y}) is outside the window ({geo.width}x{geo.height})", file=sys.stderr)
        return 2
    origin = win.translate_coords(root, 0, 0)

    def move():
        xtest.fake_input(d, X.MotionNotify, x=x - origin.x, y=y - origin.y)
        d.sync()

    def ours():
        under = root.query_pointer().child
        if under is None or under.id != frame.id:
            print(f"my-try: another window is under ({x}, {y}); nothing pressed", file=sys.stderr)
            return False
        return True

    def press(button):
        if not ours():
            return False
        xtest.fake_input(d, X.ButtonPress, button)
        d.sync()
        sleep(0.05)
        xtest.fake_input(d, X.ButtonRelease, button)
        d.sync()
        return True

    move()            # Xwayland activates its virtual pointer on the first event: move twice
    sleep(0.15)
    move()
    if not ours():
        return 3
    if cmd == "hover":
        sleep(extra)
    elif cmd == "click":
        sleep(0.2)
        if not press(extra):
            return 3
    else:
        sleep(0.1)
        for _ in range(abs(extra)):
            if not press(5 if extra > 0 else 4):
                return 3
            sleep(0.03)
    sleep(0.1)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    sys.exit(run(sys.argv[1], sys.argv[2:]))
