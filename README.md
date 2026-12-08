# 会员空间平台 · 招商线索漏斗阶段流转与预校验（S3-SALES-014）

看板拖拽落位所需的两支接口：把线索从一个漏斗阶段移动到另一个阶段，以及在悬停时预判
"能不能放下、缺什么、要不要填原因"。

- `POST /api/sales/leads/{id}/stage`：真正流转，写 stage、version 加一、写 `trigger=manual` 的阶段日志。
- `GET /api/sales/leads/{id}/stage-check?target=`：只预校验，不写库，整个请求跑在 READ ONLY 事务里。

技术栈：Python 3.11 / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16。真实测试输出见
`docs/checks/pytest.log`，迁移日志见 `docs/checks/migration.log`，两支接口的真实请求响应见
`docs/checks/smoke.log`，生成的 OpenAPI 见 `docs/openapi.json`。

## 目录

```
app/
  main.py                 FastAPI 应用、异常处理、/healthz
  config.py               只从环境变量读配置
  db.py                   engine / session
  models.py               sales_leads / sales_staff / visits / quotes / contracts / stage_logs
  enums.py                阶段、角色、数据范围、流失原因枚举
  funnel.py               漏斗顺序、后退判定、前置条件查询
  services/stage_service.py  数据范围过滤 + 统一判定 + 乐观锁写入
  api/leads_stage.py      两个接口
  schemas.py              请求/响应模型
migrations/versions/
  0001_baseline.py        既有 CRM 表（线索表此时还没有 version）
  0002_lead_stage.py      本单迁移：version 字段、lost 字段、阶段日志表
tests/                    pytest，25 个用例，全部连真实 PostgreSQL 16
scripts/export_openapi.py 导出 docs/openapi.json
scripts/smoke_demo.py     造虚构数据并把两支接口打一遍，输出写入 docs/checks/smoke.log
docs/checks/              真实运行日志
```

## 环境变量

配置与密钥只从环境变量读，仓库里没有可用凭据。

| 变量 | 说明 |
| --- | --- |
| `DATABASE_URL` | 应用与迁移使用的 SQLAlchemy URL，形如 `postgresql+psycopg://postgres:<password>@<db-host>:<db-port>/clawhunt_2365` |
| `TEST_DATABASE_URL` | 测试库 URL；未设置时回退到 `DATABASE_URL`。测试会 **DROP SCHEMA public CASCADE** 后重跑迁移，务必指向独立测试库 |
| `LOG_LEVEL` | 可选，默认 INFO |

## 从零跑起来

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt

# 1) 建库（用你自己的 PostgreSQL 16 实例，库名自定）
#    createdb <db-name>

# 2) 迁移：0001 建既有 CRM 表，0002 补 leads.version、lost 字段与阶段日志表
export DATABASE_URL="postgresql+psycopg://postgres:<password>@<db-host>:<db-port>/clawhunt_2365"
python -m alembic upgrade head
python -m alembic current     # 期望输出 0002_lead_stage (head)
python -m alembic downgrade base && python -m alembic upgrade head   # 可回滚

# 3) 测试（连真实 PostgreSQL 16，测试自己会 DROP SCHEMA 并重跑迁移）
export TEST_DATABASE_URL="postgresql+psycopg://postgres:<password>@<db-host>:<db-port>/clawhunt_2365_test"
python -m pytest -q

# 4) 启动
python -m uvicorn app.main:app --port 8000
#    交互式文档在 /docs，OpenAPI 在 /openapi.json

# 5) 重新导出 OpenAPI（不需要数据库连接）
python scripts/export_openapi.py

# 6) 演示脚本：造虚构数据后依次调用两支接口
python scripts/smoke_demo.py
```

## 真实运行结果

测试（`docs/checks/pytest.log`，`python -m pytest -q`）：

```
.........................                                                [100%]
25 passed in 47.11s
```

迁移可回滚（`docs/checks/migration.log`）：

```
INFO  [alembic.runtime.migration] Running downgrade 0002_lead_stage -> 0001_baseline
INFO  [alembic.runtime.migration] Running downgrade 0001_baseline -> , baseline
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_baseline
INFO  [alembic.runtime.migration] Running upgrade 0001_baseline -> 0002_lead_stage
```

迁完的列（`information_schema.columns`）：

```
   column_name    |        data_type         | is_nullable | column_default
------------------+--------------------------+-------------+----------------
 lost_at          | timestamp with time zone | YES         |
 lost_reason_code | character varying        | YES         |
 updated_by       | uuid                     | YES         |
 version          | integer                  | NO          | 1
```

接口实测（`docs/checks/smoke.log` 摘录，数据全部虚构）：

```
### POST stage target=visited without a visit
HTTP 422
{
  "code": "STAGE_PREREQUISITE_MISSING",
  "message": "目标阶段前置条件未满足",
  "missing": [
    {
      "code": "VISIT_NOT_CREATED",
      "message": "需先创建参观预约"
    }
  ],
  "current_stage": "contacted",
  "current_version": 1
}

### POST stage again with the stale version 1
HTTP 409
{
  "code": "LEAD_VERSION_CONFLICT",
  "message": "线索版本已变化，请刷新后重试",
  "missing": [],
  "current_stage": "visited",
  "current_version": 2
}
```

## 接口契约

### POST /api/sales/leads/{id}/stage

请求头 `X-Actor-Id: <sales_staff.id>`。

```json
{
  "target_stage": "visited",
  "reason": null,
  "lost_reason_code": null,
  "expected_version": 1
}
```

成功 200：

```json
{
  "lead_id": "66666666-6666-4666-8666-666666666666",
  "from_stage": "contacted",
  "stage": "visited",
  "version": 2,
  "trigger": "manual",
  "stage_log_id": "1bbdff69-1f52-4cb8-bdc5-b222054bf47c",
  "updated_at": "2026-12-08T01:42:50.443749Z"
}
```

### GET /api/sales/leads/{id}/stage-check?target=visited

```json
{
  "lead_id": "66666666-6666-4666-8666-666666666666",
  "current_stage": "contacted",
  "current_version": 1,
  "target_stage": "visited",
  "allowed": true,
  "code": null,
  "missing": [],
  "reason_required": false,
  "lost_reason_code_required": false
}
```

`allowed=false` 时 `code` 与 `missing` 的取值和写接口完全一致，前端可以直接复用同一套提示。

### 错误码

| HTTP | code | 触发条件 |
| --- | --- | --- |
| 401 | `UNAUTHENTICATED` / `STAFF_NOT_FOUND` | 缺 `X-Actor-Id`、格式不对、调用人不存在或已停用 |
| 403 | `STAGE_REACTIVATION_FORBIDDEN` | 顾问把 lost 线索重新激活为 new |
| 404 | `LEAD_NOT_FOUND` | 线索不存在，或不在调用人的招商数据范围内（不区分，避免探测） |
| 409 | `LEAD_VERSION_CONFLICT` | `expected_version` 与库中 version 不一致，响应附 `current_stage`、`current_version` |
| 422 | `STAGE_PREREQUISITE_MISSING` | 前置条件缺失，`missing` 每项含 `code` 与中文 `message` |
| 422 | `STAGE_SIGNED_SYSTEM_ONLY` | `target_stage=signed`，该阶段只由系统签约流程写入 |
| 422 | `LEAD_IN_PUBLIC_POOL` | 公海线索不可流转，需先认领 |
| 422 | `REASON_INVALID` | 后退或标记 lost 时 reason 去空白后不足 10 个字（`missing[0].code=REASON_TOO_SHORT`） |
| 422 | `LOST_REASON_CODE_INVALID` | target=lost 时 `lost_reason_code` 缺失或不在枚举内 |
| 422 | `STAGE_FROM_LOST_INVALID` | lost 线索只能重新激活为 new |
| 422 | `STAGE_SAME_AS_CURRENT` | 目标阶段等于当前阶段 |
| 422 | `REQUEST_VALIDATION_FAILED` | 请求体字段校验失败，`missing` 给出字段路径与原因 |

## 判定规则

漏斗顺序：`new → contacted → visited → quoted → negotiating → contracted`，另有 `lost`（任意活动阶段可标记）
与 `signed`（系统专属，人工不可流转）。目标阶段序号小于当前阶段即判为后退。

前置条件（只对前进方向判定，后退不重复校验历史记录）：

| 目标阶段 | 要求 | 缺失时的 missing 项 |
| --- | --- | --- |
| visited / quoted / negotiating / contracted | 存在 scheduled 或 completed 的参观记录 | `VISIT_NOT_CREATED` 需先创建参观预约 |
| quoted / negotiating / contracted | 存在待审批或已通过的报价单 | `QUOTE_NOT_CREATED` 需先创建报价单 |
| negotiating / contracted | 存在审批通过的报价单 | `QUOTE_NOT_APPROVED` 需有审批通过的报价单 |
| contracted | 存在审批通过的合同 | `CONTRACT_NOT_APPROVED` 需有审批通过的合同 |

其他规则：

1. **乐观锁**：`expected_version` 必须等于库中 `version`，否则 409 并回当前阶段；写入用
   `UPDATE ... WHERE id=? AND version=? AND stage=?`，rowcount 不为 1 也按 409 处理，两个人同时拖动不会互相覆盖。
2. **数据范围过滤**：所有线索查询都带 `org_id` 与 `site_id` 条件；`data_scope=site` 的业务员只能看到
   `scope_site_ids` 内的会所，`data_scope=org` 的账号可见全组织。范围外一律 404。
3. **公海**：`pool_state=public` 的线索任何流转都返回 422 `LEAD_IN_PUBLIC_POOL`。
4. **lost 重新激活**：仅 `supervisor` 与 `club_manager` 可调用，顾问调用 403；激活时清空 `lost_reason_code`/`lost_at`。
5. **阶段日志**：成功流转写一条 `sales_stage_logs`，`trigger=manual`，记录 from/to、操作人、
   reason、lost 原因与 version 前后值。
6. **stage-check 不写库**：除业务上不写之外，接口先执行 `SET TRANSACTION READ ONLY`，万一有写入会直接报错；
   单测用 xmin、各表行数与 updated_at 前后比对证明数据没变。

## 数据库变更（0002_lead_stage）

```python
op.add_column("sales_leads", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
op.create_table("sales_stage_logs", ...)
op.create_index("ix_sales_leads_scope_stage", "sales_leads", ["org_id", "site_id", "stage"])
```

`version` 的 `server_default="1"` 让既有线索在迁移后立刻有可用的乐观锁基线；新插入由 ORM 默认值给 1。
`downgrade()` 逐项回滚（先删日志表与索引，再删列），已用 `alembic downgrade base` 验证。

## 测试与验收标准对应

| AC | 用例 | 断言要点 |
| --- | --- | --- |
| 1 前置条件缺失 422 + missing(code, 中文提示) | `tests/test_ac1_prerequisites.py` 4 个用例 | `missing` 精确等于 `[{"code": "VISIT_NOT_CREATED", "message": "需先创建参观预约"}]`；pending 报价单报 `QUOTE_NOT_APPROVED`；未批合同报 `CONTRACT_NOT_APPROVED`；补全前置条件后 200 且日志 `(contacted, visited, manual, 3, 4)` |
| 2 version 过期 409 且返回当前阶段 | `tests/test_ac2_version.py` 2 个用例 | 409、`current_stage=visited`、`current_version=7`、库与日志零变化；同一 version 连续拖两次，第二次 409 |
| 3 stage-check 前后库无变化 | `tests/test_ac3_stage_check.py` 4 个用例 | 比对 `stage/version/xmin/updated_at/lost_*` 与六张表行数；READ ONLY 事务内 UPDATE 抛 `read-only transaction` |
| 4 顾问重新激活 lost 返回 403 | `tests/test_ac4_permissions.py` 4 个用例 | 顾问 403 且 stage/version/日志不变；supervisor、club_manager 200；lost 只能回 new |

另外 `tests/test_contract.py` 8 个用例覆盖鉴权、参数校验、signed、公海、跨会所/跨组织数据范围、
后退原因长度、lost 原因码、OpenAPI 结构与 `alembic_version=0002_lead_stage`。

## 交接说明与假设

- **身份来源是接口桩**：`X-Actor-Id` 直接当 `sales_staff.id` 用。接入统一登录态时，只需替换
  `app/deps.py` 里的 `get_current_staff`，其余判定逻辑不动。
- **参观、报价、合同表由上游工单提供**：本仓库用最小字段建表以便独立跑通前置条件判定，
  对接时换成上游表名/字段即可，判定入口集中在 `app/funnel.py:collect_prerequisite_missing`。
- **未使用 Redis**：本单没有缓存/幂等要求，故不加缓存层。
- **数据全部虚构**：仓库内的人名、企业名、手机号均为编造，不涉及真实个人信息或企业信息。
- 金额一律以分存整数（`sales_quotes.amount_cents`）。
