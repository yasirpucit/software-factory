#!/usr/bin/env bash
# Checks for a NestJS project tested with Jest.
# Copy to scripts/checks.sh and run from the project root, after npm ci.
# Expects:
#   - package.json scripts: "lint" (it must call eslint last, see below) and "build"
#   - devDependencies: typescript, jest and an ESLint config
#   - a Jest config in package.json or jest.config.*, and tsconfig.json
# Runs the unit tests only, not test:e2e, which usually needs a database.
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

# Nest's default lint script has --fix, which would change files and hide problems.
run "lint" npm run lint -- --no-fix
# Unlike the build, this also covers the test files.
run "type check" npx --no -- tsc --noEmit --incremental false -p tsconfig.json
run "tests" npx --no -- jest --ci
run "build" npm run build
