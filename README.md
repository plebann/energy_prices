# Energy Prices

Integracja [Home Assistant](https://www.home-assistant.io/) (instalowana przez [HACS](https://hacs.xyz/)), która podaje bieżące ceny zakupu i sprzedaży energii elektrycznej w Polsce.

> Status: szkielet pakietu HACS bez funkcji; implementacja w toku. Specyfikacja: [issue #1](https://github.com/plebann/energy_prices/issues/1).

## Funkcje

- Dwa sensory: **cena zakupu** i **cena sprzedaży** (PLN/kWh).
- Dla taryf dwustrefowych (G12, G12w, G12e) trzy dodatkowe sensory, liczone z samej taryfy i czasu, więc działają także przy awarii providera: **strefa taryfy** (`high` lub `low`) oraz **początek** i **koniec strefy pozaszczytowej** (data i godzina, zawsze w przyszłości). Początek odświeża się przy przejściu na strefę `low` (wskazuje wtedy kolejny początek), koniec przy powrocie na `high` (wskazuje koniec następnej strefy `low`). Ciągły przebieg `low` (np. piątek 22:00 do poniedziałku 6:00 w G12w) liczy się jako jedna strefa.
- Atrybuty sensorów z cenami do planowania automatyzacji, jako listy `{time, price}` (format czytany przez EnergyOptimizer; do niego wybierz rozdzielczość godzinową): `prices_today`, `prices_tomorrow`, a przy dłuższym horyzoncie wybranym w konfiguracji także `prices_d2` (horyzont 2 i 3) i `prices_d3` (horyzont 3). `prices` zawiera wszystkie te dni razem. Atrybut `is_forecast` mówi, czy cena bieżącego przedziału to **prognoza modelu**, czy cena opublikowana.
- Źródło ceny wybierane w konfiguracji: **RCE** (Rynkowa Cena Energii) albo **TGE Fixing 1** (Rynek Dnia Następnego).
- **Horyzont planowania:** D+1 (domyślnie) do D+3. Dni, dla których ceny nie są jeszcze opublikowane, są uzupełniane prognozą modelu.
- Taryfy dystrybucyjne PGE: **G11, G12, G12w, G12e** (godziny stref wbudowane w integrację).
- **Wymienny provider cen.** Dane pobiera moduł (provider) za wspólnym kontraktem, więc źródło można podmienić bez zmian w wycenie i sensorach.

## Dane cenowe: pradcast.pl

W pierwszej wersji ceny RCE i TGE Fixing 1 pochodzą z serwisu [pradcast.pl](https://pradcast.pl/) (w tym prognoza modelu dla dni, których ceny nie zostały jeszcze opublikowane).

- **Klucz API jest opcjonalny.** Bez klucza integracja korzysta z dostępu anonimowego, który ma niższe limity i który serwis może ograniczyć lub wyłączyć. Z kluczem masz własny limit. Klucz jest darmowy do użytku osobistego i generowany anonimowo, bez konta, według dokumentacji serwisu: [pradcast.pl/dokumentacja-api](https://pradcast.pl/dokumentacja-api).
- Klucz wpisujesz **w konfiguracji integracji** (pole „Klucz API pradcast"). Każdy użytkownik używa własnego klucza; w repozytorium nie ma klucza wspólnego.
- Klucz możesz dodać lub zmienić później w opcjach integracji. Gdy serwis odrzuci wpisany klucz, Home Assistant poprosi o ponowne uwierzytelnienie.
- Regulamin pradcast dopuszcza użycie osobiste, niekomercyjne. Użycie komercyjne wymaga zgody operatora serwisu.
- Pradcast to młody serwis prowadzony przez jedną firmę, bez SLA. Dlatego provider jest wymienny; kolejni providerzy (np. API PSE dla RCE, strona TGE dla Fixing 1) mogą zostać dodani później.

## Jak liczymy ceny

**Zakup (brutto):**

```
(min(cena energii, limit) + marża + akcyza + dystrybucja) × 1,23
```

- `limit`: opcjonalna maksymalna cena energii, obcina tylko składnik energii.
- `marża`: marża sprzedawcy (netto, PLN/kWh), dodawana po limicie.
- `akcyza`: netto, PLN/kWh; domyślnie stawka dla gospodarstw domowych (5 zł/MWh).
- `dystrybucja`: jedna wartość (G11) albo dwie (G12, G12w, G12e: strefa droższa i tańsza), netto.
- `1,23`: VAT 23%.

**Sprzedaż:**

```
cena źródła × 1,23
```

Dodatek 23% dla prosumenta, bez VAT, marży i akcyzy. Opcjonalna flaga obcina cenę sprzedaży do 0, gdy cena źródła jest ujemna.

## Instalacja (HACS)

1. W HACS dodaj to repozytorium jako repozytorium niestandardowe (typ: Integration).
2. Zainstaluj integrację **Energy Prices** i zrestartuj Home Assistant.
3. Dodaj integrację w *Ustawienia → Urządzenia i usługi* i przejdź przez konfigurację (klucz API pradcast jest opcjonalny, patrz wyżej). Integrację można dodać tylko raz.

## Konfiguracja

| Pole | Opis |
| --- | --- |
| Klucz API pradcast | opcjonalny; klucz do serwisu pradcast.pl, sprawdzany przy zapisie, jeśli wpisany |
| Źródło ceny | RCE albo TGE Fixing 1 |
| Rozdzielczość | godzinowa (domyślnie) albo 15-minutowa; godzina to średnia czterech kwadransów wskaźnika, a wzory (limit, marża, akcyza, dystrybucja) liczone są na tej średniej |
| Horyzont planowania | 1 do 3 dni do przodu (D+1 do D+3), domyślnie 1 |
| Taryfa | G11, G12, G12w lub G12e; można ją zmienić w opcjach integracji (kolejny krok pyta wtedy o jedną lub dwie ceny dystrybucji) |
| Dystrybucja | jedna lub dwie wartości netto (PLN/kWh), zależnie od taryfy |
| Marża sprzedawcy | netto, PLN/kWh |
| Akcyza | netto, PLN/kWh (domyślnie 0,005) |
| Maksymalna cena energii | opcjonalnie, PLN/kWh |
| Obcinanie sprzedaży do 0 | flaga dla ujemnych cen |

Pole wyboru providera pojawi się dopiero, gdy integracja będzie obsługiwać więcej niż jednego.

## Rozwój

Wymagany Python 3.13 (zgodny z aktualną wersją Home Assistant). Testy używają `pytest-homeassistant-custom-component`, które wymaga Linuksa lub WSL (Home Assistant nie działa natywnie na Windows, brakuje modułu `fcntl`).

Linux / WSL:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements_dev.txt
```

Polecenia (CI uruchamia te same, plus `hacs/action` i `hassfest`):

```bash
ruff check .
ruff format --check .
pytest
```

Formatowanie: `ruff format .`

Badanie serwisu pradcast: [docs/research/pradcast.md](docs/research/pradcast.md).

## Licencja

Zobacz plik [LICENSE](LICENSE).
