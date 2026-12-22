# -*- coding: utf-8 -*-
"""名单后台管理（网页/App 只读后的管理员入口）。

用法（在 /opt/bitdge 下，root）：
  venv/bin/python server/kolctl.py add <url|@handle>     # 识别+回填+重启+验证
  venv/bin/python server/kolctl.py del <id|@handle>      # 删除+重启+验证（历史保留）
  venv/bin/python server/kolctl.py backfill <@handle> [N] # 回填最近 N 条（默认 10，不重启）
  venv/bin/python server/kolctl.py list                  # 当前名单

铁律：add/del 完自动重启 bitdge 并打印验证结果（变更即重启，2026-12-23 用户定）。
"""
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)

import monitor
import store


def _boot():
    monitor.load_config()
    monitor._ensure_ids()
    store.init(os.path.join(ROOT, "data", "bitdge.db"))


def _restart_and_verify():
    subprocess.run(["systemctl", "restart", "bitdge"], check=True)
    import time
    time.sleep(4)
    import urllib.request
    out = urllib.request.urlopen("http://127.0.0.1:8020/api/watchlist", timeout=10).read().decode()
    import json
    d = json.loads(out)
    for k in d["kols"]:
        print(f"  {k['id']} @{k['handle']} {k['alias']} {k['status']} 基线={k['n_tracked']}")
    return d


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    _boot()
    if cmd == "add":
        e = monitor.add_kol(sys.argv[2])
        print(f"已添加 @{e['screen_name']}（{e['name']}）并回填，重启验证：")
        _restart_and_verify()
    elif cmd == "del":
        key = sys.argv[2].lstrip("@")
        accounts = monitor._CFG.get("twitter_accounts") or []
        target = next((a for a in accounts
                       if a.get("id") == key
                       or (a.get("screen_name") or "").lower() == key.lower()), None)
        if not target:
            print("未找到：", key)
            sys.exit(1)
        monitor.remove_kol(target["id"])
        print(f"已删除 @{target.get('screen_name')}（历史保留），重启验证：")
        _restart_and_verify()
    elif cmd == "backfill":
        handle = sys.argv[2].lstrip("@")
        n = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3].isdigit() else 10
        acc = next((a for a in (monitor._CFG.get("twitter_accounts") or [])
                    if (a.get("screen_name") or "").lower() == handle.lower()), None)
        if not acc:
            print("未找到：", handle)
            sys.exit(1)
        print("回填", monitor._import_recent_tweets(acc, n), "条（重启服务后生效展示无需，feed 即时可见）")
    elif cmd == "list":
        for a in monitor._CFG.get("twitter_accounts") or []:
            st = (monitor._STATE.get("twitter") or {}).get(a.get("name") or "") or {}
            print(f"  {a.get('id')} @{a.get('screen_name')} {a.get('name')} "
                  f"enabled={a.get('enabled')} 基线={st.get('n_tracked', 0)}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
