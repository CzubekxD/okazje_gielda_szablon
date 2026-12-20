"""Rotacja kapitału: kiedy otwarta pozycja może ustąpić miejsca nowemu sygnałowi KUP.

Zasada: sprzedajemy tylko pozycję „bez przewagi”, czyli taką, której sygnał jest przeterminowany
(minęło okno przewagi jego typu) albo której teza się złamała (nowa czerwona flaga po zakupie).
Pozycja w oknie zostaje, nawet z zyskiem albo blisko SL: tym zajmują się TP/SL w XTB.
Przy błądzeniu losowym odległość do TP i SL nie mówi nic o wartości oczekiwanej, przewagę daje
tylko świeży sygnał. Kolejność pieniędzy: wolna gotówka, potem wpłata, rotacja na końcu.

Reguły v2 (od 18.12): pozycja z wyjściem czasowym (C: `widelki.wyjscie_czasowe_sesji`) jest
zamykana po tylu sesjach, więc rotacja dotyczy pozycji bez takiego wyjścia (np. kupionych na
regułach v1) i pozycji ze złamaną tezą.

Tryb „cień” (domyślny): moduł prowadzi dwa wirtualne portfele w data/rotacja/cien.json,
startujące z prawdziwych pozycji i gotówki z dziennika: „z_rotacja” stosuje te zasady,
„bez_rotacji” tylko kupuje z wolnej gotówki. Oba kupują każdy KUP (kwota na pomysł), gdy mają
gotówkę, i zamykają pozycje na TP/SL. Różnica między nimi to wpływ samej rotacji.
Nic z tego nie trafia do porannego raportu, dopóki Mati nie zdecyduje.
"""
from __future__ import annotations

import copy
import json
import math
import re
from datetime import date
from pathlib import Path

import numpy as np

from .sygnaly import szacowany_spread

DOMYSLNE = {
    "tryb": "cien",
    # Ile sesji trwa przewaga sygnału danego typu. Długości ustala osobno praca nad regułami A–D.
    "okno_sesji": {"A": 60, "B": 126, "C": 20, "D": 60},
    "min_sesji": 5,          # minimalny czas trzymania przed rotacją (poza złamaną tezą)
    "maks_na_tydzien": 1,    # najwyżej tyle rotacji w ciągu 7 dni
}
PRIORYTET_TYPU = "BACD"  # typ, od którego liczone są widełki, gdy sygnałów jest kilka


def ustawienia(cfg: dict) -> dict:
    r = {**DOMYSLNE, **(cfg.get("rotacja") or {})}
    r["okno_sesji"] = {**DOMYSLNE["okno_sesji"], **(r.get("okno_sesji") or {})}
    return r


def wiek_sesji(od: str, do: str) -> int:
    """Liczba sesji (dni roboczych, bez świąt) od dnia wejścia do dnia notowania."""
    if not od or not do:
        return 0
    return max(0, int(np.busday_count(str(od)[:10], str(do)[:10])))


def typ_glowny(sygnaly) -> str:
    s = "".join(sygnaly or "")
    return next((t for t in PRIORYTET_TYPU if t in s), "C")


def poziomy_z_uwag(uwagi: str) -> tuple[float | None, float | None]:
    """(wyjście, cel) z opisu w dzienniku, np. 'wyjście 83.40, cel 111.17'."""
    def liczba(wzor):
        m = re.search(wzor + r"\D{0,3}([\d]+(?:[.,]\d+)?)", uwagi or "", re.I)
        return float(m.group(1).replace(",", ".")) if m else None
    return liczba(r"wyj[śs]cie"), liczba(r"cel")


def status_pozycji(poz: dict, data_notowania: str, flagi: list[str], r: dict) -> dict:
    """Wiek sygnału pozycji i jej status: w_oknie | do_rotacji | teza_zlamana."""
    typ = poz.get("typ") or typ_glowny(poz.get("typ_sygnalu"))
    wejscie = poz.get("data_wejscia") or poz.get("data_pierwszego_kupna") or poz.get("data")
    # reguły v2: pozycja z wyjściem czasowym (C: 20 sesji) ma okno równe temu wyjściu
    okno = int(poz.get("wyjscie_czasowe") or r["okno_sesji"].get(typ, 60))
    wiek = wiek_sesji(wejscie, data_notowania)
    nowe = [f for f in flagi or [] if f.split(", ")[-1][:10] >= str(wejscie)[:10]]
    if nowe:
        status, powod = "teza_zlamana", "nowa czerwona flaga po zakupie: " + "; ".join(nowe)
    elif wiek >= okno:
        status, powod = "do_rotacji", f"sygnał {typ} przeterminowany ({wiek}/{okno} sesji)"
    else:
        status, powod = "w_oknie", f"sygnał {typ} w oknie ({wiek}/{okno} sesji)"
    return {"typ": typ, "wiek_sesji": wiek, "okno_sesji": okno, "status": status, "powod": powod}


def koszt_zamiany(stara: dict, nowa: dict, kapital: dict) -> float:
    """Dodatkowy koszt zamiany ponad koszty nowej pozycji: połowa spreadu przy sprzedaży starej
    i przewalutowanie, gdy pieniądze przechodzą do innej waluty (wtedy subkonto nie pomaga)."""
    wyjscie = szacowany_spread(stara.get("obrot_20s") or 0, stara.get("rynek", "USA")) / 2
    fx = kapital.get("koszt_przewalutowania", 0.005) if stara.get("waluta") != nowa.get("waluta") else 0.0
    return round(wyjscie + fx, 4)


def wybierz_rotacje(pozycje: list[dict], kandydat: dict, kapital: dict, r: dict,
                    rotacje_7_dni: int) -> dict:
    """Czy sfinansować KUP `kandydat` sprzedażą jednej z `pozycje` (z polem 'stan' ze status_pozycji).

    Zwraca {'rotacja': bool, 'sprzedaj': ticker|None, 'powod': str}.
    """
    t = kandydat["ticker"]
    if rotacje_7_dni >= r["maks_na_tydzien"]:
        return {"rotacja": False, "sprzedaj": None, "powod": f"{t}: limit {r['maks_na_tydzien']} rotacji na tydzień"}
    zysk = (kandydat.get("pozycja") or {}).get("zysk_netto_proc")
    if zysk is None:
        return {"rotacja": False, "sprzedaj": None, "powod": f"{t}: brak policzonego zysku przy celu"}
    zlamane = [p for p in pozycje if p["stan"]["status"] == "teza_zlamana"]
    stare = [p for p in pozycje if p["stan"]["status"] == "do_rotacji" and p["stan"]["wiek_sesji"] >= r["min_sesji"]]
    stare.sort(key=lambda p: p["stan"]["wiek_sesji"] - p["stan"]["okno_sesji"], reverse=True)
    for p in zlamane + stare:
        koszt = koszt_zamiany(p, kandydat, kapital)
        prog = kapital.get("min_zysk_netto", 0.05) + koszt
        if zysk >= prog:
            return {"rotacja": True, "sprzedaj": p["ticker"],
                    "powod": f"{p['ticker']} → {t}: {p['stan']['powod']}; zysk netto {t} przy celu "
                             f"{zysk:.1%} ≥ próg {prog:.1%} (z kosztem zamiany {koszt:.1%})"}
    if zlamane or stare:
        return {"rotacja": False, "sprzedaj": None,
                "powod": f"{t}: zysk netto przy celu {zysk:.1%} za mały, by pokryć próg i koszt zamiany"}
    w_oknie = ", ".join(f"{p['ticker']} {p['stan']['wiek_sesji']}/{p['stan']['okno_sesji']}" for p in pozycje)
    return {"rotacja": False, "sprzedaj": None,
            "powod": f"{t}: brak gotówki, a wszystkie pozycje mają jeszcze przewagę ({w_oknie or 'brak pozycji'})"}


# ---------------------------------------------------------------- portfele w cieniu

def _pln(kwota: float, waluta: str, kursy: dict) -> float:
    return kwota * (1.0 if waluta == "PLN" else kursy.get(waluta, 1.0))


def _gotowka_pln(port: dict, kursy: dict) -> float:
    return sum(_pln(v, w, kursy) for w, v in port["gotowka"].items())


def wartosc_pln(port: dict, kursy: dict) -> float:
    return round(_gotowka_pln(port, kursy) + sum(_pln(p["sztuk"] * p["kurs"], p["waluta"], kursy)
                                                for p in port["pozycje"]), 2)


def _wyplac(port: dict, waluta: str, kwota_pln: float, kursy: dict, kapital: dict) -> float:
    """Pobiera z gotówki równowartość kwota_pln (najpierw w walucie zakupu, potem przewalutowanie
    z kosztem). Zwraca kwotę w walucie zakupu."""
    potrzeba = kwota_pln / _pln(1.0, waluta, kursy)
    mam = port["gotowka"].get(waluta, 0.0)
    wez = min(mam, potrzeba)
    port["gotowka"][waluta] = mam - wez
    reszta_pln = (potrzeba - wez) * _pln(1.0, waluta, kursy)
    uzyskane = wez
    for w in list(port["gotowka"]):
        if reszta_pln <= 1e-9 or w == waluta:
            continue
        z_pln = min(_pln(port["gotowka"][w], w, kursy), reszta_pln)
        port["gotowka"][w] -= z_pln / _pln(1.0, w, kursy)
        reszta_pln -= z_pln
        uzyskane += z_pln * (1 - kapital.get("koszt_przewalutowania", 0.005)) / _pln(1.0, waluta, kursy)
    return uzyskane


def _sprzedaj(port: dict, p: dict, cena: float, powod: str, dzien: str) -> None:
    port["pozycje"].remove(p)
    port["gotowka"][p["waluta"]] = port["gotowka"].get(p["waluta"], 0.0) + p["sztuk"] * cena
    port["transakcje"].append({"data": dzien, "akcja": "sprzedaz", "ticker": p["ticker"],
                               "cena": round(cena, 4), "wynik_proc": round(cena / p["cena"] - 1, 4),
                               "powod": powod})


def _kup(port: dict, k: dict, kapital: dict, kursy: dict, dzien: str, powod: str) -> bool:
    kurs = k["fakty"]["kurs"]
    budzet = kapital["kwota_na_pomysl"]
    if _gotowka_pln(port, kursy) < budzet - 0.01:
        return False
    kwota = _wyplac(port, k["waluta"], budzet, kursy, kapital)
    sztuk = kwota / kurs
    sztuk = float(math.floor(sztuk)) if k["rynek"] == "GPW" else math.floor(sztuk * 10000) / 10000
    if sztuk <= 0:  # na GPW 1 akcja droższa niż kwota na pomysł: oddaj gotówkę
        port["gotowka"][k["waluta"]] = port["gotowka"].get(k["waluta"], 0.0) + kwota
        return False
    port["gotowka"][k["waluta"]] = port["gotowka"].get(k["waluta"], 0.0) + kwota - sztuk * kurs
    w = k.get("widelki") or {}
    port["pozycje"].append({"ticker": k["ticker"], "rynek": k["rynek"], "waluta": k["waluta"],
                            "typ": typ_glowny(k.get("sygnaly")), "data_wejscia": dzien, "cena": kurs,
                            "kurs": kurs, "sztuk": sztuk, "sl": w.get("wyjscie_ze_strata"),
                            "tp": w.get("cel"), "wyjscie_czasowe": w.get("wyjscie_czasowe_sesji"),
                            "obrot_20s": k["fakty"].get("obrot_20s", 0)})
    port["transakcje"].append({"data": dzien, "akcja": "kupno", "ticker": k["ticker"], "cena": kurs,
                               "sztuk": sztuk, "powod": powod})
    return True


def portfel_startowy(sledzone: list[dict]) -> dict:
    """Prawdziwe pozycje i zlecenia z liczbą sztuk (data/latest.json: sledzone)."""
    pozycje = []
    for w in sledzone:
        szt, cena = w.get("sztuk"), w.get("cena")
        try:
            szt, cena = float(szt), float(cena)
        except (TypeError, ValueError):
            continue
        sl, tp = poziomy_z_uwag(w.get("uwagi", ""))
        f = w.get("fakty") or {}
        pozycje.append({"ticker": w["ticker"].upper(), "rynek": w.get("rynek") or "USA", "waluta": w.get("waluta") or "USD",
                        "typ": typ_glowny(w.get("typ_sygnalu")),
                        "data_wejscia": w.get("data_pierwszego_kupna") or w.get("data"),
                        "cena": cena, "kurs": f.get("kurs", cena), "sztuk": szt, "sl": sl, "tp": tp,
                        "obrot_20s": f.get("obrot_20s", 0)})
    return {"gotowka": {}, "pozycje": pozycje, "transakcje": []}


def gotowka_z_dziennika(wiersze: list[dict]) -> dict:
    """Ostatni wiersz 'gotowka' dla każdej waluty."""
    wynik = {}
    for w in wiersze:
        if (w.get("akcja") or "").lower() == "gotowka":
            try:
                wynik[(w.get("waluta") or w.get("ticker")).upper()] = float(w["cena"])
            except (TypeError, ValueError, KeyError):
                pass
    return wynik


def wplaty_miedzy(wiersze: list[dict], po: str, do: str) -> list[dict]:
    return [w for w in wiersze if (w.get("akcja") or "").lower() == "wplata" and po < (w.get("data") or "") <= do]


def krok_portfela(port: dict, z_rotacja: bool, dzien: str, fakty: dict, flagi: dict, kup: list[dict],
                  wplaty: list[dict], kapital: dict, kursy: dict, r: dict) -> list[str]:
    """Jedna sesja jednego wirtualnego portfela. fakty = {ticker: fakty}. Zwraca opis decyzji."""
    zdarzenia = []
    for w in wplaty:
        port["gotowka"][w.get("waluta") or "PLN"] = port["gotowka"].get(w.get("waluta") or "PLN", 0.0) + float(w["cena"])
        zdarzenia.append(f"wpłata {w['cena']} {w.get('waluta') or 'PLN'}")
    for p in list(port["pozycje"]):
        f = fakty.get(p["ticker"])
        if not f:
            continue
        p["kurs"] = f["kurs"]
        p["obrot_20s"] = f.get("obrot_20s", p.get("obrot_20s", 0))
        lo, hi = f.get("minimum_sesji", f["kurs"]), f.get("maksimum_sesji", f["kurs"])
        if p.get("sl") and lo <= p["sl"]:  # ostrożnie: przy obu w jednej sesji liczymy SL
            _sprzedaj(port, p, p["sl"], "SL", dzien)
            zdarzenia.append(f"{p['ticker']}: wyjście ze stratą (SL {p['sl']})")
        elif p.get("tp") and hi >= p["tp"]:
            _sprzedaj(port, p, p["tp"], "TP", dzien)
            zdarzenia.append(f"{p['ticker']}: cel osiągnięty (TP {p['tp']})")
        elif p.get("wyjscie_czasowe") and wiek_sesji(p["data_wejscia"], dzien) >= p["wyjscie_czasowe"]:
            # reguły v2: zamknięcie po N sesjach bez celu i stopu, gotówka czeka na następny KUP
            cena = f["kurs"] * (1 - szacowany_spread(p.get("obrot_20s") or 0, p["rynek"]) / 2)
            _sprzedaj(port, p, cena, "wyjście czasowe", dzien)
            zdarzenia.append(f"{p['ticker']}: wyjście czasowe po {p['wyjscie_czasowe']} sesjach")
    rotacje_7 = sum(1 for t in port["transakcje"] if t["akcja"] == "kupno" and t["powod"].startswith("rotacja")
                    and (date.fromisoformat(dzien) - date.fromisoformat(t["data"])).days < 7)
    for k in kup:
        if any(p["ticker"] == k["ticker"] for p in port["pozycje"]):
            continue
        if any(t["ticker"] == k["ticker"] and (date.fromisoformat(dzien) - date.fromisoformat(t["data"])).days < 30
               for t in port["transakcje"]):
            continue  # ten sam sygnał po zamknięciu pozycji nie jest nowym pomysłem
        if _kup(port, k, kapital, kursy, dzien, "KUP z wolnej gotówki"):
            zdarzenia.append(f"{k['ticker']}: kupno z wolnej gotówki po {k['fakty']['kurs']}")
            continue
        if not z_rotacja:
            zdarzenia.append(f"{k['ticker']}: brak gotówki, czeka")
            continue
        for p in port["pozycje"]:
            p["stan"] = status_pozycji(p, dzien, flagi.get(p["ticker"], []), r)
        dec = wybierz_rotacje(port["pozycje"], k, kapital, r, rotacje_7)
        if dec["rotacja"]:
            stara = next(p for p in port["pozycje"] if p["ticker"] == dec["sprzedaj"])
            cena = stara["kurs"] * (1 - szacowany_spread(stara.get("obrot_20s") or 0, stara["rynek"]) / 2)
            _sprzedaj(port, stara, cena, "rotacja: " + dec["powod"], dzien)
            if _kup(port, k, kapital, kursy, dzien, "rotacja: " + dec["powod"]):
                rotacje_7 += 1
        zdarzenia.append(("ROTACJA " if dec["rotacja"] else "bez rotacji: ") + dec["powod"])
    for p in port["pozycje"]:
        p["stan"] = status_pozycji(p, dzien, flagi.get(p["ticker"], []), r)
    return zdarzenia


def krok_cienia(plik: Path, sesja: str, fakty: dict, flagi: dict, kandydaci: list[dict], sledzone: list[dict],
                wiersze_dziennika: list[dict], kapital: dict, kursy: dict, r: dict) -> dict:
    """Aktualizuje data/rotacja/cien.json o jedną sesję. Ponowne uruchomienie dla tej samej
    sesji liczy ją od nowa ze stanu sprzed niej (Actions odpala się wieczorem i rano)."""
    stan = json.loads(plik.read_text(encoding="utf-8")) if plik.exists() else None
    if stan and sesja < stan["ostatnia_sesja"]:
        return stan
    if stan and sesja == stan["ostatnia_sesja"]:
        stan["warianty"] = stan.pop("warianty_przed")
        stan["dni"] = [d for d in stan["dni"] if d["sesja"] != sesja]
        poprzednia = stan.get("poprzednia_sesja", "")
    elif stan:
        poprzednia = stan["ostatnia_sesja"]
    else:
        start = portfel_startowy(sledzone)
        start["gotowka"] = gotowka_z_dziennika(wiersze_dziennika)
        stan = {"start": sesja, "opis": __doc__.strip().splitlines()[0], "warianty":
                {"z_rotacja": copy.deepcopy(start), "bez_rotacji": copy.deepcopy(start)}, "dni": []}
        stan["wartosc_startowa_pln"] = wartosc_pln(start, kursy)
        poprzednia = sesja  # wpłaty sprzed startu są już w gotówce
    stan["warianty_przed"] = copy.deepcopy(stan["warianty"])
    kup = [k for k in kandydaci if k.get("poziom") == "kup" and k.get("fakty", {}).get("kurs")]
    wplaty = wplaty_miedzy(wiersze_dziennika, poprzednia, sesja)
    dzien = {"sesja": sesja}
    for nazwa, port in stan["warianty"].items():
        dzien[nazwa] = {"zdarzenia": krok_portfela(port, nazwa == "z_rotacja", sesja, fakty, flagi, kup,
                                                   wplaty, kapital, kursy, r),
                        "wartosc_pln": wartosc_pln(port, kursy)}
    stan["dni"].append(dzien)
    stan["poprzednia_sesja"], stan["ostatnia_sesja"] = poprzednia, sesja
    plik.parent.mkdir(parents=True, exist_ok=True)
    plik.write_text(json.dumps(stan, ensure_ascii=False, indent=1), encoding="utf-8")
    return stan
