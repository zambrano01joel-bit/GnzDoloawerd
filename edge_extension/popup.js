// Doloawerd Popup Logic v12.10

document.addEventListener('DOMContentLoaded', () => {
    const statusDot    = document.getElementById('status-indicator');
    const statusBanner = document.getElementById('connection-status');
    const statusText   = document.getElementById('status-text');
    const mediaList    = document.getElementById('detected-media-list');
    const scanBtn      = document.getElementById('scan-page-btn');
    const batchBtn     = document.getElementById('batch-download-btn');
    const openManagerBtn = document.getElementById('open-manager-btn');
    const addUrlBtn    = document.getElementById('add-current-url-btn');

    // Lista local de detecciones — PERSISTE entre actualizaciones de estado del servidor
    let detections = [];
    let isOnline    = false;

    function sendRuntimeMessage(message, callback) {
        try {
            const result = chrome.runtime.sendMessage(message, callback);
            if (result && typeof result.catch === 'function') result.catch(() => {});
        } catch (e) {}
    }

    // ─── Toast de notificación ─────────────────────────────────────────────────
    function showToast(text, type = 'info') {
        // Crear o reutilizar el contenedor de toasts
        let toastContainer = document.getElementById('gnz-toasts');
        if (!toastContainer) {
            toastContainer = document.createElement('div');
            toastContainer.id = 'gnz-toasts';
            toastContainer.style.cssText = `
                position: fixed; bottom: 12px; left: 50%; transform: translateX(-50%);
                display: flex; flex-direction: column; gap: 6px;
                z-index: 9999; pointer-events: none; width: 90%;
            `;
            document.body.appendChild(toastContainer);
        }

        const colors = { success: '#10b981', error: '#ef4444', info: '#6366f1', warning: '#f59e0b' };
        const icons  = { success: '✅', error: '❌', info: 'ℹ️', warning: '⚠️' };

        const toast = document.createElement('div');
        toast.style.cssText = `
            background: ${colors[type] || colors.info}; color: #fff;
            padding: 8px 14px; border-radius: 8px; font-size: 12px;
            box-shadow: 0 4px 12px rgba(0,0,0,0.3);
            opacity: 0; transition: opacity 0.25s; pointer-events: auto;
            display: flex; align-items: center; gap: 8px;
        `;
        toast.innerHTML = `<span>${icons[type] || '•'}</span><span>${text}</span>`;
        toastContainer.appendChild(toast);

        // Fade-in
        requestAnimationFrame(() => { toast.style.opacity = '1'; });

        // Auto-dismiss
        setTimeout(() => {
            toast.style.opacity = '0';
            setTimeout(() => toast.remove(), 300);
        }, 4000);
    }

    // ─── Actualizar solo el banner de conexión (SIN tocar detecciones) ─────────
    function updateConnectionUI(online) {
        isOnline = online;
        if (online) {
            statusDot.className    = 'status-dot online';
            statusBanner.className = 'status-banner online';
            statusText.textContent = 'Gestor Conectado y Operativo';
        } else {
            statusDot.className    = 'status-dot offline';
            statusBanner.className = 'status-banner offline';
            statusText.textContent = 'Desconectado del Gestor — Abre GnzDownload Manager';
        }
    }

    // ─── Cargar estado inicial (llama UNA vez al abrir el popup) ──────────────
    function loadInitialState() {
        sendRuntimeMessage({ action: "GET_INITIAL_STATE" }, (response) => {
            if (chrome.runtime.lastError) {
                console.warn('[Popup] Error GET_INITIAL_STATE:', chrome.runtime.lastError.message);
                return;
            }
            if (response && response.initialState) {
                const state = response.initialState;
                updateConnectionUI(state.online);
                // Sólo inicializar la lista si está vacía localmente
                if (detections.length === 0 && state.detectedMedia && state.detectedMedia.length > 0) {
                    detections = state.detectedMedia;
                }
                renderMediaList(detections);
                batchBtn.disabled = detections.length === 0;
            }
        });

        // También comprobar la sección de documentos
        chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
            if (!tabs[0]) return;
            initDocumentSection(tabs[0]);
        });
    }

    // ─── Renderizado de la lista de media ──────────────────────────────────────
    function renderMediaList(items) {
        if (!items || items.length === 0) {
            mediaList.innerHTML = `
                <li class="empty-state">
                    <div class="empty-icon">🎬</div>
                    <p>Aún no se ha detectado media.</p>
                    <small>Inicia un video o haz clic en <strong>Escanear</strong>.</small>
                </li>`;
            return;
        }

        mediaList.innerHTML = '';
        items.forEach((item, index) => {
            const li = document.createElement('li');
            const isDownloading = ['downloading', 'pending', 'Descargando'].includes(item.status);
            const isCompleted   = ['Completada', 'completed'].includes(item.status);
            const isError       = ['error', 'Error'].includes(item.status);

            li.className = `media-item${isDownloading ? ' downloading' : ''}${isCompleted ? ' completed' : ''}${isError ? ' error-item' : ''}`;
            li.id = `media-item-${item.downloadId || index}`;

            const title    = item.filename || item.title || `Media ${index + 1}`;
            const type     = item.type || 'video';
            const progress = item.progress || 0;
            const provider = item.provider || (item.url ? (() => { try { return new URL(item.url).hostname.replace('www.', ''); } catch { return 'link'; } })() : 'link');

            let btnLabel = 'Descargar';
            if (isDownloading) btnLabel = 'Procesando…';
            if (isCompleted)   btnLabel = '✓ Listo';
            if (isError)       btnLabel = '↺ Reintentar';

            let statusMsg = item.message || 'Detectado';
            if (isError) statusMsg = `⚠ ${item.message || 'Error al descargar'}`;

            const sizeText = item.size ? formatSize(item.size) : '';
            const qualityText = item.quality || '';

            li.innerHTML = `
                <div class="media-main-row">
                    <div class="media-info">
                        <div class="media-title" title="${title}">${title}</div>
                        <div class="media-meta">
                            <span class="type-tag">${type}</span>
                            <span class="provider-tag">${provider}</span>
                            ${qualityText ? `<span class="quality-tag">${qualityText}</span>` : ''}
                            ${sizeText ? `<span class="size-text">${sizeText}</span>` : ''}
                        </div>
                    </div>
                    <button class="btn-primary btn-sm" data-index="${index}"
                            ${isDownloading ? 'disabled' : ''}>
                        ${btnLabel}
                    </button>
                </div>
                <div class="status-label${isError ? ' status-error' : ''}">${statusMsg}</div>
                <div class="progress-container" style="display:${(isDownloading || progress > 0) ? 'block' : 'none'}">
                    <div class="progress-bar" style="width:${progress}%"></div>
                </div>
            `;

            const btn = li.querySelector('button');
            btn.addEventListener('click', () => {
                btn.disabled    = true;
                btn.textContent = 'Procesando…';
                li.classList.add('downloading');
                item.status  = 'downloading';
                item.message = 'Enviando al gestor…';
                li.querySelector('.status-label').textContent = 'Enviando al gestor…';
                li.querySelector('.progress-container').style.display = 'block';
                sendRuntimeMessage({ action: "DOWNLOAD_ITEM", payload: item });
            });

            mediaList.appendChild(li);
        });
    }

    function formatSize(bytes) {
        if (!bytes || bytes === 0) return '';
        const k = 1024;
        const sizes = ['Bytes', 'KB', 'MB', 'GB', 'TB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
    }

    // ─── Sección de documentos ─────────────────────────────────────────────────
    function initDocumentSection(tab) {
        const url      = tab.url || '';
        const title    = tab.title || '';
        const isScribd = url.includes('scribd.com/document/') || url.includes('scribd.com/embeds/');
        const isDoc    = /\.(pdf|docx|doc|zip|rar|7z|txt|xls|xlsx)$/i.test(url) || isScribd;

        const docSection  = document.getElementById('document-section');
        const docName     = document.getElementById('doc-name');
        const downloadBtn = document.getElementById('download-doc-btn');
        if (!docSection) return;

        if (isDoc) {
            docSection.style.display = 'flex';
            docName.textContent = title || 'Documento sin nombre';
            downloadBtn.onclick = () => {
                downloadBtn.disabled    = true;
                downloadBtn.textContent = 'Enviando…';
                if (isScribd) {
                    chrome.scripting.executeScript({
                        target: { tabId: tab.id },
                        func: () => {
                            const m = window.location.pathname.match(/\/(?:document|embeds)\/(\d+)/);
                            return { docId: m ? m[1] : null, key: document.body.dataset.gnzScribdKey };
                        }
                    }, (results) => {
                        const { docId, key } = results?.[0]?.result || {};
                        if (docId && key) {
                            sendCaptureRequest(`https://www.scribd.com/document/download/${docId}?extension=pdf&access_key=${key}`, 'document', title, (title || 'documento') + '.pdf');
                        } else {
                            showToast('No se pudo obtener la llave de acceso de Scribd.', 'error');
                            downloadBtn.disabled    = false;
                            downloadBtn.textContent = 'Descargar Documento';
                        }
                    });
                } else {
                    const ext = url.match(/\.(pdf|zip|rar|docx|txt)/i)?.[1] || 'pdf';
                    sendCaptureRequest(url, 'document', title, (title || 'documento') + '.' + ext);
                }
            };
        } else {
            docSection.style.display = 'none';
        }
    }

    function sendCaptureRequest(url, type, title, filename) {
        sendRuntimeMessage({ action: "CAPTURE_DIRECT_LINK", payload: { url, type, title, filename } });
        showToast(`Enviando: ${filename}`, 'info');
    }

    // ─── Listener de mensajes del SW ──────────────────────────────────────────
    chrome.runtime.onMessage.addListener((message) => {
        switch (message.action) {

            case "SERVER_STATUS":
                // SOLO actualizar el banner — NUNCA tocar `detections`
                updateConnectionUI(message.payload.online);
                break;

            case "MEDIA_DETECTED": {
                const payload = message.payload;
                if (!payload || !payload.url) break;
                // Evitar duplicados
                if (!detections.find(d => d.url === payload.url)) {
                    detections.push(payload);
                    renderMediaList(detections);
                    batchBtn.disabled = false;
                }
                break;
            }

            case "MEDIA_UPDATED": {
                const item = detections.find(d => d.url === message.payload.url);
                if (item) {
                    Object.assign(item, message.payload);
                    renderMediaList(detections);
                }
                break;
            }

            case "MEDIA_CLEARED":
                detections = [];
                renderMediaList(detections);
                batchBtn.disabled = true;
                break;

            case "DOWNLOAD_STATUS_UPDATE": {
                const { downloadId, url, status, progress, message: msg } = message.payload;
                const item = detections.find(d =>
                    d.downloadId === downloadId || (url && d.url === url)
                );
                if (item) {
                    item.status   = status;
                    item.progress = progress;
                    item.message  = msg;
                }

                // Actualizar el elemento del DOM directamente (sin re-renderizar toda la lista)
                const li = document.getElementById(`media-item-${downloadId}`) ||
                           document.getElementById(`media-item-${item?.downloadId}`);
                if (li) {
                    const isCompleted = ['Completada', 'completed'].includes(status);
                    const isError     = ['error', 'Error'].includes(status);
                    li.className = `media-item${isCompleted ? ' completed' : ''}${isError ? ' error-item' : ' downloading'}`;

                    const bar = li.querySelector('.progress-bar');
                    if (bar) { bar.style.width = `${progress}%`; }
                    li.querySelector('.progress-container').style.display = 'block';

                    const label = li.querySelector('.status-label');
                    if (label) label.textContent = isError ? `⚠ ${msg}` : msg;

                    const btn = li.querySelector('button');
                    if (isCompleted && btn) {
                        btn.textContent = '✓ Listo';
                        btn.disabled    = true;
                        showToast(`Descarga completada`, 'success');
                    }
                    if (isError && btn) {
                        btn.textContent = '↺ Reintentar';
                        btn.disabled    = false;
                    }
                }
                break;
            }

            case "MESSAGE":
                showToast(message.payload.text, message.payload.type || 'info');
                break;
        }
    });

    // ─── Botones ──────────────────────────────────────────────────────────────
    scanBtn.addEventListener('click', () => {
        scanBtn.disabled = true;
        const svgEl = scanBtn.querySelector('svg');
        if (svgEl) svgEl.style.animation = 'spin 1s linear infinite';
        
        showToast('Escaneando sitio en busca de media...', 'info');

        chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
            if (!tabs[0]) return;
            const tabId = tabs[0].id;
            
            // Ejecutar escaneo normal
            chrome.scripting.executeScript({
                target: { tabId },
                files: ['content_media_search.js']
            }).catch(() => {});

            // Ejecutar escaneo profundo
            chrome.scripting.executeScript({
                target: { tabId },
                files: ['deepsearch.js']
            }).catch(() => {});

            // Disparar evento de escaneo manual para limpiar cache y re-detectar
            chrome.scripting.executeScript({
                target: { tabId },
                func: () => { window.dispatchEvent(new CustomEvent('gnz_manual_scan')); }
            }).catch(() => {});

            setTimeout(() => {
                scanBtn.disabled = false;
                if (svgEl) svgEl.style.animation = '';
                showToast('Escaneo completado', 'success');
            }, 2500);
        });
    });

    batchBtn.addEventListener('click', () => {
        if (detections.length === 0) return;
        sendRuntimeMessage({ action: "BATCH_DOWNLOAD", payload: { items: detections } });
        batchBtn.disabled    = true;
        batchBtn.textContent = '✓ Enviado';
        showToast(`${detections.length} enlace(s) enviado(s) al gestor`, 'success');
        setTimeout(() => {
            batchBtn.textContent = 'Descargar Todo';
            batchBtn.disabled    = detections.length === 0;
        }, 3000);
    });

    openManagerBtn.addEventListener('click', () => {
        window.open('http://127.0.0.1:8765', '_blank');
    });

    addUrlBtn.addEventListener('click', () => {
        chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
            if (!tabs[0]) return;
            sendCaptureRequest(tabs[0].url, 'manual', tabs[0].title, tabs[0].title || 'enlace');
        });
    });

    // ─── Inicio ───────────────────────────────────────────────────────────────
    loadInitialState();
});
