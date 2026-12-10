# Add or update a mod

## Optional weather and projection

Starting with Garrison 0.1.24 a member of an ordinary garrison.json may carry an environment object. Set min_garrison to at least 0.1.24. Keep bundle and member IDs stable. For example, add this property to the member that owns the environment.

```json
{
  "environment": {
    "schema": "garrison.environment/v1",
    "weather": {"clock": {"solar_hour": 6.25, "latitude_deg": -33}}
  }
}
```

A projection request can instead specify a layout basename or a belt_mode basename under projection. The client checks the corresponding cooked scripts and owner. Use the normal Garrison writer and verify the result in the client. A manifest-only change needs a new package version and index generation. The original SGAs may stay byte-identical. No category, executable URL or new feed field is required. Shared weather runtime releases stay outside the playable catalog. Garrison controls the download location and verifies the executable files.

Keep scripts/environment_settings.py together with scripts/build_catalog.py when updating the standalone validator. Existing releases without a declaration remain valid.

Use Python 3.11+ and an authenticated GitHub CLI account with repository write access. Players do not need these tools or an account.

Garrison's **Package for Garrison** creates `<id>-<version>.zip`. Its `garrison.json` contains the bundle key, archive member keys, roles, SHA-256 hashes, mod details and optional cover filename. `details.id` must equal the bundle key. Set the name, summary, author, date, description, changelog, content types and optional cover in the package workflow. Include concrete lobby selections in the description. Content labels do not select lobby settings.

```powershell
python scripts/publish_mod.py path/to/my-mod-1.0.0.zip --category games-scenarios
git add catalog.config.json
git commit -m "List My Mod 1.0.0"
git push origin main
```

The publisher creates a new release and updates the selected version. The workflow downloads each new package, verifies its complete manifest and archive hashes, copies the cover into `covers/` by content hash, and generates `catalog.json`. A failed validation preserves the prior index. Repeated builds reuse entries only when GitHub's asset digest, size and address still match.

## Choose a category

The publisher validates the category before uploading and writes it to
`categories.<id>` alongside `mods.<id>`. New mods and older unclassified entries
require `--category`. When updating a classified mod, omit it to retain the
category or supply another supported value to change it. An upload failure
leaves both version and category configuration unchanged.

| Value | Catalog section | Use |
| --- | --- | --- |
| `civilizations` | Civilizations | Civilization content |
| `games-scenarios` | Games & Scenarios | Custom games, adventures and scenarios |
| `enhancements` | Enhancements | Improvements to ordinary matches |
| `maps` | Maps & Biomes | Standalone maps and biomes |

Choose by the mod's purpose. A scenario containing a Map and Tuning Pack still
belongs to Games & Scenarios; those components are separate badges. Zombie
Plague and Santa belong there. GE+ belongs to Enhancements and contains Tuning
+ Game Mode. Never put this category into the strict `garrison.json` format.

To reclassify an existing release without updating its contents, edit only
`categories.<id>` in `catalog.config.json`, then commit/push the config or run
the builder. Keep its version unchanged. The builder reuses the verified ZIP
when its release identity, digest and cover still match. Do not invoke the
publisher with the already published version. When removing a catalog ID,
remove its category assignment as well; orphan assignments are rejected.

Activate category assignments only after the category-aware 0.1.7 client is
available. Older clients reject unknown entry fields. Publish the matching client before pushing a categorized index to the live root.

## Build the index

For a local build after publishing:

```powershell
python scripts/build_catalog.py --branch main --output catalog-v3.json --v2-output catalog-v2.json --legacy-output catalog.json
```

Review and commit `catalog-v3.json`, `catalog-v2.json`, `catalog.json` and `covers/`
together. Garrison 0.1.10 uses v3. The v2 feed serves 0.1.8/0.1.9 and excludes
Player Colors and its new wire role. The legacy feed serves 0.1.7 and excludes
packages requiring 0.1.8 and any new civilization fields.
Never edit hashes or sizes by hand. Keep ZIPs in Releases. Do not commit cooked
archives, Blender scenes, vendor assets, credentials, local paths or generated
diagnostics. Keep required attribution and notices in the package.

Independent civilization packages use member role `civilization`, content type
`civilization` and minimum Garrison `0.1.8`. They belong to category
`civilizations`; standard matches leave Tuning Pack at None. Follow the
[maintainer handoff](CIVILIZATION_MAINTAINER_HANDOFF.md) and
[card preset](CIVILIZATION_CARDS.md). A new outer release may retain an accepted
SGA byte for byte, but must still get its own immutable version and ZIP hash.

The reserved `ui_colors` enhancement uses role/content type `ui-colors` and
minimum Garrison `0.1.9` for the 39-palette 0.1.1 release. Follow [its data-only package contract](UI_COLORS.md);
renderer executables belong to the player distribution, not the mod.

The reserved `player_colors` enhancement uses role/content type `player-colors`
and minimum Garrison `0.1.10`. Follow [Player Colors](PLAYER_COLORS.md). Its
interactive card and runtime are client-owned; card layout fixes alone do not
require republishing the unchanged declaration package.

## Existing releases

The October 2026 releases use the existing runtime bundle keys as their catalog IDs:

| Previous catalog ID | Current package and catalog ID | Version |
| --- | --- | --- |
| overfootball | football_45_bundle | 0.8.3 |
| modding-showcase | modding_showcase_full | 0.1.1 |
| ram-napkin-race | ram_napkin_race | 0.9.9 |

The previous IDs described catalog cards separately from runtime bundle keys. Current validation requires them to agree. The new index lists each runtime key once; it does not introduce aliases. Archive member keys and cooked archive contents remain unchanged. Previous GitHub releases remain available and immutable.

An older catalog entry may appear as a new catalog card after Sync because its catalog ID changed. Use the new card, and enable one installed copy of that bundle. The installed bundle key remains the same; no SGA key migration or recook is required. Automatic update continuity from the old catalog card ID is not promised.

Keep IDs and member keys stable for subsequent updates and use a new semantic version and release tag. Removing an ID from the catalog leaves installed copies on the player's computer.

The builder checks packaging and checksums. A successful build does not establish game visuals or multiplayer compatibility. Follow the release's launch instructions and use operator testing for runtime acceptance.


## Environment packages

Keep the builder and its sibling `environment_settings.py` together. The
validator checks the incoming archive directory, reads a bounded plain or
zlib environment marker and compares it with any package declaration. A
projection requires its owner UUID and scripts in the same archive. Resolve
conflicting weather before publication. Environment packages require Garrison
0.1.24 or later. A settings-only package has no lobby components. Keep the
shared executable component outside the playable catalog.
