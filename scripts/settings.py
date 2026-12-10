"""Defaults for the launcher and the simctl stand-in.

settings.json is tracked and names every setting with the lab's default. settings.local.json, which
git ignores, holds this Mac's choices on top of it: signing credentials, or simctl.override.
"""
import fcntl
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHARED, LOCAL = ROOT / "settings.json", ROOT / "settings.local.json"
KINDS = {bool: "true or false", int: "a whole number", str: "text"}
# Settings that take one of a few words. simctl reads them on every call and refuses another word there, so that a
# Mac's every create went whole after one mistyped `attrapp settings`: it is refused here, when it is written.
WORDS = {"simctl.route": ("preview", "shared"), "simctl.light": ("off", "slim", "empty"),
         "simctl.lightNotificationAnswer": ("ask", "allow", "deny"), "simctl.lightPermissionAnswer": ("ask", "allow", "deny")}


def read(path):
    try:
        values = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ValueError(f"{path.name} is not valid JSON: {error}") from error
    if not isinstance(values, dict):
        raise ValueError(f"{path.name} must hold a JSON object")
    return values


def merged(base, extra, path=""):
    result = dict(base)
    for key, value in extra.items():
        name = path + key
        if key not in base:
            raise ValueError(f"settings.local.json sets {name}, which settings.json does not define")
        if isinstance(base[key], dict):
            if not isinstance(value, dict):
                raise ValueError(f"{name} is a group of settings")
            result[key] = merged(base[key], value, name + ".")
        else:
            # A setting whose default is null takes text.
            kind = str if base[key] is None else type(base[key])
            if type(value) is not kind and not (value is None and base[key] is None):
                raise ValueError(f"{name} must be {KINDS[kind]}")
            result[key] = value
    return result


def load():
    shared = read(SHARED)
    if not shared:
        raise ValueError("settings.json is missing; restore it from git")
    return merged(shared, read(LOCAL))


def value(name):
    current = load()
    for part in name.split("."):
        if not isinstance(current, dict) or part not in current:
            raise ValueError("No such setting: " + name)
        current = current[part]
    return current


def store(name, text):
    """Record one choice for this Mac; "null" goes back to a text setting's empty default."""
    default = read(SHARED)
    for part in name.split("."):
        if not isinstance(default, dict) or part not in default:
            raise ValueError("No such setting: " + name)
        default = default[part]
    if isinstance(default, dict):
        raise ValueError(f"{name} is a group; set one of its settings")
    if isinstance(default, (bool, int)):
        try:
            new = json.loads(text)
        except ValueError as error:
            raise ValueError(f"{name} must be {KINDS[type(default)]}") from error
    else:
        new = None if text == "null" and default is None else text
    if name in WORDS and new not in WORDS[name]:
        raise ValueError(f"{name} must be one of {', '.join(WORDS[name])}, not {new}")
    # Lock a stable sibling, not the file replaced below: every writer must read the preceding writer's choice.
    with LOCAL.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        local = read(LOCAL)
        target = local
        *groups, last = name.split(".")
        for part in groups:
            target = target.setdefault(part, {})
        target[last] = new
        merged(read(SHARED), local)
        descriptor, location = tempfile.mkstemp(prefix=LOCAL.name + ".", suffix=".tmp", dir=LOCAL.parent)
        temporary = Path(location)
        try:
            with os.fdopen(descriptor, "w") as file:
                file.write(json.dumps(local, indent=2) + "\n")
            temporary.replace(LOCAL)
        finally:
            temporary.unlink(missing_ok=True)
    return new


def path(name):
    """A setting that names a file: relative to the lab, absolute, or null."""
    location = value(name)
    return (ROOT / Path(location).expanduser()).resolve() if location else None
