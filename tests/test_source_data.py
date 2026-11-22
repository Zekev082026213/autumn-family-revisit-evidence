import csv
from pathlib import Path
import unittest

DATA = Path(__file__).resolve().parents[1] / "data"

TABLES = {
    'visits': ('visit_id issuer era token day event_type bundle family_min family_max verification', 'visit_id'),
    'identity_links': ('link_id left_visit right_visit relation supersedes registered_at', 'link_id'),
    'coverage': ('museum day covered reason', 'museum day'),
    'proposals': ('proposal source_museum target_museums cohort_lo cohort_hi event_type min_families exclusive', 'proposal'),
    'approvals': ('approval proposal scope_facts evidence_window state decided_at', 'approval'),
}


class SourceDataTests(unittest.TestCase):
    def load(self, name):
        fields, _ = TABLES[name]
        with (DATA / (name + ".csv")).open(encoding="utf-8", newline="") as handle:
            contents = csv.DictReader(handle)
            self.assertEqual(contents.fieldnames, fields.split())
            records = list(contents)
        self.assertTrue(records)
        self.assertTrue(all(None not in row and None not in row.values() for row in records))
        return records

    def test_format_and_record_keys(self):
        for name, (_, key) in TABLES.items():
            with self.subTest(table=name):
                records = self.load(name)
                values = [tuple(row[field] for field in key.split()) for row in records]
                self.assertTrue(all(all(value) for value in values))
                self.assertEqual(len(values), len(set(values)))

    def test_related_source_records(self):
        rows = {name: self.load(name) for name in TABLES}
        visits = {r["visit_id"] for r in rows["visits"]}
        self.assertTrue(all(r["left_visit"] in visits and r["right_visit"] in visits
                            for r in rows["identity_links"]))
        self.assertTrue(any(r["supersedes"] for r in rows["identity_links"]))
        self.assertTrue(any(r["covered"] == "no" for r in rows["coverage"]))
        self.assertTrue(any(r["state"] == "confirmed" for r in rows["approvals"]))
