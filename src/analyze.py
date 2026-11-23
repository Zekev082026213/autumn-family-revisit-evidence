"""命令行分析入口：打印身份归并、回访区间、提案评估与组合冲突。

用法（仓库根目录）：
    python3 -m src.analyze
"""

from __future__ import annotations

from .loader import load_all
from .audit import AuditLedger, DecisionRecord
from .engine import (
    build_engine,
    claims_from_approvals,
    evaluate_combination,
    summarize_proposal,
    _block_partitions,
)
from .visits import build_trajectories, find_revisits
from datetime import date


def main() -> None:
    tables = load_all()
    identity_model, events_by_visit, coverage = build_engine(tables)

    print("=" * 72)
    print("一、身份归并")
    print("=" * 72)
    print(f"到访记录数: {len(tables['visits'])}")
    print(f"强制等价分量数: {len(identity_model.forced_components)}")
    print(f"硬排斥分量对: {len(identity_model.distinct_pairs)}")
    print(f"未决候选边: {len(identity_model.possible_edges)}")
    print(f"被后报作废的链接: {sorted(identity_model.superseded_links)}")
    blocks = identity_model.partition_blocks()
    block_sizes = [len(block) for block in blocks]
    print(f"possible 连通分量数: {len(blocks)}")
    print(f"各分量合法归并种数: {block_sizes}")
    representative_partitions = _block_partitions(identity_model)
    family_counts = sorted({
        len(partition) for partition in representative_partitions
    })
    print(f"代表性归并下的不同家庭数取值: {family_counts}")

    print()
    print("=" * 72)
    print("二、跨馆回访（方向分别统计，区间跨所有合法归并）")
    print("=" * 72)
    direction_ranges: dict[tuple[str, str], list[int]] = {}
    bundle_touch = 0
    for partition in representative_partitions:
        trajectories = build_trajectories(partition, events_by_visit)
        revisits = find_revisits(trajectories)
        counts: dict[tuple[str, str], int] = {}
        for revisit in revisits:
            key = (revisit.source_museum, revisit.target_museum)
            counts[key] = counts.get(key, 0) + 1
        for key in counts:
            direction_ranges.setdefault(key, []).append(counts[key])
    for event in events_by_visit.values():
        if event.is_bundle:
            bundle_touch += 1
    for key in sorted(direction_ranges):
        values = direction_ranges[key]
        print(f"  {key[0]} -> {key[1]}: "
              f"{min(values)} ~ {max(values)} 个家庭")
    print(f"  联票到访记录（不计方向回访，仅联合触达）: {bundle_touch} 条")

    print()
    print("=" * 72)
    print("三、提案逐项评估（区间跨所有合法归并）")
    print("=" * 72)
    summaries = {}
    for proposal in tables["proposals"]:
        summary = summarize_proposal(
            proposal, identity_model, events_by_visit, coverage
        )
        summaries[proposal["proposal"]] = summary
        print(f"\n[{summary.proposal_id}] "
              f"{proposal['source_museum']} -> "
              f"{'/'.join(proposal['target_museums'])} "
              f"({proposal['event_type']}, 独占={proposal['exclusive']})")
        print(f"  波次: {proposal['cohort_lo']} ~ {proposal['cohort_hi']}, "
              f"门槛(保守最低家庭): {proposal['min_families']}")
        print(f"  首次入馆去重家庭数区间: "
              f"{summary.cohort_low} ~ {summary.cohort_high}")
        for museum in proposal["target_museums"]:
            print(f"  方向转化 {proposal['source_museum']}->{museum}: "
                  f"{summary.conversion_low[museum]} ~ "
                  f"{summary.conversion_high[museum]} 家庭, "
                  f"观察窗走满={summary.mature[museum]}")
        print(f"  率值可比(全部目标馆窗口走满): {summary.rate_observable}")
        print(f"  单案保守可支撑: {summary.supportable_alone}")
        if summary.uncertainty_reasons:
            print("  不确定性来源:")
            for reason in summary.uncertainty_reasons:
                print(f"    - {reason}")
        for museum, gaps in summary.gap_detail.items():
            if gaps:
                print(f"  {museum} 断档馆日:")
                for day, state in gaps:
                    print(f"    - {day} ({state})")

    print()
    print("=" * 72)
    print("四、独占承诺与组合可支撑性")
    print("=" * 72)
    prior_claims = claims_from_approvals(tables["approvals"])
    print("已生效独占承诺:")
    for claim in prior_claims:
        print(f"  {claim.source}: {claim.owner} 占用 "
              f"{claim.museum}:{claim.event_type} "
              f"{claim.window_lo}~{claim.window_hi}")

    exclusive_proposals = [
        p for p in tables["proposals"] if p["exclusive"] == "yes"
    ]
    verdict = evaluate_combination(
        exclusive_proposals, identity_model, events_by_visit,
        coverage, prior_claims,
    )
    print(f"\n独占提案组合 {verdict.proposal_ids} 同时采用:")
    print(f"  保守可兑现家庭合计: {verdict.conservative_families}")
    print(f"  乐观上界合计: {verdict.optimistic_families}")
    print(f"  整体可支撑: {verdict.supportable}")
    if verdict.conflicts:
        print("  受众/观察期冲突:")
        for conflict in verdict.conflicts:
            print(f"    - {conflict}")
    if verdict.blocked_reasons:
        print("  达标/观察阻断:")
        for reason in verdict.blocked_reasons:
            print(f"    - {reason}")

    print()
    print("=" * 72)
    print("五、在办提案的顺序评估与缺口归因")
    print("=" * 72)
    ledger = AuditLedger(
        tables=tables,
        identity_model=identity_model,
        events_by_visit=events_by_visit,
        coverage=coverage,
    )
    pending = ledger.evaluate_pending()
    for proposal_id, decision in sorted(pending.items()):
        print(f"\n[{proposal_id}] 结论: {decision['outcome']}, "
              f"独占={decision['exclusive']}")
        for reason in decision["gap_reasons"]:
            print(f"    - {reason}")
        if decision.get("blocking_claims"):
            for claim in decision["blocking_claims"]:
                print(f"    - 被 {claim.source}（{claim.owner}）独占阻挡")

    print()
    print("=" * 72)
    print("六、已归档凭证（performed 不参与当前占用，仅供追溯）")
    print("=" * 72)
    for row in tables["approvals"]:
        print(f"  {row['approval']} -> {row['proposal']} "
              f"state={row['state']} decided_at={row['decided_at']}")

    # 演示：更正匿名关系后，在办核准进入复核、已完结凭证不动。
    print()
    print("=" * 72)
    print("七、证据更正演练（LS1 被 LS5 作废）")
    print("=" * 72)
    ledger.log(DecisionRecord(
        proposal_id="J1",
        decided_at=date(2026, 12, 8),
        outcome="approved",
        basis={"window": "2026-11-03/2026-11-09"},
        evidence_links=("LS1",),
        superseded_links_at_time=(),
    ))
    ledger.log(DecisionRecord(
        proposal_id="J4",
        decided_at=date(2026, 12, 10),
        outcome="approved",
        basis={"window": "2026-11-02/2026-11-09"},
        evidence_links=("LS1",),
        superseded_links_at_time=(),
    ))
    reviewed = ledger.review_after_supersede({"LS1"})
    print(f"  进入复核的在办提案: {reviewed}")
    print("  J4（AP2 已 performed）保留凭证、不回到在办")


if __name__ == "__main__":
    main()
