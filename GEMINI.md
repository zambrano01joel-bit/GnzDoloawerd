# Project: Doloawerd

Doloawerd is a cross-platform anime download manager with browser integration. It consists of a Python backend that handles video stream extraction and a Chromium-based (Edge) browser extension that captures anime links and communicates with the backend via native messaging.

## Architecture

- **Backend (`gestor_descargas/`):** Python application that manages downloading, provides an API, and contains the core scraping/extraction logic.
- **Extension (`edge_extension/`):** Browser extension that captures video URLs, interacts with the page DOM, and communicates with the Python host.
- **Bridge (`native_messaging/`):** Implementation of the Native Messaging protocol to allow the browser extension to spawn/communicate with the Python backend.

## Key Modules

- `gestor_descargas/`: Core logic.
  - `extractor.py`: The heart of the extraction engine. Uses a mix of regex-based manual parsing, site-specific resolvers, and `yt-dlp` as a fallback.
  - `gestor.py`: Manages the download queue and state.
- `edge_extension/`: Frontend browser interaction scripts.

## Development Conventions

### Python Backend
- **Extraction Pattern:**
  - Site-specific resolvers follow the naming convention `_resolver_<site_name>`.
  - Resolvers must return a list of dictionaries with standardized keys: `url`, `titulo`, `nombre`, `ext`, `resolucion`, `formato_id`, `referer`, `headers`.
  - Use `extraer_con_ytdlp` as a robust fallback for sites with complex players.
- **Logging:** Use the `logging` module (`logger = logging.getLogger(__name__)`) for all diagnostics. Avoid `print()` statements for production logic.
- **Headers:** Always maintain and pass `User-Agent` and `Referer` headers, as many anime sites actively block generic Python requests.

### Browser Extension
- Follow standard Chrome Extension Manifest V3 structure.
- Communication with the Python backend must be handled via `chrome.runtime.sendNativeMessage`.

## Building and Running

- **Dependencies:** Install Python requirements using `pip install -r requirements.txt`.
- **Startup:** Use `iniciar.bat` to launch the application.
- **Registering the Host:** If modifying native messaging logic, run `native_messaging/register_host.py` to update the registry keys for the browser to find the Python host.
