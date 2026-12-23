#!/usr/bin/env -S python3 -I
"""One Claude Code memory for both profiles (opt-in): the second profile's memory folder of this project
(<second>/projects/<key>/memory) becomes a link to the default profile's one (~/.claude/projects/<key>/memory,
the source), so switching account loses nothing. Called by scripts/link.sh, scripts/unlink.sh and
scripts/link.ps1 (native Windows; there the rollback is: delete the share-memory marker, run link.ps1 again).

  claude_memory.py link REPO     with share-memory: link it (merging first if both folders exist; never
                                 deletes anything). Without it: a link made before is undone (as unlink)
  claude_memory.py unlink REPO   rollback: the link becomes a real folder again, a copy of the source

The second profile is the folder in ~/.config/my-herdr/second-profile and the memory is shared
only if ~/.config/my-herdr/share-memory exists (scripts/claude_account.py). Nothing happens with a single
account, or if the second profile's folder or ~/.claude does not exist. On native Windows the link is a
directory junction (no admin rights or Developer Mode needed, unlike a symlink); a junction counts as a
link everywhere below. MY_HERDR_CLAUDE_CONFIG plays no part here (it only picks the profile of
the agents a command launches). <key> is the one Claude Code uses for the memory: the main checkout's
path (worktrees share it) with every character that is not a letter or digit turned into "-".

Merge, when both memory folders hold files: the source is backed up as memory.bak-<time> next to it; each
file of the second profile missing in the source is copied; for a name in both with different content, the newest wins
and the other is kept beside it as <name>.from-<account>.md, with its account's label (.2, .3… before .md if
that name already holds something else); MEMORY.md, the index, also gets the lines of the other that point
to a memory file it does not point to. The second profile's folder is then moved to memory.bak-<time> in its
profile and replaced by the link. If both folders are already one (a link somewhere), nothing is touched.
unlink only acts from the main checkout (a worktree shares its key but not its link).
"""
import contextlib, filecmp, os, re, shutil, stat, struct, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I does not add it
import claude_account  # noqa: E402


WINDOWS = os.name == "nt"


def is_junction(path):
    """A Windows directory junction (os.path.isjunction needs Python 3.12)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)
    return tag is not None and getattr(st, "st_reparse_tag", None) == tag


def is_link(path):
    """A symlink or, on Windows, a junction: what link() makes."""
    return os.path.islink(path) or (WINDOWS and is_junction(path))


def is_file_link(path):
    """On Windows, a symbolic link made for a file, wherever it leads: nothing that we make there, but link-windows-from-wsl.sh does."""
    return WINDOWS and os.path.islink(path) and not os.lstat(path).st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY


def link_target(path):
    r"""Where the link points, without the \\?\ prefix Windows returns for junctions."""
    t = os.readlink(path)
    if WINDOWS:
        if t.startswith("\\\\?\\UNC\\"):
            t = "\\\\" + t[8:]
        elif t.startswith("\\\\?\\"):
            t = t[4:]
    return t


def same_path(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def points_to(link, target):
    return is_link(link) and same_path(link_target(link), target)


def make_link(src, dst):
    if not WINDOWS:
        os.symlink(src, dst)
        return
    src, there = os.path.abspath(src), os.path.lexists(dst)
    refuse_network(src)
    try:
        import _winapi   # CPython's own (its tests make junctions with it); no admin rights needed
        create = _winapi.CreateJunction
    except (ImportError, AttributeError):
        create = None
    try:
        if create and os.path.exists(src):      # it refuses a target that is not there
            create(src, dst)
            if not points_to(dst, src):
                raise OSError(f"could not link {dst} to {src}")
        else:
            os.mkdir(dst)
            junction_to(dst, src, made=True)
    except FileExistsError:     # somebody else's, made since we looked
        raise
    except BaseException:
        # Both ways make a folder and then turn it into the junction.
        if not there and os.path.isdir(dst) and not is_link(dst):
            with contextlib.suppress(OSError):
                os.rmdir(dst)
        raise


def refuse_network(target):
    if os.path.splitdrive(target)[0].startswith("\\\\"):
        raise OSError(f"a junction cannot lead to a network folder: {target}")


@contextlib.contextmanager
def opened(path, access, share, flags=0):
    """A handle of Windows (CreateFileW) to something that is there. share=0: nobody else may have it open."""
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.restype = wintypes.HANDLE
    api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.CreateFileW(path, access, share, None, 3, flags, None)     # OPEN_EXISTING
    if handle == wintypes.HANDLE(-1).value:
        e = ctypes.WinError(ctypes.get_last_error())
        raise OSError(e.errno, e.strerror, path, e.winerror)
    try:
        yield handle
    finally:
        api.CloseHandle(handle)


def junction_to(path, target, made=False):
    """Points a junction that is there somewhere else, in one step (removing it and making another has a moment without
    either). It opens the junction itself, never what is behind it, and the target may be missing. made: path is an empty
    folder that the caller has just made. Windows refuses a folder with something in it."""
    target = os.path.abspath(target)
    refuse_network(target)
    if not is_junction(path) and not made:
        raise OSError(f"{path} is not a junction: leaving it alone")
    import ctypes
    from ctypes import wintypes
    # REPARSE_DATA_BUFFER of a mount point: the path as the kernel wants it, and as it is shown.
    real, name = (x.encode("utf-16-le") for x in ("\\??\\" + target, target))
    data = struct.pack("<4H", 0, len(real), len(real) + 2, len(name)) + real + b"\0\0" + name + b"\0\0"
    data = struct.pack("<IHH", stat.IO_REPARSE_TAG_MOUNT_POINT, len(data), 0) + data
    # FILE_WRITE_ATTRIBUTES, shared with everybody, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT
    with opened(path, 0x100, 7, 0x02200000) as handle:
        control = ctypes.WinDLL("kernel32", use_last_error=True).DeviceIoControl
        control.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                            wintypes.LPVOID, wintypes.LPVOID]
        if not control(handle, 0x900A4, data, len(data), None, 0, ctypes.byref(wintypes.DWORD()), None):     # FSCTL_SET_REPARSE_POINT
            raise ctypes.WinError(ctypes.get_last_error())
    if not points_to(path, target):
        raise OSError(f"could not link {path} to {target}")


def remove_link(path):
    """Removes the link itself, never what it points to (rmdir on Windows: a junction or a directory
    symlink; it refuses a real folder that holds files; a symlink to a file goes as a file)."""
    if WINDOWS and not is_file_link(path):
        os.rmdir(path)
    else:
        os.remove(path)


def main_checkout(repo):
    """The main checkout's path (a worktree gives its main checkout's)."""
    try:
        common = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        common = ""
    return os.path.dirname(common) if common.endswith("/.git") else os.path.realpath(repo)


def project_key(repo):
    return re.sub(r"[^A-Za-z0-9]", "-", main_checkout(repo))


def folders(repo, quiet=True, coming=()):
    """(source, link) memory folders of this project, or None if there are not two profiles (both folders
    present, or in coming: about to be made)."""
    work, personal = claude_account.WORK, claude_account.second_profile()
    if not personal:        # one account, as most people: nothing to say
        return None
    why = (f"the second Claude profile {personal} does not exist" if not (os.path.isdir(personal) or personal in coming) else
           f"{work} does not exist" if not (os.path.isdir(work) or work in coming) else "")
    if why:
        if not quiet:
            print(f"memory: {why}: nothing to unshare")
        return None
    key = project_key(repo)
    return (os.path.join(work, "projects", key, "memory"), os.path.join(personal, "projects", key, "memory"))


def files(top):
    for d, _, names in os.walk(top):
        for n in names:
            yield os.path.relpath(os.path.join(d, n), top)


def beside(path, tag, content=None):
    """<name>.from-<tag>.md; if that exists with other content, <name>.from-<tag>.2.md, .3…"""
    stem, ext = os.path.splitext(path)
    ext = ext or ".md"
    out, n = f"{stem}.from-{tag}{ext}", 1
    while content and os.path.exists(out) and not filecmp.cmp(out, content, shallow=False):
        n += 1
        out = f"{stem}.from-{tag}.{n}{ext}"
    return out


LINK = re.compile(r"\]\(([^)\s]+)\)")


def missing_index_lines(kept, lost):
    """Lines of the losing MEMORY.md whose memory file (link target) the kept one does not point to."""
    targets = {m for line in kept for m in LINK.findall(line)}
    out = []
    for line in lost:
        ts = LINK.findall(line)
        if line.strip() and line not in kept and not (ts and all(t in targets for t in ts)):
            out.append(line)
    return out


def merge(src, dst, stamp):
    """Merges the second profile's folder dst into the source src. Returns True if src changed."""
    label = claude_account.shown
    todo = [rel for rel in files(dst)
            if not os.path.isfile(os.path.join(src, rel)) or not filecmp.cmp(os.path.join(src, rel), os.path.join(dst, rel), shallow=False)]
    if not todo:
        return False
    if os.path.isdir(src) and any(files(src)):
        shutil.copytree(src, f"{src}.bak-{stamp}", symlinks=True)
        print(f"backup: {src}.bak-{stamp}")
    for rel in todo:
        mine, theirs = os.path.join(src, rel), os.path.join(dst, rel)
        os.makedirs(os.path.dirname(mine), exist_ok=True)
        if not os.path.exists(mine):
            shutil.copy2(theirs, mine)
            print(f"memory: copied {rel} from the {label('second')} profile")
            continue
        old_lines = open(mine, encoding="utf-8", errors="replace").read().splitlines()
        new_lines = open(theirs, encoding="utf-8", errors="replace").read().splitlines()
        if os.path.getmtime(theirs) > os.path.getmtime(mine):   # the second one's is newer: it wins
            other = beside(mine, label("main"), mine)
            shutil.copy2(mine, other)
            shutil.copy2(theirs, mine)
            kept, lost = new_lines, old_lines
        else:
            other = beside(mine, label("second"), theirs)
            shutil.copy2(theirs, other)
            kept, lost = old_lines, new_lines
        other = os.path.relpath(other, src)
        if os.path.basename(rel) == "MEMORY.md":   # the index: no pointer may get lost
            extra = missing_index_lines(kept, lost)
            if extra:
                text = open(mine, encoding="utf-8", errors="replace").read()
                with open(mine, "a", encoding="utf-8", newline="") as f:   # LF, also on Windows
                    f.write(("\n" if text and not text.endswith("\n") else "") + "\n".join(extra) + "\n")
        print(f"memory: {rel} differs in both profiles: kept the newest, the other is {other}")
    return True


def to_link(repo, coming=()):
    """What link() has to do, changing nothing: (what, source, link), and why, if something is left alone. what: "share",
    "unshare", "shared" (it already is), "source" (it is, and the source folder is gone) or None."""
    f = folders(repo, coming=coming)
    if not claude_account.share_memory():
        return ("unshare", *f) if f and points_to(f[1], f[0]) else (None, None, None)
    if not f:
        return None, None, None
    src, dst = f
    if is_link(dst):
        if points_to(dst, src):
            return "shared" if os.path.isdir(src) else "source", src, dst
        print(f"WARNING: {dst} is a link to {link_target(dst)}, not to {src}; leaving it alone", file=sys.stderr)
        return None, src, dst
    if os.path.exists(dst) and same_path(os.path.realpath(dst), os.path.realpath(src)):
        print(f"WARNING: {dst} and {src} are already the same folder (through a link); leaving them alone", file=sys.stderr)
        return None, src, dst
    if os.path.exists(os.path.dirname(dst)) and same_path(os.path.realpath(os.path.dirname(dst)),
                                                          os.path.realpath(os.path.dirname(src))):
        print(f"WARNING: {os.path.dirname(dst)} is already {os.path.dirname(src)} (through a link); leaving it alone",
              file=sys.stderr)
        return None, src, dst
    if os.path.exists(dst) and not os.path.isdir(dst):
        print(f"WARNING: {dst} exists and is not a folder; leaving it alone", file=sys.stderr)
        return None, src, dst
    return "share", src, dst


def link(repo):
    what, src, dst = to_link(repo)
    if what == "unshare":
        print(f"memory: {claude_account.conf('share-memory')} is gone: unsharing")
        unshare(src, dst)
    elif what == "source":
        os.makedirs(src)
        print(f"WARNING: {src} was missing (the shared memory pointed nowhere): created it empty", file=sys.stderr)
    return share(src, dst) if what == "share" else 0


def share(src, dst):
    """The second profile's folder dst becomes a link to src, with what it had merged into it first."""
    os.makedirs(src, exist_ok=True)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    bak = None
    if os.path.isdir(dst):
        # Move the second profile's folder aside FIRST: if a file in it is in use (Windows), nothing has changed yet.
        label = claude_account.shown("second")   # asked before anything moves: a wrong label ends here
        stamp = time.strftime("%Y%m%d-%H%M%S")
        bak, n = f"{dst}.bak-{stamp}", 1
        while os.path.lexists(bak):
            n += 1
            bak = f"{dst}.bak-{stamp}-{n}"
        try:
            os.rename(dst, bak)
        except OSError as e:
            print(f"WARNING: could not move {dst} aside ({e.strerror or e}): is a Claude Code session of that "
                  f"account open? Close it and run this again. Nothing was changed.", file=sys.stderr)
            return 1
        try:
            merge(src, bak, stamp)
            make_link(src, dst)
        except BaseException:
            # Undo: that folder goes back where it was (merge only added files to the source).
            if is_link(dst):
                remove_link(dst)
            if not os.path.lexists(dst):
                os.rename(bak, dst)
                print(f"memory: could not link; {dst} is back as it was", file=sys.stderr)
            else:
                print(f"WARNING: could not link; the {label} memory is in {bak}", file=sys.stderr)
            raise
        if os.listdir(bak):
            print(f"backup: {bak}")
        else:
            os.rmdir(bak)
    else:
        make_link(src, dst)
    print(f"linked: {dst} -> {src} (shared Claude memory)")
    return 0


def to_unlink(repo):
    """(source, link) of the shared memory that unlink() has to undo, or None, saying why."""
    main = main_checkout(repo)
    if not same_path(os.path.realpath(repo), os.path.realpath(main)):   # a worktree: the link belongs to the main checkout
        print(f"memory: {repo} is not the main checkout ({main}): the shared Claude memory is left alone")
        return None
    f = folders(repo, quiet=False)
    if f and not points_to(f[1], f[0]):
        print(f"memory: {f[1]} is not a link to {f[0]}: nothing to unshare")
        return None
    return f


def unlink(repo):
    f = to_unlink(repo)
    return unshare(*f) if f else 0


def unshare(src, dst):
    """The link becomes a real folder, a copy of the source. The copy is made beside it first: if it fails
    halfway, the link is still there and running this again works."""
    tmp = f"{dst}.unsharing"
    if os.path.lexists(tmp):
        if is_link(tmp) or not os.path.isdir(tmp):
            print(f"WARNING: {tmp} is in the way (not a folder this script made); leaving everything alone", file=sys.stderr)
            return 1
        shutil.rmtree(tmp)   # a copy left by an earlier failed run (a real folder, not a link)
    if os.path.isdir(src):
        shutil.copytree(src, tmp, symlinks=True)
    else:
        os.makedirs(tmp)
    remove_link(dst)
    os.rename(tmp, dst)
    print(f"unlinked: {dst} (now a copy of {src})")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # a piped stdout on Windows is cp1252: never die printing a name
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    if len(sys.argv) != 3 or sys.argv[1] not in ("link", "unlink"):
        sys.exit("usage: claude_memory.py link|unlink REPO")
    sys.exit(link(sys.argv[2]) if sys.argv[1] == "link" else unlink(sys.argv[2]))
