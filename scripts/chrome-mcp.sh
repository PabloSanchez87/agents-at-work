#!/usr/bin/env bash
# Chrome DevTools MCP for Claude Code on WSL: run by the Windows Node, which opens the Windows Chrome
# with a temporary profile (--isolated: none of your sessions or cookies, deleted on close).
# Claude talks to it over stdio through WSL interop, so the NAT network does not affect it.
# The Claude in Chrome extension does not work on WSL; on native Windows, use that one (claude --chrome).
# Registration (once per machine): claude mcp add -s user chrome -- ~/my-herdr/scripts/chrome-mcp.sh
set -euo pipefail
VERSION=1.15.0   # pinned on purpose: bump it by hand after reading its changelog
# --no-page-id-routing: each Claude session launches its own Chrome, so no pageId is needed on each tool.
# Screenshots: no filePath (the server runs on Windows and cannot write to WSL paths; Claude saves the image).
# cmd.exe warns (on stdout) if it starts in a \\wsl.localhost path; from /mnt/c there is no warning.
cd /mnt/c
exec cmd.exe /d /c npx -y "chrome-devtools-mcp@$VERSION" \
  --isolated \
  --no-usage-statistics \
  --no-performance-crux \
  --idleTimeout 30m \
  --screenshotMaxWidth 1280 \
  --no-page-id-routing \
  "$@"
