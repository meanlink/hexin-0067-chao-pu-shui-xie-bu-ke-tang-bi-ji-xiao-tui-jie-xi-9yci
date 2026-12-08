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

`/zones/{code}` 读条区，`/water-turns` 管预约、隔条、复查和确认。四组迁移保存券、曲线、笔迹复测及接席。可本地安装 `backend/requirements.txt`，配置 PostgreSQL 与 Redis，使用 `uvicorn main:app`、`python -m core.queue_worker`。许可证见 `LICENSE`。
