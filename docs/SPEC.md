# 工作库接口

矩阵使用输出列号在外、输入列号在内的行表。`shape` 为 `[输出宽度, 输入宽度]`，宽度各为 1–64。基底、激活、贡献向量与比例要求有符号整数。基底输入、激活绝对值最多 `10^12`，单个训练因子和比例最多 `10^9`。工作库保留有符号大整数并按原值执行。

`base` 字段为 `base, shape, rows`，可附 `checkpoint` 立即保存该基底的稠密包。`lane` 字段为 `lane, shape, overlay_slots`，可附 `artifact` 初始化。`ingest` 含 `job, base, shards`，每个 `shard` 含 `shard, rows`，每行含 `key, revision, scale, output, input`。`active:false` 行直接忽略系数及修订，同修订不同有效值令提交回滚。同名分片的无效行以数量记录。`inspect` 接收 `job` 并返回有效数及行列合计。

`export` 接收 `job, tag`，归档完整折入包。`supplied-overlay` 接收 `base, tag, source, left, right`，按输出乘秩、秩乘输入导入外部整数因子。`compare` 接收 `job, tag`，逐项复核外部包可否精确重放该训练任务。`download` 取 `tag` 对应的完整归档。`mount` 接收 `lane, artifact` 和可选的 `expected` 当前代，`restore` 接收 `lane, generation` 和可选的 `expected`，恢复成功后分配新的装载代。`detach` 接收 `lane, tag`，把叠加进程切换到驻留基底指针。

`infer` 接收 `lane, values` 并返回执行的 `artifact, generation, result` 等字段。`infer-batch` 使用 `lane, rows`。`conservation` 使用 `lane, values, cuts`，切分点必须严格向上增加且完整覆盖输入。`open` 接收 `request, lane`。`chunk` 接收 `request, start, values`，输入来自真实执行窗口，空窗、跳跃和冲突重送会失败。`response` 接收 `request` 并返回完整结果及各片段的执行来源，`recheck` 可分别回放历史代上的各片段。

`review` 对已有包进行独立部署前复查，接收 `review, job, artifact` 与可选的 `sample_limit`（1–32）。实际执行每个输入的单位基向量，记录偏离训练折入系数的坐标、观测值和参考值。审阅记录不改动工作进程发布。`review-status` 按 `review` 核对所指制品和当前有效训练贡献。`review-repeat` 用 `review, next` 为同一比较新建一份审阅，保留原报告。

`contribution` 按 `job, key` 查一项有效修订和曾接收的修订来源。`coefficient-diff` 对 `previous, current` 的归档工件比较坐标，`limit` 约束返回见证数。`deployment-inventory` 按 `tag` 给出曾消费工件及仍在消费它的工作进程。`batch-delta` 使用 `first, second, rows` 比较同一批完整输入。`fragment` 使用 `request, coordinate` 查看半开片段覆盖和实际计算回执。`artifact-reviews` 按 `artifact` 汇总尚适用于有效作业的精确报告；`review-compare` 按 `first, second` 比较两份报告，仅在作业有效修订集一致时提供失配数变化。

`review-candidates` 按 `job` 列出当前有效且复查通过的归档包，同一校验和仅出现一次。
