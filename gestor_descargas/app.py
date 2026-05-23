from __future__ import annotations

from pathlib import Path

from .gestor import GestorDescargas
from .ui import InterfazAvanzada
from .captura import ServidorNavegador # Importar ServidorNavegador

try:
    import customtkinter as ctk
except Exception:
    ctk = None
    import tkinter as tk
import threading # Importar threading

def main() -> None:
    base = Path(__file__).resolve().parent
    gestor = GestorDescargas(
        carpeta_descargas=base / "descargas",
        historial_path=base / "historial.json",
        max_simultaneas=3,
    )

    # Iniciar el servidor Flask en un hilo separado
    servidor = ServidorNavegador(gestor)
    if servidor.disponible:
        threading.Thread(target=servidor.iniciar, daemon=True).start()
    else:
        print("Advertencia: Servidor HTTP para navegador no disponible (Flask no encontrado).")

    if ctk:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        root = ctk.CTk()
    else:
        root = tk.Tk()
    InterfazAvanzada(root, gestor)
    root.mainloop()


if __name__ == "__main__":
    main()
