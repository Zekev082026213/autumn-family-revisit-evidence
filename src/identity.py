"""匿名身份归并：等价、候选与排斥。

身份单元为 ``(issuer, era, token)``，由到访记录承载。
``equivalent`` 是经核验的强制合并；``distinct`` 是经核验的强制排斥；
``possible`` 仅提供候选，在不与强制关系冲突时可合可分，因此合法归并
通常不止一种。被后报记录 ``supersedes`` 指向的旧链接作废。

同一 ``bundle`` 联票内的到访属于同一次访问、同一个实际家庭，按强制
等价处理，但它不产生任何先后方向上的回访。
"""

from __future__ import annotations

from dataclasses import dataclass, field


class IdentityConflictError(ValueError):
    """equivalent 与 distinct（或同一 bundle 内的硬排斥）无法同时成立。"""


class _UnionFind:
    def __init__(self, members: list[str]) -> None:
        self._index = {member: i for i, member in enumerate(members)}
        self._parent = list(range(len(members)))

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(self._index[a]), self.find(self._index[b])
        if ra != rb:
            self._parent[rb] = ra

    def groups(self) -> dict[int, list[str]]:
        result: dict[int, list[str]] = {}
        for member, i in self._index.items():
            result.setdefault(self.find(i), []).append(member)
        return result


@dataclass
class IdentityModel:
    visits: list[dict]
    links: list[dict]
    forced_components: list[frozenset[str]]
    visit_component: dict[str, int]
    distinct_pairs: set[tuple[int, int]]
    possible_edges: set[tuple[int, int]]
    superseded_links: set[str]
    active_links: list[dict] = field(default_factory=list)

    @property
    def partitions(self) -> list[frozenset[frozenset[str]]]:
        """全部合法归并；仅在分量很小时可行，否则用 :meth:`partition_blocks`。"""

        blocks = self.partition_blocks()
        if len(blocks) > 1:
            raise ValueError(
                "possible 边存在多个独立连通分量，全量笛卡尔枚举不可行；"
                "请改用 partition_blocks() 分别处理"
            )
        return blocks[0] if blocks else [
            frozenset(self.forced_components)
        ]

    def possible_components(self) -> list[set[int]]:
        """possible 边形成的连通分量（含孤立节点）。"""

        parent = list(range(len(self.forced_components)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for a, b in self.possible_edges:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        groups: dict[int, set[int]] = {}
        for node in range(len(self.forced_components)):
            groups.setdefault(find(node), set()).add(node)
        return list(groups.values())

    def partition_blocks(
        self, cap: int = 4096
    ) -> list[list[frozenset[frozenset[str]]]]:
        """每个 possible 连通分量独立枚举其合法归并。

        返回与 :meth:`possible_components` 对齐的分块列表；没有 possible
        边的孤立分量只产生一种归并（分量自身）。
        """

        blocks: list[list[frozenset[frozenset[str]]]] = []
        for nodes in self.possible_components():
            internal_edges = {
                edge for edge in self.possible_edges
                if edge[0] in nodes and edge[1] in nodes
            }
            internal_distinct = {
                pair for pair in self.distinct_pairs
                if pair[0] in nodes and pair[1] in nodes
            }
            if not internal_edges:
                blocks.append([
                    frozenset({self.forced_components[next(iter(nodes))]})
                ])
                continue
            ordered_nodes = sorted(nodes)
            remap = {node: local for local, node in enumerate(ordered_nodes)}
            local_edges = {
                (remap[a], remap[b]) for a, b in internal_edges
            }
            local_distinct = {
                (remap[a], remap[b]) for a, b in internal_distinct
            }
            local = enumerate_partitions(
                [self.forced_components[node] for node in ordered_nodes],
                local_distinct,
                local_edges,
            )
            if len(local) > cap:
                raise ValueError(
                    f"连通分量合法归并数 {len(local)} 超过上限 {cap}"
                )
            blocks.append(local)
        return blocks


def build_identity_model(visits: list[dict], links: list[dict]) -> IdentityModel:
    visit_ids = [row["visit_id"] for row in visits]
    uf = _UnionFind(visit_ids)

    superseded_ids = {row["supersedes"] for row in links if row["supersedes"]}
    active = [row for row in links if row["link_id"] not in superseded_ids]

    # 同一联票 bundle 内的到访是同一次访问、同一个实际家庭，强制等价。
    bundle_members: dict[str, list[str]] = {}
    for row in visits:
        if row["bundle"]:
            bundle_members.setdefault(row["bundle"], []).append(row["visit_id"])
    for members in bundle_members.values():
        for other in members[1:]:
            uf.union(members[0], other)

    for row in active:
        if row["relation"] == "equivalent":
            uf.union(row["left_visit"], row["right_visit"])

    raw_groups = uf.groups()
    forced_components = [frozenset(members) for members in raw_groups.values()]
    visit_component: dict[str, int] = {}
    for component_id, members in enumerate(forced_components):
        for visit_id in members:
            visit_component[visit_id] = component_id

    distinct_pairs: set[tuple[int, int]] = set()
    possible_edges: set[tuple[int, int]] = set()

    def pair_of(row: dict) -> tuple[int, int]:
        a = visit_component[row["left_visit"]]
        b = visit_component[row["right_visit"]]
        return (a, b) if a < b else (b, a)

    for row in active:
        pair = pair_of(row)
        if row["relation"] == "distinct":
            if pair[0] == pair[1]:
                raise IdentityConflictError(
                    f"硬排斥 {row['link_id']} 与强制等价关系冲突"
                )
            distinct_pairs.add(pair)
        elif row["relation"] == "possible" and pair[0] != pair[1]:
            possible_edges.add(pair)

    # 与硬排斥同对的候选边永远无法采纳，直接剔除。
    possible_edges = {
        pair for pair in possible_edges if pair not in distinct_pairs
    }

    return IdentityModel(
        visits=visits,
        links=links,
        forced_components=forced_components,
        visit_component=visit_component,
        distinct_pairs=distinct_pairs,
        possible_edges=possible_edges,
        superseded_links=superseded_ids,
        active_links=active,
    )


def enumerate_partitions(
    forced_components: list[frozenset[str]],
    distinct_pairs: set[tuple[int, int]],
    possible_edges: set[tuple[int, int]],
) -> list[frozenset[frozenset[str]]]:
    """枚举所有合法归并。

    每个强制分量视为一个节点；只能沿 ``possible_edges`` 合并，且合并后
    的族不能包含任何 ``distinct_pairs``。用 DFS 枚举候选边的采纳/不采纳，
    并以并查集维护传递闭包。
    """

    edges = sorted(possible_edges)
    component_count = len(forced_components)
    results: set[frozenset[frozenset[str]]] = set()

    def find(parent: list[int], i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def violates_distinct(parent: list[int]) -> bool:
        for a, b in distinct_pairs:
            if find(parent, a) == find(parent, b):
                return True
        return False

    def materialize(parent: list[int]) -> frozenset[frozenset[str]]:
        groups: dict[int, set[str]] = {}
        for node, component in enumerate(forced_components):
            root = find(parent, node)
            groups.setdefault(root, set()).update(component)
        return frozenset(frozenset(members) for members in groups.values())

    def dfs(position: int, parent: list[int]) -> None:
        if position == len(edges):
            if not violates_distinct(parent):
                results.add(materialize(parent))
            return

        a, b = edges[position]
        # 不采纳这条候选边。
        dfs(position + 1, parent)
        # 采纳：合并后若触发硬排斥则该分支不合法。
        ra, rb = find(parent, a), find(parent, b)
        if ra != rb:
            merged = parent.copy()
            merged[rb] = ra
            if not violates_distinct(merged):
                dfs(position + 1, merged)

    dfs(0, list(range(component_count)))
    return sorted(
        results,
        key=lambda partition: sorted(tuple(sorted(group)) for group in partition),
    )
