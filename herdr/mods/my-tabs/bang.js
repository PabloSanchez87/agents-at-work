// Module of my-tabs: brings the last "! <cmd>" an agent asked the user to run to that agent's
// prompt, typed but NOT submitted: the user always presses Enter (the publish gate relies on
// "only the user runs the grant command"). There is no API to put a button inside the terminal
// text (terminals render rows, mods only read them), so it is a command: key + palette entry.
// Source: the agent's last turn in Claude Code's transcript (markdown as written: backticks,
// fences, one line per command), found through the session_id the status line stores in
// ~/.cache/my-herdr/cc/<terminal>.json. The screen is only a fallback (other agents, no status
// line): Claude Code hides backticks and wraps long lines itself, so rows cannot tell them apart.
import { focused, terminals, terminalRows, run, notify, exec, shared, setShared } from "herdr";

export const ROWS = 128;   // terminalRows reads at most 128 rows per call
const RESTORE_MS = 500;    // the paste reads the clipboard before the previous text comes back

// Claude Code's input line is "❯" + U+00A0, past user messages "❯ " (both \s), maybe inside a
// "│ … │" box. They are the user's own text, never suggestions.
const PROMPT = /^[│|]?\s*❯(\s|$)/;
// The grant command only the user may type (publish gate): never pasted for them.
const GRANT = /\bmy[-_]grant\b/;
// Control characters (C0, C1, line/paragraph separators) could submit or break the line; bidi
// overrides and isolates could show a command other than the one that runs.
const CONTROL = /[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/;

/** terminalRows rows → logical lines (a row that wraps joins the next one). */
export function rowsToLines(rows) {
  const lines = [];
  let cur = "";
  for (const r of rows) {
    cur += r.cells.map((c) => c.text || " ").join("");
    if (!r.wrapped) { lines.push(cur.replace(/\s+$/, "")); cur = ""; }
  }
  if (cur) lines.push(cur.replace(/\s+$/, ""));
  return lines;
}

const unbox = (line) => line.replace(/^\s*[│|]\s?/, (m) => " ".repeat(m.length)).replace(/\s*[│|]\s*$/, "");
const indent = (s) => s.match(/^\s*/)[0].length;

/** One line's "! cmd" suggestion, or null. Accepted shapes only:
 *  "! cmd" at the start of the line (after indentation or a markdown quote "> "), and
 *  "`! cmd`" inline with visible backticks. "!" must be followed by whitespace. */
export function bangIn(line) {
  const s = unbox(line);
  const m = s.match(/^(\s*(?:>\s+)?)!\s+(\S.*)$/);
  if (m) return { cmd: m[2].trim(), col: m[1].length, start: true };
  const ticks = [...s.matchAll(/`!\s+([^`]+)`/g)];
  if (ticks.length) return { cmd: ticks[ticks.length - 1][1].trim(), start: false };
  return null;
}

/** The last suggestion in the lines, ignoring the prompt line and everything below it:
 *  {cmd}, {problem: "multiline" | "grant" | "control"}, or null when there is none.
 *  width: the terminal's columns (a line that fills them probably goes on in the next one). */
export function lastBang(lines, width = 0) {
  let end = lines.length;
  for (let i = lines.length - 1; i >= 0; i--) if (PROMPT.test(lines[i])) { end = i; break; }
  for (let i = end - 1; i >= 0; i--) {
    if (PROMPT.test(lines[i])) continue;
    const b = bangIn(lines[i]);
    if (!b) continue;
    if (CONTROL.test(b.cmd)) return { problem: "control" };
    if (GRANT.test(b.cmd)) return { problem: "grant" };
    if (b.start) {
      const next = i + 1 < end ? unbox(lines[i + 1]) : "";
      if (/\\$/.test(b.cmd) || (width > 0 && lines[i].length >= width - 1) ||
          (next.trim() && indent(next) > b.col)) return { problem: "multiline" };
    }
    return { cmd: b.cmd };
  }
  return null;
}

// ---- From the transcript (markdown) ----

const TAIL_BYTES = 1000000;
// $1: terminal id → the tail of its Claude Code transcript (any profile folder ~/.claude*).
export const READ_TRANSCRIPT = 'c="${XDG_CACHE_HOME:-$HOME/.cache}/my-herdr/cc/$1.json"; ' +
  'sid=$(sed -n \'s/.*"session_id": *"\\([0-9A-Za-z-]*\\)".*/\\1/p\' "$c" 2>/dev/null); [ -n "$sid" ] || exit 3; ' +
  'for f in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/projects/*/"$sid.jsonl" "$HOME"/.claude*/projects/*/"$sid.jsonl"; do ' +
  '[ -f "$f" ] && exec tail -c ' + TAIL_BYTES + ' "$f"; done; exit 4';

// User entries that are not a prompt the user typed: a message from another agent (hc send).
const NOT_TYPED = /^\s*(?:<pasted_content[^>]*>\s*)?<hc from=/;

/** A user entry's text, or null when it has none (tool results). */
function userText(c) {
  if (typeof c === "string") return c;
  if (!Array.isArray(c)) return null;
  const t = c.filter((x) => x?.type === "text");
  return t.length ? t.map((x) => x.text ?? "").join("\n") : null;
}

/** Transcript JSONL → the text of the assistant's last turn: after the last prompt the user typed
 *  (meta entries, task notifications and messages from other agents are not boundaries). */
export function lastTurnText(jsonl) {
  const texts = [];
  const lines = jsonl.split("\n");
  for (let i = lines.length - 1; i >= 0; i--) {
    let e;
    try { e = JSON.parse(lines[i]); } catch { continue; }   // tail -c cuts the first line
    if (!e || e.isSidechain) continue;
    const c = e.message?.content;
    if (e.type === "user") {
      if (e.isMeta || e.origin?.kind === "task-notification") continue;
      const t = userText(c);
      if (t !== null && !NOT_TYPED.test(t)) break;
    } else if (e.type === "assistant" && Array.isArray(c)) {
      for (let j = c.length - 1; j >= 0; j--) if (c[j]?.type === "text") texts.unshift(c[j].text ?? "");
    }
  }
  return texts.join("\n\n");
}

// The only line breaks that are joined: an odd number of trailing backslashes (backslash and
// newline removed exactly, as the shell does) or a line ending in &&, || or | (a space).
const BACKSLASH = /(^|[^\\])(\\\\)*\\$/;
const AND_OR_PIPE = /(^|[^\\])(&&|\|\|?)\s*$/;

/** The lines of a suggestion → {cmd} on one line, {problem: "multiline"} or null. One line is
 *  pasted as it is. Several lines only when every break is a real continuation (above) and no
 *  line has a comment or a heredoc; anything else is copied by hand, never guessed. */
export function joinCommand(lines) {
  if (lines.length === 1) { const c = lines[0].trim(); return c ? { cmd: c } : null; }
  if (lines.some((l) => /(^|\s)#/.test(l) || l.includes("<<"))) return { problem: "multiline" };
  let out = lines[0];
  for (const next of lines.slice(1)) {
    if (BACKSLASH.test(out)) out = out.slice(0, -1) + next;
    else if (AND_OR_PIPE.test(out)) out = out.trimEnd() + " " + next.trim();
    else return { problem: "multiline" };
  }
  if (BACKSLASH.test(out) || AND_OR_PIPE.test(out)) return { problem: "multiline" };
  out = out.trim();
  return out ? { cmd: out } : null;
}

const BANG = /^\s*!\s+/;
// A backtick fence's info string has no backticks (CommonMark): "``` ! ls ```" is inline code.
const FENCE = /^(\s*)(`{3,}(?=[^`]*$)|~{3,})/;
const LINE_START = /^(\s*(?:>\s?)*)(?:(?:[-*+]|\d+[.)])\s+)?!\s+(\S.*)$/;
const continues = (l) => BACKSLASH.test(l) || AND_OR_PIPE.test(l);

/** Markdown → its "! cmd" suggestions (arrays of lines), in order. Accepted shapes: a line that
 *  starts with "! " (after indentation, "> " or a list marker), an inline code span "`! cmd`",
 *  and a closed fenced block whose first line starts with "! " (the whole block is one command,
 *  unless every line starts with "! ": then each line is one). */
export function bangsInMarkdown(md) {
  const found = [];
  const lines = md.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    const f = lines[i].match(FENCE);
    if (f) {
      const block = [], ind = f[1].length;
      const close = new RegExp("^\\s*" + f[2][0] + "{" + f[2].length + ",}\\s*$");
      for (i++; i < lines.length && !close.test(lines[i]); i++) block.push(lines[i].replace(new RegExp("^ {0," + ind + "}"), ""));
      if (i >= lines.length) break;   // unclosed fence: not a suggestion
      while (block.length && !block[0].trim()) block.shift();
      while (block.length && !block[block.length - 1].trim()) block.pop();
      if (!block.length || !BANG.test(block[0])) continue;
      if (block.every((l) => BANG.test(l))) block.forEach((l) => found.push([l.replace(BANG, "")]));
      else found.push([block[0].replace(BANG, ""), ...block.slice(1)]);
      continue;
    }
    const m = lines[i].match(LINE_START);
    if (m) {
      const quoted = m[1].includes(">");
      const cmd = [m[2]];
      // Real continuations, and an indented line right below (so it is refused, not cut off).
      while (i + 1 < lines.length && lines[i + 1].trim() &&
             (continues(cmd[cmd.length - 1]) || (!quoted && /^\s/.test(lines[i + 1])))) {
        const next = lines[++i];
        cmd.push(quoted ? next.replace(/^\s*(?:> ?)+/, "") : next);
      }
      found.push(cmd);
      continue;
    }
    for (const t of lines[i].matchAll(/(?<!`)(`+)\s*!\s+([^]*?)\s*(?<!`)\1(?!`)/g)) if (t[2]) found.push([t[2]]);
  }
  return found;
}

/** The last suggestion in the markdown: {cmd}, {problem}, or null. */
export function lastBangInMarkdown(md) {
  const all = bangsInMarkdown(md);
  if (!all.length) return null;
  const last = all[all.length - 1];
  if (last.some((l) => CONTROL.test(l.replace(/\t/g, " ")))) return { problem: "control" };
  const r = joinCommand(last);
  if (!r || r.problem) return r;
  if (GRANT.test(r.cmd)) return { problem: "grant" };
  return r;
}

/** The suggestion from the terminal's Claude Code transcript: {cmd} | {problem} | null (none in
 *  the last turn), or undefined when there is no transcript to read (then the screen is used). */
async function fromTranscript(term) {
  if (!/^[\w-]+$/.test(term)) return undefined;   // another machine's terminal: screen only
  // Only while the terminal runs Claude Code: a cc file can outlive its session (kill, crash).
  const t = terminals().find((x) => x.address === term);
  if (t?.program?.key !== "claude" && t?.agent !== "claude-code") return undefined;
  let r;
  try { r = await exec("sh", ["-c", READ_TRANSCRIPT, "sh", term], { timeout: 5000 }); } catch { return undefined; }
  if (r.code !== 0 || !r.stdout) return undefined;
  return lastBangInMarkdown(lastTurnText(r.stdout));
}

/** @type {Record<string, { title: string, body: string, level: "warning" }>} */
const PROBLEMS = {
  multiline: { title: "The suggestion spans several lines", body: "Copy it by hand.", level: "warning" },
  grant: { title: "Type it yourself", body: "That command is only run when you type it.", level: "warning" },
  control: { title: "Not pasted", body: "The suggestion has control characters.", level: "warning" },
};

/** The command: finds the suggestion in the focused terminal and pastes "! cmd" (no Enter). */
export async function pasteSuggested(cx) {
  const f = focused();
  const term = f?.shown ?? f?.terminal;
  if (!term) return notify({ title: "No terminal focused", body: "Focus the agent's terminal first.", level: "warning", timeout: 2500 });
  let found = await fromTranscript(term), where = "in the agent's last answer";
  // terminal.paste goes to whatever has focus now: never into another terminal.
  const g = focused();
  if ((g?.shown ?? g?.terminal) !== term) return notify({ title: "Not pasted", body: "The focus moved to another terminal.", level: "warning", timeout: 2500 });
  if (found === undefined) {
    where = "on screen";
    const head = terminalRows(term, 0, 0);
    if (!head) return notify({ title: "Can't read this terminal", body: "It has no view here.", level: "warning", timeout: 2500 });
    const from = Math.max(0, head.total - ROWS);
    const rows = terminalRows(term, from, head.total - from)?.rows ?? [];
    const width = Math.max(0, ...rows.map((r) => r.cells.length));
    found = lastBang(rowsToLines(rows), width);
  }
  if (!found) return notify({ title: "No ! command here", body: `The agent did not suggest one ${where}.`, timeout: 2500 });
  if (found.problem) return notify({ ...PROBLEMS[found.problem], timeout: 3500 });
  const text = `! ${found.cmd}`;
  pasteNoEnter(cx, text);
  notify({ title: "Command in the prompt", body: `${text}  — review it and press Enter.`, level: "success", timeout: 2500 });
}

/** Pastes text into the focused terminal, never Enter; false when the clipboard held no text to give back.
 *  Paste, not terminal.send (it presses Enter). There is no "type this text" command for mods
 *  (send:<text> exists only as a keys.json action; terminal.send_key is one key at a time), so it
 *  goes through the clipboard, and the clipboard's previous text comes back right after. cx must belong to
 *  this mod (it lives in the layout): a timer of a closed overlay is cancelled with it. */
function pasteNoEnter(cx, text) {
  const before = cx.read_from_clipboard();
  cx.write_to_clipboard(text);
  run("terminal.paste");
  if (before === undefined) return false;
  cx.timer.after(RESTORE_MS, (cx) => { if (cx.read_from_clipboard() === text) cx.write_to_clipboard(before); });
  return true;
}

// The my-commands dialog hands its pick here (shared key, then the command my-tabs.paste-command): the dialog
// closes before the clipboard comes back, and its own timers die with it.
export const PICKED = "my-commands.paste";
const PICK_TTL_MS = 5000;

/** The command: pastes the dialog's {text, terminal, at} into that terminal if it still has the focus. */
export function pastePicked(cx) {
  const p = /** @type {any} */ (shared(PICKED));
  setShared(PICKED, null);
  if (!p || typeof p.text !== "string" || typeof p.terminal !== "string" || !(Date.now() - Number(p.at) <= PICK_TTL_MS)) return;
  if (!p.text.trim() || CONTROL.test(p.text)) return notify({ ...PROBLEMS.control, timeout: 3500 });
  // terminal.paste goes to whatever has focus now: never into another terminal.
  const g = focused();
  if ((g?.shown ?? g?.terminal) !== p.terminal) return notify({ title: "Not pasted", body: "The focus moved to another terminal.", level: "warning", timeout: 2500 });
  const restored = pasteNoEnter(cx, p.text);
  const kept = restored ? "" : " The clipboard held no text (an image or files): it now holds the command.";
  notify({ title: "Command pasted", body: `${p.text}  — complete it if needed and press Enter.${kept}`, level: "success", timeout: kept ? 4000 : 2500 });
}
