# Okazje giełdowe

Osobisty system: codziennie rano wybiera z oferty XTB walory do kupienia i obserwacji,
z widełkami cenowymi i uzasadnieniem. Nie składa zleceń. Bez płatnych API i bez n8n:
dane zbiera darmowe GitHub Actions, a raport pisze Twój LLM (np. Claude) w zaplanowanym zadaniu.

**Chcesz to u siebie? Zacznij od [`START.md`](START.md)** – jak zrobić prywatną kopię i gotowy prompt dla LLM.

## Jak to działa

1. **ok. 5:45 (dni sesyjne), GitHub Actions** – `python -m okazje.run`:
   - ceny z Yahoo Finance: S&P 500, S&P MidCap 400, GPW (WIG20 + mWIG40 + sWIG80), Europa (DAX + CAC 40 + Euro Stoxx 50 + reszta STOXX Europe 600 dostępna w XTB)
     i lista obserwacyjna; na GPW i w Europie działa tylko sygnał przeceny (C),
   - zakupy insiderów (Form 4) i czerwone flagi (NT 10-Q/10-K, 8-K pkt 4.02) z SEC EDGAR,
   - sygnały A–D, bramki ryzyka, widełki i wielkość pozycji,
   - wynik: `data/latest.json` i `data/daily/RRRR-MM-DD.json`.
2. **ok. 7:15, LLM w zaplanowanym zadaniu** czyta `data/latest.json`, sprawdza przyczyny przecen
   i wezwania na GPW, pisze raport. Zasady raportu: `RAPORT.md`, prompt zadania: `START.md`.
3. **Ty** wpisujesz widełki jako alarmy cenowe i zlecenia z limitem w XTB.
4. **Dziennik**: `data/dziennik.csv` (transakcje), rozliczenie co tydzień.
5. **Ewaluacja**, w tym samym przebiegu Actions: `python -m okazje.ewaluacja` porównuje każdy sygnał
   (także niekupiony) i każdy Twój zakup z SPY i zapisuje `data/ewaluacja.json`; potem
   `dashboard/generuj.py` odświeża dashboard portfela i jego historię w `data/portfel/` (wygląd, filtry i wykresy są w `dashboard/szablon.html`).
   Pojęcia: `CONTEXT.md`, zasady: `docs/adr/`.

Liczby liczy kod. AI wyjaśnia i ocenia przyczyny, ale nie zmienia liczb.

## Konfiguracja

- `config.yaml` – kapitał testowy, progi, uniwersum, lista obserwacyjna (ustawienia autora).
- `config.user.yaml` – opcjonalnie Twoje ustawienia, nadpisują `config.yaml` (wzór: `config.user.przyklad.yaml`).
  Po zmianie listy GPW lub Europy (rewizje indeksów co kwartał) uruchom `python -m okazje.sprawdz_uniwersum`:
  pokaże symbole bez notowań w Yahoo, bez ostatniej sesji i poniżej progu płynności.
  Masz w XTB subkonto w EUR? Dopisz `EUR` do `kapital.subkonta_walutowe`, wtedy kod nie liczy 0,5% przewalutowania.
- Sekret `SEC_USER_AGENT` (Settings → Secrets and variables → Actions): nazwa i e-mail kontaktowy,
  wymóg SEC dla każdego, kto odpytuje EDGAR, np. `okazje-gieldowe twoj@email.pl`.
  **Wpisz swój własny adres e-mail**, nie autora repozytorium.
- Bez tego sekretu skrypt działa dalej, ale pomija insiderów (sygnał B) i flagi z EDGAR.
  Informuje o tym w `bledy` w `data/latest.json`, w logu i jako ostrzeżenie w przebiegu Actions.

## Własna kopia

Rób prywatną kopię przez *Import repository*, nie fork: fork publicznego repozytorium jest zawsze publiczny,
więc Twój dziennik byłby widoczny dla wszystkich. Kroki (sekrety, uprawnienia, `config.user.yaml`,
pierwsze uruchomienie, aktualizacje z szablonu) są w [`START.md`](START.md).

## Lokalnie

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest -q
SEC_USER_AGENT="okazje-gieldowe twoj@email.pl" python -m okazje.run
```

## Ograniczenia wersji darmowej

- Yahoo Finance jest nieoficjalne i bywa zawodne; błędy lądują w `bledy` w pliku wynikowym.
- Brak danych fundamentalnych GPW i komunikatów ESPI w skrypcie (wezwania sprawdza Claude rano).
- Progi są startowe (z badań), do kalibracji po ok. 3 miesiącach dziennika.

## Licencja

[PolyForm Noncommercial 1.0.0](LICENSE.md): możesz używać, zmieniać i udostępniać kod do celów niekomercyjnych
(np. własne inwestowanie, nauka, testy). Użycie komercyjne (sprzedaż, płatna usługa, produkt firmy) wymaga zgody autora.
