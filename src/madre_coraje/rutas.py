"""Rutas de un vehículo con varios viajes al día.

Tres piezas separadas a propósito:
  - `ruta_voraz` DECIDE el orden de visita (heurística sencilla, sustituible).
  - `evaluar` calcula horarios, km y carga de cualquier secuencia de viajes.
  - `violaciones` comprueba las restricciones del enunciado sobre el resultado.

Un optimizador mejor solo tiene que devolver secuencias: `evaluar` y `violaciones`
sirven igual y hacen de árbitro independiente.

Tiempos en minutos desde medianoche. `km` es la matriz como diccionario: km[a][b].
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .config import BASE, PARAMS, Parametros, Residuo

Km = Mapping[str, Mapping[str, float]]


@dataclass(frozen=True)
class Parada:
    id: str
    llegada_min: float
    kg: float


@dataclass(frozen=True)
class Viaje:
    numero: int
    paradas: tuple[Parada, ...]
    salida_min: float
    regreso_min: float  # llegada a la base
    fin_min: float  # ya descargado
    km: float

    @property
    def kg(self) -> float:
        return sum(p.kg for p in self.paradas)

    @property
    def ids(self) -> list[str]:
        return [p.id for p in self.paradas]


def hora(minutos: float) -> str:
    m = round(minutos)
    return f"{m // 60:02d}:{m % 60:02d}"


def ruta_voraz(
    ids: Iterable[str],
    kg: Mapping[str, float],
    restringida: Mapping[str, bool],
    km: Km,
    residuo: Residuo,
    params: Parametros = PARAMS,
    respetar_horarios: bool = True,
) -> tuple[list[list[str]], list[str]]:
    """Vecino más cercano con vuelta a la base cuando se llena el vehículo.

    Devuelve (viajes, sin_servir). Dentro de cada viaje van primero los contenedores
    de la zona restringida, mientras quepan en su ventana. Un contenedor solo entra
    si después de vaciarlo da tiempo a volver y descargar dentro de la jornada.
    Con `respetar_horarios=False` solo se respeta la carga (sirve para reconstruir
    los km de las rutas fijas del histórico).
    """
    min_por_km = 60 / params.velocidad_kmh
    pendientes = list(ids)
    viajes: list[list[str]] = []
    t = params.inicio_jornada_min

    while pendientes:
        pos, carga, viaje = BASE, 0.0, []
        while True:
            mejor = None
            for c in pendientes:
                if carga + kg[c] > residuo.capacidad_vehiculo_kg:
                    continue
                fin_vaciado = t + km[pos][c] * min_por_km + residuo.min_vaciado
                if respetar_horarios:
                    if restringida[c] and fin_vaciado > params.fin_ventana_centro_min:
                        continue
                    vuelta = fin_vaciado + km[c][BASE] * min_por_km + residuo.min_descarga
                    if vuelta > params.fin_jornada_min:
                        continue
                clave = (not restringida[c], km[pos][c])
                if mejor is None or clave < mejor[0]:
                    mejor = (clave, c, fin_vaciado)
            if mejor is None:
                break
            _, c, t = mejor
            pendientes.remove(c)
            viaje.append(c)
            carga += kg[c]
            pos = c
        if not viaje:
            break
        viajes.append(viaje)
        t += km[pos][BASE] * min_por_km + residuo.min_descarga

    return viajes, pendientes


def evaluar(
    secuencias: Iterable[Iterable[str]],
    kg: Mapping[str, float],
    km: Km,
    residuo: Residuo,
    params: Parametros = PARAMS,
) -> list[Viaje]:
    """Horarios, km y carga de una lista de viajes hechos uno detrás de otro."""
    min_por_km = 60 / params.velocidad_kmh
    t = params.inicio_jornada_min
    viajes = []
    for numero, secuencia in enumerate(secuencias, start=1):
        salida, pos, recorrido, paradas = t, BASE, 0.0, []
        for c in secuencia:
            recorrido += km[pos][c]
            t += km[pos][c] * min_por_km
            paradas.append(Parada(c, t, float(kg[c])))
            t += residuo.min_vaciado
            pos = c
        recorrido += km[pos][BASE]
        regreso = t + km[pos][BASE] * min_por_km
        t = regreso + residuo.min_descarga
        viajes.append(Viaje(numero, tuple(paradas), salida, regreso, t, recorrido))
    return viajes


def violaciones(
    viajes: Iterable[Viaje],
    restringida: Mapping[str, bool],
    residuo: Residuo,
    params: Parametros = PARAMS,
) -> list[str]:
    """Restricciones 1 a 3 del enunciado que el plan incumple. Lista vacía = plan válido."""
    viajes = list(viajes)
    fallos = []
    visitados = [p.id for v in viajes for p in v.paradas]
    if len(visitados) != len(set(visitados)):
        fallos.append("hay contenedores visitados más de una vez")
    for v in viajes:
        if v.kg > residuo.capacidad_vehiculo_kg + 1e-6:
            fallos.append(f"viaje {v.numero}: carga {v.kg:.0f} kg > {residuo.capacidad_vehiculo_kg:.0f} kg")
        for p in v.paradas:
            if restringida[p.id] and p.llegada_min + residuo.min_vaciado > params.fin_ventana_centro_min + 1e-6:
                fallos.append(f"{p.id}: zona restringida servida fuera de ventana ({hora(p.llegada_min)})")
    if viajes:
        if viajes[0].salida_min < params.inicio_jornada_min - 1e-6:
            fallos.append("la primera salida es anterior al inicio de la jornada")
        if viajes[-1].fin_min > params.fin_jornada_min + 1e-6:
            fallos.append(f"la jornada termina a las {hora(viajes[-1].fin_min)}")
    return fallos
