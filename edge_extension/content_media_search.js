// GnzDownload Content Script - Media Search

const SCAN_INTERVAL = 3000;
const MEDIA_DETECTED_ACTION = "MEDIA_DETECTED";
let currentMediaDetections = []; 
let floatingPanelOpen = false;

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

// --- Escaneo del DOM ---

function scanPageForMedia() {
    console.log("[GnzDownload - MediaSearch] Escaneando DOM en busca de media...");
    let foundMedia = [];

    // Función recursiva para atravesar Shadow DOM
    function scanNode(node) {
        if (!node) return;

        // 1. Encontrar elementos <video> y <audio>
        if (node.tagName === 'VIDEO' || node.tagName === 'AUDIO') {
            const src = node.src || node.currentSrc;
            const type = getVideoType(src);
            if (src && (type === 'direct' || type === 'hls' || type === 'dash')) {
                if (!node.dataset.gnzAddedButton) {
                    foundMedia.push({
                        url: src,
                        type: type,
                        title: document.title || null,
                        sourcePageUrl: window.location.href,
                        audioOnly: node.tagName === 'AUDIO'
                    });
                    console.log(`[GnzDownload] Encontrado elemento ${node.tagName}: ${src}`);
                }
            }
            // También revisar <source> dentro
            node.querySelectorAll('source').forEach(s => {
                const sType = getVideoType(s.src);
                if (s.src && sType) {
                    foundMedia.push({
                        url: s.src,
                        type: sType,
                        title: document.title,
                        sourcePageUrl: window.location.href
                    });
                }
            });
        }

        // 2. Encontrar enlaces <a>
        if (node.tagName === 'A' && node.href) {
            const type = getVideoType(node.href);
            if (type) {
                foundMedia.push({
                    url: node.href,
                    type: type,
                    title: node.textContent.trim() || document.title || null,
                    sourcePageUrl: window.location.href
                });
            }
        }

        // 2b. Encontrar botones/enlaces con URL de servidor embebida (Hianime).
        if (node.dataset && node.dataset.serverUrl) {
            const serverUrl = node.dataset.serverUrl;
            if (serverUrl && /^https?:\/\//i.test(serverUrl)) {
                const provider = node.dataset.server || getProviderFromUrl(serverUrl) || getProviderName(serverUrl);
                const version = node.dataset.version ? ` ${node.dataset.version.toUpperCase()}` : '';
                foundMedia.push({
                    url: serverUrl,
                    type: 'iframe_video',
                    title: `${provider}${version} - ${document.title}`,
                    sourcePageUrl: window.location.href,
                    referer: window.location.href,
                    provider: provider
                });
            }
        }

        // 3. Encontrar iframes
        if (node.tagName === 'IFRAME') {
            try {
                const src = node.src || node.dataset.src;
                if (src) {
                    let provider = getProviderFromUrl(src);
                    if (provider) {
                        foundMedia.push({
                            url: src,
                            type: 'iframe_video',
                            title: `${provider} - ${document.title}`,
                            sourcePageUrl: window.location.href,
                            provider: provider
                        });
                    }
                }
            } catch (e) {}
        }

        // Atravesar hijos
        if (node.children) {
            for (let child of node.children) {
                scanNode(child);
            }
        }

        // Atravesar Shadow DOM si existe
        if (node.shadowRoot) {
            for (let child of node.shadowRoot.children) {
                scanNode(child);
            }
        }
    }

    scanNode(document.body);

    // 4. Detectar Servidores de AnimeFLV (Tabs)
    const serverTabs = document.querySelectorAll('ul.test-servidor li');
    if (serverTabs.length > 0) {
        serverTabs.forEach(tab => {
            const provider = tab.textContent.trim();
            const videoData = tab.dataset.video;
            if (videoData && (videoData.startsWith('http') || videoData.includes('embed'))) {
                foundMedia.push({
                    url: videoData,
                    type: 'iframe_video',
                    title: `${provider} - ${document.title}`,
                    sourcePageUrl: window.location.href,
                    provider: provider
                });
            }
        });
    }

    // 4b. NekoAnime genera el HLS por API a partir del nekocode de la página.
    if (/nekoanime\.mx/i.test(location.hostname) && document.querySelector('meta[property="nekocode"]')) {
        foundMedia.push({
            url: window.location.href,
            type: 'iframe_video',
            title: document.title || 'NekoAnime',
            sourcePageUrl: window.location.href,
            referer: window.location.href,
            provider: 'NekoAnime'
        });
    }

    // 5. Escaneo agresivo de scripts
    try {
        const scripts = document.querySelectorAll('script');
        for (const s of scripts) {
            const content = s.textContent;
            if (!content) continue;

            // AnimeFLV
            if (/var\s+videos\s*=/.test(content)) {
                const match = content.match(/var\s+videos\s*=\s*(\{[\s\S]*?\});/);
                if (match) {
                    try {
                        const videosObj = parseVideosObject(match[1]);
                        foundMedia.push(...buildAnimeFlvMediaItems(videosObj));
                    } catch (err) {}
                }
            }

            // HentaiLA/Svelte serializa mirrors como {server:"...",url:"..."}.
            const embedMatches = content.matchAll(/\{server:"([^"]+)",url:"(https?:\/\/[^"]+)"\}/g);
            for (const match of embedMatches) {
                foundMedia.push({
                    url: match[2],
                    type: 'iframe_video',
                    title: `${match[1]} - ${document.title}`,
                    sourcePageUrl: window.location.href,
                    referer: window.location.href,
                    provider: match[1]
                });
            }

            // Búsqueda de manifiestos ocultos (.m3u8, .mpd) en JSON o strings
            const manifestMatches = content.match(/https?:\/\/[^\s'"><\\]+\.(m3u8|mpd)[^\s'"><\\]*/gi);
            if (manifestMatches) {
                manifestMatches.forEach(mUrl => {
                    foundMedia.push({
                        url: mUrl,
                        type: mUrl.toLowerCase().includes('.m3u8') ? 'hls' : 'dash',
                        title: document.title,
                        sourcePageUrl: window.location.href
                    });
                });
            }
        }
    } catch (e) {}

    if (foundMedia.length > 0) {
        sendMediaToServiceWorker(foundMedia);
    }
}

function getProviderFromUrl(url) {
    const s = url.toLowerCase();
    if (s.includes('youtube.com/embed/') || s.includes('youtu.be/')) return 'YouTube';
    if (s.includes('mega.nz/embed')) return 'Mega';
    if (isStreamTapeUrl(s)) return 'StreamTape';
    if (s.includes('medixiru.com/e/')) return 'Medixiru';
    if (s.includes('voe.sx/e/')) return 'VOE';
    if (s.includes('ok.ru/videoembed')) return 'OK.ru';
    if (s.includes('tryembed.us.cc')) return 'TryEmbed';
    if (s.includes('vidnest.fun')) return 'VidNest';
    if (s.includes('megacloud')) return 'MegaCloud';
    if (s.includes('yourupload.com')) return 'YourUpload';
    if (s.includes('mp4upload.com')) return 'MP4Upload';
    if (s.includes('ryderjet.com') || s.includes('vidhide')) return 'VidHide';
    if (s.includes('streamwish') || s.includes('wish.gy') || s.includes('wishembed')) return 'StreamWish';
    if (s.includes('hvidserv.com') || s.includes('ghbrisk.com')) return 'HentaiLA / Hvidserv';
    if (s.includes('dood')) return 'DoodStream';
    if (s.includes('mixdrop')) return 'MixDrop';
    if (s.includes('playnixes') || s.includes('hglamioz')) return 'PlayNixes';
    return null;
}


function getVideoType(url) {
    if (!url) return null;
    const lUrl = url.toLowerCase();
    if (lUrl.includes('m3u8')) return 'hls';
    if (lUrl.includes('.mpd')) return 'dash';
    if (/\.(mp4|avi|mov|flv|mkv)$/i.test(lUrl)) return 'direct';
    return null; 
}

function parseVideosObject(raw) {
    try {
        return JSON.parse(raw);
    } catch (jsonError) {
        const normalized = raw
            .replace(/([{,]\s*)([A-Za-z0-9_]+)\s*:/g, '$1"$2":')
            .replace(/'/g, '"');
        return JSON.parse(normalized);
    }
}

function getAnimeFlvVideosFromPage() {
    if (!/animeflv\.net/i.test(location.hostname)) return null;
    try {
        const script = document.createElement('script');
        const eventName = 'gnz-animeflv-videos-' + Date.now() + '-' + Math.random().toString(16).slice(2);
        script.textContent = `
            document.dispatchEvent(new CustomEvent('${eventName}', {
                detail: typeof videos !== 'undefined' ? videos : null
            }));
        `;
        let videosObj = null;
        document.addEventListener(eventName, (event) => {
            videosObj = event.detail;
        }, { once: true });
        (document.documentElement || document.head || document.body).appendChild(script);
        script.remove();
        return videosObj;
    } catch (err) {
        console.warn('[GnzDownload] No se pudo leer window.videos:', err);
        return null;
    }
}

function buildAnimeFlvMediaItems(videosObj) {
    const items = [];
    const allServers = [...(videosObj.SUB || []), ...(videosObj.DUB || [])];

    allServers.forEach(v => {
        const server = (v.server || '').toLowerCase();
        let url = v.url || v.code || '';
        if (!url) return;

        if (!url.startsWith('http')) {
            url = buildProviderUrl(server, url);
        }

        url = normalizeStreamTapeUrl(url);

        if (url && url.startsWith('http')) {
            items.push({
                url: url,
                type: 'iframe_video',
                title: `${v.server ? v.server.toUpperCase() : 'Video'} - ${document.title}`,
                sourcePageUrl: window.location.href,
                provider: v.server || 'unknown',
                referer: window.location.href,
                quality: v.quality || (url.includes('1080') ? '1080p' : url.includes('720') ? '720p' : 'Auto')
            });
        }
    });

    return items;
}

function buildProviderUrl(server, code) {
    if (server === 'sw' || server === 'streamwish') return `https://streamwish.to/e/${code}`;
    if (server === 'stape' || server === 'streamtape') return `https://streamtape.com/e/${code}`;
    if (server === 'mega') return `https://mega.nz/embed/${code.startsWith('!') ? code : '!' + code}`;
    if (server === 'doodstream' || server === 'dood') return `https://dood.to/e/${code}`;
    if (server === 'mixdrop') return `https://mixdrop.ag/e/${code}`;
    if (server === 'playnixes' || server === 'pw') return `https://playnixes.com/e/${code}`;
    if (server === 'medixiru') return `https://medixiru.com/e/${code}`;
    if (server === 'voe') return `https://voe.sx/e/${code}`;
    if (server === 'okru') return `https://ok.ru/videoembed/${code}`;
    if (server === 'yu' || server === 'yourupload') return `https://www.yourupload.com/embed/${code}`;
    return code;
}

function isStreamTapeUrl(url) {
    const lUrl = (url || '').toLowerCase();
    return lUrl.includes('streamtape.com/e/') || lUrl.includes('streamtape.com/v/');
}

function normalizeStreamTapeUrl(url) {
    if (!url) return url;
    return isStreamTapeUrl(url) ? url.replace('/v/', '/e/') : url;
}

function sendMediaToServiceWorker(mediaList) {
    const uniqueMedia = mediaList.filter(item => !currentMediaDetections.some(existing => getMediaDedupeKey(existing) === getMediaDedupeKey(item)));
    if (uniqueMedia.length > 0) {
        addMediaToFloatingPanel(uniqueMedia);
        uniqueMedia.forEach(item => {
            sendRuntimeMessage({ action: MEDIA_DETECTED_ACTION, payload: item });
        });
    }
}

// --- Botón flotante tipo IDM ---

function canShowFloatingDownloader() {
    try {
        return window.top === window && document.documentElement && document.body;
    } catch {
        return false;
    }
}

function addMediaToFloatingPanel(items) {
    const list = Array.isArray(items) ? items : [items];
    let changed = false;

    list.forEach(item => {
        if (!item || !item.url) return;
        const itemKey = getMediaDedupeKey(item);
        const existing = currentMediaDetections.find(media => getMediaDedupeKey(media) === itemKey);
        if (existing) {
            Object.assign(existing, item);
        } else {
            currentMediaDetections.push(item);
            changed = true;
        }
    });

    if (canShowFloatingDownloader() && (changed || currentMediaDetections.length > 0)) {
        ensureFloatingDownloader();
        renderFloatingDownloader();
    }
}

function updateFloatingMedia(item) {
    if (!canShowFloatingDownloader() || !item || !item.url) return;
    const itemKey = getMediaDedupeKey(item);
    const existing = currentMediaDetections.find(media => getMediaDedupeKey(media) === itemKey);
    if (existing) Object.assign(existing, item);
    else currentMediaDetections.push(item);
    ensureFloatingDownloader();
    renderFloatingDownloader();
}

function ensureFloatingDownloader() {
    if (document.getElementById('gnz-floating-downloader')) return;
    if (!document.body) return;

    const root = document.createElement('div');
    root.id = 'gnz-floating-downloader';
    root.style.cssText = [
        'position:fixed',
        'right:18px',
        'bottom:18px',
        'z-index:2147483647',
        'font-family:Inter,Outfit,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif',
        'color:#f8fafc'
    ].join(';');

    root.innerHTML = `
        <div id="gnz-download-panel" style="display:none"></div>
        <button id="gnz-download-fab" type="button" title="Mostrar enlaces descargables">
            <span id="gnz-fab-icon">↓</span>
            <span id="gnz-fab-text">Descargar</span>
            <span id="gnz-fab-count">0</span>
        </button>
    `;
    document.body.appendChild(root);

    const fab = root.querySelector('#gnz-download-fab');
    fab.style.cssText = [
        'height:44px',
        'min-width:138px',
        'border:0',
        'border-radius:8px',
        'background:#0f172a',
        'color:#fff',
        'box-shadow:0 10px 30px rgba(15,23,42,.38)',
        'display:flex',
        'align-items:center',
        'justify-content:center',
        'gap:8px',
        'padding:0 12px',
        'cursor:pointer',
        'font-size:13px',
        'font-weight:700',
        'line-height:1',
        'outline:1px solid rgba(255,255,255,.14)'
    ].join(';');

    root.querySelector('#gnz-fab-icon').style.cssText = 'font-size:18px;line-height:1';
    root.querySelector('#gnz-fab-count').style.cssText = [
        'min-width:20px',
        'height:20px',
        'border-radius:999px',
        'background:#22c55e',
        'color:#052e16',
        'display:inline-flex',
        'align-items:center',
        'justify-content:center',
        'font-size:12px',
        'font-weight:800',
        'padding:0 5px'
    ].join(';');

    fab.addEventListener('click', () => {
        floatingPanelOpen = !floatingPanelOpen;
        renderFloatingDownloader();
    });
}

function renderFloatingDownloader() {
    const root = document.getElementById('gnz-floating-downloader');
    if (!root) return;

    const items = currentMediaDetections.filter(item => item && item.url);
    root.style.display = items.length > 0 ? 'block' : 'none';
    root.querySelector('#gnz-fab-count').textContent = String(items.length);

    const panel = root.querySelector('#gnz-download-panel');
    panel.style.cssText = [
        `display:${floatingPanelOpen ? 'block' : 'none'}`,
        'width:min(360px, calc(100vw - 36px))',
        'max-height:min(420px, calc(100vh - 88px))',
        'overflow:auto',
        'margin-bottom:10px',
        'background:#111827',
        'border:1px solid rgba(255,255,255,.14)',
        'border-radius:8px',
        'box-shadow:0 18px 46px rgba(0,0,0,.42)',
        'padding:10px'
    ].join(';');

    if (!floatingPanelOpen) return;

    panel.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px">
            <div style="font-size:13px;font-weight:800;color:#fff">Enlaces detectados</div>
            <div style="display:flex;gap:5px">
                <button id="gnz-rescan" type="button" title="Volver a escanear la página">🔄</button>
                <button id="gnz-download-all" type="button">Todo</button>
            </div>
        </div>
        <div id="gnz-download-items"></div>
    `;

    const rescanBtn = panel.querySelector('#gnz-rescan');
    rescanBtn.style.cssText = buttonStyle('#374151', '#fff') + ';padding:0 8px';
    rescanBtn.addEventListener('click', () => {
        currentMediaDetections = [];
        scanPageForMedia();
        renderFloatingDownloader();
    });


    const allBtn = panel.querySelector('#gnz-download-all');
    allBtn.style.cssText = buttonStyle('#22c55e', '#052e16');
    allBtn.addEventListener('click', () => {
        items.forEach(item => sendFloatingDownload(item));
    });

    const list = panel.querySelector('#gnz-download-items');
    items.slice(0, 12).forEach((item, index) => {
        const row = document.createElement('div');
        const title = item.filename || item.title || `Media ${index + 1}`;
        const provider = item.provider || getProviderName(item.url);
        const isLive = item.type === 'hls' || item.type === 'dash' || item.isLive;
        const typeLabel = isLive ? 'LIVE' : (item.type || 'video');
        const status = item.message || item.status || 'Detectado';
        const typeColor = isLive ? '#ef4444' : '#9ca3af';

        row.style.cssText = [
            'display:grid',
            'grid-template-columns:1fr auto',
            'gap:8px',
            'align-items:center',
            'padding:8px 0',
            'border-top:1px solid rgba(255,255,255,.08)'
        ].join(';');

        row.innerHTML = `
            <div style="min-width:0">
                <div title="${escapeHtml(title)}" style="font-size:12px;font-weight:700;color:#f8fafc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(title)}</div>
                <div style="display:flex;gap:6px;align-items:center;min-width:0;margin-top:3px;color:#9ca3af;font-size:11px">
                    <span style="color:${typeColor};font-weight:800">${escapeHtml(typeLabel)}</span>
                    <span>${escapeHtml(provider)}</span>
                    <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(status)}</span>
                </div>
            </div>
            <button type="button" data-url="${escapeHtml(item.url)}">${isLive ? 'Grabar' : 'Descargar'}</button>
        `;


        const btn = row.querySelector('button');
        btn.style.cssText = buttonStyle('#2563eb', '#fff');
        btn.addEventListener('click', () => {
            btn.disabled = true;
            btn.textContent = 'Enviando';
            item.status = 'downloading';
            item.message = 'Enviando al gestor';
            sendFloatingDownload(item);
            renderFloatingDownloader();
        });

        list.appendChild(row);
    });
}

function sendFloatingDownload(item) {
    if (isBrowserCaptureProvider(item)) {
        item.status = 'waiting';
        item.message = 'Reproduce el video para capturar HLS';
        sendRuntimeMessage({ action: 'ENABLE_AUTO_CAPTURE', payload: item });
        loadProtectedIframe(item.url);
        renderFloatingDownloader();
        return;
    }

    sendRuntimeMessage({ action: 'DOWNLOAD_ITEM', payload: item }, (response) => {
        if (chrome.runtime.lastError || !response || response.ok === false) {
            item.status = 'error';
            item.message = 'No se pudo enviar al gestor';
            renderFloatingDownloader();
        }
    });
}

function isBrowserCaptureProvider(item) {
    const value = `${item.provider || ''} ${item.url || ''}`.toLowerCase();
    return value.includes('streamwish') || value.includes('wish.gy') ||
           value.includes('awish') || value.includes('wishembed') ||
           value.includes('hvidserv.com') || value.includes('ghbrisk.com') ||
           value.includes('hentaila / hvidserv') ||
           value.includes('vidnest.fun') ||
           value.includes('voe.sx') || value.includes('bryantenunder.com') ||
           value.includes('hqq.ac') || value.includes('netu.tv') ||
           value.includes('doodstream') || value.includes('dood.to') ||
           value.includes('dood.ws') || value.includes('filemoon') ||
           value.includes('mixdrop');
}

function loadProtectedIframe(url) {
    if (!url) return;
    const iframe = document.querySelector([
        'iframe[src*="hvidserv.com"]',
        'iframe[src*="ghbrisk.com"]',
        'iframe[src*="vidnest.fun"]',
        'iframe[src*="streamwish"]',
        'iframe[src*="wish"]',
        'iframe[src*="embed"]',
        'iframe'
    ].join(', '));
    if (iframe) {
        iframe.src = url;
        iframe.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
}

function getProviderName(url) {
    try {
        return new URL(url).hostname.replace(/^www\./, '');
    } catch {
        return 'link';
    }
}

function getMediaDedupeKey(item) {
    if (!item || !item.url) return '';
    const type = (item.type || '').toLowerCase();
    const provider = (item.provider || getProviderName(item.url) || '').toLowerCase();
    const title = (item.filename || item.title || '').toLowerCase().replace(/\s+/g, ' ').trim();

    if ((type === 'hls' || type === 'dash') && title) {
        return `${type}|${provider}|${title}`;
    }

    try {
        const url = new URL(item.url);
        if (url.hostname.includes('streamtape.com')) {
            return 'streamtape|' + url.pathname.replace('/v/', '/e/').replace(/\/$/, '');
        }
        return item.url;
    } catch {
        return item.url;
    }
}

function buttonStyle(background, color) {
    return [
        'border:0',
        'border-radius:7px',
        `background:${background}`,
        `color:${color}`,
        'height:28px',
        'padding:0 10px',
        'font-size:12px',
        'font-weight:800',
        'cursor:pointer',
        'white-space:nowrap'
    ].join(';');
}

function escapeHtml(value) {
    return String(value || '').replace(/[&<>"']/g, (ch) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#039;'
    }[ch]));
}

if (canShowFloatingDownloader()) {
    ensureFloatingDownloader();
    renderFloatingDownloader();

    chrome.runtime.onMessage.addListener((message) => {
        if (message.action === 'MEDIA_DETECTED') {
            updateFloatingMedia(message.payload);
        } else if (message.action === 'MEDIA_UPDATED' || message.action === 'DOWNLOAD_STATUS_UPDATE') {
            updateFloatingMedia(message.payload);
        } else if (message.action === 'BROWSER_CAPTURE_REQUIRED') {
            const item = message.payload || {};
            item.status = 'waiting';
            item.message = 'Reproduce el video para capturar HLS';
            updateFloatingMedia(item);
            loadProtectedIframe(item.url);
        } else if (message.action === 'MEDIA_CLEARED') {
            currentMediaDetections = [];
            renderFloatingDownloader();
        }
    });

    sendRuntimeMessage({ action: 'GET_TAB_MEDIA' }, (response) => {
        if (chrome.runtime.lastError) return;
        if (response && response.detectedMedia) {
            addMediaToFloatingPanel(response.detectedMedia);
        }
    });

    const floatingObserver = new MutationObserver(() => {
        if (currentMediaDetections.length > 0 && !document.getElementById('gnz-floating-downloader')) {
            ensureFloatingDownloader();
            renderFloatingDownloader();
        }
    });
    floatingObserver.observe(document.documentElement, { childList: true, subtree: true });
}

// --- Inicialización ---
scanPageForMedia();
setInterval(scanPageForMedia, SCAN_INTERVAL);

// Escuchar cambios en los servidores de AnimeFLV
const serverList = document.querySelector('ul.test-servidor');
if (serverList) {
    const observer = new MutationObserver(() => {
        console.log("[GnzDownload] Cambio detectado en servidores, re-escaneando...");
        scanPageForMedia();
    });
    observer.observe(serverList, { childList: true, subtree: true, attributes: true });
}

window.addEventListener('gnz_manual_scan', () => {
    currentMediaDetections = [];
    scanPageForMedia();
});
