"""Production metadata tests. Install requirements-app and openpyxl for report readback."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from pvcore import PVError
from studio import production, records


class RecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        self.shots = [dict(shot="T1", latest="v002", released=False, scene="approved",
                           look="awaiting_review", open_notes=3)]
        self.save(action="project", name="Test & review", code="0007")
        self.save(action="brief", body="=1+1", route="Hybrid", budget="Offline")
        self.save(action="plan", shot="T1", version="v002", artist="A", brief_id=1,
                  protected="Sign", tasks=[dict(label="Track", done=True), dict(label="Check", done=False)])

    def save(self, **kw):
        production.save(self.ws, kw, self.shots)

    def test_restore_isolated_and_repeatable(self):
        old = records.backup(self.ws)
        self.save(action="project", name="New name", code="0008")
        new = records.backup(self.ws)
        self.assertEqual(set(records.snapshots(self.ws)), {old["id"], new["id"]})
        out = records.recover(self.ws, old["id"])
        copy = Path(out["path"]).parents[1]
        self.assertEqual(production.board(copy, self.shots)["project"]["code"], "0007")
        self.assertEqual(production.board(self.ws, self.shots)["project"]["code"], "0008")
        self.assertEqual(production.plans(copy, "T1"), production.plans(self.ws, "T1"))
        self.assertNotEqual(out["path"], records.recover(self.ws, old["id"])["path"])
        self.assertEqual(old["counts"], out["counts"])

    def test_invalid_backups(self):
        for key in ("../x", "", 1, "20261221T000000Z-000000000000"):
            with self.assertRaises(PVError):
                records.recover(self.ws, key)

    def test_read_excel(self):
        import openpyxl
        for index in range(103):
            self.save(action="log", shot="T1", version="v002", sequence="SQ1",
                      artist="Māya", task="Paint", note=f"=A{index}")
        result = records.export(self.ws, self.shots)
        with closing(openpyxl.load_workbook(result["path"], read_only=True)) as book:
            self.assertEqual(len(book.sheetnames), 5)
            self.assertEqual(book["Artist log"].max_row, 104)
            self.assertEqual(book["Artist log"]["I2"].value, "=A102")
            self.assertEqual(book["Artist log"]["I2"].data_type, "s")
            self.assertEqual(book["Briefs"]["E2"].data_type, "s")
            self.assertEqual(book["Overview"]["B3"].value, "0007")
            self.assertEqual(book["Shots"]["D2"].value, "Māya")
            self.assertEqual(book["Shots"]["I2"].value, 3)
            self.assertEqual(book["Plan history"]["I3"].value, "Open")
            self.assertEqual(book["Plan history"]["I2"].value, "Done")
