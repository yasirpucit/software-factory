#!/usr/bin/env bash
# Checks for a Go project.
# Copy to scripts/checks.sh and run from the project root.
# Expects:
#   - go.mod in the project root, and go and gofmt on the PATH
#   - the Go files in git (a new file counts too, unless it is ignored)
# "go vet" also type-checks the code and the tests, so there is no separate type check.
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

# gofmt only lists the files it would change, so a list means a failure.
check_format() {
  local files
  files=$(git ls-files -z --cached --others --exclude-standard --deduplicate -- '*.go' ':(exclude,glob)**/vendor/**' \
    | while IFS= read -r -d '' file; do if [ -f "$file" ]; then gofmt -l "$file"; fi; done)
  if [ -n "$files" ]; then
    printf 'Not formatted, run gofmt -w on:\n%s\n' "$files"
    return 1
  fi
}

run "format" check_format
run "lint" go vet ./...
run "tests" go test ./...
run "build" go build ./...
