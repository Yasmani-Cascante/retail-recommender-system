# DCT — Fase 5: fichas en base de datos, extractor v2, aprobación por email, auditor diario y Markets (PLAN, 16/12/2026)

Etiquetas: [V] verificado, [H] hipótesis, [Y] decisión de Yasmani.

## 1. Punto de partida [V 16/12]
- 6 fichas escritas a mano (policy_shipping y policy_return × es/en/fr) en
  `src/api/core/policy_facts_data/ai-shoppings.json`; `combined_policy_answer._load_facts` las lee una vez por
  proceso (`lru_cache`), el fichero va en la imagen. Cada dato es `{value, evidence}` y la ficha guarda el sha256 del
  texto de su página (`source_content_sha256`).
- Si la página cambia, el sha no coincide: el código deja de dar datos de esa página (nunca dice algo viejo) y
  R-64 (`report_stale_ficha`, log `policy_ficha_stale`) avisa por email. Hoy la ficha nueva se escribe a mano y se
  despliega.
- Extractor v1 (DCT Fidelidad 7.90-7.91, 06/12): 0 datos inventados, pero datos sin cita en envíos y
  "Processing time: 5-7 business days" → 5 (pasa la comprobación "el valor está en la cita" y es falso).
  Conclusión de entonces: esquema estricto + comprobación del tramo completo + aprobación humana.
- PostgreSQL (asyncpg) con Alembic (0001 baseline, 0002 versionado de contenido de la KB).

## 2. Decisiones [Y 16/12]
- Las fichas aprobadas se guardan en la base de datos, con historial, y se usan sin desplegar.
- Aprobación por email con enlace.
- Auditor de coherencia programado a diario desde el principio.
- Orden de las piezas: lo elige el laboratorio (sección 3).

## 3. Orden y razón
1. **5.1 Fichas en base de datos** (cimiento; el comportamiento del chat no cambia).
2. **5.2 Extractor v2** (propone fichas y las guarda como "propuestas").
3. **5.3 Aprobación por email con enlace** (crea el canal de aviso con enlace que reutiliza 5.4).
4. **5.4 Auditor diario** (compara páginas, fichas, políticas escritas y checkout real; avisa por el mismo canal).
5. **5.5 Markets y páginas** (Chile, Suiza, submercados España/EE. UU., Canarias/Ceuta/Melilla): al final, con el
   extractor regenerando fichas y el auditor comprobando el resultado.
Razón: 5.2-5.4 escriben y leen fichas en la base de datos, así que 5.1 va primero; 5.3 antes que 5.4 porque el
auditor reutiliza el aviso por email; 5.5 es el único cambio de contenido de cara a la clienta y se hace cuando ya
hay red de seguridad.

## 4. Diseño por pieza (borrador; cada pieza tendrá sus criterios fijados antes de medir)

### 5.1 Fichas en base de datos
- Tabla nueva (migración Alembic 0003) `policy_fichas`: tienda, página, idioma, versión, estado
  (`propuesta` / `aprobada` / `rechazada` / `sustituida`), ficha (JSON), sha de la página, origen (`manual` /
  `extractor`), fechas y quién aprobó. Una sola `aprobada` por (tienda, página, idioma).
- Carga inicial: las 6 fichas actuales como versión 1 `aprobada`, `origen=manual`.
- Lectura: la aprobada de la base de datos con caché corta (minutos); si la base de datos falla, el JSON de la
  imagen (como hoy). Interruptor `POLICY_FACTS_FROM_DB` (apagado si falta). **Sustituido por el diseño final
  (sección 7): copia refrescada por temporizador, caducidad de 11 min y sin JSON de reserva ("fallar cerrado").**
- La guarda actual no cambia: sha de la página + `verify_ficha` antes de usar cualquier dato.
- Criterio principal [borrador]: con el interruptor encendido, las mismas respuestas que hoy en las sondas
  grabadas; y con la base de datos caída, el mismo resultado que con el JSON. **Criterios definitivos: sección 8.**

### 5.2 Extractor v2
- Cuándo [Y 18/12]: **lo lanza la sincronización de la base de conocimiento** (M4, sondeo cada
  `KB_SYNC_INTERVAL_MINUTES` = 5 min por defecto; Shopify no tiene webhooks de páginas [V, `shopify_webhook_registry.py`])
  cuando detecta que una página de política cambió (su huella `content_hash` es otra). Así no depende de que haya preguntas
  en el chat. Corrige el borrador del 16/12, que lo lanzaba en el punto de R-64 (solo al responder una pregunta). Red de
  seguridad: el auditor diario (5.4).
- Cómo: LLM con salida de esquema estricto (cada dato obligatoriamente `{value, evidence}`) [H: comprobar que
  OpenRouter admite `json_schema` estricto con el modelo elegido]. El código comprueba:
  cita literal en la página; valor = número o tramo COMPLETO de la cita ("5-7", nunca "5"); ningún valor sin cita;
  nada donde la página no dice nada (null).
- Resultado: ficha `propuesta` con la diferencia campo a campo frente a la aprobada.
- Medición en laboratorio antes de producción: las 6 páginas reales + variantes editadas (por ejemplo
  5,99 → 6,99; quitar una zona; "5-7" → "3-5"), criterios del 7.90 endurecidos.

### 5.3 Aprobación por email con enlace
- Propuesta creada → log `policy_ficha_proposed` con su id → alerta basada en logs (mismo canal de email que R-64)
  cuyo texto lleva el enlace [H: comprobar que la documentación de la alerta admite etiquetas extraídas del log].
- El enlace abre una página con la diferencia y un botón; aprobar es un POST (un GET nunca aprueba: algunos lectores
  de correo abren los enlaces solos).
- Token firmado (secreto nuevo en Secret Manager), de un solo uso y con caducidad. Al aprobar se vuelve a comprobar la
  ficha contra la página ACTUAL; si la página cambió otra vez, no se aprueba.

### 5.4 Auditor diario
- Cloud Scheduler → endpoint protegido con `X-API-Key` → comparaciones:
  1. página ↔ ficha aprobada (sha + `verify_ficha`);
  2. políticas escritas de Shopify ↔ páginas (siguen enlazando a las páginas; sin marcadores "[INSERT");
  3. Markets ↔ ficha (zonas, métodos, precios, envío gratis);
  4. checkout real (`draftOrderCalculate` por país) ↔ ficha.
- Diferencia → log `policy_audit_mismatch` → email. Sin diferencias: un log de "todo bien" (para saber que corrió).
- [H] El token de Shopify del servicio puede no tener los permisos necesarios (read_markets, read_legal_policies,
  draft orders): comprobar antes de diseñar el detalle.

### 5.5 Markets y páginas
- Páginas: añadir Chile y Suiza; dejar claro península + Baleares; resolver "envíos a todo el país" (la página
  lista varios países).
- Markets: España y EE. UU. como submercados de International que heredan el envío; Canarias, Ceuta y Melilla como
  submercado por subdivisión con envío desactivado. Probar antes en laboratorio [H].
- Fichas regeneradas por el extractor y aprobadas por email; el auditor confirma la coherencia.

## 5. Riesgos
- Base de datos caída: se mantiene la última copia hasta 11 min; después, el chat responde sin datos de fichas
  (diseño final, sección 7). La guarda impide dar datos de una página cambiada.
- Acceso a la tabla por la API REST de Supabase (roles `anon` y `authenticated`): RLS activado sin políticas y
  permisos retirados en la migración 0003 (sección 8).
- Extractor que se equivoca: comprobación por código + aprobación humana; nada se publica solo.
- Enlace de aprobación reenviado o abierto por un escáner: POST obligatorio, un solo uso, caducidad, nueva
  comprobación contra la página actual.
- Coste: el LLM solo corre cuando cambia una página; el auditor hace llamadas a Shopify, no al LLM.

## 6. Siguiente paso
5.1 en laboratorio: leer la capa de base de datos y la migración 0002 para seguir sus patrones, proponer la tabla, el
cargador con caché y la vuelta al JSON, y los criterios de 5.1 para que Yasmani los apruebe antes de medir.

## 7. Aclaraciones y cambios (17-18/12)
- Dos trabajos distintos: la sincronización COPIA las páginas de Shopify a la base de conocimiento (existe, M4);
  el extractor SACA los datos de la página ya copiada (nuevo, 5.2).
- Las fichas de la base de datos cambian SOLO al aprobar el email; cada instancia recarga su copia en memoria en
  su siguiente refresco del temporizador (como mucho 5 min).
- Ventana conocida (ya existe hoy): entre el cambio en Shopify y la siguiente sincronización (hasta 5 min) el chat
  usa la página anterior y su ficha, coherentes entre sí.
- Diseño final de 5.1 [Y 18/12: "actúa como experto y decide"]: "fallar cerrado".
  - Refresco: temporizador en segundo plano, al arrancar el servicio y cada 5 min (`POLICY_FACTS_DB_REFRESH_S`=300,
    mínimo 60). No depende de las preguntas: el refresco "al llegar una pregunta" dejaba sin fichas la primera
    respuesta tras cada rato sin tráfico, aunque la base de datos funcionara (fallo del diseño del 16/12).
  - Caducidad: 11 min sin lectura correcta (`POLICY_FACTS_DB_MAX_AGE_S`=660) = dos refrescos + 60 s; tolera un
    refresco fallido; nunca menor que refresco + 60 s. Caducada: ninguna ficha.
  - El JSON no es reserva con el interruptor encendido; queda para la carga inicial y para volver atrás.
  - Corrección encontrada al implementar: sin ficha, el cierre "Más detalles en la página ..." no salía (el título
    venía de la ficha). Ahora, con el interruptor encendido, el título sale de la página de la base de conocimiento.
- Laboratorio 18/12 [V]: 50 pruebas nuevas; R-41/R-63 idénticas con el interruptor apagado; PostgreSQL 16 real
  (asyncpg 0.31.0): migración 0001→0003 y vuelta atrás, carga 6/6 IGUAL, restricciones, temporizador, caída real de
  la base de datos, caducidad y recuperación. Evidencia: `r32_enrutado_26112026\f51_desarrollo_v2_18122026\`.

## 8. Paquete de producción f51p (18/12) — criterios fijados ANTES de medir
Evidencia y paquete: `r32_enrutado_26112026\f51_despliegue_18122026\` (`pkg\`, orden en `ORDEN_f51p.txt`).
Ejecutar un paso = aprobar sus criterios. Si algo dice PARADO o NO CUMPLE: no seguir.

**Cambio añadido al preparar el paquete [V 18/12]: protección de la tabla frente a la API REST de Supabase.**
Supabase publica el esquema `public` por su API REST y da permisos por defecto en cada tabla nueva a los roles
`anon` y `authenticated`. Las fichas deciden lo que el chat afirma (precios, plazos): nadie fuera del servicio debe
poder leerlas ni cambiarlas por esa vía. La migración 0003 activa RLS sin políticas y retira los permisos a esos
roles (si existen). El servicio y los scripts se conectan como dueño de la tabla, que no está sujeto a RLS.
Laboratorio con una base que imita Supabase (dueño sin superusuario, permisos por defecto para `anon`):
`anon` → "permission denied" en `policy_fichas`; una tabla de control sin protección sí la leía (el riesgo era real);
el dueño lee las 6 fichas idénticas al JSON; migración, vuelta atrás y nueva subida correctas.
Informativo para después (no se cambia ahora): M0 lista qué tablas de `public` tienen RLS.

| Paso | Qué | Criterios |
|---|---|---|
| M0 `f51p_0` (solo lee) | Estado de la base de datos de producción | `alembic_version` = 0002; `policy_fichas` no existe; el usuario puede crear tablas en `public`; `gen_random_uuid()` disponible |
| Sondas antes `f51p_1` | 14 preguntas de R-63 × 3 rondas en 00364-9dm | 42 registros (se comprueban en D3) |
| `f51p_2` | Aplicar, probar, commits B1 (BD), B2 (código), B3 (config), C (DCT) | Lista de pruebas de R-48 + las 58 nuevas en verde (se esperan 1328 passed); ficheros finales = los probados |
| M1 `f51p_3` | `alembic upgrade head` | 0003; tabla con los 4 índices y las 6 restricciones esperadas; RLS activado sin FORCE; dueño = usuario del servicio; `anon`/`authenticated` sin SELECT/INSERT/UPDATE/DELETE; tabla vacía |
| M2 `f51p_3` | Carga inicial | La simulación dice "insertaría" 6 e "iguales: 0/6"; al aplicar, "insertadas: 6" e "iguales: 6/6"; 6 filas, todas `aprobada` |
| D1 `f51p_4` + `f51p_5` | Imagen y despliegue | Prueba dentro de la imagen: SMOKE OK (incluye control negativo probado: con el código antiguo falla); revisión nueva con el 100 % del tráfico; digest; 65 variables normales + 10 secretas; `POLICY_FACTS_FROM_DB="true"`; 3Gi; `cpu-throttling=false`; `/health` 200 en ≤ 180 s |
| D2 `f51p_5` (≥ 7 min tras desplegar) | Logs de la revisión nueva | a) `policy_facts_refresh_loop_started` con 300/660; b) ≥ 1 `policy_facts_db_loaded` y todos `rows=6 valid=6 store=ai-shoppings`; c) 0 `policy_facts_db_error` / `_invalid` / `_expired` y 0 `policy_answer_error stage=facts_db`; d) alguna instancia con 2+ lecturas y, entre lecturas seguidas de la misma instancia, 280–340 s |
| D3 `f51p_5` | Sondas antes/después | a) 42 + 42 registros, 0 errores, cada fase en su revisión; b) 0 respuestas después con `sin_ficha`; c) párrafo de política idéntico al de "antes" con los mismos temas, recogida y urgencia: 0 distintos y ≥ 9 comparables; d) notas delante de la página iguales en las preguntas estables antes (N4–N8, K1, K3) |

Sobre "no se usa el JSON" en producción: no hay un log de lectura del JSON; lo garantizan el código (con el
interruptor encendido `load_policy_facts()` devuelve solo la copia de la base de datos) y sus pruebas (entre las 58,
`test_pages_missing_in_db_are_not_taken_from_json` y `test_load_policy_facts_on_and_expired_gives_empty`; y la prueba
dentro de la imagen: encendido y sin lectura → 0 fichas). En producción se comprueba el interruptor
(D1) y las lecturas de la tabla (D2).

Vuelta atrás: `f51p_vuelta_atras.ps1 -Cambio interruptor` (`POLICY_FACTS_FROM_DB=false`, misma imagen: vuelve el
JSON) o `-Cambio todo` (tráfico a 00364-9dm). La tabla y sus fichas se quedan.

### 8.1 Incidencia en `f51p_2` (18–20/12) y corrección [V]
`f51p_2` se quedó colgado en pytest en el equipo de Yasmani (Windows, Python 3.11.3, pytest-asyncio 1.2.0). Pasos:
1. `f51p_diag_pytest` (fichero a fichero, con y sin 5.1): las 24 suites existentes pasan igual con y sin 5.1; el
   bloqueo está solo en `test_f51_policy_facts_store.py`.
2. `f51p_diag_f51` (prueba a prueba): solo se bloquean las 2 pruebas que cancelaban el temporizador real.
3. `f51p_diag_asyncio` (8 casos mínimos en ese Windows): asyncio, el temporizador y pytest-asyncio por separado
   cancelan bien, así que hacía falta una condición de carrera concreta.
4. Reproducido en el laboratorio con Python 3.11 y localizado: **`asyncio.wait_for` de Python 3.11 se traga una
   cancelación que llega justo cuando la consulta termina** (corregido en 3.12). El temporizador seguía vivo en su
   espera real de 300 s. En Windows el reloj del bucle va a saltos de ~15 ms y la ventana se daba siempre.
   Producción usa `python:3.11-slim`: el riesgo era real (apagado retrasado), aunque estrecho. Con asyncpg real, en
   40 momentos probados, el código antiguo no lo perdió.
Corrección en `policy_facts_store.py`: `asyncio.timeout()` en lugar de `wait_for`, más una guarda tras cada lectura
(`Task.cancelling()`): si se pidió cancelar, el temporizador termina aunque la cancelación se pierda.
Pruebas: +8 de regresión (cancelar en cada uno de los 8 primeros pasos de una lectura). Con el código antiguo y
Python 3.11 fallan 3 de 8; con el nuevo pasan las 58 (3.11 y 3.13). Las 2 pruebas que dependían de esperas fijas de
10 ms ahora esperan sin reloj (`asyncio.Event`) y comprueban con una espera acotada. Además, las pruebas ya no
sustituyen `asyncio.sleep` del proceso ni pueden importar la app. Con PostgreSQL real y Python 3.11: 6/6 fichas
idénticas al JSON; 40/40 cancelaciones terminan. Prueba de la imagen: SMOKE OK.
Lección: en Python 3.11 no confiar en `wait_for` dentro de tareas que se cancelan; usar `asyncio.timeout`. Ante un
bloqueo, reducir hasta el caso mínimo (fichero → prueba → asyncio puro) antes de proponer hipótesis.

## 9. Resultado en producción y cierre de 5.1 (20/12) [V]
- Commits: `3623f66` (B1, base de datos), `96b5324` (B2, código), `fb5871e` (B3, configuración), `94a5ca3` (C, DCT).
  Pruebas antes del commit: 1328 passed (lista de R-48 + 58 nuevas), 111 s.
- Base de datos de producción (Supabase, PostgreSQL 17.6): Alembic 0002 → 0003; `policy_fichas` con 4 índices,
  6 restricciones, RLS sin FORCE, dueño = usuario del servicio, `anon`/`authenticated` sin ningún permiso
  (8/8 en false). Carga: 6 fichas v1 `aprobada`, 6/6 idénticas al JSON.
- Imagen `gcr.io/retail-recommendations-449216/retail-recommender@sha256:b50a91de78de…` (commit 94a5ca3), prueba
  dentro de la imagen SMOKE OK; revisión **`retail-recommender-00365-dk6`** con el 100 % del tráfico (vuelta atrás:
  `00364-9dm` o `POLICY_FACTS_FROM_DB=false`).
- D1 cumple: 65 variables normales + 10 secretas, interruptor `true`, 3Gi, `cpu-throttling=false`, `/health` 200.
- D2 cumple: 2 instancias, 2 arranques del temporizador (300/660), 9 lecturas, todas `rows=6 valid=6`, intervalos
  300,1–300,4 s, 0 errores / filas inválidas / caducidades.
- D3 cumple: 42 + 42 sondas sin errores; 15/15 párrafos de política idénticos a los de 00364-9dm; notas de página
  iguales (N4–N8, K1, K3); 0 `sin_ficha`. Latencia mediana 2298 ms antes, 2086 ms después.
- Incidencia de medida: la primera ejecución de `f51p_5` dio D1 "NO CUMPLE" por un fallo del validador, no del
  servicio. `Tee-Object -FilePath` de PowerShell 5.1 guarda en UTF-16 LE y el validador leía UTF-8, así que no
  veía `SMOKE OK`. El fichero contiene `SMOKE OK` y ninguna línea `FALLO`, y `f51p_4` ya lo había comprobado con
  `Select-String`. El criterio no se cambió: se corrigió el lector (v2, detecta el BOM) y se reevaluó la misma
  evidencia, sin medir de nuevo (`reevaluacion_lector_corregido_20122026.txt`): D1–D3 cumplen [Y 20/12: aceptar y
  cerrar].
- Sondas "después" lanzadas ~45 min tras el despliegue (Yasmani despertó antes el servicio). No afecta: D2 muestra
  el temporizador leyendo cada 300 s sin fallos durante todo ese tiempo.

### 9.1 Lecciones
- 7.144 Supabase publica el esquema `public` por su API REST y da permisos por defecto en cada tabla nueva a `anon` y
  `authenticated`. Toda tabla con datos que el sistema afirma como verdad lleva RLS sin políticas y REVOKE desde su
  primera migración.
- 7.145 En Python 3.11, `asyncio.wait_for` puede tragarse una cancelación (corregido en 3.12). En tareas
  cancelables, usar `asyncio.timeout()` y una guarda `Task.cancelling()`. Producción usa `python:3.11-slim`.
- 7.146 Ante un bloqueo, reducir hasta el caso mínimo (lista → fichero → prueba → asyncio puro) con un límite de
  tiempo por proceso, y comparar con y sin el cambio. No usar `Select-Object -Last` en procesos largos: oculta el
  avance y parece un bloqueo.
- 7.147 `Tee-Object -FilePath` (PowerShell 5.1) escribe UTF-16 LE con BOM. Quien lea esa evidencia debe detectar la
  codificación.
- 7.148 Pruebas: `monkeypatch.setattr(modulo.asyncio, ...)` cambia `asyncio` para todo el proceso; comparar
  contenido (`==`) y no identidad (`is`) de objetos en caché que otras pruebas vacían; esperar condiciones de
  forma acotada, no tiempos fijos (en Windows el reloj del bucle va a saltos de ~15 ms). En el `pytest.ini` del
  repo, las claves escritas tras `[coverage:html]` (logs, `timeout`, `filterwarnings`) no las lee pytest: anotado
  para después.

### 9.2 Siguiente
5.2 extractor v2, lanzado desde la sincronización de la KB cuando cambia una página (`content_hash`), con el auditor
diario como red (5.4). Pendiente aparte (7.145): `asyncio.wait_for` aparece unas 70 veces en código activo
(`main_unified_redis.py` 19, `mcp_conversation_handler.py` 10, `mcp_personalization_engine.py` 6, `kb_contextualizer.py` 4,
`service_factory.py` 4, `llm_intent_router.py` 3…). La mayoría está dentro de una petición (riesgo bajo). Revisar
primero las tareas de fondo que se cancelan (temporizadores, calentamientos, sincronización de la KB).
