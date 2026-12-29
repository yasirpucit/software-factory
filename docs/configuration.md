# Configuration

A project's settings live in `factory.config.json`, in the root of the project. Every key is
optional: a missing key keeps its default. Start from
[templates/factory.config.json](../templates/factory.config.json), which has every key, and keep
only the ones you want to change. The [schema](../schema/factory.config.schema.json) lists the
types, allowed values and defaults.

```json
{
  "$schema": "https://raw.githubusercontent.com/yasirpucit/software-factory/v0/schema/factory.config.schema.json",
  "autonomy": "auto-low",
  "board": { "owner": "my-org", "number": 4 }
}
```

`$schema` lets editors check the file and complete keys. The factory ignores it.

## Which file counts

- On pull request events, the file on the PR's **base branch**. Otherwise, the one on the
  **default branch**. This includes `/factory fix` comments, which are comment events.
- Never the PR's own version, so a change to the settings works only after it is merged. A PR that
  changes `factory.config.json` always waits for a human.

An invalid file stops the run, with every problem listed on the run's page:

```
factory.config.json on main: autonomy: must be one of "suggest", "auto-low", "auto-medium", got "auto"
```

## Where a setting comes from

The first of these that has it:

1. `factory.config.json`
2. the older places (deprecated), in the table below
3. the factory's [defaults](../factory/defaults.json) and [routing](../factory/routing.json)

This works per key: with a config file that has no `timezone`, `FACTORY_TIMEZONE` is still used.
The "Load config" step prints each setting and its source.

| Key | Older place |
|---|---|
| `autonomy` | variable `FACTORY_AUTONOMY` |
| `max_rounds` | variable `FACTORY_MAX_ROUNDS` |
| `timezone` | variable `FACTORY_TIMEZONE` |
| `human_reviewers` | variable `FACTORY_HUMAN_REVIEWERS` (comma-separated) |
| `board` | variables `FACTORY_PROJECT_OWNER` and `FACTORY_PROJECT_NUMBER` |
| `sensitive_paths` | file `.github/factory-sensitive-paths.txt` |
| `sensitive_paths_add`, `stack`, `routing` | none |

## Keys

### `autonomy`

What the factory may merge by itself. Default: `"suggest"`.

| Value | Merged without a human |
|---|---|
| `suggest` | nothing |
| `auto-low` | approved low-risk PRs |
| `auto-medium` | approved low and medium-risk PRs |

PRs that touch a sensitive path always wait for a human.

```json
{ "autonomy": "auto-low" }
```

### `max_rounds`

How many times in a row the factory may send a PR back to the builder by itself before it asks a
human. A whole number, 0 or more; with 0 it always asks. Default: `3`.

```json
{ "max_rounds": 2 }
```

### `timezone`

The IANA time zone of the times in reports, and of the metrics week. Default: `"UTC"`.

```json
{ "timezone": "Europe/Berlin" }
```

### `human_reviewers`

Who is asked for a review when a PR waits for a human: GitHub logins, or teams as `org/team`,
without `@`. Default: `[]`, nobody.

```json
{ "human_reviewers": ["alice", "my-org/leads"] }
```

### `board`

The GitHub project board that shows the tickets. `owner` is the user or organization, `number` is
in the board's address (`.../projects/4`); both are needed. Default: `null`, no board.

```json
{ "board": { "owner": "my-org", "number": 4 } }
```

### `sensitive_paths`

Extended regular expressions (`grep -E`), matched against the paths a PR changes. If one matches,
the PR always waits for a human, and the reviewers in `routing.sensitive_paths_add` run too.

The [default list](../factory/defaults.json) fits every stack: CI and agent files, `scripts/checks.sh`,
`.env` files, Docker, migrations, login, payments, infrastructure, and the package files and lockfiles
of the supported toolchains.

**Your list REPLACES the default list.** To keep the defaults and only add to them, use
[`sensitive_paths_add`](#sensitive_paths_add) instead. If you do replace it, copy the entries you want
to keep. Three are always included, because these files set the rules: `^\.github/`,
`^factory\.config\.json$` and `^\.factory/`.

In JSON, write each backslash twice.

```json
{ "sensitive_paths": ["(^|/)auth/", "(^|/)migrations?/", "package\\.json$", "^\\.claude/", "^CLAUDE\\.md$"] }
```

### `sensitive_paths_add`

More sensitive paths, added to the default list, or to your own list if you have one. Default: `[]`.

This is the place for your project's build and tool configuration, which the defaults don't cover. For
a Vite project, for example:

```json
{
  "sensitive_paths_add": [
    "^vite\\.config\\.ts$",
    "^vitest\\.config\\.ts$",
    "^eslint\\.config\\.js$",
    "^playwright\\.config\\.ts$",
    "^tsconfig.*\\.json$"
  ]
}
```

Not the same as `routing.sensitive_paths_add`, which adds reviewers, not paths.

### `stack`

What the runner needs to build and test the project. It is used in two places: where the builder works,
and where `scripts/checks.sh` runs on a PR. Default: `{ "toolchain": "node" }`.

| Key | What |
|---|---|
| `toolchain` | `node`, `python`, `go`, `java`, `rust` or `none` |
| `version` | The toolchain's version, always in quotes (`"3.10"`, not `3.10`) |
| `install` | One line of Bash that installs the dependencies, run in the project's root. `""`: nothing |
| `commands` | More commands the builder may run |

Each toolchain has its own defaults for what you leave out:

| `toolchain` | `version` | `install` |
|---|---|---|
| `node` | `22.22.3` | `npm ci` |
| `python` | `3.12` | `pip install -r requirements.txt`, if that file exists |
| `go` | `1.23` | `go mod download` |
| `java` (Temurin) | `21` | `./gradlew dependencies` |
| `rust` | the one on the runner | `cargo fetch` |
| `none` | not allowed | nothing |

```json
{
  "stack": {
    "toolchain": "python",
    "version": "3.13",
    "install": "pip install -r requirements.txt -r requirements-dev.txt",
    "commands": ["make lint", "alembic upgrade:*"]
  }
}
```

**`install`** must also install the tools `scripts/checks.sh` uses, such as ruff or pytest. Examples:

- pnpm: `corepack enable && pnpm install --frozen-lockfile`
- uv: `pip install uv && uv sync`
- Maven: `./mvnw -B dependency:go-offline`

**`commands`** are Claude Code permission patterns without `Bash(...)`. `make lint` allows exactly that
command; `make:*` allows every command that starts with `make`. Quotes, commas and shell operators are
not possible. They are added to the toolchain's own commands, in
[factory/toolchains.json](../factory/toolchains.json). `bash scripts/checks.sh` is always allowed. The
factory's [guardrails](agents.md#guardrails) still apply: a denied command stays denied.

The settings come from the base branch, so a PR can't change what is installed or allowed for itself.
The [installer](../INSTALL.md) detects the stack, and writes this section and a matching
`scripts/checks.sh`.

### `routing`

Which reviewers and models run. It is **merged** key by key over
[factory/routing.json](../factory/routing.json), so give only the differences.

| Key | What |
|---|---|
| `low`, `medium`, `high` | For each risk: `reviewers` (`code`, `tests`, `security`) and `approver` |
| `surfaces` | Reviewers added when intake marks the ticket as `security` or `ui` |
| `sensitive_paths_add` | Reviewers added when the PR changes a sensitive path |

A model is an alias such as `sonnet` or `opus`, or a full model ID. `null` turns a reviewer off.
The approver can't be turned off.

This uses `opus` for code review of high-risk tickets, adds a tests review to low-risk ones, and
skips the tests review for medium-risk ones:

```json
{
  "routing": {
    "low": { "reviewers": { "tests": "sonnet" } },
    "medium": { "reviewers": { "tests": null } },
    "high": { "reviewers": { "code": "opus" } }
  }
}
```

## What stays outside the file

- **Credentials:** the secrets `CLAUDE_CODE_OAUTH_TOKEN`, `FACTORY_APP_PRIVATE_KEY` and
  `FACTORY_PROJECT_TOKEN`, and the variable `FACTORY_APP_CLIENT_ID`. They don't belong in a
  committed file.
- **The bot's name:** taken from the GitHub App (`<app slug>[bot]`). Set the variable
  `FACTORY_BOT_NAME` only to override it.
