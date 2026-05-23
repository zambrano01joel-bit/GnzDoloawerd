import re
import requests
import time

def is_shortlink(url, custom_shorteners=None):
    """Detecta si una URL pertenece a un acortador conocido o personalizado."""
    shorteners = [
        r'adf\.ly', r'j\.gs', r'q\.gs', r'ay\.gy',
        r'ouo\.io', r'ouo\.press',
        r'shorte\.st', r'sh\.st',
        r'bc\.vc',
        r'bit\.ly', r't\.co', r'tinyurl\.com',
        r'shrtfly\.com', r'shrinkme\.io',
        r'clk\.sh', r'adbull\.me'
    ]
    
    # Agregar los personalizados del usuario (convertidos a patrón regex simple)
    if custom_shorteners:
        for s in custom_shorteners:
            pattern = re.escape(s.strip())
            if pattern not in shorteners:
                shorteners.append(pattern)
                
    return any(re.search(pattern, url, re.IGNORECASE) for pattern in shorteners)

def bypass_shortlink(url, custom_shorteners=None):
    """
    Intenta saltar el acortador y obtener el enlace final.
    """
    print(f"[Shortlink] Intentando saltar acortador: {url}")
    
    # Lista de acortadores que solo requieren seguir redirecciones
    simple_shorteners = ['bit.ly', 't.co', 'tinyurl.com', 'goo.gl', 'rebrand.ly']
    
    if any(s in url.lower() for s in simple_shorteners):
        try:
            resp = requests.head(url, allow_redirects=True, timeout=10)
            return resp.url
        except:
            return url

    # Para acortadores con anuncios (AdFly, Ouo, etc.)
    # Aquí podríamos integrar una API de bypass pública o usar el motor Phantom
    # Por ahora implementamos un resolver genérico basado en redirecciones profundas
    try:
        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36'
        })
        
        # Intentar obtener el enlace final siguiendo el historial
        resp = session.get(url, allow_redirects=True, timeout=15)
        
        # Si el dominio cambió significativamente, es probable que hayamos saltado
        if urlparse_domain(resp.url) != urlparse_domain(url):
            return resp.url
            
        # Buscar en el contenido si hay scripts de redirección (pattern matching)
        # Muchos acortadores ponen el link final en variables JS como 'url', 'link', 'target'
        html = resp.text
        
        # Patrones comunes en JS
        patterns = [
            r'var\s+url\s*=\s*[\'"](.+?)[\'"]',
            r'window\.location\.replace\([\'"](.+?)[\'"]\)',
            r'window\.location\.href\s*=\s*[\'"](.+?)[\'"]',
            r'target_url\s*=\s*[\'"](.+?)[\'"]'
        ]
        
        for p in patterns:
            match = re.search(p, html)
            if match:
                found_url = match.group(1)
                if found_url.startswith('http'):
                    return found_url
        
        return resp.url
    except Exception as e:
        print(f"[Shortlink] Error saltando: {e}")
        return url

def urlparse_domain(url):
    from urllib.parse import urlparse
    return urlparse(url).netloc.lower()
