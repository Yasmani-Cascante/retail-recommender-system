# DCT — Fase 4: limpieza de GCP (Secret Manager y Artifact Registry) (15-16/12/2026) — CERRADA

Etiquetas: [V] verificado, [H] hipótesis, [Y] decisión de Yasmani. Evidencia:
`diag_14112026\r32_enrutado_26112026\fase4_limpieza_15122026\` (inventario, verificaciones, paso_*, salidas).
Scripts en `pkg\`: f4_0_inventario.ps1 `5ab42c30`, f4_1 (sustituido), f4_2_verificar_imagenes.ps1 `f78ae051`,
f4_3_limpieza.ps1 `6583244a`, f4_3_vuelta_atras.ps1 `f95cbcd5`. Todos de solo lectura salvo f4_3.

## 1. Inventario (f4_0, 15/12) [V]
- Cloud Run `retail-recommender`: 356 revisiones; tráfico 100 % en 00364-9dm; respaldo 00363-nbg.
- Secret Manager (12 secretos): todas las revisiones piden `:latest`. Versiones activas sin uso:
  `perplexity-api-key` v1 (solo revisiones ≤ 00362, sin tráfico), `db-password` v3 (182 revisiones antiguas,
  ninguna con tráfico; sustituido por `database-url`), `anthropic-api-key` v1 (todas usan v2).
- Artifact Registry ~397 GiB sin reglas de limpieza (0,10 $/GB/mes sobre 0,5 GB, unos 40 $/mes):
  `gcr.io` 295 GiB (326 versiones, 23 paquetes), `cloud-run-source-deploy` 99 GiB (106 imágenes, la más nueva de
  junio), `retail-recommender` 3 GiB (1 imagen de 02/2025).

## 2. Perplexity: por qué desactivar no afecta a producción [V]
- 00364 y 00363 no tienen `PERPLEXITY_API_KEY` (quitada en R-63, 13/12).
- `ai_factory.py` lee `settings.perplexity_api_key`, pero `config.py` no define ese campo (`extra: ignore`).
  Hallazgo aparte [H]: si se llama, da AttributeError, capturado ("Error creando ConversationAIManager").
  Independiente del secreto. Pendiente: mirar en los logs si aparece.
- El resto de apariciones son copias de seguridad, documentos, una prueba y `revision-config.yaml` antiguo.

## 3. Borrados manuales de Yasmani (16/12, consola) [V por f4_2]
- `gcr.io/retail-recommender`: conservadas las 20 más recientes (13/11-13/12), incluidas 00364 y 00363.
- `gcr.io/retail-embedding-service`: conservadas 4 (incluida `63df725eddc9`, en servicio en 00062-kvd).
- Otros 21 paquetes de `gcr.io` desaparecidos; repositorio `retail-recommender` (3 GiB) borrado; revisiones
  antiguas de `retail-embedding-service` borradas (quedan 10).
- Se hicieron antes de saber quién usaba las imágenes. f4_2 confirmó después que no faltaba ninguna en uso.

## 4. Quién usa imágenes (f4_2, 16/12) [V]
2 servicios (retail-recommender, retail-embedding-service), 0 trabajos de Cloud Run, Cloud Functions desactivada.
Cloud Scheduler: `tfidf-daily-rebuild` (04:00), `visual-search-weekly-rebuild` (lunes 02:00) y
`embedding-service-warmup` (cada 5 min). Los tres llaman por HTTP a los servicios; ninguno usa imágenes propias.

## 5. Decisiones [Y 16/12]
- Desactivar (no borrar) las 3 versiones de secretos sin uso.
- Borrar el repositorio `cloud-run-source-deploy` entero.
- Regla en `gcr.io`: conservar las 20 últimas versiones por paquete y todo lo de menos de 30 días; borrar el resto.

## 6. Criterios (fijados antes de ejecutar) y resultado (16/12) [V]
| Criterio | Resultado |
|---|---|
| S0 ninguna revisión protegida depende de las versiones | CUMPLE |
| S1 las 3 versiones DISABLED | CUMPLE |
| S2 /health 200 en ≤ 180 s | CUMPLE (131 s: arranque en frío, dato para R-39) |
| R0 ninguna imagen protegida en el repositorio | CUMPLE |
| R1 el repositorio ya no aparece | CUMPLE |
| R2 f4_2 repetido: imágenes en uso presentes | CUMPLE 3/3 |
| P2 previsión de la regla hoy = 0 borrados | CUMPLE (20 + 4 versiones) |
| P1 regla guardada con 3 políticas (prueba, luego activa) | CUMPLE en ambos pasos |

Resultado: Artifact Registry pasa de ~397 GiB a 43,6 GiB (`gcr.io`, 44 687,6 MB). Ahorro estimado ~35 $/mes
(~420 $/año); coste restante ~4,3 $/mes. La regla impide que vuelva a crecer.
El modo prueba de Artifact Registry solo deja resultados en los logs de auditoría de acceso a datos ("data write"),
que no están activados [H]; la previsión se calculó en el script a partir del listado real.

## 7. Vuelta atrás
`f4_3_vuelta_atras.ps1 -Paso secretos` (reactiva las 3 versiones) y `-Paso regla` (quita las 3 políticas).
El borrado del repositorio y los borrados manuales no tienen vuelta atrás.

## 8. Lecciones
- 7.139 Scripts sin nadie delante: no interactivos por diseño (`--quiet`). Una pregunta de gcloud ("¿activar la
  API?") bloqueó f4_1 sin dar error.
- 7.140 PS 5.1: `& gcloud @(... + ...)` pasa UN solo argumento; usar splatting de variable (`@var`). El gcloud
  falso de las pruebas debe rechazar argumentos con espacios, o no detecta la diferencia entre PS 7 y 5.1.
- 7.141 Guardas que vuelven a comprobar el estado justo antes de cada acción que cambia algo.
- 7.142 Antes de un borrado irreversible, saber quién usa lo que se borra (servicios, trabajos, Scheduler).
- 7.143 Las capturas o listados con cabeceras pueden llevar claves: pedir a gcloud solo los campos necesarios.

## 9. Pendientes
- `db-password`: el secreto entero ya no lo usa nadie; borrarlo cuando se cierre el proyecto Neon (S-6).
- `claude-max-tokens`, `claude-model-tier`, `claude-tokens-per-minute` están en Secret Manager sin ser secretos
  (configuración); se podrían pasar a variables normales [H, prioridad baja].
- `embedding-service-warmup` cada 5 min mantiene caliente el servicio de embeddings: revisar en R-39.
- Las 356 revisiones de retail-recommender: no cuestan; las antiguas ya no pueden reactivarse (sin imagen).
- Error latente de `ai_factory.py` (sección 2).
