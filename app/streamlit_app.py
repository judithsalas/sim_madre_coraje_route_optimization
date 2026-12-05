"""Front del caso: plan del día (mapa, indicadores y hoja de ruta) y diagnóstico.

Se lanza con `make run`. Solo pinta: toda la lógica está en el paquete `madre_coraje`.
"""

from __future__ import annotations

import altair as alt
import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

from madre_coraje.config import ESCENARIOS, FECHA_PLAN, HISTORICO, PARAMS, SENSORES
from madre_coraje.datos import cargar
from madre_coraje.diagnostico import diagnostico, estados_por_contenedor
from madre_coraje.llenado import ModeloLlenado, ajustar
from madre_coraje.planificador import APLAZADO, RECOGER, PlanDia, planificar_dia
from madre_coraje.rutas import coste_medio_parada, hora, violaciones
from madre_coraje.simulacion import (
    CON_SENSORES,
    FIJAS,
    HIBRIDO,
    SIN_SENSORES,
    cargar_guardado,
    curva_de_sensores,
)
from madre_coraje.validacion import (
    CORTE,
    MODELO,
    REFERENCIA,
    curva_de_riesgo,
    error_frente_a_sensores,
    validar,
)

# Colores de estado para el nivel de llenado: (desde %, etiqueta, relleno, texto encima).
BLANCO, TINTA = [255, 255, 255], [11, 11, 11]
NIVELES = [
    (95, "Lleno (95 % o más)", [208, 59, 59], BLANCO),
    (80, "Alto (80–95 %)", [236, 131, 90], BLANCO),
    (50, "Medio (50–80 %)", [250, 178, 25], TINTA),
    (0, "Bajo (menos del 50 %)", [12, 163, 12], BLANCO),
]
# Un color por viaje, siempre en este orden.
VIAJES = [
    [42, 120, 214], [235, 104, 52], [27, 175, 122], [237, 161, 0],
    [232, 123, 164], [0, 131, 0], [98, 80, 214], [227, 73, 72],
]  # fmt: skip
AZUL, NARANJA, GRIS = "#2a78d6", "#eb6834", "#898781"

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]  # fmt: skip


def num(x: float, decimales: int = 0) -> str:
    """Número con formato español: 1.234,5."""
    return f"{x:,.{decimales}f}".replace(",", "§").replace(".", ",").replace("§", ".")


def fecha_larga(f: pd.Timestamp) -> str:
    return f"{DIAS[f.weekday()]} {f.day} de {MESES[f.month - 1]} de {f.year}"


def banda(nivel_pct: float) -> tuple[str, list[int], list[int]]:
    return next((etq, color, texto) for desde, etq, color, texto in NIVELES if nivel_pct >= desde)


def color_viaje(numero: int) -> list[int]:
    return VIAJES[min(numero, len(VIAJES)) - 1]


def css(rgb: list[int]) -> str:
    return f"rgb({rgb[0]},{rgb[1]},{rgb[2]})"


@st.cache_resource
def datos():
    return cargar()


@st.cache_resource
def plan_del_dia(escenario: str, tipo: str) -> PlanDia:
    return planificar_dia(datos(), escenario, tipo)


@st.cache_resource
def validacion():
    return validar(datos())


@st.cache_resource
def modelo_del_plan() -> ModeloLlenado:
    """El modelo con el que se planifica: ajustado con todo lo anterior al día del plan."""
    return ajustar(datos(), FECHA_PLAN - pd.Timedelta(days=1))


@st.cache_resource
def simulacion_anual():
    """Resultados guardados de la simulación anual (None si no están calculados)."""
    return cargar_guardado()


@st.cache_resource
def contraste_con_sensores() -> pd.DataFrame:
    return error_frente_a_sensores(datos())


# ----------------------------------------------------------------------------
# Plan del día
# ----------------------------------------------------------------------------


def indicadores(plan: PlanDia) -> None:
    i = plan.indicadores
    c = st.columns(6)
    c[0].metric(
        "Contenedores",
        num(i["contenedores"]),
        help=f"{i['viajes']} viaje(s). Recogidos de paso: {i['de_paso']}. "
        f"Aplazados por falta de hueco: {i['aplazados']}.",
    )
    c[1].metric("Kg a recoger", num(i["kg"]))
    c[2].metric("Km", num(i["km"], 1))
    c[3].metric("Hora de fin", hora(i["fin_min"]) if plan.viajes else "—", help="Ya descargado en la base.")
    c[4].metric(
        "Coste de la ruta",
        f"{num(i['coste_ruta'], 2)} €",
        help=f"Kilómetros: {num(i['coste_km'], 2)} €. Conductor: {num(i['coste_conductor'], 2)} €.",
    )
    c[5].metric(
        "Desbordes esperados",
        num(i["desbordes_esperados"], 1),
        help="Entre los contenedores que hoy no se recogen, antes de la siguiente ruta. "
        f"Coste esperado: {num(i['coste_desbordes'], 2)} €.",
    )


def encuadre(lon: pd.Series, lat: pd.Series, ancho_px: int = 540, alto_px: int = 440) -> pdk.ViewState:
    """Vista que encaja todos los puntos en un mapa de, como mínimo, ancho_px × alto_px."""
    y = np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))  # proyección de Mercator
    mundo = 512  # píxeles del mundo entero a zoom 0
    zoom = min(
        np.log2(ancho_px * 360 / (mundo * (lon.max() - lon.min()))),
        np.log2(alto_px * 2 * np.pi / (mundo * (y.max() - y.min()))),
    )
    lat_centro = np.degrees(2 * np.arctan(np.exp((y.max() + y.min()) / 2)) - np.pi / 2)
    return pdk.ViewState(
        longitude=float((lon.max() + lon.min()) / 2), latitude=float(lat_centro), zoom=float(zoom)
    )


def mapa(plan: PlanDia, base: pd.Series) -> pdk.Deck:
    paradas = {
        p.id: (orden, v.numero, p.llegada_min)
        for orden, (v, p) in enumerate(((v, p) for v in plan.viajes for p in v.paradas), start=1)
    }

    filas = []
    for cid, c in plan.estado.iterrows():
        etiqueta, relleno, texto = banda(c["nivel_pct"])
        en_ruta = cid in paradas
        if en_ruta:
            orden, viaje, llegada = paradas[cid]
            hoy = f"parada {orden} (viaje {viaje}), llegada {hora(llegada)} · {c['motivo']}"
        elif c["accion"] == APLAZADO:
            hoy = "aplazado, no cabe en la jornada"
        else:
            hoy = "esperar a la siguiente ruta"
        filas.append(
            {
                "lon": c["lon"],
                "lat": c["lat"],
                "relleno": relleno,
                "radio": 11 if en_ruta else 6,
                "orden": str(paradas[cid][0]) if en_ruta else "",
                "color_texto": texto,
                "en_ruta": en_ruta,
                "titulo": f"{cid} · {c['barrio']} ({c['ubicacion']})",
                "l1": f"Nivel {num(c['nivel_pct'])} % · {num(c['kg_hoy'])} kg · {etiqueta.split(' (')[0]}",
                "l2": f"Riesgo de desborde: {num(100 * c['p_desborde'])} %",
                "l3": f"Hoy: {hoy}",
            }
        )
    # Las paradas se pintan las últimas para que queden encima.
    puntos = pd.DataFrame(filas).sort_values("en_ruta")

    origen = [base["lon"], base["lat"]]
    e = plan.estado
    rutas = pd.DataFrame(
        [
            {
                "camino": [origen, *([e.at[i, "lon"], e.at[i, "lat"]] for i in v.ids), origen],
                "color": color_viaje(v.numero),
                "titulo": f"Viaje {v.numero}",
                "l1": f"{len(v.paradas)} paradas · {num(v.kg)} kg · {num(v.km, 1)} km",
                "l2": f"{hora(v.salida_min)} – {hora(v.fin_min)}, ya descargado",
                "l3": "",
            }
            for v in plan.viajes
        ],
        columns=["camino", "color", "titulo", "l1", "l2", "l3"],
    )
    sede = pd.DataFrame(
        [
            {
                "lon": base["lon"], "lat": base["lat"], "texto": "Base",
                "titulo": "Base · Guadalcacín", "l1": "Salida y descarga de todos los viajes",
                "l2": "", "l3": "",
            }
        ]  # fmt: skip
    )

    capas = [
        pdk.Layer(
            "PathLayer", rutas, get_path="camino", get_color="color",
            width_units="'pixels'", get_width=3, cap_rounded=True, joint_rounded=True, pickable=True,
        ),
        pdk.Layer(
            "ScatterplotLayer", puntos, get_position=["lon", "lat"], get_fill_color="relleno",
            radius_units="'pixels'", get_radius="radio",
            stroked=True, get_line_color=BLANCO, line_width_units="'pixels'", get_line_width=2,
            pickable=True,
        ),
        pdk.Layer(
            "TextLayer", puntos[puntos["en_ruta"]], get_position=["lon", "lat"], get_text="orden",
            get_color="color_texto", get_size=12, font_weight=700,
            get_text_anchor="'middle'", get_alignment_baseline="'center'",
        ),
        pdk.Layer(
            "ScatterplotLayer", sede, get_position=["lon", "lat"], get_fill_color=TINTA,
            radius_units="'pixels'", get_radius=8,
            stroked=True, get_line_color=BLANCO, line_width_units="'pixels'", get_line_width=2,
            pickable=True,
        ),
        pdk.Layer(
            "TextLayer", sede, get_position=["lon", "lat"], get_text="texto", get_color=TINTA,
            get_size=13, font_weight=700, get_text_anchor="'start'", get_pixel_offset=[12, 0],
        ),
    ]  # fmt: skip

    todos = pd.concat([puntos[["lon", "lat"]], sede[["lon", "lat"]]])
    return pdk.Deck(
        layers=capas,
        initial_view_state=encuadre(todos["lon"], todos["lat"]),
        map_style="light",
        # pydeck escapa el HTML de los campos: la estructura va en la plantilla.
        tooltip={
            "html": "<div><b>{titulo}</b></div><div>{l1}</div><div>{l2}</div><div>{l3}</div>",
            "style": {"fontSize": "13px"},
        },
    )


def leyenda(plan: PlanDia) -> None:
    punto = (
        '<span style="display:inline-block;width:10px;height:10px;border-radius:50%;'
        'background:{color};margin-right:6px"></span>{texto}'
    )
    linea = (
        '<span style="display:inline-block;width:16px;height:3px;border-radius:2px;'
        'background:{color};margin-right:6px;vertical-align:middle"></span>{texto}'
    )
    partes = [punto.format(color=css(color), texto=etq) for _, etq, color, _ in reversed(NIVELES)]
    partes += [
        linea.format(color=css(color_viaje(v.numero)), texto=f"Viaje {v.numero}") for v in plan.viajes
    ]
    separador = '<span style="margin-right:18px"></span>'
    st.markdown(
        f'<div style="font-size:0.85rem">{separador.join(partes)}</div>', unsafe_allow_html=True
    )
    st.caption("Los puntos grandes y numerados son las paradas de hoy, en orden de visita.")


def pestana_plan(d, escenario: str, tipo: str) -> None:
    plan = plan_del_dia(escenario, tipo)
    residuo = plan.residuo

    fallos = violaciones(plan.viajes, plan.estado["restringida"].to_dict(), residuo)
    if fallos:
        st.error("El plan incumple restricciones: " + "; ".join(fallos))

    indicadores(plan)
    notas = []
    gap = plan.indicadores["gap_pct"]
    if plan.viajes and gap == 0:
        notas.append("Ruta óptima demostrada.")
    elif plan.viajes and gap > 0:
        notas.append(f"Mejor ruta encontrada: a menos de un {num(gap, 1)} % de la óptima.")
    elif plan.viajes:
        notas.append("Ruta heurística: no se ha comprobado si es la óptima.")
    de_paso = plan.indicadores["de_paso"]
    if de_paso:
        cuantos = "1 contenedor se recoge" if de_paso == 1 else f"{de_paso} contenedores se recogen"
        notas.append(f"{cuantos} de paso: desviarse cuesta menos que su desborde esperado.")
    if escenario == HISTORICO:
        notas.append(
            "Niveles estimados por el modelo de llenado, solo con el histórico de recogidas; "
            "los desbordes esperados son los que prevé ese mismo modelo."
        )
    if notas:
        st.caption(" ".join(notas))

    izquierda, derecha = st.columns([5, 4], gap="large")
    with izquierda:
        st.pydeck_chart(mapa(plan, d.base), height=560)
        leyenda(plan)

    with derecha:
        st.subheader(f"Hoja de ruta · {residuo.vehiculo.lower()} de {residuo.nombre.lower()}")
        hoja = plan.hoja_de_ruta()
        en_ruta = hoja[hoja["accion"] == RECOGER]
        if en_ruta.empty:
            st.info("Hoy no hace falta recoger ningún contenedor.")
        else:
            st.dataframe(
                # Ubicación y nivel van en el CSV; aquí se quitan para que la tabla quepa sin desplazarla.
                en_ruta.drop(columns=["accion", "ubicacion", "nivel_pct"]),
                hide_index=True,
                height=min(38 + 35 * len(en_ruta), 420),
                column_config={
                    "orden": st.column_config.NumberColumn("Orden", width=50),
                    "viaje": st.column_config.NumberColumn("Viaje", width=50),
                    "contenedor": st.column_config.TextColumn("Contenedor", width=80),
                    "barrio": "Barrio",
                    "hora_llegada": st.column_config.TextColumn("Llegada", width=65),
                    "kg_esperados": st.column_config.NumberColumn("Kg", format="%.0f", width=50),
                    "motivo": st.column_config.TextColumn(
                        "Motivo", width=95, help="Riesgo alto: obligatorio. De paso: opcional que compensa."
                    ),
                },
            )
        aplazados = hoja[hoja["accion"] == APLAZADO]
        if not aplazados.empty:
            st.warning(
                "Aplazados a la siguiente ruta (los menos urgentes): "
                + ", ".join(f"{r.contenedor} ({r.barrio})" for r in aplazados.itertuples())
            )
        st.download_button(
            "Descargar hoja de ruta (CSV)",
            hoja.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"hoja_ruta_{tipo}_{plan.fecha:%Y%m%d}_{escenario}.csv",
            mime="text/csv",
            disabled=hoja.empty,
        )

    with st.expander(f"Todos los contenedores de {residuo.nombre.lower()} ({len(plan.estado)})"):
        tabla = plan.estado.sort_values("p_desborde", ascending=False).reset_index()
        tabla["p_desborde"] = 100 * tabla["p_desborde"]
        st.dataframe(
            tabla[
                ["id", "barrio", "ubicacion", "nivel_pct", "kg_hoy", "ritmo", "p_desborde", "accion", "motivo", "fuente"]
            ],
            hide_index=True,
            column_config={
                "id": "Contenedor",
                "barrio": "Barrio",
                "ubicacion": "Ubicación",
                "nivel_pct": st.column_config.NumberColumn("Nivel", format="%.0f %%"),
                "kg_hoy": st.column_config.NumberColumn("Kg hoy", format="%.0f"),
                "ritmo": st.column_config.NumberColumn("Kg/día", format="%.1f"),
                "p_desborde": st.column_config.NumberColumn("Riesgo de desborde", format="%.0f %%"),
                "accion": "Hoy",
                "motivo": "Motivo",
                "fuente": "Fuente",
            },
        )


# ----------------------------------------------------------------------------
# Diagnóstico
# ----------------------------------------------------------------------------

FILAS_DIAGNOSTICO = [
    ("Visitas", "visitas", 0, ""),
    ("Días de ruta", "dias_de_ruta", 0, ""),
    ("Kg recogidos (con peso anotado)", "kg_registrados", 0, ""),
    ("Visitas sin peso", "visitas_sin_peso", 0, ""),
    ("Kg recogidos (estimando las visitas sin peso)", "kg_estimados", 0, ""),
    ("Visitas a contenedores casi vacíos", "pct_casi_vacio", 1, " %"),
    ("Visitas con desbordamiento", "pct_desbordado", 1, " %"),
    ("Km aproximados", "km", 0, ""),
    ("Horas de ruta", "horas", 0, ""),
    ("Coste de las rutas", "coste_ruta", 0, " €"),
    ("Coste de los desbordes", "coste_desbordes", 0, " €"),
    ("Coste de ruta por kg", "coste_ruta_por_kg", 3, " €/kg"),
    ("Coste por kg con desbordes", "coste_total_por_kg", 3, " €/kg"),
]


def pestana_diagnostico(d, tipo: str, anio: int = 2025) -> None:
    diag = diagnostico(d, anio)
    st.subheader(f"Rutas fijas en {anio}")
    st.table(
        pd.DataFrame(
            {
                PARAMS.residuos[t].nombre: [
                    num(diag.at[t, col], dec) + sufijo for _, col, dec, sufijo in FILAS_DIAGNOSTICO
                ]
                for t in ("TEX", "ACE")
            },
            index=[etq for etq, *_ in FILAS_DIAGNOSTICO],
        )
    )
    st.caption(
        "Km aproximados: cada día de ruta se reconstruye con la heurística del vecino más "
        "cercano sobre los contenedores visitados. Coste de ruta = kilómetros + horas de conductor."
    )

    residuo = PARAMS.residuos[tipo]
    cadencia = 14 if tipo == "TEX" else 28
    estados = estados_por_contenedor(d, anio)
    estados = estados[estados["tipo"] == tipo].sort_values("pct_desbordado", ascending=False)
    estados = estados.reset_index()

    mitad = int((estados["pct_desbordado"] > 50).sum())
    nunca = int((estados["pct_desbordado"] == 0).sum())
    st.subheader(
        f"{residuo.nombre}: {mitad} contenedores se desbordan en más de la mitad de sus "
        f"visitas y {nunca} no se desbordan nunca"
    )
    barras = (
        alt.Chart(estados)
        .mark_bar(color=AZUL, size=9, cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
        .encode(
            x=alt.X(
                "id:N",
                sort=None,
                title="Contenedores, del que más se desborda al que menos",
                axis=alt.Axis(labels=False, ticks=False),
            ),
            y=alt.Y(
                "pct_desbordado:Q",
                title="Visitas en las que estaba desbordado (%)",
                scale=alt.Scale(domain=[0, 100]),
            ),
            tooltip=[
                alt.Tooltip("id:N", title="Contenedor"),
                alt.Tooltip("barrio:N", title="Barrio"),
                alt.Tooltip("ubicacion:N", title="Ubicación"),
                alt.Tooltip("visitas:Q", title=f"Visitas en {anio}"),
                alt.Tooltip("pct_desbordado:Q", title="Desbordado (%)", format=".0f"),
                alt.Tooltip("pct_casi_vacio:Q", title="Casi vacío (%)", format=".0f"),
            ],
        )
    )
    st.altair_chart(barras.properties(height=340), use_container_width=True)
    st.caption(
        f"Todos se visitan cada {cadencia} días aunque se llenan a ritmos muy distintos: por eso "
        "la misma política produce a la vez desbordes y visitas a contenedores medio vacíos."
    )
    with st.expander("Ver los datos del gráfico"):
        st.dataframe(
            estados[["id", "barrio", "ubicacion", "visitas", "pct_desbordado", "pct_casi_vacio"]],
            hide_index=True,
            column_config={
                "id": "Contenedor",
                "barrio": "Barrio",
                "ubicacion": "Ubicación",
                "visitas": "Visitas",
                "pct_desbordado": st.column_config.NumberColumn("Desbordado", format="%.0f %%"),
                "pct_casi_vacio": st.column_config.NumberColumn("Casi vacío", format="%.0f %%"),
            },
        )


# ----------------------------------------------------------------------------
# Modelo de llenado (escenario 2)
# ----------------------------------------------------------------------------

FILAS_VALIDACION = [
    ("Recogidas posteriores al corte", "visitas", 0, ""),
    ("Error medio", "error_medio_kg", 1, " kg"),
    ("Sesgo (positivo = estima de más)", "sesgo_kg", 1, " kg"),
    ("Desbordes reales", "desbordes_reales", 0, ""),
    ("Desbordes anticipados", "anticipados", 0, ""),
    ("Desbordes no anticipados", "no_anticipados", 0, ""),
    ("Falsas alarmas", "falsas_alarmas", 0, ""),
    ("Desbordes que esperaba (suma de probabilidades)", "desbordes_esperados", 1, ""),
]
MESES_LARGOS = {
    "ene": "enero", "feb": "febrero", "mar": "marzo", "abr": "abril", "may": "mayo", "jun": "junio",
    "jul": "julio", "ago": "agosto", "sep": "septiembre", "oct": "octubre", "nov": "noviembre",
    "dic": "diciembre",
}  # fmt: skip


def pestana_modelo(tipo: str) -> None:
    visitas, resumen, _ = validacion()
    residuo = PARAMS.residuos[tipo]
    m, ref = resumen.loc[(MODELO, tipo)], resumen.loc[(REFERENCIA, tipo)]

    st.subheader(
        f"{residuo.nombre}: el modelo anticipa {num(m['anticipados'])} de los "
        f"{num(m['desbordes_reales'])} desbordes; el ritmo medio, {num(ref['anticipados'])}"
    )
    st.caption(
        f"Validación temporal: ajustado con las recogidas hasta el {CORTE:%d/%m/%Y} y probado "
        f"con las posteriores, sin volver a ajustar. Alarma = probabilidad de desborde de al "
        f"menos el {num(100 * PARAMS.riesgo_max)} %."
    )
    izquierda, derecha = st.columns([3, 2], gap="large")
    with izquierda:
        st.table(
            pd.DataFrame(
                {
                    "Modelo de llenado": [num(m[c], dec) + suf for _, c, dec, suf in FILAS_VALIDACION],
                    "Referencia (ritmo medio × días)": [
                        num(ref[c], dec) + suf for _, c, dec, suf in FILAS_VALIDACION
                    ],
                },
                index=[etq for etq, *_ in FILAS_VALIDACION],
            )
        )
    with derecha:
        st.markdown("**Si se acepta más o menos riesgo**")
        # Lo que cuesta una parada más, medido en las rutas del día de los dos escenarios.
        parada = float(
            np.nanmean(
                [
                    coste_medio_parada(plan.solucion.secuencias, d.km, residuo)
                    for plan in (plan_del_dia(SENSORES, tipo), plan_del_dia(HISTORICO, tipo))
                ]
            )
        )
        curva = curva_de_riesgo(
            visitas[visitas["tipo"] == tipo], coste_desborde=residuo.coste_desborde, coste_parada=parada
        ).reset_index()
        curva["riesgo_max"] = 100 * curva["riesgo_max"]
        st.dataframe(
            curva,
            hide_index=True,
            column_config={
                "riesgo_max": st.column_config.NumberColumn("Riesgo máximo", format="%.0f %%"),
                "anticipados": "Anticipados",
                "no_anticipados": "No anticipados",
                "falsas_alarmas": "Falsas alarmas",
                "coste": st.column_config.NumberColumn("Coste", format="%.0f €"),
            },
        )
        st.caption(
            f"Coste = desbordes no anticipados × {num(residuo.coste_desborde)} € + falsas alarmas × "
            f"{num(parada, 2)} €, que es lo que cuesta de media una parada más en las rutas del día. "
            f"El punto de equilibrio es {num(parada, 2)} / {num(residuo.coste_desborde)} ≈ "
            f"{num(100 * parada / residuo.coste_desborde)} %; se usa el {num(100 * PARAMS.riesgo_max)} %."
        )

    # --- Lo que ha aprendido -------------------------------------------------
    r = modelo_del_plan().resumen()
    curvas = r["por_tipo"].rename(index={t: PARAMS.residuos[t].nombre for t in r["por_tipo"].index})
    largo = curvas.rename_axis("residuo").reset_index().melt("residuo", var_name="mes", value_name="factor")
    propio = r["por_tipo"].loc[tipo]
    altos = " y ".join(MESES_LARGOS[k] for k in propio.nlargest(2).index)
    st.subheader(
        f"{residuo.nombre}: lo que más llena es {altos}; lo que menos, {MESES_LARGOS[propio.idxmin()]}"
    )
    base = alt.Chart(largo).encode(
        x=alt.X("mes:N", sort=list(MESES_LARGOS), title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("factor:Q", title="Depósito diario (1 = media del año)", scale=alt.Scale(zero=False)),
        color=alt.Color(
            "residuo:N",
            scale=alt.Scale(domain=["Textil", "Aceite"], range=[AZUL, NARANJA]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        tooltip=[
            alt.Tooltip("residuo:N", title="Residuo"),
            alt.Tooltip("mes:N", title="Mes"),
            alt.Tooltip("factor:Q", title="Factor", format=".2f"),
        ],
    )
    media_anual = alt.Chart(pd.DataFrame({"y": [1.0]})).mark_rule(color=GRIS, strokeWidth=1).encode(y="y:Q")
    grafico = media_anual + base.mark_line(strokeWidth=2) + base.mark_point(size=70, filled=True, opacity=1)
    st.altair_chart(grafico.properties(height=300), use_container_width=True)

    g = r["generales"].loc[tipo]
    c1, c2, c3 = st.columns(3)
    c1.metric("Crecimiento anual", f"{num(g['crecimiento_anual_pct'], 1)} %")
    c2.metric(
        "Fin de semana frente a laborable",
        f"× {num(g['finde_frente_a_laborable'], 2)}",
        help="Estimación débil: casi todos los intervalos del histórico son múltiplos de 7 días.",
    )
    if (tipo, "colegio") in r["estacionalidad"].index:
        colegio = r["estacionalidad"].loc[(tipo, "colegio"), "ago"] / propio["ago"]
        c3.metric(
            "Colegios en agosto",
            f"× {num(colegio, 2)}",
            help="Depósito de los contenedores junto a colegios frente al resto, en agosto.",
        )
    with st.expander("Ver la estacionalidad por ubicación"):
        tabla = r["estacionalidad"].loc[tipo].rename_axis("Ubicación").round(2)
        st.dataframe(tabla.rename(columns=str.capitalize))

    # --- Contraste con los sensores el día del plan --------------------------
    contraste = contraste_con_sensores()
    e = contraste[contraste["tipo"] == tipo]
    medio = e["error_kg"].abs().mean()
    capacidad = d.contenedores.loc[e.index, "capacidad_kg"].iloc[0]
    st.subheader(
        f"{residuo.nombre}, {FECHA_PLAN.day} de {MESES[FECHA_PLAN.month - 1]}: el modelo se equivoca de media "
        f"{num(medio, 1)} kg por contenedor frente al sensor"
    )
    st.caption(
        f"Eso es un {num(100 * medio / capacidad)} % de la capacidad. Las lecturas del sensor no se usan "
        f"para estimar, solo para esta comprobación; el propio sensor tiene un error típico de "
        f"{num(PARAMS.sigma_sensor_pct)} puntos. Contenedores con lectura ese día: {len(e)}."
    )
    peores = e.reindex(e["error_kg"].abs().sort_values(ascending=False).index).head(8).reset_index()
    st.dataframe(
        peores[["id", "barrio", "ubicacion", "nivel_sensor_pct", "nivel_modelo_pct", "error_kg"]],
        hide_index=True,
        column_config={
            "id": "Contenedor",
            "barrio": "Barrio",
            "ubicacion": "Ubicación",
            "nivel_sensor_pct": st.column_config.NumberColumn("Nivel según sensor", format="%.0f %%"),
            "nivel_modelo_pct": st.column_config.NumberColumn("Nivel según modelo", format="%.0f %%"),
            "error_kg": st.column_config.NumberColumn("Error del modelo (kg)", format="%+.0f"),
        },
    )


# ----------------------------------------------------------------------------
# Sensores sí o no (un año simulado)
# ----------------------------------------------------------------------------

FILAS_ANUAL = [
    ("Visitas a contenedores", "visitas", 0, ""),
    ("Km recorridos", "km", 0, ""),
    ("Desbordes", "desbordes", 0, ""),
    ("Kg recogidos", "kg_recogidos", 0, ""),
    ("Kg perdidos por desborde", "kg_perdidos", 0, ""),
    ("Coste de las rutas", "coste_ruta", 0, " €"),
    ("Coste de los desbordes", "coste_desbordes", 0, " €"),
    ("Sensores instalados", "sensores", 0, ""),
    ("Coste de los sensores", "coste_sensores", 0, " €"),
    ("Coste total", "coste_total", 0, " €"),
]
COLUMNAS_ANUAL = {
    FIJAS: "Rutas fijas",
    SIN_SENSORES: "Dinámico sin sensores",
    CON_SENSORES: "Dinámico con 90 sensores",
    HIBRIDO: "Híbrido",
}
KG_POR_LITRO_ACEITE = 0.92  # densidad aproximada del aceite de cocina usado
LITROS_AGUA_POR_LITRO_ACEITE = 1000  # enunciado: un litro vertido contamina unos 1.000 de agua


def pestana_sensores() -> None:
    exp = simulacion_anual()
    if exp is None:
        st.info(
            "La simulación anual no está calculada para estos parámetros. Lanza `make simular` "
            "(tarda unos minutos) y recarga la página."
        )
        return

    total = exp.resumen.xs("TOTAL", level="tipo")
    operacion = total["coste_ruta"] + total["coste_desbordes"]
    ahorro = operacion[SIN_SENSORES] - operacion[CON_SENSORES]
    coste_sensores = total.at[CON_SENSORES, "coste_sensores"]
    veredicto = "no compensa" if coste_sensores > ahorro else "compensa"
    st.subheader(
        f"Sensorizar los 90 contenedores {veredicto}: ahorra {num(ahorro)} € al año y cuesta "
        f"{num(coste_sensores)} €"
    )
    st.caption(
        f"Un año simulado ({exp.dias} días desde el {FECHA_PLAN:%d/%m/%Y}), media de "
        f"{len(exp.semillas)} repeticiones. Todas las políticas se enfrentan a los mismos "
        "depósitos, generados por un gemelo de la red, y usan la misma regla y las mismas rutas "
        "heurísticas; solo cambia la información con la que deciden."
    )
    n_hibrido = int(total.at[HIBRIDO, "sensores"])
    columnas = {**COLUMNAS_ANUAL, HIBRIDO: f"Híbrido ({n_hibrido} sensores)"}
    st.table(
        pd.DataFrame(
            {
                titulo: [num(total.at[politica, c], dec) + suf for _, c, dec, suf in FILAS_ANUAL]
                for politica, titulo in columnas.items()
            },
            index=[etq for etq, *_ in FILAS_ANUAL],
        )
    )

    # --- En unidades de misión ----------------------------------------------
    r = exp.resumen
    extra = {t: r.at[(SIN_SENSORES, t), "kg_recogidos"] - r.at[(FIJAS, t), "kg_recogidos"] for t in ("TEX", "ACE")}
    agua = extra["ACE"] / KG_POR_LITRO_ACEITE * LITROS_AGUA_POR_LITRO_ACEITE
    st.markdown("**Lo que gana la misión al pasar de rutas fijas al calendario dinámico, sin sensores**")
    c = st.columns(4)
    c[0].metric("Ahorro al año", f"{num(total.at[FIJAS, 'coste_total'] - total.at[SIN_SENSORES, 'coste_total'])} €")
    c[1].metric("Desbordes evitados", num(total.at[FIJAS, "desbordes"] - total.at[SIN_SENSORES, "desbordes"]))
    c[2].metric("Ropa recuperada de más", f"{num(extra['TEX'])} kg")
    c[3].metric(
        "Agua que no se contamina",
        f"{num(agua / 1e6, 1)} M de litros",
        help=f"{num(extra['ACE'])} kg de aceite recuperados de más; un litro vertido contamina unos 1.000 de agua.",
    )

    # --- Sensibilidad en vivo ------------------------------------------------
    st.subheader("¿A qué precio compensaría el sensor?")
    c1, c2 = st.columns(2)
    instalacion = c1.slider("Instalación (€ por sensor)", 0, 300, int(PARAMS.sensor_instalacion), step=5)
    cuota = c2.slider("Cuota mensual (€ por sensor)", 0.0, 3.0, float(PARAMS.sensor_cuota_mensual), step=0.1)
    anual = instalacion / PARAMS.sensor_vida_anios + 12 * cuota
    curva = curva_de_sensores(exp, anual)
    mejor = int(curva["beneficio_neto"].idxmax())
    valores = exp.por_contenedor["valor_sensor"]

    c = st.columns(4)
    c[0].metric("Coste anual por sensor", f"{num(anual, 2)} €")
    c[1].metric("Contenedores donde compensa", num(mejor))
    c[2].metric("Beneficio neto de sensorizarlos", f"{num(curva.at[mejor, 'beneficio_neto'])} €")
    c[3].metric("Beneficio neto con los 90", f"{num(curva.at[len(valores), 'beneficio_neto'])} €")

    datos_curva = curva.reset_index()
    base = alt.Chart(datos_curva).encode(
        x=alt.X("sensores:Q", title="Sensores instalados, empezando por donde más ahorran"),
        y=alt.Y("beneficio_neto:Q", title="Beneficio neto al año (€)"),
        tooltip=[
            alt.Tooltip("sensores:Q", title="Sensores"),
            alt.Tooltip("id:N", title="Último contenedor añadido"),
            alt.Tooltip("ahorro:Q", title="Ahorro (€)", format=",.0f"),
            alt.Tooltip("coste_sensores:Q", title="Coste de sensores (€)", format=",.0f"),
            alt.Tooltip("beneficio_neto:Q", title="Beneficio neto (€)", format=",.0f"),
        ],
    )
    cero = alt.Chart(pd.DataFrame({"y": [0.0]})).mark_rule(color=GRIS, strokeWidth=1).encode(y="y:Q")
    optimo = base.transform_filter(alt.datum.sensores == mejor).mark_point(size=110, filled=True, opacity=1, color=NARANJA)
    st.altair_chart(
        (cero + base.mark_line(strokeWidth=2, color=AZUL) + optimo).properties(height=280), use_container_width=True
    )
    st.caption(
        f"El punto naranja marca el máximo. Sensorizar los 90 compensaría con un coste por sensor de "
        f"{num(valores.mean() * 365 / exp.dias, 2)} € al año o menos, que es lo que ahorra de media; "
        f"donde más vale, el sensor ahorra {num(valores.max() * 365 / exp.dias, 2)} € al año. "
        f"Hoy cuesta {num(PARAMS.coste_anual_sensor, 2)} €. La curva suma ahorros individuales: es una "
        "aproximación."
    )

    st.markdown("**Dónde vale más un sensor**")
    mas = exp.por_contenedor.sort_values("valor_sensor", ascending=False).head(10).reset_index()
    st.dataframe(
        mas[["id", "barrio", "ubicacion", "visitas_sin", "visitas_con", "desbordes_sin", "desbordes_con", "valor_sensor"]],
        hide_index=True,
        column_config={
            "id": "Contenedor",
            "barrio": "Barrio",
            "ubicacion": "Ubicación",
            "visitas_sin": st.column_config.NumberColumn("Visitas sin sensor", format="%.0f"),
            "visitas_con": st.column_config.NumberColumn("Visitas con sensor", format="%.0f"),
            "desbordes_sin": st.column_config.NumberColumn("Desbordes sin sensor", format="%.1f"),
            "desbordes_con": st.column_config.NumberColumn("Desbordes con sensor", format="%.1f"),
            "valor_sensor": st.column_config.NumberColumn("Ahorro del sensor al año", format="%.0f €"),
        },
    )
    por_tipo = exp.por_contenedor.groupby("tipo")["valor_sensor"].mean()
    st.caption(
        f"De media, un sensor ahorra {num(por_tipo['TEX'])} € al año en un contenedor de textil y "
        f"{num(por_tipo['ACE'])} € en uno de aceite. Casi todo el ahorro son visitas que se evitan, "
        f"a {num(exp.coste_visita['TEX'], 2)} € la visita de textil."
    )

    with st.expander("¿Se parece el gemelo a la realidad?"):
        st.caption(
            "Se repiten en el gemelo las visitas reales del histórico, en las mismas fechas y a los "
            "mismos contenedores, y se compara lo que se encuentra."
        )
        g = exp.gemelo.reset_index()
        g["tipo"] = g["tipo"].map(lambda t: PARAMS.residuos[t].nombre)
        st.dataframe(
            g,
            hide_index=True,
            column_config={
                "anio": st.column_config.NumberColumn("Año", format="%d"),
                "tipo": "Residuo",
                "visitas": "Visitas",
                "pct_desbordado_real": st.column_config.NumberColumn("Desbordadas (real)", format="%.1f %%"),
                "pct_desbordado_gemelo": st.column_config.NumberColumn("Desbordadas (gemelo)", format="%.1f %%"),
                "pct_casi_vacio_real": st.column_config.NumberColumn("Casi vacías (real)", format="%.1f %%"),
                "pct_casi_vacio_gemelo": st.column_config.NumberColumn("Casi vacías (gemelo)", format="%.1f %%"),
                "kg_por_visita_real": st.column_config.NumberColumn("Kg por visita (real)", format="%.0f"),
                "kg_por_visita_gemelo": st.column_config.NumberColumn("Kg por visita (gemelo)", format="%.0f"),
            },
            column_order=[
                "anio", "tipo", "visitas", "pct_desbordado_real", "pct_desbordado_gemelo",
                "pct_casi_vacio_real", "pct_casi_vacio_gemelo", "kg_por_visita_real", "kg_por_visita_gemelo",
            ],
        )


# ----------------------------------------------------------------------------
# Página
# ----------------------------------------------------------------------------

st.set_page_config(page_title="Madre Coraje · Recogida en Jerez", layout="wide")
st.title("Madre Coraje · Recogida en Jerez")
st.caption(f"Plan del {fecha_larga(FECHA_PLAN)}, con los datos disponibles a las 06:00.")

d = datos()
c1, c2 = st.columns(2)
escenario = c1.radio(
    "Escenario", [SENSORES, HISTORICO], format_func=ESCENARIOS.get, horizontal=True
)
tipo = c2.radio(
    "Residuo", list(PARAMS.residuos), format_func=lambda t: PARAMS.residuos[t].nombre, horizontal=True
)

plan_tab, modelo_tab, sensores_tab, diag_tab = st.tabs(
    ["Plan del día", "Modelo de llenado", "Sensores sí o no", "Diagnóstico de las rutas fijas"]
)
with plan_tab:
    pestana_plan(d, escenario, tipo)
with modelo_tab:
    pestana_modelo(tipo)
with sensores_tab:
    pestana_sensores()
with diag_tab:
    pestana_diagnostico(d, tipo)
