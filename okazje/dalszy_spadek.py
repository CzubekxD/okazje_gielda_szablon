"""Dalszy spadek: przecena (typ C), która po sygnale spadła o kolejne 10%, i kondycja takiej spółki.

Decyzja Matiego (31.12.2026): spółka, która odbiła, idzie do archiwum; ta, która spada dalej mimo dobrej
kondycji, zostaje w obserwowanych. Drugi zakup liczymy tylko na próbę (wirtualne 50 zł), osobno dla spółek
w dobrej i słabej kondycji, bo próba na historii nie pokazała pewnej różnicy między nimi.

Przebieg: czeka -> odbila (doszła do celu) | wygasl (20 sesji bez celu i bez spadku) | spada_dalej -> zakonczony
(wirtualny zakup zamknięty celem, stopem, czasem albo wiadomością).
"""
from __future__ import annotations

import logging

import pandas as pd

from .proba import widelki_v2
from .warianty import HORYZONT_NOWA, ZAMKNIETE, transakcja

log = logging.getLogger(__name__)

PROG = -0.10             # zamknięcie wobec ceny wejścia z pierwszego sygnału
OKNO_SESJI = 20          # tyle sesji po sygnale czekamy na odbicie albo dalszy spadek
MAKS_SPADEK_ZYSKU = 0.25  # zysk niższy o więcej niż 25% rok do roku = kondycja się pogarsza
KONDYCJE = ("dobra", "slaba", "brak_danych")


def ocen_kondycje(f: dict | None) -> dict:
    """{'ocena': dobra | slaba | brak_danych, 'powody': [...]} z danych finanse_spolki.

    Dobra: zysk z 12 miesięcy na plusie, gotówka z działalności na plusie, zysk nie spadł o ponad 25% rok do roku.
    U banków i ubezpieczycieli (`finansowa`) gotówka z działalności nic nie mówi, więc jej nie sprawdzamy.
    Brak gotówki z działalności albo zysku sprzed roku nie psuje oceny, tylko trafia do powodów.
    """
    f = f or {}
    zysk, poprzedni, gotowka = f.get("zysk_12m"), f.get("zysk_rok_wczesniej"), f.get("gotowka_12m")
    if zysk is None:
        return {"ocena": "brak_danych", "powody": ["brak danych o zysku"]}
    zle, braki = [], []
    if zysk <= 0:
        zle.append("strata netto z 12 miesięcy")
    elif poprzedni is None:
        braki.append("brak zysku sprzed roku do porównania")
    elif zysk < (1 - MAKS_SPADEK_ZYSKU) * poprzedni:
        zle.append(f"zysk niższy o {(1 - zysk / poprzedni) * 100:.0f}% niż rok wcześniej")
    if f.get("finansowa"):
        pass
    elif gotowka is None:
        braki.append("brak danych o gotówce z działalności")
    elif gotowka <= 0:
        zle.append("działalność zużywa gotówkę")
    return {"ocena": "slaba" if zle else "dobra", "powody": zle + braki}


def finanse_spolki(symbol: str) -> dict:
    """Zysk netto i gotówka z działalności z 12 miesięcy oraz zysk z wcześniejszego roku (sprawozdania z Yahoo)."""
    import yfinance as yf

    t = yf.Ticker(symbol)

    def wiersz(tabela: str, nazwy: tuple[str, ...]) -> pd.Series:
        """Wartości od najnowszej; pusta seria, gdy Yahoo nie ma tabeli."""
        try:
            df = getattr(t, tabela)
            for n in nazwy:
                if df is not None and n in df.index:
                    s = df.loc[n].dropna()
                    s.index = pd.DatetimeIndex(s.index)
                    return s.sort_index(ascending=False)
        except Exception as e:  # noqa: BLE001
            log.info("%s %s: %s", tabela, symbol, e)
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))

    zysk = ("Net Income Common Stockholders", "Net Income")
    ttm, roczne = wiersz("ttm_income_stmt", zysk), wiersz("income_stmt", zysk)
    ostatni = max((s for s in (ttm, roczne) if len(s)), key=lambda s: s.index[0], default=None)
    if ostatni is None:
        return {}
    dzien = ostatni.index[0]
    # rok do porównania musi się kończyć co najmniej pół roku wcześniej, inaczej to prawie te same 12 miesięcy
    starsze = roczne[roczne.index <= dzien - pd.Timedelta(days=180)]
    got = [s for s in (wiersz("ttm_cashflow", ("Operating Cash Flow",)), wiersz("cashflow", ("Operating Cash Flow",)))
           if len(s)]
    # Yahoo nie podaje EBITDA bankom i ubezpieczycielom
    finansowa = wiersz("income_stmt", ("EBITDA", "Normalized EBITDA")).empty and not roczne.empty
    return {"zysk_12m": float(ostatni.iloc[0]), "finansowa": finansowa, "dane_do": str(dzien.date()),
            "zysk_rok_wczesniej": float(starsze.iloc[0]) if len(starsze) else None,
            "gotowka_12m": float(max(got, key=lambda s: s.index[0]).iloc[0]) if got else None}


def ocen_dalszy_spadek(s: dict, cena: pd.DataFrame | None, bench: pd.DataFrame, daty_wynikow: list[str]) -> dict | None:
    """Stan przeceny po sygnale i wirtualny drugi zakup. None, gdy to nie przecena albo brak danych."""
    f = s.get("fakty") or {}
    if "C" not in (s.get("typy") or []) or cena is None or cena.empty or not f.get("kurs") or not f.get("atr14"):
        return None
    i_wej = int((cena.index <= pd.Timestamp(s["data_notowania"])).sum())
    if i_wej >= len(cena):
        return {"status": "czeka"}
    wejscie = float(cena["Open"].iloc[i_wej])
    z1, z20 = f.get("zmiana_1s", 0.0), f.get("zmiana_20s", 0.0)
    rodzaj = f.get("rodzaj_przeceny") or ("1s" if z1 <= -0.10 and z1 <= z20 else "20s")
    przed = f["kurs"] / (1 + (z1 if rodzaj == "1s" else z20))
    w = pd.Series({"Close": f["kurs"], "z1": z1, "z20": z20, "atr20": f.get("atr20") or f["atr14"]})
    cel, _ = widelki_v2(w, rodzaj, wejscie)

    okno = cena.iloc[i_wej:i_wej + OKNO_SESJI]
    for j, (dzien, r) in enumerate(okno.iterrows()):
        if r["High"] >= cel:
            return {"status": "odbila", "data": str(dzien.date())}
        if r["Close"] <= wejscie * (1 + PROG):
            break
    else:
        return {"status": "wygasl" if len(okno) >= OKNO_SESJI else "czeka"}

    i = i_wej + j
    kurs = float(cena["Close"].iloc[i])
    prev = cena["Close"].shift(1)
    zakres = pd.concat([cena["High"] - cena["Low"], (cena["High"] - prev).abs(), (cena["Low"] - prev).abs()], axis=1).max(axis=1)
    # notowania w ewaluacji zaczynają się krótko przed sygnałem: brakujące sesje zastępuje ATR z dnia sygnału
    ostatnie = list(zakres.iloc[max(i_wej, i - 19):i + 1])
    atr = (sum(ostatnie) + w["atr20"] * (20 - len(ostatnie))) / 20
    spadek = pd.Series({"Close": kurs, "z1": kurs / przed - 1, "z20": kurs / przed - 1, "atr20": atr})
    wynik = {"status": "spada_dalej", "data": str(okno.index[j].date()), "kurs": round(kurs, 4),
             "od_sygnalu": kurs / wejscie - 1,
             "wiadomosc_po_sygnale": next((d for d in sorted(daty_wynikow)
                                           if s["data_notowania"][:10] < d <= str(okno.index[j].date())), None)}
    if i + 1 >= len(cena):
        cel2, stop2 = widelki_v2(spadek, "1s", kurs)  # zakup dopiero jutro: poziomy od ostatniego kursu
        wynik["proba"] = {"wyjscie": "w_toku", "data_wejscia": None, "cel": round(cel2, 4), "stop": round(stop2, 4)}
        return wynik
    cel2, stop2 = widelki_v2(spadek, "1s", float(cena["Open"].iloc[i + 1]))
    wynik["proba"] = transakcja(cena, i + 1, cel2, stop2, HORYZONT_NOWA, bench, daty_wynikow)
    if wynik["proba"]["wyjscie"] in ZAMKNIETE:
        wynik["status"] = "zakonczony"
    return wynik


def _grupa(wyniki: list[dict]) -> dict:
    proby = [w["dalszy_spadek"]["proba"] for w in wyniki]
    prz = [p["przewaga"] for p in proby if p["wyjscie"] in ZAMKNIETE and p.get("przewaga") is not None]
    return {"sygnalow": len(wyniki), "tickery": [w["ticker"] for w in wyniki], "zamknietych": len(prz),
            "srednia_przewaga": sum(prz) / len(prz) if prz else None, "lepszych_od_spy": sum(x > 0 for x in prz),
            "wyjscia": {k: sum(p["wyjscie"] == k for p in proby) for k in ZAMKNIETE}}


def podsumuj(wyniki: list[dict]) -> dict:
    """Lista dla porannego raportu (obserwowane) i wynik próby osobno dla każdej kondycji."""
    spadly = [w for w in wyniki if "proba" in (w.get("dalszy_spadek") or {})]

    def kond(w: dict) -> str:
        return (w["dalszy_spadek"].get("kondycja") or {}).get("ocena", "brak_danych")

    obserwowane = [{"ticker": w["ticker"], "rynek": w["rynek"], "waluta": w["waluta"], "data_sygnalu": w["data"],
                    **{k: w["dalszy_spadek"].get(k) for k in ("data", "kurs", "od_sygnalu", "wiadomosc_po_sygnale",
                                                              "kondycja", "proba")}}
                   for w in spadly if w["dalszy_spadek"]["status"] == "spada_dalej" and kond(w) != "slaba"]
    return {"obserwowane": obserwowane, "proba": {k: _grupa([w for w in spadly if kond(w) == k]) for k in KONDYCJE},
            "uwaga": "drugi zakup tylko na próbę; zwroty przed kosztami"}
