"""加载与基础校验 data/ 下的五张 CSV。

仅依赖标准库。所有记录以字典列表返回，日期统一转为 ``datetime.date``。
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

TABLE_FIELDS = {
    "visits": [
        "visit_id", "issuer", "era", "token", "day", "event_type",
        "bundle", "family_min", "family_max", "verification",
    ],
    "identity_links": [
        "link_id", "left_visit", "right_visit", "relation",
        "supersedes", "registered_at",
    ],
    "coverage": ["museum", "day", "covered", "reason"],
    "proposals": [
        "proposal", "source_museum", "target_museums", "cohort_lo",
        "cohort_hi", "event_type", "min_families", "exclusive",
    ],
    "approvals": [
        "approval", "proposal", "scope_facts", "evidence_window",
        "state", "decided_at",
    ],
}

RELATIONS = {"equivalent", "possible", "distinct"}


def parse_day(text: str) -> date:
    return date.fromisoformat(text)


def load_table(name: str, data_dir: Path | None = None) -> list[dict]:
    directory = data_dir or DATA_DIR
    with (directory / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != TABLE_FIELDS[name]:
            raise ValueError(f"{name}.csv 表头与约定不符: {reader.fieldnames}")
        rows = []
        for raw in reader:
            if any(value is None for value in raw.values()):
                raise ValueError(f"{name}.csv 存在多余列或字段缺失: {raw}")
            rows.append(raw)
    return rows


def load_all(data_dir: Path | None = None) -> dict[str, list[dict]]:
    tables = {name: load_table(name, data_dir) for name in TABLE_FIELDS}
    _normalize(tables)
    return tables


def _normalize(tables: dict[str, list[dict]]) -> None:
    for row in tables["visits"]:
        row["day"] = parse_day(row["day"])
        row["family_min"] = int(row["family_min"])
        row["family_max"] = int(row["family_max"])
        row["identity"] = (row["issuer"], row["era"], row["token"])
        row["bundle"] = row["bundle"] or None
    for row in tables["identity_links"]:
        row["registered_at"] = parse_day(row["registered_at"])
        row["supersedes"] = row["supersedes"] or None
        if row["relation"] not in RELATIONS:
            raise ValueError(f"未知关系类型: {row['relation']}")
    for row in tables["coverage"]:
        row["day"] = parse_day(row["day"])
    for row in tables["proposals"]:
        row["cohort_lo"] = parse_day(row["cohort_lo"])
        row["cohort_hi"] = parse_day(row["cohort_hi"])
        row["min_families"] = int(row["min_families"])
        row["target_museums"] = tuple(
            museum for museum in row["target_museums"].split("|") if museum
        )
    for row in tables["approvals"]:
        row["decided_at"] = parse_day(row["decided_at"])
        lo, hi = row["evidence_window"].split("/")
        row["window_lo"] = parse_day(lo)
        row["window_hi"] = parse_day(hi)
        row["scope_museum"], row["scope_event"] = row["scope_facts"].split(":")
