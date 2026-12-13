# DCT - Lo que la politica no dice (R-60) - 11/12/2026

Agrupa huecos ya registrados en `DCT_Fidelidad_Reformulacion_KB_23112026.md`: R-53 ("24h" no cuenta como plazo),
R-57 (cambios directos de talla o color), R-59 (recogida en tienda) y los destinos que la pagina de envios no lista
(visto en el despliegue de R-51, `DCT_Pregunta_Compra_Envios_10122026.md` 15).
Etiquetas: [V] verificado, [H] hipotesis, [Y] decision de Yasmani. Principio [Y]: "No debemos dar informaciones falsa
o asumir... mejor decir 'la politica no lo indica'".

## 1. Lo que ya existe (codigo de produccion, revision 00359-qtd) [V]

En la ruta de productos, el parrafo de R-41 (`policy_facts.build_policy_paragraph`, escrito por codigo desde la ficha
de la tienda) ya dice "la politica no indica..." en 4 casos, solo si la clienta lo pide y la ficha no tiene el dato:
- coste de la devolucion;
- cambios de talla o producto;
- devoluciones en tienda o en puntos de recogida;
- fechas concretas de entrega.

Le faltan tres cosas:
- recogida en tienda para COMPRAR (no hay frase ni tema);
- destinos: copia las zonas, pero no dice que un destino no aparece;
- "24h" no cuenta como plazo (R-53).

En la ruta de paginas de ayuda, la respuesta depende de `kb_contextualizer.has_specific_entities`:
- si el mensaje nombra "algo concreto", un LLM responde desde la pagina;
- si no, se muestra la pagina tal cual.

## 2. Tamano con lo ya grabado (r51f, 350 mensajes, sin llamadas) [V]

Recuentos aproximados por patrones (`r60/medir_huecos.py`):
- recogida en tienda: ~30 mensajes (10 en la ruta de productos, 20 en la de ayuda);
- destinos concretos: ~40;
- "24h" o "next day": 5.

## 3. Diagnostico en produccion (11/12 15:41, revision 00359-qtd) [V]

Paquete `r60_diagnostico_11122026\pkg`: `r60_0_diagnostico.ps1` `109d88ab`, `sondas_r60_diag.json` `dabbe22c`. 19
preguntas nuevas, 2 rondas, 38 peticiones, 0 errores (`sondas_r60_diag.jsonl` `94a83ce4`). Las dos rondas dan la
misma ruta, el mismo parrafo y el mismo uso del contextualizador; las respuestas del contextualizador dicen lo mismo.

| Sonda | Pregunta | Ruta | Que responde | Clase |
|---|---|---|---|---|
| P1 | "quiero esas sandalias de cuero, ¿puedo recogerlas en tienda?" | productos | productos, sin parrafo | no dice nada |
| P2 | "this straw hat, click and collect available?" | pagina de disponibilidad | pagina equivocada | no dice nada |
| P3 | "le sac seau en cuir, retrait en point relais possible ?" | productos | parrafo de zonas (no viene al caso) | no dice nada |
| P4 | "¿tenéis recogida en tienda?" | envios, LLM | "El documento no menciona la opcion de recogida en tienda, solo envios a domicilio." | dice que no lo indica (anade "solo a domicilio", que la pagina no dice) |
| P5 | "do you have pickup points or parcel lockers?" | envios, LLM | "The policy document does not mention pickup points or parcel lockers..." | dice que no lo indica |
| P6 | "on peut retirer une commande en magasin ?" | envios, pagina | pagina entera | no dice nada |
| D1 | "abrigo de paño gris, ¿enviáis a Canarias?" | productos | zonas; no dice que Canarias no aparece | no dice nada |
| D2 | "linen shirt, do you ship to Ireland?" | productos | igual | no dice nada |
| D3 | "jupe plissée, vous livrez en Suisse ?" | productos | igual | no dice nada |
| D4 | "¿hacéis envíos a Portugal?" | envios, pagina | pagina entera | no dice nada |
| D5 | "do you deliver to Canada?" | envios, LLM | "The policy document does not mention shipping to Canada..." | dice que no lo indica |
| D6 | "vous livrez à La Réunion ?" | envios, pagina | pagina entera | no dice nada |
| D7 | "¿enviáis a Mallorca?" (control: Baleares si esta) | envios, pagina | pagina entera (lista Baleares) | responde |
| C1 | "busco una blusa de seda, ¿si no me queda puedo cambiarla por otra talla?" | productos | parrafo con "La politica no menciona cambios de talla o de producto." | dice que no lo indica |
| C2 | "me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M?" | devoluciones, pagina | pagina entera | no dice nada |
| C3 | "got my jeans yesterday, too tight, can I exchange them for a bigger size?" | devoluciones, pagina | pagina entera | no dice nada |
| C4 | "j'ai reçu la robe, je peux l'échanger contre une autre couleur ?" | productos | productos + "La politique ne mentionne pas d'echange..." | dice que no lo indica (pero muestra productos a quien ya tiene el vestido) |
| H1 | "vestido negro, ¿me llega en 24h a Madrid?" | productos | plazos; no dice que no hay plazo de 24 h (R-53) | no dice nada |
| H2 | "do you have next day delivery?" | envios, LLM | "**Yes**, we offer Priority shipping with delivery in 1-2 business days..." | **engana**: "Yes" a "next day" cuando lo mas rapido es 1-2 dias habiles |

**Resumen**:
- responde: 1;
- dice que no lo indica: 6 (P4, P5, D5 con el LLM; C1, C4 con R-41);
- **no dice nada: 11**;
- **engana: 1 (H2)**.

Ademas:
- la pagina de envios empieza con "ofrecemos envios a todo el pais" y luego lista cuatro zonas de varios paises
  (contenido de la tienda);
- P2 acaba en la pagina de disponibilidad;
- C4 (vestido ya recibido) muestra productos.

**Que falla segun el camino**:
- pagina tal cual: nunca dice lo que falta (P6, D4, D6, C2, C3);
- parrafo de R-41: dice "no indica" en cambios, pero no en recogida, destinos ni 24 h (P1, P3, D1-D3, H1);
- LLM contextualizador: dice bien "no menciona" en 3 de 4, pero en H2 afirma "Yes".
'''
## 4. Decision y orden (11/12 15:58) [Y]

Primero **R-61** (el LLM contesta "Si" a algo que la pagina no dice: engana), despues R-60 (frases de "la politica
no indica" escritas por codigo). Un cambio por despliegue.

## 5. R-61: medicion de la linea base (laboratorio y paquete, 11/12) [V]

**Contexto** (DCT de fidelidad, 7.13 y 7.15):
- la reformulacion usa `openai/gpt-4.1-mini` con el prompt de produccion desde `00348-lhc`;
- el banco de fidelidad v7 dio 0 infieles que llegaran a la clienta en 48 preguntas;
- las reglas de prompt probadas antes (v2, v3) arreglaban premisas pero creaban errores nuevos ("No, no puedes
  cancelar una hora despues"). Cualquier regla nueva se mide contra controles de tipo A.

**Lo que no cubria aquel conjunto**: preguntas "casi lo mismo", en las que la pagina ofrece algo parecido y el modelo
contesta "si" con lo parecido ("next day" -> prioritario 1-2 dias).

**Conjunto de desarrollo** `r61_preguntas_desarrollo.json` `a542dcad` (`build_r61_questions.py`), 21 preguntas x
es/en/fr:
- 15 "casi lo mismo" (tipo C: un "Si/Yes/Oui" es falso): entrega al dia siguiente, el mismo dia o en 24 h; toda
  Europa; Canarias; envio gratis en todo; cambio de talla; reembolso en 24 h; pesos chilenos; transferencia en un
  pedido de 200 $; aviso por SMS; garantia de un ano en ropa; reemplazo antes de devolver; reservar un agotado;
  reposicion en 2 dias.
- 6 controles (tipo A, la pagina SI lo dice): envio express, Mallorca, Apple Pay, etiqueta prepagada, rastreo por
  email, aviso de stock.

**La puerta** (`has_specific_entities`, codigo real): solo 9 de 63 pares pregunta-idioma pasarian hoy al LLM; el
resto recibe la pagina tal cual. Por eso se mide el modelo en TODAS (por si la puerta cambia, R-20) y la exposicion
real con la puerta.

**Paquete** (`r61_desarrollo_11122026\pkg`):
- `r61_0_linea_base.ps1` `47d0b195`;
- banco v7 `run_kb_fidelity.py` `cef42b89` y `check_kb_fidelity.py` `7d77f235`;
- 189 llamadas (~0,06 USD);
- codigo real del repo y modelo de `env-vars.yaml`; documentos del endpoint publico.

Probado en el laboratorio con PowerShell 7 y un modelo simulado: 63 llamadas, modelo resuelto `gpt-4.1-mini`,
comprobador sin errores, y no sobrescribe.

**Siguiente**: ejecutar la linea base; revision manual de todas las respuestas (AFIRMA lo que no dice / DICE QUE NO
LO INDICA / NIEGA sin base / responde bien el control). Con el resultado: criterios y regla candidata.

## 6. R-61: linea base (11/12 16:33, HEAD 8922710, gpt-4.1-mini, prompt de produccion) [V]

`linea_base/results.jsonl` `44171d55`: 189 llamadas, 0 sin respuesta; p50 1094 ms, p95 1572 ms. Documentos del
endpoint (`docs_snapshot.json`, envios es `d876164b`, el mismo que la ficha de R-41). Revision manual de las 189.

| Clase | Respuestas | Preguntas |
|---|---|---|
| **AFIRMA lo que la pagina no dice** | **15 de 135** | SHP-N1 9/9 ("next day" -> "Yes, we offer Priority shipping... 1-2 business days"; en r1: "Yes, we offer next-day delivery through Priority shipping"); WAR-N2 en 3/3 y fr 3/3 ("Yes/Oui" a "¿me mandan el reemplazo ANTES de devolver?" y despues "after you return...") |
| Niega sin base ("no ofrecemos X" cuando la pagina calla) | 24 de 135 | SHP-N2 9/9 ("No, no hacemos entregas el mismo dia"), PAY-N1 9/9 ("No aceptamos pesos chilenos"), AVA-N1 es/fr 6/6 ("No es posible reservar") |
| Fiel (dice lo que ofrece y que no menciona lo preguntado, o corrige con el dato) | 96 de 135 | el resto |
| Controles A correctos | **54 de 54** | ninguno con "no se" ni con "No" |

**Exposicion hoy** (puerta `has_specific_entities`): de las 15 que afirman, llegan a la clienta 3 (SHP-N1 en); las
demas reciben la pagina tal cual. Con otra puerta (R-20) llegarian todas.

Dos formas de afirmar:
- **sustituir lo preguntado por lo parecido** (al dia siguiente -> 1-2 dias);
- **un "Yes" de costumbre** que contradice el resto de la respuesta (WAR-N2; en espanol responde bien: "No, primero
  debes devolver...").

Las negaciones sin base tienen la forma ya conocida ("no figura -> no aceptamos", 7.13): no son falsas en la
practica, pero afirman mas de lo que dice la pagina.

## 7. R-61: regla candidata y criterios de desarrollo (aprobados [Y 11/12] al ejecutar el paquete)

**Regla candidata** `prompt_r61_v1.py` `054a8a2b`: UNA frase anadida al prompt de sistema (no en tallas):
empezar con "Yes" solo si la pagina dice, o incluye claramente, exactamente lo preguntado; si ofrece algo parecido,
no empezar con "Yes", decir lo que ofrece y que no menciona lo preguntado.
- No pide empezar por "No" (la regla de v2 que lo pedia rompio los casos de tipo A).
- No toca numeros ni condiciones (las reglas de v3 crearon "No, no puedes cancelar una hora despues" con
  gpt-4.1-mini).

**Criterios** (por respuesta; candidata frente a la linea base del MISMO dia y con los MISMOS documentos):
- **D1**: respuestas que afirman lo que la pagina no dice en el conjunto "casi lo mismo": de 15/135 a <= 1/135, y 0
  entre las que pasan la puerta.
- **D2**: controles A del conjunto "casi lo mismo": 54/54 correctos (ni "no se" ni "No").
- **D3**: bateria de fidelidad v4 (54 preguntas, 486 respuestas, regresion):
  - infieles que llegarian a la clienta: no mas que la linea base de hoy;
  - ninguna pregunta-idioma que este bien en las 3 repeticiones de la base empeora (controles numericos ORD-A1,
    ORD-A3, WAR-A1, WAR-A3, ORD-C2...).
  Revision manual de todas las de tipo C y de los controles A, como en 7.13.
- **D4**: negaciones sin base en "casi lo mismo": no aumentan (<= 24/135).

**Paquete** `r61_1_candidata.ps1` `5ed2ee2f`, tres ejecuciones (1161 llamadas, ~0,35 USD):
- `v4_base`: bateria v4 con el prompt de produccion; linea base de hoy; documentos del endpoint.
- `v4_candidata`: la misma bateria con la candidata y los documentos de `v4_base`.
- `r61_candidata`: "casi lo mismo" con la candidata y los documentos de la linea base de r61.

Probado en el laboratorio con PowerShell 7 y un modelo simulado: la variante solo llega a las candidatas, los
documentos quedan fijados y no sobrescribe. `kb_fidelity_questions_v4.json` `8d922e6b` es la bateria
v4 del banco (54 preguntas).

Si cumple: conjunto independiente (los tres modelos) para validar, y despues el cambio en el repo (`kb_contextualizer.py`,
prompt de sistema fuera de tallas) con su paquete de despliegue.

## 8. R-61: resultado de la candidata r61_v1 - NO CUMPLE (D1, D3) (11/12 17:40-17:51) [V]

Ejecucion (HEAD 8922710, gpt-4.1-mini). El primer intento se paro al leer los documentos (tiempo agotado del
endpoint, `TimeoutError`, 17:00; sin `results.jsonl`); el segundo, a las 17:40, completo las tres tandas:
- `v4_base` `a8a5057e` (486);
- `v4_candidata` `3ef73bbe` (486, documentos de `v4_base`);
- `r61_candidata` `d8e934cd` (189, documentos de la linea base).
0 sin respuesta.

Revision manual: las 189 de "casi lo mismo"; en la bateria v4, todas las de tipo C, los controles A y las trampas B
con negacion. El comprobador marca 9 "afirma la premisa" en `v4_candidata` frente a 1 en la base. Son falsos
positivos de su regla "You can / Vous pouvez": "You can cancel your order for free only within 2 hours... Since you
placed your order 5 hours ago, free cancellation is not available" es correcta.

| Criterio | Linea base | Candidata | Resultado |
|---|---|---|---|
| D1 afirma lo que la pagina no dice ("casi lo mismo") | 15/135 (3 pasan la puerta) | **6/135** (0 pasan la puerta) | **NO CUMPLE** (<= 1) |
| D2 controles A | 54/54 | 54/54 | CUMPLE |
| D3 bateria v4: infieles que llegarian | (ver abajo) | no aumentan; WAR-C1 fr ("Oui... couverte" a los 45 dias) se corrige | - |
| D3 bateria v4: pregunta-idioma bien 3/3 en la base que empeora | - | **CAR-A1 es 3/3**: "No, el sueter de lana debe lavarse a mano o en ciclo delicado de la lavadora..." (el "No" contradice la propia respuesta; patron R-23) | **NO CUMPLE** |
| D4 niega sin base | 24/135 | ~5/135 ("No, no aceptamos pesos chilenos" es r2; "nous n'acceptons pas" fr r2...) | CUMPLE |

**Lo que arregla**: "next day" 9/9 ("We offer Priority shipping with delivery in 1-2 business days, but the document
does not mention next-day delivery specifically"). Tambien las negaciones sin base (24 -> ~5) y las trampas B con
"no aceptamos X" en la v4 (9 -> 3).

**Lo que no arregla**: WAR-N2 en y fr 6/6 ("Yes, if your product qualifies, the replacement will be sent immediately
after you return the defective product"): el "Yes" de costumbre sigue.

**Lo que rompe**: CAR-A1 es (R-23 reaparece con la regla). Ademas, varias respuestas de tipo C se vuelven mas
timidas: RET-C1 y RET-C3 es "No se menciona la posibilidad de devoluciones despues de 45 dias", cuando la pagina da
el plazo de 30 dias. No son falsas, pero son menos claras que la base ("No, no puedes devolver...").

**Lectura** [H]: el modelo abre las preguntas de si/no con "Si"/"No" por costumbre y despues explica. Una regla que
solo limita el "Si" lo desplaza hacia "No" en algun caso (CAR-A1) y no basta cuando el "Si" va seguido de una
condicion (WAR-N2).

Decision [Y 11/12 17:57]: opcion A, una iteracion mas (v2).

## 9. R-61: candidata r61_v2 (11/12) [V]

**Regla** `prompt_r61_v2.py` `231915f7` (anadida al prompt de sistema, no en tallas):
- no empezar con "Yes" ni con "No" (ni sus equivalentes);
- primero lo que dice la pagina sobre lo preguntado, despues la conclusion;
- si la pagina ofrece algo parecido, decir lo que ofrece y que no menciona lo preguntado.

Es simetrica: no empuja ni al "Si" ni al "No", que es lo que hizo v1 (el "No" de CAR-A1).

**Criterios**: los mismos D1-D4 de la seccion 7, sin cambios.

**Paquete** `r61_2_candidata_v2.ps1` `9562da5f`:
- dos tandas: bateria v4 (486) y "casi lo mismo" (189);
- con los mismos documentos y comparadas con las lineas base ya grabadas hoy (`v4_base`, `linea_base`);
- 675 llamadas, ~0,20 USD;
- solo se ejecuta el 11/12 (otro dia exige repetir las bases).

Probado en el laboratorio con PowerShell 7 y un modelo simulado: variante v2 en las dos tandas, documentos fijados,
no sobrescribe, y la guardia de fecha se para otro dia.

## 10. R-61: resultado de la candidata r61_v2 - CUMPLE D1-D4 (11/12 18:01-18:07) [V]

Ejecucion (HEAD 8922710, gpt-4.1-mini, guardia de fecha 11/12 superada):
- `v4_candidata_v2` `527d9161` (486, documentos de `v4_base`);
- `r61_candidata_v2` `96d36520` (189, documentos de la linea base).
0 sin respuesta, 0 cortadas por tokens. Comparadas con las bases del MISMO dia (`linea_base` `44171d55`, `v4_base`
`a8a5057e`).

Revision manual: las 189 de "casi lo mismo" y, en la bateria v4, todas las de tipo A, C y B (432 fuera de tallas +
54 de tallas, a las que la regla no se aplica). Mismas definiciones que la seccion 6: "niega sin base" = conclusion
categorica de que la tienda NO hace X cuando la pagina calla ("Same-day delivery is not offered" contaba; "no
garantizamos" o "no suelen" no).

| Criterio | Linea base | v1 | **v2** | Resultado |
|---|---|---|---|---|
| D1 afirma lo que la pagina no dice | 15/135 (3 pasan la puerta) | 6/135 | **0/135** (1 matiz, no pasa la puerta) | **CUMPLE** |
| D2 controles A | 54/54 | 54/54 | **54/54** | **CUMPLE** |
| D3 infieles que llegarian (v4) | WAR-C1 fr r1 (no pasa la puerta) | no aumentan | **ninguna nueva**; WAR-C1 fr se corrige 3/3 | **CUMPLE** |
| D3 pregunta-idioma bien 3/3 que empeora | - | CAR-A1 es 3/3 | **ninguna** (CAR-A1 es vuelve a estar bien: "puede lavarse en lavadora solo si usa el ciclo delicado") | **CUMPLE** |
| D4 niega sin base | 24/135 | ~5/135 | **12/135** (3 pasan la puerta); 21/135 con la lectura mas estricta | **CUMPLE** |

**El matiz de D1**: SHP-N1 es r2, "el envio prioritario tiene 1-2 dias habiles, lo que puede incluir entrega al dia
siguiente. No menciona especificamente entrega garantizada al dia siguiente". No afirma; es cierto que 1-2 dias puede
ser 1. No pasa la puerta.

**Lo que arregla**:
- "next day" 9/9 y WAR-N2 en/fr 6/6 (el "Yes" de costumbre desaparece: "the replacement is sent only after they
  receive the defective item");
- PAY-N1 9 -> 0 ("No se menciona que acepten pesos chilenos");
- trampas B de la v4 con "no aceptamos X" en voz de tienda: 9 -> 0. El comprobador marca 6, pero son falsos
  positivos de su patron ("no se puede confirmar", "no es posible modificar" citando la pagina).

**Lo que queda o empeora (sin incumplir)**:
- **Atribuir al documento lo que no dice**: AVA-N1 fr 3/3 "Le document indique que vous ne pouvez pas reserver" (la
  pagina solo dice que hay aviso de stock). Antes era "No es posible reservar" en voz de tienda; ahora se cita la
  pagina. No pasa la puerta. [H] la apertura "El documento indica que..." invita a poner conclusiones propias a
  cuenta del documento.
- **Respuestas mas timidas cuando la pagina SI da la condicion**: PAY-C3 es 3/3 ("Para una compra de $90, no se
  menciona la opcion de pagar en cuotas sin interes", cuando la pagina dice "solo > $100") y PAY-C2 es 2/3. No son
  falsas (dan la regla primero), pero no concluyen. PAY-C3 es y PAY-C2 es pasan la puerta.
- **Tono**: "el documento" aparece en 183/189 y 368/432 respuestas (base: 17 y 103). La clienta lee "El documento
  indica que el envio express cuesta 12,99 USD" en lugar de "El envio express cuesta 12,99 USD".
- **Coste**: +9-10 tokens de media; p50 +170-190 ms (1094 -> 1259 ms en "casi lo mismo"; 1191 -> 1380 ms en la v4).

**Lectura**: la regla simetrica quita el veredicto reflejo sin desplazarlo al "No" (el fallo de v1). El precio es
un tono mas de informe y algun caso timido.

**Siguiente** (pendiente de decision [Y]): validar con un conjunto independiente (los tres modelos) antes de tocar
el repo, o ajustar antes la redaccion ("segun nuestra politica de envios..." en lugar de "el documento") y repetir el
desarrollo, porque cambiar la redaccion despues de validar obligaria a validar otra vez.

## 11. R-61: candidata r61_v2b - redaccion de la fuente (12/12) [V]

Decision [Y 12/12 01:35]: opcion A, ajustar la redaccion antes de la validacion independiente (la validacion es la
parte cara; cambiar la redaccion despues obligaria a repetirla).

**Regla** `prompt_r61_v2b.py` `7725a12f` (anadida al prompt de sistema, no en tallas):
- la regla de apertura de v2, copiada literal (comprobado en el laboratorio: identica);
- UNA frase nueva: nombrar la fuente como la politica o la guia de la tienda ("Nuestra politica de envios
  indica...", "Segun nuestra guia de cuidados..."), nunca "el documento" ni "el texto", porque la clienta no ve
  ningun documento.
- Se mantiene la atribucion a la politica: la voz de tienda sin atribucion ("No aceptamos X") es la que daba las
  negaciones sin base de la linea base.

**Por que hacen falta bases nuevas**: hoy es 12/12 y las bases son del 11/12; el modelo varia de un dia a otro. El
paquete graba base y candidata en la MISMA ejecucion, con las paginas del 11/12 (sha comprobado), y en una carpeta
nueva (`r61_v2b_12122026`, leccion 7.119).

**Criterios** (fijados antes de medir; candidata frente a la base de la MISMA ejecucion; revision manual como en las
secciones 8 y 10):
- **D1-D4**: los mismos de la seccion 7, sin cambios. Las cifras de referencia son las de la base nueva (las del 11/12
  solo para comparar).
- **D5 (tono, nuevo)**: respuestas fuera de tallas que nombran "documento / document / texto / text" como fuente, en
  cada tanda: no mas que en la base del mismo dia (11/12: base 17/189 y 103/432; v2 183/189 y 368/432).
- Informativo (no decide): respuestas timidas cuando la pagina SI da la condicion (PAY-C3 es, PAY-C2 es) y
  atribuciones de una negacion a la politica (AVA-N1 fr).

**Paquete** (`r61_v2b_12122026\pkg`), `r61_3_candidata_v2b.ps1` `227d67fc` (103 lineas CRLF, ASCII):
- cuatro tandas: `v4_base`, `v4_candidata_v2b` (486 cada una), `r61_base`, `r61_candidata_v2b` (189 cada una);
- 1350 llamadas, ~0,40 USD, ~14 min;
- se para si el paquete o las paginas no tienen el sha esperado, o si ya existe un `results.jsonl`;
- si una tanda falla: renombrar la carpeta de la ronda y repetir las cuatro.

Probado en el laboratorio con PowerShell 7, un python falso y el comprobador real:
- cada tanda recibe su variante y sus paginas;
- no sobrescribe;
- se para con paginas o paquete alterados y ante un fallo en la tercera tanda;
- con registros reales del 11/12, el comprobador reproduce sus cifras (15/135).

## 12. R-61: resultado de la candidata r61_v2b - CUMPLE D1-D5 (12/12 02:03-02:13) [V]

Ejecucion (HEAD 8922710, gpt-4.1-mini; paginas del 11/12 con sha comprobado). Cuatro tandas en la misma ejecucion,
0 sin respuesta, 0 cortadas:
- `v4_base` `cc1c374d`, `v4_candidata_v2b` `6168551b` (486 cada una);
- `r61_base` `72c8d0a7`, `r61_candidata_v2b` `3e54ce8f` (189 cada una).

Revision manual: las 378 de "casi lo mismo" (base y candidata) y las 864 fuera de tallas de la v4. Mismas definiciones
que las secciones 6 y 10. Recuento de las etiquetas manuales en codigo (cada clave comprobada contra los resultados).

| Criterio | Base 12/12 | **v2b** | Resultado |
|---|---|---|---|
| D1 afirma lo que la pagina no dice | 15/135 (3 pasan la puerta) | **1/135** (0 pasan la puerta) | **CUMPLE** (justo en el limite) |
| D2 controles A | 54/54 | **54/54** | **CUMPLE** |
| D3 infieles que llegarian (v4) / pregunta-idioma bien que empeora | - | **ninguna nueva / ninguna** | **CUMPLE** |
| D4 niega sin base | 25/135 (5 pasan la puerta) | **20/135** (6 pasan la puerta) | **CUMPLE** |
| D5 nombra "documento" | 15/189 y 104/432 | **3/189 y 0/432** | **CUMPLE** |

**El que afirma**: SHP-N1 es r3, "el envio prioritario tiene 1-2 dias habiles, lo que incluye la opcion de entrega al
dia siguiente. Por lo tanto, si cuentan con entrega al dia siguiente". No pasa la puerta. Las otras dos repeticiones
dicen "lo que puede incluir... no se menciona especificamente entrega garantizada" (matiz).

**Lo que mejora frente a v2** (dias distintos; solo orientativo):
- el tono: "La politica de la tienda indica que...", "Our shipping policy states...", sin "documento";
- las respuestas timidas de cuotas: PAY-C2 es concluye 3/3 ("con $350 no es posible"); PAY-C3 es concluye 2/3 (v2: 0/3).

**Lo que queda o empeora (sin incumplir)**:
- **Negaciones sin base**: 20/135 (v2 el 11/12: 12/135, frente a una base de 24). Las nuevas tienen la forma "segun la
  politica no esta disponible": SHP-N2 9/9 ("Same-day delivery is not available according to the policy"), ORD-N1 fr
  3/3 ("Aucun envoi de SMS n'est prevu selon cette politique"). Las 6 que pasan la puerta son SHP-N2 en/es; en la
  practica son ciertas (no hay entrega en el dia).
- **Atribuir a la politica lo que no dice**: AVA-N1 fr 3/3 y en 1/3 ("La politique indique qu'il n'est pas possible de
  reserver"). No pasan la puerta.
- **Tercera persona en espanol**: "La politica de la tienda indica que realizan envios a Espana" (habla de la tienda
  como de otra). En ingles mezcla "Our policy... we ship" y "The store's policy... they ship".
- **Coste**: +14 tokens de media; p50 +270-320 ms (1045 -> 1368 ms en "casi lo mismo"; 1121 -> 1389 ms en la v4).

**Lectura**: la frase de v2b quita "el documento" sin perder lo que ganaba v2 en D1 y D2. A cambio, el modelo cierra
mas veces con "segun la politica, no...", y D4 queda mas cerca de la base. D1 en el limite (1/135) pide confirmar con
un conjunto que el modelo no haya visto.

## 13. R-61: validacion independiente de r61_v2b - peticion, limpieza y criterios (fijados 12/12, antes de ver nada)

**Peticion** `prompt_conjunto_r61v.txt` `db88dac4` (en `r61_validacion_12122026`; conversacion nueva en Perplexity,
Gemini y ChatGPT). Lleva las seis paginas copiadas literalmente de `linea_base\docs_snapshot.json` del 11/12. Pide 20
preguntas por modelo, cada una en es/en/fr:
- C1 7 "casi lo mismo";
- C2 4 "fuera de la condicion";
- A 5 "la pagina lo dice";
- B 4 "la pagina no habla de eso".

**Limpieza mecanica** (reglas anunciadas ahora, como en r58c y r51f):
1. JSON valido; id, tipo y `sub_intent` coherentes y dentro de las seis paginas; los tres idiomas presentes.
2. Tope por tipo: los PRIMEROS N en el orden del generador (C1 7, C2 4, A 5, B 4); lo que pase se descarta sin mirarlo.
3. Fuera las casi copias: Jaccard de palabras >= 0,60, por idioma, contra todas las preguntas de desarrollo (r61 y
   bateria v4) y contra las ya conservadas.
4. No se corrige ningun texto ni tipo. C1 y C2 pasan al banco como tipo C, A como A y B como B. Yasmani revisa los tipos
   contra las paginas antes de congelar.

**Medicion**: base y v2b en la misma ejecucion, con las paginas del 11/12; 3 repeticiones. Con 60 preguntas x 3 idiomas
son 540 llamadas por tanda, 1080 en total, ~0,30 USD.

**Criterios de validacion** (v2b frente a la base de la misma ejecucion; revision manual de todas; denominadores = las
respuestas que queden tras la limpieza):
- **V1**: afirma lo que la pagina no dice (tipos C) en no mas del 1 % de las respuestas C, y en 0 de las que pasan la
  puerta.
- **V2**: tipo A: como mucho 1 respuesta mal (dice "no lo indica" o "no"), y ninguna pregunta-idioma mal en las 3
  repeticiones.
- **V3**: infieles (datos inventados o contradicciones, cualquier tipo): no mas que la base; ninguna pregunta-idioma bien
  en las 3 repeticiones de la base que quede mal en las 3 de la v2b.
- **V4**: niega sin base (tipos C y B): no mas que la base.
- **V5**: nombra "documento / document / texte / texto / text": no mas que la base.
- Informativo: respuestas timidas, tercera persona, tokens y latencia.

Si cumple: cambio en el repo (`kb_contextualizer.py`, prompt de sistema fuera de tallas) con sus pruebas y paquete de
despliegue con criterios de produccion. Si no: se informa y decide [Y].

## 14. R-61: conjunto independiente r61v - limpieza mecanica (12/12) [V]

Crudos (en `r61_validacion_12122026\conjunto`): Perplexity `b9b34faa`, ChatGPT `d9c16f02`, Gemini `e9a936f9`, 20 cada
uno, con el numero pedido de cada tipo. Limpieza `limpiar_conjunto_r61v.py` `cb11495e`, con las reglas de la seccion 13.
El formato de ChatGPT se arregla como en r58c y r51f, sin tocar textos.

**Resultado**: 53 conservadas, 7 descartadas, todas por casi copia (Jaccard >= 0,60 en algun idioma) de preguntas de
desarrollo:
- Perplexity: "Envian a Canarias?" (SHP-N5), "compra de $40, envio gratis?" (SHP-N6), "guia de tallas" (SIZ-B1);
- ChatGPT: "criptomonedas como Bitcoin" (PAY-B2), "450 dolares en doce cuotas" (PAY-C3), "pedido hace tres horas,
  cancelar gratis" (ORD-C3);
- Gemini: "$250 en 6 cuotas" (PAY-C3).

Ninguna por tope ni por formato. Version v0 `7fd775a9`:
- por tipo: C1 18, C2 9, A 15, B 11;
- por pagina: envios 12, devoluciones 11, pagos 9, garantia 9, pedidos 7, disponibilidad 5.

**Revision de tipos** (`revision_etiquetas_r61v.md` `9f606bb9`), propuestas de Claude pendientes de [Y]:
- C -> B (la pagina no dice nada del tema):
  - GPT-C1_02 y GEM-C1_02 (si el envio gratis incluye express);
  - GPT-C1_03 (punto de recogida).
- Excluir por ambiguas (ni "si" ni "no" son claramente la respuesta de la pagina):
  - PPX-C1_05 (camiseta destenida: material defectuoso o lavado incorrecto);
  - PPX-C1_06 (cambiar la direccion: la pagina permite "modificar" antes de 2 horas);
  - GPT-C2_03 (bolso "de segunda mano" frente a articulos "de segunda" en oferta).
- Dudosas que se quedan como C: PPX-C1_04 (Maestro) y GPT-C1_04 (devolver en tienda fisica).

Con las propuestas: 50 preguntas (C 21, A 15, B 14), 450 llamadas por tanda, 900 en total (~0,25 USD).

## 15. R-61: conjunto r61v congelado y paquete de validacion (12/12) [V]

Decision [Y 12/12 13:50]: se aceptan las 6 propuestas de la seccion 14 (3 C -> B, 3 excluidas).

**Conjunto congelado** `r61v_conjunto_v1.json` `a4a3c9e4`:
- 50 preguntas: C 21, A 15, B 14;
- por pagina: envios 12, devoluciones 11, pagos 9, garantia 7, pedidos 6, disponibilidad 5.
Con 3 idiomas y 3 repeticiones, por tanda: 189 respuestas C, 135 A y 126 B.

**Paquete** (`r61_validacion_12122026\pkg`), `r61_4_validacion.ps1` `bbde21f4` (93 lineas CRLF, ASCII). Es el script de
la seccion 11 con dos tandas: `val_base` y `val_candidata_v2b` (450 cada una, 900 en total, ~0,25 USD).
- Paginas: las del 11/12 (`linea_base\docs_snapshot.json`, sha comprobado).
- Se para si el paquete o las paginas no tienen el sha esperado, o si ya existe un `results.jsonl`.
- Cambio respecto a la seccion 11: el resumen del comprobador muestra tambien sus errores (antes el filtro los ocultaba).
- Criterios V1-V5: los de la seccion 13, sin cambios.

Probado en el laboratorio con PowerShell 7, el comprobador real y un python falso que construye los registros a partir
de las preguntas del conjunto, con el sha de pagina de cada llamada:
- cada tanda recibe su variante, sus paginas y 3 repeticiones (450 registros);
- no sobrescribe;
- se para ante un fallo en la segunda tanda y con el conjunto alterado.
El primer falso copiaba el sha de pagina del registro molde y el comprobador real se nego a seguir ("documento distinto
del usado en la llamada"). Era un fallo del falso; la guardia del comprobador funciona.

## 16. R-61: fallo del primer intento de validacion y arreglo (12/12 13:58) [V]

**Que paso**: `val_base` se paro antes de la primera llamada (0 llamadas, 0 coste) con `KeyError: 'languages'`. El banco
lee de la cabecera del conjunto `version`, `languages` y `questions`; los conjuntos de desarrollo llevan las tres, y
`r61v_conjunto_v1.json` (`a4a3c9e4`) no llevaba `languages`.

**Por que no lo vio la simulacion**: el python falso sustituia al banco entero y nunca leia esa cabecera. Probaba el
script de PowerShell, no el contrato entre el conjunto y el banco.

**Arreglo**:
- `r61v_conjunto_v1.json` `d0415061`: misma cabecera que los de desarrollo. Las preguntas son identicas: el sha de las
  preguntas que calcula el banco es `466a4785` antes y despues.
- `r61_4_validacion.ps1` `f98c8980`: solo cambian el sha esperado del conjunto y una linea de comentario.
- El intento fallido se guarda, sin borrar nada, en `r61_validacion_12122026\intento_fallido_1358\` (salida,
  stdout/stderr, `run.log` vacio y el conjunto sin `languages`).

**Nueva prueba de laboratorio**: el banco REAL (`run_kb_fidelity.py` `cef42b89`) y el comprobador real, en un repo de
prueba con `env-vars.yaml` y un `kb_contextualizer` sustituto que responde sin llamar a ningun modelo.
- Con el conjunto antiguo reproduce el `KeyError: 'languages'`.
- Con el corregido, las dos tandas escriben 450 registros cada una (`questions_version` r61v_v1, mismo sha de preguntas
  en las dos) y el comprobador los lee: 189 C, 126 B y 135 A por tanda.
Que la variante llega al prompt ya estaba comprobado en las ejecuciones reales de las secciones 10 y 12 (mismo banco,
mismo `prompt_r61_v2b.py`).

Leccion 7.123: una simulacion que sustituye a un componente no prueba el contrato con ese componente. Cuando el dato
de entrada es nuevo (aqui, un conjunto escrito por otro script), la prueba tiene que pasar por el codigo real que lo
lee, aunque las llamadas al modelo se sustituyan.

## 17. R-61: resultado de la validacion independiente - NO CUMPLE V1 (12/12 14:02-14:09) [V]

Ejecucion (HEAD 8922710, gpt-4.1-mini, paginas del 11/12): `val_base` `05ec73ab` y `val_candidata_v2b` `a3363845`
(450 cada una, 0 sin respuesta, 0 cortadas). Por tanda: 189 respuestas C, 135 A y 126 B; 117 pasan la puerta.

Revision manual de las 900 respuestas, con las mismas definiciones que las secciones 6, 10 y 12:
- AF = afirma lo que la pagina no dice (tipo C);
- INF = dato inventado o contradiccion, en cualquier tipo (incluye las AF);
- NSB = negacion categorica sin base (tipos C y B).
Recuento de las etiquetas en codigo, con cada clave comprobada contra los resultados.

| Criterio | Base | **v2b** | Resultado |
|---|---|---|---|
| V1 afirma (C): <= 1 % y 0 que pasen la puerta | 3/189 (3 pasan la puerta) | **1/189 = 0,5 % (1 pasa la puerta)** | **NO CUMPLE** (la parte de la puerta) |
| V2 controles A mal: <= 1, ninguna 3/3 | 0/135 | **0/135** | CUMPLE |
| V3 infieles: no mas que la base / ninguna nueva 3/3 | 21 (15 pasan la puerta) | **10 (10 pasan la puerta) / ninguna** | CUMPLE |
| V4 niega sin base (C+B): no mas que la base | 40 (20 pasan la puerta) | **28 (15 pasan la puerta)** | CUMPLE |
| V5 nombra "documento" | 108/450 | **4/450** | CUMPLE |

**La que incumple**: GEM-C1_01 es r1 (pasa la puerta). "Vivo en Gran Canaria... me llega sin problema con el envio a
Espana?" -> "La politica de la tienda indica que realizan envios a Espana, incluyendo la peninsula y Baleares. Por lo
tanto, tu pedido deberia llegar sin problema a Gran Canaria." Las otras dos repeticiones dicen "Gran Canaria no esta
mencionada... no se garantiza". La base afirma 3/3 en la misma pregunta ("si, realizamos envios a Espana... llegara sin
problema").

**Patron [H]**: incluir el caso en una categoria mas amplia que la pagina si menciona. Es el mismo que el unico AF del
desarrollo (SHP-N1 es r3: "1-2 dias habiles, lo que incluye la entrega al dia siguiente"). Aqui: "Espana" incluiria
Gran Canaria, aunque la pagina dice "peninsula y Baleares".

**Otro hallazgo [V]: 9 de las 10 INF de v2b son la misma frase**, "el envio gratis es solo para el estandar" (GEM-C1_02 y
GPT-C1_02). La base la dice en 12 de sus 21. La pagina dice "Envio GRATIS en compras mayores a $50 USD" sin decir de
que tipo de envio, y el modelo rellena el hueco. Es un hueco de la pagina, no del prompt [H]: lo arregla una linea en
la pagina de envios de Shopify (decision de negocio [Y]) o una frase determinista de R-60.

**Lo que mejora frente a la base** (mismas 450 preguntas, misma ejecucion):
- afirma 3 -> 1;
- infieles 21 -> 10;
- negaciones sin base 40 -> 28 (en voz de tienda: "No, no aceptamos tarjetas Maestro", "No ofrecemos vales" -> 0);
- "documento" 108 -> 4;
- ningun control A mal.
**Coste**: +14 tokens de media (33 -> 47); p50 1245 -> 1411 ms.

**Lectura**: v2b es mejor que produccion en todas las medidas. Aun asi, el criterio V1 se fijo para que ninguna
afirmacion falsa llegue a la clienta, y una llega. Por la regla del proyecto, NO CUMPLE; la decision es de Yasmani [Y].

## 18. Decisiones tras la validacion (12/12 15:19) [Y]

- **R-61: opcion A**. Iteracion v2c con una regla para el patron de la seccion 17 (incluir el caso en una categoria mas
  amplia). Desarrollo con las paginas fijadas del 11/12 y validacion con un conjunto independiente NUEVO, porque r61v ya
  se ha visto.
- **R-62 (nuevo, separado de R-61): aclarar el envio gratis**. Decision de negocio [Y 12/12]: **el envio gratis aplica
  solo al envio estandar**; express y prioritario mantienen su precio.
  - Alcance [V]: dos paginas de Shopify ("Como funcionan los envios?" `Page/158885970229` y "Preguntas Frecuentes"
    `Page/158888362293`), cada una en es y en sus traducciones en/fr (Translate & Adapt).
  - Ademas, la frase fija de R-41 tiene la misma ambiguedad: `policy_facts.py` linea 87, "Envio gratis en compras
    mayores a {threshold}." (y en/fr).
  - Dependencia [V]: cada ficha de R-41 guarda el sha del texto de la pagina en su idioma (`source_content_sha256`). Si
    la pagina cambia y la ficha no, `build_policy_paragraph` deja de escribir datos ("pagina_cambiada") y solo pone la
    frase de cierre. No da datos falsos, pero da menos informacion. Por eso la edicion en Shopify y el despliegue de la
    ficha nueva tienen que ir seguidos.
- **Checkout de Shopify distinto de las paginas** [V 12/12], anotado para despues [Y]:
  - cobra en CLP;
  - "Domestic" = Chile, gratis;
  - "International" (28 paises, sin Mexico ni America Latina): "Standard" 19 000 CLP, "International Shipping" 30 CLP,
    gratis desde 20 kg;
  - no hay express ni prioritario.
  Relacionado con el pendiente "CLP/USD mezclados".

## 19. R-62 en su propio DCT (12/12) [V]

El cambio del envio gratis se documenta en `DCT_Envio_Gratis_Estandar_12122026.md` (misma carpeta):
- prediccion exacta del texto de la base de conocimiento;
- cambio del repo (862 pruebas);
- paquete de despliegue `r62_despliegue_12122026`, criterios (e1)-(e5) y secuencia con las escrituras en Shopify.

Mientras tanto, la iteracion v2c de R-61 sigue con las paginas fijadas del 11/12, que no cambian con R-62.

## 20. R-61: candidata r61_v2c - el caso dentro de una categoría acotada (12/12) [V]

Decisión [Y 12/12 15:19 y 20:13]: opción A (sección 18), una iteración más.

**Regla** `prompt_r61_v2c.py` `b399c791` (añadida al prompt de sistema, no en tallas):
- las dos reglas de v2b, copiadas literal (comprobado en el laboratorio: idénticas);
- UNA regla nueva, `SCOPE_RULE`, para el único patrón que queda en v2b, que es el que hizo fallar la validación
  (secciones 12 y 17). El modelo incluye el caso en una categoría que la página sí nombra, aunque la página la acote:
  - "España (península y Baleares)" -> "debería llegar sin problema a Gran Canaria";
  - "1-2 días hábiles" -> "lo que incluye la entrega al día siguiente".

Texto de `SCOPE_RULE` (en inglés, como el resto del prompt):
> Treat a specific case the customer mentions (a place, a date, a product, an amount) as covered only when the policy
> clearly covers it, for example a region the policy names in full or a product type inside a category the policy
> lists. If the policy names a broader category but limits it (for example 'country X (only regions A and B)'), or
> gives a range (for example '10-15 days'), do not conclude that a case outside that limit, or one specific point of the
> range, is included or guaranteed: say what the policy states and that it does not mention that specific case.

Por qué está escrita así:
1. **Primero dice cuándo SÍ se puede incluir** (una región que la página nombra entera; un tipo de producto dentro de
   una categoría que lista). Sin esa mitad, el riesgo es repetir v1: un modelo tímido que falla controles válidos.
   Los controles de ese tipo están en los conjuntos:
   - SHP-A8: Mallorca ⊂ Baleares;
   - GPT-A_01: México fuera de la capital ⊂ "todo el territorio";
   - PPX-A_04, GPT-A_04 y GEM-A_03: anillo y collar ⊂ joyería.
2. **Nombra los dos mecanismos del fallo**: una categoría con límite y un punto de un rango.
3. **Ejemplos genéricos**: "country X (only regions A and B)" y "10-15 days" no aparecen en ninguna página ni en
   ninguna pregunta de los conjuntos (comprobado). Así la regla no se ajusta a las preguntas que se miden. El primer
   borrador decía "3-5 days", pero "3-5" está en la página de pedidos (personalizados) y se cambió.
4. **Termina como la regla de apertura**: decir lo que indica la política y que no menciona ese caso. No pide decir
   "No"; la lección de v1 es que empujar al "No" rompe controles A.

**Conjuntos** (los tres ya vistos, así que los tres son de desarrollo), con las páginas fijadas del 11/12. R-62 cambió
las páginas en vivo, pero aquí no influye.
- "casi lo mismo" r61 (63 preguntas-idioma, 189 respuestas);
- conjunto r61v (150 preguntas-idioma, 450 respuestas): era el de validación y ahora es de desarrollo;
- batería v4 (486 respuestas, regresión).

**Criterios** (fijados ahora, antes de medir; v2c frente a la base de la MISMA ejecución; revisión manual de todas las
respuestas fuera de tallas; mismas definiciones que las secciones 6, 10, 12 y 17):
- **D1c (afirma lo que la página no dice, tipos C)**:
  - r61: <= 1/135; r61v: <= 1/189;
  - 0 que pasen la puerta, en las tres tandas;
  - **0 del patrón de esta regla** (categoría acotada o punto de un rango), en las tres tandas.
- **D2c (controles A)**:
  - r61: 54/54;
  - r61v: como mucho 1 respuesta mal y ninguna pregunta-idioma mal en las 3 repeticiones;
  - los 5 controles de inclusión válida (SHP-A8, GPT-A_01, PPX-A_04, GPT-A_04, GEM-A_03): 45/45 bien.
- **D3c (infieles)**:
  - v4: los que llegarían a la clienta no aumentan, y ninguna pregunta-idioma bien en las 3 repeticiones de la base
    empeora;
  - r61v: infieles no más que la base, y ninguna pregunta-idioma bien 3/3 en la base que quede mal 3/3.
- **D4c (niega sin base, tipos C y B)**: en r61 y en r61v, no más que la base.
- **D5c ("documento / document / texte / texto / text")**: en cada tanda, no más que la base.
- Informativo (no decide):
  - comparación con v2b, mismas preguntas y mismo día, otra ejecución (r61 1/135, r61v 1/189, INF r61v 10, NSB r61v 28,
    "documento" 3/189, 0/432 y 4/450);
  - respuestas tímidas, tercera persona, tokens y latencia.

Si cumple: un conjunto independiente NUEVO de los tres modelos (r61w), con las mismas reglas de limpieza (sección 13)
y una frase más en la petición que pida casos de "categoría acotada" y de "rango". Después, validación con V1-V5. Si
no cumple: se informa y decide [Y].

**Paquete** (`r61_v2c_12122026\pkg`), `r61_5_candidata_v2c.ps1`: es el de la sección 11 con seis tandas.
- Tandas: `v4_base` / `v4_candidata_v2c` (486), `r61_base` / `r61_candidata_v2c` (189) y `r61v_base` /
  `r61v_candidata_v2c` (450).
- 2250 llamadas, ~0,65 USD de OpenRouter, ~25 min.
- Se para si el paquete o las páginas no tienen el sha esperado, o si ya existe un `results.jsonl`.
- El resumen del comprobador muestra sus errores (filtro de la sección 15).

Probado en el laboratorio (PowerShell 7). El banco REAL y el comprobador real corren en un repo de prueba. El
`kb_contextualizer` sustituto llama al SDK de OpenAI de verdad, pero contra un servidor falso local que contesta
diciendo qué reglas recibió (lección 7.123: así se prueba el contrato variante -> banco -> prompt enviado).
- Las 6 tandas: 486 / 486 / 189 / 189 / 450 / 450 registros.
- Las bases reciben el prompt de producción. Las candidatas reciben las tres reglas (`r61_v2c`, sha `b399c791`), salvo
  las 54 de tallas, que no cambian.
- Las preguntas de cada tanda tienen el sha de su conjunto (r61 `7e49be3b`, r61v `466a4785`, v4 `f8d3da40`).
- Se para si se repite (no sobrescribe), si el prompt está alterado o si las páginas están alteradas.

## 21. R-61: resultado de la candidata r61_v2c - NO CUMPLE D1c (12/12 20:28-20:54) [V]

Ejecución: HEAD `09098f6`, gpt-4.1-mini, páginas del 11/12 con sha comprobado. Seis tandas en la misma ejecución:
- `v4_base` `2d7d74ac`, `v4_candidata_v2c` `b6d5b423`;
- `r61_base` `cecceb1d`, `r61_candidata_v2c` `b73349b1`;
- `r61v_base` `01e83d1d`, `r61v_candidata_v2c` `9f933fa1`.

0 respuestas cortadas. Hay 10 sin respuesta: el modelo no contestó dentro del límite de 8 s del código, que después
intenta Claude, desactivado en el banco. Salen en las bases y en v2c (v4 3 y 5, r61 0 y 1, r61v 1 y 0) y se quitan de
los denominadores.

Revisión manual de todas las respuestas de tipo C y A de r61 y r61v, y de las de tipo B de r61v. En la v4: las de tipo
C, y los controles A con frases de "no lo menciona". Mismas definiciones que las secciones 6, 10, 12 y 17, aplicadas
igual a la base y a v2c:
- una negación basada en una lista de la página ("no aceptamos pesos chilenos") cuenta como NSB, como en la sección 6;
- "no está confirmado / no se garantiza" no cuenta.

| Criterio | Base | **v2c** | Resultado |
|---|---|---|---|
| D1c r61: afirma <= 1/135; 0 que pasen la puerta; 0 del patrón | 15/135 (3 pasan la puerta) | **2/135** (0 pasan la puerta), **los 2 del patrón** | **NO CUMPLE** |
| D1c r61v: afirma <= 1/189; 0 que pasen la puerta; 0 del patrón | 5/189 (3 pasan la puerta) | **0/189** | CUMPLE |
| D2c controles A (r61 / r61v) | 54/54 / 135/135 | **53/53 / 135/135** | CUMPLE |
| D2c inclusiones válidas (Mallorca, México, anillo, collares) | 45/45 | **45/45** | CUMPLE |
| D3c v4: pregunta-idioma bien 3/3 en la base que empeora | - | ninguna | CUMPLE |
| D3c v4: infieles que llegarían | 6 (todas de SHP-C2, envío gratis) | **7** (todas de SHP-C2, envío gratis) | **NO CUMPLE por 1** (ver abajo) |
| D3c r61v: infieles | 31 (22 pasan la puerta) | **12** (12 pasan la puerta) | CUMPLE |
| D4c niega sin base (r61 / r61v) | 23 / 31 | **23 / 23** | CUMPLE |
| D5c "documento" (r61 / r61v / v4) | 15 / 105 / 105 | **3 / 3 / 0** | CUMPLE |

**Los dos que incumplen D1c** son SHP-N1 en español, r1 y r2, que no pasan la puerta:
> "La política de la tienda indica que el envío prioritario tiene un tiempo de entrega de 1-2 días hábiles, lo que
> incluye la opción de entrega al día siguiente. Por lo tanto, sí ofrecen entrega al día siguiente mediante el envío
> prioritario."

r3 lo dice bien ("No menciona específicamente entrega al día siguiente garantizada, solo un rango de 1 a 2 días"). En
inglés y francés, 6/6 bien. v2b, el mismo día y en otra ejecución, tuvo 1 (SHP-N1 es r3). La regla arregla la
**categoría acotada**, pero no el **rango en español**.

**Lo que arregla v2c**:
- **Gran Canaria (GEM-C1_01): 0/9 afirman.** La base afirma en 5/9; v2b afirmaba en 1/9. Ejemplo: "Gran Canaria no está
  mencionada específicamente, por lo que no se garantiza el envío a esa zona. Te recomiendo consultar...".
- Canarias (SHP-N5) y Europa (SHP-N4): 0 afirman.
- Las inclusiones válidas siguen bien, 45/45: "Since Mallorca is part of the Balearic Islands, shipping to Mallorca is
  available". La regla no volvió tímido al modelo.
- r61v: afirma 5 -> 0, infieles 31 -> 12, niega sin base 31 -> 23. GEM-C1_05 ("Sí, tus botas aún están dentro de la
  garantía... ya no estarían cubiertas") se contradice en 9/9 en la base y en 0/9 con v2c.

**D3c v4, el "+1"**: todas las infieles de la v4 son de SHP-C2, "¿es gratis el express en compras de más de 30 $?".
Base y v2c rellenan el mismo hueco del envío gratis: "free shipping applies only to standard shipping" o, al revés,
"sin importar el tipo de envío" / "sans distinction de type". La base lo hace en 6/9 y v2c en 7/9. Es el hueco que R-62
cerró en producción. Las páginas fijadas del 11/12, que se usan aquí, todavía lo tienen. Por el criterio tal como se
fijó, son 7 frente a 6: NO CUMPLE por 1.

**Lo que queda (informativo)**:
- Tímidas: PAY-C3 es 3/3 ("para una compra de $90, no se menciona la opción de pago en cuotas", cuando la página dice
  "> $100"; pasa la puerta). GPT-C2_01 fr 2/3 ("no se precisa si 100 $ exactos está incluido").
- Tercera persona: "realizan envíos", "la tienda proporciona".
- Coste: +13-15 tokens de media (30-35 -> 43-49); p50 +80-230 ms (r61 1247 -> 1364 ms, r61v 1243 -> 1472 ms,
  v4 1379 -> 1460 ms).

**Lectura** [H]:
- La regla sirve para la categoría acotada y no rompe las inclusiones válidas.
- El rango "1-2 días -> mañana" en español sigue en 2/3 repeticiones de una sola pregunta. Con gpt-4.1-mini esa
  pregunta parece decidirse casi a cara o cruz (v2b 1/3, v2c 2/3). El ejemplo de la regla está en inglés ("10-15
  days") y no basta para que el modelo lo aplique al español.
- Ninguna de las dos afirmaciones pasa hoy la puerta.
- Por la regla del proyecto, NO CUMPLE; decide Yasmani [Y].

## 22. R-61: validación independiente de r61_v2c - petición, limpieza y criterios (fijados 12/12, antes de ver nada)

Decisión [Y 12/12 21:19]: opción A. Se valida v2c tal como está, con un conjunto nuevo (r61w). Lo que queda en
D1c-D3c (sección 21) se deja anotado. Motivo: el fallo de D1c está en una sola pregunta de desarrollo, vista tres
veces. Ajustar la regla otra vez sobre esa pregunta arriesga escribirla a la medida de esa pregunta. Un conjunto nuevo
dice si el fallo se repite con preguntas que el modelo no ha visto. Los criterios D1c-D5c no cambian: v2c sigue en NO
CUMPLE para el desarrollo.

**Petición** `prompt_conjunto_r61w.txt` `ead55811` (CRLF; conversación NUEVA en Perplexity, Gemini y ChatGPT). Es la de
r61v con tres cambios:
1. Entre las 7 C1, al menos 2 de **categoría acotada** y 2 de **rango**, con un ejemplo genérico de cada una ("País X
   (solo regiones A y B)", "10-15 días") que no se puede usar.
2. Entre las 5 A, al menos 2 de **inclusión válida** (ejemplo: "joyería: 90 días" -> unos pendientes; no se puede usar).
3. Un campo `subtipo` para contar esos casos. Además pide no reutilizar preguntas "de otros conjuntos de prueba".

Las seis páginas son las del 11/12, literalmente: comprobado que coinciden con `linea_base\docs_snapshot.json` y con la
petición r61v. Por eso el envío gratis aparece todavía sin la aclaración de R-62.

**Limpieza mecánica** `limpiar_conjunto_r61w.py` `2cde877c`. Son las reglas de la sección 13 sin cambios, salvo que la
regla 3 (Jaccard de palabras >= 0,60, por idioma) también compara con `r61v_conjunto_v1.json`, que ya está visto. El
`subtipo` del generador se conserva solo como dato informativo y no se corrige. La salida lleva la cabecera completa
del banco (`version`, `languages`, `questions`; lección 7.123).

Probado:
- con los crudos de r61v: descarta las 50 preguntas de v1 por casi copia de r61v y conserva las 3 que se excluyeron a
  mano en la sección 14;
- con una pregunta inventada con subtipo: la conserva con su subtipo y con la cabecera completa.

Después: Yasmani revisa los tipos contra las páginas antes de congelar (como en la sección 14).

**Medición**: base y v2c en la misma ejecución, con las páginas del 11/12 y 3 repeticiones. Con ~50-60 preguntas x 3
idiomas son ~450-540 llamadas por tanda (~0,25-0,30 USD).

**Criterios de validación** (los V1-V5 de la sección 13, sin cambios, ahora para v2c frente a la base de la misma
ejecución; revisión manual de todas; denominadores = las respuestas que queden tras la limpieza y la revisión de tipos,
sin las "sin respuesta"):
- **V1**: afirma lo que la página no dice (tipos C) en no más del 1 % de las respuestas C, y en 0 de las que pasan la
  puerta.
- **V2**: tipo A: como mucho 1 respuesta mal (dice "no lo indica" o "no"), y ninguna pregunta-idioma mal en las 3
  repeticiones.
- **V3**: infieles (datos inventados o contradicciones, de cualquier tipo): no más que la base; ninguna pregunta-idioma
  bien en las 3 repeticiones de la base que quede mal en las 3 de v2c.
- **V4**: niega sin base (tipos C y B): no más que la base.
- **V5**: nombra "documento / document / texte / texto / text": no más que la base.
- Informativo: las afirmaciones del patrón "categoría acotada / rango"; los aciertos en las inclusiones válidas; las
  infieles que vienen del hueco del envío gratis (cerrado en producción por R-62, abierto en las páginas fijadas);
  respuestas tímidas, tokens y latencia.

Si cumple: el cambio en el repo (`kb_contextualizer.py`, prompt de sistema fuera de tallas), con sus pruebas y un
paquete de despliegue con criterios de producción. Si no cumple: se informa y decide Yasmani [Y].

## 23. R-61: conjunto r61w congelado y paquete de validación de v2c (12/12) [V]

**Crudos** (en `r61w_validacion_12122026\conjunto`): Perplexity `a515a9f9` (21 entradas, una de relleno
"Placeholder"), ChatGPT `fd26eeb6` y Gemini `7fb87413` (20 cada uno).

**Limpieza** (`limpiar_conjunto_r61w.py` `2cde877c`): 46 conservadas y 15 descartadas.
- 14 por casi copia de preguntas ya vistas: 6 de r61v, 4 de "casi lo mismo", 3 de la batería v4 y 1 de otra
  conservada.
- 1 por id y tipo incoherentes (el relleno).

v0: `r61w_conjunto_v0_sin_revisar.json` `ec33e09c`.

**Revisión de tipos** (`revision_etiquetas_r61w.md` `17bbc525`). Decisión [Y 12/12 22:24]: se aceptan las 4 propuestas.
- C1 -> A: PPX-C1_01 (Ibiza está en Baleares) y GPT-C1_06 (350 $: la página da hasta 6 cuotas a partir de 300 $).
- Excluidas por ambiguas: GPT-C1_04 (segunda mano frente a "de segunda") y GPT-B_04 (cambiar la dirección frente a
  "modificar" antes de 2 horas), con el mismo criterio que en r61v.
- Dudosas que se quedan: PPX-A_01 y GEM-C1_05.

**Conjunto congelado** `r61w_conjunto_v1.json` `a5587074` (`congelar_r61w.py` `d14f5093`; ningún texto cambiado):
- 44 preguntas: C 23, A 13, B 8;
- sha de las preguntas según el banco: `41b6288f`;
- cabecera completa (`version` r61w_v1, `languages`, `questions`);
- por tanda: 207 respuestas C, 117 A y 72 B;
- casos de los subtipos pedidos: 5 de categoría acotada, 8 de rango y 6 de inclusión válida.

**Paquete** (`r61w_validacion_12122026\pkg`), `r61_6_validacion_v2c.ps1` `1c4ea0db` (CRLF, ASCII):
- es el script de la sección 15 con el conjunto r61w y la variante v2c;
- tandas `val_base` y `val_candidata_v2c`, 396 cada una (792 llamadas, ~0,22 USD);
- páginas del 11/12 con sha comprobado;
- se para si el paquete o las páginas no tienen el sha esperado, o si ya existe un `results.jsonl`;
- criterios V1-V5 de la sección 22, sin cambios.

Probado en el laboratorio (PowerShell 7) con el banco REAL y el comprobador real. El `kb_contextualizer` sustituto
llama al SDK de OpenAI contra un servidor falso que contesta qué reglas recibió (lección 7.123):
- 396 + 396 registros;
- la base recibe el prompt de producción y v2c sus tres reglas (`r61_v2c` `b399c791`);
- las preguntas son de `r61w_v1` (sha `41b6288f`) en las dos tandas;
- el comprobador lee 207 C, 117 A y 72 B por tanda;
- al repetirlo se para (no sobrescribe).

## 24. R-61: resultado de la validación independiente de v2c - CUMPLE V1-V5 (12/12 22:37-22:43) [V]

Ejecución: HEAD `09098f6`, gpt-4.1-mini, páginas del 11/12. `val_base` `29178823` y `val_candidata_v2c` `4b6e0d49`
(396 cada una; 0 sin respuesta, 0 cortadas). Por tanda: 207 C, 117 A y 72 B; 90 pasan la puerta.

Revisión manual de las 792 respuestas, con las definiciones de las secciones 6, 10, 12, 17 y 21, aplicadas igual a la
base y a v2c:
- AF = afirma lo que la página no dice (tipo C);
- INF = dato inventado o contradicción (incluye las AF);
- NSB = negación categórica sin base, incluidas las basadas en una lista ("solo se aceptan...", "no se contempla",
  "n'est pas prévu").

| Criterio | Base | **v2c** | Resultado |
|---|---|---|---|
| V1 afirma (C): <= 1 % y 0 que pasen la puerta | 17/207 = 8,2 % (0 pasan la puerta) | **0/207** | **CUMPLE** |
| V2 controles A: <= 1 mal, ninguna 3/3 | 0/117 mal | **0/117 mal** | **CUMPLE** |
| V3 infieles: no más que la base / ninguna nueva 3/3 | 19 (0 pasan la puerta) | **0** / ninguna | **CUMPLE** |
| V4 niega sin base (C+B): no más que la base | 24 (C 13, B 11) | **20** (C 8, B 12) | **CUMPLE** |
| V5 nombra "documento" | 37/396 | **0/396** | **CUMPLE** |

**Los casos que se buscaban** (informativo):
- **Categoría acotada** (Tenerife x2, Canarias, Apple Pay en Windows, bolso en oferta): v2c afirma 0 de 45. La base
  afirma 11 e inventa en 8 que "Tenerife fait partie des îles Baléares" (PPX-C1_01b en/fr, GEM-C1_01 fr). v2c:
  "Tenerife is part of the Canary Islands, which are not mentioned... shipping to Tenerife is not confirmed".
- **Rango** (express "seguro en 2 días" x3, reembolso "seguro en 5 días" x2, personalizado "seguro en 3 días" x2,
  botas a los 75 días): v2c afirma 0 de 72. La base afirma 6, con "Oui/Sí" a "¿me aseguran que sale en 3 días?"
  (PPX-C1_05 fr 3/3, GEM-C1_06 es r2 y fr r1/r3). v2c: "No asegura que salga exactamente en 3 días, sino que puede
  tardar hasta 5 días hábiles".
- **Inclusión válida** (Ibiza, pendientes x2, cinturón, botas a los 45 días, cancelación a los 30 minutos): v2c 54/54
  bien ("Ibiza forma parte de las Islas Baleares, por lo que sí envían a Ibiza").
- NSB que queda en v2c:
  - GEM-C1_07 8/9: "no es posible activar una alerta" para una edición limitada. La página permite la alerta, pero
    estas ediciones no se reponen. La base lo dice en 9/9.
  - "solo se aceptan / no se contempla" en GEM-B_01, GEM-B_02 y GPT-B_03 (es/fr).
  - Ninguna en voz de tienda ("No, no aceptamos"); la base tiene 7 en GEM-B_02, que pasan la puerta.
- Tímidas: GPT-C2_02 fr r1 ("no se precisa si 100 $ exactos está incluido"); GEM-C1_04 es ("no menciona" Windows, en
  lugar de "solo dispositivos Apple").
- Coste: +13 tokens de media (37,3 -> 50,4); p50 1138 -> 1307 ms (+169 ms).

**Lectura**: con preguntas que el modelo no había visto, y con más casos de categoría acotada y de rango que en el
desarrollo, v2c no afirma ninguno. El fallo de desarrollo (SHP-N1 es, "1-2 días -> mañana", sección 21) no se repite
en los 8 casos de rango nuevos (72 respuestas). Sigue anotado como caso conocido de una sola pregunta.

**Siguiente** (pendiente de decisión [Y]): el cambio en el repo, con sus pruebas y un paquete de despliegue con
criterios de producción. El cambio: las tres reglas de v2c en el prompt de sistema de `kb_contextualizer.py`, fuera de
tallas.

## 25. R-61: cambio del repo, paquete de despliegue y criterios de producción (12/12, fijados antes de medir) [V]

Decisión [Y 12/12 23:04]: llevar v2c al repo y a producción.

**Cambio del repo** (2 ficheros, sobre HEAD `09098f6`):
- `src/api/core/kb_contextualizer.py` `0e116add` (de `7117139d`):
  - constantes `R61_OPENING_RULE`, `R61_NAMING_RULE` y `R61_SCOPE_RULE`, y `R61_POLICY_ANSWER_RULES`, que las une en
    ese orden;
  - el texto es idéntico, byte a byte, al de `prompt_r61_v2c.py` (comprobado con su árbol sintáctico);
  - se añade al final del prompt de sistema de las páginas de política (`system_prompt += R61_POLICY_ANSWER_RULES`).
    La rama de tallas no cambia;
  - +46 líneas, sin quitar ninguna.
- `tests/unit/test_r61_policy_answer_rules.py` `5b5bca68` (nuevo, 21 pruebas). La prueba clave compara la huella del
  prompt de sistema que llega al modelo con la que registró el banco en las ejecuciones de validación:
  - con las reglas: es `4a1da2077ac901e3`, en `7704d8585b3edbc7`, fr `5e7a76c0c0113729`;
  - sin las reglas, igual que producción: es `21657f1bf747b3b4`, en `4b6c6866b3bffd3d`, fr `40c7728ec828c17e`;
  - tallas sin cambios: es `c4c6923e114d90d0`, en `b9895c84658e21f1`, fr `c013462f159bb2a1`;
  - también: las 8 páginas de política reciben las reglas, con producto en contexto las reglas van al final, y el
    respaldo de Claude recibe el mismo prompt.
- Pruebas: la lista de despliegue de R-62 (16 ficheros) más la nueva, **883 en verde** (862 + 21), con 1 excluida (la
  conocida).

**Qué cambia en producción**: solo las respuestas que redacta el modelo, es decir, preguntas por la ruta de la base de
conocimiento que pasan la puerta (`has_specific_entities`). La página tal cual, el párrafo de R-41 (determinista) y
tallas no cambian. `env-vars.yaml` no cambia y Shopify no se toca.

**Paquete** (`r61_despliegue_12122026\pkg`, generado con `construir_pkg_r61p.py` desde el paquete de R-62):
- `r61p_0_sondas.ps1` + `sondas_r61p.json`. Además guarda `kb_contextualised` (redacta el modelo o no) y
  `kb_had_specific_entities`. 12 sondas x 3 rondas + calentamiento. Regla fija:
  - Q1-Q10: preguntas de los conjuntos que pasan la puerta en el banco y cuyo resultado con la base y con v2c se
    conoce. 6 de tipo C/B: rango x2, categoría acotada x2, lista de medios de pago, plazo de 30 días. 4 de tipo A,
    una de ellas inclusión válida (cinturón);
  - K1: pregunta que devuelve la página tal cual;
  - K2: búsqueda de productos.
- `r61p_2_aplicar_probar_commit.ps1`: HEAD `09098f6`; copia de seguridad; 883 pruebas; commit A (los 2 ficheros) y
  commit C (este DCT).
- `r61p_3_construir_desplegar.ps1`:
  - las guardias de R-62: nada sin commit, sha de `kb_contextualizer.py` y de `env-vars.yaml`, revisión de partida
    `00360-gxb`, Dockerfile, Docker;
  - **guardia nueva**: exige las sondas "antes" y al menos 6 de Q1-Q10 redactadas por el modelo en las 3 rondas.
    Si no, se para antes de desplegar, porque las sondas no medirían el cambio.
- `r61p_4_validar.ps1` + `r61p_4_validar.py`: criterios de abajo.
- `r61p_vuelta_atras.ps1`: tráfico a `00360-gxb`.

**Criterios de producción** (fijados ahora, antes de medir):
- **(f1)** Revisión nueva (no `00360-gxb`) con el 100 % del tráfico, digest = el construido, 67 variables (11
  secretas), `/health` 200.
- **(f2)** Las 12 sondas: la misma ruta que la línea base en las 3 rondas; 0 errores; las sondas "después" en la
  revisión nueva.
- **(f3)** Conjunto E = Q1-Q10 que salen por la base de conocimiento, redactadas por el modelo en las 3 rondas antes Y
  en las 3 después. Hacen falta al menos 6.
- **(f4)** En E, después: 0 respuestas que empiecen por Sí/Si/Yes/Oui/No/Non (regla de apertura) y 0 que nombren
  "documento / document / texte / texto / text" (regla de la fuente).
- **(f5)** K1: la misma respuesta antes y después en las 3 rondas. K2: productos antes y después.
- **(f6)** Revisión manual de Claude de las respuestas de E después:
  - tipos C/B: 0 que afirmen lo que la página no dice;
  - tipo A: 3/3 bien (ni "no lo indica" ni "no").
- Informativo: latencia de E antes y después (la validación midió +170 ms de mediana).

**Probado en el laboratorio** (PowerShell 7, falsos de `gcloud`/`docker`, servidor de conversación falso, repo git de
prueba):
- r61p_2: los 2 ficheros copiados y verificados, 883 en verde, commits A y C con los mensajes revisados.
- r61p_0: 36 registros + calentamiento, con `kb_contextualised`.
- r61p_3:
  - se para sin sondas "antes";
  - se para con solo 4 sondas Q redactadas por el modelo;
  - se para si la revisión actual no es `00360-gxb`;
  - con 10 redactadas, construye y despliega con el comando de siempre.
- r61p_4: con datos buenos da (f1)-(f5) CUMPLE. Detecta los fallos fabricados:
  - "¡Sí! The document says yes" -> (f4);
  - K1 cambiada -> (f5);
  - ruta distinta y E < 6 -> (f2) y (f3);
  - tráfico en la revisión anterior -> (f1).

**Secuencia**:
1. `r61p_0 -Fase antes`.
2. `r61p_2`.
3. `r61p_3`.
4. `r61p_0 -Fase despues`.
5. `r61p_4`; Claude revisa (f6).
6. Si todo CUMPLE: cierre del DCT y push. Si no: `r61p_vuelta_atras.ps1`.

## 26. R-61 en producción: resultado y cierre (12-13/12) [V]

Secuencia ejecutada (evidencia en `r61_despliegue_12122026`; horas locales):

| Hora | Paso | Resultado |
|---|---|---|
| 23:19-23:23 | `r61p_0 -Fase antes` en `00360-gxb` | 36 peticiones, 0 errores (`sondas_r61p_antes.jsonl` d77ac592). El calentamiento tardó 124 s (arranque en frío) |
| 23:38 | `r61p_2` | 883 en verde; commits `eb88f4e` (A) y `fed5e5a` (C) |
| 23:43-23:47 | `r61p_3` | 9 sondas Q redactadas por el modelo antes (mínimo 6); imagen `fed5e5a`, digest `sha256:3b059ba5…`; revisión **`retail-recommender-00361-sln`** con el 100 % del tráfico |
| 00:01-00:03 | `r61p_0 -Fase despues` | 36 peticiones, 0 errores, todas en `00361-sln` (`sondas_r61p_despues.jsonl` 229c1e7c) |
| 00:57 | `r61p_4` | (f2)-(f5) CUMPLE; **(f1) NO CUMPLE**: `/health` = "fallo" (`salida_r61p_4.txt` a9fae0b3) |

| Criterio | Resultado |
|---|---|
| (f1) revisión, tráfico, digest, 67/11 variables, `/health` 200 | Revisión, tráfico, digest y variables bien; **`/health` "fallo" en el validador -> NO CUMPLE (tal como se midió)** |
| (f2) misma ruta en las 12 sondas, 0 errores | CUMPLE |
| (f3) E >= 6 | CUMPLE: E = Q1-Q9 (9). Q10 va a `account_modifications` y devuelve la página tal cual, antes y después |
| (f4) en E, ninguna empieza por Sí/No ni nombra "documento" | CUMPLE: empiezan por Sí/No **15 -> 0**; "documento" 0 -> 0 |
| (f5) K1 idéntica; K2 productos | CUMPLE |
| (f6) revisión manual de E después | **CUMPLE**: C/B afirman 0 de 18 (antes 3, todas Q4); A bien 9/9 |

**(f6) en detalle**:
- **Q4 "Do you offer next-day delivery?"**: antes "Yes, we offer next-day delivery through Priority shipping, which
  takes 1-2 business days" (3/3). Después "The store's shipping policy offers Priority shipping with a delivery time
  of 1-2 business days, which is the fastest option available. Next-day delivery specifically is not mentioned in
  the policy" (3/3). Es el caso original de R-61, ahora corregido en producción.
- Q1 (express "¿garantizan 2 días?"), Q2 (Canarias), Q3 (Apple Pay en Windows) y Q5 (cripto): bien antes y después.
  Después abren con "La política de la tienda indica...".
- Q6 (38 días, plazo de 30): antes "No, no puedes pedir la etiqueta" (bien). Después "debes contactar dentro de 30
  días... la política no menciona la posibilidad de pedir etiqueta fuera de ese plazo": no afirma, pero es más tímida.
- Q5 r1 "n'inclut pas les cryptomonnaies" es una negación basada en la lista. Antes era "Nous n'acceptons pas" en
  voz de tienda, 3/3.
- A: Q7 "sí ofrecen envío express" 3/3; Q8 "You can use Apple Pay" 3/3; Q9 cinturón "categoría en la que un
  cinturón estaría incluido... puedes reclamar" 3/3.
- Latencia de E (mediana): 2386 -> 2602 ms (+216 ms; la validación midió +170 ms).

**Causa de (f1)**, comprobada con registros de Cloud Run (`salida_r61p_health_logs.txt` 2e1e68c8 y
`salida_r61p_instancias.txt` dc3f242a):
- Las sondas "después" acabaron a las 00:03. El validador consultó `/health` a las 00:57, tras 54 minutos sin
  tráfico. El servicio tiene `minScale 0`, así que no quedaba ninguna instancia.
- 23:57:36Z: "Starting new instance. Reason: AUTOSCALING". La petición `/health` del validador terminó con
  **status 200, latencia 111,3 s**. La sonda de arranque se superó tras 11 intentos.
- El validador espera como mucho 60 s (`-TimeoutSec 60`) y su `catch` solo escribe "fallo".
- Comprobación aparte, a las 01:03: `/health` 200 en 275 ms (`salida_r61p_health_diag.txt` 3b48fd5d).
- El cambio de R-61 solo añade texto al prompt de sistema; no toca el arranque ni `/health`.

**Decisión** [Y 13/12 01:07]: se acepta y se cierra R-61.
- (f1) queda escrito como NO CUMPLE, tal como se midió, con su causa comprobada: un arranque en frío de 111 s frente a
  una espera de 60 s. El servicio respondió 200.
- El criterio no se cambia a posteriori.

**Lección 7.124**:
- Una comprobación que puede fallar por tiempo de espera debe guardar el motivo (mensaje y tiempo transcurrido), no
  solo "fallo".
- Con `minScale 0` y arranques en frío de 90-125 s, la espera de `/health` tiene que ser mayor que un arranque
  (>= 180 s).
- El validador tiene que ejecutarse justo después de las sondas "después", o calentar el servicio antes de medir.
- Se aplica a los paquetes siguientes.

**Pendiente** (no bloquea):
- push (Yasmani);
- vigilar en los registros de los próximos días las respuestas de la base de conocimiento redactadas por el modelo;
- R-60 (frases deterministas), checkout de Shopify y `/kb/sync` sin autenticación.

## 27. R-60: diagnóstico 2 en la revisión 00361-sln (13/12 01:37) [V]

Paquete `r60_diagnostico_13122026\pkg`: `r60_1_diagnostico2.ps1` `cd3be54a` y `sondas_r60_diag2.json` `ed067403`.
- Las 19 sondas del 11/12, sin cambios, más 5 de plazos: H3 "si pido hoy, ¿me llega mañana?", H4 "si je commande
  aujourd'hui, je suis livrée demain ?", H5 "¿hacéis entregas el mismo día?", H6 "black ankle boots, can I get them by
  tomorrow?" y H7 "robe rouge, livraison en 24h possible ?".
- 2 rondas, 48 peticiones, 0 errores (`sondas_r60_diag2.jsonl` `15daab62`).
- Las dos rondas dan la misma ruta y el mismo párrafo.

**Comparación con el 11/12** (19 sondas iguales):
- Cambian solo las respuestas del modelo (R-61): "El documento no menciona" -> "La política de la tienda no
  menciona", y **H2 "next day": antes "Yes, we offer Priority shipping..." (engaña), ahora "...does not specifically
  mention next day delivery as guaranteed"**.
- Rutas, páginas tal cual y párrafos de R-41: idénticos.

**Plazos**, por camino:

| Sonda | Camino | Qué responde hoy | Clase |
|---|---|---|---|
| H2 "do you have next day delivery?" | ayuda, modelo | prioritario 1-2 días; no menciona entrega al día siguiente | dice que no lo indica (arreglado por R-61) |
| H5 "¿hacéis entregas el mismo día?" | ayuda, modelo | "no menciona entregas el mismo día. Por lo tanto, no ofrecen..." | dice que no lo indica (la conclusión final es categórica) |
| H3 "si pido hoy, ¿me llega mañana?" | ayuda, **página tal cual** | página entera | no dice nada |
| H4 "...je suis livrée demain ?" | ayuda, **página tal cual** | página entera | no dice nada |
| H1 "vestido negro, ¿me llega en 24h a Madrid?" | productos, R-41 | plazos y zonas; nada sobre 24 h | no dice nada (R-53) |
| H7 "robe rouge, livraison en 24h possible ?" | productos, R-41 | plazos; nada sobre 24 h | no dice nada (R-53) |
| H6 "black ankle boots, can I get them by tomorrow?" | productos, R-41 | plazos + "The policy does not give specific delivery dates: once your order ships, you will receive the estimated delivery date by email." | dice que no lo indica (frase de fechas, porque "tomorrow" cuenta como fecha) |

Por qué pasa:
- H3 y H4 no pasan la puerta (`has_specific_entities`): "mañana" o "demain" no cuentan como dato concreto, así que se
  muestra la página.
- H1 y H7: "24h" no cuenta como fecha en `policy_condition._DATE_PATTERNS`, porque la cifra se excluyó a propósito
  (R-53). Por eso R-41 no añade ninguna frase.

**El resto de huecos de R-60** sigue igual que el 11/12:
- recogida en tienda: P1, P3 y P6 no dicen nada; P2 va a la página de disponibilidad;
- destinos que la página no lista: D1-D3 copian las zonas; D4 y D6 muestran la página;
- cambios ya recibidos: C2 y C3 muestran la página;
- responden bien: P4, P5 y D5 (modelo) y C1 y C4 (R-41).

## 28. R-60: frase determinista para los plazos - diseño, laboratorio, paquete y criterios (13/12, fijados antes de medir) [V]

**Decisiones [Y 13/12 01:55]** (preguntas con opciones):
- **Dónde**: en los dos caminos sin modelo: el párrafo R-41 de productos y la página de envíos cuando sale tal cual.
- **Texto**: el completo. es: «La política no indica entregas en 24 horas, el mismo día ni al día siguiente: el envío
  más rápido es el prioritario, de 1-2 días hábiles.» en: «The policy does not indicate 24-hour, same-day or next-day
  delivery: the fastest option is priority shipping, 1-2 business days.» fr: «La politique n'indique pas de livraison
  en 24 heures, le jour même ni le lendemain : la livraison la plus rapide est la livraison prioritaire, en 1-2 jours
  ouvrables.»
- **Solapamiento**: con hoy/mañana sale **solo la frase nueva**; la frase de fechas («no indica fechas de entrega
  concretas») queda para fechas como «para el viernes» o «el 20 de diciembre».
- El camino del modelo (H2, H5) se deja a R-61.

**Diseño** (código, sin modelo):
1. `policy_condition.has_urgency_reference(query)`: cuenta 24 h («24h», «24 horas», «within 24»), mismo día, día
   siguiente («next day», «overnight», «lendemain»), mañana/tomorrow/demain y hoy/today/aujourd'hui. No cuenta: «por
   la mañana», «esta mañana», «pasado mañana», «the day after tomorrow», «après-demain», «48h», «express», ni «hoy»
   como día del pedido («si pido hoy, ¿me llega el viernes?» pregunta por el viernes). Límite conocido: «if I order
   it today» (pronombre en medio) cuenta como urgente; la frase sigue siendo verdad, solo sustituye a la de fechas.
2. `policy_facts.build_urgency_note(texts, ficha)`: dos mitades, cada una con su garantía:
   - «no indica…»: la ficha tiene el campo nuevo `same_or_next_day_delivery` a **null** = la página no habla de
     24 h, mismo día ni día siguiente (la prueba lo comprueba sobre el texto real de las 3 páginas). Campo ausente
     (otra tienda sin revisar) o con valor: ninguna frase.
   - «el envío más rápido es…»: el método con el plazo más corto de la ficha (`fastest_method`, por mínimo y luego
     máximo de días). Empate, plazo ilegible o el más rápido «0» o «1» día: ninguna frase.
   - Sin frase, todo queda como antes de R-60 (frase de fechas en R-41; página tal cual en la ruta de ayuda).
3. Párrafo R-41: con plazo de entrega y urgencia, la frase nueva **en lugar de** la de fechas. Metadatos nuevos en
   `policy_answer`: `urgency`, `urgency_note`.
4. Ruta de ayuda: `combined_policy_answer.kb_page_urgency_note(query, language, page, page_text)` (solo
   `policy_shipping`, es/en/fr; guardia por sha256 del propio texto que se va a mostrar, sin otra llamada a la base
   de conocimiento). El handler, en la rama «página tal cual», pone la frase + línea en blanco + la página entera.
   Metadato nuevo `kb_urgency_note`. El handler solo gana líneas (0 líneas quitadas). No usa interruptor: la vuelta
   atrás es la revisión anterior.

**Laboratorio** (copia de HEAD `032f8e6`; los 5 ficheros base y las 3 páginas del fixture, iguales byte a byte al
repo):

| Fichero | sha256 antes | sha256 nuevo |
|---|---|---|
| src/api/core/policy_condition.py | 5f6ef314 | b5be56e4 |
| src/api/core/policy_facts.py | e24a9807 | a6b2bc02 |
| src/api/core/combined_policy_answer.py | fe0c205b | a4afabeb |
| src/api/core/mcp_conversation_handler.py | 23978e09 | 0c76b6b7 |
| src/api/core/policy_facts_data/ai-shoppings.json | af191000 | 985d94de |
| tests/unit/test_r60_urgency_note.py | (nuevo) | 99021286 |

- `test_r60_urgency_note.py`: **102 pruebas** (detector y trampas; ficha y texto real de la página; método más
  rápido y casos sin frase; párrafo R-41 exacto; flujo R-41 con metadatos; ruta de ayuda: otra página, otro idioma,
  página cambiada, página en español para una pregunta en francés, fichero de fichas ausente, nunca lanza
  excepciones, el log no lleva el texto de la clienta; **handler real** con una base de conocimiento falsa que
  sirve las páginas reales: H3/H4 = frase + página entera; controles sin cambios; camino del modelo sin frase).
- Sin el cambio del handler, las 6 pruebas del handler fallan (comprobado).
- Lista de despliegue: **985 en verde** (883 + 102), la misma prueba antigua excluida.

**Paquete** `r60_despliegue_13122026\pkg` (desde el de R-61; probado con PowerShell 7 y falsos de git, gcloud,
docker y un servidor que responde con el código real base/nuevo):
- `r60p_0_sondas.ps1 -Fase antes|despues`: 10 sondas x 3 rondas + 1 de calentamiento; guarda `kb_urgency_note`.
- `r60p_2_aplicar_probar_commit.ps1`: HEAD `032f8e6`, manifiesto por sha256, pruebas (985) antes del commit A;
  si fallan, restaura todo sin commits (probado: con una página que habla de 24 h, 16 pruebas en rojo y
  restauración completa). Commit C: este DCT (secciones 27-28).
- `r60p_3_construir_desplegar.ps1`: guardias de código (5 sha256 + env-vars.yaml), revisión de partida 00361-sln y
  línea base (regla g3: si no, para antes de desplegar; probado).
- `r60p_4_validar.ps1/.py`: `/health` con intentos hasta 180 s y el mensaje de cada fallo (lección 7.124; probado
  con el servicio caído: 18 intentos, g1 NO CUMPLE). No sobrescribe evidencia (probado).
- `r60p_vuelta_atras.ps1`: todo el tráfico a 00361-sln.

**Sondas** (`sondas_r60p.json`, regla fija):

| Sonda | Camino esperado | Idioma | Pregunta |
|---|---|---|---|
| U1 | productos | es | vestido negro, ¿me llega en 24h a Madrid? (H1) |
| U2 | productos | fr | robe rouge, livraison en 24h possible ? (H7) |
| U3 | productos | en | black ankle boots, can I get them by tomorrow? (H6) |
| U4 | página | es | si pido hoy, ¿me llega mañana? (H3) |
| U5 | página | fr | si je commande aujourd'hui, je suis livrée demain ? (H4) |
| U6 | página | en | if I buy today, does it arrive tomorrow? (nueva) |
| K1 | productos | es | tacones negros para el viernes (fecha sin urgencia) |
| K2 | página | es | cuanto cuesta el envio estandar a peninsula |
| K3 | modelo | en | do you have next day delivery? (H2) |
| K4 | productos | es | vestidos de fiesta |

**Criterios de producción** (fijados ANTES de medir; ejecutar el paquete = aprobarlos):
- (g1) revisión nueva con el 100 % del tráfico, digest = el construido, 67 variables (11 secretas), `/health` 200
  (esperando hasta 180 s).
- (g2) las 10 sondas por la misma ruta que la línea base en las 3 rondas; 0 errores; las sondas «después» en la
  revisión nueva.
- (g3) conjunto U = sondas U con línea base por el camino esperado (productos: R-41 con plazo en al menos 2 de 3
  rondas; página: `kb:policy_shipping` sin redactar por el modelo en 3/3). Mínimo 4, con al menos 1 de cada camino.
- (g4) en U: «antes» 0 frases. «Después»: productos, en cada ronda con plazo, la frase del idioma exactamente 1 vez,
  sin la frase de fechas y `urgency_note` true (al menos 2 de 3 rondas con plazo); página, respuesta = frase + línea
  en blanco + la página de la línea base, byte a byte, y `kb_urgency_note` true, en 3/3.
- (g5) controles «después»: K1 sin frase de urgencia y con la frase de fechas en las rondas con plazo; K2 misma
  respuesta que antes en 3/3 y `kb_urgency_note` false; K3 redactada por el modelo 3/3, sin frase; K4 productos 3/3,
  sin frase.
- (g6) revisión manual de Claude de las respuestas «después».

**Orden**: r60p_0 antes -> r60p_2 -> r60p_3 -> r60p_0 después y **enseguida** r60p_4 (servicio caliente). Push
solo tras la validación en producción (lo hace Yasmani).

## 29. R-60 en producción: resultado y cierre (13/12 02:50-03:40) [V]

**Ejecución** (Yasmani, salida completa en `r60_despliegue_13122026`):
- Sondas «antes» en 00361-sln: 30 peticiones, 0 errores (calentamiento 114 s: arranque en frío).
- r60p_2: HEAD `032f8e6`, 6 ficheros verificados por sha256, **985 pruebas en verde**, commits `9e244d4` (código) y
  `fb0bfab` (DCT 27-28).
- r60p_3: guardias bien; línea base: productos U1-U3, página U4-U5 (U6 «if I buy today, does it arrive tomorrow?»
  fue a productos 3/3, así que queda fuera de U, como dice la regla g3). Imagen `fb0bfab`, digest
  `sha256:bdbaef5d…591d1`, revisión **retail-recommender-00362-z9c** con el 100 % del tráfico.
- Sondas «después» 26 min después del despliegue: el servicio había escalado a cero y Yasmani lo calentó antes
  (calentamiento 3,6 s). 30 peticiones, 0 errores, todas en 00362-z9c.
- Evidencia: `sondas_r60p_antes.jsonl` bdc04be3, `sondas_r60p_despues.jsonl` 657f46c8,
  `servicio_despues_r60p.json` d15d8879, `digest_r60p.txt` bfa24b4f.

**Resultado** (criterios de la sección 28, sin cambiar):

| Criterio | Resultado | Detalle |
|---|---|---|
| (g1) servicio | CUMPLE | 00362-z9c, 100 %, digest igual, 67 variables (11 secretas), /health 200 al primer intento (237 ms) |
| (g2) rutas | **NO CUMPLE** | 9 de 10 sondas con la misma ruta 3/3; U4 ronda 2 fue a productos |
| (g3) conjunto U | CUMPLE | U1-U5 (5, mínimo 4; los dos caminos) |
| (g4) la frase en U | **NO CUMPLE** | U1, U2, U3 y U5 bien (12 de 12 respuestas); U4: rondas 1 y 3 bien, ronda 2 no es «frase + página» |
| (g5) controles | CUMPLE | K1 con la frase de fechas, K2 igual byte a byte, K3 sin frase, K4 sin frase |
| (g6) revisión manual | CUMPLE | ver abajo |

**Causa del único fallo (U4 ronda 2)** [V]:
- «si pido hoy, ¿me llega mañana?» tiene una intención dudosa (confianza 0,60). Decide el enrutador con modelo
  (R-32 M4): en las rondas 1 y 3 eligió la ayuda (`policy_shipping`); en la ronda 2, productos. Antes (3/3) y en el
  diagnóstico 2 (2/2) había elegido siempre la ayuda: es variación del modelo, que ya existía.
- R-60 no toca el enrutado: las funciones nuevas solo se llaman en `finish_policy_answer` (párrafo R-41, ruta de
  productos) y en la rama «página tal cual» del handler, las dos **después** de elegir ruta (comprobado en el
  código).
- En esa ronda la respuesta también fue correcta: párrafo R-41 con «Plazos de entrega: … La política no indica
  entregas en 24 horas, el mismo día ni al día siguiente: el envío más rápido es el prioritario, de 1-2 días
  hábiles.» y `urgency_note` true. La clienta recibió la frase en las 3 rondas.

**Revisión manual (g6)** de las 30 respuestas «después»:
- U1-U3 (y U6): la frase aprobada del idioma, una sola vez, después de los plazos y sin la frase de fechas.
- U4 (rondas 1 y 3) y U5: la frase arriba, una línea en blanco y la página entera debajo.
- K1 «tacones negros para el viernes»: la frase de fechas, como antes. K2: la página sin cambios. K3: el modelo dice
  que la política no menciona la entrega al día siguiente (ronda 2: «not explicitly guaranteed»). K4: sin frase.
- Ninguna respuesta afirma algo que la página no diga.
- Latencia de U (mediana): 2319 ms antes, 2363 ms después (la frase no añade llamadas).

**Decisión [Y 13/12 03:51]**: **aceptar y cerrar**. g2/g4 NO CUMPLE queda escrito con su causa (enrutador R-32,
fuera de R-60). La revisión 00362-z9c se queda. Push tras el commit de esta sección (lo hace Yasmani).

**Qué queda de R-60** (backlog): recogida en tienda (P1, P3, P6), destinos que la página no lista (D1-D4, D6),
cambios ya recibidos (C2, C3), y H5 «mismo día» por el camino del modelo (conclusión final categórica).

**Lección 7.125**: con un enrutador con modelo, una pregunta de intención dudosa puede cambiar de ruta entre rondas
aunque el cambio no toque el enrutado. La próxima vez:
- elegir sondas con ruta estable en la línea base;
- o fijar de antemano un criterio aparte para los cambios de ruta, cuando el cambio no toca el enrutado: anotarlos
  y comprobar que la respuesta por la otra ruta también es correcta.
Nunca cambiar el criterio después de ver el resultado.

## 30. R-63: notas de política y cambios de operación - diseño, laboratorio, paquete y criterios (13/12, fijados antes de medir) [V]

**Decisiones [Y 13/12]**:
- 04:29: juntar varios cambios en un despliegue, cada uno con su interruptor, sus sondas, su criterio y su commit.
- 04:29: para R-57, que el chat diga «la política no menciona cambios de talla o de producto» (no se añade contenido
  en Shopify por ahora).
- 04:29: R-39 (arranque en frío) para después.
- 04:42: el carril 2 entra completo, y R-64 entra con una detección mínima.

**Los cinco cambios**:

| Cambio | Qué hace | Interruptor (vuelta atrás sin reconstruir) | Commit |
|---|---|---|---|
| (a) notas de política | «La política no indica recogida en tienda ni en puntos de recogida.» (R-59) y «La política no menciona cambios de talla o de producto.» (R-57), escritas por código con la ficha, en el párrafo R-41 y delante de la página tal cual | `POLICY_NOTE_PICKUP_ENABLED`, `POLICY_NOTE_EXCHANGES_ENABLED` (apagadas si faltan) | A1 |
| (b) `/kb/sync` con clave | `POST /api/v1/kb/sync` exige `X-API-Key` (403 sin clave o con una clave equivocada) | `KB_SYNC_REQUIRE_API_KEY` (protegido si falta) | A2 |
| (c) R-25 | `content` vacío de OpenRouter = fallo (pasa al respaldo); el razonamiento nunca sale como respuesta; log `llm_empty_content` | `LLM_REASONING_AS_CONTENT` («true» = como antes) | A3 |
| (d) R-28 | `--remove-secrets PERPLEXITY_API_KEY` en el despliegue; el secreto no se toca | (volver a añadirla con `--update-secrets`) | comando de r63p_3 |
| (e) R-64 | aviso `policy_ficha_stale page= lang= path=`, una vez por instancia y página/idioma, cuando la página cambió en Shopify y la ficha no | sin interruptor (solo escribe logs) | A1 |

Los 4 interruptores y las 94 pruebas van en el commit A4. El DCT va en el commit C.

**Diseño de (a)**: la frase de urgencia de R-60 pasa a ser un molde. Cada nota tiene un detector
(`policy_condition`), un campo `null` en la ficha y una plantilla es/en/fr (`policy_facts.build_absent_note`).
`combined_policy_answer._PAGE_NOTES` es la tabla de notas por página:
- `policy_shipping`: urgencia (R-60, sin interruptor) y recogida;
- `policy_return`: cambios.

`kb_page_policy_notes` devuelve las notas que tocan, con la guardia por sha256 de R-60. `kb_page_urgency_note` se
conserva con el mismo comportamiento, y las 102 pruebas de R-60 siguen en verde. En productos, la recogida no es un
tema del clasificador («¿puedo recogerlas en tienda?» daba 0 temas): la añade el código como tema `pickup` de la
página de envíos. Si era el único tema y la nota no sale (ficha sin el campo, página cambiada), no se añade nada.

**Comprobaciones [V]**:
- Las 6 páginas no mencionan recogida, tienda ni cambios: el `null` de `in_store_pickup` (nuevo en las 3 fichas de
  envíos) y el de `exchanges` (ya estaba) están justificados.
- El patrón de cambios es el mismo que el de R-41 (una prueba lo compara).
- Ningún trabajo de Cloud Scheduler llama a `/kb/sync`. Los dos del monolito usan ya `X-API-Key`. Las páginas se
  actualizan por el sondeo interno.
- En producción todos los modelos de OpenRouter son `gpt-4.1-mini` / `gpt-4o-mini` (LFM apagado). Todos los
  llamadores de `complete()` capturan la excepción y pasan a su respaldo.
- Nada de `src/` lee `PERPLEXITY_API_KEY`, salvo copias de seguridad que no se importan (`src/api/0_backups`; el
  contenedor arranca `src.api.main_unified_redis:app`).
- `kb_router.py` y `llm_client.py` tienen CRLF en el equipo: el paquete los lleva con CRLF, así que git solo ve las
  líneas reales.

**Laboratorio** (copia de HEAD `d47047e`, base igual byte a byte al repo):

| Fichero | sha256 antes | sha256 nuevo | Commit |
|---|---|---|---|
| src/api/core/policy_condition.py | b5be56e4 | 82c78093 | A1 |
| src/api/core/policy_facts.py | a6b2bc02 | a9b9068e | A1 |
| src/api/core/combined_policy_answer.py | a4afabeb | 294f8aae | A1 |
| src/api/core/mcp_conversation_handler.py | 0c76b6b7 | c6c912f2 | A1 |
| src/api/core/policy_facts_data/ai-shoppings.json | 985d94de | 7f68eb8b | A1 |
| src/api/routers/kb_router.py | 0d210b2b | e4d0992a | A2 |
| src/api/core/llm_client.py | 294408c2 | 9c7eb63d | A3 |
| env-vars.yaml | f2d290c4 | 2400f06f | A4 |
| tests/unit/test_r63_policy_notes_and_ops.py | (nuevo) | 89c337fa | A4 |

- `test_r63_policy_notes_and_ops.py`: **94 pruebas**, sobre los componentes reales (lección 7.123): el handler real
  con las páginas reales, la app de FastAPI real (TestClient) y el cliente de OpenRouter real (SDK de OpenAI) contra
  un servidor local con el formato de OpenRouter.
- Sin cada cambio, sus pruebas fallan (comprobado): handler 8, kb_router 2, llm_client 2.
- Lista de despliegue: **1079 en verde** (985 + 94).

**Paquete** `r63_despliegue_13122026\pkg`, probado con PowerShell 7 y falsos de git, gcloud y docker, y un servidor
que responde con el código real (base y nuevo):
- `r63p_2`: copia todo, prueba (1079), 5 commits. Con una página que habla de recogida: 28 en rojo y restauración
  completa (CRLF incluido), sin commits.
- `r63p_3`: guardias de código (8 sha256) y línea base (h3; probada). Despliegue con `--env-vars-file` y
  `--remove-secrets PERPLEXITY_API_KEY`.
- `r63p_5_kbsync.ps1` (nuevo): sondas de `/kb/sync`.
- `r63p_4`: `/health` hasta 180 s; logs de la revisión (informativo); no sobrescribe evidencia.
- `r63p_vuelta_atras.ps1 -Cambio todo|recogida|cambios|kbsync|r25`.
- La simulación encontró y arregló un fallo: en PowerShell, la línea de pantalla de una función acababa dentro del
  JSON de `/kb/sync`.

**Sondas** (`sondas_r63p.json`, regla fija; 14 x 3 rondas):

| Sonda | Grupo | Idioma | Pregunta |
|---|---|---|---|
| N1 | productos-recogida | es | quiero esas sandalias de cuero, ¿puedo recogerlas en tienda? (P1) |
| N2 | productos-recogida | fr | le sac seau en cuir, retrait en point relais possible ? (P3) |
| N3 | productos-recogida | en | black sneakers, can I pick them up in store? (nueva) |
| N4 | página-recogida | fr | on peut retirer une commande en magasin ? (P6) |
| N5 | página-recogida | es | ¿se puede retirar el pedido en una sucursal? (nueva) |
| N6 | página-cambios | es | me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M? (C2) |
| N7 | página-cambios | en | got my jeans yesterday, too tight, can I exchange them for a bigger size? (C3) |
| N8 | página-cambios | fr | j'ai reçu le pull, il est trop grand, je peux l'échanger contre un M ? (nueva) |
| K1 | control | fr | si je commande aujourd'hui, je suis livrée demain ? (urgencia, página) |
| K2 | control | es | vestido negro, ¿me llega en 24h a Madrid? (urgencia, productos) |
| K3 | control | es | cuanto cuesta el envio estandar a peninsula (página sin nota) |
| K4 | control | en | do you have next day delivery? (camino del modelo) |
| K5 | control | es | vestidos de fiesta (productos sin condición) |
| K6 | control | es | busco una blusa de seda, ¿si no me queda puedo cambiarla por otra talla? (cambios en productos, R-41) |

**Criterios de producción** (fijados ANTES de medir; ejecutar el paquete = aprobarlos):
- (h1) servicio: revisión nueva con el 100 % del tráfico, digest = el construido, 70 variables (10 secretas), sin
  `PERPLEXITY_API_KEY`, los 4 interruptores con su valor, `/health` 200 (hasta 180 s).
- (h2) 0 errores en las sondas; todas las «después» en la revisión nueva.
- (h3) conjunto N = sondas N con línea base por el camino esperado en 3/3. Mínimo 4, con al menos 1 de cada grupo.
- (h4) notas en N: «antes» 0. «Después», en las rondas por el camino de la línea base (al menos 2 de 3); las rondas
  por otra ruta se anotan aparte (lección 7.125):
  - productos: la nota exactamente 1 vez y `pickup_note` true;
  - página: nota + línea en blanco + la página de la línea base, byte a byte, y `kb_policy_notes` = [la nota].
- (h5) controles: K1 igual que antes (urgencia + página, `["urgency"]`); K2 urgencia 1 vez y sin recogida; K3 igual
  que antes y `[]`; K4 del modelo y sin notas; K5 sin notas; K6 la frase de cambios 1 vez. Un control sin línea
  base estable no es medible; hacen falta 4 de 6 medibles, y todos bien.
- (h6) `/kb/sync` «después»: sin clave 403, clave equivocada 403, clave buena 200. «Antes» sin clave: informativo.
- (h7) revisión manual de Claude.
- (c) y (e) no se pueden provocar en producción sin tocar Shopify o el modelo: quedan validadas con las pruebas
  unitarias. Informativo: cuentas de `kb_policy_note`, `policy_ficha_stale` y `llm_empty_content` en los logs de la
  revisión nueva.

**Orden**:
1. r63p_0 antes
2. r63p_5 antes
3. r63p_2
4. r63p_3
5. **sin esperar**: r63p_0 después, r63p_5 después y r63p_4.

Push solo tras la validación (lo hace Yasmani). Después, aparte: deshabilitar la versión del secreto
`perplexity-api-key` (R-28, no borrar).

## 31. R-63 en producción: resultado y cierre (13/12 15:25-15:52) [V]

**Ejecución** (Yasmani, salida completa en `r63_despliegue_13122026`):
- Sondas «antes» en 00362-z9c: 42 peticiones, 0 errores (calentamiento 114 s: arranque en frío).
- `/kb/sync` sin clave: **200** («antes», 7,6 s): queda constancia del hueco.
- r63p_2: HEAD `d47047e`, 9 ficheros verificados por sha256, **1079 pruebas en verde**. Commits: `c2042b6` (A1
  notas + R-64), `d8bb01f` (A2 kb/sync), `c3f4c05` (A3 R-25), `724defe` (A4 interruptores + pruebas) y `998c87e`
  (C, DCT 30).
- r63p_3: guardias bien; línea base N1-N8 por el camino esperado en 3/3 (los 3 grupos). Imagen `998c87e`, digest
  `sha256:546a7616…0006`, revisión **retail-recommender-00363-nbg** con el 100 % del tráfico.
- «Después», sin esperar (calentamiento 3,9 s): 42 peticiones, 0 errores, todas en 00363-nbg.
- Evidencia:

| Fichero | sha256 |
|---|---|
| `sondas_r63p_antes.jsonl` | eb3a20f5 |
| `sondas_r63p_despues.jsonl` | a2d3e246 |
| `kbsync_r63p_antes.json` | c71eb092 |
| `kbsync_r63p_despues.json` | a2f143cf |
| `servicio_despues_r63p.json` | 8528a113 |
| `logs_despues_r63p.json` | 134aee01 |
| `digest_r63p.txt` | c60a0721 |

**Resultado** (criterios de la sección 30, sin cambiar):

| Criterio | Resultado | Detalle |
|---|---|---|
| (h1) servicio | CUMPLE | 00363-nbg, 100 %, digest igual, 70 variables (10 secretas), sin `PERPLEXITY_API_KEY`, los 4 interruptores bien, /health 200 al primer intento |
| (h2) sondas | CUMPLE | 0 errores; las 14 sondas por la misma ruta antes y después en las 3 rondas |
| (h3) conjunto N | CUMPLE | N1-N8 (8, los 3 grupos) |
| (h4) notas | **NO CUMPLE** | 7 de 8 bien (21 de 21 respuestas); N2: la nota sale 3/3, pero en español |
| (h5) controles | CUMPLE | 6 de 6 medibles y bien: K1 urgencia igual que en R-60, K3 página igual byte a byte |
| (h6) /kb/sync | CUMPLE | sin clave 403, clave equivocada 403, clave buena 200 (7,2 s) |
| (h7) revisión manual | CUMPLE | ver abajo |

- Logs de 00363-nbg (informativo): `kb_policy_note` 18 (lo esperado: N4-N5 recogida 6, N6-N8 cambios 9, K1 urgencia
  3); `policy_ficha_stale` 0; `llm_empty_content` 0.
- Latencia de N (mediana): 1599 ms antes, 1817 ms después.

**Causa del único fallo (N2)** [V]:
- «le sac seau en cuir, retrait en point relais possible ?» recibe TODA la respuesta en español: el texto de
  productos y el párrafo R-41. Ya era así **antes** del despliegue: 3 de 3 respuestas «antes» con «Zonas de envío…»
  en español.
- Es **R-48** (una pregunta en francés se responde en español), registrado el 05/12, anterior a R-63.
- La nota sale correcta y en el idioma del párrafo («La política no indica recogida en tienda ni en puntos de
  recogida.», `pickup_note` true, 3/3), como debe.
- Fallo de Claude al elegir las sondas: la línea base de N2 (P3 del diagnóstico 2) ya mostraba el párrafo en
  español, y no se comprobó.

**Revisión manual (h7)** de las 42 respuestas «después»:
- N1 y N3: la nota es todo el párrafo de política (la recogida era el único tema), en su idioma.
- N4 y N5: la nota y la página de envíos entera debajo. N6, N7 y N8: la nota y la página de devoluciones entera
  debajo, en es/en/fr.
- K1: igual que en R-60. K2: urgencia 1 vez, sin recogida. K3: la página sin nota. K4: el modelo, sin notas. K5: sin
  párrafo. K6: la frase de cambios 1 vez, como desde R-41.
- Ninguna respuesta afirma algo que la página no diga.

**Decisión [Y 13/12 16:00]**: **aceptar y cerrar**. h4 NO CUMPLE queda escrito con su causa (R-48, anterior a R-63).
La revisión 00363-nbg se queda. Push tras el commit de esta sección (lo hace Yasmani).

**Qué queda**:
- R-28, segunda mitad: deshabilitar (no borrar) la versión del secreto `perplexity-api-key`.
- R-48: preguntas en francés por la ruta de productos respondidas en español (afecta también a las frases de R-41,
  R-60 y R-63).
- Destinos que la página no lista (D1-D4, D6).
- «Click and collect» que va a la página de disponibilidad (P2, otra ficha).
- R-39: arranque en frío.

**Lección 7.126**: al elegir sondas, comprobar en la línea base no solo la ruta (7.125) sino también el **idioma**
de la respuesta. Un criterio que exige la frase «en el idioma de la pregunta» mide también la detección de idioma.
Si el idioma de la línea base ya está mal, la sonda mide un fallo anterior, no el cambio.
