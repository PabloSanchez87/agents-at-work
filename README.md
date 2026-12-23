# agents-at-work

My setup for running several [Claude Code](https://claude.com/claude-code) agents in parallel in the [Herdr desktop app](https://herdr.dev): side panels, guardrails against common mistakes, and commands that give each agent its own task, branch and folder.

[Install](#getting-started) · [Guide](docs/guide/index.md) · [How I work with several agents](docs/guide/how-we-work.md) · [Guía rápida en español](docs/guide/quick-start.es.md)

![Herdr's window with this setup. On the left, five projects and eight agents: five are working, two are done and one needs you. In the centre, that agent wants to run git push origin main, and the guard asks for your permission first. On the right, the Git panel with the changed files. At the bottom, how much of the Claude, Codex and Antigravity limits is used.](docs/img/window.png)

*A staged example: the projects and the figures are invented.*

Herdr keeps the agents' terminals running and shows the status of each one. This project adds:

- **Panels** next to your terminals: files, Git changes, GitHub, open ports, and the agents that other agents started.
- **Parallel agents.** `my-issue 142 143` gives each GitHub issue its own branch, git worktree and agent, and each agent opens a draft pull request. `Ctrl+Shift+M` shows them side by side.
- **Guards.** Claude Code hooks that block direct access to files known to hold secrets, and ask you before an agent merges, pushes to `main` or switches the branch of a folder where another agent is working.
- **Skills and rules** that tell Claude Code how to use all this, and what to ask you first.

Other modules stay off until you turn them on: two linked computers, two Claude Code accounts, read-only reviews by Codex, what a new version of Herdr changes, and notes of what gets in your way. See [all the modules](docs/guide/index.md#the-modules).

## Why not just Claude Code's own permissions

This project uses them too. The guards add context that a rule on the text of a command does not have: which branch a push will reach, even after a `cd` or a branch switch in the same command, and whether another agent is working in that folder. To let agents push and merge without asking for a while, you type `! my-grant 2h` yourself. It covers all your agents and repositories, and it also lets them run things on the computers you linked in Herdr. A forced push to `main` still asks. It ends on its own or when you [revoke it](docs/guide/modules/guards.md#how-you-use-them).

**They are guardrails against mistakes, not a sandbox or a security boundary.** They run as your own user, and they do not see what a script does once it starts. [What the guards do not stop](docs/guard-limits.md) lists the limits I know, each with a test, and what to use alongside them, starting with branch protection on GitHub.

## What I learned building it

I built this with the same agents it coordinates. Three things that happened:

- Two agents read the whole updater and found nothing serious. A third one, told to reproduce each problem before reporting it, found 14. Six of them had to be fixed before merging.
- Reviews kept finding one more way to push past the guard, so we tried it against real Git, with [random commands made to be difficult](scripts/gate_trial.py). After the last fix came 2,828 new ones. Of the 714 that moved `main`, the old guard let 622 pass without asking, and the new one none. They were new mixtures of the pieces I knew, so this says nothing about a trick nobody has thought of. The old guard is not in this repository, so you can only repeat the half about the new one.

  The price is more questions: it asks about 54% of the harmless commands of that test, and the old one asked about 17%. In real use it is small: 9 more questions in about 9,950 push and merge commands from my own sessions.
- A test changed my real Claude Code settings and left one account without guards for 41 seconds. Now the tests run in a throwaway home folder.

[How I work with several agents](docs/guide/how-we-work.md) has the rest, including what did not work and what I still do not know.

## Before you install

- It is for the **Herdr desktop app** (`herdr-app` and `hc`), not for Herdr TUI, which is a separate product. The versions I use are in [reference/VERSIONS.txt](reference/VERSIONS.txt).
- It changes your **user-level Claude Code settings**, so the guards and the rules work in all your projects, not only inside Herdr.
- The agents it starts run in **Claude Code's auto mode**, in folders it marks as trusted. Use it with repositories you trust.
- `my-issue` has an agent read the issue and its comments. **In a public repository, strangers can write those.** The agent is told to treat them as data and not as orders, but that is an instruction, not a lock against prompt injection. Read them before you start it.
- It has no service or telemetry of its own. Claude Code, `git`, `gh` and Codex talk to their own services with your accounts, and several agents use up your limits faster.

| System | Status |
|---|---|
| WSL on Windows 11 | used every day |
| Native Windows 11 | used every day, with [some limits](docs/guide/install-windows.md#limits-of-native-windows) |
| Linux without WSL | installed, updated and removed in a Debian 13 container; the desktop app is untested there |
| macOS | not supported |

## Getting started

You need the Herdr desktop app, Claude Code (signed in), Python 3.9 or newer and git 2.31 or newer. `my-issue` and the GitHub panel also need `gh`, signed in. On native Windows you need [Git for Windows](https://git-scm.com) too: the guards do not work without it.

On Linux or WSL:

```sh
git clone https://github.com/PabloSanchez87/agents-at-work ~/agents-at-work
cd ~/agents-at-work
git switch --detach "$(git describe --tags --abbrev=0)"
./scripts/link.sh --dry-run    # shows every change and writes nothing
./scripts/link.sh              # installs
```

The third line goes to the last version that came out, instead of the work of today. On native Windows the installer is `scripts\link.ps1`. Follow the guide for your system the first time. It also says which files change, how to check that the guards work, and how to update:

- [Linux and WSL](docs/guide/install-linux.md)
- [Native Windows](docs/guide/install-windows.md)

To remove it, run `my-unlink --force`. It restores the files it replaced and keeps what you wrote. It needs `--force` because it removes the guards too, and it asks you to type a code first. `my-unlink --force --dry-run` shows what would go.

Commands start with `my-` and settings live in `~/.config/my-herdr`, after the project's working name.

## Status and credits

This is a personal project that I use every day. It is experimental, it changes often, and I cannot promise support. It is independent and unofficial: not affiliated with Herdr or Anthropic.

[CLAUDE.md](CLAUDE.md) explains how the repository is organised, and [tests/README.md](tests/README.md) how it is tested. Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

Licence: [Apache 2.0](LICENSE). Some panels, the icons and the themes come from other projects with their own licences: see [NOTICE](NOTICE) and [the list, file by file](herdr/THIRD_PARTY.md). Thanks to the authors of [Herdr](https://github.com/herdrdev), [herdr-ports](https://github.com/ship-it-mind/herdr-ports), [herdr-github](https://github.com/alarboulletmarin/herdr-github), [herdr-file-preview](https://github.com/bborrero14/herdr-file-preview) and [Lucide](https://lucide.dev).

Made by [Pablo Sánchez](https://github.com/PabloSanchez87) with AI agents. They write, test and review. I set the rules and decide what ships.
