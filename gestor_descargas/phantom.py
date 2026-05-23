import os
import time
import subprocess
import sys


def _ensure_playwright():
    """Verifica que Playwright + Chromium estén instalados. Si no, los instala automáticamente.
    Returns True si están disponibles."""
    # Paso 1: Asegurar que el paquete Python playwright esté instalado
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        print("[Phantom] Playwright no instalado. Instalando automáticamente...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "playwright"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            print("[Phantom] ✅ Playwright instalado correctamente.")
        except subprocess.CalledProcessError:
            print("[Phantom] ❌ Error: No se pudo instalar Playwright automáticamente.")
            print("[Phantom]    Intenta manualmente: pip install playwright")
            return False

    # Paso 2: Fast path — verificar que ambos binarios (chromium + headless shell) existan en disco
    try:
        with sync_playwright() as p:
            chrom_path = p.chromium.executable_path
            if os.path.exists(chrom_path):
                # Derivar ruta del headless shell desde el directorio de chromium
                parent = os.path.dirname(os.path.dirname(chrom_path))
                version_suffix = os.path.basename(os.path.dirname(chrom_path)).split("-")[-1]
                headless_dir = f"chromium_headless_shell-{version_suffix}"
                if os.name == "nt":
                    headless_path = os.path.join(parent, headless_dir, "chrome-headless-shell-win64", "chrome-headless-shell.exe")
                else:
                    headless_path = os.path.join(parent, headless_dir, "chrome-headless-shell-linux", "chrome-headless-shell")
                if os.path.exists(headless_path):
                    return True
    except Exception:
        pass

    # Chromium o headless shell faltantes → instalarlos (idempotente)
    print("[Phantom] Chromium no instalado completamente. Instalando automáticamente...")
    try:
        subprocess.check_call(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        print("[Phantom] ✅ Chromium instalado correctamente.")
        return True
    except subprocess.CalledProcessError:
        print("[Phantom] ❌ Error: No se pudo instalar Chromium automáticamente.")
        print("[Phantom]    Intenta manualmente: playwright install chromium")
        return False


def download_scribd_pdf(url, output_path):
    """
    Usa Playwright (navegador fantasma) para extraer un documento de Scribd
    simulando el scroll y guardando la página web renderizada como PDF.

    Si Playwright o Chromium no están instalados, se instalan automáticamente.
    """
    if not _ensure_playwright():
        return False

    from playwright.sync_api import sync_playwright

    print(f"[Phantom] Iniciando navegador fantasma para: {url}")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        # OBLIGATORIO: Scribd usa protecciones anti-impresión en su CSS (@media print) que ocultan
        # el documento para que salga en blanco. Al emular "screen", puenteamos esta protección.
        page.emulate_media(media="screen")

        try:
            print(f"[Phantom] Navegando a: {url}")
            page.set_extra_http_headers({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"})

            page.goto(url, wait_until="networkidle", timeout=90000)

            # 1. Eliminar banners iniciales
            page.evaluate("""
                const garbage = ['.osano-cm-window', '.cookie-banner', '.ReactModalPortal', '#onetrust-consent-sdk'];
                garbage.forEach(s => document.querySelectorAll(s).forEach(el => el.remove()));
            """)

            # Esperar a que aparezcan las páginas
            try:
                page.wait_for_selector(".outer_page", timeout=20000)
            except:
                pass

            print("[Phantom] Iniciando scroll de carga profunda (Aislamiento Nuclear Pro v2.1)...")

            # Scroll profundo obligatorio
            for i in range(120):
                page.evaluate("""
                    window.scrollBy(0, 1000);
                    document.querySelectorAll('.not_visible').forEach(el => {
                        el.classList.remove('not_visible');
                        el.style.display = 'block';
                        el.style.visibility = 'visible';
                        el.style.opacity = '1';
                    });
                    // Forzar carga de imágenes en cada paso
                    document.querySelectorAll('img').forEach(img => {
                        if (img.dataset.src && (!img.src || img.src.includes('data:image'))) {
                            img.src = img.dataset.src;
                        }
                    });
                """)
                page.wait_for_timeout(500)
                if i % 30 == 0:
                    print(f"[Phantom] Procesando buffer... {i}/120")

            print("[Phantom] Estabilizando DOM...")

            # Transformación DOM Final
            page.evaluate("""
                const pages = document.querySelectorAll('.outer_page, .document_page');
                if (pages.length > 0) {
                    const cleanContainer = document.createElement('div');
                    cleanContainer.id = 'phantom-clean-container';
                    cleanContainer.style.cssText = 'background: white !important; width: 100% !important; position: relative !important;';

                    pages.forEach(p => {
                        // Limpiar basura interna
                        p.querySelectorAll('.promo_container, .ad_container, .between_page_ads').forEach(ad => ad.remove());

                        // Estilo para PDF
                        p.style.display = 'block';
                        p.style.visibility = 'visible';
                        p.style.opacity = '1';
                        p.style.position = 'relative';
                        p.style.margin = '0 auto 20px auto';
                        p.style.pageBreakAfter = 'always';

                        cleanContainer.appendChild(p); // Mover preserva estado
                    });

                    // Ocultar resto del body
                    Array.from(document.body.children).forEach(c => {
                        if (c !== cleanContainer) c.style.display = 'none';
                    });

                    document.body.appendChild(cleanContainer);
                    document.body.style.background = 'white';
                    document.documentElement.style.height = 'auto';
                }
            """)

            # Tiempo para que el navegador procese los elementos movidos
            page.wait_for_timeout(10000)

            count = page.evaluate("document.querySelectorAll('.outer_page, .document_page').length")
            print(f"[Phantom] Generando PDF con {count} páginas...")

            page.pdf(
                path=output_path,
                print_background=True,
                width="8.5in",
                height="11in",
                scale=1.0,
                display_header_footer=False,
                margin={"top": "0cm", "right": "0cm", "bottom": "0cm", "left": "0cm"}
            )
            print(f"[Phantom] PDF finalizado: {output_path}")
            return True

        except Exception as e:
            print(f"[Phantom] Error: {e}")
            return False
        finally:
            browser.close()
