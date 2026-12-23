"""The TCP proxy of my-web (scripts/my_web.py): one local port in front of the server being shared.

It exists because ending `tailscale serve` does not end the connections already open through it (a WebSocket went on
working): they pass through here, so cut() ends them all. Bytes are passed on untouched, each way on its own (one side
may finish sending and still receive), with at most LIMIT bytes held per direction. Nothing is cut for being idle."""
import os, secrets, selectors, socket, struct, threading, time

LIMIT = 64 * 1024
# Connections at once: past it new ones are closed (a page opens a few dozen). Each one is two sockets, and select() in
# Windows takes 512 in all (in python.org's builds), with the listener and the wake-up.
MOST = 250 if os.name == "nt" else 512


class _Side:
    """One socket of a connection: what is waiting to be written to it, and how far its two directions got."""

    def __init__(self, sock):
        self.sock, self.out = sock, bytearray()
        self.peer = None
        self.read_done = self.write_done = False    # it sent EOF / we passed the other side's EOF on to it
        self.connecting = False
        self.events = 0


class Proxy:
    """target: (host, port) or None (nobody to pass to: new connections are closed). over(): asked before every
    round of work; once true everything is cut, also what was already open. While checking is true a connection gets the nonce as an HTTP answer and never reaches the target.
    below: take a free port under this one (Windows keeps ranges of high ports for itself: a WSL port inside one is
    never reachable from Windows)."""

    def __init__(self, target=None, over=lambda: False, below=65536):
        self.target, self.over = target, over
        self.checking = False
        self.nonce = secrets.token_hex(16).encode()
        self._cut = self._stop = False
        self._sides = set()
        self._listener = self._bind(below)
        self._listener.listen(128)
        self._listener.setblocking(False)
        self.port = self._listener.getsockname()[1]
        self._sel = selectors.DefaultSelector()
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._done = threading.Event()      # set each time the loop has carried out a cut
        self._thread = threading.Thread(target=self._loop, name="web-proxy", daemon=True)

    @staticmethod
    def _bind(below):
        tried = []
        try:
            for _ in range(200):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):      # Windows lets others share a port otherwise
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                s.bind(("127.0.0.1", 0))
                if s.getsockname()[1] < below:
                    return s
                tried.append(s)      # held until the end, so the system offers another one
            raise OSError("no free port under %d" % below)
        finally:
            for s in tried:
                s.close()

    def start(self):
        self._sel.register(self._listener, selectors.EVENT_READ)
        self._sel.register(self._wake_r, selectors.EVENT_READ)
        self._thread.start()

    def cut(self, timeout=5):
        """Ends every connection and refuses new ones; the port stays ours, so no other program can take it while
        `tailscale serve` still points at it."""
        self._cut = True
        self._wake()
        self._done.wait(timeout)

    def close(self, timeout=5):
        """cut() and give the port back."""
        self._cut = self._stop = True
        self._wake()
        if self._thread.is_alive():
            self._thread.join(timeout)
        else:       # never started
            for x in (self._listener, self._wake_r, self._wake_w, self._sel):
                x.close()

    def alive(self):
        return self._thread.is_alive()

    def _wake(self):
        try:
            self._wake_w.send(b"x")
        except OSError:
            pass

    # ---------- the loop (its own thread; only it touches the sockets) ----------

    def _loop(self):
        try:
            while not self._stop:
                ready = self._sel.select(1)
                if not self._cut and self.over():       # before passing a byte: after a suspend too
                    self._cut = True
                for key, ev in ready if not self._cut else [x for x in ready if x[0].data is None]:
                    if key.fileobj is self._listener:
                        self._accept()
                    elif key.fileobj is self._wake_r:
                        self._drain_wake()
                    elif key.data in self._sides:       # not closed by an earlier event of this round
                        self._serve(key.data, ev)
                if self._cut:
                    for s in list(self._sides):
                        self._end(s)
                    self._done.set()
        finally:
            for s in list(self._sides):
                self._end(s)
            self._listener.close()
            self._wake_r.close()
            self._wake_w.close()
            self._sel.close()
            self._done.set()

    def _drain_wake(self):
        try:
            self._wake_r.recv(4096)
        except OSError:
            pass

    def _accept(self):
        try:
            sock, _ = self._listener.accept()
        except (BlockingIOError, InterruptedError, ConnectionError):
            return
        except OSError:         # no descriptors left: the listener stays ready, so do not spin
            time.sleep(0.05)
            return
        target = self.target    # read once: share changes it from its own thread
        if self._cut or not (self.checking or target) or len(self._sides) >= 2 * MOST:
            sock.close()
            return
        client = _Side(sock)
        self._tune(sock)
        self._sides.add(client)
        if self.checking:
            client.out += (b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\nContent-Length: %d\r\n\r\n"
                           % len(self.nonce)) + self.nonce
        else:
            family = socket.AF_INET6 if ":" in target[0] else socket.AF_INET
            try:
                server = client.peer = _Side(socket.socket(family, socket.SOCK_STREAM))
                server.peer = client
                self._sides.add(server)
                self._tune(server.sock)
                server.connecting = True
                server.sock.connect(target)
            except (BlockingIOError, InterruptedError):
                pass
            except OSError:
                self._end(client)
                return
        self._watch(client)

    @staticmethod
    def _tune(sock):
        sock.setblocking(False)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

    def _serve(self, s, ev):
        try:
            if s.connecting:
                err = s.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if err:
                    raise OSError(err, "connect")
                s.connecting = False
            if ev & selectors.EVENT_READ:
                self._read(s)
            if ev & selectors.EVENT_WRITE and s.out:
                try:
                    del s.out[:s.sock.send(s.out)]
                except (BlockingIOError, InterruptedError):
                    pass
            self._pass_eof(s)
            if s.peer:
                self._pass_eof(s.peer)
        except OSError:
            self._end(s, broken=True)
            return
        if s.read_done and s.write_done and (s.peer is None or (s.peer.read_done and s.peer.write_done)):
            self._end(s)
        else:
            self._watch(s)

    def _read(self, s):
        room = LIMIT - len(s.peer.out) if s.peer else LIMIT
        if room <= 0:
            return
        try:
            data = s.sock.recv(room)
        except (BlockingIOError, InterruptedError):
            return
        if not data:
            s.read_done = True
        elif s.peer:
            s.peer.out += data

    @staticmethod
    def _pass_eof(s):
        """The other side finished and all it sent is written: tell this one (shutdown), once."""
        if not s.write_done and not s.connecting and not s.out and (s.peer is None or s.peer.read_done):
            s.write_done = True
            s.sock.shutdown(socket.SHUT_WR)

    def _watch(self, s):
        """Asks for the events each side of the connection can use now."""
        for x in (s, s.peer):
            if x is None:
                continue
            want = 0
            if x.connecting or x.out:
                want |= selectors.EVENT_WRITE
            if not x.connecting and not x.read_done and (x.peer is None or len(x.peer.out) < LIMIT):
                want |= selectors.EVENT_READ
            if want == x.events:
                continue
            if not x.events:
                self._sel.register(x.sock, want, x)
            elif not want:
                self._sel.unregister(x.sock)
            else:
                self._sel.modify(x.sock, want, x)
            x.events = want

    def _end(self, s, broken=False):
        """broken: one side failed, so the other gets a reset too and not a normal end, which would pass a half answer
        off as a whole one."""
        for x in (s, s.peer):
            if x is None or x not in self._sides:
                continue
            if broken:
                try:
                    x.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
                except OSError:     # Windows refuses it on a connection already reset
                    pass
            self._sides.discard(x)
            if x.events:
                self._sel.unregister(x.sock)
                x.events = 0
            x.sock.close()
