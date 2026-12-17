# 高并发秒杀系统

> FastAPI · MySQL 8.0 · Redis · RabbitMQ · Locust

一个用来练**并发与一致性**的后端项目：防超卖、一人一单、限流、异步下单、幂等。

**当前进度：W2 已用真实 Redis 压测通过；W3 代码完成（真实 RabbitMQ 压测待补）**

- W1 vs W2 真实压测（300 并发 / 20 秒 / 库存 100）：
  **W1 卖出 133 单超卖 33 件；W2 卖出 100 单超卖 0，500 从 23 次降到 0**
  见 [docs/w2-baseline.md](docs/w2-baseline.md)
- W2/W3 的并发与幂等逻辑验证（10 个测试）见 [docs/w2-verification.md](docs/w2-verification.md)
- W1 历史基线见 [docs/w1-baseline.md](docs/w1-baseline.md)

---

## 一、为什么做这个

传统后端项目要证明的是「你懂并发和一致性」。秒杀是把这个考得最透的场景：

- 超卖怎么防？
- 一人一单怎么保证？
- 缓存和数据库怎么保持一致？
- 流量突增怎么扛？
- 重复请求怎么幂等？

---

## 二、架构演进

### W1 基线（保留在 `/seckill-baseline`）

```text
客户端 ──▶ FastAPI ──▶ 查库存 → 判断 → 减库存 → 写订单 ──▶ MySQL
```

`remaining_stock -= 1` 是「读-改-写」，没有并发控制 → **超卖**。
保留这一版的目的：让压测有一个真实的"优化前"基线。

### W2 优化后（`/seckill`）

```text
客户端 ──▶ 限流(Redis 计数器)
         ──▶ 活动校验(Redis Hash 缓存，不打 DB)
         ──▶ 一人一单(Redis SADD)
         ──▶ 原子扣库存(Lua DECRBY)
         ──▶ 只有抢到名额的请求才写 MySQL
```

### W3 异步削峰（`/seckill-async`）

```text
客户端 ──▶ 抢名额（同上：限流 → 校验 → 一人一单 → Lua 扣库存）
         ──▶ 把下单消息丢进 RabbitMQ（持久化）
         ──▶ 立刻返回"排队中"（不等数据库）
                    │
                    ▼
           消费者 scripts/consumer.py
                    │  request_id 幂等 → 写 orders
                    ▼
        客户端轮询 GET /seckill-async/result/{order_no}
```

---

## 三、快速开始

### 1. 起中间件（不用 Docker 也行）

需要三个服务：MySQL（已有本机安装即可）、Redis、RabbitMQ。

**方式 A：本地安装（推荐，不占虚拟化，不影响安卓模拟器）**

```powershell
# Redis（Windows 便携版，解压即用）
C:\Users\29357\PycharmProjects\_tools\redis\redis-server.exe --port 6379

# RabbitMQ（W3 才需要）：先设 Erlang 环境再启动
$env:ERLANG_HOME='C:\Users\29357\PycharmProjects\_tools\erlang\otp'
$env:RABBITMQ_BASE='C:\Users\29357\PycharmProjects\_tools\rabbitmq\data'
$env:HOME='C:\Users\29357\PycharmProjects\_tools\erlang\home'
C:\Users\29357\PycharmProjects\_tools\rabbitmq\rabbitmq_server-3.12.14\sbin\rabbitmq-server.bat
```

首次启动 RabbitMQ 后要建用户（否则 `.env` 里的 seckill 账号登不上）：

```powershell
rabbitmqctl.bat add_user seckill seckill123
rabbitmqctl.bat set_permissions -p / seckill ".*" ".*" ".*"
```

**方式 B：Docker Compose（备选）**

```bash
docker compose up -d
```

> ⚠️ Docker Desktop 走 WSL2/Hyper-V 虚拟化，可能和安卓模拟器冲突；能本地装就本地装。

| 服务 | 端口 | 账号 |
|---|---|---|
| MySQL | 3306 | seckill / seckill123 |
| Redis | 6379 | — |
| RabbitMQ | 5672（管理台 15672） | seckill / seckill123 |

> 已有本地 MySQL 的话可以只用它的库，改 `.env` 里的 `DATABASE_URL` 即可。

### 2. 装依赖

```bash
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

> ⚠️ `cryptography` 必须装。MySQL 8 默认认证插件是 `caching_sha2_password`，
> `pymysql` 没有它连不上，报错还很难懂。

### 3. 建表 + 造数据

```bash
python scripts/init_db.py          # 首次
python scripts/init_db.py --reset  # 每次压测前重置
```

建 3 张表、3 个商品、1 个秒杀活动（库存 100 件）。

### 4. 预热库存到 Redis（W2 必需）

```bash
python scripts/warmup.py --reset-users
```

没预热直接调 `/seckill/{id}` 或 `/seckill-async/{id}` 会返回 **503**。

### 4.5 启动消费者（W3 必需）

```bash
python scripts/consumer.py
```

另开一个终端跑。不启动消费者的话，`/seckill-async` 下单会一直停在 `PENDING`。

### 5. 起服务

```bash
uvicorn app.main:app --reload
```

👉 接口文档：<http://127.0.0.1:8000/docs>

### 6. 压测

```bash
# 压 W3 异步版
$env:SECKILL_PATH="/seckill-async"
locust -f scripts/load_test.py --host http://127.0.0.1:8000 `
  --headless -u 300 -r 100 -t 20s --csv locust_report/w3

# 压 W2 优化版
locust -f scripts/load_test.py --host http://127.0.0.1:8000 `
  --headless -u 300 -r 100 -t 20s --csv locust_report/w2

# 压 W1 基线版（对照）
$env:SECKILL_PATH="/seckill-baseline"
locust -f scripts/load_test.py --host http://127.0.0.1:8000 `
  --headless -u 300 -r 100 -t 20s --csv locust_report/w1
```

### 7. 核对结果

```bash
python scripts/verify.py
```

同时输出 MySQL 订单数、Redis 剩余库存，以及是否超卖 / 少卖 / 不一致。

---

## 四、接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查（含 Redis 状态） |
| GET | `/products` | 商品列表 |
| GET | `/products/activities` | 秒杀活动列表 |
| POST | `/seckill/{activity_id}` | 下单 **W2 优化版**（Lua + 一人一单 + 限流，同步落库） |
| POST | `/seckill-async/{activity_id}` | 下单 **W3 异步版**（抢名额后入 MQ，返回 `request_id` + `order_no`） |
| GET | `/seckill-async/result/{order_no}` | 查询异步下单结果（`PENDING` / `CREATED`） |
| POST | `/seckill-baseline/{activity_id}` | 下单 **W1 基线版**（保留，用于对照） |

> 三个版本业务一致、实现不同。保留基线版是为了随时能重跑出"优化前"的数字。

---

## 五、关键设计

### Lua 脚本为什么必要

Redis 单条命令是原子的，但「先 GET 再 DECR」是两条命令，中间会被插队，
于是又退化成 W1 的读-改-写。Lua 脚本在 Redis 内部整体执行，期间不被打断。

### 失败回滚（分两种，别搞混）

**扣过库存**之后失败（落库失败 / 发 MQ 失败）→ `rollback()`：`INCR` 还库存 + `SREM` 退名额
**没扣过库存**的失败（已售罄 / 未预热）→ `release_user()`：只 `SREM` 退名额，**绝不能 INCR**

> ⚠️ 这是真踩过的坑：把两种分支统一成一个 `rollback()` 后，
> "已售罄"被拒的 10 次请求各自把库存还回 1 件 → 凭空多卖 10 单。
> 详见 [docs/w2-verification.md](docs/w2-verification.md)。

### 幂等（W3）

- **消息幂等**：`orders.request_id` 唯一索引。同一条消息重复投递只落一条订单
- **一人一单**：`uk_user_activity` 唯一索引兜底
- **发消息失败**：回滚 Redis，返回 503

### 削峰的意义（W3）

W2 在 300 并发下还会因为同步写库把连接池打满（W1 基线已暴露：QueuePool 20+30 超时）。
W3 把写库移出请求链路，接口只剩几次 Redis 操作 + 一次 MQ 投递。

### 一人一单的两层防护

1. **Redis `SADD`**：快速拦截，不碰数据库
2. **数据库唯一索引** `uk_user_activity`：兜底，防止 Redis 数据丢失后被绕过

Redis 卖了但 DB 没写成功的极端情况，靠唯一索引 + 回滚逻辑保证最终一致。

---

## 六、目录结构

```text
seckill-system/
├── app/
│   ├── main.py               FastAPI 入口（挂 3 个秒杀路由）
│   ├── config.py             环境变量
│   ├── db.py                 engine / Session / Base
│   ├── models.py             Product / SeckillActivity / Order
│   ├── schemas.py            Pydantic 请求响应
│   ├── redis_client.py       Redis 连接池 + key 约定
│   ├── lua_scripts.py        Lua 脚本：原子扣减库存
│   ├── limiter.py            固定窗口限流
│   ├── seckill_core.py       抢名额公共逻辑（限流+校验+一人一单+扣库存+回滚）
│   ├── mq.py                 RabbitMQ 发布器
│   ├── order_service.py      幂等落库（request_id 唯一）
│   └── routers/
│       ├── products.py
│       ├── seckill.py        ← W1 基线实现
│       ├── seckill_v2.py     ← W2 同步实现
│       └── seckill_async.py  ← W3 异步实现
├── scripts/
│   ├── init_db.py            建表 + 造数据（--reset 删表重建）
│   ├── warmup.py             预热库存到 Redis
│   ├── consumer.py           ← W3 消费者（幂等落库）
│   ├── load_test.py          Locust 压测
│   └── verify.py             核对超卖 / 一致性
├── tests/
│   ├── conftest.py           fakeredis + 重建 MySQL + 预热
│   ├── test_w2.py            W2 并发/限流测试
│   └── test_w3.py            W3 幂等/异步/回滚测试
├── docs/
│   ├── w1-baseline.md        W1 压测基线报告
│   ├── w2-baseline.md        W1 vs W2 真实压测对比
│   └── w2-verification.md    W2/W3 逻辑验证记录（含踩坑）
├── docker-compose.yml
├── requirements.txt
├── .env.example
└── README.md
```

---

## 七、路线图

| 周 | 目标 | 状态 |
|---|---|---|
| **W1** | 表结构 + 下单接口 + 压测基线 | ✅ 真实压测超卖 33 件（另一轮 26 件） |
| **W2** | Redis Lua 原子扣减 + 一人一单 + 限流 | ✅ 真实 Redis 压测：卖出 100 单，超卖 0 |
| **W3** | RabbitMQ 削峰异步下单 + 幂等 | ✅ 代码完成 + 逻辑已验证（10 tests passed）；真实 MQ 压测待补 |

### 压测对比

| 版本 | 订单数 | 超卖 | 500 报错 | P99 | 说明 |
|---|---|---|---|---|---|
| W1 基线（本次复测） | 133 | **33 件** | 23 | 5200 ms | 300 并发 / 20s 实测 |
| W2 优化 | 100 | **0** | **0** | 3400 ms | 同一组参数，真实 Redis |
| W3 异步 | 100（逻辑验证） | 0 | — | — | 真实 MQ 压测待补，需启动 consumer |

> 压测前务必：`init_db.py --reset` → `warmup.py --reset-users` → 重启服务。
> W3 还要先启动 `scripts/consumer.py`。
> 详细数据与说明见 [docs/w2-baseline.md](docs/w2-baseline.md)。

---

## 八、已知问题

| 问题 | 说明 | 状态 |
|---|---|---|
| 超卖 | `remaining_stock -= 1` 无并发控制 | ✅ W2 已修（120 抢 100，超卖 0） |
| 连接池打满 | 300 并发时 QueuePool(20+30) 超时 | ✅ W3 已削峰（写库移出请求链路） |
| 无限流 | 没有限流保护 | ✅ W2 已加 |
| 一人一单 | 只有数据库唯一索引 | ✅ W2 已加 Redis 层 |
| 同步阻塞 | 下单直接写库，无削峰 | ✅ W3 已改 MQ 异步 |
| 少卖 | 扣了库存但落库/发消息失败 | ✅ W2/W3 已做回滚（见坑） |
| 重复消费 | MQ at-least-once 会重复投递 | ✅ `request_id` 唯一索引幂等 |
| MySQL 库存是旧值 | W2/W3 的库存权威在 Redis，`seckill_activity.remaining_stock` 不再更新 | ⚠️ 已知设计：由对账/回写任务处理，不在请求链路做（面试可主动说） |
| RabbitMQ 真实压测 | 沙箱内 Erlang 子进程被禁，起不来 | ⏳ 中间件已下载在 `_tools/`，你自己终端里可启动 |
