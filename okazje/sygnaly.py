"""Sygnały A–D, bramki ryzyka, widełki i wielkość pozycji. Wszystkie liczby liczy kod."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

POZIOMY = ["kup", "obserwuj", "obserwuj_ryzyko", "budzik"]


@dataclass
class Kandydat:
    ticker: str
    rynek: str  # "USA" | "GPW" | "EU"
    waluta: str
    fakty: dict
    sygnaly: list[str] = field(default_factory=list)
    powody: list[str] = field(default_factory=list)
    flagi: list[str] = field(default_factory=list)
    insiderzy: list[dict] = field(default_factory=list)
    poziom: str = "obserwuj"
    widelki: dict = field(default_factory=dict)
    pozycja: dict = field(default_factory=dict)
    zrodla: list[str] = field(default_factory=list)
    ostrzezenia: list[str] = field(default_factory=list)
    sektor: str = ""
    branza: str = ""
    data_wynikow: str = ""


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def plynny(f: dict, waluta: str, progi: dict) -> bool:
    klucz = {"USD": "plynnosc_min_usd", "PLN": "plynnosc_min_pln", "EUR": "plynnosc_min_eur"}[waluta]
    prog = progi.get(klucz, progi["plynnosc_min_usd"])
    return f.get("obrot_20s", 0) >= prog


def sygnal_przecena(k: Kandydat, progi: dict) -> None:
    f = k.fakty
    if f["zmiana_1s"] <= progi["przecena_1_sesja"]:
        k.sygnaly.append("C")
        k.powody.append(f"spadek {_pct(f['zmiana_1s'])} w jednej sesji")
    elif f["zmiana_20s"] <= progi["przecena_20_sesji"]:
        k.sygnaly.append("C")
        k.powody.append(f"spadek {_pct(f['zmiana_20s'])} w 20 sesjach")


def sygnal_insiderzy(k: Kandydat, zakupy: list[dict], progi: dict) -> None:
    if not zakupy:
        return
    osoby = {z["osoba"] for z in zakupy}
    wartosc = sum(z["wartosc_usd"] for z in zakupy)
    ceo_cfo = any(z["ceo_cfo"] for z in zakupy)
    if wartosc < progi.get("insider_min_usd", 100000):
        return
    if len(osoby) >= 2 or ceo_cfo:
        k.sygnaly.append("B")
        k.insiderzy = zakupy
        kto = "prezes/CFO" if ceo_cfo else f"{len(osoby)} insiderów"
        k.powody.append(f"{kto} kupił(o) akcje za {wartosc:,.0f} USD w {progi['insider_okno_dni']} dni".replace(",", " "))
        k.zrodla += sorted({z["link"] for z in zakupy})


def sygnal_lista(k: Kandydat, pozycja_listy: dict) -> None:
    cena = float(pozycja_listy["cena"])
    if k.fakty["kurs"] <= cena * 1.02:
        k.sygnaly.append("D")
        k.powody.append(f"kurs {k.fakty['kurs']} przy Twojej cenie zainteresowania {cena}")


def ustal_poziom(k: Kandydat, progi: dict) -> None:
    s = set(k.sygnaly)
    f = k.fakty
    if "B" in s and f["od_szczytu_52t"] <= progi["insider_spadek_od_szczytu"]:
        k.poziom = "kup"
    elif "B" in s and "C" in s:
        k.poziom = "kup"  # zbieżność dwóch niezależnych typów
    elif s == {"D"}:
        k.poziom = "budzik"
    else:
        k.poziom = "obserwuj"
    if k.flagi and k.poziom in ("kup", "obserwuj"):
        k.poziom = "obserwuj_ryzyko"


def policz_widelki(k: Kandydat) -> None:
    f, atr, kurs = k.fakty, k.fakty["atr14"], k.fakty["kurs"]
    if math.isnan(atr) or atr <= 0:
        return
    if "B" in k.sygnaly:
        ceny = [z["cena"] for z in k.insiderzy if z["cena"] > 0]
        cena_ins = sum(ceny) / len(ceny) if ceny else kurs
        od, do = kurs - 0.5 * atr, kurs + 0.5 * atr
        stop = min(cena_ins - atr, f["dolek_20s"], kurs - 1.5 * atr)
        typ = "B"
    elif "C" in k.sygnaly:
        od, do = kurs - 0.5 * atr, kurs
        # przy kupowaniu przecen ciasny stop szkodzi (Kaminski-Lo): min. 1,5 ATR od kursu
        stop = min(f["dolek_20s"] - 0.5 * atr, kurs - 1.5 * atr)
        typ = "C"
    elif "D" in k.sygnaly:
        return
    else:
        return
    srodek = (od + do) / 2
    if typ == "C":
        spadek = min(f["zmiana_1s"], f["zmiana_20s"])
        przed = kurs / (1 + spadek)
        cel = kurs + 0.5 * (przed - kurs)
    else:
        cel = srodek + 2 * (srodek - stop)
    k.widelki = {k_: round(v, 2) for k_, v in
                 {"strefa_od": od, "strefa_do": do, "wyjscie_ze_strata": stop, "cel": cel}.items()}
    k.widelki["waznosc_sesji"] = 5
    k.widelki["horyzont_dni"] = 90 if typ == "B" else 60


def szacowany_spread(obrot: float, rynek: str) -> float:
    """Koszt wejścia i wyjścia (połowa spreadu x 2) szacowany z płynności. Przybliżenie."""
    if rynek != "GPW":
        return 0.001 if obrot >= 50e6 else 0.003 if obrot >= 5e6 else 0.01
    return 0.003 if obrot >= 10e6 else 0.008 if obrot >= 1e6 else 0.02


def wielkosc_pozycji(k: Kandydat, kapital: dict, kurs_waluty: float) -> None:
    """Stała kwota na pomysł. Poza GPW akcje ułamkowe (XTB), na GPW tylko całe akcje.

    kurs_waluty = ile złotych za 1 jednostkę waluty kandydata (USD albo EUR); dla PLN bez znaczenia.
    """
    w = k.widelki
    if not w or "wyjscie_ze_strata" not in w:
        return
    wejscie = (w["strefa_od"] + w["strefa_do"]) / 2
    fx = 1.0 if k.waluta == kapital["waluta"] else kurs_waluty
    subkonto = k.waluta in (kapital.get("subkonta_walutowe") or [])
    koszt_fx = kapital["koszt_przewalutowania"] if fx != 1.0 and not subkonto else 0.0
    cena_pln = wejscie * fx * (1 + koszt_fx)
    budzet = kapital["kwota_na_pomysl"]
    if k.rynek == "GPW" or not kapital.get("ulamkowe_poza_gpw", False):
        szt = float(math.floor(budzet / cena_pln))
    else:
        szt = math.floor(budzet / cena_pln * 10000) / 10000
    # poślizg: przy luce cenowej sprzedaż wypada poniżej poziomu wyjścia; bufor 0,5 ATR
    atr = k.fakty.get("atr14", 0) or 0
    poslizg = 0.5 * atr if atr == atr else 0.0
    strata_na_akcje = ((wejscie - w["wyjscie_ze_strata"] + poslizg) + wejscie * 2 * koszt_fx) * fx
    # zysk netto przy celu: po spreadzie, przewalutowaniu i podatku Belki
    spread = szacowany_spread(k.fakty.get("obrot_20s", 0), k.rynek)
    brutto = w["cel"] / wejscie - 1
    przed_podatkiem = brutto - spread - 2 * koszt_fx
    belka = kapital.get("podatek_belki", 0.19)
    netto = przed_podatkiem * (1 - belka) if przed_podatkiem > 0 else przed_podatkiem
    oplacalny = netto >= kapital.get("min_zysk_netto", 0.05)
    k.pozycja = {
        "zysk_brutto_proc": round(brutto, 4),
        "koszty_proc": round(spread + 2 * koszt_fx, 4),
        "zysk_netto_proc": round(netto, 4),
        "zysk_netto_pln": round(szt * cena_pln * netto, 2),
        "horyzont_dni": w.get("horyzont_dni"),
        "zysk_netto_roczny_proc": round((1 + netto) ** (365 / w["horyzont_dni"]) - 1, 4)
        if w.get("horyzont_dni") and netto > -1 else None,
        "oplacalny": oplacalny,
        "sztuk": szt,
        "wartosc_pln": round(szt * cena_pln, 2),
        "strata_przy_wyjsciu_pln": round(szt * strata_na_akcje, 2),
        "uwaga": f"1 akcja kosztuje ok. {cena_pln:.0f} zł, więcej niż kwota na pomysł" if szt == 0 else "",
    }
