PY := .venv/bin/python

.PHONY: run test simular

# Un solo comando: crea el entorno si hace falta y abre el front.
run: .venv/.instalado
	$(PY) -m streamlit run app/streamlit_app.py

test: .venv/.instalado
	$(PY) -m pytest

# Recalcula el año simulado de cada política (unos minutos) y guarda el resultado.
simular: .venv/.instalado
	$(PY) -m madre_coraje.simulacion

.venv/.instalado: pyproject.toml
	test -x $(PY) || python3 -m venv .venv
	$(PY) -m pip install --quiet -e ".[dev]"
	touch $@
