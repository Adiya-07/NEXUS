import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from veyl.session import SessionContext
from veyl.semantic import run_semantic
from veyl.path_policy import AccessPolicy, PathDenied
from veyl.undo import list_undo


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
        for mock in (patch("veyl.undo.UNDO_ROOT", root / "undo"),
                     patch("veyl.recovery.RECOVERY_ROOT", root / "recovery"),
                     patch("veyl.executor.AccessPolicy.load", return_value=self.policy),
                     patch("veyl.executor.confirm", return_value=True),
                     patch("veyl.executor._log")):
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

    def test_conversational_undo_what_we_just_did(self):
        dest = self.rename()
        self.assertIn(str(dest), self.context.handle("where is it now?"))
        result = self.context.handle("undo what we just did", show=lambda _: None)
        self.assertIn("Moved back", result)
        self.assertTrue(self.file.exists())
        self.assertFalse(dest.exists())
        self.assertIn("No reversible action", self.context.handle("undo it"))

    def test_conversational_undo_variants_are_narrow(self):
        dest = self.rename()
        for text in ("undo what we just did?", "undo what we just did and delete it",
                     "undo what they did", "undo everything", "don't undo what we just did"):
            with self.subTest(text=text):
                self.assertIsNone(self.context.handle(text))
        self.assertTrue(dest.exists())
        self.assertIn("Moved back", self.context.handle("yo undo what you just did real quick",
                                                        show=lambda _: None))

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

    def test_create_then_reference(self):
        target = self.work / "new.txt"
        self.assertIn("result", self.context.execute("create_file", {"path": str(target)}))
        self.assertEqual(self.context.resolve(), target)
        result = run_semantic("rename it to created.txt",
            lambda _: json.dumps({"intent": "rename", "target": "it", "destination": "created.txt"}),
            Mock(), self.policy, self.work, self.context.execute, self.context)
        self.assertIn("Undo ID", result)
        self.assertTrue((self.work / "created.txt").is_file())

    def test_create_never_overwrites(self):
        result = self.context.execute("create_file", {"path": str(self.file)})
        self.assertIn("error", result)
        self.assertEqual(self.file.read_text(), "demo")

    def test_location_punctuation(self):
        dest = self.rename()
        self.assertIn(str(dest), self.context.handle("where is it now?"))

    def test_semantic_location_nested(self):
        folder = self.work / "backup"
        folder.mkdir()
        target = folder / "nested.txt"
        target.write_text("sample")
        result = run_semantic("yo where is nested.txt",
            lambda _: json.dumps({"intent": "locate", "target": "nested.txt", "destination": ""}),
            Mock(), self.policy, self.work, self.context.execute, self.context)
        self.assertIn(str(target), result)

    def test_question_not_undo_authorization(self):
        dest = self.rename()
        self.assertIsNone(self.context.handle("undo?"))
        self.assertTrue(dest.exists())
