"""Kontekst kandydatów: branża i najbliższa data wyników (yfinance) oraz ostrzeżenia z nich."""
from __future__ import annotations

import csv
import logging
from datetime import date
from pathlib import Path

import yfinance as yf

log = logging.getLogger(__name__)
DNI_PRZED_WYNIKAMI = 7


def dane_spolki(symbol: str, z_historia: bool = False) -> dict:
    """{'branza', 'sektor', 'data_wynikow', 'finanse', 'wyniki_przeszle'}; puste pola, gdy Yahoo nie ma danych.

    z_historia=True dociąga też daty minionych wyników (bramka wiadomości dla przecen).
    """
    wynik = {"sektor": "", "branza": "", "data_wynikow": "", "finanse": {}, "wyniki_przeszle": []}
    t = yf.Ticker(symbol)
    try:
        info = t.info or {}
        wynik["sektor"] = info.get("sector", "") or ""
        wynik["branza"] = info.get("industry", "") or ""
        wynik["finanse"] = {"zysk_netto": info.get("netIncomeToCommon"), "ebitda": info.get("ebitda"),
                            "dlug": info.get("totalDebt"), "gotowka": info.get("totalCash")}
    except Exception as e:  # noqa: BLE001
        log.info("info %s: %s", symbol, e)
    if z_historia:
        try:
            df = t.get_earnings_dates(limit=12)
            dzis = date.today().isoformat()
            wynik["wyniki_przeszle"] = sorted(str(d)[:10] for d in df.index if str(d)[:10] <= dzis)
        except Exception as e:  # noqa: BLE001
            log.info("daty wyników %s: %s", symbol, e)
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


def _liczba(x) -> float | None:
    """'0,0292' / '0.0292' / '' -> float albo None."""
    try:
        return float(str(x).strip().replace(",", ".")) if str(x or "").strip() else None
    except ValueError:
        return None


def _wiersze(dziennik: Path):
    if not dziennik.exists():
        return
    with dziennik.open(newline="", encoding="utf-8") as f:
        for w in csv.DictReader(f):
            yield (w.get("ticker") or "").upper(), (w.get("akcja") or "").lower(), w


def wiersze_dziennika(dziennik: Path):
    """Wszystkie wiersze data/dziennik.csv jako słowniki."""
    for _, _, w in _wiersze(dziennik):
        yield w


def otwarte_pozycje(dziennik: Path) -> dict[str, dict]:
    """Ticker -> otwarta pozycja z data/dziennik.csv, zsumowana ze wszystkich transz.

    Wiersz pozycji to ostatni wiersz 'kupno' z nadpisanymi polami:
    sztuk = suma kupionych minus sprzedanych, cena = średnia ważona kupna,
    transze = liczba kupn, data_pierwszego_kupna.
    'kupno' bez liczby sztuk to wpis wstępny: następne 'kupno' z liczbą sztuk go uzupełnia
    (zastępuje), a nie dokłada drugą transzę.
    'sprzedaz' z liczbą sztuk zmniejsza pozycję (częściowa sprzedaż); bez liczby sztuk,
    albo gdy liczba sztuk pozycji jest nieznana, zamyka całą pozycję.
    """
    transze: dict[str, list[dict]] = {}
    for t, akcja, w in _wiersze(dziennik):
        if akcja.startswith("kup"):
            lista = transze.setdefault(t, [])
            tr = {"sztuk": _liczba(w.get("sztuk")), "cena": _liczba(w.get("cena")), "wiersz": w}
            if lista and lista[-1]["sztuk"] is None:
                lista[-1] = tr  # uzupełnienie wpisu wstępnego
            else:
                lista.append(tr)
        elif akcja.startswith("sprzed") and transze.get(t):
            szt, lista = _liczba(w.get("sztuk")), transze[t]
            razem = None if any(x["sztuk"] is None for x in lista) else sum(x["sztuk"] for x in lista)
            if szt is None or razem is None or szt >= razem - 1e-9:
                transze.pop(t)
            else:  # częściowa sprzedaż: proporcjonalnie, średnia cena się nie zmienia
                for x in lista:
                    x["sztuk"] *= (razem - szt) / razem
    wynik = {}
    for t, lista in transze.items():
        w = dict(lista[-1]["wiersz"])
        if all(x["sztuk"] is not None for x in lista):
            szt = sum(x["sztuk"] for x in lista)
            w["sztuk"] = round(szt, 6)
            if szt > 0 and all(x["cena"] is not None for x in lista):
                w["cena"] = round(sum(x["sztuk"] * x["cena"] for x in lista) / szt, 4)
        w["transze"] = len(lista)
        w["data_pierwszego_kupna"] = lista[0]["wiersz"].get("data", "")
        wynik[t] = w
    return wynik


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
    """Otwarte pozycje (jak otwarte_pozycje) plus oczekujące zlecenia kupna.

    Zlecenie czeka do wiersza 'kupno' albo 'anulowane' dla tego tickera. Gdy jest też otwarta
    pozycja (np. zlecenie dokupienia), zlecenie trafia do pola 'zlecenie' wiersza pozycji.
    """
    zlecenia: dict[str, dict] = {}
    for t, akcja, w in _wiersze(dziennik):
        if akcja.startswith("zlecenie"):
            zlecenia[t] = w
        elif akcja.startswith(("kup", "anul")):
            zlecenia.pop(t, None)
    wynik = otwarte_pozycje(dziennik)
    for t, z in zlecenia.items():
        if t in wynik:
            wynik[t]["zlecenie"] = z
        else:
            wynik[t] = z
    return wynik
