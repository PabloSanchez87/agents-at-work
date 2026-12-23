"""Machine resources in the bar (herdr/mods/my-tabs/resources.js): Linux/WSL and Windows reads, and notices
with hysteresis; and the System box of the bottom bar. Run with node, stripping the imports; without node, skipped."""
import json, os, re, shutil, subprocess, tempfile, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(REPO, "herdr", "mods", "my-tabs", "resources.js")
STUB = ("const exec = async () => ({}), notify = () => null, playSound = () => null, appWindow = () => ({});\n"
        "const div = () => null, h_flex = () => null;\n")


def run_js(body, path=MOD, stub=STUB):
    with open(path, encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(stub + src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


L1 = ("cpu  1000 0 1000 8000 0 0 0 0 0 0\nMemTotal:       16000000 kB\nMemAvailable:    4000000 kB\n"
      "/dev/sdd        1000000 900000 100000      90% /\n")
L2 = "cpu  1500 0 1500 8500 0 0 0 0 0 0\nMemTotal:       16000000 kB\nMemAvailable:    4000000 kB\n/dev/sdd 1000000 900000 100000 90% /\n"
WIN = json.dumps({"disk_total": 999022387200, "disk_free": 570673655808, "disk": "C:", "mem_free_kb": 34933352,
                  "mem_total_kb": 66893232, "cpu": 34})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Resources(unittest.TestCase):
    def test_linux_cpu_with_two_reads(self):
        r = run_js(f"const a = readLinux({json.dumps(L1)}); const b = readLinux({json.dumps(L2)}, a.cpuCount); res = [a, b];")
        a, b = r
        self.assertIsNone(a["cpu"])                                   # the first read gives no CPU %
        self.assertAlmostEqual(b["cpu"], 1000 / 1500 * 100, places=3)  # 1000 of work out of 1500 in the interval
        self.assertEqual(round(a["ram"]["pct"]), 75); self.assertEqual(a["ram"]["total"], 16000000 * 1024)
        self.assertEqual((round(a["disk"]["pct"]), a["disk"]["where"]), (90, "/"))

    def test_windows(self):
        r = run_js(f"res = readWindows({json.dumps(WIN)});")
        self.assertEqual(r["cpu"], 34)
        self.assertEqual(round(r["ram"]["pct"]), round(100 * (66893232 - 34933352) / 66893232))
        self.assertEqual((round(r["disk"]["pct"]), r["disk"]["where"]), (43, "C:"))
        self.assertIsNone(run_js('res = readWindows("not json");'))

    def test_notices_with_hysteresis(self):
        r = run_js("""
          const e = {}, ram = (p) => ({ ram: { pct: p, used: p * 2 ** 30, total: 100 * 2 ** 30 } });
          res = [91, 92, 95, 88, 93, 84, 91, 91].map((p) => notices(e, ram(p)).map((a) => a.title));
        """)
        # a spike does not notify; it notifies on the 2nd in a row; no repeat until below 85; notifies again once rearmed
        self.assertEqual(r, [[], ["Memory at 92%"], [], [], [], [], [], ["Memory at 91%"]])

    def test_disk_notice(self):
        r = run_js("const e = {}, d = { disk: { pct: 95, used: 95 * 2 ** 30, total: 100 * 2 ** 30, where: 'C:' } };"
                   " notices(e, d); res = notices(e, d);")
        self.assertEqual(r[0]["title"], "Disk at 95%"); self.assertIn("5.0 GB free on C:", r[0]["body"])

    def test_no_data_no_box(self):
        self.assertIsNone(run_js("res = systemBox({ resources: null });"))
        self.assertIsNone(run_js("res = systemBox({ resources: { cpu: null, ram: null, disk: null, mode: 'linux' } });"))
        r = run_js("res = systemBox({ resources: { cpu: 12.4, ram: { pct: 61.6, used: 1, total: 2 }, disk: null, mode: 'linux' } });")
        self.assertEqual((r["id"], r["kind"]), ("system", "system"))
        self.assertEqual([[(x["txt"], x["pct"]) for x in c["rows"]] for c in r["columns"]], [[("CPU", 12)], [("RAM", 62)]])
        self.assertIn("RAM of WSL/Linux", r["columns"][1]["tooltip"])


if __name__ == "__main__":
    unittest.main()
