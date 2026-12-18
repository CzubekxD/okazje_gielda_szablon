"""Warianty reguł (test A/B na wirtualnych 50 zł) i tąpnięcia rynku dla ewaluacji.

Dla każdego sygnału z przeceną (typ C) liczymy równolegle trzy warianty na tych samych cenach:
- nowa: reguły v2 (wejście po otwarciu następnej sesji, cel = niższe z 1/3 spadku i +1,5×ATR20,
  stop awaryjny −15%/−3×ATR20 maks. −25%, wyjście czasowe po 20 sesjach, wyjście po wynikach),
- stara: reguły v1 (cel = połowa spadku, ciasny stop pod dołkiem 20 sesji, do 60 sesji),
- potwierdzenie: jak nowa, ale kupno dopiero po zamknięciu nad maksimum 3 poprzednich sesji
  (najpóźniej w 10. sesji; bez potwierdzenia nie ma zakupu).
Do tego zapisujemy ścieżkę 60 sesji po sygnale, żeby później dało się policzyć inne warianty.

Tąpnięcie rynku: pierwszy dzień serii raportów z aktywną notką; wirtualne 50 zł w SPY po otwarciu
następnej sesji kontra te same 50 zł w SPY kupione w najbliższym dniu wpłaty (tak działa benchmark).
Słowniczek: CONTEXT.md (wariant, wersja reguł, tąpnięcie rynku).
"""
from __future__ import annotations

import logging
import statistics

import pandas as pd

from .proba import potwierdzenie, symuluj, widelki_v1, widelki_v2

log = logging.getLogger(__name__)

WARIANTY = [("nowa", "Nowa reguła"), ("stara", "Stara reguła"), ("potwierdzenie", "Wejście po potwierdzeniu")]
HORYZONT_NOWA = 20
HORYZONT_STARA = 60
SCIEZKA_SESJI = 60
ZAMKNIETE = ("cel", "stop", "czas", "wiadomosc")


def _d(ts) -> str:
    return str(pd.Timestamp(ts).date())


def sciezka(cena: pd.DataFrame, data_notowania: str, sesji: int = SCIEZKA_SESJI) -> list[dict]:
    """Do `sesji` dziennych świec po sesji sygnału: d, o, h, l, c."""
    po = cena[cena.index > pd.Timestamp(data_notowania)].iloc[:sesji]
    return [{"d": _d(i), "o": round(float(r["Open"]), 4), "h": round(float(r["High"]), 4),
             "l": round(float(r["Low"]), 4), "c": round(float(r["Close"]), 4)} for i, r in po.iterrows()]


def _fakty_jak_seria(f: dict) -> tuple[pd.Series, str]:
    z1, z20 = f.get("zmiana_1s", 0.0), f.get("zmiana_20s", 0.0)
    rodzaj = f.get("rodzaj_przeceny") or ("1s" if z1 <= -0.10 and z1 <= z20 else "20s")
    atr14 = f.get("atr14")
    return pd.Series({"Close": f["kurs"], "z1": z1, "z20": z20, "atr14": atr14,
                      "atr20": f.get("atr20") or atr14, "dolek20": f.get("dolek_20s", f["kurs"])}), rodzaj


def _spy_zwrot(bench: pd.DataFrame, od, do) -> float | None:
    po = bench[bench.index >= pd.Timestamp(od)]
    przed = bench[bench.index <= pd.Timestamp(do)]
    if po.empty or przed.empty:
        return None
    return float(przed["Close"].iloc[-1]) / float(po["Open"].iloc[0]) - 1


def _transakcja(cena: pd.DataFrame, i_wej: int, cel: float, stop: float, horyzont: int,
                bench: pd.DataFrame, daty_wynikow: list[str]) -> dict:
    """Jedna wirtualna transakcja od otwarcia sesji i_wej; opcjonalnie wyjście po wynikach."""
    przyszle = cena.iloc[i_wej:]
    wejscie = float(przyszle["Open"].iloc[0])
    wynik = {"data_wejscia": _d(przyszle.index[0]), "cena_wejscia": round(wejscie, 4),
             "cel": round(cel, 4), "stop": round(stop, 4)}
    # wyniki ogłoszone w trakcie (od dnia wejścia): wyjście po otwarciu pierwszej sesji po nich
    n_wiad = None
    for dw in sorted(daty_wynikow):
        if dw >= wynik["data_wejscia"]:
            n_wiad = 1 + int((przyszle.index <= pd.Timestamp(dw)).sum())
            break
    if n_wiad is not None and n_wiad <= horyzont:
        r = symuluj(przyszle, wejscie, cel, stop, n_wiad - 1) if n_wiad > 1 else {"wyjscie": "czas"}
        if r["wyjscie"] == "czas":
            r = ({"wyjscie": "wiadomosc", "sesji": n_wiad, "cena": float(przyszle["Open"].iloc[n_wiad - 1])}
                 if len(przyszle) >= n_wiad else {"wyjscie": "brak_danych"})
    else:
        r = symuluj(przyszle, wejscie, cel, stop, horyzont)
    if r["wyjscie"] == "brak_danych":
        return {**wynik, "wyjscie": "w_toku"}
    koniec = przyszle.index[r["sesji"] - 1]
    zwrot = r["cena"] / wejscie - 1
    zs = _spy_zwrot(bench, przyszle.index[0], koniec)
    return {**wynik, "wyjscie": r["wyjscie"], "sesji": r["sesji"], "data_wyjscia": _d(koniec),
            "cena_wyjscia": round(float(r["cena"]), 4), "zwrot": zwrot, "zwrot_spy": zs,
            "przewaga": None if zs is None else zwrot - zs}


def ocen_warianty(s: dict, cena: pd.DataFrame | None, bench: pd.DataFrame, daty_wynikow: list[str]) -> dict:
    """{wariant: wynik} dla sygnału z przeceną; {} dla innych typów albo bez danych."""
    f = s.get("fakty") or {}
    if "C" not in (s.get("typy") or []) or cena is None or cena.empty or not f.get("kurs") or not f.get("atr14"):
        return {}
    w, rodzaj = _fakty_jak_seria(f)
    i_sig = int((cena.index <= pd.Timestamp(s["data_notowania"])).sum()) - 1
    if i_sig + 1 >= len(cena):
        return {n: {"wyjscie": "w_toku"} for n, _ in WARIANTY}
    i_wej = i_sig + 1
    wejscie = float(cena["Open"].iloc[i_wej])
    wynik = {}
    cel, stop = widelki_v2(w, rodzaj, wejscie)
    wynik["nowa"] = _transakcja(cena, i_wej, cel, stop, HORYZONT_NOWA, bench, daty_wynikow)
    cel, stop = widelki_v1(w, rodzaj)
    wynik["stara"] = _transakcja(cena, i_wej, cel, stop, HORYZONT_STARA, bench, [])
    j = potwierdzenie(cena, i_wej)
    if j is None:
        wynik["potwierdzenie"] = {"wyjscie": "brak_wejscia" if len(cena) - i_wej >= 10 else "w_toku"}
    elif j + 1 >= len(cena):
        wynik["potwierdzenie"] = {"wyjscie": "w_toku"}
    else:
        wej2 = float(cena["Open"].iloc[j + 1])
        cel, stop = widelki_v2(w, rodzaj, wej2)
        wynik["potwierdzenie"] = _transakcja(cena, j + 1, cel, stop, HORYZONT_NOWA, bench, daty_wynikow)
    return wynik


def podsumuj_warianty(wyniki: list[dict]) -> dict:
    """Dla każdego wariantu: ile zamkniętych, w toku, bez wejścia, przewaga nad SPY, rodzaje wyjść."""
    out = {}
    for nazwa, opis in WARIANTY:
        ws = [w["warianty"][nazwa] for w in wyniki if nazwa in (w.get("warianty") or {})]
        zam = [w for w in ws if w.get("wyjscie") in ZAMKNIETE and w.get("przewaga") is not None]
        prz = [w["przewaga"] for w in zam]
        out[nazwa] = {
            "opis": opis, "zamknietych": len(zam),
            "w_toku": sum(w.get("wyjscie") == "w_toku" for w in ws),
            "bez_wejscia": sum(w.get("wyjscie") == "brak_wejscia" for w in ws),
            "srednia_przewaga": sum(prz) / len(prz) if prz else None,
            "mediana_przewagi": statistics.median(prz) if prz else None,
            "lepszych_od_spy": sum(x > 0 for x in prz),
            "sredni_zwrot": sum(w["zwrot"] for w in zam) / len(zam) if zam else None,
            "wyjscia": {k: sum(w.get("wyjscie") == k for w in zam) for k in ZAMKNIETE},
        }
    return out


# --- tąpnięcia rynku ---------------------------------------------------------------------------

def tapniecia_z_raportow(raporty: list[dict]) -> list[dict]:
    """Pierwszy dzień każdej serii raportów z aktywną notką „tąpnięcie rynku”."""
    wynik, poprzednio = [], False
    for r in sorted(raporty, key=lambda r: r.get("data", "")):
        t = r.get("tapniecie_rynku") or {}
        aktywne = bool(t.get("aktywne"))
        if aktywne and not poprzednio:
            wynik.append({"data": r["data"], "powody": t.get("powody") or []})
        poprzednio = aktywne
    return wynik


def ocen_tapniecia(tapniecia: list[dict], spy: pd.DataFrame, daty_wplat: list[str]) -> list[dict]:
    """SPY kupiony po otwarciu sesji po notce kontra SPY kupiony w najbliższym dniu wpłaty po notce."""
    out = []
    for t in tapniecia:
        po = spy[spy.index > pd.Timestamp(t["data"])]
        w = {**t, "status": "czeka", "przewaga": None}
        if po.empty:
            out.append(w)
            continue
        cena = float(po["Open"].iloc[0])
        w.update(data_kupna=_d(po.index[0]), cena_tapniecie=round(cena, 4))
        wplata = next((d for d in sorted(daty_wplat) if d > t["data"]), None)
        po_wplacie = spy[spy.index >= pd.Timestamp(wplata)] if wplata else spy.iloc[0:0]
        if wplata and not po_wplacie.empty:
            cw = float(po_wplacie["Open"].iloc[0])
            w.update(status="ocena", data_wplaty=wplata, cena_wplata=round(cw, 4), przewaga=cw / cena - 1)
        else:
            w.update(status="w_toku", przewaga=float(spy["Close"].iloc[-1]) / cena - 1)
        out.append(w)
    return out


def daty_wynikow(symbol: str) -> list[str]:
    """Daty wyników kwartalnych z Yahoo (miniony rok i najbliższe); [] gdy brak."""
    import yfinance as yf
    try:
        df = yf.Ticker(symbol).get_earnings_dates(limit=12)
        return sorted(str(d)[:10] for d in df.index)
    except Exception as e:  # noqa: BLE001
        log.info("daty wyników %s: %s", symbol, e)
        return []
