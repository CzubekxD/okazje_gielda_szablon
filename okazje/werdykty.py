"""Trafność werdyktów z porannego raportu (akcja=werdykt w dzienniku): KUP, NIE KUPUJ i TRZYMAJ kontra SPY.

NIE KUPUJ jest trafne, gdy walor wypadł gorzej niż ETF; KUP i TRZYMAJ, gdy wypadł lepiej. Werdykt zapada rano
przed sesją, więc liczymy od otwarcia tego samego dnia.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

RODZAJE = ("KUP", "NIE KUPUJ", "TRZYMAJ")
WZOR = re.compile(r"\s*(NIE KUPUJ|KUP|TRZYMAJ)\b", re.I)


def werdykty_z_dziennika(wiersze: list[dict]) -> list[dict]:
    """Wiersze werdyktów w kształcie sygnału, żeby ocenił je ewaluacja.oce_sygnal."""
    from .ceny import rynek_z_symbolu

    wynik = []
    for w in wiersze:
        m = WZOR.match(w.get("uwagi") or "")
        if (w.get("akcja") or "").strip().lower() != "werdykt" or not m:
            continue
        ticker, rynek = rynek_z_symbolu((w.get("ticker") or "").strip())
        dzien = w["data"].strip()
        wynik.append({"ticker": ticker, "rynek": (w.get("rynek") or "").strip() or rynek,
                      "waluta": (w.get("waluta") or "USD").strip(), "data": dzien, "werdykt": m.group(1).upper(),
                      "poziom": "", "typy": [], "widelki": {},
                      "data_notowania": (date.fromisoformat(dzien) - timedelta(days=1)).isoformat()})
    return wynik


def podsumuj(pary: list[tuple[dict, dict]], okna=(5, 20)) -> dict:
    """pary = [(werdykt, wynik oce_sygnal)] -> lista i trafność według rodzaju werdyktu."""
    lista = [{**{k: v[k] for k in ("ticker", "rynek", "data", "werdykt")},
              "przewaga": {str(n): (o["okna"].get(str(n)) or {}).get("przewaga") for n in okna}} for v, o in pary]
    wg = {}
    for rodzaj in RODZAJE:
        moje = [x for x in lista if x["werdykt"] == rodzaj]
        wg[rodzaj] = {"werdyktow": len(moje)}
        for n in okna:
            prz = [x["przewaga"][str(n)] for x in moje if x["przewaga"][str(n)] is not None]
            wg[rodzaj][f"okno_{n}"] = {
                "ocenionych": len(prz), "srednia_przewaga": sum(prz) / len(prz) if prz else None,
                "trafnych": sum(p < 0 if rodzaj == "NIE KUPUJ" else p > 0 for p in prz)}
    return {"lista": lista, "wg_werdyktu": wg, "uwaga": "zwroty przed kosztami"}
