"""Pruebas del esqueleto: datos, restricciones de las rutas y reglas del enunciado."""

from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from madre_coraje.config import BASE, HISTORICO, PARAMS, SENSORES
from madre_coraje.datos import cargar
from madre_coraje.diagnostico import diagnostico
from madre_coraje.estimacion import dias_hasta_siguiente_ruta, estimar
from madre_coraje.planificador import APLAZADO, POR_RIESGO, RECOGER, planificar_dia
from madre_coraje.rutas import evaluar, ruta_voraz, violaciones
from madre_coraje.seleccion import clasificar

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"


@pytest.fixture(scope="module")
def datos():
    return cargar()


def test_datos_del_caso(datos):
    assert datos.contenedores["tipo"].value_counts().to_dict() == {"TEX": 60, "ACE": 30}
    assert datos.contenedores["restringida"].sum() == 11
    assert datos.distancias.shape == (91, 91)


def test_siguiente_ruta():
    lunes, viernes = pd.Timestamp("2026-11-23"), pd.Timestamp("2026-11-27")
    textil, aceite = PARAMS.residuos["TEX"].dias_ruta, PARAMS.residuos["ACE"].dias_ruta
    assert dias_hasta_siguiente_ruta(lunes, textil) == 2  # miércoles 25
    assert dias_hasta_siguiente_ruta(viernes, textil) == 3  # lunes 30
    assert dias_hasta_siguiente_ruta(lunes, aceite) == 7  # lunes 30


@pytest.mark.parametrize("escenario", [SENSORES, HISTORICO])
@pytest.mark.parametrize("tipo", ["TEX", "ACE"])
def test_plan_valido(datos, escenario, tipo):
    plan = planificar_dia(datos, escenario, tipo)
    restringida = plan.estado["restringida"].to_dict()

    assert violaciones(plan.viajes, restringida, plan.residuo) == []

    en_ruta = [i for v in plan.viajes for i in v.ids]
    assert sorted(en_ruta) == sorted(plan.estado.index[plan.estado["accion"] == RECOGER])
    # Nivel de servicio: todo lo que supera el riesgo máximo va en la ruta o figura como aplazado.
    obligatorios, opcionales = clasificar(plan.estado, plan.residuo)
    assert set(obligatorios) <= set(en_ruta) | set(plan.aplazados)
    # Lo demás que se recoge es un opcional que compensa.
    assert set(en_ruta) - set(obligatorios) <= set(opcionales)
    # La ruta es la óptima, o está demostrado que queda muy cerca.
    assert plan.solucion.gap_pct < 5

    hoja = plan.hoja_de_ruta()
    assert hoja.loc[hoja["accion"] == RECOGER, "orden"].tolist() == list(range(1, len(en_ruta) + 1))


def test_escenario_2_no_usa_los_sensores(datos):
    sin_lecturas = replace(datos, sensores=datos.sensores.iloc[0:0])
    pd.testing.assert_frame_equal(estimar(datos, HISTORICO), estimar(sin_lecturas, HISTORICO))


def test_lectura_que_falta_se_estima(datos):
    estado = estimar(datos, SENSORES)
    # El 23-nov no llegó la lectura de estos tres contenedores.
    estimados = estado.index[estado["fuente"] != "sensor"]
    assert sorted(estimados) == ["ACE-012", "ACE-013", "TEX-022"]
    assert estado.loc[estimados, "kg_hoy"].gt(0).all()


def test_si_no_cabe_todo_se_aplazan_los_menos_urgentes(datos):
    # Con un camión diminuto no cabe casi nada: lo aplazado no puede ser más urgente que lo servido.
    textil = replace(PARAMS.residuos["TEX"], capacidad_vehiculo_kg=230.0, min_descarga=200.0)
    params = replace(PARAMS, residuos={**PARAMS.residuos, "TEX": textil})
    plan = planificar_dia(datos, SENSORES, "TEX", params=params)

    assert plan.aplazados
    assert violaciones(plan.viajes, plan.estado["restringida"].to_dict(), textil, params) == []
    obligatorio = plan.estado["motivo"] == POR_RIESGO
    servido = plan.estado.loc[obligatorio & (plan.estado["accion"] == RECOGER), "p_desborde"].min()
    aplazado = plan.estado.loc[plan.estado["accion"] == APLAZADO, "p_desborde"].max()
    assert servido >= aplazado


def test_ruta_voraz_respeta_carga_y_ventana():
    residuo = replace(PARAMS.residuos["TEX"], capacidad_vehiculo_kg=300.0)
    puntos = [BASE, "a", "b", "c"]
    km = {p: {q: 0.0 if p == q else 5.0 for q in puntos} for p in puntos}  # 12 min entre puntos
    kg = {"a": 200.0, "b": 200.0, "c": 200.0}
    restringida = {"a": False, "b": False, "c": True}

    secuencias, fuera = ruta_voraz(kg, kg, restringida, km, residuo)
    # 300 kg de carga: un contenedor por viaje. El restringido va primero.
    assert secuencias == [["c"], ["a"], ["b"]] or secuencias == [["c"], ["b"], ["a"]]
    assert fuera == []
    assert violaciones(evaluar(secuencias, kg, km, residuo), restringida, residuo) == []

    # Si la ventana del centro cierra antes de poder llegar, el restringido se queda fuera.
    temprano = replace(PARAMS, fin_ventana_centro_min=PARAMS.inicio_jornada_min + 10)
    secuencias, fuera = ruta_voraz(kg, kg, restringida, km, residuo, temprano)
    assert fuera == ["c"]

    # Un plan que lo sirve tarde se detecta como inválido.
    tarde = evaluar([["a"], ["c"]], kg, km, residuo, temprano)
    assert violaciones(tarde, restringida, residuo, temprano)


def test_diagnostico_2025(datos):
    diag = diagnostico(datos, 2025)
    assert diag.at["TEX", "visitas"] == 1395
    assert diag.at["ACE", "visitas"] == 383
    assert (diag["km"] > 0).all() and (diag["coste_ruta_por_kg"] > 0).all()


def test_el_front_arranca_en_todas_las_combinaciones():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    for escenario in (SENSORES, HISTORICO):
        for tipo in ("TEX", "ACE"):
            app.radio[0].set_value(escenario)
            app.radio[1].set_value(tipo)
            app.run()
            assert not app.exception, (escenario, tipo)
