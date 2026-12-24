"""Stage upgrades for previously approved playable mods using the normal release scanner."""
import os
from pathlib import Path

if __package__:
    from . import publishers as p, update_policy as policy
else:
    import publishers as p
    import update_policy as policy


def matches(key, row, pin):
    tag = p.catalog.release_tag(key, pin["version"])
    name = p.catalog.package_name(key, pin["version"])
    url = f"https://github.com/{pin['repository']}/releases/download/{tag}/{name}"
    return (row["bundle_key"] == row["details"]["id"] == key
            and row["details"]["version"] == pin["version"]
            and row["package"] == dict(url=url, size=pin["size"], sha256=pin["sha256"]))


def eligible(key, repo, old, pin, before, row, rejected, settings):
    """Apply the same limits to scanned candidates and to the final publication patch."""
    if not old or not before or not row or not repo or repo["active"] is not True:
        return False
    if not policy.enabled(settings, repo, key, old) or "ui_files" in old or "ui_files" in pin:
        return False
    if any(old[f] != repo[f] or pin[f] != repo[f] for f in ("repository", "owner_id", "repository_id")):
        return False
    if not matches(key, before, old) or not matches(key, row, pin):
        return False
    registered = repo["mods"][key]["category"]
    category = "enhancements" if registered == "ui" else registered
    if (before.get("category") != category or row.get("category", category) != category
            or not before["roles"] or "ui" in before["roles"] or before["roles"] != row["roles"]):
        return False
    order = p.catalog.version_order
    if "-" in pin["version"] or order(pin["version"]) <= order(old["version"]):
        return False
    refusal = rejected.get(key)
    return not (refusal and refusal["repository_id"] == repo["repository_id"]
                and order(pin["version"]) <= order(refusal["version"]))


def batch_digest(changes):
    return policy.digest(changes)


def stage(root, *, fetch=p.api, factory=p.catalog.GitHub):
    config = p.catalog.read_config(root)
    claims = p.registry(root, config)
    accepted = p.approved(root, config)
    previous = p.catalog._previous(root / "catalog-v3.json")
    rejected = p.decisions(root)["rejected"]
    settings = policy.load(root)
    include = {key for key in accepted if key.lower() in previous
               and policy.enabled(settings, claims[key.lower()], key, accepted[key])}
    rows = {}

    def inspect(key, row, cover):
        rows[key] = row

    candidates, failures = p.scan(root, fetch=fetch, factory=factory, inspect=inspect, include=include)
    changes = {}
    report = ["## Previously approved mod updates", ""]
    report.append(f"Checking {len(include)} enabled mod(s) with a prior approval and live card.")
    for key, pin in sorted(candidates.items()):
        repo = claims[key.lower()]
        if eligible(key, repo, accepted.get(key), pin, previous.get(key.lower()), rows.get(key), rejected, settings):
            changes[key] = pin
            report.append(f"- Selected `{key}` {accepted[key]['version']} → {pin['version']} "
                          f"from `{pin['repository']}` at `{pin['selection_commit']}`.")
        else:
            report.append(f"- Manual review required for `{key}` {pin['version']}.")
    if failures:
        report.append(f"- Skipped {len(failures)} invalid or unavailable offers. See the run log.")
    if not changes:
        report.append("No eligible updates.")
    p._stage(root, changes)
    return changes, "\n".join(report) + "\n", failures


def recheck(root, changes, *, fetch=p.api, factory=p.catalog.GitHub):
    """Refuse an offer withdrawn or changed while the feeds were being built."""
    claims = p.registry(root, p.catalog.read_config(root))
    selections = {}
    for key, pin in changes.items():
        repo = claims[key.lower()]
        if repo["repository"] not in selections:
            selections[repo["repository"]] = p.selection(repo, fetch)
        commit, offered = selections[repo["repository"]]
        offer = offered.get(key)
        if (commit != pin["selection_commit"] or not offer or offer["version"] != pin["version"]
                or offer["sha256"] != pin["sha256"] or offer.get("tags", []) != pin["tags"]):
            raise ValueError(f"{key}: author selection changed during build")
        client = factory(repo["repository"], False)
        p.check_pin(key, p.release(client, key, pin["version"]), pin)


if __name__ == "__main__":
    root = Path(".")
    changes, summary, errors = stage(root)
    print(summary)
    for error in errors:
        print("Skipped", error.replace("\n", " ")[:300])
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(summary)
    if changes:
        p.catalog.build(root, root / "catalog-v3.json", branch="main",
                        v2_output=root / "catalog-v2.json", legacy_output=root / "catalog.json",
                        discovery_output=root / "discovery/v1.json")
        recheck(root, changes)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            print("action=update", "selected=approved-mods", "batch=" + batch_digest(changes),
                  sep="\n", file=file)
    elif errors:
        raise SystemExit(1)
