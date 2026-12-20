"""Collect GitHub download counts for the ZIPs actually published by this catalog.

Run on the complete main checkout. Only public release metadata is read. The
small player feed is separate from the per-asset history used by maintainers.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from .build_catalog import validate_key
else:
    from build_catalog import validate_key


CURRENT = ('catalog-v3.json', 'catalog-ui.json')
FEEDS = (*CURRENT, 'catalog-v2.json', 'catalog.json')
LEDGER = 'downloads-assets.json'
REPO = r'([A-Za-z0-9_-]+/[A-Za-z0-9_.-]+)'
BROWSER = re.compile(r'https://github\.com/' + REPO + r'/releases/download/[^/?#]+/[^/?#]+\.zip')
API = re.compile(r'https://api\.github\.com/repos/' + REPO + r'/releases/assets/[1-9]\d*')


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(['git', *args], cwd=root)


def published(root: Path):
    """Use mainline snapshots, never tags, unmerged proposals or author selections."""
    if git(root, 'rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('Download history requires a full checkout (fetch-depth: 0)')
    active = set()
    for name in CURRENT:
        if (root / name).is_file():
            for row in json.loads(git(root, 'show', f'HEAD:{name}'))['mods']:
                key = row['bundle_key']
                validate_key(key)
                active.add(key.lower())
    packages = {}
    for name in FEEDS:
        revisions = git(root, 'log', '--first-parent', '--diff-filter=AM', '--format=%H', '--', name)
        for rev in revisions.decode('ascii').splitlines():
            feed = json.loads(git(root, 'show', f'{rev}:{name}'))
            for row in feed['mods']:
                key = row['bundle_key'].lower()
                if key not in active:
                    continue
                package = row['package']
                url, digest = package['url'], package['sha256']
                match = BROWSER.fullmatch(url) or API.fullmatch(url)
                if not match or not re.fullmatch('[a-f0-9]{64}', digest):
                    raise ValueError(f'Invalid published ZIP reference for {key}')
                repo = match[1]
                identity = (key, 'sha256:' + digest)
                if packages.setdefault(repo, {}).setdefault(url, identity) != identity:
                    raise ValueError(f'Published asset changed identity for {key}')
    if not active:
        raise ValueError('No published mods found')
    return active, packages


def releases(repo: str):
    # gh handles pagination and authentication. Never follow a URL from a feed.
    result = subprocess.run(
        ['gh', 'api', '--paginate', '--slurp', f'repos/{repo}/releases?per_page=100'],
        check=True, stdout=subprocess.PIPE, timeout=120,
    )
    for page in json.loads(result.stdout):
        for release in page:
            if not release['draft']:
                yield from release['assets']


def read_ledger(path: Path) -> dict:
    if not path.exists():
        return {}
    doc = json.loads(path.read_bytes())
    if doc['schema'] != 'garrison.download-assets/v1':
        raise ValueError('Unsupported download history')
    for asset_id, entry in doc['assets'].items():
        validate_key(entry['mod'])
        if (not re.fullmatch('[1-9][0-9]*', asset_id)
                or type(entry['count']) is not int or entry['count'] < 0):
            raise ValueError('Invalid download history')
    return doc['assets']


def collect(active, packages, previous, fetch=releases):
    # Absolute counters, never deltas. An asset may have both API and browser
    # URLs in different feeds, or disappear after a publisher migration.
    assets = previous.copy()
    for repo, refs in sorted(packages.items()):
        try:
            records = list(fetch(repo))
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if not previous:
                raise
            print(f'Warning: {repo} unavailable, retaining prior counts', file=sys.stderr)
            continue
        missing = set(refs)
        for asset in records:
            for url in (asset['browser_download_url'], asset['url']):
                if url not in refs:
                    continue
                key, digest = refs[url]
                if (asset.get('state') != 'uploaded' or not asset['name'].endswith('.zip')
                        or asset.get('digest') != digest):
                    continue
                missing.discard(url)
                number, count = asset['id'], asset['download_count']
                if type(number) is not int or number <= 0 or type(count) is not int or count < 0:
                    raise ValueError(f'Invalid GitHub counter for {key}')
                old = assets.get(str(number), {'mod': key, 'count': 0})
                if old['mod'] != key:
                    raise ValueError(f'GitHub asset {number} belongs to more than one mod')
                assets[str(number)] = {'mod': key, 'count': max(old['count'], count)}
        if missing:
            print(f'Warning: {repo} has {len(missing)} unavailable or changed ZIP references',
                  file=sys.stderr)
    totals = {}
    for entry in assets.values():
        key = entry['mod']
        if key in active:
            totals[key] = totals.get(key, 0) + entry['count']
    if not totals:
        raise ValueError('No verified download counts')
    return assets, totals


def write(path: Path, data: dict):
    encoded = (json.dumps(data, sort_keys=True, indent=2) + '\n').encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(encoded)
    Path(temp.name).replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--output-dir', type=Path, help='Use a separate directory for rehearsal')
    args = parser.parse_args()
    out = args.output_dir or args.root
    active, packages = published(args.root)
    assets, totals = collect(active, packages, read_ledger(out / LEDGER))
    out.mkdir(parents=True, exist_ok=True)
    write(out / LEDGER, {'schema': 'garrison.download-assets/v1', 'assets': assets})
    write(out / 'downloads.json', {'schema': 'garrison.downloads/v1', 'mods': totals})
    print(f'{len(totals)} mods, {len(assets)} recorded assets, {sum(totals.values())} downloads')


if __name__ == '__main__':
    main()
