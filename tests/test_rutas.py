"""Pruebas del optimizador de rutas: el modelo exacto contra la fuerza bruta."""

from dataclasses import replace
from itertools import combinations, permutations, product
from math import hypot, inf

import pytest

from madre_coraje import rutas
from madre_coraje.config import BASE, PARAMS, SENSORES
from madre_coraje.datos import cargar
from madre_coraje.planificador import planificar_dia
from madre_coraje.seleccion import clasificar

# Caso pequeño inventado: coordenadas en km, con la base en el origen.
PUNTOS = {BASE: (0, 0), "a": (5, 0), "b": (6, 1), "c": (5, -2), "d": (-4, 0), "e": (8, 0), "r": (3, 3)}
KG = dict.fromkeys("abcder", 150.0)
RESTRINGIDA = {c: c == "r" for c in "abcder"}
OBLIGATORIOS = ["a", "b", "d", "r"]
PENALIZACION = {"c": 3.0, "e": 10.0}  # c queda cerca de la ruta; e obliga a alargarla
RESIDUO = replace(PARAMS.residuos["TEX"], capacidad_vehiculo_kg=400.0)  # dos contenedores por viaje


def distancias(puntos):
    return {p: {q: hypot(x1 - x2, y1 - y2) for q, (x2, y2) in puntos.items()} for p, (x1, y1) in puntos.items()}


def fuerza_bruta(obligatorios, penalizacion, kg, restringida, km, residuo, params):
    """El mejor objetivo probando todos los subconjuntos de opcionales, órdenes y cortes en viajes."""
    mejor = inf
    for k in range(len(penalizacion) + 1):
        for extra in combinations(penalizacion, k):
            for orden in permutations([*obligatorios, *extra]):
                for cortes in product((False, True), repeat=len(orden) - 1):
                    viajes, viaje = [], [orden[0]]
                    for c, corta in zip(orden[1:], cortes):
                        if corta:
                            viajes.append(viaje)
                            viaje = []
                        viaje.append(c)
                    viajes.append(viaje)
                    if rutas._valido(viajes, kg, restringida, km, residuo, params):
                        mejor = min(mejor, rutas._objetivo(viajes, penalizacion, km, residuo, params))
    return mejor


KM = distancias(PUNTOS)


@pytest.mark.parametrize(
    "fin_ventana",
    [
        PARAMS.fin_ventana_centro_min,  # ventana holgada
        PARAMS.inicio_jornada_min + 20,  # r solo llega a tiempo si es la primera parada del día
    ],
)
def test_el_modelo_exacto_coincide_con_la_fuerza_bruta(fin_ventana):
    params = replace(PARAMS, fin_ventana_centro_min=fin_ventana)
    optimo = fuerza_bruta(OBLIGATORIOS, PENALIZACION, KG, RESTRINGIDA, KM, RESIDUO, params)
    sol = rutas.ruta_exacta(OBLIGATORIOS, PENALIZACION, KG, RESTRINGIDA, KM, RESIDUO, params)

    assert sol.objetivo == pytest.approx(optimo, abs=1e-6)
    assert sol.gap_pct == 0
    assert rutas._valido(sol.secuencias, KG, RESTRINGIDA, KM, RESIDUO, params)
    servidos = {c for viaje in sol.secuencias for c in viaje}
    assert set(OBLIGATORIOS) <= servidos
    assert all(sum(KG[c] for c in viaje) <= RESIDUO.capacidad_vehiculo_kg for viaje in sol.secuencias)

    # Las dos formulaciones (con y sin orden entre viajes) dan el mismo valor cuando ambas valen.
    conts = [*OBLIGATORIOS, *PENALIZACION]
    pen = {c: PENALIZACION.get(c, 0.0) for c in conts}
    completo, cota = rutas._resolver_modelo(
        conts, set(OBLIGATORIOS), pen, KG, RESTRINGIDA, KM, RESIDUO, params, 30, inf, con_orden=True
    )
    assert rutas._objetivo(completo, pen, KM, RESIDUO, params) == pytest.approx(optimo, abs=1e-6)
    assert cota == pytest.approx(optimo, abs=1e-4)


def test_una_ventana_que_obliga_a_cambiar_el_orden_dentro_del_viaje():
    # Sin ventana lo más corto es base → x → r → y → base, con r en medio en los dos sentidos.
    # La ventana solo deja llegar a r si es la primera parada: reordenar viajes no basta.
    km = distancias({BASE: (0, 0), "x": (2, 2), "y": (2, -2), "r": (5, 0)})
    kg, restringida = dict.fromkeys("xyr", 100.0), {"x": False, "y": False, "r": True}
    residuo = PARAMS.residuos["TEX"]
    params = replace(PARAMS, fin_ventana_centro_min=PARAMS.inicio_jornada_min + 20)
    args = (kg, restringida, km, residuo, params)

    pen = dict.fromkeys("xyr", 0.0)
    sin_orden, _ = rutas._resolver_modelo(list("xyr"), set("xyr"), pen, *args, 30, inf, con_orden=False)
    assert sin_orden[0][1] == "r"
    assert rutas._ordenar_para_ventana(sin_orden, *args) is None

    sol = rutas.ruta_exacta(list("xyr"), {}, *args)
    assert sol.secuencias[0][0] == "r"
    assert sol.objetivo == pytest.approx(fuerza_bruta(list("xyr"), {}, *args), abs=1e-6)
    assert rutas._valido(sol.secuencias, *args)
    # La ventana tiene un precio: la ruta válida es más cara que la que la ignora.
    assert sol.objetivo > rutas._objetivo(sin_orden, pen, km, residuo, params) + 1


def test_la_heuristica_es_valida_y_no_mejora_al_optimo():
    exacta = rutas.ruta_exacta(OBLIGATORIOS, PENALIZACION, KG, RESTRINGIDA, KM, RESIDUO)
    heuristica = rutas.ruta_heuristica(OBLIGATORIOS, PENALIZACION, KG, RESTRINGIDA, KM, RESIDUO)
    assert rutas._valido(heuristica.secuencias, KG, RESTRINGIDA, KM, RESIDUO, PARAMS)
    assert set(OBLIGATORIOS) <= {c for viaje in heuristica.secuencias for c in viaje}
    assert exacta.objetivo <= heuristica.objetivo + 1e-6 <= 1.15 * exacta.objetivo
    # `optimizar` devuelve la mejor de las dos, con la cota del modelo exacto.
    mejor = rutas.optimizar(OBLIGATORIOS, PENALIZACION, KG, RESTRINGIDA, KM, RESIDUO)
    assert mejor.objetivo == pytest.approx(exacta.objetivo, abs=1e-6) and mejor.gap_pct == 0


def test_un_opcional_solo_entra_si_compensa():
    args = (KG, RESTRINGIDA, KM, RESIDUO)
    barato = rutas.ruta_exacta(["a"], {"b": 0.5}, *args)  # desviarse a b cuesta más de 0,50 €
    caro = rutas.ruta_exacta(["a"], {"b": 25.0}, *args)
    assert barato.secuencias == [["a"]]
    assert sorted(caro.secuencias[0]) == ["a", "b"]
    # Sin obligatorios ni nada que compense, lo óptimo es no salir.
    assert rutas.ruta_exacta([], {"e": 0.5}, *args).secuencias == []


def test_admitir_respeta_la_urgencia():
    # La jornada solo da para dos viajes de un contenedor: entran los dos más urgentes.
    residuo = replace(RESIDUO, capacidad_vehiculo_kg=150.0, min_descarga=150.0)
    admitidos, aplazados = rutas.admitir(["d", "a", "b", "c"], KG, RESTRINGIDA, KM, residuo)
    assert admitidos == ["d", "a"] and aplazados == ["b", "c"]


def test_coste_medio_de_una_parada():
    # Con una sola parada, quitarla ahorra la ruta entera.
    una = [["a"]]
    assert rutas.coste_medio_parada(una, KM, RESIDUO) == pytest.approx(rutas.coste_ruta(una, KM, RESIDUO))
    # Una parada que pilla de camino cuesta poco más que el vaciado.
    vaciado = RESIDUO.min_vaciado * PARAMS.coste_conductor_hora / 60
    km = distancias({**PUNTOS, "m": (2.5, 0)})
    total = rutas.coste_ruta([["m", "a"]], km, RESIDUO) - rutas.coste_ruta([["a"]], km, RESIDUO)
    assert total == pytest.approx(vaciado)


def test_la_ruta_del_dia_es_optima_y_mejora_a_la_voraz():
    datos = cargar()
    plan = planificar_dia(datos, SENSORES, "TEX")
    assert plan.solucion.metodo == rutas.EXACTO and plan.solucion.gap_pct == 0

    e, residuo, km = plan.estado, plan.residuo, datos.km
    obligatorios, _ = clasificar(e, residuo)
    voraz, fuera = rutas.ruta_voraz(obligatorios, e["kg_hoy"].to_dict(), e["restringida"].to_dict(), km, residuo)
    assert not fuera
    assert plan.indicadores["coste_ruta"] < rutas.coste_ruta(voraz, km, residuo)
