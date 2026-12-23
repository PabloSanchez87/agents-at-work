# feedback: notes of what gets in your way

## What it gives

While you work, something fails or is slow, and you do not want to stop. You write one line and go on. The agents write theirs too. Some days later you look at them together, and decide what to repair.

Nothing is sent to us or to anybody. The notes stay on your computer, unless you give them a repository of your own.

## Set it up

First choose where the notes go. This is a folder on your computer:

```sh
fric --mode local
fric --machine laptop
./scripts/link.sh
```

`laptop` is the name of this computer in your notes. Choose the one you like.

To have the notes of several computers together, use a private repository of your own. Clone it, make a first commit and push it. Then give its folder and its address:

```sh
fric --mode repo ~/my-notes <address of the repository>
```

It asks before it pushes: `fric --review` shows what is waiting, and it only works when you type it in a terminal.

## How you use it

```sh
fric "The tests of the API are slow"
fric -t missing "A way to copy the name of the branch"
fric -t good "The panel of changes"
```

The types are `missing`, `annoying`, `slow`, `unneeded`, `good` and `note`. In Herdr's window, `Ctrl+Shift+J` does the same.

After some days:

```sh
my-retro
```

It shows what is new since the last time. Better still, ask an agent:

> Do a retro.

It groups the notes by cause and proposes at most three improvements. You decide. `my-retro mark` says that you have seen them, and it starts to count again.

## An example

You write "the panel of files forgets the folder" three times in a week. In the review, the three notes appear together under one cause, and that is what you repair first.

## What it installs

- Command: `my-retro`. `fric` is always there, and this module turns it on.
- Skill: `retro`.
- A hook that counts how many times Claude Code's auto mode said no.
- Some lines in the block of `~/.claude/CLAUDE.md` that ask the agents to write their notes.

## Limits

- `fric` hides folders, web addresses and e-mail addresses in the notes, but it does not know what is secret. Do not write passwords or names of clients.
- The review needs some notes to be useful. With two or three, read them yourself.

## Turn it off

```sh
fric --mode off
./scripts/link.sh
```

Your notes stay where they are.
