# IVD Reference Implementation

体外诊断（IVD）供应链管理系统的参考实现。

## 这个项目是什么

一个按业务规则从零实现的参考项目，重点演示**如何用清晰的分层与约束，规避 IVD 耗材供应链系统里 8 类常见的设计问题**。

下面这些反模式在"库存各算各的、订单状态与收付款混在一起"的系统里很常见；
本项目用自己的技术栈实现核心链路，并在设计上逐一给出解法：

| 编号 | 常见反模式 | 本项目的解法 |
|---|---|---|
| Q3 | 库存汇总在部分发货后算错（可用库存显示 0，实际为 2） | `app/domain/stock_engine.py` 单一公式来源 |
| Q4 | 全部发货时自动标记"已收款" | 履约轴与资金轴彻底分离 |
| Q8 | 无逆向流程，删订单不能冲库存 | `app/services/reversal_service.py` 逆向单据 + 反向流水 |
| Q2 | 自动选库存最多的 SPD，可能改变交易主体 | `app/domain/allocation.py` 交易主体锁定 |
| Q1 | 医院归属靠后台人工配置 | 归属需走申请→审批流程 |
| Q5 | 商家无开户入口，密码明文比对 | 开户流程 + bcrypt 哈希 |
| Q6 | 缺货需求无法在系统内传递 | 需求单可转采购单 |
| Q7 | API Key 明文硬编码；敏感资料外发无审批 | 密钥走环境变量；外发必须审批并留痕 |

## 界面预览

> 截图取自 `seed.py` 灌入的演示数据，本机运行 `http://127.0.0.1:8000/` 的实际界面。
> 前端是原生 HTML + CSS + JavaScript（无框架、无构建步骤），左侧深色导航栏 + 右侧内容区，菜单与按钮按登录角色动态渲染。

| 登录页 | 工作台 |
|:---:|:---:|
| <img src="docs/screenshots/01-login.png" width="420"> | <img src="docs/screenshots/02-admin-dashboard.png" width="420"> |

| 库存与流水（数字全部来自库存引擎） | 销售关联（填倍数，售价自动算） |
|:---:|:---:|
| <img src="docs/screenshots/03-admin-stock.png" width="420"> | <img src="docs/screenshots/04-admin-sales-relation.png" width="420"> |

| 发票口径（SPD 管理员统一维护） | 订单（SPD 操作员） |
|:---:|:---:|
| <img src="docs/screenshots/05-admin-invoice.png" width="420"> | <img src="docs/screenshots/06-operator-orders.png" width="420"> |

| 医院视角：下单与跟单 | 厂商视角：供应关联 |
|:---:|:---:|
| <img src="docs/screenshots/07-hospital-orders.png" width="420"> | <img src="docs/screenshots/08-vendor-supply-relation.png" width="420"> |

## 技术栈

- **FastAPI** — Web 框架
- **SQLAlchemy 2.0** — ORM
- **PostgreSQL** — 数据库
- **Alembic** — 数据库迁移
- **Pydantic** — 数据校验
- **pytest** — 测试
- **bcrypt + PyJWT** — 密码哈希与令牌
- **前端** — 原生 HTML + CSS + JavaScript（无框架、无构建工具，FastAPI 直接托管静态文件）

零基础想搞懂这些技术怎么配合工作，读 **[教学指南.md](./教学指南.md)**。

## 快速开始（第一次搭建）

前置：已安装 Docker Desktop（**必须先手动启动它**，任务栏鲸鱼图标变为稳定状态）。

```bash
# 1. 装依赖
python -m pip install -r requirements.txt

# 2. 起数据库（PostgreSQL 16，跑在 localhost:5432）
docker compose up -d

# 3. 环境变量（.env 已随项目生成，JWT_SECRET 是随机值；如需重建：cp .env.example .env）
#    确认 .env 里的 DATABASE_URL 与 docker-compose.yml 的账号密码一致

# 4. 执行数据库迁移（建 18 张业务表）
#    迁移脚本已经在 alembic/versions/ 里了，直接执行即可。
#    只有改了 app/models/ 里的表结构，才需要重新 autogenerate。
python -m alembic upgrade head

# 5. 灌入种子数据（4 类组织 + 5 个测试账号 + 仓库 + 商品 + 2 张订单）
python seed.py

# 6. 启动服务
python -m uvicorn app.main:app --reload
```

打开 **http://127.0.0.1:8000/** 就是前端页面（登录、库存、订单、资金、逆向……）。
打开 http://127.0.0.1:8000/docs 是给开发调接口用的 Swagger 文档。
`seed.py` 运行结束时会打印所有关键 id（仓库 id、sku_id、订单 id）。

### 演示账号

| 用户名 | 身份 | 登录时 SPD 模式选 |
|---|---|---|
| `spd_admin` | SPD 管理员（审核、定价、收款） | SPD 管理员模式 |
| `spd_operator` | SPD 操作员（下单、入库、发货） | SPD 操作员模式 |
| `hospital_demo` | 医院（下单、提缺货需求） | 不指定 |
| `vendor_demo` | 厂商（建商品、传资质、建供应关联） | 不指定 |
| `merchant_demo` | 商家（维护自己的凭证） | 不指定 |

登录页底部有这五个账号的快捷按钮，点一下自动填好**用户名、密码和模式**，直接点登录即可；
统一测试密码是 `IvDref@2026`（定义在 `seed.py` 的 `DEV_PASSWORD`，只用于本地演示）。
> 前端能看到密码，是因为演示账号本来就是公开的；真实系统里密码只在服务端校验，前端拿不到。

## 每次开机后，怎么打开页面

`http://127.0.0.1:8000/` **只有本机能访问**（127.0.0.1 是本机回环地址，
手机、别人的电脑打开会显示无法连接——这是好事，说明服务没暴露到网络里）。

打开前需要两个东西活着：**数据库容器** 和 **API 服务**。

### 方式一（推荐）：双击 `start_dev.bat`

双击 `start_dev.bat`，它会自动依次完成：

1. 检查 Docker 引擎；没启动就尝试打开 Docker Desktop，并等它就绪（最多约 3 分钟）
2. `docker compose up -d` 启动 PostgreSQL 容器，并等到容器状态变为 healthy
3. 启动 API 服务（`--reload`，改代码自动重启），4 秒后自动打开浏览器

**窗口要保持开着**：关掉这个黑窗口（或按 Ctrl+C）= API 服务停止，页面就打不开了。
数据库容器是后台服务，窗口关了它仍在跑（数据在硬盘里，不会丢）。

### 方式二：手动三条命令

```bash
# 第 1 步：先双击 Docker Desktop 图标，等鲸鱼图标稳定（引擎就绪）
# 第 2 步：起数据库
docker compose up -d

# 第 3 步：起 API 服务（--reload 让你改代码后自动重启）
python -m uvicorn app.main:app --reload
```

### 关机前

- 停 API：在那个终端窗口按 Ctrl+C，或直接关掉窗口
- 停数据库：`docker compose stop`（正常退出，数据都存在数据卷 `ivdref_pgdata` 里）

### 判断是否成功

浏览器打开 http://127.0.0.1:8000/health ，
看到 `{"status":"ok"}` 就说明服务活着，再打开 http://127.0.0.1:8000/ 。

常见情况：
- 页面打不开 → 服务没起，或者被关掉了（终端窗口被关 = 服务停了）
- 提示连接数据库失败 → Docker Desktop 没启动，或容器没起来（`docker ps` 看一眼）
- 改了代码没生效 → 确认启动时带了 `--reload`，浏览器用 Ctrl+F5 强刷
- Docker Desktop 弹窗报 `rename ...\.docker\daemon.json: Access is denied`
  → 说明有旧的 Docker 实例还在占着配置文件：在任务管理器里结束所有 Docker 相关进程（或退出托盘图标）后重新打开 Docker Desktop，**不要**同时在终端里执行 `docker desktop start`
- 端口 8000 被占用 → 之前启动的服务没关干净，结束那个 python 进程，或重启电脑

### 跑通一遍业务闭环（部分发货场景）

| 步骤 | 接口 | 用哪个账号 | 参数要点 | 预期结果 |
|---|---|---|---|---|
| 1 | `POST /auth/login` | spd_operator | `role: "operator"` | 拿到 access_token |
| 2 | `GET /api/stock/{sku_id}?warehouse_id=` | 同上 | 用 seed 打印的 id | 在库 0 / 占用 4 / 可用 -4 |
| 3 | `POST /api/supply/receive` | 同上 | 供应订单 id、行 id、数量 6 | 入库成功 |
| 4 | `GET /api/stock/...` | 同上 | 同第 2 步 | 在库 6 / 占用 4 / **可用 2** |
| 5 | `POST /api/sales/ship` | 同上 | 销售订单 id、行 id、数量 2 | 发货成功，收款状态**不变** |
| 6 | `GET /api/stock/...` | 同上 | 同第 2 步 | 在库 4 / 占用 2 / **可用 2** |
| 7 | `POST /auth/login` | spd_admin | `role: "admin"` | 换管理员令牌 |
| 8 | `POST /api/finance/inbound` | spd_admin | 销售订单 id、金额 600 | 资金状态 unpaid → paid |
| 9 | `GET /api/orders/{id}/financial` | spd_admin | 销售订单 id | 货与钱两条轴并排展示 |
| 10 | `POST /api/reversals` | spd_operator | 类型 `sales_return`、关联销售订单 | 生成待审批逆向单 |
| 11 | `POST /api/reversals/{id}/approve` | spd_admin | 逆向单 id | 写入反向流水，库存回增 |

第 4、6 步的"可用 2"是这个项目要守住的口径：部分发货之后，可用库存仍是 2
（按"订单量 - 已发量"的常见错误口径会算成 0）。
第 2 步的"可用 -4"不是 bug——仓库还没入库就有 4 件订单占用，负数正是缺货信号。
测试密码统一为 `IvDref@2026`（仅本地开发用）。

### 想重来一遍

```bash
python seed.py --reset     # 清空所有业务表后重新灌数据（仅本地！会删库内数据）
```

注意：`--reset` 之后 **id 会变**（Postgres 的自增序列不归零，会接着往下走）。
所以任何脚本都不要硬编码 id——`verify_flow.py` 就是从数据库查真实 id 的。

## 端到端验证脚本（走真实网络，需先起服务）

```bash
python verify_flow.py     # 履约/财务/逆向闭环，11 项断言
python verify_manage.py   # 业务写入口全链路，36 项断言
```

这两个脚本和 `tests/integration/` 测的是同一批业务，区别在**验证的层次**：

| | `tests/integration/` | `verify_*.py` |
|---|---|---|
| 怎么发请求 | TestClient，进程内直接调应用 | 真发 HTTP 请求到 8000 端口 |
| 要先起服务吗 | **不用**，`pytest` 一条命令 | 要 |
| 连哪个库 | 独立测试库 `ivdref_test` | 开发库 `ivdref` |
| 验证什么 | 应用逻辑对不对 | 连网络层也没问题 |

日常开发用 `pytest`（快、隔离、不用起服务）；
改了部署配置或网络相关的东西，再用 `verify_*.py` 确认一遍。

两个脚本都是**逐项断言、如实汇总**：有失败就打印失败并以非 0 退出码结束，
不会假装通过。

## 业务写入口一览

补齐这些接口之前，系统只能"操作预置数据"；补齐之后，可以从零录入完整业务。

| 领域 | 接口 | 谁能用 |
|---|---|---|
| 开户 | `POST /api/accounts/merchant`、`/api/accounts/hospital` | SPD 管理员 |
| 医院归属 | `POST /api/bindings`、`/api/bindings/{id}/approve`、`/reject`、`GET /api/bindings` | 医院申请 / SPD 管理员审核 |
| 商品 | `POST /api/skus`、`PATCH /api/skus/{id}`、`POST /api/skus/{id}/archive`、`GET /api/skus` | 厂商 |
| 资质 | `POST /api/qualifications`、`POST /api/qualifications/{id}/review`、`GET /api/qualifications` | 厂商提交 / SPD 管理员审核 |
| 商家凭证 | `POST /api/credentials`、`PATCH /api/credentials/{id}`、`POST /api/credentials/{id}/review`、`GET /api/credentials` | 商家维护 / SPD 管理员审核 |
| 仓库 | `POST /api/warehouses`、`GET /api/warehouses` | SPD 管理员 |
| 供应关联 | `POST /api/supply-relations`、`PATCH /api/supply-relations/{id}`、`POST /api/supply-relations/{id}/deactivate`、`/activate`、`GET /api/supply-relations` | 厂商定价 / SPD 管理员定扣率与发票口径 |
| 销售关联 | `POST /api/sales-relations`、`PATCH /api/sales-relations/{id}`、`POST /api/sales-relations/{id}/deactivate`、`/activate`、`GET /api/sales-relations` | SPD 管理员 |
| 发票口径 | `POST /api/invoice-profiles`、`PATCH /api/invoice-profiles/{id}`、`POST /api/invoice-profiles/{id}/deactivate`、`GET /api/invoice-profiles` | SPD 管理员（其他人只读） |
| 采购单 | `POST /api/supply-orders`、`GET /api/supply-orders`、`GET /api/supply-orders/{id}` | SPD 操作员 |
| 销售单 | `POST /api/sales-orders`、`GET /api/sales-orders`、`GET /api/sales-orders/{id}`、`POST /api/sales-orders/{id}/cancel` | 医院 / SPD 操作员代下 |
| 缺货需求单 | `POST /api/requisitions`、`GET /api/requisitions`、`POST /api/requisitions/{id}/convert`、`/close` | 医院提 / SPD 操作员处理 |

履约与财务（入库、发货、收款、逆向）在 `routes.py` 里，见上一节的闭环表。

另外有三个**只给前端显示用**的接口，它们不产生业务数据，只负责"把 id 翻译成名称"
和"展示流水"：

| 接口 | 作用 | 谁能用 |
|---|---|---|
| `GET /api/orgs` | 组织名录（id → 名称），按数据范围过滤 | 所有人 |
| `GET /api/sku-directory` | 商品名录（id → 名称），按数据范围过滤 | 所有人 |
| `GET /api/stock/{sku_id}/ledger` | 库存流水（带符号数量，方向由引擎算） | 有库存读权限 |
| `GET /api/reversals` | 逆向单据列表 | 有逆向读权限 |
| `GET /api/payments` | 收付款记录列表 | 有财务读权限 |

★ 为什么要有"名录"接口：业务接口只返回 id（`hospital_org_id: 3`），
但页面要显示"示例医院"。名录接口按"这条数据跟你有没有关系"给名称——
所以商家虽然不能管理商品目录，但能拿到自己供货的商品名字。

## 定价权与发票口径（2026-12 改造）

这一轮解决的是**"同一个事实被两拨人各填一遍"**的问题。

### 改造前的样子

| 谁 | 在哪填 | 填什么 |
|---|---|---|
| 厂商 | 供应关联 | 基准价、扣率、**税率** |
| SPD 管理员 | 销售关联 | **售价（手填绝对值）**、扣率、**税率** |

结果：同一批货采购侧和销售侧可能填出两个税率；厂商调了进价，
管理员得挨条去改售价；而且没有任何地方记录"发票开什么类型"。

### 改造后

| 谁 | 能定什么 | 不能定什么 |
|---|---|---|
| 厂商 | 基准价、扣率、货期 | 税率、发票类型、售价 |
| SPD 管理员 | 发票口径（税率 + 发票类型）、加价倍数、扣率 | 基准价（定价权在厂商） |

三条核心规则：

1. **税率和发票类型只在 `invoice_profiles` 表里定义一次**，由管理员维护。
   关联建立时自动套用默认口径；厂商的请求模型里**根本没有 tax_rate 字段**——
   从接口设计上就不给填的机会。
2. **售价 = 收购价 × 倍数**。收购价 = 基准价 × (1 - 扣率/100)。
   管理员只填倍数（如 1.2），售价由 `marked_up_price()` 算出来。
   好处：厂商调进价，售价按倍数自动跟上；任何人拿到这条关联都能自己验算一遍。
3. **关联可以停用（软删除）**。停用后不能再用于新下单，但历史订单和库存流水
   仍然对得上账——因为订单行存的是下单那一刻的价格快照。

### 两条容易忽略但很关键的设计

- **快照，不是引用。** 关联和订单行上仍然存着 `tax_rate` / `invoice_type` / `unit_price`。
  管理员后来把专票 13% 改成 9%，不代表上个月已经下过的单要按新税率重算。
  存快照才能让历史单据永远对得上账。
- **迁移要回填老数据。** 新增 `markup_rate` 时，如果只加列不填值，老的销售关联
  倍数会全是默认的 1.0000——一改供应价，售价就被重算成收购价，历史数据直接改坏。
  所以迁移里用 `售价 / 收购价` 反算倍数，保证迁移前后价格一致。

### 配套改动

- 商品创建接口支持**顺带提交资质**（`qualification` 选填字段）：
  商品和资质在同一个事务里一起成功或一起失败，资质照样进待审核。
- 前端新增「发票口径」标签页；供应/销售关联表格加了"修改 / 停用 / 启用"操作列；
  新建销售关联时实时显示"收购价 × 倍数 = 售价"。
- 修掉一个既有显示 bug：`App.label()` 只能处理数组形式的词典项，
  纯文字的项（商品类型、逆向类型、收付款方向、角色）会被取成首字符，
  界面上显示成"试""采""回"这种单字。现在两种写法都支持。

### 测试

`tests/integration/test_pricing.py` 覆盖：厂商不能定税率、只有管理员能维护发票口径、
默认口径唯一、改口径不影响老关联快照、售价按倍数自动算、改倍数/改进价都会重算、
倍数必须大于 0、停用后不能下单（含上游供应关联停用的情况）、操作员不能停用、
建商品顺带提交资质及其事务回滚。

## 三个容易踩的坑（都是本项目实际遇到并修掉的）

1. **改完代码必须重启服务。** Python 不会自动重新导入模块。不重启的话，
   你改的代码根本没生效，还以为"改了没用"。
2. **模型必须全部注册。** SQLAlchemy 靠 import 登记表。`app/models/__init__.py`
   是模型注册中心，`app/infra/db.py` 强制导入它。漏了会报
   `NoReferencedTableError`，而且**启动时不报错、第一次真写数据才崩**。
3. **`alembic.ini` 必须保持纯 ASCII。** Alembic 按系统 locale 读它，
   中文 Windows（GBK）下只要有一个中文字，所有 alembic 命令都会崩。



## 跑测试

```bash
python -m pytest                                   # 全部 89 项
python -m pytest tests/ --ignore=tests/integration # 只跑单元测试（56 项，0.07 秒）
python -m pytest tests/integration/                # 只跑集成测试（33 项）
python -m pytest -v                                # 列出每个测试的名字
```

### 三层测试，各管什么

| 层 | 位置 | 碰数据库吗 | 测什么 | 数量 |
|---|---|---|---|---|
| 单元测试 | `tests/*.py` | **不碰** | 规则算得对不对（库存公式、状态机、权限矩阵、有效期、逆向） | 56 |
| 集成测试 | `tests/integration/` | 连**独立测试库** | 系统真的能不能用（真库、真 HTTP、真事务） | 33 |
| 验证脚本 | `verify_*.py` | 连**开发库**+真实网络 | 网络层也没问题（需先起服务） | 47 |

单元测试 0.07 秒跑完，机器上没装数据库也能跑。
集成测试会自动建一个叫 `ivdref_test` 的独立数据库，**不会碰你的开发库**——
你在 `/docs` 里手工录入的数据不会被测试清空。

### 集成测试的三个设计要点

1. **每个测试自己准备前置数据。** 不依赖执行顺序，任何一个都能单独跑：
   ```bash
   python -m pytest "tests/integration/test_flow.py::test_发货后可用库存是2而不是0"
   ```
2. **每个测试跑之前重置测试库**（`fresh_seed` 夹具，`autouse=True`）。
   改一个测试不会连累别的，失败时一眼看出是哪一步坏了。
3. **依赖覆盖把接口指向测试库**（`app.dependency_overrides[get_db]`）。
   业务代码一行都不用改——这是依赖注入带来的可测试性。

### 关键回归测试

`tests/test_stock_engine.py::TestQ3Regression` 用一组固定业务数据（入库 6 / 订单 4 / 已发 2）
验证库存口径不会算错；`tests/integration/test_flow.py::test_发货后可用库存是2而不是0`
则从 HTTP 接口层面再验证一遍：入库 6、发货 2 之后可用库存是 **2**。

## 目录结构

```
app/
├── domain/      领域层：纯业务规则，不依赖框架，可单独测试
│   ├── stock_engine.py   ★ 库存口径引擎（全项目唯一公式来源）
│   ├── order_fsm.py      ★ 订单状态机（履约轴 / 资金轴分离）
│   ├── permission.py     ★ 权限矩阵（角色 × 资源 × 操作）
│   ├── allocation.py     交易主体锁定
│   ├── reversal.py       逆向流程规则
│   ├── expiry.py         资质有效期判定（临期 30 天）
│   └── money.py          金额计算（Decimal）
├── models/      数据模型（SQLAlchemy ORM）
│   ├── __init__.py       ★ 模型注册中心（新增模型必须在这里登记）
│   ├── identity.py       组织与用户
│   ├── catalog.py        商品、资质、凭证、供应/销售关联
│   ├── order.py          供应订单、销售订单
│   ├── inventory.py      库存流水、仓库
│   ├── finance.py        收付款、逆向单据
│   ├── onboarding.py     医院归属申请
│   └── requisition.py    缺货需求单
├── services/    应用层：业务编排 + 事务边界
│   ├── stock_service.py       库存取数与流水写入
│   ├── fulfillment_service.py 入库 / 发货
│   ├── finance_service.py     收款
│   ├── reversal_service.py    退货 / 冲销 / 盘点
│   ├── onboarding_service.py  开户 + 医院归属
│   ├── catalog_service.py     商品 / 资质 / 凭证 / 仓库
│   ├── relation_service.py    供应关联 / 销售关联
│   ├── order_service.py       订单创建 / 取消 / 查询
│   ├── requisition_service.py 缺货需求单 + 转采购
│   └── directory_service.py   名录：按数据范围给"id → 名称"
├── infra/       基础设施：数据库、安全、审计、外发网关、分页
├── api/         路由层：HTTP 接口
│   ├── auth.py / routes.py / onboarding.py / catalog.py / orders.py / requisitions.py
│   └── directory.py  名录接口（组织名录、商品名录）
├── schemas/     请求/响应数据结构（Pydantic）
└── web/         ★ 前端（FastAPI 直接托管）
    └── static/
        ├── index.html        页面骨架（只有 3 个容器 + 一串 script）
        ├── css/app.css       设计系统：颜色/圆角/阴影变量 + 组件样式
        └── js/
            ├── core.js       内核：请求、登录态、格式化、弹窗、表格、权限镜像
            ├── app.js        应用骨架：侧栏、顶栏、哈希路由、启动
            └── pages/        9 个页面，每个文件只管自己那一页
tests/
├── conftest.py        共享工具（不含数据库夹具，单元测试保持零依赖）
├── test_*.py          单元测试（不碰数据库）
└── integration/
    ├── conftest.py    ★ 数据库夹具：建测试库 / 跑迁移 / 重置数据 / 依赖覆盖
    ├── test_flow.py   履约、财务、逆向闭环
    └── test_manage.py 业务写入口全链路
alembic/         数据库迁移脚本
seed.py          种子数据
verify_flow.py   履约/财务/逆向闭环验证（走真实网络）
verify_manage.py 业务写入口全链路验证（走真实网络）
pytest.ini       pytest 配置
start_dev.bat    一键启动（数据库 + 服务）
```

## 设计约束（不要破坏）

1. **库存数量只能由流水推导。** 不存冗余字段，任何模块不得自己写 SQL 算库存。
2. **资金状态与履约状态彻底分离。** 发货不得修改收款状态。
3. **流水只追加，不修改不删除。** 纠错靠反向流水。
4. **逆向操作必须关联原单据、写原因、账务调整必须审批。**
5. **敏感配置只走环境变量。** 代码里不出现任何密钥。
