#!/usr/bin/env python3
"""Retired: fric_auto no longer records anything. This no-op stays for one cycle so that a session whose
settings still name it (between a git pull and scripts/link.sh / link.ps1, whose remove.hooks drops the hook) does
not fail on a missing file. A later PR deletes it."""
import sys

sys.exit(0)
