# Make it yours

Commands run in the folder of the project, `~/agents-at-work`. On native Windows some are written in another way: see [this table](install-windows.md#when-another-guide-says-it-for-linux).

## Modules

A new installation has `core`, `guards`, `parallel` and `tests`. The rest are off, and nothing turns on by itself. What each one is for is in [the list of modules](index.md#the-modules).

See how they are:

```sh
python3 scripts/preferences.py modules
```

Turn one on or off, and run the installer:

```sh
python3 scripts/preferences.py set module.versions on
./scripts/link.sh
```

The names are `guards`, `parallel`, `tests`, `machines`, `accounts`, `codex` and `versions`. Three are special:

- `core` cannot be turned off.
- `guards`: the installer asks for a code when you turn it off: see [guards](modules/guards.md#turn-it-off-and-on).
- `feedback` is turned on with `fric --mode`: see [feedback](modules/feedback.md#set-it-up).

The list shows what you chose. What is installed only changes when you run the installer.

To turn something off, write `off`. If you only delete your choice with `unset`, what is installed stays.

## The language the agents answer in

What the agents read is in English, and they answer in the language you write to them. To fix one, add a line like this to `~/.claude/CLAUDE.md`, outside our block:

```
Always reply to the user in Spanish.
```

If you use Codex, put it in `~/.codex/AGENTS.md` too. The panels and the messages of the commands are only in English.

## Your own rules for the agents

The same file, `~/.claude/CLAUDE.md`, is the place for them. The installer only writes between its two marks, and leaves the rest as it is. It does the same in `~/.claude/settings.json`: your permissions, hooks and other settings stay.

## Accounts

With two Claude Code accounts, see [accounts](modules/accounts.md). With one there is nothing to do.

## Shortcuts

Besides those of [the panels](modules/core.md#how-you-use-it), these are the most useful ones. They are Herdr's own:

| Shortcut | What it does |
|---|---|
| `Ctrl+Shift+P` | everything, by name |
| `Ctrl+,` | settings |
| `Ctrl+Shift+T` | new tab |
| `Ctrl+Shift+N` | new space |
| `Ctrl+Shift+O` | split the pane to the right |
| `Ctrl+Shift+E` | split the pane down |
| `Ctrl+Shift+W` | close the tab |
| `Ctrl+Shift+X` | close the pane |
| `Ctrl+Shift+Z` | make the pane fill the tab, and back |
| `Ctrl+Shift+F` | search in the terminal |
| `Ctrl+Shift+L` | next layout |
| `F2` | name the tab |
| `Shift+F2` | name the space |

`Ctrl+?` shows them all.

The file of the shortcuts is a link to the one of this project. To have your own, change the link for a copy:

```sh
cp --remove-destination herdr/config/keys.json ~/.config/herdr-app/keys.json
```

Edit that copy. The installer will say that it leaves it alone, and new shortcuts of ours will not reach it. To go back to ours, delete it and run `./scripts/link.sh`.

## Settings

The size of the text, the sounds and the appearance are in Herdr's settings, `Ctrl+,`. They are kept in `~/.config/herdr-app/settings.json`, which is yours: the installer writes it once and does not touch it again.

## Layout

A layout says which panels there are and where. Ours is called `my`. You can drag the borders and hide panels, and Herdr remembers it.

To change more than that, make a copy and edit it. That way an update does not touch your work:

```sh
herdr-app do layout.clone --name my --as mine
```

The copy is `~/.config/herdr-app/layouts/mine.json`. How a layout is written is in `reference/herdr-app/AGENTS.md`, under "Layouts". That file is Herdr's own guide, and it is written for agents: ask Claude Code for the change and tell it to read it.

## Panels of your own

A panel is a *mod*: a folder with a JavaScript file. It is not a web page: there is no HTML nor CSS. The smallest one has two files in `~/.config/herdr-app/mods/hello/`.

`mod.json`:

```json
{ "title": "Hello", "place": "none" }
```

`main.js`:

```js
import { View, div } from "gpui-kit";
import { theme } from "herdr";

export default class Hello extends View {
  render() {
    return div().p(10).text_color(theme().foreground).child("Hello");
  }
}
```

Check it, and open it in a tab:

```sh
herdr-app check ~/.config/herdr-app/mods/hello
herdr-app do tab.new --mod hello
```

The installer and the uninstaller leave your own mods alone. To change one of ours, make a copy with another name first:

```sh
herdr-app do mod.clone --name my-watch --as my-own-watch
```

Then change the name in your copy of the layout.

If you want to work inside this repository instead, read `CLAUDE.md`. After you edit a mod there, run `./scripts/reload.sh`: Herdr does not notice those changes by itself.
