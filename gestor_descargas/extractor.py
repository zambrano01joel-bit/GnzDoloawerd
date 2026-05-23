"""
extractor.py — Extrae URLs descargables reales de cualquier pagina/reproductor.
Motor: JS unpacker propio + yt-dlp como fallback.
"""
from __future__ import annotations
import re
import logging
import threading
import time
from urllib.parse import urlparse, urljoin, unquote
from pathlib import Path

logger = logging.getLogger(__name__)

_TYPO_DOMINIOS = {
    "streabmtape.com": "streamtape.com",
    "streambtape.com": "streamtape.com",
    "strebamtape.com": "streamtape.com",
    "strebeamtape.com": "streamtape.com",
    "streamtap.com":   "streamtape.com",
    "stremtape.com":   "streamtape.com",
    "streamtapbe.com": "streamtape.com",
    "streamtabpe.com": "streamtape.com",
    "streamtapeb.com": "streamtape.com",
}


_MEDIA_EXTENSIONS = {
    "mp4", "mkv", "webm", "mov", "avi", "m4v", "flv", "wmv", "asf", "movie", "divx", "mpeg4", "vid",
    "mp3", "wav", "flac", "m4a", "ogg", "aac", "opus", "wma", "acc", "weba",
    "m3u8", "m3u", "mpd", "ts", "m4s", "hlv", "f4v", "mpeg"
}

_MEDIA_MIME_TYPES = {
    "video/", "audio/", "application/ogg", "application/vnd.apple.mpegurl",
    "application/x-mpegurl", "application/mpegurl", "application/octet-stream-m3u8",
    "application/dash+xml", "application/m4s"
}


def _ffmpeg_disponible() -> bool:
    import shutil
    return shutil.which("ffmpeg") is not None

def corregir_url(url: str) -> str:
    for malo, bueno in _TYPO_DOMINIOS.items():
        if malo in url:
            url = url.replace(malo, bueno)
    url = re.sub(r"https?://streamtape\.com/streamtape\.[a-z]+/get_video", "https://streamtape.com/get_video", url)
    url = url.replace("https://streamtape.com/streamtape.com/", "https://streamtape.com/")
    url = url.replace("http://streamtape.com/streamtape.com/", "https://streamtape.com/")
    return url

def _ua() -> str:
    return ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36")

def _unpack_packer(js_text: str) -> str:
    m = re.search(
        r"eval\(function\(p,a,c,k,e,d\)\{.*?\}\('(.*?)',(\d+),(\d+),'(.*?)'\.split\('(.+?)'\)\)\)",
        js_text, re.DOTALL
    )
    if not m:
        return js_text
    p_str, a_str, c_str, k_str, sep = m.groups()
    k_list = k_str.split(sep)
    a_int  = int(a_str)
    c_int  = int(c_str)
    def base_n(num, base):
        chars = "0123456789abcdefghijklmnopqrstuvwxyz"
        if num == 0:
            return "0"
        r = ""
        while num > 0:
            r = chars[num % base] + r
            num //= base
        return r
    result = p_str
    for i in range(c_int - 1, -1, -1):
        if i < len(k_list) and k_list[i]:
            result = re.sub(r"\b" + base_n(i, a_int) + r"\b", k_list[i], result)
    return result

def _extraer_urls_de_html_embed(html: str, base_url: str = "") -> list:
    from urllib.parse import urlparse, urljoin
    texto = _unpack_packer(html)
    urls  = []
    
    # Patrones específicos (hls, file, source)
    for m in re.finditer(r'["\'](hls\d?|file|source|url|src)["\']\s*[:=]\s*["\'](https?://[^"\']+)["\']', texto, re.I):
        urls.append(m.group(2))
    
    # Patrones de extensiones conocidos
    ext_pattern = "|".join(_MEDIA_EXTENSIONS)
    pat = re.compile(rf'https?://[^\s\'"<>\\]+\.(?:{ext_pattern})[^\s\'"<>\\]*', re.I)
    for m in pat.finditer(texto):
        urls.append(m.group(0))
        
    # Rutas relativas para stream/hls
    if base_url:
        p      = urlparse(base_url)
        origin = f"{p.scheme}://{p.netloc}"
        for m in re.finditer(r'["\'](/(?:stream|hls|video|segments)[^"\']+\.(?:m3u8|mp4|ts|m4s|mpd)[^"\']*)["\']', texto, re.I):
            urls.append(urljoin(origin, m.group(1)))
            
    # Búsqueda agresiva de m3u8/mpd en bloques de texto
    for m in re.finditer(r'(https?://[^\s\'"<>\\]+)', texto):
        u = m.group(1).rstrip("\\").strip("\"'")
        if any(ext in u.lower() for ext in [".m3u8", ".mpd", ".m3u", "/hls/", "/dash/"]):
            urls.append(u)

    seen, result = set(), []
    for u in urls:
        u = u.strip().rstrip("\\").strip("\"'")
        if u and u not in seen:
            seen.add(u)
            result.append(u)
    return result

def _referer_para_embed(url: str, referer: str) -> str:
    if referer:
        return referer
    h = url.lower()
    if "streamwish" in h or "wish.gy" in h or "awish" in h:
        return "https://www4.animeflv.net/"
    if "streamtape" in h:
        return "https://www4.animeflv.net/"
    if "zilla-networks" in h:
        return "https://zilla-networks.com/"
    return "https://www.google.com/"

def _fetch_embed_html(url: str, referer: str = "", headers_ext: dict = None) -> tuple:
    import urllib.request
    ref = _referer_para_embed(url, referer)
    headers = {
        "User-Agent":      _ua(),
        "Referer":         ref,
        "Accept":          "text/html,*/*;q=0.9",
        "Accept-Language": "es-ES,es;q=0.9",
    }
    if headers_ext:
        headers.update(headers_ext)
        
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode("utf-8", errors="ignore"), r.url
    except Exception as e:
        logger.debug(f"embed fetch failed: {e}")
        return "", url

_EMBED_DOMINIOS = {
    "streamwish", "wish.gy", "awish", "wishembed", "dwish",
    "streamtape", "stape", "streamhg", "streamvid", "strcloud",
    "playnixes", "hglamioz", "premilkyway", "waaw",
    "plyr.link", "mixdrop", "mixdrp", "doodstream", "dood",
    "filelions", "lions", "voe.sx", "upstream.to",
    "vidguard", "vguard", "vgembed", "vup.to",
    "faststream", "fembed", "feurl", "vidoza",
    "monos", "mp4upload", "yourupload", "ok.ru",
    "lakesideproductioncollect", "vidhide", "streamruby",
    "mega.nz", "mega.co.nz", "mega", "zilla-networks",
    "hvidserv",
    "hqq.ac", "netu",
    "fireload", "fireload.com",
    "voe.sx",
}

def _corregir_url_mega(url: str) -> str:
    """Convierte URLs de Mega de formatos antiguos o embed a formatos modernos."""
    if "mega" not in url.lower():
        return url
    
    # Formato embed: /embed/!ID!KEY -> /file/ID#KEY
    if "/embed/!" in url:
        url = url.replace("/embed/!", "/file/", 1).replace("!", "#", 1)
    # Formato antiguo: /#!ID!KEY -> /file/ID#KEY
    elif "/#!" in url:
        url = url.replace("/#!", "/file/", 1).replace("!", "#", 1)
        
    # Asegurar esquema
    if url.startswith("//"): url = "https:" + url
    return url

def _resolver_mega(url: str) -> list:
    """
    Mega en AnimeFLV y otros sitios puede venir en varios formatos.
    Normalizamos a https://mega.nz/#!ID!KEY que es el formato más compatible
    con la librería mega.py y evita errores de IndexError internos.
    """
    # 1. Extraer ID y KEY
    file_id = ""
    file_key = ""
    
    # Formato /embed/!ID!KEY o /embed/ID#KEY
    if "/embed/" in url:
        rest = url.split("/embed/", 1)[1].lstrip("!")
        parts = rest.replace("#", "!").split("!", 1)
        if len(parts) == 2:
            file_id, file_key = parts[0], parts[1]
        else:
            file_id = parts[0]
            
    # Formato /#!ID!KEY o /#F!ID!KEY
    elif "/#!" in url or "/#F!" in url:
        sep = "/#!" if "/#!" in url else "/#F!"
        rest = url.split(sep, 1)[1]
        parts = rest.split("!", 1)
        if len(parts) == 2:
            file_id, file_key = parts[0], parts[1]
        else:
            file_id = parts[0]

    # Formato /file/ID#KEY o /folder/ID#KEY
    elif "/file/" in url or "/folder/" in url:
        sep = "/file/" if "/file/" in url else "/folder/"
        rest = url.split(sep, 1)[1]
        parts = rest.replace("#", "!").split("!", 1)
        if len(parts) == 2:
            file_id, file_key = parts[0], parts[1]
        else:
            file_id = parts[0]

    # Formato directo !ID!KEY o ID#KEY
    elif url.startswith("!") or "#" in url:
        rest = url.lstrip("!")
        parts = rest.replace("#", "!").split("!", 1)
        if len(parts) == 2:
            file_id, file_key = parts[0], parts[1]
        else:
            file_id = parts[0]
    
    # Si no se encontró nada pero contiene mega, usar la URL tal cual
    if not file_id and "mega" in url:
        final_url = url
    else:
        # Construir URL compatible: https://mega.nz/#!ID!KEY
        if file_key:
            final_url = f"https://mega.nz/#!{file_id}!{file_key}"
        else:
            final_url = f"https://mega.nz/#!{file_id}"

    logger.debug(f"[Mega] URL normalizada para descarga: {final_url}")
    nombre = f"mega_video_{int(time.time())}.mp4"
    return [{
        "url": final_url, "titulo": nombre, "nombre": nombre,
        "ext": "mp4", "resolucion": "", "formato_id": "mega",
        "referer": "https://mega.nz/",
        "headers": {"User-Agent": _ua(), "Referer": "https://mega.nz/"}
    }]

def _es_embed_conocido(url: str) -> bool:
    h = url.lower()
    return any(d in h for d in _EMBED_DOMINIOS)

def extraer_con_ytdlp(url: str, referer: str = "", headers: dict = None) -> list:
    try:
        import yt_dlp
    except ImportError:
        return []
    url = corregir_url(url)
    
    http_headers = {"User-Agent": _ua(), "Referer": referer or url}
    if headers:
        http_headers.update(headers)
        
    opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "http_headers": http_headers,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        logger.debug(f"yt-dlp failed: {e}")
        return []
    if not info:
        return []
    
    es_en_vivo = info.get("is_live", False) or info.get("live_status") == "is_live"
    titulo = re.sub(r'[\\/:*?"<>|]', "_",
                    info.get("title") or info.get("id") or "video").strip()
    formatos   = info.get("formats") or []
    resultados = []
    if formatos:
        utiles = [f for f in formatos if f.get("url")]
        def score(f):
            return (
                1 if (f.get("ext") or "").lower() == "mp4" else 0,
                1 if (f.get("vcodec","none") != "none" and
                      f.get("acodec","none") != "none") else 0,
                f.get("height") or 0,
            )
        utiles.sort(key=score, reverse=True)
        vistas = set()
        for f in utiles[:10]:
            h = f.get("height") or 0
            if h in vistas and h != 0:
                continue
            vistas.add(h)
            ext = f.get("ext") or "mp4"
            res = f"{h}p" if h else (f.get("format_note") or f.get("format_id") or "")
            nombre = f"{titulo}_{res}.{ext}" if res else f"{titulo}.{ext}"
            
            f_headers = f.get("http_headers") or {}
            if headers: f_headers.update(headers)
            
            resultados.append({
                "url": f["url"], "titulo": titulo, "nombre": nombre,
                "ext": ext, "resolucion": res,
                "formato_id": f.get("format_id", ""),
                "referer": referer or url,
                "headers": f_headers,
                "is_live": es_en_vivo,
            })
            if len(resultados) >= 3:
                break
    elif info.get("url"):
        ext = info.get("ext") or "mp4"
        f_headers = info.get("http_headers") or {}
        if headers: f_headers.update(headers)
        
        resultados.append({
            "url": info["url"], "titulo": titulo,
            "nombre": f"{titulo}.{ext}", "ext": ext,
            "resolucion": "", "formato_id": "direct",
            "referer": referer or url, "headers": f_headers,
            "is_live": es_en_vivo,
        })
    return resultados

def extraer_m3u8_directo(url: str, referer: str = "") -> list:
    from urllib.parse import urlparse, unquote
    from pathlib import Path
    stem = Path(unquote(urlparse(url).path)).stem or "video"
    return [{
        "url": url, "titulo": stem, "nombre": stem + ".mp4",
        "ext": "m3u8", "resolucion": "", "formato_id": "hls",
        "referer": referer, "headers": {"User-Agent": _ua(), "Referer": referer},
    }]

def _es_animeflv(url: str) -> bool:
    from urllib.parse import urlparse
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return "animeflv.net" in host

def _resolver_animeflv(url: str) -> list:
    import urllib.request, json as _json
    try:
        ua = _ua()
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
        
        match = re.search(r'var videos\s*=\s*(\{[\s\S]*?\});', html)
        if not match:
            raise ValueError("No se encontraron videos en la página de AnimeFLV.")
        videos = _json.loads(match.group(1))
        
        # Obtener título del episodio
        title_full = "video_animeflv"
        title_match = re.search(r'<h1[^>]*>(.*?)</h1>', html)
        h2_match = re.search(r'<h2[^>]*>(.*?)</h2>', html)
        if title_match and h2_match:
            title = re.sub(r'<[^>]+>', '', title_match.group(1).strip())
            ep = re.sub(r'<[^>]+>', '', h2_match.group(1).strip())
            title_full = f"{title} - {ep}"

        resultados = []
        # Intentar resolver cada servidor disponible
        # NOTA: AnimeFLV envía el 'code' como URL completa (ej: https://streamtape.com/e/ID)
        for server_info in videos.get("SUB", []) + videos.get("DUB", []):
            s_name = server_info.get("server", "").lower()
            s_code = server_info.get("code", "")
            if not s_code: continue

            # Si el código es una URL completa, usarla directamente
            if s_code.startswith("http"):
                embed_url = s_code
            else:
                # Construir URL según servidor
                _url_map = {
                    "stape":      f"https://streamtape.com/e/{s_code}",
                    "streamtape": f"https://streamtape.com/e/{s_code}",
                    "sw":         f"https://streamwish.to/e/{s_code}",
                    "mega":       f"https://mega.nz/embed/!{s_code}" if not s_code.startswith("!") else f"https://mega.nz/embed/{s_code}",
                    "doodstream": f"https://dood.to/e/{s_code}",
                    "dood":       f"https://dood.to/e/{s_code}",
                    "mixdrop":    f"https://mixdrop.ag/e/{s_code}",
                    "medixiru":   f"https://medixiru.com/e/{s_code}",
                    "playnixes":  f"https://playnixes.com/e/{s_code}",
                    "pw":         f"https://playnixes.com/e/{s_code}",
                    "voe":        f"https://voe.sx/e/{s_code}",
                    "okru":       f"https://ok.ru/videoembed/{s_code}",
                    "yu":         f"https://www.yourupload.com/embed/{s_code}",
                }
                embed_url = _url_map.get(s_name, s_code)

            try:
                res = []
                if s_name in ("stape", "streamtape"):
                    res = _resolver_streamtape(embed_url)
                elif s_name in ("doodstream", "dood"):
                    res = _resolver_dood(embed_url)
                elif s_name == "mixdrop":
                    res = _resolver_mixdrop(embed_url)
                elif s_name == "mega":
                    res = _resolver_mega(embed_url)
                elif s_name == "medixiru":
                    res = _resolver_medixiru(embed_url)
                elif s_name in ("sw", "streamwish"):
                    res = _resolver_streamwish(embed_url)
                elif s_name in ("playnixes", "pw"):
                    res = _resolver_playnixes(embed_url)
                elif embed_url.startswith("http"):
                    # Intentar con el extractor genérico para servidores desconocidos
                    res = extraer_con_ytdlp(embed_url, referer=url)
                
                if res:
                    for r in res:
                        # Si es un nombre genérico o de servidor, ponerle el título del anime
                        nom_low = r["nombre"].lower()
                        if any(x in nom_low for x in ["streamtape", "stape", "doodstream", "mixdrop", "video", "mega", "sw", "streamwish", "medixiru"]):
                            ext = r.get("ext", "mp4")
                            r["titulo"] = title_full
                            r["nombre"] = f"{title_full}.{ext}"
                        resultados.append(r)
            except Exception as e:
                logger.debug(f"Error resolviendo servidor {s_name}: {e}")
                continue
                
        if not resultados:
            raise ValueError("No se pudo extraer ningún enlace de los servidores disponibles.")
            
        return resultados
    except Exception as e:
        raise RuntimeError(f"Error AnimeFLV: {e}")

def _resolver_nekoanime(url: str, headers: dict = None) -> list:
    """
    NekoAnime no expone iframes en el HTML inicial. Su VideoPlayer hace POST
    a la misma URL con nekocode y devuelve un endpoint HLS local temporal.
    """
    import json
    import requests

    session = requests.Session()
    base_headers = {
        "User-Agent": _ua(),
        "Accept": "text/html,*/*;q=0.9",
        "Accept-Language": "es-ES,es;q=0.9",
    }
    if headers:
        base_headers.update(headers)

    resp = session.get(url, headers=base_headers, timeout=20)
    resp.raise_for_status()
    html = resp.text

    m = re.search(r'<meta[^>]+property=["\']nekocode["\'][^>]+content=["\']([^"\']+)', html, re.I)
    if not m:
        raise RuntimeError("No se encontró nekocode en la página de NekoAnime.")
    nekocode = m.group(1)

    post_headers = {
        **base_headers,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": url,
        "Origin": "https://nekoanime.mx",
    }
    info_resp = session.post(
        url,
        headers=post_headers,
        data={"FirstGet": "true", "InfoApi": "true", "nekocode": nekocode},
        timeout=20,
    )
    info_resp.raise_for_status()
    info = info_resp.json()

    servers = json.loads(info.get("servers") or "[]")
    if not servers:
        raise RuntimeError("NekoAnime no devolvió servidores disponibles.")

    api_key = info.get("randomApiKey") or nekocode
    data = info.get("data") or {}
    episodes = json.loads(info.get("episodes") or "[]")
    episode_number = ""
    for ep in episodes:
        if len(ep) >= 3 and ep[2] is True:
            episode_number = str(ep[0])
            break

    title = data.get("title") or "NekoAnime"
    display_title = f"{title} Episodio {episode_number}".strip() if episode_number else title
    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", display_title).strip() or "NekoAnime"
    resultados = []

    for server in servers:
        try:
            src, quality, srvid = server[0], server[1], server[2]
            media_resp = session.post(
                url,
                headers=post_headers,
                data={"srvid": srvid, "src": src, "nekocode": api_key},
                timeout=20,
            )
            media_resp.raise_for_status()
            media = media_resp.json()
            if not media.get("local"):
                continue

            slash = media.get("slash") or "/"
            media_url = (
                media["server"].rstrip("/") + slash +
                media["type"].strip("/") + slash +
                media["id"].strip("/") + slash +
                media["numbercod"].strip("/") + slash +
                media["session"].strip("/") + slash
            )
            hls_headers = {
                "User-Agent": _ua(),
                "Referer": url,
                "Origin": "https://nekoanime.mx",
            }
            manifest_resp = session.get(media_url, headers=hls_headers, timeout=20, allow_redirects=True)
            manifest_resp.raise_for_status()
            if "#EXTM3U" not in manifest_resp.text[:200]:
                continue

            resultados.append({
                "url": manifest_resp.url,
                "titulo": display_title,
                "nombre": safe_title + ".mp4",
                "ext": "m3u8",
                "resolucion": str(quality or ""),
                "formato_id": "hls",
                "referer": url,
                "embed_url": url,
                "headers": hls_headers,
            })
        except Exception as exc:
            logger.debug(f"NekoAnime server failed: {exc}")

    if not resultados:
        raise RuntimeError("No se pudo obtener HLS desde NekoAnime.")
    return resultados

def _resolver_tryembed(url: str, headers: dict = None) -> list:
    """
    TryEmbed usa /api/stream_data y tokens temporales /s/<token>.m3u8.
    Devolvemos una sola opción: el primer proveedor/calidad disponible.
    """
    import base64
    import json
    import requests
    from urllib.parse import urlparse

    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.split("/") if p]
    anilist_id = episode = audio = ""

    if len(path_parts) >= 5 and path_parts[0] == "embed" and path_parts[1] == "anime":
        anilist_id, episode, audio = path_parts[2], path_parts[3], path_parts[4]
    else:
        html_headers = {
            "User-Agent": _ua(),
            "Referer": "https://hianime.ms/",
        }
        if headers:
            html_headers.update(headers)
        html = requests.get(url, headers=html_headers, timeout=20).text
        m = re.search(r'window\.RAW_PAYLOAD=["\']([^"\']+)', html)
        if not m:
            raise RuntimeError("No se encontró payload de TryEmbed.")
        payload = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
        meta = payload.get("meta") or {}
        anilist_id = str(meta.get("anilist_id") or "")
        episode = str(meta.get("episode") or "")
        audio = str(meta.get("audio") or "sub")

    if not anilist_id or not episode:
        raise RuntimeError("URL TryEmbed incompleta.")

    origin = f"{parsed.scheme}://{parsed.netloc}"
    referer_url = url
    api_headers = {
        "User-Agent": _ua(),
        "Accept": "application/json,text/plain,*/*",
        "Referer": referer_url,
        "Origin": origin,
    }
    if headers:
        api_headers.update(headers)

    api_url = f"{origin}/api/stream_data"
    resp = requests.get(
        api_url,
        headers=api_headers,
        params={"id": anilist_id, "episode": episode, "audio": audio or "sub"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("error"):
        raise RuntimeError(str(data["error"]))

    providers = data.get("providers") or []
    for provider in providers:
        qualities = provider.get("qualities") or []
        for quality in qualities:
            token = quality.get("token") or quality.get("fallbackToken")
            if not token:
                continue
            hls_url = f"{origin}/s/{token}.m3u8"
            hls_headers = {
                "User-Agent": _ua(),
                "Referer": referer_url,
                "Origin": origin,
            }
            check = requests.get(hls_url, headers=hls_headers, timeout=30, allow_redirects=True)
            check.raise_for_status()
            if "#EXTM3U" not in check.text[:200]:
                continue

            title = data.get("title") or data.get("animeTitle") or "TryEmbed"
            safe_title = re.sub(r'[\\/:*?"<>|]+', "_", title).strip() or "TryEmbed"
            return [{
                "url": check.url,
                "titulo": title,
                "nombre": safe_title + ".mp4",
                "ext": "m3u8",
                "resolucion": quality.get("name") or "",
                "formato_id": "hls",
                "referer": referer_url,
                "embed_url": url,
                "headers": hls_headers,
            }]

    raise RuntimeError("No se pudo obtener HLS desde TryEmbed.")

def _resolver_animeplanet(url: str, headers: dict = None) -> list:
    import requests

    req_headers = {
        "User-Agent": _ua(),
        "Accept": "text/html,*/*;q=0.9",
        "Accept-Language": "es-ES,es;q=0.9",
    }
    if headers:
        req_headers.update(headers)
    html = requests.get(url, headers=req_headers, timeout=20).text
    m = re.search(r'https://www\.youtube\.com/embed/[^"\']+', html, re.I)
    if not m:
        raise RuntimeError("Anime-Planet no devolvió iframe de YouTube.")
    return resolver_url(m.group(0), referer=url, headers=headers)

def _resolver_hianime(url: str, headers: dict = None) -> list:
    import html as html_lib
    import requests

    req_headers = {
        "User-Agent": _ua(),
        "Accept": "text/html,*/*;q=0.9",
        "Accept-Language": "es-ES,es;q=0.9",
    }
    if headers:
        req_headers.update(headers)
    html = requests.get(url, headers=req_headers, timeout=25).text
    title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
    page_title = ""
    if title_match:
        page_title = re.sub(r"\s+", " ", title_match.group(1)).strip()
        page_title = re.sub(r"^Watch\s+", "", page_title, flags=re.I)
        page_title = re.sub(r"\s+online\s+in\s+HD.*$", "", page_title, flags=re.I)
        page_title = re.sub(r"\s+Sub/Dub\s+-.*$", "", page_title, flags=re.I)
        page_title = page_title.strip(" -") or ""
    safe_page_title = re.sub(r'[\\/:*?"<>|]+', "_", page_title).strip()

    server_urls = [
        html_lib.unescape(m.group(1))
        for m in re.finditer(r'data-server-url=["\']([^"\']+)["\']', html, re.I)
        if m.group(1).startswith("http")
    ]
    if not server_urls:
        raise RuntimeError("Hianime no devolvió servidores embebidos.")

    server_urls.sort(key=lambda item: 0 if "tryembed.us.cc" in item.lower() else 1)
    last_error = None
    for server_url in server_urls:
        try:
            streams = resolver_url(server_url, referer=url, headers=headers)
            if safe_page_title:
                for stream in streams:
                    stream["titulo"] = page_title
                    stream["nombre"] = safe_page_title + ".mp4"
            return streams
        except Exception as exc:
            last_error = exc
            logger.debug(f"Hianime server failed: {server_url}: {exc}")
    raise RuntimeError(f"No se pudo resolver ningún servidor Hianime: {last_error}")

def _resolver_hentaila(url: str, headers: dict = None) -> list:
    import requests

    req_headers = {
        "User-Agent": _ua(),
        "Accept": "text/html,*/*;q=0.9",
        "Accept-Language": "es-ES,es;q=0.9",
    }
    if headers:
        req_headers.update(headers)
    html = requests.get(url, headers=req_headers, timeout=20).text
    mirrors = re.findall(r'\{server:"([^"]+)",url:"(https?://[^"]+)"\}', html)
    if not mirrors:
        raise RuntimeError("HentaiLA no devolvió mirrors embebidos.")

    priority = ["yourupload", "mega", "mp4upload", "voe", "netu", "fireload"]
    mirrors.sort(key=lambda item: next((i for i, p in enumerate(priority) if p in (item[0] + item[1]).lower()), 99))
    last_error = None
    hvidserv_mirror = None
    for server, mirror_url in mirrors:
        mirror_low = (server + " " + mirror_url).lower()
        # Saltar servidores problemáticos pero guardar hvidserv para intentarlo al final
        if any(x in mirror_low for x in ["ghbrisk", "streamwish", "vip"]):
            continue
        if "hvidserv" in mirror_low:
            hvidserv_mirror = (server, mirror_url)
            continue
        try:
            return resolver_url(mirror_url, referer=url, headers=headers)
        except Exception as exc:
            last_error = exc
            logger.debug(f"HentaiLA mirror failed: {server} {mirror_url}: {exc}")
    # Si todos los mirrors prioritarios fallaron, intentar con hvidserv
    if hvidserv_mirror:
        server, mirror_url = hvidserv_mirror
        logger.debug(f"HentaiLA intentando hvidserv como fallback: {mirror_url}")
        try:
            res = _resolver_hvidserv(mirror_url, headers=headers)
            if res:
                return res
        except Exception as exc:
            last_error = exc
            logger.debug(f"HentaiLA hvidserv failed: {exc}")
    raise RuntimeError(f"No se pudo resolver ningún mirror HentaiLA por backend: {last_error}")

def _resolver_streamtape(url: str, headers: dict = None) -> list:
    """
    StreamTape bloquea peticiones Python puras (devuelve HTML vacio).
    Estrategia: intentar extraer el link con yt-dlp primero,
    y como fallback construir la URL de descarga directa conocida.
    """
    import urllib.request

    # Normalizar URL: /v/ -> /e/
    if "/v/" in url and "/e/" not in url:
        url = url.replace("/v/", "/e/")

    ua = _ua()

    # 1. Intentar con yt-dlp (la forma mas robusta)
    res = extraer_con_ytdlp(url, referer="https://www4.animeflv.net/", headers=headers)
    if res:
        return res

    # 2. Fetch con headers de navegador completos (incluyendo cookies vacias)
    req_headers = {
        "User-Agent": ua,
        "Referer": "https://www4.animeflv.net/",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
        "Accept-Encoding": "identity",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
    }
    if headers: req_headers.update(headers)
    
    try:
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        if not html:
            raise ValueError("HTML vacio")

        video_url = _extraer_streamtape_get_video(html)
        if not video_url:
            logger.debug(f"[StreamTape] No se encontro patron de link en {url}")
            return []

        video_url = corregir_url(video_url)
        nombre = f"streamtape_{int(time.time())}.mp4"
        
        res_headers = {"User-Agent": ua, "Referer": url}
        if headers: res_headers.update(headers)
        
        return [{
            "url": video_url, "titulo": nombre, "nombre": nombre,
            "ext": "mp4", "resolucion": "", "formato_id": "direct",
            "referer": url, "embed_url": url,
            "headers": res_headers
        }]
    except Exception as e:
        logger.error(f"[StreamTape] Error: {e}")
        return []

def _extraer_streamtape_get_video(html: str) -> str:
    """
    Evalua de forma limitada las asignaciones innerHTML que StreamTape usa para
    armar /get_video con concatenaciones y cadenas .substring(N).
    """
    for m in re.finditer(r'innerHTML\s*=\s*([^;]+);', html):
        expr = m.group(1)
        if "get_video" not in expr and "streamtape" not in expr:
            continue
        parts = []
        for token in re.finditer(r'\(?\s*([\'"])(.*?)\1\s*\)?((?:\.substring\(\d+\))*)', expr):
            value = token.group(2)
            for skip in re.findall(r'\.substring\((\d+)\)', token.group(3) or ""):
                value = value[int(skip):]
            parts.append(value)
        candidate = "".join(parts)
        if "get_video" in candidate:
            candidate = corregir_url(_normalizar_streamtape_video_url(candidate))
            if re.search(r'/get_video\?id=', candidate):
                return candidate

    m = re.search(r'["\']((?://|/)?streamtape\.com/get_video[^\s"\'<>]+)', html)
    if m:
        return _normalizar_streamtape_video_url(m.group(1))

    return ""

def _normalizar_streamtape_video_url(video_url: str) -> str:
    video_url = video_url.strip()
    if video_url.startswith("//"):
        video_url = "https:" + video_url
    elif video_url.startswith("/streamtape.com/"):
        video_url = "https://" + video_url.lstrip("/")
    elif video_url.startswith("/"):
        video_url = "https://streamtape.com" + video_url
    elif video_url.startswith("streamtape."):
        video_url = "https://" + video_url
    elif not video_url.startswith("http"):
        video_url = "https://streamtape.com/" + video_url.lstrip("/")

    video_url = video_url.replace("https://streamtape.com/streamtape.com/", "https://streamtape.com/")
    video_url = video_url.replace("https://streamtape.com//streamtape.com/", "https://streamtape.com/")
    return video_url

def _resolver_medixiru(url: str, headers: dict = None) -> list:
    """Medixiru es un HLS provider."""
    import urllib.request
    try:
        ua = _ua()
        req_headers = {"User-Agent": ua, "Referer": "https://www4.animeflv.net/"}
        if headers: req_headers.update(headers)
        
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
            
        # Buscar el archivo m3u8
        m3u8_match = re.search(r'file:\s*["\'](https?://[^"\']+\.m3u8[^"\']*)["\']', html)
        if not m3u8_match:
            # Reintentar con otro patrón
            m3u8_match = re.search(r'["\'](https?://[^"\']+\.m3u8[^"\']*)["\']', html)
            
        if m3u8_match:
            video_url = m3u8_match.group(1)
            nombre = f"medixiru_{int(time.time())}.mp4"
            
            res_headers = {"User-Agent": ua, "Referer": url}
            if headers: res_headers.update(headers)
            
            return [{
                "url": video_url, "titulo": nombre, "nombre": nombre,
                "ext": "m3u8", "resolucion": "", "formato_id": "hls",
                "referer": url, "embed_url": url,
                "headers": res_headers
            }]
        return []
    except Exception as e:
        logger.error(f"Error en _resolver_medixiru: {e}")
        return []

def _resolver_streamwish(url: str, headers: dict = None) -> list:
    import urllib.request
    try:
        html, final_url = _fetch_embed_html(url, headers_ext=headers)
        if not html: return []
        
        # StreamWish suele usar packs de JS
        unpacked = _unpack_packer(html)
        
        # Buscar m3u8
        m3u8_matches = re.findall(r'https?://[^\s\'"<>\\]+\.m3u8[^\s\'"<>\\]*', unpacked)
        if m3u8_matches:
            video_url = m3u8_matches[0]
            nombre = f"streamwish_{int(time.time())}.mp4"
            
            res_headers = {"User-Agent": _ua(), "Referer": final_url}
            if headers: res_headers.update(headers)
            
            return [{
                "url": video_url, "titulo": nombre, "nombre": nombre,
                "ext": "m3u8", "resolucion": "", "formato_id": "hls",
                "referer": final_url, "embed_url": url,
                "headers": res_headers
            }]
            
        # Fallback a mp4
        mp4_matches = re.findall(r'https?://[^\s\'"<>\\]+\.mp4[^\s\'"<>\\]*', unpacked)
        if mp4_matches:
            video_url = mp4_matches[0]
            nombre = f"streamwish_{int(time.time())}.mp4"
            
            res_headers = {"User-Agent": _ua(), "Referer": final_url}
            if headers: res_headers.update(headers)
            
            return [{
                "url": video_url, "titulo": nombre, "nombre": nombre,
                "ext": "mp4", "resolucion": "", "formato_id": "direct",
                "referer": final_url, "embed_url": url,
                "headers": res_headers
            }]
        return []
    except Exception:
        return []

def _resolver_playnixes(url: str, headers: dict = None) -> list:
    """
    Playnixes / hglamioz — HLS provider usado en AnimeFLV.
    El sitio requiere cabeceras de navegador específicas; yt-dlp es
    el método más fiable. Si falla, se intenta extracción manual.
    """
    ua = _ua()
    ref = "https://www4.animeflv.net/"

    # 1. yt-dlp como primera opción
    res = extraer_con_ytdlp(url, referer=ref, headers=headers)
    if res:
        return res

    # 2. Fetch manual con headers de navegador completos
    import urllib.request
    req_headers = {
        "User-Agent": ua,
        "Referer": ref,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Sec-Fetch-Dest": "iframe",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "cross-site",
    }
    if headers: req_headers.update(headers)
    
    try:
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            final_url = resp.url

        if not html:
            logger.debug(f"[Playnixes] HTML vacío para {url}")
            return []

        # Desofuscar si hay packer
        unpacked = _unpack_packer(html)

        # Buscar m3u8 (CDN hglamioz / premilkyway)
        m3u8s = re.findall(
            r'https?://(?:hglamioz|premilkyway|hgplaycdn)[^\s\'"<>\\]+\.m3u8[^\s\'"<>\\]*',
            unpacked
        )
        if not m3u8s:
            m3u8s = re.findall(r'https?://[^\s\'"<>\\]+\.m3u8[^\s\'"<>\\]*', unpacked)

        if m3u8s:
            video_url = m3u8s[0]
            nombre = f"playnixes_{int(time.time())}.mp4"
            
            res_headers = {
                "User-Agent": ua,
                "Referer": final_url,
                "Origin": "https://playnixes.com"
            }
            if headers: res_headers.update(headers)
            
            return [{
                "url": video_url, "titulo": nombre, "nombre": nombre,
                "ext": "m3u8", "resolucion": "", "formato_id": "hls",
                "referer": final_url, "embed_url": url,
                "headers": res_headers
            }]

        # Buscar mp4 como fallback
        mp4s = re.findall(r'https?://[^\s\'"<>\\]+\.mp4[^\s\'"<>\\]*', unpacked)
        if mp4s:
            nombre = f"playnixes_{int(time.time())}.mp4"
            
            res_headers = {"User-Agent": ua, "Referer": final_url}
            if headers: res_headers.update(headers)
            
            return [{
                "url": mp4s[0], "titulo": nombre, "nombre": nombre,
                "ext": "mp4", "resolucion": "", "formato_id": "direct",
                "referer": final_url, "embed_url": url,
                "headers": res_headers
            }]

        logger.debug(f"[Playnixes] Sin media en {url}, HTML len={len(html)}")
        return []

    except Exception as e:
        logger.error(f"[Playnixes] Error: {e}")
        return []


def _resolver_hvidserv(url: str, headers: dict = None) -> list:
    """
    hvidserv.com — HLS provider que usa JW Player.
    El patrón es simple: /play/ID → /m3u8/ID devuelve un manifest m3u8
    con segmentos en /segs/ID/.
    """
    import urllib.request
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        path = parsed.path.rstrip("/")
        # Extraer el ID del path: /play/ID o /m3u8/ID
        path_parts = [p for p in path.split("/") if p]
        if not path_parts:
            return []
        video_id = path_parts[-1]
        if not video_id or len(video_id) < 8:
            return []

        m3u8_url = f"https://cdn.hvidserv.com/m3u8/{video_id}"
        
        ua = _ua()
        ref = "https://hentaila.com/"
        req_headers = {
            "User-Agent": ua,
            "Referer": ref,
            "Accept": "text/html,*/*;q=0.9",
            "Accept-Language": "es-ES,es;q=0.9",
        }
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(m3u8_url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            content = resp.read().decode("utf-8", errors="ignore")

        if "#EXTM3U" not in content[:200]:
            logger.debug(f"[hvidserv] No es un manifest m3u8 válido: {m3u8_url}")
            return []

        nombre = f"hvidserv_{video_id}.mp4"
        res_headers = {"User-Agent": ua, "Referer": ref}
        if headers:
            res_headers.update(headers)

        return [{
            "url": m3u8_url,
            "titulo": nombre,
            "nombre": nombre,
            "ext": "m3u8",
            "resolucion": "",
            "formato_id": "hls",
            "referer": ref,
            "embed_url": url,
            "headers": res_headers,
        }]
    except Exception as e:
        logger.error(f"[hvidserv] Error: {e}")
        return []


def _resolver_fireload(url: str, headers: dict = None) -> list:
    """
    FireLoad — Almacenamiento de archivos.
    El HTML incluye window.Fl con dlink que contiene la URL directa del mp4.
    """
    import urllib.request
    import json

    try:
        ua = _ua()
        req_headers = {
            "User-Agent": ua,
            "Referer": "https://hentaila.com/",
            "Accept": "text/html,*/*;q=0.9",
        }
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        # Extraer window.Fl = {"dlink": "...", ...}
        match = re.search(r'window\.Fl\s*=\s*(\{[^}]+\})', html)
        if not match:
            logger.debug(f"[FireLoad] No se encontró window.Fl en HTML")
            return []

        fl_data = json.loads(match.group(1))
        video_url = fl_data.get("dlink", "")
        if not video_url:
            return []

        if not video_url.startswith("http"):
            # Construir URL completa si es relativa
            from urllib.parse import urlparse
            parsed = urlparse(url)
            video_url = f"{parsed.scheme}://{parsed.netloc}{video_url}"

        nombre = f"fireload_{int(time.time())}.mp4"
        res_headers = {"User-Agent": ua, "Referer": url}
        if headers:
            res_headers.update(headers)

        return [{
            "url": video_url,
            "titulo": nombre,
            "nombre": nombre,
            "ext": "mp4",
            "resolucion": "",
            "formato_id": "direct",
            "referer": url,
            "embed_url": url,
            "headers": res_headers,
        }]
    except Exception as e:
        logger.error(f"[FireLoad] Error: {e}")
        return []


def _resolver_netu(url: str, headers: dict = None) -> list:
    """
    Netu / hqq.ac — Reproductor HLS con JW Player.
    El HTML contiene URLs m3u8 en scripts embebidos.
    """
    import urllib.request

    try:
        ua = _ua()
        req_headers = {
            "User-Agent": ua,
            "Referer": "https://hentaila.com/",
            "Accept": "text/html,*/*;q=0.9",
        }
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        # Buscar URLs m3u8 directas en el HTML
        m3u8_urls = re.findall(r'https?://[^\"\'\s<>]+\.m3u8[^\"\'\s<>]*', html, re.I)
        if not m3u8_urls:
            logger.debug(f"[Netu] No se encontraron URLs m3u8 en HTML")
            return []

        video_url = m3u8_urls[0]
        nombre = f"netu_video_{int(time.time())}.mp4"
        res_headers = {"User-Agent": ua, "Referer": url}
        if headers:
            res_headers.update(headers)

        return [{
            "url": video_url,
            "titulo": nombre,
            "nombre": nombre,
            "ext": "m3u8",
            "resolucion": "",
            "formato_id": "hls",
            "referer": url,
            "embed_url": url,
            "headers": res_headers,
        }]
    except Exception as e:
        logger.error(f"[Netu] Error: {e}")
        return []


def _resolver_voe(url: str, headers: dict = None) -> list:
    """
    VOE / bryantenunder — Reproductor protegido con Datadome (anti-bot).
    No se puede extraer con Python puro ni yt-dlp.
    El usuario debe reproducir el video en su navegador para que
    la extensión capture el stream HLS automáticamente.
    """
    # 1. Intentar yt-dlp (rara vez funciona, pero vale intentar)
    res = extraer_con_ytdlp(url, referer="https://hentaila.com/", headers=headers)
    if res:
        return res

    # 2. Extracción manual desde HTML (casi siempre falla por Datadome)
    import urllib.request

    try:
        ua = _ua()
        req_headers = {
            "User-Agent": ua,
            "Referer": "https://hentaila.com/",
            "Accept": "text/html,*/*;q=0.9",
            "Accept-Language": "es-ES,es;q=0.9",
        }
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        # Buscar m3u8 o mp4 en HTML
        m3u8s = re.findall(r'https?://[^\"\'\s<>]+\.m3u8[^\"\'\s<>]*', html, re.I)
        mp4s = re.findall(r'https?://[^\"\'\s<>]+\.mp4[^\"\'\s<>]*', html, re.I)

        video_url = ""
        if m3u8s:
            video_url = m3u8s[0]
            ext = "m3u8"
            fmt = "hls"
        elif mp4s:
            video_url = mp4s[0]
            ext = "mp4"
            fmt = "direct"
        else:
            # Buscar en scripts ofuscados
            unpacked = _unpack_packer(html)
            m3u8s = re.findall(r'https?://[^\s\'"<>\\]+\.m3u8[^\s\'"<>\\]*', unpacked)
            if m3u8s:
                video_url = m3u8s[0]
                ext = "m3u8"
                fmt = "hls"

        if not video_url:
            logger.debug(f"[VOE] No se encontró video en HTML")
            raise RuntimeError(
                "Voe.sx está protegido con Datadome anti-bots. "
                "No se puede extraer el video automáticamente.\n\n"
                "✅ Solución: Abre el enlace de Voe en tu navegador, "
                "reproduce el video y la extensión de Doloawerd capturará "
                "el stream automáticamente."
            )

        nombre = f"voe_video_{int(time.time())}.{ext}"
        res_headers = {"User-Agent": ua, "Referer": url}
        if headers:
            res_headers.update(headers)

        return [{
            "url": video_url,
            "titulo": nombre,
            "nombre": nombre,
            "ext": ext,
            "resolucion": "",
            "formato_id": fmt,
            "referer": url,
            "embed_url": url,
            "headers": res_headers,
        }]
    except RuntimeError:
        raise
    except Exception as e:
        logger.error(f"[VOE] Error: {e}")
        raise RuntimeError(
            f"Voe.sx está protegido con Datadome anti-bots. "
            f"No se puede extraer el video automáticamente.\n\n"
            f"✅ Solución: Abre el enlace de Voe en tu navegador, "
            f"reproduce el video y la extensión de Doloawerd capturará "
            f"el stream automáticamente.\n\n"
            f"Detalle técnico: {e}"
        )


class DeepScanner:
    """Escáner agresivo que busca medios en iframes y scripts recursivamente."""
    def __init__(self, max_depth: int = 2):
        self.max_depth = max_depth
        self.vistos = set()
        self.resultados = []

    def scan(self, url: str, referer: str = "", depth: int = 0, headers: dict = None) -> list[dict]:
        if depth > self.max_depth or url in self.vistos:
            return []
        self.vistos.add(url)
        
        html, final_url = _fetch_embed_html(url, referer, headers_ext=headers)
        if not html:
            return []
            
        # 1. Extraer medios directos de este HTML
        media_urls = _extraer_urls_de_html_embed(html, final_url)
        for mu in media_urls:
            self._agregar_resultado(mu, final_url, url, headers=headers)
            
        # 2. Buscar iframes y escanearlos
        if depth < self.max_depth:
            iframes = re.findall(r'<iframe[^>]+src=["\'](https?://[^"\']+)["\']', html, re.I)
            for iframe_url in iframes:
                self.scan(iframe_url, final_url, depth + 1, headers=headers)
                
        return self.resultados

    def _agregar_resultado(self, url: str, referer: str, embed_url: str, headers: dict = None):
        url = corregir_url(url)
        low = url.lower().split("?")[0]
        ext = "mp4"
        if low.endswith(".m3u8") or "/hls" in low: ext = "m3u8"
        elif low.endswith(".mpd") or "/dash" in low: ext = "mpd"
        elif "." in low: ext = low.split(".")[-1]
        
        if ext not in _MEDIA_EXTENSIONS and not any(x in low for x in ["/stream/", "/video/"]):
            return

        res_headers = {"User-Agent": _ua(), "Referer": referer}
        if headers: res_headers.update(headers)

        res = {
            "url": url, "titulo": "video_detectado", "nombre": f"video_{int(time.time())}.{ext}",
            "ext": ext, "resolucion": "",
            "formato_id": "hls" if ext == "m3u8" else ("dash" if ext == "mpd" else "direct"),
            "referer": referer, "embed_url": embed_url,
            "headers": res_headers
        }
        # Evitar duplicados por URL final
        if not any(r["url"] == url for r in self.resultados):
            self.resultados.append(res)

def deep_scan(url: str, referer: str = "", headers: dict = None) -> list[dict]:
    return DeepScanner().scan(url, referer, headers=headers)

def resolver_url(url: str, referer: str = "", headers: dict = None) -> list:
    url = corregir_url(url)
    
    # ── 0. Sitios especializados (AnimeFLV, Newsophon, Dood, Mixdrop) ───────
    url_low = url.lower()

    if "anime-planet.com" in url_low:
        return _resolver_animeplanet(url, headers=headers)
    if "hianime.ms" in url_low:
        return _resolver_hianime(url, headers=headers)
    if "hentaila.com/media/" in url_low:
        return _resolver_hentaila(url, headers=headers)
    if "nekoanime.mx" in url_low:
        return _resolver_nekoanime(url, headers=headers)
    if "tryembed.us.cc" in url_low:
        return _resolver_tryembed(url, headers=headers)
    if "dood" in url_low:
        return _resolver_dood(url, headers=headers)
    if "mixdrop" in url_low:
        return _resolver_mixdrop(url, headers=headers)
    if "streamtape" in url_low:
        res = _resolver_streamtape(url, headers=headers)
        if res:
            return res
        raise RuntimeError(f"No se pudo extraer stream de StreamTape: {url}")
    if "streamwish" in url_low or "wish.gy" in url_low or "awish" in url_low or "wishembed" in url_low:
        res = _resolver_streamwish(url, headers=headers)
        if res:
            return res
        raise RuntimeError("Streamwish activó protección anti-bots (Cloudflare). Reproduce el video en tu navegador y Doloawerd capturará el enlace real automáticamente.")
    if "mega" in url_low or url.startswith("!"):
        return _resolver_mega(url)
    if "medixiru" in url_low:
        return _resolver_medixiru(url, headers=headers)
    if "playnixes" in url_low or "hglamioz" in url_low:
        return _resolver_playnixes(url, headers=headers)
    if "hvidserv" in url_low:
        res = _resolver_hvidserv(url, headers=headers)
        if res:
            return res
        raise RuntimeError(f"No se pudo extraer stream de hvidserv: {url}")
    if "hqq.ac" in url_low or "netu" in url_low:
        res = _resolver_netu(url, headers=headers)
        if res:
            return res
        raise RuntimeError(f"No se pudo extraer stream de Netu: {url}")
    if "fireload" in url_low:
        res = _resolver_fireload(url, headers=headers)
        if res:
            return res
        raise RuntimeError(f"No se pudo extraer stream de FireLoad: {url}")
    if "voe.sx" in url_low:
        res = _resolver_voe(url, headers=headers)
        if res:
            return res
        raise RuntimeError(f"No se pudo extraer stream de Voe: {url}")

    low = url_low.split("?")[0]

    # ── 1. m3u8 directo ────────────────────────────────────────────────────
    if low.endswith(".m3u8") or low.endswith(".m3u"):
        return extraer_m3u8_directo(url, referer)

    # ── 2. Embed conocido (StreamWish, Streamtape, etc.) ──────────────────
    if _es_embed_conocido(url):
        # Intentar con el referer recibido y con referers alternativos
        referers_a_probar = [referer] if referer else []
        referers_a_probar += [
            "https://www4.animeflv.net/",
            "https://animeflv.net/",
            "https://www.google.com/",
        ]
        for ref in referers_a_probar:
            html, final_url = _fetch_embed_html(url, ref, headers_ext=headers)
            if not html:
                continue
            media_urls = _extraer_urls_de_html_embed(html, final_url)
            if media_urls:
                from urllib.parse import urlparse, unquote
                from pathlib import Path
                resultados = []
                for mu in media_urls:
                    mu   = corregir_url(mu)
                    mlow = mu.lower().split("?")[0]
                    ext  = ("m3u8" if (mlow.endswith(".m3u8") or
                            "/hls" in mlow or "/stream/" in mlow) else "mp4")
                    stem = Path(unquote(urlparse(mu).path)).stem or "video"
                    
                    res_headers = {"User-Agent": _ua(), "Referer": final_url or ref}
                    if headers: res_headers.update(headers)
                    
                    resultados.append({
                        "url": mu, "titulo": stem, "nombre": stem + ".mp4",
                        "ext": ext, "resolucion": "",
                        "formato_id": "hls" if ext == "m3u8" else "direct",
                        "referer": final_url or ref,
                        "embed_url": url, # Guardar la URL original para re-resolver si expira
                        "headers": res_headers,
                    })
                logger.debug(f"resolver_url embed OK: {len(resultados)} streams de {url}")
                return resultados
        # Si todos los intentos fallaron, NO hacer fallback a descarga directa
        # (descargaría el HTML). Lanzar error descriptivo.
        raise RuntimeError(
            f"No se pudo extraer stream de {url}. "
            "El reproductor puede requerir login o la URL expiró."
        )

    # ── 3. yt-dlp para sitios genéricos ───────────────────────────────────
    resultados = extraer_con_ytdlp(url, referer, headers=headers)
    if resultados:
        return resultados

    # ── 4. Fallback: descarga directa solo si NO parece una página HTML ────
    from urllib.parse import urlparse, unquote
    from pathlib import Path
    path_lower = urlparse(url).path.lower()
    parece_html = (
        path_lower.endswith(".html") or path_lower.endswith(".htm")
        or "/" in path_lower.rstrip("/").split("/")[-1] == ""  # sin extensión
        or not Path(urlparse(url).path).suffix  # sin extensión
    )
    if parece_html:
        raise RuntimeError(
            f"La URL parece una página web, no un archivo descargable: {url}"
        )
    nombre = _nombre_real_simple(url) or (Path(urlparse(url).path).name or "descarga")
    
    res_headers = {"User-Agent": _ua(), "Referer": referer}
    if headers: res_headers.update(headers)
    
    return [{
        "url": url, "titulo": nombre, "nombre": nombre,
        "ext": Path(nombre).suffix.lstrip(".") or "mp4",
        "resolucion": "", "formato_id": "direct",
        "referer": referer, "headers": res_headers,
    }]

def extraer_m3u8_directo(url: str, referer: str = "") -> list:
    nombre = Path(urlparse(url).path).name or f"stream_{int(time.time())}.m3u8"
    if not nombre.endswith(".m3u8"): nombre += ".m3u8"
    return [{
        "url": url, "titulo": nombre, "nombre": nombre,
        "ext": "m3u8", "resolucion": "", "formato_id": "hls",
        "referer": referer,
        "headers": {"User-Agent": _ua(), "Referer": referer},
    }]


def _nombre_real_simple(url: str):
    import urllib.request
    try:
        req = urllib.request.Request(url, method="HEAD",
                                     headers={"User-Agent": _ua()})
        with urllib.request.urlopen(req, timeout=6) as r:
            cd = r.headers.get("Content-Disposition", "")
        m = re.search(r"filename[*]?\s*=\s*(?:UTF-8'')?([^\s;\"'\\r\\n]+)", cd, re.I)
        if m:
            from urllib.parse import unquote
            return unquote(m.group(1).strip("\"'"))
    except Exception:
        pass
    return None

class ResolutorAsync:
    def __init__(self, url, referer, headers=None, on_result=None, on_error=None):
        self.url = url; self.referer = referer; self.headers = headers
        self.on_result = on_result; self.on_error = on_error
        threading.Thread(target=self._run, daemon=True).start()
    def _run(self):
        try:
            r = resolver_url(self.url, self.referer, headers=self.headers)
            if self.on_result: self.on_result(r)
        except Exception as exc:
            if self.on_error: self.on_error(str(exc))

# ── Dominios que requieren descarga directa con yt-dlp (no solo extracción) ──
_YTDLP_DOWNLOAD_DOMINIOS = {
    "youtube.com", "youtu.be", "googlevideo.com",
    "twitter.com", "x.com", "instagram.com",
    "tiktok.com", "facebook.com", "vimeo.com",
    "dailymotion.com", "twitch.tv", "mp4upload.com",
}

def _es_sitio_ytdlp(url: str) -> bool:
    h = url.lower()
    return any(d in h for d in _YTDLP_DOWNLOAD_DOMINIOS)

def _es_youtube(url: str) -> bool:
    h = url.lower()
    return "youtube.com" in h or "youtu.be" in h

def descargar_con_ytdlp(url: str, destino_dir: str, referer: str = "",
                         progreso_cb=None, cancelado_event=None, audio_only: bool = False,
                         titulo_cb=None, nombre_fijo: str | None = None,
                         headers: dict | None = None) -> dict:
    """
    Descarga directamente con yt-dlp (sin extraer URL manualmente).
    Retorna {"ok": True, "ruta": "...", "nombre": "..."} o {"ok": False, "error": "..."}
    """
    try:
        import yt_dlp
    except ImportError:
        return {"ok": False, "error": "yt-dlp no instalado. Ejecuta: pip install yt-dlp"}

    import os
    from pathlib import Path

    class _Logger:
        def debug(self, msg): pass
        def warning(self, msg): pass
        def error(self, msg): logger.debug(f"yt-dlp: {msg}")

    ruta_final = [None]
    titulo_detectado = [None]

    def hook(d):
        if cancelado_event and cancelado_event.is_set():
            raise Exception("Descarga cancelada por el usuario")

        # Capturar título lo antes posible
        if not titulo_detectado[0]:
            info = d.get("info_dict", {})
            title = info.get("title") or info.get("track")
            if title:
                titulo_detectado[0] = title
                if titulo_cb:
                    titulo_cb(title)

        # Para video (no audio), capturar ruta al terminar la descarga
        # Para audio_only NO capturamos aquí: el archivo aún es .webm/.m4a, no .mp3
        if d["status"] == "finished" and not audio_only:
            fn = d.get("filename") or d.get("info_dict", {}).get("_filename")
            if fn:
                ruta_final[0] = fn

        if progreso_cb and d["status"] == "downloading":
            total    = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            descarg  = d.get("downloaded_bytes") or 0
            progreso_cb(descarg, total)

    def postprocessor_hook(d):
        """Se llama DESPUÉS de que FFmpeg termina — aquí la ruta ya es .mp3"""
        if d.get("status") == "finished":
            fn = d.get("filepath") or d.get("filename")
            if fn:
                ruta_final[0] = fn
                if progreso_cb:
                    try:
                        size = Path(fn).stat().st_size
                        progreso_cb(size, size)
                    except Exception:
                        pass

    # Preparar el nombre de salida
    if nombre_fijo:
        # Quitar extensión del nombre_fijo para que yt-dlp use %(ext)s correctamente
        stem = Path(nombre_fijo).stem.replace("/", "_").replace("\\", "_")
        outtmpl = str(Path(destino_dir) / f"{stem}.%(ext)s")
    else:
        outtmpl = str(Path(destino_dir) / "%(title)s.%(ext)s")
    
    import shutil
    ffmpeg_path = shutil.which("ffmpeg")
    
    http_headers = {
        "User-Agent": _ua(),
        **({"Referer": referer} if referer else {}),
    }
    if headers:
        http_headers.update(headers)
        
    common_opts = {
        "quiet": True,
        "no_warnings": True,
        "logger": _Logger(),
        "progress_hooks": [hook],
        "postprocessor_hooks": [postprocessor_hook],
        "outtmpl": outtmpl,
        "noplaylist": True,
        "ffmpeg_location": ffmpeg_path,
        "restrictfilenames": True,
        "nocheckcertificate": True,
        "retries": 3,
        "http_headers": http_headers,
    }
    if _es_youtube(url):
        common_opts["extractor_args"] = {
            "youtube": {
                "player_client": ["android"],
            }
        }

    if audio_only:
        opts = {
            **common_opts,
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
            "keepvideo": False,  # Eliminar el archivo de audio intermedio (.webm/.m4a)
        }
    else:
        opts = {
            **common_opts,
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
        }

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            # Si el postprocessor_hook no capturó la ruta, calcularla manualmente
            if not ruta_final[0] and info:
                teorica = ydl.prepare_filename(info)
                if audio_only:
                    teorica = str(Path(teorica).with_suffix(".mp3"))
                ruta_final[0] = teorica
        
        ruta = ruta_final[0]
        if ruta and Path(ruta).exists():
            return {"ok": True, "ruta": str(ruta), "nombre": Path(ruta).name}
            
        # Fallback: buscar en el directorio por el stem del nombre
        base = Path(ruta).stem if ruta else (info.get("title") if info else None)
        if base:
            base_clean = base.replace("/", "_").replace("\\", "_")
            # En audio, buscar sólo .mp3; en video, buscar formatos de video
            exts = ("mp3",) if audio_only else ("mp4", "mkv", "webm", "m4a", "mov")
            for ext in exts:
                for cand in [Path(destino_dir) / f"{base}.{ext}", Path(destino_dir) / f"{base_clean}.{ext}"]:
                    if cand.exists():
                        return {"ok": True, "ruta": str(cand), "nombre": cand.name}
        
        # Último recurso: archivo más reciente del tipo correcto en el directorio
        import time
        target_exts = (".mp3",) if audio_only else (".mp4", ".mkv", ".webm")
        candidates = []
        for f in Path(destino_dir).glob("*"):
            if f.is_file() and f.suffix.lower() in target_exts:
                mtime = f.stat().st_mtime
                if time.time() - mtime < 180:  # Creado en los últimos 3 minutos
                    candidates.append((mtime, f))
        if candidates:
            # Tomar el más reciente
            candidates.sort(key=lambda x: x[0], reverse=True)
            f = candidates[0][1]
            return {"ok": True, "ruta": str(f), "nombre": f.name}
                    
        return {"ok": False, "error": "Archivo no encontrado. Verifica que ffmpeg esté instalado y en el PATH."}
    except Exception as e:
        return {"ok": False, "error": str(e)}

def _resolver_dood(url: str, headers: dict = None) -> list:
    import urllib.request, time, random, string
    try:
        ua = _ua()
        req_headers = {"User-Agent": ua}
        if headers: req_headers.update(headers)
        
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
        
        match = re.search(r"pass_md5.*?['\"](.*?)['\"]", html)
        if not match: return []
        
        token = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(10))
        md5_url = f"https://dood.to/pass_md5/{match.group(1)}"
        
        md5_headers = {"User-Agent": ua, "Referer": url}
        if headers: md5_headers.update(headers)
        
        req_md5 = urllib.request.Request(md5_url, headers=md5_headers)
        with urllib.request.urlopen(req_md5, timeout=10) as resp:
            final_part = resp.read().decode('utf-8')
        
        video_url = final_part + token + "?token=" + match.group(1) + "&expiry=" + str(int(time.time() * 1000))
        nombre = f"doodstream_{token}.mp4"
        
        res_headers = {"User-Agent": ua, "Referer": url}
        if headers: res_headers.update(headers)
        
        return [{
            "url": video_url, "titulo": nombre, "nombre": nombre,
            "ext": "mp4", "resolucion": "", "formato_id": "direct",
            "referer": url, "embed_url": url,
            "headers": res_headers
        }]
    except Exception:
        return []

def _resolver_mixdrop(url: str, headers: dict = None) -> list:
    import urllib.request
    try:
        html, final_url = _fetch_embed_html(url, headers_ext=headers)
        if not html: return []
        
        unpacked = _unpack_packer(html)
        match = re.search(r"wurl\s*=\s*['\"](.*?)['\"]", unpacked)
        if not match: return []
        
        video_url = match.group(1)
        if video_url.startswith("//"): video_url = "https:" + video_url
        
        nombre = f"mixdrop_video.mp4"
        
        res_headers = {"User-Agent": _ua(), "Referer": final_url}
        if headers: res_headers.update(headers)
        
        return [{
            "url": video_url, "titulo": nombre, "nombre": nombre,
            "ext": "mp4", "resolucion": "", "formato_id": "direct",
            "referer": final_url, "embed_url": url,
            "headers": res_headers
        }]
    except Exception:
        return []
