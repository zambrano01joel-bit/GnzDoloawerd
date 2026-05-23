// GnzDownload - X (Twitter) Integration v14
// Inyecta botón de descarga en tweets que contienen video
console.log("[GnzDownload] Cargando integración con X/Twitter...");

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

// ─── Notificación flotante ─────────────────────────────────────────────────────

function showGnzNotification(text, type) {
    const prev = document.getElementById('gnz-notification');
    if (prev) prev.remove();
    const colors = { info: '#3f1d5a', success: '#1a6640', error: '#661a1a' };
    const n = document.createElement('div');
    n.id = 'gnz-notification';
    n.style.cssText = [
        'position:fixed', 'bottom:24px', 'right:24px', 'z-index:9999999',
        'background:' + (colors[type] || colors.info),
        'color:white', 'padding:12px 20px', 'border-radius:12px',
        'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif',
        'font-size:14px', 'font-weight:500',
        'box-shadow:0 4px 16px rgba(0,0,0,0.5)',
        'transition:opacity 0.4s', 'opacity:1', 'max-width:320px',
        'line-height:1.4', 'pointer-events:none'
    ].join(';');
    n.innerText = text;
    document.body.appendChild(n);
    setTimeout(() => { n.style.opacity = '0'; setTimeout(() => n.remove(), 400); }, 4000);
}

// Escuchar respuestas del service worker
chrome.runtime.onMessage.addListener((msg) => {
    if (msg.action === 'MESSAGE' && msg.payload) {
        const { type, text } = msg.payload;
        if (type === 'success') showGnzNotification('✅ ' + text, 'success');
        else if (type === 'error')  showGnzNotification('❌ ' + text, 'error');
        else if (type === 'info')   showGnzNotification('⏳ ' + text, 'info');
    }
});

// ─── Extraer URL del tweet desde el artículo ──────────────────────────────────

function getTweetUrl(article) {
    // El permalink del tweet está en el link que envuelve el timestamp <time>
    const timeLink = article.querySelector('a[href*="/status/"]');
    if (!timeLink) return null;
    const href = timeLink.getAttribute('href');
    // href puede ser relativo: /username/status/12345
    if (href.startsWith('http')) return href;
    return 'https://x.com' + href;
}

// ─── Extraer texto del tweet como título ──────────────────────────────────────

function getTweetTitle(article) {
    const textEl = article.querySelector('[data-testid="tweetText"]');
    if (textEl && textEl.innerText.trim()) {
        return textEl.innerText.trim().substring(0, 100);
    }
    return 'X_Video_' + Date.now();
}

// ─── Verificar si el tweet tiene video ───────────────────────────────────────

function tweetHasVideo(article) {
    return !!(
        article.querySelector('[data-testid="videoComponent"]') ||
        article.querySelector('[data-testid="videoPlayer"]') ||
        article.querySelector('video') ||
        article.querySelector('[data-testid="card.layoutLarge.media"]') ||
        article.querySelector('[data-testid="card.layoutSmall.media"]')
    );
}

// ─── Crear el menú desplegable ────────────────────────────────────────────────

function createDownloadMenu(tweetUrl, tweetTitle) {
    const menu = document.createElement('div');
    menu.className = 'gnz-x-menu';
    menu.style.cssText = [
        'display:none', 'position:fixed', 'background:#1e1e2e',
        'border:1px solid #333', 'border-radius:12px',
        'box-shadow:0 8px 24px rgba(0,0,0,0.6)',
        'z-index:10000000', 'min-width:170px', 'overflow:hidden',
        'padding:4px 0'
    ].join(';');

    const makeOption = (emoji, label, audioOnly) => {
        const opt = document.createElement('div');
        opt.style.cssText = [
            'padding:10px 16px', 'color:#fff', 'cursor:pointer',
            'font-size:13px', 'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif',
            'transition:background 0.15s', 'display:flex', 'align-items:center', 'gap:8px'
        ].join(';');
        opt.innerHTML = `<span>${emoji}</span><span>${label}</span>`;
        opt.onmouseover = () => opt.style.background = '#2a2a3e';
        opt.onmouseout  = () => opt.style.background = 'transparent';
        opt.onclick = (e) => {
            e.stopPropagation();
            e.preventDefault();
            menu.style.display = 'none';
            sendXDownload(tweetUrl, tweetTitle, audioOnly);
        };
        return opt;
    };

    menu.appendChild(makeOption('🎬', 'Video (MP4)', false));
    menu.appendChild(makeOption('🎵', 'Solo Audio (MP3)', true));
    return menu;
}

// ─── Enviar solicitud de descarga ─────────────────────────────────────────────

function sendXDownload(url, title, audioOnly) {
    const formato = audioOnly ? '🎵 MP3' : '🎬 MP4';
    console.log(`[GnzDownload X] Solicitando: ${title} | ${formato} | ${url}`);
    showGnzNotification(`⏳ Enviando descarga ${formato}...`, 'info');

    sendRuntimeMessage({
        action: 'DOWNLOAD_ITEM',
        payload: {
            url: url,
            title: title,
            audioOnly: audioOnly,
            type: 'direct'
        }
    }, (response) => {
        if (chrome.runtime.lastError) {
            // Normal en MV3 cuando SW no responde sincrónicamente
            console.log('[GnzDownload X] SW nota (MV3):', chrome.runtime.lastError.message);
        }
    });
}

// ─── Inyectar botón en un tweet ───────────────────────────────────────────────

function injectButtonInTweet(article) {
    // Evitar duplicados
    if (article.querySelector('.gnz-x-btn')) return;

    // Solo tweets con video
    if (!tweetHasVideo(article)) return;

    const tweetUrl = getTweetUrl(article);
    if (!tweetUrl) return;
    const tweetTitle = getTweetTitle(article);

    // La barra de acciones: div[role="group"] dentro del artículo
    const actionBar = article.querySelector('div[role="group"]');
    if (!actionBar) return;

    // Crear el botón
    const wrapper = document.createElement('div');
    wrapper.className = 'gnz-x-btn';
    wrapper.style.cssText = 'display:inline-flex;align-items:center;position:relative;';

    const btn = document.createElement('button');
    btn.setAttribute('aria-label', 'Descargar video');
    btn.style.cssText = [
        'background:none', 'border:none', 'cursor:pointer', 'padding:0',
        'display:flex', 'align-items:center', 'justify-content:center',
        'border-radius:9999px', 'transition:background 0.2s',
        'width:34px', 'height:34px', 'outline:none'
    ].join(';');

    // Ícono de descarga estilo X
    btn.innerHTML = `
        <span style="
            display:flex;align-items:center;justify-content:center;
            gap:4px;color:#71767b;font-size:13px;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
            border-radius:9999px;padding:6px 10px;
            transition:color 0.2s, background 0.2s;
        ">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
                <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
            </svg>
        </span>
    `;

    const spanEl = btn.querySelector('span');
    btn.onmouseover = () => {
        spanEl.style.color = '#1d9bf0';
        spanEl.style.background = 'rgba(29,155,240,0.1)';
    };
    btn.onmouseout = () => {
        spanEl.style.color = '#71767b';
        spanEl.style.background = 'transparent';
    };

    // Crear menú y añadir al body
    const menu = createDownloadMenu(tweetUrl, tweetTitle);
    document.body.appendChild(menu);

    // Toggle del menú
    btn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        const isShowing = menu.style.display === 'block';
        // Cerrar todos los demás menús de Gnz
        document.querySelectorAll('.gnz-x-menu').forEach(m => m.style.display = 'none');
        if (!isShowing) {
            const rect = btn.getBoundingClientRect();
            menu.style.top  = (rect.bottom + 6) + 'px';
            menu.style.left = Math.min(rect.left, window.innerWidth - 185) + 'px';
            menu.style.display = 'block';
        }
    }, true);

    // Cerrar al hacer clic fuera
    document.addEventListener('click', (e) => {
        if (!btn.contains(e.target) && !menu.contains(e.target)) {
            menu.style.display = 'none';
        }
    }, { capture: true, passive: true });

    wrapper.appendChild(btn);
    actionBar.appendChild(wrapper);
    console.log('[GnzDownload X] Botón inyectado:', tweetUrl.substring(0, 60));
}

// ─── Escanear todos los tweets visibles ──────────────────────────────────────

function injectInAllTweets() {
    document.querySelectorAll('article[data-testid="tweet"]').forEach(article => {
        injectButtonInTweet(article);
    });
}

// ─── MutationObserver con debounce ────────────────────────────────────────────

let _debounceTimer = null;
const observer = new MutationObserver(() => {
    clearTimeout(_debounceTimer);
    _debounceTimer = setTimeout(injectInAllTweets, 400);
});

observer.observe(document.body, { childList: true, subtree: true });

// Carga inicial
injectInAllTweets();
