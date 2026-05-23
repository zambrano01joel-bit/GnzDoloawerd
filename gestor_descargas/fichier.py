from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import requests


def _ua() -> str:
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )


def _headers(referer: str = "") -> dict[str, str]:
    headers = {
        "User-Agent": _ua(),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        "Connection": "keep-alive",
    }
    if referer:
        headers["Referer"] = referer
    return headers


def _filename_from_content_disposition(value: str) -> str:
    if not value:
        return ""
    match = re.search(r"filename\*\s*=\s*UTF-8''([^;\r\n]+)", value, re.I)
    if not match:
        match = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', value, re.I)
    return unquote(match.group(1).strip()) if match else ""


def _filename_from_response(resp: requests.Response) -> str:
    name = _filename_from_content_disposition(resp.headers.get("Content-Disposition", ""))
    if name:
        return name
    path_name = Path(unquote(urlparse(resp.url).path)).name
    if path_name and "." in path_name:
        return path_name
    return ""


def _looks_like_file_response(resp: requests.Response) -> bool:
    content_type = (resp.headers.get("Content-Type") or "").lower()
    content_disposition = (resp.headers.get("Content-Disposition") or "").lower()
    if "attachment" in content_disposition or "filename=" in content_disposition:
        return True
    return bool(content_type and "text/html" not in content_type and "application/xhtml" not in content_type)


def _api_download_url(url: str, api_key: str) -> tuple[bool, str]:
    if not api_key:
        return False, ""
    try:
        resp = requests.post(
            "https://api.1fichier.com/v1/download/get_token.cgi",
            json={"url": url, "single": 1},
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": _ua(),
            },
            timeout=30,
        )
        try:
            data = resp.json()
        except Exception:
            data = {}
        if resp.status_code >= 400:
            message = data.get("message") or resp.text[:200] or f"HTTP {resp.status_code}"
            return False, f"API 1Fichier HTTP {resp.status_code}: {message}"
        if str(data.get("status", "")).upper() == "OK" and data.get("url"):
            return True, data["url"]
        return False, data.get("message") or "La API de 1Fichier no devolvió enlace descargable."
    except Exception as exc:
        return False, f"Error consultando API de 1Fichier: {exc}"


def _extract_inputs(form_html: str) -> dict[str, str]:
    data: dict[str, str] = {}
    first_submit: tuple[str, str] | None = None
    for tag in re.findall(r"<input\b[^>]*>", form_html, re.I | re.S):
        name = re.search(r'\bname\s*=\s*["\']?([^"\'\s>]+)', tag, re.I)
        if not name:
            continue
        value = re.search(r'\bvalue\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', tag, re.I | re.S)
        input_type = re.search(r'\btype\s*=\s*["\']?([^"\'\s>]+)', tag, re.I)
        key = unquote(name.group(1))
        val = unquote(next((g for g in value.groups() if g is not None), "")) if value else ""
        typ = (input_type.group(1).lower() if input_type else "text")
        if typ in {"button", "reset", "image", "file"}:
            continue
        if typ == "submit":
            first_submit = first_submit or (key, val)
            continue
        data[key] = val
    if first_submit and first_submit[0] not in data:
        data[first_submit[0]] = first_submit[1]
    return data


def _extract_forms(html: str, page_url: str) -> list[dict[str, object]]:
    forms = []
    for match in re.finditer(r"<form\b([^>]*)>(.*?)</form>", html, re.I | re.S):
        attrs, body = match.groups()
        action = re.search(r'\baction\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', attrs, re.I)
        method = re.search(r'\bmethod\s*=\s*["\']?([^"\'\s>]+)', attrs, re.I)
        raw_action = next((g for g in action.groups() if g is not None), "") if action else page_url
        target = urljoin(page_url, raw_action)
        forms.append({
            "url": target,
            "method": (method.group(1).lower() if method else "post"),
            "data": _extract_inputs(body),
            "html": body,
        })
    return forms


def _extract_direct_links(html: str, page_url: str) -> list[str]:
    links: list[str] = []
    for href in re.findall(r'\bhref\s*=\s*["\']([^"\']+)["\']', html, re.I):
        full = urljoin(page_url, href)
        host = (urlparse(full).hostname or "").lower()
        path = urlparse(full).path.lower()
        if "1fichier.com" not in host:
            continue
        if host.startswith("img.") or any(x in path for x in ("/login", "/register", "/tarifs", "/cgu", "/api", "/hlp")):
            continue
        if full not in links:
            links.append(full)
    return links


def _extract_error(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text).strip()
    low = text.lower()
    checks = [
        ("professional infrastructure", "1Fichier bloqueó esta IP por detectarla como servidor/VPN/proxy."),
        ("accès restreint", "1Fichier restringió el acceso desde esta IP."),
        ("access restricted", "1Fichier restringió el acceso desde esta IP."),
        ("disable it and reload", "1Fichier pidió desactivar VPN/proxy y recargar la página."),
        ("you must wait", "1Fichier exige esperar antes de iniciar otra descarga gratuita."),
        ("please wait", "1Fichier exige esperar antes de iniciar la descarga."),
        ("file not found", "1Fichier indica que el archivo no existe o fue eliminado."),
        ("password", "1Fichier pide contraseña para este archivo."),
        ("premium", "1Fichier exige una cuenta premium o permisos adicionales para esta descarga."),
    ]
    for needle, message in checks:
        if needle in low:
            wait = re.search(r"(\d+)\s*(?:minutes?|seconds?|min|sec)", text, re.I)
            if wait and "esperar" in message:
                message += f" Tiempo indicado: {wait.group(0)}."
            return message
    return text[:260] if text else "1Fichier devolvió una página HTML sin enlace descargable."


def _response_error(resp: requests.Response) -> str:
    if resp.status_code == 421:
        return (
            "1Fichier rechazó la descarga con HTTP 421. "
            "Ese bloqueo lo aplica el servidor antes de entregar el archivo, normalmente por IP/VPN/proxy, "
            "límite de slots o porque requiere cuenta premium/API. "
            "Doloawerd no puede convertir esa respuesta en video sin una ruta permitida por 1Fichier."
        )
    if resp.status_code >= 400:
        return f"1Fichier respondió HTTP {resp.status_code}: {_extract_error(resp.text)}"
    return ""


def _available_path(path: Path) -> Path:
    if not path.exists():
        return path
    base = path.with_suffix("")
    suffix = path.suffix
    idx = 1
    while True:
        candidate = Path(f"{base} ({idx}){suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def _stream_response(
    resp: requests.Response,
    destino: str | Path,
    callback=None,
    pausa=None,
    cancelado=None,
    name_callback=None,
) -> str:
    destino_path = Path(destino)
    final_name = _filename_from_response(resp)
    if final_name and final_name != destino_path.name:
        candidate = destino_path.with_name(re.sub(r'[<>:"|?*\x00-\x1f]', "_", final_name).strip() or destino_path.name)
        destino_path = _available_path(candidate)
        if name_callback:
            name_callback(destino_path.name, str(destino_path))

    destino_path.parent.mkdir(parents=True, exist_ok=True)
    total = int(resp.headers.get("Content-Length") or 0)
    downloaded = 0
    with open(destino_path, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=64 * 1024):
            if cancelado and cancelado.is_set():
                raise RuntimeError("Descarga cancelada")
            while pausa and pausa.is_set():
                time.sleep(0.2)
            if not chunk:
                continue
            fh.write(chunk)
            downloaded += len(chunk)
            if callback:
                callback(downloaded, total)
    return str(destino_path)


def descargar_1fichier(
    url: str,
    destino: str | Path,
    callback=None,
    pausa=None,
    cancelado=None,
    referer: str = "",
    name_callback=None,
    api_key: str = "",
) -> tuple[bool, str]:
    session = requests.Session()
    session.headers.update(_headers(referer))

    try:
        ok_api, api_result = _api_download_url(url, api_key.strip())
        if ok_api:
            direct = session.get(api_result, timeout=30, allow_redirects=True, stream=True)
            error = _response_error(direct)
            if error:
                return False, error
            if _looks_like_file_response(direct):
                return True, _stream_response(direct, destino, callback, pausa, cancelado, name_callback)
            return False, "La API de 1Fichier generó un enlace, pero el servidor no devolvió un archivo."
        if api_result:
            return False, api_result

        page = session.get(url, timeout=30, allow_redirects=True, stream=True)
        error = _response_error(page)
        if error:
            return False, error
        if _looks_like_file_response(page):
            return True, _stream_response(page, destino, callback, pausa, cancelado, name_callback)

        html = page.text
        page_url = page.url
        forms = _extract_forms(html, page_url)
        forms.sort(key=lambda form: 0 if ("download" in str(form.get("html", "")).lower() or "adz" in form.get("data", {})) else 1)

        for form in forms:
            data = dict(form["data"])
            headers = _headers(page_url)
            if form["method"] == "get":
                resp = session.get(str(form["url"]), params=data, headers=headers, timeout=30, allow_redirects=True, stream=True)
            else:
                resp = session.post(str(form["url"]), data=data, headers=headers, timeout=30, allow_redirects=True, stream=True)
            error = _response_error(resp)
            if error:
                return False, error
            if _looks_like_file_response(resp):
                return True, _stream_response(resp, destino, callback, pausa, cancelado, name_callback)
            html2 = resp.text
            for link in _extract_direct_links(html2, resp.url):
                direct = session.get(link, headers=_headers(resp.url), timeout=30, allow_redirects=True, stream=True)
                error = _response_error(direct)
                if error:
                    return False, error
                if _looks_like_file_response(direct):
                    return True, _stream_response(direct, destino, callback, pausa, cancelado, name_callback)

        for link in _extract_direct_links(html, page_url):
            direct = session.get(link, headers=_headers(page_url), timeout=30, allow_redirects=True, stream=True)
            error = _response_error(direct)
            if error:
                return False, error
            if _looks_like_file_response(direct):
                return True, _stream_response(direct, destino, callback, pausa, cancelado, name_callback)

        return False, _extract_error(html)
    except Exception as exc:
        return False, str(exc)
