"""Sygnały A–D, bramki ryzyka, widełki i wielkość pozycji. Wszystkie liczby liczy kod.

Reguły v2 (grilling 16–17.12.2026, raporty „Skuteczność sygnałów okazji” i „Cel i wyjście po przecenie”):
- C liczy spadek ponad rynek (akcja minus indeks jej rynku), a spadek z wiadomością firmową
  (wyniki, 8-K) zatrzymuje bramka wiadomości,
- C to jedyny typ z poziomem kup; B (insiderzy) jest tylko informacją z ceną zakupu insidera,
- widełki C: cel = niższe z (1/3 spadku, wejście + 1,5×ATR20), stop tylko awaryjny
  (dalsze z −15% i −3×ATR20, nie dalej niż −25%), wyjście czasowe po 20 sesjach.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

POZIOMY = ["kup", "obserwuj", "obserwuj_ryzyko", "budzik"]
WERSJA_REGUL = "v2"
WYJSCIE_CZASOWE_SESJI = 20
# 8-K z tymi punktami to wiadomość firmowa (wyniki, umowy, przejęcia, zarząd, sprawozdania, inne zdarzenia).
# Pomijamy 3.02, 5.03–5.08 i 9.01 (formalności i same załączniki).
PUNKTY_8K_WIADOMOSC = {"1.01", "1.02", "1.03", "1.05", "2.01", "2.02", "2.03", "2.04", "2.05", "2.06",
                       "3.01", "4.01", "4.02", "5.01", "5.02", "7.01", "8.01"}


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
    insider: dict = field(default_factory=dict)
    wersja_regul: str = WERSJA_REGUL
    grupa: str = ""  # "S&P 500" | "S&P 400" | "STOXX 600" | "Europa" | "GPW"


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def plynny(f: dict, waluta: str, progi: dict) -> bool:
    """Próg obrotu w walucie waloru; dla GBP, CHF, SEK, DKK i NOK run przelicza obrót na EUR."""
    klucz = {"USD": "plynnosc_min_usd", "PLN": "plynnosc_min_pln", "EUR": "plynnosc_min_eur"}.get(waluta, "plynnosc_min_eur")
    prog = progi.get(klucz, progi["plynnosc_min_usd"])
    return f.get("obrot_20s", 0) >= prog


def w_cieniu_plynnosci(f: dict, rynek: str, progi: dict) -> bool:
    """Próba A/B progu płynności GPW: obrót między plynnosc_cien_pln a plynnosc_min_pln.

    Takie spółki przechodzą te same reguły C, ale trafiają tylko do `cien_plynnosci` w latest.json
    (nie do raportu), żeby ewaluacja porównała je z sygnałami powyżej progu.
    """
    cien = progi.get("plynnosc_cien_pln")
    return bool(cien) and rynek == "GPW" and cien <= f.get("obrot_20s", 0) < progi["plynnosc_min_pln"]


def _ponad_rynek(f: dict) -> tuple[float, float, bool]:
    """(zmiana 1s ponad rynek, zmiana 20s ponad rynek, brak danych indeksu)."""
    r1, r20 = f.get("rynek_1s"), f.get("rynek_20s")
    bez_indeksu = r1 is None or r20 is None or any(isinstance(x, float) and math.isnan(x) for x in (r1, r20))
    return (f["zmiana_1s"] - (0.0 if bez_indeksu else r1),
            f["zmiana_20s"] - (0.0 if bez_indeksu else r20), bez_indeksu)


def radar(kandydaci, progi: dict, rynki=("GPW", "EU"), ile: int = 3) -> dict:
    """Płynne walory bez sygnału C najbliżej progu przeceny, po `ile` na rynek.

    Pokazuje w raporcie, że GPW i Europa są obserwowane, choć rzadko dają sygnał.
    bliskosc = ułamek progu C już osiągnięty (1.0 = sygnał), większy z 1 i 20 sesji.
    """
    wynik = {}
    for r in rynki:
        lista = []
        for k in kandydaci:
            f = k.fakty
            if k.rynek != r or "C" in k.sygnaly or not plynny(f, k.waluta, progi) or f.get("sesji_zamrozonych", 0) >= 5:
                continue
            if any(isinstance(f.get(x), float) and math.isnan(f[x]) for x in ("zmiana_1s", "zmiana_20s")):
                continue
            w1, w20, bez_indeksu = _ponad_rynek(f)
            b1, b20 = w1 / progi["przecena_1_sesja"], w20 / progi["przecena_20_sesji"]
            if max(b1, b20) >= 1:
                continue  # sygnał zdjęty bramką: jest w odrzucone_przeceny
            lista.append({"ticker": k.ticker, "kurs": f["kurs"], "zmiana_1s": f["zmiana_1s"],
                          "zmiana_20s": f["zmiana_20s"], "ponad_rynek_1s": round(w1, 4),
                          "ponad_rynek_20s": round(w20, 4), "bliskosc": round(max(b1, b20), 3),
                          "okno": "1s" if b1 >= b20 else "20s", "bez_indeksu": bez_indeksu})
        lista.sort(key=lambda x: -x["bliskosc"])
        wynik[r] = lista[:ile]
    return wynik


def sygnal_przecena(k: Kandydat, progi: dict) -> None:
    """Typ C: spadek ponad rynek (akcja minus indeks rynku) w 1 albo 20 sesjach.

    Bez danych indeksu (fakty rynek_1s / rynek_20s) liczy spadek surowy i mówi o tym w powodach.
    """
    f = k.fakty
    w1, w20, bez_indeksu = _ponad_rynek(f)
    r1, r20 = f.get("rynek_1s"), f.get("rynek_20s")
    dopisek = " (brak danych indeksu: spadek surowy)" if bez_indeksu else ""
    if w1 <= progi["przecena_1_sesja"]:
        rodzaj, spadek, opis = "1s", f["zmiana_1s"], f"spadek {_pct(f['zmiana_1s'])} w jednej sesji"
        wzgl, rynek = w1, r1
    elif w20 <= progi["przecena_20_sesji"]:
        rodzaj, spadek, opis = "20s", f["zmiana_20s"], f"spadek {_pct(f['zmiana_20s'])} w 20 sesjach"
        wzgl, rynek = w20, r20
    else:
        return
    if not bez_indeksu:
        opis += f", {_pct(wzgl)} ponad rynek (indeks {_pct(rynek)})"
    k.sygnaly.append("C")
    k.powody.append(opis + dopisek)
    f["rodzaj_przeceny"], f["spadek"], f["spadek_ponad_rynek"] = rodzaj, spadek, round(wzgl, 4)


def _w_oknie(data: str, notowanie: str, dni: int) -> bool:
    try:
        d, n = date.fromisoformat(str(data)[:10]), date.fromisoformat(str(notowanie)[:10])
    except ValueError:
        return False
    return n - timedelta(days=dni) <= d <= n


def bramka_wiadomosci(k: Kandydat, daty_wynikow: list[str], wiadomosci_8k: list[dict]) -> str:
    """Zdejmuje typ C, gdy spadek zbiegł się z wiadomością firmową. Zwraca powód albo "".

    Okno: przy spadku w 1 sesji dzień notowania i 3 dni kalendarzowe wstecz (dzień przed,
    także przez weekend), przy spadku w 20 sesjach 30 dni wstecz.
    """
    if "C" not in k.sygnaly:
        return ""
    notowanie = k.fakty.get("data_notowania", "")
    dni = 3 if k.fakty.get("rodzaj_przeceny") == "1s" else 30
    powod = ""
    for d in daty_wynikow:
        if _w_oknie(d, notowanie, dni):
            powod = f"wyniki kwartalne {str(d)[:10]}"
            break
    if not powod:
        for w in wiadomosci_8k:
            punkty = {p.strip() for p in str(w.get("items", "")).split(",")}
            if punkty & PUNKTY_8K_WIADOMOSC and _w_oknie(w["data"], notowanie, dni):
                powod = f"raport 8-K {w['data']} (pkt {', '.join(sorted(punkty & PUNKTY_8K_WIADOMOSC))})"
                break
    if powod:
        _zdejmij_c(k)
    return powod


def _zdejmij_c(k: Kandydat) -> None:
    i = k.sygnaly.index("C")
    k.sygnaly.pop(i)
    k.powody = [p for p in k.powody if not p.startswith("spadek ")]


def flagi_nozy(k: Kandydat, finanse: dict, progi: dict) -> str:
    """Czerwone flagi kondycji („spadający nóż”). Zwraca powód odrzucenia C albo "".

    - kurs poniżej cena_min_usd (USA): C odpada,
    - ujemny zysk netto (12 mies.) i do tego ujemna EBITDA albo dług netto / EBITDA > 4: flaga.
    """
    if "C" not in k.sygnaly:
        return ""
    if k.rynek == "USA" and k.fakty.get("kurs", 0) < progi.get("cena_min_usd", 5):
        _zdejmij_c(k)
        return f"kurs poniżej {progi.get('cena_min_usd', 5)} USD"
    zysk, ebitda = finanse.get("zysk_netto"), finanse.get("ebitda")
    dlug_netto = (finanse.get("dlug") or 0) - (finanse.get("gotowka") or 0)
    if zysk is not None and zysk < 0 and ebitda is not None:
        if ebitda <= 0:
            k.flagi.append("strata netto i ujemna EBITDA")
        elif dlug_netto / ebitda > progi.get("dlug_netto_ebitda_max", 4):
            k.flagi.append(f"strata netto i dług netto {dlug_netto / ebitda:.1f}× EBITDA")
    return ""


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
        ceny = [(z["cena"], z["wartosc_usd"]) for z in zakupy if z.get("cena", 0) > 0]
        if ceny:
            srednia = sum(c * w for c, w in ceny) / sum(w for _, w in ceny)
            k.insider = {"srednia_cena": round(srednia, 2),
                         "kurs_vs_insider": round(k.fakty["kurs"] / srednia - 1, 4)}


def sygnal_lista(k: Kandydat, pozycja_listy: dict) -> None:
    cena = float(pozycja_listy["cena"])
    if k.fakty["kurs"] <= cena * 1.02:
        k.sygnaly.append("D")
        k.powody.append(f"kurs {k.fakty['kurs']} przy Twojej cenie zainteresowania {cena}")


def ustal_poziom(k: Kandydat, progi: dict) -> None:
    """C (po bramkach) = kup; B bez C = obserwuj (tylko informacja); sam D = budzik."""
    s = set(k.sygnaly)
    if "C" in s:
        k.poziom = "kup"
    elif s == {"D"}:
        k.poziom = "budzik"
    else:
        k.poziom = "obserwuj"
    if k.flagi and k.poziom in ("kup", "obserwuj"):
        k.poziom = "obserwuj_ryzyko"


def policz_widelki(k: Kandydat) -> None:
    """Widełki tylko dla C. Wejście = środek strefy (kurs − 0,5 ATR14 do kursu)."""
    f, kurs = k.fakty, k.fakty["kurs"]
    atr14 = f.get("atr14", float("nan"))
    atr20 = f.get("atr20", atr14)
    if "C" not in k.sygnaly or math.isnan(atr14) or atr14 <= 0 or math.isnan(atr20) or atr20 <= 0:
        return
    od, do = kurs - 0.5 * atr14, kurs
    wejscie = (od + do) / 2
    spadek = f.get("spadek", min(f["zmiana_1s"], f["zmiana_20s"]))
    przed = kurs / (1 + spadek)
    tretina = kurs + (przed - kurs) / 3
    cel = min(tretina, wejscie + 1.5 * atr20) if tretina > wejscie else wejscie + 1.5 * atr20
    # stop awaryjny: przy kupowaniu przecen ciasny stop szkodzi (Kaminski-Lo, Connors, próba 12.2026)
    stop = max(wejscie * 0.75, min(wejscie * 0.85, wejscie - 3 * atr20))
    # Europa ma akcje po kilkadziesiąt pensów: dwa miejsca po przecinku to tam błąd rzędu 1%
    miejsc = 4 if k.rynek == "EU" and kurs < 10 else 2
    k.widelki = {k_: round(v, miejsc) for k_, v in
                 {"strefa_od": od, "strefa_do": do, "wyjscie_ze_strata": stop, "cel": cel}.items()}
    k.widelki["waznosc_sesji"] = 5
    k.widelki["wyjscie_czasowe_sesji"] = WYJSCIE_CZASOWE_SESJI
    k.widelki["horyzont_dni"] = 28  # 20 sesji w dniach kalendarzowych


def tapniecie_rynku(spy: dict, vix: dict, progi: dict) -> dict:
    """Notka „tąpnięcie rynku”: S&P 500 (SPY) ≥10% pod szczytem 52 tyg. albo VIX > 25."""
    od_szczytu = (spy or {}).get("od_szczytu_52t")
    poziom_vix = (vix or {}).get("kurs")
    prog_szczyt = progi.get("tapniecie_od_szczytu", -0.10)
    prog_vix = progi.get("tapniecie_vix", 25)
    powody = []
    if od_szczytu is not None and od_szczytu <= prog_szczyt:
        powody.append(f"S&P 500 {od_szczytu * 100:.1f}% pod szczytem z 52 tygodni")
    if poziom_vix is not None and poziom_vix > prog_vix:
        powody.append(f"VIX {poziom_vix:.1f} (powyżej {prog_vix})")
    return {"aktywne": bool(powody), "powody": powody, "spy_od_szczytu_52t": od_szczytu, "vix": poziom_vix}


def tapniecia_sesyjne(indeksy: dict[str, dict | None], oczekiwane: dict[str, str | None], progi: dict) -> dict:
    """Ostrzeżenie „tąpnięcie sesyjne”: indeks spadł o co najmniej 3% w jedną sesję. Informacja, nie sygnał kupna.

    indeksy: {nazwa: fakty z podsumuj_indeks albo None}; oczekiwane: {nazwa: data ostatniej zamkniętej sesji}.
    Sprawdza kilka ostatnich sesji, a nie tylko ostatnią: Yahoo bywa spóźnione o dzień i wtedy sesja z tąpnięciem
    trafia do danych już jako przedostatnia. Indeks bez ostatniej sesji jest wypisany osobno, bo brak ostrzeżenia
    znaczy wtedy „nie wiadomo”, a nie „spokój”.
    """
    prog = progi.get("tapniecie_sesja", -0.03)
    lista, bez_sesji = [], []
    for nazwa, f in indeksy.items():
        if not f:
            bez_sesji.append(f"{nazwa} (brak notowań)")
            continue
        if f["data_notowania"] < (oczekiwane.get(nazwa) or ""):
            bez_sesji.append(f"{nazwa} (ostatnia sesja w danych: {f['data_notowania']})")
        lista += [{"indeks": nazwa, **s, "sesji_temu": i}
                  for i, s in enumerate(f.get("ostatnie_sesje") or []) if s["zmiana"] <= prog]
    lista.sort(key=lambda x: (x["data"], -x["zmiana"]), reverse=True)
    return {"prog": prog, "lista": lista, "bez_ostatniej_sesji": bez_sesji}


def szacowany_spread(obrot: float, rynek: str) -> float:
    """Koszt wejścia i wyjścia (połowa spreadu x 2) szacowany z płynności. Przybliżenie."""
    if rynek != "GPW":
        return 0.001 if obrot >= 50e6 else 0.003 if obrot >= 5e6 else 0.01
    return 0.003 if obrot >= 10e6 else 0.008 if obrot >= 1e6 else 0.02


# Podatek od zakupu akcji doliczany przez XTB (tabela opłat z 14.03.2026): UK 0,5% (spółki irlandzkie 1%),
# Francja 0,4%, Hiszpania 0,2%, Włochy 0,1%. Trzy ostatnie dotyczą tylko spółek z siedzibą w danym kraju.
PODATEK_ZAKUPU = {".L": 0.005, ".PA": 0.004, ".MC": 0.002, ".MI": 0.001}
PODATEK_WYJATKI = {"DCC.L": 0.01, **dict.fromkeys(
    ("AIR.PA", "ENX.PA", "TE.PA", "STMPA.PA", "STLAP.PA", "RACE.MI", "CPR.MI", "IVG.MI", "TEN.MI", "FER.MC"), 0.0)}


def podatek_zakupu(ticker: str) -> float:
    return PODATEK_WYJATKI.get(ticker, PODATEK_ZAKUPU.get("." + ticker.rsplit(".", 1)[-1], 0.0))


def wielkosc_pozycji(k: Kandydat, kapital: dict, kurs_waluty: float, cale_akcje: bool = False) -> None:
    """Stała kwota na pomysł. Poza GPW akcje ułamkowe (XTB), na GPW i przy cale_akcje tylko całe akcje.

    kurs_waluty = ile złotych za 1 jednostkę waluty kandydata; dla PLN bez znaczenia.
    """
    w = k.widelki
    if not w or "wyjscie_ze_strata" not in w:
        return
    wejscie = (w["strefa_od"] + w["strefa_do"]) / 2
    fx = 1.0 if k.waluta == kapital["waluta"] else kurs_waluty
    subkonto = k.waluta in (kapital.get("subkonta_walutowe") or [])
    koszt_fx = kapital["koszt_przewalutowania"] if fx != 1.0 and not subkonto else 0.0
    podatek = podatek_zakupu(k.ticker) if k.rynek == "EU" else 0.0
    cena_pln = wejscie * fx * (1 + koszt_fx + podatek)
    budzet = kapital["kwota_na_pomysl"]
    minimum = (kapital.get("minimum_zakupu") or {}).get(k.waluta, 0)
    uwaga = ""
    if minimum * fx > budzet:
        szt = 0.0
        uwaga = f"minimalny zakup w XTB to {minimum} {k.waluta} (ok. {minimum * fx:.0f} zł), więcej niż kwota na pomysł"
    elif k.rynek == "GPW" or cale_akcje or not kapital.get("ulamkowe_poza_gpw", False):
        szt = float(math.floor(budzet / cena_pln))
    else:
        szt = math.floor(budzet / cena_pln * 10000) / 10000
    # poślizg: przy luce cenowej sprzedaż wypada poniżej poziomu wyjścia; bufor 0,5 ATR
    atr = k.fakty.get("atr14", 0) or 0
    poslizg = 0.5 * atr if atr == atr else 0.0
    strata_na_akcje = ((wejscie - w["wyjscie_ze_strata"] + poslizg) + wejscie * (2 * koszt_fx + podatek)) * fx
    # zysk netto przy celu: po spreadzie, przewalutowaniu i podatku Belki
    spread = szacowany_spread(k.fakty.get("obrot_20s", 0), k.rynek)
    brutto = w["cel"] / wejscie - 1
    koszty = spread + 2 * koszt_fx + podatek
    przed_podatkiem = brutto - koszty
    belka = kapital.get("podatek_belki", 0.19)
    netto = przed_podatkiem * (1 - belka) if przed_podatkiem > 0 else przed_podatkiem
    oplacalny = netto >= kapital.get("min_zysk_netto", 0.05)
    k.pozycja = {
        "zysk_brutto_proc": round(brutto, 4),
        "koszty_proc": round(koszty, 4),
        "zysk_netto_proc": round(netto, 4),
        "zysk_netto_pln": round(szt * cena_pln * netto, 2),
        "horyzont_dni": w.get("horyzont_dni"),
        "zysk_netto_roczny_proc": round((1 + netto) ** (365 / w["horyzont_dni"]) - 1, 4)
        if w.get("horyzont_dni") and netto > -1 else None,
        "oplacalny": oplacalny,
        "sztuk": szt,
        "wartosc_pln": round(szt * cena_pln, 2),
        "strata_przy_wyjsciu_pln": round(szt * strata_na_akcje, 2),
        "uwaga": uwaga or (f"1 akcja kosztuje ok. {cena_pln:.0f} zł, więcej niż kwota na pomysł" if szt == 0 else ""),
    }
