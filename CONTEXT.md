# Okazje giełdowe

Osobisty system, który codziennie wybiera z oferty XTB walory warte kupna lub obserwacji i sprawdza, czy te wybory wypadają lepiej niż zwykły ETF na S&P 500.

## Sygnały

**Kandydat**:
Walor, który danego dnia trafił do porannego raportu, z poziomem, widełkami i powodami.
_Unikaj_: okazja (jako nazwa obiektu), typ

**Typ sygnału**:
Powód, dla którego walor został kandydatem (A–D, np. C = przecena).
_Unikaj_: sygnał (gdy chodzi o rodzaj powodu)

**Poziom**:
Etykieta kandydata mówiąca, co z nim zrobić: kup, obserwuj, obserwuj_ryzyko albo budzik.
_Unikaj_: ocena, rekomendacja

**Werdykt**:
Wynik osobnej analizy waloru zapisany w dzienniku (`akcja=werdykt`), KUP, NIE KUPUJ albo TRZYMAJ. Dashboard pokazuje „Kup” dopiero po werdykcie KUP (wcześniej „Bez analizy”), ale poziom z reguł i ewaluacja się nie zmieniają.
_Unikaj_: poziom (gdy chodzi o wynik analizy)

**Powrót**:
Data w werdykcie NIE KUPUJ (`powrót RRRR-MM-DD`), kiedy raport ma sprawdzić spółkę jeszcze raz. Do tego dnia dashboard pokazuje „Czekamy”, potem „Do sprawdzenia”.
_Unikaj_: przypomnienie

**Spadek ponad rynek**:
Zmiana kursu walora minus zmiana indeksu jego rynku (SPY, WIG, Euro Stoxx 50) w tym samym czasie; to od niej zależy typ C, a nie od surowego spadku.
_Unikaj_: przecena (gdy chodzi o liczbę)

**Bramka wiadomości**:
Reguła, która nie dopuszcza do typu C spadku z wiadomością firmową (wyniki, raport 8-K); rozstrzyga ją kod na danych, LLM może tylko skomentować.
_Unikaj_: filtr newsów, klasyfikacja przyczyny

**Informacja insiderska**:
Typ B: zakupy zarządu. Sam nigdy nie daje poziomu kup, więc nie trafia do raportu ani do tabeli aktualnych sygnałów; kod śledzi go tylko do ewaluacji.

**Tąpnięcie rynku**:
Stan: S&P 500 co najmniej 10% pod szczytem z 52 tygodni albo VIX powyżej 25; notka o możliwym dokupieniu ETF-u, oceniana w ewaluacji.
_Unikaj_: krach, korekta

**Tąpnięcie sesyjne**:
Zdarzenie: S&P 500, WIG20 albo STOXX 600 spadł o co najmniej 3% w jedną sesję (od zamknięcia do zamknięcia); samo ostrzeżenie, nie sygnał kupna.
_Unikaj_: tąpnięcie rynku (gdy chodzi o jedną sesję)

**Dalszy spadek**:
Przecena, która w ciągu 20 sesji po sygnale zamknęła się co najmniej 10% poniżej ceny wejścia, zanim doszła do celu. Spółka w dobrej kondycji zostaje w obserwowanych jako „Spada dalej”, a drugi zakup liczymy tylko na próbę.
_Unikaj_: druga szansa, uśrednianie (posiadanej pozycji nie dokupujemy)

**Kondycja**:
Ocena sprawozdań spółki w chwili dalszego spadku: dobra, gdy zysk z 12 miesięcy i gotówka z działalności są na plusie, a zysk nie spadł o ponad 25% rok do roku; inaczej słaba. Bez danych o zysku: brak_danych. Banków i ubezpieczycieli nie oceniamy po gotówce z działalności.
_Unikaj_: fundamenty, jakość spółki

**Widełki**:
Strefa zakupu, poziom wyjścia i cel podane w raporcie dla kandydata.
_Unikaj_: stop, TP, zakres

## Ewaluacja

**Sygnał**:
Pierwsze pojawienie się walora jako kandydata; kolejne dni na liście to ten sam sygnał, a nowy powstaje dopiero po 20 sesjach nieobecności.
_Unikaj_: alert, rekomendacja

**Wersja reguł**:
Numer zestawu reguł, według którego powstał sygnał; sygnały z różnych wersji oceniamy osobno.
_Unikaj_: wersja systemu

**Wariant**:
Inna reguła wejścia lub wyjścia liczona równolegle dla tych samych sygnałów na wirtualnych pieniądzach, żeby porównać ją z regułą główną.
_Unikaj_: test A/B (jako nazwa obiektu), strategia

**Benchmark**:
SPY przeliczony na walutę sygnału; to, co miałby Mati, wkładając te same pieniądze tego samego dnia w ETF na S&P 500.
_Unikaj_: rynek, indeks

**Przewaga**:
Zwrot sygnału minus zwrot benchmarku w tym samym oknie, w punktach procentowych.
_Unikaj_: alfa, nadwyżka

**Okno**:
Stała liczba sesji po sygnale (5, 20 lub 60), w której mierzymy zwrot; cena wejścia to otwarcie sesji po raporcie.
_Unikaj_: horyzont, okres

**Wynik widełek**:
Co pierwsze padło po sygnale w ciągu 60 sesji: cel, poziom wyjścia czy nic.

**Portfel systemu**:
Hipotetyczny portfel, w którym każdy sygnał dostaje 50 zł.
_Unikaj_: portfel wirtualny, papierowy

**Decyzja**:
Prawdziwy zakup Matiego zapisany w dzienniku, porównywany z benchmarkiem osobno od portfela systemu.
_Unikaj_: transakcja (gdy chodzi o ocenę), trade

**Zakup poza systemem**:
Zakup z własnego pomysłu, spoza raportu; nie trafia do dziennika ani do ewaluacji.
_Unikaj_: fun portfel

**Okno przewagi**:
Liczba sesji od zakupu, przez którą sygnał danego typu daje przewagę (config `rotacja.okno_sesji`, np. C 20, B 126); inne niż okno ewaluacji.
_Unikaj_: horyzont

**Pozycja do rotacji**:
Otwarta pozycja, której okno przewagi minęło bez TP ani SL. Zostaje do TP/SL, ale jako pierwsza finansuje nowy KUP, gdy brak gotówki.
_Unikaj_: martwa pozycja

**Złamana teza**:
Po zakupie pojawiła się czerwona flaga (np. NT 10-Q); pozycja może finansować KUP nawet przed upływem 5 sesji.

**Rotacja**:
Sprzedaż pozycji do rotacji albo ze złamaną tezą, żeby kupić nowy KUP; najwyżej 1 na tydzień, gdy zysk netto nowego przy celu pokrywa próg 5% plus koszt zamiany.
_Unikaj_: przerzucanie, zamiana na lepszą
