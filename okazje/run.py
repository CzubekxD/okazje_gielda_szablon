"""Uruchomienie dzienne: python -m okazje.run  ->  data/daily/RRRR-MM-DD.json + data/latest.json"""
from __future__ import annotations

import csv
import json
import logging
import os
import sys
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path

from . import ceny, inne_aktywa, konfig, kontekst, rotacja, sesje, wezwania
from .sygnaly import (POZIOMY, WERSJA_REGUL, Kandydat, bramka_wiadomosci, flagi_nozy, plynny, policz_widelki, radar, w_cieniu_plynnosci,
                      sygnal_insiderzy, sygnal_lista, sygnal_przecena, tapniecia_sesyjne, tapniecie_rynku,
                      ustal_poziom, wielkosc_pozycji)
from .wskazniki import podsumuj_indeks

log = logging.getLogger("okazje")
KATALOG = Path(__file__).resolve().parent.parent
# Indeks rynku do „spadku ponad rynek” (typ C): klucz w data/latest.json -> rynek.
# GPW: ETF Beta WIG20TR (Yahoo nie podaje samego WIG20), Europa: Euro Stoxx 50.
INDEKS_RYNKU = {"USA": ("SPY", "USA"), "GPW": ("ETFBW20TR", "GPW"), "EU": ("^STOXX50E", "EU")}
# Indeksy do ostrzeżenia o tąpnięciu w jedną sesję: nazwa w raporcie -> (ticker, rynek).
INDEKSY_TAPNIEC = {"S&P 500": ("SPY", "USA"), "WIG20": ("ETFBW20TR", "GPW"), "STOXX 600": ("^STOXX", "EU")}


def zbuduj_uniwersum(cfg: dict, bledy: list[str]) -> list[tuple[str, str]]:
    u = cfg["uniwersum"]
    usa: list[str] = []
    if u.get("usa") == "sp500":
        try:
            usa = ceny.sklad_sp500()
        except Exception as e:  # noqa: BLE001
            bledy.append(f"skład S&P 500: {e}")
    if u.get("usa_srednie") == "sp400":
        try:
            poza_xtb = set(u.get("usa_poza_xtb") or [])
            usa += [t for t in ceny.sklad_sp400() if t not in poza_xtb]
        except Exception as e:  # noqa: BLE001
            bledy.append(f"skład S&P MidCap 400: {e}")
    usa += [t.upper() for t in u.get("usa_dodatkowe") or []]
    lista = [(t, "USA") for t in dict.fromkeys(usa)]
    lista += [(str(t).upper(), "GPW") for t in dict.fromkeys(u.get("gpw") or [])]
    lista += [(str(t).upper(), "EU") for t in dict.fromkeys((u.get("europa") or []) + (u.get("stoxx") or []))]
    for p in cfg.get("lista_obserwacyjna") or []:
        para = ceny.rynek_z_symbolu(p["ticker"])
        if para not in lista:
            lista.append(para)
    return lista


def grupy_walorow(cfg: dict) -> dict[tuple[str, str], str]:
    """Skąd pochodzi walor: „S&P 400” i „STOXX 600” (nowe od 26.12.2026); reszta to „S&P 500”, „GPW”, „Europa”.

    Raport pokazuje grupę przy kandydacie, a ewaluacja liczy grupy osobno (w próbie na historii nowe były słabsze).
    """
    u = cfg["uniwersum"]
    grupy = {(str(t).upper(), "EU"): "STOXX 600" for t in u.get("stoxx") or []}
    if u.get("usa_srednie") == "sp400":
        try:
            grupy |= {(t, "USA"): "S&P 400" for t in ceny.sklad_sp400()}
            grupy |= {(t, "USA"): "S&P 500" for t in ceny.sklad_sp500()} if u.get("usa") == "sp500" else {}
        except Exception as e:  # noqa: BLE001
            log.warning("grupy walorów: %s", e)  # ten sam błąd jest już w bledy z zbuduj_uniwersum
    return grupy


GRUPA_RYNKU = {"USA": "S&P 500", "GPW": "GPW", "EU": "Europa"}


def _ticker_rynek(wiersz: dict) -> tuple[str, str]:
    """(ticker, rynek) wiersza dziennika; bez kolumny rynek zgaduje po sufiksie (.WA, .DE, ...)."""
    t, r = ceny.rynek_z_symbolu(wiersz["ticker"])
    return t, (wiersz.get("rynek") or r)


def main(dzis: date | None = None) -> dict:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    dzis = dzis or date.today()
    cfg = konfig.wczytaj(KATALOG)
    progi, bledy = cfg["progi"], []

    uniwersum = zbuduj_uniwersum(cfg, bledy)
    grupy = grupy_walorow(cfg)
    cale_akcje = {str(t).upper() for t in cfg["uniwersum"].get("tylko_cale_akcje") or []}
    log.info("Uniwersum: %d walorów", len(uniwersum))
    podsum, b = ceny.pobierz(uniwersum)
    bledy += b
    kursy = {"PLN": 1.0}
    for waluta, zapas in ceny.KURS_ZAPASOWY_PLN.items():
        try:
            kursy[waluta] = ceny.kurs_pln(waluta)
        except Exception as e:  # noqa: BLE001
            kursy[waluta] = zapas
            bledy.append(f"{waluta}PLN: {e} (przyjęto {zapas})")
    usdpln = kursy["USD"]
    indeksy = dict.fromkeys([("^VIX", "USA"), *INDEKS_RYNKU.values(), *INDEKSY_TAPNIEC.values()])
    rynek, b = ceny.pobierz(list(indeksy), okres="13mo", podsumowanie=podsumuj_indeks)
    bledy += b
    aktualnosc = sesje.ocen_aktualnosc({**podsum, **rynek})
    if not aktualnosc["dane_aktualne"]:
        bledy.insert(0, f"NIEAKTUALNE KURSY: {aktualnosc['nieaktualne']} walorów bez sesji "
                        f"{aktualnosc['oczekiwana_sesja']} (np. {', '.join(aktualnosc['przyklady'][:3])}); "
                        "sygnały i widełki liczone ze starszych cen, chyba że to święto giełdowe")

    tapniecia = tapniecia_sesyjne({n: rynek.get(k) for n, k in INDEKSY_TAPNIEC.items()},
                                  {n: aktualnosc["oczekiwana_sesja"].get(r) for n, (_, r) in INDEKSY_TAPNIEC.items()}, progi)
    log.info("Tąpnięcia sesyjne: %s", tapniecia)

    # Walory, których Yahoo nie aktualizuje (zerowy wolumen i stały kurs): błąd danych, nie brak płynności
    zamrozone = sorted(f"{t} ({r}, kurs {f['kurs']} od {f['sesji_zamrozonych']} sesji)"
                       for (t, r), f in podsum.items() if f.get("sesji_zamrozonych", 0) >= 5)
    if zamrozone:
        bledy.insert(0, "ZAMROŻONE DANE (Yahoo nie aktualizuje, sprawdź w XTB, czy walor jest notowany): "
                        + ", ".join(zamrozone))

    kandydaci: dict[tuple, Kandydat] = {}
    for (t, r), f in podsum.items():
        waluta = ceny.waluta_waloru(t, r)
        if waluta not in ("USD", "PLN", "EUR"):
            # próg płynności i szacunek spreadu są w EUR: 1 mln SEK to nie to samo co 1 mln EUR
            f["obrot_20s"] = round(f["obrot_20s"] * kursy[waluta] / kursy["EUR"])
        indeks = rynek.get(INDEKS_RYNKU[r])
        if indeks:
            f["rynek_1s"], f["rynek_20s"] = indeks["zmiana_1s"], indeks["zmiana_20s"]
        k = Kandydat(ticker=t, rynek=r, waluta=waluta, fakty=f, grupa=grupy.get((t, r), GRUPA_RYNKU[r]))
        if min(f["zmiana_1s"], f["zmiana_20s"]) <= -0.75:
            bledy.append(f"{t}: spadek o ponad 75% wygląda na błąd danych (np. funty zamiast pensów), pominięto")
        elif plynny(f, waluta, progi) or w_cieniu_plynnosci(f, r, progi):
            sygnal_przecena(k, progi)
        kandydaci[(t, r)] = k

    # Typ D: lista obserwacyjna
    for p in cfg.get("lista_obserwacyjna") or []:
        tk = p["ticker"].upper()
        klucz = ceny.rynek_z_symbolu(tk)
        if klucz in kandydaci:
            sygnal_lista(kandydaci[klucz], p)

    # Typ B, flagi i raporty 8-K: SEC EDGAR (tylko USA)
    wiadomosci_8k: dict[tuple, list] = {}
    if os.environ.get("SEC_USER_AGENT"):
        from .edgar import Edgar
        try:
            ed = Edgar(KATALOG / "data" / "cache" / "form4.json")
            mapa = ed.mapa_cik()
            for (t, r), k in kandydaci.items():
                if r != "USA" or t not in mapa:
                    continue
                try:
                    a = ed.analizuj(mapa[t], dzis, progi["insider_okno_dni"], progi["flagi_okno_dni"])
                except Exception as e:  # noqa: BLE001
                    bledy.append(f"EDGAR {t}: {e}")
                    continue
                if plynny(k.fakty, k.waluta, progi):
                    sygnal_insiderzy(k, a["zakupy"], progi)
                k.flagi += [f"{x['flaga']}, {x['data']}" for x in a["flagi"]]
                wiadomosci_8k[(t, r)] = a.get("wiadomosci_8k", [])
            ed.zapisz_cache()
        except Exception as e:  # noqa: BLE001
            bledy.append(f"EDGAR: {e}")
    else:
        komunikat = "SEC_USER_AGENT nie ustawiony: pominięto insiderów i flagi z EDGAR"
        log.warning(komunikat)
        bledy.append(komunikat)

    # Bramki dla przecen (C): wiadomość firmowa (wyniki, 8-K) i kondycja spółki („spadający nóż”)
    odrzucone = []
    dane_kontekstu: dict[tuple, dict] = {}
    for klucz, k in kandydaci.items():
        if "C" not in k.sygnaly or not (plynny(k.fakty, k.waluta, progi) or w_cieniu_plynnosci(k.fakty, k.rynek, progi)):
            continue
        try:
            d = kontekst.dane_spolki(ceny.symbol_yahoo(k.ticker, k.rynek), z_historia=True)
        except Exception as e:  # noqa: BLE001
            bledy.append(f"kontekst {k.ticker}: {e}")
            d = {"sektor": "", "branza": "", "data_wynikow": "", "finanse": {}, "wyniki_przeszle": []}
        dane_kontekstu[klucz] = d
        powod = bramka_wiadomosci(k, d["wyniki_przeszle"], wiadomosci_8k.get(klucz, []))
        powod = powod or flagi_nozy(k, d["finanse"], progi)
        if powod and not plynny(k.fakty, k.waluta, progi):
            continue  # próba progu płynności: odrzucone w cieniu nie idą do raportu
        if powod:
            odrzucone.append({"ticker": k.ticker, "rynek": k.rynek, "powod": powod,
                              "zmiana_1s": k.fakty["zmiana_1s"], "zmiana_20s": k.fakty["zmiana_20s"]})

    wybrani, cien_plynnosci = [], []
    for k in kandydaci.values():
        if not k.sygnaly:
            continue
        if "C" in k.sygnaly and w_cieniu_plynnosci(k.fakty, k.rynek, progi):
            # próba A/B progu płynności: liczone jak kandydat, ale poza raportem
            ustal_poziom(k, progi)
            policz_widelki(k)
            wielkosc_pozycji(k, cfg["kapital"], kursy[k.waluta])
            if k.poziom == "kup" and k.pozycja and not k.pozycja["oplacalny"]:
                k.poziom = "obserwuj"
            cien_plynnosci.append(k)
            continue
        if not plynny(k.fakty, k.waluta, progi) and "D" not in k.sygnaly:
            continue
        ustal_poziom(k, progi)
        policz_widelki(k)
        wielkosc_pozycji(k, cfg["kapital"], kursy[k.waluta], k.ticker in cale_akcje)
        if k.poziom == "kup" and k.pozycja and not k.pozycja["oplacalny"]:
            k.poziom = "obserwuj"
            k.powody.append("po kosztach i podatku zysk przy celu poniżej progu: nieopłacalne")
        wybrani.append(k)
    # Kontekst: branża i data wyników (tylko dla kandydatów i otwartych pozycji)
    otwarte = kontekst.otwarte_pozycje(KATALOG / "data" / "dziennik.csv")
    branze_pozycji = []
    for t, w in otwarte.items():
        sym = ceny.symbol_yahoo(*_ticker_rynek(w))
        try:
            branze_pozycji.append((t, kontekst.dane_spolki(sym)["branza"]))
        except Exception as e:  # noqa: BLE001
            bledy.append(f"kontekst pozycji {t}: {e}")
    for k in wybrani:
        try:
            d = dane_kontekstu.get((k.ticker, k.rynek)) or kontekst.dane_spolki(ceny.symbol_yahoo(k.ticker, k.rynek))
            k.sektor, k.branza, k.data_wynikow = d["sektor"], d["branza"], d["data_wynikow"]
        except Exception as e:  # noqa: BLE001
            bledy.append(f"kontekst {k.ticker}: {e}")
        o = kontekst.ostrzezenie_wyniki(k.data_wynikow, dzis)
        if o:
            k.ostrzezenia.append(o)
    kup = [(k.ticker, k.branza) for k in wybrani if k.poziom == "kup"]
    for t, o in kontekst.ostrzezenia_koncentracji(kup, branze_pozycji).items():
        next(k for k in wybrani if k.ticker == t).ostrzezenia.append(o)

    wybrani.sort(key=lambda k: (POZIOMY.index(k.poziom), -len(k.sygnaly), k.fakty["zmiana_20s"]))

    # Wezwania na GPW (data/wezwania.csv prowadzi poranny raport) jako parking dla wolnej gotówki PLN
    oceny_wezwan = []
    lista_wezwan = wezwania.aktywne(wezwania.wczytaj(KATALOG / "data" / "wezwania.csv"), dzis)
    if lista_wezwan:
        from .rotacja import gotowka_z_dziennika
        plik = KATALOG / "data" / "dziennik.csv"
        wiersze = list(csv.DictReader(plik.open(encoding="utf-8"))) if plik.exists() else []
        gotowka_pln = gotowka_z_dziennika(wiersze).get("PLN", 0.0)
        brakujace = [(w["ticker"].upper(), "GPW") for w in lista_wezwan if (w["ticker"].upper(), "GPW") not in podsum]
        dociagniete, b = ceny.pobierz(brakujace) if brakujace else ({}, [])
        bledy += b
        for w in lista_wezwan:
            f = podsum.get((w["ticker"].upper(), "GPW")) or dociagniete.get((w["ticker"].upper(), "GPW"))
            if not f:
                bledy.append(f"wezwanie {w['ticker']}: brak notowań")
                continue
            try:
                oceny_wezwan.append(wezwania.ocen_wezwanie(w, f["kurs"], f.get("obrot_20s", 0), dzis, gotowka_pln,
                                                           cfg["kapital"].get("podatek_belki", 0.19)))
            except (KeyError, ValueError) as e:
                bledy.append(f"wezwanie {w.get('ticker')}: {e}")

    # Złoto i Bitcoin: sam trend, bez sygnału. Dodatek, więc jego błąd nie może zablokować raportu.
    try:
        inne, b = inne_aktywa.pobierz()
        bledy += b
    except Exception as e:  # noqa: BLE001
        inne = []
        bledy.append(f"inne aktywa: {e}")

    wynik = {
        "data": dzis.isoformat(),
        "wersja_regul": WERSJA_REGUL,
        "wygenerowano": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rynek": {f"{t}": f for (t, _), f in rynek.items()},
        "usdpln": round(usdpln, 4),
        "kursy_walut": {f"{w}PLN": round(v, 4) for w, v in kursy.items() if w != "PLN"},
        "aktualnosc": aktualnosc,
        "tapniecie_rynku": tapniecie_rynku(rynek.get(("SPY", "USA")), rynek.get(("^VIX", "USA")), progi),
        "tapniecia_sesyjne": tapniecia,
        "inne_aktywa": inne,
        "odrzucone_przeceny": odrzucone,
        "radar": radar(kandydaci.values(), progi),
        "cien_plynnosci": [asdict(k) for k in cien_plynnosci],
        "zamrozone": zamrozone,
        "wezwania": oceny_wezwan,
        "statystyki": {"uniwersum": len(uniwersum), "z_notowaniami": len(podsum),
                        "wg_rynku": {r: {"uniwersum": sum(x == r for _, x in uniwersum),
                                         "z_notowaniami": sum(x == r for _, x in podsum),
                                         "kandydaci": sum(k.rynek == r for k in wybrani)}
                                     for r in ceny.WALUTA_RYNKU},
                        "kandydaci": len(wybrani),
                        "wg_poziomu": {p: sum(k.poziom == p for k in wybrani) for p in POZIOMY}},
        "kandydaci": [asdict(k) for k in wybrani],
        "otwarte_pozycje": list(otwarte.values()),
        "sledzone": [{**w, "fakty": podsum.get(_ticker_rynek(w), {})}
                     for w in kontekst.sledzone(KATALOG / "data" / "dziennik.csv").values()],
        "bledy": bledy[:200],
        "liczba_bledow": len(bledy),
    }
    out = KATALOG / "data"
    (out / "daily").mkdir(parents=True, exist_ok=True)
    tekst = json.dumps(wynik, ensure_ascii=False, indent=1)
    (out / "daily" / f"{dzis.isoformat()}.json").write_text(tekst)
    (out / "latest.json").write_text(tekst)
    log.info("Kandydaci: %s; błędy: %d", wynik["statystyki"]["wg_poziomu"], len(bledy))

    # Rotacja kapitału w cieniu: wirtualne portfele z rotacją i bez (data/rotacja/cien.json).
    # Błąd tu nie może zablokować danych dziennych; poranny raport tego pliku nie czyta.
    try:
        r = rotacja.ustawienia(cfg)
        sesja = max((f["data_notowania"] for f in podsum.values()), default=dzis.isoformat())
        rotacja.krok_cienia(out / "rotacja" / "cien.json", sesja, {t: f for (t, _), f in podsum.items()},
                            {k.ticker: k.flagi for k in kandydaci.values() if k.flagi},
                            wynik["kandydaci"], wynik["sledzone"],
                            list(kontekst.wiersze_dziennika(out / "dziennik.csv")), cfg["kapital"], kursy, r)
    except Exception as e:  # noqa: BLE001
        log.warning("Rotacja w cieniu: %s", e)
    return wynik


if __name__ == "__main__":
    main()
    sys.exit(0)
