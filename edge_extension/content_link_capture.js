// GnzDownload Content Script - Link Capture & UI Injection

const CAPTURE_DIRECT_LINK_ACTION = "CAPTURE_DIRECT_LINK";
const MEDIA_DETECTED_ACTION = "MEDIA_DETECTED"; // Usado si DeepSearch necesita ser activado

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

// Helper para determinar el tipo de media desde la URL
function getMediaType(url) {
    if (!url) return null;
    if (url.includes('.m3u8')) return 'hls';
    if (url.includes('.mpd')) return 'dash';
    if (/\.(mp4|avi|mov|wmv|flv)$/i.test(url)) return 'direct';
    if (/\.(pdf|docx|doc|zip|rar|7z|txt|xls|xlsx)$/i.test(url)) return 'document';
    return null; 
}

// Función para inyectar botones de descarga
function injectDownloadButtons() {
    console.log("[GnzDownload - LinkCapture] Inyectando botones...");

    // 1. Encontrar elementos <video>
    document.querySelectorAll('video').forEach(videoElement => {
        const src = videoElement.src;
        const type = getMediaType(src);
        if (src && type === 'direct' && !videoElement.dataset.gnzAddedButton) {
            const button = createDownloadButton(src, type, videoElement.title || document.title);
            videoElement.parentNode.insertBefore(button, videoElement.nextSibling);
            videoElement.dataset.gnzAddedButton = 'true';
        }
    });

    // 2. Encontrar enlaces <a> a documentos y videos
    document.querySelectorAll('a[href]').forEach(linkElement => {
        const href = linkElement.href;
        const type = getMediaType(href);
        if (href && type && !linkElement.dataset.gnzAddedButton) {
            const button = createDownloadButton(href, type, linkElement.textContent.trim());
            linkElement.parentNode.insertBefore(button, linkElement.nextSibling);
            linkElement.dataset.gnzAddedButton = 'true';
        }
    });

    // 3. Casos especiales: SCRIBD (Extreme Injection + Key Extraction)
    if (window.location.hostname.includes("scribd.com")) {
        // --- Extracción de Access Key para Descarga Real ---
        const getScribdKey = () => {
            try {
                // 1. Extraer de la URL si ya estamos en un embed
                const urlParams = new URLSearchParams(window.location.search);
                if (urlParams.has('access_key')) {
                    return urlParams.get('access_key');
                }

                // 2. Extraer de la imagen original en metadata (Scribd a menudo filtra la llave aquí)
                const ogImage = document.querySelector('meta[property="og:image"]')?.content;
                if (ogImage) {
                    const match = ogImage.match(/\/original\/([a-zA-Z0-9_-]+)\//);
                    if (match && match[1]) return match[1];
                }

                // 3. Extraer de variables globales de Scribd
                const scriptText = Array.from(document.scripts).map(s => s.textContent).join(' ');
                const keyMatch = scriptText.match(/["']access_key["']\s*:\s*["']([^"']+)["']/);
                if (keyMatch && keyMatch[1]) return keyMatch[1];
                
                // 4. Fallback: buscar en el iframe de embed si existe
                const embedUrl = document.querySelector('iframe[src*="access_key="]')?.src;
                if (embedUrl) {
                    const embedParams = new URLSearchParams(new URL(embedUrl).search);
                    return embedParams.get('access_key');
                }
            } catch (e) {}
            return null;
        };

        const accessKey = getScribdKey();
        if (accessKey) {
            console.log("[GnzDownload] Scribd Access Key detectada:", accessKey);
            document.body.dataset.gnzScribdKey = accessKey;
        }

        // ... resto de la lógica de inyección ...
    }
}

// Función para crear un elemento de botón de descarga
function createDownloadButton(url, type, title) {
    const button = document.createElement('button'); // Usar <button> para mejor semántica
    const isDocument = type === 'document';
    button.textContent = isDocument ? ' ↓ Descargar Doc' : ' ↓ Descargar';
    button.classList.add('gnz-download-button'); 
    // Estilos inline básicos para feedback visual inmediato
    button.style.marginLeft = '10px'; 
    button.style.cursor = 'pointer';
    button.style.backgroundColor = isDocument ? '#2196F3' : '#4CAF50'; // Azul para docs, Verde para media
    button.style.color = 'white';
    button.style.padding = '5px 10px';
    button.style.borderRadius = '3px';
    button.style.border = 'none';
    button.style.fontSize = '0.9em';
    button.style.verticalAlign = 'middle';

    // Añadir data attributes para contexto
    button.dataset.gnzUrl = url;
    button.dataset.gnzType = type;
    button.dataset.gnzTitle = title;

    button.addEventListener('click', (event) => {
        event.preventDefault(); // Prevenir comportamiento por defecto del enlace si fuera uno
        console.log(`[GnzDownload - LinkCapture] Botón clickeado: ${url}`);

        sendRuntimeMessage({ action: "CHECK_SERVER" }, (response) => {
            if (chrome.runtime.lastError || !response || response.online !== true) {
                alert("El gestor está offline. Ábrelo primero.");
                return;
            }

            const payload = {
                url: url,
                type: type,
                title: title || document.title || null,
                sourcePageUrl: window.location.href
            };

            if (needsDeepSearchAnalysis(url)) {
                 sendRuntimeMessage({ action: MEDIA_DETECTED_ACTION, payload: payload });
            } else {
                 sendRuntimeMessage({ action: CAPTURE_DIRECT_LINK_ACTION, payload: payload });
            }
           
            const originalText = event.target.textContent;
            event.target.textContent = ' Añadido!';
            event.target.style.backgroundColor = '#0d47a1';
            setTimeout(() => {
                event.target.textContent = originalText;
                event.target.style.backgroundColor = isDocument ? '#2196F3' : '#4CAF50';
            }, 2000);
        });
    });

    return button;
}

function needsDeepSearchAnalysis(url) {
    return url.startsWith('blob:') || url.includes('?data=') || url.includes('?id=');
}

// --- Inicialización ---
injectDownloadButtons();

const observer = new MutationObserver((mutations) => {
    mutations.forEach(mutation => {
        if (mutation.addedNodes.length > 0) {
            mutation.addedNodes.forEach(node => {
                if (node.nodeType === Node.ELEMENT_NODE) {
                    if (node.tagName === 'VIDEO' || node.tagName === 'A' || node.querySelector('video, a[href]')) {
                        injectDownloadButtons();
                    }
                }
            });
        }
    });
});

observer.observe(document.body, { childList: true, subtree: true });

window.addEventListener('beforeunload', () => {
    if (observer) observer.disconnect();
});
