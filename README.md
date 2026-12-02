> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 剧场助听设备预借召回

演出无障碍服务前台维护听辅设备可借台账，生成经场次与配件校验的预借候选单。无障碍前台在演出开始前查询颈环和听辅设备。系统按场次、可借数量、可选领取方式和电池工作时长生成候选。

## 快速运行

在工程根目录执行以下命令。Python 使用 3.11，运行只需要标准库。

```sh
PYTHONPATH=src python3 -m loop_lending demo
PYTHONPATH=src python3 -m loop_lending seed
PYTHONPATH=src python3 -m loop_lending request sample_data/request.json
PYTHONPATH=src python3 -m unittest
```

`demo` 单次输出正常请求、增量变更、异常结果和回滚结果，使用临时目录。演示查询为 `neckloop`。前台停用配套包后，返回人工联系建议；库存可借数量没有被改写。

容器启动后可查看服务状态及当前发布版。

```sh
docker compose up -d --build
curl -sf http://127.0.0.1:18202/healthz
curl -sf http://127.0.0.1:18202/routes
curl -sf http://127.0.0.1:18202/api/receivers/reservable \
  -H 'Content-Type: application/json' --data-binary @sample_data/request.json
```

`seed`、`request`、`renew`、`publish`、`rollback`、`health`、`routes`、`serve` 可通过 `python3 -m loop_lending --help` 查看。`--db` 指定持久化位置，默认 `var/catalog.json`。Compose 数据存放在命名卷中，重建服务容器后仍有效。支持具备 pytest 的环境直接执行 `pytest -q`。

持原预借回执查同一句话的续查流程（原入口 `previous` 引用或 `renew` 命令、词典换版裁定、跨版本幂等取回）见 [docs/RENEWAL.md](docs/RENEWAL.md)。

## 使用说明

- [接口、数据和发布约定](docs/SPEC.md)
- [续查回执与词典换版裁定](docs/RENEWAL.md)
- [业务模块与边界操作](docs/DEPTH.md)
- [实际演练步骤](docs/OPERATIONS.md)
- [维护时的隐私与权限约定](docs/ACCESS.md)
