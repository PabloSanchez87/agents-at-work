#!/bin/sh
# Spawns a herdr child agent without the stumbles of launching it by hand:
#   - rejects briefs with unfilled placeholders;
#   - replaces {{PARENT}} with the spawner's terminal ($HC_TERMINAL_ID);
#   - literal arguments (no variables split by zsh), auto mode, label my.owner;
#   - gives focus back to the spawner and, after ~20 s, checks the child is neither blocked nor dead;
#   - warns if the agent log is not running (its terminal must really run agent_log.py);
#   - checks the plan's 5-hour limit: warns at 70 %, refuses at 90 % unless --force;
#   - reuses the name of a finished child (removes it with hc rm before spawning);
#   - a Claude child whose folder is a git worktree (not the main checkout) shows as a herdr space, like
#     my-issue: it gets a tab in the space of a live terminal already working in that folder, or a new
#     space named after the child (not focused). Its space (or tab) goes away with it, so --close and
#     --clean clean it too. Without a herdr window, it runs in the background as before.
# The brief is resolved into ~/.cache/my-herdr/briefs/ (outside any repo: at work it carries company
# data) and the child gets it whole in its initial message (it reads nothing outside its folder: no dialogs);
# a brief over ~6 K characters goes in parts by hc send right after the launch instead.
# Python: ${MY_HERDR_PYTHON:-python3} (on native Windows the launcher from scripts/link.ps1 sets it).
#
# Usage:
#   spawn-child <name> <folder> <brief.md> [--model <model> | --model=<model>] [--effort=<level>] [--account=<account>] [--agent=claude|codex] [--search] [--ref=<rev>] [--durable] [--force] [--more] [--dry-run] [--no-wait]
#   spawn-child <name> <folder> --text "…" [options]   one-line brief, no file
#   spawn-child --check <name> [<name> …]   a single ~20 s wait for several spawned with --no-wait
#   spawn-child --clean                     removes (hc rm) the caller's finished children
#   spawn-child --send <name> "text"        sends one of your children a follow-up and makes sure it is
#                                                      submitted (Codex can keep hc send's text in its prompt)
#   spawn-child --close <name…> [--force]   closes (hc kill + rm) your children that finished their
#                                                      brief: an agent does not close by itself, it stays at its
#                                                      prompt. Without --force, a working one gets up to 60 s to
#                                                      end its turn; then working or blocked ones are left alone.
# --text "…": the script writes the brief to ~/.cache/my-herdr/briefs/<name>.text.md with the minimal
# template (Goal = the text · Report to the spawner) and runs the same checks.
# --more: past the cap of 4 (live children of the caller + open PRs of the folder's repo; a slot frees when its
# PR is merged; see scripts/agent_slots.py). Only when the user asked for it. Reviewers (--ref, --agent=codex)
# are exempt from the cap.
# --durable = hc run --keep --outlive-parent: outlives the parent and comes back after a restart (long
# batches, server). Not by default: a short child dies with its spawner.
# The brief uses the template of the herdr skill (Goal · Allowed files · Contract · Verification · Report)
# and writes {{PARENT}} where the child must send its report:  hc send {{PARENT}} "role: DONE — …"
# (or DONE_WITH_CONCERNS — …, or BLOCKED — …).
# --effort=<level> (low|medium|high|xhigh|max): passed to claude --effort; without it, claude's default.
# --account=<account>: the Claude Code account of the agent, by its label on this computer or by its identifier
# (main = ~/.claude, the default profile; second = the second profile, only if this machine has one:
# ~/.config/my-herdr/second-profile; labels: account.main and account.second in scripts/preferences.py). Without
# it, main; or, with account.pick=usage in the preferences, the one with more room in its limits (see
# scripts/claude_account.py). With a single account, always main. It always says which account and why.
# MY_HERDR_CLAUDE_CONFIG=<folder>: the agent starts with that Claude Code profile (CLAUDE_CONFIG_DIR;
# wins over --account). hc run does not pass the environment, so it goes in the command.
# A Claude child gets node on its PATH from nvm when the core's has none
# (scripts/node_path.sh; WSL).
# A profile other than the default must have the secrets-guard and publish-gate hooks and, on native Windows, the
# PowerShell deny rule (link.sh or link.ps1 run for it); otherwise it refuses unless --force. Before spawning, the folder is marked as trusted in the
# profile's .claude.json (no trust dialog).
# --agent=claude|codex (default claude): the program of the child. Without it, everything above.
# --agent=codex: Codex as a read-only child (review, research, consult):
#   - it never runs in <folder>: it gets a clean clone (git clone --no-local of <folder>'s commit, only
#     committed files, only that commit's history and its base branch's) in
#     ~/.cache/my-herdr/agents/<name>/, which --close and --clean remove with the child;
#   - before every launch scripts/agent_probe.py must say Codex is usable here (installed, signed in, quota,
#     and its sandbox really refusing what the profile file forbids); otherwise exit 3 with the reason;
#   - no Claude account or limit checks (--account is an error);
#   - Codex's folder dialog: only "Open restricted" is pressed for it; anything else kills the child;
#   - the child cannot use hc: it ends its answer between REPORT-BEGIN and REPORT-END, and you collect it
#     (hc read; see the herdr skill). Each time it ends a turn you get one hc send line from the terminal
#     notice-<name> (scripts/codex_notice.py, a child of the Codex child: it ends with it);
#   - follow-ups: spawn-child --send <name> "text".
# --search (only with --agent=codex): Codex's web search on (its commands still have no network).
# --ref=<rev>: the child works on <rev> as <folder> resolves it (a branch, origin/<branch>, a sha), not on
#   what <folder> has checked out. Codex: its clone is made from it. Claude: it gets a git worktree of its own
#   in ~/.cache/my-herdr/agents/<name>/, detached at that commit (so a reviewer does not see the author's
#   files change under it), which --close and --clean remove with the child. To review a PR: git fetch
#   origin <branch>, then --ref=origin/<branch>. The worktree is made with no checkout hooks or fsmonitor of
#   the repository (a reviewed commit must run nothing as you) and recorded in agents/<name>.owner (its
#   repository, commit): only that registered worktree is ever removed, through its repository. One with
#   uncommitted or untracked (not ignored) files or commits on no branch is kept with a word unless --close <name>
#   --force (which also works once its terminal is gone); one no longer registered there (moved) is always
#   kept. The child starts with --setting-sources user: the revision's own .claude settings (and hooks) are
#   not loaded. Codex clones get a record (and the same check) too. The node_modules and .venv its manifests ask
#   for, at any depth, are linked into the worktree (a junction on native Windows) from the folder's checkout, or
#   the main one if it lacks them, when git ignores them there (scripts/worktree_deps.py). The child is
#   told to use them read-only and which ones are missing; closing removes every link first, never what it points
#   to. Without --ref, in somebody else's worktree, nothing is linked: the child is told where they are.
# A dry run makes and deletes nothing in agents/ (a Codex dry run makes its clone for the probe and removes
#   only that; it refuses if agents/<name> is already there). A name is reserved with an atomic mkdir, and a
#   symbolic link or a folder without spawn-child's record is never removed.
# Exit codes: 0 spawned · 2 refused or wrong usage · 3 the agent is not available on this machine now.
set -eu
# From the PATH (~/.local/bin/spawn-child) $0 is a link: follow it to the repo.
self=$(readlink -f -- "$0" 2>/dev/null || printf '%s' "$0")
# A path as the programs of Windows (Python, git, hc) can open it, in $wpath: Git Bash gives them one with ' ; or [ in it as it
# is, /c/..., and there it goes as C:/... Any other, and everywhere else, stays the same, with no process started.
to_wpath() {
  wpath=$1
  case "$1" in *[\'\;\[]*) wpath=$(cygpath -m -- "$1" 2>/dev/null || printf '%s' "$1") ;; esac
}
DIR=$(cd "$(dirname "$self")" && pwd)
to_wpath "$DIR"; DIR=$wpath
REPO=${DIR%/*}
PY=${MY_HERDR_PYTHON:-python3}
# shellcheck disable=SC1091  # checked on its own
. "$DIR/node_path.sh"

# Reads a field (nested, with several arguments) from the JSON on stdin; empty if missing or not JSON.
# Bytes in and out: UTF-8 on every system (native Windows would use its ANSI code page and \r\n).
jget() { "$PY" -I -c 'import json,sys
try: d=json.loads(sys.stdin.buffer.read())
except Exception: d=None
for k in sys.argv[1:]: d=d.get(k) if isinstance(d,dict) else None
sys.stdout.buffer.write((("" if d is None else str(d)) + "\n").encode())' "$@"; }
# The same for the JSON in $1 (jv "$json" key...): a here-document, not a pipe, saves Git Bash two forks.
jv() { _jv=$1; shift; jget "$@" <<EOF
$_jv
EOF
}

die() { echo "spawn-child: $*" >&2; exit 2; }
# A help without the parts about modules that are not installed ([[module]]…[[/]]; scripts/modules.py, help_text). If that
# fails, everything is shown. The same line in every sh command that has such parts.
parts() { _p=$(cat); printf '%s\n' "$_p" | "${PY:-python3}" -I "$DIR/modules.py" help 2>/dev/null || printf '%s\n' "$_p" | sed 's,\[\[[a-z/]*\]\],,g'; }
# The agent asked for cannot be used on this machine right now (the caller falls back or says so).
unavailable() { echo "spawn-child: $*" >&2; exit 3; }

# git for a Codex child's clone. It runs outside any sandbox, on a repository that may not be ours: no
# fsmonitor program of the checkout and no Git LFS download.
# Also no hooks: a relative core.hooksPath could name tracked files of the commit checked out. Filters need
# a command in the repository's config (not in a commit), so only Git LFS's is switched off.
cgit() { GIT_LFS_SKIP_SMUDGE=1 git -c core.fsmonitor=false -c core.hooksPath=/dev/null -c advice.detachedHead=false "$@"; }

# The children's own folders, one per child name: clean clones of Codex children, worktrees of Claude children
# with --ref. On native Windows, under %USERPROFILE%:
# the probe is a native Python, which marks the clones untrusted there (Git Bash's $HOME may differ).
AGENTS="$HOME/.cache/my-herdr/agents"
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*) up=$(cygpath -u -- "${USERPROFILE:-}" 2>/dev/null || true)
                        [ -z "${USERPROFILE:-}" ] || [ -z "$up" ] || AGENTS="$up/.cache/my-herdr/agents" ;;
esac
to_wpath "$AGENTS"; AGENTS=$wpath
# A path as the Python of $PY reads it (a native Windows Python needs C:/…, not Git Bash's /c/…).
pypath() { if command -v cygpath >/dev/null 2>&1; then cygpath -m -- "$1"; else printf '%s\n' "$1"; fi; }
# The registration of the worktree $2 in the repository whose common git dir is $1: its folder
# $1/worktrees/<id> (empty if none). Read from the repository, not from the worktree's own .git file.
wt_entry() {
  "$PY" -I -c 'import glob,os,sys
n=lambda p: os.path.normcase(os.path.realpath(p))
want=n(sys.argv[2])
for d in sorted(glob.glob(os.path.join(glob.escape(sys.argv[1]), "worktrees", "*"))):
    try: g=open(os.path.join(d, "gitdir"), encoding="utf-8").read().strip()
    except OSError: continue
    if g and not os.path.isabs(g): g=os.path.join(d, g)
    if g and n(os.path.dirname(g))==want: sys.stdout.buffer.write((d.replace(os.sep, "/")+"\n").encode()); break' \
    "$(pypath "$1")" "$(pypath "$2")" | tr -d '\r'
}
# 0 if the checkout with git dir $1 and work tree $2 (recorded at commit $3) has work in it: uncommitted or
# untracked files (whatever its own status settings say; ignored ones such as __pycache__ do not count), HEAD
# moved to a commit on no branch, tag or remote branch, or git cannot tell.
wt_busy() {
  # A dependency link is not work; anything but that word (an error of Python too) is.
  [ "$("$PY" -I "$DIR/worktree_deps.py" work "$(pypath "$1")" "$(pypath "$2")" | tr -d '\r')" = clean ] || return 0
  h=$(cgit --git-dir="$1" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null | tr -d '\r') || return 0
  [ -n "$h" ] || return 0
  [ "$h" != "$3" ] || return 1
  s=$(cgit --git-dir="$1" rev-list -n 1 HEAD --not --branches --tags --remotes 2>/dev/null) || return 0
  [ -n "$s" ]
}
# Removes the clone or worktree of a child ($1 = its name; $2 = 1: even with work in it, --force). Only
# agents/<name> for a plain name, only with its record agents/<name>.owner (written by spawn-child once it
# made the folder: "clone" or "worktree", the repository's common git dir, the commit), never through a
# symbolic link. A worktree is removed through its repository, and only while that repository still has it
# registered at that path: --force overrides the check for work in it, never this one.
# 1 if it kept something (and says why on stderr).
remove_clone() {
  case "$1" in ""|*[!A-Za-z0-9_-]*) return 0;; esac
  p="$AGENTS/$1"; rec="$AGENTS/$1.owner"
  if [ -L "$p" ] || [ -L "$rec" ]; then echo "spawn-child: not removing $p: a symbolic link" >&2; return 1; fi
  if [ ! -f "$rec" ]; then
    [ -e "$p" ] || return 0
    echo "spawn-child: not removing $p: spawn-child has no record of it ($1.owner)" >&2; return 1
  fi
  kind=$(sed -n 1p -- "$rec" | tr -d '\r'); common=$(sed -n 2p -- "$rec" | tr -d '\r'); wsha=$(sed -n 3p -- "$rec" | tr -d '\r')
  entry=""
  [ "$kind" != worktree ] || [ ! -d "$common" ] || entry=$(wt_entry "$common" "$p")
  if [ ! -e "$p" ]; then   # already gone: only its record and its registration
    [ -z "$entry" ] || rm -rf -- "$entry"
    rm -f -- "$rec"; return 0
  fi
  busy="spawn-child: kept $p: it has uncommitted or untracked files, or commits on no branch; look at it, then: spawn-child --close $1 --force"
  case "$kind" in
    clone)
      if [ ! -d "$p/.git" ] || [ -L "$p/.git" ]; then echo "spawn-child: kept $p: it is not the clone spawn-child made" >&2; return 1; fi
      if [ "${2:-0}" != 1 ] && wt_busy "$p/.git" "$p" "$wsha"; then echo "$busy" >&2; return 1; fi
      dep_unlink "$p" || return 1
      rm -rf -- "$p" || { echo "spawn-child: could not remove the clone $p" >&2; return 1; }
      rm -f -- "$rec"; echo "removed its clone: $p" ;;
    worktree)
      if [ -z "$entry" ]; then
        echo "spawn-child: kept $p: its repository ($common) no longer has it as a worktree (moved?); look at it and remove it and $rec by hand" >&2; return 1
      fi
      if [ "${2:-0}" != 1 ]; then
        if wt_busy "$entry" "$p" "$wsha"; then echo "$busy" >&2; return 1; fi
        dep_unlink "$p" || return 1
        cgit --git-dir="$common" worktree remove -- "$p" >/dev/null 2>&1 \
          || { echo "spawn-child: kept $p: git worktree remove refused (a file in use, or a path too long?); try again: spawn-child --close $1 --force" >&2; return 1; }
      else
        dep_unlink "$p" || return 1
        cgit --git-dir="$common" worktree remove --force -- "$p" >/dev/null 2>&1 || true
        # Fallback (a lock, a file in use on Windows): the folder, then only its own registration.
        if [ -e "$p" ]; then
          rm -rf -- "$p" || { echo "spawn-child: could not remove the worktree $p" >&2; return 1; }
          rm -rf -- "$entry"
        fi
      fi
      rm -f -- "$rec"; echo "removed its worktree: $p" ;;
    *) echo "spawn-child: kept $p: its record $rec is not readable" >&2; return 1 ;;
  esac
}
# Writes the record of the folder just made for child $1 (kind, common git dir, commit): never over an
# existing file or link (noclobber).
record_clone() { ( set -C; printf '%s\n%s\n%s\n' "$2" "$3" "$4" > "$AGENTS/$1.owner" ) 2>/dev/null; }
# The first names given, and how many more: they go in the child's first message, which has a limit.
few() {
  fw=""; fi=0
  for f in "$@"; do fi=$((fi + 1)); [ $fi -gt 8 ] || fw="$fw${fw:+ }$f"; done
  [ $fi -le 8 ] || fw="$fw and $((fi - 8)) more"
  printf '%s' "$fw"
}
# Removes every link in worktree $1, at any depth and whoever made it (the child's own, only with --force: wt_busy sees them as work), before any removal, so
# neither git worktree remove nor rm -rf can meet one there. 1 if one is still there or something cannot be
# inspected: then nothing else is removed. scripts/worktree_deps.py
dep_unlink() {
  "$PY" -I "$DIR/worktree_deps.py" unlink "$(pypath "$1")" || { echo "spawn-child: kept $1" >&2; return 1; }
}

ACCT="$DIR/claude_account.py"
# A Claude Code profile ($1) is protected (claude_account.py, guarded): 0 if it is, or if the person turned the
# guards off (then it says so on stderr); 1 otherwise.
profile_guarded() { "$PY" -I "$ACCT" guarded "$1"; }
# The profile ($cfg, set by the account pick) must be protected; refuses (exit 2) unless $1=1 (--force).
check_profile() {
  [ -n "$cfg" ] || return 0
  profile_guarded "$cfg" && return 0
  [ "$1" = 1 ] || die "the Claude profile $cfg ($acct_name) is not protected by my-herdr's hooks and rules: run scripts/link.sh (scripts/link.ps1 on native Windows) in a terminal, with CLAUDE_CONFIG_DIR=$cfg, first (--force to spawn anyway)"
  echo "spawn-child: warning: the Claude profile $cfg is not protected by my-herdr's hooks and rules (--force)" >&2
}

# The account's 5-hour limit ($pct, from the pick): warns at 70 % and refuses (exit 2) at 90 % unless
# $1=1 (--force); a 7-day limit ($pct7) at 100 % refuses too. A window reset since the snapshot has no
# usage (see claude_account.py).
check_plan() {
  if [ -n "$pct7" ] && [ "$pct7" -ge 100 ]; then
    [ "$1" = 1 ] || die "the 7-day limit of the $acct_name account is at $pct7 %: not spawning (--force to spawn anyway)"
    echo "spawn-child: warning: the 7-day limit of the $acct_name account is at $pct7 % (--force)" >&2
  fi
  [ -n "$pct" ] || return 0
  if [ "$pct" -ge 90 ]; then
    [ "$1" = 1 ] || die "the 5-hour limit of the $acct_name account is at $pct %: not spawning (--force to spawn anyway)"
    echo "spawn-child: warning: the 5-hour limit of the $acct_name account is at $pct % (--force)" >&2
  elif [ "$pct" -ge 70 ]; then
    echo "spawn-child: warning: the 5-hour limit of the $acct_name account is at $pct %" >&2
  fi
}

# 0 if $1 is inside a linked git worktree (its git dir is not the common one, as in the main checkout).
in_worktree() {
  g=$(git -C "$1" rev-parse --git-dir 2>/dev/null) && c=$(git -C "$1" rev-parse --git-common-dir 2>/dev/null) || return 1
  g=$(cd "$1" && cd "$g" && pwd -P) && c=$(cd "$1" && cd "$c" && pwd -P) || return 1
  [ "$g" != "$c" ]
}

# The herdr space of a local live terminal whose folder is $1 (empty if none): a child in the same worktree
# goes into that space as one more tab instead of opening another one.
space_of_folder() {
  hc ls --json 2>/dev/null | "$PY" -I -c 'import json,os,sys
try: d=json.loads(sys.stdin.buffer.read())
except Exception: d={}
want=os.path.realpath(sys.argv[1])
for t in (d.get("terminals") or []) if isinstance(d,dict) else []:
    a=t.get("address") if isinstance(t,dict) else None
    if isinstance(a,str) and "/" not in a and t.get("state")=="live" and isinstance(t.get("cwd"),str) \
       and os.path.realpath(t["cwd"])==want: print(a)' "$1" | tr -d '\r' | while read -r a; do
    s=$(hc get "$a" 2>/dev/null | jget labels herdr.space | tr -d '\r')
    [ -z "$s" ] || { printf '%s\n' "$s"; break; }
  done
}

# Checks one child (~20 s after spawning): 0 if still working, 1 if blocked, finished or missing.
check_one() {
  info=$(hc get "$1" 2>/dev/null || echo '{}')
  state=$(jv "$info" state)
  # "blocked" only if the state (or the agent's) is blocked, not if the word shows up in another field.
  agent_state=$(jv "$info" status state)
  [ -n "$agent_state" ] || agent_state=$(jv "$info" agent state)
  if [ "$state" = blocked ] || [ "$agent_state" = blocked ]; then
    echo "✘ $1 is BLOCKED after 20 s: look at its screen (hc read $1) and ask the user." >&2
    hc read "$1" --lines 12 2>/dev/null | tail -8 | sed 's/^/  /' >&2; return 1
  fi
  if [ "$state" = finished ]; then
    echo "✘ $1 already finished after 20 s (did it fail to start?):" >&2
    hc read "$1" --lines 12 2>/dev/null | tail -8 | sed 's/^/  /' >&2; return 1
  fi
  [ -n "$state" ] || { echo "✘ $1 does not exist (hc get $1 cannot find it)." >&2; return 1; }
  echo "✔ $1 still working after 20 s."
}

# Only the caller's children (label my.owner set by this script): "address state status clone name" of
# one (status "-" if it has none; clone 1 if it was launched in its clean clone, i.e. a Codex child: that
# clone goes with it). Needs $parent.
child_info() {
  hc ls --all --json --label "my.owner=$parent" | "$PY" -I -c 'import json,os,sys
n=sys.argv[1]
try: d=json.load(sys.stdin)
except Exception: d={}
for t in (d.get("terminals") or []) if isinstance(d,dict) else []:
    if isinstance(t,dict) and (t.get("name")==n or t.get("address")==n):
        st=t.get("status"); st=st.get("state") if isinstance(st,dict) else st
        name=t.get("name") or ""; cwd=t.get("cwd")
        p=os.path.join(sys.argv[2],name); n=lambda q: os.path.normcase(os.path.realpath(q))
        own=isinstance(cwd,str) and name and not (os.path.islink(p) or getattr(os.path, "isjunction", lambda q: False)(p)) and n(cwd)==n(p)
        print(t.get("address",""), t.get("state",""), st or "-", 1 if own else 0, name); break' "$1" "$(pypath "$AGENTS")" | tr -d '\r'
}

usage() {
  names=$("$PY" -I "$ACCT" names) || names="main|second"
  parts <<EOF
usage: spawn-child <name> <folder> <brief.md>|--text "…" [options]
           a new agent that works in that folder on what the brief or the text says, and reports to you
       spawn-child --check <names…>             whether they are still well, after 20 s
       spawn-child --send <name> "text"         something more for one of yours
       spawn-child --close <names…> [--force]   ends the ones that finished
       spawn-child --clean                      takes the finished ones off the list
options: [--model=<model>] [--effort=<level>][[accounts]] [--account=$names][[/]][[codex]] [--agent=claude|codex] [--search][[/]] [--ref=<rev>]
         [--durable] [--force] [--more] [--dry-run] [--no-wait]
--dry-run shows what it would start, and starts nothing. All of it, explained: the first lines of scripts/spawn-child.sh, in the folder of my-herdr
EOF
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --send)
    [ $# -eq 3 ] || die "usage: spawn-child --send <name> \"text\""
    parent=${HC_TERMINAL_ID:-}
    [ -n "$parent" ] || die "you are not inside herdr (HC_TERMINAL_ID is missing)"
    [ -n "$(printf '%s' "$3" | tr -d ' \t\n')" ] || die "--send: the text is empty"
    info=$(child_info "$2")
    [ -n "$info" ] || die "$2 is not your child (or does not exist)"
    text=$3
    # shellcheck disable=SC2086  # word splitting intended: child_info prints space-separated fields
    set -- $info; addr=$1; state=$2
    [ "$state" = live ] || die "$addr is not live"
    turn0=$(hc get "$addr" --json 2>/dev/null | jget turn)
    out=$(hc send --json "$addr" "$text") || die "hc send failed: $out"
    # Codex can take the Enter that hc send presses as part of the paste and keep the text in its prompt:
    # if no turn has started within ~3 s, press Enter once more (once: never a loop).
    i=0
    while [ "$i" -lt 3 ]; do
      [ "$(jv "$out" started)" = True ] && { echo "sent to $addr; its turn started"; exit 0; }
      sleep 1; i=$((i + 1))
      info=$(hc get "$addr" --json 2>/dev/null || echo '{}')
      if [ "$(jv "$info" status state)" = working ] || [ "$(jv "$info" turn)" != "$turn0" ]; then
        echo "sent to $addr; its turn started"; exit 0
      fi
    done
    hc keys "$addr" enter >/dev/null 2>&1 || die "could not press Enter in $addr"
    echo "sent to $addr; Enter pressed again (the text had stayed in its prompt)"
    exit 0 ;;
  --check)
    shift; [ $# -ge 1 ] || die "usage: spawn-child --check <name> [<name> …]"
    sleep 20
    failed=0
    for n in "$@"; do check_one "$n" || failed=1; done
    exit $failed ;;
  --close)
    shift
    parent=${HC_TERMINAL_ID:-}
    [ -n "$parent" ] || die "you are not inside herdr (HC_TERMINAL_ID is missing)"
    force=0; names=""
    for a in "$@"; do [ "$a" = --force ] && force=1 || names="$names $a"; done
    [ -n "$names" ] || die "usage: spawn-child --close <name…> [--force]"
    failed=0
    for n in $names; do
      info=$(child_info "$n")
      if [ -z "$info" ]; then
        # No terminal (closed before, its folder kept): the folder spawn-child recorded under that name.
        case "$n" in *[!A-Za-z0-9_-]*) ;; *) if [ -f "$AGENTS/$n.owner" ]; then remove_clone "$n" "$force" || failed=1; continue; fi ;; esac
        echo "spawn-child: $n is not your child (or does not exist)" >&2; failed=1; continue
      fi
      # shellcheck disable=SC2086  # word splitting intended: child_info prints space-separated fields
      set -- $info; addr=$1; state=$2; st=${3:-}; own=${4:-0}; cname=${5:-}
      # A child that has just reported is usually still ending its turn: give it up to 60 s.
      if [ "$state" = live ] && [ $force -eq 0 ] && [ "$st" = working ]; then
        echo "spawn-child: $n is still working; waiting up to 60 s for it to end its turn"
        hc wait "$addr" --timeout 60 >/dev/null 2>&1
        info=$(child_info "$n")
        # shellcheck disable=SC2086  # word splitting intended (see above)
        if [ -n "$info" ]; then set -- $info; addr=$1; state=$2; st=${3:-}; own=${4:-0}; cname=${5:-}; fi
      fi
      if [ "$state" = live ] && [ $force -eq 0 ] && { [ "$st" = working ] || [ "$st" = blocked ]; }; then
        echo "spawn-child: $n is $st; not closing it (use --force if it really must stop)" >&2; failed=1; continue
      fi
      [ "$state" = live ] && hc kill "$addr" >/dev/null 2>&1 && sleep 1
      if hc rm "$addr" >/dev/null 2>&1; then echo "closed: $n ($addr)"; [ "$own" != 1 ] || remove_clone "$cname" "$force" || failed=1; else echo "spawn-child: could not close $n ($addr)" >&2; failed=1; fi
    done
    exit $failed ;;
  --clean)
    [ $# -eq 1 ] || die "usage: spawn-child --clean"
    parent=${HC_TERMINAL_ID:-}
    [ -n "$parent" ] || die "you are not inside herdr (HC_TERMINAL_ID is missing)"
    # Only finished ones with my.owner=<caller> (the ones it spawned with this script).
    # "address clone name" (clone 1 = it was launched in its clean clone: a Codex child, the clone goes too).
    finished=$(hc ls --all --json --label "my.owner=$parent" | "$PY" -I -c 'import json,os,sys
try: d=json.load(sys.stdin)
except Exception: d={}
for t in (d.get("terminals") or []) if isinstance(d,dict) else []:
    if isinstance(t,dict) and t.get("state")=="finished" and t.get("address"):
        name=t.get("name") or ""; cwd=t.get("cwd")
        p=os.path.join(sys.argv[1],name); n=lambda q: os.path.normcase(os.path.realpath(q))
        own=isinstance(cwd,str) and name and not (os.path.islink(p) or getattr(os.path, "isjunction", lambda q: False)(p)) and n(cwd)==n(p)
        print(t["address"], 1 if own else 0, name)' "$(pypath "$AGENTS")") \
      || die "hc ls failed"
    # Live ones with their brief done (agent at its prompt): they do not close by themselves, nor here
    # (you may be talking to one); just a hint to close them with --close.
    open_done=$(hc ls --json --label "my.owner=$parent" | "$PY" -I -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: d={}
for t in (d.get("terminals") or []) if isinstance(d,dict) else []:
    st=t.get("status") if isinstance(t,dict) else None; st=st.get("state") if isinstance(st,dict) else st
    if isinstance(t,dict) and t.get("state")=="live" and st in ("done","idle"): print(t.get("name") or t.get("address"))' | tr -d '\r' | tr '\n' ' ')
    [ -n "$open_done" ] && echo "still open with their brief done: $open_done→ spawn-child --close $open_done"
    [ -n "$finished" ] || { echo "no finished children of $parent"; exit 0; }
    # tr: on native Windows Python ends its lines with \r\n, and "child\r" would miss its clone.
    printf '%s\n' "$finished" | tr -d '\r' | { while read -r addr own nm; do
      if hc rm "$addr" >/dev/null 2>&1; then echo "removed: ${nm:-$addr} ($addr)"; [ "$own" != 1 ] || remove_clone "$nm" 0 || true; else echo "could not remove ${nm:-$addr} ($addr)" >&2; fi
    done; }
    exit 0 ;;
esac

[ $# -ge 3 ] || { usage >&2; exit 2; }
name=$1; folder=$2; shift 2
# The brief (a file, or --text "…") and the options go in any order.
brief=""; text=""; textonly=0
model=""; effort=""; dry=0; wait=1; durable=0; force=0; account=""; account_set=0; agent=claude; search=0; ref=""; more=0
while [ $# -gt 0 ]; do
  case "$1" in
    --text) [ $# -ge 2 ] || die "--text needs the brief's text"; text=$2; textonly=1; shift 2 ;;
    --text=*) text=${1#--text=}; textonly=1; shift ;;
    --model) [ $# -ge 2 ] || die "--model needs a value"; model=$2; shift 2 ;;
    --model=*) model=${1#--model=}; shift ;;   # a single word: survives zsh variables
    "--model "*) model=${1#--model }; shift ;; # "--model sonnet" arriving as a single argument
    --effort) [ $# -ge 2 ] || die "--effort needs a value"; effort=$2; shift 2 ;;
    --effort=*) effort=${1#--effort=}; shift ;;
    --account) [ $# -ge 2 ] || die "--account needs a value"; account=$2; account_set=1; shift 2 ;;
    --account=*) account=${1#--account=}; account_set=1; shift ;;
    --agent) [ $# -ge 2 ] || die "--agent needs a value"; agent=$2; shift 2 ;;
    --agent=*) agent=${1#--agent=}; shift ;;
    --search) search=1; shift ;;
    --ref) [ $# -ge 2 ] || die "--ref needs a value"; ref=$2; shift 2 ;;
    --ref=*) ref=${1#--ref=}; shift ;;
    --dry-run) dry=1; shift ;;
    --no-wait) wait=0; shift ;;
    --durable) durable=1; shift ;;
    --force) force=1; shift ;;
    --more) more=1; shift ;;
    -*) die "unknown option: $1" ;;
    *) [ -z "$brief" ] || die "two briefs: '$brief' and '$1'"; brief=$1; shift ;;
  esac
done
case "$agent" in claude|codex) ;; *) die "--agent must be claude or codex: '$agent'";; esac
[ "$search" = 0 ] || [ "$agent" = codex ] || die "--search is only for --agent=codex"
case "$ref" in -*|*[[:space:]]*) die "invalid --ref: '$ref'";; esac
[ "$account_set" = 0 ] || [ "$agent" = claude ] || die "--account is for Claude (not for --agent=$agent)"
[ "$textonly" = 0 ] || [ -z "$brief" ] || die "give either a brief file or --text, not both"
[ "$textonly" = 1 ] || [ -n "$brief" ] || die "missing the brief (a file or --text \"…\")"
if [ "$textonly" = 1 ]; then
  [ -n "$(printf '%s' "$text" | tr -d ' \t\n')" ] || die "--text is empty"
  case "$name" in ""|*[!A-Za-z0-9_-]*) die "invalid name (letters, digits, - and _): '$name'";; esac
  TCACHE="$HOME/.cache/my-herdr/briefs"
  mkdir -p "$TCACHE"; chmod 700 "$TCACHE" 2>/dev/null || true
  brief="$TCACHE/$name.text.md"
  # Minimal template: the text goes as is (checked below like a brief from a file).
  if [ "$agent" = codex ]; then
    # A Codex child cannot use hc: how it reports is in its initial message (below).
    printf '# Brief: %s\n\n## Goal\n\n%s\n' "$name" "$text" > "$brief"
  else
  { printf '# Brief: %s\n\n## Goal\n\n%s\n\n## Report\n\n' "$name" "$text"
    printf 'When you finish, or if you get stuck: hc send {{PARENT}} "%s: DONE — <summary>" (or DONE_WITH_CONCERNS — <summary and doubts>, or BLOCKED — <what you need>; stop and ask instead of guessing).\n' "$name"
  } > "$brief"
  fi
fi

case "$name" in ""|*[!A-Za-z0-9_-]*) die "invalid name (letters, digits, - and _): '$name'";; esac
[ -d "$folder" ] || die "folder does not exist: $folder"
folder=$(cd "$folder" && pwd)
to_wpath "$folder"; folder=$wpath
[ -f "$brief" ] || die "brief does not exist: $brief"
parent=${HC_TERMINAL_ID:-}
[ -n "$parent" ] || die "you are not inside herdr (HC_TERMINAL_ID is missing)"
case "$model" in *" "*) die "the model cannot contain spaces: '$model'";; esac
case "$effort" in ""|low|medium|high|xhigh|max) ;; *) die "--effort must be low, medium, high, xhigh or max: '$effort'";; esac
# A name already in use is fine if that terminal finished: it is removed (hc rm) right before spawning.
reuse=0
if prev=$(hc get "$name" 2>/dev/null); then
  [ "$(jv "$prev" state)" = finished ] || die "there is already a live terminal named '$name'"
  reuse=1
fi
# The cap of 4 (herdr skill): live children of the caller + open PRs of the folder's repo + this
# one (scripts/agent_slots.py). Reviewers (--ref, --agent=codex) are exempt: short-lived, on a PR that holds
# a slot already. --more: only when the user asked for it.
if [ "$more" != 1 ] && [ -z "$ref" ] && [ "$agent" = claude ]; then
  prs=""
  case "$(git -C "$folder" remote get-url origin 2>/dev/null)" in
    *github.com*) prs=$(cd "$folder" && GH_NO_UPDATE_NOTIFIER=1 gh pr list --state open --limit 200 --json headRefName 2>/dev/null) || prs=FAILED ;;
  esac
  slots=$(hc ls --json --label "my.owner=$parent" 2>/dev/null | "$PY" -I "$DIR/agent_slots.py" "$prs" | tr -d '\r') || slots=""
  read -r used kids nprs <<EOF
${slots:-0 0 0}
EOF
  [ $((used + 1)) -le 4 ] || die "the cap of 4 agents: $used in use ($kids live children of $parent, $nprs open PRs; a slot frees when its PR is merged): wait for a merge, or pass --more only if the user asked for it"
fi
cfg=""
if [ "$agent" = claude ]; then
# Account: name, CLAUDE_CONFIG_DIR (empty = default profile), its 5-hour and 7-day usage, and why.
if [ "$account_set" = 1 ]; then sel=$("$PY" -I "$ACCT" pick "$account") || die "could not pick the Claude account"
else sel=$("$PY" -I "$ACCT" pick) || die "could not pick the Claude account"; fi
line() { printf '%s\n' "$sel" | sed -n "$1p"; }
acct_name=$(line 1); cfg=$(line 2); pct=$(line 3); pct7=$(line 4); acct_why=$(line 5)
echo "account: $acct_name ($acct_why)"
check_plan "$force"
check_profile "$force"
fi

# Unfilled placeholders: any {{…}} other than {{PARENT}}, $PARENT, TODO/PLACEHOLDER, <<<…>>>, and the
# "comes below" kind of note (also the old Spanish "viene abajo").
# shellcheck disable=SC2016  # $PARENT is a literal pattern
bad=$(sed 's/{{PARENT}}//g' -- "$brief" | grep -nE '\{\{|\$PARENT|PLACEHOLDER|<<<|>>>|[Cc]omes below|[Vv]iene abajo|(^|[^A-Za-z0-9_])TODO([^A-Za-z0-9_]|$)' || true)
[ -z "$bad" ] || { echo "spawn-child: the brief has unfilled placeholders:" >&2; echo "$bad" | sed 's/^/  /' >&2; exit 2; }
[ "$agent" = codex ] || grep -q '{{PARENT}}' -- "$brief" || echo "spawn-child: warning: the brief does not use {{PARENT}} (how will the child report to you?)" >&2

# Absolute path of the resolved brief (kept as a record), in the child's form (in Git Bash, C:/… via cygpath).
CACHE="$HOME/.cache/my-herdr/briefs"
mkdir -p "$CACHE"; chmod 700 "$CACHE" 2>/dev/null || true
base=$(basename -- "$brief"); base=${base%.md}
resolved="$CACHE/$base.$name.resolved.md"
[ "$textonly" = 0 ] || resolved="$CACHE/$name.text.resolved.md"
sed "s/{{PARENT}}/$parent/g" -- "$brief" > "$resolved"
# The child's identity (session labels "<machine> · <name>", scripts/my_name.py): its own and its parent's.
plabel=$("$PY" -I "$REPO/scripts/my_name.py" --show "$parent" 2>/dev/null) || plabel=""
if [ -n "$plabel" ]; then
  if [ "$agent" = codex ]; then say=""; else say=" Start every hc send with your name."; fi
  case "$plabel" in *" · "*) sep="·" ;; *) sep="-" ;; esac   # my_name.py prints ASCII when captured on native Windows
  printf '\n\nIdentity: you are %s %s %s; your parent is %s.%s\n' "${plabel%% *}" "$sep" "$name" "$plabel" "$say" >> "$resolved"
fi
command -v cygpath >/dev/null 2>&1 && resolved=$(cygpath -m -- "$resolved")
# env for hc run: on native Windows (Git Bash) env.exe is in Git\usr\bin, which is not on the core's PATH (and
# must not be on the user's), so hc run gets its full Windows path.
ENV_BIN="env"
win=0
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*) win=1; e=$(command -v env 2>/dev/null) && e=$(cygpath -w -- "$e" 2>/dev/null) && [ -n "$e" ] && ENV_BIN=$e ;;
esac

clone=""
if [ "$agent" = codex ]; then
  # 1. The commit to work on: --ref's, else the one checked out in the folder (what is not committed stays out).
  top=$(git -C "$folder" rev-parse --show-toplevel 2>/dev/null) || die "--agent=codex needs a folder inside a git checkout: $folder"
  if [ -n "$ref" ]; then
    sha=$(git -C "$folder" rev-parse -q --verify --end-of-options "$ref^{commit}" 2>/dev/null) \
      || die "--ref: no commit '$ref' in $top (for a PR branch: git fetch origin <branch>, then --ref=origin/<branch>)"
    echo "clone from --ref $ref (commit $sha)"
  else
    sha=$(git -C "$folder" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null) || die "the checkout has no commit yet: $top"
    [ -z "$(cgit -C "$folder" status --porcelain 2>/dev/null | head -n 1)" ] \
      || echo "spawn-child: warning: uncommitted changes are not in the clone (it is made from commit $sha)" >&2
  fi
  # Its base branch: the one my-issue recorded, else the remote's default branch, else main or master.
  base=""
  branch=$(git -C "$folder" symbolic-ref -q --short HEAD 2>/dev/null || true)
  [ -z "$branch" ] || base=$(git -C "$folder" config --get "branch.$branch.my-base" 2>/dev/null || true)
  if [ -z "$base" ]; then
    base=$(git -C "$folder" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || true); base=${base#origin/}
  fi
  if [ -z "$base" ]; then
    for b in main master; do
      if git -C "$folder" rev-parse -q --verify "refs/heads/$b" >/dev/null 2>&1 \
        || git -C "$folder" rev-parse -q --verify "refs/remotes/origin/$b" >/dev/null 2>&1; then base=$b; break; fi
    done
  fi
  [ -z "$base" ] || git check-ref-format --branch "$base" >/dev/null 2>&1 || base=""
  # 2. The clean clone (the name is not in use: checked above; an old clone of that name is replaced). It
  # holds only what the child needs: the history of that commit and of its base branch. No other branches,
  # no tags, no remote. Everything in it is committed content, and the child can read all of it through
  # .git (git show, git grep): the denied names of the profile only stop reads of the files as checked out.
  clone="$AGENTS/$name"
  mkdir -p "$AGENTS"; chmod 700 "$AGENTS" 2>/dev/null || true
  # A dry run deletes nothing; a launch replaces only an old child's clone or clean worktree. Then the name
  # is reserved by an atomic mkdir: from here on the folder is ours.
  if [ "$dry" = 1 ]; then
    if [ -e "$clone" ] || [ -L "$clone" ]; then die "dry run: $clone is already there and a dry run deletes nothing (close the old child first: spawn-child --close or --clean)"; fi
  else remove_clone "$name" 0 >/dev/null || true; fi
  mkdir -- "$clone" 2>/dev/null || die "$clone is in use or was kept (see above); close that child or pick another name"
  noclone() { rm -rf -- "$clone"; die "$@"; }
  cgit init -q -- "$clone" >/dev/null 2>&1 || noclone "could not make the clone $clone"
  cgit -C "$clone" fetch -q --no-tags -- "$top" "$sha" >/dev/null 2>&1 || noclone "could not copy commit $sha of $top into $clone"
  [ "$(git -C "$clone" rev-parse -q --verify 'FETCH_HEAD^{commit}' 2>/dev/null || true)" = "$sha" ] \
    || noclone "the clone did not get commit $sha of $top (did the checkout change meanwhile?)"
  cgit -C "$clone" checkout -q --detach "$sha" >/dev/null 2>&1 || noclone "could not check out commit $sha in $clone"
  if [ -n "$base" ]; then
    # The base as origin/<base>: the checkout's origin/<base> (as last fetched), else its local branch.
    cgit -C "$clone" fetch -q --no-tags -- "$top" "+refs/remotes/origin/$base:refs/remotes/origin/$base" >/dev/null 2>&1 \
      || cgit -C "$clone" fetch -q --no-tags -- "$top" "+refs/heads/$base:refs/remotes/origin/$base" >/dev/null 2>&1 \
      || base=""
  fi
  # 3. Usable here and now? The probe also writes the profile file (with this clone marked untrusted) and
  # checks the sandbox with it. MY_HERDR_AGENT_PROBE: another probe, for the tests.
  probe=${MY_HERDR_AGENT_PROBE:-$REPO/scripts/agent_probe.py}
  prc=0
  if [ "$search" = 1 ]; then pout=$("$PY" -I "$probe" codex --json --search) || prc=$?
  else pout=$("$PY" -I "$probe" codex --json) || prc=$?; fi
  if [ "$prc" != 0 ]; then
    rm -rf -- "$clone"
    why=$(jv "$pout" why)
    [ "$prc" = 3 ] || die "agent_probe failed (exit $prc)${why:+: $why}"
    unavailable "codex is not available: ${why:-no reason given}"
  fi
  # The codex the probe checked is the one launched, with the very argv the probe used (hc run would look it
  # up on the core's PATH, not ours; when codex is npm's codex.js it is node, by its absolute path, with that
  # script: the core's PATH may have no node (nvm), and on native Windows npm's codex.cmd
  # would cut the brief at its first line break). One argument per line, written as bytes: a Windows
  # Python's print would end each line with \r, which read keeps.
  ccmd=$(printf '%s' "$pout" | "$PY" -I -c 'import json,sys
try: c=json.load(sys.stdin).get("command")
except Exception: c=None
ok=isinstance(c,list) and len(c)>0 and all(isinstance(a,str) and a and not set(a) & set("\r\n") for a in c)
sys.stdout.buffer.write("\n".join(c).encode("utf-8") if ok else b"")')
  [ -n "$ccmd" ] || { rm -rf -- "$clone"; die "agent_probe did not say which codex it checked"; }
  [ "$dry" = 1 ] || record_clone "$name" clone - "$sha" || { rm -rf -- "$clone"; die "could not write the record $clone.owner (is one already there?)"; }
  echo "agent: codex $(jv "$pout" version) (quota $(jv "$pout" quota): $(jv "$pout" why))"
  # 4. The initial message: the brief, then a fixed reporting section instead of the Claude one.
  basenote=""; [ -z "$base" ] || basenote="; the base branch is available locally as origin/$base"
  task="Your brief is below, between the ===== lines. Do it, read-only: you work in a clean clone of the repository (only committed files). Do not spawn agents. The Reporting section after the brief replaces whatever the brief says about reporting.

=====
$(cat -- "$resolved")
=====

## Reporting
You cannot use hc, the network (except web search if enabled) or write files. Put your final answer between a line REPORT-BEGIN and a line REPORT-END. The clone is at commit $sha$basenote."
  # 5. Literal arguments in "$@" (POSIX). hc run does not pass the environment: a CODEX_HOME of ours (where
  # the probe wrote the profile file) goes in the command. The profile file is shared by all Codex children
  # and may be rewritten between the probe and Codex's start: what matters most is said here too (-c wins
  # over the file), as agent_probe.py's overrides().
  set --
  [ -z "${CODEX_HOME:-}" ] || set -- "$ENV_BIN" "CODEX_HOME=$CODEX_HOME"
  while IFS= read -r a; do set -- "$@" "$a"; done <<EOF
$ccmd
EOF
  set -- "$@" -p my-herdr --no-daemon --no-alt-screen -c 'default_permissions="my-herdr-read"' -c 'approval_policy="never"' -c 'notify=[]'
  # Native Windows: Codex's MXC sandbox (its default restricted one there needs an admin setup).
  [ "$win" = 0 ] || set -- "$@" -c 'windows.sandbox="mxc"'
  [ -z "$model" ] || set -- "$@" -m "$model"
  if [ -n "$effort" ]; then
    ceffort=$effort
    if [ "$effort" = max ]; then ceffort=xhigh; echo "spawn-child: warning: Codex has no max effort: using xhigh" >&2; fi
    set -- "$@" -c "model_reasoning_effort=\"$ceffort\""
  fi
  if [ "$search" = 1 ]; then set -- "$@" --search; else set -- "$@" -c 'web_search="disabled"'; fi
  set -- "$@" "$task"
  folder=$clone
  # Native Windows: the folder as the probe wrote it in the profile file's untrusted entries (C:\…).
  [ "$win" = 0 ] || folder=$(cygpath -w -- "$clone" 2>/dev/null || printf '%s' "$clone")
else
# --ref: a worktree of its own, detached at that commit (an old one of that name is replaced: the name is
# not in use, checked above).
refnote=""
venvnote="That venv may have the project installed from the main checkout (an editable install): run Python from your worktree, or with it first in PYTHONPATH, and check that it imports your files."
if [ -n "$ref" ]; then
  top=$(git -C "$folder" rev-parse --show-toplevel 2>/dev/null) || die "--ref needs a folder inside a git checkout: $folder"
  sha=$(git -C "$folder" rev-parse -q --verify --end-of-options "$ref^{commit}" 2>/dev/null) \
    || die "--ref: no commit '$ref' in $top (for a PR branch: git fetch origin <branch>, then --ref=origin/<branch>)"
  common=$(git -C "$top" rev-parse --git-common-dir 2>/dev/null | tr -d '\r')
  common=$([ -n "$common" ] && cd "$top" && cd "$common" && pwd -P) || die "--ref: cannot find the git dir of $top"
  clone="$AGENTS/$name"
  if [ "$dry" = 0 ]; then
    mkdir -p "$AGENTS"; chmod 700 "$AGENTS" 2>/dev/null || true
    remove_clone "$name" 0 >/dev/null || true
    # The name is reserved by an atomic mkdir (git worktree add takes an empty folder); the record goes in
    # once the worktree is there, so a launch racing with this one never takes it for an old child's.
    mkdir -- "$clone" 2>/dev/null || die "$clone is in use or was kept (see above); close that child or pick another name"
    cgit -C "$top" worktree add -q --detach -- "$clone" "$sha" >/dev/null 2>&1 \
      || { rm -rf -- "$clone"; die "could not make a worktree of $top at commit $sha in $clone"; }
    record_clone "$name" worktree "$common" "$sha" \
      || { cgit --git-dir="$common" worktree remove --force -- "$clone" >/dev/null 2>&1 || true; die "could not write the record $clone.owner (is one already there?)"; }
    echo "worktree from --ref $ref (commit $sha): $clone"
  fi
  # The dependency folders the commit's manifests ask for, from the checkout or the main one.
  deps=""; from=""; missing=""; skipped=""; odd=0; done=0
  rows=$("$PY" -I "$DIR/worktree_deps.py" link "$(pypath "$clone")" "$(pypath "$top")" "$sha" "$dry" | tr -d '\r')
  while IFS='	' read -r what d src; do
    case "$what" in
      linked) deps="$deps $d"; case " $from " in *" $src "*) ;; *) from="${from:+$from }$src" ;; esac
              [ "$dry" = 1 ] || echo "linked $d from $src" ;;
      failed) echo "spawn-child: warning: could not link $d from $src into $clone: the child cannot run what needs it" >&2 ;;
      missing) missing="$missing $d" ;;
      skipped) skipped="$skipped $d" ;;
      odd) odd=$d ;;
      done) done=1 ;;
    esac
  done <<EOF
$rows
EOF
  [ "$done" = 1 ] || echo "spawn-child: warning: could not work out the dependency folders of $clone: the child may lack some" >&2
  [ -z "$missing" ] || echo "spawn-child: note: not installed in $top or the main checkout, so not linked:$missing"
  [ -z "$skipped" ] || echo "spawn-child: note: not linked (a link itself, not ignored by git, or with tracked files):$skipped"
  [ "$odd" = 0 ] || echo "spawn-child: note: $odd dependency folders under names with unusual characters are not listed here"
  # shellcheck disable=SC2086  # word splitting intended: plain names, separated by spaces
  { deps=$(few $deps); absent=$(few $missing $skipped); }
  folder=$clone
  refnote=" You work in a git worktree of your own, detached at commit $sha ($ref): do not commit or switch branches there. If your parent tells you the head moved, go to it with git checkout --detach <new sha>."
  [ -z "$deps" ] || refnote="$refnote Its $deps are links to the ones in $from: run focused tests and the type-check from your worktree with them (a Python venv: .venv/bin/python, on native Windows .venv/Scripts/python.exe). They belong to that checkout: never install into, update or change them; what a tool caches inside them (Vite, Vitest) lands there too, so send its cache elsewhere if you change code with a plugin."
  case "$deps " in *.venv\ *|*" more "*) refnote="$refnote $venvnote" ;; esac
  [ "$odd" = 0 ] || refnote="$refnote $odd more dependency folders, under names not shown here, may be links to that checkout too: the same rule, never install into or change them."
  [ -z "$absent" ] || refnote="$refnote Not linked, so not here: $absent."
elif [ "$agent" = claude ] && in_worktree "$folder"; then
  # A worktree that is not ours: nothing is linked into it (whoever removes it may follow a link), but it is said.
  there=""; main=""
  rows=$("$PY" -I "$DIR/worktree_deps.py" look "$(pypath "$(git -C "$folder" rev-parse --show-toplevel)")" | tr -d '\r')
  while IFS='	' read -r what d src; do [ "$what" != there ] || { there="$there $d"; main=$src; }; done <<EOF
$rows
EOF
  if [ -n "$there" ]; then
    # shellcheck disable=SC2086  # word splitting intended, as above
    refnote=" This worktree lacks these dependencies, which the main checkout ($main) has: $(few $there). Never install into or change them, and do not link them here."
    case "$there " in *.venv\ *) refnote="$refnote Use that Python for the tests. $venvnote" ;; esac
    case "$there " in *node_modules\ *) refnote="$refnote Tests that need that node_modules cannot run from here: say so in your report." ;; esac
  fi
fi
# The brief goes whole in the initial message: the child reads nothing outside its folder, so neither
# "Read outside the working directories" nor (with --add-dir) "do you trust this folder?" shows up.
# The file stays as a record.
# Interactive Claude Code on native Windows keeps only ~8 K characters of its initial message: a
# brief over BRIEF_MAX characters (or that passes 7000 with the dependency notes of --ref) is cut into parts of at most that size ($resolved.part<k>, at line
# breaks), the initial message only announces them, and they go by hc send once the child is at its
# prompt (deliver_parts, after the launch). The same on every platform: one code path.
BRIEF_MAX=6000
nparts=$("$PY" -I -c 'import sys
path, mx = sys.argv[1], int(sys.argv[2])
text = open(path, encoding="utf-8", newline="").read()
if len(text) <= mx and len(text) + int(sys.argv[3]) <= 7000: print(0); sys.exit(0)
parts, cur = [], ""
for line in text.splitlines(keepends=True):
    while len(line) > mx:
        if cur: parts.append(cur); cur = ""
        parts.append(line[:mx]); line = line[mx:]
    if len(cur) + len(line) > mx: parts.append(cur); cur = ""
    cur += line
if cur: parts.append(cur)
for k, p in enumerate(parts, 1):
    with open(f"{path}.part{k}", "w", encoding="utf-8", newline="") as f: f.write(p)
print(len(parts))' "$resolved" "$BRIEF_MAX" "${#refnote}" | tr -d '\r') || die "could not measure the brief $resolved"
if [ "$nparts" -gt 0 ]; then
  briefnote="Your brief is long, so it comes in $nparts parts, one message each right after this one, each between ===== lines (a copy of the whole brief is at $resolved; no need to read it). Until part $nparts/$nparts has arrived, answer each message with just \"ok\" and do nothing else; then do the whole brief."
else
  briefnote="Your brief is below, between the ===== lines (a copy is at $resolved; no need to read it). Do it."
fi
# What is not installed here is not named to the child (~/.config/my-herdr/modules, as preferences.py installed()).
module_off() { grep -q "^$1=off" "${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/modules" 2>/dev/null; }
fricnote=" Before reporting, if anything in the environment (herdr, hc, scripts, permissions) got in your way, note it with fric -t annoying \"...\" (in the user's language, no repo data)."
if module_off feedback; then fricnote=""; fi
task="$briefnote Your parent is $parent: report to it with hc send $parent \"...\" when you finish or get stuck.$refnote$fricnote Do not spawn agents unless your brief says so."
[ "$nparts" -gt 0 ] || task="$task

=====
$(cat -- "$resolved")
====="

# Literal arguments in "$@" (POSIX): no variables with spaces.
set --
# node from nvm when the core's PATH has none (scripts/node_path.sh).
nd=$(node_dir); [ -z "$nd" ] || set -- sh -c "$NODE_WRAP" sh "$nd"
[ -z "$cfg" ] || set -- "$@" "$ENV_BIN" "CLAUDE_CONFIG_DIR=$cfg"
set -- "$@" claude --permission-mode auto
# --ref (a revision under review): only the user's settings, none of the checkout's .claude/settings*.json
# (their hooks would run as you at start-up).
[ -z "$ref" ] || set -- "$@" --setting-sources user
[ -z "$model" ] || set -- "$@" --model "$model"
[ -z "$effort" ] || set -- "$@" --effort "$effort"
set -- "$@" -- "$task"
fi

# A Claude child in a git worktree, with a herdr window: shown as a space (see the header).
wtspace=0
[ "$agent" = claude ] && { [ -n "$clone" ] || in_worktree "$folder"; } && "$DIR/herdr-window" status >/dev/null 2>&1 && wtspace=1
dur=""; [ "$durable" = 1 ] && dur=" --keep --outlive-parent"
if [ "$dry" = 1 ]; then
  echo "spawn-child (dry run, nothing is spawned):"
  [ "$reuse" = 0 ] || echo "  hc rm $name   (already finished; the name is reused)"
  echo "  hc run --bg --json$dur --name $name --cwd $folder --label my.owner=$parent --"
  if [ "$agent" = codex ]; then
    l=""; i=0
    for a in "$@"; do i=$((i + 1)); [ "$i" = "$#" ] || l="$l $a"; done
    echo "   $l <the brief>"
    echo "  clone: $clone at commit $sha (made and probed for real, then removed: this is a dry run)"
    rm -rf -- "$clone"
  elif [ -n "$clone" ]; then
    echo "  worktree: $clone at commit $sha (made at launch, with no checkout hooks; a dry run makes and deletes nothing)"
    [ -z "$deps" ] || echo "  dependency links into it: $deps (from $from)"
    if [ -e "$clone" ] || [ -L "$clone" ]; then
      echo "  $clone is already there: a launch replaces it only if it is a clean worktree spawn-child recorded"
    fi
  fi
  for a in "$@"; do printf '    [%s]\n' "$a"; done
  echo "  resolved brief: $resolved"
  [ "$agent" != claude ] || [ "${nparts:-0}" = 0 ] || echo "  brief in $nparts parts (too long for one message), each sent with hc send once the child is at its prompt"
  [ "$wtspace" = 0 ] || echo "  space: $(sp=$(space_of_folder "$folder"); [ -n "$sp" ] && echo "a tab in $sp" || echo "a new one, \"$name\"")"
  exit 0
fi

# The profile trusts the folder (no "do you trust this folder?" dialog for the agent).
[ "$agent" != claude ] || "$PY" -I "$ACCT" trust "$cfg" "$folder" || true
# Nothing was launched: a child's clone (Codex) or worktree (Claude with --ref) is not left behind.
# Nothing was launched either: a space opened for the child is closed with its spare terminal.
nolaunch() { [ -z "$clone" ] || remove_clone "$name" 1 >/dev/null || true; drop_spare; die "$@"; }
spare=""
drop_spare() { [ -z "$spare" ] || { hc kill "$spare" >/dev/null 2>&1 || true; sleep 0.5; hc rm "$spare" >/dev/null 2>&1 || true; }; }
[ "$reuse" = 0 ] || hc rm "$name" >/dev/null 2>&1 || nolaunch "could not remove the finished terminal '$name' (hc rm $name)"
# The space's labels go before the command: a tab in the space already working in that folder, or a new
# space (as my-issue does: its tab is the child's, and the empty terminal it comes with is removed after).
sp=""; tb=""
if [ "$wtspace" = 1 ]; then
  sp=$(space_of_folder "$folder")
  if [ -z "$sp" ]; then
    r=$("$DIR/herdr-window" "do" space.new --name "$name" --folder "$folder" --focus false 2>/dev/null | tr -d '\r' || true)
    sp=$(jv "$r" space); tb=$(jv "$r" tab); spare=$(jv "$r" terminal)
    [ -n "$tb" ] || sp=""
  fi
fi
if [ -z "$sp" ]; then set -- -- "$@"
elif [ -n "$tb" ]; then set -- --label "herdr.space=$sp" --label "herdr.tab=$tb" -- "$@"
else set -- --label "herdr.space=$sp" -- "$@"; fi
if [ "$durable" = 1 ]; then
  out=$(hc run --bg --json --keep --outlive-parent --name "$name" --cwd "$folder" --label "my.owner=$parent" "$@") || nolaunch "hc run failed: $out"
else
  out=$(hc run --bg --json --name "$name" --cwd "$folder" --label "my.owner=$parent" "$@") || nolaunch "hc run failed: $out"
fi
drop_spare
[ -z "$sp" ] || echo "space: $([ -n "$tb" ] && echo "a new one, \"$name\"" || echo "a tab in $sp") (Spaces)"
addr=$(jv "$out" address)
"$DIR/herdr-window" "do" agent.focus --terminal "$parent" >/dev/null 2>&1 || true
echo "spawned: $name ($addr), child of $parent"

# A long brief (see BRIEF_MAX): its parts by hc send, once the child has answered its initial message.
# Each part but the last waits for the child's "ok"; the last starts the work, so nothing waits for it.
deliver_parts() {
  hc wait "$1" --timeout 180 >/dev/null 2>&1 || true
  k=1
  while [ "$k" -le "$nparts" ]; do
    msg="Part $k/$nparts of your brief:

=====
$(cat -- "$resolved.part$k")
====="
    if [ "$k" -lt "$nparts" ]; then out=$(hc send --wait --timeout 180 --json "$1" "$msg" 2>&1)
    else out=$(hc send --json "$1" "$msg" 2>&1); fi
    st=$?
    if [ "$st" != 0 ] || [ "$(jv "$out" started)" = False ] || printf '%s' "$out" | grep -q not_started; then
      echo "spawn-child: part $k/$nparts of the brief may not have reached $name ($1): look at its screen (hc read $1) and send the rest from $resolved.part$k with spawn-child --send $name \"…\" ($out)" >&2
      return 1
    fi
    k=$((k + 1))
  done
  echo "brief sent in $nparts parts (too long for one message)"
}
[ "$agent" != claude ] || [ "${nparts:-0}" = 0 ] || deliver_parts "${addr:-$name}" || exit 2

# 0 if the dialog on stdin has "Open restricted" as its selected option (the line with the › marker) and
# offers trust nowhere.
restricted_selected() { "$PY" -I -c 'import sys
lines = [" ".join(l.split()) for l in sys.stdin.buffer.read().decode("utf-8", "replace").splitlines()]
ok = "\u203a 1. Open restricted" in lines and not any("Trust and continue" in l for l in lines)
sys.exit(0 if ok else 1)'; }

# Codex's folder dialog ($1 = the child). The clone is marked untrusted, so the dialog must offer "Open
# restricted" (it grants nothing and saves no trust): Enter is pressed only if that is the selected option,
# and once. Any other dialog (above all "Trust and continue") → the child is killed. Waits up to ~20 s for
# the dialog; none at all is not expected, so it warns.
# From hc get's JSON on stdin, one line: the trust dialog's state, the status and the terminal state ("-" if missing).
poll_fields() { "$PY" -I -c 'import json,sys
try: d=json.loads(sys.stdin.buffer.read())
except Exception: d=None
def g(*ks):
    v=d
    for k in ks: v=v.get(k) if isinstance(v,dict) else None
    v="" if v is None else str(v)
    return v if v and len(v.split())==1 else "-"
sys.stdout.buffer.write((" ".join((g("records","startup/trust","state"),g("status","state"),g("state")))+"\n").encode())'; }
codex_dialog() {
  nodialog() { echo "spawn-child: warning: Codex showed no folder dialog (one is expected: its clone is marked untrusted): look at its screen (hc read $1)" >&2; }
  i=0
  while [ "$i" -lt 20 ]; do
    # One Python per poll, not three: each process counts in Git Bash, and 20 polls of four took minutes.
    read -r trust status term <<EOF
$(hc get "$1" --json 2>/dev/null | poll_fields)
EOF
    if [ "$trust" = blocked ]; then
      screen=$(hc read "$1" --lines 0 2>/dev/null || true)
      if ! printf '%s\n' "$screen" | restricted_selected; then
        hc kill "$1" >/dev/null 2>&1 || true
        die "unexpected folder dialog (would grant trust): $name ($1) was killed; its screen: hc read $1"
      fi
      hc keys "$1" enter >/dev/null 2>&1 || { hc kill "$1" >/dev/null 2>&1 || true; die "could not answer the folder dialog: $name ($1) was killed"; }
      j=0
      while [ "$j" -lt 5 ]; do
        sleep 1
        info=$(hc get "$1" --json 2>/dev/null || echo '{}')
        if [ "$(jv "$info" records startup/trust state)" != blocked ]; then
          echo "folder dialog: Open restricted (no trust is granted or saved)"; return 0
        fi
        j=$((j + 1))
      done
      hc kill "$1" >/dev/null 2>&1 || true
      die "the folder dialog did not close after Open restricted: $name ($1) was killed; its screen: hc read $1"
    fi
    case "$status" in working|done) nodialog "$1"; return 0 ;; esac
    [ "$term" != finished ] || return 0
    sleep 1; i=$((i + 1))
  done
  nodialog "$1"
}
[ "$agent" != codex ] || codex_dialog "${addr:-$name}"

# End-of-turn notices for a Codex child (it cannot use hc send): notice-<name>, a child of the Codex child
# (it ends with it; --no-notify: its own exit is no news). The name fits hc's 32 characters.
if [ "$agent" = codex ] && [ -n "${addr:-}" ]; then
  nname=$(printf 'notice-%s' "$name" | cut -c1-32)
  hc rm "$nname" >/dev/null 2>&1 || true
  if nout=$(hc run --bg --json --rm --no-notify --parent "$addr" --name "$nname" -- "$PY" -I "$DIR/codex_notice.py" "$addr" "$parent" "$name" 2>&1); then
    echo "end-of-turn notices: $nname ($(jv "$nout" address))"
  else
    echo "spawn-child: warning: no end-of-turn notices for $name ($nout): wait for it with hc wait $addr" >&2
  fi
fi

# Live and running agent_log.py (after a restart with --keep, herdr may leave just a shell).
agent_log_running() {
  hc get agent-log 2>/dev/null | "$PY" -I -c 'import json,os,sys
try: d=json.load(sys.stdin)
except Exception: sys.exit(1)
fg=d.get("foreground") if isinstance(d,dict) else None
argv=fg.get("argv") if isinstance(fg,dict) else None
ok=d.get("state")=="live" and isinstance(argv,list) and any(isinstance(a,str) and os.path.basename(a.replace(chr(92),"/"))=="agent_log.py" for a in argv)
sys.exit(0 if ok else 1)'
}
agent_log_running \
  || echo "warning: the agent log is not running (hc run --bg --keep --no-parent --name agent-log -- $PY -I $REPO/scripts/agent_log.py)" >&2

[ "$wait" = 1 ] || exit 0
sleep 20
check_one "$name"
