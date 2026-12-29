#!/usr/bin/env bash
# Checks for a Python project tested with pytest.
# Copy to scripts/checks.sh and run from the project root, with the environment active.
# In the factory, set "stack" in factory.config.json: toolchain "python", and an "install" command
# that installs everything listed below.
# Expects:
#   - pyproject.toml, with the ruff, mypy and pytest settings if the defaults don't fit
#   - installed: the project's dependencies, ruff, mypy, pytest and, for a package, build
#   - [build-system] in pyproject.toml if the project is a package. An app without it has
#     nothing to build, so the build is skipped.
set -euo pipefail
export NO_COLOR=1

STEP=setup
SUMMARY=""

# run <name> <command...>: a failing command ends the script (set -e), and the trap reports it.
run() {
  STEP=$1
  shift
  printf '\n== %s: %s\n' "$STEP" "$*"
  "$@"
  SUMMARY+="PASS  $STEP"$'\n'
}

summary() {
  local code=$?
  printf '\n== Summary\n%s' "$SUMMARY"
  if [ "$code" -eq 0 ]; then
    echo "PASS: all checks passed"
  else
    echo "FAIL  $STEP"
    echo "FAIL: stopped at $STEP (exit code $code), later steps did not run"
  fi
}
trap summary EXIT

run "lint" python3 -m ruff check .
run "type check" python3 -m mypy .
run "tests" python3 -m pytest
if grep -q '^\[build-system\]' pyproject.toml; then
  # Built outside the project, so no dist/ is left behind.
  run "build" python3 -m build --outdir "$(mktemp -d)"
else
  SUMMARY+="SKIP  build (no [build-system] in pyproject.toml)"$'\n'
fi
