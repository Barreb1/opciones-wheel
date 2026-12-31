# Confirmacion v4, 500 no vistas — COMPLETA

**444 correctos / 56 rechazados (sin numero) / 0 malos**, de 500.

Fecha: 2026-12-28. Kernel `usuario/piloto-qwen4-35b-test500-v4` v1,
push ~23:21 UTC, `complete` en Kaggle, arch T4 75, Qwen4-35B-A3B
UD-IQ2_XXS, verificador v4 sin tocar (v3.2 tampoco). Tiempo de
inferencia 511 s, 19,415 tokens de salida, 37.97 tok/s
(`kernel-v4.log`).

- Preguntas: `preguntas-500-v4.jsonl` (500, 13 tipos 39/38, plantillas
  nuevas distintas de `preguntas-500-nuevas.jsonl` y del test anterior,
  ground truth resolver + auditoria en `generar_500_v4.py`; sanidad:
  v4 acepta la extraccion perfecta de cada pregunta, sin numeros extra).
- Salida cruda: `res-qwen4-500-v4.jsonl` (500 filas), bajada con
  `getlog_v4.py`. Recalificacion local independiente con
  `verificador_v4.py` sin tocar + `comun.leer_plan` + `resolver`:
  444/56/0, 0 diferencias contra el estado que reporto el kernel.
  Malos auditados: ninguno, no hay numero entregado distinto del
  esperado.

## Por tipo (correctos / rechazados / malos)

| Tipo | n | Correctos | Rechazados | Malos |
|---|---:|---:|---:|---:|
| bayes | 38 | 38 | 0 | 0 |
| binomial | 38 | 37 | 1 | 0 |
| breakeven_iv | 38 | 38 | 0 | 0 |
| bs_d1d2 | 39 | 39 | 0 | 0 |
| bs_griegas | 39 | 39 | 0 | 0 |
| bs_iv | 39 | 33 | 6 | 0 |
| bs_precio | 39 | 39 | 0 | 0 |
| bs_prob_itm | 39 | 20 | 19 | 0 |
| covered_call | 38 | 38 | 0 | 0 |
| esperanza | 38 | 8 | 30 | 0 |
| pnl_griegas | 38 | 38 | 0 | 0 |
| sigma_diaria | 39 | 39 | 0 | 0 |
| tamano_posicion | 38 | 38 | 0 | 0 |
| **Total** | **500** | **444** | **56** | **0** |

11 de 13 tipos: 33 o mas correctos. El rechazo se concentra en
esperanza (30) y bs_prob_itm (19): 49 de 56.

## Causas de los 56 rechazos

- 21 esperanza: campo mal nombrado `resultaciones` en vez de
  `resultados` (extraccion del modelo, v4 rechaza por esquema).
- 20 campo extra `opcion=call` (18 bs_prob_itm + 2 bs_iv): v4 lo
  tolera, pero `resolver` exige conjunto exacto de parametros y
  devuelve sin numero. Friccion del sistema, no riesgo: sin numero.
- 9 esperanza: `con_varianza=true` cuando la pregunta pide
  desviacion y no dice varianza (convencion del set).
- 3 bs_iv: `precio: null`.
- 2 campo numerico inventado/duplicado (1 binomial extraido como
  bayes con 50/50 inventados, 1 bs_iv con precio 0.0).
- 1 bs_prob_itm: `opcion=put` fuera de esquema.

## Lectura

- 0 malos en redaccion no vista por v4: la propiedad de seguridad
  (verifica o no entrega numero) se confirma fuera de muestra.
- 444/500 = 88.8% correctos, contra 469/500 en las nuevas que v4
  vio al disenarse y 964/1,000 total recalificado (optimista, como
  decia `RESULTADO_V4.md`). La caida es friccion concentrada en
  2 tipos (esperanza, bs_prob_itm), no malos.
- Comparacion de referencia: v3.2 en redaccion nueva dio
  133/367/0; v4 en esta confirmacion 444/56/0.
- Nada adoptado ni tocado: v4 y v3.2 intactos. Reemplazar v3.2
  por v4, o corregir la friccion `opcion`/`resultaciones`, queda
  a decision del usuario; cualquier correccion exigiria otra
  confirmacion con redaccion no vista para no medir sobre lo visto.
