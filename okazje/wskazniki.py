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
    }
