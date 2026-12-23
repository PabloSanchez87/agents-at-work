// Viewer: shows PDF, Office documents (via LibreOffice), HTML (via Chrome) and images
// as pages, in the side panel of the "my" layout. render.sh does the conversion; here we
// only request it, wait and paint.
//
// What to show arrives through:
//   - props().file                (pane.split / tab.new with props: used by agents)
//   - shared("my-viewer.file")    ({path, t}: set by link.js on Ctrl+click on a file)
//   - the "Open a file…" button   (the system file picker)
import { View, div, svg, image } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { exec, appHome, props, shared, setShared, theme, pickFiles, checking } from "herdr";
import { runRender, appRel } from "./paths.js";

const ICON = "mods/my-viewer/icons/";
const GAP = 12;

const cacheDir = () => appHome() + "/my-viewer-cache";
const baseName = (p) => p.split("/").pop();
const KIND = { pdf: "PDF", office: "Document", html: "HTML", image: "Image" };

export default class Viewer extends View {
  init(_props, cx) {
    this.file = null;     // path shown
    this.doc = null;      // {kind, total, pages:[{path,w,h}], error?}
    this.loading = false;
    this.width = 0;       // available width, to scale the pages
    this.seenShared = (/** @type {any} */ (shared("my-viewer.file")))?.t ?? 0; // do not reopen a previous session's request
    this.seenPick = shared("my-viewer.pick") ?? 0;
    // init's cx is async (valid after an await); render's is not. All async work
    // (converting, picking a file) uses this one, via this.acx.spawn.
    this.acx = cx;
    const p = props()?.file;
    if (checking()) return;
    if (p) cx.spawn((cx) => this.show(p, cx));
    // Requests that arrive through shared (Ctrl+click, palette): checked here, never in render.
    cx.spawn(async (cx) => {
      for (;;) {
        await cx.sleep(250);
        const req = /** @type {any} */ (shared("my-viewer.file"));
        if (req?.t && req.t !== this.seenShared) { this.seenShared = req.t; if (req.path) await this.show(req.path, cx); }
        const pickReq = shared("my-viewer.pick");
        if (pickReq && pickReq !== this.seenPick) { this.seenPick = pickReq; await this.pick(cx); }
      }
    });
  }

  async show(path, cx) {
    this.file = path; this.doc = null; this.loading = true; cx.notify();
    try {
      const r = await exec("sh", runRender("render", path, cacheDir()), { timeout: 180000 });
      this.doc = JSON.parse(r.stdout.trim().split("\n").pop() || "{}");
      if (r.code !== 0 && !this.doc.error) this.doc.error = r.stderr.trim() || `render.sh exited with ${r.code}`;
    } catch (e) {
      this.doc = { pages: [], error: String(e?.message ?? e) };
    }
    this.loading = false; cx.notify();
  }

  async pick(cx) {
    const files = await pickFiles({ prompt: "Open in the viewer" });
    if (files?.length) this.show(files[0], cx);
  }

  openOutside() {
    if (this.file) exec("sh", runRender("open", this.file));
  }

  render() {
    const t = theme();
    // Clicks run their work with init's async context (the click's one expires at the first await).
    const btn = (id, icon, tip, action) => div().id(id).size(24).flex_none().flex().items_center().justify_center().rounded(5)
      .text_color(t.muted).hover(s => s.bg(t.hover).text_color(t.foreground)).tooltip(tip)
      .on_click(() => this.acx.spawn((cx) => action(cx))).child(svg(ICON + icon).size(14));
    const header = h_flex().h(32).flex_none().px(10).gap(6).items_center().border_b(1).border_color(t.border).bg(t.chrome)
      .child(svg(ICON + "visor.svg").size(14).text_color(t.muted))
      .child(div().flex_1().min_w(0).truncate().text_size(12.5).text_color(this.file ? t.foreground : t.muted)
        .child(this.file ? baseName(this.file) : "Viewer"))
      .when(Boolean(this.doc?.total), el => el.child(div().text_size(11.5).text_color(t.dim)
        .child(`${KIND[this.doc.kind] ?? ""} · ${this.doc.total} ${this.doc.total === 1 ? "page" : "pages"}${this.doc.total > this.doc.pages.length ? ` (first ${this.doc.pages.length})` : ""}`)))
      .when(Boolean(this.file), el => el
        .child(btn("viewer-reload", "reload.svg", "Reload", (cx) => this.show(this.file, cx)))
        .child(btn("viewer-external", "external.svg", "Open outside (browser or default app)", () => this.openOutside())))
      .child(btn("viewer-pick", "folder.svg", "Open a file…", (cx) => this.pick(cx)));

    let body;
    if (this.loading) {
      body = this.message(t, `Preparing ${baseName(this.file)}…`, "The first time can take a few seconds (Office and HTML are converted to PDF).");
    } else if (this.doc?.error) {
      body = this.message(t, "Can't show it", this.doc.error);
    } else if (this.doc?.pages?.length) {
      const avail = Math.max(120, this.width - 2 * GAP);
      body = v_flex().id("viewer-pages").flex_1().min_h(0).w_full().overflow_y_scrollbar().bg(t.canvas).p(GAP).gap(GAP).items_center()
        .on_size_change((b, cx) => { const w = Math.round(b.width); if (w !== this.width) { this.width = w; cx.notify(); } })
        .children(this.doc.pages.map((p, i) => {
          const rel = appRel(p.path) ?? p.path;
          const w = p.w ? Math.min(avail, p.w) : avail;
          const el = image(rel).w(w);
          return div().id(`viewer-page-${i}`).flex_none().rounded(4).overflow_hidden().border(1).border_color(t.border)
            .child(p.w && p.h ? el.h(Math.round((w * p.h) / p.w)) : el);
        }));
    } else {
      body = this.message(t, "Nothing open", "Ctrl+click a .pdf, .docx, .html or an image in any terminal, or press the folder above.");
    }
    return v_flex().size_full().min_h(0).bg(t.surface).text_color(t.foreground)
      .on_size_change((b, cx) => { const w = Math.round(b.width); if (w !== this.width) { this.width = w; cx.notify(); } })
      .child(header).child(body);
  }

  message(t, title, text) {
    return v_flex().flex_1().items_center().justify_center().p(24).gap(6)
      .child(div().text_size(13).text_color(t.foreground).child(title))
      .child(div().max_w(320).text_size(12).text_color(t.muted).text_center().child(text));
  }
}
