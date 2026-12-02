# 剧场助听设备预借召回运行演练

当演出无障碍服务前台验证一次变更时，先用命令行运行 `PYTHONPATH=src python3 -m loop_lending demo`，核对初始回执和异常回执的 `release` 与 `state`。正常请求为 `neckloop`。前台停用配套包后，返回人工联系建议；库存可借数量没有被改写。

随后启动容器并调用 `/api/receivers/reservable`。用样例请求确认当前版本和 `receiver_locker`，再用管理员凭据发布 `sample_data/amendment.json`。正常场景返回 `preloan-offered`。样例事故后预期状态为 `contact-front-desk`，恢复请求预期为 `preloan-offered`。

完成时，检查正常与事故状态的原因和观测版本都能对账。重新启动同一数据目录，确认服务继续读取最后版本。遇到 409 时先读取 `/healthz`，审查操作的版本与标识再决定重试。
