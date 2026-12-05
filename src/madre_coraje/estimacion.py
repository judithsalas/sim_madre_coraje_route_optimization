"""Estado de cada contenedor: cuánto lleva hoy, a qué ritmo se llena y con qué incertidumbre.

Es la costura central del proyecto. Los dos escenarios devuelven la misma tabla y
solo cambia la información de la que parten; la regla de selección, las rutas y el
front trabajan sobre esta tabla sin saber de qué escenario viene.

Columnas de la tabla (índice = id):
    tipo, capacidad_kg
    kg_hoy           kg esperados dentro del contenedor, entre 0 y la capacidad
    sigma_hoy        desviación típica de lo depositado hasta hoy, en kg
    ritmo            kg/día esperados hasta la siguiente ruta
    dias_siguiente   días hasta la siguiente ruta de ese residuo
    kg_siguiente     kg que se habrían depositado en la siguiente ruta si hoy no se
                     recoge (sin recortar: puede superar la capacidad)
    sigma_siguiente  desviación típica de kg_siguiente
    p_desborde       P(desbordarse antes de la siguiente ruta | hoy no se recoge)
    nivel_pct        kg_hoy en % de la capacidad
    fuente           de dónde sale kg_hoy
"""

from __future__ import annotations

from math import hypot
import numpy as np
import pandas as pd

from . import llenado
from .config import FECHA_PLAN, HISTORICO, PARAMS, SENSORES, Parametros
from .datos import Datos

# --- Escenario 1 ---
SATURACION_PCT = 96.0  # por encima, la lectura está recortada en 100 y no informa del ritmo
VENTANA_RITMO_DIAS = 28  # cuatro semanas completas, para promediar el efecto del fin de semana
MIN_INCREMENTOS = 5  # con menos incrementos válidos se usa el ritmo del grupo


def dias_hasta_siguiente_ruta(fecha: pd.Timestamp, dias_ruta: tuple[int, ...]) -> int:
    return next(k for k in range(1, 8) if (fecha + pd.Timedelta(days=k)).weekday() in dias_ruta)


def estimar(
    datos: Datos,
    escenario: str,
    fecha: pd.Timestamp = FECHA_PLAN,
    params: Parametros = PARAMS,
) -> pd.DataFrame:
    """Tabla de estado de todos los contenedores instalados en `fecha`."""
    cont = datos.contenedores[datos.contenedores["fecha_alta"] <= fecha]
    h = cont["tipo"].map(
        lambda t: dias_hasta_siguiente_ruta(fecha, params.residuos[t].dias_ruta)
    )

    if escenario == SENSORES:
        est = _con_sensores(datos, cont, fecha, h, params)
    elif escenario == HISTORICO:
        est = _sin_sensores(datos, cont, fecha, h)
    else:
        raise ValueError(f"Escenario desconocido: {escenario!r}")

    out = pd.DataFrame({"tipo": cont["tipo"], "capacidad_kg": cont["capacidad_kg"]})
    for col in ("kg_hoy", "sigma_hoy", "ritmo"):
        out[col] = est[col]
    out["dias_siguiente"] = h
    for col in ("kg_siguiente", "sigma_siguiente", "p_desborde"):
        out[col] = est[col]
    out["nivel_pct"] = 100 * out["kg_hoy"] / out["capacidad_kg"]
    out["fuente"] = est["fuente"]
    return out


# ----------------------------------------------------------------------------
# Escenario 1: lecturas de sensores
# ----------------------------------------------------------------------------


def _con_sensores(
    datos: Datos, cont: pd.DataFrame, fecha: pd.Timestamp, h: pd.Series, params: Parametros
) -> pd.DataFrame:
    """El sensor dice cuánto hay y a qué ritmo ha crecido; el modelo de llenado, cuánto caerá.

    Nivel = lectura de hoy; ritmo = incremento medio diario de las últimas 4 semanas.
    Para proyectar hasta la siguiente ruta se usa además el modelo de llenado: qué días
    vienen (un fin de semana pesa más) y cuánto varía lo que se deposita de un día a otro.

    Del histórico de recogidas se usan las fechas, para no confundir un vaciado con un
    incremento negativo, y ese modelo. En estos datos la lectura de un día con recogida
    ya refleja el vaciado.
    """
    dias = pd.date_range(fecha - pd.Timedelta(days=VENTANA_RITMO_DIAS), fecha, freq="D")
    sens = datos.sensores[datos.sensores["fecha"].isin(dias)]
    lecturas = sens.pivot(index="fecha", columns="id", values="nivel_pct")
    lecturas = lecturas.reindex(index=dias, columns=cont.index)
    sin_lecturas = sorted(lecturas.columns[lecturas.isna().all()])
    if sin_lecturas:
        raise ValueError(f"Contenedores sin lecturas en las últimas semanas: {sin_lecturas}")

    hist = datos.historico[datos.historico["fecha"].isin(dias)]
    vaciado = pd.crosstab(hist["fecha"], hist["id"]).reindex(index=dias, columns=cont.index, fill_value=0)

    modelo = llenado.ajustar(datos, fecha - pd.Timedelta(days=1))
    est = estado_de_lecturas(
        lecturas.to_numpy(),
        vaciado.to_numpy() > 0,
        cont["capacidad_kg"].to_numpy(),
        cont["tipo"].to_numpy(),
        h.to_numpy(),
        params.sigma_sensor_pct,
        lectura_tras_vaciado=True,
        proyeccion=proyeccion_del_modelo(modelo, cont, fecha, h),
    )
    est.index = cont.index
    return est


def proyeccion_del_modelo(
    modelo: llenado.ModeloLlenado, cont: pd.DataFrame, fecha: pd.Timestamp, h: pd.Series
) -> tuple[np.ndarray, np.ndarray]:
    """Lo que el modelo de llenado aporta a la proyección con sensores, por contenedor.

    (días equivalentes, CV de un día). Los próximos h días equivalen a tantos días «medios»
    de la ventana en la que se midió el ritmo: más si viene un fin de semana o sube la
    temporada, menos si baja.
    """
    c = modelo.contenedores.loc[cont.index]
    ventana = pd.date_range(fecha - pd.Timedelta(days=VENTANA_RITMO_DIAS), periods=VENTANA_RITMO_DIAS)
    equivalentes = {}
    for grupo, dias in set(zip(c["grupo"], h)):
        futuro = pd.date_range(fecha, periods=int(dias), freq="D")
        medio = modelo.factor_diario(int(grupo), ventana).mean()
        equivalentes[grupo, dias] = modelo.factor_diario(int(grupo), futuro).sum() / medio
    dias_equivalentes = np.array([equivalentes[g, d] for g, d in zip(c["grupo"], h)])
    cv_dia = np.array([modelo.c[modelo.tipos.index(t)] for t in c["tipo"]])
    return dias_equivalentes, cv_dia


def estado_de_lecturas(
    lecturas: np.ndarray,
    vaciado: np.ndarray,
    capacidad: np.ndarray,
    tipo: np.ndarray,
    h: np.ndarray,
    sigma_sensor: float,
    lectura_tras_vaciado: bool,
    proyeccion: tuple[np.ndarray, np.ndarray] | None = None,
) -> pd.DataFrame:
    """Estado de cada contenedor a partir de una ventana de lecturas diarias.

    `lecturas[t, i]`: % de llenado del contenedor i el día t (NaN si no llegó); la última
    fila es hoy. `vaciado[t, i]`: el contenedor se vació el día t. `lectura_tras_vaciado`
    dice si la lectura de un día con recogida es posterior al vaciado (así vienen los
    datos del caso) o anterior (así se toma en la simulación, a las 06:00).

    Si hoy no hay lectura (falla un 2 %), se parte de la última disponible, o del último
    vaciado si es posterior, y se le suma el ritmo.

    `proyeccion` = (días equivalentes, CV de un día) por contenedor: ver `proyeccion_del_modelo`.
    Sin ella se proyecta a ritmo constante y sin variabilidad diaria, lo que infravalora
    el riesgo de desborde.
    """
    n_dias, n = lecturas.shape
    ritmo, sigma_ritmo = _ritmo_de_lecturas(lecturas, vaciado, sigma_sensor, lectura_tras_vaciado)
    for t in np.unique(tipo):  # sin incrementos suficientes: el ritmo de su residuo
        k = tipo == t
        conocidos = ritmo[k][~np.isnan(ritmo[k])]
        if len(conocidos):
            dispersion = conocidos.std(ddof=1) if len(conocidos) > 1 else 0.0
            sigma_ritmo[k] = np.where(np.isnan(sigma_ritmo[k]), dispersion, sigma_ritmo[k])
            ritmo[k] = np.where(np.isnan(ritmo[k]), np.median(conocidos), ritmo[k])
    # Si ni el residuo da un ritmo, se proyecta el nivel actual sin crecimiento.
    ritmo, sigma_ritmo = np.nan_to_num(ritmo), np.nan_to_num(sigma_ritmo)

    hoy = n_dias - 1
    nivel = lecturas[hoy].copy()
    sigma_nivel = np.full(n, float(sigma_sensor))
    estimada = np.isnan(nivel)
    for i in np.flatnonzero(estimada):
        con_lectura = np.flatnonzero(~np.isnan(lecturas[:, i]))
        ultima = con_lectura[-1]
        # Un vaciado posterior a la última lectura deja el contenedor a cero.
        desde_dia = ultima + 1 if lectura_tras_vaciado else ultima
        vaciados = desde_dia + np.flatnonzero(vaciado[desde_dia:, i])
        if lectura_tras_vaciado:
            vaciados = vaciados[vaciados <= hoy]
        else:
            vaciados = vaciados[vaciados < hoy]
        if len(vaciados):
            desde, nivel0, sigma0 = vaciados[-1], 0.0, 0.0
        else:
            desde, nivel0, sigma0 = ultima, lecturas[ultima, i], sigma_sensor
        dias = hoy - desde
        nivel[i] = nivel0 + ritmo[i] * dias
        sigma_nivel[i] = hypot(sigma0, sigma_ritmo[i] * dias)

    dias_equivalentes, cv_dia = proyeccion if proyeccion is not None else (h, np.zeros(n))
    a_kg = capacidad / 100
    latente = np.maximum(nivel * a_kg, 0)
    esperado = ritmo * a_kg * dias_equivalentes  # lo que caerá hasta la siguiente ruta
    # Tres fuentes de error: el sensor, el ritmo medio y la suerte de cada día (h días independientes).
    varianza = (
        (sigma_nivel * a_kg) ** 2
        + (sigma_ritmo * a_kg * dias_equivalentes) ** 2
        + (cv_dia * esperado) ** 2 / h
    )
    est = pd.DataFrame(
        {
            "kg_hoy": np.minimum(latente, capacidad),
            "sigma_hoy": sigma_nivel * a_kg,
            "ritmo": esperado / h,
            "kg_siguiente": latente + esperado,
            "sigma_siguiente": np.sqrt(varianza),
        }
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        cv_deposito = np.sqrt(cv_dia**2 / h + np.where(ritmo > 0, sigma_ritmo / ritmo, 0.0) ** 2)
    est["p_desborde"] = _p_desborde(capacidad, nivel * a_kg, sigma_nivel * a_kg, esperado, cv_deposito)
    est["fuente"] = np.where(estimada, "sensor (lectura estimada)", "sensor")
    return est


# Nodos y pesos para promediar sobre el error del sensor (cuadratura de Gauss-Hermite).
_NODOS, _PESOS = np.polynomial.hermite_e.hermegauss(21)
_PESOS = _PESOS / _PESOS.sum()


def _p_desborde(capacidad, nivel_kg, sigma_nivel, esperado, cv_deposito) -> np.ndarray:
    """P(nivel real + depósito hasta la siguiente ruta ≥ capacidad), por contenedor.

    El nivel real es la lectura con un error normal. El depósito es una lognormal, como en
    el modelo de llenado: asimétrica, con días que traen mucho más que la media. Con una
    normal se infravalora justo esa cola, que es la que desborda.
    """
    hueco = (capacidad - nivel_kg)[:, None] - sigma_nivel[:, None] * _NODOS[None, :]  # si el error fuera cada nodo
    s2 = np.log1p(cv_deposito**2)[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        m = np.log(esperado)[:, None] - s2 / 2
        cola = llenado.p_supera(m, np.sqrt(s2), np.maximum(hueco, 1e-9))
    # Sin hueco ya está desbordado; sin depósito previsto o sin incertidumbre, solo decide el hueco.
    determinista = (esperado <= 0)[:, None] | (s2 <= 0)
    cola = np.where(determinista, (np.where(esperado > 0, esperado, 0.0)[:, None] >= hueco), cola)
    cola = np.where(hueco <= 0, 1.0, cola)
    return cola @ _PESOS


def _ritmo_de_lecturas(
    lecturas: np.ndarray, vaciado: np.ndarray, sigma_sensor: float, lectura_tras_vaciado: bool
) -> tuple[np.ndarray, np.ndarray]:
    """(ritmo, sigma) en puntos/día por contenedor; NaN si no hay incrementos suficientes.

    Un incremento es válido si une dos días consecutivos con lectura, no hay vaciado
    entre ambas y ninguna de las dos está saturada.
    """
    actual, previa = lecturas[1:], lecturas[:-1]
    vaciado_entre = vaciado[1:] if lectura_tras_vaciado else vaciado[:-1]
    with np.errstate(invalid="ignore"):
        valido = (
            ~np.isnan(actual) & ~np.isnan(previa) & ~vaciado_entre
            & (actual < SATURACION_PCT) & (previa < SATURACION_PCT)
        )  # fmt: skip
    n = valido.sum(axis=0)
    suma = np.where(valido, actual - previa, 0.0).sum(axis=0)
    # Dentro de un tramo de días seguidos los errores del sensor se cancelan salvo
    # en los extremos: la suma de un tramo tiene varianza 2·sigma², sea cual sea su longitud.
    empieza_tramo = valido & ~np.vstack([np.zeros((1, valido.shape[1]), bool), valido[:-1]])
    tramos = empieza_tramo.sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        ritmo = np.maximum(suma / n, 0.0)
        sigma = sigma_sensor * np.sqrt(2 * tramos) / n
    pocos = n < MIN_INCREMENTOS
    ritmo[pocos], sigma[pocos] = np.nan, np.nan
    return ritmo, sigma


# ----------------------------------------------------------------------------
# Escenario 2: solo el histórico de recogidas
# ----------------------------------------------------------------------------


def _sin_sensores(datos: Datos, cont: pd.DataFrame, fecha: pd.Timestamp, h: pd.Series) -> pd.DataFrame:
    """Modelo de llenado ajustado con las recogidas anteriores a `fecha`. No usa `datos.sensores`."""
    modelo = llenado.ajustar(datos, fecha - pd.Timedelta(days=1))
    ultima = modelo.contenedores.loc[cont.index, "ultima_recogida"]
    return estado_del_modelo(modelo, cont, ultima, fecha, h)


def estado_del_modelo(
    modelo: llenado.ModeloLlenado,
    cont: pd.DataFrame,
    ultima_recogida: pd.Series,
    fecha: pd.Timestamp,
    h: pd.Series,
) -> pd.DataFrame:
    """Estado de cada contenedor según el modelo de llenado, dado cuándo se vació por última vez.

    Lo acumulado cuenta desde el día de la última recogida (o el alta) hasta ayer:
    lo que se deposita el mismo día de la visita queda para el intervalo siguiente.
    """
    siguiente = fecha + pd.to_timedelta(h, unit="D")
    hoy = modelo.acumulado(cont.index, ultima_recogida, fecha)
    sig = modelo.acumulado(cont.index, ultima_recogida, siguiente)

    cap = cont["capacidad_kg"]
    est = pd.DataFrame(index=cont.index)
    # Recién vaciado (cero días): no hay nada dentro todavía.
    est["kg_hoy"] = llenado.media_recortada(hoy["m"], hoy["s"], cap).fillna(0.0)
    est["sigma_hoy"] = llenado.desviacion(hoy["m"], hoy["s"]).fillna(0.0)
    est["kg_siguiente"] = llenado.media(sig["m"], sig["s"])
    est["sigma_siguiente"] = llenado.desviacion(sig["m"], sig["s"])
    est["p_desborde"] = llenado.p_supera(sig["m"], sig["s"], cap)
    est["ritmo"] = (est["kg_siguiente"] - llenado.media(hoy["m"], hoy["s"]).fillna(0.0)) / h
    est["fuente"] = "modelo de llenado"
    return est
