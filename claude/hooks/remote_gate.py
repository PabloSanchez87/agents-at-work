#!/usr/bin/env python3
"""Remote gate (PreToolUse: Bash).

Running things on another linked machine ASKS the user, unless the user granted it for a while with the same
grant as publish_gate.py: `my-grant <duration>` (typed by the user at the prompt: `! my-grant 2h`). Both directions:
the same hook runs on every machine. Gated:
  - `hc exec --on <m>`, `hc run --on <m>`, `hc file write|edit --on <m>`
  - `hc put <m>/<t> <file>`, `hc interrupt|kill|attach <m>/<t>`
  - `hc label <m>/<t> …` (each machine writes only its own terminals' labels)
  - `ssh`, `scp`, `sftp`, `rsync` to a linked machine (its name, target or host from `hc machine ls --json`)
A wrong address is denied, grant or not: `hc send|keys|put|interrupt|kill|attach|label <host>/<t>` where <host> is the host
name or ssh target of a connected linked machine with another name (an <hc> tag's `from` carries the host). Through
the host the core only reaches terminals that started one here, so the message would be refused; the denial names the
right address (`<name>/<t>`).
`hc send|keys <t>` to a terminal that is not a live agent (hc_common.live_agent: a shell, a finished terminal, one
hc does not list, or hc failing) ASKS every time, local or remote, and the grant does not lift it: the text would be
typed into a shell. One exception: `hc send <host>/<t> TEXT` with single-line TEXT (no control
character, expansion, separator, redirection nor group: NOT_ONE_LINE; a whole `(tNN)` word allowed) that starts
with this machine's label `<machine> · ` to this session's own parent as hc recorded it (`hc get $HC_TERMINAL_ID` → `parent`, the host
form), when hc ls does not list it: a child started with `hc run --on` over a one-way link reporting back.
Typing a command into an agent's prompt ASKS every time, local or remote, and the grant does not lift it:
`hc send <t> <text>` whose text starts (after blanks) with `!` (shell mode: it runs there as if the user typed it,
without that session's PreToolUse hooks) or with a slash command other than /clear and /compact, and
`hc keys <t>` with a `!` or `/` key, when <t> is a live agent. Not lifted because, with a grant, an agent could type `! my-grant 8h` into another session.
Publishing a local port to the tailnet ASKS every time, and the grant does not lift it: `my-web share` (by name,
by path or as `python3 …/my_web.py`) and `tailscale serve|funnel`
(by name or path, .exe too; only `serve|funnel status` and --help are free).
Free: messages to remote agents and reads (`hc send <m>/<agent>`, `hc ls`, `hc read`, `hc wait`, `hc get`,
`hc file read`, `hc machine ls`). A session the user talks to on the other machine acts locally (no `--on`).

A seat belt, not a wall (like publish_gate.py): it reads the command's words, so `ssh -o HostName=<ip>`, a raw
IP, a name built from variables or a program that talks to the API (`hc connect`) get through. If it cannot
read the command and the text names a remote form, it asks. Over 256 KB (publish_gate's MAX_COMMAND) it denies, and
the analysis runs in a child process under deadline.py: past TIMEOUT - MARGIN (5 s) the answer is ask, which the grant
does not lift. The grant's self-protection (an agent cannot run
`my-grant` nor touch its state file) lives in publish_gate.py.
"""
import os, sys  # noqa: E401

TIMEOUT = 20   # the hook's timeout in claude/settings.my-herdr.json (a test checks it)
if __name__ == "__main__":   # the analysis runs in a child, under a fail-closed deadline
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I leaves this folder out
    import deadline
    deadline.supervise("remote_gate", TIMEOUT, "remote gate")

import json, os, re, shlex, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from publish_gate import (InOrder, answer, base, active_grant, command_starts, console_code, console_views,  # noqa: E402
                          lexer_text, readings, CONSOLES,
                          record_use, shell_code, strip_wrappers, substitutions, without_text_heredocs,
                          HC_VALUE_OPTS, TEXT_ONLY, CLASSIFY_BUDGET, MAX_COMMAND, MAX_DEPTH, SHELLS as SHELLS_C)
import hc_common  # noqa: E402
from hc_common import AGENTS, is_agent  # noqa: E402,F401

# Programs whose terminal takes messages, not shell commands (`hc send/keys` to them is a message): hc_common.AGENTS.
COPIERS = {"ssh", "scp", "sftp", "rsync"}
# Options of ssh, scp and sftp that take a value (OpenSSH); the values of -J (jump host) and -o are checked too.
VALUE_OPTS = {"ssh": set("BbcDEeFIiJLlmOoPpQRSWw"), "scp": set("cDFiJloPSX"), "sftp": set("BbcDFiJloPRSsX")}
TARGETED = {"send", "keys", "put", "interrupt", "kill", "attach", "label"}
# \bhc\b[^\n]*(--on\b|\b(send|keys|put|interrupt|kill|attach|label)\b[^\n]*\w/\w), without re's backtracking
FALLBACK = InOrder((r"\bhc\b", r"--on\b"), (r"\bhc\b", r"\b(send|keys|put|interrupt|kill|attach|label)\b", r"\w/\w"))
HC_WORD, SEND_WORD = re.compile(r"\bhc\b"), re.compile(r"\b(send|keys)\b")
TYPED_TAIL = re.compile(r"[\s'\"](!|/{1,2}[A-Za-z][\w:.-]*(\s|['\"]|$))")


def typed_fallback(text):
    """\bhc\b[^\n]*\b(send|keys)\b[^\n]*TYPED_TAIL in linear time: the first hc of each line, the first
    send|keys after it, then TYPED_TAIL starting on that line (its first character may be the newline, so it may end
    on the next line)."""
    start = 0
    while start <= len(text):
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        h = HC_WORD.search(text, start, end)
        s = SEND_WORD.search(text, h.end(), end) if h else None
        if s:
            nxt = text.find("\n", end + 1)
            m = TYPED_TAIL.search(text, s.end(), len(text) if nxt < 0 else nxt + 1)
            if m and m.start() <= end:
                return True
        start = end + 1
    return False
# Slash commands another agent may type.
SAFE_SLASH = {"clear", "compact"}
# Programs whose command is read wherever they appear in a segment (`do bash -lc …`, `xargs sh -c …`, `then ssh m`).
MY_WEB = {"my-web", "my-web.cmd", "my_web.py", "my_web"}
PUBLISHERS = MY_WEB | {"tailscale"}
WINDOWS_SHELLS = CONSOLES - {"wsl"}
COMMANDS = SHELLS_C | COPIERS | PUBLISHERS | CONSOLES | {"eval", "hc"}
# A slash command at the start of a text; `//cmd` too (Git Bash turns a leading `//` into `/`).
SLASH = re.compile(r"/{1,2}([A-Za-z][\w:.-]*)(\s|$)")
BANG_KEY = re.compile(r"(?i)^(.*!.*|shift\+1|bang|exclam(ation)?(_?mark)?)$")


def hc_json(*args):   # a module attribute: tests patch remote_gate.hc_json
    return hc_common.hc_json(*args)


_seen = {}   # hc answers of this run (reason() at depth 0 empties it): one `hc ls` for many sends
_memo = {}   # reasons of this run, by (code, depth): `eval eval … ssh m` reads each tail once per depth
_whole = [""]   # the command of this run, uncut: a variable may be set outside the part that uses it
_work = [0]   # command tails read in this run; past publish_gate's CLASSIFY_BUDGET, ask


def hc_once(*args):
    if args not in _seen:
        _seen[args] = hc_json(*args)
    return _seen[args]


def linked_hosts():
    """Lowercase names, ssh targets and host names of the machines linked over ssh (one reached `--via` a
    command is not an ssh host)."""
    d = hc_once("machine", "ls")
    out = set()
    for m in (d or {}).get("machines", []) if isinstance(d, dict) else []:
        if not isinstance(m, dict) or m.get("via"):
            continue
        for k in ("name", "host", "target"):
            v = m.get(k)
            if isinstance(v, str) and v.strip():
                out.add(v.strip().lower())
    return out


def machine_name(m):
    return hc_common.machine_name(m, hc=hc_once)


class TypedCommand(str):
    """A reason that is a `!` or slash command typed into an agent's prompt: decide() asks each time; the grant
    does not lift it."""


class NotLiveAgent(TypedCommand):
    """`hc send|keys` to a terminal that is not a live agent (a shell, a finished terminal, one hc does not list, or
    hc failing): the text would be typed into a shell. Asked each time, local or remote; the grant does not lift it."""


class Unread(TypedCommand):
    """Over the work budget: asked each time, like a typed command (the grant does not lift it)."""


class Publishes(TypedCommand):
    """A reason that makes a local port visible to the other computers of the tailnet: asked each time; the grant does
    not lift it."""


class Wrapped(TypedCommand):
    """A command for another console (cmd, PowerShell) that cannot be read and names a remote form."""


class Misaddressed(str):
    """A reason that is a wrong address: decide() denies it and gives `right`; the grant does not lift it."""
    right = None


def routed_name(m):
    """The machine name to use instead of m when m is the host or ssh target of a connected linked machine with
    another name (the `from` of an <hc> tag carries the host), else None. Not connected: None (then the host
    route may be the only way to reply)."""
    d = hc_once("machine", "ls")
    low = m.strip().lower()
    for x in (d or {}).get("machines", []) if isinstance(d, dict) else []:
        name = x.get("name") if isinstance(x, dict) else None
        if not isinstance(name, str) or not name.strip() or x.get("state") != "connected":
            continue
        if low != name.strip().lower() and low in {v.strip().lower() for v in (x.get("host"), x.get("target"))
                                                   if isinstance(v, str)}:
            return name.strip()
    return None


def send_texts(args):
    """The TEXT words of `hc send <t> TEXT…`: redirection targets (`> /tmp/x`) left out; a here-string
    (`<<< '!x'`) is text."""
    texts, skip = [], False
    for x in args:
        if skip:
            skip = False
        elif x and set(x) <= set("<>&"):
            skip = x != "<<<"
        else:
            texts.append(x)
    return texts


# What would let a text typed into a shell run more than its first word as a command: a control character
# (newline, CR, tab, ESC…), an expansion ($, backtick), a separator or redirection (; & | < >) or a group (( ) { }).
# Left free: # (a comment in sh, zsh and pwsh, and reports name pull requests with it), and ~ * ? [ ] (they only expand into arguments).
NOT_ONE_LINE = re.compile(r"[\x00-\x1f\x7f$`;&|<>(){}]")
NOT_ONE_LINE_SHOWN = "; & | < > ( ) { } $ `"
# A terminal id in parentheses as a whole word ("server · impl (t4): done"), optionally followed by : , or .
# Dropped before the NOT_ONE_LINE check. After a first word that is not a command it is a syntax error in sh and bash;
# zsh reads it as a glob group or qualifiers, and code-running qualifiers (e + delimiter + code + delimiter, or +)
# do not fit in at most 3 of [0-9a-z]; in pwsh it could only run a command named like a terminal id, and none
# exists. Glued to another word (x(t4), *(t4)) it is not dropped: other parentheses still ask.
TERMINAL_TAG = re.compile(r"(?<!\S)\(t[0-9][0-9a-z]{0,2}\)(?=[:,.]?(\s|$))")


def own_parent():
    """The `parent` hc recorded for this session's own terminal when it is on another machine (`<host>/<t>`, set
    by the core at `hc run --on`), else None: outside herdr, a nested session, a local parent, hc failing."""
    me = hc_common.own_terminal()
    d = hc_once("get", me) if me else None
    p = d.get("parent") if isinstance(d, dict) else None
    return p.strip() if isinstance(p, str) and "/" in p.strip() else None


def same_address(a, b):
    """`<m>/<t>` addresses equal: machine part case-insensitive, terminal id exact."""
    (am, _, at), (bm, _, bt) = a.partition("/"), b.partition("/")
    return bool(am and at) and am.lower() == bm.lower() and at == bt


def parent_reply(t, x, texts):
    """None when `hc send t TEXT` is a one-line reply to this session's own parent on a machine that is not linked
    back (one-way link: hc ls does not list it); else a hint for the ask message ("" when there is none).
    The parent's liveness cannot be checked (its pane may have fallen back to a shell), so only single-line text
    without NOT_ONE_LINE (TERMINAL_TAG aside) that starts with this machine's label, `<machine> · `: typed
    into a shell, its first word is the machine name, not a command, and the rest are that missing command's
    arguments. No machine name (hc_common.configured_machine: no host-name fallback) asks."""
    d = hc_once("ls")
    if x is not None or "/" not in t or not isinstance(d, dict) or not isinstance(d.get("terminals"), list):
        return ""
    p = own_parent()
    if not p:
        return ""
    if not same_address(t, p):
        if t.partition("/")[2] == p.partition("/")[2]:
            return f" This session's parent is `{p}`: reply to that address as it is."
        return ""
    text = " ".join(texts)
    if not texts or NOT_ONE_LINE.search(TERMINAL_TAG.sub("", text)):
        return (f" Only single-line text without {NOT_ONE_LINE_SHOWN} (a terminal id as `(t4)` aside) to this "
                f"session's parent (`{p}`) passes without asking: write 'and', '-' or ':' instead.")
    m = hc_common.configured_machine()
    if not m:
        return (" A reply to this session's parent passes without asking only when it starts with this machine's "
                "label, and this machine has no name: write it to ~/.config/my-herdr/machine-name.")
    if not text.startswith(f"{m} · "):
        return f" A reply to this session's parent (`{p}`) passes without asking only when it starts with '{m} · '."
    return None


def typed_command(sub, args):
    """What `hc send` TEXT or `hc keys` KEYS start in an agent's prompt (a `!` shell command or a slash command
    other than SAFE_SLASH), or None."""
    if sub == "send":
        for text in send_texts(args):
            t = text.replace("\n ; ", "\n").lstrip()   # lexer_text adds " ; " after each newline, quoted too
            if t.startswith("!"):
                return "a `!` shell command"
            m = SLASH.match(t)
            if m and m.group(1).lower() not in SAFE_SLASH:
                return f"the slash command /{m.group(1)}"
    elif sub == "keys":
        if any(BANG_KEY.match(k) for k in args):
            return "a `!` (shell mode)"
        if any(k.lower() == "slash" or k.startswith("/") for k in args):   # after esc/ctrl+u it starts the prompt
            return "a slash command"
    return None


def _rank(r):
    return 0 if not r else 3 if isinstance(r, Misaddressed) else 2 if isinstance(r, TypedCommand) else 1


def terminal(t):
    """The `hc ls --json` entry of the terminal named or addressed t, whatever its state; None if not found or hc
    fails. In `<m>/<t>`, m may be the machine's name, host or ssh target."""
    d = hc_once("ls")
    return hc_common.find_terminal(t, d.get("terminals") if isinstance(d, dict) else None, machine_name)


def not_live(x):
    """Why the hc ls entry x is not a live agent, for the ask message."""
    if not isinstance(x, dict):
        return "hc does not list it"
    if x.get("state") != "live":
        return f"its state is {x.get('state')!r}"
    p = x.get("agent")
    return f"it runs {hc_common.base(p)}" if isinstance(p, str) and p else "its program is unknown"


def hc_reason(w):
    """Why an `hc` command runs things on another machine, or None."""
    sub, pos, on, help_, dashes, last, i = None, [], False, False, False, 0, 1
    while i < len(w):
        x = w[i]
        if x and set(x) <= set("<>&"):   # a redirection and its target are not arguments
            if last == i - 1 and w[last].isdigit():   # the fd number before it (`2>&1`)
                if pos:
                    pos.pop()
                else:
                    sub = None
            if x == "<<<":                # a here-string is text, as typed_command reads it
                i += 1
            else:
                i += 2
            continue
        if dashes or not x.startswith("-"):
            last = i
            if sub is None:
                sub = x
            else:
                pos.append(x)
        elif x == "--":
            dashes = True                 # after `--` every word is an argument, `--help` too
        else:
            if x == "--on" or x.startswith("--on="):
                on = True
            if x in ("-h", "--help"):
                help_ = True
            if x in HC_VALUE_OPTS:
                i += 2
                continue
        i += 1
    if help_ and sub not in ("exec", "run"):
        return None   # `hc <sub> --help` prints the usage and does nothing else
    if sub in ("exec", "run") and on:
        return f"hc {sub} --on runs a command on another machine"
    if sub == "file" and on and pos and pos[0] in ("write", "edit"):
        return f"hc file {pos[0]} --on changes a file on another machine"
    if sub in TARGETED and pos:
        t = pos[0]
        if "/" in t:
            m, rest = t.split("/", 1)
            name = routed_name(m)
            if name:
                r = Misaddressed(f"`{m}` is the host name of the linked machine `{name}` (an <hc> tag's `from` "
                                 "carries it); hc reaches that machine by its name, and through the host it only "
                                 "reaches terminals that started one here, so this would be refused")
                r.right = f"{name}/{rest}"
                return r
        if sub in ("send", "keys"):
            x = terminal(t)
            # local or remote, unknown and hc failing included; a one-line reply to the own parent over a
            # one-way link passes
            hint = parent_reply(t, x, send_texts(pos[1:])) if sub == "send" and not hc_common.live_agent(x) else ""
            if hint is not None and not hc_common.live_agent(x):
                return NotLiveAgent(
                    f"hc {sub} {t}: the target is not a live agent ({not_live(x)}), so the text would be typed into "
                    "a shell. Check the address with `my-name --list`; to run a command use `hc run`, to stop a "
                    f"program `hc interrupt {t}`.{hint}")
            typed = typed_command(sub, pos[1:])
            if typed:
                return TypedCommand(f"hc {sub} types {typed} into {t}, an agent; it runs there as if the user typed "
                                    "it, without that session's hooks. Send it as plain text instead, or ask the user "
                                    "to type it there")
            return None   # a message to a live agent, here or on the other machine
        x = terminal(t) if "/" not in t else None   # a name may stand for a terminal on another machine
        address = x.get("address") if isinstance(x, dict) and isinstance(x.get("address"), str) else t
        if "/" not in address:
            return None   # a terminal on this machine
        what = {"put": "sends a file to", "interrupt": "interrupts", "kill": "ends", "attach": "takes over",
                "label": "sets labels on"}[sub]
        return f"hc {sub} {what} a terminal on another machine"
    return None


PUBLISH_FALLBACK = InOrder((r"(?i)\bmy[-_]web\b", r"share\b"), (r"(?i)\btailscale\b", r"\b(serve|funnel)\b"))


def no_redirections(words):
    """The words without each redirection, its target and the descriptor before it (`2>/dev/null`)."""
    out, skip = [], False
    for x in words:
        if x and set(x) <= set("<>&|"):     # `>|` too
            if out and out[-1].isdigit():
                out.pop()
            skip = True
        elif x and not skip:
            out.append(x)
        else:
            skip = False
    return out


def publish_reason(w):
    """Why a my-web or tailscale command (w[0]) publishes a local port, or None. An option before the subcommand may
    take a value (`tailscale --socket=/x serve`, `--socket /x serve`), so any word may be the subcommand."""
    args = no_redirections(w[1:])
    if base(w[0]) in MY_WEB:
        if args and (args[0] in ("share", "_share") or args[0][0] in "$`"):     # or one that cannot be read
            return Publishes("my-web share lets the other computer see a port of this one")
        return None
    for i, x in enumerate(args):
        if x in ("serve", "funnel"):
            rest = args[i + 1:]
            if rest and (rest[0] == "status" or rest[0] in ("-h", "--help", "-help")):
                return None
            return Publishes(f"tailscale {x} changes what the other computers of the tailnet can see of this one")
        if not x.startswith("-") and not (i and args[i - 1].startswith("-") and "=" not in args[i - 1]):
            return None     # another subcommand (`tailscale ping serve`)
    return None


def publish_by_variable(w, signed):
    """`TS="/mnt/c/…/tailscale.exe"; "$TS" serve 3000`: a program in a variable, in a command that names ours.
    signed: w[0] had its sign, which _reason takes off."""
    if base(w[0]) in TEXT_ONLY:
        return None
    names = [n for n, p in (("tailscale", r"(?i)tailscale"), ("my-web", r"(?i)my[-_]web")) if re.search(p, _whole[0])]
    for j, x in enumerate(w[:-1] if names else []):
        if x[:1] in ("$", "`") or j == 0 and signed:
            rest = no_redirections(w[j + 1:])
            for n in names:
                if rest and (rest[0] in ("serve", "funnel", "share", "_share") or rest[0].startswith("-")):
                    r = publish_reason([n, *rest])
                    if r:
                        return r
    return None


def host_of(arg):
    """The host an ssh/scp/sftp/rsync argument names: `user@host`, `host:path`, `ssh://user@host:22/x`."""
    a = re.sub(r"^(ssh|sftp|scp|rsync)://", "", arg)
    a = a.split("/", 1)[0] if "://" in arg else a
    a = a.rsplit("@", 1)[-1]
    if a.startswith("["):                     # [ipv6]:port
        a = a[1:].split("]", 1)[0]
    else:
        a = a.split(":", 1)[0]
    return a.strip().lower()


def copier_reason(w, hosts):
    """Why an ssh/scp/sftp/rsync command reaches a linked machine, or None. scp and rsync name a remote side
    as `host:path`; ssh and sftp take a bare host. `-J host` and `-o ProxyJump=/HostName=host` count too."""
    b = base(w[0])
    takes_value, needs_colon = VALUE_OPTS.get(b, set()), b in ("scp", "rsync")
    linked = lambda v: any(host_of(h) in hosts for h in v.split(","))
    i = 1
    while i < len(w):
        x = w[i]
        if b != "rsync" and re.match(r"-[A-Za-z0-9]", x):
            # a cluster of one-letter flags (getopt): the first that takes a value takes the rest or the next word
            for j, c in enumerate(x[1:], 1):
                if c in takes_value:
                    v = x[j + 1:]
                    if not v:
                        v = w[i + 1] if i + 1 < len(w) else ""
                        i += 1
                    if c == "J" and linked(v):
                        return f"{b} jumps through a linked machine"
                    m = re.match(r"(?i)\s*(proxyjump|hostname)\s*[= ]\s*(.*)", v) if c == "o" else None
                    if m and linked(m.group(2)):
                        return f"{b} reaches a linked machine through -o {m.group(1)}"
                    break
        elif not x.startswith("-") and (":" in x or not needs_colon) and host_of(x) in hosts:
            return f"{b} to a linked machine ({host_of(x)})"
        i += 1
    return None


def words(cmd):
    """The command's words (lexer_text reads $'...' and $"..." as the plain strings they are to the shell)."""
    try:
        lx = shlex.shlex(lexer_text(cmd), posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        return list(lx)
    except ValueError:
        return None


def segments(toks):
    segs, cur = [], []
    for t in toks:
        if t and set(t) <= set(";&|()"):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def reason(cmd, hosts=None, depth=0):
    """Why the Bash command runs things on another machine, or None. hosts: linked hosts, looked up once
    and only if the command has an ssh-like word. The strongest reason wins: Misaddressed (denied), then
    TypedCommand (asked, not lifted by the grant), then the rest."""
    if depth == 0:
        _seen.clear()
        _memo.clear()
        _work[0] = 0
        _whole[0] = cmd
    key = (cmd, depth)
    if hosts is None and key in _memo:
        return _memo[key]
    best = _reason(cmd, hosts, depth)
    if hosts is None:
        _memo[key] = best
    return best


def _reason(cmd, hosts, depth):
    best = None
    for text in readings(without_text_heredocs(cmd)):
        # Command substitutions run even inside double quotes (`echo "$(hc exec --on m ls)"`): read them too.
        if depth < 3:
            for code in substitutions(text):
                best = max(best, reason(code, hosts, depth + 1), key=_rank)
        toks = words(text)
        if toks is None:
            flat = re.sub(r"['\"\\]", "", text)
            if typed_fallback(text) or typed_fallback(flat):
                best = max(best, TypedCommand("a command that could not be read may type a `!` or slash command "
                                              "into an agent"), key=_rank)
            if FALLBACK.search(text) or FALLBACK.search(flat):
                best = max(best, "a command that could not be read names a remote hc form", key=_rank)
            if PUBLISH_FALLBACK.search(text) or PUBLISH_FALLBACK.search(flat):
                best = max(best, Publishes("a command that could not be read may publish a port to the tailnet"), key=_rank)
            continue
        for w in segments(toks):
            signed = w[0][:1] in ("$", "`")
            w = strip_wrappers([x.lstrip("`$") if j == 0 else x for j, x in enumerate(w)])
            if not w:
                continue
            best = max(best, publish_by_variable(w, signed), key=_rank)
            # a command behind a keyword or launcher (`do hc send`, `xargs sh -c`, `then ssh m`, `hc exec hc send`)
            r = None
            for i, tail in enumerate(command_starts(w, COMMANDS)):
                _work[0] += 1 if i else 0   # a tail after the segment itself: a copy of the rest of the segment
                if _work[0] > CLASSIFY_BUDGET:   # a deny already found stays a deny
                    return max(best, r, Unread("the command has too many nested parts to check in time"), key=_rank)
                if i and base(w[0]) == "hc" and base(tail[0]) in PUBLISHERS:
                    if next((x for x in no_redirections(w[1:]) if not x.startswith("-")), None) == "send":
                        continue    # words of a message: `hc send t1 please do my-web share`
                r = max(r, command_reason(tail, hosts, depth), key=_rank)
                if _rank(r) == 3:
                    return r
            best = max(best, r, key=_rank)
            if _rank(best) == 3:
                return best
    return best


WRAPPED_HC = InOrder((r"\bhc\b", r"\b(send|keys)\b"),)
COPIER_WORD = re.compile(r"\b(?:ssh|scp|sftp|rsync)\b(?!-)")        # not ssh-agent


def console_reason(w, hosts, depth):
    """The reason of what cmd, PowerShell or WSL runs. Encoded commands are asked by publish_gate alone."""
    b = base(w[0])
    how, text = console_code(w) or (None, "")
    if how in ("read", "moved") and depth < MAX_DEPTH:
        return reason(text, hosts, depth + 1)
    views = [v.lower() for v in console_views(text)] if how else []
    if any(PUBLISH_FALLBACK.search(v) for v in views):
        return Publishes(f"the command that {b} runs may publish a port to the tailnet")
    hit = any(FALLBACK.search(v) or WRAPPED_HC.search(v) for v in views)
    if not hit and any(COPIER_WORD.search(v) for v in views):
        hosts = linked_hosts() if hosts is None else hosts
        hit = any(re.search(r"(?<![\w.-])" + re.escape(h) + r"(?![\w.-])", v) for h in hosts or () for v in views)
    return Wrapped(f"a command for another console ({b}) that cannot be read safely names another machine or an "
                   "agent's terminal. Run it in Bash without the other console") if hit else None


def command_reason(w, hosts, depth):
    """The reason of one command (w[0] is its program)."""
    b, r = base(w[0]), None
    if b == "hc":
        r = hc_reason(w)
    if b in COMMANDS and depth < MAX_DEPTH:   # what sh -c, eval and hc exec|run start
        for code in shell_code([w[0], *no_redirections(w[1:])] if b == "hc" else w):    # `hc 2>/dev/null run "…"`
            r = max(r, reason(code, hosts, depth + 1), key=_rank)
    if b in COPIERS:
        hosts = linked_hosts() if hosts is None else hosts
        r = copier_reason(w, hosts) if hosts else None
    if b in CONSOLES:
        r = console_reason(w, hosts, depth)
    if (b == "ssh" or b in WINDOWS_SHELLS) and depth < MAX_DEPTH and PUBLISH_FALLBACK.search(" ".join(w[1:])):
        for x in w[1:]:         # the command they run is often one quoted word
            if not re.search(r"\s", x):
                continue
            inner = reason(x, hosts, depth + 1)
            if not isinstance(inner, Publishes) and not re.fullmatch(r"[\w\s./:=-]*", x) and PUBLISH_FALLBACK.search(x):
                inner = Publishes(f"the command that {b} runs may publish a port to the tailnet")   # not POSIX: by its text
            if isinstance(inner, Publishes):
                r = max(r, inner, key=_rank)
    if b in PUBLISHERS:
        r = publish_reason(w)
    return r


def decide(d):
    if d.get("tool_name") != "Bash":
        return
    ti = d.get("tool_input")
    cmd = ti.get("command", "") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        answer("ask", "Remote gate: command in an unexpected format.", rule="bad-input")
    # with ` and ^ (`echo a`hc …`` is a substitution) and without them (the escapes of cmd and PowerShell)
    bare = re.sub(r"['\"\\]", "", cmd)
    bare += "\n" + re.sub(r"[`^]", "", bare)
    if not re.search(r"(?i)\b(hc|ssh|scp|sftp|rsync|cmd)\b|my[-_]web|tailscale", bare):     # cmd: `cmd /c"hc …"`     # no \b: `scripts\my_web.py` lost its \
        return
    if len(cmd) > MAX_COMMAND:
        answer("deny", "Remote gate: a Bash command over %d KB is not checked (too long to parse in time): write it to a "
                       "file with the Write tool and run that file (`bash f.sh`)." % (MAX_COMMAND // 1024),
               rule="too-long")
    why = reason(cmd)
    if not why:
        return
    if isinstance(why, Misaddressed):
        answer("deny", f"Remote gate: {why}. Run the same command with `{why.right}` instead.", rule="misaddressed")
    if isinstance(why, Publishes):
        answer("ask", f"Remote gate: {why}. Needs the user's permission each time (my-grant does not lift it).",
               rule="publish-port")
    if isinstance(why, Wrapped):
        answer("ask", f"Remote gate: {why}. Needs the user's permission each time (my-grant does not lift it).",
               rule="wrapped")
    if isinstance(why, TypedCommand):
        answer("ask", f"Remote gate: {why}. Needs the user's permission each time (my-grant does not lift it).",
               rule="typed-command")
    until = active_grant()
    if until:
        # Shown to the user and logged (my-grant status lists it), like publish_gate.py's uses.
        cwd = d.get("cwd") if isinstance(d.get("cwd"), str) else None
        record_use("remote", cmd, cwd)
        hhmm = time.strftime("%H:%M", time.localtime(until))
        answer("allow", f"The user granted running things on other machines until {hhmm} (my-grant).",
               f"Command on another machine allowed by the grant (until {hhmm}). Did not grant it? "
               "Revoke: ! my-grant revoke")
    answer("ask", f"Remote gate: {why}; needs the user's permission. For a batch, the user can type "
                  "`! my-grant 2h`.", rule="remote")


def main():
    try:
        d = json.load(sys.stdin)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        answer("ask", "Remote gate: could not read the tool call; please confirm it yourself.", rule="bad-input")
    try:
        decide(d)
    except SystemExit:
        raise
    except Exception:   # a failure must not allow silently: ask
        answer("ask", "Remote gate: could not parse this command; please confirm it yourself.", rule="parse-error")


def run():   # the hook, in the child process deadline.supervise() starts
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        answer("ask", "Remote gate: internal error; please confirm this command yourself.", rule="internal")
