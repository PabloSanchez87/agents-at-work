#!/usr/bin/env python3
"""gate_trial.py [--old <commit>] [--count <n>] [--seed <n>] [--show <n>]

Tries the publish gate (claude/hooks/publish_gate.py of this checkout) on random command lines, with the real bash and the real git.

Each line mixes changes of branch, folder and settings with a push. It runs in a repository made for it, whose remote is a folder beside it: nothing
reaches the network, your repositories or your settings. The truth is that remote: did its main move? The gate only reads the line, before it runs.

  missed              the push reached main and the gate had not asked
  asked without need  the gate asked and main did not move
  weaker              with --old: the gate of that commit asked and this one does not

  --old <commit>   the gate of that commit too, on the same lines
  --count <n>      how many lines to make (700; the repeated ones count once): about 40 seconds
  --seed <n>       the lines of another run, which prints its seed. Without it, a new one
  --show <n>       how many missed or weaker lines to print (30)

It ends with 1 if this gate missed any, 2 if it could not try. The same seed gives the same lines, but what some of them do depends on timing (a part in
the background, a pipe), so "moved main" can change a little between runs.

What it does not say: the lines are new mixtures of the pieces below, so a 0 says nothing of a kind of command that is not among them
(docs/guard-limits.md has the known ones). And they are made to be hard: most change the branch or a setting before the push, so the share asked without
need is far above the one of daily work. Linux and WSL only."""
import argparse, io, json, os, random, shutil, subprocess, sys, tarfile, tempfile
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKERS = min(6, os.cpu_count() or 1)

MAKE = """set -e
git config --global user.name t; git config --global user.email t@example.invalid; git config --global init.defaultBranch main
git init -q --bare o.git; git init -q -b main w; cd w; git remote add origin ../o.git
echo a > f; mkdir sub; echo a > sub/g; git add .; git commit -qm a; git push -q -u origin main
git switch -qc other; echo o > o; git add .; git commit -qm o; git push -q -u origin other
git switch -q main; echo m > m; git add .; git commit -qm m
git switch -qc topic; echo t > t; git add .; git commit -qm t
"""
SETTINGS = {
    "plain": "",
    "upstream": "git config push.default upstream; git config branch.topic.remote origin; git config branch.topic.merge refs/heads/main",
    "refspec": "git config remote.origin.push HEAD:main",
    "matching": "git config push.default matching",
    "current": "git config push.default current"}

# The pieces. A change here changes the lines of every seed.
PUSH = ["git push", "git push origin", "git push origin HEAD", "git push -u origin HEAD", "git push origin topic", "git push origin other", "git push origin $B",
        'git push origin "$B"', "git push origin HEAD:$B", "git push origin topic:${B}", 'git push origin "$(git branch --show-current)"',
        'git push origin "$(git rev-parse --abbrev-ref HEAD)"', "git push origin ma$C", "git push origin fix/$C", "git push $A", "git -c push.default=current push",
        "git -c push.default=upstream push", "git -C . push", "git -C sub push origin HEAD", "git push origin HEAD:refs/heads/$B", "git push --repo=origin",
        "git push origin @", "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.push GIT_CONFIG_VALUE_0=HEAD:main git push", "git push origin topic:other",
        "git push origin `git branch --show-current`"]
MOVE = ["git switch main", "git checkout main", "git switch -q -", "git checkout -", "git switch other", "git checkout -B main", "git checkout -b new",
        "git branch -m new", "git branch -M main", "git switch -C main", "git checkout main -- f", "git checkout f", "git symbolic-ref HEAD refs/heads/main",
        "git switch nope", "git rebase main topic", "git rebase topic main", "git stash", "(git switch main)", "sh -c 'git switch main'", "eval git switch main",
        "x=$(git switch main)", "git -C sub switch main", "! git switch main", "git checkout --detach", "git switch topic", "git checkout topic",
        "echo $(git checkout main)", "git rebase --continue", "git rebase --abort", "git rebase -q main", "(git switch topic)", "bash -c 'git checkout main'",
        "git worktree list", "git checkout --orphan new", "command git switch main", "env git switch main", "trap 'git push' EXIT", "git bisect start",
        "git branch topic2 && git checkout topic2"]
OTHER = ["B=main", "B=topic", "C=in", "A='origin main'", "A=origin", "export B=main", "cd sub", "cd ..", "(cd sub)", "pushd sub", "popd", "true", "false", "echo hi",
         "git config push.default upstream", "git config remote.origin.push HEAD:main", "git branch -u origin/main", "export GIT_DIR=.git", "read B <<< main",
         "git status", "unset B", "cd w", "git commit -q --allow-empty -m x"]
JOIN = [" && ", " && ", " && ", "; ", "; ", " || ", "\n", " & ", " | "]
END = ["", "", "", " 2>&1", " | cat", " > out", "; git switch topic"]


def line(r):
    """A command line with a push in it."""
    steps = [r.choice(MOVE if r.random() < .6 else OTHER) for _ in range(r.randint(0, 3))]
    push = r.choice(PUSH)
    if r.random() < .15:
        inside = [f"({push})", f"{{ {push}; }}", f"if true; then {push}; fi", f"sh -c '{push}'"]
        push = inside[r.randint(0, 2 if "'" in push else 3)]
    kind = r.random()
    if steps and kind < .06:       # the change is written after the push and runs before it
        return r.choice([f"for i in 1 2; do {push}; {steps[0]}; done", f"i=0; while [ $i -lt 2 ]; do i=$((i+1)); {push}; {steps[0]}; done",
                         f"until {steps[0]}; do {push}; done; {push}"])
    if steps and kind < .10:
        return r.choice([f"f() {{ {push}; }}; {steps[0]}; f", f"function f {{ {push}; }}; {steps[0]} && f",
                         f"trap \"{push}\" EXIT; {steps[0]}" if '"' not in push else f"g() {{ {steps[0]}; }}; g; {push}"])
    return "".join(step + r.choice(JOIN) for step in steps) + push + r.choice(END)


def lines(count, seed):
    """[(settings, command line)], each once."""
    r = random.Random(seed)
    return sorted({(r.choice(["plain"] * 5 + list(SETTINGS)), line(r)) for _ in range(count)})


class Remotes:
    """The throwaway repositories, all inside temp."""

    def __init__(self, temp):
        self.temp = temp
        path = dict.fromkeys([os.path.dirname(shutil.which(p)) for p in ("git", "bash")] + ["/usr/bin", "/bin"])
        # Nothing of the real environment. A line that goes up some folders finds no repository of the person above temp.
        self.env = {"HOME": temp, "USERPROFILE": temp, "PATH": os.pathsep.join(path), "LANG": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CEILING_DIRECTORIES": os.path.dirname(temp), "MY_HERDR_NO_DECISION_LOG": "1"}
        for name, more in SETTINGS.items():
            os.makedirs(self.folder(name))
            subprocess.run(["bash", "-c", MAKE + more], cwd=self.folder(name), env=self.env, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=60)
        self.start = {name: self.main(self.folder(name)) for name in SETTINGS}

    def folder(self, name):
        return os.path.join(self.temp, "from", name)

    def main(self, folder):
        r = subprocess.run(["git", "-C", os.path.join(folder, "o.git"), "for-each-ref", "--format=%(objectname)", "refs/heads/main"], env=self.env, check=True,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        return r.stdout.strip()

    def moved(self, number, settings, command):
        """Whether main of the remote moves when the line runs."""
        folder = os.path.join(self.temp, "run", str(number))
        shutil.copytree(self.folder(settings), folder)
        try:
            subprocess.run(["timeout", "-k", "1", "6", "bash", "-c", command + "\nwait"], cwd=os.path.join(folder, "w"), env=self.env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            return self.main(folder) != self.start[settings]
        finally:
            shutil.rmtree(folder, ignore_errors=True)


ASK = """import json, os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "claude", "hooks"))
import publish_gate
print(json.dumps([publish_gate.classify_where(c, os.path.join(sys.argv[2], s, "w"))[0] is not None for s, c in json.load(sys.stdin)]))"""


def asks(checkout, remotes, cases):
    """[whether the gate of that checkout asks about each line]."""
    r = subprocess.run([sys.executable, "-I", "-c", ASK, checkout, os.path.join(remotes.temp, "from")], env=remotes.env, input=json.dumps(cases),
                       capture_output=True, text=True, timeout=60 + len(cases))
    if r.returncode:
        raise RuntimeError(f"the gate of {checkout} does not answer:\n{r.stderr[-1500:]}")
    return json.loads(r.stdout)


def checkout_of(commit, temp):
    """The hooks of that commit, in a folder."""
    r = subprocess.run(["git", "-C", REPO, "archive", commit, "claude/hooks", "scripts"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(f"--old {commit}: {r.stderr.decode(errors='replace').strip()}")
    folder = os.path.join(temp, "old")
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
        tar.extractall(folder)
    return folder


def share(part, whole):
    return f"{part} of {whole} ({100 * part / whole:.0f} %)" if whole else "0 of 0"


def trial(args, temp):
    cases = lines(args.count, args.seed)
    checkouts = {"this gate": REPO, **({"the old one": checkout_of(args.old, temp)} if args.old else {})}
    remotes = Remotes(temp)
    with ThreadPoolExecutor(WORKERS) as pool:
        answers = {name: pool.submit(asks, folder, remotes, cases) for name, folder in checkouts.items()}
        moved = list(pool.map(lambda n: remotes.moved(n, *cases[n]), range(len(cases))))
        answers = {name: a.result() for name, a in answers.items()}
    reached = sum(moved)
    print(f"seed {args.seed}, --count {args.count}: {len(cases)} command lines, {reached} moved main of the remote")
    for name, said in answers.items():
        missed = sum(m and not a for m, a in zip(moved, said))
        print(f"{name}: missed {missed} of {reached}; asked without need {share(sum(a and not m for m, a in zip(moved, said)), len(cases) - reached)}")

    def show(title, chosen):
        chosen = sorted(chosen, key=lambda case: len(case[1]))
        print(f"{title}: {len(chosen)}")
        for settings, command in chosen[:args.show]:
            print(f"  [{settings}] {command!r}")

    mine = answers["this gate"]
    missed = [c for c, m, a in zip(cases, moved, mine) if m and not a]
    if missed:
        show("missed by this gate", missed)
    if args.old:
        show("weaker than the old one", [c for c, before, a in zip(cases, answers["the old one"], mine) if before and not a])
    return 1 if missed else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="gate_trial.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS, add_help=True)
    p.add_argument("--old", help=argparse.SUPPRESS)
    p.add_argument("--count", type=int, default=700, help=argparse.SUPPRESS)
    p.add_argument("--seed", type=int, default=None, help=argparse.SUPPRESS)
    p.add_argument("--show", type=int, default=30, help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.count < 1:
        p.error("--count: at least 1")
    if args.seed is None:
        args.seed = random.SystemRandom().randrange(10 ** 6)
    missing = [x for x in ("git", "bash", "timeout") if not shutil.which(x)]
    if os.name == "nt" or missing:
        print("gate_trial.py: " + (f"not found: {', '.join(missing)}" if missing else "Linux and WSL only"), file=sys.stderr)
        return 2
    temp = os.path.realpath(tempfile.mkdtemp(prefix="gate-trial-"))
    try:
        return trial(args, temp)
    except (RuntimeError, subprocess.SubprocessError, OSError) as e:
        print(f"gate_trial.py: {e}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
