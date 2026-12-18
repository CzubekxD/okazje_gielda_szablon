"""Próbny przebieg reguł przeceny (typ C) na historii: v1 (dziś) kontra v2 (po grillingu 16–17.12.2026).

Uruchomienie: python -m okazje.proba  ->  data/proba/wynik.json + data/proba/PODSUMOWANIE.md

To NIE jest backtest do strojenia progów (ADR 0001: łatwo dopasować reguły do przeszłości).
Służy tylko do sprawdzenia, jak reguły zachowują się w praktyce: ile sygnałów na tydzień,
jak często trafiają cel, stop i wyjście czasowe, i czy coś działa wyraźnie inaczej niż zakładamy.

Uproszczenia (opisane też w podsumowaniu):
- dzisiejszy skład indeksów, więc spółki wyrzucone z indeksów po krachu nie wchodzą (zawyża wyniki),
- przewaga liczona względem SPY w USD bez przeliczania walut,
- bramka wiadomości tylko z dat wyników z Yahoo (bez 8-K z EDGAR),
- bez wyjścia na złą wiadomość w trakcie trzymania i bez czerwonych flag z EDGAR.
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import konfig

log = logging.getLogger("okazje.proba")
KATALOG = Path(__file__).resolve().parent.parent

PRZERWA = 20                 # sesje bez wyzwolenia, żeby walor dał nowy sygnał
HORYZONT_V1 = 60
HORYZONT_V2 = 20
POTWIERDZENIE_MAX = 10       # najpóźniejsza sesja, w której czekamy na potwierdzenie
# Reguły v1 sprzed 18.12.2026 na sztywno (config.yaml ma już progi v2).
PROGI_V1 = {"przecena_1_sesja": -0.12, "przecena_20_sesji": -0.25}
PLYNNOSC_V1_PLN = 100_000
INDEKSY = {"USA": ["SPY"], "GPW": ["WIG20.WA", "^WIG20", "WIG.WA", "ETFBW20TR.WA", "ETFW20L.WA", "EPOL"], "EU": ["^STOXX50E", "EXW1.DE"]}


# --- wskaźniki na całej historii (bez patrzenia w przyszłość: wartość w dniu t z danych do t) ----

def atr_seria(df: pd.DataFrame, okres: int) -> pd.Series:
    prev = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1).max(axis=1)
    return tr.rolling(okres).mean()


def przygotuj(df: pd.DataFrame, indeks: pd.Series) -> pd.DataFrame:
    """Kolumny potrzebne regułom, wyrównane do sesji waloru."""
    d = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    ind = indeks.reindex(d.index).ffill()
    d["z1"] = d["Close"].pct_change(1)
    d["z20"] = d["Close"].pct_change(20)
    d["i1"] = ind.pct_change(1)
    d["i20"] = ind.pct_change(20)
    d["atr14"] = atr_seria(d, 14)
    d["atr20"] = atr_seria(d, 20)
    d["dolek20"] = d["Low"].rolling(20).min()
    d["obrot20"] = (d["Close"] * d["Volume"]).rolling(20).mean()
    return d


# --- wyzwalacze ---------------------------------------------------------------------------

def wyzwalacz_v1(w: pd.Series, progi: dict) -> str | None:
    """Reguła dzisiejsza: surowy spadek."""
    if w["z1"] <= progi["przecena_1_sesja"]:
        return "1s"
    if w["z20"] <= progi["przecena_20_sesji"]:
        return "20s"
    return None


def wyzwalacz_v2(w: pd.Series, prog_1s: float = -0.10, prog_20s: float = -0.20) -> str | None:
    """Reguła v2: spadek ponad rynek (akcja minus indeks jej rynku)."""
    if w["z1"] - w["i1"] <= prog_1s:
        return "1s"
    if w["z20"] - w["i20"] <= prog_20s:
        return "20s"
    return None


def w_oknie_wynikow(dzien: pd.Timestamp, rodzaj: str, daty_wynikow: list[pd.Timestamp], sesje: pd.DatetimeIndex) -> bool:
    """Bramka wiadomości: wyniki w dniu spadku lub dzień przed (1s), albo w oknie 20 sesji (20s)."""
    if not daty_wynikow:
        return False
    i = sesje.get_loc(dzien)
    od = sesje[max(0, i - (1 if rodzaj == "1s" else 20))]
    return any(od.normalize() <= d.normalize() <= dzien.normalize() for d in daty_wynikow)


# --- wyjścia ------------------------------------------------------------------------------

def symuluj(przyszle: pd.DataFrame, wejscie: float, cel: float, stop: float, horyzont: int) -> dict:
    """Pierwsze zdarzenie w kolejnych sesjach od dnia wejścia (włącznie): stop, cel albo czas.

    Gdy stop i cel w tej samej sesji, liczymy stop (ostrożniej). Luka poniżej stopu: wyjście po otwarciu.
    """
    okno = przyszle.iloc[:horyzont]
    for n, (_, s) in enumerate(okno.iterrows(), start=1):
        if s["Low"] <= stop:
            return {"wyjscie": "stop", "sesji": n, "cena": min(stop, s["Open"])}
        if s["High"] >= cel:
            # także w 1. sesji: gdy otwarcie (= wejście) jest już nad celem, sprzedaż po otwarciu, nie po celu
            return {"wyjscie": "cel", "sesji": n, "cena": max(cel, s["Open"])}
    if len(okno) < horyzont:
        return {"wyjscie": "brak_danych", "sesji": len(okno), "cena": None}
    return {"wyjscie": "czas", "sesji": horyzont, "cena": float(okno["Close"].iloc[-1])}


def widelki_v1(w: pd.Series, rodzaj: str) -> tuple[float, float]:
    """Dzisiejsze widełki C (sygnaly.policz_widelki): cel = połowa spadku, ciasny stop."""
    kurs, atr = w["Close"], w["atr14"]
    spadek = w["z1"] if rodzaj == "1s" else w["z20"]
    przed = kurs / (1 + spadek)
    cel = kurs + 0.5 * (przed - kurs)
    stop = min(w["dolek20"] - 0.5 * atr, kurs - 1.5 * atr)
    return cel, stop


def widelki_v2(w: pd.Series, rodzaj: str, wejscie: float) -> tuple[float, float]:
    """v2: cel = niższe z (1/3 spadku, wejście + 1,5×ATR20); stop awaryjny = dalsze z (−15%, −3×ATR20), max −25%."""
    kurs, atr = w["Close"], w["atr20"]
    spadek = w["z1"] if rodzaj == "1s" else w["z20"]
    przed = kurs / (1 + spadek)
    tretina = kurs + (przed - kurs) / 3
    # po potwierdzeniu wejście bywa już nad 1/3 spadku; wtedy zostaje tylko cel z ATR
    cel = min(tretina, wejscie + 1.5 * atr) if tretina > wejscie else wejscie + 1.5 * atr
    stop = max(wejscie * 0.75, min(wejscie * 0.85, wejscie - 3 * atr))
    return cel, stop


def potwierdzenie(d: pd.DataFrame, i_start: int) -> int | None:
    """Indeks (w d) pierwszej sesji od i_start z zamknięciem nad maksimum 3 poprzednich sesji, najpóźniej 10. sesja."""
    for j in range(i_start, min(i_start + POTWIERDZENIE_MAX, len(d))):
        if j >= 3 and d["Close"].iloc[j] > d["High"].iloc[j - 3:j].max():
            return j
    return None


def odrobienie(przyszle: pd.DataFrame, kurs: float, przed: float) -> dict:
    """Czy w 20 / 60 sesjach kurs (maksimum) odrobił 1/4, 1/3, 1/2 spadku."""
    wynik = {}
    for n in (20, 60):
        szczyt = przyszle["High"].iloc[:n].max() if len(przyszle) >= n else None
        for nazwa, ulamek in (("1/4", 0.25), ("1/3", 1 / 3), ("1/2", 0.5)):
            wynik[f"{nazwa}_{n}"] = None if szczyt is None else bool(szczyt >= kurs + ulamek * (przed - kurs))
    return wynik


# --- przebieg -----------------------------------------------------------------------------

def _zwrot_spy(spy: pd.DataFrame, od: pd.Timestamp, do: pd.Timestamp) -> float | None:
    try:
        a = float(spy.loc[spy.index >= od, "Open"].iloc[0])
        b = float(spy.loc[spy.index <= do, "Close"].iloc[-1])
        return b / a - 1
    except IndexError:
        return None


def ocen_transakcje(nazwa: str, d: pd.DataFrame, i_wej: int, wejscie: float, cel: float, stop: float,
                    horyzont: int, spy: pd.DataFrame) -> dict:
    przyszle = d.iloc[i_wej:]
    r = symuluj(przyszle, wejscie, cel, stop, horyzont)
    if r["cena"] is None:
        return {"wariant": nazwa, "wyjscie": "brak_danych"}
    koniec = przyszle.index[r["sesji"] - 1]
    zwrot = r["cena"] / wejscie - 1
    zs = _zwrot_spy(spy, przyszle.index[0], koniec)
    return {"wariant": nazwa, "wyjscie": r["wyjscie"], "sesji": r["sesji"], "zwrot": zwrot,
            "przewaga": None if zs is None else zwrot - zs,
            "cel_proc": cel / wejscie - 1, "stop_proc": stop / wejscie - 1}


def przebieg(ramki: dict, indeksy: dict, spy: pd.DataFrame, progi: dict, plyn: dict, daty_wynikow: dict,
             od: pd.Timestamp, do: pd.Timestamp) -> list[dict]:
    """ramki = {(ticker, rynek): OHLCV}; zwraca listę sygnałów v1 i v2 z wynikami wariantów."""
    sygnaly = []
    for (t, r), df in ramki.items():
        if r not in indeksy or len(df) < 80:
            continue
        d = przygotuj(df, indeksy[r])
        sesje = d.index
        ostatni = {"v1": None, "v2": None}
        for i in range(21, len(d) - 1):
            dzien = sesje[i]
            if dzien < od or dzien > do:
                continue
            w = d.iloc[i]
            if any(math.isnan(w[k]) for k in ("z1", "z20", "i1", "i20", "atr14", "atr20", "obrot20")):
                continue
            for wersja in ("v1", "v2"):
                prog_plyn = plyn[wersja][r]
                rodzaj = None
                if w["obrot20"] >= prog_plyn:
                    rodzaj = wyzwalacz_v1(w, progi) if wersja == "v1" else wyzwalacz_v2(w)
                if rodzaj is None:
                    continue
                poprzedni, ostatni[wersja] = ostatni[wersja], i
                if poprzedni is not None and i - poprzedni - 1 < PRZERWA:
                    continue  # ten sam sygnał trwa
                s = {"ticker": t, "rynek": r, "data": str(dzien.date()), "wersja": wersja, "rodzaj": rodzaj,
                     "spadek": float(w["z1"] if rodzaj == "1s" else w["z20"]),
                     "spadek_ponad_rynek": float(w["z1"] - w["i1"] if rodzaj == "1s" else w["z20"] - w["i20"])}
                if wersja == "v2":
                    if r == "USA" and w["Close"] < 5:
                        s["odrzucony"] = "cena < 5 USD"
                    elif w_oknie_wynikow(dzien, rodzaj, daty_wynikow.get((t, r), []), sesje):
                        s["odrzucony"] = "bramka wiadomości: wyniki"
                przyszle = d.iloc[i + 1:]
                if przyszle.empty:
                    continue
                wejscie = float(przyszle["Open"].iloc[0])
                przed = w["Close"] / (1 + s["spadek"])
                s["odrobienie"] = odrobienie(przyszle, w["Close"], przed)
                wyniki = []
                if wersja == "v1":
                    cel, stop = widelki_v1(w, rodzaj)
                    wyniki.append(ocen_transakcje("stara", d, i + 1, wejscie, cel, stop, HORYZONT_V1, spy))
                elif "odrzucony" in s:
                    # dla porównania: co dałaby nowa reguła bez bramki
                    cel, stop = widelki_v2(w, rodzaj, wejscie)
                    wyniki.append(ocen_transakcje("odrzucone_przez_bramke", d, i + 1, wejscie, cel, stop, HORYZONT_V2, spy))
                else:
                    cel, stop = widelki_v2(w, rodzaj, wejscie)
                    wyniki.append(ocen_transakcje("nowa", d, i + 1, wejscie, cel, stop, HORYZONT_V2, spy))
                    j = potwierdzenie(d, i + 1)
                    if j is None:
                        wyniki.append({"wariant": "potwierdzenie", "wyjscie": "brak_potwierdzenia"})
                    elif j + 1 < len(d):
                        # kupno po otwarciu sesji po zamknięciu potwierdzającym
                        wej2 = float(d["Open"].iloc[j + 1])
                        cel2, stop2 = widelki_v2(w, rodzaj, wej2)
                        wyniki.append(ocen_transakcje("potwierdzenie", d, j + 1, wej2, cel2, stop2, HORYZONT_V2, spy))
                s["warianty"] = wyniki
                sygnaly.append(s)
    return sygnaly


def _srednia(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def _mediana(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return round(xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2, 4)


def podsumuj(sygnaly: list[dict], tygodni: float) -> dict:
    wynik = {"tygodni": round(tygodni, 1), "wersje": {}, "warianty": {}, "odrobienie_v2": {}, "odrzucone_v2": {}}
    for wersja in ("v1", "v2"):
        ss = [s for s in sygnaly if s["wersja"] == wersja]
        przyjete = [s for s in ss if "odrzucony" not in s]
        wynik["wersje"][wersja] = {
            "sygnalow": len(przyjete), "na_tydzien": round(len(przyjete) / tygodni, 2) if tygodni else None,
            "wg_rynku": {r: sum(s["rynek"] == r for s in przyjete) for r in ("USA", "GPW", "EU")},
            "wg_rodzaju": {k: sum(s["rodzaj"] == k for s in przyjete) for k in ("1s", "20s")},
        }
    for s in sygnaly:
        if "odrzucony" in s:
            wynik["odrzucone_v2"][s["odrzucony"]] = wynik["odrzucone_v2"].get(s["odrzucony"], 0) + 1
    grupy = defaultdict(list)
    for s in sygnaly:
        for w in s.get("warianty", []):
            grupy[(w["wariant"], "razem")].append(w)
            grupy[(w["wariant"], s["rynek"])].append(w)
            grupy[(w["wariant"], s["rodzaj"])].append(w)
    for (wariant, przekroj), ws in sorted(grupy.items()):
        pelne = [w for w in ws if "zwrot" in w]
        wynik["warianty"].setdefault(wariant, {})[przekroj] = {
            "transakcji": len(pelne),
            "bez_wejscia": sum(w["wyjscie"] == "brak_potwierdzenia" for w in ws),
            "sredni_zwrot": _srednia([w["zwrot"] for w in pelne]),
            "mediana_zwrotu": _mediana([w["zwrot"] for w in pelne]),
            "srednia_przewaga": _srednia([w["przewaga"] for w in pelne]),
            "mediana_przewagi": _mediana([w["przewaga"] for w in pelne]),
            "trafien_proc": _srednia([1.0 if w["zwrot"] > 0 else 0.0 for w in pelne]),
            "wygrywa_z_spy_proc": _srednia([1.0 if (w["przewaga"] or 0) > 0 else 0.0 for w in pelne]),
            "wyjscia": {k: sum(w["wyjscie"] == k for w in pelne) for k in ("cel", "stop", "czas")},
            "srednio_sesji": _srednia([w["sesji"] for w in pelne]),
            "sredni_cel_proc": _srednia([w["cel_proc"] for w in pelne]),
            "sredni_stop_proc": _srednia([w["stop_proc"] for w in pelne]),
        }
    v2 = [s for s in sygnaly if s["wersja"] == "v2" and "odrzucony" not in s]
    for klucz in ("1/4_20", "1/3_20", "1/2_20", "1/4_60", "1/3_60", "1/2_60"):
        wynik["odrobienie_v2"][klucz] = _srednia(
            [1.0 if s["odrobienie"][klucz] else 0.0 for s in v2 if s["odrobienie"].get(klucz) is not None])
    return wynik


def tapniecia(spy: pd.DataFrame, vix: pd.DataFrame | None, od, do) -> dict:
    """Dni z notką „tąpnięcie rynku”: SPY ≥10% pod szczytem 52 tyg. albo VIX > 25."""
    close = spy["Close"]
    pod = close / close.rolling(252, min_periods=60).max() - 1
    v = vix["Close"].reindex(close.index).ffill() if vix is not None and not vix.empty else pd.Series(0, index=close.index)
    dni = close.index[(close.index >= od) & (close.index <= do)]
    flaga = [(pod[d] <= -0.10) or (v[d] > 25) for d in dni]
    epizody, w_epizodzie = 0, False
    for f in flaga:
        if f and not w_epizodzie:
            epizody += 1
        w_epizodzie = f
    return {"dni_sesyjnych": len(dni), "dni_z_notka": int(sum(flaga)), "epizodow": epizody}


# --- uruchomienie (sieć: Yahoo) -------------------------------------------------------------

def _pobierz_historie(symbole: list[str]) -> dict:
    import yfinance as yf
    wynik = {}
    for i in range(0, len(symbole), 100):
        paczka = symbole[i:i + 100]
        dane = yf.download(paczka, period="3y", interval="1d", group_by="ticker", auto_adjust=True,
                           progress=False, threads=True)
        for s in paczka:
            try:
                df = (dane[s] if len(paczka) > 1 else dane).dropna(subset=["Close"])
                if not df.empty:
                    wynik[s] = df
            except KeyError:
                pass
    return wynik


def _daty_wynikow(symbol: str) -> list[pd.Timestamp]:
    import yfinance as yf
    try:
        df = yf.Ticker(symbol).get_earnings_dates(limit=16)
        return [pd.Timestamp(x).tz_localize(None) if pd.Timestamp(x).tzinfo else pd.Timestamp(x) for x in df.index]
    except Exception as e:  # noqa: BLE001
        log.info("daty wyników %s: %s", symbol, e)
        return []


def main() -> dict:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from . import ceny
    from .run import zbuduj_uniwersum
    cfg = konfig.wczytaj(KATALOG)
    progi, bledy = cfg["progi"], []
    uniwersum = [(t, r) for t, r in zbuduj_uniwersum(cfg, bledy)]
    sym = {ceny.symbol_yahoo(t, r): (t, r) for t, r in uniwersum}
    zapasowe = [s for lista in INDEKSY.values() for s in lista] + ["^VIX"]
    hist = _pobierz_historie(list(sym) + zapasowe)
    indeksy, uzyte = {}, {}
    for r, kandydaci in INDEKSY.items():
        for s in kandydaci:
            if s in hist and len(hist[s]) > 300:
                indeksy[r], uzyte[r] = hist[s]["Close"], s
                break
    spy = hist["SPY"]
    ramki = {sym[s]: df for s, df in hist.items() if s in sym}
    do = spy.index[-61]          # potrzebujemy 60 sesji po sygnale
    od = spy.index[260]          # rok rozgrzewki na szczyt 52 tyg.
    progi = {**progi, **PROGI_V1}  # wyzwalacz v1; v2 ma progi w wyzwalacz_v2
    plyn = {"v1": {"USA": progi["plynnosc_min_usd"], "GPW": PLYNNOSC_V1_PLN, "EU": progi["plynnosc_min_eur"]},
            "v2": {"USA": progi["plynnosc_min_usd"], "GPW": 1_000_000, "EU": progi["plynnosc_min_eur"]}}

    # Bramka wiadomości: daty wyników tylko dla walorów, które v2 w ogóle wyzwoliły (oszczędza zapytania)
    wstepne = przebieg(ramki, indeksy, spy, progi, plyn, {}, od, do)
    do_sprawdzenia = sorted({(s["ticker"], s["rynek"]) for s in wstepne if s["wersja"] == "v2"})
    log.info("Daty wyników dla %d walorów", len(do_sprawdzenia))
    daty = {k: _daty_wynikow(ceny.symbol_yahoo(*k)) for k in do_sprawdzenia}
    bez_dat = sum(not v for v in daty.values())
    sygnaly = przebieg(ramki, indeksy, spy, progi, plyn, daty, od, do)

    tygodni = (do - od).days / 7
    wynik = {
        "wygenerowano": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "okres": {"od": str(od.date()), "do": str(do.date())},
        "uniwersum": len(uniwersum), "z_historia": len(ramki), "indeksy": uzyte,
        "walorow_bez_dat_wynikow": bez_dat, "walorow_sprawdzanych_pod_wyniki": len(do_sprawdzenia),
        "podsumowanie": podsumuj(sygnaly, tygodni),
        "tapniecia_rynku": tapniecia(spy, hist.get("^VIX"), od, do),
        "sygnaly": sygnaly,
    }
    out = KATALOG / "data" / "proba"
    out.mkdir(parents=True, exist_ok=True)
    # W repo tylko podsumowanie; pełna lista sygnałów (kilka MB) zostaje w artefakcie przebiegu Actions.
    lista = wynik.pop("sygnaly")
    (out / "wynik.json").write_text(json.dumps(wynik, ensure_ascii=False, indent=1, default=float))
    (out / "sygnaly.json").write_text(json.dumps(lista, ensure_ascii=False, default=float))
    wynik["sygnaly"] = lista
    log.info("Podsumowanie: %s", json.dumps(wynik["podsumowanie"], ensure_ascii=False, default=float)[:3000])
    return wynik


if __name__ == "__main__":
    main()
