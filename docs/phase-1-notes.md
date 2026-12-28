# Phase 1 notes

Phase 1 moved the factory from `task-manager-frontend` into reusable workflows. The scripts,
agents, hooks, settings and routing are byte-for-byte copies. This page lists what could not stay
the same. Nothing here has run on GitHub yet: it was checked with actionlint, `bash -n`, the
board scenarios and local runs of the changed steps.

## Before the first run

1. **Visibility blocks the first project.** `task-manager-frontend` is public and this repo is
   private. GitHub only lets a public repo call workflows in public repos
   ([access table](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#access-to-reusable-workflows)).
   Make this repo public, or the project private.
2. Install the factory app on this repo. Otherwise every token step that names it fails.
3. Create the `v0` tag.
4. In the project, replace the eight `factory-*.yml` files with `templates/callers/`, and delete
   `factory-tests.yml`: it tests a step that now lives here.

## Behaviour differences

### Tokens

- **The app token now reaches this repo too.** It has the app's full permissions on both repos, and
  the build job gives it to the builder and stores it in the checkout's git config. A compromised
  builder run could therefore write to the factory itself. Before, it could only reach the project.
  Recommended next: a separate read-only token for the engine checkout, and the main token scoped
  to the project again.
- `guard` (in review) and `stop` read no engine files, so their tokens still cover only the project.
- The board job and review's `board-checks` job did not use the app before. They now mint a
  token, limited to reading contents, to get `board.sh`. If that fails, the card isn't updated and
  the job still passes.
- If the app token can't be minted, error records are not saved, and the weekly metrics issue is
  not posted. Both used to fall back to `github.token`, which can't read this repo while it is
  private. The failure comments and labels still fall back to it.

### The project's .claude must stay

The workflows copy the agents, settings and hooks into `.claude/` before the agents run. But on
pull request events, `claude-code-action` deletes `.claude/` and restores it from the project's
base branch, after our copy. So:

| Run | Whose agents, settings and hooks |
|---|---|
| Intake, new builds | This repo's |
| Fix rounds, all reviewers, approver | The project's, from its base branch |

While both copies are the same, behaviour is unchanged. Review and fix rounds now fail if one of
the needed files is missing from the project's base branch, and warn if one differs. A change to
an agent here must also be made in the project until this is solved.

### Where files come from

- Scripts and routing come from this repo at `factory_ref`, not the project's base branch.
  Editing `.github/factory/` or `.github/factory-routing.json` in the project has no effect.
- `.github/factory-sensitive-paths.txt` and `scripts/checks.sh` still come from the project's base.
- The builder's commit leaves out `.factory-engine`, `.claude/agents`, `.claude/hooks` and
  `.claude/settings.json`. A builder change to those `.claude` files would have been committed
  before, though the hooks already block such edits.
- Build used to read `record.sh` from GitHub after the builder had finished, because the builder
  runs code. It now deletes `.factory-engine` and checks it out again at that point.
- `.factory-engine` is in the workspace while the agents run. It is hidden from git, but a tool
  that scans every folder can see it.

### Names in GitHub

- Check names get the caller's job as a prefix: `tests` becomes `review / tests`. The project's
  ruleset requires no checks today; use the new names if you add some.
- Caller files must keep their names and `name:`. Stop finds runs by file name, and error records
  store the workflow name.

## Choices that need no change in behaviour

- **`vars`:** the workflows read the caller's variables through `vars`, not inputs. GitHub's docs
  don't state outright that a called workflow sees the caller's variables. If it doesn't, the first
  token step fails with "The 'client-id' input must be set"; they would then need to be inputs.
- **`stop.yml`** accepts `factory_ref` but doesn't check out the engine, because it uses no file from it.
- Tokens name the project as `github.repository` (owner/name), which the token action accepts.
  It is set on every event, including schedules.
- `if:` conditions and concurrency groups stay in the called workflows. The callers have neither:
  the same group in both would make a run cancel itself.
