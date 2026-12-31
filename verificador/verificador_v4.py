#!/usr/bin/env python3
"""Verificador v4: numerico, sin anclas de redaccion.

Idea: no verifica frases, verifica numeros. Cada campo numerico extraido
debe consumir un token numerico distinto de la pregunta (multiset exacto),
o una derivacion declarada (semanas*7 -> dias, centavos/100 -> prima).
Todo numero de la pregunta debe quedar explicado; el unico ruido permitido
es el conteo de contratos ("2 calls") y las etiquetas d1/d2/N(d2), que se
retiran antes de extraer numeros.

Unico chequeo no numerico, inevitable: campos que no son numeros
(opcion call/put, con_varianza) y el signo cuando la pregunta lo da con
palabra (gano/pierdo, sube/baja/cae) en vez de signo explicito. Se chequea
presencia del token, no frases de redaccion.

Limite honesto: un intercambio de roles entre dos numeros presentes
(S<->K, campos de Bayes, strike<->costo) pasa este verificador, porque el
multiset es el mismo. La linea "Entendi" es la red para eso: el usuario
confirma los datos contra su captura, no la formula.

Uso:
  from verificador_v4 import verificar
  r = verificar(pregunta, texto_json_o_dict)
  r = {"ok": bool, "motivos": [...], "notas": [...], "entendi": str}

Medicion sobre los sets guardados:
  python3 verificador_v4.py
"""
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ESQUEMAS = {
    "bayes": ["acierto_pct", "falso_positivo_pct", "base_pct"],
    "binomial": ["p_pct", "k", "n"],
    "breakeven_iv": ["S", "iv_pct"],
    "bs_d1d2": ["S", "K", "dias", "iv_pct", "tasa_pct"],
    "bs_griegas": ["S", "K", "dias", "iv_pct", "tasa_pct"],
    "bs_iv": ["S", "K", "dias", "tasa_pct", "precio"],
    "bs_precio": ["opcion", "S", "K", "dias", "iv_pct", "tasa_pct"],
    "bs_prob_itm": ["S", "K", "dias", "iv_pct", "tasa_pct"],
    "covered_call": ["strike", "prima", "dias", "costo", "recompra_pct"],
    "esperanza": ["resultados"],  # con_varianza opcional, default False
    "pnl_griegas": ["delta", "gamma", "theta", "vega", "dias", "dS", "dIV"],
    "sigma_diaria": ["S", "iv_pct"],
    "tamano_posicion": ["capital", "riesgo_pct", "entrada", "stop_pct"],
}

# Rangos sanos por campo (min, max). Fuera de rango = sin numero.
RANGOS = {
    "S": (0.01, 100000), "K": (0.01, 100000), "strike": (0.01, 100000),
    "costo": (0.01, 100000), "entrada": (0.01, 100000),
    "dias": (0, 1000), "iv_pct": (1, 500), "tasa_pct": (0, 30),
    "precio": (0, 100000), "prima": (0, 100000),
    "recompra_pct": (1, 100), "riesgo_pct": (0.01, 100), "stop_pct": (0.1, 100),
    "capital": (1, 10_000_000),
    "acierto_pct": (0, 100), "falso_positivo_pct": (0, 100), "base_pct": (0, 100),
    "p_pct": (0, 100), "k": (0, 10000), "n": (1, 10000),
    "delta": (-1, 1), "gamma": (-1, 1), "theta": (-5, 5), "vega": (-5, 5),
    "dS": (-100000, 100000), "dIV": (-500, 500),
}
ENTEROS = {"dias", "k", "n"}
# Campos cuyo signo en la pregunta puede venir con palabra, no con "-".
SIGNO_PALABRA = {"dS", "dIV"}

NUM_RE = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:[.,]\d+)?")


def _sin_acentos(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s)
                   if not unicodedata.combining(c)).lower()


def _parse_num(tok):
    tok = tok.strip()
    if "," in tok and "." in tok:      # 1,234.56
        tok = tok.replace(",", "")
    elif "," in tok:
        parte = tok.split(",")
        if len(parte[-1]) == 3 and len(parte) > 1 and "." not in tok and \
                all(len(p) == 3 for p in parte[1:]):
            tok = tok.replace(",", "")  # miles: 12,517
        else:
            tok = tok.replace(",", ".")  # decimal espanol: 0,53
    return float(tok)


def extraer_numeros(pregunta):
    """Tokens numericos de la pregunta, con etiquetas d1/d2 retiradas."""
    q = re.sub(r"N\(d2\)", "N(d)", pregunta)
    q = re.sub(r"\bd[12]\b", "d", q)
    return [_parse_num(m.group()) for m in NUM_RE.finditer(q)]


def _parse_extraccion(texto):
    if isinstance(texto, dict):
        return texto
    if not isinstance(texto, str):
        return None
    t = texto.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                return None
    return None


def _campos_numericos(ext):
    """[(nombre, valor)] a consumir del multiset de la pregunta."""
    campos = []
    for k, v in ext.items():
        if k in ("tipo", "opcion", "con_varianza"):
            continue
        if k == "resultados":
            for par in v:
                campos.append(("resultado", par[0]))
                campos.append(("prob_pct", par[1]))
        else:
            campos.append((k, v))
    return campos


def _match(campos, tokens, derivaciones):
    """Backtracking: cada campo consume un token distinto.

    derivaciones: lista de (campo, valor_campo, valor_token, nota).
    Devuelve (tokens_restantes, notas) o None si no hay asignacion.
    """
    campos = sorted(campos, key=lambda c: -abs(c[1]))
    usados = [False] * len(tokens)

    def opciones(nombre, valor):
        ops = []
        for i, tok in enumerate(tokens):
            if usados[i]:
                continue
            if nombre in SIGNO_PALABRA or nombre == "resultado":
                if abs(tok) == abs(valor):
                    ops.append((i, None))
            elif tok == valor:
                ops.append((i, None))
        for campo, v_campo, v_tok, nota in derivaciones:
            if campo == nombre and v_campo == valor:
                for i, tok in enumerate(tokens):
                    if not usados[i] and tok == v_tok:
                        ops.append((i, nota))
        return ops

    def bt(idx, notas):
        if idx == len(campos):
            return notas
        nombre, valor = campos[idx]
        for i, nota in opciones(nombre, valor):
            usados[i] = True
            r = bt(idx + 1, notas + ([nota] if nota else []))
            if r is not None:
                return r
            usados[i] = False
        return None

    notas = bt(0, [])
    if notas is None:
        return None
    return [t for t, u in zip(tokens, usados) if not u], notas


def verificar(pregunta, extraccion):
    motivos, notas = [], []
    ext = _parse_extraccion(extraccion)
    if not isinstance(ext, dict):
        return {"ok": False, "motivos": ["extraccion no es JSON valido"],
                "notas": [], "entendi": "Entendi: (sin lectura)"}
    tipo = ext.get("tipo")
    entendi = "Entendi: " + json.dumps(ext, ensure_ascii=False)
    if tipo not in ESQUEMAS:
        return {"ok": False, "motivos": [f"tipo desconocido: {tipo!r}"],
                "notas": [], "entendi": entendi}

    q = _sin_acentos(pregunta)

    # Esquema: campos exactos. Unico extra tolerado: opcion=call en
    # bs_iv/bs_prob_itm (el solver lo ignora; put no, eso cambia el numero).
    esperados = set(ESQUEMAS[tipo]) | {"tipo"}
    if tipo == "esperanza":
        esperados.add("con_varianza")
    extras = set(ext) - esperados
    if extras == {"opcion"} and tipo in ("bs_iv", "bs_prob_itm"):
        if ext["opcion"] == "call":
            notas.append("opcion=call extra, ignorado")
            extras = set()
    if extras:
        motivos.append(f"campos fuera de esquema: {sorted(extras)}")
    faltan = [c for c in ESQUEMAS[tipo] if c not in ext]
    if faltan:
        motivos.append(f"faltan campos: {faltan}")
    if motivos:
        return {"ok": False, "motivos": motivos, "notas": notas,
                "entendi": entendi}

    # Tipos y rangos
    for nombre, valor in _campos_numericos(ext):
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            motivos.append(f"{nombre} no numerico: {valor!r}")
            continue
        if nombre in RANGOS:
            lo, hi = RANGOS[nombre]
            if not lo <= valor <= hi:
                motivos.append(f"{nombre}={valor} fuera de rango [{lo},{hi}]")
        if nombre in ENTEROS and float(valor) != int(valor):
            motivos.append(f"{nombre}={valor} no entero")
    if tipo == "binomial" and ext["k"] > ext["n"]:
        motivos.append("k > n")
    if tipo == "esperanza":
        res = ext["resultados"]
        if not isinstance(res, list) or not res or \
                any(not isinstance(p, list) or len(p) != 2 for p in res):
            motivos.append("resultados no es lista de pares")
        else:
            suma = sum(p[1] for p in res)
            if abs(suma - 100) > 0.01:
                motivos.append(f"probabilidades suman {suma}, no 100")
            if any(not 0 <= p[1] <= 100 for p in res):
                motivos.append("probabilidad fuera de [0,100]")
    if motivos:
        return {"ok": False, "motivos": motivos, "notas": notas,
                "entendi": entendi}

    # Campos no numericos: token explicito en la pregunta
    if tipo == "bs_precio":
        opc = ext["opcion"]
        if opc not in ("call", "put"):
            motivos.append(f"opcion invalida: {opc!r}")
        elif not re.search(rf"\b{opc}\b", q):
            motivos.append(f"opcion={opc} no aparece en la pregunta")
    if tipo == "esperanza":
        con_var = bool(ext.get("con_varianza", False))
        pide_var = "varianza" in q
        if con_var != pide_var:
            motivos.append(
                f"con_varianza={con_var} pero la pregunta "
                f"{'pide' if pide_var else 'no pide'} varianza")
        # Signo de resultados en orden gano/pierdo
        signos = [1 if m.group().startswith("gan") else -1
                  for m in re.finditer(r"gano|gana|ganar|ganancia|pierdo|pierde|perder|perdida", q)]
        if len(signos) == len(ext["resultados"]):
            for (valor, _), s in zip(ext["resultados"], signos):
                if valor != 0 and (valor > 0) != (s > 0):
                    motivos.append(f"signo de resultado {valor} no cuadra con gano/pierdo")
                    break
        elif any(v < 0 for v, _ in ext["resultados"]) and \
                not re.search(r"pierdo|pierde|perder|perdida", q):
            motivos.append("resultado negativo sin pierdo/perdida en la pregunta")
    if tipo == "pnl_griegas":
        tokens_q = extraer_numeros(pregunta)
        for campo in ("dS", "dIV"):
            v = ext[campo]
            if v == 0 or v in tokens_q:
                continue  # signo explicito en la pregunta
            if v < 0 and not re.search(r"baja|cae|pierde|negativ", q):
                motivos.append(f"{campo}={v} negativo sin baja/cae en la pregunta")
            if v > 0 and not re.search(r"sube|gana|positiv", q):
                motivos.append(f"{campo}={v} positivo sin sube en la pregunta")

    # Derivaciones declaradas
    derivaciones = []
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s+semanas?\b", q):
        n = _parse_num(m.group(1))
        derivaciones.append(("dias", n * 7, n, f"dias={n:g} semanas x7"))
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s+centavos\b", q):
        n = _parse_num(m.group(1))
        for campo in ("prima", "precio"):
            derivaciones.append((campo, round(n / 100, 10), n,
                                 f"{campo}={n:g} centavos/100"))

    # Multiset: cada campo consume un numero distinto de la pregunta
    tokens = extraer_numeros(pregunta)
    campos = _campos_numericos(ext)
    # prima/precio en centavos: el valor JSON 1.22 vs token 122
    campos = [(n, round(v, 10)) for n, v in campos]
    r = _match(campos, tokens, derivaciones)
    if r is None:
        motivos.append("algun campo no esta en los numeros de la pregunta "
                       "(inventado, redondeado o duplicado)")
        return {"ok": False, "motivos": motivos, "notas": notas,
                "entendi": entendi}
    restantes, notas_deriv = r
    notas += notas_deriv

    # Todo numero explicado; ruido permitido: conteo de contratos
    ruido = [float(m.group(1)) for m in re.finditer(r"\b(\d+)\s+calls\b", q)]
    for x in ruido:
        if x in restantes:
            restantes.remove(x)
            notas.append(f"ruido permitido: {x:g} calls (contratos)")
    if restantes:
        motivos.append(f"numeros sin explicar: {restantes}")

    return {"ok": not motivos, "motivos": motivos, "notas": notas,
            "entendi": entendi}


def _equivalente(ext, esperado):
    """Extraccion igual al esperado en lo que cambia el resultado."""
    if not isinstance(ext, dict):
        return False
    a = {k: v for k, v in ext.items() if k != "opcion" or
         esperado.get("tipo") == "bs_precio"}
    b = dict(esperado)
    if a.get("tipo") == "esperanza":
        a.setdefault("con_varianza", False)
    if set(a) != set(b):
        return False
    for k in b:
        va, vb = a[k], b[k]
        if isinstance(vb, list):
            if len(va) != len(vb):
                return False
            for pa, pb in zip(va, vb):
                if len(pa) != len(pb) or any(abs(x - y) > 1e-9 for x, y in zip(pa, pb)):
                    return False
        elif isinstance(vb, (int, float)) and not isinstance(vb, bool):
            if not isinstance(va, (int, float)) or abs(va - vb) > 1e-9:
                return False
        elif va != vb:
            return False
    return True


def medir():
    base = Path(__file__).parent
    sets = [("anterior", "res-qwen4-500.jsonl"),
            ("nuevas", "res-qwen4-500-nuevas.jsonl")]
    total = Counter()
    for nombre, fn in sets:
        rows = [json.loads(l) for l in open(base / fn)]
        c = Counter()
        por_tipo = defaultdict(Counter)
        malos = []
        for r in rows:
            v = verificar(r["q"], r["texto"])
            ext = _parse_extraccion(r["texto"])
            equiv = _equivalente(ext, r["esperado"])
            if not v["ok"]:
                estado = "rechazado"
            elif equiv:
                estado = "correcto"
            else:
                estado = "malo"
                malos.append((r, v))
            c[estado] += 1
            por_tipo[r["esperado"]["tipo"]][estado] += 1
            if r["estado"] == "correcto":
                c["v32_correcto"] += 1
        total.update({k: c[k] for k in ("correcto", "rechazado", "malo")})
        print(f"\n== {nombre} ({fn}) ==")
        print(f"v4: {c['correcto']} correctos / {c['rechazado']} rechazados / "
              f"{c['malo']} malos   (v3.2: {c['v32_correcto']} correctos)")
        for t in sorted(por_tipo):
            d = por_tipo[t]
            print(f"  {t:16s} {d['correcto']:3d} / {d['rechazado']:3d} / {d['malo']}")
        for r, v in malos:
            print("  MALO", r["i"], r["q"], "\n   esperado", r["esperado"],
                  "\n   extraido", r["texto"])
    print(f"\n== TOTAL 1000 ==\nv4: {total['correcto']} / {total['rechazado']} / {total['malo']}")


if __name__ == "__main__":
    medir()
