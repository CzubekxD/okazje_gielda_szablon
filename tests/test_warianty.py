"""Warianty (test A/B na wirtualnych 50 zł) i tąpnięcia rynku w ewaluacji (PR 2, grilling 17.12.2026)."""
import pandas as pd
import pytest

from okazje.ewaluacja import sygnaly_z_raportow
from okazje.warianty import (WARIANTY, ocen_warianty, podsumuj_warianty, sciezka, tapniecia_z_raportow,
                             ocen_tapniecia)


def _ohlc(start, close, open_=None, high=None, low=None):
    idx = pd.bdate_range(start, periods=len(close))
    c = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({"Open": c if open_ is None else pd.Series(open_, index=idx, dtype=float),
                         "High": c + 1 if high is None else pd.Series(high, index=idx, dtype=float),
                         "Low": c - 1 if low is None else pd.Series(low, index=idx, dtype=float),
                         "Close": c})


def _sygnal(**fakty):
    f = {"kurs": 90.0, "zmiana_1s": -0.12, "zmiana_20s": -0.12, "atr14": 2.0, "atr20": 2.0,
         "dolek_20s": 89.0, "rodzaj_przeceny": "1s"}
    f.update(fakty)
    return {"ticker": "X", "rynek": "USA", "waluta": "USD", "data": "2026-01-23", "typy": ["C"],
            "data_notowania": "2026-01-23", "fakty": f, "wersja_regul": "v2"}


def _historia(po_sygnale, przed=None):
    """20 sesji przed sygnałem (od 2025-12-26) + sesja sygnału 23.01 + kolejne."""
    przed = przed or [100.0] * 20
    ceny = przed + [90.0] + po_sygnale
    return _ohlc("2025-12-26", ceny)


SPY = _ohlc("2025-12-01", [500.0] * 150)


def test_sygnaly_niosa_fakty_i_wersje():
    r = {"data": "2026-12-16", "wersja_regul": "v2", "kandydaci": [
        {"ticker": "X", "rynek": "USA", "poziom": "kup", "sygnaly": ["C"], "fakty": {"kurs": 1, "data_notowania": "2026-12-15"}}]}
    s = sygnaly_z_raportow([r])[0]
    assert s["fakty"]["kurs"] == 1 and s["wersja_regul"] == "v2"
    stary = {"data": "2026-12-15", "kandydaci": [{"ticker": "Y", "rynek": "USA", "poziom": "kup", "sygnaly": ["C"]}]}
    assert sygnaly_z_raportow([stary])[0]["wersja_regul"] == "v1"


def test_trzy_warianty_na_widoku():
    assert [w for w, _ in WARIANTY] == ["nowa", "stara", "potwierdzenie"]


def test_nowa_regula_cel_po_kilku_sesjach():
    cena = _historia([90.0, 91.0, 94.0] + [94.0] * 30)
    w = ocen_warianty(_sygnal(), cena, SPY, [])
    n = w["nowa"]
    # wejście 90 (otwarcie 1. sesji), cel = min(90 + 1/3 spadku = 94,09; 90 + 3 = 93) = 93 -> 3. sesja;
    # otwarcie 94 jest już nad celem, więc sprzedaż po otwarciu
    assert n["cel"] == 93 and n["wyjscie"] == "cel" and n["sesji"] == 3
    assert n["zwrot"] == pytest.approx(94 / 90 - 1) and n["przewaga"] == pytest.approx(94 / 90 - 1)  # SPY płaski


def test_stara_regula_ciasny_stop():
    # dołek 20 sesji 89 -> stop v1 = min(89 − 1, 90 − 3) = 87; spadek do 86 wybija
    cena = _historia([90.0, 86.5, 95.0] + [95.0] * 70)
    w = ocen_warianty(_sygnal(), cena, SPY, [])
    assert w["stara"]["wyjscie"] == "stop" and w["stara"]["sesji"] == 2
    assert w["nowa"]["wyjscie"] == "cel"                         # stop awaryjny −15% przetrwał


def test_wyjscie_czasowe_po_20_sesjach():
    cena = _historia([90.0] * 25)
    n = ocen_warianty(_sygnal(atr20=5.0), cena, SPY, [])["nowa"]
    assert n["wyjscie"] == "czas" and n["sesji"] == 20 and n["zwrot"] == pytest.approx(0)


def test_wariant_w_toku_gdy_za_malo_sesji():
    cena = _historia([90.0] * 5)
    assert ocen_warianty(_sygnal(atr20=5.0), cena, SPY, [])["nowa"]["wyjscie"] == "w_toku"


def test_potwierdzenie_brak_w_10_sesjach_to_brak_zakupu():
    cena = _historia([89.0, 88.0, 87.0, 86.0, 85.0, 84.0, 83.0, 82.0, 81.0, 80.0, 79.0] + [79.0] * 30)
    assert ocen_warianty(_sygnal(), cena, SPY, [])["potwierdzenie"]["wyjscie"] == "brak_wejscia"


def test_potwierdzenie_wejscie_po_zamknieciu_nad_maksimum_3_sesji():
    # sesje po sygnale: 89, 88, 92 (zamknięcie 92 > max High 3 poprzednich = 91) -> wejście na otwarciu 4. sesji
    cena = _historia([89.0, 88.0, 92.0, 93.0] + [93.0] * 30)
    p = ocen_warianty(_sygnal(), cena, SPY, [])["potwierdzenie"]
    assert p["data_wejscia"] == str(cena.index[24].date()) and p["cena_wejscia"] == 93.0


def test_zla_wiadomosc_w_trakcie_zamyka_nowa_regule():
    cena = _historia([90.0, 90.5, 91.0, 90.0, 89.5] + [89.5] * 30)
    wyniki = str(cena.index[22].date())                           # wyniki w 2. sesji po sygnale
    n = ocen_warianty(_sygnal(atr20=5.0), cena, SPY, [wyniki])["nowa"]
    assert n["wyjscie"] == "wiadomosc" and n["sesji"] == 3 and n["zwrot"] == pytest.approx(91.0 / 90 - 1)


def test_wariant_tylko_dla_przecen():
    s = _sygnal()
    s["typy"] = ["B"]
    assert ocen_warianty(s, _historia([90.0] * 30), SPY, []) == {}


def test_sciezka_60_sesji():
    cena = _historia([90.0 + i for i in range(70)])
    p = sciezka(cena, "2026-01-23")
    assert len(p) == 60 and p[0] == {"d": str(cena.index[21].date()), "o": 90.0, "h": 91.0, "l": 89.0, "c": 90.0}


def test_podsumowanie_wariantow():
    wyniki = [{"wersja_regul": "v2", "warianty": {"nowa": {"wyjscie": "cel", "zwrot": 0.05, "przewaga": 0.04},
                                                   "stara": {"wyjscie": "stop", "zwrot": -0.1, "przewaga": -0.11},
                                                   "potwierdzenie": {"wyjscie": "brak_wejscia"}}},
              {"wersja_regul": "v2", "warianty": {"nowa": {"wyjscie": "w_toku"}}}]
    p = podsumuj_warianty(wyniki)
    assert p["nowa"]["zamknietych"] == 1 and p["nowa"]["w_toku"] == 1
    assert p["nowa"]["srednia_przewaga"] == pytest.approx(0.04) and p["nowa"]["lepszych_od_spy"] == 1
    assert p["stara"]["wyjscia"]["stop"] == 1
    assert p["potwierdzenie"]["bez_wejscia"] == 1


# --- tąpnięcia rynku -----------------------------------------------------------------------

def _rap(data, aktywne):
    return {"data": data, "tapniecie_rynku": {"aktywne": aktywne, "powody": ["x"] if aktywne else []}}


def test_tapniecie_to_pierwszy_dzien_serii():
    r = [_rap("2026-03-02", False), _rap("2026-03-03", True), _rap("2026-03-04", True),
         _rap("2026-03-05", False), _rap("2026-03-06", True)]
    assert [t["data"] for t in tapniecia_z_raportow(r)] == ["2026-03-03", "2026-03-06"]


def test_tapniecie_vs_zakup_w_dniu_nastepnej_wplaty():
    spy = _ohlc("2026-03-02", [500, 450, 455, 460, 470, 480, 490], open_=[500, 450, 452, 458, 468, 478, 488])
    t = ocen_tapniecia([{"data": "2026-03-02", "powody": []}], spy, ["2026-02-10", "2026-03-06"])
    w = t[0]
    # kupno po otwarciu 3.03 (450), wpłata 6.03 -> SPY po otwarciu 6.03 (468)
    assert w["cena_tapniecie"] == 450 and w["data_wplaty"] == "2026-03-06" and w["cena_wplata"] == 468
    assert w["przewaga"] == pytest.approx(468 / 450 - 1) and w["status"] == "ocena"


def test_tapniecie_bez_kolejnej_wplaty_w_toku():
    spy = _ohlc("2026-03-02", [500, 450, 455])
    w = ocen_tapniecia([{"data": "2026-03-02", "powody": []}], spy, [])[0]
    assert w["status"] == "w_toku" and w["przewaga"] == pytest.approx(455 / 450 - 1)


def test_zakladka_pokazuje_warianty_i_tapniecia():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dashboard"))
    import zakladka_ewaluacji as z
    ew = {"od": "2026-12-15", "okna": [5, 20, 60], "okno_glowne": 20, "sygnaly": [],
          "podsumowanie": {"ocenionych_20": 0, "min_sygnalow": 30, "wg_poziomu": {}, "widelki": {},
                           "wg_wersji": {"v2": {"sygnalow": 4, "srednia_przewaga": 0.01}},
                           "warianty": podsumuj_warianty([{"warianty": {"nowa": {"wyjscie": "cel", "zwrot": 0.05, "przewaga": 0.04}}}])},
          "tapniecia": [{"data": "2026-03-02", "powody": ["VIX 31"], "status": "w_toku", "przewaga": 0.03}]}
    h = z.zakladka(ew)
    assert "Test A/B" in h and "Nowa reguła" in h and "Tąpnięcia rynku" in h and "VIX 31" in h


def test_wynik_ewaluacji_z_liczbami_numpy_da_sie_zapisac():
    import json

    import numpy as np

    from okazje.ewaluacja import _zaokraglij
    assert json.dumps(_zaokraglij({"a": np.int64(3), "b": [np.float64(0.5), np.bool_(True)]})) == '{"a": 3, "b": [0.5, true]}'


def test_luka_nad_celem_w_pierwszej_sesji_nie_daje_straty():
    # stara reguła: cel 96,1; następnego dnia kurs otwiera się na 100 (luka nad celem) -> sprzedaż po 100, zwrot 0
    cena = _historia([100.0] * 70)
    st = ocen_warianty(_sygnal(), cena, SPY, [])["stara"]
    assert st["wyjscie"] == "cel" and st["sesji"] == 1 and st["zwrot"] == pytest.approx(0)
