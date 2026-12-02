#!/usr/bin/env bash
# Claude Code Stop hook: run the tests when Python code changed and hand
# failures back to the agent (exit 2) so it fixes them before finishing.
#
# - Reads the hook JSON from stdin; a second stop in a row (stop_hook_active)
#   is let through, so a stubborn failure cannot loop forever.
# - Skips the run when no Python/requirements/pyproject file has changed.
# - pytest exit 1 (failures) or 2 (collection error, e.g. broken import) block;
#   any other non-zero code is an environment problem (WSL down) and is only reported.
set -uo pipefail

if grep -q '"stop_hook_active"[[:space:]]*:[[:space:]]*true' <(cat); then
  exit 0
fi

cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 0

changed="$(git status --porcelain 2>/dev/null | grep -E '\.py$|requirements_dev\.txt|pyproject\.toml' || true)"
[ -n "$changed" ] || exit 0

output="$(bash scripts/test.sh -q 2>&1)"
code=$?
[ "$code" -eq 0 ] && exit 0

printf '%s\n' "$output" | tail -n 40 >&2
if [ "$code" -eq 1 ] || [ "$code" -eq 2 ]; then
  echo "Tests failed (scripts/test.sh). Fix them before finishing." >&2
  exit 2
fi
echo "Could not run the tests (exit code $code); not blocking." >&2
exit 0
