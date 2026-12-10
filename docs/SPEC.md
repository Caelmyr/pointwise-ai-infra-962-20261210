# 工作库接口

矩阵使用输出列号在外、输入列号在内的行表。`shape` 为 `[输出宽度, 输入宽度]`，宽度各为 1–64。基底、激活、贡献向量与比例要求有符号整数。基底输入、激活绝对值最多 `10^12`，单个训练因子和比例最多 `10^9`。工作库保留有符号大整数并按原值执行。

`base` 字段为 `base, shape, rows`，可附 `checkpoint` 立即保存该基底的稠密包。`lane` 字段为 `lane, shape, overlay_slots`，可附 `artifact` 初始化。`ingest` 含 `job, base, shards`，每个 `shard` 含 `shard, rows`，每行含 `key, revision, scale, output, input`。`active:false` 行直接忽略系数及修订，同修订不同有效值令提交回滚。同名分片的无效行以数量记录。`inspect` 接收 `job` 并返回有效数及行列合计。

`export` 接收 `job, tag`，归档完整折入包。`publish` 接收 `job` 与可选的 `release`、`tag`，是训练作业的唯一发布入口：先按有效修订归约出共同定义的精确整数更新 Δ（同 `(key,revision,内容)` 跨副本只计一次、每键取最高修订、所有存活项按有符号外积求和，跨分片正负抵销），再把 Δ 规范分解为恰好 `rank_Q(Δ)` 列的整数叠加因子（确定性、换序/重发/重切分片结果一致），作为该次发布唯一的分发工件 `pub-<job_digest>` 归档。发布原则固定为 **single-exact-overlay**：不向操作者提供格式开关，也不向不同进程发两份更新；逐工作进程按其真实 `shape/base_digest/overlay_slots` 与精确因子秩裁决，合格者经普通 `mount` 装载并记录装载代，不合格者保持已有版本并在发布台账中保存原因。全零 Δ 不产生零秩因子包，发布记为 `zero-base`，各槽位兼容的进程继续使用目录基底。`publish` 返回 `release, principle, principle_detail, format, zero, update{rank,nonzero_coefficients,digest,shape}, artifact(完整归档回执), scope(实际采纳车道), lanes[](含 eligible/adopted/action/generation/artifact/reason/current/active), deferred, retained`。`release` 接收 `{release}` 或 `{job}`（取该作业最近一次发布），回读持久化的选择、工件身份、生效范围、暂缓原因，并合并各车道当前真实装载（`active` 表示当前校验和是否仍是该发布工件）；`releases` 可按 `job` 列出全部发布。发布台账表为 `training_releases` 与 `release_lane_outcomes`，重开数据库可读回；同一 `release` 标识对应不同作业摘要时回滚拒绝，同摘要重发会重新确保合格车道装载且工件身份不变。

`supplied-overlay` 接收 `base, tag, source, left, right`，按输出乘秩、秩乘输入导入外部整数因子。`compare` 接收 `job, tag`，逐项复核外部包可否精确重放该训练任务。`download` 取 `tag` 对应的完整归档。`mount` 接收 `lane, artifact` 和可选的 `expected` 当前代，`restore` 接收 `lane, generation` 和可选的 `expected`，恢复成功后分配新的装载代。`detach` 接收 `lane, tag`，把叠加进程切换到驻留基底指针。

`infer` 接收 `lane, values` 并返回执行的 `artifact, generation, result` 等字段。`infer-batch` 使用 `lane, rows`。`conservation` 使用 `lane, values, cuts`，切分点必须严格向上增加且完整覆盖输入。`open` 接收 `request, lane`，受理时把该车道当前装载代、工件与校验和记为请求的**受理承诺**（`admitted/commitment`）。`chunk` 接收 `request, start, values`，输入来自真实执行窗口，空窗、跳跃和冲突重送会失败；续算片段一律按受理承诺的历史装载代真实执行（即使车道此后已切回基底、升级或数据库重开），合法重送返回原回执且不重复累加。若受理载荷已不可供续算，`chunk` 抛 `COMMITMENT_UNAVAILABLE`（HTTP 409，CLI 结构化错误），请求停在原进度，不会写入跨代片段。`response` 接收 `request` 并返回完整结果及各片段的执行来源；交付前校验全部片段同属受理承诺，混代回执抛 `RECEIPT_CONFLICT`（HTTP 409），因此两代部分和不会被交付；升级前已写齐的同权重历史请求仍按其自身承诺读回。`recheck` 可分别回放历史代上的各片段并核对原回执。

`review` 对已有包进行独立部署前复查，接收 `review, job, artifact` 与可选的 `sample_limit`（1–32）。实际执行每个输入的单位基向量，记录偏离训练折入系数的坐标、观测值和参考值。审阅记录不改动工作进程发布。`review-status` 按 `review` 核对所指制品和当前有效训练贡献。`review-repeat` 用 `review, next` 为同一比较新建一份审阅，保留原报告。

`contribution` 按 `job, key` 查一项有效修订和曾接收的修订来源。`coefficient-diff` 对 `previous, current` 的归档工件比较坐标，`limit` 约束返回见证数。`deployment-inventory` 按 `tag` 给出曾消费工件及仍在消费它的工作进程。`batch-delta` 使用 `first, second, rows` 比较同一批完整输入。`fragment` 使用 `request, coordinate` 查看半开片段覆盖和实际计算回执。`artifact-reviews` 按 `artifact` 汇总尚适用于有效作业的精确报告；`review-compare` 按 `first, second` 比较两份报告，仅在作业有效修订集一致时提供失配数变化。

`review-candidates` 按 `job` 列出当前有效且复查通过的归档包，同一校验和仅出现一次。

## 发布链路回放

`python3 -m projection_port --db <file.sqlite3> replay --case examples/replicas.json`（或 `scripts/replay_chain.sh`）在独立连接的两个阶段中执行完整验收链路并输出逐条检查报告：样例 `[1,3,1,0]` 下 `resident`（1 槽）发布后实得 `[5,15,4,-3]`，`compat`（0 槽）保持基底 `[2,9,4,0]`；分段请求先执行前两列，切回基底并重开库后提交后两列，`response` 仍为 `[5,15,4,-3]`，切后新请求实得 `[2,9,4,0]`；升级前写齐的基底回执可原样领取；秩二更新在 1 槽车道被暂缓、在 4 槽车道无损装载为 `[3,12,4,0]`。报告全部检查通过时退出码为 0，否则为 1。自动化用例见 `tests/test_publish.py` 与 `tests/test_commitment.py`。
