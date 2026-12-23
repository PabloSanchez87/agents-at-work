#!/bin/sh
# Installs my-herdr: this repo's mods, layouts and themes in the herdr app folder, the commands in ~/.local/bin, and
# the Claude Code side (skills, permissions and hooks, the block in the global CLAUDE.md) in the current profile
# ($CLAUDE_CONFIG_DIR or ~/.claude) and, with a second Claude account configured (~/.config/my-herdr/second-profile),
# in ~/.claude and the second profile too, with its entry in herdr's + menu and, only with
# ~/.config/my-herdr/share-memory, one Claude memory of this project for both. Where Codex is installed ($CODEX_HOME or
# ~/.codex exists), its skills and the block of its AGENTS.md too.
# What it installs is in scripts/modules.tsv, by module (scripts/preferences.py set module.<name> on|off): the links
# of a module turned off go, if they point into this checkout. scripts/install.py does it: it checks the guards of every
# profile, shows the whole list of changes, asks at a terminal the first time or if something of yours is replaced, and does it
# all or nothing. What it put is written down in ~/.config/my-herdr/installed.json. It installs nothing from a linked git
# worktree, which goes away (except into a test's temporary home).
# Safe to repeat: with nothing to change it changes nothing, and it never overwrites a real folder or file (it warns
# and leaves it alone). It does not link herdr/upstream/ (third-party copies to compare with their
# origin) and it warns about broken links in the app folder. In WSL with the Windows app's
# window open, a new mod is also linked for it (scripts/link-windows-from-wsl.sh --add), except from a git
# worktree (it says so and what to run from the main checkout). Where a systemd user manager runs without
# ~/.local/bin on its PATH (a headless server whose herdr core a user unit starts), it writes
# ~/.config/environment.d/10-my-herdr-path.conf once and warns about a ~/.bashrc that cuts ssh commands short.
#
#   scripts/link.sh [--add] [--prune] [--dry-run]
#     --add      install the new names, replace the hooks (claude-settings.py), keep the old names
#     --prune    remove the old (pre-English, mi-herdr) names, only if their target is inside a mi-herdr
#                checkout or the file carries the old launcher marker; nothing else is touched
#     no flag    both, one after the other
#     --dry-run  show what would change and write nothing
# Undo with scripts/unlink.sh (my-unlink).
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
APP=${HERDR_APP_HOME:-"$HOME/.config/herdr-app"}
BIN="$HOME/.local/bin"

add=0; prune=0; dry=0
for a in "$@"; do
  case "$a" in
    --add) add=1 ;;
    --prune) prune=1 ;;
    --dry-run) dry=1 ;;
    -h|--help) sed -n '2,/^set -eu/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    *) echo "link.sh: unknown option: $a" >&2; exit 2 ;;
  esac
done
[ "$add$prune" != 00 ] || { add=1; prune=1; }
# The hooks need it too (with an older one they ask on every command instead of guarding precisely).
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null \
  || { echo "link.sh: python3 is missing or older than 3.9: nothing was changed" >&2; exit 1; }

# The links of our mods, before and after: the Windows window needs what changes (see below).
mods() {
  for m in "$APP"/mods/*; do
    [ ! -L "$m" ] || [ ! -d "$REPO/herdr/mods/$(basename "$m")" ] || printf '%s %s\n' "$(basename "$m")" "$(readlink "$m")"
  done
}
missing() { # the names of $1 that are not in $2: whole lines, or with -n only the name; each with a space before it
  printf '%s\n' "$1" | while read -r name target; do
    [ -n "$name" ] || continue
    if [ "${3:-}" = -n ]; then printf '%s\n' "$2" | grep -q "^$name " || printf ' %s' "$name"
    else printf '%s\n' "$2" | grep -qxF -e "$name $target" || printf ' %s' "$name"; fi
  done
}
before=$(mods)
set --
[ "$add" = 0 ] || set -- "$@" --add
[ "$prune" = 0 ] || set -- "$@" --prune
[ "$dry" = 0 ] || set -- "$@" --dry-run
python3 -I "$REPO/scripts/install.py" "$@" || exit 1
after=$(mods)

# Whether a systemd user manager runs without $BIN on its PATH, and the file that puts it there (see below).
ENVF="${XDG_CONFIG_HOME:-$HOME/.config}/environment.d/10-my-herdr-path.conf"
user_path_missing() {
  command -v systemctl >/dev/null 2>&1 && senv=$(systemctl --user show-environment 2>/dev/null) || return 1
  case ":$(printf '%s\n' "$senv" | sed -n 's/^PATH=//p'):" in *":$BIN:"*|*":$BIN/:"*) return 1 ;; esac
}
if [ "$add$dry" = 11 ]; then
  [ -e "$ENVF" ] || ! user_path_missing || echo "then, $ENVF is written (PATH for systemd user services)"
  [ -n "${HERDR_APP_HOME:-}" ] || [ "$(sh "$REPO/scripts/herdr-window" which 2>/dev/null)" != windows ] \
    || echo "then, the mods that are new or off change in the Windows window too (scripts/link-windows-from-wsl.sh --add)"
fi

if [ "$add$dry" = 10 ]; then
  # Tools only one profile has (user MCP servers, plugins, other skills): reported by name, never copied.
  python3 -I "$REPO/scripts/claude_account.py" diff || true

  # WSL with the Windows app's window open (herdr-window which = windows): that app reads its own folder
  # (link-windows-from-wsl.sh links it), so a new mod would be "no mod folder" there until that script runs.
  # Run it now; a failure only warns. Not with HERDR_APP_HOME set (another app folder: tests, my-try), and
  # not from a linked git worktree (its git dir differs from the common one): that script relinks the whole
  # Windows window (mods, layouts, keys.json) to the checkout it runs from, and the worktree goes away.
  new_mods=$(missing "$after" "$before")
  gone_mods=$(missing "$before" "$after" -n)
  if [ -n "$new_mods$gone_mods" ] && [ -z "${HERDR_APP_HOME:-}" ] \
     && [ "$(sh "$REPO/scripts/herdr-window" which 2>/dev/null)" = windows ]; then
    gd=$(cd "$REPO" && cd "$(git rev-parse --git-dir 2>/dev/null)" 2>/dev/null && pwd -P) || gd=""
    gcd=$(cd "$REPO" && cd "$(git rev-parse --git-common-dir 2>/dev/null)" 2>/dev/null && pwd -P) || gcd=""
    if [ -n "$gd" ] && [ "$gd" != "$gcd" ]; then
      printf '%s\n' "the Windows window was not relinked (this is a git worktree; new mods:$new_mods${gone_mods:+; off:$gone_mods}): from the main checkout run: sh '$(dirname "$gcd")/scripts/link-windows-from-wsl.sh' --add"
    else
      [ -z "$new_mods" ] || printf '%s\n' "new mods for the Windows window too:$new_mods (scripts/link-windows-from-wsl.sh --add)"
      [ -z "$gone_mods" ] || printf '%s\n' "mods for the Windows window that are off:$gone_mods (scripts/link-windows-from-wsl.sh --add)"
      sh "$REPO/scripts/link-windows-from-wsl.sh" --add \
        || printf '%s\n' "WARNING: the Windows window does not have the changes in the mods:$new_mods$gone_mods; run scripts/link-windows-from-wsl.sh --add" >&2
    fi
  elif [ -n "$gone_mods" ] && [ -z "${HERDR_APP_HOME:-}" ] && grep -qi microsoft /proc/version 2>/dev/null; then
    printf '%s\n' "mods that are off:$gone_mods. If you use herdr's Windows app too, it may still have them: run sh '$REPO/scripts/link-windows-from-wsl.sh' --add"
  fi

  # This machine's display name (session labels "<machine> <name>", my-name): the word the other machine uses
  # for this one in its hc addresses. Asked once when interactive; an existing file is never overwritten. Not with the
  # machines module off: there is no other machine to agree with.
  MN="${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/machine-name"
  if [ ! -e "$MN" ] && ! grep -q '^machines=off' "${MN%/*}/modules" 2>/dev/null; then
    if [ -t 0 ]; then
      printf 'Short name for this computer (a-z 0-9, e.g. laptop). If you link another one, it has to call this one the same: '
      read -r mn || mn=
      case "$mn" in
        ''|*[!a-z0-9]*) echo "WARNING: not a valid machine name (a-z 0-9); create it later: mkdir -p '${MN%/*}' && echo <name> > '$MN'" >&2 ;;
        *) mkdir -p "$(dirname "$MN")" && printf '%s\n' "$mn" > "$MN" && echo "wrote: $MN" ;;
      esac
    else
      echo "WARNING: no $MN: this computer has no short name for the labels of its sessions (fric's is used). Choose one (a-z 0-9, e.g. laptop; a computer linked to this one has to call it the same): mkdir -p '${MN%/*}' && echo <name> > '$MN'" >&2
    fi
  fi
  # A systemd user manager whose PATH lacks $BIN: a herdr core started by a user unit (a headless
  # server; it shows after the first reboot) gives what it launches that PATH, so hc run/exec and spawn-child
  # find no claude, hc, our commands or nvm's node. ~/.config/environment.d gets a file putting them first, for
  # every user service (written once, never overwritten; my-unlink leaves it); with nvm, ~/.nvm/current (a link
  # to the node in use, the one nvm makes with NVM_SYMLINK_CURRENT) is created if missing. And a ~/.bashrc that
  # returns for non-interactive shells before it puts $BIN on PATH is warned about: ssh <host> '<cmd>' misses it.
  if user_path_missing; then
    if [ ! -e "$ENVF" ]; then
      p=$BIN
      if [ -d "$HOME/.nvm" ]; then
        p="$p:$HOME/.nvm/current/bin"
        if [ ! -e "$HOME/.nvm/current" ] && [ ! -L "$HOME/.nvm/current" ]; then
          # shellcheck source=scripts/node_path.sh
          . "$REPO/scripts/node_path.sh"; nd=$(node_dir)
          if [ -n "$nd" ] && ln -s "${nd%/bin}" "$HOME/.nvm/current"; then echo "linked: $HOME/.nvm/current -> ${nd%/bin} (redo it when you change nvm's Node: ln -sfn <its folder> ~/.nvm/current)"
          else echo "WARNING: no $HOME/.nvm/current: user services will not find node until you link it to a Node folder of ~/.nvm/versions/node" >&2; fi
        fi
      fi
      # environment.d(5) expands $PATH to the manager's own PATH.
      # shellcheck disable=SC2016  # $PATH is for environment.d, not for this shell
      if mkdir -p "$(dirname "$ENVF")" && printf '# my-herdr scripts/link.sh: our commands, claude, hc and node for systemd user services.\nPATH=%s:$PATH\n' "$p" > "$ENVF"; then
        echo "wrote: $ENVF (PATH for systemd user services such as a herdr core unit; applies after a reboot, or systemctl --user daemon-reload and a restart of the core's unit: docs/guide/server.md)"
      else
        echo "WARNING: could not write $ENVF: a herdr core started by systemd will not find claude, hc or node (docs/guide/server.md)" >&2
      fi
    fi
    if [ -f "$HOME/.bashrc" ] && awk '
        /^[[:space:]]*#/ { next }
        /PATH=/ && index($0, ".local/bin") { exit 1 }
        /^[[:space:]]*case[[:space:]]+"?\$-"?[[:space:]]+in/ || /\$-"?[[:space:]]*!=[[:space:]]*\*i\*/ || /-z[[:space:]]+"?\$PS1"?[[:space:]]*\][[:space:]]*&&[[:space:]]*return/ { cut=1; exit 0 }
        END { exit cut ? 0 : 1 }' "$HOME/.bashrc"; then
      echo "WARNING: ~/.bashrc returns for non-interactive shells before it puts $BIN on PATH: ssh <this machine> '<cmd>' will not find claude, hc or our commands. Move that PATH export above its non-interactive check (case \$- in), and with zsh put it in ~/.zshenv (docs/guide/server.md)" >&2
    fi
  fi
  case ":$PATH:" in *":$BIN:"*|*":$BIN/:"*) ;; *) echo "WARNING: $BIN is not on your PATH: add it (e.g. in ~/.profile) or fric, spawn-child, my-issue… will not be found" >&2 ;; esac
fi

# Broken links (e.g. from a mod moved or deleted from the repo): warned about, not removed.
for d in "$APP" "$APP/mods" "$APP/layouts" "$APP/themes"; do
  for e in "$d"/*; do
    [ -L "$e" ] && [ ! -e "$e" ] && echo "WARNING: broken link $e -> $(readlink "$e") (remove it by hand)" >&2
  done
done
exit 0
