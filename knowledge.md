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
│   ├── phantom.py                 ← Phantom browser for Scribd PDF extraction (auto-installs Playwright + Chromium if missing)
│   ├── torrent.py                 ← BitTorrent (libtorrent)
│   ├── shortlink_resolver.py      ← URL shortener bypass
│   ├── integridad.py              ← SHA-256 hashing, file integrity verification
│   └── __init__.py                ← Package marker
├── edge_extension/                ← Browser extension (Manifest V3)
│   ├── manifest.json
│   ├── service_worker.js          ← SW: router, network sniffer, HLS capture, keepalive (alarms 0.5min)
│   ├── content_media_search.js    ← DOM media detector (Shadow DOM, scripts)
│   ├── content_script.js          ← Ping SW to keep it alive (every 25s)
│   ├── content_link_capture.js    ← Capture direct download links
│   ├── youtube_integration.js     ← YouTube download button
│   ├── x_integration.js           ← X/Twitter download button
│   ├── animeav1_integration.js    ← AnimeAV1 download button
│   ├── universal_integration.js   ← Universal site injection
│   ├── popup.html / popup.js      ← Popup UI with status dot (green/red)
│   ├── deepsearch.js              ← WAK deep scan script (WAR)
│   ├── options.js                 ← Options page
│   └── README.md                  ← Extension dev notes and known bug fixes
├── native_messaging/              ← Bridge: browser ↔ Python
│   ├── register_host.py           ← Register native host in Windows registry
│   ├── native_host.py             ← Native messaging host process (stdin/stdout JSON)
│   ├── native_host.bat            ← Batch wrapper
│   └── com.doloawerd.app.json     ← Host manifest (placeholder paths)
├── website/                       ← Official landing page (Cloudflare Pages)
│   ├── index.html                 ← Marketing page with download cards
│   ├── _headers                   ← Cloudflare Pages headers
│   └── _redirects                 ← Cloudflare Pages redirects
├── scratch/                       ← Diagnostic/test scripts (not production)
├── build_exe.bat                  ← PyInstaller build script → Doloawerd.exe
├── create_zip.py                  ← ZIP compression of dist/Doloawerd/
├── Doloawerd.spec                 ← PyInstaller spec file
├── iniciar.bat                    ← Double-click launcher: `python -m gestor_descargas.app`
├── instalar.bat                   ← Windows installer: pip install, ffmpeg check
├── instalar.sh                    ← Linux/macOS installer
└── assets/                        ← Icons/images (extension icons, etc.)
```

## Quickstart

```powershell
# Install dependencies
pip install -r requirements.txt

# Run the app
python app.py
# or double-click iniciar.bat
# or: python -m gestor_descargas.app

# Server runs at http://127.0.0.1:8765
# Native messaging registration (run once):
python native_messaging/register_host.py
```

## Build (PyInstaller .exe)

```powershell
# Run the build script
build_exe.bat

# Output: dist/Doloawerd/Doloawerd.exe + Doloawerd-v15.0-Windows.zip
```

## Website

- **URL:** https://gnzdoloawerd.pages.dev (Cloudflare Pages)
- **Source:** `website/` folder
- **The Downloads counter** uses the GitHub Releases API to fetch download counts
- **Cloudflare Web Analytics** is embedded (token in index.html)

## System Requirements

- **Python 3.10+**
- **FFmpeg** — Required for HLS/DASH assembly, MP3 conversion, TS→MP4 remux (must be in PATH)
- **yt-dlp** — Universal extraction engine (YouTube, Twitter, TikTok, Twitch, etc.)
  - Update with: `pip install -U yt-dlp`

## Architecture & Data Flow

1. **User adds a URL** → `GestorDescargas.agregar()` in `gestor.py`
2. **URL resolution** → `resolver_url()` in `extractor.py`:
   - Site-specific resolvers (`_resolver_streamtape`, `_resolver_animeflv`, `_resolver_nekoanime`, `_resolver_hianime`, `_resolver_hentaila`, `_resolver_tryembed`, etc.)
   - JS unpacker (`_unpack_packer`) to decode obfuscated video URLs
   - yt-dlp fallback for major platforms (YouTube, Twitter/X, TikTok, Instagram, Vimeo, Twitch)
   - `deep_scan()` for recursive iframe/script scanning (max depth: 2)
   - URL shortener bypass via `shortlink_resolver.py`
3. **Download execution** → `_ejecutar_descarga()` in `gestor.py`:
   - HTTP segmented download (aiohttp with resume support, up to 16 segments)
   - yt-dlp for YouTube/social media (extracts video first, then audio, merges with FFmpeg)
   - Specialized handlers for Mega.nz, 1Fichier, FTP, BitTorrent, Scribd (Phantom)
   - Live stream recording (Twitch, Kick, YouTube Live) with "En Vivo" state
4. **Browser extension** → Captures HLS/DASH streams via service worker network sniffing, sends to Flask server at `:8765`
5. **Native Messaging** → bridge process (`native_host.py`) relays messages between Chrome extension and Flask server via stdin/stdout JSON protocol

## Configuration

- **`config.json`** — Contains AI provider settings (Groq/Claude/Ollama), download limits (max_simultaneas, segmentos, limite_kbps), API keys (fichier_api_key, groq_api_key, claude_api_key), custom shortlink domains
- **`sesion.json`** — Persisted active/paused download states (restored on restart)
- **`historial.json`** — Download history (last 300 entries)

## Key Conventions

### Python Coding
- **Type hints:** Use `from __future__ import annotations` at top of files
- **Logging:** Use `logger = logging.getLogger(__name__)`, avoid `print()` in production code
- **Headers:** Always pass `User-Agent` + `Referer` — many video sites block generic requests
- **Naming:** Site-specific resolvers → `_resolver_<site_name>()` in `extractor.py`
- **Resolver return format:** List of dicts with keys: `url`, `titulo`, `nombre`, `ext`, `resolucion`, `formato_id`, `referer`, `headers`, `embed_url`
- **Download state machine:** States: `En cola`, `Descargando`, `Pausada`, `En Vivo`, `Completada`, `Error`, `Cancelada`
- **Entry point:** `gestor_descargas.app.main()` — launches UI + Flask server thread
- **Flask API routes:** `/agregar`, `/api/v1/detect_media`, `/api/v1/process_stream`, `/api/v1/download_batch`, `/api/v1/upload_assembled`

### Browser Extension (MV3)
- Service worker uses `chrome.alarms` (0.5 min interval) for keepalive
- Content scripts communicate via `chrome.runtime.sendMessage`
- Extension permissions: `activeTab`, `storage`, `scripting`, `declarativeNetRequest`, `tabs`, `alarms`, `webRequest`, `downloads`, `webNavigation`, `nativeMessaging`
- `host_permissions`: `<all_urls>`
- Content scripts injected on `<all_urls>` (media search), YouTube, X/Twitter, AnimeAV1
- Media detection: `content_media_search.js` traverses DOM + Shadow DOM + script scanning
- HLS capture: service worker intercepts `.m3u8` network requests
- Native messaging: `native_messaging/com.doloawerd.app.json` registered via `register_host.py`

### URL Resolution Priority (extractor.py)
1. Site-specific resolvers (AnimeFLV, NekoAnime, Hianime, HentaiLA, TryEmbed, StreamTape, StreamWish, DoodStream, MixDrop, Mega, Medixiru, Playnixes, etc.)
2. Direct m3u8/mpd detection
3. Known embed domain detection + `_fetch_embed_html()` + `_unpack_packer()`
4. yt-dlp for social media platforms
5. `deep_scan()` with recursive iframe/script traversal
6. Direct download fallback (for media file URLs)

## Gotchas & Known Issues

- **StreamTape blocks pure Python requests** → must use yt-dlp or special header construction. The extractor tries yt-dlp first, then HTML parsing.
- **StreamWish anti-bot (Cloudflare)** → Extractors raise specific error telling user to play video in browser first.
- **AnimeFLV URL typos** → Common domain typos (streabmtape, streamtabpe, etc.) are auto-corrected in `corregir_url()` and `_TYPO_DOMINIOS`.
- **1Fichier** → Requires API key for premium access; free users may get blocked by IP/slot limits (HTTP 421).
- **HLS fMP4** → Some sites (Zilla-Networks) use fMP4 with init segments (`#EXT-X-MAP`); handled by yt-dlp.
- **Mega.nz URL formats** → Several formats normalized to `https://mega.nz/#!ID!KEY` in `_corregir_url_mega()`.
- **Thread safety** → UI updates happen via queue + `after()` callbacks; download state uses locks.
- **FFmpeg must be in PATH** → The app checks with `shutil.which("ffmpeg")` and passes to yt-dlp.
- **Playwright auto-install (Scribd)** → If `playwright` or Chromium are not installed when Scribd extraction runs, `phantom.py` (`_ensure_playwright()`) automatically installs them. **Fast path:** checks that both the regular Chromium browser AND the headless shell binary (`chromium_headless_shell-XXX/chrome-headless-shell.exe`) exist on disk via `os.path.exists()`. **Fallback:** runs `playwright install chromium` (idempotent) only if either binary is missing. This is critical because `p.chromium.launch(headless=True)` uses the headless shell, not the regular browser — so having only the regular Chromium installed (e.g., after a Playwright upgrade) causes `Executable doesn't exist` errors. Output silenced (DEVNULL); user sees ✅/❌ in console.
- **Extension keepalive** → MV3 SW dies after ~30s without activity; fixed with `chrome.alarms` at 30s interval + content script pings every 25s.
- **Extension debug** → If extension isn't connecting, check that `service_worker.js` is the correct file (not `background.js`).
- **yt-dlp on Windows** → For YouTube extraction on Windows, uses `extractor_args: { youtube: { player_client: ["android"] } }` to avoid throttling.
- **File conflicts** → `resolver_conflicto` callback handles reemplazar/renombrar/omitir decisions. Default is renombrar.
- **Live stream recording** → Manually stopped live recordings are marked as "Completadas" preserving captured data. Cancel but keep partial data.
