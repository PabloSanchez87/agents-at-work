"""The dependency folders (node_modules, .venv) of a child's worktree, for spawn-child.sh.

A worktree has only committed files, so without them a child cannot run a focused test or the type-check. They are
linked from the checkout (a symbolic link; a junction on native Windows), never copied, and closing the child removes
every link before the folder: a removal that followed one would delete the checkout's own dependencies.

  worktree_deps.py link <worktree> <checkout> <commit> <dry: 0 or 1>
      links what the manifests of that commit need. Prints "linked<TAB>path<TAB>checkout", "failed<TAB>…" (the link could
      not be made), "missing<TAB>path" (no checkout has it) and "skipped<TAB>path" (there, but a link itself, not ignored
      by git or with tracked files). The last row is "done": without it, something failed.
  worktree_deps.py look <worktree>
      for a worktree that is not ours, where nothing is linked: "there<TAB>path<TAB>checkout" for what it lacks and the
      main checkout has; "done".
      The rows reach the child's first message, and a folder's name comes from the commit under review: only plain names
      are printed, the rest (linked or not) are counted ("odd<TAB>how many").
  worktree_deps.py unlink <worktree>
      removes every link at any depth, never what it points to, except the symbolic links git tracks. 1 if one is still
      there or something cannot be inspected: then the caller removes nothing.
  worktree_deps.py work <git dir> <worktree>
      prints "clean" if there are no uncommitted or untracked files; anything else: there are, or it cannot be told. A
      link to a dependency folder is not work, nor what git lists under it: an ignore rule for a folder (node_modules/)
      does not cover a link to it."""
import fnmatch, os, posixpath, re, stat, subprocess, sys

GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
NODE, VENV = "node_modules", ".venv"
MANIFESTS = (("package.json", NODE), ("pyproject.toml", VENV), ("setup.py", VENV), ("requirements*.txt", VENV))
PLAIN = re.compile(r"[A-Za-z0-9._@+/-]+")
STANDS_FOR_ANOTHER = 0x20000000     # Windows, in a reparse tag: a junction, a symbolic link… (not OneDrive's files)


def git(args, data=b""):
    r = subprocess.run(GIT + args, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120)
    return r.returncode, r.stdout


def paths(raw):
    return [os.fsdecode(x) for x in raw.split(b"\0") if x]


def is_link(p):
    """None: it cannot be told."""
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_reparse_tag", 0) & STANDS_FOR_ANOTHER)


def make_link(src, dst):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(src, dst)
    else:
        os.symlink(src, dst)


# ---------- what is needed, and who has it ----------

def needed(tracked):
    """The dependency folders those files ask for, the root's first. The root's two always: a checkout may have them
    with no manifest there. Read from the manifests: walking a checkout to find them can take minutes."""
    out = {NODE: False, VENV: False}        # path: a manifest asks for it
    for f in tracked:
        folder, name = posixpath.split(f)
        if {NODE, VENV} & set(folder.split("/")):
            continue
        for pattern, dep in MANIFESTS:
            if fnmatch.fnmatchcase(name, pattern):
                out[posixpath.join(folder, dep)] = True
    return dict(sorted(out.items(), key=lambda x: (x[0].count("/"), x[0])))


def main_checkout(folder):
    """The repository's main checkout, or None (a bare one)."""
    code, out = git(["-C", folder, "worktree", "list", "--porcelain"])
    first = out.split(b"\n\n")[0].splitlines() if code == 0 else []
    if not first or b"bare" in first or not first[0].startswith(b"worktree "):
        return None
    return os.fsdecode(first[0][len(b"worktree "):])


def same(a, b):
    n = lambda p: os.path.normcase(os.path.realpath(p))
    return n(a) == n(b)


def usable(root, wanted):
    """Those of wanted that root has as real folders of its own, that git ignores and with nothing tracked inside."""
    n, real = os.path.normcase, os.path.realpath(root)
    have = [d for d in wanted if os.path.isdir(os.path.join(root, d))       # no link in its path, its parents included
            and n(os.path.realpath(os.path.join(root, d))) == n(os.path.join(real, *d.split("/")))]
    if not have:
        return set()
    code, out = git(["-C", root, "check-ignore", "--no-index", "-z", "--stdin"], b"".join(os.fsencode(d) + b"/\0" for d in have))
    if code not in (0, 1):      # 1: none is ignored
        raise OSError(f"git cannot tell what {root} ignores")
    ignored = {p.rstrip("/") for p in paths(out)}
    code, out = git(["-C", root, "ls-files", "-z"])
    if code != 0:
        raise OSError(f"git cannot list the files of {root}")
    holds = set()           # every folder with a tracked file
    for p in paths(out):
        p = p.casefold()
        while p and p not in holds:
            holds.add(p)
            p = posixpath.dirname(p)
    return {d for d in have if d in ignored and d.casefold() not in holds}


def find(wanted, roots):
    """{path: the first of roots that has it}."""
    out = {}
    for root in roots:
        for d in usable(root, [d for d in wanted if d not in out]):
            out[d] = root
    return out


def sources(*folders):
    out = []
    for f in folders:
        if f and not any(same(f, x) for x in out):
            out.append(f)
    return out


def covered(dep, have):
    """A package uses the folder beside it or one further up (npm workspaces, one .venv for the repository)."""
    folder, name = posixpath.split(dep)
    while True:
        if posixpath.join(folder, name) in have:
            return True
        if not folder:
            return False
        folder = posixpath.dirname(folder)


def link(worktree, checkout, commit, dry=False):
    code, out = git(["-C", checkout, "ls-tree", "-r", "--name-only", "-z", "--full-tree", commit])
    if code != 0:
        raise OSError(f"git cannot list the commit {commit}")
    own = {p[:m.end()] for p in paths(out) for m in re.finditer(r"(?:^|/)(?:node_modules|\.venv)(?=/|$)", p)}
    wanted = {d: v for d, v in needed(paths(out)).items() if d not in own}      # what the commit brings is there already
    roots = sources(checkout, main_checkout(checkout))
    have = find(wanted, roots)
    for d in wanted:
        if d not in have:
            if any(os.path.isdir(os.path.join(r, d)) for r in roots):
                yield "skipped", d
            elif wanted[d] and not covered(d, have):
                yield "missing", d
            continue
        dst = os.path.join(worktree, *d.split("/"))
        try:
            if not dry:
                if os.path.lexists(dst):
                    continue
                make_link(os.path.join(have[d], *d.split("/")), dst)
            yield "linked", d, have[d]
        except OSError:
            yield "failed", d, have[d]


def look(worktree):
    code, out = git(["-C", worktree, "ls-files", "-z"])
    main = main_checkout(worktree)
    if code != 0 or not main or same(main, worktree):
        return
    lacks = [d for d in needed(paths(out)) if not os.path.lexists(os.path.join(worktree, d))]
    have = find(lacks, [main])
    for d in lacks:
        if d in have:
            yield "there", d, main


# ---------- before removing the worktree ----------

def unlink(worktree):
    """True if no link is left (but the symbolic ones git tracks: removing them would be a change in the worktree)."""
    code, out = git(["-C", worktree, "ls-files", "-s", "-z"])
    if code != 0:
        print(f"spawn-child: git cannot list the files of {worktree}", file=sys.stderr)
        return False
    tracked = {os.path.normcase(os.path.join(worktree, *p.split("\t", 1)[1].split("/")))
               for p in paths(out) if p.startswith("120000 ")}
    clean, todo = True, [worktree]
    while todo:
        folder = todo.pop()
        try:
            names = os.listdir(folder)
        except OSError:
            print(f"spawn-child: cannot list {folder}", file=sys.stderr)
            clean = False
            continue
        for name in names:
            p = os.path.join(folder, name)
            k = is_link(p)
            if k is None or not os.path.lexists(p):     # listed and yet not found: a path too long for Windows
                print(f"spawn-child: cannot tell whether {p} is a link", file=sys.stderr)
                clean = False
            elif not k:
                if os.path.isdir(p):
                    todo.append(p)
            else:
                try:
                    symbolic = stat.S_ISLNK(os.lstat(p).st_mode)
                    if symbolic and os.path.normcase(p) in tracked:
                        continue
                    if symbolic:
                        os.unlink(p)
                    elif os.path.isfile(p):
                        os.unlink(p)        # Windows: a link to a file of another kind (WSL's own)
                    else:
                        os.rmdir(p)         # a junction
                except OSError:
                    print(f"spawn-child: could not remove the dependency link {p} (remove that link by hand, never with rm -r)",
                          file=sys.stderr)
                    clean = False
    return clean


def dependency_link(p):
    """Is the link p at a dependency's name and to a folder, or does it lead to a dependency folder whatever its name? Any
    other is the child's own: work."""
    return os.path.basename(os.path.realpath(p)) in (NODE, VENV) or os.path.basename(p) in (NODE, VENV) and os.path.isdir(p)


def work(git_dir, worktree):
    code, out = git(["--git-dir=" + git_dir, "--work-tree=" + worktree, "-C", worktree,
                     "-c", "status.showUntrackedFiles=all", "-c", "status.renames=false", "status", "--porcelain", "-z"])
    if code != 0:
        return True
    for line in paths(out):
        state, p = line[:2], line[3:].rstrip("/")
        if state != "??":
            return True
        full, link = worktree, False
        for name in p.split("/"):       # the first link on the way: what is under it is not the worktree's
            full = os.path.join(full, name)
            link = is_link(full)
            if link is not False:
                break
        if not link or not dependency_link(full):       # None: it cannot be told
            return True
    return False


def main(argv):
    op, args = argv[0], argv[1:]
    if op == "unlink":
        return 0 if unlink(args[0]) else 1
    if op == "work":
        print("busy" if work(*args) else "clean")       # a word: an exit code could be Python's own, on an error
        return 0
    odd = 0
    for row in link(*args[:3], dry=args[3] == "1") if op == "link" else look(args[0]):
        if PLAIN.fullmatch(row[1]):
            say(*row)
        else:
            odd += 1
    if odd:
        say("odd", str(odd))
    say("done")
    return 0


def say(*row):
    sys.stdout.buffer.write(("\t".join(x.replace(os.sep, "/") for x in row) + "\n").encode("utf-8", "surrogateescape"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
