package com.bitdge.app;

import android.app.Activity;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

/** 屏5：开单详情（关键字段 + AI 研判 + 操作时间线由服务端 /api/feed 同交易员事件构成）。 */
public class TradeDetailActivity extends Activity {

    static JSONObject card;        // 由动态流点击进入时传入
    static String aiHeadline = "";

    private Theme t;
    private Widgets w;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        t = new Theme(this);
        w = new Widgets(this);

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(t.c(R.color.bg_base));

        // 顶栏：返回 + 标题
        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        TextView back = w.tv("‹", 26, t.c(R.color.text_primary), Typeface.BOLD);
        back.setOnClickListener(v -> finish());
        top.addView(back);
        TextView title = w.tv("开单详情", 17, t.c(R.color.text_primary), Typeface.BOLD);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-2, -2, 1f);
        tlp.setMargins((int) t.dp(12), 0, 0, 0);
        title.setLayoutParams(tlp);
        top.addView(title);
        page.addView(top);

        ScrollView sv = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(24));

        if (card == null) {
            TextView empty = w.tv("无详情数据", 14, t.c(R.color.text_dim), Typeface.NORMAL);
            empty.setGravity(Gravity.CENTER);
            body.addView(empty, new LinearLayout.LayoutParams(-1, (int) t.dp(120)));
        } else {
            body.addView(detail());
        }
        sv.addView(body);
        page.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));
        setContentView(page);
    }

    private View detail() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);

        // 头部：交易员 + 方向
        LinearLayout hd = w.h();
        String trader = card.optString("trader", "");
        TextView av = w.tv(trader.isEmpty() ? "?" : trader.substring(0, 1), 15, t.c(R.color.white), Typeface.BOLD);
        av.setGravity(Gravity.CENTER);
        av.setBackground(t.avatarBg(trader));
        hd.addView(av, (int) t.dp(42), (int) t.dp(42));
        LinearLayout who = new LinearLayout(this);
        who.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams wlp = new LinearLayout.LayoutParams(0, -2, 1f);
        wlp.setMargins((int) t.dp(10), 0, (int) t.dp(8), 0);
        who.setLayoutParams(wlp);
        who.addView(w.tv(trader, 14, t.c(R.color.text_primary), Typeface.BOLD));
        who.addView(w.tv(Theme.shortAddr(card.optString("address", "")) + " · " +
                card.optString("platform", ""), 11, t.c(R.color.text_dim), Typeface.NORMAL));
        hd.addView(who);
        boolean isLong = "long".equals(card.optString("side"));
        TextView badge = w.tv((isLong ? "开多" : "开空") + " " + card.optString("lever", "") + "x",
                12, isLong ? t.c(R.color.up) : t.c(R.color.down), Typeface.BOLD);
        badge.setBackground(t.roundedStroke(
                isLong ? t.c(R.color.up_bg) : t.c(R.color.down_bg),
                isLong ? t.c(R.color.up) : t.c(R.color.down), 7f, 1f));
        badge.setPadding((int) t.dp(10), (int) t.dp(4), (int) t.dp(10), (int) t.dp(4));
        hd.addView(badge);
        box.addView(hd);

        // 币种大标题
        TextView coin = w.tv(card.optString("symbol", "") + "  ", 26, t.c(R.color.text_primary), Typeface.BOLD);
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-2, -2);
        clp.setMargins(0, (int) t.dp(14), 0, (int) t.dp(12));
        coin.setLayoutParams(clp);
        box.addView(coin);

        // 2 列字段格
        double upl = card.optDouble("upl", 0);
        boolean up = upl >= 0;
        double lev = card.optDouble("lever", Double.NaN);
        double pv = card.optDouble("position_value", 0);
        double margin = !Double.isNaN(lev) && lev > 0 ? pv / lev : 0;
        String[][] cells = {
                {"开仓价", "$" + Theme.fmtPrice(card.optDouble("entry", Double.NaN))},
                {"标记价", "$" + Theme.fmtPrice(card.optDouble("mark", Double.NaN))},
                {"仓位价值", "$" + Theme.fmtUsd(pv)},
                {"保证金", margin > 0 ? "$" + Theme.fmtUsd(margin) : "—"},
                {"强平价", "$" + Theme.fmtPrice(card.optDouble("liq_px", Double.NaN))},
                {"未实现盈亏", Theme.fmtPnl(upl)},
        };
        LinearLayout grid = new LinearLayout(this);
        grid.setOrientation(LinearLayout.VERTICAL);
        LinearLayout row = null;
        for (int i = 0; i < cells.length; i++) {
            if (i % 2 == 0) {
                row = w.h();
                if (i > 0) {
                    LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
                    rlp.setMargins(0, (int) t.dp(9), 0, 0);
                    row.setLayoutParams(rlp);
                }
                grid.addView(row);
            }
            LinearLayout cell = new LinearLayout(this);
            cell.setOrientation(LinearLayout.VERTICAL);
            cell.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 12f, 1f));
            cell.setPadding((int) t.dp(13), (int) t.dp(11), (int) t.dp(13), (int) t.dp(11));
            LinearLayout.LayoutParams celp = new LinearLayout.LayoutParams(0, -2, 1f);
            if (i % 2 == 0) celp.setMargins(0, 0, (int) t.dp(4), 0);
            else celp.setMargins((int) t.dp(4), 0, 0, 0);
            cell.setLayoutParams(celp);
            cell.addView(w.tv(cells[i][0], 12, t.c(R.color.text_dim), Typeface.NORMAL));
            TextView v = w.tv(cells[i][1], 16, t.c(R.color.text_primary), Typeface.BOLD);
            v.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
            LinearLayout.LayoutParams vlp = new LinearLayout.LayoutParams(-2, -2);
            vlp.setMargins(0, (int) t.dp(5), 0, 0);
            v.setLayoutParams(vlp);
            if (i == cells.length - 1) v.setTextColor(up ? t.c(R.color.up) : t.c(R.color.down));
            if ("强平价".equals(cells[i][0])) v.setTextColor(t.c(R.color.amber));
            cell.addView(v);
            row.addView(cell);
        }
        box.addView(grid);

        // AI 研判
        if (!aiHeadline.isEmpty()) {
            LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(-1, -2);
            alp.setMargins(0, (int) t.dp(14), 0, 0);
            LinearLayout ai = w.aiBar("AI 研判：" + aiHeadline);
            ai.setLayoutParams(alp);
            box.addView(ai);
        }

        // 说明
        LinearLayout.LayoutParams nlp = new LinearLayout.LayoutParams(-1, -2);
        nlp.setMargins(0, (int) t.dp(14), 0, 0);
        TextView note = w.tv("时间均为北京时间 UTC+8；推文为原文发布时间，开单 / 成交取 Hyperliquid 时间。操作时间线见动态流中该交易员的成交 / 加减仓卡片。",
                12, t.c(R.color.text_dim), Typeface.NORMAL);
        note.setLayoutParams(nlp);
        box.addView(note);
        return box;
    }
}
