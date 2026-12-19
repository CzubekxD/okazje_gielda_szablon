"""Wezwania na GPW jako parking dla wolnej gotówki (grilling 17.12.2026)."""
from datetime import date

import pytest

from okazje.wezwania import aktywne, ocen_wezwanie, wczytaj

DZIS = date(2026, 12, 18)


def _w(**kw):
    w = {"ticker": "ABC", "spolka": "ABC SA", "rodzaj": "wszystkie", "cena_wezwania": "20",
         "koniec_zapisow": "2027-01-15", "rozliczenie": "", "zrodlo": "x"}
    w.update(kw)
    return w


def test_parking_gdy_zysk_roczny_po_podatku_co_najmniej_8_proc_i_starczy_gotowki():
    o = ocen_wezwanie(_w(), kurs=19.5, obrot=5e6, dzis=DZIS, gotowka_pln=39)
    # rozliczenie domyślnie 7 dni po końcu zapisów -> 22.01.2027, 35 dni
    assert o["dni"] == 35
    assert o["spread_brutto"] == pytest.approx(20 / 19.5 - 1)
    # koszt: połowa szacowanego spreadu GPW przy obrocie 1–10 mln zł (0,8% za pełny cykl) -> 0,4%
    assert o["zysk_netto"] == pytest.approx((20 / 19.5 - 1 - 0.004) * 0.81, abs=1e-6)
    assert o["zysk_roczny"] == pytest.approx((1 + o["zysk_netto"]) ** (365 / 35) - 1, abs=1e-5)
    assert o["parking"] and o["sztuk"] == 2 and o["zysk_netto_pln"] == pytest.approx(2 * 19.5 * o["zysk_netto"], abs=0.01)


def test_za_maly_zysk_roczny_to_tylko_informacja():
    o = ocen_wezwanie(_w(koniec_zapisow="2027-06-30"), kurs=19.8, obrot=5e6, dzis=DZIS, gotowka_pln=39)
    assert not o["parking"] and "rocznie" in o["uwaga"]


def test_za_malo_gotowki_na_jedna_akcje():
    o = ocen_wezwanie(_w(cena_wezwania="120"), kurs=110, obrot=5e6, dzis=DZIS, gotowka_pln=39)
    assert not o["parking"] and o["sztuk"] == 0 and "gotówki" in o["uwaga"]


def test_kurs_nad_cena_wezwania_rynek_czeka_na_podwyzke():
    o = ocen_wezwanie(_w(), kurs=20.4, obrot=5e6, dzis=DZIS, gotowka_pln=39)
    assert not o["parking"] and "podwyżk" in o["uwaga"]


def test_wezwanie_czesciowe_to_ryzyko_redukcji():
    o = ocen_wezwanie(_w(rodzaj="czesciowe"), kurs=18, obrot=5e6, dzis=DZIS, gotowka_pln=39)
    assert not o["parking"] and "redukcji" in o["uwaga"]


def test_przymusowy_wykup_to_informacja_nie_sprzedawaj_ponizej():
    o = ocen_wezwanie(_w(rodzaj="wykup"), kurs=19.9, obrot=5e6, dzis=DZIS, gotowka_pln=39)
    assert not o["parking"] and "nie sprzedawaj poniżej 20" in o["uwaga"]


def test_mala_plynnosc_podnosi_koszt():
    duza = ocen_wezwanie(_w(), kurs=19.5, obrot=50e6, dzis=DZIS, gotowka_pln=39)
    mala = ocen_wezwanie(_w(), kurs=19.5, obrot=200e3, dzis=DZIS, gotowka_pln=39)
    assert mala["zysk_netto"] < duza["zysk_netto"]


def test_aktywne_tylko_do_konca_zapisow(tmp_path):
    p = tmp_path / "wezwania.csv"
    p.write_text("ticker,spolka,rodzaj,cena_wezwania,koniec_zapisow,rozliczenie,zrodlo\n"
                 "ABC,ABC SA,wszystkie,20,2027-01-15,,x\nOLD,Old SA,wszystkie,5,2026-11-30,,y\n", encoding="utf-8")
    assert [w["ticker"] for w in aktywne(wczytaj(p), DZIS)] == ["ABC"]
    assert wczytaj(tmp_path / "brak.csv") == []
