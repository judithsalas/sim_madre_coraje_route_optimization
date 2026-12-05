"""Carga y validación de los cuatro ficheros del caso. No modifica los originales."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .config import BASE, DATOS_RAW

ESTADOS = ("casi vacío", "medio", "lleno", "desbordado")
DESBORDADO = "desbordado"


@dataclass(frozen=True)
class Datos:
    contenedores: pd.DataFrame  # índice = id, sin la base; incluye `restringida` (bool)
    historico: pd.DataFrame  # una fila por visita; `fecha` como fecha
    sensores: pd.DataFrame  # una fila por lectura; `fecha` = día de la lectura
    distancias: pd.DataFrame  # km, cuadrada, con la base
    base: pd.Series  # fila de la base (lat, lon)

    @property
    def km(self) -> dict[str, dict[str, float]]:
        """La matriz como diccionario: km[a][b]. Mucho más rápida de consultar en bucles."""
        return self.distancias.to_dict(orient="index")


def cargar(ruta: Path = DATOS_RAW) -> Datos:
    cont = pd.read_csv(ruta / "contenedores.csv", parse_dates=["fecha_alta"]).set_index("id")
    base = cont.loc[BASE]
    cont = cont.drop(index=BASE)
    cont["restringida"] = cont["zona_restringida"].eq("si")

    hist = pd.read_csv(ruta / "historico_recogidas.csv", parse_dates=["fecha"])

    sens = pd.read_csv(ruta / "lecturas_sensores.csv", parse_dates=["fecha_hora"])
    sens["fecha"] = sens["fecha_hora"].dt.normalize()

    dist = pd.read_csv(ruta / "matriz_distancias.csv", index_col=0)

    datos = Datos(cont, hist, sens, dist, base)
    _validar(datos)
    return datos


def _validar(d: Datos) -> None:
    """Falla pronto y con un mensaje claro si los ficheros no son los esperados."""
    problemas = []
    ids = set(d.contenedores.index)

    if not d.contenedores.index.is_unique:
        problemas.append("hay ids de contenedor repetidos")
    if not set(d.contenedores["tipo"]) <= {"TEX", "ACE"}:
        problemas.append("hay tipos de contenedor distintos de TEX y ACE")
    if d.contenedores[["lat", "lon", "capacidad_kg"]].isna().any().any():
        problemas.append("hay contenedores sin coordenadas o sin capacidad")

    esperados = ids | {BASE}
    if set(d.distancias.index) != esperados or set(d.distancias.columns) != esperados:
        problemas.append("la matriz de distancias no cubre exactamente los contenedores y la base")
    else:
        m = d.distancias.loc[d.distancias.index, d.distancias.index].to_numpy()
        if not np.allclose(m, m.T, atol=1e-3) or not np.allclose(np.diag(m), 0):
            problemas.append("la matriz de distancias no es simétrica con diagonal cero")

    if not set(d.historico["id"]) <= ids:
        problemas.append("el histórico tiene visitas a contenedores desconocidos")
    if not set(d.historico["estado_observado"]) <= set(ESTADOS):
        problemas.append("el histórico tiene estados observados desconocidos")
    if (d.historico["dias_desde_ultima"] <= 0).any():
        problemas.append("el histórico tiene intervalos de cero días o negativos")

    if not set(d.sensores["id"]) <= ids:
        problemas.append("hay lecturas de sensores de contenedores desconocidos")
    niveles = d.sensores["nivel_pct"].dropna()
    if ((niveles < 0) | (niveles > 100)).any():
        problemas.append("hay lecturas de sensores fuera de 0-100 %")

    if problemas:
        raise ValueError("Datos no válidos: " + "; ".join(problemas))
