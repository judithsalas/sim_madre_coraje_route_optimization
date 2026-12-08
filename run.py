"""Ejecuta el proyecto con un solo comando, en cualquier sistema:

    python run.py

La primera vez crea el entorno virtual `.venv` e instala las dependencias. Después
calcula el plan del día, guarda los resultados en `resultados/` y abre el front
en el navegador, servido en este ordenador (se cierra con Ctrl+C). Solo necesita
Python 3.11 o superior.

    python run.py --sin-abrir    # lo mismo, sin abrir el navegador
"""

import subprocess
import sys
import venv
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
ENTORNO = RAIZ / ".venv"
PYTHON = ENTORNO / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
MARCA = ENTORNO / ".instalado"  # la misma que usa el Makefile


def main() -> None:
    if sys.version_info < (3, 11):
        sys.exit("Hace falta Python 3.11 o superior.")
    if not PYTHON.exists():
        print("Creando el entorno virtual (solo la primera vez)...")
        venv.create(ENTORNO, with_pip=True)
    if not MARCA.exists() or MARCA.stat().st_mtime < (RAIZ / "pyproject.toml").stat().st_mtime:
        print("Instalando dependencias...")
        subprocess.check_call([str(PYTHON), "-m", "pip", "install", "--quiet", "-e", ".[dev]"], cwd=RAIZ)
        MARCA.touch()
    orden = [str(PYTHON), "-m", "madre_coraje.exportar"]
    if "--sin-abrir" not in sys.argv:
        orden.append("--abrir")
    try:
        sys.exit(subprocess.call(orden, cwd=RAIZ))
    except KeyboardInterrupt:  # Ctrl+C cierra el servidor del front: no es un error
        sys.exit(0)


if __name__ == "__main__":
    main()
