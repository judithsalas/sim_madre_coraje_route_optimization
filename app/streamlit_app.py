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
from madre_coraje.planificador import APLAZADO, RECOGER, PlanDia, planificar_dia
from madre_coraje.rutas import hora, violaciones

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
AZUL = "#2a78d6"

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


# ----------------------------------------------------------------------------
# Plan del día
# ----------------------------------------------------------------------------


def indicadores(plan: PlanDia) -> None:
    i = plan.indicadores
    c = st.columns(6)
    c[0].metric(
        "Contenedores",
        num(i["contenedores"]),
        help=f"{i['viajes']} viaje(s). Aplazados por falta de hueco: {i['aplazados']}.",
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
            hoy = f"parada {orden} (viaje {viaje}), llegada {hora(llegada)}"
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
    plan = planificar_dia(d, escenario, tipo)
    residuo = plan.residuo

    fallos = violaciones(plan.viajes, plan.estado["restringida"].to_dict(), residuo)
    if fallos:
        st.error("El plan incumple restricciones: " + "; ".join(fallos))

    indicadores(plan)
    if escenario == HISTORICO:
        st.caption(
            "Niveles estimados solo con el histórico de recogidas (modelo de referencia, "
            "provisional). Los desbordes esperados son los que prevé ese mismo modelo."
        )

    izquierda, derecha = st.columns([3, 2], gap="large")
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
                # La ubicación va en el CSV; aquí se quita para que la tabla quepa sin desplazarla.
                en_ruta.drop(columns=["accion", "ubicacion"]),
                hide_index=True,
                height=min(38 + 35 * len(en_ruta), 420),
                column_config={
                    "orden": st.column_config.NumberColumn("Orden", width=55),
                    "viaje": st.column_config.NumberColumn("Viaje", width=50),
                    "contenedor": st.column_config.TextColumn("Contenedor", width=85),
                    "barrio": "Barrio",
                    "hora_llegada": st.column_config.TextColumn("Llegada", width=65),
                    "kg_esperados": st.column_config.NumberColumn("Kg", format="%d", width=50),
                    "nivel_pct": st.column_config.NumberColumn("Nivel", format="%d %%", width=60),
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
                ["id", "barrio", "ubicacion", "nivel_pct", "kg_hoy", "ritmo", "p_desborde", "accion", "fuente"]
            ],
            hide_index=True,
            column_config={
                "id": "Contenedor",
                "barrio": "Barrio",
                "ubicacion": "Ubicación",
                "nivel_pct": st.column_config.NumberColumn("Nivel", format="%d %%"),
                "kg_hoy": st.column_config.NumberColumn("Kg hoy", format="%d"),
                "ritmo": st.column_config.NumberColumn("Kg/día", format="%.1f"),
                "p_desborde": st.column_config.NumberColumn("Riesgo de desborde", format="%d %%"),
                "accion": "Hoy",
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
                "pct_desbordado": st.column_config.NumberColumn("Desbordado", format="%d %%"),
                "pct_casi_vacio": st.column_config.NumberColumn("Casi vacío", format="%d %%"),
            },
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

plan_tab, diag_tab = st.tabs(["Plan del día", "Diagnóstico de las rutas fijas"])
with plan_tab:
    pestana_plan(d, escenario, tipo)
with diag_tab:
    pestana_diagnostico(d, tipo)
