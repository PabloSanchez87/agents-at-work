#!/bin/sh
# fric: record a friction (or something that works well) in the environment, with context, and push it.
#
#   fric "the GitHub panel is slow to load"
#   fric -t slow "opening the viewer with a big PDF"
#   fric -t good "the blocked-agent notice arrived instantly"
#   fric --machine laptop          # once per computer: its name in the notes (their folder)
#   fric machine                   # prints that name
#   fric --mode off|local|repo [<folder> [<url>]]   # where the notes go (scripts/preferences.py); alone, says it
#   fric --review                  # private machine: show unpushed notes and ask (needs a terminal)
#   fric --push                    # same, without asking (also needs a terminal)
#   fric --resolve <id…> "how"     # mark frictions as resolved, one commit (ids in my-retro, scripts/retro.py)
#   fric --cause <cause> <id…>     # assign a cause slug to frictions (feedback/<machine>/causes.md), one commit
#   fric --mark-retro              # end of a retro: my-retro mark + commit feedback/<machine>/retros.md
#
# Types: missing · annoying · slow · unneeded · good · note (default).
# Where the notes go is the person's choice (~/.config/my-herdr/preferences): off (nothing is recorded), local (a
# folder, no git) or repo (a git repo of theirs; pushed only to the exact URL they wrote, checked before every push).
# A checkout that tracks feedback/ (a computer from before that file) keeps its notes there, as the rest of this
# header says.
#
# Writes to feedback/<machine>/frictions.md and commits ONLY that file. Context: layout and number
# of agents per status. NEVER paths, repo names or tab titles (on the work PC they would be company data).
#
# Privacy:
# - In the note, words that look like a path (/ \ C:), URL (://, www.) or email (@) are masked as
#   ‹path›, ‹url›, ‹email›. Only relative paths that exist in this repo are kept (scripts/fric.sh,
#   herdr/mods/my-viewer…): they talk about my-herdr, not about the company.
# - "personal" and "server" push on their own; any other machine (e.g. "work") is private and asks
#   before pushing. MY_HERDR_PRIVATE=1 makes any machine private. On a
#   private machine NOTHING is pushed automatically: commits stay local until the user, from a
#   terminal, runs "fric --review" or "fric --push". Also, nothing is committed unless this repo has
#   its own local user.email (git config user.email <personal email>), and --review/--push refuse if
#   any pending commit has another author: the company email never leaves the machine.
# - Notes are always committed on the default branch (origin/HEAD, else main or master), also from a
#   feature branch or a detached HEAD (straight onto that branch, with a temporary index; the work tree
#   keeps this branch's version of the file): a fric commit never travels with a pull request.
# - Pushing only happens if ALL pending commits come from fric and touch only feedback/.
set -eu
# Every path fric hands git is a real file name, never a pattern: a machine folder such as feedback/[w]ork must
# not match feedback/work. Also covers the push retry and --review.
export GIT_LITERAL_PATHSPECS=1
CODE=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
# Git Bash gives a program of Windows a path with ' ; or [ as it is, /c/...: C:/... it can open.
case "$CODE" in *[\'\;\[]*) CODE=$(cygpath -m "$CODE" 2>/dev/null || printf '%s' "$CODE") ;; esac
PY="${MY_HERDR_PYTHON:-python3}"
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr"
MACHINE_FILE="$CONF_DIR/machine"
LOG="${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/fric.log"

# A help without the parts about modules that are not installed ([[module]]…[[/]]; scripts/modules.py, help_text). If that
# fails, everything is shown. The same line in every sh command that has such parts.
parts() { _p=$(cat); printf '%s\n' "$_p" | "${PY:-python3}" -I "$CODE/scripts/modules.py" help 2>/dev/null || printf '%s\n' "$_p" | sed 's,\[\[[a-z/]*\]\],,g'; }
help() {
  parts <<'EOF'
usage: fric [-t type] [--] "note"
       fric --machine <name>        (the name of this computer in the notes, e.g. laptop); fric machine prints it
       fric --mode [off|local|repo [<folder> [<url>]]]   (where the notes go; alone, says it)
       fric --review | --push       (push the notes waiting locally)
[[feedback]]       fric --resolve <id…> "how"   (ids in my-retro)
       fric --cause <cause> <id…>   (a kebab-case slug, e.g. node-path-wsl)
       fric --mark-retro            (end of a retro: record its date and commit it)
[[/]]types: missing annoying slow unneeded good note
EOF
}
usage() { help >&2; exit 2; }

# shellcheck disable=SC2015  # intended: never fails, even if cat does
machine() { [ -s "$MACHINE_FILE" ] && cat "$MACHINE_FILE" || true; }
# where: asks scripts/preferences.py where the notes of this computer go, and sets MODE (off, local, repo), ROOT (the
# folder with one subfolder per machine), REPO (the git repo of the notes), REMOTE (the only URL they may be pushed
# to; empty on a computer from before) and PUSH (off, ask, auto). Exits if the choice cannot be read or is wrong:
# never a default, which could send the notes somewhere else.
where() {
  _w=$("$PY" -I "$CODE/scripts/preferences.py" feedback | tr -d '\r')
  [ -n "$_w" ] || { echo "fric: could not read where the notes go: nothing recorded." >&2; exit 1; }
  _line() { printf '%s\n' "$_w" | sed -n "${1}p"; }
  MODE=$(_line 1); ROOT=$(_line 2); REPO=$(_line 3); REMOTE=$(_line 4); PUSH=$(_line 5)
  if [ -n "$(_line 6)" ]; then
    echo "fric: $(_line 6): nothing recorded. Choose with fric --mode, or correct $CONF_DIR/preferences." >&2; exit 1
  fi
  # In the shell's own form (Python on native Windows gives C:\…).
  if [ -n "$REPO" ]; then REPO=$(cd "$REPO" && pwd); ROOT=$REPO/feedback
  elif [ -n "$ROOT" ]; then ROOT=$(mkdir -p "$ROOT" && cd "$ROOT" && pwd) || exit 1; fi
}
# recording: where, and exits if the notes are off.
recording() {
  where
  [ "$MODE" != off ] || { echo "fric is off on this computer: nothing recorded (fric --mode local, or repo <folder> <url>, turns it on)." >&2; exit 1; }
}
# Asks before pushing. On a computer from before, every name but "personal" and "server" (preferences.py).
private() { [ "$PUSH" = ask ]; }
# remote_ok: the notes would go to the URL the person wrote and nowhere else (git's own answer: pushurl and
# insteadOf included). The URLs are not printed: they may carry a token.
remote_ok() {
  [ -n "$REMOTE" ] || return 0
  [ "$(git remote get-url --push --all "$(git config "branch.$DEF.remote" || echo origin)" 2>/dev/null)" = "$REMOTE" ] && return 0
  echo "fric: the repo of the notes does not push to the URL in feedback.remote: not pushed, the notes stay there. Correct the remote, or fric --mode repo <folder> <url>." >&2
  return 1
}
# say_mode: one line, where the notes go now.
say_mode() {
  case $MODE in
    off) echo "fric is off: nothing is recorded (fric --mode local, or repo <folder> <url>, turns it on)." ;;
    local) echo "fric notes stay in $ROOT." ;;
    repo)
      case $PUSH in
        auto) echo "Public machine: fric notes are committed and pushed automatically." ;;
        ask)
          if [ -n "$REMOTE" ]; then echo "fric notes are committed in $REPO and stay local until fric --review."
          else echo "Private machine (only \"personal\" and \"server\" push on their own): notes stay local until fric --review."; fi
          [ -n "$(local_email)" ] || echo "The repo of the notes has no email of its own, and without it nothing is committed. Type this once: git -C $(quoted "$REPO") config user.email <your personal email>"
          _d=$(default_branch)
          if [ -n "$REMOTE" ] && [ -n "$_d" ] && ! git -C "$REPO" rev-parse -q --verify "$_d@{u}" >/dev/null 2>&1; then
            _first=""; git -C "$REPO" rev-parse -q --verify HEAD >/dev/null 2>&1 || _first="git -C $(quoted "$REPO") commit -q --allow-empty -m 'My notes' && "
            echo "fric --review needs a first push of yours. Before your first note, type this once: ${_first}git -C $(quoted "$REPO") push -u origin $_d"
          fi ;;
        off) echo "fric notes are committed in $REPO and never pushed (no feedback.remote)." ;;
      esac ;;
  esac
}
quoted() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }     # for a line that a person types
local_email() { git -C "$REPO" config --local user.email 2>/dev/null || true; }
# default_branch: the default branch's name (origin/HEAD's; without it, main or master, whichever exists
# locally), or nothing. fric's commits always go there, never on the branch checked out.
default_branch() {
  _d=$(git -C "$REPO" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || true)
  if [ -n "$_d" ]; then printf '%s\n' "${_d#*/}"; return 0; fi
  for _d in main master; do
    if git -C "$REPO" rev-parse -q --verify "refs/heads/$_d" >/dev/null 2>&1; then printf '%s\n' "$_d"; return 0; fi
  done
  # A repo of notes just created: no commit yet, the branch it starts on.
  if [ "$REPO" != "$CODE" ] && ! git -C "$REPO" rev-parse -q --verify HEAD >/dev/null 2>&1; then
    git -C "$REPO" symbolic-ref -q --short HEAD || true
  fi
}
# push_default <sha>: pushes that commit (the one pending_ok checked, never the live ref, which another
# agent may move meanwhile) to $DEF's upstream (default: origin, same name), whatever is checked out.
push_default() {
  remote_ok || return 1
  LC_ALL=C git push -q --no-follow-tags "$(git config "branch.$DEF.remote" || echo origin)" \
    "$1:$(git config "branch.$DEF.merge" || echo "refs/heads/$DEF")"
}

# pending_ok <upstream sha> <source sha>: every commit in between comes from fric, is not a merge, and its
# own parent-to-child diff only touches feedback/ (a net diff would hide a file added and then restored).
# Any git error fails closed. Otherwise sets $REASON and returns 1.
pending_ok() {
  REASON="git could not read the pending commits"
  _revs=$(git rev-list "$1..$2") || return 1
  for _c in $_revs; do
    _s=$(git log -1 --format=%s "$_c") || return 1
    case $_s in "fric("*) ;; *) REASON="there are commits not made by fric"; return 1 ;; esac
    if git rev-parse -q --verify "$_c^2" >/dev/null 2>&1; then REASON="there are merge commits"; return 1; fi
    _files=$(git diff-tree --no-commit-id --name-only -r "$_c^" "$_c" --) || return 1
    for _f in $_files; do
      case $_f in feedback/*) ;; *) REASON="there are commits touching files outside feedback/"; return 1 ;; esac
    done
  done
  REASON=""
}

# rebase_or_bisect: a rebase or a bisect is in progress in some worktree of this repo.
rebase_or_bisect() {
  _common=$(git rev-parse --git-common-dir)
  for _g in "$_common" "$_common"/worktrees/*; do
    if [ -e "$_g/rebase-merge" ] || [ -e "$_g/rebase-apply" ] || [ -e "$_g/BISECT_START" ]; then return 0; fi
  done
  return 1
}

# commit_off_branch <message> <file>...: HEAD is not $DEF (a feature branch, detached): commit the lines this
# command added to each <file> straight onto $DEF, without touching the work tree's branch (a commit here would
# go out with its pull request), then put each <file> back as HEAD has it. A temporary index: nothing else
# changes. Returns 1 (the lines stay in the files, uncommitted, and it says so) when that cannot be done.
commit_off_branch() {
  _msg=$1; shift
  _rels=""; for _f in "$@"; do _rels="${_rels:+$_rels }${_f#"$REPO"/}"; done
  _ref=refs/heads/$DEF; _why=""
  if [ -z "$DEF" ] || ! _old=$(git rev-parse -q --verify "$_ref^{commit}" 2>/dev/null); then
    _why="there is no local default branch"
  elif git worktree list --porcelain | grep -qxF "branch $_ref"; then
    _why="$DEF is checked out in another worktree"
  else
    # A rebase (git pull with pull.rebase) or a bisect in any worktree detaches its branch, which then is
    # not listed above: moving it under the rebase would lose the note on --abort.
    rebase_or_bisect && _why="a rebase or bisect is in progress"
  fi
  # Lines removed or changed by hand in these files (not committed) would be lost when they are put back.
  for _f in "$@"; do
    _rel=${_f#"$REPO"/}
    if [ -z "$_why" ] && git diff --numstat HEAD -- "$_rel" 2>/dev/null | awk '$2 != "0" { f = 1 } END { exit !f }'; then
      _why="$_rel has uncommitted changes besides new lines"
    fi
  done
  if [ -n "$_why" ]; then
    echo "fric: not on the default branch and $_why: saved without a commit. Do not commit $_rels on this branch." >&2
    return 1
  fi
  # A default branch behind its upstream (a branch made from origin/main, main never pulled): the note
  # goes on top of the upstream, or the push would be rejected. Safe: $DEF is not checked out anywhere.
  _base=$_old
  if _up=$(git rev-parse -q --verify "$DEF@{u}^{commit}" 2>/dev/null) && [ "$_up" != "$_old" ] &&
     git merge-base --is-ancestor "$_old" "$_up"; then
    _base=$_up
  fi
  _tmp=$(mktemp -d); _ok=1; _i=0
  GIT_INDEX_FILE="$_tmp/index" git read-tree "$_base" || _ok=0
  for _f in "$@"; do
    [ "$_ok" = 1 ] || break
    _rel=${_f#"$REPO"/}
    # Every writer only appends and every line is unique (date or id): the new lines are those of the
    # file that neither HEAD's nor $DEF's version has; they go at the end of $DEF's version. CR is dropped
    # (a file saved with CRLF on Windows) and the blob is stored as .gitattributes says (eol=lf).
    # Also when $DEF has no such file: only the new lines go, never this branch's own version of it. With
    # $FRIC_IDS (--resolve, --cause) only the rows of those ids go (plus the header of a file new on $DEF):
    # never another uncommitted row left in the file.
    _i=$((_i + 1))
    { git show "$_base:$_rel" 2>/dev/null || true; } > "$_tmp/base"
    [ -z "$(tail -c 1 "$_tmp/base")" ] || echo >> "$_tmp/base"
    { cat "$_tmp/base"; git show "HEAD:$_rel" 2>/dev/null || true; } > "$_tmp/seen"
    _fresh=""; [ -s "$_tmp/base" ] || _fresh=1
    awk -v seenf="$_tmp/seen" -v ids="${FRIC_IDS:-}" -v fresh="$_fresh" '
      BEGIN { while ((getline l < seenf) > 0) { sub(/\r$/, "", l); seen[l] = 1 }
              n = split(ids, a, " "); for (i = 1; i <= n; i++) want[a[i]] = 1 }
      { sub(/\r$/, "") }
      seen[$0] { next }
      ids == "" { print; next }
      { split($0, p, " · ") }
      p[1] in want { print; next }
      fresh && ($0 == "" || /^# / || /^Format:/) { print }' "$_f" > "$_tmp/add.$_i"
    cat "$_tmp/base" "$_tmp/add.$_i" > "$_tmp/new"
    { _blob=$(git hash-object -w --path="$_rel" "$_tmp/new") &&
      GIT_INDEX_FILE="$_tmp/index" git update-index --add --cacheinfo "100644,$_blob,$_rel"; } || _ok=0
  done
  if [ "$_ok" = 1 ] &&
     _tree=$(GIT_INDEX_FILE="$_tmp/index" git write-tree) &&
     _new=$(git commit-tree "$_tree" -p "$_base" -m "$_msg") &&
     git update-ref -m "fric: note on $DEF" "$_ref" "$_new" "$_old"; then
    :
  else
    rm -rf "$_tmp"
    echo "fric: could not commit the note on $DEF: saved without a commit. Do not commit $_rels on this branch." >&2
    return 1
  fi
  # The lines are on $DEF now: take them out of each file, so it goes back to this branch's version plus any
  # other row it had (a file this branch does not track and that is left with no rows is removed).
  _i=0
  for _f in "$@"; do
    _i=$((_i + 1)); _rel=${_f#"$REPO"/}
    awk -v BINMODE=3 -v addf="$_tmp/add.$_i" 'BEGIN { while ((getline l < addf) > 0) if (l != "") drop[l] = 1 }
      { k = $0; sub(/\r$/, "", k) } !(k in drop)' "$_f" > "$_tmp/rest"
    if ! git cat-file -e "HEAD:$_rel" 2>/dev/null &&
       ! awk '{ sub(/\r$/, "") } $0 != "" && !/^# / && !/^Format:/ { f = 1 } END { exit !f }' "$_tmp/rest"; then
      rm -f -- "$_f"; rmdir -- "$(dirname "$_f")" 2>/dev/null || true
    else
      cat "$_tmp/rest" > "$_f"
    fi
  done
  rm -rf "$_tmp"
  echo "Committed on $DEF, not on $(git symbolic-ref -q --short HEAD || echo 'this detached HEAD'): it does not travel with this branch's pull request."
}

# A word with / or \ is kept only if, without surrounding punctuation or :line, it is a relative
# path tracked in the my-herdr checkout. Everything else is masked.
path_or_mask() {
  _c=$(printf '%s' "$1" | sed -e 's/^[][(){}"`'"'"'<«]*//' -e 's/[][(){}"`'"'"'>»,;.!?]*$//' \
                              -e 's/:[0-9][0-9]*\(:[0-9][0-9]*\)\{0,1\}$//')
  case $_c in
    ''|/*|~*|*..*|*\\*|*:*|*\**|*\?*|*\[*) printf '%s' '‹path›'; return ;;
  esac
  if git -C "$CODE" ls-files --error-unmatch -- "$_c" >/dev/null 2>&1; then printf '%s' "$1"
  else printf '%s' '‹path›'; fi
}

# mask "text" -> MASKED (a single line) and NMASKED (how many words were masked).
mask() {
  MASKED=""; NMASKED=0
  set -f
  for _w in $1; do
    _r=$_w
    case $_w in
      *://*|[Ww][Ww][Ww].*) _r='‹url›' ;;
      *@*) _r='‹email›' ;;
      */*|*\\*|[A-Za-z]:) _r=$(path_or_mask "$_w") ;;
    esac
    [ "$_r" = "$_w" ] || NMASKED=$((NMASKED + 1))
    MASKED="${MASKED:+$MASKED }$_r"
  done
  set +f
}

# fric --review / --push: show what is waiting locally and push it if confirmed.
review() {
  _no_ask=$1
  [ "$PUSH" != off ] || { echo "fric: these notes are never pushed (mode $MODE, no feedback.remote)." >&2; exit 1; }
  cd "$REPO"
  export GIT_PAGER=cat
  DEF=$(default_branch)
  [ -n "$DEF" ] || { echo "fric: no default branch (main, master or origin/HEAD); nothing to push." >&2; exit 1; }
  # The user decides, not an agent: both forms need a terminal.
  if [ ! -t 0 ]; then echo "fric: --review and --push only work from a terminal (the user decides, not an agent)." >&2; exit 1; fi
  _up=$(git rev-parse -q --verify "$DEF@{u}^{commit}" 2>/dev/null) || { echo "fric: $DEF was never pushed to its remote, so nothing was pushed now. The first time you do it (it sends every note there is): git -C $(quoted "$REPO") push -u origin $DEF" >&2; exit 1; }
  # Resolved once: what is shown and checked is exactly what is pushed.
  _src=$(git rev-parse -q --verify "refs/heads/$DEF^{commit}") || { echo "fric: no local $DEF; nothing to push." >&2; exit 1; }
  _pend=$(git log --format='%s' "$_up..$_src")
  [ -n "$_pend" ] || { echo "fric: no notes waiting to be pushed."; exit 0; }
  remote_ok || exit 1
  echo "Unpushed commits:"
  git log --format='  %h  %ad  %ae  %s' --date=format:'%Y-%m-%d %H:%M' "$_up..$_src"
  if ! pending_ok "$_up" "$_src"; then
    echo "fric: $REASON: pushing nothing. Review them and push them yourself with git push." >&2
    exit 1
  fi
  if private; then
    _email=$(local_email)
    [ -n "$_email" ] || { echo "fric: this repo has no email of its own; first: git config user.email <your personal email>" >&2; exit 1; }
    if git log --format='%ae' "$_up..$_src" | grep -qvxF -- "$_email"; then
      echo "fric: there are pending commits by another author (not $_email): pushing nothing." >&2
      exit 1
    fi
  fi
  echo
  echo "Lines that will be published:"
  git log -p --format='' "$_up..$_src" -- feedback | sed -n 's/^+\([^+]\)/  \1/p'
  echo
  echo "Commit author (must be your personal email): $(git log --format='%ae' "$_up..$_src" | sort -u | tr '\n' ' ')"
  if [ "$_no_ask" != 1 ]; then
    printf 'Push this to GitHub? [y/N] '
    read -r _ans || _ans=""
    case $_ans in y|Y|yes|Yes|YES|s|S|si|Si|SI|sí|Sí) ;; *) echo "Nothing pushed."; exit 0 ;; esac
  fi
  # shellcheck disable=SC2015  # intended: any failure takes the error branch, which exits
  push_default "$_src" && echo "Pushed." || { echo "fric: push failed (is the remote ahead? run git pull and retry)." >&2; exit 1; }
}

# replay_notes <onto> <tip>: rebuilds the fric commits <onto>..<tip> on top of <onto> with commit-tree,
# touching no work tree, index or HEAD, and prints the new tip. As in commit_off_branch, notes only
# append unique lines: each commit adds, at the end of each file it changed, the lines it added that
# the rebuilt file does not have yet. A commit with nothing left to add (already upstream: a note
# pushed by an earlier retry) is dropped. Author, date and message are kept. Returns 1 on a merge or a
# deleted file (not a note).
replay_notes() {
  _cur=$1; _tmp=$(mktemp -d)
  for _c in $(git rev-list --reverse "$1..$2"); do
    if git rev-parse -q --verify "$_c^2" >/dev/null 2>&1 ||
       ! GIT_INDEX_FILE="$_tmp/index" git read-tree "$_cur"; then rm -rf "$_tmp"; return 1; fi
    _changed=0
    _ifs=$IFS; IFS='
'; set -f   # one name per line, no glob expansion ([w]ork is a folder name, not a pattern)
    for _f in $(git diff --name-only "$_c^" "$_c" --); do
      IFS=$_ifs; set +f
      git cat-file -e "$_c:$_f" 2>/dev/null || { rm -rf "$_tmp"; return 1; }
      { git show "$_cur:$_f" 2>/dev/null || true; } > "$_tmp/base"
      [ -z "$(tail -c 1 "$_tmp/base")" ] || echo >> "$_tmp/base"
      { cat "$_tmp/base"; git show "$_c^:$_f" 2>/dev/null || true; } > "$_tmp/seen"
      # (getline and not NR == FNR: "seen" is empty for a new file)
      git show "$_c:$_f" | awk -v seenf="$_tmp/seen" 'BEGIN { while ((getline l < seenf) > 0) { sub(/\r$/, "", l); seen[l] = 1 } }
        { sub(/\r$/, "") } !seen[$0]' > "$_tmp/add"
      [ -s "$_tmp/add" ] || continue
      cat "$_tmp/base" "$_tmp/add" > "$_tmp/new"
      if _blob=$(git hash-object -w --path="$_f" "$_tmp/new") &&
         GIT_INDEX_FILE="$_tmp/index" git update-index --add --cacheinfo "100644,$_blob,$_f"; then _changed=1
      else rm -rf "$_tmp"; return 1; fi
    done
    IFS=$_ifs; set +f
    [ "$_changed" = 1 ] || continue
    if ! { _tree=$(GIT_INDEX_FILE="$_tmp/index" git write-tree) &&
           _cur=$(git log -1 --format=%B "$_c" |
                  GIT_AUTHOR_NAME=$(git log -1 --format=%an "$_c") GIT_AUTHOR_EMAIL=$(git log -1 --format=%ae "$_c") \
                  GIT_AUTHOR_DATE=$(git log -1 --format=%ad --date=raw "$_c") git commit-tree "$_tree" -p "$_cur"); }; then
      rm -rf "$_tmp"; return 1
    fi
  done
  rm -rf "$_tmp"
  printf '%s\n' "$_cur"
}

# retry_push: the push was rejected because origin/$DEF moved. Fetch, rebuild the pending notes on top of
# it (replay_notes) and push that; never a pull or a rebase in the work tree (with rebase.autoStash
# it stashed and restored other agents' edits, and two notes at once aborted each other's rebase). One
# retry at a time (a mkdir lock; one older than 2 minutes was left by a killed fric and is taken over).
# Local $DEF is never moved here (another agent could check it out or rebase it between a check and the
# move): it stays as it is (its notes are already upstream: the next fric skips them) and one line says
# how to update it. retry_push <source sha>: the commit the first push tried.
retry_push() {
  _lock="$(git rev-parse --git-common-dir)/fric-push.lock"; _n=0
  until mkdir "$_lock" 2>/dev/null; do
    _n=$((_n + 1)); [ "$_n" -le 60 ] || return 1
    if [ -n "$(find "$_lock" -maxdepth 0 -mmin +2 2>/dev/null)" ]; then rmdir "$_lock" 2>/dev/null || true
    else sleep 1; fi
  done
  _rc=0; retry_push_locked "$1" || _rc=1
  rmdir "$_lock" 2>/dev/null || true
  return $_rc
}
retry_push_locked() {
  _remote=$(git config "branch.$DEF.remote" || echo origin)
  # No FETCH_HEAD: a git pull running in the live checkout may be reading it.
  LC_ALL=C git fetch -q --no-write-fetch-head "$_remote" >> "$LOG" 2>&1 || return 1
  _up=$(git rev-parse -q --verify "$DEF@{u}^{commit}") || return 1
  pending_ok "$_up" "$1" || { echo "$(date '+%F %T') not pushed: $REASON" >> "$LOG"; return 1; }
  _new=$(replay_notes "$_up" "$1") || return 1
  if [ "$_new" != "$_up" ]; then push_default "$_new" >> "$LOG" 2>&1 || return 1; fi
  echo "fric: notes pushed on top of origin/$DEF; local $DEF was left as it is: update it with git pull on $DEF when its work tree is free." >&2
}

# push_file <message> <file>...: commit ONLY those files (no other half-done changes) on the default
# branch, in one commit, and push it.
push_file() {
  [ "$MODE" = repo ] || return 0   # local: a folder, no git
  _pmsg=$1; shift
  cd "$REPO"
  # Repo-relative paths: Git Bash leaves an absolute /tmp/... or /c/... path with [ ] in it unconverted, and
  # Windows git cannot open it. Literal pathspecs: see the top of this file.
  _n=$#; for _f in "$@"; do set -- "$@" "${_f#"$REPO"/}"; done; shift "$_n"
  if private && [ -z "$(local_email)" ]; then
    echo "fric: private machine and this repo has no email of its own: saved without a commit." >&2
    echo "      For fric to commit: git -C $(quoted "$REPO") config user.email <your personal email>" >&2
    return 0
  fi
  DEF=$(default_branch)
  if [ -n "$DEF" ] && [ "$(git symbolic-ref -q --short HEAD || true)" = "$DEF" ]; then
    git add -- "$@"
    if ! _cerr=$(git commit -q -m "$_pmsg" -- "$@" 2>&1); then
      echo "fric: the commit failed, so the change is saved but not committed: $(printf '%s' "$_cerr" | tr '\n' ' ' | cut -c1-200)" >&2
      return 1
    fi
  else
    commit_off_branch "$_pmsg" "$@" || return 1
  fi
  [ "$PUSH" != off ] || return 0
  if private; then
    # From the user's terminal: ask now. From an agent (no terminal): it stays pending and Claude
    # Code's start-up context reminds that there are notes to review.
    if [ -t 0 ]; then   # the answer is read from the user's terminal
      echo "Private machine: review it before pushing."
      ( review 0 ) || true
    else
      if [ -n "$REMOTE" ]; then echo "The note stays local; you will be asked (fric --review)."
      else echo "Private machine (only \"personal\" and \"server\" push on their own): the note stays local; you will be asked (fric --review)."; fi
    fi
    return 0
  fi
  remote_ok || return 0
  if [ -n "$REMOTE" ] && ! git rev-parse -q --verify "$DEF@{u}" >/dev/null 2>&1; then
    echo "fric: $DEF tracks no remote branch: the note is committed, not pushed. Once, in $REPO: git push -u origin $DEF" >&2
    return 0
  fi
  # Push in the background WITHOUT touching any work tree (no pull --rebase --autostash: it took away
  # and restored everyone's changes and deleted the agent-log file).
  # Only pushes if ALL pending commits are fric notes: never publishes unreviewed work.
  # If the remote is ahead (rejected as non-fast-forward), retry_push rebuilds the notes on top of it
  # without touching the tree and pushes once more; if that fails too (or the push failed for another
  # reason) one line on stderr says the notes are committed locally and how to push them.
  (
    mkdir -p "$(dirname "$LOG")" 2>/dev/null || true  # without the folder, the >> to the log failed and nothing was pushed
    # Resolved once: what pending_ok checks is exactly what is pushed (by sha).
    up=$(git rev-parse -q --verify "$DEF@{u}^{commit}" 2>/dev/null) || exit 0
    src=$(git rev-parse -q --verify "refs/heads/$DEF^{commit}" 2>/dev/null) || exit 0
    [ "$up" != "$src" ] || exit 0
    pending_ok "$up" "$src" || { echo "$(date '+%F %T') not pushed: $REASON" >> "$LOG"; exit 0; }
    out=$(push_default "$src" 2>&1) && exit 0
    printf '%s\n' "$out" >> "$LOG"
    case $out in
      *"[rejected]"*"(fetch first)"*|*"[rejected]"*"(non-fast-forward)"*) retry_push "$src" && exit 0 ;;
    esac
    echo "$(date '+%F %T') push failed" >> "$LOG"
    remote_ok || exit 0   # never the advice below: it would push to that other place
    echo "fric: push failed: the notes are committed locally on $DEF, not pushed. Push them on $DEF with: git pull --rebase && git push   (log: $LOG)" >&2
  ) &
}

case "${1:-}" in
  --machine)
    [ -n "${2:-}" ] || { echo "usage: fric --machine <name>   (the name of this computer in the notes, e.g. laptop)" >&2; exit 2; }
    mkdir -p "$CONF_DIR"; printf '%s\n' "$2" > "$MACHINE_FILE"; echo "Machine: $2"
    where; say_mode
    exit 0 ;;
  machine)
    # Alone, the question our texts name; followed by more words, a note like any other.
    if [ $# -eq 1 ]; then
      [ -s "$MACHINE_FILE" ] || { echo "This computer has no name yet: fric --machine <name>" >&2; exit 1; }
      machine; exit 0
    fi ;;
  --mode)
    shift
    [ $# -gt 0 ] || { where; say_mode; exit 0; }
    [ $# -le 3 ] || usage
    "$PY" -I "$CODE/scripts/preferences.py" mode "$@" || exit 1
    where; say_mode
    if [ -n "$REMOTE" ]; then cd "$REPO"; DEF=$(default_branch); remote_ok || true; fi
    exit 0 ;;
esac

case "${1:-}" in -h|--help) ;; *) recording ;; esac

case "${1:-}" in
  --review) if [ "${2:-}" = --push ]; then review 1; else review 0; fi; exit 0 ;;
  --push) review 1; exit 0 ;;
  --resolve|--cause)
    # fric --resolve <id…> "how": every argument but the last is an id (retro.py checks each one), the last is how.
    # fric --cause <cause> <id…>. Either way: one commit with every file written (one per machine).
    _op=$1; shift
    if [ "$_op" = --resolve ]; then
      [ $# -ge 2 ] || { echo "usage: fric --resolve <id…> \"how it was resolved (commit, decision…)\"   (ids come from my-retro)" >&2; exit 2; }
      ids=""
      while [ $# -gt 1 ]; do
        case $1 in *[!0-9a-f]*|'') echo "fric: invalid id: $1 (6 hex characters, the ones in my-retro; the reason goes last, in quotes)" >&2; exit 2 ;; esac
        ids="${ids:+$ids }$1"; shift
      done
      mask "$1"; [ "$NMASKED" -gt 0 ] && echo "fric: for privacy I masked $NMASKED word(s): $MASKED" >&2
      # shellcheck disable=SC2086  # ids: hex words only (checked above)
      out=$("$PY" -I "$CODE/scripts/retro.py" resolve $ids "$MASKED") || exit 1
      what="resolved $ids"
    else
      [ $# -ge 2 ] || { echo "usage: fric --cause <cause> <id…>   (a short kebab-case slug, e.g. node-path-wsl; ids come from my-retro)" >&2; exit 2; }
      out=$("$PY" -I "$CODE/scripts/retro.py" cause "$@") || exit 1
      _c=$1; shift; ids=$*
      what="cause $_c for $ids"
    fi
    # One path per line. Native Windows: Python gives C:\…; push_file needs them in the same form as $REPO
    # (/c/… or /tmp/…), and Python may end the lines with \r\n.
    set --
    _nl='
'
    _ifs=$IFS; IFS=$_nl; set -f   # a path is one line: no word splitting on spaces, no glob expansion ([x] in a name)
    for file in $(printf '%s\n' "$out" | tr -d '\r'); do
      case "$file" in [A-Za-z]:[\\/]*) command -v cygpath >/dev/null 2>&1 && file=$(cygpath -u "$file") ;; esac
      set -- "$@" "$file"
    done
    IFS=$_ifs; set +f
    [ $# -gt 0 ] || exit 1
    echo "Recorded $what ($*)"
    FRIC_IDS=$ids
    push_file "fric($(basename "$(dirname "$1")")): $(printf '%s' "$what" | LC_ALL=C.UTF-8 sed 's/^\(.\{60\}\).*/\1…/')" "$@" || exit 1
    exit 0 ;;
  --mark-retro)
    # my-retro mark writes retros.md (and commits the agent log and, on personal, the peer log); fric commits retros.md like a note.
    "$PY" -I "$CODE/scripts/retro.py" record-mark || exit 1
    [ -s "$MACHINE_FILE" ] || exit 0
    push_file "fric($(machine)): retro mark $(date '+%Y-%m-%d %H:%M')" "$ROOT/$(machine)/retros.md" || true
    exit 0 ;;
  -h|--help) help; exit 0 ;;
esac

type=note
if [ "${1:-}" = "-t" ]; then
  [ $# -ge 2 ] || usage
  type=$2; shift 2
  case "$type" in missing|annoying|slow|unneeded|good|note) ;; *) echo "invalid type: $type (missing annoying slow unneeded good note)" >&2; exit 2;; esac
fi
# An unknown option is an error, not a note (fric --count once recorded "--count"); `--` ends the options,
# for a note that starts with -.
case "${1:-}" in
  --) shift ;;
  -?*) echo "fric: unknown option: $1 (fric -h; to start a note with -, put -- first)" >&2; exit 2 ;;
esac
note=$*
[ -n "$note" ] || usage
[ -s "$MACHINE_FILE" ] || { echo "fric: this computer has no name for its notes yet: nothing recorded. Give it one, once: fric --machine laptop (or the name you like)" >&2; exit 2; }
mach=$(machine)

# One line, without paths, URLs or emails.
mask "$note"
note_1l=$MASKED
[ -n "$note_1l" ] || usage
if [ "$NMASKED" -gt 0 ]; then
  echo "fric: for privacy I masked $NMASKED word(s) that looked like a path, URL or email:" >&2
  echo "      $note_1l" >&2
  echo "      (only relative paths of this repo are kept; if something is wrong, rewrite the note)" >&2
fi

# Context without sensitive data.
# shellcheck disable=SC2015  # intended: herdr-app is also the fallback when herdr-window fails
layout=$( { command -v herdr-window >/dev/null 2>&1 && herdr-window status || herdr-app status; } 2>/dev/null | tr -d "\r" | sed -n 's/.*"layout": *"\([^"]*\)".*/\1/p' | head -1)
agents=$(hc ls --json 2>/dev/null | tr ',' '\n' | sed -n 's/.*"status": *"\([a-z]*\)".*/\1/p' | sort | uniq -c | awk '{printf "%s%s %s", sep, $1, $2; sep=", "}')
# Who wrote it: user, main or child:<role prefix>; never a name.
src=$("$PY" -I "$CODE/scripts/agent_log.py" --src 2>/dev/null | tr -d '\r')
case $src in user|main|child:[a-z#]*) ;; *) src=user ;; esac
# shellcheck disable=SC2018,SC2019  # uname -s is ASCII
ctx="src=$src; layout=${layout:-no-window}; agents=${agents:-0}; $(uname -s | tr 'A-Z' 'a-z')"

dir="$ROOT/$mach"; file="$dir/frictions.md"
mkdir -p "$dir"
# shellcheck disable=SC2016  # literal backticks (Markdown)
[ -f "$file" ] || printf '# Frictions · %s\n\nFormat: `date · [type] · note · (context)`. Written by `fric`.\n\n' "$mach" > "$file"
printf '%s · [%s] · %s · (%s)\n' "$(date '+%Y-%m-%d %H:%M')" "$type" "$note_1l" "$ctx" >> "$file"
echo "Recorded in $file"

push_file "fric($mach): $(printf '%s' "$note_1l" | LC_ALL=C.UTF-8 sed 's/^\(.\{60\}\).*/\1/')" "$file" || true   # the note is saved; push_file said why it is not committed
