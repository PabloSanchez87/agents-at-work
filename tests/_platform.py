"""Which tests apply to this platform. A test that depends on Linux/WSL is skipped on native Windows with
the reason, instead of failing: a failure on Windows then always means a real problem.
WSL runs the whole suite; native Windows (Git Bash for the scripts) runs what applies there."""
import filecmp, os, re, shutil, stat, sys, tempfile, unittest

WINDOWS = os.name == "nt"


def _git_bash_path():
    """Native Windows: puts Git Bash's mingw64/bin and usr/bin first on PATH if they are missing, as a Git Bash
    shell has them. A terminal started by `hc run` only inherits Git/bin: without usr/bin the scripts
    under test find no mktemp, sed or env, and a bare `bash` is WSL's system32\\bash.exe ("could not find …")."""
    if not WINDOWS:
        return
    found = shutil.which("git") or shutil.which("sh")
    if not found:
        return
    path = _git_bash_dirs(found, os.environ.get("PATH", ""))
    if path is not None:
        os.environ["PATH"] = path


def _git_bash_dirs(found, path):
    """The PATH with Git's mingw64/bin and usr/bin put first, if they exist and are missing (None: nothing to add).
    `found` is git.exe or sh.exe in any of Git's layouts: Git/cmd, Git/bin, Git/usr/bin or Git/mingw64/bin
    (also mingw32, and ucrt64 since Git 2.56) all lead to the Git folder."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(found)))
    if os.path.basename(root).lower() in ("usr", "mingw64", "mingw32", "ucrt64"):
        root = os.path.dirname(root)
    parts = path.split(os.pathsep)
    have = {os.path.normcase(os.path.normpath(p)) for p in parts if p}
    add = [d for d in (*(os.path.join(root, x, "bin") for x in ("ucrt64", "mingw64")), os.path.join(root, "usr", "bin"))
           if os.path.isdir(d) and os.path.normcase(os.path.normpath(d)) not in have]
    return os.pathsep.join(add + parts) if add else None


_git_bash_path()


def _posix_sh():
    """The command that runs a POSIX script. On native Windows, Git's usr/bin/bash.exe --posix: the same binary
    and mode as sh.exe (what production runs), but sh.exe forks much slower and does not scale in parallel.
    Only if both files are byte-identical; otherwise, and elsewhere, plain sh."""
    if not WINDOWS:
        return ["sh"]
    found = shutil.which("sh")
    if not found:
        return ["sh"]
    d = os.path.dirname(os.path.abspath(found))
    usr_bin = d if os.path.basename(os.path.dirname(d)).lower() == "usr" else os.path.join(os.path.dirname(d), "usr", "bin")
    bash, sh = os.path.join(usr_bin, "bash.exe"), os.path.join(usr_bin, "sh.exe")
    try:
        same = filecmp.cmp(bash, sh, shallow=False)
    except OSError:
        same = False
    return [bash, "--posix"] if same else ["sh"]


# Runs a POSIX script from a test: subprocess.run([*SH, script, ...]) or [*SH, "-c", code].
SH = _posix_sh()
# The shebang executable() gives fakes, so a script under test runs them with the same shell as SH.
_SHEBANG = "#!/usr/bin/bash --posix\n" if len(SH) > 1 else "#!/bin/sh\n"

# Windows absolute paths (C:\x\y) in a fake script: sh would eat the backslashes; C:/x/y works.
WIN_PATH = re.compile(r"(?<!['\w])[A-Za-z]:\\[^\s\"'`;|&<>]+")


def sh_paths(text):
    """Text for a sh script with every Windows absolute path written with forward slashes (no-op elsewhere)."""
    return WIN_PATH.sub(lambda m: m.group(0).replace("\\", "/"), text) if WINDOWS else text


def executable(path, text):
    """Writes a fake program (hc, sleep, gh…) as an executable sh script. A leading #!/bin/sh becomes the
    shebang of SH, and Windows paths get forward slashes."""
    if text.startswith("#!/bin/sh\n"):
        text = _SHEBANG + text[len("#!/bin/sh\n"):]
    with open(path, "w", newline="\n") as f:
        f.write(sh_paths(text))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _writable_retry(func, path, _exc):
    """rmtree error handler: native Windows cannot delete a read-only file (git objects and packs are read-only),
    so clear the bit and retry once. Any other failure is ignored, as rmtree(..., ignore_errors=True) did."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def rmtree(path):
    """Cleanup of a test's temp folder, read-only files included (shutil.rmtree(path, True) left every
    folder holding a git repo behind on native Windows). Missing folders and leftover errors are ignored."""
    if not os.path.lexists(path):
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_writable_retry)
    else:
        shutil.rmtree(path, onerror=_writable_retry)


def posix_only(why):
    """Skips a test or class on native Windows; `why` says what it needs (shown in the report)."""
    return unittest.skipIf(WINDOWS, f"POSIX only: {why}")


# How spawn-child.sh and issue.sh put env before a Claude profile in hc run: on native Windows the full path
# of Git Bash's env.exe (outside the core's PATH), elsewhere a bare env.
ENV_ARGV = "env.exe] " if WINDOWS else "[--] [env] "

_TMP = tempfile.gettempdir().replace("\\", "/").rstrip("/")


def same_path(text):
    """Text with its paths in one form, to compare what a script printed with what the test expects.
    On native Windows the same folder can come back as C:\\x\\y, C:/x/y, /c/x/y or (the temp folder)
    /tmp/y, depending on whether Python, Git Bash or a native program wrote it: all become c:/x/y.
    Elsewhere the text is returned unchanged."""
    if not WINDOWS or text is None:
        return text
    s = str(text).replace("\\", "/")
    s = re.sub(r"(?<![\w.:/])/tmp(?=/|$)", _TMP, s)
    s = re.sub(r"(?<![\w.:/])/([a-zA-Z])(?=/)", lambda m: m.group(1) + ":", s)
    return re.sub(r"\b([A-Za-z]):/", lambda m: m.group(1).lower() + ":/", s)


def _norm(v):
    if isinstance(v, str):
        return same_path(v)
    if isinstance(v, (list, tuple)):
        return type(v)(_norm(x) for x in v)
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    return v


def path_in(test, part, text, msg=None):
    """assertIn that does not care how a path was written (see same_path)."""
    test.assertIn(_norm(part), _norm(text), msg)


def path_eq(test, a, b, msg=None):
    """assertEqual that does not care how the paths inside were written (strings, lists, tuples, dicts)."""
    test.assertEqual(_norm(a), _norm(b), msg)
