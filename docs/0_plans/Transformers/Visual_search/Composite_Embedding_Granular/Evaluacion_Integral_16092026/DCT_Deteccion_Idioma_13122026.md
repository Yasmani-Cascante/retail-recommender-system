# DCT — Detección de idioma: por qué el francés sale en español (R-48) y relación con la puerta (R-20)

**Fecha**: 13/12/2026 · **Fase 1 del orden de trabajo del 13/12** (diagnóstico; sin desplegar) · **Estado**: diagnóstico cerrado, diseño pendiente de decisión [Y]

Etiquetas: [V] verificado · [H] hipótesis · [Y] decisión de Yasmani.

## 1. Por qué ahora

El orden de trabajo del 13/12 [Y] puso esta fase primero:
- R-63 (validación del 13/12, sonda N2) mostró que el problema de idioma afecta a todas las frases deterministas
  (R-41, R-60 y R-63): salen en el idioma que decide el sistema, no en el de la clienta.
- El sistema se probará en Suiza (mercado francófono, además de alemán e italiano).
- R-39 (arranque en frío) queda para una sesión dedicada al final, porque aún no hay clientes reales [Y].

## 2. Evidencia de producción [V]

Las respuestas guardadas en todas las sondas con `lang=fr` (carpetas `r32_enrutado_26112026/*`):

| Camino | Respuesta en francés | Respuesta en español |
|---|---|---|
| productos | 61 | **22** |
| página tal cual | 40 (3 demasiado cortas para clasificar) | 0 |
| modelo | 6 | 0 |

Las 22 respuestas en español vienen de solo 2 preguntas:
- «la robe Antonieta rouge est disponible en S ?» (R-48, 04/12);
- «le sac seau en cuir, retrait en point relais possible ?» (N2 de R-63).

## 3. Causa [V, código y laboratorio]

1. **El texto manda sobre lo que pide la petición.** `routers/mcp_router.py` (l. 671–694): «TEXTO > BODY > HEADER».
   Si `detect_language_from_text` decide algo, se ignora el `language` del cuerpo. El widget envía como `language` el
   idioma del **navegador** (`navigator.language`, `src/frontend/src/services/api.ts` l. 254), no el que se escribe.
   Por eso el texto va primero: es el arreglo de abril para clientes que escriben en español con el navegador en
   inglés.
2. **El detector decide con una sola pista.** `utils/language_detection.py` usa patrones por idioma y el «modo laxo»:
   1 punto frente a 0 basta. La lista española contiene palabras que también son francesas:
   - `\b(lo|le)\b`: «**le** sac seau…» → es=1, fr=0 → español;
   - `que`, `disponible`: «la robe … **disponible** en S ?» → español.
3. **La lista francesa es pequeña**: no conoce sac, cuir, robe, rouge, retrait, possible…
4. Con el mismo mecanismo, las preguntas en alemán o italiano casi nunca se deciden por el texto: hoy deciden por el
   navegador.

Escala, con el detector real y las **3405 preguntas** de todas las sondas (idioma conocido; `preguntas_idioma.json`
sha256 `afd3e43d`):

| Idioma | Decide el texto | Idioma final mal (navegador = idioma escrito) | Idioma final mal (navegador en otro idioma) |
|---|---|---|---|
| es (1146) | 92 % | 0,0 % | 7,5 % |
| en (1130) | 95 % | 0,0 % | 5,0 % |
| fr (1129) | 75 % | **5,2 %** (59, todos a español) | **30,0 %** |

Patrones culpables en los 59: `le` (49) y `que` (20). La segunda columna es el caso real de Suiza: una clienta que
escribe en francés con el navegador en alemán o en español.

## 4. R-20 (la puerta) es independiente [V]

`has_specific_entities(query, sub_intent)` no recibe el idioma: arreglar R-48 no cambia qué preguntas pasan al modelo
y, por tanto, no cambia la exposición a errores de fidelidad. El DCT de fidelidad (23/11) ya advirtió que abrir la
puerta al francés aumenta esa exposición («la puerta mala protege por accidente»). **R-20 va aparte**, con el banco
de fidelidad. Producción solo tiene 19 registros con `kb_had_specific_entities` (desde R-61): no basta para medirla.

## 5. Opciones medidas en el laboratorio [V]

Mismo corpus. «Mejor caso»: navegador = idioma escrito. «Peor caso»: navegador en otro idioma (es→en, en→es, fr→es).

| Opción | es mal (mejor / peor) | en mal | fr mal | Coste |
|---|---|---|---|---|
| O0 actual | 0,0 / 7,5 % | 0,0 / 5,0 % | 5,2 / 30,0 % | — |
| O1 quitar le/que/disponible de la lista española | 0,0 / 8,0 % | 0,0 / 5,0 % | 0,5 / 18,0 % | parche |
| O2 lingua | 0,7 / 4,6 % | 0,0 / 1,9 % | 0,0 / 2,7 % | +292 MB |
| py3langid 0.2.2 (compatible con numpy 1.x) | 0,8 / 1,2 % | 0,8 / 1,8 % | 1,4 / 2,2 % | 780 KB; falla en «¿de qué material es?» |
| A py3langid 0.4.0 (es/en/fr, 0,7) | 0,1 / 0,5 % | 0,0 / 0,4 % | 0,1 / 0,6 % | 4,5 MB |
| **B' marcas exclusivas + py3langid 0.4.0 (es/en/fr/de/it; T=0,6, U=0,9)** | **0,0 / 0,7 %** | **0,0 / 0,4 %** | **0,2 / 0,5 %** | 4,5 MB, 0,05 ms |

Detalles de B':
- **Marcas exclusivas** (deciden solas):
  - español: `¿ ¡ ñ`;
  - francés: inversión («est-ce», «Acceptez-vous», «Puis-je», «respire-t-il»), contracciones (d' l' j' qu'…) y ê û ô œ.
- Después, **py3langid** con los 5 idiomas que acepta el router: es/en/fr si la probabilidad es ≥ 0,6; de/it solo si
  es ≥ 0,9. Si no llega, None, y decide el navegador, como hoy.
- Con el modelo limitado a es/en/fr (opción A), 6 de 14 preguntas en alemán o italiano se forzaban a inglés o
  español; con B', 0 de 14 empeoran. Muestra pequeña [H]: se amplía en la validación.
- Lo que queda mal son saludos de una palabra («hola», «hi»): decide el navegador, como hoy.

**Compatibilidad con producción** [V]:
- py3langid 0.4.0 declara `numpy>=2.0`, y producción tiene `numpy==1.23.5` (Python 3.11).
- Probado con la combinación exacta (Python 3.11 + numpy 1.23.5, instalado con `--no-deps`): **0 de 3405 etiquetas
  distintas y diferencia de probabilidad 0** frente a numpy 2; ningún aviso de numpy.
- Licencia BSD-3. Carga del modelo: unos 60 ms, una vez por instancia.

**Riesgo de sobreajuste** [H]: los umbrales se eligieron sobre este mismo corpus. Hace falta un conjunto independiente,
congelado antes de medir, como r61w para R-61.

## 6. Decisiones pendientes [Y]

1. **Diseño**: B' (recomendado) frente a O1 (el parche de la lista, insuficiente: 18 % en el peor caso en francés).
2. **Cómo llega py3langid al contenedor** (pip no puede resolver `py3langid==0.4.0` con `numpy==1.23.5`):
   - (a) **copiarlo dentro del repo** (`src/api/utils/_vendor/py3langid/`: código, modelo de 4,5 MB y LICENSE): sin
     tocar el Dockerfile ni el entorno local; la versión queda congelada;
   - (b) una línea `pip install --no-deps py3langid==0.4.0` en el Dockerfile y en el entorno local.
3. **Validación independiente**: un conjunto nuevo (por ejemplo 60 por idioma es/en/fr y 20 de/it), con frases cortas,
   sin tildes, con nombres de producto en español dentro de frases francesas o inglesas («Antonieta», «Mercado Pago»),
   congelado antes de medir.

## 7. Siguiente (fase 2, tras la decisión)

- Implementación de B' en `detect_language_from_text` (un solo punto: lo usan el chat, `/kb` y las demás rutas), con
  interruptor.
- Pruebas unitarias y validación independiente.
- Paquete de despliegue con la **alerta R-64** (métrica de logs + política de alerta para `policy_ficha_stale`), que es
  configuración disjunta y va con su propio criterio.
- Criterio de producción: las 2 preguntas que hoy fallan, en francés, y controles es/en con el navegador en otro idioma
  («aceptan Paypal?» con navegador `en` sigue en español).

## 8. Evidencia (carpeta `idioma_diag_13122026`)

| Fichero | Qué es |
|---|---|
| `preguntas_idioma.json` (afd3e43d) | 3405 preguntas con su idioma, de todas las sondas |
| `banco_idioma.py`, `_o3.py`, `_o3_prod.py`, `_o5_prod.py`, `_o6_prod.py`, `_o7_prod.py`, `_final.py`, `_b2.py` | bancos de cada opción |
| `resultado_banco_idioma*.txt` | resultados de cada banco |
| `pred_numpy1.json`, `pred_numpy2.json`, `predicciones_py3langid.py` | comparación numpy 1.23.5 frente a 2.x |

**Lección 7.127**: antes de añadir una dependencia, medirla con la combinación exacta de producción (versión de Python,
numpy fijado). Lo que declara un paquete (`numpy>=2.0`) puede ser más estricto que lo que necesita de verdad, pero eso
se demuestra comparando resultados, no se supone.

## 9. Decisiones y laboratorio de la fase 2 (13/12, 17:15-18:30) [V]

**Decisiones [Y 13/12]**:
- Diseño **B'**.
- py3langid **copiado dentro del repo** (opción 1), tras explicar en sencillo la diferencia con `pip --no-deps`.
- Validación independiente **como en r61w**: prompt `idioma_validacion_13122026/prompt_conjunto_idioma.txt`
  (sha256 `afe10ed9`), ejecutado por Yasmani en tres modelos distintos. 220 mensajes por conjunto: 60 en es/en/fr y
  20 en de/it; cada idioma es/en/fr en 5 tipos (normal, corta, sin tildes, nombres en español, palabras compartidas).

**Ajuste de Claude dentro de B'** (comunicado a Yasmani): al implementarlo, «aceptan Paypal?» salía `None`. Con el
navegador en inglés, eso habría deshecho el arreglo de abril para clientes que escriben en español. Se añadió una
**capa 3**: si el modelo no está seguro, decide el detector de patrones anterior. Orden final: marcas exclusivas →
modelo → detector anterior → None (decide el cuerpo de la petición o el navegador). Resultado en el corpus, en el
peor caso: es **0,3 %**, en **0,3 %**, fr **0,4 %** (B' solo: 0,7 / 0,4 / 0,5 %; hoy: 7,5 / 5,0 / 30 %). de/it: 0 de 14
empeoran.

**Dos problemas encontrados antes de que llegaran a producción**:
1. **`.gitignore` (línea 40, `data/`) habría dejado el modelo fuera del commit**: el paquete lo guarda en
   `py3langid/data/` (`git check-ignore -v` en el repo). La imagen se habría construido sin modelo; con el
   interruptor encendido, el aviso `lang_detect_model_unavailable` y vuelta al detector anterior, sin error visible.
   Solución: el modelo va en `_vendor/py3langid/modelo/` (comprobado que git no lo ignora) y se carga con su ruta
   explícita.
2. **Memoria**: el modelo ocupa 4,5 MB comprimido y 68 MB descomprimido. Al cargarlo, py3langid lo descomprime en
   un fichero temporal (en Cloud Run, `/tmp` está en memoria). Medido: **+109 MB de memoria residente** por proceso,
   una vez. El servicio tiene un límite de 2 GiB y no hay ninguna medición del uso actual del monolito en la
   documentación [H]. El paquete de despliegue lo medirá antes (guardia) y después.

**Cambios en el laboratorio** (base = HEAD `db5da94`; `language_detection.py` y `mcp_router.py` iguales al repo):

| Fichero | sha256 antes | sha256 nuevo |
|---|---|---|
| src/api/utils/language_detection.py | 5809353a | 95a87d9f |
| src/api/utils/_vendor/__init__.py | (nuevo) | e4ef75a2 |
| src/api/utils/_vendor/py3langid/ (`__init__.py`, `langid.py`, `modelio.py`, `LICENSE`, `modelo/model.npz.xz`) | (nuevo) | idénticos al wheel oficial 0.4.0 (sha256 en el README) |
| src/api/utils/_vendor/py3langid/README_VENDOR.md | (nuevo) | b5a63765 |
| tests/unit/test_r48_language_model.py | (nuevo) | 51886bf2 |

En `language_detection.py`:
- el detector anterior pasa a llamarse `_detect_language_regex`, **sin cambios**;
- `detect_language_from_text` decide con B' si `LANG_DETECT_MODEL_ENABLED=true` (apagado si falta);
- el modelo se carga una vez, con un candado para los hilos;
- si no se puede cargar: aviso `lang_detect_model_unavailable` una sola vez y detector anterior; nunca lanza
  excepciones.

`mcp_router.py` no cambia: la jerarquía sigue siendo TEXTO > cuerpo de la petición > cabecera > por defecto.

**Pruebas**:
- `test_r48_language_model.py`: **66 pruebas**. Cubren los sha256 de los ficheros copiados, el modelo fuera de
  `data/`, preguntas reales, las 3 capas, el interruptor (apagado = idéntico al anterior), el modelo que no se puede
  cargar, la jerarquía de la petición y el rendimiento (< 5 ms; medido 0,05 ms).
- Sin el cambio fallan 35 de las 66.
- La implementación da lo mismo que el banco: **0 diferencias en 3405 preguntas**.
- Lista de despliegue: **1166 en verde** con el interruptor apagado y también encendido (1079 + 66 + 21 de
  `test_kb_router_logging.py`).
- Las 66 pasan también con **Python 3.11 + numpy 1.23.5** (como producción), con los avisos de numpy tratados como
  errores.

**Logs para la alerta R-64** [V, `logs_despues_r63p.json`]: los logs de la aplicación llegan a Cloud Logging como
`jsonPayload.event`, en `run.googleapis.com/stdout`. El filtro de la métrica será
`resource.type="cloud_run_revision" AND resource.labels.service_name="retail-recommender" AND
jsonPayload.event:"policy_ficha_stale"`. El `gcloud` estable ya tiene `monitoring policies create`. Listar los
canales de notificación solo está en beta: hay que decidir si la alerta avisa por email [Y].

**Pendiente**: los tres JSON del conjunto de validación → congelarlos por sha256 → medir con criterios fijados antes
→ paquete de despliegue (detección B' + alerta R-64, con guardia de memoria) → producción.

## 10. Validación independiente 1, R-48b y criterios de la ronda 2 (13/12, 17:18-17:45) [V]

### 10.1 Validación 1: B' cumple 2 de 4 criterios

Carpeta `idioma_validacion_13122026`. Criterios escritos **antes** de medir (`criterios_validacion_idioma.md`
`47445034`, 17:18).
- **Conjunto `conjunto_idioma_validacion.json` (`f08c219f`):** 652 mensajes de tres IA (Perplexity A `f8609f13`,
  Gemini B `1fca9fb6`, GPT C `f59f5cec`).
  - Al de GPT solo se le quitó el escape markdown; el original es `3c1fd9fe`.
  - Se quitaron 8 mensajes repetidos entre IA. Ninguno estaba en el corpus de ajuste.
- **Medición:** Python 3.11 + numpy 1.23.5, con el código real del laboratorio (`medir_validacion_idioma.py`
  `89281faa`, resultado `resultado_validacion_idioma.txt` `4017a0df`).

Errores (idioma final distinto del idioma del mensaje), HOY → B':

| Idioma (n) | Mejor caso | Peor caso |
|---|---|---|
| es (178) | 0 → 0 | 33 (18,5 %) → 3 (1,7 %) |
| en (178) | 0 → 1 (0,6 %) | 21 (11,8 %) → 12 (6,7 %) |
| fr (178) | 22 (12,4 %) → 3 (1,7 %) | 78 (43,8 %) → 10 (5,6 %) |
| de (59) | 10 → 0 | 59 (100 %) → 4 (6,8 %) |
| it (59) | 14 → 5 | 59 (100 %) → 12 (20,3 %) |

**Resultado:**
- (v1) **NO CUMPLE**: francés, peor caso, 5,6 % (límite 3 %).
- (v2) **NO CUMPLE**: inglés, peor caso, 6,7 %; español cumple con 1,7 %.
- (v3) **cumple**: el mejor caso no empeora.
- (v4) **cumple**: alemán e italiano, no peor que hoy.

**Causas:**
1. **Mensajes cortos que B' no decide: 32 de los 41 errores del peor caso.** Ejemplos: «silver necklaces», «baskets
   blanches 41», «disponible en S ?». Cuando B' no decide, decide el navegador.
   - Este conjunto tiene un **24,2 %** de mensajes de 1 a 4 palabras.
   - El corpus de ajuste tenía un **2,5 %**. Por eso daba entre 0,3 y 0,4 %.
2. **Hallazgo nuevo: el apóstrofo italiano.** `c'`, `d'` y `l'` también existen en italiano («per l'inverno», «c'è»).
   Por eso 4 mensajes italianos se forzaban a francés, en los dos escenarios.
3. Unas 5 decisiones equivocadas por escenario, por ejemplo «split payments available?» → francés.

**Decisión [Y 13/12]: arreglar antes de desplegar** y volver a medir con los mismos criterios en una ronda 2. El
conjunto 1 ya se ha visto, así que **pasa a ser de desarrollo**.

Otras decisiones [Y 13/12]:
- **Extractor de fichas v2 → fase 5**, antes del banco del carril 3. Sigue el orden acordado el 07/12, que lo pone
  antes de R-52.
  - R-64 es el aviso y el extractor v2 es la solución: la página cambia → el extractor propone → el código comprueba
    → Yasmani aprueba.
  - Al reordenar las fases el 13/12 se había quedado fuera: corregido.
- **La alerta R-64 avisará por email.**

### 10.2 R-48b, desarrollo (corpus 3405 + conjunto 1 de 652)

Carpeta `idioma_desarrollo_r48b_13122026`: `variantes.py` `c9a495ea`, `variantes2.py` `29b5452b`, resultado
`desarrollo_r48b_variantes.txt` `fd5b1fe2`. La variante base reproduce el código real: 0 diferencias.

1. **Apóstrofo: `c'`, `d'` y `l'` dejan de ser marca exclusiva del francés.** Siguen siéndolo `j'`, `qu'`, `n'`, `s'`,
   `m'` y `t'`.
   - Italiano: mejor caso 8,5 → **1,7 %**; peor caso 20,3 → **13,6 %**.
   - En el corpus no cambia ninguna respuesta en es/en/fr: el modelo ya reconoce esos textos como franceses.
2. **Mensajes cortos: ninguna regla del detector llega al 3 %.** Ni siquiera ajustándola sobre los mismos fallos.
   - La mejor deja el peor caso en inglés en 6 de 178 (3,4 %) y en francés en 8 de 178 (4,5 %).
   - Muchos son ambiguos de verdad: «disponible en S ?» y «dispo en M ?» se escriben igual en español y en francés.
3. **Memoria de idioma de la conversación [Y 13/12, «Apóstrofo + memoria de conversación»].** Si el mensaje no dice su
   idioma, se usa el del último mensaje **anterior** de la clienta en la misma sesión que sí lo dice. Si ninguno lo
   dice, decide el navegador, como hasta ahora.
   - La sesión ya guarda esas preguntas (`MCPConversationContext.turns[].user_query`).
   - Aviso dado antes de medir: v1/v2 medidos con mensajes **aislados** seguirán sin cumplirse.

### 10.3 R-48b, implementación en el laboratorio

| Fichero | sha256 R-48 | sha256 R-48 + R-48b |
|---|---|---|
| src/api/utils/language_detection.py | 95a87d9f | 32c8cdbb |
| src/api/routers/mcp_router.py | 35cc24dd (= repo) | 9e8337eb |
| tests/unit/test_r48_language_model.py | 51886bf2 | 3ce07815 |
| tests/unit/test_r48b_language_memory.py | (nuevo) | 8dc85404 |

- **`language_detection.py`:**
  - la marca francesa ya no incluye `c'`, `d'` ni `l'`;
  - función nueva `language_from_conversation_turns(turns, ...)`: revisa como mucho los 6 turnos anteriores, del más
    reciente al más antiguo; acepta objetos o dicts; nunca lanza (aviso `lang_history_error`);
  - interruptor `LANG_DETECT_HISTORY_ENABLED`, apagado si falta.
- **`mcp_router.py`:** bloque nuevo **después** de cargar la sesión (PASO 1). El idioma se decide antes de cargarla,
  pero entre los dos puntos `detected_language` solo se usa en logs.
  - Jerarquía: TEXTO > CONVERSACIÓN > cuerpo > cabecera > por defecto.
  - Evento de log `lang_from_history` con `lang`, `replaced` y `replaced_method`.
- **Fallo encontrado por la prueba del endpoint real (lección 7.123):** la primera versión del log usaba argumentos
  `%s`. El logger del router es **structlog**, que no los acepta: `TypeError`, y la petición entera acababa en el
  `except`, es decir, en error para la clienta. Corregido con evento y campos con nombre, como en el resto del código.
- **Pruebas:**
  - `test_r48b_language_memory.py`, 48 pruebas: apóstrofo, la función de memoria, y el **endpoint real**
    `POST /v1/mcp/conversation` (solo se sustituyen el gestor de sesiones y el handler).
  - Contra el código de HEAD fallan 40 de las 48.
  - En `test_r48`, «d'autres couleurs ?» sale de la lista de marcas: ahora lo decide el modelo, que sigue diciendo
    fr.
  - Lista de despliegue: **1214 en verde** con los interruptores apagados y también encendidos.
  - Con Python 3.11 + numpy 1.23.5: 107 en verde, todas salvo las 7 del router (necesitan la app completa).
  - `tests/integration/test_mcp_router_di_migration.py` falla igual con y sin el cambio (12 errores de entorno del
    laboratorio).

### 10.4 Ronda 2: criterios fijados antes de recibir los datos

Carpeta `idioma_validacion2_13122026`: `criterios_validacion_idioma_ronda2.md` `d43e1f76`.
- **Prompts:** mensajes sueltos con el mismo prompt `afe10ed9`; conversaciones con `prompt_conversaciones_idioma.txt`
  `bbea98f1` (por IA: 26 conversaciones en es/en/fr y 6 en de/it).
- **Medidor:** `medir_ronda2_idioma.py` `dcea4dbf`, a través del endpoint real del router.
- **Comprobación de entorno:** `comprobar_py311.py` `ae2d0347`, que exige 0 diferencias con Python 3.11 +
  numpy 1.23.5. Probado: 1328 decisiones, 0 diferencias; con una decisión alterada a propósito, la detecta.

**Criterios:**
- Mensajes sueltos: v1-v4 sin cambios.
- Conversaciones, con memoria frente a sin memoria:
  - (v5) «mismo_idioma», peor caso: ≤ 3 % en es/en/fr y menos que sin memoria;
  - (v6) de/it: con memoria no peor que sin ella;
  - (v7) «cambio_idioma»: la memoria no tapa al texto (con memoria no peor que sin ella);
  - (v8) mejor caso: con memoria no peor que sin ella, en todo.

**Pendiente:** Yasmani genera la ronda 2 → congelar → medir → paquete de despliegue (B' + R-48b + alerta R-64 por
email, con guardia de memoria) → producción.

## 11. Ronda 2, R-48c y criterios de la ronda 3 (13/12, 19:00-19:40) [V]

### 11.1 Ronda 2: se cumplen 6 de 8 criterios

Carpeta `idioma_validacion2_13122026`. El prompt de mensajes sueltos que usó Yasmani es el mismo fichero
(`afe10ed9` en las dos carpetas).
- **Congelado antes de medir** (`congelar_ronda2.py` `8b62fa21`, registro `congelado_ronda2_registro.txt`
  `26538c20`):
  - **Mensajes sueltos** (`0838548a`): quedan 629. Fuera: 28 que ya estaban en el conjunto 1, 3 repetidos entre IA
    y 1 vacío (Perplexity `es_051`).
  - Repeticiones de la ronda 1 por IA: 6,8 / 3,2 / 2,7 %. Ninguna supera el 20 %.
  - **Conversaciones** (`618d82b0`): quedan 270; todas cumplen el formato.
  - Reparación mecánica: Gemini puso `lang: "cambio_idioma"` y no puso `tipo` en sus 12 conversaciones de cambio
    en/fr. El idioma se tomó del id.
- **Medición:** `resultado_ronda2_idioma.txt` `d4e45746`. La comprobación con Python 3.11 + numpy 1.23.5 da
  2338 decisiones y **0 diferencias**.

**Mensajes sueltos, peor caso (HOY → R-48b):** es 14,2 → 1,1 %, en 14,8 → 2,4 %, fr 49,4 → **3,5 %**, de 100 → 8,6 %,
it 100 → 12,5 %. Mejor caso: fr 12,9 → 0,6 %.
- **(v1) NO CUMPLE**: 6 errores de 170 en francés; el límite permite 5.
- **(v2), (v3) y (v4) cumplen.**

**Conversaciones «mismo idioma», peor caso (sin memoria → con memoria):** es 20 → 0 %, en 43,3 → 1,7 %,
fr 45 → **15 %**, de 50 → 0 %, it 77,8 → 0 %.
- **(v5) NO CUMPLE** por el francés.
- **(v6), (v7) y (v8) cumplen.** La memoria nunca tapó al texto ni empeoró nada.

**Causa de v5:** los 10 errores (9 fr y 1 en) son iguales en los dos escenarios, así que decide **el texto, y se
equivoca**. La memoria solo entra cuando el texto no decide, de modo que no llegaba a actuar. Hay dos causas:
1. **El modelo, «seguro» y equivocado:** «dispo en M ?» → es (0,90), «Code promo cumulable ?» → es (0,62),
   «tee-shirt blanc S» → en (0,68).
2. **El detector anterior (capa 3), con una sola palabra:** «stock ?», «robe midi», «Disponible en S ?» → es.

**Decisión [Y 13/12]: «R-48c ahora y ronda 3».**

### 11.2 R-48c: un mensaje corto sin marca toma el idioma de la conversación

**Regla:** en mitad de una conversación, un mensaje de 1 a 4 palabras **sin marca exclusiva** toma el idioma de la
conversación antes que el que diga su texto.
- Palabras = tramos de letras o cifras: «dispo en M ?» tiene 3.
- Marcas exclusivas: ¿ ¡ ñ, la inversión francesa, `j'`, `qu'`…
- Sin mensajes anteriores no cambia nada: el arreglo de abril («aceptan Paypal?» → es) se mantiene.
- **Coste conocido:** quien cambia de idioma con un mensaje corto y sin marca recibe la respuesta en el idioma
  anterior.
- Interruptor propio: `LANG_DETECT_HISTORY_SHORT_ENABLED`. Solo actúa si la memoria también está encendida.

**Cambios en el laboratorio:**

| Fichero | R-48b | R-48 + R-48b + R-48c |
|---|---|---|
| src/api/utils/language_detection.py | 32c8cdbb | 84a308aa |
| src/api/routers/mcp_router.py | 9e8337eb | b3d42e20 |
| tests/unit/test_r48b_language_memory.py | 8dc85404 | 892cdaa3 (el evento lleva `rule`) |
| tests/unit/test_r48c_language_short.py | (nuevo) | da2932c0 |

- **`language_detection.py`:** `is_short_unmarked_message()` y `language_history_short_enabled()`.
- **`mcp_router.py`:** el bloque de memoria distingue dos reglas:
  - `no_text_language` (R-48b) → `detection_method = conversation_history`;
  - `short_unmarked` (R-48c) → `conversation_history_short`.
  - El evento `lang_from_history` lleva el campo `rule`.
- **Pruebas:**
  - `test_r48c_language_short.py`, 44 pruebas, incluido el endpoint real y una prueba que **documenta el coste
    conocido**. Contra el código de R-48b fallan 36 de las 44.
  - Lista de despliegue: **1258 en verde** con los tres interruptores apagados y también encendidos.
  - Python 3.11 + numpy 1.23.5: 138 en verde (todas salvo las del router).
- **Desarrollo** (ronda 2, ya vista): R-48c corrige los 10 errores y no añade ninguno. Con Python 3.11: 0
  diferencias.

### 11.3 Ronda 3: criterios fijados antes de recibir los datos

Carpeta `idioma_validacion3_13122026`: `criterios_validacion_idioma_ronda3.md` `b8fecc24`.
- **Prompt:** `prompt_conversaciones_idioma_r3.txt` `e990b9ca`. Añade el tipo «cambio_corto»: la persona cambia de
  idioma con un mensaje corto.
- **Medidor:** `medir_ronda3_idioma.py` `17a9917f`, con tres configuraciones del mismo código (SIN, R48B, R48C).
- **Comprobación:** `comprobar_py311_r3.py` `befb58fb`, que exige 0 diferencias con Python 3.11 + numpy 1.23.5.
- **Copia del código medido:** en `codigo_laboratorio/`.

**Criterios:**
- (v5)-(v8) como en la ronda 2.
- **(v9) nuevo:** R-48c no peor que R-48b en «mismo idioma».
- **Informativo:** el coste de R-48c en «cambio_corto».
- **Mensajes sueltos: no se vuelven a medir.** R-48c no los cambia, y medir otra vez el mismo código con mensajes
  nuevos sería repetir el examen hasta aprobar. v1 queda **NO CUMPLE** (ronda 2) y Yasmani decide al final.

**Pendiente:** Yasmani genera la ronda 3 → congelar → medir → paquete de despliegue (B' + R-48b + R-48c + alerta R-64
por email, con guardia de memoria) → producción.

## 12. Ronda 3, decisiones finales y evento `lang_decision` (13/12, 19:15-20:10) [V]

### 12.1 Ronda 3: R-48c cumple los criterios y tiene un coste alto

Carpeta `idioma_validacion3_13122026`.
- **Congelado antes de medir** (`congelar_ronda3.py` `32be29d9`, registro `538c829f`): 324 conversaciones
  (`4e6b2768`), todas con el formato correcto y ninguna repetida de la ronda 2. A las de GPT solo se les quitó el
  escape markdown.
- **Medición:** `resultado_ronda3_idioma.txt` `9c995773`. La comprobación con Python 3.11 da 1944 decisiones y
  **0 diferencias**.

Peor caso, errores (SIN memoria → R-48b → R-48c):

| Tipo | es | en | fr | de / it |
|---|---|---|---|---|
| un solo idioma (60; de/it 18) | 14 → 0 → 0 | 24 → 3 → 0 | 30 → 5 → **1** | 7/16 → 0/0 → 0/0 |
| cambio con frase larga (18) | 0 → 0 → 0 | 0 → 0 → 0 | 0 → 0 → 0 | — |
| **cambio con mensaje corto (18), informativo** | 5 → 3 → **12** | 5 → 5 → **17** | 7 → 7 → **17** | — |

**(v5) a (v9) CUMPLEN con R-48c.** Coste: R-48c arregla el 4,4 % de los mensajes cortos en un solo idioma (8 de
180) y estropea el 57 % de los cambios de idioma con mensaje corto (31 de 54). Solo compensa si en el tráfico real
esos cambios son menos de unos 8 por cada 100 mensajes cortos que siguen en el mismo idioma. No está medido.

### 12.2 La propuesta de Yasmani, «NAV», medida en desarrollo

«NAV»: un mensaje corto sin marca se responde en el idioma del navegador. Se midió sobre datos ya vistos
(`opciones_cortos.py`, en `idioma_desarrollo_r48b_13122026`), así que sirve para comparar, no valida nada.
- **Con el navegador en el idioma de la clienta, es la mejor opción:** casi cero errores, también en los cambios de
  idioma.
- **Con el navegador en otro idioma, es la peor:** se equivoca en 161 y 175 de 180 conversaciones en un solo idioma,
  y en el 20 % de los mensajes sueltos.
- **R-48b nunca se hunde:** como máximo 10 de 180 y 15 de 54.
- **Lo que decide entre las tres opciones** es con qué frecuencia, en el tráfico real, el navegador no coincide con
  el idioma escrito. Ese dato no existe todavía.

### 12.3 Decisiones [Y 13/12]

- **v1** (ronda 2, mensajes sueltos en francés: 3,5 % frente a un límite del 3 %; hoy 49,4 %): **se acepta con
  registro explícito.**
- **Se despliega R-48b activo y R-48c en el código pero apagado** (`LANG_DETECT_HISTORY_SHORT_ENABLED` no se pone),
  **junto con el evento `lang_decision`** para medir el tráfico real.
- Queda registrado: con R-48b, v5 no se cumple en francés en la ronda 3 (8,3 %).

### 12.4 El evento `lang_decision` (solo observación)

Una línea por mensaje, `jsonPayload.event = "lang_decision"`, con estos campos:
- `text_lang`: lo que dice B' sobre el mensaje;
- `body_lang`: el idioma del navegador, enviado por el widget;
- `header_lang`: la cabecera Accept-Language;
- `history_lang`: el idioma de la conversación;
- `short_unmarked`: si el mensaje es corto y sin marca;
- `previous_turns`, `final_lang` y `method`.

**Nunca incluye el texto del mensaje.** Con estos eventos se puede recalcular qué habrían hecho R-48b, R-48c y NAV en
cada mensaje. Interruptor `LANG_DECISION_LOG_ENABLED`, apagado si falta. Está dentro de un try: si falla, aviso
`lang_decision_log_error` y la petición sigue igual.

**Ficheros:**

| Fichero | Antes | Ahora |
|---|---|---|
| src/api/utils/language_detection.py | 84a308aa | b0ff2c06 |
| src/api/routers/mcp_router.py | b3d42e20 | c2b40b8c |
| tests/unit/test_r48_lang_decision_log.py | (nuevo) | 00f06672 |

**Pruebas:**
- 12 pruebas con el endpoint real. Comprueban que no aparece el texto del mensaje, que el idioma no cambia con el
  evento apagado o encendido, y que un fallo solo deja un aviso. Contra el código anterior fallan 10.
- Lista de despliegue: **1270 en verde** en tres combinaciones: todo apagado, como producción y todo encendido.
- Python 3.11 + numpy 1.23.5: 143 en verde.
- Con el evento encendido, la ronda 3 da las mismas 1944 decisiones: 0 diferencias.

**Configuración de producción prevista:** `LANG_DETECT_MODEL_ENABLED`, `LANG_DETECT_HISTORY_ENABLED` y
`LANG_DECISION_LOG_ENABLED` a `"true"`; `LANG_DETECT_HISTORY_SHORT_ENABLED` sin poner (apagado).

**Siguiente:** paquete de despliegue de la fase 2: B' + R-48b + R-48c apagado + `lang_decision` + alerta R-64 por
email, con guardia de memoria y del modelo en git.

### 12.5 Lecciones

- **7.128:** una prueba que pasa por el endpoint real encontró un fallo que una simulación habría ocultado. El logger
  era structlog y no admite argumentos `%s`; el fallo habría llevado todas las peticiones a error en cuanto actuara
  la memoria.
- **7.129:** no se vuelve a medir el mismo código con datos nuevos hasta que el criterio salga bien. v1 se decidió
  con el resultado que había.
- **7.130:** cuando ninguna opción gana en todos los escenarios y lo que decide es un dato del tráfico real que no se
  tiene, se despliega la opción equilibrada junto con una medición que permita elegir después.

## 13. Paquete de despliegue r48p y criterios de producción (13/12, 20:30-21:00) [V en laboratorio]

**Decisiones [Y 13/12]:**
- El evento `lang_decision` lleva el `session_id`, para poder leer después la conversación en el gestor de sesiones.
  El evento sigue sin texto.
- **R-48c es una capa encima de R-48b**: solo hay que decidir si algún día se enciende su interruptor.
- La alerta R-64 avisa por email a `yasmani.cascante@gmail.com` (correo de desarrollo).

**Código final:** `language_detection.py` `b0ff2c06`, `mcp_router.py` `48c08275`,
`test_r48_lang_decision_log.py` `ae56c96f`. Lista de despliegue: **1270 en verde** en las tres combinaciones.

**Un caso que empeora frente a hoy (anotado antes de desplegar, sonda K5):** una conversación en francés, con el
navegador en francés, en la que la clienta escribe «dispo en M ?».
- Hoy se responde en francés: el detector anterior no decide y manda el navegador.
- Con R-48b se responde en **español**: el modelo dice es con 0,90 y el texto va por delante.
- Es justo lo que arreglaría R-48c (apagado). En los mensajes sueltos de la ronda 2, el mejor caso en francés baja del
  12,9 % al 0,6 %, así que en conjunto mejora mucho. Pero este caso concreto empeora, y los eventos `lang_decision`
  dirán con qué frecuencia ocurre.

### 13.1 Paquete (`r32_enrutado_26112026\r48_despliegue_13122026\pkg`)

| Script | Qué hace |
|---|---|
| `r48p_1_memoria.ps1 -Fase antes` | Guardia de memoria (solo lee Cloud Monitoring). Uso máximo = el mayor percentil 99 horario de 7 días; previsto = uso máximo + 115 MiB / 2048 MiB. **Si el previsto pasa del 85 %, o no hay datos: PARADO.** |
| `r48p_0_sondas.ps1 -Fase antes` | 12 sondas × 3 rondas (36 registros, 45 peticiones) en la revisión `00363-nbg`. |
| `r48p_2_aplicar_probar_commit.ps1` | Comprueba el manifiesto, hace copia de seguridad, aplica el estado final y pasa las pruebas (1270); si fallan, restaura y para. Después vuelve a HEAD, aplica **etapa por etapa** con un commit cada una (A1 R-48, A2 R-48b, A3 R-48c, A4 log, A5 config, C DCT) y comprueba que git guarda el modelo (blob `2221d7ba…`). |
| `r48p_3_construir_desplegar.ps1` | Guardias: código, 6 commits sobre `db5da94`, modelo en git, `.dockerignore`, revisión `00363-nbg`, memoria OK, sondas antes. Construye la imagen y la **prueba por dentro** antes de publicarla (`smoke_r48p.py`, lección 7.127: modelo con su sha256, numpy 1.23.5, detecciones y memoria). Si falla, no se publica. Después publica y despliega por digest con `env-vars.yaml`. |
| `r48p_0_sondas.ps1 -Fase despues` | Las mismas sondas en la revisión nueva, sin esperar. |
| `r48p_4_validar.ps1` (+ `.py`) | Criterios (p1)-(p5) y (p7). |
| `r48p_1_memoria.ps1 -Fase despues` | Criterio (p6), al menos 10 minutos después. |
| `r48p_5_alerta.ps1` y `-Probar` | Alerta R-64 (p8). |
| `r48p_vuelta_atras.ps1` | Opciones `todo` (tráfico a `00363-nbg`), `modelo`, `memoria`, `log` y `alerta`. |

**Sondas** (`sondas_r48p.json`): el esperado de cada una salió del laboratorio con el endpoint real y los
interruptores de producción (12/12; hoy fallan L1, L2, L3, M1 y M2).
- **L1-L4:** texto que hoy sale en otro idioma (L1 = N2 de R-63; L2 = el caso del 04/12).
- **M1-M2:** dos mensajes en la misma sesión; el corto hereda el idioma.
- **K1-K6:** controles; K5 es R-48c apagado.

### 13.2 Criterios de producción, fijados antes de medir

- **(p1) Servicio:**
  - revisión nueva con el 100 % del tráfico y el digest construido;
  - 63 variables normales y 10 secretas;
  - los 3 interruptores a `"true"` y `LANG_DETECT_HISTORY_SHORT_ENABLED` ausente;
  - `/health` 200, esperando hasta 180 s.
- **(p2) Sondas «después»:** 36 registros, 0 errores, todas en la revisión nueva y con la misma sesión devuelta que la
  enviada.
- **(p3) Idioma decidido:** en las 36, el evento `lang_decision` del último mensaje de cada sesión tiene el
  `final_lang` y el `method` esperados.
- **(p4) Sin avisos:** 0 avisos de error de idioma en la revisión nueva.
- **(p5) Idioma de la respuesta:** revisión manual de Claude. La detección automática solo ayuda.
- **(p6) Memoria:** el máximo del percentil 99 por minuto de la revisión nueva no pasa del 85 %.
- **(p7) Imagen:** su prueba terminó en SMOKE OK.
- **(p8) Alerta R-64:** la política está habilitada, con el filtro `policy_ficha_stale` y el canal de email. Con
  `-Probar`, Yasmani confirma que llegó el email.

**Informativo:** latencia antes y después, idioma de las respuestas «antes», memoria.

### 13.3 Probado en el laboratorio con PowerShell 7 (copia con rutas de Linux; la lógica no cambia)

- **`r48p_2`** sobre un repositorio git real con el `.gitignore` y el `Dockerfile` del repo:
  - pytest real con 1270 en verde y 6 commits;
  - el contenido de cada commit es el de su etapa;
  - git guarda el modelo.
  - Con las pruebas en rojo: restaura todo, borra `_vendor` y no hace ningún commit.
  - Con un fichero del paquete alterado: para antes de escribir nada.
- **`r48p_3`** con docker y gcloud simulados: la prueba de la imagen ejecuta `smoke_r48p.py` real sobre el código
  ya con los commits. Si la prueba falla, no publica ni despliega. Con la memoria en PARADO, para.
- **`r48p_1`**, prueba con la API de Monitoring simulada:
  - encontró un **fallo real**: en PowerShell la coma tiene más prioridad que el `+`, y la URL salía separada por
    espacios;
  - corregido con paréntesis, también en `r48p_4`;
  - comprobado de nuevo con un simulador que rechaza las URL mal formadas.
- **`r48p_0`**, con el servicio simulado: 45 peticiones por fase, misma sesión en los dos mensajes, no sobrescribe.
- **`r48p_4`** y el validador:
  - todo bien da CUMPLE;
  - R-48c encendido da (p1) NO CUMPLE;
  - un idioma equivocado o eventos que faltan dan (p3) NO CUMPLE;
  - los eventos en formato de texto también se leen.
- **`r48p_5`**: la primera vez crea el canal y la política; la segunda no toca nada; `-Probar` escribe la entrada.
- **Lección 7.131:** en PowerShell, `@("a=" + $x, "b")` no es una lista de dos textos. La coma se aplica antes que el
  `+`, así que hay que poner cada elemento entre paréntesis. Solo se ve ejecutando el script con un simulador
  estricto.

## 14. La guardia de memoria paró; R-48c encendido y 3 GiB (13/12, 23:04-23:30) [V]

### 14.1 La guardia de memoria cumplió su función

`r48p_1_memoria.ps1 -Fase antes` (evidencia `memoria_antes_r48p.json`) midió **44 puntos horarios en 7 días**.
- **El uso máximo (percentil 99) ya es del 89,9 %** de 2 GiB, unos 1842 MiB, **sin el modelo de idioma**.
- Con los 115 MiB del modelo, el previsto es del 95,6 %, por encima del límite del 85 %: **PARADO.** No se tocó nada
  en producción ni en el repo.
- **Los 5 puntos más altos (87,9-89,9 %) caen todos en la hora que termina a las 08:02 UTC, cada día y en tres
  revisiones distintas.**

**Causa probable [H]:** la tarea programada `tfidf-daily-rebuild` (`0 4 * * *`; su zona horaria no consta en la
salida del 13/12).
- Llega con el servicio a cero, así que provoca un arranque en frío y además un reentrenamiento completo de TF-IDF.
- `_run_tfidf_rebuild` lee todos los productos de Shopify y ejecuta `fit()` dentro de la instancia.

**Riesgo que ya existía:** el pico diario está a unos 200 MiB del límite, con o sin R-48.

**Matices sobre el modelo** [V, lectura del código copiado de py3langid]:
- Se carga con el primer mensaje del chat, no al arrancar, así que solo coincide con la reconstrucción si en esa
  instancia entra un mensaje del chat.
- Al cargarse descomprime 68 MB en un `TemporaryFile`, que se borra en cuanto termina la carga. En Cloud Run /tmp
  ocupa memoria, de modo que hay un pico pasajero mayor que los 115 MiB.

### 14.2 Decisiones [Y 13/12, 23:04]

- **Subir la memoria del servicio a 3 GiB** en este mismo despliegue (`--memory 3Gi`).
  - Previsto: unos 1842 + 115 MiB sobre 3072, es decir, **~64 %**. También quita el riesgo que ya existía.
  - Coste: la memoria se cobra por GiB-segundo solo con la instancia activa; el servicio entero cuesta hoy unos
    CHF 2,6 al mes (`GCP_Cost_Analysis_Retail_Recommender_v2.docx`).
  - La regla del 85 % no cambia; cambia el límite con el que se aplica.
- **Desplegar con R-48c ENCENDIDO**: `LANG_DETECT_HISTORY_SHORT_ENABLED: "true"`.
  - Cumple v5-v9 (francés en un solo idioma: 1,7 % en la ronda 3).
  - Se acepta el coste conocido: un cambio de idioma con mensaje corto y sin marca se responde en el idioma anterior
    (57 % en la ronda 3).
  - El caso K5 («dispo en M ?» en una conversación francesa) **ya no empeora** frente a hoy.

### 14.3 Cambios en el paquete (antes de ejecutar nada más)

- **`env-vars.yaml`** (`50c040f2`): 4 interruptores de idioma, **64 variables normales**.
- **Sondas:** 13 (39 registros).
  - K5 espera fr con el método `conversation_history_short`.
  - **K7 nuevo:** conversación en inglés seguida de «aceptan Paypal?», con el navegador en inglés. Espera en; hoy
    sale es. Es el **coste conocido** de R-48c, medido en producción.
  - Laboratorio con el endpoint real y los 4 interruptores: 13/13.
- **`r48p_1`:** nuevo parámetro `-LimiteMiB` (3072 por defecto). Pasa los puntos medidos a MiB y los divide por el
  límite nuevo. El fichero lleva el límite en el nombre (`memoria_antes_r48p_3072MiB.json`), así que la medición con
  2048 se conserva como evidencia.
- **`r48p_3`:** despliega con `--memory 3Gi`, exige el fichero de 3072 y 39 sondas «antes».
- **`r48p_4_validar.py`, (p1):** 64 normales y 10 secretas, los **4** interruptores a `"true"`, **memoria 3Gi**.
  - (p2) y (p3): 39 registros.
  - El resto de los criterios no cambia. (p6) se mide con el límite de 3 GiB.
- **Vuelta atrás:** nueva opción `-Cambio corto` (apaga R-48c). `todo` vuelve a `00363-nbg`, que tiene 2 GiB.
- **Probado otra vez con PowerShell 7:**
  - `r48p_2` (pytest real, 1270, y 6 commits);
  - `r48p_3` (`--memory 3Gi` en la orden);
  - `r48p_1` antes y después;
  - `r48p_0`: 51 peticiones;
  - `r48p_4`: con un servicio a 2Gi, (p1) NO CUMPLE.

**Siguiente:** ejecutar el paquete desde el paso 1 (`r48p_1 -Fase antes`, con 3 GiB).

**Backlog:**
- Ver por qué la reconstrucción diaria de TF-IDF ocupa unos 1,8 GiB y en qué zona horaria se ejecuta.
- Valorar cargar el pickle desde GCS al arrancar (Paso B2, pendiente) en lugar de reentrenar en la instancia.

## 15. En producción: `retail-recommender-00364-9dm` (14/12, 00:04-00:48) [V]

Commits `7b5eef4` (A1), `f208298` (A2), `f176a0d` (A3), `115d796` (A4), `102b97f` (A5) y `c3b4307` (C), encima de
`db5da94`, sin push. Imagen `sha256:03c66631…`, memoria 3 GiB, 64 variables normales y 10 secretas.

**Pasos:**
- **Guardia de memoria con 3 GiB:** previsto 63,7 %, OK.
- **Sondas «antes»:** 39 registros, 0 errores. La petición de calentamiento tardó 104 s: arranque en frío.
- **`r48p_2`:** 1270 pruebas en verde y 6 commits.
  - Los avisos de git «LF will be replaced by CRLF» son de `core.autocrlf` y no cambian el contenido guardado.
- **`r48p_3`:** prueba de la imagen con **SMOKE OK** (python 3.11.18, numpy 1.23.5, modelo `f4f4a2c3`, +107 MiB al
  cargarlo). Despliegue en unos 2 minutos.

**Criterios (sección 14.3):**
- **(p1) CUMPLE:** revisión nueva con el 100 % del tráfico, el digest, 64 + 10 variables, los 4 interruptores, 3Gi y
  `/health` 200 al primer intento.
- **(p2) CUMPLE:** 39 registros, 0 errores, misma revisión y misma sesión.
- **(p3) CUMPLE: 39/39.**
  - 52 eventos `lang_decision`: 51 peticiones más el calentamiento. Los campos llegan como claves de `jsonPayload` y
    no traen ningún texto.
  - Métodos: `text_content` 40, `conversation_history` 6, `conversation_history_short` 6.
- **(p4) CUMPLE:** 0 avisos de error de idioma.
- **(p5) CUMPLE** (revisión manual de Claude de las 39 respuestas): todas en el idioma esperado.
  - L1, L2, L3, M1 y M2 salían en español antes del cambio y ahora salen en francés o inglés.
  - K7 (el coste de R-48c) ahora sale en inglés, como se esperaba.
  - Los controles no cambian.
  - El detector automático coincide en 39/39.
- **(p6) CUMPLE:** máximo del percentil 99 por minuto, 57 % de 3 GiB (~1751 MiB).
- **(p7) CUMPLE, pero el validador dijo FALLO por un error suyo** [V]:
  - En PowerShell 5.1, `Tee-Object` escribe el fichero en **UTF-16 LE**, y `r48p_4_validar.py` lo leía como UTF-8,
    así que no encontraba el texto.
  - Leído como UTF-16, `smoke_imagen_r48p.txt` termina en «SMOKE OK».
  - La guardia de `r48p_3` (`Select-String`) sí lo leyó bien, y por eso publicó.
  - **Lección 7.132:** cualquier fichero que escriba `Tee-Object` o `Out-File` en PS 5.1 hay que leerlo detectando la
    marca de orden de bytes (BOM). Las salidas `salida_*.txt` también están en UTF-16.
- **(p8) PENDIENTE:**
  - La política se creó y está habilitada, con el canal de email (ya existía) y el filtro correcto.
  - Pero **el email de la prueba no llegó.**
  - La entrada de prueba se escribió 16 s después de crear la política.
  - Diagnóstico de solo lectura: `r48p_6_diag_alerta.ps1` (`90ba2cc5`). Comprueba la entrada, el filtro, las
    exclusiones del sink `_Default`, el canal y la política.

**Informativo:**
- Latencia sin cambios apreciables (L4 2904 → 2308 ms; K1 2921 → 3192 ms; resto ±10 %).

**Observaciones ajenas al idioma, también antes del cambio (backlog):**
- L3 («Le total de ma commande est différent de celui du panier») va a la página de seguimiento de pedidos.
- L1 y M1 recomiendan productos que no tienen que ver con lo pedido (bolso de cubo, zapatillas): relevancia de la
  búsqueda de productos.

## 16. Cierre: alerta R-64 comprobada y aviso de GitGuardian (14/12, 01:20) [V]

### 16.1 (p8) CUMPLE: la alerta R-64 llega por email

**Diagnóstico** (`r48p_6_diag_alerta.ps1`, de solo lectura):
- La entrada de la primera prueba **sí existía** (23:48:15 UTC) y el filtro de la política la encontraba.
- El sink `_Default` solo excluye los registros de auditoría.
- El canal de email estaba habilitado y con la dirección correcta.
- La política estaba habilitada, con el canal y un límite de 3600 s entre avisos.

**Segunda prueba** (`r48p_5_alerta.ps1 -Probar`, 00:16 UTC): llegó un email de Google Cloud Alerting a las 01:17 hora
local.
- Asunto: «[ALERT - Warning] R-64 ficha de politica desactualizada (retail-recommender)…».
- Incidente abierto a las 00:17 UTC, con `revision_name: r48p-prueba-alerta`.
- Incluye la documentación de la política (qué hacer).

**Por qué no llegó el primero [H]:** la entrada de prueba se escribió 16 s después de crear la política, que
probablemente aún no estaba activa. La segunda prueba, con la misma configuración, funcionó.

**Lección 7.133:** después de crear una política de alerta basada en logs, hay que esperar unos minutos antes de
probarla.

**Nota:** el incidente de prueba se cierra solo a los 7 días (`autoClose`), o se puede cerrar a mano en la consola.
Mientras siga abierto, una entrada nueva no vuelve a enviar email antes de que pase la hora del límite.

### 16.2 Aviso de GitGuardian: falso positivo

GitGuardian avisó el 13/12 a las 16:00 de un «X-API-Key Secret» en el commit `724defe`.
- Ese commit es el A4 de R-63: `env-vars.yaml` y `tests/unit/test_r63_policy_notes_and_ops.py`. Ya está en
  `origin/feature/visual_search`.
- **Qué es [V]:** el valor marcado es el **valor de prueba** de la clave en la fixture `sync_app`: «clave-de-prueba-…»
  (19 caracteres; estructura `clave-aa-aaaaaa-999`). Se usa en `monkeypatch.setattr(security_auth, "API_KEY", …)` y en
  la cabecera `X-API-Key` de la prueba de `/api/v1/kb/sync`.
- **No es la clave real:** la clave real tiene 32 caracteres (la longitud la imprimen las sondas sin mostrarla), así
  que no puede ser la misma.
- El valor no se ha mostrado en ninguna salida: solo su longitud y su estructura.
- Los 6 commits de R-48 (`db5da94..c3b4307`) no tienen ningún literal de clave, token ni contraseña. Revisado con el
  diff añadido, sin mostrar valores.

**Qué hacer:**
- En el panel de GitGuardian, marcar el incidente como falso positivo: es una credencial de prueba.
- No hace falta rotar la clave real.

**Lección 7.134:** los valores de prueba de cabeceras de autenticación activan los detectores de secretos aunque sean
falsos. Hay dos opciones: usar valores que el detector reconozca como de prueba, o añadir el comentario `# ggignore` en
esa línea y comprobar los commits antes del push.

### 16.3 Estado final

**R-48, R-48b, R-48c, `lang_decision`, memoria 3 GiB y la alerta R-64 por email: validados y cerrados.**
- Criterios (p1)-(p8) cumplidos.
- (p7) cumplido según la evidencia directa: el validador falló por la codificación UTF-16, lección 7.132.

**Producción:** `retail-recommender-00364-9dm`. Vuelta atrás: `r48p_vuelta_atras.ps1`.

**Commits:** `7b5eef4`…`c3b4307`, más el de este cierre. El push lo hace Yasmani.

**Pendiente, en el orden acordado:**
1. **Fase 3:** checkout frente a páginas (decisión de Yasmani en Shopify).
2. **Fase 4, limpieza:**
   - deshabilitar la versión de `perplexity-api-key`; ya es posible, porque hay un despliegue encima de 00363;
   - ciclo de vida de Artifact Registry;
   - auditoría de Secret Manager.
3. **Fase 5:** extractor de fichas v2.
4. **Fase 6:** banco del carril 3.
5. **Fase 7:** restos del carril 1.
6. **Fase 8:** R-39, el arranque en frío. Hoy el calentamiento tardó 104 s.

**Seguimiento:**
- Revisar los eventos `lang_decision` con tráfico real: con qué frecuencia el navegador no coincide con el idioma
  escrito, y cuántos cambios de idioma llegan con un mensaje corto (el coste de R-48c).
- Backlog nuevo:
  - la memoria de la reconstrucción diaria de TF-IDF;
  - el enrutado de L3 (va a seguimiento de pedidos);
  - la relevancia de productos en L1 y M1.
