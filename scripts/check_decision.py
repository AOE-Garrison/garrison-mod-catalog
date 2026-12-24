"""Check the staged, digest-bound Actions artifact before its single fast-forward push."""
import json
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from . import update_policy as policy
else:
    import update_policy as policy


def check(action, selected, ticket, issue, actor):
    def git(*args):
        return subprocess.check_output(["git", *args])

    def before(path):
        return json.loads(git("show", "HEAD:" + path))

    def after(path):
        return json.loads(Path(path).read_bytes())

    changed = set(git("diff", "--cached", "--no-renames", "--name-only", "-z").decode().split("\0")[:-1])
    if not changed or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", selected):
        raise ValueError("Missing or invalid decision")
    if action == "settings":
        if changed != {policy.FILE} or issue:
            raise ValueError("Unexpected settings changes")
        expected = before(policy.FILE)
        owner = policy.apply(Path("."), expected, os.environ["POLICY"], ticket)
        if owner != selected or policy.load(Path(".")) != expected:
            raise ValueError("Unexpected auto-update settings")
        return
    if action in ("decline", "reject", "verify"):
        expected = {"moderation.json"}
        if action == "verify":
            expected.add("publishers.json")
        log = after("moderation.json")
        entry = log["requests"].pop(issue) if issue else log["rejected"].pop(selected)
        previous = before("moderation.json")
        if action == "reject":
            previous["rejected"].pop(selected, None)
        if (changed != expected or log != previous or entry["ticket"] != ticket or entry["by"] != actor
                or entry["action"] != action or entry.get("id", selected) != selected):
            raise ValueError("Unexpected moderation changes")
        if action == "verify":
            old = before("publishers.json")["publishers"]
            new = after("publishers.json")["publishers"]
            repo = next(r for r in new if r["repository_id"] == entry["repository_id"])
            if not repo["active"] or repo["owner_id"] != entry["owner_id"] or repo["repository"] != entry["repository"]:
                raise ValueError("Incorrect enrollment identity")
            del repo["mods"][selected]
            if not any(r["repository_id"] == entry["repository_id"] for r in old):
                if repo["mods"] or repo["verified_by"] != actor:
                    raise ValueError("Expected one new publisher ID")
                new.remove(repo)
            if new != old:
                raise ValueError("Unexpected registry changes")
        return
    if action not in ("approve", "update"):
        raise ValueError("Unknown moderation decision")
    allowed = {"approved-releases.json", "catalog.json", "catalog-v2.json", "catalog-v3.json",
               "catalog-ui.json", "discovery/v1.json"}
    old = before("approved-releases.json")["mods"]
    new = after("approved-releases.json")["mods"]
    if __package__:
        from . import publishers, auto_updates
    else:
        import publishers, auto_updates
    target = None
    if action == "update":
        allowed.remove("catalog-ui.json")
        feed = "catalog-v3.json"
        updates = {k: v for k, v in new.items() if old.get(k) != v}
        if (selected != "approved-mods" or not updates or new.keys() != old.keys()
                or auto_updates.batch_digest(updates) != ticket or feed not in changed):
            raise ValueError("Unexpected update batch")
        config = publishers.catalog.read_config(Path("."))
        claims = publishers.registry(Path("."), config)
        publishers.approved(Path("."), config)
        rejected = publishers.decisions(Path("."))["rejected"]
        settings = policy.load(Path("."))
    else:
        pin = new[selected]
        updates = {selected: pin}
        feed = "catalog-ui.json" if "ui_files" in pin else "catalog-v3.json"
        previous = before("publishers.json")["publishers"]
        repo = next(r for r in previous if selected in r["mods"])
        if publishers.ticket(selected, pin, repo) != ticket or feed not in changed:
            raise ValueError("Wrong selection or missing player index")
        target = repo["mods"][selected].pop("replaces", None)
    if target:
        allowed.update({"catalog.config.json", "publishers.json"})
        old_id = target["id"]
        old.pop(old_id, None)
        config = before("catalog.config.json")
        config["mods"].pop(old_id, None)
        config.get("categories", {}).pop(old_id, None)
        for r in previous:
            r["mods"].pop(old_id, None)
        reserved = next(r for r in previous if not r["active"] and r["repository"] == config["repository"])
        reserved["mods"][old_id] = {"category": repo["mods"][selected]["category"]}
        if after("catalog.config.json") != config or after("publishers.json")["publishers"] != previous:
            raise ValueError("Unexpected retirement")
    if any(path not in allowed and not re.fullmatch(r"covers/[a-f0-9]{64}\.(jpg|png|webp)", path)
           for path in changed):
        raise ValueError("Unexpected publication file")
    if new != {**old, **updates}:
        raise ValueError("Unexpected release changes")
    full = after("catalog-v3.json")
    if (after("discovery/v1.json") != publishers.discovery(full)
            or after("catalog-v2.json") != publishers.catalog.v2_catalog(full)
            or after("catalog.json") != publishers.catalog.legacy_catalog(full)):
        raise ValueError("Inconsistent discovery or legacy feeds")
    for item in full["mods"]:
        if item.get("cover") and publishers.catalog._cover_file(Path("."), item) is None:
            raise ValueError("Missing or altered catalog cover")
    for path in ("catalog-ui.json", "catalog-v3.json"):
        prior = {m["bundle_key"]: m for m in before(path)["mods"]}
        rows = after(path)["mods"]
        current = {m["bundle_key"]: m for m in rows}
        if len(current) != len(rows):
            raise ValueError("Duplicate published card")
        if target and path == "catalog-v3.json":
            removed = prior.pop(target["id"])
            if removed["package"]["sha256"] != target["sha256"] or removed["details"]["version"] != target["version"]:
                raise ValueError("Replacement target changed")
        if path == feed:
            for key, pin in updates.items():
                row = current[key]
                if action == "update" and not auto_updates.eligible(
                        key, claims[key.lower()], old[key], pin, prior[key], row, rejected, settings):
                    raise ValueError("Update no longer eligible")
                if row["package"]["sha256"] != pin["sha256"] or row["details"]["version"] != pin["version"]:
                    raise ValueError("Published package changed")
                prior[key] = row
        if prior != current:
            raise ValueError("Unrelated card changed")


if __name__ == "__main__":
    check(os.environ["DECISION"], os.environ["SELECTED"], os.environ["APPROVAL"],
          os.environ["REQUEST_NUMBER"], os.environ["GITHUB_ACTOR"])
