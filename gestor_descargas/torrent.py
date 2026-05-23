from __future__ import annotations


import time
import threading
from pathlib import Path

class TorrentNoDisponible(RuntimeError):
    pass

def descargar_torrent(url_or_magnet: str, destino_dir: str, callback=None, pausa=None, cancelado=None):
    try:
        import libtorrent as lt
    except Exception as exc:
        raise TorrentNoDisponible(
            "El soporte torrent requiere instalar libtorrent: pip install libtorrent"
        ) from exc

    ses = lt.session({'listen_interfaces': '0.0.0.0:6881'})
    
    params = {
        'save_path': str(destino_dir),
        'storage_mode': lt.storage_mode_t(2),
    }

    if url_or_magnet.startswith('magnet:'):
        handle = lt.add_magnet_uri(ses, url_or_magnet, params)
    else:
        # Asumir que es un archivo local o descargarlo primero (simplificado: asume magnet o path)
        info = lt.torrent_info(url_or_magnet)
        handle = ses.add_torrent({'ti': info, 'save_path': str(destino_dir)})

    # Esperar metadatos si es magnet
    while not handle.has_metadata():
        if cancelado and cancelado.is_set():
            return
        time.sleep(1)

    handle.set_sequential_download(True)
    
    while not handle.status().is_seeding:
        if cancelado and cancelado.is_set():
            ses.remove_torrent(handle)
            return
        
        s = handle.status()
        
        if pausa:
            if pausa.is_set() and not s.paused:
                handle.pause()
            elif not pausa.is_set() and s.paused:
                handle.resume()

        if callback:
            # lt reporta progreso de 0 a 1
            callback(s.total_done, s.total_wanted)
        
        if s.state == lt.torrent_status.seeding:
            break
            
        time.sleep(1)
    
    if callback:
        st = handle.status()
        callback(st.total_done, st.total_wanted)


