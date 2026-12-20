import json

from okazje import rotacja

R = rotacja.ustawienia({})
KAPITAL = {"waluta": "PLN", "kwota_na_pomysl": 50, "koszt_przewalutowania": 0.005, "min_zysk_netto": 0.05}
KURSY = {"PLN": 1.0, "USD": 4.0, "EUR": 4.25}


def _poz(ticker="AMD", typ="C", wejscie="2026-12-15", waluta="USD", **kw):
    p = {"ticker": ticker, "rynek": "USA", "waluta": waluta, "typ": typ, "data_wejscia": wejscie,
         "cena": 100.0, "kurs": 100.0, "sztuk": 0.125, "sl": 90.0, "tp": 120.0, "obrot_20s": 1e9}
    p.update(kw)
    return p


def _kup(ticker="BG", kurs=86.0, zysk=0.10, waluta="USD", rynek="USA"):
    return {"ticker": ticker, "rynek": rynek, "waluta": waluta, "poziom": "kup", "sygnaly": ["B"],
            "fakty": {"kurs": kurs, "obrot_20s": 1e9},
            "widelki": {"wyjscie_ze_strata": kurs * 0.95, "cel": kurs * 1.1},
            "pozycja": {"zysk_netto_proc": zysk}}


def test_wiek_w_sesjach_pomija_weekend():
    assert rotacja.wiek_sesji("2026-12-18", "2026-12-21") == 1  # piątek -> poniedziałek


def test_status_w_oknie_przeterminowany_i_flaga():
    p = _poz()
    assert rotacja.status_pozycji(p, "2026-12-17", [], R)["status"] == "w_oknie"
    assert rotacja.status_pozycji(p, "2027-01-13", [], R)["status"] == "do_rotacji"  # 20 sesji
    st = rotacja.status_pozycji(p, "2026-12-17", ["NT 10-Q, 2026-12-16"], R)
    assert st["status"] == "teza_zlamana"
    # flaga sprzed zakupu nie łamie tezy
    assert rotacja.status_pozycji(p, "2026-12-17", ["NT 10-Q, 2026-11-01"], R)["status"] == "w_oknie"


def test_poziomy_z_uwag_dziennika():
    assert rotacja.poziomy_z_uwag("dokładna cena; wyjście 83.40, cel 111.17") == (83.40, 111.17)
    assert rotacja.poziomy_z_uwag("brak") == (None, None)


def _ze_stanem(pozycje, dzien):
    for p in pozycje:
        p["stan"] = rotacja.status_pozycji(p, dzien, [], R)
    return pozycje


def test_pozycje_w_oknie_nie_rotuja():
    dec = rotacja.wybierz_rotacje(_ze_stanem([_poz()], "2026-12-17"), _kup(), KAPITAL, R, 0)
    assert not dec["rotacja"] and "przewagę" in dec["powod"]


def test_przeterminowana_finansuje_kup_powyzej_progu():
    dec = rotacja.wybierz_rotacje(_ze_stanem([_poz()], "2027-01-20"), _kup(zysk=0.10), KAPITAL, R, 0)
    assert dec["rotacja"] and dec["sprzedaj"] == "AMD"


def test_za_maly_zysk_i_przewalutowanie_blokuja():
    poz = _ze_stanem([_poz()], "2027-01-20")
    assert not rotacja.wybierz_rotacje(poz, _kup(zysk=0.0504), KAPITAL, R, 0)["rotacja"]
    # 5,3% wystarcza w tej samej walucie, ale nie z przewalutowaniem USD -> PLN
    assert rotacja.wybierz_rotacje(poz, _kup(zysk=0.053), KAPITAL, R, 0)["rotacja"]
    assert not rotacja.wybierz_rotacje(poz, _kup(zysk=0.053, waluta="PLN", rynek="GPW"), KAPITAL, R, 0)["rotacja"]


def test_limit_tygodniowy():
    dec = rotacja.wybierz_rotacje(_ze_stanem([_poz()], "2027-01-20"), _kup(), KAPITAL, R, 1)
    assert not dec["rotacja"] and "limit" in dec["powod"]


def test_zlamana_teza_przed_min_sesji_ma_pierwszenstwo():
    stara, swieza = _poz("OLD", wejscie="2026-10-01"), _poz("NEW", wejscie="2026-12-16")
    for p, flagi in ((stara, []), (swieza, ["NT 10-Q, 2026-12-17"])):
        p["stan"] = rotacja.status_pozycji(p, "2026-12-17", flagi, R)
    dec = rotacja.wybierz_rotacje([stara, swieza], _kup(), KAPITAL, R, 0)
    assert dec["sprzedaj"] == "NEW"


def test_krok_portfela_sl_tp_i_kupno_z_gotowki():
    port = {"gotowka": {"USD": 5.0}, "pozycje": [_poz("A"), _poz("B")], "transakcje": []}
    fakty = {"A": {"kurs": 95.0, "minimum_sesji": 89.0, "maksimum_sesji": 96.0},
             "B": {"kurs": 118.0, "minimum_sesji": 110.0, "maksimum_sesji": 121.0}}
    zd = rotacja.krok_portfela(port, True, "2026-12-17", fakty, {}, [_kup()], [], KAPITAL, KURSY, R)
    akcje = [(t["ticker"], t["powod"]) for t in port["transakcje"]]
    assert ("A", "SL") in akcje and ("B", "TP") in akcje
    # gotówka: 5 + 0,125*90 + 0,125*120 = 31,25 USD = 125 zł -> kupno BG za 50 zł
    assert [p["ticker"] for p in port["pozycje"]] == ["BG"] and any("BG: kupno" in z for z in zd)


def test_krok_portfela_rotacja_tylko_w_wariancie_z_rotacja():
    for z_rotacja, oczekiwane in ((True, ["BG"]), (False, ["AMD"])):
        port = {"gotowka": {}, "pozycje": [_poz(wejscie="2026-11-01")], "transakcje": []}
        fakty = {"AMD": {"kurs": 100.0, "minimum_sesji": 99.0, "maksimum_sesji": 101.0, "obrot_20s": 1e9}}
        # pozycja warta 12,5 USD = 50 zł: po spreadzie trochę mniej niż kwota na pomysł
        kap = {**KAPITAL, "kwota_na_pomysl": 49}
        rotacja.krok_portfela(port, z_rotacja, "2026-12-17", fakty, {}, [_kup()], [], kap, KURSY, R)
        assert [p["ticker"] for p in port["pozycje"]] == oczekiwane


def test_krok_cienia_ponowny_przebieg_tej_samej_sesji(tmp_path):
    plik = tmp_path / "cien.json"
    sledzone = [{"ticker": "AMD", "rynek": "USA", "waluta": "USD", "cena": "410.65", "sztuk": "0.0292",
                 "typ_sygnalu": "C", "data_pierwszego_kupna": "2026-12-15", "uwagi": "wyjście 353.39, cel 502.77",
                 "fakty": {"kurs": 454.45}}]
    dziennik = [{"data": "2026-12-15", "ticker": "USD", "akcja": "gotowka", "cena": "0.65", "waluta": "USD"},
                {"data": "2026-12-18", "ticker": "PLN", "akcja": "wplata", "cena": "100", "waluta": "PLN"}]
    fakty = {"AMD": {"kurs": 460.0, "minimum_sesji": 450.0, "maksimum_sesji": 465.0}}
    args = (fakty, {}, [_kup()], sledzone, dziennik, KAPITAL, KURSY, R)
    rotacja.krok_cienia(plik, "2026-12-17", *args)
    rotacja.krok_cienia(plik, "2026-12-18", *args)
    stan = rotacja.krok_cienia(plik, "2026-12-18", *args)  # drugi przebieg tej samej sesji
    port = stan["warianty"]["bez_rotacji"]
    assert [d["sesja"] for d in stan["dni"]] == ["2026-12-17", "2026-12-18"]
    assert sorted(p["ticker"] for p in port["pozycje"]) == ["AMD", "BG"]  # wpłata policzona raz
    assert sum(t["ticker"] == "BG" for t in port["transakcje"]) == 1
    json.loads(plik.read_text())


def test_wyjscie_czasowe_v2_zamyka_pozycje_i_wyznacza_okno():
    p = _poz("X", wejscie="2026-12-01", wyjscie_czasowe=20)
    assert rotacja.status_pozycji(p, "2026-12-17", [], R)["okno_sesji"] == 20
    port = {"gotowka": {}, "pozycje": [p], "transakcje": []}
    fakty = {"X": {"kurs": 105.0, "minimum_sesji": 104.0, "maksimum_sesji": 106.0, "obrot_20s": 1e9}}
    zd = rotacja.krok_portfela(port, True, "2026-12-29", fakty, {}, [], [], KAPITAL, KURSY, R)
    assert not port["pozycje"] and port["transakcje"][-1]["powod"] == "wyjście czasowe"
    assert any("wyjście czasowe" in z for z in zd)


def test_kupno_zapisuje_wyjscie_czasowe_z_widelek():
    k = _kup()
    k["widelki"]["wyjscie_czasowe_sesji"] = 20
    port = {"gotowka": {"USD": 20.0}, "pozycje": [], "transakcje": []}
    rotacja.krok_portfela(port, True, "2026-12-17", {}, {}, [k], [], KAPITAL, KURSY, R)
    assert port["pozycje"][0]["wyjscie_czasowe"] == 20
