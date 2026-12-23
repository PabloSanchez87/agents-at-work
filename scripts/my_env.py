#!/usr/bin/env -S python3 -I
"""my-env: work with environment files (.env) WITHOUT ever seeing a value. For agents: they can learn which
variables exist, add the missing ones and save a secret returned by a command (an API token) without
reading it. Only the user sees the values, in their editor.

  my-env names [file]                       the variables and whether they have a value (never the value)
  my-env has VAR [file]                     yes/no (exit code 0/1)
  my-env add VAR [file]                     adds an empty VAR= (creates the file if missing)
  my-env save VAR [options] -- command…     runs the command and saves its output in VAR without showing it
      --file F          the file (default: .env in the current folder)
      --json FIELD      the output is JSON: save that field (access_token, data.token, items.0.key)
      --replace         if VAR already has a value, replace it (otherwise it refuses)

Only works with plain-text environment files (.env, .env.local, prod.env), never through a link and never
with other files (an SSH key: a "name" could be a piece of the secret). `save`:
- does not write to templates (.env.example…: they are read and pushed to git) nor to files git tracks or
  does not ignore (git diff would show the value); it checks this BEFORE running the command;
- runs the command without a shell, and refuses an interpreter with inline code (sh -c, python -c…);
- never prints the output; if the command succeeds, not its warnings (stderr) either; if it fails, it shows
  the error with the output and all its values masked;
- rejects values with control characters or line separators (they would inject variables).
The secrets guard lets `my-env` through as a simple command and keeps checking the command of `save`.
"""
import json, os, re, subprocess, sys, tempfile, unicodedata

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
# .env, .env.local, .env.production, prod.env, app.env — not .json/.yml/.toml (not VAR=value lines).
ENV_FILE = re.compile(r"(?i)^(?:\.env(?:\.[\w-]+)*|[\w.-]+\.env)$")
NOT_PLAIN_TEXT = re.compile(r"(?i)\.(?:json|ya?ml|toml|ini|xml)$")
# Fallback if the guard cannot be loaded (the real rule is the guard's: see protected_by_guard).
TEMPLATE = re.compile(r"(?i)\.(?:example|sample|template|dist|tpl)(?:$|[^a-z0-9_])")
INTERPRETERS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "python", "node", "deno", "bun", "ruby", "perl",
                "php", "lua", "pwsh", "powershell", "cmd", "osascript", "awk", "gawk", "mawk", "busybox", "tclsh", "jshell"}
INLINE_CODE = {"-c", "-e", "-E", "--eval", "-Command", "-command", "/c", "/C", "-p", "-r", "--print", "-x"}
# Launchers that run another command: their arguments are skipped until the real command.
LAUNCHERS = {"env", "nice", "nohup", "timeout", "command", "exec", "stdbuf", "sudo", "doas", "time", "xargs", "chrt", "ionice", "setsid"}


class Error(Exception):
    pass


def file_ok(path, existing=False):
    if path.endswith(("/", "\\")) or (os.sep == "/" and "\\" in os.path.basename(path)):
        raise Error(f"invalid file path: {path!r}")
    base = os.path.basename(path)
    if not ENV_FILE.fullmatch(base) or NOT_PLAIN_TEXT.search(base):
        raise Error(f"I only work with plain-text environment files (.env, .env.local, prod.env…), not with {base!r}")
    if os.path.islink(path):
        raise Error(f"{path} is a link: I do not work through links (use the real file)")
    if os.path.exists(path) and not os.path.isfile(path):
        raise Error(f"{path} is not a regular file")
    if os.path.exists(path) and os.stat(path).st_nlink > 1:
        raise Error(f"{path} has several names (hard link): I do not work with it")
    if existing and not os.path.exists(path):
        raise Error(f"{path} does not exist")
    return path


def name_ok(var):
    if not NAME.fullmatch(var or ""):
        raise Error(f"invalid variable name: {var!r} (letters, digits and _; not starting with a digit; up to 64)")
    return var


def _open_quote(value):
    """The quote (" or ') a .env value leaves open, or None. Double quotes allow \\-escapes."""
    v = value.lstrip()
    if not v or v[0] not in "\"'`":
        return None
    q, i = v[0], 1
    while i < len(v):
        if v[i] == "\\" and q == '"':
            i += 2
            continue
        if v[i] == q:
            return None
        i += 1
    return q


def _closes(line, q):
    """Does this continuation line close quote q?"""
    i = 0
    while i < len(line):
        if line[i] == "\\" and q == '"':
            i += 2
            continue
        if line[i] == q:
            return True
        i += 1
    return False


BOM = {}   # path → it had a BOM (kept when rewriting)


def read(path):
    """[(original_line, name|None, value|None, owner|None)]. Splits only on \\n (other separators are not lines
    for a .env) and follows open quotes: the lines of a multi-line value (a PEM key) are not variables, and
    carry as owner the variable they belong to. Bytes that are not UTF-8 are kept."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return []
    BOM[path] = data.startswith(b"\xef\xbb\xbf")
    text = data.decode("utf-8-sig", errors="surrogateescape")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    out, open_q, owner = [], None, None
    for l in lines:
        if open_q:                                    # inside a multi-line value
            out.append((l, None, None, owner))
            if _closes(l, open_q):
                open_q = None
            continue
        m = LINE.match(l.rstrip("\r"))
        if m and not l.lstrip().startswith("#"):
            out.append((l, m.group(1), m.group(2), None))
            open_q, owner = _open_quote(m.group(2)), m.group(1)
        else:
            out.append((l, None, None, None))
    return out


def has_value(value):
    v = re.sub(r"\s+#.*$", "", (value or "").strip())       # trailing comment
    return v not in ("", '""', "''")


def write(path, lines, private=False):
    """Writes the file atomically. New, or holding a secret (private): mode 600."""
    d = os.path.dirname(os.path.abspath(path))
    mode = 0o600 if (private or not os.path.exists(path)) else (os.stat(path).st_mode & 0o777)
    # The temp file ends in .env: the guard protects it like the file (if the process dies, it stays there).
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".my-env.", suffix=".tmp.env")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write((b"\xef\xbb\xbf" if BOM.get(path) else b"")
                    + ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8", errors="surrogateescape"))
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def quote(value):
    """The value as is if it is safe; otherwise in quotes with escapes."""
    if re.fullmatch(r"[A-Za-z0-9_./:@+=,-]*", value):
        return value
    if "'" not in value:
        return "'" + value + "'"             # literal as is in bash and in dotenv (no escapes to undo)
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'


def protected_by_guard(base):
    """Does the secrets guard protect this file name? `save` only writes where an agent cannot read (templates
    such as .env.example can be read). Same rule as the guard: loaded from its file."""
    try:
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        spec = importlib.util.spec_from_file_location("secrets_guard", os.path.join(root, "claude", "hooks", "secrets_guard.py"))
        g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(g)
        return bool(g.secret_in(base)) and bool(g.secret_in("cat " + base))
    except Exception:
        return not TEMPLATE.search(base)


def git_state(path):
    """None if not in a repo; 'tracked' if git tracks it; 'visible' if it is not ignored; 'ignored'."""
    d = os.path.dirname(os.path.abspath(path))
    a = os.path.abspath(path)
    try:
        if subprocess.run(["git", "-C", d, "rev-parse", "--is-inside-work-tree"], capture_output=True, timeout=10).returncode != 0:
            return None
        if subprocess.run(["git", "-C", d, "ls-files", "--error-unmatch", "--", a], capture_output=True, timeout=10).returncode == 0:
            return "tracked"
        return "ignored" if subprocess.run(["git", "-C", d, "check-ignore", "-q", "--", a], capture_output=True, timeout=10).returncode == 0 else "visible"
    except (OSError, subprocess.SubprocessError):
        return None


def git_warning(path):
    e = git_state(path)
    if e in ("visible", "tracked"):
        return f"\n⚠ {os.path.basename(path)} {'is tracked by git' if e == 'tracked' else 'is NOT in .gitignore'} in this repo: fix it before saving values."
    return ""


def json_values(d):
    """Every string and number of a JSON (to mask them in an error message)."""
    if isinstance(d, dict):
        for v in d.values():
            yield from json_values(v)
    elif isinstance(d, list):
        for v in d:
            yield from json_values(v)
    elif d is not None and not isinstance(d, bool):
        yield str(d)


def json_field(text, field_path):
    try:
        d = json.loads(text)
    except ValueError:
        raise Error("the output is not JSON (not shown); drop --json or check the command")
    for part in [p for p in field_path.lstrip(".").split(".") if p]:
        if isinstance(d, list) and part.isdigit() and int(part) < len(d):
            d = d[int(part)]
        elif isinstance(d, dict) and part in d:
            d = d[part]
        else:
            # Not even the keys: in some JSON the keys are data (a token → user map).
            what = f"an object with {len(d)} keys" if isinstance(d, dict) else f"a list of {len(d)}" if isinstance(d, list) else type(d).__name__
            raise Error(f"cannot find {part!r} in the JSON (there is {what} there); check the field name")
    if isinstance(d, (dict, list)) or d is None:
        raise Error(f"the field {field_path!r} is neither a string nor a number")
    return str(d)


def mask(text, secrets):
    """The text with every secret (and each of its lines) replaced by ‹masked›; longest first."""
    pieces = set()
    for s in secrets:
        s = (s or "").strip()
        if s:
            pieces.add(s)
            pieces.update(l.strip() for l in s.splitlines() if l.strip())
            pieces.update(w for w in re.split(r"[\s=:,;\"'`(){}\[\]]+", s) if len(w) >= 6)
    for t in sorted(pieces, key=len, reverse=True):
        text = text.replace(t, "‹masked›")
    return text


def value_ok(value):
    if any(0xDC80 <= ord(c) <= 0xDCFF for c in value):
        raise Error("the value is not UTF-8 text (binary): nothing was saved")
    bad = sorted({c for c in value if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") or c == "\x85"})
    if bad:
        names = ", ".join(repr(c) for c in bad[:5])
        raise Error(f"the value has control characters, invisible characters or line breaks ({names}): a .env does not allow them; nothing was saved (missing --json?)")
    return value


def command_ok(command):
    """The command of `save` must be a direct command (curl, gh api, aws…): neither an interpreter with inline
    code (sh -c, bash -lc, python3 -Ic, perl -le, awk '…') nor something that launches another command with it
    (env, nice, timeout, find -exec…). Stops the obvious; the guard keeps checking the command text."""
    if not command:
        raise Error("missing the command after --")
    i = 0
    while i < len(command):
        prog = re.sub(r"\.exe$", "", os.path.basename(command[i]).lower())
        if prog not in LAUNCHERS:
            break
        i += 1
        while i < len(command) and (command[i].startswith("-") or re.fullmatch(r"\w+=.*", command[i]) or re.fullmatch(r"[\d.]+[smhd]?", command[i])):
            i += 1
    if i >= len(command):
        raise Error("the command only launches another command without saying which")
    prog = re.sub(r"\.exe$", "", os.path.basename(command[i]).lower())
    prog = re.sub(r"\d+(\.\d+)*$", "", prog)
    args = command[i + 1:]
    inline = lambda a: a in INLINE_CODE or re.fullmatch(r"-[A-Za-z]*[ceE]", a) or a.startswith("--eval")
    if prog in INTERPRETERS and (not args or prog in ("awk", "gawk", "mawk") or any(inline(a) for a in args)):
        raise Error(f"I do not run an interpreter with inline code ({' '.join(command[i:i + 2])}): "
                    "use the direct command (curl, gh api, aws…) or a script of the repo")
    if prog == "find" and any(a in ("-exec", "-execdir", "-ok", "-okdir") for a in args):
        raise Error("I do not run find -exec: use the direct command")
    return command


# --- subcommands -------------------------------------------------------------------------------------------

def looks_like_variable(name, value):
    """Does it look like a variable name and not a piece of a value (padded base64, a stray line)?"""
    if len(name) > 40:
        return False
    if re.search(r"[a-z]", name) and re.search(r"\d", name) and "_" not in name:
        return False                     # lowercase and digits mixed without _: base64, not a name
    if value.strip().strip("=") == "" and value.strip() and "_" not in name and not name.isupper():
        return False                     # "xxxx==" (base64 padding)
    return True


def names(path):
    file_ok(path, existing=True)
    rows, warnings = [], []
    lines = read(path)
    for k, (l, n, v, owner) in enumerate(lines, 1):
        if n:
            rows.append((n if looks_like_variable(n, v) else None, has_value(v), k))
        elif owner and LINE.match(l.rstrip("\r")) and re.match(r"\s*[A-Z_][A-Z0-9_]*\s*=", l):
            warnings.append(f"(warning: the quote of {owner} does not seem to close before line {k}; check the file)")
    if not rows:
        return f"{path}: no variables"
    width = max(len(n or "") for n, _, _ in rows)
    out = [f"{n.ljust(width)}  ({'set' if v else 'empty'})" if n else f"(line {k}: does not look like a variable; not shown)"
           for n, v, k in rows]
    return "\n".join(out + warnings[:3])


def has(var, path):
    name_ok(var)
    values = [v for _, n, v, _ in read(file_ok(path)) if n == var]
    if not values:
        return 1, f"{var}: not in {path}"
    repeated = f" (appears {len(values)} times; the last one counts)" if len(values) > 1 else ""
    return 0, (f"{var}: yes, set" if has_value(values[-1]) else f"{var}: yes, empty") + repeated


def add(var, path):
    name_ok(var)
    rows = read(file_ok(path))
    if any(n == var for _, n, _, _ in rows):
        return f"{var} is already in {path}: leaving it alone"
    new = not os.path.exists(path)
    write(path, [l for l, _, _, _ in rows] + [f"{var}="])
    return f"{var} added (empty) to {path}{' (new file)' if new else ''}: set the value yourself." + git_warning(path)


def save(var, path, command, field=None, replace=False):
    # Everything that may prevent saving is checked BEFORE running the command (a single-use token spent
    # and not saved cannot be recovered).
    name_ok(var)
    file_ok(path)
    base = os.path.basename(path)
    if not protected_by_guard(base):
        raise Error(f"{base} is a template or a file the guard lets agents read (and it is pushed to git): I do not save secrets there; use .env")
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder) or not os.access(folder, os.W_OK):
        raise Error(f"cannot write in {folder}")
    e = git_state(path)
    if e == "tracked":
        raise Error(f"{base} is tracked by git in this repo (git diff would show the value): untrack it with git rm --cached and add it to .gitignore")
    if e == "visible":
        raise Error(f"{base} is not in this repo's .gitignore (git diff/add would see it): add it first (echo {base} >> .gitignore)")
    command_ok(command)
    rows = read(path)
    previous = [v for _, n, v, _ in rows if n == var]
    last_value = previous[-1] if previous else None
    if any(has_value(v) for v in previous) and not replace:
        raise Error(f"{var} already has a value in {path}: use --replace to replace it")
    try:
        r = subprocess.run(command, capture_output=True, timeout=120)
    except OSError as e:   # missing, or no permission (on WSL a missing command may give Permission denied)
        raise Error(f"could not run {command[0]!r}: {e.strerror or e}")
    except subprocess.TimeoutExpired:
        raise Error("the command took more than 120 s; nothing was saved")
    output = r.stdout.decode("utf-8", errors="surrogateescape")
    err = r.stderr.decode("utf-8", errors="replace").strip()
    secrets = [output]
    try:
        secrets += list(json_values(json.loads(output)))
    except ValueError:
        pass
    if r.returncode != 0:
        if not output.strip():
            # With no output there is nothing to mask with: the error could quote any file (date -f .env).
            raise Error(f"the command failed (exit code {r.returncode}); nothing was saved"
                        + (f"\n(it wrote {len(err.splitlines())} error line(s); not shown because there is no output to mask them with: "
                           "run the command by hand if you need to see them)" if err else ""))
        raise Error(f"the command failed (exit code {r.returncode}); nothing was saved"
                    + (f"\n{mask(err, secrets)[:600]}" if err else "")
                    + f"\n(its output, {len(output)} characters, is not shown)")
    value = value_ok(json_field(output, field) if field else output.strip())
    if not value:
        raise Error("the command returned nothing: nothing was saved")
    line = f"{var}={quote(value)}"
    if last_value is not None:
        # The last occurrence is replaced and the lines of its previous value (if it spanned several) removed.
        last = max(k for k, (_, n, _, _) in enumerate(rows) if n == var)
        lines = []
        for k, (l, n, _, owner) in enumerate(rows):
            if k == last:
                lines.append(line)
            elif owner == var and k > last and all(rows[j][3] == var for j in range(last + 1, k + 1)):
                continue
            else:
                lines.append(l)
    else:
        lines = [l for l, _, _, _ in rows] + [line]
    new = not os.path.exists(path)
    write(path, lines, private=True)
    action = "replaced" if any(has_value(v) for v in previous) else "saved"
    text = f"{var} {action} in {path} ({len(value)} characters){' (new file)' if new else ''}. The value was not shown."
    if err:
        # The warnings of a command that succeeded may repeat the token (debug mode): not shown.
        text += f"\n(the command wrote {len(err.splitlines())} warning line(s); not shown)"
    return text


def main(a):
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0 if a else 2
    sub, rest = a[0], a[1:]
    try:
        if sub == "names":
            print(names(rest[0] if rest else ".env"))
            return 0
        if sub == "has":
            if not rest:
                raise Error("usage: my-env has VAR [file]")
            code, text = has(rest[0], rest[1] if len(rest) > 1 else ".env")
            print(text)
            return code
        if sub == "add":
            if not rest:
                raise Error("usage: my-env add VAR [file]")
            print(add(rest[0], rest[1] if len(rest) > 1 else ".env"))
            return 0
        if sub == "save":
            if "--" not in rest:
                raise Error("usage: my-env save VAR [--file F] [--json FIELD] [--replace] -- command…")
            i = rest.index("--")
            options, cmd = rest[:i], rest[i + 1:]
            if not options:
                raise Error("missing VAR")
            var, path, field, replace, j = options[0], ".env", None, False, 1
            while j < len(options):
                o = options[j]
                if o == "--file" and j + 1 < len(options):
                    path, j = options[j + 1], j + 2
                elif o == "--json" and j + 1 < len(options):
                    field, j = options[j + 1], j + 2
                elif o == "--replace":
                    replace, j = True, j + 1
                else:
                    raise Error(f"unknown option: {o!r}")
            print(save(var, path, cmd, field, replace))
            return 0
        raise Error(f"unknown subcommand: {sub!r} (my-env --help)")
    except Error as e:
        print(f"my-env: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"my-env: {e.strerror or e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if sys.platform == "win32":   # native Windows: UTF-8 and \n to pipes, as on Linux ("·", "‹masked›", read in sh)
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main(sys.argv[1:]))
