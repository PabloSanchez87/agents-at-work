# guards: guardrails, not a wall

## What the guards do not stop

Read this first. The guards protect you from an agent that makes a mistake. They do not protect you from a program that wants to do harm.

- They read the command, not what a program does once it runs. A script that opens a file with passwords by itself is not noticed.
- They know secret files by their name. A password in a file called `notes.txt` looks like any other text.
- They only know the usual ways of publishing: `git push`, and merging with `gh`. Not a deployment, nor publishing a package.
- They protect the branches `main` and `master`, and no other.
- They run as you, with the same rights as the agent. An agent can edit them like any other file.
- They only see what Claude Code does. What you type in a terminal, or what another brand of agent does, does not pass through them.

The whole list, and what to use besides, is in [What the guards do not stop](../../guard-limits.md). If something would really hurt, use branch protection on GitHub, tokens with few permissions, and a separate account or a virtual machine for the agents.

## What they do

There are four. They look at each step of Claude Code before it happens, in all your projects, not only inside Herdr.

| Guard | What it does |
|---|---|
| Secrets | stops Claude Code from reading, searching or changing files that usually hold passwords and keys |
| Publishing | asks you before a merge of a pull request, a push to `main` or `master`, or a forced push |
| Other computers | asks you before an agent runs something on a computer linked in Herdr, or shows a port to your private network |
| Shared folder | asks you before an agent changes the branch of a folder where another agent is working |

One forced push passes without a question: `--force-with-lease` with the name of its own branch, never `main` or `master`. It is what an agent needs after a rebase, and git refuses it if somebody else pushed there since the last `git fetch`.

Besides them there are rules of Claude Code itself that keep it from opening the same secret files.

### Commands that agents cannot run

The same rules turn some commands off for the agents, also in **all your projects**. You can still run them yourself, in a terminal or in Claude Code with `!` in front:

| Command | Why |
|---|---|
| `gh auth token`, `git credential` | they print your passwords for GitHub |
| `gh gist`, `gh repo create` | they can make something of yours public |
| `gh repo delete` | it cannot be undone |
| `fric --push`, `fric --review` | they send your notes out of this computer: see [feedback](feedback.md) |
| The PowerShell tool | the guards cannot read its commands |

To let the agents use one, take its line out of `permissions.deny` in `~/.claude/settings.json`. The installer puts it back the next time it runs.

## How you use them

You do nothing: when a guard asks, you answer yes or no.

**To let the agents publish for a while**, type this yourself in Claude Code, with the `!` in front:

```
! my-grant 2h
```

For that time they can merge, push to `main` and run things on your linked computers without asking. It holds for all your agents and all your repositories, and 12 hours is the most. Any other forced push than the one above still asks. `my-grant status` says what it has let through, and `my-grant revoke` ends it. The guard stops an agent that tries to give itself this permission in the usual ways. It is not a lock: the permission is a file of your own user.

**To work with passwords without showing them**, there is `my-env`. It says which variables a `.env` file has, and never their values:

```sh
my-env names
my-env has API_URL
my-env add API_TOKEN
```

The last one adds an empty variable. You fill it in with your editor.

## An example

A program gives you a token, and you want it in your `.env` file without it going through the conversation. In a repository where git ignores `.env`, ask Claude Code to run the command like this:

```sh
my-env save API_TOKEN -- <command that prints the token>
```

It runs the command and keeps what it prints in the file. Neither you nor the agent sees it. If the command fails, nothing is saved, and its error message is shown with the values covered.

## If a guard cannot start

Then it stops the step, to be safe, and Claude Code can do almost nothing. You will see `a guard could not start, so this call is blocked`. An agent cannot repair that. You can, in an ordinary terminal:

1. If you moved the project's folder, or changed Python: run `./scripts/link.sh` in that folder (`scripts\link.ps1` on native Windows).
2. If you were in the middle of a `git pull` or a merge: finish it, or run `git restore claude/hooks` in that folder.
3. If you need Claude Code right now, there is a way to start it without hooks. It is in [If a guard cannot start](../../guard-limits.md#if-a-guard-cannot-start), with what you lose meanwhile.

## What it installs

- Commands: `my-env` and `my-grant`.
- Skill: `herdr-guards`, which tells the agent the right way when a guard stops it.
- Four hooks, and the rules for secret files and for the commands above, in `~/.claude/settings.json`.

## Turn it off and on

```sh
python3 scripts/preferences.py set module.guards off
./scripts/link.sh
```

The installer asks you to type a code of four digits, in a terminal. It does not accept it without a terminal, which is how agents run commands. Without the code the guards stay. The rules for secret files stay too: only uninstalling takes them out, on [Linux and WSL](../install-linux.md#uninstall) or on [native Windows](../install-windows.md#uninstall).

To have them again, write `on` and run the installer. The module `machines` needs this one.
