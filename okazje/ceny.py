"""Pobieranie notowań z Yahoo Finance (yfinance). Darmowe, nieoficjalne, bywa zawodne."""
from __future__ import annotations

import io
import logging
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
import yfinance as yf

from . import sesje
from .wskazniki import podsumuj

log = logging.getLogger(__name__)
WIKI_SP500 = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def sklad_sp500() -> list[str]:
    html = requests.get(WIKI_SP500, headers={"User-Agent": "Mozilla/5.0 okazje-gieldowe"}, timeout=30).text
    tabela = pd.read_html(io.StringIO(html))[0]
    return [s.replace(".", "-") for s in tabela["Symbol"].astype(str)]


# Waluta notowań na rynku. "EU" = giełdy strefy euro (tickery z sufiksem Yahoo, np. SAP.DE).
WALUTA_RYNKU = {"USA": "USD", "GPW": "PLN", "EU": "EUR"}
SUFIKSY_EU = (".DE", ".PA", ".AS", ".MI", ".MC", ".BR", ".HE", ".LS", ".VI", ".IR")


def symbol_yahoo(ticker: str, rynek: str) -> str:
    return f"{ticker}.WA" if rynek == "GPW" else ticker


def rynek_z_symbolu(symbol: str) -> tuple[str, str]:
    """'CDR.WA' -> ('CDR', 'GPW'); 'SAP.DE' -> ('SAP.DE', 'EU'); 'NVDA' -> ('NVDA', 'USA')."""
    s = symbol.upper()
    if s.endswith(".WA"):
        return s.removesuffix(".WA"), "GPW"
    if s.endswith(SUFIKSY_EU):
        return s, "EU"
    return s, "USA"


def _pobierz_paczki(lista: list[str], bledy: list[str], **parametry) -> dict:
    """Pobiera notowania paczkami po 100 symboli; zwraca {symbol: DataFrame}."""
    wynik = {}
    for i in range(0, len(lista), 100):
        paczka = lista[i : i + 100]
        dane = None
        for proba in range(3):  # Yahoo bywa kapryśne: 3 próby z przerwą
            try:
                dane = yf.download(paczka, interval="1d", group_by="ticker", auto_adjust=False,
                                   progress=False, threads=True, **parametry)
                break
            except Exception as e:  # noqa: BLE001
                if proba == 2:
                    bledy.append(f"yfinance paczka {i}: {e}")
                time.sleep(5 * (proba + 1))
        time.sleep(2)
        if dane is None:
            continue
        for sym in paczka:
            try:
                wynik[sym] = (dane[sym] if len(paczka) > 1 else dane).dropna(subset=["Close"])
            except Exception as e:  # noqa: BLE001
                bledy.append(f"{sym}: {e}")
    return wynik


def pobierz(tickery: list[tuple[str, str]], okres: str = "13mo",
            teraz: datetime | None = None) -> tuple[dict, list[str]]:
    """Zwraca ({(ticker, rynek): podsumowanie}, [błędy]). tickery = [(ticker, rynek)].

    Bierze tylko zamknięte sesje (świeca trwającej sesji jest odcinana). Gdy ostatnia zamknięta
    sesja nie przyszła, pobiera te walory drugi raz innym zapytaniem (start/end zamiast period).
    """
    teraz = teraz or datetime.now(timezone.utc)
    symbole = {symbol_yahoo(t, r): (t, r) for t, r in tickery}
    bledy: list[str] = []
    ramki = _pobierz_paczki(list(symbole), bledy, period=okres)

    def przytnij(sym, df):
        return sesje.obetnij_niepelna(df, symbole[sym][1], teraz)

    ramki = {s: przytnij(s, df) for s, df in ramki.items()}
    stare = [s for s in symbole if s not in ramki or ramki[s].empty
             or sesje.nieaktualny(str(ramki[s].index[-1].date()), symbole[s][1], teraz)]
    if stare:
        log.warning("Brak ostatniej sesji dla %d walorów, ponawiam pobranie", len(stare))
        dni = {"13mo": 400, "3mo": 100}.get(okres, 400)
        ponowne = _pobierz_paczki(stare, [], start=(teraz - timedelta(days=dni)).date().isoformat(),
                                  end=(teraz + timedelta(days=1)).date().isoformat())
        for s, df in ponowne.items():
            df = przytnij(s, df)
            if not df.empty and (s not in ramki or ramki[s].empty or df.index[-1] > ramki[s].index[-1]):
                ramki[s] = df

    wyniki = {}
    for sym, df in ramki.items():
        if len(df) < 30:
            bledy.append(f"{sym}: za mało notowań ({len(df)})")
            continue
        try:
            wyniki[symbole[sym]] = podsumuj(df)
        except Exception as e:  # noqa: BLE001
            bledy.append(f"{sym}: {e}")
    return wyniki, bledy


def kurs_pln(waluta: str) -> float:
    """Kurs waluty w złotych z Yahoo (np. USD -> USDPLN=X)."""
    df = yf.download(f"{waluta}PLN=X", period="5d", progress=False, auto_adjust=False)
    return float(df["Close"].dropna().iloc[-1].squeeze())


def kurs_usdpln() -> float:
    return kurs_pln("USD")
