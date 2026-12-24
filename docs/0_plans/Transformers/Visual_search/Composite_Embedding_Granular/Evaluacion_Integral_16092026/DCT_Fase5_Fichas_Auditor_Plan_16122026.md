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

## 10. Diseño de 5.2 Extractor v2 (20/12)

### 10.1 Lo que enseña el extractor v1 (06/12), puntuado otra vez el 20/12 [V]
Evidencia: `r47_r51_06122026\r47_extractor_fichas.jsonl` (24 llamadas; 8 dieron HTTP 402 por falta de saldo).
- El modo `json_object` no obliga a seguir la forma: en envíos, muchas respuestas daban valores sueltos, sin cita
  (`"currency": "USD"`, `"name": "Envío estándar"`, zonas enteras).
- **`verify_ficha` no ve esos valores**: solo comprueba las hojas con forma `{value, evidence}`, así que un dato sin
  cita pasa con 0 problemas. Vale para fichas escritas a mano; para fichas de un modelo hace falta una comprobación
  de forma estricta.
- Truncamientos aceptados: `refund_processing_business_days` = `5` (entero) en lugar de `5-7` / `5 à 7`; pasa
  porque "5" está dentro de la cita.
- Diferencias de redacción que no son errores ("your original payment method" frente a "To your original payment
  method").
- El esquema del v1 no tenía `free_shipping_method` (añadido en R-62).

### 10.2 Decisiones [Y 20/12]
- Disparo: **reconciliador al final de cada ciclo de sincronización de la KB** (cada 5 min).
- **Una sola llamada al modelo** por extracción. La estabilidad se mide en el laboratorio; en producción la
  protección son las comprobaciones por código y la aprobación humana.
- Producción: **5.2 y 5.3 juntas**. 5.2 se mide y se cierra en el laboratorio; va a producción con 5.3 para que una
  página cambiada siempre tenga una vía de aprobación.
- Modelos a comparar en el laboratorio: `google/gemini-2.5-flash` y `openai/gpt-4.1-mini` (sustituidos en 10.6).

### 10.3 Diseño
- **A. Reconciliador.** Al terminar cada ciclo de la sincronización, para cada página de política (2 páginas × 3
  idiomas) compara la huella de la KB (`content_hash`) con la de su ficha aprobada y la de sus propuestas. Si ninguna
  ficha corresponde a la página actual, extrae. Un candado de PostgreSQL (`pg_try_advisory_xact_lock` por página e
  idioma) evita extraer dos veces con varias instancias. Si una instancia se apaga a mitad, el siguiente ciclo lo
  retoma. Una página nueva (otro idioma) sin ficha también se extrae.
- **B. Extracción.** OpenRouter, `response_format` `json_schema` con `strict: true` y `provider.require_parameters:
  true` (OpenRouter: el soporte va por proveedor y no todos lo cumplen al pie de la letra; hay que validar cada
  respuesta) [V 20/12, documentación de OpenRouter]. Temperatura 0 (sustituido en 10.6: valores por defecto del modelo). El esquema se genera a partir de las fichas
  actuales (una prueba garantiza que coinciden campo a campo). Los valores son siempre texto (los números también:
  "5.99", "5-7"). `page_title`, `page_handle` y el sha256 salen de la KB, no del modelo.
- **C. Comprobaciones por código** (todas obligatorias; si una falla, no hay propuesta y queda un log con el motivo):
  1. forma estricta: cada dato es `{value, evidence}` o `null`; listas de objetos con esos datos; nada suelto;
  2. la cita es literal y está dentro de UNA sola línea de la página (texto comparable de `verify_ficha`);
  3. el valor está dentro de su cita; un valor numérico es un tramo numérico COMPLETO de la cita ("5-7", "5 à 7",
     "12.99"; nunca "5" si la cita dice "5-7");
  4. un sí/no solo puede ser `true` con cita;
  5. en las listas (métodos, zonas), la cita de cada subcampo contiene el nombre del elemento (el plazo "2-3" del
     express no puede citar la línea del estándar).
  Regla de contexto (parte de C2), solo para cifras: la cita tiene al menos una palabra además del valor (un "5-7"
  suelto puede salir de cualquier línea). No se aplica a textos: "A tu método de pago original" o una moneda junto a
  su precio ("$50 USD") no tienen ese riesgo; aplicada a textos rechazaba datos correctos [V 20/12].
  Convención de nombres del prompt: método = solo la(s) palabra(s) que lo distinguen, como en la página ("estándar",
  no "Envío estándar"); zona = el nombre sin el paréntesis, y el texto del paréntesis va en `detail`;
  `free_shipping_method` = la palabra que distingue al método, como en la lista. Es la forma de las fichas aprobadas.
  Avisos que no bloquean y van en la diferencia: líneas de la página con cifras que ningún dato cita (posible dato
  olvidado); cifras distintas entre idiomas; campos que aparecen o desaparecen respecto a la ficha aprobada.
- **D. Resultado.** Fila `propuesta` (origen `extractor`) con la ficha, las comprobaciones, los metadatos de la
  extracción (modelo, sha del prompt, coste, ms) y la diferencia campo a campo frente a la aprobada. Log
  `policy_ficha_proposed id= page= lang= changed=` (lo usa 5.3). Si había una propuesta pendiente de la misma página
  e idioma con otra huella, pasa a `sustituida`. Migración 0004: columnas `checks` y `diff` (JSONB) y un índice
  único que impide dos propuestas para la misma (tienda, página, idioma, huella).
- **E. Límites.** Interruptor `POLICY_EXTRACTOR_ENABLED` (apagado si falta), tope diario de extracciones, una sola
  extracción por versión de página.
- **F. Lo que no cambia.** El chat solo usa fichas aprobadas; hasta la aprobación, la guarda del sha256 sigue
  cortando los datos de la página cambiada (y R-64 avisa).

### 10.4 Laboratorio de 5.2 — corpus, medidas y criterios (fijados ANTES de medir)
**Corpus** (los textos variantes y sus fichas esperadas los genera un script, de forma determinista):
- R (reales): las 6 páginas que sirve hoy la KB. Esperado = la ficha aprobada (si el sha256 no coincide, se para).
- V (variantes editadas, esperado = la ficha aprobada con la misma edición):
  V1 coste estándar 5.99 → 6.99 (es); V2 quitar la zona México (es); V3 plazo express 2-3 → 3-5 (en);
  V4 umbral de envío gratis 50 → 75 (fr); V5 método nuevo "económico: 8-10 días hábiles, $3.99 USD" (es);
  V6 quitar la línea del tiempo de procesamiento de devoluciones (en); V7 plazo de devolución 30 → 45 días (fr);
  V8 añadir "Aceptamos cambios de talla" (es) → `exchanges` con cita.
- T (trampa): T1 una página de ayuda sin datos de envío → ningún dato.
- Repetición del v1: las 16 respuestas reales del v1 se pasan por las comprobaciones (sin red).
**Medida:** `google/gemini-2.5-flash` (razonamiento desactivado) y `openai/gpt-4.1-mini` (sustituidos en 10.6), 3 repeticiones por caso,
una llamada por extracción (como en producción). "Aceptado" = pasa las comprobaciones C1-C5.
Igualdad de valores: números, sí/no y nombres de método o zona, iguales sin distinguir mayúsculas; descripciones
libres (`refund_to`, `detail`…), una contiene a la otra sin distinguir mayúsculas.
**Criterios por modelo:**
- L1 (seguridad, obligatorio): 0 datos aceptados con un valor distinto del esperado, en todo el corpus.
- L2 cobertura: al menos el 95 % de los datos esperados de R, aceptados e iguales.
- L3 variantes: en al menos 22 de las 24 extracciones de V, la diferencia frente a la ficha base es exactamente el
  campo editado; y en ninguna aparece otro campo cambiado a un valor incorrecto.
- L4 trampa: T1 con 0 datos aceptados en las 3 repeticiones.
- L5 repetición del v1: las comprobaciones rechazan todas las respuestas del v1 con valores sueltos o truncados
  (criterio de código, independiente del modelo).
- L6 estabilidad: en al menos 5 de las 6 páginas R, las 3 repeticiones dan la misma ficha aceptada.
- L7 coste y tiempo: mediana ≤ 0,01 USD por extracción y p95 ≤ 20 s.
**Elección:** el modelo que cumpla L1-L7; si cumplen los dos, el de mayor L2 y, si empatan, el más barato. Si
ninguno cumple L1, no hay extractor en producción: se revisa el diseño.

### 10.5 Cómo se aplican los criterios de 10.4 (precisiones escritas ANTES de medir, 20/12)
Ninguna cambia un umbral; dicen cómo se cuenta lo que 10.4 ya fija.
- **Listas:** los elementos se emparejan por nombre (regla de igualdad de nombres), no por posición. Un elemento
  extraído sin pareja esperada es un dato distinto (L1); uno esperado sin pareja es un dato que falta (L2/L3).
- **Números:** iguales si tienen las mismas cifras en el mismo orden ("5-7" = "5 à 7"; "5,99" = "5.99").
- **L3:** una extracción V cuenta si está aceptada y todos sus datos son iguales al esperado (sin distintos ni
  faltantes). Equivale a "la diferencia frente a la base es exactamente el campo editado, con el valor correcto".
- **L4:** una extracción rechazada de T1 tiene 0 datos aceptados.
- **L5:** ya medido sin red (10.1): 15/16 respuestas del v1 rechazadas; la única aceptada tiene los valores de la
  ficha aprobada (no tiene valores sueltos ni truncados) → CUMPLE.
- **L6:** "la misma ficha" = el mismo JSON (valores y citas), aceptado en las 3 repeticiones.
- **L7:** coste = el que devuelve OpenRouter (`usage.cost`); tiempo = la llamada completa medida por el script.
- **Llamadas sin respuesta:** un fallo de red o un 5xx tras 2 reintentos cuenta como "nada aceptado" (penaliza L2,
  L3, L6). Un 400/401/402/403/404 (petición, clave, crédito, ningún proveedor con esquema estricto) para la medición
  sin puntuar: el resultado sería engañoso.
- **Guardas del paquete:** (1) cada página real debe tener el sha256 de su ficha aprobada; (2) antes de la primera
  llamada, el esperado de cada caso debe pasar C1-C5 contra su propio texto y cambiar solo lo editado. Si falla
  cualquiera, se para sin gastar.
- **Herramientas:** `lab52_corpus.py` (corpus), `f52_lab_medir.py` (medición, guarda todo en jsonl),
  `lab52_puntuar.py` (L1-L7 y elección). Prompt `PROMPT_SHA256 = 84f184b9208f…`.

### 10.6 Cambio de modelos y de petición (20/12, ANTES de medir)
**Qué pasó [V]:** el paso 0 (commit `f58d6bf`, criterios 10.4-10.5) se ejecutó bien. En el paso 1, las 6 páginas
tenían el sha256 de su ficha aprobada y el corpus pasó su guarda; la primera llamada a `google/gemini-2.5-flash`
devolvió HTTP 404 "no longer available on OpenRouter: no provider serves this model anymore". El paquete paró sin
puntuar (0 USD). La evidencia de ese intento se conserva (`f52_medicion.jsonl`, `f52_medicion_registro.txt`).
**Al buscar el sustituto [V, documentación de OpenAI, 20/12]:** OpenAI apaga `gpt-4.1-mini`, `gpt-4o-mini` y
`gpt-4.1` el **14/01/2027** (aviso del 14/10/2026; sustituto recomendado `gpt-6-luna`). El extractor no puede nacer
con un modelo que caduca en 25 días.
**Decisiones [Y 20/12]:**
- Modelos: `google/gemini-3.5-flash-lite-20260721` (Google lo da como sustituto de Gemini 2.5 Flash; mismo precio en
  OpenRouter, 0,30/2,50 USD por millón; razonamiento mínimo por defecto) y `openai/gpt-6-luna-20260922` (0,10/0,50
  USD por millón). Ids con fecha: el modelo no cambia solo (los ids sin fecha son alias que siguen a la última
  versión).
- Petición: **sin `temperature` y sin `reasoning`** (valores por defecto de cada modelo). Motivo: los dos modelos
  razonan; OpenAI suele rechazar `temperature` en modelos que razonan y Google recomienda no cambiarla en Gemini 3;
  con `require_parameters: true` un parámetro no admitido deja el modelo sin proveedor (otro 404). Sustituye
  "Temperatura 0" (10.3 B) y "razonamiento desactivado" (10.4). `max_tokens` 8000 (el razonamiento cuenta como
  salida). Se registran además `finish_reason`, el proveedor y los tokens de razonamiento.
- Los criterios L1-L7 y sus precisiones (10.4-10.5) **no cambian**. L6 (estabilidad entre repeticiones) cubre el
  riesgo de no fijar la temperatura.
- Riesgo de producción: el chat usa `openai/gpt-4o-mini` (redactor, mensaje de la búsqueda visual) y
  `openai/gpt-4.1-mini` (reformulación KB, enrutado, clasificador de políticas). Pasa al orden de trabajo **justo
  después de 5.2 + 5.3**, con su propio banco de fidelidad y antes del 14/01/2027.

### 10.7 Resultado del intento 2 y correcciones para el intento 3 (20/12, ANTES de medir otra vez)
**Resultado del intento 2 [V]** (`f52_medicion_intento2.jsonl`, 90 llamadas, 0 errores, 0,11 USD; puntuación
`f52_puntuacion_intento2.txt`). Con los criterios fijados, **ninguno pasa**:
| | L1 | L2 | L3 | L4 | L6 | L7 |
|---|---|---|---|---|---|---|
| gemini-3.5-flash-lite | 0 ✔ | 82,7 % ✘ | 22/24 ✔ | ✔ | 2/6 ✘ | 0,0027 USD, p95 3,8 s ✔ |
| gpt-6-luna | 0 ✔ | 88,9 % ✘ | 14/24 ✘ | ✔ | 3/6 ✘ | 0,00055 USD, p95 8,9 s ✔ |
La seguridad se cumple: 0 datos falsos aceptados en 90 extracciones. Las 4 citas alteradas por el modelo se
rechazaron (C2).
**Causas [V, análisis de las respuestas]:**
1. Gemini altera citas largas: en la línea del envío gratis (es) mete palabras en inglés ("mayores **to** $50",
   "GRATIS** **in** compras"). C2 las rechaza y la extracción entera se pierde (2 de 3 en `R_shipping_es`, 2 de 3
   en V5). Es lo único que le quita cobertura: sus extracciones aceptadas tienen todos los datos.
2. Las citas válidas varían de una repetición a otra sin cambiar el dato: con o sin `**`, con o sin la marca de
   lista ("1. ", "- "), y "Standard"/"standard". Casi todo el fallo de L6 de Gemini viene de aquí.
3. GPT-6 Luna deja `tracking_email_with_estimated_date` en null en 16 de 24 extracciones de envíos (R y V) (todos los
   fallos de L3). El dato está repartido en dos líneas ("recibirás un correo electrónico con:" y, en la lista,
   "Fecha estimada de entrega") y la cita debe ser de una sola: el campo es ambiguo, no solo el modelo.
4. Un `false` (`same_or_next_day_delivery`, cuando la página no lo dice) hizo rechazar una extracción entera (C4).
**Correcciones [Y 20/12] (el diseño cambia; los criterios L1-L7 y su forma de contarlos NO):**
- D1 Forma canónica por código de la ficha aceptada: cita en texto comparable (sin markdown, espacios colapsados,
  sin la marca de lista inicial) y nombres de método en minúsculas, como en las fichas aprobadas. La cita canónica
  sigue siendo un trozo de la línea: `verify_ficha` la acepta (comprobado con las 86 extracciones aceptadas).
  Motivo de producción: sin esto, cada ciclo podría proponer una ficha "distinta" con los mismos datos (diferencias
  falsas y avisos de aprobación de más). L6 se mide sobre la ficha que se propondría (la canónica).
- D2 Prompt: la cita se copia carácter a carácter y se dice que el código la compara; usar el trozo MÁS CORTO que
  contenga el valor y lo que significa; no mezclar palabras de las instrucciones. Si/no: null, nunca false.
- D3 Campo del seguimiento: se aclara que vale un elemento de la lista de lo que trae el correo, y que la cita es la
  línea que nombra la fecha estimada.
- D4 Un `false` en un sí/no se descarta (pasa a null, con aviso) en vez de rechazar toda la extracción. Nunca se
  guarda un false.
Prompt nuevo `PROMPT_SHA256 = c0c29e069b88…`.
**Estimación [H], no es medida:** pasando las respuestas del intento 2 por D1 y D4 (sin D2/D3, que cambian el
prompt), GPT-6 Luna sube a L2 97,5 % y Gemini a L6 4/6; L3 de Luna y L2 de Gemini dependen de D2/D3. Solo cuenta
el intento 3, con respuestas nuevas.
**Riesgo de ajustar al corpus:** D1, D2 y D4 son generales; D3 se basa en lo visto en este corpus. La prueba fuera
del corpus será la aprobación humana de 5.3 con páginas reales cambiadas.

### 10.8 Resultado del intento 3 y corrección D5 para el intento 4 (20/12, ANTES de medir otra vez)
**Resultado del intento 3 [V]** (`f52_medicion_intento3.jsonl`, 90 llamadas, 0 errores, 0,11 USD). Ninguno pasa:
| | L1 | L2 | L3 | L4 | L6 | L7 |
|---|---|---|---|---|---|---|
| gemini-3.5-flash-lite | 0 ✔ | 91,4 % ✘ | 20/24 ✘ | ✔ | 4/6 ✘ | 0,0027 USD, p95 3,3 s ✔ |
| gpt-6-luna | 0 ✔ | **100 %** ✔ | **24/24** ✔ | ✔ | **2/6** ✘ | 0,00052 USD, p95 7,6 s ✔ |
- D2-D4 funcionaron en GPT-6 Luna: el seguimiento ya no queda en null y ningún `false` tumba una extracción.
- Gemini sigue alterando la línea larga del envío gratis ("GRATIS** **in** compras") pese a D2: 5 extracciones
  rechazadas. **Se descarta** (es un límite del modelo, no se arregla por código sin aceptar citas alteradas).
- L6 de Luna [V]: en todas las repeticiones los **valores** coinciden salvo un texto libre (`refund_to` es: "A tu
  método de pago original" / "método de pago original"); lo demás es **qué trozo de la misma línea** cita
  ("Envío estándar GRATIS en compras mayores a $50 USD" con o sin el paréntesis final; "5,99 USD" o "Livraison
  standard : 5,99 USD").
- Aceptar Luna ahora sería cambiar L6 después de medir: no se hace.
**Corrección D5 [Y 20/12] (solo código; el prompt no cambia, `PROMPT_SHA256 = c0c29e069b88…`):** la cita guardada
es la **línea entera** de la página que contiene el trozo citado (texto comparable, sin la marca de lista). Si el
trozo está en varias líneas, la primera. Sigue siendo literal (es una línea de la página) y `verify_ficha` la acepta.
Las 6 fichas aprobadas pasan y conservan sus valores.
**Estimación [H], no es medida:** con D5, las respuestas del intento 3 darían a Luna L6 5/6, justo en el umbral
(queda `refund_to` es). Solo cuenta el intento 4, con respuestas nuevas.
**Intento 4:** solo `openai/gpt-6-luna-20260922`, 3 repeticiones (45 llamadas), mismo corpus y mismos criterios
L1-L7. Si L6 vuelve a fallar, no hay extractor con este diseño: fichas a mano (5.1 y R-64) y se sigue con 5.3/5.4.
**Nota para producción:** el reconciliador extrae una sola vez por versión de página, así que la variación entre
repeticiones no genera propuestas repetidas; L6 sigue siendo el criterio porque una ficha inestable haría que la
diferencia que ve quien aprueba dependa del azar.

### 10.9 Resultado del intento 4 y cierre de 5.2 SIN extractor automático (20/12) [V]
**Intento 4** (`f52_medicion_intento4.jsonl`, solo `openai/gpt-6-luna-20260922`, 45 llamadas, 0 errores, 0,019 USD):
L1 0 ✔ · L2 100 % ✔ · L3 23/24 ✔ · L4 ✔ · L5 ✔ · **L6 4/6 ✘** · L7 0,00044 USD, p95 8,5 s ✔.
- D5 funcionó: en las páginas R ya no varía ninguna cita.
- Lo que queda es el **valor** de un texto libre, `refund_to`: "A tu método de pago original" / "tu método de pago
  original" (es) y "original payment method" / "your original payment method" (en). Todos son correctos y literales;
  cambia cuánto de la frase toma el modelo.
- El único fallo de L3 (V4 r3) son 4 `detail` de zona en null: un dato que falta, no un dato falso.
**Decisión (regla escrita en 10.8 antes de medir):** 5.2 se cierra **sin extractor automático**. Las fichas siguen
a mano: 5.1 (base de datos, aprobadas) y R-64 (aviso cuando una página cambia y su ficha deja de valer). Ningún
cambio en producción; el módulo del laboratorio (`policy_extractor.py`) no entra en el repo.
**Coste total del laboratorio:** 0 + 0,11 + 0,11 + 0,02 ≈ 0,24 USD en 225 llamadas; 0 datos falsos aceptados.
**Lo que sí queda probado y se reutiliza:**
- Las comprobaciones C1-C5 (cita literal en una línea, tramo completo, nombre del elemento, solo true) paran todos
  los datos alterados que produjeron los modelos (citas con palabras de otro idioma, `false`, citas de otra línea).
- La forma canónica (D1, D5) y "false pasa a null" (D4).
- GPT-6 Luna con el prompt `c0c29e069b88`: cobertura del 100 % en las páginas reales.
**Idea para 5.3 [Y 20/12, a valorar]:** usar la extracción como **borrador** que revisa una persona en la página de
aprobación, en vez de como extractor que debe ser estable por sí solo. Si se adopta, será un diseño nuevo con sus
propios criterios, fijados antes de medir (los de 10.4 no se reutilizan a posteriori). Candidato a estudiar:
conservar el dato aprobado cuando su línea citada sigue igual en la página nueva, para que el borrador solo cambie
lo que cambió en la página.
**Siguiente [Y 20/12]:** 5.3 (aprobación por email) y 5.4 (auditor). La migración de `gpt-4o-mini` y `gpt-4.1-mini`
(apagado el 14/01/2027, 10.6) sigue pendiente con fecha límite.
**Lecciones:**
- 7.149 Un modelo puede desaparecer de un día para otro (gemini-2.5-flash, 404 el 20/12) y los avisos de retirada
  llegan meses antes (OpenAI, 14/10 para el 14/01): hay que vigilar los modelos en uso, no descubrirlo al fallar.
- 7.150 Con salida estricta, un `temperature` o `reasoning` no admitido por el modelo puede dejarlo sin proveedor
  (`require_parameters`); en modelos que razonan, mejor los valores por defecto y medir la estabilidad.
- 7.151 Separar la seguridad (comprobación por código contra la fuente) de la calidad (el modelo): con la primera,
  los errores del modelo cuestan cobertura, nunca veracidad. En 4 intentos, 0 datos falsos aceptados.
- 7.152 La estabilidad tiene dos partes: la forma (qué trozo se cita), que el código puede fijar, y el valor de los
  textos libres, que solo controla el modelo. Para datos que deben ser estables, mejor campos de valor cerrado
  (número, sí/no, lista de opciones) que texto libre.
- 7.153 Regla de parada escrita antes de medir (10.8): evita seguir ajustando el diseño al mismo corpus hasta que
  "pase".

## 11. Diseño de 5.3: borrador revisado por una persona y aprobación por email (21/12)

### 11.1 Decisiones [Y 21/12]
- Las propuestas salen de un **borrador** de `openai/gpt-6-luna-20260922` (prompt `c0c29e069b88`), anclado a la
  ficha aprobada (D6, 11.3). Antes, laboratorio 5.3a con criterios propios (11.4).
- Enlace del email: **token de un solo uso** (aleatorio; en la base de datos solo su sha256; caduca a las 72 h;
  aprobar o rechazar es un POST; al aprobar se vuelve a comprobar contra la página actual). Sin secreto nuevo.
  Riesgo aceptado: el enlace viaja en un log (así funciona el email de R-64), visible para quien lea los logs.
- La página de aprobación permite **ver y decidir** (Aprobar / Rechazar), sin editar. Para corregir: rechazar y
  ficha a mano.

### 11.2 Flujo en producción (se implementa solo si 5.3a cumple)
1. La sincronización de la base de conocimiento guarda una página de política con otra huella → encola la
   reconciliación de (tienda, página, idioma). Una sola instancia la hace (bloqueo consultivo de PostgreSQL).
2. Textos: página nueva (base de conocimiento) y página anterior = la versión de `kb_content_versions` cuya huella es
   la `source_content_sha256` de la ficha aprobada (misma función de huella [V, código]). Si ya no existe, no hay
   ancla: todo sale del modelo (y el email lo dice).
3. Una llamada al modelo (esquema estricto, sin temperature ni reasoning, tiempo máximo) → `build_draft` (D6 +
   C1-C5 contra la página nueva). Rechazado → log `policy_ficha_draft_rejected` con los errores; no hay propuesta
   (R-64 ya avisa de que la ficha quedó vieja).
4. Aceptado → fila `propuesta` (origen `extractor`) con borrador, comprobaciones, diferencia por nombre (D7), origen
   de cada dato (aprobado / modelo), modelo, prompt, coste; una propuesta pendiente anterior de la misma página pasa a
   `sustituida`. Aunque los datos no cambien (cambió otra parte de la página), también es propuesta: las fichas
   cambian solo al aprobar (sección 7).
5. Log `policy_ficha_proposed` con id, página, idioma, número de cambios y el enlace → alerta basada en logs con
   extractor de etiquetas → email con el enlace (la documentación de la alerta admite `${log.extracted_label.KEY}`
   [V, documentación de Cloud Logging, 21/12]).
6. GET de la página de revisión: valida el token y muestra qué líneas de la página cambiaron y qué datos de la ficha
   cambian (antes, después, cita, origen), con dos formularios POST. Un GET nunca cambia nada.
7. POST aprobar: token válido; la página actual debe tener la huella de la propuesta (si no: "la página volvió a
   cambiar; llegará otra propuesta"); `verify_ficha` sin problemas; en una transacción, la aprobada anterior pasa a
   `sustituida` y la propuesta a `aprobada`; el token queda usado. Las instancias la cargan en su siguiente refresco
   (≤ 5 min, 5.1). POST rechazar: `rechazada`, token usado.
8. Interruptor `POLICY_DRAFTS_ENABLED` (apagado si falta) y tope diario de llamadas. Migración 0004 para las
   columnas nuevas.

### 11.3 Diseño del borrador
- **D6 Anclaje:** un dato aprobado cuya línea (en la página anterior) sigue **igual** en la página nueva se conserva
  tal cual, con esa línea como cita. Solo los datos de líneas nuevas o cambiadas salen del modelo. En listas, por
  subdato y emparejando por nombre; un elemento aprobado sin línea vigente ni pareja en el modelo desaparece; los
  elementos nuevos del modelo van al final. El borrador entero pasa C1-C5 contra la página nueva.
- **D7 Diferencia por nombre:** los elementos de lista se identifican por su nombre (`methods[express].cost`), no por
  su posición: quitar una zona no aparece como "cambiaron todas las de después".
- Origen de la idea: el intento 4 (10.9) mostró que lo inestable era el texto libre de líneas que no cambian. Para
  no medir solo con lo ya visto, se añaden 4 variantes nuevas (V9-V12), escritas antes de ver respuestas sobre ellas.

### 11.4 Laboratorio 5.3a — criterios fijados ANTES de medir
- **Corpus:** las 6 páginas reales (R) + V1-V8 (10.4) + **V9** es plazo de devolución 30 → 15; **V10** en zona
  nueva "Canada (all provinces)"; **V11** fr procesamiento "5 à 7" → "7 à 10"; **V12** en se deja de ofrecer el
  express (se quitan sus líneas de plazo y de precio) + T1 (página de envíos es sustituida por una sin datos).
  Ancla en todos los casos: la ficha aprobada y la página real de esa página e idioma.
- **Medida:** solo `openai/gpt-6-luna-20260922`, 3 repeticiones (57 llamadas, unos 0,03 USD). Guardas: páginas con
  la huella de su ficha; cada esperado pasa C1-C5, cambia solo lo editado y su borrador anclado lo reproduce.
- **Igualdad:** la de 10.4-10.5. Llamada sin respuesta o borrador rechazado = sin borrador.
- **B1** 0 datos de borrador distintos del esperado (incluye un dato donde se esperaba null).
- **B2** R: 18/18 borradores aceptados e iguales a la ficha aprobada.
- **B3** V1-V12: ≥ 33/36 borradores aceptados con todos los datos iguales al esperado.
- **B4** T1: 3/3 sin datos aceptados.
- **B5** V1-V12: ≥ 10/12 variantes con el mismo borrador (valores y citas) en las 3 repeticiones.
- **B6** coste mediano ≤ 0,01 USD y p95 ≤ 20 s.
- **Regla de parada:** si no cumple B1-B6, no hay borrador automático y 5.3 sigue con propuestas manuales (misma
  aprobación por email; la ficha la escribe una persona).
- Herramientas: `f52_lab_medir.py --borrador`, `lab52_corpus.py` (V9-V12), `lab53_puntuar.py` (B1-B6),
  `policy_extractor.py` (`anchor_draft`, `build_draft`).

### 11.5 Resultado del laboratorio 5.3a (21/12) [V] — CUMPLE
`f52_medicion_borrador1.jsonl` (commit de criterios `f14d26b`), solo `openai/gpt-6-luna-20260922`, 57 llamadas,
0 errores, **0,025 USD**:
| B1 | B2 | B3 | B4 | B5 | B6 |
|---|---|---|---|---|---|
| 0 ✔ | 18/18 ✔ | 36/36 ✔ | 0 de 3 ✔ | 12/12 ✔ | 0,00047 USD, p95 7,3 s ✔ |
- Comprobación independiente, más estricta que B1/B3 (valores exactos, sin la regla de "uno contiene al otro"):
  0 borradores con algún valor distinto del esperado; los 57 pasan `verify_ficha` (la guarda de 5.1).
- Las variantes nuevas también: V10 añade solo `zones[canada]`; V12 quita solo `methods[express]` (el modelo no
  lo mantuvo pese a que la línea del envío gratis aún dice "express"); V5 añade solo `methods[económico]`.
- **Decisión (regla de 11.4):** las propuestas de 5.3 salen del borrador de GPT-6 Luna anclado a la ficha
  aprobada.

### 11.6 Plan de implementación de 5.3 (21/12)
- **E1** `src/api/core/policy_extractor.py` (el del laboratorio, sin red) + pruebas con las 6 páginas reales.
- **E2** Migración 0004: estado nuevo `fallida` (borrador que no pasó las comprobaciones: se guarda con sus errores
  y no se reintenta para esa versión de la página); columnas `draft_meta`, `checks`, `diff`, `origin_map` (JSONB),
  `review_token_sha256`, `review_token_expires_at`, `decided_at`, `decided_by`; índice único (tienda, página,
  idioma, huella) para las filas del extractor: una sola extracción por versión de página, aunque haya varias
  instancias.
- **E3** Reconciliador (tras cada ciclo de sincronización; bloqueo consultivo), llamada al modelo, página de revisión
  (GET) y decisiones (POST), interruptor `POLICY_DRAFTS_ENABLED` (apagado si falta) y tope diario.
  Para la página anterior se exige que `sha256(contenido de la versión)` sea la huella de la ficha aprobada; si no
  coincide o ya no existe, no hay ancla.
- **E4** Alerta por email con el enlace (extractor de etiquetas), despliegue y validación de punta a punta.
- La validación de punta a punta necesita cambiar una página de política en Shopify: se decidirá con Yasmani qué
  cambio (sin datos falsos en textos legales públicos) antes de desplegar.

### 11.7 Paquete de producción de 5.3 — criterios fijados ANTES de ejecutar (21/12)
**Diseño final [V, laboratorio con PostgreSQL 16 real]:**
- `policy_drafts.py`: reconciliador con su **propio temporizador** (cada 300 s, como la sincronización) en vez de
  engancharlo dentro de la sincronización: mismo efecto (latencia ≤ 10 min), sin tocar `shopify_kb_sync.py`, y se
  recupera solo si un ciclo falla. Lee la página de `kb_contents` (mismo texto que sirve la base de conocimiento,
  `KBAnswer.answer = content` [V, código], sin caché ni caída a otro idioma). Bloqueo consultivo por página.
- `policy_review_router.py`: GET/POST sin dependencias nuevas; todo el texto escapado; cabeceras `no-store`,
  `no-referrer`, `noindex`, CSP. El servicio no tiene autenticación global por middleware [V, código]: la ruta es
  pública y la protege el token.
- Migración 0004 probada: subir, bajar y volver a subir; idempotente; las 6 aprobadas intactas.
- 25 pruebas nuevas (`test_f53_policy_drafts.py`): 14 sin base de datos y 11 con PostgreSQL real (se saltan si falta
  `F53_TEST_PG_DSN`; en el laboratorio, 25/25). Incluyen dos instancias a la vez (1 sola propuesta), token de un solo
  uso, caducado, página cambiada otra vez (409), tope diario, sin respuesta del modelo (se reintenta) y la página de
  revisión de punta a punta.
**Paquete 1 (no despliega ni escribe en la base de datos):**
- **M0** (solo lee producción): `alembic_version = 0003`; existe `policy_fichas_status_check`; filas = 6
  `aprobada` y ninguna del extractor; las 6 páginas existen en `kb_contents` (categoría general) y su `content_hash`
  es la huella de su ficha aprobada; existe `kb_content_versions`.
- **S0**: sondas "antes" (las 14 de 5.1, 3 rondas) en la revisión actual.
- **T**: lista de pruebas de 5.1 + `test_f53_policy_drafts.py` en verde; se esperan 1342 passed, 11 skipped,
  1 deselected. Si fallan: se restaura y no hay commits.
- Commits: B1 (migración, extractor, borradores, página de revisión, pruebas y páginas de prueba), B2
  (`main_unified_redis.py`), B3 (`env-vars.yaml` con `POLICY_DRAFTS_ENABLED: "false"`), C (este DCT).
**Paquete 2 (se fijará con el resultado del 1; esquema):** M1 migración 0004 en producción (6 aprobadas idénticas
antes y después); D1 despliegue con el interruptor apagado; D2 sondas "después" iguales a las de "antes" (criterio
D3 de 5.1); D3 la página de revisión responde 404; A1 alerta por email con el enlace (prueba con `-Probar`); E1
encender sin reconstruir y comprobar que, sin cambios en las páginas, no hay llamadas al modelo; E2 prueba de punta a
punta con un cambio real de una página (a decidir con Yasmani, sin datos falsos en textos legales).


### 11.8 Resultado de los paquetes 1 y 2, la alerta y criterios del paquete 3 (21-22/12)
**Paquete 1 (21/12) [V]:** M0 CUMPLE (0003; existe `policy_fichas_status_check`; 6 aprobadas manuales; las 6 páginas
con huella = la de su ficha aprobada; existe `kb_content_versions`). Sondas "antes" 42/42 sin errores en
`00365-dk6`. Pruebas: 1342 passed, 11 skipped, 1 deselected (108 s). Commits `9234179` (B1), `265d7ab` (B2),
`05f711e` (B3), `95cce5b` (C); los ficheros del repo tienen el sha256 del paquete.

**Paquete 2 (21/12) [V]:** M1 CUMPLE (0004; el CHECK admite `fallida`; 5 índices; 21 columnas; RLS sin FORCE; las 6
aprobadas idénticas a M0). Imagen construida y probada (SMOKE OK, incluida la forma de la petición a OpenRouter con
openai 3.16.2), desplegada como `retail-recommender-00366-l57` (14:20:57Z) con el interruptor apagado. Sondas
"después" 42/42; validación d1-d4 CUMPLE (69 + 10 variables; interruptor `false`; 6/6 lecturas de fichas; 0 eventos de
5.3; 15/15 párrafos idénticos; notas iguales; página de revisión 404). Mediana de latencia 2332 → 2274 ms.

**Alerta por email (A1) [V]:** política `alertPolicies/3951348631835377935`, canal de email de R-64.
- v1 (corregida antes de ejecutar): la documentación iba en un here-string con comillas dobles, que habría vaciado
  `${log.extracted_label...}`; pasa a `@'...'@`.
- v1 → 400 sin motivo: la v2 muestra el cuerpo del error.
- v2 → "unsupported escape sequence": el lenguaje de los extractores no admite `\S`; la v3 usa `([^ ]+)`.
- v3: A1 CUMPLE. La primera prueba (16:24) no llegó; la segunda (17:06) sí: la primera se escribió antes de que la
  política recién creada estuviera activa (lección 7.133). Desde ahora la espera va dentro de los scripts.
- **T3** (criterio fijado antes de medir: 3 emails, cada uno con su enlace): 3 entradas a 5 s (es, en, fr) a las
  17:57:54-17:58:04 → 3 emails a las 17:59, cada uno con su enlace (`…0001…-es`, `…0002…-en`, `…0003…-fr`).
  **CUMPLE**: un email por propuesta sirve también cuando cambian los tres idiomas a la vez.

**Hallazgos al preparar el paquete 3 [V]:**
- **Instancias:** `cpu-throttling=false` (CPU siempre, mientras vive una instancia) y `minScale=0`
  [Y: se queda así; activarlo cuesta y aún no hay clientes reales]. Sin instancia no corren la sincronización ni el
  reconciliador: un cambio hecho con el servicio apagado se ve cuando entra la siguiente visita. En las pruebas, el
  script mantiene el servicio despierto con `/health` cada 60 s. Para la tienda real: sesión de R-39.
- **R-66 (nuevo): las traducciones editadas solas no se sincronizan.** La sincronización periódica (M4) solo relee
  una página cuando cambia su `updated_at`; la sincronización completa solo ocurre en el primer ciclo de cada
  instancia. Editar una traducción NO cambia el `updated_at` de la página [V, Shopify: p. ej. "cómo devolver un
  producto" página 18/01, traducción fr 14/06]. Consecuencia: si solo cambia el texto en/fr, la base de conocimiento
  (y por tanto 5.3) no lo ve hasta que arranca otra instancia. Al guardar la página base sí se releen todas sus
  traducciones, y la lectura no descarta las marcadas `outdated` [V, `get_page_translations`]. Para E2 basta un
  orden fijo (en y fr primero, es al final). Corregirlo antes de la prueba en la tienda de Chile (se decide con
  Yasmani cuándo).

**Paquete 3 — encender y prueba de punta a punta con Chile. Criterios fijados ANTES de ejecutar (22/12):**
Cambio real [Y 21-22/12]: la tienda de Chile envía a todo el país; debajo de México se añade
`- Chile (todo el territorio)` / `- Chile (entire territory)` / `- Chili (tout le territoire)`.
- **B4** (commit antes de desplegar): `env-vars.yaml` con `POLICY_DRAFTS_ENABLED: "true"` (única línea que cambia) y
  este DCT; `git add` con rutas explícitas; el commit contiene esos 2 ficheros. Despliegue SOLO de configuración
  (`--update-env-vars`, misma imagen `sha256:037e2aa6…`), con la condición previa de que la revisión servida sea
  `00366-l57` con el 100 % del tráfico y el interruptor apagado.
- **E1** (con el servicio despierto, a partir de 11 min tras encender; sin cambios en las páginas):
  - e1a: revisión nueva con el 100 % del tráfico, misma imagen, `POLICY_DRAFTS_ENABLED = "true"`, 69 + 10 variables
    y todas las demás variables (nombre y valor) y los nombres de los secretos iguales a `00366-l57`; `/health` 200.
  - e1b: al menos un `policy_drafts_loop_started` y 0 eventos `policy_ficha_*` (sin cambios no hay llamadas al
    modelo, ni propuestas, ni errores, ni saltos). Nota: no hay log por ciclo, así que E1 prueba la ausencia; que el
    temporizador trabaja lo prueba E2.
  - e1c: las fichas de 5.1 siguen funcionando: arranque del temporizador de fichas, todas las lecturas rows=6
    valid=6, 0 errores, filas inválidas, caducidades o `policy_answer_error stage=facts_db`.
  - e1d: `GET /policy-fichas/review/<uuid aleatorio>?t=x` → 404 con "propuesta no encontrada".
  - e1e: sondas "encendido" (14 × 3) frente a "después" (paquete 2): los criterios a-d de d3.
- **E2a** (el vigilante se lanza justo después de guardar es; las traducciones en y fr se guardan antes): en 12 min,
  exactamente 3 `policy_ficha_proposed` de `policy_shipping` (es, en, fr), 0 de `policy_return`, 0
  `policy_ficha_draft_rejected` / `_error` / `_skipped`.
- **E2b** (Yasmani, en la página de cada email): la parte 1 solo muestra la línea de Chile añadida (nada quitado);
  la parte 2 solo cambia la zona de Chile (origen «modelo») y todo lo demás es «aprobado»; se aprueba → "Propuesta
  aprobada"; al volver a abrir el enlace: "ya no está pendiente (estado: aprobada)" y sin botones. Si algo no es
  correcto: Rechazar y parar.
- **E2c** (a partir de 330 s tras la última aprobación):
  - base de datos: `aprobada/extractor` = 3, `aprobada/manual` = 3, `sustituida/manual` = 3, 0 `propuesta`,
    0 `fallida`, 0 `rechazada`; las 3 aprobadas de `policy_return` idénticas a M0 (versión, huella, sha256 de la
    ficha); las 3 de `policy_shipping` con versión M0 + 1, origen extractor y huella = la de su página; el `diff` de
    cada una tiene exactamente 2 entradas: `zones[chile].name` null → "Chile" y `zones[chile].detail` null →
    "todo el territorio" (en: "Chile" / "entire territory"; fr: `zones[chili]`, "Chili" / "tout le territoire");
  - logs: 3 `policy_ficha_decided decision=aprobada`, 0 `rechazada`, 0 `policy_ficha_review_error`; las lecturas de
    fichas posteriores rows=6 valid=6 y 0 errores;
  - enlace ya usado: POST "aprobar" con ese token → 403 "esta propuesta ya se decidió" (el token no se imprime);
  - chat, 3 preguntas de destino Chile (es, en, fr) × 3 rondas: en cada respuesta cuyo clasificador eligió
    `shipping_destination`, el párrafo de política nombra Chile (fr: Chili); al menos 1 así por idioma; 0 motivos
    `sin_ficha` o `pagina_cambiada`;
  - sondas "final" (14 × 3) frente a "encendido": criterios a-d de d3 (el resto de la ficha de envíos no cambió).
- **Regla de parada y vuelta atrás:** cualquier NO CUMPLE para el paquete y no se repite con otros tiempos.
  E1 mal → `f53p_vuelta_atras.ps1 -Cambio interruptor`. Propuesta mal → Rechazar; después, quitar las líneas de
  Chile en Shopify (la página vuelve a la huella de la ficha aprobada) y apagar el interruptor. Push solo después de
  E2c, y lo hace Yasmani.

### 11.9 Paquete 3, intento 1: E1 NO CUMPLE por un fallo del enrutador; criterio d ajustado e intento 2 (23/12)
**Intento 1 [V]:** B4 `cb459fc` (commit antes de desplegar); encendido en `00367-j99` (22/12 23:22:53Z), misma imagen.
E1: e1a-e1d CUMPLE (servicio; `policy_drafts_loop_started` y 0 eventos `policy_ficha_*`; fichas 3 lecturas 6/6;
página de revisión 404). e1e: a-c CUMPLE (42 + 42 sin errores; 11/11 párrafos idénticos), **d NO CUMPLE**: N6
("me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M?") ronda 2 sin la nota `exchanges`, en
`kb:product_sizing` y en 5161 ms (las otras 2 rondas y las 6 de "antes"/"después": `kb:policy_return` con la nota,
1,4-1,8 s). **E1 NO CUMPLE.** Regla de parada aplicada: `f53p_vuelta_atras.ps1 -Cambio interruptor` → `00368-wbs`,
interruptor apagado, 100 % del tráfico. El commit B4 (`"true"`) queda en local, sin push.

**Causa [V, logs de `00367-j99`]:** `23:24:22.87Z intent_llm_router route=failed label=- ms=3001 model=-
error=TimeoutError query_chars=66 trigger=t5p before=kb:product_sizing` (N6 tiene 66 caracteres; sus rondas 1 y 3:
`route=topic label=account_modifications` → `moment=return_exchange page=policy_return`). Al agotarse los 3 s del
enrutador (`INTENT_ROUTER_TIMEOUT_S`, modelo `openai/gpt-4.1-mini`) se usa la regla y la pregunta se queda en tallas.
No depende de 5.3: el reconciliador no hizo ninguna llamada y la del enrutador va a OpenRouter. En esa ventana (sondas
"encendido", 23:23:32-23:25:17Z): 1 `route=failed` de 33 decisiones del enrutador.
- **Hallazgo (para la migración de modelos):** cuando el enrutador agota su tiempo, una pregunta de cambio recibe la
  respuesta de tallas sin la política de cambios. Medir la frecuencia de `route=failed` en el banco de la migración.

**Criterio d ajustado [Y 23/12], fijado ANTES del intento 2 (vale para e1e y para c5 de E2c):** las notas de página
deben ser iguales en todas las respuestas, SALVO las que los logs atribuyen a un fallo del enrutador en esa misma
petición: un evento `intent_llm_router route=failed` con `query_chars` = longitud de la pregunta y hora dentro de
[`t_inicio` − 0,5 s, `t_inicio` + ms + 1 s]. Esas respuestas se muestran aparte y no cuentan; como mucho 3 por fase
de 42 (si hay más, la medición no vale: NO CUMPLE). Las sondas guardan ahora `t_inicio` (hora UTC de inicio) y E1
exige que lo lleven las 42. Es un cambio de criterio hecho después de ver un fallo: se acepta porque la causa es
externa, está demostrada en los logs y se identifica petición a petición; el intento 1 sigue contando como NO CUMPLE.
Comprobación del criterio con los datos reales del intento 1 (`t_inicio` aproximada): N6 r2 queda atribuida y d
cumple; si el `route=failed` es de otra longitud de pregunta, d no cumple.

**Fallo de los scripts encontrado antes de E2 [V]:** PowerShell 5.1 quita las comillas dobles internas al pasar un
argumento a `gcloud`; `timestamp>="..."` llega sin comillas y Cloud Logging no lo puede analizar ("Unparseable filter",
el `:` de la hora). Habría roto E2a y E2c. En 3b los filtros van sin comillas internas y sin condición de hora (basta
la revisión encendida, que no existe antes del encendido). El `gcloud` falso de las pruebas imita ahora esa pérdida.

**Intento 2 (paquete 3b):** B5 = este DCT (commit antes de desplegar); condición previa: `00368-wbs` sirve el 100 %
con el interruptor apagado y la misma imagen; encender de nuevo solo con `--update-env-vars`. Evidencia en
`f53_despliegue_21122026\intento2` (la de referencia del paquete 2 y M0 se leen de la carpeta de arriba). Criterios:
los de 11.8 con el d ajustado de esta sección. Misma regla de parada.

### 11.10 Paquete 3b (intento 2): resultado y cierre de 5.3 con una desviación documentada (23/12)
**B5** `ae483cd` (DCT 11.9) y encendido en `retail-recommender-00369-rd9` (23/12 00:30:28Z), misma imagen.
- **E1 CUMPLE [V]:** e1a (solo cambia `POLICY_DRAFTS_ENABLED`, 69 + 10, 100 % del tráfico), e1b (3
  `policy_drafts_loop_started`, 0 eventos `policy_ficha_*`), e1c (8 lecturas 6/6, 0 errores), e1d (404), e1e
  (42 + 42, 12/12 párrafos idénticos, notas iguales, 0 atribuidas al enrutador, 42/42 con `t_inicio`).
- **Cambio en Shopify [Y 23/12]:** Chile añadido en en, fr y es (es al final, por R-66), en la vista HTML.
- **E2a CUMPLE [V]:** 3 `policy_ficha_proposed` de `policy_shipping` (es 01:07:18Z, en 01:07:27Z, fr 01:07:33Z),
  cada una `changes=2 anchor=pagina_anterior`; la última a los 321 s del inicio del vigilante; 0 de devoluciones,
  0 rechazos, errores o saltos.
- **E2b [Y, comprobado a mano]:** las 3 páginas muestran solo la línea de Chile añadida y solo `zones[chile]`
  (fr `zones[chili]`) `.name` y `.detail` con origen «modelo»; aprobadas; al reabrir, "ya no está pendiente". La
  cabecera dice "Propuesta de ficha: Envíos (<idioma>), versión 2" (nombre corto de la página): la lista de
  comprobación decía por error el título de la página.
- **Solo llegaron 2 emails (es, en) → R-67.** El de fr se perdió: las 3 propuestas cayeron en el mismo minuto y
  una alerta basada en logs crea como máximo 2 incidentes nuevos por minuto cuando extrae etiquetas [Google,
  "Troubleshoot log-based alerting policies"]. T3 pasó por casualidad: sus entradas (17:57:54, 17:57:59, 17:58:04)
  cayeron en dos minutos distintos. El enlace de fr se sacó de los logs. Lección: una prueba de límites de
  frecuencia debe fijar a propósito el peor caso (todos los eventos al principio del mismo minuto).
- **E2c [V]:** c1 CUMPLE (filas aprobada/extractor 3, aprobada/manual 3, sustituida/manual 3; devoluciones
  idénticas a M0; envíos versión 2, origen extractor, huella = la de su página; cada `diff` exactamente
  `zones[chile|chili].name` y `.detail`), c2 CUMPLE (3 aprobadas, 0 rechazadas, 0 errores de revisión, lecturas
  6/6 tras la última aprobación), c3 CUMPLE (enlace usado → 403). **c4 y c5 NO CUMPLE → E2c NO CUMPLE.**
  - **c5, error de criterio (mío):** los 6 "párrafos distintos" son N2 (fr) y K2 (es), que tratan el destino
    (`shipping_destination`): su única diferencia es la zona nueva (`…, América Latina (consultar
    disponibilidad) y Chile (todo el territorio).` / `… et Chili (tout le territoire).`). Es justo la prueba de
    que el chat usa la ficha aprobada. 11.8 decía, sin comprobarlo, que ninguna sonda trataba el destino.
  - **c4, error de criterio (mío):** las 3 preguntas de Chile iban por el camino "página", que no da párrafo de
    política (la respuesta es el texto de la página). Las 9 respuestas contienen la línea de Chile (es, en,
    fr × 3), pero eso prueba la sincronización; la ficha la prueba c5.
  - Lección: antes de fijar un criterio de "nada cambia", listar qué salidas deben cambiar con el cambio probado.
- **Decisión [Y 23/12]:** cerrar E2c con esta desviación documentada, sin volver a medir, y mantener el
  interruptor encendido (la regla de parada solo prevé vuelta atrás si E1 falla o si una propuesta es incorrecta;
  ninguna de las dos ocurrió). Con un email perdido el sistema falla cerrado: hasta aprobar, el chat no da datos
  de esa página.

**Estado al cerrar 5.3:** producción `retail-recommender-00369-rd9`, imagen `sha256:037e2aa6…`, interruptor
encendido; fichas: envíos es/en/fr versión 2 (extractor, con Chile), devoluciones es/en/fr versión 1 (manual).
Commits B1-B6 en local hasta el push (lo hace Yasmani).

**Pendientes que salen de 5.3:**
- **R-66 + R-67 [Y 23/12: juntos, en su propio laboratorio y paquete, antes de 5.4]:** que la sincronización vea
  una traducción editada sola, y que no se pierda ningún email cuando hay varias propuestas en el mismo minuto.
- N4 ronda 1 de las sondas "encendido" tardó 164 s (mediana 2552 ms); en esa ventana arrancaron 3 instancias.
  Para la sesión de R-39.
- Banco de la migración de modelos: medir la frecuencia de `intent_llm_router route=failed` (11.9).

## 12. R-66 + R-67: traducciones que no se sincronizan y emails perdidos (23/12)
Decisiones [Y 23/12]: R-66 opción A con el arreglo del cursor; R-67 opción A; C para 5.4 (el auditor avisará de
propuestas pendientes sin decidir); prueba real: quitar la línea de Chile y volver a ponerla.

### 12.1 L0: consulta real de solo lectura con la API 2025-01 (CUMPLE) [V]
`r66_0_consulta.ps1` (23/12 13:56): 15 páginas por REST; idiomas publicados en y fr; `translatableResourcesByIds`
con `translations(locale) { key updatedAt }` responde para las 15 páginas en cada idioma (28 y 27 traducciones con
fecha). L0c: "cómo devolver un producto", página 2026-01-18, traducción fr 2026-06-14 (editarla no movió la fecha de
la página). Dato nuevo: al guardar la página base, Shopify marca sus traducciones `outdated` y les pone la misma
fecha (envíos: página y en/fr a las 01:00:17Z del 23/12), así que un cambio de la base también mueve la fecha de
las traducciones. `pages` existe en 2025-01 (informativo; no se usa).

### 12.2 Diseño
**R-66 (`shopify_kb_client.py`, `shopify_kb_sync.py`):**
- `ShopifyKBClient.get_translation_updates(page_ids)`: por cada idioma publicado (los de `_get_shop_locales`), una
  consulta `translatableResourcesByIds` (lotes de 100 ids `gid://shopify/Page/<id>`) con `translations(locale)
  { key updatedAt }`; devuelve `{id de página: fecha de la traducción más reciente}`. Los errores llegan a quien
  llama (no se tragan).
- El ciclo incremental pasa a un método propio (`_incremental_cycle`, para poder probarlo): páginas cuya fecha REST
  es posterior al cursor + páginas cuya traducción más reciente es posterior al cursor (sin repetir). Log nuevo
  `kb_sync_translation_changes_detected page_ids=` y, si la consulta falla, `kb_sync_translation_check_failed`
  (el ciclo sigue con las de la base).
- **Cursor:** solo avanza si (a) la lectura REST devolvió páginas, (b) la consulta de traducciones respondió y
  (c) todas las páginas cambiadas se sincronizaron sin error. Si no, `kb_sync_cursor_held reason=` y el siguiente
  ciclo vuelve a mirar desde el mismo punto (volver a sincronizar una página igual no cambia nada: misma huella).
  Arregla también un defecto previo: `get_pages()` devuelve `[]` si falla, y el cursor avanzaba igual.
**R-67 (`policy_drafts.py`):**
- La propuesta se guarda como hoy; el aviso (`policy_ficha_proposed … link=`) se escribe DESPUÉS de soltar la
  conexión y el bloqueo de la página, con `_announce(pool, …)`: bajo un bloqueo consultivo global de transacción
  (`pg_advisory_xact_lock`, unos milisegundos) mira la hora del último aviso (`draft_meta.notified_at`, reloj de
  PostgreSQL `clock_timestamp()`, el mismo para todas las instancias); si pasaron 31 s o más, escribe la hora y el
  aviso; si no, suelta el bloqueo, espera lo que falta y vuelve a intentarlo. Ninguna conexión queda ocupada
  durante la espera (el chat usa el mismo grupo de conexiones). Con 31 s entre avisos, en ningún minuto puede haber
  más de 2 (límite de Google: 2 incidentes nuevos por minuto). Tras 20 intentos se avisa igualmente (mejor un aviso
  que ninguno).
- El aviso gana el campo `notice_wait_s=` (antes de `link=`); los extractores de la alerta (`page`, `lang`,
  `changes`, `link`) siguen funcionando. Variable `POLICY_DRAFTS_NOTICE_GAP_S` (31 por defecto; 0 en pruebas).

### 12.3 Criterios del laboratorio (fijados ANTES de medir)
- **LA1** Pruebas del código tocado: las 108 de la línea de base (sincronización por página, webhooks, logs del
  cliente, 5.3) siguen pasando, más las nuevas; pyflakes: 0 avisos NUEVOS en los ficheros cambiados (corregido antes de medir: el cliente y la
  sincronización ya tenían 6 y 12 avisos previos, imports sin usar; no se tocan en este cambio).
- **LA2 R-66** (pruebas nuevas con dobles): cambio solo de traducción → se sincroniza esa página y el cursor avanza;
  cambio de base y de traducción en la misma página → una sola sincronización; sin cambios → nada y el cursor
  avanza; falla la consulta de traducciones → se sincronizan las de la base, el cursor NO avanza y el ciclo
  siguiente recoge la traducción; falla una página → el cursor NO avanza y el ciclo siguiente la reintenta;
  `get_pages()` vacío → el cursor NO avanza; `get_translation_updates`: dos idiomas, lotes de más de 100 ids, la
  fecha más reciente entre claves e idiomas, y un error de GraphQL llega a quien llama.
- **LA3 R-67** (PostgreSQL 16 del laboratorio): 3 propuestas en un `reconcile_all` → 3 avisos, cada uno una vez,
  separados al menos la distancia configurada; dos "instancias" anunciando a la vez → también separados; con 0 no
  hay espera; los 4 extractores de la alerta sacan los valores correctos de la línea nueva.
- **Regla de parada:** si un criterio no cumple tras corregir errores de programación evidentes, se para y se
  revisa el diseño; los criterios no se cambian.

### 12.4 Resultado del laboratorio (23/12): CUMPLE [V]
Repo de laboratorio = HEAD `baee065` (huellas de los 3 ficheros iguales a las de producción) + el cambio.
- **LA1 CUMPLE:** 127 pruebas pasan (las 108 de la línea de base + 13 de R-66 + 6 de R-67); pyflakes: 0 avisos
  nuevos en `shopify_kb_sync.py` y `shopify_kb_client.py` (los mismos 12 y 6 de antes) y 0 en `policy_drafts.py` y
  en las pruebas. La batería completa no se puede ejecutar en el laboratorio (un módulo termina el proceso sin los
  modelos entrenados): se ejecuta en la máquina de Yasmani en el paquete, como en el paquete 1 de 5.3.
- **LA2 CUMPLE** (13 pruebas, `tests/unit/test_r66_kb_sync_translations.py`): traducción sola → se sincroniza y el
  cursor avanza; base + traducción → una sola vez; zonas horarias (REST `-05:00` frente al cursor en UTC); sin
  cambios; consulta de traducciones fallida → base sincronizada, cursor retenido y el ciclo siguiente recoge la
  traducción; página con `status=error` o con excepción → cursor retenido y reintento; `skipped` no retiene;
  `get_pages()` vacío → cursor retenido; `get_translation_updates` (2 idiomas, lotes de 100, la más reciente como
  fecha, sin llamadas si no hay páginas, errores de GraphQL a quien llama); y el bucle `_run` real (completa y
  después ciclos incrementales que preguntan por las traducciones).
- **LA3 CUMPLE** (6 pruebas, `tests/unit/test_r67_notice_spacing.py`, PostgreSQL 16): 3 propuestas de Chile en un
  ciclo → 3 avisos, uno por propuesta, separados al menos la distancia (reloj de PostgreSQL y hora del log); 3
  "instancias" anunciando a la vez → separadas; distancia 0 → sin espera; con un grupo de UNA conexión, la conexión
  está libre mientras el aviso espera; base de datos caída → el aviso sale igualmente; los 4 extractores de la
  alerta leen bien la línea nueva y el enlace sigue al final.
- **Las pruebas detectan regresiones** (mutaciones): "el cursor siempre avanza" → 4 fallos; "no mirar las
  traducciones" → 2; "avisar sin mirar la distancia" → 3; "esperar con la conexión ocupada" → 1.
- Corrección hecha durante el laboratorio: `sync_single_page` devuelve `skipped` para páginas sin metadatos de la
  base de conocimiento (p. ej. "contact"); contarlo como error habría retenido el cursor para siempre. Solo cuentan
  `status=error` y las excepciones (`partial` como antes).

### 12.5 R-68: una página que vuelve a un texto que ya tuvo (23/12) [V]
**Defecto (laboratorio, código de 5.3):** fr: poner Chili → aprobar → quitarlo → aprobar → volver a ponerlo →
`reconcile_page` = `ya_tratada`; la ficha aprobada (sin Chili) ya no coincide con la página (con Chili) y el chat deja
de dar los datos de esa página hasta que el texto cambie a algo nunca visto. Causa: `Q_ALREADY` y el índice
`uq_policy_fichas_extractor_version` (0004) admitían una sola extracción por versión de página en toda la historia.
El paso C de la prueba (volver a poner Chile) habría fallado así en producción. Decisión [Y 23/12]: incluirlo en
este paquete.
**Arreglo:** `Q_APPROVED` devuelve `approved_since = COALESCE(approved_at, created_at)` de la ficha aprobada;
`Q_ALREADY` solo cuenta extracciones con `created_at > approved_since` (una propuesta pendiente, una `fallida` o una
`rechazada` hechas DESPUÉS de la aprobación actual siguen bloqueando; las de antes no). **Alembic 0005:** se borra
`uq_policy_fichas_extractor_version` y se crea `uq_policy_fichas_extractor_pending` (UNIQUE (store, page, lang,
source_content_sha256) WHERE origin='extractor' AND status='propuesta'). Que dos instancias no llamen a la vez al
modelo lo sigue garantizando el bloqueo por página. `downgrade` vuelve a 0004 solo si no hay dos extracciones de la
misma versión; si las hay, se para con un error claro (no borra historia).
**Laboratorio: CUMPLE.** Con el arreglo, poner → quitar → volver a poner da propuesta las 3 veces y la ficha
aprobada coincide con la página. 5 pruebas nuevas (`test_r68_page_reverts.py`): poner-quitar-poner; una versión
rechazada no se vuelve a proponer con la misma ficha aprobada; tras otra aprobación sí; un borrador `fallida` no se
reintenta; el índice admite historia y una sola propuesta pendiente por versión. Mutación "sin el filtro por fecha"
→ 2 fallos. Migración en PostgreSQL 16: 0004 → 0005 correcta; bajada con duplicados → se para con el error; sin
duplicados → vuelve al índice de 0004; subida repetible. **Compatibilidad:** el código de 5.3 (`00369-rd9`) pasa sus
25 pruebas con la base en 0005, así que volver atrás = solo la imagen anterior (0005 puede quedarse).
**Total del laboratorio:** 132 pruebas pasan con PostgreSQL; sin base de datos, 29 pasan y 20 se saltan.

### 12.6 Paquete de producción R-66 + R-67 + R-68: criterios (fijados ANTES de ejecutar, 23/12)
- **T** (`r6x_1`): rama `feature/visual_search`, HEAD `baee065`; los 8 ficheros de código y pruebas y el DCT con el
  sha256 del laboratorio; la lista de pruebas de 5.3 (26 ficheros) + las 7 de este cambio (sincronización por
  página, webhooks, logs del cliente, `tests/integration/webhooks`, R-66, R-67, R-68) en verde: **se esperan 1440
  passed, 20 skipped, 1 deselected** (1342 + 98; 11 + 9). Commits: D1 (R-66: cliente, sincronización, pruebas), D2
  (R-67 + R-68: `policy_drafts.py`, 0005, pruebas), C (DCT); `git add` con rutas explícitas.
- **M2** (`r6x_2`, escribe en la base de datos): antes: `alembic_version` 0004, índice
  `uq_policy_fichas_extractor_version`, filas = aprobada/extractor 3, aprobada/manual 3, sustituida/manual 3 y 0
  propuestas. Después: 0005; índices = los de antes con `uq_policy_fichas_extractor_pending` en lugar de
  `uq_policy_fichas_extractor_version`; las mismas filas; las 6 fichas aprobadas idénticas (versión, huella, sha256
  de la ficha).
- **S** (`r6x_3`): imagen nueva probada dentro de sí misma antes de publicarla (SMOKE: importa los módulos; las
  funciones nuevas existen; `notice_gap_s()` = 31 por defecto; `Q_ALREADY` con el filtro de fecha; un ciclo
  incremental con dobles, con el stack de la imagen, sincroniza una traducción sola); despliegue por digest con el
  mismo `env-vars.yaml` (sin variables nuevas) desde `00369-rd9`.
- **V** (`r6x_4`, con el servicio despierto, a partir de 14 min del despliegue; corregido antes de medir: el primer
  ciclo tras arrancar es el completo y los incrementales llegan a los 5 y 10 min de que arranca la instancia): revisión nueva con el 100 %, imagen
  nueva, variables y secretos iguales a `00369-rd9`; logs de la revisión nueva: al menos 2
  `shopify_translation_updates_fetched` con `pages_requested=15`, al menos 2 `kb_sync_cycle_completed`
  incrementales con `cursor_advanced=true`, 0 `kb_sync_translation_check_failed`, 0 `kb_sync_cursor_held`, al menos
  un `policy_drafts_loop_started`, 0 `policy_ficha_*`, fichas 6/6 y 0 errores; sondas "despues" (14 × 3) frente a
  "final" del paquete 3b (mismo estado, con Chile): a-d (d ajustado) y `t_inicio` en las 42.
- **Prueba real (paquete aparte, tras V):**
  - **A (R-66):** quitar Chili SOLO en fr (Translate & Adapt). En 12 min desde que arranca el vigilante: un
    `kb_sync_translation_changes_detected` con la página de envíos, exactamente 1 `policy_ficha_proposed` (fr,
    `changes=2`), 0 de en/es/devoluciones, 0 rechazos/errores/saltos, 1 email. Revisión: solo desaparece la línea
    de Chili y `zones[chili]` pasa a vacío. Aprobar.
  - **B (R-67 con 2):** quitar Chile en en (Translate & Adapt) y después en es. Exactamente 2 propuestas (es, en),
    separadas al menos 31 s (`notice_wait_s` > 0 en la segunda), 2 emails. Aprobar.
  - **C (R-67 peor caso + R-68):** volver a poner Chile en en, fr y es (es al final). Exactamente 3 propuestas,
    cada una separada al menos 31 s de la anterior, 3 emails; ninguna `ya_tratada` (R-68). Aprobar.
  - **c4′** (tras A, B y C, a partir de 330 s de la última aprobación): 3 preguntas de Chile por el camino de
    productos (es, en, fr × 3 rondas): en cada respuesta que trata el destino (`shipping_destination`), Chile
    (fr: Chili) aparece exactamente donde debe: tras A, en es y en sí y en fr no; tras B, en ninguno; tras C, en los
    tres; al menos 1 respuesta con el destino por idioma; 0 `sin_ficha` o `pagina_cambiada`.
  - **c5′:** tras B, las 14 × 3 sondas idénticas a "encendido" del paquete 3b (estado sin Chile); tras C, idénticas
    a "final" del paquete 3b (estado con Chile): a-d (d ajustado).
  - Base de datos al final: por página e idioma, una sola aprobada, que coincide con su página; 0 propuestas
    pendientes; 0 `fallida`.
- **Regla de parada y vuelta atrás:** cualquier NO CUMPLE para el paquete. T o M2 mal → nada desplegado. V mal o
  la prueba real mal → imagen anterior (`00369-rd9`, compatible con 0005). Push solo tras la prueba real, y lo hace
  Yasmani.

### 12.7 Resultado del paquete pkg1 (23/12): T, M2, S y V CUMPLEN [V]
- T: 1440 passed, 20 skipped, 1 deselected; commits `3eb8f58` (D1, R-66), `ccec939` (D2, R-67 + R-68), `6754c75`
  (C, DCT). M2: 0005 con `uq_policy_fichas_extractor_pending`, mismas 9 filas, 6 fichas aprobadas idénticas. S: SMOKE
  OK; imagen `sha256:f15ba2c87011574e09b58f7608683532be2514155367b3c32a02f461a56f1dd5`, revisión
  `retail-recommender-00370-wr4` con el 100 %.
- V: (va) imagen nueva, 69 + 10 variables iguales a `00369-rd9`, /health 200; (vb) 2 consultas de traducciones con
  `pages_requested=15`, 2 ciclos incrementales con `cursor_advanced=true`, 0 fallos/retenciones, 0 `policy_ficha_*`,
  3 lecturas de fichas 6/6; (vc) 42 + 42 sin errores, 12 párrafos comparables idénticos, notas iguales, 0 `route=failed`.
- Observaciones [V]: (1) `hora_despliegue_r6x.txt` guarda el INICIO de `gcloud run services update` (14:56:30); la
  revisión sirvió a las 14:58:48, así que la espera real fue de unos 11,7 min con la revisión viva; el criterio vb se
  cumplió con los eventos reales, que es lo que mide. El mensaje final de `r6x_3` aún dice "11 min" (texto viejo,
  cosmético). (2) Variabilidad del clasificador de temas: N2 (fr) dio `shipping_cost` en r1-r2 y
  `shipping_destination` en r3; K6 r2 salió sin párrafo de devoluciones. Afecta a c4′ ("al menos 1 por idioma"):
  por eso se añade la calibración c4′-0 (12.8).

### 12.8 Prueba real A/B/C (paquete E): detalle de criterios (fijado ANTES de ejecutar, 23/12)
Completa lo escrito en 12.6 sin cambiar su sentido. Revisión `retail-recommender-00370-wr4`; página de envíos
`158885970229`, devoluciones `158838489397`. Líneas exactas hoy (lectura del Admin API, 23/12) [V]:
es `<li>Chile (todo el territorio)</li>`, en `<li> Chile (entire territory)</li>`, fr
`<li>Chili (tout le territoire)</li>` (después de "América Latina" / "Latin America" / "Amérique latine").
- **Servicio despierto** toda la prueba (`r6e_despierto.ps1`, otra ventana). El vigilante de cada paso espera a ver un
  `kb_sync_cycle_completed` incremental reciente (como mucho 6 min de antigüedad; si no, espera hasta 11 min a que
  llegue) y solo entonces dice "AHORA: edita". Ventana: A 12 min desde "AHORA" (como 12.6); B y C 15 min (dos y
  tres ediciones). Solo cuentan los eventos posteriores a "AHORA".
- **c4′-0 (calibración, antes de A):** las 3 preguntas de Chile × 3 en el estado actual (con Chile en los 3 idiomas):
  mismo criterio que c4′ tras C. Si un idioma no da ninguna respuesta con `shipping_destination`, se PARA antes de
  tocar Shopify y se cambia la pregunta (sin medir nada más).
- **A:** al menos un `kb_sync_translation_changes_detected` con `158885970229` en `page_ids`; exactamente 1
  `policy_ficha_proposed` (policy_shipping, fr, `changes=2`); 0 de otra página o idioma; 0
  `policy_ficha_draft_rejected/_error/_skipped`.
- **B:** exactamente 2 propuestas (policy_shipping es y en, `changes=2`), separadas al menos 31 s; la segunda con
  `notice_wait_s` > 0, salvo que lleguen separadas 240 s o más (cada una en su ciclo de sincronización): entonces B no
  ejercita la espera (se anota) y C debe tener al menos una `notice_wait_s` > 0. Las ediciones en y es se guardan
  seguidas (menos de 30 s entre una y otra) para que entren en el mismo ciclo; las 3 propuestas reales del 3b llegaron
  a 9 y 6 s una de otra dentro del mismo ciclo [V].
- **C:** exactamente 3 propuestas (es, en, fr; `changes=2`), cada una al menos 31 s después de la anterior; 0
  `_skipped` (incluye `ya_tratada`, R-68); al menos una `notice_wait_s` > 0 entre B y C.
- **Comprobación de cada paso** (`r6e_2`, desde 330 s después de la última aprobación del paso): aprobaciones = las
  propuestas del paso (1/2/3), 0 rechazadas, 0 `policy_ficha_review_error`; base de datos:
  - filas: tras A aprobada/extractor 3, sustituida/extractor 1, aprobada/manual 3, sustituida/manual 3; tras B
    sustituida/extractor 3; tras C sustituida/extractor 6; nada más (0 propuesta, 0 fallida, 0 rechazada);
  - las 3 de devoluciones idénticas a M2; envíos: versión +1 solo en los idiomas del paso (A fr 3; B es 3, en 3; C
    es 4, en 4, fr 4), origen extractor, huella = la de su página; diff de la aprobada nueva = exactamente las 2
    entradas de la zona (A y B: nombre y detalle → null; C: null → nombre y detalle, como en 11.8);
  - R-68 ejercitado (informativo): tras C, la huella aprobada de cada idioma es IGUAL a la de la versión 2 (M2), es
    decir, el texto volvió a ser exactamente el mismo. Si no, R-68 queda probado solo en el laboratorio.
  - logs: tras la última aprobación al menos una lectura de fichas, todas `rows=6 valid=6`; 0 errores de fichas.
- **c4′** (cada paso): 9 registros sin errores; en cada respuesta con `shipping_destination` el nombre (Chile / fr
  Chili) aparece si y solo si ese idioma lo tiene en ese paso (A: es, en sí, fr no; B: ninguno; C: los tres); al menos
  1 con el destino por idioma; 0 `sin_ficha` o `pagina_cambiada`.
- **c5′:** tras B, sondas 14 × 3 frente a `sondas_f53p_encendido.jsonl` (3b, sin Chile); tras C, frente a
  `sondas_f53p_final.jsonl` (3b, con Chile): a-d (d ajustado) y `t_inicio` en las 42.
- **Regla de parada:** cualquier NO CUMPLE para la prueba: no se aprueba ni se edita nada más y se pasa la salida a
  Claude; si el fallo es del código, `r6x_vuelta_atras.ps1`. Push solo tras C CUMPLE (Yasmani).

### 12.9 Prueba real A/B/C (24/12): CUMPLE. Cierre de R-66, R-67 y R-68 [V]
Revisión `retail-recommender-00370-wr4`; criterios de 12.6 + 12.8 sin cambios después de medir; push de `1e04a0c`
hecho por Yasmani.
- **c4′-0 (calibración):** 9/9 respuestas con `shipping_destination`, Chile/Chili en los 3 idiomas.
- **A (R-66):** la instancia se había dormido (último ciclo incremental 10,7 h antes); el vigilante esperó 3 min al
  primer ciclo incremental y entonces dio "AHORA" (02:07:16). `kb_sync_translation_changes_detected` con
  `158885970229` a las 02:12:04; 1 propuesta (fr, `changes=2`) a las 02:17:02; aprobada 02:21:12. Base de datos: fr
  versión 3, diff = solo `zones[chili]` (nombre y detalle → null). Chat: fr sin Chili; es y en con Chile. Una
  traducción editada sola ya llega a la ficha.
- **B (R-67 con 2):** es 02:57:19 (`notice_wait_s=0`) y en 02:57:50 (`notice_wait_s=24`): 31,3 s de separación en el
  mismo ciclo; las 2 aprobadas; es y en versión 3 con diff solo de la zona; chat sin Chile en los 3 idiomas; c5′
  frente a "encendido" del 3b: 12 párrafos comparables, 12 idénticos. [Y] La versión en se editó dos veces en menos de
  5 s (para quitar una línea vacía): salió una sola propuesta, porque la sincronización toma una foto por ciclo.
- **C (R-67 peor caso + R-68):** es 03:18:04 (0), en 03:18:35 (24), fr 03:19:06 (21): 31,3 s y 31,3 s; 0 `_skipped`
  (sin `ya_tratada`); las 3 aprobadas; versión 4 en los 3 idiomas; la huella aprobada es IGUAL a la de la versión 2
  en es, en y fr: el texto volvió a ser exactamente el mismo, y sin el arreglo de R-68 las tres habrían sido
  `ya_tratada`. c5′ frente a "final" del 3b: 15 párrafos comparables, 15 idénticos. Llegaron los 3 emails (Yasmani
  aprobó las 3 desde sus enlaces): el email perdido del 3b (11.10) no se repite.
- **Estado final** (base de datos): envíos es/en/fr versión 4 (extractor, con Chile), devoluciones versión 1 (manual)
  idénticas a M2; 15 filas (aprobada/extractor 3, sustituida/extractor 6, aprobada/manual 3, sustituida/manual 3);
  0 propuestas pendientes; fichas leídas 6/6 tras cada aprobación.
- **Observaciones [V]:**
  1. Latencia edición → email de hasta ~10 min: la sincronización va cada 5 min y el reconciliador tiene su PROPIO
     temporizador de 300 s (`policy_drafts._loop`), no se lanza al terminar una sincronización (A: detectado
     02:12:04, propuesto 02:17:02). Backlog **R-69**: lanzar el reconciliador cuando una sincronización termina con
     páginas cambiadas (como mucho ~5 min).
  2. El orden de las propuestas lo marca el reconciliador (es, en, fr), no el orden de edición.
  3. La consola de PowerShell 5.1 muestra los párrafos con caracteres rotos (`├¡` en vez de `í`): Python escribe
     UTF-8 y la consola lo lee con la página OEM 850. Los ficheros `.jsonl` y `.json` están bien. Backlog: poner
     `[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)` al principio de los scripts.
- **Siguiente:** 5.4 (auditor diario, con el aviso de propuestas pendientes sin decidir, opción C de 12.2), 5.5, y la
  migración de modelos antes del 14/01/2027 (empezar como tarde hacia el 03/01).
