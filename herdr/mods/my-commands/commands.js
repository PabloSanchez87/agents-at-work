// my-commands: the pure part of the picker (no herdr imports, so node can test it: commands.test.mjs).
// The list is commands.json, next to this file; main.js reads it through the app folder.

// Characters that could submit or break the pasted line, or show a command other than the one that runs.
const CONTROL = /[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/;

/** commands.json's path in the app folder (appHome() is C:\… on Windows, /… elsewhere). */
export function commandsPath(home) {
  const h = String(home ?? "").replace(/[\\/]+$/, "");
  const sep = h.includes("\\") && !h.includes("/") ? "\\" : "/";
  return [h, "mods", "my-commands", "commands.json"].join(sep);
}

/** A form's {main} and {second} → the names of the Claude accounts on this computer; the identifiers, which always work,
 *  for a name that is missing or is not a plain word (it is pasted into a terminal). */
const named = (cmd, labels) => cmd.replace(/\{(main|second)\}/g, (_, a) =>
  (typeof labels?.[a] === "string" && /^[a-z0-9][a-z0-9-]{0,19}$/.test(labels[a]) ? labels[a] : a));

/** commands.json's text (and the accounts' labels) → its commands, each {name, about, user_only, posix_only, module, forms: [{cmd, about, shell_only, i}]}
 *  (i: the form's place in the file, so a row keeps its key whatever the filter).
 *  Throws on a file that is not that shape, or a form with control characters (never pasted). */
export function parseCommands(text, labels) {
  const data = JSON.parse(text);
  if (!data || !Array.isArray(data.commands)) throw new Error("commands.json: no commands list");
  return data.commands.map((c) => {
    if (typeof c?.name !== "string" || !Array.isArray(c.forms) || !c.forms.length) throw new Error("commands.json: bad entry");
    const forms = c.forms.map((f, i) => {
      if (typeof f?.cmd !== "string" || !f.cmd.trim() || CONTROL.test(f.cmd)) throw new Error(`commands.json: bad form of ${c.name}`);
      return { cmd: named(f.cmd, labels), about: String(f.about ?? ""), shell_only: f.shell_only === true, i };
    });
    return { name: c.name, about: String(c.about ?? ""), user_only: c.user_only === true, posix_only: c.posix_only === true, module: String(c.module ?? ""), forms };
  });
}

/** The commands without those of a module that is not installed: `text` is ~/.config/my-herdr/modules, one
 *  <module>=on|off per line, written by the installers. No file, no line or no module: listed. */
export function installedOnly(commands, text) {
  const off = new Set([...String(text ?? "").matchAll(/^([a-z]+)=off\s*$/gm)].map((m) => m[1]));
  return commands.filter((c) => !off.has(c.module));
}

/** The commands whose name, about or forms hold every word of the query (any case), each with only the forms
 *  that match; a command matched by its name or about keeps all its forms. */
export function filterCommands(commands, query) {
  const words = String(query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return commands;
  const has = (...texts) => { const s = texts.join(" ").toLowerCase(); return words.every((w) => s.includes(w)); };
  const out = [];
  for (const c of commands) {
    if (has(c.name, c.about)) { out.push(c); continue; }
    const forms = c.forms.filter((f) => has(c.name, c.about, f.cmd, f.about));
    if (forms.length) out.push({ ...c, forms });
  }
  return out;
}

/** The list's rows: a header per command, then its forms (the only rows that can be picked). Keys are stable:
 *  a click queued before the filter changed still names the same form. */
export function rowsOf(commands) {
  const rows = [];
  for (const c of commands) {
    rows.push({ header: true, key: `h-${c.name}`, name: c.name, about: c.about, user_only: c.user_only, posix_only: c.posix_only });
    c.forms.forEach((f, i) => rows.push({ key: `f-${c.name}-${f.i ?? i}`, name: c.name, cmd: f.cmd, about: f.about, shell_only: f.shell_only === true }));
  }
  return rows;
}

/** What the terminal itself runs now: {agent, blocked}, from the app's program table for it (terminals() →
 *  program.agent) or its agents() entry; blocked when that agent waits on a dialog (a paste would answer it).
 *  Never focused().agent: it keeps the last selected agent while a plain shell has the focus (a PowerShell got
 *  "! cmd"). Never terminals().agent either: it names whatever program hc sees, shells too ("zsh", a
 *  pwsh.exe path), as my-tabs/services.js notes. */
export function targetState(term, terms, agentsList) {
  const t = (terms ?? []).find((x) => x?.address === term);
  const a = (agentsList ?? []).find((x) => x?.address === term);
  return { agent: Boolean(t?.program?.agent === true || a), blocked: a?.status === "blocked" };
}

/** What to paste for a form into a terminal in that state: {text} or {problem: "blocked" | "shell"}. */
export function pasteFor(form, state) {
  if (state?.blocked) return { problem: "blocked" };
  if (form?.shell_only && state?.agent) return { problem: "shell" };
  return { text: pasteText(form.cmd, Boolean(state?.agent)) };
}

/** The text pasted for a form: "! <cmd>" in an agent's prompt (its shell escape), the command alone in a shell. */
export function pasteText(cmd, agent) {
  return agent ? `! ${cmd}` : cmd;
}

/** Whether a layout tree (layout()) has a block of that mod. */
export function hasMod(node, mod) {
  if (node?.content?.mod === mod) return true;
  return (node?.children ?? []).some((c) => hasMod(c, mod));
}
