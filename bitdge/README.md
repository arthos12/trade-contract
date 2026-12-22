# Bitdge — 推特 & 合约开单监控

> v1.0.0 · 2026-12-22 · 设计稿与规格：workbuddy（`docs/design-bitdge-*.html`、`design/` 交接文档）

监控**指定推特 KOL 发言** + **合约交易员开单（Hyperliquid / 币安 / OKX）**，
事件推到**安卓 App** 与**电脑网页（bitdge.com）**。

```
┌────────────┐   ┌──────────────────────────────────┐   ┌──────────────┐
│ 推特 KOL    │   │ 腾讯云服务器（监控+转发程序）        │   │ 安卓 APP      │
│ 合约交易员  │──▶│ collectors → SQLite → FastAPI      │──▶│ 电脑网页       │
│ (公开接口)  │   │        ↳ Bark / Telegram 外发推送   │   │ (WS/轮询)     │
└────────────┘   └──────────────────────────────────┘   └──────────────┘
```

## 目录

| 目录 | 内容 |
|---|---|
| `server/` | 监控+转发+API 一体程序（Python，常驻） |
| `web/` | 电脑网页端单页（静态，可挂 nginx 或交给 API 进程托管） |
| `android/` | 安卓原生 App 源码 + 无 Gradle 构建脚本（`build.py`） |
| `deploy/` | 腾讯云部署：systemd 单元 + install.sh |
| `data/fixtures/` | 联调用假推文（fixture 通道） |
| `data/bitdge.db` | 事件库 SQLite（运行产物，不入库） |

## 一、需求说明

1. **监控推特内容**：配置的推特账号发新推 → 事件入库 → 动态流 + 告警/转发。
2. **监控合约开单**：交易员新开仓/平仓/加减仓（币安/OKX 用持仓差分，Hyperliquid 用真实成交流水）→ 事件入库 → 动态流 + 告警/转发。
3. **转发**：Bark、Telegram 外发；安卓 App 与网页端经 WebSocket `/ws` 实时收。
4. **显示端**：安卓 App（4 Tab：动态流 / 监控 / 信号 / 我的）+ 电脑网页（bitdge.com 三栏），同源数据、字段一致。

## 二、服务器端

### 2.1 环境

- Python ≥ 3.10，`pip install fastapi uvicorn`（仅 API 需要；采集器本身纯 stdlib）
- 推特通道若要 selenium 后端：服务器装 Chrome + chromedriver（或装 `undetected-chromedriver` pip 包）

### 2.2 配置 `server/config.json`（从 example 复制）

关键字段：
- `traders[]`：`name / platform(hyperliquid|binance|okx) / address|portfolio_id|unique_code / link / enabled`
- `twitter_accounts[]`：`screen_name / name / enabled`；开发联调可加 `"fixture": "data/fixtures/xxx.json"`
- `twitter_backend`：`auto`（默认 selenium→srv→graphql→syndication 自动降级）| `selenium` | `srv` | `graphql` | `syndication`
- `twitter_auth_token`：X 的 auth_token cookie，**只存服务端**（也支持环境变量 `TWITTER_AUTH_TOKEN` 覆盖）
- `twitter_ct0`：X 的 ct0 cookie，配合 auth_token 走 srv 已验证通道（环境变量 `TWITTER_CT0` 覆盖）
- `twitter_interval`：推特扫描间隔秒数（默认 1200，防封号红线：每账号每小时 ≤3 轮 + 固定抖动；401/403 自动停 30 分钟、429 停 15 分钟）
- `channels`：`["bark"]` / `["telegram"]` / 两者 / `[]`（**关闭外发**：事件仍入库 + WS 实时广播给 App/网页，不推 Bark/TG；2026-12-22 起生产配置用 `[]`，外发推送由旧 talksignal 负责，保持不变）；密钥走环境变量 `BARK_KEY` / `TG_BOT_TOKEN` / `TG_CHAT_ID` 优先
- `min_notify_notional`：大额开单告警阈值（名义价值，默认 $100K）
- `poll_seconds`：采集轮询间隔（默认 60s）

### 2.3 运行

```bash
cd server
cp config.example.json config.json   # 填配置
python monitor.py            # 常驻：采集循环 + API(8000) 同进程
python monitor.py --once     # 跑一轮（调试）
python monitor.py --test     # 自检推送
python monitor.py --replay   # 补发失败队列
```

首次运行对每条监控只建基线、不推送（避免开服刷屏）；采集游标持久化在 SQLite（`collect_state`），重启不丢。

### 2.4 API（前端只消费这些；契约 = design/Bitdge需求文档-网页端与服务器.md §5）

| 端点 | 说明 |
|---|---|
| `GET /api/health` | 健康检查 |
| `GET /api/feed?type=all\|tweet\|trade&high=1&limit=` | 动态流卡片（含 counts；每张卡带 `time` 字段；tweet 卡含 `name` 真实昵称 / `avatar` 200×200 / `followers` / `verified`，旧事件按账号资料回填） |
| `GET /api/alerts?limit=` / `POST /api/alerts/read` | 告警原始事件列表（unread 标记）/ 全部已读 |
| `GET /api/signals?limit=` | 信号（App UI 名；接口沿用 signals，2026-12-23 新增）：把 `alert` 事件按「类型 + 币种」1 小时内合并去重并补证据/「怎么看」/动作，返回 `signals[]` 与 `counts{total,high,unread}`；`consensus`（共识提及）/`big`（大额开仓）/`risk`（风险预警），`close_pnl` 不进信号 |
| `GET /api/watchlist` | 名单查询：KOL（`id`、`alias` 管理员别名、`name` 推特真实昵称、`screen_name`、`avatar`、`followers`、`verified`、`enabled`）+ 交易员（含实时持仓快照） |
| `GET /api/perp/{name}` | 单交易员合约详情 + 成交明细 `fills[]`（`px`/`sz`/`side`/`dir`/`closed_pnl`/`time`/`notional`），App「监控 · 交易明细」与动态流成交卡数据源 |
| `GET /api/ai-insight` | 近 1h 聚合（提及热度/交易/清算风险，规则版） |
| `GET /api/events?since_id=` | 原始事件增量（App 轮询兜底） |
| `WS /ws` | 新事件实时广播（归一化卡片 `{event:"new", card:{...}}`） |
| `GET /api/admin/ping` | 校验管理员口令（请求头 `X-Admin-Token`）；200 `{ok:true}` / 401 `unauthorized` / 403 `admin_disabled` |
| `POST /api/admin/kols` / `PATCH /api/admin/kols/{handle}` / `DELETE /api/admin/kols/{handle}` | 名单写入口（2026-12-23 新增，仅 App「我的 → 管理推特 KOL」使用）：新增 `{handle,name,enabled}`、改备注名/启用/改 handle、删除；校验管理员口令后原子写回 `config.json` 的 `twitter_accounts` 并热更新；重名 409 `duplicate_handle`、非法 handle 422 `invalid_handle`、不存在 404 `not_found` |

**时间口径（红线 4.1）**：所有卡片带 `time`（ISO8601，`YYYY-MM-DD HH:MM+08:00`）。
推文取原文 `created_at`，成交取 Hyperliquid 成交时间，告警取触发时间；前端禁止相对时间。

**中文译文（`text_zh`）**：非中文推文由服务端翻译并下发 `text_zh`，网页端与安卓端渲染为「译」徽标块（网页 `.tweet-zh` / 安卓 Cards.java），中文推文不显示译文块。
**译文可读性（2026-12-23 修订）**：译文文字必须用高对比 `--text-translate`（暗 `#e2e8f0` / 亮 `#1e293b`，Android `R.color.text_translate`），对 `--bg-elev` 背景对比度 ≥ 10:1，禁止用 `--text-secondary` / `--text-dim` 灰色显示译文。

**KOL 资料（昵称 / 头像，2026-12-23 修订，需求 v1.7）**：所有采集通道解析 `name`（真实昵称）、`avatar`（`profile_image_url_https`）、`followers`、`verified`，每轮合并写入 `collect_state` 的 `profile`；`/api/feed` 与 `/api/watchlist` 下发；头像转 200×200；`config.json` 的 `name` 仅作别名 `alias`，不得冒充昵称。旧事件缺昵称/头像时按 `screen_name` 回填；双端显示真实头像，失败/缺省回退首字母渐变圆。

**名单安全模型（2026-12-23 修订，v1.8「读公开、写受控」）**：`GET /api/watchlist` 仍公开只读；**写入口唯一**——App「我的 → 管理推特 KOL」，请求头 `X-Admin-Token` 必须等于服务端环境变量 `BITDGE_ADMIN_TOKEN`（未配置 → 403 `admin_disabled`，默认保持全站只读；缺失/错误 → 401 `unauthorized`）。口令只存 App 内存会话，不落盘、不进日志、不拼 URL；网页端无任何写入口。`contract` 交易员仍只由服务器 `config.json` 维护；`config.json` 直接改 + 重启仍作兜底。

**数据自洽口径（红线）**：ROE = 未实现盈亏 ÷ 保证金（保证金 = 仓位价值 ÷ 杠杆）；
开仓价 = Hyperliquid `entryPx` 加权均价；uPnL 与 开仓价→标记价 一致；强平价用交易所返回值。

### 2.5 告警规则（`server/analysis.py`）

- `big_open` 新开/加仓名义 ≥ `min_notify_notional`
- `liquidation` 标记价距强平价 < 5%（同一持仓 1h 报一次）
- `repeat_mention` 同一 KOL 1h 内对同一币种提及 ≥ 3 次
- `close_pnl` 平仓（盈利 📈 / 亏损 📉）

## 三、电脑网页端 `web/index.html`

- 单文件、原生 HTML/CSS/JS，明暗双主题（token 化，红涨绿跌）。
- **固定同源**消费 API（nginx 把 bitdge.com 指到 8000 端口即可）；**网页端不提供系统设置，不允许替换 API 地址**——无设置页、无 API 地址输入，前端不读写 `localStorage` 的 `bitdge_api`，所有请求（REST + WS）均发往当前域名。
- 三栏布局/卡片字段/计数一致按 `design/design-bitdge-web.html` 1:1；WS 实时 + 30s 轮询兜底。

## 四、安卓端 `android/`

- 需求见 `design/Bitdge需求文档-APP端.md`（App 端独立分册）；
- 原生 Java（零第三方库，minSdk 26），**4 Tab：动态流（推文/开单/成交明细/持仓快照，5 筛选）/ 监控（概况条 + 4 摘要 + KOL 持仓 + 交易明细 + 明细筛选）/ 信号 / 我的** + 开单详情页，卡片按 `design-bitdge-app.html`（v1.10，8 屏）。
- 首屏「动态流」页头极简：仅右上角铃铛 + 5 个筛选 chips，不放时间说明条 / AI 洞察条；时间口径写在卡片绝对时间与开单详情页脚注（北京时间 UTC+8）。
- 「我的」内含「管理推特 KOL」（管理员口令解锁的 `WatchlistManageActivity`：添加/编辑备注名与启用/删除）、「合约交易员」（服务器维护）、通知开关、数据源等。
- 轮询 REST（默认 30s），新告警发系统通知；明暗主题跟随系统（我的页可强制亮色）。
- API 地址：我的页可改，默认值在 `app/res/values/strings.xml` 的 `default_api_base`。

### 构建 APK（无 Gradle，跨平台）

```bash
# 依赖：JDK 17 + Android SDK（platform-34, build-tools 34.0.0）
export BITDGE_JDK=/path/to/jdk17
export BITDGE_SDK=/path/to/sdk
python build.py           # 产出 app/build/bitdge-v1.0.0.apk
python build.py install   # 构建 + adb 安装到已连接设备
```

首次构建自动生成 debug 签名 keystore（`android/bitdge.keystore`，勿入库）。
发布版需换正式签名并自行保管密钥。

## 五、部署到腾讯云（`deploy/`）

```bash
scp -r bitdge/ user@server:/tmp/
sudo bash /tmp/bitdge/deploy/install.sh     # 复制到 /opt/bitdge + systemd + 开机自启
```

前置条件：
1. **海外地域**（香港/新加坡/硅谷）。国内节点访问 OKX/X 会被 DNS 污染或拒绝（见 `deploy/README` 体检命令）。
2. 推特通道：本机 IP 被 X 风控时 selenium 也会 403 → 换后端（`twitter_backend`）或给服务器配代理（`proxy` 字段）。
3. 密钥全部走环境变量：写 `/opt/bitdge/bitdge.env`（install.sh 生成的 unit 会 EnvironmentFile 引用），不入库。
4. 开启 App 名单管理：在 `bitdge.env` 加 `BITDGE_ADMIN_TOKEN=<足够长的随机串>` 并重启；**不配置则写接口一律 403，全站保持只读**。

```bash
sudo systemctl status bitdge
journalctl -u bitdge -f
```

## 六、安全红线

- 推特 auth_token、Bark key、Telegram token **只存服务端**（环境变量优先），任何 API 不返回。
- 公开仓库（GitHub）永不含：`server/config.json`（真实 key）、`bitdge.keystore`、`.env`、运行产物（`data/*.db`、`logs/`）。
- 采集/展示接口公开只读（除「告警已读」标记）；名单写操作仅 `POST/PATCH/DELETE /api/admin/kols*`，必须携带与 `BITDGE_ADMIN_TOKEN` 一致的 `X-Admin-Token`，且只有 App「我的 → 管理推特 KOL」入口，网页端无写入口。
- `BITDGE_ADMIN_TOKEN` 只配在服务器环境变量，不入库、不进任何 API 响应；未配置时管理员写接口返回 403。

## 七、已知限制

1. 带单页/交易所都**不公开止损价**；信号天然滞后（是他"已经开了"，不是"准备开"）。
2. X 反爬强：selenium 通道在 IP 被风控时整体 403，程序会自动降级 graphql/syndication；全挂时该账号日志报错、其他监控不受影响。
3. AI 洞察为**规则聚合**（提及频次/清算距离），非 LLM 生成；阈值类口径改动属产品决策，改 `analysis.py` 前先确认。
