"""Kontekst kandydatów: branża i najbliższa data wyników (yfinance) oraz ostrzeżenia z nich."""
from __future__ import annotations

import csv
import logging
from datetime import date
from pathlib import Path

import yfinance as yf

log = logging.getLogger(__name__)
DNI_PRZED_WYNIKAMI = 7


def dane_spolki(symbol: str) -> dict:
    """{'branza', 'sektor', 'data_wynikow'}; puste pola, gdy Yahoo nie ma danych."""
    wynik = {"sektor": "", "branza": "", "data_wynikow": ""}
    t = yf.Ticker(symbol)
    try:
        info = t.info or {}
        wynik["sektor"] = info.get("sector", "") or ""
        wynik["branza"] = info.get("industry", "") or ""
    except Exception as e:  # noqa: BLE001
        log.info("info %s: %s", symbol, e)
    try:
        kal = t.calendar or {}
        daty = kal.get("Earnings Date") or []
        przyszle = sorted(str(d) for d in daty if str(d) >= date.today().isoformat())
        wynik["data_wynikow"] = przyszle[0] if przyszle else ""
    except Exception as e:  # noqa: BLE001
        log.info("kalendarz %s: %s", symbol, e)
    return wynik


def ostrzezenie_wyniki(data_wynikow: str, dzis: date, horyzont: int = DNI_PRZED_WYNIKAMI) -> str:
    if not data_wynikow:
        return ""
    dni = (date.fromisoformat(data_wynikow[:10]) - dzis).days
    if 0 <= dni <= horyzont:
        return f"wyniki kwartalne za {dni} dni ({data_wynikow[:10]}): zakup przed raportem to duże ryzyko"
    return ""


def otwarte_pozycje(dziennik: Path) -> dict[str, dict]:
    """Ticker -> ostatni wiersz 'kupno' bez późniejszej 'sprzedaży' z data/dziennik.csv."""
    if not dziennik.exists():
        return {}
    otwarte: dict[str, dict] = {}
    with dziennik.open(newline="", encoding="utf-8") as f:
        for w in csv.DictReader(f):
            t = (w.get("ticker") or "").upper()
            akcja = (w.get("akcja") or "").lower()
            if akcja.startswith("kup"):
                otwarte[t] = w
            elif akcja.startswith("sprzed"):
                otwarte.pop(t, None)
    return otwarte


def ostrzezenia_koncentracji(kup: list[tuple[str, str]], pozycje: list[tuple[str, str]]) -> dict[str, str]:
    """kup/pozycje = [(ticker, branża)]. Zwraca {ticker z 'kup': ostrzeżenie}."""
    wynik = {}
    for t, br in kup:
        if not br:
            continue
        inne_kup = [x for x, b in kup if b == br and x != t]
        w_portfelu = [x for x, b in pozycje if b == br and x != t]
        if w_portfelu:
            wynik[t] = f"ta sama branża ({br}) co Twoja pozycja: {', '.join(w_portfelu)}"
        elif inne_kup:
            wynik[t] = f"ta sama branża ({br}) co inny pomysł dziś: {', '.join(inne_kup)}; wybierz jeden"
    return wynik


def sledzone(dziennik: Path) -> dict[str, dict]:
    """Ostatni wpis 'zlecenie' lub 'kupno' na ticker, bez późniejszej sprzedaży/anulowania."""
    if not dziennik.exists():
        return {}
    wynik: dict[str, dict] = {}
    with dziennik.open(newline="", encoding="utf-8") as f:
        for w in csv.DictReader(f):
            t = (w.get("ticker") or "").upper()
            akcja = (w.get("akcja") or "").lower()
            if akcja.startswith(("kup", "zlecenie")):
                wynik[t] = w
            elif akcja.startswith(("sprzed", "anul")):
                wynik.pop(t, None)
    return wynik
