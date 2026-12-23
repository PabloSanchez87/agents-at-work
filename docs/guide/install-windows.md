# Install it on native Windows

At the end of this page you have Herdr with our panels, and Claude Code with our guards and skills.

This page is for Herdr with its terminals in Windows itself, which is used every day on Windows 11. If your projects are inside WSL, follow [the guide for Linux and WSL](install-linux.md).

## 1. What you need

- Windows 11.
- [Git for Windows](https://git-scm.com). **It is a must**: the guards and the other hooks run with its Git Bash. Without it they do not run, and there are no guards.
- Python 3.9 or newer, installed as below. The one of the Microsoft Store does not work here.
- [Claude Code](https://claude.com/claude-code), signed in.
- GitHub's command line, `gh`, signed in. Only the GitHub panel and `my-issue` use it.

In PowerShell:

```powershell
winget install Git.Git
winget install Python.Python.3.12
winget install GitHub.cli
```

Then add two folders to your `Path`. Open Settings, look for "environment variables", and edit the `Path` of your user:

- `C:\Program Files\Git\bin`: the panels need it. Not `Git\usr\bin`, which hides programs of Windows.
- `%USERPROFILE%\.local\bin`: our commands go there.

Open a new PowerShell and check it:

```powershell
py -3 --version
git --version
claude --version
gh auth status
```

## 2. Install Herdr

```powershell
irm https://releases.herdr.dev/app/install.ps1 | iex
```

This is Herdr's own installer. Open a new PowerShell and check it:

```powershell
herdr-app --version
hc --version
```

The versions we have tried are in `reference/VERSIONS.txt`. If Herdr is open, close it before step 5.

## 3. Get the project

```powershell
git clone https://github.com/PabloSanchez87/agents-at-work $env:USERPROFILE\agents-at-work
cd $env:USERPROFILE\agents-at-work
```

Then put it in the last version that came out, instead of the work of today. This says which one it is, and installs nothing:

```powershell
py -3 -I scripts\update.py --check
```

```powershell
git switch --detach <version>
```

Write the name as `--check` shows it, such as `v0.1.0`. Do it even if you already have the last version. After this you are not in a branch, and that is fine: [updating](#update) is `my-update`, not `git pull`.

That folder is a good one. If you choose another, it has to stay there, on a disk of Windows and not inside WSL. Claude Code runs the guards from it: if you move it, the guards stop every action until you run the installer again from the new place.

From here on, every command runs in that folder, in PowerShell.

## 4. See what it will change

```powershell
powershell -ExecutionPolicy Bypass -File scripts\link.ps1 --dry-run
```

This writes nothing, and it does not need administrator rights. `-ExecutionPolicy Bypass` is only for this one run. It shows the whole list:

- **Herdr's folder**, `%USERPROFILE%\.config\herdr-app`: our panels, layout, themes, shortcuts and settings.
- **Claude Code's folder**, `%USERPROFILE%\.claude`: hooks, rules that keep Claude Code from opening files with passwords and from running [a few commands](modules/guards.md#commands-that-agents-cannot-run), the status line, our skills, and a marked block in your `CLAUDE.md`. They work in all your projects, not only inside Herdr.
- **Your commands**, `%USERPROFILE%\.local\bin`: each command twice, one for Git Bash and one that ends in `.cmd` for PowerShell.
- **This copy of the project**: two git settings, so that `git pull` puts your changes on top.

A new installation has the modules `core`, `guards`, `parallel` and `tests`, and the rest are off. This shows how they are:

```powershell
py -3 scripts\preferences.py modules
```

To choose others, do it now: see [Make it yours](customise.md#modules). It is written for Linux: [this table](#when-another-guide-says-it-for-linux) says how to type it here.

## 5. Install it

Close Herdr, and then:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\link.ps1
```

It shows the list again. In a terminal it asks `Go on? [y/N]` the first time, and later only when it replaces something of yours; what runs without a terminal, such as a script, is not asked. It does everything or nothing: if a step fails, it puts back what was there. If you had your own `keys.json`, it keeps it beside the new one as `keys.json.before-my-herdr`.

At the end it may warn you that a folder is not on your `PATH`: see step 1. You can run it as often as you like. When there is nothing to change, it says so and changes nothing.

Close the Claude Code sessions that were open and start them again, so that they read the new settings.

## 6. Open Herdr

Open **Herdr** from the Start menu. In its settings (`Ctrl+,`), under "Machines", "This computer" must be Windows and not a distribution of WSL.

Then change to our layout, called `my`. With the window open:

```powershell
herdr-app do layout.switch --name my
```

## 7. Check that it works

The commands are installed, and the guards are in Claude Code's settings. The last line must say `0`:

```powershell
where.exe my-name my-unlink spawn-child
py -3 -I scripts\claude_account.py guarded $env:USERPROFILE\.claude
echo $LASTEXITCODE
```

The first guard really stops something. This gives it a made-up call, as Claude Code does, and the answer must have `"permissionDecision": "deny"`. If your Windows uses UTF-8 for everything, it says `"ask"` here, because PowerShell puts an invisible mark before the text. Claude Code does not, so go on to the next check:

```powershell
echo '{"tool_name": "Read", "tool_input": {"file_path": ".env"}}' | py -3 -I claude\hooks\secrets_guard.py
```

Then try it for real, because only this shows that Claude Code runs the guards. Make an empty folder with a file called `.env` that has a made-up line in it. Open Claude Code there, in a new terminal of Herdr, and ask it to read that file. **It must refuse.** If it shows you the line, do not work with agents until you know why: look at [the usual errors](#the-usual-errors).

What the guards do not stop is in [this list](../guard-limits.md). Read it before you trust them. The next page is [what you get and how to use it](modules/core.md).

## When another guide says it for Linux

| There | Here |
|---|---|
| `./scripts/link.sh` | `powershell -ExecutionPolicy Bypass -File scripts\link.ps1` |
| `python3` | `py -3` |
| `~/.config`, `~/.claude` | the same folders in `%USERPROFILE%` |
| Any other block of commands | a terminal of Git Bash |

## Administrator rights

Nothing here needs them. When some other task does, the agent does not take them by itself: it gives you a line to type in Claude Code, such as `! sudo <command>`. Windows opens its own window, and you say yes or no.

For that you need the `sudo` of Windows 11, version 24H2 or newer. It is off at first:

1. Open Settings, look for "sudo" and turn it on.
2. Make it show the result in the same terminal, so that the agent sees it. Without this it opens another window:

```powershell
sudo sudo config --enable normal
sudo config
```

The last line says which mode it is in: it must be "Inline".

- **It says that it must run as an administrator**: the setting itself needs the rights. That is why `sudo` is written twice in the line above.
- **It says that sudo is disabled**: do the first step again.
- **Windows asks for the password of another person**: your account is not an administrator of this computer. Ask whoever is.

## Limits of native Windows

- **Everything goes through Git Bash.** `herdr-window`, `my-herdr-render` (it draws the documents) and the other commands have no version of their own for PowerShell: the `.cmd` files call Git Bash. An argument with quotes, `%` or `!` may arrive changed. Type that one in Git Bash.
- **Claude Code does not use PowerShell.** Our rules turn off its PowerShell tool, because the guards cannot read those commands. It uses Git Bash. You can use PowerShell as always.
- **Run the installer again after each `git pull`** (`my-update` does it by itself). The shortcuts, the layout and the themes do not follow the project by themselves here.
- **The list of `Ctrl+Shift+P`** may lack the entries of our panels. Use [their shortcuts](modules/core.md#how-you-use-it).
- **PDF, Office and HTML files need other programs**: Poppler for all of them, Chrome or Edge for HTML, and LibreOffice for Office. The first two lines install what Windows does not have:

```powershell
winget install oschwartz10612.Poppler
winget install TheDocumentFoundation.LibreOffice
```

- **`my-try` is not here.** It opens a second window to try changes in the panels, and it is only for Linux.

## Update

In PowerShell, from any folder:

```powershell
my-update --check
```

That says which version you have, which one is the last, and what changes. It installs nothing. To go to the last one, close Herdr and run this in a PowerShell window of your own. It refuses to run without a terminal, which is how agents run commands:

```powershell
my-update
```

It shows the address the new version comes from, what changes and which agents are open, and asks `Go on? [y/N]`. If it says that `CHANGELOG.md` has nothing of it, `git diff --stat <yours> <the new one>` in the folder of the project shows which files change. Read the address: an update runs what comes from there, and the versions are not signed yet. Then:

1. It tries the new version in a temporary folder. If it does not work on your computer, it says why and nothing has changed.
2. It puts the new version in this folder, runs its installer and checks it. If something fails, it goes back by itself.

The guards of every open session change at once. Agents may stop with an error for a few seconds, until the installer ends.

Windows does not let a file be replaced while some programs have it open. If one that has to change is open, it stops before it moves anything and says which: close that program and run it again.

To go back to the version before the update:

```powershell
my-update --back
```

It works while you have not changed your choices or installed again since. If you have, it says what changed. To go to one version by its name, older or newer, write it as `--check` shows it: `my-update --to v0.2.0`.

If the update is cut short, because the window was closed or the computer turned off, run `my-update` again. It says where it was, and asks whether to go back or to finish.

It never writes over a file of yours. If you edited a file of the project, or have one where the new version brings another, it stops and says which.

**If you change the code of the project**, work in `main` and use this instead. `my-update` stops when it finds commits of your own:

```powershell
cd $env:USERPROFILE\agents-at-work
git switch main
git pull
powershell -ExecutionPolicy Bypass -File scripts\link.ps1 --dry-run
powershell -ExecutionPolicy Bypass -File scripts\link.ps1
```

## Uninstall

First see what will go. This writes nothing:

```powershell
my-unlink --force --dry-run
```

Then close Herdr, and with no agent working:

```powershell
my-unlink --force
```

It takes the guards out too, so it asks you to type a code of four digits. Without `--force` it stops, to not leave Claude Code without guards by mistake. If it was cut half-way and the command is no longer there, `py -3 -I scripts\install.py --unlink --force` is the same.

It gives back the files it had replaced. What you wrote yourself stays, also inside those files. If one of ours is no longer as the installer left it, it stays too, and it tells you which. These also stay, and you can delete them by hand:

| What | Where, in `%USERPROFILE%` |
|---|---|
| Your choices: modules, names, accounts | `.config\my-herdr` |
| Your notes, if you turned them on | `.local\share\my-herdr` |
| Temporary files, and the tasks you gave to agents | `.cache\my-herdr` |
| The log of the agents, only on this computer | `.local\state\my-herdr` |
| The worktrees of `my-issue` | `.herdr\worktrees` |
| This copy of the project | `agents-at-work` |

Herdr, Claude Code and the programs of step 1 stay as they are.

## The usual errors

When the installer stops, it changes nothing. On a new computer that also means that there are no guards yet, and it says so.

| What you see | What to do |
|---|---|
| `No Python 3.9 or newer` | Install it with the line of step 1 and open a new PowerShell. The one of the Store does not count. |
| `No git on your PATH` | Install Git for Windows and open a new PowerShell. |
| `Git Bash … not found` | You have another git. Install Git for Windows: without it the guards do not run. |
| `another program has it open` | The line says which file. Close that program, most often Herdr, and run the installer again. |
| `another program has open what changes` | The same, in an update: close it and run `my-update` again. Nothing was moved. |
| `… leads to nothing now` | One of your files or folders is a link or a junction, and what it leads to is not there: often a drive that is not connected. Bring it back, or remove the link if it is gone for good, and run the same command again. |
| `an update of my-herdr … was left half done` | An update was cut short, or a program had a file open. Close it and run `my-update`: it goes back or finishes, as you say. |
| `my-update` is not recognized, after an update that was cut short | Run its copy: `py -3 -I $env:USERPROFILE\.cache\my-herdr\update\program\scripts\update.py`. If it is not there either, `.config\my-herdr\update.json`, in your user folder, says how to go back by hand. |
| `is saved as UTF-16` | An editor, or an old PowerShell, saved your file in another format. The same line has the command that changes it. |
| `is not on your PATH` | Add that folder to the `Path` of your user (step 1). Then close Herdr and Claude Code and open them again. |
| `HOME is set to` | Some companies set that variable to another disk. Delete it, or give it the value the line says. Otherwise half of the programs look in another folder. |
| `a guard could not start, so this call is blocked` | Often the folder was moved, or Python was. Run the installer from where the folder is now. For the rest, see [If a guard cannot start](../guard-limits.md#if-a-guard-cannot-start). |
| Claude Code reads the `.env` of step 7 | Start Claude Code again. If it still does, Git Bash is missing: install Git for Windows and run the installer again. |
| `would have no publish gate` | You ran `my-unlink` without `--force`. See [Uninstall](#uninstall). |
| A panel does not open, or the window is the usual one of Herdr | You are in another layout. Change to `my` (step 6). |
