# agents-at-work

Instructions for agents that work on this repository. It is an environment for working with agents on top of Herdr (its window, `herdr-app`, and its core, `hc`) and Claude Code. Start with `README.md` and `docs/guide/index.md`.

Commands start with `my-`, and folders and settings use the project's working name, `my-herdr`.

## Where things are

- `herdr/mods/`: the panels, one folder each. `herdr/layouts/my.json`: the layout. `herdr/config/`: shortcuts and settings.
- `claude/`: what is installed for Claude Code: hooks, skills and the block for `CLAUDE.md`.
- `scripts/`: the commands and the installers. `scripts/modules.tsv` says what each module installs.
- `reference/`: Herdr's own documentation and types, for the versions in `reference/VERSIONS.txt`.
- `docs/guide/`: the guides. `docs/guard-limits.md`: what the guards do not stop. `docs/english/glossary.md`: the names in use. `SECURITY.md`: how to report a problem.
- `tests/`: the tests, with their rules in `tests/README.md`.

## Rules

- Reply in the language of the person. Everything in the repository is in English, except a few documents for people in Spanish.
- **What Herdr can do is in `reference/`**, not in what you remember. If something does not appear there, say so.
- Mods are JavaScript on GPUI. There is no HTML, CSS, Node or `setTimeout`. After a change: `herdr-app check <folder of the mod>`, and `./scripts/reload.sh` with the window open.
- **Every change must work on Linux, WSL and native Windows.** `scripts/link.sh` and `scripts/link.ps1` do the same job: a change in one needs its pair. Say what you tried and on which system.
- A new command, mod, hook or skill needs its line in `scripts/modules.tsv`. Check it with `python3 scripts/modules.py check`.
- Public names start with `my-`. Use those of the glossary, and add a new one there.
- A change to a guard also updates `docs/guard-limits.md` and its test. Say plainly what is not covered.
- A change that makes a guide wrong corrects the guide in the same change. A guide says only what was tried.
- To change a file that comes from another project, look first at `herdr/THIRD_PARTY.md`, and note there what you changed. A new file from outside needs its line and its licence.
- No personal data in the repository: no names of people or computers, addresses, real paths or secrets. In examples use `example.invalid`, `192.0.2.7` and `/home/u`.

## Be careful

- Do not run an installer, nor `my-unlink`, to try it: they change the person's real files. The tests do it in a temporary home. From a git worktree the installers refuse.
- Never run `my-grant` or `my-orchestrator`. Only a person types them.
- Merge, push to `main` and publish only when the person asks for it.

## Tests

```sh
python3 -I tests/run.py --fast
python3 -I tests/run.py
```

The first one before each commit, and the second one before a pull request. A new test uses its own temporary folder and home, has a time limit on each program it starts, and says why when it is skipped.
