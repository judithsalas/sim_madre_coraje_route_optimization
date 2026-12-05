"""Modelo de llenado para el escenario 2: solo usa el histórico de recogidas.

Idea. Lo que cae cada día en el contenedor i es

    ritmo_i × estacionalidad(mes) × tendencia(año) × fin_de_semana(día)

y una recogida observa la suma de los días transcurridos desde la anterior.

    log ritmo_i = a[tipo] + u[tipo, ubicación] + e_i          (jerárquico)
    log factor diario = mes[tipo] + mes[tipo, ubicación] + γ[tipo]·años + δ·finde

La suma de d días se modela como una lognormal cuya media es la suma de los
factores diarios y cuyo coeficiente de variación baja con los días acumulados
(CV² = c²/d: el ruido diario es independiente y se promedia).

Cómo trata cada trampa del histórico:
  - Dato censurado. Una visita «desbordado» no aporta su peso, sino la
    probabilidad de que lo depositado supere la capacidad: P(L ≥ C).
  - Sin peso. La visita aporta la probabilidad de la banda que indica el estado
    observado (casi vacío < 25 %, medio 25–75 %, lleno 75–100 %).
  - Intervalos irregulares. Cada visita suma exactamente sus días, sean 14, 28 u otros.
  - Poca historia. e_i tiene un prior N(0, τ²): un contenedor nuevo empieza en la
    media de su grupo y se separa de ella a medida que acumula visitas.
  - Incertidumbre. La predicción es una distribución: ruido de la suma más la
    incertidumbre sobre el ritmo del contenedor.

Se ajusta por máxima verosimilitud penalizada (L-BFGS con gradiente analítico).

Dos límites estructurales del histórico, que el modelo declara en vez de esconder:
  - De un contenedor que se desborda SIEMPRE solo se conoce una cota inferior de su
    ritmo. El modelo lo sitúa por encima de la cota, pero no puede saber cuánto: su
    incertidumbre hacia arriba es la del prior.
  - Casi todos los intervalos son múltiplos de 7 días, así que el efecto del fin de
    semana apenas se puede medir. Por eso δ es común a los dos residuos y lleva un
    prior prudente: solo lo informan los pocos intervalos irregulares.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import log_ndtr, ndtr

from .datos import DESBORDADO, Datos

# Estado observado -> fracción de la capacidad (lo, hi), para las visitas sin peso.
BANDAS = {"casi vacío": (0.0, 0.25), "medio": (0.25, 0.75), "lleno": (0.75, 1.0)}

# Desviaciones típicas de los priors, en escala logarítmica. Son débiles: solo fijan
# la escala y encogen lo que los datos no determinan.
SD_UBICACION = 0.5  # efecto de la ubicación sobre el ritmo base
SD_MES_TIPO = 1.0  # estacionalidad común del residuo
SD_MES_UBICACION = 0.3  # desviación estacional de una ubicación (p. ej. colegios en agosto)
SD_TENDENCIA = 0.5  # crecimiento anual
SD_FINDE = 0.3  # efecto del fin de semana (apenas identificable: ver la cabecera)

_LOG_2PI = np.log(2 * np.pi)
_EXACTA, _DESBORDE, _BANDA = 0, 1, 2


# ----------------------------------------------------------------------------
# Distribución predictiva (lognormal en kg)
# ----------------------------------------------------------------------------


def media(m, s):
    """Media de una lognormal de parámetros (m, s)."""
    return np.exp(m + s**2 / 2)


def desviacion(m, s):
    return media(m, s) * np.sqrt(np.expm1(s**2))


def p_supera(m, s, umbral):
    """P(L >= umbral)."""
    return ndtr(-(np.log(umbral) - m) / s)


def media_recortada(m, s, tope):
    """E[min(L, tope)]: lo que se espera encontrar dentro de un contenedor de capacidad `tope`."""
    z = (np.log(tope) - m) / s
    return media(m, s) * ndtr(z - s) + tope * ndtr(-z)


# ----------------------------------------------------------------------------
# Modelo ajustado
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ModeloLlenado:
    hasta: pd.Timestamp  # último día de histórico usado
    origen: pd.Timestamp  # referencia de la tendencia
    # Índice = id. Columnas: tipo, grupo, capacidad_kg, alpha (log ritmo base),
    # var_alpha (incertidumbre de alpha), ultima_recogida, visitas, visitas_exactas.
    contenedores: pd.DataFrame
    tipos: tuple[str, ...]
    grupos: tuple[tuple[str, str], ...]  # (tipo, ubicación)
    efecto_tipo: np.ndarray  # a[tipo]
    efecto_ubicacion: np.ndarray  # u[grupo]
    mes_tipo: np.ndarray  # [tipo, mes]
    mes_ubicacion: np.ndarray  # [grupo, mes]
    tendencia: np.ndarray  # γ[tipo], por año
    finde: float  # δ, común a los residuos
    c: np.ndarray  # c[tipo]: CV de un solo día
    tau: float  # dispersión del ritmo base entre contenedores de un mismo grupo

    def factor_diario(self, grupo: int, fechas: pd.DatetimeIndex) -> np.ndarray:
        """Multiplicador del ritmo base de un grupo en cada fecha."""
        tipo = self.tipos.index(self.grupos[grupo][0])
        mes, anios, finde = _calendario(fechas, self.origen)
        return np.exp(
            self.mes_tipo[tipo, mes]
            + self.mes_ubicacion[grupo, mes]
            + self.tendencia[tipo] * anios
            + self.finde * finde
        )

    def acumulado(self, ids, desde, hasta) -> pd.DataFrame:
        """Distribución de los kg depositados en los días [desde, hasta) de cada contenedor.

        `ids`, `desde` y `hasta` van alineados (los dos últimos pueden ser una sola fecha);
        un mismo id puede repetirse. Devuelve una fila por entrada con: dias, m y s
        (parámetros de la lognormal, con la incertidumbre del ritmo ya incluida en s).
        Con cero días no hay nada depositado y m, s quedan en NaN.
        """
        ids = pd.Index(ids)
        desde = np.broadcast_to(np.asarray(desde, dtype="datetime64[D]"), len(ids))
        hasta = np.broadcast_to(np.asarray(hasta, dtype="datetime64[D]"), len(ids))
        dias = (hasta - desde).astype(int)
        c = self.contenedores.loc[ids]
        grupo = c["grupo"].to_numpy()

        # Un solo calendario para todas las filas: la exposición de cada una es una resta de acumulados.
        origen = desde.min()
        fechas = pd.date_range(origen, periods=max(int((hasta.max() - origen).astype(int)), 1), freq="D")
        acumulado = {g: np.r_[0.0, np.cumsum(self.factor_diario(int(g), fechas))] for g in np.unique(grupo)}
        ini, fin = (desde - origen).astype(int), np.maximum((hasta - origen).astype(int), 0)
        exposicion = np.array([acumulado[g][j] - acumulado[g][i] for g, i, j in zip(grupo, ini, fin)])

        cv = self.c[c["tipo"].map(self.tipos.index).to_numpy()]
        hay = dias > 0
        with np.errstate(divide="ignore", invalid="ignore"):
            s2 = np.log1p(cv**2 / dias)
            m = c["alpha"].to_numpy() + np.log(exposicion) - s2 / 2
            s = np.sqrt(s2 + c["var_alpha"].to_numpy())
        return pd.DataFrame(
            {"dias": np.where(hay, dias, 0), "m": np.where(hay, m, np.nan), "s": np.where(hay, s, np.nan)},
            index=ids,
        )

    def resumen(self) -> dict[str, pd.DataFrame]:
        """Lo que el modelo ha aprendido, en multiplicadores legibles.

        `estacionalidad`: factor de cada mes por tipo y ubicación, con media 1 (el reparto
        interno entre el efecto del residuo y el de la ubicación no es único; su producto sí).
        """
        meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
        tipo_g = [self.tipos.index(t) for t, _ in self.grupos]
        efectivo = np.exp(self.mes_tipo[tipo_g] + self.mes_ubicacion)
        efectivo /= efectivo.mean(axis=1, keepdims=True)
        estacionalidad = pd.DataFrame(
            efectivo, index=pd.MultiIndex.from_tuples(self.grupos, names=["tipo", "ubicacion"]), columns=meses
        )
        # Curva del residuo: media de sus ubicaciones ponderada por número de contenedores.
        n = self.contenedores.groupby("grupo").size().reindex(range(len(self.grupos)), fill_value=0)
        pesos = pd.Series(n.to_numpy(), index=estacionalidad.index)
        por_tipo = estacionalidad.mul(pesos, axis=0).groupby("tipo").sum().div(pesos.groupby("tipo").sum(), axis=0)
        generales = pd.DataFrame(
            {
                "crecimiento_anual_pct": 100 * np.expm1(self.tendencia),
                "finde_frente_a_laborable": np.exp(self.finde),
                "cv_un_dia": self.c,
                "dispersion_entre_contenedores": self.tau,
            },
            index=self.tipos,
        )
        return {"estacionalidad": estacionalidad, "por_tipo": por_tipo, "generales": generales}


def _calendario(fechas: pd.DatetimeIndex, origen: pd.Timestamp):
    mes = fechas.month.to_numpy() - 1
    anios = (fechas - origen).days.to_numpy() / 365.25
    finde = (fechas.day_of_week.to_numpy() >= 5).astype(float)
    return mes, anios, finde


# ----------------------------------------------------------------------------
# Ajuste
# ----------------------------------------------------------------------------


@dataclass
class _Problema:
    """Las visitas y el calendario en vectores, y cómo se reparte el vector de parámetros."""

    n_tipos: int
    n_grupos: int
    n_cont: int
    n_dias: int
    tipo_c: np.ndarray  # tipo de cada contenedor
    grupo_c: np.ndarray  # grupo de cada contenedor
    tipo_g: np.ndarray  # tipo de cada grupo
    mes: np.ndarray  # por día
    anios: np.ndarray
    finde: np.ndarray
    cont_v: np.ndarray  # por visita: contenedor, grupo, tipo, día inicial y final, días
    grupo_v: np.ndarray
    tipo_v: np.ndarray
    ini_v: np.ndarray
    fin_v: np.ndarray
    dias_v: np.ndarray
    clase_v: np.ndarray  # _EXACTA, _DESBORDE o _BANDA
    log_y: np.ndarray  # log kg (exactas), log capacidad (desbordes), log tope de la banda
    log_lo: np.ndarray  # log suelo de la banda (-inf si es cero)

    def __post_init__(self):
        tamanos = {
            "a": self.n_tipos,
            "u": self.n_grupos,
            "e": self.n_cont,
            "mes_t": self.n_tipos * 12,
            "mes_g": self.n_grupos * 12,
            "gamma": self.n_tipos,
            "delta": 1,
            "log_c": self.n_tipos,
        }
        self.cortes, pos = {}, 0
        for nombre, n in tamanos.items():
            self.cortes[nombre] = slice(pos, pos + n)
            pos += n
        self.n_param = pos

    def partes(self, theta: np.ndarray) -> dict[str, np.ndarray]:
        p = {k: theta[c] for k, c in self.cortes.items()}
        p["mes_t"] = p["mes_t"].reshape(self.n_tipos, 12)
        p["mes_g"] = p["mes_g"].reshape(self.n_grupos, 12)
        return p


def _logverosimilitud(m: np.ndarray, s: np.ndarray, pr: _Problema):
    """Por visita: log-verosimilitud y sus derivadas respecto a m y a s."""
    ll, dm, ds = np.empty_like(m), np.empty_like(m), np.empty_like(m)

    k = pr.clase_v == _EXACTA  # densidad lognormal en el peso anotado
    z = (pr.log_y[k] - m[k]) / s[k]
    ll[k] = -pr.log_y[k] - np.log(s[k]) - 0.5 * _LOG_2PI - 0.5 * z**2
    dm[k] = z / s[k]
    ds[k] = (z**2 - 1) / s[k]

    k = pr.clase_v == _DESBORDE  # P(L >= capacidad)
    z = (pr.log_y[k] - m[k]) / s[k]
    log_cola = log_ndtr(-z)
    mills = np.exp(-0.5 * z**2 - 0.5 * _LOG_2PI - log_cola)
    ll[k] = log_cola
    dm[k] = mills / s[k]
    ds[k] = mills * z / s[k]

    k = pr.clase_v == _BANDA  # P(suelo <= L < tope)
    z_hi = (pr.log_y[k] - m[k]) / s[k]
    z_lo = (pr.log_lo[k] - m[k]) / s[k]
    finito = np.isfinite(z_lo)
    z_lo0 = np.where(finito, z_lo, 0.0)
    f_hi = np.exp(-0.5 * z_hi**2 - 0.5 * _LOG_2PI)
    f_lo = np.where(finito, np.exp(-0.5 * z_lo0**2 - 0.5 * _LOG_2PI), 0.0)
    prob = np.maximum(ndtr(z_hi) - np.where(finito, ndtr(z_lo0), 0.0), 1e-300)
    ll[k] = np.log(prob)
    dm[k] = -(f_hi - f_lo) / (s[k] * prob)
    ds[k] = -(f_hi * z_hi - f_lo * z_lo0) / (s[k] * prob)
    return ll, dm, ds


def _predictor(theta: np.ndarray, pr: _Problema):
    """m y s de cada visita, y las piezas intermedias que necesita el gradiente."""
    p = pr.partes(theta)
    alpha = p["a"][pr.tipo_c] + p["u"][pr.grupo_c] + p["e"]
    eta = (
        p["mes_t"][pr.tipo_g][:, pr.mes]
        + p["mes_g"][:, pr.mes]
        + np.outer(p["gamma"][pr.tipo_g], pr.anios)
        + p["delta"][0] * pr.finde
    )
    f = np.exp(eta)  # [grupo, día]
    acum = np.concatenate([np.zeros((pr.n_grupos, 1)), np.cumsum(f, axis=1)], axis=1)
    exposicion = acum[pr.grupo_v, pr.fin_v] - acum[pr.grupo_v, pr.ini_v]
    cv2 = np.exp(2 * p["log_c"])[pr.tipo_v] / pr.dias_v
    s2 = np.log1p(cv2)
    s = np.sqrt(s2)
    m = alpha[pr.cont_v] + np.log(exposicion) - s2 / 2
    return p, alpha, f, exposicion, cv2, s, m


def _objetivo(theta: np.ndarray, pr: _Problema, tau: float):
    """Menos log-posterior y su gradiente."""
    p, _, f, exposicion, cv2, s, m = _predictor(theta, pr)
    ll, dm, ds = _logverosimilitud(m, s, pr)

    grad = np.zeros(pr.n_param)
    g_alpha = np.bincount(pr.cont_v, weights=dm, minlength=pr.n_cont)
    grad[pr.cortes["a"]] = np.bincount(pr.tipo_c, weights=g_alpha, minlength=pr.n_tipos)
    grad[pr.cortes["u"]] = np.bincount(pr.grupo_c, weights=g_alpha, minlength=pr.n_grupos)
    grad[pr.cortes["e"]] = g_alpha

    # d m / d (parámetro diario) = media de la variable del día, ponderada por su factor.
    # peso[g, t] = suma de (dℓ/dm)/exposición de las visitas del grupo g que cubren el día t.
    w = dm / exposicion
    saltos = np.zeros((pr.n_grupos, pr.n_dias + 1))
    np.add.at(saltos, (pr.grupo_v, pr.ini_v), w)
    np.add.at(saltos, (pr.grupo_v, pr.fin_v), -w)
    fw = f * np.cumsum(saltos, axis=1)[:, : pr.n_dias]

    g_mes_g = np.stack([np.bincount(pr.mes, weights=fw[g], minlength=12) for g in range(pr.n_grupos)])
    g_mes_t = np.zeros((pr.n_tipos, 12))
    np.add.at(g_mes_t, pr.tipo_g, g_mes_g)
    grad[pr.cortes["mes_g"]] = g_mes_g.ravel()
    grad[pr.cortes["mes_t"]] = g_mes_t.ravel()
    grad[pr.cortes["gamma"]] = np.bincount(pr.tipo_g, weights=fw @ pr.anios, minlength=pr.n_tipos)
    grad[pr.cortes["delta"]] = (fw @ pr.finde).sum()

    # s depende de log c, y m depende de s (−s²/2).
    ds_dlogc = cv2 / (s * (1 + cv2))
    grad[pr.cortes["log_c"]] = np.bincount(
        pr.tipo_v, weights=(ds - dm * s) * ds_dlogc, minlength=pr.n_tipos
    )

    valor, grad = -ll.sum(), -grad
    for nombre, sd in (
        ("e", tau),
        ("u", SD_UBICACION),
        ("mes_t", SD_MES_TIPO),
        ("mes_g", SD_MES_UBICACION),
        ("gamma", SD_TENDENCIA),
        ("delta", SD_FINDE),
    ):
        x = theta[pr.cortes[nombre]]
        valor += 0.5 * np.sum(x**2) / sd**2
        grad[pr.cortes[nombre]] += x / sd**2
    return valor, grad


def _preparar(datos: Datos, hasta: pd.Timestamp):
    cont = datos.contenedores
    hist = datos.historico[datos.historico["fecha"] <= hasta]
    tipos = tuple(sorted(cont["tipo"].unique()))
    grupos = tuple(sorted(set(zip(cont["tipo"], cont["ubicacion"]))))
    pos_grupo = {g: i for i, g in enumerate(grupos)}
    ids = cont.index
    pos_cont = {cid: i for i, cid in enumerate(ids)}

    tipo_c = cont["tipo"].map(tipos.index).to_numpy()
    grupo_c = np.array([pos_grupo[g] for g in zip(cont["tipo"], cont["ubicacion"])])
    tipo_g = np.array([tipos.index(t) for t, _ in grupos])

    inicio = hist["fecha"] - pd.to_timedelta(hist["dias_desde_ultima"], unit="D")
    origen = min(inicio.min(), cont["fecha_alta"].min())
    n_dias = (hasta - origen).days + 1
    mes, anios, finde = _calendario(pd.date_range(origen, periods=n_dias, freq="D"), origen)

    cont_v = hist["id"].map(pos_cont).to_numpy()
    capacidad = hist["id"].map(cont["capacidad_kg"]).to_numpy()
    kg = hist["kg_recogidos"].to_numpy()
    estado = hist["estado_observado"].to_numpy()

    desborde = estado == DESBORDADO
    exacta = ~desborde & ~np.isnan(kg)
    clase = np.where(desborde, _DESBORDE, np.where(exacta, _EXACTA, _BANDA))
    lo = np.array([BANDAS.get(e, (0.0, 1.0))[0] for e in estado])
    hi = np.array([BANDAS.get(e, (0.0, 1.0))[1] for e in estado])
    with np.errstate(divide="ignore", invalid="ignore"):
        log_y = np.where(exacta, np.log(kg), np.where(desborde, np.log(capacidad), np.log(hi * capacidad)))
        log_lo = np.log(lo * capacidad)

    pr = _Problema(
        n_tipos=len(tipos), n_grupos=len(grupos), n_cont=len(ids), n_dias=n_dias,
        tipo_c=tipo_c, grupo_c=grupo_c, tipo_g=tipo_g, mes=mes, anios=anios, finde=finde,
        cont_v=cont_v, grupo_v=grupo_c[cont_v], tipo_v=tipo_c[cont_v],
        ini_v=(inicio - origen).dt.days.to_numpy(), fin_v=(hist["fecha"] - origen).dt.days.to_numpy(),
        dias_v=hist["dias_desde_ultima"].to_numpy(dtype=float),
        clase_v=clase, log_y=log_y, log_lo=log_lo,
    )  # fmt: skip
    return pr, hist, tipos, grupos, origen


def _inicial(pr: _Problema) -> np.ndarray:
    theta = np.zeros(pr.n_param)
    exactas = pr.clase_v == _EXACTA
    for t in range(pr.n_tipos):
        k = exactas & (pr.tipo_v == t)
        theta[pr.cortes["a"]][t] = np.log(np.exp(pr.log_y[k]).sum() / pr.dias_v[k].sum())
    theta[pr.cortes["log_c"]] = np.log(0.8)
    return theta


def _minimizar(theta0: np.ndarray, pr: _Problema, tau: float) -> np.ndarray:
    res = minimize(
        _objetivo, theta0, args=(pr, tau), jac=True, method="L-BFGS-B",
        options={"maxiter": 2000, "maxfun": 5000},
    )  # fmt: skip
    if not res.success:
        raise RuntimeError(f"El ajuste del modelo de llenado no ha convergido: {res.message}")
    return res.x


def ajustar(datos: Datos, hasta: pd.Timestamp) -> ModeloLlenado:
    """Ajusta el modelo con las visitas hasta `hasta` (incluido). No usa los sensores."""
    hasta = pd.Timestamp(hasta)
    pr, hist, tipos, grupos, origen = _preparar(datos, hasta)

    # Primera pasada con un prior muy abierto, para medir cuánto se separan de verdad
    # los contenedores de la media de su grupo; segunda pasada con esa dispersión.
    theta = _minimizar(_inicial(pr), pr, tau=1.0)
    e = theta[pr.cortes["e"]]
    tau = float(np.clip(1.4826 * np.median(np.abs(e - np.median(e))), 0.15, 1.0))
    theta = _minimizar(theta, pr, tau)

    p, alpha, _, _, _, s, m = _predictor(theta, pr)
    # Incertidumbre de alpha: curvatura de la log-posterior respecto a alpha (por diferencias).
    # Un desborde dice «al menos tanto» pero no acota por arriba, que es el lado que decide
    # el riesgo de desborde: por eso su curvatura no cuenta como información.
    paso = 1e-4
    _, dm_mas, _ = _logverosimilitud(m + paso, s, pr)
    _, dm_menos, _ = _logverosimilitud(m - paso, s, pr)
    curvatura = -(dm_mas - dm_menos) / (2 * paso)
    curvatura[pr.clase_v == _DESBORDE] = 0.0
    informacion = np.bincount(pr.cont_v, weights=curvatura, minlength=pr.n_cont) + 1 / tau**2

    cont = datos.contenedores
    ultima = hist.groupby("id")["fecha"].max().reindex(cont.index).fillna(cont["fecha_alta"])
    tabla = pd.DataFrame(
        {
            "tipo": cont["tipo"],
            "grupo": pr.grupo_c,
            "capacidad_kg": cont["capacidad_kg"],
            "alpha": alpha,
            "var_alpha": 1 / informacion,
            "ultima_recogida": ultima,
            "visitas": np.bincount(pr.cont_v, minlength=pr.n_cont),
            "visitas_exactas": np.bincount(pr.cont_v[pr.clase_v == _EXACTA], minlength=pr.n_cont),
        },
        index=cont.index,
    )
    return ModeloLlenado(
        hasta=hasta, origen=origen, contenedores=tabla, tipos=tipos, grupos=grupos,
        efecto_tipo=p["a"].copy(), efecto_ubicacion=p["u"].copy(),
        mes_tipo=p["mes_t"].copy(), mes_ubicacion=p["mes_g"].copy(),
        tendencia=p["gamma"].copy(), finde=float(p["delta"][0]),
        c=np.exp(p["log_c"]), tau=tau,
    )  # fmt: skip
