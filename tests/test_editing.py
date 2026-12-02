"""Safe editing foundation: real temporary files, no model or media dependencies."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from veyl.editing import transform_file
from veyl.path_policy import AccessPolicy, PathDenied


class EditingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "original.txt"
        self.source.write_bytes(b"original")
        self.destination = self.root / "edited.txt"
        self.policy = AccessPolicy({str(self.root): "read_write"})
        mock = patch("veyl.editing.AccessPolicy.load", return_value=self.policy)
        mock.start()
        self.addCleanup(mock.stop)

    def edit(self, source, output):
        self.assertNotEqual(source, self.source)
        output.write_bytes(source.read_bytes().upper())

    def validate(self, output):
        return output.read_bytes() == b"ORIGINAL"

    def run_edit(self, transform=None, validate=None):
        return transform_file(self.source, self.destination,
                              self.edit if transform is None else transform,
                              self.validate if validate is None else validate)

    def assert_clean(self):
        self.assertFalse(list(self.root.glob(".veyl-edit-*")))

    def test_success_preserves_original(self):
        self.assertEqual(self.run_edit(), str(self.destination))
        self.assertEqual(self.source.read_bytes(), b"original")
        self.assertEqual(self.destination.read_bytes(), b"ORIGINAL")
        self.assert_clean()

    def test_read_only_source_can_export(self):
        self.policy.rules[str(self.source)] = "read_only"
        self.run_edit()
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_refuse_same_file(self):
        with self.assertRaises(PathDenied):
            transform_file(self.source, self.source, self.edit, self.validate)
        self.assertEqual(self.source.read_bytes(), b"original")
        self.assert_clean()

    def test_refuse_existing_output(self):
        self.destination.write_bytes(b"existing")
        with self.assertRaises(PathDenied):
            self.run_edit()
        self.assertEqual(self.destination.read_bytes(), b"existing")
        self.assert_clean()

    def test_refuse_blocked_input(self):
        self.policy.rules[str(self.source)] = "blocked"
        with self.assertRaises(PathDenied):
            self.run_edit()
        self.assertFalse(self.destination.exists())

    def test_refuse_read_only_output(self):
        self.policy.rules[str(self.destination)] = "read_only"
        with self.assertRaises(PathDenied):
            self.run_edit()
        self.assertFalse(self.destination.exists())

    def test_failure_cleans_partial_output(self):
        def fail(source, output):
            output.write_bytes(b"partial")
            raise RuntimeError("editor failed")
        with self.assertRaises(RuntimeError):
            self.run_edit(transform=fail)
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.source.read_bytes(), b"original")
        self.assert_clean()

    def test_invalid_output_refused(self):
        with self.assertRaises(PathDenied):
            self.run_edit(validate=lambda _: False)
        self.assertFalse(self.destination.exists())
        self.assert_clean()

    def test_permission_change_during_edit(self):
        def revoke(source, output):
            self.edit(source, output)
            self.policy.rules[str(self.destination)] = "blocked"
        with self.assertRaises(PathDenied):
            self.run_edit(transform=revoke)
        self.assertFalse(self.destination.exists())
        self.assert_clean()

    def test_source_changes_during_edit(self):
        def change(source, output):
            self.edit(source, output)
            self.source.write_bytes(b"external edit")
        with self.assertRaises(PathDenied):
            self.run_edit(transform=change)
        self.assertEqual(self.source.read_bytes(), b"external edit")
        self.assertFalse(self.destination.exists())
        self.assert_clean()

    def test_destination_collision_at_publish(self):
        from veyl.publication import _publish_new
        def collide(source, destination):
            destination.write_bytes(b"external file")
            _publish_new(source, destination)
        with patch("veyl.editing._publish_new", side_effect=collide):
            with self.assertRaises(OSError):
                self.run_edit()
        self.assertEqual(self.destination.read_bytes(), b"external file")
        self.assertEqual(self.source.read_bytes(), b"original")
        self.assert_clean()

    def test_cancel_cleans_staging(self):
        def cancel(source, output):
            output.write_bytes(b"partial")
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_edit(transform=cancel)
        self.assertFalse(self.destination.exists())
        self.assert_clean()
