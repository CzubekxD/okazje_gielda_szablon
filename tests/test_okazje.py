import math
from pathlib import Path

import numpy as np
import pandas as pd

from okazje.edgar import parsuj_form4
from okazje.sygnaly import (Kandydat, policz_widelki, sygnal_insiderzy, sygnal_przecena,
                            ustal_poziom, wielkosc_pozycji)
from okazje.wskazniki import atr, podsumuj, stopa_zwrotu

PROGI = {"przecena_1_sesja": -0.10, "przecena_20_sesji": -0.20, "insider_spadek_od_szczytu": -0.20,
         "insider_okno_dni": 30, "plynnosc_min_usd": 1e6, "plynnosc_min_pln": 1e6, "insider_min_usd": 100000,
         "cena_min_usd": 5, "dlug_netto_ebitda_max": 4}
KAPITAL = {"waluta": "PLN", "kwota": 100, "kwota_na_pomysl": 50, "ulamkowe_poza_gpw": True,
           "koszt_przewalutowania": 0.005, "podatek_belki": 0.19, "min_zysk_netto": 0.05}


def _df(close):
    close = pd.Series(close, index=pd.bdate_range("2026-01-01", periods=len(close)), dtype=float)
    return pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close, "Volume": 1e6})


def test_atr_stalego_zakresu():
    assert atr(_df([100] * 30)) == 2.0


def test_stopa_zwrotu():
    s = pd.Series([100, 110, 88.0])
    assert math.isclose(stopa_zwrotu(s, 1), -0.2)
    assert math.isnan(stopa_zwrotu(s, 5))


def test_podsumuj_spadek_od_szczytu():
    f = podsumuj(_df(list(np.linspace(100, 200, 50)) + [100.0]))
    assert f["od_szczytu_52t"] == -0.5 and f["zmiana_1s"] == -0.5


def test_parsuj_form4():
    t = parsuj_form4(Path(__file__).with_name("fixtures").joinpath("form4.xml").read_text())
    assert len(t) == 2
    kup = t[0]
    assert kup["kod"] == "P" and kup["ceo_cfo"] and kup["wartosc_usd"] == 9_675_000
    assert not kup["plan_10b5_1"]


def _kandydat(**fakty):
    f = {"kurs": 64.0, "zmiana_1s": -0.28, "zmiana_20s": -0.30, "od_szczytu_52t": -0.46,
         "atr14": 4.0, "dolek_20s": 62.0, "obrot_20s": 5e9}
    f.update(fakty)
    return Kandydat(ticker="INTC", rynek="USA", waluta="USD", fakty=f)


def test_insider_z_przecena_kup_z_widelkami_c_i_cena_insidera():
    k = _kandydat(atr20=4.0)
    sygnal_przecena(k, PROGI)
    zakup = {"osoba": "Doe", "ceo_cfo": True, "wartosc_usd": 9.7e6, "cena": 64.5, "link": "x"}
    sygnal_insiderzy(k, [zakup], PROGI)
    ustal_poziom(k, PROGI)
    policz_widelki(k)
    wielkosc_pozycji(k, KAPITAL, 4.0)
    assert set(k.sygnaly) == {"B", "C"} and k.poziom == "kup"
    assert k.insider == {"srednia_cena": 64.5, "kurs_vs_insider": round(64 / 64.5 - 1, 4)}
    w = k.widelki
    assert w["strefa_od"] == 62.0 and w["strefa_do"] == 64.0
    # wejście 63; stop: dalsze z −15% (53,55) i −3×ATR20 (51) -> 51; cel: niższe z 1/3 spadku i 63 + 6 = 69
    assert w["wyjscie_ze_strata"] == 51.0
    assert w["cel"] == 69.0
    assert w["wyjscie_czasowe_sesji"] == 20
    assert k.pozycja["sztuk"] == round(int(50 / (63 * 4 * 1.005) * 10000) / 10000, 4)


def test_gpw_tylko_cale_akcje():
    k = Kandydat(ticker="LPP", rynek="GPW", waluta="PLN", fakty={})
    k.widelki = {"strefa_od": 15000, "strefa_do": 15200, "wyjscie_ze_strata": 14000, "cel": 17000}
    wielkosc_pozycji(k, KAPITAL, 4.0)
    assert k.pozycja["sztuk"] == 0 and k.pozycja["uwaga"]


def test_czerwona_flaga_obniza_poziom():
    k = _kandydat()
    sygnal_insiderzy(k, [{"osoba": "Doe", "ceo_cfo": True, "wartosc_usd": 1e6, "cena": 64, "link": "x"}], PROGI)
    k.flagi.append("opóźniony raport (NT 10-Q), 2026-12-01")
    ustal_poziom(k, PROGI)
    assert k.poziom == "obserwuj_ryzyko"


def test_maly_zakup_insidera_ignorowany():
    k = _kandydat()
    sygnal_insiderzy(k, [{"osoba": "Doe", "ceo_cfo": True, "wartosc_usd": 5000, "cena": 64, "link": "x"}], PROGI)
    assert k.sygnaly == []


def test_sam_insider_to_obserwacja_bez_widelek():
    k = _kandydat(zmiana_1s=-0.01, zmiana_20s=-0.01)
    sygnal_przecena(k, PROGI)
    sygnal_insiderzy(k, [{"osoba": "Doe", "ceo_cfo": True, "wartosc_usd": 1e6, "cena": 70, "link": "x"}], PROGI)
    ustal_poziom(k, PROGI)
    policz_widelki(k)
    assert k.sygnaly == ["B"] and k.poziom == "obserwuj" and k.widelki == {}
    assert k.insider["kurs_vs_insider"] == round(64 / 70 - 1, 4)


def test_subkonto_usd_bez_kosztu_przewalutowania():
    k = _kandydat()
    k.widelki = {"strefa_od": 62.0, "strefa_do": 66.0, "wyjscie_ze_strata": 60.0, "cel": 72.0}
    wielkosc_pozycji(k, {**KAPITAL, "subkonta_walutowe": ["USD"]}, 4.0)
    assert k.pozycja["sztuk"] == 0.1953  # 50 / (64 * 4)
    assert k.pozycja["strata_przy_wyjsciu_pln"] == round(0.1953 * (4 + 2) * 4, 2)


def test_maly_zysk_po_kosztach_nieoplacalny():
    k = Kandydat(ticker="ZEP", rynek="GPW", waluta="PLN", fakty={"obrot_20s": 500_000})
    k.widelki = {"strefa_od": 23.9, "strefa_do": 24.1, "wyjscie_ze_strata": 22.0, "cel": 24.5}
    wielkosc_pozycji(k, KAPITAL, 4.0)
    p = k.pozycja
    # brutto ~2,1%, spread 2% (mało płynna) -> ok. 0,1% przed podatkiem
    assert not p["oplacalny"] and p["zysk_netto_proc"] < 0.01


def test_duzy_zysk_po_kosztach_oplacalny():
    k = Kandydat(ticker="INTC", rynek="USA", waluta="USD", fakty={"obrot_20s": 5e9})
    k.widelki = {"strefa_od": 62.0, "strefa_do": 66.0, "wyjscie_ze_strata": 58.0, "cel": 76.0}
    wielkosc_pozycji(k, {**KAPITAL, "subkonta_walutowe": ["USD"]}, 4.0)
    assert k.pozycja["oplacalny"]
    assert k.pozycja["zysk_netto_proc"] == round((76 / 64 - 1 - 0.001) * 0.81, 4)


def test_ostrzezenie_o_wynikach():
    from datetime import date
    from okazje.kontekst import ostrzezenie_wyniki
    assert "3 dni" in ostrzezenie_wyniki("2026-12-17", date(2026, 12, 14))
    assert ostrzezenie_wyniki("2027-01-30", date(2026, 12, 14)) == ""
    assert ostrzezenie_wyniki("", date(2026, 12, 14)) == ""


def test_koncentracja_branzy():
    from okazje.kontekst import ostrzezenia_koncentracji
    o = ostrzezenia_koncentracji([("AMD", "Semiconductors"), ("COIN", "Financial Data")],
                                 [("NVDA", "Semiconductors")])
    assert "NVDA" in o["AMD"] and "COIN" not in o
    o2 = ostrzezenia_koncentracji([("AMD", "Semiconductors"), ("INTC", "Semiconductors")], [])
    assert "INTC" in o2["AMD"] and "AMD" in o2["INTC"]


def test_otwarte_pozycje(tmp_path):
    from okazje.kontekst import otwarte_pozycje
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena\n2026-12-14,INTC,USA,kupno,64\n"
                 "2026-12-15,AMD,USA,kupno,400\n2026-12-20,AMD,USA,sprzedaż,450\n")
    assert list(otwarte_pozycje(p)) == ["INTC"]


def test_sledzone_zlecenia_i_pozycje(tmp_path):
    from okazje.kontekst import sledzone
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena\n2026-12-15,AMD,USA,zlecenie_kupna,410\n"
                 "2026-12-15,COIN,USA,zlecenie_kupna,92\n2026-12-16,COIN,USA,anulowane,92\n")
    assert list(sledzone(p)) == ["AMD"]



def test_dokupienie_sumuje_sztuki_i_usrednia_cene(tmp_path):
    from okazje.kontekst import otwarte_pozycje
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena,sztuk\n2026-12-15,AMD,USA,kupno,400,0.1\n"
                 "2026-12-20,AMD,USA,kupno,300,\"0,1\"\n")
    amd = otwarte_pozycje(p)["AMD"]
    assert amd["sztuk"] == 0.2 and amd["cena"] == 350
    assert amd["transze"] == 2 and amd["data_pierwszego_kupna"] == "2026-12-15"


def test_czesciowa_sprzedaz_zmniejsza_pozycje(tmp_path):
    from okazje.kontekst import otwarte_pozycje
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena,sztuk\n2026-12-15,AMD,USA,kupno,400,0.1\n"
                 "2026-12-16,AMD,USA,kupno,300,0.1\n2026-12-20,AMD,USA,sprzedaz,450,0.05\n")
    amd = otwarte_pozycje(p)["AMD"]
    assert amd["sztuk"] == 0.15 and amd["cena"] == 350
    p.write_text(p.read_text() + "2026-12-21,AMD,USA,sprzedaz,460,0.15\n")
    assert otwarte_pozycje(p) == {}


def test_kupno_bez_sztuk_uzupelnione_to_jedna_transza(tmp_path):
    from okazje.kontekst import otwarte_pozycje
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena,sztuk\n2026-12-15,COIN,USA,kupno,91,\n"
                 "2026-12-15,COIN,USA,kupno,90.96,0.1318\n")
    coin = otwarte_pozycje(p)["COIN"]
    assert coin["sztuk"] == 0.1318 and coin["cena"] == 90.96 and coin["transze"] == 1


def test_sprzedaz_bez_sztuk_zamyka_cala_pozycje(tmp_path):
    from okazje.kontekst import otwarte_pozycje
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena,sztuk\n2026-12-15,AMD,USA,kupno,400,0.1\n"
                 "2026-12-16,AMD,USA,kupno,300,0.1\n2026-12-20,AMD,USA,sprzedaz,450,\n")
    assert otwarte_pozycje(p) == {}


def test_zlecenie_dokupienia_nie_gubi_pozycji(tmp_path):
    from okazje.kontekst import sledzone
    p = tmp_path / "d.csv"
    p.write_text("data,ticker,rynek,akcja,cena,sztuk\n2026-12-15,AMD,USA,kupno,400,0.1\n"
                 "2026-12-16,AMD,USA,zlecenie_kupna,350,\n")
    amd = sledzone(p)["AMD"]
    assert amd["sztuk"] == 0.1 and amd["zlecenie"]["cena"] == "350"
    p.write_text(p.read_text() + "2026-12-17,AMD,USA,anulowane,350,\n")
    amd = sledzone(p)["AMD"]
    assert amd["sztuk"] == 0.1 and "zlecenie" not in amd


def test_config_user_nadpisuje_ustawienia(tmp_path):
    from okazje.konfig import wczytaj
    (tmp_path / "config.yaml").write_text(
        "kapital: {kwota: 100, kwota_na_pomysl: 50}\nuniwersum: {usa: sp500, gpw: [PKO]}\n"
        "lista_obserwacyjna: [{ticker: AMD}]\n")
    assert wczytaj(tmp_path)["kapital"]["kwota_na_pomysl"] == 50
    (tmp_path / "config.user.yaml").write_text(
        "kapital: {kwota_na_pomysl: 80}\nlista_obserwacyjna: [{ticker: NVDA}]\n")
    cfg = wczytaj(tmp_path)
    assert cfg["kapital"] == {"kwota": 100, "kwota_na_pomysl": 80}
    assert cfg["uniwersum"]["gpw"] == ["PKO"]
    assert cfg["lista_obserwacyjna"] == [{"ticker": "NVDA"}]

# --- aktualność notowań (okazje.sesje) ---
from datetime import datetime, timezone  # noqa: E402

from okazje.sesje import nieaktualny, obetnij_niepelna, ocen_aktualnosc, oczekiwana_sesja  # noqa: E402


def _utc(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def test_oczekiwana_sesja_rano_to_wczoraj():
    # środa 16.12.2026, 6:20 UTC -> ostatnia zamknięta sesja USA to wtorek 15.12
    assert oczekiwana_sesja("USA", _utc("2026-12-16T06:20")).isoformat() == "2026-12-15"


def test_oczekiwana_sesja_po_zamknieciu_i_w_weekend():
    assert oczekiwana_sesja("USA", _utc("2026-12-15T22:30")).isoformat() == "2026-12-15"
    assert oczekiwana_sesja("GPW", _utc("2026-12-15T17:00")).isoformat() == "2026-12-15"
    # poniedziałek rano -> piątek
    assert oczekiwana_sesja("USA", _utc("2026-12-14T06:00")).isoformat() == "2026-12-11"
    assert oczekiwana_sesja("USA", _utc("2026-12-13T12:00")).isoformat() == "2026-12-11"


def test_nieaktualny_wykrywa_brak_sesji():
    teraz = _utc("2026-12-16T06:20")
    assert nieaktualny("2026-12-14", "USA", teraz)
    assert not nieaktualny("2026-12-15", "USA", teraz)
    assert nieaktualny(None, "USA", teraz)


def test_obetnij_niepelna_sesje():
    df = _df([100.0] * 5)  # 1-7.01.2026 (dni robocze)
    # 7.01 o 19:00 UTC sesja w USA trwa -> świeca z 7.01 odcięta
    wynik = obetnij_niepelna(df, "USA", _utc("2026-01-07T19:00"))
    assert str(wynik.index[-1].date()) == "2026-01-06"
    assert len(obetnij_niepelna(df, "USA", _utc("2026-01-07T22:00"))) == 5


def test_ocen_aktualnosc():
    teraz = _utc("2026-12-16T06:20")
    a = ocen_aktualnosc({("AMD", "USA"): {"data_notowania": "2026-12-14"},
                         ("COIN", "USA"): {"data_notowania": "2026-12-15"}}, teraz)
    assert a["dane_aktualne"] is False and a["nieaktualne"] == 1
    assert a["oczekiwana_sesja"] == {"USA": "2026-12-15"} and a["przyklady"] == ["AMD (2026-12-14)"]


# --- Europa (EUR) i rozszerzona GPW ---

def test_rynek_z_symbolu():
    from okazje.ceny import rynek_z_symbolu
    assert rynek_z_symbolu("cdr.wa") == ("CDR", "GPW")
    assert rynek_z_symbolu("SAP.DE") == ("SAP.DE", "EU")
    assert rynek_z_symbolu("NDA-FI.HE") == ("NDA-FI.HE", "EU")
    assert rynek_z_symbolu("BRK-B") == ("BRK-B", "USA")


def test_uniwersum_z_europa_bez_duplikatow():
    from okazje.run import zbuduj_uniwersum
    cfg = {"uniwersum": {"usa": None, "usa_dodatkowe": ["NVDA"], "gpw": ["CDR", "CDR"],
                         "europa": ["SAP.DE", "SAP.DE", "MC.PA"]},
           "lista_obserwacyjna": [{"ticker": "SAP.DE", "cena": 1}, {"ticker": "ASML.AS", "cena": 1}]}
    assert zbuduj_uniwersum(cfg, []) == [("NVDA", "USA"), ("CDR", "GPW"), ("SAP.DE", "EU"),
                                         ("MC.PA", "EU"), ("ASML.AS", "EU")]


def test_config_gpw_i_europa_spojne():
    """Lista w config.yaml: bez duplikatów, Europa tylko z sufiksem giełdy strefy euro."""
    import yaml
    from okazje.ceny import SUFIKSY_EU
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config.yaml").read_text())
    gpw, eu = [str(t) for t in cfg["uniwersum"]["gpw"]], cfg["uniwersum"]["europa"]
    assert len(gpw) == len(set(gpw)) and len(eu) == len(set(eu))
    assert all(t.endswith(SUFIKSY_EU) for t in eu)
    assert not any("." in t for t in gpw)
    # ta sama spółka nie może wejść dwa razy pod różnymi klasami akcji (np. VOW i VOW3)
    rdzenie = [(t.split(".")[0].rstrip("0123456789"), t.split(".")[1]) for t in eu]
    assert len(rdzenie) == len(set(rdzenie))
    assert "plynnosc_min_eur" in cfg["progi"]


def test_plynnosc_w_eur():
    from okazje.sygnaly import plynny
    progi = {**PROGI, "plynnosc_min_eur": 1e6}
    assert plynny({"obrot_20s": 2e6}, "EUR", progi)
    assert not plynny({"obrot_20s": 5e5}, "EUR", progi)


def test_pozycja_w_eur_z_przewalutowaniem():
    k = Kandydat(ticker="SAP.DE", rynek="EU", waluta="EUR", fakty={"obrot_20s": 5e8})
    k.widelki = {"strefa_od": 62.0, "strefa_do": 66.0, "wyjscie_ze_strata": 58.0, "cel": 76.0}
    wielkosc_pozycji(k, {**KAPITAL, "subkonta_walutowe": ["USD"]}, 4.25)
    # brak subkonta EUR -> 0,5% przewalutowania; ułamkowe: 50 / (64 * 4,25 * 1,005)
    assert k.pozycja["sztuk"] == math.floor(50 / (64 * 4.25 * 1.005) * 10000) / 10000
    assert k.pozycja["koszty_proc"] == round(0.001 + 0.01, 4)


def test_oczekiwana_sesja_europa():
    assert oczekiwana_sesja("EU", _utc("2026-12-15T16:00")).isoformat() == "2026-12-14"
    assert oczekiwana_sesja("EU", _utc("2026-12-15T17:00")).isoformat() == "2026-12-15"


def test_sesji_zamrozonych_wykrywa_zatrzymane_dane():
    from okazje.wskazniki import sesji_zamrozonych
    df = _df([100 + i for i in range(30)] + [129] * 6)
    df.loc[df.index[-6:], "Volume"] = 0
    assert sesji_zamrozonych(df) == 6
    assert sesji_zamrozonych(_df([100] * 30)) == 0  # stały kurs, ale jest wolumen
    assert podsumuj(df)["sesji_zamrozonych"] == 6


def test_radar_najblizej_progu_c():
    from okazje.sygnaly import radar
    progi = {**PROGI, "plynnosc_min_eur": 1e6}

    def k(t, r, z1, z20, obrot=5e6, rynek_1s=0.0, rynek_20s=0.0, **kw):
        return Kandydat(ticker=t, rynek=r, waluta={"GPW": "PLN", "EU": "EUR", "USA": "USD"}[r],
                        fakty={"kurs": 10.0, "zmiana_1s": z1, "zmiana_20s": z20, "obrot_20s": obrot,
                               "rynek_1s": rynek_1s, "rynek_20s": rynek_20s, **kw})
    lista = [k("A", "GPW", -0.02, -0.15), k("B", "GPW", -0.08, 0.0), k("C", "GPW", 0.01, -0.05),
             k("D", "GPW", 0.0, -0.19, obrot=1e5),                  # niepłynny
             k("E", "GPW", 0.0, -0.19, sesji_zamrozonych=20),        # zamrożone dane
             k("F", "GPW", 0.0, -0.30),                              # ponad progiem (bramka zdjęła C)
             k("G", "GPW", -0.05, -0.18, rynek_20s=-0.10),          # spadek razem z rynkiem
             k("SAP.DE", "EU", -0.03, -0.04), k("X", "USA", -0.09, 0.0, obrot=1e9)]
    wynik = radar(lista, progi)
    assert set(wynik) == {"GPW", "EU"}
    assert [x["ticker"] for x in wynik["GPW"]] == ["B", "A", "G"]
    assert wynik["GPW"][0]["okno"] == "1s" and wynik["GPW"][0]["bliskosc"] == 0.8
    assert wynik["GPW"][1]["okno"] == "20s" and wynik["GPW"][1]["bliskosc"] == 0.75
    assert [x["ticker"] for x in wynik["EU"]] == ["SAP.DE"]


def test_w_cieniu_plynnosci_tylko_gpw_miedzy_progami():
    from okazje.sygnaly import w_cieniu_plynnosci
    progi = {**PROGI, "plynnosc_cien_pln": 300_000}
    assert w_cieniu_plynnosci({"obrot_20s": 500_000}, "GPW", progi)
    assert not w_cieniu_plynnosci({"obrot_20s": 200_000}, "GPW", progi)
    assert not w_cieniu_plynnosci({"obrot_20s": 2e6}, "GPW", progi)      # zwykły kandydat
    assert not w_cieniu_plynnosci({"obrot_20s": 500_000}, "EU", progi)
    assert not w_cieniu_plynnosci({"obrot_20s": 500_000}, "GPW", PROGI)  # próba wyłączona
