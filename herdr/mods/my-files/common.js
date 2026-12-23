// Common foundations used by the file operations (ops.js) and the editor (editor.js).
//
// - Each copy of the panel has a copyId: an operation or an answer is handled only by the copy
//   that asked for it (the popup and the side panel can be open at the same time).
// - view.ask(spec) → Promise<value>: opens the `my-files-prompt` dialog and waits for the answer.
//     spec = { kind: "name", title, value?, hint?, ok? }               → text, or null if cancelled
//     spec = { kind: "choice", title, hint?, options: [{ label, value, primary?, danger? }] }
//                                                                      → the chosen value, or null
//   view.lastAsk = { id, spec } is the last question; with view.silentAsk the dialog is not opened
//   (the self-test, selftest.js, answers itself through view.answerKey).
//   Timeout: with no answer within view.askTimeout ms (ASK_TIMEOUT_MS by default) the
//   question resolves to null (= cancel), its dialog is closed and view.note says so; a lost
//   answer never leaves the asking operation hanging (nor opBusy set, ops.js).
//   If the dialog cannot be opened, it also resolves to null right away.
// - Keys: view.opKey / view.answerKey (OP_KEY / ANSWER_KEY by default); the self-test uses its
//   own so it never crosses a real dialog or menu that is open.
// - Context-menu operations: shared("my-files.op") = { op, path, dir, from, t };
//   handled here by polling (a `<mod>.<command>` only reaches visible copies) and passed
//   to view.runOp(req, cx), which the file operations implement.
import { openOverlay, closeOverlay, shared } from "herdr";

const OP_KEY = "my-files.op";
export const ANSWER_KEY = "my-files.answer";   // { id, value, t }
const STALE_MS = 10000;
export const ASK_TIMEOUT_MS = 5 * 60000;

export function installCommon(view, cx) {
  const opKey = view.opKey ?? OP_KEY, answerKey = view.answerKey ?? ANSWER_KEY;
  view.copyId = `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
  const pending = new Map();   // id → { resolve, until, overlay }
  view.ask = (spec) => new Promise((resolve) => {
    const id = `${view.copyId}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
    const entry = { resolve, until: Date.now() + (view.askTimeout ?? ASK_TIMEOUT_MS), overlay: null };
    pending.set(id, entry);
    view.lastAsk = { id, spec };
    if (view.silentAsk) return;
    const folder = spec.kind === "folder";   // folder browser (my-files-prompt/folder.js)
    const height = folder ? 540 : spec.kind === "name" ? 210 : 170;
    try {
      entry.overlay = openOverlay({ mod: "my-files-prompt", kind: "dialog", width: folder ? 680 : 460, height, props: { ...spec, id } });
    } catch (e) {
      pending.delete(id);
      view.note = "Couldn't open the dialog: " + String(e?.message ?? e);
      resolve(null);
    }
  });
  // Contract points: filled in by the operations (runOp) and the editor (beforeOp/afterRename).
  view.beforeOp ??= async () => "ok";
  view.afterRename ??= () => {};

  const fresh = (t) => t && Date.now() - t < STALE_MS;
  let seenOp = fresh(/** @type {any} */ (shared(opKey))?.t) ? 0 : /** @type {any} */ (shared(opKey))?.t ?? 0;
  let seenAnswer = /** @type {any} */ (shared(answerKey))?.t ?? 0;
  cx.spawn(async (cx) => {
    for (;;) {
      await cx.sleep(150);
      if (view.closed) {
        for (const p of pending.values()) p.resolve(null);
        pending.clear();
        return;
      }
      // try/catch inside the loop: an error must not leave the copy without dialogs or menu.
      try {
        const a = /** @type {any} */ (shared(answerKey));
        if (a?.t && a.t !== seenAnswer) {
          seenAnswer = a.t;
          const p = pending.get(a.id);
          if (p) { pending.delete(a.id); p.resolve(a.value ?? null); }
        }
        // Questions not answered in time: cancelled (and their dialog closed, if still open).
        const now = Date.now();
        for (const [id, p] of pending) {
          if (now < p.until) continue;
          pending.delete(id);
          if (p.overlay) { try { closeOverlay(p.overlay); } catch {} }
          view.note = "No answer from the dialog: cancelled";
          p.resolve(null);
          cx.notify();
        }
        const op = /** @type {any} */ (shared(opKey));
        if (op?.t && op.t !== seenOp) {
          seenOp = op.t;
          if (op.from === view.copyId && view.runOp) {
            // No await: runOp may call ask(), whose answer is resolved by this very loop.
            cx.spawn(async (cx) => {
              try { await view.runOp(op, cx); }
              catch (e) { view.note = String(e?.message ?? e); }
              cx.notify();
            });
          }
        }
      } catch (e) { console.warn("my-files poll:", String(e?.message ?? e)); }
    }
  });
}
