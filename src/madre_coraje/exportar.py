"""Exporta a `web/datos.js` todo lo que pinta el front.

El front es una página HTML estática: no calcula nada. Este módulo ejecuta el
motor (planes del día en los dos escenarios, validación del modelo, simulación
anual guardada y diagnóstico) y deja el resultado en un fichero que la página
carga con una etiqueta <script>, sin pedir nada a ningún servidor propio. Los
mismos resultados se guardan además como CSV en `resultados/`.

    python -m madre_coraje.exportar            # regenera web/datos.js y resultados/
    python -m madre_coraje.exportar --abrir    # y sirve la página en local y la abre

La página se sirve por http, y no como fichero, por el fondo del mapa:
OpenStreetMap solo lo entrega a las páginas que indican de dónde vienen, y un
fichero abierto con doble clic no lo indica.
"""

from __future__ import annotations

import json
import math
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pandas as pd

from .config import ESCENARIOS, FECHA_PLAN, HISTORICO, PARAMS, RAIZ, SENSORES, Parametros
from .datos import Datos, cargar
from .diagnostico import diagnostico, estados_por_contenedor
from .llenado import ajustar
from .planificador import PlanDia, planificar_dia
from .rutas import coste_medio_parada, hora
from .simulacion import CON_SENSORES, FIJAS, HIBRIDO, SIN_SENSORES, cargar_guardado
from .validacion import CORTE, MODELO, REFERENCIA, curva_de_riesgo, error_frente_a_sensores, validar

WEB = RAIZ / "web"
SALIDA = WEB / "datos.js"
RESULTADOS = RAIZ / "resultados"
PUERTO = 8000

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]  # fmt: skip


def planes_del_dia(datos: Datos, params: Parametros = PARAMS) -> dict[str, dict[str, PlanDia]]:
    """El plan de cada escenario y residuo: planes[escenario][tipo]."""
    return {
        escenario: {tipo: planificar_dia(datos, escenario, tipo, params=params) for tipo in params.residuos}
        for escenario in ESCENARIOS
    }


def construir(datos: Datos, params: Parametros = PARAMS, planes: dict | None = None) -> dict:
    """Todo lo que necesita el front, como diccionario listo para JSON."""
    planes = planes or planes_del_dia(datos, params)
    f = FECHA_PLAN
    return _limpio(
        {
            "fecha": f.strftime("%Y-%m-%d"),
            "fecha_larga": f"{DIAS[f.weekday()]} {f.day} de {MESES[f.month - 1]} de {f.year}",
            "escenarios": ESCENARIOS,
            "parametros": _parametros(params),
            "base": {"lat": datos.base["lat"], "lon": datos.base["lon"]},
            "planes": {
                escenario: {tipo: _plan(plan, datos) for tipo, plan in por_tipo.items()}
                for escenario, por_tipo in planes.items()
            },
            "modelo": _modelo(datos, planes, params),
            "sensores": _sensores(params),
            "diagnostico": _diagnostico(datos, params),
        }
    )


def _parametros(params: Parametros) -> dict:
    return {
        "riesgo_max": params.riesgo_max,
        "fin_ventana": hora(params.fin_ventana_centro_min),
        "sigma_sensor_pct": params.sigma_sensor_pct,
        "sensor": {
            "instalacion": params.sensor_instalacion,
            "cuota_mensual": params.sensor_cuota_mensual,
            "vida_anios": params.sensor_vida_anios,
            "coste_anual": params.coste_anual_sensor,
        },
        "residuos": {
            codigo: {
                "nombre": r.nombre,
                "vehiculo": r.vehiculo,
                "capacidad_vehiculo_kg": r.capacidad_vehiculo_kg,
                "coste_desborde": r.coste_desborde,
            }
            for codigo, r in params.residuos.items()
        },
    }


def _plan(plan: PlanDia, datos: Datos) -> dict:
    e, i = plan.estado, plan.indicadores
    pasado = datos.historico[datos.historico["fecha"] < plan.fecha]
    ultima = pasado.groupby("id")["fecha"].max().reindex(e.index).fillna(datos.contenedores["fecha_alta"])
    dias = (plan.fecha - ultima).dt.days
    return {
        "metodo": plan.solucion.metodo,
        "indicadores": {
            **{k: i[k] for k in ("contenedores", "de_paso", "aplazados", "viajes", "kg", "km")},
            **{k: i[k] for k in ("coste_km", "coste_conductor", "coste_ruta", "desbordes_esperados", "coste_desbordes")},
            "fin": hora(i["fin_min"]),
            "gap_pct": i["gap_pct"],
        },
        "viajes": [
            {
                "numero": v.numero,
                "salida": hora(v.salida_min),
                "regreso": hora(v.regreso_min),
                "fin": hora(v.fin_min),
                "km": v.km,
                "kg": v.kg,
                "paradas": [{"id": p.id, "llegada": hora(p.llegada_min), "kg": p.kg} for p in v.paradas],
            }
            for v in plan.viajes
        ],
        "contenedores": [
            {
                "id": cid,
                "barrio": c["barrio"],
                "ubicacion": c["ubicacion"],
                "lat": c["lat"],
                "lon": c["lon"],
                "capacidad_kg": c["capacidad_kg"],
                "restringida": bool(c["restringida"]),
                "nivel_pct": c["nivel_pct"],
                "kg": c["kg_hoy"],
                "ritmo": c["ritmo"],
                "p_desborde": c["p_desborde"],
                "accion": c["accion"],
                "motivo": c["motivo"],
                "fuente": c["fuente"],
                "dias_desde_ultima": int(dias[cid]),
            }
            for cid, c in e.sort_values("p_desborde", ascending=False).iterrows()
        ],
    }


def _modelo(datos: Datos, planes: dict, params: Parametros) -> dict:
    visitas, resumen, _ = validar(datos, params=params)
    final = ajustar(datos, FECHA_PLAN - pd.Timedelta(days=1)).resumen()
    contraste = error_frente_a_sensores(datos, params=params)
    campos = [
        "visitas", "error_medio_kg", "sesgo_kg", "desbordes_reales", "anticipados",
        "no_anticipados", "falsas_alarmas", "desbordes_esperados",
    ]  # fmt: skip

    por_tipo = {}
    for tipo, residuo in params.residuos.items():
        # Lo que cuesta una parada más, medido en las rutas del día de los dos escenarios.
        parada = float(
            np.nanmean([coste_medio_parada(planes[e][tipo].solucion.secuencias, datos.km, residuo, params) for e in planes])
        )
        curva = curva_de_riesgo(visitas[visitas["tipo"] == tipo], coste_desborde=residuo.coste_desborde, coste_parada=parada)
        e = contraste[contraste["tipo"] == tipo]
        peores = e.reindex(e["error_kg"].abs().sort_values(ascending=False).index).head(8)
        estacional = final["estacionalidad"].loc[tipo]
        hay_colegio = "colegio" in estacional.index
        por_tipo[tipo] = {
            "validacion": {m: resumen.loc[(m, tipo), campos].to_dict() for m in (MODELO, REFERENCIA)},
            "coste_parada": parada,
            "curva_riesgo": curva.reset_index().to_dict("records"),
            "estacionalidad": final["por_tipo"].loc[tipo].tolist(),
            "estacionalidad_ubicacion": {u: fila.tolist() for u, fila in estacional.iterrows()},
            "crecimiento_anual_pct": final["generales"].at[tipo, "crecimiento_anual_pct"],
            "finde": final["generales"].at[tipo, "finde_frente_a_laborable"],
            "colegio_agosto": estacional.at["colegio", "ago"] / final["por_tipo"].at[tipo, "ago"] if hay_colegio else None,
            "contraste": {
                "error_medio_kg": e["error_kg"].abs().mean(),
                "contenedores": len(e),
                "capacidad_kg": datos.contenedores.loc[e.index, "capacidad_kg"].iloc[0],
                "peores": peores.reset_index()[
                    ["id", "barrio", "ubicacion", "nivel_sensor_pct", "nivel_modelo_pct", "error_kg"]
                ].to_dict("records"),
            },
        }
    return {"corte": CORTE.strftime("%d/%m/%Y"), "meses": list(final["por_tipo"].columns), "por_tipo": por_tipo}


def _sensores(params: Parametros) -> dict | None:
    """La simulación anual guardada, o None si no está calculada para estos parámetros."""
    exp = cargar_guardado(params)
    if exp is None:
        return None
    campos = [
        "visitas", "km", "desbordes", "kg_recogidos", "kg_perdidos", "coste_ruta",
        "coste_desbordes", "sensores", "coste_sensores", "coste_total",
    ]  # fmt: skip
    r = exp.resumen
    politicas = {"fijas": FIJAS, "sin": SIN_SENSORES, "con": CON_SENSORES, "hibrido": HIBRIDO}
    contenedores = exp.por_contenedor.sort_values("valor_sensor", ascending=False).reset_index()
    return {
        "dias": exp.dias,
        "repeticiones": len(exp.semillas),
        "politicas": {clave: r.loc[(nombre, "TOTAL"), campos].to_dict() for clave, nombre in politicas.items()},
        "kg_extra": {
            t: r.at[(SIN_SENSORES, t), "kg_recogidos"] - r.at[(FIJAS, t), "kg_recogidos"] for t in params.residuos
        },
        "coste_visita": exp.coste_visita.to_dict(),
        "contenedores": contenedores[
            ["id", "tipo", "barrio", "ubicacion", "visitas_sin", "visitas_con", "desbordes_sin", "desbordes_con", "valor_sensor"]
        ].to_dict("records"),
        "gemelo": exp.gemelo.reset_index().to_dict("records"),
    }


def _diagnostico(datos: Datos, params: Parametros, anio: int = 2025) -> dict:
    estados = estados_por_contenedor(datos, anio).sort_values("pct_desbordado", ascending=False).reset_index()
    columnas = ["id", "barrio", "ubicacion", "visitas", "pct_desbordado", "pct_casi_vacio"]
    return {
        "anio": anio,
        "indicadores": diagnostico(datos, anio, params).to_dict("index"),
        "contenedores": {t: estados.loc[estados["tipo"] == t, columnas].to_dict("records") for t in params.residuos},
    }


def _limpio(x):
    """Tipos de numpy y pandas a tipos de JSON; NaN e infinitos a null."""
    if isinstance(x, dict):
        return {str(k): _limpio(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_limpio(v) for v in x]
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return float(x) if math.isfinite(x) else None
    return x


def escribir(contenido: dict, ruta: Path = SALIDA) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(contenido, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    ruta.write_text(f"// Generado por `python -m madre_coraje.exportar`. No editar a mano.\nwindow.DATOS = {texto};\n", encoding="utf-8")


def escribir_resultados(
    datos: Datos, params: Parametros = PARAMS, planes: dict | None = None, carpeta: Path = RESULTADOS
) -> list[Path]:
    """Los resultados del caso como CSV, uno por pregunta. Devuelve los ficheros escritos."""
    planes = planes or planes_del_dia(datos, params)
    carpeta.mkdir(parents=True, exist_ok=True)
    dia = f"{FECHA_PLAN:%Y%m%d}"
    escritos = []

    def guardar(tabla: pd.DataFrame, nombre: str, indice: bool = True) -> None:
        tabla.to_csv(carpeta / nombre, index=indice, float_format="%.3f")
        escritos.append(carpeta / nombre)

    # Pregunta 1: diagnóstico de las rutas fijas.
    guardar(diagnostico(datos, params=params), "diagnostico_rutas_fijas_2025.csv")

    # Preguntas 2 y 3: la ruta del día en cada escenario, y sus indicadores.
    filas = []
    for escenario, por_tipo in planes.items():
        for tipo, plan in por_tipo.items():
            guardar(plan.hoja_de_ruta(), f"hoja_ruta_{dia}_{tipo}_{escenario}.csv", indice=False)
            i = plan.indicadores
            filas.append(
                {
                    "escenario": escenario, "residuo": tipo,
                    **{k: i[k] for k in ("contenedores", "de_paso", "aplazados", "viajes", "kg", "km")},
                    "hora_fin": hora(i["fin_min"]),
                    **{k: i[k] for k in ("coste_km", "coste_conductor", "coste_ruta", "desbordes_esperados")},
                    "metodo": plan.solucion.metodo, "distancia_al_optimo_pct": i["gap_pct"],
                }
            )  # fmt: skip
    guardar(pd.DataFrame(filas), f"indicadores_{dia}.csv", indice=False)

    # Pregunta 3: validación del modelo de llenado. Pregunta 4: su error frente a los sensores.
    _, resumen, _ = validar(datos, params=params)
    guardar(resumen, "validacion_modelo_llenado.csv")
    guardar(error_frente_a_sensores(datos, params=params), f"modelo_frente_a_sensores_{dia}.csv")

    # Preguntas 4 y 6: el año simulado con cada política y lo que vale un sensor en cada contenedor.
    exp = cargar_guardado(params)
    if exp is not None:
        guardar(exp.resumen, "simulacion_anual_por_politica.csv")
        guardar(exp.por_contenedor.sort_values("valor_sensor", ascending=False), "valor_del_sensor_por_contenedor.csv")
    return escritos


class _SinRegistro(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:  # sin una línea por petición en la terminal
        pass


def crear_servidor(puerto: int = PUERTO) -> ThreadingHTTPServer:
    """Servidor local de `web/`. Si el puerto está ocupado, el sistema elige uno libre."""
    pagina = partial(_SinRegistro, directory=str(WEB))
    try:
        return ThreadingHTTPServer(("127.0.0.1", puerto), pagina)
    except OSError:
        return ThreadingHTTPServer(("127.0.0.1", 0), pagina)


def servir(abrir: bool = True) -> None:
    """Sirve el front en este ordenador, lo abre en el navegador y espera hasta Ctrl+C."""
    servidor = crear_servidor()
    direccion = f"http://127.0.0.1:{servidor.server_port}/"
    print(f"Front en {direccion}  (Ctrl+C para cerrarlo)", flush=True)
    if abrir:
        webbrowser.open(direccion)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        servidor.server_close()


if __name__ == "__main__":
    datos = cargar()
    planes = planes_del_dia(datos)
    escribir(construir(datos, planes=planes))
    print(f"Datos del front en {SALIDA}")
    print(f"Resultados en {RESULTADOS} ({len(escribir_resultados(datos, planes=planes))} ficheros)")
    if "--abrir" in sys.argv:
        servir()
