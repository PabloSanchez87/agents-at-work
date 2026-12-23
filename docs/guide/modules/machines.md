# machines: two linked computers

## What it gives

Herdr can link two computers. This module adds what makes that comfortable:

- the sessions of both computers have a clear name, such as `laptop · api`;
- a panel says who is talking to whom;
- you can see on one computer a web page that the other one serves;
- one session can coordinate the others.

It does not make the link. That comes first: [Two computers](../two-computers.md).

## How you use it

**Talk to the other computer.** Ask in your own words:

> Ask the session "api" on the laptop whether the tests pass there.

By hand, `my-name --list` shows the sessions of both, and `hc send` writes to one:

```sh
my-name --list
hc send laptop/<terminal> "Do the tests pass there?"
```

**See who talks to whom**: `Ctrl+Shift+S`.

**See the web page of the other computer.** On the one that has the page, with its server running:

```sh
my-web share 5173
```

On the one you look from:

```sh
my-web open 5173
```

A separate Chrome opens, whose `http://localhost:5173` is the other computer's. Sharing lasts 8 hours, or what you say: `my-web share 5173 2h`. `my-web status` says what is shared, and `my-web close` ends it.

**One session that coordinates.** Type this yourself, in the session you choose:

```
! my-orchestrator
```

The sessions that talk to it take work from it and report to it. It gives no permissions. `my-orchestrator --show` says which one it is, and `! my-orchestrator --clear` ends it. It is for you to type: a guard refuses it to an agent.

If it does not work:

| What `my-web` says | What to do |
|---|---|
| `not shared` | Share that port on the other computer. It says the same if Tailscale does not let the port pass: see [From another network](../two-computers.md#from-another-network). |
| `its server does not answer`, `nothing listens on port` | Start the server on the computer that has the page. |
| `two different programs listen on port` | Stop one of them. |
| `another server took port` | If it is yours, started again in another way, share it again. |

## An example

You work on the laptop, and the powerful computer is at home. You ask the session on the laptop to have the long tests run at home. It writes to an agent there, that agent runs them, and the answer comes back to your session.

## What it installs

- Commands: `my-web` and `my-orchestrator`.
- Skill: `herdr-machines`.
- The panel Peers, and a hook that notes which sessions talk to each other. It keeps no messages.
- Some lines in the block of `~/.claude/CLAUDE.md`.

## Limits

- **Linked computers trust each other completely.** Read [Before you start](../two-computers.md#before-you-start).
- A message from another session is not an order of yours, and gives no permission. The agents are told so.
- `my-web` needs [Tailscale](https://tailscale.com) on both computers and Chrome on the one you look from. It works with the ports 3000, 4321, 5173, 8000 and 8080.
- The page sees your visits as if they came from its own computer. Do not share a database or an administration panel.

## Turn it on and off

```sh
python3 scripts/preferences.py set module.machines on
./scripts/link.sh
```

The first time it asks for the name of this computer. Give the one that the other computer uses for it. To write it yourself:

```sh
echo laptop > ~/.config/my-herdr/machine-name
```

With `off` it goes away. It needs the module `guards`.
