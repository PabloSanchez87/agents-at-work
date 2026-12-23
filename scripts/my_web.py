#!/usr/bin/env -S python3 -I
"""my-web: see in one computer, at the same http://localhost:<port>, the web page the other one serves.

  my-web share <port> [<duration>]     on the computer that has the page: share it with the other one
                                       (8h by default, at most 12h; also 30m, 1h30m)
  my-web open <port> [--peer <name>]   on the computer you look from: a separate Chrome whose localhost is the other's
  my-web status                        what this computer shares and until when
  my-web close [<port>]                stop sharing (all of them without a port)

Ports: 3000, 4321, 5173, 8000, 8080. Only the other computer of the tailnet can see them, and only while shared."""
import hashlib, json, os, re, shutil, signal, subprocess, sys, time, uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))     # python3 -I leaves this folder out
import web_platform as plat  # noqa: E402
from web_proxy import Proxy  # noqa: E402

CATALOGUE = (3000, 4321, 5173, 8000, 8080)      # the same in the tailnet rule, here and in Chrome's rules
OFFSET = 10000
DEFAULT_S, MAX_S = 8 * 3600, 12 * 3600
LOOK_S, DOCKER_S = 5, 30        # how often share looks at who listens; at which container, when it is Docker
PORT_LABEL, UNTIL_LABEL = "my.web.port", "my.web.until"
PREFIX = "my-herdr-web-"        # of the Chrome profiles in the temp folder
MARK = "made-by-my-web"         # a file in each of them
NOT_FOUND = ("localhost", "*.localhost", "localhost.", "*.localhost.", "127.*", "::1", "::ffff:*", "0.0.0.0", "::",
             "*.localdomain", "*.docker.internal")       # names a hosts file usually points to this computer


class Refused(Exception):
    """Something my-web will not do; its text goes to the user."""


def now():          # module attributes: tests patch them
    return time.time()


def pause(s):
    time.sleep(s)


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


# ---------- what the user writes ----------

def parse_port(text):
    if text not in [str(p) for p in CATALOGUE]:
        raise Refused(f"port {text!r} is not one of {', '.join(map(str, CATALOGUE))}")
    return int(text)


def parse_duration(text):
    """Seconds of 2h, 30m, 1h30m (my-grant's format)."""
    m = re.fullmatch(r"(?:([0-9]{1,4})h)?(?:([0-9]{1,4})m)?", text)
    s = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 if m else 0
    if not 0 < s <= MAX_S:
        raise Refused(f"duration {text!r}: write it as 2h, 30m or 1h30m, at most {MAX_S // 3600}h")
    return s


def chrome_rules(ip):
    """Chrome's --host-resolver-rules: every loopback form of the catalogue goes to the other computer, and any other
    loopback address fails instead of showing a page of this one. The first rule that matches wins."""
    rules = [f"MAP {h}:{p} {ip}:{p + OFFSET}" for p in CATALOGUE for h in ("localhost", "127.0.0.1", "[::1]")]
    return ", ".join(rules + [f"MAP {h} ~NOTFOUND" for h in NOT_FOUND])


# ---------- tailscale and hc ----------

def run_json(argv, timeout=15):
    try:
        r = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
        return json.loads(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def tailscale_json(*args):
    d = run_json([*plat.tailscale(), *args, "--json"])
    if not isinstance(d, dict):
        raise Refused(f"`tailscale {' '.join(args)}` does not answer: is Tailscale running?")
    return d


def peer_name(p):
    return (p.get("DNSName") or p.get("HostName") or "?").split(".")[0]


def choose_peer(status, name=None):
    """(name, IPv4) of the other computer: the only one of the tailnet, or the one called name."""
    peers = [p for p in (status.get("Peer") or {}).values() if isinstance(p, dict)]
    names = ", ".join(sorted(peer_name(p) for p in peers))
    if name:
        peers = [p for p in peers if name.lower() in (peer_name(p).lower(), str(p.get("HostName")).lower())]
    if not peers:
        raise Refused(f"no computer called {name!r} in the tailnet (there are: {names or 'none'})" if name
                      else "there is no other computer in the tailnet")
    if len(peers) > 1:
        raise Refused(f"several computers in the tailnet: choose one with --peer ({names})")
    if not peers[0].get("Online"):
        raise Refused(f"{peer_name(peers[0])} is not connected to the tailnet")
    ip = next((a for a in peers[0].get("TailscaleIPs") or [] if re.fullmatch(r"[0-9]+(\.[0-9]+){3}", a)), None)
    if not ip:
        raise Refused(f"{peer_name(peers[0])} has no IPv4 address in the tailnet")
    return peer_name(peers[0]), ip


def peer_ip(status, name=None):
    return choose_peer(status, name)[1]


def served(status):
    """{tailnet port: where it goes} of `tailscale serve status --json`, in the foreground or not."""
    out = {}
    for part in [status, *(status.get("Foreground") or {}).values()]:
        for port, how in ((part or {}).get("TCP") or {}).items():
            out[int(port)] = (how or {}).get("TCPForward") or "?"
    return out


def hc(*args, timeout=15):
    """An hc command's JSON, or None. --json goes first: after the `--` of `hc run` it would be the program's."""
    exe = shutil.which("hc")
    return run_json([exe, args[0], "--json", *args[1:]], timeout) if exe else None


def terminals():
    """{port: entry of hc} of this machine's live terminals that share a port: our label and our name, both."""
    out = {}
    for p in CATALOGUE:
        d = hc("get", f"web-{p}")       # a name is unique among the live terminals of this machine
        labels = (d or {}).get("labels") or {}
        a = (d or {}).get("address") or ""
        if a and "/" not in a and d.get("state") == "live" and labels.get(PORT_LABEL) == str(p):
            out[p] = {"address": a, "until": labels.get(UNTIL_LABEL)}
    return out


# ---------- files of my-web: ~/.cache/my-herdr/web ----------

def folder():
    return Path(os.path.expanduser("~"), ".cache", "my-herdr", "web")


def close_request(port):
    return folder() / f"close-{port}"


def request_close(port):
    """A new file each time, so a link with that name is replaced and not followed."""
    folder().mkdir(parents=True, exist_ok=True)
    remove(close_request(port))
    with open(close_request(port), "x", encoding="utf-8"):
        pass


def result_file(port):
    """What the last share of port said: {"state": "shared" | "refused" | "ended", "text", "at"}."""
    return folder() / f"last-{port}.json"


def write_result(port, state, text):
    folder().mkdir(parents=True, exist_ok=True)
    tmp = folder() / f"last-{port}.json.tmp-{os.getpid()}"
    tmp.write_text(json.dumps({"state": state, "text": text, "at": now()}), encoding="utf-8")
    os.replace(tmp, result_file(port))


def read_result(port):
    try:
        d = json.loads(result_file(port).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and {"state", "text", "at"} <= set(d) else None
    except (OSError, ValueError):
        return None


def remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


# ---------- share ----------

def same_server(a, b):
    """Is b the server a was, maybe after a restart? All that is known of both must match."""
    return all(x is None or y is None or x == y for x, y in zip(a, b)) and any(
        x is not None and x == y for x, y in zip(a, b))


def unsure(a, b):
    """Two processes whose folder is not known (32-bit, or started as administrator, in Windows) may be two projects
    started with the same command."""
    return a.container is None and b.container is None and None in (a.cwd, b.cwd)


class Server:
    """Who listens on the port being shared: target, the address to connect to, and identity."""
    V4, V6 = ("127.0.0.1", "0.0.0.0"), ("::1", "::")

    def __init__(self, port):
        self.port, self.identity, self.target, self.program = port, None, None, None
        self._pids, self._looked = None, 0
        self._unread = 0            # times in a row that Docker has not said which container it is
        self._commands = set()      # a process may rewrite its own command line (a title): each one seen in it counts

    def look(self):
        """"none" (nobody listens), "same" (the one we know, or the first one) or the text of why not."""
        found = [x for x in plat.listeners(self.port) if x.address in self.V4 + self.V6]
        if not found:
            self._pids = None
            return "none"
        pids = sorted((x.address, x.pid or 0, x.program or "") for x in found)
        docker = self.identity is not None and self.identity.container is not None
        if pids == self._pids and docker and now() - self._looked < DOCKER_S:
            return "same"       # asking Docker is slow; a process is read every time
        ids = [plat.identity(x) for x in found]
        if any(x.pid is None and i.container is None for x, i in zip(found, ids)):
            if not docker:
                return f"the program on port {self.port} cannot be identified (another user's, or the system's)"
        if any(i.container is None and i.program in (None, "docker") for i in ids):
            if not docker:
                return f"Docker does not say which container has port {self.port}"
            self._unread, self._looked = self._unread + 1, now()
            if self._unread >= 3:
                return f"Docker does not say any more which container has port {self.port}"
            return "same" if pids == self._pids else "none"     # not known yet: nobody enters a new one
        self._unread = 0
        for x, i in zip(found[1:], ids[1:]):
            if not same_server(ids[0], i) or x.pid != found[0].pid and unsure(ids[0], i):
                return (f"two different programs listen on port {self.port}: "
                        + " and ".join(f"{x.program or '?'} (PID {x.pid}) on {x.address}" for x in found))
        new = ids[0]
        if self.identity is not None:
            known = pids == self._pids or new.command_hash in self._commands
            if not same_server(self.identity, new._replace(command_hash=self.identity.command_hash) if known else new):
                return f"another server took port {self.port} ({found[0].program or '?'}, PID {found[0].pid})"
            if unsure(self.identity, new) and not {x.pid for x in found} <= {pid for _, pid, _ in self._pids or ()}:
                return (f"the server on port {self.port} restarted and its folder cannot be read, so it may be another "
                        f"project's ({found[0].program or '?'}, PID {found[0].pid}): share it again if it is yours")
        self.identity = self.identity or new
        self._commands.add(new.command_hash)
        self._pids, self._looked = pids, now()
        v4 = any(x.address in self.V4 for x in found)
        self.target = ("127.0.0.1" if v4 else "::1", self.port)
        self.program = (f"container {ids[0].container}" if ids[0].container
                        else f"{found[0].program or '?'} (PID {found[0].pid})")
        return "same"


def first_look(port):
    s = Server(port)
    got = s.look()
    if got == "none":
        raise Refused(f"nothing listens on port {port} here: start the server first")
    if got != "same":
        raise Refused(got)
    return s


def check_free(port):
    """The tailnet port must be nobody's: not shared already, and no program of this computer on it."""
    tp = port + OFFSET
    if tp in served(tailscale_json("serve", "status")):
        raise Refused(f"port {port} is already shared: see `my-web status`")
    other = plat.tailnet_listeners([tp])
    if other:
        raise Refused(f"another program ({other[tp]}) listens on port {tp}, the one the other computer would use")


class Share:
    """One shared port, from the checks to the close. The proxy, `tailscale serve` and this process end together."""

    def __init__(self, port, until):
        self.port, self.until = port, until
        self.server = self.proxy = self.serve = None
        self.stop = None            # why to end, set by a signal
        self._next = 0

    def why_stop(self):
        """Asked to end, or out of time: the reason, or None. Also while starting: nothing is published after it."""
        if self.stop:
            return self.stop
        if now() >= self.until:
            return "its time ran out"
        return "closed" if close_request(self.port).exists() else None

    def start(self):
        self.server = first_look(self.port)
        check_free(self.port)
        self._open_proxy()
        if self.server.look() != "same":        # the checks above take some seconds
            raise Refused(f"the server on port {self.port} changed while starting: try again")
        self._publish()
        self.proxy.target = self.server.target      # nobody enters before it is all confirmed
        self._next = now() + LOOK_S

    def _open_proxy(self):
        """A proxy on a port that, seen from where tailscale runs, is ours and not another program's."""
        for _ in range(3):
            p = Proxy(None, lambda: now() >= self.until, below=plat.PROXY_PORT_BELOW)
            p.checking = True
            p.start()
            if plat.reaches_proxy(p.port, p.nonce):
                p.checking = False
                self.proxy = p
                return
            p.close()
        raise Refused("Windows does not reach the local proxy of my-web (three ports tried)")

    def _publish(self):
        tp, to = self.port + OFFSET, f"127.0.0.1:{self.proxy.port}"
        said = ""
        for _ in range(3):      # two serves started at the same instant: one may die
            if self.why_stop():
                raise Refused(self.why_stop())
            self.serve = plat.spawn_tied([*plat.tailscale(), "serve", f"--tcp={tp}", f"tcp://{to}"])
            for _ in range(30):
                if self.why_stop():
                    raise Refused(self.why_stop())
                if self.serve.poll() is not None:
                    said = (self.serve.stdout.read() or b"").decode("utf-8", "replace").strip()
                    break
                if served(tailscale_json("serve", "status")).get(tp) == to:
                    if self.why_stop():         # asked for while tailscale was answering
                        raise Refused(self.why_stop())
                    self._drain()
                    return
                pause(0.5)
            else:
                self._end_serve()
                said = "it did not publish the port in time"
            if "already exists" in said:
                raise Refused(f"port {self.port} is already shared by another `tailscale serve`")
        raise Refused(f"`tailscale serve` could not publish the port: {said[-300:] or 'no message'}")

    def _drain(self):
        """Nobody reads what serve prints from here on: a full pipe would stop it."""
        import threading
        out = self.serve.stdout
        threading.Thread(target=lambda: [None for _ in iter(lambda: out.read(4096), b"")], daemon=True).start()

    def step(self):
        """One look at everything that ends a share: the reason, or None to go on."""
        if self.why_stop():
            return self.why_stop()
        if self.serve.poll() is not None:
            return "`tailscale serve` ended"
        if not self.proxy.alive():
            return "the local proxy ended"
        if now() >= self._next or now() < self._next - LOOK_S:     # the clock may go back
            self._next = now() + LOOK_S
            got = self.server.look()
            if got not in ("none", "same"):
                return got
            self.proxy.target = self.server.target if got == "same" else None    # None: nobody enters until it is back
        return None

    def end(self):
        """In this order: the proxy's port stays ours, refusing everything, until tailscale has forgotten it, so no other
        program can take it while it is still published. False: tailscale did not forget it."""
        gone = True
        if self.proxy:
            self.proxy.cut()
            remove(close_request(self.port))    # tells `close` that it is ending. Without a proxy: another share's
        if self.serve:
            self._end_serve()
            gone = self._forgotten()
        if self.proxy:
            self.proxy.close()
        return gone

    def _end_serve(self):
        if self.serve.poll() is None:
            self.serve.terminate()
            try:
                self.serve.wait(5)
            except subprocess.TimeoutExpired:
                self.serve.kill()
                self.serve.wait(5)

    def _forgotten(self):
        """It takes tailscale a second or two. Not answering is not a yes: up to two minutes, refusing everything."""
        end = now() + 120       # by the clock: each question may take its whole limit
        while now() < end:
            remove(close_request(self.port))    # a second `close`: it is ending already
            try:
                if served(tailscale_json("serve", "status")).get(self.port + OFFSET) != f"127.0.0.1:{self.proxy.port}":
                    return True
            except Refused:
                pass
            pause(0.5)
        return False


def serve_until(port, until):
    """The share itself, in this process until it ends. 0: it was shared; 1: it could not be. A close request already
    there counts: whoever starts a share removes the old ones first."""
    share = Share(port, until)

    def on_signal(*_):
        share.stop = "closed"
    for s in plat.stop_signals():
        signal.signal(s, on_signal)
    shared = False
    try:
        try:
            plat.tie_children()
        except OSError as e:
            raise Refused(f"what my-web starts could not be tied to it, so nothing was shared: {e}")
        share.start()
        shared = True
        text = (f"sharing http://localhost:{port} ({share.server.program}) until {clock(until)}\n"
                f"on the other computer: my-web open {port}")
        write_result(port, "shared", text)
        print(text, flush=True)
        while True:
            why = share.step()
            if why:
                break
            pause(0.5)
        text = f"port {port} is not shared any more: {why}"
    except Refused as e:
        text = str(e)
    except BaseException:
        text = "my-web failed"
        raise
    finally:
        if not share.end():
            text += (f". WARNING: tailscale may still publish port {port + OFFSET}: check "
                     "`tailscale serve status --json`")
        write_result(port, "ended" if shared else "refused", text)
    print(text if shared else f"my-web: {text}", file=sys.stdout if shared else sys.stderr, flush=True)
    return 0 if shared else 1


def cmd_share(port, seconds):
    until = now() + seconds
    if port in terminals():
        raise Refused(f"port {port} is already shared: see `my-web status`")
    first_look(port)        # the common mistakes are told at once, before a terminal is started
    check_free(port)
    remove(close_request(port))     # an old one, of a share that did not see it
    if not os.environ.get("HC_TERMINAL_ID") or not shutil.which("hc"):
        return serve_until(port, until)         # no herdr: in this terminal
    remove(result_file(port))
    until = int(until)
    # --outlive-parent: the page goes on until its time when the agent that shared it ends
    t = hc("run", "--bg", "--rm", "--outlive-parent", "--name", f"web-{port}", "--cwd", os.path.expanduser("~"),
           "--label", f"{PORT_LABEL}={port}", "--label", f"{UNTIL_LABEL}={until}", "--",
           *plat.self_command(["_share", str(port), str(until)]))
    if t is None:
        raise Refused("herdr could not start the terminal of the share")
    for _ in range(180):
        d = read_result(port)
        if d:
            if d["state"] != "shared":
                raise Refused(d["text"])
            print(d["text"])
            return 0
        pause(0.5)
    request_close(port)         # it must not start later, once the user was told it did not
    t = terminals().get(port)
    if t:
        hc("kill", t["address"])
    raise Refused("the share did not start in time, and it was stopped")


def cmd_share_inside(port, until):
    """`_share`: what cmd_share starts in the share's own terminal."""
    if not now() < until <= now() + MAX_S + 60:
        text = "the end of the share is not within the limit"
        write_result(port, "refused", text)     # cmd_share is waiting for it
        raise Refused(text)
    return serve_until(port, until)


# ---------- status and close ----------

def cmd_status():
    ours, shown = terminals(), False
    try:
        published = served(tailscale_json("serve", "status"))
    except Refused as e:
        published = {}
        print(f"warning: {e}")
    for p in CATALOGUE:
        if p in ours and p + OFFSET in published:
            u = ours[p]["until"]
            print(f"{p}: shared until {clock(int(u)) if str(u).isdigit() else '?'} (terminal web-{p}, {ours[p]['address']})")
        elif p in ours:
            print(f"{p}: starting or ending (terminal web-{p}, {ours[p]['address']})")
        elif p + OFFSET in published:
            print(f"{p}: shared by a `tailscale serve` outside herdr")
        else:
            d = read_result(p)
            if d and d["state"] == "ended" and now() - d["at"] < MAX_S:
                print(f"{p}: ended at {clock(d['at'])}: {d['text']}")
            continue
        shown = True
    for tp, program in sorted(plat.tailnet_listeners([p + OFFSET for p in CATALOGUE]).items()):
        if tp not in published:
            print(f"warning: {program} listens on port {tp}, and the other computer can reach it without my-web")
    if not shown:
        print("nothing is shared from this computer")
    try:
        clean_profiles(plat.temp_dir())
    except OSError:
        pass
    return 0


def cmd_close(port=None):
    ours = terminals()
    try:
        published = served(tailscale_json("serve", "status"))
    except Refused:
        published = {p + OFFSET: "?" for p in CATALOGUE}        # not known: ask every share to end
    ports = [p for p in ([port] if port else CATALOGUE) if p in ours or p + OFFSET in published]
    if not ports:
        print(f"port {port} is not shared" if port else "nothing is shared from this computer")
        return 0
    for p in ports:
        request_close(p)        # share looks for it, ends in order and removes it
    failed = 0
    for p in ports:
        answered = True
        for _ in range(25):     # 5 s for the share to cut its connections; it removes the request then
            if not close_request(p).exists():
                break
            pause(0.2)
        else:
            answered = False
            t = terminals().get(p)
            if t and p in ours and t["address"] == ours[p]["address"]:      # the same one that was asked to end
                hc("kill", t["address"])
        gone = unpublished(p, 25 if answered or p in ours else 1)
        if gone is not None:
            remove(close_request(p))    # otherwise it stays, for a share that is slow to look
        if gone:
            print(f"port {p} is not shared any more")
        elif gone is None:
            failed = 1
            print(f"asked port {p} to stop, but Tailscale does not answer: check it with `my-web status`",
                  file=sys.stderr)
        else:
            failed = 1
            print(f"port {p} is still published, by a `tailscale serve` that is not my-web's or did not end: close it "
                  "where it runs", file=sys.stderr)
    return failed


def unpublished(port, seconds):
    """True: tailscale does not have the port (it takes a moment to forget it). None: it does not answer."""
    got = None
    for _ in range(2 * seconds):
        try:
            if port + OFFSET not in served(tailscale_json("serve", "status")):
                return True
            got = False
        except Refused:
            got = None
        pause(0.5)
    return got


# ---------- open ----------

def clean_profiles(temp):
    """Removes the profiles whose Chrome ended: real folders directly in temp, with our name and the mark profile() left.
    One made less than a minute ago may belong to a Chrome that is still starting."""
    for d in os.scandir(temp):
        if (re.fullmatch(re.escape(PREFIX) + r"[0-9a-f]{12}-[0-9a-f]{8}", d.name) and d.is_dir(follow_symlinks=False)
                and not os.path.islink(d.path) and not is_junction(d.path) and os.path.isfile(os.path.join(d.path, MARK))
                and abs(now() - d.stat(follow_symlinks=False).st_ctime) > 60 and not plat.chrome_alive(d.path)):
            shutil.rmtree(d.path, ignore_errors=True)
            if os.path.isdir(d.path):       # a file in use: keep the mark, for the next time
                Path(d.path, MARK).touch()


def is_junction(path):
    """A junction of Windows is a folder to Python: its target must not be emptied."""
    try:
        return os.path.realpath(path) != os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    except OSError:
        return True


def profile(temp, rules):
    """The profile of the Chrome already open with these rules, or a new one."""
    key = PREFIX + hashlib.sha256(rules.encode()).hexdigest()[:12] + "-"
    for d in sorted(os.scandir(temp), key=lambda d: d.name):
        if d.name.startswith(key) and d.is_dir(follow_symlinks=False) and plat.chrome_alive(d.path):
            return Path(d.path)
    new = Path(temp, key + uuid.uuid4().hex[:8])
    (new / "Default").mkdir(parents=True)
    (new / MARK).touch()
    (new / "Default" / "Preferences").write_text(json.dumps({"download": {"prompt_for_download": True}}), encoding="utf-8")
    return new


def chrome_command(exe, where, rules, port):
    return [*exe, f"--user-data-dir={plat.native(where)}", f"--host-resolver-rules={rules}", "--no-first-run",
            "--no-default-browser-check", "--disable-background-mode", "--disable-sync", "--disable-quic",
            "--new-window", f"http://localhost:{port}/"]


def cmd_open(port, peer=None):
    name, ip = choose_peer(tailscale_json("status"), peer)
    got = plat.probe(ip, port + OFFSET, f"localhost:{port}")
    if got == "closed":
        raise Refused(f"not shared: run `my-web share {port}` on {name}")
    if got == "silent":
        raise Refused(f"{name} shares port {port}, but its server does not answer: is it running?")
    exe = plat.chrome()
    if not exe:
        raise Refused("Chrome is not installed in Windows")
    rules, temp = chrome_rules(ip), plat.temp_dir()
    clean_profiles(temp)
    plat.launch_detached(chrome_command(exe, profile(temp, rules), rules, port))
    print(f"opened http://localhost:{port} of {name} in a separate Chrome"
          + (" (the server is slow to answer)" if got == "slow" else ""))
    return 0


# ---------- command line ----------

def main(argv):
    try:
        if not argv or argv[0] in ("-h", "--help", "help"):
            print(__doc__.strip())
            return 0
        sub, args = argv[0], argv[1:]
        if sub == "share" and len(args) in (1, 2):
            return cmd_share(parse_port(args[0]), parse_duration(args[1]) if len(args) == 2 else DEFAULT_S)
        if sub == "_share" and len(args) == 2 and re.fullmatch(r"[0-9]{1,12}", args[1]):
            return cmd_share_inside(parse_port(args[0]), int(args[1]))
        if sub == "open" and len(args) == 1:
            return cmd_open(parse_port(args[0]))
        if sub == "open" and len(args) == 3 and args[1] == "--peer" and args[2]:
            return cmd_open(parse_port(args[0]), args[2])
        if sub == "status" and not args:
            return cmd_status()
        if sub == "close" and len(args) <= 1:
            return cmd_close(parse_port(args[0]) if args else None)
        raise Refused("wrong arguments: see `my-web --help`")
    except (Refused, OSError) as e:
        print(f"my-web: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
