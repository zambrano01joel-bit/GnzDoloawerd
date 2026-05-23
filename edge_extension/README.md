# GnzDownload — Extensión v12.7

## Análisis de bugs (v12.6 → v12.7)

### Bug crítico 1: manifest apuntaba al archivo equivocado
- **Síntoma:** Service Worker aparecía como "inactivo" en `edge://extensions`
- **Causa:** `manifest.json` tenía `"service_worker": "background.js"` pero el archivo real es `service_worker.js`
- **Fix:** Corregido a `"service_worker": "service_worker.js"`

### Bug crítico 2: Sin mecanismo de keepalive
- **Síntoma:** El SW se dormía a los 30s sin actividad y dejaba de responder
- **Causa:** MV3 termina el SW automáticamente cuando no hay eventos. No había alarma ni mecanismo para mantenerlo despierto
- **Fix:** Agregado `chrome.alarms` con periodicidad 0.5 min + `checkServerConnection()` en cada disparo

### Bug 3: content_script.js no estaba en el manifest
- **Síntoma:** El ping del content script nunca llegaba al SW
- **Causa:** `manifest.json` solo declaraba `content_media_search.js` y `content_link_capture.js`
- **Fix:** Agregado `content_script.js` como tercer content script

### Bug 4: Sin permiso `alarms`
- **Causa:** `chrome.alarms` requiere el permiso declarado en manifest
- **Fix:** Agregado `"alarms"` a `permissions`

## Plan implementado

### Flujo de keepalive
```
Arranque del SW
    ↓
checkServerConnection() → /ping → ✅/❌
    ↓
chrome.alarms("gnz-keepalive", cada 30s)
    ↓
alarms.onAlarm → checkServerConnection()
    ↓
chrome.runtime.sendMessage("SERVER_STATUS") → popup.js actualiza el dot
```

### Flujo de activación desde página
```
content_script.js (en cada tab)
    ↓
Ping cada 25s → chrome.runtime.sendMessage("CHECK_SERVER")
    ↓
SW despierta y procesa → responde online: true/false
    ↓
Console: "[GnzDownload] ✅ Conectado al gestor"
```

## Logs esperados en consola (SW)
```
[GnzDownload] Service Worker v12.7 cargado ✅
[CHECK_SERVER] Service Worker activo — verificando gestor...
[CHECK_SERVER] ✅ Conectado al gestor (ping OK)
[fetchGestor] Recibido ping del gestor (content_script.js)
```

## Logs esperados en consola (página)
```
[GnzDownload] ✅ Conectado al gestor de descargas
```

## Estructura de archivos
| Archivo | Rol |
|---|---|
| `service_worker.js` | SW principal: red, HLS, keepalive, mensajes |
| `content_script.js` | Ping al SW para mantenerlo activo |
| `content_media_search.js` | Detecta media en el DOM, responde a SCAN_MEDIA_DOM |
| `content_link_capture.js` | Captura links de descarga directa |
| `popup.js` | UI del popup, muestra dot verde/rojo en tiempo real |

## Indicador de estado (dot)
- 🟢 **Verde** (`status-dot online`): gestor conectado y respondiendo en `:8765`
- 🔴 **Rojo** (`status-dot offline`): gestor cerrado o no iniciado
- Se actualiza: al abrir el popup, en cada check periódico y por evento `SERVER_STATUS`
