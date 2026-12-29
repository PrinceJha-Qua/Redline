"use strict";

(() => {
  if (window.__REDLINE_LENS_LOADED__) return;
  window.__REDLINE_LENS_LOADED__ = true;

  const MAX_CHUNK = 50000;
  const DEBOUNCE_MS = 800;
  const SKIP_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "TEXTAREA", "INPUT", "SELECT", "OPTION", "SVG",
  ]);
  const BLOCK_TAGS = new Set([
    "ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "DD", "DIV", "DL", "DT", "FIELDSET",
    "FIGCAPTION", "FIGURE", "FOOTER", "FORM", "H1", "H2", "H3", "H4", "H5", "H6",
    "HEADER", "HR", "LI", "MAIN", "NAV", "OL", "P", "PRE", "SECTION", "TABLE", "TD",
    "TH", "TR", "UL",
  ]);

  const markData = new WeakMap();
  let autoEnabled = false;
  let observer = null;
  let debounceTimer = null;
  let checking = false;
  let pendingRecheck = false;
  let skippedTotal = 0;
  let currentServerUrl = "http://127.0.0.1:8000";
  let cardEl = null;
  let hideTimer = null;

  function siteKey() {
    return location.protocol === "file:" ? `file:${location.pathname}` : (location.host || location.origin);
  }

  function blockAncestor(node) {
    let el = node.parentElement;
    while (el && el !== document.body) {
      if (BLOCK_TAGS.has(el.tagName)) return el;
      el = el.parentElement;
    }
    return document.body;
  }

  function isVisibleTextNode(node) {
    if (!node.nodeValue || !node.nodeValue.trim()) return false;
    let el = node.parentElement;
    if (!el) return false;
    if (el.closest(".redline-mark, .redline-card, [hidden], script, style, noscript, template, textarea, input, select, [contenteditable='true'], [contenteditable='']")) {
      return false;
    }
    while (el && el !== document.documentElement) {
      if (SKIP_TAGS.has(el.tagName)) return false;
      const st = getComputedStyle(el);
      if (st.display === "none" || st.visibility === "hidden") return false;
      el = el.parentElement;
    }
    return true;
  }

  function collectChunks() {
    if (!document.body) return [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        return isVisibleTextNode(node) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
      },
    });

    const nodes = [];
    let n;
    while ((n = walker.nextNode())) nodes.push(n);

    const chunks = [];
    let buf = "";
    let entries = [];
    let prevBlock = null;

    function flush() {
      if (entries.length) {
        chunks.push({ text: buf, entries });
        buf = "";
        entries = [];
        prevBlock = null;
      }
    }

    for (const node of nodes) {
      const val = node.nodeValue;
      const blk = blockAncestor(node);
      const sep = entries.length === 0 ? "" : (blk !== prevBlock ? "\n\n" : "");
      if (entries.length > 0 && buf.length + sep.length + val.length > MAX_CHUNK) {
        flush();
      }
      if (val.length > MAX_CHUNK) {
        // Rare single giant text node: chunk without crossing MAX_CHUNK
        let pos = 0;
        while (pos < val.length) {
          const piece = val.slice(pos, pos + MAX_CHUNK);
          chunks.push({ text: piece, entries: [{ node, start: 0, end: piece.length, sliceOffset: pos }] });
          pos += MAX_CHUNK;
        }
        prevBlock = blk;
        continue;
      }
      if (entries.length > 0 && blk !== prevBlock) {
        buf += "\n\n";
      }
      const start = buf.length;
      buf += val;
      entries.push({ node, start, end: buf.length, sliceOffset: 0 });
      prevBlock = blk;
    }
    flush();
    return chunks;
  }

  function verdictKind(c) {
    if (c.verdict === "FABRICATED") return "fab";
    if (c.verdict === "UNVERIFIABLE") return "unk";
    if (c.status === "overruled" || c.status === "overruled in part" || c.status === "caution") return "amb";
    return "ok";
  }

  function verdictLabel(c) {
    if (c.verdict === "VERIFIED" && c.status) return `VERIFIED · ${(c.status === "good law" ? "no overruling found" : c.status).toUpperCase()}`;
    return c.verdict;
  }

  function ensureCard() {
    if (cardEl && document.body.contains(cardEl)) return cardEl;
    cardEl = document.createElement("div");
    cardEl.className = "redline-card";
    cardEl.hidden = true;
    cardEl.setAttribute("role", "tooltip");
    cardEl.addEventListener("mouseenter", () => {
      if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    });
    cardEl.addEventListener("mouseleave", scheduleHideCard);
    document.body.appendChild(cardEl);
    return cardEl;
  }

  function scheduleHideCard() {
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (cardEl) cardEl.hidden = true;
    }, 180);
  }

  function showCard(span) {
    const info = markData.get(span);
    if (!info) return;
    if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
    const { cite, serverUrl } = info;
    const kind = verdictKind(cite);
    const card = ensureCard();
    card.innerHTML = "";

    const head = document.createElement("div");
    head.className = "redline-card-head";
    const badge = document.createElement("span");
    badge.className = `redline-badge redline-badge-${kind}`;
    badge.textContent = verdictLabel(cite);
    const citeEl = document.createElement("span");
    citeEl.className = "redline-card-cite";
    citeEl.textContent = cite.text;
    head.appendChild(badge);
    head.appendChild(citeEl);

    const reason = document.createElement("p");
    reason.className = "redline-card-reason";
    reason.textContent = cite.reason || "";

    const foot = document.createElement("div");
    foot.className = "redline-card-foot";
    const link = document.createElement("a");
    link.className = "redline-card-link";
    link.href = `${serverUrl}/app`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Open in Redline";
    foot.appendChild(link);

    card.appendChild(head);
    card.appendChild(reason);
    card.appendChild(foot);
    card.hidden = false;

    const rect = span.getBoundingClientRect();
    const cardRect = card.getBoundingClientRect();
    let top = rect.bottom + 6;
    if (top + cardRect.height > window.innerHeight - 8) {
      top = Math.max(8, rect.top - cardRect.height - 6);
    }
    let left = Math.min(rect.left, window.innerWidth - cardRect.width - 12);
    left = Math.max(8, left);
    card.style.top = `${Math.round(top)}px`;
    card.style.left = `${Math.round(left)}px`;
  }

  function applyMarks(chunk, cites, serverUrl) {
    // Group single-node citations by Text node; count cross-node citations as skipped.
    const byNode = new Map();
    for (const c of cites) {
      const [gStart, gEnd] = c.span || [];
      if (gStart == null || gEnd == null || gEnd <= gStart) continue;
      const startEntry = chunk.entries.find((e) => e.start <= gStart && gStart < e.end);
      const endEntry = chunk.entries.find((e) => e.start < gEnd && gEnd <= e.end);
      if (!startEntry || !endEntry || startEntry.node !== endEntry.node) {
        skippedTotal += 1;
        continue;
      }
      const node = startEntry.node;
      const localStart = (gStart - startEntry.start) + startEntry.sliceOffset;
      const localEnd = (gEnd - startEntry.start) + startEntry.sliceOffset;
      const nodeText = node.nodeValue || "";
      if (nodeText.slice(localStart, localEnd) !== c.text) {
        // Fallback: if exact slice does not match, avoid corrupting text.
        skippedTotal += 1;
        continue;
      }
      if (!byNode.has(node)) byNode.set(node, []);
      byNode.get(node).push({ localStart, localEnd, cite: c });
    }

    for (const [node, items] of byNode.entries()) {
      items.sort((a, b) => b.localStart - a.localStart);
      let prevStart = Infinity;
      for (const item of items) {
        if (item.localEnd > prevStart) continue;
        if (!node.parentNode) break;
        prevStart = item.localStart;
        const after = node.splitText(item.localEnd);
        const mid = node.splitText(item.localStart);
        const span = document.createElement("span");
        const kind = verdictKind(item.cite);
        span.className = `redline-mark redline-${kind}`;
        span.tabIndex = 0;
        span.dataset.redlineKind = kind;
        span.setAttribute("aria-label", `${item.cite.text}: ${verdictLabel(item.cite)}`);
        markData.set(span, { cite: item.cite, serverUrl });
        span.addEventListener("mouseenter", () => showCard(span));
        span.addEventListener("focus", () => showCard(span));
        span.addEventListener("mouseleave", scheduleHideCard);
        span.addEventListener("blur", scheduleHideCard);
        mid.parentNode.replaceChild(span, mid);
        span.appendChild(mid);
        void after;
      }
    }
  }

  function currentCounts() {
    const counts = { fabricated: 0, amber: 0, verified: 0, unverifiable: 0, skipped: skippedTotal };
    for (const el of document.querySelectorAll(".redline-mark")) {
      const k = el.dataset.redlineKind;
      if (k === "fab") counts.fabricated += 1;
      else if (k === "amb") counts.amber += 1;
      else if (k === "ok") counts.verified += 1;
      else if (k === "unk") counts.unverifiable += 1;
    }
    return counts;
  }

  function reportCounts(error = null) {
    const counts = currentCounts();
    chrome.runtime.sendMessage({ type: "REDLINE_TAB_COUNTS", counts, error }, () => {
      void chrome.runtime.lastError;
    });
    return counts;
  }

  async function runCheck() {
    if (checking) {
      pendingRecheck = true;
      return currentCounts();
    }
    checking = true;
    try {
      const chunks = collectChunks();
      if (!chunks.length) {
        return reportCounts(null);
      }
      const resp = await chrome.runtime.sendMessage({
        type: "REDLINE_CHECK_CHUNKS",
        chunks: chunks.map((ch) => ch.text),
      });
      if (!resp || !resp.ok) {
        const err = (resp && resp.error) || "Redline server unreachable.";
        reportCounts(err);
        return { error: err, counts: currentCounts() };
      }
      currentServerUrl = resp.serverUrl || currentServerUrl;
      skippedTotal = 0;
      chunks.forEach((ch, idx) => {
        const res = resp.results[idx];
        if (res && Array.isArray(res.citations)) {
          applyMarks(ch, res.citations, currentServerUrl);
        }
      });
      const counts = reportCounts(null);
      return { counts, error: null };
    } catch (err) {
      const msg = err && err.message ? err.message : String(err);
      reportCounts(msg);
      return { error: msg, counts: currentCounts() };
    } finally {
      checking = false;
      if (pendingRecheck) {
        pendingRecheck = false;
        scheduleCheck();
      }
    }
  }

  function scheduleCheck() {
    if (!autoEnabled) return;
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      debounceTimer = null;
      runCheck();
    }, DEBOUNCE_MS);
  }

  function startObserver() {
    if (observer || !document.body) return;
    observer = new MutationObserver((mutations) => {
      for (const m of mutations) {
        if (m.target && m.target.closest && m.target.closest(".redline-mark, .redline-card")) continue;
        if (m.type === "characterData" || (m.addedNodes && m.addedNodes.length)) {
          scheduleCheck();
          break;
        }
      }
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  }

  function stopObserver() {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    if (observer) {
      observer.disconnect();
      observer = null;
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || typeof msg !== "object") return false;
    if (msg.type === "REDLINE_RUN_CHECK") {
      // Enable observer once user actively checks the page or toggles auto-check so streaming answers update.
      if (msg.observe) {
        autoEnabled = true;
        startObserver();
      }
      runCheck().then((res) => sendResponse(res));
      return true;
    }
    if (msg.type === "REDLINE_SET_AUTO") {
      autoEnabled = Boolean(msg.enabled);
      if (autoEnabled) {
        startObserver();
        runCheck().then((res) => sendResponse(res));
        return true;
      } else {
        stopObserver();
        sendResponse({ counts: currentCounts(), error: null });
        return false;
      }
    }
    if (msg.type === "REDLINE_GET_COUNTS") {
      sendResponse({ counts: currentCounts(), autoEnabled });
      return false;
    }
    return false;
  });

  // Privacy: stay completely idle unless auto-check is explicitly enabled for this site.
  chrome.storage.sync.get({ autoHosts: {} }, (data) => {
    const hosts = data && data.autoHosts ? data.autoHosts : {};
    if (hosts[siteKey()]) {
      autoEnabled = true;
      startObserver();
      runCheck();
    }
  });
})();
