# Enrolling author repositories

An author needs a public distribution repository with stable GitHub Releases. The product and this catalog require no author write access. Keep the project, tools, stock assets, credentials and ZIPs out of Git. The Blender Tools action **Select Packaged ZIP** writes a local `garrison-publish.json`. Upload the original ZIP as a release asset, then commit the reviewed selection on the default branch. For example, ID `river_crossing` and version `1.2.0` require tag `river_crossing-v1.2.0` and asset `river_crossing-1.2.0.zip`.

## Start without the product source

From a checkout of this catalog, run `python scripts/init_author.py ../my-mods` with Python 3.11 or later. Choose an empty directory or a fresh empty Git clone. The generated folder contains the standalone validator, an empty selection file and a README. Follow that README for subsequent versions. Authors can also use GitHub's web upload after selecting a package in Blender.

## One-time enrollment

1. Confirm attribution and distribution permission. Check the GitHub identity with `gh api repos/OWNER/REPO --jq '[.full_name,.id,.owner.id,.private]'`. Review an enrollment PR for `publishers.json` with that exact repository name, numeric repository and owner IDs, activation flag, approved mod IDs and categories. A rename or transfer requires review. IDs are unique ignoring case. Author startup code and arbitrary download URLs are never accepted.
2. Keep `active` false for initial private staging. For a transfer from central hosting, retain the original configuration and pin its current version and package SHA-256 under `inherit`. A genuinely new ID has no inheritance. Check anonymous access before activation. A matching inherited version stays on the central URL until a newer offer passes review.
3. Pick one of the catalog categories. The UI category covers the player and UI palette roles and the reserved Taunt Wheel ID. Shared indexes retain the compatible enhancements value for older clients. The new client identifies those interface entries locally. Tags are review metadata.

## Updates

**Check author releases** runs every six hours or by manual dispatch. The read-only job fetches each active selection by commit, validates the selected release and downloads its ZIP for verification. The second job proposes only the changed approval file in a draft PR. Allow Actions to create pull requests if using this automation. On a protected branch or with bot creation disabled, use a fresh branch and run the local checks below instead.

```sh
python scripts/publishers.py
git diff -- approved-releases.json
python scripts/build_catalog.py --branch main --output catalog-v3.json --v2-output catalog-v2.json --legacy-output catalog.json --discovery-output discovery/v1.json
```

Check the changes against the original selection commit, distribution rights, ZIP, card, update path and compatibility. Review each ID independently. Merge only accepted pins. **Build mod catalog** regenerates the player feeds, covers and read-only discovery directory on main. The latest accepted entry may be reused from cache during a temporary outage. A deleted upstream asset can still break downloads.

Do not rewrite a published version. Increment it for any change. An invalid or withdrawn offer leaves an accepted pin unchanged. For removal, review the pin and any central entry together to prevent reversion to an old version. Reserve the ID and coordinate any service changes separately. Players keep installed copies.
