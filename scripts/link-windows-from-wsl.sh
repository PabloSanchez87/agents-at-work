#!/bin/sh
# WSL only: links this repo's configuration (mods, layouts, themes, keys.json) into the
# herdr app folder for WINDOWS (%USERPROFILE%\.config\herdr-app), with Windows symbolic links that
# point to the repo inside WSL (\\wsl.localhost\<distro>\…).
# That way the Windows app in WSL mode (herdr 0.1.19+) uses exactly the same mods as the Linux app,
# with no second copy. Needs Windows "developer mode" (mklink without admin).
# Safe to repeat. The first time it saves the Windows keys.json as *.before-my-herdr (or -2, -3… if there is one).
# settings.json is COPIED, not linked (it is the machine's: zoom, sounds), with "wsl" = this distro;
# an old link to the repo becomes a copy; an existing file of its own is left alone.
# Which mods: the ones installed, as scripts/link.sh left them (scripts/modules.py rows): run that one first. The link
# of a mod whose module the person turned off goes, if it points into this checkout; one that nobody chose stays.
# herdr's + menu: with a second Claude account (~/.config/my-herdr/second-profile), --add also merges the
# "Claude Code (<its name>)" entry (my-claude, run in the distro) into that folder's programs.json
# (never linked: a file of the Windows machine), keeping every other entry; without one, or with the accounts module
# off, that entry is removed. --unlink removes only that entry.
#
#   ./scripts/link-windows-from-wsl.sh [--add] [--prune] | --unlink
#     --add     link this repo's files (same names as link.sh)
#     --prune   remove the old (mi-herdr) mod and layout names, only symbolic links whose target is
#               inside a \mi-herdr\ folder; anything else is left alone
#     no flag   both, one after the other
#     --unlink  remove only the symbolic links that point into THIS checkout (called by unlink.sh); the copies
#               (themes, settings.json) go if the record of what is installed has them and nobody changed them
set -eu
add=0; prune=0; unlink=0
for a in "$@"; do
  case "$a" in
    --add) add=1 ;;
    --prune) prune=1 ;;
    --unlink) unlink=1 ;;
    -h|--help) sed -n '2,/^set -eu/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    *) echo "link-windows-from-wsl.sh: unknown option: $a" >&2; exit 2 ;;
  esac
done
[ "$unlink" = 0 ] || [ "$add$prune" = 00 ] || { echo "link-windows-from-wsl.sh: --unlink goes alone" >&2; exit 2; }
[ "$unlink" = 1 ] || [ "$add$prune" != 00 ] || { add=1; prune=1; }
grep -qi microsoft /proc/version 2>/dev/null || { echo "This only works inside WSL." >&2; exit 1; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
ROWS=""
if [ "$add" = 1 ]; then
  ROWS=$(python3 -I "$REPO/scripts/modules.py" rows) || { echo "link-windows-from-wsl.sh: nothing was changed: run scripts/link.sh first" >&2; exit 1; }
fi
TAB=$(printf '\t')
UNC=$(wslpath -w "$REPO")                        # \\wsl.localhost\Ubuntu-22.04\home\…\my-herdr
UNC_REAL=$(wslpath -w "$(readlink -f "$REPO")")  # the same, if the checkout was reached through a symlink
# shellcheck disable=SC2016  # PowerShell code
WINHOME=$(powershell.exe -NoProfile -Command '$env:USERPROFILE' | tr -d '\r')
[ -n "$WINHOME" ] || { echo "link-windows-from-wsl.sh: cannot reach Windows (powershell.exe)" >&2; exit 1; }
APPW="$WINHOME\\.config\\herdr-app"
TMPW=$(powershell.exe -NoProfile -Command '[IO.Path]::GetTempPath()' | tr -d '\r')
PS1="$(wslpath "$TMPW")my-herdr-link-$$.ps1"
SEED="$(wslpath "$TMPW")my-herdr-settings-$$.json"   # the repo's settings.json + "wsl": this distro
# This distro's name: WSL_DISTRO_NAME is not set in every shell (herdr's terminals lack it); the UNC path
# of the repo (\\wsl.localhost\<distro>\…) always carries it. Without it, settings.json is not touched.
# shellcheck disable=SC1003  # the cut delimiter is one backslash
DISTRO=${WSL_DISTRO_NAME:-$(printf '%s' "$UNC" | cut -d'\' -f4)}
# Old mod names (the same list is in link.sh; a test keeps them equal).
OLD_MODS="archivos archivos-menu archivos-prompt editar visor mi-espacios mi-estado mi-fric mi-servicios mi-tabs mi-vigilar"

# shellcheck disable=SC2016  # the block writes PowerShell code
{
  echo '$ErrorActionPreference = "Stop"'
  # printf, not echo: dash's echo would turn the backslashes of these Windows paths into escapes.
  printf '$app = %s\n' "'$APPW'"
  printf '$own = @(%s, %s)\n' "'$UNC'" "'$UNC_REAL'"
  cat <<'EOF'
New-Item -ItemType Directory -Force (Join-Path $app 'mods'), (Join-Path $app 'layouts'), (Join-Path $app 'themes') | Out-Null
Push-Location $env:TEMP   # cmd does not accept a UNC current folder
# A link's target, comparable: Target may come as "UNC\wsl.localhost\…", "\\?\UNC\…",
# "\\wsl$\…" or with a trailing backslash; lowercased (Windows is case-insensitive).
function Norm($t) {
  $t = [string]($t | Select-Object -First 1)
  $t = $t -replace '^\\\\\?\\UNC\\', '\\' -replace '^UNC\\', '\\' -replace '^\\\\wsl\$\\', '\\wsl.localhost\'
  return $t.TrimEnd('\').ToLowerInvariant()
}
function Remove-Link($item) {
  if ($item.PSIsContainer) { cmd /c rmdir "$($item.FullName)" | Out-Null } else { Remove-Item $item.FullName -Force }
}
function Link-Item($dest, $src, $dir) {
  $item = Get-Item $dest -Force -ErrorAction SilentlyContinue
  if ($item -and $item.LinkType -eq 'SymbolicLink') {
    if ((Norm $item.Target) -eq (Norm $src)) { return }
    if ($dir) { cmd /c rmdir "$dest" | Out-Null } else { Remove-Item $dest -Force }
  } elseif ($item) {
    if ($dir) { Write-Warning "$dest exists and is not a link; leaving it alone"; return }
    # A name that nothing has: install.py --window works out the same one (installed.free).
    $back = "$dest.before-my-herdr"
    for ($n = 2; Test-Path -LiteralPath $back; $n++) { $back = "$dest.before-my-herdr-$n" }
    Copy-Item $dest $back; Remove-Item $dest -Force
    Write-Host "backup: $back"
  }
  if ($dir) { cmd /c mklink /D "$dest" "$src" | Out-Null } else { cmd /c mklink "$dest" "$src" | Out-Null }
  if (Test-Path $dest) { Write-Host "linked: $dest" } else { Write-Warning "could not link $dest (developer mode?)" }
}
# settings.json: the machine's own file. Replaces only a link (any target) or a missing file.
function Seed-Settings($dest, $seed) {
  $item = Get-Item $dest -Force -ErrorAction SilentlyContinue
  if ($item -and $item.LinkType -ne 'SymbolicLink') { return }
  Copy-Item $seed "$dest.tmp" -Force
  if ($item) { Remove-Item $dest -Force }
  Move-Item "$dest.tmp" $dest -Force; Write-Host "copied: $dest"
}
function Copy-Theme($dest, $src) {
  $item = Get-Item $dest -Force -ErrorAction SilentlyContinue
  if ($item -and $item.LinkType) { Remove-Item $dest -Force; $item = $null }
  if (-not $item -or (Get-FileHash $dest).Hash -ne (Get-FileHash $src).Hash) {
    Copy-Item $src $dest -Force; Write-Host "theme: $dest"
  }
}
# --prune: an old name goes only if it is a symbolic link into a \mi-herdr\ folder.
function Remove-OldLink($dest) {
  $item = Get-Item $dest -Force -ErrorAction SilentlyContinue
  if (-not $item) { return }
  if ($item.LinkType -ne 'SymbolicLink') { Write-Warning "$dest is not a link; leaving it alone"; return }
  if ((Norm $item.Target) -notlike '*\mi-herdr\*') { Write-Warning "$dest points to $($item.Target), not to a mi-herdr checkout; leaving it alone"; return }
  Remove-Link $item; Write-Host "removed old: $dest"
}
# A symbolic link goes only if its target is inside this checkout.
function Remove-OwnLink($item) {
  if (-not $item -or $item.LinkType -ne 'SymbolicLink') { return }
  $t = (Norm $item.Target) + '\'
  if (@($own | Where-Object { $t.StartsWith((Norm $_) + '\') }).Count -eq 0) { return }
  Remove-Link $item; Write-Host "unlinked: $($item.FullName)"
}
# --unlink: every one of the folder.
function Remove-OwnLinks($dir) {
  foreach ($item in @(Get-ChildItem -Force $dir -ErrorAction SilentlyContinue)) { Remove-OwnLink $item }
}
EOF
  if [ "$add" = 1 ]; then
    while IFS=$TAB read -r kind n src state; do
      case "$kind $state" in
        "mod on") printf "Link-Item (Join-Path \$app 'mods\\%s') '%s\\%s' \$true\n" "$n" "$UNC" "$(printf '%s' "$src" | sed 's,/,\\,g')" ;;
        "mod off") printf "Remove-OwnLink (Get-Item (Join-Path \$app 'mods\\%s') -Force -ErrorAction SilentlyContinue)\n" "$n" ;;
      esac
    done <<EOF
$ROWS
EOF
    for l in "$REPO"/herdr/layouts/*.json; do
      n=$(basename "$l"); printf "Link-Item (Join-Path \$app 'layouts\\%s') '%s\\herdr\\layouts\\%s' \$false\n" "$n" "$UNC" "$n"
    done
    # Themes: COPIED. The Windows app does not see a theme linked into WSL ("no theme", as in
    # https://github.com/herdrdev/herdr-app/issues/1551).
    for t in "$REPO"/herdr/themes/*.json; do
      n=$(basename "$t"); printf "Copy-Theme (Join-Path \$app 'themes\\%s') '%s'\n" "$n" "$UNC\\herdr\\themes\\$n"   # path as an argument: inside the format, \t would be a tab
    done
    if [ -z "$DISTRO" ]; then echo "WARNING: cannot tell this WSL distro's name; settings.json left as it is" >&2
    elif [ -f "$REPO/herdr/config/settings.json" ]; then python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); d["wsl"]=sys.argv[3] if sys.argv[3] else d.get("wsl"); d={k:v for k,v in d.items() if v is not None}; open(sys.argv[2],"w",encoding="utf-8").write(json.dumps(d,indent=2)+"\n")' "$REPO/herdr/config/settings.json" "$SEED" "$DISTRO"
      printf "Seed-Settings (Join-Path \$app 'settings.json') '%s'\n" "$(wslpath -w "$SEED")"
    fi
    for c in "$REPO"/herdr/config/*.json; do
      n=$(basename "$c"); [ "$n" = settings.json ] && continue
      printf "Link-Item (Join-Path \$app '%s') '%s\\herdr\\config\\%s' \$false\n" "$n" "$UNC" "$n"
    done
  fi
  if [ "$prune" = 1 ]; then
    for n in $OLD_MODS; do printf "Remove-OldLink (Join-Path \$app 'mods\\%s')\n" "$n"; done
    printf "Remove-OldLink (Join-Path \$app 'layouts\\mi.json')\n"
  fi
  if [ "$unlink" = 1 ]; then
    printf "Remove-OwnLinks \$app\nRemove-OwnLinks (Join-Path \$app 'mods')\nRemove-OwnLinks (Join-Path \$app 'layouts')\n"
  fi
  echo 'Pop-Location'
} > "$PS1"
# Output captured (not piped into tr) so PowerShell's exit code reaches the caller (unlink.sh).
rc=0
set -- powershell.exe -NoProfile -ExecutionPolicy Bypass -File "${TMPW}$(basename "$PS1")"
# install.py runs it, and writes down what could not be recognised there later: the copies, and what was there before.
[ "$unlink" = 0 ] || set -- --unlink "$@"
[ "$add$unlink" = 00 ] || set -- python3 -I "$REPO/scripts/install.py" --window "$(wslpath "$APPW" 2>/dev/null || true)" "$@"
out=$("$@" 2>&1) || rc=$?
[ -z "$out" ] || printf '%s\n' "$out" | tr -d '\r'
rm -f "$PS1" "$SEED"

# herdr's + menu entry in the Windows app folder's programs.json, written from WSL (/mnt/c/…) by the same
# helper as link.sh (scripts/claude_account.py): only with a second profile and the my-claude command on (with that
# module not chosen, "-", it stays as it is); --unlink removes only it.
second=$(python3 -I "$REPO/scripts/claude_account.py" profiles second 2>/dev/null || true)
my_claude=$(printf '%s\n' "$ROWS" | sed -n "s/^command${TAB}my-claude${TAB}.*${TAB}//p")
if { [ "$add" = 1 ] && ! { [ -n "$second" ] && [ "$my_claude" = - ]; }; } || [ "$unlink" = 1 ]; then
  menu_add=""
  [ "$my_claude" != on ] || menu_add=$second
  progs=$(wslpath "$APPW\\programs.json" 2>/dev/null || true)
  if [ -z "$progs" ]; then
    echo "link-windows-from-wsl.sh: warning: no WSL path for $APPW\\programs.json: + menu entry not updated" >&2
  else
    python3 -I - "$REPO" "$progs" "$menu_add" <<'PY' || echo "link-windows-from-wsl.sh: warning: could not update the Windows app's programs.json" >&2
import os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "scripts"))
import claude_account
claude_account.menu(sys.argv[2], add=bool(sys.argv[3]))
PY
  fi
fi
exit "$rc"
