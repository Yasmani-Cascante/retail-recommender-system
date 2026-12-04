
# BACKLOG — Búsqueda dirigida por atributos (color, y potencialmente otros)


**Fecha:** 24/07/2026
**Estado:** Idea documentada, sin empezar — no confundir con un PLAN activo
**Origen:** Pregunta de Yasmani durante la validación de Fase 1b — "¿el sistema puede responder 'vestidos similares pero de color verde'?"
**Relacionado con:** `PLAN_Fase1b_Revision_Arquitectonica_23072026.md` (mismo directorio) — reutiliza directamente la infraestructura construida ahí.

---

## 1. Respuesta corta a la pregunta original

**Hoy no funciona** — no existe ningún intent, parsing, ni lógica que combine "similar a X" con un atributo como color. **Es técnicamente factible**, y gran parte de la infraestructura necesaria ya existe (construida para Fase 1b sin saber que serviría para esto también) — pero faltan piezas concretas, detalladas abajo. No es "ya casi funciona"; es "la mitad del camino ya está hecho".

---

## 2. Lo que ya existe y es 100% reutilizable

`search_by_product_id_with_text_boost()` (`visual_retriever.py`, embedding-service — Fase 1b Paso 2) no tiene ningún conocimiento de "tipo de producto" a nivel de diseño. Internamente solo hace:

```python
composite = alpha * image_np + (1 - alpha) * text_np
```

`text_np` puede venir de **cualquier texto** — hoy le mandamos "necklace collar cadena..." (tipo), pero mecánicamente podría ser "green vestido verde" (color) sin ningún cambio en `visual_retriever.py`, `main.py`, ni `colbert_client.py`. La función, el endpoint (`/v1/embed/search-by-id-with-text-boost`) y el método cliente ya aceptan texto arbitrario — no hay ninguna validación que lo restrinja a categorías.

Confirmado contra documentación real (HuggingFace / Marqo) en sesión anterior: FashionSigLIP fue entrenado con Generalised Contrastive Learning sobre categorías, estilos, **colores**, materiales y palabras clave — no solo descripciones largas. La capacidad del modelo ya cubre esto; lo que falta es aplicación, no modelo.

---

## 3. Lo que falta (piezas concretas, no un solo bloque)

### 3.1 — Detección de intent
Hoy nada extrae "verde" de una consulta como "vestidos similares pero verdes" y lo separa de la intención de similitud. Necesita su propio paso de extracción (parecido a como ya se extrae tipo/categoría del texto en varios puntos del sistema) — probablemente una lista de colores conocidos (español + variantes) más el patrón "pero de color X" / "pero en X".

### 3.2 — Calibración de alpha propia para color (el paso más importante, no dar por sentado)
`alpha=0.5` (reforzar tipo) y `alpha=0.2` (pedir tipo distinto) salieron de la Fase 0 — un POC con casos reales, no un número teórico. Color es un eje semántico distinto; no hay ninguna evidencia de qué alpha haría que el modelo empuje genuinamente hacia "verde" sin perder la similitud visual con el ancla. **Necesita su propio mini-POC**, misma metodología que Fase 0: puñado de casos reales, probar 2-3 valores de alpha, medir cuántos resultados son genuinamente del color pedido.

### 3.3 — Red de seguridad (validación contra dato real, no solo confiar en el embedding)
El composite embedding es un empujón suave — el modelo "cree" que algo se ve verdoso, no hay garantía. Mismo patrón que `_b08_belongs_to_bucket()` (Fase 1b, fix del 24/07): verificar el resultado contra el dato real del catálogo antes de mostrarlo. Para esto hace falta primero **confirmar cómo está tageado el color real en Shopify** (¿variante de producto, tag, campo custom, ninguno de forma confiable?) — sin eso, no se puede construir la validación dura.

### 3.4 — Combinar 3 señales, no 2
"Vestidos similares **pero** verdes" en realidad pide imagen + tipo + color simultáneamente — ya no es un blend de 2 (lo que existe hoy), potencialmente de 3. No hay evidencia de cómo se comporta esa combinación (¿pesos fijos para los 3? ¿se aplica primero refuerzo de tipo y color como paso separado de re-ranking sobre ese resultado, en vez de un blend único de 3 vectores?). Esto es una decisión de diseño a resolver en el POC, no algo a asumir de antemano.

---

## 4. Por qué esto encaja bien con la visión de plataforma SaaS

A diferencia de `product_type` (vocabulario específico de cada merchant, ya nos costó varios bugs de cobertura — BRALETTES, BRAZALETE, ZAPATOS, NOVIAS...), los colores son un concepto casi universal entre catálogos de moda. Si se calibra bien, esta capacidad sería genuinamente más portable entre tenants que el trabajo de taxonomía que acabamos de hacer — vale la pena tenerlo en mente si esto se prioriza antes que la iniciativa de config por tenant.

---

## 5. Primer paso sugerido cuando se retome (no ahora)

Antes de cualquier código: confirmar en Shopify Admin cómo está representado el color en el catálogo real (igual que se hizo para `CLUTCH` el 24/07 — revisar directamente en vez de asumir). Eso determina si 3.3 (red de seguridad) es viable desde el día uno o si primero hay que mejorar el tageo de color en el catálogo.

---

## 6. Actualización 02/12/2026 — paso 5 hecho: cómo está representado el color en Shopify

**Origen:** R-40 (respuestas con stock por talla), al preparar el stock de prueba de la tienda demo. El detalle completo y las cifras están en `Evaluacion_Integral_16092026/DCT_Fidelidad_Reformulacion_KB_23112026.md`, sección 7.50.

**Verificado** [Shopify Admin GraphQL, muestra de ~320 productos activos de 1.551]:

1. **Un producto = un color.** La opción de variante `COLOR` tiene siempre un único valor; la talla es la única opción que varía. "Ese vestido en verde" es **otro producto**, no otra variante.
2. **El color está en cuatro sitios que no siempre coinciden:**
   - **Opción `COLOR`**: familia normalizada, siempre presente, 18 valores en la muestra (NEGRO, BLANCO, IVORY, BEIGE, ROJO, BURDEO, ROSADO, FUCSIA, MAGENTA, MORADO, AZUL, TURQUESA, VERDE, AMARILLO, NARANJO, CAFE, DORADO, PLATEADO). **Es la mejor base para la red de seguridad (3.3).**
   - **Título**: nombre comercial ("Terracota", "Calipso", "Nude", "Champagne", "Grafito", "Pistacho", "Mocha", "Palo Rosa"); algunos títulos no llevan color.
   - **Tags**: a veces la familia, a veces el nombre comercial; a veces contradicen el título u opción ("Isabel Magenta" → tag ROSADO, `COLOR`=FUCSIA) o traen dos colores (BEIGE y NEGRO); algunos productos sin tag de color.
   - **Handle**: no fiable (`...javiera-un-hombro-fucsia-1` es el vestido verde).
3. **Incoherencias título ↔ `COLOR`** (ejemplos): "Olivia Un Hombro Rojo" → BURDEO (su copia → ROJO); "Estela Burdeo" → ROJO; "Lila" → MORADO o ROSADO; "Rose Gold" → DORADO o ROSADO; "Ivory" → BLANCO o IVORY; "Canela" → NARANJO o ROJO; "Turquesa Oscuro" → TURQUESA, VERDE o NARANJO.
4. **Estampados multicolor** ("Naranjo/Turquesa"): `COLOR` guarda solo uno.
5. **Sin metacampo estándar de color** (`shopify.color-pattern` vacío).

**Qué cambia para este backlog:**
- La red de seguridad (3.3) **sí es viable desde el día uno** usando `COLOR`, pero con dos piezas que hay que diseñar: un **mapa de sinónimos** del lenguaje del cliente a la familia ("terracota" → NARANJO, "nude"/"champagne" → BEIGE, "vino"/"burdeo" → BURDEO; "lila" y "rose gold" son ambiguos) y una **tolerancia a datos mal etiquetados** (pocos, pero reales).
- Como cada color es un producto, "similar pero en verde" tiene un camino más simple que el blend de embeddings en muchos casos: **mismo modelo** (mismo nombre base en el título) **con `COLOR`=VERDE**. Vale la pena probarlo en el mini-POC (3.2) junto al composite.

**Datos de prueba (R-40; plan de 02/12, pendiente de aplicar):** stock en 103 productos de la tienda demo con **familias completas de un mismo modelo en varios colores** (Kika ×6, Valentina ×7, Adriana ×5, Olivia Un Hombro ×5, Estela ×6, Manuela ×6, Toscana ×4, Juana Leopardo ×4, Teresa ×3, Javiera ×3, zapatos Terciopelo ×9, aros Diana/Alma/Luna Flor), las 18 familias de `COLOR` representadas y **4 productos incoherentes a propósito** para probar la red de seguridad. Lista: `plan_stock_r40.json` (laboratorio de R-40; resumida en el DCT, 7.50).
