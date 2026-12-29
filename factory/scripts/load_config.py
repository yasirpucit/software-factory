#!/usr/bin/env python3
"""Loads the project's factory settings and gives them to the workflow as step outputs.

Each setting comes from the first of these that has it:
  1. factory.config.json in the project
  2. the older places: the FACTORY_* repo variables and .github/factory-sensitive-paths.txt
  3. factory/defaults.json, with factory/routing.json as the routing
Objects (routing, stack) are merged key by key; lists and single values replace.
sensitive_paths_add is added to the list that sensitive_paths ends up with. What stack leaves out
comes from the toolchain's entry in factory/toolchains.json.

The project's files are read through the GitHub API, from the pull request's BASE branch on
pull request events and from the default branch otherwise. Never from the PR's head, so a PR
can't change the rules it is judged by. The file is checked against
schema/factory.config.schema.json; an invalid setting stops the job with an error.

Outputs: autonomy, max_rounds, timezone, human_reviewers (comma-separated), board_owner and
board_number (empty without a board), stack_toolchain, stack_version and stack_install (both may
be empty), stack_commands (the builder's Bash rules, for --allowedTools), and the files
sensitive_paths_file (one extended regex per line) and routing_file.

Needs GH_TOKEN with read access to the project's contents, and the usual GITHUB_* and RUNNER_*
variables. Python standard library only.
"""
import copy
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo

ENGINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_FILE = "factory.config.json"
LEGACY_PATHS_FILE = ".github/factory-sensitive-paths.txt"
# Always sensitive, also when a project replaces the list: these files set the rules, so a PR
# that changes them must never be merged without a human.
ALWAYS_SENSITIVE = [r"^\.github/", r"^factory\.config\.json$", r"^\.factory/"]

# The builder must run the project's checks, whatever the stack is.
ALWAYS_ALLOWED = "bash scripts/checks.sh"


class ConfigError(Exception):
    """One or more problems the user must fix, one message each."""


def command(kind, message):
    """A workflow command: GitHub shows it on the run's page."""
    text = str(message).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{kind}::{text}")


def read_json(*parts):
    with open(os.path.join(ENGINE, *parts), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- the project's files


class Project:
    """Reads files from the branch whose settings apply."""

    def __init__(self):
        self.repo = os.environ["GITHUB_REPOSITORY"]
        self.api = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
        self.branch = None  # None: the default branch
        if os.environ.get("GITHUB_EVENT_NAME", "").startswith("pull_request"):
            with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
                self.branch = json.load(f)["pull_request"]["base"]["ref"]
        self.label = self.branch or "the default branch"
        self.readable = False

    def _get(self, path):
        url = f"{self.api}/repos/{self.repo}/contents/{urllib.parse.quote(path)}"
        if self.branch:
            url += "?ref=" + urllib.parse.quote(f"refs/heads/{self.branch}", safe="")
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github.raw+json",
            "Authorization": f"Bearer {os.environ.get('GH_TOKEN', '')}",
            "User-Agent": "software-factory",
        })
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    return response.read()
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code < 500 or attempt == 2:
                    raise ConfigError(f"could not read {path or 'the files'} on {self.label}: HTTP {e.code}")
            except OSError as e:
                if attempt == 2:
                    raise ConfigError(f"could not read {path or 'the files'} on {self.label}: {e}")
            time.sleep(attempt + 1)

    def read(self, path):
        """The file's text, or None if the branch doesn't have it."""
        body = self._get(path)
        if body is None:
            # GitHub also answers 404 when the token may not read the repository. That must not
            # look like "no file", or the run would quietly use other settings.
            if not self.readable and self._get("") is None:
                raise ConfigError(f"could not read {self.repo} on {self.label}: the branch does not exist, "
                                  "or the token has no read access to the repository's contents")
            self.readable = True
            return None
        self.readable = True
        try:
            return body.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ConfigError(f"{path} on {self.label} is not UTF-8 text")


# ---------------------------------------------------------------- checking


TYPES = {"object": dict, "array": list, "string": str, "integer": int, "null": type(None)}
TYPE_NAMES = {"object": "an object", "array": "a list", "string": "a string",
              "integer": "a whole number", "null": "null"}


def show(value):
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 80 else text[:77] + "..."


def is_type(value, name):
    return isinstance(value, TYPES[name]) and not (name == "integer" and isinstance(value, bool))


def check(value, schema, root, path=""):
    """The problems of a value, checked with the JSON Schema keywords our schema uses."""
    if "$ref" in schema:
        target = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            target = target[part]
        schema = {**target, **{k: v for k, v in schema.items() if k != "$ref"}}
    at = f"{path}: " if path else ""

    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    if types and not any(is_type(value, t) for t in types):
        return [f"{at}must be {' or '.join(TYPE_NAMES[t] for t in types)}, got {show(value)}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{at}must be one of {', '.join(show(v) for v in schema['enum'])}, got {show(value)}"]

    problems = []
    if isinstance(value, dict):
        known = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                problems.append(f"{at}\"{key}\" is missing")
        for key, item in value.items():
            if key in known:
                problems += check(item, known[key], root, f"{path}.{key}" if path else key)
            elif schema.get("additionalProperties") is False:
                problems.append(f"{at}unknown key {show(key)}, expected one of: {', '.join(known)}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            problems += check(item, schema.get("items", {}), root, f"{path}[{i}]")
    elif isinstance(value, str):
        # fullmatch: "$" alone would accept a newline at the end.
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            problems.append(f"{at}{show(value)} is not valid ({schema['description']})")
    elif is_type(value, "integer") and value < schema.get("minimum", value):
        problems.append(f"{at}must be {schema['minimum']} or more, got {value}")
    return problems


def check_timezone(name):
    if name == "UTC" or not zoneinfo.available_timezones():
        return []
    try:
        zoneinfo.ZoneInfo(name)
        return []
    except Exception:  # unknown names raise several different errors
        return [f"{show(name)} is not a known time zone, use a name like \"Europe/Berlin\""]


def check_regex(pattern):
    """Asks grep, which later uses the pattern: a bad one would make it match nothing."""
    r = subprocess.run(["grep", "-E", "-e", pattern], input="", capture_output=True, text=True)
    return [] if r.returncode in (0, 1) else [f"{show(pattern)} is not a valid extended regular expression"]


def check_setting(key, value, schema):
    """All problems of one top-level setting."""
    problems = check(value, schema["properties"][key], schema, key)
    if not problems and key == "timezone":
        problems = [f"{key}: {p}" for p in check_timezone(value)]
    if not problems and key == "stack" and value.get("toolchain") == "none" and "version" in value:
        problems = [f"{key}.version: the toolchain \"none\" has no version, remove this key"]
    if not problems and key in ("sensitive_paths", "sensitive_paths_add"):
        problems = [f"{key}[{i}]: {p}" for i, v in enumerate(value) for p in check_regex(v)]
    return problems


# ---------------------------------------------------------------- the three layers


def load_defaults():
    defaults = read_json("factory", "defaults.json")
    # "routing" names the file that holds the default routing.
    defaults["routing"] = read_json(*defaults["routing"].split("/"))
    return defaults


def load_file(project, schema):
    """The settings in factory.config.json, or None if the project has no such file."""
    text = project.read(CONFIG_FILE)
    if text is None:
        return None
    where = f"{CONFIG_FILE} on {project.label}"
    try:
        config = json.loads(text)
    except ValueError as e:
        raise ConfigError(f"{where} is not valid JSON: {e}")
    if not isinstance(config, dict):
        raise ConfigError(f"{where} must hold a JSON object, got {show(config)}")
    problems = []
    for key, value in config.items():
        if key in schema["properties"]:
            problems += check_setting(key, value, schema)
        else:
            problems.append(f"unknown key {show(key)}, expected one of: {', '.join(schema['properties'])}")
    if problems:
        raise ConfigError(*[f"{where}: {p}" for p in problems])
    config.pop("$schema", None)
    return config


def load_legacy(project, schema, skip):
    """The settings in the repo variables and the old paths file, as {key: (value, source)}."""
    def var(name):
        return os.environ.get(name, "").strip()

    def number(text):
        return int(text) if re.fullmatch(r"[0-9]+", text) else text

    found = {}
    if var("FACTORY_AUTONOMY"):
        found["autonomy"] = (var("FACTORY_AUTONOMY"), "repo variable FACTORY_AUTONOMY")
    if var("FACTORY_MAX_ROUNDS"):
        found["max_rounds"] = (number(var("FACTORY_MAX_ROUNDS")), "repo variable FACTORY_MAX_ROUNDS")
    if var("FACTORY_TIMEZONE"):
        found["timezone"] = (var("FACTORY_TIMEZONE"), "repo variable FACTORY_TIMEZONE")
    if var("FACTORY_HUMAN_REVIEWERS"):
        names = [n.strip() for n in var("FACTORY_HUMAN_REVIEWERS").split(",")]
        found["human_reviewers"] = ([n for n in names if n], "repo variable FACTORY_HUMAN_REVIEWERS")
    board = {}
    if var("FACTORY_PROJECT_OWNER"):
        board["owner"] = var("FACTORY_PROJECT_OWNER")
    if var("FACTORY_PROJECT_NUMBER"):
        board["number"] = number(var("FACTORY_PROJECT_NUMBER"))
    if board:
        found["board"] = (board, "repo variables FACTORY_PROJECT_OWNER and FACTORY_PROJECT_NUMBER")
    if "sensitive_paths" not in skip:
        text = project.read(LEGACY_PATHS_FILE)
        if text is not None:
            lines = [l for l in text.splitlines() if not re.match(r"\s*(#|$)", l)]
            found["sensitive_paths"] = (lines, LEGACY_PATHS_FILE)

    # A setting the config file has is not used from here, so its value doesn't matter.
    found = {k: v for k, v in found.items() if k not in skip}
    problems = [f"{source}: {p}" for key, (value, source) in found.items()
                for p in check_setting(key, value, schema)]
    if problems:
        raise ConfigError(*problems)
    return found


def merge(base, over):
    """Objects are merged key by key; anything else replaces."""
    if not (isinstance(base, dict) and isinstance(over, dict)):
        return copy.deepcopy(over)
    return {**base, **{k: merge(base.get(k), v) for k, v in over.items()}}


def complete_stack(stack):
    """Fills in what the project left out, from the toolchain's own defaults."""
    own = read_json("factory", "toolchains.json")[stack["toolchain"]]
    commands = own["commands"] + stack.get("commands", []) + [ALWAYS_ALLOWED]
    return {**own, **stack, "commands": list(dict.fromkeys(commands))}


def load():
    """The settings, and where each one came from."""
    schema = read_json("schema", "factory.config.schema.json")
    project = Project()
    settings = load_defaults()
    sources = dict.fromkeys(settings, "default")

    config = load_file(project, schema)
    if config is None:
        command("notice", f"No {CONFIG_FILE}; using repo variables (deprecated)")
    for key, (value, source) in load_legacy(project, schema, config or {}).items():
        settings[key] = merge(settings[key], value)
        sources[key] = f"{source} (deprecated)"
    for key, value in (config or {}).items():
        settings[key] = merge(settings[key], value)
        sources[key] = f"{CONFIG_FILE} on {project.label}"

    paths = settings["sensitive_paths"] + settings.pop("sensitive_paths_add") + ALWAYS_SENSITIVE
    settings["sensitive_paths"] = list(dict.fromkeys(paths))
    settings["stack"] = complete_stack(settings["stack"])
    return settings, sources


def write_outputs(settings):
    folder = os.path.join(os.environ["RUNNER_TEMP"], "factory-config")
    os.makedirs(folder, exist_ok=True)
    paths_file = os.path.join(folder, "sensitive-paths.txt")
    routing_file = os.path.join(folder, "routing.json")
    with open(paths_file, "w", encoding="utf-8") as f:
        f.writelines(p + "\n" for p in settings["sensitive_paths"])
    with open(routing_file, "w", encoding="utf-8") as f:
        json.dump(settings["routing"], f, indent=2)

    board = settings["board"] or {"owner": "", "number": ""}
    outputs = {
        "autonomy": settings["autonomy"],
        "max_rounds": settings["max_rounds"],
        "timezone": settings["timezone"],
        "human_reviewers": ",".join(settings["human_reviewers"]),
        "board_owner": board["owner"],
        "board_number": board["number"],
        "stack_toolchain": settings["stack"]["toolchain"],
        "stack_version": settings["stack"]["version"],
        "stack_install": settings["stack"]["install"],
        "stack_commands": ",".join(f"Bash({c})" for c in settings["stack"]["commands"]),
        "sensitive_paths_file": paths_file,
        "routing_file": routing_file,
    }
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.writelines(f"{k}={v}\n" for k, v in outputs.items())


def main():
    try:
        settings, sources = load()
    except ConfigError as e:
        for problem in e.args:
            command("error", problem)
        return 1
    write_outputs(settings)
    for key, value in settings.items():
        source = sources[key]
        if key == "sensitive_paths" and sources["sensitive_paths_add"] != "default":
            source += f", with sensitive_paths_add from {sources['sensitive_paths_add']}"
        print(f"{key}: {json.dumps(value, ensure_ascii=False)}  [{source}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
