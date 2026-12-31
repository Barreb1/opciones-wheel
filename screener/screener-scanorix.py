#!/usr/bin/env python3
"""Screener forma Scanorix/PutFinder (2026-12-30, orden usuario).
Estrategia -> tickers donde encaja; ticker -> perfiles lado a lado.
Embudo: rango 7-60 DTE presentacion (regla DTE suya no cambia), liquidez OI/vol,
numero principal prima/DTE = $/dia que entra por lote (orden usuario 30-dic:
el strike solo marca el riesgo), %/dia comparable secundario, IV vs RV20 puerta semanal/alargar.
Uso: screener-scanorix.py MUU APLD ...  (sin args: libro + candidatos)
Prima = bid Yahoo (last queda rancio en strikes sin cotizacion: MUU K13 ene-15
last $2.30 del 9-dic con bid $0 el 30-dic; sin bid no hay fila). Bid vivo manda JSON broker.
"""
import sys, datetime
import numpy as np
import yfinance as yf

LIBRO = ["MUU", "LUNR", "APLD", "IREN", "OUST", "WULF", "EOSE", "BB"]
CANDIDATOS = ["AG", "HIMS", "NTLA", "BEAM", "OSPN", "OKLO", "SMR", "NNE"]


def rv20(t):
    h = t.history(period="3mo")["Close"].dropna()
    if len(h) < 21:
        return None
    return float(np.log(h / h.shift()).tail(20).std() * np.sqrt(252) * 100)


def earnings(t):
    try:
        cal = t.calendar or {}
        fechas = cal.get("Earnings Date") or []
        return fechas[0] if fechas else None
    except Exception:
        return None


def iv_rank_percentil(tk):
    """IV rank + percentil moomoo del snapshot neuronal (Scanorix: ambos, no solo rank).
    Un spike de earnings hunde el rank meses; el percentil cuenta todos los dias."""
    import csv, os
    path = os.path.join(os.path.dirname(__file__), "neuronal-moomoo-theta.csv")
    fila = None
    try:
        with open(path) as f:
            for r in csv.DictReader(f):
                if r["ticker"] == tk and r.get("iv_rank"):
                    fila = r
    except Exception:
        pass
    if not fila:
        return None, None, None
    return float(fila["iv_moomoo"]), float(fila["iv_rank"]), float(fila["iv_percentil"])


def perfiles(tk):
    t = yf.Ticker(tk)
    spot = float(t.fast_info.last_price)
    earn = earnings(t)
    today = datetime.date.today()
    filas = []
    for exp in t.options:
        dte = (datetime.date.fromisoformat(exp) - today).days
        if dte < 3 or dte > 60:
            continue
        c = t.option_chain(exp).calls
        c = c[(c.strike >= spot * 0.95) & (c.strike <= spot * 1.35) & (c.bid > 0)]
        for _, r in c.iterrows():
            filas.append({
                "ticker": tk, "spot": round(spot, 2), "expiry": exp, "dte": dte,
                "strike": float(r.strike), "room_pct": round((r.strike / spot - 1) * 100, 1),
                "prima_bid": float(r.bid),
                "pct_dia": round(float(r.bid) / float(r.strike) * 100 / dte, 3),
                "usd_dia_lote": round(float(r.bid) * 100 / dte, 2),
                "be": round(float(r.strike) + float(r.bid), 2),
                "oi": int(r.openInterest) if r.openInterest == r.openInterest else 0,
                "vol": int(r.volume) if r.volume == r.volume else 0,
                "cruza_earnings": bool(earn and datetime.date.fromisoformat(exp) >= earn),
                # @4c_ema: volumen > OI = entrada nueva, no cierre
                "vol_oi": round(float(r.volume) / float(r.openInterest), 2)
                if r.volume == r.volume and r.openInterest == r.openInterest and r.openInterest > 0 else 0,
            })
    return spot, rv20(t), filas, earn


def main():
    tickers = [a.upper() for a in sys.argv[1:]] or LIBRO + CANDIDATOS
    print(f"{'ticker':6} {'spot':>7} {'RV20':>5}  mejor $/dia/lote liquido (OI>=200) hasta 60d")
    detalle = {}
    for tk in tickers:
        try:
            spot, rv, filas, earn = perfiles(tk)
        except Exception as e:
            print(tk, "error", e); continue
        detalle[tk] = (spot, rv, filas, earn)
        liq = [f for f in filas if f["oi"] >= 200]
        mejor = max(liq, key=lambda f: f["usd_dia_lote"]) if liq else None
        if mejor:
            print(f"{tk:6} {spot:7.2f} {rv or 0:5.0f}  {mejor['expiry']} K{mejor['strike']} "
                  f"${mejor['usd_dia_lote']:.2f}/dia/lote ({mejor['pct_dia']:.3f}%/dia) room {mejor['room_pct']}% OI {mejor['oi']} vol {mejor['vol']}")
        else:
            print(f"{tk:6} {spot:7.2f} {rv or 0:5.0f}  sin liquidez OI>=200")
    # Ticker -> perfiles: top por vencimiento para los pedidos explicitos
    for tk in [a.upper() for a in sys.argv[1:]]:
        if tk not in detalle:
            continue
        spot, rv, filas, earn = detalle[tk]
        iv, rank, pct = iv_rank_percentil(tk)
        iv_txt = f" IV {iv:.0f} rank {rank:.0f} percentil {pct:.0f}" if iv else " IV s/d"
        print(f"\n{tk} ${spot:.2f} RV20 {rv:.0f}{iv_txt} earnings {earn or 's/d'} — perfiles liquidos por $/dia/lote")
        for f in sorted([x for x in filas if x["oi"] >= 100], key=lambda x: -x["usd_dia_lote"])[:8]:
            print(f"  {f['expiry']} {f['dte']}d K{f['strike']} prima {f['prima_bid']} "
                  f"${f['usd_dia_lote']:.2f}/dia/lote ({f['pct_dia']:.3f}%/dia) room {f['room_pct']}% BE {f['be']} OI {f['oi']} vol {f['vol']}"
                  f" vol/OI {f['vol_oi']}{' ENTRADA-NUEVA' if f['vol_oi'] > 1 else ''}"
                  f"{' CRUZA-EARNINGS' if f['cruza_earnings'] else ''}")


if __name__ == "__main__":
    main()
