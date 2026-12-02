## Agent skills

### Issue tracker

GitHub Issues (`plebann/energy_prices`, via `gh`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default labels: bug, enhancement, needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

single-context. See `docs/agents/domain.md`.

### External peers

host-only (no external CLIs). See `docs/agents/cross-model.json`.

## Coding standards

- Python 3.13 (zgodnie z aktualnym Home Assistant), adnotacje typów.
- Formatter i linter: `ruff` (konfiguracja w `pyproject.toml`); `ruff format` jest obowiązkowy.
- Nazwy modułów, klas i pól zgodne z `GLOSSARY.md` (Price Source, Provider, Interval, Price Series, Published Price, Forecast Price, Buy Price, Sell Price itd.); nie używaj synonimów z list `_Avoid_`.
- Moduł wyceny i kontrakt providera nie importują `homeassistant`.
- Tekst dla użytkownika (README, specyfikacje) po polsku; kod i komentarze po angielsku.

## Commands

Testy HA działają tylko na Linuksie/WSL (brak `fcntl` na Windows); środowisko: `pip install -r requirements_dev.txt`.

- Testy: `bash scripts/test.sh` (na Windows sam uruchamia się w WSL, venv w `~/.cache/energy_prices/venv`; argumenty trafiają do pytest, np. `bash scripts/test.sh -k fetcher`); na Linuksie/WSL można też `pytest`
- Linter: `ruff check .`
- Format (sprawdzenie): `ruff format --check .`; naprawa: `ruff format .`
- Typy: `mypy` (konfiguracja w `pyproject.toml`, tylko `custom_components`)
- Hook lokalny: `pre-commit install` (ruff, ruff format, mypy przy commicie, testy przy pushu); ręcznie `pre-commit run --all-files`

Pełna bramka (to samo robi CI): lint, format check, testy, plus `hacs/action` i `hassfest` w GitHub Actions.

## SonarCloud

Skan w GitHub Actions (`sonarqube-scan-action` w `ci.yml`, sekret `SONAR_TOKEN`, konfiguracja w `sonar-project.properties`, pokrycie z `coverage.xml`, quality gate przez `sonar.qualitygate.wait`). Automatic Analysis musi być wyłączona w SonarCloud. Wyniki dla PR: `https://sonarcloud.io/api/issues/search?componentKeys=energy_prices&pullRequest=<n>&resolved=false`.

Wyciszanie fałszywych alarmów (np. wymuszona przez HA sygnatura `async_setup_entry`): `# NOSONAR(S1234)` lub `# NOSONAR(S1234, S5678)`, klucze reguł bez prefiksu `python:`, bez tekstu po nawiasie i bez przecinka na końcu (inaczej reguła S7632). Uzasadnienie w osobnym komentarzu linię wyżej. Źródło: https://community.sonarsource.com/t/python-issue-suppression-improvements-nosonar-and-new-rules/145017
