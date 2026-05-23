// ── GnzDownload Content Script v7 ─────────────────────────────────────────
// Un clic = descarga automática. Sin popups. Sin pasos manuales.
"use strict";

// ── Config ────────────────────────────────────────────────────────────────
const MEDIA_EXTS   = ["mp4","mkv","webm","mov","avi","m4v","flv","mp3","wav","flac","m4a","ogg","aac","zip","rar","7z","pdf","epub"];
const EMBED_HOSTS  = ["streamwish","wish.gy","awish","wishembed","filelions","streamtape","streamhg","streamvid","doodstream","mixdrop","voe.sx","mp4upload","sendvid","vidoza","plyr.link"];
const IGNORE_HOSTS = ["google","doubleclick","googleads","googletagmanager","facebook","twitter","disqus","recaptcha","gstatic","analytics","yandex"];

// ── Estado ────────────────────────────────────────────────────────────────
const inyectados = new WeakSet();
let   toastTimer = null;

// ── Helpers ───────────────────────────────────────────────────────────────
function abs(src) {
  if (!src) return "";
  try { return new URL(src, location.href).href; } catch { return ""; }
}

function esMediaUrl(url) {
  try {
    const ext = new URL(url).pathname.toLowerCase().split(".").pop().split("?")[0];
    return MEDIA_EXTS.includes(ext) || url.includes(".m3u8") || url.includes("/download/");
  } catch { return false; }
}

function esEmbedUrl(url) {
  if (!url) return false;
  const s = url.toLowerCase();
  if (IGNORE_HOSTS.some(h => s.includes(h))) return false;
  return EMBED_HOSTS.some(h => s.includes(h)) || s.includes("/embed/") || s.includes("/e/");
}

function esIframeMedia(iframe) {
  const src = iframe.getAttribute("src") || "";
  if (!src) return false;
  const s = src.toLowerCase();
  if (IGNORE_HOSTS.some(h => s.includes(h))) return false;
  return EMBED_HOSTS.some(h => s.includes(h)) || s.includes("/embed/") || s.includes("/e/") || s.includes("/player/");
}

// ── Toast de notificación ─────────────────────────────────────────────────
function toast(msg, duracion) {
  let el = document.getElementById("gnz-toast-v7");
  if (!el) {
    el = document.createElement("div");
    el.id = "gnz-toast-v7";
    Object.assign(el.style, {
      position: "fixed", right: "18px", bottom: "18px",
      zIndex: "2147483647", background: "#1e1e2e",
      color: "#cdd6f4", border: "1px solid rgba(205,214,244,.25)",
      borderRadius: "12px", padding: "12px 18px",
      font: "600 13px 'Segoe UI',system-ui,sans-serif",
      boxShadow: "0 8px 32px rgba(0,0,0,.55)",
      maxWidth: "380px", opacity: "0",
      transition: "opacity .25s ease",
      pointerEvents: "none", lineHeight: "1.5",
    });
    document.documentElement.appendChild(el);
  }
  el.textContent = msg;
  el.style.opacity = "1";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.style.opacity = "0"; }, duracion || 5000);
}

// ── Crear botón de descarga ───────────────────────────────────────────────
function crearBoton() {
  const btn = document.createElement("button");
  // Usar nodos hijos en vez de innerHTML para evitar bugs de querySelector
  const iconEl  = document.createElement("span");
  const labelEl = document.createElement("span");
  iconEl.textContent  = "⬇";
  labelEl.textContent = "Descargar";
  iconEl.style.cssText  = "font-size:14px; line-height:1;";
  labelEl.style.cssText = "font-size:12px; font-weight:700; letter-spacing:.3px;";
  btn.appendChild(iconEl);
  btn.appendChild(labelEl);

  Object.assign(btn.style, {
    position:       "absolute",
    top:            "10px",
    left:           "10px",
    zIndex:         "2147483646",
    display:        "flex",
    alignItems:     "center",
    gap:            "6px",
    background:     "linear-gradient(135deg,#7c3aed,#1d4ed8)",
    color:          "#fff",
    border:         "none",
    borderRadius:   "10px",
    padding:        "8px 14px",
    cursor:         "pointer",
    font:           "700 13px 'Segoe UI',system-ui,sans-serif",
    boxShadow:      "0 4px 20px rgba(124,58,237,.55)",
    transition:     "transform .15s, background .2s",
    whiteSpace:     "nowrap",
    pointerEvents:  "auto",
    userSelect:     "none",
    lineHeight:     "1",
  });

  btn.addEventListener("mouseenter", () => { btn.style.transform = "scale(1.05)"; });
  btn.addEventListener("mouseleave", () => { btn.style.transform = ""; });

  // Referencias directas para evitar querySelector (que falla si el DOM cambia)
  btn._icon  = iconEl;
  btn._label = labelEl;

  return btn;
}

// ── Estados del botón ─────────────────────────────────────────────────────
const ESTADOS = {
  idle:      { icon: "⬇", label: "Descargar",    bg: "linear-gradient(135deg,#7c3aed,#1d4ed8)" },
  buffering: { icon: "⏳", label: "Capturando…",  bg: "linear-gradient(135deg,#b45309,#92400e)" },
  sending:   { icon: "📤", label: "Enviando…",    bg: "linear-gradient(135deg,#065f46,#064e3b)" },
  done:      { icon: "✅", label: "¡Listo!",       bg: "linear-gradient(135deg,#059669,#047857)" },
  error:     { icon: "❌", label: "Error",         bg: "linear-gradient(135deg,#b91c1c,#991b1b)" },
};

function setEstado(btn, estado, labelExtra) {
  if (!btn || !btn._icon || !btn._label) return;
  const e = ESTADOS[estado] || ESTADOS.idle;
  btn._icon.textContent  = e.icon;
  btn._label.textContent = labelExtra || e.label;
  btn.style.background   = e.bg;
  btn.disabled           = estado === "buffering" || estado === "sending";
  btn.style.opacity      = btn.disabled ? "0.85" : "1";
  btn.style.cursor       = btn.disabled ? "wait" : "pointer";
}

// ── Comunicación con background ───────────────────────────────────────────
function msgBg(msg) {
  return new Promise(resolve => {
    try {
      chrome.runtime.sendMessage(msg, res => {
        if (chrome.runtime.lastError) resolve(null);
        else resolve(res || null);
      });
    } catch { resolve(null); }
  });
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ── Flujo automático HLS ──────────────────────────────────────────────────
async function descargarHLS(btn, videoEl, embedUrl) {
  setEstado(btn, "buffering", "Iniciando…");

  // Forzar reproducción rápida para generar tráfico HLS
  if (videoEl) {
    try {
      videoEl.muted        = true;
      videoEl.volume       = 0;
      videoEl.playbackRate = 16;
      if (videoEl.paused) await videoEl.play().catch(() => {});
    } catch { /* ignorar errores de autoplay */ }
  }

  // Polling del buffer: esperar que background.js acumule segmentos
  const MAX_MS   = 90000;
  const POLL_MS  = 1500;
  const MIN_SEGS = 5;
  const INACT_MS = 8000;

  let lastCount  = 0;
  let lastChange = Date.now();
  let segs = 0, bytes = 0;

  for (let t = 0; t < MAX_MS; t += POLL_MS) {
    await sleep(POLL_MS);
    const st = await msgBg({ type: "GET_HLS_STATUS" });
    segs  = (st && st.segments) || 0;
    bytes = (st && st.bytes)    || 0;

    if (segs !== lastCount) { lastCount = segs; lastChange = Date.now(); }

    const mb = (bytes / 1048576).toFixed(1);
    setEstado(btn, "buffering", segs > 0 ? `${segs} segs · ${mb}MB` : "Esperando video…");

    const inactivo = (Date.now() - lastChange) > INACT_MS;
    if (segs >= MIN_SEGS && inactivo) break;
  }

  // Detener video
  if (videoEl) { try { videoEl.pause(); videoEl.playbackRate = 1; } catch {} }

  // Sin segmentos → fallback: enviar URL del embed para que el gestor la resuelva
  if (segs === 0) {
    const urlFallback = embedUrl ||
      (document.querySelector("iframe[src]") || {}).src ||
      location.href;

    setEstado(btn, "sending", "Enviando URL…");
    const r = await msgBg({ type: "SEND_URLS", urls: [urlFallback], source: "gnz-fallback" });
    if (r && r.status === "ok") {
      setEstado(btn, "done", "✅ Enviado");
      toast("✅ URL enviada al gestor para procesar.");
    } else {
      const err = (r && r.message) || "Sin respuesta del gestor";
      setEstado(btn, "error", "Error");
      toast("❌ " + err + "\n\n¿Está abierto GnzDownload? Ejecuta iniciar.bat");
    }
    setTimeout(() => setEstado(btn, "idle"), 5000);
    return;
  }

  // Ensamblar y enviar buffer
  setEstado(btn, "sending");
  const titulo = document.title.replace(/[<>:"/\\|?*]/g, "").trim();
  const resp   = await msgBg({ type: "ASSEMBLE_HLS", title: titulo });

  if (resp && resp.status === "ok") {
    const mb = ((resp.bytes || 0) / 1048576).toFixed(1);
    setEstado(btn, "done", `✅ ${mb}MB`);
    toast(`✅ Video enviado al gestor\n${resp.segmentos} segmentos · ${mb}MB → convirtiendo a MP4`);
    setTimeout(() => setEstado(btn, "idle"), 6000);
  } else {
    const err = (resp && resp.message) || "Sin respuesta";
    setEstado(btn, "error", "Error");
    toast("❌ " + err);
    setTimeout(() => setEstado(btn, "idle"), 5000);
  }
}

// ── Flujo archivo directo ─────────────────────────────────────────────────
async function descargarDirecto(btn, url) {
  setEstado(btn, "sending");
  const r = await msgBg({ type: "SEND_URLS", urls: [url], source: "gnz-direct" });
  if (r && r.status === "ok") {
    setEstado(btn, "done", "✅ Enviado");
    toast("✅ Descarga agregada al gestor.");
    setTimeout(() => setEstado(btn, "idle"), 4000);
  } else {
    const err = (r && r.message) || "Sin respuesta";
    setEstado(btn, "error", "Error");
    toast("❌ " + err + "\n\n¿Está abierto GnzDownload? Ejecuta iniciar.bat");
    setTimeout(() => setEstado(btn, "idle"), 5000);
  }
}

// ── Inyectar botón sobre elemento <video> ─────────────────────────────────
function inyectarEnVideo(videoEl) {
  if (inyectados.has(videoEl)) return;
  inyectados.add(videoEl);

  // Buscar el contenedor posicionable más cercano
  let contenedor = videoEl.parentElement;
  while (contenedor && contenedor !== document.body) {
    const pos = getComputedStyle(contenedor).position;
    if (pos === "relative" || pos === "absolute" || pos === "fixed") break;
    contenedor = contenedor.parentElement;
  }
  if (!contenedor || contenedor === document.body) {
    // Envolver el video en un div posicionable
    const wrap = document.createElement("div");
    Object.assign(wrap.style, { position: "relative", display: "inline-block", lineHeight: "0" });
    videoEl.parentNode.insertBefore(wrap, videoEl);
    wrap.appendChild(videoEl);
    contenedor = wrap;
  } else {
    // Asegurar que el contenedor sea posicionable
    if (getComputedStyle(contenedor).position === "static") {
      contenedor.style.position = "relative";
    }
  }

  const btn = crearBoton();
  contenedor.appendChild(btn);

  btn.addEventListener("click", async e => {
    e.preventDefault();
    e.stopPropagation();
    if (btn.disabled) return;
    await descargarHLS(btn, videoEl, location.href);
  });
}

// ── Inyectar botón sobre iframe de reproductor ────────────────────────────
function inyectarEnIframe(iframe) {
  if (inyectados.has(iframe)) return;
  inyectados.add(iframe);

  const src = abs(iframe.getAttribute("src") || "");

  // Crear botón flotante fixed posicionado sobre el iframe
  const btn = crearBoton();
  btn.style.position = "fixed";
  btn.style.top      = "10px";
  btn.style.left     = "10px";
  btn.style.zIndex   = "2147483647";
  document.documentElement.appendChild(btn);

  function reposicionar() {
    try {
      const r = iframe.getBoundingClientRect();
      if (r.width < 60 || r.height < 40) { btn.style.display = "none"; return; }
      btn.style.display = "flex";
      btn.style.top     = (r.top  + 10) + "px";
      btn.style.left    = (r.left + 10) + "px";
    } catch {}
  }

  reposicionar();
  const ro = new ResizeObserver(reposicionar);
  ro.observe(iframe);
  window.addEventListener("scroll",  reposicionar, { passive: true });
  window.addEventListener("resize",  reposicionar, { passive: true });

  btn.addEventListener("click", async e => {
    e.preventDefault();
    e.stopPropagation();
    if (btn.disabled) return;

    // Primero intentar con buffer HLS ya acumulado
    const st = await msgBg({ type: "GET_HLS_STATUS" });
    if (st && st.segments > 0) {
      await descargarHLS(btn, null, src);
    } else {
      // Fallback: enviar URL del embed al gestor
      await descargarDirecto(btn, src);
    }
  });
}

// ── Inyectar botón junto a enlace directo ─────────────────────────────────
function inyectarEnlace(a, href) {
  if (inyectados.has(a)) return;
  inyectados.add(a);

  const btn = document.createElement("button");
  btn.textContent = "⬇";
  Object.assign(btn.style, {
    display:        "inline-flex",
    alignItems:     "center",
    justifyContent: "center",
    background:     "linear-gradient(135deg,#7c3aed,#1d4ed8)",
    color:          "#fff",
    border:         "none",
    borderRadius:   "6px",
    padding:        "3px 8px",
    cursor:         "pointer",
    marginLeft:     "6px",
    fontSize:       "12px",
    fontWeight:     "700",
    boxShadow:      "0 2px 8px rgba(124,58,237,.4)",
    verticalAlign:  "middle",
    position:       "relative",
    zIndex:         "999",
  });

  // Guardar refs para setEstado compatible
  btn._icon  = btn;
  btn._label = { textContent: "" };

  a.insertAdjacentElement("afterend", btn);
  btn.addEventListener("click", async e => {
    e.preventDefault();
    e.stopPropagation();
    btn.textContent = "⏳";
    btn.disabled    = true;
    const r = await msgBg({ type: "SEND_URLS", urls: [href], source: "gnz-link" });
    btn.textContent = (r && r.status === "ok") ? "✅" : "❌";
    btn.disabled    = false;
    toast((r && r.status === "ok") ? "✅ Enviado al gestor." : "❌ " + ((r && r.message) || "Error"));
    setTimeout(() => { btn.textContent = "⬇"; }, 3000);
  });
}

// ── Scanner principal ─────────────────────────────────────────────────────
function escanear() {
  // 1. Elementos <video>
  document.querySelectorAll("video").forEach(v => {
    if (!inyectados.has(v)) inyectarEnVideo(v);
  });

  // 2. iframes de reproductores embed
  document.querySelectorAll("iframe").forEach(f => {
    if (!inyectados.has(f) && esIframeMedia(f)) inyectarEnIframe(f);
  });

  // 3. Enlaces directos a archivos multimedia
  document.querySelectorAll("a[href]").forEach(a => {
    const href = abs(a.getAttribute("href") || "");
    if (href && esMediaUrl(href) && !inyectados.has(a)) inyectarEnlace(a, href);
  });
}

// ── Mensajes desde background ─────────────────────────────────────────────
chrome.runtime.onMessage.addListener(msg => {
  if (!msg) return;
  if (msg.type === "HLS_SESSION_STARTED") escanear();
  if (msg.type === "SEND_RESULT") {
    const ok = msg.result && msg.result.status === "ok";
    toast(ok ? "✅ Descarga agregada al gestor." : "❌ " + ((msg.result && msg.result.message) || "Error"));
  }
});

// ── Arrancar ──────────────────────────────────────────────────────────────
escanear();

// Re-escanear cuando el DOM cambie (reproductores que cargan tarde)
const observer = new MutationObserver(() => escanear());
observer.observe(document.documentElement, { childList: true, subtree: true });
