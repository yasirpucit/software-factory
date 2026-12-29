#!/usr/bin/env bash
# Installs the software factory in a project. Run it inside the project's git repository:
#
#   curl -fsSL https://raw.githubusercontent.com/yasirpucit/software-factory/v0/install.sh -o /tmp/install-factory.sh
#   bash /tmp/install-factory.sh --dry-run
#   bash /tmp/install-factory.sh
#
# It commits the factory's files to a new branch and pushes nothing. If gh is logged in, it also
# creates the factory's labels and the factory-reports branch on GitHub.
# Needs git and python3 (3.9 or newer); gh is optional. See INSTALL.md.
set -euo pipefail

REPO_URL=${SOFTWARE_FACTORY_REPO:-https://github.com/yasirpucit/software-factory}
DOCS=https://github.com/yasirpucit/software-factory/blob
BRANCH=install-software-factory
REPORTS=factory-reports

usage() {
  cat <<'USAGE'
Usage: install.sh [--ref REF] [--dry-run] [--yes] [--with-examples]

  --ref REF        the version to install: a tag, branch or full commit SHA (default: v0)
  --dry-run        only print what would happen
  --yes            don't ask for confirmation
  --with-examples  also copy the example agent rules to .factory/agents/
USAGE
}

say() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- the steps

# The engine at the wanted version goes to $ENGINE. Works for tags, branches and commits.
download() {
  git init -q "$ENGINE"
  GIT_TERMINAL_PROMPT=0 git -C "$ENGINE" fetch -q --depth 1 "$REPO_URL" "$REF" \
    || die "could not download '$REF' from $REPO_URL"
  git -C "$ENGINE" -c advice.detachedHead=false checkout -q FETCH_HEAD
  [ -f "$ENGINE/factory/installer/detect.py" ] \
    || die "'$REF' is an older version without the installer. Pick a newer one with --ref"
  VERSION="$REF ($(git -C "$ENGINE" rev-parse --short HEAD))"
}

# Puts every file to install in $OUT, at the path it will have in the project.
prepare() {
  python3 "$ENGINE/factory/installer/detect.py" . > "$TMP/stack.json"
  python3 "$ENGINE/factory/installer/generate_checks.py" "$OUT" --version "$VERSION" < "$TMP/stack.json" >/dev/null
  python3 "$ENGINE/factory/installer/generate_config.py" --ref "$REF" < "$TMP/stack.json" > "$OUT/factory.config.json"

  mkdir -p "$OUT/.github/workflows"
  local file
  for file in "$ENGINE"/templates/callers/*.yml; do
    # The workflows and the scripts they use must be the same version.
    sed -e "s|\(uses: .*\)@v0\$|\1@$REF|" -e "s|\(factory_ref:\) v0\$|\1 $REF|" "$file" \
      > "$OUT/.github/workflows/${file##*/}"
  done

  if [ "$EXAMPLES" = true ]; then
    mkdir -p "$OUT/.factory/agents"
    cp "$ENGINE"/templates/project/.factory/agents/*.md "$OUT/.factory/agents/"
  fi
}

ignored() { git -c core.excludesFile=/dev/null check-ignore -q --no-index "$1"; }

# The .gitignore lines that are missing: a run's working files must be ignored, but not the
# project's rules for the agents.
gitignore_lines() {
  if ignored .factory/issue.md && ! ignored .factory/agents/intake.md; then return; fi
  # If the folder itself is ignored, git doesn't look inside until it is included again.
  if ignored .factory/; then say '!.factory/'; fi
  say '.factory/*'
  say '!.factory/agents/'
}

# Decides what happens to each file: NEW (commit it), SUGGESTED (write it next to the project's own).
plan_files() {
  NEW=() SUGGESTED=()
  local file
  while IFS= read -r file; do
    if [ ! -e "$file" ] && [ ! -L "$file" ]; then
      NEW+=("$file")
    elif cmp -s "$OUT/$file" "$file"; then
      say "  unchanged  $file"
    elif [ "$file" = factory.config.json ]; then
      say "  kept       $file (it already exists)"
    else
      SUGGESTED+=("$file")
    fi
  done < <(cd "$OUT" && find . -type f | sed 's|^\./||' | LC_ALL=C sort)
  for file in ${NEW[@]+"${NEW[@]}"}; do say "  create     $file"; done
  for file in ${SUGGESTED[@]+"${SUGGESTED[@]}"}; do say "  suggest    $file.suggested ($file already exists and stays as it is)"; done
  IGNORE_LINES=$(gitignore_lines)
  if [ -n "$IGNORE_LINES" ]; then say "  append     .gitignore: $(printf '%s' "$IGNORE_LINES" | tr '\n' ' ')"; fi
}

# owner/name of the project on GitHub, from the "origin" remote. Not "gh repo view" without a name:
# in a fork, that can mean the original project.
github_repo() {
  git remote get-url origin 2>/dev/null | sed -nE 's#^.*github\.com[^:/]*[:/]([^/]+/[^/]+)$#\1#p' | sed 's/\.git$//' || true
}

# What is missing on GitHub: LABELS (lines of labels.tsv) and MAKE_REPORTS. Only reads.
plan_github() {
  LABELS="" MAKE_REPORTS=false GITHUB=false
  if [ -z "$PROJECT" ]; then GITHUB_NOTE="the 'origin' remote is not a GitHub repository"; return; fi
  if ! command -v gh >/dev/null; then GITHUB_NOTE="gh is not installed"; return; fi
  if ! gh auth status --hostname github.com >/dev/null 2>&1; then GITHUB_NOTE="gh is not logged in"; return; fi
  local existing name rest branches
  if ! existing=$(gh label list -R "$PROJECT" --limit 1000 --json name --jq '.[].name' 2>/dev/null) \
    || ! branches=$(gh api "repos/$PROJECT/git/matching-refs/heads/$REPORTS" --jq '.[].ref' 2>/dev/null); then
    GITHUB_NOTE="gh can't read $PROJECT (no access, or the repository has no commits yet)"
    return
  fi
  GITHUB=true
  while IFS=$'\t' read -r name rest; do
    grep -qixF -- "$name" <<<"$existing" || LABELS+="$name"$'\t'"$rest"$'\n'
  done < "$ENGINE/factory/installer/labels.tsv"
  grep -qxF "refs/heads/$REPORTS" <<<"$branches" || MAKE_REPORTS=true

  if [ -n "$LABELS" ]; then say "  GitHub     create the labels: $(printf '%s' "$LABELS" | cut -f1 | tr '\n' ' ')"; fi
  if [ "$MAKE_REPORTS" = true ]; then say "  GitHub     create the branch $REPORTS, with only a README"; fi
}

confirm() {
  if [ "$YES" = true ]; then return; fi
  # The script itself may come from stdin (curl ... | bash), so ask on the terminal.
  if ! { : < /dev/tty; } 2>/dev/null; then die "no terminal to ask on: check the plan above, then run again with --yes"; fi
  local answer
  printf '\nGo ahead? [y/N] ' > /dev/tty
  read -r answer < /dev/tty
  case "$answer" in y | Y | yes | Yes | YES) ;; *) say "Nothing was changed."; exit 0 ;; esac
}

put() { # <from> <to>
  mkdir -p "$(dirname "$2")"
  cp -p "$1" "$2"
}

write_files() {
  local file
  for file in ${SUGGESTED[@]+"${SUGGESTED[@]}"}; do put "$OUT/$file" "$file.suggested"; done
  if [ ${#NEW[@]} -eq 0 ] && [ -z "$IGNORE_LINES" ]; then
    say "Nothing to commit."
    return
  fi
  git checkout -q -b "$BRANCH"
  for file in ${NEW[@]+"${NEW[@]}"}; do put "$OUT/$file" "$file"; done
  if [ -n "$IGNORE_LINES" ]; then
    # Don't glue our first line to a last line that has no line break.
    if [ -s .gitignore ] && [ -n "$(tail -c 1 .gitignore)" ]; then echo >> .gitignore; fi
    printf '\n# The software factory'\''s working files, but not the rules for its agents\n%s\n' "$IGNORE_LINES" >> .gitignore
    NEW+=(.gitignore)
  fi
  # -f: these files belong in git, even if a pattern of the project matches one.
  git add -f -- "${NEW[@]}"
  git commit -q -m "chore: install software-factory $REF" -- "${NEW[@]}" \
    || die "git commit failed, see above. The files are staged on the branch $BRANCH: fix the problem and commit them"
  COMMITTED=true
  say "Committed ${#NEW[@]} files to the branch $BRANCH."
}

create_reports_branch() {
  local tree commit
  # A commit without a parent, made on GitHub: your local repository isn't touched.
  tree=$(python3 -c 'import json, sys
readme = open(sys.argv[1], encoding="utf-8").read()
print(json.dumps({"tree": [{"path": "README.md", "mode": "100644", "type": "blob", "content": readme}]}))' \
    "$ENGINE/templates/reports/README.md" | gh api "repos/$PROJECT/git/trees" --input - --jq .sha) || return 1
  commit=$(gh api "repos/$PROJECT/git/commits" -f message="Start the factory reports branch" -f tree="$tree" --jq .sha) || return 1
  gh api "repos/$PROJECT/git/refs" -f ref="refs/heads/$REPORTS" -f sha="$commit" >/dev/null
}

setup_github() {
  if [ "$GITHUB" != true ]; then return; fi
  local name color description made=0
  while IFS=$'\t' read -r name color description; do
    [ -n "$name" ] || continue
    if gh label create "$name" -R "$PROJECT" --color "$color" --description "$description" >/dev/null </dev/null; then
      made=$((made + 1))
    else
      warn "could not create the label $name"
    fi
  done <<<"$LABELS"
  if [ "$made" -gt 0 ]; then say "Created $made labels on $PROJECT."; fi
  if [ "$MAKE_REPORTS" = true ]; then
    if create_reports_branch; then say "Created the branch $REPORTS on $PROJECT."; else warn "could not create the branch $REPORTS"; fi
  fi
}

show_stack() {
  python3 - "$TMP/stack.json" <<'PYTHON'
import json, sys
found = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"  toolchain  {found['toolchain']} {found['version']}".rstrip())
for key in ("package_manager", "install"):
    if found[key]:
        print(f"  {key.split('_')[0]:<9}  {found[key]}")
for step in found["steps"]:
    print(f"  check      {step['name']}: {step['command']}")
for reason in found["reasons"]:
    print(f"  note       {reason}")
for warning in found["warnings"]:
    print(f"  WARNING    {warning}")
PYTHON
}

checklist() {
  local n=0 target=${PROJECT:-OWNER/REPO}
  item() { n=$((n + 1)); printf '\n%s. %s\n' "$n" "$1"; }
  say ""
  say "What is left for you:"
  if [ ${#SUGGESTED[@]} -gt 0 ]; then
    item "Compare these files with your own, take over what you need, then delete them:"
    for file in "${SUGGESTED[@]}"; do say "     $file.suggested"; done
  fi
  item "Run the checks and fix what fails, or the factory sends back every PR:"
  say "     bash scripts/checks.sh"
  if [ ! -f CLAUDE.md ]; then
    item "Write a CLAUDE.md: structure, conventions, how to test. Every agent reads it."
  fi
  if [ "$EXAMPLES" = true ]; then
    item "Replace the example rules in .factory/agents/ with your own: they apply as soon as they are merged."
  fi
  if [ "$COMMITTED" = true ]; then
    item "Push the branch and open the PR. The factory starts working once it is merged:"
    say "     git push -u origin $BRANCH"
    say "     gh pr create --head $BRANCH --title \"Install the software factory\" --body \"\""
  fi
  item "Install your factory's GitHub App on $target. It needs read and write access to"
  say "     contents, issues and pull requests. Then add its client ID as a variable:"
  say "     gh variable set FACTORY_APP_CLIENT_ID -R $target"
  item "Add the secrets (gh asks for the value, so it doesn't end up in your shell history):"
  say "     gh secret set FACTORY_APP_PRIVATE_KEY -R $target < path/to/key.pem"
  say "     gh secret set CLAUDE_CODE_OAUTH_TOKEN -R $target    # from: claude setup-token"
  say "     gh secret set FACTORY_PROJECT_TOKEN -R $target      # only for a board: a token with the 'project' scope"
  item "Optional: create a project board and set \"board\" in factory.config.json."
  say "     INSTALL.md lists the fields it needs."
  if [ "$GITHUB" != true ]; then
    item "Create the labels and the $REPORTS branch: they were skipped, because $GITHUB_NOTE."
    say "     Fix that and run the installer again, or follow INSTALL.md."
  fi
  say ""
  say "Settings: $DOCS/$REF/docs/configuration.md"
  say "Guide:    $DOCS/$REF/INSTALL.md"
}

# ---------------------------------------------------------------- main

# Everything is in functions, so a download that breaks off halfway runs nothing.
main() {
  REF=v0 DRY_RUN=false YES=false EXAMPLES=false COMMITTED=false GITHUB_NOTE=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --ref) [ $# -gt 1 ] || die "--ref needs a value"; REF=$2; shift ;;
      --ref=*) REF=${1#*=} ;;
      --dry-run) DRY_RUN=true ;;
      --yes | -y) YES=true ;;
      --with-examples) EXAMPLES=true ;;
      --help | -h) usage; exit 0 ;;
      *) usage >&2; die "unknown option: $1" ;;
    esac
    shift
  done
  [[ "$REF" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die "'$REF' is not a valid version"

  command -v git >/dev/null || die "git is not installed"
  command -v python3 >/dev/null || die "python3 is not installed"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "python3 is too old: 3.9 or newer is needed"
  local root
  root=$(git rev-parse --show-toplevel 2>/dev/null) || die "run this inside your project's git repository"
  cd "$root"
  git rev-parse -q --verify HEAD >/dev/null || die "the repository has no commits yet: make a first one"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || die "you have uncommitted changes: commit or stash them first"
  if git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null; then
    die "the branch $BRANCH already exists: merge it, or delete it to install again"
  fi

  TMP=$(mktemp -d)
  trap 'rm -rf "$TMP"' EXIT
  ENGINE=$TMP/engine OUT=$TMP/out
  mkdir "$OUT"
  PROJECT=$(github_repo)

  say "Downloading software-factory $REF ..."
  download
  prepare

  say ""
  say "Found in $root:"
  show_stack
  say ""
  say "Plan, starting from $(git symbolic-ref --short -q HEAD || echo "the current commit"):"
  plan_files
  plan_github
  if [ -n "$GITHUB_NOTE" ]; then say "  GitHub     labels and the $REPORTS branch are skipped: $GITHUB_NOTE"; fi
  if [ ${#NEW[@]} -gt 0 ] || [ -n "$IGNORE_LINES" ]; then say "  commit     to the new branch $BRANCH; nothing is pushed"; fi
  # "secrets: inherit" in the workflows only works within one owner.
  if [ -n "$PROJECT" ] && [ "$(printf '%s' "${PROJECT%%/*}" | tr '[:upper:]' '[:lower:]')" != yasirpucit ]; then
    warn "$PROJECT has another owner than software-factory, and GitHub doesn't pass inherited secrets on to another owner's workflows. Fork software-factory to your account and use the fork in the 'uses:' lines"
  fi

  if [ "$DRY_RUN" = true ]; then
    say ""
    say "Dry run: nothing was changed."
    return
  fi
  confirm
  say ""
  write_files
  setup_github
  checklist
}

main "$@"
