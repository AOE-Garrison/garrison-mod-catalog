"""Review exact GitHub releases selected by enrolled authors. Never execute package contents."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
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
DECISIONS = "moderation.json"


def decisions(root):
    path = root / DECISIONS
    if not path.exists():
        return {"schema": "garrison.moderation/v1", "requests": {}, "rejected": {}}
    data = _read(path)
    if (data.get("schema") != "garrison.moderation/v1" or set(data) != {"schema", "requests", "rejected"}
            or any(not isinstance(data[k], dict) for k in ("requests", "rejected"))):
        raise ValueError("Invalid catalog moderation data.")
    return data


def check_replacement(key, rule, repo, claims, current):
    target = rule["replaces"]
    old = target["id"]
    before = current.get(old.lower())
    if (old.lower() == key.lower() or not before or before["details"]["id"] != old
            or before["details"]["version"] != target["version"]
            or before["package"]["sha256"] != target["sha256"]
            or before.get("category") != rule["category"] or "ui_files" in before
            or rule["category"] == "ui" or key.lower() in current):
        raise ValueError("Replacement requires a new ID and an unchanged playable card in the same category.")
    owner = claims.get(old.lower())
    if owner and (not owner["active"] or owner["owner_id"] != repo["owner_id"]
                  or old not in owner["mods"] or "replaces" in owner["mods"][old]):
        raise ValueError("Cannot replace another publisher's card or a reserved ID.")
    for publisher_repo in {r["repository_id"]: r for r in claims.values()}.values():
        for other, item in publisher_repo["mods"].items():
            if other != key and item.get("replaces", {}).get("id") == old:
                raise ValueError("A different replacement is already pending for this card.")


def retire(root, key, claims, accepted, config):
    """Retire the exact predecessor and reserve its key in the same patch as its successor."""
    rule = claims[key.lower()]["mods"][key]
    check_replacement(key, rule, claims[key.lower()], claims, catalog._previous(root / "catalog-v3.json"))
    old = rule["replaces"]["id"]
    sources = _read(root / SOURCES)
    repos = sources["publishers"]
    for repo in repos:
        if key in repo["mods"]:
            del repo["mods"][key]["replaces"]
        repo["mods"].pop(old, None)
    central = next((r for r in repos if r["repository"] == config["repository"]), None)
    if not central or central["active"]:
        raise ValueError("Expected the inactive central ID reservation in publishers.json.")
    central["mods"][old] = {"category": rule["category"]}
    accepted.pop(old, None)
    if old in config["mods"]:
        del config["mods"][old]
        config.get("categories", {}).pop(old, None)
        write(root / catalog.CONFIG_NAME, config)
    write(root / SOURCES, sources)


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
        if (set(repo) - {"verified_by"} != {"repository", "repository_id", "owner_id", "active", "mods"}
                or ((repo.get("active") or "verified_by" in repo) and
                    not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", repo.get("verified_by", "")))
                or not _positive(repo["repository_id"]) or not _positive(repo["owner_id"])
                or not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", repo["repository"])
                or type(repo["active"]) is not bool or not isinstance(repo["mods"], dict)
                or repo["repository"].lower() in names or repo["repository_id"] in ids):
            raise ValueError("Invalid or duplicate publisher")
        names.add(repo["repository"].lower())
        ids.add(repo["repository_id"])
        for key, rule in repo["mods"].items():
            catalog.validate_key(key)
            if (not isinstance(rule, dict) or set(rule) - {"category", "inherit", "replaces"}
                    or rule.get("category") not in (*catalog.CATEGORIES, "ui")
                    or key.lower() in claims):
                raise ValueError(f"{key}: invalid or overlapping publisher approval")
            if "replaces" in rule:
                target = rule["replaces"]
                if (not isinstance(target, dict) or set(target) != {"id", "version", "sha256"}
                        or "inherit" in rule or not repo["active"]
                        or not re.fullmatch("[a-f0-9]{64}", target["sha256"])):
                    raise ValueError("Invalid card replacement")
                catalog.validate_key(target["id"])
                catalog.validate_version(target["version"])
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
        if "ui_files" in pin:
            files = pin["ui_files"]
            if (repo["mods"][key]["category"] != "ui" or not isinstance(files, dict)
                    or set(files) != set(catalog.ui.SIDE)):
                raise ValueError(f"{key}: invalid UI approval")
            for name, item in files.items():
                if (set(item) != {"sha256", "size", "asset_id"} or not _positive(item["asset_id"])
                        or not _positive(item["size"]) or item["size"] > catalog.ui.LIMITS[name]
                        or not re.fullmatch("[a-f0-9]{64}", item["sha256"])):
                    raise ValueError(f"{key}: invalid UI attachment")
        if (set(pin) - {"ui_files"} != {"repository", "repository_id", "owner_id", "selection_commit", "version",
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


def scan(root, *, fetch=api, factory=catalog.GitHub, inspect=None, include=None):
    """Fetch and verify candidates. Never change approved data here."""
    config = catalog.read_config(root)
    claims = registry(root, config)
    accepted = approved(root, config)
    previous = catalog._previous(root / "catalog-v3.json")
    previous.update(catalog._previous(root / catalog.ui.INDEX))
    changes, failures = {}, []
    rejected = decisions(root)["rejected"]
    for repo in {r["repository_id"]: r for r in claims.values() if r["active"]}.values():
        if include is not None and include.isdisjoint(repo["mods"]):
            continue
        try:
            commit, selected = selection(repo, fetch)
        except (ValueError, KeyError, TypeError, OSError, RecursionError, subprocess.SubprocessError) as exc:
            failures.append(f"{repo['repository']}: {exc}")
            continue
        for key, pin in selected.items():
            if include is not None and key not in include:
                continue
            try:
                if key not in repo["mods"]:
                    if key.lower() in claims and not claims[key.lower()]["active"]:
                        continue
                    raise ValueError("ID has no enrollment")
                refusal = rejected.get(key)
                if refusal and refusal["repository_id"] == repo["repository_id"]:
                    if catalog.version_order(pin["version"]) <= catalog.version_order(refusal["version"]):
                        continue
                rule = repo["mods"][key]
                if "replaces" in rule:
                    check_replacement(key, rule, repo, claims, previous)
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
                    row = catalog._download_entry(Path(work), client, "main", key, pin["version"], asset,
                                            asset["browser_download_url"], asset["digest"], {}, author_package=True)
                    if inspect:
                        cover = catalog._cover_file(Path(work), row)
                        inspect(key, row, cover.read_bytes() if cover else None)
                if row["roles"] == ["ui"]:
                    if repo["mods"][key]["category"] != "ui":
                        raise ValueError("UI package requires UI enrollment")
                    candidate["ui_files"] = row["ui_files"]
                if before and ("ui_files" in before) != ("ui_files" in candidate):
                    raise ValueError("Changing an installed package type requires a new ID")
                changes[key] = candidate
            except (ValueError, KeyError, TypeError, OSError, RuntimeError, EOFError, subprocess.SubprocessError, catalog.zipfile.BadZipFile) as exc:
                failures.append(f"{repo['repository']} / {key} {pin['version']}: {exc}")
    return changes, failures


def _stage(root, changes):
    if changes:
        config = catalog.read_config(root)
        accepted = approved(root, config)
        claims = registry(root, config)
        for key in changes:
            rule = claims[key.lower()]["mods"][key]
            if "replaces" in rule:
                if len(changes) != 1 or "ui_files" in changes[key]:
                    raise ValueError("Review each playable replacement separately.")
                retire(root, key, claims, accepted, config)
        accepted.update(changes)
        write(root / LOCK, {"schema": "garrison.approved/v1", "mods": dict(sorted(accepted.items()))})


def propose(root, *, fetch=api, factory=catalog.GitHub):
    """Stage verified changes for offline review in a disposable checkout."""
    changes, failures = scan(root, fetch=fetch, factory=factory)
    _stage(root, changes)
    return list(changes), failures


def ticket(key, pin, repo):
    """Bind one approval to an ID, enrollment, immutable release and selection commit."""
    payload = {"id": key, "pin": pin, "verified_by": repo["verified_by"], "rule": repo["mods"][key]}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def review(root, approval="", *, fetch=api, factory=catalog.GitHub):
    if approval and not re.fullmatch("[a-f0-9]{64}", approval):
        raise ValueError("Paste the full approval code from the read-only review")
    claims = registry(root, catalog.read_config(root))
    changes, errors = scan(root, fetch=fetch, factory=factory)
    lines = ["## Garrison release review", "",
             "Review the package, distribution rights, card and compatibility before approval.",
             "Run this workflow again on main with the code for one release. Leave it empty to check only.", ""]
    chosen = None
    for key, pin in changes.items():
        repo = claims[key.lower()]
        code = ticket(key, pin, repo)
        name, version = pin["repository"], pin["version"]
        url = "https://github.com/" + name
        release_url = url + "/releases/tag/" + catalog.release_tag(key, version)
        selection_url = url + "/blob/" + pin["selection_commit"] + "/" + publisher.NAME
        lines += [f"### {key} {version}", "",
                  f"Verified publisher [{name}]({url}) · enrolled by {repo['verified_by']}",
                  f" · [selection]({selection_url}) · [release]({release_url})", "",
                  f"Category `{repo['mods'][key]['category']}` · {pin['size']} bytes · asset `{pin['asset_id']}`", "",
                  f"ZIP SHA-256 `{pin['sha256']}`", "", f"Approval code `{code}`", ""]
        if "replaces" in repo["mods"][key]:
            old = repo["mods"][key]["replaces"]
            lines += [f"Approval will also retire {old['id']} {old['version']} ({old['sha256']}).", ""]
        if "ui_files" in pin:
            lines += ["Desktop UI release. Verify the separate executable and redistribution rights.",
                      "Code approval is independent of this catalog review.", ""]
            for filename, asset in pin["ui_files"].items():
                lines.append(f"{filename} · {asset['size']} bytes · SHA-256 `{asset['sha256']}`")
            lines.append("")
        if code == approval:
            chosen = key
    if not changes:
        lines.append("No new verified release candidates.")
    if errors:
        lines.append(f"{len(errors)} rejected offers or failed sources. See the verification log.")
    if approval:
        if not chosen:
            raise ValueError("Candidate changed, unavailable or already approved. Run a fresh review.")
        _stage(root, {chosen: changes[chosen]})
        lines += ["", f"Selected only `{chosen}`. Check the publication job for the final result."]
    return chosen, "\n".join(lines) + "\n", errors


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
    chosen, report, errors = review(args.root, os.environ.get("GARRISON_APPROVAL", ""))
    print(report)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report)
    if chosen and os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"selected={chosen}\n")
    for message in errors:
        print("Skipped", message.replace("\n", " ")[:300])
    if errors and not chosen:
        raise SystemExit(1)
