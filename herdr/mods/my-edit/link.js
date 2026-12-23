// Ctrl+click on a config or private file (.env, .gitignore, any "dotfile", .ini, .toml…)
// opens it in a terminal editor in a pane on the right.
// The content is edited in the user's own terminal: it never goes through an agent (J5).
// Editor: micro if installed (used like a normal editor: Ctrl+S, Ctrl+Q), else nano.
// Only files on this machine: remote ones go to the next handler.
import { run, exec } from "herdr";

export async function handleLink({ link }) {
  const path = link.path;
  if (!path) return "pass";
  const r = await exec("sh", ["-c", "command -v micro || command -v nano || command -v vi"]).catch(() => null);
  const editor = r?.stdout.trim().split("\n")[0];
  if (!editor) return "pass";
  // Native Windows: herdr (0.1.20) drops a split's argv when an argument holds a backslash path and opens
  // the default shell instead; forward slashes (D:/x/.env) work for nano, micro and vi.
  const file = /^[A-Za-z]:\\/.test(path) ? path.replace(/\\/g, "/") : path;
  const args = link.line && /micro$/.test(editor) ? [`${file}:${link.line}`] : [file];
  // Through sh: on native Windows `command -v` gives a Git Bash path (/usr/bin/nano) that only sh can run.
  const argv = ["sh", "-c", 'exec "$0" "$@"', editor, ...args];
  run("pane.split", { direction: "right", argv });
  return "handled";
}
