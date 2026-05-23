from __future__ import annotations

from ftplib import FTP
import time
from pathlib import Path
from urllib.parse import urlparse, unquote


def descargar_ftp(url: str, destino: str | Path, callback=None, pausa=None, cancelado=None) -> int:
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        raise ValueError("URL FTP invalida")

    archivo_remoto = unquote(parsed.path)
    destino = Path(destino)
    total = 0

    with FTP(host, timeout=30) as ftp:
        ftp.login(parsed.username or "anonymous", parsed.password or "anonymous@")
        ftp.voidcmd("TYPE I")
        tamano = ftp.size(archivo_remoto) or 0

        with destino.open("wb") as fh:
            def escribir(chunk: bytes) -> None:
                nonlocal total
                if cancelado and cancelado.is_set():
                    raise RuntimeError("Descarga cancelada")
                while pausa and pausa.is_set():
                    if cancelado and cancelado.is_set():
                        raise RuntimeError("Descarga cancelada")
                    time.sleep(0.2)
                fh.write(chunk)
                total += len(chunk)
                if callback:
                    callback(total, tamano)

            ftp.retrbinary(f"RETR {archivo_remoto}", escribir, blocksize=64 * 1024)

    return total
