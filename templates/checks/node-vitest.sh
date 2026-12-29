#!/usr/bin/env bash
# Checks for a TypeScript project tested with Vitest (Vite, React, ...).
# Copy to scripts/checks.sh and run from the project root, after npm ci.
# Expects:
#   - package.json scripts: "lint" and "build"
#   - devDependencies: typescript and vitest
#   - tsconfig.app.json (Vite's template) or tsconfig.json, covering the source files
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

# In Vite's template tsconfig.json only lists references, so checking it would check nothing.
TSCONFIG=tsconfig.json
if [ -f tsconfig.app.json ]; then TSCONFIG=tsconfig.app.json; fi

run "lint" npm run lint
run "type check" npx --no -- tsc --noEmit -p "$TSCONFIG"
run "tests" npx --no -- vitest run
run "build" npm run build
