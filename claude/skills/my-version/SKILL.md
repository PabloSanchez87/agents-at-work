---
name: my-version
description: >-
  Use when herdr has a new version - the start-up context says herdr-app X is available and not installed,
  or that herdr-app or hc changed; the user sees herdr's "ready, restart" notice, or asks whether to install
  or what a herdr release brings. Reviews it before installing on every machine (app and core apart), gives
  the user a verdict per platform, and adapts the repo after installing.
---

# A new herdr version

herdr ships almost daily, as we do. A version is reviewed **before** the user restarts into it, on **every** machine they use, and the repo is adapted **after**. Commands and `hc send` lines in English.

## Two products, two rhythms
- **herdr-app** (the window): its notes reach `<app folder>/update-notes-cache.md` **before** installing (the start-up line says *available, not installed*). `my-version --pending` reads them.
- **herdr-core** (`hc`): no notes and no "is there a new one" query. The app updates it (`app.update_core`, Settings › Updates) or `hc update`. Its changes only show **after**, in `reference/herdr-core/` (`my-version`). Linked machines (`hc machine ls`) should run the same core: `my-version --pending` warns when they differ.

## Before installing
1. On this machine: `my-version --pending`. It prints the pending app notes by platform (`only windows` notes concern a computer on WSL too: it runs the Windows app in WSL mode; Linux ones only the `my-try` windows), the contributions of ours they name (the repo's table of contributions, which `scripts/contributions.sh` reads) and the cores of every machine.
2. **Each linked machine** (only a main session rings it): `hc send <machine>/<t> "<your label>: herdr-app X is pending. Please run my-version --pending on your side and review it for your platform (do not install yet); answer with one hc send line: verdict install|wait + risks."`. Not connected: review alone and say so.
3. Read the notes against what we use: our mods (`herdr/mods/my-*`, the `my` layout), `herdr/config/keys.json`, `scripts/link.sh`/`scripts/link.ps1`, the known limits in `docs/guide/install-windows.md`, the workarounds in the last column of the table of contributions. `./scripts/contributions.sh` for the state of our contributions on GitHub (a note may fix one without naming it).
4. **Verdict to the user**: one table per platform (WSL mode; native Windows) with app and core apart: what it brings, what touches us, contributions answered, risks; then **install** or **wait** (and why). The user installs; never `app.update`, `hc update` or a restart yourself (red in the herdr skill).
5. Install notes for the user: on **native Windows** the updater may refuse to swap files while herdr terminals run ("close Herdr's terminals or restart"); restarting the app keeps the terminals (hc), restarting the core is `hc update`'s job. Settings › Updates should be **Notify only** on every machine (since 0.1.21), so nothing installs before this review: if the app's `settings.json` (in the app folder `my-version --pending` reads) has no `"updates"` key, remind the user once. Read it only; never write it.

## After installing
1. Each machine: `my-version` (to see what changed) in a worktree off `origin/main`: create it first (`git worktree add --no-track -b herdr-reference-<X> <path> origin/main`) and run `./scripts/new-version.sh` **inside it**; the `my-version` on the PATH is the linked checkout's and would rewrite that checkout's `reference/`. It refreshes `reference/`, says which app API files (`herdr.d.ts`, `gpui-kit.d.ts`, `commands.txt`, `AGENTS.md`) and which core ones (schema, help, skill) changed, runs the checks (`check.sh`, reload and self-test where `flock` exists, the `hc get` fields Services needs), lists the contributions and whether herdr changed the mods we copied.
2. **reference/**: the first machine to finish opens the PR (`herdr reference: app X, hc Y`) from that worktree; any other runs `my-version`, compares its `git diff reference/` with the PR and comments (a difference between platforms is a finding, not noise). All approve the same head; merge as usual.
3. **Adapt**: a changed API our code uses → an issue; a contribution closed or a workaround no longer needed → an issue to remove it and update the table of contributions; a new herdr feature that replaces one of ours → mention it to the user. A line in the repo's record of decisions when something changed.
4. **Claude Code changed too** (`claude --version`)? Its release notes: a new tool that runs commands (as PowerShell was) is read by no hook of ours until `claude/settings.my-herdr.json` has it in a matcher or in `deny`: open an issue.
