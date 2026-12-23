package com.bitdge.app;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.HashSet;
import java.util.Set;

/**
 * Bitdge 安卓端：底部 4 Tab（动态流 / 监控 / 信号 / 我的）+ 开单详情页。
 * 名单管理仅在「我的 → 管理推特 KOL」（管理员口令解锁，WatchlistManageActivity）。
 * 数据：轮询服务端 REST（默认 30s，设置页可调），新告警发系统通知。
 * 主题：跟随系统（values / values-night 自动切换），我的页可强制明暗。
 */
public class MainActivity extends Activity {

    private static final long POLL_MS = 30000;

    private Theme t;
    private Widgets w;
    private ApiClient api;
    private Handler handler;
    private FrameLayout content;
    private LinearLayout tabbar;
    private int curTab = 0;
    private String feedFilter = "all";
    private String signalFilter = "all";   // all | unread | consensus | big | risk

    // 共享数据
    private JSONArray feedCards = new JSONArray();
    private JSONArray alertCards = new JSONArray();
    private JSONArray signalCards = new JSONArray();
    private JSONObject signalCounts = new JSONObject();
    private JSONObject watchlist = new JSONObject();
    private JSONObject aiInsight = new JSONObject();
    private int unread = 0;
    private boolean lastFetchOk = false;
    private Set<Integer> seenAlertIds = new HashSet<>();

    // 我的监控
    private String monitorTrader = "";
    private String monitorSeg = "pos";   // pos | fills
    private String monitorFillFilter = "all";   // all | open | close | liq
    private JSONObject perpData = null;
    private String perpFor = "";
    private boolean perpLoading = false;
    private boolean perpFailed = false;
    private final java.util.Map<String, JSONObject> perpCache = new java.util.HashMap<>();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        t = new Theme(this);
        w = new Widgets(this);
        api = new ApiClient(this);
        handler = new Handler(Looper.getMainLooper());
        Notify.init(this);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(t.c(R.color.bg_base));

        content = new FrameLayout(this);
        content.setLayoutParams(new LinearLayout.LayoutParams(-1, 0, 1f));
        root.addView(content);

        tabbar = new LinearLayout(this);
        tabbar.setOrientation(LinearLayout.HORIZONTAL);
        tabbar.setGravity(Gravity.CENTER);
        tabbar.setBackgroundColor(t.c(R.color.bg_card));
        tabbar.setPadding(0, (int) t.dp(8), 0, (int) t.dp(10));
        root.addView(tabbar, new LinearLayout.LayoutParams(-1, (int) t.dp(66)));

        setContentView(root);
        buildTabbar();
        showTab(0);
        refresh();
        handler.postDelayed(poller, POLL_MS);
    }

    // ---------------------------------------------------------------- 轮询

    private final Runnable poller = new Runnable() {
        @Override
        public void run() {
            refresh();
            handler.postDelayed(this, POLL_MS);
        }
    };

    private void refresh() {
        new Thread(() -> {
            JSONObject feed = api.feed("all", 100);
            JSONObject alerts = api.alerts(50);
            JSONObject sig = api.signals(80);
            JSONObject wl = api.watchlist();
            JSONObject ai = api.aiInsight();
            boolean notifyNew = false;
            if (alerts != null) {
                JSONArray arr = alerts.optJSONArray("alerts");
                for (int i = 0; arr != null && i < arr.length(); i++) {
                    JSONObject a = arr.optJSONObject(i);
                    if (a != null && a.optInt("unread", 0) == 1 && !seenAlertIds.contains(a.optInt("id"))) {
                        seenAlertIds.add(a.optInt("id"));
                        if (seenAlertIds.size() > 1) {  // 首次加载不算新告警
                            Notify.alert(MainActivity.this, a.optString("title"), a.optString("body"));
                            notifyNew = true;
                        }
                    }
                }
            }
            final boolean nn = notifyNew;
            runOnUiThread(() -> applyData(feed, alerts, sig, wl, ai, nn));
        }).start();
    }

    private void applyData(JSONObject feed, JSONObject alerts, JSONObject sig,
                           JSONObject wl, JSONObject ai, boolean notifyNew) {
        lastFetchOk = (feed != null);
        if (feed != null) feedCards = feed.optJSONArray("cards");
        if (alerts != null) {
            alertCards = alerts.optJSONArray("alerts");
            unread = alerts.optInt("unread", 0);
        }
        if (sig != null) {
            if (sig.optJSONArray("signals") != null) {
                signalCards = sig.optJSONArray("signals");
                signalCounts = sig.optJSONObject("counts") != null ? sig.optJSONObject("counts") : new JSONObject();
            } else if (sig.optJSONArray("alerts") != null) {  // 旧服务端回退
                signalCards = sig.optJSONArray("alerts");
                signalCounts = new JSONObject();
                unread = sig.optInt("unread", unread);
            }
        } else if (alerts != null) {
            signalCards = alertCards;
        }
        if (wl != null) watchlist = wl;
        if (ai != null) aiInsight = ai;
        showTab(curTab);  // 重建当前页
    }

    // ---------------------------------------------------------------- Tab

    private void buildTabbar() {
        tabbar.removeAllViews();
        String[][] tabs = {
                {"📡", "动态流", null},
                {"📊", "监控", null},
                {"✨", "信号", unread > 0 ? String.valueOf(unread) : null},
                {"⚙", "我的", null},
        };
        for (int i = 0; i < tabs.length; i++) {
            final int idx = i;
            LinearLayout tab = new LinearLayout(this);
            tab.setOrientation(LinearLayout.VERTICAL);
            tab.setGravity(Gravity.CENTER);
            tab.setLayoutParams(new LinearLayout.LayoutParams(0, -1, 1f));
            TextView ic = w.tv(tabs[i][0] + (tabs[i][2] != null ? " " + tabs[i][2] : ""), 20,
                    idx == curTab ? t.c(R.color.indigo) : t.c(R.color.text_dim), Typeface.NORMAL);
            ic.setGravity(Gravity.CENTER);
            TextView lb = w.tv(tabs[i][1], 12,
                    idx == curTab ? t.c(R.color.indigo) : t.c(R.color.text_dim),
                    idx == curTab ? Typeface.BOLD : Typeface.NORMAL);
            lb.setGravity(Gravity.CENTER);
            tab.addView(ic);
            tab.addView(lb);
            tab.setOnClickListener(v -> showTab(idx));
            tabbar.addView(tab);
        }
    }

    private void showTab(int idx) {
        curTab = idx;
        buildTabbar();
        content.removeAllViews();
        View page;
        switch (idx) {
            case 1: page = buildMonitorPage(); break;
            case 2: page = buildSignalsPage(); break;
            case 3: page = buildMePage(); break;
            default: page = buildFeedPage(); break;
        }
        content.addView(page, new FrameLayout.LayoutParams(-1, -1));
    }

    // ---------------------------------------------------------------- 屏1 动态流

    private View buildFeedPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        // 顶栏：极简，不放 LOGO / LIVE / 字标，只留铃铛
        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(6));
        top.addView(w.tv("", 1, t.c(R.color.text_primary), Typeface.NORMAL),
                new LinearLayout.LayoutParams(0, 1, 1f));
        top.addView(bellBtn());
        page.addView(top);

        // 筛选条：全部 / 推特 / 开单 / 明细 / 持仓
        LinearLayout filters = w.h();
        filters.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(4));
        String[] names = {"全部", "推特", "开单", "明细", "持仓"};
        String[] keys = {"all", "tweet", "trade", "fills", "pos"};
        for (int i = 0; i < names.length; i++) {
            final String k = keys[i];
            TextView chip = chip(names[i] + " " + countByFilter(k), k.equals(feedFilter));
            chip.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f);
            chip.setPadding((int) t.dp(11), (int) t.dp(6), (int) t.dp(11), (int) t.dp(6));
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-2, -2);
            clp.setMargins(0, 0, (int) t.dp(6), 0);
            chip.setLayoutParams(clp);
            chip.setOnClickListener(v -> { feedFilter = k; showTab(0); });
            filters.addView(chip);
        }
        page.addView(filters);

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), (int) t.dp(10), (int) t.dp(14), (int) t.dp(20));

        Cards cards = new Cards(this);
        int shown = 0;
        if ("pos".equals(feedFilter)) {
            JSONArray traders = watchlist.optJSONArray("traders");
            for (int i = 0; traders != null && i < traders.length(); i++) {
                JSONObject tr = traders.optJSONObject(i);
                if (tr == null) continue;
                final String tn = tr.optString("name", "");
                JSONArray ps = tr.optJSONArray("positions");
                if (ps != null && ps.length() > 0) {
                    TextView snap = w.tv("\uD83D\uDCC5 \u6301\u4ed3\u5feb\u7167 " +
                            Theme.fmtTime(tr.optLong("last_scan", 0)) + " \u00b7 " + tn,
                            11.5f, t.c(R.color.text_dim), Typeface.BOLD);
                    LinearLayout.LayoutParams snapLp = new LinearLayout.LayoutParams(-1, -2);
                    snapLp.setMargins(0, (int) t.dp(4), 0, (int) t.dp(6));
                    snap.setLayoutParams(snapLp);
                    body.addView(snap);
                }
                for (int j = 0; ps != null && j < ps.length(); j++) {
                    JSONObject p = ps.optJSONObject(j);
                    if (p == null) continue;
                    body.addView(cards.positionCard(p, tn, obj -> openMonitorFor(tn)));
                    shown++;
                }
            }
        } else {
            for (int i = 0; i < feedCards.length(); i++) {
                JSONObject c = feedCards.optJSONObject(i);
                if (c == null || !matchFilter(c)) continue;
                String cardKind = c.optString("card");
                View card;
                if ("tweet".equals(cardKind)) card = cards.tweetCard(c);
                else if ("trade".equals(cardKind)) {
                    if ("fill".equals(c.optString("action", ""))) card = cards.fillCard(c, this::openTradeDetail);
                    else card = cards.tradeCard(c, this::openTradeDetail);
                } else continue;
                body.addView(card);
                shown++;
            }
        }
        TextView footNote = w.tv("\u65f6\u95f4\u5747\u4e3a\u5317\u4eac\u65f6\u95f4 UTC+8\uff1b\u63a8\u6587\u4e3a\u539f\u6587\u53d1\u5e03\u65f6\u95f4\uff0c\u5f00\u5355 / \u6210\u4ea4\u53d6 Hyperliquid \u65f6\u95f4",
                11, t.c(R.color.text_dim), Typeface.NORMAL);
        footNote.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams fnLp = new LinearLayout.LayoutParams(-1, -2);
        fnLp.setMargins(0, (int) t.dp(10), 0, 0);
        footNote.setLayoutParams(fnLp);
        body.addView(footNote);
        if (shown == 0) {
            String msg;
            if (!lastFetchOk) msg = "连接 " + api.getBase() + " 失败，请检查网络或 API 地址";
            else if ("pos".equals(feedFilter)) msg = "暂无持仓 — 监控交易员当前为空仓";
            else if (feedCards.length() == 0) msg = "暂无动态 — 监控运行正常，交易员开单或 KOL 发推后自动出现";
            else msg = "该筛选下暂无动态";
            TextView empty = w.tv(msg, 14, t.c(R.color.text_dim), Typeface.NORMAL);
            empty.setGravity(Gravity.CENTER);
            body.addView(empty, new LinearLayout.LayoutParams(-1, (int) t.dp(120)));
        }
        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
    }

    private void openMonitorFor(String trader) {
        if (trader != null && !trader.isEmpty()) monitorTrader = trader;
        monitorSeg = "pos";
        showTab(1);
    }

    private void openTradeDetail(JSONObject card) {
        TradeDetailActivity.card = card;
        TradeDetailActivity.aiHeadline = aiInsight.optString("headline", "");
        startActivity(new android.content.Intent(this, TradeDetailActivity.class));
    }

    private TextView chip(String text, boolean on) {
        TextView c = w.tv(text, 13, on ? t.c(R.color.white) : t.c(R.color.text_secondary),
                Typeface.BOLD);
        c.setBackground(on ? t.brandGrad()
                : t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 99f, 1f));
        c.setPadding((int) t.dp(14), (int) t.dp(6), (int) t.dp(14), (int) t.dp(6));
        return c;
    }

    private int countByFilter(String f) {
        if ("pos".equals(f)) {
            int n = 0;
            JSONArray traders = watchlist.optJSONArray("traders");
            for (int i = 0; traders != null && i < traders.length(); i++) {
                JSONObject tr = traders.optJSONObject(i);
                JSONArray ps = tr != null ? tr.optJSONArray("positions") : null;
                if (ps != null) n += ps.length();
            }
            return n;
        }
        int n = 0;
        for (int i = 0; i < feedCards.length(); i++) {
            JSONObject c = feedCards.optJSONObject(i);
            if (c != null && matchFilter(c, f)) n++;
        }
        return n;
    }

    private boolean matchFilter(JSONObject c) { return matchFilter(c, feedFilter); }

    private boolean matchFilter(JSONObject c, String f) {
        String card = c.optString("card");
        String act = c.optString("action", "");
        switch (f) {
            case "tweet": return "tweet".equals(card);
            case "trade": return "trade".equals(card) && !"fill".equals(act);
            case "fills": return "trade".equals(card) && "fill".equals(act);
            case "pos": return false;
            case "high": return "alert".equals(card) || c.optJSONArray("coins") != null && c.optJSONArray("coins").length() > 0;
            default: return "tweet".equals(card) || "trade".equals(card);
        }
    }

    // ---------------------------------------------------------------- 屏2 监控（名单只读）

    /** 铃铛按钮：未读角标，点击进信号页。 */
    private View bellBtn() {
        TextView bell = w.tv(unread > 0 ? "\uD83D\uDD14 " + unread : "\uD83D\uDD14", 19,
                t.c(R.color.text_secondary), Typeface.NORMAL);
        bell.setOnClickListener(v -> showTab(2));
        return bell;
    }

    // ---------------------------------------------------------------- 屏2 我的监控（KOL 合约持仓 + 交易明细）

    private View buildMonitorPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        top.addView(w.tv("监控", 19, t.c(R.color.text_primary), Typeface.BOLD));
        page.addView(top);

        // 盘面级概览：跨交易员合计（监控概况条数据源）
        JSONArray traders = watchlist.optJSONArray("traders");
        int nEnabled = watchlist.optInt("n_enabled_traders",
                traders != null ? traders.length() : 0);
        int totalPos = 0;
        double uplAll = 0;
        for (int i = 0; traders != null && i < traders.length(); i++) {
            JSONObject x = traders.optJSONObject(i);
            JSONArray ps = x != null ? x.optJSONArray("positions") : null;
            for (int j = 0; ps != null && j < ps.length(); j++) {
                JSONObject p = ps.optJSONObject(j);
                if (p == null) continue;
                totalPos++;
                uplAll += p.optDouble("upl", 0);
            }
        }
        // 今日成交（已缓存明细的交易员合计；明细未加载则不显示该段）
        long nowMs = System.currentTimeMillis();
        long dayStartMs = nowMs - ((nowMs + 8L * 3600_000L) % 86_400_000L);
        int todayFills = 0;
        for (JSONObject pd : perpCache.values()) {
            JSONArray fs = pd != null ? pd.optJSONArray("fills") : null;
            for (int i = 0; fs != null && i < fs.length(); i++) {
                JSONObject f = fs.optJSONObject(i);
                if (f != null && f.optDouble("time", 0) >= dayStartMs) todayFills++;
            }
        }

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(20));
        String sub = "监控中 " + nEnabled + " 位交易员 · " + totalPos + " 个持仓";
        if (todayFills > 0) sub += " · 今日 " + todayFills + " 笔成交";
        body.addView(w.pageHeader("监控", sub));

        // 监控概况条（v1.11，靛蓝底条，一眼判断监控盘面）
        LinearLayout ov = w.h();
        ov.setGravity(Gravity.CENTER_VERTICAL);
        ov.setBackground(t.roundedStroke(t.c(R.color.indigo_bg), t.c(R.color.indigo), 10f, 1f));
        ov.setPadding((int) t.dp(11), (int) t.dp(8), (int) t.dp(11), (int) t.dp(8));
        LinearLayout.LayoutParams ovlp = new LinearLayout.LayoutParams(-1, -2);
        ovlp.setMargins(0, (int) t.dp(10), 0, 0);
        ov.setLayoutParams(ovlp);
        ov.addView(w.tv("监控中 " + nEnabled + " 位交易员 · " + totalPos + " 个持仓 · 未实现盈亏 ",
                12, t.c(R.color.text_secondary), Typeface.NORMAL));
        ov.addView(w.tv(Theme.fmtPnl(uplAll), 12.5f,
                uplAll >= 0 ? t.c(R.color.up) : t.c(R.color.down), Typeface.BOLD));
        body.addView(ov);

        JSONObject trader = null;
        if (traders != null && traders.length() > 0) {
            for (int i = 0; i < traders.length(); i++) {
                JSONObject x = traders.optJSONObject(i);
                if (x != null && x.optString("name", "").equals(monitorTrader)) { trader = x; break; }
            }
            if (trader == null) {
                trader = traders.optJSONObject(0);
                monitorTrader = trader != null ? trader.optString("name", "") : "";
            }
        }
        if (traders != null && traders.length() > 0) {
            LinearLayout pills = w.h();
            LinearLayout.LayoutParams plp = new LinearLayout.LayoutParams(-1, -2);
            plp.setMargins(0, (int) t.dp(12), 0, 0);
            pills.setLayoutParams(plp);
            for (int i = 0; i < traders.length(); i++) {
                JSONObject x = traders.optJSONObject(i);
                if (x == null) continue;
                final String tn = x.optString("name", "");
                boolean on = tn.equals(monitorTrader);
                LinearLayout tp = new LinearLayout(this);
                tp.setOrientation(LinearLayout.VERTICAL);
                tp.setBackground(t.roundedStroke(on ? t.c(R.color.indigo_bg) : t.c(R.color.bg_elev),
                        on ? t.c(R.color.indigo) : t.c(R.color.border), 10f, 1f));
                tp.setPadding((int) t.dp(10), (int) t.dp(8), (int) t.dp(10), (int) t.dp(8));
                LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(0, -2, 1f);
                if (i > 0) tlp.setMargins((int) t.dp(8), 0, 0, 0);
                tp.setLayoutParams(tlp);
                TextView n = w.tv(tn, 13, t.c(R.color.text_primary), Typeface.BOLD);
                n.setSingleLine(true);
                n.setEllipsize(android.text.TextUtils.TruncateAt.END);
                tp.addView(n);
                TextView psub = w.tv(Theme.shortAddr(x.optString("address", "")) + " · "
                        + x.optInt("n_positions", 0) + " 仓", 11.5f, t.c(R.color.text_dim), Typeface.NORMAL);
                psub.setSingleLine(true);
                psub.setEllipsize(android.text.TextUtils.TruncateAt.END);
                tp.addView(psub);
                tp.setOnClickListener(v -> {
                    if (!tn.equals(monitorTrader)) { monitorTrader = tn; monitorSeg = "pos"; }
                    showTab(1);
                });
                pills.addView(tp);
            }
            body.addView(pills);
        }

        if (trader == null) {
            body.addView(emptyText("暂无监控交易员"));
            sv.addView(body);
            page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
            return page;
        }

        final String tname = trader.optString("name", "");
        JSONArray positions = trader.optJSONArray("positions");
        int nPos = positions != null ? positions.length() : 0;
        double uplSum = 0, marginSum = 0;
        for (int i = 0; i < nPos; i++) {
            JSONObject p = positions.optJSONObject(i);
            if (p == null) continue;
            uplSum += p.optDouble("upl", 0);
            double lv = p.optDouble("lever", 0);
            if (lv > 0) marginSum += p.optDouble("position_value", 0) / lv;
        }
        ensurePerp(tname);   // 持仓页也预载明细（4 摘要的可用保证金取精确值）
        boolean perpReady = perpData != null && tname.equals(perpFor);
        double avail = perpReady ? perpData.optDouble("available", Double.NaN)
                : (trader.optDouble("equity", 0) > 0
                        ? trader.optDouble("equity", 0) - marginSum : Double.NaN);

        // 4 项摘要（v1.11：+可用保证金）
        LinearLayout sum = w.h();
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-1, -2);
        slp.setMargins(0, (int) t.dp(10), 0, (int) t.dp(4));
        sum.setLayoutParams(slp);
        sum.addView(statBox("账户权益", "$" + Theme.fmtUsd(trader.optDouble("equity", 0)), t.c(R.color.text_primary), true));
        sum.addView(statBox("持仓价值", "$" + Theme.fmtUsd(trader.optDouble("notional", 0)), t.c(R.color.text_primary), false));
        sum.addView(statBox("未实现盈亏", Theme.fmtPnl(uplSum), uplSum >= 0 ? t.c(R.color.up) : t.c(R.color.down), false));
        sum.addView(statBox("可用保证金", Double.isNaN(avail) ? "—" : "$" + Theme.fmtUsd(avail),
                t.c(R.color.text_primary), false));
        body.addView(sum);

        // 两段切换：持仓 / 交易明细
        boolean havePerp = perpData != null && tname.equals(perpFor);
        JSONArray cachedFills = havePerp ? perpData.optJSONArray("fills") : null;
        LinearLayout seg = w.h();
        seg.setBackground(t.rounded(t.c(R.color.bg_elev), 10f));
        seg.setPadding((int) t.dp(4), (int) t.dp(4), (int) t.dp(4), (int) t.dp(4));
        LinearLayout.LayoutParams sgl = new LinearLayout.LayoutParams(-1, -2);
        sgl.setMargins(0, (int) t.dp(8), 0, (int) t.dp(10));
        seg.setLayoutParams(sgl);
        seg.addView(segTab("持仓 " + nPos, "pos".equals(monitorSeg), () -> { monitorSeg = "pos"; showTab(1); }));
        // 优先显示服务端 fills_total（窗口内总笔数），明细列表本身最多 30 条
        int fillsTotal = havePerp ? perpData.optInt("fills_total", cachedFills != null ? cachedFills.length() : 0)
                : 0;
        seg.addView(segTab("交易明细 " + fillsTotal,
                "fills".equals(monitorSeg), () -> { monitorSeg = "fills"; showTab(1); }));
        body.addView(seg);

        Cards cards = new Cards(this);
        if ("pos".equals(monitorSeg)) {
            if (nPos == 0) body.addView(emptyText("暂无持仓"));
            for (int i = 0; i < nPos; i++) {
                JSONObject p = positions.optJSONObject(i);
                if (p != null) body.addView(cards.positionCard(p, tname, obj -> openTradeDetail(obj)));
            }
        } else {
            ensurePerp(tname);
            boolean ready = perpData != null && tname.equals(perpFor);
            JSONArray fills = ready ? perpData.optJSONArray("fills") : null;
            if (fills == null || fills.length() == 0) {
                if (perpFailed) {
                    TextView err = emptyText("交易明细加载失败，点击重试");
                    err.setOnClickListener(v -> { perpCache.remove(tname); ensurePerp(tname); showTab(1); });
                    body.addView(err);
                } else {
                    body.addView(emptyText(ready ? "暂无成交" : "正在加载交易明细…"));
                }
            } else {
                // 动作筛选 chips（v1.11）：全部 / 开仓·加仓 / 减仓·平仓 / 强平
                body.addView(fillFilterChips(fills));
                // ⚡ 高频：同一币种 1 小时内 ≥ 3 笔
                java.util.Set<String> hotSyms = new java.util.HashSet<>();
                long[] tsArr = new long[fills.length()];
                String[] symArr = new String[fills.length()];
                for (int i = 0; i < fills.length(); i++) {
                    JSONObject ff = fills.optJSONObject(i);
                    tsArr[i] = ff != null ? (long) ff.optDouble("time", 0) : 0;
                    symArr[i] = ff != null ? ff.optString("symbol", "") : "";
                }
                for (int i = 0; i < fills.length(); i++) {
                    if (symArr[i].isEmpty()) continue;
                    int cnt = 0;
                    for (int j = 0; j < fills.length(); j++) {
                        if (symArr[i].equals(symArr[j]) && Math.abs(tsArr[j] - tsArr[i]) <= 3600000L) cnt++;
                    }
                    if (cnt >= 3) hotSyms.add(symArr[i]);
                }
                String addrShort = Theme.shortAddr(trader.optString("address", ""));
                int shown = 0;
                for (int i = 0; i < fills.length(); i++) {
                    JSONObject f = fills.optJSONObject(i);
                    if (f == null) continue;
                    if (!"all".equals(monitorFillFilter) && !monitorFillFilter.equals(fillGroup(f))) continue;
                    body.addView(fillRow(f, addrShort, hotSyms));
                    shown++;
                }
                if (shown == 0) body.addView(emptyText("该筛选下暂无成交"));
            }
        }

        LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(-1, -2);
        hlp.setMargins(0, (int) t.dp(12), 0, 0);
        LinearLayout hint = w.aiBar("持仓为 clearinghouseState 实时快照，明细取 userFills / 币安 bapi 逐笔成交；ROE = uPnL ÷ 保证金，红涨绿跌。");
        hint.setLayoutParams(hlp);
        body.addView(hint);

        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
    }

    private void ensurePerp(String name) {
        if (name == null || name.isEmpty()) return;
        JSONObject cached = perpCache.get(name);
        if (cached != null) { perpData = cached; perpFor = name; perpLoading = false; perpFailed = false; return; }
        if (perpLoading && name.equals(perpFor)) return;
        perpFor = name;
        perpLoading = true;
        perpFailed = false;
        new Thread(() -> {
            JSONObject pd = api.perp(name);
            runOnUiThread(() -> {
                perpLoading = false;
                if (pd != null && name.equals(perpFor)) {
                    perpData = pd;
                    perpCache.put(name, pd);
                    perpFailed = false;
                } else if (name.equals(perpFor)) {
                    perpFailed = true;   // 加载失败：界面显示重试，不再永远"正在加载"
                }
                if (curTab == 1) showTab(1);
            });
        }).start();
    }

    private TextView emptyText(String s) {
        TextView v = w.tv(s, 13.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        v.setGravity(Gravity.CENTER);
        v.setPadding(0, (int) t.dp(40), 0, (int) t.dp(40));
        return v;
    }

    private View statBox(String k, String v, int color, boolean first) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 10f, 1f));
        box.setPadding((int) t.dp(9), (int) t.dp(8), (int) t.dp(9), (int) t.dp(8));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, -2, 1f);
        if (!first) lp.setMargins((int) t.dp(6), 0, 0, 0);
        box.setLayoutParams(lp);
        box.addView(w.tv(k, 11.5f, t.c(R.color.text_dim), Typeface.NORMAL));
        TextView val = w.tv(v, 13.5f, color, Typeface.BOLD);
        val.setSingleLine(true);
        box.addView(val);
        return box;
    }

    private TextView segTab(String label, boolean on, Runnable onClick) {
        TextView v = w.tv(label, 13, on ? t.c(R.color.text_primary) : t.c(R.color.text_dim),
                Typeface.BOLD);
        v.setGravity(Gravity.CENTER);
        v.setPadding(0, (int) t.dp(7), 0, (int) t.dp(7));
        v.setBackground(on ? t.rounded(t.c(R.color.bg_card), 7f) : null);
        v.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1f));
        v.setOnClickListener(x -> onClick.run());
        return v;
    }

    private View fillRow(JSONObject f, String addrShort, java.util.Set<String> hotSyms) {
        if (f == null) return new View(this);
        LinearLayout row = w.h();
        row.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 11f, 1f));
        int pad = (int) t.dp(10);
        row.setPadding(pad, pad, pad, pad);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, 0, 0, (int) t.dp(8));
        row.setLayoutParams(rlp);

        String dir = f.optString("dir", "");
        boolean buy = "buy".equals(f.optString("side", ""));
        boolean isLong = dir.contains("Long") || (!dir.contains("Short") && buy);
        String act = dir.contains("Liquidat") ? "强平" : dir.contains("Open") ? "开仓"
                : dir.contains("Close") ? "平仓" : dir.contains(">") ? "反手" : "成交";
        String sym = f.optString("symbol", "");
        TextView ic = w.tv(sym.isEmpty() ? "?" : sym.substring(0, 1), 15,
                isLong ? t.c(R.color.up) : t.c(R.color.down), Typeface.BOLD);
        ic.setGravity(Gravity.CENTER);
        ic.setBackground(t.rounded(isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg), 9f));
        row.addView(ic, (int) t.dp(34), (int) t.dp(34));

        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(0, -2, 1f);
        clp.setMargins((int) t.dp(10), 0, (int) t.dp(6), 0);
        c.setLayoutParams(clp);
        LinearLayout tl = w.h();
        tl.addView(w.tv(sym, 13.5f, t.c(R.color.text_primary), Typeface.BOLD));
        if (f.optDouble("notional", 0) > 100000) {
            TextView big = w.tv("\uD83D\uDD25", 11, t.c(R.color.up), Typeface.BOLD);
            LinearLayout.LayoutParams bigLp = new LinearLayout.LayoutParams(-2, -2);
            bigLp.setMargins((int) t.dp(5), 0, 0, 0);
            big.setLayoutParams(bigLp);
            tl.addView(big);
        }
        if (hotSyms != null && hotSyms.contains(sym)) {
            TextView hot = w.tv("\u26A1", 11, t.c(R.color.amber), Typeface.BOLD);
            LinearLayout.LayoutParams hotLp = new LinearLayout.LayoutParams(-2, -2);
            hotLp.setMargins((int) t.dp(3), 0, 0, 0);
            hot.setLayoutParams(hotLp);
            tl.addView(hot);
        }
        TextView badge = w.tv((isLong ? "多 " : "空 ") + act, 11,
                isLong ? t.c(R.color.up) : t.c(R.color.down), Typeface.BOLD);
        badge.setBackground(t.roundedStroke(isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                isLong ? t.c(R.color.up) : t.c(R.color.down), 6f, 1f));
        badge.setPadding((int) t.dp(6), (int) t.dp(2), (int) t.dp(6), (int) t.dp(2));
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-2, -2);
        blp.setMargins((int) t.dp(6), 0, 0, 0);
        badge.setLayoutParams(blp);
        tl.addView(badge);
        c.addView(tl);

        double pnl = f.optDouble("closed_pnl", 0);
        String realized = Math.abs(pnl) < 1e-9 ? "—" : Theme.fmtPnl(pnl);
        String sub = Theme.fmtTime((long) (f.optDouble("time", 0) / 1000)) + " · $"
                + Theme.fmtPrice(f.optDouble("px", 0)) + " × " + String.format("%.4g", f.optDouble("sz", 0))
                + " · 已实现 " + realized;
        if (addrShort != null && !addrShort.isEmpty()) sub += " \u00b7 " + addrShort;
        c.addView(w.tv(sub, 11.5f, t.c(R.color.text_dim), Typeface.NORMAL));
        row.addView(c);

        row.addView(w.tv("$" + Theme.fmtUsd(f.optDouble("notional", 0)), 13,
                t.c(R.color.text_primary), Typeface.BOLD));
        return row;
    }

    /** 成交分组（v1.11 明细筛选）：强平 / 平仓类 / 开仓类 / 其他（只进"全部"）。 */
    private String fillGroup(JSONObject f) {
        String dir = f.optString("dir", "");
        if (dir.contains("Liquidat")) return "liq";
        if (dir.contains("Close")) return "close";
        if (dir.contains("Open") || dir.contains(">")) return "open";
        return "other";
    }

    private View fillFilterChips(JSONArray fills) {
        int nOpen = 0, nClose = 0, nLiq = 0;
        for (int i = 0; i < fills.length(); i++) {
            JSONObject f = fills.optJSONObject(i);
            if (f == null) continue;
            String g = fillGroup(f);
            if ("open".equals(g)) nOpen++;
            else if ("close".equals(g)) nClose++;
            else if ("liq".equals(g)) nLiq++;
        }
        LinearLayout row = w.h();
        String[][] defs = {{"全部 " + fills.length(), "all"}, {"开仓·加仓 " + nOpen, "open"},
                {"减仓·平仓 " + nClose, "close"}, {"强平 " + nLiq, "liq"}};
        for (int i = 0; i < defs.length; i++) {
            final String k = defs[i][1];
            TextView c = chip(defs[i][0], k.equals(monitorFillFilter));
            c.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
            c.setPadding((int) t.dp(10), (int) t.dp(5), (int) t.dp(10), (int) t.dp(5));
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-2, -2);
            if (i > 0) clp.setMargins((int) t.dp(6), 0, 0, 0);
            c.setLayoutParams(clp);
            c.setOnClickListener(v -> { monitorFillFilter = k; showTab(1); });
            row.addView(c);
        }
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, 0, 0, (int) t.dp(8));
        row.setLayoutParams(rlp);
        return row;
    }

    // ---------------------------------------------------------------- 屏3 信号（替代原「告警中心」）

    private View buildSignalsPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        top.addView(w.tv("信号", 19, t.c(R.color.text_primary), Typeface.BOLD));
        TextView readAll = w.tv("全部已读", 12, t.c(R.color.indigo), Typeface.BOLD);
        readAll.setGravity(Gravity.RIGHT);
        readAll.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1f));
        readAll.setOnClickListener(v -> markAllRead());
        top.addView(readAll);
        page.addView(top);

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(20));
        body.addView(w.pageHeader("信号", "多源合并 · 只留值得现在看的事"));

        int total = signalCounts.optInt("total", signalCards.length());
        int high = signalCounts.optInt("high", 0);
        int un = signalCounts.optInt("unread", unread);
        if (signalCards.length() > 0) {
            LinearLayout hero = w.h();
            hero.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 12f, 1f));
            hero.setPadding((int) t.dp(12), (int) t.dp(9), (int) t.dp(12), (int) t.dp(9));
            LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(-1, -2);
            hlp.setMargins(0, (int) t.dp(10), 0, (int) t.dp(10));
            hero.setLayoutParams(hlp);
            hero.addView(w.tv("今日 " + total + " 条信号 · " + high + " 条高优先", 12.5f,
                    t.c(R.color.text_secondary), Typeface.NORMAL));
            TextView right = w.tv(un > 0 ? un + " 未读" : "全部已读", 12, t.c(R.color.indigo), Typeface.BOLD);
            right.setLayoutParams(new LinearLayout.LayoutParams(-2, -2, 1f));
            right.setGravity(Gravity.RIGHT);
            hero.addView(right);
            body.addView(hero);
        }

        // 筛选 chips（v1.11）：全部 / 未读 / 共识提及 / 大额开仓 / 风险预警（带条数）
        int nAll = 0, nU = 0, nCon = 0, nBig = 0, nRk = 0;
        for (int i = 0; i < signalCards.length(); i++) {
            JSONObject s = signalCards.optJSONObject(i);
            if (s == null) continue;
            String ty = signalTypeOf(s);
            if (ty.isEmpty()) continue;
            nAll++;
            if (s.optInt("unread", 0) == 1) nU++;
            if ("consensus".equals(ty)) nCon++;
            else if ("big".equals(ty)) nBig++;
            else if ("risk".equals(ty)) nRk++;
        }
        LinearLayout chips = w.h();
        LinearLayout.LayoutParams chlp = new LinearLayout.LayoutParams(-1, -2);
        chlp.setMargins(0, signalCards.length() > 0 ? 0 : (int) t.dp(10), 0, (int) t.dp(10));
        chips.setLayoutParams(chlp);
        String[][] defs = {{"全部 " + nAll, "all"}, {"未读 " + nU, "unread"},
                {"共识提及 " + nCon, "consensus"}, {"大额开仓 " + nBig, "big"}, {"风险预警 " + nRk, "risk"}};
        for (int i = 0; i < defs.length; i++) {
            final String k = defs[i][1];
            TextView c = chip(defs[i][0], k.equals(signalFilter));
            c.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
            c.setPadding((int) t.dp(10), (int) t.dp(5), (int) t.dp(10), (int) t.dp(5));
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-2, -2);
            if (i > 0) clp.setMargins((int) t.dp(6), 0, 0, 0);
            c.setLayoutParams(clp);
            c.setOnClickListener(v -> { signalFilter = k; showTab(2); });
            chips.addView(c);
        }
        body.addView(chips);

        int shown = 0;
        for (int i = 0; i < signalCards.length(); i++) {
            JSONObject sg = signalCards.optJSONObject(i);
            if (sg == null || !matchSignalFilter(sg)) continue;
            View v = signalItem(sg);
            if (v != null) { body.addView(v); shown++; }
        }
        if (shown == 0) {
            String msg = signalCards.length() == 0 ? "暂无信号"
                    : !"all".equals(signalFilter) ? "该筛选下暂无信号" : "暂无信号";
            TextView empty = w.tv(msg, 14, t.c(R.color.text_dim), Typeface.NORMAL);
            empty.setGravity(Gravity.CENTER);
            body.addView(empty, new LinearLayout.LayoutParams(-1, (int) t.dp(90)));
        }

        // 触发规则说明（v1.11，固定文案）
        TextView rule = w.tv("触发规则：大额开仓 ≥ $100K；距强平 < 10% 或 ROE < -50%；1 小时内 ≥ 2 位 KOL 提及同一币种。同类型同币种 1 小时只留 1 条（合并计数，证据里标「近 1 小时同类合并 N 条」）；点开卡片或动作即自动已读。",
                11.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        rule.setLineSpacing(0, 1.65f);
        rule.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 10f, 1f));
        rule.setPadding((int) t.dp(10), (int) t.dp(8), (int) t.dp(10), (int) t.dp(8));
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, (int) t.dp(2), 0, (int) t.dp(10));
        rule.setLayoutParams(rlp);
        body.addView(rule);
        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
    }

    /** 信号类型归一（兼容旧服务端 category 映射；big_open→big）；空 = 不进信号（如平仓）。 */
    private String signalTypeOf(JSONObject s) {
        String type = s.optString("type", "");
        if (type.isEmpty()) {
            String cat = s.optString("category", "");
            if ("repeat_mention".equals(cat)) type = "consensus";
            else if ("liquidation".equals(cat)) type = "risk";
            else if ("big_open".equals(cat)) type = "big";
        }
        if ("big_open".equals(type)) type = "big";
        return type;
    }

    private boolean matchSignalFilter(JSONObject s) {
        String type = signalTypeOf(s);
        if (type.isEmpty()) return false;
        switch (signalFilter) {
            case "unread": return s.optInt("unread", 0) == 1;
            case "consensus": return "consensus".equals(type);
            case "big": return "big".equals(type);
            case "risk": return "risk".equals(type);
            default: return true;
        }
    }

    /** 信号卡：类型标签 + 优先级 → 结论 → 证据 → 怎么看 → 时间 + 动作。 */
    private View signalItem(JSONObject s) {
        String type = s.optString("type", "");
        if (type.isEmpty()) {  // 旧服务端告警回退：按 category 映射
            String cat = s.optString("category", "");
            if ("repeat_mention".equals(cat)) type = "consensus";
            else if ("liquidation".equals(cat)) type = "risk";
            else if ("big_open".equals(cat)) type = "big_open";
            else return null;  // 平仓等不进入信号
        }
        String typeLabel;
        int fg, bg;
        if ("consensus".equals(type)) {
            typeLabel = "共识提及"; fg = t.c(R.color.sky); bg = t.c(R.color.sky_bg);
        } else if ("risk".equals(type)) {
            typeLabel = "风险预警"; fg = t.c(R.color.amber); bg = t.c(R.color.amber_bg);
        } else {
            typeLabel = "大额开仓"; fg = t.c(R.color.up); bg = t.c(R.color.up_bg);
        }
        String priority = s.optString("priority", "risk".equals(type) ? "需留意" : "高优先");
        final String ftype = type;

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 14f, 1f));
        int pad = (int) t.dp(12);
        card.setPadding(pad, pad, pad, pad);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-1, -2);
        clp.setMargins(0, 0, 0, (int) t.dp(10));
        card.setLayoutParams(clp);

        // 时效（与 /api/signals 的 age_min/stale 对齐）：>60 分钟 = 已过期，整卡降透明度
        long ageMin = s.has("age_min") && !s.isNull("age_min") ? s.optLong("age_min")
                : (s.optLong("ts", 0) > 0 ? (System.currentTimeMillis() / 1000 - s.optLong("ts", 0)) / 60 : -1);
        boolean stale = s.has("stale") ? s.optBoolean("stale", false) : (ageMin > 60);
        if (stale) card.setAlpha(0.62f);

        LinearLayout sh = w.h();
        TextView tag = w.tv(typeLabel, 11, fg, Typeface.BOLD);
        tag.setBackground(t.rounded(bg, 5f));
        tag.setPadding((int) t.dp(7), (int) t.dp(2), (int) t.dp(7), (int) t.dp(2));
        sh.addView(tag);
        TextView prio = w.tv(priority, 11, t.c(R.color.text_secondary), Typeface.BOLD);
        prio.setBackground(t.rounded(t.c(R.color.bg_elev), 99f));
        prio.setPadding((int) t.dp(8), (int) t.dp(2), (int) t.dp(8), (int) t.dp(2));
        LinearLayout.LayoutParams plp = new LinearLayout.LayoutParams(-2, -2);
        plp.setMargins((int) t.dp(7), 0, 0, 0);
        prio.setLayoutParams(plp);
        sh.addView(prio);
        if (stale) {
            TextView exp = w.tv("已过期", 10.5f, t.c(R.color.text_dim), Typeface.BOLD);
            exp.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 99f, 1f));
            exp.setPadding((int) t.dp(7), (int) t.dp(2), (int) t.dp(7), (int) t.dp(2));
            LinearLayout.LayoutParams elp = new LinearLayout.LayoutParams(-2, -2);
            elp.setMargins((int) t.dp(7), 0, 0, 0);
            exp.setLayoutParams(elp);
            sh.addView(exp);
        }
        if (s.optInt("unread", 0) == 1) {
            View dot = new View(this);
            dot.setBackground(t.rounded(t.c(R.color.up), 99f));
            LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams((int) t.dp(7), (int) t.dp(7));
            dlp.setMargins((int) t.dp(6), 0, 0, 0);
            dot.setLayoutParams(dlp);
            sh.addView(dot);
        }
        card.addView(sh);

        TextView title = w.tv(s.optString("title", ""), 15, t.c(R.color.text_primary), Typeface.BOLD);
        title.setLineSpacing(0, 1.4f);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-1, -2);
        tlp.setMargins(0, (int) t.dp(8), 0, 0);
        title.setLayoutParams(tlp);
        card.addView(title);

        JSONArray ev = s.optJSONArray("evidence");
        if (ev != null && ev.length() > 0) {
            for (int i = 0; i < ev.length(); i++) {
                String line = ev.optString(i, "");
                if (line.isEmpty()) continue;
                LinearLayout row = w.h();
                LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
                rlp.setMargins(0, (int) t.dp(5), 0, 0);
                row.setLayoutParams(rlp);
                View dot = new View(this);
                dot.setBackground(t.rounded(t.c(R.color.text_dim), 99f));
                LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams((int) t.dp(5), (int) t.dp(5));
                dlp.setMargins(0, (int) t.dp(6), (int) t.dp(7), 0);
                dot.setLayoutParams(dlp);
                row.addView(dot);
                TextView lineTv = w.tv(line, 12.5f, t.c(R.color.text_secondary), Typeface.NORMAL);
                lineTv.setLineSpacing(0, 1.45f);
                row.addView(lineTv, new LinearLayout.LayoutParams(0, -2, 1f));
                card.addView(row);
            }
        } else {
            String body = s.optString("body", "");
            if (!body.isEmpty()) {
                TextView m = w.tv(body, 12.5f, t.c(R.color.text_secondary), Typeface.NORMAL);
                m.setLineSpacing(0, 1.45f);
                LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(-1, -2);
                mlp.setMargins(0, (int) t.dp(6), 0, 0);
                m.setLayoutParams(mlp);
                card.addView(m);
            }
        }

        String why = s.optString("why", "risk".equals(ftype)
                ? "接近强平，留意被动平仓带来的短时波动。"
                : "consensus".equals(ftype) ? "多位 KOL 集中提及，关注是否与持仓同向。"
                : "大额仓位变动，留意短期价格与情绪影响。");
        if (!why.isEmpty()) {
            TextView whyTv = w.tv("怎么看：" + why, 12.5f, t.c(R.color.text_translate), Typeface.NORMAL);
            whyTv.setLineSpacing(0, 1.45f);
            whyTv.setBackground(t.rounded(t.c(R.color.bg_elev), 8f));
            whyTv.setPadding((int) t.dp(9), (int) t.dp(7), (int) t.dp(9), (int) t.dp(7));
            LinearLayout.LayoutParams wlp = new LinearLayout.LayoutParams(-1, -2);
            wlp.setMargins(0, (int) t.dp(8), 0, 0);
            whyTv.setLayoutParams(wlp);
            card.addView(whyTv);
        }

        LinearLayout sf = w.h();
        LinearLayout.LayoutParams sflp = new LinearLayout.LayoutParams(-1, -2);
        sflp.setMargins(0, (int) t.dp(9), 0, 0);
        sf.setLayoutParams(sflp);
        String ageTxt = ageMin < 0 ? "" : ageMin < 60 ? ageMin + " 分钟前"
                : String.format(java.util.Locale.US, "%.1f 小时前", ageMin / 60.0);
        sf.addView(w.tv(Theme.cardTime(s) + (ageTxt.isEmpty() ? "" : " · " + ageTxt),
                11.5f, stale ? t.c(R.color.text_dim) : t.c(R.color.text_secondary), Typeface.NORMAL));
        JSONArray acts = s.optJSONArray("actions");
        String actLabel = "";
        String actTab = "big_open".equals(ftype) || "risk".equals(ftype) ? "monitor" : "feed";
        if (acts != null) {
            StringBuilder ab = new StringBuilder();
            for (int i = 0; i < acts.length(); i++) {
                JSONObject a = acts.optJSONObject(i);
                if (a == null) continue;
                if (ab.length() > 0) ab.append(" · ");
                ab.append(a.optString("label", ""));
                if (i == 0) actTab = a.optString("tab", actTab);
            }
            actLabel = ab.toString();
        }
        if (!actLabel.isEmpty()) {
            TextView tv = w.tv(actLabel, 12, t.c(R.color.indigo), Typeface.BOLD);
            tv.setLayoutParams(new LinearLayout.LayoutParams(-2, -2, 1f));
            tv.setGravity(Gravity.RIGHT);
            sf.addView(tv);
        }
        card.addView(sf);

        final String tab = actTab;
        final String trader = s.optString("trader", "");
        card.setOnClickListener(v -> {
            // 点开仅跳转，不清已读（旧逻辑 markAllRead 会让未读角标整体消失；
            // 与网页口径对齐：全部已读只走顶部按钮）
            if ("monitor".equals(tab)) openMonitorFor(trader);
            else showTab(0);
        });
        return card;
    }

    private void markAllRead() {
        new Thread(() -> {
            try {
                java.net.HttpURLConnection c = (java.net.HttpURLConnection)
                        new java.net.URL(api.getBase() + "/api/alerts/read").openConnection();
                c.setRequestMethod("POST");
                c.setConnectTimeout(30000);
                c.setReadTimeout(30000);
                c.setRequestProperty("Content-Type", "application/json");
                c.setDoOutput(true);
                c.getOutputStream().write("{}".getBytes("UTF-8"));
                c.getResponseCode();
                c.disconnect();
            } catch (Exception ignored) {
            }
            runOnUiThread(() -> {
                unread = 0;
                for (int i = 0; i < alertCards.length(); i++) {
                    JSONObject a = alertCards.optJSONObject(i);
                    if (a != null) a.remove("unread");
                }
                for (int i = 0; i < signalCards.length(); i++) {
                    JSONObject a = signalCards.optJSONObject(i);
                    if (a != null) a.remove("unread");
                }
                signalCounts.remove("unread");
                showTab(curTab);
            });
        }).start();
    }

    // ---------------------------------------------------------------- 屏4 我的

    private View buildMePage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        top.addView(w.tv("我的", 19, t.c(R.color.text_primary), Typeface.BOLD));
        page.addView(top);

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(20));

        // 用户卡
        LinearLayout meCard = new LinearLayout(this);
        meCard.setOrientation(LinearLayout.HORIZONTAL);
        meCard.setGravity(Gravity.CENTER_VERTICAL);
        meCard.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 15f, 1f));
        meCard.setPadding((int) t.dp(16), (int) t.dp(16), (int) t.dp(16), (int) t.dp(16));
        TextView av = w.tv("我", 20, t.c(R.color.white), Typeface.BOLD);
        av.setGravity(Gravity.CENTER);
        av.setBackground(t.avatarBg("me"));
        meCard.addView(av, (int) t.dp(54), (int) t.dp(54));
        LinearLayout info = new LinearLayout(this);
        info.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(-2, -2);
        ilp.setMargins((int) t.dp(12), 0, 0, 0);
        info.setLayoutParams(ilp);
        info.addView(w.tv("Bitdge 用户", 18, t.c(R.color.text_primary), Typeface.BOLD));
        TextView bind = w.tv("已绑定监控：" + watchlist.optInt("n_enabled_kols", 0) + " KOL · "
                + watchlist.optInt("n_enabled_traders", 0) + " 交易员", 13, t.c(R.color.text_dim), Typeface.NORMAL);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-2, -2);
        blp.setMargins(0, (int) t.dp(4), 0, 0);
        bind.setLayoutParams(blp);
        info.addView(bind);
        meCard.addView(info);
        body.addView(meCard);
        View g0 = new View(this);
        body.addView(g0, new LinearLayout.LayoutParams(1, (int) t.dp(14)));

        // 监控名单（管理员口令解锁后管理 KOL；交易员服务器维护）
        LinearLayout mg = new LinearLayout(this);
        mg.setOrientation(LinearLayout.VERTICAL);
        mg.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 14f, 1f));
        mg.addView(meRowClick("📋", "管理推特 KOL", watchlist.optInt("n_kols", 0) + " 位 ›",
                () -> startActivity(new android.content.Intent(this, WatchlistManageActivity.class))));
        mg.addView(dividerIn());
        mg.addView(meRow("📈", "合约交易员", watchlist.optInt("n_traders", 0) + " 位 · 服务器维护"));
        TextView mnote = w.tv("🔒 名单管理需管理员口令；增删改仅在「管理推特 KOL」内发起，网页端保持只读。",
                11.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        mnote.setLineSpacing(0, 1.55f);
        mnote.setPadding((int) t.dp(14), (int) t.dp(2), (int) t.dp(14), (int) t.dp(11));
        mg.addView(mnote);
        body.addView(mg);
        View gmL = new View(this);
        body.addView(gmL, new LinearLayout.LayoutParams(1, (int) t.dp(14)));

        // 设置组：API 地址 + 主题
        LinearLayout group = new LinearLayout(this);
        group.setOrientation(LinearLayout.VERTICAL);
        group.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 14f, 1f));
        group.addView(meRow("🌐", "数据源", api.getBase()));
        group.addView(dividerIn());
        SharedPreferences sp = getSharedPreferences("bitdge", MODE_PRIVATE);
        boolean forceLight = "light".equals(sp.getString("theme", ""));
        group.addView(meRowToggle("🌙", "强制亮色主题", forceLight, on -> {
            sp.edit().putString("theme", on ? "light" : "").apply();
            applyThemeNow();
        }));
        body.addView(group);
        View g1 = new View(this);
        body.addView(g1, new LinearLayout.LayoutParams(1, (int) t.dp(14)));

        // API 地址编辑
        LinearLayout edit = new LinearLayout(this);
        edit.setOrientation(LinearLayout.VERTICAL);
        edit.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 14f, 1f));
        edit.setPadding((int) t.dp(14), (int) t.dp(12), (int) t.dp(14), (int) t.dp(12));
        edit.addView(w.tv("API 地址（腾讯云服务端）", 13, t.c(R.color.text_secondary), Typeface.BOLD));
        android.widget.EditText input = new android.widget.EditText(this);
        input.setText(api.getBase());
        input.setTextColor(t.c(R.color.text_primary));
        input.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        input.setSingleLine(true);
        edit.addView(input);
        TextView save = w.tv("保存并重连", 13, t.c(R.color.white), Typeface.BOLD);
        save.setGravity(Gravity.CENTER);
        save.setBackground(t.brandGrad());
        save.setPadding(0, (int) t.dp(10), 0, (int) t.dp(10));
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-1, -2);
        slp.setMargins(0, (int) t.dp(10), 0, 0);
        save.setLayoutParams(slp);
        save.setOnClickListener(v -> {
            String base = input.getText().toString().trim().replaceAll("/+$", "");
            sp.edit().putString("api_base", base).apply();
            api = new ApiClient(this);
            refresh();
        });
        edit.addView(save);
        body.addView(edit);
        View g2 = new View(this);
        body.addView(g2, new LinearLayout.LayoutParams(1, (int) t.dp(14)));

        body.addView(meRow("ℹ", "Bitdge v1.0.0", "bitdge.com"));

        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
    }

    private void applyThemeNow() {
        // 强制亮色 = 直接设置浅色配置；恢复跟随系统用 AppCompatDelegate 等价物：
        // vanilla 通过 setTheme + recreate；resources 的 values-night 由系统 uiMode 决定，
        // 强制模式用配置覆盖。
        String mode = getSharedPreferences("bitdge", MODE_PRIVATE).getString("theme", "");
        android.content.res.Configuration cfg = getResources().getConfiguration();
        cfg.uiMode = "light".equals(mode)
                ? (cfg.uiMode & ~android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                    | android.content.res.Configuration.UI_MODE_NIGHT_NO
                : (cfg.uiMode & ~android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                    | android.content.res.Configuration.UI_MODE_NIGHT_YES;
        getResources().updateConfiguration(cfg, getResources().getDisplayMetrics());
        recreate();
    }

    private View dividerIn() {
        View d = new View(this);
        d.setBackgroundColor(t.c(R.color.border_soft));
        d.setLayoutParams(new LinearLayout.LayoutParams(-1, 1));
        return d;
    }

    private View meRowClick(String icon, String label, String value, Runnable onClick) {
        LinearLayout row = w.h();
        row.setPadding((int) t.dp(14), (int) t.dp(13), (int) t.dp(14), (int) t.dp(13));
        row.addView(w.tv(icon, 17, t.c(R.color.text_secondary), Typeface.NORMAL));
        TextView lb = w.tv(label, 14.5f, t.c(R.color.text_primary), Typeface.NORMAL);
        LinearLayout.LayoutParams llp = new LinearLayout.LayoutParams(-2, -2, 1f);
        llp.setMargins((int) t.dp(11), 0, 0, 0);
        lb.setLayoutParams(llp);
        row.addView(lb);
        row.addView(w.tv(value, 13, t.c(R.color.text_dim), Typeface.NORMAL));
        row.setOnClickListener(v -> onClick.run());
        return row;
    }

    private View meRow(String icon, String label, String value) {
        LinearLayout row = w.h();
        row.setPadding((int) t.dp(14), (int) t.dp(13), (int) t.dp(14), (int) t.dp(13));
        row.addView(w.tv(icon, 17, t.c(R.color.text_secondary), Typeface.NORMAL));
        TextView lb = w.tv(label, 14.5f, t.c(R.color.text_primary), Typeface.NORMAL);
        LinearLayout.LayoutParams llp = new LinearLayout.LayoutParams(-2, -2, 1f);
        llp.setMargins((int) t.dp(11), 0, 0, 0);
        lb.setLayoutParams(llp);
        row.addView(lb);
        row.addView(w.tv(value, 13, t.c(R.color.text_dim), Typeface.NORMAL));
        return row;
    }

    private View meRowToggle(String icon, String label, boolean on,
                             java.util.function.Consumer<Boolean> onChange) {
        LinearLayout row = w.h();
        row.setPadding((int) t.dp(14), (int) t.dp(13), (int) t.dp(14), (int) t.dp(13));
        row.addView(w.tv(icon, 17, t.c(R.color.text_secondary), Typeface.NORMAL));
        TextView lb = w.tv(label, 14.5f, t.c(R.color.text_primary), Typeface.NORMAL);
        LinearLayout.LayoutParams llp = new LinearLayout.LayoutParams(-2, -2, 1f);
        llp.setMargins((int) t.dp(11), 0, 0, 0);
        lb.setLayoutParams(llp);
        row.addView(lb);

        final boolean[] state = {on};
        TextView toggle = w.tv("", 1, t.c(R.color.white), Typeface.NORMAL);
        android.graphics.drawable.GradientDrawable bg = new android.graphics.drawable.GradientDrawable();
        bg.setCornerRadius(99f);
        bg.setColor(t.c(state[0] ? R.color.indigo : R.color.border));
        toggle.setBackground(bg);
        row.addView(toggle, (int) t.dp(38), (int) t.dp(22));
        // 滑块指示
        TextView knob = w.tv(state[0] ? "●" : "○", 10, t.c(R.color.white), Typeface.BOLD);
        toggle.setText(state[0] ? "●" : "");
        toggle.setGravity(state[0] ? Gravity.RIGHT | Gravity.CENTER_VERTICAL : Gravity.LEFT | Gravity.CENTER_VERTICAL);
        toggle.setPadding((int) t.dp(4), 0, (int) t.dp(4), 0);

        row.setOnClickListener(v -> {
            state[0] = !state[0];
            bg.setColor(t.c(state[0] ? R.color.indigo : R.color.border));
            toggle.setGravity(state[0] ? Gravity.RIGHT | Gravity.CENTER_VERTICAL : Gravity.LEFT | Gravity.CENTER_VERTICAL);
            onChange.accept(state[0]);
        });
        return row;
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(poller);
        super.onDestroy();
    }
}
