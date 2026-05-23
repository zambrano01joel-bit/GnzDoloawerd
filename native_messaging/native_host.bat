@echo off
:: Wrapper para que el navegador pueda ejecutar el host Python
:: El navegador solo puede ejecutar archivos .bat/.exe, no .py directamente
python "%~dp0native_host.py" %*
