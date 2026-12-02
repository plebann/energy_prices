# Badanie: strefy czasowe taryf PGE G12, G12w, G12e

Data badania: 2026-12-02. Źródło pierwotne [P]: „Wyciąg z Taryfy dla usług dystrybucji energii elektrycznej PGE Dystrybucja S.A. obowiązujący od dnia 01.02.2026 r." (plik PDF dostarczony przez użytkownika; pkt 2.2.6, 2.2.8, 2.2.9, 2.2.11). Strona pgedystrybucja.pl nie dała się odczytać (błąd łańcucha certyfikatów TLS), stąd plik lokalny.

## Godziny stref [P]

Czas lokalny. Lato: od 1 kwietnia do 30 września; zima: od 1 października do 31 marca.

| Taryfa | Dni | Strefa droższa (dzienna) | Strefa tańsza (nocna) |
|---|---|---|---|
| G12 (pkt 2.2.6) | wszystkie dni tygodnia | lato 6-15, 17-22; zima 6-13, 15-22 | lato 15-17, 22-6; zima 13-15, 22-6 |
| G12w (pkt 2.2.8) | poniedziałek-piątek | jak G12 | jak G12 |
| G12w, G12e (pkt 2.2.8) | sobota, niedziela i inne dni ustawowo wolne od pracy | brak | cała doba |

Wszystkie granice stref (6, 9, 10, 11, 13, 15, 17, 22) przypadają na pełne godziny, więc godzinowe wyjście nie wymaga ważenia dystrybucji kwadransami: strefa godziny jest strefą jej początku.

## Dni wolne [P]/[N]

Taryfa mówi „inne dni ustawowo wolne od pracy" [P]. Implementacja (`tariff.py`) liczy polskie dni ustawowo wolne: 1.01, 6.01, Wielkanoc i poniedziałek wielkanocny, 1.05, 3.05, Zielone Świątki (Wielkanoc+49), Boże Ciało (Wielkanoc+60), 15.08, 1.11, 11.11, 25.12, 26.12 oraz 24.12 od 2025 r. (potwierdzone przez użytkownika).

## Zmiana czasu [P] z zastrzeżeniem

Pkt 2.2.11: zegary w układach pomiarowych ustawia się wg czasu zimowego i nie zmienia w okresie czasu letniego, „zasada może nie być stosowana", gdy urządzenia utrzymują godziny stref w czasie letnim i zimowym. W kodzie przyjęto godziny stref wg polskiego czasu lokalnego (Europe/Warsaw) także latem, zgodnie ze specyfikacją; dla zegara stałego zimowego strefy latem byłyby przesunięte o godzinę. Potwierdzone przez użytkownika: licznik ma automatyczną zmianę czasu, strefy wg czasu lokalnego.

## G12e: tabela miesięczna [użytkownik]

Pkt 2.2.9 odsyła dla obszaru taryfy elastycznej do tabeli na pgedystrybucja.pl/taryfaelastyczna (strony nie udało się odczytać). Tabelę dostarczył użytkownik (2026-12-02, dni robocze pon.-pt., czas lokalny); strefa droższa (szczytowa):

| Miesiące | Strefa droższa |
|---|---|
| styczeń, luty, listopad, grudzień | 6-13, 15-22 |
| marzec | 6-11, 15-22 |
| kwiecień, wrzesień | 6-10, 17-22 |
| maj-sierpień | 6-9, 17-22 |
| październik | 6-11, 15-22 |

Reszta doby to strefa tańsza. Wszystkie granice na pełnych godzinach. Dla sobót, niedziel i świąt tabela nie podaje godzin; przyjęto cała doba tańsza (pkt 2.2.8) [N].
