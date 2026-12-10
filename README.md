# Projection Port · 投影层权重交付

本地直接运行，使用 Python 3.11 标准库。

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m projection_port --db /tmp/projection.sqlite3 demo
PYTHONPATH=src python3 -m projection_port bench --size 128 --rounds 15
PYTHONPATH=src python3 -m projection_port fuzz --rounds 160 --seed 138
# 完整发布 + 跨代分段请求验收链路（26 项检查，含重开库与超槽位交付）
scripts/replay_chain.sh
```

已有 pytest 的环境也可运行 `pytest -q`。`demo` 签发并装载样例的稠密检查点，输出实际预测和装载回执。`bench` 用实测微批时延和峰值内存记录推理基线。`fuzz` 在独立工作库中重切训练分片并重切输入激活。

## 训练作业发布流程

`examples/replicas.json` 是自洽样例：基底为对角阵，两个车道 `compat`（0 因子槽）与 `resident`（1 因子槽）都先驻留基底；作业 `day-shards` 的有效净更新是一个秩一修正（`echo` 与 `compensate` 跨分片正负抵销，`correction` 修订 1 由 east/north 同内容重送只计一次）。

```sh
DB=/tmp/projection.sqlite3
PYTHONPATH=src python3 -m projection_port --db $DB call base @examples/base.json
PYTHONPATH=src python3 -m projection_port --db $DB call lane @examples/lane-compat.json
PYTHONPATH=src python3 -m projection_port --db $DB call lane @examples/lane-resident.json
PYTHONPATH=src python3 -m projection_port --db $DB call ingest @examples/job.json
PYTHONPATH=src python3 -m projection_port --db $DB call publish '{"job":"day-shards"}'
PYTHONPATH=src python3 -m projection_port --db $DB call infer '{"lane":"resident","values":[1,3,1,0]}'
# => [5,15,4,-3]，artifact=pub-<job_digest>，format=overlay，generation=2
PYTHONPATH=src python3 -m projection_port --db $DB call infer '{"lane":"compat","values":[1,3,1,0]}'
# => [2,9,4,0]，compat 因 0 槽无法装载秩一因子而保持基底，原因已持久化
PYTHONPATH=src python3 -m projection_port --db $DB call release '{"job":"day-shards"}'
```

`examples/replicas.json` 是完整工作台用例（base+lanes+job 一体），上面的 `base/lane/job` 片段可由它拆出；`scripts/replay_chain.sh` 会自动完成拆分等价的装载、发布、分段、切换、重开与超槽位验证。

发布原则固定为**一个训练作业一次发布、只出一个可独立装卸的精确叠加工件**：净 Δ 经规范整数秩分解编码为最小秩因子包，按每个工作进程的真实槽位/形状/基底逐车道无损裁决；能装的经 `mount` 装载，不能装的继续使用已有版本并保存暂缓原因。全零更新直接沿用原基底。撤回用 `detach`（叠加进程回到驻留基底指针）或 `restore <lane> <generation>`。原有的 `export` 稠密折入与 `supplied-overlay` 外部因子包操作保持不变。HTTP 入口同样可用：`POST /api/publish`、`POST /api/release`、`POST /api/releases`。

分段请求在 `open` 时锁定受理权重；随后即使把车道切回基底、重启进程，`chunk` 的续算仍在受理代上真实执行，完整结果保持受理时语义（样例链路为 `[5,15,4,-3]`）。载荷不可续算时 `chunk` 返回 `COMMITMENT_UNAVAILABLE`（HTTP 409）；混代回执不会经 `response` 交付（`RECEIPT_CONFLICT`），升级前的同权重历史回执仍可正常读回。完整链路回放：`scripts/replay_chain.sh`（等价于 `python3 -m projection_port --db <file> replay`）；自动化用例在 `tests/test_publish.py` 与 `tests/test_commitment.py`。

## 操作工作库

```sh
PYTHONPATH=src python3 -m projection_port --db /tmp/projection.sqlite3 call infer @examples/activation.json
PYTHONPATH=src python3 -m projection_port --db /tmp/projection.sqlite3 call inspect '{"job":"day-shards"}'
PYTHONPATH=src python3 -m projection_port --db /tmp/projection.sqlite3 serve
```

`/healthz` 查询健康状态，`/routes` 列出业务入口。HTTP 业务请求统一接受 `POST /api/<operation>`，请求体与 CLI `call` 一致。格式、读写和历史代数见 `docs/SPEC.md`。

```sh
curl -s -H 'Content-Type: application/json' --data @examples/activation.json http://127.0.0.1:20490/api/infer
```

## 可选容器部署

`docker compose up --build` 启动单独的 `app` 容器，工作库写入命名卷。`docker compose down` 停服务。
