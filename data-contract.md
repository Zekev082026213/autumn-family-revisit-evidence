# 资料约定

CSV 采用 UTF-8 编码。日期使用年、月、日，数值以十进制表示。字段为空表示来源未提供该项或该项不适用，含义以表约定为准。

标识单位是 issuer、era、token 的组合；visit_id 区分实际来到场馆的家庭票使用。可确认的实际家庭数有上下界。回访是首次完成的独立访问之后第 1 至 28 个自然日内跨馆完成的独立访问，活动到期后的 28 天内须有目标馆覆盖。联票同次访问的 bundle 一致，不能自身作先后。匿名关系为 equivalent、possible 或 distinct，后报复核以 Supersedes 指到前一条记录。
赞助独占的对象是 evidence_window 和报名事件中的首次入馆家庭。同一轮提案按最低可支撑人数检查，已核准的独占使用 approvals；已完结以前的凭证只作归档。比较支持量按独立家庭计，方向回访可分别列。

## 文件来源

- `visits.csv`。匿名家庭到访、联票关联及团体实际家庭数范围。 记录键为 `visit_id`。
- `identity_links.csv`。可使用关系与后续确认，不含可识别原始身份。 记录键为 `link_id`。
- `coverage.csv`。各馆营业覆盖。 记录键为 `museum`、`day`。
- `proposals.csv`。联展招商原申请的首次来访范围及独占最低人数。 记录键为 `proposal`。
- `approvals.csv`。形成承诺时的独占证据范围，可查当时的材料。 记录键为 `approval`。
