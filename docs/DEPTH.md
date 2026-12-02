# 剧场助听设备预借召回业务模块和回归

- 领域为 AI/ML - 搜索与推荐。
- 演出无障碍服务前台由听辅设备可借台账生成经场次与配件校验的预借候选单。
- 状态路径为 器材批次 → 双路召回 → 锁单和停用 → 电池状态 → 预借候选。

## 功能模块

| 模块 | 工作内容 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 器材变更簿 | 器材变更簿 | `/api/receivers/reservable` | `src/loop_lending/receiver_movements/contracts.py` `src/loop_lending/receiver_movements/index_storage.py` `src/loop_lending/receiver_movements/service.py` | `tests/test_receiver_movements.py` |
| M2 预借规格 | 预借规格 | `/api/receivers/reservable` | `src/loop_lending/pickup_intake/contracts.py` `src/loop_lending/pickup_intake/formulation.py` `src/loop_lending/pickup_intake/service.py` | `tests/test_pickup_intake.py` |
| M3 场务双路召回 | 场务双路召回 | `/api/receivers/reservable` | `src/loop_lending/kit_channels/contracts.py` `src/loop_lending/kit_channels/matching.py` `src/loop_lending/kit_channels/service.py` | `tests/test_kit_channels.py` |
| M4 可借与停用核验 | 可借与停用核验 | `/api/receivers/reservable` | `src/loop_lending/borrowing_limits/contracts.py` `src/loop_lending/borrowing_limits/conditions.py` `src/loop_lending/borrowing_limits/service.py` | `tests/test_borrowing_limits.py` |
| M5 电池与周转特征 | 电池与周转特征 | `/api/receivers/reservable` | `src/loop_lending/battery_readiness/contracts.py` `src/loop_lending/battery_readiness/observations.py` `src/loop_lending/battery_readiness/service.py` | `tests/test_battery_readiness.py` |
| M6 大厅优先安排 | 大厅优先安排 | `/api/receivers/reservable` | `src/loop_lending/foyer_queue/contracts.py` `src/loop_lending/foyer_queue/selection.py` `src/loop_lending/foyer_queue/service.py` | `tests/test_foyer_queue.py` |
| M7 预借回执 | 预借回执 | `/api/receivers/reservable` | `src/loop_lending/loan_ticket/contracts.py` `src/loop_lending/loan_ticket/receipt.py` `src/loop_lending/loan_ticket/service.py` | `tests/test_loan_ticket.py` |
| M8 续查回执 | 持原回执同句续查与词典换版裁定 | `/api/receivers/reservable`（`previous` 引用）、`/api/receipts/renew` | `src/loop_lending/renewal_ticket/contracts.py` `src/loop_lending/renewal_ticket/adjudication.py` `src/loop_lending/renewal_ticket/service.py` | `tests/test_renewal_ticket.py` |

## 边界条件与证据

| 类型 | 触发 | 影响 | 处理 | 处理位置 | 测试 |
| --- | --- | --- | --- | --- | --- |
| TRAP-54 | 发布版本与倒排错配 | 变更后历史版误用新倒排 | 按历史版本读取索引并验证回滚 | `src/loop_lending/receiver_movements/index_storage.py` | `tests/test_receiver_movements.py::TestReleaseLedger::test_release_restores_previous_postings` |
| TRAP-45 | Unicode 展开偏移 | 用归一化字符位置切原文 | 保留原始字符区间 | `src/loop_lending/pickup_intake/formulation.py` | `tests/test_pickup_intake.py::TestQueryIntake::test_offsets_point_back_to_original_input` |
| TRAP-53 | 批次内输入顺序变化 | 同一个检索被同批其他记录影响 | 按独立查询评分并确定性打破并列 | `src/loop_lending/kit_channels/matching.py` | `tests/test_kit_channels.py::TestRetrieval::test_permuting_visible_records_keeps_same_order` |
| TRAP-44 | 异常行污染候选 | 无效时钟越过资格筛选 | 逐条掩码和记录原因 | `src/loop_lending/borrowing_limits/conditions.py` | `tests/test_borrowing_limits.py::TestEligibility::test_malformed_dates_are_masked_independently` |
| TRAP-42 | 观察数据发生在请求以后 | 未来记录抬高线上值 | 观测和接收时间同时对齐 | `src/loop_lending/battery_readiness/observations.py` | `tests/test_battery_readiness.py::TestOperationalSignals::test_invalid_source_clock_is_excluded` |
| TRAP-32 | 无效排序数值 | NaN 破坏顺序和 JSON | 在排序前拦截非有限值 | `src/loop_lending/foyer_queue/selection.py` | `tests/test_foyer_queue.py::TestLiveSelection::test_irrelevant_numeric_outlier_does_not_propagate` |
| TRAP-19 | 异常发布中的业务前置条件 | 按正常流程继续下发项目 | 输出领域兜底或对应经核验的备用估算 | `src/loop_lending/loan_ticket/receipt.py` | `tests/test_loan_ticket.py::TestIssuedResult::test_malformed_input_yields_an_auditable_fallback` |
| RENEW-1 | 词典换版改写俗称义 | 原单型号要求被新词典冲掉 | 型号单按原回执发布版词典解析并在当前台账核对型号标记 | `src/loop_lending/renewal_ticket/service.py` | `tests/test_renewal_ticket.py::TestRenewalReceipt::test_model_requirement_survives_dictionary_meaning_change` |
| RENEW-2 | 续查后超时且期间换版 | 重试撞跨版本 409 或重复出单 | 续查独立台账按续查令牌重放，只校主体与内容指纹 | `src/loop_lending/receiver_movements/service.py` | `tests/test_renewal_ticket.py::TestRenewalReceipt::test_timeout_retry_after_version_switch_returns_same_receipt` |
| RENEW-3 | 俗称改指另一配件且原单无型号 | 沿旧义漏新件、沿新义取错件 | 旧回执锚定血缘 + 当前可借重验，新义 cohort 留痕待前台确认 | `src/loop_lending/renewal_ticket/adjudication.py` | `tests/test_renewal_ticket.py::TestRenewalReceipt::test_drift_without_model_anchors_original_lineage` |
| RENEW-4 | 原回执设备已撤下 | 撤下设备被延续进新回执 | 当前发布版记录集与 retired 集合双重过滤并记录原因 | `src/loop_lending/renewal_ticket/adjudication.py` | `tests/test_renewal_ticket.py::TestRenewalReceipt::test_banned_anchor_is_never_listed_in_renewal` |
