"""Wezwania na GPW jako parking dla wolnej gotówki (typ A, grilling 17.12.2026).

Listę trwających wezwań prowadzi poranny raport w data/wezwania.csv (nie ma darmowego, czytelnego
maszynowo źródła z cenami), a kod liczy, czy warto: zysk do ceny wezwania po spreadzie i podatku Belki,
w skali roku do dnia rozliczenia. Pokazujemy jako „parking”, tylko gdy:
- wezwanie na wszystkie akcje (częściowe = ryzyko redukcji, przymusowy wykup = tylko informacja),
- kurs jest poniżej ceny wezwania (powyżej = rynek czeka na podwyżkę, to nie parking),
- zysk netto w skali roku ≥ 8%,
- wolnej gotówki PLN starczy na co najmniej 1 akcję (na GPW nie ma ułamków).
"""
from __future__ import annotations

import csv
import math
from datetime import date, timedelta
from pathlib import Path

from .sygnaly import szacowany_spread

PROG_ROCZNY = 0.08
DNI_DO_ROZLICZENIA = 7   # zwykle kilka dni roboczych po końcu zapisów
POLA = ["ticker", "spolka", "rodzaj", "cena_wezwania", "koniec_zapisow", "rozliczenie", "zrodlo"]


def wczytaj(plik: Path) -> list[dict]:
    if not plik.exists():
        return []
    with plik.open(newline="", encoding="utf-8") as f:
        return [w for w in csv.DictReader(f) if (w.get("ticker") or "").strip()]


def aktywne(wezwania: list[dict], dzis: date) -> list[dict]:
    return [w for w in wezwania if (w.get("koniec_zapisow") or "") >= dzis.isoformat()]


def _liczba(x) -> float:
    return float(str(x).strip().replace(",", "."))


def ocen_wezwanie(w: dict, kurs: float, obrot: float, dzis: date, gotowka_pln: float,
                  belka: float = 0.19, prog_roczny: float = PROG_ROCZNY) -> dict:
    cena = _liczba(w["cena_wezwania"])
    rodzaj = (w.get("rodzaj") or "wszystkie").strip().lower()
    rozliczenie = (date.fromisoformat(w["rozliczenie"]) if (w.get("rozliczenie") or "").strip()
                   else date.fromisoformat(w["koniec_zapisow"]) + timedelta(days=DNI_DO_ROZLICZENIA))
    dni = max((rozliczenie - dzis).days, 1)
    spread_brutto = cena / kurs - 1
    koszt = szacowany_spread(obrot, "GPW") / 2  # tylko kupno; sprzedaż w wezwaniu bez spreadu
    przed = spread_brutto - koszt
    netto = przed * (1 - belka) if przed > 0 else przed
    roczny = (1 + netto) ** (365 / dni) - 1 if netto > -1 else -1.0
    sztuk = math.floor(gotowka_pln / kurs) if kurs > 0 else 0
    uwaga = ""
    if rodzaj.startswith("wykup"):
        uwaga = f"przymusowy wykup: trzymaj, nie sprzedawaj poniżej {cena:g} zł"
    elif rodzaj.startswith("czesc"):
        uwaga = "wezwanie częściowe: ryzyko redukcji zapisów, zysk niepewny"
    elif kurs >= cena:
        uwaga = "kurs nad ceną wezwania: rynek czeka na podwyżkę, to nie parking"
    elif roczny < prog_roczny:
        uwaga = f"tylko {roczny * 100:.1f}% rocznie po podatku (próg {prog_roczny * 100:.0f}%)"
    elif sztuk < 1:
        uwaga = f"za mało wolnej gotówki na 1 akcję ({kurs:.2f} zł, masz {gotowka_pln:.2f} zł)"
    return {
        "ticker": w["ticker"], "spolka": w.get("spolka", ""), "rodzaj": rodzaj, "cena_wezwania": cena,
        "kurs": kurs, "koniec_zapisow": w["koniec_zapisow"], "rozliczenie": rozliczenie.isoformat(), "dni": dni,
        "spread_brutto": round(spread_brutto, 6), "zysk_netto": round(netto, 6), "zysk_roczny": round(roczny, 6),
        "sztuk": sztuk, "zysk_netto_pln": round(sztuk * kurs * netto, 2),
        "parking": not uwaga, "uwaga": uwaga, "zrodlo": w.get("zrodlo", ""),
    }
