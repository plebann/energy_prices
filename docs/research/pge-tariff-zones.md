# Badanie: strefy czasowe taryf PGE G12, G12w, G12e

Data badania: 2026-12-02. Źródło pierwotne [P]: „Wyciąg z Taryfy dla usług dystrybucji energii elektrycznej PGE Dystrybucja S.A. obowiązujący od dnia 01.02.2026 r." (plik PDF dostarczony przez użytkownika; pkt 2.2.6, 2.2.8, 2.2.9, 2.2.11). Strona pgedystrybucja.pl nie dała się odczytać (błąd łańcucha certyfikatów TLS), stąd plik lokalny.

## Godziny stref [P]

Czas lokalny. Lato: od 1 kwietnia do 30 września; zima: od 1 października do 31 marca.

| Taryfa | Dni | Strefa droższa (dzienna) | Strefa tańsza (nocna) |
|---|---|---|---|
| G12 (pkt 2.2.6) | wszystkie dni tygodnia | lato 6-15, 17-22; zima 6-13, 15-22 | lato 15-17, 22-6; zima 13-15, 22-6 |
| G12w, G12e (pkt 2.2.8) | poniedziałek-piątek | jak G12 | jak G12 |
| G12w, G12e (pkt 2.2.8) | sobota, niedziela i inne dni ustawowo wolne od pracy | brak | cała doba |

Wszystkie granice stref (6, 13, 15, 17, 22) przypadają na pełne godziny, więc godzinowe wyjście nie wymaga ważenia dystrybucji kwadransami: strefa godziny jest strefą jej początku.

## Dni wolne [P]/[N]

Taryfa mówi „inne dni ustawowo wolne od pracy" [P]. Implementacja (`tariff.py`) liczy polskie dni ustawowo wolne: 1.01, 6.01, Wielkanoc i poniedziałek wielkanocny, 1.05, 3.05, Zielone Świątki (Wielkanoc+49), Boże Ciało (Wielkanoc+60), 15.08, 1.11, 11.11, 25.12, 26.12 oraz 24.12 od 2025 r. [W: ustawa z 2024 r. o Wigilii, nie weryfikowano w tym badaniu] [N].

## Zmiana czasu [P] z zastrzeżeniem

Pkt 2.2.11: zegary w układach pomiarowych ustawia się wg czasu zimowego i nie zmienia w okresie czasu letniego, „zasada może nie być stosowana", gdy urządzenia utrzymują godziny stref w czasie letnim i zimowym. W kodzie przyjęto godziny stref wg polskiego czasu lokalnego (Europe/Warsaw) także latem, zgodnie ze specyfikacją i z automatyczną zmianą czasu w licznikach; dla zegara stałego zimowego strefy latem byłyby przesunięte o godzinę. Decyzja o przyjętej interpretacji do potwierdzenia przez użytkownika [N].

## G12e [P]/[N]

Pkt 2.2.9: dla odbiorców G12e na obszarze wskazanym na pgedystrybucja.pl/taryfaelastyczna obowiązują godziny tam opublikowane, poza tym obszarem godziny z pkt 2.2.8. Strony nie udało się odczytać [N]; implementacja stosuje pkt 2.2.8 (jak G12w).
