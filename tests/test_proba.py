import pandas as pd
import pytest

from okazje import proba


def _ohlc(rows, start="2025-01-01"):
    idx = pd.bdate_range(start, periods=len(rows))
    return pd.DataFrame(rows, index=idx, columns=["Open", "High", "Low", "Close"]).assign(Volume=1e6)


def test_symuluj_cel_stop_czas():
    p = _ohlc([(100, 101, 99, 100), (100, 106, 99, 105)])
    assert proba.symuluj(p, 100, 110, 90, 20)["wyjscie"] == "brak_danych"
    assert proba.symuluj(p, 100, 105, 90, 2) == {"wyjscie": "cel", "sesji": 2, "cena": 105}
    p2 = _ohlc([(100, 101, 99, 100), (95, 96, 80, 85)])
    r = proba.symuluj(p2, 100, 120, 90, 2)
    assert r["wyjscie"] == "stop" and r["cena"] == 90  # otwarcie 95 nad stopem -> wyjście po stopie
    p3 = _ohlc([(100, 101, 99, 100), (85, 86, 80, 85)])
    assert proba.symuluj(p3, 100, 120, 90, 2)["cena"] == 85  # luka pod stop -> po otwarciu
    p4 = _ohlc([(100, 101, 99, 100), (100, 102, 98, 101)])
    assert proba.symuluj(p4, 100, 120, 90, 2) == {"wyjscie": "czas", "sesji": 2, "cena": 101.0}


def test_stop_i_cel_w_tej_samej_sesji_to_stop():
    p = _ohlc([(100, 130, 80, 100)])
    assert proba.symuluj(p, 100, 120, 90, 5)["wyjscie"] == "stop"


def test_wyzwalacz_v2_liczy_spadek_ponad_rynek():
    w = pd.Series({"z1": -0.12, "i1": -0.05, "z20": -0.10, "i20": 0.0})
    assert proba.wyzwalacz_v2(w) is None          # −12% przy rynku −5% to tylko −7% ponad rynek
    w = pd.Series({"z1": -0.11, "i1": 0.0, "z20": -0.10, "i20": 0.0})
    assert proba.wyzwalacz_v2(w) == "1s"
    w = pd.Series({"z1": -0.01, "i1": 0.0, "z20": -0.30, "i20": -0.05})
    assert proba.wyzwalacz_v2(w) == "20s"


def test_widelki_v2_stop_awaryjny_i_cel():
    w = pd.Series({"Close": 90.0, "atr20": 2.0, "z1": -0.10, "z20": -0.10})
    cel, stop = proba.widelki_v2(w, "1s", 90.0)
    assert stop == pytest.approx(90 * 0.85)        # 3×ATR = 6 zł < 15%, więc −15%
    assert cel == pytest.approx(93.0)              # 1/3 spadku = +3,33, ATR: +3 -> niższe
    w = pd.Series({"Close": 90.0, "atr20": 6.0, "z1": -0.10, "z20": -0.10})
    _, stop = proba.widelki_v2(w, "1s", 90.0)
    assert stop == pytest.approx(90 * 0.80)        # 3×ATR = 18 zł (20%) dalej niż −15%
    w = pd.Series({"Close": 90.0, "atr20": 10.0, "z1": -0.10, "z20": -0.10})
    _, stop = proba.widelki_v2(w, "1s", 90.0)
    assert stop == pytest.approx(90 * 0.75)        # nie dalej niż −25%
    w = pd.Series({"Close": 90.0, "atr20": 2.0, "z1": -0.10, "z20": -0.10})
    cel, _ = proba.widelki_v2(w, "1s", 94.0)       # wejście po potwierdzeniu nad 1/3 spadku
    assert cel == pytest.approx(97.0)


def test_potwierdzenie():
    d = _ohlc([(100, 100, 85, 86), (86, 92, 85, 88), (88, 90, 87, 89), (89, 91, 88, 90), (90, 94, 90, 93)])
    assert proba.potwierdzenie(d, 1) == 4        # 93 > max(92, 90, 91); wcześniej 92 z sesji 1 blokuje
    assert proba.potwierdzenie(d.iloc[:4], 1) is None


def test_bramka_wynikow():
    sesje = pd.bdate_range("2025-01-01", periods=30)
    dzien = sesje[25]
    assert proba.w_oknie_wynikow(dzien, "1s", [sesje[24]], sesje)
    assert not proba.w_oknie_wynikow(dzien, "1s", [sesje[20]], sesje)
    assert proba.w_oknie_wynikow(dzien, "20s", [sesje[10]], sesje)


def test_przebieg_na_sztucznych_danych():
    n = 140
    ceny = [100.0] * 60 + [85.0] + [86.0 + 0.1 * i for i in range(n - 61)]
    df = _ohlc([(c, c + 1, c - 1, c) for c in ceny])
    df["Volume"] = 1e7
    spy = _ohlc([(100.0, 101, 99, 100.0)] * n)
    progi = {"przecena_1_sesja": -0.12, "przecena_20_sesji": -0.25}
    plyn = {"v1": {"USA": 1e6}, "v2": {"USA": 1e6}}
    s = proba.przebieg({("X", "USA"): df}, {"USA": spy["Close"]}, spy, progi, plyn, {},
                       df.index[0], df.index[-1])
    wersje = {x["wersja"]: x for x in s}
    assert wersje["v1"]["rodzaj"] == "1s" and wersje["v2"]["rodzaj"] == "1s"
    assert len(s) == 2                               # jeden sygnał na wersję, potem trwa ten sam
    nowa = wersje["v2"]["warianty"][0]
    assert nowa["wariant"] == "nowa" and nowa["wyjscie"] in ("cel", "czas")
    pod = proba.podsumuj(s, 10)
    assert pod["wersje"]["v2"]["sygnalow"] == 1
