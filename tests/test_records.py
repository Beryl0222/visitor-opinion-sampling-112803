"""检查文本交换和演练资料能否按编号读取。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from records import read_records


class RecordsTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).resolve().parents[1] / "materials" / "desk.jsonl"

    def test_source_links(self):
        rows = read_records(self.path)
        for row in rows.values():
            for reference in row.get("refs", []):
                self.assertIn(reference, rows)

    def test_related_material_is_present(self):
        rows = read_records(self.path)
        for origin, related in [('U01', 'U02'), ('U03', 'R01'), ('U04', 'I03'), ('I01', 'C01'), ('I02', 'C01')]:
            with self.subTest(origin=origin, related=related):
                self.assertIn(origin, rows)
                self.assertIn(related, rows)
                self.assertNotEqual(rows[origin]["body"], rows[related]["body"])

    def test_text_round_trip(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / "sample.jsonl"
            record = {"id": "X", "kind": "便笺", "body": "甲　𢩝｜é", "refs": ["Y"]}
            file.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
            self.assertEqual(read_records(file), {"X": record})
            contents = file.read_text(encoding="utf-8")
            file.write_text(contents + contents, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "重复"):
                read_records(file)
