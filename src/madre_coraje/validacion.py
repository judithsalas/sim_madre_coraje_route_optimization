"""Validación del modelo de llenado (pregunta 3) y contraste con los sensores (pregunta 4).

Validación temporal: se ajusta con las visitas hasta el corte y se predicen las
posteriores sin volver a ajustar. De cada visita futura solo se usa lo que se
sabría en la operación: qué contenedor es y cuándo se vació por última vez.

Se compara siempre con una referencia ingenua (ritmo medio × días), que es lo que
haría alguien sin modelo: sirve para saber cuánto aporta el modelo.
"""

from __future__ import annotations

from statistics import NormalDist

import numpy as np
import pandas as pd

from .config import FECHA_PLAN, HISTORICO, PARAMS, SENSORES, Parametros
from .datos import DESBORDADO, Datos
from .estimacion import estimar
from .llenado import ModeloLlenado, ajustar, media_recortada, p_supera

CORTE = pd.Timestamp("2026-08-31")
MODELO, REFERENCIA = "modelo", "referencia"


def validar(
    datos: Datos, corte: pd.Timestamp = CORTE, params: Parametros = PARAMS
) -> tuple[pd.DataFrame, pd.DataFrame, ModeloLlenado]:
    """(visitas, resumen, modelo ajustado hasta el corte).

    `visitas`: una fila por recogida posterior al corte, con lo real y lo predicho
    por cada método (kg_<método>, p_<método>).
    `resumen`: una fila por (método, tipo) y otra con el total de cada método.
    """
    modelo = ajustar(datos, corte)
    v = datos.historico[datos.historico["fecha"] > corte].copy()
    v["desde"] = v["fecha"] - pd.to_timedelta(v["dias_desde_ultima"], unit="D")
    v["capacidad_kg"] = v["id"].map(datos.contenedores["capacidad_kg"])
    v["desbordado"] = v["estado_observado"] == DESBORDADO

    pred = modelo.acumulado(v["id"].to_numpy(), v["desde"].to_numpy(), v["fecha"].to_numpy())
    cap = v["capacidad_kg"].to_numpy()
    v[f"kg_{MODELO}"] = media_recortada(pred["m"].to_numpy(), pred["s"].to_numpy(), cap)
    v[f"p_{MODELO}"] = p_supera(pred["m"].to_numpy(), pred["s"].to_numpy(), cap)

    kg_ref, p_ref = _referencia_ingenua(datos, corte, v)
    v[f"kg_{REFERENCIA}"] = kg_ref
    v[f"p_{REFERENCIA}"] = p_ref

    filas = []
    for metodo in (MODELO, REFERENCIA):
        for tipo, g in [*v.groupby("tipo"), ("TOTAL", v)]:
            filas.append({"metodo": metodo, "tipo": tipo, **_metricas(g, metodo, params.riesgo_max)})
    resumen = pd.DataFrame(filas).set_index(["metodo", "tipo"])
    return v.reset_index(drop=True), resumen, modelo


def _metricas(v: pd.DataFrame, metodo: str, umbral: float) -> dict[str, float]:
    con_peso = v[v["kg_recogidos"].notna()]
    error = con_peso[f"kg_{metodo}"] - con_peso["kg_recogidos"]
    alarma = v[f"p_{metodo}"] >= umbral
    real = v["desbordado"]
    return {
        "visitas": len(v),
        "visitas_con_peso": len(con_peso),
        "error_medio_kg": error.abs().mean(),  # error absoluto medio
        "sesgo_kg": error.mean(),  # positivo = predice de más
        "desbordes_reales": int(real.sum()),
        "anticipados": int((alarma & real).sum()),
        "no_anticipados": int((~alarma & real).sum()),
        "falsas_alarmas": int((alarma & ~real).sum()),
        "desbordes_esperados": v[f"p_{metodo}"].sum(),  # si está bien calibrado, ≈ desbordes_reales
    }


UMBRALES = (0.03, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50)


def curva_de_riesgo(
    visitas: pd.DataFrame,
    umbrales=UMBRALES,
    coste_desborde: float | None = None,
    coste_parada: float | None = None,
) -> pd.DataFrame:
    """Qué pasa al mover el riesgo máximo aceptado: desbordes anticipados frente a falsas alarmas.

    Una alarma es una visita cuya probabilidad de desborde (según el modelo) llega al umbral.
    Con los dos costes se añade `coste`: cada desborde no anticipado cuesta un desborde y
    cada falsa alarma, una parada adelantada. El umbral de menor coste es el riesgo máximo
    que conviene aceptar.
    """
    real, p = visitas["desbordado"], visitas[f"p_{MODELO}"]
    filas = [
        {
            "riesgo_max": u,
            "anticipados": int(((p >= u) & real).sum()),
            "no_anticipados": int(((p < u) & real).sum()),
            "falsas_alarmas": int(((p >= u) & ~real).sum()),
        }
        for u in umbrales
    ]
    curva = pd.DataFrame(filas).set_index("riesgo_max")
    if coste_desborde is not None and coste_parada is not None:
        curva["coste"] = curva["no_anticipados"] * coste_desborde + curva["falsas_alarmas"] * coste_parada
    return curva


def _referencia_ingenua(datos: Datos, corte: pd.Timestamp, v: pd.DataFrame):
    """Ritmo medio de cada contenedor hasta el corte × días. Sin estacionalidad ni censura.

    Los desbordes entran con el peso anotado (la capacidad). El contenedor sin historia
    toma la media de su residuo. La probabilidad de desborde usa la dispersión bruta del
    ritmo entre visitas, con una normal.
    """
    h = datos.historico[datos.historico["fecha"] <= corte].dropna(subset=["kg_recogidos"])
    h = h.assign(tasa=h["kg_recogidos"] / h["dias_desde_ultima"])
    g = h.groupby("id")
    ritmo = g["kg_recogidos"].sum() / g["dias_desde_ultima"].sum()
    sigma = g["tasa"].std().where(g.size() >= 5)

    tipo = datos.contenedores["tipo"]
    ritmo = ritmo.reindex(tipo.index)
    ritmo = ritmo.fillna(ritmo.groupby(tipo).transform("mean"))
    sigma = sigma.reindex(tipo.index).fillna(tipo.map(h.groupby("tipo")["tasa"].std()))

    dias = v["dias_desde_ultima"].to_numpy()
    esperado = v["id"].map(ritmo).to_numpy() * dias
    desviacion = v["id"].map(sigma).to_numpy() * dias
    cap = v["capacidad_kg"].to_numpy()
    p = np.array([1 - NormalDist(mu, sd).cdf(c) for mu, sd, c in zip(esperado, desviacion, cap)])
    return np.minimum(esperado, cap), p


def error_frente_a_sensores(
    datos: Datos, fecha: pd.Timestamp = FECHA_PLAN, params: Parametros = PARAMS
) -> pd.DataFrame:
    """Lo que estima el escenario 2 frente a lo que mide el sensor ese día, por contenedor.

    Solo entran los contenedores cuya lectura llegó. `error_kg` positivo = el modelo estima de más.
    """
    sensor = estimar(datos, SENSORES, fecha, params)
    modelo = estimar(datos, HISTORICO, fecha, params)
    con_lectura = sensor.index[sensor["fuente"] == "sensor"]
    tabla = pd.DataFrame(
        {
            "tipo": sensor.loc[con_lectura, "tipo"],
            "kg_sensor": sensor.loc[con_lectura, "kg_hoy"],
            "kg_modelo": modelo.loc[con_lectura, "kg_hoy"],
            "nivel_sensor_pct": sensor.loc[con_lectura, "nivel_pct"],
            "nivel_modelo_pct": modelo.loc[con_lectura, "nivel_pct"],
        }
    )
    tabla["error_kg"] = tabla["kg_modelo"] - tabla["kg_sensor"]
    return tabla.join(datos.contenedores[["barrio", "ubicacion"]])
