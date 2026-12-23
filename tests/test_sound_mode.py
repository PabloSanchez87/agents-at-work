"""Sound mode (herdr/mods/my-spaces/sound.js): the settings.json transform for all / do-not-disturb / muted (unknown
keys kept, a user's own sounds.done kept), and the mode check of our own sounds (herdr/mods/my-tabs/blocked-watch.js).
Also that silent.mp3 is a tiny MPEG audio file. Run with node, stripping the imports; without node, skipped."""
import json, os, re, shutil, subprocess, tempfile, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOUND = os.path.join(REPO, "herdr", "mods", "my-spaces", "sound.js")
WATCH = os.path.join(REPO, "herdr", "mods", "my-tabs", "blocked-watch.js")
SILENT_MP3 = os.path.join(REPO, "herdr", "mods", "my-spaces", "silent.mp3")
STUB = ("const store = {}; const shared = (k) => store[k]; const setShared = (k, v) => { store[k] = v; };\n"
        "const checking = () => false, notify = (n) => { store.notified = n.title; };\n")
# Fake file and storage for apply(): an ops log shows the order of the writes.
FAKE_IO = """
const ops = [];
const mem = {};
const storage = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { ops.push("set " + v); mem[k] = v; },
  removeItem: (k) => { ops.push("remove"); delete mem[k]; } };
const fakeIo = (file, failWrites = 0) => ({ appHome: () => "/app", storage: () => storage,
  readTextFile: async () => file.text,
  writeTextFile: async (_p, text, expected) => {
    if (failWrites-- > 0) { ops.push("write failed"); throw new Error("stale"); }
    if (expected !== file.text) throw new Error("stale");
    ops.push("write"); file.text = text; } });
const view = {}, cx = { notify: () => {} };
"""
SILENT = "mods/my-spaces/silent.mp3"


def run_js(path, body):
    with open(path, encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(STUB + src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def transform(settings, mode, stash=None):
    """settings: a dict, a raw string, or None (no file) -> (dict or None when unchanged, stash)."""
    text = settings if settings is None or isinstance(settings, str) else json.dumps(settings, indent=2)
    r = run_js(SOUND, f"res = soundSettings({json.dumps(text)}, {json.dumps(mode)}, {json.dumps(stash)});")
    return (None if r["text"] is None else json.loads(r["text"])), r["stash"]


def cycle(settings, modes, stash=None):
    """Applies modes in order, like the button does; returns the settings after each one."""
    out = []
    for m in modes:
        new, stash = transform(settings, m, stash)
        settings = settings if new is None else new
        out.append(settings)
    return out, stash


USER = {"zoom": 1.25, "font_family": "Iosevka", "layouts": {"my": {"pane_gaps": 8}},
        "sounds": {"enabled": True, "blocked": "C:/sounds/ping.mp3"}, "unknown_future_key": [1, {"a": None}]}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Transform(unittest.TestCase):
    def test_cycle_all_dnd_muted_all(self):
        (dnd, muted, back), stash = cycle(USER, ["do-not-disturb", "muted", "all"])
        self.assertEqual(dnd["sounds"], {"enabled": True, "blocked": "C:/sounds/ping.mp3", "done": SILENT})
        self.assertEqual(muted["sounds"], {"enabled": False, "blocked": "C:/sounds/ping.mp3"})
        self.assertEqual(back, USER)            # back to where it started
        self.assertIsNone(stash)

    def test_unknown_keys_and_order_kept(self):
        (dnd,), _ = cycle(USER, ["do-not-disturb"])
        for k in USER:
            if k != "sounds":
                self.assertEqual(dnd[k], USER[k])
        self.assertEqual(list(dnd), list(USER))

    def test_users_own_done_is_kept(self):
        user = {**USER, "sounds": {**USER["sounds"], "done": "C:/sounds/my-done.mp3"}}
        (dnd, muted, back), stash = cycle(user, ["do-not-disturb", "muted", "all"])
        self.assertEqual(dnd["sounds"]["done"], SILENT)
        self.assertEqual(muted["sounds"]["done"], "C:/sounds/my-done.mp3")
        self.assertEqual(back, user)
        self.assertIsNone(stash)
        # while in do-not-disturb it is set aside, then given back
        _, stash = transform(user, "do-not-disturb")
        self.assertEqual(stash, "C:/sounds/my-done.mp3")
        self.assertEqual(transform(dnd, "all", stash)[0]["sounds"]["done"], "C:/sounds/my-done.mp3")

    def test_users_done_never_removed(self):
        user = {"sounds": {"enabled": True, "done": "mine.mp3"}}
        for mode in ("all", "muted"):
            new, _ = transform(user, mode, "older.mp3")
            self.assertEqual((new or user)["sounds"]["done"], "mine.mp3")   # theirs wins over a stale stash

    def test_set_again_meanwhile_by_the_user_wins(self):
        (dnd,), stash = cycle({"sounds": {"done": "a.mp3"}}, ["do-not-disturb"])
        dnd["sounds"]["done"] = "b.mp3"         # the user picks another one in do-not-disturb
        new, stash = transform(dnd, "all", stash)
        self.assertIsNone(new)                  # theirs stays as it is: nothing to write
        self.assertIsNone(stash)                # and the old one is forgotten

    def test_no_change_no_write(self):
        self.assertEqual(transform(USER, "all"), (None, None))
        self.assertEqual(transform({"zoom": 1}, "all"), (None, None))   # no sounds key added for nothing
        self.assertEqual(transform(None, "all"), (None, None))          # no settings.json: not created for "all"
        (dnd,), stash = cycle(USER, ["do-not-disturb"])
        self.assertEqual(transform(dnd, "do-not-disturb", stash), (None, stash))

    def test_missing_file_and_disabled_sounds(self):
        new, _ = transform(None, "muted")
        self.assertEqual(new, {"sounds": {"enabled": False}})
        new, _ = transform({"sounds": {"enabled": False}}, "all")
        self.assertEqual(new, {"sounds": {"enabled": True}})

    def test_broken_file_is_not_overwritten(self):
        for bad in ("{not json", "[1, 2]", json.dumps({"sounds": "loud"})):
            with self.assertRaises(AssertionError):
                transform(bad, "muted")

    def test_modes_and_path(self):
        r = run_js(SOUND, """res = [modeOf(undefined), modeOf("loud"), modeOf("muted"),
          nextMode("all"), nextMode("do-not-disturb"), nextMode("muted"), nextMode(null),
          settingsPath("/home/u/.config/herdr-app"), settingsPath("C:\\\\Users\\\\u\\\\.config\\\\herdr-app\\\\"),
          SOUND_KEY, TITLES];""")
        self.assertEqual(r[:7], ["all", "all", "muted", "do-not-disturb", "muted", "all", "do-not-disturb"])
        self.assertEqual(r[7], "/home/u/.config/herdr-app/settings.json")
        self.assertEqual(r[8], "C:\\Users\\u\\.config\\herdr-app\\settings.json")
        self.assertEqual(r[9], "my-spaces.sound-mode")
        self.assertEqual(r[10], {"all": "Sounds: All", "do-not-disturb": "Sounds: Do not disturb", "muted": "Sounds: Muted"})


    def test_placement_swaps_side_and_rail(self):
        r = run_js(SOUND, """
          const tree = (side, rail) => ({ id: "root", children: [{ id: "sidebar", children: [
            { id: "sidebar-bottom", children: [{ id: "sidebar-footer" }, { id: SIDE, hidden: side }] }, { id: RAIL, hidden: rail }] }] });
          res = [placement(tree(false, true), false), placement(tree(false, true), true),
                 placement(tree(true, false), true), placement(tree(true, false), false),
                 placement({ id: "root", children: [{ id: SIDE }] }, true), SIDE, RAIL];""")
        self.assertEqual(r[0], [])                                                  # wide, already right
        self.assertEqual(r[1], [["layout.hide", {"id": "sidebar-sound"}], ["layout.show", {"id": "sidebar-sound-rail"}]])
        self.assertEqual(r[2], [])                                                  # rail, already right
        self.assertEqual(r[3], [["layout.show", {"id": "sidebar-sound"}], ["layout.hide", {"id": "sidebar-sound-rail"}]])
        self.assertEqual(r[4], [])                                                  # a layout without both: left alone
        self.assertEqual(r[5:], ["sidebar-sound", "sidebar-sound-rail"])

    def test_layout_my_has_both_blocks(self):
        with open(os.path.join(REPO, "herdr", "layouts", "my.json"), encoding="utf-8") as f:
            lay = json.load(f)
        def find(n, i):
            if n.get("id") == i:
                return n
            for c in n.get("children", []):
                f = find(c, i)
                if f:
                    return f
        bottom = find(lay, "sidebar-bottom")
        self.assertEqual([c["id"] for c in bottom["children"]], ["sidebar-footer", "sidebar-sound"])
        # herdr's sheet-side footer (machine picker + Settings gear), used as shipped; one row with the sound, at the status bar's height (46 px).
        self.assertEqual(find(lay, "sidebar-footer")["content"], {"mod": "sheet-side", "props": {"part": "foot"}})
        self.assertEqual(bottom["size"], {"px": 46})
        for i, hidden in (("sidebar-sound", None), ("sidebar-sound-rail", True)):
            b = find(lay, i)
            self.assertEqual(b["content"], {"mod": "my-spaces", "props": {"part": "sound"}})
            self.assertEqual(b.get("hidden"), hidden)
        with open(SOUND, encoding="utf-8") as f:
            self.assertIn('run("app.settings", { section: "alerts" })', f.read())


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Apply(unittest.TestCase):
    def test_users_done_set_aside_before_the_write_and_forgotten_after(self):
        r = run_js(SOUND, FAKE_IO + """
          const file = { text: JSON.stringify({ sounds: { enabled: true, done: "mine.mp3" } }) };
          await apply(view, "do-not-disturb", cx, fakeIo(file));
          const dnd = [ops.splice(0), JSON.parse(file.text).sounds.done, shared(SOUND_KEY)];
          await apply(view, "all", cx, fakeIo(file));
          res = [dnd, [ops.splice(0), JSON.parse(file.text).sounds.done, shared(SOUND_KEY)], mem];""")
        self.assertEqual(r[0], [["set mine.mp3", "write"], SILENT, "do-not-disturb"])
        self.assertEqual(r[1], [["write", "remove"], "mine.mp3", "all"])
        self.assertEqual(r[2], {})

    def test_failed_write_never_loses_the_users_done(self):
        r = run_js(SOUND, FAKE_IO + """
          const file = { text: JSON.stringify({ sounds: { done: "mine.mp3" } }) };
          await apply(view, "do-not-disturb", cx, fakeIo(file));
          ops.splice(0);
          await apply(view, "all", cx, fakeIo(file, 99));     // every write fails: the mode stays, the stash too
          res = [ops, mem, JSON.parse(file.text).sounds.done, shared(SOUND_KEY), store.notified];""")
        self.assertNotIn("remove", r[0])
        self.assertEqual(r[1], {"sound.done": "mine.mp3"})
        self.assertEqual(r[2:], [SILENT, "do-not-disturb", "Couldn't change the sounds"])

    def test_stale_snapshot_is_read_again(self):
        r = run_js(SOUND, FAKE_IO + """
          const file = { text: JSON.stringify({ zoom: 1 }) };
          await apply(view, "muted", cx, fakeIo(file, 1));
          res = [ops, JSON.parse(file.text), shared(SOUND_KEY)];""")
        self.assertEqual(r, [["write failed", "write", "remove"], {"zoom": 1, "sounds": {"enabled": False}}, "muted"])

    def test_mode_asked_meanwhile_is_applied_next(self):
        r = run_js(SOUND, FAKE_IO + """
          const file = { text: "{}" };
          const first = apply(view, "do-not-disturb", cx, fakeIo(file));
          await apply(view, "muted", cx, fakeIo(file));          // busy: queued
          await first;
          res = [shared(SOUND_KEY), JSON.parse(file.text).sounds, view.applying];""")
        self.assertEqual(r, ["muted", {"enabled": False}, False])

    def test_mode_from_settings(self):
        r = run_js(SOUND, """res = [null, "", "{}", '{"sounds":{"enabled":false,"done":"mods/my-spaces/silent.mp3"}}',
          '{"sounds":{"done":"mods/my-spaces/silent.mp3"}}', '{"sounds":{"enabled":true,"done":"x.mp3"}}',
          "{broken", "[1]"].map(modeFromSettings);""")
        self.assertEqual(r, ["all", "all", "all", "muted", "do-not-disturb", "all", None, None])

    def test_click_uses_an_async_context(self):
        with open(SOUND, encoding="utf-8") as f:
            src = f.read()
        self.assertIn(".on_click((_e, cx) => { cx.spawn((cx) => apply(view, nextMode(mode), cx)); })", src)
        self.assertNotIn("on_click((_e, cx) => apply(", src)

    def test_both_sound_blocks_share_props(self):
        # localStorage (the set-aside done) is per mod + props: both blocks must keep exactly {part: "sound"}.
        with open(os.path.join(REPO, "herdr", "layouts", "my.json"), encoding="utf-8") as f:
            text = f.read()
        blocks = [b for b in re.findall(r'"mod": "my-spaces",\s*"props": (\{[^}]*\})', text)]
        self.assertEqual([json.loads(b) for b in blocks], [{"part": "sound"}, {"part": "sound"}])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class OurSounds(unittest.TestCase):
    def test_sound_on(self):
        r = run_js(WATCH, """res = [undefined, null, "all", "loud", "do-not-disturb", "muted"]
          .map((m) => [soundOn(m, "agent"), soundOn(m, "notice")]);""")
        self.assertEqual(r, [[True, True]] * 4 + [[True, False], [False, False]])

    def test_may_play_reads_the_shared_key(self):
        r = run_js(WATCH, """const out = [];
          for (const m of [undefined, "do-not-disturb", "muted", "all"]) { setShared(SOUND_KEY, m); out.push([mayPlay("agent"), mayPlay("notice")]); }
          res = [SOUND_KEY, out];""")
        self.assertEqual(r[0], "my-spaces.sound-mode")
        self.assertEqual(r[1], [[True, True], [True, False], [False, False], [True, True]])

    def test_resources_uses_the_notice_kind(self):
        with open(os.path.join(REPO, "herdr", "mods", "my-tabs", "resources.js"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('mayPlay("notice")) playSound(', src)
        with open(WATCH, encoding="utf-8") as f:
            self.assertIn('mayPlay("agent")) playSound(', f.read())


class SilentMp3(unittest.TestCase):
    def test_tiny_mpeg_audio(self):
        with open(SILENT_MP3, "rb") as f:
            data = f.read()
        self.assertLess(len(data), 4096)
        self.assertEqual(data[0], 0xFF)                 # MPEG frame sync, no ID3 tag
        self.assertEqual(data[1] & 0xE0, 0xE0)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
    def test_really_silent(self):
        out = subprocess.run(["ffmpeg", "-nostdin", "-i", SILENT_MP3, "-af", "volumedetect", "-f", "null", "-"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        m = re.search(r"max_volume: (-?[\d.]+|-inf) dB", out.stderr)
        self.assertIsNotNone(m, out.stderr)
        self.assertTrue(m.group(1) == "-inf" or float(m.group(1)) <= -80)


if __name__ == "__main__":
    unittest.main()
