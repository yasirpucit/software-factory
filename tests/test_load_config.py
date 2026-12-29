#!/usr/bin/env python3
"""Offline tests for factory/scripts/load_config.py.

Runs the real script against a small local server that stands in for the GitHub API.

Usage: python3 tests/test_load_config.py
"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "factory/scripts/load_config.py")
CONFIG = "factory.config.json"
LEGACY = ".github/factory-sensitive-paths.txt"
NOTICE = "No factory.config.json; using repo variables (deprecated)"
ALL_VARS = {"FACTORY_AUTONOMY": "auto-low", "FACTORY_MAX_ROUNDS": "5", "FACTORY_TIMEZONE": "Asia/Qatar",
            "FACTORY_HUMAN_REVIEWERS": "alice, my-org/leads", "FACTORY_PROJECT_OWNER": "alice",
            "FACTORY_PROJECT_NUMBER": "7"}


def read_json(path):
    with open(os.path.join(REPO, path), encoding="utf-8") as f:
        return json.load(f)


DEFAULTS = read_json("factory/defaults.json")
ROUTING = read_json("factory/routing.json")
SCHEMA = read_json("schema/factory.config.schema.json")
TOOLCHAINS = read_json("factory/toolchains.json")


class FakeGitHub(http.server.BaseHTTPRequestHandler):
    """Serves server.branches: {branch: {path: text}}; the branch "" is the default one."""

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        ref = urllib.parse.parse_qs(url.query).get("ref", [""])[0]
        path = urllib.parse.unquote(url.path).split("/contents/", 1)[1]
        self.server.asked.append((ref, path))
        files = self.server.branches.get(ref.replace("refs/heads/", "", 1))
        if self.server.status != 200:
            status, body = self.server.status, ""
        elif files is not None and path == "":
            status, body = 200, "[]"
        elif files is not None and path in files:
            status, body = 200, files[path]
        else:
            status, body = 404, ""
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class Result:
    def __init__(self, process, outputs):
        self.code, self.log, self.out = process.returncode, process.stdout + process.stderr, outputs

    def plain(self):
        """The outputs without the file paths and the stack."""
        return {k: v for k, v in self.out.items() if not k.endswith("_file") and not k.startswith("stack_")}

    def stack(self):
        return tuple(self.out[f"stack_{k}"] for k in ("toolchain", "version", "install"))

    def commands(self):
        return self.out["stack_commands"].split(",")

    def paths(self):
        with open(self.out["sensitive_paths_file"], encoding="utf-8") as f:
            return f.read().splitlines()

    def routing(self):
        with open(self.out["routing_file"], encoding="utf-8") as f:
            return json.load(f)


class LoadConfig(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
        self.server.asked, self.server.status = [], 200
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def load(self, branches, variables=(), event="issues"):
        """Runs the script. Config files may be given as objects."""
        self.server.branches = {
            branch: {p: t if isinstance(t, str) else json.dumps(t) for p, t in files.items()}
            for branch, files in branches.items()}
        event_file, output = os.path.join(self.tmp, "event.json"), os.path.join(self.tmp, "output")
        with open(event_file, "w", encoding="utf-8") as f:
            json.dump({"pull_request": {"base": {"ref": "release/1"}, "head": {"ref": "factory/issue-5"}}}
                      if event == "pull_request" else {}, f)
        open(output, "w").close()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("FACTORY_", "GITHUB_"))}
        env.update({"GITHUB_API_URL": f"http://127.0.0.1:{self.server.server_port}", "no_proxy": "127.0.0.1",
                    "GITHUB_REPOSITORY": "owner/repo", "GITHUB_EVENT_NAME": event, "GITHUB_EVENT_PATH": event_file,
                    "GITHUB_OUTPUT": output, "RUNNER_TEMP": self.tmp, "GH_TOKEN": "x"}, **dict(variables))
        process = subprocess.run([sys.executable, SCRIPT], env=env, capture_output=True, text=True)
        with open(output, encoding="utf-8") as f:
            return Result(process, dict(line.rstrip("\n").split("=", 1) for line in f))

    def assert_error(self, result, *texts):
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(result.out, {}, "an invalid config must give no outputs")
        self.assertNotIn("Traceback", result.log)
        for text in texts:
            self.assertIn(text, result.log)

    # ---- file present

    def test_config_file_wins_over_variables(self):
        r = self.load({"": {CONFIG: {
            "autonomy": "auto-medium", "max_rounds": 0, "timezone": "Europe/Berlin", "human_reviewers": ["bob", "carol"],
            "board": {"owner": "my-org", "number": 2}, "sensitive_paths": ["^db/"]},
            LEGACY: "^old/\n"}}, ALL_VARS)
        self.assertEqual(r.code, 0, r.log)
        self.assertNotIn(NOTICE, r.log)
        self.assertEqual(r.plain(), {
            "autonomy": "auto-medium", "max_rounds": "0", "timezone": "Europe/Berlin", "human_reviewers": "bob,carol",
            "board_owner": "my-org", "board_number": "2"})
        self.assertEqual(r.paths(), ["^db/", r"^\.github/", r"^factory\.config\.json$", r"^\.factory/"])

    def test_missing_keys_use_variables_then_defaults(self):
        r = self.load({"": {CONFIG: {"autonomy": "suggest"}}}, {"FACTORY_MAX_ROUNDS": "5"})
        self.assertEqual((r.out["autonomy"], r.out["max_rounds"], r.out["timezone"]), ("suggest", "5", "UTC"))

    def test_null_board_turns_the_board_off(self):
        r = self.load({"": {CONFIG: {"board": None}}}, ALL_VARS)
        self.assertEqual((r.out["board_owner"], r.out["board_number"]), ("", ""))

    def test_pull_request_reads_the_base_branch_only(self):
        evil = {CONFIG: {"autonomy": "auto-medium", "sensitive_paths": []}}
        r = self.load({"release/1": {CONFIG: {"autonomy": "auto-low"}}, "factory/issue-5": evil, "": evil},
                      event="pull_request")
        self.assertEqual(r.out["autonomy"], "auto-low")
        self.assertEqual({ref for ref, _ in self.server.asked}, {"refs/heads/release/1"})

    def test_other_events_read_the_default_branch(self):
        for event in ("issues", "issue_comment", "schedule", "workflow_dispatch"):
            with self.subTest(event):
                r = self.load({"": {CONFIG: {"max_rounds": 9}}}, event=event)
                self.assertEqual(r.out["max_rounds"], "9")
        self.assertEqual({ref for ref, _ in self.server.asked}, {""})

    # ---- file missing

    def test_no_file_uses_variables(self):
        r = self.load({"": {LEGACY: "# comment\n\n^old/\n(^|/)auth/\r\n"}}, ALL_VARS)
        self.assertEqual(r.code, 0, r.log)
        self.assertIn(f"::notice::{NOTICE}", r.log)
        self.assertEqual(r.plain(), {
            "autonomy": "auto-low", "max_rounds": "5", "timezone": "Asia/Qatar",
            "human_reviewers": "alice,my-org/leads", "board_owner": "alice", "board_number": "7"})
        # The old list doesn't know factory.config.json: a PR must not add one unseen.
        self.assertEqual(r.paths(), ["^old/", "(^|/)auth/", r"^\.github/", r"^factory\.config\.json$", r"^\.factory/"])
        self.assertEqual(r.routing(), ROUTING)

    def test_no_file_and_no_variables_uses_defaults(self):
        r = self.load({"": {}}, {name: "" for name in ALL_VARS})
        self.assertEqual(r.plain(), {
            "autonomy": "suggest", "max_rounds": "3", "timezone": "UTC", "human_reviewers": "",
            "board_owner": "", "board_number": ""})
        self.assertEqual(r.paths(), DEFAULTS["sensitive_paths"])

    def test_unreadable_repository_is_not_a_missing_file(self):
        self.assert_error(self.load({}, ALL_VARS), "no read access")
        self.server.status = 403
        self.assert_error(self.load({"": {}}, ALL_VARS), "HTTP 403")

    # ---- invalid values

    def test_invalid_values(self):
        cases = [
            ({"autonomy": "yolo"}, 'autonomy: must be one of "suggest", "auto-low", "auto-medium", got "yolo"'),
            ({"max_rounds": "3"}, 'max_rounds: must be a whole number, got "3"'),
            ({"max_rounds": True}, "max_rounds: must be a whole number, got true"),
            ({"max_rounds": -1}, "max_rounds: must be 0 or more, got -1"),
            ({"timezone": "Mars/Base"}, 'timezone: "Mars/Base" is not a known time zone'),
            ({"timezone": "UTC\n"}, "timezone: "),
            ({"human_reviewers": "bob"}, 'human_reviewers: must be a list, got "bob"'),
            ({"human_reviewers": ["ok", "@bob"]}, 'human_reviewers[1]: "@bob" is not valid'),
            ({"board": {"owner": "me"}}, 'board: "number" is missing'),
            ({"board": {"owner": "me", "number": 0}}, "board.number: must be 1 or more, got 0"),
            ({"sensitive_paths": ["^ok/", "(oops"]}, 'sensitive_paths[1]: "(oops" is not a valid extended regular'),
            ({"sensitive_paths": [""]}, "sensitive_paths[0]: "),
            ({"sensitive_paths": ["^a/\n^b/"]}, "sensitive_paths[0]: "),
            ({"autnomy": "suggest"}, 'unknown key "autnomy", expected one of: '),
            ({"routing": {"hihg": {}}}, 'routing: unknown key "hihg"'),
            ({"routing": {"high": {"approver": None}}}, "routing.high.approver: must be a string, got null"),
            ({"routing": {"high": {"reviewers": {"code": "opus --max-turns 9"}}}}, "routing.high.reviewers.code: "),
            ({"stack": {"toolchain": "ruby"}}, 'stack.toolchain: must be one of "node", "python", "go", "java"'),
            ({"stack": {"version": 3.12}}, "stack.version: must be a string, got 3.12"),
            ({"stack": {"toolchain": "none", "version": "1"}}, 'stack.version: the toolchain "none" has no version'),
            ({"stack": {"install": "a\nb"}}, "stack.install: "),
            ({"stack": {"commands": ["make test", 'x" --dangerous']}}, "stack.commands[1]: "),
            ({"stack": {"commands": ["a,b"]}}, "stack.commands[0]: "),
            ({"stack": {"commands": ["*"]}}, "stack.commands[0]: "),
            ({"stack": {"commands": ["Bash(make)"]}}, "stack.commands[0]: "),
            ({"sensitive_paths_add": ["(oops"]}, 'sensitive_paths_add[0]: "(oops" is not a valid extended regular'),
            ([], "must hold a JSON object"),
            ('{"autonomy": "suggest",}', "is not valid JSON"),
        ]
        for config, message in cases:
            with self.subTest(config):
                self.assert_error(self.load({"": {CONFIG: config}}), "::error::", CONFIG, message)

    def test_every_problem_is_reported(self):
        r = self.load({"": {CONFIG: {"autonomy": "yolo", "max_rounds": -1}}})
        self.assert_error(r, "autonomy: ", "max_rounds: ")

    def test_invalid_variable_names_the_variable(self):
        self.assert_error(self.load({"": {}}, {"FACTORY_MAX_ROUNDS": "many"}), "repo variable FACTORY_MAX_ROUNDS: ")
        self.assert_error(self.load({"": {}}, {"FACTORY_PROJECT_OWNER": "me"}), "FACTORY_PROJECT_NUMBER", "missing")

    def test_invalid_variable_is_ignored_when_the_file_has_the_key(self):
        r = self.load({"": {CONFIG: {"max_rounds": 2}}}, {"FACTORY_MAX_ROUNDS": "many"})
        self.assertEqual(r.out["max_rounds"], "2")

    # ---- routing

    def test_routing_is_merged_key_by_key(self):
        r = self.load({"": {CONFIG: {"routing": {
            "high": {"reviewers": {"code": "opus"}},
            "low": {"reviewers": {"tests": "haiku"}, "approver": "claude-opus-5-6[1m]"},
            "surfaces": {"ui": {"tests": "sonnet"}},
            "sensitive_paths_add": {"security": None}}}}})
        self.assertEqual(r.code, 0, r.log)
        expected = json.loads(json.dumps(ROUTING))
        expected["high"]["reviewers"]["code"] = "opus"
        expected["low"]["reviewers"]["tests"] = "haiku"
        expected["low"]["approver"] = "claude-opus-5-6[1m]"
        expected["surfaces"]["ui"] = {"tests": "sonnet"}
        expected["sensitive_paths_add"]["security"] = None
        self.assertEqual(r.routing(), expected)

    # ---- sensitive paths

    def test_sensitive_paths_add_extends_the_defaults(self):
        r = self.load({"": {CONFIG: {"sensitive_paths_add": ["^db/", "Dockerfile"]}}})
        self.assertEqual(r.paths(), DEFAULTS["sensitive_paths"] + ["^db/"])

    def test_sensitive_paths_add_extends_the_projects_own_lists(self):
        always = [r"^\.github/", r"^factory\.config\.json$", r"^\.factory/"]
        r = self.load({"": {CONFIG: {"sensitive_paths": ["^a/"], "sensitive_paths_add": ["^b/"]}}})
        self.assertEqual(r.paths(), ["^a/", "^b/", *always])
        r = self.load({"": {CONFIG: {"sensitive_paths_add": ["^b/"]}, LEGACY: "^old/\n"}})
        self.assertEqual(r.paths(), ["^old/", "^b/", *always])

    def test_default_paths_match_the_files_of_every_stack(self):
        r = self.load({"": {}})
        sensitive = """package.json web/package-lock.json pnpm-lock.yaml yarn.lock bun.lock bun.lockb npm-shrinkwrap.json
            requirements.txt pyproject.toml poetry.lock uv.lock Pipfile Pipfile.lock go.mod tools/go.sum
            Cargo.toml crates/a/Cargo.lock pom.xml build.gradle app/build.gradle.kts settings.gradle gradle.lockfile
            gradle/wrapper/gradle-wrapper.jar gradlew mvnw.cmd scripts/checks.sh .github/CODEOWNERS .env""".split()
        normal = "vite.config.ts vitest.config.ts eslint.config.js playwright.config.ts tsconfig.app.json src/a.go".split()
        out = subprocess.run(["grep", "-Ef", r.out["sensitive_paths_file"]], input="\n".join(sensitive + normal),
                             capture_output=True, text=True).stdout.split()
        self.assertEqual(out, sensitive)

    # ---- stack

    def test_toolchain_defaults(self):
        expected = {
            "node": ("22.22.3", "npm ci", "npm test:*"),
            "python": ("3.12", "if [ -f requirements.txt ]; then pip install -r requirements.txt; fi", "pytest:*"),
            "go": ("1.23", "go mod download", "go test:*"),
            "java": ("21", "./gradlew dependencies", "./gradlew test:*"),
            "rust": ("", "cargo fetch", "cargo test:*"),
            "none": ("", "", None),
        }
        self.assertEqual(set(expected), set(TOOLCHAINS))
        for toolchain, (version, install, command) in expected.items():
            with self.subTest(toolchain):
                r = self.load({"": {CONFIG: {"stack": {"toolchain": toolchain}}}})
                self.assertEqual(r.code, 0, r.log)
                self.assertEqual(r.stack(), (toolchain, version, install))
                self.assertEqual(r.commands()[-1], "Bash(bash scripts/checks.sh)")
                if command:
                    self.assertIn(f"Bash({command})", r.commands())
                else:
                    self.assertEqual(len(r.commands()), 1)

    def test_no_stack_means_node(self):
        for files in ({}, {CONFIG: {}}, {CONFIG: {"stack": {}}}):
            self.assertEqual(self.load({"": files}).stack(), ("node", "22.22.3", "npm ci"))

    def test_stack_values_replace_and_commands_add(self):
        r = self.load({"": {CONFIG: {"stack": {"toolchain": "go", "version": "1.25.x", "install": "",
                                              "commands": ["make lint", "go test:*", "golangci-lint run:*"]}}}})
        self.assertEqual(r.stack(), ("go", "1.25.x", ""))
        self.assertEqual(r.commands(), [f"Bash({c})" for c in TOOLCHAINS["go"]["commands"]]
                         + ["Bash(make lint)", "Bash(golangci-lint run:*)", "Bash(bash scripts/checks.sh)"])

    def test_workflows_know_every_toolchain(self):
        for name in ("build", "review"):
            with open(os.path.join(REPO, f".github/workflows/{name}.yml"), encoding="utf-8") as f:
                text = f.read()
            for toolchain in set(TOOLCHAINS) - {"none"}:
                self.assertEqual(text.count(f"stack_toolchain == '{toolchain}'"), 1, f"{toolchain} in {name}.yml")

    # ---- the files that must agree

    def test_schema_defaults_match_the_defaults_file(self):
        for key, value in {**DEFAULTS, "routing": ROUTING}.items():
            self.assertEqual(SCHEMA["properties"][key]["default"], value, key)
        self.assertEqual(set(SCHEMA["properties"]), {"$schema", *DEFAULTS})
        self.assertEqual(SCHEMA["properties"]["stack"]["properties"]["toolchain"]["enum"], list(TOOLCHAINS))
        pattern = SCHEMA["properties"]["stack"]["properties"]["commands"]["items"]["pattern"]
        for toolchain in TOOLCHAINS.values():
            for command in toolchain["commands"]:
                self.assertRegex(command, pattern)

    def test_example_is_valid_and_has_every_key(self):
        example = read_json("templates/factory.config.json")
        self.assertEqual(set(example), set(SCHEMA["properties"]))
        r = self.load({"": {CONFIG: example}})
        self.assertEqual(r.code, 0, r.log)


if __name__ == "__main__":
    unittest.main()
