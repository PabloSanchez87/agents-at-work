# tests: rules for good tests

## What it gives

A skill that Claude Code reads before it writes, changes or reviews tests, in any repository and any language. With it, the tests it writes:

- use a temporary folder, and never your real files;
- have a time limit, so none of them hangs;
- do not use the network nor your accounts;
- can run at the same time as others;
- say why, when they are skipped.

## How you use it

You do nothing: the agent loads it when the task has to do with tests. You can also ask for it:

> Use my-tests and tell me why this suite is slow.

If your repository has its own rules in `tests/README.md` or `CONTRIBUTING.md`, those win.

## An example

> Write a test for the function that reads the settings file. Use my-tests.

The agent first looks for the helpers your repository already has. Then it writes the test, sees it fail, and makes it pass.

## What it installs

- Skill: `my-tests`. With the module `codex` on, Codex gets it too.
- A line in the block of `~/.claude/CLAUDE.md` that says when to use it.

There are no commands.

## Limits

It is a text that the agent reads, not a program that checks. It makes good tests more likely, and guarantees nothing.

The agent also runs the tests before it commits, and in a big repository that takes time.

## Turn it off and on

```sh
python3 scripts/preferences.py set module.tests off
./scripts/link.sh
```

With `on` it comes back.
