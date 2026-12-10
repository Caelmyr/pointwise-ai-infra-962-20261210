# Projection Port · 投影层权重交付

本地直接运行，使用 Python 3.11 标准库。

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m projection_port --db /tmp/projection.sqlite3 demo
PYTHONPATH=src python3 -m projection_port bench --size 128 --rounds 15
PYTHONPATH=src python3 -m projection_port fuzz --rounds 160 --seed 138
```

已有 pytest 的环境也可运行 `pytest -q`。`demo` 签发并装载样例的稠密检查点，输出实际预测和装载回执。`bench` 用实测微批时延和峰值内存记录推理基线。`fuzz` 在独立工作库中重切训练分片并重切输入激活。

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
