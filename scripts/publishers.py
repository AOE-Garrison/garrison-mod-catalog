"""Review exact GitHub releases selected by enrolled authors. Never execute package contents."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.parse
import urllib.request

if __package__:
    from . import build_catalog as catalog
else:
    import build_catalog as catalog
try:
    import publisher
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from src.core import publisher

SOURCES = "publishers.json"
LOCK = "approved-releases.json"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=publisher._unique)


def _positive(value):
    return type(value) is int and value > 0


def registry(root, config):
    if not (root / SOURCES).exists():
        return {}
    data = _read(root / SOURCES)
    if set(data) != {"schema", "publishers"} or data["schema"] != "garrison.sources/v1":
        raise ValueError("Invalid publisher registry")
    claims, names, ids = {}, set(), set()
    central = {key.lower(): key for key in config["mods"]}
    for repo in data["publishers"]:
        if (set(repo) != {"repository", "repository_id", "owner_id", "active", "mods"}
                or not _positive(repo["repository_id"]) or not _positive(repo["owner_id"])
                or not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", repo["repository"])
                or type(repo["active"]) is not bool or not isinstance(repo["mods"], dict)
                or repo["repository"].lower() in names or repo["repository_id"] in ids):
            raise ValueError("Invalid or duplicate publisher")
        names.add(repo["repository"].lower())
        ids.add(repo["repository_id"])
        for key, rule in repo["mods"].items():
            catalog.validate_key(key)
            if (not isinstance(rule, dict) or set(rule) - {"category", "inherit"}
                    or rule.get("category") not in (*catalog.CATEGORIES, "ui")
                    or key.lower() in claims):
                raise ValueError(f"{key}: invalid or overlapping publisher approval")
            if key.lower() in central:
                old = rule.get("inherit", {})
                if (central[key.lower()] != key or old.get("version") != config["mods"][key]
                        or not re.fullmatch("[a-f0-9]{64}", old.get("sha256", ""))):
                    raise ValueError(f"{key}: explicit migration of the existing release is required")
            elif "inherit" in rule:
                raise ValueError(f"{key}: no central release to inherit")
            claims[key.lower()] = repo
    return claims


def approved(root, config):
    claims = registry(root, config)
    if not (root / LOCK).exists():
        return {}
    data = _read(root / LOCK)
    if set(data) != {"schema", "mods"} or data["schema"] != "garrison.approved/v1":
        raise ValueError("Invalid approval file")
    for key, pin in data["mods"].items():
        repo = claims.get(key.lower())
        if not repo or key not in repo["mods"] or not repo["active"]:
            raise ValueError(f"{key}: publisher not active or not approved")
        if (set(pin) != {"repository", "repository_id", "owner_id", "selection_commit", "version",
                         "sha256", "size", "asset_id", "tags"}
                or any(pin[k] != repo[k] for k in ("repository", "repository_id", "owner_id"))
                or not re.fullmatch(r"[a-f0-9]{40}", pin["selection_commit"])
                or not _positive(pin["asset_id"]) or not _positive(pin["size"])
                or pin["size"] > catalog.MAX_ZIP):
            raise ValueError(f"{key}: invalid release approval or publisher identity")
        publisher.parse(json.dumps({"schema": publisher.SCHEMA, "mods": {
            key: {k: pin[k] for k in ("version", "sha256", "tags")}}}).encode())
        if key in config["mods"] and catalog.version_order(pin["version"]) <= catalog.version_order(config["mods"][key]):
            raise ValueError(f"{key}: handover needs a newer release")
    return data["mods"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Repository moved. Review ownership before continuing.")


def api(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Garrison-selection"}
    if os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    request = urllib.request.Request("https://api.github.com/repos/" + path, headers=headers)
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
        raw = response.read(2 * 1024**2 + 1)
    if len(raw) > 2 * 1024**2:
        raise ValueError("Repository response too large")
    return json.loads(raw)


def identify(repo, fetch=api):
    meta = fetch(repo["repository"])
    if (meta.get("private") is not False or meta.get("archived") or meta.get("disabled")
            or meta["id"] != repo["repository_id"] or meta["owner"]["id"] != repo["owner_id"]
            or meta["full_name"] != repo["repository"]):
        raise ValueError("Repository private, moved, archived or ownership changed")
    return meta


def selection(repo, fetch=api):
    meta = identify(repo, fetch)
    path = repo["repository"]
    commit = fetch(path + "/commits/" + urllib.parse.quote(meta["default_branch"], safe=""))["sha"]
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Invalid selection revision")
    item = fetch(f"{path}/contents/{publisher.NAME}?ref={commit}")
    if item["type"] != "file" or item["encoding"] != "base64" or item["size"] > publisher.LIMIT:
        raise ValueError("Expected an ordinary selection file")
    return commit, publisher.parse(base64.b64decode(item["content"]))["mods"]


def release(client, key, version):
    tag = catalog.release_tag(key, version)
    name = catalog.package_name(key, version)
    info = client.release(tag)
    matches = [asset for asset in info["assets"] if asset["name"] == name]
    if (info.get("draft") is not False or info.get("prerelease") is not False or info.get("tag_name") != tag
            or len(matches) != 1):
        raise ValueError(f"{tag}: expected one published stable ZIP")
    asset = matches[0]
    expected = f"https://github.com/{client.repository}/releases/download/{tag}/{name}"
    if (not _positive(asset["id"]) or not _positive(asset["size"]) or asset["size"] > catalog.MAX_ZIP
            or asset["browser_download_url"] != expected or asset.get("state") != "uploaded"):
        raise ValueError(f"{tag}: release asset identity mismatch")
    return asset


def check_pin(key, asset, pin):
    if (asset["id"] != pin["asset_id"] or asset["size"] != pin["size"]
            or asset.get("digest") != "sha256:" + pin["sha256"]):
        raise ValueError(f"{key}: asset replaced or digest unavailable")


def propose(root, *, fetch=api, factory=catalog.GitHub):
    config = catalog.read_config(root)
    claims = registry(root, config)
    accepted = approved(root, config)
    previous = catalog._previous(root / "catalog-v3.json")
    changes, failures = [], []
    for repo in {r["repository_id"]: r for r in claims.values() if r["active"]}.values():
        try:
            commit, selected = selection(repo, fetch)
        except (ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
            failures.append(f"{repo['repository']}: {exc}")
            continue
        for key, pin in selected.items():
            try:
                if key not in repo["mods"]:
                    raise ValueError("ID has no enrollment")
                old = accepted.get(key) or repo["mods"][key].get("inherit")
                if old:
                    if pin["version"] == old["version"]:
                        if pin["sha256"] != old["sha256"]:
                            raise ValueError("same version has different bytes")
                        continue
                    if catalog.version_order(pin["version"]) < catalog.version_order(old["version"]):
                        raise ValueError("version rollback")
                before = previous.get(key.lower())
                if before and (before["details"]["id"] != key or
                        catalog.version_order(pin["version"]) <= catalog.version_order(before["details"]["version"])):
                    raise ValueError("must advance the published version with the same ID")
                client = factory(repo["repository"], False)
                asset = release(client, key, pin["version"])
                candidate = {k: repo[k] for k in ("repository", "repository_id", "owner_id")}
                candidate.update(version=pin["version"], selection_commit=commit, tags=pin.get("tags", []),
                                 sha256=pin["sha256"], size=asset["size"], asset_id=asset["id"])
                check_pin(key, asset, candidate)
                with tempfile.TemporaryDirectory() as work:
                    catalog._download_entry(Path(work), client, "main", key, pin["version"], asset,
                                            asset["browser_download_url"], asset["digest"], {}, author_package=True)
                accepted[key] = candidate
                changes.append(key)
            except (ValueError, KeyError, TypeError, OSError, RuntimeError, EOFError, catalog.zipfile.BadZipFile) as exc:
                failures.append(f"{key}: {exc}")
    if changes:
        write(root / LOCK, {"schema": "garrison.approved/v1", "mods": dict(sorted(accepted.items()))})
    return changes, failures


def write(path, data):
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > 2 * 1024**2:
        raise ValueError("Output exceeds 2 MiB")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(raw)
    os.replace(out.name, path)


def discovery(result):
    rows = []
    for entry in result["mods"]:
        d = entry["details"]
        rows.append({**{k: d[k] for k in ("id", "version", "name", "summary", "min_garrison")},
                     "roles": entry["roles"], "package_size": entry["package"]["size"],
                     "package_sha256": entry["package"]["sha256"], "card_url": "garrison://install/" + d["id"]})
    return {"schema": "garrison.discovery/v1", "mods": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    updated, errors = propose(args.root)
    print("Validated proposals:", ", ".join(updated) or "none")
    for message in errors:
        print("Skipped", message.replace("\n", " ")[:300])
    if errors and not updated:
        raise SystemExit(1)
