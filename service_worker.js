// GnzDownload Service Worker v1.0

const BACKEND_URL = "http://localhost:8765";
let isManagerOnline = false;
let currentMediaDetections = []; // Almacena medios detectados para el popup
let downloadQueue = []; // Almacena información de la cola de descargas
let activeDownloads = {}; // Almacena información de descargas activas
let currentTabId = null; // Rastrea la pestaña actual para contexto

// --- Mecanismo de Keep-Alive ---

// Función para verificar la conexión con el backend
async function checkServerConnection() {
    console.log("[GnzDownload - SW] Verificando conexión al servidor...");
    try {
        const response = await fetch(`${BACKEND_URL}/api/v1/status`);
        if (response.ok) {
            const data = await response.json();
            isManagerOnline = data.status === "online";
            console.log(`[GnzDownload - SW] Estado del servidor: ${data.status}`);
            // Difunde el estado a otros componentes (popup)
            chrome.runtime.sendMessage({ action: "SERVER_STATUS", payload: { online: isManagerOnline, message: data.message } });
            if (data.activeDownloads) activeDownloads = data.activeDownloads;
        } else {
            isManagerOnline = false;
            console.error(`[GnzDownload - SW] Falló la verificación del servidor: ${response.status} ${response.statusText}`);
            chrome.runtime.sendMessage({ action: "SERVER_STATUS", payload: { online: false, message: `HTTP Error: ${response.status}` } });
        }
    } catch (error) {
        isManagerOnline = false;
        console.error("[GnzDownload - SW] Falló la verificación del servidor (error de red):", error);
        chrome.runtime.sendMessage({ action: "SERVER_STATUS", payload: { online: false, message: "Network Error" } });
    }
}

// Configura una alarma para verificaciones periódicas (ej. cada 30 segundos)
chrome.alarms.create("gnz-keepalive", { periodInMinutes: 0.5 });

// Escucha eventos de alarma
chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === "gnz-keepalive") {
        checkServerConnection();
    }
});

// Configuración inicial al instalar o actualizar la extensión
chrome.runtime.onInstalled.addListener(() => {
    console.log("[GnzDownload - SW] Service Worker instalado/actualizado.");
    checkServerConnection();
    configureNetRequestRules(); // Aplica las reglas iniciales de declarativeNetRequest
});

// Asegura que la verificación de conexión se ejecute al inicio del service worker
checkServerConnection();

console.log("[GnzDownload - SW] Service Worker v1.0 cargado.");

// --- Manejo de Mensajes (Placeholder) ---
// El listener de mensajes se implementará a continuación.
// chrome.runtime.onMessage.addListener((message, sender, sendResponse) => { /* ... */ });
