#!/usr/bin/env python3
"""Griegas BS desde cadena EOD ThetaData (tier gratis no da greeks/OI).
Lee theta-eod/<fecha>-<TK>-<exp>.csv mas reciente por ticker, spot cierre
yfinance de esa fecha, IV por biseccion sobre mid, delta/theta/gamma/vega.
Salida theta-eod/griegas-<fecha>.csv. Uso: griegas-theta.py [TICKER ...]"""
import glob, math, os, sys
from datetime import date, datetime, time
import pandas as pd

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "theta-eod")
R = 0.04

def ncdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def npdf(x): return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)

def bs(S, K, T, sig, right):
    if T <= 0 or sig <= 0: return max(S - K, 0) if right == "CALL" else max(K - S, 0)
    d1 = (math.log(S / K) + (R + sig**2 / 2) * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    if right == "CALL": return S * ncdf(d1) - K * math.exp(-R * T) * ncdf(d2)
    return K * math.exp(-R * T) * ncdf(-d2) - S * ncdf(-d1)

def iv(S, K, T, precio, right):
    intr = max(S - K, 0) if right == "CALL" else max(K - S, 0)
    if precio <= intr + 1e-4 or T <= 0: return None
    lo, hi = 0.01, 5.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if bs(S, K, T, mid, right) < precio: lo = mid
        else: hi = mid
    return (lo + hi) / 2

def griegas(S, K, T, sig, right):
    d1 = (math.log(S / K) + (R + sig**2 / 2) * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    delta = ncdf(d1) if right == "CALL" else ncdf(d1) - 1
    gamma = npdf(d1) / (S * sig * math.sqrt(T))
    vega = S * npdf(d1) * math.sqrt(T) / 100
    theta = (-(S * npdf(d1) * sig) / (2 * math.sqrt(T))
             - (R * K * math.exp(-R * T) * (ncdf(d2) if right == "CALL" else -ncdf(-d2)))) / 365
    return delta, theta, gamma, vega

def spot(tk, fecha):
    import yfinance as yf
    h = yf.Ticker(tk).history(start=fecha - pd.Timedelta(days=7), end=fecha + pd.Timedelta(days=4), auto_adjust=False)
    h = h[[d.date() <= fecha for d in h.index]]
    return float(h["Close"].iloc[-1]) if len(h) else None

def main():
    tickers = sys.argv[1:] or ["APLD", "IREN", "WULF", "EOSE", "OUST", "MUU"]
    filas = []
    for tk in tickers:
        archivos = sorted(glob.glob(os.path.join(BASE, f"*-{tk}-*.csv")))
        archivos = [a for a in archivos if "griegas" not in a]
        if not archivos: print(tk, "sin cadena"); continue
        fecha = max(os.path.basename(a)[:10] for a in archivos)
        del_dia = sorted(a for a in archivos if os.path.basename(a).startswith(fecha))
        f = date.fromisoformat(fecha)
        S = spot(tk, f)
        if S is None: print(tk, "sin spot"); continue
        for a in del_dia:
            df = pd.read_csv(a)
            exp = date.fromisoformat(str(df["expiration"].iloc[0])[:10])
            if exp <= f: continue
            T = max((datetime.combine(exp, time(16)) - datetime.combine(f, time(16))).total_seconds(), 3600) / (365 * 86400)
            for _, r in df.iterrows():
                bid, ask = float(r["bid"]), float(r["ask"])
                if bid <= 0 or ask <= bid: continue
                mid = (bid + ask) / 2
                sig = iv(S, float(r["strike"]), T, mid, r["right"])
                if sig is None: continue
                d, th, g, v = griegas(S, float(r["strike"]), T, sig, r["right"])
                filas.append(dict(fecha=fecha, ticker=tk, spot=round(S, 2), expiration=str(exp),
                                  strike=r["strike"], right=r["right"], bid=bid, ask=ask,
                                  volumen=int(r["volume"]), iv=round(sig * 100, 1),
                                  delta=round(d, 3), theta=round(th, 4),
                                  gamma=round(g, 4), vega=round(v, 4)))
        print(tk, fecha, "spot", S)
    if not filas: return
    out = pd.DataFrame(filas)
    fecha = out["fecha"].max()
    destino = os.path.join(BASE, f"griegas-{fecha}.csv")
    out.to_csv(destino, index=False)
    print(len(out), "contratos ->", destino)
    for tk in tickers:
        sub = out[(out.ticker == tk) & (out.right == "CALL")]
        if sub.empty: continue
        exp = sub["expiration"].min()
        sub = sub[sub.expiration == exp]
        cerca = sub.iloc[(sub.strike - sub.spot).abs().argsort()[:5]].sort_values("strike")
        print(f"\n{tk} calls {exp} spot {sub.spot.iloc[0]}")
        print(cerca[["strike", "bid", "ask", "volumen", "iv", "delta", "theta"]].to_string(index=False))

if __name__ == "__main__":
    main()
