"""Ewaluacja: czy sygnały systemu i Twoje zakupy wypadają lepiej niż ETF na S&P 500 (SPY).

Uruchomienie: python -m okazje.ewaluacja  ->  data/ewaluacja.json
Słowniczek pojęć: CONTEXT.md (sygnał, benchmark, przewaga, okno, wynik widełek, portfel systemu, decyzja).
Dlaczego tak: docs/adr/0001-etf-jako-baza-oceniamy-wszystkie-sygnaly.md.

Zasady liczenia:
- sygnał = pierwsze pojawienie się walora w raportach od dnia OD; ten sam walor w kolejnych raportach
  to ten sam sygnał, nowy powstaje dopiero po PRZERWA raportach nieobecności,
- wejście po otwarciu pierwszej sesji po notowaniu, na którym oparto sygnał,
- okna 5/20/60 sesji: zwrot do zamknięcia ostatniej sesji okna, minus zwrot SPY w walucie sygnału
  (SPY kupiony po otwarciu w dniu wejścia, sprzedany na zamknięciu w dniu końca okna),
- wynik widełek: co pierwsze w 60 sesjach, poziom wyjścia czy cel; gdy oba w tej samej sesji, liczymy
  wyjście (ostrożniej, bo z dziennych świec nie wiadomo, co było pierwsze),
- bez kosztów przewalutowania (decyzja odłożona, ADR 0001).
"""
from __future__ import annotations

import csv
import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import dalszy_spadek, sledzenie_dna, werdykty
from .sygnaly import POZIOMY
from .warianty import daty_wynikow, ocen_tapniecia, ocen_warianty, podsumuj_warianty, sciezka, tapniecia_z_raportow

log = logging.getLogger("okazje.ewaluacja")
KATALOG = Path(__file__).resolve().parent.parent

OD = "2026-12-15"        # pierwszy prawdziwy zakup; wcześniejsze raporty pomijamy
OKNA = (5, 20, 60)       # sesje
OKNO_GLOWNE = 20
PRZERWA = 20             # tyle raportów bez waloru, żeby jego powrót był nowym sygnałem
MIN_SYGNALOW = 30        # przed tym progiem liczby to szum, nie werdykt
OD_PROBY_PLYNNOSCI = "2026-12-21"  # próba A/B progu płynności GPW (1 mln zł vs 300 tys.–1 mln zł)
PROG_ZYSKU_DO_RYZYKA = 0.35  # próba w cieniu (25.12.2026): cel / odległość do wyjścia; nie wpływa na raport
OD_NOWYCH_RYNKOW = "2026-12-26"    # S&P MidCap 400 i STOXX 600 w raporcie; przeceny liczone osobno wg grupy
KWOTA_PLN = 50.0         # hipotetyczna kwota na każdy sygnał w portfelu systemu
WIDELKI_SESJI = 60


# --- sygnały -------------------------------------------------------------------------------

def sygnaly_z_raportow(raporty: list[dict], od: str = OD, przerwa: int = PRZERWA) -> list[dict]:
    """Raporty dzienne (data/daily/*.json) -> lista sygnałów, każdy z dnia pierwszego pojawienia."""
    raporty = sorted((r for r in raporty if str(r.get("data", "")) >= od), key=lambda r: r["data"])
    ostatnio: dict[tuple, int] = {}
    wynik = []
    for i, r in enumerate(raporty):
        for k in r.get("kandydaci") or []:
            klucz = (k["ticker"], k["rynek"])
            if klucz not in ostatnio or i - ostatnio[klucz] - 1 >= przerwa:
                wynik.append({
                    "ticker": k["ticker"], "rynek": k["rynek"], "waluta": k.get("waluta", "USD"),
                    "data": r["data"], "poziom": k.get("poziom", ""), "typy": k.get("sygnaly") or [],
                    "data_notowania": (k.get("fakty") or {}).get("data_notowania") or r["data"],
                    "widelki": k.get("widelki") or {},
                    "wersja_regul": k.get("wersja_regul") or r.get("wersja_regul") or "v1",
                    "fakty": k.get("fakty") or {}, "grupa": k.get("grupa") or "",
                })
            ostatnio[klucz] = i
    return wynik


# --- ceny i waluty -----------------------------------------------------------------------------

def _d(ts) -> str:
    return str(pd.Timestamp(ts).date())


def _na_dzien(seria: pd.Series | None, dzien) -> float:
    """Ostatnia znana wartość serii w dniu `dzien` (albo pierwsza, gdy seria zaczyna się później)."""
    if seria is None:
        return 1.0
    seria = seria.dropna()
    przed = seria[seria.index <= pd.Timestamp(dzien)]
    return float(przed.iloc[-1] if len(przed) else seria.iloc[0])


def benchmark_w_walucie(spy: pd.DataFrame, kurs: pd.Series | None) -> pd.DataFrame:
    """SPY (USD) przeliczony na walutę: kurs = jednostek waluty za 1 USD, dzień po dniu."""
    if kurs is None:
        return spy
    k = kurs.reindex(kurs.index.union(spy.index)).sort_index().ffill().bfill().reindex(spy.index)
    return spy[["Open", "High", "Low", "Close"]].mul(k, axis=0)


def _pln_za_jednostke(kursy: dict, waluta: str, dzien) -> float:
    """Ile złotych za 1 jednostkę waluty; kursy[w] = jednostek w za 1 USD (USD -> None)."""
    return _na_dzien(kursy.get("PLN"), dzien) / _na_dzien(kursy.get(waluta), dzien)


def _usd_za_jednostke(kursy: dict, waluta: str, dzien) -> float:
    return 1.0 / _na_dzien(kursy.get(waluta), dzien)


def _otwarcie_od(df: pd.DataFrame, dzien) -> float | None:
    """Kurs otwarcia pierwszej sesji w dniu `dzien` albo po nim."""
    po = df[df.index >= pd.Timestamp(dzien)]
    if po.empty:
        return None
    o = po["Open"].iloc[0]
    return float(o if o and not math.isnan(o) else po["Close"].iloc[0])


def _zamkniecie_do(df: pd.DataFrame, dzien) -> float | None:
    """Kurs zamknięcia ostatniej sesji w dniu `dzien` albo przed nim."""
    przed = df[df.index <= pd.Timestamp(dzien)]
    return None if przed.empty else float(przed["Close"].iloc[-1])


def _zwrot(koniec, poczatek) -> float | None:
    if koniec is None or not poczatek:
        return None
    return koniec / poczatek - 1


def _przewaga(a, b) -> float | None:
    return None if a is None or b is None else a - b


def zysk_do_ryzyka(widelki: dict | None) -> float | None:
    """Odległość do celu podzielona przez odległość do wyjścia, obie od środka strefy zakupu z raportu."""
    w = widelki or {}
    if any(w.get(k) is None for k in ("strefa_od", "strefa_do", "cel", "wyjscie_ze_strata")):
        return None
    wejscie = (w["strefa_od"] + w["strefa_do"]) / 2
    ryzyko = wejscie - w["wyjscie_ze_strata"]
    return (w["cel"] - wejscie) / ryzyko if ryzyko > 0 else None


# --- ocena jednego sygnału --------------------------------------------------------------------

def oce_sygnal(s: dict, cena: pd.DataFrame | None, bench: pd.DataFrame) -> dict:
    """Wynik sygnału: okna 5/20/60 vs benchmark (już w walucie sygnału), widełki, strefa zakupu."""
    w = {k: s[k] for k in ("ticker", "rynek", "waluta", "data", "poziom", "typy")}
    w["grupa"] = s.get("grupa", "")
    w["wersja_regul"] = s.get("wersja_regul", "v1")
    w["zysk_do_ryzyka"] = zysk_do_ryzyka(s.get("widelki"))
    w.update(status="czeka", data_wejscia=None, cena_wejscia=None,
             okna={str(n): None for n in OKNA}, widelki={"wynik": "w_toku"}, strefa_trafiona=None)
    if cena is None or cena.empty:
        w["status"] = "brak_notowan"
        return w
    po = cena[cena.index > pd.Timestamp(s["data_notowania"])]
    if po.empty:
        return w
    wejscie = _otwarcie_od(po, po.index[0])
    if not wejscie:
        return w
    w.update(status="ocena", data_wejscia=_d(po.index[0]), cena_wejscia=round(wejscie, 4))
    spy_wejscie = _otwarcie_od(bench, po.index[0])

    for n in OKNA:
        if len(po) >= n:
            dzien = po.index[n - 1]
            zwrot = _zwrot(float(po["Close"].iloc[n - 1]), wejscie)
            zwrot_spy = _zwrot(_zamkniecie_do(bench, dzien), spy_wejscie)
            w["okna"][str(n)] = {"data": _d(dzien), "zwrot": zwrot, "zwrot_spy": zwrot_spy,
                                 "przewaga": _przewaga(zwrot, zwrot_spy)}

    widelki = s.get("widelki") or {}
    wyjscie, cel = widelki.get("wyjscie_ze_strata"), widelki.get("cel")
    if wyjscie is None or cel is None:
        w["widelki"] = {"wynik": "brak"}
    else:
        okno = po.iloc[:WIDELKI_SESJI]
        for j, (dzien, r) in enumerate(okno.iterrows()):
            if r["Low"] <= wyjscie:
                w["widelki"] = {"wynik": "wyjscie", "data": _d(dzien), "sesji": j + 1,
                                "cena": float(min(r["Open"], wyjscie))}
                break
            if r["High"] >= cel:
                w["widelki"] = {"wynik": "cel", "data": _d(dzien), "sesji": j + 1,
                                "cena": float(max(r["Open"], cel))}
                break
        else:
            if len(okno) >= WIDELKI_SESJI:
                w["widelki"] = {"wynik": "nic", "data": _d(okno.index[-1]), "sesji": len(okno),
                                "cena": float(okno["Close"].iloc[-1])}

    strefa_do, waznosc = widelki.get("strefa_do"), int(widelki.get("waznosc_sesji") or 5)
    if strefa_do is not None:
        okno = po.iloc[:waznosc]
        if (okno["Low"] <= strefa_do).any():
            w["strefa_trafiona"] = True
        elif len(okno) >= waznosc:
            w["strefa_trafiona"] = False
    return w


# --- podsumowanie ----------------------------------------------------------------------------------

def podsumuj(wyniki: list[dict], min_sygnalow: int = MIN_SYGNALOW) -> dict:
    wg_poziomu = {}
    for p in POZIOMY:
        wg_poziomu[p] = {}
        for n in OKNA:
            przewagi = [w["okna"][str(n)]["przewaga"] for w in wyniki
                        if w["poziom"] == p and w["okna"].get(str(n))
                        and w["okna"][str(n)].get("przewaga") is not None]
            wg_poziomu[p][str(n)] = {
                "ocenionych": len(przewagi),
                "srednia_przewaga": sum(przewagi) / len(przewagi) if przewagi else None,
                "dodatnich": sum(x > 0 for x in przewagi),
            }
    ocenione = sum(1 for w in wyniki if (w["okna"].get(str(OKNO_GLOWNE)) or {}).get("przewaga") is not None)
    widelki = {k: 0 for k in ("cel", "wyjscie", "nic", "w_toku")}
    for w in wyniki:
        if w["widelki"]["wynik"] in widelki:
            widelki[w["widelki"]["wynik"]] += 1
    wg_wersji = {}
    for v in sorted({w.get("wersja_regul", "v1") for w in wyniki}):
        przewagi = [(w["okna"].get(str(OKNO_GLOWNE)) or {}).get("przewaga") for w in wyniki
                    if w.get("wersja_regul", "v1") == v]
        przewagi = [x for x in przewagi if x is not None]
        wg_wersji[v] = {"sygnalow": sum(w.get("wersja_regul", "v1") == v for w in wyniki),
                        "ocenionych": len(przewagi),
                        "srednia_przewaga": sum(przewagi) / len(przewagi) if przewagi else None}
    return {"sygnalow": len(wyniki), f"ocenionych_{OKNO_GLOWNE}": ocenione,
            "wystarczajaco": ocenione >= min_sygnalow, "min_sygnalow": min_sygnalow,
            "wg_poziomu": wg_poziomu, "widelki": widelki, "wg_wersji": wg_wersji,
            "warianty": podsumuj_warianty(wyniki)}


def sygnaly_cienia(raporty: list[dict], od: str = OD_PROBY_PLYNNOSCI) -> list[dict]:
    """Sygnały z próby progu płynności (pole cien_plynnosci raportów dziennych)."""
    return sygnaly_z_raportow([{**r, "kandydaci": r.get("cien_plynnosci") or []} for r in raporty], od)


def _grupa_plynnosci(wyniki: list[dict]) -> dict:
    """Krótkie podsumowanie jednej grupy próby: zwrot i przewaga w oknach 5 i 20 sesji, widełki."""
    out = {"sygnalow": len(wyniki),
           "kup": sum(w["poziom"] == "kup" for w in wyniki),
           "weszlo": sum(w["status"] == "ocena" for w in wyniki)}
    for n in (5, OKNO_GLOWNE):
        okna = [w["okna"].get(str(n)) for w in wyniki if w["okna"].get(str(n))]
        zw = [o["zwrot"] for o in okna if o.get("zwrot") is not None]
        pr = [o["przewaga"] for o in okna if o.get("przewaga") is not None]
        out[f"okno_{n}"] = {"ocenionych": len(zw),
                            "sredni_zwrot": sum(zw) / len(zw) if zw else None,
                            "srednia_przewaga": sum(pr) / len(pr) if pr else None}
    widelki = {k: 0 for k in ("cel", "wyjscie", "nic", "w_toku", "brak")}
    for w in wyniki:
        widelki[w["widelki"]["wynik"]] = widelki.get(w["widelki"]["wynik"], 0) + 1
    out["widelki"] = widelki
    return out


def proba_plynnosci(wyniki_glowne: list[dict], wyniki_cienia: list[dict], od: str = OD_PROBY_PLYNNOSCI) -> dict:
    """A = sygnały GPW powyżej progu (w raporcie), B = sygnały 300 tys.–1 mln zł (w cieniu).

    Zwroty przed kosztami; spread szacujemy na ok. 0,8% (A) i 2% (B), patrz sygnaly.szacowany_spread.
    """
    a = [w for w in wyniki_glowne if w["rynek"] == "GPW" and w["data"] >= od and "C" in (w.get("typy") or [])]
    return {"od": od, "A_prog_1mln": _grupa_plynnosci(a), "B_300tys_1mln": _grupa_plynnosci(wyniki_cienia),
            "uwaga": "zwroty przed kosztami; szacowany spread A ok. 0,8%, B ok. 2%"}


def proba_zysku_do_ryzyka(wyniki: list[dict], prog: float = PROG_ZYSKU_DO_RYZYKA) -> dict:
    """KUP z przecen v2 podzielone progiem zysku do ryzyka: co by zostało w raporcie, a co odpadło.

    Obie grupy mają te same wyjścia (wariant „nowa”), więc różnicę robi tylko wybór sygnałów.
    """
    kup = [w for w in wyniki if w.get("wersja_regul") == "v2" and w["poziom"] == "kup"
           and "C" in (w.get("typy") or []) and w.get("zysk_do_ryzyka") is not None]

    def grupa(ws: list[dict]) -> dict:
        return {"sygnalow": len(ws), "tickery": [w["ticker"] for w in ws], **podsumuj_warianty(ws)["nowa"]}

    return {"prog": prog, "zostaje": grupa([w for w in kup if w["zysk_do_ryzyka"] >= prog]),
            "odpada": grupa([w for w in kup if w["zysk_do_ryzyka"] < prog]),
            "uwaga": "tylko do porównania, raport nie stosuje progu; zwroty przed kosztami"}


def przeceny_wg_grupy(wyniki: list[dict], od: str = OD_NOWYCH_RYNKOW) -> dict:
    """Przeceny z raportu osobno dla każdej grupy walorów: czy S&P 400 i STOXX 600 dorównują S&P 500."""
    przeceny = [w for w in wyniki if w["data"] >= od and "C" in (w.get("typy") or [])]
    return {"od": od, "grupy": {g: _grupa_plynnosci([w for w in przeceny if w.get("grupa") == g])
                                for g in sorted({w.get("grupa") or "" for w in przeceny} - {""})},
            "uwaga": "zwroty przed kosztami (UK, Szwajcaria i Skandynawia mają je wyższe o 1–1,5%)"}


# --- portfel systemu: KWOTA_PLN na każdy sygnał ------------------------------------------------------

def _kalendarz(od, ramki: list[pd.DataFrame]) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex([])
    for r in ramki:
        if r is not None and not r.empty:
            idx = idx.union(r.index)
    return idx[idx >= pd.Timestamp(od)]


def _na_kalendarz(seria: pd.Series | None, dni: pd.DatetimeIndex, domyslnie: float = 1.0) -> pd.Series:
    """Seria przeniesiona na kalendarz `dni`: ostatnia znana wartość (na początku pierwsza dostępna)."""
    if seria is None:
        return pd.Series(domyslnie, index=dni)
    seria = seria.dropna()
    return seria.reindex(seria.index.union(dni)).sort_index().ffill().bfill().reindex(dni)


def _spy_wejscie(spy: pd.DataFrame, dzien) -> float:
    """Cena SPY przy wejściu: otwarcie w dniu `dzien` lub po nim, a gdy jeszcze go nie ma, ostatnie zamknięcie."""
    return _otwarcie_od(spy, dzien) or _zamkniecie_do(spy, dzien) or float(spy["Close"].iloc[0])


def portfel_systemu(pary: list[tuple[dict, dict]], ceny: dict, spy: pd.DataFrame, kursy: dict,
                    kwota: float = KWOTA_PLN) -> list[dict]:
    """Seria dzienna w złotych: ile byłoby z `kwota` na każdy sygnał vs to samo w SPY.

    Pozycja jest sprzedawana według widełek (cel/wyjście) albo po 60 sesjach; potem trzyma gotówkę.
    """
    pary = [(s, w) for s, w in pary if w["status"] == "ocena"]
    if not pary:
        return []
    spy_pln = benchmark_w_walucie(spy, kursy.get("PLN"))
    dni = _kalendarz(min(w["data_wejscia"] for _, w in pary),
                     [spy] + [ceny.get((s["ticker"], s["rynek"])) for s, _ in pary])
    usdpln = _na_kalendarz(kursy.get("PLN"), dni)
    spy_zamk = _na_kalendarz(spy_pln["Close"], dni)
    wplacone = pd.Series(0.0, index=dni)
    system = pd.Series(0.0, index=dni)
    bench = pd.Series(0.0, index=dni)
    for s, w in pary:
        wejscie = pd.Timestamp(w["data_wejscia"])
        pln = usdpln / _na_kalendarz(kursy.get(s["waluta"]), dni)  # złotych za 1 jednostkę waluty
        sztuk = kwota / (w["cena_wejscia"] * pln[pln.index >= wejscie].iloc[0])
        spy_sztuk = kwota / _spy_wejscie(spy_pln, wejscie)
        wartosc = sztuk * _na_kalendarz(ceny[(s["ticker"], s["rynek"])]["Close"], dni) * pln
        wartosc_spy = spy_sztuk * spy_zamk
        koniec = w["widelki"].get("data")
        if koniec:
            k = pd.Timestamp(koniec)
            po = dni >= k
            if po.any():
                pierwszy = dni[po][0]
                wartosc[po] = sztuk * w["widelki"]["cena"] * pln[pierwszy]
                wartosc_spy[po] = wartosc_spy[pierwszy]
        aktywne = dni >= wejscie
        system[aktywne] += wartosc[aktywne]
        bench[aktywne] += wartosc_spy[aktywne]
        wplacone[aktywne] += kwota
    return [{"data": _d(d), "wplacone": round(float(wplacone[d]), 2), "system": round(float(system[d]), 2),
             "spy": round(float(bench[d]), 2)} for d in dni]


# --- decyzje: prawdziwe zakupy z dziennika -------------------------------------------------------------

def _liczba(x) -> float | None:
    try:
        v = float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _transze(wiersze: list[dict]) -> list[dict]:
    """Kupna z liczbą sztuk jako osobne transze; sprzedaż zamyka je po kolei (FIFO)."""
    from .ceny import rynek_z_symbolu

    otwarte: list[dict] = []
    zamkniete: list[dict] = []
    for w in wiersze:
        akcja = (w.get("akcja") or "").strip().lower()
        ticker, rynek = rynek_z_symbolu((w.get("ticker") or "").strip())
        rynek = (w.get("rynek") or "").strip() or rynek
        cena, sztuk = _liczba(w.get("cena")), _liczba(w.get("sztuk"))
        if akcja == "kupno" and cena and sztuk:
            otwarte.append({"ticker": ticker, "rynek": rynek, "waluta": (w.get("waluta") or "USD").strip(),
                            "data": w["data"], "cena": cena, "sztuk": sztuk})
        elif akcja in ("sprzedaz", "sprzedaż") and cena:
            zostalo = sztuk if sztuk else math.inf
            for t in [t for t in otwarte if t["ticker"] == ticker]:
                if zostalo <= 1e-12:
                    break
                ile = min(t["sztuk"], zostalo)
                zamkniete.append(dict(t, sztuk=ile, data_sprzedazy=w["data"], cena_sprzedazy=cena))
                t["sztuk"] -= ile
                zostalo -= ile
            otwarte = [t for t in otwarte if t["sztuk"] > 1e-12]
    return zamkniete + otwarte


def decyzje(wiersze: list[dict], ceny: dict, spy: pd.DataFrame, kursy: dict) -> dict:
    """Twoje zakupy vs te same pieniądze w SPY tego samego dnia; seria w USD jak w XTB."""
    pozycje = []
    for t in _transze(wiersze):
        df = ceny.get((t["ticker"], t["rynek"]))
        zamknieta = "data_sprzedazy" in t
        spy_kupno = _spy_wejscie(spy, t["data"])
        if zamknieta:
            koniec, koniec_spy = t["cena_sprzedazy"], _zamkniecie_do(spy, t["data_sprzedazy"])
        else:
            koniec = None if df is None or df.empty else float(df["Close"].iloc[-1])
            koniec_spy = float(spy["Close"].iloc[-1])
        zwrot, zwrot_spy = _zwrot(koniec, t["cena"]), _zwrot(koniec_spy, spy_kupno)
        pozycje.append(dict(t, otwarta=not zamknieta, zwrot=zwrot, zwrot_spy=zwrot_spy,
                            przewaga=_przewaga(zwrot, zwrot_spy)))

    seria = []
    if pozycje:
        dni = _kalendarz(min(p["data"] for p in pozycje),
                         [spy] + [ceny.get((p["ticker"], p["rynek"])) for p in pozycje])
        for d in dni:
            ty = bench = wplacone = 0.0
            for p in pozycje:
                if pd.Timestamp(p["data"]) > d:
                    continue
                kwota_usd = p["cena"] * p["sztuk"] * _usd_za_jednostke(kursy, p["waluta"], p["data"])
                spy_sztuk = kwota_usd / _spy_wejscie(spy, p["data"])
                df = ceny.get((p["ticker"], p["rynek"]))
                if not p["otwarta"] and d >= pd.Timestamp(p["data_sprzedazy"]):
                    dz, kurs = pd.Timestamp(p["data_sprzedazy"]), p["cena_sprzedazy"]
                else:
                    dz = d
                    kurs = (_zamkniecie_do(df, d) if df is not None and not df.empty else None) or p["cena"]
                ty += p["sztuk"] * kurs * _usd_za_jednostke(kursy, p["waluta"], dz)
                bench += spy_sztuk * _zamkniecie_do(spy, dz)
                wplacone += kwota_usd
            seria.append({"data": _d(d), "wplacone": round(wplacone, 2), "ty": round(ty, 4),
                          "spy": round(bench, 4)})
    return {"waluta": "USD", "pozycje": pozycje, "seria": seria}


# --- uruchomienie ----------------------------------------------------------------------------------

def _zaokraglij(x):
    if hasattr(x, "item") and not isinstance(x, (list, dict, str)):  # liczby numpy/pandas -> Python
        x = x.item()
    if isinstance(x, float):
        return None if math.isnan(x) else round(x, 6)
    if isinstance(x, dict):
        return {k: _zaokraglij(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_zaokraglij(v) for v in x]
    return x


def wczytaj_raporty(katalog: Path) -> list[dict]:
    raporty = []
    for f in sorted((katalog / "data" / "daily").glob("*.json")):
        try:
            raporty.append(json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, OSError) as e:
            log.warning("%s: %s", f.name, e)
    return raporty


def dopisz_kondycje(wyniki: list[dict], poprzedni: Path, finanse, teraz: datetime) -> None:
    """Kondycja spółek, które spadły dalej: oceniana raz i przepisywana z poprzedniego pliku.

    Bez tego późniejsze wyniki kwartalne przenosiłyby spółkę między grupami próby już po fakcie.
    """
    try:
        stare = {(w["ticker"], w["rynek"], w["data"]): (w.get("dalszy_spadek") or {}).get("kondycja")
                 for w in json.loads(poprzedni.read_text(encoding="utf-8")).get("sygnaly") or []}
    except (OSError, ValueError):
        stare = {}
    for w in wyniki:
        if "proba" not in (w.get("dalszy_spadek") or {}):
            continue
        k = stare.get((w["ticker"], w["rynek"], w["data"]))
        if not k or k["ocena"] == "brak_danych":
            f = finanse(w)
            k = {**dalszy_spadek.ocen_kondycje(f), "dane_do": f.get("dane_do"), "oceniono": teraz.date().isoformat()}
        w["dalszy_spadek"]["kondycja"] = k


def main(teraz: datetime | None = None) -> dict:
    from . import ceny as modul_cen
    from . import sesje

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    teraz = teraz or datetime.now(timezone.utc)
    bledy: list[str] = []
    raporty = wczytaj_raporty(KATALOG)
    sygnaly = sygnaly_z_raportow(raporty)
    plik_dziennika = KATALOG / "data" / "dziennik.csv"
    wiersze = list(csv.DictReader(plik_dziennika.open(encoding="utf-8"))) if plik_dziennika.exists() else []
    transze = _transze(wiersze)

    cien = sygnaly_cienia(raporty)
    werd = werdykty.werdykty_z_dziennika(wiersze)
    dna = sledzenie_dna.do_sledzenia(wiersze)
    walory = ({(s["ticker"], s["rynek"]) for s in sygnaly + cien + werd + dna}
              | {(t["ticker"], t["rynek"]) for t in transze})
    daty = [s["data_notowania"] for s in sygnaly + cien + werd + dna] + [t["data"] for t in transze] or [OD]
    start = (date.fromisoformat(min(daty)[:10]) - timedelta(days=10)).isoformat()
    koniec = (teraz + timedelta(days=1)).date().isoformat()

    symbole = {modul_cen.symbol_yahoo(t, r): (t, r) for t, r in walory}
    symbole.update({"SPY": ("SPY", "USA"), "USDPLN=X": ("USDPLN", "FX")})
    # waluty Europy: Yahoo podaje dolary za jednostkę; EUR zawsze, reszta tylko gdy jest taki sygnał albo zakup
    waluty = {"EUR"} | {x["waluta"] for x in sygnaly + cien + werd + dna + transze} - {"USD", "PLN"}
    symbole.update({f"{w}USD=X": (f"{w}USD", "FX") for w in sorted(waluty)})
    ramki = modul_cen._pobierz_paczki(list(symbole), bledy, start=start, end=koniec)
    ceny = {}
    for sym, df in ramki.items():
        t, r = symbole[sym]
        df.index = pd.DatetimeIndex(df.index).tz_localize(None)
        ceny[(t, r)] = sesje.obetnij_niepelna(df, "USA" if r == "FX" else r, teraz)

    spy = ceny.pop(("SPY", "USA"), None)
    if spy is None or spy.empty:
        raise SystemExit("Brak notowań SPY: nie ma z czym porównać")
    # kursy[w] = jednostek waluty w za 1 USD
    kursy: dict[str, pd.Series | None] = {"USD": None}
    for waluta in ["PLN", *sorted(waluty)]:
        df = ceny.pop(("USDPLN" if waluta == "PLN" else f"{waluta}USD", "FX"), None)
        if df is None or df.empty:
            zapas = modul_cen.KURS_ZAPASOWY_PLN
            stale = zapas["USD"] / (1 if waluta == "PLN" else zapas[waluta])
            kursy[waluta] = pd.Series(stale, index=spy.index)
            bledy.append(f"brak kursu {waluta} za USD, przyjęto {stale:.2f}")
        else:
            kursy[waluta] = df["Close"] if waluta == "PLN" else 1 / df["Close"]

    pary = []
    for s in sygnaly:
        bench = benchmark_w_walucie(spy, kursy.get(s["waluta"]))
        pary.append((s, oce_sygnal(s, ceny.get((s["ticker"], s["rynek"])), bench)))
    # Warianty (test A/B) i ścieżka 60 sesji dla przecen; daty wyników do wyjścia na złej wiadomości
    wyniki_spolek: dict[tuple, list[str]] = {}
    for s, w in pary:
        cena = ceny.get((s["ticker"], s["rynek"]))
        if "C" not in (s.get("typy") or []) or cena is None or cena.empty:
            continue
        klucz = (s["ticker"], s["rynek"])
        if klucz not in wyniki_spolek:
            wyniki_spolek[klucz] = daty_wynikow(modul_cen.symbol_yahoo(*klucz))
        w["warianty"] = ocen_warianty(s, cena, benchmark_w_walucie(spy, kursy.get(s["waluta"])),
                                      wyniki_spolek[klucz])
        w["sciezka"] = sciezka(cena, s["data_notowania"])
        w["dalszy_spadek"] = dalszy_spadek.ocen_dalszy_spadek(s, cena, benchmark_w_walucie(spy, kursy.get(s["waluta"])),
                                                              wyniki_spolek[klucz])
    dopisz_kondycje([w for _, w in pary], KATALOG / "data" / "ewaluacja.json",
                    lambda w: dalszy_spadek.finanse_spolki(modul_cen.symbol_yahoo(w["ticker"], w["rynek"])), teraz)
    wyniki = [w for _, w in pary]
    wyniki_cienia = [oce_sygnal(s, ceny.get((s["ticker"], s["rynek"])),
                                benchmark_w_walucie(spy, kursy.get(s["waluta"]))) for s in cien]
    wyniki_werdyktow = [(v, oce_sygnal(v, ceny.get((v["ticker"], v["rynek"])),
                                       benchmark_w_walucie(spy, kursy.get(v["waluta"])))) for v in werd]
    wplaty = sorted(r.get("data", "") for r in wiersze if (r.get("akcja") or "").strip().lower() in ("wplata", "wpłata"))
    braki = sorted({w["ticker"] for w in wyniki if w["status"] == "brak_notowan"})
    if braki:
        bledy.append(f"brak notowań: {', '.join(braki)}")

    wynik = _zaokraglij({
        "wygenerowano": teraz.isoformat(timespec="seconds"),
        "od": OD, "benchmark": "SPY", "okna": list(OKNA), "okno_glowne": OKNO_GLOWNE,
        "kwota_na_sygnal_pln": KWOTA_PLN,
        "podsumowanie": podsumuj(wyniki),
        "sygnaly": wyniki,
        "portfel_systemu": portfel_systemu(pary, ceny, spy, kursy),
        "decyzje": decyzje(wiersze, ceny, spy, kursy),
        "tapniecia": ocen_tapniecia(tapniecia_z_raportow([r for r in raporty if r.get("data", "") >= OD]),
                                    spy, wplaty),
        "proba_plynnosci": proba_plynnosci(wyniki, wyniki_cienia),
        "proba_zysku_do_ryzyka": proba_zysku_do_ryzyka(wyniki),
        "przeceny_wg_grupy": przeceny_wg_grupy(wyniki),
        "dalszy_spadek": dalszy_spadek.podsumuj(wyniki),
        "werdykty": werdykty.podsumuj(wyniki_werdyktow),
        "sledzenie_dna": [sledzenie_dna.stan_dna(d, ceny.get((d["ticker"], d["rynek"]))) for d in dna],
        "bledy": bledy,
    })
    (KATALOG / "data" / "ewaluacja.json").write_text(json.dumps(wynik, ensure_ascii=False, indent=1),
                                                     encoding="utf-8")
    p = wynik["podsumowanie"]
    log.info("Ewaluacja: %d sygnałów, ocenionych w %d sesjach: %d; błędy: %d",
             p["sygnalow"], OKNO_GLOWNE, p[f"ocenionych_{OKNO_GLOWNE}"], len(bledy))
    return wynik


if __name__ == "__main__":
    main()
