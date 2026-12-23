#!/bin/sh
# my-name launcher (scripts/my_name.py): link.sh links it into ~/.local/bin; link.ps1 writes a launcher that runs it with Git Bash.
here=$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")
# Git Bash gives a program of Windows a path with ' ; or [ as it is, /c/...: C:/... it can open.
case "$here" in *[\'\;\[]*) here=$(cygpath -m "$here" 2>/dev/null || printf '%s' "$here") ;; esac
exec "${MY_HERDR_PYTHON:-python3}" -I "$here/my_name.py" "$@"
