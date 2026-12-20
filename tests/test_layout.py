import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from pvcore import PVError
from studio import projects, records


class LayoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = dict(name="Forest", code="FR", client="Studio", supervisor="M",
                         groups=["review", "delivery"], revision=0, prior=None, action="preview")

    def configure(self, **changes):
        return projects.configure(self.root, {**self.data, **changes})

    def test_custom_and_idempotent(self):
        plan = self.configure()
        self.assertFalse((self.root / "06_Review").exists())
        self.assertEqual(plan["options"]["template"], "Custom")
        result = self.configure(action="apply", signature=plan["signature"])
        self.assertEqual(result["created"], 7)
        self.assertEqual(projects.settings(self.root)["options"]["client"], "Studio")
        self.data.update(prior=result["project"], revision=result["revision"])
        existing = self.configure()
        self.assertEqual(set(existing["folders"].values()), {"keep"})
        self.assertEqual(self.configure(action="apply", signature=existing["signature"])["created"], 0)

    def test_conflict_before_any_creation(self):
        conflict = self.root / "07_Deliveries"
        conflict.write_text("original")
        plan = self.configure()
        self.assertEqual(plan["folders"]["07_Deliveries"], "blocked")
        with self.assertRaises(PVError):
            self.configure(action="apply", signature=plan["signature"])
        self.assertEqual(conflict.read_text(), "original")
        self.assertFalse((self.root / "06_Review").exists())
        self.assertIsNone(projects.settings(self.root)["project"])

    def test_reject_changed_preview(self):
        plan = self.configure()
        with self.assertRaises(PVError):
            self.configure(action="apply", signature=plan["signature"], code="changed")
        (self.root / "06_Review").mkdir()
        with self.assertRaises(PVError):
            self.configure(action="apply", signature=plan["signature"])
        with self.assertRaises(PVError):
            self.configure(groups=["../../outside"])

    def test_existing_structure_preserves_previous_data(self):
        marker = self.root / "custom"
        marker.write_text("keep me")
        plan = self.configure(groups=[])
        saved = self.configure(action="apply", signature=plan["signature"], groups=[])
        self.assertEqual(saved["created"], 0)
        self.assertEqual(marker.read_text(), "keep me")
        with self.assertRaises(PVError):
            self.configure(groups=[])
        backup = records.backup(self.root)
        restored = Path(records.recover(self.root, backup["id"])["path"]).parents[1]
        self.assertEqual(projects.settings(restored)["options"], saved["options"])

    def test_link_blocked(self):
        with patch.object(projects.stat, "S_ISLNK", return_value=True):
            (self.root / "06_Review").mkdir()
            self.assertEqual(self.configure()["folders"]["06_Review"], "blocked")
