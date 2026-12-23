#!/bin/sh
# Makes `sudo` ask for the password in a small window when there is no terminal
# (for example, with `!sudo …` from Claude Code or when an agent runs sudo).
# sudo uses the "askpass" automatically if there is no terminal, there is a display
# (DISPLAY) and it is configured in /etc/sudo.conf.
#
# Run it ONCE per machine, from a normal terminal (it asks for the password there):
#   ./scripts/setup-askpass.sh
#
# Linux/WSL with a graphical display (WSLg) only. Not for the server (no display).
set -eu
ASKPASS=/usr/lib/openssh/gnome-ssh-askpass

[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || { echo "No graphical display (DISPLAY): this does not work on this machine." >&2; exit 1; }

if [ ! -x "$ASKPASS" ]; then
  echo "Installing ssh-askpass-gnome…"
  sudo apt-get install -y ssh-askpass-gnome
fi

if grep -Eq '^[[:space:]]*Path[[:space:]]+askpass' /etc/sudo.conf 2>/dev/null; then
  echo "/etc/sudo.conf already has an askpass configured:"
  grep -E '^[[:space:]]*Path[[:space:]]+askpass' /etc/sudo.conf
else
  echo "Path askpass $ASKPASS" | sudo tee -a /etc/sudo.conf >/dev/null
  echo "Added to /etc/sudo.conf: Path askpass $ASKPASS"
fi

echo "Done. Try it from Claude Code:  !sudo -k && sudo true"
