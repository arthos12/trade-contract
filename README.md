# trade-contract · 合约监控

把「龙王 / 熬鹰 / TONY」这类交易员的合约持仓与成交变化，推送到 Bark（iOS）。

两个脚本，按需选一个：

| 脚本 | 平台 | 交易记录 |
|---|---|---|
| **`trader_watch.py`（推荐）** | Hyperliquid + 币安 + OKX | Hyperliquid 有**真实成交流水**；币安/OKX 靠持仓差分还原 |
| `monitor.py`（初代） | 币安 + OKX | 仅持仓差分 |

## 它做什么

- 轮询 OKX / 币安公开带单接口与 Hyperliquid 官方 info 接口（无需登录、无需 API key）
- 与上一轮持仓做比对，识别三类事件：
  - **新开仓** → 推「方向 / 开仓均价 / 杠杆 / 张数 / 保证金」
  - **已平仓** → 推「开仓均价 / 最后价 / 浮动盈亏」
  - **加减仓** → 推「仓位变化 / 均价 / 现价」
- 通过 Bark 推送到手机，分组「交易信号」，带原文链接
- 首次启动只记录现有持仓，不推送（避免开服刷屏）

## 目录

```
trader_watch.py       三源监控（Hyperliquid / 币安 / OKX），推荐
start_watch.bat       Windows 常驻启动（异常自动重启）
monitor.py            初代监控（币安 / OKX，纯标准库，零依赖）
config.example.json   配置模板（复制成 config.json 再填）
install.sh            Linux 一键部署（systemd，跑的是 monitor.py）
start_monitor.bat     Windows 后台启动（pythonw，无窗口）
GUIDE.md              完整使用说明（能力边界 / 部署 / 排错 / 收到信号后怎么用）
ROADMAP.md            功能规划（P0/P1/P2 与明确不做清单）
design/               仪表盘设计稿与交接说明：合约监控 + 金融日历（各含 1:1 视觉稿 + 自包含实现文档）
```

## trader_watch.py 用法

```bash
python trader_watch.py --once            # 跑一轮，打印持仓报告
python trader_watch.py --fills 30        # 只看各交易员最近 30 笔成交
python trader_watch.py --loop            # 常驻（间隔 config.poll_seconds）
python trader_watch.py --once --no-push  # 跑一轮但不推送
python trader_watch.py --test            # 发一条自检推送
python trader_watch.py --replay          # 补发失败队列
```

产物：

| 文件 | 内容 |
|---|---|
| `state_watch.json` | 每个交易员上次的持仓快照 + 已读成交游标 |
| `data/journal-YYYY-MM.jsonl` | 全部事件留痕（新开 / 平仓 / 加减仓 / 成交 / 推送失败） |
| `data/push_queue.jsonl` | 推送失败待补发，`--replay` 重发 |
| `logs/watch.log` | 运行日志 |

与 `monitor.py` 的差别：多了 Hyperliquid 源、真实成交流水、事件落盘、推送多通道与失败补发。推送失败不会静默丢消息。

## 快速开始

### Windows

```bat
copy config.example.json config.json
:: 编辑 config.json：填 bark_key、proxy、traders
python trader_watch.py --once   :: 单轮调试（推荐先用这个）
start_watch.bat                 :: 常驻（带异常重启）
```

老版本用 `python monitor.py --once` + `start_monitor.bat`，效果等价，只是没有 Hyperliquid 源。

开机自启：

```bat
schtasks /Create /TN TalksignalMonitor /TR "D:\path\to\start_monitor.bat" /SC ONLOGON /RL LIMITED /F
```

### Linux

```bash
cp config.example.json config.json
# 编辑 config.json
sudo bash install.sh          # 装到 /opt/talksignal，systemd 开机自启
journalctl -u talksignal -f   # 看日志
```

部署前先自检网络：

```bash
curl -s -m 10 -o /dev/null -w "%{http_code}\n" \
  "https://www.okx.com/api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode=9F25A5FBE6CFF912"
```

返回 `200` 才能跑；返回 `000`/超时说明这台机器出不去。

## 配置说明

| 字段 | 说明 |
|---|---|
| `bark_key` | Bark App 里的推送 key |
| `bark_server` | 默认 `https://api.day.app`，自建可改 |
| `bark_group` | 推送分组名，默认「交易信号」 |
| `channels` | 推送通道，`["bark"]` 或 `["bark","telegram"]` |
| `telegram` | 备用通道：`bot_token` + `chat_id`，不填则不用 |
| `proxy` | 形如 `http://127.0.0.1:7897`，留空直连。**国内机器访问 OKX / 币安必须填** |
| `poll_seconds` | 轮询间隔，默认 180 秒 |
| `min_notify_notional` | 成交额低于该值（U）的碎单不推送，默认 100000 |
| `traders[].platform` | `hyperliquid` / `binance` / `okx`，不填默认 `okx` |
| `traders[].address` | Hyperliquid 用：`0x` 开头钱包地址（hyperbot 的 `/trader/0x...` 里那串） |
| `traders[].unique_code` | OKX 用：带单员 ID，形如 `9F25A5FBE6CFF912` |
| `traders[].portfolio_id` | 币安用：带单页链接 `.../copy-trading/lead-details/{portfolio_id}` 末尾那串数字；留空时会从 `link` 自动抠 |
| `traders[].link` | 带单页链接，会附在推送里 |
| `traders[].enabled` | 设 `false` 可临时停掉某个交易员 |

## 数据源

| 平台 | 接口 | 关键字段 |
|---|---|---|
| Hyperliquid | `POST /info`，`{"type":"clearinghouseState"/"userFills"/"portfolio"}` | `szi` `entryPx` `leverage` `liquidationPx` `unrealizedPnl`；成交含 `dir` `closedPnl` `fee` |
| OKX | `/api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode=xxx` | `openAvgPx` `markPx` `lever` `subPos` `margin` `upl` `posSide` |
| 币安 | `/bapi/futures/v1/friendly/future/copy-trade/lead-data/positions?portfolioId=xxx` | `entryPrice` `markPrice` `leverage` `positionAmount` `notionalValue` `unrealizedProfit` `positionSide` |

三家都**没有止损 / 止盈字段**。方向在 OKX / 币安可能缺（常返 `net` / `BOTH`），程序用「(现价−均价)×浮盈 的符号」推断。Hyperliquid 的 `szi` 自带正负号，方向是确定的，还多给强平价。

**只有 Hyperliquid 公开真实成交流水**（最近 2000 笔，含已实现盈亏和手续费）；币安、OKX 只能靠持仓差分还原开平加减，精度受轮询间隔限制。

## 已知限制

1. **带单页没有止损价**。交易所只公开开仓均价、杠杆、仓位、保证金、浮盈，不公开带单者的止损。止损要自己按结构位定。
2. **信号天然滞后**。你收到的是"他已经开了"，不是"他准备开"，不能当入场触发用。
3. **方向靠推断**。接口的 `posSide` 多为 `net`（单向持仓），不直接给多空；程序用「价差符号 × 浮盈符号」推断，推不出的显示"方向待定"。
4. **只接 Hyperliquid / 币安 / OKX**。三家都只公开持仓，都不提供止损。币安接口会把该带单员所有 symbol 都返回（含大量空仓），程序已按 `positionAmount ≠ 0` 过滤。
5. **币安没有成交流水接口**。榜单搜索、交易记录端点全部 404，只能靠持仓差分推事件，两次轮询之间的同向加减会被合并成一条。
6. **推送可能失败**。Bark 官方服务器曾出现 443 TLS 握手失败（TCP 通、80/443 不响应）。失败消息会进 `data/push_queue.jsonl`，恢复后 `--replay` 补发。

## 安全

`config.json`、`state.json`、`state_watch.json`、`data/`、`logs/` 已在 `.gitignore` 中，**不要提交**。仓库里只保留 `config.example.json` 占位模板。

## 免责

本工具只做公开数据的读取与提醒，不构成任何投资建议。跟单信号的盈亏由使用者自行承担。
