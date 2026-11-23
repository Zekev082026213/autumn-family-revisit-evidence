import unittest
from datetime import date

from src.engine import (
    build_engine,
    claims_from_approvals,
    evaluate_combination,
    proposal_claim,
    summarize_proposal,
)
from src.loader import load_all
from src.visits import coverage_gaps, horizon_of, window_fully_covered


class EngineIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = load_all()
        cls.model, cls.events, cls.coverage = build_engine(cls.tables)

    def summary(self, proposal_id):
        proposal = next(
            row for row in self.tables["proposals"]
            if row["proposal"] == proposal_id
        )
        return proposal, summarize_proposal(
            proposal, self.model, self.events, self.coverage
        )

    def test_j1_cohort_is_two_distinct_families(self):
        # VX1(autumn qa) 与 VX4(early qa) 同号不同 era 且被 LS4 硬排斥
        proposal, summary = self.summary("J1")
        self.assertEqual((summary.cohort_low, summary.cohort_high), (2, 2))
        self.assertEqual(summary.conversion_low["M2"], 1)
        self.assertEqual(summary.conversion_high["M2"], 1)

    def test_j1_below_min_families_conservatively(self):
        _, summary = self.summary("J1")
        self.assertFalse(summary.supportable_alone)
        self.assertIn(3, [p["min_families"] for p in self.tables["proposals"]])

    def test_mature_window_detects_known_closure_days(self):
        # M2 在 11-13、M3 在 11-14 明确 no；J1 窗口不可能走满
        _, summary = self.summary("J1")
        self.assertFalse(summary.rate_observable)
        gap_days_m2 = {day for day, _ in summary.gap_detail["M2"]}
        self.assertIn(date(2026, 11, 13), gap_days_m2)
        gap_days_m3 = {day for day, _ in summary.gap_detail["M3"]}
        self.assertIn(date(2026, 11, 14), gap_days_m3)

    def test_horizon_prevents_treating_unreported_as_gap(self):
        horizon = horizon_of(self.coverage)
        # 末日之后没有登记，不应判为断档
        gaps = coverage_gaps(
            self.coverage, "M1", horizon, date(2027, 1, 31), horizon
        )
        self.assertEqual(gaps, [])
        self.assertTrue(
            window_fully_covered(
                self.coverage, "M1", horizon, horizon, horizon
            )
        )

    def test_group_ticket_produces_family_range(self):
        # J5 cohort 含团体票 (family_min=1, family_max=3)
        _, summary = self.summary("J5")
        self.assertLess(summary.cohort_low, summary.cohort_high)
        self.assertTrue(any(
            "团体票" in reason for reason in summary.uncertainty_reasons
        ))

    def test_exclusive_combination_flags_audience_overlap(self):
        prior = claims_from_approvals(self.tables["approvals"])
        exclusive = [
            row for row in self.tables["proposals"] if row["exclusive"] == "yes"
        ]
        verdict = evaluate_combination(
            exclusive, self.model, self.events, self.coverage, prior
        )
        self.assertFalse(verdict.supportable)
        # AP1 是 J1 自己的凭证：J1 不与自己冲突，但 AP1 仍可挡住 J2/J3
        self.assertFalse(
            any("J1 的独占受众" in c and "AP1" in c for c in verdict.conflicts)
        )
        self.assertTrue(
            any("J2" in c and "AP1" in c for c in verdict.conflicts)
        )

    def test_performed_approval_is_archived_not_fresh_claim(self):
        # AP2 state=performed：已完结，不进入当前独占占用
        claims = claims_from_approvals(self.tables["approvals"])
        owners = {claim.owner for claim in claims}
        self.assertIn("J1", owners)   # confirmed 的 AP1 仍生效
        self.assertNotIn("J4", owners)

    def test_claim_overlap_requires_museum_type_and_window(self):
        j1 = next(p for p in self.tables["proposals"] if p["proposal"] == "J1")
        j4 = next(p for p in self.tables["proposals"] if p["proposal"] == "J4")
        c1, c4 = proposal_claim(j1), proposal_claim(j4)
        # 类别不同（workshop vs gallery），不构成独占重叠
        self.assertNotEqual(c1.event_type, c4.event_type)


if __name__ == "__main__":
    unittest.main()
