from __future__ import annotations

import asyncio
import json
import logging # Added this line
import math
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Event, Lock
from typing import Callable
from urllib.parse import quote, unquote, urlparse
from urllib.request import Request, urlopen

from .archivos import asegurar_directorio, nombre_disponible
from .ftp import descargar_ftp
from .integridad import calcular_hash, verificar_integridad
from .extractor import _ua

logger = logging.getLogger(__name__) # Added this line

try:
    import aiohttp
except Exception:
    aiohttp = None


ESTADOS_FINALES = {"Completada", "Error", "Cancelada"}
ESTADOS_SESION = {"En cola", "Descargando", "Pausada", "Error"}
ACCIONES_CONFLICTO = {"reemplazar", "renombrar", "omitir"}


@dataclass
class Descarga:
    id: str
    url: str
    destino: str
    nombre: str
    estado: str = "En cola"
    total: int = 0
    descargado: int = 0
    velocidad: float = 0.0
    progreso: float = 0.0
    hash_sha256: str = ""
    error: str = ""
    error_integridad: str = ""
    creado: float = field(default_factory=time.time)
    terminado: float | None = None
    bytes_resumidos: int = 0   # bytes ya escritos al disco antes de esta sesión
    embed_url: str = ""       # URL original de la página para re-resolver si el link directo expira
    referer: str = ""
    reintentos_resolver: int = 0  # Para evitar bucles infinitos de re-resolución
    headers: dict = field(default_factory=dict)
    is_live: bool = False


class GestorDescargas:
    def __init__(
        self,
        carpeta_descargas: str | Path = "descargas",
        historial_path: str | Path = "historial.json",
        sesion_path: str | Path | None = None,
        max_simultaneas: int = 3,
    ) -> None:
        self.carpeta_descargas = asegurar_directorio(carpeta_descargas)
        self.historial_path = Path(historial_path)
        self.sesion_path = Path(sesion_path) if sesion_path else self.historial_path.with_name("sesion.json")
        self.config_path = self.historial_path.with_name("config.json")
        self.max_simultaneas = max_simultaneas
        self.segmentos = 6
        self.limite_kbps = 0
        self.ai_provider = "claude"
        self.claude_api_key = ""
        self.ollama_url = "http://localhost:11434/api/generate"
        self.ollama_model = "llama3"
        self.groq_api_key = ""
        self.groq_model = "llama-3.1-8b-instant"
        self.fichier_api_key = ""
        self.acortadores_personalizados: list[str] = []
        self._cargar_config()
        self.descargas: dict[str, Descarga] = {}
        self.historial: list[dict] = self._cargar_historial()
        self._pausas: dict[str, Event] = {}
        self._cancelados: dict[str, Event] = {}
        self._lock = Lock()
        self._referers: dict[str, str] = {}   # url → referer para HLS/streams
        self._executor = ThreadPoolExecutor(max_workers=max_simultaneas)
        self._listeners: list[Callable[[Descarga], None]] = []
        self.resolver_conflicto: Callable[[Path], str] | None = None
        self._restaurar_sesion()

    def _es_m3u8(self, url: str) -> bool:
        return ".m3u8" in url.lower().split("?")[0]

    def _agregar_m3u8(self, url: str, referer: str = "", headers: dict | None = None,
                      is_live: bool = False, nombre_real: str | None = None,
                      carpeta: str | Path | None = None) -> Descarga | None:
        """Encola una descarga de stream HLS usando el motor yt-dlp."""
        return self._agregar_ytdlp(
            url,
            carpeta=carpeta,
            referer=referer,
            headers=headers,
            is_live=is_live,
            nombre_real=nombre_real,
        )

    def agregar_listener(self, callback: Callable[[Descarga], None]) -> None:
        self._listeners.append(callback)

    def notificar(self, descarga: Descarga) -> None:
        for callback in self._listeners:
            callback(descarga)

    def agregar(self, url: str, carpeta: str | Path | None = None,
                nombre_real: str | None = None,
                referer: str | None = None,
                use_deep_scan: bool = False,
                audio_only: bool = False,
                headers: dict | None = None) -> Descarga | None:
        url = url.strip()

        # --- Detección y Salto de Acortadores ---
        from .shortlink_resolver import is_shortlink, bypass_shortlink
        if is_shortlink(url, self.acortadores_personalizados):
            try:
                # Intentamos saltar el acortador
                resolved_url = bypass_shortlink(url, self.acortadores_personalizados)
                if resolved_url != url:
                    print(f"[Gestor] Acortador saltado con éxito: {url} -> {resolved_url}")
                    url = resolved_url
            except Exception as e:
                print(f"[Gestor] Error al intentar saltar acortador: {e}")

        # Bypass de extracción para documentos conocidos (Soporte extendido para Scribd)
        es_doc = re.search(r'\.(pdf|docx|doc|zip|rar|7z|txt|xls|xlsx)(\?.*)?$', url, re.IGNORECASE) or \
                 re.search(r'-(pdf|docx|doc|txt)$', url, re.IGNORECASE) or \
                 (nombre_real and re.search(r'\.(pdf|docx|doc|zip|rar|7z|txt|xls|xlsx)$', nombre_real, re.IGNORECASE))
        # Bypass para archivos de MEGA (están cifrados y no se escanean con yt-dlp ni requests)
        if "mega.nz" in url or url.startswith("!"):
            if referer: self._referers[url] = referer
            nombre = nombre_real or self._nombre_desde_url(url)
            # Mega no tiene el nombre real en la URL, pondremos uno temporal
            if nombre == "mega.nz" or nombre == "file":
                nombre = f"Mega_Download_{str(time.time())[-5:]}"
            return self._crear_descarga(url, carpeta or self.carpeta_descargas, nombre=nombre, headers=headers)
            
        if "scribd.com/document" in url:
            if referer: self._referers[url] = referer
            # Asegurar que el nombre tenga extensión .pdf si no la tiene
            nombre = nombre_real or self._nombre_desde_url(url)
            if not nombre.lower().endswith('.pdf'):
                nombre += '.pdf'
            return self._crear_descarga(url, carpeta or self.carpeta_descargas, nombre=nombre, headers=headers)
        
        if es_doc:
            if referer: self._referers[url] = referer
            return self._crear_descarga(url, carpeta or self.carpeta_descargas, nombre=nombre_real, headers=headers)

        if self._es_newsophon(url):
            return self._agregar_newsophon_progresivo(url, carpeta)
        if self._es_animeflv(url):
            return self._agregar_animeflv(url, carpeta)
        if self._es_1fichier(url):
            if referer:
                self._referers[url] = referer
            nombre = nombre_real or self._nombre_desde_url(url)
            if Path(nombre).suffix == "":
                nombre += ".bin"
            return self._crear_descarga(url, carpeta or self.carpeta_descargas, nombre=nombre, headers=headers)

        # YouTube, Twitter, Instagram, etc. → descarga directa con yt-dlp
        try:
            from .extractor import _es_sitio_ytdlp
            if _es_sitio_ytdlp(url):
                return self._agregar_ytdlp(url, carpeta, referer, audio_only=audio_only, nombre_real=nombre_real, headers=headers)
        except Exception:
            pass 

        # Resolver URL real usando extractor.py (JS unpacker, yt-dlp, AnimeFLV, etc.)
        try:
            from .extractor import resolver_url, deep_scan
            
            if use_deep_scan:
                streams = deep_scan(url, referer or "")
            else:
                try:
                    streams = resolver_url(url, referer or "", headers=headers)
                except RuntimeError as e:
                    if "anti-bots" in str(e) or "StreamTape" in str(e):
                        raise e
                    streams = []
                
            if not streams:
                # Fallback automático a deep_scan si resolver_url no encontró nada
                # (o falló con RuntimeError) and parece ser una página web.
                streams = deep_scan(url, referer or "")
            
            if streams:
                # Caso especial: Newsophon u otros que devuelven múltiples archivos
                primero = None
                for s in streams:
                    url_real = s["url"]
                    nom_real = nombre_real or s.get("nombre") or s.get("titulo") or None
                    ref_real = s.get("referer") or referer or ""
                    hdr_real = s.get("headers") or headers or {}
                    
                    # Soporte para subcarpetas (ej. Newsophon)
                    destino_base = Path(carpeta or self.carpeta_descargas)
                    subcarpeta = s.get("carpeta")
                    if subcarpeta:
                        destino_base = destino_base / subcarpeta
                    
                    d = None
                    # Detectar m3u8 o mpd (HLS/DASH)
                    ext_low = s.get("ext", "").lower()
                    es_en_vivo = s.get("is_live", False)
                    
                    if self._es_m3u8(url_real) or ext_low == "m3u8" or s.get("formato_id") == "hls":
                        d = self._agregar_m3u8(
                            url_real,
                            referer=ref_real,
                            headers=hdr_real,
                            is_live=es_en_vivo,
                            nombre_real=nom_real,
                            carpeta=destino_base,
                        )
                    elif ext_low == "mpd" or s.get("formato_id") == "dash":
                        # Por ahora usamos ytdlp para MPD
                        d = self._agregar_ytdlp(url_real, carpeta, ref_real, headers=hdr_real, is_live=es_en_vivo)
                    else:
                        if ref_real:
                            self._referers[url_real] = ref_real
                        d = self._crear_descarga(url_real, destino_base, nombre=nom_real, headers=hdr_real)
                    
                    if d:
                        d.embed_url = s.get("embed_url") or url
                        d.referer = ref_real or url
                        d.is_live = es_en_vivo
                    
                    if not primero: primero = d
                return primero
        except RuntimeError as e:
            # Error explícito del extractor
            import uuid, time
            d = Descarga(id=str(uuid.uuid4()), url=url,
                         destino=str(Path(carpeta or self.carpeta_descargas) / "error"),
                         nombre=self._nombre_desde_url(url),
                         estado="Error", error=str(e), creado=time.time(), headers=headers or {})
            self.descargas[d.id] = d
            self._pausas[d.id]     = Event()
            self._cancelados[d.id] = Event()
            self.notificar(d)
            return d
        except Exception:
            pass

        # Fallback: m3u8 directo
        try:
            if self._es_m3u8(url):
                return self._agregar_m3u8(url, referer or "", headers=headers)
        except Exception:
            pass

        # Fallback final: descarga directa
        if referer:
            self._referers[url] = referer
        return self._crear_descarga(url, carpeta or self.carpeta_descargas,
                                    nombre=nombre_real, headers=headers)

    def _agregar_ytdlp(self, url: str, carpeta: str | Path | None = None,
                       referer: str | None = None, audio_only: bool = False,
                       nombre_real: str | None = None,
                       headers: dict | None = None,
                       is_live: bool = False) -> Descarga | None:
        """Descarga con yt-dlp en un thread propio (YouTube, Vimeo, Twitter, etc.)"""
        # Si el referer está vacío y es un servidor de stream conocido, usar referer de AnimeFLV como fallback
        if not referer:
            if "hglamioz.com" in url or "streamwish" in url or "strwish" in url:
                referer = "https://www.animeflv.net/"
        
        import uuid, time
        from pathlib import Path
        from threading import Event

        carpeta_dest = Path(carpeta or self.carpeta_descargas)
        carpeta_dest.mkdir(parents=True, exist_ok=True)

        # Nombre real si se proporciona, si no provisional
        did = str(uuid.uuid4())
        nombre = nombre_real if nombre_real else "Descargando con yt-dlp..."
        # Si no tiene extensión y sabemos que es audio, se la ponemos para que el tipo sea correcto
        if "." not in nombre:
            if audio_only: nombre += ".mp3"
            else: nombre += ".mp4"
            
        destino = str(carpeta_dest / nombre)

        d = Descarga(id=did, url=url, destino=destino,
                     nombre=nombre, estado="En cola",
                     creado=time.time(), headers=headers or {},
                     is_live=is_live)
        self._pausas[did]     = Event()
        self._cancelados[did] = Event()
        self.descargas[did]   = d
        self.notificar(d)

        import threading
        threading.Thread(
            target=self._ejecutar_ytdlp,
            args=(d, url, str(carpeta_dest), referer or "", audio_only),
            daemon=True
        ).start()
        return d

    def _ejecutar_ytdlp(self, descarga: Descarga, url: str,
                         destino_dir: str, referer: str, audio_only: bool = False) -> None:
        import time
        from pathlib import Path
        from .extractor import descargar_con_ytdlp

        descarga.estado = "En Vivo" if descarga.is_live else "Descargando"
        self.notificar(descarga)

        def progreso(descargado, total):
            descarga.descargado = descargado
            descarga.total      = total
            if not descarga.is_live:
                descarga.progreso = (descargado / total * 100) if total else 0
            else:
                descarga.progreso = 0 # No hay progreso porcentual en vivo
            self.notificar(descarga)

        def set_title(title):
            if title and ("yt-dlp" in descarga.nombre or not descarga.nombre or descarga.nombre.startswith("uuid")):
                descarga.nombre = title
                # Forzar actualización de destino con el nuevo nombre
                descarga.destino = str(Path(destino_dir) / title)
                self.notificar(descarga)

        resultado = descargar_con_ytdlp(
            url, destino_dir, referer,
            progreso_cb=progreso,
            cancelado_event=self._cancelados.get(descarga.id),
            audio_only=audio_only,
            titulo_cb=set_title,
            nombre_fijo=descarga.nombre if descarga.nombre != "Descargando con yt-dlp..." else None,
            headers=descarga.headers
        )

        if resultado["ok"]:
            ruta = Path(resultado["ruta"])
            descarga.destino    = str(ruta)
            descarga.nombre     = ruta.name
            descarga.descargado = ruta.stat().st_size
            descarga.total      = descarga.descargado
            descarga.progreso   = 100.0
            self._finalizar_exito(descarga, str(ruta))
        else:
            # Caso especial para vivos: si se canceló pero descargamos algo, lo damos por bueno (grabación terminada)
            if descarga.is_live and self._cancelados.get(descarga.id).is_set() and descarga.descargado > 0:
                descarga.estado = "Completada"
                descarga.terminado = time.time()
                descarga.progreso = 100.0
                # Intentar encontrar el archivo que quedó a medias
                for f in Path(destino_dir).glob(f"{Path(descarga.destino).stem}*"):
                    if f.suffix.lower() in (".mp4", ".mp3", ".mkv", ".webm"):
                        descarga.destino = str(f)
                        descarga.nombre = f.name
                        descarga.descargado = f.stat().st_size
                        break
            else:
                descarga.estado    = "Error"
                descarga.error     = resultado["error"]
                descarga.terminado = time.time()

        self._guardar_en_historial(descarga)
        self.guardar_sesion()
        self.notificar(descarga)

    def agregar_lote(self, urls: list[str], carpeta: str | Path | None = None,
                     referer: str | None = None) -> list[Descarga]:
        descargas: list[Descarga] = []
        vistos: set[str] = set()
        for url in urls:
            url = url.strip()
            if not url or url in vistos:
                continue
            vistos.add(url)
            descarga = self.agregar(url, carpeta, referer=referer)
            if descarga:
                descargas.append(descarga)
        return descargas

    def _crear_descarga(
        self,
        url: str,
        carpeta: str | Path,
        nombre: str | None = None,
        total: int = 0,
        destino: str | Path | None = None,
        descarga_id: str | None = None,
        headers: dict | None = None,
    ) -> Descarga | None:
        nombre = nombre or self._nombre_desde_url(url)
        if destino:
            destino = Path(destino)
            destino.parent.mkdir(parents=True, exist_ok=True)
        else:
            destino_dir = asegurar_directorio(carpeta)
            destino = self._resolver_destino_conflicto(destino_dir / self._nombre_seguro(nombre))
            if destino is None:
                return None
        descarga = Descarga(descarga_id or str(uuid.uuid4()), url.strip(), str(destino), destino.name, total=total, headers=headers or {})
        self.descargas[descarga.id] = descarga
        self._pausas[descarga.id] = Event()
        self._cancelados[descarga.id] = Event()
        self.notificar(descarga)
        self.guardar_sesion()
        self._executor.submit(self._ejecutar_descarga, descarga.id)
        return descarga

    def reintentar(self, item: Descarga | dict) -> Descarga:
        data = asdict(item) if isinstance(item, Descarga) else dict(item)
        destino = data.get("destino") or str(Path(self.carpeta_descargas) / self._nombre_seguro(data.get("nombre") or self._nombre_desde_url(data.get("url", ""))))
        descarga_id = str(data.get("id") or uuid.uuid4())
        if descarga_id in self.descargas:
            anterior = self.descargas[descarga_id]
            if anterior.estado not in ESTADOS_FINALES:
                self.cancelar(descarga_id)
            self.descargas.pop(descarga_id, None)
        descarga = Descarga(
            id=descarga_id,
            url=str(data.get("url") or "").strip(),
            destino=str(destino),
            nombre=str(data.get("nombre") or Path(destino).name),
            estado="En cola",
            total=int(data.get("total") or 0),
            descargado=int(data.get("descargado") or 0),
            progreso=float(data.get("progreso") or 0),
            hash_sha256=str(data.get("hash_sha256") or ""),
            error="",
            creado=float(data.get("creado") or time.time()),
            terminado=None,
            bytes_resumidos=int(data.get("bytes_resumidos") or 0),
            embed_url=str(data.get("embed_url") or ""),
            referer=str(data.get("referer") or ""),
            reintentos_resolver=int(data.get("reintentos_resolver") or 0),
        )
        self._sincronizar_estado_archivo(descarga)
        if descarga.estado == "Completada":
            self.descargas[descarga.id] = descarga
            self._guardar_en_historial(descarga)
            self.notificar(descarga)
            self.guardar_sesion()
            return descarga
        self.descargas[descarga.id] = descarga
        self._pausas[descarga.id] = Event()
        self._cancelados[descarga.id] = Event()
        self.historial = [x for x in self.historial if str(x.get("id")) != descarga.id]
        self.notificar(descarga)
        self.guardar_sesion()
        self._executor.submit(self._ejecutar_descarga, descarga.id)
        return descarga

    def pausar(self, descarga_id: str) -> None:
        if descarga_id in self._pausas:
            self._pausas[descarga_id].set()
            descarga = self.descargas.get(descarga_id)
            if descarga and descarga.estado in ("Descargando", "En cola"):
                descarga.estado = "Pausada"
            self.notificar(descarga)

    def reanudar(self, descarga_id: str) -> None:
        evento = self._pausas.get(descarga_id)
        descarga = self.descargas.get(descarga_id)
        if evento and descarga and descarga.estado == "Pausada":
            evento.clear()
            descarga.estado = "Descargando"
            self.notificar(descarga)

    def cancelar(self, descarga_id: str) -> None:
        evento = self._cancelados.get(descarga_id)
        descarga = self.descargas.get(descarga_id)
        if evento and descarga and descarga.estado not in ESTADOS_FINALES:
            evento.set()
            descarga.estado = "Cancelada"
            descarga.terminado = time.time()
            self._guardar_en_historial(descarga)
            self.guardar_sesion()
            self.notificar(descarga)

    def establecer_limite(self, kbps: int) -> None:
        self.limite_kbps = max(0, int(kbps))

    def _finalizar_exito(self, descarga: Descarga, ruta_archivo: str) -> None:
        """Centraliza el fin de descarga exitosa e incluye chequeo de integridad."""
        descarga.estado = "Completada"
        descarga.terminado = time.time()
        
        # Calcular hash si no existe
        if not descarga.hash_sha256 and Path(ruta_archivo).exists():
            descarga.hash_sha256 = calcular_hash(ruta_archivo)
            
        # Verificar integridad estructural (ZIP, RAR, etc)
        valido, msg = verificar_integridad(ruta_archivo)
        if not valido:
            descarga.error_integridad = msg
            logger.warning(f"[Gestor] Integridad fallida para {descarga.nombre}: {msg}")
        else:
            descarga.error_integridad = ""

    def _bytes_en_disco(self, destino: str) -> int:
        """Retorna cuántos bytes válidos hay en el archivo parcial en disco."""
        try:
            return Path(destino).stat().st_size
        except (FileNotFoundError, OSError):
            return 0

    def _sincronizar_estado_archivo(self, descarga: Descarga) -> None:
        """Actualiza estado/progreso según el tamaño real del archivo en disco."""
        bytes_disco = self._bytes_en_disco(descarga.destino)
        if descarga.total > 0 and bytes_disco >= descarga.total:
            descarga.descargado = bytes_disco
            descarga.progreso = 100.0
            self._finalizar_exito(descarga, descarga.destino)
            return

        descarga.descargado = bytes_disco
        descarga.bytes_resumidos = bytes_disco
        descarga.progreso = (bytes_disco / descarga.total * 100) if descarga.total else 0.0
        if descarga.estado == "Completada" and bytes_disco < descarga.total:
            descarga.estado = "En cola" if bytes_disco > 0 else "Pausada"
        elif descarga.estado == "Descargando":
            descarga.estado = "Pausada"

    def reparar_descarga(self, descarga_id: str) -> bool:
        """Intenta reparar una descarga corrupta truncando el final y re-encolando."""
        if descarga_id not in self.descargas: return False
        descarga = self.descargas[descarga_id]
        path = Path(descarga.destino)
        if not path.exists(): return False
        
        try:
            size = path.stat().st_size
            # Retroceder un 5% o al menos 2MB para asegurar que sobrepasamos el sector dañado
            retroceso = max(2 * 1024 * 1024, int(size * 0.05))
            nuevo_tam = max(0, size - retroceso)
            
            with open(path, "r+b") as f:
                f.truncate(nuevo_tam)
            
            descarga.descargado = nuevo_tam
            descarga.estado = "En cola"
            descarga.error_integridad = ""
            descarga.progreso = (nuevo_tam / descarga.total * 100) if descarga.total else 0
            
            logger.info(f"[Gestor] Reparación iniciada para {descarga.nombre}. Truncado a {nuevo_tam} bytes.")
            self.notificar(descarga)
            self.guardar_sesion()
            return True
        except Exception as e:
            logger.error(f"Error reparando descarga {descarga_id}: {e}")
            return False

    def _ejecutar_descarga(self, descarga_id: str) -> None:
        descarga = self.descargas[descarga_id]
        url_low = descarga.url.lower()
        es_torrent = url_low.startswith("magnet:") or url_low.split("?")[0].endswith(".torrent")

        # --- Resume: detectar bytes ya descargados en disco (solo para HTTP/FTP) ---
        if not es_torrent:
            # Siempre sincronizar con el tamaño real en disco para permitir reanudación
            bytes_en_disco = self._bytes_en_disco(descarga.destino)
            if bytes_en_disco > 0:
                # Si el archivo ya existe y es menor al total, reanudamos
                if descarga.total > 0 and bytes_en_disco < descarga.total:
                    descarga.bytes_resumidos = bytes_en_disco
                    descarga.descargado = bytes_en_disco
                    descarga.progreso = (bytes_en_disco / descarga.total * 100)
                    logger.info(f"[Gestor] Reanudando {descarga.nombre} desde {bytes_en_disco} bytes.")
                elif descarga.total > 0 and bytes_en_disco >= descarga.total:
                    # Ya está completo en disco
                    self._finalizar_exito(descarga, descarga.destino)
                    self._guardar_en_historial(descarga)
                    self.guardar_sesion()
                    self.notificar(descarga)
                    return
            else:
                descarga.bytes_resumidos = 0

        # Check if paused before starting
        if self._pausas[descarga.id].is_set():
            descarga.estado = "Pausada"
            self.notificar(descarga)
            return

        if self._cancelados[descarga.id].is_set():
            descarga.estado = "Cancelada"
            self.notificar(descarga)
            return

        descarga.estado = "Descargando"
        self.notificar(descarga)

        # Re-resolver URL si es de un servidor propenso a expirar y estamos empezando o hubo error
        servidores_con_auth = ["streamtape", "dood", "mixdrop", "newsophon", "streamwish", "voe", "filemoon"]
        if descarga.embed_url and any(s in descarga.url for s in servidores_con_auth):
            if descarga.reintentos_resolver < 2:
                try:
                    logger.debug(f"[Gestor] Intentando refrescar link para {descarga.nombre}...")
                    from .extractor import resolver_url
                    nuevos = resolver_url(descarga.embed_url, descarga.referer, headers=descarga.headers)
                    if nuevos:
                        for n in nuevos:
                            if n["url"] != descarga.url:
                                descarga.url = n["url"]
                                descarga.reintentos_resolver += 1
                                if n.get("headers"):
                                    # Combinar headers nuevos si vienen del extractor
                                    descarga.headers.update(n["headers"])
                                    self._referers[descarga.url] = n["headers"].get("Referer") or n.get("referer") or ""
                                break
                except Exception as e:
                    logger.debug(f"Error re-resolviendo URL: {e}")

        inicio = time.time()
        ultimo_tick = inicio
        ultimo_bytes = descarga.bytes_resumidos if not es_torrent else 0

        def progreso(descargado: int, total: int) -> None:
            nonlocal ultimo_tick, ultimo_bytes
            ahora = time.time()
            total_real = (descarga.bytes_resumidos + descargado) if not es_torrent else descargado
            with self._lock:
                descarga.descargado = total_real
                descarga.total = total if total > 0 else descarga.total
                descarga.progreso = (total_real / descarga.total * 100) if descarga.total else 0
                if ahora - ultimo_tick >= 0.4:
                    descarga.velocidad = (total_real - ultimo_bytes) / max(ahora - ultimo_tick, 0.01)
                    ultimo_tick = ahora
                    ultimo_bytes = total_real
                    self.notificar(descarga)

        try:
            parsed = urlparse(descarga.url)
            if "scribd.com/document" in descarga.url:
                descarga.estado = "Phantom Extractor"
                self.notificar(descarga)
                from .phantom import download_scribd_pdf
                exito = download_scribd_pdf(descarga.url, descarga.destino)
                if not exito:
                    raise Exception("Fallo en la extracción del documento mediante Navegador Fantasma (Phantom).")
                
                # Para evitar continuar con el flujo normal, saltamos al éxito
            elif "mega.nz" in descarga.url:
                descarga.estado = "Descifrando MEGA..."
                self.notificar(descarga)
                from .mega_downloader import download_mega_file
                
                def set_name(name):
                    descarga.nombre = name
                    self.notificar(descarga)
                    
                exito, msg_or_path = download_mega_file(
                    descarga.url, 
                    Path(descarga.destino).parent,
                    callback=progreso,
                    pausa=self._pausas[descarga.id],
                    cancelado=self._cancelados[descarga.id],
                    name_callback=set_name
                )
                if not exito:
                    raise Exception(f"Fallo en descarga de MEGA: {msg_or_path}")
                
                # mega.py descarga el archivo con su nombre original en la carpeta destino.
                # Actualizamos el destino y el nombre en el objeto descarga.
                descarga.destino = msg_or_path
                descarga.nombre = Path(msg_or_path).name
            elif self._es_1fichier(descarga.url):
                descarga.estado = "Resolviendo 1Fichier..."
                self.notificar(descarga)
                from .fichier import descargar_1fichier

                def set_name(name, path=None):
                    descarga.nombre = name
                    if path:
                        descarga.destino = path
                    self.notificar(descarga)

                exito, msg_or_path = descargar_1fichier(
                    descarga.url,
                    descarga.destino,
                    callback=progreso,
                    pausa=self._pausas[descarga.id],
                    cancelado=self._cancelados[descarga.id],
                    referer=self._referers.get(descarga.url, descarga.referer),
                    name_callback=set_name,
                    api_key=self.fichier_api_key,
                )
                if not exito:
                    raise Exception(f"Fallo en descarga de 1Fichier: {msg_or_path}")

                descarga.destino = msg_or_path
                descarga.nombre = Path(msg_or_path).name
                
            elif es_torrent:
                from .torrent import descargar_torrent
                descargar_torrent(
                    descarga.url,
                    Path(descarga.destino).parent,
                    callback=progreso,
                    pausa=self._pausas[descarga.id],
                    cancelado=self._cancelados[descarga.id]
                )
            elif parsed.scheme == "ftp":
                descargar_ftp(
                    descarga.url,
                    descarga.destino,
                    callback=progreso,
                    pausa=self._pausas[descarga.id],
                    cancelado=self._cancelados[descarga.id],
                    offset=descarga.bytes_resumidos,
                )
            elif aiohttp:
                asyncio.run(self._descargar_http_segmentado(descarga, progreso))
            else:
                self._descargar_http_basico(descarga, progreso)

            if self._cancelados[descarga.id].is_set():
                descarga.estado = "Cancelada"
            else:
                if Path(descarga.destino).exists():
                    descarga.descargado = Path(descarga.destino).stat().st_size
                    descarga.total = max(descarga.total, descarga.descargado)
                descarga.progreso = 100
                self._finalizar_exito(descarga, descarga.destino)
        except Exception as exc:
            # Manejo inteligente de errores de autenticación/exhibición
            msg = self._descripcion_error_descarga(exc)
            if "403" in msg or "401" in msg or "410" in msg:
                if descarga.embed_url and descarga.reintentos_resolver < 2:
                    logger.warning(f"[Gestor] Error de Auth detectado ({msg}). Re-resolviendo link...")
                    descarga.estado = "En cola" # Volver a cola para que se re-intente con nueva URL
                    self.notificar(descarga)
                    # Forzamos un reintento llamando de nuevo tras un breve delay
                    import threading
                    threading.Timer(2, lambda: self._ejecutar_descarga(descarga.id)).start()
                    return

            if descarga.estado != "Cancelada":
                descarga.estado = "Error"
                descarga.error = msg
        finally:
            descarga.terminado = time.time()
            self._guardar_en_historial(descarga)
            self.guardar_sesion()
            self.notificar(descarga)

    def _descripcion_error_descarga(self, exc: Exception) -> str:
        """Devuelve un error tecnico util sin asumir falsamente que no hay internet."""
        status = getattr(exc, "status", None) or getattr(exc, "code", None)
        message = getattr(exc, "message", "") or str(exc)
        if status:
            razon = {
                400: "solicitud invalida",
                401: "requiere autenticacion",
                403: "acceso denegado por el servidor",
                404: "archivo o endpoint no encontrado",
                408: "tiempo de espera agotado",
                410: "enlace expirado",
                416: "rango no valido para reanudar",
                429: "limite de peticiones",
                500: "error interno del servidor",
                502: "gateway invalido",
                503: "servicio no disponible",
                504: "gateway timeout",
            }.get(int(status), "error HTTP")
            return f"HTTP {status}: {razon}. Detalle: {message}"
        if isinstance(exc, TimeoutError) or "timeout" in message.lower():
            return f"Tiempo de espera agotado al leer del servidor. Detalle: {message}"
        return message or exc.__class__.__name__

    async def _descargar_http_segmentado(self, descarga: Descarga, progreso) -> None:
        pausa = self._pausas[descarga.id]
        cancelado = self._cancelados[descarga.id]
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=60)
        offset = descarga.bytes_resumidos  # bytes ya en disco antes de esta sesión

        async with aiohttp.ClientSession(timeout=timeout, headers=self._headers_http(descarga.url, descarga=descarga)) as session:
            parsed_download_url = urlparse(descarga.url)
            if parsed_download_url.hostname and "streamtape.com" in parsed_download_url.hostname.lower() and "/get_video" in parsed_download_url.path:
                await self._descargar_http_stream(session, descarga, progreso, pausa, cancelado)
                return

            total, acepta_rangos = await self._metadata_http(session, descarga.url, descarga=descarga)
            if total > 0:
                descarga.total = total

            # --- Resume de stream (sin segmentos) ---
            if total <= 0 or not acepta_rangos:
                if offset > 0:
                    # Sin Accept-Ranges no podemos resumir: reiniciar desde cero
                    descarga.bytes_resumidos = 0
                    offset = 0
                await self._descargar_http_stream(session, descarga, progreso, pausa, cancelado)
                return

            Path(descarga.destino).parent.mkdir(parents=True, exist_ok=True)

            # --- Resume segmentado ---
            partes = min(self.segmentos, max(1, math.ceil(total / (1024 * 1024))))
            tamano_parte = math.ceil(total / partes)

            # Calcular qué partes ya están completas en disco
            progreso_partes = [0] * partes
            if offset > 0 and Path(descarga.destino).exists():
                # Pre-cargar progreso de partes ya escritas
                for i in range(partes):
                    inicio_i = i * tamano_parte
                    fin_i = min(total - 1, inicio_i + tamano_parte - 1)
                    tam_i = fin_i - inicio_i + 1
                    if offset >= fin_i + 1:
                        # parte completamente descargada
                        progreso_partes[i] = tam_i
                    elif offset > inicio_i:
                        # parte parcialmente descargada
                        progreso_partes[i] = offset - inicio_i
            else:
                # Archivo nuevo o corrupto: pre-asignar espacio sin borrar si ya tiene tamaño correcto
                try:
                    if not Path(descarga.destino).exists() or Path(descarga.destino).stat().st_size != total:
                        with open(descarga.destino, "wb") as fh:
                            fh.truncate(total)
                except Exception as e:
                    logger.debug(f"Error pre-asignando espacio: {e}")

            async def descargar_parte(indice: int, inicio: int, fin: int) -> None:
                ya_descargado = progreso_partes[indice]
                inicio_real = inicio + ya_descargado
                if inicio_real > fin:
                    return  # parte ya completa
                headers = self._headers_http(descarga.url, rango=f"bytes={inicio_real}-{fin}", descarga=descarga)
                async with session.get(descarga.url, headers=headers) as resp:
                    resp.raise_for_status()
                    self._validar_respuesta_descargable(descarga.url, resp.headers.get("Content-Type", ""))
                    posicion = inicio_real
                    with open(descarga.destino, "r+b") as fh:
                        async for chunk in resp.content.iter_chunked(64 * 1024):
                            if cancelado.is_set():
                                raise RuntimeError("Descarga cancelada")
                            while pausa.is_set():
                                descarga.estado = "Pausada"
                                self.notificar(descarga)
                                await asyncio.sleep(0.2)
                            descarga.estado = "Descargando"
                            await self._limitar_velocidad(len(chunk), partes)
                            fh.seek(posicion)
                            fh.write(chunk)
                            posicion += len(chunk)
                            progreso_partes[indice] += len(chunk)
                            progreso(sum(progreso_partes), total)

            tareas = []
            for indice in range(partes):
                inicio = indice * tamano_parte
                fin = min(total - 1, inicio + tamano_parte - 1)
                tareas.append(descargar_parte(indice, inicio, fin))
            await asyncio.gather(*tareas)

    async def _metadata_http(self, session, url: str, descarga: Descarga | None = None) -> tuple[int, bool]:
        try:
            async with session.head(url, headers=self._headers_http(url, descarga=descarga), allow_redirects=True) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                acepta = "bytes" in resp.headers.get("Accept-Ranges", "").lower()
                if resp.status < 400 and total > 0:
                    return total, acepta
        except Exception:
            pass

        try:
            headers = self._headers_http(url, rango="bytes=0-15", descarga=descarga)
            async with session.get(url, headers=headers, allow_redirects=True) as resp:
                if resp.status == 206:
                    content_range = resp.headers.get("Content-Range", "")
                    match = re.search(r"/(\d+)\s*$", content_range)
                    total = int(match.group(1)) if match else int(resp.headers.get("Content-Length") or 0)
                    resp.close()
                    return total, total > 0
                if resp.status < 400:
                    total = int(resp.headers.get("Content-Length") or 0)
                    acepta = "bytes" in resp.headers.get("Accept-Ranges", "").lower()
                    resp.close()
                    return total, acepta
        except Exception:
            pass
        return 0, False

    async def _descargar_http_stream(self, session, descarga: Descarga, progreso, pausa, cancelado) -> None:
        async with session.get(descarga.url, headers=self._headers_http(descarga.url, descarga=descarga)) as resp:
            resp.raise_for_status()
            self._validar_respuesta_descargable(descarga.url, resp.headers.get("Content-Type", ""))
            total = int(resp.headers.get("Content-Length") or 0)
            descargado = 0
            with open(descarga.destino, "wb") as fh:
                async for chunk in resp.content.iter_chunked(64 * 1024):
                    if cancelado.is_set():
                        raise RuntimeError("Descarga cancelada")
                    while pausa.is_set():
                        descarga.estado = "Pausada"
                        self.notificar(descarga)
                        await asyncio.sleep(0.2)
                    await self._limitar_velocidad(len(chunk), 1)
                    fh.write(chunk)
                    descargado += len(chunk)
                    progreso(descargado, total)

    async def _limitar_velocidad(self, bytes_chunk: int, divisores: int) -> None:
        if self.limite_kbps <= 0:
            return
        bytes_por_segundo = (self.limite_kbps * 1024) / max(divisores, 1)
        await asyncio.sleep(bytes_chunk / max(bytes_por_segundo, 1))

    def _descargar_http_basico(self, descarga: Descarga, progreso) -> None:
        offset = descarga.bytes_resumidos
        pausa = self._pausas[descarga.id]
        cancelado = self._cancelados[descarga.id]
        headers = self._headers_http(descarga.url, descarga=descarga)
        modo_escritura = "wb"

        if offset > 0:
            # Intentar resume con Range header
            headers_range = {**headers, "Range": f"bytes={offset}-"}
            req_range = Request(descarga.url, headers=headers_range)
            try:
                resp_test = urlopen(req_range, timeout=30)
                if resp_test.status == 206:
                    # Servidor soporta resume
                    modo_escritura = "ab"
                    total_header = int(resp_test.headers.get("Content-Length") or 0)
                    total = (offset + total_header) if total_header > 0 else descarga.total
                    descargado = 0
                    with open(descarga.destino, modo_escritura) as fh:
                        while True:
                            if cancelado.is_set():
                                raise RuntimeError("Descarga cancelada")
                            while pausa.is_set():
                                time.sleep(0.2)
                            chunk = resp_test.read(64 * 1024)
                            if not chunk:
                                break
                            if self.limite_kbps > 0:
                                time.sleep(len(chunk) / (self.limite_kbps * 1024))
                            fh.write(chunk)
                            descargado += len(chunk)
                            progreso(descargado, total)
                    resp_test.close()
                    return
                resp_test.close()
            except Exception:
                pass
            # Servidor no soporta Range: reiniciar desde cero
            descarga.bytes_resumidos = 0

        req = Request(descarga.url, headers=headers)
        with urlopen(req, timeout=30) as resp, open(descarga.destino, "wb") as fh:
            self._validar_respuesta_descargable(descarga.url, resp.headers.get("Content-Type", ""))
            total = int(resp.headers.get("Content-Length") or 0)
            descargado = 0
            while True:
                if cancelado.is_set():
                    raise RuntimeError("Descarga cancelada")
                while pausa.is_set():
                    time.sleep(0.2)
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                if self.limite_kbps > 0:
                    time.sleep(len(chunk) / (self.limite_kbps * 1024))
                fh.write(chunk)
                descargado += len(chunk)
                progreso(descargado, total)

    def _es_animeflv(self, url: str) -> bool:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return "animeflv.net" in host

    def _es_1fichier(self, url: str) -> bool:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return host == "1fichier.com" or host.endswith(".1fichier.com")

    def _agregar_animeflv(self, url: str, carpeta: str | Path | None = None) -> Descarga | None:
        try:
            req = Request(url, headers={"User-Agent": self._user_agent()})
            with urlopen(req, timeout=15) as resp:
                html = resp.read().decode('utf-8', errors='ignore')
            
            match = re.search(r'var videos = (\{.*?\});', html)
            if not match:
                raise ValueError("No se encontraron videos en la página de AnimeFLV.")
            videos = json.loads(match.group(1))
            
            sub = videos.get("SUB", [])
            stape_url = None
            for server in sub:
                if server.get("server") == "stape":
                    stape_url = server.get("code")
                    break
                    
            if not stape_url:
                raise ValueError("No se encontró servidor Streamtape (Stape).")
                
            req_stape = Request(stape_url, headers={"User-Agent": self._user_agent()})
            with urlopen(req_stape, timeout=15) as resp:
                html_stape = resp.read().decode('utf-8', errors='ignore')
                
            match_expr = re.search(r"document\.getElementById\('[^']+'\)\.innerHTML\s*=\s*(['\"].*?);", html_stape)
            if not match_expr:
                raise ValueError("No se pudo extraer el enlace de Streamtape.")
            
            expr = match_expr.group(1)
            parts = re.findall(r"['\"](.*?)['\"]", expr)
            if len(parts) < 3:
                raise ValueError("Formato de Streamtape no reconocido.")
                
            p1 = parts[0]
            p2 = parts[2]
            
            skip = sum(int(m.group(1)) for m in re.finditer(r"\.substring\((\d+)\)", expr))
            p2 = p2[skip:]
            
            if p1.startswith("//"):
                video_url = "https:" + p1 + p2
            elif p1.startswith("/"):
                video_url = "https://" + p1.lstrip("/") + p2
            else:
                video_url = p1 + p2
                
            # Corrección de dominios por errores de typo o variaciones
            video_url = re.sub(r"stream[ab]?tape\.com|stream[tb]ape\.com", "streamtape.com", video_url)
            # Corrección del path por errores de typo (get_vbideo en vez de get_video)
            video_url = video_url.replace("get_vbideo", "get_video")
            
            title_match = re.search(r'<h1[^>]*>(.*?)</h1>', html)
            h2_match = re.search(r'<h2[^>]*>(.*?)</h2>', html)
            if title_match and h2_match:
                title = re.sub(r'<[^>]+>', '', title_match.group(1).strip())
                ep = re.sub(r'<[^>]+>', '', h2_match.group(1).strip())
                nombre_real = self._nombre_seguro(f"{title} - {ep}.mp4")
            else:
                nombre_real = "animeflv_video.mp4"
                
            return self._crear_descarga(video_url, carpeta or self.carpeta_descargas, nombre=nombre_real)
            
        except Exception as e:
            raise RuntimeError(f"Error procesando AnimeFLV: {e}")

    def _es_newsophon(self, url: str) -> bool:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return host.endswith("newsophon.com") and ("/s2/" in parsed.path or host == "link.newsophon.com")

    def _resolver_con_ytdlp(self, url: str) -> dict | None:
        try:
            import yt_dlp
            ydl_opts = {
                'quiet': True,
                'no_warnings': True,
                'extract_flat': False,
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if info and "entries" in info:
                    info = info["entries"][0]
                return info
        except Exception:
            # Fallback a CLI por si el ejecutable está instalado en vez de la librería de python
            import subprocess
            import json
            try:
                result = subprocess.run(
                    ["yt-dlp", "-J", "--no-warnings", "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", url],
                    capture_output=True, text=True, check=True
                )
                info = json.loads(result.stdout)
                if info and "entries" in info:
                    info = info["entries"][0]
                return info
            except Exception:
                return None

    def _agregar_newsophon_progresivo(self, url: str, carpeta: str | Path | None = None) -> Descarga | None:
        try:
            final_url = self._resolver_redireccion(url)
            share_id = self._extraer_share_id(final_url)
            if not share_id:
                return None
            primero: Descarga | None = None
            for archivo in self._iterar_newsophon_share(share_id):
                destino_base = Path(carpeta or self.carpeta_descargas)
                subcarpeta = archivo.get("carpeta")
                if subcarpeta:
                    destino_base = destino_base / subcarpeta
                descarga = self._crear_descarga(
                    archivo["url"],
                    destino_base,
                    nombre=archivo["nombre"],
                    total=int(archivo.get("tamano") or 0),
                )
                primero = primero or descarga
            return primero
        except Exception:
            return None

    def _resolver_newsophon(self, url: str) -> list[dict]:
        if not self._es_newsophon(url):
            return []

        try:
            final_url = self._resolver_redireccion(url)
            share_id = self._extraer_share_id(final_url)
            if not share_id:
                return []
            return self._listar_newsophon_share(share_id)
        except Exception:
            return []

    def _resolver_redireccion(self, url: str) -> str:
        req = Request(
            url,
            headers={
                "User-Agent": self._user_agent(),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        with urlopen(req, timeout=25) as resp:
            return resp.geturl()

    def _extraer_share_id(self, url: str) -> str | None:
        parsed = urlparse(url)
        match = re.search(r"/s2/([^/?#]+)", parsed.path)
        return match.group(1) if match else None

    def _listar_newsophon_share(self, share_id: str) -> list[dict]:
        return list(self._iterar_newsophon_share(share_id))

    def _iterar_newsophon_share(self, share_id: str):
        pendientes: list[tuple[str, str]] = [("", "")]
        vistos: set[str] = set()

        while pendientes:
            dir_id, ruta = pendientes.pop(0)
            if dir_id in vistos:
                continue
            vistos.add(dir_id)
            data = self._newsophon_view(share_id, dir_id)
            for carpeta in data.get("directoryList") or []:
                nombre = carpeta.get("name") or carpeta.get("id") or "carpeta"
                subruta = self._ruta_segura(Path(ruta) / nombre)
                pendientes.append((carpeta.get("id") or "", subruta))
            for item in data.get("fileList") or []:
                url_archivo = self._url_newsophon_archivo(item)
                if not url_archivo:
                    continue
                yield {
                    "url": url_archivo,
                    "nombre": item.get("name") or self._nombre_desde_url(url_archivo),
                    "tamano": int(item.get("tamano") or 0),
                    "carpeta": self._ruta_segura(ruta),
                }

    def _newsophon_view(self, share_id: str, dir_id: str = "") -> dict:
        params = f"dirId={quote(dir_id)}&scene=1" if dir_id else "scene=1"
        url = f"https://api.newsophon.com/api/cd/share/{quote(share_id)}/view?{params}"
        req = Request(
            url,
            headers={
                "User-Agent": self._user_agent(),
                "Accept": "application/json",
                "Origin": "https://drive.newsophon.com",
                "Referer": "https://drive.newsophon.com/",
            },
        )
        with urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8", "ignore"))
        if payload.get("code") != 0:
            raise RuntimeError(payload.get("msg") or "No se pudo leer el enlace de Sophon")
        return payload.get("data") or {}

    def _url_newsophon_archivo(self, item: dict) -> str:
        for clave in (
            "downloadUrl",
            "downloadURL",
            "url",
            "entireDownloadUrl",
            "entireViewUrl",
            "entirePreviewUrl",
            "viewUrl",
            "previewUrl",
        ):
            valor = item.get(clave)
            if isinstance(valor, str) and valor.strip():
                return self._url_absoluta_newsophon(valor)
        file_id = item.get("id")
        if file_id:
            return f"https://api.newsophon.com/api/cd/file/view/{quote(str(file_id))}"
        return ""

    def _url_absoluta_newsophon(self, url: str) -> str:
        url = url.strip()
        if url.startswith("http://") or url.startswith("https://"):
            return url
        if url.startswith("/"):
            return f"https://api.newsophon.com{url}"
        return f"https://api.newsophon.com/{url}"

    def _ruta_segura(self, ruta: str | Path) -> str:
        partes = [self._nombre_seguro(p) for p in Path(ruta).parts if p not in {"", ".", "/"}]
        return str(Path(*partes)) if partes else ""

    def _nombre_desde_url(self, url: str) -> str:
        parsed = urlparse(url)
        nombre = Path(unquote(parsed.path)).name
        return nombre or "descarga.bin"

    def _resolver_destino_conflicto(self, destino: Path) -> Path | None:
        destino = Path(destino)
        conflicto = self._buscar_conflicto_destino(destino)
        if not destino.exists() and conflicto is None:
            return destino

        accion = "renombrar"
        if self.resolver_conflicto:
            try:
                accion = self.resolver_conflicto(destino)
            except Exception:
                accion = "renombrar"
        if accion not in ACCIONES_CONFLICTO:
            accion = "renombrar"

        if accion == "omitir":
            return None
        if accion == "reemplazar":
            if conflicto and conflicto.estado not in ESTADOS_FINALES:
                self.cancelar(conflicto.id)
            if destino.exists():
                try:
                    destino.unlink()
                except Exception:
                    return nombre_disponible(destino)
            return destino
        return self._nombre_disponible_en_cola(destino)

    def _buscar_conflicto_destino(self, destino: Path) -> Descarga | None:
        destino_resuelto = str(Path(destino).resolve()).lower()
        for descarga in self.descargas.values():
            if descarga.estado in ESTADOS_FINALES:
                continue
            try:
                if str(Path(descarga.destino).resolve()).lower() == destino_resuelto:
                    return descarga
            except Exception:
                continue
        return None

    def _nombre_disponible_en_cola(self, destino: Path) -> Path:
        candidato = nombre_disponible(destino)
        usados = {
            str(Path(d.destino).resolve()).lower()
            for d in self.descargas.values()
            if d.estado not in ESTADOS_FINALES
        }
        if str(candidato.resolve()).lower() not in usados:
            return candidato

        base = destino.with_suffix("")
        sufijo = destino.suffix
        contador = 1
        while True:
            candidato = Path(f"{base} ({contador}){sufijo}")
            if not candidato.exists() and str(candidato.resolve()).lower() not in usados:
                return candidato
            contador += 1

    def _nombre_seguro(self, nombre: str) -> str:
        nombre = unquote(str(nombre)).strip().replace("\\", "_").replace("/", "_")
        nombre = re.sub(r'[<>:"|?*\x00-\x1f]', "_", nombre)
        nombre = re.sub(r"\s+", " ", nombre).strip()
        return nombre[:180] or "descarga.bin"

    def _user_agent(self) -> str:
        return "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

    def _headers_http(self, url: str, rango: str | None = None, descarga: Descarga | None = None) -> dict[str, str]:
        headers = {
            "User-Agent": self._user_agent(),
            "Accept": "*/*",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
            "Connection": "keep-alive",
        }
        
        # Mezclar cabeceras personalizadas de la descarga (vienen de la extensión)
        if descarga and descarga.headers:
            headers.update(descarga.headers)

        host = (urlparse(url).hostname or "").lower()
        if host.endswith("newsophon.com"):
            headers.update(
                {
                    "Origin": "https://drive.newsophon.com",
                    "Referer": "https://drive.newsophon.com/",
                    "Sec-Fetch-Dest": "empty",
                    "Sec-Fetch-Mode": "cors",
                    "Sec-Fetch-Site": "same-site",
                }
            )
        # Usar referer guardado para streams protegidos
        ref = self._referers.get(url, "")
        if not ref and descarga:
            ref = descarga.referer
            
        if ref and "Referer" not in headers:
            headers["Referer"] = ref
            try:
                from urllib.parse import urlparse as _up2
                p = _up2(ref)
                headers.setdefault("Origin", f"{p.scheme}://{p.netloc}")
            except Exception:
                pass
        if rango:
            headers["Range"] = rango
        return headers

    def _validar_respuesta_descargable(self, url: str, content_type: str) -> None:
        host = (urlparse(url).hostname or "").lower()
        tipo = (content_type or "").lower()
        if host.endswith("1fichier.com") and ("text/html" in tipo or "application/xhtml" in tipo):
            raise RuntimeError(
                "1Fichier devolvió una página HTML en vez del archivo. "
                "Puede requerir espera, captcha, premium o permitir la IP actual."
            )
        proveedores_video = (
            "streamtape.com", "tapecontent.net", "streamwish", "wish.gy",
            "awish", "wishembed", "dood", "mixdrop", "voe.sx"
        )
        if any(p in host for p in proveedores_video) and any(
            bad in tipo for bad in ("text/html", "application/json", "text/plain")
        ):
            raise RuntimeError(
                f"El servidor {host} devolvió {content_type or 'contenido no multimedia'} "
                "en vez de un archivo de video."
            )

    def _cargar_historial(self) -> list[dict]:
        if not self.historial_path.exists():
            return []
        try:
            return json.loads(self.historial_path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _restaurar_sesion(self) -> None:
        if not self.sesion_path.exists():
            return
        try:
            items = json.loads(self.sesion_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(items, list):
            return
        campos_validos = {f.name for f in Descarga.__dataclass_fields__.values()}
        for item in items:
            try:
                item_filtrado = {k: v for k, v in item.items() if k in campos_validos}
                descarga = Descarga(**{**item_filtrado, "estado": self._estado_restaurado(item.get("estado"))})
            except Exception:
                continue
            # Pequeño escaneo de integridad al iniciar: sincroniza estado con disco.
            self._sincronizar_estado_archivo(descarga)
            self.descargas[descarga.id] = descarga
            self._pausas[descarga.id] = Event()
            self._cancelados[descarga.id] = Event()
            if descarga.estado == "Pausada":
                self._pausas[descarga.id].set()
            if descarga.estado == "Completada":
                self._guardar_en_historial(descarga)
        self.guardar_sesion()

    def _estado_restaurado(self, estado: str | None) -> str:
        if estado == "Descargando":
            return "Pausada"
        if estado in {"En cola", "Pausada", "Error"}:
            return estado
        return "En cola"

    def guardar_sesion(self) -> None:
        items = []
        for descarga in self.descargas.values():
            if descarga.estado in ESTADOS_SESION:
                item = asdict(descarga)
                if descarga.estado == "Descargando":
                    item["estado"] = "Pausada"
                items.append(item)
        self.sesion_path.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        self._guardar_config()

    def _cargar_config(self) -> None:
        if not hasattr(self, "config_path") or not self.config_path.exists():
            return
        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
            self.ai_provider      = cfg.get("ai_provider", "claude")
            self.claude_api_key   = cfg.get("claude_api_key", "")
            self.groq_api_key     = cfg.get("groq_api_key", "")
            self.groq_model       = cfg.get("groq_model", "llama-3.1-8b-instant")
            self.fichier_api_key  = cfg.get("fichier_api_key", cfg.get("onefichier_api_key", ""))
            self.ollama_url       = cfg.get("ollama_url", "http://localhost:11434/api/generate")
            self.ollama_model     = cfg.get("ollama_model", "llama3")
            self.servidor_navegador = cfg.get("servidor_navegador", True)
            self.captura_portapapeles = cfg.get("captura_portapapeles", False)
            self.max_simultaneas = cfg.get("max_simultaneas", self.max_simultaneas)
            self.segmentos = cfg.get("segmentos", self.segmentos)
            self.limite_kbps = cfg.get("limite_kbps", self.limite_kbps)
            self.acortadores_personalizados = cfg.get("acortadores_personalizados", [])
        except Exception:
            pass

    def _guardar_config(self) -> None:
        try:
            cfg = {
                "ai_provider": self.ai_provider,
                "claude_api_key": self.claude_api_key,
                "ollama_url": self.ollama_url,
                "ollama_model": self.ollama_model,
                "groq_api_key": self.groq_api_key,
                "groq_model": self.groq_model,
                "fichier_api_key": self.fichier_api_key,
                "servidor_navegador": getattr(self, "servidor_navegador", True),
                "captura_portapapeles": getattr(self, "captura_portapapeles", False),
                "max_simultaneas": self.max_simultaneas,
                "segmentos": self.segmentos,
                "limite_kbps": self.limite_kbps,
                "acortadores_personalizados": self.acortadores_personalizados,
            }
            self.config_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        except Exception:
            pass

    def actualizar_ytdlp(self) -> tuple[bool, str]:
        import subprocess, sys
        try:
            # Intentar actualizar usando el ejecutable de python actual
            cmd = [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if res.returncode == 0:
                return True, "yt-dlp actualizado correctamente."
            return False, f"Error al actualizar: {res.stderr}"
        except Exception as e:
            return False, str(e)

    def verificar_ffmpeg(self) -> tuple[bool, str]:
        import shutil
        path = shutil.which("ffmpeg")
        if path:
            return True, f"ffmpeg encontrado en: {path}"
        return False, "ffmpeg NO encontrado en el PATH. Es necesario para procesar videos HLS."

    def _guardar_en_historial(self, descarga: Descarga) -> None:
        item = asdict(descarga)
        self.historial = [x for x in self.historial if x.get("id") != descarga.id]
        self.historial.insert(0, item)
        self.historial = self.historial[:300]
        self.historial_path.write_text(json.dumps(self.historial, indent=2, ensure_ascii=False), encoding="utf-8")

    def _resolve_ai_error_details(self, nombre: str, error: str, url: str) -> dict[str, str]:
        import urllib.request, json as _json

        # ── Voe.sx — Protegido con Datadome, no extraíble con Python ──
        if "voe.sx" in (url or "").lower() or "voe" in (error or "").lower():
            return {
                "causa": (
                    "Voe.sx está protegido con Datadome, un sistema anti-bot avanzado "
                    "que bloquea todas las automatizaciones (Python, yt-dlp, navegadores headless). "
                    "El servidor devuelve HTML genérico en lugar del video real."
                ),
                "solucion": (
                    "✅ Usa la extensión de Doloawerd en tu navegador:\n"
                    "1. Abre la página de Voe en Chrome/Edge\n"
                    "2. Reproduce el video normalmente\n"
                    "3. La extensión capturará el stream HLS automáticamente y lo enviará al gestor\n\n"
                    "📌 Alternativa: Si el enlace está en HentaiLA, el gestor ya intentó todos los servidores. "
                    "Si Voe falló, prueba con otro servidor (Mega, FireLoad, Netu) desde la página original."
                ),
            }

        if "1fichier.com" in (url or "").lower() or "1fichier" in (error or "").lower():
            if "421" in (error or "") or "bloque" in (error or "").lower() or "vpn" in (error or "").lower():
                return {
                    "causa": (
                        "1Fichier rechazó la conexión antes de entregar el archivo. "
                        "Esto suele pasar por bloqueo de IP/VPN/proxy, límite de slots gratuitos, "
                        "espera obligatoria o requisito de cuenta premium/API."
                    ),
                    "solucion": (
                        "Si tienes cuenta Premium/Access/CDN, pega tu API key en config.json como "
                        "\"fichier_api_key\" y reinicia Doloawerd. Si no tienes API key, prueba sin VPN/proxy "
                        "o espera a que 1Fichier libere el slot; el gestor no puede descargar un archivo que "
                        "1Fichier no entrega."
                    ),
                }

        provider = self.ai_provider
        api_key_claude = self.claude_api_key.strip()
        api_key_groq = self.groq_api_key.strip()
        
        # Validación de keys
        if (provider == "claude" and not api_key_claude) or (provider == "groq" and not api_key_groq):
            causa = error or "Error desconocido."
            solucion = (
                f"No se pudo analizar con IA porque falta la API Key de {provider.capitalize()}. "
                "El error real es el que aparece arriba; revisa el codigo HTTP, permisos, enlace expirado, "
                "servidor remoto o archivo parcial. Tambien puedes configurar una API Key o usar Ollama en Ajustes."
            )
            return {"causa": causa, "solucion": solucion}

        try:
            prompt = (
                f"Actúa como un experto en redes y protocolos de descarga.\n"
                f"Una descarga falló en el gestor Doloawerd.\n"
                f"Archivo: {nombre}\n"
                f"URL: {url}\n"
                f"Error reportado: {error}\n\n"
                f"Analiza profundamente este fallo. Responde SOLO con un objeto JSON (sin markdown) que contenga:\n"
                f"{{\"causa\": \"Identificación del error exacto (técnico pero comprensible)\", \"solucion\": \"Pasos detallados para resolverlo o explicación de por qué no es posible en este momento\"}}"
                f"\nRespuesta en español, breve y directa."
            )

            if provider == "claude":
                body = _json.dumps({
                    "model": "claude-3-haiku-20240307",
                    "max_tokens": 300,
                    "messages": [{"role": "user", "content": prompt}]
                }).encode()
                req = urllib.request.Request(
                    "https://api.anthropic.com/v1/messages",
                    data=body,
                    headers={
                        "Content-Type": "application/json",
                        "x-api-key": api_key_claude,
                        "anthropic-version": "2023-06-01"
                    },
                    method="POST",
                )
            elif provider == "groq":
                body = _json.dumps({
                    "model": self.groq_model,
                    "messages": [{"role": "user", "content": prompt}]
                }).encode()
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {api_key_groq}",
                        "User-Agent": _ua()
                    },
                    method="POST",
                )
            else: # ollama
                url_ollama = self.ollama_url
                model_ollama = self.ollama_model
                body = _json.dumps({
                    "model": model_ollama,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json"
                }).encode()
                req = urllib.request.Request(
                    url_ollama,
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )

            with urllib.request.urlopen(req, timeout=15) as resp:
                data = _json.loads(resp.read())
            
            if provider == "claude":
                texto = data["content"][0]["text"].strip()
            elif provider == "groq":
                texto = data["choices"][0]["message"]["content"].strip()
            else:
                texto = data.get("response", "").strip()

            # Limpiar posibles bloques markdown
            texto = texto.replace("```json", "").replace("```", "").strip()
            parsed = _json.loads(texto)
            causa = parsed.get("causa", error)
            solucion = parsed.get("solucion", "Reintenta la descarga.")
        except Exception as e:
            causa = error or "Error desconocido."
            solucion = f"Error al consultar IA ({provider}): {e}. Asegúrate de que el servicio esté activo y la API Key sea válida."
        
        return {"causa": causa, "solucion": solucion}
