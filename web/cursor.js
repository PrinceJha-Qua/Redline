/* The red pen: a small ink square that follows the mouse, wraps whatever you can click in a red
   bracketed box, and turns into a highlighter when you press on empty page. Mouse only: nothing
   happens on touch screens, and it holds still for prefers-reduced-motion. No dependencies. */
(() => {
  const fine = matchMedia("(hover: hover) and (pointer: fine)");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const SNAP = 'a[href], button, summary, select, label[for], [role="button"], [role="tab"], input[type="checkbox"], input[type="radio"], input[type="submit"], input[type="button"]';
  const TEXT = 'input, textarea, [contenteditable=""], [contenteditable="true"]';
  // places where people select and copy text keep normal selection instead of the highlighter
  const NOINK = '.pane, pre, code, kbd, .doc, [data-no-ink]';
  const PAD = 6, DOT = 12, FADE = 900;

  let on = false, pen, ink, cx, raf = 0;
  let mx = -99, my = -99, seen = false, target = null, overText = false;
  const cur = { x: -99, y: -99, w: DOT, h: DOT };
  let strokes = [], live = null;

  function build() {
    pen = document.createElement("div");
    pen.className = "rl-pen";
    pen.setAttribute("aria-hidden", "true");
    ink = document.createElement("canvas");
    ink.className = "rl-ink";
    ink.setAttribute("aria-hidden", "true");
    cx = ink.getContext("2d");
    document.body.append(ink, pen);
  }

  function size() {
    const d = devicePixelRatio || 1;
    ink.width = innerWidth * d; ink.height = innerHeight * d;
    cx.setTransform(d, 0, 0, d, 0, 0);
    kick();
  }

  function enable() {
    if (on) return;
    on = true;
    if (!pen) build();
    document.documentElement.classList.add("rl-cursor");
    addEventListener("pointermove", move, { passive: true });
    addEventListener("pointerdown", down);
    addEventListener("pointerup", up);
    addEventListener("pointercancel", up);
    addEventListener("mousedown", noSelect);
    addEventListener("resize", size);
    addEventListener("scroll", kick, { passive: true });
    document.addEventListener("pointerover", over);
    document.documentElement.addEventListener("pointerleave", leave);
    size();
  }

  function disable() {
    if (!on) return;
    on = false;
    document.documentElement.classList.remove("rl-cursor");
    removeEventListener("pointermove", move);
    removeEventListener("pointerdown", down);
    removeEventListener("pointerup", up);
    removeEventListener("pointercancel", up);
    removeEventListener("mousedown", noSelect);
    removeEventListener("resize", size);
    removeEventListener("scroll", kick);
    document.removeEventListener("pointerover", over);
    document.documentElement.removeEventListener("pointerleave", leave);
    pen.classList.remove("on", "snap", "draw");
    strokes = []; live = null; seen = false;
    cx.clearRect(0, 0, innerWidth, innerHeight);
  }

  function snapTarget(el) {
    if (!el || !el.closest) return null;
    const t = el.closest(SNAP);
    if (!t || t.disabled) return null;
    const r = t.getBoundingClientRect();
    // a whole panel that happens to be clickable is too big to circle; fall back to the dot
    if (r.width > innerWidth * 0.7 || r.height > innerHeight * 0.6) return null;
    return t;
  }

  function over(e) {
    if (e.pointerType !== "mouse") return;
    target = snapTarget(e.target);
    overText = !target && !!(e.target.closest && e.target.closest(TEXT));
    kick();
  }

  function move(e) {
    if (e.pointerType !== "mouse") return;
    mx = e.clientX; my = e.clientY;
    if (!seen) { seen = true; cur.x = mx - DOT / 2; cur.y = my - DOT / 2; }
    if (live) {
      const p = live.pts[live.pts.length - 1], x = mx + scrollX, y = my + scrollY;
      if (Math.hypot(x - p.x, y - p.y) > 2) live.pts.push({ x, y });
    }
    kick();
  }

  function leave() { seen = false; pen.classList.remove("on"); }

  function down(e) {
    if (e.pointerType !== "mouse" || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (target || overText || (e.target.closest && e.target.closest(SNAP + "," + TEXT + ",label," + NOINK))) return;
    live = { pts: [{ x: e.clientX + scrollX, y: e.clientY + scrollY }], end: 0 };
    strokes.push(live);
    pen.classList.add("draw");
    kick();
  }

  // a highlighter stroke should not also drag out a text selection underneath it
  function noSelect(e) { if (live) e.preventDefault(); }

  function up() {
    if (!live) return;
    live.end = performance.now();
    live = null;
    pen.classList.remove("draw");
    kick();
  }

  function kick() { if (on && !raf) raf = requestAnimationFrame(frame); }

  function frame(now) {
    raf = 0;
    let busy = false;

    // the pen
    pen.classList.toggle("on", seen && !overText);
    if (target && !document.contains(target)) target = null;
    let tx, ty, tw, th;
    if (target && !live) {
      const r = target.getBoundingClientRect();
      tw = r.width + PAD * 2; th = r.height + PAD * 2;
      // lean a little toward the mouse so the box feels attached to it
      tx = r.left - PAD + (mx - (r.left + r.width / 2)) * 0.06;
      ty = r.top - PAD + (my - (r.top + r.height / 2)) * 0.06;
      pen.style.borderRadius = (parseFloat(getComputedStyle(target).borderRadius) || 0) + 4 + "px";
    } else {
      tx = mx - DOT / 2; ty = my - DOT / 2; tw = DOT; th = DOT;
      pen.style.borderRadius = "";
    }
    pen.classList.toggle("snap", !!target && !live);
    const k = still.matches ? 1 : 0.3;
    for (const [key, val] of [["x", tx], ["y", ty], ["w", tw], ["h", th]]) {
      cur[key] += (val - cur[key]) * k;
      if (Math.abs(val - cur[key]) > 0.3) busy = true; else cur[key] = val;
    }
    pen.style.transform = `translate3d(${cur.x}px, ${cur.y}px, 0)`;
    pen.style.width = cur.w + "px"; pen.style.height = cur.h + "px";

    // the highlighter
    cx.clearRect(0, 0, innerWidth, innerHeight);
    strokes = strokes.filter((s) => !s.end || now - s.end < FADE);
    cx.lineCap = "square"; cx.lineJoin = "round"; cx.strokeStyle = cx.fillStyle = "#ffc53d";
    for (const s of strokes) {
      const age = s.end ? (now - s.end) / FADE : 0;
      cx.globalAlpha = still.matches ? 1 : 1 - age * age;
      const w = 20;
      if (s.pts.length < 2) {
        // a click without a drag leaves a short dab
        const p = s.pts[0];
        cx.fillRect(p.x - scrollX - 16, p.y - scrollY - w / 2, 32, w);
      } else {
        cx.lineWidth = w;
        cx.beginPath();
        cx.moveTo(s.pts[0].x - scrollX, s.pts[0].y - scrollY);
        for (const p of s.pts) cx.lineTo(p.x - scrollX, p.y - scrollY);
        cx.stroke();
      }
    }
    cx.globalAlpha = 1;
    if (strokes.some((s) => s.end)) busy = true;

    if (busy) kick();
  }

  const sync = () => (fine.matches ? enable() : disable());
  fine.addEventListener ? fine.addEventListener("change", sync) : fine.addListener(sync);
  if (document.body) sync(); else addEventListener("DOMContentLoaded", sync);
})();
