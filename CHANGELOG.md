# Changelog

What changes for who uses my-herdr, by version. `my-update` shows the sections between your version and the one it goes to. One
section for each version, the newest first, with its tag as the title: `## v1.2.3`.

## v0.1.0

The first public version.

- Panels for the Herdr desktop app: files, Git changes, GitHub, open ports, and the agents that other agents started.
- Guards for Claude Code: they block direct access to files known to hold secrets, and ask before a merge, a push to `main` or a
  change of branch under another agent. `docs/guard-limits.md` says what they do not stop.
- `my-issue` and `spawn-child` give each agent its own task, branch and folder.
- Skills and rules that tell Claude Code how to use all this, and how to write tests.
- Off until you turn them on: two linked computers, two Claude Code accounts, reviews by Codex, new versions of Herdr, and notes
  of what gets in your way.
- The installers show everything they are going to change, do all of it or nothing, and write down what they put. `my-unlink`
  takes out that and nothing else, and gives back what was there.
- `my-update` takes an installation to a released version and back. It shows what changes and asks, and tries the new version in a
  temporary home folder first. `my-update --check` only looks.
