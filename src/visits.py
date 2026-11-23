"""到访事件、首次入馆与跨馆回访。

关键区分
--------
* 独立访问（independent visit）：无 ``bundle`` 的到访记录，一次记录
  对应一次实际到馆，可作为回访方向的来源或目标。
* 联票到访（bundle visit）：同一 ``bundle`` 的若干记录代表同一个实际
  家庭持联票在各馆的使用，共享家庭身份、活动类别与团体家庭范围。
  联票“不能自身作先后”——bundle 内部的到访不构成任何方向的独立回访，
  只计入跨馆联合触达。
* 团体票（``family_min < family_max``）：实际家庭数只有区间，所有
  家庭数结论都同时给出保守下界与上界。
* 回访：某家庭**首次独立到访**之后第 1 至 28 个自然日内，在另一馆
  完成的独立访问。

覆盖规则
--------
``coverage.csv`` 明确登记的 ``no`` 是观测断档：该馆日不能算零到访，
也不能假定与其他馆相似；没有登记的馆日同样视为未知，不做外推。
波次（cohort）只有在其到期日之后 28 天内每个目标馆都有覆盖时，
才允许进入回访率的率值计算；否则该波次只保留原始计数、不拼入率值。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

REVISIT_WINDOW_DAYS = 28


@dataclass
class VisitEvent:
    """一次实际到馆；联票的每张票仍是一次到馆，但带 bundle 标记。"""

    event_id: str
    visit_id: str
    day: date
    museum: str
    event_type: str
    bundle: str | None
    family_min: int
    family_max: int
    verification: str

    @property
    def is_bundle(self) -> bool:
        return self.bundle is not None


@dataclass
class FamilyTrajectory:
    """一个归并家庭在某一种合法归并下的轨迹。"""

    family_id: frozenset[str]
    events: list[VisitEvent] = field(default_factory=list)

    @property
    def independent_events(self) -> list[VisitEvent]:
        return [event for event in self.events if not event.is_bundle]

    @property
    def first_independent(self) -> VisitEvent | None:
        independent = self.independent_events
        if not independent:
            return None
        return min(independent, key=lambda event: (event.day, event.event_id))


def build_visit_events(visits: list[dict]) -> dict[str, VisitEvent]:
    """每条到访记录折叠成一个事件；同时校验联票内部一致性。"""

    events: dict[str, VisitEvent] = {}
    bundle_rows: dict[str, list[dict]] = {}
    for row in visits:
        if row["bundle"]:
            bundle_rows.setdefault(row["bundle"], []).append(row)
        events[row["visit_id"]] = VisitEvent(
            event_id=row["visit_id"],
            visit_id=row["visit_id"],
            day=row["day"],
            museum=row["issuer"],
            event_type=row["event_type"],
            bundle=row["bundle"] or None,
            family_min=row["family_min"],
            family_max=row["family_max"],
            verification=row["verification"],
        )

    for bundle, rows in bundle_rows.items():
        event_types = {row["event_type"] for row in rows}
        if len(event_types) != 1:
            raise ValueError(f"联票 {bundle} 活动类别不一致")
        mins = {row["family_min"] for row in rows}
        maxs = {row["family_max"] for row in rows}
        if len(mins) != 1 or len(maxs) != 1:
            raise ValueError(f"联票 {bundle} 团体家庭范围不一致")
        museums = [row["issuer"] for row in rows]
        if len(museums) != len(set(museums)):
            raise ValueError(f"联票 {bundle} 在同一馆重复使用")

    return events


def event_lookup(events: dict[str, VisitEvent]) -> dict[str, VisitEvent]:
    return {event.visit_id: event for event in events.values()}


def build_trajectories(
    partition: frozenset[frozenset[str]],
    events_by_visit: dict[str, VisitEvent],
) -> list[FamilyTrajectory]:
    trajectories: list[FamilyTrajectory] = []
    for family_visits in sorted(partition, key=lambda group: sorted(group)):
        family_events = [events_by_visit[visit_id] for visit_id in family_visits]
        trajectories.append(
            FamilyTrajectory(
                family_id=family_visits,
                events=sorted(
                    family_events,
                    key=lambda event: (event.day, event.event_id),
                ),
            )
        )
    return trajectories


@dataclass
class Revisit:
    family_id: frozenset[str]
    source_event: VisitEvent
    target_event: VisitEvent
    source_museum: str
    target_museum: str
    lag_days: int


def find_revisits(trajectories: list[FamilyTrajectory]) -> list[Revisit]:
    """找出所有符合 1–28 天窗口的跨馆独立回访。

    基准是家庭的首次**独立**到访；来源与目标都必须是独立访问。
    联票到访（bundle）不产生方向回访，也不作为首次独立到访。
    """

    revisits: list[Revisit] = []
    for trajectory in trajectories:
        independent = sorted(
            trajectory.independent_events,
            key=lambda event: (event.day, event.event_id),
        )
        if not independent:
            continue
        first = independent[0]
        for later in independent[1:]:
            lag = (later.day - first.day).days
            if not (1 <= lag <= REVISIT_WINDOW_DAYS):
                continue
            if later.museum == first.museum:
                continue
            revisits.append(
                Revisit(
                    family_id=trajectory.family_id,
                    source_event=first,
                    target_event=later,
                    source_museum=first.museum,
                    target_museum=later.museum,
                    lag_days=lag,
                )
            )
    return revisits


def coverage_map(coverage_rows: list[dict]) -> dict[str, dict[date, str]]:
    result: dict[str, dict[date, str]] = {}
    for row in coverage_rows:
        result.setdefault(row["museum"], {})[row["day"]] = row["covered"]
    return result


def window_fully_covered(
    coverage: dict[str, dict[date, str]],
    museum: str,
    start: date,
    end: date,
    horizon: date | None = None,
) -> bool:
    """窗口内、且在观测末日 ``horizon`` 之前的每一天都有明确 yes 覆盖。

    出现明确 ``no`` 即判定未走满；``horizon`` 之后没有登记属于“数据
    尚未产生”，不是观测断档，不参与判定。
    """

    if horizon is not None:
        end = min(end, horizon)
    museum_coverage = coverage.get(museum, {})
    day = start
    while day <= end:
        if museum_coverage.get(day) != "yes":
            return False
        day += timedelta(days=1)
    return end >= start


def coverage_gaps(
    coverage: dict[str, dict[date, str]],
    museum: str,
    start: date,
    end: date,
    horizon: date | None = None,
) -> list[tuple[date, str]]:
    """列出窗口内的断档日（明确 no 或缺登记分别标注），截到观测末日。"""

    if horizon is not None:
        end = min(end, horizon)
    museum_coverage = coverage.get(museum, {})
    gaps = []
    day = start
    while day <= end:
        state = museum_coverage.get(day)
        if state != "yes":
            gaps.append((day, state or "unreported"))
        day += timedelta(days=1)
    return gaps


def horizon_of(coverage: dict[str, dict[date, str]]) -> date:
    """覆盖表登记到的最后一天；之后没有数据属于未观测，而非断档。"""

    return max(day for museum in coverage.values() for day in museum)
