# Verificador v4 — medición sobre 1,000 filas guardadas

Fecha: 2026-12-28. Archivo: `verificador_v4.py` (v3.2 intacto).
Reproducir: `python3 verificador_v4.py` en esta carpeta.

## Diseño

Sin anclas de redacción. Verifica números, no frases:

- Cada campo numérico extraído consume un token numérico distinto de la
  pregunta (multiset exacto, con signo donde la pregunta lo da explícito).
  Campo inventado, redondeado (K 28.01→28.0) o duplicado no consume: rechazo.
- Derivaciones declaradas y marcadas en notas: `dias = semanas×7`,
  `prima/precio = centavos/100`.
- Todo número de la pregunta debe quedar explicado. Único ruido permitido:
  conteo de contratos (`2 calls`) y etiquetas `d1`/`d2`/`N(d2)`, retiradas
  antes de extraer. Un número extra cualquiera (fecha, otro dato) rechaza
  y pide confirmación: fricción, no riesgo.
- Esquema exacto de los 13 tipos + rangos sanos (IV 1–500%, días 0–1000,
  S/K>0, probabilidades suman 100, k≤n). Extra tolerado único:
  `opcion=call` en bs_iv/bs_prob_itm (el solver lo ignora; `put` rechaza).
- Único chequeo no numérico, inevitable: campos que no son números
  (`opcion` call/put, `con_varianza`) y signo dado con palabra
  (gano/pierdo/ganar/perder, sube/baja/cae). Presencia de token, no frases.
- Si no cuadra: sin número + motivos + línea `Entendí: {...}` para que el
  usuario confirme datos contra su captura.

## Resultado (correctos / rechazados / malos entregados)

Malo = entrega número con extracción distinta del esperado en un campo
que cambia el resultado.

| Set | v4 | v3.2 |
|---|---|---|
| Anterior 500 | **495 / 5 / 0** | 496 / 4 / — |
| Nuevas 500 (redacción no vista por v3.2) | **469 / 31 / 0** | 133 / 367 / 0 |
| **Total 1,000** | **964 / 36 / 0** | 629 / 371 / — |

Nota: el 496 de v3.2 en el set anterior incluye la fila 212 (binomial
p_pct=50 extraído, pregunta dice 21%) marcada `correcto` en el archivo;
v4 la rechaza. Los 5 rechazos v4 del set anterior son los 5 errores reales
de extracción (p inventado, K redondeado ×2, K=días, dS inventado).

Por tipo, total 1,000: 12 de 13 tipos ≥74/76 correctos, 0 malos.
Excepción: esperanza 53/23/0 en total (15/23/0 en nuevas): 13 rechazos por
`con_varianza=true` cuando la pregunta pide desviación pero no varianza,
8 por campo mal nombrado `resultaciones`, resto numérico/JSON.

Rechazos nuevas por causa: con_varianza 13, esquema 9, campo numérico
inventado/redondeado/duplicado 7, S nulo 2, JSON inválido 2 (una fila
cuenta en dos causas). Todos son errores reales de extracción de Qwen4,
no fricción del verificador: en este set v4 no rechazó ninguna extracción
equivalente al esperado.

## Límites honestos

1. **Recalificación optimista.** v4 se diseñó viendo estos 1,000 fallos
   (p. ej. tolerar `opcion=call` extra, infinitivos ganar/perder). El
   964/36/0 no prueba generalización: falta confirmar con 500 preguntas
   de redacción no vista por v4, sin tocarlo antes de medir.
2. **Intercambio de roles invisible.** S↔K, campos de Bayes o
   strike↔costo intercambiados dejan el mismo multiset y pasan. En las
   1,000 filas Qwen4 no cometió ninguno, pero v4 no los caza. La red es
   la línea `Entendí` confirmada contra la captura.
3. **Tipo equivocado con mismos campos** (sigma_diaria vs breakeven_iv,
   bs_griegas vs bs_d1d2) tampoco se detecta numéricamente.
4. **Signo dS/dIV** se chequea por presencia de sube/baja/cae, no por
   asignación exacta a cada campo; un intercambio de signos entre dS y
   dIV con ambas palabras presentes pasaría.
5. **Ruido numérico real** (fechas, contratos con otra redacción, datos
   de contexto) rechaza y pide confirmación. Es el precio de exigir que
   todo número quede explicado.
6. `con_varianza` sigue la convención del set: true solo si la pregunta
   dice "varianza"; pedir desviación sola es false.

## Lectura

El cuello era el verificador, confirmado: misma extracción Qwen4,
367 rechazos v3.2 → 31 v4 en redacción nueva, 0 malos en ambos.
v4 es candidato a reemplazar v3.2 tras la confirmación con 500 no vistas.
