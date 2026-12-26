"""Linijka „inne aktywa” w raporcie: trend złota i Bitcoina. Informacja, nie sygnał kupna.

Badanie z 25.12.2026 nie znalazło dla nich sprawdzonego momentu zakupu, więc kod podaje tylko, czy kurs
jest nad czy pod średnią 10-miesięczną. Trend liczymy na długich seriach w dolarach (GLD, BTC-USD),
bo europejskie i polskie odpowiedniki miewają w Yahoo błędne lub zamrożone kursy.
"""
from __future__ import annotations

import pandas as pd

# symbol Yahoo -> nazwa w raporcie. Rynek „USA” obcina też świecę Bitcoina z trwającego dnia.
AKTYWA = {"GLD": "złoto", "BTC-USD": "Bitcoin"}
MIESIECY = 10


def trend(df: pd.DataFrame) -> dict:
    """Kurs wobec średniej z zamknięć ostatnich 10 miesięcy (bieżący miesiąc = ostatni kurs)."""
    close = df["Close"].dropna()
    miesiace = close.groupby(pd.DatetimeIndex(close.index).to_period("M")).last().tail(MIESIECY)
    if len(miesiace) < MIESIECY:
        raise ValueError(f"za mało historii ({len(miesiace)} z {MIESIECY} miesięcy)")
    kurs, srednia = float(close.iloc[-1]), float(miesiace.mean())
    return {
        "data_notowania": str(close.index[-1].date()),
        "kurs_usd": round(kurs, 2),
        "srednia_10m": round(srednia, 2),
        "wobec_sredniej": round(kurs / srednia - 1, 4),
        "trend": "nad" if kurs > srednia else "pod",
    }


def pobierz() -> tuple[list[dict], list[str]]:
    """([{'symbol', 'nazwa', ...trend}], [błędy]). Brak danych jednego aktywa nie usuwa drugiego."""
    from . import ceny

    wyniki, bledy = ceny.pobierz([(s, "USA") for s in AKTYWA], podsumowanie=trend)
    linijki = [{"symbol": s, "nazwa": n, **wyniki[(s, "USA")]} for s, n in AKTYWA.items() if (s, "USA") in wyniki]
    return linijki, [f"inne aktywa: {b}" for b in bledy]
