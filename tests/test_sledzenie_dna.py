import pandas as pd
import pytest

from okazje.sledzenie_dna import do_sledzenia, stan_dna

S = {"ticker": "X", "rynek": "USA", "waluta": "USD", "data": "2027-01-01"}


def _stan(close, start="2026-12-30"):
    idx = pd.bdate_range(start, periods=len(close))
    return stan_dna(S, pd.DataFrame({"Close": [float(x) for x in close]}, index=idx))


def test_tylko_wiersze_sledz_dno():
    wiersze = [{"data": "2027-01-01", "ticker": t, "rynek": "", "waluta": "EUR", "akcja": a}
               for t, a in (("BC.MI", "sledz_dno"), ("BC.MI", "werdykt"))]
    assert [(x["ticker"], x["rynek"]) for x in do_sledzenia(wiersze)] == [("BC.MI", "EU")]


def test_spadek_i_sesje_bez_dolka():
    w = _stan([120, 110, 100, 90, 95, 99])  # start od zamknięcia z 1.01, wcześniejsze kursy się nie liczą
    assert (w["kurs_startu"], w["dolek"], w["sesji"], w["sesji_bez_dolka"], w["status"]) == (100, 90, 3, 2, "sledzimy")
    assert w["zmiana"] == pytest.approx(-0.01) and w["najnizej"] == pytest.approx(-0.1)


def test_statusy():
    assert _stan([1, 1, 100, 90] + [95] * 9)["status"] == "sledzimy"
    assert _stan([1, 1, 100, 90] + [95] * 10)["status"] == "uspokoil_sie"
    assert _stan([1, 1] + [100] * 70)["status"] == "koniec"
    assert _stan([1, 1, 100])["sesji"] == 0
    assert stan_dna(S, None)["status"] == "brak_notowan"
