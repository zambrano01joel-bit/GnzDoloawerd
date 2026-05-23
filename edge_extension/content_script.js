// edge_extension/content_script.js
console.log("[GnzDownload] Content script cargado.");

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

// Ejemplo: Enviar un mensaje al Service Worker para verificar la conexión del servidor
sendRuntimeMessage({ action: "CHECK_SERVER" }, (response) => {
    if (chrome.runtime.lastError) {
        console.error("[GnzDownload - Content Script] Error al enviar mensaje al SW:", chrome.runtime.lastError.message);
        return;
    }
    if (response && response.online) {
        console.log("[GnzDownload - Content Script] Conexión con el servidor confirmada.");
    } else {
        console.warn("[GnzDownload - Content Script] El servidor no está disponible o no se pudo confirmar el estado.");
    }
});

// Aquí se podría añadir lógica para detectar enlaces o medios en la página.
// Por ahora, se mantiene simple para asegurar la carga del script.
console.log("[GnzDownload - Content Script] Iniciando escaneo básico de página...");
// Lógica de escaneo iría aquí.
// Ejemplo de cómo podría ser el escaneo inicial:
// (Esto es solo un placeholder; la lógica real dependerá de cómo se detectan los enlaces/medios)
function scanPageForDownloads() {
    console.log("[GnzDownload] Escaneando página para posibles descargas...");
    // Lógica para detectar enlaces/medios iría aquí.
    // Ejemplo: if (alguna_condicion_cumplida) { chrome.runtime.sendMessage({action: "MEDIA_DETECTED", payload: { url: "...", type: "..." }}); }
}

// Ejecutar escaneo inicial al cargar
scanPageForDownloads();

// Se podría usar un MutationObserver para detectar cambios dinámicos en la página si fuera necesario.
// const observer = new MutationObserver(() => { scanPageForDownloads(); });
// observer.observe(document.body, { childList: true, subtree: true });
