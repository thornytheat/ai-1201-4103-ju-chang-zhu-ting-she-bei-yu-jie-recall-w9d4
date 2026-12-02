# 剧场助听设备预借召回接口与数据

文本和配件标签按名次合并，窗口只使用请求前接收的电池观测。

## 请求与回复

`POST /api/receivers/reservable` 传入 `query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`previous` 和 `options`。`venue` 选择查询区，示例用 `studio`。`options.receiver_pickup_need` 可加边界条件。`receiver_standard_filter` 只能选择发布配置登记的来源。完整可运行请求在 `sample_data/request.json`。

输出结果包含判定时刻、发布版、当前生效版、状态、候选脱落原因与结果凭据。每个 `receiver_locker` 都指向明确的行版本。业务测量字段可随记录携带 `battery_charge_pct`、`duration_charge_minutes`、`assistive_channel_count`、`collection_walk_seconds`。额外计算值 `usable_minutes` 的单位是 `minutes`，并注明规则版本和参与计算的观察批次。

搜索尽量使用发布版与请求时刻确定的输入。相同请求标识携带不同内容或跨当前版本重放时返回 409。分页游标随目录版本失效。问答引用以 Unicode 字符位置切取原文。

## 发布与查询状态

持久化采用加锁、写入临时文件并同步后原子替换的 JSON。`base` 控制预期版本，`operation_id` 使写入可重试。`upsert` 写入完整行，`remove` 从目录中撤下，`ban` 是不可由回滚恢复的撤销。`settings` 是合并进版本配置的完整顶层字段集合。普通有效窗口统一使用左闭右开区间。`POST /api/rollbacks` 需要 `base`、`to` 与 `operation_id`，回滚生成新版本。

`GET /healthz` 返回就绪状态和版本。`GET /routes` 返回已启用接口。读取请求须用 `application/json`，变更通过环境变量配置的操作员凭据授权。成功为 200，校验错误包含 `error` 与 `message`，过期游标和状态冲突为 409。

## 续查回执

观众持原预借回执查同一句话时，可在原入口请求中携带 `previous`（原回执 `request_id` 或 `receipt` 指纹；也接受 `renewal_of`、`original` 等同义引用字段），或调用 `POST /api/receipts/renew`（别名 `/api/renewals`、`/api/receivers/renew`，请求体同检索请求，`query` 可省略并沿用原句）。续查响应在标准回执之外带 `receipt_kind="renewal-recheck"`、`renewal_of` 与 `renewal` 裁定块，约定与不变量见 [RENEWAL.md](RENEWAL.md)。

续查令牌（续查请求自身的 `request_id`）记录在数据簿 `renewals` 台账：相同主体与相同请求内容在任何目录版本下重放都返回同一份续查回执；同一令牌不同内容返回 409 `renewal-id-in-use`；引用的原回执不存在返回 404 `original-receipt-not-found`。续查始终按当前发布版评估目录，`remove`/`ban` 撤下的行不会出现在续查条目里；原单含型号时按原回执发布版的词典解释锁定型号。
