"""Catalog administrator preferences for updates of approved playable mods."""
import hashlib
import json
import os
from pathlib import Path
import re

if __package__:
    from . import publishers as p
else:
    import publishers as p


FILE = "auto-updates.json"
MODES = ("inherit", "on", "paused")


def load(root):
    data = p._read(root / FILE)
    if (not isinstance(data, dict) or set(data) != {"schema", "authors", "mods"}
            or data["schema"] != "garrison.auto-updates/v1"
            or not isinstance(data["authors"], dict) or not isinstance(data["mods"], dict)
            or any(not re.fullmatch("[1-9][0-9]*", k) or v is not True for k, v in data["authors"].items())):
        raise ValueError("Invalid auto-update policy")
    for key, rule in data["mods"].items():
        p.catalog.validate_key(key)
        if (not isinstance(rule, dict) or set(rule) != {"owner_id", "repository_id", "enabled"}
                or not p._positive(rule["owner_id"]) or not p._positive(rule["repository_id"])
                or type(rule["enabled"]) is not bool):
            raise ValueError(f"{key}: invalid update override")
    return data


def mode(policy, repo, key):
    rule = policy["mods"].get(key)
    if rule is None:
        return "inherit"
    # Never carry a grant across a transfer, even if the new owner has opted in.
    same = all(rule[field] == repo[field] for field in ("owner_id", "repository_id"))
    return "on" if same and rule["enabled"] else "paused"


def playable(repo, key, pin):
    rule = repo["mods"].get(key)
    # Palette mods share the UI category with executable desktop packages.
    return bool(repo["active"] and rule and "replaces" not in rule
                and (rule["category"] != "ui" or (pin and "ui_files" not in pin)))


def enabled(policy, repo, key, pin):
    if not playable(repo, key, pin):
        return False
    choice = mode(policy, repo, key)
    return choice == "on" or (choice == "inherit" and str(repo["owner_id"]) in policy["authors"])


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def overview(root, policy):
    config = p.catalog.read_config(root)
    claims = p.registry(root, config)
    pins = p.approved(root, config)
    authors = {}
    repos = {r["repository_id"]: r for r in claims.values() if r["active"]}
    for repo in repos.values():
        owner = str(repo["owner_id"])
        author = authors.setdefault(owner, dict(login=repo["repository"].split("/")[0],
                                                enabled=owner in policy["authors"], mods={}))
        for key in repo["mods"]:
            author["mods"][key] = dict(repository=repo["repository"], repository_id=repo["repository_id"],
                                       version=pins.get(key, {}).get("version"), editable=playable(repo, key, pins.get(key)),
                                       mode=mode(policy, repo, key))
    return dict(authors=authors, revision=digest([policy, repos, pins]))


def ticket(view, edit):
    if (not isinstance(edit, dict) or set(edit) != {"owner_id", "enabled", "mods"}
            or not p._positive(edit["owner_id"]) or type(edit["enabled"]) is not bool
            or not isinstance(edit["mods"], dict)):
        raise ValueError("Invalid auto-update settings")
    author = view["authors"].get(str(edit["owner_id"]))
    if not author or not any(m["editable"] for m in author["mods"].values()):
        raise ValueError("Select an active playable publisher")
    for key, choice in edit["mods"].items():
        mod = author["mods"].get(key)
        if not mod or not mod["editable"] or choice not in MODES:
            raise ValueError(f"{key}: invalid mod or update mode for this author")
    if author["enabled"] == edit["enabled"] and all(
            author["mods"][k]["mode"] == v for k, v in edit["mods"].items()):
        raise ValueError("No auto-update changes")
    return digest([view["revision"], edit])


def apply(root, policy, raw, approval):
    edit = json.loads(raw, object_pairs_hook=p.publisher._unique)
    view = overview(root, policy)
    if ticket(view, edit) != approval:
        raise ValueError("Settings or registration changed. Refresh and review again.")
    owner = str(edit["owner_id"])
    if edit["enabled"]:
        policy["authors"][owner] = True
    else:
        policy["authors"].pop(owner, None)
    for key, choice in edit["mods"].items():
        if choice == "inherit":
            policy["mods"].pop(key, None)
        else:
            repo = view["authors"][owner]["mods"][key]
            policy["mods"][key] = dict(owner_id=edit["owner_id"], repository_id=repo["repository_id"],
                                       enabled=choice == "on")
    return "owner-" + owner


if __name__ == "__main__":
    root = Path(".")
    policy = load(root)
    selected = apply(root, policy, os.environ["POLICY"], os.environ["GARRISON_APPROVAL"])
    p.write(root / FILE, policy)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        print("action=settings", "selected=" + selected, sep="\n", file=file)
