# Badanie: pradcast.pl jako źródło danych dla integracji HA (RCE, TGE Fixing 1)

Data badania: 2026-12-02. Zakres: tylko odczyt źródeł publicznych. Klucza API nie generowano (założenie klucza wymaga zgody użytkownika), więc odpowiedzi `/v2/prices` NIE zostały zweryfikowane na żywo.

## Podsumowanie i rekomendacja

**Rekomendacja: warunkowo (jako opcjonalne źródło Fixing 1; nie jako źródło RCE).**

- Fixing 1 (RDN, godzinowo, PLN/MWh): dostępny za darmo przez klucz anonimowy, publikowany po ok. 10:45 (źródło: TGE). Upraszcza to pozyskanie danych (JSON zamiast HTML z TGE), ale to pośrednik prowadzony przez jednoosobową firmę, bez SLA, z młodym API (wersja 0.1.0) i regulaminem zmienianym w dowolnej chwili.
- RCE: `product=rce` istnieje w `/v2/prices`, ale cennik wiąże RCE z planem Pro ("Wkrótce"), a strona RCE pokazuje dla jutra "prognozę modelu", nie dane PSE. Brak dowodu, że darmowy klucz zwraca faktyczne RCE 15-min. PSE bezpośrednio jest lepsze i bez ryzyka pośrednika.
- Warunek: potwierdzić na żywo z kluczem (sekcja "Do zweryfikowania") i użyć pradcast wyłącznie jako opcję/alternatywny backend Fixing 1, z PSE+TGE jako domyślną ścieżką.

## Dane i API

Publiczne REST API: baza `https://api.pradcast.pl`, dokumentacja https://pradcast.pl/dokumentacja-api, OpenAPI https://api.pradcast.pl/openapi.json (UI: `/docs`, wersja 0.1.0).

Endpointy istotne dla integracji (wg OpenAPI):
- `GET /v2/prices?product=f1|f2|rce` + dokładnie jeden selektor dat (`days` 1-7, `date`, albo `from`+`to`). Opcje: `horizons` (`best`/`all`/lista), `include` (np. `actual`), `resolution` (`60` domyślnie lub `15`), `currency` (`PLN` domyślnie lub `EUR`). Odpowiedź `V2PricesResponse`: `product`, `resolution`, `currency`, `as_of`, `fx_rate`, `series[]` (`kind` forecast|actual, `date`, `horizon`, `access` granted|locked, `periods[]` z `start` i `price`, `daily_avg`, `required_tier`). Brak uprawnień do serii = HTTP 200 z `access: "locked"`.
- Starsze: `GET /prices/today`, `/prices/actual`, `/prices/date/{date}?source=tge_fixing1|forecast_model`, `/prices/cheap-hours`, `/ha/sensor`, `/ha/best-window`. `PriceResponse`: `prices[]` z `hour`, `price` (domyślnie PLN/MWh, `unit: MWh`), `price_kwh`, `level`; `daily_avg`, `percentiles`.
- Dokumentacja podaje przykłady curl i Python (nagłówek `X-API-Key: pcast_...`, odczyt `["prices"]`), ale nie zawiera pełnych przykładów JSON.

Dostępność wskaźników:
- TGE Fixing 1: tak (`product=f1`, `source=tge_fixing1`). Rozdzielczość godzinowa, 24 ceny na dobę, PLN/MWh. Aktualizacja po publikacji TGE ok. 10:45 (FAQ: https://pradcast.pl/faq, "pobierane zaraz po publikacji"); stałego opóźnienia strona nie podaje. Przed publikacją API zwraca prognozę modelu własnego, więc trzeba sprawdzać `source`/`kind`. Potwierdzone godzinowe RDN tylko z ostatnich kilku dni.
- RCE: `product=rce` jest tylko wartością enum, spec go nie opisuje. FAQ: RCE to godzinowy wskaźnik PSE, znany ok. 14:00. Strona https://pradcast.pl/rce podaje rozdzielczość godzinową, a dla jutra "prognozę modelu D+1". Cennik (https://pradcast.pl/cennik): Fixing II i RCE poza jutrem należą do planu Pro (jeszcze niedostępnego). Brak potwierdzenia, że faktyczne (nie prognozowane) RCE jest w planie darmowym. `resolution=15` jest w parametrach, ale format 15-min dla cen nie jest opisany (dla `/v2/demand` spec mówi wprost, że kwadranse to profil nałożony na model godzinowy).
- Dziś + jutro: Fixing 1 tak (jutro po ok. 10:45). RCE na jutro: wątpliwe/prognoza.

Test anonimowy: `GET https://api.pradcast.pl/v2/prices?product=f1&date=2026-12-02` zwrócił `403 {"detail":"forbidden"}` (curl bez klucza, domyślny User-Agent). Nie obchodzono tego (regulamin zabrania omijania filtrów User-Agent). 403 może wynikać z braku klucza lub filtra UA. `GET /health` zwraca `{"status":"ok"}`.

## Warunki użycia

Uwierzytelnianie, limity, koszt:
- Klucz `X-API-Key` generowany anonimowo, bez konta i e-maila (`POST /keys/generate`, 5/h na IP), widoczny tylko raz.
- Limity (OpenAPI): anonimowo 60/min i 300/h na IP; dla klucza spec jest niespójny (1000/dzień w sekcji autoryzacji vs 100/h i 500/dzień przy `/keys/generate`). Dokumentacja: limit "znacznie powyżej potrzeb automatyki domowej"; po przekroczeniu HTTP 429 z `Retry-After`. Cache-Control ok. 5 min dla bieżącej doby. Regulamin: wyższe limity wymagają darmowego konta.
- Koszt: dziś darmowe do użytku domowego. Plany Pro/Business "w przygotowaniu", bez cen. Gwarancja: prognoza Fixing I na D+1 "jest i pozostanie darmowa" (cennik); klucz zachowa co najmniej D+1 za darmo (dokumentacja). Dokumentacja dopuszcza ograniczenie lub wyłączenie dostępu anonimowego.

Regulamin (https://pradcast.pl/regulamin, wersja z 5.11.2026):
- Dozwolone: użycie osobiste, niekomercyjne, w tym automatyka domowa. Użycie komercyjne (odsprzedaż, redystrybucja, publikacja na innych stronach, osadzanie w produktach lub usługach) wymaga pisemnej zgody operatora.
- Interpretacja (moja, nie z regulaminu): publiczna integracja open-source, w której każdy użytkownik używa własnego klucza do użytku domowego, wygląda na zgodną. Wspólny klucz, serwer pośredniczący lub cache serwowany innym byłby redystrybucją. Warto zapytać operatora (kontakt@pradcast.pl, odpowiedź zwykle do 14 dni) o jednoznaczną zgodę.
- Zakazy (pkt 7): masowy scraping z pominięciem robots.txt lub udokumentowanego API; systematyczne archiwizowanie historii poza oknem publicznym; użycie treści do trenowania AI/ML bez zgody; omijanie limitów i filtrów User-Agent. Operator może blokować IP.
- Atrybucja: regulamin jej wprost nie wymaga (stopka wymienia TGE, ENTSO-E, PSE, Open-Meteo). Dane surowe RDN i pogodowe podlegają licencjom stron trzecich; kod, model i teksty należą do operatora. Brak jawnej licencji danych (CC/ODbL).
- Brak gwarancji dokładności i SLA; zmiany regulaminu w dowolnej chwili, bez okresu wypowiedzenia.
- robots.txt (https://pradcast.pl/robots.txt) blokuje boty trenujące AI; odpowiedzi API mają nagłówek `x-robots-tag: noai, noimageai`.

## Ryzyka

- Pośrednik: Fixing 1 i RCE są wtórne wobec TGE/PSE, dodatkowy punkt awarii i opóźnienie względem źródła.
- Operator: jednoosobowa działalność "ITLCI - Łukasz Cichorek", Gdynia (regulamin). Projekt bardzo młody: archiwum prognoz od 1.06.2026, spec 0.1.0, repo HA 2 gwiazdki, bez wydań. Brak SLA i strony statusu (znaleziono tylko `/health`). Historii zmian API nie znaleziono.
- Monetyzacja: Pro/Business w przygotowaniu; RCE przypisane do Pro. Ryzyko zamknięcia RCE lub dostępu anonimowego. Gwarantowane za darmo jest tylko D+1 Fixing I.
- Niespójności dokumentacji: limity (500 vs 1000/dzień), brak opisu `rce`/`f1`, wiele endpointów bez schematu odpowiedzi, nieopisane 15-min.
- Ryzyko pomylenia prognozy z ceną faktyczną (trzeba sprawdzać `kind`/`source`).
- Oficjalne repo HA https://github.com/itlci/pradcast-homeassistant (MIT) to na razie pakiet YAML i blueprinty, bez HACS; autor zapowiada własną natywną integrację HACS, więc projekty mogą się pokrywać. README nie wspomina RCE ani Fixing.
- Użytkownik musi wygenerować klucz (PSE nie wymaga klucza, nie stwierdzono).

## Porównanie z PSE+TGE

| Aspekt | pradcast.pl | PSE bezpośrednio + TGE |
|---|---|---|
| RCE | `v2/prices?product=rce`; niepotwierdzone, że faktyczne RCE jest w planie darmowym; strona RCE godzinowo; plan Pro | `https://api.raporty.pse.pl/api/rce-pln` (OData, JSON `value`, pola `rce_pln`, `dtime`, `dtime_utc`, `period`, `business_date`, `publication_ts`; 15-min, 96 rekordów na dobę, `nextLink` do stronicowania). Sprawdzono: dane na 2026-12-02 dostępne, publikacja 2026-12-01 13:45 |
| Fixing 1 | JSON, godzinowo, PLN/MWh, po ok. 10:45 | Strona https://www.tge.pl/energia-elektryczna-rdn?dateShow=DD-MM-YYYY ma tabelę (wiersze `_H01`..`_H24` oraz 15-min; kolumna Fixing I "Kurs [PLN/MWh]"). Brak API/eksportu na stronie; dane płatne przez "Zamów dane" (air.tge.pl). Wymaga parsowania HTML (kruche); regulamin i zastrzeżenia prawne TGE nie zostały sprawdzone |
| Klucz | tak (darmowy) | PSE: nie stwierdzono |
| Warunki | regulamin pradcast, niekomercyjnie, zmienny | PSE: nie znaleziono warunków wykorzystania w źródłach pierwotnych, do ręcznej weryfikacji; TGE: niesprawdzone |
| Stabilność | młody projekt, 1 osoba | PSE: nowa wersja API od 15.06.2025 (źródło wtórne: blog); instytucje |
| Rozdzielczość | 60 min (15 min nieopisane) | RCE 15 min; TGE 60 i 15 min |

Wnioski:
- pradcast upraszcza Fixing 1: tak, eliminuje parsowanie HTML TGE, kosztem zależności od jednoosobowego pośrednika, klucza i zmiennych warunków.
- Jest ryzykowniejszy niż PSE bezpośrednio dla RCE: tak (plan Pro, brak potwierdzonego 15-min, możliwa prognoza zamiast danych, pośrednictwo).
- Sensowna architektura: RCE z PSE; Fixing 1 przez wymienne źródło: domyślnie parser TGE, opcjonalnie pradcast (z kluczem użytkownika).

## Do zweryfikowania (nie ustalono)

1. Czy darmowy klucz zwraca `access: "granted"` i serie `kind: actual` dla `product=rce` i `f1` w `/v2/prices`, oraz jak wygląda odpowiedź dla `resolution=15`. Wymaga wygenerowania klucza (`POST /keys/generate`).
2. Przyczyna 403 dla zapytania anonimowego (brak klucza vs filtr UA).
3. Warunki wykorzystania danych PSE i TGE.
4. Rzeczywiste limity kluczy (500 vs 1000/dzień).

## Źródła

- https://pradcast.pl/ (strona główna; stopka "ITLCI")
- https://pradcast.pl/dokumentacja-api
- https://api.pradcast.pl/openapi.json
- https://pradcast.pl/regulamin
- https://pradcast.pl/cennik
- https://pradcast.pl/faq
- https://pradcast.pl/o-projekcie
- https://pradcast.pl/rce
- https://pradcast.pl/robots.txt
- https://api.pradcast.pl/health oraz `GET /v2/prices` bez klucza (403)
- https://github.com/itlci/pradcast-homeassistant
- https://api.raporty.pse.pl/api/rce-pln
- https://www.tge.pl/energia-elektryczna-rdn?dateShow=02-12-2026
- https://prcwiek.quarto.pub/r-random-code/posts/wind_solar_generation_Poland_reviewed/wind_solar_generation_Poland_reviewed.html (blog, źródło wtórne o API PSE v2)

## Weryfikacja na żywo (2026-12-02, darmowy klucz)

Testowano `GET /v2/prices` z kluczem użytkownika (klucza nie zapisano w repozytorium). Wyniki:

- **Parametr `days=N` liczy dni od D+1** (jutro) do D+N. Dla dzisiejszej doby trzeba użyć `date=YYYY-MM-DD`.
- **Fixing 1 (`product=f1`)**: prognozy D+1, D+2 i D+3 mają `access: granted` na darmowym kluczu. Opublikowany fixing na jutro (`kind: actual`, 24 okresy) jest dostępny po godz. 10:45; dla D+2 i D+3 serie `actual` są puste.
- **RCE (`product=rce`)**: opublikowane RCE (`kind: actual`) jest dostępne na darmowym kluczu, także dla dziś i (po publikacji PSE około 14:00) dla jutra. Z `resolution=15` zwraca 96 okresów 15-min, z domyślnym `resolution=60` 24 okresy. Prognoza RCE na D+1 ma `access: granted` (model `f1_anchor`), a prognozy na **D+2 i D+3 są `locked` (`required_tier: pro`)**.
- **Format**: `series[]` zawiera osobne serie `forecast` (z `horizon`, `model`, w prognozach kwantyle `p10`/`p90`) i `actual` dla tej samej daty. Okresy mają `start` jako lokalny czas `YYYY-MM-DD HH:MM` (bez strefy w polu; strefę trzeba przyjąć jako Europe/Warsaw i obsłużyć zmianę czasu). Cena w PLN/MWh.
- **Limity**: nagłówki `x-ratelimit-limit: 500`, `x-ratelimit-remaining`, `x-ratelimit-reset` (limit dobowy 500 na klucz).
- **403**: wcześniejszy 403 wynikał z domyślnego User-Agenta curl. Z uczciwym, własnym User-Agentem zapytanie bez klucza zwróciło 200, więc integracja musi wysyłać własny `User-Agent`. Dostęp anonimowy działa, ale dokumentacja dopuszcza jego wyłączenie.

## Porównanie Fixing 1: pradcast vs tabela TGE (2026-12-02, zgłoszenie #5)

Metoda: `GET /v2/prices?product=f1&resolution=15&days=1&include=actual` (bez klucza, z własnym `User-Agent`) porównane z tabelą na https://www.tge.pl/energia-elektryczna-rdn?dateShow=02-12-2026 (kolumna Fixing I "Kurs [PLN/MWh]", wiersze `_Qhh:mm`) dla doby dostawy 2026-12-03, odczyt po 14:30.

Wynik:
- **96 z 96 kwadransów identycznych** (maksymalna różnica 0,00 PLN/MWh, po zamianie przecinka dziesiętnego TGE na kropkę). Brak rozbieżności cenowych.
- Godzinowe `resolution=60` pradcast pokrywa się z wierszami `_H01`..`_H24` TGE (np. 921,01 dla pierwszej godziny) i jest średnią czterech kwadransów (921,00, 853,15, 937,87, 972,01).
- Różnica w etykietach, nie w cenach: TGE oznacza kwadrans **czasem końca** (`_Q00:15` to 00:00-00:15, ostatni to `_Q24:00`), pradcast podaje `start` okresu (`00:00`). Przy porównaniu i w ewentualnym parserze TGE trzeba przesunąć o jeden kwadrans.
- Ograniczenia próby: jedna doba, tylko Fixing 1 (RCE nie porównywano z PSE). Dobę zmiany czasu (92/100 okresów) porównano tylko na fixture'ach syntetycznych, nie na żywo.

Ustalenia o API, istotne dla klienta (wszystkie z odpowiedzi na żywo):
- **Bez `include=actual` serwis zwraca wyłącznie serie `forecast`.** Dla `date=` dzisiejszej doby odpowiedź bez tego parametru ma `series: []`. Klient musi wysyłać `include=actual`, inaczej nigdy nie dostanie cen `published`.
- Seria `actual` bez danych ma `access: granted`, brak `periods` i pole `note: "brak danych"`; to brak danych, nie błąd.
- Dostęp anonimowy zwraca serie `actual` dla `date=` i `days=`; nieprawidłowy klucz daje HTTP 401 `{"detail":"Klucz API jest niewazny"}`, a domyślny `User-Agent` curl HTTP 403 `{"detail":"forbidden"}`. `days` powyżej 7 daje HTTP 422.
- Ten sam dzień potrafi mieć w odpowiedzi serie `forecast` i `actual`; klient zostawia `actual`.
