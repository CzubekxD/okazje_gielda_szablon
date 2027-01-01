"""Śledzenie dna: ile jeszcze spadną spółki wskazane w dzienniku (akcja=sledz_dno) i od kiedy nie ma nowego dołka.

Prośba Matiego (01.01.2027). To ciekawość i nauka, nie sygnał kupna: w próbie na historii spokój po spadku
zmniejszał ryzyko nowego dołka, ale zakup po nim nie wygrywał pewnie z ETF-em.
"""
from __future__ import annotations

import pandas as pd

MAKS_SESJI = 60   # dłużej nie śledzimy
SPOKOJ_SESJI = 10  # tyle sesji bez nowego dołka = „uspokoił się”


def do_sledzenia(wiersze: list[dict]) -> list[dict]:
    from .ceny import rynek_z_symbolu

    wynik = []
    for w in wiersze:
        if (w.get("akcja") or "").strip().lower() != "sledz_dno":
            continue
        ticker, rynek = rynek_z_symbolu((w.get("ticker") or "").strip())
        wynik.append({"ticker": ticker, "rynek": (w.get("rynek") or "").strip() or rynek,
                      "waluta": (w.get("waluta") or "USD").strip(), "data": w["data"].strip(),
                      "data_notowania": w["data"].strip()})
    return wynik


def stan_dna(s: dict, cena: pd.DataFrame | None) -> dict:
    """Od ostatniego zamknięcia w dniu startu: kurs, najniższe zamknięcie i liczba sesji bez nowego dołka."""
    w = {**{k: s[k] for k in ("ticker", "rynek", "waluta")}, "od": s["data"], "status": "brak_notowan"}
    if cena is None or cena.empty:
        return w
    i = int((cena.index <= pd.Timestamp(s["data"])).sum()) - 1
    if i < 0:
        return w
    c = cena["Close"].iloc[i:i + 1 + MAKS_SESJI]
    dno = len(c) - 1 - int(c.to_numpy()[::-1].argmin())  # przy równych zamknięciach ostatnie
    start, ostatni, bez_dolka = float(c.iloc[0]), float(c.iloc[-1]), len(c) - 1 - dno
    return {**w, "kurs_startu": start, "kurs": ostatni, "data_kursu": str(c.index[-1].date()), "sesji": len(c) - 1,
            "zmiana": ostatni / start - 1, "dolek": float(c.iloc[dno]), "data_dolka": str(c.index[dno].date()),
            "najnizej": float(c.iloc[dno]) / start - 1, "nad_dolkiem": ostatni / float(c.iloc[dno]) - 1,
            "sesji_bez_dolka": bez_dolka,
            "status": "koniec" if len(c) > MAKS_SESJI else "uspokoil_sie" if bez_dolka >= SPOKOJ_SESJI else "sledzimy"}
