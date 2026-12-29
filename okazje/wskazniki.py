"""Wskaźniki liczone z dziennych notowań (DataFrame z kolumnami High, Low, Close, Volume)."""
from __future__ import annotations

import math

import pandas as pd


def atr(df: pd.DataFrame, okres: int = 14) -> float:
    """Średni prawdziwy zakres (ATR) z ostatnich `okres` sesji."""
    high, low, close = df["High"], df["Low"], df["Close"]
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    wynik = tr.tail(okres).mean()
    return float(wynik) if not math.isnan(wynik) else float("nan")


def stopa_zwrotu(close: pd.Series, sesje: int) -> float:
    """Zmiana ceny zamknięcia względem `sesje` sesji wstecz (np. -0.12 = -12%)."""
    if len(close) <= sesje:
        return float("nan")
    return float(close.iloc[-1] / close.iloc[-1 - sesje] - 1)


def spadek_od_szczytu(close: pd.Series, sesje: int = 252) -> float:
    okno = close.tail(sesje)
    return float(okno.iloc[-1] / okno.max() - 1)


def sredni_obrot(df: pd.DataFrame, sesje: int = 20) -> float:
    okno = df.tail(sesje)
    return float((okno["Close"] * okno["Volume"]).mean())


def sesji_zamrozonych(df: pd.DataFrame) -> int:
    """Ile ostatnich sesji z rzędu ma zerowy wolumen i kurs bez zmian.

    Tak wygląda walor, którego Yahoo przestało aktualizować (np. PZU.WA od 13.10.2026): dopisuje
    sesje z ostatnim kursem. To błąd danych, a nie brak płynności.
    """
    n = 0
    close, vol = df["Close"].to_numpy(), df["Volume"].fillna(0).to_numpy()
    for i in range(len(df) - 1, 0, -1):
        if vol[i] != 0 or close[i] != close[i - 1]:
            break
        n += 1
    return n


def podsumuj(df: pd.DataFrame) -> dict:
    """Zestaw liczb do arkusza faktów jednego waloru."""
    df = df.dropna(subset=["Close"])
    close = df["Close"]
    return {
        "data_notowania": str(df.index[-1].date()),
        "kurs": round(float(close.iloc[-1]), 4),
        "zmiana_1s": round(stopa_zwrotu(close, 1), 4),
        "zmiana_5s": round(stopa_zwrotu(close, 5), 4),
        "zmiana_20s": round(stopa_zwrotu(close, 20), 4),
        "od_szczytu_52t": round(spadek_od_szczytu(close), 4),
        "szczyt_52t": round(float(close.tail(252).max()), 4),
        "dolek_20s": round(float(df["Low"].tail(20).min()), 4),
        "minimum_sesji": round(float(df["Low"].iloc[-1]), 4),
        "maksimum_sesji": round(float(df["High"].iloc[-1]), 4),
        "atr14": round(atr(df), 4),
        "atr20": round(atr(df, 20), 4),
        "obrot_20s": round(sredni_obrot(df), 0),
        "sesji_zamrozonych": sesji_zamrozonych(df),
    }


def podsumuj_indeks(df: pd.DataFrame, sesji: int = 3) -> dict:
    """Jak podsumuj, plus zmiany z ostatnich sesji (od najnowszej), do wykrywania tąpnięć sesyjnych."""
    close = df.dropna(subset=["Close"])["Close"]
    zmiany = close.pct_change()
    ostatnie = [{"data": str(close.index[-i].date()),
                 "zmiana": round(float(zmiany.iloc[-i]), 4),
                 "od_tego_czasu": round(float(close.iloc[-1] / close.iloc[-i] - 1), 4)}
                for i in range(1, min(sesji, len(close) - 1) + 1)]
    return {**podsumuj(df), "ostatnie_sesje": ostatnie}
