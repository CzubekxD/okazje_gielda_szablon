"""Linijka „inne aktywa”: trend złota i Bitcoina (informacja, nie sygnał)."""
import pandas as pd
import pytest

from okazje import ceny, inne_aktywa
from okazje.inne_aktywa import trend


def _df(kursy: dict[str, float]) -> pd.DataFrame:
    return pd.DataFrame({"Close": list(kursy.values())}, index=pd.to_datetime(list(kursy)))


def _rok(ostatni: float, miesiecy: int = 12) -> pd.DataFrame:
    """Po dwa notowania na miesiąc: w środku 999 (nie liczy się), na końcu 100; ostatni miesiąc = `ostatni`."""
    kursy = {}
    for m in pd.period_range(end="2026-12", periods=miesiecy, freq="M"):
        kursy[f"{m}-10"], kursy[f"{m}-24"] = 999.0, 100.0
    kursy["2026-12-24"] = ostatni
    return _df(kursy)


def test_srednia_z_ostatnich_dziesieciu_zamkniec_miesiaca():
    t = trend(_rok(50))
    # 9 miesięcy po 100 i bieżący 50 -> średnia 95
    assert t["srednia_10m"] == 95 and t["kurs_usd"] == 50
    assert t["wobec_sredniej"] == pytest.approx(50 / 95 - 1, abs=1e-4)
    assert t["trend"] == "pod" and t["data_notowania"] == "2026-12-24"


def test_nad_trendem():
    assert trend(_rok(150))["trend"] == "nad"


def test_za_krotka_historia_to_blad_a_nie_srednia_z_kilku_miesiecy():
    with pytest.raises(ValueError, match="za mało historii"):
        trend(_rok(50, miesiecy=9))


def test_brak_jednego_aktywa_zostawia_drugie(monkeypatch):
    dni = pd.bdate_range(end=ceny.sesje.oczekiwana_sesja("USA"), periods=270)
    pelne = pd.DataFrame({"Close": 100.0}, index=dni)
    monkeypatch.setattr(ceny, "_pobierz_paczki", lambda lista, bledy, **kw: {"BTC-USD": pelne, "GLD": pelne.tail(5)})
    linijki, bledy = inne_aktywa.pobierz()
    assert [x["nazwa"] for x in linijki] == ["Bitcoin"]
    assert len(bledy) == 1 and "GLD" in bledy[0]
