PY := .venv/bin/python

.PHONY: run test

# Un solo comando: crea el entorno si hace falta y abre el front.
run: .venv/.instalado
	$(PY) -m streamlit run app/streamlit_app.py

test: .venv/.instalado
	$(PY) -m pytest

.venv/.instalado: pyproject.toml
	test -x $(PY) || python3 -m venv .venv
	$(PY) -m pip install --quiet -e ".[dev]"
	touch $@
