# software-factory

An AI software factory that runs on GitHub Actions.

Add the `factory` label to an issue, and a team of Claude Code agents takes it from there:

1. **Intake** checks the ticket is clear, asks questions if not, and rates its risk.
2. **Builder** writes the code on a branch and opens a pull request.
3. **Checks** run the project's own lint, type check, tests and build.
4. **Reviewers** (code, tests, security, routed by risk) review the PR.
5. **Approver** decides: send it back for fixes, or hand it to a human to merge.

A project board, per-ticket reports and weekly metrics show what happened and what it cost.

> **Status:** private alpha. Used in production on one project; v1.0 and setup docs are coming.

## How a project uses it

Each project keeps a few short caller workflows that point here:

```yaml
jobs:
  review:
    uses: yasirpucit/software-factory/.github/workflows/review.yml@v0
    secrets: inherit
```

The engine (workflows, scripts, agents, guardrails) lives in this repo; each project keeps only its settings and its own `scripts/checks.sh`.

## License

MIT
