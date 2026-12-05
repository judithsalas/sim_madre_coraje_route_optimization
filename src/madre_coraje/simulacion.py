"""Gemelo digital de la red y simulación de un año con cada política (pregunta 4).

Para comparar políticas hace falta un mundo en el que probarlas. El gemelo genera
lo que se deposita cada día en cada contenedor con todo lo que se sabe de la red:
  - la estacionalidad, la tendencia y el fin de semana aprendidos del histórico;
  - el ritmo de cada contenedor, fundiendo lo que dice el histórico con lo que
    miden los sensores, cada fuente pesada por su precisión.
Usar los sensores aquí no rompe la regla del escenario 2: el gemelo es el árbitro,
no el algoritmo. Cada política sigue viendo solo lo que le corresponde.

Políticas:
  - rutas fijas: el calendario actual por sectores (cada 14 o 28 días);
  - sin sensores: calendario dinámico decidiendo con el modelo de llenado, que se
    reajusta cada cuatro semanas con las recogidas que la propia política genera;
  - con sensores: calendario dinámico decidiendo con lecturas ruidosas del nivel;
  - híbrido: sensores solo en los contenedores que se indiquen.

Todas se enfrentan a los mismos depósitos (misma semilla), así que las diferencias
entre ellas no dependen de la suerte. Las rutas se calculan con la heurística:
es rápida y trata igual a todas las políticas.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd

from .config import FECHA_PLAN, PARAMS, RAIZ, SENSORES, Parametros
from .datos import DESBORDADO, Datos
from .estimacion import (
    VENTANA_RITMO_DIAS,
    _ritmo_de_lecturas,
    dias_hasta_siguiente_ruta,
    estado_de_lecturas,
    estado_del_modelo,
    estimar,
    proyeccion_del_modelo,
)
from .llenado import BANDAS, ModeloLlenado, ajustar
from .rutas import admitir, evaluar, ruta_heuristica, ruta_voraz
from .seleccion import clasificar

FIJAS, SIN_SENSORES, CON_SENSORES, HIBRIDO = "rutas fijas", "sin sensores", "con sensores", "híbrido"
CADENCIA_FIJA = {"TEX": 14, "ACE": 28}  # días entre visitas del calendario actual
ERROR_BASCULA = 0.02  # desviación relativa del peso anotado (medida en el histórico)
LECTURAS_PERDIDAS = 0.02  # fracción de lecturas diarias que no llega (enunciado)
REAJUSTE_DIAS = 28  # cada cuánto se reajusta el modelo de llenado con las recogidas nuevas
POLITICAS = (FIJAS, SIN_SENSORES, CON_SENSORES, HIBRIDO)
RESULTADOS = RAIZ / "data" / "processed" / "simulacion_anual.json"


# ----------------------------------------------------------------------------
# El gemelo
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Mundo:
    modelo: ModeloLlenado  # estacionalidad, tendencia y fin de semana
    ritmo_base: pd.Series  # kg/día de cada contenedor cuando el factor diario vale 1
    fecha_alta: pd.Series

    def depositos(self, inicio: pd.Timestamp, dias: int, rng: np.random.Generator) -> np.ndarray:
        """kg depositados cada día en cada contenedor: matriz [día, contenedor]."""
        fechas = pd.date_range(inicio, periods=dias, freq="D")
        c = self.modelo.contenedores
        factor = {g: self.modelo.factor_diario(g, fechas) for g in c["grupo"].unique()}
        media = np.column_stack(
            [self.ritmo_base[cid] * factor[g] for cid, g in zip(c.index, c["grupo"])]
        )
        cv = np.array([self.modelo.c[self.modelo.tipos.index(t)] for t in c["tipo"]])
        forma = 1 / cv**2  # gamma de media `media` y coeficiente de variación `cv`
        kg = rng.gamma(forma, media / forma)
        kg[fechas.to_numpy()[:, None] < self.fecha_alta.to_numpy()[None, :]] = 0.0  # aún no instalado
        return kg


def construir_mundo(datos: Datos, fecha: pd.Timestamp = FECHA_PLAN, params: Parametros = PARAMS) -> Mundo:
    """El gemelo, con todo lo conocido hasta `fecha`."""
    modelo = ajustar(datos, fecha - pd.Timedelta(days=1))
    c = modelo.contenedores

    # Ritmo que miden los sensores en toda la ventana disponible, llevado a factor diario 1.
    dias = pd.date_range(datos.sensores["fecha"].min(), fecha, freq="D")
    sens = datos.sensores[datos.sensores["fecha"] <= fecha]
    lecturas = sens.pivot(index="fecha", columns="id", values="nivel_pct").reindex(index=dias, columns=c.index)
    hist = datos.historico[datos.historico["fecha"].isin(dias)]
    vaciado = pd.crosstab(hist["fecha"], hist["id"]).reindex(index=dias, columns=c.index, fill_value=0)
    ritmo_pct, sigma_pct = _ritmo_de_lecturas(
        lecturas.to_numpy(), vaciado.to_numpy() > 0, params.sigma_sensor_pct, lectura_tras_vaciado=True
    )
    factor_medio = c["grupo"].map({g: modelo.factor_diario(g, dias[:-1]).mean() for g in c["grupo"].unique()})
    with np.errstate(divide="ignore", invalid="ignore"):
        alpha_sensor = np.log(ritmo_pct * c["capacidad_kg"] / 100 / factor_medio)
        var_sensor = (sigma_pct / ritmo_pct) ** 2

    # Fusión de las dos fuentes, cada una pesada por su precisión. Donde el histórico
    # solo da una cota (contenedores que se desbordan siempre) manda el sensor.
    hay_sensor = np.isfinite(alpha_sensor) & np.isfinite(var_sensor) & (var_sensor > 0)
    peso_hist = 1 / c["var_alpha"]
    peso_sensor = pd.Series(np.where(hay_sensor, 1 / var_sensor, 0.0), index=c.index)
    alpha = (peso_hist * c["alpha"] + peso_sensor * alpha_sensor.where(hay_sensor, 0.0)) / (
        peso_hist + peso_sensor
    )
    return Mundo(modelo, np.exp(alpha), datos.contenedores["fecha_alta"])


# ----------------------------------------------------------------------------
# Simulación de una política
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Simulacion:
    politica: str
    dias: int
    resumen: pd.DataFrame  # una fila por residuo y TOTAL
    por_contenedor: pd.DataFrame  # visitas, desbordes y kg por contenedor
    visitas: pd.DataFrame  # las recogidas, con el formato del histórico


def simular(
    datos: Datos,
    mundo: Mundo,
    politica: str,
    sensorizados=(),
    inicio: pd.Timestamp = FECHA_PLAN,
    dias: int = 364,
    semilla: int = 0,
    params: Parametros = PARAMS,
) -> Simulacion:
    """Un periodo de operación con la política indicada. `sensorizados` solo cuenta en el híbrido."""
    cont = datos.contenedores
    ids, n = cont.index, len(cont)
    cap, tipo = cont["capacidad_kg"].to_numpy(), cont["tipo"].to_numpy()
    restringida = cont["restringida"].to_dict()
    km = datos.km
    rng_depositos, rng_sensor, rng_bascula = (np.random.default_rng([semilla, k]) for k in (1, 2, 3))
    depositos = mundo.depositos(inicio, dias, rng_depositos)

    if politica == CON_SENSORES:
        con_sensor = np.ones(n, bool)
    elif politica == HIBRIDO:
        con_sensor = ids.isin(list(sensorizados))
    else:
        con_sensor = np.zeros(n, bool)
    usa_modelo = politica in (SIN_SENSORES, HIBRIDO) and not con_sensor.all()

    # Estado real al empezar: lo que miden los sensores ese día.
    nivel = estimar(datos, SENSORES, inicio, params)["kg_hoy"].reindex(ids).to_numpy().copy()
    desbordado = nivel >= 0.98 * cap
    pasado = datos.historico[datos.historico["fecha"] < inicio]
    ultima = pasado.groupby("id")["fecha"].max().reindex(ids).fillna(cont["fecha_alta"])
    proxima_fija = _calendario_fijo(pasado, cont, inicio)

    # Lecturas: las reales de las cuatro semanas previas y, desde hoy, las simuladas.
    previo = VENTANA_RITMO_DIAS
    antes = pd.date_range(inicio - pd.Timedelta(days=previo), periods=previo, freq="D")
    sens = datos.sensores[datos.sensores["fecha"].isin(antes)]
    lecturas = np.full((previo + dias, n), np.nan)
    lecturas[:previo] = sens.pivot(index="fecha", columns="id", values="nivel_pct").reindex(index=antes, columns=ids)
    vaciado = np.zeros((previo + dias, n), bool)
    # En los datos la lectura del día de recogida es posterior al vaciado; en la simulación
    # es anterior. Equivale a anotar ese vaciado un día antes.
    reales = pasado[pasado["fecha"].isin(antes[1:])]
    vaciado[(reales["fecha"] - antes[0]).dt.days.to_numpy() - 1, ids.get_indexer(reales["id"])] = True

    registro: list[dict] = []
    cuenta = {t: dict.fromkeys(("dias_ruta", "viajes", "km", "horas", "jornadas_excedidas"), 0.0) for t in params.residuos}
    desbordes, perdido = np.zeros(n), np.zeros(n)
    # Con sensores, el modelo solo aporta la forma de la proyección: basta el del primer día.
    modelo = None if politica == FIJAS else mundo.modelo

    for t in range(dias):
        fecha = inicio + pd.Timedelta(days=t)
        fila = previo + t
        # Lectura de las 06:00, antes de que salga ningún vehículo.
        lectura = np.clip(100 * nivel / cap + rng_sensor.normal(0, params.sigma_sensor_pct, n), 0, 100)
        lectura[rng_sensor.random(n) < LECTURAS_PERDIDAS] = np.nan
        lecturas[fila] = lectura

        if usa_modelo and t % REAJUSTE_DIAS == 0:
            visto = pd.concat([datos.historico, pd.DataFrame(registro)]) if registro else datos.historico
            modelo = ajustar(replace(datos, historico=visto), fecha - pd.Timedelta(days=1))

        for codigo, residuo in params.residuos.items():
            de_tipo = np.flatnonzero(tipo == codigo)
            kg_real = dict(zip(ids[de_tipo], nivel[de_tipo]))
            if politica == FIJAS:
                tocan = [i for i in de_tipo if proxima_fija[i] == fecha]
                if not tocan:
                    continue
                proxima_fija[tocan] = fecha + pd.Timedelta(days=CADENCIA_FIJA[codigo])
                secuencias, _ = ruta_voraz(ids[tocan], kg_real, restringida, km, residuo, params)
            else:
                if fecha.weekday() not in residuo.dias_ruta:
                    continue
                h = dias_hasta_siguiente_ruta(fecha, residuo.dias_ruta)
                partes = []
                sensores_tipo, modelo_tipo = de_tipo[con_sensor[de_tipo]], de_tipo[~con_sensor[de_tipo]]
                if len(sensores_tipo):
                    ventana = slice(fila - VENTANA_RITMO_DIAS, fila + 1)
                    sub = cont.iloc[sensores_tipo]
                    est = estado_de_lecturas(
                        lecturas[ventana][:, sensores_tipo], vaciado[ventana][:, sensores_tipo],
                        cap[sensores_tipo], tipo[sensores_tipo], np.full(len(sensores_tipo), h),
                        params.sigma_sensor_pct, lectura_tras_vaciado=False,
                        proyeccion=proyeccion_del_modelo(modelo, sub, fecha, pd.Series(h, index=sub.index)),
                    )  # fmt: skip
                    est.index = ids[sensores_tipo]
                    partes.append(est)
                if len(modelo_tipo):
                    sub = cont.iloc[modelo_tipo]
                    partes.append(estado_del_modelo(modelo, sub, ultima.iloc[modelo_tipo], fecha, pd.Series(h, index=sub.index)))
                estado = pd.concat(partes)
                estado["capacidad_kg"] = cont["capacidad_kg"]
                kg_previsto = estado["kg_hoy"].to_dict()
                por_urgencia, penalizacion = clasificar(estado, residuo, params)
                obligatorios, _ = admitir(por_urgencia, kg_previsto, restringida, km, residuo, params)
                secuencias = ruta_heuristica(obligatorios, penalizacion, kg_previsto, restringida, km, residuo, params).secuencias
            if not secuencias:
                continue

            # La ruta se planifica con lo previsto y se ejecuta con lo que hay de verdad.
            secuencias = _con_carga_real(secuencias, kg_real, residuo.capacidad_vehiculo_kg)
            viajes = evaluar(secuencias, kg_real, km, residuo, params)
            c = cuenta[codigo]
            c["dias_ruta"] += 1
            c["viajes"] += len(viajes)
            c["km"] += sum(v.km for v in viajes)
            c["horas"] += (viajes[-1].fin_min - params.inicio_jornada_min) / 60
            c["jornadas_excedidas"] += viajes[-1].fin_min > params.fin_jornada_min + 1e-6
            for cid in (cid for viaje in secuencias for cid in viaje):
                i = ids.get_loc(cid)
                lleno = nivel[i] / cap[i]
                estado_obs = DESBORDADO if desbordado[i] else next(e for e, (_, hi) in BANDAS.items() if lleno < hi or hi == 1.0)
                registro.append(
                    {
                        "fecha": fecha, "id": cid, "tipo": codigo,
                        "kg_recogidos": nivel[i] * (1 + rng_bascula.normal(0, ERROR_BASCULA)),
                        "estado_observado": estado_obs,
                        "dias_desde_ultima": (fecha - ultima.iloc[i]).days,
                    }
                )  # fmt: skip
                desbordes[i] += desbordado[i]
                nivel[i], desbordado[i] = 0.0, False
                ultima.iloc[i] = fecha
                vaciado[fila, i] = True

        # Lo que cae hoy. Lo que no cabe se pierde.
        nivel += depositos[t]
        exceso = np.maximum(nivel - cap, 0)
        perdido += exceso
        desbordado |= exceso > 0
        nivel -= exceso

    desbordes += desbordado  # los que acaban el periodo desbordados también cuentan
    visitas = pd.DataFrame(registro, columns=["fecha", "id", "tipo", "kg_recogidos", "estado_observado", "dias_desde_ultima"])
    por_contenedor = pd.DataFrame(
        {
            "tipo": tipo,
            "con_sensor": con_sensor,
            "visitas": visitas.groupby("id").size().reindex(ids, fill_value=0),
            "desbordes": desbordes,
            "kg_recogidos": visitas.groupby("id")["kg_recogidos"].sum().reindex(ids, fill_value=0.0),
            "kg_perdidos": perdido,
        },
        index=ids,
    )
    return Simulacion(politica, dias, _resumen(por_contenedor, cuenta, dias, params), por_contenedor, visitas)


def _calendario_fijo(pasado: pd.DataFrame, cont: pd.DataFrame, inicio: pd.Timestamp) -> np.ndarray:
    """Próxima visita de cada contenedor si siguen las rutas fijas: la última de su sector más la cadencia."""
    ultima_sector = pasado.join(cont["sector_actual"], on="id").groupby("sector_actual")["fecha"].max()
    proxima = cont["sector_actual"].map(ultima_sector) + pd.to_timedelta(cont["tipo"].map(CADENCIA_FIJA), unit="D")
    cadencia = pd.to_timedelta(cont["tipo"].map(CADENCIA_FIJA), unit="D")
    while (proxima < inicio).any():
        proxima = proxima.where(proxima >= inicio, proxima + cadencia)
    return np.array(list(proxima), dtype=object)


def _con_carga_real(secuencias: list[list[str]], kg: dict[str, float], capacidad: float) -> list[list[str]]:
    """Si la carga real no cabe, el conductor vuelve a la base antes de la parada que desborda el vehículo."""
    resultado = []
    for viaje in secuencias:
        actual, carga = [], 0.0
        for c in viaje:
            if actual and carga + kg[c] > capacidad:
                resultado.append(actual)
                actual, carga = [], 0.0
            actual.append(c)
            carga += kg[c]
        resultado.append(actual)
    return resultado


def _resumen(por_contenedor: pd.DataFrame, cuenta: dict, dias: int, params: Parametros) -> pd.DataFrame:
    filas = {}
    for codigo, residuo in params.residuos.items():
        pc, c = por_contenedor[por_contenedor["tipo"] == codigo], cuenta[codigo]
        coste_km = c["km"] * residuo.coste_km
        coste_conductor = c["horas"] * params.coste_conductor_hora
        sensores = int(pc["con_sensor"].sum())
        filas[codigo] = {
            "dias_ruta": c["dias_ruta"],
            "viajes": c["viajes"],
            "visitas": pc["visitas"].sum(),
            "km": c["km"],
            "horas": c["horas"],
            "jornadas_excedidas": c["jornadas_excedidas"],
            "coste_ruta": coste_km + coste_conductor,
            "desbordes": pc["desbordes"].sum(),
            "coste_desbordes": pc["desbordes"].sum() * residuo.coste_desborde,
            "kg_recogidos": pc["kg_recogidos"].sum(),
            "kg_perdidos": pc["kg_perdidos"].sum(),
            "sensores": sensores,
            "coste_sensores": sensores * params.coste_anual_sensor * dias / 365,
        }
    resumen = pd.DataFrame(filas).T
    resumen.loc["TOTAL"] = resumen.sum()
    resumen["coste_total"] = resumen[["coste_ruta", "coste_desbordes", "coste_sensores"]].sum(axis=1)
    return resumen.rename_axis("tipo")


# ----------------------------------------------------------------------------
# ¿Se parece el gemelo a la realidad?
# ----------------------------------------------------------------------------


def reproducir_historico(datos: Datos, mundo: Mundo, semilla: int = 0) -> pd.DataFrame:
    """Repite en el gemelo las visitas reales del histórico y compara lo que encuentra.

    Mismas fechas y mismos contenedores que el histórico, desde el vaciado general del
    1-nov-2024. Si el gemelo se parece a la realidad, el % de visitas desbordadas y casi
    vacías y los kg recogidos deben salir parecidos a los reales. Una fila por año y residuo.
    """
    cont, hist = datos.contenedores, datos.historico
    ids = cont.index
    cap = cont["capacidad_kg"].to_numpy()
    inicio = (hist["fecha"] - pd.to_timedelta(hist["dias_desde_ultima"], unit="D")).min()
    dias = (hist["fecha"].max() - inicio).days + 1
    depositos = mundo.depositos(inicio, dias, np.random.default_rng([semilla, 1]))
    toca = hist.assign(dia=(hist["fecha"] - inicio).dt.days, pos=ids.get_indexer(hist["id"])).groupby("dia")["pos"].agg(list)

    nivel, desbordado = np.zeros(len(ids)), np.zeros(len(ids), bool)
    simulado = []
    for t in range(dias):
        for i in toca.get(t, ()):
            lleno = nivel[i] / cap[i]
            estado = DESBORDADO if desbordado[i] else next(e for e, (_, hi) in BANDAS.items() if lleno < hi or hi == 1.0)
            simulado.append((inicio + pd.Timedelta(days=t), ids[i], nivel[i], estado))
            nivel[i], desbordado[i] = 0.0, False
        nivel += depositos[t]
        exceso = np.maximum(nivel - cap, 0)
        desbordado |= exceso > 0
        nivel -= exceso
    sim = pd.DataFrame(simulado, columns=["fecha", "id", "kg", "estado"])

    def indicadores(df, kg, estado):
        g = df.assign(anio=df["fecha"].dt.year, tipo=df["id"].str[:3]).groupby(["anio", "tipo"])
        return pd.DataFrame(
            {
                "visitas": g.size(),
                "pct_desbordado": 100 * g[estado].agg(lambda e: (e == DESBORDADO).mean()),
                "pct_casi_vacio": 100 * g[estado].agg(lambda e: (e == "casi vacío").mean()),
                "kg_por_visita": g[kg].mean(),
            }
        )

    real = indicadores(hist, "kg_recogidos", "estado_observado")
    gemelo = indicadores(sim, "kg", "estado")
    visitas = real.pop("visitas")
    return pd.concat([visitas, real.add_suffix("_real"), gemelo.drop(columns="visitas").add_suffix("_gemelo")], axis=1)


# ----------------------------------------------------------------------------
# El experimento: un año con cada política y el valor del sensor en cada contenedor
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Experimento:
    dias: int
    semillas: tuple[int, ...]
    resumen: pd.DataFrame  # índice (política, tipo); medias de las semillas
    por_contenedor: pd.DataFrame  # índice id; visitas y desbordes con y sin sensor, y valor del sensor
    coste_visita: pd.Series  # € que cuesta una visita más, por residuo (implícito en la simulación)
    gemelo: pd.DataFrame  # el histórico real frente a su repetición en el gemelo
    clave: dict  # parámetros con los que se calculó

    @property
    def sensorizados(self) -> list[str]:
        """Contenedores del híbrido: aquellos donde el sensor ahorra más de lo que cuesta."""
        return self.por_contenedor.index[self.por_contenedor["en_hibrido"]].tolist()


def valor_del_sensor(sin: pd.DataFrame, con: pd.DataFrame, resumen: pd.DataFrame, params: Parametros = PARAMS):
    """(tabla por contenedor, € por visita) a partir de los resultados medios sin y con sensores.

    Valor del sensor en un contenedor = lo que ahorra al año: las visitas que evita, al
    precio de una visita, más los desbordes que evita, al precio de un desborde. Puede
    ser negativo. El precio de una visita es el implícito en la simulación (diferencia de
    coste de ruta entre las dos políticas dividida por la diferencia de visitas), de modo
    que la suma de los valores coincide con el ahorro total de operación.
    """
    tabla = pd.DataFrame(
        {
            "tipo": sin["tipo"],
            "visitas_sin": sin["visitas"], "visitas_con": con["visitas"],
            "desbordes_sin": sin["desbordes"], "desbordes_con": con["desbordes"],
        }
    )  # fmt: skip
    coste_visita = {}
    for codigo, residuo in params.residuos.items():
        r_sin, r_con = resumen.loc[(SIN_SENSORES, codigo)], resumen.loc[(CON_SENSORES, codigo)]
        visitas = r_sin["visitas"] - r_con["visitas"]
        minimo = residuo.min_vaciado * params.coste_conductor_hora / 60  # una visita cuesta al menos el vaciado
        implicito = (r_sin["coste_ruta"] - r_con["coste_ruta"]) / visitas if abs(visitas) > 1 else minimo
        coste_visita[codigo] = max(implicito, minimo)
    precio_visita = tabla["tipo"].map(coste_visita)
    precio_desborde = tabla["tipo"].map({c: r.coste_desborde for c, r in params.residuos.items()})
    tabla["valor_sensor"] = (
        (tabla["visitas_sin"] - tabla["visitas_con"]) * precio_visita
        + (tabla["desbordes_sin"] - tabla["desbordes_con"]) * precio_desborde
    )
    return tabla, pd.Series(coste_visita)


def ejecutar_experimento(
    datos: Datos, semillas=tuple(range(8)), dias: int = 364, params: Parametros = PARAMS
) -> Experimento:
    """Simula el periodo con cada política para varias semillas y promedia."""
    mundo = construir_mundo(datos, params=params)

    def media(politica, sensorizados=()):
        sims = [simular(datos, mundo, politica, sensorizados, dias=dias, semilla=k, params=params) for k in semillas]
        numericas = [c for c in sims[0].por_contenedor.columns if c not in ("tipo", "con_sensor")]
        por_contenedor = sims[0].por_contenedor.copy()
        por_contenedor[numericas] = sum(sim.por_contenedor[numericas] for sim in sims) / len(sims)
        return sum(sim.resumen for sim in sims) / len(sims), por_contenedor

    resumenes, contenedores = {}, {}
    for politica in (FIJAS, SIN_SENSORES, CON_SENSORES):
        resumenes[politica], contenedores[politica] = media(politica)
    resumen = pd.concat(resumenes, names=["politica", "tipo"])

    tabla, coste_visita = valor_del_sensor(contenedores[SIN_SENSORES], contenedores[CON_SENSORES], resumen, params)
    tabla["en_hibrido"] = tabla["valor_sensor"] > params.coste_anual_sensor * dias / 365
    resumenes[HIBRIDO], _ = media(HIBRIDO, tabla.index[tabla["en_hibrido"]])
    resumen = pd.concat(resumenes, names=["politica", "tipo"])

    tabla = tabla.join(datos.contenedores[["barrio", "ubicacion"]])
    return Experimento(
        dias, tuple(semillas), resumen, tabla, coste_visita, reproducir_historico(datos, mundo), _clave(params)
    )


def curva_de_sensores(exp: Experimento, coste_anual_sensor: float) -> pd.DataFrame:
    """Beneficio neto de sensorizar los k contenedores más valiosos, para k = 0 … todos.

    Índice = k. `id` es el contenedor que entra en el paso k. El beneficio suma los valores
    individuales, así que es una aproximación: ignora que un sensor cambia la ruta de los demás.
    """
    orden = exp.por_contenedor.sort_values("valor_sensor", ascending=False)
    k = np.arange(len(orden) + 1)
    ahorro = np.r_[0.0, orden["valor_sensor"].cumsum().to_numpy()]
    coste = k * coste_anual_sensor * exp.dias / 365
    return pd.DataFrame(
        {"id": ["", *orden.index], "ahorro": ahorro, "coste_sensores": coste, "beneficio_neto": ahorro - coste},
        index=pd.Index(k, name="sensores"),
    )


def _clave(params: Parametros) -> dict:
    """Lo que, si cambia, invalida unos resultados guardados."""
    return json.loads(json.dumps(asdict(params), default=str))


def guardar(exp: Experimento, ruta: Path = RESULTADOS) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    contenido = {
        "dias": exp.dias,
        "semillas": list(exp.semillas),
        "clave": exp.clave,
        "resumen": exp.resumen.reset_index().to_json(orient="records"),
        "por_contenedor": exp.por_contenedor.reset_index().to_json(orient="records"),
        "coste_visita": exp.coste_visita.to_dict(),
        "gemelo": exp.gemelo.reset_index().to_json(orient="records"),
    }
    ruta.write_text(json.dumps(contenido, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def cargar_guardado(params: Parametros = PARAMS, ruta: Path = RESULTADOS) -> Experimento | None:
    """Los resultados guardados, o None si no existen o se calcularon con otros parámetros."""
    if not ruta.exists():
        return None
    c = json.loads(ruta.read_text(encoding="utf-8"))
    if c["clave"] != _clave(params):
        return None
    tabla = lambda nombre, indice: pd.read_json(StringIO(c[nombre]), orient="records").set_index(indice)  # noqa: E731
    return Experimento(
        c["dias"], tuple(c["semillas"]), tabla("resumen", ["politica", "tipo"]), tabla("por_contenedor", "id"),
        pd.Series(c["coste_visita"]), tabla("gemelo", ["anio", "tipo"]), c["clave"],
    )  # fmt: skip


def experimento(datos: Datos, params: Parametros = PARAMS) -> Experimento:
    """Los resultados guardados si valen; si no, los calcula (tarda alrededor de un minuto)."""
    return cargar_guardado(params) or ejecutar_experimento(datos, params=params)


if __name__ == "__main__":
    from .datos import cargar

    resultado = ejecutar_experimento(cargar())
    guardar(resultado)
    print(f"Guardado en {RESULTADOS}")
    print(resultado.resumen.xs("TOTAL", level="tipo").round(0).T.to_string())
