import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from veyl.state import select_state, select_workspace
from veyl.path_policy import AccessPolicy
from veyl.tools import _publish_new, copy_file

class ReleaseTests(unittest.TestCase):
    def test_new_and_legacy_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(select_state(home), home / ".veyl")
            self.assertEqual(select_workspace(home, home / ".veyl"), home / "veyl_test")
            (home / ".nexus").mkdir()
            self.assertEqual(select_state(home), home / ".nexus")
            self.assertEqual(select_workspace(home, home / ".nexus"), home / "nexus_test")
            (home / ".veyl").mkdir()
            with self.assertRaises(RuntimeError):
                select_state(home)

    def test_publish_refuses_existing_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "source", Path(tmp) / "destination"
            src.write_text("source")
            dst.write_text("existing")
            with self.assertRaises(OSError):
                _publish_new(src, dst)
            self.assertEqual(src.read_text(), "source")
            self.assertEqual(dst.read_text(), "existing")

    def test_copy_collision_after_staging(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
            root = Path(tmp).resolve()
            src = root / "source.txt"
            src.write_text("source")
            folder = root / "backup"
            folder.mkdir()
            dst = folder / src.name
            policy = AccessPolicy({str(root): "read_write"})
            def collide(staging, target):
                target.write_text("existing")
                _publish_new(staging, target)
            with patch("veyl.tools.AccessPolicy.load", return_value=policy), patch("veyl.tools._publish_new", side_effect=collide):
                with self.assertRaises(OSError):
                    copy_file(str(src), str(folder))
            self.assertEqual(dst.read_text(), "existing")
            self.assertEqual(src.read_text(), "source")
            self.assertEqual(list(folder.iterdir()), [dst])
