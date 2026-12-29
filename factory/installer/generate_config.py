#!/usr/bin/env python3
"""Prints a project's first factory.config.json, from what detect.py found.

    detect.py <project> | generate_config.py [--ref v0]

The keys and their order come from templates/factory.config.json, the values from
factory/defaults.json, not from the template: its values are examples. sensitive_paths and routing
are left out, so the project keeps following the factory's defaults for them.
Python standard library only.
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from load_config import check_setting, check_timezone, read_json  # noqa: E402

FOLLOW_DEFAULTS = ("sensitive_paths", "routing")


def machine_timezone():
    """This machine's IANA time zone, or UTC if it can't be found out."""
    names = [os.environ.get("TZ", "").lstrip(":")]
    try:
        with open("/etc/timezone", encoding="utf-8") as f:
            names.append(f.read().strip())
    except OSError:
        pass
    names.append(re.sub(r"^.*/zoneinfo[^/]*/", "", os.path.realpath("/etc/localtime")))
    return next((n for n in names if n and not check_timezone(n)), "UTC")


def stack(found):
    """The detected stack. What is the same as the toolchain's default is left out."""
    toolchain = found["toolchain"]
    default = read_json("factory", "toolchains.json")[toolchain]
    result = {"toolchain": toolchain}
    if toolchain == "none":
        return result
    if found["version"]:
        result["version"] = found["version"]
    if found["install"] != default["install"]:
        result["install"] = found["install"]
    if found["commands"]:
        result["commands"] = found["commands"]
    return result


def config(found, ref):
    template = read_json("templates", "factory.config.json")
    defaults = read_json("factory", "defaults.json")
    values = {**defaults, "timezone": machine_timezone(), "stack": stack(found),
              "$schema": template["$schema"].replace("/v0/", f"/{ref}/")}
    return {key: values[key] for key in template if key not in FOLLOW_DEFAULTS}


def main():
    parser = argparse.ArgumentParser(description="Prints factory.config.json from detect.py's JSON on stdin.")
    parser.add_argument("--ref", default="v0")
    args = parser.parse_args()
    result = config(json.load(sys.stdin), args.ref)

    # The same checks as when the factory loads it.
    schema = read_json("schema", "factory.config.schema.json")
    problems = [p for key, value in result.items() for p in check_setting(key, value, schema)]
    if problems:
        print("generate_config.py: " + "\n".join(problems), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
