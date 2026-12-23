"""What my-web needs from each platform (scripts/web_platform.py): WSL, with a made-up /proc and fake Windows programs;
native Windows, with real sockets and processes of the test's own."""
import os, queue, select, signal, socket, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock
from _platform import WINDOWS, posix_only, rmtree

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import web_platform as plat  # noqa: E402

HEAD = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def row(address, port, inode, state="0A"):
    return f"   0: {address}:{port:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 00000000  1000  0 {inode} 1 0\n"


windows_only = unittest.skipUnless(WINDOWS, "native Windows only: its own system calls")
V4, ANY4 = "0100007F", "00000000"
V6, ANY6 = "00000000000000000000000001000000", "0" * 32


@posix_only("reads /proc")
class Listeners(unittest.TestCase):
    def setUp(self):
        self.proc = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.proc)
        os.mkdir(f"{self.proc}/net")

    def net(self, tcp="", tcp6=""):
        Path(self.proc, "net", "tcp").write_text(HEAD + tcp)
        Path(self.proc, "net", "tcp6").write_text(HEAD + tcp6)

    def process(self, pid, parent, inode, exe="/usr/bin/node", cmd=b"node\0vite\0", cwd="/home/u/app"):
        d = Path(self.proc, str(pid))
        (d / "fd").mkdir(parents=True)
        os.symlink(f"socket:[{inode}]", d / "fd" / "7")
        os.symlink(exe, d / "exe")
        os.symlink(cwd, d / "cwd")
        (d / "cmdline").write_bytes(cmd)
        (d / "stat").write_text(f"{pid} (a) b) S {parent} 1 1")

    def test_addresses_programs_and_only_listening_sockets(self):
        self.net(row(V4, 5173, 11) + row(V4, 5173, 12, "01") + row(ANY4, 8000, 13), row(V6, 5173, 14) + row(ANY6, 8000, 15))
        self.process(100, 1, 11)
        self.process(101, 1, 14, "/opt/x/python3.10 (deleted)")
        L = plat.Listener
        self.assertEqual(plat.listeners(5173, self.proc), [L("127.0.0.1", 5173, 100, "node"), L("::1", 5173, 101, "python3.10")])
        self.assertEqual(plat.listeners(8000, self.proc), [L("0.0.0.0", 8000, None, None), L("::", 8000, None, None)])
        self.assertEqual(plat.listeners(3000, self.proc), [])

    def test_a_socket_shared_with_workers_is_the_parents(self):
        self.net(row(V4, 8000, 11))
        self.process(50, 200, 11)       # a worker with a lower number than its parent
        self.process(200, 1, 11)
        self.process(201, 200, 11)
        self.assertEqual(plat.listeners(8000, self.proc)[0].pid, 200)

    def test_identity(self):
        self.net(row(V4, 5173, 11))
        self.process(100, 1, 11)
        self.process(101, 1, 12, cwd="/home/u/other")
        a = plat.identity(plat.Listener("127.0.0.1", 5173, 100, "node"), self.proc)
        b = plat.identity(plat.Listener("127.0.0.1", 5173, 101, "node"), self.proc)
        self.assertEqual((a.program, a.cwd, a.container), ("/usr/bin/node", "/home/u/app", None))
        self.assertEqual(a.command_hash, b.command_hash)
        self.assertNotIn("vite", repr(a))       # arguments may carry secrets: only their hash
        self.assertNotEqual(a, b)

    def test_docker_that_does_not_answer_is_still_docker(self):
        with mock.patch.object(plat, "container", return_value=None):
            self.assertEqual(plat.identity(plat.Listener("0.0.0.0", 8080, 10, "docker-proxy"), self.proc),
                             plat.Identity("docker", None, None, None))

    def test_docker_is_its_container(self):
        on, other = "0.0.0.0:8080->80/tcp, [::]:8080->80/tcp", "0.0.0.0:9000->8080/tcp, 8080/tcp"
        for rows, want in ((f"abc\t{on}\tshop\tweb\n", "shop/web"), (f"abc\t{on}\t\t\n", "abc"), (f"abc\t{other}\tshop\tdb\n", None),
                           (f"abc\t{other}\tshop\tdb\ndef\t127.0.0.1:8079-8081->1-3/tcp\t\t\n", "def"),
                           ("abc\t0.0.0.0:8080->53/udp\t\t\n", None), (f"abc\t{on}\t\t\ndef\t{on}\t\t\n", None), (f"abc\t192.0.2.2:8080->80/tcp\t\t\ndef\t127.0.0.1:8080->80/tcp\t\t\n", "def"), ("", None)):
            with mock.patch.object(plat.shutil, "which", return_value="docker"), \
                    mock.patch.object(plat, "_run", return_value=rows):
                got = plat.identity(plat.Listener("127.0.0.1", 8080, None, None), self.proc)
                self.assertEqual(got.container, want, rows)


class DockerAddresses(unittest.TestCase):
    def test_a_container_has_only_the_addresses_it_publishes(self):
        any4, any6 = "0.0.0.0:8080->80/tcp", "[::]:8080->80/tcp"
        for ports, has in ((f"{any4}, {any6}", ("127.0.0.1", "0.0.0.0", "::1", "::")), (any4, ("127.0.0.1", "0.0.0.0")),
                           (any6, ("::1", "::")), (":::8080->80/tcp", ("::1", "::")),
                           ("127.0.0.1:8080->80/tcp", ("127.0.0.1",)), ("[::1]:8080->80/tcp", ("::1",))):
            with mock.patch.object(plat.shutil, "which", return_value="docker"), \
                    mock.patch.object(plat, "_run", return_value=f"abc\t{ports}\t\t\n"):
                got = tuple(a for a in ("127.0.0.1", "0.0.0.0", "::1", "::") if plat.container(8080, a))
            self.assertEqual(got, has, ports)


class WindowsSide(unittest.TestCase):
    NETSTAT = ("\r\nConexiones activas\r\n\r\n  Proto  x y z PID\r\n"
               "  TCP    0.0.0.0:15173          0.0.0.0:0              LISTENING       40\r\n"
               "  TCP    127.0.0.1:18000        0.0.0.0:0              LISTENING       41\r\n"
               "  TCP    [::]:18080             [::]:0                 ABHOEREN        42\r\n"
               "  TCP    192.0.2.2:13000      1.2.3.4:443            ESTABLISHED     43\r\n"
               "  UDP    0.0.0.0:14321          *:*                                    44\r\n")

    def test_tailnet_listeners_in_any_language_and_not_loopback(self):
        def run(argv, timeout=10):
            return self.NETSTAT if "netstat" in argv[0] else '"some app.exe","%s","x","1","2 KB"\r\n' % argv[2][-2:]
        with mock.patch.object(plat, "_run", side_effect=run):
            got = plat.tailnet_listeners([13000, 14321, 15173, 18000, 18080])
        self.assertEqual(got, {15173: "some app", 18080: "some app"})

    def probe(self, out, code=0):
        with mock.patch.object(plat, "_curl", return_value=subprocess.CompletedProcess([], code, out)) as c:
            return plat.probe("192.0.2.9", 15173, "localhost:5173"), c.call_args[0][0]

    def test_probe(self):
        self.assertEqual(self.probe(b"404 0.01")[0], "alive")
        self.assertEqual(self.probe(b"000 0.000000", 28)[0], "closed")     # a port not shared: no answer at all
        self.assertEqual(self.probe(b"000 0.000000", 7)[0], "closed")
        self.assertEqual(self.probe(b"000 0,020000", 28)[0], "slow")
        self.assertEqual(self.probe(b"000 0.020000", 52)[0], "silent")
        argv = self.probe(b"200 0.01")[1]
        self.assertIn("Host: localhost:5173", argv)
        self.assertIn("http://192.0.2.9:15173/", argv)

    def test_reaches_proxy_waits_for_the_port_and_wants_our_nonce(self):
        answers = [b"", b"", b"abc"]
        with mock.patch.object(plat, "_curl", side_effect=lambda *a: subprocess.CompletedProcess([], 0, answers.pop(0))), \
                mock.patch.object(plat.time, "sleep"):
            self.assertTrue(plat.reaches_proxy(40000, b"abc"))
        with mock.patch.object(plat, "_curl", return_value=subprocess.CompletedProcess([], 0, b"other")):
            self.assertFalse(plat.reaches_proxy(40000, b"abc"))


@posix_only("prctl")
class Tied(unittest.TestCase):
    def test_the_child_dies_when_this_process_is_killed(self):
        code = ("import sys, time\nsys.path.insert(0, %r)\nimport web_platform as p\n"
                "c = p.spawn_tied([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                "print(c.pid, flush=True)\ntime.sleep(120)" % os.path.dirname(plat.__file__))
        p = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
        self.addCleanup(p.stdout.close)
        try:
            self.assertTrue(select.select([p.stdout], [], [], 60)[0], "the parent did not start")
            child = int(p.stdout.readline())
        finally:
            p.kill()        # SIGKILL
            p.wait(timeout=20)
        end = time.monotonic() + 20
        while self.running(child):
            self.assertLess(time.monotonic(), end, "the child is still alive")
            time.sleep(0.05)

    @staticmethod
    def running(pid):
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False


def python(code, *args):
    return [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r)\n" % os.path.dirname(plat.__file__) + code, *args]


SERVER = ("import os, socket, time\ns = socket.create_server(('127.0.0.1', 0))\n"
          "print(s.getsockname()[1], flush=True)\ntime.sleep(300)")


@windows_only
class NativeWindows(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.dir)

    def start(self, argv, cwd=None):
        """(process, the number it prints first)."""
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, cwd=cwd or self.dir)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.wait(timeout=30))
        self.addCleanup(p.kill)
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(p.stdout.readline()), daemon=True).start()
        return p, int(lines.get(timeout=60))

    def gone(self, pid):
        end = time.monotonic() + 20
        while self.alive(pid):
            if time.monotonic() > end:
                return False
            time.sleep(0.05)
        return True

    @staticmethod
    def alive(pid):
        with plat.win.Process(pid) as p:
            code = plat.win.w.DWORD()
            return bool(p.handle and plat.win.k32.GetExitCodeProcess(p.handle, plat.win.ctypes.byref(code)) and code.value == 259)

    def test_listeners_on_both_families_and_only_listening_sockets(self):
        a = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(a.close)
        port = a.getsockname()[1]
        c = socket.create_connection(("127.0.0.1", port), timeout=20)       # connected: not one more listener
        self.addCleanup(c.close)
        me = os.getpid(), plat._program(sys.executable)
        self.assertEqual(plat.listeners(port), [plat.Listener("127.0.0.1", port, *me)])
        b = socket.create_server(("::1", 0), family=socket.AF_INET6)
        self.addCleanup(b.close)
        self.assertEqual(plat.listeners(b.getsockname()[1]), [plat.Listener("::1", b.getsockname()[1], *me)])
        self.assertEqual(plat.listeners(c.getsockname()[1]), [])

    def test_a_process_of_the_system_is_unreadable(self):
        self.assertEqual(plat._windows_listener("0.0.0.0", 8000, 4), plat.Listener("0.0.0.0", 8000, None, None))

    def test_the_table_of_windows_may_need_more_room(self):
        real, sizes = plat.win.iphlpapi.GetExtendedTcpTable, []

        def small_first(buf, size, *rest):
            sizes.append(size._obj.value)
            if len(sizes) == 1:
                size._obj.value = 50000
                return 122
            return real(buf, size, *rest)
        with mock.patch.object(plat.win, "iphlpapi", mock.Mock(GetExtendedTcpTable=small_first)):
            plat.win.listening(1)
        self.assertEqual(sizes[1], 50000)
        with mock.patch.object(plat.win, "iphlpapi", mock.Mock(GetExtendedTcpTable=lambda *a: 5)):
            self.assertRaises(OSError, plat.win.listening, 1)      # not "nobody listens"

    def test_identity_tells_the_folder_and_the_arguments_apart(self):
        other = os.path.join(self.dir, "Otra carpeta ñ")
        os.mkdir(other)
        ids = []
        for cwd, arg in ((self.dir, "s3cret"), (self.dir, "s3cret"), (other, "s3cret"), (self.dir, "more")):
            p, port = self.start(python(SERVER, arg), cwd)
            ids.append(plat.identity(plat.listeners(port)[0]))
        one, again, moved, args = ids
        self.assertEqual(one, again)                                # a restart
        self.assertEqual(one.program, os.path.normcase(one.program))
        self.assertTrue(os.path.samefile(one.cwd, self.dir))
        self.assertTrue(os.path.samefile(moved.cwd, other))
        self.assertEqual(moved, one._replace(cwd=moved.cwd))
        self.assertNotEqual(args.command_hash, one.command_hash)
        self.assertEqual(args, one._replace(command_hash=args.command_hash))
        self.assertNotIn("s3cret", repr(one))

    def test_a_process_that_ended_has_no_identity(self):
        p, port = self.start(python(SERVER))
        at = plat.listeners(port)[0]
        p.kill()
        p.wait(timeout=30)
        p.stdout.close()
        self.assertEqual(plat.identity(at)[1:], (None, None, None))

    def test_the_child_dies_when_this_process_is_killed(self):
        p, child = self.start(python("import time, web_platform as p\np.tie_children()\n"
                                     "c = p.spawn_tied([sys.executable, '-I', '-c', 'import time; time.sleep(300)'])\n"
                                     "print(c.pid, flush=True)\ntime.sleep(300)"))
        self.assertTrue(self.alive(child))
        p.kill()            # TerminateProcess, as `taskkill /F` and `hc kill`: no code of it runs
        self.assertTrue(self.gone(child), "the child is still alive")

    def launched(self, flags):
        """A process in a job with those flags launches another and is killed: (PID of the other, what it said)."""
        err = os.path.join(self.dir, "err")
        code = ("import subprocess, time, web_windows as win\nsys.stderr = open(sys.argv[1], 'w')\nwin.enter_job(%d)\n"
                "sleep = [sys.executable, '-I', '-c', 'import time; time.sleep(300)']\nstays = subprocess.Popen(sleep)\n"
                "p = win.launch_detached(sleep)\nsys.stderr.close()\nopen(sys.argv[1] + '2', 'w').write(str(stays.pid))\n"
                "print(p.pid, flush=True)\ntime.sleep(300)" % flags)
        p, pid = self.start(python(code, err))
        self.addCleanup(subprocess.run, ["taskkill", "/F", "/PID", str(pid)], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertTrue(self.alive(pid))
        p.kill()
        p.wait(timeout=30)
        self.assertTrue(self.gone(int(Path(err + "2").read_text())), "the job did not end its own")
        return pid, Path(err).read_text()

    def test_chrome_outlives_its_terminal(self):
        try:        # asked to Windows, not to the code under test
            subprocess.run([sys.executable, "-I", "-c", ""], stdin=subprocess.DEVNULL, timeout=60,
                           creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB)
        except PermissionError:
            self.skipTest("the tests themselves run in a job that lets nobody out")
        pid, said = self.launched(plat.win.KILL_ON_JOB_CLOSE | plat.win.BREAKAWAY_OK)
        self.assertEqual(said, "")
        self.assertTrue(self.alive(pid))

    def test_a_job_that_cannot_be_entered_is_an_error_and_starts_nothing(self):
        k32 = mock.Mock(wraps=plat.win.k32)
        k32.AssignProcessToJobObject = mock.Mock(return_value=0)
        with mock.patch.object(plat.win, "k32", k32):
            self.assertRaises(OSError, plat.tie_children)
        k32.AssignProcessToJobObject.assert_called_once()
        self.assertRaises(OSError, plat.spawn_tied, [sys.executable, "-I", "-c", ""])

    def test_a_command_line_outside_the_answer_is_unreadable(self):
        def answer(handle, what, buf, size, n):
            plat.win.struct.pack_into("<H6xQ", buf, 0, length, plat.win.ctypes.addressof(buf) + start)
            return 0
        with plat.win.Process(os.getpid()) as p, \
                mock.patch.object(plat.win, "ntdll", mock.Mock(NtQueryInformationProcess=answer)):
            for start, length, want in ((16, 4, "\0\0"), (-64, 4, None), (65990, 100, None)):
                self.assertEqual(p.command(), want, (start, length))

    def test_a_job_that_lets_nobody_out_is_told(self):
        pid, said = self.launched(plat.win.KILL_ON_JOB_CLOSE)
        self.assertIn("it will close with the terminal", said)
        self.assertTrue(self.gone(pid))

    def test_the_temp_folder(self):
        self.assertTrue(plat.temp_dir().is_dir())


class Common(unittest.TestCase):
    def test_chrome_for_everybody_for_one_user_or_none(self):
        d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, d)
        exe = os.path.join(d, "Google", "Chrome", "Application", "chrome.exe")
        os.makedirs(os.path.dirname(exe))
        Path(exe).touch()
        for programs, temp, want in ((d, OSError("no temp"), [exe]), (d + "-no", [Path(d, "Temp")], [exe]),
                                     (d + "-no", [Path(d, "x", "Temp")], None)):
            with mock.patch.object(plat, "PROGRAM_FILES", programs), mock.patch.object(plat, "temp_dir", side_effect=temp):
                self.assertEqual(plat.chrome(), want)

    def test_signals_and_own_command(self):
        self.assertIn(signal.SIGTERM, plat.stop_signals())
        argv = plat.self_command(["_share", "5173", "9"])
        self.assertTrue(os.path.isfile(argv[2]), argv)
        self.assertEqual(argv[3:], ["_share", "5173", "9"])


if __name__ == "__main__":
    unittest.main()
