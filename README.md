# Garrison mod catalog

Public mod catalog for Garrison. Players can browse and download without a GitHub account. Maintainers publish mod ZIPs through GitHub Releases; ZIPs and SGA files never belong in Git history.

Each release ZIP contains `garrison.json`, its referenced archives and an optional cover beside the manifest. The manifest supplies release details. `catalog.config.json` selects the version and browsing category for each mod ID; `catalog.json` and `covers/` are generated.

## Download counts

**Update mod download counts** runs daily at 03:43 UTC, on changes to the
collector or its workflow on main, and on manual dispatch. The job updates
`downloads.json` and the per-asset history in `downloads-assets.json` together.
Keep both files. The player reads only the totals.

Each active mod accumulates GitHub downloads of its published ZIPs, including
earlier versions and releases hosted by its author. The collector checks exact
URLs and SHA-256 against the committed catalog history and deduplicates by
asset ID. Deleted files retain their last known values. Files already missing
at first collection have no recoverable count. Updates, direct downloads and
automated checks can contribute. These numbers cannot identify unique players.

To rehearse without publishing, run
`python scripts/download_counts.py --output-dir ../counts-check` in a full
checkout of main with GitHub CLI authenticated. This reads release metadata
without downloading packages. Repeat in the same output directory to reuse
the previous observations.

## Verified publishers

[overbait/garrison-mods](https://github.com/overbait/garrison-mods) is enrolled for the twelve IDs in the [catalog registry](publishers.json). The registry also lists four repositories maintained by [hoseinm1381](https://github.com/hoseinm1381) for Berbers, Chagatai Khanate, Koreans and Vietnamese. Each repository can offer releases only for its registered IDs. Each new version needs its own [catalog approval](approved-releases.json). Existing central ZIPs remain available under their original versions.

## Offer a release from an author repository

Keep the regular catalog selected in Garrison. Authors can distribute new versions from public GitHub Releases. An author may keep their development sources private. See the [review and enrollment guide](AUTHOR_REPOSITORIES.md) before publishing.

## Publish a centrally hosted mod

1. In Blender, fill the Package details and press **Package for Garrison**.
2. From this repository, run `python scripts/publish_mod.py path/to/<id>-<version>.zip --category games-scenarios`.
3. Review, commit and push the updated `catalog.config.json`.
4. Check the **Build mod catalog** workflow, then Sync in Garrison.

The publisher validates archive paths, hashes, manifest details and covers before creating `<id>-v<version>` with asset `<id>-<version>.zip`. Existing releases are never overwritten. Raise the semantic version for every update, and keep bundle and member keys stable.

Choose `civilizations`, `games-scenarios`, `enhancements` or `maps`. New and
unclassified mods require `--category`; updates retain their existing category
when it is omitted. Categories describe purpose, separately from Map / Tuning /
Mode component badges. Category-only edits need no new ZIP or release.

Publish the matching client before activating packages requiring it. Garrison
0.1.10 reads `catalog-v3.json`; 0.1.8/0.1.9 use `catalog-v2.json`, and
`catalog.json` remains a filtered 0.1.7 feed.
Older clients reject new fields before evaluating minimum versions.

## Civilizations from hoseinm1381

Use Garrison 0.1.25 or later. Open **Mods > Catalog > Sync**, then choose **Civilizations**. Close the game before changing installed mods.

| Civilization | Version | How to switch |
| --- | --- | --- |
| [Berbers](https://github.com/hoseinm1381/aoe4-berbers/releases/tag/berbers-v0.7.3) | 0.7.3 | Update the existing Berbers installation. Check its Enabled switch. |
| [Chagatai Khanate](https://github.com/hoseinm1381/aoe4-Chagatai-Khanate/releases/tag/chagatai-v0.7.3) | 0.7.3 | Install and enable the new card. |
| [Koreans](https://github.com/hoseinm1381/aoe4-korea/releases/tag/korea-v0.7.3) | 0.7.3 | Install and enable the new card. |
| [Vietnamese](https://github.com/hoseinm1381/aoe4-vietnam/releases/tag/vietnam-v0.7.6) | 0.7.6 | Disable Vietnamese 0.1.0 in **Installed** first. Install and enable 0.7.6 from **Catalog**. |

For a fresh Standard Skirmish, select the civilization and leave **Tuning Pack** at **None**. The ZIP on each catalog release page has the same SHA-256 as the corresponding standalone release. The file names in START-HERE.txt refer to those standalone downloads. The cards use the author's release credits. The [earlier Chagatai project](https://github.com/hoseinm1381/aoe4-Chagatai-Khanate/blob/0fbf18dc1baf22638bd92f352fe4101bd8cbc80f/README.md) credits hosein81 and chilly5.

Vietnamese now uses a different package ID and in-game identity. The retired ID `vietnamese_independent` remains reserved. Sync leaves installed copies in place. Settings do not transfer, and compatibility with old saves or replays is unverified. To restore the old package, disable `vietnam` first. Use the existing 0.1.0 copy or **Install from file** with the [archived ZIP](https://github.com/AOE-Garrison/garrison-mod-catalog/releases/tag/vietnamese_independent-v0.1.0) on its supported build.

Persians 0.1.0 remains listed. Keep it and Vietnamese 0.1.0 disabled on AoE IV 17.0.12388. Catalog checks cover package integrity and installation. Match behavior requires separate testing.

## Connect Garrison

Open **Mods > Catalog > Sync**. The default source is:

```text
https://raw.githubusercontent.com/AOE-Garrison/garrison-mod-catalog/main/catalog-v3.json
```

Sync refreshes the catalog. Installing or updating a selected mod verifies its ZIP size and SHA-256. Enabling a mod does not choose its map, Game Mode or Tuning Pack in the lobby; follow that mod's launch instructions.

The Garrison product repository and product distribution are separate from this public catalog.

[Author instructions](docs/ADDING_MODS.md) include the transition from older catalog releases.

For independent civilizations, read the [maintainer and AI handoff](docs/CIVILIZATION_MAINTAINER_HANDOFF.md),
[card preset](docs/CIVILIZATION_CARDS.md) and [0.1.8 release checklist](docs/RELEASE_0.1.8.md).

[Player Colors](docs/PLAYER_COLORS.md) describes the data-only enhancement and
its Garrison 0.1.10 palette card. Layout and runtime updates ship with the client.

[Mods for Garrison 0.1.21](docs/GARRISON_0.1.21.md) covers Spherical World,
Ultimate Skies and the earlier [Berbers 0.1.2](docs/BERBERS.md).
