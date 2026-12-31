#!/usr/bin/env python3
"""Tabla escenarios diaria por call/put vendido: sube/baja/plano +/-1 y 2 BE
diarios (IV/sqrt(252)), hoy y al vencimiento, griegas BS, spot/IV yfinance.
Editar POSICIONES al operar. Salida escenarios-YYYY-MM-DD.md"""
import math, os
from datetime import date, datetime, time, timedelta
import yfinance as yf

# ticker, cuenta, tipo C/P, vencimiento, strike, prima cobrada, contratos
# Posiciones de ejemplo: editar con las tuyas
POSICIONES = [
    ("XYZ", "CUENTA", "C", "2027-01-15", 12.50, 0.75, 1),
]
R = 0.04
def ncdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def npdf(x): return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)

def bs(S, K, T, sig, tipo):
    if T <= 0:
        return max(S - K, 0) if tipo == "C" else max(K - S, 0)
    d1 = (math.log(S / K) + (R + sig**2 / 2) * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    if tipo == "C":
        return S * ncdf(d1) - K * math.exp(-R * T) * ncdf(d2)
    return K * math.exp(-R * T) * ncdf(-d2) - S * ncdf(-d1)

def griegas(S, K, T, sig, tipo):
    d1 = (math.log(S / K) + (R + sig**2 / 2) * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    delta = ncdf(d1) if tipo == "C" else ncdf(d1) - 1
    theta = (-(S * npdf(d1) * sig) / (2 * math.sqrt(T))
             - (R * K * math.exp(-R * T) * (ncdf(d2) if tipo == "C" else -ncdf(-d2)))) / 365
    # segunda orden quantij 23-dic: charm delta/dia, vanna delta/punto IV
    vanna = -npdf(d1) * d2 / sig / 100
    charm = (-npdf(d1) * (2 * R * T - d2 * sig * math.sqrt(T))
             / (2 * T * sig * math.sqrt(T))) / 365
    return delta, theta, charm, vanna

def cadena(tk, exp, K, tipo):
    t = yf.Ticker(tk)
    spot = float(t.fast_info.last_price)
    ch = t.option_chain(exp)
    df = ch.calls if tipo == "C" else ch.puts
    fila = df.iloc[(df.strike - K).abs().argsort()[:1]].iloc[0]
    return spot, float(fila.bid or 0), float(fila.ask or 0), float(fila.impliedVolatility or 0)

def main():
    hoy = date.today()
    lineas = [f"# Escenarios {hoy} — calls/puts vendidos\n"]
    for tk, cuenta, tipo, exp, K, prima, n in POSICIONES:
        e = date.fromisoformat(exp)
        spot, bid, ask, iv = cadena(tk, exp, K, tipo)
        if iv <= 0.30 or iv > 3 or ask <= 0:
            # premarket: cadena yfinance en cero, IV de moomoo snapshot
            import csv
            iv = 1.0
            try:
                filas = [r for r in csv.DictReader(open(os.path.join(
                    os.path.dirname(os.path.abspath(__file__)), "neuronal-moomoo-theta.csv")))
                    if r["ticker"] == tk]
                if filas:
                    iv = float(filas[-1]["iv_moomoo"]) / 100
            except Exception:
                pass
        T = max((datetime.combine(e, time(16)) - datetime.now()).total_seconds(), 3600) / (365 * 86400)
        dte = (e - hoy).days
        be_diario = iv / math.sqrt(252)
        delta, theta, charm, vanna = griegas(spot, K, T, iv, tipo)
        if ask <= 0:
            ask = bs(spot, K, T, iv, tipo) * 1.05
            bid = bs(spot, K, T, iv, tipo) * 0.95
        pct_prima = ask / prima * 100 if prima else 0
        # roll: vender semana siguiente mismo strike, precio BS a DTE+7
        roll_venta = bs(spot, K, T + 7 / 365, iv, tipo)
        credito_roll = roll_venta - ask
        lineas.append(f"## {tk} {cuenta} {tipo} {exp} ${K:.2f} x{n} prima ${prima:.2f}\n")
        lineas.append(f"Spot ${spot:.2f} IV {iv*100:.0f}% DTE {dte} delta {delta:.3f} "
                      f"theta ${theta:.3f}/dia ({theta*100*n:+.0f}$/dia en {n}) "
                      f"BE diario {be_diario*100:.2f}% (${spot*be_diario:.2f}) "
                      f"charm {charm:+.3f} delta/dia vanna {vanna:+.4f} delta/IVpt")
        lineas.append(f"Bid/ask ${bid:.2f}/${ask:.2f} | ask = {pct_prima:.0f}% de la prima cobrada "
                      f"(dato, sin regla) | prima por capturar si expira OTM: "
                      f"${prima*100*n:.0f} | roll +7d mismo strike: venta ~${roll_venta:.2f}, "
                      f"credito neto ~${credito_roll*100*n:+.0f}\n")
        lineas.append("| Escenario | Spot | Call hoy est. | P&L ciclo si cierra hoy | Al vencimiento | P&L ciclo venc. |")
        lineas.append("|---|---|---|---|---|---|")
        for nombre, mult in [("baja 2 BE", -2), ("baja 1 BE", -1), ("plano", 0),
                             ("sube 1 BE", 1), ("sube 2 BE", 2)]:
            s = spot * (1 + mult * be_diario)
            hoy_est = bs(s, K, T, iv, tipo)
            venc = bs(s, K, 0, iv, tipo)
            lineas.append(f"| {nombre} | ${s:.2f} | ${hoy_est:.2f} | "
                          f"${(prima - hoy_est)*100*n:+.0f} | ${venc:.2f} | "
                          f"${(prima - venc)*100*n:+.0f} |")
        lineas.append("")
    lineas.append("Lectura: estrategia ITM/defensa por definir con el usuario "
                  "(reglas 35% y 70% eliminadas 29-dic-2026); esto es solo numeros.")
    texto = "\n".join(lineas)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       f"escenarios-{hoy}.md")
    open(out, "w").write(texto)
    print(texto)
    print("\n->", out)

if __name__ == "__main__":
    main()
