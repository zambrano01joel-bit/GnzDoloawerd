import os
import hashlib
import zipfile
from pathlib import Path

# Intentar importar rarfile, si no está disponible la verificación de RAR será limitada
try:
    import rarfile
except ImportError:
    rarfile = None

def calcular_hash(file_path: str, algo: str = "sha256") -> str:
    """Calcula el hash de un archivo para verificar integridad de datos."""
    hash_obj = hashlib.new(algo)
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_obj.update(chunk)
        return hash_obj.hexdigest()
    except Exception:
        return ""

def verificar_integridad(file_path: str) -> tuple[bool, str]:
    """
    Verifica si un archivo está corrupto.
    Soporta: .zip, .rar (si rarfile está instalado), .mp4, .mkv (chequeo básico)
    Retorna: (es_valido, mensaje_error)
    """
    path = Path(file_path)
    if not path.exists():
        return False, "El archivo no existe."
    
    if path.stat().st_size == 0:
        return False, "El archivo está vacío (0 bytes)."

    ext = path.suffix.lower()

    try:
        # --- VERIFICACIÓN DE ZIP ---
        if ext == ".zip":
            with zipfile.ZipFile(path, 'r') as z:
                corrupto = z.testzip()
                if corrupto:
                    return False, f"ZIP corrupto en: {corrupto}"
            return True, "ZIP íntegro."

        # --- VERIFICACIÓN DE RAR ---
        elif ext == ".rar":
            if not rarfile:
                return True, "RAR detectado (Instala 'rarfile' para verificar integridad)."
            try:
                with rarfile.RarFile(path, 'r') as r:
                    r.testrar()
                return True, "RAR íntegro."
            except Exception as e:
                return False, f"RAR corrupto: {str(e)}"

        # --- VERIFICACIÓN DE VIDEOS (Básico) ---
        elif ext in (".mp4", ".mkv", ".avi", ".mov"):
            with open(path, "rb") as f:
                header = f.read(100)
                if len(header) < 10:
                    return False, "Encabezado de video demasiado corto."
            return True, "Video parece válido."

        return True, "Formato verificado (OK)."

    except Exception as e:
        return False, f"Error de lectura: {str(e)}"
