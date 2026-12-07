# 订单交易接口规格

## POST /api/v1/orders 创建订单
- 前置条件：用户已登录并携带有效 Bearer Token，商品处于上架状态且库存大于 0
- 业务规则：根据提交的 sku_id、quantity、address_id 校验库存并扣减，生成状态为 PENDING_PAY 的订单
- 业务约束：quantity 必须为整数且范围 1-99；相同 idempotency_key 并发提交只允许创建 1 笔订单
- 异常与状态：库存不足返回 409；超过 15 分钟未支付自动流转为 CANCELLED 并回补库存
