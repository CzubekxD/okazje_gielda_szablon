"""Kontrola listy walorów po zmianie config.yaml: python -m okazje.sprawdz_uniwersum

Pobiera notowania GPW i Europy i wypisuje symbole, dla których Yahoo nic nie zwraca
(zmiana tickera, wycofanie z obrotu), oraz ile walorów przechodzi próg płynności.
"""
from __future__ import annotations

import logging

from . import ceny, konfig, sesje
from .run import KATALOG, zbuduj_uniwersum
from .sygnaly import plynny


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    cfg = konfig.wczytaj(KATALOG)
    cfg["uniwersum"] = {**cfg["uniwersum"], "usa": None, "usa_srednie": None, "usa_dodatkowe": []}
    cfg["lista_obserwacyjna"] = []
    lista = zbuduj_uniwersum(cfg, [])
    podsum, bledy = ceny.pobierz(lista)
    braki = [f"{ceny.symbol_yahoo(t, r)}" for t, r in lista if (t, r) not in podsum]
    for r in ("GPW", "EU"):
        wsz = [x for x in lista if x[1] == r]
        ok = [x for x in wsz if x in podsum]
        pl = [x for x in ok if plynny(podsum[x], ceny.waluta_waloru(*x), cfg["progi"])]
        print(f"{r}: na liście {len(wsz)}, z notowaniami {len(ok)}, płynnych {len(pl)}")
        niepl = sorted(f"{t} ({podsum[(t, r)]['obrot_20s']:,.0f})" for t, r in set(ok) - set(pl))
        print(f"  niepłynne: {niepl}")
        stare = sorted(f"{t} ({podsum[(t, r)]['data_notowania']})" for t, r in ok
                       if sesje.nieaktualny(podsum[(t, r)]["data_notowania"], r))
        print(f"  bez ostatniej sesji: {stare}")
        zamr = sorted(f"{t} (od {podsum[(t, r)]['sesji_zamrozonych']} sesji)" for t, r in ok
                      if podsum[(t, r)].get("sesji_zamrozonych", 0) >= 5)
        print(f"  zamrożone (zerowy wolumen, stały kurs): {zamr}")
    print(f"Bez notowań ({len(braki)}): {braki}")
    for b in bledy[:30]:
        print("  ", b)
    return 1 if braki else 0


if __name__ == "__main__":
    raise SystemExit(main())
