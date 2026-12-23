# -*- coding: utf-8 -*-
"""
推特 KOL 发言监控。

两条取数通道（按可用性自动降级）：
  1. syndication 时间线  https://cdn.syndication.twimg.com/timeline/profile?screen_name=xxx
     —— 无需登录、无需 cookie，返回嵌入 JSON 的 HTML；字段有限（无互动数），
        被风控时整条时间线会返回空。
  2. X 内部 GraphQL UserTweets（需 config.twitter_auth_token，即 auth_token cookie）
     —— 字段全（互动数/粉丝数/转发原文），auth_token 只存在服务端，
        绝不下发前端、不进公开仓库。

产出统一事件：
  kind="tweet"，data = {
      screen_name, name, followers, verified, text, coins[], media[],
      replies, retweets, likes, tweet_id, tweet_url, is_retweet,
      created_at (unix 秒)
  }

只负责取数 + 新推文识别，不写库、不推送。
"""

import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

from html import unescape as _html_unescape

SYNDICATION = "https://cdn.syndication.twimg.com/timeline/profile"
GRAPHQL = "https://x.com/i/api/graphql/oMVvBdwgoFUxB1XSe6VnRw/UserTweets"

# 推文里抓 $代币 / 全大写 ticker
COIN_RE = re.compile(r"\$([A-Za-z][A-Za-z0-9]{1,9})")


def _opener(proxy):
    handlers = [urllib.request.HTTPSHandler(context=CTX)]
    p = (proxy or "").strip()
    if p:
        handlers.insert(0, urllib.request.ProxyHandler({"http": p, "https": p}))
    return urllib.request.build_opener(*handlers)


def http_text(url, proxy=None, headers=None, timeout=20, retries=2):
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
            return _opener(proxy).open(req, timeout=timeout).read().decode("utf-8", "ignore")
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise last


def _norm_text(text):
    """推文正文归一化：折叠行内空白但保留换行段落（\n 是原文排版，展示端 pre-wrap 渲染）。
    币极高亮/译文/比对均以行为单位处理，兼容换行。"""
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in (text or "").split("\n")]
    return "\n".join([ln for ln in lines if ln]).strip()


def extract_coins(text):
    seen, out = set(), []
    for m in COIN_RE.finditer(text or ""):
        c = m.group(1).upper()
        if c not in seen and len(c) <= 10:
            seen.add(c)
            out.append(c)
    return out[:8]


# ------------------------------------------------------------------ 通道 1：syndication

def fetch_syndication(screen_name, proxy=None):
    """返回统一 tweet dict 列表（无互动数）。失败抛异常。"""
    url = (f"{SYNDICATION}?dnt=true&lan=zh&screen_name="
           + urllib.parse.quote(screen_name) + f"&t={int(time.time() * 1000)}")
    raw = http_text(url, proxy, headers={
        "User-Agent": UA, "referer": "https://platform.twitter.com/",
        "accept": "*/*"})
    # 返回形如: document.write('<div ...>{...json in html escape}...</div>')
    m = re.search(r"document\.write\('(.*)'\);?\s*$", raw, re.S)
    if not m:
        raise RuntimeError("syndication 响应格式异常")
    html = m.group(1).encode().decode("unicode_escape")
    # timeline 内嵌 window.YTD.tweet.part0 = [...]
    jm = re.search(r"YTD\.tweet\.part0\s*=\s*(\[.*?\]);", html, re.S)
    if not jm:
        return []
    tweets = json.loads(jm.group(1))
    out = []
    for t in tweets:
        tw = (t.get("tweet") or {})
        user = tw.get("user") or {}
        legacy = tw.get("legacy") or {}
        tid = tw.get("rest_id") or legacy.get("id_str") or ""
        if not tid:
            continue
        text = re.sub(r"\s+", " ", (legacy.get("full_text") or "")).strip()
        ts = 0
        try:
            from datetime import datetime as _dt
            ts = int(_dt.strptime(tw.get("created_at") or "", "%a %b %d %H:%M:%S %z %Y").timestamp())
        except Exception:
            ts = int(time.time())
        out.append({
            "screen_name": user.get("screen_name") or screen_name,
            "name": user.get("name") or screen_name,
            "followers": user.get("followers_count") or 0,
            "avatar": user.get("profile_image_url_https") or "",
            "verified": bool(user.get("verified")),
            "text": text,
            "coins": extract_coins(text),
            "media": [],
            "replies": 0, "retweets": 0, "likes": 0,
            "tweet_id": str(tid),
            "tweet_url": f"https://x.com/{user.get('screen_name') or screen_name}/status/{tid}",
            "is_retweet": bool(legacy.get("retweeted_status_result")),
            "created_at": ts,
        })
    return out


# ------------------------------------------------------------------ 通道 1.5：srv 时间线（cookie 认证，本服务器已验证方案）

SRV_SYND = "https://syndication.twitter.com/srv/timeline-profile/screen-name/"


def _media_from_entities(ent):
    """从 entities.media 提取媒体列表 [{url, type}]（图片直链 / 视频封面）。"""
    out = []
    for m in (ent or {}).get("media") or []:
        u = m.get("media_url_https") or ""
        if u:
            out.append({"url": u, "type": m.get("type") or "photo"})
    return out


def fetch_srv_syndication(screen_name, auth_token, ct0, proxy=None, enrich_all=False):
    """带 cookie 的嵌入时间线（auth_token + ct0 + x-csrf-token）。

    本服务器（腾讯云新加坡）实测可用：私密账号（需为粉丝）与公开账号均可抓，
    是 selenium 缺失 / graphql 被风控时的主通道。字段同 syndication（无互动数）。
    """
    if not auth_token or not ct0:
        raise RuntimeError("无 auth_token/ct0")
    headers = {
        "User-Agent": UA,
        "cookie": f"auth_token={auth_token}; ct0={ct0}",
        "x-csrf-token": ct0,
        "accept": "text/html,application/xhtml+xml",
    }
    raw = http_text(SRV_SYND + urllib.parse.quote(screen_name), proxy, headers=headers)
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
                  raw, re.S)
    if not m:
        raise RuntimeError("srv syndication 响应无 __NEXT_DATA__（被拦或结构变了）")
    d = json.loads(m.group(1))
    entries = ((d.get("props") or {}).get("pageProps") or {}).get("timeline", {}).get("entries") or []
    out = []
    for e in entries:
        t = (e.get("content") or {}).get("tweet") or {}
        tid, text = t.get("id_str"), (t.get("full_text") or t.get("text") or "")
        u = t.get("user") or {}
        media = _media_from_entities(t.get("entities"))
        if media:
            # 附件占位短链从正文剥掉（保留其余链接）
            text = re.sub(r"\s*https://t\.co/\w+\s*$", "", text).strip()
        if not tid or not text:
            continue
        ts = 0
        try:
            from datetime import datetime as _dt
            ts = int(_dt.strptime(t.get("created_at") or "", "%a %b %d %H:%M:%S %z %Y").timestamp())
        except Exception:
            ts = int(time.time())
        permalink = t.get("permalink") or ""
        if permalink.startswith("/"):
            permalink = "https://x.com" + permalink
        out.append({
            "screen_name": u.get("screen_name") or screen_name,
            "name": u.get("name") or screen_name,
            "followers": u.get("followers_count") or 0,
            "verified": bool(u.get("verified") or u.get("is_blue_verified")),
            "avatar": u.get("profile_image_url_https") or "",
            "text": _norm_text(text),
            "coins": extract_coins(text),
            "media": media,
            "replies": t.get("reply_count") or 0,
            "retweets": t.get("retweet_count") or 0,
            "likes": t.get("favorite_count") or 0,
            "tweet_id": str(tid),
            "tweet_url": permalink or f"https://x.com/{screen_name}/status/{tid}",
            "is_retweet": text.startswith("RT @"),
            "created_at": ts,
        })
    return _untruncate_srv(out, proxy, enrich_all)


# GraphQL（guest 身份，不走用户 cookie，降风控）：补截断推文全文/Blue 长文/媒体。
# bearer 与 queryId 会随 X 前端轮换：401 code 89 = bearer 死；404 Query not found = queryId 死。
_GQL_BEARER = ("AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
               "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA")
_GQL_QID_TWEET = "U8lc5aomF5krJzZ9vJ9wxg"   # TweetResultByRestId
_GQL = "https://x.com/i/api/graphql"


def _guest_token_fresh(proxy=None):
    """用当前 bearer 激活 guest token（缓存 1h）。401 说明 _GQL_BEARER 需人工更新。"""
    if _CACHE.get("guest2") and _CACHE.get("guest2_ts", 0) > time.time() - 3600:
        return _CACHE["guest2"]
    req = urllib.request.Request(
        "https://api.x.com/1.1/guest/activate.json", method="POST",
        headers={"User-Agent": UA, "authorization": f"Bearer {_GQL_BEARER}"})
    d = json.loads(_opener(proxy).open(req, timeout=15).read().decode())
    _CACHE["guest2"] = d["guest_token"]
    _CACHE["guest2_ts"] = time.time()
    return _CACHE["guest2"]


def fetch_tweet_detail(tweet_id, proxy=None):
    """TweetResultByRestId 取单条推文的完整口径：
    - 普通推：legacy.full_text；Blue 长文：note_tweet.result.text（full_text 只给 ~140/280）
    - 转发：自动下钻 retweeted_status_result 取原推全文
    返回 {"text": 全文, "media": [...]}，失败抛异常。仅 guest token，不消耗用户 cookie。"""
    variables = json.dumps({"tweetId": str(tweet_id), "withCommunity": False,
                            "includePromotedContent": False, "withVoice": True,
                            "withSafetyModeUserFields": True, "withSuperFollowsUserFields": True})
    url = (f"{_GQL}/{_GQL_QID_TWEET}/TweetResultByRestId?variables="
           + urllib.parse.quote(variables) + "&features=" + urllib.parse.quote(json.dumps(_FEATURES)))
    headers = {"User-Agent": UA, "authorization": f"Bearer {_GQL_BEARER}",
               "x-guest-token": _guest_token_fresh(proxy), "accept": "*/*"}
    d = json.loads(http_text(url, proxy, headers=headers, timeout=20, retries=1))
    r = ((d.get("data") or {}).get("tweetResult") or {}).get("result") or {}
    if r.get("__typename") == "TweetWithVisibilityResults":
        r = r.get("tweet") or {}
    if not r:
        raise RuntimeError("tweetResult 空")
    leg = r.get("legacy") or {}
    text = leg.get("full_text") or ""
    inner = r
    rt = (leg.get("retweeted_status_result") or {}).get("result") or {}
    if rt:
        if rt.get("__typename") == "TweetWithVisibilityResults":
            rt = rt.get("tweet") or {}
        inner = rt or r
        ileg = inner.get("legacy") or {}
        text = ileg.get("full_text") or text
    nt = ((inner.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}
    if nt.get("text"):
        text = nt["text"]
    media = _media_from_entities((inner.get("legacy") or {}).get("entities"))
    return {"text": _norm_text(text), "media": media}


def _enrich_srv_tweet(t, proxy=None):
    """把 srv 截断推文补成全文：优先 GraphQL（真全文/长文/媒体），失败退 oEmbed，再失败保留截断。"""
    tid = t["tweet_id"]
    try:
        d = fetch_tweet_detail(tid, proxy)
        if len(d["text"]) > len(t["text"]):
            full = d["text"]
            m_rt = re.match(r"^(RT @\w+):\s*", t["text"])
            if t.get("is_retweet") and m_rt and not full.startswith("RT @"):
                full = f"{m_rt.group(1)}: {full}"
            nt = dict(t, text=full, coins=extract_coins(full))
            if d["media"] and not nt.get("media"):
                nt["media"] = d["media"]
            return nt
        return t
    except Exception:
        pass
    try:
        full = fetch_oembed_text(t["tweet_url"], proxy)
        if len(full) > len(t["text"]):
            m_rt = re.match(r"^(RT @\w+):\s*", t["text"])
            if t.get("is_retweet") and m_rt and not full.startswith("RT @"):
                full = f"{m_rt.group(1)}: {full}"
            return dict(t, text=full, coins=extract_coins(full))
    except Exception:
        pass
    return t


def fetch_oembed_text(tweet_url, proxy=None):
    """oEmbed 无需认证取推文原始全文（srv/嵌入时间线只给展示截断文本，末尾"…"）。
    <br> 转空格、去标签、HTML 实体反转义。失败抛异常。"""
    api = "https://publish.x.com/oembed?url=" + urllib.parse.quote(tweet_url, safe="")
    d = json.loads(http_text(api, proxy, headers={"User-Agent": UA, "accept": "application/json"},
                             timeout=15))
    m = re.search(r"<p[^>]*>(.*?)</p>", d.get("html") or "", re.S)
    if not m:
        raise RuntimeError("oembed 响应无正文")
    txt = re.sub(r"<br\s*/?>", " ", m.group(1))
    txt = re.sub(r"</a><a", "</a> <a", txt)  # 相邻链接标签间补空格（防 t.co 粘连）
    txt = re.sub(r"<[^>]+>", "", txt)
    return re.sub(r"\s+", " ", _html_unescape(txt)).strip()


def _untruncate_srv(out, proxy=None, enrich_all=False):
    """srv 时间线是嵌入展示口径：长推文被截断（末尾"…"是其中一种模式，另有 110-170 字
    的无标记静默截断）。enrich_all=True（graphql 不可用降级到 srv 的账号）时逐条补全文，
    否则只对带"…"的条目补。GraphQL TweetResultByRestId（guest 身份）→ oEmbed 兜底 →
    保留截断。转发推补 "RT @原作者: " 前缀保持口径一致。"""
    fixed = []
    for t in out:
        if not enrich_all and not (t.get("text") or "").endswith("…"):
            fixed.append(t)
            continue
        fixed.append(_enrich_srv_tweet(t, proxy))
        time.sleep(0.8)
    return fixed


# ------------------------------------------------------------------ 通道 2：GraphQL（auth_token）

_BEARER = ("Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
           "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA")  # 带 Bearer 前缀（_GQL_BEARER 不带），轮换时一起换
_FEATURES = {
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "tweetypie_unmention_optimization_enabled": True,
    "vibe_tweet_context_enabled": False,
    "responsive_web_edit_tweet_api_enabled": True,
    "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
    "view_counts_everywhere_api_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    "responsive_web_twitter_article_tweet_consumption_enabled": False,
    "tweet_awards_web_tipping_enabled": False,
    "freedom_of_speech_not_reach_fetch_enabled": True,
    "standardized_nudges_misinfo": True,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "longform_notetweets_rich_text_read_enabled": True,
    "longform_notetweets_inline_media_enabled": True,
    "responsive_web_media_download_video_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
}
_CACHE = {}


def _guest_token(proxy=None):
    if _CACHE.get("guest") and _CACHE.get("guest_ts", 0) > time.time() - 3600:
        return _CACHE["guest"]
    last = None
    for host in ("https://api.x.com", "https://api.twitter.com", "https://x.com"):
        try:
            req = urllib.request.Request(
                f"{host}/1.1/guest/activate.json", method="POST",
                headers={"User-Agent": UA, "authorization": _BEARER})
            d = json.loads(_opener(proxy).open(req, timeout=15).read().decode())
            _CACHE["guest"] = d["guest_token"]
            _CACHE["guest_ts"] = time.time()
            return _CACHE["guest"]
        except Exception as e:
            last = e
    raise last


def _parse_ts(v):
    """created_at 兼容：epoch 毫秒(int/floatstr) 或 'Wed Dec 23 11:35:08 +0000 2026' 字符串。"""
    try:
        if isinstance(v, (int, float)):
            return int(v / 1000) if v > 1e12 else int(v)
        v = str(v or "").strip()
        if v.isdigit():
            n = int(v)
            return int(n / 1000) if n > 1e12 else n
        from datetime import datetime as _dt
        return int(_dt.strptime(v, "%a %b %d %H:%M:%S %z %Y").timestamp())
    except Exception:
        return int(time.time())


def _resolve_user_id(screen_name, proxy=None):
    """UserByScreenName 把 handle 解析成数字 userId（UserTweets 现只收 userId）。缓存 7 天。"""
    key = "uid_" + screen_name.lower()
    if _CACHE.get(key) and _CACHE.get(key + "_ts", 0) > time.time() - 7 * 86400:
        return _CACHE[key]
    variables = json.dumps({"screen_name": screen_name,
                            "withSafetyModeUserFields": True, "withSuperFollowsUserFields": True})
    url = (f"{_GQL}/AMIBMjtxEEATh4z8V9GtRg/UserByScreenName?variables="
           + urllib.parse.quote(variables) + "&features=" + urllib.parse.quote(json.dumps(_FEATURES)))
    headers = {"User-Agent": UA, "authorization": f"Bearer {_GQL_BEARER}",
               "x-guest-token": _guest_token_fresh(proxy), "accept": "*/*"}
    d = json.loads(http_text(url, proxy, headers=headers, timeout=20, retries=1))
    uid = str((((d.get("data") or {}).get("user") or {}).get("result") or {}).get("rest_id") or "")
    if not uid:
        raise RuntimeError("UserByScreenName 未解析到 userId")
    _CACHE[key] = uid
    _CACHE[key + "_ts"] = time.time()
    return uid


def _flatten_tweet_result(result):
    """从 GraphQL timeline item 里抠出统一 tweet dict。
    权威全文口径：Blue 长文下钻 note_tweet；转发下钻 retweeted_status_result 取原推全文
    并重建 "RT @原作者: " 前缀；媒体取内层 entities（原推的图）。"""
    tw = (result.get("tweet") or result)
    if "result" in tw:
        tw = tw["result"]
    if tw.get("__typename") == "TweetWithVisibilityResults":
        tw = tw.get("tweet") or {}
    legacy = tw.get("legacy") or {}
    user = (tw.get("core") or {}).get("user_results", {}).get("result") or {}
    ucore = user.get("core") or {}
    uleg = user.get("legacy") or {}
    uavatar = user.get("avatar") or {}
    urel = user.get("relationship_counts") or {}
    tid = tw.get("rest_id") or ""
    if not tid:
        return None
    inner = tw
    rt_prefix = ""
    rt = (legacy.get("retweeted_status_result") or {}).get("result") or {}
    if rt:
        if rt.get("__typename") == "TweetWithVisibilityResults":
            rt = rt.get("tweet") or {}
        inner = rt or tw
        ru = (inner.get("core") or {}).get("user_results", {}).get("result") or {}
        rcore = ru.get("core") or {}
        rsn = rcore.get("screen_name") or (ru.get("legacy") or {}).get("screen_name") or ""
        rt_prefix = f"RT @{rsn}: " if rsn else ""
    ileg = inner.get("legacy") or {}
    text = ileg.get("full_text") or ""
    nt = ((inner.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}
    if nt.get("text"):
        text = nt["text"]
    text = (rt_prefix + text).strip()
    media = _media_from_entities(ileg.get("entities"))
    if media:
        # 附件占位短链从正文剥掉（保留其余链接）
        text = re.sub(r"\s*https://t\.co/\w+\s*$", "", text).strip()
    def _av(a):
        if isinstance(a, str):
            return a
        return (a or {}).get("image_url_https") or (a or {}).get("image_url") or ""
    return {
        "screen_name": ucore.get("screen_name") or uleg.get("screen_name") or "",
        "name": ucore.get("name") or uleg.get("name") or "",
        "followers": urel.get("followers") or uleg.get("followers_count") or 0,
        "avatar": _av(uavatar) or uleg.get("profile_image_url_https") or "",
        "verified": bool(user.get("is_blue_verified") or uleg.get("verified")
                        or ((user.get("verification") or {}).get("verified"))),
        "text": _norm_text(text),
        "coins": extract_coins(text),
        "media": media,
        "replies": ileg.get("reply_count") or 0,
        "retweets": ileg.get("retweet_count") or 0,
        "likes": ileg.get("favorite_count") or 0,
        "tweet_id": str(tid),
        "tweet_url": f"https://x.com/{uleg.get('screen_name') or ''}/status/{tid}",
        "is_retweet": bool(rt),
        "created_at": _parse_ts(legacy.get("created_at")),
    }


def fetch_graphql(screen_name, auth_token=None, proxy=None):
    """guest 身份拉 UserTweets（2026-12-23 重写成主通道）：
    UserByScreenName 解析 userId → UserTweets(userId) → _flatten 抠权威全文。
    不消耗用户 cookie；长文(note_tweet)/转发(下钻原推)均为全文，无 srv 的两种截断模式。
    私密账号（需粉丝）guest 取不到 → 返回空列表，由调用方降级到 srv。"""
    uid = _resolve_user_id(screen_name, proxy)
    variables = json.dumps({"userId": uid, "count": 20, "includePromotedContent": False,
                            "withSafetyModeUserFields": True, "withSuperFollowsUserFields": True,
                            "withDownvotePerspective": False, "withReactionsMetadata": False,
                            "withReactionsPerspective": False, "withVoice": True})
    url = (f"{_GQL}/7_KBXBpG0zBPRN6UCIV0-w/UserTweets?variables="
           + urllib.parse.quote(variables) + "&features=" + urllib.parse.quote(json.dumps(_FEATURES)))
    headers = {"User-Agent": UA, "authorization": f"Bearer {_GQL_BEARER}",
               "x-guest-token": _guest_token_fresh(proxy), "accept": "*/*"}
    d = json.loads(http_text(url, proxy, headers=headers, timeout=25, retries=1))
    res = (((d.get("data") or {}).get("user") or {}).get("result") or {})
    tl = res.get("timeline") or res.get("timeline_v2") or {}
    out = []
    for ins in ((tl.get("timeline") or {}).get("instructions") or []):
        if ins.get("type") not in ("TimelineAddEntries", "TimelineReplaceEntry"):
            continue
        for ent in ins.get("entries") or []:
            content = ent.get("content") or {}
            if content.get("entryType") != "TimelineTimelineItem":
                continue
            item = (content.get("itemContent") or {})
            if item.get("itemType") != "TimelineTweet":
                continue
            t = _flatten_tweet_result(item.get("tweet_results") or {})
            if t:
                out.append(t)
    return out


# ------------------------------------------------------------------ 通道 3：Selenium（主通道，复用项目已验证方案）

def fetch_selenium(screen_name, auth_token, proxy=None, chrome_binary=None):
    """headless Chrome + auth_token cookie 读主页时间线。字段最全、最抗风控。

    chrome_binary: Chrome 路径；None = 走 Selenium Manager / PATH 里的 chromedriver。
    只启动独立临时 profile，绝不碰用户日常浏览器数据。
    """
    if not auth_token:
        raise RuntimeError("未配置 twitter_auth_token")
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    import tempfile

    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument(f"--user-data-dir={tempfile.mkdtemp(prefix='bitdge-tw-')}")
    opts.add_argument(f"--lang=zh-CN")
    if chrome_binary:
        opts.binary_location = chrome_binary
    if proxy:
        opts.add_argument(f"--proxy-server={proxy}")

    driver = webdriver.Chrome(options=opts)
    try:
        driver.set_window_size(1280, 2000)
        driver.get("https://x.com")
        try:
            driver.add_cookie({"name": "auth_token", "value": auth_token, "domain": ".x.com"})
        except Exception:
            driver.execute_cdp_cmd("Network.enable", {})
            driver.execute_cdp_cmd("Network.setCookie", {
                "name": "auth_token", "value": auth_token,
                "domain": ".x.com", "path": "/", "secure": True, "httpOnly": True})
        driver.get(f"https://x.com/{screen_name}")
        time.sleep(8)
        # 主页资料：粉丝数（取资料页 Followers 链接的 aria-label / 文本）
        followers = 0
        try:
            for el in driver.find_elements(
                    By.CSS_SELECTOR, "a[href$='/followers'], a[href$='/verified_followers']"):
                txt = (el.get_attribute("aria-label") or el.text or "").strip()
                mm = re.search(r"([\d.,]+\s*[KMBkmb万千亿]?)", txt)
                if mm:
                    followers = _num_str(mm.group(1).replace(" ", ""))
                    break
        except Exception:
            pass
        # 滚一次加载更多
        driver.execute_script("window.scrollTo(0, 1200);")
        time.sleep(3)

        out = []
        for art in driver.find_elements(By.CSS_SELECTOR, "article[data-testid='tweet']"):
            try:
                link_el = art.find_element(By.CSS_SELECTOR, "a[href*='/status/'] time")
                href = link_el.find_element(By.XPATH, "./ancestor::a").get_attribute("href")
                m = re.search(r"/status/(\d+)", href or "")
                if not m:
                    continue
                tid = m.group(1)
                texts = art.find_elements(By.CSS_SELECTOR, "div[data-testid='tweetText']")
                text = " ".join(t.text for t in texts).strip()
                text = re.sub(r"\s+", " ", text)
                # 用户名/粉丝数
                heads = art.find_elements(By.CSS_SELECTOR, "div[data-testid='User-Name']")
                name = screen_name
                if heads:
                    name = (heads[0].text or "").split("\n")[0].strip() or screen_name
                # 头像 URL（文章内作者头像）
                avatar = ""
                avs = art.find_elements(By.CSS_SELECTOR, "img[src*='profile_images']")
                if avs:
                    avatar = avs[0].get_attribute("src") or ""
                # 互动数：取 aria-label 里的数字
                def _grp(label_key):
                    els = art.find_elements(By.CSS_SELECTOR,
                                            f"div[role='group'] [aria-label*='{label_key}']")
                    if not els:
                        return 0
                    lbl = els[0].get_attribute("aria-label") or ""
                    mm = re.search(r"([\d.,]+[KMBkmb]?)", lbl)
                    return _num_str(mm.group(1)) if mm else 0
                out.append({
                    "screen_name": screen_name,
                    "name": name,
                    "followers": followers,
                    "avatar": avatar,
                    "verified": bool(art.find_elements(
                        By.CSS_SELECTOR, "svg[aria-label='Verified account']")),
                    "text": text,
                    "coins": extract_coins(text),
                    "media": [],
                    "replies": _grp("replies") or _grp("回复"),
                    "retweets": _grp("retweets") or _grp("转推"),
                    "likes": _grp("likes") or _grp("喜欢"),
                    "tweet_id": tid,
                    "tweet_url": f"https://x.com/{screen_name}/status/{tid}",
                    "is_retweet": bool(art.find_elements(
                        By.CSS_SELECTOR, "span[data-testid='socialContext']")),
                    "created_at": int(time.time()),
                })
            except Exception:
                continue
        return out
    finally:
        driver.quit()


def _num_str(s):
    s = str(s).strip().upper().replace(",", "")
    try:
        if s.endswith("K"):
            return int(float(s[:-1]) * 1e3)
        if s.endswith("M"):
            return int(float(s[:-1]) * 1e6)
        if s.endswith("B"):
            return int(float(s[:-1]) * 1e9)
        if s.endswith("万"):
            return int(float(s[:-1]) * 1e4)
        if s.endswith("亿"):
            return int(float(s[:-1]) * 1e8)
        return int(float(s))
    except Exception:
        return 0


# ------------------------------------------------------------------ 通道 4：fixture（本地开发/联调用假数据）

def fetch_fixture(account, cfg=None):
    """从 JSON 文件读假推文（联调通道，account.fixture 指向文件路径）。

    文件格式：[{tweet_id, text, likes?, retweets?, replies?, created_at?}, ...]
    """
    path = account.get("fixture")
    if not path:
        raise RuntimeError("未配置 fixture 路径")
    if not os.path.isabs(path):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        path = os.path.join(root, path)
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    sn = (account.get("screen_name") or "fixture").lstrip("@")
    out = []
    for r in rows:
        text = r.get("text", "")
        out.append({
            "screen_name": sn,
            "name": account.get("name") or sn,
            "followers": r.get("followers", 0),
            "avatar": account.get("avatar") or r.get("avatar") or "",
            "verified": r.get("verified", False),
            "text": text,
            "coins": r.get("coins") or extract_coins(text),
            "media": [],
            "replies": r.get("replies", 0),
            "retweets": r.get("retweets", 0),
            "likes": r.get("likes", 0),
            "tweet_id": str(r["tweet_id"]),
            "tweet_url": f"https://x.com/{sn}/status/{r['tweet_id']}",
            "is_retweet": r.get("is_retweet", False),
            "created_at": r.get("created_at") or int(time.time()),
        })
    return out


# ------------------------------------------------------------------ 统一入口

def fetch_account(account, cfg=None):
    """采集一个账号的最新推文，返回 (统一 dict 列表, 通道名)。

    account: {screen_name, name?, enabled?, fixture?}
    cfg: 全局配置（proxy / twitter_auth_token / twitter_ct0 / twitter_backend / chrome_binary）
    后端优先级（config.twitter_backend 可指定，默认 auto）：
      fixture（ account 配了 fixture 文件时优先，用于开发联调）
      → srv（cookie 认证嵌入时间线=新鲜时间序，主通道；每条推文经 GraphQL detail 补权威全文）
      → syndication（无认证兜底，字段少）
      注：graphql UserTweets 不列默认链——guest 拿到的是 Highlights 视图（置顶/陈旧），
         仅作 detail 补全文用；手动 backend=graphql 仍可强制。
    """
    cfg = cfg or {}
    proxy = account.get("proxy", cfg.get("proxy", None))
    sn = (account.get("screen_name") or "").strip().lstrip("@")
    if not sn:
        raise RuntimeError("未配置 screen_name")

    if account.get("fixture"):
        tweets = fetch_fixture(account, cfg)
        for t in tweets:
            t.setdefault("account_name", account.get("name") or "")
        return tweets, "fixture"

    token = (account.get("auth_token") or cfg.get("twitter_auth_token") or "").strip()
    ct0 = (account.get("ct0") or cfg.get("twitter_ct0") or "").strip()
    backend = (cfg.get("twitter_backend") or "auto").lower()
    order = {"selenium": ["srv", "syndication"],
             "srv": ["srv", "syndication"],
             "graphql": ["graphql", "srv", "syndication"],
             "syndication": ["syndication"]}.get(
        backend, ["srv", "syndication"])
    if not (token and ct0):
        order = [b for b in order if b != "srv"]

    errors = []
    for be in order:
        try:
            if be == "graphql":
                tweets = fetch_graphql(sn, token, proxy)
                if not tweets:
                    raise RuntimeError("graphql 无数据")
            elif be == "srv":
                # enrich_all=True：srv 两种截断模式（末尾…/静默切断）都经 GraphQL detail 补权威全文
                tweets = fetch_srv_syndication(sn, token, ct0, proxy, enrich_all=True)
            elif be == "selenium":
                if not token:
                    raise RuntimeError("无 auth_token")
                tweets = fetch_selenium(sn, token, proxy, cfg.get("chrome_binary"))
            else:
                tweets = fetch_syndication(sn, proxy)
            for t in tweets:
                t.setdefault("account_name", account.get("name") or "")
            if tweets:
                return tweets, be
        except Exception as e:
            errors.append(f"{be}: {type(e).__name__} {str(e)[:80]}")
    raise RuntimeError("；".join(errors))


# ------------------------------------------------------------------ 中文翻译（非中文推文 → text_zh，网页/App 双端展示共用）

TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_trans_cache = {}


def translate_zh(text):
    """非中文文本译成中文（Google gtx 免费接口，无需 key，新加坡服务器直连）。

    返回译文 str；已是中文 / 翻译失败 / 译文与原文相同 → 返回 None。
    进程内内存缓存；失败静默降级，展示端无 text_zh 字段时显示原文。
    """
    t = (text or "").strip()
    if not t:
        return None
    # 按文字体系判断"是否非中文"：先剥掉 URL 和 $币种（它们贡献大量拉丁字母但无语言信息），
    # 拉丁字母占优才算英文主导；日（平/片假名）韩（谚文）按各自字符计数；中文为主一律不动。
    count_txt = re.sub(r"https?://\S+|t\.co/\S+|\$[A-Za-z][A-Za-z0-9]{1,9}", " ", t)
    cjk = sum(1 for ch in count_txt if "一" <= ch <= "鿿")
    jp = sum(1 for ch in count_txt if "぀" <= ch <= "ヿ")
    kr = sum(1 for ch in count_txt if "가" <= ch <= "힯")
    latin = sum(1 for ch in count_txt if ch.isascii() and ch.isalpha())
    if not ((latin >= 8 and latin >= cjk * 2) or jp >= 8 or kr >= 8):
        return None
    if t in _trans_cache:
        return _trans_cache[t]
    out = None
    try:
        q = urllib.parse.urlencode({
            "client": "gtx", "sl": "auto", "tl": "zh-CN", "dt": "t", "q": t[:1500]})
        req = urllib.request.Request(f"{TRANSLATE_URL}?{q}", headers={"User-Agent": UA})
        d = json.loads(_opener(None).open(req, timeout=10).read().decode("utf-8", "ignore"))
        parts = [seg[0] for seg in (d[0] or []) if seg and seg[0]]
        cand = "".join(parts).strip()
        if cand and cand.lower() != t.lower():
            out = cand
        elif latin >= 15:
            # 混合文本被 auto 判成中文返回原文时，强制按英语再译一次
            q = urllib.parse.urlencode({
                "client": "gtx", "sl": "en", "tl": "zh-CN", "dt": "t", "q": t[:1500]})
            req = urllib.request.Request(f"{TRANSLATE_URL}?{q}", headers={"User-Agent": UA})
            d = json.loads(_opener(None).open(req, timeout=10).read().decode("utf-8", "ignore"))
            parts = [seg[0] for seg in (d[0] or []) if seg and seg[0]]
            cand = "".join(parts).strip()
            if cand and cand.lower() != t.lower():
                out = cand
    except Exception:
        out = None
    if out:
        # 翻译器会剥掉 $ 前缀，按原文已识别的 $币 种补回（保持 $高亮与提及统计口径一致）
        for coin in extract_coins(t):
            out = re.sub(rf"(?<!\$)\b{re.escape(coin)}\b", f"${coin}", out)
    _trans_cache[t] = out
    return out


def collect_account(account, cfg, tstate):
    """采集一个账号，返回 (new_tweets统一事件列表, tstate)。

    首次运行只记录游标不产出事件（避免开服刷屏）。
    防封号（沿用旧项目规则）：默认 1200s + 每账号固定抖动 才扫一轮；
    401/403 停 30 分钟、429 停 15 分钟（状态存 tstate，跨重启由 collect_state 持久化）。
    """
    import zlib
    name = account.get("name") or account.get("screen_name") or "未命名"
    now = time.time()
    if now < float(tstate.get("blocked_until") or 0):
        return [], tstate
    interval = int(cfg.get("twitter_interval") or 1200) \
        + zlib.crc32(name.encode("utf-8")) % 121
    if tstate.get("last_scan") and now - float(tstate["last_scan"]) < interval:
        # 资料缺失（升级后首次）：绕过常规间隔补抓一次，冷却 30 分钟防止空转
        prof = tstate.get("profile") or {}
        need_prof = not (prof.get("avatar") and prof.get("name"))
        if not need_prof or now - float(tstate.get("profile_try") or 0) < 1800:
            return [], tstate
        tstate["profile_try"] = now
    try:
        tweets, channel = fetch_account(account, cfg)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        if "401" in msg or "403" in msg:
            tstate["blocked_until"] = now + 1800
        elif "429" in msg:
            tstate["blocked_until"] = now + 900
        raise
    # 账号资料合并进采集状态 profile（红线 v1.7，随 collect_state 持久化）：
    # 真实昵称/头像/粉丝/认证供 /api/watchlist 与旧推文卡回填；昵称回退 handle 时不覆盖已有真实昵称。
    if tweets:
        u = tweets[0]
        prof = tstate.get("profile") or {}
        real = u.get("name") or ""
        if real and real != (u.get("screen_name") or ""):
            prof["name"] = real
        if u.get("avatar"):
            prof["avatar"] = u["avatar"]
        prof["followers"] = u.get("followers") or prof.get("followers") or 0
        prof["verified"] = bool(u.get("verified"))
        prof["screen_name"] = u.get("screen_name") or account.get("screen_name") or ""
        prof["updated_at"] = now
        tstate["profile"] = prof
    seen = set(tstate.get("seen_ids") or [])
    initialized = tstate.get("initialized", False)

    # 账号资料回写（需求 v1.7）：真实昵称 / 头像 / 粉丝数 / 认证 取自推特返回，持久化到采集状态
    prof = dict(tstate.get("profile") or {})
    for t in tweets or []:
        sn = (t.get("screen_name") or "").strip()
        nm = (t.get("name") or "").strip()
        if nm and nm.lower() != sn.lower():
            prof["name"] = nm
        av = (t.get("avatar") or "").strip()
        if av:
            prof["avatar"] = av
        f = t.get("followers") or 0
        if f:
            prof["followers"] = f
        if t.get("verified"):
            prof["verified"] = True
        if sn:
            prof["screen_name"] = sn
        if prof.get("name") and prof.get("avatar") and prof.get("followers"):
            break
    if prof:
        prof["updated_at"] = time.time()
        tstate["profile"] = prof

    fresh = [t for t in tweets if t["tweet_id"] not in seen]
    if not initialized:
        tstate["seen_ids"] = [t["tweet_id"] for t in tweets][-500:]
        tstate["initialized"] = True
        tstate["channel"] = channel
        tstate["n_tracked"] = len(tweets)
        return [], tstate

    events = []
    do_translate = bool(cfg.get("translate_to_zh", True))
    for t in fresh:
        data = {"kol": name, **t}
        if do_translate:
            zh = translate_zh(t["text"])
            if zh:
                data["text_zh"] = zh
        events.append({
            "type": "tweet",
            "title": f"【{name}】发推",
            "body": t["text"],   # 全文：body 不截断（展示端用 data.text；body 供旧客户端/列表兜底）
            "link": t["tweet_url"],
            "data": data,
        })
    tstate["seen_ids"] = list(dict.fromkeys(
        (tstate.get("seen_ids") or []) + [t["tweet_id"] for t in fresh]))[-500:]
    tstate["channel"] = channel
    tstate["n_tracked"] = len(tweets)
    tstate["last_scan"] = time.time()
    return events, tstate
