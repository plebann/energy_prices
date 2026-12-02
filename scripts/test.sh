#!/usr/bin/env bash
# Run the test suite the same way everywhere.
#
# Home Assistant needs Linux (no `fcntl` on Windows), so on Windows this script
# re-runs itself inside WSL. Inside Linux it keeps a virtualenv outside the
# repo (~/.cache/energy_prices/venv) and rebuilds it when requirements_dev.txt
# changes. Arguments are passed to pytest; without any it runs the CI command.
#
# WSL_DISTRO=<name> overrides the distribution (default: first one that is not
# docker-desktop).
set -euo pipefail

case "$(uname -s)" in
MINGW* | MSYS* | CYGWIN*)
  export MSYS_NO_PATHCONV=1
  distro="${WSL_DISTRO:-}"
  if [ -z "$distro" ]; then
    distro="$(wsl.exe -l -q | tr -d '\0\r' | grep -v '^docker-desktop' | head -n 1)"
  fi
  [ -n "$distro" ] || { echo "No WSL distribution found" >&2; exit 1; }
  root="$(wsl.exe -d "$distro" -- wslpath -a "$(pwd -W)" | tr -d '\r')"
  exec wsl.exe -d "$distro" --cd "$root" -- bash scripts/test.sh "$@"
  ;;
esac

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv="${ENERGY_PRICES_VENV:-$HOME/.cache/energy_prices/venv}"
python="${PYTHON:-python3.13}"
stamp="$(sha256sum "$repo/requirements_dev.txt" | cut -d' ' -f1)-$("$python" --version)"

if [ ! -x "$venv/bin/python" ] || [ "$(cat "$venv/.stamp" 2>/dev/null)" != "$stamp" ]; then
  echo "Preparing test environment in $venv" >&2
  rm -rf "$venv"
  "$python" -m venv "$venv"
  "$venv/bin/python" -m pip install --quiet --upgrade pip
  "$venv/bin/python" -m pip install --quiet -r "$repo/requirements_dev.txt"
  echo "$stamp" >"$venv/.stamp"
fi

cd "$repo"
if [ "$#" -eq 0 ]; then
  set -- --cov=custom_components --cov-report=term-missing
fi
# Keep bytecode and pytest cache off the Windows mount.
export PYTHONDONTWRITEBYTECODE=1
exec "$venv/bin/python" -m pytest -p no:cacheprovider "$@"
