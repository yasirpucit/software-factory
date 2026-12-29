#!/usr/bin/env python3
"""Offline tests for install.sh and factory/installer/.

The sample projects are in tests/fixtures/. The tools they need (npm, go, ...) are replaced by
fakes that only write down how they were called, and so is gh.

Usage: python3 tests/test_installer.py
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(REPO, "tests/fixtures")
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(REPO, "factory/installer"), os.path.join(REPO, "factory/scripts")]
import detect  # noqa: E402
import load_config  # noqa: E402

# fixture: toolchain, version, package manager, install, steps
EXPECTED = {
    "node-vitest": ("node", "22.22.3", "npm", "npm ci", [
        ("lint", "npm run lint"), ("type check", "npm run typecheck"),
        ("tests", "npm test"), ("build", "npm run build")]),
    "node-no-typecheck": ("node", "20.11.1", "pnpm", "corepack enable && pnpm install --frozen-lockfile", [
        ("type check", "pnpm exec tsc -p tsconfig.app.json --noEmit"), ("build", "pnpm run build")]),
    "nestjs": ("node", "", "npm", "npm ci", [
        ("lint", "npm run lint -- --no-fix"), ("type check", "npx tsc --noEmit"),
        ("tests", "npm test"), ("build", "npm run build")]),
    "python-poetry": ("python", "3.13", "poetry", "pip install poetry && poetry install", [
        ("lint", "poetry run ruff check ."), ("type check", "poetry run mypy"), ("tests", "poetry run pytest")]),
    "python-pip": ("python", "3.11", "pip", "pip install -r requirements.txt flake8", [
        ("lint", "python3 -m flake8 ."), ("tests", "python3 -m pytest")]),
    "go": ("go", "1.22", "go", "go mod download", [
        ("format", "gofmt -l ."), ("lint", "go vet ./..."), ("tests", "go test ./..."), ("build", "go build ./...")]),
    "rust": ("rust", "1.83.0", "cargo", "cargo fetch", [
        ("format", "cargo fmt --check"), ("lint", "cargo clippy -- -D warnings"),
        ("tests", "cargo test"), ("build", "cargo build")]),
    "gradle": ("java", "17", "gradle-wrapper", "./gradlew dependencies", [
        ("check and build", "./gradlew check build")]),
    "maven": ("java", "17", "maven", "mvn -B dependency:go-offline", [("verify", "mvn -B verify")]),
    "unknown": ("none", "", "", "", []),
}

FAKE_TOOL = """#!/usr/bin/env bash
echo "${0##*/} $*" >> "$CALLS"
[ "${0##*/} $*" != "${FAIL:-}" ]
"""

# Answers like a repository with the label "Factory" and, with FAKE_REPORTS set, the reports branch.
FAKE_GH = """#!/usr/bin/env bash
echo "gh $*" >> "$CALLS"
case "$*" in
  "auth status"*) [ -z "${LOGGED_OUT:-}" ] ;;
  "label list"*) printf 'bug\\nFactory\\n' ;;
  *matching-refs*) printf '%s' "${FAKE_REPORTS:-}" ;;
  *git/trees*) cat >> "$CALLS"; echo tree1 ;;
  *git/commits*) echo commit1 ;;
esac
"""


def run(args, cwd, env=None, stdin=None):
    return subprocess.run(args, cwd=cwd, env=env, input=stdin, capture_output=True, text=True, start_new_session=True)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.bin, self.calls_file = os.path.join(self.root, "bin"), os.path.join(self.root, "calls")
        os.makedirs(self.bin)
        for tool in ("npm", "npx", "pnpm", "poetry", "go", "gofmt", "cargo", "mvn"):
            self.write(os.path.join(self.bin, tool), FAKE_TOOL, True)
        self.env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"], "CALLS": self.calls_file,
                    "GIT_CONFIG_GLOBAL": os.devnull, "TZ": "Asia/Karachi", "GIT_AUTHOR_NAME": "t",
                    "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def write(self, path, text, executable=False):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        if executable:
            os.chmod(path, 0o755)

    def read(self, *parts):
        with open(os.path.join(self.root, *parts), encoding="utf-8") as f:
            return f.read()

    def calls(self):
        return self.read(self.calls_file).splitlines() if os.path.exists(self.calls_file) else []

    def git(self, *args, cwd=None):
        r = run(["git", *args], cwd or self.project, self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def make_project(self, fixture):
        self.project = os.path.join(self.root, "project")
        shutil.rmtree(self.project, ignore_errors=True)
        shutil.copytree(os.path.join(FIXTURES, fixture), self.project)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def folder(self, files):
        """A project with only these files, as detect.py sees it."""
        folder = tempfile.mkdtemp(dir=self.root)
        for name, text in files.items():
            self.write(os.path.join(folder, name), text if isinstance(text, str) else json.dumps(text))
        return detect.detect(folder)


class DetectAndGenerate(Base):
    def generate(self, fixture):
        self.make_project(fixture)
        found = run([sys.executable, os.path.join(REPO, "factory/installer/detect.py"), self.project], REPO)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(self.generate_from(found.stdout), "Wrote scripts/checks.sh\n")
        return json.loads(found.stdout)

    def generate_from(self, found):
        r = run([sys.executable, os.path.join(REPO, "factory/installer/generate_checks.py"), self.project,
                 "--version", "v9.9.9", "--date", "2026-01-02"], REPO, stdin=found)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def checks(self, **env):
        if os.path.exists(self.calls_file):
            os.remove(self.calls_file)
        return run(["bash", "scripts/checks.sh"], self.project, {**self.env, **env})

    def test_every_fixture_is_covered(self):
        self.assertEqual(set(os.listdir(FIXTURES)), set(EXPECTED))

    def test_detects_and_generates(self):
        for fixture, (toolchain, version, manager, install, steps) in EXPECTED.items():
            with self.subTest(fixture):
                found = self.generate(fixture)
                self.assertEqual((found["toolchain"], found["version"], found["package_manager"], found["install"]),
                                 (toolchain, version, manager, install))
                self.assertEqual([(s["name"], s["command"]) for s in found["steps"]], steps)

                path = os.path.join(self.project, "scripts/checks.sh")
                self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
                self.assertEqual(run(["bash", "-n", path], REPO).returncode, 0)
                text = self.read(path)
                self.assertIn("Generated by software-factory v9.9.9 on 2026-01-02.", text)
                self.assertIn(f"# Detected stack: {toolchain}", text)
                self.assertIn("This file is yours: edit it freely; the factory runs it from your default branch", text)
                # Only the steps that exist.
                self.assertEqual(re.findall(r"^run (?:'([^']+)'|(\S+)) ", text, re.M),
                                 [(n, "") if " " in n else ("", n) for n, _ in steps])

    def test_generated_scripts_run_the_steps_in_order(self):
        for fixture, (_, _, _, _, steps) in EXPECTED.items():
            commands = [c for _, c in steps if not c.startswith(("gofmt", "python3", "./gradlew"))]
            if not commands:
                continue
            with self.subTest(fixture):
                self.generate(fixture)
                # Leave out what isn't a fake tool: python3 is the real one.
                script = os.path.join(self.project, "scripts/checks.sh")
                self.write(script, self.read(script).replace("python3 -m", "true"))
                r = self.checks()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual([c for c in self.calls() if not c.startswith("gofmt")], commands)
                self.assertEqual(re.findall(r"^PASS  (.*)$", r.stdout, re.M), [n for n, _ in steps])
                self.assertIn("PASS: all checks passed", r.stdout)

    def test_stops_at_the_first_failure(self):
        self.generate("node-vitest")
        r = self.checks(FAIL="npm run typecheck")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.calls(), ["npm run lint", "npm run typecheck"])
        self.assertIn("PASS  lint\nFAIL  type check\nFAIL: stopped at type check (exit code 1)", r.stdout)

    def test_steps_run_without_colour_and_as_ci(self):
        self.generate("gradle")
        self.write(os.path.join(self.project, "gradlew"), '#!/bin/sh\necho "NO_COLOR=$NO_COLOR CI=$CI $*"\n', True)
        self.assertIn("NO_COLOR=1 CI=1 check build", self.checks().stdout)

    def test_go_files_that_are_not_formatted_fail(self):
        self.generate("go")
        self.write(os.path.join(self.bin, "gofmt"), '#!/usr/bin/env bash\necho "$2"\n', True)
        r = self.checks()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Not formatted, run gofmt -w on:\nadd.go\nadd_test.go", r.stdout)

    def test_nothing_detected_fails_with_a_message(self):
        self.generate("unknown")
        r = self.checks()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, "Edit scripts/checks.sh: add your lint, test and build commands\n")
        self.assertIn("There is a node project in a subfolder: web/package.json",
                      self.read(self.project, "scripts/checks.sh"))

    def test_never_overwrites_checks(self):
        self.make_project("go")
        self.write(os.path.join(self.project, "scripts/checks.sh"), "mine\n")
        out = self.generate_from(json.dumps(detect.detect(self.project)))
        self.assertIn("wrote scripts/checks.sh.suggested", out)
        self.assertEqual(self.read(self.project, "scripts/checks.sh"), "mine\n")
        self.assertIn("run tests go test", self.read(self.project, "scripts/checks.sh.suggested"))


class Detect(Base):
    def test_version_ranges(self):
        for allowed, expected in {
            ">=18": "22.22.3", "22.x": "22.22.3", "^20.9.0": "20", "^18 || ^20": "20", "~20.9.0": "20.9",
            "20.9.1": "20.9.1", ">=23": "23", "18 - 20": "18", ">=24.0.0-rc.1": "24", "<18": None, "latest": None,
        }.items():
            self.assertEqual(detect.pick_version(allowed, "22.22.3", 1), expected, allowed)
        for allowed, expected in {
            ">=3.9": "3.12", ">=3.10,<3.12": "3.10", "^3.11": "3.12", "~=3.10.2": "3.10", "==3.11.*": "3.11",
            ">3.12": "3.13", ">=3.9,!=3.9.7": "3.12", "==3.11.4": "3.11.4",
        }.items():
            self.assertEqual(detect.pick_version(allowed, "3.12", 2), expected, allowed)

    def test_mixed_and_broken_projects(self):
        r = self.folder({"package.json": {}, "go.mod": "module x\n"})
        self.assertEqual((r["toolchain"], r["steps"]), ("none", []))
        self.assertEqual(r["reasons"], ["More than one toolchain found: node (package.json), go (go.mod)"])
        r = self.folder({"package.json": "{oops"})
        self.assertEqual((r["toolchain"], r["reasons"]), ("none", ["package.json is not valid JSON"]))
        self.assertEqual(self.folder({})["toolchain"], "none")

    def test_node_package_managers(self):
        for files, manager, install in (
            ({"yarn.lock": "# yarn lockfile v1\n"}, "yarn", "corepack enable && yarn install --frozen-lockfile"),
            ({"yarn.lock": "__metadata:\n  version: 8\n"}, "yarn", "corepack enable && yarn install --immutable"),
            ({"pnpm-lock.yaml": "", ".nvmrc": "25"}, "pnpm",
             "npm install -g corepack && corepack enable && pnpm install --frozen-lockfile"),
            ({}, "npm", "npm install"),
        ):
            r = self.folder({"package.json": {"scripts": {"test": "jest"}}, **files})
            self.assertEqual((r["package_manager"], r["install"]), (manager, install))
            self.assertEqual(r["steps"], [{"name": "tests", "command": f"{manager} test"}])
            self.assertEqual(r["commands"], [] if manager == "npm" else [f"{manager} test:*"])

    def test_node_scripts_that_never_end_or_change_files(self):
        r = self.folder({"package.json": {"scripts": {"test": "jest --watch", "lint": "eslint . --fix && prettier -w ."}}})
        self.assertEqual([s["command"] for s in r["steps"]], ["npm run lint"])
        self.assertTrue(any("never end" in x for x in r["reasons"]))
        self.assertTrue(any("--fix" in x for x in r["warnings"]))
        r = self.folder({"package.json": {"scripts": {"test": "ng test --watch=false"}}})
        self.assertEqual([s["command"] for s in r["steps"]], ["npm test"])

    def test_python_tools_and_installs(self):
        r = self.folder({"pyproject.toml": '[project]\nname = "x"\nrequires-python = ">=3.10"\ndependencies = ["httpx[http2]"]\n'
                                           '[project.optional-dependencies]\ndev = [\n  "pytest>=8", # tests\n  "pytest-cov",\n]\n'
                                           "[tool.ruff.lint]\nselect = []\n"})
        self.assertEqual(r["install"], "pip install -e '.[dev]' ruff")
        self.assertEqual([s["command"] for s in r["steps"]], ["python3 -m ruff check .", "python3 -m pytest"])
        r = self.folder({"pyproject.toml": '[project]\nname = "x"\n[dependency-groups]\ndev = ["mypy"]\n', "uv.lock": ""})
        self.assertEqual((r["package_manager"], [s["command"] for s in r["steps"]]), ("uv", ["uv run mypy ."]))
        r = self.folder({"requirements.txt": "pytest-asyncio\nmypy-extensions\n"})
        self.assertEqual(r["steps"], [])

    def test_java_versions(self):
        for files, version in (
            ({"build.gradle": "sourceCompatibility = '1.8'\n"}, "8"),
            ({"build.gradle": "java { sourceCompatibility = JavaVersion.VERSION_21 }\n"}, "21"),
            ({"build.gradle.kts": "kotlin { jvmToolchain(17) }\n"}, "17"),
            ({"pom.xml": "<java.version>21</java.version>"}, "21"),
        ):
            self.assertEqual(self.folder(files)["version"], version, files)
        self.assertEqual(self.folder({"build.gradle": "", "gradlew": ""})["steps"][0]["command"],
                         "sh ./gradlew check build")
        self.assertEqual(self.folder({"pom.xml": "<modules>"})["install"], "")


class Install(Base):
    @classmethod
    def setUpClass(cls):
        """A copy of this repo as it is now, also what isn't committed, that install.sh can download."""
        cls.engine = tempfile.TemporaryDirectory()
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull}
        files = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO,
                               capture_output=True, text=True, check=True).stdout.split("\0")
        for name in filter(None, files):
            if os.path.isfile(os.path.join(REPO, name)):
                os.makedirs(os.path.join(cls.engine.name, os.path.dirname(name)), exist_ok=True)
                shutil.copy2(os.path.join(REPO, name), os.path.join(cls.engine.name, name))
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"], ["tag", "v0"], ["tag", "v0.9.0"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cls.engine.name, env=env, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.engine.cleanup()

    def setUp(self):
        super().setUp()
        self.env["SOFTWARE_FACTORY_REPO"] = self.engine.name
        self.write(os.path.join(self.bin, "gh"), FAKE_GH, True)
        self.make_project("node-vitest")
        self.git("remote", "add", "origin", "git@github.com:yasirpucit/demo.git")

    def install(self, *args, ok=True, **env):
        r = run(["bash", os.path.join(REPO, "install.sh"), *args], self.project, {**self.env, **env})
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def committed(self):
        return self.git("show", "--name-only", "--format=", "HEAD").split()

    def writes(self):
        """The calls that change something on GitHub."""
        return [c for c in self.calls() if c.startswith(("gh label create", "gh api")) and "matching-refs" not in c]

    def test_installs(self):
        out = self.install("--yes")
        callers = sorted(f".github/workflows/{n}" for n in os.listdir(os.path.join(REPO, "templates/callers")))
        self.assertEqual(self.committed(), sorted([".gitignore", *callers, "factory.config.json", "scripts/checks.sh"]))
        self.assertEqual(self.git("branch", "--show-current").strip(), "install-software-factory")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "HEAD~1"), self.git("rev-parse", "main"))
        for path in callers:
            self.assertEqual(self.read(self.project, path), self.read(REPO, "templates/callers", os.path.basename(path)))
        self.assertRegex(self.read(self.project, "scripts/checks.sh"), r"software-factory v0 \([0-9a-f]{7,}\) on \d{4}-")
        for text in ("git push -u origin install-software-factory", "CLAUDE_CODE_OAUTH_TOKEN", "FACTORY_APP_PRIVATE_KEY",
                     "FACTORY_PROJECT_TOKEN", "FACTORY_APP_CLIENT_ID", "docs/configuration.md", "CLAUDE.md"):
            self.assertIn(text, out)

    def test_config_is_valid_and_loads(self):
        schema = load_config.read_json("schema/factory.config.schema.json")
        for fixture, (toolchain, version, _, install, _) in EXPECTED.items():
            with self.subTest(fixture):
                self.make_project(fixture)
                self.install("--yes")
                config = json.loads(self.read(self.project, "factory.config.json"))
                for key, value in config.items():
                    self.assertEqual(load_config.check_setting(key, value, schema), [])
                self.assertEqual((config["timezone"], config["autonomy"], config["board"], config["human_reviewers"]),
                                 ("Asia/Karachi", "suggest", None, []))
                self.assertNotIn("sensitive_paths", config)
                stack = load_config.complete_stack(config["stack"])
                self.assertEqual((stack["toolchain"], stack["install"]), (toolchain, install))
                if version:
                    self.assertEqual(stack["version"], version)

    def test_creates_what_is_missing_on_github(self):
        self.install("--yes")
        with open(os.path.join(REPO, "factory/installer/labels.tsv"), encoding="utf-8") as f:
            labels = [line.rstrip("\n").split("\t") for line in f]
        self.assertEqual([c for c in self.writes() if "label" in c],
                         [f"gh label create {n} -R yasirpucit/demo --color {c} --description {d}"
                          for n, c, d in labels if n != "factory"])  # exists, as "Factory"
        api = [c for c in self.writes() if "gh api" in c]
        self.assertEqual(len(api), 3)
        self.assertNotIn("parent", api[1])
        self.assertIn("-f ref=refs/heads/factory-reports -f sha=commit1", api[2])

    def test_keeps_an_existing_reports_branch(self):
        self.install("--yes", FAKE_REPORTS="refs/heads/factory-reports\n")
        self.assertFalse([c for c in self.writes() if "gh api" in c])

    def test_works_without_github(self):
        out = self.install("--yes", LOGGED_OUT="1")
        self.assertEqual(self.writes(), [])
        self.assertIn("gh is not logged in", out)
        self.assertIn("factory.config.json", self.committed())

    def test_works_without_a_remote(self):
        self.git("remote", "remove", "origin")
        out = self.install("--yes")
        self.assertEqual(self.writes(), [])
        self.assertIn("the 'origin' remote is not a GitHub repository", out)
        self.assertIn("factory.config.json", self.committed())

    def test_dry_run_changes_nothing(self):
        before = self.git("for-each-ref")
        out = self.install("--dry-run", "--with-examples")
        self.assertIn("create     scripts/checks.sh", out)
        self.assertIn("create     .factory/agents/builder.md", out)
        self.assertIn("create the labels: factory:needs-human", out)
        self.assertEqual((self.git("status", "--porcelain", "--ignored"), self.git("for-each-ref")), ("", before))
        self.assertEqual(self.writes(), [])

    def test_asks_first(self):
        # There is no terminal here, so it must stop instead of going ahead.
        out = self.install(ok=False)
        self.assertIn("run again with --yes", out)
        self.assertEqual((self.git("status", "--porcelain"), self.writes()), ("", []))

    def test_never_overwrites(self):
        mine = {"scripts/checks.sh": "mine\n", "factory.config.json": "{}\n", ".github/workflows/factory-stop.yml": "mine\n"}
        for path, text in mine.items():
            self.write(os.path.join(self.project, path), text)
        same = ".github/workflows/factory-board.yml"
        self.write(os.path.join(self.project, same), self.read(REPO, "templates/callers/factory-board.yml"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        out = self.install("--yes")
        for path, text in mine.items():
            self.assertEqual(self.read(self.project, path), text)
            self.assertNotIn(path, self.committed())
        self.assertIn(f"unchanged  {same}", out)
        # For the user to compare, so not in the commit.
        self.assertEqual(self.git("status", "--porcelain").split(),
                         ["??", ".github/workflows/factory-stop.yml.suggested", "??", "scripts/checks.sh.suggested"])

    def test_gitignore(self):
        for before, added in (
            (None, [".factory/*", "!.factory/agents/"]),
            ("dist", [".factory/*", "!.factory/agents/"]),
            (".factory/\n", ["!.factory/", ".factory/*", "!.factory/agents/"]),
            ("node_modules\n.factory/*\n!.factory/agents/\n", None),
        ):
            with self.subTest(before):
                self.make_project("go")
                if before is not None:
                    self.write(os.path.join(self.project, ".gitignore"), before)
                    self.git("add", "-A")
                    self.git("commit", "-q", "-m", "x")
                self.install("--yes", "--with-examples")
                if added is None:
                    self.assertEqual(self.read(self.project, ".gitignore"), before)
                else:
                    text = self.read(self.project, ".gitignore")
                    self.assertTrue(text.startswith((before or "").rstrip("\n") + "\n"))
                    self.assertEqual([l for l in text[len(before or ""):].splitlines() if l and l[0] != "#"], added)
                self.assertIn(".factory/agents/builder.md", self.committed())
                self.write(os.path.join(self.project, ".factory/issue.md"), "x")
                self.write(os.path.join(self.project, ".factory/agents/new.md"), "x")
                self.assertEqual(self.git("status", "--porcelain", "-uall"), "?? .factory/agents/new.md\n")

    def test_ref_is_used_everywhere(self):
        self.install("--yes", "--ref", "v0.9.0")
        text = self.read(self.project, ".github/workflows/factory-2-build.yml")
        self.assertIn("build.yml@v0.9.0\n", text)
        self.assertIn("factory_ref: v0.9.0\n", text)
        self.assertIn("/v0.9.0/schema/", self.read(self.project, "factory.config.json"))

    def test_refuses(self):
        self.assertIn("could not download 'nope'", self.install("--yes", "--ref", "nope", ok=False))
        self.assertIn("not a valid version", self.install("--ref", "--upload-pack=x", ok=False))
        self.assertIn("unknown option", self.install("--force", ok=False))
        self.write(os.path.join(self.project, "package.json"), "{}")
        self.assertIn("uncommitted changes", self.install("--yes", ok=False))
        self.git("checkout", "-q", "package.json")
        self.git("branch", "install-software-factory")
        self.assertIn("already exists", self.install("--yes", ok=False))

    def test_warns_about_another_owner(self):
        self.assertNotIn("another owner", self.install("--dry-run"))
        self.git("remote", "set-url", "origin", "https://github.com/someone/demo")
        self.assertIn("someone/demo has another owner", self.install("--dry-run"))

    def test_labels_cover_the_workflows(self):
        with open(os.path.join(REPO, "factory/installer/labels.tsv"), encoding="utf-8") as f:
            labels = {line.split("\t")[0] for line in f}
        used = set()
        for name in os.listdir(os.path.join(REPO, ".github/workflows")):
            used |= set(re.findall(r"\bfactory:[a-z]+(?:-[a-z]+)*", self.read(REPO, ".github/workflows", name)))
        self.assertTrue(used)
        self.assertLessEqual(used, labels)


if __name__ == "__main__":
    unittest.main()
