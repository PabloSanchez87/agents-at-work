#!/usr/bin/env python3
"""my-name: the name of a herdr session.

  my-name <name>              this session's name (label my.name); refused if the user named it
  my-name --show [t|m/t|from] the visible label of a session (alone: this one): "<machine> · <name>" (+ " ← <parent>")
  my-name --list              every live agent session with its label[[machines]] (+ " ⇄ <peer>, ..." for its peer links;
                              "★ " first: the session the user marked as orchestrator)[[/]]
"""
import os, re, sys, unicodedata

LABEL = "my.name"
OWNER = "my.name-owner"
MAX = 32
NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}\Z")
ID = re.compile(r"t[0-9][0-9a-z]*\Z")   # hc terminal ids: t5, t8f, t10s, t4k (base 36 after a digit)
LEAD = re.compile(r"^[^\w(\[\"'¿¡]+")   # status glyphs, spinners, "#" before a title


def valid(n):
    return isinstance(n, str) and bool(NAME.match(n)) and not ID.match(n)


def slug(text):
    s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9_.]+", "-", s).strip("-._")[:MAX].strip("-._")
    return s if valid(s) else ""


def unique(n, taken):
    if n not in taken:
        return n
    k = 2
    while True:
        suf = f"-{k}"
        c = n[:MAX - len(suf)] + suf
        if c not in taken:
            return c
        k += 1


def user_name(text):
    s = (text or "").strip()
    return s.splitlines()[0].strip()[:MAX] if s else ""


def clean_title(s):
    return LEAD.sub("", s or "").strip()


def resolve(t):
    labels = (t or {}).get("labels") or {}
    for v in (labels.get(LABEL), (t or {}).get("name"), clean_title((t or {}).get("title"))):
        if isinstance(v, str) and v.strip():
            return v.strip()
    return (t or {}).get("address") or "?"


def visible(machine, name, parent_name=None):
    s = f"{machine} · {name}"
    return f"{s} ← {parent_name}" if parent_name else s


# ---------- CLI: hc, this machine's name, labels ----------
import socket, subprocess, time  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "claude", "hooks"))
import hc_common  # noqa: E402


def hc_json(*args):          # module attribute: tests patch it
    return hc_common.hc_json(*args)


def machine_name(m):
    return hc_common.machine_name(m, hc=hc_json)


from hc_common import conf_dir, machine_word  # noqa: E402,F401


def own_machine():
    """~/.config/my-herdr/machine-name, else fric's machine (~/.config/my-herdr/machine), else the host name."""
    return hc_common.configured_machine() or socket.gethostname().split(".")[0].lower()


def split_address(x):
    """'t37', 'laptop/t37', '<host>/t37' or a from value 't109 reviewer' -> (machine or None, address for hc)."""
    s = (x or "").strip()
    a = s.split()[0] if s else ""
    if "/" in a:
        m, t = a.split("/", 1)
        m = machine_name(m)
        return m, f"{m}/{t}"
    return None, a


def hc_label(t, kv):
    try:
        r = subprocess.run(["hc", "label", t, *[f"{k}={v}" for k, v in kv.items()]], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=5, stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


UNSET = object()


def label_of(x, t=UNSET):
    """t: the `hc get` of x when the caller already asked (None: it failed; not asked again)."""
    m, addr = split_address(x)
    machine = m or own_machine()
    t = hc_json("get", addr) if t is UNSET else t
    if not isinstance(t, dict):
        return f"{machine} · {addr} ({addr})"
    parent, pname = t.get("parent"), None
    if parent:
        p = hc_json("get", f"{m}/{parent}" if m and "/" not in parent else parent)
        pname = resolve(p) if isinstance(p, dict) else f"({parent})"
    return f"{visible(machine, resolve(t), pname)} ({t.get('address') or addr})"


def taken_names(me):
    ls = hc_json("ls") or {}
    return {x["name"] for x in ls.get("terminals", []) if isinstance(x, dict) and x.get("name")
            and "/" not in (x.get("address") or "/") and x.get("address") != me}


def label_taken(n, me):
    d = hc_json("ls", "--label", f"{LABEL}={n}") or {}
    return any(isinstance(x, dict) and x.get("address") != me and "/" not in (x.get("address") or "")
               for x in d.get("terminals", []))


def set_name(t, wanted):
    me = hc_json("get", t)
    if not isinstance(me, dict):
        return 3, "my-name: hc does not answer, or there is no such terminal"
    labels = me.get("labels") or {}
    if labels.get(OWNER) == "user":
        return 1, f"my-name: this session was named by the user ({labels.get(LABEL)!r}); keep that name"
    n = slug(wanted)
    if not n:
        return 2, "my-name: not a valid name (1-32 of a-z 0-9 - _ ., not shaped like t5)"
    taken = taken_names(t)
    while True:
        n2 = unique(n, taken)
        if not label_taken(n2, t):
            break
        taken.add(n2)
    if not hc_label(t, {LABEL: n2}):
        return 3, "my-name: hc label failed"
    return 0, f"name: {visible(own_machine(), n2)} ({t})"


def list_all():
    ls = hc_json("ls") or {}
    rows = [x for x in ls.get("terminals", []) if isinstance(x, dict) and x.get("state") == "live" and x.get("address")
            and (x.get("status") or hc_common.is_agent(x.get("agent")))]
    got = {x["address"]: hc_json("get", x["address"]) for x in rows}
    links = peer_links(ls, got)
    return "\n".join(star(got[x["address"]]) + label_of(x["address"], got[x["address"]]) + links.get(x["address"], "")
                     for x in rows)


def star(t):
    """"★ " for a terminal the user marked as orchestrator (label my.orchestrator=1, my-orchestrator)."""
    return "★ " if isinstance(t, dict) and (t.get("labels") or {}).get("my.orchestrator") == "1" else ""


def peer_links(ls, got, now=None):
    """{address: " ⇄ <peer>, ..."} of the visible peer links."""
    import peers   # only --list needs it
    cm = hc_common.cores(hc_json("server", "status"), hc_json("machine", "ls"))
    if not cm:
        return {}   # without the machines a remote end would read as another peer
    terms, shown = {}, {}
    for x in ls.get("terminals", []):
        cid = hc_common.canon(x.get("address"), cm) if isinstance(x, dict) and x.get("state") == "live" else None
        if not cid:
            continue
        t = got.get(x["address"])
        terms[cid] = {"labels": (t.get("labels") if isinstance(t, dict) else None) or {},
                      "status": x.get("status"), "turn": x.get("turn")}
        if isinstance(t, dict):
            m = x["address"].rsplit("/", 1)[0] if "/" in x["address"] else own_machine()
            shown[cid] = (x["address"], visible(m, resolve(t)))
    now = int(time.time() // 60) if now is None else now
    pairs = peers.links(terms, now, peers.load_thresholds(), cm["connected"], cm["names"])
    out = {}
    for key, p in sorted(pairs.items(), key=lambda kv: -kv[1]["last"]):
        if p["state"] == "hidden":
            continue
        a, b = key.split("|")
        for me, other in ((a, b), (b, a)):
            if me in shown:
                end, t = other.rsplit(".", 1)
                machine = own_machine() if end == cm["own"] else cm["machine"].get(end, end.lstrip("@"))
                name = shown[other][1] if other in shown else f"{machine}/{t}"
                if p["state"] == "offline":
                    name += " (offline)"
                out.setdefault(shown[me][0], []).append(name)
    return {k: " ⇄ " + ", ".join(v) for k, v in out.items()}


def say(text, file=None):
    """Prints text; captured on native Windows the separators go out in ASCII (" - ", "<-"): PowerShell 5.1
    decodes a captured native command with the console code page it cached at start (ibm850), and chcp does
    not change that (" ⇄ " goes out as " <-> ", "★" as "*"). Straight to a console, Python writes through the Unicode API
    whatever the code page."""
    f = file or sys.stdout
    if os.name == "nt" and not (hasattr(f, "isatty") and f.isatty()):
        text = text.replace(" · ", " - ").replace("←", "<-").replace("⇄", "<->").replace("★", "*")
    print(text, file=f)


def usage():
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))     # python3 -I leaves this folder out
    import modules      # only here: the hooks import this file on every message
    return modules.help_text(__doc__.strip())


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(usage()); return 0
    t = os.environ.get("HC_TERMINAL_ID")
    if argv[0] == "--show" and len(argv) <= 2:
        if len(argv) == 1 and not t:           # alone: this session's label
            print("my-name: not inside herdr (no HC_TERMINAL_ID)", file=sys.stderr); return 3
        say(label_of(argv[1] if len(argv) == 2 else t)); return 0
    if argv == ["--list"]:
        say(list_all()); return 0
    if any(a.startswith("-") for a in argv):   # an option, misspelled or misplaced, never becomes a name
        print(usage(), file=sys.stderr); return 2
    if not t:
        print("my-name: not inside herdr (no HC_TERMINAL_ID)", file=sys.stderr); return 3
    code, text = set_name(t, " ".join(argv))
    say(text, sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")   # "·" and "←" on a Windows console or pipe
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
