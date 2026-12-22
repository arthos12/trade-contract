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


# ------------------------------------------------------------------ 通道 2：GraphQL（auth_token）

_BEARER = ("Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOxWdwS1y"
           "-3p5NTnI0=")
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


def _flatten_tweet_result(result):
    """从 GraphQL timeline item 里抠出统一 tweet dict。"""
    tw = (result.get("tweet") or result)
    if "result" in tw:
        tw = tw["result"]
    if tw.get("__typename") == "TweetWithVisibilityResults":
        tw = tw.get("tweet") or {}
    legacy = tw.get("legacy") or {}
    user = (tw.get("core") or {}).get("user_results", {}).get("result") or {}
    uleg = user.get("legacy") or {}
    tid = tw.get("rest_id") or ""
    if not tid:
        return None
    text = legacy.get("full_text") or ""
    # 去掉 t.co 短链尾巴的图片占位
    text = re.sub(r"\s*https://t\.co/\w+\s*$", "", text).strip()
    return {
        "screen_name": uleg.get("screen_name") or "",
        "name": uleg.get("name") or "",
        "followers": uleg.get("followers_count") or 0,
        "verified": bool(user.get("is_blue_verified") or uleg.get("verified")),
        "text": re.sub(r"\s+", " ", text),
        "coins": extract_coins(text),
        "media": [],
        "replies": legacy.get("reply_count") or 0,
        "retweets": legacy.get("retweet_count") or 0,
        "likes": legacy.get("favorite_count") or 0,
        "tweet_id": str(tid),
        "tweet_url": f"https://x.com/{uleg.get('screen_name')}/status/{tid}",
        "is_retweet": bool(legacy.get("retweeted_status_result")),
        "created_at": int((legacy.get("created_at") or 0) / 1000) or int(time.time()),
    }


def fetch_graphql(screen_name, auth_token, proxy=None):
    """auth_token cookie 方式拉 UserTweets。失败抛异常。"""
    if not auth_token:
        raise RuntimeError("未配置 twitter_auth_token")
    guest = _guest_token(proxy)
    variables = json.dumps({
        "screen_name": screen_name,
        "count": 20,
        "withSafetyModeUserFields": True,
        "withSuperFollowsUserFields": True,
    })
    features = json.dumps(_FEATURES)
    url = (f"{GRAPHQL}?variables={urllib.parse.quote(variables)}"
           f"&features={urllib.parse.quote(features)}")
    headers = {
        "User-Agent": UA,
        "authorization": _BEARER,
        "x-guest-token": guest,
        "cookie": f"auth_token={auth_token}",
        "content-type": "application/json",
        "accept": "*/*",
    }
    raw = http_text(url, proxy, headers=headers)
    d = json.loads(raw)
    entries = (((d.get("data") or {}).get("user") or {})
               .get("result") or {}).get("timeline_v2") or {}
    entries = ((entries.get("timeline") or {}).get("instructions") or [])
    out = []
    for ins in entries:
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
                    "followers": 0,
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
    cfg: 全局配置（proxy / twitter_auth_token / twitter_backend / chrome_binary）
    后端优先级（config.twitter_backend 可指定，默认 auto）：
      fixture（ account 配了 fixture 文件时优先，用于开发联调）
      → selenium（字段全、抗风控，需 Chrome + auth_token）
      → graphql（纯 HTTP，依赖 guest token 可用）
      → syndication（无认证兜底，字段少）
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
    backend = (cfg.get("twitter_backend") or "auto").lower()
    order = {"selenium": ["selenium", "graphql", "syndication"],
             "graphql": ["graphql", "syndication"],
             "syndication": ["syndication"]}.get(backend, ["selenium", "graphql", "syndication"])

    errors = []
    for be in order:
        try:
            if be == "selenium":
                if not token:
                    raise RuntimeError("无 auth_token")
                tweets = fetch_selenium(sn, token, proxy, cfg.get("chrome_binary"))
            elif be == "graphql":
                tweets = fetch_graphql(sn, token, proxy) if token else []
                if not tweets:
                    raise RuntimeError("graphql 无数据")
            else:
                tweets = fetch_syndication(sn, proxy)
            for t in tweets:
                t.setdefault("account_name", account.get("name") or "")
            if tweets:
                return tweets, be
        except Exception as e:
            errors.append(f"{be}: {type(e).__name__} {str(e)[:80]}")
    raise RuntimeError("；".join(errors))


def collect_account(account, cfg, tstate):
    """采集一个账号，返回 (new_tweets统一事件列表, tstate)。

    首次运行只记录游标不产出事件（避免开服刷屏）。
    """
    name = account.get("name") or account.get("screen_name") or "未命名"
    tweets, channel = fetch_account(account, cfg)
    seen = set(tstate.get("seen_ids") or [])
    initialized = tstate.get("initialized", False)

    fresh = [t for t in tweets if t["tweet_id"] not in seen]
    if not initialized:
        tstate["seen_ids"] = [t["tweet_id"] for t in tweets][-500:]
        tstate["initialized"] = True
        tstate["channel"] = channel
        tstate["n_tracked"] = len(tweets)
        return [], tstate

    events = []
    for t in fresh:
        events.append({
            "type": "tweet",
            "title": f"【{name}】发推",
            "body": (t["text"][:120] + "…") if len(t["text"]) > 120 else t["text"],
            "link": t["tweet_url"],
            "data": {"kol": name, **t},
        })
    tstate["seen_ids"] = list(dict.fromkeys(
        (tstate.get("seen_ids") or []) + [t["tweet_id"] for t in fresh]))[-500:]
    tstate["channel"] = channel
    tstate["n_tracked"] = len(tweets)
    tstate["last_scan"] = time.time()
    return events, tstate
