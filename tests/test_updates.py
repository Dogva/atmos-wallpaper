"""Updater tests use synthetic release data and never invoke a real installer."""

import hashlib
import json
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from atmos_app import __version__, scenes, updates


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.data = b"test package"
        self.asset = {
            "name": "atmos-wallpaper_9.10.0-1_amd64.deb",
            "size": len(self.data),
            "digest": "sha256:" + hashlib.sha256(self.data).hexdigest(),
            "browser_download_url": "https://example.invalid/unrelated",
        }
        self.release = {"tag_name": "v9.10.0", "draft": False, "prerelease": False, "assets": [self.asset]}
        self.get = self.enterContext(patch.object(updates, "get"))
        self.run = self.enterContext(patch.object(updates.subprocess, "run"))
        self.enterContext(patch.object(updates.platform, "machine", return_value="x86_64"))
        self.enterContext(patch.object(updates.platform, "system", return_value="Linux"))

    def test_version_and_schedule(self):
        cargo = tomllib.loads((scenes.ROOT / "native/Cargo.toml").read_text())
        self.assertEqual(cargo["package"]["version"], __version__)
        self.assertTrue(updates.due({}, 20))
        self.assertFalse(updates.due({"auto_updates": False}, 20))
        self.assertFalse(updates.due({"updates_checked": 1}, 86400))
        self.assertTrue(updates.due({"updates_checked": 1}, 86401))
        with patch.object(updates, "__version__", "0.9.9"):
            self.assertTrue(updates.newer("0.10.0"))
            self.assertFalse(updates.newer("0.9.9"))
            self.assertFalse(updates.newer("0.9.8"))

    def test_reject_unpublished_and_invalid_versions(self):
        for change in (
            {"draft": True},
            {"prerelease": True},
            {"tag_name": "v9.1.0-beta"},
            {"tag_name": "v1/../a"},
        ):
            self.get.return_value = json.dumps({**self.release, **change})
            with self.subTest(change=change), self.assertRaises(updates.UpdateError):
                updates.latest()

    def test_install_only_verified_package(self):
        self.get.side_effect = [json.dumps(self.release), self.data]

        def install(args, **_):
            self.assertEqual(
                args[:-1], ["/usr/bin/pkexec", "/usr/bin/apt-get", "-y", "--no-remove", "install"]
            )
            path = Path(args[-1])
            self.assertEqual(path.name, self.asset["name"])
            self.assertEqual(path.read_bytes(), self.data)
            return SimpleNamespace(returncode=0)

        self.run.side_effect = install
        updates.install("9.10.0")
        self.get.assert_called_with(
            f"{updates.RELEASES}/download/v9.10.0/{self.asset['name']}", len(self.data)
        )
        self.run.assert_called_once()
        self.assertFalse(Path(self.run.call_args.args[0][-1]).exists())

    def test_no_install_after_verification_failure(self):
        for change in ({"digest": None}, {"size": -2}, {"name": "other.deb"}, {"size": 2}, {}):
            release = {**self.release, "assets": [{**self.asset, **change}]}
            self.get.side_effect = [json.dumps(release), self.data.upper()]
            with self.subTest(change=change), self.assertRaises(updates.UpdateError):
                updates.install("9.10.0")
        self.get.return_value = json.dumps(self.release)
        self.get.side_effect = None
        with self.assertRaises(updates.UpdateError):
            updates.install("9.10.1")
        self.run.assert_not_called()
