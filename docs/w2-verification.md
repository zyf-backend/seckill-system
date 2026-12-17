# W2 + W3 验证记录（逻辑层）

> 验证时间：2026-12-15
> 环境：MySQL 8.4.9（本地）+ fakeredis 2.41（Lua 由 lupa 执行真实 Lua 语义）
> 说明：本机 Docker 守护进程无法启动（WSL `E_ACCESSDENIED`），故未跑真实 Redis/RabbitMQ 压测；
>      先用 fakeredis + 假发布器把 W2/W3 的并发正确性、幂等性验证干净，
>      真实压测数字待中间件就绪后补。

## 测试结果：10 passed

```
python -m pytest tests -v

tests/test_w2.py
  test_seckill_success                        PASSED
  test_one_user_one_order                     PASSED
  test_no_oversell_under_concurrency          PASSED
  test_rate_limit                             PASSED
tests/test_w3.py
  test_idempotent_message                     PASSED
  test_duplicate_user_different_request_id    PASSED
  test_async_endpoint_publishes_without_db_write  PASSED
  test_async_result_polling                   PASSED
  test_publish_failure_rolls_back             PASSED
  test_core_no_oversell                       PASSED

10 passed
```

### 并发正确性（关键）

| 项目 | 值 |
|---|---|
| 并发用户数 | 120 |
| 活动库存 | 100 |
| 成功下单 | **100** |
| 售罄拒绝 | 20 |
| 落库订单数 | **100** |
| Redis 剩余库存 | **0** |
| **超卖** | **0** |

对照 W1 基线：833 次请求 → 126 单成功 → 库存 100 → **超卖 26 件**。

## ⚠️ 测试抓到的一个真 bug（写进面试素材）

把 W2 的代码重构成 `seckill_core.py` 公共模块后，重跑并发测试：

```
成功 110 / 售罄 10 / 落库订单 110     ← 为什么超卖了 10 件？
```

**原因**：售罄分支（Lua 返回 `-1`）也调了统一的 `rollback()`，
而 `rollback()` 里有 `INCR stock`。**可这条分支 Lua 根本没扣过库存**——
于是每有一次"已售罄"拒绝，就把库存凭空加回去 1 件。
10 个被拒的请求 → 库存还回 10 件 → 又从 10 个人那多卖了 10 单。

**修复**：把"退名额"和"还库存"拆成两个函数：

- `release_user()` —— 只 `SREM` 退名额，用于**没扣过库存**的失败分支（售罄 / 未预热）
- `rollback()` —— `INCR` + `SREM`，用于**扣过库存**之后失败（落库失败 / 发 MQ 失败）

**教训一句话**：回滚操作必须和"之前到底扣没扣"严格配对，否则少卖变超卖。
这个 bug 只靠 `pytest` 的并发用例才抓得到——也是"为什么要写测试"的实证。

## W2 相对 W1 的改动

| 问题 | W1 基线 | W2 |
|---|---|---|
| 超卖 | `remaining_stock -= 1` 读-改-写 | Lua `DECRBY` 原子扣减 |
| 一人一单 | 仅数据库唯一索引 | Redis `SADD` 先拦 + 唯一索引兜底 |
| 限流 | 无 | 固定窗口计数器，5 次/秒/用户 |
| 活动信息 | 每请求查 MySQL | Redis Hash 缓存，热路径不打 DB |
| 失败回滚 | 无 | 分场景：`release_user()` / `rollback()` |

## W3 新增的验证点

| 场景 | 结果 |
|---|---|
| 同一条消息重复投递 | 只写 1 条订单（`request_id` 唯一索引） |
| 同用户不同 request_id | 被 `uk_user_activity` 挡住，不重复下单 |
| 异步下单接口 | 只扣 Redis + 发消息，返回 PENDING 时订单尚未落库 |
| 结果轮询 | 消费前 PENDING → 消费后 CREATED |
| 发消息失败 | 库存和名额都回滚，不会少卖 |
| W2/W3 共用 `reserve()` 并发 | 120 抢 100，成功正好 100，超卖 0 |

## 待补（中间件就绪后）

- [ ] 真实 Redis 下的 Locust 压测（QPS / P99 / 错误率）
- [ ] W1 / W2 / W3 同参数对比报告
- [ ] 真实 RabbitMQ 消费链路 + 消费者积压观察
- [ ] 连接池打满问题在 W2/W3 下的表现
