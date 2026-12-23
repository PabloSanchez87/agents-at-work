#!/bin/sh
# my-version: review a new herdr version and adapt to it. The ecosystem moves very fast (a version
# almost daily): this is the fixed routine so we do not depend on remembering it. The procedure around
# it (the verdict, what to commit) is the my-version skill (claude/skills/my-version).
#
#   my-version            after installing: changelog since ours, refreshed reference (did the mod API
#                          or hc change?), checks and workarounds to review
#   my-version --pending  before installing: the notes of the app version herdr announced but has not
#                          installed yet, by platform, crossed with our contributions; core versions
#   my-version --status   one line per change (app or core installed, app available): the startup hook
#
# Our reference version is the one in reference/VERSIONS.txt (written by refresh-reference.sh).
# herdr-app (the window) and herdr-core (hc) are versioned apart: the app's notes exist before installing
# (update-notes-cache.md in the app folder); the core has none, its changes show in reference/herdr-core/.
set -eu
REPO=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
case "${1:-}" in -h|--help) sed -n '2,/^set -eu/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;; esac
HV="$REPO/scripts/herdr-window"
V="$REPO/reference/VERSIONS.txt"
PY=${MY_HERDR_PYTHON:-python3}

ver() { sed -n "s/^$1 \([0-9][0-9.]*\).*/\1/p" "$V" 2>/dev/null | head -1; }
app_ref=$(ver herdr-app); core_ref=$(ver hc)
app_now=$("$HV" --version 2>/dev/null | tr -d '\r' | sed -n 's/^herdr-app \([0-9][0-9.]*\).*/\1/p' | head -1)
core_now=$(hc --version 2>/dev/null | sed -n 's/^hc \([0-9][0-9.]*\).*/\1/p' | head -1)

# The app's folder: HERDR_APP_HOME wins (tests, my-try); in WSL the Windows app's when it has one (herdr-window
# prefers that window too), else ~/.config/herdr-app (on native Windows Git Bash's HOME is %USERPROFILE%).
# cmd.exe, not powershell.exe: ~60 ms against ~450 (--status runs inside the start-up hook's 4 s).
app_home() {
  if [ -n "${HERDR_APP_HOME:-}" ]; then printf '%s' "$HERDR_APP_HOME"; return; fi
  if [ "${HERDR_WINDOW:-}" != linux ] && { [ -e /proc/sys/fs/binfmt_misc/WSLInterop ] || [ -e /proc/sys/fs/binfmt_misc/WSLInterop-late ]; }; then
    cmd=$(command -v cmd.exe 2>/dev/null || printf '%s' "${MY_HERDR_WINDOWS_SYSTEM32:-/mnt/c/Windows/System32}/cmd.exe")
    up=$(cd /mnt/c 2>/dev/null && "$cmd" /d /c "echo %USERPROFILE%" 2>/dev/null | tr -d '\r')
    w=$(if [ -n "$up" ]; then wslpath "$up" 2>/dev/null; fi)
    if [ -n "$w" ] && [ -d "$w/.config/herdr-app" ]; then printf '%s/.config/herdr-app' "$w"; return; fi
  fi
  printf '%s/.config/herdr-app' "$HOME"
}
NOTES=""
notes_file() { [ -n "$NOTES" ] || NOTES="$(app_home)/update-notes-cache.md"; }

# newer A B: true if version A > version B (numeric, field by field).
newer() {
  awk -v a="$1" -v b="$2" 'BEGIN { n = split(a, x, "."); m = split(b, y, "."); k = n > m ? n : m
    for (i = 1; i <= k; i++) { if (x[i] + 0 > y[i] + 0) exit 0; if (x[i] + 0 < y[i] + 0) exit 1 } exit 1 }'
}

# The newest version in the app's notes if it is newer than the installed app (available, not installed).
pending_app() {
  [ -n "$app_now" ] || return 0
  notes_file
  [ -f "$NOTES" ] || return 0
  top=$(awk '/^## \[[0-9]/ { v = $0; sub(/^## \[/, "", v); sub(/[^0-9.].*/, "", v); print v; exit }' "$NOTES")
  if [ -n "$top" ] && newer "$top" "$app_now"; then printf '%s' "$top"; fi
}

# notes_between LO HI: the notes of every version above LO and up to HI, grouped by platform. A note for one
# platform carries "<!-- only <os> -->" alone on the line after it (any case, may be indented); images and other comments are left out.
notes_between() {
  tr -d '\r' < "$NOTES" | awk -v lo="$1" -v hi="$2" '
    function gt(a, b,   x, y, n, m, k, i) { n = split(a, x, "."); m = split(b, y, "."); k = n > m ? n : m
      for (i = 1; i <= k; i++) { if (x[i] + 0 > y[i] + 0) return 1; if (x[i] + 0 < y[i] + 0) return 0 } return 0 }
    function flush() {
      if (item == "") { os = ""; return }
      if (os == "") all = all item "\n"
      else if (index(os, "windows")) win = win item "\n"
      else if (index(os, "linux")) lin = lin item "\n"
      else skipped++
      item = ""; os = ""
    }
    /^## \[/ { flush(); v = $0; sub(/^## \[/, "", v); sub(/[^0-9.].*/, "", v); keep = gt(v, lo) && !gt(v, hi); ver = v; sec = ""; next }
    !keep { next }
    /^### / { flush(); sec = substr($0, 5); next }
    /^[ \t]*!\[/ { next }
    tolower($0) ~ /^[ \t]*<!-- *only [a-z, ]*-->[ \t]*$/ { if (item == "") next; o = tolower($0); sub(/^[ \t]*<!-- *only */, "", o); sub(/ *-->.*/, "", o); os = o; next }
    /^<!--/ || /^# / { next }
    /^- / { flush(); item = "  [" ver "" (sec == "" ? "" : " " sec) "] " substr($0, 3); next }
    /^[ \t]*$/ { next }
    { l = $0; sub(/^[ \t]+/, "", l); if (item != "") item = item "\n    " l }
    END {
      flush()
      if (win != "") printf "Windows only (also the app of a computer on WSL):\n%s", win
      if (all != "") printf "All platforms:\n%s", all
      if (lin != "") printf "Linux only (my-try test windows in WSL):\n%s", lin
      if (skipped) printf "(%d note%s for other platforms only, skipped)\n", skipped, skipped == 1 ? "" : "s"
    }'
}

# contributions_in TEXT: lines of docs/aportes/aportes.tsv (herdr-app) whose number the text names as #N.
contributions_in() {
  [ -f "$REPO/docs/aportes/aportes.tsv" ] || return 0    # it is optional: the public edition has none
  nums=$(printf '%s\n' "$1" | grep -o '#[0-9][0-9]*' | tr -d '#' | tr '\n' ' ')
  [ -n "$nums" ] || return 0
  awk -F '\t' -v nums=" $nums" '!/^#/ && $1 == "herdrdev/herdr-app" && index(nums, " " $2 " ") {
    printf "  ✔ #%s (%s, %s): %s\n", $2, $3, $4, $5; if ($6 != "" && $6 != "—") printf "    when it closes: %s\n", $6 }' "$REPO/docs/aportes/aportes.tsv"
}

# The cores: this machine's, the reference's and each linked machine's (hc machine ls).
core_report() {
  echo "Core (herdr-core, hc): here ${core_now:-?} · reference ${core_ref:-?}"
  hc machine ls --json 2>/dev/null | "$PY" -I -c '
import json, sys
sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # native Windows: a pipe is cp1252 and -I ignores PYTHONUTF8
try: d = json.load(sys.stdin)
except Exception: sys.exit(0)
for m in d.get("machines") or []:
    print("  %s: %s (%s)" % (m.get("name") or m.get("host") or "?", m.get("version") or "?", m.get("state") or "?"))
    v, here = m.get("version"), sys.argv[1]
    if m.get("state") == "connected" and v and here and v != here:
        num = lambda s: [int(p) if p.isdigit() else 0 for p in s.split(".")]
        older = "this machine" if num(here) < num(v) else (m.get("name") or "?")
        print("  ⚠ %s runs another core than this machine (%s here): the older one is on %s; the user decides when to update it" % (m.get("name") or "?", here, older))
' "${core_now:-}" 2>/dev/null || true
}

if [ "${1:-}" = --status ]; then
  [ -n "$app_now$core_now" ] || exit 0
  if [ -n "$app_now" ] && [ "$app_now" != "$app_ref" ]; then echo "herdr-app changed: $app_ref → $app_now (installed)"; fi
  if [ -n "$core_now" ] && [ "$core_now" != "$core_ref" ]; then echo "hc changed: $core_ref → $core_now (installed)"; fi
  p=$(pending_app)
  if [ -n "$p" ]; then echo "herdr-app $p available, not installed (this machine runs $app_now)"; fi
  exit 0
fi

if [ "${1:-}" = --pending ]; then
  notes_file
  echo "App (herdr-app): installed ${app_now:-? (no window answered)} · reference ${app_ref:-?}"
  p=$(pending_app)
  if [ -z "$app_now" ]; then
    echo "? Cannot tell whether an app update is waiting: no herdr window answered with its version."
  elif [ -z "$p" ]; then
    if [ -f "$NOTES" ]; then echo "✔ No app update waiting."; else echo "(no local changelog in $NOTES)"; fi
  else
    echo "⚠ herdr-app $p is available and not installed. Its notes since $app_now:"
    echo
    txt=$(notes_between "$app_now" "$p")
    if [ -n "$txt" ]; then printf '%s\n' "$txt"; else echo "(could not parse the notes: read $NOTES)"; fi
    echo
    c=$(contributions_in "$txt")
    if [ -n "$c" ]; then echo "Our contributions these notes name (docs/aportes/aportes.tsv):"; printf '%s\n' "$c"
    elif [ -f "$REPO/docs/aportes/aportes.tsv" ]; then echo "None of our contributions is named in these notes (scripts/contributions.sh for their state)."; fi
  fi
  echo
  core_report
  echo "  The core has no notes before installing: its changes show after it updates, in my-version (reference/herdr-core/)."
  exit 0
fi

echo "Reference: herdr-app $app_ref · hc $core_ref"
echo "Installed: herdr-app ${app_now:-?} · hc ${core_now:-?}"
if [ "${app_now:-$app_ref}" = "$app_ref" ] && [ "${core_now:-$core_ref}" = "$core_ref" ]; then
  p=$(pending_app)
  if [ -n "$p" ]; then echo "✔ Installed versions are reviewed. herdr-app $p is available, not installed: my-version --pending"
  else echo "✔ Up to date: nothing to review."; fi
  exit 0
fi
echo; core_report

# 1. Changelog since our version (the app keeps it in its folder), by platform.
echo; echo "== 1. App changes since $app_ref (read them looking for: fixes for what we reported, mods or shortcuts herdr now ships, changes in mods/hc)"
if [ "${app_now:-$app_ref}" = "$app_ref" ]; then
  echo "(the app did not change: only the core did)"
elif notes_file; [ -f "$NOTES" ]; then
  txt=$(notes_between "$app_ref" "$app_now")
  printf '%s\n' "$txt" | head -120
  contributions_in "$txt"
else
  echo "(no local changelog in $NOTES)"
fi

# 2. New reference and whether the API changed.
echo; echo "== 2. Reference (reference/)"
"$REPO/scripts/refresh-reference.sh" >/dev/null || echo "✘ refresh-reference.sh failed"
cd "$REPO"
git --no-pager diff --stat -- reference/ | tail -8
echo "App:"
for f in reference/herdr-app/herdr.d.ts reference/herdr-app/gpui-kit.d.ts reference/herdr-app/commands.txt reference/herdr-app/AGENTS.md reference/herdr-app/skill.md; do
  git diff --quiet -- "$f" 2>/dev/null || echo "⚠ $f changed: review the API our mods and scripts use (git diff $f)"
done
echo "Core:"
for f in reference/herdr-core/schema.openrpc.json reference/herdr-core/help.txt reference/herdr-core/skill.md reference/herdr-core/help; do
  git diff --quiet -- "$f" 2>/dev/null || echo "⚠ $f changed: review the hc commands, flags and protocol our scripts and hooks use (git diff $f)"
done
if [ -n "$(git status --porcelain -- reference/herdr-core/help 2>/dev/null | grep '^??' || true)" ]; then echo "⚠ new hc subcommands: git status reference/herdr-core/help"; fi

# 3. That nothing broke.
echo; echo "== 3. Checks"
# Services (my-tabs/services.js) relies on terminals() fields herdr does not document in herdr.d.ts:
# the terminal's pid, its program's pid, its parent and its space label. If they go away, the panel
# stops assigning. The label is looked up through the parents: a sub-agent (`hc run --bg`) does not carry it.
if [ -n "${HC_TERMINAL_ID:-}" ]; then
  "${MY_HERDR_PYTHON:-python3}" -I -c '
import json, subprocess, sys
sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # native Windows: a pipe is cp1252 and -I ignores PYTHONUTF8
def get(t):
    try: return json.loads(subprocess.run(["hc", "get", t, "--json"], capture_output=True, text=True, timeout=10).stdout)
    except Exception: return {}
d = get(sys.argv[1]); missing = []
if not d.get("pid"): missing.append("pid")
if not (d.get("foreground") or {}).get("pid"): missing.append("foreground.pid")
if "parent" not in d: missing.append("parent")
x, label = d, None
for _ in range(8):
    label = (x.get("labels") or {}).get("herdr.space")
    if label or not x.get("parent"): break
    x = get(x["parent"])
if not label: missing.append("labels.herdr.space")
print("⚠ hc get no longer returns " + ", ".join(missing) + ": Services (my-tabs/services.js) will not be able to assign ports to spaces" if missing
      else "✔ hc get still returns pid, foreground.pid, parent and the herdr.space label (Services)")' "$HC_TERMINAL_ID" || echo "(could not check the hc get fields)"
fi
"$REPO/scripts/check.sh" 2>&1 | tail -2
if ! command -v flock >/dev/null 2>&1; then
  echo "(no flock here, e.g. native Windows: reload and Files self-test skipped; reload the window by hand)"
elif "$HV" status >/dev/null 2>&1; then
  flock /tmp/my-herdr-window.lock sh -c "'$REPO/scripts/reload.sh' | tail -2; '$REPO/scripts/selftest.sh' 2>&1 | tail -1" || true
else
  echo "(no window: reload and Files self-test pending)"
fi

# 4. Workarounds that may no longer be needed: what we reported to herdr and what to remove when it closes.
echo; echo "== 4. Contributions and workarounds (if something closed, remove the workaround on its line)"
"$REPO/scripts/contributions.sh" 2>/dev/null || echo "(contributions.sh needs gh)"
# herdr mods we copied (herdr/upstream/mods/<x> = the original we started from): did herdr change it?
notes_file; APP=${NOTES%/update-notes-cache.md}
for u in "$REPO"/herdr/upstream/mods/spaces "$REPO"/herdr/upstream/mods/workspace-status "$REPO"/herdr/upstream/mods/agents; do
  n=$(basename "$u")
  if [ -f "$APP/mods/$n/main.js" ] && [ "$(tr -d '\r' < "$APP/mods/$n/main.js" | cksum)" != "$(tr -d '\r' < "$u/main.js" | cksum)" ]; then   # without \r: Windows stores CRLF, git LF
    echo "⚠ herdr changed mods/$n: review what to bring into our copy (diff herdr/upstream/mods/$n/main.js \"$APP/mods/$n/main.js\") and update herdr/upstream/mods/$n"
  fi
done

echo; echo "When done (my-version skill): the first machine to finish opens the PR of reference/ (\"herdr reference: app $app_now, hc $core_now\"), any other compares its own diff; if something was adapted, a line in the repo's record of decisions."
