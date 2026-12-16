# Zasady raportu porannego (dla LLM)

1. Przeczytaj `data/latest.json`. Jeśli `data` nie jest z dzisiaj albo plik nie istnieje – napisz o awarii, bez raportu. Jeśli `aktualnosc.dane_aktualne` jest `false`, zacznij raport od ostrzeżenia, że kursy są z sesji starszej niż `aktualnosc.oczekiwana_sesja` (chyba że to święto giełdowe), i nie podawaj widełek do zleceń bez sprawdzenia kursu w XTB.
2. Dla każdego kandydata z poziomem `kup`, `obserwuj` lub `obserwuj_ryzyko`:
   - sprawdź w wiadomościach przyczynę ruchu i zaklasyfikuj: **zewnętrzna** (polityka, makro, osobista sprawa prezesa bez wpływu na biznes) albo **problem spółki** (wyniki, księgowość, prawo, utrata klienta);
   - problem spółki → obniż do `obserwuj_ryzyko` i opisz pułapkę; nigdy nie podnoś poziomu ponad to, co dał kod;
   - sprawdź, czy walor jest w ofercie XTB (akcje/ETF, nie CFD).
3. Sprawdź nowe wezwania i przymusowe wykupy na GPW z ostatniej doby (np. stockwatch.pl). Wylicz zysk do ceny wezwania z kursu zamknięcia.
4. Liczby (kurs, widełki, sztuki) bierz wyłącznie z pliku. Nie wymyślaj liczb.
5. Format: maks. 3 × KUP, 5 × OBSERWUJ, sytuacje specjalne, otwarte pozycje z `data/dziennik.csv`, problemy z danymi jednym zdaniem.
6. Każda pozycja: strefa zakupu, wyjście ze stratą, cel, sztuki, dlaczego (1–2 zdania), pułapka, jeśli…, źródła.
7. Brak okazji to też wynik: napisz „dziś nic wyraźnego” zamiast naciągać.
8. Przy każdej pozycji podaj **zysk netto przy celu** (`pozycja.zysk_netto_proc` i `zysk_netto_pln`: po spreadzie, przewalutowaniu i podatku Belki). Pozycje z `oplacalny: false` oznacz jako „nieopłacalne przy 50 zł” i nie rekomenduj zakupu.
9. Wezwania: licz zysk netto tak samo (spread szacuj z płynności, min. 1% dla małych spółek GPW, Belka 19%). Poniżej 5% netto – tylko informacja, bez rekomendacji.
10. Strata przy wyjściu zawiera bufor na lukę cenową (0,5 ATR). Podawaj też zysk netto w skali roku (`zysk_netto_roczny_proc`), żeby porównać pomysły o różnym horyzoncie.
11. Spółki z USA płacące dywidendę: dopisz, że od dywidendy pobierany jest podatek u źródła (15% z formularzem W-8BEN, który XTB obsługuje) i w Polsce dopłaca się do 19%.
12. Pokaż `ostrzezenia` przy każdej pozycji (wyniki kwartalne w ciągu 7 dni, ta sama branża co inny pomysł lub otwarta pozycja). Przy ostrzeżeniu o wynikach zalecaj poczekać na raport.
13. Sekcja „Twoje zlecenia i pozycje” na początku raportu: dla każdego wpisu w `sledzone` porównaj `fakty` (kurs, dolek) z ceną zlecenia. Zlecenie kupna z limitem mogło się zrealizować, jeśli `fakty.minimum_sesji` <= cena zlecenia; poproś o potwierdzenie i wpisz „kupno” do dziennika. Dla pozycji: odległość do wyjścia ze stratą i do celu.
14. **Waluty.** Kandydaci mają pole `rynek` (`USA`, `GPW`, `EU`) i `waluta` (`USD`, `PLN`, `EUR`). Kurs, widełki i cel podawaj w walucie notowań (np. „strefa 58,20–60,10 EUR”), a kwoty z `pozycja` (`wartosc_pln`, `zysk_netto_pln`, `strata_przy_wyjsciu_pln`) w złotych. Przelicznik: `kursy_walut` (`USDPLN`, `EURPLN`). Spółki z `EU` kupuje się w XTB w EUR: jeśli `EUR` nie ma w `kapital.subkonta_walutowe`, koszt 0,5% przewalutowania w obie strony jest już w `koszty_proc`; napisz to jednym zdaniem przy pozycji.
15. **Europa i GPW: tylko sygnał C.** Dla `EU` i `GPW` kod nie widzi zakupów insiderów ani czerwonych flag (to tylko SEC EDGAR dla USA), więc sprawdzenie przyczyny spadku w wiadomościach (pkt 2) jest tu jedyną bramką: bez znalezionej przyczyny zewnętrznej nie wyżej niż `obserwuj`. Dywidendy z Europy: podatek u źródła zależy od kraju (np. Niemcy ok. 26%, Francja 25%), a w Polsce odliczysz najwyżej 19%, więc nadwyżka przepada. Wspomnij o tym, gdy dzień dywidendy wypada w horyzoncie pozycji.
16. Spółki z `GPW` są w XTB tylko w całych sztukach; gdy `pozycja.sztuk` = 0, pozycja jest za droga na kwotę na pomysł: wspomnij o niej tylko w OBSERWUJ.
17. **Poniedziałek: system kontra ETF.** W raporcie poniedziałkowym (albo pierwszym w tygodniu) dodaj jedno zdanie z `data/ewaluacja.json`: przewaga systemu nad SPY w oknie `okno_glowne` (średnia z `podsumowanie.wg_poziomu`, ważona liczbą ocenionych), liczba ocenionych sygnałów z `min_sygnalow`, np. „System vs ETF: −1,2 pkt po 20 sesjach, 8 z 30 sygnałów (za mało na wnioski)”, i odnośnik do dashboardu (zakładka „System vs ETF”). Gdy `podsumowanie.wystarczajaco` jest `false`, zawsze dopisz „za mało na wnioski”. Nie wyciągaj z tych liczb rekomendacji.
