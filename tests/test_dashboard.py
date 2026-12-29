"""Dashboard: generuj.py wstawia do szablonu dane jako JSON, a liczby zgadzają się z dziennikiem."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

GENERATOR = Path(__file__).resolve().parent.parent / "dashboard/generuj.py"
NAGLOWEK = "data,ticker,rynek,akcja,cena,sztuk,waluta,typ_sygnalu,poziom,uwagi\n"


def _generuj(tmp_path, wiersze, ewaluacja=None):
    (tmp_path / "data/daily").mkdir(parents=True)
    (tmp_path / "data/dziennik.csv").write_text(NAGLOWEK + wiersze, encoding="utf-8")
    spy = {"SPY": {"kurs": 110.0, "data_notowania": "2026-03-10"}}
    latest = {"data": "2026-03-11", "usdpln": 4.0, "rynek": spy, "kandydaci": [],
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
