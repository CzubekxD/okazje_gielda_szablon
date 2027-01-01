# Start: własna kopia systemu w 15 minut

Jak to działa: **GitHub Actions** (darmowe) co wieczór zbiera kursy i liczy sygnały do `data/latest.json`.
**Twój LLM** w zaplanowanym zadaniu czyta ten plik rano i pisze raport: co kupić, co obserwować,
jakie widełki i dlaczego. Bez n8n, bez płatnych API, bez serwera.

Najlepiej działa LLM, który ma jednocześnie: dostęp do Twojego repo na GitHubie (odczyt i zapis),
wyszukiwarkę internetową i zaplanowane zadania. Np. **Claude Code na claude.ai/code** (zaplanowane zadanie
z podpiętym repozytorium). Każdy inny agent z tymi trzema rzeczami też da radę.

## Krok 1. Rzeczy do kliknięcia (LLM tego za Ciebie nie zrobi)

1. **Prywatna kopia** szablonu: wejdź na https://github.com/new/import, w polu adresu wpisz
   `https://github.com/CzubekxD/okazje_gielda_szablon`, nazwij repo `okazje_gielda`,
   zaznacz **Private** i kliknij *Begin import* (trwa około minuty).
   **Nie rób Forka:** fork publicznego repozytorium zawsze jest publiczny, więc każdy widziałby
   Twój dziennik transakcji i kwoty. Nie używaj też „Use this template”: taka kopia nie ma wspólnej
   historii z szablonem i nie dostanie aktualizacji.
2. **Sprawdź Actions:** zakładka *Actions*. Jeśli GitHub pyta, czy włączyć workflow, potwierdź.
   Prywatne repo ma 2000 darmowych minut Actions miesięcznie; system zużywa ich kilkaset.
3. **Pozwól zapisywać:** *Settings → Actions → General → Workflow permissions* → „Read and write permissions” → *Save*.
4. **Sekret SEC:** *Settings → Secrets and variables → Actions → New repository secret*,
   nazwa `SEC_USER_AGENT`, wartość `okazje-gieldowe twoj@email.pl` (**Twój** e-mail; SEC tego wymaga).
   Bez niego system działa, tylko bez zakupów insiderów z USA.
5. **Twoje ustawienia:** skopiuj `config.user.przyklad.yaml` jako `config.user.yaml` i wpisz swój kapitał,
   kwotę na pomysł i listę obserwacyjną (możesz poprosić o to LLM). `config.yaml` zostaw bez zmian:
   to plik autora, a dzięki temu aktualizacje nie będą robić konfliktów.
6. **Pierwsze dane:** *Actions → „Dane dzienne” → Run workflow*. Po ok. 5–10 min w repo pojawi się `data/latest.json`.
   Dalej uruchamia się samo w dni sesyjne (wieczorem i zapasowo rano).

## Krok 2. Zaplanowane zadanie LLM

Daj LLM-owi dostęp do swojego repozytorium i poproś: *„Ustaw zaplanowane zadanie pn–pt o 7:15 (Europe/Warsaw)
z poniższym promptem”*. Podmień `TWOJ_LOGIN` na swój login z GitHuba.

```text
Pora na poranny raport okazji giełdowych. Po polsku, zwięźle.

1. Pobierz najnowszą wersję repozytorium https://github.com/TWOJ_LOGIN/okazje_gielda
   (git pull albo sklonuj, jeśli go nie ma).
2. Przeczytaj RAPORT.md i trzymaj się go dokładnie. To są zasady raportu.
3. Przeczytaj data/latest.json. Jeśli pole "data" nie jest z dzisiaj albo pliku nie ma,
   sprawdź status ostatniego przebiegu workflow „Dane dzienne” w GitHub Actions i zgłoś awarię zamiast raportu.
   Jeśli lista "bledy" nie jest pusta, wspomnij o tym jednym zdaniem na końcu.
4. Dla kandydatów z poziomem kup / obserwuj / obserwuj_ryzyko sprawdź w wiadomościach (wyszukiwarka)
   przyczynę spadku: zewnętrzna czy problem spółki. Sprawdź też nowe wezwania i przymusowe wykupy
   na GPW z ostatniej doby.
5. Liczby (kursy, widełki, sztuki, zyski) bierz wyłącznie z data/latest.json. Nie wymyślaj liczb.
   Nigdy nie podnoś poziomu ponad ten, który dał kod.
6. Na początku raportu sekcja „Twoje zlecenia i pozycje” z pola "sledzone" (patrz RAPORT.md pkt 13).
7. Brak wyraźnej okazji to też wynik: napisz krótko „dziś nic wyraźnego, czekaj”. Nic na siłę.
8. Wyślij mi raport (wiadomość w tej rozmowie / powiadomienie).
```

## Krok 3. Dziennik: mów LLM-owi, co kupiłeś

Raport śledzi Twoje pozycje tylko z `data/dziennik.csv`. Gdy coś kupisz, sprzedasz albo złożysz zlecenie,
napisz LLM-owi zwykłym zdaniem (np. *„kupiłem COIN 0,1318 szt. po 90,96 USD z raportu”*) i poproś,
żeby dopisał wiersz do `data/dziennik.csv` i zrobił commit. Format (pierwsza linia pliku to nagłówek; przykład to prawdziwe transakcje autora z pierwszego tygodnia testów):

```csv
data,ticker,rynek,akcja,cena,sztuk,waluta,typ_sygnalu,poziom,uwagi
2026-12-15,AMD,USA,zlecenie_kupna,410,,USD,C,obserwuj,"limit 410; wyjście 353.39, cel 502.77"
2026-12-15,AMD,USA,kupno,410.65,0.0292,USD,C,obserwuj,"zrealizowane; wyjście 353.39, cel 502.77"
2026-12-15,COIN,USA,kupno,90.96,0.1318,USD,C,obserwuj,"zrealizowane; wyjście 83.40, cel 111.17"
```

- `akcja`: `zlecenie_kupna`, `kupno`, `sprzedaz`, `anulowane` (zlecenie), `gotowka` (wolne środki), `wplata`, `werdykt` (wynik analizy).
- `sledz_dno`: raport codziennie poda, ile spółka spadła od tego dnia i od ilu sesji nie ma nowego dołka.
- `werdykt`: zacznij `uwagi` od `KUP`, `NIE KUPUJ` albo `TRZYMAJ`. Dashboard pokaże przy sygnale „Kup” dopiero po werdykcie `KUP`, wcześniej „Bez analizy”. `powrót RRRR-MM-DD` na końcu uwag przy `NIE KUPUJ` zostawia spółkę w tabeli do ponownego sprawdzenia tego dnia.
- `rynek`: `USA`, `GPW` albo `EU`.
- `sztuk`: wpisuj zawsze z XTB. Dokupienie to kolejny wiersz `kupno` (sztuki się sumują, cena się uśrednia).
  Sprzedaż części pozycji: `sprzedaz` z liczbą sprzedanych sztuk; bez liczby sztuk sprzedaż zamyka całą pozycję.
  `kupno` bez sztuk to wpis wstępny: następny wiersz `kupno` z dokładną liczbą sztuk go zastępuje.
- Zakupy „dla zabawy”, spoza raportu, nie wpisuj: psują ocenę, czy system w ogóle działa.

## Aktualizacje

Autor dalej rozwija system. Co niedzielę workflow „Aktualizuj z szablonu” sam pobiera nowy kod
z publicznego szablonu do Twojego prywatnego repo. Nie rusza Twojego dziennika, danych ani `config.user.yaml`.
Możesz też uruchomić go ręcznie (*Actions → „Aktualizuj z szablonu” → Run workflow*).

Gdy się nie uda, w *Actions* zobaczysz ostrzeżenie. Najczęstsze powody:
- **Zmieniłeś `config.yaml`** w tych samych liniach co autor. Przenieś swoje zmiany do `config.user.yaml`.
- **Autor zmienił pliki workflow**, a domyślny token Actions nie może ich zapisać. Albo dodaj sekret
  `AKTUALIZACJA_TOKEN` (*Settings → Developer settings → Fine-grained tokens*, tylko to repo,
  uprawnienia *Contents* i *Workflows*: Read and write), albo poproś LLM:
  *„Pobierz zmiany z https://github.com/CzubekxD/okazje_gielda_szablon (gałąź main) i połącz je z moim repo
  przez git merge. Zachowaj moje data/ i config.user.yaml. Wypchnij wynik.”*

## Co warto wiedzieć

- To narzędzie do szukania pomysłów, nie porada inwestycyjna. Testuj małymi kwotami.
- Yahoo Finance bywa zawodne; gdy kursy są nieaktualne, raport zaczyna od ostrzeżenia (`aktualnosc` w `latest.json`).
- Składy indeksów GPW i Europy w `config.yaml` odświeżaj co kwartał: `python -m okazje.sprawdz_uniwersum`.
