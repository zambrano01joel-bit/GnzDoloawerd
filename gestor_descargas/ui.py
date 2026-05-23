from __future__ import annotations

import math
import os
import queue
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .captura import CapturaPortapapeles, ServidorNavegador
from .gestor import ESTADOS_FINALES
from .integridad import calcular_hash

try:
    import customtkinter as ctk
except Exception:
    ctk = None

try:
    from CTkMessagebox import CTkMessagebox
except Exception:
    CTkMessagebox = None

try:
    import pystray as _pystray
    from PIL import Image as _PIL_Image
    _TRAY_OK = True
except Exception:
    _pystray  = None
    _TRAY_OK  = False

try:
    from PIL import Image, ImageDraw, ImageTk
except Exception:
    Image = None
    ImageDraw = None
    ImageTk = None


COLORES = {
    "bg": "#0f1117",
    "panel": "#161a22",
    "panel_2": "#1c212b",
    "panel_3": "#242a36",
    "line": "#262c38",
    "text": "#f0f2f5",
    "muted": "#a0a8b8",
    "soft": "#6b7385",
    "accent": "#8b5cf6",
    "accent_2": "#4DC4FE",
    "accent_3": "#C631FF",
    "success": "#22c55e",
    "warning": "#f59e0b",
    "danger": "#ef4444",
}


class InterfazAvanzada:
    def __init__(self, root: tk.Tk, gestor) -> None:
        self.root = root
        self.gestor = gestor
        self.eventos = queue.Queue()
        self.ids_tree: dict[str, str] = {}
        self.filtro_actual = "Todo"
        self.url_var = tk.StringVar()
        self.buscar_var = tk.StringVar()
        self.estado_var = tk.StringVar(value="0 elementos")
        self.velocidad_var = tk.StringVar(value="0 B/s")
        self.captura = CapturaPortapapeles(gestor)
        self.servidor = ServidorNavegador(gestor)
        self.iconos: dict[tuple[str, str, int], object] = {}
        self.sort_column = "anadido"
        self.sort_reverse = True
        self._encabezados_tabla: dict[str, str] = {}
        self._errores_mostrados: set[str] = set()
        self._tray_icon = None
        self._en_tray   = False
        self._decision_conflicto_global = None # Almacena "reemplazar", "renombrar", "omitir"

        self._configurar_ventana()
        self._crear_layout()
        self.gestor.agregar_listener(lambda d: self.eventos.put(d))
        self._lock_conflicto = threading.Lock() # Bloqueo para no abrir mil ventanas
        self.gestor.resolver_conflicto = self._resolver_conflicto_archivo
        self.root.protocol("WM_DELETE_WINDOW", self._cerrar_aplicacion)
        self._refrescar_lista()
        self._tick()
        # Iniciar servidor Flask automáticamente en background
        self.root.after(800, self._auto_iniciar_servidor)

    def _configurar_ventana(self) -> None:
        self.root.title("GnzDownload Manager")
        self.root.geometry("1200x660")
        self.root.minsize(980, 520)
        self.root.configure(bg=COLORES["bg"])
        if ctk:
            ctk.set_appearance_mode("dark")
            ctk.set_default_color_theme("dark-blue")

        # ── Fuente base: Segoe UI Variable en Windows, fallback SF Pro / Inter / system ──
        import sys
        if sys.platform == "win32":
            FONT_UI   = "Plus Jakarta Sans", "Segoe UI Variable", "Segoe UI"
            FONT_MONO = "JetBrains Mono", "Cascadia Code", "Consolas"
        elif sys.platform == "darwin":
            FONT_UI   = "Plus Jakarta Sans", "SF Pro Display", "Helvetica Neue"
            FONT_MONO = "JetBrains Mono", "Menlo", "Monaco"
        else:
            FONT_UI   = "Plus Jakarta Sans", "Inter", "Ubuntu"
            FONT_MONO = "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono"

        self._font_ui   = FONT_UI
        self._font_mono = FONT_MONO

        style = ttk.Style()
        style.theme_use("clam")

        # Fuente global
        style.configure(".", font=(FONT_UI, 9))

        # Treeview principal
        style.configure("Treeview",
            background    = COLORES["bg"],
            foreground    = COLORES["text"],
            fieldbackground = COLORES["bg"],
            borderwidth   = 0,
            rowheight     = 44,
            font          = (FONT_UI, 9),
        )
        style.configure("Treeview.Heading",
            background  = COLORES["panel"],
            foreground  = COLORES["muted"],
            relief      = "flat",
            font        = (FONT_UI, 9, "bold"),
            padding     = (8, 6),
        )
        style.map("Treeview",
            background  = [("selected", COLORES["panel_3"])],
            foreground  = [("selected", COLORES["text"])],
        )
        style.map("Treeview.Heading",
            background  = [("active", COLORES["panel_3"])],
            foreground  = [("active", COLORES["text"])],
        )

        # Scrollbar moderna y delgada — vertical y horizontal
        for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            style.configure(sb,
                background   = COLORES["panel_3"],
                troughcolor  = COLORES["bg"],
                bordercolor  = COLORES["bg"],
                arrowcolor   = COLORES["bg"],   # ocultar flechas
                relief       = "flat",
                width        = 10,
            )
        style.map(sb,
            background   = [("active", COLORES["accent_2"]),
                            ("pressed", COLORES["accent"])],
        )

        # Progressbar global
        style.configure("TProgressbar",
            troughcolor  = COLORES["panel_2"],
            background   = COLORES["accent_2"],
            bordercolor  = COLORES["panel_2"],
            lightcolor   = COLORES["accent_2"],
            darkcolor    = COLORES["accent_2"],
            thickness    = 6,
        )

        # ── Colores de tags para filas del Treeview ──
        # (se aplican en _crear_tabla después de crear el widget)

    def _crear_layout(self) -> None:
        self._crear_barra_superior()
        self._crear_cuerpo()
        self._crear_estado_inferior()

    def _crear_barra_superior(self) -> None:
        # ── Barra de título con logo ──
        top = tk.Frame(self.root, bg=COLORES["bg"], height=44)
        top.pack(fill="x")
        top.pack_propagate(False)
        title_row = tk.Frame(top, bg=COLORES["bg"])
        title_row.pack(fill="both", expand=True, padx=14)
        logo_img = self._crear_icono("logo", COLORES["accent"], 22)
        if logo_img:
            logo = tk.Label(title_row, image=logo_img, bg=COLORES["bg"])
            logo.image = logo_img
            logo.pack(side="left", padx=(0, 8), pady=10)
        else:
            cv = tk.Canvas(title_row, width=22, height=22, bg=COLORES["bg"], highlightthickness=0)
            cv.pack(side="left", padx=(0, 8), pady=10)
            cv.create_oval(2, 2, 20, 20, outline=COLORES["accent_2"], width=2)
            cv.create_arc(2, 2, 20, 20, start=215, extent=280, style="arc", outline=COLORES["accent"], width=3)
        tk.Label(title_row, text="GnzDownload Manager", bg=COLORES["bg"], fg=COLORES["text"],
                 font=(self._font_ui, 10, "bold")).pack(side="left", pady=10)

        # Buscador a la derecha
        search_box = tk.Frame(title_row, bg=COLORES["panel_2"],
                              highlightbackground=COLORES["line"], highlightthickness=1)
        search_box.pack(side="right", pady=8, padx=(0, 4))
        search_box.bind("<FocusIn>", lambda e: search_box.configure(highlightbackground=COLORES["accent_2"]) if e.widget is entry else None)
        search_box.bind("<FocusOut>", lambda e: search_box.configure(highlightbackground=COLORES["line"]))
        tk.Label(search_box, text="🔍", bg=COLORES["panel_2"], fg=COLORES["soft"],
                 font=(self._font_ui, 9)).pack(side="left", padx=(8, 2))
        entry = tk.Entry(search_box, textvariable=self.buscar_var,
                         bg=COLORES["panel_2"], fg=COLORES["text"],
                         insertbackground=COLORES["text"], relief="flat", width=24,
                         font=(self._font_ui, 9))
        entry.pack(side="left", padx=(0, 10), pady=4)
        entry.insert(0, "Buscar en la Lista")
        def _on_focus_in(e):
            if entry.get() == "Buscar en la Lista":
                entry.delete(0, "end")
            search_box.configure(highlightbackground=COLORES["accent_2"])
        def _on_focus_out(e):
            if not entry.get():
                entry.insert(0, "Buscar en la Lista")
            search_box.configure(highlightbackground=COLORES["line"])
        entry.bind("<FocusIn>", _on_focus_in)
        entry.bind("<FocusOut>", _on_focus_out)
        self.buscar_var.trace_add("write", lambda *_: self._refrescar_lista())

        # ── Menú nativo funcional ──
        menubar = tk.Menu(self.root,
                          bg=COLORES["bg"], fg=COLORES["text"],
                          activebackground=COLORES["accent"], activeforeground="#ffffff",
                          disabledforeground=COLORES["soft"],
                          relief="flat", font=(self._font_ui, 9), bd=0)

        def _dark_menu(**kw):
            return tk.Menu(menubar, tearoff=0,
                           bg=COLORES["panel"], fg=COLORES["text"],
                           activebackground=COLORES["accent"], activeforeground="#ffffff",
                           disabledforeground=COLORES["soft"],
                           relief="flat", font=(self._font_ui, 9),
                           bd=1, activeborderwidth=0, **kw)

        # Pre-cargar iconos de menú (16px)
        ico_add = self._crear_icono("add", "#ffffff", 16)
        ico_batch = self._crear_icono("queue", "#ffffff", 16)
        ico_folder = self._crear_icono("folder", "#ffffff", 16)
        ico_exit = self._crear_icono("trash", "#ffffff", 16)
        ico_play = self._crear_icono("play", "#ffffff", 16)
        ico_pause = self._crear_icono("pause", "#ffffff", 16)
        ico_qplay = self._crear_icono("queue-play", "#ffffff", 16)
        ico_qpause = self._crear_icono("queue-pause", "#ffffff", 16)
        ico_stop = self._crear_icono("stop", "#ffffff", 16)
        ico_refresh = self._crear_icono("history", "#ffffff", 16)
        ico_copy = self._crear_icono("copiar", "#ffffff", 16)
        ico_conn = self._crear_icono("conexion", "#ffffff", 16)
        ico_set = self._crear_icono("settings", "#ffffff", 16)
        ico_info = self._crear_icono("logo", "#ffffff", 16)

        # Archivo
        m_archivo = _dark_menu()
        m_archivo.add_command(label="  Nueva descarga…      Ctrl+N", image=ico_add, compound="left", command=self._dialogo_nueva_descarga)
        m_archivo.add_command(label="  Añadir lote de URLs…", image=ico_batch, compound="left", command=self._dialogo_lote)
        m_archivo.add_separator()
        m_archivo.add_command(label="  Abrir carpeta de descargas", image=ico_folder, compound="left", command=self._abrir_carpeta)
        m_archivo.add_separator()
        m_archivo.add_command(label="  Minimizar a bandeja", command=self._minimizar_a_tray if _TRAY_OK else self.root.iconify)
        m_archivo.add_command(label="  Salir completamente    Alt+F4", image=ico_exit, compound="left", command=self._salir_de_verdad)
        menubar.add_cascade(label=" Archivo ", menu=m_archivo)

        # Tareas
        m_tareas = _dark_menu()
        m_tareas.add_command(label="  Reanudar selección    Ctrl+R", image=ico_play, compound="left", command=self._reanudar)
        m_tareas.add_command(label="  Pausar selección       Ctrl+P", image=ico_pause, compound="left", command=self._pausar)
        m_tareas.add_separator()
        m_tareas.add_command(label="  Iniciar cola", image=ico_qplay, compound="left", command=self._reanudar_todo)
        m_tareas.add_command(label="  Detener cola", image=ico_qpause, compound="left", command=self._pausar_todo)
        m_tareas.add_command(label="  Parar todo", image=ico_stop, compound="left", command=self._cancelar_todo)
        m_tareas.add_separator()
        m_tareas.add_command(label="  Eliminar selección    Supr", image=ico_exit, compound="left", command=self._eliminar_seleccion)
        m_tareas.add_command(label="  Reiniciar descarga", image=ico_refresh, compound="left", command=self._reiniciar_descarga)
        menubar.add_cascade(label=" Tareas ", menu=m_tareas)

        # Herramientas
        m_herr = _dark_menu()
        m_herr.add_command(label="  Captura de portapapeles", image=ico_copy, compound="left", command=self._toggle_portapapeles)
        m_herr.add_command(label="  Servidor para navegador", image=ico_conn, compound="left", command=self._iniciar_servidor)
        m_herr.add_separator()
        m_herr.add_command(label="  Ajustes…", image=ico_set, compound="left", command=self._mostrar_ajustes)
        menubar.add_cascade(label=" Herramientas ", menu=m_herr)

        # Ayuda
        m_ayuda = _dark_menu()
        m_ayuda.add_command(label="  Manual de Usuario", command=lambda: self._abrir_manual("Manual_Usuario.pdf"))
        m_ayuda.add_command(label="  Manual Técnico (Devs)", command=lambda: self._abrir_manual("Manual_Tecnico.pdf"))
        m_ayuda.add_separator()
        m_ayuda.add_command(label="  Acerca de GnzDownload", image=ico_info, compound="left", command=lambda: self._dialogo_acerca_de())
        menubar.add_cascade(label=" Ayuda ", menu=m_ayuda)
        self.root.config(menu=menubar)

        # Atajos de teclado
        self.root.bind("<Control-n>", lambda _e: self._dialogo_nueva_descarga())
        # Ctrl+W minimiza a tray
        self.root.bind("<Control-w>", lambda _e: self._minimizar_a_tray() if _TRAY_OK else self.root.iconify())
        self.root.bind("<Control-r>", lambda _e: self._reanudar())
        self.root.bind("<Control-p>", lambda _e: self._pausar())
        self.root.bind("<Delete>",    lambda _e: self._eliminar_seleccion())
        self.root.bind("<Control-i>", lambda _e: self._mostrar_propiedades())

    def _crear_cuerpo(self) -> None:
        cuerpo = tk.Frame(self.root, bg=COLORES["bg"])
        cuerpo.pack(fill="both", expand=True)

        # ── Canvas de orbes flotantes (fondo animado) ──
        self._crear_fondo_orbes(cuerpo)

        # ── Contenedor frontal para sidebar + main ──
        front = tk.Frame(cuerpo, bg=COLORES["bg"])
        front.pack(fill="both", expand=True)

        # ── Sidebar simple (fijo, sin scroll) ─────────────────────────────
        self.sidebar = tk.Frame(front, bg=COLORES["bg"], width=218)
        self.sidebar.pack(side="left", fill="y", padx=(10, 6), pady=(2, 2))
        self.sidebar.pack_propagate(False)
        self._crear_sidebar()

        # ── Panel principal con toolbar + tabla ───────────────────────────
        main = tk.Frame(front, bg=COLORES["bg"])
        main.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self._crear_toolbar(main)
        self._crear_tabla(main)

    def _crear_fondo_orbes(self, padre: tk.Frame) -> None:
        """Crea Canvas con 3 orbes multicapa (simula degradado) flotantes animados."""
        self._orb_canvas = tk.Canvas(
            padre,
            bg=COLORES["bg"],
            highlightthickness=0,
        )
        self._orb_canvas.place(x=0, y=0, relwidth=1, relheight=1)

        # 3 orbes con capas concéntricas (más brillante al centro = simula glow)
        # Cada capa exterior es más grande y más oscura; la interior es vibrante
        self._orbes = [
            {
                "layers": [
                    (440, "#081830"),   # outer — muy sutil
                    (320, "#0a2a5a"),   # mid   — azul medio
                    (200, "#0d5a8a"),   # inner — azul brillante
                    (110, "#1a9fc4"),   # core  — cyan vibrante
                ],
                "x_rel": 0.82,
                "y_rel": 0.12,
                "speed": 0.018,
                "phase": 0.0,
                "range_x": 35,
                "range_y": 30,
            },
            {
                "layers": [
                    (380, "#15082a"),   # outer
                    (280, "#221045"),   # mid
                    (180, "#4a1a8a"),   # inner — púrpura brillante
                    (100, "#8b5cf6"),   # core  — accent violeta
                ],
                "x_rel": 0.18,
                "y_rel": 0.88,
                "speed": 0.014,
                "phase": 1.7,
                "range_x": 30,
                "range_y": 25,
            },
            {
                "layers": [
                    (300, "#120820"),   # outer
                    (220, "#1e1230"),   # mid
                    (150, "#3d1a5a"),   # inner — violeta
                    ( 90, "#C631FF"),   # core  — accent_3 magenta
                ],
                "x_rel": 0.50,
                "y_rel": 0.50,
                "speed": 0.010,
                "phase": 3.2,
                "range_x": 40,
                "range_y": 35,
            },
        ]

        # Guardar IDs de cada capa: self._orb_layer_ids[i] = lista de ids canvas
        self._orb_layer_ids = []
        for orb in self._orbes:
            ids_orb = []
            for size, color in orb["layers"]:
                oid = self._orb_canvas.create_oval(
                    0, 0, size, size,
                    fill=color,
                    outline="",
                )
                ids_orb.append(oid)
            self._orb_layer_ids.append(ids_orb)

        self._orb_t = 0.0
        self.root.after(100, self._animar_orbes)

    def _animar_orbes(self) -> None:
        """Anima los orbes con movimiento sinusoidal flotante (todas las capas juntas)."""
        if not hasattr(self, "_orb_canvas") or not self._orb_canvas.winfo_exists():
            return

        self._orb_t += 0.04
        cw = self._orb_canvas.winfo_width()
        ch = self._orb_canvas.winfo_height()
        if cw < 10 or ch < 10:
            self.root.after(50, self._animar_orbes)
            return

        for i, orb in enumerate(self._orbes):
            t = self._orb_t
            ox = math.sin(t * orb["speed"] + orb["phase"]) * orb["range_x"]
            oy = math.cos(t * orb["speed"] * 0.7 + orb["phase"]) * orb["range_y"]

            cx = cw * orb["x_rel"] + ox
            cy = ch * orb["y_rel"] + oy

            for j, (size, _color) in enumerate(orb["layers"]):
                self._orb_canvas.coords(
                    self._orb_layer_ids[i][j],
                    cx - size // 2,
                    cy - size // 2,
                    cx + size // 2,
                    cy + size // 2,
                )

        self.root.after(50, self._animar_orbes)

    def _crear_sidebar(self) -> None:
        self.sidebar_items: dict[str, tk.Frame] = {}

        # ── CATEGORÍAS ──
        self._seccion_sidebar(self.sidebar, "CATEGORÍAS")
        grupo_todo = self._grupo_sidebar()
        self._item_sidebar(grupo_todo, "Todo", "all", activo=True)
        for nombre, icono in [
            ("Compressed", "archive"),
            ("Programs", "app"),
            ("Videos", "video"),
            ("Music", "music"),
            ("Pictures", "image"),
            ("Documents", "document"),
        ]:
            self._item_sidebar(grupo_todo, nombre, icono, indent=18)

        # ── ESTADO ──
        self._seccion_sidebar(self.sidebar, "ESTADO")
        grupo_estado = self._grupo_sidebar()
        self._item_sidebar(grupo_estado, "Completado", "check")
        self._item_sidebar(grupo_estado, "Sin completar", "clock")
        self.error_label = self._item_sidebar(grupo_estado, "Con error", "stop", contador="0")

        # ── COLAS ──
        self._seccion_sidebar(self.sidebar, "COLAS")
        grupo_colas = self._grupo_sidebar()
        self._item_sidebar(grupo_colas, "Colas", "queue")
        self.cola_label = self._item_sidebar(grupo_colas, "Main", "folder", indent=18, contador="0")

    def _seccion_sidebar(self, padre: tk.Frame, texto: str) -> None:
        """Pequeña etiqueta de sección en mayúsculas para separar grupos."""
        f = tk.Frame(padre, bg=COLORES["bg"], height=20)
        f.pack(fill="x", pady=(6, 2))
        tk.Label(
            f, text=texto, bg=COLORES["bg"], fg=COLORES["soft"],
            font=(self._font_ui, 8), anchor="w", padx=8,
        ).pack(fill="both", expand=True)

    def _grupo_sidebar(self) -> tk.Frame:
        grupo = tk.Frame(self.sidebar, bg=COLORES["panel"],
                         highlightbackground=COLORES["line"], highlightthickness=1)
        grupo.pack(fill="x", pady=(0, 0), padx=0)
        return grupo

    def _item_sidebar(self, padre: tk.Frame, texto: str, icono: str, indent: int = 0, activo: bool = False, contador: str | None = None) -> tk.Frame:
        color = COLORES["panel_2"] if activo else COLORES["panel"]
        fila = tk.Frame(padre, bg=color, height=38)
        fila.pack(fill="x")
        fila.pack_propagate(False)

        # Indicador lateral (más grueso: 4px, accent cuando activo, transparente si no)
        indicator = tk.Frame(
            fila, bg=COLORES["accent"] if activo else color, width=4,
        )
        indicator.pack(side="left", fill="y")

        # Transición suave en hover/leave
        _anim_token: list[str | None] = [None]
        _PASOS = 6
        _INTERVALO = 12  # 6×12ms = 72ms
        def _cancelar_anim():
            if _anim_token[0] is not None:
                try:
                    self.root.after_cancel(_anim_token[0])
                except Exception:
                    pass
                _anim_token[0] = None
        def _transicion(bg_desde, bg_hasta, paso=0):
            if paso >= _PASOS:
                _anim_token[0] = None
                return
            t = (paso + 1) / _PASOS
            bg = self._interpolar_color(bg_desde, bg_hasta, t)
            try:
                fila.configure(bg=bg)
                indicator.configure(bg=bg)
                for w in fila.winfo_children():
                    try:
                        w.configure(bg=bg)
                    except Exception:
                        pass
            except Exception:
                pass
            _anim_token[0] = self.root.after(_INTERVALO, lambda: _transicion(bg_desde, bg_hasta, paso + 1))
        def on_enter(e):
            actual_bg = fila.cget("bg")
            if actual_bg == COLORES["panel"]:
                _cancelar_anim()
                _transicion(fila.cget("bg"), COLORES["panel_3"])
        def on_leave(e):
            actual_bg = fila.cget("bg")
            if actual_bg == COLORES["panel_3"]:
                _cancelar_anim()
                _transicion(fila.cget("bg"), color)

        fila.bind("<Button-1>", lambda _e, t=texto: self._seleccionar_filtro(t))
        fila.bind("<Enter>", on_enter)
        fila.bind("<Leave>", on_leave)

        icon_color = COLORES["accent"] if activo else COLORES["muted"]
        img = self._crear_icono(icono, icon_color, 16)
        if img:
            icon_label = tk.Label(fila, image=img, bg=color, width=22)
            icon_label.image = img
            icon_label.pack(side="left", padx=(8 + indent, 4))
            icon_label.bind("<Button-1>", lambda _e, t=texto: self._seleccionar_filtro(t))
        else:
            dot = tk.Label(fila, text="›", bg=color, fg=COLORES["accent"] if activo else COLORES["muted"],
                           width=2, font=(self._font_ui, 10))
            dot.pack(side="left", padx=(8 + indent, 4))
            dot.bind("<Button-1>", lambda _e, t=texto: self._seleccionar_filtro(t))

        lbl = tk.Label(fila, text=texto, bg=color,
                       fg=COLORES["text"] if activo else COLORES["muted"],
                       anchor="w", font=(self._font_ui, 9, "bold" if activo else "normal"))
        lbl.pack(side="left", fill="x", expand=True)
        lbl.bind("<Button-1>", lambda _e, t=texto: self._seleccionar_filtro(t))

        if contador is not None:
            cnt_bg = COLORES["accent"] if activo else COLORES["panel_3"]
            cnt_fg = "#ffffff" if activo else COLORES["soft"]
            cnt = tk.Label(
                fila, text=contador,
                bg=cnt_bg, fg=cnt_fg,
                font=(self._font_ui, 8, "bold"),
                padx=6, pady=1,
            )
            cnt.pack(side="right", padx=(0, 8))

        self.sidebar_items[texto] = fila
        return fila

    def _crear_toolbar(self, padre: tk.Frame) -> None:
        toolbar = tk.Frame(padre, bg=COLORES["panel"], height=54,
                           highlightbackground=COLORES["line"], highlightthickness=1)
        toolbar.pack(fill="x")
        toolbar.pack_propagate(False)

        # Botón destacado (principal) con padding izquierdo extra
        tk.Frame(toolbar, bg=COLORES["panel"], width=2).pack(side="left")
        self._tool_button(toolbar, "download", "Nueva descarga", self._dialogo_nueva_descarga, destacado=True)
        self._tool_button(toolbar, "search", "Escanear sitio", self._dialogo_escanear_sitio)
        self._separador(toolbar)
        self._tool_button(toolbar, "play", "Reanudar", self._reanudar)
        self._tool_button(toolbar, "pause", "Pausar", self._pausar)
        self._separador(toolbar)
        self._tool_button(toolbar, "queue-play", "Iniciar cola", self._reanudar_todo)
        self._tool_button(toolbar, "queue-pause", "Detener cola", self._pausar_todo)
        self._tool_button(toolbar, "queue", "Colas", self._mostrar_colas)
        self._tool_button(toolbar, "stop", "Parar todo", self._cancelar_todo)
        self._separador(toolbar)
        self._tool_button(toolbar, "trash", "Eliminar", self._eliminar_seleccion)
        self._tool_button(toolbar, "settings", "Ajustes", self._mostrar_ajustes)
        # Spacer derecho para balance
        tk.Frame(toolbar, bg=COLORES["panel"], width=2).pack(side="left", fill="x", expand=True)

    def _interpolar_color(self, c1: str, c2: str, t: float) -> str:
        """Interpola entre dos colores hex. t=0 → c1, t=1 → c2."""
        r1 = int(c1[1:3], 16); g1 = int(c1[3:5], 16); b1 = int(c1[5:7], 16)
        r2 = int(c2[1:3], 16); g2 = int(c2[3:5], 16); b2 = int(c2[5:7], 16)
        r = int(r1 + (r2 - r1) * t)
        g = int(g1 + (g2 - g1) * t)
        b = int(b1 + (b2 - b1) * t)
        return f"#{r:02x}{g:02x}{b:02x}"

    def _tool_button(self, padre: tk.Frame, icono: str, texto: str, comando, destacado: bool = False) -> None:
        """Crea un botón premium en la barra de herramientas."""
        if ctk:
            color_icono = "#ffffff" if destacado else COLORES["muted"]
            imagen = self._crear_icono(icono, color_icono, 18, ctk_image=True)
            boton = ctk.CTkButton(
                padre,
                text=texto,
                image=imagen,
                compound="top",
                command=comando,
                fg_color=COLORES["accent"] if destacado else "transparent",
                hover_color=COLORES["accent_3"] if destacado else COLORES["panel_3"],
                text_color="#ffffff" if destacado else COLORES["muted"],
                text_color_disabled=COLORES["soft"],
                width=108 if destacado else 78,
                height=44,
                corner_radius=8,
                border_width=0 if destacado else 1,
                border_color=COLORES["accent"] if destacado else COLORES["line"],
                font=(self._font_ui, 7),
            )
            boton.pack(side="left", padx=(3, 0), pady=5)
            return

        # ── Fallback tkinter premium ──
        bg_normal = COLORES["panel"]
        bg_hover  = COLORES["panel_3"]
        bg_accent = COLORES["accent"]
        bg_btn    = bg_accent if destacado else bg_normal
        fg_txt    = "#ffffff" if destacado else COLORES["muted"]
        ancho     = 106 if destacado else 76

        boton = tk.Frame(padre, bg=bg_btn, width=ancho, height=46, cursor="hand2")
        boton.pack(side="left", padx=(3, 0), pady=5)
        boton.pack_propagate(False)

        img = self._crear_icono(icono, "#ffffff" if destacado else COLORES["muted"], 16)
        lbl_ico = tk.Label(boton, bg=bg_btn, cursor="hand2")
        if img:
            lbl_ico.configure(image=img)
            lbl_ico.image = img
        lbl_ico.pack(pady=(6, 0))

        lbl_txt = tk.Label(boton, text=texto, bg=bg_btn, fg=fg_txt,
                           font=(self._font_ui, 7), cursor="hand2")
        lbl_txt.pack(pady=(0, 3))

        def _click(_e=None):
            comando()

        # ── Transición suave (8 pasos × 10ms = 80ms) ──
        _anim_token: list[str | None] = [None]  # mutable container for after ID
        _PASOS = 8
        _INTERVALO = 10

        def _cancelar_anim():
            if _anim_token[0] is not None:
                try:
                    self.root.after_cancel(_anim_token[0])
                except Exception:
                    pass
                _anim_token[0] = None

        def _transicion(bg_desde: str, bg_hasta: str, fg_desde: str, fg_hasta: str, paso: int = 0) -> None:
            if paso >= _PASOS:
                _anim_token[0] = None
                return
            t = (paso + 1) / _PASOS
            bg = self._interpolar_color(bg_desde, bg_hasta, t)
            fg = self._interpolar_color(fg_desde, fg_hasta, t)
            try:
                boton.configure(bg=bg)
                lbl_ico.configure(bg=bg)
                lbl_txt.configure(bg=bg, fg=fg)
            except Exception:
                pass
            _anim_token[0] = self.root.after(_INTERVALO, lambda: _transicion(bg_desde, bg_hasta, fg_desde, fg_hasta, paso + 1))

        def _enter(_e):
            if not destacado:
                _cancelar_anim()
                _transicion(boton.cget("bg"), bg_hover, lbl_txt.cget("fg"), COLORES["text"])

        def _leave(_e):
            if not destacado:
                _cancelar_anim()
                _transicion(boton.cget("bg"), bg_normal, lbl_txt.cget("fg"), COLORES["muted"])

        for w in (boton, lbl_ico, lbl_txt):
            w.bind("<Button-1>", _click)
            w.bind("<Enter>", _enter)
            w.bind("<Leave>", _leave)

    def _separador(self, padre: tk.Frame) -> None:
        """Separador vertical minimalista y elegante."""
        tk.Frame(padre, bg=COLORES["line"], width=1, height=28).pack(side="left", padx=5, pady=13)

    def _crear_tabla(self, padre: tk.Frame) -> None:
        contenedor = tk.Frame(padre, bg=COLORES["bg"], highlightbackground=COLORES["line"], highlightthickness=1)
        contenedor.pack(fill="both", expand=True)

        columnas = ("check", "nombre", "tipo", "tamano", "progreso", "estado", "velocidad", "tiempo", "anadido")
        self.tree = ttk.Treeview(contenedor, columns=columnas, show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="")
        self.tree.column("#0", width=42, minwidth=42, anchor="center", stretch=False)
        encabezados = [
            ("check",   "☐",              34,  "center"),
            ("nombre",  "Nombre",         260, "w"),
            ("tipo",    "Tipo",            90, "center"),
            ("tamano",  "Tamaño",          88, "e"),
            ("progreso","Progreso",        140, "center"),
            ("estado",  "Estado",          110, "w"),
            ("velocidad","Velocidad",      96,  "w"),
            ("tiempo",  "Tiempo restante", 110, "w"),
            ("anadido", "Añadido",         110, "w"),
        ]
        for col, titulo, ancho, anchor in encabezados:
            self._encabezados_tabla[col] = titulo
            self.tree.heading(col, text=titulo, command=lambda c=col: self._ordenar_por(c))
            self.tree.column(col, width=ancho, anchor=anchor, stretch=col == "nombre")
        self._actualizar_flechas_orden()

        # Scrollbar vertical (siempre visible) — más delgada y premium
        scroll_v = ttk.Scrollbar(contenedor, orient="vertical", command=self.tree.yview)
        scroll_h = ttk.Scrollbar(contenedor, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll_v.set, xscrollcommand=scroll_h.set)

        # Estilo de scrollbar personalizado
        style = ttk.Style()
        style.configure("Premium.Vertical.TScrollbar",
            background=COLORES["panel_3"],
            troughcolor=COLORES["bg"],
            bordercolor=COLORES["bg"],
            arrowcolor=COLORES["bg"],
            relief="flat",
            width=8,
        )
        style.map("Premium.Vertical.TScrollbar",
            background=[("active", COLORES["accent_2"]), ("pressed", COLORES["accent"])],
        )
        style.configure("Premium.Horizontal.TScrollbar",
            background=COLORES["panel_3"],
            troughcolor=COLORES["bg"],
            bordercolor=COLORES["bg"],
            arrowcolor=COLORES["bg"],
            relief="flat",
            width=8,
        )
        style.map("Premium.Horizontal.TScrollbar",
            background=[("active", COLORES["accent_2"]), ("pressed", COLORES["accent"])],
        )
        scroll_v.configure(style="Premium.Vertical.TScrollbar")
        scroll_h.configure(style="Premium.Horizontal.TScrollbar")

        scroll_v.pack(side="right", fill="y")
        scroll_h.pack(side="bottom", fill="x")
        self.tree.pack(side="left", fill="both", expand=True, padx=(0, 0))

        # Rueda del ratón → scroll vertical
        def _tree_wheel(e):
            self.tree.yview_scroll(int(-1 * (e.delta / 120)), "units")
        self.tree.bind("<MouseWheel>", _tree_wheel)
        self.tree.tag_configure("completada", foreground=COLORES["success"])
        self.tree.tag_configure("corrupto", foreground=COLORES["warning"])
        self.tree.tag_configure("error", foreground=COLORES["danger"])
        self.tree.tag_configure("envivo", foreground=COLORES["danger"])
        self.tree.tag_configure("normal", foreground=COLORES["text"])
        self.tree.tag_configure("pausada", foreground=COLORES["soft"])
        self.tree.tag_configure("encola", foreground=COLORES["muted"])
        self.tree.bind("<Button-1>", self._click_tabla)
        self.tree.bind("<Double-1>", lambda _e: self._abrir_archivo())
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._actualizar_seleccion_visual())
        self.tree.bind("<Button-3>", self._mostrar_menu_contextual)
        self.tree.bind("<Button-2>", self._mostrar_menu_contextual)
        # Ajuste responsivo: redistribuir columnas al redimensionar ventana
        self.tree.bind("<Configure>", self._ajustar_columnas_responsivo)
        self.root.bind("<Configure>", lambda e: self._ajustar_columnas_responsivo(e) if e.widget is self.root else None)

    def _ajustar_columnas_responsivo(self, event=None) -> None:
        """Redistribuye el ancho de la columna Nombre cuando cambia el tamaño de la ventana."""
        try:
            total_w = self.tree.winfo_width()
            if total_w < 50:
                return
            # Anchos fijos de las demás columnas
            fijos = {
                "check": 34, "tipo": 90, "tamano": 88,
                "progreso": 140, "estado": 110,
                "velocidad": 96, "tiempo": 110, "anadido": 110,
            }
            icono_col = 42   # columna #0
            scroll_w  = 12   # scrollbar
            padding   = 4
            usado = icono_col + scroll_w + padding + sum(fijos.values())
            nombre_w = max(180, total_w - usado)
            self.tree.column("nombre", width=nombre_w)
        except Exception:
            pass

    def _mostrar_menu_contextual(self, event) -> None:
        fila = self.tree.identify_row(event.y)
        if not fila:
            return
        if fila not in self.tree.selection():
            self.tree.selection_set(fila)
        self.tree.focus(fila)
        contexto = self._contexto_seleccionado()
        if not contexto:
            return

        menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=COLORES["panel"],
            fg=COLORES["text"],
            activebackground=COLORES["accent"],
            activeforeground="#ffffff",
            disabledforeground=COLORES["soft"],
            borderwidth=0,
            relief="flat",
            font=(self._font_ui, 10),
        )
        self._llenar_menu_contextual(menu, contexto)
        menu.tk_popup(event.x_root, event.y_root)

    def _llenar_menu_contextual(self, menu: tk.Menu, contexto: tuple[str, object]) -> None:
        contextos = self._contextos_seleccionados() or [contexto]
        multiple = len(contextos) > 1
        tipo, item = contexto
        estado = self._item_estado(item)
        activo = tipo == "live"
        puede_abrir = self._item_path(item).exists()
        puede_pausar = any(t == "live" and self._item_estado(i) not in ESTADOS_FINALES and self._item_estado(i) != "Pausada" for t, i in contextos)
        puede_reanudar = any(t == "live" and self._item_estado(i) == "Pausada" for t, i in contextos)
        tiene_url = any(self._item_url(i) for _t, i in contextos)
        puede_mover = all(self._item_path(i).exists() for _t, i in contextos)

        # Pre-cargar iconos (16px) usando los archivos SVG de la carpeta icons
        ico_open = self._crear_icono("all", "#ffffff", 16)
        ico_fold = self._crear_icono("folder", "#ffffff", 16)
        ico_play = self._crear_icono("play", "#ffffff", 16)
        ico_paus = self._crear_icono("pause", "#ffffff", 16)
        ico_delt = self._crear_icono("trash", "#ffffff", 16)
        ico_refr = self._crear_icono("history", "#ffffff", 16)
        ico_cola = self._crear_icono("queue", "#ffffff", 16)
        ico_copy = self._crear_icono("copiar", "#ffffff", 16)
        ico_ai   = self._crear_icono("logo", COLORES["accent"], 16)
        ico_edit = self._crear_icono("settings", "#ffffff", 16)
        ico_prop = self._crear_icono("propiedades", "#ffffff", 16)

        menu.add_command(label="  Abrir\tCtrl+O", image=ico_open, compound="left", command=self._abrir_archivo, state="normal" if puede_abrir and not multiple else "disabled")
        menu.add_command(label="  Abrir ubicación\tCtrl+F", image=ico_fold, compound="left", command=self._abrir_carpeta_item, state="normal" if not multiple else "disabled")
        menu.add_separator()
        
        if activo:
            if estado == "Descargando":
                menu.add_command(label="  Pausar\tCtrl+P", image=ico_paus, compound="left", command=self._pausar, state="normal" if puede_pausar else "disabled")
            elif estado == "Pausada":
                menu.add_command(label="  Reanudar\tCtrl+R", image=ico_play, compound="left", command=self._reanudar, state="normal" if puede_reanudar else "disabled")
        
        menu.add_command(label=f"  Eliminar selección ({len(contextos)})\tSupr", image=ico_delt, compound="left", command=self._eliminar_seleccion)
        
        # Opción Reparar si hay error de integridad
        if any(hasattr(i, "error_integridad") and i.error_integridad for _t, i in contextos):
            ico_repair = self._crear_icono("settings", COLORES["accent"], 16)
            menu.add_command(label="  Reparar sectores corruptos", image=ico_repair, compound="left", command=self._reparar_descarga)

        retry_label = "  Reintentar descarga" if estado == "Error" else "  Reiniciar descarga"
        menu.add_command(label=retry_label, image=ico_refr, compound="left", command=self._reiniciar_descarga, state="normal" if tiene_url else "disabled")
        menu.add_separator()

        cola_menu = self._submenu()
        cola_menu.add_command(label="  Main", command=self._mover_a_cola_main)
        menu.add_cascade(label="  Mover a la cola", image=ico_cola, compound="left", menu=cola_menu)

        categoria_menu = self._submenu()
        for categoria in ["Compressed", "Programs", "Videos", "Music", "Pictures", "Documents"]:
            categoria_menu.add_command(label=f"  {categoria}", command=lambda c=categoria: self._mover_a_categoria(c))
        menu.add_cascade(label="  Mover a la categoría", image=ico_fold, compound="left", menu=categoria_menu, state="normal" if puede_mover else "disabled")

        copiar_menu = self._submenu()
        copiar_menu.add_command(label="  SHA256", command=lambda: self._copiar_al_portapapeles(self._item_hash(item)))
        menu.add_cascade(label="  Copiar", image=ico_copy, compound="left", menu=copiar_menu)
        
        menu.add_separator()
        menu.add_command(label="  Analizar error con IA", image=ico_ai, compound="left", command=self._analizar_error_seleccionado, 
                         state="normal" if estado == "Error" and not multiple else "disabled")

        menu.add_separator()
        menu.add_command(label="  Editar\tCtrl+E", image=ico_edit, compound="left", command=self._editar_item, state="normal" if not multiple else "disabled")
        menu.add_command(label="  Suma de verificación", image=ico_prop, compound="left", command=self._mostrar_suma_verificacion, state="normal" if not multiple else "disabled")
        menu.add_command(label="  Mostrar propiedades\tCtrl+I", image=ico_prop, compound="left", command=self._mostrar_propiedades, state="normal" if not multiple else "disabled")

    def _submenu(self) -> tk.Menu:
        return tk.Menu(
            self.root,
            tearoff=0,
            bg=COLORES["panel"],
            fg=COLORES["text"],
            activebackground=COLORES["accent"],
            activeforeground="#ffffff",
            disabledforeground=COLORES["soft"],
            borderwidth=0,
            relief="flat",
            font=(self._font_ui, 10),
        )

    def _crear_estado_inferior(self) -> None:
        bottom = tk.Frame(self.root, bg=COLORES["panel"], height=34,
                          highlightbackground=COLORES["line"], highlightthickness=1)
        bottom.pack(fill="x", side="bottom")
        bottom.pack_propagate(False)

        # ── Lado izquierdo: barra de progreso global + texto ──
        left_block = tk.Frame(bottom, bg=COLORES["panel"])
        left_block.pack(side="left", padx=(14, 0), pady=6)

        # Barra con track más elegante
        self.progress = ttk.Progressbar(left_block, mode="determinate", length=140)
        self.progress.pack(side="left", pady=1)

        tk.Label(left_block, textvariable=self.estado_var, bg=COLORES["panel"],
                 fg=COLORES["soft"], font=(self._font_ui, 8)).pack(side="left", padx=(8, 0), pady=1)

        # ── Separador izquierdo ──
        sep1 = tk.Frame(bottom, bg=COLORES["line"], width=1, height=18)
        sep1.pack(side="right", padx=8, pady=8)

        # ── Velocidad con icono animado ──
        vel_frame = tk.Frame(bottom, bg=COLORES["panel"])
        vel_frame.pack(side="right", pady=8)
        dot = tk.Canvas(vel_frame, width=6, height=6, bg=COLORES["panel"], highlightthickness=0)
        dot.pack(side="left", padx=(0, 4))
        dot.create_oval(0, 0, 6, 6, fill=COLORES["success"], outline="")
        tk.Label(vel_frame, textvariable=self.velocidad_var, bg=COLORES["panel"],
                 fg=COLORES["text"], font=(self._font_ui, 8, "bold")).pack(side="left")

        # ── Separador de velocidad ──
        sep2 = tk.Frame(bottom, bg=COLORES["line"], width=1, height=18)
        sep2.pack(side="right", padx=8, pady=8)

        # ── Contador de activas ──
        activas_frame = tk.Frame(bottom, bg=COLORES["panel"])
        activas_frame.pack(side="right", pady=8, padx=(0, 14))
        self.activas_var = tk.StringVar(value="0 activas")
        tk.Label(activas_frame, textvariable=self.activas_var, bg=COLORES["panel"],
                 fg=COLORES["muted"], font=(self._font_ui, 8)).pack(side="left")

    def _dialogo_escanear_sitio(self) -> None:
        """Ventana premium para escaneo profundo de sitios web."""
        win = tk.Toplevel(self.root)
        win.title("Escanear Sitio")
        win.geometry("540x300")
        win.configure(bg=COLORES["bg"])
        win.transient(self.root)
        win.grab_set()
        win.resizable(False, False)

        x = self.root.winfo_x() + (self.root.winfo_width() // 2) - 270
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - 150
        win.geometry(f"+{x}+{y}")

        hdr = tk.Frame(win, bg=COLORES["panel"], pady=20)
        hdr.pack(fill="x")
        
        # Barra de acento degradado
        accent_bar = tk.Frame(hdr, bg=COLORES["accent_2"], height=3)
        accent_bar.pack(fill="x", side="bottom")
        
        ico_search = self._crear_icono("search", COLORES["accent_2"], 32)
        if ico_search:
            tk.Label(hdr, image=ico_search, bg=COLORES["panel"]).pack()
            
        tk.Label(hdr, text="ESCANEO PROFUNDO DE SITIO", bg=COLORES["panel"], fg=COLORES["accent_2"], 
                 font=(self._font_ui, 11, "bold")).pack(pady=(10, 0))
        tk.Label(hdr, text="Busca automáticamente videos y streams en la página", bg=COLORES["panel"], 
                 fg=COLORES["soft"], font=(self._font_ui, 8)).pack()

        body = tk.Frame(win, bg=COLORES["bg"], pady=20, padx=30)
        body.pack(fill="both", expand=True)

        if ctk:
            entry = ctk.CTkEntry(body, placeholder_text="Ingresa la URL del sitio (ej: https://animeflv.net)", 
                                 width=460, height=40,
                                 fg_color=COLORES["panel_2"], border_color=COLORES["line"],
                                 corner_radius=8,
                                 text_color="#ffffff", font=(self._font_ui, 10))
            entry.pack(fill="x", pady=10)
        else:
            entry = tk.Entry(body, bg=COLORES["panel_2"], fg="white", relief="flat", font=("Segoe UI", 10), bd=8)
            entry.pack(fill="x", pady=10)

        def run_scan():
            url = entry.get().strip()
            if not url: return
            win.destroy()
            self._info("Escaneando", f"Buscando videos en {url}...\nEsto puede tardar unos segundos.")
            threading.Thread(target=lambda: self._ejecutar_escaneo(url), daemon=True).start()

        footer = tk.Frame(win, bg=COLORES["bg"], pady=15)
        footer.pack(fill="x", side="bottom")

        if ctk:
            ctk.CTkButton(footer, text="INICIAR ESCANEO", width=200, height=36,
                          fg_color=COLORES["accent"], hover_color=COLORES["accent_3"],
                          corner_radius=8,
                          font=(self._font_ui, 9, "bold"),
                          command=run_scan).pack()
        else:
            tk.Button(footer, text="Escanear", command=run_scan, bg=COLORES["accent"], fg="white", relief="flat").pack()

    def _ejecutar_escaneo(self, url: str) -> None:
        try:
            self.gestor.agregar(url, use_deep_scan=True)
        except Exception as e:
            self.root.after(0, lambda: self._alerta("Error al escanear", str(e)))

    def _dialogo_nueva_descarga(self) -> None:
        """Ventana premium de nueva descarga con soporte para click derecho -> pegar."""
        win = tk.Toplevel(self.root)
        win.title("Nueva Descarga")
        win.geometry("540x320")
        win.configure(bg=COLORES["bg"])
        win.transient(self.root)
        win.grab_set()
        win.resizable(False, False)

        # Centrar respecto a la principal
        x = self.root.winfo_x() + (self.root.winfo_width() // 2) - 270
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - 160
        win.geometry(f"+{x}+{y}")

        hdr = tk.Frame(win, bg=COLORES["panel"], pady=15)
        hdr.pack(fill="x")
        
        # Barra de acento degradado
        accent_bar = tk.Frame(hdr, bg=COLORES["accent_2"], height=3)
        accent_bar.pack(fill="x", side="bottom")
        
        ico_add = self._crear_icono("add", COLORES["accent_2"], 24)
        if ico_add:
            tk.Label(hdr, image=ico_add, bg=COLORES["panel"]).pack(pady=(10, 0))
            
        tk.Label(hdr, text="INGRESAR URL DE DESCARGA", bg=COLORES["panel"], fg=COLORES["accent_2"], 
                 font=(self._font_ui, 11, "bold")).pack(pady=(5, 10))
        tk.Label(hdr, text="Pega el enlace para comenzar la descarga", bg=COLORES["panel"], 
                 fg=COLORES["soft"], font=(self._font_ui, 8)).pack()

        body = tk.Frame(win, bg=COLORES["bg"], pady=20, padx=30)
        body.pack(fill="both", expand=True)

        if ctk:
            entry = ctk.CTkEntry(body, placeholder_text="https://ejemplo.com/video.mp4", 
                                 width=460, height=40,
                                 fg_color=COLORES["panel_2"], border_color=COLORES["line"],
                                 text_color="#ffffff", font=(self._font_ui, 10),
                                 corner_radius=8)
            entry.pack(fill="x", pady=10)
            
            # Checkbox MP3
            mp3_var = ctk.BooleanVar(value=False)
            chk_mp3 = ctk.CTkCheckBox(body, text="Convertir a MP3 (YouTube/Social)", 
                                      variable=mp3_var, font=(self._font_ui, 9),
                                      fg_color=COLORES["accent"], hover_color=COLORES["accent_2"],
                                      corner_radius=4)
            chk_mp3.pack(anchor="w", pady=(5, 0))
        else:
            entry = tk.Entry(body, bg=COLORES["panel_2"], fg="white", insertbackground="white", 
                             relief="flat", font=(self._font_ui, 10), bd=8)
            entry.pack(fill="x", pady=10)
            mp3_var = tk.BooleanVar(value=False)
            chk_mp3 = tk.Checkbutton(body, text="Convertir a MP3", variable=mp3_var,
                                     bg=COLORES["bg"], fg="white", selectcolor=COLORES["panel"])
            chk_mp3.pack(anchor="w")

        # --- Menú contextual (Click Derecho -> Pegar) ---
        menu = tk.Menu(win, tearoff=0, bg=COLORES["panel_2"], fg="white", 
                       activebackground=COLORES["accent"], activeforeground="white", font=(self._font_ui, 9))
        
        def paste_action():
            try:
                text = self.root.clipboard_get()
                entry.insert("insert", text)
            except Exception:
                pass

        menu.add_command(label="  📋 Pegar  ", command=paste_action)
        
        def show_menu(e):
            menu.tk_popup(e.x_root, e.y_root)
        
        entry.bind("<Button-3>", show_menu)
        entry.focus_set()

        def aceptar(e=None):
            url = entry.get().strip()
            if url:
                self.url_var.set(url)
                self._agregar_url(audio_only=mp3_var.get())
            win.destroy()

        win.bind("<Return>", aceptar)

        footer = tk.Frame(win, bg=COLORES["bg"], pady=15)
        footer.pack(fill="x", side="bottom")

        if ctk:
            btn_container = tk.Frame(footer, bg=COLORES["bg"])
            btn_container.pack(expand=True)
            
            ctk.CTkButton(btn_container, text="CANCELAR", width=140, height=36,
                          fg_color=COLORES["panel_3"], hover_color=COLORES["line"],
                          corner_radius=8,
                          font=(self._font_ui, 9),
                          command=win.destroy).pack(side="left", padx=10)
            
            ctk.CTkButton(btn_container, text="AGREGAR", width=140, height=36,
                          fg_color=COLORES["accent"], hover_color=COLORES["accent_3"],
                          font=(self._font_ui, 9, "bold"),
                          corner_radius=8,
                          command=aceptar).pack(side="left", padx=10)
        else:
            tk.Button(footer, text="Agregar", command=aceptar, bg=COLORES["accent"], fg="white", 
                      relief="flat", padx=20, pady=5).pack()

    def _dialogo_lote(self) -> None:
        """Muestra ventana para añadir múltiples URLs (una por línea)."""
        win = tk.Toplevel(self.root)
        win.title("Añadir lote de URLs")
        win.geometry("500x400")
        win.configure(bg=COLORES["bg"])
        win.transient(self.root)
        win.grab_set()

        hdr = tk.Frame(win, bg=COLORES["panel"], pady=14)
        hdr.pack(fill="x")
        # Barra de acento
        tk.Frame(hdr, bg=COLORES["accent_2"], height=3).pack(fill="x", side="bottom")
        tk.Label(hdr, text="📋  Añadir lote de URLs", bg=COLORES["panel"], fg=COLORES["text"], 
                 font=(self._font_ui, 11, "bold")).pack(pady=(10, 4))
        tk.Label(hdr, text="Pega una URL por línea — http, https, ftp o magnet", 
                 bg=COLORES["panel"], fg=COLORES["soft"], font=(self._font_ui, 8)).pack(pady=(0, 10))

        txt = tk.Text(win, bg=COLORES["panel_2"], fg=COLORES["text"], font=("Consolas", 10), insertbackground="white", bd=0, padx=10, pady=10)
        txt.pack(fill="both", expand=True, padx=15, pady=15)
        txt.focus_set()

        pie = tk.Frame(win, bg=COLORES["bg"], pady=12)
        pie.pack(fill="x")

        def procesar():
            urls = txt.get("1.0", "end").splitlines()
            validas = [u.strip() for u in urls if u.strip().startswith(("http", "ftp", "magnet"))]
            if validas:
                def run():
                    for u in validas:
                        try: self.gestor.agregar(u)
                        except Exception: pass
                threading.Thread(target=run, daemon=True).start()
                self._info("Lote", f"Se han añadido {len(validas)} descargas a la cola.")
            win.destroy()

        tk.Button(pie, text="Añadir todo", command=procesar, bg=COLORES["accent"], fg="white", relief="flat", font=("Segoe UI", 10, "bold"), padx=20, pady=5).pack(side="right", padx=15)
        tk.Button(pie, text="Cancelar", command=win.destroy, bg=COLORES["panel_3"], fg=COLORES["text"], relief="flat", padx=15).pack(side="right")

    def _agregar_url(self, audio_only: bool = False) -> None:
        url = self.url_var.get().strip()
        if not url.startswith(("http://", "https://", "ftp://", "magnet:")):
            self._error("URL invalida", "Ingresa una URL http, https, ftp o magnet.")
            return
        self._actualizar_opciones()
        threading.Thread(target=self._agregar_url_background, args=(url, audio_only), daemon=True).start()
        self.url_var.set("")
        self.filtro_actual = "Todo"
        self._pintar_sidebar()

    def _agregar_url_background(self, url: str, audio_only: bool = False) -> None:
        try:
            self.gestor.agregar(url, audio_only=audio_only)
        except Exception as exc:
            self.root.after(0, lambda: self._error("No se pudo agregar", str(exc)))

    def _resolver_conflicto_archivo(self, destino: Path) -> str:
        with self._lock_conflicto:
            # Si han pasado más de 15 segundos desde el último conflicto, reseteamos la decisión global
            # para no afectar a futuras descargas individuales.
            ahora = time.time()
            if hasattr(self, '_last_conflict_time') and (ahora - self._last_conflict_time > 20):
                self._decision_conflicto_global = None
            
            self._last_conflict_time = ahora

            # Si ya hay una decisión global activa, la aplicamos sin preguntar
            if self._decision_conflicto_global:
                return self._decision_conflicto_global

            # De lo contrario, preguntamos al usuario (en el hilo principal si estamos en otro)
            if threading.current_thread() is threading.main_thread():
                return self._preguntar_conflicto_archivo(destino)

            respuesta = queue.Queue(maxsize=1)
            def preguntar() -> None:
                respuesta.put(self._preguntar_conflicto_archivo(destino))
            self.root.after(0, preguntar)
            try:
                # Esperamos a que el usuario responda la ventana (que setea el global si marcó el check)
                return respuesta.get(timeout=300)
            except Exception:
                return "renombrar"

    def _preguntar_conflicto_archivo(self, destino: Path) -> str:
        """Muestra ventana profesional con alto contraste para visibilidad clara."""
        win = tk.Toplevel(self.root)
        win.title("Conflicto de Archivo")
        win.geometry("540x320")
        win.configure(bg=COLORES["bg"])
        win.transient(self.root)
        win.grab_set()
        win.resizable(False, False)

        # Centrar con precisión
        x = self.root.winfo_x() + (self.root.winfo_width() // 2) - 270
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - 160
        win.geometry(f"+{x}+{y}")

        res = {"opcion": "renombrar"}
        recordar_var = tk.BooleanVar(value=False)

        # ── Header con Contraste ──
        hdr = tk.Frame(win, bg=COLORES["panel_2"], pady=16)
        hdr.pack(fill="x")
        
        # Barra de acento degradado
        accent_bar = tk.Frame(hdr, bg=COLORES["danger"], height=3)
        accent_bar.pack(fill="x", side="bottom")
        
        # Texto en blanco puro para máxima visibilidad
        tk.Label(hdr, text="⚠  ARCHIVO EXISTENTE DETECTADO", bg=COLORES["panel_2"], fg="#ffffff", 
                 font=(self._font_ui, 11, "bold")).pack(pady=(10, 4))
        tk.Label(hdr, text="Elige cómo proceder con el siguiente archivo:", bg=COLORES["panel_2"],
                 fg=COLORES["soft"], font=(self._font_ui, 9)).pack()

        # Cuerpo (Contenedor principal)
        body = tk.Frame(win, bg=COLORES["bg"], pady=25, padx=40)
        body.pack(fill="both", expand=True)

        tk.Label(body, text="Elige cómo proceder con el siguiente archivo:", 
                 bg=COLORES["bg"], fg=COLORES["muted"], font=(self._font_ui, 10)).pack(pady=(0, 12))
        
        # Caja de archivo (Fondo más claro para que destaque)
        filename_box = tk.Frame(body, bg=COLORES["panel_3"], padx=20, pady=18,
                                highlightbackground=COLORES["accent_2"], highlightthickness=1)
        filename_box.pack(fill="x", pady=(0, 20))
        
        # Texto en color éxito (verde suave) para que resalte el nombre
        tk.Label(filename_box, text=destino.name, bg=COLORES["panel_3"], fg=COLORES["success"], 
                 font=(self._font_mono, 10, "bold"), wraplength=420).pack()

        # Checkbox centrado y visible
        if ctk:
            cb = ctk.CTkCheckBox(body, text="Recordar esta decisión para toda la cola actual", 
                                 variable=recordar_var, font=(self._font_ui, 10),
                                 text_color=COLORES["text"],
                                 fg_color=COLORES["accent"], hover_color=COLORES["accent_2"],
                                 border_color=COLORES["muted"], corner_radius=6)
            cb.pack(anchor="center")
        else:
            tk.Checkbutton(body, text="Recordar esta decisión", 
                           variable=recordar_var, bg=COLORES["bg"], fg="#ffffff",
                           selectcolor=COLORES["panel"]).pack()

        # Footer con botones CLAROS y VISIBLES
        footer = tk.Frame(win, bg=COLORES["bg"], pady=16)
        footer.pack(fill="x", side="bottom")

        # Contenedor para centrar el bloque de botones
        btn_container = tk.Frame(footer, bg=COLORES["bg"])
        btn_container.pack(expand=True)

        def seleccionar(op):
            res["opcion"] = op
            if recordar_var.get():
                self._decision_conflicto_global = op
            win.destroy()

        if ctk:
            btn_w = 140
            btn_h = 36
            # Usar colores vibrantes y texto blanco para los botones
            ctk.CTkButton(btn_container, text="OMITIR", width=btn_w, height=btn_h,
                          fg_color="#374151", hover_color="#4b5563",
                          text_color="#ffffff", font=(self._font_ui, 9, "bold"),
                          command=lambda: seleccionar("omitir")).pack(side="left", padx=10)
            
            ctk.CTkButton(btn_container, text="COPIA", width=btn_w, height=btn_h,
                          fg_color=COLORES["accent_2"], hover_color="#0ea5e9",
                          text_color="#ffffff", font=(self._font_ui, 9, "bold"),
                          command=lambda: seleccionar("renombrar")).pack(side="left", padx=10)
            
            ctk.CTkButton(btn_container, text="REEMPLAZAR", width=btn_w, height=btn_h,
                          fg_color=COLORES["danger"], hover_color="#e11d48",
                          text_color="#ffffff", font=(self._font_ui, 9, "bold"),
                          command=lambda: seleccionar("reemplazar")).pack(side="left", padx=10)
        else:
            tk.Button(btn_container, text="Omitir", command=lambda: seleccionar("omitir"),
                      bg="#374151", fg="white", relief="flat", padx=15, pady=8).pack(side="left", padx=5)
            tk.Button(btn_container, text="Copia", command=lambda: seleccionar("renombrar"),
                      bg=COLORES["accent_2"], fg="white", relief="flat", padx=15, pady=8).pack(side="left", padx=5)
            tk.Button(btn_container, text="Reemplazar", command=lambda: seleccionar("reemplazar"),
                      bg=COLORES["danger"], fg="white", relief="flat", padx=15, pady=8).pack(side="left", padx=5)

        win.wait_window()
        return res["opcion"]

    def _ordenar_por(self, columna: str) -> None:
        if columna == "check":
            return
        if self.sort_column == columna:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column = columna
            self.sort_reverse = columna in {"anadido", "tamano"}
        self._actualizar_flechas_orden()
        self._refrescar_lista()

    def _actualizar_flechas_orden(self) -> None:
        for col, titulo in self._encabezados_tabla.items():
            if col == "check":
                current_text = self.tree.heading(col, "text") or titulo
                self.tree.heading(col, text=current_text,
                                  command=self._alternar_seleccion_visible)
                continue
            # Columna activa: flecha según dirección; demás: flecha tenue siempre visible
            if col == self.sort_column:
                flecha = "  ▼" if self.sort_reverse else "  ▲"
            else:
                flecha = "  ↕"   # flecha neutra siempre visible en columnas inactivas
            self.tree.heading(col,
                              text=f"{titulo}{flecha}",
                              command=lambda c=col: self._ordenar_por(c))

    def _click_tabla(self, event):
        if self.tree.identify_region(event.x, event.y) == "heading":
            return None
            
        fila = self.tree.identify_row(event.y)
        columna = self.tree.identify_column(event.x)
        if columna != "#1" or not fila:
            return None
        seleccion = set(self.tree.selection())
        if fila in seleccion:
            seleccion.remove(fila)
        else:
            seleccion.add(fila)
            self.tree.focus(fila)
        self.tree.selection_set(tuple(seleccion))
        self._actualizar_seleccion_visual()
        return "break"

    def _alternar_seleccion_visible(self) -> None:
        visibles = self.tree.get_children()
        if not visibles:
            return
        seleccion = set(self.tree.selection())
        if len(seleccion.intersection(visibles)) == len(visibles):
            self.tree.selection_remove(*visibles)
        else:
            self.tree.selection_add(*visibles)
        self._actualizar_seleccion_visual()

    def _actualizar_seleccion_visual(self) -> None:
        seleccion = set(self.tree.selection())
        visibles = self.tree.get_children()
        for iid in visibles:
            self.tree.set(iid, "check", "☑" if iid in seleccion else "☐")
        todo_visible = bool(visibles) and len(seleccion.intersection(visibles)) == len(visibles)
        self.tree.heading("check", text="☑" if todo_visible else "☐", command=self._alternar_seleccion_visible)
        self._actualizar_barra_progreso()

    def _seleccionar_filtro(self, filtro: str) -> None:
        self.filtro_actual = filtro
        self._pintar_sidebar()
        self._refrescar_lista()
        # devolver foco al árbol para que no quede en un widget del sidebar
        self.tree.focus_set()

    def _pintar_sidebar(self) -> None:
        for nombre, frame in self.sidebar_items.items():
            activo = nombre == self.filtro_actual
            bg_fila   = COLORES["panel_2"] if activo else COLORES["panel"]
            ind_color = COLORES["accent"]  if activo else bg_fila
            fg_lbl    = COLORES["text"]    if activo else COLORES["muted"]
            font_lbl  = (self._font_ui, 9, "bold" if activo else "normal")
            icon_fg   = COLORES["accent"]  if activo else COLORES["muted"]

            children = frame.winfo_children()
            for i, widget in enumerate(children):
                if i == 0:
                    # Primer hijo = indicator (4px Frame)
                    widget.configure(bg=ind_color)
                elif isinstance(widget, tk.Label):
                    # Etiqueta de texto → nuevo color/font
                    widget.configure(bg=bg_fila, fg=fg_lbl, font=font_lbl)
                else:
                    widget.configure(bg=bg_fila)
            # Fondo del frame principal
            frame.configure(bg=bg_fila)

            # Actualizar icono si existe (re-crear con el color correcto)
            # Buscar icono por nombre en el texto del item (tercer widget suele ser icono)
            if len(children) >= 3:
                icon_widget = children[2]
                if isinstance(icon_widget, tk.Label) and hasattr(icon_widget, "image"):
                    icon_widget.configure(bg=bg_fila)
                    # No podemos re-crear el icono aquí fácilmente, el hover/leave se encargará

            # Contador badge (último Label con texto numérico)
            for w in reversed(children):
                if isinstance(w, tk.Label) and w.cget("text").isdigit():
                    w.configure(
                        bg=COLORES["accent"] if activo else COLORES["panel_3"],
                        fg="#ffffff" if activo else COLORES["soft"],
                    )
                    break

    def _actualizar_opciones(self) -> None:
        self.gestor.segmentos = max(1, int(getattr(self.gestor, "segmentos", 6)))

    def _seleccion(self) -> str | None:
        ids = self._selecciones_ids()
        return ids[0] if ids else None

    def _selecciones_ids(self) -> list[str]:
        seleccion = self.tree.selection()
        ids: list[str] = []
        for iid in seleccion:
            if iid.startswith("hist:"):
                continue
            for descarga_id, tree_id in self.ids_tree.items():
                if tree_id == iid and descarga_id in self.gestor.descargas:
                    ids.append(descarga_id)
                    break
        return ids

    def _reparar_descarga(self) -> None:
        ids = self._selecciones_ids()
        for d_id in ids:
            descarga = self.gestor.descargas.get(d_id)
            if descarga and descarga.error_integridad:
                self.gestor.reparar_descarga(d_id)
        self._refrescar_lista()

    def _pausar(self) -> None:
        for descarga_id in self._selecciones_ids():
            descarga = self.gestor.descargas.get(descarga_id)
            if descarga and descarga.estado not in ESTADOS_FINALES:
                self.gestor.pausar(descarga_id)

    def _reanudar(self) -> None:
        contextos = self._contextos_seleccionados()
        if not contextos:
            return
        self._iniciar_contextos(contextos)

    def _pausar_todo(self) -> None:
        ids = self._selecciones_ids()
        items = [(d_id, self.gestor.descargas[d_id]) for d_id in ids if d_id in self.gestor.descargas]
        if not items:
            items = list(self.gestor.descargas.items())
        for descarga_id, descarga in items:
            if descarga.estado not in ESTADOS_FINALES:
                self.gestor.pausar(descarga_id)

    def _reanudar_todo(self) -> None:
        contextos = self._contextos_seleccionados()
        if not contextos:
            contextos = [("live", d) for d in self.gestor.descargas.values()]
            ids_vivos = {d.id for d in self.gestor.descargas.values()}
            contextos.extend(
                ("hist", h)
                for h in self.gestor.historial
                if str(h.get("id")) not in ids_vivos and h.get("estado") == "Error"
            )
        self._iniciar_contextos(contextos)

    def _iniciar_contextos(self, contextos: list[tuple[str, object]]) -> None:
        reintentos = []
        for tipo, item in contextos:
            estado = self._item_estado(item)
            if estado == "Completada":
                continue
            if tipo == "live" and estado == "Pausada":
                self.gestor.reanudar(item.id)
            elif estado == "Error" and self._item_url(item):
                reintentos.append(item)
        if reintentos:
            threading.Thread(target=lambda: [self.gestor.reintentar(item) for item in reintentos], daemon=True).start()

    def _cancelar_todo(self) -> None:
        for descarga_id, descarga in list(self.gestor.descargas.items()):
            if descarga.estado not in ESTADOS_FINALES:
                self.gestor.cancelar(descarga_id)

    def _eliminar_seleccion(self) -> None:
        seleccion = list(self.tree.selection())
        if not seleccion:
            return
        hist_ids = {iid.removeprefix("hist:") for iid in seleccion if iid.startswith("hist:")}
        if hist_ids:
            self.gestor.historial = [h for h in self.gestor.historial if str(h.get("id")) not in hist_ids]
            self.gestor.historial_path.write_text(self._json_historial(), encoding="utf-8")
        for descarga_id in self._selecciones_ids():
            descarga = self.gestor.descargas.get(descarga_id)
            if descarga and descarga.estado not in ESTADOS_FINALES:
                self.gestor.cancelar(descarga_id)
            self.gestor.descargas.pop(descarga_id, None)
            self.ids_tree.pop(descarga_id, None)
        self.gestor.guardar_sesion()
        self._refrescar_lista()

    def _contexto_seleccionado(self) -> tuple[str, object] | None:
        item = self.tree.selection()
        if not item:
            return None
        iid = item[0]
        if iid.startswith("hist:"):
            hist_id = iid.removeprefix("hist:")
            for entrada in self.gestor.historial:
                if str(entrada.get("id")) == hist_id:
                    return ("hist", entrada)
            return None
        for descarga_id, tree_id in self.ids_tree.items():
            if tree_id == iid and descarga_id in self.gestor.descargas:
                return ("live", self.gestor.descargas[descarga_id])
        return None

    def _contextos_seleccionados(self) -> list[tuple[str, object]]:
        contextos: list[tuple[str, object]] = []
        for iid in self.tree.selection():
            if iid.startswith("hist:"):
                hist_id = iid.removeprefix("hist:")
                for entrada in self.gestor.historial:
                    if str(entrada.get("id")) == hist_id:
                        contextos.append(("hist", entrada))
                        break
                continue
            for descarga_id, tree_id in self.ids_tree.items():
                if tree_id == iid and descarga_id in self.gestor.descargas:
                    contextos.append(("live", self.gestor.descargas[descarga_id]))
                    break
        return contextos

    def _item_nombre(self, item) -> str:
        return item.nombre if hasattr(item, "nombre") else item.get("nombre", "")

    def _item_estado(self, item) -> str:
        return item.estado if hasattr(item, "estado") else item.get("estado", "")

    def _item_url(self, item) -> str:
        return item.url if hasattr(item, "url") else item.get("url", "")

    def _item_hash(self, item) -> str:
        return item.hash_sha256 if hasattr(item, "hash_sha256") else item.get("hash_sha256", "")

    def _item_path(self, item) -> Path:
        destino = item.destino if hasattr(item, "destino") else item.get("destino", "")
        return Path(destino) if destino else Path(self.gestor.carpeta_descargas) / self._item_nombre(item)

    def _abrir_archivo(self) -> None:
        contexto = self._contexto_seleccionado()
        if not contexto:
            return
        _tipo, item = contexto
        path = self._item_path(item).resolve()
        if not path.exists():
            url = self._item_url(item)
            if url:
                try:
                    import webbrowser

                    webbrowser.open(url)
                    return
                except Exception:
                    pass
            self._alerta("Archivo no encontrado", f"No existe:\n{path}")
            return
        try:
            import os

            os.startfile(path)
        except Exception as exc:
            self._alerta("No se pudo abrir", str(exc))

    def _abrir_carpeta_item(self) -> None:
        contexto = self._contexto_seleccionado()
        if not contexto:
            self._abrir_carpeta()
            return
        path = self._item_path(contexto[1]).resolve()
        carpeta = path.parent if path.suffix else path
        try:
            import subprocess

            if path.exists() and path.is_file():
                subprocess.Popen(["explorer", "/select,", str(path)])
            else:
                import os

                os.startfile(carpeta if carpeta.exists() else Path(self.gestor.carpeta_descargas).resolve())
        except Exception:
            self._info("Carpeta", str(carpeta))

    def _reiniciar_descarga(self) -> None:
        contextos = self._contextos_seleccionados()
        if not contextos:
            return
        items = [
            (tipo, item)
            for tipo, item in contextos
            if self._item_url(item) and self._item_estado(item) in {"Error", "Pausada", "En cola", "Descargando"}
        ]
        if not items:
            self._alerta("Sin descargas reiniciables", "Selecciona descargas incompletas o con error.")
            return
        for tipo, item in items:
            if tipo != "live":
                continue
            descarga = item
            if descarga and descarga.estado not in ESTADOS_FINALES:
                self.gestor.cancelar(descarga.id)
        total = len(items)
        self._info("Reintentar", f"{total} descarga{'s' if total != 1 else ''} se agregaron nuevamente a la cola.")
        threading.Thread(target=lambda: [self.gestor.reintentar(item) for _tipo, item in items], daemon=True).start()

    def _mover_a_cola_main(self) -> None:
        contextos = self._contextos_seleccionados()
        if not contextos:
            return
        historicos = [(tipo, item) for tipo, item in contextos if tipo == "hist"]
        pausados = [item for tipo, item in contextos if tipo == "live" and self._item_estado(item) == "Pausada"]
        for item in pausados:
            self.gestor.reanudar(item.id)
        if historicos:
            threading.Thread(target=lambda: [self.gestor.reintentar(item) for _tipo, item in historicos if self._item_url(item)], daemon=True).start()
        if not pausados and not historicos:
            self._info("Cola Main", "Los elementos seleccionados ya pertenecen a la cola Main.")

    def _mover_a_categoria(self, categoria: str) -> None:
        contextos = self._contextos_seleccionados()
        if not contextos:
            return
        activos = [item for tipo, item in contextos if tipo == "live" and self._item_estado(item) not in ESTADOS_FINALES]
        if activos:
            self._alerta("Descargas activas", "Pausa o termina las descargas seleccionadas antes de mover archivos.")
            return
        destino_dir = Path(self.gestor.carpeta_descargas) / categoria
        destino_dir.mkdir(parents=True, exist_ok=True)
        movidos = 0
        faltantes = 0
        for tipo, item in contextos:
            origen = self._item_path(item)
            if not origen.exists():
                faltantes += 1
                continue
            destino = destino_dir / origen.name
            contador = 1
            while destino.exists():
                destino = destino_dir / f"{origen.stem} ({contador}){origen.suffix}"
                contador += 1
            shutil.move(str(origen), str(destino))
            self._actualizar_destino_item(tipo, item, destino)
            movidos += 1
        self._guardar_historial()
        self._refrescar_lista()
        if faltantes:
            self._alerta("Archivos omitidos", f"Se movieron {movidos} archivo(s). {faltantes} no existian en disco.")

    def _copiar_al_portapapeles(self, texto: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(texto or "")
        self._info("Copiado", "Contenido copiado al portapapeles.")

    def _editar_item(self) -> None:
        contexto = self._contexto_seleccionado()
        if not contexto:
            return
        tipo, item = contexto
        if tipo == "live" and self._item_estado(item) not in ESTADOS_FINALES:
            self._alerta("Descarga activa", "Pausa o termina la descarga antes de editar el nombre.")
            return
        nombre_actual = self._item_nombre(item)
        nuevo = simpledialog.askstring("Editar", "Nuevo nombre del archivo:", initialvalue=nombre_actual, parent=self.root)
        if not nuevo:
            return
        nuevo = nuevo.strip()
        path = self._item_path(item)
        if path.exists():
            destino = path.with_name(nuevo)
            if destino.exists() and destino != path:
                self._alerta("Nombre en uso", "Ya existe un archivo con ese nombre.")
                return
            path.rename(destino)
            self._actualizar_destino_item(tipo, item, destino)
        self._actualizar_nombre_item(tipo, item, nuevo)
        self._guardar_historial()
        self._refrescar_lista()

    def _mostrar_suma_verificacion(self) -> None:
        contexto = self._contexto_seleccionado()
        if not contexto:
            return
        tipo, item = contexto
        hash_actual = self._item_hash(item)
        if hash_actual:
            self._info("Suma de verificación", f"SHA256:\n{hash_actual}")
            return
        path = self._item_path(item)
        if not path.exists():
            self._alerta("Archivo no encontrado", "No se puede calcular la suma porque el archivo no existe.")
            return

        def calcular() -> None:
            try:
                sha = calcular_hash(path)
                if hasattr(item, "hash_sha256"):
                    item.hash_sha256 = sha
                else:
                    item["hash_sha256"] = sha
                self._guardar_historial()
                self.root.after(0, lambda: self._info("Suma de verificación", f"SHA256:\n{sha}"))
                self.root.after(0, self._refrescar_lista)
            except Exception as exc:
                self.root.after(0, lambda: self._alerta("Error", str(exc)))

        self._info("Suma de verificación", "Calculando SHA256 en segundo plano.")
        threading.Thread(target=calcular, daemon=True).start()

    def _mostrar_propiedades(self) -> None:
        contexto = self._contexto_seleccionado()
        if not contexto:
            return
        tipo, item = contexto
        path = self._item_path(item)
        creado   = item.creado    if hasattr(item, "creado")    else item.get("creado")
        terminado = item.terminado if hasattr(item, "terminado") else item.get("terminado")
        total    = item.total     if hasattr(item, "total")     else item.get("total") or item.get("descargado") or 0
        existe   = path.exists()
        tam_real = path.stat().st_size if existe else 0
        nombre   = self._item_nombre(item)
        estado   = self._item_estado(item)
        url      = self._item_url(item)
        sha256   = self._item_hash(item) or "No calculado"

        win = tk.Toplevel(self.root)
        win.title("Propiedades")
        win.configure(bg=COLORES["panel"])
        win.resizable(False, False)
        win.grab_set()
        win.geometry("500x400")

        tk.Frame(win, bg=COLORES["accent_2"], height=3).pack(fill="x")
        hdr = tk.Frame(win, bg=COLORES["panel"], padx=24, pady=16)
        hdr.pack(fill="x")
        tk.Label(hdr, text="ℹ  Propiedades del archivo", bg=COLORES["panel"], fg=COLORES["text"],
                 font=(self._font_ui, 13, "bold")).pack(anchor="w")
        tk.Label(hdr, text=nombre, bg=COLORES["panel"], fg=COLORES["soft"],
                 font=(self._font_ui, 9)).pack(anchor="w")
        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")

        cuerpo = tk.Frame(win, bg=COLORES["panel"], padx=24, pady=16)
        cuerpo.pack(fill="both", expand=True)

        error_int = item.error_integridad if hasattr(item, "error_integridad") else item.get("error_integridad", "")
        integridad = "Válido ✓" if not error_int else f"⚠ Corrupto: {error_int}"
        if estado != "Completada": integridad = "Pendiente (esperando finalizar)"

        campos = [
            ("Estado",      estado),
            ("Integridad",  integridad),
            ("Tamaño",      self._bytes(tam_real or total)),
            ("En disco",    "Sí ✓" if existe else "No — archivo no encontrado"),
            ("Ruta",        str(path)),
            ("URL",         url or "—"),
            ("Añadido",     self._fecha(creado)),
            ("Finalizado",  self._fecha(terminado)),
            ("SHA-256",     sha256),
        ]

        for etiqueta, valor in campos:
            fila = tk.Frame(cuerpo, bg=COLORES["panel"])
            fila.pack(fill="x", pady=3)
            tk.Label(fila, text=f"{etiqueta}:", width=12, anchor="w",
                     bg=COLORES["panel"], fg=COLORES["soft"],
                     font=(self._font_ui, 9, "bold")).pack(side="left")
            lbl = tk.Label(fila, text=str(valor), anchor="w", justify="left",
                           bg=COLORES["panel"], fg=COLORES["text"],
                           font=("Segoe UI", 9), wraplength=330)
            lbl.pack(side="left", fill="x", expand=True)
            lbl.bind("<Double-Button-1>", lambda _e, v=str(valor): self._copiar_al_portapapeles(v))

        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")
        pie = tk.Frame(win, bg=COLORES["panel"], padx=20, pady=10)
        pie.pack(fill="x")
        tk.Label(pie, text="Doble clic en un valor para copiarlo", bg=COLORES["panel"],
                 fg=COLORES["soft"], font=(self._font_ui, 8)).pack(side="left")
        if url:
            tk.Button(pie, text="Abrir link", command=lambda: self._abrir_url(url),
                      bg=COLORES["panel_3"], fg=COLORES["text"], relief="flat",
                      font=(self._font_ui, 10, "bold"), padx=14, pady=8,
                      cursor="hand2").pack(side="right", padx=(0, 8))
        tk.Button(pie, text="Cerrar", command=win.destroy,
                  bg=COLORES["accent"], fg="white", relief="flat",
                  font=(self._font_ui, 10, "bold"), padx=22, pady=8,
                  cursor="hand2").pack(side="right")

        win.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width()  - win.winfo_width())  // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{x}+{y}")

    def _abrir_url(self, url: str) -> None:
        try:
            import webbrowser

            webbrowser.open(url)
        except Exception as exc:
            self._alerta("No se pudo abrir", str(exc))

    def _actualizar_destino_item(self, tipo: str, item, destino: Path) -> None:
        if tipo == "live":
            item.destino = str(destino)
            item.nombre = destino.name
        else:
            item["destino"] = str(destino)
            item["nombre"] = destino.name

    def _actualizar_nombre_item(self, tipo: str, item, nombre: str) -> None:
        if tipo == "live":
            item.nombre = nombre
        else:
            item["nombre"] = nombre

    def _guardar_historial(self) -> None:
        self.gestor.historial_path.write_text(self._json_historial(), encoding="utf-8")

    def _mostrar_colas(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Colas")
        win.configure(bg=COLORES["panel"])
        win.resizable(False, False)
        win.grab_set()
        win.geometry("440x320")

        tk.Frame(win, bg=COLORES["accent_2"], height=3).pack(fill="x")
        hdr = tk.Frame(win, bg=COLORES["panel"], padx=24, pady=16)
        hdr.pack(fill="x")
        tk.Label(hdr, text="⏱  Colas de descarga", bg=COLORES["panel"], fg=COLORES["text"],
                 font=(self._font_ui, 13, "bold")).pack(anchor="w")
        tk.Label(hdr, text="Resumen del estado actual de la cola de descargas", bg=COLORES["panel"],
                 fg=COLORES["soft"], font=(self._font_ui, 8)).pack(anchor="w")
        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")

        cuerpo = tk.Frame(win, bg=COLORES["panel"], padx=28, pady=18)
        cuerpo.pack(fill="both", expand=True)

        descargas = list(self.gestor.descargas.values())
        total     = len(descargas)
        activas   = sum(1 for d in descargas if d.estado == "Descargando")
        pausadas  = sum(1 for d in descargas if d.estado == "Pausada")
        en_cola   = sum(1 for d in descargas if d.estado == "En cola")
        completadas = sum(1 for d in descargas if d.estado == "Completada")
        errores   = sum(1 for d in descargas if d.estado == "Error")
        vel_total = sum(d.velocidad for d in descargas if d.estado == "Descargando")

        def stat(label, valor, color=None):
            f = tk.Frame(cuerpo, bg=COLORES["panel"])
            f.pack(fill="x", pady=5)
            tk.Label(f, text=label, bg=COLORES["panel"], fg=COLORES["soft"],
                     font=(self._font_ui, 9), width=30, anchor="w").pack(side="left")
            tk.Label(f, text=str(valor), bg=COLORES["panel"],
                     fg=color or COLORES["text"],
                     font=(self._font_ui, 9, "bold")).pack(side="left")

        tk.Label(cuerpo, text="Cola  •  Main", bg=COLORES["panel"], fg=COLORES["accent"],
                 font=(self._font_ui, 10, "bold")).pack(anchor="w", pady=(0, 10))
        stat("Total de descargas:", total)
        stat("Descargando ahora:", activas, COLORES["success"] if activas else None)
        stat("En cola:", en_cola, COLORES["accent_2"] if en_cola else None)
        stat("Pausadas:", pausadas, COLORES["warning"] if pausadas else None)
        stat("Completadas:", completadas, COLORES["success"])
        stat("Con error:", errores, COLORES["danger"] if errores else None)
        stat("Velocidad actual:", self._velocidad(vel_total), COLORES["accent_2"] if vel_total else None)
        stat("Simultáneas permitidas:", self.gestor.max_simultaneas)

        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")
        pie = tk.Frame(win, bg=COLORES["panel"], padx=20, pady=12)
        pie.pack(fill="x")
        tk.Button(pie, text="Cerrar", command=win.destroy,
                  bg=COLORES["accent"], fg="white", relief="flat",
                  font=(self._font_ui, 10, "bold"), padx=22, pady=8,
                  cursor="hand2").pack(side="right")

        win.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width()  - win.winfo_width())  // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{x}+{y}")

    def _mostrar_ajustes(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Ajustes")
        win.configure(bg=COLORES["panel"])
        win.resizable(False, False)
        win.grab_set()
        win.geometry("520x620")

        # Cabecera
        cab = tk.Frame(win, bg=COLORES["accent_2"], height=3)
        cab.pack(fill="x")
        hdr = tk.Frame(win, bg=COLORES["panel"], padx=24, pady=16)
        hdr.pack(fill="x")
        
        # Botón guardar rápido en cabecera
        def guardar_accion():
            guardar()

        tk.Button(hdr, text="GUARDAR", command=guardar_accion,
                  bg=COLORES["success"], fg="white", relief="flat",
                  font=(self._font_ui, 8, "bold"), padx=10, cursor="hand2").pack(side="right", pady=5)

        ico_set = self._crear_icono("settings", COLORES["accent_2"], 32)
        if ico_set:
            lbl_ico = tk.Label(hdr, image=ico_set, bg=COLORES["panel"])
            lbl_ico.image = ico_set
            lbl_ico.pack(side="left", padx=(0, 15))
            
        tk.Label(hdr, text="Ajustes", bg=COLORES["panel"], fg=COLORES["text"],
                 font=(self._font_ui, 13, "bold")).pack(anchor="w")
        tk.Label(hdr, text="Configura el gestor de descargas", bg=COLORES["panel"],
                 fg=COLORES["muted"], font=(self._font_ui, 9)).pack(anchor="w")
        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")

        cuerpo = tk.Frame(win, bg=COLORES["panel"], padx=28, pady=20)
        cuerpo.pack(fill="both", expand=True)

        def seccion(texto, icono=None):
            f = tk.Frame(cuerpo, bg=COLORES["panel"])
            f.pack(fill="x", pady=(14, 4))
            if icono:
                ico_img = self._crear_icono(icono, COLORES["accent"], 16)
                if ico_img:
                    lbl_ico = tk.Label(f, image=ico_img, bg=COLORES["panel"])
                    lbl_ico.image = ico_img
                    lbl_ico.pack(side="left", padx=(0, 8))
            tk.Label(f, text=texto, bg=COLORES["panel"], fg=COLORES["accent"],
                     font=("Segoe UI Variable", 9, "bold")).pack(side="left")
            tk.Frame(cuerpo, bg=COLORES["line"], height=1).pack(fill="x", pady=(0, 8))

        def fila_label_entry(etiqueta, valor_inicial, ancho=10):
            f = tk.Frame(cuerpo, bg=COLORES["panel"])
            f.pack(fill="x", pady=4)
            tk.Label(f, text=etiqueta, bg=COLORES["panel"], fg=COLORES["text"],
                     font=("Segoe UI", 9), width=32, anchor="w").pack(side="left")
            var = tk.StringVar(value=str(valor_inicial))
            ent = tk.Entry(f, textvariable=var, bg=COLORES["panel_2"], fg=COLORES["text"],
                           insertbackground=COLORES["text"], relief="flat", width=ancho,
                           font=("Segoe UI", 9),
                           highlightbackground=COLORES["line"], highlightthickness=1)
            ent.pack(side="left")
            return var

        def fila_carpeta(etiqueta, path_actual):
            f = tk.Frame(cuerpo, bg=COLORES["panel"])
            f.pack(fill="x", pady=4)
            tk.Label(f, text=etiqueta, bg=COLORES["panel"], fg=COLORES["text"],
                     font=("Segoe UI", 9), width=32, anchor="w").pack(side="left")
            var = tk.StringVar(value=str(path_actual))
            ent = tk.Entry(f, textvariable=var, bg=COLORES["panel_2"], fg=COLORES["text"],
                           insertbackground=COLORES["text"], relief="flat", width=22,
                           font=("Segoe UI", 9),
                           highlightbackground=COLORES["line"], highlightthickness=1)
            ent.pack(side="left")
            def elegir():
                d = filedialog.askdirectory(initialdir=var.get(), title="Carpeta de descargas")
                if d:
                    var.set(d)
            tk.Button(f, text="  …  ", command=elegir, bg=COLORES["panel_3"], fg=COLORES["text"],
                      relief="flat", font=("Segoe UI", 9), cursor="hand2").pack(side="left", padx=(4, 0))
            return var

        def fila_check(etiqueta, activo_fn):
            f = tk.Frame(cuerpo, bg=COLORES["panel"])
            f.pack(fill="x", pady=4)
            var = tk.BooleanVar(value=activo_fn())
            cb = tk.Checkbutton(f, text=etiqueta, variable=var, bg=COLORES["panel"],
                                fg=COLORES["text"], selectcolor=COLORES["panel_2"],
                                activebackground=COLORES["panel"], activeforeground=COLORES["text"],
                                font=("Segoe UI", 9), cursor="hand2")
            cb.pack(anchor="w")
            return var

        seccion("Descargas", "folder")
        v_carpeta = fila_carpeta("Carpeta de descargas:", self.gestor.carpeta_descargas)

        seccion("Red", "conexion")
        v_limite = fila_label_entry("Límite de velocidad (KB/s, 0 = sin límite):", self.gestor.limite_kbps)
        v_segmentos = fila_label_entry("Segmentos por descarga (1–16):", self.gestor.segmentos)
        v_simultaneas = fila_label_entry("Descargas simultáneas:", self.gestor.max_simultaneas)

        seccion("Inteligencia Artificial", "Logo")
        
        f_provider = tk.Frame(cuerpo, bg=COLORES["panel"])
        f_provider.pack(fill="x", pady=4)
        tk.Label(f_provider, text="Proveedor:", bg=COLORES["panel"], fg=COLORES["text"], font=("Segoe UI", 9, "bold")).pack(side="left")
        
        v_provider = tk.StringVar(value=self.gestor.ai_provider)
        tk.Radiobutton(f_provider, text="Claude", variable=v_provider, value="claude", 
                       bg=COLORES["panel"], fg=COLORES["text"], selectcolor=COLORES["panel_2"],
                       activebackground=COLORES["panel"], font=("Segoe UI", 9)).pack(side="left", padx=10)
        tk.Radiobutton(f_provider, text="Ollama (Free)", variable=v_provider, value="ollama", 
                       bg=COLORES["panel"], fg=COLORES["text"], selectcolor=COLORES["panel_2"],
                       activebackground=COLORES["panel"], font=("Segoe UI", 9)).pack(side="left", padx=10)
        tk.Radiobutton(f_provider, text="Groq (Online Free)", variable=v_provider, value="groq", 
                       bg=COLORES["panel"], fg=COLORES["text"], selectcolor=COLORES["panel_2"],
                       activebackground=COLORES["panel"], font=("Segoe UI", 9)).pack(side="left")

        v_claude = fila_label_entry("Anthropic API Key (Claude):", self.gestor.claude_api_key, ancho=30)
        v_groq = fila_label_entry("Groq API Key (Free):", self.gestor.groq_api_key, ancho=30)
        v_groq_model = fila_label_entry("Groq Model:", self.gestor.groq_model, ancho=15)
        v_ollama_url = fila_label_entry("Ollama URL:", self.gestor.ollama_url, ancho=30)
        v_ollama_model = fila_label_entry("Ollama Model:", self.gestor.ollama_model, ancho=15)

        seccion("Integraciones", "settings")
        v_portapapeles = fila_check("Captura automática del portapapeles", lambda: self.gestor.captura_portapapeles)
        v_servidor = fila_check("Servidor local para extensión de navegador", lambda: self.servidor.activo if hasattr(self.servidor, "activo") else False)

        seccion("Acortadores (Bypass)", "settings")
        tk.Label(cuerpo, text="Dominios a saltar (separados por comas):", bg=COLORES["panel"], 
                 fg=COLORES["muted"], font=("Segoe UI", 8)).pack(anchor="w", padx=2)
        v_acortadores = tk.StringVar(value=", ".join(self.gestor.acortadores_personalizados))
        ent_acor = tk.Entry(cuerpo, textvariable=v_acortadores, bg=COLORES["panel_2"], fg=COLORES["text"],
                           insertbackground=COLORES["text"], relief="flat", height=2,
                           font=("Segoe UI", 9), highlightbackground=COLORES["line"], highlightthickness=1)
        ent_acor.pack(fill="x", pady=4)

        seccion("Mantenimiento", "trash")
        
        def update_ytdlp():
            def run():
                ok, msg = self.gestor.actualizar_ytdlp()
                self.root.after(0, lambda: self._info("yt-dlp", msg) if ok else self._alerta("yt-dlp", msg))
            threading.Thread(target=run, daemon=True).start()
            self._info("Actualizando", "Se ha iniciado la actualización de yt-dlp en segundo plano...")

        def check_ffmpeg():
            ok, msg = self.gestor.verificar_ffmpeg()
            if ok: self._info("FFmpeg", msg)
            else: self._alerta("FFmpeg", msg)

        btn_f = tk.Frame(cuerpo, bg=COLORES["panel"])
        btn_f.pack(fill="x", pady=5)
        
        tk.Button(btn_f, text="Actualizar yt-dlp", command=update_ytdlp,
                  bg=COLORES["panel_3"], fg=COLORES["text"], relief="flat", padx=10).pack(side="left", padx=5)
        tk.Button(btn_f, text="Verificar FFmpeg", command=check_ffmpeg,
                  bg=COLORES["panel_3"], fg=COLORES["text"], relief="flat", padx=10).pack(side="left", padx=5)

        # Pie con botones
        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")
        pie = tk.Frame(win, bg=COLORES["panel"], padx=20, pady=12)
        pie.pack(fill="x")

        def guardar():
            try:
                carpeta = v_carpeta.get().strip()
                if carpeta:
                    self.gestor.carpeta_descargas = Path(carpeta)
                limite = int(v_limite.get() or 0)
                self.gestor.establecer_limite(max(0, limite))
                seg = max(1, min(16, int(v_segmentos.get() or 4)))
                self.gestor.segmentos = seg
                sim = max(1, min(32, int(v_simultaneas.get() or 3)))
                self.gestor.max_simultaneas = sim
                self.gestor.ai_provider = v_provider.get()
                self.gestor.claude_api_key = v_claude.get().strip()
                self.gestor.groq_api_key = v_groq.get().strip()
                self.gestor.groq_model = v_groq_model.get().strip()
                self.gestor.ollama_url = v_ollama_url.get().strip()
                self.gestor.ollama_model = v_ollama_model.get().strip()
                self.gestor.servidor_navegador = v_servidor.get()
                self.gestor.captura_portapapeles = v_portapapeles.get()
                
                # Procesar acortadores personalizados
                raw_acor = v_acortadores.get().split(",")
                self.gestor.acortadores_personalizados = [s.strip() for s in raw_acor if s.strip()]
                
                if v_portapapeles.get() and not self.captura.activo:
                    self.captura.iniciar()
                elif not v_portapapeles.get() and self.captura.activo:
                    self.captura.detener()
                if v_servidor.get() and not (hasattr(self.servidor, "activo") and self.servidor.activo):
                    self.servidor.iniciar()
                
                self.gestor._guardar_config()
                self.root.after(0, lambda: self._info("Ajustes", "Configuración guardada correctamente."))
            except ValueError:
                pass
            win.destroy()

        tk.Button(pie, text="Guardar", command=guardar,
                  bg=COLORES["accent"], fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=22, pady=6,
                  cursor="hand2").pack(side="right")
        tk.Button(pie, text="Cancelar", command=win.destroy,
                  bg=COLORES["panel_3"], fg=COLORES["text"], relief="flat",
                  font=("Segoe UI", 10), padx=16, pady=6,
                  cursor="hand2").pack(side="right", padx=(0, 8))

        win.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width()  - win.winfo_width())  // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{x}+{y}")

    def _abrir_carpeta(self) -> None:
        carpeta = Path(self.gestor.carpeta_descargas).resolve()
        try:
            import os
            os.startfile(carpeta)
        except Exception:
            pass

    def _abrir_manual(self, nombre_archivo: str) -> None:
        ruta = Path(nombre_archivo).resolve()
        if ruta.exists():
            import os
            try:
                os.startfile(str(ruta))
            except Exception as e:
                self._error("Error", f"No se pudo abrir el manual: {e}")
        else:
            self._error("Error", f"No se encontró el archivo del manual: {nombre_archivo}")
            self._info("Carpeta", str(carpeta))

    def _toggle_portapapeles(self) -> None:
        if self.captura.activo:
            self.captura.detener()
            self._info("Portapapeles", "Captura detenida.")
            return
        if self.captura.iniciar():
            self._info("Portapapeles", "Captura activa. Copia cualquier enlace http, https o ftp.")
        else:
            self._alerta("Portapapeles", "Instala pyperclip para activar esta funcion.")

    def _iniciar_servidor(self) -> None:
        if self.servidor.iniciar():
            self._info("Servidor local", "Servidor activo en el puerto 8765.\nLa extensión de navegador ya puede comunicarse.")
        else:
            self._alerta("Servidor local", "Instala Flask para activar la integracion con navegador.")

    def _tick(self) -> None:
        while not self.eventos.empty():
            self._actualizar_descarga(self.eventos.get())
        self._actualizar_estado()
        self.root.after(500, self._tick)
    def _actualizar_descarga(self, descarga) -> None:
        self._refrescar_lista()
        self._actualizar_barra_progreso()
        # Mostrar popup de error una sola vez por descarga
        if (hasattr(descarga, "estado") and descarga.estado == "Error"
                and descarga.id not in self._errores_mostrados):
            self._errores_mostrados.add(descarga.id)
            threading.Thread(
                target=self._popup_error_ia,
                args=(descarga.nombre, descarga.error, descarga.url),
                daemon=True,
            ).start()

    def _popup_error_ia(self, nombre: str, error: str, url: str) -> None:
        """Llama a la API de Claude, Groq u Ollama para obtener causa y solución del error."""
        # Delegar la resolución de los detalles de IA al gestor
        resolved_details = self.gestor._resolve_ai_error_details(nombre, error, url)
        causa = resolved_details["causa"]
        solucion = resolved_details["solucion"]

        msg = f"📁  {nombre}\n\n🔍  Causa:\n{causa}\n\n💡  Solución:\n{solucion}"
        self.root.after(0, lambda: self._mostrar_popup_error(nombre, msg))

    def _analizar_error_seleccionado(self) -> None:
        """Lanza el análisis de IA manualmente para el item seleccionado."""
        sel = self.tree.selection()
        if not sel: return
        iid = sel[0]
        # Resolver ID de descarga (podría ser de historial o live)
        descarga = self.gestor.descargas.get(iid)
        if not descarga:
            # Buscar en historial si es necesario
            for h in self.gestor.historial:
                if h.get("id") == iid:
                    descarga = type('obj', (object,), h) # Mock object
                    break
        
        if not descarga: return
        
        threading.Thread(
            target=self._popup_error_ia,
            args=(descarga.nombre, getattr(descarga, "error", "N/A"), descarga.url),
            daemon=True,
        ).start()

    def _mostrar_popup_error(self, nombre: str, msg: str) -> None:
        popup = tk.Toplevel(self.root)
        popup.title("Análisis de Error (IA)")
        popup.geometry("580x480")
        popup.configure(bg=COLORES["panel"])
        popup.resizable(False, False)
        popup.grab_set()

        # Cabecera
        cab = tk.Frame(popup, bg=COLORES["danger"], height=4)
        cab.pack(fill="x")

        # Icono + título
        top = tk.Frame(popup, bg=COLORES["panel"], padx=20, pady=14)
        top.pack(fill="x")
        tk.Label(top, text="✕", font=(self._font_ui, 22, "bold"),
                 bg=COLORES["danger"], fg="white",
                 width=2, height=1).pack(side="left", padx=(0, 12))
        tk.Label(top, text="Descarga con error", font=(self._font_ui, 13, "bold"),
                 bg=COLORES["panel"], fg=COLORES["text"], anchor="w").pack(side="left")

        # Separador
        tk.Frame(popup, bg=COLORES["line"], height=1).pack(fill="x")

        # Cuerpo del mensaje
        cuerpo = tk.Frame(popup, bg=COLORES["panel"], padx=22, pady=16)
        cuerpo.pack(fill="both")
        txt = tk.Text(cuerpo, wrap="word", width=52, height=10,
                      bg=COLORES["panel_2"], fg=COLORES["text"],
                      font=(self._font_ui, 10), relief="flat", bd=0,
                      padx=10, pady=10, cursor="arrow")
        txt.insert("1.0", msg)
        txt.configure(state="disabled")
        txt.pack(fill="both")

        # Botón cerrar
        tk.Frame(popup, bg=COLORES["line"], height=1).pack(fill="x")
        pie = tk.Frame(popup, bg=COLORES["panel"], padx=20, pady=12)
        pie.pack(fill="x")
        tk.Button(pie, text="Cerrar", command=popup.destroy,
                  bg=COLORES["accent"], fg="white",
                  font=(self._font_ui, 10, "bold"),
                  relief="flat", padx=20, pady=8,
                  cursor="hand2").pack(side="right")

        # Centrar sobre la ventana principal
        popup.update_idletasks()
        pw = self.root.winfo_x() + (self.root.winfo_width() - popup.winfo_width()) // 2
        ph = self.root.winfo_y() + (self.root.winfo_height() - popup.winfo_height()) // 2
        popup.geometry(f"+{pw}+{ph}")

    def _refrescar_lista(self) -> None:
        seleccion_claves = set()
        for iid in self.tree.selection():
            if iid.startswith("hist:"):
                seleccion_claves.add(("hist", iid.removeprefix("hist:")))
                continue
            for descarga_id, tree_id in self.ids_tree.items():
                if tree_id == iid:
                    seleccion_claves.add(("live", descarga_id))
                    break
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.ids_tree.clear()

        filas = []
        for descarga in self.gestor.descargas.values():
            filas.append(("live", descarga))
        ids_vivos = {d.id for d in self.gestor.descargas.values()}
        for item in self.gestor.historial:
            if item.get("id") not in ids_vivos:
                filas.append(("hist", item))
        filas.sort(key=lambda fila: self._sort_key(fila[0], fila[1]), reverse=self.sort_reverse)

        for tipo, item in filas:
            if not self._pasa_filtro(item):
                continue
            valores = self._valores_fila(tipo, item)
            tags = self._tags_fila(item)
            if tipo == "live":
                iid = f"live:{item.id}"
                img = self._imagen_archivo(self._item_nombre(item))
                kw = dict(iid=iid, text="", values=valores, tags=tags)
                if img is not None:
                    kw["image"] = img
                self.tree.insert("", "end", **kw)
                self.ids_tree[item.id] = iid
            else:
                iid = f"hist:{item.get('id', id(item))}"
                img = self._imagen_archivo(self._item_nombre(item))
                kw = dict(iid=iid, text="", values=valores, tags=tags)
                if img is not None:
                    kw["image"] = img
                self.tree.insert("", "end", **kw)

        restaurar = []
        for tipo, clave in seleccion_claves:
            if tipo == "live":
                iid = self.ids_tree.get(clave)
                if iid and self.tree.exists(iid):
                    restaurar.append(iid)
            else:
                iid = f"hist:{clave}"
                if self.tree.exists(iid):
                    restaurar.append(iid)
        if restaurar:
            self.tree.selection_set(restaurar)
        self._actualizar_seleccion_visual()

    def _sort_key(self, tipo: str, item):
        nombre = item.nombre if tipo == "live" else item.get("nombre", "")
        estado = item.estado if tipo == "live" else item.get("estado", "")
        total = item.total if tipo == "live" else item.get("total") or item.get("descargado") or 0
        velocidad = item.velocidad if tipo == "live" else 0
        creado = item.creado if tipo == "live" else item.get("creado") or item.get("terminado") or 0
        descargado = item.descargado if tipo == "live" else item.get("descargado") or 0
        restante = 0
        if tipo == "live" and item.velocidad > 0 and item.total > 0:
            restante = max(item.total - item.descargado, 0) / item.velocidad

        if self.sort_column == "nombre":
            return str(nombre).lower()
        if self.sort_column == "tamano":
            return float(total or 0)
        if self.sort_column == "estado":
            return str(estado).lower()
        if self.sort_column == "velocidad":
            return float(velocidad or 0)
        if self.sort_column == "tiempo":
            return float(restante or 0)
        if self.sort_column == "anadido":
            return float(creado or 0)
        if self.sort_column in ("tipo", "progreso"):
            if self.sort_column == "tipo":
                return self._categoria(str(nombre))
            return float(item.progreso if tipo == "live" else 0)
        return str(nombre).lower()

    def _valores_fila(self, tipo: str, item) -> tuple:
        if tipo == "live":
            nombre = item.nombre
            estado = item.estado
            total = item.total or item.descargado
            velocidad = self._velocidad(item.velocidad) if item.estado not in ESTADOS_FINALES else ""
            tiempo = self._tiempo_restante(item)
            creado = item.creado
            pct = item.progreso
        else:
            nombre = item.get("nombre", "")
            estado = item.get("estado", "")
            total = item.get("total") or item.get("descargado") or 0
            velocidad = ""
            tiempo = ""
            creado = item.get("creado") or item.get("terminado") or time.time()
            desc = item.get("descargado", 0) or 0
            tot = item.get("total", 0) or 0
            pct = (desc / tot * 100) if tot > 0 else (100 if estado == "Completada" else 0)

        return (
            "☐",
            nombre,
            self._categoria(nombre),
            self._bytes(total),
            self._barra_progreso(pct, estado),
            self._estado_visual(item),
            velocidad,
            tiempo,
            self._hace_tiempo(creado),
        )

    def _barra_progreso(self, pct: float, estado: str) -> str:
        """Genera una barra de progreso en texto para la columna del treeview."""
        if estado == "En Vivo":
            return "[ EN VIVO... ] \u25cf"
        pct = max(0.0, min(100.0, float(pct or 0)))
        bloques = 12
        llenos = int(pct / 100 * bloques)
        barra = "\u2588" * llenos + "\u2591" * (bloques - llenos)
        if estado == "Completada":
            return f"[{barra}] 100%"
        if estado == "Error":
            return f"[{'\u2715' * bloques}]  ERR"
        if estado == "Cancelada":
            return f"[{'\u2500' * bloques}]  ---"
        if pct == 0 and estado in ("En cola", ""):
            return f"[{'\u2591' * bloques}]   0%"
        return f"[{barra}] {pct:4.1f}%"

    def _tags_fila(self, item) -> tuple[str, ...]:
        estado = item.estado if hasattr(item, "estado") else item.get("estado", "")
        if estado == "Completada":
            if hasattr(item, "error_integridad") and item.error_integridad:
                return ("corrupto",)
            if isinstance(item, dict) and item.get("error_integridad"):
                return ("corrupto",)
            return ("completada",)
        if estado == "Error":
            return ("error",)
        if estado == "En Vivo":
            return ("envivo",)
        if estado == "Pausada":
            return ("pausada",)
        if estado == "En cola":
            return ("encola",)
        return ("normal",)

    def _pasa_filtro(self, item) -> bool:
        nombre = item.nombre if hasattr(item, "nombre") else item.get("nombre", "")
        estado = item.estado if hasattr(item, "estado") else item.get("estado", "")
        texto_busqueda = self.buscar_var.get().strip().lower()
        if texto_busqueda and texto_busqueda != "buscar en la lista" and texto_busqueda not in nombre.lower() and texto_busqueda not in estado.lower():
            return False

        filtro = self.filtro_actual
        if filtro == "Todo":
            return True
        if filtro in {"Colas", "Main"}:
            return estado != "Completada"
        if filtro == "Completado":
            return estado == "Completada"
        if filtro == "Sin completar":
            return estado != "Completada"
        if filtro == "Con error":
            return estado == "Error"
        return self._categoria(nombre) == filtro

    def _categoria(self, nombre: str) -> str:
        ext = Path(nombre).suffix.lower()
        if ext in {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".cbz", ".cbr"}:
            return "Compressed"
        if ext in {".exe", ".msi", ".dmg", ".apk", ".deb", ".rpm", ".bat", ".cmd"}:
            return "Programs"
        if ext in {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".m3u8", ".mpd"}:
            return "Videos"
        if ext in {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"}:
            return "Music"
        if ext in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}:
            return "Pictures"
        if ext in {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv", ".json", ".xml"}:
            return "Documents"
        return "Documents"

    def _icono_archivo(self, nombre: str) -> str:
        categoria = self._categoria(nombre)
        return {
            "Compressed": "▥",
            "Programs": "▦",
            "Videos": "▣",
            "Music": "♪",
            "Pictures": "▧",
            "Documents": "▤",
        }.get(categoria, "▤")

    def _imagen_archivo(self, nombre: str):
        categoria = self._categoria(nombre)
        icono, color = {
            "Compressed": ("archive", COLORES["warning"]),
            "Programs": ("app", COLORES["accent"]),
            "Videos": ("video", COLORES["danger"]),
            "Music": ("music", COLORES["success"]),
            "Pictures": ("image", COLORES["accent_2"]),
            "Documents": ("document", COLORES["muted"]),
        }.get(categoria, ("document", COLORES["muted"]))
        return self._crear_icono(icono, color, 22)

    def _estado_visual(self, item) -> str:
        if isinstance(item, dict):
            estado = item.get("estado", "")
            error_int = item.get("error_integridad", "")
        else:
            estado = item.estado
            error_int = item.error_integridad

        if estado == "Completada":
            if error_int:
                return "● Corrupto!"
            return "● Completado"
        if estado == "Descargando":
            return "● Descargando"
        if estado == "En Vivo":
            return "● En Vivo"
        if estado == "Pausada":
            return "● Pausado"
        if estado == "Error":
            return "● Error"
        if estado == "Cancelada":
            return "● Cancelado"
        return f"● {estado}"

    def _actualizar_barra_progreso(self) -> None:
        ids = self._selecciones_ids()
        if not ids:
            self.progress["value"] = 0
            return
        descargas = [self.gestor.descargas[d] for d in ids if d in self.gestor.descargas]
        if not descargas:
            self.progress["value"] = 0
            return
        self.progress["value"] = sum(d.progreso for d in descargas) / len(descargas)

    def _actualizar_estado(self) -> None:
        activas = [d for d in self.gestor.descargas.values() if d.estado not in ESTADOS_FINALES]
        descargando = [d for d in activas if d.estado == "Descargando"]
        total_vel = sum(d.velocidad for d in descargando)
        visibles = len(self.tree.get_children())
        self.estado_var.set(f"{visibles} elementos")
        self.velocidad_var.set(self._velocidad(total_vel))
        if hasattr(self, "activas_var"):
            na = len(descargando)
            self.activas_var.set(f"{na} activa{'s' if na != 1 else ''}")
        if hasattr(self, "cola_label"):
            hijos = self.cola_label.winfo_children()
            if hijos:
                hijos[-1].configure(text=str(len(activas)))
        if hasattr(self, "error_label"):
            n_err = sum(1 for d in self.gestor.descargas.values() if d.estado == "Error")
            hijos_err = self.error_label.winfo_children()
            if hijos_err:
                # El contador es el último Label hijo
                cnt = [w for w in hijos_err if isinstance(w, tk.Label) and w.cget("text") not in ("›", "")]
                if cnt:
                    cnt[-1].configure(
                        text=str(n_err),
                        fg=COLORES["danger"] if n_err > 0 else COLORES["soft"],
                        bg=COLORES["panel_2"],
                    )

    def _tiempo_restante(self, descarga) -> str:
        if descarga.estado in ESTADOS_FINALES:
            return ""
        if descarga.velocidad <= 0 or descarga.total <= 0:
            return "Calculando"
        restante = max(descarga.total - descarga.descargado, 0) / descarga.velocidad
        if restante < 60:
            return f"{int(restante)} s"
        if restante < 3600:
            return f"{int(restante // 60)} min"
        return f"{int(restante // 3600)} h"

    def _hace_tiempo(self, ts: float) -> str:
        delta = max(0, time.time() - float(ts or time.time()))
        if delta < 60:
            return "Ahora"
        if delta < 3600:
            return f"Hace {int(delta // 60)} minutos"
        if delta < 86400:
            return f"Hace {int(delta // 3600)} horas"
        dias = int(delta // 86400)
        return f"Hace {dias} dias"

    def _fecha(self, ts: float | None) -> str:
        if not ts:
            return "No disponible"
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))

    def _json_historial(self) -> str:
        import json

        return json.dumps(self.gestor.historial, indent=2, ensure_ascii=False)

    def _dialogo_acerca_de(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Acerca de")
        win.configure(bg=COLORES["panel"])
        win.resizable(False, False)
        win.grab_set()
        win.geometry("360x240")

        tk.Frame(win, bg=COLORES["accent"], height=4).pack(fill="x")
        cuerpo = tk.Frame(win, bg=COLORES["panel"], padx=32, pady=28)
        cuerpo.pack(fill="both", expand=True)

        logo_img = self._crear_icono("logo", COLORES["accent"], 44)
        if logo_img:
            lbl = tk.Label(cuerpo, image=logo_img, bg=COLORES["panel"])
            lbl.image = logo_img
            lbl.pack()

        tk.Label(cuerpo, text="GnzDownload Manager", bg=COLORES["panel"], fg=COLORES["text"],
                 font=("Segoe UI Variable", 13, "bold")).pack(pady=(10, 2))
        tk.Label(cuerpo, text="Versión 1.0  •  Desarrollado con Python + Tkinter",
                 bg=COLORES["panel"], fg=COLORES["muted"], font=("Segoe UI", 9)).pack()
        tk.Label(cuerpo, text="gnzBeat / B-22 Bullenitos", bg=COLORES["panel"],
                 fg=COLORES["soft"], font=("Segoe UI", 8)).pack(pady=(4, 0))

        tk.Frame(win, bg=COLORES["line"], height=1).pack(fill="x")
        pie = tk.Frame(win, bg=COLORES["panel"], padx=20, pady=10)
        pie.pack(fill="x")
        tk.Button(pie, text="Cerrar", command=win.destroy,
                  bg=COLORES["accent"], fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=22, pady=6,
                  cursor="hand2").pack(side="right")

        win.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width()  - win.winfo_width())  // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{x}+{y}")

    def _cerrar_aplicacion(self) -> None:
        """Al cerrar la ventana: minimiza a system tray si pystray está disponible,
        si no guarda sesión y sale directamente."""
        if _TRAY_OK:
            self._minimizar_a_tray()
        else:
            self._salir_de_verdad()

    def _auto_iniciar_servidor(self) -> None:
        """Inicia servicios habilitados en la configuración al arrancar."""
        try:
            # Leer config
            import json
            cfg = {}
            if self.gestor.config_path.exists():
                cfg = json.loads(self.gestor.config_path.read_text(encoding="utf-8"))

            # El servidor se inicia por defecto a menos que se apague explícitamente
            if cfg.get("servidor_navegador", True):
                if self.servidor.disponible and not self.servidor.activo:
                    self.servidor.iniciar()
            
            # La captura de portapapeles se inicia solo si estaba activa
            if cfg.get("captura_portapapeles", False):
                if self.captura.disponible and not self.captura.activo:
                    self.captura.iniciar()
        except Exception:
            pass

    def _salir_de_verdad(self) -> None:
        try:
            self.gestor.guardar_sesion()
        except Exception:
            pass
        if self._tray_icon:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()

    def _minimizar_a_tray(self) -> None:
        """Oculta la ventana y crea el ícono de system tray."""
        self.root.withdraw()
        self._en_tray = True
        if self._tray_icon:
            return  # ya existe

        def _make_tray_icon():
            # Intentar cargar Logo.png primero
            icons_dir = Path(__file__).resolve().parent / "icons"
            logo_path = icons_dir / "Logo.png"
            if logo_path.exists():
                try:
                    return _PIL_Image.open(logo_path).resize((32, 32), _PIL_Image.Resampling.LANCZOS)
                except: pass

            # Fallback si no hay logo
            img = _PIL_Image.new("RGBA", (32, 32), (0, 0, 0, 0))
            from PIL import ImageDraw as _ID
            d = _ID.Draw(img)
            d.ellipse([1, 1, 30, 30], fill=(139, 92, 246, 255))
            d.line([(16, 7), (16, 20)], fill=(255,255,255,255), width=3)
            d.line([(10, 15), (16, 21), (22, 15)], fill=(255,255,255,255), width=3)
            d.line([(10, 25), (22, 25)], fill=(255,255,255,255), width=3)
            return img

        def _restaurar(icon=None, item=None):
            self.root.after(0, self._restaurar_desde_tray)

        def _pausar_tray(icon=None, item=None):
            self.root.after(0, self._pausar_todo)

        def _reanudar_tray(icon=None, item=None):
            self.root.after(0, self._reanudar_todo)

        def _salir_tray(icon=None, item=None):
            self.root.after(0, self._salir_de_verdad)

        menu = _pystray.Menu(
            _pystray.MenuItem("Abrir GnzDownload Manager", _restaurar, default=True),
            _pystray.Menu.SEPARATOR,
            _pystray.MenuItem("⏸  Pausar todo",   _pausar_tray),
            _pystray.MenuItem("▷  Reanudar todo", _reanudar_tray),
            _pystray.Menu.SEPARATOR,
            _pystray.MenuItem("✕  Salir",          _salir_tray),
        )
        self._tray_icon = _pystray.Icon(
            "gnzdownload",
            icon=_make_tray_icon(),
            title="GnzDownload Manager",
            menu=menu,
        )
        import threading as _th
        _th.Thread(target=self._tray_icon.run, daemon=True).start()

    def _restaurar_desde_tray(self) -> None:
        """Restaura la ventana principal desde el system tray."""
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._en_tray = False

    def _crear_icono(self, nombre: str, color: str, size: int = 22, ctk_image: bool = False):
        if not Image or not ImageDraw:
            return None
        clave = (nombre, color, size, "ctk" if ctk_image else "tk")
        if clave in self.iconos:
            return self.iconos[clave]

        # Mapeo de nombres internos a los nuevos iconos SVG/PNG
        mapeo = {
            "all": "archivo", "archive": "zip", "app": "apk", "video": "mp4_video",
            "music": "mp3_audio", "image": "jpg_imagen", "document": "pdf",
            "check": "estado_completado", "clock": "archivo_progreso", "stop": "estado_error",
            "queue": "cola", "folder": "carpeta", "download": "descargar",
            "search": "buscar", "play": "reanudar", "pause": "pausar",
            "queue-play": "iniciar_cola", "queue-pause": "detener_cola",
            "trash": "eliminar", "settings": "configuracion", "logo": "Logo",
            "history": "historial", "add": "anadir_url",
            "copiar": "copiar", "conexion": "conexion",
            "propiedades": "propiedades", "detener": "detener"
        }
        nombre_real = mapeo.get(nombre, nombre)
        icons_dir = Path(__file__).resolve().parent / "icons"
        
        # --- 1. Intento con SVG (tksvg o cairosvg) ---
        svg_path = icons_dir / f"{nombre_real}.svg"
        if svg_path.exists():
            try:
                # Leer SVG y reemplazar currentColor por el color solicitado
                with open(svg_path, "r", encoding="utf-8") as f:
                    svg_text = f.read()
                import re
                base_w = 64
                m = re.search(r'width="(\d+)"', svg_text)
                if m: base_w = int(m.group(1))
                # Reemplazar currentColor por el color real
                color_replaced = False
                if "currentColor" in svg_text and color:
                    svg_text = svg_text.replace("currentColor", color)
                    color_replaced = True
                
                # Si necesitamos CTkImage (para HiDPI), usar cairosvg -> PIL -> CTkImage
                if ctk_image and ctk:
                    try:
                        import cairosvg
                        import io
                        png_bytes = cairosvg.svg2png(
                            bytestring=svg_text.encode("utf-8"),
                            output_width=size,
                            output_height=size,
                        )
                        pil_img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
                        resultado = ctk.CTkImage(
                            light_image=pil_img,
                            dark_image=pil_img,
                            size=(size, size),
                        )
                        self.iconos[clave] = resultado
                        return resultado
                    except Exception:
                        pass  # Fallback a tksvg
                
                # Fallback: tksvg (funciona siempre, avisa en HiDPI)
                import tksvg
                scale_factor = size / base_w
                if color_replaced:
                    import tempfile
                    tmp = tempfile.NamedTemporaryFile(suffix=".svg", delete=False, mode="w", encoding="utf-8")
                    tmp.write(svg_text)
                    tmp_path = tmp.name
                    tmp.close()
                    img = tksvg.SvgImage(file=tmp_path, scale=scale_factor)
                    os.unlink(tmp_path)
                else:
                    img = tksvg.SvgImage(file=str(svg_path), scale=scale_factor)
                self.iconos[clave] = img
                return img
            except ImportError:
                pass
            except Exception:
                pass 

        # --- 2. Intento con PNG ---
        png_path = icons_dir / f"{nombre_real}.png"
        if png_path.exists():
            try:
                img = Image.open(png_path).convert("RGBA")
                # Redimensionar directamente sin recolorear para mantener el diseño original
                img = img.resize((size, size), Image.Resampling.LANCZOS)
                
                if ctk_image and ctk:
                    resultado = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
                else:
                    from PIL import ImageTk as _ITk
                    resultado = _ITk.PhotoImage(img)
                self.iconos[clave] = resultado
                return resultado
            except Exception: pass

        # --- 3. Fallback: Dibujado vectorial con PIL ---
        scale = 3
        img = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        s = scale
        w = max(2 * s, size // 10 * s)
        c = color

        def line(points, width=w):
            d.line([(x * s, y * s) for x, y in points], fill=c, width=width, joint="curve")

        def rect(x1, y1, x2, y2, width=w):
            d.rounded_rectangle((x1 * s, y1 * s, x2 * s, y2 * s), radius=3 * s, outline=c, width=width)

        if nombre == "logo":
            d.ellipse((2 * s, 2 * s, 20 * s, 20 * s), outline=COLORES["accent_2"], width=2 * s)
            d.arc((2 * s, 2 * s, 20 * s, 20 * s), start=215, end=55, fill=COLORES["accent"], width=3 * s)
        elif nombre == "download":
            line([(12, 4), (12, 14), (8, 10)]); line([(12, 14), (16, 10)]); rect(4, 17, 20, 20)
        elif nombre == "pause":
            line([(8, 6), (8, 18)], width=w*2); line([(16, 6), (16, 18)], width=w*2)
        elif nombre == "play":
            d.polygon([(7*s, 5*s), (18*s, 12*s), (7*s, 19*s)], fill=c)
        elif nombre == "folder":
            d.rounded_rectangle((3 * s, 7 * s, 19 * s, 18 * s), radius=3 * s, outline=c, width=w)
            d.rounded_rectangle((4 * s, 5 * s, 11 * s, 9 * s), radius=2 * s, outline=c, width=w)
        elif nombre == "all":
            rect(4, 4, 10, 10); rect(12, 4, 18, 10); rect(4, 12, 10, 18); rect(12, 12, 18, 18)
        else:
            d.text((4 * s, 4 * s), "?", fill=c)

        img_final = img.resize((size, size), Image.Resampling.LANCZOS)
        if ctk_image and ctk:
            resultado = ctk.CTkImage(light_image=img_final, dark_image=img_final, size=(size, size))
        else:
            from PIL import ImageTk as _ITk
            resultado = _ITk.PhotoImage(img_final)
        
        self.iconos[clave] = resultado
        return resultado

    def _bytes(self, valor: int | float) -> str:
        valor = float(valor or 0)
        for unidad in ["B", "KiB", "MiB", "GiB", "TiB"]:
            if valor < 1024:
                return f"{valor:.1f} {unidad}"
            valor /= 1024
        return f"{valor:.1f} PiB"

    def _velocidad(self, bps: float) -> str:
        return f"{self._bytes(bps)}/s"
