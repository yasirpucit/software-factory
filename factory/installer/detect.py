#!/usr/bin/env python3
"""Works out what a project is built with, and which checks it really has.

    detect.py [project-folder]        (default: the current folder)

Prints JSON:
  toolchain        node, python, go, java, rust, or none if it is unknown or mixed
  version          the toolchain's version; "" means the factory's default
  version_source   the file it comes from, or ""
  package_manager  npm, pnpm, yarn, pip, poetry, uv, gradle-wrapper, gradle, maven, go, cargo or ""
  install          one line of Bash that installs the dependencies
  steps            the checks, in order: [{"name": ..., "command": ...}]
  commands         what the builder needs besides the toolchain's defaults (stack.commands)
  reasons          why it is "none", and why a check was left out
  warnings         what the project's owner should look at

It only reads files and runs nothing from the project. Python standard library only; without
tomllib, which needs Python 3.11, so TOML files are searched and not fully parsed.
"""
import json
import os
import re
import sys

ENGINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The files in a folder that show which toolchain it uses.
MARKERS = {
    "node": ["package.json"],
    "python": ["pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile"],
    "go": ["go.mod"],
    "java": ["pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"],
    "rust": ["Cargo.toml"],
}
BIG = 999  # stands for "the newest" in a version


def read_json(*parts):
    with open(os.path.join(ENGINE, *parts), encoding="utf-8") as f:
        return json.load(f)


TOOLCHAINS = read_json("factory", "toolchains.json")
VERSION = re.compile(read_json("schema", "factory.config.schema.json")
                     ["properties"]["stack"]["properties"]["version"]["pattern"])


# ---------------------------------------------------------------- versions


def bump(parts):
    """The first version after all versions that start with these parts: (3, 11) -> (3, 12, 0)."""
    return pad(parts[:-1] + (parts[-1] + 1,))


def pad(parts, fill=0):
    return (parts + (fill,) * 3)[:3]


def limits(clauses):
    """The lowest version a list like ">=3.10,<4" allows, and the first one above it."""
    clauses = re.sub(r"(\S+)\s+-\s+(\S+)", r">=\1 <=\2", clauses)
    clauses = re.sub(r"(\d)-[A-Za-z][\w.]*", r"\1", clauses)  # 20.0.0-rc.1
    low, high = (0, 0, 0), (BIG, 0, 0)
    for op, number in re.findall(r"(>=|<=|===?|~=|!=|>|<|=|\^|~)?\s*v?(\d+(?:\.\d+){0,2})", clauses):
        parts = tuple(int(n) for n in number.split("."))
        lowest, above = pad(parts), (BIG, 0, 0)
        if op == "!=":
            continue
        if op == ">":
            lowest = bump(parts)
        elif op == "<":
            lowest, above = (0, 0, 0), pad(parts)
        elif op == "<=":
            lowest, above = (0, 0, 0), bump(parts)
        elif op == "^":
            above = bump(parts[:1])
        elif op == "~":
            above = bump(parts[:2])
        elif op == "~=":
            above = bump(parts[:-1] or parts)
        elif op != ">=":  # "=", "==" or no operator
            above = bump(parts)
        low, high = max(low, lowest), min(high, above)
    return low, high


def pick_version(allowed, default, digits):
    """One version that a range allows: the factory's default if possible, else the oldest one.

    `digits` is how many numbers name a release line: 1 for Node (22), 2 for Python (3.12).
    None if the range can't be understood.
    """
    ranges = [limits(part) for part in allowed.split("||") if re.search(r"\d|^\s*[*xX]\s*$", part)]
    wanted = pad(tuple(int(n) for n in default.split(".")), BIG)
    if any(low <= wanted < high for low, high in ranges):
        return default
    for low, high in reversed(ranges):
        if low == (0, 0, 0) or low >= high:
            continue
        # As short as possible, so that patch releases are used, but not outside the range.
        for n in range(digits, 4):
            if n == 3 or bump(low[:n]) <= high:
                return ".".join(str(part) for part in low[:n])
    return None


# ---------------------------------------------------------------- the project


class Project:
    def __init__(self, folder):
        self.folder = folder
        self.result = {
            "toolchain": "none", "version": "", "version_source": "", "package_manager": "", "install": "",
            "steps": [], "commands": [], "reasons": [], "warnings": [],
        }

    # ---- files

    def path(self, name):
        return os.path.join(self.folder, name)

    def has(self, *names):
        return any(os.path.isfile(self.path(n)) for n in names)

    def read(self, name):
        """The file's text, or "" if there is no such file."""
        try:
            with open(self.path(name), encoding="utf-8-sig", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def first_line(self, name):
        lines = [l.split("#")[0].strip() for l in self.read(name).splitlines()]
        return next((l for l in lines if l), "")

    # ---- the result

    def reason(self, text):
        self.result["reasons"].append(text)

    def warn(self, text):
        self.result["warnings"].append(text)

    def step(self, name, command, *allow):
        """Adds a check. `allow` are the commands the builder needs to run it on its own."""
        self.result["steps"].append({"name": name, "command": command})
        known = [c[:-2] for c in TOOLCHAINS[self.result["toolchain"]]["commands"] if c.endswith(":*")]
        for prefix in allow:
            covered = any(prefix == k or prefix.startswith(k + " ") for k in known)
            if not covered and prefix + ":*" not in self.result["commands"]:
                self.result["commands"].append(prefix + ":*")

    def version(self, value, source):
        """Uses this version if it looks like one."""
        if self.result["version"] or not value:
            return
        if VERSION.fullmatch(value):
            self.result.update(version=value, version_source=source)
        else:
            self.warn(f"The version in {source} was not understood; set stack.version in factory.config.json")

    def version_range(self, allowed, source, digits):
        if self.result["version"] or not allowed:
            return
        if allowed.strip() in ("*", "x"):
            return
        found = pick_version(allowed, TOOLCHAINS[self.result["toolchain"]]["version"], digits)
        if found:
            self.version(found, source)
        else:
            self.warn(f"The version in {source} was not understood; set stack.version in factory.config.json")


# ---------------------------------------------------------------- Node


def detect_node(p):
    r = p.result
    try:
        package = json.loads(p.read("package.json"))
    except ValueError:
        package = None
    if not isinstance(package, dict):
        r["toolchain"] = "none"
        p.reason("package.json is not valid JSON")
        return

    def section(name):
        value = package.get(name)
        return value if isinstance(value, dict) else {}

    scripts = {k: v for k, v in section("scripts").items() if isinstance(v, str)}
    dependencies = {**section("dependencies"), **section("devDependencies")}

    # Version
    for name in (".nvmrc", ".node-version"):
        p.version(re.sub(r"^v(?=\d)", "", p.first_line(name)), name)
    engine = section("engines").get("node")
    p.version_range(engine if isinstance(engine, str) else "", "package.json (engines.node)", 1)

    # Package manager
    locks = {"npm": ["package-lock.json", "npm-shrinkwrap.json"], "pnpm": ["pnpm-lock.yaml"], "yarn": ["yarn.lock"]}
    found = [name for name, files in locks.items() if p.has(*files)]
    named = str(package.get("packageManager") or "").split("@")[0]
    manager = named if named in found or (named in locks and not found) else (found or ["npm"])[0]
    if len(found) > 1:
        p.warn(f"Lockfiles of {' and '.join(found)} found; using {manager}. Delete the ones you don't use")
    if manager not in found:
        p.warn(f"No {manager} lockfile found, so installs are not repeatable. Commit one")
    r["package_manager"] = manager
    if manager == "npm":
        r["install"] = "npm ci" if "npm" in found else "npm install"
        run, execute, extra = "npm run", "npx", " -- "
    else:
        # Yarn 2 and later have another lockfile format and another option for the same thing.
        berry = manager == "yarn" and "__metadata:" in p.read("yarn.lock")
        frozen = " --immutable" if berry else " --frozen-lockfile"
        r["install"] = f"corepack enable && {manager} install" + (frozen if manager in found else "")
        major = re.match(r"\d+", r["version"])
        if major and int(major.group()) >= 25:  # no longer comes with corepack
            r["install"] = "npm install -g corepack && " + r["install"]
        run, execute, extra = f"{manager} run", f"{manager} exec" if manager == "pnpm" else "yarn run", " "

    # Checks
    def script(step, *names):
        name = next((n for n in names if scripts.get(n, "").strip()), None)
        if not name:
            return False
        text = scripts[name]
        if step == "tests" and "no test specified" in text:
            p.reason('tests: the "test" script in package.json is only npm\'s placeholder')
            return True
        if re.search(r"--watch(All)?(?!\S*=false)(=|\s|$)", text):
            p.reason(f'{step}: the "{name}" script in package.json watches for changes and would never end')
            return True
        command = f"{manager} test" if name == "test" else f"{run} {name}"
        allow = command
        if step == "lint" and re.search(r"\s--fix\b", text):
            # A lint that repairs files hides the problems and changes the project.
            last = re.split(r"&&|\|\||;", text)[-1]
            if "eslint" in last:
                command += f"{extra}--no-fix"
            else:
                p.warn(f'The "{name}" script changes files (--fix); a check should only report')
        p.step(step, command, allow)
        return True

    script("lint", "lint") or p.reason('lint: package.json has no "lint" script')
    if not script("type check", "typecheck", "type-check") and p.has("tsconfig.json"):
        if "typescript" in dependencies:
            # A tsconfig.json that only lists references (Vite's template) checks nothing by itself.
            config = p.read("tsconfig.json")
            only_references = '"references"' in config and re.search(r'"files"\s*:\s*\[\s*\]', config)
            options = ""
            if only_references:
                options = " -p tsconfig.app.json" if p.has("tsconfig.app.json") else " -b"
            p.step("type check", f"{execute} tsc{options} --noEmit", f"{execute} tsc")
        else:
            p.reason("type check: tsconfig.json exists, but typescript is not in package.json")
    script("tests", "test") or p.reason('tests: package.json has no "test" script')
    script("build", "build") or p.reason('build: package.json has no "build" script')


# ---------------------------------------------------------------- Python


def toml_tables(text):
    """{table name: its lines, without comments}. Good enough to find names in pyproject.toml."""
    tables, name = {"": ""}, ""
    for line in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", line)
        header = re.fullmatch(r"\s*\[{1,2}\s*([A-Za-z0-9_.\-\"' ]+?)\s*\]{1,2}\s*", line)
        if header and line.count("[") == line.count("]"):
            name = re.sub(r"[\"' ]", "", header.group(1))
            tables.setdefault(name, "")
        else:
            tables[name] += line + "\n"
    return tables


def toml_string(table, key):
    found = re.search(rf"^\s*{re.escape(key)}\s*=\s*[\"']([^\"']+)[\"']", table, re.M)
    return found.group(1) if found else ""


def names_package(text, name):
    """Is the package in this list of dependencies (requirements.txt or TOML)?"""
    return bool(re.search(rf"(^|[\"'])\s*{name}\s*($|[\[<>=~!;@\"'])", text, re.M | re.I))


def detect_python(p):
    r = p.result
    tables = toml_tables(p.read("pyproject.toml"))
    config = p.read("setup.cfg") + "\n" + p.read("tox.ini")
    has_table = lambda name: any(t == name or t.startswith(name + ".") for t in tables)
    project = tables.get("project", "")
    requirements = sorted((f for f in os.listdir(p.folder)
                           if re.fullmatch(r"requirements([-_.](dev|develop|development|test|tests|testing|lint))?\.txt", f)),
                          key=lambda f: (f != "requirements.txt", f))

    # Version
    pinned = p.first_line(".python-version")
    if re.fullmatch(r"\d+\.\d+(\.\d+)?", pinned):
        p.version(pinned, ".python-version")
    elif pinned:
        p.warn(".python-version does not hold a version number, so it was not used")
    p.version_range(toml_string(project, "requires-python"), "pyproject.toml (requires-python)", 2)
    p.version_range(toml_string(tables.get("tool.poetry.dependencies", ""), "python"),
                    "pyproject.toml (tool.poetry.dependencies)", 2)

    # Which of the tools the project uses, and whether it lists them as a dependency
    everything = "\n".join(tables.values()) + "\n".join(p.read(f) for f in requirements) + p.read("setup.py") + config
    tools = {
        "ruff": has_table("tool.ruff") or p.has("ruff.toml", ".ruff.toml"),
        "flake8": p.has(".flake8") or "[flake8]" in config,
        "mypy": has_table("tool.mypy") or p.has("mypy.ini", ".mypy.ini") or "[mypy]" in config,
        "pytest": has_table("tool.pytest") or p.has("pytest.ini") or "[tool:pytest]" in config or "[pytest]" in config,
    }
    listed = {tool: names_package(everything, tool) for tool in tools}
    used = [tool for tool in tools if tools[tool] or listed[tool]]
    if "ruff" in used and "flake8" in used:
        used.remove("flake8")
        p.reason("flake8: left out, because the project also uses ruff")

    # Package manager
    if p.has("poetry.lock") or has_table("tool.poetry"):
        manager, prefix = "poetry", "poetry run "
        r["install"] = "pip install poetry && poetry install"
    elif p.has("uv.lock") or has_table("tool.uv"):
        manager, prefix = "uv", "uv run "
        r["install"] = "pip install uv && uv sync"
    else:
        manager, prefix = "pip", "python3 -m "
        parts, installed = [], ""
        for name in requirements:
            parts.append(f"-r {name}")
            installed += p.read(name) + "\n"
        if p.has("setup.py") or (project and (has_table("build-system") or not requirements)):
            extras = [e for e in ("dev", "test", "tests", "lint")
                      if re.search(rf"^\s*{e}\s*=", tables.get("project.optional-dependencies", ""), re.M)]
            parts.append(f"-e '.[{','.join(extras)}]'" if extras else "-e .")
            dependencies = re.search(r"^\s*dependencies\s*=\s*\[(.*?)^\s*\]|^\s*dependencies\s*=\s*\[(.*)\]", project,
                                     re.M | re.S)
            installed += "\n".join(g for g in (dependencies.groups() if dependencies else ()) if g) + "\n"
            for extra in extras:
                body = re.search(rf"^\s*{extra}\s*=\s*\[(.*?)\]\s*$", tables["project.optional-dependencies"],
                                 re.M | re.S)
                installed += (body.group(1) if body else "") + "\n"
        # Tools the project uses but doesn't list where pip will find them.
        parts += [tool for tool in used if not names_package(installed, tool)]
        r["install"] = "pip install " + " ".join(parts) if parts else ""
    r["package_manager"] = manager
    if manager != "pip":
        for tool in used:
            if not listed[tool]:
                p.warn(f"{tool} is configured but not in the project's dependencies; add it, or its check fails")

    # Checks
    for tool, step, arguments in (("ruff", "lint", " check ."), ("flake8", "lint", " ."),
                                  ("mypy", "type check", " ."), ("pytest", "tests", "")):
        if tool not in used:
            continue
        if tool == "mypy":
            settings = tables.get("tool.mypy", "") + p.read("mypy.ini") + p.read(".mypy.ini")
            if re.search(r"^\s*(files|packages|modules)\s*=", settings, re.M):
                arguments = ""  # the project says itself what to check
        p.step(step, f"{prefix}{tool}{arguments}", f"{prefix}{tool}")
    if not {"ruff", "flake8"} & set(used):
        p.reason("lint: neither ruff nor flake8 is configured")
    for tool, step in (("mypy", "type check"), ("pytest", "tests")):
        if tool not in used:
            p.reason(f"{step}: {tool} is not configured")


# ---------------------------------------------------------------- Go, Rust, Java


def detect_go(p):
    p.result.update(package_manager="go", install=TOOLCHAINS["go"]["install"])
    found = re.search(r"^go\s+(\d+(?:\.\d+)*)\s*(//.*)?$", p.read("go.mod"), re.M)
    p.version(found.group(1) if found else "", "go.mod")
    p.step("format", "gofmt -l .", "gofmt")
    p.step("lint", "go vet ./...", "go vet")
    p.step("tests", "go test ./...", "go test")
    p.step("build", "go build ./...", "go build")


def detect_rust(p):
    p.result.update(package_manager="cargo", install=TOOLCHAINS["rust"]["install"])
    name = next((n for n in ("rust-toolchain.toml", "rust-toolchain") if p.has(n)), None)
    if name:
        channel = toml_string(p.read(name), "channel")
        if not channel and "[" not in p.read(name):  # the old format: only the version
            channel = p.first_line(name)
        p.version(channel, name)
    p.step("format", "cargo fmt --check", "cargo fmt")
    p.step("lint", "cargo clippy -- -D warnings", "cargo clippy")
    p.step("tests", "cargo test", "cargo test")
    p.step("build", "cargo build", "cargo build")


def java_release(text):
    return re.sub(r"^1[._](?=\d)", "", text)  # 1.8 is Java 8


def detect_java(p):
    r = p.result
    gradle = [f for f in ("build.gradle.kts", "build.gradle", "settings.gradle.kts", "settings.gradle") if p.has(f)]
    if gradle:
        if p.has("pom.xml"):
            p.warn("Both Gradle and Maven files found; using Gradle")
        for name in gradle:
            text = re.sub(r"(^|\s)//.*", "", p.read(name))
            found = (re.search(r"JavaLanguageVersion\.of\(\s*[\"']?(\d+)", text)
                     or re.search(r"jvmToolchain\(\s*(\d+)", text)
                     or re.search(r"(?:source|target)Compatibility\s*=?\s*(?:JavaVersion\.VERSION_|[\"'])?([\d._]+)", text))
            p.version(java_release(found.group(1)) if found else "", name)
        if p.has("gradlew"):
            r["package_manager"] = "gradle-wrapper"
            command = "./gradlew"
            if not os.access(p.path("gradlew"), os.X_OK):
                command = "sh ./gradlew"
                p.warn("gradlew is not executable, so it is started with sh. To fix it: git update-index --chmod=+x gradlew")
        else:
            r["package_manager"] = command = "gradle"
            p.warn("No Gradle wrapper found, so the runner's own Gradle version is used. Commit one: gradle wrapper")
        r["install"] = f"{command} dependencies"
        p.step("check and build", f"{command} check build", f"{command} check", f"{command} build")
        return

    pom = re.sub(r"<!--.*?-->", "", p.read("pom.xml"), flags=re.S)
    for tag in ("maven.compiler.release", "release", "maven.compiler.source", "java.version"):
        found = re.search(rf"<{re.escape(tag)}>\s*([\d.]+)\s*</", pom)
        p.version(java_release(found.group(1)) if found else "", f"pom.xml ({tag})")
    r["package_manager"] = "maven"
    # Modules that need each other can't be resolved before they are built; "verify" downloads
    # what it needs anyway.
    r["install"] = "" if "<modules>" in pom else "mvn -B dependency:go-offline"
    p.step("verify", "mvn -B verify", "mvn -B verify")


# ---------------------------------------------------------------- all of it


DETECTORS = {"node": detect_node, "python": detect_python, "go": detect_go, "java": detect_java, "rust": detect_rust}


def toolchains_in(folder):
    """{toolchain: the file that shows it}."""
    found = {}
    for toolchain, names in MARKERS.items():
        name = next((n for n in names if os.path.isfile(os.path.join(folder, n))), None)
        if name:
            found[toolchain] = name
    return found


def detect(folder):
    p = Project(folder)
    found = toolchains_in(folder)
    if len(found) == 1:
        toolchain = next(iter(found))
        p.result["toolchain"] = toolchain
        DETECTORS[toolchain](p)
    elif found:
        p.reason("More than one toolchain found: " + ", ".join(f"{t} ({f})" for t, f in found.items()))
    else:
        p.reason("No package.json, pyproject.toml, requirements.txt, go.mod, Cargo.toml, pom.xml or build.gradle found")
        for name in sorted(os.listdir(folder)):
            if name.startswith(".") or name in ("node_modules", "vendor") or not os.path.isdir(p.path(name)):
                continue
            for toolchain, file in toolchains_in(p.path(name)).items():
                p.reason(f"There is a {toolchain} project in a subfolder: {name}/{file}")
    if p.result["toolchain"] != "none" and not p.result["steps"]:
        p.warn("No checks found: write them in scripts/checks.sh yourself")
    return p.result


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "."
    if len(sys.argv) > 2 or folder.startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    if not os.path.isdir(folder):
        print(f"detect.py: no such folder: {folder}", file=sys.stderr)
        return 2
    print(json.dumps(detect(folder), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
