"""招商决策审计：新证据、复核与缺口归因。

业务约束
--------
* 赞助合同的独占受众范围与最低保守触达是承诺；新提案到来时，仍有效
  的独占承诺优先，占用后再评估剩余提案。
* 匿名关系被更正（supersede）后，要能查回每次核准所依据的材料；
  后来失去支撑的在办提案进入复核，已完结联展的凭证只作追溯归档。
* 没有明确认领的家庭不会默认分给先谈成的活动；缺口必须区分为
  覆盖缺口、身份结论缺口，或同一受众已被占用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .engine import (
    ExclusiveClaim,
    ProposalSummary,
    claims_from_approvals,
    claims_overlap,
    evaluate_combination,
    proposal_claim,
    summarize_proposal,
)


@dataclass
class DecisionRecord:
    proposal_id: str
    decided_at: date
    outcome: str  # approved / rejected / under_review
    basis: dict
    evidence_links: tuple[str, ...]
    superseded_links_at_time: tuple[str, ...]
    note: str = ""


@dataclass
class AuditLedger:
    tables: dict
    identity_model: object
    events_by_visit: dict
    coverage: dict
    records: list[DecisionRecord] = field(default_factory=list)

    def log(self, record: DecisionRecord) -> None:
        self.records.append(record)

    def history_of(self, proposal_id: str) -> list[DecisionRecord]:
        return [
            record for record in self.records
            if record.proposal_id == proposal_id
        ]

    def active_claims(self) -> list[ExclusiveClaim]:
        return claims_from_approvals(self.tables["approvals"])

    def evaluate_pending(self) -> dict[str, dict]:
        """按“先到先占用、但未认领不默认分配”的顺序评估在办提案。"""

        prior_claims = self.active_claims()
        results: dict[str, dict] = {}
        occupied = list(prior_claims)

        proposals = sorted(
            self.tables["proposals"],
            key=lambda row: row["proposal"],
        )
        for proposal in proposals:
            summary: ProposalSummary = summarize_proposal(
                proposal, self.identity_model,
                self.events_by_visit, self.coverage,
            )
            gap_reasons = self._attribute_gaps(proposal, summary, occupied)
            decision = {
                "summary": summary,
                "gap_reasons": gap_reasons,
                "exclusive": proposal["exclusive"] == "yes",
            }

            if proposal["exclusive"] == "yes":
                claim = proposal_claim(proposal)
                blocking = [
                    prior for prior in occupied
                    if prior.owner != proposal["proposal"]
                    and claims_overlap(claim, prior)
                ]
                decision["blocking_claims"] = blocking
                if not blocking and summary.supportable_alone:
                    occupied.append(claim)
                    decision["outcome"] = "approvable"
                else:
                    decision["outcome"] = "under_review"
            else:
                decision["outcome"] = (
                    "approvable" if summary.supportable_alone else "under_review"
                )
            results[proposal["proposal"]] = decision
        return results

    def _attribute_gaps(
        self,
        proposal: dict,
        summary: ProposalSummary,
        occupied: list[ExclusiveClaim],
    ) -> list[str]:
        reasons: list[str] = []

        # 1. 覆盖缺口：观察窗内明确 no 或缺登记。
        for museum, gaps in summary.gap_detail.items():
            if gaps:
                formatted = ", ".join(
                    f"{day}({state})" for day, state in gaps
                )
                reasons.append(f"覆盖缺口: {museum} 馆日 {formatted}")

        # 2. 身份结论缺口：possible 关系未决或团体票区间。
        if any("possible" in text for text in summary.uncertainty_reasons):
            reasons.append("身份结论缺口: 存在未确认的 possible 候选关系")
        if any("团体票" in text for text in summary.uncertainty_reasons):
            reasons.append("身份结论缺口: 团体票实际家庭数只有区间")

        # 3. 同一受众已被既有独占占用。
        if proposal["exclusive"] == "yes":
            claim = proposal_claim(proposal)
            for prior in occupied:
                if prior.owner == proposal["proposal"]:
                    continue
                if claims_overlap(claim, prior):
                    reasons.append(
                        f"同一受众已用: {prior.source}（{prior.owner}）"
                        f"占用 {prior.museum}:{prior.event_type} "
                        f"{prior.window_lo}~{prior.window_hi}"
                    )
        return reasons

    def review_after_supersede(self, superseded_link_ids: set[str]) -> list[str]:
        """新证据使旧链接作废后，把受影响的在办提案标记为复核。

        已完结（performed）的提案不回到在办，只保留凭证供追溯。
        """

        affected: list[str] = []
        performed = {
            row["proposal"]
            for row in self.tables["approvals"]
            if row["state"] == "performed"
        }
        for record in self.records:
            if record.outcome != "approved":
                continue
            if record.proposal_id in performed:
                continue
            if any(
                link_id in record.evidence_links
                for link_id in superseded_link_ids
            ):
                record.outcome = "under_review"
                record.note = (
                    f"证据 {sorted(superseded_link_ids)} 被更正，进入复核"
                )
                affected.append(record.proposal_id)
        return affected

    def unclaimed_families_are_not_assigned(
        self, claimed_family_ids: set[frozenset[str]],
        all_family_ids: set[frozenset[str]],
    ) -> set[frozenset[str]]:
        """显式返回未认领家庭；系统不会把它们默认分给任何活动。"""

        return {
            family_id for family_id in all_family_ids
            if family_id not in claimed_family_ids
        }

    def combination_verdict(self, proposal_ids: tuple[str, ...]):
        chosen = [
            row for row in self.tables["proposals"]
            if row["proposal"] in proposal_ids
        ]
        return evaluate_combination(
            chosen, self.identity_model, self.events_by_visit,
            self.coverage, self.active_claims(),
        )
