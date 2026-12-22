# -*- coding: utf-8 -*-
"""
金融日历聚合模块（纯标准库，只读公开数据源）

数据源：
  宏观/就业/官员讲话/国债拍卖  ForexFactory 本周日历 JSON（含预期/前值/公布值，ET 时区）
  PCE / GDP 发布日程           美国经济分析局 BEA 官方日程
  零售销售发布日程             美国人口普查局 Census 发布日程
  FOMC 会议日程 / 点阵图 SEP   美联储官网 fomccalendars / fomcprojtabl
  关键财报                     Nasdaq 财报日历 API（按市值/重点标的过滤）
  国债拍卖                     TreasuryDirect upcoming API
  市场隐含概率                 Polymarket 公开搜索（1 月加息 / 政府关门）
  个股风险（NVDA 10-Q）        SEC EDGAR 公开申报记录

口径：
  date = 美东交易日（月历归属日，与美股/宏观日历一致）；
  time = 北京时间 HH:MM（跨日标注「次日 HH:MM」，财报盘前/盘后标注）；
  预告条 / 月历格 / 全量表 / 当日详情 共用同一份 events，日期严格一致。
"""

import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# -*- coding: utf-8 -*-
"""金融日历数据源（从 trade&contract 项目原样移植，2026-12-23）。
接口：build_calendar(frm, to, types) / warm_cache() / load_reminders() / set_reminder(id, on)。
垫片替代旧项目 monitor 的少量依赖。
"""
import ssl as _ssl

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
           "accept": "application/json, text/plain, */*",
           "accept-language": "zh-CN,zh;q=0.9,en;q=0.8"}
_CSL = _ssl.create_default_context()
_CSL.check_hostname = False
_CSL.verify_mode = _ssl.CERT_NONE
_CFG_REF = {"cfg": {}}


def _opener():
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=_CSL))


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE, "data")
os.makedirs(DATA_DIR, exist_ok=True)
CACHE_PATH = os.path.join(DATA_DIR, "calendar_cache.json")

ET = ZoneInfo("America/New_York")
BJ = timezone(timedelta(hours=8), "Asia/Shanghai")

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
BEA_URL = "https://www.bea.gov/news/schedule"
CENSUS_URL = "https://www.census.gov/economic-indicators/calendar-listview.html"
FED_FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FED_RATE_URL = "https://www.federalreserve.gov/monetarypolicy/openmarket.htm"
TREASURY_URL = "https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json"
NASDAQ_EARN_URL = "https://api.nasdaq.com/api/calendar/earnings?date="
SEC_NVDA_URL = "https://data.sec.gov/submissions/CIK0001045810.json"
SEC_UA = "TradeContractDashboard research@bitdge.com"

TYPES = ("macro", "fomc", "policy", "earnings", "employment")

KEY_EARN_SYMBOLS = {
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "AVGO", "TSLA", "AMD",
    "NFLX", "CRM", "ORCL", "ADBE", "COST", "WMT", "JPM", "GS", "BAC", "LLY", "UNH",
    "XOM", "HD", "MCD", "NKE", "LULU", "CRWD", "MRVL", "MU", "QCOM", "INTC", "PLTR",
}
MEGA_EARN_SYMBOLS = {"NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "AVGO", "TSLA"}

_cache = {}
_disk_lock = threading.Lock()


def _load_disk():
    with _disk_lock:
        if not _cache:
            try:
                with open(CACHE_PATH, encoding="utf-8") as f:
                    _cache.update(json.load(f) or {})
            except Exception:
                pass


def _save_disk():
    with _disk_lock:
        tmp = f"{CACHE_PATH}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(_cache, f, ensure_ascii=False)
            os.replace(tmp, CACHE_PATH)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass


def _get(url, ttl, ua=None, headers=None):
    """带内存+磁盘缓存的 GET；失败时回退 last-good，返回 (text, stale)。"""
    _load_disk()
    now = time.time()
    hit = _cache.get(url)
    if hit and now - hit.get("ts", 0) < ttl:
        return hit["body"], False
    hdrs = dict(HEADERS)
    if ua:
        hdrs["User-Agent"] = ua
    if headers:
        hdrs.update(headers)
    try:
        req = urllib.request.Request(url, headers=hdrs)
        body = _opener().open(req, timeout=12).read().decode("utf-8", "ignore")
        _cache[url] = {"ts": now, "body": body}
        _save_disk()
        return body, False
    except Exception:
        if hit:
            return hit["body"], True
        raise


def _get_json(url, ttl, ua=None, headers=None):
    body, stale = _get(url, ttl, ua=ua, headers=headers)
    return json.loads(body), stale


def _strip(html):
    txt = re.sub(r"<[^>]+>", " ", html)
    txt = txt.replace("&nbsp;", " ").replace("&#58;", ":").replace("&#47;", "/").replace("&amp;", "&")
    return re.sub(r"\s+", " ", txt).strip()


def _cells(row_html):
    return [_strip(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S | re.I)]


def _et_to_bj(dt_et):
    dt_bj = dt_et.astimezone(BJ)
    same_day = dt_bj.date() == dt_et.date()
    return dt_bj, same_day


def _parse_num(s):
    if not s:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(s).replace(",", ""))
    return float(m.group(0)) if m else None


def _ref_month_label(dt_et):
    m = dt_et.month - 1 or 12
    return f"{m} 月"


def _clean_pct(s):
    s = (s or "").strip()
    return s.replace("|", " / ") if s else None


# ---------------------------------------------------------------- ForexFactory

_FF_GROUP = {
    "cpi": ("macro", 5, "CPI", "美元 / 美债 / 黄金 / 纳指", "https://www.bls.gov/cpi/"),
    "ppi": ("macro", 3, "PPI", "通胀链条上游 / 美债", "https://www.bls.gov/ppi/"),
    "nfp": ("employment", 5, "非农就业报告", "美元 / 美债 / 黄金 / 纳指", "https://www.bls.gov/ces/"),
    "jobless": ("employment", 4, "初请失业金", "就业韧性 / 美债", "https://www.dol.gov/ui/data.pdf"),
    "adp": ("employment", 3, "ADP 就业人数", "非农前瞻 / 美元", "https://adpemploymentreport.com/"),
    "jolts": ("employment", 3, "JOLTS 职位空缺", "劳动力需求 / 美债", "https://www.bls.gov/jlt/"),
    "retail": ("macro", 3, "零售销售", "消费韧性 / 美元 / 纳指", "https://www.census.gov/retail/index.html"),
    "ism_svc": ("macro", 3, "ISM 服务业 PMI", "服务业景气 / 美元", "https://www.ismworld.org/"),
    "ism_mfg": ("macro", 3, "ISM 制造业 PMI", "制造业景气 / 美元", "https://www.ismworld.org/"),
    "fomc": ("fomc", 5, "FOMC 利率决议", "美元 / 美债 / 黄金 / 纳指 / 加密", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
}

# v1.2：CPI 一次发布拆成 4 条独立子指标（各自标星、可单独设提醒）
_CPI_SUBS = {
    "CPI y/y": ("cpi-yoy", "未季调 CPI 年率", "CPI 年率", 5),
    "CPI m/m": ("cpi-mom", "季调后 CPI 月率", "CPI 月率", 4),
    "Core CPI m/m": ("core-cpi-mom", "季调后核心 CPI 月率", "核心CPI月率", 3),
    "Core CPI y/y": ("core-cpi-yoy", "未季调核心 CPI 年率", "核心CPI年率", 3),
}


_FF_LOW_OK = ("unemployment claims", "bond auction", "note auction", "pce price index")


def _ff_classify(title):
    t = title.lower()
    if "federal funds rate" in t or "fomc statement" in t or "fomc economic projections" in t or "fomc press conference" in t:
        return "fomc"
    if "core cpi" in t or t.startswith("cpi "):
        return "cpi"
    if "core ppi" in t or t.startswith("ppi "):
        return "ppi"
    if "pce price index" in t:
        return "pce"
    if "non-farm employment change" in t or "unemployment rate" == t or "average hourly earnings" in t:
        return "nfp"
    if "unemployment claims" in t:
        return "jobless"
    if "adp non-farm" in t:
        return "adp"
    if "jolts" in t:
        return "jolts"
    if "retail sales" in t and "core" in t or t == "retail sales m/m":
        return "retail"
    if "ism services pmi" in t:
        return "ism_svc"
    if "ism manufacturing pmi" in t:
        return "ism_mfg"
    if ("bond auction" in t or "note auction" in t) and "bill" not in t:
        return "auction_" + t
    if "speaks" in t or "testifies" in t:
        if "fomc" in t or "fed " in t:
            return "fed_speak_" + title
        if "treasury" in t:
            return "policy_speak_" + title
    return None


def _fmt_2dp(s):
    v = _parse_num(s)
    return f"{v:.2f}%" if v is not None else None


def _k_to_wan(s):
    if not s:
        return None
    v = _parse_num(s)
    if v is None:
        return _clean_pct(s)
    if "K" in s.upper():
        return f"{v / 10:.1f}"
    if "M" in s.upper():
        return f"{v * 100:.1f}"
    return f"{v:.1f}"


def _build_ff_event(key, items):
    items = sorted(items, key=lambda r: r["date"])
    dt_et = datetime.fromisoformat(items[0]["date"])
    dt_bj, same_day = _et_to_bj(dt_et)
    date_et = dt_et.date().isoformat()
    time_bj = dt_bj.strftime("%H:%M")
    ts = dt_et.timestamp()
    now = time.time()
    by_title = {r["title"]: r for r in items}

    if key == "fomc":
        rate = by_title.get("Federal Funds Rate") or items[0]
        has_sep = any("Projections" in r["title"] for r in items)
        has_press = any("Press Conference" in r["title"] for r in items)
        fc, pv, ac = _clean_pct(rate.get("forecast")), _clean_pct(rate.get("previous")), _clean_pct(rate.get("actual"))
        parts = []
        if has_sep:
            parts.append("含经济预测摘要 SEP / 点阵图")
        if has_press:
            parts.append("随后举行新闻发布会")
        name = f"FOMC 利率决议（{fc or '待定'}）" if ts < now and ac else "FOMC 利率决议"
        if ac:
            direction = ""
            if fc and pv and _parse_num(fc) is not None and _parse_num(pv) is not None:
                diff = round((_parse_num(ac) - _parse_num(pv)) * 100)
                direction = f"{'加息' if diff > 0 else '降息'}{abs(diff)}bp → " if diff else "维持 "
            name = f"FOMC {direction}{ac}".strip()
        return {
            "id": f"ff-fomc-{date_et}", "date": date_et,
            "time": time_bj if same_day else f"次日 {time_bj}",
            "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": ts,
            "name": name, "short": "FOMC 利率决议", "type": "fomc", "importance": 5,
            "previous": pv, "forecast": fc, "actual": ac, "unit": "%",
            "detail": " · ".join(parts) or "联邦公开市场委员会利率决策",
            "impact": _FF_GROUP["fomc"][3], "symbol": None,
            "source": "Federal Reserve / ForexFactory", "url": _FF_GROUP["fomc"][4],
        }

    if key.startswith("auction_"):
        label = {"10-year note auction": "10 年期国债拍卖", "10-y bond auction": "10 年期国债拍卖",
                 "30-year bond auction": "30 年期国债拍卖", "30-y bond auction": "30 年期国债拍卖",
                 "20-year bond auction": "20 年期国债拍卖", "20-y bond auction": "20 年期国债拍卖",
                 "7-year note auction": "7 年期国债拍卖", "7-y note auction": "7 年期国债拍卖"}.get(
                     items[0]["title"].lower(), items[0]["title"])
        r = items[0]
        return {
            "id": f"ff-{key}-{date_et}", "date": date_et,
            "time": time_bj if same_day else f"次日 {time_bj}",
            "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": ts,
            "name": label, "short": label,
            "type": "policy", "importance": 2,
            "previous": _clean_pct(r.get("previous")), "forecast": _clean_pct(r.get("forecast")),
            "actual": _clean_pct(r.get("actual")), "unit": "%",
            "detail": "关注得标利率与长端需求", "impact": "美债收益率 / 美元",
            "symbol": None, "source": "US Treasury / ForexFactory",
            "url": "https://www.treasurydirect.gov/auctions/upcoming/",
        }

    if key.startswith("fed_speak_") or key.startswith("policy_speak_"):
        r = items[0]
        is_fed = key.startswith("fed_speak_")
        who = r["title"].replace(" Speaks", "").replace(" Testifies", "")
        label = ("美联储 " if is_fed else "财政部 ") + who + (" 讲话" if "Speaks" in r["title"] else " 听证")
        return {
            "id": f"ff-sp-{abs(hash(key)) % 10**8}-{date_et}", "date": date_et,
            "time": time_bj if same_day else f"次日 {time_bj}",
            "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": ts,
            "name": label, "short": label[:12], "type": "fomc" if is_fed else "policy",
            "importance": 3 if ("Powell" in who or "Waller" in who or "Bessent" in who) else 2,
            "recap": False,
            "previous": None, "forecast": None, "actual": None, "unit": "",
            "detail": r["title"], "impact": "政策预期 / 美元 / 美债",
            "symbol": None, "source": "ForexFactory", "url": "https://www.federalreserve.gov/newsevents/calendar.htm",
        }

    if key == "pce":
        ref = _ref_month_label(dt_et)
        r = next((x for x in items if "y/y" in x["title"].lower()), items[0])
        return {
            "id": f"ff-pce-{date_et}", "date": date_et,
            "time": time_bj if same_day else f"次日 {time_bj}",
            "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": ts,
            "name": f"{ref} PCE 物价指数", "short": f"{ref} PCE", "type": "macro", "importance": 5,
            "previous": _clean_pct(r.get("previous")), "forecast": _clean_pct(r.get("forecast")),
            "actual": _clean_pct(r.get("actual")), "unit": "%",
            "detail": " · ".join(f"{x['title']} 预期 {x.get('forecast') or '—'} / 前值 {x.get('previous') or '—'}" for x in items),
            "impact": "美联储最关注通胀指标 / 美元 / 美债 / 黄金", "symbol": None,
            "source": "BEA / ForexFactory", "url": BEA_URL,
        }

    if key == "cpi":
        ref = _ref_month_label(dt_et)
        out = []
        for r in items:
            sub = _CPI_SUBS.get(r["title"])
            if not sub:
                continue
            slug, cname, short_c, imp = sub
            out.append({
                "id": f"us-{slug}-{date_et}", "date": date_et,
                "time": time_bj if same_day else f"次日 {time_bj}",
                "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": ts,
                "name": f"美国 {ref}{cname}", "short": short_c, "type": "macro", "importance": imp,
                "previous": _fmt_2dp(r.get("previous")), "forecast": _fmt_2dp(r.get("forecast")),
                "actual": _fmt_2dp(r.get("actual")), "unit": "%",
                "detail": f"BLS {r['title']}（美东 {dt_et.strftime('%H:%M')} 发布）",
                "impact": "美元 / 美债 / 黄金 / 纳指", "symbol": None,
                "source": "BLS / ForexFactory", "url": "https://www.bls.gov/cpi/",
            })
        return out

    etype, imp, base_name, impact, url = _FF_GROUP[key]
    ref = (_ref_month_label(dt_et) + " ") if key in ("cpi", "ppi", "nfp", "retail") else ""
    headline = None
    for r in items:
        t = r["title"].lower()
        if key in ("cpi", "ppi") and t.endswith("y/y") and "core" not in t:
            headline = r
        elif key == "retail" and t == "retail sales m/m":
            headline = r
        elif key == "nfp" and "non-farm employment change" in t:
            headline = r
        elif key in ("jobless", "adp", "jolts", "ism_svc", "ism_mfg"):
            headline = r
    headline = headline or items[0]

    def _fmt_sub(r):
        t = r["title"]
        for pre in ("Core ", "CPI ", "PPI ", "Retail Sales ", "Average Hourly Earnings "):
            if t.startswith(pre) and pre.strip() not in ("CPI", "PPI"):
                t = t[len(pre):]
        t = t.replace("m/m", "环比").replace("y/y", "同比")
        if key in ("cpi", "ppi"):
            t = t.replace("CPI ", "整体").replace("PPI ", "整体").replace("Core ", "核心")
        vals = []
        if _clean_pct(r.get("forecast")):
            vals.append("预期 " + r["forecast"])
        if _clean_pct(r.get("previous")):
            vals.append("前值 " + r["previous"])
        if _clean_pct(r.get("actual")):
            vals.append("公布 " + r["actual"])
        return f"{t} {' / '.join(vals)}" if vals else ""

    detail = " · ".join(x for x in (_fmt_sub(r) for r in items) if x)
    fc, pv, ac = _clean_pct(headline.get("forecast")), _clean_pct(headline.get("previous")), _clean_pct(headline.get("actual"))
    short = f"{ref}{base_name}"
    name = short
    if key == "jobless":
        wk_end = (dt_et.date() - timedelta(days=(dt_et.weekday() - 5) % 7)).strftime("%-m 月 %-d 日")
        name = f"美国至 {wk_end}当周初请失业金人数（万）"
        short = "初请失业金"
        fc, pv, ac = _k_to_wan(fc), _k_to_wan(pv), _k_to_wan(ac)
    elif key == "ppi":
        name = f"{ref}{base_name}（年率）"
    elif key == "nfp" and fc:
        name = f"{short}（预期 {fc}）"
    return {
        "id": f"ff-{key}-{date_et}", "date": date_et,
        "time": time_bj if same_day else f"次日 {time_bj}",
        "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": ts,
        "name": name, "short": short, "type": etype, "importance": imp,
        "previous": pv, "forecast": fc, "actual": ac, "unit": "",
        "detail": detail, "impact": impact, "symbol": None,
        "source": "ForexFactory", "url": url,
    }


def fetch_ff_events():
    rows, stale = _get_json(FF_URL, 900)
    groups = {}
    for r in rows or []:
        if r.get("country") != "USD":
            continue
        title = r.get("title") or ""
        imp = r.get("impact")
        if imp not in ("High", "Medium") and not (imp == "Low" and any(k in title.lower() for k in _FF_LOW_OK)):
            continue
        key = _ff_classify(title)
        if not key:
            continue
        bucket = r["date"][:10] if key == "fomc" else r["date"]
        groups.setdefault((key, bucket), []).append(r)
    out = []
    for (key, _iso), items in groups.items():
        try:
            built = _build_ff_event(key, items)
            if isinstance(built, list):
                out.extend(built)
            elif built:
                out.append(built)
        except Exception:
            continue
    return out, stale


# ---------------------------------------------------------------- BEA / Census 官方日程

_MONTHS = {m: i for i, m in enumerate(
    ("January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"), 1)}


def _mk_official_event(eid, date_et, time_et, name, short, etype, imp, detail, impact, source, url, forecast=None, previous=None):
    dt_et = datetime.strptime(f"{date_et} {time_et or '08:30'}", "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    dt_bj, same_day = _et_to_bj(dt_et)
    return {
        "id": eid, "date": date_et,
        "time": (dt_bj.strftime("%H:%M") if same_day else f"次日 {dt_bj.strftime('%H:%M')}"),
        "time_et": dt_et.strftime("%H:%M"), "bj_date": dt_bj.date().isoformat(), "ts": dt_et.timestamp(),
        "name": name, "short": short, "type": etype, "importance": imp,
        "previous": previous, "forecast": forecast, "actual": None, "unit": "",
        "detail": detail, "impact": impact, "symbol": None, "source": source, "url": url,
    }


def fetch_bea_events():
    body, stale = _get(BEA_URL, 6 * 3600)
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S | re.I):
        cs = _cells(row)
        if len(cs) < 2:
            continue
        joined = " ".join(cs)
        m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\s+(\d{1,2}:\d{2})\s*(AM|PM)", joined)
        if not m:
            continue
        mon, day, hm, ap = _MONTHS[m.group(1)], int(m.group(2)), m.group(3), m.group(4)
        hh, mm = map(int, hm.split(":"))
        if ap.upper() == "PM" and hh != 12:
            hh += 12
        if ap.upper() == "AM" and hh == 12:
            hh = 0
        title = cs[-1]
        ym = re.search(r"(20\d{2})", title)
        yr = int(ym.group(1)) if ym else datetime.now(ET).year
        try:
            cand = datetime(yr, mon, day)
        except ValueError:
            continue
        today = datetime.now(ET).date()
        if (cand.date() - today).days > 200:
            cand = cand.replace(year=yr - 1)
        elif (today - cand.date()).days > 200:
            cand = cand.replace(year=yr + 1)
        date_et = cand.date().isoformat()
        time_et = f"{hh:02d}:{mm:02d}"
        ref = f"{mon - 1 or 12} 月"
        if "Personal Income and Outlays" in title:
            out.append(_mk_official_event(
                f"bea-pce-{date_et}", date_et, time_et,
                f"{ref} PCE 物价指数", f"{ref} PCE", "macro", 5,
                f"BEA《个人收入与支出》（{title}），含美联储最关注的 PCE 通胀指标",
                "美元 / 美债 / 黄金 / 纳指", "BEA", BEA_URL))
        elif "GDP (Third Estimate)" in title:
            q = re.search(r"(\d)(?:st|nd|rd|th) Quarter", title)
            qlab = f"Q{q.group(1)} " if q else ""
            out.append(_mk_official_event(
                f"bea-gdp3-{date_et}", date_et, time_et,
                f"{qlab}GDP 第三估", f"{qlab}GDP 三估", "macro", 3,
                title, "美元 / 美债", "BEA", BEA_URL))
        elif "GDP (Advance Estimate)" in title:
            out.append(_mk_official_event(
                f"bea-gdpa-{date_et}", date_et, time_et,
                "GDP 初值", "GDP 初值", "macro", 4, title, "美元 / 美债", "BEA", BEA_URL))
        elif "GDP (Second Estimate)" in title:
            out.append(_mk_official_event(
                f"bea-gdp2-{date_et}", date_et, time_et,
                "GDP 第二估", "GDP 二估", "macro", 3, title, "美元 / 美债", "BEA", BEA_URL))
    return out, stale


def fetch_census_events():
    body, stale = _get(CENSUS_URL, 6 * 3600)
    out = []
    try:
        sched_body, st2 = _get("https://www.census.gov/retail/release_schedule.html", 12 * 3600)
        stale = stale or st2
        first_tb = re.search(r"<table[^>]*>(.*?)</table>", sched_body, re.S | re.I)
        if first_tb:
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", first_tb.group(1), re.S | re.I):
                cs = _cells(row)
                if len(cs) < 2:
                    continue
                dm = re.fullmatch(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})", cs[0])
                rd = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(20\d{2})", cs[1])
                if not dm or not rd:
                    continue
                ref_m, ref_y = _MONTHS[dm.group(1)], int(dm.group(2))
                rel_m, rel_d, rel_y = _MONTHS[rd.group(1)], int(rd.group(2)), int(rd.group(3))
                date_et = datetime(rel_y, rel_m, rel_d).date().isoformat()
                out.append(_mk_official_event(
                    f"census-retail-{date_et}", date_et, "08:30",
                    f"{ref_m} 月零售销售", f"{ref_m} 月零售销售", "macro", 3,
                    f"美国人口普查局 Advance Monthly Retail Trade Report（{dm.group(1)} {ref_y} 数据，美东 8:30 发布）",
                    "消费韧性 / 美元 / 纳指", "US Census", "https://www.census.gov/retail/release_schedule.html"))
    except Exception:
        pass
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S | re.I):
        cs = _cells(row)
        joined = " ".join(cs)
        if "Advance Monthly Sales for Retail" not in joined and "Advance Report on Durable Goods" not in joined:
            continue
        m = re.search(r'sorttable_customkey="(\d{12})"', row) or re.search(r"A(20\d{10})", row)
        if not m:
            continue
        digits = m.group(1)
        try:
            dt_et = datetime.strptime(digits, "%Y%m%d%H%M").replace(tzinfo=ET)
        except ValueError:
            continue
        date_et = dt_et.date().isoformat()
        time_et = dt_et.strftime("%H:%M")
        ref = f"{dt_et.month - 1 or 12} 月"
        if "Retail" in joined:
            out.append(_mk_official_event(
                f"census-retail-{date_et}", date_et, time_et,
                f"{ref}零售销售", f"{ref}零售销售", "macro", 3,
                "美国人口普查局《Advance Monthly Sales for Retail and Food Services》",
                "消费韧性 / 美元 / 纳指", "US Census", "https://www.census.gov/retail/index.html"))
        else:
            out.append(_mk_official_event(
                f"census-durable-{date_et}", date_et, time_et,
                f"{ref}耐用品订单初值", f"{ref}耐用品订单", "macro", 2,
                "美国人口普查局耐用品订单初值", "制造业 / 美元", "US Census",
                "https://www.census.gov/manufacturing/m3/",))
    return out, stale


# ---------------------------------------------------------------- 美联储 FOMC + 点阵图

def fetch_fed_calendar():
    body, stale = _get(FED_FOMC_URL, 12 * 3600)
    meetings = []
    for yr_m in re.finditer(r"(20\d{2})\s+FOMC Meetings(.*?)(?=(?:20\d{2}\s+FOMC Meetings)|\Z)", body, re.S):
        yr = int(yr_m.group(1))
        if yr < datetime.now(ET).year - 1:
            continue
        sec = yr_m.group(2)
        for blk in re.findall(r'<div class="fomc-meeting[^"]*"[^>]*>(.*?)</div>\s*</div>', sec, re.S):
            txt = _strip(blk)
            dm = re.search(r"([A-Z][a-z]+(?:/[A-Z][a-z]+)?)\s+(\d{1,2})-(\d{1,2})", txt)
            if not dm:
                continue
            mon_s, d1, d2 = dm.group(1), int(dm.group(2)), int(dm.group(3))
            parts = mon_s.split("/")
            m1 = _MONTHS[parts[0]]
            m2 = _MONTHS[parts[-1]]
            try:
                start = datetime(yr, m1, d1).date()
                end = datetime(yr, m2, d2).date()
            except ValueError:
                continue
            meetings.append({
                "start": start.isoformat(), "end": end.isoformat(),
                "sep": "*" in txt.split("Statement")[0],
                "strategy": "Strategy" in txt,
            })
    meetings.sort(key=lambda x: x["end"])
    return meetings, stale


def fetch_fed_rates():
    """美联储官网 openmarket.htm：当前联邦基金目标区间 + 年内加息次数。"""
    body, stale = _get(FED_RATE_URL, 6 * 3600)
    rows = []
    for yr_m in re.finditer(r'<h4>\s*(20\d{2})\s*</h4>\s*<div class="data-table"[^>]*>\s*<table[^>]*>(.*?)</table>', body, re.S | re.I):
        yr = int(yr_m.group(1))
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", yr_m.group(2), re.S | re.I):
            cs = _cells(row)
            if len(cs) < 4:
                continue
            m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", cs[0])
            lv = re.search(r"(\d+\.\d+)\s*-\s*(\d+\.\d+)", cs[3])
            if not m or not lv:
                continue
            dt = datetime(yr, _MONTHS[m.group(1)], int(m.group(2))).date()
            lo, hi = float(lv.group(1)), float(lv.group(2))
            inc = int(_parse_num(cs[1]) or 0)
            dec = int(_parse_num(cs[2]) or 0)
            rows.append({"date": dt.isoformat(), "lo": lo, "hi": hi, "inc": inc, "dec": dec, "year": yr})
    rows.sort(key=lambda r: r["date"])
    if not rows:
        return None, stale
    last = rows[-1]
    hikes_this_yr = sum(1 for r in rows if r["year"] == last["year"] and r["inc"] > 0)
    cuts_this_yr = sum(1 for r in rows if r["year"] == last["year"] and r["dec"] > 0)
    return {"current": last, "hikes_this_yr": hikes_this_yr, "cuts_this_yr": cuts_this_yr, "rows": rows}, stale


def fetch_sep_dotplot(meetings, cur_mid=4.125):
    today = datetime.now(ET).date()
    past_sep = [m for m in meetings if m["sep"] and m["end"] <= today.isoformat()]
    if not past_sep:
        return None
    latest = past_sep[-1]
    ymd = latest["end"].replace("-", "")
    url = f"https://www.federalreserve.gov/monetarypolicy/fomcprojtabl{ymd}.htm"
    try:
        body, _ = _get(url, 24 * 3600)
    except Exception:
        return None
    tables = re.findall(r"<table[^>]*>(.*?)</table>", body, re.S | re.I)
    dots = {}
    median_row = None
    for tb in tables:
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S | re.I):
            cs = _cells(row)
            if not cs:
                continue
            if cs[0] == "Federal funds rate" and len(cs) >= 5:
                median_row = cs
            if re.fullmatch(r"\d\.\d{3}", cs[0]) and len(cs) >= 6:
                nums = [int(c) if c.isdigit() else 0 for c in cs[1:6]]
                dots[float(cs[0])] = nums
    if not dots:
        return None
    next_yr = datetime.strptime(latest["end"], "%Y-%m-%d").year + 1
    # 表列固定为 当年 / 次年 / 第三年 / 第四年 / 长期
    col_next = 1
    dist = [(rate, vals[col_next]) for rate, vals in sorted(dots.items(), reverse=True) if vals[col_next] > 0]
    total = sum(n for _, n in dist)
    expanded = []
    for rate, n in dist:
        expanded.extend([rate] * n)
    expanded.sort()
    median = expanded[len(expanded) // 2] if expanded else None
    if median_row and len(median_row) > col_next + 1:
        median = _parse_num(median_row[col_next + 1]) or median
    steps = {}
    for rate, n in dist:
        bp = round((rate - cur_mid) * 100)
        times = round(bp / 25)
        steps[times] = steps.get(times, 0) + n
    hikes = sum(n for t, n in steps.items() if t > 0)
    cuts = sum(n for t, n in steps.items() if t < 0)
    hold = steps.get(0, 0)
    parts = []
    for t, cnt in sorted(steps.items(), key=lambda kv: (-kv[1], -kv[0])):
        if t > 0:
            parts.append(f"{cnt} 人看 +{t} 次")
        elif t == 0:
            parts.append(f"{cnt} 人看持平")
        else:
            parts.append(f"{cnt} 人看降息 {-t} 次")
    return {
        "meeting_end": latest["end"], "year": next_yr, "median": median,
        "hikes": hikes, "holds": hold, "cuts": cuts, "total": total,
        "dist": dist, "steps": steps, "summary": " / ".join(parts), "url": url,
    }


def fetch_fomc_events(meetings, frm, to):
    out = []
    today = datetime.now(ET).date()
    for m in meetings:
        end_dt = datetime.strptime(m["end"], "%Y-%m-%d").date()
        if m["strategy"]:
            continue
        if frm - timedelta(days=10) <= end_dt <= to + timedelta(days=45):
            dt_et = datetime(end_dt.year, end_dt.month, end_dt.day, 14, 0, tzinfo=ET)
            dt_bj, same_day = _et_to_bj(dt_et)
            suffix = "（含点阵图 SEP）" if m["sep"] else ""
            out.append({
                "id": f"fed-fomc-{m['end']}", "date": m["end"],
                "time": dt_bj.strftime("%H:%M") if same_day else f"次日 {dt_bj.strftime('%H:%M')}",
                "time_et": "14:00", "bj_date": dt_bj.date().isoformat(), "ts": dt_et.timestamp(),
                "name": f"FOMC 利率决议{suffix}", "short": "FOMC 利率决议", "type": "fomc",
                "importance": 5, "previous": None, "forecast": None,
                "actual": None, "unit": "%",
                "detail": f"会议 {m['start']} 至 {m['end']}" + ("，公布经济预测与点阵图" if m["sep"] else ""),
                "impact": "美元 / 美债 / 黄金 / 纳指 / 加密", "symbol": None,
                "source": "Federal Reserve", "url": FED_FOMC_URL,
            })
        # 会议纪要（会后 3 周，14:00 ET）
        min_dt = end_dt + timedelta(days=21)
        if frm <= min_dt <= to and min_dt >= today - timedelta(days=1):
            dt_et = datetime(min_dt.year, min_dt.month, min_dt.day, 14, 0, tzinfo=ET)
            dt_bj, same_day = _et_to_bj(dt_et)
            out.append({
                "id": f"fed-min-{min_dt.isoformat()}", "date": min_dt.isoformat(),
                "time": dt_bj.strftime("%H:%M") if same_day else f"次日 {dt_bj.strftime('%H:%M')}",
                "time_et": "14:00", "bj_date": dt_bj.date().isoformat(), "ts": dt_et.timestamp(),
                "name": "FOMC 会议纪要", "short": "FOMC 纪要", "type": "fomc",
                "importance": 3, "previous": None, "forecast": None, "actual": None, "unit": "",
                "detail": f"{m['start']}~{m['end']} 会议纪要", "impact": "美元 / 美债",
                "symbol": None, "source": "Federal Reserve", "url": FED_FOMC_URL,
            })
    return out


# ---------------------------------------------------------------- 财政部拍卖

def fetch_treasury_events():
    rows, stale = _get_json(TREASURY_URL, 6 * 3600)
    out = []
    for r in rows or []:
        if r.get("securityType") not in ("Note", "Bond"):
            continue
        term = r.get("securityTerm") or ""
        if not any(k in term for k in ("30-Year", "29-Year", "20-Year", "19-Year", "10-Year", "9-Year", "7-Year", "6-Year")):
            continue
        ad = (r.get("competitiveAuctionCloseDate") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", ad):
            continue
        if "30-Year" in term or "29-Year" in term:
            label = "30 年期国债拍卖"
        elif "20-Year" in term or "19-Year" in term:
            label = "20 年期国债拍卖"
        elif "10-Year" in term or "9-Year" in term:
            label = "10 年期国债拍卖"
        else:
            label = "7 年期国债拍卖"
        amt = _parse_num(r.get("offeringAmount"))
        amt_s = f"规模 ${amt / 1e9:.0f}B" if amt else ""
        ev = _mk_official_event(
            f"ust-{r.get('cusip')}-{ad}", ad, "13:00", label, label, "policy", 2,
            f"{term} · CUSIP {r.get('cusip')} · {amt_s}（美东 13:00 竞标截止）",
            "美债收益率 / 美元", "US Treasury", "https://www.treasurydirect.gov/auctions/upcoming/")
        out.append(ev)
    return out, stale


# ---------------------------------------------------------------- Nasdaq 关键财报

def _mcap(s):
    v = _parse_num(s)
    return v or 0.0


def _fetch_earnings_day(d):
    url = NASDAQ_EARN_URL + d
    try:
        data, stale = _get_json(url, 6 * 3600, headers={"Accept": "application/json", "domain-id": "www"})
    except Exception:
        return [], False
    rows = ((data or {}).get("data") or {}).get("rows") or []
    keyed = []
    for r in rows:
        sym = (r.get("symbol") or "").strip().upper()
        mc = _mcap(r.get("marketCap"))
        if not sym:
            continue
        if sym not in KEY_EARN_SYMBOLS and (mc < 30e9 or "." in sym):
            continue
        if sym not in KEY_EARN_SYMBOLS and (r.get("epsForecast") in ("", "N/A", None)):
            continue
        keyed.append((mc, sym, r))
    keyed.sort(key=lambda x: -x[0])
    out = []
    for mc, sym, r in keyed[:2]:
        t_raw = r.get("time") or ""
        if "after" in t_raw:
            hm, sess, note = "16:30", "盘后", "美东盘后 · 北京次日凌晨"
        elif "pre" in t_raw:
            hm, sess, note = "07:00", "盘前", "美东盘前 · 北京当日晚间"
        else:
            hm, sess, note = "16:30", "待定", "发布时间未注明"
        dt_et = datetime.strptime(f"{d} {hm}", "%Y-%m-%d %H:%M").replace(tzinfo=ET)
        dt_bj, same_day = _et_to_bj(dt_et)
        imp = 5 if sym == "NVDA" else (4 if sym in MEGA_EARN_SYMBOLS else (2 if mc >= 100e9 else 1))
        eps_fc = (r.get("epsForecast") or "").strip()
        eps_ly = (r.get("lastYearEPS") or "").strip()
        eps_fc = None if eps_fc in ("", "N/A") else eps_fc
        eps_ly = None if eps_ly in ("", "N/A") else eps_ly
        fq = (r.get("fiscalQuarterEnding") or "").strip()
        cname = (r.get("name") or sym).strip()
        out.append({
            "id": f"nasdaq-{sym}-{d}", "date": d,
            "time": sess, "time_et": hm, "bj_date": dt_bj.date().isoformat(), "ts": dt_et.timestamp(),
            "name": f"{sym} 财报（{sess}）", "short": f"{sym} 财报", "type": "earnings",
            "importance": imp, "previous": eps_ly, "forecast": eps_fc, "actual": None, "unit": "EPS",
            "detail": f"{cname} · 财季 {fq or '—'} · 预期 EPS {eps_fc or '—'} · 去年同期 EPS {eps_ly or '—'} · {note}",
            "impact": f"{sym} / 所属板块 / 纳指", "symbol": sym,
            "source": "Nasdaq", "url": f"https://www.nasdaq.com/market-activity/stocks/{sym.lower()}/earnings",
        })
    return out, stale


def fetch_earnings_events(dates):
    if not dates:
        return [], False
    out, stale_any = [], False
    with ThreadPoolExecutor(max_workers=8) as ex:
        for evs, stale in ex.map(_fetch_earnings_day, dates):
            out.extend(evs)
            stale_any = stale_any or stale
    return out, stale_any


# ---------------------------------------------------------------- Polymarket 概率 & NVDA 风险

def _poly_yes(m):
    try:
        prices = json.loads(m.get("outcomePrices") or "[]")
        return float(prices[0]) if prices else None
    except Exception:
        return None


def fetch_polymarket_odds():
    res = {"hike_odds": None, "hike_note": "", "shutdown_odds": None, "shutdown_note": "",
           "shutdown_prob": None, "shutdown_url": None, "shutdown_end": None, "stale": False}
    try:
        d, stale = _get_json("https://gamma-api.polymarket.com/public-search?q=Fed%20Decision%20in%20January&limit_per_type=3", 1800)
        res["stale"] = res["stale"] or stale
        for ev in d.get("events", []):
            if ev.get("title") == "Fed Decision in January?":
                tot = 0.0
                for m in ev.get("markets") or []:
                    q = (m.get("question") or "").lower()
                    p = _poly_yes(m)
                    if p is not None and "increase interest rates" in q:
                        tot += p
                if tot > 0:
                    res["hike_odds"] = f"约 {round(tot * 100)}%"
                    res["hike_note"] = "Polymarket 1 月会议加息隐含概率"
                break
    except Exception:
        pass
    try:
        d, stale = _get_json("https://gamma-api.polymarket.com/public-search?q=government%20shutdown&limit_per_type=3", 1800)
        res["stale"] = res["stale"] or stale
        for ev in d.get("events", []):
            if ev.get("title") == "Government shutdown by...?":
                for m in ev.get("markets") or []:
                    q = m.get("question") or ""
                    p = _poly_yes(m)
                    if p is not None and "December 12" in q:
                        res["shutdown_odds"] = f"约 {round(p * 100)}%"
                        res["shutdown_note"] = "Polymarket · 12/12 前关门概率"
                        res["shutdown_prob"] = p
                        res["shutdown_url"] = "https://polymarket.com/event/" + (ev.get("slug") or "government-shutdown-by")
                        res["shutdown_end"] = (m.get("endDate") or "")[:10]
                        break
                if not res["shutdown_odds"]:
                    for m in ev.get("markets") or []:
                        q = m.get("question") or ""
                        p = _poly_yes(m)
                        if p is not None and "December 31?" in q:
                            res["shutdown_odds"] = f"约 {round(p * 100)}%"
                            res["shutdown_note"] = "Polymarket · 12/31 前关门概率"
                            break
                break
    except Exception:
        pass
    return res


def fetch_nvda_risk():
    try:
        d, _ = _get_json(SEC_NVDA_URL, 6 * 3600, ua=SEC_UA)
        r = d["filings"]["recent"]
        nt = next((i for i, f in enumerate(r["form"]) if f == "NT 10-Q"), None)
        if nt is None:
            return []
        nt_date = r["filingDate"][nt]
        acc = r["accessionNumber"][nt].replace("-", "")
        doc = r["primaryDocument"][nt]
        url = f"https://www.sec.gov/Archives/edgar/data/1045810/{acc}/{doc}"
        q10 = next((i for i, f in enumerate(r["form"])
                    if f == "10-Q" and r["filingDate"][i] >= nt_date), None)
        rep = r["reportDate"][q10] if q10 is not None else ""
        per = f"（截至 {rep}）" if rep else ""
        nt_s = f"{int(nt_date[5:7])}/{int(nt_date[8:10])}"
        if q10 is not None:
            filed = r["filingDate"][q10]
            filed_s = f"{int(filed[5:7])}/{int(filed[8:10])}"
            detail = (f"Q3 FY27{per} 10-Q 曾延期：{nt_s} 提交 NT 10-Q 延期申报，{filed_s} 已补交正式 10-Q"
                      f" · 出口管制与监管后续披露需持续跟踪（来源：SEC EDGAR）")
        else:
            detail = f"Q3 FY27{per} 10-Q 延期提交：{nt_s} 提交 NT 10-Q，正式 10-Q 尚未披露（来源：SEC EDGAR）"
        return [{
            "title": "英伟达 NVDA 风险",
            "detail": detail,
            "tags": ["NVDA", "半导体", "纳指"],
            "url": url, "source": "SEC EDGAR",
        }]
    except Exception:
        return []


# ---------------------------------------------------------------- 提醒订阅（落盘持久化）

REMIND_PATH = os.path.join(BASE, "calendar_remind.json")


def load_reminders():
    data = load_json(REMIND_PATH, [])
    return set(data) if isinstance(data, list) else set()


def set_reminder(event_id, on):
    if not event_id or len(event_id) > 120:
        raise ValueError("invalid event id")
    cur = load_reminders()
    if on:
        cur.add(event_id)
    else:
        cur.discard(event_id)
    tmp = REMIND_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(cur), f, ensure_ascii=False)
    os.replace(tmp, REMIND_PATH)
    return sorted(cur)


# ---------------------------------------------------------------- 合并与聚合

def _merge_into(dst, src):
    if src.get("actual") and not dst.get("actual"):
        dst["actual"] = src["actual"]
    if src.get("forecast") and not dst.get("forecast"):
        dst["forecast"] = src["forecast"]
    if src.get("previous") and not dst.get("previous"):
        dst["previous"] = src["previous"]
    if src.get("detail") and src["detail"] not in (dst.get("detail") or ""):
        dst["detail"] = ((dst.get("detail") or "") + " · " + src["detail"]).strip(" ·")
    if src.get("source") and src["source"] not in (dst.get("source") or ""):
        dst["source"] = f"{dst.get('source') or ''} / {src['source']}".strip(" /")


def _dedup(events):
    by_id = {}
    for e in events:
        by_id[e["id"]] = e
    # 官方日程（BEA PCE/GDP、Census 零售）与同组 FF 事件去重合并
    groups = {}
    for e in list(by_id.values()):
        if e["id"].startswith(("bea-", "census-", "ff-cpi-", "ff-ppi-", "ff-pce-", "ff-retail-", "ff-nfp-", "ff-fomc-", "fed-fomc-")):
            if e["id"].startswith(("ff-fomc-", "fed-fomc-")):
                key = (e["date"], "fomc", "rate")
            elif e["id"].startswith("ff-pce-") or e["id"].startswith("bea-pce-"):
                key = (e["date"], "macro", "pce")
            else:
                key = (e["date"], e["type"], e["short"][:6])
            groups.setdefault(key, []).append(e)
    for _key, items in groups.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: (0 if x["id"].startswith("ff-") else 1,
                                  0 if (x["forecast"] or x["actual"]) else 1, x["ts"], x["id"]))
        keep = items[0]
        for other in items[1:]:
            if _key[1] == "fomc" and other["ts"] < keep["ts"]:
                keep["ts"], keep["time"], keep["time_et"] = other["ts"], other["time"], other["time_et"]
            _merge_into(keep, other)
            by_id.pop(other["id"], None)
    # 国债拍卖：TreasuryDirect 与 FF 同日同期限去重
    auc = {}
    for e in list(by_id.values()):
        if e["type"] == "policy" and "国债拍卖" in e["name"]:
            auc.setdefault((e["date"], e["short"]), []).append(e)
    for _k, items in auc.items():
        if len(items) > 1:
            items.sort(key=lambda x: 0 if x["id"].startswith("ust-") else 1)
            for other in items[1:]:
                _merge_into(items[0], other)
                by_id.pop(other["id"], None)
    out = sorted(by_id.values(), key=lambda x: (x["date"], x["ts"], -x["importance"]))
    now = time.time()
    for e in out:
        if e["actual"]:
            e["status"] = "已公布"
        elif e["ts"] < now - 3600 and e["type"] not in ("policy", "earnings"):
            e["status"] = "待更新"
        elif e["ts"] < now and e["type"] == "earnings":
            e["status"] = "已发布"
        else:
            e["status"] = "待公布"
    return out


def _build_policy_focus(fed_rates, meetings, dot, odds):
    today = datetime.now(ET).date().isoformat()
    if fed_rates and fed_rates.get("current"):
        cur = fed_rates["current"]
        fed_rate = f"{cur['lo']:.2f}–{cur['hi']:.2f}%"
        bp = cur["inc"] or cur["dec"]
        act_txt = (f"加息 {bp}bp" if cur["inc"] else f"降息 {bp}bp") if bp else "维持不变"
        seq = fed_rates["hikes_this_yr"] if cur["inc"] else fed_rates["cuts_this_yr"]
        seq_txt = f" · 今年第 {seq} 次{'加息' if cur['inc'] else '降息'}" if seq else ""
        note = f"{int(cur['date'][5:7])}/{int(cur['date'][8:10])} {act_txt} 生效{seq_txt}"
    else:
        fed_rate, note = "—", "未核实"
    next_m = next((m for m in meetings if m["end"] >= today and not m["strategy"]), None)
    next_rate_cnt = sum(1 for m in meetings if m["end"][:4] == (next_m["end"][:4] if next_m else "") and not m["strategy"])
    if dot and dot.get("median") is not None:
        cur_mid = ((fed_rates["current"]["lo"] + fed_rates["current"]["hi"]) / 2) if fed_rates and fed_rates.get("current") else 4.125
        diff_bp = round((dot["median"] - cur_mid) * 100)
        times = round(diff_bp / 25)
        bias = "偏鹰" if diff_bp > 12 else ("偏鸽" if diff_bp < -12 else "中性")
        step_txt = f"+{times} 次" if times > 0 else (f"{times} 次" if times < 0 else "持平")
        dot_txt = f"{bias} · {dot['year']} 中位数 {dot['median']:.1f}%（{step_txt}）"
        dot_note = f"{dot['total']} 人中 {dot.get('summary') or ''}"
    else:
        dot_txt, dot_note = "未核实", "SEP 页面暂不可得"
    return {
        "fedRate": fed_rate,
        "fedRateNote": note,
        "dotPlot": dot_txt,
        "dotPlotNote": dot_note,
        "dotPlotUrl": (dot or {}).get("url") or FED_FOMC_URL,
        "nextMeeting": f"{next_m['start'][:8]}{next_m['start'][8:]}/{next_m['end'][8:]}" if next_m else "—",
        "nextMeetingNote": (f"决策日 {int(next_m['end'][5:7])}/{int(next_m['end'][8:10])} · {next_m['end'][:4]} 年 {next_rate_cnt} 次议息"
                            if next_m else ""),
        "hikeOdds": odds.get("hike_odds") or "—",
        "hikeNote": odds.get("hike_note") or "市场隐含概率暂不可得",
        "shutdownOdds": odds.get("shutdown_odds") or "—",
        "shutdownNote": odds.get("shutdown_note") or "未核实",
    }


def build_calendar(frm_s, to_s, types=None):
    try:
        frm = datetime.strptime(frm_s, "%Y-%m-%d").date()
    except Exception:
        frm = datetime.now(ET).date().replace(day=1)
    try:
        to = datetime.strptime(to_s, "%Y-%m-%d").date()
    except Exception:
        to = frm + timedelta(days=31)
    if (to - frm).days > 62:
        to = frm + timedelta(days=62)
    if to < frm:
        frm, to = to, frm

    stale_sources = []
    ff_events, st = fetch_ff_events()
    if st:
        stale_sources.append("ForexFactory")
    bea_events, st = fetch_bea_events()
    if st:
        stale_sources.append("BEA")
    try:
        census_events, st = fetch_census_events()
        if st:
            stale_sources.append("Census")
    except Exception:
        census_events = []
    try:
        meetings, st = fetch_fed_calendar()
        if st:
            stale_sources.append("Fed")
    except Exception:
        meetings = []
    try:
        treasury_events, st = fetch_treasury_events()
        if st:
            stale_sources.append("Treasury")
    except Exception:
        treasury_events = []

    fomc_events = fetch_fomc_events(meetings, frm, to)
    earn_dates = [(frm + timedelta(days=i)).isoformat() for i in range((to - frm).days + 1)]
    earn_events, st = fetch_earnings_events(earn_dates)
    if st:
        stale_sources.append("Nasdaq")

    all_events = _dedup(ff_events + bea_events + census_events + fomc_events + treasury_events + earn_events)

    fed_rates = None
    try:
        fed_rates, st = fetch_fed_rates()
        if st:
            stale_sources.append("Fed")
    except Exception:
        pass
    if fed_rates and fed_rates.get("rows"):
        today_s = datetime.now(ET).date().isoformat()
        for e in all_events:
            if e["type"] == "fomc" and e["date"] <= today_s and not e["actual"]:
                hit = next((r for r in fed_rates["rows"]
                            if abs((datetime.strptime(r["date"], "%Y-%m-%d").date()
                                    - datetime.strptime(e["date"], "%Y-%m-%d").date()).days) <= 2), None)
                if hit:
                    e["actual"] = f"{hit['lo']:.2f}–{hit['hi']:.2f}%"
                    e["status"] = "已公布"
    cur_mid = ((fed_rates["current"]["lo"] + fed_rates["current"]["hi"]) / 2) if fed_rates and fed_rates.get("current") else 4.125
    dot = None
    try:
        dot = fetch_sep_dotplot(meetings, cur_mid)
    except Exception:
        pass
    odds = fetch_polymarket_odds()
    if odds.get("stale"):
        stale_sources.append("Polymarket")
    if odds.get("shutdown_prob") is not None and odds.get("shutdown_end"):
        end_dt = datetime.strptime(odds["shutdown_end"], "%Y-%m-%d").date()
        deadline = end_dt - timedelta(days=1)  # 12/12 11:59PM ET 结算 → 12/11 资金截止窗口
        if frm <= deadline <= to and not any(e["id"] == f"us-shutdown-{deadline.isoformat()}" for e in all_events):
            all_events.append({
                "id": f"us-shutdown-{deadline.isoformat()}", "date": deadline.isoformat(),
                "time": "午夜", "time_et": "23:59", "bj_date": (deadline + timedelta(days=1)).isoformat(),
                "ts": datetime(deadline.year, deadline.month, deadline.day, 23, 59, tzinfo=ET).timestamp(),
                "name": "美国政府资金截止（关门风险）", "short": "政府资金截止", "type": "policy", "importance": 5,
                "previous": None, "forecast": odds["shutdown_odds"], "actual": None, "unit": "",
                "detail": f"国会拨款截止窗口 · Polymarket「{end_dt.month}/{end_dt.day} 前关门」隐含概率 {odds['shutdown_odds']}",
                "impact": "财政风险 / 美债 / 黄金 / 美元", "symbol": None,
                "source": "Polymarket", "url": odds.get("shutdown_url") or "https://polymarket.com/",
                "status": "待表决",
            })
            all_events.sort(key=lambda x: (x["date"], x["ts"], -x["importance"]))
    reminders = load_reminders()
    for e in all_events:
        e["country"] = "US"
        e["recap"] = e.get("recap", True)
        e["remind"] = e["id"] in reminders
        if e["id"].startswith("us-shutdown-") and odds.get("shutdown_prob") is not None:
            e["forecast"] = odds["shutdown_odds"]
            e["detail"] = f"国会拨款截止窗口 · Polymarket 隐含关门概率 {odds['shutdown_odds']}"
    risks = fetch_nvda_risk()
    policy = _build_policy_focus(fed_rates, meetings, dot, odds)

    win_events = [e for e in all_events if frm.isoformat() <= e["date"] <= to.isoformat()]
    counts = {t: sum(1 for e in win_events if e["type"] == t) for t in TYPES}
    if types:
        wanted = {t.strip() for t in types.split(",") if t.strip() in TYPES}
        win_events = [e for e in win_events if e["type"] in wanted]

    now_et = datetime.now(ET)
    now_bj = datetime.now(BJ)
    return {
        "from": frm.isoformat(), "to": to.isoformat(),
        "today": now_et.date().isoformat(),
        "today_bj": now_bj.date().isoformat(),
        "now_et": now_et.strftime("%Y-%m-%d %H:%M:%S"),
        "now_bj": now_bj.strftime("%Y-%m-%d %H:%M:%S"),
        "server_ts": time.time(),
        "events": win_events,
        "counts": counts,
        "total": len(win_events),
        "policyFocus": policy,
        "riskAlerts": risks,
        "stale_sources": stale_sources,
        "sources": ["ForexFactory", "BEA", "US Census", "Federal Reserve", "Nasdaq", "US Treasury", "Polymarket", "SEC EDGAR"],
    }


def warm_cache():
    """预热上月/当月/下月可见网格的数据缓存（后台每日定时任务调用）。"""
    t0 = time.time()
    today = datetime.now(ET).date()
    first = today.replace(day=1)
    prev_first = (first - timedelta(days=1)).replace(day=1)
    next_first = (first + timedelta(days=32)).replace(day=1)
    total, stale = 0, []
    for a, b in ((prev_first, first - timedelta(days=1)), (first, next_first - timedelta(days=1))):
        d = build_calendar(a.isoformat(), b.isoformat())
        total += d["total"]
        for s in d["stale_sources"]:
            if s not in stale:
                stale.append(s)
    msg = f"[fincal] warm ok: {total} events in {time.time() - t0:.2f}s, stale={stale or 'none'}"
    print(msg, flush=True)
    return msg


if __name__ == "__main__":
    if "--warm" in sys.argv:
        _CFG_REF["cfg"] = load_json(os.path.join(BASE, "config.json"), {})
        warm_cache()
    else:
        print("usage: python3 fincal.py --warm")
