# 潮谱 · 水写布课堂笔迹消退接席

槐井水写班把可重复使用的水写布分成独立练习条。助教过去按整张布估计何时可以换组，观察课结束时尚未消退的笔迹容易被漏算，临近条区的湿痕还会重新漫进空出的试写区。潮谱按条区预测笔迹消退、隔开跨界湿痕并记录后一组接席。布料、分组、可见度和等待记录均为合成数据。

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:18496/health
docker compose exec -T backend python -m scripts.seed_demo
```

网关、API、数据库端口为 18496、19496、17996。HTTP 契约见 `/openapi.json`。Nginx、FastAPI、worker、PostgreSQL 和 Redis 均有探活。端口、JWT、数据库密码和 seed 开关在 `.env`。

| 角色 | 演示密码 | 工作 |
|---|---|---|
| operator | `operator-hexin-demo` | 按条区开轮次，登记观察和隔条 |
| admin | `admin-hexin-demo` | 核对下一组和最新合格的消退记录后确认接席 |
| viewer | `viewer-hexin-demo` | 查询布条、等待概率、复查与交接 |

## 一轮练习

1. 09:00，查看同张布 `CLOTH-7` 的南、北区，各自记录排队和观测。北侧轮次 `WRITING-067` 绑定接收组 `GROUP-A04`。
2. 09:06，用 164 条参考估计达到 75% 消退概率的最早分钟。早于该刻的见证被拒。
3. 到建议时间，助教发现邻条湿痕跨界。工单回到复查，同条不能重排。
4. 助教安装模拟隔条 `DIV-STRIP-067`，并在隔开后再测三点对比值 71、78、75。合格后进入待接席。
5. 下一组人员编号出错时系统拒绝接席。管理员核对 `GROUP-A04` 后确认，北条释放。

模型把右删失历史展开成每分钟前仍未消退的人时行，逻辑回归估计离散风险，以 (1-\prod(1-h)) 输出消退累积概率。输入为观察分钟、布纹、通风和笔迹层数。右删失样本到退出为止保留风险行，退出刻不记消退事件。预测仅给出最早观测，实际交接还需同条区和同接收组核验。跨湿区的观测必须补隔条并在隔开后的另一分钟复测。

## 可兑现接席安排（校准门控）

接席表不再只看模型置信度。`GET /water-turns/arrangements`（别名 `/water-turns/schedule`、`/plans`、`/handoff-plans`）从预约入口读取当天各班（`zone_turns.created_at` 当日），结合 164 条历史复查与各班最近一次笔迹复测，逐班给出安排项：

- `forecast`：模型曲线上最早累积消退概率 ≥ 0.75（七成五把握）的分钟与置信度；
- `batch`：与本班同布纹 / 同通风 / 同层数的同批历史，到候选分钟已**确认真干净**的条数、样本数与比例（右删失、未消退保守计为未干净）；
- `gates`：模型门控与同批历史门控（`clean_rate ≥ 0.60`，至少六成真干净）必须同时通过；
- `disposition`：`committable`（可兑现）、`ready`（物理复测已合格）、`uncertain`（证据不足）、`dry_cloth`、`cancelled`、`changed`、`handed`、`unsupported`；`feasible_minute` 给出两门同时满足的最早分钟，`actions` 给出出路。

题面锚点（`STRIP-DENSE` 密织、关窗、四层、第 6 分钟）正是校准缺口：模型在第 6 分钟给 `p=0.8066`（八成把握），而同批 8 条历史第 6 分钟只有 4 条真干净（`0.50`），门控判 `uncertain`；顺延到第 7 分钟同批为 `6/8=0.75` 且模型 `p=0.897`，双门控通过。`GET /water-turns/calibration?weave=dense&vent_open=false&stroke_layers=4&minute=6` 可复算这一对照。

没把握的班次可走两条出路（均为 operator）：

- `POST /water-turns/{id}/defer`（别名 `/postpone`、`/reschedule`）：顺延；省略 `minute` 时自动取双门控最早分钟，并回显目标分钟的同批证据；
- `POST /water-turns/{id}/dry-cloth`（别名 `/dry_cloth`、`/switch-dry`）：换干布，安排立即转为 `dry_cloth` 可兑现。

原预约始终可经 `GET /water-turns/{id}` 回读，字段不被动作改写；`turn_actions` 只追加动作日志，详情中含 `actions` 与最新 `arrangement_snapshot`。

## 确认幂等与换班/撤班留痕

- `POST /water-turns/{id}/accept`（admin）与别名 `POST /water-turns/{id}/confirm`（admin/operator，仍受“测量人与确认人必须不同”约束）共用幂等交付：`zone_transfers.booking_id` 主键 + 预约行 `FOR UPDATE` 串行化 + 已存在记录回放。两个助教同时提交同表确认只落一笔（后到者读到 `handed` 后回放同一接席记录，响应带 `idempotent_replay=true`），任意重试不新增；已接席后改提别的接收组返回 409。
- `POST /water-turns/{id}/cancel`（别名 `/withdraw`）撤班：开放班次置 `cancelled` 并释放条区唯一占用；`POST /water-turns/{id}/change`（别名 `/transfer`、`/swap`）换班：原班次冻结为 `changed`，派生 `CHG-{原id}-{随机}` 新班次并以 `change_of` 回指。两种操作都不删除、不改写 `fading_checks`、`contrast_marks`、`cloth_dividers`、`wait_probabilities`、`zone_transfers`；已开始练习（含已接席）的班次保留原接席记录。

迁移 `050_arrangements_lifecycle.sql` 增加 `created_at`、`dry_cloth`、`change_of`、`turn_actions`、`handoff_arrangements`，并扩展状态与建议分钟域。

## 性能与测试

批量排程是单进程纯计算：模型每进程按历史摘要缓存一次，16 个协变量组合的 12 分钟曲线向量化复用，批次内逐班只做查表与门控。`python -m scripts.bench_arrangements --classes 120 --rounds 100` 输出 120 班批次 p50/p95/p99（单进程、`OPENBLAS_NUM_THREADS=1` 下冷拟合 p95 约 3ms、热缓存 p95 约 1ms，远低于 200ms 上限）。`pytest tests/` 运行不依赖数据库的引擎规格测试（含锚点门控与 120 班 p95 断言）。

`/zones/{code}` 读条区，`/water-turns` 管预约、隔条、复查、安排与确认。五组迁移保存券、曲线、笔迹复测、接席与安排留痕。可本地安装 `backend/requirements.txt`，配置 PostgreSQL 与 Redis，使用 `uvicorn main:app`、`python -m core.queue_worker`。许可证见 `LICENSE`。
