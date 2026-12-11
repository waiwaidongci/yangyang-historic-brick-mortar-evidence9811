# HTTP 接口

| 方法 | 路径 | 响应 |
| --- | --- | --- |
| GET | /health | 数据库就绪状态与 WAL 模式 |
| GET | /v1/actions | 可执行的业务动作名 |
| POST | /v1/actions/{action} | 执行 JSON 对象并返回 result 及 replayed |
| GET | /v1/audit?limit=25 | 最近已提交动作，limit 可取 1–100 |

POST 请求使用 application/json 和固定 Content-Length，最多 256 KiB。错误返回
`{"error":{"code":"…","message":"…"}}`。400 表示请求格式错误，404 表示路由或动作
不存在，409 表示状态冲突，422 表示业务参数非法，503 表示暂时不可用。

只有明确声明可重放的动作才使用 Idempotency-Key。业务读取始终重新读取状态或权限。
审计接口只返回动作、时间和输入摘要。

## 巡检交班动作

西窗修缮班的整点巡检与交班条流程由 `service/domain/patrol.py` 提供，动作同样经
`POST /v1/actions/{action}` 调用，完整字段、不变量与示例见
[PATROL_HANDOVER.md](PATROL_HANDOVER.md)。核心动作：

- `open-patrol-shift`、`record-patrol-slot`、`record-patrol-slots`、`read-patrol-shift`
- `seal-patrol-slots`、`issue-handover-slip`、`list-handover-slips`、`get-handover-slip`
- `read-patrol-handover`、`complete-patrol-recheck`
- `verify-patrol-handover`、`settle-patrol-handover`、`handover-patrol-shift`

`issue-handover-slip` 的 `party` 取 `works`（工务，下限 `at_least`，结果字段
`bound`/`wage_slots`）或 `finance`（财务，上限 `at_most`，结果字段
`bound`/`subsidy_slots`）；区间端点含起止两格。复验完成前，面向两方的条子与
班次视图不返回封存格真实结论。
