"""Publish a mod ZIP Garrison packaged as a new release, and list it in catalog.config.json.

python scripts/publish_mod.py path/to/<id>-<version>.zip --category games-scenarios

The ZIP is checked as the builder checks it; its garrison.json gives the id,
version and release notes. The release is ``<id>-v<version>`` with the asset
``<id>-<version>.zip``, created with the GitHub CLI and never overwritten.
Then ``mods.<id>`` and ``categories.<id>`` in catalog.config.json are updated:
commit and push that change, and the catalog workflow adds the release to
catalog.json. Updates retain an existing category when --category is omitted.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

try:
    from .build_catalog import CATEGORIES, CONFIG_NAME, inspect_package, package_name, read_config, release_tag, version_order
except ImportError:
    from build_catalog import CATEGORIES, CONFIG_NAME, inspect_package, package_name, read_config, release_tag, version_order


def publish(root: Path, package: Path, *, category: str | None = None, run=subprocess.run) -> dict:
    """Create the release for ``package`` and list its version; returns the new config."""
    config = read_config(root)
    details, _roles, _cover = inspect_package(package)
    mod_id, version = details['id'], details['version']
    if (root / 'publishers.json').exists():
        if __package__:
            from . import publishers
        else:
            import publishers
        source = publishers.registry(root, config).get(mod_id.lower())
        if source:
            raise ValueError(f"{mod_id} is reserved for {source['repository']}. Review its enrollment before uploading.")
    mods = dict(config['mods'])
    listed = next((key for key in mods if key.casefold() == mod_id.casefold()), None)
    if listed is not None:
        if listed != mod_id:
            raise ValueError(f'The catalog lists this mod as {listed}; keep its id unchanged')
        if version_order(version) <= version_order(mods[listed]):
            raise ValueError(f'{mod_id} {mods[listed]} is listed; publish a newer version than that')
    categories = dict(config.get('categories', {}))
    selected_category = category if category is not None else categories.get(mod_id)
    if selected_category not in CATEGORIES:
        raise ValueError('Choose --category before publishing: ' + ', '.join(CATEGORIES))
    categories[mod_id] = selected_category
    tag, asset = release_tag(mod_id, version), package_name(mod_id, version)
    with tempfile.TemporaryDirectory(prefix='garrison-publish-') as temp:
        ready = Path(temp) / asset
        shutil.copyfile(package, ready)
        notes = Path(temp) / 'release-notes.md'
        notes.write_text('\n\n'.join(part for part in (details['summary'], details.get('description', ''),
                                                       details.get('changelog', '')) if part.strip()) + '\n',
                         encoding='utf-8')
        # No --clobber: an existing release or asset is never overwritten.
        run(['gh', 'release', 'create', tag, str(ready), '--repo', config['repository'],
             '--title', f"{details['name']} {version}", '--notes-file', str(notes)], check=True)
    mods[mod_id] = version
    config = {**config, 'mods': dict(sorted(mods.items(), key=lambda item: item[0].casefold())),
              'categories': dict(sorted(categories.items(), key=lambda item: item[0].casefold()))}
    target = root / CONFIG_NAME
    temporary = target.with_name(target.name + '.tmp')
    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, target)
    return config


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('package', type=Path, help='the mod ZIP Garrison packaged')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--category', choices=CATEGORIES,
                        help='required for a new or unclassified mod; updates otherwise retain its category')
    args = parser.parse_args()
    publish(args.root, args.package.resolve(strict=True), category=args.category)
    print(f'Listed in {CONFIG_NAME}. Commit and push it; the catalog workflow then builds catalog.json.')
