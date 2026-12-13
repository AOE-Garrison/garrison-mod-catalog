"""Select a validated package or upload an exact, previously selected GitHub release."""
from pathlib import Path
import argparse
import re
import shutil
import subprocess
import tempfile

if __package__:
    from . import build_catalog as catalog
    from src.core import publisher
else:
    import build_catalog as catalog
    try:
        import publisher
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from src.core import publisher


def prepare(root, package, tags="", *, keep_previous_tags=True):
    _, roles, _ = catalog.inspect_package(package, author_package=True)
    if roles == ["ui"]:
        catalog.ui.verify(catalog, package)
    return publisher.select(package, root, tags=tags, keep_previous_tags=keep_previous_tags)


def upload(root, package, repository, *, run=subprocess.run):
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", repository):
        raise ValueError("Use the full owner/repository name")
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp) / package.name
        shutil.copyfile(package, copy)
        details, roles, _ = catalog.inspect_package(copy, author_package=True)
        sidecars = []
        if roles == ["ui"]:
            checked = catalog.ui.verify(catalog, package)
            catalog.ui.copy_set(package, copy.parent)
            if catalog.ui.verify(catalog, copy) != checked:
                raise ValueError("UI attachments changed before upload")
            sidecars = [str(copy.parent / name) for name in catalog.ui.SIDE]
        key, pin = publisher.package_pin(copy)
        selected = publisher.parse((root / publisher.NAME).read_bytes())["mods"].get(key)
        if not selected or any(selected[k] != v for k, v in pin.items()):
            raise ValueError("Select this exact ZIP before uploading it")
        tag = catalog.release_tag(key, pin["version"])
        notes = Path(temp) / "notes.md"
        notes.write_text("\n\n".join(filter(None, (details["summary"], details.get("changelog")))), encoding="utf-8")
        # Never replace an asset. A failed operation leaves the local selection for review.
        run(["gh", "release", "create", tag, str(copy), *sidecars, "--repo", repository,
             "--title", f"{details['name']} {pin['version']}", "--notes-file", str(notes),
             "--latest=false"], check=True, cwd=root)
    return tag


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="distribution repository checkout")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("check")
    select = sub.add_parser("select")
    select.add_argument("zip", type=Path)
    select.add_argument("--tags", default="")
    publish = sub.add_parser("upload")
    publish.add_argument("zip", type=Path)
    publish.add_argument("--repo", required=True)
    args = parser.parse_args()
    if args.action == "check":
        mods = publisher.parse((args.root / publisher.NAME).read_bytes())["mods"]
        print(f"{len(mods)} selected releases. Local syntax and pins checked.")
    elif args.action == "select":
        path, tag = prepare(args.root, args.zip, args.tags)
        print(f"Selected {tag} in {path}. No upload. Review the diff before committing.")
    else:
        print(f"Created {upload(args.root, args.zip, args.repo)}. Commit the reviewed selection next.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, catalog.zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Release stopped. {error}") from None
