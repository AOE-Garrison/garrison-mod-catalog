"""Offline regression tests for the catalog update policy. Run with unittest discover -s scripts."""
import copy
from pathlib import Path
import unittest
from unittest import mock

import auto_updates as au


class Updates(unittest.TestCase):
    def setUp(self):
        self.key = "river"
        self.ids = dict(repository="example/maps", repository_id=7, owner_id=3)
        self.repo = dict(self.ids, active=True, mods={"river": {"category": "maps"}})
        self.old = dict(self.ids, version="1.0.0", sha256="a" * 64, size=1)
        self.pin = dict(self.ids, version="1.1.0", sha256="b" * 64, size=2, asset_id=9,
                        selection_commit="c" * 40, tags=[])
        self.before = self.row(self.old)
        self.after = self.row(self.pin)
        self.rejected = {}

    def row(self, pin):
        version = pin["version"]
        url = f"https://github.com/example/maps/releases/download/river-v{version}/river-{version}.zip"
        return dict(bundle_key=self.key, details=dict(id=self.key, version=version), category="maps",
                    roles=["map"], package=dict(url=url, size=pin["size"], sha256=pin["sha256"]))

    def eligible(self):
        return au.eligible(self.key, self.repo, self.old, self.pin, self.before, self.after, self.rejected)

    def test_requires_existing_approval_and_published_card(self):
        self.assertTrue(self.eligible())
        for field in ("before", "after", "old", "repo"):
            with self.subTest(field), mock.patch.object(self, field, None):
                self.assertFalse(self.eligible())

    def test_enrollment_boundaries(self):
        self.repo["active"] = False
        self.assertFalse(self.eligible())
        self.repo["active"] = True
        for mods in ({}, {"river": {"category": "other"}}, {"river": {"category": "maps", "replaces": {}}}):
            with mock.patch.dict(self.repo, mods=mods):
                self.assertFalse(self.eligible())
        for record in (self.old, self.pin, self.repo):
            for field in self.ids:
                with mock.patch.dict(record, {field: "different"}):
                    self.assertFalse(self.eligible())

    def test_packages_roles_and_executables(self):
        for row in (self.before, self.after):
            for field in ("url", "sha256", "size"):
                with mock.patch.dict(row["package"], {field: "changed"}):
                    self.assertFalse(self.eligible())
            with mock.patch.dict(row, roles=["ui"]):
                self.assertFalse(self.eligible())
            with mock.patch.dict(row["details"], id="other"):
                self.assertFalse(self.eligible())
        for pin in (self.old, self.pin):
            with mock.patch.dict(pin, ui_files=[]):
                self.assertFalse(self.eligible())
        self.after["roles"] = ["civilization"]
        self.assertFalse(self.eligible())

    def test_advance_stable_versions_only(self):
        for version in ("0.9.9", "1.0.0", "2.0.0-rc.1"):
            self.pin["version"] = version
            self.after = self.row(self.pin)
            self.assertFalse(self.eligible())

    def test_rejection_floor(self):
        for version, accepted in (("1.0.1", True), ("1.1.0", False), ("1.2.0", False)):
            self.rejected[self.key] = dict(repository_id=7, version=version)
            self.assertEqual(self.eligible(), accepted)

    def test_deterministic_digest_binds_the_whole_batch(self):
        batch = {"river": self.pin, "delta": self.old}
        digest = au.batch_digest(batch)
        self.assertEqual(digest, au.batch_digest(dict(reversed(list(batch.items())))))
        for key in batch:
            changed = copy.deepcopy(batch)
            changed[key]["size"] += 1
            self.assertNotEqual(digest, au.batch_digest(changed))

    def test_scan_skips_first_offers_and_reports_failures(self):
        p = au.p

        def scan(root, *, inspect, **kwargs):
            inspect("river", self.after, None)
            return {"river": self.pin, "lake": self.pin}, ["another offer failed"]

        with (mock.patch.object(p.catalog, "read_config"),
              mock.patch.object(p, "registry", return_value={"river": self.repo, "lake": self.repo}),
              mock.patch.object(p, "decisions", return_value={"rejected": self.rejected}),
              mock.patch.object(p.catalog, "_previous", return_value={"river": self.before}),
              mock.patch.object(p, "approved", return_value={"river": self.old}),
              mock.patch.object(p, "scan", scan), mock.patch.object(p, "_stage") as stage):
            changes, report, failed = au.stage(Path("."))
            self.assertEqual(changes, {"river": self.pin})
            stage.assert_called_once_with(Path("."), changes)
            self.assertIn("Manual review required for `lake`", report)
            self.assertEqual(failed, ["another offer failed"])
            self.rejected["river"] = dict(repository_id=7, version="1.1.0")
            changes, report, failed = au.stage(Path("."))
            self.assertEqual(changes, {})
            self.assertIn("No eligible updates", report)

    def test_recheck_refuses_withdrawal_retargeting_and_replaced_assets(self):
        p = au.p
        pin = self.pin
        changes = {self.key: pin}
        asset = dict(id=9, size=2, digest="sha256:" + pin["sha256"])
        with (mock.patch.object(p.catalog, "read_config"), mock.patch.object(p, "registry", return_value={"river": self.repo}),
              mock.patch.object(p, "selection") as selection, mock.patch.object(p, "release", return_value=asset)):
            def recheck():
                au.recheck(Path("."), changes, factory=mock.Mock())
            for commit, offers in (("d" * 40, changes), (pin["selection_commit"], {}),
                                   (pin["selection_commit"], {"river": dict(pin, tags=["different"])})):
                selection.return_value = commit, offers
                with self.assertRaises(ValueError):
                    recheck()
            selection.return_value = pin["selection_commit"], changes
            recheck()
            asset["id"] += 1
            with self.assertRaises(ValueError):
                recheck()


if __name__ == "__main__":
    unittest.main()
