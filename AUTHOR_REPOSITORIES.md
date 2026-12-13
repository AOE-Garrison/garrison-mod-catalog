# Enrolling author repositories

An author needs a public distribution repository with stable GitHub Releases. The product and this catalog require no author write access. Keep the project, tools, stock assets, credentials and ZIPs out of Git. The Blender Tools action **Select Packaged ZIP** writes a local `garrison-publish.json`. Upload the original ZIP as a release asset, then commit the reviewed selection on the default branch. For example, ID `river_crossing` and version `1.2.0` require tag `river_crossing-v1.2.0` and asset `river_crossing-1.2.0.zip`.

## Start without the product source

From a checkout of this catalog, run `python scripts/init_author.py ../my-mods` with Python 3.11 or later. Choose an empty directory or a fresh empty Git clone. The generated folder contains the standalone validator, an empty selection file and a README. Follow that README for subsequent versions. Authors can also use GitHub's web upload after selecting a package in Blender.

## One-time enrollment

1. Confirm attribution and distribution permission. Check the GitHub identity with `gh api repos/OWNER/REPO --jq '[.full_name,.id,.owner.id,.private]'`. Review an enrollment PR for `publishers.json` with that exact repository name, numeric repository and owner IDs, activation flag, approved mod IDs and categories. A rename or transfer requires review. IDs are unique ignoring case. Author startup code and arbitrary download URLs are never accepted.
2. Keep `active` false for initial private staging. For a transfer from central hosting, retain the original configuration and pin its current version and package SHA-256 under `inherit`. A genuinely new ID has no inheritance. Check anonymous access before activation. A matching inherited version stays on the central URL until a newer offer passes review.
3. Pick one of the catalog categories. The UI category covers the player and UI palette roles and the reserved Taunt Wheel ID. Shared indexes retain the compatible enhancements value for older clients. The new client identifies those interface entries locally. Tags are review metadata.

## Trust and review

**Verified publisher** means a catalog administrator has confirmed the owner and repository IDs and authorized the exact mod IDs in [publishers.json](publishers.json). It does not imply a GitHub account badge, a gameplay certification, or automatic release approval. Author text, tags and ZIPs cannot grant this status. A publisher can request enrollment or another ID through the [publisher request form](https://github.com/AOE-Garrison/garrison-mod-catalog/issues/new?template=publisher.yml).

Only the catalog maintainers edit the registry. Confirm the request with someone who controls the distribution repository and check its public selection on the default branch. Record the responsible catalog administrator's GitHub login in `verified_by`. Set `active` to true only after checking owner ID, repository ID, exact mod IDs, distribution rights and categories. A new ID needs separate permission even for an existing publisher. Deleting a selection pauses offers for that ID and leaves its approved version available. If an identity changes, hold new approvals until the transfer has been reviewed.

## Approve an update

1. Open [Check author releases](https://github.com/AOE-Garrison/garrison-mod-catalog/actions/workflows/review-authors.yml). It runs every six hours. To scan now, run it on `main` with the approval field empty. This only inspects offers. It does not change any catalog files.
2. In the run summary, follow the selection and release links. Check the ID, credit, license, card, compatibility, ZIP contents and SHA-256. A successful scan is not an approval. Leave the offer unapproved if anything is wrong. The current version stays live.
3. A repository administrator can copy the **approval code** for one candidate and run the same workflow again on `main` with that code. The code identifies the exact reviewed candidate, not an access token. GitHub checks the initiating administrator. The workflow rechecks the selection commit, owner, repository, mod ID, category, version, asset ID, byte count and hash. A stale or reused code fails.
4. The read-only job builds all feeds before the separate publish job commits one approval and its indexes together. A concurrent change to main requires another run. See [approved releases](approved-releases.json) and the corresponding commit for the administrator and run ID. In Garrison, sync the default catalog, check the card and test both update and clean install.

For a local read-only review run `python scripts/publishers.py`. The process does not import author code. An offline author may prevent a new download but does not erase the last approved entry. Fix a bad release with a higher version or withdraw it through an explicit catalog change that reserves the ID and prevents fallback to older versions.

## Desktop UI releases

Enroll the ID under `ui`. An author offers an immutable `garrison.local-ui/v1` ZIP and three sibling assets on the same release. The offer binds the original manifest, package hash and host hash. The cover must match the one inside the ZIP. Keep all four files together for Publisher or `scripts/author_release.py`.

Review the rights and provenance of all four files. The scanner validates the files as data and binds their asset IDs, sizes and digests to the review ticket. Approval updates `catalog-ui.json` separately from the SGA feeds. No provider, mod archive or UI cover goes into this checkout. Only a separate Garrison application approval can authorize that exact offer for installation and execution. Changed files require a new version and a new review.
