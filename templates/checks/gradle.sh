#!/usr/bin/env bash
# Checks for a Java or Kotlin project built with Gradle.
# Copy to scripts/checks.sh and run from the project root.
# Expects:
#   - the Gradle wrapper (gradlew, executable, and gradle/wrapper/) in git
#   - linters (Checkstyle, Spotless, ...) set up as plugins that add themselves to "check"
# The lint step is "check" without the "test" task. Other test tasks that are part of "check",
# such as integration tests, run in it too. Compiling is the type check.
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

run "lint" ./gradlew --console=plain check -x test
run "tests" ./gradlew --console=plain test
run "build" ./gradlew --console=plain assemble
