# py3langid 0.4.0, copiado dentro del repo («vendoring»)

**Qué es**: identificador de idioma por n-gramas de caracteres (Naive Bayes), de Adrien Barbaresi, derivado de
langid.py (Lui & Baldwin). Licencia BSD-3-Clause (fichero `LICENSE`, obligatorio conservarlo).

**Para qué lo usamos**: `src/api/utils/language_detection.py` (R-48, decisión [Y 13/12/2026]: diseño B'). Decide en
qué idioma escribe la clienta cuando el texto no tiene marcas exclusivas (¿ ¡ ñ, «est-ce», «Puis-je»…). Ver
`docs/.../DCT_Deteccion_Idioma_13122026.md`.

**Por qué está copiado y no instalado con pip** [Y 13/12, opción 1]:
- py3langid 0.4.0 declara `numpy>=2.0`, y producción tiene `numpy==1.23.5` (requirements.cloudrun.txt). pip no puede
  instalar las dos cosas juntas.
- Se comprobó que la declaración es más estricta de lo necesario: con Python 3.11 + numpy 1.23.5, las 3405 preguntas
  del corpus dan **0 etiquetas distintas y diferencia de probabilidad 0** frente a numpy 2.5.3
  (`idioma_diag_13122026/pred_numpy1.json` y `pred_numpy2.json`).
- El día que producción pase a numpy 2.x: borrar esta carpeta, añadir `py3langid==0.4.0` a requirements y cambiar la
  importación en `language_detection.py`.

**Qué hay aquí** (sha256 = los del wheel oficial `py3langid-0.4.0-py3-none-any.whl`, sha256
`c25bd038147951ba3a89efe9ec12cc7d2116cb6f311ff8af84ade398a8bc0616`):

| Fichero | sha256 |
|---|---|
| `__init__.py` | aa5e55604af5a54b69c5a0103ea52dc2c485ab833d91be455a17b7bb06b449a6 |
| `langid.py` | 87dd47f1253b2adc6f82ed96f53e385a80bbde4f3627741cc516e7d0dd4a55d5 |
| `modelio.py` | 598e46056edfb6507ebcdafbb5c64b57724c0543c19fa8a4de526d3d0513dbd6 |
| `LICENSE` | 1694ffed7731df5c6e3d95ad5aa2398bf64f9377636ead34a23f385dd3598a0c |
| `modelo/model.npz.xz` | f4f4a2c3465ca1f081541037f9cac23021d68151c2f709c55ae5eedfca522963 |

Diferencias con el wheel:
- El modelo está en `modelo/` y no en `data/`, porque `.gitignore` (línea 40, `data/`) lo habría dejado fuera del
  commit. Se carga con su ruta explícita, nunca con la ruta por defecto del paquete.
- No se copia `server.py` (servidor web de demostración que no usamos).
- Ningún fichero está modificado (la prueba `test_r65_language_model.py` comprueba los sha256).

**Seguridad**: el modelo se lee con `numpy.load(..., allow_pickle=False)` (no ejecuta código). Sin red. Al cargarlo,
descomprime 68 MB en un fichero temporal (`/tmp`, que en Cloud Run está en memoria) y lo borra; en memoria quedan unos
109 MB por proceso (medido el 13/12/2026).

**Cómo actualizarlo**: descargar el wheel nuevo, comprobar su sha256, copiar los mismos ficheros a las mismas rutas,
actualizar esta tabla y los sha256 de la prueba, y volver a medir con el corpus y el conjunto de validación.
