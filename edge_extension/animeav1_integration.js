// GnzDownload - AnimeAV1 Integration v14
// Activa el botón "Descargar" nativo del sitio con un menú de servidores reales
// El sitio es SvelteKit SSR: los datos {server:"X",url:"Y"} están en el HTML inicial
console.log("[GnzDownload] Cargando integración con AnimeAV1...");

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
        'font-family:system-ui,sans-serif', 'font-size:14px', 'font-weight:500',
        'box-shadow:0 4px 16px rgba(0,0,0,0.5)',
        'transition:opacity 0.4s', 'opacity:1', 'max-width:340px',
        'line-height:1.4', 'pointer-events:none'
    ].join(';');
    n.innerText = text;
    document.body.appendChild(n);
    setTimeout(() => { n.style.opacity = '0'; setTimeout(() => n.remove(), 400); }, 5000);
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

// ─── Extraer servidores del HTML de SvelteKit ─────────────────────────────────

function extractServers() {
    const html = document.documentElement.innerHTML;
    // Formato SvelteKit: {server:"NOMBRE",url:"https://..."}
    const re = /\{server:"([^"]+)",url:"([^"]+)"\}/g;
    const servers = [];
    const seen = new Set();
    let m;
    while ((m = re.exec(html)) !== null) {
        const server = m[1];
        const url    = m[2];
        // Deduplicar — algunos aparecen dos veces (embed + file)
        const key = server + '|' + url;
        if (!seen.has(key) && url.startsWith('http')) {
            seen.add(key);
            servers.push({ server, url });
        }
    }
    return servers;
}

// ─── Determinar tipo de descarga por proveedor ────────────────────────────────

function getDownloadType(url) {
    const u = url.toLowerCase();
    if (u.includes('mega.nz'))        return 'iframe_video'; // phantom.py lo maneja
    if (u.includes('mp4upload.com'))  return 'iframe_video';
    if (u.includes('streamtape.com')) return 'iframe_video';
    if (u.includes('zilla-networks')) return 'iframe_video'; // HLS player
    if (u.includes('uns.bio'))        return 'iframe_video';
    if (u.includes('1fichier.com'))   return 'direct';
    if (u.includes('.m3u8'))          return 'hls';
    if (u.includes('.mp4'))           return 'direct';
    return 'iframe_video';
}

// ─── Enviar solicitud de descarga al service worker ───────────────────────────

function sendDownload(server, url) {
    const title = document.title.replace(' - AnimeAV1', '').trim();
    if (url && url.toLowerCase().includes('streamtape.com/v/')) {
        url = url.replace('/v/', '/e/');
    }
    const type  = getDownloadType(url);

    // Servidores que el backend soporta nativamente (yt-dlp o extractor.py)
    if (server === 'Mega' || server === 'MP4Upload' || server === '1Fichier' || server === 'StreamTape' || server === 'Stape') {
        console.log(`[GnzDownload AnimeAV1] Backend support -> ${server} | ${url}`);
        showGnzNotification(`⏳ Enviando [${server}] al gestor...`, 'info');

        sendRuntimeMessage({
            action: 'DOWNLOAD_ITEM',
            payload: {
                url:           url,
                title:         title + ' [' + server + ']',
                audioOnly:     false,
                type:          type,
                referer:       window.location.href,
                sourcePageUrl: window.location.href
            }
        });
    } else {
        // Servidores protegidos por interacción (HLS, Zilla, UPNShare, etc.)
        // Utilizamos auto-captura en el frontend:
        console.log(`[GnzDownload AnimeAV1] Frontend auto-capture -> ${server} | ${url}`);
        showGnzNotification(`⏳ Preparando [${server}]. Por favor, REPRODUCE el video...`, 'info');
        
        const iframe = document.querySelector('iframe');
        if (iframe) {
            // Habilitar auto-captura para la próxima petición de red detectada
            sendRuntimeMessage({ action: 'ENABLE_AUTO_CAPTURE' });
            
            // Cambiar iframe para que cargue el servidor
            iframe.src = url;
            
            // Hacer scroll hacia el video para que el usuario le dé play
            iframe.scrollIntoView({ behavior: 'smooth', block: 'center' });
        } else {
            showGnzNotification('❌ No se encontró el reproductor en la página', 'error');
        }
    }
}

// ─── Crear menú de servidores ─────────────────────────────────────────────────

function buildMenu(servers) {
    const existing = document.getElementById('gnz-animeav1-menu');
    if (existing) existing.remove();

    const menu = document.createElement('div');
    menu.id = 'gnz-animeav1-menu';
    menu.style.cssText = [
        'display:none', 'position:fixed',
        'background:#1a1a2e', 'border:1px solid #444',
        'border-radius:12px', 'box-shadow:0 8px 24px rgba(0,0,0,0.7)',
        'z-index:10000000', 'min-width:220px', 'overflow:hidden', 'padding:6px 0'
    ].join(';');

    // Cabecera
    const header = document.createElement('div');
    header.style.cssText = 'padding:8px 14px;font-size:11px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:1px;font-family:system-ui,sans-serif;';
    header.innerText = '⬇ Doloawerd — Elegir servidor';
    menu.appendChild(header);

    const sep = document.createElement('div');
    sep.style.cssText = 'height:1px;background:#333;margin:0 14px 4px;';
    menu.appendChild(sep);

    if (servers.length === 0) {
        const empty = document.createElement('div');
        empty.style.cssText = 'padding:10px 14px;color:#aaa;font-size:13px;font-family:system-ui,sans-serif;';
        empty.innerText = 'No se detectaron servidores';
        menu.appendChild(empty);
    } else {
        // Iconos por proveedor
        const icons = {
            'HLS': '📡', 'Mega': '☁️', 'UPNShare': '🔗',
            'MP4Upload': '📦', '1Fichier': '📁', 'StreamWish': '✨',
            'StreamTape': '📼', 'VOE': '🎬', 'Dood': '🎥'
        };

        servers.forEach(({ server, url }) => {
            const opt = document.createElement('div');
            const icon = icons[server] || '🌐';
            opt.style.cssText = [
                'padding:9px 14px', 'color:#eee', 'cursor:pointer',
                'font-size:13px', 'font-family:system-ui,sans-serif',
                'transition:background 0.15s', 'display:flex',
                'align-items:center', 'gap:8px'
            ].join(';');
            opt.innerHTML = `<span>${icon}</span><span style="flex:1">${server}</span><span style="font-size:10px;color:#666;">${new URL(url).hostname.replace('www.','')}</span>`;
            opt.onmouseover = () => opt.style.background = '#2a2a4e';
            opt.onmouseout  = () => opt.style.background = 'transparent';
            opt.onclick = (e) => {
                e.stopPropagation();
                menu.style.display = 'none';
                sendDownload(server, url);
            };
            menu.appendChild(opt);
        });
    }

    document.body.appendChild(menu);
    return menu;
}

// ─── Inyectar comportamiento en el botón nativo ───────────────────────────────

function injectDownloadBehavior() {
    // Evitar doble inyección
    if (document.querySelector('[data-gnz-animeav1]')) return;

    // El sitio tiene: <button aria-label="Descargar">
    const nativeBtn = document.querySelector('button[aria-label="Descargar"]');
    if (!nativeBtn) return;

    nativeBtn.setAttribute('data-gnz-animeav1', '1');

    // Extraer servidores del HTML
    const servers = extractServers();
    console.log(`[GnzDownload AnimeAV1] ${servers.length} servidores detectados:`, servers.map(s => s.server));

    const menu = buildMenu(servers);

    // Inyectar nuestro handler en el botón nativo
    nativeBtn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();

        // Re-extraer por si el DOM cambió (cambio de servidor)
        const freshServers = extractServers();
        const freshMenu = buildMenu(freshServers);

        const isShowing = freshMenu.style.display === 'block';
        document.querySelectorAll('#gnz-animeav1-menu').forEach(m => m.style.display = 'none');

        if (!isShowing) {
            const rect = nativeBtn.getBoundingClientRect();
            freshMenu.style.top  = (rect.top - freshMenu.offsetHeight - 8) + 'px';
            freshMenu.style.left = (rect.left - 150) + 'px';
            freshMenu.style.display = 'block';

            // Ajustar si se sale de la pantalla
            requestAnimationFrame(() => {
                const mRect = freshMenu.getBoundingClientRect();
                if (mRect.top < 0) {
                    freshMenu.style.top = (rect.bottom + 8) + 'px';
                }
                if (mRect.left < 8) {
                    freshMenu.style.left = '8px';
                }
                if (mRect.right > window.innerWidth - 8) {
                    freshMenu.style.left = (window.innerWidth - mRect.width - 8) + 'px';
                }
            });
        }
    }, true);

    // Cerrar al hacer clic fuera
    document.addEventListener('click', (e) => {
        const m = document.getElementById('gnz-animeav1-menu');
        if (m && !nativeBtn.contains(e.target) && !m.contains(e.target)) {
            m.style.display = 'none';
        }
    }, { capture: true, passive: true });

    console.log('[GnzDownload AnimeAV1] ✅ Botón Descargar activado con', servers.length, 'servidores');
    showGnzNotification(`✅ ${servers.length} servidor(es) detectados`, 'success');
}

// ─── MutationObserver — SvelteKit hidrata el DOM después ─────────────────────

let _debounce = null;
const observer = new MutationObserver(() => {
    clearTimeout(_debounce);
    _debounce = setTimeout(injectDownloadBehavior, 600);
});

observer.observe(document.body, { childList: true, subtree: true });

// Intento inicial (puede que el DOM ya esté listo)
setTimeout(injectDownloadBehavior, 1000);
