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
