# GnzDoloawerd

Descarga todo. Sin límites. Gestor de descargas multiplataforma con interfaz moderna. Captura videos HLS/DASH protegidos, graba streams en vivo, extrae contenido de redes sociales y administra tu cola de descargas con control total.

---

## 🚀 Ejecutar

```powershell
python app.py
```

El servidor Flask arranca automáticamente en `http://127.0.0.1:8765`.

## 📦 Dependencias

```powershell
pip install -r requirements.txt
```

**Requisitos del Sistema:**
- **FFmpeg** — Conversión a MP3, ensamblaje de segmentos HLS/DASH y remuxing de streams en vivo.
- **yt-dlp** — Motor de extracción universal (YouTube, X, TikTok, Twitch, Kick, etc.)
- **Python 3.10+**

---

## ✨ Estado Actual (v15 — Universal Streaming Integration)

### Funciones de Integración Universal

| Función | Estado | Descripción |
|---|---|---|
| **Detección Proactiva** | ✅ Activo | Sniffer por `Content-Type` detecta videos incluso sin extensión en la URL. |
| **Bypass de Headers** | ✅ Activo | Hereda Cookies y Referers del navegador para saltar protecciones de acceso. |
| **Grabación En Vivo** | ✅ Activo | Soporte nativo para Twitch, Kick y YouTube Live con estado "En Vivo" en tiempo real. |
| **Shadow DOM Scan** | ✅ Activo | Detecta reproductores ocultos en capas profundas del DOM (reproductores modernos). |
| **Soporte DASH (.mpd)** | ✅ Activo | Captura y procesamiento de flujos adaptativos DASH. |

### Bugs Resueltos y Mejoras Recientes

1. **Gestión de Identidad:** El gestor Python ahora utiliza los tokens de sesión del navegador para realizar descargas protegidas.
2. **Finalización de Grabaciones:** Las grabaciones en vivo detenidas manualmente ahora se marcan como "Completadas" conservando los datos capturados.
3. **Escaneo Profundo:** Panel flotante del navegador con botón de re-escaneo (🔄) para detectar medios en sitios dinámicos.
4. **UI Live:** Nuevo indicador visual parpadeante y etiquetas de "LIVE" para flujos de streaming en tiempo real.
5. **Fix Zilla-Networks:** Soporte para fMP4 en HLS (captura de segmento init `#EXT-X-MAP`). Resuelve el error de archivos descargados que no reproducen en AnimeAV1 y otros sitios.

---

## 🧱 Arquitectura de la Extensión

```
edge_extension/
├── manifest.json              ← Configuración MV3
├── service_worker.js          ← Router + Sniffer de Red + Headers Capture
├── content_media_search.js    ← Detector DOM (Shadow DOM + Script Scanning)
├── youtube_integration.js     ← Botón descarga YouTube
├── x_integration.js           ← Botón descarga X/Twitter
├── animeav1_integration.js    ← Botón descarga AnimeAV1
└── popup.html / popup.js      ← Interfaz del popup
```

## 🌐 Plataformas Soportadas

| Plataforma | Soporte | Especialidad |
|---|---|---|
| **Twitch / Kick** | ✅ Full | Grabación de directos (Streams en vivo). |
| **YouTube** | ✅ Full | MP4, MP3 y YouTube Live. |
| **AnimeFLV / Cuevana** | ✅ Full | Extracción de servidores protegidos (StreamTape, StreamWish). |
| **AnimeAV1 / Zilla**  | ✅ Full | Soporte HLS fMP4 con captura de init segment y bypass DNR. |
| **Vimeo / Wistia** | ✅ Full | Captura de flujos corporativos protegidos. |
| **TikTok / Instagram** | ✅ Full | Videos de feed y directos. |
| **X / Twitter** | ✅ Full | Videos y GIFs con cabeceras de origen. |
| **Mega.nz** | ✅ Activo | Soporte nativo vía `mega.py` y Phantom bypass. |

---

## 🔗 Native Messaging — Auto-Lanzamiento

Permite que la extensión inicie Doloawerd automáticamente si está cerrado.

```powershell
cd native_messaging
python register_host.py
```

---

## 📜 Historial de Versiones

### v15 (Mayo 2026) — Universal Streaming Integration
- **Infraestructura:** Sistema de paso de cabeceras (Cookies/UA/Referer) desde navegador a Python.
- **Detección:** Sniffer por Content-Type y travesía recursiva de Shadow DOM.
- **Streaming:** Motor de grabación continua para Twitch, Kick y directos de redes sociales.
- **HLS fMP4:** Soporte para captura de segmentos init (#EXT-X-MAP) para reproductores como Zilla-Networks.
- **UI:** Integración de estados "En Vivo" y panel flotante avanzado con detección de calidad.

### v14 (Mayo 2026) — Estabilización y X/Twitter
- Fix crítico: `await sendToBackend` en service worker MV3.
- Añadido: `x_integration.js` para descarga desde X/Twitter.
- Añadido: `animeav1_integration.js` para descarga desde AnimeAV1.
- Fix: `postprocessor_hook` en extractor.py para MP3 correcto.

### v13.0 — Universal Social Integration
- Motor universal de inyección y optimización MP3 192kbps.
- Native Messaging (auto-lanzamiento desde el navegador).
