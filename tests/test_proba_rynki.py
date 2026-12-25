import numpy as np
import pandas as pd
import pytest

from okazje import ceny, proba, proba_rynki as pr


def _losowe(ziarno, n=500):
    los = np.random.default_rng(ziarno)
    c = 100 * np.exp(np.cumsum(los.normal(0, 0.035, n)))
    o = c * np.exp(los.normal(0, 0.01, n))
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.01, "Low": np.minimum(o, c) * 0.99, "Close": c,
                         "Volume": 1e6}, index=pd.bdate_range("2024-01-01", periods=n))


def test_te_same_sygnaly_co_proba():
    spy = _losowe(0)
    spy[["Open", "High", "Low", "Close"]] = 100.0
    plyn = {v: {"USA": 1e6} for v in ("v1", "v2")}
    progi = proba.PROGI_V1
    ile = 0
    for z in range(1, 6):
        df = _losowe(z)
        nasze = pr.sygnaly_waloru("AAA", df, spy["Close"], spy)
        wzor = [s for s in proba.przebieg({("AAA", "USA"): df}, {"USA": spy["Close"]}, spy, progi, plyn, {},
                                          df.index[0], df.index[-1]) if s["wersja"] == "v2" and "odrzucony" not in s]
        wzor = [(s["data"], w["zwrot"]) for s in wzor for w in s["warianty"] if w["wariant"] == "nowa" and "zwrot" in w]
        assert [(str(s["dzien"].date()), s["zwrot"]) for s in nasze] == wzor
        ile += len(wzor)
    assert ile > 5


def test_koszty_waluta_i_podatek():
    sub = ["EUR", "USD"]
    assert pr.koszty("CW", 100e6, sub, 0.005) == pytest.approx(0.001)
    assert pr.koszty("SAP.DE", 100e6, sub, 0.005) == pytest.approx(0.001)
    assert pr.koszty("HSBA.L", 100e6, sub, 0.005) == pytest.approx(0.001 + 0.005 + 0.01)
    assert pr.koszty("NESN.SW", 10e6, sub, 0.005) == pytest.approx(0.003 + 0.01)


def test_uszkodzone_notowania_londynu():
    df = _losowe(1)
    assert not pr.uszkodzone(df)
    df.iloc[200, df.columns.get_loc("Close")] /= 100
    assert pr.uszkodzone(df)


def test_uniwersum_z_mid_cap(monkeypatch):
    from okazje.run import zbuduj_uniwersum
    monkeypatch.setattr(ceny, "sklad_sp500", lambda: ["AAA", "BBB"])
    monkeypatch.setattr(ceny, "sklad_sp400", lambda: ["BBB", "CCC"])
    cfg = {"uniwersum": {"usa": "sp500", "usa_srednie": "sp400"}}
    assert zbuduj_uniwersum(cfg, []) == [("AAA", "USA"), ("BBB", "USA"), ("CCC", "USA")]

    def awaria():
        raise ValueError("strona zmieniona")
    monkeypatch.setattr(ceny, "sklad_sp400", awaria)
    bledy = []
    assert len(zbuduj_uniwersum(cfg, bledy)) == 2 and "MidCap" in bledy[0]


def test_daty_wynikow_ponawia_po_pustej_odpowiedzi(monkeypatch):
    import yfinance as yf
    proby = {}

    class Ticker:
        def __init__(self, s):
            self.s = s

        def get_earnings_dates(self, limit):
            proby[self.s] = proby.get(self.s, 0) + 1
            if self.s == "NIE" or proby[self.s] < 2:
                return None
            return pd.DataFrame({"x": [1]}, index=pd.DatetimeIndex(["2025-02-03 16:00"], tz="America/New_York"))

    monkeypatch.setattr(yf, "Ticker", Ticker)
    assert pr._daty_wynikow(["AAA", "NIE"], przerwa=0, odpoczynek=0) == {"AAA": [pd.Timestamp("2025-02-03")], "NIE": []}
    assert proby["NIE"] == 3  # kończy, gdy kolejne podejście nic nie dodało


def test_nowe_rynki_w_uniwersum_i_grupy(monkeypatch):
    from okazje.run import grupy_walorow, zbuduj_uniwersum
    monkeypatch.setattr(ceny, "sklad_sp500", lambda: ["AAA", "BBB"])
    monkeypatch.setattr(ceny, "sklad_sp400", lambda: ["BBB", "CCC", "DDD"])
    cfg = {"uniwersum": {"usa": "sp500", "usa_srednie": "sp400", "usa_poza_xtb": ["DDD"],
                         "europa": ["SAP.DE"], "stoxx": ["VOD.L"]}}
    assert zbuduj_uniwersum(cfg, []) == [("AAA", "USA"), ("BBB", "USA"), ("CCC", "USA"), ("SAP.DE", "EU"), ("VOD.L", "EU")]
    g = grupy_walorow(cfg)
    assert g[("CCC", "USA")] == "S&P 400" and g[("BBB", "USA")] == "S&P 500" and g[("VOD.L", "EU")] == "STOXX 600"


def test_config_stoxx_spojny():
    import yaml
    from pathlib import Path
    u = yaml.safe_load((Path(__file__).resolve().parent.parent / "config.yaml").read_text())["uniwersum"]
    assert len(u["stoxx"]) == len(set(u["stoxx"])) and not set(u["stoxx"]) & set(u["europa"])
    assert all(t.endswith(ceny.SUFIKSY_EU) for t in u["stoxx"])
    assert {t for t in u["tylko_cale_akcje"] if "." in t} <= set(u["stoxx"])


def test_waluty_i_pensy():
    assert [ceny.waluta_waloru(t, "EU") for t in ("VOD.L", "NESN.SW", "VOLV-B.ST", "DSV.CO", "EQNR.OL", "SAP.DE")] == [
        "GBP", "CHF", "SEK", "DKK", "NOK", "EUR"]
    assert ceny.waluta_waloru("CDR", "GPW") == "PLN" and ceny.waluta_waloru("L", "USA") == "USD"
    df = _losowe(1)
    assert ceny.w_funtach("VOD.L", df)["Close"].iloc[0] == pytest.approx(df["Close"].iloc[0] / 100)
    assert ceny.w_funtach("VOD.L", df)["Volume"].equals(df["Volume"]) and ceny.w_funtach("SAP.DE", df) is df


KAPITAL = {"waluta": "PLN", "kwota_na_pomysl": 50, "ulamkowe_poza_gpw": True, "koszt_przewalutowania": 0.005,
           "subkonta_walutowe": ["USD", "EUR"], "min_zysk_netto": 0.02, "minimum_zakupu": {"DKK": 100, "SEK": 100}}


def _pozycja(ticker, waluta, kurs, cale=False):
    from okazje.sygnaly import Kandydat, wielkosc_pozycji
    k = Kandydat(ticker=ticker, rynek="EU", waluta=waluta, fakty={"obrot_20s": 1e8})
    k.widelki = {"strefa_od": 0.99, "strefa_do": 1.01, "wyjscie_ze_strata": 0.85, "cel": 1.06}
    wielkosc_pozycji(k, KAPITAL, kurs, cale)
    return k.pozycja


def test_koszty_pozycji_podatek_i_przewalutowanie():
    assert _pozycja("VOD.L", "GBP", 5.3)["koszty_proc"] == pytest.approx(0.001 + 0.01 + 0.005)
    assert _pozycja("MC.PA", "EUR", 4.25)["koszty_proc"] == pytest.approx(0.001 + 0.004)
    assert _pozycja("AIR.PA", "EUR", 4.25)["koszty_proc"] == pytest.approx(0.001)  # siedziba w Holandii
    assert _pozycja("VOD.L", "GBP", 5.3)["zysk_netto_proc"] == pytest.approx((0.06 - 0.016) * 0.81, abs=1e-4)


def test_minimum_zakupu_i_cale_akcje():
    p = _pozycja("DSV.CO", "DKK", 0.59)
    assert p["sztuk"] == 0 and "100 DKK" in p["uwaga"]      # 59 zł > 50 zł
    assert _pozycja("VOLV-B.ST", "SEK", 0.39)["sztuk"] > 0  # 39 zł
    assert _pozycja("ITV.L", "GBP", 5.3, cale=True)["sztuk"] == 9  # 50 / (5,30 * 1,01)


def test_widelki_tanich_akcji_w_funtach_nie_gubia_dokladnosci():
    from okazje.sygnaly import Kandydat, policz_widelki
    k = Kandydat(ticker="VOD.L", rynek="EU", waluta="GBP", sygnaly=["C"], fakty={
        "kurs": 0.8123, "zmiana_1s": -0.12, "zmiana_20s": -0.1, "atr14": 0.011, "atr20": 0.011})
    policz_widelki(k)
    assert k.widelki["strefa_do"] == 0.8123 and k.widelki["strefa_od"] == 0.8068


def test_run_nowe_rynki_w_raporcie(monkeypatch, tmp_path):
    from okazje import kontekst, run
    fakty = {"kurs": 80.0, "zmiana_1s": -0.15, "zmiana_20s": -0.1, "obrot_20s": 9e6, "atr14": 2.0, "atr20": 2.0,
             "data_notowania": "2026-12-24", "od_szczytu_52t": -0.2}
    spokoj = {**fakty, "zmiana_1s": 0.0, "zmiana_20s": 0.0}
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.setattr(run, "KATALOG", tmp_path)
    monkeypatch.setattr(run.konfig, "wczytaj", lambda _: {
        "kapital": KAPITAL,
        "progi": {"przecena_1_sesja": -0.1, "przecena_20_sesji": -0.2, "plynnosc_min_usd": 1e6,
                  "plynnosc_min_pln": 1e6, "plynnosc_min_eur": 1e6, "insider_okno_dni": 30, "flagi_okno_dni": 90},
        "uniwersum": {"usa": "sp500", "usa_srednie": "sp400", "stoxx": ["VOLV-B.ST", "VOD.L"]}})
    monkeypatch.setattr(ceny, "sklad_sp500", lambda: ["DUZA"])
    monkeypatch.setattr(ceny, "sklad_sp400", lambda: ["SREDNIA"])
    monkeypatch.setattr(ceny, "kurs_pln", lambda w: ceny.KURS_ZAPASOWY_PLN[w])
    monkeypatch.setattr(ceny, "pobierz", lambda lista, **_: (
        {x: dict(spokoj if x[0] in ("SPY", "^VIX", "^STOXX50E", "ETFBW20TR") else fakty) for x in lista}, []))
    monkeypatch.setattr(kontekst, "dane_spolki", lambda s, z_historia=False: {
        "sektor": "", "branza": "", "data_wynikow": "", "finanse": {}, "wyniki_przeszle": []})
    w = run.main()
    grupy = {k["ticker"]: (k["grupa"], k["waluta"]) for k in w["kandydaci"]}
    # 9 mln SEK dziennego obrotu to tylko 0,83 mln EUR: poniżej progu
    assert grupy == {"DUZA": ("S&P 500", "USD"), "SREDNIA": ("S&P 400", "USD"), "VOD.L": ("STOXX 600", "GBP")}
    assert w["kursy_walut"]["GBPPLN"] == 5.3


def test_przeceny_wg_grupy():
    from okazje.ewaluacja import przeceny_wg_grupy

    def w(grupa, data, typy=("C",)):
        return {"ticker": "X", "rynek": "USA", "grupa": grupa, "data": data, "poziom": "kup", "typy": list(typy),
                "status": "ocena", "okna": {"5": {"zwrot": 0.01, "przewaga": 0.0}, "20": None, "60": None},
                "widelki": {"wynik": "w_toku"}}
    g = przeceny_wg_grupy([w("S&P 500", "2026-12-29"), w("S&P 400", "2026-12-29"), w("S&P 400", "2026-12-30"),
                           w("S&P 500", "2026-12-29", ("B",)), w("S&P 500", "2026-12-24")])["grupy"]
    assert {k: v["sygnalow"] for k, v in g.items()} == {"S&P 400": 2, "S&P 500": 1}
