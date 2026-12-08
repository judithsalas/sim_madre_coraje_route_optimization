# Madre Coraje · Rutas de recogida en Jerez

![Course](https://img.shields.io/badge/course-SIM-blue)
![Year](https://img.shields.io/badge/year-2026-lightgrey)
![Data](https://img.shields.io/badge/data-synthetic-orange)

Solución del caso Madre Coraje del módulo «Rutas de recogida y logística inversa» (4º de Matemáticas, UAX). Rediseña la recogida de 60 contenedores de textil y 30 de aceite de cocina usado en Jerez de la Frontera, con los contenedores sensorizados y sin sensores.

**Autores:** Judith M.ª Salas García y Álvaro Santamaría.

**Demo en línea:** [simmadrecorajerouteoptimization-web-eight.vercel.app](https://simmadrecorajerouteoptimization-web-eight.vercel.app). Es el front de este repositorio, publicado sin cambios; para verlo no hay que instalar nada.

**Conclusión.** El sensor más barato ya está en el camión: es su báscula.

- Decidir cada día qué se recoge con un modelo de llenado, en lugar de seguir rutas fijas, ahorra 6.920 € al año (un 29 %), evita 309 desbordes y recupera 28 toneladas más.
- Las rutas del lunes 23/11/2026 son las óptimas, y está demostrado.
- Los sensores no compensan hoy, ni en los 90 contenedores ni en una parte. Compensarían si costaran menos de 18,19 € al año por sensor; cuestan 54,60 €.

## Contenido

1. [Ejecutar el proyecto](#1-ejecutar-el-proyecto)
2. [Resultados](#2-resultados)
3. [Decisiones adoptadas](#3-decisiones-adoptadas)
4. [Cómo funciona](#4-cómo-funciona)
5. [Estructura del repositorio](#5-estructura-del-repositorio)
6. [Supuestos](#6-supuestos)
7. [El caso y los datos](#7-el-caso-y-los-datos)

## 1. Ejecutar el proyecto

Un único comando, desde la carpeta del repositorio:

```bash
python run.py
```

En macOS y Linux el intérprete puede llamarse `python3`. Donde haya `make`, `make run` hace lo mismo.

La primera vez crea el entorno virtual `.venv` e instala las dependencias. Después calcula el plan del día, guarda los resultados en [`resultados/`](resultados/) y abre el front en el navegador, servido en `http://127.0.0.1:8000`. El comando sigue en marcha mientras se usa la página; se cierra con Ctrl+C.

| Requisito | Para qué |
|---|---|
| Python 3.11 o superior | Lo único que hay que tener instalado. |
| Conexión a internet | La primera vez, para instalar las dependencias; después, solo para el fondo del mapa. |

El front es una página estática, [`web/index.html`](web/index.html), y los datos que pinta ya están en el repositorio: también se puede abrir con doble clic, sin ejecutar nada. Abierta así, el mapa se ve sin el callejero de fondo, porque OpenStreetMap solo lo entrega a páginas servidas por http; por eso el comando único sirve la página en lugar de abrir el fichero.

La misma página está publicada en <https://simmadrecorajerouteoptimization-web-eight.vercel.app>, con la [vista de la delegada](https://simmadrecorajerouteoptimization-web-eight.vercel.app/?vista=delegada) y la [vista del conductor](https://simmadrecorajerouteoptimization-web-eight.vercel.app/?vista=conductor). Se vuelve a publicar sola con cada cambio en la rama `main`.

Otros comandos:

| Comando | Qué hace |
|---|---|
| `make test` | Lanza las pruebas (47). |
| `make simular` | Recalcula el año simulado de cada política. Tarda unos 3 minutos; el resultado ya está guardado. |
| `make servir` | Sirve el front en la red local, para abrir la hoja del conductor desde un móvil: `http://<ip-del-ordenador>:8000/?vista=conductor&residuo=TEX`. |

## 2. Resultados

Los resultados están en tres sitios:

| Dónde | Qué hay |
|---|---|
| El front, [`web/index.html`](web/index.html) | Todo, de forma interactiva: mapa, rutas, modelo, sensores y diagnóstico. |
| [`resultados/`](resultados/) | Los mismos resultados en CSV: hojas de ruta del día, indicadores, diagnóstico, validación del modelo, año simulado y valor del sensor por contenedor. |
| Este apartado | El resumen, pregunta a pregunta. |

### 2.1. Diagnóstico de las rutas fijas en 2025 (pregunta 1)

| | Textil | Aceite |
|---|---:|---:|
| Visitas | 1.395 | 383 |
| Kg recogidos | 191.832 | 30.651 |
| Visitas a contenedores casi vacíos | 6,7 % | 4,2 % |
| Visitas con desbordamiento | 19,6 % | 17,8 % |
| Km aproximados | 3.408 | 1.341 |
| Coste de las rutas | 8.567 € | 2.405 € |
| Coste de los desbordes | 8.220 € | 1.360 € |
| Coste de ruta por kg | 0,045 € | 0,078 € |
| Coste por kg contando los desbordes | 0,088 € | 0,123 € |

La misma política produce a la vez desbordes y visitas inútiles porque trata igual a contenedores muy distintos. En textil, 9 contenedores se desbordan en más de la mitad de sus visitas y 20 no se desbordan nunca, y todos se visitan cada 14 días.

### 2.2. Rutas del lunes 23/11/2026 (preguntas 2 y 3)

| Plan | Contenedores | Viajes | Kg | Km | Hora de fin | Coste de ruta | Desbordes esperados |
|---|---:|---:|---:|---:|---:|---:|---:|
| Escenario 1 · textil | 10 | 2 | 2.021 | 32,6 | 10:58 | 76,08 € | 0,19 |
| Escenario 1 · aceite | 4 | 1 | 398 | 21,3 | 09:22 | 34,30 € | 0,10 |
| Escenario 2 · textil | 14 (1 de paso) | 2 | 2.307 | 32,2 | 11:21 | 84,00 € | 0,40 |
| Escenario 2 · aceite | 6 (2 de paso) | 1 | 559 | 21,4 | 09:30 | 37,16 € | 0,05 |

Las cuatro son óptimas demostradas. Frente al vecino más cercano, la ruta de textil sin sensores baja de 40,4 a 32,2 km y de 92,25 € a 84,00 €.

Sin sensores se recogen 8 de los 10 contenedores de textil que piden los sensores y los 4 de aceite. Las hojas de ruta completas están en [`resultados/`](resultados/).

### 2.3. Validación del modelo de llenado (pregunta 3)

Validación temporal, ajustando hasta el 31/08/2026 y prediciendo las 427 recogidas posteriores. La referencia es el ritmo medio de cada contenedor por los días transcurridos. La alarma salta con una probabilidad de desborde del 10 % o más, que es el riesgo máximo aceptado (apartado 4.3).

| | Modelo | Referencia |
|---|---:|---:|
| Error medio | 15,6 kg | 21,9 kg |
| Sesgo | +1,9 kg | −10,4 kg |
| Desbordes anticipados (de 91) | 91 | 73 |
| Falsas alarmas | 74 | 22 |
| Desbordes que esperaba | 94,6 | 38,7 |

Frente a las lecturas reales del 23/11/2026, que no se usan para estimar, el modelo se equivoca de media 17,5 kg por contenedor en textil y 5,1 kg en aceite.

### 2.4. Sensores sí o no (pregunta 4)

| | Rutas fijas | Dinámico sin sensores | Dinámico con 90 sensores | Híbrido (3 sensores) |
|---|---:|---:|---:|---:|
| Visitas a contenedores | 1.950 | 2.177 | 1.768 | 2.125 |
| Km recorridos | 5.693 | 6.472 | 6.123 | 6.435 |
| Desbordes | 388 | 79 | 71 | 82 |
| Kg recogidos | 253.324 | 281.472 | 281.238 | 281.507 |
| Kg perdidos por desborde | 29.784 | 1.485 | 917 | 1.515 |
| Coste de las rutas | 12.903 € | 14.542 € | 13.155 € | 14.385 € |
| Coste de los desbordes | 10.849 € | 2.290 € | 2.045 € | 2.389 € |
| Coste de los sensores | 0 € | 0 € | 4.901 € | 163 € |
| **Coste total** | **23.752 €** | **16.832 €** | **20.101 €** | **16.937 €** |

- **El salto está en el calendario dinámico, no en los sensores.** Pasar de rutas fijas a decidir con el modelo de llenado ahorra 6.920 € al año (un 29 %), evita 309 desbordes y recupera 28.148 kg más: 24.825 kg de ropa y 3.322 kg de aceite, que son unos 3,6 millones de litros de agua sin contaminar.
- **Sensorizar los 90 contenedores no compensa.** Los sensores ahorran 1.632 € al año de operación (410 visitas y 8 desbordes menos) y cuestan 4.901 €.
- **Sensorizar una parte tampoco compensa hoy.** De media un sensor ahorra 26 € al año en un contenedor de textil y 2 € en uno de aceite, frente a los 54,60 € que cuesta. Solo tres contenedores rozan ese umbral (TEX-028, TEX-023 y TEX-046), y al simular el híbrido con ellos el ahorro no se confirma.
- **Si se hiciera un piloto**, el criterio sería el ahorro que deja el sensor en cada contenedor. Los primeros son de dos clases: los muy rápidos, que el modelo visita de más por prudencia (TEX-028 pasa de 95 a 62 visitas al año), y aquellos donde el modelo se equivoca y se desbordan (TEX-023 pasa de 2,6 a 0,6 desbordes).

### 2.5. Sensibilidad (pregunta 6)

El parámetro que decide es el coste anual del sensor. La decisión cambia en estos valores:

| Coste anual por sensor | Qué compensa |
|---|---|
| 54,60 € (hoy: 165 € de instalación y 1,80 € al mes) | 3 contenedores, con un beneficio de 37 € que no se confirma al simularlo |
| 45 € | 8 contenedores |
| 33 € | 18 contenedores |
| 21,60 € (solo la cuota, instalación gratis) | 35 contenedores; los 90 siguen sin compensar |
| 18,19 € o menos | Los 90 contenedores |

Con la cuota actual de 1,80 € al mes, sensorizar los 90 no compensa ni con la instalación gratis. Dicho de otro modo, los sensores se pagan evitando visitas: compensarían en los 90 si una visita más costara unos 11 €, y en esta red cuesta 3,36 €. Eso apunta a redes más dispersas que la de Jerez. El front permite mover el precio y ver el resultado al momento.

El valor por contenedor tiene ruido de simulación (unos 6 € de error típico) y la curva suma ahorros individuales, así que es una aproximación.

### 2.6. Producto (pregunta 5)

El front tiene dos vistas sobre el mismo plan. Se cambia de una a otra con el selector de la cabecera o con la dirección.

**Qué ve el conductor por la mañana**

Su hoja de ruta, pensada para el móvil (`?vista=conductor&residuo=TEX`):

- **De un vistazo:** cuántas paradas y viajes tiene, los kg previstos y a qué hora vuelve.
- **Avisos:** las paradas de la zona centro, que solo admiten carga hasta las 11:00, y lo que se aplaza.
- **La ruta en orden:** cada parada con su hora de llegada, el contenedor, el barrio, los kg previstos y un enlace para llegar. Cada viaje termina con la vuelta a la base y la carga con la que vuelve.
- **El parte de recogida:** marca cada parada al hacerla y apunta lo que marca la báscula y cómo estaba el contenedor. Lo apuntado se guarda en el móvil y se descarga con el mismo formato que el histórico de recogidas.
- **El mapa** con sus paradas numeradas y la hoja de ruta descargable.

El parte cierra el círculo: lo que el conductor pesa hoy es lo que el modelo de llenado aprende mañana. Sin sensores, la báscula del camión es el sensor.

**Qué ve la delegada**

- **Los dos vehículos a la vez:** contenedores, viajes, kg, km, hora de fin, coste y desbordes esperados de cada uno, con su ruta dibujada como una línea de paradas.
- **Avisos del día:** contenedores que ya están llenos, lecturas de sensor que no han llegado, lo que no cabe en la jornada y los desbordes que se esperan entre lo que no se recoge.
- **Plan del día:** el mapa con los contenedores coloreados por nivel y las rutas por viaje, la hoja de ruta y el motivo de cada parada.
- **Modelo de llenado:** si el modelo acierta, qué ha aprendido y cuánto se equivoca frente a los sensores.
- **Sensores sí o no:** el año simulado con cada política y el precio al que compensaría un sensor, que se puede mover.
- **Rutas fijas:** el diagnóstico del sistema actual.

**Qué cambiaría para las 20 naves y los 1.512 contenedores**

- **Una planificación por nave.** Son unos 76 contenedores por nave, el tamaño de este caso, así que el motor sirve nave a nave sin cambios de fondo. El problema diario seguiría resolviéndose de forma exacta; donde una nave supere los 25 candidatos al día entra la heurística, que ya está.
- **Flota.** Aquí hay un vehículo por residuo. Con varios por nave, el modelo de rutas pasa de un camino a uno por vehículo, con las mismas restricciones.
- **Distancias y tiempos reales.** Sustituir la línea recta por 1,35 por distancias y tiempos de carretera, con sus franjas horarias y sus zonas restringidas de cada ciudad.
- **Modelo de llenado por delegación.** La estructura jerárquica ya admite un nivel más: cada ciudad con su calendario (ferias, festivos, vacaciones) y cada contenedor nuevo partiendo de los parecidos de su ciudad.
- **Datos y operación.** Una base de datos en lugar de ficheros, el parte del conductor entrando solo desde el móvil, también sin cobertura, y el modelo reajustándose cada mes. Usuarios con su papel: conductor, delegada, dirección.
- **Sensores, nave a nave.** La misma simulación dice dónde compensan: donde una visita más cueste del orden de 11 €, es decir, en redes dispersas.

## 3. Decisiones adoptadas

| Decisión | En lugar de | Por qué |
|---|---|---|
| Un solo motor para los dos escenarios; solo cambia la información de la que parte | Dos soluciones separadas | La diferencia entre escenarios queda reducida a lo que se quiere medir: lo que vale la información del sensor. |
| Modelo de llenado ajustado por máxima verosimilitud, con los desbordes como datos censurados | Ritmo medio de cada contenedor por los días transcurridos | El peso anotado en un desborde es la capacidad, no lo depositado. El ritmo medio deja sin anticipar 18 de los 91 desbordes de la validación; el modelo, ninguno. |
| Modelo jerárquico: cada contenedor parte de la media de su grupo | Tratar aparte los contenedores con poca historia | Los tres contenedores nuevos tienen predicción desde el primer día, con más incertidumbre. |
| Regla en dos niveles: obligatorio con un 10 % de riesgo; por debajo, solo si compensa | Un umbral de nivel de llenado, o decidir todo por precio | El precio puro dejaba sin recoger un contenedor con un 39 % de riesgo, contra el nivel de servicio. El 10 % sale de los costes y es el umbral de menor coste en la validación. |
| Rutas resueltas de forma exacta, como programa lineal entero | Solo una heurística | El problema de un día es pequeño (de 4 a 15 contenedores) y así se demuestra que la ruta es óptima. La heurística queda de respaldo. |
| Solver HiGHS, que trae SciPy | OR-Tools | Evita una dependencia más, que además no tenía versión estable para la versión de Python usada. |
| Con sensores, el sensor da el nivel y el modelo de llenado la proyección | Proyectar a ritmo constante | El ritmo constante ignora el fin de semana y la variabilidad diaria, e infravalora el riesgo de desborde. |
| Comparar políticas simulando un año en un gemelo digital | Multiplicar el coste de un día por los días de ruta | Lo que se recoge hoy cambia lo que hay mañana. El gemelo se contrasta con 2025: 17,8 % de desbordes en textil frente al 19,6 % real. |
| No recomendar sensores, tampoco en una parte | Sensorizar los 90, o un híbrido | Un sensor ahorra de media 26 € al año en textil y 2 € en aceite, y cuesta 54,60 €. Al simular el híbrido, el ahorro no se confirma. |
| Front en HTML estático, con los datos ya calculados | Una aplicación con servidor | Se abre con doble clic y funciona en un móvil. Dos vistas: delegada y conductor. |
| `python run.py` como único comando | `make`, que no existe en todos los sistemas | Solo necesita Python y funciona igual en Windows, macOS y Linux. |
| Datos originales intactos y semillas fijas | — | Todo resultado se regenera con el mismo comando y da lo mismo. |

## 4. Cómo funciona

### 4.1. Un motor, dos escenarios

Los dos escenarios comparten el mismo motor. `estimacion.py` devuelve para cada contenedor la misma tabla (kg, ritmo, incertidumbre y probabilidad de desborde antes de la siguiente ruta), y la regla de recogida, las rutas y el front trabajan sobre ella sin saber de qué escenario viene.

- **Escenario 2, sin sensores.** Todo sale del modelo de llenado, ajustado solo con el histórico de recogidas.
- **Escenario 1, con sensores.** El sensor dice cuánto hay y a qué ritmo ha crecido, y el modelo de llenado aporta la forma de la proyección: qué días vienen y cuánto varía lo que se deposita de un día a otro.

### 4.2. Modelo de llenado

Lo que cae cada día en un contenedor se modela como un producto de factores:

```text
depósito diario = ritmo del contenedor × estacionalidad del mes × tendencia anual × fin de semana
```

Una recogida observa la suma de los días transcurridos desde la anterior. Esa suma se trata como una lognormal cuya dispersión relativa baja con los días acumulados. El modelo se ajusta por máxima verosimilitud penalizada.

| Trampa del histórico | Cómo se trata |
|---|---|
| Dato censurado | Una visita «desbordado» no aporta su peso, sino la probabilidad de que lo depositado supere la capacidad. |
| Visitas sin peso | Aportan la probabilidad de la banda que indica el estado observado (casi vacío < 25 %, medio 25–75 %, lleno 75–100 %). |
| Intervalos irregulares | Cada visita suma exactamente sus días, sean 14, 28 u otros. |
| Estacionalidad | Un factor por mes para cada residuo, más una desviación por tipo de ubicación (así aparecen los colegios en verano). |
| Tendencia | Crecimiento anual por residuo. |
| Poca historia | El ritmo de cada contenedor parte de la media de su grupo (residuo y ubicación) y se separa de ella según acumula visitas. |
| Incertidumbre | La predicción es una distribución: ruido de la suma más incertidumbre sobre el ritmo del contenedor. |

Dos límites que el histórico impone y que el modelo declara:

- **Contenedores que se desbordan siempre.** Solo se conoce una cota inferior de su ritmo. El modelo los sitúa por encima de esa cota, con la incertidumbre del grupo.
- **Fin de semana.** Casi todos los intervalos son múltiplos de 7 días, así que su efecto apenas se puede medir. Se estima con un único parámetro común a los dos residuos.

### 4.3. Regla de recogida

La regla es la misma en los dos escenarios; solo cambia de dónde sale la probabilidad de desborde antes de la siguiente ruta (del sensor o del modelo de llenado).

- **Obligatorio.** Probabilidad de desborde del 10 % o más. Es el nivel de servicio: se recoge hoy salvo que no quepa en la jornada, y entonces se aplaza lo menos urgente.
- **De paso.** Por debajo del 10 %, se recoge solo si desviarse a por él cuesta menos que su desborde esperado (probabilidad × coste de un desborde). Lo decide el optimizador junto con la ruta.

El 10 % sale de los costes. Compensa adelantar una visita cuando `probabilidad × coste del desborde > coste de una parada más`. En las rutas del 23/11/2026 una parada más cuesta de media 2,76 € en textil y 1,96 € en aceite, frente a 30 € y 20 € del desborde: el punto de equilibrio es el 9 % y el 10 %. Además, es el umbral de menor coste total en la validación del modelo (en aceite el mínimo está en el 20 %, con diferencias de pocos euros), y el coste apenas cambia entre el 10 % y el 20 %.

### 4.4. Modelo matemático de rutas

Conjuntos: contenedores candidatos `N`, obligatorios `B ⊆ N` y zona restringida `R ⊆ N`. `O` es la salida de la base y `E` la llegada.

| Variable | Significado |
|---|---|
| `x_ij ∈ {0,1}` | El vehículo va de `i` a `j` directamente. |
| `z_ij ∈ {0,1}` | Va de `i` a `j` pasando por la base a descargar. |
| `f_a ≥ 0` | Kg a bordo en el arco `a`. |
| `g_a ≥ 0` | Contenedores que quedan por visitar al recorrer `a`. |
| `t_j ≥ 0` | Minuto de llegada a `j`. |
| `y_j` | Suma de los arcos que entran en `j`: vale 1 si `j` se recoge. |

Objetivo: minimizar el coste de la ruta (km del vehículo y horas de conductor, incluidos vaciados y descargas) más la penalización de los opcionales que no se recogen.

| Restricción | Formulación |
|---|---|
| Un solo camino | Sale un arco de `O` y entra uno en `E`. |
| Continuidad y servicio | En cada contenedor entra lo mismo que sale; `y_j = 1` si `j ∈ B`, `y_j ≤ 1` si no. |
| Carga | Lo que sale de `j` menos lo que le llega directo es `kg_j · y_j`; `f_a ≤ Q · x_a`. Al pasar por la base la carga vuelve a cero. |
| Varios viajes | Los arcos `z_ij` descargan en la base, así que no hay que fijar de antemano cuántos viajes hay. |
| Sin ciclos sueltos | Lo que llega a `j` del flujo `g` menos lo que sale es `y_j`. |
| Jornada | La suma de los minutos de los arcos usados no supera las 7 horas (no hay esperas). |
| Ventana del centro | `t_j ≥ t_i + minutos_ij − M · (1 − x_ij)` y `t_j + vaciado ≤ 11:00` si `j ∈ R`. |

**Exacta o heurística**

Se resuelve de forma **exacta** con el solver HiGHS que trae SciPy, porque el problema de un día es pequeño (entre 4 y 15 candidatos) y así se puede afirmar que la ruta es la óptima. El orden entre viajes solo importa por la ventana del centro: primero se resuelve el modelo sin ella, que es más pequeño, y solo si sus viajes no se pueden ordenar para cumplirla se resuelve el modelo completo.

La **heurística** (construcción voraz y mejora local) queda como respaldo: se usa con más de 25 candidatos o si el solver agota el tiempo, y es la que escalaría a una red mayor. En tres de los cuatro casos del día encuentra el óptimo; en el cuarto se queda un 8 % por encima.

### 4.5. Gemelo digital y simulación

Comparar un solo día no basta: hay que ver qué pasa cuando cada política decide durante un año. Para eso se usa un **gemelo digital** de la red, que genera lo que se deposita cada día en cada contenedor con la estacionalidad, la tendencia y el fin de semana del modelo de llenado, y con el ritmo de cada contenedor que resulta de fundir el histórico y los sensores, cada fuente pesada por su precisión. Usar los sensores aquí no rompe la regla del escenario 2: el gemelo es el árbitro, no el algoritmo.

El gemelo se contrasta repitiendo en él las visitas reales del histórico, en las mismas fechas y a los mismos contenedores:

| 2025 | Visitas desbordadas | Visitas casi vacías | Kg por visita |
|---|---:|---:|---:|
| Textil, real | 19,6 % | 6,7 % | 137,6 |
| Textil, gemelo | 17,8 % | 6,0 % | 135,9 |
| Aceite, real | 17,8 % | 4,2 % | 79,9 |
| Aceite, gemelo | 17,8 % | 3,9 % | 79,8 |

Después se simulan 52 semanas desde el 23/11/2026 con cada política. Todas se enfrentan a los mismos depósitos y usan la misma regla y las mismas rutas heurísticas; solo cambia la información con la que deciden. Sin sensores, el modelo de llenado se reajusta cada cuatro semanas con las recogidas que la propia política genera. Las cifras son la media de ocho repeticiones.

## 5. Estructura del repositorio

| Ruta | Qué hace |
|---|---|
| `run.py` | El comando único: prepara el entorno, calcula y abre el front. |
| `src/madre_coraje/config.py` | Todos los parámetros del enunciado. El análisis de sensibilidad se hace moviéndolos aquí. |
| `src/madre_coraje/datos.py` | Carga y valida los cuatro ficheros sin modificarlos. |
| `src/madre_coraje/estimacion.py` | Estado de cada contenedor (kg, ritmo, incertidumbre y riesgo de desborde). Misma tabla para los dos escenarios. |
| `src/madre_coraje/llenado.py` | Modelo de llenado, ajustado solo con el histórico. |
| `src/madre_coraje/validacion.py` | Validación temporal del modelo y contraste con los sensores. |
| `src/madre_coraje/seleccion.py` | Regla que decide qué es obligatorio recoger hoy y qué es opcional. |
| `src/madre_coraje/rutas.py` | Modelo exacto de rutas, heurística, cálculo de horarios y comprobación de restricciones. |
| `src/madre_coraje/planificador.py` | Une las piezas: plan del día, indicadores y hoja de ruta. |
| `src/madre_coraje/diagnostico.py` | Indicadores de las rutas fijas. |
| `src/madre_coraje/simulacion.py` | Gemelo digital de la red, simulación de un año con cada política y valor del sensor por contenedor. |
| `src/madre_coraje/exportar.py` | Ejecuta el motor y deja los resultados en `web/datos.js` y en `resultados/`. |
| `web/` | Front en HTML, CSS y JavaScript sin dependencias de compilación: vista de la delegada y vista del conductor. |
| `resultados/` | Resultados en CSV. Se regeneran con el comando único. |
| `data/raw/` | Los cuatro ficheros del caso, sin modificar. |
| `data/processed/simulacion_anual.json` | Resultados guardados de la simulación anual. Se regeneran con `make simular`. |
| `tests/` | Pruebas de datos, restricciones, modelo de llenado, optimizador de rutas, simulación y resultados. |
| `docs/assignment/ENUNCIADO.pdf` | El enunciado del caso. |

## 6. Supuestos

1. **Lecturas de sensores.** La lectura de las 06:00 de un día con recogida ya refleja el vaciado (así aparece en los datos). El error de una lectura se trata como una desviación típica de 4 puntos.
2. **Ritmo con sensores.** Incremento medio diario de las últimas cuatro semanas, sin contar los días de recogida ni las lecturas saturadas (96 % o más). Del histórico solo se usan las fechas de recogida.
3. **Proyección con sensores.** Lo que caerá hasta la siguiente ruta sigue la misma distribución asimétrica que en el modelo de llenado, con su efecto de fin de semana y su variabilidad diaria.
4. **Lectura que no llega.** Se parte de la última disponible y se le suma el ritmo.
5. **Días de depósito.** Lo acumulado cuenta desde el día de la última recogida hasta la víspera de la visita.
6. **Carga del vehículo.** Se usan los kg esperados a las 06:00, sin añadir lo depositado hasta la hora de la visita.
7. **Zona centro.** El vaciado debe terminar antes de las 11:00.
8. **Coste del conductor.** Se paga por las horas de ruta, desde las 08:00 hasta el fin de la última descarga.
9. **Desbordes esperados.** Suma de las probabilidades de desborde antes de la siguiente ruta de los contenedores que hoy no se recogen.
10. **Prioridad.** Si no cabe todo lo obligatorio, se admite de más a menos urgente mientras exista una ruta válida. La comprobación es prudente: usa la construcción voraz.
11. **Diagnóstico.** Los km de las rutas fijas se reconstruyen con el vecino más cercano, y las visitas sin peso se rellenan con la mediana anual del contenedor.
12. **Simulación.** Un desborde se cuenta una vez por ciclo, cuando el contenedor llega a su capacidad antes de ser recogido. Las rutas fijas siguen su calendario sin festivos ni cancelaciones. Si la carga real no cabe en el vehículo, el conductor vuelve a la base antes de la parada que lo desborda. El coste de los sensores incluye la instalación repartida en sus cinco años de vida.
13. **Agua.** Los kg de aceite se pasan a litros con una densidad de 0,92 kg por litro; un litro vertido contamina unos 1.000 litros de agua.

## 7. El caso y los datos

El enunciado completo está en [`docs/assignment/ENUNCIADO.pdf`](docs/assignment/ENUNCIADO.pdf). En resumen: la delegación de Madre Coraje en Jerez recoge 60 contenedores de textil y 30 de aceite desde una única base en Guadalcacín, con un camión y una furgoneta. Hoy sigue rutas fijas por sectores, cada 14 días el textil y cada 28 el aceite, y quiere pasar a un calendario dinámico. Hay que planificar el lunes 23 de noviembre de 2026 en dos escenarios, con sensores y sin ellos, y decidir si compensa sensorizar.

Los conjuntos de datos originales se encuentran en el directorio [`data/raw/`](data/raw/).

| Archivo | Descripción | Escenario |
|---|---|---|
| `contenedores.csv` | Inventario de contenedores y base logística. | 1 y 2 |
| `historico_recogidas.csv` | Histórico de visitas y recogidas realizadas. | 2 y diagnóstico |
| `lecturas_sensores.csv` | Lecturas diarias de los sensores de llenado. | 1 y comprobación posterior del 2 |
| `matriz_distancias.csv` | Distancias entre los puntos de la red. | 1 y 2 |

### 7.1. Inventario de contenedores

**Archivo:** [`contenedores.csv`](data/raw/contenedores.csv)

Contiene la información de los 90 contenedores y de la base logística.

| Variable | Descripción |
|---|---|
| `id` | Identificador único del contenedor o de la base. |
| `tipo` | Tipo de residuo: `TEX`, `ACE` o `BASE`. |
| `barrio` | Barrio en el que se encuentra el contenedor. |
| `ubicacion` | Tipo de ubicación del contenedor. |
| `lat` | Latitud. |
| `lon` | Longitud. |
| `capacidad_kg` | Capacidad útil en kilogramos. |
| `zona_restringida` | Indica si existen restricciones horarias de acceso. |
| `sector_actual` | Sector asignado en el sistema actual de recogida. |
| `fecha_alta` | Fecha de instalación del contenedor. |

El identificador `BASE` corresponde a la base logística de Guadalcacín.

### 7.2. Histórico de recogidas

**Archivo:** [`historico_recogidas.csv`](data/raw/historico_recogidas.csv)

Contiene 3.689 visitas realizadas entre el 4 de noviembre de 2024 y el 20 de noviembre de 2026.

Cada fila representa una visita a un contenedor.

| Variable | Descripción |
|---|---|
| `fecha` | Fecha de la recogida. |
| `id` | Identificador del contenedor. |
| `tipo` | Tipo de residuo. |
| `kg_recogidos` | Kilogramos recogidos durante la visita. |
| `estado_observado` | Estado del contenedor en el momento de la recogida. |
| `dias_desde_ultima` | Días transcurridos desde la recogida anterior. |

Consideraciones:

- Los pesos ausentes corresponden a visitas en las que la báscula no registró el peso.
- Cuando un contenedor está desbordado, los kilogramos registrados no representan necesariamente todo el material depositado.
- Los intervalos entre recogidas pueden variar debido a festivos y cancelaciones.
- Algunos contenedores se instalaron durante el periodo analizado y disponen de menos observaciones.
- Todos los contenedores existentes al inicio de la simulación se vaciaron el 1 de noviembre de 2024.

### 7.3. Lecturas de sensores

**Archivo:** [`lecturas_sensores.csv`](data/raw/lecturas_sensores.csv)

Contiene las lecturas diarias de los sensores entre el 28 de septiembre y el 23 de noviembre de 2026, realizadas a las 06:00.

| Variable | Descripción |
|---|---|
| `fecha_hora` | Fecha y hora de la lectura. |
| `id` | Identificador del contenedor. |
| `tipo` | Tipo de residuo. |
| `nivel_pct` | Porcentaje de llenado registrado. |

Los sensores presentan un margen de error de ±4 puntos porcentuales. Aproximadamente un 2 % de las lecturas diarias no llega.

Una lectura ausente no implica que el contenedor esté vacío.

### 7.4. Matriz de distancias

**Archivo:** [`matriz_distancias.csv`](data/raw/matriz_distancias.csv)

Contiene las distancias, expresadas en kilómetros, entre todos los puntos de la red, incluyendo los contenedores y la base logística.

Las distancias se han calculado aplicando un factor de 1,35 a la distancia en línea recta.

Este factor ya está incorporado en los datos y no debe aplicarse nuevamente.

### 7.5. Naturaleza de los datos

Los datos operativos utilizados en este proyecto son sintéticos y han sido generados con fines exclusivamente docentes.

Las coordenadas, ubicaciones, tasas de llenado y costes simulados no representan necesariamente la operación real de Madre Coraje.

Los archivos originales deberán conservarse sin modificaciones. Cualquier transformación, limpieza o procesamiento deberá realizarse mediante código reproducible.

### 7.6. Parámetros operativos

#### Vehículos y contenedores

| Parámetro | Textil | Aceite |
|---|---:|---:|
| Capacidad del contenedor | 220 kg | 130 kg |
| Capacidad del vehículo | 1.400 kg | 600 kg |
| Coste por kilómetro | 0,42 € | 0,26 € |
| Tiempo de vaciado | 6 min | 4 min |
| Tiempo de descarga en la base | 20 min | 15 min |
| Coste por desbordamiento | 30 € | 20 € |

#### Parámetros generales

| Parámetro | Valor |
|---|---|
| Velocidad media | 25 km/h |
| Coste del conductor | 21 €/hora |
| Inicio de jornada | 08:00 |
| Fin de jornada | 15:00 |
| Horario de acceso a la zona centro | 08:00–11:00 |
| Recogida dinámica de textil | Lunes, miércoles y viernes |
| Recogida dinámica de aceite | Lunes |

#### Sensores

| Parámetro | Valor |
|---|---:|
| Coste de instalación por sensor | 165 € |
| Coste mensual por sensor | 1,80 € |
| Vida útil | 5 años |
| Precisión | ±4 puntos porcentuales |
| Lecturas diarias ausentes | 2 % |

### 7.7. Restricciones

La solución desarrollada deberá respetar las siguientes condiciones:

1. **Capacidad:** ningún viaje podrá superar la carga útil del vehículo.
2. **Jornada:** los vehículos deberán salir de la base a las 08:00 y regresar, habiendo descargado, antes de las 15:00.
3. **Ventanas horarias:** los contenedores situados en la zona centro únicamente podrán atenderse entre las 08:00 y las 11:00.
4. **Nivel de servicio:** se deberá minimizar el riesgo de que los contenedores se desborden antes de la siguiente oportunidad de recogida.
5. **Prioridad:** cuando no sea posible recoger todos los contenedores seleccionados, deberán aplazarse los menos urgentes e identificarse en los resultados.

Cada vehículo podrá realizar varios viajes durante una misma jornada, regresando a la base para descargar antes de iniciar un nuevo viaje.
