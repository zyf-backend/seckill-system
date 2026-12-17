"""Redis Lua 脚本：把「查库存 → 判断 → 扣减」压成一条原子操作。

为什么一定要用 Lua：
    Redis 单条命令是原子的，但「先 GET 再 DECR」是两条命令，
    中间会被其他客户端插队，于是又变成 W1 那种读-改-写的竞态。
    Lua 脚本在 Redis 内部整体执行，期间不会被打断。

返回值约定（整数）：
    >= 0  扣减成功，返回扣减后的剩余库存
    -1    库存不足
    -2    库存 key 不存在（活动没预热，属于配置错误）
"""

# KEYS[1] = stock_key(activity_id)
# ARGV[1] = 扣减数量（这里固定 1）
DEDUCT_STOCK_LUA = """
local stock = redis.call('GET', KEYS[1])
if not stock then
    return -2
end
stock = tonumber(stock)
local need = tonumber(ARGV[1])
if stock < need then
    return -1
end
redis.call('DECRBY', KEYS[1], need)
return stock - need
"""
