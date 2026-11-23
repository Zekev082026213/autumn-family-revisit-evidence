"""联展提案评估与独占占用。

身份归并的不确定性按 possible 边的连通分量分块独立处理：不同分量
之间的选择互不影响，因此任何家庭数指标的全局下界 = 各分量下界之和，
全局上界 = 各分量上界之和，无需枚举笛卡尔积。

对每个提案输出：

* 来源馆首次入馆家庭（cohort）的去重家庭数区间；
* 对每个目标馆的方向转化家庭（区间），方向分别统计；
* 波次是否走满（活动到期后 28 天内目标馆覆盖完整）；
* 团体票导致的家庭数不确定性；
* 提案在给定独占占用下能否达到 ``min_families`` 的保守门槛。

组合可支撑性
------------
独占提案之间不能把同一批首次入馆家庭重复计入。本模块在每个相关
归并分块上检查家庭占用冲突，输出整组的保守与乐观结论，并定位无法
同时兑现时冲突的受众范围与观察期。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .identity import IdentityModel, build_identity_model
from .visits import (
    REVISIT_WINDOW_DAYS,
    Revisit,
    VisitEvent,
    build_trajectories,
    build_visit_events,
    coverage_gaps,
    coverage_map,
    horizon_of,
    event_lookup,
    find_revisits,
    window_fully_covered,
)


@dataclass
class CohortFamily:
    family_id: frozenset[str]
    first_event: VisitEvent
    family_min: int
    family_max: int


@dataclass
class ProposalSummary:
    proposal_id: str
    cohort_low: int
    cohort_high: int
    conversion_low: dict[str, int]
    conversion_high: dict[str, int]
    mature: dict[str, bool]
    rate_observable: bool
    supportable_alone: bool
    uncertainty_reasons: list[str] = field(default_factory=list)
    gap_detail: dict[str, list[tuple]] = field(default_factory=dict)


def _cohort_families(
    proposal: dict,
    trajectories: list,
) -> list[CohortFamily]:
    source = proposal["source_museum"]
    lo, hi = proposal["cohort_lo"], proposal["cohort_hi"]
    event_type = proposal["event_type"]
    result = []
    for trajectory in trajectories:
        first = trajectory.first_independent
        if first is None or first.museum != source:
            continue
        if not (lo <= first.day <= hi):
            continue
        if first.event_type != event_type:
            continue
        result.append(
            CohortFamily(
                family_id=trajectory.family_id,
                first_event=first,
                family_min=first.family_min,
                family_max=first.family_max,
            )
        )
    return result


def _conversions(
    proposal: dict,
    cohort: list[CohortFamily],
    revisits: list[Revisit],
) -> dict[str, list[CohortFamily]]:
    by_family = {family.family_id: family for family in cohort}
    result = {museum: [] for museum in proposal["target_museums"]}
    seen = {museum: set() for museum in proposal["target_museums"]}
    for revisit in revisits:
        if revisit.family_id not in by_family:
            continue
        if revisit.source_museum != proposal["source_museum"]:
            continue
        target = revisit.target_museum
        if target not in result or revisit.family_id in seen[target]:
            continue
        seen[target].add(revisit.family_id)
        result[target].append(by_family[revisit.family_id])
    return result


def _evaluate_on_partition(
    proposal: dict,
    partition: frozenset[frozenset[str]],
    events_by_visit: dict[str, VisitEvent],
    coverage: dict[str, dict[date, str]],
):
    trajectories = build_trajectories(partition, events_by_visit)
    cohort = _cohort_families(proposal, trajectories)
    revisits = find_revisits(trajectories)
    conversions = _conversions(proposal, cohort, revisits)

    cohort_min = sum(family.family_min for family in cohort)
    cohort_max = sum(family.family_max for family in cohort)
    direction_min = {
        museum: sum(family.family_min for family in families)
        for museum, families in conversions.items()
    }
    direction_max = {
        museum: sum(family.family_max for family in families)
        for museum, families in conversions.items()
    }

    observation_end = proposal["cohort_hi"] + timedelta(days=REVISIT_WINDOW_DAYS)
    window_start = proposal["cohort_hi"] + timedelta(days=1)
    horizon = horizon_of(coverage)
    mature = {
        museum: window_fully_covered(
            coverage, museum, window_start, observation_end, horizon
        )
        for museum in proposal["target_museums"]
    }
    gaps = {
        museum: coverage_gaps(
            coverage, museum, window_start, observation_end, horizon
        )
        for museum in proposal["target_museums"]
    }

    return {
        "cohort": cohort,
        "cohort_min": cohort_min,
        "cohort_max": cohort_max,
        "conversions": conversions,
        "direction_min": direction_min,
        "direction_max": direction_max,
        "mature": mature,
        "gaps": gaps,
        "eligible_for_rates": all(mature.values()),
    }


def _block_partitions(
    identity_model: IdentityModel,
) -> list[frozenset[frozenset[str]]]:
    """把各 possible 连通分量的归并选择拼成“全量分区”的代表集合。

    为避免笛卡尔积，这里返回的是：固定其他分量为其第一种合法归并后，
    每个分量依次取自身所有合法归并所得到的分区列表。任何只依赖单块
    选择的指标，其最小/最大值都能在这个代表集合中取到。
    """

    blocks = identity_model.partition_blocks()
    defaults = [block[0] for block in blocks]
    representatives: list[frozenset[frozenset[str]]] = []

    for block_index, block in enumerate(blocks):
        for option in block:
            groups: list[frozenset[str]] = []
            for other_index, other_default in enumerate(defaults):
                chosen = option if other_index == block_index else other_default
                groups.extend(chosen)
            representatives.append(frozenset(groups))

    # 去重（孤立块只有一种归并时会重复）。
    return list(dict.fromkeys(representatives))


def summarize_proposal(
    proposal: dict,
    identity_model: IdentityModel,
    events_by_visit: dict[str, VisitEvent],
    coverage: dict[str, dict[date, str]],
) -> ProposalSummary:
    partitions = _block_partitions(identity_model)
    evaluations = [
        _evaluate_on_partition(
            proposal, partition, events_by_visit, coverage
        )
        for partition in partitions
    ]
    targets = proposal["target_museums"]

    cohort_low = min(evaluation["cohort_min"] for evaluation in evaluations)
    cohort_high = max(evaluation["cohort_max"] for evaluation in evaluations)
    conversion_low = {
        museum: min(evaluation["direction_min"][museum] for evaluation in evaluations)
        for museum in targets
    }
    conversion_high = {
        museum: max(evaluation["direction_max"][museum] for evaluation in evaluations)
        for museum in targets
    }

    # 门槛按去重后的不同家庭核对；保守口径要求每个归并代表下都有
    # 至少一个目标馆方向达到最低保守触达。
    supportable = all(
        any(
            evaluation["direction_min"][museum] >= proposal["min_families"]
            for museum in targets
        )
        for evaluation in evaluations
    )

    mature = {
        museum: all(evaluation["mature"][museum] for evaluation in evaluations)
        for museum in targets
    }
    rate_observable = all(mature.values())

    reasons: list[str] = []
    if identity_model.possible_edges:
        reasons.append("存在 possible 候选关系，合法归并不唯一")
    if any(
        family.family_max > family.family_min
        for evaluation in evaluations
        for family in evaluation["cohort"]
    ):
        reasons.append("团体票家庭数仅提供区间 (family_min < family_max)")
    if not rate_observable:
        reasons.append("观察窗口存在覆盖断档，波次未走满，率值不可比")

    return ProposalSummary(
        proposal_id=proposal["proposal"],
        cohort_low=cohort_low,
        cohort_high=cohort_high,
        conversion_low=conversion_low,
        conversion_high=conversion_high,
        mature=mature,
        rate_observable=rate_observable,
        supportable_alone=supportable,
        uncertainty_reasons=reasons,
        gap_detail=evaluations[0]["gaps"],
    )


# ---------------------------------------------------------------------------
# 独占占用与组合可支撑性
# ---------------------------------------------------------------------------


@dataclass
class ExclusiveClaim:
    owner: str
    museum: str
    event_type: str
    window_lo: date
    window_hi: date
    source: str


@dataclass
class CombinedVerdict:
    proposal_ids: tuple[str, ...]
    supportable: bool
    conservative_families: int
    optimistic_families: int
    conflicts: list[str] = field(default_factory=list)
    blocked_reasons: list[str] = field(default_factory=list)


def claims_from_approvals(approvals: list[dict]) -> list[ExclusiveClaim]:
    """仍有效的独占承诺；``performed``（已完结）只归档、不再占用受众。"""

    claims = []
    for row in approvals:
        if row["state"] != "confirmed":
            continue
        claims.append(
            ExclusiveClaim(
                owner=row["proposal"],
                museum=row["scope_museum"],
                event_type=row["scope_event"],
                window_lo=row["window_lo"],
                window_hi=row["window_hi"],
                source=row["approval"],
            )
        )
    return claims


def proposal_claim(proposal: dict) -> ExclusiveClaim:
    return ExclusiveClaim(
        owner=proposal["proposal"],
        museum=proposal["source_museum"],
        event_type=proposal["event_type"],
        window_lo=proposal["cohort_lo"],
        window_hi=proposal["cohort_hi"],
        source=proposal["proposal"],
    )


def claims_overlap(a: ExclusiveClaim, b: ExclusiveClaim) -> bool:
    if a.museum != b.museum or a.event_type != b.event_type:
        return False
    return not (a.window_hi < b.window_lo or b.window_hi < a.window_lo)


def evaluate_combination(
    proposals: list[dict],
    identity_model: IdentityModel,
    events_by_visit: dict[str, VisitEvent],
    coverage: dict[str, dict[date, str]],
    prior_claims: list[ExclusiveClaim],
) -> CombinedVerdict:
    ids = tuple(proposal["proposal"] for proposal in proposals)
    conflicts: list[str] = []
    blocked: list[str] = []

    new_claims: list[tuple[dict, ExclusiveClaim]] = []
    for proposal in proposals:
        if proposal["exclusive"] != "yes":
            continue
        claim = proposal_claim(proposal)
        for prior in prior_claims:
            if prior.owner == proposal["proposal"]:
                # 同一提案的既有承诺是它自己的凭证，不算新冲突。
                continue
            if claims_overlap(claim, prior):
                conflicts.append(
                    f"{proposal['proposal']} 的独占受众 "
                    f"{claim.museum}:{claim.event_type} "
                    f"{claim.window_lo}~{claim.window_hi} 与已生效承诺 "
                    f"{prior.source}（{prior.owner}，"
                    f"{prior.window_lo}~{prior.window_hi}）重叠"
                )
        new_claims.append((proposal, claim))

    for i, (p1, c1) in enumerate(new_claims):
        for p2, c2 in new_claims[i + 1:]:
            if claims_overlap(c1, c2):
                conflicts.append(
                    f"{p1['proposal']} 与 {p2['proposal']} 同时独占 "
                    f"{c1.museum}:{c1.event_type} 的重叠期 "
                    f"{max(c1.window_lo, c2.window_lo)}~"
                    f"{min(c1.window_hi, c2.window_hi)}"
                )

    partitions = _block_partitions(identity_model)
    conservative_minima: list[int] = []
    optimistic_maxima: list[int] = []

    for partition in partitions:
        evaluations = {
            proposal["proposal"]: _evaluate_on_partition(
                proposal, partition, events_by_visit, coverage
            )
            for proposal in proposals
        }

        exclusive_family_sets: dict[str, set[frozenset[str]]] = {}
        for proposal, _claim in new_claims:
            eval_ = evaluations[proposal["proposal"]]
            exclusive_family_sets[proposal["proposal"]] = {
                family.family_id for family in eval_["cohort"]
            }

        proposal_ids_inner = list(exclusive_family_sets)
        for i, pid in enumerate(proposal_ids_inner):
            for other in proposal_ids_inner[i + 1:]:
                shared = (
                    exclusive_family_sets[pid]
                    & exclusive_family_sets[other]
                )
                if shared:
                    conflicts.append(
                        f"{pid} 与 {other} 在当前归并下共享 "
                        f"{len(shared)} 个同受众首次入馆家庭，不能重复计入"
                    )

        total_min = 0
        total_max = 0
        for proposal in proposals:
            eval_ = evaluations[proposal["proposal"]]
            if not eval_["eligible_for_rates"]:
                detail = {
                    museum: [(str(day), state) for day, state in gaps]
                    for museum, gaps in eval_["gaps"].items() if gaps
                }
                blocked.append(
                    f"{proposal['proposal']} 波次未走满，断档馆日: {detail}"
                )
            total_min += min(eval_["direction_min"].values(), default=0)
            total_max += max(eval_["direction_max"].values(), default=0)
        conservative_minima.append(total_min)
        optimistic_maxima.append(total_max)

        for proposal, _claim in new_claims:
            eval_ = evaluations[proposal["proposal"]]
            best_direction_low = max(eval_["direction_min"].values(), default=0)
            if best_direction_low < proposal["min_families"]:
                blocked.append(
                    f"{proposal['proposal']} 保守转化下界 "
                    f"{best_direction_low} < 门槛 {proposal['min_families']}"
                )

    supportable = not conflicts and not blocked
    return CombinedVerdict(
        proposal_ids=ids,
        supportable=supportable,
        conservative_families=min(conservative_minima, default=0),
        optimistic_families=max(optimistic_maxima, default=0),
        conflicts=sorted(set(conflicts)),
        blocked_reasons=sorted(set(blocked)),
    )


def build_engine(tables: dict[str, list[dict]]):
    identity_model = build_identity_model(
        tables["visits"], tables["identity_links"]
    )
    events = build_visit_events(tables["visits"])
    events_by_visit = event_lookup(events)
    coverage = coverage_map(tables["coverage"])
    return identity_model, events_by_visit, coverage
