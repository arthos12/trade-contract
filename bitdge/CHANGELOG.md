# Bitdge 变更日志

## v1.0.0 — 2026-12-23（腾讯云新加坡上线）

首版：推特 KOL 信息流 + 合约开单监控，事件推送到网页（bitdge.com）与安卓 App。

### 服务端（/opt/bitdge，systemd bitdge.service，端口 8020）
- 推特采集：原版三通道在本机全灭，移植 **srv cookie 通道**（auth_token+ct0+x-csrf-token），
  自动降级链 selenium→srv→graphql→syndication；支持 `TWITTER_CT0` 环境变量
- 防封限流：每账号 1200s+固定抖动一轮，401/403 退避 30 分钟、429 退避 15 分钟（状态持久化）
- 中文翻译：非中文推文采集时译中文（gtx 免 key；剥 URL/$币种后按文字体系判定防误译；
  混合文本强译一次；译文补回 $ 币种），字段 `text_zh`
- 历史回填：`--backfill N` 导入每 KOL 最近 N 条推文进动态流（仅写库）
- 外发推送：`channels=[]` 关闭（事件仅入库+WS 广播）；手机推送由旧 talksignal 保持不变
- 卡片字段：推文 `text_zh`/`created_at`，交易 `address`（含上游 5e8debc 修复）

### 网页（bitdge.com）
- 推文译文块（.tweet-zh）、发推时间统一北京时间 MM-dd HH:mm（fmtCN）
- WS 实时卡片改归一化负载（上游修复合并）
- 主导航「📊 合约面板」内嵌旧投资面板（iframe /dashboard/）；设置页旧版面板入口

### 安卓 App
- 默认 API `https://bitdge.com`（strings.xml）
- 推文译文行、发推时间「北京 MM-dd HH:mm」

### 部署/基建
- nginx 重写：bitdge.com `/`→8020（含 /ws Upgrade），`/dashboard/`→8010 旧面板，
  `/app/`+`/legacy-api/` 兼容旧会员站（sub_filter 改写 + 剥前缀反代）
- 旧 talksignal 三服务原样运行（Bark 推送不变）；旧 bitdge-api（8000）保留运行
