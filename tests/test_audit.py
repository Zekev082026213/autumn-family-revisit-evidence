import unittest
from datetime import date

from src.audit import AuditLedger, DecisionRecord
from src.engine import build_engine
from src.loader import load_all


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tables = load_all()
        model, events, coverage = build_engine(self.tables)
        self.ledger = AuditLedger(
            tables=self.tables,
            identity_model=model,
            events_by_visit=events,
            coverage=coverage,
        )

    def test_performed_proposal_not_reopened_after_supersede(self):
        # J4 对应 AP2，state=performed；即使证据被更正也只归档不复核
        self.ledger.log(DecisionRecord(
            proposal_id="J4",
            decided_at=date(2026, 12, 10),
            outcome="approved",
            basis={"window": "2026-11-02/2026-11-09"},
            evidence_links=("LS1",),
            superseded_links_at_time=(),
        ))
        affected = self.ledger.review_after_supersede({"LS1"})
        self.assertEqual(affected, [])
        self.assertEqual(self.ledger.history_of("J4")[0].outcome, "approved")

    def test_confirmed_proposal_enters_review_when_evidence_superseded(self):
        self.ledger.log(DecisionRecord(
            proposal_id="J1",
            decided_at=date(2026, 12, 8),
            outcome="approved",
            basis={"window": "2026-11-03/2026-11-09"},
            evidence_links=("LS1",),
            superseded_links_at_time=(),
        ))
        affected = self.ledger.review_after_supersede({"LS1"})
        self.assertEqual(affected, ["J1"])
        self.assertEqual(
            self.ledger.history_of("J1")[0].outcome, "under_review"
        )

    def test_pending_evaluation_attributes_three_gap_kinds(self):
        results = self.ledger.evaluate_pending()
        j1 = results["J1"]
        joined = " ".join(j1["gap_reasons"])
        self.assertIn("覆盖缺口", joined)
        self.assertIn("身份结论缺口", joined)
        # J1 自身的 AP1 不算阻挡；J2/J3 才会被 AP1 挡
        j2 = results["J2"]
        self.assertTrue(
            any("同一受众已用" in reason for reason in j2["gap_reasons"])
        )

    def test_unclaimed_families_explicitly_returned(self):
        all_families = {frozenset({"a"}), frozenset({"b"}), frozenset({"c"})}
        claimed = {frozenset({"a"})}
        unclaimed = self.ledger.unclaimed_families_are_not_assigned(
            claimed, all_families
        )
        self.assertEqual(unclaimed, {frozenset({"b"}), frozenset({"c"})})

    def test_history_is_queryable_per_proposal(self):
        self.ledger.log(DecisionRecord(
            proposal_id="J1",
            decided_at=date(2026, 12, 8),
            outcome="approved",
            basis={"k": "v"},
            evidence_links=("LK001",),
            superseded_links_at_time=(),
        ))
        history = self.ledger.history_of("J1")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].evidence_links, ("LK001",))


if __name__ == "__main__":
    unittest.main()
