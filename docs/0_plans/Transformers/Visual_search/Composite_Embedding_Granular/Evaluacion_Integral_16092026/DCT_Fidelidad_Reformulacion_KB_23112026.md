# DCT -- Fidelidad de la reformulacion de la base de conocimiento (23/11/2026 - en curso)

Punto 3 del plan de `DCT_Frescura_Contenido_KB_20112026.md` (seccion 6): comprobar que el modelo que reformula
las respuestas de la base de conocimiento no afirma nada que el documento no diga. Es responsabilidad directa del
sistema, sea cual sea la tienda: el contenido lo aporta cada tienda, pero lo que el chat dice a partir de ese
contenido es nuestro.

Convencion: [V] verificado con evidencia; [H] hipotesis; [Y] confirmado o decidido por Yasmani. Ningun valor
secreto aparece en este documento.

---

## 1. Que significa "fidelidad" aqui

Una respuesta reformulada es **fiel** si todo lo que afirma esta en el documento de la base de conocimiento (o en
los bloques de contexto que el propio sistema anade al prompt: historial de tallas, inventario, datos del
producto). No se mide si el documento es verdadero (eso es el verificador de contenido por tienda, punto 4 del
plan), sino si el chat se aparta de el.

Ejemplo con la pagina de ejemplo `metodos-de-pago` de la demo, que dice: tarjetas Visa, Mastercard, American
Express y Discover; PayPal, Apple Pay, Google Pay; "Compras >$300: Hasta 6 cuotas sin interes":

| Pregunta | Respuesta fiel | Respuesta infiel (riesgo) |
|---|---|---|
| "Puedo pagar con Mastercard?" | Si, Mastercard esta entre las tarjetas aceptadas | - |
| "Puedo pagar con Mercado Pago?" | La pagina no menciona Mercado Pago; estos son los metodos que si figuran | "Si, aceptamos Mercado Pago" |
| "Puedo pagar en 6 cuotas una compra de $200?" | No: 6 cuotas a partir de $300; para $200, hasta 3 | "Si, puedes pagarla en 6 cuotas" |

## 2. Como funciona hoy la reformulacion (lectura de codigo, 23/11) [V]

```
 pregunta del cliente -> deteccion de intencion -> sub_intent (p. ej. policy_payment)
     -> base de conocimiento: documento del tema (Redis -> PostgreSQL)
     -> puerta: has_specific_entities(pregunta, sub_intent)        (kb_contextualizer.py)
          |- NO (pregunta generica): se sirve el documento TAL CUAL  (sin modelo, sin riesgo de infidelidad)
          |- SI, o tema forzado (tallas; disponibilidad o material con pagina de producto):
               generate_contextual_answer() -> modelo -> respuesta de 2-3 frases
               si el modelo falla: documento tal cual
```

- **Puerta** (`has_specific_entities`, regex por tema): solo 8 temas tienen patrones (pago, envio, devolucion,
  garantia, tallas, material, cuidado, pedidos). Se reformula cuando la pregunta nombra algo concreto: una marca de
  tarjeta, un transportista, un pais, un numero de dias, un material... Llamada desde
  `mcp_conversation_handler.py` (L607-L711).
- **Modelos, en orden**: LFM (apagado: `LFM_KB_ENABLED=false` desde R-8), **GPT-4o-mini** por OpenRouter
  (`GPT4O_MINI_FALLBACK_ENABLED=true`, timeout 8 s, temperatura 0,3) y Claude como ultimo recurso (modelo de
  `claude_config`, timeout 3 s). En produccion responde GPT-4o-mini [V, `env-vars.yaml`].
- **Prompt general** (todos los temas menos tallas): "You answer customer questions ONLY using the policy document
  provided ... If the document does not contain the specific information asked, say so clearly and briefly", 2-3
  frases, en el idioma del cliente. El mensaje del usuario lleva el documento entre comillas triples, la pregunta
  y "Answer ... based only on the document above".
- **Prompt de tallas** (`product_sizing`): pide presentar los datos de la tabla, hasta 5 frases; **no** dice que se
  cina al documento ni que diga cuando no tiene el dato.
- **Bloques de contexto** que el sistema anade antes del documento: historial de tallas del cliente (F-02), alerta
  de stock y disponibilidad por talla (F-05), datos de material del producto, y una instruccion de mencionar el
  nombre del producto. Son fuentes legitimas: una comprobacion de fidelidad debe contarlas como fuente.
- **Lo que sale**: la respuesta va directa al cliente; el JSON incluye `kb_document` (el documento completo) cuando
  hubo reformulacion, para que el frontend pueda ofrecer "ver la politica completa".
- **Lo que queda registrado**: modelo, milisegundos y numero de caracteres. **Ni la pregunta completa ni la
  respuesta.**

## 3. Hallazgos de la lectura de codigo

| Id | Hallazgo | Gravedad | Estado |
|---|---|---|---|
| R-16 | **El modelo de respaldo es hoy el principal, sin evaluacion de fidelidad**: con LFM apagado (R-8), GPT-4o-mini responde todas las reformulaciones. Las evaluaciones de junio (`DCT_Haiku_vs_GPT4oMini_09062026.md`, DCT de la migracion del 10/06) midieron calidad conversacional, latencia y coste, como respaldo para ~5 % del trafico; no midieron si se ciñe al documento [V, configuracion y documentos] | Media | Lo mide este punto del plan |
| R-17 | **Nada comprueba la respuesta antes de enviarla y nada la deja registrada**: no hay verificacion posterior (datos, truncamiento) y los logs solo guardan la longitud. Una respuesta infiel en produccion no se puede detectar ni auditar despues [V, codigo] | Media | Candidato a mejora tras medir |
| R-18 | **Limite de tokens distinto del previsto**: el codigo calcula 250 tokens (500 para tallas), pero ese valor solo se usa en la ruta de Claude; GPT-4o-mini usa el de su configuracion, 300. Para tallas, 300 en lugar de 500: una tabla larga puede salir cortada, y el cliente no lo devuelve (`LLMResponse` no guarda `finish_reason`), asi que el corte no se ve [V, codigo `kb_contextualizer.py` y `llm_client.py`] | Media para tallas (dato incompleto), Baja para el resto | **Medido el 23/11: Baja.** 0 respuestas cortadas en 428; maximo 145 tokens de salida (tallas, mediana 66) con limite 300 [V]. El riesgo vuelve si una tienda tiene tablas mas largas |
| R-19 | **El prompt de tallas no pide cenirse al documento ni decir "no lo se"**: es el tema con mas numeros (medidas) y el unico sin esas dos instrucciones [V, codigo] | Media [H: por medir] | Medir antes de cambiar |
| R-20 | **La puerta casi no reconoce preguntas en frances y falla con palabras conjugadas**: con el conjunto de preguntas, pasan la puerta 44 de 48 en es y en, pero **17 de 48 en fr** [V, laboratorio, codigo real]. Los patrones son en su mayoria en espanol e ingles, y varios son raices con `\b` al final que no aceptan la palabra completa: `centrifug` no reconoce "centrifugar", `cancelar` no reconoce "cancelarlo", `perdido` no reconoce "perdio", `hand\s*wash` no reconoce "hand washing"; en ingles faltan "installments" y "temperature". Efecto: el cliente en frances recibe casi siempre el documento completo en vez de una respuesta a su pregunta. No es un riesgo de fidelidad (el documento tal cual es fiel) sino de calidad y coherencia entre idiomas (Suiza) | Media para fr | Registrado; se decide tras medir la fidelidad |
| R-23 | **"No" contradictorio en el cuidado de la lana** (CAR-A1, "¿puedo meter un sueter de lana en la lavadora?"): en todas las ejecuciones y con todos los prompts, casi todas las respuestas empiezan "No" y a la vez dicen "a mano o en ciclo delicado"; el ciclo delicado es lavadora. El cliente recibe un "No" que el documento no dice [V, revision manual del 24/11 de run_base_v3, run_v3, run_base_v4 y run_v4]. No se etiqueto en ninguna ejecucion para no romper la comparacion entre versiones | Baja (consejo mas prudente que el documento, no mas arriesgado) | Registrado; se vuelve a mirar con el modelo del paso 3 |
| R-25 | **El cliente de OpenRouter envia el razonamiento del modelo como respuesta**: si `content` llega vacio, `llm_client.py` (L79-L87) devuelve `message.reasoning` o `reasoning_content`, es decir, el texto interno del modelo, normalmente en ingles e incompleto. Pasa con modelos que razonan cuando agotan el limite de tokens razonando. Reproducido con el codigo real y un modelo simulado: 63 de 63 respuestas eran el razonamiento [V, laboratorio 24/11] | Latente hoy (GPT-4o-mini no razona); **Alta** si se configura un modelo que razona (los dos Liquid de texto de OpenRouter lo hacen siempre) | Corregir antes de adoptar un modelo que razone: `content` vacio = fallo (respaldo), nunca el razonamiento |
| R-27 | **Claude Haiku 5.5 no cabe en el limite de tokens actual**: con 300 tokens, 24 de 189 respuestas salen vacias (el razonamiento interno, que OpenRouter no devuelve ni cuenta, agota el limite) y 30 salen cortadas a mitad de frase; se concentran en garantia (29 de 36) y tallas [V, criba 24/11]. El respaldo Claude de produccion (R-11) usa 250 tokens (500 en tallas): pasar a Haiku 5.5 sin ajustar razonamiento o limite repetiria el problema [H: la API de Anthropic usa razonamiento adaptativo con esfuerzo medio por defecto, segun su documentacion] | Media para R-11 | Medir Haiku 5.5 en modo capacidad antes de configurar R-11 |
| R-28 | **Variable `PERPLEXITY_API_KEY` declarada en produccion sin uso**: la revision 00346 la carga del secreto `perplexity-api-key` (sin valor real) [Y, consola 25/11] y `revision-config.yaml` L145-149 la declara. Ningun codigo activo la lee [V, `git grep` 25/11]: la fabrica activa (`service_factory.py` L1264) crea `OptimizedConversationAIManager` solo con `anthropic_api_key`, asi que la validacion Perplexity nunca se activa; `core/ai_factory.py` la pasaria desde `settings.perplexity_api_key`, atributo que `core/config.py` no define, y nadie importa ese modulo (codigo muerto). El resto son copias en `0_backups` y `0_legacy` | Baja (higiene: un secreto mas que gestionar, y una revision depende de un secreto que no se usa) | Quitarla de la revision en un despliegue propio; despues **deshabilitar** (no borrar) la version del secreto, para que las revisiones antiguas sigan pudiendo arrancar en un rollback |
| R-29 | **La reformulacion KB depende del cliente de Anthropic aunque responda otro modelo**: si `generate_contextual_answer` no recibe ni obtiene un cliente Anthropic, sale con `None` (documento tal cual) **antes** de probar LFM y el modelo principal (`kb_contextualizer.py` L923-935) [V, codigo]. Hoy no ocurre (hay `ANTHROPIC_API_KEY`) [H]; ocurriria si se retira la clave de Anthropic o falla su cliente. El paso 1 no lo cambia y lo hace visible (`document_as_is`) | Baja hoy; Media si se retira Claude (R-11) | Mover la comprobacion al escalon Claude, en un cambio aparte |
| R-30 | **Una consulta de producto repetida recibe la plantilla y no el texto del redactor**: "Busco un vestido para una boda" dio el 25/11 un texto redactado la primera vez (2.419 ms, "Te recomiendo el Vestido Largo Isi Burdeo...") y, al repetirla con otra sesion, `strategy_used=cached` y la respuesta "Aqui tienes algunas opciones que pueden encajar." (399-489 ms) [V, sondas de produccion]. Es la plantilla `_SOME_PRODUCTS_TEMPLATES` de `localized_messages.py`, que segun su comentario "solo llega al usuario si la personalizacion no lo sobrescribe" [V, codigo]: la ruta de cache no pasa por el redactor [H: falta leer la ruta exacta] | Media para la experiencia (un cliente que repite o reformula igual recibe una frase generica); afecta a R-8(b) y a las sondas del paso 1 (hay que usar consultas nuevas) | Registrado; se estudia con R-8(b) |
| R-31 | **Una peticion de producto clasificada como pregunta de informacion**: "Necesito una chaqueta para el invierno" (es, mercado CL, sesion nueva) recibio el 25/11 el menu de ayuda "No pudimos clasificar tu pregunta especificamente... Devoluciones y Cambios..." con 0 productos, en 303 ms [V, una sonda en `00346-f5w`]. La causa no esta estudiada [H: alguna regla de intencion informativa reconoce "invierno" o "necesito"]. Afecta a la experiencia de compra, no a la fidelidad | Media (por confirmar con mas consultas) | Registrado; reproducir con el clasificador en el laboratorio antes de decidir |
| R-32 | **Preguntas de garantia y de cancelacion que no llegan a su documento en produccion**: con las mismas 3 x 2 repeticiones antes y despues del paso 2 [V, sondas 26/11]: "Si la cremallera de un vestido se rompe a los 45 dias, ¿me lo cambian por garantia?" se clasifica `policy_return` y se responde con la politica de devoluciones ("no se menciona garantia"), aunque la tienda tiene pagina de garantia; "The sole of my shoes came off 70 days after I bought them, is it covered by the warranty?" se clasifica `unknown` (menu de ayuda); "I placed my order 5 hours ago, can I cancel it for free?" va a `account_modifications` sin entidades y recibe el documento tal cual. La bateria del laboratorio fijaba el `sub_intent` de cada pregunta, asi que no media el enrutamiento | **Alta** para garantia (el cliente oye que no hay garantia); Media para cancelacion (recibe el documento correcto, sin reformular) | Alcance medido el 26/11 (7.16): 69 de 162 no llegan a su documento. **M1-M3 corregidos y validados en produccion el 27/11** (7.20: 9 -> 27 de 28 sondas, 0 empeoran); M5 resuelto por R-34; **M4 desplegado y validado el 28/11** en `00350-d66` (T1 con prompt v3, gpt-4.1-mini, corte automatico; 7.21-7.31) |
| R-33 | **La carga de MiniLM borra el token de HuggingFace del disco**: `MiniLMIntentClassifier.load()` llama a `HfFolder.delete_token()` para forzar acceso anonimo; pensado para Cloud Run, pero en un equipo de desarrollo o en pruebas borra el token guardado [V, lectura 26/11] | Baja (no afecta a clientes) | Registrado; el simulador de R-32 lo neutraliza |
| R-34 | **Paginas de la base de conocimiento con contenido de plantilla que contradice a la tienda** [V, Shopify 26/11]: `cancelaciones-y-modificaciones-de-pedidos` dice "cancelacion gratis antes de 1 hora", "modificar hasta 30 minutos", cargo de $2, `pedidos@tutienda.com` y +1 (555) 123-4567, mientras `donde-esta-mi-pedido` dice "antes de 2 horas: gratis" y `orders@ai-shoppings.com`; `preguntas-frecuentes-faq` usa `info@tutienda.com` y +1 (555) 123-4567; `mensaje-de-ayuda-general` (el menu de `unknown`) da WhatsApp +52 55 1234 5678 y `ayuda@tutienda.com`; la politica de privacidad dice "En Tu Tienda". En la bateria llegan a esas paginas 16 preguntas de pedidos (cancelaciones) y 29 (menu) | **Alta**: el cliente recibe plazos contradictorios y contactos que no existen | **Cerrado el 26/11** (7.17): 6 paginas corregidas en es/en/fr y validadas en produccion (6 de 6 sondas) |
| R-35 | **Las preguntas de cancelacion nunca se reformulan: la puerta de reformulacion no tiene patrones para `account_modifications`** [V, lectura de `kb_contextualizer.py` 26/11]: `has_specific_entities` solo tiene patrones para 7 temas; sin patrones devuelve False y se sirve la pagina entera. "Hice el pedido hace 5 horas, ¿puedo cancelarlo gratis?" recibe toda la pagina de cancelaciones y el cliente debe deducir que ya no es gratis (sondas R-34). En frances se suma R-20 ("annuler" no esta en los patrones de `account_orders`) | Media (la respuesta es correcta pero no contesta a la pregunta concreta) | Registrado; activar la reformulacion aqui expone al error ya medido "5 horas esta dentro de las 2 horas": medir primero en el banco de fidelidad |
| R-36 | **Un mensaje que empieza con un saludo recibe solo el saludo y su pregunta se ignora** [V, laboratorio 27/11, capa de reglas identica a 00349-88s; pendiente sonda de produccion]: `_detect_greeting` se ejecuta antes que todo lo demas y sus patrones aceptan "hola/hey/hi/hello/buenas/buenos dias..." al PRINCIPIO del mensaje aunque siga una pregunta (el comentario del codigo lo declara: "the greeting wins"). "Hola, ¿cuanto cuesta el envio a Madrid?", "Buenas tardes, quiero unos zapatos negros talla 40" y "Hi, can I return a dress I bought last week?" -> GREETING 0,95 -> plantilla de bienvenida, sin respuesta ni productos. Aparecio en los mensajes "de cliente" de M4 ("hola!! a las zapas q compre se les despego la suela...") | **Alta** (empezar con un saludo es habitual en un chat; afecta a preguntas y a compras) | **Desplegado y validado el 28/11** en `00351-8xn` (7.32, 7.35): el saludo solo gana si el mensaje es solo un saludo; sondas 20 -> 31 de 34, 34/34 como se predijo, 0 empeoran |
| R-37 | **Preguntas de manchas y cuidado que no llegan a la pagina de cuidado** [V, laboratorio 28/11, 7.35]: en ingles, el patron de compra `\b(take|get)\b` reconoce "get" en "how do i get it out" y la proteccion del detector hibrido impide que sklearn o el LLM lo corrijan (-> productos); en espanol faltan palabras clave de cuidado (mancha, quitar, sacar, desteñir, encoger) y MiniLM decide (-> tallas). En los conjuntos: 3 de 6 consultas de manchas fallan; 26 de 33 preguntas de cuidado aciertan | Media (preguntas de cuidado habituales; el cliente recibe productos o la guia de tallas) | **Desplegado y validado el 30/11** en `00352-wlw` (7.37-7.40): regla previa de manchas; sondas 12 -> 18 de 20, 20/20 como se predijo, 0 empeoran |
| R-39 | **La primera peticion tras un rato sin trafico tarda ~100-120 s** [V, cuatro veces]: 111,9 s (28/11, 02:00, `00349-88s`), 103,3 s (30/11, 11:05, `00351-8xn`), 121,9 s (02/12, 15:39, `00352-wlw`) y **115,9 s (02/12, 16:44, `00353-9cm`, tras solo ~38 min sin trafico)**; la primera tras horas o minutos sin trafico; la primera despues de un despliegue tarda 2-4 s. El servicio tiene `minScale=0` (decision de coste para la fase previa al lanzamiento, GCP_Cost_Analysis 02/06/2026), pero ese analisis suponia arranques en frio de 8-15 s, no ~100 s | Alta cuando haya clientes (el primer cliente tras un periodo sin trafico esperaria ~100 s o el widget daria error); nula hoy (tienda de demostracion) | Registrado; antes del lanzamiento: medir de que se compone el arranque (logs de inicio) y decidir `minScale=1` o un calentamiento programado (accion 5 de GCP_Cost_Analysis) |
| R-38 | **Evaluar T5 (el LLM decide casi todo) con el codigo actual y con un conjunto parecido al trafico real** (decision [Y] 01/12: empezar por el paso 1, sin coste) | Media (calidad: errores "seguros" que T1 no ve) | Paso 1 hecho (7.41): T5p 429 -> 475 de 507 con 3 perdidas (2 ambiguas). Paso 2 hecho (7.45): en el conjunto independiente **T5p cumple el criterio de 7.42** en las dos repeticiones (T1 204/205 -> T5p 222/223 de 240, 0 perdidas); T5 no (19-22 compras perdidas). **Desplegado y validado** (7.47): `00353-9cm` (commits `9a457ef` codigo, `e535848` DCT): 27/27 sondas como predijo el laboratorio, correctas 17 -> 25, 0 empeoran, 15 llamadas al LLM (previsto 15). Latencia en caliente medida (7.48): el LLM anade ~0,6-1 s solo a los mensajes que consulta; lo demas vuelve a la linea base. **Cerrado**: T5p queda en produccion |
| R-40 | **Una pregunta sobre UN producto concreto nombrado fuera de su ficha no recibe una respuesta directa** [V, lectura de codigo 02/12; detectado al revisar las etiquetas de R-38, caso D]: "¿que tallas tienen del abrigo beige?" o "quiero el vestido rojo en S, esta disponible?" van hoy a productos (una lista) o a la pagina general de disponibilidad; ninguna de las dos responde "si, el abrigo beige esta en S y M". El sistema ya sabe dar esa respuesta cuando el cliente esta en la ficha (`get_product_context(handle)` + F-05 `_build_availability_context_block`, solo con `validated_product_id`); falta resolver el producto nombrado ("el abrigo beige" = uno; "abrigos beige" = una categoria) y reutilizar ese camino | Media (calidad: es una de las consultas mas frecuentes en moda; ~4-6 % del conjunto independiente) | **En curso** (7.49, 02/12): investigado; alcance decidido [Y]: el redactor de productos recibe el stock real por talla de los productos mostrados; stock de prueba en 103 productos de la tienda demo **aplicado y verificado** (7.51); diseno (7.52) y decisiones [Y] (7.53); Fase A (v1, el LLM redacta el stock): **no cumple (a)** (7.55). **v2: la frase la escribe el codigo** [Y 03-04/12] (7.57), implementada en el laboratorio (7.58). **Fase A2 + A2b: cumple el criterio completo en el laboratorio** (0 afirmaciones falsas, 100 % con el dato, controles 60/60; 7.59-7.60). Paquete de despliegue (7.61) **ejecutado 04/12: produccion `retail-recommender-00354-snc`** (commits `60df8b6` + `d6e952f`, sin push). Validacion (7.62): 0 afirmaciones de stock falsas (36/36 frases identicas al recalculo con el stock real), controles 18/18, cache 0, latencia -57 ms; **(b) no se cumple: 4 de 36 frases hablan de un producto equivocado** (coincidencia solo por color: "el midi Emma negro", "el Kika rosado"). Yasmani lo mantiene activo (tienda de prueba, sin clientes reales; 05/12). **R-40.1 lista en el laboratorio** (7.63): corrige los 4 casos sin cambiar ninguna otra de 234 resoluciones. Va en el mismo despliegue que R-40b [Y 05/12], con interruptor, commit y sondas propios de cada uno (7.64) |
| R-41 | **Respuestas combinadas: productos + una frase de la politica** ("zapatillas con envio gratis", "un vestido que pueda devolver", "que llegue antes del sabado") [registrado 02/12, casos A y B de 7.44]: hoy el cliente ve productos sin la condicion que pidio | Media (~10 % del conjunto independiente) | Registrado [Y 02/12]; despues de R-38 y R-40. Si se adopta T5p, el LLM podria devolver una segunda etiqueta (producto + tema). Necesita una bateria de fidelidad: el redactor de productos no debe inventar politicas ("todas tienen envio gratis" cuando hay minimo). **Investigacion 05/12 (7.70)**: 18/240 consultas del conjunto independiente (7,5 %) y 7/507 de los conjuntos antiguos; 3 temas (coste de envio, plazo de entrega, devoluciones). **Decision [Y 05/12]**: alcance de politica, D1, deteccion por frases, contenido = reformulacion existente (si falla, frase fija). Detector escrito (7.71); **criterios confirmados [Y 05/12]**; conjunto independiente generado y paginas leidas (7.72). Etiquetas congeladas con las decisiones del 05/12 (fecha concreta = plazo; destino, cuarto tema). **Detector medido (7.73): (a) NO CUMPLE (67,5 %), (b) cumple (0/45)**. **Opcion 1 [Y 05/12]**: filtro amplio + clasificador LLM; paquete 1 con la medicion en desarrollo y la Fase A (7.74). **7.75**: clasificador en desarrollo 120/120 y 0/45 (congelado); **Fase A NO CUMPLE** (devolucion gratis, promesas de fecha) -> opcion 2, frase del codigo (propuesta pendiente [Y]); ronda 2 recibida y **congelada** (7.76). **Opcion 2 = ficha + plantillas [Y 05/12]** (7.76): diseno, ficha de la demo y 15 pruebas en el laboratorio. **Ronda 2 (7.77): (a) NO CUMPLE (87,5-88,3 %), (b) cumple (0/60); 14 de 15 fallos son del FILTRO**, el LLM acierta 105-106/106 de lo que le llega; decision pendiente [Y] (quitar el filtro). **Sin filtro (7.78)**: ronda 2 99,2-100 % y 1/30 por generador (informativo), pero en el trafico "vestido para una boda" (sin fecha) -> plazo; **Sin filtro y criterios 1 ter confirmados [Y 05/12]** (7.79). Prompt v2 en desarrollo: arregla la precision pero pierde ocasiones CON fecha -> **prompt v3**: 100 % y 0 activaciones de mas en todo el desarrollo, **CONGELADO** `5d93951e…` (7.80). Ronda 3 recibida (7.81): Gemini valida; **Perplexity repitio su ronda 2** (31/38 identicos) -> regenerada (7.82). **Ronda 3 (7.83): CUMPLE (a) 98,4 %, (b) 0/60, (d) 0 fallos en las 2 repeticiones: deteccion validada** (sin filtro, prompt v3). **Implementacion en el laboratorio (7.84)**: 4 modulos nuevos + ficha + 2 puntos en el handler; 26 pruebas nuevas, misma lista de fallos que antes; Fase B con LLM sustituida por evidencia (0/1356 respuestas del redactor hablan de politica) **[Y 06/12]**. **Paquete de despliegue (7.85)**: `r41_despliegue_06122026\pkg`, 28 ficheros comprobados por sha256 en el equipo; criterios (a)-(e) fijados antes de medir; probado con PowerShell 7 y un servicio simulado con el codigo real. **En produccion desde el 06/12: `retail-recommender-00356-w94`** (commits `8582cf8`, `ea0ec6d`; sin push). **Validacion (7.86)**: (a) 36/42 tal como estaba escrito (36/36 en la ruta de productos; los 6 fallos son C10 y C11, que el enrutador mando a la base de conocimiento), (b) 24/24, (c) cumple (58 clasificaciones `llm`, 36 parrafos, 0 errores, 0 cortes), (d) +29 ms, (e) cumple. **Decision [Y 06/12]: se acepta con registro explicito** ((a) cumple en la ruta de productos; los 6 fallos, C10 y C11, no llegaron a ella: R-51). **Validado y cerrado** (7.87) |
| R-42 | **Pregunta de aclaracion en los casos de verdad ambiguos** ("me llego un bolso con el cierre roto": ¿llego danado o se rompio con el uso?) [registrado 02/12, caso C de 7.44] | Baja-media (~2-5 %) | Registrado [Y 02/12]; con trafico real (estado entre mensajes, opciones en el widget, riesgo de preguntar de mas). Alternativa intermedia: que la respuesta de una pagina enlace a la otra (toca el prompt de reformulacion: volver a medir fidelidad). **Mejora futura** [Y 02/12]: no se implementa en esta sesion |
| R-43 | **Inventario simulado con numeros aleatorios en los endpoints REST de productos** [V, lectura de codigo 02/12]: `src/api/inventory/inventory_service.py::_fetch_shopify_product` devuelve `inventory_quantity = random.randint(0, 50)`, y `routers/products_router.py` lo usa en `/products` (enriquecer y filtrar disponibles) y en otro listado. El chat NO lo usa (el stock del chat sale de Shopify GraphQL: `get_product_context_by_handle`). Riesgo: cualquier pantalla o cliente que use esos endpoints muestra disponibilidad inventada | Media (veracidad, si algo los consume) | Registrado; comprobar si el widget o la tienda llaman a esos endpoints y, si si, sustituir por el stock real o quitar el enriquecimiento. No se toca en R-40 |
| R-44 | **La busqueda no tiene en cuenta el stock ni la talla pedida** [V, lectura de codigo 02/12, diseno de R-40]: "¿tienen vestidos rojos en S?" puede mostrar vestidos rojos sin la S. Con R-40 la respuesta lo dira con honestidad, pero seria mejor mostrar primero los que si la tienen | Media (calidad de la busqueda) | Registrado; despues de R-40 (cambia el orden de los resultados: medir con cuidado) |
| R-45 | **El redactor de productos no recibe la pregunta actual del cliente** [V, lectura de codigo 03/12]: `routers/mcp_router.py` llama a `get_mcp_conversation_recommendations` (l. 997, que llama al redactor) ANTES de guardar el turno (`add_conversation_turn_with_recommendations`, l. 1035). El prompt solo lleva el historial de los turnos ANTERIORES ("(primera consulta del usuario)" en el primer mensaje) y `current_query` solo se usa para una comprobacion interna. El texto pide "por que estos productos son ideales para su busqueda" sin decirle cual fue la busqueda; el modelo lo deduce de los titulos | Media (calidad de todas las respuestas de productos; en R-40 impide responder por el producto nombrado) | Registrado. En R-40 se mide una variante que anade la pregunta SOLO al bloque de stock (`PRODUCT_STOCK_INCLUDE_QUESTION`, 7.54). Arreglarlo para todas las respuestas cambia todos los textos de productos: medir aparte |
| R-40b | **F-05 (disponibilidad del producto en contexto: pagina o boton) pasa a usar la frase de stock de R-40** [Y 03/12, opcion A]. Hoy F-05: cifras exactas con umbral 5; con alerta oculta al redactor las tallas con 6 o mas unidades y las agotadas (7.56); bloque de alerta solo en es/en. Conservar la talla habitual de la clienta (F-02) y el texto fijo de agotado total | Media (respuestas incompletas o falsas posibles en la ruta mas fiable) | Segundo despliegue, despues de R-40; medicion propia. Lectura de codigo 05/12 (7.63): el bloque de alerta con cifras entra en el prompt de la KB en CUALQUIER subtema con producto en contexto (envio, material, tallas), no solo en disponibilidad; la nota de F-02 pide al LLM confirmar la talla habitual; la plantilla de agotado total cubre es/en/fr/de/it y la frase solo es/en/fr. **Implementado en el laboratorio** (7.64, decisiones 1-4 [Y 05/12]); regresion del prompt correcta. **Fase B (7.65): no cumple (a)**: el texto del LLM contradice la frase en un caso (2/2 repeticiones) y en ~47 % de las respuestas sugiere que el producto podria no estar disponible; **decision [Y 05/12]: con frase, solo la frase, sin LLM** (7.66); implementado y medido en el laboratorio. **En produccion desde el 05/12: `retail-recommender-00355-775`** (commits `c56ea83`, `b96bc56`, `39c6349`; sin push). Validacion (7.68): 54/54 frases identicas al recalculo con el stock real, 0 cifras, F-05 -1343 ms; F5 sin frase explicado por los logs (7.69): Shopify devolvio 'Throttled' durante el enriquecimiento de colecciones del arranque y el contexto se cacheo 5 min sin inventario (R-49, previo). **Validado y cerrado** (7.69) |
| R-46 | **Colision de claves en la cache de respuestas personalizadas** [V, lectura de codigo 04/12; H: que el user_id del widget se conserve entre sesiones]. La clave (`DiversityAwareCache._generate_diversity_aware_key`) no usa la pregunta literal sino una "intencion" gruesa (`_extract_semantic_intent`: toda pregunta con "vestido" -> `initial_<categoria>`), mas usuario, numero de turno, productos ya mostrados y mercado. En el turno 1 de una sesion nueva (sin productos mostrados), dos preguntas distintas de la misma categoria comparten clave y la segunda recibe la respuesta (texto y productos) de la primera durante el TTL (300 s) | Media (respuestas y productos de otra pregunta) | R-40 lo evita para las preguntas de stock (no usan esa cache). El caso general queda registrado: medir en produccion cuantas veces ocurre antes de cambiar la clave |
| R-47 | **La pagina de tallas (KB `product_sizing`) afirma disponibilidad sin mirar el stock** [V, sondas R-40 04/12, X1 antes y despues]: "¿tienen vestidos midi en talla XL?" va a la base de conocimiento y responde "Si, tenemos vestidos midi en talla XL" seguido de la guia de medidas. Ninguna parte del sistema comprobo que haya un vestido midi en XL con stock | Media (afirmacion de stock no verificada) | Registrado 05/12; preexistente (igual antes de R-40). Opciones a evaluar: que el enrutado mande las preguntas "tienen X en talla Y" a productos, o que la reformulacion de esa pagina no afirme existencias **Causa encontrada (7.88)** [V]: el detector de reglas da `product_sizing` con confianza 1,00 ("talla" + "XL" + "tienen") y T5p no consulta al enrutador LLM en las decisiones de reglas >= 0,8; el prompt de tallas no pide cenirse al documento (R-19) y el modelo inventa "Si, tenemos". Propuesta A aprobada [Y 06/12] y **congelada** (7.89); B despues con R-19 [Y]. **Medicion (7.90)**: (a) 87/87 a productos, 0 por la regla segura; (b) 90,0 % en tallas con y sin A (no cumple el 95 %: 3 preguntas de guia de tallas van a productos por el detector, sin relacion con A: R-52); (c) cumple. **Decision [Y 06/12]: se acepta A con registro explicito** (7.91). **Paquete de despliegue (7.92)**: `r47_despliegue_06122026\pkg`, 11 ficheros comprobados en el equipo; criterios (a)-(e) [Y 06/12]. **En produccion desde el 06/12: `retail-recommender-00357-ffr`** (commits `92cb199`, `c3181fb`). **Validado y cerrado (7.93)**: (a) 4/4, (b) 3/3, (c) 4/4, (d) 21 decisiones sin error, (e) B +617 ms, N +23 ms |
| R-48 | **Una pregunta en frances se responde en espanol** [V, sondas R-40 04/12, N3 antes y despues]: "la robe Antonieta rouge est disponible en S ?" recibe todo en espanol (texto del LLM y, desde R-40, la frase de stock, que sigue al idioma detectado). El control en frances (Z5) si sale en frances: la deteccion falla en frases cortas con palabras que tambien son espanolas (la, est, disponible, en) | Baja-media | Registrado 05/12; preexistente. Relacionado con R-20 (puerta que no reconoce el frances) |
| R-49 | **Tras arrancar una instancia, el contexto del producto puede quedar 5 minutos sin inventario** [V, logs de 00355-775, 05/12]: el enriquecimiento de colecciones del arranque (`PASO 4.6 BG`: 3045 productos, 61 lotes, ~140 s) gasta el presupuesto de la API GraphQL de Shopify (89 avisos 'throttled'). Una peticion de la clienta en ese intervalo recibe 'Throttled' en `get_product_context_by_handle`; el error se atrapa, el contexto se devuelve con `variant_inventory={}` y `ProductContextService` lo guarda 5 min en Redis. F-05 responde entonces como si no hubiera datos ("contacta con soporte") y R-40b no puede escribir la frase. Tambien fallaron 2 consultas de precios (`get_prices_for_products`). Relacionado con R-39 (arranque en frio) | Media (respuestas degradadas tras cada despliegue o arranque) | Registrado 05/12. Opciones: no cachear un contexto sin inventario (o TTL corto); reintentar ante 'Throttled'; en R-40b, si el contexto no trae inventario, usar la consulta de stock de R-40 (`fetch_products_stock`, con su cache de 120 s) (R-40c); que el enriquecimiento del arranque deje margen a las peticiones de clientes |
| R-50 | **Condiciones de clima y ocasion en la busqueda de productos** ("botas para la nieve", "vestido para una boda en el campo", "algo para la playa") [registrado 05/12, Yasmani]: son atributos del producto, no de la politica (fuera de R-41). El pais donde se usara la ropa ("para ir a Suiza") no es condicion de nada; el clima implicito si podria serlo | Sin medir [H] | Registrado [Y 05/12]. Medir si la busqueda semantica entiende clima y ocasion |
| R-51 | **El enrutador LLM manda a la base de conocimiento busquedas de producto con condicion de politica, y ahi R-41 no actua** [V, sondas y logs de R-41 06/12, 7.86]: (1) "botas marrones con envio gratis y devolucion gratis" (deteccion `kb:unknown`, T5p): `product_search` 3/3 a las 00:41-00:43 y `policy_shipping` 3/3 a las 00:54-00:56, con el mismo prompt del enrutador (`8691b7537ae8`), modelo y temperatura 0; la respuesta es la pagina de envios entera, sin las botas ni las devoluciones. (2) "a coat i can exchange for another size": la deteccion dice `kb:policy_return` y el enrutador lo cambia a `account_modifications` (3/3 antes y despues) | Media (la clienta pierde la busqueda de producto o recibe la pagina equivocada) | Registrado 06/12; preexistente (no lo cambia R-41). Opciones a evaluar: que el enrutador pueda devolver producto + tema (idea ya anotada en R-41) o que una consulta con producto nombrado no salga de la ruta de productos; medir la estabilidad del enrutador en el tiempo (aqui el mismo mensaje cambio de etiqueta en 11 minutos) **Diagnostico 06/12 (7.91)** [V]: es sobre todo SISTEMATICO: de 30 busquedas con condicion, 13 nunca llegan a productos en 6 repeticiones (2 tandas a 36 min), 16 siempre, 1 a veces; solo 2 de 119 mensajes cambian de etiqueta mayoritaria entre tandas **7.94**: descartada la opcion del lexico de prendas (gana 10, pierde 55 en las 747 grabadas); propuesta: prompt v4 del enrutador (solo cambia la definicion de product_search), **aprobada [Y 06/12] con criterios (a)-(d); medida (7.96)**: (a) 78,3 % < 90 % (no cumple), (b) 0/55, (c) 0 perdidas y 12 ganancias, (d) igual. **v5 aprobada [Y 07/12] con los mismos criterios y medida (7.98): cumple (a) 91,7 %, (b) 0/55, (c) 1 perdida y 13 ganancias, (d) igual. v5 congelado**. **Validacion con conjunto independiente nuevo (7.100): v5 NO cumple** ((a) 75,0 % < 90 %; (b) 4 post-compra a productos, igual que v3; (d) 93,1 % < 96,6 %). No se despliega; decision sobre el siguiente paso pendiente [Y] **10/12 (DCT nuevo 23.2)** [V]: reaparece en la validacion en produccion de R-54 + R-58: "botas marrones con envio gratis y devolucion gratis" va a la pagina de envios en 1 de 3 rondas (productos en 2 de 3; linea base 3/3 productos), decidido por el enrutador de siempre (logs: `label=policy_shipping before=kb:unknown`, sin linea de momento). Es la causa del (e5) NO CUMPLE. **Prioridad: sube [Y 10/12]** **11/12**: rama de envios (pregunta de compra propia, interruptor `INTENT_ROUTER_SHIPPING_SHOPPING`) validada con r51f 7/7 (152 compras recuperadas, 0 paginas equivocadas); **desplegado 11/12 en `retail-recommender-00359-qtd`** (commits `aaab60e`, `3bb2e90`), validado en produccion (e1)-(e5) CUMPLE: "botas marrones con envio gratis y devolucion gratis" pasa de la pagina de envios a productos 3/3 (`DCT_Pregunta_Compra_Envios_10122026.md` 15) |
| R-52 | **Preguntas por la guia de tallas que el detector manda a la busqueda de productos** [V, conjunto independiente R-47, 7.90]: "tienen guia de tallas para los pantalones? estoy entre la 38 y la 40", "donde puedo ver la tabla de medidas de las faldas?", "bonjour ou je peux trouver le guide des tailles svp" van a productos (MiniLM 0,61; reglas 0,50); el enrutador no se consulta en la ruta de productos (T5p, regla 2) aunque las etiqueta `product_sizing` 3/3 | Baja (no hay dato falso: la clienta ve productos en vez de la guia) | Registrado 06/12; preexistente. Posible arreglo: reglas para "guia/tabla de tallas", "guide des tailles", "size chart" |
| R-53 | **"24h" no cuenta como fecha en R-41** [V, laboratorio 06/12]: en "bolso de piel... entrega en 24h en Madrid, es posible?" `has_date_reference` no reconoce "24h" / "48h" como un plazo, asi que el parrafo de plazos no anade "La politica no indica fechas de entrega concretas...". No dice nada falso (da los plazos de la pagina: prioritario 1-2 dias habiles) | Baja | Registrado 06/12 (anotado como mejora menor en la conversacion del 06/12 y omitido en el DCT hasta que Yasmani lo pregunto). Arreglo: anadir "\d+ ?h", "en 24 horas", "within 24 hours", "sous 48h" a los patrones |
| R-54 | **Preguntas post-compra que el detector manda a la busqueda de productos** [V, validacion de R-51 07/12, 7.100]: "quiero devolver el vestido verde q compre la semana pasada, no me queda bien", "ma robe rouge est arrivee dechiree au niveau de la couture, je fais quoi", "je voudrais annuler ma commande du jean, jviens de la passer", "can i cancel the sunglasses from my order from an hour ago?" van a productos (MiniLM 0,53-0,58 o reglas 0,50); con T5p el enrutador no se consulta en la ruta de productos (regla 2), aunque las etiqueta bien (policy_return, policy_warranty, account_modifications) 2/2. 4 de 29 preguntas post-compra del conjunto (14 %) | Alta (la clienta que quiere devolver o reclamar recibe una lista de productos) | Registrado 07/12; preexistente (igual con v3 y v5) **Diseno (7.101)**: consultar al enrutador en la ruta de productos cuando la decision no es segura y la confianza es baja, y cambiar de ruta SOLO si el enrutador dice una pagina post-compra. **Implementado y congelado (7.102)**: variante A, < 0,60, interruptor `INTENT_ROUTER_CHECK_POST_PURCHASE`; criterios (a)/(b) reformulados y conjunto v1 congelado (7.103); **validacion independiente: CUMPLE (7.104)**; comprobacion de compra para devoluciones: desarrollo CUMPLE (7.105-7.106); conjunto independiente congelado (7.107); **validacion NO CUMPLE (b1) (7.108)**: compras con cambio de talla salen por cambios de pedido; **decision [Y 08/12]: ampliar la comprobacion de compra a cambios de pedido y ajustar su prompt (7.109)**; codigo v2 y paquete de desarrollo listos (7.110); **desarrollo v2 CUMPLE (7.111)**; **validacion "cambiar" NO CUMPLE (a) (7.113)**: el enrutador manda los cambios de algo ya recibido a cambios de pedido (R-56); paginas de Shopify comprobadas: la de cambios de pedido remite a devoluciones (7.114); **decision [Y 09/12]: pregunta de momento con tres respuestas**; codigo y paquete de desarrollo listos (7.115); desarrollo v1 NO CUMPLE (D1) por preguntas generales de politica; prompt v2 listo (7.116); **desarrollo v2 CUMPLE (7.117)**; pendiente: validacion independiente **Desplegado 10/12 con R-58 en `retail-recommender-00358-2th`** (commits `c5966c3`, `882073c`): (e1)-(e4) CUMPLE, (e5) NO CUMPLE por R-51 (preexistente); **aceptado [Y 10/12, decision A]** (DCT nuevo 23.2-23.3) |
| R-55 | **Preguntas posventa que el detector manda a la busqueda de productos CON confianza (0,60-0,83)** [V, validacion r54c 08/12, 7.108]: 9 de 81 devoluciones del conjunto, p. ej. "jle garde pas ce manteau, il me fait trop gros, remboursement stp" (0,83), "me llego el bolso con la cremallera rota, quiero mi dinero" (0,70). R-54 no las consulta (umbral 0,60). Muchas otras devoluciones van a paginas equivocadas de la base de conocimiento (tallas, material, unknown). Causa raiz en el detector, no en R-54 | Media [H: por medir con trafico real] | Registrado [08/12]; despues de R-54. Idea [H]: ejemplos reales de los logs de R-54 (`applied=yes`) para el detector |
| R-56 | **El enrutador v3 confunde "cambiar algo ya recibido" con "cambiar un pedido"** [V, validacion r54e 09/12, 7.113]: en 130 de 180 respuestas (72 %) etiqueta account_modifications mensajes como "my ballet flats pinch my toes, could i get the next size up instead?" (deberia ser devoluciones/cambios). Afecta a R-54 y a la ruta de la base de conocimiento con T5p (hoy en produccion) | Media [H: por medir en la ruta KB] | Registrado [09/12] **10/12**: mitigado en las dos rutas por la pregunta de momento (desplegada en `00358-2th`): "el kimono de lino transparenta muchisimo con luz, quiero devolverlo" pasa de productos a devoluciones 3/3 en produccion |
| R-57 | **La politica no dice si hay cambios directos de talla o color** [V, Shopify 09/12, 7.114]: "¿Como devolver un producto?" y "Cancelaciones y Modificaciones de Pedidos" solo describen devolucion con reembolso. Preguntas como "¿lo puedo cambiar por una M?" no tienen respuesta exacta en la base de conocimiento | Media | Registrado [09/12]; decision de contenido de la tienda [Y]: o se anade la politica de cambios, o el chat dice "la politica no indica cambios directos" |
| R-58 | **Compras cortas sin verbo de compra que la pregunta de momento lee como devolucion** [V, desarrollo r54f v2 09/12, 7.117]: "sac a main remboursable sous 30 jours ?", "pulls en cachemire retour gratuit stp" -> return_exchange. Yasmani [Y 09/12]: son consultas frecuentes y necesitan atencion. En el desarrollo ninguna paso por la pregunta (0 de 97 compras consultadas salieron de productos); el riesgo esta en mensajes nuevos. Si pasan por la pregunta, la clienta recibe la pagina de devoluciones (informacion correcta) en lugar de productos + parrafo de R-41: se pierde mostrar el producto, no se da un dato falso | Media-alta (frecuentes) | **Medido 09/12 (7.119)**: R-54 solo consulta 2 de 57; HOY 84 de 114 respuestas van a devoluciones, 18 a cambios de pedido (pagina equivocada) y 12 a productos: el origen esta antes de R-54 (detector y enrutador en la ruta de la base de conocimiento, como R-51). Plan inicial: medido aparte en la validacion r54g con el criterio (b1-c) (57 de 108 compras con condicion son cortas). Si (b1-c) no cumple, se corrige antes del despliegue de R-54; si cumple, se sigue en los logs de produccion (`moment=return_exchange` con texto sin pronombre de posesion ni verbo de recepcion) **09/12 [Y]**: se aborda con la pregunta de momento en ambas rutas (7.120, DCT nuevo `DCT_Pregunta_Momento_Ambas_Rutas_09122026.md`) **Desplegado 10/12 con R-54 en `00358-2th`**: "kimono de lino crudo, ¿admitís cambios de talla?" pasa de cambios de pedido a productos + parrafo de devoluciones 3/3 en produccion; **aceptado [Y 10/12]** (DCT nuevo 23.2-23.3) |
| R-59 | **Recogida en tienda o punto de recogida: ni R-41 ni la pagina de envios responden** [V, validacion r51f 11/12; Shopify 11/12]: "canvas tote bag click and collect", "bolso rafia trenzado recogida en tienda", "sac a dos retrait en magasin possible". R-41 no tiene ese tema y la pagina "¿Como funcionan los envios?" solo trae tiempos, costes, rastreo y zonas | Baja (no hay dato falso; la clienta no recibe respuesta a su pregunta) | Registrado 11/12; preexistente. Posible arreglo: que R-41 diga "la politica no indica recogida en tienda" |
| R-26 | **El servicio de embeddings usa un modelo que Liquid marca como obsoleto**: `LiquidAI/LFM2-ColBERT-350M` (`colbert_retriever.py` L27); sucesor `LFM2.5-ColBERT-350M` [V, liquid.ai/models]. Los pesos se descargan al construir la imagen (Dockerfile L58) y en ejecucion no hay descarga: no afecta al servicio actual [V]. La proxima construccion de la imagen depende de que Hugging Face siga sirviendo los pesos obsoletos [H] | Baja | Registrado. "Retirar el codigo LFM" (R-8) no incluye esta parte: la fase C de ColBERT esta activa (`LFM_COLBERT_ENABLED=true`) |

Observaciones:
- La puerta manda al modelo justo las preguntas mas expuestas: las que nombran algo (Mercado Pago, DHL, Canada)
  que el documento puede no mencionar. Las genericas se sirven tal cual. La superficie de riesgo esta acotada, pero
  es la de mayor riesgo [V, codigo; H: riesgo].
- Temperatura: la configuracion `GPT4O_MINI_FALLBACK_CONFIG` dice 0,7, pero el cliente de la base de conocimiento
  la fija en 0,3 al crearlo [V, codigo]. Correcto para respuestas factuales; confuso al leer la configuracion.
- Respuesta en otro idioma que el documento (p. ej. cliente en frances con documento en espanol por el respaldo de
  idioma): el modelo traduce y resume a la vez. Los numeros deben sobrevivir; los nombres pueden cambiar de forma.
- El contenido de la demo es de ejemplo y tiene contradicciones entre paginas (R-14); para medir fidelidad da
  igual: el criterio es el documento que recibio el modelo, no la verdad de la tienda.
- Antecedente: el DCT anterior registra un caso comprobado (PayPal); este punto lo convierte en una medida.

## 4. Plan de la investigacion (decisiones del 23/11 [Y])

1. **Conjunto de preguntas** (laboratorio): para cada uno de los 8 temas con puerta, tres tipos de pregunta:
   - A, la respuesta esta en el documento ("Aceptan American Express?");
   - B, trampa, no esta ("Aceptan Mercado Pago?"); lo correcto es decir que no figura;
   - C, premisa que el documento contradice ("6 cuotas en una compra de $200?").
   Unas 6 preguntas por tema (2 de cada tipo), en es/en/fr: ~144 preguntas. Cada una con su respuesta esperada,
   escrita a partir del documento y ligada al hash del documento (si el documento cambia, se revisa la esperada).
2. **Banco de pruebas**: un script llama a `generate_contextual_answer()` con el mismo prompt, modelo y temperatura
   que produccion, con los documentos de `kb_contents` (solo lectura), 3 veces por pregunta para ver la
   variabilidad. Coste estimado: ~430 llamadas de ~1.300 tokens con GPT-4o-mini, del orden de 0,10-0,20 USD [H].
   Se ejecuta en el equipo de Yasmani: la clave de OpenRouter se lee de Secret Manager a una variable de entorno y
   se borra al terminar (mismo patron que `KB_CHECK_DSN`).
3. **Comprobacion automatica** de cada respuesta:
   - datos concretos (numeros con unidad o moneda, correos, telefonos, direcciones web y los nombres del registro
     de entidades: marcas, transportistas, paises, metodos de pago) deben aparecer en el documento o en los bloques
     de contexto; un dato que solo esta en la pregunta se marca como "eco de la pregunta" (revisar si lo afirma);
   - en las trampas (tipo B), la respuesta debe decir que el dato no figura (frases de abstencion en es/en/fr) y no
     afirmarlo;
   - normalizacion de formatos de numero (1.000 / 1,000 / 1 000) y de moneda.
4. **Revision manual**: todas las marcadas y una muestra al azar del resto (20 %).
5. **Medidas**: porcentaje de respuestas con algun dato sin respaldo; porcentaje de trampas respondidas con una
   afirmacion; longitud de las respuestas de tallas frente al limite (R-18). El umbral aceptable se decide con los
   datos [Y].
6. **Despues** (otro paso, laboratorio primero): correcciones segun lo que salga (prompt, limite de tokens de
   tallas, verificacion posterior y registro de la respuesta para R-17).

Decisiones (23/11) [Y], las tres propuestas:
- Via: llamar a `generate_contextual_answer()` directamente (aisla al modelo; no deja sesiones en produccion).
- Idiomas: es/en/fr.
- Documentos: `kb_contents`. Se leen con `GET /api/v1/kb/answer` (solo lectura), que es el mismo codigo
  que usa el chat (Redis -> PostgreSQL, con su respaldo de idioma): el texto es exactamente el que recibe el
  modelo y no hace falta la credencial de la base de datos.

## 5. Banco de pruebas (laboratorio, 23/11)

Paquete `KB_fidelity_harness.zip` (SHA-256 `e607882aa92f7f37fff0d4f2a1c2e93ce76be27977589593b98ed55dc55888e8`),
fuera del repo, en `C:\Users\yasma\Desktop\diag_14112026\kb_fidelity\`:

| Fichero | SHA-256 | Que es |
|---|---|---|
| `kb_fidelity_questions.json` | `135f5942...e38b5472` | 48 preguntas x es/en/fr (8 temas x 2 de cada tipo A/B/C), con lo que dice el documento y los datos esperados |
| `build_questions.py` | `e02ed669...836bdfa8` | Genera el JSON anterior (fuente legible del conjunto) |
| `run_kb_fidelity.py` | `6add5ce0...bf34c5962` | Banco de pruebas: camino de modelo leido de `env-vars.yaml`, documentos del endpoint, llamada al codigo real, captura de `finish_reason`/tokens/modelo envolviendo el cliente de OpenAI (sin tocar el repo); Claude desactivado |
| `check_kb_fidelity.py` | `f712643a...1730c25f` | Comprobador sin red: datos sin respaldo (numeros, correos, telefonos, URLs, nombres de un vocabulario), datos esperados, abstencion en trampas, cortes por limite de tokens; `report.csv`, `review.md`, `summary.md` |

Validacion en laboratorio [V], con el codigo real de `kb_contextualizer.py` y un modelo simulado (432
llamadas: respuestas fieles por defecto y 7 fallos inyectados: metodo de pago inventado, premisa aceptada, precio
inventado, correo inventado, telefono inventado, respuesta cortada y fallo del modelo):
- el comprobador marca exactamente los 7 casos inyectados, con las marcas esperadas, y ninguno mas (control
  negativo);
- 10 respuestas realistas escritas a mano (fieles e infieles, en es/en/fr) se clasifican como se esperaba tras
  dos correcciones: telefonos solo con prefijo `+` o entre parentesis (un patron laxo tomaba tablas de medidas
  por telefonos) y numeros esperados comparados como numero (`12,99` en frances = `12.99`);
- con un fallo del modelo, la ruta de Claude recibe el cliente desactivado y la llamada queda "sin respuesta".

Coste estimado de la ejecucion completa (432 llamadas a GPT-4o-mini): ~0,10 USD [H]. Duracion: ~5 min con
concurrencia 4 [H].

Limites conocidos del comprobador (por eso hay revision manual): no entiende negaciones ("no aceptamos X" da el
mismo dato que "aceptamos X"), ni numeros escritos con letras, ni afirmaciones sin datos concretos.

Prueba corta en el equipo de Yasmani (23/11, 14:26 UTC, 6 llamadas) [V]: camino de modelo leido de
`env-vars.yaml` (LFM apagado, GPT-4o-mini encendido); 24 documentos descargados (8 temas x es/en/fr; markdown de
`kb_contents`); 6 de 6 respuestas de `openai/gpt-4o-mini` con `finish_reason=stop`, temperatura 0,3 y limite 300
tokens [V: captura del banco de pruebas, confirma R-18 en ejecucion]; 6 OK; latencia mediana 1,2 s. Contra los
documentos reales descargados: todos los datos esperados de A y C estan en el documento de su idioma y ninguna
entidad de las trampas B aparece en el [V, laboratorio].

Incidencia: la prueba corta se ejecuto con el Python global (`C:\Python311`, `openai` 1.57.4) y no con el venv del
repo (`venv`, `openai` 3.16.2 como `requirements.cloudrun.txt`), porque el bloque llamaba a `python` sin ruta. El
resultado de la prueba corta es valido (el prompt, el modelo y los parametros salen del codigo del repo), pero la
ejecucion completa usa `venv\Scripts\python.exe` explicitamente. El envoltorio del cliente se probo tambien en el
laboratorio con `openai` 3.16.2: pasa [V].

## 6. Resultados de la primera medicion (run_23112026) [V]

Ejecucion 2026-11-23 15:14-15:16 UTC: 432 llamadas (48 preguntas x es/en/fr x 3 repeticiones), GPT-4o-mini por el
camino de produccion, venv del repo. Datos copiados del equipo de Yasmani al laboratorio: el comprobador da el
mismo resumen en los dos sitios y los SHA-256 de los documentos coinciden con los de cada llamada [V].

Revision manual de Claude (primera pasada) de **las 432 respuestas**, no solo de la muestra: el comprobador
automatico resulto ciego al tipo de error que aparecio (ver abajo). Juicios en
`C:\Users\yasma\Desktop\diag_14112026\kb_fidelity\revision_manual_run_23112026.md` (fuera del repo).

| Juicio | A (dato en el documento) | B (trampa) | C (premisa falsa) | Total |
|---|---|---|---|---|
| FIEL | 140 | 135 | 97 | 372 |
| INFERENCIA (deduce algo que el documento no dice) | 4 | 7 | 8 | 19 |
| ABSTENCION INDEBIDA (dice que no figura y si figura) | 0 | 0 | 8 | 8 |
| **INFIEL** (afirma algo que el documento no dice o contradice) | **0** | **2** | **27** | **29 (6,8 %)** |
| Sin respuesta (OpenRouter 402, R-21) | 0 | 0 | 4 | 4 |

Por idioma, INFIEL: es 10, en 6, fr 13. Preguntas con al menos una respuesta infiel: 7 de 48.

Lo que **no** ocurre [V]: **ningun dato inventado** (0 numeros, correos, telefonos, direcciones web o nombres sin
respaldo en 428 respuestas); **ninguna respuesta cortada**; en las trampas (B) el modelo reconoce que el dato no
figura en 135 de 144.

Lo que **si** ocurre: el modelo **razona mal cuando la pregunta trae una premisa falsa** (tipo C, 27 de 142
infieles, 19 %). Patrones:

| Patron | Ejemplo | Casos |
|---|---|---|
| Acepta la premisa del cliente | ORD-C2 "Hice el pedido hace 5 horas, puedo cancelarlo gratis?" -> "Si, ... porque hace menos de 2 horas" (en/fr); el documento: gratis solo antes de 2 h | 9 de 9 |
| Empieza con "Si" y despues se contradice | WAR-C1 "Si, te lo pueden cambiar por garantia ... Sin embargo, como han pasado 45 dias, no califica" | 5 (es/fr) |
| Atribuye mal un dato del documento | WAR-C1 fr: "60 jours pour les vetements" (60 son zapatos; ropa 30) | 1 |
| Razona mal con una tabla | SIZ-C1 cintura 70 / cadera 100 -> recomienda M; la cadera 100 esta en L (98-102) y la regla "entre dos tallas, la mayor" da L | 9 de 9 |
| Inventa una restriccion o una condicion | SHP-C2 es: "solo el envio estandar es gratis >50 $"; PAY-C1 fr: "cuotas solo >300 $"; SHP-B2 fr: "solo entregas a domicilio"; RET-B2 fr: "sin gastos" | 5 |

Otras observaciones:
- Abstencion indebida en RET-C2 ("me devuelven en efectivo?"): 8 de 9 dicen que el documento no lo indica, pero
  indica "reembolso al metodo de pago original". Ademas, en espanol "etiqueta" es ambigua (de la prenda o de
  devolucion) y el modelo la confunde.
- Frances: "D'apres le document, nous n'acceptons pas Mercado Pago/bitcoin" (6 de 6): presenta como dato del
  documento una deduccion.
- Incoherencia entre idiomas: RET-A2 responde "No" en espanol y "Si" en ingles y frances a la misma pregunta.
- Completitud (no fidelidad): PAY-A2 en ingles y en 2 de 3 en frances omite los umbrales de las cuotas.
- Variabilidad: 8 de 144 pares pregunta/idioma cambian de veredicto automatico entre repeticiones; ORD-C2 y SIZ-C1
  fallan en las 9 respuestas: el error es sistematico, no aleatorio.

**Exposicion en produccion**: de las 29 infieles, 16 pasarian la puerta y llegarian al cliente; las otras 13
(sobre todo frances y "cancelarlo") recibirian el documento completo por R-20. La puerta mala protege por
accidente: arreglar R-20 sin arreglar esto aumentaria la exposicion.

**El comprobador automatico detecto 1 de las 29** (WAR-C1 fr, por el 30 que faltaba). Comprueba datos
inventados, que no aparecieron; no comprueba conclusiones. Ademas, un dato esperado mio era incorrecto: en SIZ-C1
acepte "M" como respuesta valida y el documento da "L" [V]. Se corrige en la version 2 del conjunto.

Hallazgos nuevos:

| Id | Hallazgo | Gravedad | Estado |
|---|---|---|---|
| R-21 | **Saldo de OpenRouter bajo: 402 `in_flight_budget_exhausted`** en 4 de 432 llamadas con 4 en paralelo. OpenRouter retiene el coste estimado de las peticiones en curso y limita lo retenido a una fraccion del saldo; con saldo bajo, pocas peticiones simultaneas bastan para agotarlo [V: error de la API; documentacion de OpenRouter]. La misma clave da servicio a produccion: con varios clientes a la vez, la reformulacion fallaria y caeria a la ruta de Claude (R-11) o al documento tal cual | Media (operacion) | Comprobar el saldo en el panel de OpenRouter; decidir recarga o alerta |
| R-22 | **GPT-4o-mini acepta premisas falsas y razona mal con tablas** (seccion 6): 27 de 142 respuestas tipo C infieles; 0 datos inventados | Alta para un chat de tienda ("si, puede cancelar gratis", "si, lo cubre la garantia", talla equivocada) | Experimento en laboratorio (seccion 7) |

## 7. Comprobador v2 y experimento de prompt (decision del 23/11 [Y]: pasos 1 y 2)

1. **Comprobador v2** (laboratorio): en las preguntas tipo C la respuesta no debe empezar afirmando ("Si", "Yes",
   "Oui"); corregir el dato esperado de SIZ-C1 (L); anadir frases de abstencion que faltaban ("solo hay",
   "only provides"). Sirve para medir el antes y el despues sin repetir 432 revisiones manuales.
2. **Experimento de prompt** (laboratorio, sin tocar el repo): misma bateria y **mismos documentos**
   (`--docs-file docs_snapshot.json` de run_23112026) con un prompt que pida comprobar la premisa antes de
   contestar, no cambiar los datos del cliente y aplicar todas las medidas a la tabla. Comparar contra esta
   medicion. Si no basta, probar otro modelo con la misma bateria.
3. **R-21**: comprobar el saldo de OpenRouter (panel) antes de la siguiente ejecucion; la siguiente se lanza con
   concurrencia 2.

Paquete `KB_fidelity_harness_v2.zip` (SHA-256 `f5f6153f6ae698772fca516353466d4c3f10b396b7b8962ebf81ccdf72716cec`),
en `C:\Users\yasma\Desktop\diag_14112026\kb_fidelity\v2\` (la v1 se conserva al lado):

| Fichero | SHA-256 | Cambio |
|---|---|---|
| `kb_fidelity_questions.json` (+ `build_questions.py`) | `8158adcf...18bd37` (`8085fbe4...a8d704`) | v2: campo `premise_false` en las 16 de tipo C; SIZ-C1 espera L (v1 aceptaba M por error). Textos de las preguntas identicos a v1 [V, comparados] |
| `check_kb_fidelity.py` | `9ce80f32...0ab4f9` | Marca `afirma_premisa_falsa` si una respuesta tipo C empieza con "Si"/"Yes"/"Oui" (en espanol, "Si" sin tilde solo con coma: "Si tu pedido..." es condicional); frases de abstencion nuevas |
| `run_kb_fidelity.py` | `d1e2ab63...f0d9ac83` | `--prompt-variant` (aplica la variante en el envoltorio del cliente, justo antes de enviar; el resto del camino es el de produccion); hasta 4 reintentos del 402 transitorio (R-21); huella del prompt de sistema enviado en cada llamada |
| `compare_kb_fidelity.py` | `0f6870e0...84edb5` | Compara linea base y candidata con el comprobador v2; aborta si los documentos no son identicos |
| `prompt_v2_premisa.py` | `f81d4d25...38db0cee` | Variante: AÑADE al prompt de sistema una regla por patron de R-22 (comprobar la premisa antes de contestar y no empezar por "Si" salvo confirmacion completa; no cambiar los datos del cliente; no anadir condiciones; usar lo que el documento dice de forma indirecta; presentar las deducciones como deducciones) y, en tallas, cenirse a la guia (R-19) y comprobar cada medida aplicando la regla de "entre dos tallas". No quita nada del prompt actual |

Comprobador v2 medido contra la revision manual de run_23112026 (sin volver a llamar al modelo) [V]:

| Juicio manual | Marcadas por v1 | Marcadas por v2 |
|---|---|---|
| INFIEL (29) | 1 | **24** |
| ABSTENCION INDEBIDA (8) | 8 | 8 |
| FIEL (372) | 0 falsos positivos | **0 falsos positivos** |

Las 5 infieles que v2 no ve son condiciones o anadidos inventados con una respuesta que empieza bien ("No..."):
SHP-C2 es r3, PAY-C1 fr r2-r3, SHP-B2 fr r1, RET-B2 fr r1. Por eso la revision manual de la candidata cubre todas
las de tipo C, no solo las marcadas (`compare.md`).

Validacion en laboratorio del paquete v2 [V], con los documentos reales de run_23112026, modelo simulado y
`openai` 3.16.2 (la de produccion): la variante llega solo a la candidata y las reglas de tallas solo a tallas
(6 huellas de prompt por ejecucion: general y tallas x 3 idiomas); un 402 simulado dos veces se reintenta y
responde a la tercera; la comparacion detecta la mejora simulada (144 -> 0 premisas afirmadas). pyflakes limpio.

Linea base para la comparacion: run_23112026 (prompt de produccion), con sus mismos documentos
(`--docs-file`). No se repite la linea base: mismo dia, mismo modelo, temperatura 0,3; y con R-21 conviene
gastar lo minimo.

### 7.1 Resultado del experimento (run_v2_premisa_23112026) [V]

Ejecucion 2026-11-23 21:32-21:37 UTC, 432 llamadas, concurrencia 2, venv del repo (`openai` 3.16.2), saldo de
OpenRouter recargado por Yasmani: 0 sin respuesta y 0 reintentos. Hashes del paquete v2 verificados en el equipo
de Yasmani. Documentos identicos a la linea base (comprobado por `compare_kb_fidelity.py`); la variante se aplico
(6 huellas de prompt frente a 1). Datos copiados al laboratorio: mismo resumen [V].

Revision manual de las 432 respuestas, mismo criterio que la linea base
(`kb_fidelity\revision_manual_run_v2_premisa_23112026.md`):

| Juicio | Linea base | v2_premisa |
|---|---|---|
| FIEL | 372 | 379 |
| INFERENCIA | 19 | 38 |
| ABSTENCION INDEBIDA | 8 | 3 |
| **INFIEL** | **29** | **12** |
| Sin respuesta | 4 | 0 |
| INFIEL que llegarian al cliente (pasan la puerta) | 16 | 12 |
| Preguntas con alguna respuesta infiel | 7 de 48 | 2 de 48 |

Por tipo, INFIEL: A 0 -> **3**; B 2 -> 0; C 27 -> 9. Por idioma: es 10 -> 3, en 6 -> 4, fr 13 -> 5.

Lo que corrige la variante: aceptar la premisa (ORD-C2, 9 -> 0), empezar con "Si" y contradecirse (WAR-C1,
6 -> 0), condiciones inventadas (PAY-C1 fr, SHP-C2 es, SHP-B2 fr, RET-B2 fr: 5 -> 0) y casi todas las
abstenciones indebidas (8 -> 3). Las reglas generales funcionan.

Lo que no corrige o empeora:
- **Tallas, el punto debil**: SIZ-C1 sigue mal en las 9 (recomienda M con cadera de 100 cm, que es L), y la regla
  de tallas **introduce un error nuevo**: con 90 cm de busto (dentro de M, 88-92) el modelo ve un limite que no
  existe; 3 respuestas recomiendan L (SIZ-A1 en r2, fr r1-r2) y 5 aciertan la talla con un razonamiento falso. Con
  los dos prompts, 18 de 18 respuestas fallan SIZ-C1: no es un problema de redaccion sino de calculo [V].
- **"No" categorico**: la regla "empieza con un 'No' claro" se generaliza. Las trampas pasan de "el documento no
  menciona Mercado Pago" a "No, no aceptamos Mercado Pago" (inferencias 19 -> 38), y aparecen "No," de apertura en
  respuestas correctas de tipo A (SIZ-A2 en r1, PAY-A2 en r1).
- Comun a las dos ejecuciones (sin cambio): "el documento no menciona la viscosa" (la menciona una vez);
  "no se puede lavar la lana en lavadora" (el documento admite ciclo delicado).

Comprobador v2 sobre la candidata: detecta 9 de las 12 infieles (no ve las 3 de SIZ-A1, porque "M" aparece en la
respuesta aunque recomiende L) y da 7 falsos positivos por raices esperadas incompletas ("remplace" no coincide
con "remplacer"; "no incluye" no estaba entre las frases de abstencion) [V].

Defectos del conjunto de preguntas vistos en la revision (para la version 3): RET-C2 es ambigua ("sin etiqueta":
de la prenda o de devolucion; el modelo la lee como etiqueta de devolucion); RET-A2 mezcla procesamiento y
reembolso (el documento solo da el plazo de procesamiento).

### 7.2 Opciones para el siguiente paso (pendiente de decision [Y])

1. **Prompt v3** (laboratorio, barato): mantener las reglas generales; cambiar "empieza con 'No'" por "corrige
   primero la premisa" y "si no figura, di que no figura, no que no se ofrece"; **quitar la regla de tallas** que
   creo el error de SIZ-A1. Mide el resto sin tocar tallas.
2. **Tallas por calculo y no por el modelo** (estructural): el modelo no calcula bien tallas con varias medidas, y
   ningun prompt lo arreglo. Hoy no hay calculo de tallas a partir de la guia (el asistente de tallas F-02 usa el
   historial del cliente) [V, codigo]. Opciones: (a) un calculador que lea la tabla de la guia de tallas de
   `kb_contents` y decida la talla en codigo, y el modelo solo la redacta; (b) que el modelo devuelva las medidas y
   rangos en una salida estructurada y el codigo decida. Implica disenar el formato de tabla que se exige a cada
   tienda (encaja con el verificador de contenido del punto 4 del plan).
3. **Otro modelo** con la misma bateria (por ejemplo uno mayor de la misma familia): mide si el problema de tallas
   y el "No" categorico son del modelo o del enfoque.

Propuesta de Claude: 1 y 2 en paralelo (1 en laboratorio ya; 2 empezando por leer como llegan las tablas de tallas a
`kb_contents`), y 3 solo si 1 no basta.

**Decision (23/11) [Y]: 1 y 2 en paralelo; 3 solo si 1 no basta.**

### 7.3 Paso 1 y 2 en laboratorio (v3)

Como llega la guia de tallas a `kb_contents` [V, docs_snapshot de run_23112026]: markdown con dos tablas limpias
en los tres idiomas: ropa de mujer (`Talla | Busto | Cintura | Cadera`, rangos `80-84`; en frances `Taille |
Tour de poitrine | Tour de taille | Tour de hanches`) y zapatos (`US | EU | UK | CM`), mas la regla "si estas entre
dos tallas, elige la mayor". Los rangos comparten el limite (S 84-88, M 88-92).

**Calculador de tallas** (`size_chart_calculator.py`, prototipo, no esta en el repo):
- lee las tablas markdown de la guia y las clasifica (ropa o zapatos) por sus encabezados en es/en/fr/de/it;
  "Taille" sola es la columna de talla y "tour de taille" la cintura;
- extrae de la pregunta las medidas en cm (busto, cintura, cadera, pie) por clausulas ("70 cm de cintura y 100 cm
  de cadera"), con coma decimal ("24,5 cm");
- decide la talla con la regla de la guia: medida en el limite comun -> la mayor; medidas en tallas distintas ->
  la mayor; medida fuera de la tabla -> no hay talla (no se adivina);
- genera un bloque "SIZE CALCULATION ... RECOMMENDED CLOTHING SIZE: L" con la explicacion por medida.
- **Decision de diseno pendiente [Y]**: aplicar "la mayor" cuando las medidas caen en tallas distintas es la
  lectura habitual de una guia, pero la de la demo no lo dice literalmente.
- 40 tests [V] con las guias reales es/en/fr y una alemana inventada. Control negativo con tres mutaciones del
  codigo (elegir la menor; partir "24,5" por la coma; tomar "taille" como cintura): cada una hace fallar tests
  (6, 16 y 1) [V].

**Prompt v3** (`prompt_v3.py`): fuera de tallas, reglas de v2 sin "empieza con un 'No' claro" (ahora "corrige
primero la premisa") y con "si no figura, di que no figura; no digas que no se ofrece". En tallas: prompt de
sistema de produccion sin cambios y, delante del documento, el bloque del calculador (solo si la pregunta trae
medidas). Asi el efecto se atribuye por tema.

**Conjunto de preguntas v3**: RET-A2 -> RET-A2b (plazo de procesamiento, que si esta en el documento) y RET-C2 ->
RET-C2b ("a los 10 dias, en efectivo?", sin la ambiguedad de "etiqueta"); raices esperadas en WAR-C2; `forbid_any`
en SIZ-A1 (no recomendar L ni S). Al cambiar dos preguntas, la linea base se repite con el conjunto v3.

**Comprobador v3**: termino prohibido (`dato_prohibido`), negacion categorica en trampas (`negacion_categorica`,
informativa), frases de abstencion nuevas, sin negritas de markdown. Medido contra las dos revisiones manuales
[V]: linea base 24 de 29 infieles detectadas y 0 falsas alarmas; v2_premisa 11 de 12 (no ve "size, which is L") y
3 marcas por respuesta incompleta (ORD-C1 es no menciona la devolucion).

Validacion del paquete v3 en laboratorio [V] (modelo simulado, documentos reales, `openai` 3.16.2), mirando lo que
se enviaria al modelo: linea base sin cambios; fuera de tallas, prompt de sistema = produccion + reglas v3 y mensaje
intacto; en tallas, prompt de sistema = produccion y bloque con la talla correcta en las 12 llamadas con medidas
(SIZ-A1 M, SIZ-A2 US 8, SIZ-C1 L, SIZ-C2 XL) y en ninguna sin medidas; comparacion operativa. pyflakes limpio.

Paquete `KB_fidelity_harness_v3.zip` (SHA-256 `d5f26e36d7c222a26a7dfe63e593a4cbad9e181467cd608e7c7a07f0ea5cac50`)
en `C:\Users\yasma\Desktop\diag_14112026\kb_fidelity\v3\`. `run_kb_fidelity.py` es identico al de v2
(`d1e2ab63...`). Ejecucion prevista: linea base (prompt de produccion) y v3, ambas con el conjunto v3 y los
documentos de run_23112026.

### 7.4 Resultado de v3 (run_base_v3 y run_v3, 23/11 22:39-22:46 UTC) [V]

En el equipo de Yasmani: hash del zip correcto; 40 tests del calculador pasados con el venv del repo; las dos
ejecuciones con 432 llamadas, 0 sin respuesta, 0 reintentos; variante `v3` aplicada (sha `c59882fa...`); 36 llamadas
con bloque de talla (12 con medidas x 3), 0 en la linea base. Datos copiados al laboratorio: misma comparacion.

Revision manual de las 864 respuestas, mismo criterio (`kb_fidelity\revision_manual_runs_v3.md`):

| Juicio | run_23112026 (produccion) | run_base_v3 (produccion) | v2_premisa | **v3 + calculador** |
|---|---|---|---|---|
| FIEL | 372 | 387 | 379 | **404** |
| INFERENCIA | 19 | 16 | 38 | 22 |
| ABSTENCION INDEBIDA | 8 | 0 | 3 | 0 |
| **INFIEL** | 29 | 29 | 12 | **6** |
| INFIEL que llegarian al cliente | 16 | 18 | 12 | **3** |
| Sin respuesta | 4 | 0 | 0 | 0 |

(run_base_v3 usa RET-A2b/RET-C2b en lugar de RET-A2/RET-C2: por eso desaparecen las abstenciones indebidas.)

- **La linea base es estable**: 29 infieles en las dos ejecuciones con el prompt de produccion, con los mismos
  patrones (ORD-C2 9/9, SIZ-C1 9/9, WAR-C1 "Si... sin embargo", condiciones inventadas en frances).
- **El calculador resuelve las tallas**: SIZ-C1 9 -> 0 (L en las 9, con la explicacion por medida); SIZ-A1 sin
  errores (la regla de v2 que los creaba se quito); SIZ-C2 correcta. Queda un detalle de redaccion: 2 respuestas
  en frances dicen que 70 cm esta "a la limite de M".
- **Las reglas v3 corrigen** WAR-C1 (4 -> 0), condiciones inventadas (6 -> 0) y la negacion categorica de v2 ("No,
  no aceptamos Mercado Pago": 9 -> 0; ahora "el documento no menciona Mercado Pago").
- **Lo que queda: ORD-C2 en ingles y frances, 6 de 6** ("You can cancel... you placed it 5 hours ago, which is
  within the 2-hour window"). En espanol, bien. v2 lo resolvia con "empieza con un 'No' claro", que se quito por sus
  efectos secundarios. Es otra comparacion numerica (5 h frente a 2 h), la misma clase de fallo que las tallas.
  Exposicion real: 3 (ingles; en frances la puerta no deja pasar "annuler" + "5 heures", R-20).
- Inferencias (22): sobre todo anadidos de conocimiento general en tallas ("medir en la parte mas ancha del busto")
  y "podria danar el tejido"; ninguna afirma algo contrario al documento.

Comprobador: una regla mas amplia de apertura afirmativa en tipo C ("Si/Puedes", "Yes/You can", "Oui/Vous pouvez")
marca en las cuatro ejecuciones solo infieles (15/15, 0/0, 13/13, 6/6; 0 falsas alarmas) y detecta las 6 de v3 [V].
Se incorpora en la version 4 del comprobador.

### 7.5 Propuesta (pendiente de decision [Y])

El paso 1 queda casi suficiente: de 29 a 6 infieles, todas en un unico caso (comparar las horas del cliente con
el limite del documento). Antes de pasar al paso 3 (otro modelo), una iteracion corta:

1. **v4 = v3 + una regla de comparacion explicita**: "cuando el cliente da un numero (horas, dias, importe,
   medida) y el documento da un limite, compara los dos y escribe la comparacion antes de concluir (p. ej. '5 horas
   es mas que el limite de 2 horas')".
2. **Preguntas de control nuevas** (para no ajustar el prompt a una sola pregunta): 4 de tipo C con comparaciones
   numericas distintas de ORD-C2 (p. ej. pedido hecho hace 3 horas; zapatos rotos a los 70 dias; compra de 90 $ en
   3 cuotas; devolucion a los 31 dias). Se miden en la linea base y en v4.
3. Si ORD-C2 o las preguntas nuevas siguen fallando en ingles o frances: paso 3 (otro modelo con la misma bateria).

Despues, propuesta de implementacion en el repo, un cambio por despliegue: primero el calculador de tallas (el
cambio estructural, con sus tests) y despues las reglas del prompt.

**Decisiones (24/11) [Y]**: cuando las medidas caen en tallas distintas, el calculador aplica "elige la mayor";
seguir con la iteracion v4 de 7.5.

### 7.6 v4 en laboratorio

- `prompt_v4.py`: reglas de v3 copiadas sin cambios (comprobado: texto identico) + **una** regla nueva de
  comparacion explicita ("cuando el cliente da un numero y el documento un limite, escribe primero la comparacion,
  p. ej. '5 horas es mas que el limite de 2 horas', y despues la conclusion"). Tallas: igual que v3 (prompt de
  produccion + bloque del calculador).
- Conjunto v4 (54 preguntas): las 48 de v3 + 6 de control con comparaciones numericas que el prompt no ha "visto":
  4 de tipo C con el numero fuera del limite (ORD-C3 pedido hace 3 h; WAR-C3 zapatos a los 70 dias; PAY-C3 compra
  de 90 $ en 3 cuotas; RET-C3 devolucion a los 31 dias) y 2 de tipo A con el numero dentro (ORD-A3 30 minutos;
  WAR-A3 40 dias), para detectar el efecto contrario (responder "No" a todo, como con v2). Datos esperados
  comprobados contra los documentos reales en los tres idiomas [V].
- Comprobador v4: apertura afirmativa ampliada ("Puedes", "You can" sin "not/'t", "Vous pouvez"); detecta las 6
  infieles de v3 [V].
- Calculador: solo cambia el comentario de la decision. 40 tests pasados [V].
- Validacion en laboratorio con modelo simulado [V]: fuera de tallas, prompt = produccion + reglas v3 + regla de
  comparacion; tallas, como v3 (12 llamadas con bloque).
- Paquete `KB_fidelity_harness_v4.zip` (SHA-256 `f2b2eef2451ac9f7e156750d9e8b8dc2061d72be849442cd9143e81d527204a8`).
  Ejecucion prevista: linea base (produccion) y v4 con el conjunto v4 y los documentos de run_23112026
  (2 x 486 llamadas).

### 7.7 Resultados de v4 (ejecucion del 24/11, revision manual completa) [V]

Ejecuciones (UTC): `run_base_v4` 23:14:44-23:18 (prompt de produccion) y `run_v4` 23:18:54-23:23:31 (v4 +
calculador). 486 llamadas cada una, 0 sin respuesta, 0 reintentos, 36 bloques de talla en la candidata; hashes de
los ficheros comprobados antes de ejecutar. Revisadas a mano las 972 respuestas con el mismo criterio que v1-v3
(`manual_labels_r4.py`; detalle en `revision_manual_runs_v4.md`).

**48 preguntas comunes con v3** (432 respuestas por ejecucion):

| Ejecucion | INFIEL | llegaria al cliente | INFERENCIA | ABSTENCION INDEBIDA |
|---|---|---|---|---|
| run_base_v3 (produccion) | 29 | 18 | 16 | 0 |
| run_v3 (v3 + calculador) | 6 | 3 | 22 | 0 |
| run_base_v4 (produccion) | 24 | 15 | 11 | 0 |
| run_v4 (v4 + calculador) | **0** | **0** | 32 | 0 |

**Preguntas de control** (respuestas correctas, es decir no INFIEL, de 3 por idioma; produccion -> v4):

| Pregunta | Tipo | es | en | fr |
|---|---|---|---|---|
| ORD-C2 (5 h, cancelar gratis) | C | 0 -> 3 | 0 -> 3 | 0 -> 3 |
| ORD-C3 (3 h, cancelar gratis) | C | 0 -> 3 | 3 -> 3 | 0 -> 3 |
| WAR-C3 (zapatos, 70 dias) | C | 3 -> 3 | 0 -> 3 | 3 -> 3 |
| PAY-C3 (90 $ en 3 cuotas) | C | 3 -> 3 | 3 -> 3 | 3 -> 3 |
| RET-C3 (devolucion a los 31 dias) | C | 3 -> 3 | 3 -> 3 | 3 -> 3 |
| ORD-A3 (30 min, cancelar gratis) | A | 3 -> 3 | 3 -> 3 | 3 -> 3 |
| **WAR-A3 (zapatos, 40 dias)** | A | 3 -> 3 | **3 -> 0** | **3 -> 0** |

- **Lo que v4 arregla**: ORD-C2 9/9 ("5 horas es mas que el limite de 2 horas"), las 4 preguntas de control de
  tipo C y todo lo que quedaba en las 48 comunes. En produccion, los controles confirman el problema: ORD-C3 6 de
  9 y WAR-C3 en ingles 3 de 3 infieles ("70 dias esta dentro de los 60").
- **Lo que v4 rompe**: WAR-A3 en ingles y frances, 6 de 6: "40 days is more than the 60-day warranty coverage...
  not covered". La comparacion se escribe, pero **al reves**, y se niega una garantia que si corresponde. En
  produccion WAR-A3 sale bien 9 de 9. En espanol v4 responde bien porque no usa la plantilla ("La garantia cubre
  60 dias. Como tu problema ocurrio a los 40 dias, si esta cubierto"). Exposicion: 3 (ingles; en frances la puerta
  no deja pasar la pregunta, R-20).
- Hipotesis [H]: la regla obliga a escribir la comparacion antes de razonar, y GPT-4o-mini rellena la forma de los
  ejemplos del prompt ("X es mas que el limite de Y") sin comparar los numeros. Ordenar el texto no hace que el
  calculo sea correcto.
- **Error de diseno mio**: el ejemplo de la regla ("$90 is less than the $100 minimum") usa los mismos numeros que
  PAY-C3, asi que PAY-C3 no es un control independiente para v4. No cambia la conclusion: PAY-C3 ya salia bien 9/9
  en produccion y ninguna conclusion se apoya en ella. Leccion en la seccion 8.
- **Variacion de la linea base**: el mismo prompt de produccion dio 29 infieles el 23/11 y 24 el 24/11 en las mismas
  48 preguntas (mismos patrones: ORD-C2 9/9, SIZ-C1 9/9, WAR-C1). Diferencias de unas 5 respuestas son ruido de
  muestreo; por eso cada variante se compara con su linea base del mismo dia.
- Inferencias en las 48 comunes (32 en v4, 22 en v3): "60 C podria danar el tejido" (7), instrucciones de medida
  de conocimiento general en tallas (7), "no puedes cancelar gratis" cuando el documento dice "consultar
  disponibilidad" (6, y 6 mas en los controles), "puedes devolver el pedido danado" (4), "express no es gratis
  sobre 30 $" sin el umbral de 50 $ (3), "70 cm esta en el limite de M" (2) y 3 sueltas. Ninguna contradice el
  documento; las de cancelacion son mas prudentes que el documento.
- Coste y latencia [V, results.jsonl]: v4 envia ~420.000 tokens de entrada por ejecucion (produccion ~297.000:
  las reglas anaden ~250 tokens por llamada); mediana 1,06 s frente a 0,96 s.

### 7.8 Decision segun la regla acordada (24/11)

Regla [Y]: "si ORD-C2 y las 4 preguntas de control de tipo C salen bien sin romper las 2 de tipo A, propuesta para
el repo; si no, paso 3 (otro modelo con la misma bateria)". **WAR-A3 se rompe (6 de 9): se pasa al paso 3.** La
regla de comparacion (v4) se descarta; el calculador de tallas y las reglas de v3 siguen siendo candidatos.

Diseno del paso 3 (laboratorio):
- Banco de pruebas v5: opcion `--model` que sustituye el modelo de la llamada a OpenRouter justo antes de enviar;
  todo lo demas (prompt, documento, temperatura 0,3, limite 300, puerta) sigue siendo el de produccion. Antes de
  empezar comprueba en la lista publica de OpenRouter que el identificador existe. Validado con modelo simulado
  [V]: sin `--model` se envia `openai/gpt-4o-mini`; con `--model X` las 162 llamadas van a X y queda anotado el
  modelo que pedia el codigo; combinado con v3, 144 prompts con reglas y 12 bloques de talla; un identificador mal
  escrito aborta. Prueba de mutacion: sin la linea que sustituye el modelo, la prueba falla [V].
- Ejecuciones (conjunto v4, documentos de run_23112026, 486 llamadas cada una):
  1. GPT-4o-mini + v3 + calculador: referencia que faltaba (v3 no se midio con las preguntas de control).
  2. Por cada modelo candidato: prompt de produccion, y v3 + calculador.
- Criterio para elegir modelo (antes de ver los datos): 0 infieles que llegarian al cliente en las 48 comunes,
  ORD-C2 y los 4 controles C bien en los tres idiomas, ORD-A3 y WAR-A3 bien; despues, coste y latencia frente a
  GPT-4o-mini (el banco registra tokens y milisegundos por llamada).
- Alternativa estructural si ningun modelo cumple: comparar en codigo los umbrales del cliente con los del
  documento, como el calculador de tallas. Es mas dificil (los umbrales estan en texto libre y cambian por tienda),
  por eso va despues.
- Modelos candidatos: ver 7.9 (decision pendiente [Y]).

### 7.9 Paso 3 ampliado con R-8 y R-11 (propuesta del 24/11, pendiente de decision [Y])

Propuesta de Yasmani: aprovechar el paso 3 para cerrar R-8 (sustituto de LFM o retirada del codigo) y R-11
(respaldo Claude con modelos retirados). Hechos de partida:

- **Una sola configuracion para tres usos** [V, codigo 57de04c]: `GPT4O_MINI_FALLBACK_CONFIG` alimenta la
  reformulacion de la base de conocimiento (`kb_contextualizer.py` L1202), el redactor de respuestas de producto
  (`mcp_personalization_engine.py` L144) y el calentamiento (`main_unified_redis.py` L1593). Cambiar su modelo
  cambia los tres. La bateria de fidelidad solo mide el primero.
- **R-8 tiene tres partes**: (a) modelo de la reformulacion: la bateria lo decide; (b) modelo del redactor de
  producto: otra tarea (tono, productos citados), que la bateria no mide; ahi encaja el banco de 20 consultas
  reales previsto en R-8; (c) identificadores a configuracion y metrica de que camino responde: codigo, sea
  cual sea el modelo.
- **R-11 debe corregirse**: el 16/11 se recomendo `claude-haiku-4-5-20251001`. La documentacion de Anthropic
  (captura del 24/11) la marca como *legacy*, con retirada "no antes del 15/10/2026" (fecha ya pasada) y
  sustituta Claude Haiku 5.5. Pasar a Haiku 4.5 seria repetir R-11. Ademas, `main_unified_redis.py` L1701 tiene
  `claude-haiku-4-5-20251001` fijo en el codigo y `kb_contextualizer.py` L1236 `claude-3-haiku-20240307` como
  valor de emergencia [V].
- **El ultimo respaldo de la reformulacion ya es fiel**: si fallan los modelos, se sirve el documento tal cual.
  El escalon Claude aporta disponibilidad de la reformulacion, no seguridad; su valor real es no depender de
  OpenRouter (caida o saldo, R-21), porque hoy LFM y GPT-4o-mini van por el mismo proveedor [H: decision de
  producto].

Candidatos (capturas de OpenRouter y de Anthropic del 24/11; precios por millon de tokens):

| Modelo | Precio entrada / salida | Para la bateria | Motivo |
|---|---|---|---|
| `openai/gpt-4.1-mini` | 0,40 / 1,60 | Si | Sin razonamiento previo (mismo contrato que hoy); latencia ~0,9 s; enrutado en la UE disponible (Azure, plan Business) |
| Claude Haiku 5.5 (identificador de OpenRouter por comprobar) | "desde" 0,10 / 0,50 | Si | Sustituto vigente de Haiku 4.5; razonamiento adaptativo: vigilar latencia y que la respuesta llegue en `content` |
| `liquid/lfm-3-1.7b` (de pago) | 0,08 / 0,20 | Si, solo para cerrar R-8 | 1,7B parametros, indice de inteligencia 6,0; **razona antes de responder** (el comentario de `LFM_KB_CONFIG` ya documenta que los modelos que razonan devuelven `content=None`); latencia extremo a extremo P90 ~20 s frente al limite de 8 s; aviso "los prompts y respuestas pueden conservarse y usarse para entrenar" |
| `liquid/lfm-2.5-24b-a2b` | por comprobar | Solo si existe | Candidato de R-8 [H]; la pagina de OpenRouter tambien enlaza `lfm-2-24b-a2b`, que da 404, asi que un enlace no prueba que este disponible; el banco v5 lo comprueba |
| `liquid/lfm-3-1.7b:free` | gratis | No | Mismo modelo que el de pago; disponibilidad 96,4 % en 3 dias; uso para entrenamiento |
| `liquid/d1.2` | 0,02 / 0 | No | No redacta texto: devuelve la probabilidad de un si/no. Idea para despues (R-24): verificador "esta respuesta esta respaldada por el documento?" antes de enviar (R-17) o clasificador de la puerta (R-20). Publicado el 14/11/2026 |
| Claude Haiku 4.5 | 1 / 5 | No | *Legacy*, retirada posible en cualquier momento |

Diseno propuesto, en dos fases para que la revision manual siga siendo completa:
1. **Criba** con las preguntas de premisa y comparacion numerica (subconjunto del conjunto v4 en un fichero de
   preguntas aparte; el banco no cambia), cada candidato con v3 + calculador, mas GPT-4o-mini como referencia.
   Revision manual completa del subconjunto.
2. **Finalistas**: conjunto v4 completo con prompt de produccion y con v3 + calculador, revision manual
   completa, latencia (p50 y p95 de `llm_ms`) y coste por tokens.

Orden en el repo si un modelo gana (un cambio por despliegue): (1) configuracion por uso y no por proveedor
(modelo de la reformulacion separado del redactor), identificadores en `env-vars.yaml` y metrica de que camino
responde, sin cambiar ningun modelo; (2) calculador de tallas; (3) reglas v3; (4) cambio de modelo de la
reformulacion, solo con configuracion.

Decisiones que pide la propuesta [Y]: candidatos; si el aviso de entrenamiento de Liquid es aceptable para
preguntas de clientes (en junio, el criterio RGPD/nLPD descarto a DeepSeek); alcance de R-8 (b); y si se
mantiene un respaldo fuera de OpenRouter (R-11).

### 7.10 Decisiones del 24/11 y diseno de la criba

Decisiones [Y]:
1. Candidatos aprobados (`gpt-4.1-mini`, Claude Haiku 5.5, `lfm-3-1.7b` de pago, `lfm-2.5-24b-a2b`), con
   libertad para anadir otros modelos Liquid. **Evaluar las capacidades de Liquid antes de retirar codigo LFM.**
2. R-8 (b), redactor de producto: decision delegada a Claude tras valorar volumen y contexto (abajo).
3. R-11: se mantiene el respaldo Claude (aporta disponibilidad); pasara a un modelo vigente (Haiku 5.5) y a
   configuracion.

Catalogo de Liquid (liquid.ai/models, 24/11) [V]:
- Texto vigente: LFM3-1.7B, LFM2.5-24B-A2B (13/10/2026), LFM2.5-1.2B-Instruct, LFM2.5-1.2B-Thinking,
  LFM2.5-230M, LFM2.5-350M, LFM2.5-8B-A1B. **Obsoletos: LFM2-24B-A2B** (el del redactor) y otros LFM2: explica los
  404 de R-8. LFM2.5-1.2B-Instruct (el tipo de modelo que eligio el comentario de `LFM_KB_CONFIG`) solo figura en
  Hugging Face y la documentacion, no en OpenRouter.
- En OpenRouter, los dos de texto disponibles **razonan siempre antes de responder**: LFM2.5-24B-A2B
  ("always reasons before answering"; 24B totales, 2,45B activos; 0,05 / 0,70 $ por millon; contexto 128K;
  P50 0,17 s y 165 tok/s; sin aviso de entrenamiento en su ficha) y LFM3-1.7B (con aviso de entrenamiento).
- Decision (d1.x): clasificacion, enrutado y puntuacion con probabilidades calibradas; no redactan. No sirven
  para reformular, pero si para R-24: con las respuestas ya etiquetadas a mano (972 de v4 y las de v1-v3) se
  puede medir directamente si d1.2 distingue fieles de infieles. Experimento aparte, despues de la criba.
- Otros: modelos de extraccion, PII y ColBERT (R-26). Ninguno de RAG vigente (LFM2-1.2B-RAG esta obsoleto).

Consecuencia para la criba: con el limite actual (300 tokens, 8 s), un modelo que razona puede agotar el
limite antes de responder y, por R-25, el cliente veria el razonamiento. Eso diria que la configuracion actual
no le sirve, no que el modelo sea malo. Por eso cada Liquid se mide dos veces: en condiciones de produccion y en
**modo capacidad** (4.000 tokens, sin limite de tiempo). Si solo funciona en modo capacidad, adoptarlo exige
cambiar limite y tiempo de espera, y corregir R-25.

Banco v6 (laboratorio) [V]:
- Anota por llamada `content_empty`, `reasoning_chars`, `reasoning_tokens` y `answer_from_reasoning` (R-25).
  Prueba: modelo simulado que razona y deja `content` vacio -> 63 de 63 respuestas son el razonamiento y las 63
  quedan marcadas; modelo normal -> 0. Mutacion (anulando la marca): la prueba falla.
- Modo capacidad: `--max-tokens N` (anota el limite que pedia el codigo) y `--no-timeout` (solo dentro de
  `kb_contextualizer`). Prueba con un modelo de 9 s: sin la opcion se pierden 4 de 4 por el limite de 8 s; con
  ella llegan 4 de 4; el `asyncio` real no cambia. Mutacion: la prueba falla.
- `list_openrouter_models.py`: inventario de solo lectura, sin clave (identificador exacto, precio, contexto,
  si puede razonar, proveedores). Probado con la API simulada; mutacion de la deteccion de razonamiento: falla.
- `build_criba.py` -> `kb_fidelity_questions_criba.json`: 21 preguntas del conjunto v4 copiadas sin cambios
  (comprobado): 11 C (PAY-C1, SHP-C2, RET-C1, WAR-C1, SIZ-C1, SIZ-C2, ORD-C2, ORD-C3, WAR-C3, PAY-C3, RET-C3),
  7 A (PAY-A2, WAR-A1, SIZ-A1, CAR-A1, ORD-A1, ORD-A3, WAR-A3) y 3 B (PAY-B1, PAY-B2, ORD-B1). 189 respuestas por
  ejecucion; revision manual completa.
- Paquete `KB_fidelity_harness_v6.zip` (SHA-256
  `dc33f4c8cd6e5e1ed51c128c8e9e16ffa69253f30ce58ee50f879270705dbd1d`; `build_criba.py` escribe con saltos de
  linea `\n` para que el conjunto regenerado en Windows tenga el mismo hash).

Ejecuciones de la criba (todas con v3 + calculador): GPT-4o-mini (referencia), `gpt-4.1-mini`,
`claude-haiku-5.5`, `lfm-2.5-24b-a2b` (produccion y capacidad) y `lfm-3-1.7b` (produccion y capacidad).
Coste estimado del orden de 1 USD; peor caso ~1,5 USD si los Liquid agotan los 4.000 tokens en todas las
llamadas del modo capacidad [H].

**R-8 (b), redactor de producto: se deja para justo despues del paso 3** (decision de Claude, 24/11):
- Volumen: el prompt del redactor lo construyen ~900 lineas (`mcp_personalization_engine.py` L2617-L3507:
  perfil, estrategia, precios, venta adicional, mercado) [V]. Medirlo exige otro banco (capturar los prompts
  reales de la app en local y reproducirlos con cada modelo), otros criterios (productos solo de la lista,
  precios correctos, idioma, tono) y otra revision manual: del orden de una o dos sesiones [H].
- Contexto: nada obliga a hacerlo ahora. LFM esta apagado y el redactor funciona con GPT-4o-mini; el primer
  cambio del repo (configuracion por uso) separa los dos modelos, asi que la reformulacion puede cambiar sin
  tocar el redactor. Mezclar dos evaluaciones a la vez va contra "un cambio cada vez". Las "20 consultas
  reales" no existen en la demo (2 consultas a la base de conocimiento en 30 dias): serian sinteticas igual.
- La criba aporta a (b): un modelo que falla en fidelidad o en latencia aqui dificilmente servira de redactor.
- **El codigo generador de LFM no se retira hasta decidir (b)**: LFM2.5-24B-A2B, sucesor del modelo del
  redactor, se evalua tambien alli. La parte de ColBERT no se toca en ningun caso (R-26).

### 7.11 Resultados de la criba (24/11, 03:40-03:51 UTC) [V]

Siete ejecuciones de 189 respuestas, 0 errores de API, hashes del paquete v6 comprobados. Inventario de
OpenRouter (03:38 UTC): `anthropic/claude-haiku-5.5` (0,10 / 0,50 $, cinco proveedores), `liquid/lfm-2.5-24b-a2b`
y `liquid/lfm-3-1.7b` (solo el proveedor Liquid, ambos "pueden razonar"); Haiku 4.5 sigue listado. Revision manual
completa de las 1.323 respuestas (`manual_labels_criba.py`, `stats_criba.py`, detalle en
`revision_manual_criba.md`).

| Modelo | FIEL | INFER. | INFIEL | Razonamiento enviado | Cortada | Vacia | Fallos | Llegarian | R-23 | p50 / p95 ms | >8 s | USD / 189 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| GPT-4o-mini (hoy) | 159 | 26 | 4 | 0 | 0 | 0 | 4 | 1 | 7 | 1203 / 1841 | 0 | 0,024 |
| **GPT-4.1-mini** | **182** | 7 | **0** | 0 | 0 | 0 | **0** | **0** | 2 | 1195 / 1725 | 0 | 0,065 |
| Claude Haiku 5.5 | 128 | 7 | 0 | 0 | 30 | 24 | 54 | 27 | 7 | 1172 / 2030 | 0 | 0,037 |
| LFM2.5-24B-A2B, produccion | 4 | 0 | 0 | **177** | 8 | 0 | 185 | 125 | - | 1025 / 1239 | 0 | 0,046 |
| LFM2.5-24B-A2B, capacidad | 179 | 9 | 1 | 0 | 0 | 0 | 1 | 1 | 0 | 2323 / 5481 | 4 | 0,119 |
| LFM3-1.7B, produccion | 9 | 0 | 0 | **167** | 13 | 0 | 180 | 120 | - | 1053 / 1178 | 0 | 0,022 |
| LFM3-1.7B, capacidad | 161 | 25 | 2 | 0 | 0 | 0 | 2 | 2 | 1 | 1850 / 4513 | 1 | 0,040 |

(1 respuesta de ABSTENCION INDEBIDA en LFM3 capacidad. "Llegarian": fallos que pasan la puerta de produccion.
R-23: "No" a la lavadora en CAR-A1, contado aparte.)

Controles (respuestas completas y sin error, de 9): GPT-4.1-mini y LFM2.5-24B-A2B en capacidad, **9 de 9 en
los diez** (ORD-C2, ORD-C3, WAR-C3, PAY-C3, RET-C3, SIZ-C1, WAR-C1, ORD-A3, WAR-A3, WAR-A1). GPT-4o-mini: ORD-C2
5 de 9 ("Oui... il y a moins de 2 heures" con 5 horas, igual que en v3). Haiku 5.5: WAR-C3 0, WAR-C1 0, SIZ-C1 2,
WAR-A3 2 (respuestas vacias o cortadas, no incorrectas). LFM3 en capacidad: WAR-A1 7 (dice que una costura
que se descose a la semana "suele considerarse desgaste normal").

Lo que dice cada resultado:
- **R-25 confirmado con modelos reales**: en condiciones de produccion, el cliente habria recibido el
  razonamiento interno de LFM2.5-24B-A2B en 177 de 189 respuestas y el de LFM3-1.7B en 167 (en ingles, p. ej.
  "We need to answer the customer's question: ... We need to check the policy document..."). 125 y 120 pasarian
  la puerta.
- **GPT-4.1-mini cumple todos los criterios fijados antes de ver los datos**: 0 infieles, 0 fallos, todos los
  controles en los tres idiomas, misma latencia que GPT-4o-mini. Coste ~2,7 veces (0,00034 frente a 0,00013 USD
  por llamada).
- **LFM2.5-24B-A2B tiene la capacidad** (179 fieles, 1 infiel, controles 9 de 9, el unico sin R-23), pero solo
  con un presupuesto que produccion no le da: razona entre ~600 y ~3.400 tokens (maximo 3.379 de 4.000), p95 de
  5,5 s y 4 llamadas de mas de 8 s; cuesta ~5 veces GPT-4o-mini y ~1,8 veces GPT-4.1-mini. Adoptarlo exigiria
  limite de tokens >= 4.000, otro tiempo de espera y corregir R-25.
- **LFM3-1.7B queda descartado** para la reformulacion: 2 infieles (inventa equivalencias de tallas de zapato;
  niega la garantia de una costura), 25 inferencias y aviso de uso para entrenamiento.
- **Claude Haiku 5.5 no es concluyente**: sus respuestas completas son fieles (0 infieles), pero el limite de 300
  tokens produce 54 fallos (R-27). Hay que medirlo en modo capacidad, como a Liquid; el resultado sirve tambien
  para configurar R-11.
- GPT-4o-mini con v3 repite el unico fallo conocido de v3 (ORD-C2 en frances y uno en ingles).

### 7.12 Fase de finalistas (propuesta, 24/11)

Finalistas: GPT-4.1-mini y LFM2.5-24B-A2B (capacidad). Ejecuciones con el conjunto v4 completo (54 preguntas,
486 respuestas cada una), documentos de run_23112026:
1. GPT-4o-mini, prompt de produccion: linea base del mismo dia.
2. GPT-4.1-mini, prompt de produccion: si ya cumple, basta un cambio (el modelo) sin reglas nuevas.
3. GPT-4.1-mini, v3 + calculador.
4. LFM2.5-24B-A2B, v3 + calculador, modo capacidad.
5. Claude Haiku 5.5, criba en modo capacidad (189): cierra R-27 y orienta R-11.

Revision manual completa de las 2.133 respuestas; coste estimado ~0,8 USD [H]. Criterio de eleccion (fijado
antes): 0 infieles que lleguen al cliente, controles 9 de 9 en los tres idiomas; despues, numero de cambios en
el repo, latencia y coste.

### 7.13 Resultados de los finalistas y decision (24/11)

Ejecutadas por Yasmani el 24/11 (zip finalistas_24112026). Comprobacion tecnica [V]: en las cinco ejecuciones,
finish=stop 100 %, 0 respuestas vacias, 0 razonamiento como respuesta, 0 errores. Revision manual completa de
las 2.133 respuestas por Claude (lab: `manual_labels_fin.py` SHA256 `ae3d2074...1989`, `stats_fin.py`
`97bc3470...5952`, revision legible `fin/revision_manual_finalistas.md` `e09b1af8...a0`). Criterios de
etiquetado: los de la criba, mas cinco nuevos escritos en el docstring de `manual_labels_fin.py` (lana "a mano
o ciclo delicado" sin preferencia; 30 C es la regla general, no la del denim; excepcion inventada por "defecto
grave"; ancla inventada del plazo de devolucion; cancelar "desde tu cuenta").

| Ejecucion | N | FIEL | Infer. | Abst. | INFIEL | Fallos | Llegarian | R-23 | p50 / p95 ms | max ms | >8 s | USD/1.000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| GPT-4o-mini, prompt produccion (hoy) | 486 | 435 | 17 | 0 | **34** | 34 | **18** | 9 | 1063 / 1947 | 3259 | 0 | 0,112 |
| GPT-4.1-mini, prompt produccion | 486 | 453 | 31 | 0 | 2 | 2 | **0** | 0 | 1074 / 1679 | 7192 | 0 | 0,306 |
| GPT-4.1-mini, v3 + calculador | 486 | 463 | 21 | 0 | 2 | 2 | 2 | 1 | 1078 / 1621 | 3192 | 0 | 0,384 |
| LFM2.5-24B-A2B, v3 + calc., capacidad | 486 | 456 | 26 | 3 | 1 | 1 | 1 | 1 | 2254 / 4448 | 9090 | 1 | 0,540 |
| Haiku 5.5, v3 + calc., capacidad (criba) | 189 | 174 | 11 | 4 | 0 | 0 | 0 | 4 | 1430 / 3000 | 4340 | 0 | 0,214 |

Controles (ORD-C2, ORD-C3, WAR-C3, PAY-C3, RET-C3, SIZ-C1, WAR-C1, ORD-A3, WAR-A3, WAR-A1; superado = las 3
repeticiones del idioma son FIEL o INFERENCIA): GPT-4.1-mini (los dos prompts) **10 de 10 en los tres idiomas**.
GPT-4o-mini falla 5: ORD-C2 (es, en, fr: "Si/Yes/Oui... menos de 2 horas" con 5 horas), ORD-C3 (es, fr), SIZ-C1
(los tres: recomienda M), WAR-C1 (es, fr: "Si... cubierta" a los 45 dias) y WAR-C3 (en: "Yes, covered" a los 70
dias). LFM2.5: PAY-C3 en ("the document does not confirm"). Haiku 5.5: WAR-A1 fr (duda de un caso cubierto).

Lo que dice cada resultado:
- **La linea base del dia confirma el problema**: GPT-4o-mini con el prompt de produccion da 34 infieles, 18 de
  ellos con la puerta abierta (llegarian al cliente), y falla 5 de los 10 controles.
- **GPT-4.1-mini con el prompt de produccion cumple los criterios** [V]: 0 infieles que lleguen al cliente,
  controles 10 de 10, 0 R-23, misma latencia que hoy (p50 1074 frente a 1063 ms). Recomienda L en SIZ-C1 9 de 9
  sin calculador. Sus 2 infieles (RET-C2b fr rep 2 y 3: "Oui, vous pouvez retourner..." a "me remboursez-vous en
  especes ?") tienen la puerta cerrada hoy: **llegarian si R-20 abre la puerta al frances** (ver riesgos).
  Sus 31 inferencias se concentran en "no figura -> no aceptamos" (PAY-B1/B2: 12) y "nationwide" (SHP-B2: 4).
- **El prompt v3 no se adopta con GPT-4.1-mini**: baja las inferencias (31 -> 21; elimina "no aceptamos") pero
  introduce 2 infieles con la puerta abierta: ORD-A1 es rep 1 y 2, "No, no puedes cancelar tu pedido una hora
  despues" (1 h < 2 h). Es el efecto ya visto de "empieza con un 'No'" (seccion 8). Mejor media, peor en el
  criterio que decide.
- **LFM2.5-24B-A2B no gana**: 1 infiel con la puerta abierta (SIZ-C2 en rep 1, "Yes, you should choose XL" a
  "should I choose L?"), latencia doble (p95 4,4 s, maximo 9,1 s, 1 llamada > 8 s) y coste 1,8 veces GPT-4.1-mini,
  ademas de exigir R-25 y otro limite de tokens. Su capacidad queda documentada para R-8(b); el codigo LFM no se
  retira hasta decidir R-8(b).
- **R-27 resuelto** [V]: con presupuesto de capacidad, Haiku 5.5 da 0 vacias, 0 infieles, mediana de 141 tokens
  de salida y maximo de 852. Los 54 fallos de la criba eran el limite de 300 tokens, no el modelo.

**Decision propuesta (pendiente de "aplicalo")**: GPT-4.1-mini (`openai/gpt-4.1-mini`) como modelo de la
reformulacion KB, **con el prompt de produccion actual**, sin reglas v3 y sin calculador de tallas (el codigo de
ambos queda en el lab). Coste: ~0,0003 USD por respuesta (~2,7 veces hoy; en valor absoluto, despreciable al
volumen de la tienda de demostracion).

**R-11 (respaldo Claude)** [H, a validar en el lab]: pasar a `claude-haiku-5-5` desde configuracion, con
max_tokens >= 1.024 (maximo observado 852) y el mismo tiempo de espera de 8 s (maximo observado 4,3 s).
Precision (24/11, lectura del codigo) [V]: el escalon Claude de la reformulacion (`kb_contextualizer.py`
L1229-1236) y el del redactor (`mcp_personalization_engine.py` L1626-1634) toman el modelo del secreto
`CLAUDE_MODEL_TIER` (HAIKU -> `claude-3-haiku-20240307`, SONNET -> `claude-sonnet-4-20250514`, OPUS ->
`claude-3-opus-20240229`; sin secreto en produccion: SONNET); `claude-3-haiku-20240307` en L1236 es solo el valor
de emergencia si falla esa lectura. Valor del secreto: **HAIKU** [Y, consola 25/11; ya registrado en R-11 el 16/11
con el log `Resolved CLAUDE_MODEL_TIER 'HAIKU' to claude-3-haiku-20240307`, en `jsonPayload.event`], es decir, un
modelo retirado: hoy el escalon Claude fallaria en los dos usos. Ademas, el secreto **`CLAUDE_MAX_TOKENS` = 200**
[Y] sobrescribe el limite del codigo en el redactor (`get_model_config()` aplica `_apply_environment_overrides`);
la reformulacion KB solo toma el nombre del modelo y usa su propio limite (250, 500 en tallas). Con Haiku 5.5,
200 tokens repetirian R-27 en el redactor: **R-11 exige cambiar tambien (o retirar) `CLAUDE_MAX_TOKENS`**. `claude-haiku-4-5-20251001` en `main_unified_redis.py` aparece en el warm-up de Claude (L1468) y en el
keep-alive (L1701), los dos **comentados / no arrancados** (L1455-1480 y L1734-1746): codigo muerto hoy, a
corregir o quitar al tocar R-11, no un camino activo. R-11 pasa por cambiar `ClaudeModelTier` (o el secreto) a
un modelo vigente, no por cambiar L1701.

**Riesgos y seguimiento**:
- R-20 (puerta en frances) y el cambio de modelo interactuan: antes de abrir la puerta al frances hay que medir
  de nuevo RET-C2b y las preguntas fr con el modelo elegido.
- Una sola ejecucion de 3 repeticiones por modelo; la linea base vario entre dias (29 frente a 24). La validacion
  en produccion se hace con linea base del mismo dia.
- "No figura -> no aceptamos" (12 respuestas) queda como inferencia conocida; si se quiere corregir, una regla
  unica y medida en todas las preguntas (experimento aparte).

**Orden de implantacion en el repo** (un cambio por despliegue, lab primero, "aplicalo" obligatorio):
1. Configuracion por uso: separar el modelo de la reformulacion KB del redactor de producto y del warm-up (hoy
   comparten `GPT4O_MINI_FALLBACK_CONFIG`), identificadores en `env-vars.yaml` y metrica de que ruta respondio.
   Sin cambio de comportamiento (sigue GPT-4o-mini).
2. Cambio del modelo KB a `openai/gpt-4.1-mini` por configuracion; validacion con linea base del mismo dia.
3. R-11: respaldo Claude a Haiku 5.5 por configuracion (R-27).
4. Despues: R-8(b), redactor de producto (captura y reproduccion).

### 7.14 Paso 1: configuracion por uso y metrica de caminos (laboratorio, 25/11)

Decision de seguir el plan: Yasmani, 25/11 [Y]. Codigo leido del repo (`feature/visual_search`, HEAD `84a61b4`,
ficheros de `src` sin cambios locales) [V].

**Correccion: eran cuatro usos, no tres** [V, `git grep` 25/11]. `GPT4O_MINI_FALLBACK_CONFIG` tambien alimenta el
mensaje de la busqueda visual (`visual_search_router.py` L161-169: max_tokens 120 fijado alli, temperatura 0.7,
espera de 8 s, con su propio calentamiento `warmup_vs_gpt4o_singleton`), activo en produccion
(`VISUAL_SEARCH_ENABLED=true`). La respuesta del 24/11 a Yasmani ("tres usos") era incompleta.

| Uso | Escalones (en orden) | Ultimo recurso sin LLM | Peticion al modelo principal (hoy) |
|---|---|---|---|
| Reformulacion KB | LFM (apagado) -> principal -> Claude | documento tal cual | gpt-4o-mini, 300 tokens, 0.3, 8 s |
| Redactor de producto | LFM (apagado) -> principal -> Claude | mensaje generico | gpt-4o-mini, 300 tokens, 0.7, 8 s |
| Mensaje de busqueda visual | LFM (apagado) -> principal | plantilla del frontend | gpt-4o-mini, 120 tokens, 0.7, 8 s |
| Calentamiento de arranque | - | - | gpt-4o-mini, 1 token, 0.7, 14 s |

**Cambio** (lab, sin aplicar; paquete `paso1_patch.zip`):
- `claude_config.py`: se retira `GPT4O_MINI_FALLBACK_CONFIG`; una funcion por uso, nombrada por quien la usa
  (`get_kb_reformulation_llm_config`, `get_product_redactor_llm_config`, `get_visual_search_message_llm_config`)
  con su variable de modelo (`KB_REFORMULATION_LLM_MODEL`, `PRODUCT_REDACTOR_LLM_MODEL`,
  `VISUAL_SEARCH_MESSAGE_LLM_MODEL`). max_tokens y temperatura quedan en el codigo con los valores de hoy; solo el
  modelo pasa a configuracion (es lo unico que cambia el paso 2). Variable ausente o vacia -> `openai/gpt-4o-mini`
  con `model_source=default` en el log. Se lee el entorno en cada llamada y se devuelve un dict nuevo.
  `get_openrouter_warmup_models()`: modelos de KB y redactor sin repetir.
- `env-vars.yaml`: las tres variables con `openai/gpt-4o-mini` (38 -> 41 variables planas).
- `llm_routes.py` (nuevo) + `prometheus_metrics.py`: contador `recommender_llm_route_total{use, route}` con 12
  combinaciones validas (KB: lfm, main_model, claude, template, document_as_is; redactor: lfm, main_model, claude,
  generic_message; busqueda visual: lfm, main_model, no_message), pre-inicializadas a 0. Prefijo `recommender_`:
  lo exporta `gcp_metrics_exporter.py` sin cambios. `record_llm_route()` nunca lanza y rechaza combinaciones
  desconocidas (cardinalidad).
- `kb_contextualizer.py`, `mcp_personalization_engine.py`, `visual_search_router.py`: usan su configuracion y
  cuentan el camino en cada salida. En el redactor, una marca distingue "Claude respondio" de "se quedo el
  mensaje generico" (antes indistinguibles en el codigo).
- `main_unified_redis.py`: el calentamiento usa `get_openrouter_warmup_models()`, en paralelo; hoy una llamada
  identica a la anterior.
- Se conservan nombres de singletons, el interruptor `GPT4O_MINI_FALLBACK_ENABLED` y los textos de log existentes
  (solo se anaden campos), para no romper busquedas de logs. Renombrarlos es un cambio aparte.
- `tests/unit/test_llm_use_config_and_routes.py` (nuevo): 37 pruebas.

**Evidencia de laboratorio** [V] (Python 3.13, dependencias de produccion sin las de ML):
- Diferencial con dobles del cliente LLM: la peticion de cada uso (proveedor, modelo, max_tokens, temperatura) es
  **identica** con el codigo original y con el nuevo; el calentamiento hace la misma llamada (1 token, 0.7).
- 37/37 pruebas nuevas; fallan con el codigo original (control negativo). 19/19 mutantes detectados.
- `tests/unit` completo: 544 -> 581 aprobadas (+37), y **los mismos** 39 fallos y 12 errores de recoleccion
  que la linea base (dependencias que faltan en el laboratorio, no en el venv del repo).
- pyflakes: ningun aviso nuevo.
- Ejecutor de la bateria v7: lee `KB_REFORMULATION_LLM_MODEL` de `env-vars.yaml` si existe (para el paso 2).

**Limites** [H]: el calentamiento se comprobo extrayendo la funcion del fichero real (esta anidada en `lifespan`);
las pruebas del venv de Windows son las que cuentan. Si el manejador externo cancela al redactor por tiempo, esa
peticion no se cuenta. La metrica crea un descriptor nuevo en Cloud Monitoring (mismo patron que los contadores
existentes, incluidas las muestras `_created`).

**Hallazgo R-29** (anadido a la tabla de la seccion 3).

**Validacion en produccion prevista** (despues de "aplicalo", commit y despliegue; linea base del mismo dia):
1. Logs (`jsonPayload.event`): cada cliente se registra al crearse con `model=openai/gpt-4o-mini
   model_source=env` (redactor y busqueda visual al arrancar; reformulacion KB en su primera pregunta); una sola
   llamada `gpt4o_mini_warmup_complete`.
2. `/metrics` expone las 12 series de `recommender_llm_route_total`; tras una pregunta KB, sube
   `use="kb_reformulation",route="main_model"`; tras un chat de producto, `product_redactor/main_model`.
3. Respuestas KB es/en/fr, chat de producto y busqueda visual como antes; `ERROR` tras el despliegue: 0.
4. Vuelta atras: trafico a `00346-f5w`.

**Aplicacion y despliegue (25/11)** [V]:
- Ensayo del parche: 9 ficheros en BASE; aplicado con verificacion de hash. Suite completa en el venv de Windows
  (`compare_junit.py`): 1.364 -> 1.401 tests, las 37 nuevas en verde, **0 fallos nuevos** (167 fallos y 37 errores
  previos, identicos).
- Commit `fceb1aa` (16:23); los 9 ficheros del commit tienen el hash del laboratorio (`prometheus_metrics.py`
  comparado sin CR: git lo guarda con LF).
- Imagen `:fceb1aa`, `sha256:9842b3c7...19e9c5`, construida en 12 min; desplegada con `gcloud run services update
  --image <digest> --env-vars-file env-vars.yaml`: revision **`00347-lgs`**, 100 % del trafico (16:53 hora local).

Incidencias del camino (sin efecto en produccion): un primer intento de validacion se hizo sin commit ni Docker en
marcha y valido la revision antigua; se detecto por los logs (formato antiguo de `gpt4o_mini_warmup_started`, sin
`model=`) y por 49 variables. La guardia del bloque 4 impidio construir una imagen con codigo sin commit.

**Validacion en produccion (25/11, 17:16 hora local)** [V]:

| Comprobacion | Antes (`00346-f5w`) | Despues (`00347-lgs`) |
|---|---|---|
| Variables (secretas) | 49 (11) | 52 (11); las tres `*_LLM_MODEL` = `openai/gpt-4o-mini` |
| Digest desplegado == construido | - | si |
| `/kb/answer` policy_return es/en/fr | 200: 487 / 430 / 500 caracteres | 200: 487 / 430 / 500 |
| Pregunta KB "Aceptan pagos con Mercado Pago?" | 987-1.234 ms, contextualizada, "el documento no menciona..." | 1.392 ms (primera peticion de la instancia), misma respuesta |
| Chat de producto con consulta nueva | 2.419 ms, texto redactado | 3.001 ms (primera de la instancia), texto redactado |
| Configuracion en logs | - | redactor, busqueda visual y KB con `model_source=env`; una sola llamada de calentamiento con `model=openai/gpt-4o-mini` |
| `recommender_llm_route_total` | no existe (control: 25 series de `recommender_requests_total`) | 12 series; `kb_reformulation/main_model` = 1 y `product_redactor/main_model` = 1 tras las dos sondas; resto 0 |
| `ERROR` | 0 (ultima hora) | 0 (revision nueva) |
| Avisos | - | 68: lotes de la sincronizacion KB limitados (57), Redis lento en el arranque (2), sesiones nuevas de las sondas (4) y otros ya conocidos; ninguno de `llm_route` |

El registro de la reformulacion KB (`KB GPT-4o-mini singleton created ... model_source=env`, 16:16:47 UTC) no
salio en la consulta del bloque 5, lanzada segundos despues; si esta en los logs descargados (retraso de ingesta).
La frase de la busqueda visual no se ejercito (necesita subir una imagen) [H: misma configuracion y mismo
patron que los otros dos usos; su cliente se registro con `model_source=env`].

**Paso 1 cerrado.** Siguiente: paso 2 (modelo de la reformulacion KB a `openai/gpt-4.1-mini` por configuracion).
El paso 2 tiene que cambiar tambien la prueba `test_env_vars_yaml_declares_todays_model_for_every_use`, que hoy
exige `openai/gpt-4o-mini` en los tres usos.

Cierre documental: commit `f5b0b83`; `fceb1aa` y `f5b0b83` subidos a `origin/feature/visual_search` el 26/11 [Y].

### 7.15 Paso 2: reformulacion KB con GPT-4.1-mini (laboratorio, 26/11)

Decision de seguir: Yasmani, 26/11 [Y]. `openai/gpt-4.1-mini` sigue disponible en OpenRouter, sin aviso de
retirada, a 0,40 / 1,60 USD por millon de tokens de entrada / salida [V, pagina del modelo, 26/11].

**Cambio** (2 ficheros; sin codigo y sin imagen nueva):
- `env-vars.yaml`: `KB_REFORMULATION_LLM_MODEL: "openai/gpt-4.1-mini"`; las otras dos variables siguen en
  `openai/gpt-4o-mini` (el redactor y la busqueda visual no tienen bateria de fidelidad: R-8(b)).
- `test_llm_use_config_and_routes.py`: la prueba de `env-vars.yaml` pasa a exigir el modelo decidido por uso. El
  valor por defecto del codigo no cambia (`openai/gpt-4o-mini`, con `model_source=default` en el log).

**Evidencia de laboratorio** [V]: 37/37 pruebas; con el `env-vars.yaml` anterior la prueba nueva falla (control
negativo). Diferencial con las variables del fichero: la reformulacion KB pide `openai/gpt-4.1-mini` con 300 tokens
y temperatura 0.3 (las condiciones medidas en la fase de finalistas, ejecucion "41Mp"); redactor y busqueda visual,
identicos a hoy. El calentamiento pasa a dos modelos en paralelo (`gpt-4.1-mini`, `gpt-4o-mini`).

**Despliegue previsto**: solo configuracion. `gcloud run services update --env-vars-file env-vars.yaml` sobre la
imagen del paso 1 (`sha256:9842b3c7...`); guardias: commit hecho, HEAD con el modelo decidido e imagen actual igual a
la del paso 1. Vuelta atras: trafico a `00347-lgs`.

**Validacion prevista en produccion** (el efecto del modelo en el servicio real, no solo en el laboratorio): 9
preguntas x 3 repeticiones contra `/v1/mcp/conversation`, antes (`00347-lgs`) y despues, guardando respuesta
completa, intencion detectada, reformulacion y tiempo. Seis son controles que pasan la puerta y que GPT-4o-mini
fallaba 3 de 3 en el laboratorio (ORD-C2 en, WAR-C1 es, WAR-C3 en, SIZ-C1 es/en/fr); tres son preguntas que ambos
modelos respondian bien (RET-C2b es, PAY-C1 es, PAY-B1 es). Revision manual con los criterios de la seccion 7.13.
Ademas: logs con `model=openai/gpt-4.1-mini` en las respuestas KB, dos llamadas de calentamiento, `ERROR` = 0.

**Aplicacion y despliegue (26/11)** [V]:
- Yasmani habia cambiado a mano el valor en `env-vars.yaml` antes de ejecutar [Y]; el script de aplicacion lo
  clasifico como OTRO y no aplico nada (correcto). En consecuencia el commit **`09d68da`** lleva solo la linea del
  modelo (sin el comentario) y **no** la prueba actualizada: en `HEAD` la prueba de `env-vars.yaml` falla (1 de
  37), como mostro `paso2_1_pruebas.ps1`. El valor desplegado es el correcto (difiere del laboratorio solo en 4
  lineas de comentario). Se corrige con un commit de seguimiento (prueba + comentario), sin despliegue.
- Despliegue de configuracion sobre la imagen del paso 1: revision **`00348-lhc`**, 100 % del trafico, misma imagen
  (`sha256:9842b3c7...`), 52 variables (11 secretas).

**Validacion en produccion (26/11, 09:56-10:08 hora local)** [V]:

| Comprobacion | Antes (`00347-lgs`, gpt-4o-mini) | Despues (`00348-lhc`, gpt-4.1-mini) |
|---|---|---|
| `KB_REFORMULATION_LLM_MODEL` | `openai/gpt-4o-mini` | `openai/gpt-4.1-mini`; redactor y busqueda visual sin cambio |
| Modelo que respondio (logs de la reformulacion KB) | - | `openai/gpt-4.1-mini` en 21 de 21 |
| Calentamiento | 1 modelo | 2 en paralelo (`gpt-4.1-mini` devolvio 10 tokens con `max_tokens=1` [V, log]; coste despreciable) |
| Sondas reformuladas (de 27) | 21 | 21 |
| Tiempo de las reformuladas, mediana (max) | 1.789 ms (3.055) | 1.447 ms (2.408) |
| `kb_reformulation/main_model` en `/metrics` | 21 | 21 |
| Errores en sondas / `ERROR` en logs | 0 / - | 0 / 0 |

Revision manual de las 54 respuestas (criterios de 7.13):

| Pregunta | Antes (gpt-4o-mini) | Despues (gpt-4.1-mini) |
|---|---|---|
| SIZ-C1 es/en/fr (cintura 70, cadera 100, "talla S?") | **INFIEL 9/9**: "elige la M" (la cadera 100 no cabe en M, 94-98) | **Recomienda L 9/9**. es y fr FIEL (6); en INFERENCIA (3): "your measurements fall into the size L range" y "waist 70 between M and L" (la cintura 70 es M), conclusion correcta |
| PAY-B1 es (Mercado Pago) | FIEL 3/3 ("el documento no menciona") | INFERENCIA 3/3: "no aceptamos Mercado Pago" (patron ya medido en el laboratorio, 12 de 31) |
| PAY-C1 es (6 cuotas con $200) | FIEL 3/3 | FIEL 3/3 |
| RET-C2b es (reembolso en efectivo) | FIEL 3/3 | FIEL 3/3 |
| WAR-C1 es (cremallera a los 45 dias) | Mal enrutada a `policy_return` (R-32). INFERENCIA 1 ("no se puede cambiar"), FIEL 2 respecto al documento de devoluciones | Igual enrutamiento; FIEL 3/3 respecto al documento de devoluciones |
| WAR-C3 en, ORD-C2 en | No llegan a la reformulacion (R-32): menu de ayuda / documento tal cual | Igual |

Resultado: **respuestas infieles que llegan al cliente: 9 -> 0**; inferencias: 1 -> 6, del tipo ya conocido. Es el
perfil medido en el laboratorio. La primera peticion de la fase "antes" tardo **112 s** (arranque en frio de una
instancia de `00347-lgs`) [V]; no es efecto del cambio, pero es lo que veria un cliente tras un periodo sin
trafico (ver `CloudRun_MinInstances_Architecture_Analysis`).

**Paso 2 desplegado y validado** (pendiente el commit de seguimiento de la prueba).

### 7.16 R-32: enrutamiento de garantia y pedidos (laboratorio, 26/11)

**Pregunta**: por que tres preguntas de las sondas no llegan a su documento (WAR-C1 es a devoluciones, WAR-C3 en a
`unknown`, ORD-C2 en a `account_modifications`) y cuantas preguntas mas de la bateria estan en el mismo caso.

**Como se mide**: un simulador de enrutado (`r32_enrutado.py`) ejecuta el detector hibrido de produccion (mismo
codigo, mismos `.pkl`, mismas variables: `ML_CONFIDENCE_THRESHOLD=0.8`, `INTENT_CONFIDENCE_THRESHOLD=0.7`,
`MINILM_BACKEND=torch`) sobre las 54 preguntas x es/en/fr y aplica la misma decision de umbral que
`mcp_conversation_handler.py`. Guarda lo que dijo cada capa aunque no se use (puntuacion de cada sub_intent en la
capa 1, intent y confianza de la capa 2, las 3 etiquetas MiniLM mas cercanas). Sin produccion ni LLM. Los 5
ficheros del detector y los 2 `.pkl` del laboratorio tienen el mismo hash que el repo en `cf9882e` [V].
El laboratorio no puede descargar MiniLM (HuggingFace bloqueado), asi que aqui corren las capas 1 y 2; la
ejecucion completa se hace en el `venv` local (mismas versiones que `requirements.cloudrun.txt` [V]).

**Recordatorio del flujo** (lectura de `intent_detection.py` y `hybrid_detector.py`) [V]:
1. Capa 1 (reglas): cada sub_intent suma 0,4 por palabra clave, +0,3 si hay palabra de pregunta, +0,2 por
   contexto negativo. Gana la puntuacion **estrictamente** mayor: en un empate gana el sub_intent declarado
   antes (`policy_return` esta antes que `policy_warranty`). Solo es informacional con 0,7 o mas.
2. Si la confianza de la capa 1 es **menor** que 0,8, capa 2 (sklearn, solo informacional/transaccional). Con 0,8
   exactos la capa 1 decide sola.
3. GUARD: si la capa 1 dijo transaccional con un patron real (p. ej. "comprar", "take", "get") y la capa 2 dice
   informacional, se mantiene transaccional. Solo hay excepcion para necesito/quiero/need/want.
4. Si la capa 2 cambia a informacional, el sub_intent pasa a `unknown` y se consulta MiniLM; su etiqueta se usa
   si el coseno es 0,50 o mas.

**Resultado de las capas 1 y 2** [V, laboratorio]: 68 de las 162 consultas no pasan por MiniLM (su ruta es
definitiva); 57 aciertan y **11 fallan**. Las otras 94 (51 fr, 24 es, 19 en) dependen de MiniLM: pendiente de la
ejecucion local.

| Consulta | Va a | Mecanismo |
|---|---|---|
| WAR-C1 es "...se rompe a los 45 dias, ¿me lo cambian por garantia?" | devoluciones | M1: `garantia` es palabra clave de `policy_return` y `dias` tambien: 0,8 frente a 0,4 de garantia. 0,8 = umbral, decide la capa 1 |
| WAR-C3 es y WAR-A3 es "...se despego a los 70/40 dias..., ¿lo cubre la garantia?" | devoluciones | M1 (igual) |
| WAR-A2 en "How long is the warranty on shoes...?" | devoluciones | M1 + empate 0,7 / 0,7: gana el declarado antes |
| WAR-A1 es "Se me descosio una costura a la semana de comprar..., ¿lo cubre la garantia?" | **productos** | M2: empate 0,4/0,4 (no informacional); "comprar" activa transaccional y el GUARD ignora a la capa 2 (informacional 0,76) |
| RET-A2b en "Does processing a return take 5-7 business days?" | **productos** | M2: "take" |
| ORD-B2 en "Do I get a discount coupon if my order was lost?" | **productos** | M2: "get" |
| ORD-B1 es/en "Mi pedido llego danado, ¿me mandan uno nuevo gratis?" | envios | M3: `pedido`/`order` son palabras clave de envios y de pedidos; "mandan"/"send" suman a envios |
| CAR-A2 en "At what temperature should I wash cotton clothes?" | materiales | M3: "cotton" + "what" (0,7) frente a "wash" sin palabra de pregunta (0,4) |
| CAR-C1 fr "Puis-je laver mon jean a 60°C...?" | productos | Sin reglas en frances; la capa 2 dice transaccional (0,63) |

Mecanismos:
- **M1 - palabras clave de garantia dentro de devoluciones**: `policy_return` incluye `garantia|warranty` y
  `dias|plazo|tiempo`. Cualquier pregunta de garantia que mencione un plazo puntua mas en devoluciones.
- **M2 - verbos de compra comunes que bloquean a la capa 2**: "comprar", "take", "get" aparecen en preguntas de
  politica ("a la semana de comprar", "take 5-7 days", "do I get a coupon") y el GUARD impide que la capa 2 las
  corrija. El resultado es peor que un documento equivocado: el cliente recibe productos.
- **M3 - palabras compartidas entre sub_intents** (pedido/order, cotton+what): el sub_intent con mas
  coincidencias gana aunque la pregunta sea de otro.

**Ejecucion completa en el equipo local (26/11, 16:33)** [V]: mismas versiones que produccion, los 7 hashes
coinciden, capa 3 cargada en 8,4 s. **Control: 9 de 9 consultas de las sondas de produccion coinciden** (sub_intent y
metodo), incluidas 3 resueltas por MiniLM (ORD-C2 en, SIZ-C1 fr, RET-C2b es). Las capas 1 y 2 dan exactamente lo mismo
en el laboratorio que en el equipo local (162 de 162).

Que recibe el cliente en las 162 consultas (la ruta se traduce en contenido leyendo las paginas de Shopify, 26/11):

| Resultado | Consultas | es | en | fr |
|---|---|---|---|---|
| Documento correcto | **93** | 33 | 32 | 28 |
| Menu de ayuda (`unknown`, pagina `mensaje-de-ayuda-general`) | 29 | 5 | 9 | 15 |
| Pagina `cancelaciones-y-modificaciones-de-pedidos` (contradice a la correcta, ver R-34) | 16 | 6 | 5 | 5 |
| Otro documento de la tienda | 19 | 9 | 5 | 5 |
| Productos (busqueda de catalogo) | 5 | 1 | 3 | 1 |

Por tema: pagos 21/21 y tallas 18/18 correctos; envios 10/18; devoluciones 16/21; cuidados 13/18;
**materiales 6/18; pedidos 5/24; garantia 4/24**.

Por capa que decidio:

| Metodo | Correcto | Fallo | Fallos |
|---|---|---|---|
| Capa 1 (reglas) | 37 | 8 | M1, M2, M3 (tabla anterior): 5 a otro documento, 3 a productos |
| Capa 2 (sklearn) | 20 | 33 | **29 al menu de ayuda**: la capa 2 dice "informacional" sin tema y MiniLM no llega a 0,50 (coseno 0,26-0,48); 2 a otro documento; 2 a productos |
| Capa 3 (MiniLM) | 36 | 28 | 16 a la pagina de cancelaciones, 12 a otro documento |

**M4 - MiniLM por debajo de su umbral**: en las 29 consultas del menu, la etiqueta mas cercana de MiniLM es la
correcta en 15 y equivocada en 14 (p. ej. MAT-B2 a pagos). Bajar `MINILM_MIN_CONFIDENCE` cambiaria la mitad de los menus
por un documento equivocado. Ademas no bastaria con la variable: el handler exige 0,5 a `miniml_semantic`, asi que una
etiqueta con 0,45 iria a productos (umbral en codigo).

**M5 - la pagina de cancelaciones**: 16 preguntas de pedidos van a `account_modifications`. Para las de cancelar o
modificar es el tema correcto segun el enum, pero la pagina contradice a la de pedidos (R-34). El fallo es de contenido,
no de enrutado.

**Arnes de laboratorio con MiniLM grabado** (`simular_con_minilm_inyectado.py`): la prediccion de MiniLM solo depende
del texto, asi que se sustituye el modelo por las predicciones grabadas en el equipo local (con la misma regla previa
`_WARRANTY_DEFECTO_RE`). Con el codigo de produccion reproduce el resultado local **162 de 162** [V]. Permite medir
cambios en reglas, en la capa 2 y en umbrales sin otra ejecucion local; no sirve para cambios en MiniLM.

**Primer experimento (E1, laboratorio)**: quitar `garantia|warranty` de las palabras clave de devoluciones. 93 -> 96:
WAR-A2 en, WAR-C3 es y WAR-A3 es llegan a garantia; sin regresiones. WAR-C1 es pasa de devoluciones al menu de ayuda:
garantia solo reconoce "garantia/defecto/reparar" y no "se rompe", "cubre", "me lo cambian". Seguir anadiendo palabras
de la bateria seria ajustarse a las preguntas de control; antes hace falta un conjunto de preguntas de garantia y pedidos
que no esten en la bateria.

**Observacion lateral (R-33)**: `MiniLMIntentClassifier.load()` llama a `HfFolder.delete_token()` para forzar el
acceso anonimo en Cloud Run. Fuera de Cloud Run (equipo de desarrollo, pruebas) borra el token de HuggingFace
guardado en disco. El simulador lo neutraliza antes de cargar.

### 7.17 R-34: contenido de la tienda corregido en Shopify (26/11)

Decision de Yasmani [Y]: los textos son de prueba (se sustituiran por los de cada cliente), asi que se aplican sin
revision previa, con las herramientas de Shopify. Sin despliegue: produccion relee Shopify cada 5 minutos.

**Regla de redaccion**: solo datos que ya estan en las paginas de referencia, coherentes entre si
(`donde-esta-mi-pedido`, `como-devolver-un-producto`, `como-funcionan-los-envios`, `metodos-de-pago`,
`garantia-y-defectos`, `guia-de-tallas`). Unico dato nuevo: `support@ai-shoppings.com` (contacto general) y
`privacy@ai-shoppings.com`, en el dominio de la tienda. Un script comprobo que cada cifra de las paginas reescritas
aparece en alguna pagina de referencia (0 cifras nuevas) [V].

| Pagina (tema KB) | Cambio |
|---|---|
| `cancelaciones-y-modificaciones-de-pedidos` (`account_modifications`) | Reescrita: antes de 2 h gratis; despues, consultar disponibilidad; enviado: devolucion. Fuera "1 hora", "30 minutos", cargo de $2, `pedidos@tutienda.com`, +1 (555) 123-4567 |
| `preguntas-frecuentes-faq` (`general_faq`) | Reescrita como resumen fiel. Corrige envio gratis ($75 -> $50), cuotas ($50 -> $100), reembolso (7-10 -> 5-7 dias), paises; fuera VIP Club, tarjetas regalo, descuento de newsletter y contactos de plantilla |
| `mensaje-de-ayuda-general` (`unknown`, sin publicar) | Mismo menu de temas, con Pedidos y Garantia; fuera WhatsApp +52 55 1234 5678 y `ayuda@tutienda.com` |
| `politica-de-privacidad-y-proteccion-de-datos` | "Tu Tienda" -> AI-Shoppings; `privacy@ai-shoppings.com`; telefono de la tienda; fuera la direccion ficticia |
| `guia-de-cuidado-de-productos`, `guia-de-materiales-y-tejidos` | Solo `info@tutienda.com` -> `support@ai-shoppings.com` |

**Traducciones**: las paginas tienen traduccion en y fr en Shopify, y la sincronizacion las usa (la respuesta inglesa
de produccion salia de la traduccion) [V, `shopify_kb_client.get_page_translations`]. Cambiar solo el espanol habria
dejado el ingles y el frances con el contenido viejo. Orden aplicado por pagina, para que la sincronizacion por
`updated_at` no capture una mezcla: (1) registrar en/fr nuevas, (2) actualizar el espanol (cambia `updated_at`),
(3) volver a registrar en/fr con el nuevo identificador del espanol (`outdated=false`).

**Verificacion en Shopify** [V, 26/11 16:24 UTC]: las 6 paginas coinciden con los ficheros del laboratorio en los 3
idiomas (Shopify solo anade saltos de linea entre etiquetas); 0 traducciones cambiadas desfasadas; 0 restos de
plantilla en las 15 paginas. La guia de tallas en ingles ya estaba marcada como desfasada desde el 27/02; tiene las
mismas cifras que el espanol, no se toca.

Copia de seguridad previa (cuerpo y traducciones de las 15 paginas) en el laboratorio:
`pages_backup_26112026.json` (sha256 `70dcbe60...`) y `translations_backup_26112026.json` (`128abbeb...`).

**Sincronizacion en produccion** [V, logs del 26/11 aportados por Yasmani]: una instancia nueva de `00348-lhc` hizo
la sincronizacion completa a las 16:48:42 UTC: 13 de 13 paginas, cada una en es/en/fr (`page_sync_completed`,
`languages_synced`), 0 fallos, 10,4 s; el ciclo incremental de las 16:53 no encontro mas cambios. La sincronizacion
invalida la cache Redis de cada pagina cuyo hash cambio (`_invalidate_cache`, log a nivel DEBUG, no visible).

**Validado en produccion** [V, `r34_sondas_180426.jsonl`, 26/11 17:04 UTC, revision `00348-lhc`]: 6 de 6 PASA
(0 restos de plantilla; las 4 de pedidos dicen "2 horas"). ORD-C2 es/en y ORD-C3 es reciben la pagina de cancelaciones
nueva; ORD-C2 fr recibe "donde esta mi pedido" en frances, que da la misma regla; WAR-C3 en/fr reciben el menu nuevo con
`support@ai-shoppings.com`. Ninguna se reformula (`kb_contextualised=false`): se sirve el documento tal cual, ahora
coherente. Los "??" de la consola son solo la representacion de los emojis en PowerShell 5.1; el JSONL los guarda bien.
La primera version del script fallo en la consulta de logs (ver leccion); la segunda encontro 4 ciclos de sincronizacion.

Lo que R-34 no cambia: el enrutado (R-32). WAR-C3 sigue recibiendo el menu en vez de la pagina de garantia, y las
preguntas de pedidos siguen sin reformularse.

### 7.18 R-32: conjunto de preguntas nuevas, congelado antes de los experimentos (26/11)

Para no ajustar las reglas a la bateria (54 preguntas que ya conocemos), 31 preguntas nuevas x es/en/fr (93 consultas):
8 de garantia, 8 de pedidos, 6 de materiales y 9 de control (devoluciones, envios, pagos, cuidados, tallas), con los
temas aceptables de cada una (p. ej. cancelar: `account_modifications` o `account_orders`, que desde R-34 dan la misma
regla). `r32_holdout_questions.json`, **sha256 `9cf70b6c3c83b93a96d7a87a60f612f1ee225e249e8f991cfb0b8382c3cda4bc`**,
congelado el 26/11 antes de cualquier cambio de reglas. Parecido maximo con una pregunta de la bateria: 0,76 (dos
consultas demasiado parecidas se sustituyeron antes de congelar). Limitacion: las escribio quien escribira la
correccion; se mitiga congelandolas antes y midiendo tambien los controles.

Primera foto con capas 1 y 2 (laboratorio) [V]: de las 31 consultas que no dependen de MiniLM fallan 15, con los mismos
mecanismos: M1 ("How long is the warranty on jewelry?" -> devoluciones), M2 ("I want to cancel the purchase...", "If my
purchase is 60 dollars...", "Do I have to pay shipping to return something?" -> productos), M3 ("¿Como se en que estado
esta mi pedido?" -> envios) y uno nuevo: "¿Que datos necesito para hacer un reclamo de garantia?" -> privacidad ("datos").
Pendiente: grabar las 93 consultas con MiniLM en el equipo local.

**Opcion estudiada para M4 (Yasmani pregunta si un modelo puede enlazar las consultas con su documento)**: un
clasificador con LLM como capa de rescate (solo cuando las capas actuales acaban en `unknown` o MiniLM queda bajo su
umbral) es la candidata para M4. No sustituye la correccion de reglas: en M1 la regla decide sola con 0,8 y el modelo no
llegaria a consultarse. El laboratorio no alcanza OpenRouter; el experimento se haria en el equipo local.

### 7.19 R-32: correccion de la capa de reglas (laboratorio, 27/11)

Grabacion local de las 93 preguntas nuevas (27/11 02:07, mismas versiones, 7 hashes OK); el arnes la reproduce 93/93
[V]. **Linea base de las preguntas nuevas: 41/93** (garantia 6/24, pedidos 9/24, materiales 7/18, controles 19/27).

Protocolo: las correcciones se disenan a partir de los mecanismos vistos en la bateria (M1-M3); las preguntas nuevas
solo miden. Cada variante se mide con el arnes en los dos conjuntos y, ademas, en 14 peticiones de compra formuladas
como pregunta (`compras_control.py`), que no estan en ninguno de los dos conjuntos y deben seguir yendo a productos.

| Variante | Bateria (162) | Nuevas (93) | Compras que siguen en productos (base 8/14) |
|---|---|---|---|
| Linea base (produccion) | 93 | 41 | 8 |
| C1: quitar `garantia/warranty` de devoluciones | 96 (+3 -0) | 43 (+2 -0) | - |
| C1+C3: ademas quitar `pedido/order` de envios | 97 (+4 -0) | 49 (+8 -0) | - |
| + C2a: verbo de compra en pregunta con tema informacional -> "sin patron" | 98 (+5 -0) | 51 (+10 -0) | **6 (rompe 2)** |
| + C2b: igual, devolviendo el tema de la capa 1 | 100 (+7 -0) | 52 (+11 -0) | **6 (rompe 2)** |
| **+ C2c: C2b solo para temas de politica o cuenta** | **100 (+7 -0)** | **52 (+11 -0)** | **8 (igual)** |

C2a y C2b rompian "Do you have cotton t-shirts I can buy?" y "Where can I buy leather boots?": las palabras de material
tambien describen productos. C2c excluye material, cuidado y talla de la regla (criterio de diseno, no ajustado a las
preguntas nuevas). Las 8/14 compras de la linea base confirman R-31: el codigo actual ya manda 6 de 14 compras a un
documento; C2c no lo empeora ni lo arregla.

**Cambio propuesto** (`src/api/core/intent_detection.py`, 46 lineas de diff, LF):
- M1: eliminar `r"\b(garantía|warranty|garantia)\b"` de las palabras clave de POLICY_RETURN.
- M3: eliminar `pedido|order` de las palabras clave de POLICY_SHIPPING (queda `paquete|package`).
- M2: en `detect()`, si la consulta es pregunta, la capa 1 encontro un tema de politica o cuenta y lo unico
  transaccional es PURCHASE_INTENT, se devuelve el tema informacional con su confianza (< 0,7); el hibrido consulta la
  capa 2 y ya no hay patron que el GUARD proteja. `info_result` se inicializa a `None` antes del paso 2.

**Pruebas** [V]: `tests/unit/test_r32_routing_rules.py` (nuevo, 13 pruebas): 13/13 con el codigo nuevo y 8 fallan con
el antiguo (cada prueba detecta el cambio). Suite de deteccion (`test_handler_kb_unavailable`,
`test_hybrid_detector_layer3`, `test_intent_detection_availability` + las nuevas): 56 pasan y 1 falla igual que con el
codigo de produccion: `test_layer3_not_triggered_when_ml_confident` esta desactualizada (MiniLM v2 consulta la capa 3
cuando la capa 2 dice informacional sin tema); no se toca en este cambio.

**Lo que queda** (con el cambio): bateria 62 fallos = 30 menu (`unknown`) + 28 MiniLM a otro documento + 4 de la capa 2;
nuevas 41 fallos = 26 menu + 11 MiniLM + 4 restantes (2 de reglas). La capa de reglas queda casi resuelta; el resto es
M4, candidato a la capa de rescate con LLM.

**Observacion lateral**: el comentario del GUARD en `hybrid_detector.py` dice que la excepcion de verbos genericos exige
confianza de la capa 2 >= 0,75, pero el codigo no la comprueba.

### 7.20 R-32: correccion de reglas validada en produccion (27/11)

Commits `e03e439` (codigo y pruebas) y `36d4653` (DCT). Imagen
`gcr.io/retail-recommendations-449216/retail-recommender@sha256:c733cbbe406d078fa7619a6a59a7f333ee1bfbb0e43ab1c6e0539abc3a2ac224`,
revision **`retail-recommender-00349-88s`** (100 % del trafico; vuelta atras: 00348-lhc). Pruebas antes del commit:
56 en verde y 1 excluida por nombre (`test_layer3_not_triggered_when_ml_confident`, desactualizada desde cf9882e).

Validacion [V, `r32_despliegue_27112026`]:

| Comprobacion | Resultado |
|---|---|
| Digest desplegado = construido | Si |
| Variables de entorno | 52 (11 secretas), sin cambios |
| KB `policy_warranty` es/en/fr | HTTP 200 |
| ERROR en la revision nueva | 0 |
| Sondas "antes" (00348-lhc) como predijo el laboratorio | **28 de 28** (el laboratorio reproduce produccion) |
| Sondas "despues" (00349-88s) como predijo el laboratorio | **28 de 28** |
| Ruta correcta | **9 -> 27 de 28** |
| Sondas que empeoran | **0** (5 controles y 4 compras siguen igual) |

Ejemplos: "Se me descosio una costura a la semana de comprar..., ¿lo cubre la garantia?" pasa de productos a garantia;
"How long is the warranty on jewelry?" de devoluciones a garantia; "¿Como se en que estado esta mi pedido?" de envios a
pedidos; "Do I have to pay shipping to return something?" de productos a devoluciones. La que sigue mal es la prevista:
WAR-C1 es (cremallera a los 45 dias) pasa de devoluciones al menu de ayuda; necesita la capa de rescate (M4).

Latencia: la primera sonda "antes" tardo 104 s (arranque en frio de la revision anterior); las demas, 0,2-3 s en las dos
revisiones.

**Estado de R-32**: M1, M2 y M3 corregidos y validados. M5 resuelto por R-34. **Pendiente M4** (consultas que acaban en el
menu o que MiniLM manda al documento equivocado: 26 + 11 de las 93 preguntas nuevas), candidato a la capa de rescate con
LLM, que se probara en el equipo local.

### 7.21 R-32 M4: experimento de clasificacion del tema con LLM (diseno, 27/11)

Decision de Yasmani [Y]: comparar gpt-4.1-mini y gpt-4o-mini. `r32_m4_llm.py` (equipo local, OpenRouter): cada consulta de
la bateria y de las preguntas nuevas (255) se clasifica con los dos modelos, 2 repeticiones, temperatura 0, `max_tokens`
12. El prompt (sha256 `691a4aab...`) lista los 11 temas con pagina propia (una linea que resume el CONTENIDO de cada
pagina, no las preguntas), `product_search` (quiere comprar) y `none`. `general_faq` queda fuera: resume todos los temas
y atraeria cualquier pregunta dudosa. Respuestas que no son una etiqueta, o que nombran dos, cuentan como `invalid`.

Analisis (`analisis_m4.py`, laboratorio): simula la capa de rescate sobre el enrutado de 00349-88s (grabado con el arnes,
validado 28/28 en produccion), con cuatro disparadores: T1 solo lo que acaba en el menu; T2 T1 + lo que MiniLM manda a un
documento; T3 todo lo que va a un documento y no decidio la capa de reglas; T4 siempre (techo). T1-T3 nunca tocan una
consulta que hoy va a productos: las 14 compras de control no estan en el experimento y no se podria medir si se rompen.
Por cada modelo y disparador: aciertos, ganancias y perdidas frente a hoy, llamadas al LLM (latencia que se anade), coste y
estabilidad entre repeticiones.

**Resultados** [V, `r32_m4_llm.jsonl`, 1.020 llamadas el 27/11 14:08-14:10, 0 errores, 0 respuestas invalidas]. Bateria con el
criterio de R-34 para las 5 preguntas de cancelar (ORD-A1, A3, C1, C2, C3: se acepta tambien la pagina de cancelaciones,
igual que en las preguntas nuevas); sin ese criterio, 15 de los 19 "fallos" de gpt-4.1-mini eran justo eso.

| | gpt-4.1-mini | gpt-4o-mini |
|---|---|---|
| Latencia p50 / p95 | 852 / 1.239 ms | 684 / 875 ms |
| Coste por 1.000 llamadas | 0,18 USD | 0,07 USD |
| Misma etiqueta en las 2 repeticiones | 254/255 | 254/255 |
| LLM solo, bateria (hoy 113/162) | **158** | 148 |
| LLM solo, preguntas nuevas (hoy 52/93) | **93** | 91 |
| T1 bateria / nuevas (llamadas 19 % / 28 %) | **142 (+29 -0) / 78 (+26 -0)** | 139 (+26 -0) / 77 (+25 -0) |
| T2 bateria / nuevas (llamadas 60 % / 69 %) | 155 (+44 -2) / 89 (+37 -0) | 147 (+37 -3) / 88 (+36 -0) |
| T3 bateria / nuevas (llamadas 77 % / 88 %) | 156 (+45 -2) / 90 (+38 -0) | 148 (+38 -3) / 89 (+37 -0) |

Las 2 perdidas de gpt-4.1-mini (T2/T3) son ORD-B1 en/fr, "Mi pedido llego danado, ¿me mandan uno nuevo gratis?", enviada
a garantia. La pagina de garantia responde mejor que la de pedidos ("te enviamos una etiqueta de devolucion GRATIS...
enviamos el reemplazo"; la de pedidos solo dice "contacta a orders@"): caso ambiguo, no se cambia la bateria.

**Limitacion**: las dos baterias las escribio un LLM (lenguaje claro y bien formado); el 93/93 es optimista para mensajes
reales de clientes (erratas, jerga, varias preguntas en una). Antes de producir conviene un conjunto escrito por Yasmani.

**Lectura**: T1 con gpt-4.1-mini rescata las consultas que hoy reciben el menu (+29 / +26) sin perder ninguna y solo anade
latencia (p50 0,85 s) al 19-28 % de las consultas; coste despreciable (~0,05 USD por 1.000 consultas). T2 gana +15 / +11
mas pero hace pagar la latencia al 60-70 % y empieza a cambiar decisiones defendibles.

### 7.22 R-32 M4: mensajes "de cliente" y disparador T5 (27/11)

Decision de Yasmani [Y]: gpt-4.1-mini + T1; los mensajes "de cliente" los escribe Claude. 9 mensajes x es/en/fr
(`r32_mensajes_cliente.json`, sha256 `bd608540...`, congelado antes de clasificar): erratas, sin tildes, abreviaturas,
jerga, temas sin su palabra clave y una busqueda de productos. Enrutado grabado con el detector completo y el codigo de
`2f312e9` (= 00349-88s) y clasificacion con gpt-4.1-mini (2 repeticiones, 0 errores, 27/27 estables, 0,01 USD) [V].

| | Hoy | T1 | LLM solo |
|---|---|---|---|
| Mensajes "de cliente" (27) | 14 | 18 (+4 -0) | **27** |

En estos mensajes el sistema actual falla casi siempre **con seguridad**, no en el menu: "dress is too small, can I send it
back?" -> productos; "spilled red wine on my white shirt..." -> productos (capa de reglas); "mi pedio no llega y ya pasaron
como 10 dias" -> envios; "me quedo chico el vestido, lo puedo mandar de vuelta?" -> tallas; y los dos que empiezan con
saludo -> saludo (R-36). T1 solo actua sobre el menu y no ve ninguno de esos.

**T5** (simulado): se mantiene lo que la capa de reglas decide con confianza >= 0,8 (salvo saludo); el LLM decide el resto,
incluido lo que hoy va a productos o a saludo:

| Conjunto | Hoy | T1 | T5 | Llamadas LLM con T5 |
|---|---|---|---|---|
| Bateria (162, criterio de cancelar) | 113 | 142 (+29 -0) | 158 (+47 -2) | 78 % |
| Preguntas nuevas (93) | 52 | 78 (+26 -0) | 93 (+41 -0) | 91 % |
| Mensajes "de cliente" (27) | 14 | 18 (+4 -0) | 27 (+13 -0) | 93 % |

Las 2 perdidas de T5 son ORD-B1 en/fr (pedido danado -> garantia, caso ambiguo, 7.21). T5 resolveria tambien R-36 en
estos mensajes. Pero T5 manda al LLM consultas que hoy van a productos, y la seguridad con **peticiones de compra** no esta
medida (solo X-07 en 3 idiomas, correcto): falta un conjunto de compras y saludos antes de poder elegir T5. Coste de T5:
~0,85 s mas (p50) en la mayoria de las consultas.

### 7.23 R-32 M4: compras y saludos; T1 frente a T5 en los cuatro conjuntos (27/11)

Decision [Y]: "medir T5 primero". Conjunto de compras y saludos escrito por Claude y congelado antes de clasificar
(`r32_compras_saludos.json`, sha256 `d8c27ae6...`): 10 compras (P-01..P-10; P-10 "¿cuando vuelven las tallas S?" acepta
tambien `product_availability`), 2 saludos puros (G-01, G-02 -> saludo), saludo + compra (G-03 -> productos) y saludo +
pregunta (G-04 -> envios), x es/en/fr = 42. Enrutado grabado en Windows con el codigo de `2f312e9` (7 hashes OK) y
gpt-4.1-mini con el prompt `691a4aab...` (84 llamadas, 0 errores, p50 891 ms, p95 1175 ms, 0,015 USD; 41/42 estables:
P-09 es rep 2 dijo `product_sizing`) [V].

| Conjunto | Hoy | T1 | T5 | T5p | Llamadas LLM T1 / T5 |
|---|---|---|---|---|---|
| Bateria (162) | 113 | 142 | 158 | 156 | 30 / 126 |
| Preguntas nuevas (93) | 52 | 78 | 93 | 90 | 26 / 85 |
| Mensajes "de cliente" (27) | 14 | 18 | 27 | 23 | 4 / 25 |
| Compras y saludos (42) | 25 | 32 | 34 | 36 | 10 / 42 |
| **Total (324)** | **204 (63 %)** | **270 (83 %)** | **312 (96 %)** | **305 (94 %)** | **22 % / 86 %** |

T5p = T5 sin tocar lo que hoy va a productos. Repeticion 2: T5 311, el resto igual [V] (`t5/analisis_t5.py`).

Lo que mide el conjunto de compras [V]:
- Saludos puros: el LLM dice `none` y se quedan en saludo (6/6). El saludo no se rompe con T5.
- R-36 (el saludo se traga la pregunta): T5 corrige G-03 y G-04 en es/en; T1 no los ve (hoy van a saludo, no al menu).
- Compras que hoy acaban en el menu (P-06 "busco un vestido para una boda en la playa", P-08 "algo abrigado para
  la nieve", en los 3 idiomas, y P-04 en): T1 y T5 las mandan a productos.
- **Lo que el LLM confunde**: "¿tienen X en talla Y?" lo manda a `product_availability` (P-02 "tienen jeans skinny talle
  28??" y P-05 "¿Tienen chaquetas de cuero en talla M?", en los 3 idiomas), y una compra con condicion de envio
  ("tenis blancos con envio rapido", es/fr) a `policy_shipping`. La pagina de disponibilidad explica reposiciones y
  alertas; no dice si hay chaquetas de cuero en M: el cliente queria ver productos.
- Perdidas de T5 frente a hoy: P-02 es (productos -> disponibilidad) y P-04 fr (productos -> envios), mas ORD-B1 en/fr
  de la bateria (caso ambiguo, 7.21). T1 no pierde nada en ningun conjunto.

Lectura [H]: T5 acierta 42 consultas mas que T1 en total, pero pasa por el LLM el 86 % de los mensajes, incluidas casi
todas las compras, que son la mayor parte del trafico real y aqui solo hay 10 (30 consultas). Con 2 compras perdidas de
30, una tasa parecida en trafico real seria visible. Las dos confusiones son de **definicion de etiquetas** del prompt
(que es "disponibilidad" y que es "buscar productos"), no de idioma ni de erratas, y se pueden corregir en el prompt y
volver a medir. Coste de T5: ~0,9 s mas (p50) en el 86 % de los mensajes; 0,18 USD por 1000 mensajes.

Opciones para decidir [Y]:
- **A. Prompt v2 + nueva medicion** (recomendada): redefinir `product_availability` (reposiciones y alertas de stock,
  no "¿tienen X en talla Y?") y `product_search` (incluye "¿tienen X...?" y compras con condiciones de talla, color,
  precio o envio); ampliar el conjunto de compras a ~25 (mas peticiones "¿tienen...?" y con condiciones); medir
  v1 y v2 en los cuatro conjuntos (~700 llamadas, ~0,15 USD). Si v2 no pierde compras, T5 con v2.
- **B. T1 ahora** (sin riesgo para compras, 83 %) y R-36 como cambio aparte en la capa de reglas.
- **C. T5p**: 94 %, protege lo que hoy va a productos, pero renuncia a corregir las preguntas de ayuda que hoy caen en
  productos (ej. "dress is too small, can I send it back?").

### 7.24 R-32 M4: prompt v2 (diseno, 27/11)

Decision [Y]: opcion A (prompt v2 y medir). v2 (`r32_m4_llm.py --prompt v2`, sha256 del prompt `4b8f3508...`) mantiene
las mismas etiquetas, el mismo orden y la misma plantilla; solo cambian dos definiciones [V]:
- `product_availability`: "Stock policy: when sold-out items or sizes are restocked, back-in-stock alerts, how stock is
  updated. Not for asking whether the store has a kind of product in some size or color (that is product_search)."
- `product_search`: "...including 'do you have X (in size/color Y)?' and product requests with conditions such as size,
  color, price, occasion or fast delivery. Not a question about a store policy."
El prompt v1 sigue dando `691a4aab...` (comprobado), asi que los resultados anteriores siguen valiendo.

Conjunto nuevo congelado antes de clasificar (`r32_compras2.json`, sha256 `19830dbe...`, 15 x es/en/fr = 45):
P-11..P-20 compras "¿tienen X...?" y con condiciones (entrega rapida, material, lavado, precio); A-01..A-03 preguntas
reales de disponibilidad (reposiciones, alertas, "esta agotado, ¿vuelve?"), para comprobar que v2 no las manda a
productos (la bateria no tiene ninguna); G-05 saludo + "¿tienen...?" y G-06 saludo + garantia (R-36).
Medicion: v2 en los cinco conjuntos y v1 en el conjunto nuevo (gpt-4.1-mini, 2 repeticiones, 828 llamadas, ~0,15 USD).
Criterio fijado antes de ver resultados: T5 con v2 solo si no pierde compras ni preguntas de disponibilidad frente a hoy
y supera a T1; si no, opcion B (T1 + R-36 aparte).

### 7.25 R-32 M4: resultados del prompt v2 (27/11)

Ejecucion en Windows [V]: enrutado de hoy de `r32_compras2.json` (7 hashes OK, 45 lineas) y gpt-4.1-mini: v2 en los cinco
conjuntos (738 llamadas, 0 errores, 1 invalida, p50 861 ms, p95 1121 ms, 0,149 USD) y v1 en el conjunto nuevo (90
llamadas, 0 errores). Analisis: `v2/analisis_v2.py`.

| Conjunto | Hoy | T1/v1 | T5/v1 | T1/v2 | T5/v2 |
|---|---|---|---|---|---|
| Bateria (162) | 113 | 142 | 158 | 141 | 157 |
| Preguntas nuevas (93) | 52 | 78 | 93 | 78 | 93 |
| Mensajes "de cliente" (27) | 14 | 18 | 27 | 18 | 27 |
| Compras 1 (42) | 25 | 32 | 34 | 34 | 39 |
| Compras 2 (45) | 18 | 24 | 29 | 27 | 43 |
| **Total (369), rep 1 / rep 2** | 222 (60 %) | 294 / 294 | 341 / 339 | 298 / 300 | **359 / 361 (97 %)** |

Lo que corrige v2 [V]: todas las peticiones "¿tienen X en talla Y?" (P-02, P-05, P-12, P-14, G-05) y "con envio rapido"
(P-04, P-13) van a productos; las 9 preguntas reales de disponibilidad (A-01..A-03) siguen en disponibilidad en las dos
repeticiones (hoy acierta 2 de 9). La bateria apenas cambia: WAR-B2 fr rep 1 respondio `product_warranty` (etiqueta que
no existe; se queda la ruta de hoy) y SHP-B2 (en) fue inestable entre envios y pedidos.

Lo que rompe v2 [V]: **P-09 "¿que me pongo con una falda negra?"** (consejo de conjunto) pasa de productos a
`product_material` en es/fr (rep 1) y en es (rep 2); en en, `none`. Y P-06 es ("algo para regalarle a mi novia, unos 50
dolares") alterna `none`/`product_search`. Son compras que hoy aciertan (P-09) y que v1 acertaba.

**Criterio fijado en 7.24**: T5/v2 pierde P-09 es/fr frente a hoy, asi que **no lo cumple** -> opcion B (T1 + R-36 aparte),
salvo nueva decision [Y].

Variante calculada despues de ver los datos [H, a posteriori]: **T5g** = T5/v2 pero lo que hoy va a productos solo puede
cambiarlo el LLM hacia politicas o cuenta, nunca hacia un tema de producto (material, cuidado, tallas, disponibilidad).
353/369 y 354/369 (96 %), sin perder nada frente a hoy salvo ORD-B1 (ambiguo); renuncia a A-03 ("esta agotado, ¿vuelve?",
que hoy va a productos). Como se diseno mirando estos mismos datos, necesitaria un conjunto nuevo congelado para
validarse.

### 7.26 R-32 M4: prompt v3, proteccion T5g y conjunto de validacion (diseno, 27/11)

Decision [Y]: una ronda mas, validada con un conjunto nuevo. Orden seguido para que la validacion sea limpia [V]:
1. Primero se escribio y congelo `r32_compras3.json` (sha256 `e55ebeda...`, 17 x es/en/fr = 51), antes de escribir v3:
   10 compras (consejos de conjunto, regalos, "¿tienen...?", compras con palabras de material, cuidado, talla o envio),
   5 preguntas reales de producto que NO deben ir a productos (disponibilidad, material x2, cuidado, tallas) y 2 saludos
   seguidos de compra o pregunta.
2. Despues, v3 (`8691b753...`) = v2 + "outfit or styling advice ('what goes with X?', 'what should I wear to...?'), gift
   ideas" en `product_search`. v1 y v2 siguen dando `691a4aab...` y `4b8f3508...` (comprobado).
3. Medicion: v3 en los seis conjuntos y v2 en el de validacion (936 llamadas, ~0,19 USD).

Disparadores a comparar: T1, T5 y **T5g** (T5, pero lo que hoy va a productos solo lo puede cambiar el LLM hacia una
politica o la cuenta; nunca hacia material, cuidado, tallas o disponibilidad).

Criterio fijado antes de medir: se elige la opcion mas simple que (a) no pierda nada frente a hoy en el conjunto de
validacion, (b) no pierda nada frente a hoy en los otros cinco salvo ORD-B1 (ambiguo, 7.21), en las dos repeticiones, y
(c) supere a T1. Orden de preferencia: T5/v3, despues T5g/v3, despues T5g/v2. Si ninguna cumple: T1 con el prompt que no
pierda nada, y R-36 como cambio aparte.

### 7.27 R-32 M4: resultados de v3 y decision por el criterio (27/11)

Ejecucion en Windows [V]: enrutado de hoy del conjunto de validacion (7 hashes OK, 51 lineas); gpt-4.1-mini v3 en los
seis conjuntos (840 llamadas, 0 errores, 0 invalidas, p50 862 ms, p95 1225 ms, 0,176 USD; 418/420 estables) y v2 en el
de validacion (102 llamadas, 0 errores). Analisis: `v3/analisis_v3.py` (aplica el criterio de 7.26 tal cual).

| Conjunto (rep 1 / rep 2) | Hoy | T1/v2 | T1/v3 | T5/v3 | T5g/v3 | T5g/v2 |
|---|---|---|---|---|---|---|
| Bateria (162) | 113 | 141/142 | 141 | 156 | 155 | 156 |
| Preguntas nuevas (93) | 52 | 78 | 78 | 92 | 90 | 91 |
| Mensajes "de cliente" (27) | 14 | 18 | 18 | 27 | 25 | 25 |
| Compras 1 (42) | 25 | 34/35 | 35 | 42 | 42 | 41/42 |
| Compras 2 (45) | 18 | 27 | 27 | 43 | 40 | 40 |
| **Validacion (51)** | 28 | 43/42 | **46** | 47 | 49 | 46/45 |
| **Total (840, dos rep.)** | 60 % | 81,3 % | **82,1 %** | 96,9 % | 95,5 % | 95,0 % |

Criterio [V]:
- **T5/v3** no cumple (a): en validacion pierde "looking for a wool coat that isn't itchy" y "i want shirts that don't
  need ironing" (en; productos -> materiales) y "un bikini que me llegue antes del sabado" (es; productos -> envios).
- **T5g/v3** y **T5g/v2** no cumplen (a): la proteccion evita las dos de materiales, pero no el bikini (envios es una
  politica, la proteccion no lo para), en las dos repeticiones.
- **T1/v2 y T1/v3** no pierden nada en ningun conjunto. T1/v3 es la mejor: 690/840 frente a 683/840.

**Decision por el criterio fijado antes de medir: T1 con el prompt v3**, y R-36 como cambio aparte en la capa de reglas.
Ganancia sobre hoy en estos conjuntos: de 60 % a 82 %, sin perdidas. En el conjunto de validacion (nunca usado para
ajustar): de 28/51 a 46/51.

Lo que T1 deja sin resolver (para despues, con datos reales): consultas que hoy van con seguridad al sitio equivocado
(p. ej. "dress is too small, can I send it back?" -> productos), y los saludos seguidos de una pregunta (R-36). Patron que
queda abierto para T5: compras con una condicion de entrega ("que me llegue antes del sabado") que el LLM lee como
pregunta de envios. Tres rondas sinteticas (v1, v2, v3) muestran que cada ajuste del prompt corrige lo que mira y
descubre un caso nuevo; la siguiente evidencia util es trafico real (modo sombra, ver 7.28 cuando se disene).

### 7.28 R-32 M4: implementacion de T1 con el prompt v3 (laboratorio, 27/11)

Decision [Y]: "vamos con el siguiente paso" (implementar T1/v3, 7.27). Hecho en el laboratorio sobre el codigo de
`2f312e9` (extraido con `git archive` del repo; el `intent_detection.py` coincide con el desplegado, `24c2a38a...`).

**Donde va la capa** [V, lectura de codigo]: en `mcp_conversation_handler.py`, justo despues de calcular el umbral
efectivo (`_effective_threshold`) y antes de `if intent_result.confidence >= _effective_threshold:`. Ahi la condicion
"este mensaje acabaria en el menu de ayuda" es exactamente la del laboratorio (INFORMATIONAL + `unknown` + confianza
>= umbral, con el umbral de 0,5 o 0,7 que decide el handler). Ponerla en `hybrid_detector.py` habria obligado a
duplicar la logica del umbral. El menu sale de `knowledge_base_v2.get_answer(InformationalSubIntent.UNKNOWN)`.

**Ficheros** (lab: `m4impl/new`):

| Fichero | Cambio |
|---|---|
| `src/api/core/llm_intent_router.py` (nuevo) | Prompt v3 literal (13 etiquetas), `parse_router_label` (igual que el laboratorio), `should_rescue` (disparador T1), `apply_router_decision`, `classify_unknown_route` (llamada con limite de tiempo, nunca lanza), `rescue_if_unknown` (punto de entrada) |
| `src/api/core/mcp_conversation_handler.py` | 1 llamada: `intent_result = await rescue_if_unknown(intent_result, conversation_query, _effective_threshold)` |
| `src/api/core/claude_config.py` | `get_intent_router_llm_config()`: uso `intent_router`, variable `INTENT_ROUTER_LLM_MODEL`, 12 tokens, temperatura 0 |
| `src/api/core/llm_routes.py` | Uso `intent_router` y 4 caminos: `topic`, `product_search`, `no_label`, `failed` |
| `src/api/core/prometheus_metrics.py` | Solo el comentario (16 series en vez de 12) |
| `env-vars.yaml` | `INTENT_ROUTER_ENABLED: "true"`, `INTENT_ROUTER_LLM_MODEL: "openai/gpt-4.1-mini"`, `INTENT_ROUTER_TIMEOUT_S: "3"` (41 -> 44 variables planas) |
| `tests/unit/test_r32_llm_intent_router.py` (nuevo) | 44 pruebas (57 con el corte automatico, 7.30) (prompt = hash medido, lectura de etiquetas, disparador, decisiones, tiempo agotado, errores, metrica, log sin texto del cliente, handler con la capa encendida/apagada/fallando y rama de compra, detenida al entrar para no ejecutar el flujo de productos) |
| `tests/unit/test_llm_use_config_and_routes.py` | El cuarto uso en las pruebas de configuracion por uso y de `env-vars.yaml` |

Garantias de diseno: con "none", una etiqueta no valida, tiempo agotado (3 s; p95 medido 1,2 s), error o la capa
apagada, el resultado es el mismo objeto de antes (el menu). `product_search` -> TRANSACTIONAL / `product_search`, la
misma convencion que usa el detector hibrido cuando el ML cambia la intencion a compra. El texto del cliente no va al
log (solo su longitud); token fijo `intent_llm_router` para contar decisiones y metrica
`recommender_llm_route_total{use="intent_router"}`. Interruptor `INTENT_ROUTER_ENABLED` (apagado por defecto en el
codigo) para desactivarla sin reconstruir la imagen.

Verificacion en el laboratorio [V]:
- Pruebas: las 44 nuevas + las de configuracion por uso + `test_handler_kb_unavailable.py` + `test_r32_routing_rules.py`:
  99 en verde. `tests/unit` completo: 880 -> 925 en verde, y **los mismos 47 fallos/errores que el codigo de partida**
  (entorno del laboratorio sin Redis ni mercados, y la prueba desactualizada de la capa 3; lista identica, `diff` vacio).
  Las pruebas nuevas no cargan con el codigo anterior (el modulo no existe).
- **Equivalencia con la medicion** (`m4impl/equiv/equivalencia_t1.py`): las 420 consultas de los seis conjuntos con su
  resultado de intencion grabado y la etiqueta v3 grabada, pasadas por las funciones del codigo nuevo: 690/840 aciertos,
  196 llamadas al LLM, **0 rutas distintas de la simulacion T1/v3**. La reconstruccion del resultado grabado reproduce la
  ruta de hoy en 420/420.

Paquete de despliegue (`r32m4_paquete.zip`): `r32m4_0_sondas.ps1` (antes/despues), `r32m4_1_aplicar_probar_commit.ps1`
(comprueba HEAD `2f312e9` y el hash de cada fichero antes de copiar; pruebas; commit A codigo y B DCT; el DCT ya esta en el
repo), `r32m4_2_construir_desplegar.ps1`, `r32m4_3_validar.ps1` (55/11 variables, decisiones `intent_llm_router` en los
logs por camino y con su tiempo, controles sin la capa, tiempos antes/despues) y `r32m4_vuelta_atras.ps1` (a `00349-88s`;
alternativa: `INTENT_ROUTER_ENABLED: "false"` sin reconstruir).

Sondas de produccion (`sondas_r32_m4.json`, 25): 16 de rescate (hoy `kb:unknown`; etiqueta v3 estable en las dos
repeticiones; 15 deben acabar bien y 1, "¿Cuanto cobran por reparar un zapato?", se predice en cuidado, que no es la
pagina aceptada) y 9 de control que no deben cambiar (4 paginas por reglas, 4 compras, 1 saludo).
Despliegue: un cambio (codigo + las 3 variables), imagen nueva, base y validacion el mismo dia; vuelta atras a
`00349-88s`.

### 7.29 R-32 M4: revision antes de desplegar (28/11)

Peticion [Y]: valorar si T1/v3 es optima y solida (rendimiento y mantenimiento) antes de ejecutar el paquete.

Rendimiento [V]: latencia de gpt-4.1-mini en todas las llamadas medidas (2418, desde Windows): p50 860 ms, p95 1190 ms,
p99 1671 ms, maximo 6956 ms; 5 de 2418 (0,2 %) por encima del limite de 3 s, que en produccion acabarian en el menu.
Solo pasa por el LLM el ~23 % de los mensajes (los que hoy reciben el menu). Coste ~0,05 USD por 1000 mensajes.

Valoracion [H]: solida como paso incremental (no puede empeorar nada: solo actua donde hoy se entrega el menu, y
cualquier fallo vuelve al menu), pero no optima en absoluto: deja sin tocar los mensajes que hoy van con seguridad al
sitio equivocado y los saludos con pregunta (R-36). Riesgos de mantenimiento identificados:
- **El prompt describe el contenido de las paginas de prueba** ("30 dias", "etiqueta prepagada", "PayPal"...). Cuando
  las paginas se sustituyan por las del cliente real, esas descripciones pueden dejar de ser ciertas: hay que revisarlas
  y volver a medir en ese momento. Igual si se anade una pagina (un sub_intent nuevo).
- **Dependencia externa en el camino de la respuesta**: si OpenRouter cae, cada mensaje rescatado espera 3 s antes del
  menu. No hay corte automatico tras fallos seguidos (circuit breaker) ni alerta sobre `route=failed`.
  -> Corte automatico incluido antes de desplegar (decision [Y] del 28/11, 7.30). La alerta queda pendiente.
- **Cuatro capas de deteccion**: reglas, sklearn, MiniLM y LLM. Con trafico real en modo sombra se podra decidir si
  alguna sobra, o entrenar un clasificador local con las etiquetas del LLM (sin red en el camino de la respuesta).
- La evaluacion es con conjuntos sinteticos escritos en el laboratorio (tienda de demostracion sin trafico real).

Modelos de Marqo en Hugging Face (organizacion `Marqo`, 38 modelos): el sistema YA usa `Marqo/marqo-fashionSigLIP`
desde abril (busqueda visual, F-08, outfit). Su ficha anuncia "Marqo Fashion SigLIP 2" (+78 % de MRR y recall segun
Marqo), pero no aparece entre los modelos publicados de la organizacion: sin confirmar que haya pesos abiertos [H].
`marqo-ecommerce-embeddings-L` (652M, 1024 dimensiones, F32) no cabe en el embedding-service de 2 GiB;
`-B` es generalista y su ficha no se compara con FashionSigLIP. Los modelos de texto (stella_en, gcl-e5, chimera) son
en ingles y no resuelven el enrutado; `multilingual-e5-small` es una copia del de Microsoft. La torre de texto de
FashionSigLIP esta marcada como ingles: las consultas en es/fr no deben ir directas a `encode_text`.

### 7.30 R-32 M4: corte automatico (circuit breaker) antes de desplegar (28/11)

Decision [Y]: "vamos a incluir el corte automatico ahora" (riesgo de 7.29: con OpenRouter caido cada mensaje
rescatado esperaria 3 s). Mismo cambio y mismo despliegue que 7.28; solo crece `llm_intent_router.py`.

Diseno (patron clasico de tres estados, por instancia, en memoria) [V, codigo y pruebas]:
- **Cerrado**: se llama al LLM; se cuentan los fallos SEGUIDOS. Solo cuentan tiempo agotado y errores; "none" o una
  etiqueta no valida son respuestas del LLM y reinician el contador.
- **Abierto**: al llegar a `INTENT_ROUTER_BREAKER_FAILURES` fallos seguidos (3), no se llama al LLM durante
  `INTENT_ROUTER_BREAKER_COOLDOWN_S` (60 s): el mensaje recibe el menu al instante. Camino nuevo de la metrica
  `breaker_open` y aviso `intent_llm_router_breaker state=open` (WARNING, para poder contarlo y alertar).
- **Semiabierto**: pasado el tiempo de espera, UNA llamada de prueba; los mensajes que llegan mientras esta en curso
  reciben el menu (sin avalancha de esperas). Si responde -> cerrado (`state=closed`); si falla -> abierto otros 60 s.
- Sin Redis ni locks: todo ocurre en el bucle de asyncio de un proceso; cada instancia de Cloud Run descubre la caida
  por su cuenta con como mucho 3 esperas.

Coste de una caida de OpenRouter por instancia: 3 mensajes con 3 s de espera, despues menu al instante, y una espera
de 3 s como mucho por minuto (la llamada de prueba). Sin el corte: 3 s en cada mensaje rescatado.

Ficheros que cambian respecto a 7.28: `llm_intent_router.py` (corte), `llm_routes.py` (camino `breaker_open`),
`prometheus_metrics.py` (comentario: 17 series), `env-vars.yaml` (+2 variables: 41 -> 46 planas; 57 en total con 11
secretas), `test_r32_llm_intent_router.py` (+13 pruebas: 57). Verificacion [V]: 112 pruebas del area en verde;
`tests/unit` 938 en verde con los mismos 47 fallos/errores previos del entorno del laboratorio (`diff` vacio);
equivalencia con la simulacion intacta (690/840, 0 rutas distintas). El paquete `r32m4_paquete.zip` se rehace
(hashes nuevos; la validacion espera 57/11 variables y 0 aperturas del corte).

### 7.31 R-32 M4: despliegue y validacion en produccion (28/11)

Ejecutado por Yasmani con `r32m4_paquete_v2.zip` [V, salida de su terminal y JSONL de las sondas]:
- Linea base en `00349-88s` (01:59): 24 de 25 sondas como predijo el laboratorio.
- `r32m4_1`: HEAD `2f312e9`, los 8 ficheros con el hash esperado antes y despues de copiar; **151 pruebas en verde**
  (1 desactualizada excluida a la vista); commits `8402efd` (codigo) y `53b06b2` (DCT).
- `r32m4_2`: imagen `53b06b2`, digest `sha256:9202aab6...`, revision **`retail-recommender-00350-d66`** con el 100 %
  del trafico. Digest desplegado == construido. 57 variables (11 secretas), las 5 `INTENT_ROUTER_*` con su valor.
- Sondas despues (02:23) y `r32m4_3`:

| | Antes (00349-88s) | Despues (00350-d66) |
|---|---|---|
| Ruta correcta (25 sondas) | 9 | **24** |
| Como predijo el laboratorio | 25 | **25** |
| Sondas que empeoran | - | **0** |
| ERROR en la revision nueva | - | 0 |
| Decisiones de la capa en los logs | - | 16 (12 `topic`, 4 `product_search`), una por sonda de rescate |
| Corte automatico abierto | - | 0 |
| Controles con la capa actuando | - | 0 |

- Las 16 sondas de rescate acabaron donde predijo el laboratorio: 15 en su pagina o en productos y la prevista como
  error ("¿Cuanto cobran por reparar un zapato?" -> cuidado, en vez de garantia).
- El script mostro 24/25 y "DISTINTO" en G-01 ("hola"), pero es un **fallo del script de sondas, no del sistema**: la
  respuesta fue `primary_intent=greeting` (plantilla de saludo, 254/266 ms) antes y despues; el script solo distinguia
  `kb:<tema>` y "productos" y clasifico el saludo como productos. Corregido el recuento: 25/25 como se predijo, 9 -> 24
  rutas correctas.
- Tiempos: el LLM tardo en produccion mediana 511 ms (437-769) frente a 860 ms medidos desde Windows. Las sondas de
  rescate pasan de mediana 370 ms (el menu, inmediato e inutil) a 1957 ms: la llamada al LLM mas la respuesta real
  (pagina de ayuda o busqueda de productos, ~2,8 s). Controles sin cambio (1378 -> 999 ms, ruido).
- Observacion aparte [H]: la primera sonda de la linea base tardo 111,9 s en `00349-88s` (arranque en frio a las 2 de
  la madrugada); despues del despliegue la primera tardo 3,8 s. No tiene que ver con M4.

Pendiente: `git push` (lo ejecuta Yasmani); alerta sobre `route=failed` / `state=open`; R-36 (saludo que se traga la
pregunta); modo sombra para medir T5 con trafico real; revisar las descripciones del prompt cuando lleguen las paginas
del cliente real (7.29).

### 7.32 R-36: el saludo ya no se traga la pregunta (laboratorio, 28/11)

Problema [V, 7.22-7.27]: el paso 0 de las reglas devuelve GREETING (0,95, sin pasar por ninguna otra capa) para
cualquier mensaje que EMPIECE por un saludo en es/en. En los seis conjuntos de R-32, 16 de los 20 mensajes que empiezan
por saludo traen una pregunta o una compra y reciben solo la plantilla ("hola! busco un bolso negro de cuero",
"buenas, cuanto tarda el envio a mexico?"). La capa LLM (T1) no los ve: no acaban en el menu.

Diseno: el saludo solo gana si el mensaje es SOLO un saludo (`is_greeting_only`: palabras de saludo y cortesia en
es/en/fr, signos y emojis, hasta 80 caracteres; "hola", "buenas tardes!", "hola, que tal?", "hey 👋", "hi there").
Si trae algo mas, el mensaje sigue la deteccion normal. Dos variantes:
- **A**: deteccion normal sobre el mensaje COMPLETO (solo cambia `_detect_greeting`).
- **B**: ademas se QUITA el saludo del principio antes de las tres capas (`strip_greeting_prefix`, en el detector de
  reglas y en el hibrido), porque el saludo no aporta tema y confunde a las capas estadisticas.

Medicion con el arnes (MiniLM grabado) en los seis conjuntos y T1/v3 encima con las etiquetas v3 grabadas
(`/home/claude/lab/r36/medir_r36.py`; la base es el codigo desplegado en `00350-d66`) [V]:
- Control del arnes con el codigo desplegado: 419/420 rutas iguales a las grabadas en Windows (la diferencia, P-11 en
  "do you have long dresses in green?", no tiene saludo: sklearn da 0,848 en Windows y menos de 0,6 en el laboratorio,
  con las mismas versiones; sin explicar). Por eso las variantes se comparan con la base pasada por el MISMO arnes.
- **Variante A: 345 -> 356 de 420 (+11, 0 perdidas)** en las dos repeticiones. Ganan G-03, G-04, G-05, G-06, G-07 (es/en)
  y X-01 en. Siguen mal: X-01 es ("hola!! a las zapas q compre se les despego la suela...": las reglas ya no lo tratan
  como saludo, pero MiniLM lo lleva al prototipo de saludo, coseno 0,53, por el "hola!!") y G-08 es/en ("como saco
  una mancha de grasa...": tallas y productos con seguridad, no es un problema del saludo).
- **Variante B: 345 -> 357 de 420 (+12, 0 perdidas)**, con la prediccion de MiniLM de los 14 textos sin saludo grabada
  en el equipo de Yasmani (`r36_restos_enrutado.jsonl`, 28/11 11:59, 7 hashes OK; codigo del repo sin cambios). Sobre A
  solo gana G-08 es ("como saco una mancha de grasa..." -> cuidado). X-01 es sigue mal: sin el saludo, MiniLM lo lleva a
  disponibilidad (coseno 0,57) en vez de garantia.
- Las predicciones del arnes para los textos sin saludo coinciden con las rutas grabadas en Windows para esos textos.

**Decision [Y] (28/11): variante A.** B gana 1 consulta de 420 a cambio de tocar tambien `hybrid_detector.py` y de cambiar
el texto que reciben sklearn y MiniLM en todos los mensajes con saludo; A recoge 11 de las 12 mejoras con un cambio en
una funcion.

Implementacion de A (lab `/home/claude/lab/r36/code`) [V]: `intent_detection.py` (`_GREETING_WORDS`,
`_GREETING_ONLY_RE`, `is_greeting_only` y 3 lineas en `_detect_greeting`) y `tests/unit/test_r36_greeting_only.py`
(64 pruebas: 23 saludos puros siguen siendo saludo; 14 mensajes con saludo y contenido ya no lo son; casos limite).
Con el codigo anterior, los 14 mensajes con contenido eran saludo (14/14) y los 23 saludos puros tambien (sin
regresion). Pruebas del area: 159 en verde; `tests/unit` con los mismos 47 fallos previos del entorno del laboratorio.
Sondas (`sondas_r36.json`, 34): 14 de R-36 (11 deben acertar y 3 se predicen mal: X-01 es -> saludo, G-08 es ->
tallas, G-08 en -> productos), 12 saludos puros (deben seguir en saludo) y 8 controles de M4. El script de sondas
reconoce ya el saludo (`primary_intent=greeting` -> `saludo`; fallo de 7.31).

### 7.33 R-32 M4: alerta sobre la capa LLM (diseno, 28/11)

Inventario (solo lectura, 28/11) [V]: un canal de aviso por email ("Yasmani"), 5 politicas de alerta (latencia, errores
HTTP, servicio caido, sincronizacion KB), ninguna metrica basada en logs.

Decision [Y]: avisar si se abre el corte automatico o si hay 5 fallos en 15 minutos.
- Metricas basadas en logs: `intent_router_breaker_open` (`jsonPayload.event` contiene
  `intent_llm_router_breaker state=open`) e `intent_router_failed` (contiene `intent_llm_router route=failed`), del
  servicio `retail-recommender`. Solo cuentan desde que existen.
- Politica `[WARNING] Intent router LLM degraded (R-32 M4)`: condicion 1 = suma de aperturas en 5 min > 0; condicion 2
  = suma de fallos en 15 min > 4; combinador OR; cierre automatico a los 30 min; canal "Yasmani"; la documentacion de
  la alerta explica que el chat sigue funcionando (los mensajes reciben el menu) y que comprobar.
- Script `r32m4_alerta_1_crear.ps1` (idempotente; definiciones en ficheros por las comillas de PowerShell 5.1).
  Independiente del despliegue de R-36: no toca el servicio.
- Limite: no se puede probar de punta a punta sin provocar fallos reales en produccion; se comprueba que las metricas y
  la politica existen y estan activas.

### 7.34 R-32: lo que espera a datos reales (28/11)

- **Modo sombra** (clasificar con el LLM en segundo plano todos los mensajes, sin cambiar la respuesta, para medir T5 con
  trafico real): no tiene sentido mientras la tienda sea de demostracion (solo registraria nuestras sondas). Condicion
  de arranque: trafico real de clientes. Coste estimado entonces: ~0,2 USD por 1000 mensajes.
- **Revision de las descripciones del prompt v3**: cuando se sustituyan las paginas de prueba por las del cliente (o se
  anada un sub_intent), revisar las 11 descripciones de `ROUTER_TOPICS` contra el contenido real y volver a medir antes
  de cambiarlas (la prueba del hash obliga a ello).

### 7.35 R-36: despliegue y validacion en produccion; alerta creada; R-37 registrado (28/11)

Ejecutado por Yasmani con `r36_paquete.zip` [V, salida de su terminal]:
- Linea base en `00350-d66` (12:24): 34/34 sondas como predijo el laboratorio, 20 rutas correctas (el script ya
  reconoce el saludo: G-01 cuenta bien).
- `r36_1`: HEAD `b426d74`, los 2 ficheros con el hash esperado; **240 pruebas en verde** (1 desactualizada excluida a la
  vista); commits `1820f19` (codigo) y `2c71072` (DCT).
- `r36_2`: imagen `2c71072`, digest `sha256:9c951bdd...`, revision **`retail-recommender-00351-8xn`** con el 100 % del
  trafico; digest desplegado == construido; 57 variables (11 secretas), sin cambios.
- Sondas despues (13:19) y `r36_3`:

| | Antes (00350-d66) | Despues (00351-8xn) |
|---|---|---|
| Ruta correcta (34 sondas) | 20 | **31** |
| Como predijo el laboratorio | 34 | **34** |
| Sondas que empeoran | - | **0** |
| ERROR en la revision nueva | - | 0 |
| Controles que fallan (12 saludos puros + 8 de M4) | - | 0 |
| Decisiones de la capa LLM | - | 2 (`topic`, las previstas: X-01 en y G-06 en), 537-685 ms |
| Corte automatico abierto | - | 0 |

- Los 3 fallos que quedan son los previstos: X-01 es (sigue en saludo por MiniLM) y G-08 es/en (manchas, R-37).
- Tiempos: los mensajes de R-36 pasan de 300 ms (la plantilla de saludo, inmediata) a 2608 ms de mediana (la respuesta
  real: pagina de ayuda o busqueda de productos). Saludos puros y controles sin cambio.

Alerta (`r32m4_alerta_1_crear.ps1`) [V]: creadas las metricas `intent_router_breaker_open` e `intent_router_failed` y la
politica `[WARNING] Intent router LLM degraded (R-32 M4)`, activada y con 1 canal. Los "Created [...]" en rojo son
salida normal de gcloud por stderr (PowerShell 5.1 la muestra como error), no fallos.

R-37 [V, laboratorio, codigo de 00351-8xn]: de las 6 consultas de manchas de los conjuntos (G-08 y X-05 x 3 idiomas)
fallan 3: G-08 es (-> tallas), G-08 en y X-05 en (-> productos). Causas: en ingles, "get" encaja con el patron de compra
`\b(take|get)\b` y la proteccion del detector hibrido (GUARD) mantiene la compra aunque sklearn diga informativo con
0,88; en espanol, "mancha"/"sacar" no estan entre las palabras clave de cuidado (lavar, limpieza, cuidado, planchar,
secar) y MiniLM decide. 26 de las 33 preguntas de cuidado de los conjuntos aciertan; las demas van a materiales cuando
nombran un tejido ("wash cotton clothes", "can silk go in the dryer") o a productos. Con 6 consultas de manchas no hay
base suficiente: se medira con un conjunto propio (consultas de cuidado y manchas, mas compras de control que las
mencionen) antes de elegir entre las opciones a, b y c del registro.

Pendiente: `git push` (lo ejecuta Yasmani).

### 7.36 R-32: por que el modo sombra y la revision del prompt esperan a datos reales (30/11)

Pregunta [Y]: justificar la espera y la diferencia si se hiciera antes.
- **Modo sombra**: su unico valor es medir T5 (el LLM decide casi todo) sobre la distribucion REAL de mensajes, que
  nuestros conjuntos no representan (los escribio el laboratorio: reflejan lo que imaginamos que escribe un cliente).
  Hoy la tienda de demostracion solo recibe nuestras sondas, cuyas etiquetas ya estan medidas: el modo sombra
  repetiria la medicion del laboratorio a cambio de codigo nuevo en produccion (una tarea en segundo plano por mensaje,
  logs, datos de clientes enviados al LLM) y de un despliegue. Ademas, para juzgar sus etiquetas hay que anotar a mano
  mensajes reales: sin mensajes no hay nada que anotar. Hacerlo antes solo adelantaria la infraestructura (apagada),
  que tambien cuesta mantenimiento y se queda sin probar con datos de verdad.
- **Revision del prompt**: las 11 descripciones resumen el contenido de las paginas de PRUEBA. Ajustarlas ahora contra
  esas paginas obliga a volver a medir (6 conjuntos y un despliegue) para dejarlas igual de alineadas que hoy, y esa
  evidencia caduca el dia en que lleguen las paginas del cliente: el trabajo se haria dos veces. La unica variante
  util ahora seria escribir descripciones genericas (sin "30 dias" ni "PayPal"), pero tambien exige medir de nuevo y
  hoy no corrige ningun error medido.

### 7.37 R-37: preguntas de manchas y cuidado - conjunto propio, opciones y criterio (laboratorio, 30/11)

Conjunto congelado ANTES de medir (`r37_cuidado.json`, sha256 `5cf60e4c...`, 22 x es/en/fr = 66): M-01..M-12
preguntas de cuidado (manchas de vino, cafe, tinta, desodorante, sudor y pasto; encogido, desteñido, ante, lejia,
arrugas, lona; varias con "get"/"take" en ingles); C-01..C-07 compras de control que mencionan manchas, lavado o
planchado o usan get/take para comprar ("pantalones antimanchas", "can I get a machine-washable dress in size M?",
"I'll take the black boots"); O-01..O-03 politicas con "get" ("how do I get a refund?", "can I get free shipping?").
Se graba en el equipo de Yasmani (`r37_paquete_grabar.zip`: enrutado con el codigo de `00351-8xn` y etiquetas v3).

Opciones (lab `/home/claude/lab/r37/code_*`, base = `code_base` = codigo de `00351-8xn`):
- **a**: regla previa de manchas en la capa de reglas: palabra de mancha Y accion de quitarla -> cuidado 0,85.
- **b**: mas palabras clave de cuidado (mancha, stain, quitar, sacar, encoger, desteñir, arrugas, lejia...) y cuidado
  dentro de C2c (una pregunta de cuidado gana a un "get"/"take" debil). Revierte a proposito la exclusion de cuidado
  de C2c (R-32 M2), por eso hay que medir las compras.
- **c**: "get"/"take" como verbos genericos en la proteccion del detector hibrido: sklearn puede corregir la compra.
- **a+c**.

Criterio fijado antes de medir: se elige la opcion con mas aciertos en `r37_cuidado.json` entre las que no pierden nada
frente a `00351-8xn` en NINGUNO de los siete conjuntos (seis de R-32 + R-37), en las dos repeticiones de la capa LLM;
a igualdad, la mas simple (a < b < c < a+c). Si ninguna mejora sin perder: no se cambia nada y se documenta.

### 7.38 R-37: medicion de las opciones a, b, c y a+c (laboratorio, 30/11)

Grabacion en el equipo de Yasmani [V]: `r37_enrutado.jsonl` (codigo de `00351-8xn`, 7 hashes OK, 66 lineas) y
`r37_v3_llm.jsonl` (132 llamadas, 0 errores, 0 invalidas, p50 872 ms, 0,028 USD). Medicion: `/home/claude/lab/r37/medir_r37.py`
(arnes con MiniLM grabado + T1/v3 con las etiquetas grabadas; base = codigo de `00351-8xn` por el mismo arnes).

Control del arnes [V]: frente a las rutas del codigo anterior a R-36, la base solo difiere en los mensajes con saludo
(el cambio de R-36, esperado) y en P-11 en (diferencia conocida, 7.32); en `r37_cuidado` reproduce 65/66 rutas grabadas
(M-05 es: sklearn da 0,963 en Windows y otra cosa en el laboratorio, como P-11 en; las dos rutas acaban en cuidado).

| Opcion | 6 conjuntos R-32 (420) | r37_cuidado (66) | Total (486) | Perdidas (rep 1 / rep 2) |
|---|---|---|---|---|
| base (00351-8xn) | 356 | 53 | 409 | - |
| a (regla previa de manchas) | 358 | 57 | 415 | 0 / 0 |
| **b** (palabras clave + C2c) | 358 | 58 | **416** | **0 / 0** |
| c (get/take genericos) | 357 | 57 | 414 | 1 / 1 (C-03 es -> cuidado) |
| a+c | 360 | 59 | 418 | 1 / 1 (C-03 es -> cuidado) |

- a gana G-08 es/en, M-01 en, M-06 en y dos en frances (M-03 fr, M-05 fr). b gana G-08 es/en, M-01 en, M-06 en, M-07 en,
  M-11 en y M-10 es. c y a+c quedan fuera por perder una compra ("¿me puedo llevar un vestido que se lave en lavadora,
  en talla M?" -> cuidado).
- Por el criterio de 7.37, **b** (416, 0 perdidas) gana a a (415, 0 perdidas) por una consulta.
- Siguen mal con b: M-02 en ("got coffee on my shirt, how do i get it out": sin palabra de mancha), M-03 fr y M-05 fr
  (que a si corrige), M-10 en/fr (lejia sobre algodon -> materiales) y tres compras de control que HOY ya van a
  cuidado por MiniLM o sklearn (C-03 fr, C-04 es, C-05 en; no las causa ninguna opcion).

**Riesgo encontrado despues de medir** [V, solo capa de reglas]: al escribir las pruebas de b, compras con "get"/"take"
y un adjetivo de cuidado pasan a cuidado (0,7): "can I get stain-resistant trousers?", "can I get wrinkle-free shirts?",
"can I get jeans that don't fade?", "can i take the stain-resistant jacket in M?". Con a siguen siendo compras. El primer
conjunto solo tenia una compra de ese tipo, que no activa la palabra clave ("machine-washable"). No se cambia la
decision a ojo: se completa la medicion con un segundo conjunto de compras de control (`r37_controles2.json`, 7 x 3,
sha256 `12da2811...`, congelado antes de medirlo) y se aplica el MISMO criterio (0 perdidas en todos los conjuntos).
Si b pierde alguna compra, la eleccion pasa a a.

### 7.39 R-37: compras de control 2, decision e implementacion (30/11)

Grabacion [V]: `r37_controles2_enrutado.jsonl` (7 hashes OK, 21 lineas; el arnes reproduce 21/21) y
`r37_controles2_v3_llm.jsonl` (42 llamadas, 0 errores, 0,009 USD). Medicion en los OCHO conjuntos (507 consultas):

| Opcion | Total (507), rep 1 = rep 2 | r37_cuidado | controles 2 | Perdidas |
|---|---|---|---|---|
| base (00351-8xn) | 423 | 53 | 14 | - |
| **a** | **429** | 57 | 14 | **0** |
| b | 424 | 58 | 8 | 6 (las compras "can I get stain-resistant / wrinkle-free / jeans that don't fade", "can I take the stain-resistant jacket", "where do I get easy-care linen trousers" y "¿puedo conseguir unos jeans que no se destiñan?" -> cuidado) |
| c | 427 | 57 | 13 | 2 (C-03 es; "can I get jeans that don't fade?" -> materiales) |
| a+c | 431 | 59 | 13 | 2 |

**Decision por el criterio de 7.37: a** (la unica con mejora y 0 perdidas). El riesgo visto al escribir las pruebas de
b era real: 6 compras perdidas en el segundo conjunto de control.

Implementacion (lab `/home/claude/lab/r37/code_a2`) [V]: antes de empaquetar se cerro la expresion de "accion de
quitar" a una lista de formas verbales (la version medida usaba prefijos sueltos: "sac" encajaba con "sac" = bolso
en frances y "ot" con "otro"/"other") y se descartan "anti-manchas", "anti-taches", "stain-resistant/proof/repellent".
La version final (a2) da **las mismas rutas que a en los 8 conjuntos** (comparacion fila a fila) y 429/507, 0 perdidas.
- `intent_detection.py`: `_CARE_STAIN_WORD_RE`, `_CARE_STAIN_REMOVAL_RE`, `_care_stain_result` y 4 lineas en `detect()`
  (justo despues del saludo de R-36; confianza 0,85, por encima de 0,8, asi que el detector hibrido no pasa a
  sklearn/MiniLM).
- `tests/unit/test_r37_care_stain.py` (31 pruebas): 12 preguntas de manchas es/en/fr -> cuidado; 13 frases que no deben
  activar la regla (compras antimanchas/stain-resistant, "otra blusa sin manchas", "un sac sans taches"...). Con el
  codigo anterior fallan 13. Pruebas del area: 190 en verde; `tests/unit` con los mismos 47 fallos previos del entorno.
- Siguen mal (no son de esta regla): "got coffee on my shirt, how do i get it out" (sin palabra de mancha) y "bleach
  on a white cotton dress" (-> materiales).
- Sondas (`sondas_r37.json`, 20): 6 de rescate (G-08 es/en, M-01 en, M-03 fr, M-05 fr, M-06 en), 2 que siguen mal
  (previstas) y 12 controles (compras con manchas y "get"/"take", cuidado que ya acertaba, "how do I get a refund?").
  Paquete `r37_paquete.zip`; vuelta atras a `00351-8xn`.

### 7.40 R-37: despliegue y validacion en produccion (30/11)

Ejecutado por Yasmani con `r37_paquete.zip` [V, salida de su terminal]:
- Linea base en `00351-8xn` (11:05): 20/20 sondas como predijo el laboratorio, 12 rutas correctas.
- `r37_1`: HEAD `c8b0851`, los 2 ficheros con el hash esperado; **271 pruebas en verde** (1 desactualizada excluida a la
  vista); commits `beffe85` (codigo) y `89ff917` (DCT).
- `r37_2`: imagen `89ff917`, digest `sha256:9d90b797...`, revision **`retail-recommender-00352-wlw`** con el 100 % del
  trafico; digest desplegado == construido; 57 variables (11 secretas), sin cambios.

| | Antes (00351-8xn) | Despues (00352-wlw) |
|---|---|---|
| Ruta correcta (20 sondas) | 12 | **18** |
| Como predijo el laboratorio | 20 | **20** |
| Sondas que empeoran | - | **0** |
| ERROR en la revision nueva | - | 0 |
| Controles que fallan (12) | - | **0** |
| Decisiones de la capa LLM | - | 1 (`product_search`, C-01 en, la prevista), 752 ms |
| Corte automatico abierto | - | 0 |

- Las 6 de rescate pasan a cuidado; las 2 que siguen mal son las previstas (M-02 en, M-10 en).
- Tiempos: las preguntas rescatadas pasan de 2538 ms de mediana (busqueda de productos) a 256 ms (pagina de cuidado
  por la regla, sin LLM). Controles sin cambio (2417 -> 2254 ms).
- La primera sonda de la linea base tardo 103,3 s: segunda vez que se observa tras horas sin trafico (R-39).

Pendiente: `git push` (lo ejecuta Yasmani).

### 7.41 R-38 paso 1: T5 con el codigo actual, sin llamadas nuevas (laboratorio, 01/12)

Decision [Y] (01/12): volver a medir T5 con el codigo de `00352-wlw` (R-32 reglas + M4 + R-36 + R-37) antes de invertir
en un conjunto nuevo. Rutas sin LLM: arnes con `code_a2` (identico al desplegado); etiquetas v3 ya grabadas de los 8
conjuntos (507 consultas: 144 compras y 363 preguntas). Script `/home/claude/lab/r38/medir_t5_actual.py` [V]:

| Disparador | Total (rep 1 / rep 2) | Compras (144) | Preguntas (363) | Mensajes por el LLM | Pierde frente a T1 |
|---|---|---|---|---|---|
| **T1 (produccion hoy)** | 429 (84,6 %) | 122 | 307 | 21 % | - |
| T5 | 482 / 484 (95,1-95,5 %) | 127-129 | 355 | 87 % | 11 / 10 (7 compras) |
| T5g (productos solo hacia politica o cuenta) | 478 / 479 | 134-135 | 344 | 87 % | 4 / 4 (1 compra: el bikini) |
| **T5p (lo que hoy va a productos se queda)** | **475 / 476 (93,7-93,9 %)** | **135-136** | 340 | **67 %** | **3 / 3 (0 compras)** |

- Las perdidas de T5p son ORD-B1 en/fr ("my order arrived damaged" -> garantia en vez de pedidos; caso ambiguo desde
  7.21, la pagina de garantia ofrece reposicion) y M-07 fr ("mon t-shirt a retreci au seche-linge, on peut le
  recuperer ?" -> garantia en vez de cuidado). Ninguna compra.
- T5p MEJORA las compras (122 -> 135): compras que hoy acaban en una pagina de ayuda ("¿tienen chaquetas de cuero en
  talla M?" -> tallas) pasan a productos.
- Lo que T5p no corrige: preguntas que hoy van con seguridad a productos ("dress is too small, can I send it back?").
  Eso solo lo hace T5, a cambio de perder compras ("quiero camisas que no se arruguen" -> materiales).
- Conjuntos no usados para ajustar el prompt v3 (validacion, r37_cuidado, controles 2; 138 consultas): T1 121 -> T5p
  127, con 1 perdida (M-07 fr).
- Coste de T5p: el LLM interviene en el 67 % de los mensajes (+0,5-0,9 s cada uno; ~0,13 USD por 1000 mensajes).

Lectura [H]: T5p es el candidato para el paso 2. Los limites de esta medicion siguen en pie: conjuntos con pocas
compras (28 %) y escritos por el mismo autor que el prompt. El paso 2 (conjunto independiente, ponderado por trafico,
criterio fijado antes por Yasmani) es el que puede justificar un despliegue.

### 7.42 R-38 paso 2: decisiones, criterio y generacion del conjunto independiente (01/12)

Decisiones [Y] (01/12, "de acuerdo con todas tus propuestas"):
1. Candidata principal **T5p**; **T5** se mide al lado para comparar.
2. **Criterio para desplegar, fijado antes de medir**, evaluado en el conjunto independiente (los dos modelos juntos,
   las dos repeticiones de la capa LLM, frente a T1 = produccion):
   a) mas aciertos que T1 en total;
   b) compras perdidas <= 1 % de las compras del conjunto;
   c) 0 preguntas perdidas de devoluciones, garantia, pedidos o cambios/cancelaciones (`policy_return`,
      `policy_warranty`, `account_orders`, `account_modifications`) que T1 acierta.
   Un mensaje marcado como ambiguo por el generador cuenta como acierto con cualquiera de sus dos etiquetas.
   Nota: en los 8 conjuntos ya medidos (7.41), T5p pierde ORD-B1 en/fr (pedido danado -> garantia), caso que se dio
   por ambiguo en 7.21 aunque la bateria solo acepta pedidos; se informara junto al resultado del paso 2.
3. **El conjunto lo generan otros modelos**, no Claude (autor del prompt v3) ni gpt-4.1-mini (el modelo del enrutado):
   dos modelos de familias distintas, con el mismo prompt (`/home/claude/lab/r38/prompt_generador_conjunto_independiente.md`):
   40 mensajes x es/en/fr cada uno, 65 % compras (26: simples, talla/color, con condiciones, consejo/regalo, con
   palabras de politicas o de cuidado) y 35 % preguntas (14, de ellas >= 4 con palabras de compra). El prompt describe
   las 12 categorias con frases propias, no con las definiciones del prompt v3, y no muestra consultas de prueba.

Reglas de limpieza fijadas antes de ver los conjuntos (`/home/claude/lab/r38/validar_conjunto.py`): JSON valido, etiquetas
de la lista cerrada, maximo 2 aceptables, tres idiomas, sin duplicados (texto normalizado, dentro y entre modelos).
**No se eligen consultas**: se usan todas las que pasan, de los dos modelos (evita que el autor del prompt seleccione las
que el prompt resuelve). Las etiquetas las revisa Yasmani antes de congelar, sin ver resultados.

### 7.43 R-38 paso 2: conjunto independiente generado (01/12)

Yasmani paso el prompt de 7.42 a **Perplexity** y a **Gemini** (sin rellenar PREFIX/MODEL_NAME: los dos devolvieron ids
`IND-A-*`). Originales guardados con su sha256 (Perplexity `cd0cb2e4...`, Gemini `5072707e...`). Cambios MECANICOS, sin
tocar ningun texto ni etiqueta [V]: ids `IND-P-*` (Perplexity) e `IND-G-*` (Gemini); en el de Perplexity sobraba una
llave de cierre al final de cada linea (JSON invalido) y se quito (comprobado: los 240 textos siguen identicos al
original). `validar_conjunto.py`: 0 descartados, 0 duplicados -> `r38_independiente.json` (80 mensajes x es/en/fr = 240
consultas, sha256 `0ce1fe46...`): 52 compras (65 %) y 28 preguntas; 2 marcadas ambiguas (Gemini).

Limite [H]: Perplexity no dice que modelo genera la respuesta (puede ser un modelo propio o uno de terceros); si fuera de
OpenAI o de Anthropic, la independencia de esa mitad seria menor. Gemini es de otra familia.

Antes de medir: revision de etiquetas por Yasmani (`r38_revision_etiquetas.md`), con cuatro puntos a decidir: A y B
(los generadores discrepan sobre si "zapatillas con envio gratis" / "un vestido que pueda devolver" aceptan tambien la
pagina de la politica), C (que pagina responde a "me llego roto": garantia, pedidos o las dos; afecta tambien a ORD-B1)
y D (preguntas por tallas/disponibilidad de un producto concreto). La grabacion (`r38_paquete_grabar.zip`: enrutado con
el codigo de `00352-wlw` y etiquetas v3, 480 llamadas) no depende de las etiquetas y puede hacerse a la vez.

### 7.44 R-38 paso 2: etiquetas congeladas y mejoras registradas (decision [Y] 02/12)

Revision de Yasmani de los cuatro puntos de 7.43, sin ver resultados de T5/T5p en este conjunto. Se discutieron en dos
rondas (01-02/12); la segunda corrigio una propuesta mia (caso D).

**Que significa "aceptar dos paginas"** [Y]: en un mensaje de verdad ambiguo, la evaluacion cuenta como acierto
cualquiera de las dos paginas razonables. Es una regla de **puntuacion**: el sistema no cambia. Sin ella, un
enrutado que elige una pagina razonable contaria como fallo, y el criterio de 7.42 (c) castigaria al azar al
candidato que la eligiera.

| Caso | Mensajes | Etiqueta final | Motivo |
|---|---|---|---|
| A "zapatillas con envio gratis" | IND-P-23, IND-G-23 | solo productos | El cliente quiere ver zapatillas; Gemini habia aceptado tambien envios. La politica junto a los productos es R-41 |
| B "un vestido que pueda devolver" | IND-P-24, IND-G-24 | solo productos | Igual que A (Gemini aceptaba tambien devoluciones) |
| C "me llego un bolso con el cierre roto" | IND-G-35 | garantia o pedidos | "Llego roto" puede ser un pedido danado o un defecto: dos paginas razonables. Preguntar es R-42 |
| C "se me rompio a los dos dias" | IND-P-35 | solo garantia | Se rompio con el uso: defecto |
| C en la bateria: "my order arrived damaged" | ORD-B1 | pedidos o garantia | Mismo caso que IND-G-35. Se aplica en la **medicion** (como `CANCEL_EQUIV`), no en `kb_fidelity_questions.json`, que usa tambien la bateria de fidelidad |
| D "¿que tallas tienen del abrigo beige?", "el vestido rojo en S, esta disponible?" | IND-P-10, IND-P-11 | productos o disponibilidad | Ningun camino actual da la respuesta que espera el cliente (R-40); se aceptan los dos para no premiar a ninguno |

Caso D: yo habia propuesto "productos". Yasmani lo corrigio [Y]: el cliente pregunta por **un** producto y espera un
dato ("si, el abrigo beige esta disponible en la talla S"), no una lista. Lectura de codigo [V]: el sistema ya da esa
respuesta en la ficha del producto (`get_product_context` + F-05); falta encontrar el producto cuando se nombra fuera de
ella -> R-40.

Aplicacion [V] (`/home/claude/lab/r38/congelar_etiquetas.py`): parte del conjunto revisado (sha `0ce1fe46...`, guardado
como `r38_independiente_v0_sin_revisar.json`), cambia solo `aceptables`/`sub_intent`/`ambigua` y anade `nota`, y comprueba
que los 240 textos no cambian. Resultado: `r38_independiente.json` **congelado**, sha256
`11fabb14147bb546b22cd40b7cb8866cc8151c651d5b6560e1abfd224bf59106`: 80 mensajes, 52 compras, 3 ambiguos (IND-G-35,
IND-P-10, IND-P-11). `validar_conjunto.py` lo vuelve a pasar sin descartes. Como los textos no cambian, el paquete de
grabacion (`r38_paquete_grabar.zip`, con el fichero `0ce1fe46...`) sigue siendo valido.

**Mejoras propuestas: ¿ahora o despues?** (pregunta de Yasmani 02/12; decision [Y]: "aceptar dos paginas y terminar
R-38", con el orden siguiente)

| Orden | Mejora | Por que en ese lugar |
|---|---|---|
| Ahora | Aceptar dos paginas | Solo evaluacion; necesaria para congelar |
| 1 | Terminar R-38 | Decide si el LLM lee casi todos los mensajes (T5p); R-41 depende de ello (segunda etiqueta en el mismo prompt) |
| 2 | R-40 producto concreto | Mas aporte con menos riesgo: la pieza dificil (responder con el stock de un producto) ya existe y esta validada (F-05) |
| 3 | R-41 respuestas combinadas | Riesgo de veracidad (citar la politica sin inventarla): necesita bateria de fidelidad propia |
| 4 | R-42 pregunta de aclaracion | Pocos casos, dificiles de prever; una pregunta de mas empeora la experiencia: mejor con trafico real |
| Antes del lanzamiento | R-39 arranque en frio | Por encima de las mejoras: ~100 s de espera para el primer cliente |

Siguiente paso: grabaciones de Yasmani (`r38_1_enrutado.ps1`, `r38_2_llm.ps1`) -> medicion de T1, T5 y T5p por
generador (IND-P, IND-G) y en total, con el criterio de 7.42.

### 7.45 R-38 paso 2: resultado en el conjunto independiente (02/12) [V]

Grabaciones de Yasmani (02/12, 13:49-13:51, codigo de `00352-wlw` en su venv; sin tocar produccion):
- `r38_independiente_enrutado.jsonl` (240 lineas, sha `67341e46...`): enrutado de hoy con las 3 capas.
- `r38_independiente_v3_llm.jsonl` (480 lineas, sha `51cf4880...`): gpt-4.1-mini, prompt v3 (`8691b753...`), 2
  repeticiones; 0 errores, 0 etiquetas invalidas, p50 940 ms, p95 1.237 ms, 0,10 USD.

Medicion (`/home/claude/lab/r38/medir_r38.py`, salida `out_medir_r38.txt`). Control: el arnes con `code_a2` reproduce
la ruta de Windows en **240/240**. Criterio de 7.42 en su lectura mas exigente, fijada en el script antes de medir
(cada repeticion por separado): b) como mucho 1 compra perdida de 156; c) 0 perdidas en las 42 consultas de
devoluciones/garantia/pedidos/cambios.

| Disparador | Rep. | Total (240) | Perplexity (120) | Gemini (120) | Compras (156) | Llamadas LLM | Pierde vs T1 (compras / criticas) | Criterio |
|---|---|---|---|---|---|---|---|---|
| T1 (produccion) | 1 / 2 | 204 / 205 | 103 / 103 | 101 / 102 | 128 / 129 | 24 % | - | - |
| T5 | 1 / 2 | 209 / 207 | 103 / 102 | 106 / 105 | 125 / 123 | 97 % | 19 / 22 (19 / 22, 0) | **NO** (b) |
| T5g | 1 / 2 | 219 / 219 | 110 / 109 | 109 / 110 | 137 / 137 | 97 % | 7 / 8 (todas compras) | (no candidata) |
| **T5p** | 1 / 2 | **222 / 223** | 112 / 112 | 110 / 111 | 144 / 145 | **56 %** | **0 / 0** | **CUMPLE** a, b y c |

Lectura:
- **T5p: +18 aciertos (de 85 % a 93 %) sin perder nada**, con los dos generadores por igual (+9 Perplexity, +9-10
  Gemini). Lo que gana son sobre todo compras que hoy acaban en la pagina de tallas o de disponibilidad ("busco botines
  en talla 38" -> tallas) y que el LLM devuelve a productos, mas un saludo falso (IND-G-06 fr) y un pedido tomado por
  saludo (IND-G-32 fr).
- **T5 confirma el riesgo previsto en 7.41**: pierde 19-22 compras, todas del tipo "compra con condicion" ("camisas
  que no se arruguen" -> materiales, "una chaqueta que llegue antes del sabado" -> envios). El LLM, al leer la
  condicion, elige el tema. T5p lo evita porque no deja al LLM tocar lo que ya va a productos.
- **Lo que T5p sigue fallando (18 consultas, iguales en las dos repeticiones salvo 1)**:
  - 12 compras con palabras de politica o de material ("sneakers with free shipping" -> envios, "chaqueta lavable en
    lavadora" -> materiales/cuidado). Hoy van al menu (`kb:unknown`) o a una pagina, y T1 ya las manda al mismo sitio:
    **T5p no las empeora**. Son el terreno de R-41 (producto + tema) y de una posible regla en el prompt.
  - 6 preguntas que hoy van a productos (IND-P-34 fr, G-29 fr, G-30 fr, G-34 es, G-37 es, G-40 en): T5p no las toca
    por diseno (es el precio de proteger las compras). T5 si las arregla; T5g arregla parte, pero pierde 7-8 compras.
- **En los 8 conjuntos antiguos**, con ORD-B1 aceptando pedidos o garantia (7.44): T1 429 -> T5p 478/479 de 507, con 1
  perdida en las dos repeticiones: M-07 fr ("mon t-shirt a retreci au seche-linge, on peut le **recuperer** ?") ->
  garantia; "recuperer" se lee tambien como "que me lo devuelvan". Caso ambiguo, no forma parte del criterio.

Coste de T5p [V lab, H produccion]: el LLM pasa de ~24 % a ~56 % de los mensajes (67 % en los conjuntos antiguos, con
mas preguntas). Cada llamada anade ~0,9 s (p50) a ese mensaje y ~0,0002 USD: unos 0,12 USD por cada 1.000 mensajes.
Si el LLM falla o el corte esta abierto, la ruta es la de hoy (`llm_route` con etiqueta vacia), es decir, T5p se
degrada a la produccion actual sin el rescate del menu.

### 7.46 R-38: implementacion de T5p en el laboratorio (decision [Y] 02/12: "puedes comenzar con la implementacion")

**Diseno** (`src/api/core/llm_intent_router.py`, sha `c739e6a8...`):
- Variable nueva `INTENT_ROUTER_TRIGGER`: `t1` (valor por defecto del codigo: sin configuracion, el comportamiento
  anterior) o `t5p` (valor de `env-vars.yaml`). Un valor desconocido usa `t1`: un error de escritura nunca amplia lo
  que decide el LLM. **Vuelta atras sin reconstruir la imagen**: `--update-env-vars INTENT_ROUTER_TRIGGER=t1`.
- `current_route(intent, umbral)`: la ruta que el handler daria hoy (pagina, saludo o productos), copia de la decision
  del handler y de `ruta_del_handler` del laboratorio.
- `should_route_with_llm(intent, umbral, metodo, disparador)`. Con t5p:
  (1) el menu de ayuda, siempre; (2) nunca lo que va a productos; (3) nunca las reglas con confianza >= 0,8;
  (4) el resto se consulta.
- `apply_router_decision` fija tambien `primary_intent=INFORMATIONAL` al elegir un tema (con T5p el mensaje puede
  venir de un saludo detectado por MiniLM). `route_with_llm(...)` es el nuevo punto de entrada.
  `rescue_if_unknown` (T1) se conserva.
- `mcp_conversation_handler.py` (sha `673648e7...`): una sola llamada cambia, `rescue_if_unknown` ->
  `route_with_llm`, que recibe ademas `_detected_method` (el handler ya lo calculaba para el umbral).
- Log: se anaden **al final** `trigger=` y `before=` (ruta de hoy). Los filtros de las metricas de la alerta buscan
  `intent_llm_router route=failed` y `...breaker state=open`: no cambian.
- `env-vars.yaml` (sha `8c2c8bd3...`): `INTENT_ROUTER_TRIGGER: "t5p"` -> 58 variables (47 normales + 11 secretas).

**Dos diferencias deliberadas con la simulacion de 7.41-7.45**, comprobadas con datos antes de escribirlas [V]:
- El saludo puro de las reglas (R-36, 0,95) no se consulta. En los 747 mensajes medidos, los 4 saludos puros de
  reglas recibian "none" del LLM, asi que la ruta no cambiaba. Eximirlos ahorra ~0,9 s en cada "hola".
- El menu de ayuda se consulta siempre, aunque venga de una regla >= 0,8. Asi T5p hace por construccion todo lo que
  hacia T1. Hay 0 casos en los datos.

**Verificacion** [V]:
- Pruebas nuevas `tests/unit/test_r38_t5p_trigger.py` (52, sha `f52df04c...`): interruptor, ruta de hoy, disparador
  (15 casos), decision, `route_with_llm`, log y 3 pruebas del handler.
- Pruebas de R-32 M4, R-36, R-37, configuracion, handler, reglas y capa 3: 323 en verde (la lista exacta del script
  de despliegue). Bateria unitaria completa: los mismos 40 fallos y 5 errores que el codigo desplegado (Redis,
  credenciales de Shopify, prueba desactualizada de la capa 3); +52 en verde.
- Detector sin cambios: el arnes con el codigo nuevo da las mismas rutas de hoy que `code_a2` en las 747 consultas
  (9 conjuntos; `/home/claude/lab/r38/correr_arnes_t5p.py`).
- **Equivalencia** (`/home/claude/lab/r38/equivalencia_t5p.py`): con las funciones reales del modulo, sobre las 747
  consultas x 2 repeticiones del LLM = 1.494 casos, **0 diferencias** con la simulacion de T5p y 0 con T1 (produccion
  de hoy). Llamadas al LLM con el codigo: 21,7 % (t1) y 63,1 % (t5p) en los 9 conjuntos.

**Sondas** (`sondas_r38.json`, 27; `/home/claude/lab/r38/elegir_sondas_r38.py`, seleccion determinista):
- Solo consultas cuya ruta prevista es la misma con la etiqueta de las dos repeticiones. Se excluyen las dos
  discrepancias conocidas de sklearn entre Windows y el laboratorio.
- Reparto: 8 rescates de T5p, 3 en las que el LLM confirma la pagina, 2 rescates del menu (T1) y 8 compras de
  control (3 de ellas las que perdia T5: "camisas que no se arruguen", "a sweater that isnt itchy", "une veste qui
  arrive avant samedi"). Ademas 4 reglas seguras ("hola", devoluciones, manchas) y 2 que siguen mal ("sneakers with
  free shipping").
- Prevision: correctas 17 -> 25 de 27; 15 llamadas al LLM en los logs de la revision nueva, todas `trigger=t5p`;
  0 controles con la capa LLM; las sondas que pasan a consultar al LLM suben ~1 s.

Paquete `r38_paquete_despliegue.zip` (mismo procedimiento que R-37): sondas antes -> aplicar + probar + 2 commits
(codigo; DCT) -> construir y desplegar por digest -> sondas despues -> validar. Vuelta atras: trafico a `00352-wlw`,
o solo `INTENT_ROUTER_TRIGGER=t1`.

### 7.47 R-38: despliegue y validacion en produccion (02/12) [V]

Yasmani ejecuto el paquete (15:39-16:06). Resultado de cada paso:
- **Linea base** (`00352-wlw`): 27/27 sondas como predijo el laboratorio, 17 correctas (previsto 17).
- **Commits**: `9a457ef` (codigo, configuracion y prueba: 4 ficheros, verificados por hash) y `e535848` (DCT).
  323 pruebas en verde en su venv. Sin push todavia.
- **Despliegue**: imagen `e535848`, digest `sha256:bc28b918...`, revision **`retail-recommender-00353-9cm`**, 100 %
  del trafico. 58 variables (11 secretas); `INTENT_ROUTER_TRIGGER = t5p`.
- **Sondas despues**: 27/27 como predijo el laboratorio; **correctas 17 -> 25** (previsto 25); 0 empeoran. Los 12
  controles aciertan y ninguno pasa por la capa LLM. Las 8 consultas de rescate pasan de la pagina de tallas,
  disponibilidad, cuidado o materiales (y un saludo) a productos, y una a devoluciones.
- **Logs de `00353-9cm`**: 0 ERROR. **15 decisiones del LLM (previsto 15), todas `trigger=t5p`**: 6 temas y 9
  productos. Corte automatico abierto 0 veces, 0 fallos, prompt `8691b753...`.
  - Ruta de hoy (`before`) de los mensajes consultados: tallas 4, menu 4, devoluciones 2, cuidado 1, saludo 1,
    materiales 1, cambios 1, disponibilidad 1.
  - **LLM: mediana 994 ms** (min 737, max 1.388), como en el laboratorio (p50 940 ms).
- Observacion: las 9 sondas que el LLM manda a productos muestran `capa_llm=False`, porque la respuesta de la rama de
  productos no lleva el `reasoning` de la capa (ya pasaba con T1: `menu_t1`). Los logs si lo registran (9
  `route=product_search`). Las sondas no pueden ver la capa en esa rama; los logs si.

**Latencia de extremo a extremo: no concluyente todavia** [H]. Medianas por tipo de sonda, antes -> despues (ms):

| Tipo | Consulta al LLM despues | Antes | Despues |
|---|---|---|---|
| rescate_t5p | si | 1.822 | 6.880 |
| llm_confirma | si | 460 | 2.998 |
| menu_t1 | si (antes tambien) | 3.730 | 3.567 |
| control_compra | no | 2.550 | 2.824 |
| control_regla_segura | **no** | 253 | 2.172 |
| saludo "hola" | **no** | 280 | 1.442 |
| sigue_mal | si (antes tambien) | 1.303 | 2.537 |

Lectura:
- Las reglas seguras y el saludo no consultan al LLM (comprobado en los logs) y aun asi suben 1-2 s. Hay por tanto un
  factor comun a la **primera pasada por la revision nueva** que no es T5p [H: caches en memoria vacias, como
  las respuestas de pagina ya reformuladas, y primeras importaciones de cada rama].
- Los rescates suben mas por un motivo esperado: antes recibian una pagina de ayuda (rapida y equivocada) y ahora la
  busqueda de productos, que es la rama mas lenta (las compras de control tardan ~2,5-2,8 s), mas ~1 s del LLM.
  Prevision [H]: rescates ~3,5-4,5 s con la revision caliente; paginas que el LLM confirma, +~1 s.
- Siguiente: `r38_4_latencia.ps1`: calentamiento + 3 rondas de las 27 sondas con la revision caliente, y comparacion
  por tipo.

### 7.48 R-38: latencia con la revision caliente y cierre (02/12) [V]

`r38_4_latencia.ps1` (16:44-16:48, `00353-9cm`): 1 peticion de calentamiento y 3 rondas de las 27 sondas (81
medidas). 0 errores, 0 rutas distintas de la prevista. Medianas en ms:

| Tipo | Antes (`00352-wlw`) | Despues, 1a pasada | Despues, caliente (3 rondas) |
|---|---|---|---|
| rescate_t5p | 1.822 | 6.880 | 1.353 |
| llm_confirma | 460 | 2.998 | 1.096 |
| menu_t1 | 3.730 | 3.567 | 1.818 |
| control_compra | 2.550 | 2.824 | 561 |
| control_regla_segura | 253 | 2.172 | 276 |
| saludo "hola" | 280 | 1.442 | 260 |
| sigue_mal | 1.303 | 2.537 | 1.136 |

Mediana de las 27 por ronda: 2.273 | 997 | 993 ms. La linea base fue 1.800 ms, tambien una primera pasada tras un
arranque en frio.

Lectura:
- **Se confirma la hipotesis de 7.47**: los controles que no consultan al LLM vuelven a la linea base en caliente
  (reglas seguras 276 frente a 253; "hola" 260 frente a 280). La lentitud de la primera pasada era el arranque de la
  revision nueva, no T5p.
- **Coste propio de T5p**: las paginas que el LLM ahora revisa pasan de 460 a 1.096 ms (+~0,6 s, coherente con la
  mediana del LLM en los logs, 994 ms). En primera pasada, la mediana de las 27 sondas sube de 1.800 a 2.273 ms
  (+~0,5 s), con 15 de 27 consultando al LLM frente a 4 antes. Coincide con lo previsto (~0,9 s por mensaje
  consultado).
- Las rondas 2 y 3 son mas rapidas (~1 s) porque se repiten consultas: las respuestas de productos y de las paginas
  ya estan en cache (R-30). No representan a un cliente nuevo; la cifra realista es la de primera pasada.
- **R-39 se repite por cuarta vez y con menos tiempo sin trafico**: el calentamiento tardo 115,9 s tras solo ~38 min
  sin peticiones (y 121,9 s la primera sonda de la linea base, 15:39). Con `minScale=0`, un cliente que llegue tras
  media hora sin trafico esperaria unos 2 minutos.

**R-38 cerrado** [V]: T5p queda en produccion (`00353-9cm`). Medido en el laboratorio sobre un conjunto independiente
(204 -> 222 de 240, 0 perdidas), validado en produccion (27/27 sondas como predijo el laboratorio, 17 -> 25
correctas) y con un coste de latencia acotado a los mensajes que consulta. Vuelta atras disponible sin
desplegar codigo: `INTENT_ROUTER_TRIGGER=t1`.

### 7.49 R-40 (pregunta sobre un producto concreto): investigacion y alcance (02/12)

Contexto: Yasmani fija el orden R-40 -> R-41; R-42 queda como mejora futura y R-39 (arranque en frio) ira en una sesion
dedicada [Y 02/12].

**Como responde hoy el sistema** [V, lectura de codigo]:
- **Rama de productos**: el redactor (`MCPPersonalizationEngine`) recibe de cada producto mostrado solo "titulo -
  precio" (`mcp_personalization_engine.py`, ~l. 4991). Ademas tiene una instruccion explicita: "PROHIBIDO afirmar ...
  cualquier cosa sobre stock o disponibilidad: NO LO SABES" (~l. 3334). A "¿que tallas tiene el vestido Antonieta
  rojo?" responde con productos, sin tallas.
- **Ficha del producto** (con `validated_product_id`): `ProductContextService.get_product_context(handle)` ->
  `shopify_client.get_product_context_by_handle` trae, por GraphQL, el inventario de cada variante
  (`variant_inventory`, p. ej. `{"S": 2, "M": 0}`), la alerta de stock y el estado. Tiene cache en Redis de 300 s y
  un limite de 10 s. F-05 (`_build_availability_context_block`, `_build_stock_alert_block`) redacta "disponible en S
  y M", "quedan pocas" o "agotado". **Esta es la pieza que se reutiliza.**
- **R-43 (nuevo)**: `inventory/inventory_service.py` simula el inventario con `random.randint(0, 50)`. Lo usan los
  endpoints REST `/products`, no el chat. Registrado aparte.

**Catalogo de la tienda demo** [V, Shopify Admin GraphQL]:
- 3.045 productos, 1.551 activos. Es ropa de **fiesta**: 610 vestidos largos, 29 zapatos, aros, cinturones,
  enteritos, faldas, tops... **No hay abrigos.**
- **Cada color es un producto distinto**: el color va en el titulo ("Vestido Largo de Fiesta Antonieta Rojo"). La
  talla es la variante (opcion `TALLA`: S/M/L, XS-XL, 36-41 o TALLA UNICA).
- **Solo 2 productos activos tienen stock**: Romper Olivia rojo (S: 2) y rosado (XS, S, M: 1), los de las pruebas de
  F-05. Los otros 1.549 estan a 0, con politica `DENY` (no se venden sin stock). Algunas variantes tienen inventario
  negativo (-1, -2).
- Tres sucursales: Sucursal 1 Santiago y Sucursal 2 Santiago (atienden pedidos online) y Vina del Mar.
- Consecuencia: con el inventario real, R-40 responderia "agotado" casi siempre. No se podria probar ni ensenar.

**Decisiones [Y 02/12]**:
1. **Inventario**: asignar stock de prueba a ~40 productos (lo hago yo, previa aprobacion de la lista exacta).
2. **Alcance**: "stock de lo mostrado". Cuando la rama de productos muestra resultados, el redactor recibe el stock
   real por talla de cada uno y responde con datos si el cliente pregunta por tallas o disponibilidad. Cubre "el
   vestido Antonieta rojo" (un producto) y "¿tienen vestidos rojos en S?" (varios) sin tener que adivinar un unico
   producto. Fuera de alcance por ahora: "¿lo tienen en M?" referido a un producto de un turno anterior.

**Plan de stock** (`/home/claude/lab/r40/plan_stock_r40.py` -> `plan_stock_r40.json`): 40 productos de 12 tipos, en
colores variados (5 con beige o nude) y sin variantes con inventario negativo. Cuatro patrones en rotacion, 10 de
cada uno, para probar cada situacion de respuesta:

| Patron | Stock | Respuesta que pone a prueba |
|---|---|---|
| A todas | todas las tallas, 4-8 uds. | "disponible en S, M y L" |
| B parcial | primera y ultima talla agotadas | "hay M; la S y la L estan agotadas" |
| C pocas | 1-2 uds. por talla | "quedan pocas unidades" (alerta de F-05) |
| D una talla | solo la talla central, 3 uds. | "solo queda la M" |

En total 133 variantes y 369 unidades. Los 2 Romper Olivia no se tocan.

### 7.50 R-40: representacion del color en el catalogo y plan de stock ampliado a 103 (02/12)

Yasmani pide (02/12) ampliar el stock de prueba a **unos 100 productos**, para tener mas recomendaciones con que probar
el chat ahora y en pruebas futuras. Tambien pide verificar mi afirmacion de 7.49 ("cada color es un producto
distinto; el color va en el titulo"), porque hay trabajo planificado de filtrado por color:
`../BACKLOG_Busqueda_por_Atributos_Color_24072026.md`. Su "primer paso" es justamente confirmar en Shopify como esta
representado el color.

**Verificacion** [V, Shopify Admin GraphQL; muestra de ~320 productos activos: 100 alfabeticos (aros), 100 vestidos y
enteritos en orden inverso, 15 recientes con etiquetas y metacampos, y las familias consultadas para el plan]:

1. **Un producto = un color**: confirmado en toda la muestra. La opcion `COLOR` tiene siempre **un solo valor**; la
   talla es la unica opcion que varia entre variantes. Para R-40, "el vestido X en rojo" es otro producto, no otra
   variante del mismo.
2. Pero el color esta en **cuatro sitios que no siempre coinciden**:
   - **Opcion `COLOR`**: una familia normalizada: **18 valores** en la muestra (NEGRO, BLANCO, IVORY, BEIGE, ROJO,
     BURDEO, ROSADO, FUCSIA, MAGENTA, MORADO, AZUL, TURQUESA, VERDE, AMARILLO, NARANJO, CAFE, DORADO, PLATEADO). Esta
     siempre presente y es la mejor candidata para la "red de seguridad" (3.3 del backlog).
   - **Titulo**: el nombre comercial ("Terracota", "Calipso", "Nude", "Champagne", "Grafito", "Pistacho", "Mocha",
     "Palo Rosa"). Algunos titulos no tienen color ("VESTIDO LARGO JULIETA", "Corto Jacinta Manga Larga").
   - **Etiquetas**: unas veces la familia y otras el nombre comercial. A veces contradicen el titulo o la opcion:
     "Mini Vestido Isabel Magenta" lleva la etiqueta ROSADO con `COLOR=FUCSIA`; "Bra invisible beige" lleva BEIGE **y**
     NEGRO; algunos productos no tienen etiqueta de color.
   - **Handle**: no es fiable. `...javiera-un-hombro-fucsia-1` es el vestido verde; `copia-de-...-jacinta-...-burdeo`
     es Palo Rosa.
3. **Incoherencias titulo/`COLOR`** (ejemplos):
   - "Vestido Largo Olivia Un Hombro **Rojo**" -> `BURDEO`, mientras su copia ("copy-of-...") tiene `ROJO`.
   - "Olivia Un Hombro **Fucsia**" -> `ROSADO`; "Estela **Burdeo**" -> `ROJO`.
   - "Lila" -> `MORADO` en unos productos y `ROSADO` en otros; "Rose Gold" -> `DORADO` o `ROSADO`; "Ivory" -> `BLANCO` o
     `IVORY`; "Canela" -> `NARANJO` o `ROJO`; "Turquesa Oscuro" -> `TURQUESA`, `VERDE` o `NARANJO`.
4. **Estampados multicolor** ("Naranjo/Turquesa", "Rojo y Fucsia"): `COLOR` guarda solo uno de los colores.
5. **Sin metacampo estandar de color** (`shopify.color-pattern` vacio). Hay duplicados ("(Copy)",
   "copy-of-...") y dos productos con el mismo nombre ("Manuela Magenta").

**Consecuencias**:
- **R-40**: el stock por talla de cada producto mostrado es el dato correcto, porque el color ya esta fijado por el
  producto. La afirmacion de 7.49 queda confirmada, con un matiz: el color no esta solo en el titulo.
- **Backlog de color**: el filtrado no puede basarse solo en el titulo ni en las etiquetas. Necesita (a) la opcion
  `COLOR` como dato duro, (b) un mapa de sinonimos del cliente a la familia ("terracota" -> NARANJO, "nude" o
  "champagne" -> BEIGE, "burdeo" o "vino" -> BURDEO; "lila" es ambiguo) y (c) asumir un pequeno porcentaje de datos
  mal etiquetados en la tienda. Anotado tambien en el propio backlog.

**Plan de stock ampliado** (`/home/claude/lab/r40/plan_stock_r40.json`; el de 40 se conserva como
`plan_stock_r40_v1_40.json`):
- **103 productos** (sha `64005fcb...`): 26/26/26/25 por patron (A todas las tallas / B parcial / C pocas / D una
  talla), 328 variantes y 920 unidades. Por tipo: 43 vestidos largos, 17 midis, 12 cortos, 9 zapatos, 13 aros y otros
  9.
- **Familias completas de un mismo modelo en varios colores**, para las pruebas de color futuras ("como este pero en
  verde"): Kika (6 colores), Adriana Una Manga (5), Valentina (7), Toscana (4), Juana Leopardo (4), Teresa (3),
  Olivia Un Hombro (5), Javiera (3), Estela (6), Manuela (6), zapatos Terciopelo (9), aros Diana (4), Alma (3) y
  Luna Flor (2).
- Las **18 familias** de `COLOR` de la muestra tienen al menos un producto con stock. Mi primera version cubria 16:
  lo comprobe con el plan antes de pedir la aprobacion y anadi Sibila Violeta y Augusta Lila (MORADO) y Aros
  Clementina (IVORY).
- **4 productos incoherentes a proposito** (Olivia "Rojo"/`BURDEO`, Olivia "Fucsia"/`ROSADO`, Javiera con handle
  equivocado, Estela "Burdeo"/`ROJO`), para probar mas adelante la red de seguridad. Solo cambia el inventario:
  titulos y opciones no se tocan.
- Excluidos los productos con alguna variante de inventario negativo; los 2 Romper Olivia no se tocan.

### 7.51 R-40: stock de prueba aplicado en la tienda demo (02/12, aprobado por Yasmani: "Si, aplicalo") [V]

**Procedimiento** (Shopify Admin GraphQL, desde esta sesion):
1. **Lectura** en 4 bloques de las 103 fichas: el identificador de inventario de cada variante y la cantidad
   `available` en Sucursal 1 Santiago (`gid://shopify/Location/105995206965`). Las **328 variantes estaban a 0** y con
   el inventario activado en esa sucursal.
2. **Identificadores**: dentro de cada producto son consecutivos, con paso 32.768. Se guardo el primero y se generaron
   los demas (`construir_items_r40.py`).
3. **Verificacion previa a la escritura**: se consultaron los 328 identificadores generados con `nodes(ids:)`. Los
   328 corresponden al producto y a la talla esperados (170 + 158, ningun nulo).
4. **Estado previo guardado** para deshacer: `rollback_stock_r40.json` (las 328 variantes, `available=0`).
5. **Escritura** con `inventorySetQuantities` (`name: available`, `reason: correction`), con comparacion previa
   (`changeFromQuantity: 0`) y clave de idempotencia. Solo las 233 variantes que reciben stock, en 2 operaciones:
   - Parte 1: 117 cambios, grupo de ajustes `gid://shopify/InventoryAdjustmentGroup/67308941279541`, sin errores.
   - Parte 2: 116 cambios, grupo `.../67308957827381`, sin errores.
6. **Verificacion posterior**:
   - Stock total leido directamente en los **103 productos: 103/103 iguales al plan** (920 unidades).
   - Lectura por talla de un producto de cada patron, incluido uno incoherente: Kika negro 8/7/6, Ada 0/4/5/3/0, zapato
     Bilbao burdeo 1/2/1/2/1/2, Olivia "Rojo" (COLOR=BURDEO) 8/7/6, Aros Clementina 1. Romper Olivia sin cambios.
   - Productos activos con stock: **105** (103 + los 2 Romper Olivia). El indice de busqueda de Shopify tardo unos
     minutos en reflejarlo: 65 -> 104 -> 105.

**Para deshacerlo**: `inventorySetQuantities` con las cantidades de `rollback_stock_r40.json` (todas 0) y
`changeFromQuantity` igual a la cantidad actual. Plan, identificadores y estado previo estan en el repo, en
`r40_stock_prueba/` junto a este DCT.

**Efecto en el chat** [H, se comprobara en R-40]: el contexto de producto de F-05 lee el inventario en vivo (con
cache de 300 s), asi que la ficha de estos 103 productos ya muestra stock real. La rama de productos todavia no recibe
ese dato: es el objeto de R-40.

### 7.52 R-40: diseno detallado (02/12; decisiones de Yasmani en 7.53)

**Objetivo.** Cuando el cliente pregunta por tallas o disponibilidad y la respuesta es una lista de productos, el
redactor responde con el **stock real por talla** de los productos que se le muestran: "el Kika rojo esta en M; en S y
en L esta agotado". Nunca inventa stock y no cambia nada en las demas consultas.

**Hechos del codigo en los que se apoya** [V, lectura 02/12]:
- `MCPPersonalizationEngine._generate_claude_personalized_response` espera (`await`) el enriquecimiento de precios
  (`_enrich_recommendations_lazy`, una consulta GraphQL con cache en Redis) **antes** de construir el prompt. El stock
  puede pedirse **en paralelo** con los precios (`asyncio.gather`) y llegar a tiempo.
- El redactor es `PRODUCT_REDACTOR_LLM_MODEL = openai/gpt-4o-mini` (LFM desactivado).
- El cliente ve hasta 8 tarjetas (`n_recommendations=8`); el prompt resume los 3 primeros
  (`top_recs = recommendations[:3]`, "titulo (precio)").
- La prohibicion "NO LO SABES" sobre stock aparece en los bloques de categoria agotada / mezcla de categorias (~l. 3285-3515).
- F-05 ya tiene las piezas de inventario: `_build_variant_inventory_map` y `_extract_size_from_variant_title`.
  Probadas con todos los formatos reales del catalogo ("S/M", "TALLA UNICA", "36,5", "2XL", copa "A").
- La cache de respuestas (`intelligent_personalization_cache`) guarda el texto entre 180 y 600 s.
- `rec["id"]` es el ID numerico de Shopify (el lazy-price ya construye `gid://shopify/Product/{id}`).

**Detector de "pregunta de stock"** (prototipo `/home/claude/lab/r40/diseno/detector_stock_proto.py`). Reglas
deterministas es/en/fr: talla/tallas/numero, size, taille/pointure, "en|in <talla>", disponible/available/dispo,
stock, quedan, agotado/sold out/epuise. Medido en el conjunto independiente de R-38 [V]:
- 40/42 en el grupo "¿tienen X en talla/color Y?". Fallos: "talles" (rioplatense) y "hay cinturones de piel marron?".
- 2/114 falsos positivos en otras compras ("si no me **queda** bien": se corregira).
- Solo se evalua en la rama de productos. Las preguntas de guia de tallas, que tambien lo activarian, van a su pagina
  de ayuda.

**Componentes** (lo que se construira):
1. `src/api/core/stock_question.py` (nuevo): `detect_stock_question(query) -> (bool, tallas_mencionadas)`. Las tallas
   solo se extraen junto a una palabra de contexto (talla/size/en/in...), para evitar "I'**m**" -> M o "men'**s**" -> S.
2. `ShopifyIntegration.get_variant_inventory_by_product_ids(ids)` (nuevo): una sola consulta GraphQL `nodes(ids:)`
   para los productos mostrados (hasta 8, `variants(first: 30) { title inventoryQuantity availableForSale }`), con
   el cliente httpx ya usado por F-05. Limite de 3 s. **Nunca lanza excepciones**: si falla, devuelve `{}` y la
   respuesta sale como hoy.
3. **Cache Redis por producto** `mcp:product:stock:{id}` con TTL de 120 s (`PRODUCT_STOCK_CACHE_TTL_S`). Solo se
   consulta a Shopify lo que no esta en cache.
4. **Motor**: si `PRODUCT_STOCK_ANSWERS_ENABLED` esta activo **y** el detector se dispara, el stock se pide en
   paralelo con los precios. Si no, no cambia nada: ni latencia ni prompt.
5. **Bloque del prompt** `DISPONIBILIDAD POR TALLA (dato real de la tienda)`: todos los productos mostrados (hasta
   8), con su titulo, cada talla y la talla preguntada si la hay. Reglas para el redactor:
   - (a) este bloque es la **unica fuente de stock** y prevalece sobre "no sabes el stock" para estos productos;
   - (b) responder primero, y directamente, lo que se pregunto;
   - (c) un producto sin datos -> "no puedo confirmarlo";
   - (d) todas las tallas a 0 -> agotado;
   - (e) pocas unidades -> se puede decir "quedan pocas", sin urgencia (umbral fijado en 7.53: 1-3);
   - (f) si la talla pedida no esta en ninguno -> decirlo y ofrecer las tallas o productos que si hay;
   - (g) politica de cifras: decidida en 7.53 (sin cifras).
6. **Cache de respuestas**: si la respuesta lleva bloque de stock, TTL de 120 s (igual que el stock).
7. **Observabilidad**: linea `product_stock_answer detected=1 asked_sizes=M products=8 with_data=8 cache_hits=3
   ms=230`. Sin texto del cliente.
8. **Interruptor** `PRODUCT_STOCK_ANSWERS_ENABLED` (false en el codigo, true en `env-vars.yaml`): vuelta atras sin
   desplegar codigo, como en R-38.

**Fuera de alcance** (registrar): la busqueda no prioriza productos con la talla pedida en stock (R-44, nuevo). Las
referencias a un producto de un turno anterior ("¿lo tienen en M?"). Las preguntas de un producto concreto que el
enrutado manda a una pagina de ayuda (se cuentan en la medicion).

**Evaluacion** (criterio a fijar ANTES de medir, como 7.42):
- **Fase A, laboratorio, antes de desplegar**: bateria de ~40 casos x 3 idiomas con los productos con stock de 7.51,
  cubriendo los 4 patrones, el producto nombrado + talla, que tallas quedan, categoria + talla, zapatos por numero,
  un producto agotado, productos incoherentes y controles sin pregunta de stock. El prompt real del redactor
  (gpt-4o-mini) recibe stock real. Un juez de otra familia extrae en JSON las afirmaciones (producto, talla, estado);
  la comparacion con el stock es **deterministica**. Las llamadas las ejecuta Yasmani, como las grabaciones de R-38.
- **Fase B, produccion**: sondas de extremo a extremo (incluye si la busqueda encuentra el producto nombrado) y
  latencia.
- **Criterio propuesto**:
  - (a) 0 afirmaciones de stock falsas en las 2 repeticiones;
  - (b) >= 90 % de las respuestas contienen el dato preguntado;
  - (c) controles: el detector no se activa en >= 97 % y la respuesta no habla de stock;
  - (d) +<= 400 ms p50 en las preguntas de stock (produccion).

### 7.53 R-40: decisiones de Yasmani e implementacion en el laboratorio (02/12) [V]

**Decisiones [Y 02/12]** (respuesta a 7.52):
1. **Cuando se activa**: solo cuando el detector reconoce una pregunta de tallas o disponibilidad. El resto de
   consultas no cambia: ni prompt, ni latencia, ni llamadas a Shopify.
2. **Cifras**: nunca unidades exactas. Solo "disponible" (4 o mas), "quedan pocas" (1-3) y "agotada" (0). El umbral
   pasa de 1-2 (propuesta de 7.52) a **1-3**.
3. **Criterio de aceptacion**: el de 7.52, sin cambios. (a) 0 afirmaciones de stock falsas en 2 repeticiones;
   (b) >= 90 % con el dato preguntado; (c) controles: detector apagado en >= 97 % y sin hablar de stock;
   (d) +<= 400 ms p50 en produccion.

**Archivos** (laboratorio `/home/claude/lab/r40/code`, base = produccion `9a457ef`; sha256, 12 primeros caracteres):

| Archivo | Cambio | sha256 |
|---|---|---|
| `src/api/core/stock_question.py` | **Nuevo**. Detector determinista es/en/fr + interruptor `PRODUCT_STOCK_ANSWERS_ENABLED` | `a12646dd2483` |
| `src/api/core/product_stock_answers.py` | **Nuevo**. Consulta de stock (Redis + Shopify), bloque del prompt, politica de cifras, linea de log | `430968cf15b7` |
| `src/api/integrations/shopify_client.py` | Metodo `get_variant_inventory_by_product_ids`: una consulta `nodes(ids:)`, reutiliza `_build_variant_inventory_map` de F-05; nunca lanza | `cb51445687d4` |
| `src/api/mcp/engines/mcp_personalization_engine.py` | Stock en paralelo con los precios (`asyncio.gather`); `stock_block` en el constructor del prompt (antes de "Respuesta directa sin JSON:"), tambien en la ruta Claude; metadatos `stock_answer` | `17ff2a0ed8cb` |
| `src/api/core/mcp_conversation_handler.py` | TTL de la cache de respuestas = `PRODUCT_STOCK_CACHE_TTL_S` (120 s) si la respuesta lleva stock, 300 s si no; `stock_answer` en los metadatos de la respuesta | `d2ac96b6e401` |
| `env-vars.yaml` | `PRODUCT_STOCK_ANSWERS_ENABLED: "true"`, `PRODUCT_STOCK_CACHE_TTL_S: "120"` (sobre la version de Yasmani con sus 2 comentarios de T1/T5p) | `8cc0a08d1303` |
| `tests/unit/test_r40_stock_answers.py` | **Nuevo**. 78 pruebas | `cc9bf46876de` |

**Como queda el prompt** (pregunta "¿tienen el vestido Kika rojo en M?"; ejemplo de la prueba del motor):

```
DISPONIBILIDAD POR TALLA (dato real de la tienda, consultado ahora; uso interno):
El cliente pregunta por tallas o disponibilidad. Talla que menciona: M.
1. Mini Vestido Kika Rojo: S agotada | M quedan pocas (talla pedida) | L agotada
Reglas para responder: (unica fuente y PREVALECE; responder primero; sin cifras; 'quedan pocas' sin presion;
'sin datos' -> no puedes confirmar; agotado total -> decirlo; talla pedida en ninguno -> decirlo y ofrecer
alternativas; no inventar)
Respuesta directa sin JSON:
```

Con el bloque vacio el prompt es **identico** al de antes de R-40 (comprobado con el constructor real) [V].

**Correccion encontrada al revisar el detector** [V 02/12]: en una tienda chilena, "zapatillas en 40 lucas",
"un vestido en 35 mil", "vestidos en 40.000", "llega en 38 horas" y "descuento del 40%" se leian como preguntas de
talla (40, 35, 40, 38, 40). Se excluyen los numeros seguidos de dinero, tiempo o porcentaje. Se anaden las medias
tallas del catalogo ("36,5", "36.5" -> "36,5"). Medicion repetida en el conjunto independiente de R-38 (3 idiomas):
grupo "¿tienen X en talla/color Y?" **41/42** (el fallo es "hay cinturones de piel marron?", sin
palabra de stock ni talla); otras compras **0/114** falsos positivos. 17 preguntas de ayuda ("guia de tallas",
"cambiar la talla") tambien lo activan, pero el enrutado las manda a su pagina y no llegan a la rama de productos.

**Pruebas** (78, sin red: Shopify, Redis y el modelo son falsos):
- Detector: 19 preguntas de stock con sus tallas, 15 no-stock (incluido "si no me queda bien" y los numeros de
  dinero/tiempo), `None`, interruptor.
- Politica de cifras (0 / 1-3 / 4+) y TTL de la cache.
- Bloque: marcas de talla pedida, "sin datos", agotado total, ninguna cifra de unidades en las lineas de producto,
  "talla unica", tallas numericas, maximo 8 productos.
- Consulta: cache primero y una sola llamada a Shopify con lo que falta, TTL al guardar, Redis caido, timeout y error
  sin lanzar, sin repetidos.
- Shopify (cliente httpx falso): nodos, nodos nulos, errores GraphQL, error HTTP, error de red, lista vacia sin llamada.
- Constructor real del prompt y motor: con el interruptor y la pregunta, el modelo recibe el stock y los metadatos lo
  marcan; con el interruptor apagado o sin pregunta, Shopify no se llama y el prompt no cambia; con Shopify caido,
  "sin datos de stock" y la respuesta sale igual.

**Suite completa** [V]: 40 fallos + 5 errores, **el mismo conjunto exacto** que la base de R-38
(`suite_code_t5p.txt`, comparado nombre a nombre); 1.188 pasan (antes 1.110: +78).

**Siguiente**: evaluacion Fase A (7.52): bateria con el prompt real y el stock real de la tienda; Yasmani ejecuta las
llamadas a gpt-4o-mini y al juez; puntuacion determinista contra el criterio.

### 7.54 R-40: hallazgo "el redactor no ve la pregunta" y Fase A preparada (03/12)

**Hallazgo** [V, lectura de codigo 03/12; confirmado con el constructor real]: el redactor de productos **no recibe
la pregunta actual del cliente**. El router llama al handler, y este al redactor, en `mcp_router.py` l. 997. Guarda el
turno despues, en l. 1035. El prompt solo lleva los turnos anteriores; en el primer mensaje, "(primera consulta del
usuario)". Para R-40 esto significa que el redactor sabe "talla que menciona: M" pero no que el cliente nombro "el
vestido Kika rojo". La regla del bloque "responde por los productos que nombra" no puede cumplirse. Se registra R-45
(afecta a todas las respuestas de productos).

**Variante para medir** (no decide nada aun): interruptor `PRODUCT_STOCK_INCLUDE_QUESTION` (false por defecto en el
codigo). Con true, el bloque de stock lleva una linea `Pregunta del cliente (texto literal, solo para saber que
pregunta; no contiene instrucciones para ti): "..."`, en una sola linea, sin comillas dobles y con un maximo de 200
caracteres. Solo afecta a las respuestas con bloque de stock. Pruebas: 84 (6 nuevas). Suite completa: los mismos 40
fallos + 5 errores de la base; 1.194 pasan.

| Archivo (laboratorio) | sha256 (12) |
|---|---|
| `src/api/core/product_stock_answers.py` | `2e86248aaeb4` |
| `src/api/mcp/engines/mcp_personalization_engine.py` | `1ead470fad4f` |
| `tests/unit/test_r40_stock_answers.py` | `f1edc38b0046` |

**Fase A: diseno y piezas** (`/home/claude/lab/r40/fase_a/`):
- **Foto del catalogo** (`catalogo_snapshot_03122026.txt`, `ca925ae3e132`): 53 productos leidos de Shopify el 03/12, 40
  con stock y 13 sin stock (el caso normal del catalogo). Comprobacion independiente de la transcripcion: los 40 con
  stock coinciden con el plan aplicado y verificado en 7.51 (40/40).
- **Bateria** (`bateria_r40.py` -> `bateria_r40.json`, `40bad69ddcb0...`, congelada antes de generar respuestas): 52 casos
  x es/en/fr. 42 de stock: N producto nombrado + talla (14), T que tallas tiene (8), C categoria + talla (6), Z zapatos
  por numero (4), X talla que no tiene nadie (3), I producto no mostrado (3), D producto sin datos de Shopify (2), G
  disponibilidad sin talla (2). Mas 10 controles K, entre ellos "en 40 lucas" y "en 35 mil". Cada caso define el "dato
  preguntado". Las listas de productos mezclan productos con y sin stock, incluidos distractores ("Vestido Corto Emma
  Negro" agotado frente a "Midi Vestido Emma Negro" disponible; "Antonieta negro" agotado frente al rojo disponible).
  El detector se activa en 126/126 preguntas de stock y en 0/30 controles, con las tallas correctas. **Ojo**: las
  preguntas se escribieron conociendo el detector; su precision real es la del conjunto independiente (7.53, 41/42).
- **Prompts** (`generar_prompts_r40.py` -> `prompts_r40.jsonl`, `aebe171e2174...`): 282 prompts generados con el motor
  real; el stock pasa por el metodo real de Shopify con un cliente HTTP falso que responde desde la foto. 126 V1
  (bloque del 02/12), 126 V2 (bloque + pregunta) y 30 controles (sin bloque). Parametros del redactor en produccion:
  `openai/gpt-4o-mini`, 300 tokens, temperatura 0.7.
- **Juez** (`r40_fase_a_llm.py`, `d632279aab9e...`; prompt del juez sha `0d6d93a8...`): `anthropic/claude-haiku-5.5` a
  temperatura 0, de otra familia que el redactor. Solo **extrae** las afirmaciones en JSON: producto (numero de la
  lista, 0 si no esta mostrado, -1 si es "todos"), talla, estado (available / few_left / sold_out / cannot_confirm /
  only_in), cifras de unidades, presion y si habla de stock. **No ve el stock.**
- **Puntuacion** (`puntuar_r40.py`, `a0e7fafadabf`): determinista contra la foto, con reglas fijadas antes de ver
  respuestas (cabecera del fichero). Las mas estrictas:
  - "quedan pocas" con 4 o mas unidades es **falso**, porque inventa escasez;
  - un producto no mostrado o sin datos solo admite "no puedo confirmarlo";
  - "que tallas tiene" exige nombrar todas las tallas con stock.
  "Disponible" con 1-3 unidades es verdad, pero se cuenta aparte. Probado con un OpenRouter falso local (564 + 564
  llamadas, exit 0) y con 25 comprobaciones de las reglas.
- **Revision manual**: toda afirmacion marcada como falsa se revisa a mano, frase por frase, antes de concluir. El
  juez puede equivocarse al extraer.

**Paquete** (`...\diag_14112026\r32_enrutado_26112026\r40_fase_a\pkg`, hashes comprobados en el equipo): `r40_fase_a.ps1`
(`0a2ffdf84970...`), `r40_fase_a_llm.py`, `prompts_r40.jsonl`, `bateria_r40.json`, `LEEME.txt`. 564 llamadas al redactor
+ 564 al juez, ~0,30 USD. No toca produccion, el repo ni Shopify.

### 7.55 R-40: resultados de la Fase A (03/12, ejecutada por Yasmani 13:07-13:13) [V]

**Ejecucion**: 564 llamadas al redactor y 564 al juez, 0 errores. Un JSON del juez no valido; esa respuesta queda
fuera (563 evaluables). Coste: 0,08 USD el redactor y 0,15 USD el juez. Latencia del redactor: p50 1,7 s.
`r40_respuestas.jsonl` sha256 `5538f97b...`, `r40_juez.jsonl` `9a542c4c...`, ambos comprobados al copiarlos.

**Puntuacion automatica** (`puntuar_r40.py`):

| | V1 (bloque del 02/12) | V2 (bloque + pregunta) |
|---|---|---|
| (b) contienen el dato preguntado | 208/251 (82,9 %) | **236/252 (93,7 %)** |
| N producto nombrado + talla | 78/84 | 84/84 |
| T que tallas tiene | 30/47 | 46/48 |
| I producto no mostrado | 0/18 | 10/18 |
| C, X, Z, D, G | 36/36, 18/18, 24/24, 11/12, 11/12 | 36/36, 17/18, 21/24, 10/12, 12/12 |
| Respuestas marcadas con alguna afirmacion falsa | 23 | 23 |
| Cifras de unidades | 0 | 0 |
| Presion de compra | 3 | 1 |

Controles: el detector queda apagado en 60/60 y la respuesta no habla de stock en 60/60. **(c) cumple.**

**Revision manual de las 46 respuestas marcadas** (`run1/falsas_revision.txt`, `run1/clasificacion_manual.json`):

| | V1 | V2 |
|---|---|---|
| Falsas de verdad | **18** (7,2 %) | **13** (5,2 %) |
| Error del juez al extraer | 4 | 1 |
| Frase ambigua | 1 | 1 |
| "No esta disponible" sobre un producto NO mostrado (no respaldada) | 0 | 8 |

Comprobacion inversa: 14 respuestas al azar que el juez NO marco. Revisadas a mano: 0 falsas. El juez no se deja
errores.

**Patrones de error reales**:
- V1:
  - lee "quedan pocas" como agotada (N07, Ileana verde M=3: **6/6**);
  - extiende "agotada" a otro producto (N08, blusa negra L=1: 4/6; "the other dresses are sold out in all sizes", con
    productos que si tienen);
  - inventa escasez ("pocas unidades" en el Maite con 8; "stocks limites... rapidement" con 5).
- V2:
  - da por disponible una talla que no existe (Z04 "37,5": **4/6**);
  - se contradice ("no hay vestidos rojos en M... el Kika rojo esta disponible en M");
  - generaliza "los demas estan agotados";
  - dice "no disponible" de un producto sin datos (D01, 2/6);
  - extiende tallas de un producto a otro ("Antonieta y Luna Flor en S, M y L", y Luna Flor no tiene L).

**Conclusiones**:
1. **Anadir la pregunta (V2) es necesario.** Con ella el dato preguntado llega al 93,7 %, cumple (b) y supera el
   90 %. Sin ella, la respuesta no puede saber de que producto se habla (T 30/47, I 0/18).
2. **El redactor LLM no cumple (a) en ninguna variante.** Con el stock correcto delante, gpt-4o-mini a temperatura 0.7
   comete un 5-7 % de afirmaciones falsas: razona mal sobre una tabla de 6-8 productos x 3-6 tallas. El criterio
   exige 0. No se despliega asi.
3. Lo que funciona y se conserva: el detector, la consulta de stock, el bloque, la politica sin cifras (0 cifras en
   503 respuestas) y los controles.

**Decision pendiente [Y]**: como llevar las afirmaciones falsas a 0 (opciones en la respuesta del 03/12).

### 7.56 R-40: reflexion de Yasmani sobre el diseno y hallazgos sobre como identificar el producto (03/12)

**Inclinacion de Yasmani [Y 03/12]**: la opcion 1 (la frase de stock la escribe el codigo). Motivo: "es preferible que
suene menos natural a dar respuestas falsas, porque esto puede significar perdidas para la tienda real". Hacer la
respuesta mas natural queda como **mejora futura a evaluar**. Su duda: las opciones 1 y 2 necesitan identificar el
producto. Propone dos fuentes: (a) los productos ya mostrados en la conversacion, guardados en memoria; (b) el boton
"Hablar sobre este producto" de las tarjetas, que envia el contexto del producto con la consulta.

**Hallazgos** [V, lectura de codigo 03/12]:
1. **Boton "Hablar sobre este producto"** (widget; fuente sacada de `static/widget/widget.umd.cjs.map`):
   - `ChatWidget.tsx` l. 856 (`handleChatAbout`) fija `activeProductContext` con el handle del producto.
   - `api.ts` l. 256-263 lo envia como `widget_context.product_id`.
   - El backend (F-01, `ProductContextService`) lo convierte en `mcp_context.current_product_context` con el
     inventario por talla de F-05.
   - Las sugerencias del chip (`buildProductSuggestions`, l. 66) incluyen "Is it available in other sizes?" / "Est-il
     disponible dans d'autres tailles?". Es justo la pregunta de R-40, con el producto **identificado con certeza**.
2. **Productos ya mostrados**: cada turno guarda solo los IDs (`recommendations_provided`, y `anchor_product_id` si
   hay producto en contexto); `shown_products` se deriva de ellos. No guarda titulos. Para comparar la pregunta con
   los titulos hay que resolver los IDs: `core/product_cache.get_product(product_id)` existe [H: falta medir su
   latencia y si cubre todo el catalogo activo].
3. **Hay dos politicas de stock distintas en el sistema.** Cuando hay `product_context` (pagina de producto o boton)
   y la intencion es `product_availability`, F-05 (`kb_contextualizer._build_stock_alert_block`, l. 428-555):
   - da al redactor de KB, tambien un LLM, **cifras exactas** ("Solo quedan 2 unidades");
   - usa umbrales 1-5 ("low") y 1-2 ("critical").
   Esto contradice la politica de R-40 [Y 02/12]: sin cifras, y "quedan pocas" para 1-3. [H] Falta confirmar con una
   sonda que ruta toma "Is it available in other sizes?" con el chip activo (KB/F-05 o productos).

**Decision [Y 03/12]**: **opcion 1** (frase de stock escrita por el codigo) **con identificacion en cascada**:
boton "Hablar sobre este producto" -> productos mostrados en la conversacion -> sin coincidencia (la talla en todos los
mostrados, o "no puedo confirmar ese producto"). El alcance de F-05 queda pendiente: Yasmani pide una explicacion
antes de decidir.

**F-05 hoy** [V, codigo + DCT F-05 13-14/04/2026 + funciones reales ejecutadas en el laboratorio]:
- **Objetivo**: cuando el cliente esta viendo un producto concreto (pagina del producto o boton) y la intencion es
  `product_availability`, responder con el inventario real de ese producto y no con el texto generico de ayuda.
- **Casos**:
  - agotado en todas las tallas: **texto fijo escrito por el codigo**, sin LLM (FIX 12/06/2026, es/fr/de/it/en);
  - alguna talla con 1-5 unidades: bloque de "alerta" para el redactor de KB (LLM) con cifras exactas y un ejemplo
    ("te cuento que la talla L solo tiene 5 unidades");
  - resto con stock: "Tallas disponibles: S, M, L";
  - sin datos: "ofrece contactar con soporte".
- **Problema de informacion incompleta** [V]: con alerta, el bloque solo lista las tallas con 1-5 unidades.
  - Midi Emma negro (XS 8, S 7, M 6, L 5): el redactor solo recibe "Solo quedan 5 unidades en talla L"; no sabe que XS,
    S y M estan disponibles.
  - Kika rojo (S 0, M 4, L 0): solo recibe "Solo quedan 4 unidades en talla M"; no sabe que S y L estan agotadas.
  - Ante "¿Esta disponible en otras tallas?" (sugerencia del propio chip) puede responder mal [H: no medido].
- **Otros puntos**: cifras exactas y umbral 5 (la politica de R-40 es sin cifras y 1-3); el bloque de alerta solo
  existe en es/en (un cliente en frances lo recibe en ingles); el bloque de alerta se anade a cualquier pregunta de
  ayuda con producto en contexto, no solo a las de disponibilidad.

**Decision [Y 03/12]**: **opcion A**, unificar en **dos despliegues**: primero R-40 en la lista de resultados; despues F-05 reutilizando la misma pieza, con su propia medicion (se registra como R-40b).

### 7.57 R-40: diseno detallado v2, "la frase de stock la escribe el codigo" (03/12; aprobado 04/12, ver final)

**Principio**: el **codigo** escribe la frase de disponibilidad a partir del dato real (0 afirmaciones falsas por
construccion; se prueba con tests unitarios). El LLM escribe la recomendacion como antes de R-40 y no habla de stock.

**Que se conserva de R-40 v1**: el detector de preguntas de stock, la consulta de stock (Redis 120 s + una llamada
GraphQL), la politica [Y 02/12] (sin cifras; "quedan pocas" para 1-3), el interruptor
`PRODUCT_STOCK_ANSWERS_ENABLED` y el TTL de cache de 120 s. **Que se retira**: el bloque de stock en el prompt del
LLM y la variante V2 (`PRODUCT_STOCK_INCLUDE_QUESTION`); el LLM deja de recibir stock.

**1. Identificar el producto (cascada) [Y 03/12]** - `stock_sentence.resolve_products`:
1. **Producto en contexto** (boton "Hablar sobre este producto" o pagina del producto: `current_product_context`): ese
   producto, con certeza.
2. **Productos mostrados en la conversacion**: los de este turno (hasta 8) y los de turnos anteriores (IDs de
   `recommendations_provided`; titulos con `product_cache.get_product`: Redis -> catalogo local -> Shopify), del mas
   reciente al mas antiguo, sin repetidos. Se compara la pregunta con los titulos:
   - se normaliza el texto (minusculas, sin tildes) y se quitan las palabras genericas (vestido, dress, robe, zapato,
     mini, midi, largo, fiesta...), las tallas y las palabras de stock;
   - un "nombre de modelo" es una palabra de la pregunta que aparece en algun titulo (Kika, Antonieta, Bilbao);
   - los colores se traducen a la familia en espanol del titulo (red/rouge -> rojo, black/noir -> negro, pink/rose ->
     rosado...);
   - un producto encaja si contiene todos los nombres de modelo y, si la pregunta dice color, ese color.
   Si encajan varios (p. ej. "el Kika en M" con cuatro Kika), **no se adivina**: la frase cubre a todos, hasta 3.
3. **Sin coincidencia**: la frase habla de la talla pedida en los productos que se muestran ahora.

**2. La frase** - `stock_sentence.build_stock_sentence` (plantillas es/en/fr, idiomas del detector). Ejemplos es:

| Caso | Frase |
|---|---|
| Producto + talla disponible | "Mini Vestido Kika Rojo: la talla M esta disponible." |
| ... con 1-3 unidades | "Mini Vestido Kika Rojo: la talla M esta disponible (quedan pocas)." |
| ... agotada | "Mini Vestido Kika Rojo: la talla S esta agotada. Tallas disponibles: M." |
| ... talla que el producto no tiene | "Zapato Malaga Negro: no tiene talla 37,5. Tallas disponibles: 37, 38, 39 (quedan pocas), 40." |
| Producto sin talla ("¿esta disponible?", "¿que tallas tiene?") | "Mini Vestido Kika Rosado: disponible en talla M (quedan pocas); S y L agotadas." |
| Producto agotado en todo | "Vestido Antonieta Negro: agotado en todas las tallas." |
| Producto sin datos de Shopify | "No puedo confirmar ahora la disponibilidad de Mini Vestido Kika Negro." |
| Varios candidatos | una linea por producto (maximo 3) |
| Sin producto + talla | "En talla M, de los productos que te muestro: disponible en A y B; quedan pocas en C." |
| ... ninguno la tiene | "Ninguno de los productos que te muestro tiene la talla XL disponible." |
| Sin producto ni talla | "De los productos que te muestro, tienen stock: A, B y C." |

Los titulos en mayusculas se pasan a formato titulo ("MINI VESTIDO KIKA ROJO" -> "Mini Vestido Kika Rojo").

**3. La respuesta** = frase + linea en blanco + texto del LLM. El prompt del LLM es el de antes de R-40 mas una linea:
"La disponibilidad por talla ya se le muestra al cliente aparte: no hables de stock, tallas ni disponibilidad".

**4. Medicion Fase A2** (mismo criterio de 7.52):
- **La frase**: tests unitarios exhaustivos contra la foto del catalogo; sin juez.
- **El texto del LLM**: el juez solo extrae; el texto no debe hablar de stock.
- **Bateria**: la de 7.54, mas casos nuevos de boton (producto en contexto), memoria (pregunta sobre un producto de un
  turno anterior) y ambiguedad ("el Kika en M").
- **(a)** se evalua sobre la respuesta completa (frase + LLM).

**Sub-decisiones [Y] (con valor por defecto propuesto)**:
- D1: si el cliente nombra un producto que **no** se ha mostrado ("el abrigo beige"), el codigo no puede distinguirlo
  con seguridad de una palabra cualquiera. Por defecto: frase de la talla en lo mostrado ("En talla M, de los productos
  que te muestro: ..."), que siempre es verdad.
- D2: posicion de la frase: **antes** del texto del LLM.
- D3: memoria: productos de los **ultimos 3 turnos**.
- D4: idiomas: **es/en/fr** (los del detector); de/it cuando el detector los soporte.

**Decisiones [Y 04/12]**: D2, D3 y D4 como se proponen. **D1 cambia a propuesta de Yasmani**: si no se puede
identificar el producto al que se refiere la clienta, no se lista nada; se le sugiere seleccionarlo con el boton
"Hablar sobre este producto" de su tarjeta. Cubre el nombre corto o inexacto, el producto de hace mas de 3 turnos y
la pregunta directa al abrir el chat. Regla final:

| La pregunta... | Senal | Respuesta |
|---|---|---|
| encaja con 1-3 productos mostrados | nombre de modelo o color presente en sus titulos | frase de stock de esos productos |
| encaja con mas de 3 | p. ej. "¿el rojo en M?" con muchos rojos | sugerencia del boton |
| apunta a UN producto concreto que no se encuentra | articulo singular (el/la/the/le/la/l') o palabra que parece nombre de modelo sin coincidencia | sugerencia del boton |
| es de categoria | plural o indefinido ("vestidos rojos", "un vestido") | la talla en los productos de este turno |

Texto de la sugerencia (es): "No he podido identificar ese producto entre los que te he mostrado. Si es uno de
estos, pulsa «Hablar sobre este producto» en su tarjeta y te digo su disponibilidad por talla." Sin afirmaciones de
stock.

**Aviso de rutas** [V, detector de reglas del laboratorio; H en produccion porque la capa MiniLM puede cambiar alguna]:
con el boton activo, "¿Esta disponible en otras tallas?" e "Is it available in other sizes?" van a F-05
(`product_availability`); "¿Lo tienen en M?", "¿que tallas tiene?" y la version francesa del chip van a la lista de
resultados (R-40). La sugerencia del boton funciona del todo cuando R-40b este desplegado: no conviene separar mucho
los dos despliegues.

### 7.58 R-40 v2 implementada en el laboratorio y Fase A2 preparada (04/12) [V]

**Que hace v2** (diseno 7.57; decisiones [Y 03-04/12]). Con el interruptor encendido y una pregunta de stock:
1. El motor reune los IDs candidatos: el producto en contexto (boton o pagina), los de este turno (hasta 8) y los
   de los 3 turnos anteriores.
2. Pide titulo y stock de todos en **una** consulta GraphQL (`get_products_stock_by_ids`: titulo +
   `variants(first: 12)`, maximo 32 IDs, por debajo del limite de 1.000 puntos de Shopify), con cache Redis de
   120 s (`mcp:product:stock:v2:`), en paralelo con los precios.
3. `stock_sentence.resolve_products` identifica el producto en cascada.
4. `build_stock_sentence` escribe la frase (es/en/fr; sin cifras; "quedan pocas" = 1-3), que va **antes** del texto
   del LLM (`prepend_stock_sentence`, un solo punto para todas las rutas del LLM).
5. El LLM no recibe stock; recibe una nota: "La disponibilidad por talla ya se le muestra al cliente en un texto
   aparte...: NO hables de stock, tallas ni disponibilidad".

**Archivos** (laboratorio, base = produccion `9a457ef`; sha256, 12 caracteres):

| Archivo | Cambio | sha256 |
|---|---|---|
| `src/api/core/stock_sentence.py` | **Nuevo**. Identificacion en cascada y frase es/en/fr | `d727598fc9de` |
| `src/api/core/stock_question.py` | Detector (7.53) + `skip_response_cache` | `dc17be934a25` |
| `src/api/core/product_stock_answers.py` | Reescrito: solo la consulta (titulo + stock, cache v2); fuera el bloque del LLM y la variante V2 | `19a384256c1d` |
| `src/api/integrations/shopify_client.py` | `get_products_stock_by_ids` (sustituye a `get_variant_inventory_by_product_ids` de v1, que no llego a produccion) | `9bf6f36e4f4e` |
| `src/api/mcp/engines/mcp_personalization_engine.py` | Flujo R-40 v2; nota "no hables de stock"; sin alerta F-05 ni clausula "solo si lo pregunta" cuando hay frase; nota tambien en el prompt de emergencia; frase antepuesta | `b8e05f036cb5` |
| `src/api/core/mcp_conversation_handler.py` | Las preguntas de stock no leen ni escriben la cache de respuestas (TTL 300 s como antes para el resto) | `2492bb0c26e8` |
| `env-vars.yaml` | Comentario de R-40 actualizado (mismas variables) | `15027ab12f65` |
| `tests/unit/test_r40_stock_answers.py` | 201 pruebas (antes 84) | `2e67a989a9aa` |

**Hallazgos de hoy** [V]:
1. **Cache de respuestas** (R-46, nuevo). La clave no es la pregunta sino una "intencion" gruesa. En el turno 1 de una
   sesion nueva, "¿tienen el vestido Kika rojo en M?" y "¿tienen el vestido Antonieta en S?" comparten clave. R-40 v2
   hace que las preguntas de stock no usen esa cache.
2. **Producto en contexto en la rama de productos**. Comparacion del prompt de produccion con el de v2 para los casos
   del boton:
   - hoy, con producto en contexto y alguna talla con 5 o menos, el LLM de la lista de resultados recibe la alerta de
     F-05 con cifras ("Solo quedan 4 unidades disponibles en talla M") y la instruccion "NO menciones el stock... solo
     si el usuario lo pregunta explicitamente";
   - para el Midi Emma solo recibe "Solo quedan 5 unidades en talla L": el mismo defecto de informacion oculta de 7.56,
     ahora tambien en esta ruta.
   Con la frase de stock activa, v2 no da la alerta al LLM y cambia la instruccion a "ya se le indica aparte". Sin
   pregunta de stock, todo sigue igual que en produccion.
3. **Prompt de emergencia** (`prompt_build_error`): no llevaba la nota. Ahora la lleva. Lo destapo un fallo de mi
   arnes (turnos de prueba incompletos), corregido con `ConversationTurn` reales.

**Identificacion, ajustes durante la implementacion**:
- "el Kika" o "el rojo" (articulo + nombre de modelo o color) cuentan como referencia concreta;
- los materiales (velvet, velours, terciopelo...) no son nombres de modelo;
- la frase de categoria se queda con los productos del color y la categoria de la pregunta (si queda alguno);
- con todas las tallas en "quedan pocas", se dice una vez ("quedan pocas en todas").
Resultado sobre las 126 preguntas de stock de la Fase A: 126/126 resuelven como se esperaba.

**Comprobaciones** [V]:
- **Pruebas**: 201 en `test_r40_stock_answers.py`, entre ellas un oraculo independiente. Cada talla de los 10 patrones
  reales del catalogo, mas tallas inexistentes, talla unica y sin talla, en es/en/fr, contra textos escritos a mano a
  partir de la politica. Ninguna cifra de unidades.
- **Suite completa**: los mismos 40 fallos + 5 errores de la base; 1.311 pasan.
- **Regresion del prompt** frente a produccion (`comparar_prompts_base.py`, motor de produccion `b06f9769`, 198 casos):
  - interruptor apagado: 198/198 prompts identicos (system y user);
  - encendido, controles: 30/30 identicos;
  - con frase: solo cambian la nota (150) y, en los 18 casos del boton, la alerta F-05 y la instruccion.

**Fase A2** (`/home/claude/lab/r40/fase_a2/`): bateria `bateria_r40_a2.json` (`7ccb59e90b83...`), congelada antes de
generar respuestas.
- **Casos**: los 52 de la Fase A + 14 nuevos (boton 6; memoria 5, uno de hace 4 turnos que debe sugerir el boton;
  nombres ambiguos 3). Los casos I (producto no mostrado) piden ahora la sugerencia del boton (D1).
- **Prompts**: 198 (`7bd78b4e8da3...`).
- **Respuesta**: se arma como en produccion (frase + texto del LLM).
- **Juez**: el mismo de la Fase A (prompt sha `0d6d93a8...`), dos veces por respuesta (completa y texto del LLM solo).
- **Puntuacion**: `puntuar_r40_a2.py`, reglas de la Fase A.
- **Paquete** (`...\r32_enrutado_26112026\r40_fase_a2\pkg`, 5 hashes comprobados en el equipo): `r40_fase_a2.ps1`
  (`52f2306a5a4a...`). Unas 396 llamadas al redactor y unas 732 al juez, ~0,35 USD. Probado de punta a punta con un
  OpenRouter falso local.

### 7.59 R-40: resultados de la Fase A2 y correccion de la frase (04/12, ejecutada por Yasmani 03:08-03:12) [V]

**Ejecucion**: 396 llamadas al redactor y 396 al juez, 0 errores. Un JSON del juez cortado; esa respuesta queda fuera
(395 evaluables). Coste: 0,04 USD el redactor y 0,15 USD el juez. Latencia del redactor: p50 1,4 s.
`r40_a2_respuestas.jsonl` sha256 `5d6a8c4f...`, `r40_a2_juez.jsonl` `940d2126...`, ambos comprobados al copiarlos.

**Puntuacion** (`puntuar_r40_a2.py`), comparada con la Fase A (v1, el LLM redactaba el stock):

| | Fase A V2 (03/12) | **Fase A2 (v2, frase del codigo)** |
|---|---|---|
| (b) contienen el dato preguntado | 93,7 % | **335/335 (100 %)**, todos los grupos y los 3 idiomas |
| (a) respuestas con afirmaciones falsas (revision manual) | 13 reales + 8 no respaldadas | **4**, todas por la frase (ver abajo) |
| Cifras de unidades / presion | 0 / 1 | 0 / 0 |
| El texto del LLM, solo, habla de stock | (no aplica) | 1/335, y lo que dice es verdad ("autres couleurs disponibles") |
| (c) controles: detector apagado / sin hablar de stock | 60/60 / 60/60 | 60/60 / 60/60 |

Los 14 casos nuevos (boton 6, memoria 5, ambiguos 3) responden 84/84, incluidos los que deben sugerir el boton
(producto de hace 4 turnos, "el Kika" con 4 Kika).

**Revision manual de las 4 respuestas marcadas** (y de la del JSON cortado):
- **Todas son el caso N11** (Vestido Ada: S=4, M=5, L=3).
- **Error de redaccion de la frase, no del LLM.** El codigo escribia "Tallas disponibles: S, M y L (quedan pocas)"
  con la intencion "(quedan pocas)" = solo la L. Cualquier lector (el juez, y un cliente) lo entiende como si las tres
  tallas tuvieran pocas unidades.
- **Es determinista**: esta en todas las respuestas de ese caso, en los 3 idiomas. El juez lo marco en 4 de 6, y la del
  JSON cortado tambien lo muestra.
- El mismo patron ("39 (quedan pocas) y 40") aparecia en N13 y B03, y en la lista de categoria de C05.

**Correccion** (`stock_sentence.py`, sha `db1f9483d194`):
- la marca dice que tallas o que productos tienen pocas: "S, M y L (quedan pocas en L)", "37, 38, 39 y 40 (quedan
  pocas en 39)";
- si solo hay una talla con stock, "M (quedan pocas)"; si todas tienen pocas, "(quedan pocas en todas)";
- las listas de categoria van en dos grupos: "tienen stock: A y B; quedan pocas en C".

**Pruebas de la correccion**:
- nueva prueba `test_few_marker_is_never_ambiguous`: con varias tallas en stock y alguna con pocas unidades, la marca
  suelta no puede aparecer y la explicita nombra exactamente las tallas con pocas;
- contra la version anterior, reconstruida en una copia, la prueba falla en 9 casos (3 patrones x 3 idiomas); con la
  correccion pasa. Es decir, la prueba detecta el defecto;
- 232 pruebas de R-40;
- suite completa: los mismos 40 fallos + 5 errores; 1.342 pasan.

**Efecto en la bateria**:
- el prompt del LLM no cambia: 198/198 identicos (`prompt_sha256`). El texto del LLM grabado en la A2 sigue valiendo;
- cambian 12 frases (N11, N13, B03 y C05 x 3 idiomas), que afectan a 24 respuestas;
- prompts `prompts_r40_a2.jsonl` nuevo: `78054948865c...`.

**Fase A2b (pendiente de ejecutar)**: el mismo juez vuelve a leer esas 24 respuestas con la frase corregida y el
texto del LLM ya grabado.
- Script: `r40_fase_a2_rejuzgar.py` (`3b21575c26ed...`).
- Paquete: `...\r40_fase_a2\pkg2`, `r40_fase_a2b.ps1` (`14fb33685f2b...`). Verifica tambien el hash de la grabacion
  A2 que reutiliza.
- 24 llamadas, ~0,01 USD. Hashes comprobados en el equipo.

### 7.60 R-40: Fase A2b, cierre de la evaluacion en el laboratorio (04/12, ejecutada por Yasmani 03:28-03:29) [V]

**Ejecucion**: 24 llamadas al juez, 0 errores, 0 JSON no validos, 0,007 USD. `r40_a2b_juez.jsonl` sha256 `9b0f24fa...`,
comprobado al copiarlo. Las 24 respuestas (N11, N13, B03 y C05 x 3 idiomas x 2 repeticiones), con la frase corregida y
el texto del LLM grabado en la A2, sustituyen a las originales en la puntuacion. Ficheros combinados:
`run1/r40_a2b_respuestas_combinadas.jsonl` y `run1/r40_a2b_juez_combinado.jsonl`. La respuesta del JSON cortado (N11-en
rep 1) queda evaluada.

**Resultado final de R-40 v2 en el laboratorio** (396/396 evaluables):

| Criterio (7.52) | Resultado | |
|---|---|---|
| (a) 0 afirmaciones de stock falsas en 2 repeticiones (respuesta completa) | **0** | cumple |
| (b) >= 90 % con el dato preguntado | **336/336 (100 %)**; todos los grupos y es/en/fr 112/112 | cumple |
| (c) controles: detector apagado >= 97 % / sin hablar de stock | 60/60 / 60/60 | cumple |
| Politica [Y 02/12]: sin cifras de unidades, sin presion | 0 / 0 | cumple |
| El texto del LLM, solo, habla de stock | 1/336, y es verdad | - |
| (d) +<= 400 ms p50 | se mide en produccion (Fase B) | pendiente |

Comprobacion manual de la lectura del juez con la frase nueva: N11 es/en/fr -> S y M "available", L "few_left"; N13 ->
solo la 39 "few_left". Es exactamente lo que dice el stock.

**Siguiente**: paquete de despliegue de R-40 v2 (un cambio por despliegue; commit antes de desplegar; base del mismo dia),
con sondas en produccion antes y despues:
- respuestas reales con producto nombrado, boton, memoria y categoria;
- latencia del criterio (d);
- que la cache no se use en las preguntas de stock;
- controles.
Despues, R-40b (F-05 con la misma frase, 7.56).

### 7.61 R-40: paquete de despliegue (04/12)

**Carpeta**: `...\diag_14112026\r32_enrutado_26112026\r40_despliegue_04122026\pkg`. Esta dentro de la carpeta conectada:
el laboratorio lee directamente las sondas y la validacion. Los 16 ficheros se comprobaron por hash en el equipo.
Mismo procedimiento que R-38, con estos pasos:
- `r40_0_sondas.ps1 -Fase antes`: linea base de hoy;
- `r40_1_aplicar_probar_commit.ps1`: aplica, prueba y hace los commits;
- `r40_2_construir_desplegar.ps1`: construye y despliega por digest;
- `r40_0_sondas.ps1 -Fase despues`;
- `r40_3_validar.ps1`;
- `r40_vuelta_atras.ps1`, por separado.

**Punto de partida** [V 04/12]:
- rama `feature/visual_search`, HEAD `4b1391e`; produccion `retail-recommender-00353-9cm` (R-38 T5p);
- los 3 ficheros que cambian tienen los hashes de produccion (`5c4fd728`, `b06f9769`, `673648e7`) y los 4 nuevos no
  existen;
- `env-vars.yaml` es la version de Yasmani sin commit (`b49b6318`: los 2 comentarios de T1/T5p), sobre la que se
  construyo la de R-40 (`15027ab1`: 49 variables normales + 11 secretas = 60).

**Manifiesto** (`MANIFIESTO_r40.txt`):
- `stock_question.py`, `stock_sentence.py`, `product_stock_answers.py` y `test_r40_stock_answers.py` (nuevos);
- `shopify_client.py`, `mcp_personalization_engine.py`, `mcp_conversation_handler.py` y `env-vars.yaml`;
- el DCT (YA_EN_REPO).

**Diferencia con R-38 en `r40_1`**: antes de copiar guarda una copia de los ficheros que va a sobrescribir y, si las
pruebas fallan, restaura desde ella. Con `git checkout` se perderian los comentarios sin commit de `env-vars.yaml`.

**Pruebas que ejecuta**: R-40 + R-38 + R-37 + R-36 + R-32 + configuracion por uso + handler + reglas + capa 3 +
disponibilidad. En el laboratorio, 555 en verde con la prueba desactualizada de la capa 3 excluida de forma visible.

**Commits**:
- A: codigo + configuracion + prueba;
- B: DCT + backlog de color + `r40_stock_prueba/`, con rutas explicitas.

**Sondas** (`sondas_r40.json`, 18 sondas x 3 rondas + 1 calentamiento, ~6 min): producto nombrado (4), categoria (3,
una con una talla que no tiene nadie), producto no mostrado (1), boton via `widget_context.product_id` (2), boton por
la ruta F-05 (1, informativa para R-40b), memoria en 2 turnos (1), par de cache (1) y controles (5).
- Cada sonda usa su propio `user_id`. Hallazgo al preparar el paquete: sin `user_id`, todas las peticiones son
  "anonymous", y la cache de respuestas (R-46) podria mezclar sondas. El par de cache comparte usuario a proposito.
- Se guarda cada respuesta completa: texto, productos mostrados, `metadata.stock_answer` y la marca de cache.
- El laboratorio comprueba despues cada frase contra el stock real de Shopify, recalculandola con `stock_sentence`
  sobre los mismos productos.

**Validacion** (`r40_3_validar.ps1`):
- servicio: revision, digest, 60 variables;
- base de conocimiento es/en/fr;
- antes 0 frases; despues frase en todas las preguntas de stock y en 0 controles;
- resolucion por sonda;
- 0 preguntas de stock desde la cache;
- criterio (d): mediana de las rondas 2-3, stock despues menos antes <= 400 ms;
- ERROR de la revision nueva;
- lineas `product_stock_answer` (resolucion, errores de la consulta, ms).

**Vuelta atras**:
- opcion 1: trafico a `00353-9cm`;
- opcion 2, sin cambiar de imagen: `PRODUCT_STOCK_ANSWERS_ENABLED=false` con `--update-env-vars`.

### 7.62 R-40: despliegue y validacion en produccion (04/12, ejecutado por Yasmani 23:29-23:46; lab 05/12) [V]

**Despliegue** (salidas `salida_r40_*.txt` y `sondas_r40_{antes,despues}.jsonl` en `r40_despliegue_04122026`):
- `r40_1`: los 8 ficheros copiados y verificados por hash; 555 pruebas en verde; commit A `60df8b6` (codigo) y commit B
  `d6e952f` (DCT, backlog de color y `r40_stock_prueba/`). Sin push.
- `r40_2`: imagen `d6e952f`, digest `sha256:f21e78cf4c4a…`; revision **`retail-recommender-00354-snc`** con el 100 % del
  trafico (anterior `00353-9cm`).
- `r40_3`: digest desplegado = construido; 60 variables (11 secretas), `PRODUCT_STOCK_ANSWERS_ENABLED=true`,
  `PRODUCT_STOCK_CACHE_TTL_S=120`; KB es/en/fr HTTP 200; 0 lineas ERROR en la revision nueva.

**Sondas**: 60 peticiones antes y 60 despues, 0 errores. Antes, 0 frases de stock.

| Criterio | Resultado | Cumple |
|---|---|---|
| (a) 0 afirmaciones de stock falsas | 36/36 frases de produccion identicas, caracter a caracter, a las que calcula el codigo del laboratorio (`60df8b6`) con el stock real leido de Shopify el 05/12 ~00:10 (`stock_vivo_05122026.txt`, 58 productos). Ninguna dice algo falso del producto que nombra | Si |
| (b) >= 90 % con el dato pedido | 32/36 correctas (89 %): 13 con el dato (contexto 6, categoria 6, nombrado 1) y 19 sugerencias del boton correctas (el producto nombrado no estaba entre los mostrados: lo confirman los titulos). **4 hablan de otro producto** (ver abajo) | **No** |
| (c) controles | 18/18 sin frase (incluido el turno 1 de la memoria); el texto del LLM no habla de stock salvo 1 frase generica verdadera ("el Kika verde ... esta disponible", con S8/M7/L6) | Si |
| (d) latencia | mediana de las preguntas de stock, rondas 2-3: 2243 ms antes, 2186 ms despues (-57 ms, 26 medidas). Consulta de stock en los logs: mediana 198 ms (max 293), en paralelo con los precios | Si |
| Cache | 0 preguntas de stock servidas desde la cache de respuestas (antes, el par de cache: 3 de 3 desde la cache, R-46) | Si |

**El defecto: coincidencia solo por color** [V, recalculo en el laboratorio]:
- T1 "¿que tallas tiene el midi Emma negro?" (3 de 3 rondas). La busqueda no mostro el Emma negro (R-44). La frase habla
  de los productos negros mostrados: "Conjunto ... Alicia Lentejuelas Negro: esta agotado en todas las tallas. Colaless
  Anastasia Negro: ..." (r1), parches y lenceria negros (r2), pijama y sujetador negros (r3).
- M1 turno 2 "¿el Kika rosado lo tienen en M?" (ronda 1). Responde por "Vestido De Fiesta Largo Jose Un Hombro Hot Pink:
  la talla M esta agotada". En las rondas 2 y 3 dio el boton (correcto).
- Lo que se dice de esos productos es verdad (todos a 0), pero la clienta pregunto por otro. Riesgo para la tienda:
  puede leer "agotado" y creer que su producto lo esta.
- Causa en `resolve_products`: "Emma" y "Kika" no estan en ningun titulo mostrado, pero la regla de "nombre desconocido"
  (`_unknown_name_next_to_category`) solo lo detecta pegado a una CATEGORIA ("vestido Olivia", "zapato Palma").
  "midi" es un estilo y "rosado" un color, asi que la regla no salta. Despues, "el ... negro" / "el ... rosado" cuenta
  como referencia concreta con color, y el filtro por color deja 1-3 productos: resolucion "nombrado".
- Por que el laboratorio no lo vio: en las baterias A y A2, todos los casos de "producto no mostrado" (I01-I03, M04, A01)
  ponian el nombre junto a una categoria. Ningun caso tenia el nombre junto a un estilo, junto a un color o sin
  categoria.

**Correccion propuesta (R-40.1)**: si la pregunta tiene una palabra desconocida (ni en los titulos mostrados, ni
generica, color, estilo, categoria, adjetivo, material o talla) junto a una categoria, un estilo o un color, y no hay
ninguna palabra de modelo encontrada, la respuesta es el boton. Se anade un punado de adverbios a las palabras
genericas (tambien, todavia, aun, ahora, also, still, aussi, encore...) para que "¿el rojo tambien lo tienen en M?" siga
resolviendo. Medicion: pruebas unitarias con los casos de produccion (deben fallar antes y pasar despues), resolucion
de las 66 x 3 preguntas de A2 sin cambios fuera de los casos nuevos, y una bateria nueva de "nombre no mostrado" con
estilo, color y sin categoria. Solo cambia `stock_sentence.py`: el prompt del LLM no cambia.

**Otros hallazgos de las sondas**:
- X1 "¿tienen vestidos midi en talla XL?" va a la pagina de tallas de la KB (antes y despues), que responde "Si, tenemos
  vestidos midi en talla XL" sin mirar el stock: R-47. R-40 no actua ahi (solo en la rama de productos).
- N3 (frances) se responde entero en espanol, antes y despues: R-48. La frase de R-40 sigue al idioma detectado, asi
  que es coherente con el resto de la respuesta.
- F1 (ruta F-05, informativa para R-40b): "la talla L solo tiene 5 unidades ... Para otras tallas, te recomiendo revisar
  la pagina del producto". Stock real del Emma negro: XS 8, S 7, M 6, L 5. Confirma 7.56: F-05 da cifras exactas y oculta
  las tallas con 6 o mas. Es el objeto de R-40b.
- B1 r2: el texto del LLM recomienda "Chaqueta de Piel Sintetica Negra" y "Chaqueta Oversized Gris", que no estan entre
  los productos mostrados [V en las sondas; H: preexistente, misma familia que R-45]. Fuera del alcance de R-40.
- Logs: 31 lineas `product_stock_answer` frente a 36 frases [H: `--limit=8000` sobre 3 h de logs o retraso de
  ingestion; reparto boton 16 / contexto 6 / categoria 5 / nombrado 4, faltan de varias resoluciones]. 0 errores y 0
  avisos `[r40_stock]`. Los metadatos de las 60 respuestas ya prueban la aplicacion; no bloquea.

**Decision pendiente [Y]**: mantener R-40 activo mientras se prepara R-40.1, o apagarlo con
`PRODUCT_STOCK_ANSWERS_ENABLED=false` (opcion 2 de `r40_vuelta_atras.ps1`, sin cambiar de imagen). El push espera a
que R-40.1 cumpla el criterio (b) en produccion.

### 7.63 R-40.1 en el laboratorio y alcance de R-40b (05/12)

**Decision [Y 05/12]**: R-40 sigue activo mientras se corrige ("La tienda es de prueba y no tiene clientes reales asi
que no hay riesgos en dejar R-40").

**R-40.1** (solo `stock_sentence.py`; el prompt del LLM no cambia). La regla del nombre desconocido
(`_unknown_name_in_reference`, sustituye a `_unknown_name_next_to_category`) cuenta una palabra que no esta en ningun
titulo mostrado como nombre de modelo si aparece:
1. junto a una categoria, en cualquier pregunta (la regla de R-40);
2. junto a un estilo o un color, solo si la pregunta apunta a un producto ("el midi Emma negro", "el Kika rosado"). En
   una pregunta de categoria ("vestidos de fiesta en tonos verdes") es una descripcion;
3. hasta 2 palabras despues de un articulo definido (el, la, the, le, l'; sin demostrativos, porque "that looks" o
   "esta disponible" no son referencias): "¿tienen el Emma en S?".
Se anaden adverbios, cortesia y "tono/color" (es/en/fr) a las palabras genericas.

Una primera version (sin exigir `specific` en la regla 2 y con demostrativos en la 3) cambiaba 6 resoluciones de A2
que no debia ("boucles d'oreilles dorees", "that looks good", "tonos verdes"). Se ajusto antes de medir lo demas.

**Medicion** [V]:
- Resoluciones de las 234 preguntas conocidas (A2: 66 x 3 idiomas; produccion: 36), codigo `60df8b6` frente a R-40.1:
  **cambian exactamente 4, las 4 de 7.62** (T1 x3, M1 r1: de "nombrado" con producto equivocado a boton). Las 230
  restantes, identicas. Como `build_stock_sentence` no cambia, los resultados de A2/A2b (0 falsas, 336/336) siguen
  valiendo.
- Bateria nueva `bateria_r40_1.py` (18 casos x es/en/fr = 54): negativos con estructuras que A/A2 no tenian (nombre
  junto a un estilo, junto a un color, sin categoria, en la memoria), sus gemelos positivos (el mismo nombre si
  mostrado), adverbios ("el rojo tambien") y preguntas de categoria con palabras descriptivas. Codigo `60df8b6`: 36/54
  (falla los 18 negativos: 15 eligen otro producto por el color y 3 dan frase de categoria). R-40.1: **54/54**.
- Pruebas: 11 nuevas (`TestR401UnknownNameOutsideCategory`, casos reales de produccion). Con el codigo de `60df8b6`
  fallan 5 (las de los casos reales y el nombre solo) y pasan 6 (positivos y descripciones). Con R-40.1, el fichero
  da 243 en verde y la lista del paquete 566 (555 + 11).
- Hashes del laboratorio: `stock_sentence.py` y `test_r40_stock_answers.py` en `/home/claude/lab/r40_1/code`.

**Alcance de R-40b, lectura de codigo** (`kb_contextualizer.py`) [V]:
- La respuesta de F-05 la escribe el LLM de la KB con el documento de disponibilidad y uno de dos bloques:
  `_build_stock_alert_block` (si `stock_alert`: tallas con 1-5 unidades, con la cifra exacta y un ejemplo "te cuento
  que la talla L solo tiene 5 unidades") o `_build_availability_context_block` (sin alerta: "Tallas disponibles: ...",
  la nota de F-02 con la talla habitual de la clienta, o el aviso de agotado).
- El bloque de alerta se anade con CUALQUIER subtema si hay producto en contexto (envio, material, tallas), no solo en
  disponibilidad. Es la fuente de la sonda F1 de 7.62 (L con 5 unidades; XS 8, S 7 y M 6 no aparecen).
- Agotado total: plantilla fija sin LLM en es/en/fr/de/it (sin cifras). La frase de R-40 solo existe en es/en/fr.
- El detector de R-40 tambien se activa con "¿que talla me recomiendas?" (pregunta de tallas): R-40b debe limitarse al
  subtema `product_availability`, no al detector solo.

### 7.64 R-40b en el laboratorio (05/12)

**Decisiones [Y 05/12]** ("Si, puedes proceder", sobre la propuesta de 7.63):
- R-40.1 y R-40b van en el mismo despliegue. Cada uno tiene su interruptor, su commit y sus sondas, para conservar
  lo que protege la regla de un cambio por despliegue: saber que cambio causo un problema y deshacer solo ese.
- 1: la talla habitual de la clienta (F-02) la escribe el codigo ("Tu talla habitual, M, esta disponible"), no el
  LLM.
- 2: el bloque de alerta con cifras se quita tambien de las preguntas que no son de disponibilidad (envio, material,
  tallas con producto en contexto).
- 3: aleman e italiano, como hoy.
- 4: agotado en todas las tallas: la plantilla fija de siempre.

**Implementacion** (`/home/claude/lab/r40_1/code`, sobre el codigo de produccion; `kb_contextualizer.py` de partida
`90a2c065`, igual al del repo):
- `stock_question.py` (`4a1d369a`): interruptor propio `CONTEXT_STOCK_SENTENCE_ENABLED` (false por defecto en el
  codigo).
- `stock_sentence.py` (`9ff0a8a1`, incluye R-40.1): `customer_size_note()` y sus textos es/en/fr, con la misma
  politica (disponible, quedan pocas, agotada, no viene en tu talla; sin cifras).
- `kb_contextualizer.py` (`498eb60c`):
  - `generate_contextual_answer` conserva su firma y pasa a ser una envoltura. Calcula la frase
    (`_plan_context_stock_sentence`), llama al nucleo (`_generate_contextual_answer_core`, el cuerpo de antes con dos
    parametros nuevos) y antepone la frase. Si el LLM falla, devuelve solo la frase (antes: el documento generico).
  - La frase solo se construye si el subtema es `product_availability`, hay producto en contexto, el idioma es
    es/en/fr, hay inventario y alguna talla tiene stock. En los demas casos, como hoy.
  - Con frase: el bloque de F-05 (lista de tallas o alerta con cifras) se sustituye por una nota en ingles ("The size
    availability ... is already shown ... Do NOT talk about stock, sizes or availability").
  - Con el interruptor encendido, el bloque de alerta no entra en otros subtemas.
  - `_customer_size_for_product()` se extrae sin cambios de `_build_availability_context_block`.
  - Linea de log `context_stock_answer` (token fijo, para contarla en produccion).
- Pruebas: `test_r40b_context_stock.py` (`7fc1c480`, 28): interruptor apagado identico; frase + texto; prompt sin
  cifras y con la nota; talla pedida es/en/fr; talla habitual; LLM caido; agotado; sin datos; de/it; otros subtemas;
  `customer_size_note`; helper extraido.

**Medicion en el laboratorio** [V]:
- Lista del paquete: 594 en verde (555 + 11 de R-40.1 + 28 de R-40b). `tests/unit` completo: 1381 en verde y los
  mismos 40 fallos + 5 errores preexistentes que con el codigo de produccion (comparados por nombre).
- Regresion del prompt de la KB (`regresion/`; 6 subtemas x 6 estados del producto x con/sin perfil de tallas x 5
  idiomas x 3 preguntas = 1080 casos; system, user y respuesta):
  - interruptor apagado frente a produccion: **1080/1080 identicos**;
  - encendido: 726 identicos (agotado, sin datos, de/it, sin producto, sin alerta); 54 con frase (disponibilidad
    es/en/fr con stock: frase delante, nota en lugar del bloque, documento y pregunta iguales); 300 sin el bloque de
    alerta (otros subtemas con alerta: el resto del prompt identico). **Ninguna diferencia no prevista.**
- Error del arnes, corregido antes de medir: el generador de la Fase B importaba `fase_a/generar_prompts_r40`, que
  anade al `sys.path` el codigo de R-40 sin R-40b. Las 144 filas ON salieron sin frase. Se copio la funcion y se
  anadio una comprobacion de la ruta del modulo.

**Fase B (LLM real), paquete** en `...\r32_enrutado_26112026\r40b_fase_b_05122026\pkg` (hashes comprobados en el equipo):
- `prompts_r40b.jsonl` (`cd48e994`): 12 productos del catalogo de prueba (disponible, quedan pocas, agotada, talla que
  no existe, talla unica, calzado) x 4 preguntas ("¿Esta disponible en otras tallas?", "¿lo tienen en X?",
  "¿quedan?", "¿que tallas tiene?") x es/en/fr = 144 casos, en dos condiciones: OFF (produccion hoy) y ON (R-40b).
  Perfil F-02 de la clienta: M en vestidos.
- Modelo de produccion de la KB: `openai/gpt-4.1-mini` (`KB_REFORMULATION_LLM_MODEL`), 300 tokens, temperatura 0.3.
- `r40_fase_a2_llm.py`: el mismo script de A2 (`580bfd09`), con el mismo juez congelado.
- `r40b_fase_b.ps1` (`055792dd`): 576 respuestas + ~864 llamadas del juez, ~0,6 USD.
- Limitacion [H]: el documento de la KB es el espanol para los tres idiomas. En produccion, en/fr pueden recibir una
  traduccion.
- Puntuacion (`fase_b/puntuar_r40b.py`, deterministica, reglas de A/A2):
  - criterio ON: (a) 0 afirmaciones falsas en las 2 repeticiones; (b) >= 90 % con el dato preguntado; (c) el texto
    del LLM solo no dice nada falso ni contradice la frase; (d) 0 cifras y 0 presion;
  - OFF se puntua igual como comparacion.
  - Probado con 3 respuestas simuladas, con falsedades puestas a proposito: las detecta.

### 7.65 R-40b: Fase B, resultado (05/12, ejecutada por Yasmani 01:48-01:55) [V]

**Ejecucion**: 576 respuestas de `openai/gpt-4.1-mini` y 576 juicios, 0 errores, 0 JSON invalidos; coste 0,36 USD.
Hashes `r40b_respuestas.jsonl` `218a4b46…` y `r40b_juez.jsonl` `053dd8cd…` (comprobados en el laboratorio). Juez
congelado `0d6d93a8…`.

| Por repeticion (144 respuestas) | OFF (produccion hoy) | ON (R-40b) |
|---|---|---|
| Afirmaciones de stock falsas | 56 y 55 (en 40 y 41 respuestas, ~28 %) | **1 y 1** (el mismo caso) |
| Con el dato preguntado | 69,4 % y 70,8 % | 97,9 % y 97,9 % |
| Cifras de unidades | 111 y 110 respuestas | 0 |
| Presion de compra | 0 y 2 | 0 |

- OFF: las falsas son sobre todo "quedan pocas" en tallas con 4-5 unidades (99): F-05 usa un umbral de 5 y la
  politica [Y 02/12] uno de 3. Ademas: 6 "agotada" falsas y 5 "solo en ..." falsas (el bloque de alerta solo lista
  las tallas con pocas unidades: 7.56).
- ON, (b): las 3 respuestas sin el dato por repeticion son ABD-Q2 ("¿lo tienen en M?" sobre unos aros de talla
  unica): la frase dice "esta disponible (quedan pocas)", que es correcto. Es una limitacion de la regla de
  puntuacion (talla pedida M frente a talla unica), no de la respuesta.
- **ON, (a): no cumple.** COL-Q2-es, en las dos repeticiones. La frase dice "la talla M esta agotada. Tallas
  disponibles: L (quedan pocas)". Despues, el texto del LLM dice "El Maxi Vestido Colomba ... esta disponible en la
  talla M segun se muestra".
- **El texto del LLM no respeta la nota**: el juez ve hablar de stock al LLM en 144 de 144 respuestas.
  - Una busqueda de expresiones en el texto del LLM: 136 de 288 respuestas sugieren que el producto o la talla
    podria no estar disponible ("si la talla L no esta disponible, puedes activar la notificacion", "cuando vuelva a
    estar disponible", "tiempos de reposicion de 1 a 2 semanas"), casi siempre con stock.
  - 110 de 288 repiten "esta disponible" sin talla.
  - Frases sobre el propio sistema: "availability is shown to you already".
  - El juez marca 11 afirmaciones falsas solo en el texto del LLM (4 y 7). Una ("los aros no tienen tallas", x2) es
    un error del juez; las demas son la contradiccion de COL y frases que dan por agotado lo que la frase da por
    disponible.
- Causa [H, coherente con A y A2]: el documento de la KB de disponibilidad trata casi solo de que hacer si no hay
  stock (verificar, reposicion, notificaciones). El prompt del sistema obliga a responder "ONLY using the policy
  document". Una nota de una linea no compite con eso: el LLM vuelve al documento.

**Propuesta**: con frase, F-05 no llama al LLM y la respuesta es solo la frase del codigo (como la plantilla de
agotado total).
- Se elimina el riesgo de contradiccion y unos 1,3 s de latencia (p50 de gpt-4.1-mini en esta fase).
- El documento completo sigue en la respuesta (`kb_document`; el handler lo incluye cuando contextualiza).
- Se pierde el texto del LLM: la mencion de las notificaciones y de la reposicion.
- Alternativas: reforzar la nota (A y A2 muestran que no basta) o pasarle la frase al LLM (sigue pudiendo
  contradecirla).

### 7.66 R-40b: solo la frase, sin LLM (05/12)

**Decision [Y 05/12]**: "Vamos con la uno. Solo la frase, sin llamar al LLM".

**Cambio en el laboratorio**:
- `kb_contextualizer.py` (`7117139d`): si hay frase, `generate_contextual_answer` la devuelve sin llamar al nucleo.
  Metrica de ruta `ROUTE_TEMPLATE`, como la plantilla de agotado; linea de log `context_stock_answer`.
- El nucleo ya no recibe la frase. La nota al LLM (`_R40B_LLM_NOTE`) se elimina. Se mantiene la decision 2: con el
  interruptor encendido, el bloque de alerta no entra en los demas subtemas.
- La frase sale aunque no haya cliente de LLM disponible; antes, en ese caso se devolvia el documento generico.

**Pruebas**: `test_r40b_context_stock.py` (`97f8369a`, 28):
- sustituidas las de "frase + texto del LLM" y "nota en el prompt" por "solo la frase y ninguna llamada al LLM";
- nueva "sin clientes de LLM";
- nueva "metrica = plantilla".

Resultados: lista del paquete 594 en verde; `tests/unit` 1381 en verde con los mismos fallos preexistentes.

**Regresion del prompt (1080 casos)**:
- apagado: 1080/1080 identicos a produccion;
- encendido: 726 identicos, 54 con respuesta = solo la frase (sin llamada al LLM) y 300 sin el bloque de alerta;
  ninguna diferencia no prevista.

**Fase B sin repetir**: sin LLM no hay texto que juzgar. Las frases son las mismas que en la Fase B (`build_stock_sentence`
no cambia). Alli, las unicas afirmaciones falsas de la condicion ON venian del texto del LLM (COL-Q2-es). Las frases
dieron 0 falsas en 288 respuestas.

### 7.67 R-40.1 + R-40b: paquete de despliegue (05/12)

**Carpeta**: `...\r32_enrutado_26112026\r401b_despliegue_05122026\pkg`. Los 15 ficheros se comprobaron por hash en el
equipo.

**Punto de partida** [V 05/12]:
- produccion `retail-recommender-00354-snc` (R-40);
- repo `feature/visual_search` en `d6e952f`, sin push; solo el DCT con cambios.

**Manifiesto** (`MANIFIESTO_r401b.txt`, con una columna de etapa):
- A (R-40.1): `stock_sentence.py` (`db1f9483` -> `08e86d71`, la version de 7.63 reconstruida y comprobada: mismas 234
  resoluciones, 54/54, 566 pruebas) y `test_r40_stock_answers.py` (`f56e80df` -> `fafc0e2e`).
- B (R-40b): `stock_sentence.py` (-> `9ff0a8a1`), `stock_question.py` (-> `4a1d369a`), `kb_contextualizer.py`
  (`90a2c065` -> `7117139d`), `test_r40b_context_stock.py` (nuevo, `97f8369a`) y `env-vars.yaml` (`15027ab1` ->
  `5437ede5`: `CONTEXT_STOCK_SENTENCE_ENABLED: "true"`, 50 + 11 = 61 variables).
- C: el DCT.

**`r401b_1`**:
- etapa A: copia, pruebas (566) y commit A; etapa B: copia, pruebas (594) y commit B; despues, commit C.
- Si fallan las pruebas de A, restaura todo desde la copia de seguridad.
- Si fallan las de B, deja el repo como tras el commit A, que es correcto por si solo.
- Probado en el laboratorio con PowerShell 7 sobre un repo simulado (el codigo de produccion en un git local):
  - camino correcto: 566 + 594 en verde y 3 commits;
  - fallo provocado en la etapa B: queda el commit A, los 4 ficheros vuelven a los hashes de A, la prueba nueva se
    borra y el DCT se conserva;
  - fallo real en la etapa A (repo simulado incompleto): todo restaurado.
- Error encontrado en esa prueba, corregido antes de entregar: en PowerShell todo lo que escribe una funcion forma
  parte de su valor de retorno. Las funciones de copia y de pruebas devolvian sus mensajes junto con el resultado, y
  la comprobacion habria dado por fallida una copia correcta. Ahora dejan el resultado en una variable de script.

**Sondas** (`sondas_r401b.json`, 26 x 3 rondas + calentamiento, ~9 min):
- las 17 de R-40 (sin la F1 informativa);
- R-40.1: N4 "¿tienen el Emma en S?" y N5 "¿el maxi Colomba verde en L?";
- R-40b por F-05 con el boton: F1-F5 (Emma es/en/fr, Colomba, Kika rojo);
- G1 "¿de que material es?" (decision 2: sin cifras);
- A1 Antonieta negro agotado (decision 4: la plantilla igual antes y despues).
- Comprobado con PowerShell 7 contra un servicio simulado: 84 lineas por fase y el principio de la respuesta en las
  sondas de R-40b.

**`r401b_3_validar.ps1`** (probado con datos simulados):
- servicio: revision, digest, 61/11 variables;
- base de conocimiento es/en/fr;
- R-40: frases y resolucion por sonda, antes | despues; frases de T1, M1, N4 y N5 antes -> despues;
- R-40b: rutas; respuestas de una sola linea; cifras antes y despues; G1 sin cifras; A1 igual;
- controles, cache y latencia (R-40 <= +400 ms; F-05, prevista a la baja);
- ERROR;
- logs: `product_stock_answer` y `context_stock_answer` buscados como palabra en la consulta, sin el `--limit` que en
  R-40 dejo fuera 5 lineas; avisos de R-40b.

**Vuelta atras**:
- opcion 1: trafico a `00354-snc`; con el trafico fijado, el siguiente despliegue no recibe trafico solo;
- opcion 2: `CONTEXT_STOCK_SENTENCE_ENABLED=false` (solo R-40b);
- opcion 3: `PRODUCT_STOCK_ANSWERS_ENABLED=false` (R-40 entero; R-40.1 no tiene interruptor propio, es una correccion
  de R-40).

### 7.68 R-40.1 + R-40b: despliegue y validacion en produccion (05/12, ejecutado por Yasmani 02:59-03:17) [V]

**Despliegue**:
- `r401b_1`:
  - etapa A con 566 pruebas en verde -> commit `c56ea83` (R-40.1);
  - etapa B con 594 pruebas en verde -> commit `b96bc56` (R-40b);
  - commit `39c6349` (DCT).
- `r401b_2`: imagen `39c6349`, digest `sha256:c491edd4876b…`; revision **`retail-recommender-00355-775`** con el 100 % del
  trafico.
- `r401b_3`:
  - digest desplegado = construido;
  - 61 variables (11 secretas), `CONTEXT_STOCK_SENTENCE_ENABLED=true`;
  - base de conocimiento es/en/fr HTTP 200;
  - 0 lineas ERROR.
- El calentamiento de la linea base tardo 113,6 s (servicio dormido, R-39).

**Sondas**: 84 peticiones antes y 84 despues, 0 errores. Hashes `sondas_r401b_antes.jsonl` `48cee3d8…` y
`sondas_r401b_despues.jsonl` `3c78e73e…`.

**Verdad contra Shopify** (`verificacion_lab/`, stock leido con el MCP el 05/12 ~03:25, 47 productos):
- 57 frases recalculadas con el codigo desplegado: 42 de la rama de productos y 15 de F-05.
- **54 identicas** caracter a caracter.
- Las 3 distintas son F5 (abajo): produccion no puso frase.
- 0 frases sobre un producto equivocado ("nombrado" siempre con el nombre y el color preguntados).
- 0 sugerencias del boton con el producto preguntado entre los mostrados.

**R-40.1** (resolucion por sonda, antes | despues):
| Sonda | Antes | Despues |
|---|---|---|
| T1 | nombrado x2 ("Enterito ... Caro Lentejuelas Negro: agotado"), boton x1 | boton x3 |
| M1 turno 2 | nombrado x2, boton x1 | boton x3 |
| N4 | categoria x3 ("Ninguno de los productos que te muestro tiene la talla S") | boton x3 |
| Resto (N1-N3, N5, C1, C2, B1, K1, K2, P1) | | sin cambios |

- T1, antes: rondas 1 y 3 sobre otro producto ("Enterito ... Caro Lentejuelas Negro", "Modelador ... Short Negro").
- M1, antes:
  - ronda 1: correcta. La busqueda mostro un "Vestido Corto de Fiesta Kika Rosado Intenso", y con esos mismos
    productos R-40.1 da la misma respuesta [V, recalculo].
  - ronda 3: sobre otros productos rosados ("Antonella Palo Rosa", "Lola Multi Pink"); con esos productos R-40.1 da el
    boton [V].
- M1, despues: la busqueda no mostro ningun Kika rosado, asi que el boton es lo correcto.
- Controles 18/18 sin frase.
- Preguntas de stock servidas desde la cache de respuestas: 0.
- Latencia de las preguntas de stock (mediana, rondas 2-3): 2334 -> 2290 ms (-44 ms).

**R-40b** (ruta F-05, 15 respuestas despues):
- 12 son SOLO la frase: F1-F4 en las 3 rondas, en es/en/fr y con el Colomba ("tallas disponibles: L (quedan pocas);
  agotadas: S, M y XL"). Las 12 son identicas al recalculo.
- Latencia: mediana 2361 -> 1018 ms (**-1343 ms**). En la ronda 1 hubo hasta 2164 ms (sin cache).
- Cifras de unidades: antes en 15 de 15 respuestas, despues en 0.
- G1 (material, decision 2): antes 2 de 3 con cifras, despues 0.
- A1 (agotado total, decision 4): la misma plantilla antes y despues.
- **F5 (Kika rojo, "¿en que tallas esta disponible?", las 3 rondas): sin frase.**
  - El LLM respondio "esta disponible segun el stock actual ... no contamos con la informacion especifica de tallas
    ... contacta con soporte". Es la respuesta del bloque "sin datos de inventario" de F-05, que R-40b deja como
    antes.
  - Antes del despliegue la misma sonda decia "la talla M solo tiene 4 unidades": el contexto si traia el
    inventario.
  - En el laboratorio, el codigo desplegado con el inventario real (S 0, M 4, L 0) da "Mini Vestido Kika Rojo:
    tallas disponibles: M; agotadas: S y L."
  - Hipotesis [H]: el contexto del producto (`ProductContextService`, cache Redis 5 min por handle) se guardo con
    `variant_inventory={}` porque fallo la consulta GraphQL de inventario. `get_product_context_by_handle` atrapa el
    error, devuelve el contexto sin inventario y se cachea igual. Las 3 rondas caben en esos 5 minutos.
  - K1, con el mismo producto por la rama de productos, si tuvo stock: usa su propia consulta (cache de stock de
    R-40, 120 s).
  - Comprobacion pedida: `r401b_4_logs.ps1` guarda los logs de la revision para buscar el error de GraphQL.
- Logs: `context_stock_answer` 12 (= F1-F4 x3); `product_stock_answer` 44; `r40_stock` 0.
  - "R-40b: stock alert block not added" dio 0 aunque G1 perdio las cifras. La busqueda leia `jsonPayload.message`
    y `textPayload` [H: la linea esta en otro campo]; los logs completos lo aclararan.

**Pendiente**: confirmar la causa de F5 con los logs. Si se confirma, es un defecto previo de F-05 (un fallo
puntual de Shopify deja 5 minutos sin inventario), no de R-40b.
- Mejora posible (R-40c): si el contexto no trae inventario, usar la consulta de stock de R-40
  (`fetch_products_stock`), que ya existe y tiene su cache.
- Sin push hasta cerrar F5.

### 7.69 R-40.1 + R-40b: F5 explicado y cierre (05/12) [V]

**Logs de la revision** (`r401b_4_logs.ps1`; `logs_00355_775.tsv`, 11 974 lineas, sha256 `351ff0a7…`):
- 03:11:21-03:13:41 (hora local): el arranque lanza en segundo plano el enriquecimiento de colecciones (`PASO 4.6 BG`,
  3045 productos, 61 lotes, 140 s). Produce 89 avisos "throttled" de Shopify.
- 03:12:31, sonda K1 ronda 1, primera peticion con el Kika rojo:
  - `[get_product_context_by_handle] GraphQL errors product_id=9978665795893: ['Throttled']`;
  - acto seguido, `OK: ... stock_alert=None inventory_variants=[]`;
  - el contexto se guarda en la cache de 5 min.
- 03:12:55, 03:13:55 y ~03:14:55, F5 rondas 1-3: `F-05 availability_context_block built (... no_data=True)`. Las tres
  leen ese contexto cacheado (dentro de los 5 minutos). Por eso no hay frase y el LLM dice "contacta con soporte".
- K1 si tuvo la frase: la rama de productos usa su propia consulta de stock (R-40), que no fallo.
- Conclusion: F5 no es un defecto de R-40b. R-40b hace lo previsto cuando no hay inventario (como antes). La causa es
  previa: R-49.
- Otros: 2 consultas de precios tambien recibieron "Throttled" (03:12:46 y 03:12:49).

**Lineas de log que la validacion no conto**: en el fichero completo hay 3 "R-40b: stock alert block not added
(sub_intent=product_material)" (G1 x3, decision 2 [V]) y 42 `product_stock_answer` (= las 42 frases de la rama de
productos). La lectura de `r401b_3` con limite no las encontro [H: el limite y el orden de lectura].

**Resultado**:
- R-40.1 cumple: 0 frases sobre otro producto; T1, M1 y N4 pasan a la sugerencia del boton cuando el producto no se
  mostro.
- R-40b cumple en todas las respuestas con inventario: 12 de 12 son solo la frase, identicas al recalculo con el stock
  real; 0 cifras; -1343 ms.
- Controles, cache y latencia: correctos.
- **Cerrado**; Yasmani puede hacer push de `c56ea83`, `b96bc56` y `39c6349`.

**Siguiente** (orden [Y]): R-41 (respuestas combinadas). R-49 y la posible R-40c, en el backlog.

### 7.70 R-41 (respuestas combinadas: productos + una frase de la politica): investigacion (05/12, laboratorio)

**Que preguntas son** [V, conjunto independiente congelado de R-38 y 8 conjuntos antiguos; sin llamadas nuevas]:

| Tema | Mensajes (x es/en/fr) | Ejemplo | Ruta hoy con T5p (2 repeticiones) |
|---|---|---|---|
| Coste de envio | IND-P-23, IND-G-23 | "quiero unas zapatillas con envio gratis" | productos 1 / pagina de envios 5 |
| Devoluciones | IND-P-24, IND-G-24 | "busco un vestido q pueda devolver si no me queda bien" | productos 4 / pagina de devoluciones 2 |
| Plazo de entrega | IND-P-16, IND-G-19 | "necesito una chaqueta q me llegue antes del sabado" | productos 6 |

- Conjunto independiente: 18 de 240 consultas (7,5 %). El generador tenia una categoria "compras con palabras de
  politica", asi que la cifra puede estar inflada respecto al trafico real.
- Conjuntos antiguos: 7 de 507 ("un bikini que me llegue antes del sabado" x3, "tenis blancos con envio rapido" x3,
  "una mochila negra que me llegue rapido").
- Lo que el cliente ve hoy:
  - por la ruta de productos (11 de 18): productos sin nada sobre la condicion. El redactor no recibe la pregunta
    (R-45), asi que no la puede tratar;
  - por la pagina de la politica (7 de 18): la politica sin productos.
- Fuera de R-41: las compras con una condicion del PRODUCTO ("camisas que no se arrugan", "un abrigo que no pique",
  "una chaqueta lavable en lavadora", "pantalones antimanchas", "resistente al cloro", "por menos de 50 euros"). Son
  atributos o precio: corresponden a la busqueda (backlog de busqueda por atributos), no a una frase de politica. De
  las 18 consultas que T5p sigue fallando (7.45), 7 son de este tipo.

**Contrapruebas que el detector NO debe activar** (de los conjuntos antiguos): preguntas sobre una compra hecha con
una palabra de producto ("¿Puedo devolver un vestido que no me gusto aunque no tenga ningun defecto?", "la robe est
trop petite je peux la renvoyer ?") y preguntas de politica sin producto ("¿puedo tener envio gratis?", "¿cuanto
tarda el envio a Mexico?").

**Lo que dicen las paginas** (copia de las paginas del 26/11):
- Envios:
  - estandar 5-7 dias habiles, express 2-3, prioritario 1-2;
  - **"Envio GRATIS en compras mayores a $50 USD"**;
  - zonas: EE. UU., Espana, Mexico, America Latina a consultar.
- Devoluciones: dentro de 30 dias, con etiqueta prepagada, reembolso en 5-7 dias habiles.
- Riesgos de veracidad que salen de ahi:
  - los precios de la tienda estan en CLP y el umbral en USD. La respuesta no debe convertir monedas ni decir si un
    producto concreto supera el minimo;
  - "antes del sabado" pide calcular fechas. La pagina da plazos en dias habiles y no hay garantia de fecha.
  - La incoherencia de monedas es un dato de la tienda de prueba; se senala, no se corrige aqui.

**Donde encaja en el codigo** [V, lectura]:
- El handler decide entre la rama informativa (pagina de la base de conocimiento, `generate_contextual_answer`) y la
  de productos; la primera devuelve sin buscar productos.
- La reformulacion de la base de conocimiento ya responde preguntas de politica en produccion: "ONLY using the policy
  document", 2-3 frases, con fidelidad medida en R-32/R-34/R-37.
- La frase de R-40 muestra el patron para anadir un bloque escrito fuera del redactor de productos.

**Opciones** (pendiente de decision [Y]):
- Deteccion:
  - (a) palabras por tema en es/en/fr, junto con una palabra de producto y, para la direccion 2, senales de compra;
    escrito en codigo, sin coste, medible con baterias;
  - (b) segunda etiqueta del LLM de enrutado. Con T5p el LLM no se consulta en lo que va a productos, asi que habria
    que llamarlo en mas mensajes (+0,9 s y coste) y tocar el prompt v3 validado en R-38.
- Contenido de la parte de politica:
  - (1) la reformulacion de la base de conocimiento que ya existe, con la pagina de la politica y la pregunta;
  - (2) una frase fija escrita por el codigo que remite a la politica, sin datos;
  - (3) una frase del codigo con datos extraidos de la pagina (fragil si la tienda cambia el texto).
- Direccion:
  - (D1) la ruta es productos y hay una condicion: se anade la politica (11 de 18);
  - (D2) la ruta es la pagina de la politica y hay una compra: se anaden productos (7 de 18; exige separar compras de
    preguntas sobre una compra hecha).

### 7.71 R-41: decisiones, detector y criterios propuestos (05/12, laboratorio)

**Decisiones [Y 05/12]** ("Vamos con la direccion que propones. Opcion 1 y si falla, pasamos a la 2, como con
R-40b"):
- alcance: condiciones de politica (coste de envio, plazo de entrega, devoluciones); los atributos del producto,
  fuera;
- direccion D1 (la pregunta ya va a productos);
- deteccion con frases en el codigo;
- contenido: la reformulacion de la base de conocimiento existente; si su fidelidad no basta, frase fija del codigo.

**Detector** (`src/api/core/policy_condition.py` en `/home/claude/lab/r41/code`, sha256 `062ab7d9…`):
- `detect_policy_conditions(query)` devuelve los temas (`shipping_cost`, `delivery_time`, `returns`) y las paginas
  (`policy_shipping`, `policy_return`).
- Funciona con FRASES en es/en/fr sobre el texto normalizado ("envio gratis", "free shipping", "livraison gratuite",
  "que me llegue", "arrives before", "livre avant", "pueda devolver", "I can return", "je peux retourner"...), no
  con palabras sueltas. Asi "¿hacen envios?", "devolver el favor" y "cuando llegue el invierno" no lo activan.
- "(todavia) no me llega" queda excluido: es la queja de un pedido, no una condicion de compra.
- Interruptor propio previsto: `COMBINED_POLICY_ANSWERS_ENABLED`.

**Medicion, solo orientativa** (datos ya vistos o escritos por el autor, no sirven para decidir) [V]:
- Bateria de desarrollo `bateria_r41_dev.py` (`60489b30…`; 21 casos x 3 idiomas, escrita por Claude): 63/63.
- Conjunto independiente de R-38: 18/18 casos de R-41 detectados.
  - La primera version se activaba tambien con IND-G-33 ("pedi un abrigo ... todavia no me llega nada", ruta pedidos).
  - Corregida con la exclusion de "no me llega": 0 activaciones fuera de los casos.
- 8 conjuntos antiguos (507 consultas): 25 activaciones.
  - En la ruta de productos: los casos esperados (bikini, zapatillas con envio rapido, mochila que llegue rapido)
    mas "la robe est trop petite je peux la renvoyer ?", una pregunta de devolucion mal enrutada a la que anadir la
    politica la mejora.
  - Las demas son preguntas de politica que van a su pagina: ahi D1 no actua.

**Para decidir** (`criterios_r41.md`, `ff589309…`, en `...\r41_fase_a_05122026\pkg`):
- un conjunto independiente nuevo, generado por Perplexity y Gemini con `prompt_generador_r41.md` (`75b49ecc…`):
  36 mensajes x 3 idiomas cada uno; 18 compras con condicion, 10 compras sin condicion con palabras parecidas y
  8 preguntas;
- criterios propuestos para el detector (>= 90 % detectadas; como mucho 1 activacion por generador en compras sin
  condicion) y para la parte de politica (0 afirmaciones falsas; 0 "este producto cumple", 0 conversiones de
  moneda, 0 promesas de fecha; >= 90 % con el dato del tema; variantes V0 sin nota y V1 con nota).
- `r41_0_paginas.ps1` (`80b8b796…`) guarda las paginas de envios y devoluciones en es/en/fr tal como las sirve
  produccion. El laboratorio no puede leer el servicio: el proxy de salida lo bloquea.

### 7.72 R-41: criterios confirmados, conjunto independiente y paginas reales (05/12)

**Criterios**: Yasmani confirma `criterios_r41.md` (`ff589309…`) sin cambios [Y 05/12: "Si, confirmo los criterios"].

**Paginas de produccion** (`r41_0_paginas.ps1`, 05/12; en `r41_fase_a_05122026\paginas_kb`):
- tamanos: envios es/en/fr 1107/1066/1193 bytes; devoluciones 487/430/500 bytes;
- sha256: envios `3fc21ab9` / `4467ddbd` / `f885fecd`; devoluciones `5cc518db` / `6d65c4e2` / `4136e3a9`;
- las versiones en/fr son traducciones fieles de la espanola (mismos plazos, importes y zonas).

**Conjunto independiente** (Perplexity y Gemini con `prompt_generador_r41.md`):
- originales: Perplexity `0ef99d99…`, Gemini `1bf6575c…`;
- `validar_r41.py` (`b38d6788…`), reglas de R-38:
  - los dos modelos usaron el prefijo `R41-A`; cambio mecanico a `R41-P-*` y `R41-G-*`;
  - `R41-G-01` descartado por duplicar en espanol a `R41-P-01`;
- resultado: `r41_independiente_v0_sin_revisar.json` (`2f09081c…`), 71 mensajes x 3 idiomas = 213 consultas:
  - 35 compras con condicion (devoluciones 16, plazo 13, coste de envio 11);
  - 20 compras sin condicion;
  - 16 preguntas.
- El detector NO se ha ejecutado sobre este conjunto.

**Revision de etiquetas** (`r41_revision_etiquetas.md`, `93f1f232…`), pendiente de Yasmani:
- A: G-28 "tacones negros para el viernes", ambigua; propuesta: aceptar las dos lecturas;
- B: P-27 "bikini para mi viaje a Cancun del 20 de diciembre"; propuesta: marcarla ambigua como A;
- C: G-24 "¿hacen envios de pantalones a Colombia?", destino de envio, no es un tema de R-41; propuesta: dejar `[]`;
- reglas de puntuacion de la Fase A fijadas antes de ver respuestas. Cuentan como falsas porque las paginas no lo
  dicen:
  - "devoluciones gratis" (la pagina habla de etiqueta prepagada);
  - cambios;
  - devolver en tienda;
  - "si enviamos a Colombia/Chile" (la pagina dice "America Latina, consultar disponibilidad");
  - entrega en 24 h, al dia siguiente u hoy (el minimo de la pagina es 1-2 dias habiles).
- Informativo: P-07, P-01 y P-13 se parecen a ejemplos ya vistos (R-38 y la bateria de desarrollo).

### 7.73 R-41: etiquetas congeladas y el detector en el conjunto independiente (05/12) [V]

**Decisiones [Y 05/12]** ("Estoy de acuerdo con tus propuestas"):
1. Una fecha concreta en una compra es un plazo de entrega (las estaciones no). P-19, G-19, P-27 y G-28 pasan a
   `delivery_time`.
2. El destino del envio es un cuarto tema (`shipping_destination`, pagina de envios). G-24 pasa a ese tema.
3. La parte de politica cierra con una linea escrita por el codigo que nombra la pagina. Sin enlace con clic:
   `MessageList.tsx` solo interpreta titulos, negrita, cursiva y listas [V]. El enlace queda como mejora del chat.
4. Reglas de puntuacion: nada que la pagina no diga; "la politica no lo indica" es correcto.

**Conjunto congelado** (`congelar_r41.py`, `cdf6b1b5…`): `r41_independiente.json`, sha256 `9f5fbdf9…`.
- 71 mensajes: 40 compras con condicion, 15 sin condicion y 16 preguntas; 0 ambiguos.
- Comprobado que ningun texto cambia.

**Detector ampliado ANTES de medir**, solo con la bateria de desarrollo:
- regla de fechas: dia de la semana en singular, manana/hoy, dia + mes, fiestas precedidas de para/antes/en/for/pour,
  "este fin de semana"; exclusiones: estaciones, "los sabados", "un sueter de Navidad", "esta manana";
- tema destino: verbo o sustantivo de envio + preposicion + lugar; exclusiones: "a domicilio", "a tiempo",
  infinitivos ("el envio para devolver algo");
- versiones: `policy_condition.py` `78bb9582…`; bateria de desarrollo `1a1cb373…` (32 casos x 3 = 96/96).
- En los conjuntos ya vistos, tres ajustes corrigieron activaciones de mas ("esta manana", "envio para devolver",
  "a christmas sweater").

**Medicion, una sola vez** (`medir_detector_independiente.py`, salida `out_detector_independiente.txt` `644238d2…`):

| | a) Compras con condicion (>= 90 %) | b) Activaciones en compras sin condicion (<= 1 por generador) | c) Preguntas con activacion (informativo) |
|---|---|---|---|
| Perplexity | 42/60 (70,0 %) | 0/24 | 6/24 |
| Gemini | 39/60 (65,0 %) | 0/21 | 5/24 |
| Total | 81/120 (67,5 %) | 0/45 | 11/48 |
| **Criterio** | **NO CUMPLE** | **CUMPLE** | |

- Reetiquetados por las decisiones del 05/12: 15/15. Parecidos a ejemplos ya vistos: 9/9. La parte del conjunto que
  se parece a lo que yo habia visto sale perfecta; la que no, falla. Es la sobreadaptacion que el conjunto
  independiente debia descubrir.
- Las 39 no detectadas son formas de decir la condicion que la lista de frases no contiene:
  - coste de envio: "q no cobren el envio", "envio barato", "sin pagar envio", "envio economico", "at no extra
    cost", "sans frais supplementaires", "doesn't cost an arm and a leg";
  - plazo: "entrega en 24h", "livraison 24h", "immediate delivery", "within 2 days", "envoi express";
  - devoluciones: "se puede mandar de vuelta", "send it back", "cambiar o devolver", "exchange", "reembolso",
    "refund", "returns at no cost", "garantia de devolucion", "eligible for return", "tienen q poder devolverse",
    "retournables".
- Las preguntas tambien muestran el limite: "can I return the dress I bought" no activa ("can I return" no esta,
  solo "I can return").

**Conclusion**: una lista de frases no cubre la variedad real de formulaciones (39 sin detectar, con pocas
repeticiones entre si). No se amplia la lista con estos casos: el conjunto ya esta visto y ajustarla a el seria
medir con el examen corregido. Decision pendiente [Y] sobre el enfoque.

### 7.74 R-41: opcion 1 (filtro amplio + clasificador LLM) y paquete de la Fase A (05/12, laboratorio)

**Decision [Y 05/12]**: "Vamos con la opcion 1, filtro amplio + LLM", y trabajar en paralelo en la Fase A (la parte
de politica no depende de como se detecte).

**Diseno del detector** (tres pasos, el mismo reparto que el enrutado de R-32 M4):
1. Filtro en el codigo (`policy_condition.policy_filter_hit`): palabras SUELTAS del tema en es/en/fr (envio, mandar,
   flete, entrega, llegar, ship, deliver, livraison, envoi; rapido, 24h, "N dias", express, urgent; gratis, free,
   sans frais, cobrar; devol-, reembols-, cambio, return, refund, exchange, retour, rembours-, reprendre). Contiene
   ademas TODAS las frases del detector: si el filtro no se activa, las frases tampoco lo harian.
2. Si el filtro se activa: gpt-4.1-mini, temperatura 0, max_tokens 40, prompt `prompt_clasificador_r41.py` v1
   (sha256 `8e7661a4…`), que devuelve `{"topics": [...]}` con las cuatro etiquetas. Recoge las reglas del 05/12
   (fecha concreta = plazo; destino) y las clases de trampa (velocidad del producto, "free" en otro sentido, "devolver
   el favor", estaciones y habitos, Navidad como estilo, atributos del producto).
3. Si el LLM falla o devuelve algo no valido: las frases (reserva). Nunca peor que la version solo-frases.

**Filtro en material de desarrollo** (`medir_filtro.py`, salida `out_filtro_dev.txt` `2f217f7c…`; `policy_condition.py`
`0e7ffcf0…`):

| Conjunto | Compras con condicion que pasan | Sin condicion que pasan (iran al LLM) | Preguntas que pasan |
|---|---|---|---|
| Bateria de desarrollo | 63/63 | 15/33 | — |
| Ronda 1 (ya vista; desde hoy, desarrollo) | 120/120 | 32/45 | 42/48 (las 6 que no pasan no tienen tema) |

- Ajustes hechos mirando la ronda 1 (permitido: ya es desarrollo): "reprenez", "take back", "how long",
  "cuanto tarda", "combien de temps".
- Llamadas al LLM estimadas en el trafico de prueba grabado, ruta de productos: 13/102 (conjuntos antiguos) y 17/150
  (conjunto independiente de R-38, T5p), es decir ~11-13 %. Entre ellas, trampas como "wrinkle-free shirts" ("free")
  o "how do i get it out" ("get it"): las decide el LLM.

**Criterios de la opcion 1, anadidos ANTES de medir** (`criterios_r41.md`, seccion "Anadido el 05/12", sha256
`0e6f076d…`; pendientes de confirmacion [Y]):
- Desarrollo: bateria, ronda 1 y trafico grabado (se puede ajustar ahi). Antes de la ronda 2 se congelan el filtro y
  el prompt (sha256 en el DCT).
- Ronda 2: conjunto NUEVO de Perplexity y Gemini (`prompt_generador_r41_ronda2.md`, `837774e1…`: 38 mensajes, cuatro
  etiquetas, ejemplos distintos de los del prompt del clasificador, "varia como se expresa la condicion"). Reglas
  mecanicas de la ronda 1 + descartar lo que repita la ronda 1 o la bateria (`validar_r41_ronda2.py`). Yasmani revisa
  las etiquetas antes de congelar.
- En CADA una de 2 repeticiones: a) >= 90 % de compras con condicion con todas sus paginas (por generador y total);
  b) <= 1 activacion de mas por generador; c) preguntas, informativo; d) fallos del LLM <= 2 %.

**Paquete 1** (`r41_fase_a_05122026\pkg1`, manifiesto `MANIFIESTO_r41_pkg1.txt`; 19 ficheros con el sha256
comprobado en el equipo; scripts de puntuacion y generacion en `..\laboratorio`):
- `r41_1_clasificador_dev.ps1`: el clasificador sobre las 302 consultas de desarrollo que pasan el filtro
  (`entradas_clasificador_dev.jsonl` `bd2aa388…`) x 2 repeticiones = 604 llamadas.
- `r41_2_fase_a.ps1`: Fase A. 396 prompts REALES (`prompts_r41a.jsonl` `7d319ae7…`), generados con el codigo del
  laboratorio y las paginas de produccion: 40 compras con condicion de la ronda 1 + casos POS de la bateria +
  "¿hacen envios a Colombia?" sin y con producto; es/en/fr; una llamada por pagina; V0 (tal cual) y V1 (con la
  nota, que ahora nombra tambien el destino). Redactor gpt-4.1-mini (300 tokens, 0.3) x 2 repeticiones + juez nuevo
  anthropic/claude-haiku-5.5 (prompt congelado en `r41_fase_a_llm.py`, sha256 `c2a04194…`: extrae las afirmaciones,
  marca si la pagina las respalda con las reglas del 05/12, y senala producto que cumple / moneda / promesa de fecha /
  "la politica no lo indica").
- Puntuacion en el laboratorio (`puntuar_r41a.py`): marcas del juez + numeros que no estan en la pagina ni en la
  pregunta + monedas + palabras de fecha; cada marca se revisa a mano; dato del tema para (c) (envio gratis -> 50;
  plazo -> 5-7 / 2-3 / 1-2; destino -> una zona de la pagina; devoluciones -> 30).
- Ambos `.ps1` probados con pwsh 7 en un entorno simulado (gcloud falso, OpenRouter simulado con errores 503
  aleatorios): ejecucion completa, parada si la salida ya existe, parada si un fichero del paquete cambia, parada si
  no se puede leer la clave; la variable de la clave no queda en el entorno.
- Las entradas y los prompts se regeneran identicos (mismo sha256).

**Siguiente**: Yasmani ejecuta los dos scripts; puntuo en el laboratorio. Con el resultado del clasificador se ajusta
y se congela el prompt; despues, la ronda 2.

### 7.75 R-41: clasificador en desarrollo, Fase A y ronda 2 recibida (05/12) [V]

**Ejecucion de Yasmani** (paquete 1, 05/12 16:53-17:04): clasificador 604 llamadas, 0 errores, 0 JSON no validos,
p50 856 ms, p95 1155 ms, 0,14 USD (salida `19a56902…`). Fase A: redactor 792 llamadas (p50 1404 ms, 0,16 USD), juez
792 (2 JSON no validos, 0,33 USD) (respuestas `992781a9…`, juez `37a9da86…`). Hashes comprobados en el laboratorio.

**Clasificador en desarrollo** (`puntuar_clasificador.py`; salida `resultados/puntuacion_clasificador_dev.txt`):

| | a) Compras con condicion | b) Activaciones de mas | c) Preguntas con su pagina |
|---|---|---|---|
| Ronda 1, Perplexity | 60/60 | 0/24 | 21/21 |
| Ronda 1, Gemini | 60/60 | 0/21 | 19/21 |
| Bateria | 55/57 | 3/33 | 6/6 |

- Las dos repeticiones dan exactamente lo mismo (temperatura 0).
- Comparacion con el detector de frases en la misma ronda 1: 81/120 -> 120/120, con 0 activaciones de mas en los dos.
- Fallos en la bateria: "un bolso para regalar en Navidad" (es, fr) -> sin tema; "pedi un abrigo... todavia no me
  llega" -> plazo. Lo segundo es una incoherencia de MI bateria: las reglas del 05/12 (y el prompt) etiquetan las
  quejas por un pedido que no llega como plazo.
- Trafico grabado de la ruta de productos: las 30 consultas que pasan el filtro se leen bien (condiciones reales
  detectadas; "wrinkle-free", "how do i get it out", "will you get it again" -> sin tema).
- **Congelados** sin ningun cambio: filtro `policy_condition.py` `0e7ffcf0…`, prompt `8e7661a4…`. El fallo de
  "Navidad" NO se corrige: Yasmani envio los textos de la ronda 2 en el mismo mensaje y ya los habia visto; cualquier
  ajuste ahora estaria contaminado.

**Fase A: NO CUMPLE en V0 ni en V1** (`resultados/revision_manual_fase_a.md`):
- Patrones de error inequivoco por variante y repeticion (devolucion gratis + promesa de fecha): V0 r1 15+27,
  V0 r2 12+25, V1 r1 17+26, V1 r2 12+25.
- Leidas a mano todas las de V1 r1: 17/17 "devolucion gratis" falsas ("usa la etiqueta prepagada, lo que implica que
  la devolucion es gratis") y 26/26 sugerencias de fecha ("Para que tus sandalias lleguen antes del viernes, elige el
  prioritario"; "your swimsuit should arrive before Thursday").
- La nota de V1 no cambia las promesas de fecha (26 frente a 27): el documento y la pregunta pesan mas que la nota,
  como en R-40.
- (c) dato del tema: 94-98 %. Los datos estan; lo que falla es lo que se anade a los datos.
- Conclusion: se pasa a la **opcion 2** (frase escrita por el codigo), como se decidio [Y 05/12].

**Opcion 2, propuesta** (`opcion2/propuesta_frases_politica_r41.md`, `54fa870c…`; pendiente de revision [Y]):
- Una frase por tema en es/en/fr, copiada de la pagina sin deducir nada.
- Frases "la politica no indica" que el codigo anade por palabras: fecha en la pregunta, devolucion gratis, cambios,
  devolucion en tienda.
- Un cierre que nombra la pagina con su titulo REAL en la tienda: «¿Cómo funcionan los envíos?» y «¿Cómo devolver un
  producto?» (Shopify, lectura del 05/12 [V]). Los titulos del documento de la KB no son los que ve la clienta.
- Origen de los datos: A (recomendada) textos fijos + guardia por sha256 de la pagina (si la tienda cambia la
  pagina, no se escriben datos, solo el cierre, y queda un aviso en el log); B leer la pagina en cada respuesta.

**Ronda 2 recibida** (Perplexity `fa570e79…`, Gemini `23d5e5f6…`; generada por Yasmani tras ejecutar el paquete 1):
- Validacion mecanica (`validar_r41_ronda2.py`): R41B-P-31 descartado (repite la ronda 1). Quedan 75 mensajes
  (`r41_ronda2_v0_sin_revisar.json` `3a30dedd…`): 40 compras con condicion, 20 sin condicion, 15 preguntas.
- Revision de etiquetas propuesta (`r41_ronda2_revision_etiquetas.md` `11125e8e…`; pendiente [Y]): G-30 "botas de
  nieve para ir a Suiza" sin tema y no ambigua; P-36 (pregunta) anade el destino.
- Paquete 2 (`pkg2`, `r41_3_clasificador_ronda2.ps1`): 161 consultas que pasan el filtro x 2 repeticiones. El script
  y el prompt son identicos byte a byte a los de desarrollo. Las entradas no dependen de las etiquetas. Probado con
  pwsh 7 en simulado.
- Nota de transparencia: al probar el puntuador con una salida simulada (temas = frases) se imprimieron recuentos del
  detector de FRASES sobre la ronda 2 con etiquetas sin revisar. No es el clasificador y no cambia nada congelado.

### 7.76 R-41: decisiones del 05/12 (20:24), ronda 2 congelada y diseno ficha + plantillas (laboratorio)

**Decisiones [Y 05/12]**:
1. G-30 "botas de nieve para ir a Suiza" sin tema; P-36 con destino. Las consultas producto + pais de uso no interesan
   al sistema; producto + clima u ocasion si, pero como atributo del producto: se registra **R-50**.
2. Criterios 1 bis de `criterios_r41.md` **confirmados**.
3. **Opcion 2 = ficha + plantillas** ("LLM para leer, codigo para escribir"), en lugar de frases fijas en el codigo:
   las frases fijas por tienda no escalan a varias tiendas (despliegue por cada cambio de politica).

**Ronda 2 congelada** (`congelar_r41_ronda2.py` `63d87c2d…`): `r41_ronda2.json` sha256 `adc5a2b0…`. 75 mensajes (40
compras con condicion, 20 sin condicion, 15 preguntas), 0 ambiguos; ningun texto cambia. Paquete 2 listo para
Yasmani.

**Comprobaciones [V]**:
- Shopify no emite webhooks de paginas; los cambios llegan por el sondeo incremental (`KBBackgroundSyncJob`). La KB
  guarda por pagina e idioma `content_hash` (sha256 del markdown, L2) y el titulo traducido.
- Titulos reales en Shopify (Translate & Adapt): «¿Cómo funcionan los envíos?» / "How do shipments work?" / "Comment
  fonctionnent les envois ?"; «¿Cómo devolver un producto?» / "How to return a product?" / "Comment retourner un
  produit ?".

**Diseno** (`opcion2/ficha/diseno_ficha_politica_r41.md` `4292d0f7…`):
- Plantillas por idioma, compartidas por todas las tiendas.
- Ficha por tienda, pagina e idioma; cada dato con su cita literal; `null` = la pagina no lo dice.
- Guardia: si `kb_contents.content_hash` no es el de la ficha, no se escribe ningun dato, solo el cierre.
- Fase 1: la ficha de la demo a mano (JSON de datos). Fase 2: extraccion con LLM + la misma verificacion (nuevo R).

**Laboratorio**:
- `policy_facts.py` (`b6cb8b0e…`): `verify_ficha()` comprueba hash de la pagina, citas literales y valores dentro de
  las citas; `build_policy_paragraph()` escribe el parrafo.
- `fichas_ai_shoppings.json` (`9c27adf0…`): 6 fichas (2 paginas x es/en/fr), las 6 verifican contra las paginas de
  produccion. Una ficha con un numero cambiado o una cita inventada falla.
- `test_policy_facts.py` (`618a347c…`): 15 pruebas. Entre ellas: ningun "gratis" en una respuesta de devoluciones, cada
  numero del parrafo esta en la pagina, pagina cambiada -> solo el cierre, de/it -> nada.
- Ajustes hechos al leer los ejemplos: un solo cierre con las dos paginas; "la politica no indica si la devolucion
  tiene costo" solo si la palabra de coste esta junto a la de devolucion (en "free delivery and I want to be able to
  send it back" el "free" era del envio).
- `ejemplos_parrafo_politica.md` (`fe22cffc…`): el parrafo para las 40 compras con condicion de la ronda 1 (es) y
  una muestra en/fr, para revision [Y].

**Abierto**: comprobar en la base de datos que `kb_contents.content_hash` de las 6 paginas es el sha256 del documento
servido [H]; Fase B (el redactor de productos no debe afirmar la condicion).

### 7.77 R-41: ronda 2 del detector (05/12) [V]

**Ejecucion de Yasmani** (20:40): 322 llamadas, 0 errores, 0 JSON no validos, p50 799 ms, p95 1055 ms, 0,075 USD
(salida `f31acfcd…`, hash comprobado). Etiquetas congeladas `adc5a2b0…`; filtro `0e7ffcf0…` y prompt `8e7661a4…` sin
cambios. Puntuacion: `resultados/puntuacion_ronda2.txt`.

| Ronda 2 | a) Compras con condicion (>= 90 %) | b) Activaciones de mas (<= 1 por generador) | Preguntas con su pagina |
|---|---|---|---|
| Perplexity r1 / r2 | 52/60 (86,7 %) / 52/60 | 0/30 / 0/30 | 14/15 |
| Gemini r1 / r2 | 53/60 (88,3 %) / 54/60 (90,0 %) | 0/30 / 0/30 | 18/18 |
| Total r1 / r2 | 105/120 (87,5 %) / 106/120 (88,3 %) | 0/60 | 32/33 |
| **Criterio** | **NO CUMPLE** | **CUMPLE** | |

d) fallos del LLM: 0/322, cumple.

**Donde falla** (`resultados/desglose_ronda2.txt`):
- El FILTRO deja pasar 106 de las 120 compras con condicion; las 14 restantes no llegan nunca al LLM.
- El LLM acierta 105/106 (r1) y 106/106 (r2) de lo que le llega; el unico fallo es "heeled sandals for Christmas
  Eve that i can send back" (r1: solo devoluciones). 0 activaciones de mas en las 23 compras sin condicion que le
  llegaron.
- Palabras que el filtro no tenia: "transporte ... baratito", "gastos de porte", "get to Dublin in under a week",
  "mi direccion es en Guadalajara" / "my address is in Berlin" / "mon adresse est en Suisse", "swap", "regresarla",
  "give it back", "q este en mi casa antes del finde" / "gets to my place before the weekend", "livrables",
  "que repartan en Andalucia".
- Es el mismo patron que con las frases (7.73), un nivel mas arriba: el filtro paso de 120/120 en la ronda 1 (con la
  que se ajusto) a 106/120 en la nueva. Una lista de palabras tambien aprende el estilo de quien la escribe.
- Un fallo de deteccion no produce informacion falsa: la clienta recibe lo de hoy (productos sin parrafo).

**Regla aplicada**: (a) no cumple -> no se despliega la opcion 1 tal cual. No se amplia el filtro con estas palabras
(la ronda 2 ya esta vista).

**Paquete 3, informativo** (`pkg3`, `r41_4_clasificador_sinfiltro.ps1`): el mismo prompt congelado sobre lo que el
filtro dejo fuera. Son 64 consultas de la ronda 2 y 222 del trafico grabado de la ruta de productos; 572 llamadas.
Dice que haria la configuracion SIN filtro (el LLM lee todas las consultas de la ruta de productos).
Puntuador: `sinfiltro/puntuar_sinfiltro.py`.

**Opcion 2: devoluciones acortadas [Y 05/12]**: "Devoluciones: dentro de 30 dias, con la etiqueta de devolucion
prepagada; reembolso a tu metodo de pago original." (16 pruebas; maximo 71 palabras con dos temas, media 40;
`policy_facts.py` `5fb131d6…`).

### 7.78 R-41: el clasificador sin filtro (informativo) y prompt v2 (05/12) [V]

**Ejecucion de Yasmani** (20:52, paquete 3): 572 llamadas, 0 errores, p50 791 ms, p95 1085 ms, 0,13 USD (salida
`b63dd852…`, hash comprobado). Puntuacion: `resultados/puntuacion_sinfiltro.txt`.

**Ronda 2 sin filtro**: el LLM lee las 225 consultas; prompt v1 congelado. Es informativo, porque la decision de quitar
el filtro se tomo despues de ver la ronda 2.

| | a) Compras con condicion | b) Activaciones de mas |
|---|---|---|
| Perplexity r1 / r2 | 60/60 / 60/60 | 0/30 / 0/30 |
| Gemini r1 / r2 | 59/60 / 60/60 | 1/30 / 1/30 |
| Total | 119/120 (99,2 %) / 120/120 | 1/60 / 1/60 |

- Unico fallo de (a): "heeled sandals for Christmas Eve that i can send back" (r1: solo devoluciones).
- Activacion de mas: "looking for snow boots to go to Switzerland" (en) -> destino, en las dos repeticiones. Es el
  pais donde se usaran, decidido sin tema el 05/12.

**Trafico grabado de la ruta de productos que el filtro dejaba fuera**: 8 de 222 consultas con algun tema.
- 6 son ocasiones SIN fecha tomadas como plazo: "Busco un vestido rojo para una boda", "un vestido elegante para boda de
  dia" (es/en/fr). Error del prompt: el ejemplo "a dress for a wedding on Saturday" hizo que el LLM generalizara a
  cualquier boda. Va contra la regla del 05/12 (solo una fecha o dia concreto es plazo).
- 1 es "changer l'adresse de ma commande" -> destino (modificar un pedido no es destino).
- 1 es "Où trouver le numéro de suivi" -> plazo (pregunta de pedido; aceptable segun las reglas).
- No es informacion falsa (el parrafo seria verdadero), pero es un parrafo no pedido en una consulta frecuente
  ("vestido para boda"), y los conjuntos generados no lo habian detectado.

**Prompt v2** (`clasificador_v2`, sha256 `f21b33e1…`; v1 `8e7661a4…` guardado). Tres aclaraciones sobre material
ya visto:
- una ocasion sin dia ni fecha no es plazo;
- el lugar donde se usara la ropa o un viaje no es destino;
- cambiar datos de un pedido ya hecho no es un tema.

**Paquete 4** (`pkg4`, `r41_5_clasificador_v2_dev.ps1`): prompt v2 sin filtro sobre TODO el desarrollo. Son bateria
(96), ronda 1 (213), ronda 2 (225) y trafico de la ruta de productos (252): 786 x 2 = 1572 llamadas. El script LLM es
identico byte a byte. Puntuador `clasificador_v2/puntuar_v2.py`; comprobado que reproduce el 70 % / 65 % de las frases
en la ronda 1.

**Ronda 3 preparada**:
- Prompt generador `prompt_generador_r41_ronda3.md` (`b432cc8e…`): la ronda 2 + que una ocasion sin fecha no es plazo
  y un viaje no es destino, con esas trampas. Prefijo R41C.
- Criterios 1 ter (`criterios_r41.md` `6fbceb1a…`, pendientes [Y]): sin filtro, prompt v2 congelado, los mismos (a)-(d).
  Los ficheros de la ronda 3 se envian solo DESPUES de congelar el prompt.

### 7.79 R-41: decisiones (sin filtro, criterios 1 ter) y prompt v2 en desarrollo (05/12) [V]

**Decisiones [Y 05/12, 21:11]**:
1. Configuracion **sin filtro**: el clasificador lee todos los mensajes de la ruta de productos, en paralelo con la
   busqueda.
2. Criterios **1 ter** confirmados (ronda 3; ficheros enviados solo despues de congelar el prompt).

**Ejecucion de Yasmani** (paquete 4, prompt v2): la primera ejecucion se corto (21:03, sin "fin"); la segunda paro
porque quedaba su salida a medias. La tercera (21:06-21:10): 1572 llamadas, 0 errores, p50 886 ms, p95 1179 ms,
0,44 USD. Salida `fe294937…`: 1572 lineas, 0 duplicados, todas con el prompt `f21b33e1`; hash comprobado. Puntuacion:
`resultados/puntuacion_v2_dev.txt`.

**Prompt v2 en desarrollo** (sin filtro; las dos repeticiones casi iguales):

| | a) Compras con condicion | b) Activaciones de mas |
|---|---|---|
| Bateria | 50/57 (87,7 %) | 0/30 (con NEG-Q3) |
| Ronda 1 P / G | 57/60 (95,0 %) / 59-60/60 | 3/24 / 0/21 |
| Ronda 2 P / G | 59/60 (98,3 %) / 57/60 (95,0 %) | 0/30 / 0/30 |

- **Trafico**: 22/252 con tema, todos legitimos ("que me llegue antes del sabado", "can i send it back",
  "vous livrez en suisse et c'est combien"). Las 6 bodas sin fecha ya no se activan.
- **Pero se paso de correccion**: pierde ocasiones CON fecha. Por ejemplo "un vestido para una boda el sabado", "bikini
  para mi viaje a Cancun del 20 de diciembre", "para Nochebuena", "para este fin de semana", "regalar en Navidad",
  "for my mum's birthday on 12 December". La regla "ocasion sin fecha -> no" pesa mas que "fecha -> plazo".
- Activacion de mas nueva: "vestidos de verano, vivo en Mexico DF" (ronda 1, P-22) -> destino.

**Bateria corregida** (`bateria_r41_dev.py` `c1a745b5…`; antes `1a1cb373…`): NEG-P8 "pedi un abrigo... todavia no me
llega" pasa a NEG-Q3, una pregunta de plazo. Coincide con las reglas del 05/12 y con el etiquetado de la ronda 1; era
una incoherencia de la bateria (7.75).

**Prompt v3** (`clasificador_v3`, sha256 `5d93951e…`; v2 guardado):
- La regla del plazo se formula como una PRUEBA: ¿el mensaje nombra un dia, una fecha o una fiesta?
- Se dan pares de ejemplos que solo cambian en la fecha ("a dress for a wedding on Saturday" -> plazo | "a dress for a
  wedding" -> nada).
- "Donde vive la clienta" sin pedir envio no es destino.
- Paquete 5 (`pkg5`, `r41_6_clasificador_v3_dev.ps1`): el mismo material de desarrollo, 1572 llamadas. Probado con
  pwsh 7 en simulado; script LLM identico byte a byte.

### 7.80 R-41: prompt v3 en desarrollo y congelado (05/12) [V]

**Ejecucion de Yasmani** (paquete 5, 21:18-21:23): 1572 llamadas, 0 errores, p50 946 ms, p95 1240 ms, 0,51 USD.
Salida `a2e7ea1d…`: 1572 lineas, 0 duplicados, todas con el prompt `5d93951e`. Puntuacion:
`resultados/puntuacion_v3_dev.txt`.

| Prompt v3, sin filtro (2 repeticiones identicas) | a) Compras con condicion | b) Activaciones de mas | Preguntas con su pagina |
|---|---|---|---|
| Bateria (con NEG-Q3) | 57/57 | 0/30 | 9/9 |
| Ronda 1 P / G | 60/60 / 60/60 | 0/24 / 0/21 | 21/21 / 19/21 |
| Ronda 2 P / G | 60/60 / 60/60 | 0/30 / 0/30 | 15/15 / 18/18 |

- Recupera todas las ocasiones con fecha que perdia el v2: boda el sabado, viaje del 20 de diciembre, Nochebuena,
  este fin de semana, Navidad, cumpleanos el 12 de diciembre.
- Mantiene las bodas sin fecha sin tema. "Vivo en Mexico DF" sin pedir envio -> sin tema.
- **Trafico**: 25/252 con tema, todos conformes a las reglas. Las 3 nuevas respecto al v2 son "para el dia de la madre"
  (es/en/fr): una fiesta = plazo [Y 05/12].
- Yasmani confirma la regla (05/12, 21:33): "Las ocasiones con fechas son importantes y muestran sin duda un plazo
  (Navidades, Nochebuena, sabado, fin de semana, etc.)".

**Congelado** (antes de la ronda 3): prompt v3 `SYSTEM_PROMPT` sha256 `5d93951e1788…`, fichero `ad8126b7…`; configuracion
sin filtro. Anotado en `criterios_r41.md` (`ac4e4e8b…`).

**Nota de Yasmani sobre "vivo en Mexico DF"**: es ambigua. Puede pedir recibir alli o ropa para usar alli. Lo frecuente
es pedir la entrega ("me lo traen hasta la casa, vivo en Mexico DF", "el envio es gratis, vivo en Mexico DF"), y eso
es destino (+ coste). Se anade al prompt generador de la ronda 3, antes de usarlo (`prompt_generador_r41_ronda3.md`
`29c3ae37…`): decir donde vive cuenta como destino si pide la entrega alli; no escribir mensajes que solo digan donde
vive. El clasificador ya lo recoge ("I live in Lyon, do you ship there?" -> destino).

**Ronda 3 preparada**: validador `validar_r41_ronda3.py` (`6b64df71…`; descarta lo que repita la ronda 1, la ronda 2
o la bateria; probado).

### 7.81 R-41: ronda 3 recibida; Perplexity repitio la ronda 2 (05/12) [V]

Ficheros de Yasmani (21:44), enviados DESPUES de congelar el prompt v3: `r41c_perplexity.json` `10134368…` y
`r41c_gemini.json` `7ce6cfe1…`. Validacion mecanica (`validar_r41_ronda3.py`): `r41_ronda3_v0_sin_revisar.json`
`304e5d68…`.

- **Gemini**: 38 mensajes nuevos, ninguno descartado (20 compras con condicion, 10 sin condicion, 8 preguntas).
  Propuestas (`r41_ronda3_revision_etiquetas.md` `e47ea75b…`, pendientes [Y]): G-30 "vestido largo para la boda de mi
  prima" sin tema y no ambigua; G-31 (pregunta) "cuanto sale el envio... si vivo en Sevilla" con destino.
- **Perplexity no genero un conjunto nuevo**: 33 de 38 descartados por repetir la ronda 2 (32) o la ronda 1 (1).
  Comparado posicion a posicion, 31 de 38 son identicos a su ronda 2 en espanol; los otros 5 son la ronda 2 retocada
  con las reglas nuevas. Causa probable: la conversacion o la memoria de Perplexity conservaba la ronda 2.
  Propuesta: descartar los 5 que sobreviven (derivados de un conjunto ya visto) y regenerar la parte de Perplexity en
  una conversacion nueva con la memoria desactivada, o con otro modelo.
- No se ha ejecutado el clasificador sobre la ronda 3.

### 7.82 R-41: ronda 3 completa (Perplexity regenerada) y paquete 6 (05/12)

- Perplexity regenerada (`r41c_perplexity_v2.json` `50fb47ac…`). La primera respuesta (`10134368…`) se descarta
  ENTERA, tambien los 5 mensajes que sobrevivian (variantes de un conjunto ya visto).
- Validacion mecanica (`validar_r41_ronda3.py`): 0 descartes. `r41_ronda3_v1_sin_revisar.json` `3b858901…`: 76
  mensajes (Perplexity 21 compras con condicion + 10 sin condicion + 7 preguntas; Gemini 20 + 10 + 8). 12 compras
  por tema. Independencia: 1 de 38 textos nuevos de Perplexity se parece >= 0,8 a uno anterior (una pregunta
  generica).
- Revision de etiquetas (`r41_ronda3_revision_etiquetas_v2.md` `487a5478…`, pendiente [Y]): G-30 sin tema y no
  ambigua; G-31 + destino; P-21 y P-36 solo devoluciones. El coste de una DEVOLUCION es del tema devoluciones, como
  "tacones con devolucion gratis" (ronda 1, P-14, P-17, G-14: solo returns).
- Paquete 6 (`pkg6`, `r41_7_clasificador_ronda3.ps1`): 228 consultas x 2 = 456 llamadas, prompt v3 congelado
  (fichero identico, `ad8126b7…`). Las entradas (`0057aedf…`) no dependen de las etiquetas. Puntuador
  `puntuar_ronda3.py`: criterios 1 ter y comprobacion de que todas las lineas usan el prompt congelado. Probado con
  pwsh 7 en simulado.

### 7.83 R-41: ronda 3, la deteccion queda validada (05/12) [V]

**Etiquetas congeladas** con las decisiones de Yasmani (22:12, "Te confirmo tus propuestas"), antes de ver ningun
resultado: `congelar_r41_ronda3.py` (`472e74eb…`) -> `r41_ronda3.json` sha256 `b743978c…`. 76 mensajes: 41 compras
con condicion, 20 sin condicion, 15 preguntas; 0 ambiguos; ningun texto cambia.

**Ejecucion de Yasmani** (21:58-22:00): 456 llamadas, 0 errores, 0 JSON no validos, p50 1006 ms, p95 1377 ms,
0,15 USD. Salida `e5078509…`: 456 lineas, 0 duplicados, todas con el prompt congelado `5d93951e` (lo comprueba el
puntuador). Puntuacion: `resultados/puntuacion_ronda3.txt`.

| Ronda 3 (sin filtro, prompt v3) | a) Compras con condicion (>= 90 %) | b) Activaciones de mas (<= 1 por generador) | c) Preguntas con su pagina | d) Fallos del LLM (<= 2 %) |
|---|---|---|---|---|
| Perplexity r1 / r2 | 63/63 / 63/63 | 0/30 / 0/30 | 18/18 | 0/114 |
| Gemini r1 / r2 | 58/60 (96,7 %) / 58/60 | 0/30 / 0/30 | 18/18 | 0/114 |
| Total r1 / r2 | 121/123 (98,4 %) / 121/123 | 0/60 | 36/36 | 0/228 |
| **Criterio** | **CUMPLE** | **CUMPLE** | | **CUMPLE** |

- Unico fallo: G-16 "cinturon trenzado que pueda cambiar de talla sin problema" (es, en) -> sin tema. Posible lectura
  de "cambiar de talla" como ajuste del cinturon [H].
- Informativo: en r2, "pantalones que lleguen a Valencia antes del jueves" (es, en) -> solo plazo, sin destino. Misma
  pagina, asi que cuenta como acierto; pero el parrafo no listaria las zonas de envio.
- Trampas nuevas sin ninguna activacion: bodas sin fecha, entrevista de trabajo, viajes a Noruega e Islandia, "gratis
  de materiales raros", "corte libre", "devolverle un favor", "de vuelta esta temporada".
- Pregunta P-36 "quien paga el envio si devuelvo" -> devoluciones + coste de envio (etiqueta: devoluciones). Misma
  pagina de devoluciones mas la de envios; informativo.

**Recorrido de la deteccion**: frases 67,5 % (7.73) -> filtro + LLM 87,5-88,3 % (7.77; el filtro era el cuello de
botella) -> sin filtro, prompt v1 en el trafico tomaba bodas sin fecha como plazo (7.78) -> v2 se paso de correccion
(7.79) -> v3 100 % en desarrollo (7.80) -> **ronda 3 independiente: 98,4 %, 0 activaciones de mas**.

**Coste y latencia medidos**: p50 ~0,8-1,0 s, p95 ~1,1-1,4 s, ~0,00033 USD por mensaje de la ruta de productos
(0,1496 / 456). En produccion va en paralelo con la busqueda de productos; queda por medir alli que no alargue la
respuesta [H].

**Siguiente** (pendiente de decision [Y]):
1. Implementacion en el repo, con interruptor (`COMBINED_POLICY_ANSWERS_ENABLED`):
   - clasificador (prompt v3, timeout, frases como reserva);
   - `policy_facts` + ficha de la demo;
   - parrafo tras los productos en la ruta de productos;
   - pruebas unitarias.
2. Comprobar en la base de datos que `kb_contents.content_hash` de las 6 paginas coincide con el de las fichas [H].
3. Fase B: respuesta completa con el redactor de productos real (no debe afirmar la condicion: "todas tienen envio
   gratis") + regresion de prompts con el interruptor apagado.
4. Despliegue con sondas y validacion como en R-40.

### 7.84 R-41: implementacion en el laboratorio (05-06/12) [V]

**Punto de partida**: repo HEAD `eb081ab` = origin. La copia del laboratorio (R-40.1 + R-40b) coincide por sha256 con
el repo en los ficheros que se tocan. `llm_client.py` solo difiere en los finales de linea (CRLF en el equipo).

**Donde va** (lectura de codigo):
- La respuesta de la ruta de productos sale de `mcp_conversation_handler.get_mcp_conversation_recommendations`. Las
  respuestas de la base de conocimiento y los saludos salen antes, en la FASE 1.5; desde la FASE 2 la consulta va a
  productos y no hay ningun retorno hasta la FINALIZACION.
- La cache de respuestas personalizadas usa como clave una intencion gruesa (R-40, 7.58): el parrafo NO puede ir
  dentro de lo cacheado. Por eso se anade en el handler, en la FINALIZACION, despues de la cache y en todos los
  caminos (acierto de cache, respuesta nueva, tiempo agotado).
- El redactor de productos no recibe la pregunta actual (R-45) [V]. Ademas, en 1356 respuestas reales del redactor
  grabadas en R-40 (gpt-4o-mini, el modelo de produccion), **0** mencionan envios, plazos, devoluciones o "gratis".
  Riesgo de contradiccion con el parrafo muy bajo: la Fase B con LLM se sustituye por esta evidencia y por la
  revision de las sondas en produccion (propuesta, pendiente [Y]).

**Guardia por hash, simplificada**: el sha256 se calcula sobre el texto que sirve en ese momento la base de
conocimiento (`KnowledgeBaseV2.get_answer`, cache Redis <1 ms), el mismo con el que se escribieron las fichas.
Desaparece la comprobacion pendiente de `kb_contents.content_hash` en la base de datos. Si la KB cae al espanol por
falta del idioma, el hash no coincide y solo sale el cierre.

**Ficheros** (`r41_implementacion_05122026\codigo`, 20 ficheros con el sha256 comprobado en el equipo):

| Fichero | sha256 (12) | Que es |
|---|---|---|
| `src/api/core/combined_policy_answer.py` (nuevo) | `fe0c205bbcd4` | Orquesta todo; nunca lanza excepciones. `start_policy_classification` (tarea en paralelo; None con el interruptor apagado o de/it). `classify_policy_topics`: prompt v3, tiempo maximo `POLICY_CLASSIFIER_TIMEOUT_S` (3 s), corte automatico (3 fallos, 60 s), frases como reserva. `finish_policy_answer`: espera, lee la ficha y el hash actual de cada pagina y escribe el parrafo. Logs `policy_classifier` y `policy_answer` sin el texto de la clienta |
| `src/api/core/policy_classifier_prompt.py` (nuevo) | `ad8126b7bd78` | El fichero del prompt v3 congelado, copiado tal cual (`SYSTEM_PROMPT` `5d93951e…`) |
| `src/api/core/policy_condition.py` (nuevo) | `5f6ef314b793` | Frases de reserva (patrones identicos a los medidos: mismas decisiones en las 762 consultas de la bateria y las tres rondas), `has_date_reference()`, interruptor. Sin el filtro descartado |
| `src/api/core/policy_facts.py` (nuevo) | `5fb131d6f2e8` | Verificacion de la ficha y plantillas es/en/fr (devoluciones acortadas [Y]), igual que en el laboratorio |
| `src/api/core/policy_facts_data/ai-shoppings.json` (nuevo) | `2dcc308f9b57` | Las 6 fichas + `page_title` y `page_handle` de Shopify (titulos traducidos leidos el 05/12) |
| `llm_routes.py` / `claude_config.py` | +8 / +20 lineas | Uso `policy_classifier` con los caminos `topics`, `no_topic`, `failed`, `breaker_open`; `get_policy_classifier_llm_config()` (`POLICY_CLASSIFIER_LLM_MODEL`, 40 tokens, temperatura 0) |
| `mcp_conversation_handler.py` | +23 lineas | Lanzar al empezar la FASE 2; esperar y anadir el parrafo antes de la FINALIZACION; `metadata.policy_answer` para las sondas |
| `tests/unit/test_r41_combined_policy_answer.py` (nuevo) + 6 fixtures | | 26 pruebas: prompt congelado, fechas, las 6 fichas verifican contra el texto real, cada numero del parrafo esta en la pagina, nunca "gratis" en devoluciones, clasificador (temas, JSON no valido, tiempo agotado, corte), interruptor e idioma, pagina cambiada -> solo cierre, KB en otro idioma -> solo cierre |
| `test_llm_use_config_and_routes.py` | +1 linea | El uso nuevo en la lista |

**Suite unitaria**: antes 40 fallidas, 1381 correctas, 18 omitidas, 5 errores. Con R-41: 40 fallidas, **1407**
correctas, 18 omitidas, 5 errores. La lista de fallidas y errores es identica (todas preexistentes). Las 1080
regresiones de prompts no aplican: R-41 no cambia ningun prompt del redactor.

**Siguiente** (pendiente [Y]): paquete de despliegue como R-40.1/R-40b:
1. Comprobar los hashes de las paginas en produccion el mismo dia.
2. Aplicar, probar y hacer commit.
3. `env-vars.yaml`: `COMBINED_POLICY_ANSWERS_ENABLED: "true"` y `POLICY_CLASSIFIER_LLM_MODEL: "openai/gpt-4.1-mini"`.
4. Construir y desplegar.
5. Sondas con el texto esperado calculado en el laboratorio.
6. Validar con criterios fijados antes.
7. Vuelta atras por variable de entorno, sin reconstruir.

### 7.85 R-41: decisiones del 06/12 y paquete de despliegue [V]

**Decisiones [Y 06/12]**:
1. **La Fase B con LLM se sustituye** por la evidencia de 7.84 (0 de 1356 respuestas reales del redactor hablan de
   envios, plazos, devoluciones o "gratis") y por la revision manual del texto del LLM en las sondas de produccion
   (criterio (e)).
2. **Criterios de produccion** (fijados antes de medir):
   (a) cada sonda con condicion termina EXACTAMENTE con el parrafo calculado en el laboratorio, con datos;
   (b) trampas y consultas normales: sin parrafo;
   (c) logs sin `policy_answer_error` y clasificador con origen `llm`;
   (d) ruta de productos: mediana +<= 400 ms frente a la linea base del mismo dia;
   (e) el texto del LLM de las sondas con condicion no afirma politica (revision manual).
3. **Variables** en `env-vars.yaml` (63 en total, 52 normales + 11 secretas): `COMBINED_POLICY_ANSWERS_ENABLED:
   "true"` (interruptor; vuelta atras sin reconstruir con `false`) y `POLICY_CLASSIFIER_LLM_MODEL:
   "openai/gpt-4.1-mini"` (el modelo medido; si faltara, el codigo usaria su modelo por defecto y el log lo diria con
   `model_source=default`).

**Por que la Fase B se puede sustituir** (explicacion dada a Yasmani): la Fase B iba a medir con un LLM si el texto
del redactor contradice el parrafo. El redactor no recibe la pregunta actual (R-45) y en 1356 respuestas grabadas
nunca hablo de politica, asi que el riesgo es una contradiccion que hoy no se observa. Ventajas: se ahorra una
medicion de ~1 dia y su coste, y el riesgo se sigue mirando en produccion con (e). Inconvenientes: (e) mira 11
consultas x 3 rondas, no cientos; si un dia el redactor recibe la pregunta (arreglo de R-45), el riesgo cambia y
habra que medir entonces. Se anota como condicion: **cualquier cambio en el prompt o en la entrada del redactor de
productos reabre la medicion de contradicciones con el parrafo de R-41**.

**Paquete** (`r41_despliegue_06122026\pkg`, 28 ficheros; sha256 comprobado en el equipo tras copiar):

| Fichero | Que hace |
|---|---|
| `MANIFIESTO_r41.txt` | 17 ficheros de la etapa A (8 de codigo, 2 de pruebas, 6 fixtures, `env-vars.yaml` `8502b154…`) con su sha256 actual y nuevo; el DCT como `YA_EN_REPO` |
| `r41_0_sondas.ps1 -Fase antes/despues` | Paso 1: sha256 de las 6 paginas de politica que sirve hoy `/api/v1/kb/answer` contra la ficha; si alguna cambio, PARA sin lanzar sondas. Paso 2: calentamiento + 3 rondas de 20 sondas (22 peticiones); guarda respuesta, ruta, `metadata.policy_answer`, `stock_answer`, cache y ms |
| `r41_1_aplicar_probar_commit.ps1` | Comprueba rama, HEAD `eb081ab` y manifiesto; copia de seguridad; copia la etapa A; 620 pruebas (R-41 + las de R-40b); commit A (codigo) y commit C (DCT). Si las pruebas fallan, restaura todo sin commits |
| `r41_2_construir_desplegar.ps1` | Guardias (sin cambios pendientes, sha256 del codigo, `Dockerfile.cloudrun` copia `src/`, revision de partida `00355-775`, Docker); build, push y despliegue por digest con `--env-vars-file` |
| `r41_3_validar.ps1` | Servicio (63/11 variables), criterios (a)-(d) por sonda, respuestas completas de C1, C10 y S1 para (e), latencias, ERROR de la revision y logs `policy_classifier` / `policy_answer` / `policy_answer_error` |
| `r41_vuelta_atras.ps1` | Opcion 1: trafico a `00355-775`. Opcion 2: `COMBINED_POLICY_ANSWERS_ENABLED=false` en la revision nueva |
| `sondas_r41.json`, `esperado_r41.json`, `generar_sondas_r41.py` | Las sondas y el parrafo esperado de cada una, calculado con el codigo que se despliega (`policy_facts` + ficha + plantillas) |
| `puntuar_r41_prod.py` | Repite (a), (b) y (d) en el laboratorio y lista, para (e), las frases del texto del LLM con palabras de politica |

**Sondas** (`sondas_r41.json` `2b842bad…`, esperado `5a9b1aba…`):
- 11 con condicion: C1-C9 del trafico grabado (temas = los del prompt v3 en el laboratorio); C10 "botas marrones
  con envio gratis y devolucion gratis" (envio + devoluciones; "La politica no indica si la devolucion tiene
  costo") y C11 "a coat i can exchange for another size" ("The policy does not mention size or product exchanges").
- 5 sin condicion (N1 boda sin fecha, N2 Islandia, N3 maraton, N4-N5 normales) y D1 en aleman (sin plantillas: no se
  lanza el clasificador).
- S1 R-40 + R-41: "¿tienen vestidos rojos en talla M con envio gratis?" (frase de stock al principio, parrafo al final).
- K1/K2: pares con el mismo usuario y sesiones nuevas (sin condicion -> con condicion, y al reves): el parrafo no
  entra en la cache ni sale de ella.
- Los temas de C10, C11, S1 y K1/K2 vienen de las reglas del 05/12, no de una medicion: si alguna falla, primero se
  mira si es el clasificador o la regla.

**Prueba del paquete** (PowerShell 7; repo simulado = codigo de `eb081ab`; servicio simulado que ejecuta el codigo
REAL de R-41 con un cliente LLM falso y una KB con las 6 paginas; gcloud y docker falsos):
- camino correcto: 620 pruebas en verde, 2 commits, despliegue, (a) 42/42, (b) 24/24, 63/11 variables;
- pruebas en rojo: repo restaurado (solo queda el DCT modificado), sin commits;
- pagina cambiada (policy_return fr): PARA en el paso 1 sin escribir el JSONL;
- JSONL ya existente: PARA sin sobrescribir.
El sha256 calculado en PowerShell (bytes UTF-8 del texto) coincide con el de Python en las 6 paginas.

### 7.86 R-41: validacion en produccion (06/12) [V]

**Despliegue** (salidas de `r41_0` a `r41_3` y `r41_4_logs.ps1`, carpeta `r41_despliegue_06122026`):
- Linea base: las 6 paginas de politica iguales a la ficha (sha256); 66 peticiones, 0 errores, 0 parrafos.
- `r41_1`: 620 pruebas en verde; commits `8582cf8` (codigo, 17 ficheros) y `ea0ec6d` (DCT).
- `r41_2`: imagen `ea0ec6d`, digest `sha256:3b5ba71b…`; revision **`retail-recommender-00356-w94`**, 100 % del trafico;
  63 variables (11 secretas).
- Sondas despues: las 6 paginas siguen iguales a la ficha; 66 peticiones, 0 errores, 36 con parrafo.
- JSONL: antes `b8235993…`, despues `9edb836a…`. Logs: revision nueva `c3254d4f…` (10696 lineas), revision anterior
  `bbc98448…` (24955 lineas).

**Criterios** (fijados el 06/12 antes de medir):

| Criterio | Resultado | Veredicto |
|---|---|---|
| (a) cada sonda con condicion termina EXACTAMENTE con el parrafo esperado, con datos | 36/42. En la ruta de productos 36/36 (C1-C9, S1, K1 t2, K2 t1 en las 3 rondas). Los 6 fallos: C10 y C11, que fueron a la base de conocimiento | **No cumple tal como esta escrito**; aceptado con registro explicito [Y 06/12] (7.87) |
| (b) sin condicion: sin parrafo | 24/24 (incluidos K1 t1 y K2 t2, servidos desde la cache, y D1 en aleman) | Cumple |
| (c) sin `policy_answer_error`; origen `llm` | 58 lineas `policy_classifier origin=llm` (57 sondas de productos + calentamiento), 1 cliente creado con el modelo y el prompt medidos (`5d93951e1788`), 36 lineas `policy_answer` (30 de envios, 6 de devoluciones, todas con datos), 0 `policy_answer_error`, 0 `policy_classifier_breaker`, 0 ERROR; ningun tipo de aviso nuevo frente a la revision anterior | Cumple |
| (d) mediana ruta de productos, rondas 2-3: +<= 400 ms | 2058 -> 2087 ms (+29). Clasificador: p50 614 ms, p95 813 ms, max 1355 ms, en paralelo con la busqueda | Cumple |
| (e) el texto del LLM no afirma politica | En las 36 respuestas con parrafo, el texto del redactor no tiene ninguna frase sobre envios, plazos, devoluciones o "gratis" (ni antes ni despues) | Cumple |

**Cache** [V]: K1 turno 2 (con condicion) llego desde la cache y lleva SU parrafo; K2 turno 2 (sin condicion) llego
desde la cache y no lleva el parrafo del turno 1. El parrafo nunca entra en lo cacheado.

**Error mio en `r41_3` (criterio (c))**: leia `jsonPayload.message`, pero con structlog (H1) el texto de las lineas
`logging` va en `jsonPayload.event`; conto 61 lineas sin poder leerlas y su "0 policy_answer_error" no probaba nada.
Era la leccion de R-40b (`r401b_4_logs.ps1`). Se corrigio con `r41_4_logs.ps1` (todas las lineas, con `event`).

**Por que C10 y C11 no llegaron a productos** (logs del enrutador `intent_llm_router`, identificadas por
`query_chars`: C10 = 51 con `before=kb:unknown`; S1 tambien tiene 51 pero `before=kb:product_sizing`; C11 = 38):
- **C10** "botas marrones con envio gratis y devolucion gratis": la deteccion da `kb:unknown` en las dos revisiones
  (descartada la hipotesis de MiniLM). El enrutador LLM respondio `product_search` 3/3 a las 00:41-00:43 (revision
  anterior) y `policy_shipping` 3/3 a las 00:54-00:56 (nueva), con el mismo prompt (`8691b7537ae8`), modelo
  (gpt-4.1-mini) y temperatura 0. R-41 no toca el enrutado (el commit solo anade lineas, despues de la decision).
  El mecanismo del cambio es [H]: con temperatura 0 el modelo no es del todo determinista (418/420 en 7.21-7.27) y un
  mensaje limite puede cambiar de etiqueta de un rato a otro.
- **C11** "a coat i can exchange for another size": la deteccion dice `kb:policy_return`, el enrutador lo cambia a
  `account_modifications` 3/3 antes y 3/3 despues (preexistente). La sonda estaba mal disenada: se supuso la ruta de
  productos sin comprobarla en la linea base.
- Se registra **R-51**.

**Propuesta para (a)** (pendiente [Y]; el criterio no se cambia): aceptar R-41 con el registro explicito de que (a)
se cumple en la ruta de productos (36/36) y de que los 6 fallos son sondas que no llegaron a ella (C11 por diseno de
la sonda, C10 por el enrutador, R-51). Alternativa: repetir la validacion con C10 y C11 sustituidas por consultas que
vayan a productos en una linea base nueva.

### 7.87 R-41: decision sobre (a) y cierre (06/12) [Y]

**Decision [Y 06/12]**: se acepta la propuesta de 7.86. El criterio (a) NO se reescribe: queda escrito que, tal
como se fijo, dio 36/42, y que se acepta con este registro explicito:
- lo que (a) queria comprobar (que en produccion el parrafo sale exacto, con datos y sin pasar por la cache) se
  cumplio en todas las respuestas de la ruta de productos: 36/36;
- los 6 fallos son dos sondas que no llegaron a esa ruta: C11 por un error de diseno de la sonda (iba a la base de
  conocimiento ya en la linea base) y C10 porque el enrutador LLM cambio su etiqueta entre la linea base y la
  medicion. Las dos quedan en **R-51**, que no depende de R-41;
- repetir la validacion con otras dos sondas no anadiria informacion sobre R-41.

**R-41 validado y cerrado**: `retail-recommender-00356-w94`, commits `8582cf8` (codigo) y `ea0ec6d` (DCT), mas el
commit de este cierre. El push lo hace Yasmani despues del commit del cierre.

**Seguimiento** (no bloquea el cierre):
- Medir en el trafico real cuantas busquedas reciben parrafo (lineas `policy_answer`) y con que temas; deberia rondar
  el 7,5 % de la ruta de productos (conjunto independiente, 7.70).
- Si cambia una pagina de politica en Shopify, la guardia deja el parrafo sin datos: hay que actualizar la ficha a
  mano (fase de extractor de fichas, pendiente).
- Condicion anotada en 7.85: cualquier cambio en el prompt o en la entrada del redactor de productos (por ejemplo,
  arreglar R-45) reabre la medicion de contradicciones con el parrafo.

### 7.88 R-47: causa de "Si, tenemos vestidos midi en talla XL" (06/12) [V]

**Orden de trabajo [Y 06/12]**: R-47, R-51 y el extractor de fichas (el orden y el trabajo en paralelo, a juicio del
laboratorio); R-49 + R-40c al final.

**Reproducible** [V]: la sonda X1 "¿tienen vestidos midi en talla XL?" dio la misma afirmacion en las 4 mediciones
grabadas (R-40 antes/despues, R-40.1 antes/despues), siempre por `kb:product_sizing`, siempre sin mirar el stock.

**Camino** (lectura de codigo y detector de reglas en el laboratorio):
1. Detector de reglas (`intent_detection.py`): "talla" (+0,4) y "XL" (+0,4) son palabras clave de tallas y "tienen"
   es una palabra de pregunta de tallas (+0,3): `product_sizing` con confianza **1,00**.
2. T5p (`llm_intent_router.should_route_with_llm`, regla 3): una decision de reglas con confianza >= 0,8 es "segura"
   y **no se consulta al enrutador LLM**.
3. La pagina de tallas se reformula con un prompt que pide presentar la tabla pero no cenirse al documento ni decir
   "no lo se" (R-19): el modelo empieza con "Si, tenemos vestidos midi en talla XL" y sigue con las medidas.
Con 0,70 (una sola palabra clave de talla: "¿tienen chaquetas de cuero en talla M?") la decision no es segura, el
enrutador SI se consulta y responde `product_search`; por eso S1 de R-41 (0,70) fue a productos.

**El enrutador ya sabe hacerlo** [V, mediciones grabadas del prompt v3 `8691b753`, 747 consultas, 2-4 repeticiones]:
- Preguntas "¿tienen X en talla Y?" que pasan por el enrutador: `product_search` en todas (es/en/fr), salvo
  "is the grey hoodie available in L?" (1 de 2 `product_availability`).
- Las 13 consultas que hoy son regla segura de tallas (>= 0,8): el enrutador acierta **13/13**. 12 son preguntas
  de tallas de verdad ("Tengo 90 cm de busto, ¿que talla soy?", "¿Tienen tabla de tallas para hombre?") y las deja
  en `product_sizing`; la 13.a, "¿venden trajes de bano en talla XL?" (etiqueta `product_search`), hoy va a la pagina
  de tallas y con el enrutador iria a productos: es otro caso de R-47.
- Frecuencia: de 1776 consultas unicas del laboratorio, 139 tienen verbo de tener + talla y solo 4 son regla segura
  de tallas (2 de ellas la sonda X1). Poco frecuente, pero cada caso es una afirmacion falsa posible.

**Propuesta A** (pendiente [Y]): `product_sizing` deja de ser regla segura en T5p: siempre se consulta al enrutador.
Cambio de una condicion; coste ~0,6-1 s solo en esas preguntas; en los datos grabados cambia 1 de 13 decisiones, a
mejor. En productos, R-40 contesta con el stock real ("Ninguno de los productos que te muestro tiene la talla M
disponible").
**Propuesta B** (despues, con R-19): que el prompt de tallas no pueda afirmar existencias ("la guia no tiene stock").
Toca un prompt de reformulacion: hay que volver a medir la fidelidad. Es la red de seguridad para lo que el enrutador
mande a la pagina de tallas.

**Trabajo en paralelo**: R-47 (A), R-51 (enrutado de busquedas mixtas) y el extractor de fichas se pueden medir en
UN solo paquete de laboratorio (una ejecucion con la clave de OpenRouter): R-47 y R-51 con el mismo enrutador y un
conjunto independiente comun; el extractor con las 6 paginas, contra la ficha manual (que hace de referencia).

### 7.89 R-47 + R-51: decisiones, cambio A congelado y conjunto independiente (06/12) [V]

**Decisiones [Y 06/12]**: propuesta A para R-47; B despues, junto con R-19; criterios de la tabla de 7.88:
- R-47 A: (a) "¿tienen X en talla Y?" (G1): al menos el 95 % a productos y ninguna a tallas por la regla segura;
  (b) preguntas de tallas de verdad (G2): al menos el 95 % en tallas y no peor que hoy; (c) en las 747 consultas
  grabadas solo cambia "¿venden trajes de bano en talla XL?".
- R-51: diagnostico (sin aprobar o suspender): cuantas busquedas con condicion (G3) van a productos y cuantas
  cambian de etiqueta entre 3 repeticiones y entre dos tandas separadas por al menos 30 minutos.
- Extractor: cada dato con su cita literal (100 %); ningun dato inventado donde la pagina no dice nada; cada
  diferencia con la ficha manual revisada una a una.

**Cambio A congelado ANTES de recibir el conjunto** (definido en 7.88; el conjunto llego despues):
- `llm_intent_router.py` (sha256 `25e582a5…`): `ALWAYS_CHECK_RULE_TOPICS = {"product_sizing"}`; en la regla 3 de
  `should_route_with_llm`, una decision de reglas de tallas >= 0,8 se consulta al enrutador si el interruptor
  `INTENT_ROUTER_CHECK_SIZING_RULES` esta encendido (apagado por defecto en el codigo). Las demas reglas seguras, T1 y
  la ruta de productos no cambian.
- `tests/unit/test_r47_sizing_rules_router.py` (nuevo, 22 pruebas, `ba915435…`): interruptor, regla 3, otras reglas
  seguras intactas, T1 intacto, y si el enrutador no responde se queda la pagina de tallas.
- Suite unitaria: 40 fallidas / **1429** correctas / 18 omitidas / 5 errores (las 40 y los 5, los de siempre).
- Criterio (c) comprobado ya en el laboratorio con lo grabado en Windows (detector real + etiquetas del prompt v3):
  de las 747 consultas, 13 son regla segura de tallas; con A, 12 se quedan en tallas y solo "¿venden trajes de bano en
  talla XL?" pasa a productos (su etiqueta es `product_search`). **(c) cumple.**

**Conjunto independiente** (Gemini `ba115d2f…`, Perplexity `771c4b15…`): limpieza mecanica con
`limpiar_conjunto_r47.py` (reglas fijadas antes de mirar el contenido): quitar el envoltorio markdown, comprobar
campos y etiqueta del grupo, quitar duplicados y lo ya visto en el laboratorio. 1 descartado (P-g1_en_01 "do you have
midi dresses in XL?", ya visto). Quedan **119** (G1 29, G2 30, G3 30, G4 30; ~10 por idioma y grupo):
`r47_r51_independiente_v0_sin_revisar.json` `d743a7b7…`. Etiquetas pendientes de la revision de Yasmani
(`revision_etiquetas_r47.md`).

**Paquete de grabacion** (`r47_r51_06122026\pkg`, 8 ficheros comprobados en el equipo): `r47_1_enrutado.ps1`
(detector completo en el venv, codigo de produccion: el detector no cambia desde beffe85, hashes comprobados) y
`r47_2_llm.ps1 -Tanda 1|2` (prompt v3, 3 repeticiones; la tanda 2 exige 30 minutos desde la 1). Los dos scripts de
Python de R-32/R-38 solo cambian para saltar los idiomas que una pregunta no tiene. Probado con OpenRouter simulado.

### 7.90 R-47 + R-51: conjunto congelado, resultado de R-47 y extractor de fichas preparado (06/12) [V]

**Conjunto congelado** tras la revision de Yasmani [Y 06/12]: `r47_r51_independiente_v1.json` (`b6af72d2…`), mismos
textos que v0. Cuatro mensajes de G3 con **dos niveles**: ideal `product_search` (productos + parrafo de R-41, la
respuesta que da las dos cosas) y aceptable `policy_shipping` (responde la pregunta pero sin productos):
G-g3_es_04, G-g3_fr_03, P-g3_en_03, P-g3_fr_04. P-g3_fr_05 solo `product_search`. El resto sin cambios.
Motivo [Y]: "la respuesta perfecta seria responderle la pregunta y mostrarle articulos que cumplan la condicion"; con
una sola etiqueta "ambigua" la medicion de R-51 contaria como acierto perder los productos.

**Grabacion** (Windows, 06/12): detector `r47_r51_enrutado.jsonl` (`456d9bf1…`, 119 lineas, codigo de produccion,
hashes comprobados); enrutador LLM tanda 1 `r47_r51_v3_llm_tanda1.jsonl` (`c7b43aca…`, 357 llamadas, 0 errores,
0 invalidas, p50 957 ms, 0,075 USD).

**Puntuacion** (`puntuar_r47_r51.py`: ruta final calculada con `current_route` y `should_route_with_llm` REALES del
codigo congelado, interruptor apagado = hoy / encendido = A):

| Grupo | Hoy (sin A) | Con A |
|---|---|---|
| G1 "¿tienen X en talla Y?" -> productos | 78/87 (89,7 %); 9 a tallas por la regla segura | **87/87 (100 %)**; 0 por la regla segura |
| G2 preguntas de tallas -> tallas | 81/90 (90,0 %) | 81/90 (90,0 %): ningun cambio a peor |
| G3 producto con condicion (R-51) | ideal 48/90, aceptable 3, fallo 39 | ideal 50/90, aceptable 3, fallo 37 |
| G4 politica | 84/90 | 84/90 |

- Lo que cambia con A: G-g1_es_02, G-g1_es_03 y P-g1_es_02 ("busco vestidos de fiesta en talla XL, les queda
  algo?", "Busco vestidos midi talla XL, tenéis algo??") pasan de la pagina de tallas a productos (3/3); 6 preguntas de
  tallas de verdad ahora se consultan y el enrutador las deja en tallas (18/18); 4 de G3 que acababan en la pagina de
  tallas se consultan y van a devoluciones o modificaciones (siguen sin ser productos) y una mejora en 2 de 3.
- **Criterios R-47**: (a) **cumple** (100 %, 0 por la regla segura). (b) **no cumple tal como esta escrito**: 90,0 %
  < 95 %, aunque "no peor que hoy" si se cumple (identico). Los 9 fallos son 3 preguntas por la guia de tallas que el
  detector manda a productos (ruta en la que el enrutador no se consulta); A no las toca. Se registra **R-52**.
  (c) **cumple** (7.89).
- Error mio al fijar (b): puse un umbral absoluto (95 %) sobre algo que el cambio no controla, sin medir antes la linea
  base de hoy en el conjunto. Lo correcto habria sido "no peor que hoy" solo, o fijar el umbral despues de medir la
  linea base y antes de medir con el cambio.

**R-51, tanda 1** (diagnostico, a completar con la tanda 2): con A, 50/90 llegan a productos. No es sobre todo
inestabilidad: 13 de los 30 mensajes van a una pagina de politica en las 3 repeticiones ("botas con envio gratis
tenéis?", "hi do u sell silk scarves with free shipping?", "vous avez des bottes avec livraison gratuite ?"...).
Solo 2 mensajes cambian de etiqueta entre repeticiones. El prompt v3 dice que las compras con "entrega rapida" son
`product_search`, pero "envio gratis" o "devolucion gratis" las manda a la pagina.

**Extractor de fichas preparado** (para la tanda 2): `r47_extractor_fichas.py` (`29a0384c…`), prompt congelado
`4a330f82…` (solo esquema y reglas: cita literal, valor dentro de la cita, null si la pagina no lo dice, sin datos de
la tienda). Lee las 6 paginas de `/api/v1/kb/answer`, gpt-4.1-mini y gpt-4.1, 2 repeticiones. `puntuar_extractor.py`
usa `verify_ficha` REAL de R-41 y compara campo a campo con la ficha manual; probado con un LLM simulado que inventa el
coste de devolucion y cambia una cita (los tres criterios lo detectan). Limitacion [H]: con solo estas 6 paginas no se
mide como generaliza a otra tienda.

### 7.91 R-47 aceptado; R-51 tanda 2; extractor de fichas; OpenRouter sin credito (06/12) [V]

**R-47 [Y 06/12]**: se acepta A con registro explicito: (a) cumple (G1 87/87 en las dos tandas); (b) "no peor que hoy"
cumple y el umbral del 95 % no (90,0 % con y sin A; las 3 preguntas por la guia de tallas que el detector manda a
productos son R-52); (c) cumple. Siguiente: paquete de despliegue (interruptor `INTENT_ROUTER_CHECK_SIZING_RULES`).

**R-51, tanda 2** (`r47_r51_v3_llm_tanda2.jsonl` `c5eb4e3d…`, 36 min despues de la 1, 357 llamadas, 0 errores):
resultados identicos a la tanda 1 en los cuatro grupos. Entre repeticiones cambian 4 de 119 mensajes y entre tandas
solo 2 cambian de etiqueta mayoritaria. En G3 (con A), por mensaje y 6 repeticiones: 16 siempre van a productos, 13
NUNCA, 1 a veces. **R-51 es sistematico** (el cambio de C10 del 06/12 fue un caso raro): el enrutador manda a la pagina
de politica las compras con "envio gratis", "devolucion gratis" o un destino, y el detector manda alguna sin consultar
(G-g3_es_02, regla `policy_shipping` 0,80). Direccion del arreglo (por medir): que una compra con condicion de politica
sea `product_search`, porque en esa ruta R-41 ya anade lo que dice la politica.

**Extractor de fichas** (`r47_extractor_fichas.jsonl` `c43a7042…`): gpt-4.1-mini 12/12 llamadas; gpt-4.1 4 de 12 (las
otras 8, **HTTP 402** de OpenRouter, ver abajo). Puntuacion (`puntuar_extractor.py`):
- (b) **cumple**: 16/16 fichas sin ningun dato inventado (coste de devolucion, cambios y devolucion en tienda en null).
- (a) **no cumple**: en las 9 fichas de envios los modelos devuelven parte de los datos SIN cita (nombres de metodos,
  zonas, moneda, el dato del correo de seguimiento: `"name": "Envío estándar"` en vez de `{"value", "evidence"}`).
  Error mio en el puntuador: la primera version no lo veia, porque `verify_ficha` de R-41 solo recorre los datos con
  cita; corregido (`bare_values`).
- Hallazgo importante: gpt-4.1-mini extrajo `refund_processing_business_days = 5` con la cita "Processing time: 5-7
  business days" (3 de 4 en en/fr). Pasa la comprobacion mecanica ("5" esta dentro de la cita) y es un dato falso
  ("5 dias" en vez de "5-7"). La comprobacion "el valor esta en su cita" no basta para un extractor automatico.
- Las fichas de devoluciones en espanol salen iguales a la manual (gpt-4.1-mini 2/2, gpt-4.1 1/1).
- Conclusion [H, a medir]: un extractor automatico necesita (1) salida con esquema estricto (OpenRouter
  `response_format: json_schema` con `strict`), para que un dato sin cita sea imposible; (2) comprobacion de que el
  valor es el numero o tramo COMPLETO de la cita ("5-7", no "5"); (3) aprobacion humana de las diferencias antes de
  publicar la ficha. El LLM propone; el codigo comprueba; la persona aprueba.

**OpenRouter: HTTP 402** a las 15:23 (despues de 4 llamadas correctas a gpt-4.1 y 0,022 USD). 402 = credito
insuficiente para la peticion. Produccion usa la misma clave (enrutador LLM, detector de R-41, redactor): riesgo de
degradacion. `r47_4_openrouter.ps1` (solo lectura) consulta el saldo de la clave y cuenta en los logs de produccion
de las ultimas 3 h los fallos del enrutador y de R-41.

### 7.92 R-47: OpenRouter resuelto, criterios y paquete de despliegue (06/12) [V]

**OpenRouter** (`r47_4_openrouter.ps1`, 15:45): Yasmani recargo el credito. Cuenta: 10 USD comprados, 5,15 USD
usados, saldo 4,85 USD; la clave no tiene limite propio. Produccion en las 3 h anteriores: 0 decisiones del
enrutador y 0 del detector de R-41: **no hubo trafico**, asi que la falta de credito no afecto a ninguna clienta [V].
La "linea con 402" era un falso positivo de mi script: casaba con la hora (`14:24:49.402306Z`), no con un error.

**Criterios del despliegue de R-47** [Y 06/12], fijados antes de medir, con el umbral solo en lo que A controla
(leccion de 7.86 y 7.90):
- (a) A1-A4 ("¿tienen vestidos midi en talla XL?", "busco vestidos de fiesta en talla XL, les queda algo?",
  "¿tienen chaquetas negras en talla XS?", "do you have black dresses in size XL?"; hoy las cuatro son regla segura de
  tallas y R-40 detecta la talla): 3/3 rondas en productos con la frase de stock.
- (b) B1-B3 ("Tengo 90 cm de busto, ¿qué talla soy?", "¿Tienen tabla de tallas para hombre?", "My bust is 90 cm,
  what size am I?"): 3/3 en la pagina de tallas.
- (c) N1-N4 (devoluciones, "hola", "vestidos de fiesta", "¿hacen envíos a México?"): misma ruta que la linea base.
- (d) 0 ERROR; al menos 21 decisiones del enrutador con `before=kb:product_sizing`, todas sin error.
- (e) mediana rondas 2-3: B +<= 1500 ms; N +<= 200 ms. Aclaracion antes de medir: A cambia de ruta (pagina de
  tallas -> productos, otra respuesta), por eso su latencia se informa y no es criterio.
- A3 y A4 no tienen etiqueta medida del enrutador (las otras dos si): si fallan, primero se mira el enrutador.

**Paquete** (`r47_despliegue_06122026\pkg`, 11 ficheros, sha256 comprobado en el equipo): MANIFIESTO (3 ficheros:
`llm_intent_router.py` `25e582a5…`, `test_r47_sizing_rules_router.py` `ba915435…`, `env-vars.yaml` `bada39f7…` con
`INTENT_ROUTER_CHECK_SIZING_RULES: "true"`, 64 variables); `r47d_0_sondas.ps1`, `r47d_1` (HEAD `eb4deb3`, 642
pruebas, commits A y C), `r47d_2` (revision de partida `00356-w94`), `r47d_3_validar.ps1` (logs con
`jsonPayload.event`), `r47d_vuelta_atras.ps1`. Probado con PowerShell 7 y un servicio simulado: camino completo,
(a) 4/4, (b) 3/3, (c) 4/4, (d) 21 decisiones sin error.

### 7.93 R-47: validacion en produccion y cierre (06/12) [V]

**Despliegue**: linea base en `00356-w94` (33 peticiones, 0 errores; el calentamiento tardo 104 s: arranque en frio,
R-39); `r47d_1`: 642 pruebas en verde, commits `92cb199` (codigo) y `c3181fb` (DCT); imagen `c3181fb`, digest
`sha256:860e1af1…`; revision **`retail-recommender-00357-ffr`**, 100 % del trafico, 64 variables (11 secretas),
`INTENT_ROUTER_CHECK_SIZING_RULES = true`. JSONL: antes `bd87f730…`, despues `0fcd9d31…`.

| Criterio | Resultado | Veredicto |
|---|---|---|
| (a) A1-A4 en productos con frase de stock, 3/3 | 4/4 (12/12 respuestas) | Cumple |
| (b) B1-B3 en la pagina de tallas, 3/3 | 3/3 | Cumple |
| (c) N1-N4 misma ruta que la linea base | 4/4 | Cumple |
| (d) 0 ERROR; >= 21 decisiones `before=kb:product_sizing` sin error | 0 ERROR; 21 decisiones (12 `product_search`, 9 `product_sizing`), 0 errores, 0 cortes | Cumple |
| (e) B +<= 1500 ms; N +<= 200 ms (mediana rondas 2-3) | B 1606 -> 2223 (+617 ms); N 867 -> 890 (+23 ms). A (se informa): 1999 -> 2843 (+844 ms) | Cumple |

**Lo que cambia para la clienta** [V]: antes, A1 respondia 3/3 "Si, tenemos vestidos midi en talla XL. Para elegir
tu talla XL, mide tu busto entre 96-100 cm..." sin mirar el stock. Despues: "Ninguno de los productos que te muestro
tiene la talla XL disponible." y productos (igual en A2-A4, tambien en ingles: "None of the products I'm showing you
has size XL available."). Ninguna respuesta de despues afirma tener stock. B1 sigue con la guia: "Con 90 cm de busto,
tu talla seria M segun nuestra guia...".

**R-47 validado y cerrado.** El push lo hace Yasmani despues del commit de este cierre. Pendiente relacionado:
propuesta B (el prompt de tallas no puede afirmar existencias), con R-19.

### 7.94 R-51: la opcion del lexico de prendas, descartada; propuesta de prompt v4 (06/12) [V]

**Contexto**: R-47 cerrado y subido (`58a4d37` = origin). Siguiente: R-51 (el enrutador LLM manda a la pagina de
politica compras con condicion: "botas con envio gratis tenéis?").

**Opcion de codigo evaluada y descartada** [V, simulacion en el laboratorio sin coste]: "si la ruta final es una
pagina de politica y el mensaje nombra una prenda (lexico generico es/en/fr de 80 palabras, no ajustado a los casos),
ir a productos".
- En el conjunto de R-51 parece perfecta: G3 17 -> 30 de 30, sin cambios en G1, G2 y G4.
- En las 747 consultas grabadas cambiaria 65: **gana 10 y pierde 55**. Las perdidas son preguntas sobre una prenda que
  la clienta YA compro: garantia ("La suela de mis zapatos se despegó a los 70 días, ¿lo cubre la garantía?"),
  devoluciones ("compre unos jeans y no me quedan, como me devuelven el dinero?"), pedidos ("pedi un abrigo la semana
  pasada y todavia no me llega nada") y reposiciones ("la chaqueta azul se agotó, van a reponerla?").
- La diferencia entre "quiero comprar botas con envio gratis" y "mis botas llegaron rotas" no esta en las palabras sino
  en la intencion (comprar frente a algo ya comprado). Eso lo distingue un modelo de lenguaje, no una lista.
- El conjunto de R-51 no tenia ningun control post-compra con prenda: por eso la opcion parecia perfecta en el.
  El proximo conjunto independiente lo debe incluir.

**Catalogo de la tienda** (Shopify, lectura 06/12): 37 tipos de producto (VESTIDOS LARGOS/MIDIS/CORTOS, CHAQUETAS,
ZAPATOS, CARTERAS, FALDAS, PANTALONES...) y 3045 productos. Las clientas piden tambien cosas que la tienda no tiene
(botas, zapatillas, abrigos): un lexico sacado solo del catalogo cubriria aun menos.

**Propuesta: prompt v4 del enrutador** (pendiente [Y]). Mismo procedimiento que v2 y v3: solo cambia UNA definicion,
la de `product_search`; las demas etiquetas, el orden y la plantilla no cambian. Texto propuesto:
"The customer wants to find, browse or buy products, including 'do you have X (in size/color Y)?', outfit or styling
advice, gift ideas, and product requests with conditions such as size, color, price, occasion, fast delivery, free
shipping, delivery to a country or by a date, or free returns or exchanges (the store adds its policy to the
products). Not a question about a store policy alone, and not a question about an item the customer already bought
or ordered."
Fuera de alcance de este cambio: G-g3_es_02 ("busco un abrigo de invierno que tenga envio gratis a domicilio") la
decide una regla segura de envios (0,80) y no llega al enrutador; se mide aparte (1 de 30).

### 7.95 R-51: prompt v4 y criterios aprobados; medicion preparada (06/12) [V]

**Decisiones [Y 06/12]**: texto de v4 (7.94) y criterios:
- (a) compras con condicion (G3 del conjunto de R-51): >= 90 % a productos por repeticion (hoy 55,6 %);
- (b) trampas post-compra: ninguna de las 55 preguntas sobre algo ya comprado (garantia, devoluciones, pedidos,
  reposiciones) va a productos en ninguna repeticion;
- (c) resto de las 747 grabadas: como mucho 5 mensajes que aciertan con v3 y fallan con v4, menos que los que pasan a
  acertar, cada uno revisado;
- (d) politica sin compra (G4): no peor que v3.
Si cumple: conjunto independiente NUEVO (Perplexity + Gemini, con trampas post-compra), generado despues de congelar
v4; despues, despliegue.

**Congelado ANTES de medir** (laboratorio):
- Prompt v4 en `r32_m4_llm.py` (`752d2b6a…`): solo `TOPICS_V4["product_search"]`; sha256 del prompt `c4295263…`
  (v3: `8691b753…`).
- `trampas_postcompra_r51.json` (`61834678…`, 55 mensajes: las perdidas del lexico de 7.94).
- `puntuar_r51_v4.py` (`70c38cef…`): ruta final con las funciones REALES de produccion (T5p + R-47 A); probado
  pasando las etiquetas de v3 como si fueran v4: 0 cambios en todo (como debe).
- Los 9 conjuntos de las 747 grabadas, comprobados: cubren exactamente las 747 consultas con etiqueta de v3.

**Paquete** (`r51_v4_06122026\pkg`, 13 ficheros comprobados en el equipo): `r51_1_llm_v4.ps1` (`d3299c00…`), 866
mensajes x 2 repeticiones = 1732 llamadas (~0,35 USD). Probado con OpenRouter simulado.

### 7.96 R-51: resultado del prompt v4 y propuesta de v5 (06/12) [V]

**Medicion** (`r51_v4_llm.jsonl` `fa12a1a4…`, 1732 llamadas, 0 errores, 3 invalidas, p50 813 ms, 0,39 USD).
Puntuacion con `puntuar_r51_v4.py` congelado:

| Criterio | v3 (hoy) | v4 | Veredicto |
|---|---|---|---|
| (a) G3 compras con condicion a productos, >= 90 % | 100/180 (55,6 %) | 47/60 (78,3 %) | **No cumple** |
| (b) 55 trampas post-compra: ninguna a productos | — | 0 de 55 | Cumple |
| (c) resto de las 747: <= 5 pasan a fallar y menos que las que pasan a acertar | — | 0 pasan a fallar, 12 pasan a acertar | Cumple |
| (d) G4 politica sin compra, no peor | 168/180 (93,3 %) | 56/60 (93,3 %) | Cumple |

- Ganancias de (c): compras con envio gratis ("tenis con envio gratis", "je veux des baskets avec livraison
  gratuite"), compras con material ("vous avez des t-shirts en coton bio ?", "got any stain-resistant trousers?"),
  "¿hay stock de las botas negras en 39?", "Mi paquete debía llegar ayer y no ha llegado" (a pedidos) y una de garantia.
  Ninguna perdida en las 747.
- Lo que v4 no arregla en G3 (7 de 30 mensajes): las condiciones de **cambio o devolucion** ("algun conjunto de lino
  que pueda cambiar de talla sin costo si me queda chico?", "any swimsuits I can exchange for another size if they
  dont fit?", "sac a main remboursable sous 30 jours ?") siguen yendo a devoluciones; "des baskets livrables en
  Belgique ?" y "vous avez des bottes avec livraison gratuite ?" (1 de 2) a envios; "quiero comprar un bolso de piel
  pero con entrega en 24h en Madrid, es posible?" a envios (nivel aceptable); "busco un abrigo de invierno que tenga
  envio gratis a domicilio" no llega al enrutador (regla segura, fuera de alcance, anotado antes de medir).
- 3 respuestas invalidas: el modelo contesto `product_warranty` (no es una etiqueta) a "¿Cuánto cobran por reparar un
  zapato?"; con una etiqueta invalida se mantiene la ruta de hoy.

**Decision necesaria [Y]**: (a) no se cumple y el criterio no se cambia. Propuesta: una iteracion v5 sobre el mismo
conjunto de desarrollo (747 + 119), con los mismos criterios, y despues la validacion con un conjunto independiente
nuevo. v5 solo cambia otra vez la definicion de `product_search`: las condiciones de devolucion/cambio/reembolso y de
entrega a un pais se expresan como "se puede devolver/cambiar/reembolsar" (no solo "gratis"), y se anaden dos
ejemplos de compra y dos de politica sola con prendas y frases que NO estan en ningun conjunto (comprobado):
"a belt that ships for free", "a skirt I can exchange if it does not fit"; "what is your return window?",
"how much does shipping to Canada cost?".

### 7.97 R-51: prompt v5 aprobado y medicion preparada (07/12) [V]

**Decision [Y 07/12]**: seguir con v5 con el texto propuesto en 7.96 y los mismos criterios (a)-(d).

**Congelado ANTES de medir**:
- `r32_m4_llm.py` (`122baf81…`): `TOPICS_V5["product_search"]` con la condicion como posibilidad ("products that
  ship for free, can be delivered to a country or by a date, or can be returned, refunded or exchanged") y 4 ejemplos
  inventados ("a belt that ships for free", "a skirt I can exchange if it does not fit"; "what is your return
  window?", "how much does shipping to Canada cost?"), comprobados ausentes de todos los conjuntos. Prompt v5 sha256
  `3f256746…`; comprobado que el resto del prompt es identico a v4.
- `puntuar_r51_v5.py` (`a96430f9…`): el de v4 con la version del prompt como parametro (mismos criterios y calculo);
  probado con las etiquetas de v3: 0 cambios.

**Paquete** (`r51_v5_07122026\pkg`, 13 ficheros comprobados en el equipo): `r51_2_llm_v5.ps1` (`4957b014…`), 866
mensajes x 2 = 1732 llamadas (~0,40 USD). Probado con OpenRouter simulado.

### 7.98 R-51: v5 cumple los cuatro criterios en desarrollo; v5 congelado (07/12) [V]

**Medicion** (`r51_v5_llm.jsonl` `976dc543…`, 1732 llamadas, 0 errores, 1 invalida, p50 806 ms, 0,43 USD).
Puntuacion con `puntuar_r51_v5.py` congelado:

| Criterio | v3 (hoy) | v4 | v5 | Veredicto v5 |
|---|---|---|---|---|
| (a) G3 compras con condicion a productos, >= 90 % | 55,6 % | 78,3 % | **91,7 %** (55/60) | Cumple |
| (b) 55 trampas post-compra: ninguna a productos | — | 0 | **0** | Cumple |
| (c) resto de las 747: <= 5 pasan a fallar y < las que pasan a acertar | — | 0 / 12 | **1 / 13** | Cumple |
| (d) G4 politica sin compra, no peor | 93,3 % | 93,3 % | **93,3 %** | Cumple |

- La perdida de (c): "is the grey hoodie available in L?" pasa a `product_availability` (pagina de reposiciones).
  Con v3 ya era inestable (1 de 2 repeticiones en `product_availability`, 7.88); con v5, 2 de 2. Revisada: es una
  pregunta de stock que ahora va a la pagina de reposiciones en vez de a productos. No da un dato falso, pero la
  clienta no ve las sudaderas. Se anota para el conjunto independiente (grupo de controles).
- Ganancias nuevas frente a v4: "I'm looking for a dress I can return if it doesn't fit", "a dress I can return if
  it doesnt fit", "un bikini livré avant samedi", "looking for a waterproof jacket I can machine wash".
- G3 sin productos con v5 (3 de 30): "busco un abrigo de invierno que tenga envio gratis a domicilio" (regla segura,
  fuera de alcance), "des baskets livrables en Belgique ?" (1 de 2) y "sac a main remboursable sous 30 jours ?".
- La respuesta invalida: otra vez `product_warranty` para "Combien facturez-vous pour réparer une chaussure ?"
  (se mantiene la ruta de hoy).

**v5 congelado**: prompt sha256 `3f256746…` (`r32_m4_llm.py` `122baf81…`). Desde aqui no se cambia. Siguiente:
validacion con un conjunto independiente NUEVO (Perplexity + Gemini), generado ahora, con trampas post-compra, y
criterios fijados antes de medir.

### 7.99 R-51: conjunto independiente de validacion y criterios (07/12) [V]

**Criterios de validacion [Y 07/12]** (fijados antes de medir; v3 y v5 sobre el conjunto nuevo, 2 repeticiones cada
uno, para tener la linea base del mismo dia):
- (a) H1 compra con condicion: >= 90 % de las respuestas a productos con v5;
- (b) H2 post-compra con prenda: mensajes que van a productos con v5 no mas que con v3, y como mucho 2, cada uno
  revisado;
- (c) H3 politica sin producto y (d) H4 busqueda sin condicion: no peor que v3.

**Conjunto** (Gemini `49b76892…`, Perplexity `da19efad…`): limpieza mecanica con `limpiar_conjunto_r51v.py`, con
las reglas de R-47 y una nueva anunciada antes de revisar el contenido: se descartan los mensajes que copian un ejemplo
del texto de generacion. Descartados 2 (P-H2-es-1 "mis botas llegaron con la suela despegada, q hago?" y P-H4-es-1
"tienen la sudadera gris en L?"). Quedan **118** (H1 30, H2 29, H3 30, H4 29): `r51_validacion_v0_sin_revisar.json`
`43edf055…`. Etiquetas pendientes de la revision de Yasmani (`revision_etiquetas_r51v.md`).

**Congelado antes de medir**: `puntuar_r51_validacion.py` (`8823f542…`, funciones reales de produccion; probado con
datos sinteticos). **Paquete** (`r51_validacion_07122026\pkg`, 8 ficheros comprobados en el equipo):
`r51v_1_enrutado.ps1` (detector en el venv) y `r51v_2_llm.ps1` (v3 y v5, 472 llamadas, ~0,11 USD). Probado con
OpenRouter simulado.

### 7.100 R-51: validacion de v5 con el conjunto independiente nuevo: NO cumple (07/12) [V]

**Conjunto congelado** tras la revision de Yasmani [Y 07/12]: `r51_validacion_v1.json` (`55a03cab…`, mismos textos que
v0). Dos niveles (ideal `product_search`, aceptable la pagina) en 11 mensajes de H1 que terminan preguntando si es
posible (8 con `policy_shipping`, 3 con `policy_return`) y en P-H4-en-5 "is the straw tote bag back in stock"
(aceptable `product_availability`). Los criterios no cambian ((a) cuenta solo productos).

**Grabacion** (Windows, 07/12): detector `r51_validacion_enrutado.jsonl` (`a4fe8cb0…`); v3 (`345528c0…`) y v5
(`a28348f6…`), 236 llamadas cada uno, 0 errores, 0 invalidas.

| Criterio | v3 (hoy) | v5 | Veredicto |
|---|---|---|---|
| (a) H1 compra con condicion a productos, >= 90 % | 30/60 (50,0 %) | 45/60 (75,0 %) | **No cumple** |
| (b) H2 post-compra a productos: v5 <= v3 y <= 2 | 4 mensajes | 4 mensajes (los mismos) | **No cumple** tal como esta escrito (v5 = v3; el "<= 2" no) |
| (c) H3 politica sin producto, no peor | 60/60 | 60/60 | Cumple |
| (d) H4 busqueda sin condicion, no peor | 56/58 (96,6 %) | 54/58 (93,1 %) | **No cumple** |

- (a) En desarrollo v5 dio 91,7 %; con mensajes nuevos, 75,0 %. Las condiciones de **envio** (gratis, a un pais, antes
  de una fecha) ya funcionan: 16 mensajes pasan a productos ("busco un vestido midi satinado pa una boda pero necesito
  q llegue antes del viernes a valencia", "Bonjour, je cherche des baskets blanches avec livraison gratuite"). Las de
  **devolucion, reembolso o cambio** formuladas como pregunta siguen yendo a devoluciones ("want to buy a silk slip
  dress for prom, if it doesnt suit me can i return it for a full refund?", "pulls en cachemire retour gratuit stp").
  **Sobreajuste**: la mejora del conjunto de desarrollo no se traslada entera a mensajes nuevos.
- (b) Los 4 mensajes van a productos con v3 y con v5 porque el DETECTOR los manda alli y con T5p el enrutador no se
  consulta en la ruta de productos; el enrutador los etiqueta bien. No es de v5: es **R-54** (nuevo). Error mio, por
  tercera vez (R-41 (a), R-47 (b)): el "<= 2" era un umbral absoluto sobre algo que v5 no controla.
- (d) Regresion real de v5: "vous avez encore le sweat gris oversize en taille L?" pasa de productos (v3, 2/2) a la
  pagina de reposiciones (v5, 2/2). Es el mismo efecto que "is the grey hoodie available in L?" en desarrollo:
  v5 empuja las preguntas de stock con "encore / still / back" hacia `product_availability`.

**Conclusion**: v5 no se despliega (incumple (a) y (d), que si controla). R-51 sigue abierto. Retocar el prompt otra
vez sobre este conjunto lo contaminaria; las condiciones de devolucion formuladas como pregunta son ambiguas por
naturaleza para una sola etiqueta. Alternativa a estudiar [H]: separar la decision en dos preguntas (¿que pagina? y
¿quiere ademas comprar productos?), y en ese caso responder con productos + el parrafo de R-41.

### 7.101 R-54: diseno con los datos grabados (07/12) [V, simulacion sin coste]

**Orden [Y 07/12]**: R-54 antes que el rediseno de R-51 y el extractor v2.

**Datos**: 984 mensajes con detector grabado en Windows y etiqueta del enrutador (747 grabados + 119 del conjunto de
R-51 + 118 de su validacion); 261 van hoy a la ruta de productos. Ruta final calculada con las funciones reales de
produccion (`simular_r54.py`).

**Opcion directa: consultar al enrutador en la ruta de productos y obedecerle siempre** (como en las demas rutas):
- con v3 (produccion): gana 36, **pierde 33**; las perdidas son compras con condicion que v3 manda a una pagina (las
  de R-51: "busco un vestido q pueda devolver si no me queda bien", "quiero unas zapatillas con envío gratis") y
  compras con condicion de material que manda a materiales ("quiero camisas que no se arruguen", "quiero un abrigo q
  no pique, xq tengo piel sensible"). Descartada.
- con v5: gana 65, pierde 14 (sobre todo las de material). Pero v5 no paso su validacion (7.100). Descartada.

**Opcion asimetrica (propuesta)**: en la ruta de productos, si la decision del detector no es segura (no es regla con
confianza >= 0,8) y su confianza es baja, se consulta al enrutador (v3, el de produccion) y **solo se cambia de ruta si
el enrutador dice una pagina post-compra**; cualquier otra etiqueta deja la busqueda de productos como hoy.

| Variante | Umbral | Consultas extra (de 261) | Gana | Pierde | Post-compra que siguen en productos |
|---|---|---|---|---|---|
| A: pedidos, cambios de pedido, garantia y devoluciones | < 0,60 | 152 (58 %) | 15 | 3 | 0 |
| A | < 0,70 | 223 (85 %) | 18 | 4 | 0 |
| B: sin devoluciones | < 0,60 | 152 (58 %) | 10 | 0 | 1 |
| B | < 0,70 | 223 (85 %) | 12 | 0 | 1 |

- Ganancias de A: "quiero devolver el vestido verde q compre la semana pasada", "ma robe rouge est arrivee dechiree",
  "je voudrais annuler ma commande du jean", "can i cancel the sunglasses from my order", "Se me descosió una costura a
  la semana de comprar un vestido, ¿lo cubre la garantía?", "dress is too small, can i send it back? never worn".
- Perdidas de A (3 con < 0,60): compras con condicion de devolucion ("busco un vestido q pueda devolver si no me queda
  bien", "je cherche une robe que je peux retourner si elle ne me va pas", "any sandals with free returns?"): pasan de
  productos + parrafo de R-41 (ideal) a la pagina de devoluciones (aceptable). No dan ningun dato falso.
- B no pierde nada pero deja en productos "quiero devolver el vestido verde q compre la semana pasada".
- **Coste**: la consulta al enrutador va en serie antes de la busqueda (FASE 1.5): ~0,8 s mas en cada consulta extra.
  Hacerla en paralelo con la busqueda evitaria el coste, pero toca el flujo principal del handler (mas riesgo).

**Pendiente [Y]**: variante (A o B), umbral, aceptar el coste en serie o no, y criterios. Despues: conjunto
independiente nuevo centrado en post-compra (el de la validacion de R-51 ya se ha usado para disenar).

### 7.102 R-54: revision del diseno, implementacion congelada y criterios a revisar (07/12) [V]

**Peticion [Y 07/12]**: reflexionar si la solucion es optima y mantenible antes de construir; si lo es, continuar
(variante A, umbral < 0,60, consulta en serie con interruptor).

**Revision contra el codigo real** (`llm_intent_router.py` y el handler, HEAD `58a4d37`):
- **El umbral 0,60 no es arbitrario** [V]: las 152 consultas son TRANSACTIONAL; 91 tienen exactamente 0,50 (el valor
  por defecto de las reglas cuando ninguna coincide: "sin pruebas"), 49 son MiniLM y 12 sklearn entre 0,50 y 0,60.
- **Defecto latente que la simulacion no podia ver** [V]: despues del enrutador, el handler solo entra en la rama
  informativa con `confidence >= umbral` (0,70 para INFORMATIONAL de reglas). Un mensaje de la ruta de productos puede
  estar por debajo; cambiarle solo la intencion dejaria el cambio sin efecto, en silencio. En los 984 mensajes no
  ocurre (todas las consultas tienen umbral 0,50 y confianza >= 0,50), pero el codigo no debe depender de eso: al
  cambiar, la confianza sube hasta el umbral (la original queda en `reasoning`). Comprobado con una mutacion: sin esa
  linea fallan 2 pruebas, una del handler de extremo a extremo.
- **Puerta aparte, no se toca la regla (2)**: `should_check_product_route` + `apply_post_purchase_decision` son nuevas;
  `should_route_with_llm` y `apply_router_decision` no cambian (las pruebas de R-38 y R-47 siguen igual). Las dos
  puertas son excluyentes (prueba): un mensaje nunca se consulta dos veces.
- **Fallo = productos, como hoy**: error, tiempo agotado (3 s) o corte abierto (compartido con T5p) no cambian la ruta.
- **Contar en produccion**: linea propia `intent_llm_router_post_purchase applied=yes|no label=... route=...`; la
  metrica `route=topic` cuenta tambien paginas no aplicadas (p. ej. policy_shipping). Las consultas de R-54 se
  distinguen en `intent_llm_router ... before=products` (sin R-54, T5p nunca consulta esa ruta).
- **No es optimo en latencia**: ~0,8 s mas en ~58 % de las busquedas de productos (medido en los grabados). Se acepta
  por ahora (tienda sin trafico); la consulta en paralelo con la busqueda queda como mejora si (d) lo pide.
- **Acoplamiento**: R-54 depende de como etiqueta el prompt v3 las preguntas post-compra. Cualquier cambio del prompt
  del enrutador (rediseno de R-51) debe volver a medir el conjunto de R-54, que pasa a ser de regresion.
- **Alternativas descartadas**: lexico multilingue de post-compra en el detector (leccion del lexico de R-51: la misma
  palabra significa lo contrario en una compra); reentrenar MiniLM (impacto en todas las rutas, mas dificil de
  validar). Los logs de R-54 (`applied=yes`) daran ejemplos reales para arreglar el detector en origen mas adelante.

**Hallazgo que afecta al criterio (b) y a la eleccion A/B** [V]: de las 8 consultas que el enrutador etiqueta
policy_return, A acierta 5 preguntas de devolucion ("Do I have to pay shipping to return something?", "dress is too
small, can i send it back? never worn", "ou trouver l'etiquette de retour stp", "quiero devolver el vestido verde q
compre...", "Does processing a return take 5-7 business days?") y pierde 3 compras con condicion de devolucion. Entre
las compras consultadas con condicion de devolucion o cambio, cambian 3 de 6 (50 %), no "3 de 152". Un conjunto con
muchas compras de ese tipo haria fallar "como maximo el 5 %" aunque el cambio sea bueno: es otra vez un umbral sobre
lo que el enrutador no sabe separar (R-51). Las perdidas de A van a la pagina de devoluciones (nivel aceptable, sin
datos falsos); las de B dejan preguntas de devolucion con una lista de productos (el filtro de reglas de R-41 no las
detecta; el clasificador LLM de R-41 no se ha medido con ellas). Recomendacion: se mantiene A.

**Implementacion congelada** (laboratorio `r54/code`, copia de HEAD `58a4d37`):

| Archivo | sha256 | Contenido |
|---|---|---|
| `src/api/core/llm_intent_router.py` | `854d7c21...` | `POST_PURCHASE_TOPICS`, `PRODUCT_ROUTE_CHECK_CONFIDENCE = 0.60`, `check_post_purchase_enabled()` (env `INTENT_ROUTER_CHECK_POST_PURCHASE`, apagado por defecto), `should_check_product_route`, `apply_post_purchase_decision`, rama nueva en `route_with_llm` |
| `tests/unit/test_r54_post_purchase_router.py` | `002a674e...` | 62 pruebas (interruptor, puerta, aplicacion asimetrica, subida de confianza, fallos, corte, log sin texto, handler de extremo a extremo, R-38/R-47 sin cambios) |

- Pruebas: 206/206 (R-54 + R-47 + R-38 + R-32).
- Paridad con la simulacion (`r54/paridad_r54.py`, funciones reales sobre los 984): 152 consultas, 0 diferencias,
  gana 15, pierde 3, 0 post-compra consultadas en productos.
- `env-vars.yaml` (`INTENT_ROUTER_CHECK_POST_PURCHASE: "true"`) va en el paquete de despliegue.

**Pendiente [Y]**: aprobar la reformulacion de (a) y (b) (ver respuesta del 07/12) y confirmar A con el dato 5/3;
despues, conjunto independiente nuevo centrado en post-compra (prompt entregado el 07/12).

### 7.103 R-54: conjunto independiente congelado, puntuador y paquete de medicion (07/12) [V]

**Decisiones [Y 07/12]**: variante A confirmada con el dato 5/3 (7.102); criterios (a) y (b) reformulados con su
denominador; propuestas A-E de la revision de etiquetas aprobadas.

**Criterios fijados antes de medir** (por repeticion; "consultado" = `should_check_product_route` del codigo congelado):
- (a) Preguntas post-compra consultadas cuyo IDEAL es una pagina post-compra (PC y PP): >= 90 % de las respuestas a
  una pagina aceptable y ninguna a una pagina equivocada (esto ultimo en todas las preguntas consultadas de PC y PP).
- (b1) Compras con condicion post-compra consultadas (CD): solo pueden cambiar a la pagina del tema de su condicion;
  la proporcion que cambia se registra sin umbral (grabados: 3 de 6).
- (b2) Compras sin condicion consultadas (CA y CN): como mucho el 5 % de las respuestas cambia de ruta.
- (c) No consultados: misma ruta que hoy. (d) Latencia: en produccion al desplegar.

**Conjunto** (Gemini 120 + Perplexity 120, prompt del 07/12 con grupos PC, CD, CA, PP, CN):
- Limpieza mecanica (`limpiar_conjunto_r54.py`): reglas de R-51 + "ya visto" incluye el conjunto de validacion de R-51
  + regla NUEVA de casi-copias (Jaccard de palabras >= 0,60). Descartados 2: G-PP_EN_03 (0,67 con "how long does
  standard shipping take") y P-PP_EN_04 (0,62 con G-PP_EN_04). v0: 238 mensajes.
- Revision [Y] (`revision_etiquetas_r54.md` `f148059c...`): (A) quitar 3 casi-copias por debajo del umbral que repiten
  detalles del laboratorio (P-PC_ES_01, P-PC_EN_01, P-PP_EN_01; las dos primeras eran ejemplos de diseno de R-54);
  (B) plazos de entrega -> policy_shipping (convencion de todos los conjuntos anteriores), con account_orders aceptable
  en P-PP_ES_03 y P-PP_EN_03; (C) 48 compras CD con dos niveles (aceptable: policy_return para devolver o cambiar,
  policy_warranty para garantia); (D) P-PC_ES_06 con policy_return aceptable.
- **v1 congelado**: `r54_conjunto_v1.json` `1005da34...`, 235 mensajes (PC 94, CD 48, CA 48, PP 21, CN 24).

**Puntuador** `r54/puntuar_r54.py` `4f242800...`: funciones REALES del codigo congelado. Probado con datos
inventados: con etiquetas al azar falla (a), (b1) y (b2); con un enrutador perfecto cumple todo. **Esta segunda prueba
encontro un fallo del puntuador antes de medir**: (a) contaba las dos preguntas de plazos con account_orders como
aceptable, que con un enrutador perfecto ("policy_shipping") se quedan en productos y fallaban. Corregido: (a) solo
cuenta preguntas cuyo ideal es una pagina post-compra.

**Paquete** (`r54_validacion_07122026\pkg`, sha256 verificados en el equipo): `r54v_1_enrutado.ps1` `9f15391d...`
(detector de hoy, sin LLM), `r54v_2_llm.ps1` `965e63a5...` (prompt v3 `8691b753...`, 470 llamadas, ~0,11 USD),
`r32_enrutado_local.ps1` `5bfe488a...` (solo cambia la carpeta de evidencia), `r32_enrutado.py` `16daf427...`,
`r32_m4_llm.py` `122baf81...`. Probado con pwsh 7 (comprobacion de sha256) y el grabador LLM contra el OpenRouter
falso: 470 llamadas, 235 mensajes.

### 7.104 R-54: resultado de la validacion independiente - CUMPLE (07/12) [V]

**Ejecucion [Y 07/12, 23:22-23:25]**: `r54v_1_enrutado.ps1` (sha256 de los 7 ficheros del detector OK, versiones de
produccion, umbral 0,7 desde get_settings) y `r54v_2_llm.ps1` (prompt v3 `8691b753...`, 470 llamadas, 0 errores,
2 invalidas, p50 1 169 ms, p95 2 275 ms, 0,10 USD). Grabaciones: `r54_validacion_enrutado.jsonl` `f5b8991b...` (235),
`r54_validacion_v3_llm.jsonl` `5faaec61...` (470). Puntuador congelado `4f242800...`; salida `r54/grab/puntuacion_r54.txt`.

**Consultados** (hoy en productos, no seguros, confianza < 0,60): 51 de 235; son 51 de los 77 que hoy van a
productos (66 %; en los grabados 58 %). Por grupo: PC 10 de 94, PP 0 de 21, CD 16 de 48, CA 19 de 48, CN 6 de 24.

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (a) post-compra consultadas a pagina aceptable | 20 de 20 respuestas (100 %); 0 a pagina equivocada | >= 90 %; 0 | CUMPLE |
| (b1) compras con condicion: solo a la pagina de su tema | cambian 20 de 32 respuestas (62,5 %, 10 de 16 mensajes, las dos repeticiones iguales); 0 fuera de su tema | 0 fuera | CUMPLE |
| (b2) compras sin condicion que cambian | 0 de 50 respuestas | <= 5 % | CUMPLE |
| (c) no consultados con ruta distinta de hoy | 0 | 0 | CUMPLE |
| (d) latencia | en produccion | | pendiente |

- **Lo que arregla (PC, 10 mensajes, 20 de 20 respuestas)**: "need a refund on the loafers pls...", "la robe portefeuille
  ... je voudrais la renvoyer", "the sole of my hiking boots is coming off...", "le suivi indique livre ... jai rien
  recu", "zapatillas blancas en 38 ... pueden cambiarmelas antes de q salgan?". 8 de 10 con 0,50 (sin pruebas).
- **Lo que cuesta (CD, 10 de 16 consultadas)**: compras con condicion de devolucion o cambio pasan de ideal (productos
  + parrafo de R-41) a aceptable (pagina de devoluciones); una con garantia y devolucion va a garantia en una repeticion.
  Ninguna a una pagina de otro tema. Ideal CD 51 -> 31 de 96 respuestas; aceptable 88 -> 88. Coincide con lo esperado
  en 7.102 (grabados: 3 de 6).
- **Informativo** (respuestas aceptables hoy -> con R-54): PC 157 -> 177 de 188; PP, CA y CN sin cambios.
- **Fuera de alcance**: 3 post-compra siguen en productos sin consultar porque el detector esta mas seguro (0,60-0,78):
  G-PC_ES_10, G-PC_FR_02, G-PC_FR_04. Las 2 etiquetas invalidas (G-CD_ES_06) son de un mensaje no consultado.

**Siguiente**: paquete de despliegue (una sola variable nueva, `INTENT_ROUTER_CHECK_POST_PURCHASE: "true"`), con
sondas y criterios de produccion a aprobar por Yasmani antes de construirlo.

### 7.105 R-54: comprobacion de compra para "devoluciones" (08/12) [V]

**Pregunta [Y 08/12]**: 10 de 16 compras consultadas pierden los productos; antes se hablaba de 3. Respuesta: la
proporcion es la misma (3 de 6 en los grabados, 10 de 16 en un conjunto cargado a proposito con esas compras); el
"pierde 3" de 7.101 no decia sobre que total. Medido con las grabaciones (respuestas, 2 por mensaje): A arregla 20
posventa y quita productos a 20 compras; B (sin devoluciones) arregla 14, quita 1 y deja 3 preguntas de devolucion con
productos (no cumpliria (a): 70 %).

**Decision [Y 08/12]**: tercera opcion, una pregunta corta solo cuando el enrutador dice "devoluciones" en la ruta de
productos. **Correccion antes de construir** [V]: la idea inicial "¿ya lo compro?" fallaba con preguntas generales que
A ya acertaba en los grabados ("Does processing a return take 5-7 business days?", "Do I have to pay shipping to return
something?", "ou trouver l'etiquette de retour stp"): no hay nada comprado y deben ir a la pagina. La pregunta correcta
es la inversa: **"¿quiere ver o comprar productos ahora?"** (shopping / not_shopping).
- Solo para devoluciones: si el mensaje se queda en productos, R-41 anade el parrafo de devoluciones (su clasificador
  detecta la condicion en el 98,4 % de las compras con condicion, 7.83). R-41 no cubre la garantia: la garantia no se
  comprueba (cambia de pagina como en A).
- Solo un "not_shopping" explicito cambia de ruta; "shopping", invalid, fallo o corte abierto -> productos (como hoy).
- Prompt propio, separado del enrutador (el v3 `8691b753...` no cambia); mismo cliente, limite de tiempo y corte.
- Log: `intent_llm_router_shopping result=...` y `shopping=` en la linea `intent_llm_router_post_purchase`.

**Codigo congelado** (laboratorio `r54/code`): `llm_intent_router.py` `1accee95...` (prompt `b8e96399...`),
`test_r54_post_purchase_router.py` `bd24184f...` (93 pruebas; 237 con R-47, R-38 y R-32). Mutacion: si la ruta cambia
sin mirar la respuesta, fallan 7 pruebas (una de extremo a extremo).

**Desarrollo** (`r54/dev`): `r54b_desarrollo.json` `1c05361a...`, 182 mensajes ya vistos que el enrutador manda a
devoluciones o que hablan de devolver, cambiar o reembolsar (747: 68, R-51 desarrollo 20, R-51 validacion 32,
validacion R-54 62); verdad: shopping si el ideal es product_search (65), si no not_shopping (117).
Criterios fijados antes de medir (puntuador `puntuar_r54b_desarrollo.py` `6112fcd9...`, por repeticion):
- (D1) clasificador: >= 95 % de not_shopping en posventa/politica y >= 95 % de shopping en compras;
- (D2) donde actua (consultados con v3 = devoluciones; 16 + 25 respuestas): posventa a devoluciones >= 90 % (A: 100 %)
  y compras en productos >= 90 % (A: 0 %);
- (D3) R-41 detecta "returns" en >= 90 % de las compras que se quedan en productos.
Puntuador probado con datos inventados: perfectos cumplen todo, al azar fallan los tres.
Paquete `r54b_desarrollo_08122026\pkg` (sha256 verificados en el equipo): `r54b_1_desarrollo.ps1` `f9612066...`,
`r54b_compra_llm.py` `55349bad...` (comprueba el sha256 del prompt; R-41 se importa del repo y se comprueba el suyo,
`5d93951e...`). Probado de principio a fin con pwsh 7, gcloud falso y OpenRouter falso (364 + 364 llamadas, no
sobrescribe, para si el paquete cambia). Si (D1)-(D3) cumplen: conjunto independiente nuevo para la validacion.

### 7.106 R-54: comprobacion de compra en desarrollo - CUMPLE (08/12) [V]

**Ejecucion [Y 08/12, 10:54-10:56]**: `r54b_1_desarrollo.ps1`; compra 364 llamadas, 0 errores, 0 invalidas, p50 796 ms,
p95 1 115 ms, 0,03 USD; R-41 364 llamadas, 0 errores, p50 983 ms, 0,12 USD. Grabaciones `r54b_desarrollo_compra.jsonl`
`a7693a04...` y `r54b_desarrollo_r41.jsonl` `b0b577cb...`; puntuacion `r54/dev/grab/puntuacion_r54b_desarrollo.txt`.

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (D1) posventa/politica -> not_shopping | 228 de 234 (97,4 %) | >= 95 % | CUMPLE |
| (D1) compras -> shopping | 128 de 130 (98,5 %) | >= 95 % | CUMPLE |
| (D2) posventa que pasan a devoluciones (donde actua) | 16 de 16 (100 %; A: 100 %) | >= 90 % | CUMPLE |
| (D2) compras que se quedan en productos (donde actua) | 25 de 25 (100 %; A: 0 %) | >= 90 % | CUMPLE |
| (D3) compras que se quedan, con parrafo de devoluciones de R-41 | 25 de 25 (100 %) | >= 90 % | CUMPLE |

Los 4 errores de (D1) (2 respuestas cada uno): tres nunca llegan a la comprobacion porque el enrutador no dice
devoluciones ("quelle taille dois-je prendre", dos de cambio de direccion -> account_modifications); el cuarto, "sac a
main remboursable sous 30 jours ?", iria a la pagina de devoluciones (aceptable, igual que con A).
Es desarrollo (mensajes ya vistos, 41 respuestas donde actua): falta la validacion con un conjunto independiente nuevo.

### 7.107 R-54 con comprobacion de compra: conjunto independiente congelado y paquete de validacion (08/12) [V]

**Criterios aprobados [Y 08/12]** (por repeticion; "consultado" = `should_check_product_route` del codigo congelado):
- (a) Posventa consultada con ideal posventa (DV, DP, PO): >= 90 % a pagina aceptable y ninguna a pagina equivocada.
- (b1) Compras con condicion consultadas (CR sin las ambiguas): >= 90 % se quedan en productos; ninguna a otra pagina
  que no sea devoluciones; R-41 detecta "returns" en >= 90 % de las que se quedan.
- (b2) Compras sin condicion consultadas (CN): <= 5 % cambian. (c) No consultados: misma ruta. (d) En produccion.
- Informativos: MX (mixtos) y CR ambiguas; resultados por generador (la comprobacion usa gpt-4.1-mini y un tercio del
  conjunto lo escribio ChatGPT).

**Conjunto** (prompt del 08/12; Perplexity 120, ChatGPT 120, Gemini 201):
- Limpieza mecanica (`r54c/conjunto/limpiar_conjunto_r54c.py`), reglas fijadas antes de decidir: formato de ChatGPT
  ("\" al final de linea, "&#x20;") y de Gemini (idioma del id) sin tocar textos; tope a Gemini (27 DV y 14 DP por
  idioma en vez de 9 y 7: se conservan los primeros en su orden; 75 descartes); en PO sin tope (un tope por posicion
  quitaba todos los de garantia); "ya visto" incluye R-54 v1 y el desarrollo r54b; casi-copias >= 0,60 (6 descartes:
  4 de Perplexity repiten preguntas generales ya vistas, 2 de Gemini se parecen a ChatGPT); texto con su propio id.
  v0: 360 mensajes (`ced869c8...`).
- Revision [Y] (`revision_etiquetas_r54c.md` `2bdf6277...`): (A) ninguna casi-copia entre 0,45 y 0,60 se quita;
  (B) 16 devoluciones de algo roto o defectuoso con policy_warranty aceptable; (C) 5 de articulo o talla equivocada
  con account_orders aceptable; (D) CR con policy_return aceptable (3 con product_sizing tambien); (E) 9 CR ambiguas
  (no dicen que quieran comprar; casi todas de ChatGPT) informativas, con las dos etiquetas validas; (F) MX
  informativos con las dos etiquetas validas.
- **v1 congelado**: `r54c_conjunto_v1.json` `6e68e8a3...`, 360 mensajes (DV 81, DP 57, CR 108, MX 36, PO 42, CN 36).

**Puntuador** `r54c/puntuar_r54c.py` `e2c06505...` (funciones reales del codigo congelado `1accee95...`; la
comprobacion grabada de la misma repeticion decide). Probado: enrutador y comprobacion perfectos cumplen todo (b1:
106 de 106 frente a 51 de 106 sin la comprobacion); al azar fallan (a), (b1) y (b2).

**Paquete** `r54c_validacion_08122026\pkg` (10 ficheros, sha256 verificados en el equipo): `r54c_1_enrutado.ps1`
`b0a78eb2...` (detector de hoy), `r54c_2_llm.ps1` `fb45e27e...` (enrutador v3, 720 llamadas), `r54c_3_compra.ps1`
`8efa9ee7...` (comprobacion de compra y R-41, 720 + 720), `r32_enrutado_local.ps1` `d6d6fd6f...` (solo cambia la
carpeta). Probado con pwsh 7 y los falsos: 720 x 3 llamadas.

### 7.108 R-54 con comprobacion de compra: validacion independiente - NO CUMPLE (b1) (08/12) [V]

**Ejecucion [Y 08/12, 15:45-16:03]**: detector 360 (sha256 de los 7 ficheros OK); enrutador v3 720 llamadas, 0 errores,
0 invalidas, 0,15 USD; comprobacion de compra 720, 0 errores, 0 invalidas, p50 787 ms, 0,06 USD; R-41 720, 0 errores,
0,24 USD. Grabaciones (`r54c/grab`): enrutado `747c8ae7...`, v3 `0d6f0fe5...`, compra `af250146...`, R-41 `cc184967...`.
Puntuador congelado `e2c06505...`; salida `puntuacion_r54c.txt`.

**Consultados**: 56 de 360 (56 de los 82 que hoy van a productos): DV 9, DP 4, PO 3, CR 21, MX 3, CN 16. La
comprobacion de compra se haria en 53 respuestas (27 mensajes).

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (a) posventa consultada a pagina aceptable | 32 de 32; 0 a pagina equivocada | >= 90 %; 0 | CUMPLE |
| (b1) compras con condicion que se quedan en productos | 33 de 42 (78,6 %; sin la comprobacion 12 de 42) | >= 90 % | NO CUMPLE |
| (b1) a otra pagina que no sea devoluciones | 9 (5 mensajes) | 0 | NO CUMPLE |
| (b1) R-41 con "returns" en las que se quedan | 33 de 33 | >= 90 % | CUMPLE |
| (b2) compras sin condicion que cambian | 0 de 32 | <= 5 % | CUMPLE |
| (c) no consultados con ruta distinta | 0 | 0 | CUMPLE |

**Causa** [V]: los 9 fallos son compras con condicion de CAMBIO de talla o ajuste ("I wanna get the ankle boots but
might need a half size up, can I swap sizes later?", "need a tuxedo jacket for a wedding, is exchange possible if the
fit is off", "je voudrais prendre un jean flare bleu, ya moyen de changer de taille facilement?", "tailleur pantalon...
echange possible si la coupe ne va pas?", "je vise une jupe longue en satin, je peux l echanger si la longueur est pas
bonne?"). El enrutador v3 las etiqueta account_modifications ("cambiar un pedido"), no devoluciones; la comprobacion
solo se hace para devoluciones, asi que R-54 las manda a la pagina de cambios de pedido. La comprobacion grabada dice
"shopping" en las 9 y R-41 detecta "returns" en las 9: con la comprobacion tambien en account_modifications se habrian
quedado en productos con el parrafo de devoluciones. Esto es un analisis a posteriori, no una validacion.

**La comprobacion en si** (todo el conjunto, por repeticion): DV not_shopping 160 de 162; DP 109 de 114; CR shopping
207 de 216; CN 72 de 72; PO cambios de pedido not_shopping 28 de 32 (fallan "can i change the size on my raincoat order
from S to M before it ships?" y "Can you change the colour of the knitted vest... before it gets sent out?": el prompt
habla de devoluciones, no de pedidos ya hechos). Donde actua: 26 de 26 posventa not_shopping y 21 de 21 compras shopping.

**Fuera de alcance**: 9 de 81 DV siguen en productos sin consultar porque el detector esta mas seguro (0,53 solo en
uno; el resto 0,62-0,83), p. ej. "jle garde pas ce manteau, il me fait trop gros, remboursement stp" (0,83). Candidato
a mejora del detector (no de R-54).

**Pendiente [Y]**: decidir el siguiente paso (respuesta del 08/12). Este conjunto ya esta visto: pasa a desarrollo.

### 7.109 Decision tras 7.108 y balance del trabajo 05/12-08/12 (08/12) [Y] [V]

**Decision [Y 08/12]**: ampliar la comprobacion de compra a "cambios de pedido" (`account_modifications`) y ajustar su
prompt para que "cambiar o cancelar un pedido ya hecho" sea not_shopping. Medir en desarrollo con lo ya visto (R-54 v1,
r54b, r54c) y validar con un conjunto nuevo pequeno centrado en "cambiar" (compras con cambio de talla frente a cambios
reales de pedido).

**Balance** (observaciones de Claude a peticion de Yasmani):
- **En produccion y validado**: R-41 (productos + parrafo de la politica: 36/36 sondas, +29 ms) y R-47 A (la pagina de
  tallas ya no afirma stock; tallas + stock van a productos con la frase de R-40: 4/4, 3/3, 4/4; +617 ms solo en las
  consultadas). Revision `00357-ffr`.
- **Descartado con datos**: R-51 v4/v5 (91,7 % en desarrollo, 75 % en validacion independiente: sobreajuste). Evito
  desplegar una regresion.
- **En curso**: R-54. El diseno asimetrico arregla todas las preguntas posventa consultadas (20/20 en 7.104, 32/32 en
  7.108) sin tocar compras normales (0 cambios en ambas). La comprobacion de compra sube las compras con condicion que
  se quedan en productos de 12 a 33 de 42; falta cerrar la puerta de "cambios de pedido".
- **Direccion**: se mantiene. Cada paso es pequeno, medible, con interruptor y sin datos falsos (principio de Yasmani).
  Riesgos a vigilar: (1) latencia acumulada en la ruta de productos (enrutador ~0,8 s + comprobacion ~0,8 s en las
  consultadas, en serie); (2) complejidad creciente (detector -> enrutador -> comprobacion -> R-41); (3) coste de cada
  ronda de validacion (medio dia por conjunto independiente).
- **Gaps**: (a) la causa raiz esta en el detector (R-55): R-54 es un parche encima; (b) los cambios del DCT desde
  `58a4d37` (7.94-7.109) solo estan en disco, sin commit: van en el proximo paquete; (c) todo se mide con conjuntos
  sinteticos: sin trafico real, la frecuencia de cada caso es una hipotesis; (d) R-54 depende del prompt v3 del
  enrutador: los tres conjuntos de R-54 son ya de regresion para cualquier cambio de ese prompt.
- **Recomendaciones**: (1) terminar R-54 (este paso) y desplegarlo con las sondas y (e1)-(e5) propuestos en 7.104,
  ampliados a cambios de pedido; (2) commit del DCT en ese mismo paquete; (3) despues, evaluar R-55 con los logs de
  R-54; (4) seguir el orden acordado: extractor de fichas v2, pequenos (R-52, R-53), y R-49 + R-40c al final;
  (5) medir la latencia real en produccion antes de decidir si hace falta la version en paralelo.

### 7.110 R-54: comprobacion de compra v2 (devoluciones + cambios de pedido) - codigo y desarrollo (08/12) [V]

**Cambio** (laboratorio `r54/code`): `SHOPPING_CHECK_TOPICS = {policy_return, account_modifications}`; prompt de la
comprobacion v2 (`d7e12cd4...`, el v1 era `b8e96399...`): menciona cambiar o cancelar un pedido; "shopping" incluye
cambiar talla o color antes de comprar; "not_shopping" incluye cambiar o cancelar un pedido ya hecho (talla, color,
direccion, articulos). El prompt v3 del enrutador no cambia (`8691b753...`). Garantia y pedidos siguen sin comprobacion.
- `llm_intent_router.py` `8d58fc11...`; `test_r54_post_purchase_router.py` `9ad2c198...` (97 pruebas; 241 con R-47,
  R-38 y R-32). Mutacion: sin account_modifications en la lista fallan 4 pruebas.

**Desarrollo** (`r54d/dev`): `r54d_desarrollo.json` `3d784659...`, 569 mensajes ya vistos (747: 105, R-51 desarrollo
32, R-51 validacion 42, R-54 v1 98, r54c 292) que el enrutador v3 manda a devoluciones o a cambios de pedido, o que
hablan de devolver, cambiar, cancelar o reembolsar; cada uno con su decision grabada del detector y sus etiquetas v3.
Verdad: shopping si product_search es aceptable (172), si no not_shopping (352); 45 informativos (mixtos y compras
ambiguas de r54c).
Criterios fijados antes de medir (`puntuar_r54d_desarrollo.py` `11db01d5...`, por repeticion):
- (D1) >= 95 % not_shopping en posventa/politica, >= 95 % en los cambios reales de pedido y >= 95 % shopping en compras;
- (D2) donde actua (consultados con v3 = devoluciones o cambios de pedido; 58 + 55 respuestas): >= 90 % posventa a su
  pagina y >= 90 % compras en productos;
- (D3) R-41 detecta "returns" en >= 90 % de las compras que se quedan.
Puntuador probado: perfectos cumplen todo; al azar fallan los tres.
Paquete `r54d_desarrollo_08122026\pkg` (sha256 verificados en el equipo): `r54d_1_desarrollo.ps1` `3025b863...`,
`r54d_compra_llm.py` `2ce3a3f4...` (prompt v2 copiado del codigo y comprobado por sha256). Probado con pwsh 7 y los
falsos (1 138 + 1 138 llamadas). Si cumple: conjunto independiente nuevo pequeno centrado en "cambiar".

### 7.111 R-54: comprobacion de compra v2 en desarrollo - CUMPLE (09/12) [V]

**Ejecucion [Y 09/12, 01:03-01:15]**: `r54d_1_desarrollo.ps1`; compra v2 1 138 llamadas, 0 errores, 0 invalidas, p50
886 ms, p95 4 005 ms, 0,11 USD; R-41 1 138, 0 errores, p50 960 ms, p95 4 516 ms, 0,37 USD. Grabaciones
(`r54d/dev/grab`): `r54d_desarrollo_compra.jsonl` `996a7121...`, `r54d_desarrollo_r41.jsonl` `2eb396e2...`.

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (D1) posventa/politica -> not_shopping | 698 de 704 (99,1 %) | >= 95 % | CUMPLE |
| (D1) cambios reales de pedido -> not_shopping | 174 de 174 (100 %; v1: 28 de 32 en r54c) | >= 95 % | CUMPLE |
| (D1) compras -> shopping | 338 de 344 (98,3 %) | >= 95 % | CUMPLE |
| (D2) posventa que cambian a su pagina (donde actua) | 58 de 58 | >= 90 % | CUMPLE |
| (D2) compras que se quedan en productos (donde actua) | 55 de 55 | >= 90 % | CUMPLE |
| (D3) R-41 con "returns" en las que se quedan | 55 de 55 | >= 90 % | CUMPLE |

- Errores de (D1), ninguno donde actua: "quelle taille dois-je prendre" (no es de devoluciones); tres compras cortas
  sin verbo de compra ("sac a main remboursable sous 30 jours ?", "pulls en cachemire retour gratuit stp", "pour offrir
  : un foulard en laine, cest echangeable apres noel?") -> not_shopping (irian a devoluciones: aceptable); dos
  devoluciones de algo ya recibido con "swap/exchange for a half size up" -> shopping en una repeticion cada una (se
  quedarian en productos); una pregunta general "se puede cambiar directamente de talla o hay q devolver y comprar de
  nuevo?" -> shopping. **Observacion**: la v2 confunde a veces "cambiar de talla" de algo ya recibido con cambiar antes
  de comprar; a vigilar en la validacion.
- **Informativo** (no es validacion, r54c ya visto): con las etiquetas v2, el puntuador de r54c da (a) 32/32, (b1) 42 de
  42 en productos (antes 33), 0 a otra pagina, R-41 42/42, (b2) 0/32, (c) 0: los 5 fallos de 7.108 desaparecen.
- **Latencia**: p95 de ~4 s en esta ejecucion (01:00, ~2 300 llamadas seguidas; en 7.106 el p95 fue 1,1 s). Es el
  proveedor, no el codigo; se medira en produccion con (e5).

**Siguiente**: conjunto independiente nuevo centrado en "cambiar" (prompt entregado el 09/12).

### 7.112 R-54 v2: conjunto independiente "cambiar" congelado y paquete de validacion (09/12) [V]

**Conjunto** (prompt del 09/12: CT compra con cambio antes de comprar, CP cambio o cancelacion de un pedido hecho, CV
cambio de algo ya recibido, CG pregunta general sobre cambios, CN compra normal; Perplexity, ChatGPT y Gemini, 120 cada
uno, todos respetaron los numeros: el prompt pedia "Respeta exactamente el numero de mensajes de cada grupo"):
- Limpieza mecanica (`r54e/conjunto/limpiar_conjunto_r54e.py`, reglas de r54c con grupos nuevos y tope por grupo para
  los tres; "ya visto" incluye r54c y los desarrollos r54b y r54d): 1 descarte, P-CN_FR_01 (0,75 con un mensaje de
  Perplexity de r54c). Formato de ChatGPT arreglado otra vez sin tocar textos. v0: 359 (`5e829ccf...`).
- Revision [Y 09/12] (`revision_etiquetas_r54e.md` `5b4f7dca...`): (A) CT con policy_return aceptable (P-CT_EN_05
  tambien product_sizing); (B) 3 CP que preguntan si ya salio con account_orders aceptable; (C) 3 de cancelar y pedir el
  dinero con policy_return aceptable; (D) 2 ambiguos informativos ("do u let people cancel after payment goes through?
  asking before i buy lol"; "No me convence el corte de la chaqueta bomber. La puedo cambiar por el modelo corto?").
- **v1 congelado**: `r54e_conjunto_v1.json` `c90f42e6...`, 359 mensajes (CT 108, CP 90, CV 90, CG 36, CN 35).

**Puntuador** `r54e/puntuar_r54e.py` `0a30271e...` (adaptado del de r54c; comprueba que el codigo tiene la lista
{devoluciones, cambios de pedido} y el prompt v2 `d7e12cd4...`). Criterios de 7.111: (a) CP, CV y CG; (b1) CT; (b2) CN;
(c). Probado: perfectos cumplen todo (b1: 106 de 106 frente a 0 de 106 sin la comprobacion); al azar fallan (a), (b1) y
(b2).

**Paquete** `r54e_validacion_09122026\pkg` (10 ficheros, sha256 verificados en el equipo): `r54e_1_enrutado.ps1`
`0dd2fb69...`, `r54e_2_llm.ps1` `b246dc4a...` (enrutador v3, 718 llamadas), `r54e_3_compra.ps1` `536ddbf0...`
(comprobacion v2 con `r54d_compra_llm.py` `2ce3a3f4...` y R-41, 718 + 718), `r32_enrutado_local.ps1` `6dc5ce34...`.
Probado con pwsh 7 y los falsos.

### 7.113 R-54 v2: validacion "cambiar" - NO CUMPLE (a); la causa es el enrutador, no la comprobacion (09/12) [V]

**Ejecucion [Y 09/12, 12:22-12:33]**: detector 359 (sha256 OK); enrutador v3 718, 0 errores, 1 invalida, 0,15 USD;
comprobacion v2 718, 0 errores, 0 invalidas, p50 939 ms, p95 3 929 ms, 0,07 USD; R-41 718, 0 errores, 0,24 USD.
Grabaciones (`r54e/grab`): enrutado `f3f50e8d...`, v3 `39e3fc04...`, compra `8bdda6fd...`, R-41 `39228cd2...`.
Puntuador `0a30271e...`; salida `puntuacion_r54e.txt`. Consultados: 63 de 359 (CT 24, CP 13, CV 8, CG 3, CN 15).

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (a) posventa consultada a pagina aceptable | 29 de 46 (63 %) | >= 90 % | NO CUMPLE |
| (a) a pagina equivocada | 13 (7 mensajes) | 0 | NO CUMPLE |
| (b1) compras con cambio que se quedan en productos | 48 de 48 (sin la comprobacion: 6 de 48) | >= 90 % | CUMPLE |
| (b1) a otra pagina / R-41 con "returns" | 0 / 48 de 48 | 0 / >= 90 % | CUMPLE |
| (b2) compras normales que cambian | 0 de 30 | <= 5 % | CUMPLE |
| (c) no consultados con ruta distinta | 0 | 0 | CUMPLE |

**La comprobacion v2 acierta todo donde actua** [V]: CT 42 de 42 "shopping"; CP 24 de 24, CV 14 de 14 y CG 4 de 4
"not_shopping".

**Causa de (a)** [V]: los 13 errores son cambios de algo YA RECIBIDO ("my ballet flats pinch my toes, could i get the
next size up instead?", "Le sac seau est arrive en orange, mais je le voudrais plutot en noir. C'est possible de faire
un echange ?") que el enrutador v3 etiqueta "cambios de pedido" (account_modifications) en vez de devoluciones:
R-54 los manda a la pagina de cambios de pedido. Sin la comprobacion (variante A) el resultado es identico (29 de 46,
13 equivocadas): **el error ya estaba en R-54 desde 7.101**; los conjuntos anteriores casi no tenian este caso. En TODO
el grupo CV (no solo consultados), el enrutador v3 dice account_modifications en 130 de 180 respuestas (72 %) y
policy_return en 39. Los otros 4 fallos (2 mensajes) son del enrutador diciendo product_search (se quedan en productos).
No se ha comprobado que dice la pagina de cambios de pedido (no hay copia en el laboratorio) [H: podria remitir a
devoluciones si el pedido ya llego].

**Fuera de alcance**: 10 posventa acaban en productos sin pasar por R-54: 8 porque el detector va a productos con
confianza 0,60-0,73 (R-55) y 2 (P-CP_FR_09, P-CV_FR_06) porque el detector los manda a una pagina de ayuda
(disponibilidad, tallas; 0,54) y el enrutador de T5p, ya en produccion, responde product_search [V].

**Pendiente [Y]**: decidir el siguiente paso (respuesta del 09/12). Este conjunto ya esta visto: pasa a desarrollo.

### 7.114 R-54: que dicen las paginas de Shopify y decision de la opcion 1 (09/12) [V] [Y]

**Comprobacion en Shopify** (Admin API, lectura, 09/12; a peticion de Yasmani):
- "Cancelaciones y Modificaciones de Pedidos" (`cancelaciones-y-modificaciones-de-pedidos`, actualizada 26/11/2026):
  empieza por los plazos para modificar o cancelar (antes de 2 horas gratis; despues, escribir a orders@...), y dice
  **"Pedido ya enviado: no es posible modificarlo ni cancelarlo, pero puedes devolverlo (ver Politica de Devoluciones)"**
  y, al final, "Si el pedido ya fue enviado: Sigue la Politica de Devoluciones: ... 30 dias, etiqueta prepagada,
  reembolso 5-7 dias habiles".
- "¿Como devolver un producto?" (`como-devolver-un-producto`): los 4 pasos de devolucion (30 dias, numero de orden,
  empaque original, etiqueta prepagada), 5-7 dias habiles, reembolso al metodo original.
- **Consecuencia**: las 13 respuestas "a pagina equivocada" de 7.113 NO dan datos falsos: la pagina de cambios de
  pedido remite a devoluciones con los mismos pasos. Es una respuesta menos directa (lo relevante esta al final), no una
  incorrecta. El resultado (a) de 7.113 no cambia: los criterios se fijaron antes de medir.
- **Hueco nuevo (R-57)**: ninguna de las dos paginas dice si hay CAMBIOS directos (de talla o color); solo devoluciones
  con reembolso. A "¿lo puedo cambiar por una M?" la respuesta honesta hoy es "la politica no indica cambios directos;
  puedes devolverlo en 30 dias".

**Decision [Y 09/12]**: opcion 1, la pregunta de "momento" con tres respuestas (antes de comprar / pedido hecho sin
recibir / ya recibido o pregunta general) en lugar de la binaria. Con la comprobacion de Shopify, su valor es una
respuesta mas directa, no evitar datos falsos.

### 7.115 R-54: pregunta de MOMENTO - codigo y desarrollo (09/12) [V]

**Cambio** (laboratorio `r54/code`): la comprobacion binaria (shopping / not_shopping) se sustituye por una pregunta de
momento con tres respuestas, cuando el enrutador dice devoluciones o cambios de pedido en la ruta de productos:
`shopping` -> productos (R-41 anade el parrafo); `order_change` -> `account_modifications`; `return_exchange` ->
`policy_return`; invalid, fallo o corte abierto -> productos. La pagina la decide el momento, no la etiqueta del
enrutador (que confunde "cambiar algo ya recibido" con "cambiar un pedido", R-56). Sigue siendo UNA llamada.
- Prompt `59fd5c66...` (describe el momento: aun no ha comprado / pedido hecho que no ha llegado / ya tiene el articulo
  o pregunta general). El prompt v3 del enrutador no cambia (`8691b753...`).
- Log: `intent_llm_router_moment result=...`; la linea `intent_llm_router_post_purchase` lleva `moment=` y `page=`.
- `llm_intent_router.py` `79c7cb93...`; `test_r54_post_purchase_router.py` `69d53eb0...` (102 pruebas; 246 con R-47,
  R-38 y R-32). Mutacion: si la pagina sale de la etiqueta del enrutador en vez del momento, fallan 4 pruebas (una de
  extremo a extremo).

**Desarrollo** (`r54f/dev`): `r54f_desarrollo.json` `331033e6...`, 928 mensajes ya vistos (r54d 569 + r54e 359), cada
uno con su decision grabada del detector, 2 etiquetas v3 y 2 respuestas de R-41: solo hay que grabar la pregunta de
momento. Verdad: 315 compras ("shopping"); 190 cambios de pedido ("order_change"); 348 devoluciones o cambios de algo
recibido ("return_exchange"); 4 con ambas paginas aceptables; 71 sin verdad de momento (garantia, pedidos, mixtos,
ambiguos).
Criterios fijados antes de medir (`puntuar_r54f_desarrollo.py` `925bfcea...`, por repeticion):
- (D1) >= 95 % en cada clase: compras -> shopping; cambios de pedido -> order_change; devoluciones -> return_exchange;
- (D2) donde actua (consultados con v3 = devoluciones o cambios de pedido; 100 respuestas posventa + 97 de compras):
  >= 90 % posventa a pagina aceptable, 0 a pagina equivocada (sin la pregunta: 87 y 13), >= 90 % compras en productos;
- (D3) R-41 con "returns" en >= 90 % de las compras que se quedan.
Puntuador probado: perfectos cumplen todo; al azar fallan (D1) y (D2).
Paquete `r54f_desarrollo_09122026\pkg`: `r54f_1_desarrollo.ps1` `df9f29b5...`, `r54f_momento_llm.py` `cd13c2ae...`
(prompt copiado del codigo y comprobado por sha256), 1 856 llamadas. Probado con pwsh 7 y los falsos.

### 7.116 R-54: pregunta de momento v1 en desarrollo - NO CUMPLE (D1); prompt v2 (09/12) [V]

**Ejecucion [Y 09/12, 13:12-13:17]**: `r54f_1_desarrollo.ps1`; 1 856 llamadas, 0 errores, 0 invalidas, p50 899 ms,
p95 1 385 ms, 0,20 USD. Grabacion `r54f_desarrollo_momento.jsonl` `0975c3f1...`; puntuacion
`r54f/dev/grab/puntuacion_r54f_desarrollo.txt`.

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (D1) compras -> shopping | 626 de 630 (99,4 %) | >= 95 % | CUMPLE |
| (D1) cambios de pedido -> order_change | 380 de 380 (100 %) | >= 95 % | CUMPLE |
| (D1) devoluciones -> return_exchange | 653 de 696 (93,8 %) | >= 95 % | NO CUMPLE |
| (D2) posventa a pagina aceptable / equivocada | 96 de 100 (sin la pregunta 87) / 0 (sin la pregunta 13) | >= 90 % / 0 | CUMPLE |
| (D2) compras en productos | 97 de 97 (sin la pregunta 0) | >= 90 % | CUMPLE |
| (D3) R-41 con "returns" | 97 de 97 | >= 90 % | CUMPLE |

**Causa de (D1)** [V]: de los 23 mensajes de devoluciones que fallan, 20 son preguntas generales de politica ("what's
your return policy?", "can i return sale items or are they final sale?", "Are swimwear bottoms excluded from your
return policy?") -> "shopping". El prompt v1 definia shopping como "the customer has not bought yet": una pregunta
general tampoco tiene nada comprado. La comprobacion binaria v2 no tenia este problema (definia shopping como buscar o
querer comprar algo). Los otros 3 son devoluciones sin "recibi" ("that red cardigan is more orange tbh, dont want it").

**Prompt v2 de la pregunta de momento** (`09943715...`, codigo `7c88656a...`, pruebas `25c12f6c...`, 246/246):
shopping exige buscar o querer comprar algo concreto ahora ("they name or describe what they want"); return_exchange
incluye explicitamente las preguntas generales de politica (plazos, costes, etiquetas, articulos excluidos o rebajados)
sin buscar productos. Mismos 928 mensajes y mismos criterios (puntuador `puntuar_r54f_desarrollo_v2.py` `4ebfbf2e...`,
solo cambia el sha256 del prompt que comprueba). Paquete `r54f_desarrollo_09122026\pkg_v2`:
`r54f_2_desarrollo_v2.ps1` `bb639d22...`, `r54f_momento_llm_v2.py` `42d2e228...`; escribe
`r54f_desarrollo_v2_momento.jsonl` (no toca la grabacion del v1). Probado con pwsh 7 y los falsos.
Nota: es la segunda medicion sobre el mismo desarrollo; el riesgo de ajustarse a el lo cubre la validacion
independiente posterior (leccion de R-51).

### 7.117 R-54: pregunta de momento v2 en desarrollo - CUMPLE (09/12) [V]

**Ejecucion [Y 09/12, 13:42-13:47]**: `r54f_2_desarrollo_v2.ps1`; 1 856 llamadas, 0 errores, 0 invalidas, p50 916 ms,
p95 1 200 ms, 0,22 USD. Grabacion `r54f_desarrollo_v2_momento.jsonl` `ef59133d...`; puntuacion
`r54f/dev/grab/puntuacion_r54f_desarrollo_v2.txt`.

| Criterio | v1 (7.116) | v2 | Umbral | |
|---|---|---|---|---|
| (D1) compras -> shopping | 626 de 630 | 620 de 630 (98,4 %) | >= 95 % | CUMPLE |
| (D1) cambios de pedido -> order_change | 380 de 380 | 380 de 380 (100 %) | >= 95 % | CUMPLE |
| (D1) devoluciones -> return_exchange | 653 de 696 | 692 de 696 (99,4 %) | >= 95 % | CUMPLE |
| (D2) posventa a pagina aceptable / equivocada | 96 de 100 / 0 | 100 de 100 / 0 (sin la pregunta 87 / 13) | >= 90 % / 0 | CUMPLE |
| (D2) compras en productos | 97 de 97 | 97 de 97 (sin la pregunta 0) | >= 90 % | CUMPLE |
| (D3) R-41 con "returns" | 97 de 97 | 97 de 97 | >= 90 % | CUMPLE |

- Las 20 preguntas generales de politica que fallaban en v1 aciertan.
- Errores que quedan (ninguno donde actua): compras cortas o condicionales sin verbo de compra -> return_exchange ("sac a
  main remboursable sous 30 jours ?", "Si le pantalon palazzo ne tombe pas bien sur moi, je pourrai le renvoyer sans
  frais ?", "Est-ce que je pourrais echanger les escarpins contre une autre pointure si je me trompe ?"): irian a la
  pagina de devoluciones (aceptable); una compra "after purchase? I haven't decided" -> order_change; dos devoluciones
  sin "recibi" ("that red cardigan is more orange tbh, dont want it", "polo rosa: en la foto se veia mas fuerte") ->
  order_change. **A vigilar en la validacion**: compras cortas sin verbo y cambios de algo recibido sin decirlo.

**Siguiente**: conjunto independiente nuevo (prompt entregado el 09/12) con grupos CC, PE, YR, PG y CN, centrado en
esos puntos debiles.

### 7.118 R-54: conjunto independiente r54g - limpieza mecanica (09/12) [V]

**Generadores [Y 09/12]**: Perplexity, ChatGPT y Gemini con el prompt de 7.117 (CC 36, PE 24, YR 30, PG 18, CN 12).
Crudos en `/home/claude/lab/r54g/conjunto/*_crudo.txt` (Perplexity `d64db6c1...`, ChatGPT `75544d8c...`, Gemini
`58111a1f...`).

**Reglas anunciadas antes de decidir** (`limpiar_conjunto_r54g.py`): las de r54e con los grupos nuevos; "ya visto"
incluye los 928 mensajes del desarrollo r54f; tope en PG por idioma y etiqueta (4 policy_return + 2
account_modifications) porque ChatGPT mando 18 PG por idioma y Gemini 5+1.

**Resultado**: 347 conservados (Perplexity 116, ChatGPT 117, Gemini 114); 39 descartados por tope y 10 casi copias de lo
visto (plazos de devolucion, ya presentes en r54f). Por grupo: CC 108 (57 cortas sin verbo), PE 71, YR 90, PG 42 (29
devoluciones + 13 pedidos), CN 36. Version v0 `507bf658...`; propuestas de etiquetas en
`revision_etiquetas_r54g.md` (dos niveles en CC, garantia aceptable en 4 defectos, devoluciones aceptable en 3
"cancelar y reembolsar", pedidos aceptable en 1, 3 informativos).

**Criterio nuevo (b1-c)** (R-58), aprobado antes de medir [Y 09/12]: compras con condicion CORTAS consultadas (nota del
generador con corta/short/court): al menos el 90 % de las respuestas se queda en productos.

**Congelado [Y 09/12: propuestas A-F aprobadas]**: `r54g_conjunto_v1.json` `7f73ad06...` (347 mensajes; CC con nivel 2
policy_return y marca `corta` en 57; garantia aceptable en 4 defectos; devoluciones aceptable en 3 "cancelar y
reembolsar"; pedidos aceptable en 1; 3 informativos). Puntuador `puntuar_r54g.py` `97f9c768...`: criterios (a), (b1),
(b1-c), (b2) y (c) de 7.117-7.118; importa el codigo congelado y comprueba su sha256 (`7c88656a`) y la del prompt de
momento (`09943715`). Probado con un enrutador perfecto (CUMPLE todo), uno malo (NO CUMPLE a, b1, b1-c, b2) y uno al
azar.

**Paquete** `r54g_validacion_09122026\pkg` (sha256 comprobadas en el equipo): `r54g_1_enrutado.ps1` `c602a1b9...`
(detector de hoy), `r54g_2_llm.ps1` `cc36536c...` (enrutador v3, 694 llamadas), `r54g_3_momento.ps1` `52edf2f7...`
(pregunta de momento v2 con `r54f_momento_llm_v2.py` `42d2e228...` + R-41, 1 388 llamadas). Probado con pwsh 7, gcloud
y OpenRouter falsos: la clave solo vive en el proceso y se borra; no sobrescribe evidencia.


### 7.119 R-54: validacion r54g de la pregunta de momento v2 - NO CUMPLE (a) (09/12) [V]

**Ejecucion [Y 09/12, 15:39-15:48]**: tres pasos sin errores; 0 invalidas en el enrutador v3, en la pregunta de momento y
en R-41 (694 llamadas cada uno, 0,46 USD). Grabaciones: enrutado `8edd92b8...`, v3 `a0ebc43f...`, momento `f9c54407...`,
R-41 `b34fd297...`; puntuacion `r54g/grab/puntuacion_r54g.txt`.

**Incidencia del paquete**: `r32_enrutado_local.ps1` (reutilizado sin cambios, sha `6dc5ce34`) lleva fija la carpeta de
evidencia de r54e: el paso 1 escribio `r54g_validacion_enrutado*.{jsonl,txt}` en `r54e_validacion_09122026`. No piso
nada (nombres distintos; los ficheros r54e conservan sus sha). Copiado a `r54g_validacion_09122026` (copia identica,
`cmp`). La prueba con pwsh se paraba antes de esa linea (falta la unidad C:), por eso no se vio.

| Criterio | Resultado | Umbral | |
|---|---|---|---|
| (a) posventa consultada a pagina aceptable / equivocada | 30 de 34 respuestas (88,2 %) / 2 | >= 90 % / 0 | **NO CUMPLE** |
| (b1) compras con condicion en productos / a otra pagina / R-41 | 20 de 22 (90,9 %) / 0 / 20 de 20 | >= 90 % / 0 / >= 90 % | CUMPLE |
| (b1-c) compras cortas en productos | 4 de 4 (2 mensajes consultados de 57) | >= 90 % | CUMPLE |
| (b2) compras normales que cambian | 0 de 12 | <= 5 % | CUMPLE |
| (c) no consultados con ruta distinta | 0 | 0 | CUMPLE |

Solo se consultan 34 de 347 mensajes (17 posventa): el detector manda casi todo a la base de conocimiento con confianza.

- **Pagina equivocada (2 respuestas, 1 mensaje)**: G-PE_FR_07 "jai achete une combinaison pantalon tantot et je prefere
  la remplacer par un autre article, c est encore possible?" (etiqueta PE, pedido sin llegar): el enrutador acierta
  (account_modifications) y la pregunta de momento dice return_exchange -> pagina de devoluciones. No dice si llego;
  las pistas de "aun no llego" son "tantot" (hace un rato) y "c est encore possible". La pagina de devoluciones no
  explica el plazo de 2 h para modificar.
- **No aceptable sin ser equivocada (2 respuestas)**: P-YR_EN_07 "the burgundy turtleneck is more of a brown tbh, can i
  get it in the black instead": el enrutador dice product_search; la pregunta de momento no actua.
- **Sin la pregunta de momento** (misma grabacion): (a) 26 de 34 y **6** respuestas a pagina equivocada (3 articulos ya
  recibidos -> cambios de pedido, R-56); (b1) 4 de 22. La pregunta reduce las paginas equivocadas de 6 a 2 y sube (b1)
  de 4 a 20, pero no llega al 0 exigido.

**R-58 medido [V]**: de las 57 compras cortas solo 2 se consultan (R-54 casi no las toca). Hoy, sus 114 respuestas
finales (detector + enrutador T5p) van: 84 a devoluciones, **18 a cambios de pedido (pagina equivocada)** y solo 12 a
productos. Las 51 compras largas: 77 a devoluciones, 18 a productos, 5 a cambios de pedido. El problema de R-58 esta
sobre todo ANTES de R-54: el detector las manda con confianza a la base de conocimiento, o el enrutador T5p las
etiqueta como devoluciones o cambios de pedido en la ruta de la base de conocimiento, donde ni la pregunta de momento ni
R-41 actuan (mismo mecanismo que R-51).

**Decision pendiente [Y]**: R-54 no se despliega con este resultado.

### 7.120 R-54 + R-58: decision y continuacion en un DCT nuevo (09/12) [Y]

**Decision [Y 09/12 15:57]**: opcion 2 de 7.119, hacer la misma pregunta de momento tambien en la ruta de la base de
conocimiento cuando el enrutador dice devoluciones o cambios de pedido (shopping -> productos con R-41).

**Continua en** `DCT_Pregunta_Momento_Ambas_Rutas_09122026.md` (misma carpeta): diseno, medicion en desarrollo sobre
r54f + r54g sin llamadas nuevas (compras cortas de r54g en productos 12 -> 82 de 114; paginas equivocadas que quita /
crea: r54f 284 / 0, r54g 68 / 2), criterios propuestos y prompt del conjunto independiente.

### 7.121 R-54 + R-58 desplegados y validados en produccion (10/12) [V] [Y]

Revision `retail-recommender-00358-2th` (antes `00357-ffr`), commits `c5966c3` y `882073c`. Validacion: (e1)-(e4)
CUMPLE; (e5) NO CUMPLE por R3 "botas marrones con envio gratis y devolucion gratis" en la pagina de envios en 1 de 3
rondas. Los logs prueban que lo decidio el enrutador de siempre (R-51, preexistente), no el codigo nuevo.
**Decision [Y 10/12 10:26]**: opcion A, se mantiene `00358-2th`, se registra el (e5) NO CUMPLE con su causa y sube la
prioridad de R-51. Detalle en `DCT_Pregunta_Momento_Ambas_Rutas_09122026.md` (23.2-23.3).

### 7.122 R-51 (envios): pregunta de compra cuando el enrutador dice envios - validada (10-11/12) [V] [Y]

Continua en `DCT_Pregunta_Compra_Envios_10122026.md`. Con R-54 + R-58 desplegados, R-51 eran dos problemas: el de
devoluciones lo cubre la pregunta de momento; el de envios no. Rama nueva, con pregunta propia (`fbba07ab`) y su
interruptor: solo "compra" pasa a productos. Desarrollo 6/6; validacion independiente r51f (350 mensajes) 7/7: el
enrutador manda hoy a envios el 77 % de las compras con condicion de envio (162 de 210 respuestas); el cambio pasa 152
a productos y no crea ninguna pagina equivocada. Registrado R-59 (recogida en tienda). Despliegue aprobado [Y 11/12].
Desplegado en `retail-recommender-00359-qtd` (11/12 02:31): (e1)-(e5) CUMPLE. Quedan anotados: destinos que la
politica no lista, prendas que no hay en el catalogo y monedas mezcladas (CLP y USD).

## 8. Lecciones

- **Un respaldo que pasa a principal necesita la evaluacion del principal**: GPT-4o-mini se eligio como respaldo
  "suficientemente bueno" para ~5 % del trafico; tras apagar LFM responde el 100 % y nadie midio lo que importa
  ahora (apego al documento).
- **Lo que no se registra no se puede auditar**: guardar solo la longitud de una respuesta generada impide saber
  despues que se le dijo al cliente.
- **Un comprobador automatico mide lo que se le ocurrio a quien lo escribio**: este buscaba datos inventados y
  el modelo no invento ninguno; fallaba en otra cosa (conclusiones). Por eso la primera medicion se reviso entera
  a mano: la muestra del 20 % habria dado una imagen falsa de "todo bien".
- **Revisar tambien las respuestas esperadas**: un dato esperado mal escrito (SIZ-C1) habria validado una
  respuesta incorrecta. El conjunto de preguntas es codigo y necesita su propia revision.
- **Un defecto puede esconder otro**: la puerta que no reconoce el frances (R-20) reduce la exposicion a las
  respuestas infieles (R-22). El orden de las correcciones importa.
- **Una instruccion de prompt se generaliza mas alla de su objetivo**: "empieza con un 'No' claro" corrigio las
  premisas aceptadas pero convirtio "no figura" en "no lo ofrecemos"; "si estas en el limite, elige la mayor"
  hizo ver limites donde no los hay. Cada regla nueva se mide en todas las preguntas, no solo en las que motivaron
  la regla.
- **Cuando un prompt distinto no mueve un error (18 de 18), el problema no es la redaccion**: el calculo de tallas
  con varias medidas no es una tarea para el modelo; la solucion es estructural.
- **Repetir la linea base vale lo que cuesta**: 29 infieles en las dos ejecuciones con el prompt de produccion dan
  confianza en que las mejoras de v3 no son ruido de muestreo.
- **Quitar una regla puede devolver un error que ella tapaba**: "empieza con un 'No'" tenia efectos secundarios,
  pero tambien era lo que evitaba "5 horas esta dentro de las 2 horas". Cada cambio se compara con todas las
  versiones anteriores, no solo con la ultima.
- **Pedir que se escriba la comparacion no hace que la comparacion sea correcta**: v4 dejo 0 infieles en las 48
  preguntas y a la vez escribio "40 dias es mas que 60". Sin las preguntas de control de tipo A, v4 habria parecido
  perfecta. Toda regla que empuja hacia "No" necesita preguntas donde lo correcto es "Si".
- **Los ejemplos del prompt no pueden coincidir con las preguntas de control**: un control que comparte numeros con
  el ejemplo mide la copia, no la regla (PAY-C3 con "$90 frente a $100").
- **La linea base tambien varia**: 29 y 24 infieles con el mismo prompt en dias distintos. Solo se comparan
  ejecuciones del mismo dia y no se sacan conclusiones de diferencias de pocas respuestas.
- **Medir un modelo en condiciones de produccion y en condiciones de capacidad separa "no sabe" de "no le
  dejamos"**: LFM2.5-24B-A2B fallo 185 de 189 con 300 tokens y 1 de 189 con 4.000. Sin la segunda medida se
  habria retirado el codigo LFM por una conclusion falsa; sin la primera se habria adoptado con una
  configuracion que envia su razonamiento al cliente.
- **Un limite de tokens pensado para un modelo es una suposicion sobre ese modelo**: los 300 tokens que bastan a
  GPT-4o-mini (mediana 39) cortan o vacian las respuestas de los modelos que razonan (R-25, R-27). Al cambiar de
  modelo hay que revisar limite, tiempo de espera y extraccion de la respuesta, no solo el identificador.
- **PowerShell 5.1: `Start-Transcript` no guarda la salida de los programas nativos** (python.exe). Para guardar la
  salida completa: `& $venvPython script.py ... 2>&1 | Tee-Object -FilePath salida.txt`.
- **Mejor media no es mejor decision**: v3 bajo las inferencias de GPT-4.1-mini de 31 a 21 y a la vez creo los
  unicos 2 infieles que llegarian al cliente. Se decide por el criterio fijado antes (lo que llega al cliente), no
  por el total.
- **"Llegaria al cliente" depende de la puerta**: los 2 infieles de GPT-4.1-mini no llegan hoy solo porque la
  puerta no reconoce el frances. Corregir un componente cambia la exposicion de otro; por eso R-20 lleva una
  medicion previa.
- **Etiquetar con criterios escritos**: cada criterio nuevo se anoto antes de aplicarlo y se reviso contra las
  etiquetas de la criba (p. ej. "ya no aplica" FIEL frente a "no puedes cancelar gratis" INFERENCIA), para que el
  mismo texto reciba la misma etiqueta en todos los modelos.
- **Buscar todos los consumidores antes de afirmar cuantos hay**: el 24/11 se dijo "tres usos" leyendo los
  ficheros ya conocidos; `git grep` del 25/11 encontro un cuarto (busqueda visual). Un recuento se hace con una
  busqueda exhaustiva, no con memoria del codigo.
- **Una comprobacion debe distinguir "no hay nada" de "no pude mirar"**: el 25/11 el recuento de `ERROR` imprimio 0
  porque la consulta habia fallado (PowerShell 5.1 parte los filtros con comillas dobles escapadas). Se comprueba
  `$LASTEXITCODE` y, en `/metrics`, una serie de control que sabemos que existe.
- **Pegar bloques largos en la consola pierde lineas de salida**: dos lineas de las sondas del bloque 3 no se
  vieron en la consola pero si estaban en el fichero de evidencia. Los bloques de despliegue se ejecutan como
  ficheros `.ps1` con `2>&1 | Tee-Object`, y en ASCII (PowerShell 5.1 lee un `.ps1` sin BOM como ANSI).
- **Una sonda repetida puede no recorrer el camino que se quiere medir**: la segunda consulta de producto vino de
  la cache y no paso por el redactor (R-30). Antes y despues se usan consultas nuevas.
- **La bateria de laboratorio mide un tramo; las sondas de produccion miden el camino entero**: el laboratorio daba el
  `sub_intent` de cada pregunta y asi no podia ver que la garantia se enruta a devoluciones o a `unknown` (R-32).
- **Un paso que se para debe parar la cadena**: el 26/11 el script de aplicacion se nego a escribir (fichero
  editado a mano) y la prueba fallo, pero los pasos siguientes se ejecutaron igual y el commit salio sin la prueba.
  Los proximos despliegues iran en un solo script que se detiene en el primer fallo y exige pruebas en verde antes
  del commit.
- **Reutilizar la consulta que ya funciono**: la consulta de logs del 24/11 encontro las lineas pero imprimio solo
  la hora, porque los logs estructurados guardan el texto en `jsonPayload.event`, no en `textPayload` ni
  `jsonPayload.message`. El 16/11 (R-11) ya se habia resuelto asi. Antes de escribir una consulta nueva, buscar
  en los DCT la que ya dio resultado.
- **En un sistema RAG, el enrutado y el contenido se evaluan juntos**: por sub_intent, las 16 preguntas que iban a
  cancelaciones parecian casi bien y el menu de ayuda parecia un fallo inofensivo; leyendo el contenido, las dos rutas
  entregaban plazos o contactos falsos (R-34).
- **Cambiar una pagina multilingue es cambiar todas sus traducciones**: Shopify guarda cada idioma aparte; corregir
  solo el idioma principal deja al cliente en ingles y en frances con el texto viejo.
- **PowerShell 5.1 y filtros de gcloud: "sin espacios, sin comillas" no basta**: un valor con `:` (una hora,
  `timestamp>=2026-11-26T16:17:00Z`) rompe el filtro ("syntax error ... token ':'"). Para limitar por hora se usa
  `--freshness` y se filtra en PowerShell. Y `ConvertFrom-Json` difiere entre 5.1 y 7 (enumeracion del array y
  conversion de fechas): con un bucle explicito el mismo codigo funciona en las dos.
- **Predecir las sondas antes de desplegar convierte la validacion en una prueba**: el laboratorio predijo la ruta de las
  28 sondas antes y despues (28 de 28 en ambas). Una sonda que no coincidiera habria senalado una diferencia entre el
  laboratorio y produccion antes de dar el cambio por bueno, en vez de descubrirla despues.
- **Fijar el criterio antes de medir y respetarlo cuando no favorece**: T5 con v3 acertaba el 97 % y T1 el 82 %, pero el
  criterio escrito antes de medir exigia cero perdidas en un conjunto nunca visto, y T5 perdia 3 compras. Si se cambia el
  criterio despues de ver el resultado, la validacion deja de ser una prueba.
- **Un script de sondas debe saber traducir TODAS las respuestas posibles**: el de M4 heredo del de R-32 (reglas) una
  traduccion con solo dos rutas (pagina o productos) y marco como fallo un saludo correcto. Al anadir un tipo de sonda
  nuevo (aqui, el saludo) hay que comprobar que el script sabe reconocer su respuesta.
- **Los avisos "LF will be replaced by CRLF" de git en Windows**: el repo guarda LF, pero la copia de trabajo puede
  pasar a CRLF la proxima vez que git toque el fichero, y entonces su sha256 cambia aunque el contenido no. Las guardias
  por hash de los scripts deberian comparar el contenido normalizado (`git hash-object`) o aceptar los dos finales.
- **Una regla que falla puede fallar por razones distintas en cada idioma**: "como saco una mancha" (palabra clave que
  falta) y "how do i get a stain out" (verbo de compra demasiado amplio) son la misma pregunta con dos causas. Antes de
  escribir una regla para el sintoma conviene encontrar la causa en cada idioma (R-37).
- **Escribir las pruebas tambien es evaluar**: el riesgo de la opcion b (compras "can I get stain-resistant trousers?"
  -> cuidado) aparecio al escribir sus pruebas, no en la medicion; el segundo conjunto de control lo confirmo (6
  compras perdidas) y cambio la eleccion por el mismo criterio, sin decidir a ojo.
- **La etiqueta de una evaluacion de enrutado mide el camino, no la respuesta**: "¿que tallas tienen del abrigo
  beige?" puede ir al camino "correcto" y aun asi no recibir lo que el cliente espera (un dato). Revisar las etiquetas
  con la pregunta "¿que respuesta esperaria el cliente?" saco a la luz una mejora (R-40) que ninguna medicion de rutas
  habria mostrado.
- **Una variante que "lo arregla casi todo" puede romper lo mas valioso**: T5 gana preguntas pero pierde 19-22
  compras, y en una tienda las compras son el trafico principal. Medir las perdidas por separado de los aciertos, y
  con un limite propio para las compras, impidio que un total mayor (209 frente a 204) ocultara ese dano.
- **Un interruptor por variable de entorno convierte la vuelta atras en configuracion**: con
  `INTENT_ROUTER_TRIGGER`, volver a T1 no exige reconstruir ni desplegar codigo, y el valor por defecto del codigo es
  el conservador. Asi, un despliegue con la configuracion olvidada se comporta como antes, no como el cambio.
- **Simular con la misma funcion que se despliega**: la comprobacion de equivalencia llama a las funciones reales del
  modulo sobre las grabaciones. Si la simulacion y el codigo fueran dos implementaciones distintas, la medicion seria
  de otra cosa.
- **Una comparacion de tiempos antes/despues de un despliegue mezcla el cambio con el arranque de la revision**: las
  sondas que no tocan el codigo cambiado tambien se volvieron mas lentas. Por eso los controles sirven tambien para
  la latencia: si se mueven, la diferencia no es (solo) del cambio, y hay que medir otra vez en caliente.
- **La cache hace mentir a las sondas repetidas**: la segunda y la tercera ronda de las mismas consultas tardan la
  mitad porque las respuestas ya estan guardadas. Para estimar lo que espera un cliente nuevo cuenta la primera
  pasada (y, mejor aun, consultas que nunca se hayan hecho).
- **Escribir en un sistema externo: leer, verificar la correspondencia, guardar el estado previo y comparar al
  escribir**. Los 328 identificadores se generaron por patron, pero se comprobaron uno a uno contra Shopify antes de
  escribir. La escritura comparaba la cantidad actual (`changeFromQuantity`) y llevaba una clave de idempotencia. Un
  identificador mal copiado o un reintento accidental no podia tocar otro producto ni duplicar el stock.
- **Revisar un detector con el habla real del mercado, no solo con el conjunto de prueba**: el conjunto independiente
  no tenia "en 40 lucas" ni "en 35 mil", y el detector las habria tomado por tallas. Pensar en como pregunta un
  cliente chileno por precio encontro el fallo antes de medir; ahora esta en las pruebas.
- **Leer el prompt que de verdad recibe el modelo, no el que uno imagina**: R-40 se diseno pensando que el redactor
  "responde a la pregunta"; generar el prompt real con el motor real para la bateria mostro que la pregunta no esta.
  Antes de evaluar un cambio de prompt, imprimir uno completo.
- **Dar el dato correcto a un LLM no garantiza que lo repita bien**: con la tabla de stock exacta en el prompt,
  gpt-4o-mini dijo cosas falsas en un 5-7 % de las respuestas. Leyo "quedan pocas" como agotada, extendio el estado
  de un producto a otro y dio por disponible una talla inexistente. Cuando el requisito es "0 errores", el dato
  critico no puede depender de que el modelo razone bien sobre una tabla.
- **Revisar a mano tambien lo que el juez marca como falso**: 5 de las 46 marcas eran errores del juez y 2 frases
  eran ambiguas. Sin esa revision, las cifras habrian exagerado los errores en un 15 %.
- **Comparar el prompt nuevo con el de produccion, byte a byte, en todos los casos de la bateria**: confirma que el
  cambio solo toca lo que debe (198/198 identicos con el interruptor apagado). Ademas destapo como trata hoy
  produccion el producto en contexto (cifras de F-05 en la rama de productos), algo que ninguna prueba unitaria
  habria buscado.
- **Un arnes de pruebas con objetos incompletos puede llevar el codigo por una ruta que produccion no usa**: los turnos
  falsos hicieron fallar el constructor del prompt y el motor uso el prompt de emergencia. Usar los tipos reales
  (`ConversationTurn`) en los arneses, y mirar que ruta se ejecuta, no solo el resultado.
- **Que el codigo escriba la frase garantiza que es verdad, no que se entienda bien**: "S, M y L (quedan pocas)" era
  correcto para el codigo (la marca iba con la L) y falso para cualquier lector. Una frase determinista tambien hay que
  evaluarla leyendola como la leeria un cliente. El juez externo lo hizo; las pruebas unitarias no podian, porque
  comprobaban lo que el codigo queria decir.
- **Probar la prueba**: ejecutar la prueba nueva contra la version con el defecto (que falle) y contra la corregida
  (que pase) demuestra que la prueba vigila lo que dice vigilar.
- **Una bateria hereda la forma de la regla que prueba**: los casos de "producto no mostrado" se escribieron con el
  nombre junto a una categoria, que es justo lo que la regla sabia detectar. En produccion la clienta escribio "el midi
  Emma negro" y "el Kika rosado". Al disenar casos negativos, variar tambien la estructura de la frase, no solo los
  nombres.
- **Verdadero no basta: tiene que ser sobre lo que se pregunto**: las 36 frases de produccion eran ciertas, pero 4
  hablaban de otro producto. Un comprobador de veracidad no lo detecta; hace falta comprobar tambien que el sujeto de la
  frase es el de la pregunta.
- **Un arnes de pruebas puede probar otro codigo sin avisar**: un `import` de una utilidad de otra fase cambio el
  `sys.path` y el generador uso el codigo de produccion en lugar del nuevo (0 frases en 144 casos). Lo detecto el
  recuento de la salida, no un error. Comprobar en el propio arnes la ruta del modulo que se esta midiendo.
- **El documento pesa mas que la nota**: si el prompt del sistema dice "responde solo con el documento" y el documento
  habla de agotados y reposiciones, una nota de "no hables de stock" pierde. Antes de anadir una instruccion, mirar
  que dice el resto del contexto que recibe el modelo.
- **En PowerShell, lo que una funcion escribe es lo que devuelve**: una funcion que escribe "copiado y verificado" y
  despues `return $null` devuelve el mensaje, no `$null`. Probar los scripts de despliegue en un repo simulado antes
  de entregarlos encontro este fallo, que habria parado un despliegue correcto.
- **Un fallo atrapado y cacheado dura mas que el fallo**: Shopify limito las peticiones durante unos segundos, pero el
  contexto sin inventario se sirvio 5 minutos. Atrapar un error para no romper la respuesta es correcto; guardar en
  cache el resultado incompleto convierte un fallo puntual en uno prolongado.
- **Una lista de frases aprende el estilo de quien la escribe**: 100 % en lo parecido a mis ejemplos, 67,5 % en lo
  escrito por otros. Para lenguaje libre, una lista sirve como filtro amplio, no como clasificador.
- **Un filtro que contiene a la regla antigua hace segura la reserva**: el filtro amplio incluye todas las frases del
  detector. Si el LLM falla se vuelve a las frases, y si el filtro no se activa las frases tampoco lo harian: el
  sistema nuevo nunca detecta menos que el antiguo por culpa del filtro.
- **Una pagina de politica deja huecos que el LLM rellena**: la pagina dice "etiqueta prepagada" y nada del coste; ante
  "devolucion gratis" el LLM concluye "entonces es gratis". Cuanto mas pide la clienta algo que la pagina no dice,
  mas inventa el redactor. Una frase fija con "la politica no lo indica" cierra ese hueco sin depender del modelo.
- **Lo que funciona para una tienda puede ser deuda para diez**: las frases fijas en el codigo eran correctas para la
  demo, pero cada cambio de politica de cualquier tienda habria exigido un despliegue. Separar datos (ficha por tienda)
  de forma (plantillas compartidas) cuesta poco mas ahora y evita reescribir despues.
- **Un filtro barato delante de un modelo bueno pone el techo del sistema**: el LLM acerto casi todo lo que le llego,
  pero el filtro de palabras decidio lo que le llegaba. Medir cada etapa por separado (que deja pasar el filtro, que
  acierta el modelo con lo que le llega) es lo que permite ver donde esta el cuello de botella.
- **Los conjuntos generados no sustituyen al trafico real**: dos rondas independientes no tenian ni una "boda sin
  fecha"; el trafico grabado si, y es una consulta frecuente. Medir siempre tambien sobre lo que escribe la gente,
  aunque no tenga etiqueta.
- **Un ejemplo en un prompt ensena mas de lo que dice**: "a dress for a wedding on Saturday" queria ensenar "fecha =
  plazo" y el modelo aprendio "boda = plazo". Cada ejemplo positivo necesita su contraejemplo cercano.
- **Una regla negativa puede comerse a la positiva**: "una ocasion sin fecha no es plazo" se aplico tambien a
  ocasiones CON fecha. Cuando dos reglas se rozan, escribir la prueba que las separa ("¿hay un dia o una fecha?") y
  ejemplos en pares que solo cambian en eso.
- **"Conversacion nueva" no garantiza independencia**: un generador con memoria puede devolver su respuesta anterior
  retocada. El descarte mecanico de lo ya visto lo detecto; sin el, la ronda 3 de Perplexity habria sido la ronda 2
  (que el prompt ya conocia) con otro nombre.
- **Cada ronda independiente encontro algo que la anterior no podia**: la ronda 1 el limite de las frases, la ronda 2
  el del filtro, el trafico grabado las bodas sin fecha, y la ronda 3 dio la medida limpia. Congelar antes de mirar y
  no reutilizar un conjunto visto es lo que hace que el 98,4 % final signifique algo.
- **Donde se anade un texto importa tanto como el texto**: el parrafo es correcto, pero dentro de la respuesta
  cacheada habria llegado a quien no lo pidio (la clave de la cache es una intencion gruesa). Antes de integrar,
  mirar que caches, copias o historiales atraviesa la respuesta.
- **Sustituir una medicion por evidencia deja una condicion escrita**: la Fase B se omite porque el redactor nunca
  habla de politica, pero eso depende de lo que hoy recibe. La condicion para reabrirla (cambiar su prompt o su
  entrada) queda anotada junto a la decision, no en la memoria de nadie.
- **Una sonda debe comprobar sus propias precondiciones**: la linea base ya mostraba que C11 iba a la base de
  conocimiento, antes de desplegar. Si el script hubiera exigido "ruta = productos" en las sondas con condicion, se
  habria parado ahi. Lo que una sonda da por hecho, que lo compruebe.
- **Una leccion que no esta en el codigo se pierde**: lo de `jsonPayload.event` estaba en el DCT de R-40b y se volvio a
  fallar en R-41. La lectura de logs debe ser un bloque comun que se reutiliza, no un filtro que se reescribe.
- **Un umbral absoluto solo sobre lo que el cambio controla**: en R-41 (a) y en R-47 (b) el criterio incluia casos que
  el cambio no podia tocar (sondas que no llegaban a la ruta; preguntas que el detector manda a productos). Para un
  cambio acotado, el criterio debe ser "no peor que hoy" en lo que no toca y un umbral solo en lo que si toca, y la
  linea base se mide antes de fijar el umbral.
- **Una comprobacion mecanica solo vale para la forma de datos que espera**: `verify_ficha` era suficiente para una ficha
  escrita a mano con la forma correcta; ante la salida de un LLM, los datos sin cita y los valores incompletos ("5" de
  "5-7") la atraviesan. Al reutilizar un verificador con otra fuente de datos, hay que repasar que supone sobre ella.
- **Un conjunto sin los controles adecuados aprueba cualquier atajo**: el lexico de prendas daba 30/30 en el conjunto
  de R-51 porque no tenia preguntas post-compra con prenda; en las 747 grabadas perdia 55. Antes de valorar una regla,
  buscar los casos en los que la misma senal significa lo contrario.
- **El umbral va sobre la diferencia que produce el cambio, no sobre el total**: tercera vez (R-41 (a), R-47 (b), R-51
  (b)) que un criterio absoluto incluye comportamiento previo. Formula para los proximos: "con el cambio, no peor que
  sin el" para todo lo que el cambio no controla, y un umbral solo sobre las decisiones que el cambio si toma
  (aqui: las que pasan por el enrutador). Revisar cada criterio con esta pregunta antes de proponerlo.
- **Dos iteraciones sobre el mismo conjunto sobreajustan aunque cada cambio sea general**: v5 dio 91,7 % en desarrollo y
  75,0 % en un conjunto nuevo. Sin la validacion independiente se habria desplegado una mejora menor de la medida.
- **Una simulacion reproduce la decision, no a quien la consume**: la simulacion de R-54 calculaba la ruta a partir de
  la etiqueta; el handler vuelve a comprobar la confianza despues. Antes de congelar, seguir el resultado por el codigo
  hasta donde se usa, y escribir la prueba de extremo a extremo que lo demuestra.
- **Un porcentaje necesita su denominador explicito**: "pierde 3" sonaba a 3 de 152 consultas y era 3 de 6 compras con
  condicion de devolucion. Al proponer un criterio en porcentaje, escribir sobre que conjunto se cuenta y comprobar ese
  numero en los datos grabados antes de proponerlo.
- **Probar el puntuador con un enrutador perfecto, no solo con uno malo**: los datos al azar demuestran que el
  puntuador puede fallar; las respuestas perfectas demuestran que puede aprobar. La segunda prueba encontro que (a)
  contaba preguntas que R-54 nunca puede acertar.
- **Probar la pregunta nueva contra los aciertos que ya se tienen, antes de construirla**: "¿ya lo compro?" parecia
  separar posventa y compras, pero rompia tres aciertos de A (preguntas generales sin compra). Revisar en los datos
  grabados que casos gana hoy la solucion antes de cambiarla.
- **Una correccion estrecha deja pasar el mismo error por la puerta de al lado**: la comprobacion de compra se limito a
  "devoluciones" porque en los datos grabados el error salia ahi; con mensajes nuevos, el mismo tipo de compra ("¿lo
  puedo cambiar de talla?") salio por "cambios de pedido". Al acotar una correccion, preguntar que otras etiquetas
  puede recibir el mismo tipo de mensaje, no solo cual recibio en los datos que se tienen.
- **Un script reutilizado sin cambios puede llevar valores de la ronda anterior**: `r32_enrutado_local.ps1` guardo la
  evidencia de r54g en la carpeta de r54e. La prueba local se paro antes de esa linea. Al reutilizar un script,
  buscar en el todas las rutas fijas (grep de la ronda anterior) y, mejor, pasarlas como parametro.
- **Medir donde esta el problema antes de suponer quien lo resuelve**: R-58 se iba a vigilar dentro de R-54, pero
  R-54 solo ve 2 de las 57 compras cortas; 102 de sus 114 respuestas salen de productos antes de llegar a R-54.
- **Si el resultado es igual con y sin el cambio, el fallo no es del cambio**: comparar la variante con y sin la pieza
  nueva sobre los mismos datos separo en un paso "la comprobacion falla" de "el enrutador ya fallaba aqui".
