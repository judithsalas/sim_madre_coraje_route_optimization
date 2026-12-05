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
