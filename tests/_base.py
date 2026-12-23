"""The commit the hooks are compared with, for the tests that check a branch against the default one."""
import os, subprocess

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args, repo=REPO):
    """git's output, or None if it fails."""
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8", timeout=30,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def base_commit(repo=REPO):
    """(commit, ""): the merge base with the default branch; or (None, why there is nothing to compare with).
    When HEAD is that commit and claude/hooks has no change on disk, both sides are the same files: a green there
    (a one-commit copy, or main itself) would prove nothing. Edits not committed yet are compared."""
    base = (git("merge-base", "HEAD", "origin/main", repo=repo) or git("merge-base", "HEAD", "main", repo=repo) or "").strip()
    if not base:
        return None, "no origin/main or main to compare with (a shallow or detached clone)"
    head, changes = git("rev-parse", "HEAD", repo=repo), git("status", "--porcelain", "--", "claude/hooks", repo=repo)
    if head and head.strip() == base and changes == "":
        return None, "the hooks are the base commit's own: comparing them with themselves proves nothing"
    return base, ""
