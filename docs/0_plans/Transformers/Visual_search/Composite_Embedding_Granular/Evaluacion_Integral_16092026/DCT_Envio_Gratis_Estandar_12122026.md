# DCT — R-62: el envío gratis aplica solo al envío estándar (12/12/2026)

Separado de R-61 (`DCT_Lo_Que_La_Politica_No_Dice_11122026.md`, secciones 17-18). Etiquetas: [V] verificado,
[H] hipótesis, [Y] decisión de Yasmani.

## 1. Problema: la página no dice a qué envío se aplica el envío gratis [V]

Las páginas "¿Cómo funcionan los envíos?" y "Preguntas Frecuentes" dicen "**Envío GRATIS** en compras mayores a $50
USD", sin decir de qué modalidad. El modelo rellena el hueco por su cuenta. En la validación independiente de R-61
(r61v, 12/12), la frase "el envío gratis es solo para el estándar" (o la contraria) aparece en:
- 9 de las 10 respuestas infieles de la candidata v2b;
- 12 de las 21 de producción.

La frase fija de R-41 tiene la misma ambigüedad: "Envío gratis en compras mayores a $50 USD." (`policy_facts.py`,
plantilla `free` en es/en/fr).

## 2. Decisión [Y 12/12 15:19]

- El envío gratis aplica **solo al envío estándar**; express ($12.99) y prioritario ($19.99) mantienen su precio.
- Texto aprobado [Y 12/12 15:48], incluida la FAQ.
- El checkout de Shopify, que no coincide con estas páginas, queda anotado para después (R-61 DCT, sección 18).

## 3. Alcance: dónde vive el dato [V]

| Sitio | Qué cambia |
|---|---|
| Shopify `Page/158885970229` "¿Cómo funcionan los envíos?" (es) + traducciones en/fr (Translate & Adapt) | la línea del envío gratis |
| Shopify `Page/158888362293` "Preguntas Frecuentes" (es) + traducciones en/fr | la línea del envío gratis |
| `src/api/core/policy_facts.py` | plantilla nueva `free_method` (es/en/fr) |
| `src/api/core/policy_facts_data/ai-shoppings.json` | las 3 fichas de envíos: sha nuevo, citas nuevas, campo `free_shipping_method` |
| `tests/fixtures/r41_policy_pages/policy_shipping_{es,en,fr}.md` | el texto nuevo de la página (lo que servirá la base de conocimiento) |
| `tests/unit/test_r41_combined_policy_answer.py` | 12 pruebas nuevas |

**Dependencia** [V]: cada ficha guarda el sha256 del texto de la página en su idioma (`source_content_sha256`). Si la
página de la base de conocimiento (`kb_contents.content_hash`) es otra, `build_policy_paragraph` no escribe datos
("pagina_cambiada") y solo pone la frase de cierre. Mientras la página y la ficha no coincidan, no se dice nada falso,
pero se da menos información. Por eso la edición en Shopify y el despliegue van seguidos, y el despliegue espera a
que la base de conocimiento sirva el texto nuevo.

## 4. Textos (solo cambia una línea por página e idioma) [V]

| Página | Idioma | Antes | Después |
|---|---|---|---|
| Envíos | es | **Envío GRATIS** en compras mayores a $50 USD | **Envío estándar GRATIS** en compras mayores a $50 USD (los envíos express y prioritario mantienen su precio) |
| Envíos | en | **FREE shipping** on orders over $50 USD | **FREE standard shipping** on orders over $50 USD (express and priority shipping keep their price) |
| Envíos | fr | **Livraison GRATUITE** pour les achats supérieurs à 50 USD | **Livraison standard GRATUITE** pour les achats supérieurs à 50 USD (les livraisons express et prioritaire gardent leur prix) |
| FAQ | es | **Envío GRATIS** en compras mayores a $50 USD | **Envío estándar GRATIS** en compras mayores a $50 USD (express y prioritario mantienen su precio) |
| FAQ | en | **FREE shipping** on purchases over $50 USD | **FREE standard shipping** on purchases over $50 USD (express and priority keep their price) |
| FAQ | fr | **Livraison GRATUITE** pour les achats de plus de 50 $ USD | **Livraison standard GRATUITE** pour les achats de plus de 50 $ USD (express et prioritaire gardent leur prix) |

Frase de R-41 después: "Envío estándar gratis en compras mayores a $50 USD." / "Free standard shipping on orders over
$50 USD." / "Livraison standard gratuite pour les achats supérieurs à 50 USD." Sin el campo `free_shipping_method`
(otra tienda), la frase de siempre. La modalidad nunca se deduce: sale de una cita literal de la página.

## 5. Predicción del texto que servirá la base de conocimiento [V]

Para que la ficha lleve el sha correcto antes de tocar Shopify:
- **Conversor**: la base de conocimiento convierte el HTML con `ShopifyKBSyncService._html_to_markdown`
  (`shopify_kb_sync.py` 23fd4d89), con markdownify 1.2.3 + beautifulsoup4 4.15.0 (`requirements.cloudrun.txt`). En el
  laboratorio: réplica de los mismos pasos con las mismas versiones (`lab/r62/conv/conv.py`).
- **Comprobación**: con el HTML ACTUAL de Shopify (leído el 12/12), la réplica da exactamente los sha de las copias de
  prueba y de las fichas: es `d876164b`, en `fdc4829b`, fr `670e9da5`.
- **Copia fiel del HTML**: el `digest` de Shopify (`translatableContent`) es el sha256 del HTML, y el HTML copiado en
  el laboratorio da ese mismo digest (envíos es `0f8ed584`, FAQ es `5c48d99f`).
- **Texto nuevo** (`r62_textos_nuevos.json` `1fcd5107`): una sola línea distinta por página e idioma. Sha del markdown
  nuevo de la página de envíos: es `80c90dd1`, en `20763496`, fr `3321e85c`.
- **Prueba de transición**: la página de antes, reconstruida en la prueba cambiando esa línea, da de nuevo
  `d876164b` / `fdc4829b` / `670e9da5`.

## 6. Cambio del repo y pruebas [V]

- `policy_facts.py` `e24a9807` (de `5fb131d6`): plantilla `free_method` y su uso cuando la ficha trae
  `free_shipping_method`. Solo añade.
- `ai-shoppings.json` `af191000` (de `2dcc308f`): las 3 fichas de envíos rehechas. Las de devoluciones no cambian.
- Copias de prueba de envíos: es `80c90dd1`, en `20763496`, fr `3321e85c`.
- `test_r41_combined_policy_answer.py` `997f8382` (de `4460e246`): 12 pruebas nuevas, 4 por idioma:
  - el párrafo dice "estándar" y no la frase de antes;
  - la modalidad es una cita de la página;
  - una ficha sin el campo da la frase de siempre;
  - con la página de antes no se escriben datos ("pagina_cambiada").
- Pruebas: la lista de despliegue de R-51 (16 ficheros), **862 en verde** (850 + 12), 1 excluida (la conocida). Con el
  `env-vars.yaml` real (`f2d290c4`).

## 7. Paquete de despliegue (`r62_despliegue_12122026\pkg`) [V]

Generado con `construir_pkg_r62.py` a partir del paquete de R-51 (sustituciones contadas; ninguna referencia a R-51
fuera de los nombres de prueba):
- `r62_0_sondas.ps1` + `sondas_r62.json`: 10 sondas × 3 rondas + calentamiento.
  - Regla fija: las de R-51 cuyo resultado en producción ya se conoce (3/3 estable el 11/12).
  - C1-C4: coste de envío (es, en, fr y la combinada con devoluciones).
  - K1-K3: destino, devoluciones y cambios.
  - K4-K5: página de envíos (informativas).
  - K6: sin párrafo.
- `r62_1_kb_comprobar.ps1` + `r62_1_kb.py`:
  - 1 `POST /api/v1/kb/sync` y `GET /api/v1/kb/answer` (público) de envíos y devoluciones en es/en/fr;
  - CUMPLE si envíos tiene exactamente el sha de la ficha y devoluciones no cambió;
  - cada intento en su carpeta; `kb_comprobacion_r62.json` se escribe una sola vez, con el primer CUMPLE.
- `r62_2_aplicar_probar_commit.ps1` + `MANIFIESTO_r62.txt` + `repo_A/`: HEAD `8922710`, 6 ficheros, 862 pruebas.
  Commit A (código) y commit C (los dos DCT). No despliega.
- `r62_3_construir_desplegar.ps1`:
  - las guardias de R-51 (nada sin commit, sha del código y de `env-vars.yaml`, revisión de partida `00359-qtd`, Docker);
  - **guardia nueva**: no despliega sin el CUMPLE de r62_1;
  - imagen por digest; `env-vars.yaml` sin cambios.
- `r62_4_validar.ps1` + `r62_4_validar.py`: criterios de la sección 8.
- `r62_vuelta_atras.ps1`: tráfico a `00359-qtd`.

Probado en el laboratorio (PowerShell 7, falsos de `gcloud`/`docker`, servidores HTTP falsos, repo git de prueba):
- r62_1: CUMPLE con el texto nuevo; un intento nuevo no toca el resultado final; NO CUMPLE (salida 2) con la página de
  antes.
- r62_2: 6 ficheros copiados y verificados, 862 en verde, commits A y C solo con las rutas explícitas.
- r62_3: se para sin r62_1 y con r62_1 en NO CUMPLE; con CUMPLE construye y despliega (comando de siempre); se para
  con un cambio sin commit en `src`.
- r62_0: 30 registros + calentamiento; no sobrescribe.
- r62_4: con las respuestas REALES de R-51 (11/12) como "antes" y la frase cambiada como "después", e1-e5 CUMPLE.
  Detecta los tres fallos fabricados: frase vieja en C2 (e3), párrafo de devoluciones cambiado en K2 (e4) y tráfico en
  la revisión anterior (e1).

## 8. Criterios de producción (fijados 12/12, antes de medir)

- **(e1)** Revisión nueva (no `00359-qtd`) con el 100 % del tráfico, digest = el construido, 67 variables (11 secretas),
  `COMBINED_POLICY_ANSWERS_ENABLED` = "true", `/health` 200.
- **(e2)** La base de conocimiento sirve la página de envíos nueva: sha es/en/fr = `80c90dd1` / `20763496` / `3321e85c`.
  Se comprueba antes del despliegue (r62_1, con la de devoluciones sin cambios) y después (r62_4).
- **(e3)** C1-C4: en las 3 rondas, productos con párrafo de R-41 y datos de envío escritos. El párrafo contiene la
  frase nueva de su idioma y no la de antes, y el conjunto de párrafos de después es el de antes con solo esa frase
  cambiada.
- **(e4)** K1-K3: en las 3 rondas, párrafo aplicado y conjunto de párrafos IDÉNTICO al de antes. K6: sin párrafo antes
  y después.
- **(e5)** Las 10 sondas: la misma ruta que la línea base en las 3 rondas; 0 errores de petición.
- Informativo: K4-K5 (página de envíos por la ruta de la base de conocimiento).

## 9. Secuencia

1. Yasmani: `r62_0_sondas.ps1 -Fase antes` (antes de tocar Shopify).
2. Yasmani: `r62_2_aplicar_probar_commit.ps1` (commits; producción no cambia).
3. Claude: las 6 escrituras en Shopify.
   - Antes de escribir, comprueba que el HTML actual tiene el digest esperado.
   - Primero `pageUpdate` de las dos páginas (es); después `translationsRegister` en/fr con el digest nuevo del texto
     en español.
   - Después lee las 6 versiones y comprueba su sha.
4. Yasmani: `r62_1_kb_comprobar.ps1` (repetir si aún no hay CUMPLE; si el sha es otro pero la línea nueva está, avisar
   a Claude y no desplegar).
5. Yasmani: `r62_3_construir_desplegar.ps1`, después `r62_0_sondas.ps1 -Fase despues` y `r62_4_validar.ps1`.
6. Si CUMPLE: cierre y push (Yasmani). Si no: `r62_vuelta_atras.ps1`, y Claude restaura los 6 textos de Shopify
   (HTML de antes guardado con su sha: `html_actual.json`, `faq_actual.json`).

## 10. Pendientes vistos al preparar R-62

- **Seguridad** [V]: `POST /api/v1/kb/sync` no pide autenticación (no hay middleware de `X-API-Key` en
  `main_unified_redis.py` ni dependencia en `kb_router.py`). Cualquiera puede lanzar una sincronización completa con
  Shopify. Aparte de R-62.
- **Checkout de Shopify distinto de las páginas** (R-61 DCT, sección 18), anotado para después [Y].

## 11. Resultado en producción (12/12): CUMPLE [V]

Secuencia ejecutada (evidencia en `r62_despliegue_12122026`):

| Hora | Paso | Resultado |
|---|---|---|
| 16:22-16:25 | `r62_0 -Fase antes` en `00359-qtd` | 30 peticiones, 0 errores (`sondas_r62_antes.jsonl` 57459235) |
| 16:26 | `r62_2` | 862 en verde; commits `91e141b` (A) y `d73c6ae` (C) |
| 16:32-16:33 | escrituras en Shopify (Claude) | sin `userErrors`; detalle abajo |
| 16:34 | `r62_1` (primer intento) | CUMPLE; sync 13/13 páginas; envíos es/en/fr = `80c90dd1` / `20763496` / `3321e85c`; devoluciones sin cambios (`kb_comprobacion_r62.json` 0bfbb808) |
| 16:47-16:51 | `r62_3` | imagen `d73c6ae` con digest `sha256:cbef19b0…`; revisión **`retail-recommender-00360-gxb`** con el 100 % del tráfico |
| 18:46-18:48 | `r62_0 -Fase despues` | 30 peticiones, 0 errores, todas en `00360-gxb` (`sondas_r62_despues.jsonl` 955af642) |
| 18:49 | `r62_4` | (e1)-(e5) CUMPLE (`salida_r62_4.txt` aad5ddfc, `servicio_despues_r62.json` ed0b4366) |

Escrituras en Shopify, comprobadas por el sistema que las recibe:
- **es**: antes de escribir, el digest era el esperado (envíos `0f8ed584`, FAQ `5c48d99f`). Después, el digest de Shopify es exactamente el sha del HTML previsto: envíos `d442e424`, FAQ `a6464d1f`.
- **en/fr**: `translationsRegister` con el digest nuevo, `outdated=false`. Shopify no da digest de las traducciones. Las de envíos quedan comprobadas por el sha exacto del markdown en la base de conocimiento (r62_1 y e2). Las de la FAQ solo por el guardado sin errores: su sha en la base de conocimiento (es `3f4a3022`, en `654989b3`, fr `571d53b0`) no se midió.

Frase de R-41 en producción (C1-C4, 3/3 rondas):
- es "Envío estándar gratis en compras mayores a $50 USD."
- en "Free standard shipping on orders over $50 USD."
- fr "Livraison standard gratuite pour les achats supérieurs à 50 USD."

La frase de antes aparece 6 veces en las sondas "antes" (C1 y C4 en es, 3 rondas) y 0 en las "después". K1-K3 dan párrafos idénticos a los de antes, K6 sigue sin párrafo, y las rutas de las 10 sondas no cambian.

Observaciones:
- **Ventana sin datos**: de 16:34 (sync) a 16:51 (despliegue), unos 17 minutos, la revisión `00359-qtd` tenía la ficha vieja con la página nueva. El párrafo de envíos solo daba la frase de cierre ("pagina_cambiada"): menos información, nada falso. Es el comportamiento previsto en la sección 3.
- **Consola**: en Windows PowerShell 5.1 los acentos se ven mal ("Env├¡o") porque la consola usa otra página de códigos. Los ficheros `.jsonl` están en UTF-8 y tienen el texto correcto. Las salidas de `Tee-Object` en 5.1 se guardan en UTF-16.
- `pwsh` (PowerShell 7) no está instalado en el equipo; los scripts funcionan en `powershell` 5.1.

Vuelta atrás, si hiciera falta:
1. `r62_vuelta_atras.ps1` (tráfico a `00359-qtd`).
2. Restaurar los 6 textos de Shopify desde `lab/html_actual.json` y `lab/faq_actual.json`.
3. Repetir `r62_1` con el sha de antes.

Pendiente:
- push (Yasmani);
- checkout de Shopify distinto de las páginas;
- `/api/v1/kb/sync` sin autenticación;
- R-61 v2c.
