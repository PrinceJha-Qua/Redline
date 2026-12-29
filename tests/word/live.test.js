"use strict";
// Run by tests/test_word.py against a real Redline server over the add-in's own https certificate.
const test = require("node:test");
const assert = require("node:assert");
const { Live } = require("../../web/word-live.js");
const { FakeWord } = require("./fake-word.js");

const SERVER = process.env.REDLINE_URL;
const FAKE = "Tolling applies. Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019).";
const OVERRULED = "Deference is due. Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984).";
const GOOD = "Speech is protected. Tinker v. Des Moines Indep. Cmty. Sch. Dist., 393 U.S. 503 (1969).";
const opened = [];
test.afterEach(() => Promise.all(opened.splice(0).map((l) => l.stop())));   // or a failed test's timers keep Node running
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

async function open(paras, opts = {}) {
  const word = new FakeWord(paras, opts);
  const seen = { updates: 0, sent: [] };
  const clock = { t: null };
  const live = new Live({ Word: { run: (a, b) => word.run(a, b) }, supports: (v) => Number(v.split(".")[1]) <= (opts.api || 9),
    now: () => (clock.t == null ? Date.now() : clock.t),
    fetch: (u, o) => { seen.sent.push(JSON.parse(o.body)); if (opts.down && opts.down()) return Promise.reject(new Error("refused")); return fetch(SERVER + u, o); },
    onUpdate: (s) => { seen.updates++; seen.state = s; } });
  opened.push(live);
  await live.start();
  const settle = async () => { await live.flush(); await live.queue; };
  return { word, live, seen, settle, clock, end: () => live.stop() };
}

test("opening a document underlines the fake and the overruled case, and leaves the good one alone", async () => {
  const d = await open([FAKE, OVERRULED, GOOD, "No citation in 2024."]);
  assert.deepEqual(d.word.paras.map((p) => d.word.lines(p)), [[["Red", "925 F.3d 1339"]], [["Lavender", "467 U.S. 837"]], [], []]);
  assert.match(d.seen.state.findings[0].cite.reason, /J\.D\. v\. Azar/);
  await d.end();
  assert.deepEqual(d.word.paras.flatMap((p) => p.notes), [], "stopping takes every underline away");
});

test("typing a citation: nothing while the page is being typed, red once the cursor moves on", async () => {
  const d = await open(["Tolling applies. "]);
  for (const s of ["Varghese v. China Southern Airlines Co., ", "925 F.3d 1", "33", "9"]) {
    d.word.type(0, d.word.paras[0].text.length, s);
    await d.settle();
    assert.deepEqual(d.word.lines(d.word.paras[0]), [], `too early after ${JSON.stringify(s)}`);
  }
  assert.equal(d.seen.state.findings.length, 0);
  d.word.type(0, d.word.paras[0].text.length, " (11th Cir. 2019).");
  await d.settle();
  assert.deepEqual(d.word.lines(d.word.paras[0]), [["Red", "925 F.3d 1339"]]);
  await d.end();
});

test("a citation left at the cursor is flagged when the cursor moves, or after eight seconds", async () => {
  const d = await open(["See ", "Next."]);
  const cite = "Varghese v. China Southern Airlines Co., 925 F.3d 1339";
  d.clock.t = 1000;
  d.word.type(0, 4, cite);
  await d.settle();
  assert.equal(d.word.paras[0].notes.length, 0);
  d.word.cursor = [d.word.paras[1], 0];
  d.live.moved();
  await d.settle();
  assert.equal(d.word.paras[0].notes.length, 1);

  d.word.type(0, 4 + cite.length, "0");
  await d.settle();
  d.word.type(0, 4 + cite.length, "", 1);
  await d.settle();
  assert.equal(d.word.paras[0].notes.length, 0, "editing the page number takes the line away");
  d.clock.t += 9000;
  d.live.moved();
  await d.settle();
  assert.equal(d.word.paras[0].notes.length, 1);
  await d.end();
});

test("the underline goes when the citation is corrected, and typing elsewhere does not redraw it", async () => {
  const d = await open([FAKE]);
  const before = d.word.inserts;
  d.word.type(0, 0, "Again, 😀 ");
  await d.settle();
  assert.deepEqual(d.word.lines(d.word.paras[0]), [["Red", "925 F.3d 1339"]]);
  assert.equal(d.word.inserts, before);
  d.word.type(0, d.word.paras[0].text.indexOf("Varghese"), "J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019).", 200);
  await d.settle();
  assert.deepEqual(d.word.lines(d.word.paras[0]), []);
  await d.end();
});

test("only the paragraph that changed is sent", async () => {
  const d = await open([FAKE, GOOD]);
  await wait(50);
  d.seen.sent.length = 0;
  d.word.type(1, 0, "Also. ");
  await d.settle();
  assert.deepEqual(d.seen.sent.map((b) => b.text), ["Also. " + GOOD]);
  await d.end();
});

test("emoji and non-breaking spaces before a citation do not move the underline", async () => {
  const d = await open(["😀😀 Note\u00a0well: Varghese v. China Southern Airlines Co., 925\u00a0F.3d\u00a01339 (11th Cir. 2019)."]);
  assert.deepEqual(d.word.lines(d.word.paras[0]), [["Red", "925\u00a0F.3d\u00a01339"]]);
  await d.end();
});

test("a wrong page or year is marked as a detail", async () => {
  const d = await open(["Roe v. Wade, 410 U.S. 113, 999 (1973).", "Tinker v. Des Moines Indep. Cmty. Sch. Dist., 393 U.S. 503 (1975)."]);
  assert.deepEqual(d.word.lines(d.word.paras[1]), [["Blue", "393 U.S. 503"]]);
  assert.deepEqual(d.word.lines(d.word.paras[0]), [["Lavender", "410 U.S. 113"]], "overruled matters more");
  assert.match(d.seen.state.findings[1].cite.warnings[0], /decided 1969/);
  await d.end();
});

test("the one real case with the cited name is offered in Word's popup, and accepting it clears the line", async () => {
  const d = await open(["Campbell v. Air Jamaica Ltd., 925 F.3d 1339 (11th Cir. 2014)."]);
  const p = d.word.paras[0];
  for (let i = 0; i < 100 && !(p.notes[0] && p.notes[0].popupOptions.suggestions.length); i++) await wait(100);
  assert.deepEqual(p.notes[0].popupOptions.suggestions, ["760 F.3d 1165"]);
  assert.equal(p.notes.length, 1);
  d.word.accept(p, p.notes[0]);
  await d.settle();
  assert.equal(p.text, "Campbell v. Air Jamaica Ltd., 760 F.3d 1165 (11th Cir. 2014).");
  assert.deepEqual(d.word.lines(p), []);
  await d.end();
});

test("dismissing works from the popup and the pane, and can be undone", async () => {
  const d = await open([FAKE]);
  const p = d.word.paras[0];
  await d.word.fire("onAnnotationPopupAction", { id: p.notes[0].id, action: "Reject" });
  await d.live.queue;
  assert.equal(p.notes.length, 0);
  const f = d.seen.state.findings[0];
  assert.equal(f.dismissed, true);
  await d.live.restore(f);
  assert.equal(p.notes.length, 1);
  await d.end();
});

test("footnotes are checked, and edits to them are found without an event", async () => {
  const d = await open(["Text."], { notes: [["See Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019)."], ["Plain."]] });
  assert.deepEqual(d.word.lines(d.word.notes[0][0]), [["Red", "925 F.3d 1339"]]);
  d.word.notes[1][0].text = OVERRULED;
  await d.live.run(() => d.live.readNotes());
  assert.deepEqual(d.word.lines(d.word.notes[1][0]), [["Lavender", "467 U.S. 837"]]);
  await d.end();
});

test("pasted, deleted and merged paragraphs are followed", async () => {
  const d = await open(["One.", GOOD]);
  d.word.add(1, FAKE);
  await d.settle();
  assert.equal(d.word.paras[1].notes.length, 1);
  assert.equal(d.seen.state.counts.fake, 1);
  d.word.remove(1);
  await d.settle();
  assert.equal(d.seen.state.counts.fake, undefined);
  d.live.touch(["never-existed"]);
  await d.settle();
  assert.equal(d.seen.state.phase, "live");
  await d.end();
});

test("when Word refuses the underlines or the popup, the list still works", async () => {
  const all = await open([FAKE], { refuse: "all" });
  assert.equal(all.seen.state.underlines, "refused");
  assert.equal(all.seen.state.findings[0].kind, "fake");
  await all.end();
  const popup = await open([FAKE], { refuse: "popup" });
  assert.deepEqual(popup.word.lines(popup.word.paras[0]), [["Red", "925 F.3d 1339"]]);
  await popup.end();
  const old = await open([FAKE], { api: 6 });
  assert.equal(old.seen.state.underlines, "old");
  assert.equal(old.seen.state.counts.fake, 1);
  await old.end();
});

test("a line that lands on the wrong words is taken away, not left there", async () => {
  const d = await open([FAKE], { shift: 3 });
  assert.deepEqual(d.word.paras[0].notes, []);
  assert.equal(d.seen.state.findings[0].drawn, false);
  await d.end();
});

test("if Redline stops, the pane says so, and nothing is missed when it is back", async () => {
  let down = false;
  const d = await open([GOOD], { down: () => down });
  down = true;
  d.word.type(0, 0, FAKE + " ");
  await d.settle();
  assert.equal(d.seen.state.phase, "error");
  assert.match(d.seen.state.error, /redline word/);
  down = false;
  await d.settle();
  assert.equal(d.seen.state.phase, "live");
  assert.equal(d.word.paras[0].notes.length, 1);
  clearTimeout(d.live.retry);
  await d.end();
});

test("show and use act on the right copy of a repeated citation", async () => {
  const d = await open([FAKE + " Again: " + FAKE.slice(17)]);
  const second = d.seen.state.findings[1];
  await d.live.show(second);
  assert.equal(d.word.selected[1], d.word.paras[0].text.lastIndexOf("925 F.3d"));
  await d.live.use(second, "925 F.3d 1291");
  assert.equal(d.word.paras[0].text.split("925 F.3d 1339").length, 2);
  assert.ok(d.word.paras[0].text.indexOf("1339") < d.word.paras[0].text.indexOf("925 F.3d 1291"));
  await d.settle();
  await d.end();
});
