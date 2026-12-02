# Badanie: godziny publikacji TGE Fixing 1, PSE RCE i pradcast.pl

Data badania: 2026-12-02. Tylko odczyt. Czasy w Europe/Warsaw. Legenda: [P] = potwierdzone w źródle pierwotnym, [O] = zaobserwowane empirycznie przeze mnie (API PSE), [W] = źródło wtórne/pradcast (pośrednik), [N] = niepotwierdzone.

## Podsumowanie

| Zdarzenie | Godzina (Europe/Warsaw) | Status |
|---|---|---|
| TGE RDN: koniec przyjmowania zleceń do Fixing 1 (bramka) | 10:30 (przyjmowanie od 08:00 D-1) | [P] regulamin RDN, strona TGE |
| TGE RDN: ustalenie kursu Fixing 1 | 10:30 | [P] |
| TGE RDN: publikacja wyników Fixing 1 na stronie publicznej | "od 10:30" wg strony TGE; w praktyce ok. 10:30-10:45 | [P] od 10:30; [W] pradcast pobiera ok. 10:45; dokładnej minuty publikacji nie potwierdzono |
| TGE RDN: Fixing 2 (SDAC) - koniec przyjmowania zleceń | 12:00 | [P] regulamin (Zał. 2, "12:00 a.m." = południe) |
| TGE RDN: publikacja Fixing 2, indeksów, bloków | 13:50 | [P] strona TGE |
| PSE RCE na D+1: `publication_ts` | 13:34-14:42, typowo 13:40-14:05 (41 dób: paź-lis 2026) | [O]; brak oficjalnej deklaracji PSE [N] |
| PSE RCE: korekty 15-min wartości | w próbie 41 dób brak (jedna wartość `publication_ts` na dobę) | [O]; gwarancji nie ma [N] |
| pradcast: przejęcie Fixing 1 | ok. 10:45 | [W] FAQ pradcast |
| pradcast: przejęcie RCE | "wkrótce po Fixing II", ok. 14:00; dokładnego czasu pobrania nie podano | [W] |

## TGE RDN

Potwierdzone w źródle pierwotnym [P]:
- Regulamin "Szczegółowe zasady obrotu i rozliczeń RDN" (wersja 2026-03-17, ang.), Rozdz. 1 Część 2, §4 ust. 1 (instrumenty godzinowe, Zał. 1): przyjmowanie zleceń od 08:00 D-1 do 10:30; o 10:30 "Fixing of the Single Auction Price" (kurs dla wszystkich godzin dnia dostawy i publikacja wyników na stronie niepublicznej); notowania ciągłe 10:30-11:00; publikacja wyników na stronie publicznej "do 17:00" D-1 (to górna granica, nie typowa godzina).
- §4 ust. 2 (instrumenty 15-min, Zał. 2 = SDAC, "Fixing II"): przyjmowanie zleceń do 12:00; ustalenie kursu "w terminie podanym w komunikacie" z dnia D-1; wyniki wstępne i końcowe na stronie niepublicznej; publikacja publiczna do 17:00.
- Strona https://www.tge.pl/electricity-dam (odczyt 2026-12-02): sesja pn-nd 08:00-13:30; kontrakty godzinowe Fixing I publikowane od 10:30 (kurs jednolity 10:30); notowania ciągłe 10:31-11:00; kontrakty 15-min Fixing II, indeksy i bloki publikowane o 13:50.
- Komunikat TGE z 15-05-2026: od dnia notowań 10 czerwca 2026 w kolumnie "Fixing I" strona wyników RDN podaje ceny 15-min oraz 60-min (60-min jako średnia arytmetyczna z czterech kwadransów); wolumeny tylko dla 15-min. Wpływ na parser: Fixing 1 ma teraz 96 okresów 15-min na dobę (+ godzinową średnią).
- Dni specjalne: regulamin: w dniach zmiany czasu liczba godzin/okresów wynosi 23 lub 25 (92/100 kwadransów). Komunikat TGE 26-10-2026: wyniki RDN i RDB na dobę dostawy 25.10.2026 (zmiana czasu) opublikowano początkowo bez danych dla godziny 2a; uzupełniono 27-10-2026. Czyli na dobę z dodatkową godziną dane bywają niepełne przez ok. 1 dobę.

Awarie, opóźnienia, unieważnienia [P]:
- Regulamin §69a: Zarząd TGE może ograniczyć, zawiesić, opóźnić lub zakończyć obrót, w tym odwołać sesję danego dnia; zawieszenie do 12 h (operator sesji z przyczyn technicznych także do 12 h), w szczególnych przypadkach dłużej. Fixing 1 jest lokalną aukcją TGE (nie zależy od SDAC), więc decoupling SDAC dotyczy głównie Fixing 2.
- Fixing 2/SDAC: §44: wyniki wstępne (bez skutku transakcyjnego) do zakończenia procedury reklamacyjnej, najpóźniej do 14:20; możliwe przeliczenie przy błędzie kursu PLN/EUR. Decoupling SDAC: istnieją procedury (SDAC Fallback Manual, wersja 1.3 od 20.05.2026) i test pełnego decouplingu 3.06.2026 (symulacja) [W/P częściowo; manuala nie czytałem w całości].
- Częstość: nie znalazłem komunikatu TGE o opóźnieniu, odwołaniu ani unieważnieniu Fixing 1 w 2026 (strona komunikatów pokazuje tylko 15-05, 26-10, 27-10 jako istotne). Nie znalazłem też oficjalnej statystyki. Wniosek: zdarzenia rzadkie, ale częstotliwości nie da się podać liczbowo [N]. Przeszukałem tylko widoczną część archiwum komunikatów ("Show more" nie rozwijałem).

## PSE RCE (api.raporty.pse.pl/api/rce-pln)

Zaobserwowane [O] (publiczne GET bez klucza; pole `publication_ts` jest w czasie lokalnym, `publication_ts_utc` obok):

- Dobę `business_date` D publikowano w D-1. Przykłady `publication_ts`: 2026-11-27 13:41:14 (na 28.11), 11-28 13:38:18, 11-29 14:02:12, 11-30 13:38:16, 12-01 13:45:12 (na 2.12), 12-02 13:47:17 (na 3.12). Na 2026-12-04 (jutro po zapytaniu o 14:2x) brak danych, bo poza horyzontem.
- Od 2026-10-01 do 2026-11-10 (41 dób, 4000 rekordów): `publication_ts` w przedziale 13:34:23 (25.10 dla 26.10) do 14:42:14 (12.10 dla 13.10); większość 13:36-14:03; kilka wartości ponad 14:10 (14:09, 14:10, 14:11, 14:14, 14:42). Różnica względem TGE 13:50 jest mała: PSE publikuje zwykle ok. 13:40-14:05 po wynikach SDAC.
- Wszystkie 96 rekordów doby ma identyczny `publication_ts` (jedna publikacja na dobę). Żadna z 41 dób nie miała dwóch różnych `publication_ts`, więc w próbie nie widać korekt. To nie dowodzi, że PSE nie nadpisuje danych bez zmiany `publication_ts` [N].
- Dni specjalne: 2026-10-25 (koniec DST) 100 rekordów (25 h); 2026-03-29 (początek DST) 92 rekordy; `dtime_utc` jednoznaczny. Doba 25.10 opublikowana 24.10 14:09:21.
- Pola: `business_date`, `dtime` (koniec okresu, czas lokalny, np. "2026-12-03 00:15:00" dla okresu 00:00-00:15), `dtime_utc`, `period`, `period_utc`, `rce_pln`, `publication_ts`, `publication_ts_utc`. Uwaga: `dtime` oznacza koniec kwadransa. Parametr `$top` nie działa (HTTP 400), stronicowanie przez `$first` i `nextLink` (strona 100 rekordów domyślnie).
- Oficjalnej dokumentacji PSE opisującej `publication_ts`, harmonogram publikacji ani politykę korekt nie znalazłem [N]. W internecie tylko źródła wtórne (blog o API v2, skrypty użytkowników).

## Pradcast

Z FAQ i dokumentacji pradcast [W]:
- Fixing I: pobierany "zaraz po publikacji" TGE, ok. 10:45; wtedy prognoza D+1 jest zastępowana potwierdzoną ceną (`/prices/today`: "aktualizowane po publikacji TGE około 10:45"). Przed publikacją API zwraca prognozę modelu.
- RCE: znane "wkrótce po" Fixing II, ok. 14:00; kiedy pradcast je pobiera - nie podano.
- `predicted_at`: moment wygenerowania prognozy; API zwraca najnowszą wersję. `as_of`: FAQ i strona dokumentacji tego pola nie opisują (w OpenAPI jest pole `as_of` w `V2PricesResponse`; semantyka nieudokumentowana) [N].
- Odświeżanie prognoz: ok. 5:00 (D+1..D+3), ok. 10:45 (potwierdzony Fixing I), ok. 15:30-15:40 i 20:30-20:40 (D+2, D+3).
- Czy `actual` bywa zmieniane po publikacji: dokumentacja nie mówi [N]. Mówi tylko, że potwierdzone ceny zastępują prognozy; dla 7 ostatnich dni zwracane są potwierdzone ceny godzinowe.
- Próba odczytu `/v2/prices` bez klucza z moim User-Agentem zwróciła 403 `forbidden` (nie obchodzono; regulamin zabrania omijania filtrów UA), więc `as_of` na żywo nie zaobserwowałem. Wcześniejszy test w pradcast.md (z kluczem użytkownika) potwierdził serie `kind: actual` dla f1 po 10:45 i dla rce po ok. 14:00.

## Korekty i wyjątki

- TGE Fixing 1: brak udokumentowanych korekt po ustaleniu kursu w źródłach, które widziałem [N]. Regulamin dopuszcza zawieszenie/odwołanie sesji (§69a) [P]. Dla Fixing 2 dopuszcza wyniki wstępne i przeliczenie do 14:20 [P].
- TGE dzień zmiany czasu (jesień): wyniki bez godziny 2a do następnego dnia [P, komunikat 26-27.10.2026]. Wiosna: 23 h (92 kwadranse) [P regulamin, O dla PSE].
- Decoupling SDAC: dotyczy Fixing 2 i tym samym RCE (RCE bazuje na obu fixingach wg FAQ pradcast [W]); wtedy publikacja RCE może się opóźnić. W próbie 41 dób maks. 14:42 (jedno opóźnienie ok. +50 min względem typowej godziny), przyczyny nie znam [N].
- Święta: nie znalazłem dowodu różnic w godzinach (TGE: sesja pn-nd, codziennie) [P]; w próbie paź-lis (1.11 Wszystkich Świętych, 11.11 poza próbą) godziny typowe [O].

## Wnioski dla harmonogramu odpytywania

1. Fixing 1 (TGE/pradcast): zaczynać odpytywanie o 10:35, co 5 min do ok. 11:30; po sukcesie (komplet 96 okresów lub 24 godziny + sprawdzenie liczby okresów) przerwać. Awaryjnie ponawiać do 13:30 co 15 min.
2. RCE (PSE): zaczynać o 13:30 (nie wcześniej niż 13:34 obserwowane), co 5 min do 15:00 (obserwowane maks. 14:42); po sukcesie przerwać. Awaryjnie co 30 min do 18:00. Kryterium: `business_date = D+1` ma 96 rekordów (92/100 w dni zmiany czasu) i ustawione `publication_ts`.
3. Sprawdzać kompletność (liczba okresów) zamiast samej obecności danych; w dniach zmiany czasu oczekiwać 23/25 h (92/100 kwadransów) i być gotowym, że dane TGE bywają niepełne do następnego dnia.
4. Raz dziennie (np. po 15:00 i rano) odświeżać dane D+1 i porównać z poprzednim odczytem po `publication_ts`; jeśli `publication_ts` się zmieni, uznać korektę i nadpisać. Koszt zerowy, a korekt w próbie nie było.
5. Pradcast: traktować jako opcję wtórną; nie zakładać, że `actual` jest niezmienne; zawsze wysyłać własny User-Agent; sprawdzać `kind`.
6. Strefa czasowa: harmonogram w Europe/Warsaw (nie UTC), godziny PSE/TGE przesuwają się razem z czasem lokalnym.

## Źródła z URL

- https://www.tge.pl/pub/TGE/files/RTG/2026/20260317_SZOiR_RDN_EN.pdf (regulamin RDN, ang.; §4, §44, §69a) [P]
- https://www.tge.pl/pub/TGE/files/RTG/2026/20260217_SZOiR_RDN_PL.pdf (regulamin RDN, pol., wyszukiwarka; nie czytałem w całości) [P]
- https://www.tge.pl/electricity-dam (harmonogram i publikacje, odczyt 2026-12-02) [P]
- https://tge.pl/tge-announcements (komunikaty 15-05, 26-10, 27-10-2026) [P]
- https://api.raporty.pse.pl/api/rce-pln (zapytania GET bez klucza, 2026-12-02) [O]
- https://pradcast.pl/faq oraz https://pradcast.pl/dokumentacja-api [W]
- https://nemo-committee.eu/assets/files/sdac-fallback-manual-v12-and-v13.pdf (SDAC Fallback Manual; tylko z wyników wyszukiwania) [N]
- https://blog.okte.sk/en/information/news/2026-06-18-summary-of-sdac-full-decoupling-test-3rd-june-2026/ (test decouplingu) [W]
- docs/research/pradcast.md (wcześniejsze badanie w repozytorium)
