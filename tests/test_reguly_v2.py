"""Reguły v2 (grilling 16–17.12.2026): spadek ponad rynek, bramka wiadomości, flagi noży,
widełki C ze stopem awaryjnym, B tylko informacyjnie, tąpnięcie rynku, wersja reguł."""
import pandas as pd
import pytest

from okazje import konfig
from okazje.sygnaly import (WERSJA_REGUL, Kandydat, bramka_wiadomosci, flagi_nozy, plynny, policz_widelki,
                            sygnal_insiderzy, sygnal_przecena, tapniecia_sesyjne, tapniecie_rynku, ustal_poziom)
from okazje.wskazniki import podsumuj_indeks

PROGI = {"przecena_1_sesja": -0.10, "przecena_20_sesji": -0.20, "cena_min_usd": 5,
         "dlug_netto_ebitda_max": 4, "insider_min_usd": 100000, "insider_okno_dni": 30,
         "plynnosc_min_usd": 1e6, "plynnosc_min_pln": 1e6, "plynnosc_min_eur": 1e6}


def _k(rynek="USA", **fakty):
    f = {"kurs": 90.0, "zmiana_1s": -0.12, "zmiana_20s": -0.12, "rynek_1s": 0.0, "rynek_20s": 0.0,
         "atr14": 2.0, "atr20": 2.0, "obrot_20s": 5e9, "data_notowania": "2026-12-16"}
    f.update(fakty)
    return Kandydat(ticker="X", rynek=rynek, waluta="USD", fakty=f)


# --- spadek ponad rynek --------------------------------------------------------------------

def test_spadek_razem_z_rynkiem_to_nie_przecena():
    k = _k(zmiana_1s=-0.12, rynek_1s=-0.05)
    sygnal_przecena(k, PROGI)
    assert k.sygnaly == []


def test_spadek_ponad_rynek_w_jednej_sesji():
    k = _k(zmiana_1s=-0.11, rynek_1s=0.005)
    sygnal_przecena(k, PROGI)
    assert k.sygnaly == ["C"] and k.fakty["rodzaj_przeceny"] == "1s"
    assert k.fakty["spadek_ponad_rynek"] == pytest.approx(-0.115)
    assert "ponad rynek" in k.powody[0]


def test_spadek_ponad_rynek_w_20_sesjach():
    k = _k(zmiana_1s=-0.01, zmiana_20s=-0.30, rynek_20s=-0.05)
    sygnal_przecena(k, PROGI)
    assert k.fakty["rodzaj_przeceny"] == "20s"


def test_bez_indeksu_liczy_spadek_surowy_i_mowi_o_tym():
    k = _k(zmiana_1s=-0.11)
    del k.fakty["rynek_1s"], k.fakty["rynek_20s"]
    sygnal_przecena(k, PROGI)
    assert k.sygnaly == ["C"] and "brak danych indeksu" in k.powody[0]


# --- bramka wiadomości ---------------------------------------------------------------------

def test_wyniki_dzien_przed_spadkiem_zdejmuja_c():
    k = _k()
    sygnal_przecena(k, PROGI)
    assert bramka_wiadomosci(k, ["2026-12-15"], []).startswith("wyniki")
    assert "C" not in k.sygnaly and not any(p.startswith("spadek") for p in k.powody)


def test_stare_wyniki_nie_blokuja_spadku_jednosesyjnego():
    k = _k()
    sygnal_przecena(k, PROGI)
    assert bramka_wiadomosci(k, ["2026-11-01"], []) == "" and k.sygnaly == ["C"]


def test_wyniki_w_oknie_20_sesji_blokuja_spadek_20_sesyjny():
    k = _k(zmiana_1s=-0.01, zmiana_20s=-0.25)
    sygnal_przecena(k, PROGI)
    assert bramka_wiadomosci(k, ["2026-11-25"], [])


def test_8k_z_wiadomoscia_blokuje_a_sam_zalacznik_nie():
    k = _k()
    sygnal_przecena(k, PROGI)
    assert bramka_wiadomosci(k, [], [{"data": "2026-12-16", "items": "9.01"}]) == ""
    assert "8-K" in bramka_wiadomosci(k, [], [{"data": "2026-12-16", "items": "8.01,9.01"}])


def test_bramka_nie_rusza_innych_typow():
    k = _k(zmiana_1s=-0.01)
    k.sygnaly = ["B"]
    assert bramka_wiadomosci(k, ["2026-12-16"], []) == "" and k.sygnaly == ["B"]


# --- flagi noży ----------------------------------------------------------------------------

def test_kurs_ponizej_5_usd_odpada():
    k = _k(kurs=4.0)
    sygnal_przecena(k, PROGI)
    assert flagi_nozy(k, {}, PROGI) and k.sygnaly == []


def test_strata_i_wysoki_dlug_to_flaga_i_obserwuj_ryzyko():
    k = _k()
    sygnal_przecena(k, PROGI)
    flagi_nozy(k, {"zysk_netto": -1e6, "ebitda": 1e6, "dlug": 6e6, "gotowka": 1e6}, PROGI)
    ustal_poziom(k, PROGI)
    assert k.flagi and k.poziom == "obserwuj_ryzyko"


def test_strata_i_ujemna_ebitda_to_flaga():
    k = _k()
    sygnal_przecena(k, PROGI)
    flagi_nozy(k, {"zysk_netto": -1e6, "ebitda": -1e5}, PROGI)
    assert k.flagi


def test_zyskowna_spolka_bez_flagi():
    k = _k()
    sygnal_przecena(k, PROGI)
    flagi_nozy(k, {"zysk_netto": 1e6, "ebitda": 1e5, "dlug": 9e9}, PROGI)
    assert not k.flagi


# --- poziomy -------------------------------------------------------------------------------

def test_c_po_bramkach_to_kup():
    k = _k()
    sygnal_przecena(k, PROGI)
    ustal_poziom(k, PROGI)
    assert k.poziom == "kup"


def test_insider_nigdy_nie_daje_kup_sam():
    k = _k(zmiana_1s=0.0, zmiana_20s=0.0, od_szczytu_52t=-0.5)
    sygnal_insiderzy(k, [{"osoba": "A", "ceo_cfo": True, "wartosc_usd": 5e6, "cena": 80.0, "link": "x"}], PROGI)
    ustal_poziom(k, PROGI)
    assert k.poziom == "obserwuj"
    assert k.insider == {"srednia_cena": 80.0, "kurs_vs_insider": 0.125}


def test_srednia_cena_insidera_wazona_kwota():
    k = _k()
    sygnal_insiderzy(k, [{"osoba": "A", "ceo_cfo": True, "wartosc_usd": 3e5, "cena": 100.0, "link": "x"},
                         {"osoba": "B", "ceo_cfo": False, "wartosc_usd": 1e5, "cena": 80.0, "link": "y"}], PROGI)
    assert k.insider["srednia_cena"] == 95.0


# --- widełki C -----------------------------------------------------------------------------

def test_widelki_stop_minus_15_proc_gdy_atr_maly():
    k = _k()
    sygnal_przecena(k, PROGI)
    policz_widelki(k)
    w = k.widelki
    wejscie = 89.5
    assert w["wyjscie_ze_strata"] == round(wejscie * 0.85, 2)
    # 1/3 spadku: 90 + (90/0.88 − 90)/3 = 94,09; ATR: 89,5 + 3 = 92,5 -> niższe
    assert w["cel"] == 92.5
    assert w["wyjscie_czasowe_sesji"] == 20


def test_widelki_stop_3_atr_i_limit_25_proc():
    k = _k(atr20=6.0)
    sygnal_przecena(k, PROGI)
    policz_widelki(k)
    assert k.widelki["wyjscie_ze_strata"] == round(89.5 - 18, 2)
    k = _k(atr20=10.0)
    sygnal_przecena(k, PROGI)
    policz_widelki(k)
    assert k.widelki["wyjscie_ze_strata"] == round(89.5 * 0.75, 2)


def test_widelki_cel_z_tretiny_spadku_gdy_nizszy():
    k = _k(atr20=5.0)
    sygnal_przecena(k, PROGI)
    policz_widelki(k)
    assert k.widelki["cel"] == round(90 + (90 / 0.88 - 90) / 3, 2)


# --- tąpnięcie rynku, wersja, ustawienia ---------------------------------------------------

def test_tapniecie_rynku():
    assert not tapniecie_rynku({"od_szczytu_52t": -0.05}, {"kurs": 18}, PROGI)["aktywne"]
    t = tapniecie_rynku({"od_szczytu_52t": -0.12}, {"kurs": 18}, PROGI)
    assert t["aktywne"] and "pod szczytem" in t["powody"][0]
    assert tapniecie_rynku({"od_szczytu_52t": -0.02}, {"kurs": 31}, PROGI)["aktywne"]
    assert not tapniecie_rynku(None, None, PROGI)["aktywne"]


def _indeks(*zamkniecia, koniec="2026-12-28"):
    kursy = [100.0] * 30 + list(zamkniecia)
    dni = pd.bdate_range(end=koniec, periods=len(kursy))
    return podsumuj_indeks(pd.DataFrame({"High": kursy, "Low": kursy, "Close": kursy, "Volume": 1}, index=dni))


def test_tapniecie_sesyjne_od_progu():
    t = tapniecia_sesyjne({"S&P 500": _indeks(97.0), "WIG20": _indeks(97.1)}, {}, PROGI)
    assert t["lista"] == [{"indeks": "S&P 500", "data": "2026-12-28", "zmiana": -0.03, "od_tego_czasu": 0.0, "sesji_temu": 0}]


def test_tapniecie_sesyjne_widoczne_gdy_dane_przyszly_dzien_pozniej():
    t = tapniecia_sesyjne({"S&P 500": _indeks(95.0, 96.9)}, {"S&P 500": "2026-12-28"}, PROGI)["lista"]
    assert [(x["data"], x["sesji_temu"], x["od_tego_czasu"]) for x in t] == [("2026-12-25", 1, 0.02)]
    assert tapniecia_sesyjne({"S&P 500": _indeks(95.0, 95.0, 95.0, 95.0)}, {}, PROGI)["lista"] == []


def test_powolny_spadek_to_nie_tapniecie_sesyjne():
    assert tapniecia_sesyjne({"S&P 500": _indeks(98.0, 96.0, 94.1)}, {}, PROGI)["lista"] == []


def test_tapniecie_sesyjne_mowi_o_brakujacej_sesji():
    t = tapniecia_sesyjne({"S&P 500": _indeks(100.0, koniec="2026-12-25"), "STOXX 600": None, "WIG20": _indeks(100.0)},
                          {"S&P 500": "2026-12-28", "STOXX 600": "2026-12-28", "WIG20": "2026-12-28"}, PROGI)
    assert t["lista"] == [] and len(t["bez_ostatniej_sesji"]) == 2
    assert "S&P 500" in t["bez_ostatniej_sesji"][0] and "STOXX 600" in t["bez_ostatniej_sesji"][1]


def test_kandydat_ma_wersje_regul():
    assert _k().wersja_regul == WERSJA_REGUL == "v2"


def test_ustawienia_autora_v2():
    cfg = konfig.wczytaj()
    assert cfg["progi"]["plynnosc_min_pln"] == 1_000_000
    assert cfg["progi"]["przecena_1_sesja"] == -0.10 and cfg["progi"]["przecena_20_sesji"] == -0.20
    assert "EUR" in cfg["kapital"]["subkonta_walutowe"]


def test_gpw_ponizej_miliona_obrotu_niepłynna():
    f = {"obrot_20s": 500_000}
    assert not plynny(f, "PLN", PROGI)
