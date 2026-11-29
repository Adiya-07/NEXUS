import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from nexus.session import SessionContext
from nexus.semantic import run_semantic
from nexus.path_policy import AccessPolicy, PathDenied
from nexus.undo import list_undo


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.work = root / "work"
        self.work.mkdir()
        self.file = self.work / "demo.txt"
        self.file.write_text("demo")
        self.policy = AccessPolicy({str(self.work): "read_write"})
        for mock in (patch("nexus.undo.UNDO_ROOT", root / "undo"),
                     patch("nexus.recovery.RECOVERY_ROOT", root / "recovery"),
                     patch("nexus.executor.AccessPolicy.load", return_value=self.policy),
                     patch("nexus.executor.confirm", return_value=True),
                     patch("nexus.executor._log")):
            mock.start()
            self.addCleanup(mock.stop)
        self.context = SessionContext()

    def rename(self):
        result = self.context.execute("rename_file", {"source": str(self.file), "new_name": "study.txt"})
        self.assertIn("undo_id", result)
        return self.work / "study.txt"

    def test_location_after_rename(self):
        dest = self.rename()
        self.assertEqual(self.context.resolve(), dest)

    def test_pronoun_move(self):
        self.rename()
        result = run_semantic("move it to backup",
            lambda _: json.dumps({"intent": "move", "target": "it", "destination": "backup"}),
            Mock(), self.policy, self.work, self.context.execute, self.context)
        self.assertIn("Undo ID", result)
        self.assertEqual(self.context.resolve(), self.work / "backup" / "study.txt")

    def test_undo_without_confirmation(self):
        dest = self.rename()
        with patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
            result = self.context.handle("yo undo that shit real quick", show=lambda _: None)
        self.assertIn("Moved back", result)
        self.assertFalse(dest.exists())
        self.assertTrue(self.file.exists())
        self.assertIsNone(self.context.undo_id)
        self.assertEqual(list_undo()[0]["state"], "done")

    def test_undo_does_not_fall_back_to_old_record(self):
        self.rename()
        self.context.clear()
        self.assertIn("No reversible action", self.context.handle("undo"))
        self.assertFalse(self.file.exists())

    def test_failed_write_clears_context(self):
        dest = self.rename()
        self.context.execute("rename_file", {"source": str(dest), "new_name": "../bad"})
        self.assertIsNone(self.context.undo_id)

    def test_modified_reference_refused(self):
        dest = self.rename()
        dest.write_text("changed")
        with self.assertRaises(PathDenied):
            self.context.resolve()
        self.assertIsNone(self.context.undo_id)

    def test_blocked_undo_refused(self):
        dest = self.rename()
        self.policy.rules[str(dest)] = "blocked"
        self.assertIn("refused", self.context.handle("undo"))
        self.assertTrue(dest.exists())

    def test_forget_context(self):
        self.rename()
        self.context.handle("forget that")
        self.assertIsNone(self.context.path)

    def test_ambiguous_undo_not_executed(self):
        dest = self.rename()
        for text in ("don't undo", "undo everything", "how do i undo"):
            self.assertIsNone(self.context.handle(text))
        self.assertTrue(dest.exists())

    def test_read_only_preserves_context(self):
        dest = self.rename()
        self.context.execute("list_directory", {"directory": str(self.work)})
        self.assertEqual(self.context.resolve(), dest)
