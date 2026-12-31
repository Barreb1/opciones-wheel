#!/usr/bin/env python3
"""Colector 5 min: spot + cadena opciones (DTE<=21) libro Wheel + MUU.
Fuente yfinance (retraso ~15 min en opciones). Sin LLM, cero tokens.
Uso: colector-5min.py [--force]  (--force ignora horario de mercado)
Salida: colector/colector-YYYY-MM-DD.csv (append)
"""
import sys, os, math, json, subprocess
from datetime import timedelta
from datetime import datetime, date
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import yfinance as yf

TICKERS = ["APLD", "IREN", "WULF", "EOSE", "OUST", "MUU", "LUNR"]  # LUNR 23-dic: fuera de Polygon por limite 5/min, como EOSE
# Contratos vigilados fuera del DTE<=21: (ticker, vencimiento, tipo, strike)
VIGILADOS = [("APLD", "2027-02-19", "call", 12.0)]
OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "colector")
ET = ZoneInfo("America/New_York")

def mercado_abierto(now):
    if now.weekday() >= 5:
        return False
    minutos = now.hour * 60 + now.minute
    return 9 * 60 + 30 <= minutos <= 16 * 60 + 5

def _ncdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def _npdf(x): return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)

def griegas(spot, strike, dte, iv, tipo):
    if not iv or iv != iv or iv <= 0 or spot <= 0 or strike <= 0:
        return None, None, None
    T = max(dte, 0.5) / 365; r = 0.04
    d1 = (math.log(spot / strike) + (r + iv * iv / 2) * T) / (iv * math.sqrt(T))
    d2 = d1 - iv * math.sqrt(T)
    delta = _ncdf(d1) if tipo == "call" else _ncdf(d1) - 1
    gamma = _npdf(d1) / (spot * iv * math.sqrt(T))
    theta = (-(spot * _npdf(d1) * iv) / (2 * math.sqrt(T))
             - r * strike * math.exp(-r * T) * (_ncdf(d2) if tipo == "call" else -_ncdf(-d2))) / 365
    return round(delta, 4), round(gamma, 5), round(theta, 4)

def perfil(df, bins=60):
    """POC/VAH/VAL 70% repartiendo volumen por solape high-low."""
    if df.empty: return None, None, None
    lo, hi = float(df["Low"].min()), float(df["High"].max())
    if hi <= lo: return lo, hi, lo
    size = (hi - lo) / bins; vb = np.zeros(bins)
    for r in df.itertuples():
        rng = r.High - r.Low
        if rng <= 0: continue
        for b in range(bins):
            ov = max(0.0, min(r.High, lo + size * (b + 1)) - max(r.Low, lo + size * b))
            vb[b] += r.Volume * ov / rng
    poc_i = int(np.argmax(vb)); target = vb.sum() * .70
    acc, up, dn = vb[poc_i], poc_i, poc_i
    while acc < target and (up + 1 < bins or dn - 1 >= 0):
        ua = vb[up + 1] if up + 1 < bins else -1
        da = vb[dn - 1] if dn - 1 >= 0 else -1
        if ua >= da: up += 1; acc += ua
        else: dn -= 1; acc += da
    return (round(lo + size * poc_i + size / 2, 4), round(lo + size * up + size / 2, 4),
            round(lo + size * dn + size / 2, 4))

def shelf(df, bins=60):
    """Shelf PoxisFX medido: borde donde el volumen del perfil cae mas bruscamente
    saliendo del POC. Devuelve shelf_inf, shelf_sup, caida_inf_%, caida_sup_%."""
    if df.empty: return None, None, None, None
    lo, hi = float(df["Low"].min()), float(df["High"].max())
    if hi <= lo: return lo, hi, 0, 0
    size = (hi - lo) / bins; vb = np.zeros(bins)
    for r in df.itertuples():
        rng = r.High - r.Low
        if rng <= 0: continue
        for b in range(bins):
            ov = max(0.0, min(r.High, lo + size * (b + 1)) - max(r.Low, lo + size * b))
            vb[b] += r.Volume * ov / rng
    vb = np.convolve(vb, np.ones(3) / 3, mode="same")  # suavizar 3 bins
    poc_i = int(np.argmax(vb))
    # abajo: mayor caida relativa entre bin i y el de abajo, i<=POC
    dn = [( (vb[i] - vb[i-1]) / vb[i] if vb[i] > 0 else 0, i) for i in range(1, poc_i + 1)]
    up = [( (vb[i] - vb[i+1]) / vb[i] if vb[i] > 0 else 0, i) for i in range(poc_i, bins - 1)]
    cd, idn = max(dn) if dn else (0, poc_i)
    cu, iup = max(up) if up else (0, poc_i)
    return (round(lo + size * idn, 4), round(lo + size * (iup + 1), 4),
            round(cd * 100, 1), round(cu * 100, 1))

def vwap_bandas(df):
    if df.empty or df["Volume"].sum() <= 0: return None, None, None, None
    tp = (df["High"] + df["Low"] + df["Close"]) / 3
    vw = float((tp * df["Volume"]).sum() / df["Volume"].sum())
    var = float((((tp - vw) ** 2) * df["Volume"]).sum() / df["Volume"].sum())
    sd = math.sqrt(max(var, 0))
    return round(vw, 4), round(sd, 4), round(vw + 2 * sd, 4), round(vw - 2 * sd, 4)


def agresion(tk):
    """Indicadores de agresion Radar Forense en velas 5m (ultima vela).
    Validacion 2026-12-19 (6 tickers, 1 mes): capitulacion +1.49%/30m,
    absorcion proxy +0.51%, margin call +0.55%, shift down +0.36%.
    BVC solo es presion/momentum: no detecta absorcion por si solo."""
    df = yf.Ticker(tk).history(period="1mo", interval="5m", prepost=False).dropna(subset=["Close"])
    if len(df) < 60:
        return {}
    vol = df["Volume"]
    q1, q3 = vol.rolling(50).quantile(.25), vol.rolling(50).quantile(.75)
    iqr = vol > q3 + 2.0 * (q3 - q1)
    lr = np.log(df["Close"] / df["Close"].shift(1))
    sigma = lr.rolling(50).std()
    bf = 1 / (1 + np.exp(-1.7055 * (lr / sigma).fillna(0)))
    bd = vol * (2 * bf - 1)
    dc = bd.diff()
    shift_up = (dc > 1.75 * dc.rolling(20).std()) & (bd > 0)
    shift_dn = (dc < -1.75 * dc.rolling(20).std()) & (bd < 0)
    ema13 = df["Close"].ewm(span=13, adjust=False).mean()
    bbp = (df["High"] - ema13) + (df["Low"] - ema13)
    atr = (df["High"] - df["Low"]).rolling(14).mean()
    vma = vol.rolling(50).mean()
    capit = (bbp <= bbp.rolling(20).min()) & (vol > vma * 3)
    mcall = (df["Close"] < df["Open"]) & ((df["Open"] - df["Close"]) > atr * .8) & (vol > vma * 2)
    vext = vol > vma * 3.5
    absorb = iqr & (lr.abs() < sigma * .5)
    hoy = df.index.date == df.index[-1].date()
    sesion = df[hoy]
    semana = df[[d.isocalendar()[:2] == df.index[-1].date().isocalendar()[:2] for d in df.index.date]]
    vw_s, sd_s, banda_sup, banda_inf = vwap_bandas(sesion)
    vw_w, sd_w, banda_sup_w, banda_inf_w = vwap_bandas(semana)
    poc_w, vah_w, val_w = perfil(semana)
    shelf_inf, shelf_sup, shelf_caida_inf, shelf_caida_sup = shelf(semana)
    poc_s, vah_s, val_s = perfil(sesion)
    fechas = sorted(set(df.index.date))
    ayer = df[df.index.date == fechas[-2]] if len(fechas) > 1 else sesion
    poc_a, vah_a, val_a = perfil(ayer)
    shelf_inf_a, shelf_sup_a, _, _ = shelf(ayer)
    mig_poc = round((poc_s / poc_a - 1) * 100, 2) if poc_a else None
    mig_val = round((val_s / val_a - 1) * 100, 2) if val_a else None
    spot_actual = float(df["Close"].iloc[-1])
    apertura = ("DENTRO_VA_AYER" if val_a and vah_a and val_a <= spot_actual <= vah_a else
                "DEBAJO_VA_AYER" if val_a and spot_actual < val_a else "ENCIMA_VA_AYER")
    migracion = ("SUBE" if mig_poc and mig_poc > 1 and mig_val and mig_val > 0 else
                 "BAJA" if mig_poc and mig_poc < -1 and mig_val and mig_val < 0 else "PLANA")
    # Proxy iceberg: toques del shelf inferior en la sesion sin perderlo + volumen ahi.
    # Sin DOM/order IDs no se ve reposicion; se infiere por tests que aguantan.
    if shelf_inf:
        cerca = sesion[(sesion["Low"] <= shelf_inf * 1.003) & (sesion["Close"] >= shelf_inf)]
        toques_shelf = int(len(cerca)); vol_shelf = int(cerca["Volume"].sum())
        aguanta = bool(len(sesion) and sesion["Close"].iloc[-1] >= shelf_inf)
    else:
        toques_shelf, vol_shelf, aguanta = 0, 0, False
    diario = yf.Ticker(tk).history(period="3mo", interval="1d", prepost=False).dropna(subset=["Close"])
    def _ret(n):
        return round(float(diario["Close"].iloc[-1] / diario["Close"].iloc[-1 - n] - 1), 4) if len(diario) > n else None
    def _dist_sma(n):
        return round(float(diario["Close"].iloc[-1] / diario["Close"].rolling(n).mean().iloc[-1] - 1), 4) if len(diario) >= n else None
    # Divergencia CVD-precio (@flashdashtrades 2026-12-27, agregado 2026-12-29):
    # CVD sube y precio plano = vendedor paciente absorbiendo; CVD baja y precio
    # plano = comprador paciente. Brecha normalizada por volumen de la ventana.
    def _div(n):
        bd_n = float(bd.iloc[-n:].sum()); vol_n = float(vol.iloc[-n:].sum())
        ret_n = float(df["Close"].iloc[-1] / df["Close"].iloc[-n] - 1) if len(df) > n else 0.0
        flujo = bd_n / vol_n if vol_n else 0.0
        if flujo > 0.15 and ret_n <= 0.001: estado = "ABSORCION_VENDEDORA"
        elif flujo < -0.15 and ret_n >= -0.001: estado = "ABSORCION_COMPRADORA"
        elif flujo > 0.15 and ret_n > 0.001: estado = "EMPUJE_COMPRA_OK"
        elif flujo < -0.15 and ret_n < -0.001: estado = "EMPUJE_VENTA_OK"
        else: estado = "SIN_DIVERGENCIA"
        return round(flujo, 3), round(ret_n * 100, 2), estado
    cvd_flujo_1h, cvd_ret_1h, cvd_div_1h = _div(12)
    cvd_flujo_sesion, cvd_ret_sesion, cvd_div_sesion = _div(int(hoy.sum())) if int(hoy.sum()) > 12 else (cvd_flujo_1h, cvd_ret_1h, cvd_div_1h)
    i = -1
    if capit.iloc[i]: veredicto = "CAPITULACION"
    elif absorb.iloc[i]: veredicto = "ABSORCION"
    elif shift_dn.iloc[i]: veredicto = "SHIFT_DOWN_ATRAPADOS"
    elif mcall.iloc[i]: veredicto = "MARGIN_CALL"
    elif shift_up.iloc[i]: veredicto = "SHIFT_UP_ATRAPADOS"
    elif vext.iloc[i]: veredicto = "VOL_EXTREME"
    else: veredicto = "NOMINAL"
    return {
        "vela_et": str(df.index[-1]), "cvd_sesion": round(float(bd[hoy].sum())),
        "cvd_flujo_1h": cvd_flujo_1h, "cvd_ret_1h_pct": cvd_ret_1h, "cvd_divergencia_1h": cvd_div_1h,
        "cvd_flujo_sesion": cvd_flujo_sesion, "cvd_ret_sesion_pct": cvd_ret_sesion, "cvd_divergencia_sesion": cvd_div_sesion,
        "bar_delta": round(float(bd.iloc[i])),
        "pressure20": round(float((vol * bf).iloc[-20:].sum() / vol.iloc[-20:].sum()), 3),
        "iqr_outlier": bool(iqr.iloc[i]), "absorcion_proxy": bool(absorb.iloc[i]),
        "capitulacion": bool(capit.iloc[i]), "margin_call": bool(mcall.iloc[i]),
        "vol_extreme": bool(vext.iloc[i]), "shift_down": bool(shift_dn.iloc[i]),
        "shift_up": bool(shift_up.iloc[i]), "agresion": veredicto,
        "vwap_sesion": vw_s, "sd_sesion": sd_s, "banda_sup_2sd": banda_sup, "banda_inf_2sd": banda_inf,
        "vwap_semanal": vw_w, "sd_semanal": sd_w, "banda_sup_sem_2sd": banda_sup_w, "banda_inf_sem_2sd": banda_inf_w,
        "poc_semanal": poc_w, "vah_semanal": vah_w, "val_semanal": val_w,
        "shelf_inf_semanal": shelf_inf, "shelf_sup_semanal": shelf_sup,
        "shelf_caida_inf_pct": shelf_caida_inf, "shelf_caida_sup_pct": shelf_caida_sup,
        "poc_sesion": poc_s, "vah_sesion": vah_s, "val_sesion": val_s,
        "poc_ayer": poc_a, "vah_ayer": vah_a, "val_ayer": val_a,
        "shelf_inf_ayer": shelf_inf_a, "shelf_sup_ayer": shelf_sup_a,
        "apertura_vs_ayer": apertura, "toques_shelf_inf_sesion": toques_shelf,
        "volumen_en_shelf_inf": vol_shelf, "shelf_inf_aguanta": aguanta, "migracion_poc_pct": mig_poc, "migracion_val_pct": mig_val, "migracion": migracion,
        "ema10": round(float(df["Close"].ewm(span=10, adjust=False).mean().iloc[i]), 4),
        "ema50": round(float(df["Close"].ewm(span=50, adjust=False).mean().iloc[i]), 4),
        "atr14_5m": round(float(atr.iloc[i]), 4),
        "ret5d": _ret(5), "ret20d": _ret(20), "dist_sma20": _dist_sma(20), "dist_sma50": _dist_sma(50),
        "volumen_sesion": int(sesion["Volume"].sum()),
    }


def resumen_cadena(filas, ts):
    """Walls direccionales, max pain, drift proxy, GEX aprox y skew por vencimiento."""
    df = pd.DataFrame(filas)
    out = []
    for (tk, exp), sub in df.groupby(["ticker", "expiration"]):
        spot = float(sub.spot.iloc[0])
        def wall(tipo):
            c = sub[(sub.tipo == tipo) & (sub.strike > spot if tipo == "call" else sub.strike < spot)].dropna(subset=["oi"])
            if c.empty: return {}
            w = c.loc[c.oi.idxmax()]
            return {"strike": float(w.strike), "oi": float(w.oi), "vol": float(w.volumen or 0),
                    "vol_oi": round(float(w.volumen or 0) / w.oi, 3) if w.oi else None,
                    "dist_pct": round(float(w.strike / spot - 1), 4), "iv": w.iv, "delta": w.delta}
        cw, pw = wall("call"), wall("put")
        # max pain
        strikes = sorted(sub.strike.unique()); mp, best = None, None
        for K in strikes:
            pago = sum(max(K - r.strike, 0) * (r.oi or 0) for r in sub[sub.tipo=="call"].itertuples()) + \
                   sum(max(r.strike - K, 0) * (r.oi or 0) for r in sub[sub.tipo=="put"].itertuples())
            if best is None or pago < best: best, mp = pago, K
        # drift proxy: prima negociada cerca de walls (wall +-1 strike), calls - puts
        def prima_zona(tipo, centro):
            if centro is None: return 0.0
            grilla = sorted(sub[sub.tipo==tipo].strike.unique())
            if not grilla: return 0.0
            centro = min(grilla, key=lambda x: abs(x-centro)); j = grilla.index(centro)
            zona = grilla[max(0,j-1):j+2]
            z = sub[(sub.tipo==tipo) & (sub.strike.isin(zona))]
            return float((z.volumen.fillna(0) * z.mid.fillna(0) * 100).sum())
        drift = prima_zona("call", cw.get("strike")) - prima_zona("put", pw.get("strike"))
        g = sub.dropna(subset=["gamma","oi"]).copy()
        g["gex"] = g.gamma * g.oi * 100 * spot * spot * .01 * np.where(g.tipo=="call", 1, -1)
        flip = None
        por_strike = g.groupby("strike").gex.sum().sort_index()
        acum = por_strike.cumsum()
        cruces = acum[(acum.shift(1) < 0) & (acum >= 0)]
        if not cruces.empty: flip = float(cruces.index[0])
        atm = sub.iloc[(sub.strike - spot).abs().argsort()[:1]]
        out.append({"ts_et": ts, "ticker": tk, "expiration": exp, "spot": spot,
            "call_wall": cw.get("strike"), "call_wall_oi": cw.get("oi"), "call_wall_vol": cw.get("vol"),
            "call_wall_vol_oi": cw.get("vol_oi"), "call_wall_dist_pct": cw.get("dist_pct"),
            "put_wall": pw.get("strike"), "put_wall_oi": pw.get("oi"), "put_wall_vol": pw.get("vol"),
            "put_wall_vol_oi": pw.get("vol_oi"), "put_wall_dist_pct": pw.get("dist_pct"),
            "max_pain": mp, "net_drift_proxy": round(drift),
            "gex_aprox": round(float(g.gex.sum())) if not g.empty else None, "gamma_flip_aprox": flip,
            "iv_atm": float(atm.iv.iloc[0]) if not atm.empty else None,
            "skew_iv_call_menos_put_wall": round(float(cw["iv"]-pw["iv"]),4) if cw.get("iv")==cw.get("iv") and pw.get("iv")==pw.get("iv") and cw and pw else None})
    return out


def guardar(filas, out):
    df = pd.DataFrame(filas)
    v = 2
    while os.path.exists(out):
        with open(out) as f: header = f.readline().strip().split(",")
        if header == list(df.columns): break
        out = out.rsplit("-v", 1)[0].replace(".csv", "") + f"-v{v}.csv"; v += 1
    df.to_csv(out, mode="a", header=not os.path.exists(out), index=False)
    return out

POLYGON_TICKERS = ["APLD", "IREN", "WULF", "OUST", "MUU"]  # EOSE fuera: limite gratis 5 llamadas/min

def polygon_semanal(tk, now):
    """Barras Polygon 5m semana en curso: VWAP con vw por barra, perfil, nº trades.
    Solo 5 tickers (EOSE fuera por limite gratis). Falla -> columnas vacias."""
    vacio = {k: None for k in ("polygon_vwap_semanal","polygon_sd_semanal","polygon_banda_sup_sem_2sd",
             "polygon_banda_inf_sem_2sd","polygon_poc_semanal","polygon_vah_semanal","polygon_val_semanal",
             "polygon_trades_semana","polygon_ultima_barra_vw","polygon_ultima_barra_trades")}
    if tk not in POLYGON_TICKERS:
        return vacio
    lunes = now.date() - timedelta(days=now.weekday())
    try:
        r = subprocess.run(["python3", os.path.expanduser("~/workspace/custom-connectors/custom.polygon/bin/poly.py"),
                            "bars", f"ticker={tk}", "mult=5", "timespan=minute",
                            f"from={lunes}", f"to={now.date()}"],
                           capture_output=True, text=True, timeout=30)
        data = json.loads(r.stdout)
        filas = []
        for b in data.get("results", []):
            ts = pd.Timestamp(b["t"], unit="ms", tz="UTC").tz_convert(ET)
            if 9*60+30 <= ts.hour*60+ts.minute < 16*60:
                filas.append({"Open": b["o"], "High": b["h"], "Low": b["l"], "Close": b["c"],
                              "Volume": b["v"], "vw": b.get("vw"), "n": b.get("n", 0)})
        df = pd.DataFrame(filas)
        if df.empty: return vacio
        vw = float((df.vw.fillna(df.Close) * df.Volume).sum() / df.Volume.sum())
        var = float((((df.vw.fillna(df.Close) - vw) ** 2) * df.Volume).sum() / df.Volume.sum())
        sd = math.sqrt(max(var, 0))
        poc, vah, val = perfil(df)
        return {"polygon_vwap_semanal": round(vw,4), "polygon_sd_semanal": round(sd,4),
                "polygon_banda_sup_sem_2sd": round(vw+2*sd,4), "polygon_banda_inf_sem_2sd": round(vw-2*sd,4),
                "polygon_poc_semanal": poc, "polygon_vah_semanal": vah, "polygon_val_semanal": val,
                "polygon_trades_semana": int(df.n.sum()),
                "polygon_ultima_barra_vw": df.vw.iloc[-1], "polygon_ultima_barra_trades": int(df.n.iloc[-1])}
    except Exception as e:
        print(tk, "POLYGON ERROR", repr(e)[:100])
        return vacio


def main():
    force = "--force" in sys.argv
    now = datetime.now(ET)
    if not force and not mercado_abierto(now):
        print(f"mercado cerrado {now:%Y-%m-%d %H:%M} ET, sin colectar")
        return 0
    os.makedirs(OUTDIR, exist_ok=True)
    filas = []
    filas_agresion = []
    try: vix = round(float(yf.Ticker("^VIX").history(period="2d")["Close"].iloc[-1]), 2)
    except Exception: vix = None
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    for tk in TICKERS:
        try:
            t = yf.Ticker(tk)
            spot = float(t.fast_info["lastPrice"])
            exps = [e for e in t.options
                    if 0 <= (date.fromisoformat(e) - now.date()).days <= 21][:3]
            for exp in exps:
                ch = t.option_chain(exp)
                for tipo, df in (("call", ch.calls), ("put", ch.puts)):
                    df = df[(df.strike >= spot * 0.6) & (df.strike <= spot * 1.4)]
                    for r in df.itertuples():
                        filas.append({
                            "ts_et": ts, "ticker": tk, "spot": round(spot, 4),
                            "expiration": exp, "tipo": tipo, "strike": r.strike,
                            "bid": r.bid, "ask": r.ask, "last": r.lastPrice,
                            "volumen": r.volume, "oi": r.openInterest,
                            "iv": r.impliedVolatility,
                            **dict(zip(("delta","gamma","theta"), griegas(spot, r.strike, (date.fromisoformat(exp)-now.date()).days, r.impliedVolatility, tipo))),
                            "spread": round(r.ask-r.bid,4) if r.ask==r.ask and r.bid==r.bid else None,
                            "mid": round((r.ask+r.bid)/2,4) if r.ask==r.ask and r.bid==r.bid and r.bid>0 else r.lastPrice,
                        })
            for v_tk, v_exp, v_tipo, v_strike in VIGILADOS:
                if v_tk != tk or v_exp in exps or v_exp not in t.options:
                    continue
                ch = t.option_chain(v_exp)
                df = ch.calls if v_tipo == "call" else ch.puts
                df = df[df.strike == v_strike]
                for r in df.itertuples():
                    filas.append({
                        "ts_et": ts, "ticker": tk, "spot": round(spot, 4),
                        "expiration": v_exp, "tipo": v_tipo, "strike": r.strike,
                        "bid": r.bid, "ask": r.ask, "last": r.lastPrice,
                        "volumen": r.volume, "oi": r.openInterest,
                        "iv": r.impliedVolatility,
                        **dict(zip(("delta","gamma","theta"), griegas(spot, r.strike, (date.fromisoformat(v_exp)-now.date()).days, r.impliedVolatility, v_tipo))),
                        "spread": round(r.ask-r.bid,4) if r.ask==r.ask and r.bid==r.bid else None,
                        "mid": round((r.ask+r.bid)/2,4) if r.ask==r.ask and r.bid==r.bid and r.bid>0 else r.lastPrice,
                    })
            ag = agresion(tk)
            if ag:
                filas_agresion.append({"ts_et": ts, "ticker": tk, "spot": round(spot, 4), "vix": vix, **ag, **polygon_semanal(tk, now)})
            print(tk, "spot", round(spot, 2), "exps", exps, ag.get("agresion", ""))
        except Exception as e:
            print(tk, "ERROR", repr(e)[:120])
    if not filas:
        print("sin filas")
        return 1
    out = os.path.join(OUTDIR, f"colector-{now:%Y-%m-%d}.csv")
    out = guardar(filas, out)
    print(f"{len(filas)} filas -> {out}")
    if filas_agresion:
        out_ag = os.path.join(OUTDIR, f"agresion-{now:%Y-%m-%d}.csv")
        out_ag = guardar(filas_agresion, out_ag)
        print(f"{len(filas_agresion)} filas agresion -> {out_ag}")
    resumen = resumen_cadena(filas, ts)
    if resumen:
        out_r = os.path.join(OUTDIR, f"resumen-walls-{now:%Y-%m-%d}.csv")
        out_r = guardar(resumen, out_r)
        print(f"{len(resumen)} filas resumen walls -> {out_r}")
    # Alertas de objetivos: cada corrida revisa toque, deduplica por dia.
    try:
        mon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor-objetivos.py")
        r = subprocess.run([sys.executable, mon], capture_output=True, text=True, timeout=60)
        salida = (r.stdout or "").strip()
        alertas = [l for l in salida.splitlines() if l.startswith("ALERTA")]
        if alertas:
            # Ultima linea = alertas unidas; exit 2 despierta el hook (silent en exito).
            print(" ; ".join(alertas))
            return 2
        if salida:
            print(salida)
    except Exception as e:
        print("monitor-objetivos ERROR", repr(e)[:120])
    return 0

if __name__ == "__main__":
    sys.exit(main())
