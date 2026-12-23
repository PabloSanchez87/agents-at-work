"""Slots in use against the cap of 4 agents per coordinator (herdr skill).

A slot is held by each live agent child of the coordinator (its "agent" in hc ls --json is an agent
program per claude/hooks/hc_common.py; a labelled dev server, test runner or my-try window holds none) and by each open pull request of the repository
(drafts too): a slot frees when the PR is merged or closed, not when its agent says DONE. An issue child
(named issue-<n> by issue.sh) and its own PR (branch issue-<n>[-…]) hold one slot, not two. Short-lived reviewers
are exempt: a child that works in its own folder under ~/.cache/my-herdr/agents/<name> (spawn-child's
--ref worktree or --agent=codex clone) reviews a PR that already holds a slot.

    hc ls --json --label my.owner=<coordinator> | agent_slots.py <open PRs>
<open PRs> is the output of `gh pr list --state open --json headRefName` in the repository, empty when it is
not on GitHub, or FAILED when gh failed. It prints "<used> <children> <prs>" and fails open: what cannot be
read counts as 0 (a gh failure is said on stderr). The callers (issue.sh, spawn-child.sh) run hc and gh
themselves, so that a fake hc or gh in the tests works on native Windows too.
"""
import json, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "claude", "hooks"))
import hc_common  # noqa: E402

AGENTS = os.path.join(os.path.expanduser("~"), ".cache", "my-herdr", "agents")


def norm(p):
    return os.path.normcase(os.path.realpath(p))


def children(listing):
    """(live children that hold a slot, the issue numbers among them) from hc ls --json."""
    try:
        terms = json.loads(listing or "{}").get("terminals") or []
    except (ValueError, AttributeError):
        terms = []
    count, issues = 0, set()
    for t in terms:
        if not isinstance(t, dict) or t.get("state") != "live":
            continue
        if not hc_common.is_agent(t.get("agent")):
            continue   # not an agent (a dev server, a test runner, a my-try window): no slot
        name, cwd = t.get("name") or "", t.get("cwd")
        if name and isinstance(cwd, str) and norm(cwd) == norm(os.path.join(AGENTS, name)):
            continue   # a reviewer in its own --ref worktree or Codex clone
        count += 1
        # hc ls --json carries no labels: an issue child is known by the name issue.sh gives it (issue-<n>).
        m = re.fullmatch(r"issue-(\d+)", name)
        if m:
            issues.add(m.group(1))
    return count, issues


def open_prs(listing, issues):
    if not listing.strip():
        return 0   # not a GitHub repository
    try:
        prs = json.loads(listing)
    except ValueError:
        prs = None
    if not isinstance(prs, list):
        print("agent_slots: could not list the open PRs (gh failed): counting none", file=sys.stderr)
        return 0
    count = 0
    for p in prs:
        head = p.get("headRefName") if isinstance(p, dict) else None
        m = re.match(r"issue-(\d+)(?:-|$)", head or "")
        if m and m.group(1) in issues:
            continue   # held by its live issue child already
        count += 1
    return count


def main(argv, stdin=None):
    if len(argv) != 1:
        print("usage: hc ls --json --label my.owner=<t> | agent_slots.py <open PRs json|''|FAILED>", file=sys.stderr)
        return 2
    data = (stdin if stdin is not None else sys.stdin.buffer.read().decode("utf-8", "replace"))
    kids, issues = children(data)
    prs = open_prs(argv[0], issues)
    print(kids + prs, kids, prs)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
