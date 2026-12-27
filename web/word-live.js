"use strict";
// Citation spellcheck for Word: reads each paragraph as it changes, asks Redline on this machine about the
// citations in it, and underlines the ones that are wrong. This file is the engine and has no page code, so the
// tests can run it against a stand-in for Word (tests/word/). word.js draws the task pane.
//
// Word draws the underlines (its "critique" annotations, WordApi 1.7). They are not part of the document:
// they are never saved, printed or sent with it.
(function (root) {
  const SETTLE_MS = 600;          // check this long after the last keystroke
  const MAX_WAIT_MS = 2500;       // or this long after the first, if the typing never pauses
  const HELD_MS = 8000;           // a citation left at the cursor this long counts as finished
  const NOTES_MS = 10000;         // Word may not report edits inside footnotes, so they are read again
  const MAX_CHUNK = 100000;       // characters per request (the server takes 200,000)
  const FULL_READ = 40;           // more changed paragraphs than this (a paste): read the whole document

  const COLORS = { fake: "Red", overruled: "Lavender", detail: "Blue" };

  // One character out for each UTF-16 unit in, so positions in the reply are positions in Word's text.
  // (Python counts an emoji as one character and JavaScript as two.)
  function clean(text) {
    return text.replace(/[\ud800-\udfff]/g, "\ufffd").replace(/[\u0000-\u001f\u00a0\u2000-\u200b\u202f\u205f\u3000]/g, " ")
      .replace(/\u2011/g, "-");
  }
  const same = (a, b) => clean(a).replace(/\s+/g, " ").trim() === clean(b).replace(/\s+/g, " ").trim();

  function kindOf(c) {
    if (c.verdict === "FABRICATED") return "fake";
    if (c.verdict === "UNVERIFIABLE") return "unknown";
    if (c.status === "overruled" || c.status === "overruled in part") return "overruled";
    if ((c.warnings || []).length) return "detail";
    if (c.status === "caution") return "caution";
    return "good";
  }

  // Where a citation stops being typed: its own text for a wrong page, or through the pin cite and the
  // "(9th Cir. 2019)" when that is what is wrong.
  function typedEnd(text, f) {
    if (f.kind === "fake") return f.end;
    return f.end + /^(?:[^.;()]{0,60}\([^)]{0,60}\)?|[,\s\d\u2013-]*)/.exec(text.slice(f.end))[0].length;
  }

  // One suggestion is safe to offer in Word's own popup. Several real cases with the same name are not:
  // the popup cannot show which court each came from, so those are listed in the pane.
  const popupFix = (f) => (f.fixes && f.fixes.length === 1 ? [f.fixes[0].cite] : []);
  const signature = (f) => [f.kind, f.text, f.nth, popupFix(f).join()].join("|");

  class Live {
    constructor({ Word, fetch, supports, onUpdate, now }) {
      Object.assign(this, { Word, fetch, supports, onUpdate: onUpdate || (() => {}), now: now || Date.now });
      this.paras = new Map();     // key -> {text, findings, drawn: Map(annotation id -> signature), note}
      this.order = [];
      this.dirty = new Set();
      this.held = new Map();      // key -> when it was first held
      this.dismissed = new Set();
      this.fixes = new Map();
      this.handlers = [];
      this.sweepWanted = false;
      this.state = { phase: "starting", error: null, underlines: supports("1.7") ? "on" : "old", notes: "ok" };
      this.queue = Promise.resolve();
    }

    async start() {
      await this.Word.run(async (ctx) => {
        const d = ctx.document;
        this.handlers.push(
          d.onParagraphChanged.add(async (e) => this.touch(e.uniqueLocalIds)),
          d.onParagraphAdded.add(async (e) => this.touch(e.uniqueLocalIds)),
          d.onParagraphDeleted.add(async (e) => this.forget(e.uniqueLocalIds)));
        if (this.supports("1.7")) this.handlers.push(d.onAnnotationClicked.add(async (e) => this.clicked(e.id)));
        if (this.supports("1.8")) this.handlers.push(d.onAnnotationPopupAction.add(async (e) => this.popup(e)));
        await ctx.sync();
      });
      this.notesTimer = setInterval(() => this.run(() => this.readNotes()), NOTES_MS);
      return this.recheck();
    }

    async stop() {
      this.stopped = true;
      clearInterval(this.notesTimer);
      clearTimeout(this.timer);
      clearTimeout(this.heldTimer);
      clearTimeout(this.retry);
      for (const h of this.handlers.splice(0)) {
        try { await this.Word.run(h.context, async (ctx) => { h.remove(); await ctx.sync(); }); } catch (_) { /* already gone */ }
      }
      await this.run(async () => {
        for (const p of this.paras.values()) p.findings = [];
        await this.draw([...this.paras.keys()]);
        this.paras.clear();
        this.order = [];
      });
    }

    // ---- what changed ----------------------------------------------------------------------------

    touch(ids) {
      if (!ids || !ids.length) return;
      ids.forEach((id) => this.dirty.add(id));
      if (ids.some((id) => !this.paras.has(id))) this.orderStale = true;
      this.schedule();
    }

    forget(ids) {
      (ids || []).forEach((id) => { this.paras.delete(id); this.dirty.delete(id); this.held.delete(id); });
      this.order = this.order.filter((k) => this.paras.has(k));
      this.changed();
    }

    // The cursor moved: a citation that was still being typed may be finished.
    moved() {
      if (this.held.size) { this.held.forEach((_, k) => this.dirty.add(k)); this.schedule(); }
    }

    schedule() {
      const t = this.now();
      if (!this.firstTouch) this.firstTouch = t;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.flush(), Math.max(0, Math.min(SETTLE_MS, this.firstTouch + MAX_WAIT_MS - t)));
    }

    flush() {
      clearTimeout(this.timer);
      this.firstTouch = 0;
      const ids = [...this.dirty];
      this.dirty.clear();
      return this.run(() => (this.sweepWanted || ids.length > FULL_READ ? this.sweep(true) : this.readSome(ids)));
    }

    recheck() { return this.run(() => this.sweep(false)); }

    // One pass at a time: Word and the maps above are only ever touched by one of them.
    run(job) {
      this.queue = this.queue.then(job).then(() => {
        this.state.phase = "live";
        this.state.error = null;
      }, (e) => {
        this.sweepWanted = true;     // something was missed: read everything next time
        this.state.phase = "error";
        this.state.error = e && e.redline ? e.message : `Word reported a problem: ${(e && e.message) || e}`;
        clearTimeout(this.retry);
        this.retry = setTimeout(() => this.flush(), 5000);
      }).then(() => this.changed());
      return this.queue;
    }

    // ---- reading ---------------------------------------------------------------------------------

    async sweep(typing) {
      this.state.phase = "checking";
      this.changed();
      let found = [];
      await this.Word.run(async (ctx) => {
        const list = ctx.document.body.paragraphs;
        list.load("items/text,items/uniqueLocalId");
        await ctx.sync();
        found = list.items.map((p) => ({ key: p.uniqueLocalId, text: p.text }));
      });
      const body = new Set(found.map((p) => p.key));
      const notes = await this.noteTexts();
      const all = [...found, ...notes];
      const keep = new Set(all.map((p) => p.key));
      for (const k of [...this.paras.keys()]) if (!keep.has(k)) { this.paras.delete(k); this.held.delete(k); }
      this.order = all.map((p) => p.key);
      this.orderStale = false;
      await this.check(all.filter((p) => !body.has(p.key) || p.text !== (this.paras.get(p.key) || {}).text || !typing || this.sweepWanted), typing);
      this.sweepWanted = false;
    }

    async readSome(ids) {
      if (!ids.length) return;
      if (this.orderStale) return this.sweep(true);
      const got = [];
      try {
        await this.Word.run(async (ctx) => {
          const list = ids.filter((id) => !this.isNote(id)).map((id) => [id, ctx.document.getParagraphByUniqueLocalId(id)]);
          list.forEach(([, p]) => p.load("text"));
          await ctx.sync();
          list.forEach(([key, p]) => got.push({ key, text: p.text }));
        });
      } catch (_) {
        return this.sweep(true);     // one of them is gone (deleted or merged while we waited)
      }
      for (const id of ids) if (this.isNote(id)) got.push({ key: id, text: this.paras.get(id).text, note: this.paras.get(id).note });
      await this.check(got.filter((p) => this.held.has(p.key) || p.text !== (this.paras.get(p.key) || {}).text), true);
    }

    isNote(key) { return Boolean((this.paras.get(key) || {}).note); }

    async noteTexts() {
      if (!this.supports("1.5")) { this.state.notes = "unread"; return []; }
      const out = [];
      try {
        await this.Word.run(async (ctx) => {
          const sets = ["footnotes", "endnotes"].map((kind) => [kind, ctx.document.body[kind]]);
          sets.forEach(([, s]) => s.load("items"));
          await ctx.sync();
          const lists = [];
          for (const [kind, s] of sets) s.items.forEach((n, i) => lists.push([kind, i, n.body.paragraphs]));
          if (!lists.length) return;
          lists.forEach(([, , ps]) => ps.load("items/text"));
          await ctx.sync();
          for (const [kind, i, ps] of lists) ps.items.forEach((p, j) => out.push({ key: `${kind}:${i}:${j}`, text: p.text, note: { kind, i, j } }));
        });
        this.state.notes = "ok";
      } catch (_) {
        this.state.notes = "unread";
        return [];
      }
      return out;
    }

    async readNotes() {
      const notes = await this.noteTexts();
      const keep = new Set(notes.map((n) => n.key));
      const gone = [...this.paras.keys()].filter((k) => this.isNote(k) && !keep.has(k));
      const changed = notes.filter((n) => n.text !== (this.paras.get(n.key) || {}).text);
      if (this.state.notes !== "ok" || (!gone.length && !changed.length)) return;
      gone.forEach((k) => { this.paras.delete(k); this.held.delete(k); });
      this.order = [...this.order.filter((k) => this.paras.has(k) && !this.isNote(k)), ...notes.map((n) => n.key)];
      await this.check(changed, true);
    }

    // How far into its paragraph the cursor is, so a half-typed "925 F.3d 13" is not called wrong.
    async cursor() {
      let at = null;
      try {
        await this.Word.run(async (ctx) => {
          const end = ctx.document.getSelection().getRange("End");
          const p = end.paragraphs.getFirst();
          const head = p.getRange("Start").expandTo(end);
          p.load("uniqueLocalId");
          head.load("text");
          await ctx.sync();
          at = { key: p.uniqueLocalId, offset: head.text.length };
        });
      } catch (_) { /* the cursor is somewhere Word will not describe, such as a text box */ }
      return at;
    }

    // ---- checking --------------------------------------------------------------------------------

    async ask(text, suggest) {
      let r;
      try {
        r = await this.fetch("/api/check", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, suggest }) });
      } catch (_) {
        throw Object.assign(new Error("Redline is not running. In Terminal, run: redline word"), { redline: true });
      }
      if (!r.ok) throw Object.assign(new Error(`Redline could not check this (${r.status}).`), { redline: true });
      return (await r.json()).citations;
    }

    async check(paras, typing) {
      const results = new Map(paras.map((p) => [p.key, []]));
      let chunk = [], size = 0;
      const send = async () => {
        if (!chunk.length) return;
        let at = 0;
        const starts = chunk.map((p) => { const s = at; at += p.text.length + 2; return s; });
        const cites = await this.ask(chunk.map((p) => clean(p.text)).join("\n\n"), false);
        let i = 0;
        for (const c of cites) {
          while (i + 1 < starts.length && starts[i + 1] <= c.span[0]) i++;
          const start = c.span[0] - starts[i], end = c.span[1] - starts[i], p = chunk[i];
          if (end > p.text.length) continue;    // never let a citation run over a paragraph break
          results.get(p.key).push({ kind: kindOf(c), start, end, text: p.text.slice(start, end), cite: c });
        }
        chunk = []; size = 0;
      };
      for (const p of paras) {
        if (!/\d/.test(p.text) || p.text.length > MAX_CHUNK) {   // no number, no citation
          if (p.text.length > MAX_CHUNK) throw Object.assign(new Error("One paragraph is too long to check."), { redline: true });
          continue;
        }
        if (size + p.text.length > MAX_CHUNK) await send();
        chunk.push(p);
        size += p.text.length + 2;
      }
      await send();

      const flagged = [...results.values()].some((fs) => fs.some((f) => COLORS[f.kind]));
      const cur = typing && flagged ? await this.cursor() : null;
      for (const p of paras) {
        const old = this.paras.get(p.key) || { drawn: new Map() };
        const seen = {};
        let findings = results.get(p.key);
        for (const f of findings) {
          seen[f.text] = (seen[f.text] || 0) + 1;
          Object.assign(f, { nth: seen[f.text] - 1, key: p.key, id: `${p.key}/${f.text}/${seen[f.text]}` });
          f.fixes = this.fixes.get(this.fixKey(f));
        }
        if (cur && cur.key === p.key) {
          const typingNow = findings.filter((f) => COLORS[f.kind] && f.start < cur.offset && cur.offset <= typedEnd(p.text, f));
          const since = this.held.get(p.key) || this.now();
          const waited = old.text === p.text && this.now() - since >= HELD_MS;
          if (typingNow.length && !waited) {
            findings = findings.filter((f) => !typingNow.includes(f));
            this.held.set(p.key, old.text === p.text ? since : this.now());
            clearTimeout(this.heldTimer);
            this.heldTimer = setTimeout(() => this.moved(), HELD_MS);
          } else this.held.delete(p.key);
        } else this.held.delete(p.key);
        this.paras.set(p.key, { text: p.text, findings, drawn: old.drawn, note: p.note });
        if (!this.order.includes(p.key)) this.order.push(p.key);
      }
      const keys = paras.map((p) => p.key);
      await this.draw(keys);
      this.changed();
      this.lookUpFixes(keys);
    }

    // Finding the real case with a name takes about a second, so the underline does not wait for it.
    fixKey(f) { return `${f.cite.name}|${f.cite.text}`; }

    // One at a time, or a draft full of fakes would keep the next keystroke's check waiting.
    lookUpFixes(keys) {
      for (const key of keys) {
        for (const f of (this.paras.get(key) || { findings: [] }).findings) {
          const k = this.fixKey(f);
          if (f.kind !== "fake" || !f.cite.name || this.fixes.has(k)) continue;
          this.fixes.set(k, undefined);
          this.looking = (this.looking || Promise.resolve()).then(async () => {
            if (this.stopped) return;
            const got = await this.ask(`${clean(f.cite.name)}, ${clean(f.text)}`, true);
            this.fixes.set(k, (got[0] && got[0].suggestions) || []);
            await this.run(() => this.offer(k));
          }).catch(() => this.fixes.delete(k));
        }
      }
    }

    async offer(k) {
      const keys = [];
      for (const [key, p] of this.paras) {
        const hit = p.findings.filter((f) => f.kind === "fake" && this.fixKey(f) === k);
        hit.forEach((f) => { f.fixes = this.fixes.get(k); });
        if (hit.some((f) => popupFix(f).length)) keys.push(key);
      }
      await this.draw(keys);
    }

    // ---- underlining -----------------------------------------------------------------------------

    async resolve(ctx, key) {
      const note = (this.paras.get(key) || {}).note;
      if (!note) return ctx.document.getParagraphByUniqueLocalId(key);
      const set = ctx.document.body[note.kind];
      set.load("items");
      await ctx.sync();
      const ps = set.items[note.i].body.paragraphs;
      ps.load("items");
      await ctx.sync();
      return ps.items[note.j];
    }

    wanted(p) {
      return p.findings.filter((f) => COLORS[f.kind] && !this.dismissed.has(f.id));
    }

    critique(f, popup) {
      const c = { colorScheme: COLORS[f.kind], start: f.start, length: f.end - f.start };
      if (popup) c.popupOptions = { brandingTextResourceId: "Redline.Brand", subtitleResourceId: `Redline.${f.kind}.Sub`,
        titleResourceId: `Redline.${f.kind}.Title`, suggestions: popupFix(f) };
      return c;
    }

    async draw(keys) {
      if (this.state.underlines === "old") return;
      for (const key of keys) {
        const p = this.paras.get(key);
        if (!p || (!p.drawn.size && !this.wanted(p).length)) continue;
        await this.drawOne(key, p);
      }
    }

    async drawOne(key, p) {
      const want = this.wanted(p);
      let stale = false, missing = [];
      try {
        await this.Word.run(async (ctx) => {
          const para = await this.resolve(ctx, key);
          const have = para.getAnnotations();
          para.load("text");
          have.load("items/id,items/state");
          await ctx.sync();
          if (para.text !== p.text) { stale = true; return; }   // typed on since: the next pass will do it
          const left = new Set(want.map(signature));
          const alive = new Map();
          for (const a of have.items) {
            const sig = p.drawn.get(a.id);
            if (sig && a.state === "Created" && left.delete(sig)) alive.set(a.id, sig);
            else if (sig) a.delete();
          }
          p.drawn = alive;
          missing = want.filter((f) => left.has(signature(f)));
          await ctx.sync();
        });
      } catch (_) {
        missing = want;
      }
      if (stale) { this.touch([key]); return; }
      want.forEach((f) => { f.drawn = !missing.includes(f); });
      if (!missing.length) return;
      for (const popup of this.supports("1.8") && !this.noPopup ? [true, false] : [false]) {
        try {
          await this.insert(key, p, missing, popup);
          if (!popup && this.supports("1.8")) this.noPopup = true;   // it takes the underline but not the popup
          this.everDrawn = true;
          this.state.underlines = "on";
          return;
        } catch (_) {
          if (popup) continue;
        }
      }
      // Word refused. In the body, on a first try, that is what a one-time-purchase Word does.
      if (!this.everDrawn && !p.note) this.state.underlines = "refused";
    }

    async insert(key, p, findings, popup) {
      await this.Word.run(async (ctx) => {
        const para = await this.resolve(ctx, key);
        const ids = para.insertAnnotations({ critiques: findings.map((f) => this.critique(f, popup)) });
        await ctx.sync();
        const added = ids.value.map((id, i) => ({ id, f: findings[i], a: ctx.document.getAnnotationById(id) }));
        added.forEach(({ id, f }) => { p.drawn.set(id, signature(f)); f.drawn = true; });
        // Read back what Word underlined. If a field or hidden text shifted the count, take the line away:
        // a red line under the wrong words is worse than none, and the pane still lists the citation.
        try {
          added.forEach((x) => { x.range = x.a.critiqueAnnotation.range; x.range.load("text"); });
          await ctx.sync();
        } catch (_) { return; }
        const wrong = added.filter((x) => !same(x.range.text, x.f.text));
        if (!wrong.length) return;
        wrong.forEach((x) => { x.a.delete(); p.drawn.delete(x.id); x.f.drawn = false; });
        await ctx.sync();
      });
    }

    // ---- what the person does ----------------------------------------------------------------------

    byAnnotation(id) {
      for (const p of this.paras.values()) {
        const sig = p.drawn.get(id);
        if (sig) return p.findings.find((f) => signature(f) === sig) || null;
      }
      return null;
    }

    clicked(id) {
      const f = this.byAnnotation(id);
      if (f) { this.focus = f.id; this.changed(); }
    }

    popup(e) {
      const f = this.byAnnotation(e.id);
      if (f && /^reject/i.test(e.action)) return this.dismiss(f);
    }

    dismiss(f) {
      this.dismissed.add(f.id);
      return this.run(() => this.draw([f.key]));
    }

    restore(f) {
      this.dismissed.delete(f.id);
      return this.run(() => this.draw([f.key]));
    }

    // The nth place this citation's text appears in its paragraph.
    async range(ctx, f) {
      const hits = (await this.resolve(ctx, f.key)).search(f.text, { matchCase: true });
      hits.load("items");
      await ctx.sync();
      return hits.items[f.nth] || null;
    }

    show(f) {
      return this.run(() => this.Word.run(async (ctx) => {
        const r = await this.range(ctx, f);
        if (r) { r.select(); await ctx.sync(); }
      }));
    }

    async use(f, cite) {
      await this.run(() => this.Word.run(async (ctx) => {
        const r = await this.range(ctx, f);
        if (!r) return;
        r.insertText(cite, "Replace");
        await ctx.sync();
      }));
      if (this.isNote(f.key)) return this.run(() => this.readNotes());
      this.touch([f.key]);
    }

    // ---- what the pane shows ------------------------------------------------------------------------

    changed() {
      const all = this.order.flatMap((k) => (this.paras.get(k) || { findings: [] }).findings);
      const n = {};
      all.forEach((f) => { f.dismissed = this.dismissed.has(f.id); n[f.kind] = (n[f.kind] || 0) + 1; });
      this.onUpdate({ ...this.state, findings: all, counts: n, focus: this.focus });
      this.focus = null;
    }
  }

  const api = { Live, clean, kindOf, typedEnd, COLORS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.RedlineLive = api;
})(typeof self !== "undefined" ? self : globalThis);
