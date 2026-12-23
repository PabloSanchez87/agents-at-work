# Tests: how to run them and the rules for new ones

Read by agents.

**Supported platforms**: <e.g. Linux, macOS, native Windows, WSL>; CI runs <which>. A change that can behave differently on one of them is tested there before the PR.

## Running

| What | Command | When |
|---|---|---|
| Fast subset | `<command>` | before each commit |
| Full suite | `<command>` | before a PR |
| Some tests | `<command> <file or name>` | while working on one component |

Expected times (<machine>, <date>): fast <N> s (<items> tests), full <N> s. Update them when they change a lot.

## Rules for every test

- **Where**: <layout: one file per component; shared helpers in …>.
- **Isolation**: <the helper that gives a temp home (HOME + USERPROFILE) and temp dir>.
- **No hangs**: <timeouts on subprocesses; the runner's per-test limit>.
- **Platform**: <how POSIX scripts run on Windows; the skip helper with a reason>.
- **Speed**: <the slow / serial markers and what the fast subset leaves out>.

## Known exceptions

- <tests that are serial, platform-only or slow, and why>
