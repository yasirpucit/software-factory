# Agents, project rules and guardrails

## The agents

| Agent | Job | Project rules file |
|---|---|---|
| `factory-intake` | Turns a ticket into a spec, or asks questions | `.factory/agents/intake.md` |
| `factory-builder` | Writes the code and tests | `.factory/agents/builder.md` |
| `factory-reviewer-code` | Reviews correctness and fit | `.factory/agents/reviewer-code.md` |
| `factory-reviewer-security` | Reviews security | `.factory/agents/reviewer-security.md` |
| `factory-reviewer-tests` | Reviews the tests and the check results | `.factory/agents/reviewer-tests.md` |
| `factory-approver` | Approves, asks for changes or escalates | `.factory/agents/approver.md` |

Their instructions are in [factory/agents/](../factory/agents/). They know nothing about your stack.
They get that from three places in the project:

- **`CLAUDE.md`**: structure, conventions, test style. Every agent reads it.
- **`scripts/checks.sh`**: the checks that must pass.
- **`.factory/agents/<name>.md`**: rules for one agent only. Optional.

## Project rules

Write plain Markdown, without front matter. The file is added to the end of the agent's instructions,
under "Project rules (from .factory/agents/<name>.md)". There are short examples in
[templates/project/.factory/agents/](../templates/project/.factory/agents/).

- The files are read from the PR's **base branch** on pull request events and from the **default
  branch** otherwise. Never from the PR's head, so a PR can't rewrite its own reviewers.
- They add instructions. They can't change an agent's tools or model: models are set in
  [`routing`](configuration.md#routing).
- `^\.factory/` is always a sensitive path, so a PR that changes them waits for a human. The builder
  never commits changes to `.factory/`.
- The factory also keeps a run's working files in `.factory/`. If your `.gitignore` has `.factory/`,
  use this instead, or git will not see the rules:

  ```
  .factory/*
  !.factory/agents/
  ```

A file name that matches no agent gives a warning on the run's page.

## How they are installed

Before the agents run, `install_agents.sh` puts everything in the runner's **user** folder:

| What | Where |
|---|---|
| Agents, with the project rules added | `~/.claude/agents/factory-*.md` |
| Deny rules and hook settings | `~/.claude/settings.json` |
| Hook scripts | `~/.claude/hooks/` |

Nothing is written to the project's `.claude/`. On pull request events, `claude-code-action` deletes
that folder and restores it from the base branch, so files installed there would be replaced. In the
version pinned here (v1.0.298), the action doesn't change `HOME` or `CLAUDE_CONFIG_DIR`, restores only
paths inside the repository, and keeps the content of `~/.claude/settings.json`. Check this again when
the pin changes.

A project agent wins over a user agent with the same name. The `factory-` prefix keeps them apart, so
your own `.claude/agents/builder.md` changes nothing. If the project has an agent named like one of the
six above, the run stops with an error.

## Guardrails

The factory's guardrails apply to every agent:

- **Deny rules:** no reading or editing `.env` files; no editing `.github/`, `.claude/` or
  `~/.claude/`; no `git push`, `git commit`, `gh pr merge`, `curl` or `wget`.
- **Hooks:** `guard-bash.sh` and `guard-files.sh` check each command and each edit before it runs.
  They also block, for example, `git reset --hard`, `rm -rf` and `--force`.

Your project's `.claude/settings.json` is still used, from the base branch on pull request events. It
can add rules, but not remove ours:

| The project's settings have | Result |
|---|---|
| More deny rules or hooks | They apply together with the factory's |
| An allow rule for something the factory denies | Still denied: deny always wins |
| `"disableAllHooks": true` | Ignored. Each agent call passes `--settings '{"disableAllHooks":false}'`, which ranks above project settings |

The guardrails keep an agent within its job. They are not a sandbox: the project's own code runs during
the checks, and `.claude/settings.json` can set environment variables for the session. That is why
`.claude/` should stay in your [`sensitive_paths`](configuration.md#sensitive_paths).

## Moving from an older version

The project no longer needs copies of the factory's files. Delete `approver.md`, `builder.md`,
`intake.md` and `reviewer-*.md` from `.claude/agents/`, `guard-*.sh` from `.claude/hooks/`, and the
factory's rules and hooks from `.claude/settings.json`. Keep what is your own.

The agents used to have rules for a React app built in. If you relied on them, put what `CLAUDE.md`
doesn't already say in `.factory/agents/`, above all the files that count as medium and high risk, for
both intake and the approver.
