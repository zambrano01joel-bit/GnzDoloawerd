"""
Doloawerd Native Messaging Host
Puente entre la extensión de navegador y el gestor de descargas Python.
Soporta: Chrome, Edge, Brave, Opera, Vivaldi, Chromium y cualquier navegador Chromium.
"""
import sys
import json
import struct
import subprocess
import os
import socket
import time
import threading

# --- Configuración ---
FLASK_PORT = 8765
FLASK_HOST = "localhost"
MAIN_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
# Si está empaquetado como .exe, usar el ejecutable directamente
MAIN_EXE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Doloawerd.exe")

def get_message():
    """Lee un mensaje del navegador desde stdin (protocolo Native Messaging)."""
    raw_length = sys.stdin.buffer.read(4)
    if not raw_length:
        return None
    message_length = struct.unpack("=I", raw_length)[0]
    message = sys.stdin.buffer.read(message_length).decode("utf-8")
    return json.loads(message)

def send_message(message):
    """Envía un mensaje de respuesta al navegador via stdout."""
    encoded = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("=I", len(encoded)))
    sys.stdout.buffer.write(encoded)
    sys.stdout.buffer.flush()

def is_flask_running():
    """Comprueba si el servidor Flask de Doloawerd está activo."""
    try:
        with socket.create_connection((FLASK_HOST, FLASK_PORT), timeout=1):
            return True
    except OSError:
        return False

def launch_doloawerd():
    """Inicia el gestor de descargas de Doloawerd si no está corriendo."""
    if is_flask_running():
        return True  # Ya está activo

    # Intentar lanzar el ejecutable empaquetado primero
    if os.path.exists(MAIN_EXE):
        subprocess.Popen([MAIN_EXE], creationflags=subprocess.CREATE_NO_WINDOW)
    elif os.path.exists(MAIN_SCRIPT):
        subprocess.Popen(
            [sys.executable, MAIN_SCRIPT],
            creationflags=subprocess.CREATE_NO_WINDOW
        )
    else:
        return False

    # Esperar hasta 10 segundos a que Flask arranque
    for _ in range(20):
        time.sleep(0.5)
        if is_flask_running():
            return True

    return False

def forward_to_flask(payload):
    """Reenvía la solicitud de descarga al servidor Flask de Doloawerd."""
    import urllib.request
    import urllib.error

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"http://{FLASK_HOST}:{FLASK_PORT}/api/v1/detect_media",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read())
    except urllib.error.URLError as e:
        return {"status": "error", "message": str(e)}

def main():
    while True:
        msg = get_message()
        if msg is None:
            break

        action = msg.get("action")

        if action == "PING":
            send_message({"status": "pong", "running": is_flask_running()})

        elif action == "LAUNCH":
            ok = launch_doloawerd()
            send_message({"status": "launched" if ok else "error", "running": ok})

        elif action == "DOWNLOAD":
            # Asegurarse de que Doloawerd esté corriendo
            if not is_flask_running():
                ok = launch_doloawerd()
                if not ok:
                    send_message({"status": "error", "message": "No se pudo iniciar Doloawerd"})
                    continue

            result = forward_to_flask(msg.get("payload", {}))
            send_message(result)

        else:
            send_message({"status": "error", "message": f"Acción desconocida: {action}"})

if __name__ == "__main__":
    main()
