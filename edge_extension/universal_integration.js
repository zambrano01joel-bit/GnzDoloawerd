// GnzDownload - Universal Video UI Integration v14
console.log("[GnzDownload] Cargando integración universal de video...");

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

const SITE_CONFIGS = {
    "youtube.com": {
        getContainers: () => {
            // Selector confirmado por diagnóstico en vivo (Mayo 2025)
            const byId = Array.from(document.querySelectorAll('#top-level-buttons-computed'))
                .filter(el => el.offsetParent !== null && el.children.length >= 1);
            if (byId.length > 0) return byId;

            // Fallback: navegar desde el botón de Like
            const likeBtn = document.querySelector('button[aria-label*="gusta"], button[aria-label*="like" i]');
            if (likeBtn) {
                let el = likeBtn.parentElement;
                for (let i = 0; i < 8 && el; i++) {
                    if (el.id === 'top-level-buttons-computed') return [el];
                    el = el.parentElement;
                }
            }
            return [];
        },
        extraClasses: 'style-scope ytd-menu-renderer',
        buttonStyle: { margin: '0 8px', padding: '8px 16px', borderRadius: '18px', fontSize: '14px' },
        getTitle: () => {
            const el = document.querySelector('ytd-watch-metadata h1 yt-formatted-string') ||
                       document.querySelector('ytd-video-primary-info-renderer h1 yt-formatted-string') ||
                       document.querySelector('h1.ytd-watch-metadata');
            return (el ? el.innerText : document.title).replace(' - YouTube', '').trim();
        }
    },
    "vimeo.com": {
        getContainers: () => Array.from(document.querySelectorAll(
            '.vp-controls-wrapper, .vp-controls, .video_info-header'
        )).filter(el => el.offsetParent !== null),
        buttonStyle: { margin: '10px', padding: '8px 14px', borderRadius: '8px', fontSize: '13px' },
        getTitle: () => document.querySelector('.clip_info-subline_title, h1[class*="title"]')?.innerText || document.title
    },
    "tiktok.com": {
        getContainers: () => {
            const containers = new Set();
            document.querySelectorAll('[data-e2e="like-icon"], [data-e2e="comment-icon"]').forEach(icon => {
                let el = icon.parentElement;
                for (let i = 0; i < 5 && el; i++) {
                    if (el.children.length >= 2 && el.offsetParent !== null) { containers.add(el); break; }
                    el = el.parentElement;
                }
            });
            return Array.from(containers);
        },
        isCircular: true,
        buttonStyle: { width: '48px', height: '48px', padding: '0', margin: '8px 0', borderRadius: '50%', fontSize: '12px' },
        getTitle: () => document.querySelector('[data-e2e="browse-video-desc"], .video-meta-caption')?.innerText || document.title
    },
    "twitter.com": {
        getContainers: () => {
            const containers = new Set();
            document.querySelectorAll('article[data-testid="tweet"]').forEach(article => {
                const bar = article.querySelector('div[role="group"]');
                if (bar && bar.offsetParent !== null) containers.add(bar);
            });
            return Array.from(containers);
        },
        buttonStyle: { margin: '0 4px', padding: '4px 8px', borderRadius: '9999px', fontSize: '13px' },
        getTitle: () => `Twitter_Video_${new Date().getTime()}`
    },
    "x.com": { alias: "twitter.com" },
    "instagram.com": {
        getContainers: () => {
            const shares = document.querySelectorAll('svg[aria-label="Compartir"], svg[aria-label="Direct"]');
            const containers = new Set();
            shares.forEach(s => {
                const btn = s.closest('div[role="button"]');
                if (btn && btn.offsetParent !== null && btn.parentElement) containers.add(btn.parentElement);
            });
            document.querySelectorAll('section[role="presentation"]').forEach(s => {
                if (s.offsetParent !== null) containers.add(s);
            });
            return Array.from(containers);
        },
        buttonStyle: { margin: '0 8px', padding: '8px', borderRadius: '50%', fontSize: '13px', width: '44px', height: '44px' },
        isCircular: true,
        getTitle: () => document.querySelector('h1, meta[property="og:title"]')?.getAttribute('content') || document.title
    }
};

// ─── Notificación flotante ─────────────────────────────────────────────────────

function showGnzNotification(text, type) {
    const prev = document.getElementById('gnz-notification');
    if (prev) prev.remove();

    const colors = { info: '#3f1d5a', success: '#1a6640', error: '#661a1a' };
    const n = document.createElement('div');
    n.id = 'gnz-notification';
    n.style.cssText = [
        'position:fixed', 'bottom:24px', 'right:24px', 'z-index:9999999',
        `background:${colors[type] || colors.info}`,
        'color:white', 'padding:12px 20px', 'border-radius:12px',
        'font-family:Roboto,Arial,sans-serif', 'font-size:14px', 'font-weight:500',
        'box-shadow:0 4px 16px rgba(0,0,0,0.5)',
        'transition:opacity 0.4s', 'opacity:1',
        'max-width:320px', 'line-height:1.4', 'pointer-events:none'
    ].join(';');
    n.innerText = text;
    document.body.appendChild(n);
    setTimeout(() => { n.style.opacity = '0'; setTimeout(() => n.remove(), 400); }, 4000);
}

// Escuchar mensajes del service worker
chrome.runtime.onMessage.addListener((msg) => {
    if (msg.action === 'MESSAGE' && msg.payload) {
        const { type, text } = msg.payload;
        if (type === 'success') showGnzNotification('✅ ' + text, 'success');
        else if (type === 'error')   showGnzNotification('❌ ' + text, 'error');
        else if (type === 'info')    showGnzNotification('⏳ ' + text, 'info');
    }
});

// ─── Solicitud de descarga ────────────────────────────────────────────────────

function sendDownloadRequest(audioOnly, config) {
    const url   = window.location.href;
    const title = config.getTitle ? config.getTitle() : document.title;

    showGnzNotification('⏳ Enviando solicitud de descarga...', 'info');

    sendRuntimeMessage({
        action: "DOWNLOAD_ITEM",
        payload: { url, title, audioOnly, type: "direct" }
    }, (response) => {
        if (chrome.runtime.lastError) {
            showGnzNotification('❌ Error: ' + chrome.runtime.lastError.message, 'error');
            return;
        }
        console.log('[GnzDownload] Solicitud enviada. Respuesta:', response);
    });
}

// ─── Obtener config activa ────────────────────────────────────────────────────

function getActiveConfig() {
    const host = window.location.hostname;
    for (const key in SITE_CONFIGS) {
        if (host.includes(key)) {
            const config = SITE_CONFIGS[key];
            if (config.alias) return SITE_CONFIGS[config.alias];
            return config;
        }
    }
    return null;
}

// ─── Inyección del botón ──────────────────────────────────────────────────────

function injectDownloadButton() {
    const config = getActiveConfig();
    if (!config) return;

    if (!window._gnz_logged) {
        console.log("[GnzDownload] Aplicando configuración para:", window.location.hostname);
        window._gnz_logged = true;
    }

    const targets = config.getContainers();

    targets.forEach(target => {
        // Evitar duplicados
        if (!target || target.querySelector('.gnz-injected')) return;

        // Contenedor del botón
        const btnContainer = document.createElement('div');
        btnContainer.className = 'gnz-injected' + (config.extraClasses ? ' ' + config.extraClasses : '');
        btnContainer.style.cssText = 'display:inline-flex;align-items:center;position:relative;';

        // Botón principal
        const btn = document.createElement('button');
        const style = config.buttonStyle || {};
        const isCircular = config.isCircular || false;

        btn.innerHTML = `
            <span style="
                display:flex; align-items:center; justify-content:center; gap:6px;
                background:#3f1d5a; color:white; border:none;
                border-radius:${style.borderRadius || '18px'};
                font-family:Roboto,Arial,sans-serif; font-weight:500;
                font-size:${style.fontSize || '14px'}; cursor:pointer;
                transition:background 0.2s;
                box-shadow:0 2px 4px rgba(0,0,0,0.3);
                width:${style.width || 'auto'}; height:${style.height || 'auto'};
                padding:${style.padding || '8px 16px'};
                margin:${style.margin || '0 8px'};
            ">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="white">
                    <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
                </svg>
                ${isCircular ? '' : 'Descargar'}
            </span>
        `;
        btn.style.cssText = 'background:none;border:none;padding:0;cursor:pointer;outline:none;';
        btn.onmouseover = () => { const s = btn.querySelector('span'); if (s) s.style.background = '#4a236a'; };
        btn.onmouseout  = () => { const s = btn.querySelector('span'); if (s) s.style.background = '#3f1d5a'; };

        // Menú desplegable
        const menu = document.createElement('div');
        menu.className = 'gnz-universal-menu';
        menu.style.cssText = [
            'display:none', 'position:fixed', 'background:#282828',
            'border:1px solid #3e3e3e', 'border-radius:8px',
            'box-shadow:0 4px 12px rgba(0,0,0,0.5)',
            'z-index:10000000', 'min-width:150px', 'overflow:hidden'
        ].join(';');

        const makeOption = (text, isAudio) => {
            const opt = document.createElement('div');
            opt.innerText = text;
            opt.style.cssText = 'padding:10px 14px;color:#fff;cursor:pointer;font-size:13px;font-family:Roboto,Arial,sans-serif;transition:background 0.2s;';
            opt.onmouseover = () => opt.style.background = '#3e3e3e';
            opt.onmouseout  = () => opt.style.background = 'transparent';
            opt.onclick = (e) => {
                e.stopPropagation();
                menu.style.display = 'none';
                sendDownloadRequest(isAudio, config);
            };
            return opt;
        };

        menu.appendChild(makeOption('🎬 Video (MP4)', false));
        menu.appendChild(makeOption('🎵 Audio (MP3)', true));

        // Toggle del menú al hacer clic en el botón
        btn.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            const isShowing = menu.style.display === 'block';
            // Cerrar todos los demás menús
            document.querySelectorAll('.gnz-universal-menu').forEach(m => m.style.display = 'none');
            if (!isShowing) {
                const rect = btn.getBoundingClientRect();
                menu.style.top  = (rect.bottom + 8) + 'px';
                menu.style.left = rect.left + 'px';
                menu.style.display = 'block';
            }
        }, true);

        // Cerrar al hacer clic fuera
        document.addEventListener('click', (e) => {
            if (!btn.contains(e.target) && !menu.contains(e.target)) {
                menu.style.display = 'none';
            }
        }, { capture: true, passive: true });

        // Insertar en el DOM
        if (config.insertAfterSelector) {
            const anchor = target.querySelector(config.insertAfterSelector);
            if (anchor && anchor.parentNode === target) {
                anchor.parentNode.insertBefore(btnContainer, anchor.nextSibling);
            } else {
                target.appendChild(btnContainer);
            }
        } else if (config.insertAtStart && target.firstChild) {
            target.insertBefore(btnContainer, target.firstChild);
        } else {
            target.appendChild(btnContainer);
        }

        btnContainer.appendChild(btn);
        document.body.appendChild(menu);
        console.log("[GnzDownload] Botón inyectado en:", target.tagName, target.id || target.className.substring(0, 40));
    });
}

// ─── Observador para SPAs ──────────────────────────────────────────────────────

let _debounce = null;
const observer = new MutationObserver(() => {
    clearTimeout(_debounce);
    _debounce = setTimeout(injectDownloadButton, 300);
});

observer.observe(document.body, { childList: true, subtree: true });
injectDownloadButton();
