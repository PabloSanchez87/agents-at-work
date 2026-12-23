#!/bin/sh
# WSL only: creates a "Herdr (WSL)" shortcut in the Windows Start menu that opens this distro's
# herdr app without any terminal (wslg.exe), with the app's messages in ~/.cache/herdr-app.log.
# Then: right-click it → "Pin to taskbar".
# Safe to repeat: it recreates the shortcut.
#   ./scripts/wsl-shortcut.sh
set -eu
grep -qi microsoft /proc/version 2>/dev/null || { echo "This only works inside WSL." >&2; exit 1; }
distro=${WSL_DISTRO_NAME:-$(wslpath -w / | sed 's|^\\\\wsl[^\\]*\\||; s|\\.*||')}
[ -n "$distro" ] || { echo "Cannot tell the name of this WSL distro." >&2; exit 1; }
app=$(command -v herdr-app) || { echo "herdr-app is not on the PATH." >&2; exit 1; }

ps() { powershell.exe -NoProfile -NonInteractive -Command "$1" | tr -d '\r'; }
# shellcheck disable=SC2016  # PowerShell code
wslg=$(ps '$p = Join-Path $env:ProgramFiles "WSL\wslg.exe"; if (Test-Path $p) { $p } else { (Get-Command wslg.exe -ErrorAction SilentlyContinue).Source }')
[ -n "$wslg" ] || { echo "wslg.exe not found (WSL too old: update it with 'wsl --update')." >&2; exit 1; }
# Icon: the herdr Windows app's if installed; otherwise WSL's.
# shellcheck disable=SC2016  # PowerShell code
icon=$(ps '$p = Join-Path $env:LOCALAPPDATA "Programs\herdr-app\herdr-app.exe"; if (Test-Path $p) { "$p,0" } else { "'"$wslg"',0" }')

# bash -lc: login environment (PATH, etc.), as when opening it from a terminal.
args="-d $distro --cd ~ -- bash -lc \"mkdir -p ~/.cache; exec $app >> ~/.cache/herdr-app.log 2>&1\""

ps "
\$lnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'Herdr (WSL).lnk'
\$s = (New-Object -ComObject WScript.Shell).CreateShortcut(\$lnk)
\$s.TargetPath = '$wslg'
\$s.Arguments = '$(printf '%s' "$args" | sed "s/'/''/g")'
\$s.IconLocation = '$icon'
\$s.Description = 'Herdr inside WSL ($distro)'
\$s.WindowStyle = 7
\$s.Save()
Write-Output \$lnk
"
echo "Done: find it in Start as \"Herdr (WSL)\" → right-click → Pin to taskbar."
