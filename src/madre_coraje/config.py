"""Parámetros del caso, todos en un único sitio.

El análisis de sensibilidad consiste en mover estos valores, así que ningún otro
módulo debe llevar números del enunciado escritos a mano. Para probar una
variante: ``dataclasses.replace(PARAMS, riesgo_max=0.05)``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
DATOS_RAW = RAIZ / "data" / "raw"

BASE = "BASE"
FECHA_PLAN = pd.Timestamp("2026-11-23")

SENSORES = "sensores"
HISTORICO = "historico"
ESCENARIOS = {
    SENSORES: "Escenario 1 · con sensores",
    HISTORICO: "Escenario 2 · sin sensores",
}


@dataclass(frozen=True)
class Residuo:
    """Lo que cambia entre el textil y el aceite."""

    codigo: str
    nombre: str
    vehiculo: str
    capacidad_vehiculo_kg: float
    coste_km: float
    min_vaciado: float
    min_descarga: float
    coste_desborde: float
    dias_ruta: tuple[int, ...]  # date.weekday(): 0 = lunes


def _residuos() -> dict[str, Residuo]:
    return {
        "TEX": Residuo("TEX", "Textil", "Camión", 1400.0, 0.42, 6.0, 20.0, 30.0, (0, 2, 4)),
        "ACE": Residuo("ACE", "Aceite", "Furgoneta", 600.0, 0.26, 4.0, 15.0, 20.0, (0,)),
    }


@dataclass(frozen=True)
class Parametros:
    velocidad_kmh: float = 25.0
    coste_conductor_hora: float = 21.0
    inicio_jornada_min: float = 8 * 60
    fin_jornada_min: float = 15 * 60
    fin_ventana_centro_min: float = 11 * 60

    sensor_instalacion: float = 165.0
    sensor_cuota_mensual: float = 1.80
    sensor_vida_anios: float = 5.0
    # El enunciado da ±4 puntos; en las lecturas la desviación típica medida es ~4,4.
    sigma_sensor_pct: float = 4.0

    # Riesgo máximo aceptado de que un contenedor se desborde antes de la siguiente ruta.
    # Por encima, recogerlo es obligatorio (nivel de servicio). Sale de los costes: compensa
    # adelantar una visita cuando  p × coste del desborde > coste de una parada más. Una
    # parada más cuesta de media ~3 € en textil y ~2 € en aceite (rutas del 23-nov) frente a
    # 30 € y 20 € del desborde: p ≈ 0,10 en los dos. Es también el umbral de menor coste en
    # la validación del modelo (pestaña «Modelo de llenado»).
    riesgo_max: float = 0.10

    residuos: Mapping[str, Residuo] = field(default_factory=_residuos)

    @property
    def coste_anual_sensor(self) -> float:
        return self.sensor_instalacion / self.sensor_vida_anios + 12 * self.sensor_cuota_mensual


PARAMS = Parametros()
