"""Plan de un día para un residuo: estado -> selección -> ruta -> indicadores."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import FECHA_PLAN, PARAMS, Parametros, Residuo
from .datos import Datos
from .estimacion import estimar
from .rutas import Solucion, Viaje, admitir, evaluar, hora, optimizar
from .seleccion import clasificar

RECOGER, APLAZADO, ESPERAR = "recoger", "aplazado", "esperar"
POR_RIESGO, DE_PASO = "riesgo alto", "de paso"


@dataclass(frozen=True)
class PlanDia:
    fecha: pd.Timestamp
    escenario: str
    residuo: Residuo
    # Estado de los contenedores de este residuo, con su ubicación y dos columnas más:
    #   accion: recoger (va en la ruta), aplazado (hacía falta pero no cabe) o esperar;
    #   motivo: por qué se recoge: riesgo alto (obligatorio) o de paso (opcional que compensa).
    estado: pd.DataFrame
    viajes: list[Viaje]
    solucion: Solucion  # cómo se obtuvo la ruta y a qué distancia está del óptimo
    indicadores: dict[str, float]

    @property
    def aplazados(self) -> list[str]:
        return self.estado.index[self.estado["accion"] == APLAZADO].tolist()

    def hoja_de_ruta(self) -> pd.DataFrame:
        """Lo que se lleva el conductor: paradas en orden y, al final, los aplazados."""
        e = self.estado
        filas = [
            {
                "orden": orden,
                "viaje": v.numero,
                "contenedor": p.id,
                "barrio": e.at[p.id, "barrio"],
                "ubicacion": e.at[p.id, "ubicacion"],
                "hora_llegada": hora(p.llegada_min),
                "kg_esperados": round(p.kg),
                "nivel_pct": round(e.at[p.id, "nivel_pct"]),
                "motivo": e.at[p.id, "motivo"],
                "accion": RECOGER,
            }
            for orden, (v, p) in enumerate(((v, p) for v in self.viajes for p in v.paradas), start=1)
        ]
        filas += [
            {
                "contenedor": cid,
                "barrio": e.at[cid, "barrio"],
                "ubicacion": e.at[cid, "ubicacion"],
                "kg_esperados": round(e.at[cid, "kg_hoy"]),
                "nivel_pct": round(e.at[cid, "nivel_pct"]),
                "motivo": POR_RIESGO,
                "accion": APLAZADO,
            }
            for cid in self.aplazados
        ]
        columnas = [
            "orden", "viaje", "contenedor", "barrio", "ubicacion",
            "hora_llegada", "kg_esperados", "nivel_pct", "motivo", "accion",
        ]  # fmt: skip
        hoja = pd.DataFrame(filas, columns=columnas)
        return hoja.astype({"orden": "Int64", "viaje": "Int64"})


def planificar_dia(
    datos: Datos,
    escenario: str,
    tipo: str,
    fecha: pd.Timestamp = FECHA_PLAN,
    params: Parametros = PARAMS,
) -> PlanDia:
    residuo = params.residuos[tipo]
    estado = estimar(datos, escenario, fecha, params)
    estado = estado[estado["tipo"] == tipo].join(
        datos.contenedores[["barrio", "ubicacion", "lat", "lon", "restringida"]]
    )
    kg = estado["kg_hoy"].to_dict()
    restringida = estado["restringida"].to_dict()
    km = datos.km

    # Qué hace falta (obligatorios) y qué puede compensar (opcionales, con su penalización).
    por_urgencia, penalizacion = clasificar(estado, residuo, params)
    # Restricción 5: si no cabe todo lo obligatorio, se quedan fuera los menos urgentes.
    obligatorios, aplazados = admitir(por_urgencia, kg, restringida, km, residuo, params)
    solucion = optimizar(obligatorios, penalizacion, kg, restringida, km, residuo, params)
    viajes = evaluar(solucion.secuencias, kg, km, residuo, params)

    en_ruta = [c for viaje in solucion.secuencias for c in viaje]
    estado["accion"] = ESPERAR
    estado.loc[en_ruta, "accion"] = RECOGER
    estado.loc[aplazados, "accion"] = APLAZADO
    estado["motivo"] = ""
    estado.loc[[c for c in en_ruta if c in penalizacion], "motivo"] = DE_PASO
    estado.loc[[*obligatorios, *aplazados], "motivo"] = POR_RIESGO

    indicadores = _indicadores(estado, viajes, residuo, params)
    indicadores["de_paso"] = int((estado["motivo"] == DE_PASO).sum())
    indicadores["gap_pct"] = solucion.gap_pct
    return PlanDia(fecha, escenario, residuo, estado, viajes, solucion, indicadores)


def _indicadores(
    estado: pd.DataFrame, viajes: list[Viaje], residuo: Residuo, params: Parametros
) -> dict[str, float]:
    km = sum(v.km for v in viajes)
    fin = viajes[-1].fin_min if viajes else params.inicio_jornada_min
    horas = (fin - params.inicio_jornada_min) / 60
    coste_km = km * residuo.coste_km
    coste_conductor = horas * params.coste_conductor_hora
    # Desbordes esperados antes de la siguiente ruta entre lo que hoy NO se recoge.
    desbordes = float(estado.loc[estado["accion"] != RECOGER, "p_desborde"].sum())
    coste_desbordes = desbordes * residuo.coste_desborde
    return {
        "contenedores": sum(len(v.paradas) for v in viajes),
        "aplazados": int((estado["accion"] == APLAZADO).sum()),
        "viajes": len(viajes),
        "kg": sum(v.kg for v in viajes),
        "km": km,
        "fin_min": fin,
        "horas": horas,
        "coste_km": coste_km,
        "coste_conductor": coste_conductor,
        "coste_ruta": coste_km + coste_conductor,
        "desbordes_esperados": desbordes,
        "coste_desbordes": coste_desbordes,
        "coste_total": coste_km + coste_conductor + coste_desbordes,
    }
