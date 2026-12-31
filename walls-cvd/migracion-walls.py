#!/usr/bin/env python3
"""Migracion intradia de walls (forma @asndtrading, orden usuario 2026-12-30).
Lee resumen-walls-YYYY-MM-DD.csv del colector 1min y reporta escalones:
hora en que put/call wall cambia de strike, spot en ese momento, distancia.
Uso: migracion-walls.py [fecha] [ticker...]
"""
import csv, sys, os, datetime
from collections import defaultdict

fecha = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1][0].isdigit() else datetime.date.today().isoformat()
tickers = [a.upper() for a in sys.argv[1:] if not a[0].isdigit()]
path = os.path.join(os.path.dirname(__file__), "colector", f"resumen-walls-{fecha}.csv")
filas = defaultdict(list)
with open(path) as f:
    for r in csv.DictReader(f):
        if not tickers or r["ticker"] in tickers:
            filas[(r["ticker"], r["expiration"])].append(r)

for (tk, exp), rs in sorted(filas.items()):
    print(f"\n{tk} {exp}")
    for lado in ("put_wall", "call_wall"):
        prev = None
        for r in rs:
            w = float(r[lado]) if r[lado] else None; spot = float(r["spot"])
            if w is None: continue
            if prev is None:
                print(f"  {lado} {r['ts_et'][11:16]} abre {w} spot {spot} dist {spot-w:+.2f}")
            elif w != prev:
                print(f"  {lado} {r['ts_et'][11:16]} {prev} -> {w} spot {spot} dist {spot-w:+.2f} "
                      f"OI {r[lado+'_oi']} vol {r[lado+'_vol']}")
            prev = w
