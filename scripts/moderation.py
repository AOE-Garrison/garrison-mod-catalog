"""Catalog decisions shared by the standalone Publisher and the read-only Actions job."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

if __package__:
    from . import publishers as p
else:
    import publishers as p

CATALOG = "AOE-Garrison/garrison-mod-catalog"
TITLE = "Publisher request"
SCHEMA = "garrison.verification/v1"
CATEGORIES = (*p.catalog.CATEGORIES, "ui")
REPO = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*")
IDENTITY = ("repository", "owner_id", "repository_id")


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate(data):
    fields = {*IDENTITY, "schema", "id", "category", "rights", "replaces"}
    if (not isinstance(data, dict) or set(data) != fields or data["schema"] != SCHEMA
            or not isinstance(data["repository"], str) or not REPO.fullmatch(data["repository"])
            or data["repository"].lower() == CATALOG.lower()
            or not p._positive(data["owner_id"]) or not p._positive(data["repository_id"])
            or data["category"] not in CATEGORIES or not isinstance(data["rights"], str)
            or not 1 <= len(data["rights"].strip()) <= 2000 or "\x00" in data["rights"]):
        raise ValueError("Check the public repository, mod ID, category and distribution rights.")
    p.catalog.validate_key(data["id"])
    if data["replaces"] != "":
        p.catalog.validate_key(data["replaces"])
        if data["replaces"].lower() == data["id"].lower():
            raise ValueError("For an update with the same ID, leave the replacement field blank.")
    return data


def format_request(data):
    validate(data)
    title = f"{TITLE} - {data['repository']} / {data['id']}"
    return {"title": title, "body": "I control this public repository, have permission to distribute "
            "this mod and will keep released versions immutable.\n\n```json\n"
            + json.dumps(data, indent=2, ensure_ascii=False) + "\n```"}


def parse_request(issue):
    if (not isinstance(issue, dict) or "pull_request" in issue or issue.get("state") != "open"
            or not p._positive(issue.get("number")) or not p._positive(issue.get("user", {}).get("id"))):
        raise ValueError("Expected an open verification issue.")
    body = (issue.get("body") or "").replace("\r\n", "\n")
    if len(body) > 16000 or "\n```json\n" not in body:
        raise ValueError("Open the original request on GitHub for manual review.")
    data = validate(json.loads(body.split("\n```json\n", 1)[1].removesuffix("\n```"),
                               object_pairs_hook=p.publisher._unique))
    expected = format_request(data)
    if body != expected["body"] or issue.get("title") != expected["title"]:
        raise ValueError("Request text changed. Review it on GitHub.")
    return data


def reviewed_request(root, issue, fetch=p.api):
    """Bind the owner, public selection, rights text and any existing catalog card."""
    data = parse_request(issue)
    key, old = data["id"], data["replaces"]
    if str(issue["number"]) in p.decisions(root)["requests"]:
        raise ValueError("Request already decided.")
    if issue["user"]["id"] != data["owner_id"]:
        raise ValueError("Owner confirmation required. Review delegated or organization requests manually.")
    commit, mods = p.selection(data, fetch)
    config = p.catalog.read_config(root)
    claims = p.registry(root, config)
    for repo in claims.values():
        if (repo["repository"].lower() == data["repository"].lower()
                or repo["repository_id"] == data["repository_id"]):
            if not repo["active"] or any(repo[k] != data[k] for k in IDENTITY):
                raise ValueError("Publisher disabled or identity changed.")
    if key.lower() in claims:
        raise ValueError("The ID is enrolled or reserved. Review the existing assignment.")
    current = p.catalog._previous(root / "catalog-v3.json")
    current.update(p.catalog._previous(root / p.catalog.ui.INDEX))
    rule = {"category": data["category"]}
    if old:
        if key.lower() in current or key in config["mods"]:
            raise ValueError("Only a new ID can replace an old card.")
        previous = current.get(old.lower())
        if not previous or previous["details"]["id"] != old or "ui_files" in previous:
            raise ValueError("Choose an existing playable card to replace.")
        rule["replaces"] = {"id": old, "version": previous["details"]["version"],
                            "sha256": previous["package"]["sha256"]}
        p.check_replacement(key, rule, data, claims, current)
    elif key.lower() in current:
        entry = current[key.lower()]
        if (key not in config["mods"] or entry["details"]["id"] != key
                or config["mods"][key] != entry["details"]["version"]):
            raise ValueError("Existing card cannot be inherited under this ID.")
        rule["inherit"] = {"version": config["mods"][key], "sha256": entry["package"]["sha256"]}
    elif key.lower() in {k.lower() for k in config["mods"]}:
        raise ValueError("Review the current central card before enrollment.")
    result = dict(data=data, number=issue["number"], requester=issue["user"]["login"],
                  commit=commit, offer=mods.get(key), rule=rule)
    return dict(result, ticket=fingerprint(result))


def enroll(root, request, actor):
    data = request["data"]
    registry = p._read(root / p.SOURCES)
    repo = next((r for r in registry["publishers"] if r["repository"] == data["repository"]), None)
    if not repo:
        repo = {k: data[k] for k in IDENTITY}
        repo.update(active=True, verified_by=actor, mods={})
        registry["publishers"].append(repo)
    repo["mods"][data["id"]] = request["rule"]
    p.write(root / p.SOURCES, registry)
    p.approved(root, p.catalog.read_config(root))


def decide(root, action, code, actor, *, number="", reason="", fetch=p.api, factory=p.catalog.GitHub):
    """Run only in a disposable checkout. A separate restricted job publishes the validated diff."""
    if not re.fullmatch(r"[a-f0-9]{64}", code) or not re.fullmatch(r"[a-zA-Z0-9-]{1,39}", actor):
        raise ValueError("Invalid decision token or administrator.")
    if action not in ("verify", "decline", "approve", "reject"):
        raise ValueError("Unknown moderation decision.")
    if len(reason) > 350 or any(ord(c) < 32 for c in reason):
        raise ValueError("Use one public line of at most 350 characters.")
    log = p.decisions(root)
    record = dict(action=action, by=actor, reason=reason, ticket=code)
    if action in ("verify", "decline"):
        if not re.fullmatch("[1-9][0-9]{0,12}", number):
            raise ValueError("Missing request number.")
        issue = fetch(f"{CATALOG}/issues/{number}")
        request = reviewed_request(root, issue, fetch)
        if str(request["number"]) != number or request["ticket"] != code:
            raise ValueError("The request or selection changed. Refresh the queue.")
        data = request["data"]
        key = data["id"]
        record.update(id=key, **{k: data[k] for k in IDENTITY})
        if action == "verify":
            enroll(root, request, actor)
        log["requests"][number] = record
    elif number:
        raise ValueError("A release decision must not reference an issue.")
    elif action == "approve":
        key, _, _ = p.review(root, code, fetch=fetch, factory=factory)
        return key
    else:
        changes, _ = p.scan(root, fetch=fetch, factory=factory)
        claims = p.registry(root, p.catalog.read_config(root))
        key = next((k for k, pin in changes.items() if p.ticket(k, pin, claims[k.lower()]) == code), None)
        if not key:
            raise ValueError("The candidate changed or was already decided. Refresh the queue.")
        pin = changes[key]
        record.update({k: pin[k] for k in (*IDENTITY, "version", "sha256")})
        log["rejected"][key] = record
    p.write(root / p.DECISIONS, log)
    return key


if __name__ == "__main__":
    env = os.environ
    if (env["GITHUB_EVENT_NAME"] != "workflow_dispatch" or env["GITHUB_REF"] != "refs/heads/main"
            or env["GITHUB_ACTOR"] != env["GITHUB_TRIGGERING_ACTOR"] or env["GITHUB_REPOSITORY"] != CATALOG):
        raise SystemExit("Expected an administrator dispatch on the catalog main branch.")
    action = env.get("DECISION") or "approve"
    selected = decide(Path("."), action, env["GARRISON_APPROVAL"], env["GITHUB_ACTOR"],
                      number=env.get("REQUEST_NUMBER", ""), reason=env.get("REASON", ""))
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"selected={selected}", file=output)
        print(f"action={action}", file=output)
