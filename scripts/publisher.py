"""Author-owned selection file. Standard library only, shared with the publisher CLI."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile

NAME = "garrison-publish.json"
SCHEMA = "garrison.publisher/v1"
LIMIT = 256 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate selection field: {key}")
        result[key] = value
    return result


def version_order(text):
    if not isinstance(text, str) or len(text) > 40 or not re.fullmatch(
            r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", text):
        raise ValueError("Use a semantic version such as 1.2.0")
    release, _, suffix = text.partition("-")
    parts = suffix.split(".") if suffix else []
    if any(p.isdigit() and p.startswith("0") and len(p) > 1 for p in parts):
        raise ValueError("Prerelease numbers must not have leading zeroes")
    return (tuple(map(int, release.split("."))), not suffix,
            tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts))


def parse(raw: bytes) -> dict:
    if len(raw) > LIMIT:
        raise ValueError("Selection exceeds 256 KiB")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(data, dict) or set(data) != {"schema", "mods"} or data["schema"] != SCHEMA:
        raise ValueError("Expected garrison.publisher/v1")
    mods = data["mods"]
    if not isinstance(mods, dict) or len(mods) > 500 or len(set(k.lower() for k in mods)) != len(mods):
        raise ValueError("Expected up to 500 distinct mod IDs")
    for key, pin in mods.items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key) or key.lower() == "groups":
            raise ValueError("Invalid mod ID")
        if not isinstance(pin, dict) or set(pin) - {"version", "sha256", "tags"}:
            raise ValueError(f"{key}: unsupported release fields")
        version_order(pin.get("version"))
        digest = pin.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError(f"{key}: expected a lowercase SHA-256")
        tags = pin.get("tags", [])
        if (not isinstance(tags, list) or len(tags) > 8 or any(
                not isinstance(tag, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", tag) for tag in tags)
                or len(set(tags)) != len(tags)):
            raise ValueError("Use up to eight distinct lowercase tags with letters, numbers or hyphens")
    return data


def package_pin(package: Path, expected_digest: str | None = None):
    """Read identity only. Blender checks its receipt and the CLI validates all members."""
    if not package.is_file() or not 0 < package.stat().st_size < 2**31:
        raise ValueError("Choose a packaged Garrison ZIP under 2 GiB")
    with package.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if expected_digest is not None and digest != expected_digest:
            raise ValueError("The ZIP changed since packaging. Package the project again.")
        stream.seek(0)
        try:
            with zipfile.ZipFile(stream) as archive:
                files = [f for f in archive.infolist() if f.filename.split("/")[-1].lower() == "garrison.json"]
                if len(files) != 1 or files[0].file_size > 65536:
                    raise ValueError("Expected a single Garrison manifest")
                manifest = json.loads(archive.read(files[0]), object_pairs_hook=_unique)
                key, version = manifest["details"]["id"], manifest["details"]["version"]
                if manifest["schema"] == "garrison.local-ui/v1":
                    if manifest.get("category") != "ui" or "bundle_key" in manifest:
                        raise ValueError("Inconsistent UI identity")
                elif manifest["schema"] != "garrison.mod/v1" or manifest["bundle_key"] != key:
                    raise ValueError("Inconsistent mod identity")
        except (KeyError, TypeError, zipfile.BadZipFile, RuntimeError) as error:
            raise ValueError("Invalid Garrison package") from error
    if not isinstance(key, str) or package.name != f"{key}-{version}.zip":
        raise ValueError("Use the original <mod-id>-<version>.zip filename")
    pin = {"version": version, "sha256": digest}
    parse(json.dumps({"schema": SCHEMA, "mods": {key: pin}}).encode())
    return key, pin


def select(package: Path, folder: Path, *, tags: str = "", expected_digest=None, expected_version=None,
           keep_previous_tags=True):
    """Select one immutable release and preserve every other selection."""
    key, pin = package_pin(package, expected_digest)
    if expected_version is not None and pin["version"] != expected_version:
        raise ValueError("Saved version differs from this ZIP. Package the project again.")
    if not folder.is_dir():
        raise ValueError("Choose an existing author repository folder")
    path = folder / NAME
    if path.is_symlink():
        raise ValueError("The selection file must be a regular file")
    original = path.read_bytes() if path.exists() else None
    data = parse(original) if original is not None else {"schema": SCHEMA, "mods": {}}
    old = data["mods"].get(key)
    if old:
        if version_order(pin["version"]) < version_order(old["version"]):
            raise ValueError(f"{key}: refusing an older version")
        if pin["version"] == old["version"] and pin["sha256"] != old["sha256"]:
            raise ValueError("This version already names different bytes. Increase the version.")
    labels = [tag.strip().lower() for tag in tags.split(",") if tag.strip()]
    if labels or (keep_previous_tags and old and old.get("tags")):
        pin["tags"] = labels or old["tags"]
    data["mods"][key] = pin
    encoded = (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    parse(encoded)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_bytes(encoded)
        if (path.read_bytes() if path.exists() else None) != original:
            raise ValueError("Selection changed while preparing. Review it and retry.")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path, f"{key}-v{pin['version']}"
