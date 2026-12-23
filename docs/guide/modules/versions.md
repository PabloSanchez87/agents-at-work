# versions: what a new Herdr changes

## What it gives

Herdr has new versions very often, and one of them can change something our panels use. This module tells you what a new version brings before you install it, and checks our panels afterwards.

It is for people who change the panels or write their own. If you only use them, you do not need it.

## How you use it

When Herdr says that there is a new version, and before you accept it:

```sh
my-version --pending
```

It shows the notes of that version, by system. After you install it:

```sh
my-version
```

It says what changed, writes Herdr's reference again in `reference/`, and checks every panel. It takes a few minutes. In short:

```sh
my-version --status
```

A session of Claude Code also tells you, when it starts, that a new version is waiting.

## An example

> Herdr says there is a new version. Look at what it brings and tell me if I should install it.

The agent reads the notes, compares them with what the panels use, and answers "install" or "wait", and why. You install it, not the agent.

## What it installs

- Command: `my-version`.
- Skill: `my-version`.

## Limits

- `my-version` changes the files of `reference/` in your copy of this project. If you do not want to keep that, `git restore reference` leaves them as they were. Do it before `my-update`, which stops if a file of the project has changes.
- It never installs Herdr.
- The part of Herdr that keeps the terminals, `hc`, has no notes. Its changes are only seen after you install it.

## Turn it on and off

```sh
python3 scripts/preferences.py set module.versions on
./scripts/link.sh
```

With `off` it goes away.
