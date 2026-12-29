# software-factory

An AI software factory that runs on GitHub Actions.

Add the `factory` label to an issue, and a team of Claude Code agents takes it from there:

1. **Intake** checks the ticket is clear, asks questions if not, and rates its risk.
2. **Builder** writes the code on a branch and opens a pull request.
3. **Checks** run the project's own lint, type check, tests and build.
4. **Reviewers** (code, tests, security, routed by risk) review the PR.
5. **Approver** decides: send it back for fixes, or hand it to a human to merge.

A project board, per-ticket reports and weekly metrics show what happened and what it cost.

> **Status:** public alpha. Node, Python, Go, Java and Rust projects can be set up with
> [`stack`](docs/configuration.md#stack), but so far the factory has only been used on a Node project.
> See [docs/phase-1-notes.md](docs/phase-1-notes.md).

## Install it in a project

In the project's repository:

```bash
curl -fsSL https://raw.githubusercontent.com/yasirpucit/software-factory/v0/install.sh -o /tmp/install-factory.sh
bash /tmp/install-factory.sh --dry-run   # shows the plan, changes nothing
bash /tmp/install-factory.sh
```

It detects the stack, commits the files to a new branch without pushing it, and prints what is left to
do. Or tell Claude Code "install the software factory in this repo" and give it a link to
[INSTALL.md](INSTALL.md), which also has the manual steps.

## What is where

| Path | What |
|---|---|
| `.github/workflows/` | The reusable workflows: `intake`, `build`, `review`, `board`, `stop`, `followups`, `report`, `metrics` (and `ci` and `release`, for this repo) |
| `factory/scripts/` | Board, record, report and metrics scripts |
| `factory/agents/` | The agents' instructions |
| `factory/claude/` | Claude Code settings and guardrail hooks |
| `factory/routing.json` | Which reviewers and models run at each risk level |
| `factory/defaults.json`, `factory/toolchains.json`, `schema/` | The default settings, each toolchain's defaults, and the schema of `factory.config.json` |
| `templates/callers/` | The workflow files a project copies |
| `templates/factory.config.json` | Example settings, with every key |
| `templates/project/` | Example project rules for the agents |
| `templates/reports/` | The README of a project's `factory-reports` branch |
| `install.sh`, `factory/installer/` | The installer: detects the stack and writes `scripts/checks.sh` and `factory.config.json` |
| `tests/` | Offline tests of the board rules, the config loader, the agent installer and the installer, with sample projects in `tests/fixtures/` |

## How a project calls it

The installer copies `templates/callers/*.yml` into the project's `.github/workflows/`. Keep the file
names. Each one holds the triggers and permissions, and calls the workflow here:

```yaml
jobs:
  review:
    permissions:
      contents: write
      pull-requests: write
      issues: write
      id-token: write
    uses: yasirpucit/software-factory/.github/workflows/review.yml@v0
    with:
      factory_ref: v0
    secrets: inherit
```

Keep `@v0` and `factory_ref` the same: the first picks the workflow, the second the scripts and
agents it uses.

The project keeps `CLAUDE.md`, `scripts/checks.sh`, `factory.config.json` and, if it wants rules for
one agent only, `.factory/agents/`. See [docs/agents.md](docs/agents.md).

### Setup

- **Same owner:** the callers use `secrets: inherit`, so for now the project and this repo must have
  the same owner.
- **GitHub App:** the factory app must be installed on the project. This repo is public, so the
  workflows read it without the app.
- **Secrets** (in the project): `CLAUDE_CODE_OAUTH_TOKEN`, `FACTORY_APP_PRIVATE_KEY`,
  `FACTORY_PROJECT_TOKEN`.
- **Variable** (in the project): `FACTORY_APP_CLIENT_ID`; optional `FACTORY_BOT_NAME`, to override
  the bot name taken from the app.
- **Settings:** `factory.config.json` in the project's root: autonomy, rounds, time zone, reviewers,
  board, sensitive paths, stack and routing. See [docs/configuration.md](docs/configuration.md). The older
  `FACTORY_*` variables still work but are deprecated.

## Releasing

Publish a normal release (not a prerelease) with a `vX.Y.Z` tag. The `release` workflow then moves
the major tag `vX` to the same commit, creating it if needed, so projects calling `@vX` get the new
version on their next run. No separate `v0` release is needed any more.

Prereleases and other tags move nothing. The major tag follows the release published last, so
publishing an older version (`v0.1.9` after `v0.2.0`) moves it back.

## License

MIT
