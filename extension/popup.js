"use strict";

(() => {
  const DEFAULT_SERVER = "http://127.0.0.1:8000";
  const $ = (id) => document.getElementById(id);

  let activeTab = null;

  function cleanUrl(val) {
    const s = String(val || DEFAULT_SERVER).trim().replace(/\/+$/, "");
    return s || DEFAULT_SERVER;
  }

  function siteKey(urlStr) {
    try {
      const u = new URL(urlStr);
      return u.protocol === "file:" ? `file:${u.pathname}` : u.host;
    } catch (_) {
      return "";
    }
  }

  function renderCounts(c) {
    const counts = c || { fabricated: 0, amber: 0, verified: 0, unverifiable: 0, skipped: 0 };
    $("cnt-fab").textContent = String(counts.fabricated || 0);
    $("cnt-amb").textContent = String(counts.amber || 0);
    $("cnt-ok").textContent = String(counts.verified || 0);
    $("cnt-unk").textContent = String(counts.unverifiable || 0);
    const skipEl = $("skipped");
    if (counts.skipped > 0) {
      skipEl.textContent = `${counts.skipped} citation${counts.skipped === 1 ? "" : "s"} skipped (split across inline DOM nodes).`;
      skipEl.hidden = false;
    } else {
      skipEl.hidden = true;
    }
  }

  function renderPrivacy(serverUrl) {
    const local = /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(serverUrl);
    $("privacy").textContent = local
      ? `Runs locally: visible page text is sent only to ${serverUrl} when you click "Check this page" or turn on auto-check. No page text is stored.`
      : `Remote server: visible page text is sent to ${serverUrl} when you click "Check this page" or turn on auto-check. Nothing is sent automatically until you act; no page text is stored.`;
  }

  async function init() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    activeTab = tab || null;

    const stored = await chrome.storage.sync.get({ serverUrl: DEFAULT_SERVER, autoHosts: {} });
    const serverUrl = cleanUrl(stored.serverUrl);
    $("server-url").value = serverUrl;
    renderPrivacy(serverUrl);

    if (activeTab && activeTab.url) {
      const key = siteKey(activeTab.url);
      $("auto-toggle").checked = Boolean(key && stored.autoHosts && stored.autoHosts[key]);

      chrome.tabs.sendMessage(activeTab.id, { type: "REDLINE_GET_COUNTS" }, (resp) => {
        if (chrome.runtime.lastError || !resp) {
          chrome.runtime.sendMessage({ type: "REDLINE_GET_TAB_STATE", tabId: activeTab.id }, (st) => {
            if (st) {
              renderCounts(st.counts);
              if (st.error) $("status").textContent = st.error;
            }
          });
          return;
        }
        renderCounts(resp.counts);
      });
    }
  }

  $("check-btn").addEventListener("click", async () => {
    if (!activeTab) return;
    const btn = $("check-btn");
    btn.disabled = true;
    btn.textContent = "Checking…";
    $("status").textContent = "";
    chrome.tabs.sendMessage(activeTab.id, { type: "REDLINE_RUN_CHECK", observe: $("auto-toggle").checked }, (resp) => {
      btn.disabled = false;
      btn.textContent = "Check this page";
      if (chrome.runtime.lastError || !resp) {
        $("status").textContent = "Cannot access this page (try reloading the tab).";
        return;
      }
      renderCounts(resp.counts);
      $("status").textContent = resp.error ? resp.error : "Check complete.";
    });
  });

  $("auto-toggle").addEventListener("change", async () => {
    if (!activeTab || !activeTab.url) return;
    const key = siteKey(activeTab.url);
    if (!key) return;
    const enabled = $("auto-toggle").checked;
    const data = await chrome.storage.sync.get({ autoHosts: {} });
    const autoHosts = { ...(data.autoHosts || {}) };
    if (enabled) autoHosts[key] = true;
    else delete autoHosts[key];
    await chrome.storage.sync.set({ autoHosts });

    chrome.tabs.sendMessage(activeTab.id, { type: "REDLINE_SET_AUTO", enabled }, (resp) => {
      if (chrome.runtime.lastError) return;
      if (resp && resp.counts) renderCounts(resp.counts);
      if (resp && resp.error) $("status").textContent = resp.error;
    });
  });

  async function saveServer(urlVal) {
    const serverUrl = cleanUrl(urlVal);
    $("server-url").value = serverUrl;
    await chrome.storage.sync.set({ serverUrl });
    renderPrivacy(serverUrl);
    $("status").textContent = `Server saved: ${serverUrl}`;
  }

  $("save-server").addEventListener("click", () => saveServer($("server-url").value));
  for (const btn of document.querySelectorAll(".chip-btn")) {
    btn.addEventListener("click", () => saveServer(btn.dataset.url));
  }

  init();
})();
