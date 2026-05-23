# Project Knowledge — Doloawerd Media Suite (GnzDownload Manager)

## What It Is
A Python desktop app (Tkinter/CustomTkinter) for downloading HTTP/HTTPS/FTP files, capturing protected HLS/DASH video streams, recording live streams (Twitch, Kick, YouTube Live), and extracting media from sites like AnimeFLV, StreamTape, StreamWish, Mega.nz, 1Fichier, etc. Includes a Chromium browser extension (Manifest V3) for media detection with a native messaging bridge.

## Directory Structure

```
├── app.py                         ← Entry point (calls gestor_descargas.app.main)
├── config.json                    ← AI provider, API keys, download settings
├── requirements.txt               ← Python dependencies
├── gestor_descargas/              ← Core Python backend
│   ├── app.py                     ← main() func, launches UI + Flask server
│   ├── gestor.py                  ← GestorDescargas: download queue, state mgmt, HLS/yt-dlp dispatch
│   ├── extractor.py               ← URL resolution engine: site-specific resolvers, JS unpacker, yt-dlp fallback
│   ├── ui.py                      ← Tkinter/CustomTkinter UI (dark theme, treeview, dialogs)
│   ├── captura.py                 ← Flask HTTP server for browser extension API (port 8765)
│   ├── archivos.py                ← File helpers (mkdir, rename, unzip)
│   ├── ftp.py                     ← FTP downloader
│   ├── fichier.py                 ← 1Fichier downloader
│   ├── mega_downloader.py         ← Mega.nz downloader
│   ├── phantom.py                 ← Phantom browser for Scribd PDF extraction
│   ├── torrent.py                 ← BitTorrent (libtorrent)
│   ├── shortlink_resolver.py      ← URL shortener bypass
│   ├── integridad.py              ← SHA-256 hashing, file integrity verification
│   └── __init__.py                ← Package marker
├── edge_extension/                ← Browser extension (Manifest V3)
│   ├── manifest.json
│   ├── service_worker.js          ← SW: router, network sniffer, HLS capture, keepalive
│   ├── content_media_search.js    ← DOM media detector (Shadow DOM, scripts)
│   ├── content_script.js          ← Ping SW to keep it alive
│   ├── content_link_capture.js    ← Capture direct download links
│   ├── youtube_integration.js     ← YouTube download button
│   ├── x_integration.js           ← X/Twitter download button
│   ├── animeav1_integration.js    ← AnimeAV1 download button
│   ├── popup.html / popup.js      ← Popup UI
│   ├── deepsearch.js              ← WAK deep scan script
│   ├── universal_integration.js   ← Universal site injection
│   └── options.js                 ← Options page
├── native_messaging/              ← Bridge: browser ↔ Python
│   ├── register_host.py           ← Register native host in Windows registry
│   ├── native_host.py             ← Native messaging host process
│   ├── native_host.bat            ← Batch wrapper
│   └── com.doloawerd.app.json     ← Host manifest
└── scratch/                       ← Diagnostic/test scripts (not production)
```

## Quickstart

```powershell
# Install dependencies
pip install -r requirements.txt

# Run the app
python app.py
# or double-click iniciar.bat

# Server runs at http://127.0.0.1:8765
# Native messaging registration (run once):
python native_messaging/register_host.py
```

## System Requirements

- **Python 3.10+**
- **FFmpeg** — Required for HLS/DASH assembly, MP3 conversion (must be in PATH)
- **yt-dlp** — Universal extraction engine (YouTube, Twitter, TikTok, Twitch, etc.)
  - Update with: `pip install -U yt-dlp`

## Architecture & Data Flow

1. **User adds a URL** → `GestorDescargas.agregar()` in `gestor.py`
2. **URL resolution** → `resolver_url()` in `extractor.py`:
   - Site-specific resolvers (`_resolver_streamtape`, `_resolver_animeflv`, etc.)
   - JS unpacker (`_unpack_packer`) to decode obfuscated video URLs
   - yt-dlp fallback for major platforms
   - `deep_scan()` for recursive iframe/script scanning
3. **Download execution** → `_ejecutar_descarga()` in `gestor.py`:
   - HTTP segmented download (aiohttp with resume support)
   - yt-dlp for YouTube/social media
   - Specialized handlers for Mega.nz, 1Fichier, FTP, BitTorrent
4. **Browser extension** → Captures HLS/DASH streams via service worker network sniffing, sends to Flask server at `:8765`

## Key Conventions

### Python Coding
- **Type hints:** Use `from __future__ import annotations` at top of files
- **Logging:** Use `logger = logging.getLogger(__name__)`, avoid `print()` in production code
- **Headers:** Always pass `User-Agent` + `Referer` — many video sites block generic requests
- **Naming:** Site-specific resolvers → `_resolver_<site_name>()` in `extractor.py`
- **Resolver return format:** List of dicts with keys: `url`, `titulo`, `nombre`, `ext`, `resolucion`, `formato_id`, `referer`, `headers`, `embed_url`
- **Download state machine:** States: `En cola`, `Descargando`, `Pausada`, `En Vivo`, `Completada`, `Error`, `Cancelada`

### Browser Extension (MV3)
- Service worker uses `chrome.alarms` (0.5 min interval) for keepalive
- Content scripts communicate via `chrome.runtime.sendMessage`
- Media detection: `content_media_search.js` traverses DOM + Shadow DOM
- HLS capture: service worker intercepts `.m3u8` network requests

### Configuration
- `config.json` contains AI provider settings (Groq/Claude/Ollama), download limits, API keys
- Session state persisted in `sesion.json` (active/paused downloads)
- History stored in `historial.json`

## Gotchas & Known Issues

- **StreamTape blocks pure Python requests** → must use yt-dlp or fetch with browser-like headers. The extractor tries yt-dlp first, then HTML parsing fallback.
- **StreamWish anti-bot (Cloudflare)** → Extractors raise specific error telling user to play video in browser first.
- **AnimeFLV URL typos** → Common domain typos (streabmtape, streamtabpe, etc.) are auto-corrected in `corregir_url()` and `_TYPO_DOMINIOS`.
- **1Fichier** → Requires API key for premium access; free users may get blocked by IP/slot limits.
- **HLS fMP4** → Some sites (Zilla-Networks) use fMP4 with init segments (`#EXT-X-MAP`); handled by yt-dlp.
- **Mega.nz URL formats** → Several formats are normalized to `https://mega.nz/#!ID!KEY` in `_corregir_url_mega()`.
- **Thread safety** → UI updates happen via queue + `after()` callbacks; download state uses locks.
- **FFmpeg must be in PATH** → The app checks with `shutil.which("ffmpeg")` and passes to yt-dlp.
