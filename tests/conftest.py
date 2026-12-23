"""pytest setup shared by every test file."""
import os

# Native Windows: Python programs started by the tests print UTF-8, as on Linux (the default there is the
# ANSI code page, and "·" or "‹masked›" would not match).
if os.name == "nt":
    os.environ.setdefault("PYTHONUTF8", "1")
