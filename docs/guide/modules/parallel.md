# parallel: several agents at once

## What it gives

You ask one agent for several things, and it gives each one to an agent of its own. You see them all in Herdr, you can go into any of them, and each one tells the first when it finishes.

An agent that another one starts is called its *child*.

## How you use it

Most of the time you ask in your own words, in a session of Claude Code inside Herdr:

> Start two agents: one that looks for why the login test fails, and one that updates the documentation of the API. Tell me when both finish.

`Ctrl+Shift+M` shows them side by side.

**You can also start one by hand**, in a terminal of Herdr:

```sh
spawn-child review-login ~/code/api --text "Read the last commit and say what could break. Change nothing." --dry-run
```

With `--dry-run` it only shows what it would start. Without it, the agent starts. For a longer task write it in a file, and give the file instead of `--text`. Then:

```sh
spawn-child --check review-login
spawn-child --send review-login "Look at the tests too."
spawn-child --close review-login
```

An agent does not close by itself when it finishes. `spawn-child --clean` removes the ones that have already ended.

**One agent for each GitHub issue.** Inside the repository:

```sh
my-issue 142 143
my-issue --status
my-issue --close --merged
```

For each issue it makes a branch, a folder of its own (a git worktree) and a space in Herdr with its agent. The agent solves the issue, pushes the branch and opens a draft pull request. The last line cleans up those whose pull request is merged.

**A list of tasks for one agent.** It gets the next one each time it finishes:

```sh
my-queue <terminal> "Run the tests and fix what fails"
my-queue <terminal>
my-queue <terminal> --clear
```

`<terminal>` is its address, such as `t12`. `my-name --list` shows it.

## An example

You have an open branch and want another pair of eyes on it, without that agent seeing your half-finished changes:

```sh
spawn-child reviewer ~/code/api --text "Review this commit. List the bugs you are sure of." --ref=HEAD
```

With `--ref` it works in a separate copy, fixed at that commit. Closing it removes the copy.

## Before you use it

- **The agents work in Claude Code's auto mode**: they do not ask you before each step. The [guards](guards.md) do ask before publishing.
- **`my-issue` pushes a branch and opens a pull request** on GitHub with your account. That is its job, so it does not ask first.
- **`my-issue` has an agent read the issue and its comments.** In a public repository, strangers can write those. The agent is told to treat them as data and not as orders, but that is an instruction, not a lock. Read them before you start it.
- **The folder of an agent is marked as trusted** in Claude Code, so that it starts without a question. Use it with repositories you trust.
- **Each agent uses your plan.** `spawn-child` and `my-issue` warn you from 70 % of the 5-hour limit, and refuse from 90 %.
- **Never write a password in a task.** The task can be seen in the list of programs of the computer, and a copy stays in `~/.cache/my-herdr/briefs`.

## What it installs

- Commands: `spawn-child`, `my-issue` and `my-queue`.
- Skill: `herdr-parallel`, with how to split the work and write a task.
- A hook that asks you when Claude Code is about to start an agent you would not see.

## Limits

- Four at once for each session, counting the open pull requests of the repository. `--more` lifts it.
- They only start inside Herdr. Outside, `my-issue` and `spawn-child` refuse.
- Two agents that change the same file get in each other's way. Give each one its own folder, as `my-issue` does, or its own files.
- `my-issue --close` leaves alone a folder with work that is not committed or not pushed, and says so.

## Turn it off and on

```sh
python3 scripts/preferences.py set module.parallel off
./scripts/link.sh
```

With `on` it comes back.
