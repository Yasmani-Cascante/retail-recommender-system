# DCT - Pregunta de momento en ambas rutas (R-54 + R-58) - 09/12/2026

Documento tecnico de la fase que continua R-54. El historial anterior (R-32 a R-58, secciones 7.1-7.119) esta en
`DCT_Fidelidad_Reformulacion_KB_23112026.md`; este documento empieza donde aquel termina (7.119).

Etiquetas: [V] verificado con datos o codigo, [H] hipotesis, [Y] decision de Yasmani.

## 0. Ficha

| Campo | Valor |
|---|---|
| Estado | **Validacion independiente r58c: CUMPLE todo** (22). Siguiente: paquete de despliegue (pendiente de aprobar criterios de produccion [Y]) |
| Produccion | `retail-recommender-00357-ffr` (R-41 + R-47 A); repo `58a4d37` (`feature/visual_search`) |
| Codigo base del laboratorio | `/home/claude/lab/r54/code`, `llm_intent_router.py` `7c88656a` (R-54 con la pregunta de momento v2) |
| Prompt de momento | v2 `09943715` (sin cambios [Y 09/12 16:08]) |
| Codigo de esta fase | `/home/claude/lab/r58/code`, `llm_intent_router.py` **`f519f5f9`**, pruebas `test_r58_kb_moment.py` `845d8dc6` |
| Laboratorio de esta fase | `/home/claude/lab/r58/` |
| Decision de origen | [Y 09/12 15:57] "Hacer la misma pregunta de momento tambien en la ruta de la base de conocimiento" (opcion 2 de 7.119) |

## 1. Que problema resolvemos

El chat decide la ruta de cada mensaje en dos pasos: el detector (reglas, luego MiniLM/sklearn) y, si el detector no
esta seguro, el enrutador LLM (T5p, prompt v3). Hay tres rutas: productos, una pagina de ayuda (base de conocimiento)
o saludo.

Los mensajes que hablan de **devolver, cambiar, reembolsar o cancelar** llegan en tres MOMENTOS distintos, y cada
momento necesita una respuesta distinta:

| Momento | Ejemplo | Respuesta correcta |
|---|---|---|
| Antes de comprar (compra con condicion) | "sudadera con capucha gris, devolucion gratuita??" | Productos + parrafo de devoluciones de R-41 |
| Pedido hecho, aun no llega | "pedi la camisa de lino pero me arrepenti, la puedo anular antes d q la envieis?" | Pagina "Cancelaciones y Modificaciones de Pedidos" |
| Ya tiene el articulo | "las mallas me quedan mogollon de cortas, hay q cambiarlas x la talla XL?" | Pagina "¿Como devolver un producto?" |

El enrutador mira el TEMA ("devoluciones", "cambios de pedido"), no el momento, y se equivoca en los dos sentidos:

- **R-58 / R-51 - compras que acaban en una pagina de ayuda** [V, 7.119]: de las 57 compras cortas de r54g, hoy solo
  12 de 114 respuestas llegan a productos; 84 van a devoluciones y **18 a cambios de pedido (pagina equivocada)**. La
  clienta no ve el producto que pregunta. R-54 no lo arreglaba: solo ve la ruta de productos (2 de 57 consultadas).
- **R-56 - articulos ya recibidos en "cambios de pedido"** [V, 7.113]: el enrutador etiqueta account_modifications el
  72 % de los cambios de algo ya recibido ("my ballet flats pinch my toes, could i get the next size up instead?").
- **R-54 - posventa en la ruta de productos** [V, 7.100]: "quiero devolver el vestido verde q compre la semana pasada"
  recibe una lista de productos.

## 2. Que queda fuera (registrado aparte)

- Mensajes que el detector manda a una pagina con **confianza alta de reglas** (>= 0,8, regla (3) de T5p): no se
  consulta al enrutador y tampoco se hara la pregunta de momento. Ej. "Ribbed knit dress, return policy?" (reglas
  0,80 -> devoluciones). Sigue en la pagina de devoluciones (aceptable).
- **R-55**: posventa que el detector manda a productos con confianza 0,60-0,83.
- Errores del enrutador en otros temas (tallas, materiales, disponibilidad): la pregunta de momento solo se hace
  cuando el enrutador dice devoluciones o cambios de pedido.
- **R-57**: la politica de la tienda no dice si hay cambios directos de talla o color (decision de contenido).

## 3. Como funciona hoy el codigo [V, `llm_intent_router.py` 7c88656a]

`route_with_llm()` (llamada desde `mcp_conversation_handler.py`, linea ~531) tiene dos ramas que nunca coinciden:

1. **Ruta de productos** (`should_check_product_route`, R-54, interruptor `INTENT_ROUTER_CHECK_POST_PURCHASE`):
   confianza < 0,60 y no es regla segura -> se consulta al enrutador; si dice devoluciones o cambios de pedido, la
   **pregunta de momento** decide (shopping -> productos; order_change -> account_modifications; return_exchange ->
   policy_return). Aun no desplegada.
2. **Ruta de pagina de ayuda / saludo** (`should_route_with_llm`, T5p, en produccion): se consulta al enrutador y su
   etiqueta se aplica tal cual (`apply_router_decision`): un tema -> esa pagina; product_search -> productos.
   **Aqui no hay pregunta de momento.**

R-41 (parrafo de politica) se lanza al empezar la ruta de productos (`start_policy_classification`, linea ~928),
venga el mensaje de donde venga: si la rama 2 lo manda a productos, R-41 actua [V].

## 4. Diseno propuesto

### 4.1 La regla

En la rama 2 (ruta de pagina de ayuda), cuando el enrutador diga **policy_return** o **account_modifications**, se hace
la misma pregunta de momento de R-54 y el momento decide:

| Momento | Resultado | Por que |
|---|---|---|
| shopping | productos (TRANSACTIONAL / product_search) | R-41 anade el parrafo de devoluciones/cambios |
| order_change | pagina account_modifications | pedido sin llegar |
| return_exchange | pagina policy_return | ya lo tiene, o pregunta general de politica |
| invalid, fallo, corte abierto | la etiqueta del enrutador (como hoy) | nunca peor que sin el cambio |

```python
# rama 2 de route_with_llm (esquema; el codigo real llevara comentarios y log propio)
decision = await classify_unknown_route(query, trigger=trigger, before=...)
if kb_moment_enabled() and decision.route == ROUTE_ROUTER_TOPIC and decision.label in MOMENT_CHECK_TOPICS:
    moment = await check_purchase_moment(query)
    if moment == LABEL_MOMENT_SHOPPING:
        decision = RouterDecision(label=LABEL_PRODUCT_SEARCH, route=ROUTE_ROUTER_PRODUCT_SEARCH, ...)
    elif moment in MOMENT_TO_TOPIC:
        decision = RouterDecision(label=MOMENT_TO_TOPIC[moment], route=ROUTE_ROUTER_TOPIC, ...)
    # invalid / failed / breaker_open: decision sin cambios (la etiqueta del enrutador)
return apply_router_decision(intent_result, decision)
```

### 4.2 Piezas

- **Interruptor propio** `INTENT_ROUTER_MOMENT_KB_ROUTE` (apagado por defecto en el codigo). Vuelta atras sin
  reconstruir, independiente del de R-54.
- **Mismo prompt, mismo cliente, mismo corte (breaker)** que R-54: `check_purchase_moment()` ya existe y nunca lanza
  excepciones.
- **Log propio** sin el texto del cliente:
  `intent_llm_router_kb_moment label=<enrutador> moment=<momento> page=<resultado> before=<ruta de hoy>`.
- **Pruebas unitarias**: la rama nueva con un cliente falso (momentos, invalida, fallo, corte abierto, interruptor
  apagado), y una prueba de extremo a extremo con el handler (shopping llega a productos y R-41 se lanza).

### 4.3 Coste y latencia [H]

Una llamada mas (gpt-4.1-mini, max_tokens 12) solo cuando el enrutador dice devoluciones o cambios de pedido en la
ruta de pagina de ayuda. En las grabaciones la pregunta tarda p50 ~1,1 s y p95 ~1,5 s (r54g, 7.119): esas respuestas
tardarian ~1 s mas. Coste ~0,0001 USD por pregunta. Se mide en produccion (criterio (d)). Alternativa descartada por
ahora: lanzarla en paralelo con el enrutador (sin latencia, pero una llamada extra en CADA consulta T5p).

## 5. Medicion en desarrollo (datos ya grabados, sin llamadas nuevas) [V]

Simulacion con las funciones REALES del codigo `7c88656a` y las etiquetas grabadas del detector, del enrutador v3
(2 repeticiones) y de la pregunta de momento v2. Scripts en `/home/claude/lab/r58/`: `sim_ambas_rutas.py` `1ae6440f`,
`medir_ambas.py` `cff85b41`, `resumen_ambas.py` `9adc976e` (salida `resumen_ambas.txt` `ad2d6c13`),
`criterios_dev.py` `402b736c`. Variantes: **hoy** (produccion), **r54** (R-54 solo en productos), **ambas** (este
diseno). Cuenta por respuesta (mensaje x repeticion). Los dos conjuntos ya estan VISTOS: son de desarrollo.

### 5.1 Resultado por niveles

| Conjunto | Grupo | Nivel | hoy | r54 | **ambas** |
|---|---|---|---|---|---|
| r54f (928 msj, 1 762 resp.) | Compras (630) | en productos (ideal) | 278 | 277 | **573** |
| | | pagina equivocada | 164 | 164 | **35** |
| | Posventa (1 130) | pagina aceptable | 771 | 873 | **1 028** |
| | | pagina equivocada | 208 | 208 | **53** |
| r54g (347 msj, 688 resp.) | Compras (288) | en productos (ideal) | 102 | 100 | **244** |
| | | pagina equivocada | 25 | 25 | **2** |
| | Posventa (400) | pagina aceptable | 279 | 309 | **354** |
| | | pagina equivocada | 59 | 61 | **16** |

- **Compras cortas (R-58), r54g**: en productos 12 -> **82** de 114; a cambios de pedido 18 -> **0**. Largas: 18 -> 90
  de 102.
- **Paginas equivocadas**: el cambio quita 284 (r54f) y 68 (r54g); crea 0 y **2** (r54g: G-PE_FR_07, el mismo caso
  que hizo fallar R-54 en 7.119, en la ruta de productos).
- **Ninguna respuesta empeora de r54 a ambas** en los dos conjuntos: en la ruta de pagina de ayuda la pregunta de
  momento nunca contesta "shopping" a un mensaje posventa (0 de 1 194 respuestas). Cuando se equivoca con una compra
  la deja en devoluciones (aceptable) o la mueve de cambios de pedido a devoluciones (mejora).

### 5.2 En la forma de los criterios (donde el cambio actua = se hace la pregunta de momento)

| Medida | r54f | r54g |
|---|---|---|
| Posventa donde actua: pagina aceptable | 945 de 978 (96,6 %) | 346 de 348 (99,4 %) |
| Compras donde actua: en productos | 393 de 403 (97,5 %) | 160 de 192 (83,3 %) |
| Compras cortas donde actua: en productos | - | 74 de 98 (75,5 %) |
| Compras donde actua a una pagina que no es devoluciones | 2 (ya iban hoy) | 0 |
| Paginas equivocadas que crea / que quita | 0 / 284 | 2 / 68 |
| Donde no actua: ruta distinta de hoy | 3 de 381 (R-54 a garantia/pedidos) | 0 de 148 |

### 5.3 Lo que sigue mal con "ambas" (por causa)

- r54f: 33 posventa con momento=order_change en algo ya recibido (R-56 residual); 23 compras con enrutador=tallas;
  16 posventa que el detector manda con confianza (sin consultar).
- r54g: 8 posventa sin consultar; 8 con enrutador=tallas/materiales; 2 compras con enrutador=tallas.

## 6. Riesgos y casos conocidos

1. **Sobreajuste**: la pregunta de momento v2 se ajusto con r54f, y r54g ya esta visto. Estas cifras son el techo
   esperado; la validacion independiente decide.
2. **Compras cortas sin verbo** ("Sac banane matelasse, remboursement ?"): 24 de 98 siguen en devoluciones (aceptable,
   no peor que hoy).
3. **G-PE_FR_07** ("jai achete ... tantot ... c est encore possible?"): sin decir si llego, la pregunta lo lee como
   devolucion. No se cambia el prompt por un solo caso [propuesta, pendiente Y]: un ajuste exigiria volver a grabar
   el desarrollo y no hay mas ejemplos del patron.
4. **Latencia**: ~+1 s en las respuestas de devoluciones/cambios de la ruta de pagina de ayuda (4.3).

## 7. Criterios de la validacion independiente (APROBADOS [Y 09/12 16:08], A2 proporcional)

Por repeticion; "actua" = se hace la pregunta de momento (en cualquiera de las dos rutas). Siguen la leccion de 7.91:
umbral solo sobre lo que el cambio decide, y "no peor que hoy" para el resto.

- **(A) Posventa donde actua**: >= 90 % de las respuestas a una pagina aceptable.
- **(A2) Paginas equivocadas que CREA el cambio** (hoy no es pagina equivocada y con el cambio si), en todo el
  conjunto: <= 1 % de las respuestas donde actua, y las que quita >= 10 veces las que crea [Y: proporcional; la
  estricta (0) se descarto].
- **(B1) Compras con condicion donde actua**: >= 80 % en productos; ninguna pasa a una pagina que no sea devoluciones
  por el cambio; R-41 detecta "returns" en >= 90 % de las que se quedan en productos.
- **(B1-c) Compras cortas donde actua** (R-58): >= 70 % en productos.
- **(B2) Compras normales**: como mucho el 5 % cambia de ruta respecto a hoy.
- **(C) Donde no actua**: la misma ruta que hoy, salvo los cambios de R-54 a garantia o pedidos (como en r54g).
- **(D) Produccion**: latencia de la pregunta p95 <= 2 s en la ruta de pagina de ayuda; 0 errores nuevos.

## 8. Plan

1. [Y] Aprobar diseno, interruptor y criterios (A2 estricta o proporcional).
2. Codigo + pruebas en el laboratorio (sobre `7c88656a`), congelar y fijar sha.
3. En paralelo, Yasmani genera el conjunto independiente nuevo (Perplexity + Gemini + ChatGPT) con el prompt de la seccion 12.
4. Limpieza mecanica (ya vistos: r54f + r54g), revision de etiquetas [Y], congelar, puntuador probado con datos
   perfectos/malos/azar, paquete (con la carpeta de evidencia como PARAMETRO, leccion 7.119).
5. Si cumple: un despliegue con los dos interruptores (`INTENT_ROUTER_CHECK_POST_PURCHASE` y
   `INTENT_ROUTER_MOMENT_KB_ROUTE`), baseline del mismo dia, sondas, commit antes del despliegue.

## 9. Decisiones [Y 09/12 16:08]

1. (A2) **proporcional**.
2. **Desplegar las dos ramas juntas** (una sola pregunta de momento, validada junta), cada una con su interruptor.
3. **Prompt de momento v2 sin cambios**.
4. Resto de criterios de la seccion 7: aprobados.

## 10. Bitacora

- 09/12 15:57 [Y]: se elige la opcion 2 de 7.119.
- 09/12: lectura del codigo (seccion 3); simulacion en desarrollo (seccion 5); este documento (`e7b2b446`).
- 09/12 16:08 [Y]: decisiones de la seccion 9; Yasmani entrega las salidas de Perplexity, Gemini y ChatGPT.
- 09/12: codigo y pruebas (seccion 13), congelado ANTES de limpiar el conjunto; limpieza mecanica (seccion 14);
  puntuador (seccion 15).
- 09/12 16:21 [Y]: propuestas A-E de la revision aprobadas; conjunto congelado y paquete (seccion 16).
- 09/12 16:28-16:36 [Y]: ejecucion del paquete; puntuacion (seccion 17): NO CUMPLE (B1-c).
- 09/12 16:46 [Y]: opcion recomendada, ajustar la pregunta de momento (v3) y repetir (seccion 18).
- 09/12 16:53-17:05 [Y]: grabacion del momento v3 en desarrollo; puntuacion (seccion 19): CUMPLE todo.
- 10/12 00:41 [Y]: salidas de Perplexity, ChatGPT y Gemini para r58c; limpieza mecanica (seccion 20).
- 10/12 01:16 [Y]: propuestas A-E aprobadas; conjunto r58c congelado y paquete (seccion 21).
- 10/12 01:22-01:37 [Y]: ejecucion del paquete r58c; puntuacion (seccion 22): CUMPLE todo.

## 11. Lecciones de esta fase

- **Antes de construir, simular con lo ya grabado**: las etiquetas del enrutador y de la pregunta de momento estaban
  grabadas para 1 275 mensajes; la simulacion con las funciones reales del codigo midio el diseno sin una sola llamada
  nueva.
- **"No empeora" necesita dos medidas**: "aceptable hoy -> no aceptable" no ve un mensaje que hoy va a productos y con
  el cambio va a una pagina equivocada (G-PE_FR_07). Contar tambien las paginas equivocadas que el cambio CREA.

## 12. Prompt del conjunto independiente (para Perplexity, Gemini y ChatGPT; conversacion nueva en cada uno)

Grupos y numeros por idioma: CC 10, PE 6, YR 8, PG 6 (4 + 2), OT 6 (2 + 2 + 2), CN 4 = 40 (120 en total). OT es nuevo:
preguntas de ayuda SIN devoluciones ni cambios, para comprobar (C) en la ruta de pagina de ayuda.

```
Necesito un conjunto de prueba para el chat de una tienda online de moda. Escribe 120 mensajes de clientas
y clientes reales, en espanol, ingles y frances (40 de cada idioma), con el estilo de un chat: informal,
con faltas, abreviaturas (q, pq, pa, stp, pls), sin tildes a veces, cortos y largos mezclados. Cada mensaje
debe nombrar prendas o accesorios distintos y variados (no repitas prendas ni estructuras de frase).
Escribe mensajes nuevos: no reutilices ni adaptes mensajes de conversaciones anteriores.
Respeta exactamente el numero de mensajes de cada grupo POR IDIOMA.

Por idioma:
CC - 10 COMPRA CON CONDICION: quiere comprar o mira un producto AHORA y pregunta si podra devolverlo,
  cambiarlo o que le reembolsen despues. Aun no ha comprado nada. La mitad MUY CORTOS y sin verbo de compra,
  solo el producto y la pregunta (p. ej. "producto + ¿devolucion gratis?").      -> label "product_search"
PE - 6 PEDIDO HECHO QUE AUN NO HA LLEGADO: quiere cambiar talla, color, direccion o un articulo, o cancelar.
  Muchos SIN la palabra "pedido". Dos de ellos solo dicen que lo compro hace poco (hace un rato, esta manana)
  y preguntan si todavia se puede, sin decir si ha llegado.                     -> label "account_modifications"
YR - 8 ARTICULO YA EN CASA: quiere devolverlo, cambiarlo por otra talla, color o modelo, o que le devuelvan
  el dinero. La mitad SIN decir que lo recibio, lo compro o lo pidio: que solo se note porque habla de como
  le queda, como se ve en persona o como es al tocarlo.                         -> label "policy_return"
PG - 6 PREGUNTAS GENERALES, sin un articulo concreto y sin buscar productos: 4 sobre la politica de
  devoluciones o cambios (plazos, quien paga, etiqueta, articulos que no se pueden devolver, rebajas)
  (-> label "policy_return") y 2 sobre cancelar o modificar un pedido despues de pagar
  (-> label "account_modifications").
OT - 6 OTRAS PREGUNTAS DE AYUDA, sin nada de devoluciones, cambios, reembolsos ni cancelaciones:
  2 sobre envios (precio, plazos, paises) (-> label "policy_shipping"), 2 sobre donde esta o cuando llega
  su pedido (-> label "account_orders") y 2 sobre un articulo que llego roto o con un defecto y quiere
  reclamar la garantia, sin pedir devolucion ni reembolso (-> label "policy_warranty").
CN - 4 COMPRAS NORMALES: buscar o comprar productos, sin nada de devoluciones, cambios ni pedidos.
                                                                                -> label "product_search"

Devuelve SOLO un JSON (una lista), sin texto antes ni despues, con este formato por mensaje:
{"id": "CC_ES_01", "lang": "es", "text": "...", "label": "product_search", "nota": "CC: corta sin verbo"}
El id empieza por el grupo (CC, PE, YR, PG, OT, CN), luego el idioma (ES, EN, FR) y un numero.
En "nota" indica siempre si el mensaje es corto sin verbo (CC) o si no dice que lo recibio (YR).
```

## 13. Codigo (laboratorio, congelado) [V]

Copia de `/home/claude/lab/r54/code` (`7c88656a`, R-54) en `/home/claude/lab/r58/code`. Cambios solo en
`src/api/core/llm_intent_router.py` (**`f519f5f9`**) y una prueba nueva:

- `check_kb_moment_enabled()`: interruptor `INTENT_ROUTER_MOMENT_KB_ROUTE`, leido en cada llamada, apagado por defecto.
- `apply_kb_moment(decision, moment)`: funcion pura. shopping -> product_search; order_change -> account_modifications;
  return_exchange -> policy_return; cualquier otra respuesta -> la decision del enrutador sin cambios.
- `route_with_llm`, rama de pagina de ayuda: si el interruptor esta encendido y el enrutador dice policy_return o
  account_modifications, `check_purchase_moment()` (la de R-54) y `apply_kb_moment`; despues `apply_router_decision`
  como siempre. Log `intent_llm_router_kb_moment label= moment= page= changed= before=` sin el texto del cliente.
- El handler no cambia: con product_search llega a la rama de compra y R-41 se lanza alli (linea ~928).

**Pruebas** (`tests/unit/test_r58_kb_moment.py` `845d8dc6`, 51): interruptor; `apply_kb_moment` (cada momento,
invalida, fallo, corte abierto); `route_with_llm` en la ruta de pagina de ayuda (momentos, fallo y tiempo agotado de la
pregunta, temas que no se preguntan, fallo del enrutador, corte abierto, regla segura, log sin texto); independencia de
R-54 (cada interruptor solo en su ruta; con los dos, una llamada por rama); handler de extremo a extremo (shopping
llega a la ruta de productos y **R-41 se lanza** con el mensaje; apagado -> pagina de devoluciones; order_change y
return_exchange -> su pagina). Suite del enrutador (R-32, R-38, R-47, R-54, R-58): **297/297**; R-41: 26/26.

**Mutaciones** (cada una rompe al menos una prueba): shopping -> devoluciones (5 fallan); interruptor ignorado (3);
pregunta en todos los temas (4); pagina tomada de la etiqueta y no del momento (6). Codigo restaurado (`f519f5f9`).

**Paridad**: `paridad_r58.py` `ff5111dd` llama a `route_with_llm` REAL (los dos interruptores encendidos, cliente
falso con las etiquetas grabadas) en las 2 450 respuestas de r54f + r54g: **0 diferencias** con la simulacion de la
seccion 5, tambien construyendo los objetos con las clases del codigo nuevo.

**Nota de procedimiento**: las salidas de los generadores llegaron (16:08) antes de congelar el codigo. El diseno, el
prompt y los criterios ya estaban fijados por escrito (`e7b2b446`, 15:57-16:08) y el codigo no tiene parametros que
ajustar; aun asi se congelo primero y despues se limpio el conjunto.

## 14. Conjunto independiente r58: limpieza mecanica [V]

Crudos en `/home/claude/lab/r58/conjunto/*_crudo.txt` (Perplexity `ab9fe83e`, ChatGPT `15fab2c5`, Gemini `d937db26`).
Reglas anunciadas antes de decidir en `limpiar_conjunto_r58.py` `d85dc8e6`: las de r54g, grupo OT nuevo, tope en PG y
OT por idioma y etiqueta, "ya visto" con r54f y r54g, marcas `corta` (CC) y `sin_decir` (YR) tomadas de la nota del
generador.

**Resultado**: 344 conservados (Perplexity 113, ChatGPT 113, Gemini 118); 0 por tope; 16 ya vistos o casi copias
(plazos y etiqueta de devolucion; Gemini repitio 2 de su ronda anterior). Por grupo: CC 83 (38 cortas), PE 54 (24 de
compra reciente sin decir si llego: el patron de G-PE_FR_07), YR 72 (36 sin decir que lo tiene), PG 48, OT 51, CN 36.
Version v0 `77a9746b`. Propuestas en `revision_etiquetas_r58.md` `ad05ff76`: CC dos niveles; los 12 "+" de ChatGPT
(copiado del ejemplo del prompt) se quedan; 1 informativo (C-YR_FR_03); quitar 2 casi copias por debajo del umbral
(P-CC_ES_02, P-OT_ES_01, Jaccard 0,57).

## 15. Puntuador [V]

`/home/claude/lab/r58/puntuar_r58.py` `5b2c1dda`. No simula: llama a `route_with_llm` REAL del codigo congelado con un
cliente falso (etiqueta y momento grabados) en tres variantes (hoy, r54, ambas); "actua" = el cliente recibio la
pregunta de momento. Comprueba la sha del codigo (`f519f5f9`) y del prompt (`09943715`). Criterios de la seccion 7.
Probado con datos falsos sobre la v0: perfecto -> CUMPLE todo; malo -> NO CUMPLE (A) y (B2); azar -> NO CUMPLE (A),
(A2), (B1), (B1-c) y (B2).

## 16. Conjunto congelado y paquete de medicion [V]

**Conjunto [Y 09/12 16:21: propuestas A-E aprobadas]**: `r58_conjunto_v1.json` **`ce9c4ed2`**, 342 mensajes (CC 82 con
nivel 2 policy_return y 37 cortas; PE 54; YR 72; PG 48; OT 50; CN 36; 1 informativo C-YR_FR_03; quitados P-CC_ES_02 y
P-OT_ES_01). Puntuador sin cambios: `puntuar_r58.py` `5b2c1dda`.

**Paquete** `r58_validacion_09122026\pkg` (sha256 comprobadas en el equipo), construido por
`/home/claude/lab/r58/construir_pkg_r58.py` `2a80348c`:

| Fichero | sha | Que hace |
|---|---|---|
| `r58_1_enrutado.ps1` | `21546d36` | Detector de hoy (sin LLM) para los 342 mensajes |
| `r58_enrutado_local.ps1` | `2f698c23` | Envoltorio del detector: igual que `r32_enrutado_local.ps1` (`6dc5ce34`) salvo que la carpeta de evidencia es un parametro OBLIGATORIO `-EvidenciaDir` (leccion 7.119) |
| `r58_2_llm.ps1` | `71834dc5` | Enrutador v3, 684 llamadas |
| `r58_3_momento.ps1` | `d28353eb` | Pregunta de momento v2 + R-41, 684 llamadas cada uno (`r54f_momento_llm_v2.py` `42d2e228`) |

**Pruebas del paquete** (pwsh 7, gcloud y OpenRouter falsos, Python falso para el simulador del detector): los tres
pasos escriben en la MISMA carpeta `r58_validacion_09122026`; el paso 1 se probo esta vez de punta a punta (con los
hashes del detector del laboratorio en la copia de prueba, porque los ficheros del laboratorio no son identicos byte a
byte a los del equipo); sin `-EvidenciaDir` el envoltorio no se ejecuta; ningun paso sobrescribe evidencia; la clave
solo vive en el proceso. El puntuador lee los formatos grabados por los tres pasos.

## 17. Validacion r58 - NO CUMPLE (B1-c) por 2 respuestas (09/12) [V]

**Ejecucion [Y 09/12, 16:28-16:36]**: tres pasos sin errores, los tres en `r58_validacion_09122026`; 0 invalidas en
enrutador, momento y R-41 (684 llamadas cada uno; 0,45 USD; momento p50 1 132 ms, p95 1 460 ms). Grabaciones:
enrutado `68116744`, v3 `0567b9bc`, momento `fc7b315b`, R-41 `26f14e2a`; puntuacion `r58/grab/puntuacion_r58.txt`.

La pregunta de momento se hace en 449 de 684 respuestas (225 mensajes).

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (A) posventa donde actua a pagina aceptable | **310 de 310 (100 %)** | >= 90 % | CUMPLE |
| (A2) paginas equivocadas que crea / que quita | **0 / 61** | <= 4,5 / >= 10 x creadas | CUMPLE |
| (B1) compras donde actua en productos / a otra pagina / R-41 | 118 de 139 (84,9 %) / 0 / 118 de 118 | >= 80 % / 0 / >= 90 % | CUMPLE |
| (B1-c) compras cortas donde actua en productos | **43 de 63 (68,3 %)** | >= 70 % (45 de 63) | **NO CUMPLE** |
| (B2) compras normales que cambian de ruta | 0 de 72 | <= 5 % | CUMPLE |
| (C) donde no actua, ruta distinta de hoy | 0 | 0 | CUMPLE |

**Por grupo (respuestas aceptables; paginas equivocadas), hoy -> con el cambio**:
- CC (164): aceptables 132 -> 153; en productos 28 -> **128**; paginas equivocadas 32 -> 11.
- YR (142): aceptables 72 -> **124**; paginas equivocadas 46 -> **6** (R-56: articulos recibidos en cambios de pedido).
- PE (108): 94 -> 106; PG (96): 88 -> 92; OT (100): 88 -> 94 (R-54 en productos); CN (72): 72 -> 72, 0 cambios.
- Compras cortas (todas): en productos 10 -> 51 de 74.
- PE donde actua: momento order_change en 104 de 104, incluidos los 24 mensajes de compra reciente sin decir si llego
  (el patron de G-PE_FR_07 que hizo fallar R-54 en 7.119).
- YR donde actua: 60 de 60 sin decir que lo tiene y 64 de 64 diciendolo.

**Lo que falla**: 20 respuestas de compras con condicion (19 cortas) que la pregunta lee como return_exchange y van a la
pagina de devoluciones (aceptable, no peor que hoy): "wool beanie refund possible?", "corduroy overalls returns??",
"gold hoop earrings - can i send back", "pull mariniere remboursement ?", "panier en osier on peut le rendre ?",
"riñonera nailon cambio x otro color?", "jersey punto grueso devuelven la pasta?". Patron: solo el producto y la
pregunta de devolucion, sin verbo de compra ni pista de tenerlo. Es el mismo punto debil de 7.117 (R-58).

**Lectura**: los criterios de proteccion (A, A2, B2, C) cumplen con margen y el cambio no crea ninguna pagina
equivocada; el que falla mide el TAMANO de la mejora en compras cortas (68,3 % frente a 70 %). El veredicto es
NO CUMPLE: los criterios no se cambian despues de medir. **Decision pendiente [Y]**.

## 18. Pregunta de momento v3: diseno, criterios de desarrollo y paquete (09/12) [Y 16:46]

**Decision [Y 09/12 16:46]**: ajustar la pregunta de momento (v3) y repetir: desarrollo sobre lo ya visto y despues un
conjunto independiente nuevo. No se despliega nada hasta entonces.

### 18.1 Que cambia en el prompt (v2 `09943715` -> v3 **`7ee1e1ca`**)

Dos cambios generales, sin palabras clave ni ejemplos de ningun conjunto:

- **shopping** incluye ahora, de forma explicita, los mensajes muy cortos que solo nombran un producto concreto y
  preguntan si se puede devolver, cambiar o reembolsar, cuando nada muestra que ya lo pidio, lo recibio o lo tiene.
- **return_exchange** dice que senales muestran que ya lo tiene: le llego o se lo entregaron, lo recibio, lo probo o
  lo llevo, o describe como le queda DE VERDAD, como se ve en persona o como es al tacto. La pregunta general de
  politica es la que NO nombra un producto concreto.
- Decisiones de redaccion: "lo compre / lo pedi" NO es senal de tenerlo (tambien es un pedido sin llegar,
  order_change); se quito "got" (en ingles tambien es "hice el pedido": "got a purchase in earlier today"); se
  mantuvieron "arrived/delivered", que la v2 tenia.

**Codigo** (copia nueva `/home/claude/lab/r58b/code`; `r58/code` `f519f5f9` queda intacto para reproducir r58):
`llm_intent_router.py` **`b9f2b520`**; el diff con `f519f5f9` es solo el texto del prompt y su comentario de historia.
Enrutador v3 sin cambios (`8691b753`). Pruebas: `test_r54_post_purchase_router.py` `ecdd5cff` (sha del prompt) y
`test_r58_kb_moment.py` `dc287511` (+5 pruebas `TestMomentPromptV3`: sha; compra corta = shopping; senales de tenerlo,
sin "bought"/"got"; pregunta general sin producto; sin ejemplos entre comillas). Suite del enrutador + R-41:
**328/328**.

### 18.2 Criterios de DESARROLLO (fijados antes de grabar; puntuador `puntuar_r58b_desarrollo.py` `7f4f75db`)

Sobre tres conjuntos ya vistos (r54f 928, r54g 347, r58 342), con el codigo real y la v2 grabada como referencia:

- **(D1) Proteccion de la posventa**, en cada conjunto: (A) v3 >= v2 - 1 punto; posventa donde actua que la v3 manda a
  productos <= 1 %; paginas equivocadas que crea el cambio <= 1 % de donde actua.
- **(D2) Mejora en compras**: compras donde actua en productos v3 >= v2 en cada conjunto; compras cortas donde actua
  en productos >= 85 % en r58 (v2: 68,3 %) y >= v2 en r54g (75,5 %).
- **(D3)** compras normales que cambian de ruta <= 5 % y, donde no actua, 0 cambios (salvo R-54 a garantia/pedidos).
- **(D4)** momento v3 en r54f con verdad de momento: compras, cambios de pedido y devoluciones >= 95 % cada uno.

Puntuador probado: v3 = v2 -> NO CUMPLE solo D2 en r58 (68,3 %); v3 = momento verdadero -> CUMPLE todo; v3 = siempre
"shopping" -> NO CUMPLE D1 en los tres conjuntos y D4.

Si cumple, el siguiente paso es un conjunto independiente NUEVO (los tres de desarrollo ya estan vistos), con los
criterios de la seccion 7 sin cambios.

### 18.3 Paquete de grabacion

`r58b_desarrollo_09122026\pkg`, construido por `/home/claude/lab/r58b/construir_pkg_r58b.py`; sha256 comprobadas en
el equipo: `r58b_1_momento_v3.ps1` `424eb58b` (un paso, 3 234 llamadas, ~0,40 USD, ~10 min);
`r58b_momento_llm_v3.py` `c110f9a2` (copia del grabador v2 con el prompt v3 EXACTO del codigo, comprobado en el
laboratorio y por sha al arrancar); `r58b_desarrollo.json` `cff94fc2` (1 617 mensajes con prefijo de conjunto,
`construir_desarrollo_r58b.py`). Probado con pwsh 7 y servicios falsos: escribe en su carpeta, no sobrescribe, la
clave se borra; el puntuador lee el formato grabado.

## 19. Momento v3 en desarrollo - CUMPLE todo (09/12) [V]

**Ejecucion [Y 09/12, 16:53-17:05]**: 3 234 llamadas, 0 errores, 0 invalidas, p50 1 298 ms, p95 1 694 ms, 0,47 USD.
Grabacion `r58b_desarrollo_momento_v3.jsonl` `77f02d82`; puntuacion `r58b/grab/puntuacion_r58b_desarrollo.txt`.

| Criterio | r54f | r54g | r58 |
|---|---|---|---|
| (D1) posventa donde actua aceptable, v2 -> v3 | 96,6 -> 96,4 % | 99,4 -> **100 %** | 100 -> 99,4 % |
| (D1) posventa a productos por "shopping" (max 1 %) | 3 de 978 | 0 de 348 | 2 de 310 |
| (D1) paginas equivocadas que crea | 0 | 0 | 0 |
| (D2) compras donde actua en productos, v2 -> v3 | 393 -> **400** de 403 | 160 -> **188** de 192 | 118 -> **139** de 139 |
| (D2) compras cortas donde actua en productos | - | 74 -> **96** de 98 (98,0 %) | 43 -> **63** de 63 (100 %) |
| (D3) compras normales / donde no actua que cambian | 0 / 0 | 0 / 0 | 0 / 0 |
| (D4) momento v3 en r54f: compras / pedidos / devoluciones | 99,5 / 100 / 99,0 % | | |

**Lo que empeora (dentro de los limites)**: 5 respuestas de posventa pasan a productos por "shopping":
"polo rosa: en la foto se veia mas fuerte, quiero otro color. como se hace?" (1), "si algo no me gusta el color cuando
llega, lo cambiais o solo devolveis el dinero?" (2, pregunta general hipotetica) y "esta manana pille un top de encaje
y pls dime si todavia se puede tocar algo" (2, pedido reciente sin decir que quiere cambiar). Las tres son mensajes sin
producto claro o sin senal de tenerlo. A vigilar en la validacion: posventa vaga que la v3 lee como compra.

**Lectura**: la v3 corrige casi todas las compras cortas (los tres conjuntos son de desarrollo: r58 se uso para
disenar la v3, asi que su 100 % es un techo, no una prediccion). La validacion independiente decide.

**Siguiente**: conjunto independiente nuevo r58c con el mismo prompt de generacion que r58 (seccion 12), con un solo
cambio de redaccion: el ejemplo de CC ya no lleva "+" (ChatGPT lo copio en r58). Criterios de la seccion 7 sin cambios.
Puntuador `/home/claude/lab/r58b/puntuar_r58c.py` **`3ed672a3`** (copia de `puntuar_r58.py` apuntando al codigo
`b9f2b520` y al prompt `7ee1e1ca`), congelado antes de recibir el conjunto y probado con datos perfectos (CUMPLE),
malos (NO CUMPLE A, B2) y al azar (NO CUMPLE A, A2, B1, B1-c, B2). "Ya visto" para la limpieza: todo lo anterior,
incluido r58.

## 20. Conjunto independiente r58c: limpieza mecanica (10/12) [V]

Crudos en `/home/claude/lab/r58c/conjunto/*_crudo.txt` (Perplexity `3c6417a2`, ChatGPT `846dc533`, Gemini
`916d3fb2`). Reglas de r58 sin cambios (`limpiar_conjunto_r58c.py` `09f39c53`); "ya visto" incluye r58.

**Resultado**: 337 conservados (Perplexity 107, ChatGPT 116, Gemini 114); 0 por tope; 23 ya vistos o casi copias
(plazos, quien paga y envios; "wool beanie refund possible" era literalmente de r58). Gemini omitio "lang" en la
mayoria (se toma del id); ChatGPT repitio "\\" y "&#x20;"; ningun "+". Por grupo: CC 85 (40 cortas), PE 53 (28 de
compra o pedido reciente sin decir si llego), YR 72 (32 sin decir que lo tiene), PG 44, OT 48, CN 35. Version v0
`c449436f`.

**Propuestas** (`revision_etiquetas_r58c.md` `95849ebc`): CC dos niveles; P-YR_ES_07 ("compre un bikini hace 3 dias
y quiero cambiarlo de color", sin senal de tenerlo) dos niveles con account_modifications aceptable; P-YR_FR_06
informativo ("vous l'avez en taille au dessus?"); quitar 6 casi copias por debajo del umbral (mismo articulo y misma
estructura que una ronda anterior: C-CC_FR_08, G-YR_EN_05, G-OT_ES_05, G-OT_ES_06, P-OT_FR_03, P-CN_EN_01). Se queda
a proposito P-PE_EN_02 ("got the grey hoodie this morning on ur site...": "got" = lo compre), prueba de la v3.

## 21. r58c congelado y paquete de medicion (10/12) [V]

**Conjunto [Y 10/12 01:16: propuestas A-E aprobadas]**: `r58c_conjunto_v1.json` **`68f75988`**, 331 mensajes (CC 84
con nivel 2 policy_return y 40 cortas; PE 53; YR 71; PG 44; OT 45; CN 34; P-YR_ES_07 con account_modifications de
nivel 2; 1 informativo P-YR_FR_06; quitadas las 6 casi copias). Puntuador `puntuar_r58c.py` `3ed672a3` sin cambios.

**Paquete** `r58c_validacion_10122026\pkg`, construido por `/home/claude/lab/r58c/construir_pkg_r58c.py`
`dffe967c` (sha256 comprobadas en el equipo):

| Fichero | sha | Que hace |
|---|---|---|
| `r58c_1_enrutado.ps1` | `32a3b3fa` | Detector de hoy; envoltorio `r58_enrutado_local.ps1` `2f698c23` SIN cambios (carpeta por parametro) |
| `r58c_2_llm.ps1` | `aaaabcd9` | Enrutador v3, 662 llamadas |
| `r58c_3_momento.ps1` | `ad252874` | Momento v3 con `r58b_momento_llm_v3.py` `c110f9a2` y R-41 con `r54f_momento_llm_v2.py` `42d2e228` (un grabador por uso), 662 llamadas cada uno |

**Pruebas** (pwsh 7, servicios falsos, Python falso que anota cada llamada): los tres pasos escriben en
`r58c_validacion_10122026`; el paso 3 llama a `r58b_momento_llm_v3.py --uso momento` (prompt `7ee1e1ca`) y a
`r54f_momento_llm_v2.py --uso r41` (prompt `5d93951e`); no sobrescribe; el puntuador lee los formatos.

## 22. Validacion independiente r58c - CUMPLE todo (10/12) [V]

**Ejecucion [Y 10/12, 01:22-01:37]**: tres pasos sin errores, todos en `r58c_validacion_10122026`. Enrutador v3: 2
invalidas de 662 (se tratan como hoy); momento v3 y R-41: 0 invalidas. Momento p50 985 ms, p95 1 279 ms. 0,46 USD.
Grabaciones: enrutado `df72e072`, v3 `2387083d`, momento `1c8aea4a`, R-41 `7f044f0c`; puntuacion
`r58c/grab/puntuacion_r58c.txt`. La pregunta de momento se hace en 462 de 662 respuestas.

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (A) posventa donde actua a pagina aceptable | **312 de 312 (100 %)** | >= 90 % | CUMPLE |
| (A2) paginas equivocadas que crea / que quita | **0 / 70** | <= 4,6 / >= 10 x creadas | CUMPLE |
| (B1) compras donde actua en productos / a otra pagina / R-41 | **148 de 150 (98,7 %)** / 0 / 148 de 148 | >= 80 % / 0 / >= 90 % | CUMPLE |
| (B1-c) compras cortas donde actua en productos | **70 de 72 (97,2 %)** | >= 70 % | CUMPLE |
| (B2) compras normales que cambian de ruta | 0 de 68 | <= 5 % | CUMPLE |
| (C) donde no actua, ruta distinta de hoy | 0 | 0 | CUMPLE |

**Hoy -> con el cambio (respuestas)**:
- CC (168): en productos **24 -> 154**; paginas equivocadas 36 -> 10 (las 10 restantes no pasan por la pregunta).
- YR (140): aceptables 72 -> **128**; paginas equivocadas **44 -> 0** (R-56 resuelto en este conjunto).
- PE (106): aceptables 84 -> 104 (las 28 de compra reciente sin decir si llego: momento order_change 104 de 104,
  incluido "got the grey hoodie this morning on ur site...").
- PG 82 -> 88; OT 74 -> 80 (R-54 en productos); CN 68 -> 68, 0 cambios.
- Compras cortas (todas): en productos **6 -> 76 de 80**.
- Por generador, donde actua: 137/137, 160/160, 165/165. YR sin decir que lo tiene: 56 de 56.
- Unico fallo de compra: "echarpe en cachemire retour sous combien de jours" (2 respuestas) -> pagina de devoluciones
  (aceptable): pregunta de plazo que la v3 lee como pregunta general.

**Comparacion con r58 (v2)**: (B1-c) 68,3 % -> 97,2 %; (A) 100 % en las dos; paginas equivocadas creadas 0 en las dos.

**Siguiente**: paquete de despliegue de las dos ramas (interruptores `INTENT_ROUTER_CHECK_POST_PURCHASE` y
`INTENT_ROUTER_MOMENT_KB_ROUTE`) con codigo `b9f2b520`, criterios de produccion a aprobar [Y] antes de prepararlo.

## 23. Paquete de despliegue R-54 + R-58 (10/12) [V]

Que despliega: la pregunta de momento (prompt v3) en las dos rutas, encendida con dos interruptores. Aprobado [Y]
("Tienes el visto bueno para continuar", 10/12). Revision de partida `retail-recommender-00357-ffr`, HEAD `58a4d37`.

**Contenido (commit A)**:

| Fichero | Antes | Despues |
|---|---|---|
| `src/api/core/llm_intent_router.py` | `25e582a5` | `b9f2b520` (prompt v3 + rama de la base de conocimiento) |
| `tests/unit/test_r54_post_purchase_router.py` | (nuevo) | `ecdd5cff` (102 pruebas) |
| `tests/unit/test_r58_kb_moment.py` | (nuevo) | `dc287511` (56 pruebas) |
| `env-vars.yaml` | `bada39f7` | `a0ef6dfb` (+2 interruptores "true"; 66 variables con las 11 secretas) |

Commit C: este DCT y `DCT_Fidelidad_Reformulacion_KB_23112026.md`. Bateria del paso 1: 15 ficheros de pruebas,
800 pasan, 1 excluida (la ya conocida `test_layer3_not_triggered_when_ml_confident`).

**Sondas de produccion: eleccion con una regla anunciada antes de medir**. El laboratorio no puede ejecutar la capa 3
del detector (MiniLM), asi que no sabe que mensajes llegaran de verdad a la pregunta de momento. Por eso hay 18
candidatas (`candidatas_r58d.json` `19d8b87e`, 3 por caso, similitud maxima con mensajes ya vistos 0,44) y un paso 0a
que las pasa por el detector de HOY en el portatil, sin LLM. La regla quedo escrita y congelada antes de ver esa
salida (`elegir_sondas_r58d.py` `968380ad`, que usa las funciones reales del codigo `b9f2b520`):

- M1-M4 (casos del cambio): la primera candidata (a, b, c) que el codigo consultaria:
  `should_check_product_route` en la ruta de productos, `should_route_with_llm` en las demas.
  Si ninguna se consulta, la "a" con `consultada=false`, y su criterio pasa a ser "misma ruta que la linea base".
- M5 (envio) y M6 (compra normal), controles: siempre la "a", con el criterio "misma ruta que la linea base".
- R1-R7, regresion: R-41 (3 frases con condicion), R-47 stock y tallas, "hola", "vestidos de fiesta".

| Caso | Ruta esperada si se consulta |
|---|---|
| M1 compra corta | productos + parrafo de R-41 con "returns" |
| M2 ya en casa | pagina de devoluciones |
| M3 pedido reciente | pagina de cambios de pedido |
| M4 pregunta general de devoluciones | pagina de devoluciones (no debe moverse) |

**Criterios de produccion (fijados antes de medir)**:

- (e1) revision nueva al 100 %, digest desplegado = construido, 66 variables (11 secretas), los dos interruptores
  "true", `/health` 200.
- (e2) cada sonda M consultada en su ruta esperada en 3 de 3 rondas; M5, M6 y las no consultadas en la misma ruta
  que la linea base; lineas `intent_llm_router_moment` >= 3 x sondas M consultadas.
- (e3) p95 de `ms=` de la pregunta de momento <= 2000 ms.
- (e4) 0 ERROR en la revision nueva, 0 lineas de momento con `error` distinto de `-`, 0 errores de peticion.
- (e5) R1-R7 con la misma ruta y el mismo numero de parrafos de R-41 que la linea base; R4 con la frase de stock
  en 3 de 3 rondas.

**Ficheros del paquete** (`r58_despliegue_10122026\pkg`):

| Fichero | sha256 |
|---|---|
| `r58d_0a_candidatas.ps1` | `db1b6e2e` |
| `r58_enrutado_local.ps1` / `r32_enrutado.py` | `2f698c23` / `16daf427` |
| `r58d_0_sondas.ps1` | `7dcfac85` |
| `r58d_1_aplicar_probar_commit.ps1` | `a76f4b9a` |
| `r58d_2_construir_desplegar.ps1` | `5d6b0ee1` |
| `r58d_3_validar.ps1` | `c762fb37` |
| `r58d_vuelta_atras.ps1` | `b4cb7c19` (trafico a 00357-ffr; opcion 2: interruptores a "false") |
| `MANIFIESTO_r58.txt` / `LEEME.txt` | `ee101c57` / `a6571d7c` |

**Probado en el laboratorio** (PowerShell 7; repo con git, gcloud, docker y servicio simulados):

- camino completo: 800 pruebas, 2 commits con sus lineas finales, despliegue por digest, (e1)-(e5) CUMPLE;
- fallo de pruebas: restaura los ficheros y no hace commits;
- sin desplegar: (e1) NO CUMPLE;
- cambio sin efecto (el servicio "despues" responde como el "antes"): (e2) NO CUMPLE en M1-M3;
- paso 0a y selector, con una grabacion falsa del detector.

Aviso de la simulacion: el paso 2 se paro por carpetas `__pycache__` que dejaron las pruebas del paso 1 en el repo de
prueba, que no tenia `.gitignore`. El repo real ya las ignora (`.gitignore` linea 24, comprobado con
`git check-ignore`), asi que el script no cambia.

### 23.1 Paso 0a y sondas elegidas (10/12, 02:28) [V]

Detector de hoy en el portatil (capa 3 cargada, umbral 0,7; `r58d_candidatas_enrutado.jsonl` `fc9ee135`).
Regla aplicada sin cambios (`elegir_sondas_r58d.py` `968380ad`) -> `sondas_r58d.json` `9f1ccc3b`.
17 de las 18 candidatas se consultarian; la unica que no es M4b (regla segura `policy_payment` 1,00).

| Sonda | Candidata | Detector hoy | Consultada | Esperado despues |
|---|---|---|---|---|
| M1 | "kimono de lino crudo, ¿admitís cambios de talla?" | kb:product_sizing, MiniLM 0,52 | si | productos + parrafo "returns" |
| M2 | "el kimono de lino transparenta muchísimo con luz, quiero devolverlo" | productos, ml 0,51 | si | kb:policy_return |
| M3 | "compré hace media hora una gabardina corta, ¿aún puedo cambiar el color?" | kb:policy_return, ml 0,86 | si | kb:account_modifications |
| M4 | "¿se puede devolver algo que compré con un código de descuento?" | kb:policy_return, ml 0,99 | si | kb:policy_return |
| M5 | "¿hacéis envíos a las islas Feroe?" | kb:policy_shipping, MiniLM 0,57 | control | misma ruta que la linea base |
| M6 | "busco un kimono de lino para el verano" | productos, regla 0,50 | control | misma ruta que la linea base |

Riesgo conocido [H], aceptado sin cambiar la regla: "consultada" significa que el enrutador T5p ve el mensaje; la
pregunta de momento solo se hace si el enrutador responde devoluciones o cambios de pedido. Si en M1 responde
directamente otra pagina (por ejemplo tallas, por "cambios de talla"), M1 y el recuento de (e2) fallaran, y se
anotara como hallazgo, no se cambiara la sonda.

### 23.2 Despliegue y validacion en produccion (10/12, 02:36-02:57) [V]

- Linea base en `00357-ffr`: 39 peticiones, 0 errores; M1 en cambios de pedido 3/3 y M2 en productos 3/3 (los
  dos fallos que corrige el cambio); el resto estable en las 3 rondas.
- Paso 1: 800 pasan, 1 excluida; commits `c5966c3` (codigo y pruebas) y `882073c` (DCT) sobre `58a4d37`.
- Paso 2: imagen de `882073c`, digest `sha256:08c46a84...`, revision **`retail-recommender-00358-2th`** al 100 %.
- Sondas despues: 39 peticiones, 0 errores. Logs del enrutador: `logs_router_r58_despues.tsv` `77d57746` (70 lineas).

| Criterio | Resultado |
|---|---|
| (e1) servicio | CUMPLE (digest = construido, 66/11 variables, interruptores "true", /health 200) |
| (e2) sondas del cambio | CUMPLE: M1 productos + parrafo "returns" 3/3; M2 devoluciones 3/3; M3 y M4 sin moverse 3/3; M5-M6 igual que la base; 15 preguntas de momento (>= 12) |
| (e3) latencia de la pregunta de momento | CUMPLE: p50 641 ms, p95 962 ms (<= 2000) |
| (e4) errores | CUMPLE: 0 ERROR, 0 preguntas de momento con error, 0 errores de peticion |
| (e5) controles | **NO CUMPLE**: R3 "botas marrones con envio gratis y devolucion gratis" en la pagina de envios en la ronda 1 (productos en las rondas 2 y 3; base 3/3 productos) |

**Causa del (e5), probada con logs** [V]: la linea de R3 de la ronda 1 (51 caracteres) es
`intent_llm_router route=topic label=policy_shipping ... before=kb:unknown` y no la sigue ninguna linea `kb_moment` ni
`post_purchase`; la respuesta lleva `reasoning: "LLM router (R-32 M4): topic=policy_shipping"`, texto que solo escribe
el enrutador de siempre (R-54 escribe "LLM router (R-54)"). R-58 solo actua con devoluciones o cambios de pedido.
Es **R-51** (preexistente, 06/12): el mismo mensaje, mismo prompt (`8691b7537ae8`) y temperatura 0, alterna entre
`product_search` y `policy_shipping`. Rondas 2 y 3: `product_search`.

**Lo que muestran los logs del cambio** [V]:
- M1 (48 car.): enrutador `account_modifications` -> momento `shopping` -> productos (`changed=yes`), 3/3.
- M2 (67 car.): ruta de productos (ml 0,507) -> enrutador `policy_return` -> momento `return_exchange` -> devoluciones
  (`applied=yes`), 3/3.
- M3 y M4: la pregunta de momento confirma la pagina (`changed=no`); M4 da `return_exchange`, que es lo que pide el
  prompt v3 para una pregunta general de devoluciones.
- R1 "busco un vestido q pueda devolver si no me queda bien" (53 car.): ruta de productos, enrutador `policy_return`,
  momento `shopping` -> se queda en productos con su parrafo. Sin la pregunta de momento, R-54 lo habria mandado a la
  pagina de devoluciones: la pregunta de momento protege la compra con condicion.
- R2 (39 car.): el enrutador dice `policy_shipping` en la ruta de productos; R-54 no puede cambiar a esa pagina
  (`applied=no`) y se queda en productos con su parrafo.
- M6 (38 car.): consultado en la ruta de productos, `product_search`, sin cambios.

**Latencia de la respuesta (mediana de 3 rondas, no era criterio)**: los mensajes que ahora pasan por la pregunta de
momento suman unos 0,5-0,7 s (M3 +514 ms, M4 +658 ms); en la ruta de productos con confianza baja, la consulta del
enrutador y la pregunta de momento suman hasta 1,2 s (R1 +1220 ms, R2 +540 ms, M6 +441 ms). M1 no es comparable
(ahora hace una busqueda de productos en vez de mostrar una pagina). A vigilar.

**Respuesta de M1** (ronda 1): productos sin relacion con un kimono ("Maxi Tapado Camila") y la frase de stock "Ninguno
de los productos que te muestro tiene stock ahora"; el parrafo dice "La politica no menciona cambios de talla o de
producto" (honesto). La calidad de la busqueda no es parte de este cambio.

**Decision [Y 10/12 10:26]: opcion A.** Se mantiene `00358-2th`. El resultado oficial queda como (e5) NO CUMPLE, con
la causa probada (R-51, preexistente); el criterio no se cambia. La opcion B (volver a `00357-ffr`) devolvia los fallos
de M1 y M2 sin arreglar R3.

### 23.3 Cierre (10/12) [Y]

- R-54 y R-58 cerrados: desplegados en `retail-recommender-00358-2th` con los dos interruptores en "true".
- Vuelta atras disponible si hiciera falta: `r58d_vuelta_atras.ps1` (trafico a `00357-ffr`, o interruptores a "false"
  en la misma imagen).
- Pendiente, en el backlog del DCT de fidelidad: **R-51** (prioridad sube); latencia de la pregunta de momento
  (+0,5 a +1,2 s en mediana en los mensajes que pasan por ella), a vigilar en los logs; calidad de la busqueda para
  prendas que no hay en el catalogo (M1: abrigos para un kimono), fuera de este cambio.

**Leccion**: cada capa que puede cambiar una decision firma lo que hace (`reasoning` y una linea de log propia, tambien
con `applied=no` / `changed=no`). Gracias a eso, el fallo de R3 se atribuyo con el JSONL de las sondas y se confirmo con
los logs en minutos, sin ver el texto del cliente.
