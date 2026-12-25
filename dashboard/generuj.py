"""Generuje dashboard portfela (index.html) z data/dziennik.csv i data/latest.json.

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
import csv, json, re, sys, html
from pathlib import Path

import zakladka_ewaluacji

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
                    szacunek=szac, wyjscie=poziom(r["uwagi"], "wyjście"),
                    cel=poziom(r["uwagi"], "cel"))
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


def zl(x, znak=False):
    s = f"{abs(x):,.2f}".replace(",", " ").replace(".", ",") + " zł"
    if znak:
        return ("+" if x > 0 else "−" if x < 0 else "") + s
    return ("−" if x < 0 else "") + s


def usd(x, znak=False, waluta="USD"):
    s = f"{abs(x):,.2f}".replace(",", " ").replace(".", ",") + f" {waluta}"
    if znak:
        return ("+" if x > 0.005 else "−" if x < -0.005 else "") + s
    return ("−" if x < 0 else "") + s


def pr(x):
    return ("+" if x > 0 else "−" if x < 0 else "") + f"{abs(x)*100:.1f}".replace(".", ",") + "%"


def pkt(x):
    return f"{abs(x)*100:.1f}".replace(".", ",") + " pkt proc."


def c(x, d=2):
    return "—" if x is None else f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


e = html.escape
# nagłówek: wynik całego portfela systemu (otwarte + zamknięte + gotówka) względem wpłaconego kapitału
wynik_calosc_usd = system_usd - kapital_usd
stan = "plus" if wynik_calosc_usd > 0.005 else "minus" if wynik_calosc_usd < -0.005 else "zero"
tytul = {"plus": "Portfel na plusie", "minus": "Portfel na minusie", "zero": "Portfel na zero"}[stan]


def pasek(p):
    lo, hi = p["wyjscie"], p["cel"]
    if lo is None or hi is None or hi <= lo:
        return ""
    def pos(v):
        return max(0, min(100, (v - lo) / (hi - lo) * 100))
    k = p["kurs"] if p["kurs"] is not None else p["cena"]
    return f"""<div class="bar" role="img" aria-label="Kurs {c(k)} między wyjściem {c(lo)} a celem {c(hi)}">
<div class="track"><span class="buy" style="left:{pos(p['cena']):.1f}%"></span><span class="now" style="left:{pos(k):.1f}%"></span></div>
<div class="ends"><span>wyjście {c(lo)}</span><span>zakup {c(p['cena'])}</span><span>cel {c(hi)}</span></div></div>"""


def karta(p):
    w = "plus" if p["wynik_pln"] > 0.005 else "minus" if p["wynik_pln"] < -0.005 else "zero"
    szt = c(p["sztuk"], 4) + (" (szacunek z 50 zł)" if p["szacunek"] else "")
    z1 = "" if p["zmiana_1s"] is None else f" · ostatnia sesja {pr(p['zmiana_1s'])}"
    etf = "" if p["etf_proc"] is None else (
        f"<br>ETF S&amp;P 500 w tym czasie {pr(p['etf_proc'])} · "
        f"{'lepiej' if p['wynik_proc'] > p['etf_proc'] else 'gorzej'} od ETF o {pkt(p['wynik_proc'] - p['etf_proc'])}")
    ostrz = ""
    k = p["kurs"]
    if k is not None and p["wyjscie"] is not None and k <= p["wyjscie"]:
        ostrz = '<p class="alert">Kurs na lub poniżej poziomu wyjścia. Rozważ sprzedaż zgodnie z planem.</p>'
    elif k is not None and p["cel"] is not None and k >= p["cel"]:
        ostrz = '<p class="alert ok">Cel osiągnięty. Rozważ realizację zysku.</p>'
    return f"""<article class="pos {w}">
<header><h3>{e(p['ticker'])}</h3><strong><span>{usd(p['wynik_wal'], True, e(p['waluta']))}</span><span>{pr(p['wynik_proc'])}</span></strong></header>
<p class="meta">Kurs {c(k)} {e(p['waluta'])} z {e(p['data_kursu'] or 'brak danych')}{z1}<br>
Kupione {e(p['data'])} po {c(p['cena'])} {e(p['waluta'])} · {szt} szt. · wartość {usd(p['wartosc_wal'], waluta=e(p['waluta']))} ({zl(p['wartosc_pln'])}) · wynik {zl(p['wynik_pln'], True)}{etf}</p>
{pasek(p)}{ostrz}</article>"""


poz_html = "".join(karta(p) for p in pozycje) or '<p class="empty">Brak otwartych pozycji. Dopisz potwierdzone kupno do dziennika.</p>'
zam_html = ""
if zamkniete:
    wiersze = "".join(
        f"<tr><td>{e(z['ticker'])}</td><td>{e(z['data'])} → {e(z['data_sprzedazy'])}</td>"
        f"<td>{c(z['cena'])} → {c(z['cena_sprzedazy'])}</td><td class='{'plus' if z['wynik_pln']>0 else 'minus'}'>{zl(z['wynik_pln'], True)} ({pr(z['cena_sprzedazy']/z['cena']-1)})</td>"
        f"<td>{'—' if z.get('etf_proc') is None else pr(z['etf_proc'])}</td></tr>"
        for z in zamkniete)
    zam_html = f"""<section><h2>Zamknięte pozycje</h2><table class="stack"><thead><tr><th>Walor</th><th>Daty</th><th>Cena</th><th>Wynik</th><th>ETF S&amp;P 500 w tym czasie</th></tr></thead><tbody>{wiersze}</tbody></table></section>"""

got_html = "".join(f"<li><span>{e(w)}</span><b>{c(v)} {e(w)}</b></li>" for w, v in sorted(gotowka.items()))
mx = max([abs(h["wynik"]) for h in hist] + [0.01])
hist_html = "".join(
    f"<li><span>{e(h['data'])}</span><i class='{'plus' if h['wynik']>=0 else 'minus'}' style='width:{abs(h['wynik'])/mx*100:.1f}%'></i><b>{zl(h['wynik'], True)} · {pr(h.get('proc', 0))}{'' if h.get('system_proc') is None else ' · całość ' + pr(h['system_proc']) + ' vs ETF ' + pr(h['etf_proc'])}</b></li>"
    for h in hist[-30:])

szac_uwaga = ""
if any(p["szacunek"] for p in pozycje):
    szac_uwaga = '<p class="note">Liczba sztuk części pozycji jest szacowana z 50 zł na pomysł. Wpisz dokładną liczbę z XTB do kolumny „sztuk” w dzienniku, a wynik będzie dokładny.</p>'

plik_ew = repo / "data/ewaluacja.json"
try:
    ewaluacja = json.load(open(plik_ew, encoding="utf-8")) if plik_ew.exists() else None
except ValueError:
    ewaluacja = None
ew_html, ew_css, ew_js = zakladka_ewaluacji.zakladka(ewaluacja), zakladka_ewaluacji.CSS, zakladka_ewaluacji.JS

strona = f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mój portfel</title>
<meta name="claude:search" content="Dashboard małego portfela akcji: otwarte pozycje z kursem z ostatniej sesji, wynik w złotych i procentach, wolna gotówka i łączny wynik na plus lub minus. Każda pozycja ma pasek między poziomem wyjścia a celem. Odświeżany raz dziennie.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600&family=Space+Grotesk:wght@500;700&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#07130d);--ink:light-dark(#0b0b10,#e8f3ec);--mut:light-dark(#5b5f66,#9fb3a7);--line:light-dark(#e3e6e8,#1d3328);--up:light-dark(#00a862,#2bd48a);--dn:light-dark(#d4372c,#ff6b5e);--mist:light-dark(#eafaf2,#0d2419);--rose:light-dark(#fdecea,#2a1210)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip}}
h1,h2,h3,.big{{font-family:"Space Grotesk",Inter,sans-serif;font-weight:500;line-height:1.05;margin:0}}
.wrap{{max-width:1040px;margin:0 auto;padding:0 18px}}
.hero{{color:#fff;padding:36px 0 30px}}.hero.plus,.hero.zero{{background:#00a862}}.hero.minus{{background:#c3322a}}
.hero h1{{font-size:clamp(32px,6vw,52px)}}.hero .big{{font-size:clamp(44px,10vw,88px);font-weight:700;margin:14px 0 4px}}
.big{{display:flex;flex-wrap:wrap;gap:0 .6em}}.pos strong{{display:flex;gap:0 .6em;flex-wrap:wrap}}.hero p{{margin:0;opacity:.92}}.hero p.stale{{background:#000a;padding:8px 10px;border-radius:8px;font-weight:600;opacity:1;margin-bottom:8px}}.hero p.etf{{font-weight:600;opacity:1;margin-bottom:6px}}
.figs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:0;border-bottom:1px solid var(--line)}}
.figs div{{padding:18px 18px 18px 0}}.figs span{{display:block;color:var(--mut);font-size:14px}}.figs b{{font:500 26px "Space Grotesk",sans-serif}}
section{{padding:28px 0 8px}}h2{{font-size:26px;margin-bottom:14px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}}
.pos{{border:1px solid var(--line);border-radius:10px;padding:18px}}
.pos header{{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap}}
.pos h3{{font-size:30px}}.pos strong{{font:700 24px "Space Grotesk",sans-serif}}.pos strong small{{font-size:16px;font-weight:500}}
.plus strong,td.plus{{color:var(--up)}}.minus strong,td.minus{{color:var(--dn)}}
.meta{{color:var(--mut);font-size:14px;margin:6px 0 14px}}
.track{{position:relative;height:10px;border-radius:5px;background:linear-gradient(90deg,var(--dn),#e6b800 45%,var(--up))}}
.track span{{position:absolute;top:50%;transform:translate(-50%,-50%);border-radius:50%}}
.track .buy{{width:4px;height:20px;border-radius:2px;background:var(--ink);opacity:.5}}
.track .now{{width:20px;height:20px;background:var(--bg);border:4px solid var(--ink)}}
.ends{{display:flex;justify-content:space-between;font-size:13px;color:var(--mut);margin-top:8px;gap:8px}}
.alert{{margin:12px 0 0;padding:10px 12px;border-radius:8px;background:var(--rose);font-weight:600}}.alert.ok{{background:var(--mist)}}
ul{{list-style:none;padding:0;margin:0}}
.cash li{{display:flex;justify-content:space-between;padding:10px 0;border-bottom:1px solid var(--line)}}
.hist li{{display:grid;grid-template-columns:7em minmax(0,1fr) 15em;align-items:center;gap:10px;padding:5px 0;font-size:14px}}
.hist i{{display:block;height:12px;border-radius:3px;min-width:2px}}.hist i.plus{{background:var(--up)}}.hist i.minus{{background:var(--dn)}}.hist b{{text-align:right;font-weight:600}}
table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line)}}
.note,.empty,footer{{color:var(--mut);font-size:14px}}footer{{padding:24px 0 40px}}
.two{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:0 40px}}
@media(max-width:600px){{table{{font-size:13px}}.stack thead{{display:none}}.stack tr{{display:grid;padding-block:10px}}.stack td{{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}}.stack td::before{{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;white-space:normal}}.stack td:empty{{display:none}}}}
{ew_css}</style><script>new MutationObserver(()=>{{for(const c of document.querySelectorAll('.stack td:not([data-l])')){{let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}}}).observe(document,{{childList:true,subtree:true}})</script></head><body>
<div class="hero {stan}"><div class="wrap">
<h1>{tytul}</h1>
<div class="big"><span>{usd(wynik_calosc_usd, True)}</span><span>{pr(system_proc)}</span></div>
<p class="etf">Cały kapitał systemu ({usd(kapital_usd)} razem z gotówką): system {usd(wynik_calosc_usd, True)} ({pr(system_proc)}), ETF S&amp;P 500 (SPY) kupiony od razu {usd(etf_usd, True)} ({pr(etf_proc)}). System {'wygrywa z ETF' if roznica > 0.0005 else 'przegrywa z ETF' if roznica < -0.0005 else 'remisuje z ETF'}{'.' if abs(roznica) <= 0.0005 else ' o ' + pkt(roznica)}</p>
{'' if not nieaktualne else '<p class="stale">Uwaga: kursy nieaktualne (' + ', '.join(e(p['ticker']) + ' z ' + e(p['data_kursu'] or 'brak') for p in nieaktualne) + ', oczekiwana sesja ' + oczek + '). Wynik i porównanie z ETF są dziś niewiarygodne. Sprawdź w XTB.</p>'}
<p>Wynik na akcjach: {zl(total, True)} (otwarte {zl(niezreal, True)}, zamknięte {zl(zreal, True)}). Kursy z sesji {e(latest['data'])}.</p>
</div></div>
<div class="wrap"><nav class="tabs" role="tablist" aria-label="Widok">
<button role="tab" data-tab="tab-portfel" aria-selected="true">Portfel</button>
<button role="tab" data-tab="tab-ewaluacja" aria-selected="false">System vs ETF</button></nav></div>
<div class="wrap" id="tab-portfel" role="tabpanel">
<div class="figs">
<div><span>Wszystko razem</span><b>{zl(razem)}</b></div>
<div><span>W akcjach</span><b>{usd(wart_usd)}</b></div>
<div><span>Gdyby cały kapitał od razu w ETF S&amp;P 500</span><b>{usd(etf_wart_usd)}</b></div>
<div><span>System dziś (akcje + gotówka)</span><b>{usd(system_usd)}</b></div>
<div><span>Wolna gotówka</span><b>{zl(got_pln)}</b></div>
<div><span>Zainwestowane</span><b>{zl(koszt)}</b></div>
<div><span>Podatek do zapłaty (sprzedane w {rok})</span><b>{zl(belka_zreal)}</b></div>
<div><span>Podatek teoretyczny (gdyby sprzedać wszystko dziś)</span><b>{zl(belka)}</b></div>
</div>
<section><h2>Otwarte pozycje</h2><div class="grid">{poz_html}</div>{szac_uwaga}</section>
{zam_html}
<div class="two">
<section><h2>Gotówka</h2><ul class="cash">{got_html}</ul><p class="note">USD przeliczone po {c(usdpln, 4)} zł.</p></section>
<section><h2>Wynik dzień po dniu</h2><ul class="hist">{hist_html}</ul></section>
</div>
<footer>Wynik liczony tylko z akcji z dziennika (bez ETF i gotówki), po kursie zamknięcia, więc w trakcie sesji różni się od XTB. Do portfela wchodzi tylko potwierdzony zakup z dziennika i zostaje do sprzedaży. Kurs sprawdzany raz dziennie po sesji. Wynik bez prowizji i kosztu przewalutowania 0,5%. Porównanie z ETF: cały kapitał przeznaczony na system, razem z wolną gotówką, liczymy tak, jakby w dniu wpłaty od razu poszedł w ETF na S&amp;P 500 (SPY), i porównujemy z prawdziwym portfelem (akcje + gotówka). Kapitał startowy liczymy od pierwszego dnia dziennika, a każda kolejna wpłata (wiersz „wplata”) trafia do ETF-u w swoim dniu, jak przy regularnym dokładaniu do ETF-u akumulującego. SPY wypłaca dywidendy, więc ETF akumulujący byłby o ok. 1% rocznie lepszy. Kursy SPY z porannych danych. Na kartach pozycji: ta sama pozycja kontra SPY w tym samym czasie. Wszystko w USD po bieżącym kursie USD/PLN. Podatek Belki to szacunek: 19% od łącznego zysku w złotych w tym roku (zamknięte w {rok} plus otwarte), straty pomniejszają podstawę. Rozliczasz go sam w PIT-38 na podstawie PIT-8C z XTB, po kursach NBP z dnia przed transakcją.</footer>
</div>
<div class="wrap ew" id="tab-ewaluacja" role="tabpanel" hidden>{ew_html}</div>
<script>{ew_js}</script></body></html>"""
(out / "index.html").write_text(strona, encoding="utf-8")
print(f"razem {razem:.2f} zł, wynik {total:+.2f} zł, pozycji {len(pozycje)}")
