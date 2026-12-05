"""Pruebas del modelo de llenado del escenario 2 y de su validación."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from scipy.optimize import approx_fprime

from madre_coraje import llenado
from madre_coraje.datos import cargar
from madre_coraje.validacion import (
    CORTE,
    MODELO,
    REFERENCIA,
    curva_de_riesgo,
    error_frente_a_sensores,
    validar,
)

ULTIMO_DIA = pd.Timestamp("2026-11-20")


@pytest.fixture(scope="module")
def datos():
    return cargar()


@pytest.fixture(scope="module")
def modelo(datos):
    return llenado.ajustar(datos, ULTIMO_DIA)


@pytest.fixture(scope="module")
def validacion(datos):
    return validar(datos)


def test_gradiente_analitico(datos):
    pr, *_ = llenado._preparar(datos, ULTIMO_DIA)
    theta = llenado._inicial(pr) + 0.1 * np.random.default_rng(0).standard_normal(pr.n_param)
    _, analitico = llenado._objetivo(theta, pr, 0.4)
    numerico = approx_fprime(theta, lambda t: llenado._objetivo(t, pr, 0.4)[0], 1e-6)
    assert np.max(np.abs(analitico - numerico) / (np.abs(numerico) + 1e-3)) < 1e-3


def test_el_ajuste_no_usa_los_sensores(datos, modelo):
    sin_lecturas = replace(datos, sensores=datos.sensores.iloc[0:0])
    otro = llenado.ajustar(sin_lecturas, ULTIMO_DIA)
    np.testing.assert_array_equal(otro.contenedores["alpha"], modelo.contenedores["alpha"])


def test_distribucion_predictiva():
    m, s, tope = np.log(100.0), 0.3, 220.0
    muestra = np.random.default_rng(1).lognormal(m, s, 400_000)
    assert llenado.media(m, s) == pytest.approx(muestra.mean(), rel=0.01)
    assert llenado.desviacion(m, s) == pytest.approx(muestra.std(), rel=0.02)
    assert llenado.p_supera(m, s, 150.0) == pytest.approx((muestra >= 150).mean(), abs=0.005)
    assert llenado.media_recortada(m, s, 120.0) == pytest.approx(np.minimum(muestra, 120).mean(), rel=0.01)
    # Con un tope lejano, recortar no cambia nada.
    assert llenado.media_recortada(m, s, tope * 100) == pytest.approx(llenado.media(m, s))


def test_un_contenedor_que_siempre_se_desborda(datos, modelo):
    # TEX-028 se encontró desbordado en todas sus visitas: el peso anotado es la capacidad.
    c = modelo.contenedores.loc["TEX-028"]
    assert c["visitas_exactas"] == 0
    # No hay nada que lo acote por arriba: su incertidumbre es la del prior.
    assert c["var_alpha"] == pytest.approx(modelo.tau**2)
    # A los 14 días el modelo da por hecho el desborde; el ritmo medio ingenuo se queda en la capacidad.
    d = modelo.acumulado(["TEX-028"], ULTIMO_DIA, ULTIMO_DIA + pd.Timedelta(days=14)).iloc[0]
    assert llenado.p_supera(d["m"], d["s"], c["capacidad_kg"]) > 0.6
    assert llenado.media(d["m"], d["s"]) > 1.2 * c["capacidad_kg"]


def test_un_contenedor_sin_historia_parte_de_su_grupo(datos):
    en_el_corte = llenado.ajustar(datos, CORTE)
    nuevo = en_el_corte.contenedores.loc["TEX-060"]  # se instaló en octubre de 2026
    assert nuevo["visitas"] == 0
    assert nuevo["var_alpha"] == pytest.approx(en_el_corte.tau**2)
    grupo = en_el_corte.contenedores[en_el_corte.contenedores["grupo"] == nuevo["grupo"]]
    assert grupo["alpha"].min() < nuevo["alpha"] < grupo["alpha"].max()


def test_el_modelo_descubre_lo_que_mueve_el_llenado(modelo):
    r = modelo.resumen()
    textil, aceite = r["por_tipo"].loc["TEX"], r["por_tipo"].loc["ACE"]
    assert textil.idxmin() == "ago" and aceite.idxmin() == "ago"
    assert {"abr", "oct"} <= set(textil.nlargest(3).index)  # cambios de armario
    assert {"ene", "may"} <= set(aceite.nlargest(3).index)  # Navidad y Feria
    colegio = r["estacionalidad"].loc[("TEX", "colegio")]
    assert colegio["ago"] < 0.5 * textil["ago"]  # vacaciones escolares
    assert (r["generales"]["crecimiento_anual_pct"] > 0).all()


def test_la_validacion_mejora_a_la_referencia(validacion):
    visitas, resumen, _ = validacion
    assert visitas["fecha"].min() > CORTE
    m, ref = resumen.loc[(MODELO, "TOTAL")], resumen.loc[(REFERENCIA, "TOTAL")]
    assert m["error_medio_kg"] < 0.8 * ref["error_medio_kg"]
    assert abs(m["sesgo_kg"]) < abs(ref["sesgo_kg"])
    assert m["no_anticipados"] < ref["no_anticipados"]
    # Bien calibrado: los desbordes que espera se parecen a los que hubo.
    assert m["desbordes_esperados"] == pytest.approx(m["desbordes_reales"], rel=0.15)


def test_curva_de_riesgo(validacion):
    curva = curva_de_riesgo(validacion[0])
    # Aceptar más riesgo nunca anticipa más desbordes ni da más falsas alarmas.
    assert curva["anticipados"].is_monotonic_decreasing
    assert curva["falsas_alarmas"].is_monotonic_decreasing
    assert (curva["anticipados"] + curva["no_anticipados"]).nunique() == 1


def test_error_frente_a_sensores(datos):
    e = error_frente_a_sensores(datos)
    assert len(e) == 87  # 90 contenedores menos las 3 lecturas que no llegaron
    medio = e.groupby("tipo")["error_kg"].apply(lambda x: x.abs().mean())
    assert medio["TEX"] < 25 and medio["ACE"] < 8
