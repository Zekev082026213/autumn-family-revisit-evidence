import unittest
from datetime import date

from src.identity import IdentityConflictError, build_identity_model
from src.loader import load_all
from src.visits import (
    build_trajectories,
    build_visit_events,
    event_lookup,
    find_revisits,
)


def visit(visit_id, museum, day, era="autumn", token=None,
          event_type="workshop", bundle=None, fmin=1, fmax=1):
    return {
        "visit_id": visit_id,
        "issuer": museum,
        "era": era,
        "token": token or visit_id,
        "day": date.fromisoformat(day),
        "event_type": event_type,
        "bundle": bundle,
        "family_min": fmin,
        "family_max": fmax,
        "verification": "checked",
        "identity": (museum, era, token or visit_id),
    }


def link(link_id, left, right, relation, supersedes=None):
    return {
        "link_id": link_id,
        "left_visit": left,
        "right_visit": right,
        "relation": relation,
        "supersedes": supersedes,
        "registered_at": date(2026, 11, 20),
    }


class IdentityTests(unittest.TestCase):
    def test_equivalent_forces_merge(self):
        visits = [visit("a", "M1", "2026-11-01"),
                  visit("b", "M2", "2026-11-10")]
        links = [link("L1", "a", "b", "equivalent")]
        model = build_identity_model(visits, links)
        self.assertEqual(len(model.forced_components), 1)

    def test_possible_gives_two_legal_partitions(self):
        visits = [visit("a", "M1", "2026-11-01"),
                  visit("b", "M2", "2026-11-10")]
        links = [link("L1", "a", "b", "possible")]
        model = build_identity_model(visits, links)
        blocks = model.partition_blocks()
        # 唯一的连通分量有两种合法归并：合并 / 不合并
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(blocks[0]), 2)

    def test_distinct_blocks_merge_and_conflicts_with_equivalent(self):
        visits = [visit("a", "M1", "2026-11-01"),
                  visit("b", "M2", "2026-11-10")]
        links = [link("L1", "a", "b", "distinct")]
        model = build_identity_model(visits, links)
        partitions = model.partition_blocks()
        self.assertEqual(len(partitions[0]), 1)  # 只能保持两个家庭

        broken_links = links + [link("L2", "a", "b", "equivalent")]
        with self.assertRaises(IdentityConflictError):
            build_identity_model(visits, broken_links)

    def test_superseded_link_is_discarded(self):
        visits = [visit("a", "M1", "2026-11-01"),
                  visit("b", "M2", "2026-11-10")]
        links = [
            link("L1", "a", "b", "possible"),
            link("L2", "a", "b", "equivalent", supersedes="L1"),
        ]
        model = build_identity_model(visits, links)
        self.assertEqual(model.superseded_links, {"L1"})
        self.assertEqual(len(model.forced_components), 1)
        self.assertEqual(model.possible_edges, set())

    def test_same_token_different_era_stays_distinct(self):
        visits = [visit("a", "M1", "2026-11-04", era="autumn", token="qa"),
                  visit("b", "M1", "2026-11-05", era="early", token="qa")]
        model = build_identity_model(visits, [])
        self.assertEqual(len(model.forced_components), 2)

    def test_bundle_members_are_forced_equal(self):
        visits = [
            visit("a", "M1", "2026-11-08", bundle="G1"),
            visit("b", "M2", "2026-11-18", bundle="G1"),
        ]
        model = build_identity_model(visits, [])
        self.assertEqual(len(model.forced_components), 1)

    def test_confirmed_link_excludes_other_candidates(self):
        # VX1/VX2 确认等价，VX2/VX3 硬排斥 => VX3 不能并入 VX1
        visits = [
            visit("VX1", "M1", "2026-11-04", token="qa"),
            visit("VX2", "M2", "2026-11-13", event_type="gallery", token="qb"),
            visit("VX3", "M3", "2026-11-14", event_type="gallery", token="qc"),
        ]
        links = [
            link("LS1", "VX1", "VX2", "possible"),
            link("LS3", "VX2", "VX3", "distinct"),
            link("LS5", "VX1", "VX2", "equivalent", supersedes="LS1"),
        ]
        model = build_identity_model(visits, links)
        # VX3 与 (VX1,VX2) 之间只有 distinct，没有可采纳的 possible
        self.assertEqual(len(model.forced_components), 2)
        blocks = model.partition_blocks()
        # 两个连通块各自只有一种合法归并（候选均被锁死）
        self.assertEqual(len(blocks), 2)
        self.assertTrue(all(len(block) == 1 for block in blocks))


class RevisitTests(unittest.TestCase):
    def _model(self, visits, links=None):
        return build_identity_model(visits, links or [])

    def test_revisit_inside_1_to_28_days(self):
        visits = [
            visit("a", "M1", "2026-11-01"),
            visit("b", "M2", "2026-11-15"),  # lag 14
        ]
        model = self._model(visits, [link("L", "a", "b", "equivalent")])
        events = event_lookup(build_visit_events(visits))
        trajectories = build_trajectories(model.partition_blocks()[0][0], events)
        revisits = find_revisits(trajectories)
        self.assertEqual(len(revisits), 1)
        self.assertEqual(revisits[0].lag_days, 14)

    def test_day_29_is_outside_window(self):
        visits = [
            visit("a", "M1", "2026-11-01"),
            visit("b", "M2", "2026-11-30"),  # lag 29
        ]
        model = self._model(visits, [link("L", "a", "b", "equivalent")])
        events = event_lookup(build_visit_events(visits))
        trajectories = build_trajectories(model.partition_blocks()[0][0], events)
        self.assertEqual(find_revisits(trajectories), [])

    def test_same_museum_is_not_cross_museum_revisit(self):
        visits = [
            visit("a", "M1", "2026-11-01"),
            visit("b", "M1", "2026-11-10"),
        ]
        model = self._model(visits, [link("L", "a", "b", "equivalent")])
        events = event_lookup(build_visit_events(visits))
        trajectories = build_trajectories(model.partition_blocks()[0][0], events)
        self.assertEqual(find_revisits(trajectories), [])

    def test_bundle_never_creates_directional_revisit(self):
        visits = [
            visit("a", "M1", "2026-11-08", bundle="G1"),
            visit("b", "M2", "2026-11-18", bundle="G1"),
            visit("c", "M3", "2026-11-20"),
        ]
        links = [link("L1", "a", "c", "equivalent")]
        model = self._model(visits, links)
        events = event_lookup(build_visit_events(visits))
        # 整个 bundle 是一个强制分量，再与 c 合并
        partition = model.partition_blocks()[0][0]
        trajectories = build_trajectories(partition, events)
        revisits = find_revisits(trajectories)
        # 只有 a->c 这种独立访问可能成回访；bundle 内 a->b 不算
        self.assertTrue(all(not r.source_event.is_bundle for r in revisits))
        self.assertTrue(all(not r.target_event.is_bundle for r in revisits))


class SourceDataIntegrationTests(unittest.TestCase):
    def test_pipeline_runs_on_shipped_data(self):
        tables = load_all()
        model = build_identity_model(
            tables["visits"], tables["identity_links"]
        )
        # LS1 被 LS5 作废
        self.assertIn("LS1", model.superseded_links)
        # 硬排斥关系存在且被保留
        self.assertTrue(model.distinct_pairs)
        blocks = model.partition_blocks()
        self.assertTrue(blocks)


if __name__ == "__main__":
    unittest.main()
