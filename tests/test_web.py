"""Pruebas de lo que Python entrega al front en HTML."""

import json
import re

import pytest

from madre_coraje import exportar
from madre_coraje.config import ESCENARIOS, FECHA_PLAN, PARAMS
from madre_coraje.datos import cargar
from madre_coraje.planificador import planificar_dia
from madre_coraje.rutas import hora


@pytest.fixture(scope="module")
def datos():
    return cargar()


@pytest.fixture(scope="module")
def contenido(datos):
    return exportar.construir(datos)


def test_tiene_todo_lo_que_pinta_el_front(contenido):
    assert set(contenido) == {
        "fecha", "fecha_larga", "escenarios", "parametros", "base", "planes", "modelo", "sensores", "diagnostico",
    }  # fmt: skip
    assert contenido["fecha_larga"] == "lunes 23 de noviembre de 2026"
    assert set(contenido["planes"]) == set(ESCENARIOS)
    for por_tipo in contenido["planes"].values():
        assert set(por_tipo) == set(PARAMS.residuos)
    assert set(contenido["modelo"]["por_tipo"]) == set(PARAMS.residuos)
    assert contenido["sensores"] is not None, "falta la simulación anual: lanza `make simular`"
    assert len(contenido["sensores"]["contenedores"]) == 90


def test_es_json_valido_sin_nan(contenido, tmp_path):
    ruta = tmp_path / "datos.js"
    exportar.escribir(contenido, ruta)
    texto = ruta.read_text(encoding="utf-8")
    cuerpo = re.search(r"window\.DATOS = (.*);\n$", texto, re.S).group(1)
    assert json.loads(cuerpo) == contenido  # allow_nan=False ya habría fallado con un NaN


@pytest.mark.parametrize("escenario", list(ESCENARIOS))
@pytest.mark.parametrize("tipo", list(PARAMS.residuos))
def test_el_plan_exportado_es_el_del_motor(datos, contenido, escenario, tipo):
    plan = planificar_dia(datos, escenario, tipo)
    exportado = contenido["planes"][escenario][tipo]

    assert exportado["indicadores"]["contenedores"] == plan.indicadores["contenedores"]
    assert exportado["indicadores"]["coste_ruta"] == pytest.approx(plan.indicadores["coste_ruta"])
    assert exportado["indicadores"]["fin"] == hora(plan.indicadores["fin_min"])
    assert [[p["id"] for p in v["paradas"]] for v in exportado["viajes"]] == [v.ids for v in plan.viajes]

    por_id = {c["id"]: c for c in exportado["contenedores"]}
    assert set(por_id) == set(plan.estado.index)
    en_ruta = {p["id"] for v in exportado["viajes"] for p in v["paradas"]}
    assert en_ruta == {cid for cid, c in por_id.items() if c["accion"] == "recoger"}
    # Para el parte de recogida, cada contenedor lleva los días desde su última visita.
    ultima = datos.historico[datos.historico["id"] == plan.viajes[0].ids[0]]["fecha"].max()
    assert por_id[plan.viajes[0].ids[0]]["dias_desde_ultima"] == (FECHA_PLAN - ultima).days


def test_la_pagina_carga_sus_piezas():
    indice = (exportar.WEB / "index.html").read_text(encoding="utf-8")
    for pieza in ("estilos.css", "datos.js", "app.js"):
        assert pieza in indice
        assert (exportar.WEB / pieza).exists(), f"falta web/{pieza}"
    # datos.js debe corresponder al motor actual: si no, hay que regenerarlo con `make run`.
    guardado = (exportar.WEB / "datos.js").read_text(encoding="utf-8")
    assert '"fecha":"2026-11-23"' in guardado


def test_el_front_se_sirve_por_http():
    # El callejero del mapa solo se entrega a páginas servidas por http, no a un fichero abierto con doble clic.
    import threading
    from urllib.request import urlopen

    servidor = exportar.crear_servidor(puerto=0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        raiz = f"http://127.0.0.1:{servidor.server_port}"
        with urlopen(f"{raiz}/", timeout=5) as r:
            assert r.status == 200 and "app.js" in r.read().decode("utf-8")
        with urlopen(f"{raiz}/datos.js", timeout=5) as r:
            assert r.status == 200 and b"window.DATOS = " in r.read()
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_los_resultados_se_guardan_como_csv(datos, tmp_path):
    escritos = exportar.escribir_resultados(datos, carpeta=tmp_path)
    nombres = {f.name for f in escritos}
    assert {
        "diagnostico_rutas_fijas_2025.csv", "indicadores_20261123.csv", "validacion_modelo_llenado.csv",
        "modelo_frente_a_sensores_20261123.csv", "simulacion_anual_por_politica.csv",
        "valor_del_sensor_por_contenedor.csv",
    } <= nombres  # fmt: skip
    assert sum(n.startswith("hoja_ruta_20261123_") for n in nombres) == 4

    import pandas as pd

    indicadores = pd.read_csv(tmp_path / "indicadores_20261123.csv")
    assert len(indicadores) == 4 and (indicadores["distancia_al_optimo_pct"] == 0).all()
    hoja = pd.read_csv(tmp_path / "hoja_ruta_20261123_TEX_sensores.csv")
    assert {"orden", "contenedor", "barrio", "hora_llegada", "kg_esperados"} <= set(hoja.columns)
