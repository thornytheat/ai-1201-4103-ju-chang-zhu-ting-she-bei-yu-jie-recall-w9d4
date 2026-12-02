# 续查回执：持原预借回执查同一句话

观众凭前台已出具的预借回执（`POST /api/receivers/reservable` 的响应，含
`request_id` 与 24 位 `receipt` 指纹）再次查询同一句话时，前台仍走**原入口**
（同一检索端点 `/api/receivers/reservable` 与同一个 `request`/`renew` CLI），
由续查模块出具 `receipt_kind = "renewal-recheck"` 的续查回执。

## 请求引用

原入口请求在常规字段之外携带任一原回执引用即可触发续查：

- `previous`：原回执的 `request_id`（SPEC 已登记字段，首选）；也接受原回执 `receipt` 指纹，台账按指纹反查；
- 同义写法：`renewal_of`、`recheck_of`、`original_request_id`、`original_receipt_id`、
  `original_receipt`、`receipt_id`、`receipt`、`original`、`renewal`，值为令牌字符串
  或 `{"request_id": ...}` / `{"receipt": ...}` 对象。

专用续查端点 `POST /api/receipts/renew`（别名 `/api/renewals`、
`/api/receivers/renew`）接受同样的引用；省略 `query` 时自动沿用原回执留存的原句。
CLI：`PYTHONPATH=src python3 -m loop_lending --db var/catalog.json renew <请求 JSON>`。

续查请求自身的 `request_id` 是续查幂等令牌；同一令牌携带不同内容或不同调用主体
返回 `409 renewal-id-in-use`；引用的原回执不存在返回 `404 original-receipt-not-found`。

## 六条业务不变量

| 演练约定 | 实现位置 | 回归 |
| --- | --- | --- |
| 原入口出续查回执并回链原单 | `portal.py::PersonalAudioKitDesk.search/renew`、`renewal_ticket/service.py` | `tests/test_renewal_ticket.py::TestRenewalReceipt::test_renewal_uses_original_entry_and_links_original_receipt` |
| 词典换版不得使原单型号要求失效 | 原单含数字型号词元时，按**原回执发布版的词典**解析同句，再在当前台账上逐行核对型号标记（`renewal.ruling = model-requirement-preserved`） | `...::test_model_requirement_survives_dictionary_meaning_change` |
| 已撤下设备不得进入新回执 | 续查一律以当前 `head` 发布版评估；`remove` 弹出的行与 `ban` 的永久撤回集合都在组合前后双重过滤，锚点缺失写入 `renewal.excluded_original` | `...::test_banned_anchor_is_never_listed_in_renewal` / `test_removed_anchor_is_never_listed_in_renewal` |
| 超时后换版重试取回原回执、不重复出单 | 续查台账 `book["renewals"]` 按续查 `request_id` 持久化，重放只校主体与内容指纹，**不绑定出单时的目录版本**；新进程与并发重试共享同一回执 | `...::test_timeout_retry_after_version_switch_returns_same_receipt` / `test_concurrent_renewal_retries_share_one_persisted_receipt`、`TestRenewalHttp::test_renewal_over_original_route_survives_version_switch_over_http` |
| 俗称改指另一种配件的换版探测 | `adjudication.detect_dictionary_drift` 用原句在新旧两版别名表上逐短语比对展开，输出 `renewal.dictionary.drift`（含 `old_meaning`/`new_meaning`/`changed`） | `...::test_dictionary_drift_is_detected_between_releases` |
| 原单无型号时按旧回执与眼下可借器材裁定 | 默认 `renewal_policy=anchor`：主回执 = 旧回执锚定且当前仍可选中的同血缘行（按原回执顺序，标记 `carried-original`）+ 旧义同血缘在借件（`legacy-meaning`）；改义后的新配件只进入 `renewal.drift_candidates` / `renewal.new_meaning_items` 供前台确认，不自动替换。`renewal_policy=merge` 时把新义 cohort 按锚点之后并入。锚点全部不可借时回执降为 `contact-front-desk` 并附人工联系建议 | `...::test_drift_without_model_anchors_original_lineage` / `test_drift_when_anchors_gone_escalates_with_both_cohorts` |

## 续查回执结构

在标准预借回执字段（`state`、`items`、`release`、`live_release`、`reasons`、
`handoff`、`receipt` 等）之上增加：

- `receipt_kind = "renewal-recheck"`、`receipt_type = "renewal"`、`is_renewal = true`、`followup = true`；
- `renewal_of`：`{request_id, receipt, release}` 回链原预借回执；
- `renewal`：裁定块，含 `ruling`（`same-dictionary-continuation` /
  `model-requirement-preserved` / `dictionary-drift-adjudicated`）、`policy`、
  `dictionary`（两版发布号与漂移明细）、`model_terms`、`carried`、`legacy_cohort`、
  `new_meaning_cohort`、`drift_candidates`、`new_meaning_items`、
  `excluded_original`、`lineage_summary`、可选 `attention`；
- 每个条目额外带 `renewal_lineage`（`rechecked` / `carried-original` /
  `legacy-meaning` / `new-meaning` / `model-locked`），新义条目带
  `renewal_newly_listed`。

续查不预留库存（与预借候选单一致，`stock_reserved=false`）；所有条目仍指向
明确的当前行版本 `row_version`，证据的 `rules_revision` 跟随实际评估使用的
当前发布版。
