"""Generuje dashboard portfela (index.html) z data/dziennik.csv i data/latest.json.

Tu są tylko obliczenia. Wygląd, filtry i wykresy są w szablon.html obok: skrypt wstawia do niego
dane jako JSON, a rysuje je przeglądarka.

Użycie: python3 generuj.py <katalog_repo> <katalog_wyjścia>
W katalogu wyjścia trzyma też historia.json (dzienny zapis wartości portfela).

Zasady:
- pozycja wchodzi tylko po wierszu akcja=kupno (potwierdzony zakup),
- wychodzi po wierszu akcja=sprzedaz (wynik trafia do zrealizowanego); sprzedaz z liczbą sztuk
  zamyka tylko część, a kolejne kupno tego samego tickera dokłada transzę (suma sztuk, średnia cena),
- gotówka = ostatni wiersz akcja=gotowka dla danej waluty,
- brak liczby sztuk -> szacunek: 50 zł / (cena zakupu * kurs USD/PLN), oznaczony jako szacunek.
- porównanie z ETF: CAŁY kapitał systemu (pozycje + wolna gotówka) "wirtualnie" idzie w ETF S&P 500 (SPY)
  w dniu wpłaty. Wpłaty = wiersze akcja=wplata (data, kwota w kolumnie cena, waluta); bez nich przyjmujemy
  jedną wpłatę z dnia pierwszego wpisu w dzienniku = koszt otwartych pozycji + gotówka − zrealizowany wynik.
  Na kartach pozycji zostaje porównanie pojedynczej pozycji z SPY w tym samym czasie.
  Kurs SPY z dnia zakupu bierzemy z data/daily/*.json (rynek.SPY), bieżący z latest.json.
"""
import csv, json, re, sys
from pathlib import Path

repo, out = Path(sys.argv[1]), Path(sys.argv[2])
dziennik = list(csv.DictReader(open(repo / "data/dziennik.csv", encoding="utf-8")))
latest = json.load(open(repo / "data/latest.json", encoding="utf-8"))
usdpln = latest.get("usdpln") or 4.0
KWOTA_DOMYSLNA_PLN = 50.0


def num(s):
    try:
        return float(str(s).replace(",", "."))
    except (TypeError, ValueError):
        return None


def poziom(uwagi, slowo):
    m = re.search(slowo + r"\D{0,4}(\d+(?:[.,]\d+)?)", uwagi or "")
    return num(m.group(1)) if m else None


def fx(waluta):
    if waluta in ("PLN", "USD"):
        return 1.0 if waluta == "PLN" else usdpln
    return (latest.get("kursy_walut") or {}).get(f"{waluta}PLN") or usdpln


# kursy SPY (ETF S&P 500) z dziennych zrzutów: data_notowania -> kurs
spy_hist = {}
for f in sorted((repo / "data/daily").glob("*.json")):
    try:
        s_ = json.load(open(f, encoding="utf-8")).get("rynek", {}).get("SPY") or {}
    except (ValueError, OSError):
        continue
    if s_.get("kurs") and s_.get("data_notowania"):
        spy_hist.setdefault(s_["data_notowania"], s_["kurs"])
spy_now_d = (latest.get("rynek", {}).get("SPY") or {})
spy_now = spy_now_d.get("kurs")
if spy_now and spy_now_d.get("data_notowania"):
    spy_hist.setdefault(spy_now_d["data_notowania"], spy_now)


def spy_na(data):
    """Kurs SPY z dnia `data` albo z pierwszej sesji po nim; None, gdy brak."""
    for d in sorted(spy_hist):
        if d >= str(data):
            return spy_hist[d]
    return spy_now


# ceny z porannych danych
ceny = {}
for grupa in ("sledzone", "kandydaci"):
    for w in latest.get(grupa, []):
        f = w.get("fakty") or {}
        if f.get("kurs") is not None and w["ticker"] not in ceny:
            ceny[w["ticker"]] = (f["kurs"], f.get("data_notowania"), f.get("zmiana_1s"))

otwarte, zamkniete, gotowka, wplaty = {}, [], {}, []
for r in dziennik:
    a, t = r["akcja"].strip(), r["ticker"].strip()
    if a == "kupno":
        cena = num(r["cena"])
        szt = num(r["sztuk"])
        szac = szt is None
        if szac:
            szt = KWOTA_DOMYSLNA_PLN / (cena * fx(r["waluta"]))
        nowa = dict(ticker=t, waluta=r["waluta"], data=r["data"], cena=cena, sztuk=szt,
                    szacunek=szac, wyjscie=poziom(r["uwagi"], "wyjście") or poziom(r["uwagi"], r"\bSL"),
                    cel=poziom(r["uwagi"], "cel") or poziom(r["uwagi"], r"\bTP"))
        stara = otwarte.get(t)
        if stara and not stara["szacunek"]:
            # dokupienie: sztuki się sumują, cena się uśrednia, data od pierwszej transzy
            razem = stara["sztuk"] + szt
            nowa.update(data=stara["data"], sztuk=razem, szacunek=szac,
                        cena=(stara["cena"] * stara["sztuk"] + cena * szt) / razem,
                        wyjscie=nowa["wyjscie"] or stara["wyjscie"], cel=nowa["cel"] or stara["cel"])
        # stara pozycja bez sztuk (szacunek) to wpis wstępny: nowy wiersz kupno ją zastępuje
        otwarte[t] = nowa
    elif a in ("sprzedaz", "sprzedaż") and t in otwarte:
        p = otwarte[t]
        sprzedane = num(r["sztuk"])
        if sprzedane is None or sprzedane >= p["sztuk"] - 1e-9:
            sprzedane = p["sztuk"]
            otwarte.pop(t)
        else:
            p["sztuk"] -= sprzedane  # częściowa sprzedaż: średnia cena bez zmian
        cs = num(r["cena"])
        sb, ss = spy_na(p["data"]), spy_na(r["data"])
        zamkniete.append(dict(p, sztuk=sprzedane, cena_sprzedazy=cs, data_sprzedazy=r["data"],
                              wynik_pln=(cs - p["cena"]) * sprzedane * fx(p["waluta"]),
                              etf_proc=(ss / sb - 1) if sb and ss else None))
    elif a in ("wplata", "wpłata"):
        kw = num(r["cena"]) or 0.0
        wplaty.append((r["data"], kw * fx(r["waluta"])))
        gotowka[r["waluta"]] = gotowka.get(r["waluta"], 0.0) + kw  # wpłata zwiększa gotówkę do następnego wiersza gotowka
    elif a == "gotowka":
        gotowka[r["waluta"]] = num(r["cena"]) or 0.0

pozycje = []
for p in otwarte.values():
    kurs, dn, z1 = ceny.get(p["ticker"], (None, None, None))
    p["kurs"], p["data_kursu"], p["zmiana_1s"] = kurs, dn, z1
    k = kurs if kurs is not None else p["cena"]
    p["koszt_pln"] = p["cena"] * p["sztuk"] * fx(p["waluta"])
    p["wartosc_pln"] = k * p["sztuk"] * fx(p["waluta"])
    p["wynik_pln"] = p["wartosc_pln"] - p["koszt_pln"]
    p["wynik_wal"] = (k - p["cena"]) * p["sztuk"]
    p["wartosc_wal"] = k * p["sztuk"]
    p["wynik_proc"] = k / p["cena"] - 1
    sb = spy_na(p["data"])
    p["etf_proc"] = (spy_now / sb - 1) if sb and spy_now else None
    pozycje.append(p)

got_pln = sum(v * fx(w) for w, v in gotowka.items())
wart_poz = sum(p["wartosc_pln"] for p in pozycje)
niezreal = sum(p["wynik_pln"] for p in pozycje)
zreal = sum(z["wynik_pln"] for z in zamkniete)
koszt = sum(p["koszt_pln"] for p in pozycje)
total = niezreal + zreal
rok = latest["data"][:4]
zreal_rok = sum(z["wynik_pln"] for z in zamkniete if str(z["data_sprzedazy"]).startswith(rok))
belka = 0.19 * max(0.0, niezreal + zreal_rok)
belka_zreal = 0.19 * max(0.0, zreal_rok)
# wszystko w USD: pozycje w innych walutach po dzisiejszym kursie
wynik_usd = niezreal / usdpln
koszt_usd = koszt / usdpln
proc_usd = wynik_usd / koszt_usd if koszt_usd else 0.0
wart_usd = wart_poz / usdpln
razem = wart_poz + got_pln
# kontrola świeżości: kurs starszy niż dzień zakupu albo starszy niż ostatnia sesja = nieaktualny
from datetime import date, timedelta
def ostatnia_sesja(d):
    d = date.fromisoformat(d) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()
oczek = ostatnia_sesja(latest["data"])
nieaktualne = [p for p in pozycje if not p["data_kursu"] or p["data_kursu"] < oczek or p["data_kursu"] < p["data"]]
# Porównanie z ETF: cały kapitał systemu (z gotówką) w SPY od dnia wpłaty, wszystko w USD
# kapitał startowy = to, co było w systemie przed pierwszą zapisaną wpłatą (dzień pierwszego wpisu)
if dziennik:
    start = koszt + got_pln - zreal - sum(k for _, k in wplaty)
    if start > 0.01:
        wplaty.insert(0, (min(r["data"] for r in dziennik), start))
kapital_pln = sum(k for _, k in wplaty)
kapital_usd = kapital_pln / usdpln
system_usd = razem / usdpln
system_proc = system_usd / kapital_usd - 1 if kapital_usd else 0.0
etf_wart_usd = sum(k / usdpln * (spy_now / spy_na(d) if spy_now and spy_na(d) else 1.0) for d, k in wplaty)
etf_usd = etf_wart_usd - kapital_usd
etf_proc = etf_wart_usd / kapital_usd - 1 if kapital_usd else 0.0
roznica = system_proc - etf_proc

# historia
hist_plik = out / "historia.json"
hist = json.load(open(hist_plik)) if hist_plik.exists() else []
hist = [h for h in hist if h["data"] != latest["data"]]
hist.append(dict(data=latest["data"], razem=round(razem, 2), wynik=round(total, 2), proc=round(proc_usd, 5),
                 system_proc=round(system_proc, 5), etf_proc=round(etf_proc, 5)))
hist.sort(key=lambda h: h["data"])
json.dump(hist, open(hist_plik, "w"), ensure_ascii=False, indent=1)


# dane dla strony: tylko to, co szablon pokazuje
plik_ew = repo / "data/ewaluacja.json"
try:
    ew = json.load(open(plik_ew, encoding="utf-8")) if plik_ew.exists() else None
except ValueError:
    ew = None


def wybierz(d, *pola):
    return {k: d.get(k) for k in pola}


def etykiety(sygnaly):
    """Trójka (etykieta w kolumnie Poziom, czy do archiwum, data powrotu) dla każdego sygnału. Samo przejście reguł to nie rada, żeby kupować.

    Werdykt (akcja=werdykt w dzienniku) należy do ostatniego sygnału waloru sprzed jego daty, a liczy się
    najnowszy. NIE KUPUJ wygrywa zawsze. Sygnał z poziomem kup dostaje „kup” dopiero po werdykcie KUP i tylko
    dopóki jest w dzisiejszym raporcie. Do archiwum idzie to, czego nie ma w portfelu i czego już nie bierzemy
    pod uwagę: odradzone albo nieobecne w dzisiejszym raporcie. Wyjątek: przecena, która po sygnale spadła o kolejne
    10%, zostaje w tabeli jako „spada_dalej”, a przy słabej kondycji spółki trafia do archiwum. Poziom z reguł zostaje bez zmian, bo na nim liczy się ewaluacja.

    W tabeli zostaje tylko to, do czego wracamy. Werdykt NIE KUPUJ z „powrót RRRR-MM-DD” w uwagach trzyma spółkę
    w tabeli jako „czekamy”, a od tego dnia jako „do_sprawdzenia”, dopóki nie ma nowszego werdyktu. Same zakupy
    insiderów (typ B) nigdy nie dają kupna, więc idą do archiwum; gdy taka spółka spełni regułę przeceny, wraca sama,
    bo dla sygnału z dzisiejszego raportu liczy się dzisiejszy poziom, a nie ten z pierwszego dnia.
    """
    klucze = [(s["ticker"], s["rynek"]) for s in sygnaly]

    def ostatni(klucz, do="9999"):
        pasuje = [i for i, s in enumerate(sygnaly) if klucze[i] == klucz and s["data"] <= do]
        return max(pasuje, key=lambda i: sygnaly[i]["data"], default=None)

    werdykty = {}
    for r in sorted((r for r in dziennik if r["akcja"].strip() == "werdykt"), key=lambda r: r["data"]):
        w = re.match(r"\s*(NIE KUPUJ|KUP|TRZYMAJ)\b", r["uwagi"] or "", re.I)
        if w:
            werdykty[ostatni((r["ticker"].strip(), r["rynek"].strip()), r["data"])] = (
                w.group(1).upper(), r["data"], (re.findall(r"powrót (\d{4}-\d\d-\d\d)", r["uwagi"]) or [None])[-1])
    aktywne = {(k["ticker"], k.get("rynek")): k for k in latest.get("kandydaci") or []}

    def aktualny(i):
        return klucze[i] in aktywne and ostatni(klucze[i]) == i

    def w_portfelu(i):
        return sygnaly[i]["ticker"] in otwarte and ostatni(klucze[i]) == i

    def etykieta(i, s):
        w, data_w, powrot = werdykty.get(i, (None, "", None))
        dzis = aktywne[klucze[i]] if aktualny(i) else {}
        poziom = dzis.get("poziom") or s["poziom"]
        d = s.get("dalszy_spadek") or {}
        # werdykt sprzed dalszego spadku dotyczył innej ceny, więc go nie przykrywa
        if d.get("status") == "spada_dalej" and not w_portfelu(i) and not (w == "NIE KUPUJ" and data_w > d["data"]):
            return "slaba_kondycja" if (d.get("kondycja") or {}).get("ocena") == "slaba" else "spada_dalej"
        if w == "NIE KUPUJ":
            if not powrot or w_portfelu(i):
                return "nie_kupuj"
            return "czekamy" if latest["data"] < powrot else "do_sprawdzenia"
        typy = dzis.get("sygnaly") or s.get("typy") or []
        if poziom == "obserwuj" and "B" in typy and "C" not in typy:
            return "insiderzy"
        if poziom != "kup":
            return poziom
        if w == "TRZYMAJ" and w_portfelu(i):
            return "trzymaj"
        if not aktualny(i):
            return "nieaktualny"
        return "kup" if w == "KUP" else "bez_analizy"

    pary = []
    for i, s in enumerate(sygnaly):
        e = etykieta(i, s)
        archiwum = not w_portfelu(i) and e not in ("spada_dalej", "czekamy", "do_sprawdzenia") and (
            e in ("nie_kupuj", "slaba_kondycja", "insiderzy") or not aktualny(i))
        pary.append((e, archiwum, None if archiwum else werdykty.get(i, (None, "", None))[2]))
    return pary


def ewaluacja_dla_strony(ew):
    etyk = etykiety(ew.get("sygnaly") or [])
    pods = ew.get("podsumowanie") or {}
    okno = ew.get("okno_glowne", 20)
    return dict(
        wybierz(ew, "od", "kwota_na_sygnal_pln"), okna=ew.get("okna") or [5, 20, 60], okno=okno,
        data=str(ew.get("wygenerowano") or "")[:10],
        ocenionych=pods.get(f"ocenionych_{okno}", 0), min_sygnalow=pods.get("min_sygnalow", 30),
        wystarczajaco=bool(pods.get("wystarczajaco")),
        warianty=[w for w in (pods.get("warianty") or {}).values() if w],
        wersje=[dict(wersja=k, **wybierz(v, "sygnalow", "srednia_przewaga")) for k, v in (pods.get("wg_wersji") or {}).items()],
        sygnaly=[dict(wybierz(s, "ticker", "rynek", "data", "poziom", "status", "strefa_trafiona"),
                      etykieta=e, archiwum=arch, powrot=powrot, typy=s.get("typy") or [], widelki=(s.get("widelki") or {}).get("wynik"),
                      przewaga={str(n): ((s.get("okna") or {}).get(str(n)) or {}).get("przewaga")
                                for n in ew.get("okna") or [5, 20, 60]})
                 for s, (e, arch, powrot) in zip(ew.get("sygnaly") or [], etyk)],
        portfel=[dict(data=x["data"], a=x["system"] - x["wplacone"], b=x["spy"] - x["wplacone"])
                 for x in ew.get("portfel_systemu") or []],
        zakupy=[dict(data=x["data"], a=x["ty"] - x["wplacone"], b=x["spy"] - x["wplacone"])
                for x in (ew.get("decyzje") or {}).get("seria") or []],
        tapniecia=[wybierz(t, "data", "powody", "data_wplaty", "przewaga", "status") for t in ew.get("tapniecia") or []],
    )


dane = dict(
    data=latest["data"], rok=rok, usdpln=usdpln, oczekiwana_sesja=oczek,
    nieaktualne=[wybierz(p, "ticker", "data_kursu") for p in nieaktualne],
    suma=dict(razem_pln=razem, system_usd=system_usd, kapital_usd=kapital_usd, wynik_usd=system_usd - kapital_usd,
              system_proc=system_proc, etf_usd=etf_wart_usd, etf_proc=etf_proc, akcje_usd=wart_usd,
              gotowka_pln=got_pln, koszt_pln=koszt, wynik_akcji_pln=total, otwarte_pln=niezreal, zamkniete_pln=zreal,
              podatek_pln=belka_zreal, podatek_teoretyczny_pln=belka),
    gotowka=[dict(waluta=w, kwota=v) for w, v in sorted(gotowka.items())],
    pozycje=[wybierz(p, "ticker", "waluta", "data", "cena", "sztuk", "szacunek", "wyjscie", "cel", "kurs", "data_kursu",
                     "zmiana_1s", "wartosc_wal", "wartosc_pln", "wynik_wal", "wynik_pln", "wynik_proc", "etf_proc")
             for p in pozycje],
    zamkniete=[dict(wybierz(z, "ticker", "waluta", "data", "data_sprzedazy", "cena", "cena_sprzedazy", "wynik_pln", "etf_proc"),
                    wynik_proc=z["cena_sprzedazy"] / z["cena"] - 1) for z in zamkniete],
    # przed 16.12.2026 historia nie miała porównania całego kapitału z ETF
    historia=[dict(data=h["data"], a=h["system_proc"], b=h["etf_proc"]) for h in hist if h.get("system_proc") is not None],
    ewaluacja=ewaluacja_dla_strony(ew) if ew else None,
)
# "<" jako \u003c: tekst z danych nie może zamknąć znacznika <script>
wsad = json.dumps(dane, ensure_ascii=False).replace("<", "\\u003c")
szablon = (Path(__file__).resolve().parent / "szablon.html").read_text(encoding="utf-8")
(out / "index.html").write_text(szablon.replace("__DANE__", wsad), encoding="utf-8")
print(f"razem {razem:.2f} zł, wynik {total:+.2f} zł, pozycji {len(pozycje)}")
