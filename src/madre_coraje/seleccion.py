"""Regla que decide qué contenedores se recogen hoy.

PROVISIONAL: umbral de riesgo. Se recoge un contenedor si la probabilidad de que
se desborde antes de la siguiente ruta supera `params.riesgo_max`. La misma regla
vale para los dos escenarios: sin sensores la incertidumbre es mayor, la
probabilidad sube antes y se recogen más contenedores. Ese sobrecoste es lo que
vale la información del sensor.

Siguiente paso: regla de precio, que compara p_desborde × coste del desborde con
lo que cuesta desviarse a por el contenedor, y se resuelve junto con la ruta.
"""

from __future__ import annotations

import pandas as pd

from .config import PARAMS, Parametros


def seleccionar(estado: pd.DataFrame, params: Parametros = PARAMS) -> list[str]:
    """Ids a recoger hoy, del más urgente al menos urgente."""
    candidatos = estado[estado["p_desborde"] >= params.riesgo_max]
    llenado_previsto = candidatos["kg_siguiente"] / candidatos["capacidad_kg"]
    orden = candidatos.assign(llenado_previsto=llenado_previsto).sort_values(
        ["p_desborde", "llenado_previsto"], ascending=False
    )
    return orden.index.tolist()
