# Phase 1 notes

Phase 1 moved the factory from `task-manager-frontend` into reusable workflows. The scripts,
agents, hooks, settings and routing are byte-for-byte copies. This page lists what could not stay
the same. Settings have since moved to `factory.config.json`: see
[configuration.md](configuration.md) and [Settings](#settings) below.

## Before the first run

1. Create the `v0` tag.
2. In the project, replace the eight `factory-*.yml` files with `templates/callers/`, and delete
   `factory-tests.yml`: it tests a step that now lives here.

This repo is public, so public and private projects can call it, and the factory app does not need
to be installed here.

## Behaviour differences

### Tokens

None. The app tokens cover only the calling project, the same jobs use them as before, and error
records and the weekly metrics issue still fall back to `github.token`. The engine is checked out
without the app token.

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

### Settings

- Each job that uses settings has a "Load config" step (`load_config.py`) right after the engine
  checkout. Intake and build have it too, only to report a mistake before an agent runs. Stop and
  follow-ups use no settings, so they don't have it.
- Without `factory.config.json`, the repo variables and `.github/factory-sensitive-paths.txt` work
  as before, with a deprecation notice. Three things are stricter:
  - An invalid variable stops the run. Before, a wrong `FACTORY_AUTONOMY` counted as `suggest` and
    a wrong time zone as UTC.
  - `^\.github/`, `^factory\.config\.json$` and `^\.factory/` are always sensitive, also when the
    project's list doesn't have them.
  - Without any list, the defaults apply; before, only `^\.github/` did.
- The failed-checks job now needs the engine and the settings before it can send a PR back. If they
  can't be loaded, the run is reported as failed.
- The bot's name comes from the app token (`<app slug>[bot]`), and `FACTORY_BOT_NAME` is an optional
  override. Without it, the board workflow starts for a comment by any bot on a factory ticket, and
  stops after its first job if it wasn't the factory's.
- A project without a board is fine: the board steps say so and do nothing.

### Where files come from

- Scripts and the default routing come from this repo at `factory_ref`, not the project's base
  branch. Editing `.github/factory/` or `.github/factory-routing.json` in the project has no effect:
  change the routing in `factory.config.json`.
- `factory.config.json` (or the older `.github/factory-sensitive-paths.txt`) and `scripts/checks.sh`
  come from the project's base branch on pull request events. On other events, the settings come
  from its default branch.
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

- **`vars`:** the workflows read the caller's remaining variables through `vars`, not inputs.
  GitHub's docs don't state outright that a called workflow sees the caller's variables. If it
  doesn't, the first token step fails with "The 'client-id' input must be set"; they would then need to be inputs.
- **`stop.yml`** accepts `factory_ref` but doesn't check out the engine, because it uses no file from it.
- `if:` conditions and concurrency groups stay in the called workflows. The callers have neither:
  the same group in both would make a run cancel itself.
