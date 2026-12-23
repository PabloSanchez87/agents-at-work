# accounts: two Claude Code accounts

## What it gives

If you have two Claude Code subscriptions, for example one from work and one of your own, you can use both on one computer without signing out, and keep them apart:

- you open each session with the account you want;
- a new agent uses your first account, unless you name the other one;
- the status line and the bar at the bottom show how much of each one is used.

With one account you do not need this module.

## Set it up

1. Make a folder for the second account, and say which one it is:

   ```sh
   mkdir -p ~/.config/my-herdr ~/.claude-personal
   echo '~/.claude-personal' > ~/.config/my-herdr/second-profile
   ```

2. Turn the module on, and give each account a name you recognise. Up to 20 lowercase letters, digits or hyphens:

   ```sh
   python3 scripts/preferences.py set module.accounts on
   python3 scripts/preferences.py set account.main work
   python3 scripts/preferences.py set account.second personal
   ./scripts/link.sh
   ```

   This puts the guards and the skills in the second account too.

3. Sign in with the second account. Start it, and type `/login` inside:

   ```sh
   my-claude second
   ```

## How you use it

- The button `+` of Herdr has a new entry, **Claude Code (personal)**. The plain **Claude Code** is still your first account.
- In a terminal, `my-claude personal` or `my-claude work`. `second` and `main` always work too.
- A new agent uses your first account. For the second one, add `--account=personal` to `spawn-child` or `my-issue`. They always say which one they use.

**Keep the work of each account in its account.** Claude Code sends what an agent reads to the account it runs with. If the code of your company must stay in the account of your company, do not turn on the next option.

If the two accounts are yours and either will do, new agents can go to the one with more room in its limits. The rules of your plans still apply to each account:

```sh
python3 scripts/preferences.py set account.pick usage
```

`main` in place of `usage` goes back.

## An example

The API is your own project, so its agent uses your own account:

```sh
spawn-child docs ~/code/api --text "Update the documentation of the API." --account=personal --dry-run
```

## What it installs

- Command: `my-claude`.
- Skill: `herdr-accounts`, if the module `parallel` is on too.
- The entry in the button `+`.

## Limits

- Two accounts, not more.
- Each account keeps its own memory of your projects: what one learns, the other does not know.
- Your own plugins, MCP servers and skills are not copied from one account to the other, because they may carry passwords. The installer tells you which ones only one of them has.
- The room of an account is known from its last session. If you have not used it for a while, it may be out of date.

## Turn it off

```sh
python3 scripts/preferences.py set module.accounts off
./scripts/link.sh
```

The second account stays in its folder with its guards, and you can still use it.

To have one account again, with nothing of ours in the second: [uninstall](../install-linux.md#uninstall), delete the file `~/.config/my-herdr/second-profile`, and install again.
