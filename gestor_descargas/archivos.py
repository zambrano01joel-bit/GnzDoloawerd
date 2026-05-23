from __future__ import annotations

import shutil
import zipfile
from pathlib import Path


def asegurar_directorio(ruta: str | Path) -> Path:
    path = Path(ruta)
    path.mkdir(parents=True, exist_ok=True)
    return path


def nombre_disponible(destino: str | Path) -> Path:
    path = Path(destino)
    if not path.exists():
        return path

    base = path.with_suffix("")
    sufijo = path.suffix
    contador = 1
    while True:
        candidato = Path(f"{base} ({contador}){sufijo}")
        if not candidato.exists():
            return candidato
        contador += 1


def mover_archivo(origen: str | Path, carpeta_destino: str | Path) -> Path:
    carpeta = asegurar_directorio(carpeta_destino)
    destino = nombre_disponible(carpeta / Path(origen).name)
    shutil.move(str(origen), str(destino))
    return destino


def descomprimir_zip(archivo: str | Path, carpeta_destino: str | Path | None = None) -> Path:
    zip_path = Path(archivo)
    destino = asegurar_directorio(carpeta_destino or zip_path.with_suffix(""))
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(destino)
    return destino

