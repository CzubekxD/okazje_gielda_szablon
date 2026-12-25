"""Próba reguły C v2 na nowych rynkach: S&P MidCap 400 i reszta STOXX Europe 600 kontra S&P 500.

Uruchomienie: python -m okazje.proba_rynki  ->  data/proba/rynki.json (podsumowanie) + sygnaly_rynki.csv

Te same reguły, wejścia i wyjścia co w okazje/proba.py (wariant „nowa”), z trzema różnicami:
- dłuższa historia (od 2018) i bramka wyników liczona osobno: widać sygnały przed bramką i po niej,
- wynik netto: spread szacowany z obrotu, podatek od zakupu (UK 0,5%, Irlandia 1%, Francja 0,4%,
  Hiszpania 0,2%, Włochy 0,1%) i 2 × 0,5% przewalutowania, gdy nie ma subkonta w tej walucie,
- niepewność z losowania całych miesięcy (sygnały z jednego krachu nie są niezależne).

Zastrzeżenia: dzisiejsze składy indeksów (zawyża wyniki, mocniej przy mniejszych spółkach),
bez 8-K z EDGAR i bez flag kondycji. Służy do wyboru rynków, nie do strojenia progów (ADR 0001).
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import ceny, konfig, proba
from .sygnaly import szacowany_spread

log = logging.getLogger("okazje.proba_rynki")
KATALOG = Path(__file__).resolve().parent.parent
OD = "2018-01-01"
INDEKS = {"S&P 500": "SPY", "S&P 400": "SPY", "Europa dziś": "^STOXX50E", "STOXX nowe": "^STOXX50E"}
WALUTY = {".L": "GBP", ".SW": "CHF", ".ST": "SEK", ".CO": "DKK", ".OL": "NOK"}
PODATEK_ZAKUPU = {".L": 0.005, ".IR": 0.01, ".PA": 0.004, ".MC": 0.002, ".MI": 0.001}
MIN_OBROT = 1_000_000


def sufiks(symbol: str) -> str:
    return "." + symbol.rsplit(".", 1)[1] if "." in symbol else ""


def waluta(symbol: str) -> str:
    s = sufiks(symbol)
    return "USD" if not s else WALUTY.get(s, "EUR")


def koszty(symbol: str, obrot: float, subkonta: list[str], przewalutowanie: float) -> float:
    """Ułamek wartości pozycji oddany w kosztach przy kupnie i sprzedaży."""
    fx = 0.0 if waluta(symbol) in subkonta else 2 * przewalutowanie
    return szacowany_spread(obrot, "EU") + PODATEK_ZAKUPU.get(sufiks(symbol), 0.0) + fx


def uszkodzone(df: pd.DataFrame) -> bool:
    """Skoki ×4 albo −75% w jedną sesję to zwykle błąd Yahoo (np. funty zamiast pensów)."""
    z = df["Close"].pct_change()
    return bool(((z > 3) | (z < -0.75)).any())


def sygnaly_waloru(symbol: str, df: pd.DataFrame, indeks: pd.Series, spy: pd.DataFrame) -> list[dict]:
    """Sygnały C v2 jednego waloru z wynikiem wariantu „nowa” (jak proba.przebieg, tylko szybciej)."""
    if len(df) < 80 or uszkodzone(df):
        return []
    d = proba.przygotuj(df, indeks)
    if sufiks(symbol) == ".L":
        d["obrot20"] /= 100  # Londyn notuje w pensach
    pelne = d[["z1", "z20", "i1", "i20", "atr14", "atr20", "obrot20"]].notna().all(axis=1)
    spadek = (d["z1"] - d["i1"] <= -0.10) | (d["z20"] - d["i20"] <= -0.20)
    wynik, ostatni = [], None
    for i in np.flatnonzero((pelne & spadek & (d["obrot20"] >= MIN_OBROT)).to_numpy()):
        if i < 21 or i >= len(d) - 1:
            continue
        poprzedni, ostatni = ostatni, i
        if poprzedni is not None and i - poprzedni - 1 < proba.PRZERWA:
            continue  # ten sam sygnał trwa
        w = d.iloc[i]
        wejscie = float(d["Open"].iloc[i + 1])
        if (not sufiks(symbol) and w["Close"] < 5) or not wejscie > 0:
            continue
        rodzaj = proba.wyzwalacz_v2(w)
        cel, stop = proba.widelki_v2(w, rodzaj, wejscie)
        t = proba.ocen_transakcje("nowa", d, i + 1, wejscie, cel, stop, proba.HORYZONT_V2, spy)
        if "zwrot" in t:
            wynik.append({"ticker": symbol, "dzien": d.index[i], "rodzaj": rodzaj, "obrot": float(w["obrot20"]), **t})
    return wynik


def tabela(s: pd.DataFrame, tygodni: float) -> dict:
    if s.empty:
        return {"sygnalow": 0}
    return {"sygnalow": len(s), "na_tydzien": round(len(s) / tygodni, 2),
            "sredni_brutto": round(s["zwrot"].mean(), 4), "sredni_netto": round(s["netto"].mean(), 4),
            "mediana_netto": round(s["netto"].median(), 4), "przewaga_netto_vs_spy": round(s["przewaga_netto"].mean(), 4),
            "zyskownych": round((s["netto"] > 0).mean(), 3), "stopow": round((s["wyjscie"] == "stop").mean(), 3)}


def przedzialy(s: pd.DataFrame, kolumna: str, baza: str = "S&P 500", prob: int = 4000) -> dict:
    """95% przedział średniej i różnicy wobec S&P 500; losujemy całe miesiące."""
    m = s.assign(m=s["dzien"].dt.strftime("%Y-%m")).pivot_table(
        index="m", columns="segment", values=kolumna, aggfunc=["sum", "count"]).fillna(0)
    suma, ile = m["sum"], m["count"]
    los = np.random.default_rng(1).integers(0, len(m), (prob, len(m)))
    sr = pd.DataFrame([suma.to_numpy()[i].sum(0) / np.maximum(ile.to_numpy()[i].sum(0), 1) for i in los], columns=suma.columns)
    q = lambda x: [round(float(v), 4) for v in x.quantile([0.025, 0.975])]  # noqa: E731
    return {k: {"srednia": q(sr[k]), "roznica_vs_sp500": q(sr[k] - sr[baza])} for k in sr.columns}


def _pobierz(symbole: list[str]) -> dict:
    import yfinance as yf
    wynik: dict[str, pd.DataFrame] = {}
    for _ in range(2):
        brak = [s for s in symbole if s not in wynik]
        for i in range(0, len(brak), 100):
            paczka = brak[i:i + 100]
            dane = yf.download(paczka, start=OD, interval="1d", group_by="ticker", auto_adjust=True,
                               progress=False, threads=True)
            for s in paczka:
                if s in dane.columns.get_level_values(0) and not (df := dane[s].dropna(subset=["Close"])).empty:
                    wynik[s] = df
            time.sleep(2)
    return wynik


def _daty_wynikow(symbole: list[str], podejscia: int = 6, przerwa: float = 0.5, odpoczynek: float = 90) -> dict:
    """{symbol: daty wyników}. Po serii zapytań Yahoo oddaje pustą stronę bez błędu, więc brak dat
    traktujemy jak chwilową odmowę: pytamy pojedynczo i wracamy do brakujących po przerwie."""
    import yfinance as yf
    daty: dict[str, list[pd.Timestamp]] = {}
    for podejscie in range(podejscia):
        brak = [s for s in symbole if s not in daty]
        seria = 0
        for s in brak:
            try:
                df = yf.Ticker(s).get_earnings_dates(limit=60)
            except Exception as e:  # noqa: BLE001
                log.info("daty wyników %s: %s", s, e)
                df = None
            if df is not None and len(df):
                daty[s], seria = [pd.Timestamp(str(x)[:10]) for x in df.index], 0
            else:
                seria += 1
            time.sleep(przerwa)
            if seria >= 8:  # odmowa, nie brak danych
                time.sleep(odpoczynek)
                seria = 0
        log.info("Daty wyników, podejście %d: %d z %d", podejscie + 1, len(daty), len(symbole))
        if len(daty) == len(symbole) or (podejscie and len(brak) - len([s for s in symbole if s not in daty]) == 0):
            break
        time.sleep(odpoczynek)
    return {s: daty.get(s, []) for s in symbole}


def main() -> dict:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = konfig.wczytaj(KATALOG)
    kapital = cfg["kapital"]
    sp500 = ceny.sklad_sp500()
    lista = (KATALOG / "data" / "proba" / "stoxx600_nowe.txt").read_text().splitlines()
    grupy = {"S&P 500": sp500, "S&P 400": [t for t in ceny.sklad_sp400() if t not in sp500],
             "Europa dziś": cfg["uniwersum"]["europa"], "STOXX nowe": [t for t in lista if t and t[0] != "#"]}
    hist = _pobierz(sorted({t for g in grupy.values() for t in g} | set(INDEKS.values())))
    spy = hist["SPY"]
    wiersze = [{"grupa": g, **x} for g, ts in grupy.items() for t in ts if t in hist
               for x in sygnaly_waloru(t, hist[t], hist[INDEKS[g]]["Close"], spy)]
    s = pd.DataFrame(wiersze)
    tickery = sorted(s["ticker"].unique())
    log.info("Sygnałów %d, daty wyników dla %d walorów", len(s), len(tickery))
    daty = _daty_wynikow(tickery)

    def bramka(w) -> str:
        d = daty[w["ticker"]]
        # bez dat sięgających dnia sygnału nie wiemy, czy były wyniki
        if not d or min(d) > w["dzien"] - pd.Timedelta(days=30):
            return "nieznana"
        return "odrzucony" if proba.w_oknie_wynikow(w["dzien"], w["rodzaj"], d, hist[w["ticker"]].index) else "przyjety"

    s["bramka"] = s.apply(bramka, axis=1)
    s["waluta"] = s["ticker"].map(waluta)
    s["segment"] = np.where(s["grupa"] == "STOXX nowe", np.where(s["waluta"] == "EUR", "STOXX nowe EUR", "STOXX nowe inne waluty"), s["grupa"])
    koszt = [koszty(t, o, kapital["subkonta_walutowe"], kapital["koszt_przewalutowania"]) for t, o in zip(s["ticker"], s["obrot"])]
    s["netto"], s["przewaga_netto"] = s["zwrot"] - koszt, s["przewaga"] - koszt
    tygodni = (spy.index[-1] - spy.index[21]).days / 7
    przyjete = s[s["bramka"] == "przyjety"]
    lata = {"2018-2021": ("2018", "2022"), "2022-2024": ("2022", "2025"), "2025-2026": ("2025", "2027")}
    wynik = {
        "wygenerowano": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "okres": {"od": str(spy.index[21].date()), "do": str(spy.index[-1].date()), "tygodni": round(tygodni, 1)},
        "walorow": {g: {"na_liscie": len(ts), "z_historia": sum(t in hist for t in ts)} for g, ts in grupy.items()},
        "daty_wynikow": {g: {"sprawdzonych": len(x), "bez_dat": sum(not daty[t] for t in x)}
                         for g, x in s.groupby("grupa")["ticker"].unique().items()},
        "bramka": {k: g["bramka"].value_counts().to_dict() for k, g in s.groupby("segment")},
        "przed_bramka": {k: tabela(g, tygodni) for k, g in s.groupby("segment")},
        "po_bramce": {k: tabela(g, tygodni) for k, g in przyjete.groupby("segment")},
        "odrzucone_przez_bramke": {k: tabela(g, tygodni) for k, g in s[s["bramka"] == "odrzucony"].groupby("segment")},
        "po_bramce_wg_waluty": {k: tabela(g, tygodni) for k, g in przyjete.groupby("waluta")},
        "po_bramce_wg_okresu": {n: {k: tabela(g, tygodni) for k, g in
                                    przyjete[(przyjete["dzien"] >= a) & (przyjete["dzien"] < b)].groupby("segment")}
                                for n, (a, b) in lata.items()},
        "po_bramce_bez_krachu_02_03_2020": {k: tabela(g, tygodni) for k, g in przyjete[
            ~przyjete["dzien"].dt.strftime("%Y-%m").isin(["2020-02", "2020-03"])].groupby("segment")},
        "przedzialy_netto": przedzialy(przyjete, "netto"),
        "przedzialy_przewagi": przedzialy(przyjete, "przewaga_netto"),
    }
    out = KATALOG / "data" / "proba"
    (out / "rynki.json").write_text(json.dumps(wynik, ensure_ascii=False, indent=1))
    s.to_csv(out / "sygnaly_rynki.csv", index=False)
    log.info("%s", json.dumps(wynik["po_bramce"], ensure_ascii=False))
    return wynik


if __name__ == "__main__":
    main()
