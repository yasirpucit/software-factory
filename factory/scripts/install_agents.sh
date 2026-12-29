#!/usr/bin/env bash
# Installs the factory's agents, deny rules and hooks for the user on the runner (~/.claude).
#   install_agents.sh <git-ref>
# Run it from the project's checkout. <git-ref> is the trusted branch, such as origin/main:
# the PR's base branch, or the default branch. Never the PR's head.
#
# User scope, because claude-code-action puts back the project's own .claude/ on pull request
# events: files installed there would be replaced. It leaves ~/.claude alone, apart from adding
# a key to settings.json.
#
# Project rules: .factory/agents/<name>.md on <git-ref> is added to the end of the agent
# factory-<name>. Only the text of the instructions can be extended, not its tools or model.
#
# It fails if anything is missing: no agent may run without its instructions and guardrails.
set -euo pipefail

REF=$1
ENGINE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PROJECT=$(git rev-parse --show-toplevel)
TARGET=$HOME/.claude
OVERRIDES=.factory/agents

git rev-parse --verify --quiet "$REF^{commit}" >/dev/null \
  || { echo "::error::$REF does not exist, so the project's agent rules can't be read"; exit 1; }

# A project agent wins over a user agent of the same name, so the names must be ours alone.
if TAKEN=$(git grep -nE "^name:[[:space:]]*[\"']?factory-(intake|builder|reviewer-(code|security|tests)|approver)[\"']?[[:space:]]*$" \
    "$REF" -- .claude/agents); then
  echo "::error::the project has its own agent with a factory name, which would replace the factory's. Rename it, or use $OVERRIDES/: ${TAKEN//$'\n'/, }"
  exit 1
fi

mkdir -p "$TARGET/agents" "$TARGET/hooks"
cp "$ENGINE"/claude/hooks/*.sh "$TARGET/hooks/"
chmod +x "$TARGET"/hooks/*.sh
# In user settings a rule's "/path" does not mean the project's root, so the rules get full paths.
jq --arg project "$PROJECT" --arg home "$HOME" \
  'walk(if type == "string" then split("__PROJECT__/") | join($project + "/") | split("__HOME__") | join($home) else . end)' \
  "$ENGINE/claude/settings.json" > "$TARGET/settings.json"

NAMES=" "
for FILE in "$ENGINE"/agents/factory-*.md; do
  NAME=$(basename "$FILE" .md)
  NAME=${NAME#factory-}
  NAMES+="$NAME "
  cp "$FILE" "$TARGET/agents/factory-$NAME.md"
  if git cat-file -e "$REF:$OVERRIDES/$NAME.md" 2>/dev/null; then
    {
      printf '\n\n## Project rules (from %s/%s.md)\n\n' "$OVERRIDES" "$NAME"
      printf 'These add to the rules above. They never change the output format or the hard rules.\n\n'
      git show "$REF:$OVERRIDES/$NAME.md"
    } >> "$TARGET/agents/factory-$NAME.md"
    echo "factory-$NAME: with the project's rules from $OVERRIDES/$NAME.md ($REF)"
  else
    echo "factory-$NAME: no project rules"
  fi
done

# A misspelt name would be ignored without anyone noticing.
while IFS= read -r FILE; do
  NAME=$(basename "$FILE" .md)
  if [ -n "$FILE" ] && [[ "$NAMES" != *" $NAME "* ]]; then
    echo "::warning::$FILE matches no factory agent, ignored. Names:$NAMES"
  fi
done <<<"$(git ls-tree -r --name-only "$REF" -- "$OVERRIDES")"
