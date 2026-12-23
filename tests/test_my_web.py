"""my-web (scripts/my_web.py) with a fake platform, tailscale, hc and clock: no network, no Chrome, no real home."""
import contextlib, io, json, os, signal, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
from _home import home_env
from _platform import posix_only, rmtree

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import my_web  # noqa: E402
from web_platform import Identity, Listener  # noqa: E402

PEER = {"HostName": "lap", "DNSName": "lap.tail1.example.", "Online": True, "TailscaleIPs": ["2001:db8::1", "192.0.2.9"]}
NODE = Identity("node", "h1", "/app", None)
T0 = 1_000_000.0


class FakeServe:
    """The process of `tailscale serve`."""

    def __init__(self, world, argv):
        self.world, self.code, self.stdout = world, None, io.BytesIO(b"")
        self.tp, self.to = int(argv[2].split("=")[1]), argv[3].replace("tcp://", "")
        world.serves.append(self)
        if world.serve_fails:
            self.code, self.stdout = 1, io.BytesIO(world.serve_fails.pop(0))
        elif not world.serve_mute:
            world.published[self.tp] = self.to

    def poll(self):
        return self.code

    def terminate(self):
        self.world.log.append("serve ends")
        self.code = 0
        self.world.published.pop(self.tp, None)

    def wait(self, timeout=None):
        return self.code


class FakeProxy:
    def __init__(self, world, target, over):
        self.world, self.target, self.over, self.checking = world, target, over, False
        self.port, self.nonce, self.live = 40000 + len(world.proxies), b"n", True
        world.proxies.append(self)

    def start(self):
        pass

    def alive(self):
        return self.live

    def cut(self):
        self.world.log.append("cut")

    def close(self):
        self.world.log.append("close, still published" if self.world.published else "close")


class World(unittest.TestCase):
    """The fake of everything around my-web; self.listen is who listens on the port, with its identity."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.home)
        self.time, self.log, self.proxies, self.serves, self.published, self.terms = T0, [], [], [], {}, {}
        self.serve_fails, self.serve_mute, self.reach, self.foreign = [], False, [True], {}
        self.listen = [(Listener("127.0.0.1", 5173, 10, "node"), NODE)]
        self.peers, self.calls, self.identity_calls = {"k": PEER}, [], 0
        self.at = []    # [(time, function)]: what happens while my-web waits
        self.temp = Path(self.home, "wintemp")
        self.temp.mkdir()
        self.alive, self.launched, self.probed = set(), [], []
        self.probe_says, self.exe = "alive", ["chrome.exe"]
        p = self
        fakes = dict(
            listeners=lambda port: [x for x, _ in p.listen if x.port == port],
            identity=self.identity,
            tailnet_listeners=lambda ports: {k: v for k, v in p.foreign.items() if k in ports},
            tailscale=lambda: ["tailscale"], tie_children=lambda: p.log.append("tied"),
            spawn_tied=lambda argv: FakeServe(p, argv), stop_signals=lambda: [],
            reaches_proxy=lambda port, nonce: p.reach.pop(0) if len(p.reach) > 1 else p.reach[0],
            self_command=lambda args: ["py", "my_web.py", *args], temp_dir=lambda: p.temp, native=lambda path: f"W:{path}",
            chrome=lambda: p.exe, chrome_alive=lambda d: str(d) in p.alive, launch_detached=lambda argv: p.launched.append(argv),
            probe=lambda *a: (p.probed.append(a), p.probe_says)[1])
        for name, f in fakes.items():
            self.patch(my_web.plat, name, f)
        for name, f in (("now", lambda: p.time), ("pause", self.pause), ("tailscale_json", self.tailscale), ("hc", self.hc),
                        ("Proxy", lambda target, over, below: FakeProxy(p, target, over))):
            self.patch(my_web, name, f)
        env = home_env(self.home)
        env.pop("HC_TERMINAL_ID", None)
        q = mock.patch.dict(os.environ, env, clear=True)
        q.start()
        self.addCleanup(q.stop)

    def patch(self, where, name, f):
        q = mock.patch.object(where, name, f)
        q.start()
        self.addCleanup(q.stop)

    def identity(self, listener):
        self.identity_calls += 1
        return next(i for x, i in self.listen if x == listener)

    def listens(self, pid, identity, program="node"):
        self.listen = [(Listener("127.0.0.1", 5173, pid, program), identity)]

    def pause(self, s):
        self.time += s
        self.assertLess(self.time, T0 + 200_000, "my-web never ends")
        for x in [x for x in self.at if x[0] <= self.time]:
            self.at.remove(x)
            x[1]()

    def after(self, s, f):
        self.at.append((self.time + s, f))

    def tailscale(self, *args):
        if args == ("status",):
            return {"Peer": self.peers}
        return {"Foreground": {f"s{p}": {"TCP": {str(p): {"TCPForward": to}}} for p, to in self.published.items()}}

    def hc(self, *args, timeout=15):
        self.calls.append(args)
        if args[0] == "get":
            return next((t for t in self.terms.values() if args[1] in (t["name"], t["address"])), None)
        if args[0] == "kill":
            self.terms.pop(args[1])
            return {}
        return {"address": "t9"}

    def terminal(self, port, address="t9", **kw):
        self.terms[address] = dict({"name": f"web-{port}", "address": address, "state": "live",
                                    "labels": {"my.web.port": str(port), "my.web.until": "2000000"}}, **kw)

    def request_close(self, port=5173):
        my_web.request_close(port)

    def run_web(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = my_web.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class Words(unittest.TestCase):
    def test_ports(self):
        self.assertEqual(my_web.parse_port("5173"), 5173)
        for t in ("5432", "+5173", "5173;x", "15173", " 5173", "05173", ""):
            with self.assertRaises(my_web.Refused, msg=t):
                my_web.parse_port(t)

    def test_durations(self):
        for t, s in (("8h", 28800), ("30m", 1800), ("1h30m", 5400), ("12h", 43200)):
            self.assertEqual(my_web.parse_duration(t), s)
        for t in ("0m", "13h", "12h1m", "2", "", "h", "-1h", "1h 30m", "1h\n"):
            with self.assertRaises(my_web.Refused, msg=t):
                my_web.parse_duration(t)

    def test_rules_order(self):
        r = my_web.chrome_rules("192.0.2.9").split(", ")
        self.assertEqual(r[:3], ["MAP localhost:3000 192.0.2.9:13000", "MAP 127.0.0.1:3000 192.0.2.9:13000",
                                 "MAP [::1]:3000 192.0.2.9:13000"])
        self.assertEqual(r[-11:], [f"MAP {h} ~NOTFOUND" for h in (
            "localhost", "*.localhost", "localhost.", "*.localhost.", "127.*", "::1", "::ffff:*", "0.0.0.0", "::",
            "*.localdomain", "*.docker.internal")])
        self.assertEqual(len(r), 5 * 3 + 11)

    def test_peer(self):
        one = {"Peer": {"a": PEER}}
        two = {"Peer": {"a": PEER, "b": dict(PEER, HostName="srv", DNSName="srv.x.", TailscaleIPs=["192.0.2.7"])}}
        self.assertEqual(my_web.peer_ip(one), "192.0.2.9")
        self.assertEqual(my_web.peer_ip(two, "SRV"), "192.0.2.7")
        for status, name, says in ((two, None, "lap, srv"), (two, "x", "lap, srv"), ({"Peer": None}, None, "no other"),
                                   ({"Peer": {"a": dict(PEER, Online=False)}}, None, "not connected"),
                                   ({"Peer": {"a": dict(PEER, TailscaleIPs=["2001:db8::1"])}}, None, "no IPv4")):
            with self.assertRaisesRegex(my_web.Refused, says):
                my_web.peer_ip(status, name)

    def test_same_server(self):
        same = my_web.same_server
        self.assertTrue(same(NODE, NODE))
        self.assertFalse(same(NODE, NODE._replace(cwd="/other")))
        self.assertFalse(same(NODE, NODE._replace(command_hash="h2")))
        self.assertTrue(same(NODE, NODE._replace(cwd=None)))
        self.assertFalse(same(Identity(None, None, None, None), Identity(None, None, None, None)))
        self.assertFalse(same(Identity("docker", None, None, "shop/web"), Identity("docker", None, None, "shop/api")))

    def test_wrong_arguments(self):
        for argv in (["share"], ["share", "5173", "1h", "x"], ["open"], ["open", "5173", "--peer"], ["status", "x"], ["x"],
                     ["_share", "5173", "1e3"], ["close", "1", "2"]):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(my_web.main(argv), 1, argv)
            self.assertIn("my-web", err.getvalue())


class ShareStart(World):
    def refused(self, says, *argv):
        code, out, err = self.run_web("share", "5173", *argv)
        self.assertEqual(code, 1, out)
        self.assertRegex(err, says)

    def test_nobody_listens(self):
        self.listen = []
        self.refused("nothing listens on port 5173")
        self.assertEqual((self.proxies, self.serves), ([], []))

    def test_two_different_programs(self):
        self.listen.append((Listener("::1", 5173, 11, "python3"), Identity("python3", "h2", "/b", None)))
        self.refused(r"two different programs.*node \(PID 10\) on 127.0.0.1 and python3 \(PID 11\) on ::1")

    def test_the_same_program_on_both_and_docker_are_one(self):
        docker = Identity("docker", None, None, "shop/web")
        for listen, target in (
                ([(Listener("127.0.0.1", 5173, 10, "node"), NODE), (Listener("::1", 5173, 12, "node"), NODE)], "127.0.0.1"),
                ([(Listener("0.0.0.0", 5173, 10, "com.docker.backend"), docker),
                  (Listener("::1", 5173, 11, "wslrelay"), docker)], "127.0.0.1"),
                ([(Listener("::", 5173, None, None), docker)], "::1"), ([(Listener("::1", 5173, 10, "node"), NODE)], "::1")):
            self.listen = listen
            self.assertEqual(my_web.first_look(5173).target, (target, 5173))

    def test_only_another_address_is_nobody(self):
        self.listen = [(Listener("192.0.2.5", 5173, 10, "node"), NODE)]
        self.refused("nothing listens")

    def test_an_unreadable_program_is_refused(self):
        self.listen = [(Listener("127.0.0.1", 5173, None, None), Identity(None, None, None, None))]
        self.refused("cannot be identified")

    def test_tailnet_port_taken(self):
        self.published[15173] = "localhost:1"
        self.refused("already shared")
        self.assertEqual(self.published, {15173: "localhost:1"})      # somebody else's: untouched
        self.published.clear()
        self.foreign = {15173: "game"}
        self.refused(r"another program \(game\) listens on port 15173")

    def test_the_proxy_must_be_reached_from_windows(self):
        self.reach = [False, False, True]
        self.after(5, self.request_close)
        self.assertEqual(self.run_web("share", "5173")[0], 0)
        self.assertEqual(len(self.proxies), 3)
        self.assertFalse(self.proxies[2].checking)
        self.serves.clear()
        self.reach = [False]
        self.refused("does not reach the local proxy")
        self.assertEqual(self.serves, [])

    def test_publishing_again_after_the_start_race_but_not_over_another(self):
        self.serve_fails = [b"", b"boom"]
        self.after(5, self.request_close)
        self.assertEqual(self.run_web("share", "5173")[0], 0)
        for fails, says in (([b"error: listener already exists for port 15173"], "already shared by another"),
                            ([b"a", b"b", b"c: denied"], "could not publish the port: c: denied")):
            self.serve_fails = fails
            self.refused(says)
            self.assertEqual(self.published, {})
        self.serve_mute = True
        self.refused("in time")

    def test_duration_limits(self):
        self.refused("at most 12h", "13h")
        code, _, err = self.run_web("_share", "5173", str(int(self.time) + 13 * 3600))
        self.assertEqual(code, 1)
        self.assertIn("limit", err)
        self.assertIn("limit", my_web.read_result(5173)["text"])       # share waits for this answer
        self.assertEqual(self.run_web("_share", "5173", str(int(self.time) - 1))[0], 1)


class ShareLife(World):
    def share(self, *argv):
        return self.run_web("share", "5173", *argv)

    def ended(self, got, why, order=("cut", "serve ends", "close")):
        self.assertEqual(got[0], 0, got)
        self.assertIn(why, got[1])
        self.assertEqual(self.log[-len(order):], list(order))
        self.assertEqual(self.published, {})
        self.assertFalse(my_web.close_request(5173).exists())
        self.assertIn(why, my_web.read_result(5173)["text"])

    def test_it_ends_at_its_time_and_says_what_to_type_there(self):
        got = self.share("1h")
        self.ended(got, "its time ran out")
        self.assertAlmostEqual(self.time - T0, 3600, delta=2)
        self.assertIn("on the other computer: my-web open 5173", got[1])
        self.assertIn("node (PID 10)", got[1])

    def test_a_suspend_past_the_time_refuses_at_once(self):
        seen = []

        def wake():
            self.time += 9 * 3600
            seen.append(self.proxies[0].over())
        self.after(60, wake)
        self.ended(self.share(), "its time ran out")
        self.assertEqual(seen, [True])

    def test_close_request_and_an_old_one_is_ignored(self):
        my_web.folder().mkdir(parents=True)
        self.request_close()
        self.after(60, self.request_close)
        self.ended(self.share(), "closed")
        self.assertGreaterEqual(self.time - T0, 60)

    def test_serve_or_the_proxy_dying_ends_it(self):
        def serve_dies():
            self.serves[-1].code = 1
            self.published.clear()
        self.after(60, serve_dies)
        self.ended(self.share(), "`tailscale serve` ended", ("cut", "close"))
        self.after(60, lambda: setattr(self.proxies[-1], "live", False))
        self.ended(self.share(), "the local proxy ended")

    def test_a_restart_goes_on_and_meanwhile_nobody_enters(self):
        seen = []
        back = [(Listener("127.0.0.1", 5173, 77, "node"), NODE)]
        self.after(60, lambda: setattr(self, "listen", []))
        self.after(70, lambda: seen.append(self.proxies[0].target))
        self.after(80, lambda: setattr(self, "listen", back))
        self.after(90, lambda: seen.append(self.proxies[0].target))
        self.ended(self.share("1h"), "its time ran out")
        self.assertEqual(seen, [None, ("127.0.0.1", 5173)])

    def test_another_server_ends_it(self):
        for other in (NODE._replace(cwd="/other"), NODE._replace(command_hash="h2"), Identity("python3", "h3", "/app", None)):
            self.listen = [(Listener("127.0.0.1", 5173, 10, "node"), NODE)]
            taken = [(Listener("127.0.0.1", 5173, 78, "x"), other)]
            start = self.time
            self.after(60, lambda: setattr(self, "listen", taken))
            self.ended(self.share(), "another server took port 5173")
            self.assertLessEqual(self.time - start, 60 + my_web.LOOK_S + 3)

    def test_a_new_process_whose_folder_cannot_be_read_ends_it(self):
        blind = NODE._replace(cwd=None)
        for first, then in ((blind, blind), (NODE, blind), (blind, NODE)):
            self.listens(10, first)
            self.after(60, lambda: self.listens(11, then))
            self.ended(self.share("1h"), "its folder cannot be read")
        self.listens(10, blind)         # the same process, also when it opens one more address: it goes on
        self.after(60, lambda: self.listen.append((Listener("::1", 5173, 10, "node"), blind)))
        self.ended(self.share("1h"), "its time ran out")
        self.listen = [(Listener(a, 5173, pid, "node"), blind) for a, pid in (("127.0.0.1", 10), ("::1", 11))]
        code, _, err = self.share()
        self.assertEqual(code, 1)
        self.assertIn("two different programs", err)

    def test_docker_same_pid_another_container(self):
        at = Listener("0.0.0.0", 5173, 10, "docker-proxy")
        web, api = (Identity("docker", None, None, f"shop/{x}") for x in ("web", "api"))
        self.listen = [(at, web)]
        self.after(300, lambda: setattr(self, "listen", [(at, api)]))
        self.ended(self.share(), "another server took port 5173")
        self.assertGreaterEqual(self.time - T0, 300)
        self.assertLessEqual(self.time - T0, 300 + my_web.DOCKER_S + my_web.LOOK_S + 3)

    def test_docker_rebuilt_goes_on(self):
        web = Identity("docker", None, None, "shop/web")
        self.listen = [(Listener("0.0.0.0", 5173, 10, "docker-proxy"), web)]
        self.after(300, lambda: setattr(self, "listen", [(Listener("0.0.0.0", 5173, 99, "docker-proxy"), web)]))
        self.ended(self.share("1h"), "its time ran out")

    def test_docker_is_asked_every_30_s_only(self):
        self.listen = [(Listener("0.0.0.0", 5173, 10, "docker-proxy"), Identity("docker", None, None, "shop/web"))]
        self.share("1h")
        self.assertLessEqual(self.identity_calls, 3600 / my_web.DOCKER_S + 4)

    def test_docker_silent_once_goes_on_and_three_times_ends(self):
        at = Listener("0.0.0.0", 5173, 10, "docker-proxy")
        good, bad = [(at, Identity("docker", None, None, "shop/web"))], [(at, Identity("docker", None, None, None))]
        self.listen = good
        self.after(100, lambda: setattr(self, "listen", bad))
        self.after(135, lambda: setattr(self, "listen", good))
        self.ended(self.share("1h"), "its time ran out")
        self.after(100, lambda: setattr(self, "listen", bad))
        self.ended(self.share("1h"), "Docker does not say any more")
        self.refused_start(bad)

    def refused_start(self, listen):
        self.listen = listen
        code, _, err = self.share()
        self.assertEqual(code, 1)
        self.assertIn("Docker does not say which container", err)

    def test_a_silent_docker_after_a_gap_lets_nobody_in(self):
        web, seen = Identity("docker", None, None, "shop/web"), []
        self.listen = [(Listener("0.0.0.0", 5173, 10, "docker-proxy"), web)]
        self.after(60, lambda: setattr(self, "listen", []))
        self.after(70, lambda: setattr(self, "listen", [(Listener("0.0.0.0", 5173, 11, "docker-proxy"), web._replace(container=None))]))
        self.after(78, lambda: seen.append(self.proxies[0].target))
        self.share("1h")
        self.assertEqual(seen, [None])

    def test_the_same_process_in_another_folder_ends_it_but_a_new_title_does_not(self):
        self.after(60, lambda: self.listens(10, NODE._replace(command_hash="title")))
        self.after(120, lambda: self.listens(11, NODE))     # restarted, before it sets its title
        self.ended(self.share("1h"), "its time ran out")
        self.listens(10, NODE)
        self.after(60, lambda: self.listens(10, NODE._replace(cwd="/other")))
        self.ended(self.share("1h"), "another server took port 5173")

    def test_stopped_or_changed_while_starting_publishes_nothing(self):
        def late(port, nonce):
            what()
            return True
        for what, says in ((self.request_close, "closed"), (lambda: setattr(self, "time", self.time + 9 * 3600), "its time ran out"),
                           (lambda: self.listens(12, NODE._replace(cwd="/other")), "changed while starting")):
            self.listens(10, NODE)
            with mock.patch.object(my_web.plat, "reaches_proxy", late):
                code, _, err = self.share()
            self.assertEqual((code, self.serves), (1, []), says)
            self.assertIn(says, err)

    def test_nobody_enters_before_it_is_confirmed_nor_if_a_close_comes_meanwhile(self):
        seen = []

        def status(*args):
            if self.published:
                seen.append(self.proxies[0].target)
                if len(seen) == 1:
                    self.request_close()
            return self.tailscale(*args)
        self.patch(my_web, "tailscale_json", status)
        code, out, err = self.share()
        self.assertEqual((code, out, seen[0]), (1, "", None))
        self.assertIn("closed", err)
        self.assertEqual(self.published, {})

    def test_a_close_while_serve_is_slow_to_publish(self):
        self.serve_mute = True
        self.after(3, self.request_close)
        code, _, err = self.share()
        self.assertEqual((code, len(self.serves)), (1, 1))
        self.assertIn("closed", err)
        self.assertLess(self.time - T0, 6)

    def test_tailscale_not_answering_is_not_forgetting(self):
        def status(*args):
            if "cut" in self.log and self.time < T0 + 100:
                raise my_web.Refused("no answer")
            return self.tailscale(*args)
        self.patch(my_web, "tailscale_json", status)
        self.after(60, self.request_close)
        self.after(70, self.request_close)      # a second close while it ends: answered too
        self.after(72, lambda: self.assertFalse(my_web.close_request(5173).exists()))
        self.ended(self.share(), "closed")
        self.assertGreaterEqual(self.time, T0 + 100)

    def test_a_refused_second_share_leaves_the_request_of_the_first(self):
        self.published = {15173: "127.0.0.1:1"}
        self.request_close()
        self.assertEqual(self.run_web("_share", "5173", str(int(T0) + 60))[0], 1)
        self.assertTrue(my_web.close_request(5173).exists())

    def test_a_signal_ends_it_in_order(self):
        self.patch(my_web.plat, "stop_signals", lambda: [signal.SIGTERM])
        before = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        self.after(30, lambda: signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None))
        self.ended(self.share(), "closed")
        self.assertLess(self.time - T0, 40)

    def test_children_are_tied_before_any_starts(self):
        real = my_web.plat.spawn_tied
        self.patch(my_web.plat, "spawn_tied", lambda argv: (self.log.append("serve"), real(argv))[1])
        self.share("1h")
        self.assertLess(self.log.index("tied"), self.log.index("serve"))

    def test_children_that_cannot_be_tied_are_never_started(self):
        self.patch(my_web.plat, "tie_children", mock.Mock(side_effect=OSError("access denied")))
        code, _, err = self.share()
        self.assertEqual((code, self.serves, self.proxies), (1, [], []))
        self.assertIn("access denied", err)
        self.assertEqual(my_web.read_result(5173)["state"], "refused")
        self.assertIn("access denied", my_web.read_result(5173)["text"])

    def test_a_failure_after_publishing_leaves_nothing(self):
        for error in (my_web.Refused("tailscale is gone"), OSError("no more"), KeyboardInterrupt()):
            asked = []

            def broken(*args):
                asked.append(1)
                if self.published and len(asked) > 2 and asked[-1] != 0:
                    asked.append(0)
                    raise error
                return self.tailscale(*args)
            self.published.clear()
            self.patch(my_web, "tailscale_json", lambda *a: broken(*a) if len(asked) < 4 else self.tailscale(*a))
            with contextlib.suppress(KeyboardInterrupt):
                self.assertEqual(self.share()[0], 1)
            self.assertEqual((self.log[-3:], self.published), (["cut", "serve ends", "close"], {}), error)

    def test_a_serve_that_does_not_publish_or_goes_elsewhere_is_ended(self):
        self.serve_mute = True
        self.after(1, lambda: self.published.update({15173: "127.0.0.1:1"}))     # the port, to another place: not ours
        code, _, err = self.share()
        self.assertEqual(code, 1)
        self.assertIn("in time", err)
        self.assertEqual([s.code for s in self.serves], [0, 0, 0])

    def test_back_on_the_other_address(self):
        seen = []
        self.after(60, lambda: setattr(self, "listen", [(Listener("::1", 5173, 12, "node"), NODE)]))
        self.after(70, lambda: seen.append(self.proxies[0].target))
        self.share("1h")
        self.assertEqual(seen, [("::1", 5173)])

    def test_the_port_of_the_proxy_is_kept_until_tailscale_forgets(self):
        def ends_late(serve):
            serve.code = 0
            self.after(3, self.published.clear)
        with mock.patch.object(FakeServe, "terminate", ends_late):
            self.after(60, self.request_close)
            got = self.share()
            self.assertEqual(self.log[-2:], ["cut", "close"])
            self.assertNotIn("WARNING", got[1])
        with mock.patch.object(FakeServe, "terminate", lambda s: setattr(s, "code", 0)):
            self.after(60, self.request_close)
            got = self.share()
        self.assertIn("WARNING: tailscale may still publish port 15173", got[1])


class HcArguments(unittest.TestCase):
    def test_json_is_for_hc_and_not_for_the_program_it_runs(self):
        with mock.patch.object(my_web.shutil, "which", return_value="/x/hc"), mock.patch.object(my_web, "run_json") as run:
            my_web.hc("run", "--bg", "--", "py", "my_web.py", "_share", "5173", "9")
        self.assertEqual(run.call_args[0][0], ["/x/hc", "run", "--json", "--bg", "--", "py", "my_web.py", "_share", "5173", "9"])


class InHerdr(World):
    def setUp(self):
        super().setUp()
        os.environ["HC_TERMINAL_ID"] = "t1"
        self.patch(my_web.shutil, "which", lambda name: name)

    def test_share_starts_its_own_terminal_and_tells_its_answer(self):
        self.after(2, lambda: my_web.write_result(5173, "shared", "sharing; my-web open 5173"))
        code, out, _ = self.run_web("share", "5173", "2h")
        self.assertEqual((code, out), (0, "sharing; my-web open 5173\n"))
        run = next(c for c in self.calls if c[0] == "run")
        until = str(int(T0 + 7200))
        self.assertIn("web-5173", run)
        self.assertIn("my.web.port=5173", run)
        self.assertIn(f"my.web.until={until}", run)
        self.assertEqual(run[run.index("--") + 1:], ("py", "my_web.py", "_share", "5173", until))
        self.assertEqual(self.proxies, [])

    def test_a_refusal_inside_and_no_answer(self):
        self.after(2, lambda: my_web.write_result(5173, "refused", "no luck"))
        code, _, err = self.run_web("share", "5173")
        self.assertEqual((code, err), (1, "my-web: no luck\n"))
        self.after(5, lambda: self.terminal(5173))
        self.assertIn("did not start in time", self.run_web("share", "5173")[2])
        self.assertTrue(my_web.close_request(5173).exists())       # so it cannot start later
        self.assertEqual(self.calls[-1], ("kill", "t9"))

    def test_mistakes_start_no_terminal(self):
        self.listen = []
        self.assertIn("nothing listens", self.run_web("share", "5173")[2])
        self.terminal(5173)
        self.assertIn("already shared", self.run_web("share", "5173")[2])
        self.assertFalse([c for c in self.calls if c[0] == "run"])


class StatusAndClose(World):
    def test_status(self):
        self.assertIn("nothing is shared", self.run_web("status")[1])
        self.terminal(5173)
        self.terminal(3000, "t8")
        self.terminal(4321, "t7", labels={})        # only the name: not ours
        self.published = {15173: "x", 18000: "y"}
        self.foreign = {15173: "tailscaled", 18080: "game"}
        my_web.write_result(8080, "ended", "port 8080 is not shared any more: its time ran out")
        out = self.run_web("status")[1]
        self.assertRegex(out, r"5173: shared until [0-9:]{5} \(terminal web-5173, t9\)")
        self.assertIn("3000: starting or ending", out)
        self.assertNotIn("4321", out)
        self.assertIn("8000: shared by a `tailscale serve` outside herdr", out)
        self.assertIn("8080: ended at", out)
        self.assertIn("warning: game listens on port 18080", out)
        self.assertNotIn("tailscaled", out)
        self.assertNotIn("nothing is shared", out)

    def ends(self, port, address):
        def f():
            self.assertTrue(my_web.close_request(port).exists())
            my_web.close_request(port).unlink()

            def later():
                self.terms.pop(address)
                self.published.pop(port + 10000)
            self.after(8, later)        # tailscale is slow to forget it: not a reason to kill the share
        return f

    def test_close_asks_first(self):
        self.terminal(5173)
        self.terminal(3000, "t8")
        self.published = {15173: "x", 13000: "y"}
        self.after(0.5, self.ends(5173, "t9"))
        code, out, _ = self.run_web("close", "5173")
        self.assertEqual((code, out), (0, "port 5173 is not shared any more\n"))
        self.assertEqual(list(self.terms), ["t8"])
        self.assertFalse([c for c in self.calls if c[0] == "kill"])
        self.assertFalse(my_web.close_request(3000).exists())

    def test_close_kills_the_one_that_does_not_answer(self):
        self.terminal(5173)
        self.terminal(3000, "t8")
        self.published = {15173: "x", 13000: "y"}
        self.after(0.5, self.ends(3000, "t8"))
        self.after(14, self.published.clear)
        code, out, _ = self.run_web("close")
        self.assertEqual(code, 0, out)
        self.assertEqual([c for c in self.calls if c[0] == "kill"], [("kill", "t9")])
        self.assertFalse(my_web.close_request(5173).exists())

    def test_close_does_not_kill_a_share_that_took_its_place(self):
        self.terminal(5173)
        self.published = {15173: "x"}

        def replaced():
            self.terms.clear()
            self.terminal(5173, "t20")
        self.after(1, replaced)
        self.run_web("close")
        self.assertEqual(list(self.terms), ["t20"])

    def test_close_works_when_tailscale_does_not_answer(self):
        self.terminal(5173)

        def silent(*args):
            raise my_web.Refused("is Tailscale running?")
        self.patch(my_web, "tailscale_json", silent)
        code, _, err = self.run_web("close")
        self.assertEqual((code, self.terms), (1, {}))
        self.assertIn("Tailscale does not answer", err)

    def test_a_share_outside_herdr_is_asked_to_end_without_tailscale(self):
        def silent(*args):
            raise my_web.Refused("no")
        self.patch(my_web, "tailscale_json", silent)
        asked = []
        self.after(0.2, lambda: asked.append(my_web.close_request(5173).exists()))
        self.assertEqual(self.run_web("close", "5173")[0], 1)
        self.assertEqual(asked, [True])
        self.assertTrue(my_web.close_request(5173).exists())       # it may still be read

    def test_close_never_touches_a_terminal_of_another_computer(self):
        self.terminal(5173, "laptop/t9")
        self.assertEqual(self.run_web("close")[:2], (0, "nothing is shared from this computer\n"))
        self.assertFalse([c for c in self.calls if c[0] == "kill"])

    @posix_only("makes a symlink")
    def test_a_link_with_the_name_of_the_request_is_not_followed(self):
        mine = Path(self.home, "mine")
        mine.write_text("x")
        my_web.folder().mkdir(parents=True)
        os.symlink(mine, my_web.close_request(5173))
        my_web.request_close(5173)
        self.assertEqual(mine.read_text(), "x")
        self.assertFalse(my_web.close_request(5173).is_symlink())

    def test_a_foreign_serve_is_told_and_left_alone(self):
        self.published = {15173: "x"}
        code, _, err = self.run_web("close")
        self.assertEqual(code, 1)
        self.assertIn("not my-web's", err)
        self.assertEqual(self.published, {15173: "x"})
        self.assertFalse(my_web.close_request(5173).exists())

    def test_nothing_to_close(self):
        self.assertEqual(self.run_web("close")[:2], (0, "nothing is shared from this computer\n"))
        self.assertEqual(self.run_web("close", "5173")[:2], (0, "port 5173 is not shared\n"))


class Open(World):
    ENDED, LIVE = "my-herdr-web-" + "a" * 12 + "-" + "b" * 8, "my-herdr-web-" + "a" * 12 + "-" + "c" * 8

    def test_not_shared_opens_nothing(self):
        for says, text in (("closed", "run `my-web share 5173` on lap"), ("silent", "server does not answer")):
            self.probe_says = says
            code, _, err = self.run_web("open", "5173")
            self.assertEqual(code, 1)
            self.assertIn(text, err)
        self.assertEqual((self.launched, list(self.temp.iterdir())), ([], []))
        self.assertEqual(self.probed[0], ("192.0.2.9", 15173, "localhost:5173"))

    def test_no_chrome(self):
        self.exe = None
        self.assertIn("Chrome is not installed", self.run_web("open", "5173")[2])

    def test_the_exact_chrome(self):
        self.assertEqual(self.run_web("open", "5173")[0], 0)
        (d,) = self.temp.iterdir()
        self.assertRegex(d.name, r"^my-herdr-web-[0-9a-f]{12}-[0-9a-f]{8}$")
        self.assertEqual(self.launched, [[
            "chrome.exe", f"--user-data-dir=W:{d}", f"--host-resolver-rules={my_web.chrome_rules('192.0.2.9')}",
            "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--disable-sync",
            "--disable-quic", "--new-window", "http://localhost:5173/"]])
        self.assertEqual(json.loads((d / "Default" / "Preferences").read_text()), {"download": {"prompt_for_download": True}})

    def test_the_open_chrome_is_used_again_unless_the_rules_changed(self):
        self.run_web("open", "5173")
        (d,) = self.temp.iterdir()
        self.alive.add(str(d))
        self.probe_says = "slow"
        self.assertIn("slow", self.run_web("open", "8000")[1])
        self.assertEqual(self.launched[1][1], self.launched[0][1])
        self.peers = {"k": dict(PEER, TailscaleIPs=["192.0.2.7"])}
        self.run_web("open", "5173")
        self.assertNotEqual(self.launched[2][1], self.launched[0][1])
        self.assertTrue(d.exists())
        self.alive.clear()                  # that Chrome ended: its profile is not used again
        self.peers = {"k": PEER}
        self.run_web("open", "5173")
        self.assertNotEqual(self.launched[3][1], self.launched[0][1])

    def test_cleaning_keeps_everything_that_is_not_an_ended_profile(self):
        ended = self.temp / self.ENDED
        keep = [self.temp / n for n in (self.LIVE, "my-herdr-web-notes", "other", "my-herdr-web-x")]
        for d in [ended, *keep]:
            (d / "in").mkdir(parents=True)
        self.alive.add(str(keep[0]))
        made = ended.stat().st_ctime
        self.time = made + 10
        my_web.clean_profiles(self.temp)        # just made: its Chrome may be starting
        self.assertTrue(ended.exists())
        self.time = made + 3600
        my_web.clean_profiles(self.temp)        # the name alone does not make it ours
        self.assertTrue(ended.exists())
        (ended / my_web.MARK).touch()
        self.time = ended.stat().st_ctime + 3600
        my_web.clean_profiles(self.temp)
        self.assertFalse(ended.exists())
        for d in keep:
            self.assertTrue((d / "in").exists(), d)

    @posix_only("makes a symlink")
    def test_cleaning_does_not_follow_a_link(self):
        real = Path(self.home, "real")
        (real / "in").mkdir(parents=True)
        (real / my_web.MARK).touch()
        os.symlink(real, self.temp / self.ENDED)
        self.time = real.stat().st_ctime + 3600
        my_web.clean_profiles(self.temp)
        self.assertTrue((real / "in").exists())


if __name__ == "__main__":
    unittest.main()
