# DCT — Fase 3: el checkout de Shopify coincide con las páginas de envío (14-15/12/2026)

Origen: `DCT_Lo_Que_La_Politica_No_Dice_11122026.md` ("Checkout de Shopify distinto de las páginas [V 12/12]").
Etiquetas: [V] verificado, [H] hipótesis, [Y] decisión de Yasmani. Evidencia:
`diag_14112026\r32_enrutado_26112026\fase3_checkout_14122026\`.

## 1. Problema [V 14/12]

Las páginas y el chat prometen EE. UU. (todos los estados), España (península + Baleares) y México (todo);
Standard 5-7 días 5,99 USD, Express 2-3 días 12,99 USD, Priority 1-2 días 19,99 USD; estándar gratis desde 50 USD
(R-62). El checkout real:
- México sin ninguna opción de envío (no se podía comprar);
- sin Express ni Priority en ningún país;
- precios en CLP (19 000 CLP International) en vez de USD;
- tarifas sobrantes: "International Shipping" 30 CLP y "Free International Shipping" desde 20 kg.

## 2. Decisiones [Y 14/12 13:40]
- D1 = A: cambiar el checkout para que coincida con las páginas.
- D2: mantener en el checkout los países de las páginas. Chile, Suiza y los otros 25 países de International se
  mantienen como extras (no es información falsa; el chat responde "la política no lo indica"). Chile y Suiza
  entrarán en las páginas con el extractor v2.
- D3: moneda decidida tras comprobarla → opciones en USD (ver sección 3).
- D4: eliminar las tarifas sobrantes.
- Canarias, Ceuta y Melilla: se acepta que el checkout envíe a toda España hasta la reorganización de Markets.
- [Y 15/12] Yasmani cambió International de CLP a USD (Dynamic FX) y asignó las sucursales de origen.

## 3. Hallazgos técnicos [V]
- La tienda usa envío por mercados (`shop.features.marketDrivenShipping = true`). Las opciones viven en
  `Market.delivery.shipping`; se escriben con `marketUpdate`. Los perfiles antiguos (`deliveryProfiles`) siguen
  mostrando las tarifas viejas: son una vista congelada, no la fuente del checkout. Ningún código de `src/api`
  (integrations, mcp, mcp_services, core, clients, routers) los lee.
- Cada opción tiene su propia moneda (`currency`); `freeDeliveryMinimumValue` va en esa misma moneda.
- Cada tarifa tiene condiciones de ubicación de origen. Si la sucursal con stock no está incluida, la opción no se
  ofrece.

## 4. Cambios aplicados

| Fecha | Quién | Cambio |
|---|---|---|
| 14/12 | Claude (marketUpdate, sí de Yasmani) | México: envío activado + Standard/Express/Priority en USD |
| 14/12 | Claude | International: mismas 3 opciones en USD; borradas Standard 19 000 CLP, 20 kg y 30 CLP |
| 14/12 | Claude | Suiza: borradas las tarifas de 20 kg y 30 CLP (queda Standard 19 000 CLP) |
| 14-15/12 | Yasmani (admin) | International: moneda base USD; sucursales de origen |
| 15/12 | Yasmani (admin) | International: Sucursal 1 añadida a Standard y Express |

Standard: 5,99 USD, 432000-604800 s, gratis desde 50 USD. Express: 12,99 USD, 172800-259200 s.
Priority: 19,99 USD, 86400-172800 s. Chile sin cambios.

## 5. Incidente: International solo ofrecía Priority [V 15/12]
- Detectado por Yasmani en la prueba manual de checkout (EE. UU. y España).
- Reproducido con `draftOrderCalculate.availableShippingRates` (no crea pedidos).
- Causa: Standard y Express solo con Sucursal 2 (sin stock y `shipsInventory=false`); los productos están en
  Sucursal 1. Priority tenía ambas sucursales.
- Corrección: Sucursal 1 añadida a Standard y Express.
- Fallo de criterio: C2 comprobó precios y plazos de la configuración, no las tarifas efectivas. Se declaró
  "cumple" sin medir el efecto.

## 6. Criterios y resultado

| Criterio | Resultado |
|---|---|
| C1 escrituras sin userErrors | CUMPLE 3/3 |
| C2 MX e International con las 3 opciones exactas | CUMPLE (configuración) |
| C3 sin tarifas de 20 kg ni 30 CLP | CUMPLE |
| C4 Suiza solo Standard; Chile idéntico | CUMPLE |
| C5 prueba manual de checkout | 1ª ronda FALLA (solo Priority) → 2ª ronda OK (Yasmani 15/12) |
| C6 US/ES/DE carrito ≥ 50 USD: 3 tarifas, Standard 0 | CUMPLE (draftOrderCalculate) |
| C7 US carrito 14,82 USD: Standard 6182 CLP (= 5,99 USD) | CUMPLE |
| C8 MX, CH, CL sin cambios | CUMPLE |

## 7. Lecciones
- 7.135 Comprobar el efecto, no la configuración: `draftOrderCalculate` es una sonda automática del checkout.
- 7.136 Al crear opciones de envío por API, fijar explícitamente las condiciones de ubicación.
- 7.137 Antes de proponer una escritura, leer qué modelo usa la tienda (`marketDrivenShipping`).
- 7.138 Quien cambia no valida: cambio manual en el panel → verificación con sonda independiente.

## 8. Pendientes
- R-65: las políticas escritas de Shopify (pie de tienda y checkout) contradicen las páginas → siguiente tarea.
- Reorganización de Markets (fase 5, con el extractor v2): mantener International como resto del mundo; España y
  EE. UU. como submercados que heredan el envío; Canarias, Ceuta y Melilla como submercado por subdivisión con
  envío desactivado. Probar antes en laboratorio [H]: herencia de envío y subdivisión dentro de submercado.
- Extractor v2: comparar páginas, políticas escritas, envío por mercado y tarifas efectivas (`draftOrderCalculate`).
- Reglas de devolución y cancelación: perfil por defecto sin reglas; configurar 30 días si se activa el
  autoservicio. La ventana de cancelación de Shopify no admite 2 horas.
- Suiza: Standard 19 000 CLP sin plazo; se revisa cuando Suiza entre en las páginas.
- Contacto: la página de cancelaciones usa orders@ai-shoppings.com y la política de contacto otro correo.

## 9. R-65: políticas escritas de Shopify alineadas con las páginas (15/12) — CERRADA [V]
- Problema [V]: las políticas escritas (pie de la tienda y del checkout) eran plantillas en inglés de 02/2025 que
  contradecían las páginas: reembolso en 10 días frente a 5-7, "no se devuelven ofertas", "[INSERT RETURN ADDRESS]",
  política de suscripciones en una tienda sin suscripciones; términos con marcadores sin rellenar.
- Decisión [Y 15/12]: opción A, textos cortos que solo enlazan a las páginas (una sola fuente de verdad). Política
  de envíos nueva que enlaza a "¿Cómo funcionan los envíos?". Términos: sin datos inventados (nombre real, enlaces
  reales, líneas sin dato eliminadas).
- La API no tiene permiso `write_legal_policies`: Yasmani hizo los cambios en el admin y en Translate & Adapt;
  Claude verificó con sonda independiente (digests y sha256).
- Resultado: P2 3/3, P3 6/6 (tras dos rondas de corrección: traducción automática con enlaces sin /en/ ni /fr/,
  luego redacción distinta), P4 por el checkout. Términos en es/en/fr: ley de Chile, enlaces localizados.
  Unas traducciones en/fr de los términos con otra plantilla aparecieron sin que Yasmani las creara [H: traducción
  automática]; se rehicieron desde el texto actual.
- Evidencia: `r65_politicas_escritas_15122026\` (politicas_antes_15122026.json, textos propuestos, 3 verificaciones).
- Pendientes: /policies/... redirige a la home [H]; el checkout agrupa todas las políticas en un solo enlace.
