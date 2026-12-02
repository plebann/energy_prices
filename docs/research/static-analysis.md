# Badanie: dodatkowe statyczne kontrole kodu dla integracji HA (HACS)

Data badania: 2026-12-02. Znaczniki: [F] fakt zaobserwowany w źródle pierwotnym lub w uruchomieniu na tym repo, [W] wniosek, [R] rekomendacja.

Stan repo [F]: `pyproject.toml` wybiera ruff `E,F,W,I,UP,B,SIM,RUF` (ruff 0.17.6, `target-version = "py313"`); CI (`.github/workflows/ci.yml`) uruchamia `ruff check`, `ruff format --check`, `pytest --cov`, `hacs/action@main` z `ignore: brands` oraz `home-assistant/actions/hassfest@master`; brak mypy/pyright, pre-commit, codespell; `sonar-project.properties` tylko wskazuje `sonar.sources/tests` (SonarCloud Automatic Analysis, bez skanu w CI); `requirements_dev.txt` przypina tylko `pytest-homeassistant-custom-component==0.13.316` i `ruff==0.17.6`. Kod: 13 plików, ok. 1340 linii w `custom_components/energy_prices`; moduły czyste (`pricing`, `provider`, `price_series`, `tariff`, `registry`) nie importują `homeassistant` [F, grep].

## Metoda i ograniczenia

Źródła pierwotne: `home-assistant/core` (gałąź `dev`, commit b3eaf15, 2026-12-02: `pyproject.toml`, `.pre-commit-config.yaml`, `mypy.ini`, `script/hassfest/*`), `ludeeus/integration_blueprint` (commit z 2026-07-19), `hacs/integration` (`validate/brands.py`), dokumentacja HA (przeniesiona z developers.home-assistant.io na contributors.home-assistant.io; stare URL-e dają 301), docs.astral.sh/ruff, mypy.readthedocs.io, pyright `docs/configuration.md`. Dodatkowo uruchomiłem narzędzia na tym repo (bez zmiany repo; narzędzia zainstalowane do katalogu tymczasowego, Python 3.13.13, homeassistant 2026.2.3 z `.venv`): mypy 2.4.1, codespell 2.4.3, bandit 1.9.4, vulture (najnowszy z PyPI), ruff 0.17.6. Nie uruchamiałem pyright (brak w środowisku; opis tylko z dokumentacji). Nie weryfikowałem priorytetów w społecznościowych repo custom integrations poza blueprintem.

## 1. Typowanie: mypy / pyright

**Jak konfiguruje to HA core [F]** (`mypy.ini` generowany przez hassfest, https://github.com/home-assistant/core/blob/dev/mypy.ini): `check_untyped_defs`, `disallow_untyped_defs`, `disallow_incomplete_defs`, `disallow_untyped_calls`, `disallow_untyped_decorators`, `disallow_subclassing_any`, `warn_return_any`, `warn_unreachable`, `warn_unused_ignores`, `warn_redundant_casts`, `strict_equality`, `no_implicit_optional`, `local_partial_types`; dodatkowe kody błędów `deprecated, explicit-override, ignore-without-code, redundant-self, truthy-bool, truthy-iterable`; `disable_error_code = annotation-unchecked, import-not-found, import-untyped`. Pełne ścisłe sprawdzanie jest per-integracja przez plik `.strict-typing` (reguła jakości Platinum „strict-typing", https://contributors.home-assistant.io/core/quality-scale/strict-typing/). Dokumentacja tej reguły nie mówi nic o integracjach własnych; dotyczy repo core [F].

**Czy `homeassistant` jest użyteczny dla integracji własnej [F]**: pakiet `homeassistant` zawiera `py.typed` (sprawdzone w `.venv/Lib/site-packages/homeassistant/py.typed`), więc mypy czyta jego typy bez osobnych stubów (mechanizm PEP 561, https://mypy.readthedocs.io/en/stable/running_mypy.html). Pakiety bez `py.typed` dają `import-untyped` i typ `Any`.

**Wynik uruchomienia na tym repo [F]**:

| Konfiguracja | Wynik |
|---|---|
| `mypy custom_components` (domyślna) | 0 błędów, 13 plików, ok. 10 s (zimny cache) |
| `--strict --warn-unreachable` + `deprecated, ignore-without-code, truthy-bool` | 0 błędów |
| to samo + `explicit-override` | 9 błędów, wszystkie „brak `@override`" (provider `pradcast`, `config_flow`, `coordinator`, `sensor`) |
| `mypy tests` (domyślna) | 10 błędów w `tests/provider_harness.py` i `tests/test_ha_integration.py` (m.in. `import-untyped` dla `pytest_homeassistant_custom_component.common`, `attr-defined` dla `Provider`) |

[W] Kod produkcyjny jest już czysty pod ścisłym mypy w stylu HA; koszt wejścia jest więc głównie konfiguracyjny. Testy to osobna sprawa: ich typowanie nie ma wartości porównywalnej, a plugin testowy nie jest otypowany; HA core sprawdza mypy tylko `homeassistant/` i `packages/`, nie `tests/` (pre-commit core: `files: ^(homeassistant|packages/pylint-home-assistant)/...`).

**Friction [W]**: mypy musi działać w środowisku z zainstalowanym `homeassistant` (to już jest w `requirements_dev.txt` pośrednio przez `pytest-homeassistant-custom-component`), więc nie potrzeba dodatkowego zależności poza `mypy`. Wersja `homeassistant` jest wyznaczona przez wersję pluginu (`0.13.316` ↔ 2026.2.x), a `hacs.json` wymaga `homeassistant: 2026.2.0` — spójne. Przy każdej aktualizacji HA pojawiają się nowe błędy typów (koszt utrzymania, mały przy 1,3 tys. linii).

**pyright [F/W]**: tryby `off/basic/standard/strict`, domyślny `standard` (https://github.com/microsoft/pyright/blob/main/docs/configuration.md). HA core używa mypy, nie pyright; narzędzia HA (hassfest generuje `mypy.ini`) są pod mypy [F]. [W] Dwa type checkery to nadmiar; pyright przydaje się tylko jako wsparcie w edytorze (Pylance), nie jako bramka CI.

**Niewarte zachodu [W]**: `explicit-override` (wymóg HA core, 9 miejsc do dekorowania `@override`; zysk mały w małym kodzie), strict dla `tests/`.

## 2. Dodatkowe zestawy reguł ruff

**Co włącza HA core [F]** (https://github.com/home-assistant/core/blob/dev/pyproject.toml, `[tool.ruff.lint]`): `A001, ASYNC, B, BLE, C, COM818, D, DTZ003/004/011, E, F, FLY, FURB, G, I, INP, ISC, ICN, LOG, N804-806/815, PERF, PGH, PIE, PL, PT, PTH, PYI, RET, RSE, RUF, SIM, SLF, SLOT, T100, T20, TC, TID, TRY, UP`, z bardzo wąskim wyborem reguł `S` (np. S102, S307, S608; nie całe `S`). Ignorowane m.in. `E501`, `PLR0911/0912/0913/0915/0917`, `PLR2004`, `PT011`, `PT018`, `RUF012`, `SIM102/103/108/115`, `TC001-003`, `TRY003`, `TRY400`, `B008`, `ASYNC109/110`. Zauważalnie: HA **nie** włącza `ANN` (typy wymusza mypy), ani `EM`, `ARG`, `ERA`, `C4` osobno (jest przez `C`), ani `FA`.

**Blueprint [F]** (https://github.com/ludeeus/integration_blueprint/blob/main/.ruff.toml): `select = ["ALL"]` z ignorem `ANN401, D203, D212, COM812, ISC001`, `max-complexity = 25`, `pytest fixture-parentheses = false`; w CI tylko `ruff check` + `ruff format --check` i hassfest/HACS. Blueprint nie ma mypy ani pre-commit [F, drzewo repo].

**Pomiar na tym repo [F]** (ruff 0.17.6, `--isolated`, py313):

- `select = ALL` (bez D, COM812, ISC001): 393 wyniki, z tego 217 to `S101` (assert w testach), 54 `PLR2004`, 19 `TRY003`, 21 `EM101/102` itd. [W] szum prawie w całości do wyłączenia.
- Zestaw w stylu HA core (lista powyżej z jego ignore, na `custom_components` i `tests`): tylko 19 wyników: 12 `TID252` (importy względne w `providers/pradcast.py`; core ma to wyłączone dla komponentów, a import względny jest normą w integracjach własnych), 3 `TRY301`, 2 `SLF001`, 1 `PLC0415` (import wewnątrz funkcji), 1 `PYI034`.
- `ANN` (przebieg na całym repo, bez podziału na katalogi): 7x `ANN401` (`Any`), 7x `ANN001`, 3x `ANN201/202`; w `custom_components` potwierdzone m.in. `ANN401` w `providers/pradcast.py:90,143`, pozostałe zapewne w testach (nie rozdzielałem).
- `S` w `custom_components`: 0 wyników. `D` (docstringi, styl google): 18 wyników w `custom_components` (9 `D102`, 6 `D107`, 2 `D105`, 1 `D104`).
- `DTZ`: `DTZ001` x3 i `DTZ007` x1 (`providers/pradcast.py:194` `strptime` bez `%z`; w zawartości projektu strefa jest istotna — to najbardziej merytoryczne znalezisko z DTZ, do ręcznej oceny).

**Które warto wziąć [R/W]**: `ASYNC` (integracja jest async; core włącza), `PT` (testy pytest), `C4`/`C` , `PIE`, `RET`, `PERF`, `PL` z ignorem jak w core, `TRY`, `G`/`LOG`, `PTH`, `DTZ`, `T20`, `TID`, `PYI`, `FURB`, `BLE`, `N`, `SLF` (z wyjątkiem testów). To jest „profil HA core". Pokrycie rozszerza kontrolę o błędy semantyczne przy ok. 19 wynikach do przejrzenia.
**Nie warto [W]**: `ANN` (mypy robi to dokładniej, a HA też go nie włącza), `D` (wymusza docstringi w komentarzach po angielsku przy kodzie, którego styl projekt nie narzucił; core włącza, ale to koszt bez korzyści dla jednego autora), `EM`, `ERA`, `COM`, `CPY`, `S` w całości (patrz bandit), `FA` (dla `py313` bez znaczenia; nie sprawdzałem reguł `FA` wprost w kodzie, wniosek z wersji docelowej).

## 3. pre-commit

HA core [F] (https://github.com/home-assistant/core/blob/dev/.pre-commit-config.yaml): `ruff-check --fix`, `ruff-format`, `codespell` (z `--ignore-words-list=...hass...`), `zizmor` (audyt workflow GitHub Actions), `check-json`, `no-commit-to-branch`, `yamllint`, `prettier`, lokalnie `mypy`, `pylint`, `gen_requirements_all`. Blueprint [F]: brak `.pre-commit-config.yaml`; zamiast tego `scripts/lint` (`ruff format . && ruff check . --fix`). [W] Dla jednego autora i CI, które już robi lint/format, pre-commit daje tylko szybszą pętlę zwrotną lokalnie; mały koszt (jeden plik, `pre-commit install`), ale to drugi punkt prawdy o wersjach (ruff w `requirements_dev.txt` i w hooku — core utrzymuje te same `v0.17.6`). Opcjonalne, nie bramka.

## 4. hassfest i HACS action

**hassfest [F]** (https://github.com/home-assistant/core/blob/dev/script/hassfest/plugins.py): wtyczki dla integracji: `application_credentials, bluetooth, brand_images, codeowners, conditions, config_schema, dependencies, dhcp, icons, integration_info, integration_type, json, labs, lorawan, manifest, mqtt, quality_scale, requirements, services, ssdp, translations, triggers, usb, zeroconf, config_flow`; wtyczki „core" (`core_files`, `mypy_config`, `docker`, `sensor`, `device_classes` itd.) są dla repo core i przy kontroli pojedynczych integracji są pomijane (`load_plugins`: `INTEGRATION_PLUGINS if config.specific_integrations`). Akcja uruchamia kontener `ghcr.io/home-assistant/hassfest` (https://github.com/home-assistant/actions/blob/master/hassfest/action.yml). [W] hassfest waliduje `manifest.json` (w tym klucze wymagane dla integracji własnych: `version`, `issue_tracker`, `documentation`), `strings.json`/tłumaczenia, `services.yaml`, `icons.json` — nie robi analizy kodu Pythona ani typów. Już jest w CI — nic do dodania poza przypięciem (patrz niżej).

**HACS action [F]** (https://hacs.xyz/docs/publish/action/): sprawdzenia wyłączalne przez `ignore`: `archived, brands, description, hacsjson, images, information, issues, license, topics`; dla wydań sprawdza ostatnie wydanie, bez wydań gałąź domyślną. Ostatni tag akcji to `22.5.0` z 2022-05-28 [F, `gh api repos/hacs/action/releases/latest`], więc `@main` w CI jest ruchomym odniesieniem.

**Brands [F]**: od HA 2026.3 integracje własne mogą dostarczać obrazy marki w `custom_components/<domain>/brand/` (`icon.png`, `logo.png`, warianty dark i `@2x`), serwowane przez API HA i mające pierwszeństwo przed repo brands (https://developers.home-assistant.io/blog/2026/02/24/brands-proxy-api, https://contributors.home-assistant.io/core/integrations/file-structure/). Walidator HACS (`hacs/integration`, `custom_components/hacs/validate/brands.py`) przechodzi, jeśli istnieje `custom_components/<domain>/brand/icon.png`; w przeciwnym razie sprawdza `brands.home-assistant.io/domains.json`. [W] Wystarczy dodać `custom_components/energy_prices/brand/icon.png` (i `logo.png`), aby usunąć `ignore: brands` z CI; `hacs.json` ma `homeassistant: 2026.2.0`, a funkcja jest od 2026.3, więc starsze HA nie pokaże ikony (nie psuje to działania). Nie zweryfikowałem, czy wtyczka `brand_images` hassfest wymusza coś dla integracji własnych (kod tej wtyczki jest w osobnym pakiecie `hassfest`, nie w core).

## 5. bandit i ruff `S`

[F] W `custom_components` bandit 1.9.4 (`-r`) zgłosił 0 wyników; ruff `S` także 0. HA core nie uruchamia bandit; z `S` bierze tylko wybrane reguły (lista w sekcji 2). Ruff `S` jest przeniesieniem reguł bandit (https://docs.astral.sh/ruff/rules/, flake8-bandit; reguły S401-S415 w preview). [W] Osobny bandit jest zbędny (drugie narzędzie, te same klasy błędów, 0 trafień); jeśli ktoś chce, wystarczy wąski `S` jak w core (`S102, S307, S608` + `S3xx` XML) w `select`. W `tests` pełne `S` generuje szum (`S101`).

## 6. vulture / martwy kod

[F] vulture (`--min-confidence 60`) zgłosił ok. 20 pozycji, wszystkie to fałszywe alarmy: klasy i metody wywoływane przez HA (`async_step_user`, `_async_update_data`, `async_setup_entry`, właściwości encji), pola dataclass, `unregister_provider`/`provider_ids` (używane w testach). [W] W kodzie opartym o callbacki frameworka vulture wymaga whitelisty; zysk przy 1,3 tys. linii jest niewielki, a ruff `F401/F841`/`ARG` już łapie nieużywane importy/zmienne/argumenty. Pominąć.

## 7. codespell

[F] codespell 2.4.3 na `custom_components tests docs README.md GLOSSARY.md` daje fałszywe trafienia: `TGE` (Towarowa Giełda Energii) i polski tekst („te") oraz `hass` (konwencja HA; core wpisuje `hass` do `--ignore-words-list`). [W] Dokumenty są po polsku, więc codespell tylko na `custom_components` i `tests` z `ignore-words-list=hass,tge` miałby sens, ale to niska wartość (komentarze po angielsku, ~1,3 tys. linii). Opcjonalne.

## 8. YAML/JSON, manifest, tłumaczenia

[F] HA core używa `check-json`, `yamllint`, `prettier` w pre-commit. [W] Dla tego repo manifest i `strings.json`/`translations/*.json` są już walidowane przez hassfest (wtyczki `manifest`, `translations`, `json`); `check-json` z pre-commit-hooks to jedyny tani dodatek lokalny. `yamllint` ma sens tylko dla `ci.yml`; `zizmor` (audyt workflow, core) jest wartościowszy: wskaże niebezpieczne wzorce (brak `permissions`, niepinowane akcje).

## 9. Dependabot / Renovate

[F] `.github/dependabot.yml` w repo jest szablonem z `package-ecosystem: ""` (pusty) [obserwacja pliku]. [W] Taka konfiguracja jest najpewniej nieważna lub nic nie aktualizuje (nie sprawdzałem dokumentacji GitHub ani zakładki Dependabot). Blueprint ma `_dependabot.yml` (wyłączony) i `renovate.json` z `config:best-practices`, `minimumReleaseAge: 3 days`, `osvVulnerabilityAlerts` i wyłączeniem aktualizacji pakietu `homeassistant` (bo musi pasować do `hacs.json`) [F]. Blueprint przypina akcje do SHA (`actions/checkout`, `hacs/action@...22.5.0`, hassfest) i ustawia `permissions: {}` [F]; CI tego repo używa `@v4`, `@main`, `@master` bez `permissions`. [W] Naprawa dependabota (ekosystemy `pip` i `github-actions`) to ok. 10 linii; zalecane wyłączenie aktualizacji `pytest-homeassistant-custom-component` w grupie z HA lub grupowanie, bo jego wersja determinuje wersję HA, a ta musi zgadzać się z `hacs.json`.

## 10. SonarCloud (tylko zakres wspólny)

[F] `sonar-project.properties` ustawia tylko `sonar.sources/tests/sourceEncoding` (Automatic Analysis, bez pokrycia). [W] Nakłada się na ruff (`B`, `SIM`, `PL`) i bandit/`S` w zakresie code smells i podatności; nie zastępuje typowania ani hassfest. Brak potrzeby zmian; jeśli kiedyś import pokrycia, wymagałby trybu CI zamiast Automatic Analysis (nie sprawdzałem dokumentacji Sonar).

## Dowody przeciwne (kiedy nie warto)

- Core włącza tak wiele reguł, bo ma tysiące integracji i wielu autorów; blueprint (oficjalny szablon dla custom integrations) ma tylko ruff (`ALL`) i hassfest/HACS, bez mypy [F]. Czyli brak mypy nie jest odchyleniem od normy dla integracji własnych.
- `ruff ALL` na tym repo daje 393 wyniki, głównie szum (217 `S101`) [F]; adopcja bez skrojonego ignore jest kosztowna.
- mypy: 0 błędów dziś, ale utrzymanie przy każdym wydaniu HA może generować zmiany niezwiązane z logiką (inferencja).
- vulture/bandit/pre-commit: marginalna wartość dla ~1,3 tys. linii, jednego autora i CI.

## Rekomendacja (priorytety)

1. **Teraz, niski koszt** [R]: (a) naprawić `.github/dependabot.yml` (`pip`, `github-actions`; grupowanie HA/plugin); (b) rozszerzyć `select` ruff do profilu HA core z jego ignore (rozwiązanie: `ASYNC, B, BLE, C4/C, DTZ, FURB, G, LOG, N, PERF, PIE, PL, PT, PTH, PYI, RET, SLF, T20, TID, TRY` + wąskie `S`), z per-file-ignores: `tests/**` (`SLF001`, `PLR2004`, `S101`), `TID252` wyłączone dla `custom_components/**` (relative imports); ok. 19 miejsc do przejrzenia lub ignore, głównie `DTZ007` w `providers/pradcast.py:194` do ręcznej oceny. Wysiłek: 1-2 h.
2. **Teraz, średni koszt** [R]: mypy w CI na `custom_components` z konfiguracją w stylu HA (strict-ish flagi z tabeli bez `explicit-override`, `disable_error_code = import-untyped`, bez `tests/`). Dziś 0 błędów, ok. 10 s w CI. Krok `mypy custom_components` w `lint-and-test` po `pip install -r requirements_dev.txt` plus `mypy==<wersja>` w `requirements_dev.txt`. Wysiłek: 30-60 min.
3. **Higiena CI** [R]: dodać `permissions: {}`/`contents: read`, przypiąć akcje do SHA (dependabot je aktualizuje); rozważyć `zizmor`. Dodać `brand/icon.png` i `logo.png` i usunąć `ignore: brands`.
4. **Opcjonalnie** [R]: pre-commit z `ruff-check`, `ruff-format`, `check-json` (i `codespell` z `hass,tge`), tylko jeśli wygoda lokalna jest ważna.
5. **Pominąć** [R]: pyright jako bramka, bandit, vulture, `ANN`, `D`, `explicit-override`, mypy dla `tests`, yamllint, Renovate (jedno narzędzie do aktualizacji wystarczy).

## Pytania otwarte

- Czy kod ma docelowo spełniać regułę jakości „strict-typing" (Platinum)? Dotyczy ona repo core, ale „strict" mypy z sekcji 1 już dziś przechodzi.
- Czy hassfest dla integracji własnych wymusza wtyczkę `brand_images` (nie zweryfikowano)?
- Czy do tej samej listy dodać regułę zgodności `pytest-homeassistant-custom-component` z `hacs.json` (np. skrypt w CI)? Dziś zgodność jest tylko ręczna.
- Czy w teście typów włączyć `tests/` w późniejszym etapie (10 błędów, w tym brak typów w pluginie testowym)?
