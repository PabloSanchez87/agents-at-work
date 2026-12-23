# Install it on Linux or WSL

At the end of this page you have Herdr with our panels, and Claude Code with our guards and skills.

It is used every day on WSL with Ubuntu. Without WSL, it was installed, updated and uninstalled in a clean Debian 13 container, but nobody has opened Herdr's window there yet.

## 1. What you need

- Linux, or WSL on Windows 11. On an older WSL, run `wsl --update` in Windows first: without it the window does not show.
- Python 3.9 or newer, and git 2.31 or newer.
- [Claude Code](https://claude.com/claude-code), signed in.
- GitHub's command line, `gh`, signed in. Only the GitHub panel and `my-issue` use it.

On Debian and Ubuntu:

```sh
sudo apt install -y git python3 gh poppler-utils micro iproute2 lsof libxkbcommon0
```

`poppler-utils` shows PDF files, `micro` is a small editor, `iproute2` and `lsof` find which program uses a port, and `libxkbcommon0` reads the keyboard for Herdr's window: a system without a desktop does not have it, and `herdr-app` does not start. If you want them, LibreOffice shows Office files, and Chrome or Chromium shows HTML pages and Mermaid diagrams.

Check it:

```sh
python3 --version
git --version
claude --version
gh auth status
```

## 2. Install Herdr, and do not open it yet

```sh
curl -fsSL https://releases.herdr.dev/app/install.sh | sh
```

This is Herdr's own installer. It leaves the window (`herdr-app`) and the program that keeps the terminals alive (`hc`) in `~/.local/bin`. Open a new terminal and check it:

```sh
herdr-app --version
hc --version
```

The versions we have tried are in `reference/VERSIONS.txt`.

If Herdr was already open once, it has written its own shortcuts file, and step 5 will leave it alone and tell you. See [the usual errors](#the-usual-errors).

## 3. Get the project

```sh
git clone https://github.com/PabloSanchez87/agents-at-work ~/agents-at-work
cd ~/agents-at-work
```

Then put it in the last version that came out, instead of the work of today. This says which one it is, and installs nothing:

```sh
./scripts/update.py --check
```

```sh
git switch --detach <version>
```

Write the name as `--check` shows it, such as `v0.1.0`. Do it even if you already have the last version. After this you are not in a branch, and that is fine: [updating](#update) is `my-update`, not `git pull`.

Choose a folder that will stay there. Claude Code runs the guards from it: if you move it, the guards stop every action until you run the installer again from the new place.

From here on, every command runs in that folder.

## 4. See what it will change

```sh
./scripts/link.sh --dry-run
```

This writes nothing. It shows the whole list:

- **Herdr's folder**, `~/.config/herdr-app`: links to our panels, layout, themes and shortcuts, and a copy of the settings.
- **Claude Code's folder**, `~/.claude`: hooks, rules that keep Claude Code from opening files with passwords and from running [a few commands](modules/guards.md#commands-that-agents-cannot-run), the status line, our skills, and a marked block in your `CLAUDE.md`. They work in all your projects, not only inside Herdr. What you already had there stays, with a copy in `.bak` files.
- **Your commands**, `~/.local/bin`: the commands of the modules that are on.
- **This copy of the project**: two git settings, so that `git pull` puts your changes on top.

If you do not want one of the modules, turn it off now: see [Make it yours](customise.md#modules).

## 5. Install it

```sh
./scripts/link.sh
```

It shows the list again. In a terminal it asks `Go on? [y/N]` the first time, and later only when it replaces something of yours; what runs without a terminal, such as a script, is not asked. It does everything or nothing: if a step fails, it puts back what was there. You can run it as often as you like. When there is nothing to change, it says so and changes nothing.

Close the Claude Code sessions that were open and start them again, so that they read the new settings.

## 6. Open Herdr

On Linux, from the menu of your desktop, or:

```sh
nohup herdr-app > ~/.cache/herdr-app.log 2>&1 &
```

On WSL there are two ways to have the window, and one is enough. The first is the simplest: Herdr runs inside Linux. Create an icon in the Start menu once, and open **Herdr (WSL)** from there:

```sh
./scripts/wsl-shortcut.sh
```

The second is Herdr's Windows app in WSL mode, for whoever already has it or wants a normal Windows window. It has its own folder in Windows, so link the panels there too. It needs the developer mode of Windows: open Settings, look for "developer" and turn it on. Then:

```sh
./scripts/link-windows-from-wsl.sh
```

Then change to our layout, called `my`: press `Ctrl+Shift+P`, type "layout" and choose it. Or, with the window open:

```sh
herdr-app do layout.switch --name my
```

## 7. Check that it works

In the folder of the project, see that the commands and the guards are installed:

```sh
command -v fric my-name spawn-child herdr-window
python3 -I scripts/claude_account.py guarded ~/.claude && echo "guards: installed"
```

The first guard really stops something. This gives it a made-up call, as Claude Code does, and the answer must have `"permissionDecision": "deny"`:

```sh
echo '{"tool_name": "Read", "tool_input": {"file_path": ".env"}}' | python3 -I claude/hooks/secrets_guard.py
```

Then try it for real. Make an empty folder with a file called `.env` that has a made-up line in it. Open Claude Code there, in a new terminal of Herdr, and ask it to read that file. It must refuse.

In the window, press `Ctrl+Shift+A`: the panel with your files opens. The next page to read is [what you get and how to use it](modules/core.md).

## Update

From the folder of the project, or any other:

```sh
my-update --check
```

That says which version you have, which one is the last, and what changes. It installs nothing. To go to the last one, run this in a terminal of your own. It refuses to run without a terminal, which is how agents run commands:

```sh
my-update
```

It shows the address the new version comes from, what changes and which agents are open, and asks `Go on? [y/N]`. If it says that `CHANGELOG.md` has nothing of it, `git diff --stat <yours> <the new one>` in the folder of the project shows which files change. Read the address: an update runs what comes from there, and the versions are not signed yet. Then:

1. It tries the new version in a temporary folder. If it does not work on your computer, it says why and nothing has changed.
2. It puts the new version in this folder, runs its installer and checks it. If something fails, it goes back by itself.

The guards of every open session change at once. Agents may stop with an error for a few seconds, until the installer ends. With Herdr open, the panels load again by themselves. If you use Herdr's Windows app in WSL mode, run `./scripts/link-windows-from-wsl.sh` again, in case there are new panels.

To go back to the version before the update:

```sh
my-update --back
```

It asks too, so it also needs a terminal. It works while you have not changed your choices or installed again since. If you have, it says what changed. To go to one version by its name, older or newer, write it as `--check` shows it: `my-update --to v0.2.0`.

If the update is cut short, because the terminal was closed or the computer turned off, run `my-update` again. It says where it was, and asks whether to go back or to finish.

It never writes over a file of yours. If you edited a file of the project, or have one where the new version brings another, it stops and says which.

**If you change the code of the project**, work in `main` and use this instead. `my-update` stops when it finds commits of your own:

```sh
cd ~/agents-at-work
git switch main
git pull
./scripts/link.sh
```

## Uninstall

First see what will go. This writes nothing:

```sh
my-unlink --force --dry-run
```

Then, with no agent working:

```sh
my-unlink --force
```

It takes the guards out too, so it asks you to type a code of four digits. Without `--force` it stops, to not leave Claude Code without guards by mistake.

It gives back the files it had replaced. What you wrote yourself stays, also inside those files. If one of ours is no longer as the installer left it, it stays too, and it tells you which.

These also stay. Delete them by hand if you do not want them:

| What | Where |
|---|---|
| Your choices: modules, names, accounts | `~/.config/my-herdr` |
| Your notes, if you turned them on | `~/.local/share/my-herdr` |
| Temporary files, and the tasks you gave to agents | `~/.cache/my-herdr` |
| The log of the agents, only on this computer | `~/.local/state/my-herdr` |
| The worktrees of `my-issue` | `~/.herdr/worktrees` |
| This copy of the project | `~/agents-at-work` |

Herdr and Claude Code are other programs, and they stay as they are.

## The usual errors

| What you see | What to do |
|---|---|
| `link.sh: python3 is missing or older than 3.9` | Install a newer Python. Nothing was changed. |
| `keys.json exists and is not a link; leaving it alone` | Herdr, or you, had written that file. To use our shortcuts, move it away with `mv ~/.config/herdr-app/keys.json ~/.config/herdr-app/keys.json.before` and run `./scripts/link.sh` again. To keep yours, do nothing. |
| `fric: command not found`, or the same with `hc` or another command | `~/.local/bin` is not in your `PATH`. Add `export PATH="$HOME/.local/bin:$PATH"` to `~/.profile`, and also to `~/.bashrc` or `~/.zshrc`. Open a new terminal. |
| `a guard does not work with the command of the settings` | The installer tried the guards before it wrote anything, and one failed. The lines below say which one and the likely cause. Nothing was changed. |
| `a guard could not start, so this call is blocked` | Often the folder was moved: run `./scripts/link.sh` from where it is now. For the rest, see [If a guard cannot start](../guard-limits.md#if-a-guard-cannot-start). |
| `read-only: … Make it writable and run the installer again` | One of your files does not let itself be changed. Nothing was changed. |
| `… leads to nothing now` | One of your files or folders is a link, and what it leads to is not there: often a disk that is not mounted. Bring it back, or remove the link if it is gone for good, and run the same command again. |
| `an update of my-herdr … was left half done` | An update was cut short. Run `my-update`: it goes back or finishes, as you say. |
| `my-update: command not found`, after an update that was cut short | Run its copy: `python3 -I ~/.cache/my-herdr/update/program/scripts/update.py`. If it is not there either, `~/.config/my-herdr/update.json` says how to go back by hand. |
| `is a git worktree and may not install` | You are in a git worktree of the project. Run it in the folder you cloned. |
| `would have no publish gate` | You ran `my-unlink` without `--force`. See [Uninstall](#uninstall). |
| A panel does not open, or the window is the usual one of Herdr | You are in another layout. Change to `my` (step 6). |
| You need more detail | `herdr-window status` says what the window shows and its errors, and `~/.cache/herdr-app.log` has its messages. |
