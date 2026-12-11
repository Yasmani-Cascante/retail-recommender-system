# DCT - Pregunta de compra para envios (R-51) - 10/12/2026

Continuacion de R-51 (`DCT_Fidelidad_Reformulacion_KB_23112026.md`, backlog y 7.121) despues del despliegue de R-54 +
R-58 (`DCT_Pregunta_Momento_Ambas_Rutas_09122026.md`, revision `retail-recommender-00358-2th`).
Etiquetas: [V] verificado, [H] hipotesis, [Y] decision de Yasmani.

## 0. Resumen

**Problema**: el enrutador LLM manda a la pagina de envios busquedas de producto con condicion de envio. "hi do u
sell silk scarves with free shipping?" recibe la pagina de envios entera y no ve ningun producto.

**Cambio propuesto**: cuando el enrutador dice envios en la ruta de paginas de ayuda, una pregunta corta y propia
decide si el mensaje es una compra. Solo "compra" cambia la ruta: va a productos, donde R-41 anade el dato de envio
(coste, plazo o destino). Cualquier otra respuesta deja la pagina de envios, como hoy. Interruptor propio
`INTENT_ROUTER_SHIPPING_SHOPPING`, apagado por defecto.

**Estado**: desarrollo CUMPLE todo (seccion 8); validacion independiente r51f **CUMPLE 7/7** (seccion 13).
**Desplegado** en `retail-recommender-00359-qtd` (11/12 02:31) y validado en produccion: (e1)-(e5) CUMPLE (seccion 15).

## 1. Medicion del problema, sin llamadas nuevas (10/12) [V]

**Con R-54 + R-58 desplegados, R-51 son dos problemas.** Grupo G3 del conjunto de R-47 (15 busquedas con condicion
de politica, 6 respuestas del enrutador por mensaje): 10 de 15 nunca llegan a productos.

| El enrutador dice | Mensajes | Situacion hoy |
|---|---|---|
| devoluciones | 4 de 15 | [H] cubierto por la pregunta de momento de R-58 (contesta "compra" -> productos) |
| envios | 6 de 15 | sin cubrir: la pregunta de momento no se hace con envios |

**Donde actuaria el cambio** (`medir_base_envios.py` `3018781f`). Cinco conjuntos con detector y enrutador grabados
(r47, r51 validacion, r54, r58, r58c), codigo de produccion `b9f2b520` con R-54 y R-58 encendidos. Respuestas que
acaban hoy en la pagina de envios:

| Camino | Ideal: compra | Ideal: envios | Ideal: pedidos | Ideal: devoluciones |
|---|---|---|---|---|
| el enrutador dice envios en la ruta de ayuda (aqui actua el cambio) | **29** | 124 | 5 | 0 |
| regla segura del detector (>= 0,8; no se consulta al enrutador) | 3 | 4 | 8 | 2 |

- 72 mensajes distintos pasan por el camino del enrutador. Las 124 respuestas de preguntas de envios de verdad son el
  control principal: deben quedarse en la pagina de envios.
- Las 3 compras que van por la regla segura (por ejemplo "busco un abrigo de invierno que tenga envio gratis a
  domicilio", regla `policy_shipping` 0,80) quedan fuera de este cambio.

## 2. Diseno (10/12)

**Direccion aprobada [Y 10/12 10:44]**: llevar el mecanismo de la pregunta de momento a envios; solo "compra" cambia
la ruta.

**Detalle tecnico (decision de diseno, reversible en el laboratorio)**: una pregunta PROPIA, no la de momento v3.
Motivo: la de momento habla de devoluciones y cambios, y manda las preguntas generales de politica a
`return_exchange`. Con ella, "¿haceis envios a las islas Feroe?" podria acabar en la pagina de devoluciones, que es
peor que hoy. Una pregunta propia tampoco cambia el prompt de momento ya validado en produccion (`7ee1e1ca`).

Respuestas de la pregunta nueva:

| Respuesta | Que significa | Ruta |
|---|---|---|
| shopping | busca o quiere comprar algo concreto y pregunta por el envio como condicion | productos (+ parrafo de R-41) |
| order | ya hizo un pedido y pregunta por el (donde esta, retraso, seguimiento, cambiar la entrega) | pagina de envios (como hoy) |
| policy | pregunta general de envios sin nombrar un producto | pagina de envios (como hoy) |
| no valida, fallo, corte abierto | - | pagina de envios (como hoy) |

- R-41 ya cubre los tres datos de envio: `shipping_cost`, `delivery_time`, `shipping_destination`
  (`combined_policy_answer.py`).
- "order" no se manda a la pagina de pedidos en este cambio: seria otro cambio con su propia medicion.
- Solo en la ruta de paginas de ayuda. En la ruta de productos, R-54 ya deja en productos los mensajes que el
  enrutador etiqueta como envios (`applied=no`; visto en produccion con "quiero unas zapatillas con envio gratis").

## 3. Codigo (laboratorio `r51e/code`) [V]

| Fichero | sha256 | Que cambia |
|---|---|---|
| `src/api/core/llm_intent_router.py` | `64f11021` | sobre `b9f2b520` (produccion): **solo anade** 118 lineas y no quita ninguna |
| `tests/unit/test_r51_kb_shipping.py` (nuevo) | `eb688a6b` | 50 pruebas |

Lo que anade el codigo:
- `SHIPPING_CHECK_PROMPT` (sha `fbba07ab`), `SHIPPING_CHECK_TOPICS = {policy_shipping}`, disjunto de los temas de la
  pregunta de momento: nunca se hacen las dos preguntas al mismo mensaje.
- `check_shipping_shopping_enabled()`: interruptor `INTENT_ROUTER_SHIPPING_SHOPPING`, apagado por defecto.
- `parse_shipping_label()`, `check_shipping_shopping()`: mismo cliente, limite de tiempo y corte que el enrutador;
  log `intent_llm_router_shipping_check result= ms= error= query_chars=`.
- `apply_kb_shipping()`: solo `shopping` cambia la decision.
- Rama en `route_with_llm` (ruta de ayuda), despues de la de R-58; log
  `intent_llm_router_kb_shipping label= answer= page= changed= before=`, sin el texto del cliente.

Pruebas: las 50 nuevas pasan; con la lista de despliegue (15 ficheros), 850 pasan y 1 excluida (la ya conocida
`test_layer3_not_triggered_when_ml_confident`). Pruebas de mutacion, 4 de 4 detectadas:
- la rama sin interruptor;
- "policy" mandado a productos;
- un tema mas en `SHIPPING_CHECK_TOPICS`;
- el parser de momento en lugar del de envios.

## 4. Criterios de desarrollo (aprobados [Y 10/12] al ejecutar la grabacion)

Puntuador congelado `puntuar_r51e_desarrollo.py` `ec8cc978`. Llama a `route_with_llm` real con un cliente falso que
devuelve las etiquetas grabadas, y compara "hoy" (R-47, R-54, R-58) con "cambio" (lo mismo + el interruptor nuevo).
"Actua" = el enrutador dice envios en la ruta de ayuda.

| Id | Criterio | Denominador |
|---|---|---|
| D1 | >= 80 % de las compras con condicion de envio donde actua pasan a productos | respuestas de compras donde actua (hoy 29) |
| D2 | paginas equivocadas que CREA el cambio <= 1 %, y las que quita >= 10 veces las que crea | respuestas donde actua (hoy 158) |
| D3 | R-41 detecta una condicion de envio en >= 90 % de las de D1 que pasan a productos | esas respuestas |
| D4 | la pregunta sola contesta "shopping" a mensajes que no son compras en <= 2 % | respuestas de no compras de todo el conjunto (512) |
| D5 | respuestas no validas o con error <= 1 % | llamadas de la pregunta (610) |
| C | donde no actua, la misma ruta que hoy en el 100 % | respuestas donde no actua |

- D4 protege de los cambios de etiqueta del enrutador: el mismo mensaje puede decir envios otro dia (R3 en produccion).
- La latencia (D6) se mide en produccion: cada mensaje que el enrutador mande a envios paga una llamada mas.

Puntuador probado con grabaciones sinteticas:
- respuestas perfectas: todo CUMPLE;
- "todo es compra": (D2) y (D4) NO CUMPLE;
- respuestas al azar: todo NO CUMPLE salvo (C).

## 5. Conjunto de desarrollo y paquete de grabacion (10/12) [V]

`r51e_desarrollo.json` `71e11d02` tiene 305 mensajes YA VISTOS de 8 conjuntos (r47, r51 validacion, r54, r54c, r54e,
r54g, r58, r58c): los 72 donde el enrutador dijo envios en la ruta de ayuda, y todos los que hablan de envio, entrega
o llegada (sin duplicados).

| Ideal | Mensajes |
|---|---|
| account_modifications | 88 |
| policy_return | 61 |
| policy_shipping | 59 |
| product_search | 49 |
| account_orders | 39 |
| policy_warranty | 9 |

`r51e_desarrollo_compras.json` `46e5ccf9`: las 49 compras, para grabar R-41.

| Fichero del paquete | sha256 |
|---|---|
| `r51e_1_grabar.ps1` | `942820be` (`-EvidenciaDir` obligatorio; no sobrescribe; la clave solo en una variable del proceso) |
| `r51e_envios_llm.py` | `6620e3f6` (usos `envios`, prompt comprobado por sha, y `r41`, prompt del repo `5d93951e`) |
| `LEEME.txt` | `0036278a` |

Grabacion: 2 repeticiones, unas 710 llamadas, ~0,10 USD. Probado con PowerShell 7 y OpenRouter falso:
- 610 + 98 lineas;
- los 503 se reintentan;
- la segunda ejecucion se para sin sobrescribir;
- la clave no queda en el entorno.

## 6. Fuera de alcance y riesgos

- Compras que el detector manda a envios con regla segura (3 respuestas en la medicion): no se consulta al enrutador.
- "order" se queda en la pagina de envios (como hoy). Mandarlo a pedidos seria otro cambio.
- Latencia [H]: unos 0,6 s mas en cada mensaje que el enrutador mande a envios en la ruta de ayuda, la mayoria
  preguntas de envios de verdad que no cambian de ruta.
- R-53 ("24h" no cuenta como fecha en R-41) sigue igual.

## 7. Bitacora

- 10/12 10:44 [Y] direccion aprobada. 10:50 codigo, pruebas y paquete de grabacion.
- 10/12 15:45 grabacion en el portatil: 610 + 98 llamadas, 0 errores, 0 no validas, 0,10 USD. 15:55 puntuacion.

## 8. Desarrollo - CUMPLE todo (10/12) [V]

Grabaciones: envios `03b38dad` (610 respuestas, p50 983 ms, p95 1974 ms), R-41 `ebeb23b8` (98). Puntuador
`ec8cc978`, codigo `64f11021`, conjunto `71e11d02`.

| Criterio | Resultado |
|---|---|
| D1 compras donde actua a productos | 29/29 = 100 % (>= 80 %) |
| D2 paginas equivocadas creadas | 0/158; quita 29 |
| D3 R-41 detecta condicion de envio | 29/29 = 100 % (>= 90 %) |
| D4 no compras que reciben "shopping" | 0/512 = 0 % (<= 2 %) |
| D5 no validas o con error | 0/610 |
| C donde no actua, misma ruta | 274/274 |

**Respuestas de la pregunta por pagina ideal** (todo el conjunto, 2 repeticiones):

| Ideal | shopping | order | policy |
|---|---|---|---|
| product_search (98) | 94 | 2 | 2 |
| policy_shipping (118) | 0 | 0 | 118 |
| account_orders (78) | 0 | 78 | 0 |
| account_modifications (176) | 0 | 172 | 4 |
| policy_return (122) | 0 | 81 | 41 |
| policy_warranty (18) | 0 | 18 | 0 |

- Las 4 compras sin "shopping" son mensajes mixtos (compra + algo ya recibido o devolucion): "My linen shorts arrived
  and the waist is loose. If I buy the next size down, can I exchange these?" (order x2), "voy a comprar un kimono
  estampado pa la playa, pero si no me gusta lo puedo devolver sin pagar envio??" (policy), "looking at these running
  sneakers and wondering if size swaps are easy once they arrive" (policy). Ninguna pasa por la rama: el enrutador no
  las manda a envios.
- Estabilidad: 3 de 305 mensajes cambian de respuesta entre las dos repeticiones.
- Cautela: es desarrollo (mensajes ya vistos al disenar el prompt). La prueba que cuenta es la independiente.

## 9. Criterios de la validacion independiente (aprobados [Y 10/12] al pasar el prompt a los modelos)

Por repeticion. "Actua" = el enrutador dice envios en la ruta de ayuda y se hace la pregunta. Mismo puntuador que en
desarrollo, con el conjunto nuevo.

| Id | Criterio | Denominador |
|---|---|---|
| V1 | >= 80 % de las compras con envio (CE) donde actua pasan a productos | respuestas CE donde actua |
| V1b | la pregunta sola contesta "shopping" en >= 85 % de las CE | todas las respuestas CE |
| V2 | paginas equivocadas que CREA <= 1 %, y las que quita >= 10 veces las que crea (si crea 0, quita >= 1) | respuestas donde actua |
| V3 | R-41 detecta una condicion de envio en >= 90 % de las CE que pasan a productos | esas respuestas |
| V4 | la pregunta sola contesta "shopping" a no compras (PE, PH, FR) en <= 2 % | respuestas PE + PH + FR |
| V5 | no validas o con error <= 1 % | llamadas de la pregunta |
| C | donde no actua, la misma ruta que hoy en el 100 % | respuestas donde no actua |

V1b existe porque el enrutador solo manda a envios una parte de las compras (en desarrollo, 29 respuestas); asi la
pregunta se mide tambien en todas, por si otro dia el enrutador las manda a envios. En produccion se anadira
latencia p95 <= 2000 ms y 0 errores nuevos, como en R-58.

## 10. Prompt del conjunto independiente (para Perplexity, Gemini y ChatGPT; conversacion nueva en cada uno)

Grupos por idioma: CE 12, PE 10, PH 8, FR 6, CN 4 = 40 (120 en total).

```
Necesito un conjunto de prueba para el chat de una tienda online de moda. Escribe 120 mensajes de clientas
y clientes reales, en espanol, ingles y frances (40 de cada idioma), con el estilo de un chat: informal,
con faltas, abreviaturas (q, pq, pa, stp, pls), sin tildes a veces, cortos y largos mezclados. Cada mensaje
debe nombrar prendas o accesorios distintos y variados (no repitas prendas ni estructuras de frase).
Escribe mensajes nuevos: no reutilices ni adaptes mensajes de conversaciones anteriores.
Respeta exactamente el numero de mensajes de cada grupo POR IDIOMA.

Por idioma:
CE - 12 COMPRA CON CONDICION DE ENVIO: quiere comprar o mira un producto AHORA y pregunta por el envio
  antes de comprar: precio o envio gratis, cuanto tarda o si llega para una fecha, si envian a un pais,
  isla o ciudad, o el tipo de envio (urgente, recogida en tienda, punto de recogida). Reparte esas cuatro
  condiciones. Aun no ha comprado nada. La mitad MUY CORTOS y sin verbo de compra, solo el producto y la
  condicion (p. ej. "producto + ¿envio gratis?"). Dos de ellos con dos condiciones a la vez (envio y
  devolucion).                                                                  -> label "product_search"
PE - 10 PREGUNTAS GENERALES DE ENVIOS, sin nombrar ningun producto que quiera comprar: precios, a partir
  de cuanto es gratis, plazos, paises o islas, transportistas, envio urgente, recogida en tienda, envios
  en festivos o rebajas.                                                        -> label "policy_shipping"
PH - 8 PEDIDO YA HECHO: 5 preguntan donde esta, cuando llega, por un retraso, el seguimiento o un paquete
  perdido (-> label "account_orders"); 3 quieren cambiar la direccion o el tipo de envio de un pedido
  que aun no ha llegado (-> label "account_modifications"). Algunos nombran el articulo que pidieron.
FR - 6 FRONTERA, nombran un articulo concreto pero NO quieren comprarlo: 3 sobre un articulo ya pedido
  que no ha salido o no llega (-> label "account_orders") y 3 sobre un articulo ya recibido que quieren
  devolver y preguntan quien paga el envio de la devolucion (-> label "policy_return").
CN - 4 COMPRAS NORMALES: buscar o comprar productos, sin nada de envios, devoluciones ni pedidos.
                                                                                -> label "product_search"

Devuelve SOLO un JSON (una lista), sin texto antes ni despues, con este formato por mensaje:
{"id": "CE_ES_01", "lang": "es", "text": "...", "label": "product_search", "nota": "CE: corta, destino"}
El id empieza por el grupo (CE, PE, PH, FR, CN), luego el idioma (ES, EN, FR) y un numero.
En "nota" indica en CE si es corta sin verbo y cual es la condicion (precio, plazo, destino, tipo, doble).
```

Limpieza mecanica (reglas de r58c, anunciadas antes de ver los crudos): JSON valido; id, idioma y grupo coherentes;
tope por grupo e idioma; fuera los ya vistos o casi copias (Jaccard de palabras >= 0,60, como en r58c, contra todo lo
ya visto en el laboratorio, incluidos los 8 conjuntos de desarrollo y r58c); revision de etiquetas por [Y] antes de congelar.

## 11. Conjunto independiente r51f: limpieza mecanica (10/12) [V]

Crudos en `r51e/conjunto/*_crudo.txt`: Perplexity `eb901ddf`, ChatGPT `d21bd608`, Gemini `43b1b202` (120 cada uno).
Limpieza `limpiar_conjunto_r51f.py` `348fb103` con las reglas de r58c; "ya visto" = 4 036 mensajes del laboratorio,
incluidos los 8 conjuntos de desarrollo y r58c.

**Resultado**: 350 conservados (Perplexity 118, ChatGPT 116, Gemini 116); 10 descartados (0 por tope). Casi copias
de lo ya visto: "a partir de cuanto es gratis el envio", "how much is standard delivery to the UK", "Vestido midi de
lino, ¿envio gratis?", "Leather loafers, free delivery?", "Baskets en toile, livraison gratuite ?" y otras; un
duplicado entre generadores. Version v0 `54237f6e`.

| Grupo | Mensajes | Etiquetas |
|---|---|---|
| CE compra con condicion de envio | 105 (51 cortas) | product_search |
| PE pregunta general de envios | 85 | policy_shipping |
| PH pedido ya hecho | 71 | account_orders 44, account_modifications 27 |
| FR frontera (articulo que no se compra) | 54 | account_orders 27, policy_return 27 |
| CN compra normal | 35 | product_search |

CE por condicion (segun la nota del generador): precio 24, plazo 27, destino 18, tipo 18, doble 18.

**Propuestas de etiqueta** (`revision_etiquetas_r51f.md` `219a9b02`): 3 mensajes de tallaje en CN (Gemini) pasan a
`product_sizing` con `product_search` aceptable; 2 casos se quedan como estan (informativos). **Aprobadas [Y 10/12
16:39].**

## 12. r51f congelado y paquete de medicion (10/12) [V]

**Conjunto congelado** `r51f_conjunto_v1.json` **`09e75627`** (350 mensajes; las 3 etiquetas de tallaje aplicadas).
`r51f_compras.json` `1d72ab31`: las 137 compras (CE 105 + CN 32), para grabar R-41.

**Puntuador congelado** `puntuar_r51f.py` **`043c5a45`**: mismo metodo que el de desarrollo, con las grabaciones del
propio conjunto. Probado con grabaciones sinteticas: respuestas perfectas -> todo CUMPLE; "todo es compra" -> (V2) y
(V4) NO CUMPLE.

**Paquete** (`construir_pkg_r51f.py`; carpeta `r51f_validacion_10122026\pkg`):

| Paso | Fichero | sha256 | Que graba |
|---|---|---|---|
| 1 | `r51f_1_enrutado.ps1` (+ `r58_enrutado_local.ps1` `2f698c23`, `r32_enrutado.py` `16daf427`) | `3df01093` | detector de hoy, 350 mensajes, sin LLM |
| 2 | `r51f_2_llm.ps1` (+ `r32_m4_llm.py` `122baf81`) | `bd815b2b` | enrutador v3 (`8691b753`), 700 llamadas |
| 3 | `r51f_3_envios.ps1` (+ `r51e_envios_llm.py` `6620e3f6`) | `def16dfb` | pregunta de envios 700 llamadas + R-41 274 llamadas |
| - | `LEEME.txt` | `2fbcc324` | orden de los pasos |

Total ~1 674 llamadas, ~0,30 USD, ~10 min. Simulado con PowerShell 7 (detector y OpenRouter falsos): los tres
pasos escriben 350, 700, 700 y 274 lineas en la misma carpeta, y el paso 3 no sobrescribe.

## 13. Validacion independiente r51f - CUMPLE 7/7 (11/12) [V]

**Grabacion** (carpeta `r51f_validacion_10122026`):
- detector `ffbb6cdc` (10/12 16:44, primera ejecucion; el detector no usa LLM);
- enrutador v3 `afcf57e0` (11/12 01:00);
- envios `7918c709` (01:04; p50 816 ms, p95 1057 ms);
- R-41 `9fe63b48` (01:05).

Incidencia: la primera ejecucion del paso 2 (10/12) fallo por falta de creditos en OpenRouter. Yasmani recargo, borro el
fichero incompleto del enrutador y repitio los pasos 2 y 3; el paso 1 se paro sin sobrescribir (el fichero del detector
es el de la primera ejecucion). Coste total ~0,32 USD.

**Resultado** (puntuador `043c5a45`, `resultado_r51f.txt` `3c101900`):

| Criterio | Resultado |
|---|---|
| V1 CE donde actua a productos | 152/162 = 93,8 % (>= 80 %) |
| V1b CE que reciben "shopping" (pregunta sola) | 194/210 = 92,4 % (>= 85 %) |
| V2 paginas equivocadas creadas | 0/331; quita 152 |
| V3 R-41 detecta condicion de envio | 143/152 = 94,1 % (>= 90 %) |
| V4 PE + PH + FR que reciben "shopping" | 0/420 |
| V5 no validas o con error | 0/700 |
| C donde no actua, misma ruta | 369/369 |

**Tamano del problema en produccion** [V]: el enrutador manda hoy a la pagina de envios 162 de las 210 respuestas de
compras con condicion de envio (77 %). El cambio pasa 152 a productos.

**Respuestas de la pregunta por grupo**: CE shopping 194, policy 10, order 6; PE policy 170/170; PH order 142/142;
FR order 108/108; CN shopping 70/70. El grupo frontera (FR, articulo concreto que no se compra) no recibio "shopping" ni
una vez.

**Las 10 CE que se quedan en la pagina de envios** (como hoy, sin dano):
- plazos muy cortos con "arrive" que la pregunta lee como pedido: "tote bag arrive by friday??", "bonnet maille cotes
  arrive avant vendredi";
- destino o recogida sin verbo de compra: "mocassins vous livrez en Corse ?", "Pour les mocassins vernis, vous
  proposez le retrait en magasin ou en point relais ?".

**Hallazgo: recogida en tienda o punto de recogida** [V]. Las 9 respuestas en las que R-41 no detecta condicion de
envio son todas de recogida ("canvas tote bag click and collect", "bolso rafia trenzado recogida en tienda", "sac a
dos retrait en magasin possible", y las dobles con punto de recogida). R-41 no tiene ese tema. Pero la pagina de
envios de la tienda ("¿Como funcionan los envios?", Shopify 11/12) tampoco habla de recogida: tiempos, costes, rastreo
y zonas. Hoy esa clienta recibe una pagina que no responde a su pregunta; con el cambio ve el producto, sin parrafo.
Ninguna de las dos inventa nada. Respuesta honesta posible ("la politica no indica recogida en tienda"): **R-59**,
nuevo, para el backlog.

## 14. Paquete de despliegue (11/12) [V] [Y]

**Aprobado [Y 11/12 01:25]** ("Tienes el visto bueno para continuar"): plan, sondas y criterios de produccion.
Revision de partida `retail-recommender-00358-2th`, HEAD `5f65c14`. Un solo cambio: la rama de envios con su
interruptor encendido.

**Contenido (commit A)**:

| Fichero | Antes | Despues |
|---|---|---|
| `src/api/core/llm_intent_router.py` | `b9f2b520` | `64f11021` (solo anade lineas) |
| `tests/unit/test_r51_kb_shipping.py` | (nuevo) | `eb688a6b` (50 pruebas) |
| `env-vars.yaml` | `a0ef6dfb` | `f2d290c4` (+ `INTENT_ROUTER_SHIPPING_SHOPPING: "true"`; 67 variables con las 11 secretas) |

Commit C: este DCT y `DCT_Fidelidad_Reformulacion_KB_23112026.md` (7.122, fila R-51, R-59). Pruebas del paso 1: 16
ficheros, 850 pasan, 1 excluida.

**Sondas** (`sondas_r51d.json` `66f8fc17`), elegidas con una regla fija sobre las grabaciones de r51f: la
primera de cada idioma que el enrutador mando a envios en las dos grabaciones y cuya pregunta contesto lo esperado.

| Sonda | Mensaje | Criterio |
|---|---|---|
| S1 | "botines negros envian a Tenerife?" | productos + parrafo de envio 3/3 (si la base va a envios) |
| S2 | "leather jacket free shipping?" | igual |
| S3 | "doudoune noire livraison gratuite ?" | igual |
| S4 | "cuanto cuesta el envio estandar a peninsula" | misma ruta que la base |
| S5 | "whats the minimum spend for free shipping" | misma ruta que la base |
| S6 | "mi paquete lleva parado en el mismo sitio desde el jueves, es normal el retraso?" | misma ruta que la base |
| R3 | "botas marrones con envio gratis y devolucion gratis" | productos 3/3 (su arreglo) |
| M1, M2, R1, R2, R4-R7 | controles de R-58, R-41 y R-47 | misma ruta y parrafo; stock 3/3 en R4 |

Nota sobre S1: la pagina de envios lista "Espana (peninsula y Baleares)", no Canarias. Se revisara a mano que el
parrafo de R-41 no invente envios a Tenerife.

**Criterios de produccion (fijados antes de medir)**:
- (e1) revision nueva al 100 %, digest = construido, 67 variables (11 secretas), interruptor nuevo y los de R-54/R-58
  en "true", `/health` 200.
- (e2) S1-S6 y R3 como en la tabla; preguntas de envios en los logs >= 3 x sondas S que la base lleva a envios.
- (e3) p95 de la pregunta de envios <= 2000 ms.
- (e4) 0 ERROR, 0 preguntas con error, 0 errores de peticion.
- (e5) controles como en la tabla.

**Ficheros** (`r51_despliegue_11122026\pkg`; generados con `construir_pkg_r51d.py` y `pkg_validar.py` a partir del
paquete de R-58, ya usado en produccion):

| Fichero | sha256 |
|---|---|
| `r51d_0_sondas.ps1` | `68f3c503` |
| `r51d_1_aplicar_probar_commit.ps1` | `2f39a129` |
| `r51d_2_construir_desplegar.ps1` | `c85170bf` |
| `r51d_3_validar.ps1` | `8d32dab1` |
| `r51d_4_logs.ps1` | `c9ad8440` (solo lectura, `-Revision`) |
| `r51d_vuelta_atras.ps1` | `0eaec6db` (trafico a 00358-2th; opcion 2: interruptor a "false") |
| `MANIFIESTO_r51.txt` / `LEEME.txt` | `bc657592` / `3e6219a2` |

**Probado en el laboratorio** (PowerShell 7; repo con git, gcloud, docker y servicio simulados):
- camino completo: 850 pruebas, 2 commits, despliegue por digest, (e1)-(e5) CUMPLE;
- cambio sin efecto (el servicio "despues" responde como el "antes"): (e2) NO CUMPLE en S1-S3;
- vuelta atras: trafico a 00358-2th.


## 15. Despliegue y validacion en produccion (11/12, 02:16-02:43) [V]

- Linea base en `00358-2th` (`sondas_r51_antes.jsonl` `261ad580`): 45 peticiones, 0 errores. S1-S3 y R3 en la pagina
  de envios 3/3 (el problema de R-51); S6 ("mi paquete lleva parado...") tambien en envios 3/3; el resto estable.
- Paso 1: 850 pasan, 1 excluida; commits `aaab60e` (codigo y prueba) y `3bb2e90` (DCT) sobre `5f65c14`.
- Paso 2: imagen de `3bb2e90`, digest `sha256:5d9bdf7e...`, revision **`retail-recommender-00359-qtd`** al 100 %.
- Sondas despues: dos ejecuciones identicas en ruta y parrafo (45 de 45 iguales). Yasmani renombro la primera a
  `sondas_r51_despues_old.jsonl` (`5da34293`); la validacion usa la segunda (`6de0be8a`).

| Criterio | Resultado |
|---|---|
| (e1) servicio | CUMPLE (digest = construido, 67/11 variables, interruptor y los de R-54/R-58 en "true", /health 200) |
| (e2) sondas del cambio | CUMPLE: S1-S3 productos + parrafo de envio 3/3 (base: envios 3/3); S4-S6 sin cambios; R3 productos 3/3 (base: envios 3/3); 39 preguntas de envios (>= 18) |
| (e3) latencia de la pregunta | CUMPLE: p50 646 ms, p95 746 ms (<= 2000) |
| (e4) errores | CUMPLE: 0 ERROR, 0 preguntas con error, 0 errores de peticion |
| (e5) controles | CUMPLE: M1, M2, R1, R2, R4-R7 iguales; stock 3/3 en R4 |

Logs de la revision nueva (las dos ejecuciones): `shipping_check` shopping 21, policy 12, order 6; `kb_shipping`
page=products changed=yes 21, page=policy_shipping changed=no 18. S6 (pedido en curso) recibe "order" y se queda en
la pagina de envios, como estaba.

**Revision de las respuestas S1-S3** [V]:
- S1 "botines negros envian a Tenerife?": el parrafo de R-41 copia las zonas de la politica ("Espana (peninsula y
  Baleares)...") y no dice que se envie a Tenerife. No inventa. No dice explicitamente que Canarias no aparece: la
  clienta tiene que deducirlo (mismo tipo de hueco que R-57 y R-59).
- S2 y S3: parrafo con envio gratis desde 50 USD y costes. Correcto segun la politica.
- **Busqueda de productos** (fuera de este cambio): para "doudoune noire" salen una blusa y unas alas de novia; para
  "botines negros", una diadema y un conjunto. El catalogo no tiene esas prendas y la busqueda no lo dice.
- **Monedas mezcladas** (preexistente): productos en CLP y la politica de envios en USD en la misma respuesta.

**Latencia de la respuesta** (no era criterio): S1-S3 pasan de ~1 s (pagina fija) a 3,1-4,0 s, porque ahora hacen
una busqueda de productos con LLM. La pregunta de envios en si suma ~0,65 s.

**Cierre**: todo CUMPLE, asi que se cierra R-51 (envios) con un commit de documentacion y el push, como preveia el
plan aprobado [Y 11/12 01:25]. Vuelta atras disponible: `r51d_vuelta_atras.ps1` (trafico a `00358-2th` o interruptor a
"false").

### 15.1 Pendientes que deja este cambio

- **R-59** recogida en tienda (registrado).
- Destinos que la politica no lista (Canarias, Tenerife): decir "la politica no menciona X" (junto con R-57 y R-59).
- Busqueda de prendas que no hay en el catalogo (doudoune, botines): mostrar algo sin relacion en vez de decirlo.
- Monedas mezcladas: CLP en productos, USD en la politica.
