# 西窗修缮班 · 整点砂浆巡检与交班条

西窗修缮班每个整点记录一次砂浆巡检。一个班次包含若干有序整点格（标准班为
10、11、12、13 四格），每格结论只有两种：`available`（可用）或 `pending`
（待复核）。本模块把巡检记录、封存、两类交班条与独立复验接到同一个事务型
动作接口上，CLI 与 HTTP 共用 `service.domain.workflow.ACTIONS`。

## 不变量

1. **逐格回读**：`read-patrol-shift`（别名 `read-patrol-history`、
   `list-patrol-slots`、`patrol-shift-history` 等）按 `shift_id` 返回每一格
   当时的结论；响应同时给英文码 `conclusion_code` 与中文回显 `conclusion`
   （调用方用中文录入就回中文，用英文就回英文）以及 `conclusion_zh`。
2. **同格重试不重复计数**：记录以 `(shift_id, hour)` 为自然主键，重复提交同一格
   只更新/重放同一行，`slot_count` 等于不同整点格数；并发同格重试由
   `BEGIN IMMEDIATE` 与 upsert 串行化。
3. **墙与版次隔离**：所有表按 `shift_id`/`wall` 归属，别的墙（如东墙）新增
   巡检记录或经 `stage-mortar-lab-bundle`/`publish-mortar-lab-bundle` 发布新
   版资料，都不会改变西窗本班的格数与待复核数。
4. **封存与知情边界**：`seal-patrol-slots` 可封存一个或多个整点。封存格的真实
   结论不出现在交班条或面向两方的 `read-patrol-handover` 视图中（显示为
   `sealed`）；`complete-patrol-recheck`（独立复验）完成后才揭示。
5. **两类条子的界**：
   - 工务（`party="works"` / `"工务"` / `"gongwu"`，方向 `at_least`）对其用工
     时段（含起止两格）得到**至少**有几格待复核的下限 `bound`，并作为
     `wage_slots`（认工钱格数）。
   - 财务（`party="finance"` / `"财务"` / `"caiwu"`，方向 `at_most`）对其补贴
     时段得到**至多**有几格待复核的上限 `bound`，并作为 `subsidy_slots`
     （留补贴格数）。
   - 区间可用 `start`/`end`（端点都算）、`hours` 显式列表或 `interval:[a,b]`。
6. **全班条子的歧义约束**：把本班历次发出的条子（含后续“别的时段”的追问条与
   并发领取的全部条子）放在一起，对每个封存格枚举所有说得通的全班记录，必须
   同时存在该格为 `available` 与 `pending` 的两份记录。服务在发条时按真实结论
   与既有约束枚举候选，取满足该约束的**最紧**真值界：下限取不超过实数的最大
   可行值，上限取不小于实数的最小可行值。
7. **帕累托到位**：在歧义约束下，不能在不增加留补贴的前提下多认一格工钱，也
   不能在不少认工钱的前提下少留一格补贴；`verify-patrol-handover` 返回
   `pareto_optimal`、`wage_optimal`、`subsidy_optimal` 与可达极值。
8. **复验核对**：`verify-patrol-handover`/`settle-patrol-handover` 对每张条子
   核对 `bound` 与实数计数（`all_bounds_truthful`）、歧义保持与最优性；
   `settle` 会把 `(wage_slots, subsidy_slots)` 落库到 `patrol_settlements`。

## 标准示例

10:00 封存；真实结论为 10 可用、11 可用、12 待复核、13 待复核。

- 工务问 11–13（`[11,12,13]`，不含封存格）：实数待复核 2，下限紧为 **2**
  → 认 **2** 格工钱。
- 财务问 10–12（`[10,11,12]`，含封存的 10 点）：实数为 1，但若上限写 1，结合
  11 可用、12 待复核会把 10 点钉死为可用，违反“两份说得通的记录”；上限放宽到
  **2** 后，10 点可用或待复核都成立 → 留 **2** 格补贴。

`handover-patrol-shift` 一个动作即可完成“建班→录格→封存→发两条→结算核对”，
其默认区间正是工务 11–13、财务 10–12。

## 主要动作

| 动作（含别名） | 作用 |
| --- | --- |
| `open-patrol-shift` | 登记班次与整点网格（`shift_id`、`wall`、`hours` 或 `start`/`end`） |
| `record-patrol-slot` | 记录/重试单格结论（`hour`+`conclusion`，自然幂等） |
| `record-patrol-slots` | 批量录格（`records:[{hour,conclusion}]`，返回 `accepted`/`rejected`） |
| `read-patrol-shift` | 巡检员按班次逐格回读（始终含真实结论） |
| `seal-patrol-slots` | 封存一个或多个整点（`sealed_hours:[...]`） |
| `issue-handover-slip` | 工务/财务领取一条界条；可带客户端 `slip_id` 做幂等 |
| `list-handover-slips` | 两方互看本班全部已领条子与当前结算对 |
| `get-handover-slip` | 按条号回读单条 |
| `read-patrol-handover` | 面向两方的班次视图，复验前封存格脱敏 |
| `complete-patrol-recheck` | 独立复验结束，揭示封存格结论（可带 `results` 更正） |
| `verify-patrol-handover` | 按全部条子做实数核对、歧义与帕累托校验 |
| `settle-patrol-handover` | 落库本班 `wage_slots`/`subsidy_slots` 结算决定 |
| `handover-patrol-shift` | 一次性编排完整示例流程 |

另有 `record-inspection`、`list-handover-tickets`、`verify-handover`、
`巡检交班`、`记录巡检`、`封存整点`、`签发交班条`、`交班条列表`、`独立复验`、
`核对交班`、`结算交班` 等中英文别名，全部路由到同一实现与同一份持久化状态。

## 性能与并发

- 回读路径只走主键/索引查询，不做候选枚举；四格班连续回读 30 次的 P95 在
  本机（ARM 容器、SQLite WAL、含审计写入与 JSON 编码）约 10 ms 量级，远低于
  100 ms 上限。
- 每个动作在 `Application` 的 `BEGIN IMMEDIATE` 事务内提交；HTTP 服务为
  `ThreadingHTTPServer`，两边并发领条不会丢条或重号，核对以两家实际拿到的全部
  已提交条子为准。

## 存储表

`patrol_shifts`、`patrol_slots`、`patrol_seals`、`patrol_slips`、
`patrol_settlements`（建表见 `service/domain/patrol.py:configure`，随
`workflow.configure` 在任意新库自动创建）。
