# Bitdge 需求文档 · 电脑网页端与服务器端

> 版本：v1.13 · 2026-12-23（v1.13：更正实现方标注——前端由 KIMI 实现，无豆包）
> 产品：Bitdge（域名 bitdge.com，品牌拼写固定为 **Bitdge**，不是 BitEdge）
> 范围：**电脑网页端（bitdge.com）+ 腾讯云服务端**（采集 / 存储 / 接口 / 转发推送）。安卓 App 见 `Bitdge需求文档-APP端.md`；总索引见 `Bitdge需求文档.md`。
> 分工：AI 只负责 UI 设计 + 需求/规格维护；网页前端与安卓 App 由 **KIMI** 实现（无豆包），腾讯云监控与转发程序由服务端 BOT 完成。
> 设计稿：`design/design-bitdge-web.html`（v1.5）、`design/design-bitdge-panel.html`（v2.1）、`design/design-perp-monitor.html`、`design/design-financial-calendar.html`。

---

## 1. 产品与系统架构

Bitdge = 监控**指定推特 KOL 发言** + **Hyperliquid 交易员开单**，推送到**电脑网页（bitdge.com）**与安卓 App。

```
推特 KOL / 合约交易员（公开接口）
        │
        ▼
腾讯云服务器：collectors → SQLite → FastAPI（同源 /api/*、/ws）
        │                         ↳ Bark / Telegram 外发（可关闭）
        ├──▶ 电脑网页 bitdge.com（三栏，只读）
        └──▶ 安卓 App（见 App 分册）
```

- 双端**同源数据、不同布局**：网页是桌面三栏，App 是手机原生流程。
- 后端监控程序 + 转发程序在腾讯云；前端只消费接口，不直连推特 / Hyperliquid。
- 推特 `auth_token` 等凭据只留服务端，不进入前端与公开仓库。
- 口径类决策（盈亏算法、信号阈值、告警条件）归用户，实现方不擅自改动。

---

## 2. 电脑网页端（bitdge.com）

### 2.1 布局与导航

- 桌面三栏：**左侧栏 212px + 中间动态流 + 右侧监控概览（宽 340px）**，固定同源消费 API，WS 实时 + 30s 轮询兜底，明暗双主题、红涨绿跌、全部 token 化。
- 左侧「监控中心」平铺四个**独立菜单项**：**实时动态流 / 合约面板 / 金融日历 / 告警中心**。
  - 合约面板、金融日历是**独立入口**，不在同一页面用子页切换条切换。
  - 合约面板直接以 Bitdge 原生外壳呈现，**不用 iframe 嵌旧「投资仪表盘」**。
- 右侧监控概览：4 个统计卡（监控 KOL 3 / 监控交易员 2 / 今日动态 24 / 未读告警 3）+「总览（默认）/ 持仓 / 交易记录 / 名单」四段切换 + AI 研判摘要 + 最新告警。
- 侧栏另有「监控名单：推特 KOL / 合约交易员」（**只读**，无增删改）。

### 2.2 动态流（网页）

- 三栏中间列，推文 / 开单 / 成交明细 / 持仓快照等卡片；相对 App 另保留 🔥 高信号 / 来源 / 对象 / 排序下拉。
- 卡片字段与 App 同口径（详见 App 分册 §3.1 / §3.2 / §3.3，以及下方 §4.3 数据自洽）。
- 推文卡：真实头像 / 真实昵称 / 认证 / `@handle` / 粉丝数 / 真实发布时间 / 原文（`$代币` 高亮）/ 中文译文（`.tweet-zh` + 「译」徽标）/ 标签 / 信号徽章 / 互动数 / 原文链接；头像用 `.avatar img`（`object-fit:cover`、`referrerpolicy="no-referrer"`，失败移除回退首字母）。
- **中文译文可读性（红线）**：译文文字必须用高对比 `--text-translate`（暗 `#e2e8f0` / 亮 `#1e293b`），对 `--bg-elev` 对比度 ≥ 10:1；禁用 `--text-secondary` / `--text-dim` 显示译文；仅外文推文显示。

### 2.3 合约面板（原合约监控）

1:1 集成原 7 模块，数值与旧页同源：

1. 交易员身份条（别名 + `HYPERLIQUID` + 地址可复制 + 状态 + 外部链接）
2. 4 资产卡（账户权益 / 总持仓价值 / 可用保证金 / 杠杆率）
3. 业绩表现 6 项（1W）
4. 方向偏向条（多头 90.5% / 空头 9.5%，当前持仓时点快照，不随周期切换）
5. 权益曲线（1W）
6. 当前持仓表（5 仓 11 列）
7. 交易记录表（8 笔 8 列）

### 2.4 金融日历

6 块：政策焦点、NVDA 风险、近期预告 5 卡、筛选 13 件、月历、当日详情 + 本月 13 件全量表。
接口：`GET /api/calendar/events?from=&to=&types=`；时间统一北京时间 UTC+8。

### 2.5 网页端不开放系统设置与 API 地址替换（红线，2026-12-23）

**网页端（bitdge.com）不提供任何系统设置能力**，尤其不允许访客替换 API 地址（防篡改 / 防劫持）：

- **无系统入口**：侧栏不设「系统」分组，无「设置」页、无「转发配置」入口，无任何系统设置表单、开关或保存按钮。
- **API 地址固定同源**：前端只按当前域名同源调用 `/api/*`（及 `/ws`）；不提供 API 地址输入框，不读写 `localStorage` 的 `bitdge_api`，不接受 URL 参数覆盖 API 基址，不加载第三方 API。
- **代码清理**：移除 `data-view="settings"` 导航、`#view-settings` 视图、`#api-base-input` / `#api-base-save`、`localStorage('bitdge_api')` 与 `API_BASE` 覆盖逻辑；视图表去掉 `settings`。
- **配置边界**：API 地址、转发配置与监控名单配置仅在服务端维护；名单写操作仅允许 App「我的」经管理员口令校验后调用（§3.5），网页端只有只读展示；App 端个人偏好不作用于网页端。
- **目的**：避免他人把网页数据源改到伪造服务、注入错误行情或篡改展示数据；部署域名或反代变动由管理员修改服务器 / nginx 配置。

### 2.6 网页端名单

- 网页端只读展示监控名单（推特 KOL / 合约交易员），无添加 / 编辑 / 删除 / 暂停入口与弹层。
- `GET /api/watchlist` 为唯一公开名单接口；`POST/PATCH/DELETE /api/admin/kols*` 仅 App 管理页携带管理员口令调用（§3.5）。

---

## 3. 服务端（腾讯云）

### 3.1 采集

- **推特 KOL**：按 `config.json` 的 `twitter_accounts` 扫描；后端 `twitter_backend` = `auto`（默认 selenium→srv→graphql→syndication 自动降级）| `selenium` | `srv` | `graphql` | `syndication`；`fixture` 通道用于联调。
  - 防封红线：每账号每小时 ≤ 3 轮 + 固定抖动；401/403 自动停 30 分钟、429 停 15 分钟；间隔 `twitter_interval` 默认 1200s。
  - **昵称 / 头像 / 粉丝数 / 认证（红线，v1.7）**：推文数据必须带 `screen_name`、`name`（推特真实昵称）、`avatar`（`profile_image_url_https`）、`followers`（`followers_count`）、`verified`；五条通道统一解析（`name` 为回退 handle 时不得覆盖已有真实昵称）；每轮把账号资料合并写入采集状态 `profile`（`name` / `avatar` / `followers` / `verified` / `screen_name` / `updated_at`）并随 `collect_state` 持久化；`config.json` 的 `name` 只是管理员别名，不得冒充昵称。
- **合约交易员**：`traders[]`（`name / platform(hyperliquid|binance|okx) / address|portfolio_id|unique_code / link / enabled`）；币安 / OKX 用持仓差分，Hyperliquid 用真实成交流水（`clearinghouseState` / `userFills`）。

### 3.2 数据与持久化

- 事件入库 SQLite（`data/bitdge.db`，运行产物不入库）；采集游标在 `collect_state`，重启不丢；首次运行对每条监控只建基线、不推送。
- 配置 `server/config.json`（从 `config.example.json` 复制，密钥走环境变量优先）：
  - `twitter_accounts[]`：`screen_name / name / enabled`（可加 `fixture`）；
  - `twitter_auth_token` / `twitter_ct0`（环境变量 `TWITTER_AUTH_TOKEN` / `TWITTER_CT0` 覆盖）；
  - `channels`（`bark` / `telegram` / `[]`）、`min_notify_notional`（默认 $100K）、`poll_seconds`（默认 60）；
  - 密钥 `BARK_KEY` / `TG_BOT_TOKEN` / `TG_CHAT_ID` 走环境变量。
- 环境变量 `BITDGE_ADMIN_TOKEN`：开启 App 名单管理（§3.5）；**不配置则写接口一律 403，全站保持只读**。

### 3.3 告警规则（`analysis.py`）

- `big_open`：新开 / 加仓名义 ≥ `min_notify_notional`；
- `liquidation`：标记价距强平价 < 5%（同一持仓 1h 报一次）；
- `repeat_mention`：同一 KOL 1h 内对同一币种提及 ≥ 3 次；
- `close_pnl`：平仓（盈利 📈 / 亏损 📉）——**不进信号**。

### 3.4 信号聚合（`GET /api/signals`，2026-12-23 新增；App 端 UI 名为「信号」，与接口同名）

把 `alert` 事件按「类型 + 币种」**1 小时内合并去重**，只保留三类可执行信号（按 `alert` 的 `type` 映射）：

| 信号 `type` | 来源告警 | 展示 `kind` | 优先级 | 动作 |
|---|---|---|---|---|
| `consensus` 共识提及 | `repeat_mention` | consensus（天蓝） | 高优先 | 看动态（`tab=feed`） |
| `big` 大额开仓 | `big_open` | big_open（红） | 高优先 | 看持仓（`tab=monitor`，带 trader） |
| `risk` 风险预警 | `liquidation` | risk（琥珀） | 需留意 | 看持仓（`tab=monitor`，带 trader） |

- 每条返回：`id / type / kind / priority / title / coin / trader / kol / evidence[] / why / time / ts / unread / count / actions[]`。
- 同 `(type, coin)` 在 1 小时窗口内合并为 1 条最新，`count` 计数，证据追加「近 1 小时同类合并 N 条」；`close_pnl` 排除。
- 返回 `counts{total, high, unread}`；`unread` 由告警已读状态推导；`POST /api/alerts/read` 仍负责全部已读。
- 无数据时客户端回退 `GET /api/alerts`。

### 3.5 名单安全模型：读公开、写受控（2026-12-23 修订，替代 v1.5「全端只读」）

**公开读、受控写**：名单（推特 KOL / 合约交易员）在所有公开页面只读；唯一写入口为 App「我的 → 管理推特 KOL」，必须通过管理员口令。

- **认证**：请求头 `X-Admin-Token` 与服务端环境变量 `BITDGE_ADMIN_TOKEN` 做常量时间比较（hmac.compare_digest）。
  - 未配置 `BITDGE_ADMIN_TOKEN` → **`403 {"error":"admin_disabled"}`**（默认关闭，保持只读）；
  - 缺失 / 错误 → **`401 {"error":"unauthorized"}`**；
  - 重名 → **`409 {"error":"duplicate_handle"}`**；非法 handle → **`422 {"error":"invalid_handle"}`**；不存在 → **`404 {"error":"not_found"}`**。
- **接口**：
  - `GET /api/admin/ping`：校验口令，200 `{"ok":true}`；
  - `POST /api/admin/kols`：`{handle, name?, enabled?}` 新增（handle 去 `@`，校验 `[A-Za-z0-9_]{1,15}`）；
  - `PATCH /api/admin/kols/{handle}`：改备注名 / `enabled` / `new_handle`；
  - `DELETE /api/admin/kols/{handle}`：删除（仅停止后续采集，历史动态保留）。
- **持久化**：读 `config.json` 原文 → 只改 `twitter_accounts`（不覆盖密钥等其他字段）→ 写临时文件后 `os.replace` 原子替换 → `load_config()` 热更新；下一轮采集自动补抓昵称 / 头像 / 粉丝数。
- **安全**：口令只存 App 内存会话，不落盘、不进日志、不拼 URL；网页端无写入口；匿名 / 旧客户端伪造请求无有效 token 一律 401。
- **交易员**：字段含平台 / 地址 / 组合参数，仍在服务器 `config.json`（`traders`）维护；App 只显示数量。
- **管理员兜底**：仍可直接编辑 `server/config.json` → 校验 JSON → 重启 `bitdge` 生效。

### 3.6 推送与实时

- Bark / Telegram 外发（`channels` 配置；生产用 `[]` 关闭，由旧 talksignal 负责，保持不变）。
- `WS /ws` 新事件实时广播（归一化卡片 `{event:"new", card:{...}}`）；`GET /api/events?since_id=` 增量兜底。
- `POST /api/alerts/read`：全部已读。

### 3.7 运行与部署（腾讯云）

```bash
cd server
cp config.example.json config.json   # 填配置
python monitor.py            # 常驻：采集循环 + API(8000)
python monitor.py --once     # 单轮调试
python monitor.py --test     # 自检推送
python monitor.py --replay   # 补发失败队列
```

- 依赖：Python ≥ 3.10、`pip install fastapi uvicorn`；selenium 通道需 Chrome + chromedriver（或 `undetected-chromedriver`）。
- 部署：`scp -r bitdge/ user@server:/tmp/` → `sudo bash /tmp/bitdge/deploy/install.sh`（复制到 `/opt/bitdge` + systemd + 开机自启）。
- 前置：① 海外地域（香港 / 新加坡 / 硅谷）；② 推特通道被 X 风控时换后端或配代理（`proxy`）；③ 密钥全部写 `/opt/bitdge/bitdge.env`（EnvironmentFile 引用，不入库）；④ 开启 App 名单管理需在 `bitdge.env` 加 `BITDGE_ADMIN_TOKEN=<随机长串>`（`openssl rand -hex 24`）并重启，不配置则写接口 403。
- 日志：`sudo systemctl status bitdge` / `journalctl -u bitdge -f`。

---

## 4. 全局规则（网页端与服务器适用）

### 4.1 时间口径

- 全站统一**北京时间 UTC+8**，精确到分钟（`YYYY-MM-DD HH:MM` 或列表简写 `MM-DD HH:MM`）。
- 推文时间 = 推特原文 `created_at` 转 UTC+8，不是抓取 / 入库时间；开单与交易记录取 Hyperliquid 成交时间；告警 / 信号取触发时间。
- 禁止「X 分钟前 / 小时前」等相对时间；接口下发 ISO8601 并带 `+08:00` 偏移量，前端固定按 UTC+8 渲染到分钟。
- 全站时间说明（如「推文 = 原文发布时间」）不放在首屏页头，写在详情 / 页脚细节中。

### 4.2 配色口径

- **红涨绿跌**：开多 / 盈利红 `--up`，开空 / 亏损绿 `--down`。
- 来源 tag 中性：推文天蓝、合约开单 / 成交明细靛蓝；信号色只做语义强调；强平价用琥珀警示。
- 危险操作（仅 App 管理页）使用独立 `--danger`（暗 `#ef4444` / 亮 `#dc2626`），不与涨跌色混用；公开页面无危险操作入口。

### 4.3 数据自洽（校准样本，双端同源）

- `ROE = uPnL ÷ 保证金`；开仓价 = 加权均价；uPnL 与开仓→标记涨幅一致；强平价按杠杆反推；方向色与盈亏色分开；各处计数一致。
- 校准样本：账户权益 **$3,842,156.80**（可用保证金 $923,736 + 总持仓价值 $2,918,420）；杠杆率 3.16x；未实现盈亏 +$344,820；5 仓 ROE 38.18% / 52.04% / 46.21% / 64.73% / 26.76%；方向偏向多头 90.5% / 空头 9.5%；8 笔交易记录。
- BTC 多单示例：开仓 $94,280 / 标记 $103,420 / 4x / 仓位 $1,240,500 / 保证金 $310,125 / uPnL +$118,420 / ROE +38.18% / 强平 $78,150（三笔建仓 $480K + $450K + $310.5K = $1,240.5K）。
- 成交明细示例：BTC 加仓 $94,280 × 3.29 = $310,181；SOL 减仓 100 × $212.60 = $21,260，相对开仓 $184.20 已实现 +$2,840；链上猎手 ETH 空单 $3,865 → $4,620、4x、仓位 $68,220、保证金 $17,055、uPnL −$13,320、ROE −78.1%、强平 $4,820（距 4.3%）。

### 4.4 网页字号

正文 14–15px、表格 13px、辅助 / 标签 12px 保底、页面主标题 21px、侧栏 14.5px；明暗双主题、全 token 化。

### 4.5 品牌与 LOGO

- 品牌英文固定 **Bitdge**，域名 `bitdge.com`；不得写成 BitEdge。
- LOGO：`design/bitdge-logo.svg`（64×64 圆角方底，暖色渐变 `#F6A98B → #F7C88E → #F2A6B8`，双流汇聚成信号，无字母）；网页侧栏 26×26 内联 SVG。

---

## 5. 接口契约

| 能力 | 接口 | 说明 |
|---|---|---|
| 动态流 | `GET /api/feed?type=all\|tweet\|trade&high=1&limit=` | 推文 + 开单混排，含真实发布时间（+08:00）；`card` = `tweet` / `trade`；trade 卡按 `action`（`open` / `add` / `reduce` / `close` / `fill`）区分开单与成交明细；tweet 卡含 `name`（真实昵称）/ `avatar`（200×200）/ `followers` / `verified`，旧事件按账号资料回填；含 `counts` |
| 信号（App UI 名；接口沿用 signals） | `GET /api/signals?limit=` | 聚合后的信号列表：`type`（`consensus` / `big` / `risk`）/ `kind` / `priority` / `title` / `coin` / `trader` / `kol` / `evidence[]` / `why` / `time` / `ts` / `unread` / `count` / `actions[]`；同类型同币种 1 小时内合并；`counts{total,high,unread}` |
| 告警（原始） | `GET /api/alerts?limit=` / `POST /api/alerts/read` | 原始告警事件（信号的数据源与回退）；标记已读 |
| 名单查询（只读） | `GET /api/watchlist` | KOL（`id / alias / name 真实昵称 / screen_name / avatar / followers / verified / enabled`）+ 交易员（`positions / equity / notional / n_positions`）；公开端仅此读接口 |
| 单交易员详情 | `GET /api/perp/{name}` | 交易员持仓 `positions` + 逐笔成交 `fills[]`（`px` / `sz` / `side` / `dir` / `closed_pnl` / `time` / `notional`）+ 账户摘要 |
| 监控数据（App） | `GET /api/perp/{name}`、`GET /api/watchlist` | 持仓取 `positions`、交易明细取 `fills[]` |
| AI 研判 | `GET /api/ai-insight` | 近 1h 聚合（提及热度 / 交易 / 清算风险，规则版） |
| 金融日历 | `GET /api/calendar/events?from=&to=&types=` | 宏观 / 财报 / 政策事件 |
| 管理员口令校验 | `GET /api/admin/ping` | 请求头 `X-Admin-Token`；200 `{ok:true}` / 401 / 403 `admin_disabled` |
| 名单管理（仅管理员） | `POST /api/admin/kols`、`PATCH /api/admin/kols/{handle}`、`DELETE /api/admin/kols/{handle}` | 仅 App「我的 → 管理推特 KOL」调用；`X-Admin-Token`；错误码 401 / 403 / 409 / 422 / 404；只改 `twitter_accounts`，原子写 `config.json` 并热更新 |
| 原始事件 / 实时 | `GET /api/events?since_id=`、`WS /ws` | 增量兜底 / 新事件实时广播（`{event:"new", card:{...}}`） |
| 健康检查 | `GET /api/health` | 健康检查 |
| Hyperliquid（服务端） | `clearinghouseState` / `userFills` | 持仓与成交，POST `api.hyperliquid.xyz/info` |

> 网页端 API 基址**固定同源**（当前域名下的 `/api/*` 与 `/ws`），不提供替换 API 地址的入口。

---

## 6. 设计交付索引（仓库内 `design/` 目录）

| 文件 | 内容 |
|---|---|
| `design/design-bitdge-web.html` | 电脑网页端三栏稿（v1.5，动态流 + 合约监控视图），右栏名单只读；KOL 真实昵称/头像 |
| `design/design-bitdge-panel.html` | 主站原生外壳 v2.1（左侧四独立入口：动态流 / 合约面板 / 金融日历 / 告警） |
| `design/design-perp-monitor.html` | 原合约监控独立页（数据源，保留） |
| `design/design-financial-calendar.html` | 原金融日历独立页（数据源，保留） |
| `design/bitdge-logo.svg` / `.png` | 品牌 LOGO 矢量 / 预览 |
| `design/Bitdge网页端设计说明-给KIMI.md` | 网页端实现逐项说明 + 验收 |
| `design/Bitdge合约面板设计说明-给BOT.md` | 合约面板 / 金融日历改造说明 + 验收 |
| `design/合约监控设计说明-给豆包.md` | 原合约监控字段与计算口径 |
| `design/金融日历设计说明-给豆包.md` | 原金融日历字段与口径 |
| `design/Bitdge交接说明-2026-12-23.md` | 历次改造记录（提交、上线步骤、后台维护、验收与遗留项） |

网页预览：直接用浏览器打开对应 `.html`（单文件，内联样式与 SVG，无外链依赖）。

---

## 7. 验收清单（网页端 + 服务器）

- [ ] 品牌拼写全部为 **Bitdge**；网页侧栏 LOGO 26×26。
- [ ] 全站时间为北京时间 UTC+8、精确到分钟；推文取原文发布时间；无相对时间文案。
- [ ] 网页动态流卡片字段齐全，外文推文有中文译文；译文为高对比 `--text-translate`（对比度 ≥ 10:1），不发灰；红涨绿跌、来源 tag 中性。
- [ ] KOL 头像与昵称：网页推文卡 / 右栏监控中 / 名单显示**真实头像与真实昵称**（非仅 @handle、非首字母、非配置别名）；`/api/feed` 每条 tweet 卡与 `/api/watchlist` 每个 KOL 的 `avatar` 非空可访问、`name` ≠ handle；图片失败/缺字段回退首字母且无裂图。
- [ ] 网页右栏四态可用（默认总览）；合约面板 1:1 覆盖原 7 模块，金融日历 1:1 覆盖 6 块；左侧为独立入口，无 iframe、无子页切换条。
- [ ] 网页端无「系统」分组、无「设置」/「转发配置」入口与设置视图；无 API 地址输入框，`localStorage` 无 `bitdge_api`，所有请求均为同源。
- [ ] 网页端与公开页无名单写入口；公开端只有 `GET /api/watchlist`。
- [ ] 名单接口权限：`/api/admin/kols*` 无 token 返回 401，未配置 `BITDGE_ADMIN_TOKEN` 返回 403；配置后 `X-Admin-Token` 正确可添加 / 编辑 / 暂停 / 删除并写回 `config.json`（保留密钥字段、热更新）。
- [ ] `GET /api/signals` 仅三类、同类型同币种 1h 合并、`close_pnl` 不入信号、计数正确；无数据客户端回退 `/api/alerts`。
- [ ] 数据满足 §4.3 自洽口径，各处计数一致。
- [ ] 明暗双主题均可读，颜色全 token 化；网页 340px 右栏无溢出截断。
- [ ] 服务端密钥只存服务端（环境变量优先），任何 API 不返回；公开仓库不含 `server/config.json`、`bitdge.keystore`、`.env`、`data/*.db`、`logs/`。
- [ ] 前端 / 网页不出现任何密钥 / token；不直连推特 / Hyperliquid。

---

## 8. 变更记录（网页端与服务器）

- **v1.13 · 2026-12-23**：更正实现方标注——网页前端与安卓 App 均由 **KIMI** 实现（无豆包），服务端由服务端 BOT 实现；内容与接口无变化。
- **v1.12 · 2026-12-23**：同步 App 端 UI 更名——App 端「告警」页统一叫**「信号」**（与 `GET /api/signals` 同名；v1.11 重设计内容保留）；服务端、网页端与接口均无改动，`GET /api/alerts` / `POST /api/alerts/read` 保留。
- **v1.11 · 2026-12-23**：同步 App 端「监控 / 告警」重设计（细则见 APP 分册 v1.11 §3.2 / §3.3）；服务端与接口不变——`GET /api/signals` 在 App UI 称「告警」，`POST /api/alerts/read` 保留。
- **v1.10 · 2026-12-23**：需求文档按端拆分，本册为**电脑网页端 + 服务器端独立需求**（自总需求 v1.9 拆出，内容等价）；补 §3.5 管理员接口错误码表与 §5 接口表。
- **v1.9 · 2026-12-23**：首屏时间说明条去除（与 App 同步口径：时间说明写在细节，不放页头）。
- **v1.8 · 2026-12-23**：新增 `GET /api/signals` 信号聚合；新增 `/api/admin/kols*` 与 `BITDGE_ADMIN_TOKEN`（读公开、写受控，替代 v1.4–v1.7 全端只读）；名单写回 `config.json` 的 `twitter_accounts` 并热更新；`/api/perp/{name}` 供交易明细。
- **v1.7 · 2026-12-23**：KOL 真实昵称 / 头像 / 粉丝数 / 认证抓取与下发（五通道统一、`profile` 持久化、`/api/feed` 与 `/api/watchlist` 回填、头像 200×200）。
- **v1.6 · 2026-12-23**：中文译文高对比 `--text-translate`（暗 `#e2e8f0` / 亮 `#1e293b`），禁用灰色显示译文；字段更名「中文译文（「译」徽标块）」。
- **v1.5 · 2026-12-23**：网页端不开放系统设置（去「系统」分组、无设置页、不可替换 API 地址，前端固定同源）。
- **v1.4 · 2026-12-23**：服务端清理名单写函数（后于 v1.8 以受令牌保护的 `/api/admin/kols*` 重新提供写能力）。
- **v1.3 · 2026-12-23**：移除名单全部增删改（历史阶段；v1.8 起改为读公开写受控）。
- **v1.2 · 2026-12-23**：合约面板与金融日历改为左侧独立入口并去 iframe；推文改真实发布时间、全站统一北京时间到分钟。
- **v1.1 · 2026-12-22**：LOGO 定稿（双流汇聚成信号）、品牌纠正为 Bitdge、监控四态完整集成原合约监控。
