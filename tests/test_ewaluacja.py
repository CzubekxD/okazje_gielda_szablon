import math

import pandas as pd
import pytest

from okazje.ewaluacja import (benchmark_w_walucie, decyzje, oce_sygnal, podsumuj, portfel_systemu,
                              sygnaly_z_raportow)


def _ohlc(start, close, low=None, high=None, open_=None):
    idx = pd.bdate_range(start, periods=len(close))
    close = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({
        "Open": close if open_ is None else pd.Series(open_, index=idx, dtype=float),
        "High": close + 1 if high is None else pd.Series(high, index=idx, dtype=float),
        "Low": close - 1 if low is None else pd.Series(low, index=idx, dtype=float),
        "Close": close,
    })


def _raport(data, *kandydaci):
    return {"data": data, "kandydaci": [
        {"ticker": t, "rynek": "USA", "waluta": "USD", "poziom": p, "sygnaly": ["C"],
         "fakty": {"data_notowania": data},
         "widelki": {"strefa_do": 100, "wyjscie_ze_strata": 90, "cel": 120, "waznosc_sesji": 5}}
        for t, p in kandydaci]}


# --- sygnały z raportów -------------------------------------------------------------

def test_kilka_dni_z_rzedu_to_jeden_sygnal():
    raporty = [_raport(d, ("WSM", "obserwuj")) for d in ("2026-12-15", "2026-12-16", "2026-12-17")]
    s = sygnaly_z_raportow(raporty)
    assert [(x["ticker"], x["data"]) for x in s] == [("WSM", "2026-12-15")]


def test_nowy_sygnal_dopiero_po_20_sesjach_nieobecnosci():
    dni = pd.bdate_range("2026-12-15", periods=40).strftime("%Y-%m-%d")
    raporty = [_raport(dni[0], ("WSM", "kup"))]
    raporty += [_raport(d) for d in dni[1:20]]          # 19 raportów bez WSM
    raporty += [_raport(dni[20], ("WSM", "kup"))]        # wraca po 19: ten sam sygnał
    raporty += [_raport(d) for d in dni[21:41]]          # 19 kolejnych bez WSM ... (dni ma 40)
    s = sygnaly_z_raportow(raporty)
    assert len(s) == 1

    raporty = [_raport(dni[0], ("WSM", "kup"))] + [_raport(d) for d in dni[1:21]] + [_raport(dni[21], ("WSM", "kup"))]
    s = sygnaly_z_raportow(raporty)                       # 20 raportów bez WSM: nowy sygnał
    assert [x["data"] for x in s] == [dni[0], dni[21]]


def test_raporty_sprzed_startu_pomijane():
    raporty = [_raport("2026-12-13", ("COIN", "obserwuj")), _raport("2026-12-15", ("COIN", "obserwuj"))]
    s = sygnaly_z_raportow(raporty, od="2026-12-15")
    assert [x["data"] for x in s] == ["2026-12-15"]


# --- ocena jednego sygnału ------------------------------------------------------------

def _sygnal(data_notowania="2026-12-15", **widelki):
    w = {"strefa_do": 100, "wyjscie_ze_strata": 90, "cel": 120, "waznosc_sesji": 5}
    w.update(widelki)
    return {"ticker": "X", "rynek": "USA", "waluta": "USD", "data": data_notowania, "poziom": "kup",
            "typy": ["C"], "data_notowania": data_notowania, "widelki": w}


def test_wejscie_po_otwarciu_nastepnej_sesji_i_przewaga_nad_spy():
    # notowanie 15.12 (wt), wejście 16.12 po otwarciu 100; po 5 sesjach zamknięcie 110 (+10%)
    cena = _ohlc("2026-12-15", [99, 101, 102, 103, 104, 110, 111], open_=[98, 100, 101, 102, 103, 109, 110])
    spy = _ohlc("2026-12-15", [500, 501, 502, 503, 504, 510, 511], open_=[499, 500, 501, 502, 503, 509, 510])
    w = oce_sygnal(_sygnal(), cena, spy)
    assert w["data_wejscia"] == "2026-12-16" and w["cena_wejscia"] == 100
    o5 = w["okna"]["5"]
    assert o5["data"] == "2026-12-22"
    assert math.isclose(o5["zwrot"], 0.10)
    assert math.isclose(o5["zwrot_spy"], 510 / 500 - 1)
    assert math.isclose(o5["przewaga"], 0.10 - 0.02)
    assert w["okna"]["20"] is None and w["okna"]["60"] is None


def test_sygnal_bez_nastepnej_sesji_czeka():
    cena = _ohlc("2026-12-15", [99])
    w = oce_sygnal(_sygnal(), cena, cena)
    assert w["status"] == "czeka" and w["okna"]["5"] is None


def test_widelki_najpierw_wyjscie():
    n = 10
    low = [99] * n
    low[3] = 89  # 4. sesja od wejścia przebija wyjście 90
    cena = _ohlc("2026-12-15", [100] * n, low=low)
    w = oce_sygnal(_sygnal(), cena, cena)
    assert w["widelki"]["wynik"] == "wyjscie"
    assert w["widelki"]["data"] == str(cena.index[3].date())
    assert w["widelki"]["sesji"] == 3


def test_widelki_cel_i_w_toku_i_nic():
    high = [101] * 10
    high[5] = 121
    cena = _ohlc("2026-12-15", [100] * 10, high=high)
    assert oce_sygnal(_sygnal(), cena, cena)["widelki"]["wynik"] == "cel"

    cena = _ohlc("2026-12-15", [100] * 10)
    assert oce_sygnal(_sygnal(), cena, cena)["widelki"]["wynik"] == "w_toku"

    cena = _ohlc("2026-12-15", [100] * 62)
    assert oce_sygnal(_sygnal(), cena, cena)["widelki"]["wynik"] == "nic"


def test_ta_sama_sesja_wyjscie_i_cel_liczymy_wyjscie():
    cena = _ohlc("2026-12-15", [100] * 5, low=[99, 89, 99, 99, 99], high=[101, 121, 101, 101, 101])
    assert oce_sygnal(_sygnal(), cena, cena)["widelki"]["wynik"] == "wyjscie"


def test_strefa_zakupu_trafiona_lub_nie():
    cena = _ohlc("2026-12-15", [105] * 10, low=[104, 104, 104, 99.5, 104, 104, 104, 104, 104, 104])
    assert oce_sygnal(_sygnal(), cena, cena)["strefa_trafiona"] is True
    cena = _ohlc("2026-12-15", [105] * 10, low=[104] * 10)
    assert oce_sygnal(_sygnal(), cena, cena)["strefa_trafiona"] is False
    cena = _ohlc("2026-12-15", [105] * 3, low=[104] * 3)
    assert oce_sygnal(_sygnal(), cena, cena)["strefa_trafiona"] is None  # jeszcze nie wiadomo


# --- benchmark w walucie sygnału -------------------------------------------------------

def test_benchmark_w_walucie_mnozy_przez_kurs_z_dnia():
    spy = _ohlc("2026-12-15", [500, 510], open_=[499, 505])
    kurs = pd.Series([4.0, 4.2], index=spy.index)  # PLN za 1 USD
    b = benchmark_w_walucie(spy, kurs)
    assert b["Close"].tolist() == [2000.0, 2142.0]
    assert b["Open"].tolist() == [1996.0, 2121.0]


def test_benchmark_bierze_ostatni_znany_kurs_gdy_brak_notowania_waluty():
    spy = _ohlc("2026-12-15", [500, 510, 520])
    kurs = pd.Series([4.0], index=spy.index[:1])
    assert benchmark_w_walucie(spy, kurs)["Close"].tolist() == [2000.0, 2040.0, 2080.0]


# --- podsumowanie ----------------------------------------------------------------------

def test_podsumowanie_wg_poziomu_i_prog_wnioskow():
    def w(poziom, przewaga20, widelki):
        return {"poziom": poziom, "status": "ocena",
                "okna": {"5": None, "20": None if przewaga20 is None else {"przewaga": przewaga20}, "60": None},
                "widelki": {"wynik": widelki}}
    wyniki = [w("kup", 0.04, "cel"), w("kup", -0.02, "wyjscie"), w("obserwuj", 0.01, "w_toku"),
              w("obserwuj", None, "w_toku")]
    p = podsumuj(wyniki, min_sygnalow=3)
    assert p["sygnalow"] == 4 and p["ocenionych_20"] == 3 and p["wystarczajaco"] is True
    assert math.isclose(p["wg_poziomu"]["kup"]["20"]["srednia_przewaga"], 0.01)
    assert p["wg_poziomu"]["kup"]["20"]["dodatnich"] == 1
    assert p["wg_poziomu"]["obserwuj_ryzyko"]["20"]["ocenionych"] == 0
    assert p["widelki"] == {"cel": 1, "wyjscie": 1, "nic": 0, "w_toku": 2}
    assert podsumuj(wyniki, min_sygnalow=30)["wystarczajaco"] is False


# --- portfel systemu: 50 zł na sygnał ---------------------------------------------------

def test_portfel_systemu_50_zl_na_sygnal_vs_spy():
    cena = _ohlc("2026-12-15", [100, 100, 110, 110], open_=[100, 100, 110, 110])
    spy = _ohlc("2026-12-15", [500, 500, 505, 505], open_=[500, 500, 505, 505])
    kurs = pd.Series(4.0, index=spy.index)  # PLN za 1 USD
    s = _sygnal("2026-12-15", wyjscie_ze_strata=1, cel=1000)
    w = oce_sygnal(s, cena, spy)
    seria = portfel_systemu([(s, w)], {("X", "USA"): cena}, spy, {"USD": None, "PLN": kurs})
    assert seria[0] == {"data": "2026-12-16", "wplacone": 50.0, "system": 50.0, "spy": 50.0}
    assert seria[-1]["data"] == "2026-12-18"
    assert math.isclose(seria[-1]["system"], 55.0)
    assert math.isclose(seria[-1]["spy"], 50.5)


def test_portfel_systemu_po_wyjsciu_trzyma_gotowke_z_ceny_wyjscia():
    cena = _ohlc("2026-12-15", [100, 100, 95, 80, 70], low=[99, 99, 94, 79, 69])
    s = _sygnal("2026-12-15", wyjscie_ze_strata=90, cel=1000)
    w = oce_sygnal(s, cena, cena)
    assert w["widelki"]["wynik"] == "wyjscie"
    seria = portfel_systemu([(s, w)], {("X", "USA"): cena}, cena, {"USD": None, "PLN": pd.Series(4.0, index=cena.index)})
    # luka w dół: sesja otwarła się po 80, poniżej wyjścia 90, więc sprzedaż po 80; dalszy spadek bez znaczenia
    assert math.isclose(seria[-1]["system"], 40.0)


# --- Twoje decyzje z dziennika ------------------------------------------------------------

def _wiersz(data, ticker, akcja, cena, sztuk=""):
    return {"data": data, "ticker": ticker, "rynek": "USA", "akcja": akcja, "cena": str(cena),
            "sztuk": str(sztuk), "waluta": "USD"}


def test_decyzje_tylko_potwierdzone_kupna_z_liczba_sztuk():
    cena = _ohlc("2026-12-15", [91, 95, 100], open_=[91, 93, 98])
    spy = _ohlc("2026-12-15", [500, 505, 510], open_=[500, 503, 508])
    wiersze = [_wiersz("2026-12-15", "COIN", "zlecenie_kupna", 91),
               _wiersz("2026-12-15", "COIN", "kupno", 91),
               _wiersz("2026-12-15", "COIN", "kupno", 90.96, 0.1318)]
    d = decyzje(wiersze, {("COIN", "USA"): cena}, spy, {"USD": None})
    assert len(d["pozycje"]) == 1
    p = d["pozycje"][0]
    assert p["otwarta"] is True and p["cena"] == 90.96
    assert math.isclose(p["zwrot"], 100 / 90.96 - 1)
    assert math.isclose(p["zwrot_spy"], 510 / 500 - 1)  # SPY kupiony po otwarciu w dniu zakupu
    assert d["seria"][-1]["data"] == "2026-12-17"
    assert math.isclose(d["seria"][-1]["ty"], 0.1318 * 100)
    assert math.isclose(d["seria"][-1]["spy"], 0.1318 * 90.96 * 510 / 500, abs_tol=1e-3)


def test_decyzje_sprzedaz_czesciowa_fifo():
    cena = _ohlc("2026-12-15", [10, 12, 15])
    wiersze = [_wiersz("2026-12-15", "A", "kupno", 10, 2),
               _wiersz("2026-12-16", "A", "kupno", 12, 1),
               _wiersz("2026-12-17", "A", "sprzedaz", 15, 2.5)]
    d = decyzje(wiersze, {("A", "USA"): cena}, cena, {"USD": None})
    zam = [p for p in d["pozycje"] if not p["otwarta"]]
    otw = [p for p in d["pozycje"] if p["otwarta"]]
    assert [(p["cena"], p["sztuk"]) for p in zam] == [(10.0, 2.0), (12.0, 0.5)]
    assert [(p["cena"], p["sztuk"]) for p in otw] == [(12.0, 0.5)]
    assert math.isclose(zam[0]["zwrot"], 0.5)


def test_decyzje_bez_notowan_nie_wywracaja():
    wiersze = [_wiersz("2026-12-15", "ZZZ", "kupno", 10, 1)]
    spy = _ohlc("2026-12-15", [500])
    d = decyzje(wiersze, {}, spy, {"USD": None})
    assert d["pozycje"][0]["zwrot"] is None


@pytest.mark.parametrize("waluta", ["PLN", "EUR"])
def test_decyzje_poza_usa_liczone_w_usd(waluta):
    cena = _ohlc("2026-12-15", [100, 110], open_=[100, 110])
    spy = _ohlc("2026-12-15", [500, 500], open_=[500, 500])
    kurs = pd.Series([4.0, 4.0], index=spy.index)  # jednostek waluty za 1 USD
    w = _wiersz("2026-12-15", "Y", "kupno", 100, 1)
    w["waluta"], w["rynek"] = waluta, ("GPW" if waluta == "PLN" else "EU")
    d = decyzje([w], {("Y", w["rynek"]): cena}, spy, {"USD": None, waluta: kurs})
    assert math.isclose(d["seria"][-1]["ty"], 110 / 4.0)
    assert math.isclose(d["seria"][-1]["spy"], 100 / 4.0)


def test_sygnal_z_gpw_gdy_spy_nie_ma_jeszcze_sesji_po_wejsciu():
    # GPW handluje dzień dłużej niż mamy SPY (np. święto w USA): bierzemy ostatnie zamknięcie SPY
    cena = _ohlc("2026-12-15", [100, 100, 110])
    spy = _ohlc("2026-12-15", [500])
    kurs = pd.Series(4.0, index=cena.index)  # PLN za 1 USD
    s = dict(_sygnal("2026-12-15"), rynek="GPW", waluta="PLN")
    w = oce_sygnal(s, cena, benchmark_w_walucie(spy, kurs))
    seria = portfel_systemu([(s, w)], {("X", "GPW"): cena}, spy, {"USD": None, "PLN": kurs})
    assert math.isclose(seria[-1]["system"], 55.0)
    assert math.isclose(seria[-1]["spy"], 50.0)


def test_proba_plynnosci_rozdziela_grupy():
    from okazje.ewaluacja import proba_plynnosci, sygnaly_cienia
    raporty = [{"data": "2026-12-20", "kandydaci": [], "cien_plynnosci": [{"ticker": "OLD", "rynek": "GPW"}]},
               {"data": "2026-12-22", "kandydaci": [],
                "cien_plynnosci": [{"ticker": "SLV", "rynek": "GPW", "waluta": "PLN", "poziom": "kup",
                                    "sygnaly": ["C"], "fakty": {"data_notowania": "2026-12-21"}}]}]
    cien = sygnaly_cienia(raporty)
    assert [s["ticker"] for s in cien] == ["SLV"]  # przed startem próby się nie liczy

    def w(t, r, data, zwrot, typy=("C",), poziom="kup"):
        return {"ticker": t, "rynek": r, "data": data, "poziom": poziom, "typy": list(typy), "status": "ocena",
                "okna": {"5": {"zwrot": zwrot, "przewaga": zwrot - 0.01}, "20": None, "60": None},
                "widelki": {"wynik": "w_toku"}}
    glowne = [w("KTY", "GPW", "2026-12-22", 0.03), w("ETN", "USA", "2026-12-22", 0.05),
              w("PKO", "GPW", "2026-12-19", 0.10), w("XYZ", "GPW", "2026-12-23", 0.0, typy=("D",))]
    p = proba_plynnosci(glowne, [w("SLV", "GPW", "2026-12-22", -0.01)])
    assert p["A_prog_1mln"]["sygnalow"] == 1 and p["B_300tys_1mln"]["sygnalow"] == 1
    assert abs(p["A_prog_1mln"]["okno_5"]["sredni_zwrot"] - 0.03) < 1e-9
    assert p["B_300tys_1mln"]["okno_20"]["ocenionych"] == 0


def test_zysk_do_ryzyka_od_srodka_strefy():
    from okazje.ewaluacja import zysk_do_ryzyka
    lyb = {"strefa_od": 46.33, "strefa_do": 47.13, "wyjscie_ze_strata": 39.72, "cel": 49.09}
    assert abs(zysk_do_ryzyka(lyb) - 0.3364) < 1e-3
    assert zysk_do_ryzyka({}) is None
    assert zysk_do_ryzyka({**lyb, "wyjscie_ze_strata": 50.0}) is None


def test_proba_zysku_do_ryzyka_dzieli_kup_z_przecen_v2():
    from okazje.ewaluacja import proba_zysku_do_ryzyka

    def w(t, rr, przewaga=None, poziom="kup", wersja="v2", typy=("C",)):
        nowa = {"wyjscie": "w_toku"} if przewaga is None else {"wyjscie": "cel", "zwrot": 0.05, "przewaga": przewaga}
        return {"ticker": t, "poziom": poziom, "typy": list(typy), "wersja_regul": wersja,
                "zysk_do_ryzyka": rr, "warianty": {"nowa": nowa}}
    p = proba_zysku_do_ryzyka([w("A", 0.35, 0.02), w("B", 0.40), w("C", 0.34, -0.03), w("D", None),
                              w("E", 0.5, poziom="obserwuj_ryzyko"), w("F", 0.5, wersja="v1"),
                              w("G", 0.5, typy=("B",))])
    assert p["zostaje"]["tickery"] == ["A", "B"] and p["odpada"]["tickery"] == ["C"]
    assert p["zostaje"]["zamknietych"] == 1 and p["zostaje"]["w_toku"] == 1
    assert abs(p["zostaje"]["srednia_przewaga"] - 0.02) < 1e-9
    assert abs(p["odpada"]["srednia_przewaga"] + 0.03) < 1e-9
