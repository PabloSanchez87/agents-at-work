# core: the panels and the basics

This module is always on. The other modules build on it.

## What it gives

- **Side panels** in Herdr's window: your files, git, GitHub, ports and agents.
- **Shortcuts** for all of them.
- **Names** for the sessions, so that you and the agents talk about "laptop · api" and not about "t37".
- **What Claude Code needs to know about Herdr**: how to open a tab, show you a file or start a long process where you can see it, and what it must ask you first.

## How you use it

Change to the layout `my` (`Ctrl+Shift+P`, then "layout"). The button `+` of the tab bar opens a tab with Claude Code or another agent.

| Shortcut | What opens |
|---|---|
| `Ctrl+Shift+A` | Files: the tree of the folder, and a view of each file |
| `Ctrl+Shift+D` | Changes: what git sees in the folder, and its history |
| `Ctrl+Shift+G` | GitHub: issues and pull requests of the repository |
| `Ctrl+Shift+R` | Ports: the servers that are listening, and which terminal started them |
| `Ctrl+Shift+M` | Watch agents: the agents that the current one started, side by side |
| `Ctrl+Shift+H` | Commands: our commands with a line of help. It writes the one you choose in your terminal, and you press Enter |
| `Ctrl+Shift+I` | A document, by its path |
| `Ctrl+Shift+P` | Everything else, by name |

The same shortcut closes the panel. More of them, and how to change them, in [Make it yours](../customise.md#shortcuts).

**Files.** It shows Markdown, code, PDF, images, HTML and Office files. A double click opens a file, and `Ctrl` and a click on a path in any terminal opens it here. In the `Raw` view you can edit: `Ctrl+S` saves. A right click has the rest: new, rename, copy, delete.

**The list of agents**, on the left, says how each one is: working, finished or waiting for you.

**The bar at the bottom** shows how much of your plan you have used, in the last 5 hours and 7 days, and how busy the computer is.

**Names.** A session names itself when it knows its task, and you can name it with `F2` on its tab. Yours wins.

```sh
my-name --list
```

## An example

Start Claude Code in a terminal of Herdr and ask:

> Start the development server in a tab I can see, and open the README beside this terminal.

It opens both in the window. You can go into that tab, read it and stop it, like any other.

## What it installs

- Commands: `fric`, `herdr-window`, `my-herdr-render`, `my-name`, `my-unlink`, `my-update` and `my-try`. The last one only on Linux and WSL.
- Skill: `herdr`.
- The panels, the layout `my`, the shortcuts and the themes.
- Hooks: one tells each session where it is, one stops a common mistake with variables in zsh, one checks a panel after it is edited, and one is the status line.
- A block in `~/.claude/CLAUDE.md`, between marks. It is written again on each installation, so write your own lines outside it.

What each command is for:

- `herdr-window status` says what the window shows and its errors. `herdr-window do <command>` gives it an order.
- `my-try open` opens a second window to test changes to the panels without touching yours. See [Panels of your own](../customise.md#panels-of-your-own).
- `fric` writes a note about what gets in your way. It does nothing until you turn on [`feedback`](feedback.md).
- `my-herdr-render` is what the file view uses inside.
- `my-update` goes to the last version, and back. `my-update --check` only looks. See Update, for [Linux and WSL](../install-linux.md#update) or [native Windows](../install-windows.md#update).
- `my-unlink` uninstalls. See Uninstall, for [Linux and WSL](../install-linux.md#uninstall) or [native Windows](../install-windows.md#uninstall).

## Limits

- Files bigger than 1 MB, and files of another computer, can be read and not edited in the Files panel.
- What you delete in the Files panel goes to the trash of your system, and is deleted for good after 30 days.
- The panels run with your own rights, like every mod of Herdr. Read a mod of other people before you add it.
- The use of the plan only shows with a subscription, and after the first answer of a session.
