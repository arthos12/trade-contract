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
 * Bitdge 安卓端：底部 4 Tab（动态流 / 监控 / 告警 / 我的）+ 开单详情页。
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

    // 共享数据
    private JSONArray feedCards = new JSONArray();
    private JSONArray alertCards = new JSONArray();
    private JSONObject watchlist = new JSONObject();
    private JSONObject aiInsight = new JSONObject();
    private int unread = 0;
    private boolean lastFetchOk = false;
    private Set<Integer> seenAlertIds = new HashSet<>();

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
            runOnUiThread(() -> applyData(feed, alerts, wl, ai, nn));
        }).start();
    }

    private void applyData(JSONObject feed, JSONObject alerts, JSONObject wl, JSONObject ai, boolean notifyNew) {
        lastFetchOk = (feed != null);
        if (feed != null) feedCards = feed.optJSONArray("cards");
        if (alerts != null) {
            alertCards = alerts.optJSONArray("alerts");
            unread = alerts.optInt("unread", 0);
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
                {"👥", "监控", null},
                {"🔔", "告警", unread > 0 ? String.valueOf(unread) : null},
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
            case 2: page = buildAlertsPage(); break;
            case 3: page = buildMePage(); break;
            default: page = buildFeedPage(); break;
        }
        content.addView(page, new FrameLayout.LayoutParams(-1, -1));
    }

    // ---------------------------------------------------------------- 屏1 动态流

    private View buildFeedPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        // 顶栏
        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        top.addView(w.brand());
        LinearLayout.LayoutParams llp = new LinearLayout.LayoutParams(-2, -2, 1f);
        llp.gravity = Gravity.CENTER_VERTICAL;
        View live = w.live();
        live.setLayoutParams(llp);
        ((TextView) live).setGravity(Gravity.RIGHT);
        top.addView(live);
        page.addView(top);

        // 筛选条
        LinearLayout filters = w.h();
        filters.setPadding((int) t.dp(16), 0, (int) t.dp(16), (int) t.dp(4));
        String[] names = {"全部", "推特", "合约开单", "高信号"};
        String[] keys = {"all", "tweet", "trade", "high"};
        for (int i = 0; i < names.length; i++) {
            final String k = keys[i];
            int n = countByFilter(k);
            TextView chip = chip(names[i] + (n > 0 ? " " + n : ""), k.equals(feedFilter));
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-2, -2);
            clp.setMargins(0, 0, (int) t.dp(7), 0);
            chip.setLayoutParams(clp);
            chip.setOnClickListener(v -> { feedFilter = k; showTab(0); });
            filters.addView(chip);
        }
        page.addView(filters);

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), (int) t.dp(10), (int) t.dp(14), (int) t.dp(20));

        // AI 洞察条
        String headline = aiInsight.optString("headline", "");
        if (!headline.isEmpty()) {
            LinearLayout ai = w.aiBar(headline);
            body.addView(ai);
            View gap = new View(this);
            body.addView(gap, new LinearLayout.LayoutParams(1, (int) t.dp(10)));
        }

        // 卡片流
        Cards cards = new Cards(this);
        int shown = 0;
        for (int i = 0; i < feedCards.length(); i++) {
            JSONObject c = feedCards.optJSONObject(i);
            if (c == null || !matchFilter(c)) continue;
            View card;
            if ("tweet".equals(c.optString("card"))) card = cards.tweetCard(c);
            else if ("trade".equals(c.optString("card"))) card = cards.tradeCard(c, this::openTradeDetail);
            else continue;
            body.addView(card);
            shown++;
        }
        if (shown == 0) {
            String msg = !lastFetchOk
                    ? "连接 " + api.getBase() + " 失败，请检查网络或 API 地址"
                    : (feedCards.length() == 0
                        ? "暂无动态 — 监控运行正常，交易员开单或 KOL 发推后自动出现"
                        : "该筛选下暂无动态");
            TextView empty = w.tv(msg, 14, t.c(R.color.text_dim), Typeface.NORMAL);
            empty.setGravity(Gravity.CENTER);
            body.addView(empty, new LinearLayout.LayoutParams(-1, (int) t.dp(120)));
        }
        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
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
        switch (f) {
            case "tweet": return "tweet".equals(card);
            case "trade": return "trade".equals(card);
            case "high": return "alert".equals(card) || c.optJSONArray("coins") != null && c.optJSONArray("coins").length() > 0;
            default: return "tweet".equals(card) || "trade".equals(card);
        }
    }

    // ---------------------------------------------------------------- 屏2 监控对象

    private View buildMonitorPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        top.addView(w.tv("监控对象", 19, t.c(R.color.text_primary), Typeface.BOLD));
        page.addView(top);

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(20));
        body.addView(w.pageHeader("我的监控", "指定 KOL 推特 + Hyperliquid 交易员开单"));
        View g1 = new View(this);
        body.addView(g1, new LinearLayout.LayoutParams(1, (int) t.dp(12)));

        JSONArray kols = watchlist.optJSONArray("kols");
        JSONArray traders = watchlist.optJSONArray("traders");
        LinearLayout kolHead = w.h();
        kolHead.setGravity(Gravity.CENTER_VERTICAL);
        TextView kolTitle = w.groupTitle("🐦", "推特 KOL", kols != null ? kols.length() : 0);
        kolHead.addView(kolTitle, new LinearLayout.LayoutParams(0, -2, 1f));
        TextView kolAdd = w.tv("＋ 添加", 12.5f, t.c(R.color.indigo), Typeface.BOLD);
        kolAdd.setBackground(t.roundedStroke(t.c(R.color.indigo_bg), t.c(R.color.indigo), 7f, 1f));
        kolAdd.setPadding((int) t.dp(10), (int) t.dp(5), (int) t.dp(10), (int) t.dp(5));
        kolAdd.setOnClickListener(v -> showKolAddSheet());
        kolHead.addView(kolAdd);
        body.addView(kolHead);
        View g2 = new View(this);
        body.addView(g2, new LinearLayout.LayoutParams(1, (int) t.dp(8)));
        if (kols != null) for (int i = 0; i < kols.length(); i++)
            body.addView(monitorItem(kols.optJSONObject(i), true));
        if (kols == null || kols.length() == 0)
            body.addView(w.aiBar("暂无监控 KOL，点上方＋添加"));
        View g3 = new View(this);
        body.addView(g3, new LinearLayout.LayoutParams(1, (int) t.dp(14)));
        body.addView(w.groupTitle("📈", "合约交易员", traders != null ? traders.length() : 0));
        View g4 = new View(this);
        body.addView(g4, new LinearLayout.LayoutParams(1, (int) t.dp(8)));
        if (traders != null) for (int i = 0; i < traders.length(); i++)
            body.addView(monitorItem(traders.optJSONObject(i), false));

        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(-1, -2);
        alp.setMargins(0, (int) t.dp(14), 0, 0);
        LinearLayout hint = w.aiBar("推特 KOL 可直接在本页增删改；合约交易员在服务端配置，App 只读。");
        hint.setLayoutParams(alp);
        body.addView(hint);

        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
    }

    private View monitorItem(JSONObject it, boolean isKol) {
        LinearLayout row = w.h();
        row.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 13f, 1f));
        int pad = (int) t.dp(12);
        row.setPadding(pad, pad, pad, pad);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, 0, 0, (int) t.dp(8));
        row.setLayoutParams(rlp);

        String name = it.optString("name", "");
        String seed = isKol ? it.optString("screen_name", name) : name;
        TextView av = w.tv(seed.isEmpty() ? "?" : seed.substring(0, 1), 15, t.c(R.color.white), Typeface.BOLD);
        av.setGravity(Gravity.CENTER);
        av.setBackground(t.avatarBg(seed));
        row.addView(av, (int) t.dp(38), (int) t.dp(38));

        LinearLayout info = new LinearLayout(this);
        info.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(0, -2, 1f);
        ilp.setMargins((int) t.dp(10), 0, (int) t.dp(8), 0);
        info.setLayoutParams(ilp);
        TextView n = w.tv(name, 15, t.c(R.color.text_primary), Typeface.BOLD);
        n.setSingleLine(true);
        info.addView(n);
        String desc = isKol
                ? "@" + it.optString("screen_name", "")
                : Theme.shortAddr(it.optString("address", "")) + " · " + it.optString("platform", "");
        if (isKol && it.optInt("n_tracked", 0) > 0) desc += " · 在档 " + it.optInt("n_tracked") + " 条";
        if (!isKol && it.optInt("n_positions", 0) > 0) desc += " · 持仓 " + it.optInt("n_positions") + " 个";
        TextView d = w.tv(desc, 12, t.c(R.color.text_dim), Typeface.NORMAL);
        d.setSingleLine(true);
        info.addView(d);
        row.addView(info);

        boolean on = it.optBoolean("enabled", true);
        TextView st = w.tv(on ? "监控中" : "已暂停", 11.5f,
                on ? t.c(R.color.down) : t.c(R.color.text_dim), Typeface.BOLD);
        st.setBackground(t.rounded(on ? t.c(R.color.down_bg) : t.c(R.color.bg_elev), 6f));
        st.setPadding((int) t.dp(8), (int) t.dp(3), (int) t.dp(8), (int) t.dp(3));
        row.addView(st);

        // KOL 行内管理：✎ 修改 / ✕ 删除（需求 3.2.1）
        if (isKol && !it.optString("id", "").isEmpty()) {
            TextView edit = kolOpBtn("✎", R.color.text_dim, R.color.text_primary);
            edit.setOnClickListener(v -> showKolEditSheet(it));
            row.addView(edit);
            TextView del = kolOpBtn("✕", R.color.danger, R.color.danger);
            del.setOnClickListener(v -> confirmKolDelete(it));
            row.addView(del);
        }
        return row;
    }

    /** 27×27 行内操作按钮（✎/✕）。 */
    private TextView kolOpBtn(String label, int colorNormal, int colorText) {
        TextView b = w.tv(label, 13, t.c(colorText), Typeface.BOLD);
        b.setGravity(Gravity.CENTER);
        b.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 6f, 1f));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams((int) t.dp(27), (int) t.dp(27));
        lp.setMargins((int) t.dp(6), 0, 0, 0);
        b.setLayoutParams(lp);
        return b;
    }

    private void toast(String msg) {
        android.widget.Toast.makeText(this, msg, android.widget.Toast.LENGTH_SHORT).show();
    }

    private String kolErrText(Exception e) {
        String m = e == null ? "" : String.valueOf(e.getMessage());
        if ("kol_not_found".equals(m)) return "未识别到推特账号";
        if ("already_watching".equals(m)) return "已在监控名单中";
        if ("not_found".equals(m)) return "条目不存在";
        return "操作失败，请重试";
    }

    /** 添加 KOL 底部弹层（②-e）。 */
    private void showKolAddSheet() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding((int) t.dp(18), (int) t.dp(16), (int) t.dp(18), (int) t.dp(6));
        box.addView(w.tv("添加推特 KOL", 16, t.c(R.color.text_primary), Typeface.BOLD));
        android.widget.EditText url = kolInput("推特主页链接或 @handle");
        box.addView(url);
        android.widget.CheckBox en = new android.widget.CheckBox(this);
        en.setText("立即开始监控");
        en.setTextColor(t.c(R.color.text_secondary));
        en.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        en.setChecked(true);
        box.addView(en);
        android.app.AlertDialog dlg = new android.app.AlertDialog.Builder(this)
                .setView(box)
                .setNegativeButton("取消", null)
                .setPositiveButton("添加", null)
                .create();
        dlg.setOnShowListener(d -> dlg.getButton(android.app.AlertDialog.BUTTON_POSITIVE)
                .setOnClickListener(v -> new Thread(() -> {
                    try {
                        JSONObject r = api.addKol(url.getText().toString().trim());
                        String id = r.optJSONObject("entry") != null ? r.optJSONObject("entry").optString("id") : "";
                        if (!en.isChecked() && !id.isEmpty())
                            api.patchKol(id, null, null, false);
                        runOnUiThread(() -> { toast("已添加，开始监控"); dlg.dismiss(); refresh(); });
                    } catch (Exception ex) {
                        runOnUiThread(() -> toast(kolErrText(ex)));
                    }
                }).start()));
        dlg.show();
    }

    /** 修改 KOL 底部弹层（②-f）。 */
    private void showKolEditSheet(JSONObject k) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding((int) t.dp(18), (int) t.dp(16), (int) t.dp(18), (int) t.dp(6));
        box.addView(w.tv("修改 @" + k.optString("screen_name", ""), 16, t.c(R.color.text_primary), Typeface.BOLD));
        box.addView(w.tv("备注名（仅本地显示）", 12, t.c(R.color.text_secondary), Typeface.BOLD));
        android.widget.EditText alias = kolInput(k.optString("alias", k.optString("name", "")));
        box.addView(alias);
        box.addView(w.tv("主页链接 / @handle（改后旧账号停抓）", 12, t.c(R.color.text_secondary), Typeface.BOLD));
        android.widget.EditText url = kolInput("https://x.com/" + k.optString("screen_name", ""));
        box.addView(url);
        android.widget.CheckBox en = new android.widget.CheckBox(this);
        en.setText("启用监控");
        en.setTextColor(t.c(R.color.text_secondary));
        en.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        en.setChecked(k.optBoolean("enabled", true));
        box.addView(en);
        android.app.AlertDialog dlg = new android.app.AlertDialog.Builder(this)
                .setView(box)
                .setNegativeButton("取消", null)
                .setPositiveButton("保存修改", null)
                .create();
        dlg.setOnShowListener(d -> dlg.getButton(android.app.AlertDialog.BUTTON_POSITIVE)
                .setOnClickListener(v -> new Thread(() -> {
                    try {
                        api.patchKol(k.optString("id"), alias.getText().toString().trim(),
                                url.getText().toString().trim(), en.isChecked());
                        runOnUiThread(() -> { toast("已保存修改"); dlg.dismiss(); refresh(); });
                    } catch (Exception ex) {
                        runOnUiThread(() -> toast(kolErrText(ex)));
                    }
                }).start()));
        dlg.show();
    }

    /** 删除 KOL 二次确认（②-g）。 */
    private void confirmKolDelete(JSONObject k) {
        new android.app.AlertDialog.Builder(this)
                .setTitle("删除 @" + k.optString("screen_name", "") + "？")
                .setMessage("将立即停止抓取其新推文与新告警；历史动态与告警记录保留；此操作不可恢复。")
                .setNegativeButton("取消", null)
                .setPositiveButton("确认删除", (d, w2) -> new Thread(() -> {
                    try {
                        api.deleteKol(k.optString("id"));
                        runOnUiThread(() -> { toast("已删除 @" + k.optString("screen_name", "")); refresh(); });
                    } catch (Exception ex) {
                        runOnUiThread(() -> toast(kolErrText(ex)));
                    }
                }).start())
                .show();
    }

    private android.widget.EditText kolInput(String hint) {
        android.widget.EditText e = new android.widget.EditText(this);
        e.setHint(hint);
        e.setTextColor(t.c(R.color.text_primary));
        e.setHintTextColor(t.c(R.color.text_dim));
        e.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f);
        e.setSingleLine(true);
        return e;
    }

    // ---------------------------------------------------------------- 屏3 告警

    private View buildAlertsPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);

        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        top.addView(w.tv("告警", 19, t.c(R.color.text_primary), Typeface.BOLD));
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
        body.addView(w.pageHeader("告警中心", "大额开单 · KOL 喊单 · 清算风险"));
        View g = new View(this);
        body.addView(g, new LinearLayout.LayoutParams(1, (int) t.dp(12)));

        if (alertCards.length() == 0) {
            TextView empty = w.tv("暂无告警", 14, t.c(R.color.text_dim), Typeface.NORMAL);
            empty.setGravity(Gravity.CENTER);
            body.addView(empty, new LinearLayout.LayoutParams(-1, (int) t.dp(120)));
        }
        for (int i = 0; i < alertCards.length(); i++) {
            JSONObject a = alertCards.optJSONObject(i);
            if (a != null) body.addView(alertItem(a));
        }
        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        return page;
    }

    private View alertItem(JSONObject a) {
        LinearLayout row = w.h();
        row.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 13f, 1f));
        int pad = (int) t.dp(12);
        row.setPadding(pad, pad, pad, pad);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, 0, 0, (int) t.dp(9));
        row.setLayoutParams(rlp);

        String cat = a.optString("category", "");
        String icon = "big_open".equals(cat) ? "📈" : "liquidation".equals(cat) ? "⚠"
                : "repeat_mention".equals(cat) ? "🐦" : "🔔";
        if ("close_pnl".equals(cat)) icon = a.optDouble("pnl", 0) >= 0 ? "📈" : "📉";
        TextView ic = w.tv(icon, 16, t.c(R.color.text_primary), Typeface.NORMAL);
        ic.setGravity(Gravity.CENTER);
        int bg = "amber".equals(a.optString("level")) ? t.c(R.color.amber_bg)
                : "sky".equals(a.optString("level")) ? t.c(R.color.sky_bg) : t.c(R.color.up_bg);
        ic.setBackground(t.rounded(bg, 10f));
        row.addView(ic, (int) t.dp(34), (int) t.dp(34));

        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(0, -2, 1f);
        clp.setMargins((int) t.dp(10), 0, (int) t.dp(6), 0);
        c.setLayoutParams(clp);
        TextView title = w.tv(a.optString("title", ""), 14, t.c(R.color.text_primary), Typeface.BOLD);
        title.setLineSpacing(0, 1.35f);
        c.addView(title);
        String body = a.optString("body", "");
        if (!body.isEmpty()) {
            TextView m = w.tv(body, 12.5f, t.c(R.color.text_secondary), Typeface.NORMAL);
            LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(-2, -2);
            mlp.setMargins(0, (int) t.dp(4), 0, 0);
            m.setLayoutParams(mlp);
            m.setLineSpacing(0, 1.4f);
            c.addView(m);
        }
        TextView time = w.tv(Theme.timeAgo(a.optLong("ts", 0)), 11.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-2, -2);
        tlp.setMargins(0, (int) t.dp(5), 0, 0);
        time.setLayoutParams(tlp);
        c.addView(time);
        row.addView(c);

        if (a.optInt("unread", 0) == 1) {
            View dot = new View(this);
            dot.setBackground(t.rounded(t.c(R.color.up), 99f));
            LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams((int) t.dp(7), (int) t.dp(7));
            dlp.setMargins((int) t.dp(6), 0, 0, 0);
            dot.setLayoutParams(dlp);
            row.addView(dot);
        }
        return row;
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
            runOnUiThread(() -> { unread = 0; for (int i = 0; i < alertCards.length(); i++)
                alertCards.optJSONObject(i).remove("unread"); showTab(2); });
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
