"""Wczytanie konfiguracji: config.yaml (autor) + opcjonalny config.user.yaml (Twoje ustawienia).

config.user.yaml nadpisuje tylko to, co w nim wpiszesz: słowniki łączą się klucz po kluczu,
a listy (np. lista_obserwacyjna, usa_dodatkowe) są zastępowane w całości.
Szablon nigdy nie ma tego pliku, więc aktualizacje od autora nie wywołują w nim konfliktów.
"""
from __future__ import annotations

from pathlib import Path

import yaml

KATALOG = Path(__file__).resolve().parent.parent
PLIK_UZYTKOWNIKA = "config.user.yaml"


def _scal(baza: dict, nakladka: dict) -> dict:
    wynik = dict(baza)
    for k, v in nakladka.items():
        wynik[k] = _scal(wynik[k], v) if isinstance(v, dict) and isinstance(wynik.get(k), dict) else v
    return wynik


def wczytaj(katalog: Path = KATALOG) -> dict:
    cfg = yaml.safe_load((katalog / "config.yaml").read_text(encoding="utf-8"))
    uzytkownika = katalog / PLIK_UZYTKOWNIKA
    if uzytkownika.exists():
        cfg = _scal(cfg, yaml.safe_load(uzytkownika.read_text(encoding="utf-8")) or {})
    return cfg
