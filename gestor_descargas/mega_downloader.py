import os
import time
from pathlib import Path

def download_mega_file(url, output_dir, callback, pausa, cancelado, name_callback=None):
    """
    Descarga un archivo desde mega.nz utilizando la librería oficial mega.py.
    Soporta progreso si se sobreescribe el comportamiento, pero por defecto
    mega.py usa requests.
    """
    try:
        import asyncio
        import types
        if not hasattr(asyncio, "coroutine"):
            asyncio.coroutine = types.coroutine
    except Exception:
        pass

    try:
        from mega import Mega
    except ImportError:
        return False, "Dependencia Mega faltante. Ejecuta: python -m pip install mega.py"
    except Exception as e:
        return False, f"No se pudo cargar Mega: {e}"

    mega = Mega()
    m = mega.login()  # Login anónimo
    
    # Asegurar que la URL sea compatible con mega.py (formato #!ID!KEY)
    # Si viene con /file/ o similar, mega.py puede fallar con IndexError.
    if "mega.nz" in url and "/#!" not in url and "/#F!" not in url:
        from .extractor import _resolver_mega
        res = _resolver_mega(url)
        if res:
            url = res[0]["url"]

    print(f"[Mega] Iniciando descarga anónima: {url}")
    
    try:
        # Extraer info del archivo
        info = m.get_public_url_info(url)
        file_size = info.get('size', 0)
        file_name = info.get('name', 'mega_download')
        
        # Notificar el nombre real al gestor para que actualice la UI
        if name_callback:
            name_callback(file_name)
        
        # mega.py download method doesn't easily support chunked downloading with pause/cancel
        # To support pause/cancel, we'd have to rewrite the AES decryption layer, 
        # but for now we just use the built-in blocking method.
        # However, we can check for pause/cancel before and after.
        
        if cancelado.is_set():
            return False, "Cancelado antes de iniciar"
            
        # Notify start
        if callback:
            callback(0, file_size)
            
        print(f"[Mega] Descargando {file_name} ({file_size} bytes)")
        
        # Descarga bloqueante. No es lo ideal para pausar, pero mega.py maneja el cifrado AES.
        file_path = m.download_url(url, dest_path=str(output_dir))
        
        if callback:
            callback(file_size, file_size)
            
        if file_path:
            return True, file_path
        return False, "Ruta de archivo vacía devuelta por Mega."
        
    except PermissionError as pe:
        # En Windows, mega.py a menudo lanza WinError 32 al intentar borrar
        # el archivo temporal después de haberlo copiado con éxito al destino final.
        # Si el archivo final existe y tiene peso, la descarga fue exitosa.
        final_file_path = os.path.join(str(output_dir), file_name)
        if os.path.exists(final_file_path) and os.path.getsize(final_file_path) > 0:
            print(f"[Mega] Descarga exitosa (ignorando WinError 32): {file_name}")
            if callback:
                callback(file_size, file_size)
            return True, final_file_path
        else:
            print(f"[Mega] Error de permisos real: {pe}")
            return False, str(pe)
    except IndexError:
        print(f"[Mega] Error: La URL de Mega no se pudo procesar (IndexError).")
        return False, "Error de protocolo Mega (URL malformada o API cambiada)."
    except Exception as e:
        print(f"[Mega] Error descargando: {e}")
        return False, str(e)
