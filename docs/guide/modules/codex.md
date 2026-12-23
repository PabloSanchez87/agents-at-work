# codex: a second opinion that only reads

## What it gives

Claude Code can start Codex, OpenAI's agent, to review code, look something up or give an opinion. Another family of models sees other mistakes. Codex can read your repository, and it cannot change anything.

You need [Codex](https://github.com/openai/codex) installed and signed in with your own account. See if it can be used here:

```sh
python3 -I scripts/agent_probe.py codex
```

If it cannot, it says why.

## How you use it

Ask in a session of Claude Code inside Herdr:

> Ask Codex to review the last commit, and tell me what you agree with.

By hand:

```sh
spawn-child review-codex ~/code/api --text "Review the last commit. List the bugs you are sure of." --agent=codex
spawn-child --send review-codex "Look at the tests too."
spawn-child --close review-codex
```

Its answer is in its terminal, between the lines `REPORT-BEGIN` and `REPORT-END`.

## An example

To review a branch before you merge it:

```sh
git fetch origin
spawn-child review-codex . --text "Compare this branch with main. What could break?" --agent=codex --ref=origin/my-branch
```

## What it can see

- It works in a clean copy of the repository, not in your folder. What you have not committed is not there. Closing it deletes the copy.
- It has no network, and does not see the rest of your files. The limits are those of Codex's own sandbox, and they are checked before each start. If the check fails, Codex does not start.
- **It can read everything that was ever committed in that branch.** If a password was committed once, it is there, even if it was deleted later.
- With `--search` it can look things up on the internet, and then what it has read can leave in its searches. Do not use it with private code.

## What it installs

- Skill: `herdr-codex`, if the module `parallel` is on too.
- Skill for Codex: `my-tests`, with a block in `~/.codex/AGENTS.md`, if the module `tests` is on too.

There are no new commands: `spawn-child` belongs to [`parallel`](parallel.md), and this module needs it.

## Limits

- Codex does not report by itself. The session that started it gets a line each time it ends a turn, and reads its answer.
- It uses your Codex plan, not the one of Claude Code.
- On native Windows it needs Windows 11 24H2 or newer.

## Turn it on and off

```sh
python3 scripts/preferences.py set module.codex on
./scripts/link.sh
```

With `off` it goes away.
