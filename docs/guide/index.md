# The guide

This project adds side panels, guards against common mistakes, commands to run several agents at once, and rules that Claude Code reads. It is for the [Herdr desktop app](https://herdr.dev) (`herdr-app` and `hc`), not for Herdr TUI, which is a separate product.

> **On native Windows you need [Git for Windows](https://git-scm.com).** Without it the hooks do not run: no guards, and Claude Code does not know about Herdr. Install it before anything else.

Read it in this order:

1. Install it.
   - [Linux and WSL](install-linux.md).
   - [Native Windows](install-windows.md).
   - [Quick start in Spanish](quick-start.es.md): the same in one page.
2. [What you get and how to use it](modules/core.md): the panels, the shortcuts and the session names.
3. [The guards](modules/guards.md): start with what they do not stop.
4. [Several agents at once](modules/parallel.md).
5. [Make it yours](customise.md): modules, language, shortcuts, layout and your own panels.

Only if you need it:

- [Two computers](two-computers.md): agents on one computer that talk to those on the other.
- [A server without a screen](server.md): agents that keep working when you close your laptop.

To know why it is made this way: [How I work with several agents](how-we-work.md), with what went wrong too.

## The modules

Everything comes in modules. A new installation has the first four on. The others stay off until you turn them on.

| Module | Default | What it is for |
|---|---|---|
| [`core`](modules/core.md) | on, always | the panels, the shortcuts and what Claude Code needs to know about Herdr |
| [`guards`](modules/guards.md) | on | asks you or stops an agent before some dangerous steps |
| [`parallel`](modules/parallel.md) | on | several agents at once, each with its own task |
| [`tests`](modules/tests.md) | on | rules for writing good tests, in any repository |
| [`machines`](modules/machines.md) | off | two linked computers: agents on one can write to those on the other |
| [`accounts`](modules/accounts.md) | off | two Claude Code accounts on one computer, kept apart |
| [`codex`](modules/codex.md) | off | Codex as a read-only reviewer, in its own sandbox |
| [`versions`](modules/versions.md) | off | what a new version of Herdr changes |
| [`feedback`](modules/feedback.md) | off | notes of what gets in your way, and a review of them |

## Names you will see

The project is called `agents-at-work`. Its commands start with `my-`, and its folders and messages say `my-herdr`, its working name.

- **Space, tab, pane**: how Herdr arranges the terminals. A space is usually one project.
- **Mod**: a piece of Herdr's window, such as a panel, written in JavaScript.
- **Hook**: a small program that Claude Code runs by itself at certain moments, for example before each command.
- **Skill**: a text with instructions that Claude Code reads when a task needs it.
