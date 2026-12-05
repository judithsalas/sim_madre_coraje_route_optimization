"""Estado de cada contenedor: cuánto lleva hoy, a qué ritmo se llena y con qué incertidumbre.

Es la costura central del proyecto. Los dos escenarios devuelven la misma tabla y
solo cambia la información de la que parten; la regla de selección, las rutas y el
front trabajan sobre esta tabla sin saber de qué escenario viene.

Columnas de la tabla (índice = id):
    tipo, capacidad_kg
    kg_hoy           kg esperados dentro del contenedor, entre 0 y la capacidad
    sigma_hoy        desviación típica de lo depositado hasta hoy, en kg
    ritmo            kg/día esperados hasta la siguiente ruta
    dias_siguiente   días hasta la siguiente ruta de ese residuo
    kg_siguiente     kg que se habrían depositado en la siguiente ruta si hoy no se
                     recoge (sin recortar: puede superar la capacidad)
    sigma_siguiente  desviación típica de kg_siguiente
    p_desborde       P(desbordarse antes de la siguiente ruta | hoy no se recoge)
    nivel_pct        kg_hoy en % de la capacidad
    fuente           de dónde sale kg_hoy
"""

from __future__ import annotations

from math import hypot, sqrt
from statistics import NormalDist

import numpy as np
import pandas as pd

from . import llenado
from .config import FECHA_PLAN, HISTORICO, PARAMS, SENSORES, Parametros
from .datos import Datos

# --- Escenario 1 ---
SATURACION_PCT = 96.0  # por encima, la lectura está recortada en 100 y no informa del ritmo
VENTANA_RITMO_DIAS = 28  # cuatro semanas completas, para promediar el efecto del fin de semana
MIN_INCREMENTOS = 5  # con menos incrementos válidos se usa el ritmo del grupo


def dias_hasta_siguiente_ruta(fecha: pd.Timestamp, dias_ruta: tuple[int, ...]) -> int:
    return next(k for k in range(1, 8) if (fecha + pd.Timedelta(days=k)).weekday() in dias_ruta)


def estimar(
    datos: Datos,
    escenario: str,
    fecha: pd.Timestamp = FECHA_PLAN,
    params: Parametros = PARAMS,
) -> pd.DataFrame:
    """Tabla de estado de todos los contenedores instalados en `fecha`."""
    cont = datos.contenedores[datos.contenedores["fecha_alta"] <= fecha]
    h = cont["tipo"].map(
        lambda t: dias_hasta_siguiente_ruta(fecha, params.residuos[t].dias_ruta)
    )

    if escenario == SENSORES:
        est = _con_sensores(datos, cont, fecha, h, params)
    elif escenario == HISTORICO:
        est = _sin_sensores(datos, cont, fecha, h)
    else:
        raise ValueError(f"Escenario desconocido: {escenario!r}")

    out = pd.DataFrame({"tipo": cont["tipo"], "capacidad_kg": cont["capacidad_kg"]})
    for col in ("kg_hoy", "sigma_hoy", "ritmo"):
        out[col] = est[col]
    out["dias_siguiente"] = h
    for col in ("kg_siguiente", "sigma_siguiente", "p_desborde"):
        out[col] = est[col]
    out["nivel_pct"] = 100 * out["kg_hoy"] / out["capacidad_kg"]
    out["fuente"] = est["fuente"]
    return out


# ----------------------------------------------------------------------------
# Escenario 1: lecturas de sensores
# ----------------------------------------------------------------------------


def _con_sensores(
    datos: Datos, cont: pd.DataFrame, fecha: pd.Timestamp, h: pd.Series, params: Parametros
) -> pd.DataFrame:
    """Nivel = lectura de hoy; ritmo = incremento medio diario de las últimas 4 semanas.

    Del histórico solo se usan las FECHAS de recogida, para no confundir un vaciado
    con un incremento negativo. Si hoy no hay lectura (falla un 2 %), se parte de la
    última disponible y se le suma el ritmo.

    Simplificación conocida: la incertidumbre de la proyección recoge el error del
    sensor y el del ritmo medio, pero no la variabilidad diaria de lo que se deposita.
    """
    sigma = params.sigma_sensor_pct
    lecturas = datos.sensores[datos.sensores["fecha"] <= fecha].dropna(subset=["nivel_pct"])
    series = {
        cid: g.set_index("fecha")["nivel_pct"].sort_index() for cid, g in lecturas.groupby("id")
    }
    sin_lecturas = sorted(set(cont.index) - set(series))
    if sin_lecturas:
        raise ValueError(f"Contenedores sin ninguna lectura hasta {fecha:%Y-%m-%d}: {sin_lecturas}")

    pasadas = datos.historico[datos.historico["fecha"] <= fecha]
    recogidas = pasadas.groupby("id")["fecha"].agg(set).to_dict()

    # 1) Ritmo de cada contenedor, en puntos de llenado por día.
    ritmos = pd.DataFrame(
        [_ritmo_sensor(series[cid], recogidas.get(cid, set()), fecha, sigma) for cid in cont.index],
        index=cont.index,
        columns=["ritmo", "sigma_ritmo"],
    )
    por_tipo = ritmos["ritmo"].groupby(cont["tipo"])
    ritmos["sigma_ritmo"] = ritmos["sigma_ritmo"].fillna(por_tipo.transform("std"))
    ritmos["ritmo"] = ritmos["ritmo"].fillna(por_tipo.transform("median"))

    # 2) Nivel de hoy, en puntos de llenado.
    filas = []
    for cid in cont.index:
        serie = series[cid]
        ritmo, sigma_ritmo = ritmos.loc[cid]
        if fecha in serie.index:
            nivel, sigma_nivel, fuente = serie[fecha], sigma, "sensor"
        else:
            ultima = serie.index[-1]
            vaciados = [f for f in recogidas.get(cid, ()) if ultima < f <= fecha]
            if vaciados:  # se vació después de la última lectura: parte de cero
                desde, nivel0, sigma0 = max(vaciados), 0.0, 0.0
            else:
                desde, nivel0, sigma0 = ultima, serie.iloc[-1], sigma
            dias = (fecha - desde).days
            nivel = nivel0 + ritmo * dias
            sigma_nivel = hypot(sigma0, sigma_ritmo * dias)
            fuente = "sensor (lectura estimada)"
        filas.append((nivel, sigma_nivel, fuente))

    est = pd.DataFrame(filas, index=cont.index, columns=["nivel", "sigma_nivel", "fuente"])
    cap = cont["capacidad_kg"]
    a_kg = cap / 100
    latente = (est["nivel"] * a_kg).clip(lower=0)
    est["kg_hoy"] = latente.clip(upper=cap)
    est["sigma_hoy"] = est["sigma_nivel"] * a_kg
    est["ritmo"] = ritmos["ritmo"] * a_kg
    est["kg_siguiente"] = latente + est["ritmo"] * h
    est["sigma_siguiente"] = np.hypot(est["sigma_hoy"], ritmos["sigma_ritmo"] * a_kg * h)
    est["p_desborde"] = [
        _p_supera_normal(c, mu, s)
        for c, mu, s in zip(cap, est["kg_siguiente"], est["sigma_siguiente"])
    ]
    return est


def _p_supera_normal(umbral: float, media: float, sigma: float) -> float:
    """P(X >= umbral) con X normal."""
    if sigma <= 0:
        return float(media >= umbral)
    return 1 - NormalDist(media, sigma).cdf(umbral)


def _ritmo_sensor(
    serie: pd.Series, recogidas: set, fecha: pd.Timestamp, sigma_sensor: float
) -> tuple[float, float]:
    """(ritmo, sigma) en puntos/día, o (nan, nan) si no hay incrementos suficientes.

    Un incremento es válido si une dos días consecutivos, no hay recogida entre
    ambos y ninguna de las dos lecturas está saturada.
    """
    s = serie[serie.index > fecha - pd.Timedelta(days=VENTANA_RITMO_DIAS + 1)]
    previo = s.shift(1)
    consecutivo = s.index.to_series().diff().eq(pd.Timedelta(days=1)).to_numpy()
    valido = (
        consecutivo
        & ~s.index.isin(list(recogidas))
        & (s < SATURACION_PCT).to_numpy()
        & (previo < SATURACION_PCT).to_numpy()
    )
    incrementos = (s - previo)[valido]
    if len(incrementos) < MIN_INCREMENTOS:
        return (np.nan, np.nan)

    # Dentro de un tramo de días seguidos los errores del sensor se cancelan salvo
    # en los extremos: la suma de un tramo tiene varianza 2·sigma², sea cual sea su longitud.
    tramos = int((valido & ~np.r_[False, valido[:-1]]).sum())
    ritmo = max(float(incrementos.mean()), 0.0)
    return (ritmo, sigma_sensor * sqrt(2 * tramos) / len(incrementos))


# ----------------------------------------------------------------------------
# Escenario 2: solo el histórico de recogidas
# ----------------------------------------------------------------------------


def _sin_sensores(datos: Datos, cont: pd.DataFrame, fecha: pd.Timestamp, h: pd.Series) -> pd.DataFrame:
    """Modelo de llenado ajustado con las recogidas anteriores a `fecha`. No usa `datos.sensores`.

    Lo acumulado cuenta desde el día de la última recogida (o el alta) hasta ayer:
    lo que se deposita el mismo día de la visita queda para el intervalo siguiente.
    """
    modelo = llenado.ajustar(datos, fecha - pd.Timedelta(days=1))
    ultima = modelo.contenedores.loc[cont.index, "ultima_recogida"]
    siguiente = fecha + pd.to_timedelta(h, unit="D")
    hoy = modelo.acumulado(cont.index, ultima, fecha)
    sig = modelo.acumulado(cont.index, ultima, siguiente)

    cap = cont["capacidad_kg"]
    est = pd.DataFrame(index=cont.index)
    # Recién vaciado (cero días): no hay nada dentro todavía.
    est["kg_hoy"] = llenado.media_recortada(hoy["m"], hoy["s"], cap).fillna(0.0)
    est["sigma_hoy"] = llenado.desviacion(hoy["m"], hoy["s"]).fillna(0.0)
    est["kg_siguiente"] = llenado.media(sig["m"], sig["s"])
    est["sigma_siguiente"] = llenado.desviacion(sig["m"], sig["s"])
    est["p_desborde"] = llenado.p_supera(sig["m"], sig["s"], cap)
    est["ritmo"] = (est["kg_siguiente"] - llenado.media(hoy["m"], hoy["s"]).fillna(0.0)) / h
    est["fuente"] = "modelo de llenado"
    return est
