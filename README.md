# 航次编排协作台

航运调度员、船长和港口代理共同编排航线、分配船舶、登记货物并跟踪每个航次的装载与到港状态。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/CharterSegmentView.vue 租约可用航段工作台
│   ├── src/data/modules.ts              21个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/charter.py   可租航段检索与航段使用请求接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/charter_lease.py 租期与航段凭证共享校验
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 船舶档案 | `vessel` | 船舶 | 船名、总吨位、载重吨 |
| 航线编排 | `route` | 航线 | 起运港、目的港、经停港口 |
| 航次编排 | `voyage` | 航次 | 船舶编号、航线编号、计划离港 |
| 货物登记 | `cargo` | 货物 | 货物品名、托运方、件数 |
| 船员排班 | `crew_shift` | 排班单 | 船员姓名、岗位、上船日期 |
| 燃料记录 | `fuel_log` | 燃料记录 | 船舶编号、加油港口、燃料类型 |
| 港口挂靠 | `port_call` | 挂靠记录 | 航次编号、挂靠港口、预计到港 |
| 箱号登记 | `container` | 集装箱 | 箱号、箱型尺寸、封条编号 |
| 气象预警 | `weather_alert` | 预警通知 | 预警海域、预警类型、预警等级 |
| 事故记录 | `accident_log` | 事故记录 | 发生时间、发生海域、涉事船舶 |
| 船舶检验 | `inspection` | 检验记录 | 船舶编号、检验类型、检验机构 |
| 通关申报 | `clearance` | 申报单 | 航次编号、申报类型、申报港口 |
| 租船合约 | `charter` | 合约单 | 租用船舶、承租方、日租金 |
| 租约可用航段 | `charter_segment` | 可租航段 | 可租时段、预计返航、占用状态、凭证编号 |
| 泊位安排 | `berth` | 泊位安排 | 港口名称、泊位编号、靠泊船舶 |
| 舱单编制 | `manifest` | 舱单 | 航次编号、货物清单、托运方汇总 |
| 航海日志 | `voyage_log` | 日志条目 | 航次编号、记录时刻、船位经纬度 |
| 船舶保养 | `maintenance` | 保养记录 | 船舶编号、保养项目、保养周期 |
| 船员证书 | `crew_cert` | 证书记录 | 船员姓名、证书类型、证书编号 |
| 调度指令 | `dispatch_note` | 指令单 | 接收船舶、指令内容、发出时间 |
| 费率核算 | `tariff` | 费率单 | 服务项目、计费单位、标准费率 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载真实业务差异并维持36题位容量。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 租船合约·可排航段

租船合约原先只能按条款检索；现在在 `charter_segment` 模块中按实际航次检索可排航段，
并显示占用状态。合约页的“租约可用航段表”按预计返航日筛掉晚于退租日的候选，
超出租期的航段不能提交保留/签认，也拿不到正式排期。

租期以具体时刻为准（示例“远洋一号”退租到 `2026-12-21 12:00`），
同船同一时段的航段互为相交候选，规则如下：

- 甲先提交保留 → 取得航段凭证，成为当时的“可签认人”。
- 乙用待处理号查询时能看到当前可签认人，消耗资格前不会误签。
- 相交航段上的后到请求进入候补，不能占用相交船期。
- 保留未兑现时撤销只进入“撤销处理中”，原凭证继续有效。
- 调度回应撤销后才释放占用，最早候补（跨相交航段）接续并重发签认。
- 撤销回应未到时丙也可提交，但调度查询会显示谁仍持有有效凭证。
- 航次签认必须凭关联的可租航段凭证，核对实际船、实际时段与航段一致。
- 占用失效后，原候补仍可用原待处理号查询办理结果。

专用接口（均在 `/api/charter` 下）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/segments` | 检索航段与占用状态，支持 `航次编号`、`租用船舶`、`合约编号`、`航段编号`、`可租时段起/止`、`占用状态`、`申请方`、`包含超期` |
| POST | `/segments/search` | 检索的 POST 形式 |
| GET | `/contracts/{id}/segments` | 合约页可用航段表，筛掉晚于退租日的候选 |
| GET | `/requests` | 按待处理号/申请方/航段查询办理结果 |
| GET | `/requests/{待处理号}` | 查询单笔办理结果与当前可签认人 |
| POST | `/requests` | 提交保留或签认请求（被占用时自动候补） |
| POST | `/requests/{待处理号}/cancel` | 发起撤销（未兑现时进入撤销处理中） |
| POST | `/requests/{待处理号}/respond` | 调度回应撤销 |
| POST | `/requests/{待处理号}/sign` | 凭有效凭证签认航次 |
| POST | `/segments/{id}/expire` | 标记占用失效 |

前端的“租约可用航段”页面（`/charter_segment`）承载检索、保留、待处理号查询、
撤销/回应/候补重发与凭凭证签认的完整操作。

领域：应用开发
子方向：web前端/全栈开发
