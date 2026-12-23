# Names in use

For who changes this repository. A public name is one that a person, a setting, saved data or another file depends on. Use these, and write a new one here before you use it.

| What | Its name |
|---|---|
| The project | `agents-at-work` is the public name. `my-herdr` is its working name: folders, messages, `settings.my-herdr.json` |
| Commands and mods | start with `my-`, except `fric`, `spawn-child` and `herdr-window`. The list of what is installed is `scripts/modules.tsv` |
| Modules | `core`, `guards`, `parallel`, `tests`, `machines`, `accounts`, `codex`, `versions`, `feedback` |
| Environment variables | start with `MY_HERDR_` |
| Labels of a terminal in herdr-core | start with `my.`, such as `my.name`, `my.owner` and `my.peer.<…>` |
| Shared keys of the mods | start with the name of the mod, such as `my-github.latest` |

## Folders

| Folder | What it holds |
|---|---|
| `~/.config/my-herdr` | what the person chose (`preferences`), and the record of what is installed (`installed.json`) |
| `~/.cache/my-herdr` | what can be deleted: briefs, copies for the agents, usage |
| `~/.local/state/my-herdr` | logs, only on that computer |
| `~/.local/share/my-herdr` | the notes, if they are on |

## Accounts

- `main` is the default folder of a program (`~/.claude`), and `second` is the second Claude Code profile. They are fixed, and always accepted.
- The person can give each one a label: `account.main`, `account.second`, `account.codex` and `account.agy`. The label is what is shown.
- `account.pick` is `main` or `usage`: how the account of a new agent is chosen.

## Words between agents

- A child ends with `DONE`, `DONE_WITH_CONCERNS` or `BLOCKED`.
- A Codex child writes its answer between `REPORT-BEGIN` and `REPORT-END`.
- A review says `APPROVED` or `CHANGES`, and names the commit.
- The parts of a brief are `Goal`, `Allowed files`, `Contract`, `Verification` and `Report`.

## Old names

The project was first written in Spanish, with the prefix `mi-`. Some programs still know those names, to change or remove what an old installation left. Do not use them for anything new.
