"""Selection foundation: real searches, fresh permissions and stale references."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from veyl.fast_path import parse_fast_command, run_fast_command
from veyl.path_policy import AccessPolicy, PathDenied
from veyl.session import SessionContext, MAX_SELECTED_FILES


class SelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.a = self.root / "a.txt"
        self.b = self.root / "b.txt"
        for path in (self.a, self.b):
            path.write_text("sample")
        self.policy = AccessPolicy({str(self.root): "read_write"})
        for mock in (patch("veyl.executor.AccessPolicy.load", return_value=self.policy),
                     patch("veyl.executor.confirm", return_value=True),
                     patch("veyl.executor._log"),
                     patch("veyl.fast_path.DEFAULT_WORKSPACE", self.root)):
            mock.start()
            self.addCleanup(mock.stop)
        self.context = SessionContext()

    def search(self, pattern="*.txt"):
        return self.context.execute("search_files", {"directory": str(self.root),
                                                      "pattern": pattern, "recursive": True})

    def test_default_search_and_followup(self):
        result = run_fast_command("yo find all .txt files", execute=self.context.execute)
        self.assertIn("2 accessible entries", result)
        self.assertEqual(self.context.resolve_many(), (self.a, self.b))
        displayed = self.context.handle("show those files")
        self.assertIn(repr(str(self.a)), displayed)
        self.assertIn(repr(str(self.b)), displayed)
        self.assertEqual(self.context.handle("how many files?"), "2 selected file(s).")

    def test_singular_reference_refuses_multiple(self):
        self.search()
        with self.assertRaises(PathDenied):
            self.context.resolve()
        self.assertEqual(len(self.context.resolve_many()), 2)

    def test_single_match_can_resolve(self):
        self.search("a.txt")
        self.assertEqual(self.context.resolve(), self.a)

    def test_changed_member_invalidates_whole_selection(self):
        self.search()
        self.b.write_text("different and longer")
        with self.assertRaises(PathDenied):
            self.context.resolve_many()
        self.assertEqual(self.context.selection, ())

    def test_deleted_member_invalidates_whole_selection(self):
        self.search()
        self.b.unlink()
        with self.assertRaises((PathDenied, OSError)):
            self.context.resolve_many()
        self.assertEqual(self.context.selection, ())

    def test_blocked_member_invalidates_whole_selection(self):
        self.search()
        self.policy.rules[str(self.a)] = "blocked"
        with self.assertRaises(PathDenied):
            self.context.resolve_many()
        self.assertEqual(self.context.selection, ())

    def test_write_resolution_respects_read_only(self):
        self.search()
        self.policy.rules[str(self.b)] = "read_only"
        self.assertEqual(len(self.context.resolve_many()), 2)
        with self.assertRaises(PathDenied):
            self.context.resolve_many(write=True)

    def test_empty_search_replaces_old_selection(self):
        self.search()
        self.search("*.pdf")
        self.assertEqual(self.context.selection, ())
        self.assertIn("No matching files", self.context.handle("show those files"))

    def test_failed_search_replaces_old_selection(self):
        self.search()
        self.context.execute("search_files", {"directory": str(self.root / "missing"), "pattern": "*.txt"})
        self.assertEqual(self.context.selection, ())

    def test_large_selection_is_not_silently_truncated(self):
        context = SessionContext(executor=lambda *_: {"result": [str(self.a)] * (MAX_SELECTED_FILES + 1)})
        context.execute("search_files", {})
        self.assertEqual(context.selection, ())
        self.assertIn("Too many matches", context.handle("show those files"))

    def test_listing_preserves_selection_and_forget_clears(self):
        self.search()
        self.context.execute("list_directory", {"directory": str(self.root)})
        self.assertEqual(len(self.context.resolve_many()), 2)
        self.context.handle("forget that")
        self.assertEqual(self.context.selection, ())

    def test_write_attempt_clears_selection(self):
        self.search()
        self.context.execute("create_file", {"path": str(self.a)})
        self.assertEqual(self.context.selection, ())

    def test_search_supersedes_previous_single_reference(self):
        self.context.execute("create_file", {"path": str(self.root / "new.txt")})
        self.assertIsNotNone(self.context.path)
        self.search()
        self.assertIsNone(self.context.path)
        self.assertIsNone(self.context.undo_id)
        with self.assertRaises(PathDenied):
            self.context.resolve()

    def test_generic_search_is_not_misread_as_extension(self):
        for text in ("find all my files", "find all the files", "find all txt files"):
            with self.subTest(text=text):
                self.assertIsNone(parse_fast_command(text))

    def test_compound_request_not_fast_routed(self):
        self.assertIsNone(parse_fast_command("find all .txt files and delete them"))
