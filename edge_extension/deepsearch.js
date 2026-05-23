// GnzDownload Content Script - DeepSearch v2

const DEEPSEARCH_RESULT_ACTION = "DEEPSEARCH_RESULT";

function sendRuntimeMessage(message) {
    try {
        const result = chrome.runtime.sendMessage(message);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

// Regex para configuraciones de reproductores comunes
const playerConfigRegex = /(?:file|source|src|hls|url)\s*[:=]\s*["'`](https?:\/\/[^"'`\s]+\.(?:m3u8|mp4|mpd|m4v)[^"'`\s]*)/gi;

function getVideoType(url) {
    if (!url) return null;
    const l = url.toLowerCase();
    if (l.includes("m3u8")) return "hls";
    if (l.includes(".mpd")) return "dash";
    if (/\.(mp4|mov|avi|flv|mkv|m4v)/.test(l)) return "direct";
    return null;
}

function sendResultsToSW(results) {
    if (!results || results.length === 0) return;
    results.forEach(result => {
        try {
            sendRuntimeMessage({
                action: DEEPSEARCH_RESULT_ACTION,
                payload: {
                    url: result.url,
                    type: result.type || getVideoType(result.url),
                    title: result.title || document.title || null,
                    sourcePageUrl: window.location.href
                }
            });
        } catch (e) { /* SW inactivo */ }
    });
}

function deobfuscateLinks() {
    let foundLinks = [];

    document.querySelectorAll("script").forEach(scriptElement => {
        try {
            const scriptContent = scriptElement.textContent;
            if (!scriptContent) return;

            // Estrategia 1: patrones de reproductores
            playerConfigRegex.lastIndex = 0;
            let match;
            while ((match = playerConfigRegex.exec(scriptContent)) !== null) {
                const url = match[1];
                const type = getVideoType(url);
                if (url && type) foundLinks.push({ url, type });
            }

            // Estrategia 2: Base64 que sean URLs de video
            const b64Matches = scriptContent.match(/[A-Za-z0-9+/]{40,}={0,2}/g) || [];
            for (const b64 of b64Matches) {
                try {
                    const decoded = atob(b64);
                    if (decoded.startsWith("http") && getVideoType(decoded)) {
                        foundLinks.push({ url: decoded, type: getVideoType(decoded) });
                    }
                } catch (e) { /* no es base64 válido */ }
            }
        } catch (e) {
            console.warn("[DeepSearch] Error en script:", e);
        }
    });

    // Deduplicar por URL
    const seen = new Set();
    return foundLinks.filter(l => { if (seen.has(l.url)) return false; seen.add(l.url); return true; });
}

console.log("[GnzDownload - DeepSearch] Ejecutando...");
sendResultsToSW(deobfuscateLinks());
