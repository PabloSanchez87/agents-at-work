"""The TCP proxy of my-web (scripts/web_proxy.py), over loopback servers on free ports."""
import os, random, socket, struct, sys, threading, time, types, unittest
from unittest import mock
from _platform import WINDOWS

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import web_proxy  # noqa: E402

T = 20   # seconds: a limit for a stuck test, never a measure


def has_ipv6():
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


class Case(unittest.TestCase):
    def server(self, handler, host="127.0.0.1"):
        """A server that runs handler(conn) for each connection; returns its address."""
        s = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
        s.bind((host, 0))
        s.listen(512)       # Windows refuses the ones that do not fit
        self.addCleanup(s.close)

        def one(c):
            with c:
                c.settimeout(T)
                try:
                    handler(c)
                except OSError:
                    pass

        def loop():
            while True:
                try:
                    c, _ = s.accept()
                except OSError:
                    return
                threading.Thread(target=one, args=(c,), daemon=True).start()
        threading.Thread(target=loop, daemon=True).start()
        return (host, s.getsockname()[1])

    def proxy(self, target, **kw):
        p = web_proxy.Proxy(target, **kw)
        p.start()
        self.addCleanup(p.close)
        return p

    def connect(self, p):
        try:
            c = socket.create_connection(("127.0.0.1", p.port), timeout=T)
        except ConnectionResetError:    # accepted and closed before connect() returned: one that is already closed
            c, other = socket.socketpair()
            other.close()
        self.addCleanup(c.close)
        return c

    @staticmethod
    def read_all(c):
        out = b""
        while True:
            try:
                d = c.recv(65536)
            except ConnectionError:     # closed with unread bytes: a reset on some platforms
                return out
            if not d:
                return out
            out += d

    @staticmethod
    def echo(c):
        while True:
            d = c.recv(65536)
            if not d:
                return
            c.sendall(d)

    def until(self, cond):
        end = time.monotonic() + T
        while not cond():
            self.assertLess(time.monotonic(), end, "never happened")
            time.sleep(0.01)


class Passing(Case):
    def test_bytes_both_ways_and_an_idle_connection_stays(self):
        c = self.connect(self.proxy(self.server(self.echo)))
        for msg in (b"one", b"\x00\xff" * 500):
            c.sendall(msg)
            got = b""
            while len(got) < len(msg):
                got += c.recv(65536)
            self.assertEqual(got, msg)
            time.sleep(0.2)

    def test_half_close_still_gets_the_whole_answer(self):
        def answer_after_eof(c):
            n = len(self.read_all(c))
            c.sendall(b"%d:" % n + b"z" * 300000)
        c = self.connect(self.proxy(self.server(answer_after_eof)))
        c.sendall(b"a" * 1000)
        c.shutdown(socket.SHUT_WR)
        self.assertEqual(self.read_all(c), b"1000:" + b"z" * 300000)

    def test_the_server_closing_ends_the_client(self):
        c = self.connect(self.proxy(self.server(lambda s: s.sendall(b"bye"))))
        self.assertEqual(self.read_all(c), b"bye")

    def test_a_broken_answer_does_not_look_whole(self):
        def breaks(s):
            s.sendall(b"half")
            s.recv(1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
        c = self.connect(self.proxy(self.server(breaks)))
        self.assertEqual(c.recv(4), b"half")
        c.sendall(b"x")
        with self.assertRaises(ConnectionError):
            c.recv(1)

    def test_a_slow_reader_gets_everything_with_bounded_memory(self):
        data = random.Random(1).randbytes(20 * 1024 * 1024)
        p = self.proxy(self.server(lambda s: s.sendall(data)))
        c = self.connect(p)
        self.until(lambda: any(len(s.out) == web_proxy.LIMIT for s in list(p._sides)))     # nobody reads: it stops there
        got, held = [], 0
        while True:
            d = c.recv(1 << 20)
            if not d:
                break
            got.append(d)
            held = max([held] + [len(s.out) for s in list(p._sides)])
        self.assertTrue(b"".join(got) == data, "other bytes")
        self.assertLessEqual(held, web_proxy.LIMIT)

    @unittest.skipUnless(has_ipv6(), "no IPv6 loopback here")
    def test_a_server_only_on_ipv6(self):
        c = self.connect(self.proxy(self.server(lambda s: s.sendall(b"six"), host="::1")))
        self.assertEqual(self.read_all(c), b"six")


class Refusing(Case):
    def test_nobody_behind_closes_the_connection_and_the_proxy_lives(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()
        p = self.proxy(free)
        self.assertEqual(self.read_all(self.connect(p)), b"")
        p.target = None
        self.assertEqual(self.read_all(self.connect(p)), b"")
        p.target = self.server(lambda s: s.sendall(b"back"))
        self.assertEqual(self.read_all(self.connect(p)), b"back")

    def test_past_its_time_an_open_connection_passes_nothing_more(self):
        over, got = [False], []

        def server(c):
            while True:
                d = c.recv(100)
                if not d:
                    return
                got.append(d)
                c.sendall(d)
        p = self.proxy(self.server(server), over=lambda: over[0])
        c = self.connect(p)
        c.sendall(b"in time")
        self.assertEqual(c.recv(100), b"in time")
        over[0] = True
        try:
            c.sendall(b"late")
        except ConnectionError:
            pass
        self.assertEqual(self.read_all(c), b"")
        self.assertEqual(self.read_all(self.connect(p)), b"")
        self.assertEqual(got, [b"in time"])

    def test_a_limit_of_connections(self):
        with mock.patch.object(web_proxy, "MOST", 2):
            p = self.proxy(self.server(self.echo))
            two = [self.connect(p) for _ in range(2)]
            for c in two:
                c.sendall(b"x")
                self.assertEqual(c.recv(1), b"x")
            self.assertEqual(self.read_all(self.connect(p)), b"")
            two[0].close()
            self.until(lambda: len(p._sides) == 2)
            c = self.connect(p)
            c.sendall(b"y")
            self.assertEqual(c.recv(1), b"y")

    @unittest.skipUnless(WINDOWS, "the limit of select() in Windows")
    def test_the_most_connections_fit_in_select(self):
        self.assertLessEqual(2 * web_proxy.MOST + 2, 512)       # python.org's; conda-forge's takes 2048 and hides it
        p = self.proxy(self.server(self.echo))
        open_ = [self.connect(p) for _ in range(web_proxy.MOST)]
        for c in open_:
            c.sendall(b"x")
            self.assertEqual(c.recv(1), b"x")
        self.assertEqual(self.read_all(self.connect(p)), b"")       # one more is refused, and the rest go on
        open_[0].sendall(b"y")
        self.assertEqual(open_[0].recv(1), b"y")
        self.assertTrue(p.alive())

    def test_no_socket_left_for_the_server_closes_only_that_connection(self):
        p = self.proxy(self.server(lambda s: s.sendall(b"hi")))
        c = socket.socket()
        self.addCleanup(c.close)
        c.settimeout(T)
        none_left = types.SimpleNamespace(**dict(vars(socket), socket=mock.Mock(side_effect=OSError(24, "too many open files"))))
        with mock.patch.object(web_proxy, "socket", none_left):     # the proxy's own, not the one accept() uses
            c.connect(("127.0.0.1", p.port))
            self.assertEqual(self.read_all(c), b"")
        self.assertEqual(self.read_all(self.connect(p)), b"hi")

    def test_checking_answers_the_nonce_and_never_touches_the_server(self):
        reached = []
        p = self.proxy(self.server(lambda s: reached.append(1)))
        p.checking = True
        c = self.connect(p)
        c.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        got = self.read_all(c)
        self.assertTrue(got.startswith(b"HTTP/1.0 200 "), got)
        self.assertTrue(got.endswith(b"\r\n\r\n" + p.nonce), got)
        self.assertEqual(reached, [])


class Cutting(Case):
    def test_cut_ends_open_connections_and_keeps_the_port(self):
        p = self.proxy(self.server(self.echo))
        c = self.connect(p)
        c.sendall(b"x")
        self.assertEqual(c.recv(1), b"x")
        p.cut()
        self.assertEqual(self.read_all(c), b"")
        self.assertEqual(self.read_all(self.connect(p)), b"")     # accepted and closed: the port is still ours
        self.assertTrue(p.alive())

    def test_close_gives_the_port_back(self):
        p = self.proxy(self.server(self.echo))
        c = self.connect(p)
        c.sendall(b"x")
        c.recv(1)
        p.close()
        self.assertFalse(p.alive())
        self.assertEqual(self.read_all(c), b"")
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", p.port), timeout=T)

    @unittest.skipUnless(WINDOWS, "only Windows lets two programs bind one port")
    def test_no_other_program_can_take_the_port(self):
        p = self.proxy(None)
        self.assertTrue(p._listener.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE))  # some refuse it anyway
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.assertRaises(OSError, s.bind, ("127.0.0.1", p.port))

    def test_the_port_can_be_kept_under_a_limit(self):
        # Fake sockets: which free ports the system offers, and in what order, depends on the machine.
        socks = [mock.Mock(**{"getsockname.return_value": ("127.0.0.1", n)}) for n in (61000, 60500, 50000)]
        fake = types.SimpleNamespace(**dict(vars(socket), socket=mock.Mock(side_effect=socks)))
        with mock.patch.object(web_proxy, "socket", fake):
            self.assertIs(web_proxy.Proxy._bind(60000), socks[2])
        self.assertEqual([s.close.called for s in socks], [True, True, False])

    def test_finished_connections_leave_nothing_behind(self):
        p = self.proxy(self.server(lambda s: s.sendall(b"a")))
        for _ in range(20):
            c = self.connect(p)
            self.read_all(c)
            c.close()       # until then the connection is half open, and the proxy rightly keeps it
        for c in [self.connect(p) for _ in range(3)]:
            c.close()
        self.until(lambda: not p._sides)


if __name__ == "__main__":
    unittest.main()
