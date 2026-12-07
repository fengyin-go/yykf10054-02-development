# 故障诊断台

本地分类模型根据设备运行参数和历史检修记录判断故障类型，展示判断依据并将低置信度预测交给人工研判。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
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
| 设备台账 | `device` | 设备 | 设备编号、设备名称、设备类型 |
| 运行参数 | `parameter` | 参数 | 参数编号、参数名称、当前数值 |
| 诊断模型 | `model` | 模型 | 模型版本、训练日期、准确率值 |
| 诊断预测 | `prediction` | 预测 | 预测编号、设备编号、预测故障 |
| 人工研判 | `review` | 研判 | 研判编号、原预测项、研判意见 |
| 维修记录 | `repair_log` | 维修记录 | 记录编号、故障类型、报修时间 |
| 传感器校准 | `sensor` | 传感器 | 传感器编号、安装位置、校准日期 |
| 趋势分析 | `trend` | 趋势 | 趋势编号、参数编号、变化方向 |
| 振动监测 | `vibration` | 振动 | 监测编号、振动频率、振幅数值 |
| 温度热像 | `thermal` | 温度 | 热像编号、最高温度、异常区域 |
| 润滑油分析 | `lubrication` | 润滑油 | 油样编号、采样日期、粘度数值 |
| 部件关联 | `component` | 部件 | 部件编号、部件名称、适用设备 |
| 训练样本 | `training` | 样本 | 样本编号、故障现象、标注类型 |
| 纠错记录 | `feedback` | 纠错 | 纠错编号、错误预测、正确故障 |
| 停机记录 | `downtime` | 停机 | 停机编号、设备编号、停机时长 |
| 诊断规则 | `rule` | 规则 | 规则编号、规则条件、故障类型 |
| 告警策略 | `alarm` | 告警 | 策略编号、告警级别、通知方式 |
| 检修计划 | `plan` | 计划 | 计划编号、设备编号、计划日期 |
| 可靠性指标 | `mtbf` | 可靠性 | 指标编号、MTBF值、MTTR值 |
| 诊断审计 | `audit` | 审计 | 审计编号、诊断时间、模型版本 |

## 诊断规则参与分类（诊断闭环）

诊断规则模块负责规则的登记、提交确认、确认与撤回；只有 **状态为「已确认」且条件可解析** 的规则会参加之后发起的诊断。草稿、待确认、已撤回规则以及条件写错无法解析的规则都会被排除，并在预测依据的「未参加计算的规则」中写明原因。

### 条件语法

`规则条件` 是一个只做文本匹配的安全表达式（不执行代码）：

- 裸关键词：`振动异常` —— 故障描述包含该词即命中（`出现振动异常` 这类叙述写法也能归一命中）；
- 显式包含：`包含(振动异常)`、`包含：绝缘`、`contains(绝缘)`；
- 否定：`不包含(绝缘)`、`不含振动`、`!振动`；
- 组合：`振动异常 且 绝缘`、`振动异常 AND 绝缘`、`振动异常 或 绝缘`、`(振动 且 异响) 或 温度`。

括号不配对、空关键词、悬空运算符等都会判定为「条件无法解析」，该规则不参与分类；规则列表接口会附带 `condition_valid` / `condition_error` / `weight_value` 只读字段，规则页对坏条件给出红色提示。

### 打分与派单

每笔诊断的分数构成透明可查：

1. 内置「本地词表分类模型」（`app/diagnosis/engine.py` 的 `MODEL_VOCABULARY`）按故障族命中特征词，每个命中故障族给一份固定模型基础分；
2. 每条命中的已确认规则把其 `规则权重`（无法解析时按 1.0 并标记缺省）加到 `故障类型` 的分数上；
3. 候选故障按 `模型分 + 规则分` 排序，置信度 = 该故障总分 / 全部候选总分之和（平局按词表与规则批次的稳定顺序）；
4. 置信度 `< 0.60`（`REVIEW_CONFIDENCE_THRESHOLD`）的预测在领取时自动在「人工研判」模块生成一条待确认研判单（意见中含模型词表依据、命中规则编号与权重）；达到阈值则领取后直接置为「已确认」可直接办理。

两条等权相反规则同时命中、且模型对两个故障族对称时，平局置信度恰为 `0.50`，必然进入人工研判；撤回其中一条后按当前规则重算，只剩单侧规则命中时置信度升高（例如权重均为 1 时为 `0.67`），可直接办理。

### 生命周期与不可变批次

- `POST /api/prediction/diagnose`（别名 `/api/prediction/diagnosis`、`/api/diagnose`）：入参 `{设备编号, 故障描述, 负责人?}` 或 `{values: {...}}`，创建状态为 `待领取` 的预测，返回完整 `diagnosis`（候选分数、模型依据、每条规则的命中情况与贡献、`batch` 规则批次快照、`excluded_rules`）；
- `POST /api/prediction/{id}/claim`（或通用动作 `POST /api/prediction/{id}/actions`，动作 `领取结果`，也兼容「领取预测结果」等措辞）：领取并发出结果，按实际置信度派单或直接办理；领取前会用冻结批次复算校验；
- `POST /api/prediction/{id}/recompute`，body `{"mode": "auto|snapshot|current"}`：
  - `snapshot`（`GET /api/prediction/{id}/recompute` 等价只读）：用该笔预测 `diagnosis.batch` 冻结的同一批规则重算，返回 `matches` 与差异；**已发出的预测只能这样复算，撤回规则不会换掉它的分数和命中规则**；
  - `current`：仅对尚未领取的预测生效，按当前已确认规则重算并替换结果（旧完整结果存入 `diagnosis_versions`，摘要存入 `diagnosis_history`）；对已发出预测调用会被拒绝改写并自动退回快照复算；
- `GET /api/prediction/{id}/diagnosis`：读取一笔预测的完整命中依据。

前端「诊断预测」页（`frontend/src/views/PredictionView.vue`，路由 `/prediction`）提供发起诊断弹窗、状态/关键词筛选、置信度条、命中规则权重 chips，以及依据弹窗中的分数构成表、模型词表命中、规则命中卡片、冻结批次（含规则当前状态对照）、排除规则清单、领取/重算/复算操作。

### 验收场景（可重复）

后端测试 `backend/tests/test_diagnosis.py` 用临时数据库完整覆盖：两条权重相同的规则（`振动异常→轴承故障`、`绝缘→电气故障`）+ 一条坏条件规则；同症状诊断得到 `0.50` 并派人工研判；撤回电气规则后直接领取的旧预测仍以同一批规则显示两条命中且复算一致；另一笔待领取预测按当前规则重算后只命中轴承、以 `0.67` 直接办理；撤回后新发起的同症状诊断规则依据只列轴承规则。

手工 HTTP 演练脚本见开发验证过程（标准库 urllib，可通过 `BASE` 环境变量指向任意后端或 Vite 代理）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
