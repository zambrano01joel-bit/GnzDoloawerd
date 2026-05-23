"""
register_host.py — Registra el Native Messaging Host de Doloawerd en Windows.
Funciona tanto en modo desarrollo como al ejecutarse desde un instalador.

Uso:
  - Desarrollo: python register_host.py
  - Instalador: ejecutar este script automáticamente durante la instalación.
"""
import os
import sys
import json
import winreg

# ─── Configuración ────────────────────────────────────────────────────────────

HOST_NAME = "com.doloawerd.app"

# Rutas relativas al directorio del script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BAT_PATH   = os.path.join(SCRIPT_DIR, "native_host.bat")
JSON_PATH  = os.path.join(SCRIPT_DIR, f"{HOST_NAME}.json")

# Navegadores Chromium y sus llaves de registro en Windows
CHROMIUM_BROWSERS = {
    "Google Chrome":      r"Software\Google\Chrome\NativeMessagingHosts",
    "Microsoft Edge":     r"Software\Microsoft\Edge\NativeMessagingHosts",
    "Brave":              r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts",
    "Opera":              r"Software\Opera Software\NativeMessagingHosts",
    "Opera GX":           r"Software\Opera Software\Opera GX Stable\NativeMessagingHosts",
    "Vivaldi":            r"Software\Vivaldi\NativeMessagingHosts",
    "Chromium":           r"Software\Chromium\NativeMessagingHosts",
    "Yandex Browser":     r"Software\Yandex\YandexBrowser\NativeMessagingHosts",
}

# ─── Lógica Principal ─────────────────────────────────────────────────────────

def get_extension_id():
    """
    Obtiene el ID de la extensión de Chrome/Edge.
    En desarrollo: el usuario debe ingresarlo.
    En producción: se embebe directamente desde el instalador.
    """
    # Comprueba si se pasó como argumento (el instalador lo pasará automáticamente)
    if len(sys.argv) > 1:
        return sys.argv[1]
    
    print("\n┌─────────────────────────────────────────────────────────────┐")
    print("│         Registro de Native Messaging - Doloawerd            │")
    print("└─────────────────────────────────────────────────────────────┘")
    print("\nPara obtener el ID de la extensión:")
    print("  1. Abre tu navegador y ve a chrome://extensions o edge://extensions")
    print("  2. Activa el 'Modo desarrollador' (esquina superior derecha)")
    print("  3. Busca 'Doloawerd Download Helper' y copia su ID")
    print("     (Tiene el formato: abcdefghijklmnopqrstuvwxyz123456)")
    
    ext_id = input("\n▶ Pega el ID de la extensión aquí: ").strip()
    return ext_id

def write_manifest(extension_id):
    """Genera el archivo .json del host con las rutas y el ID correctos."""
    manifest = {
        "name": HOST_NAME,
        "description": "Doloawerd Download Manager - Native Messaging Host",
        "path": BAT_PATH.replace("\\", "\\\\"),
        "type": "stdio",
        "allowed_origins": [
            f"chrome-extension://{extension_id}/"
        ]
    }
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(f"\n✅ Manifiesto creado en: {JSON_PATH}")

def register_in_registry():
    """Registra el host en el registro de Windows para todos los navegadores Chromium."""
    registered = []
    skipped = []

    for browser_name, reg_path in CHROMIUM_BROWSERS.items():
        try:
            key_path = f"{reg_path}\\{HOST_NAME}"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE) as key:
                winreg.SetValue(key, "", winreg.REG_SZ, JSON_PATH)
            registered.append(browser_name)
        except Exception as e:
            skipped.append(f"{browser_name} ({e})")

    print("\n📝 Registro en Windows:")
    for browser in registered:
        print(f"  ✅ {browser}")
    for browser in skipped:
        print(f"  ⚠️  {browser} — Omitido")

def unregister():
    """Elimina el host del registro de Windows (útil para el desinstalador)."""
    removed = []
    for browser_name, reg_path in CHROMIUM_BROWSERS.items():
        try:
            key_path = f"{reg_path}\\{HOST_NAME}"
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            removed.append(browser_name)
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"  ⚠️  Error eliminando {browser_name}: {e}")
    
    if removed:
        print(f"\n✅ Desregistrado de: {', '.join(removed)}")
    else:
        print("\nℹ️  No había entradas que eliminar.")

def main():
    if "--uninstall" in sys.argv:
        print("Desregistrando Doloawerd Native Messaging Host...")
        unregister()
        return

    extension_id = get_extension_id()

    if not extension_id or len(extension_id) < 10:
        print("\n❌ ID de extensión inválido. Cancelando.")
        sys.exit(1)

    write_manifest(extension_id)
    register_in_registry()

    print("\n🎉 ¡Registro completado!")
    print("   Doloawerd ahora puede ser iniciado automáticamente por la extensión.")
    print("   Recarga la extensión en el navegador para aplicar los cambios.\n")

if __name__ == "__main__":
    main()
