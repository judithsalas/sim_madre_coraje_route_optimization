"""Pruebas del gemelo digital, de la simulación de políticas y del valor del sensor."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from madre_coraje import simulacion as sim
from madre_coraje.config import PARAMS
from madre_coraje.datos import cargar
from madre_coraje.estimacion import _p_desborde

DIAS = 42  # seis semanas: bastan para ver cada política sin alargar las pruebas
OPERACION = ["visitas", "viajes", "km", "desbordes", "kg_perdidos"]


@pytest.fixture(scope="module")
def datos():
    return cargar()


@pytest.fixture(scope="module")
def mundo(datos):
    return sim.construir_mundo(datos)


@pytest.fixture(scope="module")
def corridas(datos, mundo):
    politicas = (sim.FIJAS, sim.SIN_SENSORES, sim.CON_SENSORES)
    return {p: sim.simular(datos, mundo, p, dias=DIAS) for p in politicas}


def test_el_gemelo_reproduce_el_historico(datos, mundo):
    comparacion = sim.reproducir_historico(datos, mundo)
    for tipo in ("TEX", "ACE"):
        fila = comparacion.loc[(2025, tipo)]
        assert abs(fila["pct_desbordado_gemelo"] - fila["pct_desbordado_real"]) < 4
        assert abs(fila["pct_casi_vacio_gemelo"] - fila["pct_casi_vacio_real"]) < 3
        assert fila["kg_por_visita_gemelo"] == pytest.approx(fila["kg_por_visita_real"], rel=0.05)


def test_el_gemelo_corrige_al_historico_donde_solo_hay_una_cota(mundo):
    # TEX-028 se desborda siempre: el histórico no acota su ritmo y manda el sensor.
    # TEX-059 tiene visitas con peso de sobra: las dos fuentes coinciden.
    historico = np.exp(mundo.modelo.contenedores["alpha"])
    assert abs(mundo.ritmo_base["TEX-028"] / historico["TEX-028"] - 1) > 0.15
    assert mundo.ritmo_base["TEX-059"] == pytest.approx(historico["TEX-059"], rel=0.10)


def test_misma_semilla_mismo_resultado(datos, mundo, corridas):
    otra = sim.simular(datos, mundo, sim.CON_SENSORES, dias=DIAS)
    pd.testing.assert_frame_equal(otra.resumen, corridas[sim.CON_SENSORES].resumen)
    distinta = sim.simular(datos, mundo, sim.CON_SENSORES, dias=DIAS, semilla=1)
    assert distinta.resumen.at["TOTAL", "kg_recogidos"] != otra.resumen.at["TOTAL", "kg_recogidos"]


def test_las_rutas_fijas_siguen_el_calendario(corridas):
    visitas = corridas[sim.FIJAS].visitas
    veces = visitas.groupby("id").size()
    textil = veces.index.str.startswith("TEX")
    assert (veces[textil] == 3).all()  # cada 14 días
    assert veces[~textil].isin([1, 2]).all()  # cada 28 días
    assert set(visitas.loc[visitas["tipo"] == "TEX", "fecha"].dt.day_of_week) <= {0, 2, 4}
    assert set(visitas.loc[visitas["tipo"] == "ACE", "fecha"].dt.day_of_week) == {2}


def test_el_calendario_dinamico_desborda_y_pierde_menos(corridas):
    fijas = corridas[sim.FIJAS].resumen.loc["TOTAL"]
    for politica in (sim.SIN_SENSORES, sim.CON_SENSORES):
        dinamica = corridas[politica].resumen.loc["TOTAL"]
        assert dinamica["desbordes"] < 0.6 * fijas["desbordes"]
        assert dinamica["kg_perdidos"] < 0.4 * fijas["kg_perdidos"]
    visitas = corridas[sim.SIN_SENSORES].visitas
    assert set(visitas.loc[visitas["tipo"] == "ACE", "fecha"].dt.day_of_week) == {0}  # la furgoneta sale los lunes


def test_con_sensores_se_visita_menos_que_sin_ellos(corridas):
    # La información se nota en las visitas: con la misma tolerancia al riesgo hacen falta menos.
    con, sin = (corridas[p].resumen.loc["TOTAL"] for p in (sim.CON_SENSORES, sim.SIN_SENSORES))
    assert con["visitas"] < sin["visitas"]
    assert con["sensores"] == 90 and sin["sensores"] == 0
    assert con["coste_sensores"] == pytest.approx(90 * PARAMS.coste_anual_sensor * DIAS / 365)
    assert con["coste_total"] == pytest.approx(con[["coste_ruta", "coste_desbordes", "coste_sensores"]].sum())


def test_el_hibrido_coincide_con_los_extremos(datos, mundo, corridas):
    todos = sim.simular(datos, mundo, sim.HIBRIDO, sensorizados=datos.contenedores.index, dias=DIAS)
    ninguno = sim.simular(datos, mundo, sim.HIBRIDO, dias=DIAS)
    pd.testing.assert_frame_equal(todos.resumen[OPERACION], corridas[sim.CON_SENSORES].resumen[OPERACION])
    pd.testing.assert_frame_equal(ninguno.resumen[OPERACION], corridas[sim.SIN_SENSORES].resumen[OPERACION])

    algunos = sim.simular(datos, mundo, sim.HIBRIDO, sensorizados=["TEX-028", "ACE-017"], dias=DIAS)
    assert algunos.resumen.at["TOTAL", "sensores"] == 2
    assert algunos.por_contenedor.index[algunos.por_contenedor["con_sensor"]].tolist() == ["TEX-028", "ACE-017"]


def test_la_carga_real_parte_el_viaje_si_no_cabe():
    kg = {"a": 300.0, "b": 300.0, "c": 300.0}
    assert sim._con_carga_real([["a", "b", "c"]], kg, 700.0) == [["a", "b"], ["c"]]
    assert sim._con_carga_real([["a", "b"], ["c"]], kg, 1000.0) == [["a", "b"], ["c"]]


def test_experimento_valor_del_sensor_y_guardado(datos, tmp_path):
    exp = sim.ejecutar_experimento(datos, semillas=(0,), dias=28)
    assert set(exp.resumen.index.get_level_values("politica")) == set(sim.POLITICAS)

    # El valor del sensor por contenedor suma lo que ahorra cada residuo en visitas y desbordes.
    t = exp.por_contenedor
    for codigo, residuo in PARAMS.residuos.items():
        de_tipo = t[t["tipo"] == codigo]
        esperado = (de_tipo["visitas_sin"] - de_tipo["visitas_con"]).sum() * exp.coste_visita[codigo] + (
            de_tipo["desbordes_sin"] - de_tipo["desbordes_con"]
        ).sum() * residuo.coste_desborde
        assert de_tipo["valor_sensor"].sum() == pytest.approx(esperado)
    assert exp.sensorizados == t.index[t["valor_sensor"] > PARAMS.coste_anual_sensor * 28 / 365].tolist()

    # La curva parte de cero, sube mientras el sensor ahorra más de lo que cuesta y luego baja.
    curva = sim.curva_de_sensores(exp, PARAMS.coste_anual_sensor)
    assert len(curva) == 91 and curva.at[0, "beneficio_neto"] == 0
    assert curva.at[90, "ahorro"] == pytest.approx(t["valor_sensor"].sum())
    gratis = sim.curva_de_sensores(exp, 0.0)
    assert gratis["beneficio_neto"].idxmax() == int((t["valor_sensor"] > 0).sum())

    # Guardar y cargar devuelve lo mismo; con otros parámetros, los resultados no valen.
    ruta = tmp_path / "simulacion.json"
    sim.guardar(exp, ruta)
    otra = sim.cargar_guardado(ruta=ruta)
    pd.testing.assert_frame_equal(otra.resumen, exp.resumen, check_exact=False, atol=1e-6, check_dtype=False)
    assert otra.sensorizados == exp.sensorizados and otra.dias == 28
    assert sim.cargar_guardado(replace(PARAMS, riesgo_max=0.2), ruta) is None
    assert sim.cargar_guardado(ruta=tmp_path / "no_existe.json") is None


def test_probabilidad_de_desborde_con_sensor():
    # Lectura con error normal y depósito lognormal: la cuadratura debe dar lo mismo que simularlo.
    cap, lectura, sigma, esperado, cv = 220.0, 170.0, 8.8, 30.0, 0.6
    rng = np.random.default_rng(0)
    s2 = np.log1p(cv**2)
    real = lectura - rng.normal(0, sigma, 400_000)
    deposito = rng.lognormal(np.log(esperado) - s2 / 2, np.sqrt(s2), 400_000)
    p = _p_desborde(*(np.array([x]) for x in (cap, lectura, sigma, esperado, cv)))[0]
    assert p == pytest.approx(((real + deposito) >= cap).mean(), abs=0.005)
    # Casos límite: ya lleno, o vacío y sin nada previsto.
    lleno = _p_desborde(*(np.array([x]) for x in (cap, 260.0, sigma, esperado, cv)))[0]
    vacio = _p_desborde(*(np.array([x]) for x in (cap, 10.0, sigma, 0.0, 0.0)))[0]
    assert lleno > 0.99 and vacio < 1e-6
