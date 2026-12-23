# shellcheck shell=sh
# Sourced by spawn-child.sh and issue.sh: node for their Claude children.
# hc run starts a child with herdr-core's PATH, which in WSL has no node when it only comes from nvm (loaded by
# ~/.zshrc, interactive shells only), even when the caller's own PATH has it (a main session's interactive zsh).
# node_dir prints nvm's node folder: $NVM_BIN (only an absolute path), then the newest ~/.nvm/versions/node/*/bin (the nvm part of
# find_node() in tests/run.py); nothing without nvm or on native Windows (node is on PATH there, and sh is not on
# the core's PATH). The caller then puts
#   sh -c "$NODE_WRAP" sh <dir>
# in front of the child's command: it appends <dir> at the end of the PATH the core gives (so nothing already on
# it, such as claude or env, is shadowed), only if node is not already there, and execs the command (no copy of the caller's PATH or other environment).
# shellcheck disable=SC2016,SC2034  # expanded by the sh -c it is given to; used by the scripts that source this file
NODE_WRAP='command -v node >/dev/null 2>&1 || PATH=$PATH:$1; shift; exec "$@"'
node_dir() {
  case "$(uname -s 2>/dev/null)" in MINGW*|MSYS*|CYGWIN*) return 0 ;; esac
  case "${NVM_BIN:-}" in
    /*) if [ -x "$NVM_BIN/node" ]; then printf '%s\n' "$NVM_BIN"; return 0; fi ;;
  esac
  # Newest first by version number (v22.18.0 > v9.11.2): "22 18 0 <dir>", sorted numerically.
  for d in "$HOME"/.nvm/versions/node/*/bin; do
    [ -x "$d/node" ] || continue
    v=${d%/bin}; v=${v##*/}; v=${v#v}
    printf '%s %s\n' "$(printf '%s' "$v" | tr -c '0-9\n' ' ' | awk '{print ($1+0) " " ($2+0) " " ($3+0)}')" "$d"
  done | sort -k1,1n -k2,2n -k3,3n | tail -n 1 | cut -d' ' -f4-
}
