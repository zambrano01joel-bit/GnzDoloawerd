// ── GnzDownload — Companion Extension v6 ─────────────────────────────────
// Lógica de buffer HLS: captura segmentos TS en el service worker,
// los ensambla y envía al gestor Python para conversión a MP4.

"use strict";

const ENDPOINTS = ["http://127.0.0.1:8765", "http://localhost:8765"];

const DIRECT_EXTS = new Set([
  "mp4","mkv","webm","mov","avi","m4v","flv","wmv",
  "mp3","wav","flac","m4a","ogg","aac","opus",
  "zip","rar","7z","tar","gz","bz2","xz",
  "iso","exe","msi","apk","pdf","epub",
]);

const IGNORE_HOSTS = [
  "google-analytics.com","googletagmanager.com","doubleclick.net",
  "googlesyndication.com","facebook.net","fbcdn.net",
  "disqus.com","gstatic.com","fonts.googleapis.com",
  "amplitude.com","mixpanel.com","segment.io","hotjar.com",
];

const EMBED_HOSTS = [
  "streamwish","wish.gy","awish","wishembed","filelions",
  "streamtape","streamhg","streamvid","doodstream",
  "mixdrop","voe.sx","mp4upload","sendvid","vidoza",
];

// ── Estado global ─────────────────────────────────────────────────────────
const directStore = new Map();
const hlsSessions = new Map();
const pending     = new Map();
const tabUrls     = new Map();
const embedsByTab = new Map();

// ── Helpers ───────────────────────────────────────────────────────────────
function shouldIgnore(url) {
  const s = url.toLowerCase();
  return IGNORE_HOSTS.some(h => s.includes(h));
}
function getExt(url) {
  try {
    const p = new URL(url).pathname.toLowerCase().split("?")[0];
    const d = p.lastIndexOf(".");
    return d < 0 ? "" : p.slice(d + 1);
  } catch { return ""; }
}
function isDirectFile(url) { return DIRECT_EXTS.has(getExt(url)); }
function isMasterM3u8(url) {
  const s = url.toLowerCase();
  return s.includes(".m3u8") || s.includes(".m3u");
}
function isSegmentTs(url) {
  const s = url.toLowerCase();
  return s.includes(".ts?") || s.endsWith(".ts") ||
    /index-f\d+-v\d+-a\d+\.mp4/i.test(s) ||
    /[/_-]seg[-_]?\d+/i.test(s) ||
    /[/_-]chunk[-_]?\d+/i.test(s) ||
    /\/hls\d*\//i.test(s);
}
function isEmbedHost(url) {
  const s = url.toLowerCase();
  return EMBED_HOSTS.some(h => s.includes(h));
}
function isMediaContentType(ct) {
  const s = (ct || "").toLowerCase();
  return s.startsWith("video/") || s.startsWith("audio/") ||
    s.includes("mpegurl") || s.includes("dash+xml");
}
function headerVal(headers, name) {
  const lo = name.toLowerCase();
  return (headers||[]).find(h=>h.name.toLowerCase()===lo)?.value || "";
}
function buildHdrs(requestHeaders, pageUrl) {
  const KEEP = ["user-agent","referer","origin","cookie","authorization","accept-language"];
  const out = {};
  for (const h of (requestHeaders||[])) {
    if (KEEP.includes(h.name.toLowerCase())) out[h.name] = h.value;
  }
  if (!out["Referer"] && !out["referer"] && pageUrl) out["Referer"] = pageUrl;
  return out;
}
function getOrCreateSession(tabId) {
  if (!hlsSessions.has(tabId)) {
    hlsSessions.set(tabId, {
      sessionId: "hls_" + tabId + "_" + Date.now(),
      segments: [], master: null, title: "", detected: Date.now(),
    });
  }
  return hlsSessions.get(tabId);
}
function notifyTab(tabId, type, payload) {
  chrome.tabs.sendMessage(tabId, { type, ...payload }, () => void chrome.runtime.lastError);
}

// ── Fetch robusto al gestor ───────────────────────────────────────────────
// Usa fetch() primero; si falla (service worker MV3 bloquea http://) usa XHR.
async function fetchGestor(path, opciones) {
  const opts  = opciones || {};
  const errs  = [];
  
  for (const base of ENDPOINTS) {
    // Intento 1: fetch nativo
    try {
      const resp = await fetch(base + path, opts);
      return resp;
    } catch (e1) {
      errs.push("fetch@" + base + ": " + (e1.message || String(e1)));
    }
    
    // Intento 2: XMLHttpRequest (funciona donde fetch falla en service workers)
    try {
      const resp = await xhrRequest(base + path, opts);
      return resp;
    } catch (e2) {
      errs.push("xhr@" + base + ": " + (e2.message || String(e2)));
    }
  }
  throw new Error("Gestor no disponible — ¿está abierto GnzDownload?\n" + errs.join("\n"));
}

// XMLHttpRequest adaptado para devolver objeto similar a Response
function xhrRequest(url, opciones) {
  const opts = opciones || {};
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const method = opts.method || "GET";
    xhr.open(method, url, true);
    
    // Copiar headers si no es FormData (FormData los pone sola)
    if (opts.headers && !(opts.body instanceof FormData)) {
      const hdrs = opts.headers;
      if (typeof hdrs === "object") {
        Object.keys(hdrs).forEach(k => xhr.setRequestHeader(k, hdrs[k]));
      }
    }
    
    xhr.responseType = "text";
    xhr.timeout = 8000;
    
    xhr.onload = () => {
      // Emular Response object
      const status = xhr.status;
      const text   = xhr.responseText;
      resolve({
        ok:     status >= 200 && status < 300,
        status: status,
        text:   () => Promise.resolve(text),
        json:   () => Promise.resolve(JSON.parse(text)),
      });
    };
    xhr.onerror   = () => reject(new Error("XHR error: " + url));
    xhr.ontimeout = () => reject(new Error("XHR timeout: " + url));
    
    xhr.send(opts.body || null);
  });
}

// ── PASO 1: Capturar request headers ─────────────────────────────────────
chrome.webRequest.onBeforeSendHeaders.addListener(
  (details) => {
    const url = details.url;
    if (url.startsWith("blob:") || url.startsWith("data:")) return;
    if (shouldIgnore(url)) return;
    if (details.type === "sub_frame" && isEmbedHost(url)) {
      const tab = details.tabId;
      if (!embedsByTab.has(tab)) embedsByTab.set(tab, new Set());
      embedsByTab.get(tab).add(url);
    }
    pending.set(details.requestId, {
      url, tabId: details.tabId,
      requestHeaders: details.requestHeaders || [],
    });
  },
  { urls: ["<all_urls>"] },
  ["requestHeaders", "extraHeaders"]
);

// ── PASO 2: Confirmar respuesta y enrutar ─────────────────────────────────
chrome.webRequest.onHeadersReceived.addListener(
  (details) => {
    const req = pending.get(details.requestId);
    pending.delete(details.requestId);
    const url   = details.url;
    const tabId = details.tabId;
    if (!url || url.startsWith("blob:") || shouldIgnore(url)) return;

    const ct      = headerVal(details.responseHeaders, "content-type");
    const pageUrl = tabUrls.get(tabId) || "";

    // A) Archivos directos
    if (isDirectFile(url) || (isMediaContentType(ct) && !isMasterM3u8(url) && !isSegmentTs(url))) {
      if (!directStore.has(url)) {
        const hdrs = buildHdrs(req ? req.requestHeaders : [], pageUrl);
        const size = parseInt(headerVal(details.responseHeaders, "content-length") || "0");
        directStore.set(url, {
          url, headers: hdrs,
          referer: hdrs["Referer"] || hdrs["referer"] || pageUrl,
          pageUrl, tabId, size, ext: getExt(url), contentType: ct,
          detectedAt: Date.now(),
        });
        notifyTab(tabId, "MEDIA_DETECTED", {
          item: { url, size, contentType: ct, ext: getExt(url) },
          count: [...directStore.values()].filter(e => e.tabId === tabId).length,
        });
      }
      return;
    }

    // B) Master playlist .m3u8
    if (isMasterM3u8(url)) {
      const sess = getOrCreateSession(tabId);
      if (!sess.master) {
        sess.master = { url, headers: buildHdrs(req ? req.requestHeaders : [], pageUrl), pageUrl };
        notifyTab(tabId, "HLS_SESSION_STARTED", { sessionId: sess.sessionId, masterUrl: url });
      }
      return;
    }

    // C) Segmentos TS — BUFFEREAR en el service worker
    if (isSegmentTs(url) || ct.includes("mp2t") || ct.includes("octet-stream")) {
      const sess = getOrCreateSession(tabId);
      const hdrs = buildHdrs(req ? req.requestHeaders : [], pageUrl);
      fetchSegment(url, hdrs).then(data => {
        if (!data || data.byteLength === 0) return;
        sess.segments.push({ url, data, ts: Date.now() });
        const totalBytes = sess.segments.reduce((s, x) => s + x.data.byteLength, 0);
        notifyTab(tabId, "HLS_SEGMENT_CAPTURED", {
          sessionId:    sess.sessionId,
          segmentCount: sess.segments.length,
          totalBytes,
        });
      }).catch(() => {});
    }
  },
  { urls: ["<all_urls>"] },
  ["responseHeaders"]
);

chrome.webRequest.onErrorOccurred.addListener(d => pending.delete(d.requestId), { urls: ["<all_urls>"] });
chrome.webRequest.onCompleted.addListener(d => pending.delete(d.requestId), { urls: ["<all_urls>"] });

// ── Descargar segmento TS ─────────────────────────────────────────────────
async function fetchSegment(url, headers) {
  try {
    const fetchHdrs = {};
    const ua  = headers["User-Agent"] || headers["user-agent"];
    const ref = headers["Referer"]    || headers["referer"];
    if (ua)  fetchHdrs["User-Agent"] = ua;
    if (ref) fetchHdrs["Referer"]    = ref;
    const resp = await fetch(url, { headers: fetchHdrs, credentials: "include" });
    if (!resp.ok) return null;
    const ab = await resp.arrayBuffer();
    return new Uint8Array(ab);
  } catch { return null; }
}

// ── Rastrear URLs de tabs ─────────────────────────────────────────────────
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.url) {
    tabUrls.set(tabId, change.url);
    hlsSessions.delete(tabId);
    embedsByTab.delete(tabId);
    for (const [u, e] of directStore) { if (e.tabId === tabId) directStore.delete(u); }
  } else if (tab && tab.url) tabUrls.set(tabId, tab.url);
});
chrome.tabs.onRemoved.addListener(tabId => {
  tabUrls.delete(tabId); embedsByTab.delete(tabId); hlsSessions.delete(tabId);
  setTimeout(() => {
    for (const [u, e] of directStore) { if (e.tabId === tabId) directStore.delete(u); }
  }, 60000);
});

// ── Ensamblar y enviar buffer HLS al gestor ───────────────────────────────
async function assembleAndSend(tabId, title) {
  const sess = hlsSessions.get(tabId);
  if (!sess || sess.segments.length === 0) {
    return { status: "error", message: "No hay segmentos capturados. Reproduce el video primero." };
  }

  const segs       = [...sess.segments].sort((a, b) => a.ts - b.ts);
  const totalBytes = segs.reduce((s, x) => s + x.data.byteLength, 0);
  const combined   = new Uint8Array(totalBytes);
  let off = 0;
  for (const seg of segs) { combined.set(seg.data, off); off += seg.data.byteLength; }

  const nombre = ((title || sess.title || ("video_" + Date.now())).replace(/[<>:"\/\\|?*]/g, "_")) + ".ts";

  // Convertir Uint8Array a base64 para enviar como JSON (más compatible en service workers)
  let b64 = "";
  try {
    // Dividir en chunks para evitar stackoverflow en btoa con arrays grandes
    const CHUNK = 8192;
    const parts = [];
    for (let i = 0; i < combined.length; i += CHUNK) {
      parts.push(String.fromCharCode(...combined.subarray(i, i + CHUNK)));
    }
    b64 = btoa(parts.join(""));
  } catch (e) {
    return { status: "error", message: "Error al codificar video: " + String(e) };
  }

  const payload = {
    data_b64:   b64,
    nombre:     nombre,
    session_id: sess.sessionId,
    page_url:   tabUrls.get(tabId) || "",
    segmentos:  segs.length,
  };

  try {
    const resp = await fetchGestor("/subir-buffer", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(payload),
    });
    if (resp.ok) {
      const data = await resp.json();
      hlsSessions.delete(tabId);
      return { status: "ok", ...data, bytes: totalBytes, segmentos: segs.length };
    }
    const txt = await resp.text().catch(() => String(resp.status));
    return { status: "error", message: "Gestor respondió " + resp.status + ": " + txt };
  } catch (e) {
    return { status: "error", message: String(e) };
  }
}

// ── Enviar URL directa al gestor ──────────────────────────────────────────
async function sendDirectToApp(urls, source) {
  const src = source || "gnz-extension";
  if (!urls.length) return { status: "empty", count: 0 };
  const items = urls.map(url => {
    const e = directStore.get(url);
    return {
      url,
      headers:  (e && e.headers)  || {},
      referer:  (e && e.referer)  || "",
      page_url: (e && e.pageUrl)  || "",
    };
  });
  try {
    const resp = await fetchGestor("/agregar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, source: src }),
    });
    const text = await resp.text();
    let data = {};
    try { data = JSON.parse(text); } catch { data = { message: text }; }
    if (resp.ok) return { status: "ok", count: data.count !== undefined ? data.count : items.length, ...data };
    return { status: "error", count: 0, message: "Error " + resp.status + ": " + text };
  } catch (e) {
    return { status: "error", count: 0, message: String(e) };
  }
}

// ── Menú contextual ───────────────────────────────────────────────────────
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "send-link",   title: "⬇ Descargar enlace con GnzDownload",  contexts: ["link","video","audio","image"] });
  chrome.contextMenus.create({ id: "capture-hls", title: "⬇ Guardar video HLS de esta pestaña", contexts: ["page"] });
  chrome.contextMenus.create({ id: "scan-page",   title: "🔍 Detectar archivos en esta página",  contexts: ["page"] });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "send-link") {
    const result = await sendDirectToApp([info.linkUrl || info.srcUrl], "context-menu");
    chrome.tabs.sendMessage(tab.id, { type: "SEND_RESULT", result }, () => void chrome.runtime.lastError);
  }
  if (info.menuItemId === "capture-hls") {
    const result = await assembleAndSend(tab.id, "");
    chrome.tabs.sendMessage(tab.id, { type: "SEND_RESULT", result }, () => void chrome.runtime.lastError);
  }
  if (info.menuItemId === "scan-page" && tab && tab.id) {
    const items = [...directStore.values()].filter(e => e.tabId === tab.id);
    const sess  = hlsSessions.get(tab.id);
    chrome.tabs.sendMessage(tab.id, {
      type: "SCAN_RESULT",
      urls: items.map(i => i.url),
      hls: sess ? { sessionId: sess.sessionId, segments: sess.segments.length, bytes: sess.segments.reduce((s,x)=>s+x.data.byteLength,0) } : null,
    }, () => void chrome.runtime.lastError);
  }
});

// ── Mensajes ──────────────────────────────────────────────────────────────
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {

  if (message && message.type === "SEND_URLS") {
    sendDirectToApp(message.urls || [], message.source || "extension")
      .then(sendResponse)
      .catch(err => sendResponse({ status: "error", message: String(err) }));
    return true;
  }

  if (message && message.type === "ASSEMBLE_HLS") {
    const tabId = (message.tabId !== undefined ? message.tabId : null) ||
                  (sender && sender.tab ? sender.tab.id : null);
    assembleAndSend(tabId, message.title || "")
      .then(sendResponse)
      .catch(err => sendResponse({ status: "error", message: String(err) }));
    return true;
  }

  if (message && message.type === "GET_HLS_STATUS") {
    const tabId = (message.tabId !== undefined ? message.tabId : null) ||
                  (sender && sender.tab ? sender.tab.id : null);
    const sess = hlsSessions.get(tabId);
    if (sess) {
      sendResponse({
        status:    "ok",
        active:    true,
        sessionId: sess.sessionId,
        segments:  sess.segments.length,
        bytes:     sess.segments.reduce((s, x) => s + x.data.byteLength, 0),
      });
    } else {
      sendResponse({ status: "ok", active: false, segments: 0, bytes: 0 });
    }
    return true;
  }

  if (message && message.type === "GET_TAB_MEDIA") {
    const tabId = (message.tabId !== undefined ? message.tabId : null) ||
                  (sender && sender.tab ? sender.tab.id : null);
    const items = [...directStore.values()]
      .filter(e => e.tabId === tabId)
      .sort((a, b) => b.detectedAt - a.detectedAt)
      .slice(0, 50);
    const sess = hlsSessions.get(tabId);
    sendResponse({
      status: "ok",
      urls:   items.map(i => i.url),
      items,
      hls: sess ? {
        sessionId: sess.sessionId,
        segments:  sess.segments.length,
        bytes:     sess.segments.reduce((s, x) => s + x.data.byteLength, 0),
        masterUrl: sess.master ? sess.master.url : "",
      } : null,
    });
    return true;
  }

  if (message && message.type === "CHECK_SERVER") {
    fetchGestor("/ping")
      .then(r => {
        if (r.ok) {
          // También pedir el estado completo
          return fetchGestor("/estado").then(r2 => r2.json()).catch(() => ({}));
        }
        throw new Error("HTTP " + r.status);
      })
      .then(d => sendResponse({ online: true, ...d }))
      .catch(e => sendResponse({ online: false, error: String(e) }));
    return true;
  }
});
