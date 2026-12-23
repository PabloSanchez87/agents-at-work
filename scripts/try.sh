#!/bin/sh
# my-try: a herdr test window for the mods of a git worktree.
# The user's window loads the mods linked by scripts/link.sh, i.e. the main checkout: an agent working in a
# worktree that reloads it tests main's code, not its own. my-try opens a second window (the Linux app) whose
# app folder (HERDR_APP_HOME) is ~/.cache/my-herdr/try/<name>/ (<name> = worktree folder name + "-" + a checksum
# of its path, so same-named worktrees of other repos never share one), with links to the worktree's mods,
# layouts and themes, copies of herdr/config/*.json (herdr writes to them), its log (herdr-app.log) and the
# worktree's path (file "worktree"). Both windows show the same hc terminals; the user's window is never touched.
# From inside that worktree, scripts/reload.sh, scripts/selftest.sh and `herdr-window shot|check` use its test
# window by themselves; reload.sh and selftest.sh refuse in a worktree whose test window is not running.
# Everything else (do, status, panes, tabs, hooks) keeps talking to the user's window.
#
#   my-try open [--isolated] [<worktree>]
#                                     create the app folder, open the window, switch it to layout "my". With
#                                     --isolated the window runs on its own herdr core (HC_SESSION my-try-<name>,
#                                     state in the app folder), as an X11 window (WAYLAND_DISPLAY unset): it shows
#                                     none of the user's terminals, and hover, click and scroll can drive it.
#   my-try close [<worktree>] | --all  close the window (its terminal) and remove the app folder
#   my-try status                     one line per test window: name, state, worktree
#   my-try home                       its app folder, if the current folder is in a worktree whose test window
#                                     is running (exit 0); exit 1 (reason on stderr) if it is not; exit 3 outside
#                                     a linked worktree. Used by reload.sh, selftest.sh and herdr-window.
#   my-try do <command> [args]        herdr-app do <command> [args] in that test window (open a panel, resize...)
#   my-try show                       herdr-app status of that test window (layout, focus, errors)
#   my-try agent <state> [--kind K] [--msg M]
#                                     a fake agent for testing agent panels: a tab "my-try agent" in that test window
#                                     whose program reports <state> (working, idle, done, blocked, error) through
#                                     OSC 7501 (app=my-try-fake; --kind permission|question|auth with blocked);
#                                     again to change its state; "my-try agent clear" ends it (my-try close too).
#                                     It is a child of the caller, so neither window rings for it, but the user's
#                                     window shows it too (in the same space). Not in an --isolated window.
#   my-try hover <x> <y> [<seconds>]  fake pointer input (XTest) in the --isolated test window, window pixels
#   my-try click <x> <y> [right]      (as in its shot): hover stays there <seconds> (2) and ends (the hover goes
#   my-try scroll <x> <y> [<n>]       with it: shoot meanwhile); scroll turns the wheel n notches (3), down if
#                                     n > 0, up if < 0. Pointer only, never keys; before each button it checks the
#                                     test window is the one under the pointer (exit 3 otherwise). Needs python-xlib:
#                                     a venv in ~/.cache/my-herdr/try-input-venv, made on first use. Linux/WSL only.
# Without <worktree>, the worktree of the current folder. The window is a child terminal of the caller
# (name try-<name>, label my.owner): it closes with it. Linux app only (WSLg on Windows).
set -eu
ROOT=${MY_TRY_ROOT:-"$HOME/.cache/my-herdr/try"}   # MY_TRY_ROOT: tests only
die() { echo "my-try: $*" >&2; exit 2; }

# The top folder of the linked worktree $1 (or of the current folder); fails on a main checkout.
worktree_of() {
  top=$(git -C "${1:-.}" rev-parse --show-toplevel 2>/dev/null) || die "${1:-.} is not inside a git checkout"
  gd=$(cd "$top" && cd "$(git rev-parse --git-dir)" && pwd -P)
  cd_=$(cd "$top" && cd "$(git rev-parse --git-common-dir)" && pwd -P)
  [ "$gd" != "$cd_" ] || die "$top is the main checkout, not a worktree: its mods are the ones the user's window loads"
  printf '%s' "$(cd "$top" && pwd -P)"
}

# The test window's name for worktree path $1: its folder name (lower case, only a-z 0-9 - _ ., at most 17
# characters) + "-" + cksum of the path. hc names allow 32 characters and "try-" takes 4, cksum up to 10.
name_of() {
  # shellcheck disable=SC2018,SC2019  # ASCII only: tr -c below replaces everything else
  base=$(basename "$1" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9_.\n-' '-' | cut -c1-17 | sed 's/[-_.]*$//')
  printf '%s-%s' "${base:-w}" "$(printf '%s' "$1" | cksum | cut -d' ' -f1)"
}

# The herdr core of an --isolated window of app folder $1 (named after it).
session_of() { printf 'my-try-%s' "$(basename "$1")"; }

# The id of the core that hc answers with (env as given: HC_SESSION, XDG_STATE_HOME), or nothing.
core_id() { hc server status --json 2>/dev/null | tr -d ' \n\r' | sed -n 's/.*"core":{"id":"\([A-Za-z0-9_-]*\)".*/\1/p'; }

# Exit 0 if app folder $1 was made for worktree $2 (its file "worktree").
same_worktree() { [ "$(cat "$1/worktree" 2>/dev/null)" = "$2" ]; }

# Hover, click and scroll: X11 and /proc, Linux/WSL only.
linux_only() {
  case "$(uname -s)" in Linux) ;; *) die "$1 works only on Linux/WSL (it drives an X11 window)" ;; esac
}

# Exit 0 if the window of app folder $1 answers.
running() { HERDR_APP_HOME="$1" herdr-app status >/dev/null 2>&1; }

# Links the worktree's mods, layouts and themes into app folder $2 (again: mods added since then too).
relink() { # $1 = worktree, $2 = app folder
  mkdir -p "$2/mods" "$2/layouts" "$2/themes"
  for kind in mods layouts themes; do
    for e in "$2/$kind"/*; do if [ -L "$e" ]; then rm "$e"; fi; done
  done
  for m in "$1"/herdr/mods/*/; do if [ -d "$m" ]; then ln -s "${m%/}" "$2/mods/$(basename "$m")"; fi; done
  for l in "$1"/herdr/layouts/*.json; do if [ -e "$l" ]; then ln -s "$l" "$2/layouts/"; fi; done
  for t in "$1"/herdr/themes/*.json; do if [ -e "$t" ]; then ln -s "$t" "$2/themes/"; fi; done
}


open_window() { # $1 = worktree or "", $2 = 1 for --isolated
  iso=${2:-}
  [ -z "$iso" ] || linux_only "open --isolated"
  wt=$(worktree_of "${1:-}")
  name=$(name_of "$wt")
  home="$ROOT/$name"
  command -v herdr-app >/dev/null 2>&1 || die "the Linux herdr-app is not installed (the test window needs it)"
  [ -d "$wt/herdr/mods" ] || die "$wt has no herdr/mods: is it a my-herdr worktree?"
  relink "$wt" "$home"
  printf '%s\n' "$wt" > "$home/worktree"
  if running "$home"; then
    if [ -n "$iso" ] && [ ! -f "$home/isolated" ]; then
      die "a test window that shares the user's terminals is already open: my-try close, then my-try open --isolated"
    fi
    echo "my-try: already open: try-$name ($home); links refreshed, run scripts/reload.sh"; exit 0
  fi
  if [ -n "$iso" ]; then mkdir -p "$home/state"; : > "$home/isolated"; else rm -f "$home/isolated"; fi
  for c in "$wt"/herdr/config/*.json; do if [ -e "$c" ]; then cp "$c" "$home/"; fi; done
  # The welcome and what's-new frames and update notes already seen by the user: not shown again there.
  for f in seen.json update-notes.json; do
    if [ -f "$HOME/.config/herdr-app/$f" ]; then cp "$HOME/.config/herdr-app/$f" "$home/"; fi
  done
  # The welcome frame is marked as done (shared key frame.welcomed); the folder is new on each open.
  if [ ! -f "$home/shared.json" ]; then printf '{"frame.welcomed": "finished"}\n' > "$home/shared.json"; fi
  hc rm "try-$name" >/dev/null 2>&1 || true   # a finished one with the same name
  if [ -n "$iso" ]; then   # its own core and state, X11 on the caller's display (WSLg: :0)
    set -- env -u WAYLAND_DISPLAY DISPLAY="${DISPLAY:-:0}" HC_SESSION="$(session_of "$home")" XDG_STATE_HOME="$home/state" \
      HERDR_APP_NO_SOUND=1 HERDR_APP_HOME="$home"
  else
    set -- env HERDR_APP_HOME="$home"
  fi
  # shellcheck disable=SC2016  # expanded by the inner sh
  t=$(hc run --bg --no-notify --name "try-$name" --cwd "$wt" -- "$@" sh -c 'exec herdr-app >>"$HERDR_APP_HOME/herdr-app.log" 2>&1' \
      | sed -n 's/.*"address": *"\([^"]*\)".*/\1/p')
  [ -n "$t" ] || die "could not start the window (hc run failed)"
  # shellcheck disable=SC2015  # intended: never fails
  [ -n "${HC_TERMINAL_ID:-}" ] && hc label "$t" "my.owner=$HC_TERMINAL_ID" >/dev/null 2>&1 || true
  n=0
  until HERDR_APP_HOME="$home" herdr-app status >/dev/null 2>&1; do
    n=$((n + 1)); [ "$n" -le 40 ] || die "the window did not answer in 20 s (hc read try-$name)"
    sleep 0.5
  done
  HERDR_APP_HOME="$home" herdr-app "do" layout.switch --name my >/dev/null 2>&1 \
    || echo "my-try: warning: could not switch the test window to layout \"my\"" >&2
  # Its core's id: close stops that core only if the session still answers with this same id.
  if [ -n "$iso" ]; then
    HC_SESSION=$(session_of "$home") XDG_STATE_HOME="$home/state" core_id > "$home/core" || :
    [ -s "$home/core" ] || echo "my-try: warning: could not read the test window's core id: close will not stop it" >&2
  fi
  if [ -n "$iso" ]; then echo "my-try: open (isolated: its own core, none of your terminals): try-$name ($t), app folder $home"
  else echo "my-try: open: try-$name ($t), app folder $home"; fi
  echo "  From $wt, scripts/reload.sh, scripts/selftest.sh and herdr-window shot|check use it. Close: my-try close"
}

# Stops the core of the --isolated window of app folder $1, only if its session answers with the id recorded at
# open and that id is not the one of the user's core (a reused session name, or an hc that let the terminal's
# socket win over HC_SESSION, must never stop another core).
stop_core() {
  s=$(session_of "$1")
  want=$(cat "$1/core" 2>/dev/null) || want=
  got=$(HC_SESSION=$s XDG_STATE_HOME="$1/state" core_id) || got=
  user=$(core_id) || user=
  if [ -z "$want" ] || [ "$got" != "$want" ] || [ "$got" = "$user" ]; then
    echo "my-try: warning: session $s does not answer with the test window's core (${got:-none}): not stopped" >&2
    return 0
  fi
  HC_SESSION=$s XDG_STATE_HOME="$1/state" hc server stop >/dev/null 2>&1 || true
}

close_one() { # $1 = name
  case "$1" in ""|.|..|*/*) die "bad name: $1" ;; esac
  agent_end "$ROOT/$1"
  hc kill "try-$1" >/dev/null 2>&1 || true
  # The app writes its state while quitting: remove the folder once the window no longer answers (up to 5 s).
  n=0; while running "$ROOT/$1" && [ "$n" -lt 10 ]; do sleep 0.5; n=$((n + 1)); done; sleep 0.5
  hc rm "try-$1" >/dev/null 2>&1 || true
  # An --isolated window's own core: only that one (named after the folder), never the user's.
  if [ -f "$ROOT/$1/isolated" ]; then stop_core "$ROOT/$1"; fi
  if [ -d "$ROOT/$1" ]; then rm -rf -- "${ROOT:?}/$1"; fi
  echo "my-try: closed: try-$1"
}

# The running test window's app folder for the current folder's worktree (as `home`), or exit like it.
current_home() {
  top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 3
  gd=$(cd "$top" && cd "$(git rev-parse --git-dir)" && pwd -P)
  cd_=$(cd "$top" && cd "$(git rev-parse --git-common-dir)" && pwd -P)
  [ "$gd" != "$cd_" ] || exit 3
  wt=$(cd "$top" && pwd -P); home="$ROOT/$(name_of "$wt")"
  if running "$home"; then printf '%s\n' "$home"; return 0; fi
  echo "This is a worktree: the user's window runs main's mods, not these, and its test window is not running. Open it: my-try open" >&2
  exit 1
}

# current_home for do, show and agent: also says why outside a linked worktree.
need_home() {
  rc=0; h=$(current_home) || rc=$?
  if [ "$rc" -eq 3 ]; then echo "my-try: run it inside a linked worktree (its test window)" >&2; fi
  [ "$rc" -eq 0 ] || exit "$rc"
  printf '%s\n' "$h"
}

# The fake agent's program: prints each line read from FIFO $1 as an OSC 7501 report.
# shellcheck disable=SC2016  # expanded by the fake agent's sh
AGENT_LOOP='echo "my-try fake agent (my-try agent <state>; my-try agent clear ends it)"
while [ -p "$1" ]; do while IFS= read -r l; do printf "\033]7501;%s\033\134" "$l"; echo "reported: $l"; done < "$1"; done'

# The fake agent's terminal (file "agent" in app folder $1: its address, then the herdr.tab label it was started
# with), printed only while hc still has that address with that label and its program still reports app
# my-try-fake: a stale address may name another terminal by now, and herdr can restore a lost terminal as a
# shell at the same address with the same labels. With $2 = live, only if it is live too.
agent_mine() {
  [ -f "$1/agent" ] || return 1
  { IFS= read -r t || :; IFS= read -r tb || :; } < "$1/agent"
  [ -n "$t" ] && [ -n "$tb" ] || return 1
  case "$t$tb" in *[!A-Za-z0-9_./-]*) return 1 ;; esac
  j=$(hc get "$t" --json 2>/dev/null) || return 1
  printf '%s\n' "$j" | grep -q "\"herdr.tab\": *\"$tb\"" || return 1
  printf '%s\n' "$j" | grep -q '"app": *"my-try-fake"' || return 1
  if [ "${2:-}" = live ]; then printf '%s\n' "$j" | grep -q '"state": *"live"' || return 1; fi
  printf '%s' "$t"
}
agent_terminal() { agent_mine "$1" live; }

agent_end() { # $1 = app folder
  if t=$(agent_mine "$1"); then
    hc kill "$t" >/dev/null 2>&1 || true; hc rm "$t" >/dev/null 2>&1 || true
  fi
  rm -f "$1/agent" "$1/agent.fifo"
}

fake_agent() {
  state=${1:-}; if [ $# -gt 0 ]; then shift; fi   # dash exits on a shift past $#, even with ||
  kind=; msg=
  while [ $# -gt 0 ]; do
    case "$1" in
      --kind) [ $# -ge 2 ] || die "--kind needs a value"; kind=$2; shift 2 ;;
      --kind=*) kind=${1#--kind=}; shift ;;
      --msg) [ $# -ge 2 ] || die "--msg needs a value"; msg=$2; shift 2 ;;
      --msg=*) msg=${1#--msg=}; shift ;;
      *) die "agent: unknown argument: $1" ;;
    esac
  done
  case "$state" in
    working|idle|done|blocked|error|clear) ;;
    *) die "agent: the state is one of working, idle, done, blocked, error, clear" ;;
  esac
  case "$kind" in ""|permission|question|auth) ;; *) die "agent: --kind is permission, question or auth" ;; esac
  home=$(need_home)
  [ ! -f "$home/isolated" ] || die "agent: not in an --isolated test window (it has its own core)"
  if [ "$state" = clear ]; then agent_end "$home"; echo "my-try: fake agent ended"; return 0; fi
  report="state=$state:app=my-try-fake"
  if [ "$state" = blocked ] && [ -n "$kind" ]; then report="$report:kind=$kind"; fi
  if [ -n "$msg" ]; then report="$report:msg=$(printf '%s' "$msg" | base64 | tr -d '\n')"; fi
  if ! t=$(agent_terminal "$home"); then
    agent_end "$home"
    mkfifo "$home/agent.fifo"
    # A child of the caller (hc run) in a new tab of the test window's shown space: herdr itself rings only for
    # agents with a pane and no parent, and my-tabs' blocked-watch skips app my-try-fake, so a blocked fake stays
    # quiet in the user's window too (it still shows there: both windows show every labelled terminal).
    sp=$(HERDR_APP_HOME="$home" herdr-app status | sed -n 's/.*"space": *"\([^"]*\)".*/\1/p')
    [ -n "$sp" ] || die "agent: the test window shows no space"
    tb=tb$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
    t=$(hc run --bg --no-notify --label "herdr.space=$sp" --label "herdr.tab=$tb" -- sh -c "$AGENT_LOOP" sh "$home/agent.fifo" \
      | sed -n 's/.*"address": *"\([^"]*\)".*/\1/p')
    [ -n "$t" ] || die "agent: could not start the fake agent (hc run failed)"
    printf '%s\n%s\n' "$t" "$tb" > "$home/agent"
    # shellcheck disable=SC2015  # intended: never fails
    [ -n "${HC_TERMINAL_ID:-}" ] && hc label "$t" "my.owner=$HC_TERMINAL_ID" >/dev/null 2>&1 || true
    n=0   # the window adopts the new tab within a moment
    until HERDR_APP_HOME="$home" herdr-app "do" tab.rename --id "$tb" --name "my-try agent" >/dev/null 2>&1; do
      n=$((n + 1)); [ "$n" -le 20 ] || { echo "my-try: warning: the test window did not show the fake agent's tab" >&2; break; }
      sleep 0.25
    done
  fi
  # Blocks until the program reads it: bounded, in case its tab was closed meanwhile. Never into a plain file or
  # through a symbolic link (a check, not an O_NOFOLLOW open: the folder is our own, written by this same user).
  if [ ! -p "$home/agent.fifo" ] || [ -L "$home/agent.fifo" ]; then
    die "agent: $home/agent.fifo is not the fake agent's FIFO (my-try agent clear)"
  fi
  # shellcheck disable=SC2016  # expanded by the inner sh
  timeout 10 sh -c 'printf "%s\n" "$1" > "$2"' sh "$report" "$home/agent.fifo" \
    || die "agent: the fake agent ($t) did not take the state"
  echo "my-try: fake agent $t: $state"
}

# hover, click, scroll: the helper in the venv, on the --isolated test window of this worktree only.
pointer() {
  linux_only "$1"
  home=$(need_home)
  [ -f "$home/isolated" ] || die "$1 drives only an isolated test window (my-try close, then my-try open --isolated)"
  same_worktree "$home" "$(worktree_of)" || die "$1: the test window $home was not made for this worktree"
  venv=$HOME/.cache/my-herdr/try-input-venv
  if [ ! -x "$venv/bin/python" ]; then
    echo "my-try: first use: python-xlib in $venv" >&2
    # Built beside it and renamed into place: a concurrent first use never sees a half-built venv or removes another's.
    mkdir -p "$(dirname "$venv")"
    tmp=$(mktemp -d "$venv.new.XXXXXX") || die "could not create a folder beside $venv"
    # Pinned by hash (and its one dependency, six): a swapped package on PyPI fails the install.
    { python3 -m venv "$tmp" && "$tmp/bin/python" -m pip install -q --require-hashes -r /dev/stdin <<'EOF'
python-xlib==0.33 --hash=sha256:c3534038d42e0df2f1392a1b30a15a4ff5fdc2b86cfa94f072bf11b10a164398 --hash=sha256:55af7906a2c75ce6cb280a584776080602444f75815a7aff4d287bb2d7018b32
six==1.17.0 --hash=sha256:4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274 --hash=sha256:ff70335d468e7eb6ec65b95b99d3a2836546063f63acc5171de367e834932a81
EOF
    } >&2 || { rm -rf -- "$tmp"; die "could not install python-xlib in $venv"; }
    mv -T -- "$tmp" "$venv" 2>/dev/null || rm -rf -- "$tmp"   # another first use won: keep its venv
    [ -x "$venv/bin/python" ] || die "$venv has no bin/python: remove it and try again"
  fi
  # The real folder of this script: my-try on the PATH is a symbolic link to it (scripts/link.sh).
  here=$(dirname "$(readlink -f -- "$0" 2>/dev/null || printf '%s' "$0")")
  exec "$venv/bin/python" -I "$here/try_input.py" "$home" "$@"
}

case "${1:-}" in
  hover|click|scroll) pointer "$@" ;;
  do)
    shift; [ $# -gt 0 ] || die "do: which command? (herdr-app commands lists them)"
    home=$(need_home); HERDR_APP_HOME="$home" HERDR_WINDOW=linux exec herdr-app "do" "$@" ;;
  show) home=$(need_home); HERDR_APP_HOME="$home" HERDR_WINDOW=linux exec herdr-app status ;;
  agent) shift; fake_agent "$@" ;;
  open)
    if [ "${2:-}" = --isolated ]; then open_window "${3:-}" 1; else open_window "${2:-}"; fi ;;
  close)
    if [ "${2:-}" = --all ]; then
      [ -d "$ROOT" ] || { echo "my-try: no test windows"; exit 0; }
      for d in "$ROOT"/*/; do [ -d "$d" ] && close_one "$(basename "$d")"; done; exit 0
    fi
    if [ -n "${2:-}" ] && [ ! -d "$2" ]; then   # worktree already removed: by the path it had
      wt=$2
    else
      wt=$(worktree_of "${2:-}")
    fi
    name=$(name_of "$wt")
    if [ -d "$ROOT/$name" ]; then
      if [ -f "$ROOT/$name/isolated" ] && ! same_worktree "$ROOT/$name" "$wt"; then
        die "the test window $ROOT/$name was not made for $wt: not closed"
      fi
      close_one "$name"
    else echo "my-try: no test window for that worktree"; fi ;;
  status)
    # shellcheck disable=SC2015  # intended: the message if either test fails
    [ -d "$ROOT" ] && [ -n "$(ls -A "$ROOT" 2>/dev/null)" ] || { echo "my-try: no test windows"; exit 0; }
    for d in "$ROOT"/*/; do
      d=${d%/}
      if running "$d"; then st=open; else st=closed; fi
      wt=$(cat "$d/worktree" 2>/dev/null || echo "?")
      echo "try-$(basename "$d")	$st	$wt"
    done ;;
  home) current_home ;;
  -h|--help|"") sed -n '2,/^set -eu/p' "$0" | sed '$d; s/^# \{0,1\}//' ;;
  *) die "unknown subcommand: $1 (open, close, status, home, do, show, agent, hover, click, scroll)" ;;
esac
