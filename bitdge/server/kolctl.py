# -*- coding: utf-8 -*-
"""名单后台管理（网页/App 只读后的管理员入口）。

用法（在 /opt/bitdge 下，root）：
  venv/bin/python server/kolctl.py add <url|@handle> [备注名]   # 添加+回填+热更新+验证
  venv/bin/python server/kolctl.py del <id|@handle>             # 删除+热更新+验证（历史保留）
  venv/bin/python server/kolctl.py backfill <@handle> [N]       # 回填最近 N 条（默认 10）
  venv/bin/python server/kolctl.py list                         # 当前名单

说明（v1.8 安全模型）：
- 增删走 monitor.admin_*：原子写 config.json 的 twitter_accounts（保留密钥字段）+ load_config() 热更新，
  CLI 为独立进程——本工具自动重启加载（App 走 API 才是进程内热更新）；下轮采集自动补抓资料。
- App 端管理走 /api/admin/kols* + X-Admin-Token（环境变量 BITDGE_ADMIN_TOKEN），与本工具并存。
- admin_add 不立即探测（识别失败也由下轮采集兜底），add 后立即回填最近 10 条让 feed 可见。
"""
import os
import sys
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)

import monitor
import store


def _boot():
    monitor.load_config()
    store.init(os.path.join(ROOT, "data", "bitdge.db"))


def _verify():
    """CLI 是独立进程：admin 写入只落盘 config，运行中的服务需重启加载（App 走 API 才是进程内热更新）。"""
    import subprocess
    subprocess.run(["systemctl", "restart", "bitdge"], check=True)
    time.sleep(5)
    out = urllib.request.urlopen("http://127.0.0.1:8020/api/watchlist", timeout=10).read().decode()
    import json
    d = json.loads(out)
    for k in d["kols"]:
        print(f"  {k['id']} @{k['handle']} {k.get('name') or k['alias']} {k['status']} "
              f"粉丝={k.get('followers')} 基线={k['n_tracked']}")
    return d


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    _boot()
    if cmd == "add":
        handle = sys.argv[2]
        alias = sys.argv[3] if len(sys.argv) > 3 else ""
        h = monitor._norm_handle(handle)
        e = monitor.admin_add_kol(h, name=alias or h)
        acc = next(a for a in monitor._CFG["twitter_accounts"]
                   if (a.get("screen_name") or "").lower() == (e.get("screen_name") or "").lower())
        # 立即探测补全资料 + 回填 feed（admin_add 本身不探测）
        try:
            p = TW.probe_account(e["screen_name"], monitor._CFG)
            acc["avatar"] = p.get("avatar") or ""
            acc["followers"] = p.get("followers") or 0
            if alias == "":
                acc["name"] = p.get("name") or e["screen_name"]
            monitor._persist_cfg_accounts()
            monitor.load_config()
        except Exception as ex:
            print("（探测失败，下轮采集自动补：", ex, "）")
        acc2 = next(a for a in monitor._CFG["twitter_accounts"]
                    if (a.get("screen_name") or "").lower() == e["screen_name"].lower())
        n = monitor._import_recent_tweets(acc2, 10)
        print(f"已添加 @{e['screen_name']}，回填 {n} 条，热更新后名单：")
        _verify()
    elif cmd == "del":
        key = sys.argv[2].lstrip("@")
        accounts = monitor._CFG.get("twitter_accounts") or []
        target = next((a for a in accounts
                       if a.get("id") == sys.argv[2]
                       or (a.get("screen_name") or "").lower() == key.lower()), None)
        if not target:
            print("未找到：", sys.argv[2])
            sys.exit(1)
        monitor.admin_remove_kol(target["screen_name"])
        print(f"已删除 @{target.get('screen_name')}（历史保留），热更新后名单：")
        _verify()
    elif cmd == "backfill":
        handle = sys.argv[2].lstrip("@")
        n = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 10
        acc = next((a for a in (monitor._CFG.get("twitter_accounts") or [])
                    if (a.get("screen_name") or "").lower() == handle.lower()), None)
        if not acc:
            print("未找到：", handle)
            sys.exit(1)
        print("回填", monitor._import_recent_tweets(acc, n), "条（feed 即时可见）")
    elif cmd == "list":
        for a in monitor._CFG.get("twitter_accounts") or []:
            st = (monitor._STATE.get("twitter") or {}).get(a.get("name") or "") or {}
            print(f"  {a.get('id')} @{a.get('screen_name')} {a.get('name')} "
                  f"enabled={a.get('enabled')} 基线={st.get('n_tracked', 0)}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
