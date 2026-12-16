# Okazje giełdowe

Osobisty system: codziennie rano wybiera z oferty XTB walory do kupienia i obserwacji,
z widełkami cenowymi i uzasadnieniem. Nie składa zleceń. Bez płatnych API i bez n8n:
dane zbiera darmowe GitHub Actions, a raport pisze Twój LLM (np. Claude) w zaplanowanym zadaniu.

**Chcesz to u siebie? Zacznij od [`START.md`](START.md)** – kroki po forku i gotowy prompt dla LLM.

## Jak to działa

1. **ok. 5:45 (dni sesyjne), GitHub Actions** – `python -m okazje.run`:
   - ceny z Yahoo Finance: S&P 500, GPW (WIG20 + mWIG40 + sWIG80), Europa w EUR (DAX + CAC 40 + Euro Stoxx 50)
     i lista obserwacyjna; na GPW i w Europie działa tylko sygnał przeceny (C),
   - zakupy insiderów (Form 4) i czerwone flagi (NT 10-Q/10-K, 8-K pkt 4.02) z SEC EDGAR,
   - sygnały A–D, bramki ryzyka, widełki i wielkość pozycji,
   - wynik: `data/latest.json` i `data/daily/RRRR-MM-DD.json`.
2. **ok. 7:15, LLM w zaplanowanym zadaniu** czyta `data/latest.json`, sprawdza przyczyny przecen
   i wezwania na GPW, pisze raport. Zasady raportu: `RAPORT.md`, prompt zadania: `START.md`.
3. **Ty** wpisujesz widełki jako alarmy cenowe i zlecenia z limitem w XTB.
4. **Dziennik**: `data/dziennik.csv` (transakcje), rozliczenie co tydzień.

Liczby liczy kod. AI wyjaśnia i ocenia przyczyny, ale nie zmienia liczb.

## Konfiguracja

- `config.yaml` – kapitał testowy, progi, uniwersum, lista obserwacyjna.
  Po zmianie listy GPW lub Europy (rewizje indeksów co kwartał) uruchom `python -m okazje.sprawdz_uniwersum`:
  pokaże symbole bez notowań w Yahoo, bez ostatniej sesji i poniżej progu płynności.
  Masz w XTB subkonto w EUR? Dopisz `EUR` do `kapital.subkonta_walutowe`, wtedy kod nie liczy 0,5% przewalutowania.
- Sekret `SEC_USER_AGENT` (Settings → Secrets and variables → Actions): nazwa i e-mail kontaktowy,
  wymóg SEC dla każdego, kto odpytuje EDGAR, np. `okazje-gieldowe twoj@email.pl`.
  **Wpisz swój własny adres e-mail**, nie autora repozytorium.
- Bez tego sekretu skrypt działa dalej, ale pomija insiderów (sygnał B) i flagi z EDGAR.
  Informuje o tym w `bledy` w `data/latest.json`, w logu i jako ostrzeżenie w przebiegu Actions.

## Po forku

Fork nie dostaje sekretów ani zmiennych z oryginalnego repozytorium, a zaplanowane
uruchomienia (`schedule`) są w forku domyślnie wyłączone. Po forku:

1. **Włącz Actions:** zakładka *Actions* → „I understand my workflows, go ahead and enable them”.
   Workflow „Dane dzienne” uruchomisz też ręcznie przyciskiem *Run workflow*.
2. **Dodaj sekret `SEC_USER_AGENT`:** *Settings → Secrets and variables → Actions → New repository secret*,
   wartość w formacie `nazwa-projektu twoj@email.pl`, np. `okazje-gieldowe jan.kowalski@example.com`.
   Użyj **swojego** e-maila: SEC chce kontaktu do osoby, która faktycznie odpytuje serwery,
   i może zablokować ruch bez poprawnego nagłówka.
3. **Pozwól workflow zapisywać wyniki:** *Settings → Actions → General → Workflow permissions*
   → „Read and write permissions” (workflow commituje `data/` do repozytorium).
4. **Wyczyść dane autora:** *Actions → „Start po forku (czyści dane autora)” → Run workflow*,
   wpisz `CZYSC`. Zostaje pusty dziennik, bez cudzych pozycji i historii.
5. Dostosuj `config.yaml` (kapitał, kwota na pomysł, lista obserwacyjna).
6. Uruchom ręcznie „Dane dzienne” i ustaw zaplanowane zadanie LLM według `START.md`.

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
