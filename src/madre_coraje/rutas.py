"""Rutas de un vehículo con varios viajes al día.

El problema. Hay un vehículo, una base y dos clases de contenedores:
  - obligatorios: hay que recogerlos hoy (su riesgo de desborde supera el máximo aceptado);
  - opcionales: cada uno lleva una penalización π_i (€), el coste esperado de NO
    recogerlo hoy. Se recogen solo si pasar por ellos cuesta menos que π_i.
Se decide a la vez qué opcionales entran y en qué orden se visita todo, minimizando

    coste de la ruta (km y horas de conductor) + Σ π_i de los opcionales que no se recogen

sujeto a: carga máxima por viaje, varios viajes seguidos con descarga en la base,
fin de jornada y ventana horaria de la zona restringida.

Piezas, separadas a propósito:
  - `admitir` aplica la prioridad: si no cabe todo lo obligatorio, se queda lo más urgente.
  - `ruta_exacta` resuelve el modelo como programa lineal entero mixto (HiGHS).
  - `ruta_heuristica` da una buena solución sin solver; es la que escala.
  - `optimizar` usa la exacta si el caso es pequeño y la heurística si no.
  - `evaluar` calcula horarios, km y carga de cualquier secuencia de viajes.
  - `violaciones` comprueba las restricciones del enunciado sobre el resultado.
`evaluar` y `violaciones` no dependen de cómo se haya obtenido la ruta: hacen de
árbitro independiente.

Tiempos en minutos desde medianoche. `km` es la matriz como diccionario: km[a][b].
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import permutations, product
from math import inf

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_array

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


# ----------------------------------------------------------------------------
# Optimización: qué se recoge y en qué orden
# ----------------------------------------------------------------------------

EXACTO, HEURISTICA = "exacto", "heurística"
MAX_CONTENEDORES_EXACTO = 25  # por encima, el modelo exacto deja de resolverse en segundos


@dataclass(frozen=True)
class Solucion:
    secuencias: list[list[str]]  # un viaje por lista, en orden
    objetivo: float  # € : coste de la ruta + penalización de los opcionales no recogidos
    cota: float  # € : ninguna solución puede bajar de aquí (nan si no se ha calculado)
    metodo: str

    @property
    def gap_pct(self) -> float:
        """Distancia máxima al óptimo, en %. 0 = óptimo demostrado; nan = desconocida."""
        if np.isnan(self.cota):
            return float("nan")
        if self.objetivo <= 1e-9:
            return 0.0
        gap = 100 * (self.objetivo - self.cota) / self.objetivo
        return 0.0 if gap < 0.01 else gap  # por debajo de la tolerancia del solver


def _precios(residuo: Residuo, params: Parametros) -> tuple[float, float]:
    """(€ por km, € por minuto). Conducir un km cuesta el vehículo y el tiempo del conductor."""
    por_min = params.coste_conductor_hora / 60
    return residuo.coste_km + params.coste_conductor_hora / params.velocidad_kmh, por_min


def coste_ruta(
    secuencias: Iterable[Iterable[str]], km: Km, residuo: Residuo, params: Parametros = PARAMS
) -> float:
    """€ de km y de horas de conductor. No hay esperas: el tiempo es conducir, vaciar y descargar."""
    por_km, por_min = _precios(residuo, params)
    total = 0.0
    for secuencia in secuencias:
        ruta = [BASE, *secuencia, BASE]
        distancia = sum(km[a][b] for a, b in zip(ruta, ruta[1:]))
        total += distancia * por_km + (len(ruta) - 2) * residuo.min_vaciado * por_min
        total += residuo.min_descarga * por_min
    return total


def coste_medio_parada(
    secuencias: Iterable[Iterable[str]], km: Km, residuo: Residuo, params: Parametros = PARAMS
) -> float:
    """€ que se ahorraría la ruta, de media, quitando una de sus paradas (nan si no hay ruta).

    Es lo que cuesta de verdad «una visita más»: el vaciado y el desvío, no la ida y vuelta
    a la base, que se hace igual.
    """
    secuencias = [list(v) for v in secuencias]
    total = coste_ruta(secuencias, km, residuo, params)
    ahorros = []
    for k, viaje in enumerate(secuencias):
        for c in viaje:
            resto = [*secuencias[:k], [x for x in viaje if x != c], *secuencias[k + 1 :]]
            ahorros.append(total - coste_ruta([v for v in resto if v], km, residuo, params))
    return float(np.mean(ahorros)) if ahorros else float("nan")


def _objetivo(secuencias, penalizacion, km, residuo, params) -> float:
    servidos = {c for viaje in secuencias for c in viaje}
    sin_servir = sum(pen for c, pen in penalizacion.items() if c not in servidos)
    return coste_ruta(secuencias, km, residuo, params) + sin_servir


def _valido(secuencias, kg, restringida, km, residuo, params) -> bool:
    return not violaciones(evaluar(secuencias, kg, km, residuo, params), restringida, residuo, params)


def admitir(
    por_urgencia: Iterable[str],
    kg: Mapping[str, float],
    restringida: Mapping[str, bool],
    km: Km,
    residuo: Residuo,
    params: Parametros = PARAMS,
) -> tuple[list[str], list[str]]:
    """(admitidos, aplazados) de una lista ordenada de más a menos urgente.

    Restricción 5 del enunciado: si no cabe todo, se quedan fuera los menos urgentes.
    Cada contenedor entra solo si, con los ya admitidos, sigue existiendo una ruta válida.
    La comprobación usa la construcción voraz, así que es prudente: en un día muy
    apretado podría aplazar algo que una ruta mejor sí alcanzaría.
    """
    admitidos: list[str] = []
    aplazados: list[str] = []
    for c in por_urgencia:
        _, fuera = ruta_voraz([*admitidos, c], kg, restringida, km, residuo, params)
        (aplazados if fuera else admitidos).append(c)
    return admitidos, aplazados


def ruta_exacta(
    obligatorios: Iterable[str],
    penalizacion: Mapping[str, float],
    kg: Mapping[str, float],
    restringida: Mapping[str, bool],
    km: Km,
    residuo: Residuo,
    params: Parametros = PARAMS,
    limite_s: float = 20.0,
    objetivo_conocido: float = inf,
) -> Solucion | None:
    """Resuelve el modelo como programa lineal entero mixto. None si no hay solución a tiempo.

    Conjuntos:  N contenedores (obligatorios ∪ opcionales);  B ⊆ N obligatorios;
                R ⊆ N zona restringida.  O es la salida de la base y E la llegada.
    Variables
        x_ij ∈ {0,1}  de i a j directo (incluye O→j e i→E)
        z_ij ∈ {0,1}  de i a j descargando en la base por el camino
        f_a  ≥ 0      kg a bordo en el arco a (flujo de carga)
        g_a  ≥ 0      contenedores que quedan por visitar al recorrer a (flujo de conexión)
        t_j  ≥ 0      minuto de llegada a j
        y_j = arcos que entran en j: 1 si j se recoge.

    Objetivo:  min  Σ_a c_a·(x_a o z_a)  +  Σ_{j∉B} π_j·(1 − y_j)
        c_a = km del arco × (€/km del vehículo + €/km de conductor)
              + € de los minutos de vaciado en destino y, si pasa por la base, de descarga

    Restricciones
        (1) el día es un solo camino: sale un arco de O y entra uno en E
        (2) en cada contenedor entra lo mismo que sale; y_j = 1 si j ∈ B, y_j ≤ 1 si no
        (3) carga:    lo que sale de j menos lo que le llega directo = kg_j·y_j ;
                      f_a ≤ Q·x_a  (al pasar por la base la carga vuelve a cero)
        (4) conexión: lo que llega a j menos lo que sale de j = y_j ;  g_a ≤ |N|·(x_a o z_a)
                      (prohíbe ciclos sueltos, que no pasen por O)
        (5) jornada:  Σ_a minutos_a·(x_a o z_a) ≤ fin − inicio   (no hay esperas)
        (6) ventana:  t_j ≥ t_i + minutos_ij − M·(1 − x_ij) ;  t_j + vaciado ≤ fin de ventana, j ∈ R
    Desigualdades válidas, que no quitan soluciones pero aprietan la relajación:
        (7) Σ_j kg_j·y_j ≤ Q·(nº de viajes)   y   nº de viajes ≥ ⌈kg de los obligatorios / Q⌉
        (8) x_ij + x_ji ≤ 1

    Cómo se resuelve. El orden de los viajes solo importa por la ventana (6). Por eso se
    resuelve primero el modelo SIN (6), en el que cada viaje es una ruta independiente
    O → … → E y sobran z, g, t y las restricciones (1) y (4): es más pequeño y no tiene
    soluciones repetidas por reordenar viajes. Si sus viajes se pueden ordenar y orientar
    de modo que la ventana se cumpla, esa solución es óptima también para el modelo
    completo. Solo si no se puede se resuelve el modelo completo.

    `objetivo_conocido` es el valor de una solución ya disponible (la heurística): el modelo
    solo busca soluciones al menos igual de buenas, lo que acelera la demostración.
    """
    obligatorios = list(obligatorios)
    conts = [*obligatorios, *(c for c in penalizacion if c not in set(obligatorios))]
    if not conts:
        return Solucion([], 0.0, 0.0, EXACTO)
    pen = {c: (0.0 if c in set(obligatorios) else penalizacion[c]) for c in conts}
    args = (conts, set(obligatorios), pen, kg, restringida, km, residuo, params)

    libre = _resolver_modelo(*args, limite_s, objetivo_conocido, con_orden=False)
    if libre is None:
        return None
    secuencias, cota = libre
    if any(restringida[c] for viaje in secuencias for c in viaje):
        secuencias = _ordenar_para_ventana(secuencias, kg, restringida, km, residuo, params)
        if secuencias is None:  # la ventana aprieta: hace falta el modelo completo
            completo = _resolver_modelo(*args, limite_s, objetivo_conocido, con_orden=True)
            if completo is None:
                return None
            secuencias, cota = completo[0], max(cota, completo[1])
    return Solucion(secuencias, _objetivo(secuencias, pen, km, residuo, params), cota, EXACTO)


def _ordenar_para_ventana(secuencias, kg, restringida, km, residuo, params) -> list[list[str]] | None:
    """Los mismos viajes, reordenados e invertidos si hace falta, de forma que la ruta sea válida.

    Invertir un viaje u ordenarlos de otro modo no cambia ni los km ni el coste.
    """
    con = [v for v in secuencias if any(restringida[c] for c in v)]
    sin = [v for v in secuencias if not any(restringida[c] for c in v)]
    for orden in permutations(con):
        for giros in product((False, True), repeat=len(orden)):
            primero = [list(reversed(v)) if g else list(v) for v, g in zip(orden, giros)]
            if _valido([*primero, *sin], kg, restringida, km, residuo, params):
                return [*primero, *sin]
    return None


def _resolver_modelo(
    conts, obligatorios, pen, kg, restringida, km, residuo, params, limite_s, objetivo_conocido, con_orden
) -> tuple[list[list[str]], float] | None:
    """(viajes, cota inferior del objetivo) del modelo de `ruta_exacta`, con o sin orden entre viajes."""
    n = len(conts)
    por_km, por_min = _precios(residuo, params)
    min_km = 60 / params.velocidad_kmh
    ini, vac, desc = params.inicio_jornada_min, residuo.min_vaciado, residuo.min_descarga
    cap = residuo.capacidad_vehiculo_kg
    fijo = [c in obligatorios for c in conts]
    peso = [kg[c] for c in conts]
    a_base = [km[c][BASE] for c in conts]
    penal_total = sum(pen.values())

    # Arcos: (clase, i, j) con i, j índices de contenedor (None = base).
    SALIDA, DIRECTO, POR_BASE, LLEGADA, VACIO = range(5)
    pares = [(i, j) for i in range(n) for j in range(n) if i != j]
    arcos = (
        [(SALIDA, None, j) for j in range(n)]
        + [(DIRECTO, i, j) for i, j in pares]
        + [(LLEGADA, i, None) for i in range(n)]
    )
    if con_orden:
        arcos += [(POR_BASE, i, j) for i, j in pares]
        arcos += [] if obligatorios else [(VACIO, None, None)]  # día sin ruta
    n_arcos = len(arcos)
    kms, minutos = np.zeros(n_arcos), np.zeros(n_arcos)
    for a, (clase, i, j) in enumerate(arcos):
        if clase == SALIDA:
            kms[a], minutos[a] = a_base[j], vac
        elif clase == DIRECTO:
            kms[a], minutos[a] = km[conts[i]][conts[j]], vac
        elif clase == POR_BASE:
            kms[a], minutos[a] = a_base[i] + a_base[j], desc + vac
        elif clase == LLEGADA:
            kms[a], minutos[a] = a_base[i], desc
    coste_arco = kms * por_km + minutos * por_min
    minutos += kms * min_km

    var_f = lambda a: n_arcos + a  # noqa: E731
    var_g = lambda a: 2 * n_arcos + a  # noqa: E731
    var_t = lambda j: 3 * n_arcos + j  # noqa: E731
    n_var = (3 * n_arcos + n) if con_orden else 2 * n_arcos

    coste = np.zeros(n_var)
    coste[:n_arcos] = coste_arco
    lo, hi = np.zeros(n_var), np.full(n_var, inf)
    hi[:n_arcos] = 1

    filas, cols, vals, f_lo, f_hi = [], [], [], [], []

    def restriccion(terminos, minimo, maximo):
        fila = len(f_lo)
        for col, val in terminos:
            filas.append(fila), cols.append(col), vals.append(val)
        f_lo.append(minimo), f_hi.append(maximo)

    de_clase = lambda *clases: [a for a, (cl, *_) in enumerate(arcos) if cl in clases]  # noqa: E731
    entran = [[a for a, (_, _, j) in enumerate(arcos) if j == k] for k in range(n)]
    salen = [[a for a, (_, i, _) in enumerate(arcos) if i == k] for k in range(n)]

    if con_orden:  # (1)
        restriccion([(a, 1) for a in de_clase(SALIDA, VACIO)], 1, 1)
        restriccion([(a, 1) for a in de_clase(LLEGADA, VACIO)], 1, 1)
    for k in range(n):
        restriccion([(a, 1) for a in entran[k]] + [(a, -1) for a in salen[k]], 0, 0)  # (2)
        restriccion([(a, 1) for a in entran[k]], 1 if fijo[k] else 0, 1)
        coste[entran[k]] -= pen[conts[k]]
        restriccion(  # (3) lo que sale cargado de k = lo que traía + sus kg
            [(var_f(a), 1) for a in salen[k]]
            + [(var_f(a), -1) for a in entran[k] if arcos[a][0] == DIRECTO]
            + [(a, -peso[k]) for a in entran[k]],
            0, 0,
        )  # fmt: skip
        if con_orden:
            restriccion(  # (4) k consume una unidad del flujo de conexión
                [(var_g(a), 1) for a in entran[k]]
                + [(var_g(a), -1) for a in salen[k] if arcos[a][0] != LLEGADA]
                + [(a, -1) for a in entran[k]],
                0, 0,
            )  # fmt: skip
    for a, (clase, i, j) in enumerate(arcos):  # cotas de los flujos, ligadas a que el arco se use
        if i is None:  # sale de la base: va vacío
            hi[var_f(a)] = 0
        else:
            restriccion([(var_f(a), 1), (a, -(cap - peso[j] if clase == DIRECTO else cap))], -inf, 0)
            restriccion([(var_f(a), 1), (a, -peso[i])], 0, inf)
        if con_orden:
            if j is None:
                hi[var_g(a)] = 0
            else:
                restriccion([(var_g(a), 1), (a, -(n if i is None else n - 1))], -inf, 0)
                restriccion([(var_g(a), 1), (a, -1)], 0, inf)
    restriccion([(a, minutos[a]) for a in range(n_arcos)], 0, params.fin_jornada_min - ini)  # (5)

    if con_orden:  # (6)
        for k, c in enumerate(conts):
            primera = ini + a_base[k] * min_km
            ultima = _ultima_llegada(c, restringida, km, residuo, params)
            lo[var_t(k)], hi[var_t(k)] = primera, max(primera, ultima)
            if ultima < primera:  # no se llega ni yendo el primero
                if fijo[k]:
                    return None
                hi[entran[k]] = 0
        for a in de_clase(DIRECTO, POR_BASE):
            _, i, j = arcos[a]
            m = max(0.0, hi[var_t(i)] + minutos[a] - lo[var_t(j)])
            restriccion([(var_t(j), 1), (var_t(i), -1), (a, -m)], minutos[a] - m, inf)

    # (7) nº de viajes = salidas de la base (sin orden) o 1 + pasos por la base (con orden)
    inicios = de_clase(POR_BASE) if con_orden else de_clase(SALIDA)
    ya_contado = 1 if con_orden else 0
    restriccion(
        [(a, peso[k]) for k in range(n) for a in entran[k]] + [(a, -cap) for a in inicios],
        -inf, cap * ya_contado,
    )  # fmt: skip
    kg_fijos = sum(w for w, ob in zip(peso, fijo) if ob)
    restriccion([(a, 1) for a in inicios], max(0, int(np.ceil(kg_fijos / cap - 1e-9)) - ya_contado), inf)
    directo = {(i, j): a for a, (cl, i, j) in enumerate(arcos) if cl == DIRECTO}  # (8)
    for i, j in pares:
        if i < j:
            restriccion([(directo[i, j], 1), (directo[j, i], 1)], 0, 1)
    if objetivo_conocido < inf:  # solo interesan soluciones al menos tan buenas como la conocida
        restriccion([(a, coste[a]) for a in range(n_arcos)], -inf, objetivo_conocido - penal_total + 1e-6)

    matriz = coo_array((vals, (filas, cols)), shape=(len(f_lo), n_var))
    res = milp(
        coste,
        constraints=LinearConstraint(matriz, f_lo, f_hi),
        integrality=np.r_[np.ones(n_arcos), np.zeros(n_var - n_arcos)],
        bounds=Bounds(lo, hi),
        options={"time_limit": limite_s},
    )
    if res.x is None:
        return None

    usados = [arcos[a] for a in range(n_arcos) if res.x[a] > 0.5]
    siguiente = {i: (clase, j) for clase, i, j in usados if i is not None}
    secuencias = []
    for clase, _, nodo in usados:
        if clase != SALIDA:
            continue
        viaje = []
        while nodo is not None:  # sigue el camino; cada paso por la base cierra un viaje
            viaje.append(conts[nodo])
            clase, nodo = siguiente[nodo]
            if clase in (POR_BASE, LLEGADA):
                secuencias.append(viaje)
                viaje = []
    cota = penal_total + (res.fun if res.status == 0 else getattr(res, "mip_dual_bound", -inf))
    return secuencias, cota


def _ultima_llegada(c: str, restringida, km: Km, residuo: Residuo, params: Parametros) -> float:
    """Minuto más tardío en que se puede llegar a c y aun así cumplir ventana y jornada."""
    vuelta = km[c][BASE] * 60 / params.velocidad_kmh + residuo.min_descarga
    tope = params.fin_jornada_min - vuelta - residuo.min_vaciado
    if restringida[c]:
        tope = min(tope, params.fin_ventana_centro_min - residuo.min_vaciado)
    return tope


def ruta_heuristica(
    obligatorios: Iterable[str],
    penalizacion: Mapping[str, float],
    kg: Mapping[str, float],
    restringida: Mapping[str, bool],
    km: Km,
    residuo: Residuo,
    params: Parametros = PARAMS,
) -> Solucion:
    """Construcción voraz y mejora local. No demuestra el óptimo, pero escala.

    Parte de la ruta voraz de los obligatorios (que debe existir: ver `admitir`) y repite
    hasta que nada mejore el objetivo:
      - recolocar una parada en su mejor posición (de cualquier viaje, o en uno nuevo);
      - invertir un tramo de un viaje (2-opt);
      - quitar un opcional que cuesta más de lo que evita;
      - añadir un opcional que evita más de lo que cuesta.
    """
    obligatorios = list(obligatorios)
    fijos = set(obligatorios)
    opcionales = {c: pen for c, pen in penalizacion.items() if c not in fijos}
    args = (kg, restringida, km, residuo, params)

    actual, fuera = ruta_voraz(obligatorios, *args)
    if fuera:
        raise ValueError(f"No hay ruta válida que recoja todos los obligatorios: faltan {fuera}")

    def valor(secuencias):
        if not _valido(secuencias, *args):
            return inf
        return _objetivo(secuencias, opcionales, km, residuo, params)

    def inserciones(secuencias, c):
        for k, viaje in enumerate(secuencias):
            for pos in range(len(viaje) + 1):
                yield [*secuencias[:k], [*viaje[:pos], c, *viaje[pos:]], *secuencias[k + 1 :]]
        for k in range(len(secuencias) + 1):  # o en un viaje nuevo
            yield [*secuencias[:k], [c], *secuencias[k:]]

    def vecinos(secuencias):
        servidos = [c for viaje in secuencias for c in viaje]
        for c in servidos:
            sin_c = [v for v in ([x for x in viaje if x != c] for viaje in secuencias) if v]
            if c not in fijos:
                yield sin_c  # quitar
            yield from inserciones(sin_c, c)  # recolocar
        for c in opcionales:
            if c not in servidos:
                yield from inserciones(secuencias, c)  # añadir
        for k, viaje in enumerate(secuencias):  # 2-opt
            for i in range(len(viaje) - 1):
                for j in range(i + 2, len(viaje) + 1):
                    invertido = [*viaje[:i], *reversed(viaje[i:j]), *viaje[j:]]
                    yield [*secuencias[:k], invertido, *secuencias[k + 1 :]]

    mejor = valor(actual)
    mejora = True
    while mejora:
        mejora = False
        for candidato in vecinos(actual):
            v = valor(candidato)
            if v < mejor - 1e-9:
                actual, mejor, mejora = candidato, v, True
                break
    return Solucion(actual, mejor, float("nan"), HEURISTICA)


def optimizar(
    obligatorios: Iterable[str],
    penalizacion: Mapping[str, float],
    kg: Mapping[str, float],
    restringida: Mapping[str, bool],
    km: Km,
    residuo: Residuo,
    params: Parametros = PARAMS,
    limite_s: float = 20.0,
) -> Solucion:
    """La mejor ruta disponible: exacta si el caso es pequeño; si no, o si se agota el tiempo, heurística.

    Cuando se han calculado las dos se devuelve la de menor objetivo, con la cota del modelo exacto.
    """
    obligatorios = list(obligatorios)
    args = (obligatorios, penalizacion, kg, restringida, km, residuo, params)
    heuristica = ruta_heuristica(*args)
    if len(set(obligatorios) | set(penalizacion)) > MAX_CONTENEDORES_EXACTO:
        return heuristica
    exacta = ruta_exacta(*args, limite_s, objetivo_conocido=heuristica.objetivo)
    if exacta is None:
        return heuristica
    if heuristica.objetivo < exacta.objetivo - 1e-6:
        return Solucion(heuristica.secuencias, heuristica.objetivo, exacta.cota, HEURISTICA)
    return exacta
