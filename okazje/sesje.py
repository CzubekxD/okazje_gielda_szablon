"""Która sesja powinna już być w danych i czy notowania są aktualne.

Yahoo bywa spóźnione: zdarza się, że po zamknięciu sesji nadal oddaje ostatnią świecę sprzed dnia
(np. 16.12.2026 rano przyszły kursy z 14.12, bez sesji 15.12). Ten moduł pozwala to wykryć.
Święta giełdowe nie są uwzględniane, więc w święto wynik „nieaktualne” jest fałszywym alarmem.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import pandas as pd

# Godzina (UTC), po której uznajemy sesję za zamkniętą, z zapasem na czas letni i zimowy.
# USA: 16:00 Nowy Jork = 21:00 UTC zimą, 20:00 latem. GPW: 17:05 Warszawa = 16:05 UTC zimą, 15:05 latem.
# EU: Xetra 17:30, Euronext i Mediolan 17:35, Madryt 17:35 (CET) = ok. 16:35 UTC zimą.
ZAMKNIECIE_UTC = {"USA": time(21, 15), "GPW": time(16, 15), "EU": time(16, 50)}


def oczekiwana_sesja(rynek: str, teraz: datetime | None = None) -> date:
    """Ostatni dzień roboczy, którego sesja na danym rynku już się zakończyła."""
    teraz = (teraz or datetime.now(timezone.utc)).astimezone(timezone.utc)
    d = teraz.date()
    if teraz.time() < ZAMKNIECIE_UTC.get(rynek, ZAMKNIECIE_UTC["USA"]):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def obetnij_niepelna(df: pd.DataFrame, rynek: str, teraz: datetime | None = None) -> pd.DataFrame:
    """Usuwa świecę trwającej sesji (z dnia późniejszego niż ostatnia zamknięta sesja)."""
    if df.empty:
        return df
    granica = oczekiwana_sesja(rynek, teraz)
    return df[[d.date() <= granica for d in pd.DatetimeIndex(df.index)]]


def nieaktualny(data_notowania: str | None, rynek: str, teraz: datetime | None = None) -> bool:
    """True, gdy ostatnie notowanie jest starsze niż ostatnia zamknięta sesja."""
    if not data_notowania:
        return True
    return date.fromisoformat(str(data_notowania)[:10]) < oczekiwana_sesja(rynek, teraz)


def ocen_aktualnosc(podsum: dict, teraz: datetime | None = None) -> dict:
    """Podsumowanie aktualności notowań: {(ticker, rynek): fakty} -> słownik do latest.json."""
    rynki = sorted({r for _, r in podsum}) or ["USA"]
    stare = sorted(f"{t} ({f.get('data_notowania')})" for (t, r), f in podsum.items()
                   if nieaktualny(f.get("data_notowania"), r, teraz))
    return {
        "dane_aktualne": not stare,
        "oczekiwana_sesja": {r: oczekiwana_sesja(r, teraz).isoformat() for r in rynki},
        "nieaktualne": len(stare),
        "przyklady": stare[:10],
    }
