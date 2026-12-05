PY := .venv/bin/python

.PHONY: run servir test simular

# Un solo comando: crea el entorno si hace falta, calcula el día y abre el front.
run: .venv/.instalado
	$(PY) -m madre_coraje.exportar --abrir

# Sirve el front en la red local, para abrir la hoja del conductor desde un móvil.
servir: .venv/.instalado
	$(PY) -m madre_coraje.exportar
	$(PY) -m http.server 8000 --directory web

test: .venv/.instalado
	$(PY) -m pytest

# Recalcula el año simulado de cada política (unos minutos) y guarda el resultado.
simular: .venv/.instalado
	$(PY) -m madre_coraje.simulacion

.venv/.instalado: pyproject.toml
	test -x $(PY) || python3 -m venv .venv
	$(PY) -m pip install --quiet -e ".[dev]"
	touch $@
