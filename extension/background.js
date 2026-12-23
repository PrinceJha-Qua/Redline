"use strict";

const DEFAULT_SERVER = "http://127.0.0.1:8000";
const tabStates = new Map();

function cleanServerUrl(url) {
  const s = String(url || DEFAULT_SERVER).trim().replace(/\/+$/, "");
  return s || DEFAULT_SERVER;
}

async function getServerUrl() {
  const data = await chrome.storage.sync.get({ serverUrl: DEFAULT_SERVER });
  return cleanServerUrl(data.serverUrl);
}

async function checkChunks(chunks) {
  const serverUrl = await getServerUrl();
  const results = [];
  for (const text of chunks) {
    const resp = await fetch(`${serverUrl}/api/check`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, suggest: false }),
    });
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const err = await resp.json();
        if (err && err.detail) detail = err.detail;
      } catch (_) {}
      throw new Error(`Redline server error (${serverUrl}): ${detail}`);
    }
    results.push(await resp.json());
  }
  return { ok: true, results, serverUrl };
}

function updateBadge(tabId, counts) {
  if (tabId == null) return;
  const fab = (counts && counts.fabricated) || 0;
  if (fab > 0) {
    chrome.action.setBadgeText({ tabId, text: String(fab) });
    chrome.action.setBadgeBackgroundColor({ tabId, color: "#c42b2b" });
  } else {
    chrome.action.setBadgeText({ tabId, text: "" });
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return false;

  if (msg.type === "REDLINE_CHECK_CHUNKS") {
    checkChunks(msg.chunks || [])
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: err.message || String(err) }));
    return true;
  }

  if (msg.type === "REDLINE_TAB_COUNTS") {
    const tabId = sender.tab ? sender.tab.id : msg.tabId;
    if (tabId != null) {
      const state = {
        counts: msg.counts || { fabricated: 0, amber: 0, verified: 0, unverifiable: 0, skipped: 0 },
        error: msg.error || null,
        checkedAt: Date.now(),
      };
      tabStates.set(tabId, state);
      updateBadge(tabId, state.counts);
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "REDLINE_GET_TAB_STATE") {
    sendResponse(tabStates.get(msg.tabId) || null);
    return false;
  }

  return false;
});

chrome.tabs.onRemoved.addListener((tabId) => {
  tabStates.delete(tabId);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading") {
    tabStates.delete(tabId);
    updateBadge(tabId, { fabricated: 0 });
  }
});
