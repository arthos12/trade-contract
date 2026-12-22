# 部署前体检（在海外地域的腾讯云上执行）

## 1. OKX 连通性（国内节点必失败）
curl -s -m 10 -o /dev/null -w "%{http_code}\n" \
  "https://www.okx.com/api/v5/copytrading/public-current-subpositions?instType=SWAP&uniqueCode=9F25A5FBE6CFF912"

## 2. X/Twitter 连通性（selenium 通道前提）
curl -s -m 10 -o /dev/null -w "%{http_code}\n" "https://x.com/explore"

## 3. Hyperliquid 连通性
curl -s -m 10 -X POST "https://api.hyperliquid.xyz/info" \
  -H "content-type: application/json" \
  -d '{"type":"clearinghouseState","user":"0x8e096995c3e4a3f0bc5b3ea1cba94de2aa4d70c9"}' | head -c 120

三条都有响应（200 / 非 000）即可部署；X 不通则推特通道需配代理（config.json proxy 字段）。
