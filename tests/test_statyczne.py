"""Statyczne sprawdzenie kodu: niezdefiniowane nazwy i brakujące importy wywracają dzienny przebieg,
a testy jednostkowe nie dochodzą do każdej ścieżki (18.12.2026: brak importu w okazje/run.py)."""
from pathlib import Path

from pyflakes.api import checkPath
from pyflakes.reporter import Reporter

KATALOG = Path(__file__).resolve().parent.parent


class _Zbierz(Reporter):
    def __init__(self):
        self.bledy = []

    def flake(self, message):
        if type(message).__name__ in ("UndefinedName", "UndefinedLocal", "UndefinedExport"):
            self.bledy.append(str(message))

    def syntaxError(self, filename, msg, lineno, offset, text):
        self.bledy.append(f"{filename}:{lineno}: {msg}")

    def unexpectedError(self, filename, msg):
        self.bledy.append(f"{filename}: {msg}")


def test_brak_niezdefiniowanych_nazw():
    r = _Zbierz()
    for plik in sorted([*KATALOG.glob("okazje/*.py"), *KATALOG.glob("dashboard/*.py")]):
        checkPath(str(plik), r)
    assert r.bledy == []
