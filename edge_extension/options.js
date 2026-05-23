// GnzDownload Options Script

const STORAGE_KEY_SETTINGS = 'settings';
const BACKEND_URL = "http://localhost:8765"; // Asegúrate que coincida con el SW

// Elementos del DOM
const generalTabBtn = document.querySelector('.tab-button[data-tab="tab-general"]');
const aiTabBtn = document.querySelector('.tab-button[data-tab="tab-ai"]');
const downloadTabBtn = document.querySelector('.tab-button[data-tab="tab-download"]');
const rulesTabBtn = document.querySelector('.tab-button[data-tab="tab-rules"]');

const generalTabContent = document.getElementById('tab-general');
const aiTabContent = document.getElementById('tab-ai');
const downloadTabContent = document.getElementById('tab-download');
const rulesTabContent = document.getElementById('tab-rules');

const enableDeepSearchCheckbox = document.getElementById('enableDeepSearch');
const enableAutoScanCheckbox = document.getElementById('enableAutoScan');

const claudeApiKeyInput = document.getElementById('claudeApiKey');
const claudeModelInput = document.getElementById('claudeModel');
const groqApiKeyInput = document.getElementById('groqApiKey');
const groqModelInput = document.getElementById('groqModel');
const ollamaEndpointInput = document.getElementById('ollamaEndpoint');
const ollamaModelInput = document.getElementById('ollamaModel');

const defaultDownloadPathInput = document.getElementById('defaultDownloadPath');
const outputFormatSelect = document.getElementById('outputFormat');
const filenameConventionInput = document.getElementById('filenameConvention');

const customRulesTextarea = document.getElementById('customRules');

const resetDefaultsBtn = document.getElementById('reset-defaults-btn');
const saveSettingsBtn = document.getElementById('save-settings-btn');
const messagesArea = document.getElementById('messages-area');

let currentSettings = {}; // Almacena la configuración actual que se está editando

// --- Inicialización ---
document.addEventListener('DOMContentLoaded', () => {
    console.log("[GnzDownload - Options] Script de Opciones cargado.");
    loadSettings();
    setupEventListeners();
    setupTabbedInterface();
});

function loadSettings() {
    // Carga la configuración de chrome.storage primero
    chrome.storage.local.get([STORAGE_KEY_SETTINGS], async (result) => {
        const storedSettings = result[STORAGE_KEY_SETTINGS] || {};
        console.log("[GnzDownload - Options] Cargado desde chrome.storage:", storedSettings);
        
        // Carga la configuración del backend para sincronizar/sobrescribir
        try {
            const backendResponse = await fetch(`${BACKEND_URL}/api/v1/settings`);
            if (backendResponse.ok) {
                const backendData = await backendResponse.json();
                if (backendData.status === "success" && backendData.data) {
                    console.log("[GnzDownload - Options] Cargado desde backend:", backendData.data);
                    // Fusiona: la config del backend puede sobrescribir la de storage local
                    currentSettings = { ...storedSettings, ...backendData.data };
                } else {
                    console.warn("[GnzDownload - Options] Backend devolvió estado de error para configuración:", backendData.message);
                    currentSettings = storedSettings; // Usa storage local como fallback
                }
            } else {
                console.warn("[GnzDownload - Options] No se pudo obtener la configuración del backend. Usando almacenamiento local solamente.");
                currentSettings = storedSettings;
            }
        } catch (error) {
            console.warn("[GnzDownload - Options] Error al obtener la configuración del backend:", error);
            currentSettings = storedSettings; // Fallback a local storage en caso de error de red
        }

        applySettingsToForm(currentSettings);
    });
}

function applySettingsToForm(settings) {
    // General
    enableDeepSearchCheckbox.checked = settings.enableDeepSearch ?? true;
    enableAutoScanCheckbox.checked = settings.enableAutoScan ?? true;

    // AI
    claudeApiKeyInput.value = settings.claudeApiKey || '';
    claudeModelInput.value = settings.claudeModel || 'claude-3-opus-20240229';
    groqApiKeyInput.value = settings.groqApiKey || '';
    groqModelInput.value = settings.groqModel || 'mixtral-8x7b-32768';
    ollamaEndpointInput.value = settings.ollamaEndpoint || 'http://localhost:11434/api';
    ollamaModelInput.value = settings.ollamaModel || 'llama3';

    // Download
    defaultDownloadPathInput.value = settings.defaultDownloadPath || '';
    outputFormatSelect.value = settings.outputFormat || 'mp4';
    filenameConventionInput.value = settings.filenameConvention || '{title} - {type}';

    // Custom Rules
    customRulesTextarea.value = settings.customRules ? JSON.stringify(settings.customRules, null, 2) : '';
}

function setupEventListeners() {
    saveSettingsBtn.addEventListener('click', saveSettings);
    resetDefaultsBtn.addEventListener('click', resetToDefaults);
}

async function saveSettings() {
    const newSettings = {
        enableDeepSearch: enableDeepSearchCheckbox.checked,
        enableAutoScan: enableAutoScanCheckbox.checked,
        claudeApiKey: claudeApiKeyInput.value,
        claudeModel: claudeModelInput.value,
        groqApiKey: groqApiKeyInput.value,
        groqModel: groqModelInput.value,
        ollamaEndpoint: ollamaEndpointInput.value,
        ollamaModel: ollamaModelInput.value,
        defaultDownloadPath: defaultDownloadPathInput.value,
        outputFormat: outputFormatSelect.value,
        filenameConvention: filenameConventionInput.value,
        customRules: null // Inicializar
    };

    // Parsear textarea de custom rules
    try {
        if (customRulesTextarea.value.trim()) {
            newSettings.customRules = JSON.parse(customRulesTextarea.value);
        } else {
            newSettings.customRules = []; // Asegurar que sea un array si está vacío
        }
    } catch (error) {
        showFormMessage('error', 'JSON inválido en Reglas Personalizadas. Configuración no guardada.');
        console.error("[GnzDownload - Options] JSON inválido en customRules:", error);
        return; // Evitar guardar si el JSON es inválido
    }

    // Actualiza el objeto currentSettings antes de guardar
    currentSettings = newSettings;

    // Guardar en chrome.storage
    await chrome.storage.local.set({ [STORAGE_KEY_SETTINGS]: newSettings });
    console.log("[GnzDownload - Options] Configuración guardada en chrome.storage:", newSettings);

    // Sincronizar con el backend
    try {
        const response = await fetch(`${BACKEND_URL}/api/v1/settings`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ settings: newSettings })
        });
        if (response.ok) {
            const data = await response.json();
            if (data.status === "success") {
                showFormMessage('success', '¡Configuración guardada con éxito!');
            } else {
                throw new Error(data.message || 'El backend falló al guardar la configuración.');
            }
        } else {
            throw new Error(`HTTP Error: ${response.status}`);
        }
    } catch (error) {
        console.error("[GnzDownload - Options] Error al sincronizar configuración con el backend:", error);
        showFormMessage('error', `Fallo al sincronizar con el backend: ${error.message}. Configuración guardada localmente.`);
    }
}

function resetToDefaults() {
    // Definir objeto de configuración por defecto
    const defaultSettings = {
        enableDeepSearch: true,
        enableAutoScan: true,
        claudeApiKey: '',
        claudeModel: 'claude-3-opus-20240229',
        groqApiKey: '',
        groqModel: 'mixtral-8x7b-32768',
        ollamaEndpoint: 'http://localhost:11434/api',
        ollamaModel: 'llama3',
        defaultDownloadPath: '',
        outputFormat: 'mp4',
        filenameConvention: '{title} - {type}',
        customRules: []
    };
    
    currentSettings = defaultSettings; // Actualiza el objeto de configuración actual
    applySettingsToForm(defaultSettings);
    showFormMessage('info', 'Configuración restablecida a valores por defecto. Haz clic en "Guardar Configuración" para aplicar.');
    console.log("[GnzDownload - Options] Configuración restablecida a valores por defecto.");
}

function showFormMessage(type, text) {
    messagesArea.innerHTML = `<div class="message ${type}">${text}</div>`;
    setTimeout(() => { messagesArea.innerHTML = ''; }, 5000);
}

// --- Lógica de Interfaz de Pestañas ---
function setupTabbedInterface() {
    const tabButtons = document.querySelectorAll('.tab-button');
    const tabContents = document.querySelectorAll('.tab-content');

    tabButtons.forEach(button => {
        button.addEventListener('click', () => {
            tabButtons.forEach(btn => btn.classList.remove('active'));
            button.classList.add('active');
            
            tabContents.forEach(content => content.classList.remove('active'));
            document.getElementById(button.dataset.tab).classList.add('active');
        });
    });
}
