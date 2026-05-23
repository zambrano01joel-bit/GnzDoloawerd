# gestor_descargas/captura.py
from flask import Flask, jsonify, request
import threading
import os
import uuid
import time

class CapturaPortapapeles:
    def __init__(self, gestor):
        self.gestor = gestor
        self.activo = False
    
    def iniciar(self):
        # Placeholder para futura implementación con pyperclip
        self.activo = True
        return True
    
    def detener(self):
        self.activo = False

class ServidorNavegador:
    def __init__(self, gestor_descargas):
        self.gestor = gestor_descargas
        self.app = Flask(__name__)
        self.disponible = True
        self.activo = False
        self._thread = None

        # Habilitar CORS para peticiones de la extensión del navegador
        @self.app.after_request
        def _add_cors(response):
            response.headers['Access-Control-Allow-Origin'] = '*'
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization'
            return response

        @self.app.route('/api/v1/preflight', methods=['OPTIONS'])
        @self.app.route('/agregar', methods=['OPTIONS'])
        @self.app.route('/api/v1/detect_media', methods=['OPTIONS'])
        @self.app.route('/api/v1/process_stream', methods=['OPTIONS'])
        @self.app.route('/api/v1/download_batch', methods=['OPTIONS'])
        @self.app.route('/api/v1/upload_assembled', methods=['OPTIONS'])
        def _options_handler(**kwargs):
            from flask import Response
            return Response(status=204)

        @self.app.route('/api/v1/status', methods=['GET'])
        def status():
            activas = [d for d in self.gestor.descargas.values() if d.estado == "Descargando"]
            return jsonify({
                'status': 'online',
                'message': 'Servidor Doloawerd v12 operativo',
                'activeDownloadsCount': len(activas)
            })

        @self.app.route('/agregar', methods=['GET', 'POST'])
        def agregar_manual():
            if request.method == 'GET':
                url = request.args.get('url')
                audio_only = request.args.get('audioOnly', 'false').lower() == 'true'
                if not url: return "Uso: /agregar?url=HTTP_LINK&audioOnly=true", 400
                self.gestor.agregar(url, audio_only=audio_only)
                return f"URL agregada: {url} (Audio: {audio_only})"
            
            data = request.json
            if data and 'items' in data:
                return download_batch()
            return detect_media()

        @self.app.route('/api/v1/detect_media', methods=['POST'])
        def detect_media():
            data = request.json
            if not data or 'url' not in data:
                return jsonify({'status': 'error', 'message': 'URL faltante'}), 400
            
            url = data['url']
            referer = data.get('sourcePageUrl') or data.get('referer')
            nombre = (data.get('filename') or data.get('title') or '').strip() or None
            audio_only = data.get('audioOnly', False)
            headers = data.get('headers')
            is_live = data.get('is_live', False)
            
            descarga = self.gestor.agregar(url, nombre_real=nombre, referer=referer, audio_only=audio_only, headers=headers)
            if descarga and is_live:
                descarga.is_live = True
                descarga.estado = "En Vivo"
            
            if descarga:
                return jsonify({
                    'status': 'success',
                    'downloadId': descarga.id,
                    'message': f'Descarga iniciada: {descarga.nombre}'
                })
            return jsonify({'status': 'error', 'message': 'No se pudo iniciar la descarga'}), 500

        @self.app.route('/api/v1/process_stream', methods=['POST'])
        def process_stream():
            data = request.json
            url = data.get('url') or data.get('manifestUrl')
            if not url:
                return jsonify({'status': 'error', 'message': 'URL de manifiesto faltante'}), 400
            
            referer  = data.get('sourcePageUrl') or data.get('referer')
            filename = data.get('filename')
            nombre   = filename or None
            audio_only = data.get('audioOnly', False)
            headers = data.get('headers')
            descarga = self.gestor.agregar(url, nombre_real=nombre, referer=referer, audio_only=audio_only, headers=headers)
            
            if descarga:
                return jsonify({
                    'status': 'success',
                    'downloadId': descarga.id,
                    'message': f'Stream encolado: {descarga.nombre}'
                })
            return jsonify({'status': 'error', 'message': 'Error al procesar stream'}), 500

        @self.app.route('/api/v1/download_batch', methods=['POST'])
        def download_batch():
            data = request.json
            items = data.get('items', [])
            if not items:
                return jsonify({'status': 'error', 'message': 'No hay items en el lote'}), 400
            
            referer = data.get('sourcePageUrl') or data.get('referer')
            descargas = []
            for item in items:
                d = self.gestor.agregar(item['url'], nombre_real=item.get('filename'), referer=referer, headers=item.get('headers'))
                if d:
                    descargas.append(d.id)
            
            return jsonify({
                'status': 'success',
                'downloadIds': descargas,
                'message': f'{len(descargas)} descargas añadidas'
            })

        @self.app.route('/api/v1/download/<download_id>/status', methods=['GET'])
        def download_status(download_id):
            descarga = self.gestor.descargas.get(download_id)
            if not descarga:
                for h in self.gestor.historial:
                    if h.get('id') == download_id:
                        return jsonify(h)
                return jsonify({'status': 'error', 'message': 'Descarga no encontrada'}), 404
            
            return jsonify({
                'id': descarga.id,
                'url': descarga.url,
                'nombre': descarga.nombre,
                'estado': descarga.estado,
                'progreso': descarga.progreso,
                'descargado': descarga.descargado,
                'total': descarga.total,
                'velocidad': descarga.velocidad,
                'error': descarga.error
            })

        @self.app.route('/api/v1/settings', methods=['POST'])
        def update_settings():
            return jsonify({'status': 'success', 'message': 'Ajustes actualizados'})

        @self.app.route('/api/v1/sync_browser_download', methods=['POST', 'OPTIONS'])
        def sync_browser_download():
            if request.method == 'OPTIONS':
                return '', 204
            try:
                data = request.json
                if not data: return jsonify({'status': 'error'})
                id_ = data.get('id')
                if not id_: return jsonify({'status': 'error'})
                
                from .gestor import Descarga
                if id_ not in self.gestor.descargas:
                    d = Descarga(
                        id=id_,
                        url="browser_upload",
                        destino=os.path.join(self.gestor.carpeta_descargas, data.get('nombre', 'video.mp4')),
                        nombre=data.get('nombre', 'video'),
                        estado=data.get('estado', 'Extensión (Navegador)'),
                        total=0,
                        descargado=0,
                        progreso=data.get('progreso', 0),
                        creado=time.time()
                    )
                    self.gestor.descargas[id_] = d
                else:
                    d = self.gestor.descargas[id_]
                    d.progreso = data.get('progreso', 0)
                    d.estado = data.get('estado', d.estado)
                
                self.gestor.notificar(d)
                return jsonify({'status': 'ok'})
            except Exception as e:
                return jsonify({'status': 'error', 'message': str(e)})

        @self.app.route('/api/v1/upload_assembled', methods=['POST'])
        def upload_assembled():
            """Recibe un archivo de video ya ensamblado desde la extensión."""
            try:
                if 'file' not in request.files:
                    return jsonify({'status': 'error', 'message': 'No se recibió ningún archivo'}), 400
                
                file = request.files['file']
                filename = request.form.get('filename') or f"upload_{int(time.time())}.mp4"
                download_id = request.form.get('download_id')
                
                # Guardar temporalmente
                temp_destino = os.path.join(self.gestor.carpeta_descargas, f"temp_{filename}")
                file.save(temp_destino)
                
                # Definir destino final respetando la extensión original
                final_filename = filename
                if not os.path.splitext(final_filename)[1]:
                    final_filename = f"{filename}.mp4"
                    
                destino = os.path.join(self.gestor.carpeta_descargas, final_filename)

                # Resolver conflictos de nombre (con protección de timeout)
                if os.path.exists(destino):
                    try:
                        # Si es una subida de navegador, preferimos no bloquear infinitamente
                        # Intentamos resolver, pero si falla o tarda, renombramos por defecto
                        decision = self.gestor.resolver_conflicto(Path(destino))
                    except Exception:
                        decision = "renombrar"
                    
                    if decision == "omitir":
                        if os.path.exists(temp_destino): os.remove(temp_destino)
                        return jsonify({'status': 'success', 'message': 'Omitido por el usuario'})
                    elif decision == "renombrar" or not decision:
                        base, ext = os.path.splitext(final_filename)
                        idx = 1
                        while os.path.exists(os.path.join(self.gestor.carpeta_descargas, f"{base}_{idx}{ext}")):
                            idx += 1
                        final_filename = f"{base}_{idx}{ext}"
                        destino = os.path.join(self.gestor.carpeta_descargas, final_filename)

                # Remuxear con FFmpeg para corregir el contenedor (TS -> MP4) solo si es video
                ext_lower = os.path.splitext(final_filename)[1].lower()
                if ext_lower in ['.mp4', '.ts', '.mkv']:
                    print(f"[Backend] Remuxeando stream para compatibilidad: {final_filename}")
                    import subprocess
                    try:
                        # -c copy es instantáneo ya que no recodifica, solo cambia el contenedor
                        subprocess.run(['ffmpeg', '-y', '-i', temp_destino, '-c', 'copy', '-bsf:a', 'aac_adtstoasc', destino], check=True, capture_output=True)
                        os.remove(temp_destino) # Limpiar temporal
                    except Exception as fe:
                        print(f"[Backend] Error en remuxeo FFmpeg: {fe}. Usando archivo original.")
                        os.rename(temp_destino, destino)
                else:
                    # Es un documento u otro archivo, mover directamente
                    os.rename(temp_destino, destino)
                
                # Registrar en el gestor como una descarga completada
                from .gestor import Descarga
                descarga_id = download_id if download_id else str(uuid.uuid4())
                
                if descarga_id in self.gestor.descargas:
                    d = self.gestor.descargas[descarga_id]
                    d.destino = destino
                    d.nombre = filename
                    d.estado = "Completada"
                    d.total = os.path.getsize(destino)
                    d.descargado = os.path.getsize(destino)
                    d.progreso = 100
                    d.terminado = time.time()
                else:
                    d = Descarga(
                        id=descarga_id,
                        url="browser_upload",
                        destino=destino,
                        nombre=filename,
                        estado="Completada",
                        total=os.path.getsize(destino),
                        descargado=os.path.getsize(destino),
                        progreso=100,
                        terminado=time.time()
                    )
                    self.gestor.descargas[descarga_id] = d
                
                self.gestor._guardar_en_historial(d)
                self.gestor.guardar_sesion()
                self.gestor.notificar(d)
                
                return jsonify({'status': 'success', 'downloadId': descarga_id, 'message': 'Archivo recibido con éxito'})
            except Exception as e:
                return jsonify({'status': 'error', 'message': str(e)}), 500

    def _run_flask(self):
        try:
            # Importante: threaded=True permite peticiones concurrentes
            self.app.run(host='127.0.0.1', port=8765, debug=False, threaded=True)
        except Exception as e:
            print(f"Error crítico en Servidor Flask: {e}")
            self.activo = False

    def iniciar(self):
        """Inicia el servidor Flask en un hilo separado."""
        if self.activo:
            return True
        try:
            self._thread = threading.Thread(target=self._run_flask, daemon=True)
            self._thread.start()
            self.activo = True
            print("Servidor Flask iniciado en http://127.0.0.1:8765")
            return True
        except Exception as e:
            print(f"Error al iniciar hilo de Flask: {e}")
            self.activo = False
            return False

    def detener(self):
        self.activo = False
