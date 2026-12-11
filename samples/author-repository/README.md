# Garrison mod releases

Keep your project private if you prefer. This distribution repository holds a list of the exact versions you choose to offer. Players continue to use the normal Garrison catalog. Only a public distribution repository with public stable release assets can supply new downloads to players.

## First release

1. Package your mod in Blender Tools. Set the version, summary, credits, changes and cover in **Mod Project → Build & Package**. Keep the ZIP outside this checkout.
2. Select that ZIP with **Author repository → Select Packaged ZIP** in Blender or the following command. Python 3.11+ is sufficient for the scripts. Use a valid Garrison ZIP with its original name.
3. Review the selection and upload the exact ZIP with GitHub CLI signed into your repository. The upload is a separate, explicit action. Replace the example ID, version and repository below.
4. Commit and push `garrison-publish.json` on your default branch after the release is available. You may instead upload the asset through GitHub Releases. The example tag is `river_crossing-v1.2.0` and the asset is `river_crossing-1.2.0.zip`.

```sh
python scripts/author_release.py select ../river_crossing-1.2.0.zip --tags co-op,river
python scripts/author_release.py check
git diff -- garrison-publish.json
python scripts/author_release.py upload ../river_crossing-1.2.0.zip --repo OWNER/REPO
git add garrison-publish.json
git commit -m "Offer River Crossing 1.2.0"
git push
```

Ask catalog maintainers to enroll the repository and intended mod IDs once. Include the category, credits and distribution permission. They verify the GitHub identity and approve each update. Do not send access tokens. A new ID needs its own approval. Later releases of an approved ID follow the same steps without another enrollment.

Keep the mod ID stable. Increase the version whenever bytes change. Use up to eight optional lowercase tags. The ZIP supplies the card details and cover. Experiments, unrelated release tags and unlisted mods stay out of the catalog. Removing a selection pauses offers and preserves the last accepted release. Contact maintainers to withdraw a release.

The selection is metadata. It grants no install permissions and cannot run a script on a player's PC. Never commit game data, build tools, credentials or ZIPs here.
