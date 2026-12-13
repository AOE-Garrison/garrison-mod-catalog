"""Validate original desktop UI releases. Treat every input as inert data."""
import hashlib
import re
import shutil
import zipfile

SCHEMA = "garrison.local-ui/v1"
INDEX = "catalog-ui.json"
SIDE = ("ui-offer.json", "ui-host.exe", "cover.png")
LIMITS = {"ui-offer.json": 65536, "ui-host.exe": 64 * 1024**2, "cover.png": 4 * 1024**2}
ZIP_LIMIT = 128 * 1024**2


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(path, archive, manifest, validate_details, version_order):
    if (set(manifest) != {"schema", "details", "category", "tag", "binding", "default_key", "assets"}
            or manifest["category"] != "ui" or manifest["tag"] != "UI"
            or not isinstance(manifest["binding"], str)
            or not re.fullmatch(r"[A-Za-z0-9 -]{1,32}", manifest["binding"])
            or not isinstance(manifest["default_key"], str)
            or not re.fullmatch(r"[\x20-\x7e]{1,24}", manifest["default_key"])):
        raise ValueError("Invalid UI declaration")
    d = manifest["details"]
    validate_details(d)
    if (not re.fullmatch(r"[a-z0-9_]+", d["id"]) or d.get("cover") != "cover.png"
            or d.get("content_types") or "civilization" in d
            or version_order(d["min_garrison"]) < version_order("0.1.26")):
        raise ValueError("Invalid UI identity, cover or minimum client")
    assets = manifest["assets"]
    if (not isinstance(assets, dict) or not 1 <= len(assets) <= 16 or "cover.png" not in assets
            or sorted(archive.namelist()) != sorted(["garrison.json", *assets])
            or path.stat().st_size > ZIP_LIMIT
            or sum(i.file_size for i in archive.infolist()) > 256 * 1024**2):
        raise ValueError("Missing, unexpected or oversized UI files")
    for name, digest in assets.items():
        if (name != "cover.png" and not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,90}\.bin", name)
                or not archive.getinfo(name).file_size):
            raise ValueError("UI assets must be data files")
        if name == "cover.png" and archive.getinfo(name).file_size > LIMITS[name]:
            raise ValueError("Oversized UI cover")
        with archive.open(name) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"UI asset changed: {name}")
    cover = archive.read("cover.png")
    if not cover.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid UI cover")
    return d, ["ui"], (".png", cover)


def verify(catalog, package):
    """The existing offer binds the original ZIP and a separate, never executed host."""
    d, roles, _ = catalog.inspect_package(package, author_package=True)
    if roles != ["ui"] or package.name != catalog.package_name(d["id"], d["version"]):
        raise ValueError("Choose the original UI ZIP with its original filename")
    files = {}
    for name in SIDE:
        f = package.parent / name
        if not f.is_file() or f.is_symlink() or f.resolve() != f.absolute() or not 0 < f.stat().st_size <= LIMITS[name]:
            raise ValueError(f"Missing, redirected or oversized {name} beside the original UI ZIP")
        files[name] = dict(sha256=sha(f), size=f.stat().st_size)
    offer = catalog.settings.loads((package.parent / "ui-offer.json").read_bytes())
    with zipfile.ZipFile(package) as archive:
        manifest = catalog.settings.loads(archive.read("garrison.json"))
    if (offer != dict(manifest=manifest, package_sha256=sha(package),
                      host_sha256=files["ui-host.exe"]["sha256"])
            or files["cover.png"]["sha256"] != manifest["assets"]["cover.png"]):
        raise ValueError("UI offer, provider, ZIP or cover mismatch")
    return files


def copy_set(package, target):
    """Stage a separate immutable set. Never overwrite another release."""
    target.mkdir(parents=True, exist_ok=True)
    for name in (package.name, *SIDE):
        source, dest = package.parent / name, target / name
        if source.is_symlink() or source.resolve() != source.absolute() or dest.is_symlink():
            raise ValueError("UI files must not be redirected")
        if dest.exists():
            if sha(source) != sha(dest):
                raise ValueError(f"Different {name} already exists. Use a new version.")
        else:
            with source.open("rb") as inp, dest.open("xb") as out:
                shutil.copyfileobj(inp, out, 1024**2)
    return target / package.name


def release_files(client, tag):
    info = client.release(tag)
    if (info.get("tag_name") != tag or info.get("draft") is not False
            or info.get("prerelease") is not False):
        raise ValueError("Expected the stable UI release")
    files = {}
    for name in SIDE:
        found = [a for a in info["assets"] if a["name"] == name]
        url = f"https://github.com/{client.repository}/releases/download/{tag}/{name}"
        if len(found) != 1:
            raise ValueError(f"Expected exactly one {name}")
        a = found[0]
        if (a.get("browser_download_url") != url or a.get("state") != "uploaded"
                or type(a.get("id")) is not int or a["id"] <= 0
                or type(a.get("size")) is not int or not 0 < a["size"] <= LIMITS[name]
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", a.get("digest") or "")):
            raise ValueError(f"Invalid UI release file: {name}")
        files[name] = a
    return files


def check_remote(client, tag, checked):
    for name, asset in release_files(client, tag).items():
        if asset["size"] != checked[name]["size"] or asset["digest"] != "sha256:" + checked[name]["sha256"]:
            raise ValueError(f"Published {name} differs from the checked file")


def review_files(catalog, client, package, tag):
    remote = release_files(client, tag)
    for name, a in remote.items():
        if client.download(a, a["browser_download_url"], package.parent / name) != a["size"]:
            raise ValueError(f"Incomplete {name}")
    checked = verify(catalog, package)
    for name, a in remote.items():
        if checked[name]["sha256"] != a["digest"][7:]:
            raise ValueError(f"Changed {name}")
        checked[name]["asset_id"] = a["id"]
    return checked
