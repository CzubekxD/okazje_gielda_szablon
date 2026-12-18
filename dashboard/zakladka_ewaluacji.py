"""Zakładka „System vs ETF” dashboardu: 4 wykresy i tabela sygnałów z data/ewaluacja.json.

Wykresy w czystym SVG (bez bibliotek), kolory to dwa pierwsze sloty palety kategorycznej
z dataviz (niebieski = system/Ty, pomarańczowy = SPY), z wariantem na ciemne tło.
"""
from __future__ import annotations

import html
import json

e = html.escape
POZIOMY = [("kup", "kup"), ("obserwuj", "obserwuj"), ("obserwuj_ryzyko", "obserwuj z ryzykiem"),
           ("budzik", "budzik")]
WIDELKI = [("cel", "najpierw cel"), ("wyjscie", "najpierw wyjście"), ("nic", "nic w 60 sesjach"),
           ("w_toku", "jeszcze w toku")]

CSS = """
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin-top:18px}
.tabs button{font:600 15px Inter,system-ui,sans-serif;color:var(--mut);background:none;border:0;
 border-bottom:3px solid transparent;padding:10px 14px;cursor:pointer}
.tabs button[aria-selected=true]{color:var(--ink);border-bottom-color:var(--ink)}
.ew{--s1:light-dark(#257de0,#338ced);--s2:light-dark(#f47230,#e76624);--grid:light-dark(#eceef0,#16291f)}
.ew .banner{margin:18px 0 0;padding:12px 14px;border-radius:8px;background:var(--mist);font-weight:600}
.ew .chart{position:relative;margin:6px 0 4px}
.ew svg{width:100%;height:auto;display:block;overflow:visible}
.ew svg text{fill:var(--mut);font:12px Inter,system-ui,sans-serif}
.ew svg text.lab{fill:var(--ink);font-weight:600}
.ew .gl{stroke:var(--grid);stroke-width:1}.ew .base{stroke:var(--mut);stroke-width:1}
.ew .l1{stroke:var(--s1)}.ew .l2{stroke:var(--s2)}.ew .ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.ew .b1{fill:var(--s1)}.ew .hit{fill:transparent}.ew .hit:hover+rect,.ew g.bar:hover rect.b1{opacity:.8}
.ew .xh{stroke:var(--mut);stroke-width:1;stroke-dasharray:3 3;visibility:hidden}
.ew .tip{position:absolute;pointer-events:none;background:var(--bg);border:1px solid var(--line);border-radius:8px;
 padding:8px 10px;font-size:13px;box-shadow:0 4px 14px #0002;visibility:hidden;white-space:nowrap}
.ew .tip b{display:block;font-weight:600}.ew .tip i{display:inline-block;width:14px;height:0;border-top:2px solid;
 vertical-align:middle;margin-right:6px}
.ew .legend{display:flex;gap:16px;font-size:14px;color:var(--mut);flex-wrap:wrap}
.ew .legend i{display:inline-block;width:16px;border-top:2px solid;vertical-align:middle;margin-right:6px}
.ew details{margin:4px 0 0;font-size:14px;color:var(--mut)}.ew details table{font-size:13px}
.ew td.num,.ew th.num{text-align:right}
@media(max-width:600px){.ew .chart{overflow-x:auto}.ew .chart svg{min-width:560px}.ew .stack td.num{text-align:start}}
"""

JS = """
(()=>{const nav=document.querySelector('.tabs');if(!nav)return;
const pokaz=id=>{for(const b of nav.querySelectorAll('button')){const on=b.dataset.tab===id;
b.setAttribute('aria-selected',on);document.getElementById(b.dataset.tab).hidden=!on}
try{localStorage.setItem('zakladka',id)}catch(_){}};
nav.addEventListener('click',ev=>{const b=ev.target.closest('button');if(b)pokaz(b.dataset.tab)});
let z=null;try{z=localStorage.getItem('zakladka')}catch(_){}if(z&&document.getElementById(z))pokaz(z);
for(const box of document.querySelectorAll('.ew .chart[data-seria]')){
const d=JSON.parse(box.dataset.seria),svg=box.querySelector('svg'),xh=svg.querySelector('.xh'),tip=box.querySelector('.tip');
const ruch=ev=>{const r=svg.getBoundingClientRect(),vb=svg.viewBox.baseVal,x=(ev.clientX-r.left)*vb.width/r.width;
let i=0,best=1e9;d.x.forEach((px,k)=>{const o=Math.abs(px-x);if(o<best){best=o;i=k}});
xh.setAttribute('x1',d.x[i]);xh.setAttribute('x2',d.x[i]);xh.style.visibility='visible';
tip.replaceChildren();const t=document.createElement('b');t.textContent=d.daty[i];tip.append(t);
d.serie.forEach(s=>{const row=document.createElement('div'),k=document.createElement('i');k.style.borderColor=s.kolor;
const v=document.createElement('strong');v.textContent=s.wartosci[i]+' ';row.append(k,v,document.createTextNode(s.nazwa));tip.append(row)});
tip.style.visibility='visible';const px=d.x[i]*r.width/vb.width;tip.style.left=Math.min(px+12,r.width-tip.offsetWidth)+'px';tip.style.top='8px'};
svg.addEventListener('pointermove',ruch);svg.addEventListener('pointerleave',()=>{xh.style.visibility='hidden';tip.style.visibility='hidden'})}
})();
"""


def _l(x, d=2):
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def _pkt(x):
    if x is None:
        return "—"
    return ("+" if x > 0 else "−" if x < 0 else "") + f"{abs(x) * 100:.1f}".replace(".", ",") + " pkt"


def _pr(x):
    if x is None:
        return "—"
    return ("+" if x > 0 else "−" if x < 0 else "") + f"{abs(x) * 100:.1f}".replace(".", ",") + "%"


def wykres_linii(punkty: list[dict], serie: list[tuple[str, str, str]], jednostka: str, opis: str) -> str:
    """punkty = [{data, <klucz>: wartość}], serie = [(klucz, nazwa, klasa l1/l2)]."""
    if len(punkty) < 2:
        return '<p class="note">Za mało dni na wykres. Pojawi się po kolejnych sesjach.</p>'
    W, H, ml, mr, mt, mb = 640, 240, 52, 120, 14, 28
    wartosci = [p[k] for p in punkty for k, _, _ in serie if p.get(k) is not None]
    lo, hi = min(wartosci), max(wartosci)
    pad = (hi - lo) * 0.1 or max(abs(hi) * 0.02, 1)
    lo, hi = lo - pad, hi + pad
    n = len(punkty)
    xs = [ml + i * (W - ml - mr) / (n - 1) for i in range(n)]

    def y(v):
        return mt + (hi - v) / (hi - lo) * (H - mt - mb)

    miejsc = 0 if hi - lo > 20 else 2
    siatka = ""
    if lo < 0 < hi:
        siatka += f'<line class="base" x1="{ml}" x2="{W - mr}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>'
    for k in range(4):
        v = lo + (hi - lo) * k / 3
        siatka += (f'<line class="gl" x1="{ml}" x2="{W - mr}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                   f'<text x="{ml - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{_l(v, miejsc)}</text>')
    osie = (f'<text x="{ml}" y="{H - 6}">{e(punkty[0]["data"])}</text>'
            f'<text x="{W - mr}" y="{H - 6}" text-anchor="end">{e(punkty[-1]["data"])}</text>')
    linie, etykiety = "", []
    kolory = {"l1": "var(--s1)", "l2": "var(--s2)"}
    for k, nazwa, kl in serie:
        pts = " ".join(f"{xs[i]:.1f},{y(p[k]):.1f}" for i, p in enumerate(punkty) if p.get(k) is not None)
        linie += f'<polyline class="ln {kl}" points="{pts}"/>'
        etykiety.append([y(punkty[-1][k]), nazwa, punkty[-1][k]])
    etykiety.sort()
    for i in range(1, len(etykiety)):  # rozsuń etykiety końcowe, gdy linie kończą się blisko
        etykiety[i][0] = max(etykiety[i][0], etykiety[i - 1][0] + 16)
    konce = "".join(f'<text class="lab" x="{W - mr + 8}" y="{yy + 4:.1f}">{e(nm)} {_l(v)}</text>'
                    for yy, nm, v in etykiety)
    dane = {"x": [round(x, 1) for x in xs], "daty": [p["data"] for p in punkty],
            "serie": [{"nazwa": nm, "kolor": kolory[kl],
                       "wartosci": [("—" if p.get(k) is None else f"{_l(p[k])} {jednostka}") for p in punkty]}
                      for k, nm, kl in serie]}
    legenda = "".join(f'<span><i style="border-color:{kolory[kl]}"></i>{e(nm)}</span>' for _, nm, kl in serie)
    wiersze = "".join("<tr><td>" + e(p["data"]) + "</td>" +
                      "".join(f'<td class="num">{"—" if p.get(k) is None else _l(p[k])}</td>' for k, _, _ in serie)
                      + "</tr>" for p in punkty)
    naglowki = "".join(f'<th class="num">{e(nm)} ({e(jednostka)})</th>' for _, nm, _ in serie)
    return (f'<div class="legend">{legenda}</div>'
            f'<div class="chart" data-seria="{e(json.dumps(dane, ensure_ascii=False))}">'
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(opis)}">{siatka}{osie}{linie}{konce}'
            f'<line class="xh" y1="{mt}" y2="{H - mb}"/></svg><div class="tip" role="status"></div></div>'
            f'<details><summary>Tabela danych</summary><table><thead><tr><th>Dzień</th>{naglowki}</tr></thead>'
            f'<tbody>{wiersze}</tbody></table></details>')


def wykres_slupkow(slupki: list[tuple[str, float | None, str]], opis: str, format_=_pkt) -> str:
    """Słupki pionowe od zera: [(kategoria, wartość albo None, podpis pod kategorią)]."""
    W, H, ml, mt, mb = 640, 230, 10, 24, 54
    wart = [v for _, v, _ in slupki if v is not None] or [0.0]
    hi, lo = max(max(wart), 0), min(min(wart), 0)
    if lo < 0:  # przewaga może być ujemna: zero na środku, żeby obie strony były porównywalne
        hi = max(hi, -lo)
        lo = -hi
    if hi == lo:
        hi = lo + 1
    hi, lo = hi / 0.85, lo / 0.85  # zapas na podpisy wartości
    zakres = H - mt - mb

    def y(v):
        return mt + (hi - v) / (hi - lo) * zakres

    szer = (W - 2 * ml) / len(slupki)
    sl = szer * 0.42
    out = f'<line class="base" x1="{ml}" x2="{W - ml}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>'
    for i, (kat, v, pod) in enumerate(slupki):
        cx = ml + szer * (i + 0.5)
        out += f'<text x="{cx:.1f}" y="{H - 24}" text-anchor="middle">{e(kat)}</text>'
        out += f'<text x="{cx:.1f}" y="{H - 8}" text-anchor="middle">{e(pod)}</text>'
        if v is None:
            out += f'<text x="{cx:.1f}" y="{y(0) - 8:.1f}" text-anchor="middle">brak danych</text>'
            continue
        y0, y1 = sorted((y(0), y(v)))
        h = max(y1 - y0, 1)
        etyk_y = y0 - 6 if v >= 0 else y1 + 14
        out += (f'<g class="bar"><title>{e(kat)}: {e(format_(v))}, {e(pod)}</title>'
                f'<rect class="hit" x="{cx - szer / 2 + 2:.1f}" y="{mt}" width="{szer - 4:.1f}" height="{zakres}"/>'
                f'<rect class="b1" x="{cx - sl / 2:.1f}" y="{y0:.1f}" width="{sl:.1f}" height="{h:.1f}" rx="4"/>'
                f'<text class="lab" x="{cx:.1f}" y="{etyk_y:.1f}" text-anchor="middle">{e(format_(v))}</text></g>')
    return f'<div class="chart"><svg viewBox="0 0 {W} {H}" role="img" aria-label="{e(opis)}">{out}</svg></div>'


def zakladka(ew: dict | None) -> str:
    """HTML zawartości zakładki (bez otaczającego kontenera)."""
    if not ew:
        return ('<section><h2>System vs ETF</h2><p class="empty">Brak pliku data/ewaluacja.json. '
                'Pojawi się po najbliższym przebiegu danych dziennych.</p></section>')
    p = ew["podsumowanie"]
    okno = str(ew.get("okno_glowne", 20))
    ocenionych = p.get(f"ocenionych_{okno}", 0)
    if p.get("wystarczajaco"):
        baner = f"Ocenionych sygnałów w oknie {okno} sesji: {ocenionych}. To już wystarczy na pierwsze wnioski."
    else:
        baner = (f"Za mało danych na wnioski: {ocenionych} z {p.get('min_sygnalow', 30)} sygnałów ocenionych "
                 f"w oknie {okno} sesji. Liczby poniżej to na razie szum, nie werdykt.")

    def wynik(seria, klucze):
        return [dict({"data": p["data"]}, **{k: p[k] - p["wplacone"] for k in klucze}) for p in seria]

    portfel = wykres_linii(wynik(ew.get("portfel_systemu") or [], ("system", "spy")), [("system", "system", "l1"), ("spy", "SPY", "l2")],
                           "zł", f"Zysk lub strata portfela systemu ({_l(ew.get('kwota_na_sygnal_pln', 50), 0)} zł na sygnał) kontra to samo w SPY, w złotych")
    dec = ew.get("decyzje") or {}
    twoje = wykres_linii(wynik(dec.get("seria") or [], ("ty", "spy")), [("ty", "Ty", "l1"), ("spy", "SPY", "l2")], "USD",
                         "Zysk lub strata Twoich zakupów kontra te same pieniądze w SPY, w dolarach")
    wg = p.get("wg_poziomu", {})
    poziomy = wykres_slupkow(
        [(nazwa, (wg.get(k, {}).get(okno) or {}).get("srednia_przewaga"),
          f"n = {(wg.get(k, {}).get(okno) or {}).get('ocenionych', 0)}") for k, nazwa in POZIOMY],
        f"Średnia przewaga nad SPY po {okno} sesjach według poziomu")
    wid = p.get("widelki", {})
    razem = sum(wid.values()) or 1
    widelki = wykres_slupkow([(nazwa, float(wid.get(k, 0)), f"{wid.get(k, 0) / razem * 100:.0f}% sygnałów")
                              for k, nazwa in WIDELKI],
                             "Co pierwsze po sygnale: cel, poziom wyjścia czy nic", format_=lambda v: f"{v:.0f}")

    wiersze = ""
    for s in sorted(ew.get("sygnaly", []), key=lambda s: s["data"], reverse=True):
        okna = "".join(f'<td class="num">{_pkt((s["okna"].get(str(n)) or {}).get("przewaga"))}</td>'
                       for n in ew.get("okna", [5, 20, 60]))
        w = s["widelki"]["wynik"]
        wid_txt = dict(WIDELKI).get(w, w).replace("najpierw ", "") if s["status"] == "ocena" else (
            "czeka na sesję" if s["status"] == "czeka" else "brak notowań")
        strefa = {True: "tak", False: "nie", None: "—"}[s.get("strefa_trafiona")]
        wiersze += (f"<tr><td>{e(s['ticker'])}</td><td>{e(s['data'])}</td><td>{e(s['poziom'].replace('_', ' '))}</td>"
                    f"{okna}<td>{e(wid_txt)}</td><td>{strefa}</td></tr>")
    okna_nagl = "".join(f'<th class="num">{n} sesji</th>' for n in ew.get("okna", [5, 20, 60]))
    tabela = (f'<table class="stack"><thead><tr><th>Walor</th><th>Sygnał</th><th>Poziom</th>{okna_nagl}'
              f'<th>Widełki</th><th>Strefa zakupu</th></tr></thead><tbody>{wiersze}</tbody></table>'
              if wiersze else '<p class="empty">Jeszcze nie ma sygnałów od 15.12.</p>')

    # Test A/B: trzy warianty reguł na wirtualnych pieniądzach
    war = p.get("warianty") or {}
    wiersze_ab = ""
    for klucz in ("nowa", "stara", "potwierdzenie"):
        x = war.get(klucz)
        if not x:
            continue
        wy = x.get("wyjscia") or {}
        lepszych = (f"{x['lepszych_od_spy']} z {x['zamknietych']}" if x.get("zamknietych") else "—")
        wiersze_ab += (f"<tr><td>{e(x.get('opis', klucz))}</td><td class=\"num\">{x.get('zamknietych', 0)}</td>"
                       f"<td class=\"num\">{x.get('w_toku', 0)}</td><td class=\"num\">{x.get('bez_wejscia', 0)}</td>"
                       f"<td class=\"num\">{_pkt(x.get('srednia_przewaga'))}</td><td class=\"num\">{_pkt(x.get('mediana_przewagi'))}</td>"
                       f"<td class=\"num\">{e(lepszych)}</td>"
                       f"<td>{wy.get('cel', 0)} / {wy.get('stop', 0)} / {wy.get('czas', 0)} / {wy.get('wiadomosc', 0)}</td></tr>")
    ab = (f'<table class="stack"><thead><tr><th>Wariant</th><th class="num">Zamknięte</th><th class="num">W toku</th>'
          f'<th class="num">Bez zakupu</th><th class="num">Średnia przewaga</th><th class="num">Mediana</th>'
          f'<th class="num">Lepsze od SPY</th><th>Cel / stop / czas / wiadomość</th></tr></thead><tbody>{wiersze_ab}</tbody></table>'
          if wiersze_ab else '<p class="empty">Jeszcze nie ma przecen do porównania.</p>')
    wersje = " · ".join(f"{v}: {x.get('sygnalow', 0)} sygnałów, po {okno} sesjach {_pkt(x.get('srednia_przewaga'))}"
                        for v, x in (p.get("wg_wersji") or {}).items())

    # Tąpnięcia rynku: SPY kupiony po notce kontra w najbliższym dniu wpłaty
    wiersze_t = ""
    for t in ew.get("tapniecia") or []:
        stan = {"ocena": "", "w_toku": " (czeka na wpłatę)", "czeka": " (czeka na sesję)"}.get(t.get("status"), "")
        wiersze_t += (f"<tr><td>{e(t['data'])}</td><td>{e('; '.join(t.get('powody') or []))}</td>"
                      f"<td>{e(t.get('data_wplaty') or '—')}</td><td class=\"num\">{_pkt(t.get('przewaga'))}{e(stan)}</td></tr>")
    tap = (f'<table class="stack"><thead><tr><th>Notka</th><th>Powód</th><th>Wpłata</th>'
           f'<th class="num">Zysk z wcześniejszego zakupu</th></tr></thead><tbody>{wiersze_t}</tbody></table>'
           if wiersze_t else '<p class="empty">Od startu nie było tąpnięcia rynku (S&amp;P 500 ≥10% pod szczytem albo VIX &gt; 25).</p>')

    return f"""<p class="banner">{e(baner)}</p>
<section><h2>Test A/B: trzy warianty reguł</h2><p class="note">Te same przeceny, wirtualne 50 zł, trzy sposoby kupna i sprzedaży. Przewaga nad SPY w punktach procentowych, liczona dla zamkniętych transakcji. Wersje reguł: {e(wersje) or "—"}.</p>{ab}</section>
<section><h2>Tąpnięcia rynku</h2><p class="note">Czy opłaca się dokupić ETF po tąpnięciu, zamiast czekać na najbliższą wpłatę: SPY kupiony po notce kontra SPY kupiony w dniu wpłaty.</p>{tap}</section>
<section><h2>System kontra ETF</h2><p class="note">Każdy sygnał od {e(ew.get('od', ''))} dostaje {_l(ew.get('kwota_na_sygnal_pln', 50), 0)} zł, także te, których nie kupiłeś. Sprzedaż według widełek albo po 60 sesjach. Wykres pokazuje zysk lub stratę w złotych, obok to samo dla tych samych pieniędzy w SPY.</p>{portfel}</section>
<section><h2>Twoje zakupy kontra ETF</h2><p class="note">Tylko potwierdzone zakupy z dziennika. Zysk lub strata w dolarach, obok te same dolary wrzucone tego samego dnia w SPY.</p>{twoje}</section>
<section><h2>Przewaga nad SPY według poziomu</h2><p class="note">Średnio, po {okno} sesjach, w punktach procentowych. Plus znaczy lepiej niż ETF.</p>{poziomy}</section>
<section><h2>Czy widełki działają</h2><p class="note">Co padło pierwsze w ciągu 60 sesji po wejściu.</p>{widelki}</section>
<section><h2>Wszystkie sygnały</h2><p class="note">Przewaga nad SPY w kolejnych oknach; „—” znaczy, że okno jeszcze trwa.</p>{tabela}</section>
<p class="note">Bez kosztów przewalutowania (0,5% w każdą stronę), zgodnie z decyzją na start. Dane: data/ewaluacja.json z {e(str(ew.get('wygenerowano', ''))[:10])}.</p>"""
