# 跨馆回访的身份区间与联展招商

小型场馆的回访证据、匿名身份关系以及联展招商资料。 `data/` 中的记录均为虚构业务数据。

使用 Python 3.11.2。资料核验仅依赖标准库。

在仓库根目录核验资料格式、键值与关联记录，并跑业务规则测试：

```bash
python3 -m unittest discover -s tests -v
```

输出完整分析（身份归并区间、方向回访、提案评估、独占冲突、审计演练）：

```bash
python3 -m src.analyze
```

各表来源及字段约定见 [资料约定](data-contract.md)，分析口径与结论见
[分析说明](analysis.md)。

## 模块结构

- `src/loader.py`：五张 CSV 的加载、表头/字段校验与类型规范化。
- `src/identity.py`：匿名身份归并。`equivalent` 强制合并、`distinct`
  强制排斥、`possible` 保留多种合法归并；`supersedes` 作废旧链接；
  同一 `bundle` 联票按同一家庭强制等价。按 possible 边的连通分量
  分块枚举，避免全局笛卡尔积。
- `src/visits.py`：到访事件、首次独立到访、1–28 天跨馆回访、联票
  不产生方向回访、覆盖断档与观察窗成熟度。
- `src/engine.py`：提案 cohort 家庭数区间、分方向转化区间、门槛
  保守核对、独占受众占用与组合可支撑性。
- `src/audit.py`：决策留痕、证据更正触发复核、已完结凭证只归档、
  缺口三类归因（覆盖 / 身份结论 / 同一受众已用）。
