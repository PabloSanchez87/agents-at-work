// Pages from the viewer engine (mods/my-viewer/render.sh): PDF, Office, HTML and images are
// turned into one image per page, which the panel paints with image().
import { exec, appHome } from "herdr";
import { runRender, appRel } from "./wsl.js";

// Always as pages; HTML only in Preview mode (Raw shows its source).
const PAGED = new Set(["pdf", "docx", "doc", "odt", "rtf", "pptx", "ppt", "odp", "xlsx", "xls", "ods",
  "png", "jpg", "jpeg", "gif", "webp", "bmp", "svg"]);
const HTML = new Set(["html", "htm"]);
export const KIND = { pdf: "PDF", office: "Document", html: "HTML", image: "Image" };

const cacheDir = () => appHome() + "/my-viewer-cache";

export function ext(path) {
  const name = (path ?? "").split("/").pop(), i = name.lastIndexOf(".");
  return i > 0 ? name.slice(i + 1).toLowerCase() : "";
}

export const isHtml = (path) => HTML.has(ext(path));

/** Shown as pages: always (PDF, Office, images) or depending on the mode (HTML in Preview). */
export const paged = (path, raw) => PAGED.has(ext(path)) || (!raw && isHtml(path));

/** -> { kind: "pages", pkind, total, pages: [{ path, w, h }], error?, pagesKey } */
export async function renderPages(abs, on) {
  if (on) return pagesDoc({ pages: [], error: "Not available on remote machines yet." });
  try {
    const r = await exec("sh", runRender("render", abs, cacheDir()), { timeout: 180000 });
    const out = JSON.parse(r.stdout.trim().split("\n").pop() || "{}");
    if (r.code !== 0 && !out.error) out.error = (r.stderr || "").trim() || `render.sh exited with ${r.code}`;
    return pagesDoc(out);
  } catch (e) {
    return pagesDoc({ pages: [], error: String(e?.message ?? e) });
  }
}

function pagesDoc(out) {
  // image() wants paths relative to the app folder (in WSL mode they arrive as C:/…).
  const pages = (out.pages ?? []).map((p) => ({ ...p, path: appRel(p.path) ?? p.path }));
  const doc = { kind: "pages", pkind: out.kind ?? null, total: out.total ?? pages.length, pages, error: out.error ?? null };
  doc.pagesKey = JSON.stringify([pages, doc.error]);
  return doc;
}

/** Opens the (absolute) path in the usual program or browser. */
export function openOutside(abs) {
  return exec("sh", runRender("open", abs)).catch(() => null);
}
