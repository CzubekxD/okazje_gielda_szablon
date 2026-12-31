import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from okazje.dalszy_spadek import ocen_dalszy_spadek, ocen_kondycje, podsumuj
from okazje.ewaluacja import dopisz_kondycje, oce_sygnal
from okazje.werdykty import podsumuj as podsumuj_werdykty
from okazje.werdykty import werdykty_z_dziennika


def _ceny(close, open_=None):
    idx = pd.bdate_range("2026-12-14", periods=len(close))
    c = pd.Series(close, index=idx, dtype=float)
    return pd.DataFrame({"Open": c if open_ is None else pd.Series(open_, index=idx, dtype=float),
                         "High": c + 0.5, "Low": c - 0.5, "Close": c})


# sygnał z 14.12 po spadku 125 -> 100 (−20% w 20 sesjach); cel pierwszego zakupu: 100 + 1,5×ATR = 106
SYGNAL = {"ticker": "X", "rynek": "USA", "waluta": "USD", "data": "2026-12-15", "data_notowania": "2026-12-14", "typy": ["C"],
          "fakty": {"kurs": 100.0, "atr14": 4.0, "atr20": 4.0, "zmiana_1s": -0.02, "zmiana_20s": -0.2}}


def _ocen(close, wyniki=(), **kw):
    c = _ceny(close, **kw)
    return ocen_dalszy_spadek(SYGNAL, c, c, list(wyniki))


def test_przebieg_sygnalu():
    assert _ocen([100])["status"] == "czeka"
    assert _ocen([100, 100, 95])["status"] == "czeka"
    assert _ocen([100, 100, 106, 80])["status"] == "odbila"            # po odbiciu dalszy spadek już się nie liczy
    assert _ocen([100] + [100] * 20)["status"] == "wygasl"
    assert _ocen([100] + [100] * 19 + [90])["status"] == "spada_dalej"  # 20. sesja jeszcze się liczy
    assert _ocen([100] + [100] * 20 + [80])["status"] == "wygasl"
    assert ocen_dalszy_spadek({**SYGNAL, "typy": ["B"]}, _ceny([100, 80]), _ceny([100, 80]), []) is None


def test_drugi_zakup_od_nastepnego_otwarcia():
    d = _ocen([100, 100, 90])
    assert d["status"] == "spada_dalej" and d["od_sygnalu"] == pytest.approx(-0.10)
    assert d["proba"]["data_wejscia"] is None and d["proba"]["cel"] > 90 > d["proba"]["stop"]
    d = _ocen([100, 100, 90, 89, 98], open_=[100, 100, 90, 88, 97], wyniki=["2026-12-16"])
    assert d["wiadomosc_po_sygnale"] == "2026-12-16"
    assert d["proba"]["cena_wejscia"] == 88 and d["proba"]["data_wejscia"] == "2026-12-17"
    assert d["status"] == "zakonczony" and d["proba"]["wyjscie"] == "cel"


@pytest.mark.parametrize("finanse, ocena", [
    ({"zysk_12m": 10, "zysk_rok_wczesniej": 12, "gotowka_12m": 5}, "dobra"),
    ({"zysk_12m": 10, "zysk_rok_wczesniej": 14, "gotowka_12m": 5}, "slaba"),
    ({"zysk_12m": 10, "zysk_rok_wczesniej": -3, "gotowka_12m": 5}, "dobra"),
    ({"zysk_12m": -1, "zysk_rok_wczesniej": -9, "gotowka_12m": 5}, "slaba"),
    ({"zysk_12m": 10, "zysk_rok_wczesniej": 9, "gotowka_12m": -5}, "slaba"),
    ({"zysk_12m": 10, "zysk_rok_wczesniej": 9, "gotowka_12m": -5, "finansowa": True}, "dobra"),
    ({"zysk_12m": 10}, "dobra"),
    ({}, "brak_danych"),
    (None, "brak_danych"),
])
def test_kondycja(finanse, ocena):
    assert ocen_kondycje(finanse)["ocena"] == ocena


def test_kondycja_oceniana_raz_a_slaba_poza_obserwowanymi(tmp_path):
    plik, teraz = tmp_path / "ewaluacja.json", datetime(2026, 12, 31, tzinfo=timezone.utc)

    def wynik(ticker):
        return {"ticker": ticker, "rynek": "USA", "waluta": "USD", "data": "2026-12-15", "dalszy_spadek": _ocen([100, 100, 90])}

    w = [wynik("DOBRA"), wynik("SLABA"), wynik("BRAK")]
    zyski = {"DOBRA": {"zysk_12m": 5}, "SLABA": {"zysk_12m": -5}, "BRAK": {}}
    dopisz_kondycje(w, plik, lambda x: zyski[x["ticker"]], teraz)
    p = podsumuj(w)
    assert [x["ticker"] for x in p["obserwowane"]] == ["DOBRA", "BRAK"]
    assert {k: g["tickery"] for k, g in p["proba"].items()} == {"dobra": ["DOBRA"], "slaba": ["SLABA"], "brak_danych": ["BRAK"]}

    plik.write_text(json.dumps({"sygnaly": w}), encoding="utf-8")
    nowe, pytane = [wynik("DOBRA"), wynik("SLABA"), wynik("BRAK")], []
    dopisz_kondycje(nowe, plik, lambda x: pytane.append(x["ticker"]) or {"zysk_12m": -1}, teraz)
    assert pytane == ["BRAK"]
    assert [x["dalszy_spadek"]["kondycja"]["ocena"] for x in nowe] == ["dobra", "slaba", "slaba"]


def test_trafnosc_werdyktow():
    wiersze = [{"data": "2026-12-15", "ticker": "X", "rynek": "USA", "waluta": "USD", "akcja": "werdykt", "uwagi": u}
               for u in ("NIE KUPUJ: wiadomości spółki", "KUP (warunkowo)", "bez werdyktu")]
    werdykty = werdykty_z_dziennika(wiersze)
    assert [w["werdykt"] for w in werdykty] == ["NIE KUPUJ", "KUP"]
    cena, spy = _ceny([100, 100, 99, 98, 97, 95]), _ceny([100] * 6)
    wyniki = [(w, oce_sygnal(w, cena, spy)) for w in werdykty]
    assert wyniki[0][1]["data_wejscia"] == "2026-12-15"  # werdykt z rana, więc od otwarcia tego samego dnia
    p = podsumuj_werdykty(wyniki)["wg_werdyktu"]
    assert p["NIE KUPUJ"]["okno_5"]["trafnych"] == 1 and p["KUP"]["okno_5"]["trafnych"] == 0
    assert p["KUP"]["okno_5"]["srednia_przewaga"] == pytest.approx(-0.05) and p["KUP"]["okno_20"]["ocenionych"] == 0
