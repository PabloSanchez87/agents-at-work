#!/usr/bin/env -S python3 -I
"""my-grant: the user lets agents merge PRs, push to main/master and run things on [[machines]]the [[/]]other [[machines]]linked [[/]]machines
(claude/hooks/remote_gate.py) without asking, for a while.
Typed at the Claude Code prompt with `!` in front (an agent cannot run it: the hook
claude/hooks/publish_gate.py blocks it).

  my-grant 2h          grant for 2 hours (also 30m, 1h30m; at most 12h)
  my-grant status      is there a grant, until when, and what it let through (same with no arguments)
  my-grant revoke      withdraw it now

Force pushes (or pushes that delete branches) still always ask."""
import json, os, re, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "claude", "hooks"))
from publish_gate import MAX_S, active_grant, grant_file, uses_file  # noqa: E402


def duration(txt):
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", txt.strip().lower())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def recent_uses(now=None):
    """[(epoch, kind, folder, command)] of the grant's uses in the last MAX_S seconds."""
    now = time.time() if now is None else now
    out = []
    try:
        with open(uses_file(), encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t", 3)
                if len(parts) == 4 and parts[0].isdigit() and now - int(parts[0]) <= MAX_S:
                    out.append((int(parts[0]), parts[1], parts[2], parts[3]))
    except OSError:
        pass
    return out


def main(argv):
    p = grant_file()
    arg = argv[0] if argv else "status"
    if arg in ("-h", "--help", "help"):
        sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))     # python3 -I leaves this folder out
        import modules
        print(modules.help_text(__doc__.strip()))
        return 0
    if arg == "status":
        until = active_grant()
        print(f"Merges, pushes to main/master and commands on other machines granted until {clock(until)}."
              if until else "No grant: merges, pushes to main/master and commands on other machines ask.")
        uses = recent_uses()
        if uses:
            print(f"Let through by a grant in the last {MAX_S // 3600}h ({len(uses)}; the last 5):")
            for t, kind, folder, cmd in uses[-5:]:
                print(f"  {clock(t)}  {kind:6}  {folder}  {cmd}")
        return 0
    if arg == "revoke":
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
        print("Grant revoked: merges, pushes to main/master and commands on other machines ask again.")
        return 0
    s = duration(arg)
    if s is None or s <= 0:
        print(f"Cannot understand {arg!r}. Use 2h, 30m, 1h30m, status or revoke.", file=sys.stderr)
        return 2
    if s > MAX_S:
        print("At most 12h.", file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    now = time.time()
    tmp = p + ".tmp"
    if os.path.lexists(tmp):
        os.remove(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"from": now, "until": now + s}, f)
    os.replace(tmp, p)
    print(f"Granted until {clock(now + s)}: agents will merge, push to main/master and run things on other "
          "machines without asking (force pushes still ask). Revoke: my-grant revoke")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
