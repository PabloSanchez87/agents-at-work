// Ctrl+click in a terminal: documents, Markdown and code go to the Files panel (or the Viewer), URLs to the
// user's usual browser (in WSL, Windows' Chrome). Anything else goes to the next handler.
import { run, layout, setShared, exec } from "herdr";
import { runRender } from "./paths.js";

const DOCS = /\.(pdf|docx?|odt|rtf|pptx?|odp|xlsx?|ods|html?|png|jpe?g|gif|webp|bmp|svg)$/i;
const MD = /\.(md|markdown|mdx)$/i; // only the Files panel can paint it
// Code and text: also to the Files panel (highlighted view; with an editable Raw).
// Private ones (.env, *.env and dotfiles such as .gitignore) still go to `my-edit` (micro): their content never goes through an agent.
const CODE = /\.(js|mjs|cjs|ts|tsx|jsx|py|rs|go|java|kt|c|h|cpp|hpp|cs|rb|php|lua|swift|sh|bash|zsh|ps1|json|jsonc|yaml|yml|css|scss|sql|xml|csv|txt|log|ini|conf|cfg|toml)$/i;

const FILES = "files", VIEWER = "viewer";   // layout block ids
const FILES_MOD = "my-files", VIEWER_MOD = "my-viewer";

function find(node, id) {
  if (node?.id === id) return node;
  for (const c of node?.children ?? []) { const f = find(c, id); if (f) return f; }
  return null;
}

export async function handleLink({ link }) {
  const raw = link.raw ?? "";
  if (/^https?:\/\//i.test(raw)) {
    await exec("sh", runRender("open", raw));
    return "handled";
  }
  const path = link.path;
  if (!path) return "pass"; // remote
  const onlyFiles = MD.test(path) || CODE.test(path); // only the Files panel can paint them
  if (!DOCS.test(path) && !(onlyFiles && find(layout(), FILES))) return "pass"; // not a type of ours
  if (find(layout(), FILES)) {
    setShared(FILES_MOD + ".open", { path, t: Date.now() });
    run("layout.select", { stack: "panel-body", child: FILES });
    run("layout.show", { id: "panel" });   // my-files itself takes the focus when it opens
  } else if (find(layout(), VIEWER)) {
    setShared(VIEWER_MOD + ".file", { path, t: Date.now() });
    run("layout.select", { stack: "panel-body", child: VIEWER });
    run("layout.show", { id: "panel" });
  } else {
    run("pane.split", { direction: "right", mod: VIEWER_MOD, props: { file: path } });
  }
  return "handled";
}
