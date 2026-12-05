"""Regla que decide qué contenedores se recogen hoy. Vale igual para los dos escenarios.

Dos niveles, según la probabilidad de que el contenedor se desborde antes de la
siguiente ruta (`p_desborde`):

  - Obligatorio: p_desborde ≥ riesgo máximo aceptado (`params.riesgo_max`). Es el nivel
    de servicio: se recoge hoy salvo que no quepa en la jornada, y entonces se aplaza
    lo menos urgente.
  - Opcional: por debajo del riesgo máximo, se recoge solo si pasar por él cuesta menos
    que su desborde esperado, π = p_desborde × coste de un desborde. Lo decide el
    optimizador junto con la ruta, porque el coste de pasar depende de por dónde vaya.

Un contenedor cuyo π no cubre ni los minutos de vaciarlo no puede compensar nunca,
esté donde esté: ni siquiera entra como opcional.

Sin sensores la incertidumbre es mayor, p_desborde sube antes y entran más
contenedores: ese sobrecoste es lo que vale la información del sensor.
"""

from __future__ import annotations

import pandas as pd

from .config import PARAMS, Parametros, Residuo


def clasificar(
    estado: pd.DataFrame, residuo: Residuo, params: Parametros = PARAMS
) -> tuple[list[str], dict[str, float]]:
    """(obligatorios de más a menos urgente, {opcional: penalización en €})."""
    p = estado["p_desborde"]
    llenado_previsto = estado["kg_siguiente"] / estado["capacidad_kg"]
    urgencia = pd.DataFrame({"p": p, "llenado": llenado_previsto})
    obligatorios = urgencia[p >= params.riesgo_max].sort_values(["p", "llenado"], ascending=False)

    penalizacion = p * residuo.coste_desborde
    coste_minimo_visita = residuo.min_vaciado * params.coste_conductor_hora / 60
    opcionales = penalizacion[(p < params.riesgo_max) & (penalizacion >= coste_minimo_visita)]
    return obligatorios.index.tolist(), opcionales.to_dict()
