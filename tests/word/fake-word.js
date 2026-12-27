"use strict";
// A stand-in for Word, just large enough to run web/word-live.js. Like Word, it answers only at sync(), and
// reading a property that was not loaded is an error. It follows Microsoft's published API; it is not Word, so
// a pass here does not show that Word itself behaves the same way.

function proxy(ctx, get, methods) {
  const loaded = {};
  return new Proxy({}, {
    get(_, k) {
      if (k === "then" || typeof k === "symbol") return undefined;
      if (k === "load") return (names) => { ctx.ops.push(() => String(names).split(",").forEach((n) => { loaded[n.split("/")[0]] = true; get("exists"); })); };
      if (k in methods) return methods[k];
      if (!loaded[k]) throw new Error(`PropertyNotLoaded: ${String(k)}`);
      return get(k);
    },
  });
}

class FakeWord {
  constructor(paras, { notes = [], refuse = null, shift = 0 } = {}) {
    this.n = 0;
    this.paras = paras.map((t) => this.make(t));
    this.notes = notes.map((ps) => ps.map((t) => this.make(t)));
    this.events = {};
    this.refuse = refuse;        // "all": no underlines (one-time purchase); "popup": underlines, but no popups
    this.shift = shift;          // Word counting characters differently from the text it reports
    this.cursor = null;          // [paragraph, offset]
    this.selected = null;
    this.inserts = 0;
  }
  make(text) { return { id: `p${++this.n}`, text, notes: [], gone: false }; }

  // ---- the person at the keyboard
  fire(name, args) { return Promise.all((this.events[name] || []).map((h) => h(args))); }
  type(i, at, s, del = 0) {
    const p = this.paras[i];
    p.text = p.text.slice(0, at) + s + p.text.slice(at + del);
    p.notes = p.notes.filter((a) => a.start >= at + del || a.start + a.length <= at)
      .map((a) => (a.start >= at + del ? { ...a, start: a.start + s.length - del } : a));
    this.cursor = [p, at + s.length];
    return this.fire("onParagraphChanged", { uniqueLocalIds: [p.id] });
  }
  add(i, text) {
    const p = this.make(text);
    this.paras.splice(i, 0, p);
    return this.fire("onParagraphAdded", { uniqueLocalIds: [p.id] });
  }
  remove(i) {
    const [p] = this.paras.splice(i, 1);
    p.gone = true;
    return this.fire("onParagraphDeleted", { uniqueLocalIds: [p.id] });
  }
  lines(p) { return p.notes.map((a) => [a.colorScheme, p.text.slice(a.start, a.start + a.length)]); }
  accept(p, a) {
    p.text = p.text.slice(0, a.start) + a.popupOptions.suggestions[0] + p.text.slice(a.start + a.length);
    p.notes = p.notes.filter((x) => x !== a);
    return this.fire("onParagraphChanged", { uniqueLocalIds: [p.id] });
  }

  // ---- the API
  async run(a, b) {
    const ctx = { ops: [] };
    ctx.sync = async () => { await null; const ops = ctx.ops; ctx.ops = []; for (const op of ops) op(); };
    ctx.document = this.document(ctx);
    const r = await (b || a)(ctx);
    await ctx.sync();
    return r;
  }
  document(ctx) {
    const doc = {
      body: { paragraphs: this.list(ctx, () => this.paras, (p) => this.para(ctx, () => p)) },
      getParagraphByUniqueLocalId: (id) => this.para(ctx, () => {
        const p = this.paras.find((x) => x.id === id);
        if (!p) throw new Error("ItemNotFound");
        return p;
      }),
      getAnnotationById: (id) => this.annotation(ctx, () => [...this.paras, ...this.notes.flat()].flatMap((p) => p.notes.map((a) => [p, a])).find(([, a]) => a.id === id)),
      getSelection: () => ({ getRange: () => this.caret(ctx) }),
    };
    doc.body.footnotes = this.list(ctx, () => this.notes, (n) => ({ body: { paragraphs: this.list(ctx, () => n, (p) => this.para(ctx, () => p)) } }));
    doc.body.endnotes = this.list(ctx, () => [], () => null);
    for (const e of ["onParagraphChanged", "onParagraphAdded", "onParagraphDeleted", "onAnnotationClicked", "onAnnotationPopupAction"]) {
      doc[e] = { add: (h) => { (this.events[e] = this.events[e] || []).push(h); return { context: ctx, remove: () => { this.events[e] = this.events[e].filter((x) => x !== h); } }; } };
    }
    return doc;
  }
  list(ctx, items, wrap) {
    let out = null;
    return { load: (names) => ctx.ops.push(() => {
      out = items().map((x) => { const w = wrap(x); if (w.load && /items\//.test(names)) w.load(String(names).replace(/items\//g, "")); return w; });
      const more = ctx.ops; ctx.ops = []; more.forEach((op) => op());
    }), get items() { if (!out) throw new Error("PropertyNotLoaded: items"); return out; } };
  }
  range(ctx, text, more) { return proxy(ctx, (k) => (k === "text" ? text() : null), more || {}); }
  caret(ctx) {
    const at = () => { if (!this.cursor) throw new Error("no cursor"); return this.cursor; };
    return { caret: true, paragraphs: { getFirst: () => this.para(ctx, () => at()[0]) }, at };
  }
  para(ctx, find) {
    return proxy(ctx, (k) => ({ text: find().text, uniqueLocalId: find().id }[k]), {
      getRange: () => ({ expandTo: (c) => this.range(ctx, () => find().text.slice(0, c.at()[1])) }),
      getAnnotations: () => this.list(ctx, () => { if (this.refuse === "all") throw new Error("GeneralException"); return find().notes.map((a) => [find(), a]); }, (pa) => this.annotation(ctx, () => pa)),
      insertAnnotations: ({ critiques }) => {
        const result = { value: null };
        ctx.ops.push(() => {
          if (this.refuse === "all" || (this.refuse === "popup" && critiques.some((c) => c.popupOptions))) throw new Error("GeneralException");
          this.inserts++;
          result.value = critiques.map((c) => {
            const id = `a${++this.n}`;
            find().notes.push({ ...c, id, start: c.start + this.shift });
            return id;
          });
        });
        return result;
      },
      search: (s) => this.list(ctx, () => { const out = []; for (let i = find().text.indexOf(s); i >= 0; i = find().text.indexOf(s, i + 1)) out.push(i); return out; },
        (i) => ({ select: () => ctx.ops.push(() => { this.selected = [find(), i, s]; }),
          insertText: (t) => ctx.ops.push(() => { const p = find(); this.type(this.paras.indexOf(p), i, t, s.length); }) })),
    });
  }
  annotation(ctx, find) {
    return Object.assign(proxy(ctx, (k) => ({ id: find()[1].id, state: "Created" }[k]), {
      delete: () => ctx.ops.push(() => { const [p, a] = find(); p.notes = p.notes.filter((x) => x.id !== a.id); }),
      critiqueAnnotation: { range: this.range(ctx, () => { const [p, a] = find(); return p.text.slice(a.start, a.start + a.length); }) },
    }));
  }
}

module.exports = { FakeWord };
