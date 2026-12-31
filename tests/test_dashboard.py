"""Dashboard: generuj.py wstawia do szablonu dane jako JSON, a liczby zgadzają się z dziennikiem."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

GENERATOR = Path(__file__).resolve().parent.parent / "dashboard/generuj.py"
NAGLOWEK = "data,ticker,rynek,akcja,cena,sztuk,waluta,typ_sygnalu,poziom,uwagi\n"


def _generuj(tmp_path, wiersze, ewaluacja=None, kandydaci=()):
    (tmp_path / "data/daily").mkdir(parents=True)
    (tmp_path / "data/dziennik.csv").write_text(NAGLOWEK + wiersze, encoding="utf-8")
    spy = {"SPY": {"kurs": 110.0, "data_notowania": "2026-03-10"}}
    latest = {"data": "2026-03-11", "usdpln": 4.0, "rynek": spy, "kandydaci": list(kandydaci),
              "sledzone": [{"ticker": "AAA", "fakty": {"kurs": 12.0, "data_notowania": "2026-03-10"}}]}
    (tmp_path / "data/latest.json").write_text(json.dumps(latest), encoding="utf-8")
    (tmp_path / "data/daily/2026-03-02.json").write_text(
        json.dumps({"rynek": {"SPY": {"kurs": 100.0, "data_notowania": "2026-03-02"}}}), encoding="utf-8")
    if ewaluacja:
        (tmp_path / "data/ewaluacja.json").write_text(json.dumps(ewaluacja), encoding="utf-8")
    subprocess.run([sys.executable, str(GENERATOR), str(tmp_path), str(tmp_path)], check=True, capture_output=True)
    strona = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "__DANE__" not in strona
    return json.loads(re.search(r'id="dane">(.*?)</script>', strona, re.S).group(1))


def test_wynik_i_poziomy_z_dziennika(tmp_path):
    d = _generuj(tmp_path, '2026-03-02,AAA,USA,kupno,10,2,USD,B,kup,"TP 14.50, SL 8.25 ustawione w XTB"\n'
                           "2026-03-02,USD,-,gotowka,20,,USD,-,-,\n")
    p = d["pozycje"][0]
    assert (p["wyjscie"], p["cel"]) == (8.25, 14.5)
    assert p["wynik_proc"] == pytest.approx(0.2) and p["etf_proc"] == pytest.approx(0.1)
    assert d["suma"]["kapital_usd"] == pytest.approx(40) and d["suma"]["system_proc"] == pytest.approx(0.1)
    assert d["ewaluacja"] is None


def test_ewaluacja_i_tekst_ze_znacznikiem(tmp_path):
    ew = {"od": "2026-03-02", "okna": [5, 20], "okno_glowne": 20,
          "podsumowanie": {"warianty": {"nowa": {"opis": "Nowa reguła", "zamknietych": 1}}},
          "sygnaly": [{"ticker": "</script><b>", "rynek": "USA", "data": "2026-03-02", "poziom": "kup", "typy": ["C"],
                       "status": "ocena", "okna": {"5": {"przewaga": 0.03}, "20": None}, "widelki": {"wynik": "cel"}}],
          "tapniecia": [{"data": "2026-03-02", "powody": ["VIX 31"], "status": "w_toku", "przewaga": 0.03}]}
    e = _generuj(tmp_path, "", ew)["ewaluacja"]
    assert e["sygnaly"][0]["ticker"] == "</script><b>"
    assert e["sygnaly"][0]["przewaga"] == {"5": 0.03, "20": None}
    assert e["warianty"][0]["opis"] == "Nowa reguła" and e["tapniecia"][0]["powody"] == ["VIX 31"]


def test_powrot_do_obserwowanych(tmp_path):
    def syg(ticker, poziom="kup", typy=("C",)):
        return {"ticker": ticker, "rynek": "USA", "data": "2026-03-02", "poziom": poziom, "typy": list(typy)}

    def werdykt(data, ticker, tekst):
        return f'{data},{ticker},USA,werdykt,10,,USD,C,kup,"{tekst}"\n'

    # raport jest z 2026-03-11
    przypadki = [
        (syg("CZEKA"), ("czekamy", False, "2026-03-12")),
        (syg("DZIS"), ("do_sprawdzenia", False, "2026-03-11")),
        (syg("PO"), ("nie_kupuj", True, None)),                                  # nowszy werdykt bez daty zamyka temat
        (syg("INSIDER", "obserwuj", "B"), ("insiderzy", True, None)),
        (syg("AWANS", "obserwuj", "B"), ("bez_analizy", False, None)),           # dziś spełnia regułę przeceny
        (syg("RYZYKO", "obserwuj_ryzyko"), ("obserwuj_ryzyko", False, None)),
    ]
    dziennik = (werdykt("2026-03-03", "CZEKA", "NIE KUPUJ: wyniki; powrót 2026-03-12")
                + werdykt("2026-03-03", "DZIS", "NIE KUPUJ: wyniki; powrót 2026-03-11")
                + werdykt("2026-03-03", "PO", "NIE KUPUJ; powrót 2026-03-09") + werdykt("2026-03-10", "PO", "NIE KUPUJ"))
    kandydaci = [{"ticker": "INSIDER", "rynek": "USA", "poziom": "obserwuj", "sygnaly": ["B"]},
                 {"ticker": "AWANS", "rynek": "USA", "poziom": "kup", "sygnaly": ["B", "C"]},
                 {"ticker": "RYZYKO", "rynek": "USA", "poziom": "obserwuj_ryzyko", "sygnaly": ["C"]}]
    sygnaly = _generuj(tmp_path, dziennik, {"sygnaly": [s for s, _ in przypadki]}, kandydaci)["ewaluacja"]["sygnaly"]
    assert [(s["etykieta"], s["archiwum"], s["powrot"]) for s in sygnaly] == [e for _, e in przypadki]


def test_etykieta_sygnalu_z_werdyktu(tmp_path):
    def syg(ticker, data="2026-03-02", rynek="USA", poziom="kup"):
        return {"ticker": ticker, "rynek": rynek, "data": data, "poziom": poziom}

    def werdykt(data, ticker, tekst):
        return f'{data},{ticker},USA,werdykt,10,,USD,C,kup,"{tekst}"\n'

    przypadki = [
        (syg("NIE"), "nie_kupuj"),
        (syg("NIE", "2026-04-20"), "bez_analizy"),         # nowy sygnał zaczyna bez werdyktu
        (syg("NIE", rynek="GPW"), "nieaktualny"),          # inny rynek to inny walor
        (syg("ZMIANA"), "kup"),                            # liczy się najnowszy werdykt
        (syg("STARY"), "nieaktualny"),                     # KUP, ale nie ma go w dzisiejszym raporcie
        (syg("AAA"), "trzymaj"),
        (syg("SPRZEDANY"), "nieaktualny"),
        (syg("BRAK"), "bez_analizy"),
        (syg("OBS", poziom="obserwuj"), "obserwuj"),       # analiza nie podnosi poziomu z reguł
        (syg("OBS2", poziom="obserwuj"), "nie_kupuj"),
    ]
    dziennik = ("2026-03-02,AAA,USA,kupno,10,2,USD,C,kup,\n"
                + werdykt("2026-03-04", "NIE", "NIE KUPUJ: wiadomości spółki")
                + werdykt("2026-03-03", "ZMIANA", "NIE KUPUJ (obniżone)") + werdykt("2026-03-05", "ZMIANA", "KUP (warunkowo)")
                + werdykt("2026-03-03", "STARY", "KUP") + werdykt("2026-03-03", "AAA", "TRZYMAJ: bez zmian")
                + werdykt("2026-03-03", "SPRZEDANY", "TRZYMAJ") + werdykt("2026-03-03", "OBS", "KUP")
                + werdykt("2026-03-03", "OBS2", "NIE KUPUJ"))
    kandydaci = [{"ticker": x, "rynek": "USA"} for x in ("NIE", "ZMIANA", "BRAK", "OBS")]
    sygnaly = _generuj(tmp_path, dziennik, {"sygnaly": [s for s, _ in przypadki]}, kandydaci)["ewaluacja"]["sygnaly"]
    assert [s["etykieta"] for s in sygnaly] == [e for _, e in przypadki]
    # archiwum: odradzone i nieobecne w raporcie, ale nigdy to, co jest w portfelu
    assert [s["archiwum"] for s in sygnaly] == [True, False, True, False, True, False, True, False, False, True]
    assert [s["poziom"] for s in sygnaly] == [s["poziom"] for s, _ in przypadki]


def test_dalszy_spadek_w_tabeli_a_slaba_kondycja_w_archiwum(tmp_path):
    def syg(ticker, status="spada_dalej", kondycja="dobra"):
        return {"ticker": ticker, "rynek": "USA", "data": "2026-03-02", "poziom": "obserwuj",
                "dalszy_spadek": {"status": status, "data": "2026-03-06", "kondycja": {"ocena": kondycja}}}

    def werdykt(data, ticker):
        return f"{data},{ticker},USA,werdykt,10,,USD,C,kup,NIE KUPUJ\n"

    sygnaly = [syg("DOBRA"), syg("SLABA", kondycja="slaba"), syg("BEZ", kondycja="brak_danych"), syg("KONIEC", "zakonczony"),
               syg("PRZED"), syg("PO"), syg("AAA")]
    dziennik = "2026-03-02,AAA,USA,kupno,10,2,USD,C,kup,\n" + werdykt("2026-03-04", "PRZED") + werdykt("2026-03-09", "PO")
    wynik = _generuj(tmp_path, dziennik, {"sygnaly": sygnaly})["ewaluacja"]["sygnaly"]
    assert [(s["etykieta"], s["archiwum"]) for s in wynik] == [
        ("spada_dalej", False), ("slaba_kondycja", True), ("spada_dalej", False), ("obserwuj", True),
        ("spada_dalej", False), ("nie_kupuj", True), ("obserwuj", False)]
