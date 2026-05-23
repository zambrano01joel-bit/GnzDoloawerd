// GnzDownload Service Worker v12.10 — Estable
const BACKEND_URL = "http://127.0.0.1:8765";
const BACKEND_URLS = ["http://127.0.0.1:8765", "http://localhost:8765"];

// Estado en memoria (vive mientras el SW esté activo)
let mediaByTab = {};
let isManagerOnline = false;
let activeDownloads = {};
let currentTabId = null;
let autoCaptureTabs = {}; // tabId -> boolean

// ─── Gestión de tabs ──────────────────────────────────────────────────────────

chrome.tabs.onActivated.addListener(activeInfo => {
    currentTabId = activeInfo.tabId;
    updateBadge(activeInfo.tabId);
});

chrome.windows.onFocusChanged.addListener(windowId => {
    if (windowId !== chrome.windows.WINDOW_ID_NONE) {
        chrome.tabs.query({ active: true, windowId: windowId }, (tabs) => {
            if (tabs && tabs[0]) {
                currentTabId = tabs[0].id;
                updateBadge(tabs[0].id);
            }
        });
    }
});

function updateBadge(tabId) {
    if (!tabId || tabId < 0) return;
    const count = mediaByTab[tabId] ? mediaByTab[tabId].length : 0;
    const text = count > 0 ? count.toString() : "";
    try {
        const textResult = chrome.action.setBadgeText({ text: text, tabId: tabId });
        if (textResult && typeof textResult.catch === "function") textResult.catch(() => {});
    } catch (e) {}
    try {
        const colorResult = chrome.action.setBadgeBackgroundColor({ color: "#8b5cf6", tabId: tabId });
        if (colorResult && typeof colorResult.catch === "function") colorResult.catch(() => {});
    } catch (e) {}
}

// FIX: Solo limpiar en navegaciones de nivel superior (frameId === 0)
// y con debounce para no borrar en SPAs/iframes cargando.
const _navTimers = {};
chrome.webNavigation.onBeforeNavigate.addListener((details) => {
    if (details.frameId !== 0) return; // Ignorar iframes
    const tabId = details.tabId;
    // Debounce de 1.5s: si la URL no cambia de dominio, no limpiar
    if (_navTimers[tabId]) clearTimeout(_navTimers[tabId]);
    _navTimers[tabId] = setTimeout(() => {
        delete mediaByTab[tabId];
        delete _navTimers[tabId];
        updateBadge(tabId);
    }, 1500);
});

chrome.tabs.onRemoved.addListener((tabId) => {
    delete mediaByTab[tabId];
    if (_navTimers[tabId]) clearTimeout(_navTimers[tabId]);
});

// ─── Utilidades ───────────────────────────────────────────────────────────────

function getUrlId(url) {
    if (!url) return `temp-${Date.now()}`;
    let hash = 0;
    for (let i = 0; i < url.length; i++) {
        hash = ((hash << 5) - hash) + url.charCodeAt(i);
        hash |= 0;
    }
    return `media-${Math.abs(hash)}`;
}

function safeSendMessage(message) {
    // Envía al popup y otras páginas de la extensión
    try {
        const result = chrome.runtime.sendMessage(message);
        if (result && typeof result.catch === "function") result.catch(() => {});
    } catch (e) {}
}

function sendToTab(tabId, message) {
    // Envía al content script de una pestaña específica
    if (!tabId) return;
    try {
        const result = chrome.tabs.sendMessage(tabId, message);
        if (result && typeof result.catch === "function") result.catch(() => {});
    } catch (e) {}
}

function sendToMainFrame(tabId, message) {
    if (!tabId) return;
    try {
        const result = chrome.tabs.sendMessage(tabId, message, { frameId: 0 });
        if (result && typeof result.catch === "function") {
            result.catch(() => sendToTab(tabId, message));
        }
    } catch (e) {
        sendToTab(tabId, message);
    }
}

function sanitizeFilename(name) {
    if (!name) return "video";
    return name.replace(/[<>:"/\\|?*]/g, "").trim().substring(0, 150) || "video";
}

// ─── Conexión con el gestor ───────────────────────────────────────────────────

async function checkServerConnection() {
    let lastError = "Offline";
    for (const base of BACKEND_URLS) {
        try {
            const response = await fetch(`${base}/api/v1/status`, { signal: AbortSignal.timeout(3000) });
            if (response.ok) {
                const data = await response.json();
                isManagerOnline = data.status === "online";
                safeSendMessage({ action: "SERVER_STATUS", payload: { online: isManagerOnline, message: data.message } });
                return;
            }
            lastError = `HTTP ${response.status}`;
        } catch (err) {
            lastError = err && err.message ? err.message : "Offline";
        }
    }
    isManagerOnline = false;
    safeSendMessage({ action: "SERVER_STATUS", payload: { online: false, message: lastError } });
}

// ─── Native Messaging — Auto-lanzamiento de Doloawerd ───────────────────────

// Nombre del host registrado en el sistema
const NATIVE_HOST = "com.doloawerd.app";
let _nativePort = null;
let _nativeLaunching = false;

function getNativePort() {
    if (_nativePort) return _nativePort;
    try {
        _nativePort = chrome.runtime.connectNative(NATIVE_HOST);
        _nativePort.onDisconnect.addListener(() => {
            _nativePort = null;
        });
    } catch (e) {
        console.warn("[GnzNative] Native Messaging no disponible:", e.message);
    }
    return _nativePort;
}

/**
 * Intenta lanzar Doloawerd vía Native Messaging y espera hasta que Flask responda.
 * Resuelve `true` si Flask queda online, `false` si falla.
 */
function launchViaNative() {
    return new Promise((resolve) => {
        if (_nativeLaunching) { resolve(false); return; }
        const port = getNativePort();
        if (!port) { resolve(false); return; }
        _nativeLaunching = true;
        console.log("[GnzNative] Solicitando lanzamiento de Doloawerd...");
        let responded = false;
        port.onMessage.addListener(function onMsg(msg) {
            if (msg && (msg.status === 'launched' || msg.running)) {
                port.onMessage.removeListener(onMsg);
                responded = true;
                _nativeLaunching = false;
                checkServerConnection().then(() => resolve(isManagerOnline));
            }
        });
        try {
            port.postMessage({ action: "LAUNCH" });
        } catch (e) {
            _nativeLaunching = false;
            resolve(false);
            return;
        }
        setTimeout(() => {
            if (!responded) {
                _nativeLaunching = false;
                resolve(false);
            }
        }, 12000);
    });
}

try {
    const alarmResult = chrome.alarms.create("gnz-keepalive", { periodInMinutes: 0.5 });
    if (alarmResult && typeof alarmResult.catch === "function") alarmResult.catch(() => {});
} catch (e) {}
chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === "gnz-keepalive") checkServerConnection().catch(() => {});
});

chrome.runtime.onInstalled.addListener(() => {
    checkServerConnection().catch(() => {});
    configureNetRequestRules().catch(() => {});
});

// ─── Router de mensajes ───────────────────────────────────────────────────────

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    const tabId = sender.tab ? sender.tab.id : currentTabId;

    try {
    switch (message.action) {
        case "CHECK_SERVER":
            checkServerConnection().then(() => sendResponse({ online: isManagerOnline }));
            return true;

        case "GET_INITIAL_STATE":
            chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
                const activeTabId = tabs[0]?.id;
                sendResponse({
                    initialState: {
                        online: isManagerOnline,
                        detectedMedia: mediaByTab[activeTabId] || [],
                        activeDownloads: activeDownloads
                    }
                });
            });
            return true;
        case "GET_TAB_MEDIA":
            sendResponse({
                online: isManagerOnline,
                detectedMedia: mediaByTab[tabId] || []
            });
            break;
        case "ENABLE_AUTO_CAPTURE":
            const acTabId = sender.tab ? sender.tab.id : currentTabId;
            if (acTabId) {
                autoCaptureTabs[acTabId] = makeAutoCaptureContext(message.payload);
                // Expirar en 5 minutos (Voe/Netu tienen Datadome + ads que retrasan el PLAY)
                setTimeout(() => {
                    if (autoCaptureTabs[acTabId] !== undefined) {
                        delete autoCaptureTabs[acTabId];
                    }
                }, 300000);
            }
            sendResponse({ ok: true });
            break;

        case "DOWNLOAD_ITEM":
        case "ADD_TO_QUEUE":
            handleDownloadRequest(message.payload, sender)
                .then((ok) => sendResponse({ ok: ok !== false }))
                .catch(() => sendResponse({ ok: false }));
            return true; // Mantener el puerto abierto mientras el fetch es async (MV3)

        case "LAUNCH_APP":
            // Permite al popup solicitar el lanzamiento manual
            launchViaNative().then(ok => {
                sendResponse({ success: ok, online: isManagerOnline });
            });
            return true;

        case "BATCH_DOWNLOAD":
            handleBatchDownload(message.payload, sender).catch(() => {});
            break;

        case "MEDIA_DETECTED":
        case "CAPTURE_DIRECT_LINK":
        case "DEEPSEARCH_RESULT":
            handleMediaDetected(message.action, message.payload, sender).catch(() => {});
            break;
    }
    } catch (err) {
        console.warn("[SW] Error procesando mensaje:", err && err.message ? err.message : err);
    }
});

// ─── Detección de media ───────────────────────────────────────────────────────

async function handleMediaDetected(action, payload, sender) {
    if (!payload || !payload.url) return;
    const tabId = sender.tab ? sender.tab.id : currentTabId;
    if (!tabId) return;

    if (!mediaByTab[tabId]) mediaByTab[tabId] = [];
    const mediaId = getUrlId(payload.url);

    // Deduplicar
    const exists = mediaByTab[tabId].some(d => getUrlId(d.url) === mediaId);
    if (!exists) {
        const mediaItem = {
            ...payload,
            downloadId: mediaId,
            addedAt: Date.now(),
            status: "detected",
            referer: payload.referer || payload.sourcePageUrl || (sender.tab ? sender.tab.url : "")
        };
        mediaByTab[tabId].push(mediaItem);
        updateBadge(tabId);
        safeSendMessage({ action: "MEDIA_DETECTED", payload: mediaItem });
        sendToMainFrame(tabId, { action: "MEDIA_DETECTED", payload: mediaItem });
    }        // Auto-captura de enlaces directos o si el tab está marcado para auto-captura
    if (action === "CAPTURE_DIRECT_LINK" || autoCaptureTabs[tabId]) {
        const captureContext = autoCaptureTabs[tabId];
        if (captureContext && !autoCaptureMatches(captureContext, payload)) return;
        
        // ⚠️ Filtro anti-falsos positivos: solo para auto-capture GENÉRICO
        // (cuando captureContext === true, ej: Voe/Netu desde el botón anti-bot).
        // NO filtrar si:
        //   - action === "CAPTURE_DIRECT_LINK" (clic explícito del usuario)
        //   - captureContext es un objeto con provider (ej: HentaiLA)
        if (action !== "CAPTURE_DIRECT_LINK" && captureContext === true) {
            const pType = (payload.type || '').toLowerCase();
            const pUrl = (payload.url || '').toLowerCase();
            const isRealVideo = pType === 'hls' || pType === 'dash' || pType === 'direct' ||
                                pUrl.includes('.m3u8') || pUrl.includes('.mpd') ||
                                !!pUrl.match(/\.(mp4|avi|mov|flv|mkv)(\?|$)/);
            if (!isRealVideo) return;
        }
        
        if (autoCaptureTabs[tabId]) {
            delete autoCaptureTabs[tabId]; // Solo capturar uno
            const msg = { action: "MESSAGE", payload: { type: "success", text: "¡Video capturado! Descargando..." } };
            safeSendMessage(msg);          // → popup
            sendToTab(tabId, msg);         // → content script (botón anti-bot)
        }
        handleDownloadRequest(payload, sender).catch(() => {});
    }
}

// ─── Descarga individual ──────────────────────────────────────────────────────

async function handleDownloadRequest(payload, sender) {
    if (!payload || !payload.url) return;
    const type = payload.type || "";
    let url = payload.url || "";
    if (url.toLowerCase().includes("streamtape.com/v/")) {
        url = url.replace("/v/", "/e/");
    }

    // HLS / DASH → primero intentar backend (tiene headers/cookies del webRequest)
    // Si el backend falla, descargar en el navegador
    if (type === "hls" || type === "dash" || url.includes(".m3u8") || url.includes(".mpd")) {
        // Para URLs conocidas que el backend maneja bien, usar sendToBackend (con auto-launch)
        if (shouldSendHlsToBackend(url)) {
            return await sendToBackend("/api/v1/detect_media", {
                url: url,
                sourcePageUrl: sender.tab ? sender.tab.url : payload.sourcePageUrl || "",
                referer: payload.referer || (sender.tab ? sender.tab.url : ""),
                filename: payload.filename || payload.title || null,
                title: payload.title || null,
                audioOnly: payload.audioOnly || false,
                is_live: payload.isLive || false,
                headers: payload.headers || {}
            }, sender);
        }

        // Para otros HLS (Voe, Netu, etc.), intentar backend primero con las headers capturadas
        const hlsTabId = sender && sender.tab ? sender.tab.id : currentTabId;
        const backendBody = {
            url: url,
            sourcePageUrl: sender.tab ? sender.tab.url : payload.sourcePageUrl || "",
            referer: payload.referer || (sender.tab ? sender.tab.url : ""),
            filename: payload.filename || payload.title || null,
            title: payload.title || null,
            audioOnly: payload.audioOnly || false,
            is_live: payload.isLive || false,
            headers: payload.headers || {}
        };

        try {
            const resp = await fetchBackend("/api/v1/detect_media", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(backendBody)
            });
            if (resp.ok) {
                const data = await resp.json();
                if (data.status === "success") {
                    const successMsg = { action: "MESSAGE", payload: { type: "success", text: `Descarga iniciada: ${data.message || backendBody.title || url}` } };
                    safeSendMessage(successMsg);   // → popup
                    sendToTab(hlsTabId, successMsg); // → content script (botón anti-bot)
                    return true;
                }
            }
        } catch (e) {
            console.log("[SW] Backend no disponible para HLS, descargando en navegador:", e.message);
        }

        // Fallback: descargar en el navegador y subir al backend
        downloadHLSInBrowser(payload, sender).catch(() => {});
        return true;
    }

    // iframe_video (Mega, StreamTape, Medixiru, etc.) → proceso_stream en el backend
    if (type === "iframe_video" || type === "embed") {
        if (isBrowserCaptureUrl(url)) {
            const tabId = sender && sender.tab ? sender.tab.id : currentTabId;
            if (tabId) {
                autoCaptureTabs[tabId] = makeAutoCaptureContext({ ...payload, url });
                setTimeout(() => { delete autoCaptureTabs[tabId]; }, 60000);
                sendToMainFrame(tabId, { action: "BROWSER_CAPTURE_REQUIRED", payload: { ...payload, url } });
                safeSendMessage({ action: "MESSAGE", payload: { type: "info", text: "Reproduce el video para capturar el HLS desde el navegador." } });
                return true;
            }
        }

        return await sendToBackend("/api/v1/process_stream", {
            url: url,
            sourcePageUrl: sender.tab ? sender.tab.url : payload.sourcePageUrl || "",
            referer: payload.referer || (sender.tab ? sender.tab.url : ""),
            filename: sanitizeFilename(payload.title || payload.filename || "video") + ".mp4",
            audioOnly: payload.audioOnly || false
        }, sender);
    }

    // Descarga directa YouTube/yt-dlp (mp4, mp3, zip, pdf, etc.)
    return await sendToBackend("/api/v1/detect_media", {
        url: url,
        sourcePageUrl: sender.tab ? sender.tab.url : payload.sourcePageUrl || "",
        referer: payload.referer || (sender.tab ? sender.tab.url : ""),
        filename: payload.filename || payload.title || null,
        title: payload.title || null,
        audioOnly: payload.audioOnly || false,
        is_live: payload.isLive || false
    }, sender);
}

function isBrowserCaptureUrl(url) {
    const value = (url || "").toLowerCase();
    return value.includes("streamwish") || value.includes("wish.gy") ||
           value.includes("awish") || value.includes("wishembed") ||
           value.includes("hvidserv.com") || value.includes("ghbrisk.com") ||
           value.includes("vidnest.fun");
}

function shouldSendHlsToBackend(url) {
    const value = (url || "").toLowerCase();
    return value.includes("m3u8-proxy") || value.includes("tryembed.us.cc/s/");
}

function isHentaiLaCaptureUrl(url) {
    const value = (url || "").toLowerCase();
    return value.includes("hvidserv.com") || value.includes("ghbrisk.com");
}

function makeAutoCaptureContext(payload) {
    const url = payload && payload.url ? payload.url : "";
    if (isHentaiLaCaptureUrl(url)) {
        return { provider: "hentaila", url };
    }
    return true;
}

function autoCaptureMatches(context, payload) {
    if (!context || context === true) return true;
    if (context.provider !== "hentaila") return true;

    const value = [
        payload && payload.url,
        payload && payload.referer,
        payload && payload.sourcePageUrl,
        payload && payload.headers && (payload.headers.Referer || payload.headers.referer)
    ].filter(Boolean).join(" ").toLowerCase();

    return value.includes("hvidserv.com") || value.includes("ghbrisk.com");
}

// ─── Descarga en lote ─────────────────────────────────────────────────────────

async function handleBatchDownload(payload, sender) {
    if (!isManagerOnline) {
        safeSendMessage({ action: "MESSAGE", payload: { type: "error", text: "Gestor desconectado. Abre GnzDownload Manager." } });
        return;
    }
    const items = (payload.items || []).map(item => ({
        url: item.url,
        filename: sanitizeFilename(item.title || item.filename || "video") + ".mp4",
        referer: item.referer || item.sourcePageUrl || ""
    }));

    if (items.length === 0) return;

    fetchBackend("/api/v1/download_batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items, sourcePageUrl: sender.tab ? sender.tab.url : "" })
    })
    .then(r => r.json())
    .then(resp => {
        if (resp.status === "success") {
            safeSendMessage({ action: "MESSAGE", payload: { type: "success", text: `${resp.downloadIds?.length || 0} descargas iniciadas.` } });
        } else {
            safeSendMessage({ action: "MESSAGE", payload: { type: "error", text: `Error del gestor: ${resp.message}` } });
        }
    })
    .catch(err => {
        isManagerOnline = false;
        safeSendMessage({ action: "MESSAGE", payload: { type: "error", text: `Sin conexión al gestor: ${err.message}` } });
    });
}

// ─── Enviar al backend ────────────────────────────────────────────────────────

async function fetchBackend(endpoint, options = {}) {
    let lastError = null;
    for (const base of BACKEND_URLS) {
        try {
            const response = await fetch(`${base}${endpoint}`, options);
            if (response.ok) {
                isManagerOnline = true;
                return response;
            }
            lastError = new Error(`HTTP ${response.status}`);
        } catch (err) {
            lastError = err;
        }
    }
    isManagerOnline = false;
    throw lastError || new Error("Sin respuesta del gestor");
}

async function sendToBackend(endpoint, body, sender) {
    const tabId = sender && sender.tab ? sender.tab.id : currentTabId;

    const notify = (type, text) => {
        const msg = { action: "MESSAGE", payload: { type, text } };
        safeSendMessage(msg);         // → popup
        sendToTab(tabId, msg);        // → content script (página de YouTube, etc.)
    };

    if (!isManagerOnline) {
        await checkServerConnection();
    }

    if (!isManagerOnline) {
        notify('info', '⏳ Iniciando Doloawerd automáticamente...');
        const launched = await launchViaLocal();
        if (!launched) {
            notify('info', '⏳ Probando conexión directa con el gestor...');
        }
        await checkServerConnection();
        if (isManagerOnline) {
            notify('info', '✅ Gestor conectado. Enviando descarga...');
        }
    }

    let lastError = "";
    try {
        for (const base of BACKEND_URLS) {
            try {
                const r = await fetch(`${base}${endpoint}`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                });
                const resp = await r.json();
                if (resp.status === "success") {
                    isManagerOnline = true;
                    notify('success', `Descarga iniciada: ${resp.message || body.title || body.url}`);
                    return true;
                }
                lastError = resp.message || `HTTP ${r.status}`;
            } catch (err) {
                lastError = err && err.message ? err.message : String(err);
            }
        }
        isManagerOnline = false;
        notify('error', `No se pudo enviar al gestor: ${lastError || "sin respuesta"}`);
        return false;
    } catch (err) {
        isManagerOnline = false;
        notify('error', `Sin conexión al gestor: ${err.message}`);
        return false;
    }
}

/**
 * Intenta iniciar Doloawerd: primero via Native Messaging (si registrado),
 * como fallback verifica si el servidor ya arrancó.
 */
async function launchViaLocal() {
    // Opción 1: Native Messaging (requiere registro previo con register_host.py)
    const nativeOk = await launchViaNative();
    if (nativeOk) return true;
    // Opción 2: Fallback — verificar si el servidor ya arrancó por otros medios
    await checkServerConnection();
    return isManagerOnline;
}

// ─── Descarga HLS en el navegador ────────────────────────────────────────────

async function downloadHLSInBrowser(payload, sender) {
    let url = payload.url || payload.manifestUrl;
    const filename = sanitizeFilename(payload.filename || payload.title || "video") + ".mp4";
    const mediaId = payload.downloadId || getUrlId(url);
    const tabId = payload.tabId || (sender && sender.tab ? sender.tab.id : currentTabId);
    const referer = payload.referer || payload.sourcePageUrl || "https://www4.animeflv.net/";

    const updateState = (status, progress, msg) => {
        const list = mediaByTab[tabId] || [];
        const item = list.find(d => d.downloadId === mediaId || getUrlId(d.url) === mediaId);
        if (item) { item.status = status; item.progress = progress; item.message = msg; }
        safeSendMessage({ action: "DOWNLOAD_STATUS_UPDATE", payload: { downloadId: mediaId, url, status, progress, message: msg } });
        
        // Sincronizar estado con el Gestor de Descargas (UI)
        fetchBackend("/api/v1/sync_browser_download", {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
                id: mediaId,
                nombre: filename,
                progreso: progress,
                estado: `Navegador: ${msg}`
            })
        }).catch(() => {});
    };

    const fetchOpts = {
        headers: {
            "Referer": referer,
            "Origin": new URL(referer).origin
        }
    };

    async function fetchWithRetry(fetchUrl, opts = fetchOpts, retries = 4) {
        for (let i = 0; i < retries; i++) {
            try {
                const resp = await fetch(fetchUrl, opts);
                if (resp.ok) return resp;
                console.warn(`[SW] Reintento ${i+1} (${resp.status}) → ${fetchUrl}`);
            } catch (e) {
                if (i === retries - 1) throw e;
            }
            await new Promise(r => setTimeout(r, 1200 * (i + 1)));
        }
        throw new Error(`Fallo tras ${retries} reintentos para ${fetchUrl}`);
    }

    const heartbeat = setInterval(() => {
        try {
            const result = chrome.storage.session.set({ keepAlive: Date.now() });
            if (result && typeof result.catch === "function") result.catch(() => {});
        } catch (e) {}
    }, 5000);

    try {
        console.log(`[SW] Iniciando HLS: ${filename} | Referer: ${referer}`);
        updateState("downloading", 0, "Analizando playlist…");

        // Descargar manifiesto principal
        let manifestResp = await fetchWithRetry(url);
        let manifestText = await manifestResp.text();

        // Si es master playlist (multi-calidad), elegir la de mayor bandwidth
        if (manifestText.includes("#EXT-X-STREAM-INF")) {
            const lines = manifestText.split("\n");
            let bestVariant = "", maxBandwidth = 0;
            for (let i = 0; i < lines.length; i++) {
                if (lines[i].includes("#EXT-X-STREAM-INF")) {
                    const bw = parseInt((lines[i].match(/BANDWIDTH=(\d+)/) || [0, 0])[1]);
                    const varUrl = lines[i + 1]?.trim();
                    if (varUrl && bw >= maxBandwidth) { maxBandwidth = bw; bestVariant = varUrl; }
                }
            }
            if (bestVariant) {
                url = new URL(bestVariant, url).href;
                manifestResp = await fetchWithRetry(url);
                manifestText = await manifestResp.text();
            }
        }

        // Extraer URLs de segmentos y el init segment (para fMP4)
        const segmentUrls = [];
        let initUrl = null;
        for (let line of manifestText.split("\n")) {
            line = line.trim();
            if (line.startsWith("#EXT-X-MAP:")) {
                const mapMatch = line.match(/URI=["'](.*?)["']/);
                if (mapMatch) initUrl = new URL(mapMatch[1], url).href;
            }
            if (line && !line.startsWith("#")) {
                segmentUrls.push(new URL(line, url).href);
            }
        }

        if (segmentUrls.length === 0) throw new Error("No se encontraron segmentos en el manifiesto.");
        console.log(`[SW] ${segmentUrls.length} segmentos detectados. Init: ${!!initUrl}`);
        updateState("downloading", 0, `Descargando 0/${segmentUrls.length}…`);

        // Descargar init segment si existe (crítico para fMP4/Zilla)
        let initChunk = null;
        if (initUrl) {
            try {
                const initResp = await fetchWithRetry(initUrl);
                initChunk = new Uint8Array(await initResp.arrayBuffer());
                console.log("[SW] Init segment descargado:", initChunk.length, "bytes");
            } catch (e) {
                console.warn("[SW] No se pudo descargar el init segment:", e.message);
            }
        }

        // Descargar segmentos en paralelo (concurrencia conservadora)
        const CONCURRENCY = 3;
        const chunks = new Array(segmentUrls.length);
        let loaded = 0;

        for (let i = 0; i < segmentUrls.length; i += CONCURRENCY) {
            await Promise.all(
                segmentUrls.slice(i, i + CONCURRENCY).map(async (segUrl, j) => {
                    const idx = i + j;
                    const segResp = await fetchWithRetry(segUrl);
                    let uint8 = new Uint8Array(await segResp.arrayBuffer());
                    // Quitar encabezados PNG espurios en algunos CDNs
                    if (uint8[0] === 0x89 && uint8[1] === 0x50) {
                        const offset = uint8.indexOf(0x47);
                        if (offset > 0 && offset < 500) uint8 = uint8.slice(offset);
                    }
                    chunks[idx] = uint8;
                    loaded++;
                    if (loaded % 5 === 0 || loaded === segmentUrls.length) {
                        const pct = Math.round((loaded / segmentUrls.length) * 90);
                        updateState("downloading", pct, `Buffer: ${loaded}/${segmentUrls.length}`);
                    }
                })
            );
        }

        // Ensamblar
        updateState("downloading", 92, "Ensamblando…");
        const totalLen = (initChunk ? initChunk.length : 0) + chunks.reduce((a, c) => a + (c ? c.length : 0), 0);
        const assembled = new Uint8Array(totalLen);
        let offset = 0;
        if (initChunk) { assembled.set(initChunk, offset); offset += initChunk.length; }
        for (const c of chunks) { 
            if (c) {
                assembled.set(c, offset); 
                offset += c.length; 
            }
        }

        // Subir al backend para que ffmpeg lo remuxee
        updateState("downloading", 95, "Guardando en el gestor…");
        const form = new FormData();
        form.append("file", new Blob([assembled], { type: "video/mp4" }), filename);
        form.append("filename", filename);
        form.append("download_id", mediaId);

        const uploadResp = await fetchBackend("/api/v1/upload_assembled", { method: "POST", body: form });
        if (!uploadResp.ok) throw new Error(`Fallo de subida HTTP ${uploadResp.status}`);
        const uploadData = await uploadResp.json();

        updateState("completed", 100, "¡Guardado!");
        safeSendMessage({ action: "MESSAGE", payload: { type: "success", text: `✅ Completo: ${filename}` } });

    } catch (error) {
        console.error("[SW] Error HLS:", error);
        updateState("error", 0, `Error: ${error.message}`);
        safeSendMessage({ action: "MESSAGE", payload: { type: "error", text: `❌ Error descargando ${filename}: ${error.message}` } });
    } finally {
        clearInterval(heartbeat);
    }
}

// ─── Interceptor de red (webRequest) ─────────────────────────────────────────

// Almacén temporal de cabeceras de peticiones pendientes
const pendingHeaders = new Map();

chrome.webRequest.onBeforeSendHeaders.addListener(
    (details) => {
        if (details.tabId < 0) return;
        
        // Guardar cabeceras importantes para usarlas si se detecta media
        const headers = {};
        const keep = ["user-agent", "referer", "origin", "cookie", "authorization", "accept-language"];
        details.requestHeaders.forEach(h => {
            const name = h.name.toLowerCase();
            if (keep.includes(name)) headers[h.name] = h.value;
        });
        
        pendingHeaders.set(details.requestId, headers);
    },
    { urls: ["<all_urls>"] },
    ["requestHeaders", "extraHeaders"]
);

chrome.webRequest.onHeadersReceived.addListener(
    (details) => {
        if (details.tabId < 0) return;
        const requestId = details.requestId;
        const url = details.url;
        const tabId = details.tabId;
        
        const responseHeaders = details.responseHeaders || [];
        const ctHeader = responseHeaders.find(h => h.name.toLowerCase() === "content-type");
        const clHeader = responseHeaders.find(h => h.name.toLowerCase() === "content-length");
        const contentType = ctHeader ? ctHeader.value.toLowerCase() : "";
        const contentLength = clHeader ? parseInt(clHeader.value) : 0;

        let type = null;
        let ext = ".mp4";
        let audioOnly = false;

        // Detección proactiva por Content-Type
        if (contentType.includes("application/vnd.apple.mpegurl") || contentType.includes("application/x-mpegurl") || url.includes(".m3u8")) {
            type = "hls";
            ext = ".mp4";
        } else if (contentType.includes("application/dash+xml") || url.includes(".mpd")) {
            type = "dash";
            ext = ".mp4";
        } else if (contentType.startsWith("video/") && !url.includes(".ts") && !url.includes(".m4s")) {
            type = "direct";
            const ctExt = contentType.split("/")[1]?.split(";")[0];
            ext = ctExt ? "." + ctExt : ".mp4";
        } else if (contentType.startsWith("audio/")) {
            type = "direct";
            const ctExt = contentType.split("/")[1]?.split(";")[0];
            ext = ctExt ? "." + ctExt : ".mp3";
            audioOnly = true;
        }

        if (type) {
            chrome.tabs.get(tabId, (tab) => {
                if (chrome.runtime.lastError || !tab) return;
                
                const requestHeaders = pendingHeaders.get(requestId) || {};
                const pageTitle = tab.title ? sanitizeFilename(tab.title) : "media";
                
                const detectedPayload = {
                    url: url,
                    type: type,
                    title: pageTitle,
                    filename: pageTitle + ext,
                    quality: "Auto",
                    size: contentLength,
                    sourcePageUrl: tab.url || "",
                    referer: requestHeaders["Referer"] || requestHeaders["referer"] || tab.url,
                    headers: requestHeaders,
                    audioOnly: audioOnly
                };

                handleMediaDetected("MEDIA_DETECTED", detectedPayload, { tab: { id: tabId, url: tab.url || "" } }).catch(() => {});
            });
        }
        
        // Limpiar cabeceras una vez procesada la respuesta
        setTimeout(() => pendingHeaders.delete(requestId), 1000);
    },
    { urls: ["<all_urls>"] },
    ["responseHeaders", "extraHeaders"]
);

chrome.webRequest.onErrorOccurred.addListener(d => pendingHeaders.delete(d.requestId), { urls: ["<all_urls>"] });
chrome.webRequest.onCompleted.addListener(d => pendingHeaders.delete(d.requestId), { urls: ["<all_urls>"] });


// ─── Interceptar descargas del navegador ──────────────────────────────────────

chrome.downloads.onCreated.addListener((downloadItem) => {
    if (!isManagerOnline || !downloadItem.url.startsWith("http")) return;
    const interceptExts = [".zip", ".rar", ".7z", ".mp4", ".mkv", ".exe", ".pdf", ".apk"];
    if (interceptExts.some(ext => downloadItem.url.toLowerCase().includes(ext)) || downloadItem.fileSize > 5242880) {
        chrome.downloads.cancel(downloadItem.id, () => {
            handleDownloadRequest({
                url: downloadItem.url,
                type: "direct",
                title: downloadItem.filename,
                filename: downloadItem.filename
            }, { tab: { url: downloadItem.referrer || "" } }).catch(() => {});
        });
    }
});

// ─── Reglas DNR (cabeceras de red) ────────────────────────────────────────────

async function configureNetRequestRules() {
    const rules = [
        {
            id: 3, priority: 10,
            action: {
                type: "modifyHeaders",
                requestHeaders: [
                    { header: "Referer", operation: "set", value: "https://www4.animeflv.net/" },
                    { header: "Origin",  operation: "set", value: "https://www4.animeflv.net" }
                ]
            },
            condition: {
                regexFilter: ".*(tiktokcdn\\.com|playnixes\\.com|hgplaycdn\\.com|hglamioz\\.com|streamwish\\.to|medixiru\\.com).*",
                resourceTypes: ["xmlhttprequest", "media", "other"]
            }
        },
        {
            id: 4, priority: 15,
            action: {
                type: "modifyHeaders",
                requestHeaders: [
                    { header: "Referer", operation: "set", value: "https://medixiru.com/" },
                    { header: "Origin",  operation: "set", value: "https://medixiru.com" }
                ]
            },
            condition: {
                regexFilter: ".*(medixiru\\.com/(segments|hls|stream)).*",
                resourceTypes: ["xmlhttprequest", "media", "other"]
            }
        },
        {
            id: 5, priority: 10,
            action: {
                type: "modifyHeaders",
                requestHeaders: [
                    { header: "Referer", operation: "set", value: "https://hentaila.com/" },
                    { header: "Origin",  operation: "set", value: "https://hentaila.com" }
                ]
            },
            condition: {
                regexFilter: ".*(hvidserv\\.com|ghbrisk\\.com).*",
                resourceTypes: ["xmlhttprequest", "media", "other"]
            }
        },
        {
            id: 6, priority: 15,
            action: {
                type: "modifyHeaders",
                requestHeaders: [
                    { header: "Referer", operation: "set", value: "https://zilla-networks.com/" },
                    { header: "Origin",  operation: "set", value: "https://zilla-networks.com" }
                ]
            },
            condition: {
                regexFilter: ".*(zilla-networks\\.com).*",
                resourceTypes: ["xmlhttprequest", "media", "other"]
            }
        }
    ];
    try {
        const existing = await chrome.declarativeNetRequest.getSessionRules();
        await chrome.declarativeNetRequest.updateSessionRules({
            removeRuleIds: existing.map(r => r.id),
            addRules: rules
        });
        console.log("[SW] Reglas DNR configuradas:", rules.length);
    } catch (e) {
        console.error("[SW] Error DNR:", e);
    }
}
