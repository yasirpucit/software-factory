#!/usr/bin/env bash
# Checks for a Rust project built with Cargo.
# Copy to scripts/checks.sh and run from the project root.
# Expects:
#   - Cargo.toml in the project root, and Cargo.lock in git (--locked fails if it is out of date)
#   - the clippy and rustfmt components
# Clippy also type-checks the code and the tests, so there is no separate type check.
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

run "format" cargo fmt --all --check
run "lint" cargo clippy --workspace --all-targets --locked -- -D warnings
run "tests" cargo test --workspace --locked
run "build" cargo build --workspace --locked
