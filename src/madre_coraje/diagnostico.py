"""Diagnóstico del sistema actual de rutas fijas (pregunta 1 del enunciado)."""

from __future__ import annotations

import pandas as pd

from .config import PARAMS, Parametros
from .datos import DESBORDADO, Datos
from .rutas import evaluar, ruta_voraz

CASI_VACIO = "casi vacío"


def diagnostico(datos: Datos, anio: int = 2025, params: Parametros = PARAMS) -> pd.DataFrame:
    """Una fila por residuo con los indicadores del año.

    Supuestos:
      - Las visitas sin peso (báscula sin registro) se rellenan con la mediana del
        año de ese contenedor; `kg_registrados` es la suma sin rellenar.
      - Los km son aproximados: cada día de ruta se reconstruye con la heurística
        del vecino más cercano sobre los contenedores visitados, volviendo a la
        base cuando se llena el vehículo. No se aplican la jornada ni la ventana
        del centro, porque esas rutas ya se hicieron.
      - El conductor se paga por las horas de ruta, de la salida al fin de la descarga.
    """
    h = datos.historico[datos.historico["fecha"].dt.year == anio].copy()
    mediana = h.groupby("id")["kg_recogidos"].transform("median")
    h["kg_ruta"] = h["kg_recogidos"].fillna(mediana).fillna(h["kg_recogidos"].median())

    restringida = datos.contenedores["restringida"].to_dict()
    km = datos.km
    filas = {}
    for tipo, g in h.groupby("tipo"):
        residuo = params.residuos[tipo]
        km_total = horas = viajes_total = 0.0
        for _, dia in g.groupby("fecha"):
            kg = dia.set_index("id")["kg_ruta"].to_dict()
            secuencias, _ = ruta_voraz(kg, kg, restringida, km, residuo, params, respetar_horarios=False)
            viajes = evaluar(secuencias, kg, km, residuo, params)
            km_total += sum(v.km for v in viajes)
            horas += (viajes[-1].fin_min - params.inicio_jornada_min) / 60
            viajes_total += len(viajes)

        visitas = len(g)
        desbordes = int((g["estado_observado"] == DESBORDADO).sum())
        kg_total = g["kg_ruta"].sum()
        coste_ruta = km_total * residuo.coste_km + horas * params.coste_conductor_hora
        coste_desbordes = desbordes * residuo.coste_desborde
        filas[tipo] = {
            "visitas": visitas,
            "dias_de_ruta": g["fecha"].nunique(),
            "viajes": int(viajes_total),
            "kg_registrados": g["kg_recogidos"].sum(),
            "visitas_sin_peso": int(g["kg_recogidos"].isna().sum()),
            "kg_estimados": kg_total,
            "pct_casi_vacio": 100 * (g["estado_observado"] == CASI_VACIO).mean(),
            "pct_desbordado": 100 * desbordes / visitas,
            "desbordes": desbordes,
            "km": km_total,
            "horas": horas,
            "coste_ruta": coste_ruta,
            "coste_desbordes": coste_desbordes,
            "coste_ruta_por_kg": coste_ruta / kg_total,
            "coste_total_por_kg": (coste_ruta + coste_desbordes) / kg_total,
        }
    return pd.DataFrame(filas).T.rename_axis("tipo")


def estados_por_contenedor(datos: Datos, anio: int = 2025) -> pd.DataFrame:
    """Por contenedor: visitas del año y % de ellas en que estaba desbordado o casi vacío.

    Es lo observado por el conductor, sin modelo: no le afecta que los kilos de una
    visita desbordada sean un dato censurado.
    """
    h = datos.historico[datos.historico["fecha"].dt.year == anio]
    g = h.groupby("id")["estado_observado"]
    tabla = pd.DataFrame(
        {
            "visitas": g.size(),
            "pct_desbordado": 100 * g.agg(lambda e: (e == DESBORDADO).mean()),
            "pct_casi_vacio": 100 * g.agg(lambda e: (e == CASI_VACIO).mean()),
        }
    )
    return tabla.join(datos.contenedores[["tipo", "barrio", "ubicacion"]])
