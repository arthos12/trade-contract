package com.bitdge.app;

import android.content.Context;
import android.content.Intent;
import android.graphics.Typeface;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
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

    private TextView avatar(String seed, float sizeDp, float textSp) {
        TextView av = tv(seed == null || seed.isEmpty() ? "?" : seed.substring(0, 1), textSp,
                t.c(R.color.white), Typeface.BOLD);
        av.setGravity(Gravity.CENTER);
        av.setBackground(t.avatarBg(seed));
        int px = (int) t.dp(sizeDp);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(px, px);
        av.setLayoutParams(lp);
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
        String avUrl = c.optString("avatar", "");
        if (!avUrl.isEmpty()) {
            android.widget.ImageView av = new android.widget.ImageView(ctx);
            LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams((int) t.dp(36), (int) t.dp(36));
            av.setLayoutParams(alp);
            av.setScaleType(android.widget.ImageView.ScaleType.CENTER_CROP);
            av.setBackground(t.avatarBg(c.optString("screen_name", name)));
            Img.load(av, avUrl);
            hd.addView(av);
        } else {
            hd.addView(avatar(c.optString("screen_name", name), 36, 15));
        }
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

        // 推文图片（点击开原文）
        org.json.JSONArray media = c.optJSONArray("media");
        if (media != null && media.length() > 0) {
            final String tweetUrl = c.optString("tweet_url", c.optString("link", ""));
            for (int i = 0; i < Math.min(media.length(), 4); i++) {
                String murl = media.optJSONObject(i).optString("url", "");
                if (murl.isEmpty()) continue;
                android.widget.ImageView iv = new android.widget.ImageView(ctx);
                iv.setScaleType(android.widget.ImageView.ScaleType.CENTER_CROP);
                LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(-1, (int) t.dp(200));
                mlp.setMargins(0, (int) t.dp(6), 0, 0);
                iv.setLayoutParams(mlp);
                iv.setOnClickListener(v -> openUrl(tweetUrl));
                card.addView(iv);
                Img.load(iv, murl);
            }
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
        hd.addView(avatar(trader, 36, 15));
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
