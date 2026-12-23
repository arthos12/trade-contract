package com.bitdge.app;

import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.FrameLayout;
import android.widget.TextView;

import org.json.JSONObject;

/** 按设计稿 v1.0 用代码构建推文卡 / 开单卡（token 全部取自 colors.xml）。 */
public class Cards {

    public interface OnTradeClick { void onTrade(JSONObject card); }

    private final Context ctx;
    private final Theme t;

    public Cards(Context ctx) {
        this.ctx = ctx;
        this.t = new Theme(ctx);
    }

    private TextView tv(String s, float sp, int color, int style) {
        TextView v = new TextView(ctx);
        v.setText(s);
        v.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        v.setTextColor(color);
        v.setTypeface(Typeface.DEFAULT, style);
        return v;
    }

    private LinearLayout h() {
        LinearLayout l = new LinearLayout(ctx);
        l.setOrientation(LinearLayout.HORIZONTAL);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    private FrameLayout avatar(String seed, String url, float sizeDp, float textSp) {
        FrameLayout av = AvatarLoader.avatar(ctx, t, seed, url, sizeDp, textSp);
        int px = (int) t.dp(sizeDp);
        av.setLayoutParams(new LinearLayout.LayoutParams(px, px));
        return av;
    }

    private TextView pill(String s, int bg, int fg, float textSp) {
        TextView p = tv(s, textSp, fg, Typeface.BOLD);
        p.setBackground(t.rounded(bg, 6f));
        int hp = (int) t.dp(9), vp = (int) t.dp(3);
        p.setPadding(hp, vp, hp, vp);
        return p;
    }

    private LinearLayout cardShell() {
        LinearLayout c = new LinearLayout(ctx);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 15f, 1f));
        int m = (int) t.dp(7), pad = (int) t.dp(12);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(m, m, m, m);
        c.setLayoutParams(lp);
        c.setPadding(pad, pad, pad, pad);
        return c;
    }

    private View divider() {
        View d = new View(ctx);
        d.setBackgroundColor(t.c(R.color.border_soft));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, 1);
        lp.setMargins(0, (int) t.dp(9), 0, (int) t.dp(9));
        d.setLayoutParams(lp);
        return d;
    }

    // ---------------------------------------------------------------- 推文卡

    public View tweetCard(final JSONObject c) {
        final LinearLayout card = cardShell();

        // 头部：头像 + 名字/handle + 来源 tag + 时间
        LinearLayout hd = h();
        String name = c.optString("name", c.optString("kol", ""));
        hd.addView(avatar(c.optString("screen_name", name), c.optString("avatar", ""), 36, 15));
        LinearLayout who = new LinearLayout(ctx);
        who.setOrientation(LinearLayout.VERTICAL);
        who.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1f));
        LinearLayout.LayoutParams whoLp = (LinearLayout.LayoutParams) who.getLayoutParams();
        whoLp.setMargins((int) t.dp(9), 0, (int) t.dp(6), 0);
        String n = name + (c.optBoolean("verified") ? "  ✓" : "");
        TextView nt = tv(n, 15, t.c(R.color.text_primary), Typeface.BOLD);
        nt.setSingleLine(true); nt.setEllipsize(TextUtils.TruncateAt.END);
        who.addView(nt);
        TextView sub = tv("@" + c.optString("screen_name", "") + " · " +
                Theme.cardTime(c), 12, t.c(R.color.text_dim), Typeface.NORMAL);
        sub.setSingleLine(true);
        who.addView(sub);
        hd.addView(who);
        hd.addView(pill("推特", t.c(R.color.sky_bg), t.c(R.color.sky), 11.5f));
        card.addView(hd);

        // 正文（$代币高亮）
        TextView body = tv("", 15, t.c(R.color.text_primary), Typeface.NORMAL);
        body.setLineSpacing(0, 1.45f);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-1, -2);
        blp.setMargins(0, (int) t.dp(9), 0, 0);
        body.setLayoutParams(blp);
        t.tweetText(body, c.optString("text", ""));
        card.addView(body);

        // AI 中文要点（外文推文必配；服务端生成后下发）
        String aiSummary = c.optString("ai_summary", "");
        if (!aiSummary.isEmpty()) {
            TextView ai = tv("🤖 " + aiSummary, 12.5f, t.c(R.color.violet), Typeface.NORMAL);
            ai.setLineSpacing(0, 1.4f);
            ai.setBackground(t.rounded(t.c(R.color.violet_bg), 8f));
            LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(-1, -2);
            alp.setMargins(0, (int) t.dp(8), 0, 0);
            ai.setLayoutParams(alp);
            ai.setPadding((int) t.dp(10), (int) t.dp(7), (int) t.dp(10), (int) t.dp(7));
            card.addView(ai);
        }

        // 中文翻译（非中文推文由服务端翻译，展示为中文）
        String zh = c.optString("text_zh", "");
        if ("null".equals(zh)) zh = "";   // Android org.json: JSON null -> "null" 字符串，需过滤
        if (!zh.isEmpty()) {
            TextView zt = tv("译  " + zh, 13.5f, t.c(R.color.text_translate), Typeface.NORMAL);
            zt.setLineSpacing(0, 1.4f);
            zt.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 6f, 1f));
            zt.setPadding((int) t.dp(10), (int) t.dp(7), (int) t.dp(10), (int) t.dp(7));
            LinearLayout.LayoutParams zlp = new LinearLayout.LayoutParams(-1, -2);
            zlp.setMargins(0, (int) t.dp(6), 0, (int) t.dp(2));
            zt.setLayoutParams(zlp);
            card.addView(zt);
        }

        // 推文图片：推特式网格（1全宽/2并排/3一大两小/4四宫格，圆角细缝），点击进全屏查看器
        org.json.JSONArray media = c.optJSONArray("media");
        if (media != null && media.length() > 0) {
            java.util.List<String> murls = new java.util.ArrayList<>();
            for (int i = 0; i < Math.min(media.length(), 4); i++) {
                String u = media.optJSONObject(i) != null ? media.optJSONObject(i).optString("url", "") : "";
                if (!u.isEmpty()) murls.add(u);
            }
            if (!murls.isEmpty()) card.addView(mediaGrid(murls));
        }

        // 标签行
        StringBuilder tags = new StringBuilder();
        org.json.JSONArray coins = c.optJSONArray("coins");
        if (coins != null && coins.length() > 0) tags.append("$").append(coins.optString(0));
        if (coins != null && coins.length() > 1) tags.append("  等 ").append(coins.length()).append(" 个币种");
        if (tags.length() > 0) {
            TextView tg = tv(tags.toString(), 12, t.c(R.color.indigo), Typeface.BOLD);
            tg.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 6f, 1f));
            tg.setPadding((int) t.dp(9), (int) t.dp(3), (int) t.dp(9), (int) t.dp(3));
            LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-2, -2);
            tlp.setMargins(0, (int) t.dp(8), 0, 0);
            tg.setLayoutParams(tlp);
            card.addView(tg);
        }

        // 底部：互动数 + 原文
        card.addView(divider());
        LinearLayout ft = h();
        int heat = c.optInt("likes", 0) + c.optInt("retweets", 0) * 2;
        if (heat >= 500) {
            TextView hot = tv("🔥 热度 高", 12.5f, t.c(R.color.up), Typeface.BOLD);
            ft.addView(hot);
            addGap(ft, 14);
        }
        ft.addView(tv("💬 " + fmtNum(c.optInt("replies", 0)), 12.5f, t.c(R.color.text_dim), Typeface.NORMAL));
        addGap(ft, 14);
        ft.addView(tv("🔁 " + fmtNum(c.optInt("retweets", 0)), 12.5f, t.c(R.color.text_dim), Typeface.NORMAL));
        TextView link = tv("原文 ↗", 12.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        link.setLayoutParams(new LinearLayout.LayoutParams(-2, -2, 1f));
        link.setGravity(Gravity.RIGHT);
        final String url = c.optString("tweet_url", c.optString("link", ""));
        link.setOnClickListener(v -> openUrl(url));
        ft.addView(link);
        card.addView(ft);
        return card;
    }

    // ---------------------------------------------------------------- 开单卡

    public View tradeCard(final JSONObject c, final OnTradeClick onClick) {
        final LinearLayout card = cardShell();

        LinearLayout hd = h();
        String trader = c.optString("trader", "");
        hd.addView(avatar(trader, "", 36, 15));
        LinearLayout who = new LinearLayout(ctx);
        who.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams wlp = new LinearLayout.LayoutParams(0, -2, 1f);
        wlp.setMargins((int) t.dp(9), 0, (int) t.dp(6), 0);
        who.setLayoutParams(wlp);
        TextView nt = tv(trader, 15, t.c(R.color.text_primary), Typeface.BOLD);
        nt.setSingleLine(true);
        who.addView(nt);
        TextView sub = tv(Theme.shortAddr(c.optString("address", "")) + " · " +
                Theme.cardTime(c), 12, t.c(R.color.text_dim), Typeface.NORMAL);
        sub.setSingleLine(true);
        who.addView(sub);
        hd.addView(who);
        hd.addView(pill("合约开单", t.c(R.color.indigo_bg), t.c(R.color.indigo), 11.5f));
        card.addView(hd);

        // 币种 + 方向徽章
        LinearLayout row = h();
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, (int) t.dp(10), 0, 0);
        row.setLayoutParams(rlp);
        boolean isLong = "long".equals(c.optString("side"));
        String act = c.optString("action", "");
        String actCn = "open".equals(act) ? "新仓" : "add".equals(act) ? "加仓"
                : "reduce".equals(act) ? "减仓" : "close".equals(act) ? "平仓" : "成交";
        TextView coin = tv(c.optString("symbol", "") + "  ", 17, t.c(R.color.text_primary), Typeface.BOLD);
        row.addView(coin);
        TextView coinSub = tv("PERP · " + c.optString("platform", ""), 12, t.c(R.color.text_dim), Typeface.NORMAL);
        row.addView(coinSub);
        TextView badge = pill((isLong ? "开多" : "开空") + (act.isEmpty() ? "" : " · " + actCn),
                isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                isLong ? t.c(R.color.up) : t.c(R.color.down), 12);
        badge.setBackground(t.roundedStroke(
                isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                isLong ? t.c(R.color.up) : t.c(R.color.down), 7f, 1f));
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-2, -2, 1f);
        blp.gravity = Gravity.RIGHT;
        badge.setLayoutParams(blp);
        badge.setGravity(Gravity.CENTER);
        row.addView(badge);
        card.addView(row);

        // 4 列网格：开仓价/标记价/仓位/杠杆
        card.addView(metricGrid(new String[][]{
                {"开仓价", "$" + Theme.fmtPrice(c.optDouble("entry", Double.NaN))},
                {"标记价", "$" + Theme.fmtPrice(c.optDouble("mark", Double.NaN))},
                {"仓位", "$" + Theme.fmtUsd(c.optDouble("position_value", 0))},
                {"杠杆", c.optString("lever", "—") + "x"},
        }));

        // 盈亏行
        card.addView(divider());
        LinearLayout pnl = h();
        double upl = c.optDouble("upl", 0);
        boolean up = upl >= 0;
        pnl.addView(tv("未实现盈亏  ", 12, t.c(R.color.text_dim), Typeface.NORMAL));
        pnl.addView(tv(Theme.fmtPnl(upl), 17, up ? t.c(R.color.up) : t.c(R.color.down), Typeface.BOLD));
        double roe = c.optDouble("roe", Double.NaN);
        if (!Double.isNaN(roe)) {
            addGap(pnl, 6);
            TextView roeP = pill((roe >= 0 ? "+" : "") + String.format("%.1f", roe) + "%",
                    up ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                    up ? t.c(R.color.up) : t.c(R.color.down), 12);
            pnl.addView(roeP);
        }
        TextView detail = tv("详情 ↗", 12, t.c(R.color.indigo), Typeface.BOLD);
        detail.setLayoutParams(new LinearLayout.LayoutParams(-2, -2, 1f));
        detail.setGravity(Gravity.RIGHT);
        pnl.addView(detail);
        card.addView(pnl);

        card.setOnClickListener(v -> { if (onClick != null) onClick.onTrade(c); });
        return card;
    }

    // ---------------------------------------------------------------- 成交明细卡（fill）

    public View fillCard(final JSONObject c, final OnTradeClick onClick) {
        final LinearLayout card = cardShell();
        String trader = c.optString("trader", "");
        LinearLayout hd = h();
        hd.addView(avatar(trader, "", 36, 15));
        LinearLayout who = new LinearLayout(ctx);
        who.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams wlp = new LinearLayout.LayoutParams(0, -2, 1f);
        wlp.setMargins((int) t.dp(9), 0, (int) t.dp(6), 0);
        who.setLayoutParams(wlp);
        TextView nt = tv(trader, 15, t.c(R.color.text_primary), Typeface.BOLD);
        nt.setSingleLine(true);
        who.addView(nt);
        TextView sub = tv(Theme.shortAddr(c.optString("address", "")) + " · " + Theme.cardTime(c),
                12, t.c(R.color.text_dim), Typeface.NORMAL);
        sub.setSingleLine(true);
        who.addView(sub);
        hd.addView(who);
        hd.addView(pill("成交明细", t.c(R.color.indigo_bg), t.c(R.color.indigo), 11.5f));
        card.addView(hd);

        LinearLayout row = h();
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, (int) t.dp(10), 0, 0);
        row.setLayoutParams(rlp);
        String dir = c.optString("dir", "");
        boolean buy = "buy".equals(c.optString("side", ""));
        boolean isLong = dir.contains("Long") || (!dir.contains("Short") && buy);
        String actCn = dir.contains("Liquidat") ? "强平" : dir.contains("Open") ? "开仓"
                : dir.contains("Close") ? "平仓" : dir.contains(">") ? "反手" : "成交";
        row.addView(tv(c.optString("symbol", "") + "  ", 17, t.c(R.color.text_primary), Typeface.BOLD));
        row.addView(tv("PERP · " + c.optString("platform", ""), 12, t.c(R.color.text_dim), Typeface.NORMAL));
        TextView badge = pill((isLong ? "多" : "空") + " · " + actCn,
                isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                isLong ? t.c(R.color.up) : t.c(R.color.down), 12);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-2, -2, 1f);
        blp.gravity = Gravity.RIGHT;
        badge.setLayoutParams(blp);
        badge.setGravity(Gravity.CENTER);
        row.addView(badge);
        if (c.optInt("merged", 1) > 1) {   // 服务端合并卡：60秒内同向批量成交 ×N
            TextView mg = tv("×" + c.optInt("merged") + " 笔合并", 11, t.c(R.color.text_dim), Typeface.BOLD);
            mg.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 99f, 1f));
            mg.setPadding((int) t.dp(7), (int) t.dp(2), (int) t.dp(7), (int) t.dp(2));
            LinearLayout.LayoutParams mglp = new LinearLayout.LayoutParams(-2, -2);
            mglp.setMargins((int) t.dp(6), 0, 0, 0);
            mg.setLayoutParams(mglp);
            row.addView(mg);
        }
        card.addView(row);

        double pnl = c.optDouble("closed_pnl", 0);
        String pnlTxt = Math.abs(pnl) < 1e-9 ? "—" : Theme.fmtPnl(pnl);
        card.addView(metricGrid(new String[][]{
                {"成交价", "$" + Theme.fmtPrice(c.optDouble("px", Double.NaN))},
                {"成交数量", String.format("%.4g", c.optDouble("sz", 0))},
                {"名义价值", "$" + Theme.fmtUsd(c.optDouble("notional", 0))},
                {"已实现", pnlTxt},
        }));

        card.addView(divider());
        LinearLayout ft = h();
        ft.addView(tv("逐笔成交（userFills）", 12, t.c(R.color.text_dim), Typeface.NORMAL));
        TextView detail = tv("查看详情 ↗", 12, t.c(R.color.indigo), Typeface.BOLD);
        detail.setLayoutParams(new LinearLayout.LayoutParams(-2, -2, 1f));
        detail.setGravity(Gravity.RIGHT);
        ft.addView(detail);
        card.addView(ft);
        card.setOnClickListener(v -> { if (onClick != null) onClick.onTrade(c); });
        return card;
    }

    // ---------------------------------------------------------------- 持仓卡（我的监控 / 动态流持仓筛选）

    public View positionCard(final JSONObject p, final String trader, final OnTradeClick onClick) {
        final LinearLayout card = cardShell();
        double mark = p.optDouble("mark", Double.NaN);
        double liq = p.optDouble("liq_px", Double.NaN);
        double lev = p.optDouble("lever", 0);
        double pv = p.optDouble("position_value", 0);
        double upl = p.optDouble("upl", 0);
        double roe = p.optDouble("roe", Double.NaN);
        boolean isLong = "long".equals(p.optString("side", ""));

        LinearLayout row = h();
        row.addView(tv(p.optString("symbol", ""), 17, t.c(R.color.text_primary), Typeface.BOLD));
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-2, -2);
        slp.setMargins((int) t.dp(6), 0, 0, 0);
        TextView sub = tv("PERP", 12, t.c(R.color.text_dim), Typeface.NORMAL);
        sub.setLayoutParams(slp);
        row.addView(sub);
        TextView badge = pill((isLong ? "多" : "空") + " · " + (lev > 0 ? String.format("%.0fx", lev) : "—"),
                isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                isLong ? t.c(R.color.up) : t.c(R.color.down), 12);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-2, -2);
        blp.setMargins((int) t.dp(8), 0, 0, 0);
        badge.setLayoutParams(blp);
        row.addView(badge);
        if (!Double.isNaN(mark) && !Double.isNaN(liq) && mark > 0) {
            TextView dist = tv(String.format("距强平 %.1f%%", Math.abs(mark - liq) / mark * 100),
                    12, t.c(R.color.text_dim), Typeface.NORMAL);
            LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(-2, -2, 1f);
            dlp.gravity = Gravity.RIGHT;
            dist.setLayoutParams(dlp);
            dist.setGravity(Gravity.RIGHT);
            row.addView(dist);
        }
        card.addView(row);

        card.addView(metricGrid(new String[][]{
                {"开仓价", "$" + Theme.fmtPrice(p.optDouble("entry", Double.NaN))},
                {"标记价", "$" + Theme.fmtPrice(mark)},
                {"仓位价值", "$" + Theme.fmtUsd(pv)},
                {"保证金", "$" + Theme.fmtUsd(lev > 0 ? pv / lev : 0)},
        }));

        card.addView(divider());
        LinearLayout pnl = h();
        boolean up = upl >= 0;
        pnl.addView(tv("未实现盈亏  ", 12, t.c(R.color.text_dim), Typeface.NORMAL));
        pnl.addView(tv(Theme.fmtPnl(upl), 17, up ? t.c(R.color.up) : t.c(R.color.down), Typeface.BOLD));
        if (!Double.isNaN(roe)) {
            addGap(pnl, 6);
            pnl.addView(pill((roe >= 0 ? "+" : "") + String.format("%.1f", roe) + "%",
                    up ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                    up ? t.c(R.color.up) : t.c(R.color.down), 12));
        }
        if (!Double.isNaN(liq)) {
            TextView lq = tv("强平 $" + Theme.fmtPrice(liq), 11.5f, t.c(R.color.amber), Typeface.BOLD);
            lq.setLayoutParams(new LinearLayout.LayoutParams(-2, -2, 1f));
            lq.setGravity(Gravity.RIGHT);
            pnl.addView(lq);
        }
        card.addView(pnl);
        // 距强平进度条（v1.11，琥珀条：越短越接近强平）
        if (!Double.isNaN(mark) && !Double.isNaN(liq) && mark > 0) {
            double dist = Math.abs(mark - liq) / mark * 100;
            LinearLayout lr = h();
            LinearLayout.LayoutParams lrlp = new LinearLayout.LayoutParams(-1, (int) t.dp(14));
            lrlp.setMargins(0, (int) t.dp(10), 0, 0);
            lr.setLayoutParams(lrlp);
            lr.setGravity(Gravity.CENTER_VERTICAL);
            lr.addView(tv("距强平", 11.5f, t.c(R.color.text_dim), Typeface.NORMAL));
            LinearLayout bar = new LinearLayout(ctx);
            bar.setOrientation(LinearLayout.HORIZONTAL);
            bar.setBackground(t.rounded(t.c(R.color.bg_elev), 99f));
            LinearLayout.LayoutParams barlp = new LinearLayout.LayoutParams(0, (int) t.dp(5), 1f);
            barlp.setMargins((int) t.dp(8), 0, (int) t.dp(8), 0);
            bar.setLayoutParams(barlp);
            float fw = (float) Math.min(100, Math.max(2, dist));
            View fill = new View(ctx);
            fill.setBackground(t.rounded(t.c(R.color.amber), 99f));
            bar.addView(fill, new LinearLayout.LayoutParams(0, -1, fw));
            bar.addView(new View(ctx), new LinearLayout.LayoutParams(0, -1, 100f - fw));
            lr.addView(bar);
            lr.addView(tv(String.format("%.1f%%", dist), 11.5f, t.c(R.color.amber), Typeface.BOLD));
            card.addView(lr);
        }
        card.setOnClickListener(v -> { if (onClick != null) onClick.onTrade(p); });
        return card;
    }

    private View metricGrid(String[][] cells) {
        LinearLayout grid = new LinearLayout(ctx);
        grid.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams glp = new LinearLayout.LayoutParams(-1, -2);
        glp.setMargins(0, (int) t.dp(10), 0, 0);
        grid.setLayoutParams(glp);
        LinearLayout row = null;
        for (int i = 0; i < cells.length; i++) {
            if (i % 2 == 0) {
                row = h();
                LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
                if (i > 0) rlp.setMargins(0, (int) t.dp(6), 0, 0);
                row.setLayoutParams(rlp);
                grid.addView(row);
            }
            LinearLayout cell = new LinearLayout(ctx);
            cell.setOrientation(LinearLayout.VERTICAL);
            cell.setBackground(t.rounded(t.c(R.color.bg_elev), 9f));
            cell.setPadding((int) t.dp(10), (int) t.dp(7), (int) t.dp(10), (int) t.dp(7));
            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(0, -2, 1f);
            if (i % 2 == 0) clp.setMargins(0, 0, (int) t.dp(3), 0);
            else clp.setMargins((int) t.dp(3), 0, 0, 0);
            cell.setLayoutParams(clp);
            cell.addView(tv(cells[i][0], 11.5f, t.c(R.color.text_dim), Typeface.NORMAL));
            TextView v = tv(cells[i][1], 13, t.c(R.color.text_primary), Typeface.BOLD);
            v.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
            LinearLayout.LayoutParams vlp = new LinearLayout.LayoutParams(-2, -2);
            vlp.setMargins(0, (int) t.dp(3), 0, 0);
            v.setLayoutParams(vlp);
            cell.addView(v);
            row.addView(cell);
        }
        return grid;
    }

    private void addGap(LinearLayout row, int dp) {
        View g = new View(ctx);
        row.addView(g, (int) t.dp(dp), 1);
    }

    /** 推文链接绝对化（srv permalink 可能是相对路径）。 */
    private static String absTweetUrl(JSONObject c) {
        String u = c.optString("tweet_url", c.optString("link", ""));
        if (u.startsWith("/")) return "https://x.com" + u;
        return u.isEmpty() ? "https://x.com" : u;
    }

    /** 推特式图片网格：圆角 12dp、缝 4dp；点击进全屏查看器（可左右翻页）。 */
    private View mediaGrid(final java.util.List<String> urls) {
        final int n = urls.size();
        final int GAP = (int) t.dp(4);
        android.widget.ImageView[] cells = new android.widget.ImageView[n];
        final String[] bigArr = new String[n];
        for (int i = 0; i < n; i++) {
            bigArr[i] = urls.get(i) + ":large";
            android.widget.ImageView iv = new android.widget.ImageView(ctx);
            iv.setScaleType(android.widget.ImageView.ScaleType.CENTER_CROP);
            iv.setBackground(t.rounded(t.c(R.color.bg_elev), 12f));
            iv.setClipToOutline(true);
            final int idx = i;
            iv.setOnClickListener(v -> showImageZoom(bigArr, idx));
            Img.load(iv, urls.get(i));
            cells[i] = iv;
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, (int) t.dp(8), 0, 0);
        if (n == 1) {
            LinearLayout box = new LinearLayout(ctx);
            box.setOrientation(LinearLayout.VERTICAL);
            box.setLayoutParams(lp);
            cells[0].setLayoutParams(new LinearLayout.LayoutParams(-1, (int) t.dp(200)));
            box.addView(cells[0]);
            return box;
        }
        if (n == 2 || n == 4) {
            LinearLayout box = new LinearLayout(ctx);
            box.setOrientation(LinearLayout.VERTICAL);
            box.setLayoutParams(lp);
            int rows = n == 2 ? 1 : 2;
            int k = 0;
            for (int r = 0; r < rows; r++) {
                LinearLayout row = h();
                for (int cix = 0; cix < 2; cix++) {
                    LinearLayout.LayoutParams cl = new LinearLayout.LayoutParams(0, (int) t.dp(150), 1f);
                    if (cix == 1) cl.setMargins(GAP, 0, 0, 0);
                    if (r == 1) cl.topMargin = GAP;
                    cells[k].setLayoutParams(cl);
                    row.addView(cells[k]);
                    k++;
                }
                box.addView(row);
            }
            return box;
        }
        // n == 3：左大图 + 右两小
        LinearLayout box = h();
        box.setLayoutParams(lp);
        cells[0].setLayoutParams(new LinearLayout.LayoutParams(0, (int) t.dp(304), 1f));
        box.addView(cells[0]);
        LinearLayout right = new LinearLayout(ctx);
        right.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams rightLp = new LinearLayout.LayoutParams(0, (int) t.dp(304), 1f);
        rightLp.setMargins(GAP, 0, 0, 0);
        right.setLayoutParams(rightLp);
        for (int i = 1; i < 3; i++) {
            LinearLayout.LayoutParams cl = new LinearLayout.LayoutParams(-1, 0, 1f);
            if (i == 2) cl.topMargin = GAP;
            cells[i].setLayoutParams(cl);
            right.addView(cells[i]);
        }
        box.addView(right);
        return box;
    }

    /** 图片 App 内全屏查看器（仿推特）：黑底、左右滑翻页、捏合缩放、双击放大、下滑/单击关闭、页码指示。 */
    private void showImageZoom(final String[] urls, final int start) {
        final android.app.Dialog d = new android.app.Dialog(
                ctx, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        android.widget.FrameLayout root = new android.widget.FrameLayout(ctx);
        final ZoomView iv = new ZoomView(ctx);
        root.addView(iv, new android.widget.FrameLayout.LayoutParams(-1, -1));
        final TextView counter = tv("", 13, android.graphics.Color.WHITE, Typeface.BOLD);
        android.graphics.drawable.GradientDrawable pillBg = new android.graphics.drawable.GradientDrawable();
        pillBg.setColor(0x88000000);
        pillBg.setCornerRadius(99f);
        counter.setBackground(pillBg);
        int cp = (int) t.dp(10);
        counter.setPadding(cp * 2, (int) t.dp(4), cp * 2, (int) t.dp(4));
        android.widget.FrameLayout.LayoutParams flp = new android.widget.FrameLayout.LayoutParams(-2, -2);
        flp.gravity = android.view.Gravity.TOP | android.view.Gravity.END;
        flp.setMargins(0, (int) t.dp(40), (int) t.dp(16), 0);
        counter.setLayoutParams(flp);
        root.addView(counter);
        d.setContentView(root);

        final int[] cur = {Math.max(0, Math.min(start, urls.length - 1))};
        final Runnable[] loadCur = new Runnable[1];
        loadCur[0] = () -> {
            iv.reset();
            counter.setText((cur[0] + 1) + " / " + urls.length);
            Img.load(iv, urls[cur[0]]);
            iv.postDelayed(iv::fitBase, 150);
        };
        iv.setOnTapClose(d::dismiss);
        iv.setOnSwipeClose(d::dismiss);
        iv.setOnPageNext(() -> { if (cur[0] < urls.length - 1) { cur[0]++; loadCur[0].run(); } });
        iv.setOnPagePrev(() -> { if (cur[0] > 0) { cur[0]--; loadCur[0].run(); } });
        d.setOnShowListener(dialog -> iv.postDelayed(loadCur[0], 60));
        d.show();
    }

    /** 图片 App 内全屏放大（捏合缩放/双击放大/拖动，单击关闭）。 */
    private void showImageZoomLegacy(String url) {
        final android.app.Dialog d = new android.app.Dialog(
                ctx, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        final ZoomView iv = new ZoomView(ctx);
        d.setContentView(iv);
        iv.setOnTapClose(d::dismiss);
        d.setOnShowListener(dialog -> iv.postDelayed(() -> {
            Img.load(iv, url);
            iv.postDelayed(iv::fitBase, 120);
        }, 30));
        d.show();
    }

    private static String fmtNum(int v) {
        if (v >= 1_000_000) return String.format("%.1fM", v / 1e6);
        if (v >= 1_000) return String.format("%.1fK", v / 1e3);
        return String.valueOf(v);
    }

    private void openUrl(String url) {
        if (url == null || url.isEmpty()) return;
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(i);
        } catch (Exception ignored) {
        }
    }
}
