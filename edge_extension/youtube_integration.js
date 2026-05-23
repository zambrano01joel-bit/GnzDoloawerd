// GnzDownload - YouTube UI Integration
console.log("[GnzDownload] Cargando integración con YouTube...");

function sendRuntimeMessage(message, callback) {
    try {
        const result = chrome.runtime.sendMessage(message, callback);
        if (result && typeof result.catch === 'function') result.catch(() => {});
    } catch (e) {}
}

// ─── Notificación flotante ────────────────────────────────────────────────────
function showGnzNotification(text, type) {
    const prev = document.getElementById('gnz-notification');
    if (prev) prev.remove();
    const colors = { info: '#3f1d5a', success: '#1a6640', error: '#661a1a' };
    const n = document.createElement('div');
    n.id = 'gnz-notification';
    n.style.cssText = [
        'position:fixed','bottom:24px','right:24px','z-index:9999999',
        'background:' + (colors[type] || colors.info),
        'color:white','padding:12px 20px','border-radius:12px',
        'font-family:Roboto,Arial,sans-serif','font-size:14px','font-weight:500',
        'box-shadow:0 4px 16px rgba(0,0,0,0.5)',
        'transition:opacity 0.4s','opacity:1','max-width:320px',
        'line-height:1.4','pointer-events:none'
    ].join(';');
    n.innerText = text;
    document.body.appendChild(n);
    setTimeout(() => { n.style.opacity='0'; setTimeout(() => n.remove(), 400); }, 4000);
}

// Recibir respuestas del service worker (éxito/error de la descarga)
chrome.runtime.onMessage.addListener((msg) => {
    if (msg.action === 'MESSAGE' && msg.payload) {
        const { type, text } = msg.payload;
        if (type === 'success') showGnzNotification('✅ ' + text, 'success');
        else if (type === 'error')  showGnzNotification('❌ ' + text, 'error');
        else if (type === 'info')   showGnzNotification('⏳ ' + text, 'info');
    }
});

function injectDownloadButton() {
    // Evitar duplicados
    if (document.getElementById('gnz-youtube-download-btn')) return;

    // Buscar el contenedor de botones de acción de YouTube
    // Priorizamos el contenedor de metadatos principal que es el que el usuario ve
    const selectors = [
        'ytd-watch-metadata #top-level-buttons-computed', // Versión moderna de YouTube
        '#actions-inner #top-level-buttons-computed',
        'ytd-menu-renderer.ytd-video-primary-info-renderer #top-level-buttons-computed'
    ];

    let target = null;
    for (const sel of selectors) {
        const el = document.querySelector(sel);
        // Verificar que el elemento sea visible y esté en el área principal
        if (el && el.offsetParent !== null) {
            target = el;
            break;
        }
    }

    if (!target) return;

    // Crear el botón de Doloawerd
    const btnContainer = document.createElement('div');
    btnContainer.id = 'gnz-youtube-download-btn';
    btnContainer.className = 'style-scope ytd-menu-renderer';
    btnContainer.style.display = 'flex';
    btnContainer.style.alignItems = 'center';
    btnContainer.style.marginLeft = '8px';
    btnContainer.style.position = 'relative';

    const btn = document.createElement('button');
    btn.innerHTML = `
        <span style="display:flex; align-items:center; gap:8px; background:#3f1d5a; color:white; border:none; padding:8px 18px; border-radius:12px; font-family: Roboto, Arial, sans-serif; font-weight:500; font-size:14px; cursor:pointer; transition: background 0.2s; box-shadow: 0 2px 4px rgba(0,0,0,0.3);">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="white" style="margin-top: 2px;">
                <path d="M19 9h-4V3H9v6H5l7 7 7-7zM5 18v2h14v-2H5z"/>
            </svg>
            Descargar
        </span>
    `;
    btn.style.background = 'none';
    btn.style.border = 'none';
    btn.style.padding = '0';
    btn.style.cursor = 'pointer';
    btn.style.outline = 'none';
    btn.onmouseover = () => btn.querySelector('span').style.background = '#4a236a';
    btn.onmouseout = () => btn.querySelector('span').style.background = '#3f1d5a';

    // Menú desplegable (inyectado al body para evitar recortes de overflow)
    const menu = document.createElement('div');
    menu.id = 'gnz-youtube-menu';
    menu.style.display = 'none';
    menu.style.position = 'fixed'; // Usar fixed para evitar overflow:hidden
    menu.style.background = '#282828';
    menu.style.border = '1px solid #3e3e3e';
    menu.style.borderRadius = '8px';
    menu.style.boxShadow = '0 4px 12px rgba(0,0,0,0.5)';
    menu.style.zIndex = '100000'; // Muy alto para estar sobre YouTube
    menu.style.minWidth = '160px';
    menu.style.overflow = 'hidden';

    const createOption = (text, isAudio) => {
        const opt = document.createElement('div');
        opt.innerText = text;
        opt.style.padding = '12px 16px';
        opt.style.color = '#fff';
        opt.style.cursor = 'pointer';
        opt.style.fontSize = '14px';
        opt.style.fontFamily = 'Roboto, Arial, sans-serif';
        opt.style.transition = 'background 0.2s';
        opt.onmouseover = () => opt.style.background = '#3e3e3e';
        opt.onmouseout = () => opt.style.background = 'transparent';
        opt.onclick = (e) => {
            e.stopPropagation();
            menu.style.display = 'none';
            sendDownloadRequest(isAudio);
        };
        return opt;
    };

    menu.appendChild(createOption('🎬 Video (MP4)', false));
    menu.appendChild(createOption('🎵 Audio (MP3)', true));

    // Función para alternar el menú
    const toggleMenu = (e) => {
        console.log("[GnzDownload] Click en botón descargar detectado.");
        e.preventDefault();
        e.stopPropagation();
        
        const isShowing = menu.style.display === 'block';
        
        // Cerrar otros menús de Gnz
        document.querySelectorAll('#gnz-youtube-menu').forEach(m => {
            if (m !== menu) m.style.display = 'none';
        });
        
        if (isShowing) {
            menu.style.display = 'none';
        } else {
            const rect = btn.getBoundingClientRect();
            // Para position: fixed, usar coordenadas relativas al viewport (getBoundingClientRect)
            menu.style.top = (rect.bottom + 8) + 'px';
            menu.style.left = rect.left + 'px';
            menu.style.display = 'block';
            console.log("[GnzDownload] Mostrando menú en:", menu.style.top, menu.style.left);
        }
    };

    // Usar addEventListener en lugar de .onclick para mayor fiabilidad
    btn.addEventListener('click', toggleMenu, true); // Captura el evento

    // Cerrar al hacer clic fuera
    window.addEventListener('click', (e) => {
        if (!btn.contains(e.target) && !menu.contains(e.target)) {
            menu.style.display = 'none';
        }
    }, true);

    btnContainer.appendChild(btn);
    document.body.appendChild(menu); 
    target.appendChild(btnContainer);
    console.log("[GnzDownload] Botón inyectado con éxito.");
}

function sendDownloadRequest(audioOnly) {
    const videoId = new URLSearchParams(window.location.search).get('v');
    if (!videoId) return;

    const url = `https://www.youtube.com/watch?v=${videoId}`;
    
    const titleElement = document.querySelector('ytd-watch-metadata h1 yt-formatted-string') || 
                         document.querySelector('ytd-video-primary-info-renderer h1 yt-formatted-string') ||
                         document.querySelector('h1.ytd-watch-metadata');
    
    let title = titleElement ? titleElement.innerText : document.title;
    title = title.replace(' - YouTube', '').trim();

    const formato = audioOnly ? '🎵 MP3' : '🎬 MP4';
    console.log(`[GnzDownload] Solicitando descarga: ${title} (Audio: ${audioOnly})`);
    showGnzNotification(`⏳ Enviando descarga ${formato}...`, 'info');
    
    sendRuntimeMessage({
        action: "DOWNLOAD_ITEM",
        payload: {
            url: url,
            title: title,
            audioOnly: audioOnly,
            type: "direct"
        }
    }, (response) => {
        // chrome.runtime.lastError aquí es normal en MV3 cuando el SW no llama sendResponse
        if (chrome.runtime.lastError) {
            console.log('[GnzDownload] Nota SW (normal MV3):', chrome.runtime.lastError.message);
        }
    });
}

// Observador para cambios en la página (YouTube es una SPA)
const observer = new MutationObserver(() => {
    if (window.location.href.includes('watch?v=')) {
        injectDownloadButton();
    }
});

observer.observe(document.body, { childList: true, subtree: true });

// Carga inicial
if (window.location.href.includes('watch?v=')) {
    injectDownloadButton();
}
