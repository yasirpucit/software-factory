# Installing the software factory

Three ways: [with Claude Code](#with-claude-code), [with the script](#with-the-script) or
[by hand](#by-hand). After each of them, do the [setup on GitHub](#setup-on-github).

You need git, Python 3.9 or newer, and a project on GitHub with at least one commit. With `gh` logged
in, the script also creates the labels and the reports branch.

**Same owner only:** the workflows get their secrets through `secrets: inherit`, so the project and
the software-factory repository must have the same owner. For another owner, fork software-factory to
that account and use the fork in the `uses:` lines of the project's `factory-*.yml` files.

## With Claude Code

Tell Claude Code: "install the software factory in this repo", with a link to this file. The rest of
this section is written for Claude.

1. **Check the start.** You must be in the project's git repository, on its default branch and up to
   date, without uncommitted changes. If there are some, ask the user what to do with them; don't
   stash or commit them on your own.
2. **Show the plan.** Download the script, then run it with `--dry-run`. It changes nothing:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/yasirpucit/software-factory/v0/install.sh -o /tmp/install-factory.sh
   bash /tmp/install-factory.sh --dry-run
   ```

   Tell the user the detected stack, the checks, the files, every warning, and what will be created
   on GitHub (labels and the `factory-reports` branch). If the stack is wrong or `none`, say what you
   see in the project yourself.
3. **Ask for a yes, then install.** `--yes` skips the script's own question, so only use it after the
   user agreed:

   ```bash
   bash /tmp/install-factory.sh --yes
   ```

   It commits to the branch `install-software-factory` and pushes nothing.
4. **Handle `*.suggested` files.** The project already had these files. Show the differences, agree
   with the user on what to take over, then delete the `.suggested` files. Don't commit them.
5. **Make the checks right.** Read `scripts/checks.sh` and compare it with what the project's CI and
   README run. Install the dependencies with the command from `stack.install`, then run
   `bash scripts/checks.sh`. If a check fails, tell the user: fix the code or change the script, as
   they prefer. Never drop or weaken a check just to make it pass.
6. **Complete the settings.** Ask the user about `human_reviewers` and `board` in
   `factory.config.json`. Leave `autonomy` at `suggest`. Suggest `sensitive_paths_add` entries for the
   project's build configuration and risky code. See [docs/configuration.md](docs/configuration.md).
7. **Check `CLAUDE.md`.** Every agent reads it. If it is missing, offer to write one: structure,
   conventions, how to test. Rules for one agent only go in `.factory/agents/`, see
   [docs/agents.md](docs/agents.md).
8. **Commit** your changes to the same branch. **Ask before you push** or open the PR.
9. **Leave the secrets to the user.** Give them the commands from
   [Setup on GitHub](#setup-on-github) to run themselves. Never ask them to paste a token or key into
   the chat, and never write one to a file.
10. **Finish** with what is done, what you didn't verify, and what the user still has to do.

## With the script

```bash
curl -fsSL https://raw.githubusercontent.com/yasirpucit/software-factory/v0/install.sh -o /tmp/install-factory.sh
bash /tmp/install-factory.sh
```

| Option | What |
|---|---|
| `--ref REF` | Installs another version: a tag, branch or full commit SHA. Default: `v0` |
| `--dry-run` | Only shows the plan |
| `--yes` | Doesn't ask for confirmation |
| `--with-examples` | Also copies the example agent rules to `.factory/agents/`. Replace them with your own |

What it does:

1. Downloads software-factory to a temporary folder, and detects the stack. It runs nothing from your
   project.
2. Creates the branch `install-software-factory` and commits these files. Nothing is pushed.

   | File | What |
   |---|---|
   | `scripts/checks.sh` | Runs the checks your project has. If none were found, it fails until you edit it |
   | `factory.config.json` | The detected stack, your time zone, and the defaults for the rest |
   | `.github/workflows/factory-*.yml` | Start the factory's workflows |
   | `.gitignore` | Ignores the factory's working files, but not `.factory/agents/` |

3. With `gh` logged in, creates the factory's labels and the `factory-reports` branch on GitHub.
4. Prints what is left to do.

It never overwrites a file. If `scripts/checks.sh` or a workflow already exists, the new version is
written next to it as `*.suggested` and not committed. An existing `factory.config.json` is kept.

## By hand

1. Copy `templates/callers/*.yml` to `.github/workflows/`, keeping the names. For another version than
   `v0`, change both `@v0` and `factory_ref`.
2. Write `scripts/checks.sh`: it must run your lint, type check, tests and build, and fail if one of
   them fails. Or let the generator write it, from a clone of software-factory:

   ```bash
   python3 factory/installer/detect.py /path/to/project \
     | python3 factory/installer/generate_checks.py /path/to/project --version v0
   ```

3. Write `factory.config.json`, see [docs/configuration.md](docs/configuration.md). `stack` matters
   most.
4. Add these lines to `.gitignore`. If it has `.factory/`, remove that line:

   ```
   .factory/*
   !.factory/agents/
   ```

5. Create the labels in [factory/installer/labels.tsv](factory/installer/labels.tsv) (name, colour,
   description), with the same names. From a clone of software-factory:

   ```bash
   while IFS=$'\t' read -r name color description; do
     gh label create "$name" -R OWNER/REPO --color "$color" --description "$description" </dev/null
   done < factory/installer/labels.tsv
   ```

6. Create the `factory-reports` branch. It has no history in common with your code and holds only a
   README at first. In a **new, empty folder**, not in your project:

   ```bash
   git init -b factory-reports
   curl -fsSL https://raw.githubusercontent.com/yasirpucit/software-factory/v0/templates/reports/README.md -o README.md
   git add README.md && git commit -m "Start the factory reports branch"
   git push https://github.com/OWNER/REPO factory-reports
   ```

## Setup on GitHub

1. **GitHub App.** The factory works as its own app, so that its PRs start workflows. If you don't
   have one yet, create it under Settings → Developer settings → GitHub Apps. It needs read and write
   access to **contents**, **issues** and **pull requests**, and no webhook. Generate a private key,
   and install the app on the project. Then:

   ```bash
   gh variable set FACTORY_APP_CLIENT_ID -R OWNER/REPO
   gh secret set FACTORY_APP_PRIVATE_KEY -R OWNER/REPO < path/to/key.pem
   ```

2. **Claude.** `claude setup-token` prints a token. `gh` asks for the value, so it doesn't end up in
   your shell history:

   ```bash
   gh secret set CLAUDE_CODE_OAUTH_TOKEN -R OWNER/REPO
   ```

3. **Board (optional).** Create a GitHub project with these fields, and set
   [`board`](docs/configuration.md#board). Upper and lower case don't matter; a missing field is
   skipped with a warning.

   | Field | Type | Options |
   |---|---|---|
   | Status | single select | Intake, Building, Checking, Reviewing, Ready to merge, Closed |
   | Risk | single select | low, medium, high |
   | Waiting on you | single select | ❓ Answer question, 🚧 Builder blocked, 🛡️ Escalated, ⚠️ Run failed, 🚫 PR closed |
   | Outcome | single select | ✅ Merged, 🚫 Rejected, 🗑️ Not planned |
   | Round | number | |
   | Results, Last | text | |

   The board needs its own token, a classic one with the `project` scope:

   ```bash
   gh secret set FACTORY_PROJECT_TOKEN -R OWNER/REPO
   ```

4. **Auto-merge (optional).** For `autonomy` `auto-low` or `auto-medium`, turn on "Allow auto-merge" in
   the repository's settings.

## Try it

Merge the installation PR first: the factory reads its workflows, settings and checks from the default
branch. Then create a small issue with a clear goal and acceptance criteria, and add the `factory`
label. Intake answers on the issue within a few minutes.
