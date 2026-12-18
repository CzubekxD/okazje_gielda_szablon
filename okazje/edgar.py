"""SEC EDGAR: zakupy insiderów (Form 4), czerwone flagi (NT 10-Q/10-K, 8-K pkt 4.02) i raporty 8-K
dla bramki wiadomości.

SEC wymaga nagłówka User-Agent z nazwą i kontaktem: ustaw zmienną SEC_USER_AGENT,
np. "okazje-gieldowe twoj@email.pl" (w swojej kopii zawsze własny e-mail). Limit: 10 zapytań/s, tu celowo wolniej.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

import requests

log = logging.getLogger(__name__)
PRZERWA_S = 0.15
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIWUM_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
CEO_CFO = re.compile(r"\b(CEO|CFO|Chief Executive|Chief Financial|President)\b", re.I)


class Edgar:
    def __init__(self, cache_path: Path, user_agent: str | None = None):
        ua = user_agent or os.environ.get("SEC_USER_AGENT", "")
        if not ua:
            raise RuntimeError("Brak SEC_USER_AGENT (nazwa i e-mail kontaktowy wymagane przez SEC)")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": ua, "Accept-Encoding": "gzip, deflate"})
        self.cache_path = cache_path
        self.cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}

    def _get(self, url: str) -> requests.Response:
        time.sleep(PRZERWA_S)
        r = self.s.get(url, timeout=30)
        r.raise_for_status()
        return r

    def mapa_cik(self) -> dict[str, int]:
        dane = self._get(TICKERS_URL).json()
        return {v["ticker"].upper().replace(".", "-"): int(v["cik_str"]) for v in dane.values()}

    def zgloszenia(self, cik: int) -> list[dict]:
        rec = self._get(SUBMISSIONS_URL.format(cik=cik)).json()["filings"]["recent"]
        n = len(rec["form"])
        return [
            {
                "form": rec["form"][i],
                "data": rec["filingDate"][i],
                "acc": rec["accessionNumber"][i],
                "doc": rec["primaryDocument"][i],
                "items": rec.get("items", [""] * n)[i],
            }
            for i in range(n)
        ]

    def form4(self, cik: int, z: dict) -> list[dict]:
        if z["acc"] in self.cache:
            return self.cache[z["acc"]]
        doc = z["doc"].split("/")[-1]  # bez katalogu xsl (wersja HTML)
        url = ARCHIWUM_URL.format(cik=cik, acc=z["acc"].replace("-", ""), doc=doc)
        try:
            transakcje = parsuj_form4(self._get(url).text)
        except Exception as e:  # noqa: BLE001
            log.warning("Form 4 %s: %s", url, e)
            transakcje = []
        for t in transakcje:
            t["data_zgloszenia"] = z["data"]
            t["link"] = url
        self.cache[z["acc"]] = transakcje
        return transakcje

    def zapisz_cache(self, max_wpisow: int = 20000) -> None:
        if len(self.cache) > max_wpisow:
            self.cache = dict(list(self.cache.items())[-max_wpisow:])
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache))

    def analizuj(self, cik: int, dzis: date, okno_insider: int, okno_flag: int) -> dict:
        zgl = self.zgloszenia(cik)
        od_ins = (dzis - timedelta(days=okno_insider)).isoformat()
        od_flag = (dzis - timedelta(days=okno_flag)).isoformat()
        zakupy, flagi, wiadomosci = [], [], []
        for z in zgl:
            if z["form"] == "4" and z["data"] >= od_ins:
                zakupy += [t for t in self.form4(cik, z) if t["kod"] == "P" and not t["plan_10b5_1"]]
            if z["data"] >= od_flag:
                if z["form"] in ("NT 10-Q", "NT 10-K"):
                    flagi.append({"flaga": f"opóźniony raport ({z['form']})", "data": z["data"]})
                if z["form"] == "8-K":
                    wiadomosci.append({"data": z["data"], "items": z["items"] or ""})
                if z["form"] == "8-K" and "4.02" in (z["items"] or ""):
                    flagi.append({"flaga": "8-K pkt 4.02: wcześniejsze sprawozdania nie są wiarygodne", "data": z["data"]})
        return {"zakupy": zakupy, "flagi": flagi, "wiadomosci_8k": wiadomosci}


def _txt(el, sciezka: str) -> str:
    x = el.find(sciezka)
    return (x.text or "").strip() if x is not None and x.text else ""


def parsuj_form4(xml: str) -> list[dict]:
    """Zwraca transakcje akcjami (non-derivative) z dokumentu Form 4."""
    root = ET.fromstring(xml.encode() if isinstance(xml, str) else xml)
    wlasciciele = []
    for ro in root.findall("reportingOwner"):
        rel = ro.find("reportingOwnerRelationship")
        tytul = _txt(rel, "officerTitle") if rel is not None else ""
        wlasciciele.append({
            "osoba": _txt(ro, "reportingOwnerId/rptOwnerName"),
            "funkcja": tytul or ("Director" if rel is not None and _txt(rel, "isDirector") in ("1", "true") else "Other"),
            "ceo_cfo": bool(CEO_CFO.search(tytul)),
        })
    plan = _txt(root, "aff10b5One") in ("1", "true")
    wynik = []
    for tr in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        try:
            akcje = float(_txt(tr, "transactionAmounts/transactionShares/value") or 0)
            cena = float(_txt(tr, "transactionAmounts/transactionPricePerShare/value") or 0)
        except ValueError:
            continue
        # wspólne zgłoszenie kilku właścicieli = jedna transakcja; bierzemy pierwszego
        w = dict(wlasciciele[0]) if wlasciciele else {"osoba": "?", "funkcja": "?", "ceo_cfo": False}
        w["ceo_cfo"] = any(x["ceo_cfo"] for x in wlasciciele)
        wynik.append({
            **w,
            "data_transakcji": _txt(tr, "transactionDate/value"),
            "kod": _txt(tr, "transactionCoding/transactionCode"),
            "akcje": akcje,
            "cena": cena,
            "wartosc_usd": round(akcje * cena, 2),
            "plan_10b5_1": plan,
        })
    return wynik
