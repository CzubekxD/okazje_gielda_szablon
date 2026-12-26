"""Pobieranie notowań z Yahoo Finance (yfinance). Darmowe, nieoficjalne, bywa zawodne."""
from __future__ import annotations

import io
import logging
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pandas as pd
import requests
import yfinance as yf

from . import sesje
from .wskazniki import podsumuj

log = logging.getLogger(__name__)
WIKI_SP500 = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
WIKI_SP400 = "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies"


@lru_cache  # skład pobrany raz jest ten sam w całym przebiegu (run dzieli po nim spółki na raport i cień)
def _sklad_z_wikipedii(url: str, minimum: int) -> tuple[str, ...]:
    html = requests.get(url, headers={"User-Agent": "Mozilla/5.0 okazje-gieldowe"}, timeout=30).text
    tabela = next(t for t in pd.read_html(io.StringIO(html)) if "Symbol" in t.columns)
    sklad = [s.replace(".", "-") for s in tabela["Symbol"].astype(str)]
    if len(sklad) < minimum:  # zmieniony układ strony: lepiej błąd w raporcie niż po cichu mniej spółek
        raise ValueError(f"tylko {len(sklad)} spółek w tabeli {url}")
    return tuple(sklad)


def sklad_sp500() -> list[str]:
    return list(_sklad_z_wikipedii(WIKI_SP500, 450))


def sklad_sp400() -> list[str]:
    """S&P MidCap 400: średnie spółki z USA."""
    return list(_sklad_z_wikipedii(WIKI_SP400, 350))


# Waluta notowań na rynku. "EU" = giełdy europejskie (tickery z sufiksem Yahoo, np. SAP.DE); poza strefą euro
# walutę daje sufiks (WALUTA_SUFIKSU).
WALUTA_RYNKU = {"USA": "USD", "GPW": "PLN", "EU": "EUR"}
SUFIKSY_EU = (".DE", ".PA", ".AS", ".MI", ".MC", ".BR", ".HE", ".LS", ".VI", ".IR",
              ".L", ".SW", ".ST", ".CO", ".OL")
WALUTA_SUFIKSU = {".L": "GBP", ".SW": "CHF", ".ST": "SEK", ".CO": "DKK", ".OL": "NOK"}
# Kurs przyjmowany, gdy Yahoo nie odda bieżącego (grudzień 2026)
KURS_ZAPASOWY_PLN = {"USD": 4.0, "EUR": 4.25, "GBP": 5.3, "CHF": 4.8, "SEK": 0.39, "DKK": 0.59, "NOK": 0.41}


def sufiks(ticker: str) -> str:
    return "." + ticker.rsplit(".", 1)[1] if "." in ticker else ""


def waluta_waloru(ticker: str, rynek: str) -> str:
    if rynek != "EU":
        return WALUTA_RYNKU[rynek]
    return WALUTA_SUFIKSU.get(sufiks(ticker), "EUR")


def w_funtach(ticker: str, df: pd.DataFrame) -> pd.DataFrame:
    """Londyn notuje w pensach; dalej wszystko liczymy w funtach."""
    if sufiks(ticker) != ".L":
        return df
    kolumny = [k for k in ("Open", "High", "Low", "Close", "Adj Close") if k in df.columns]
    return df.assign(**{k: df[k] / 100 for k in kolumny})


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
                wynik[sym] = w_funtach(sym, (dane[sym] if len(paczka) > 1 else dane).dropna(subset=["Close"]))
            except Exception as e:  # noqa: BLE001
                bledy.append(f"{sym}: {e}")
    return wynik


def pobierz(tickery: list[tuple[str, str]], okres: str = "13mo",
            teraz: datetime | None = None, podsumowanie=podsumuj) -> tuple[dict, list[str]]:
    """Zwraca ({(ticker, rynek): podsumowanie}, [błędy]). tickery = [(ticker, rynek)].

    podsumowanie: funkcja licząca wynik jednego waloru z jego notowań (DataFrame).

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
            wyniki[symbole[sym]] = podsumowanie(df)
        except Exception as e:  # noqa: BLE001
            bledy.append(f"{sym}: {e}")
    return wyniki, bledy


def kurs_pln(waluta: str) -> float:
    """Kurs waluty w złotych z Yahoo (np. USD -> USDPLN=X)."""
    df = yf.download(f"{waluta}PLN=X", period="5d", progress=False, auto_adjust=False)
    return float(df["Close"].dropna().iloc[-1].squeeze())


def kurs_usdpln() -> float:
    return kurs_pln("USD")
