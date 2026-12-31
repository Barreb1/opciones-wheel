# Opciones — herramientas y resultados

Código y resultados agregados. Sin posiciones, costos, cuentas ni claves.

## Contenido
- `verificador/` — verificador v4 numérico sin anclas de redacción + resultados: Qwen4 base 495/5/0, confirmación 444/56/0, Fable-distilled directo 497/3/0 (correctos/rechazados/malos, test 500)
- `screener/` — screener forma Scanorix: mejor prima/día líquido hasta 60 días, room/BE/OI/volumen/RV20, IV rank+percentil, marca cruza-earnings y vol/OI entrada nueva
- `walls-cvd/` — migración intradía de put/call walls con hora, escalón y distancia
- `colector/` — colector 1/5 min: walls, GEX aprox, divergencia CVD-precio 1h/sesión, volumen ataque
- `escenarios/` — escenarios sube/baja/plano con griegas BS, charm/vanna; posiciones de ejemplo, editar

## Idea
Delta es modelo del market maker, no mide al market maker. Se lee estructura: gamma en zona del spot, walls que migran antes que el precio, shelf/POC/VAL, volumen por precio y ataque contra su historia, IV vs RV.

Prima recibida se mide como cash/día del lote (prima ÷ DTE); el strike marca riesgo de asignación, tabla aparte contra costo.

No es consejo financiero.
