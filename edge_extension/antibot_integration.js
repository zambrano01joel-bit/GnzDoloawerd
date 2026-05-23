// GnzDownload - Anti-bot Video Server Integration v2
// Inyecta un botón "Descargar con Doloawerd" en páginas de video protegidas
// (Voe, Netu/hqq, StreamWish, etc.) para que el usuario reproduzca el video
// mientras el Service Worker captura el flujo HLS automáticamente.
//
// v2: Muestra estado del gestor (online/offline), lanza si es necesario,
//     y conecta correctamente con el flujo de captura + backend.
console.log("[GnzDownload] Cargando integración anti-bot...");

// ─── Servidores protegidos que requieren captura desde el navegador ──────────

const PROTECTED_DOMAINS = [
    "voe.sx",
    "bryantenunder.com",
    "hqq.ac",
    "netu.tv",
    "streamwish.com",
    "streamwish.to",
    "awish.pro",
    "wishembed.com",
    "doodstream.com",
    "dood.to",
    "dood.ws",
    "mixdrop.ag",
    "mixdrop.co",
    "mixdrop.to",
    "filemoon.sx",
    "filemoon.to"
];

let _gestorOnline = false;
let _checkingServer = false;

function isProtectedPage() {
    const host = window.location.hostname.toLowerCase();
    const path = window.location.pathname;
    const isEmbed = /\/[ewfv]\//.test(path) || document.querySelector("video");
    return isEmbed && PROTECTED_DOMAINS.some(d => host === d || host.endsWith("." + d));
}

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback || (() => {}));
        if (result && typeof result.catch === "function") result.catch(() => {});
    } catch (e) {}
}

// ─── Notificación flotante ───────────────────────────────────────────────────

function showNotification(text, type) {
    const prev = document.getElementById("gnz-antibot-notification");
    if (prev) prev.remove();
    const colors = { info: "#3f1d5a", success: "#1a6640", error: "#661a1a", warning: "#8a6d1a" };
    const n = document.createElement("div");
    n.id = "gnz-antibot-notification";
    Object.assign(n.style, {
        position: "fixed",
        bottom: "24px",
        right: "24px",
        zIndex: "9999999",
        background: colors[type] || colors.info,
        color: "white",
        padding: "12px 20px",
        borderRadius: "12px",
        fontFamily: "system-ui, sans-serif",
        fontSize: "14px",
        fontWeight: "500",
        boxShadow: "0 4px 16px rgba(0,0,0,0.5)",
        transition: "opacity 0.4s",
        opacity: "1",
        maxWidth: "380px",
        lineHeight: "1.4",
        pointerEvents: "none"
    });
    n.innerText = text;
    document.body.appendChild(n);
    setTimeout(() => {
        n.style.opacity = "0";
        setTimeout(() => n.remove(), 400);
    }, 7000);
}

// ─── Verificar estado del gestor ─────────────────────────────────────────────

function checkGestorOnline(callback) {
    if (_checkingServer) return;
    _checkingServer = true;
    // Timeout por si el SW no responde (evita _checkingServer stuck)
    const timer = setTimeout(() => {
        _checkingServer = false;
        if (callback) callback(false);
    }, 5000);
    sendRuntimeMessage({ action: "CHECK_SERVER" }, (response) => {
        clearTimeout(timer);
        if (!_checkingServer) return; // Ya respondió el timeout
        _checkingServer = false;
        const online = !!(response && response.online);
        _gestorOnline = online;
        if (callback) callback(online);
        // Actualizar UI del botón si ya fue creado
        const dot = document.getElementById("gnz-status-dot");
        if (dot) {
            dot.style.background = online ? "#22c55e" : "#ef4444";
            dot.title = online ? "Gestor conectado" : "Gestor desconectado";
        }
        const statusLabel = document.getElementById("gnz-status-label");
        if (statusLabel) {
            statusLabel.textContent = online ? "Conectado" : "Desconectado";
        }
    });
}

function launchGestor(callback) {
    showNotification("⏳ Iniciando Doloawerd...", "info");
    sendRuntimeMessage({ action: "LAUNCH_APP" }, (response) => {
        const ok = !!(response && response.success);
        if (ok) {
            showNotification("✅ Gestor iniciado correctamente", "success");
            _gestorOnline = true;
        } else {
            showNotification("⚠️ No se pudo iniciar el gestor automáticamente. Ábrelo manualmente.", "warning");
        }
        if (callback) callback(ok);
    });
}

// ─── Escuchar mensajes del SW ────────────────────────────────────────────────

chrome.runtime.onMessage.addListener((msg) => {
    // Notificaciones generales
    if (msg.action === "MESSAGE" && msg.payload) {
        const { type, text } = msg.payload;
        if (type === "success") showNotification("✅ " + text, "success");
        else if (type === "error") showNotification("❌ " + text, "error");
        else if (type === "info") showNotification("⏳ " + text, "info");
    }
    // Actualización de estado del servidor
    if (msg.action === "SERVER_STATUS" && msg.payload) {
        _gestorOnline = !!msg.payload.online;
        const dot = document.getElementById("gnz-status-dot");
        if (dot) {
            dot.style.background = _gestorOnline ? "#22c55e" : "#ef4444";
        }
        const statusLabel = document.getElementById("gnz-status-label");
        if (statusLabel) {
            statusLabel.textContent = _gestorOnline ? "Conectado" : "Desconectado";
        }
    }
    // Captura requerida (el SW pide al usuario que reproduzca el video)
    if (msg.action === "BROWSER_CAPTURE_REQUIRED") {
        showNotification("🎬 Reproduce el video para capturar el stream", "info");
        const video = document.querySelector("video");
        if (video) video.scrollIntoView({ behavior: "smooth", block: "center" });
    }
});

// ─── Inyección del botón ────────────────────────────────────────────────────

let _captureListener = null;
let _pendingFallback = null;
let _btnState = "idle"; // idle | launching | ready | capturing | downloading

function injectButton() {
    if (!isProtectedPage()) return;
    if (document.getElementById("gnz-antibot-btn")) return;

    console.log("[GnzDownload] Inyectando botón de descarga en:", window.location.hostname);

    // 1. Verificar estado del gestor inmediatamente
    checkGestorOnline();

    const container = document.createElement("div");
    container.id = "gnz-antibot-btn";

    Object.assign(container.style, {
        position: "fixed",
        top: "16px",
        right: "16px",
        zIndex: "9999998",
        display: "flex",
        alignItems: "center",
        gap: "6px",
        background: "#1a1a2e",
        border: "1px solid #333",
        borderRadius: "10px",
        padding: "6px",
        boxShadow: "0 4px 16px rgba(0,0,0,0.5)",
        fontFamily: "system-ui, -apple-system, sans-serif",
        fontSize: "13px",
        fontWeight: "600",
        color: "white",
        userSelect: "none"
    });

    function renderUI() {
        if (_btnState === "idle") {
            container.innerHTML = `
                <div id="gnz-status-dot" style="
                    width:8px; height:8px; border-radius:50%;
                    background:${_gestorOnline ? "#22c55e" : "#ef4444"};
                    margin-left:6px; flex-shrink:0;
                " title="${_gestorOnline ? "Gestor conectado" : "Gestor desconectado"}"></div>
                <div style="
                    display:flex; align-items:center; gap:6px; padding:6px 12px;
                    background:${_gestorOnline ? "#3f1d5a" : "#2a2a3e"};
                    border-radius:7px; cursor:pointer;
                    transition:background 0.2s; flex:1;
                " id="gnz-antibot-action">
                    <svg viewBox="0 0 24 24" width="14" height="14" fill="white">
                        <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
                    </svg>
                    <span id="gnz-status-label" style="font-size:12px;">
                        ${_gestorOnline ? "Descargar" : "Reconectar"}
                    </span>
                </div>
            `;
            const action = container.querySelector("#gnz-antibot-action");
            if (action) {
                action.onmouseover = () => { action.style.background = _gestorOnline ? "#4a236a" : "#3a3a4e"; };
                action.onmouseout  = () => { action.style.background = _gestorOnline ? "#3f1d5a" : "#2a2a3e"; };
                action.onclick = handleActionClick;
            }
        } else if (_btnState === "launching") {
            container.innerHTML = `
                <div style="
                    display:flex; align-items:center; gap:8px; padding:8px 14px;
                    background:#2a1a3e; border-radius:7px;
                ">
                    <span style="font-size:14px">⏳</span>
                    <span style="font-size:12px;">Iniciando gestor...</span>
                </div>
            `;
        } else if (_btnState === "ready") {
            container.innerHTML = `
                <div id="gnz-status-dot" style="
                    width:8px; height:8px; border-radius:50%;
                    background:#22c55e; margin-left:6px; flex-shrink:0;
                " title="Gestor conectado"></div>
                <div style="
                    display:flex; align-items:center; gap:6px; padding:6px 12px;
                    background:#3f1d5a; border-radius:7px; cursor:pointer;
                    transition:background 0.2s; flex:1;
                " id="gnz-antibot-action">
                    <svg viewBox="0 0 24 24" width="14" height="14" fill="white">
                        <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
                    </svg>
                    <span style="font-size:12px;">Capturar stream</span>
                </div>
            `;
            const action = container.querySelector("#gnz-antibot-action");
            if (action) {
                action.onmouseover = () => { action.style.background = "#4a236a"; };
                action.onmouseout  = () => { action.style.background = "#3f1d5a"; };
                action.onclick = () => startCapture();
            }
        } else if (_btnState === "capturing") {
            container.innerHTML = `
                <div id="gnz-status-dot" style="
                    width:8px; height:8px; border-radius:50%;
                    background:#22c55e; margin-left:6px; flex-shrink:0;
                    animation:gnz-pulse 1s infinite;
                " title="Capturando..."></div>
                <div style="
                    display:flex; align-items:center; gap:6px; padding:6px 12px;
                    background:#2a1a3e; border-radius:7px; flex:1;
                ">
                    <span style="font-size:14px">⏳</span>
                    <span style="font-size:12px;">Dale PLAY al video</span>
                </div>
            `;
        } else if (_btnState === "downloading") {
            container.innerHTML = `
                <div id="gnz-status-dot" style="
                    width:8px; height:8px; border-radius:50%;
                    background:#22c55e; margin-left:6px; flex-shrink:0;
                    animation:gnz-pulse 1s infinite;
                " title="Descargando"></div>
                <div id="gnz-downloading-content" style="
                    display:flex; align-items:center; gap:6px; padding:6px 12px;
                    background:#1a6640; border-radius:7px; flex:1;
                    min-width:100px;
                ">
                    <svg viewBox="0 0 24 24" width="14" height="14" fill="#22c55e">
                        <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
                    </svg>
                    <span id="gnz-downloading-label" style="font-size:12px;">Descargando en Doloawerd</span>
                </div>
            `;
        }
    }

    // ─── Manejador principal del botón ─────────────────────────────────────

    function handleActionClick() {
        if (_btnState === "launching") return;

        if (!_gestorOnline) {
            // Intentar lanzar el gestor
            _btnState = "launching";
            renderUI();
            launchGestor((ok) => {
                if (ok) {
                    _btnState = "ready";
                    renderUI();
                    // Auto-capturar después de 2s
                    setTimeout(() => startCapture(), 2000);
                } else {
                    // Falló: volver a idle pero mostrar que está offline
                    _gestorOnline = false;
                    _btnState = "idle";
                    renderUI();
                    showNotification(
                        "⚠️ No pude iniciar el gestor. Ábrelo manualmente (iniciar.bat) y vuelve a intentar.",
                        "warning"
                    );
                }
            });
            return;
        }

        // Gestor online → iniciar captura
        _btnState = "ready";
        renderUI();
        setTimeout(() => startCapture(), 300);
    }

    // ─── Iniciar captura ───────────────────────────────────────────────────

    function startCapture() {
        if (_btnState === "capturing" || _btnState === "downloading") return;

        _btnState = "capturing";
        renderUI();
        showNotification("⏳ Dale PLAY al video para capturar el stream...", "info");

        // 1. Limpiar listener anterior
        if (_captureListener) {
            chrome.runtime.onMessage.removeListener(_captureListener);
            _captureListener = null;
        }

        // 2. Enviar la URL actual al backend primero (para que el gestor sepa)
        //    Luego activar auto-captura en el SW
        sendRuntimeMessage({
            action: "ENABLE_AUTO_CAPTURE",
            payload: {
                url: window.location.href,
                title: document.title,
                referer: window.location.href
            }
        });

        // 3. Hacer scroll al video
        const video = document.querySelector("video");
        if (video) {
            video.scrollIntoView({ behavior: "smooth", block: "center" });
        } else {
            // Buscar iframe
            const iframe = document.querySelector("iframe");
            if (iframe) iframe.scrollIntoView({ behavior: "smooth", block: "center" });
        }

        // 4. Escuchar mensajes del SW sobre la captura
        _captureListener = (msg) => {
            // Éxito: el SW capturó el stream y lo envió al gestor
            if (msg.action === "MESSAGE" && msg.payload) {
                if (msg.payload.type === "success") {
                    // Si hay un fallback pendiente, cancelarlo (evita duplicar descargas)
                    if (_pendingFallback) {
                        clearTimeout(_pendingFallback);
                        _pendingFallback = null;
                    }
                    _btnState = "downloading";
                    renderUI();
                    showNotification("✅ Stream enviado al gestor. Descargando...", "success");
                    // Mantener "Descargando" visible 10s, luego volver a idle
                    setTimeout(() => {
                        if (_captureListener) {
                            chrome.runtime.onMessage.removeListener(_captureListener);
                            _captureListener = null;
                        }
                        _btnState = "idle";
                        renderUI();
                    }, 10000);
                }
            }
            // Fallback: el SW detectó un HLS real via webRequest (MEDIA_DETECTED)
            // Útil si el auto-capture flag expiró pero el usuario dio PLAY
            if (msg.action === "MEDIA_DETECTED" && msg.payload) {
                const pType = (msg.payload.type || '').toLowerCase();
                const pUrl = (msg.payload.url || '').toLowerCase();
                const isVideoStream = pType === 'hls' || pType === 'dash' ||
                                     pUrl.includes('.m3u8') || pUrl.includes('.mpd');
                if (isVideoStream && _btnState === 'capturing') {
                    _btnState = "downloading";
                    renderUI();
                    showNotification("✅ Stream de video detectado. Enviando al gestor...", "success");
                    
                    // ⚠️ Debounce: esperar 800ms antes de enviar DOWNLOAD_ITEM
                    // Si el auto-capture del SW también está activo, enviará MESSAGE success
                    // y cancelaremos este fallback para evitar descargas duplicadas.
                    _pendingFallback = setTimeout(() => {
                        _pendingFallback = null;
                        sendRuntimeMessage({
                            action: 'DOWNLOAD_ITEM',
                            payload: {
                                url: msg.payload.url,
                                type: 'hls',
                                title: msg.payload.title || document.title,
                                referer: msg.payload.referer || msg.payload.sourcePageUrl || window.location.href,
                                headers: msg.payload.headers || {}
                            }
                        });
                    }, 800);
                    
                    setTimeout(() => {
                        if (_captureListener) {
                            chrome.runtime.onMessage.removeListener(_captureListener);
                            _captureListener = null;
                        }
                        _btnState = "idle";
                        renderUI();
                    }, 10000);
                }
            }
            // El SW notifica que requiere captura (BROWSER_CAPTURE_REQUIRED)
            if (msg.action === "BROWSER_CAPTURE_REQUIRED") {
                showNotification("🎬 Reproduce el video ahora para capturar el stream", "info");
                const v = document.querySelector("video");
                if (v) v.scrollIntoView({ behavior: "smooth", block: "center" });
            }
            // Estado del SW sobre la descarga — actualiza el label del botón
            if (msg.action === "DOWNLOAD_STATUS_UPDATE" && msg.payload) {
                const label = document.getElementById("gnz-downloading-label");
                if (label && msg.payload.message) {
                    // Mostrar progreso (ej: "Descargando — 45%" o "Buffer: 10/30")
                    label.textContent = `Descargando — ${msg.payload.message}`;
                }
                if (msg.payload.status === "completed") {
                    showNotification(`✅ Descarga completada: ${msg.payload.message || ""}`, "success");
                } else if (msg.payload.status === "downloading") {
                    showNotification(`⏳ ${msg.payload.message || "Descargando..."}`, "info");
                }
            }
        };
        chrome.runtime.onMessage.addListener(_captureListener);

        // Timeout: restaurar después de 60s
        setTimeout(() => {
            if (_captureListener) {
                chrome.runtime.onMessage.removeListener(_captureListener);
                _captureListener = null;
            }
            if (_btnState === "capturing") {
                _btnState = "idle";
                renderUI();
                showNotification("⏰ Tiempo agotado. Dale PLAY al video e intenta de nuevo.", "warning");
            }
        }, 60000);
    }

    renderUI();
    document.body.appendChild(container);

    // Agregar keyframe para animación de pulso
    const style = document.createElement("style");
    style.textContent = `@keyframes gnz-pulse { 0%,100% { opacity:1; } 50% { opacity:0.5; } }`;
    style.id = "gnz-antibot-style";
    if (!document.getElementById("gnz-antibot-style")) {
        document.head.appendChild(style);
    }

    // Revisar estado del gestor periódicamente
    setInterval(checkGestorOnline, 15000);
}

// ─── Observador para páginas dinámicas ───────────────────────────────────────

injectButton();

let _debounce = null;
const observer = new MutationObserver(() => {
    clearTimeout(_debounce);
    _debounce = setTimeout(injectButton, 1000);
});
if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true });
} else {
    document.addEventListener("DOMContentLoaded", () => {
        observer.observe(document.body, { childList: true, subtree: true });
    });
}

setTimeout(injectButton, 2000);
setTimeout(injectButton, 5000);
