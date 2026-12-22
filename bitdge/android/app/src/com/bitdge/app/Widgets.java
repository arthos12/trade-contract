package com.bitdge.app;

import android.content.Context;
import android.graphics.Typeface;
import android.util.TypedValue;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

/** 通用小组件构建器：顶栏品牌、AI 条、筛选 chip。 */
public class Widgets {

    private final Context ctx;
    private final Theme t;

    public Widgets(Context ctx) {
        this.ctx = ctx;
        this.t = new Theme(ctx);
    }

    public LinearLayout h() {
        LinearLayout l = new LinearLayout(ctx);
        l.setOrientation(LinearLayout.HORIZONTAL);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    public TextView tv(String s, float sp, int color, int style) {
        TextView v = new TextView(ctx);
        v.setText(s);
        v.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        v.setTextColor(color);
        v.setTypeface(Typeface.DEFAULT, style);
        return v;
    }

    /** 品牌标：B logo + BitEdge */
    public LinearLayout brand() {
        LinearLayout b = h();
        TextView logo = tv("B", 16, t.c(R.color.white), Typeface.BOLD);
        logo.setGravity(Gravity.CENTER);
        logo.setBackground(t.brandGrad());
        b.addView(logo, (int) t.dp(30), (int) t.dp(30));
        TextView name = tv("BitEdge", 19, t.c(R.color.text_primary), Typeface.BOLD);
        LinearLayout.LayoutParams nlp = new LinearLayout.LayoutParams(-2, -2);
        nlp.setMargins((int) t.dp(8), 0, 0, 0);
        name.setLayoutParams(nlp);
        b.addView(name);
        return b;
    }

    /** LIVE 圆点标 */
    public TextView live() {
        TextView v = tv("● LIVE", 12, t.c(R.color.down), Typeface.BOLD);
        v.setBackground(t.rounded(t.c(R.color.down_bg), 99f));
        v.setPadding((int) t.dp(9), (int) t.dp(3), (int) t.dp(9), (int) t.dp(3));
        return v;
    }

    /** AI 洞察条（紫） */
    public LinearLayout aiBar(String text) {
        LinearLayout bar = new LinearLayout(ctx);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setBackground(t.roundedStroke(t.c(R.color.violet_bg),
                android.graphics.Color.parseColor("#4da78bfa"), 12f, 1f));
        int pad = (int) t.dp(12);
        bar.setPadding(pad, pad, pad, pad);
        TextView robot = tv("🤖 ", 14, t.c(R.color.violet), Typeface.NORMAL);
        bar.addView(robot);
        TextView body = tv(text, 13, t.c(R.color.text_secondary), Typeface.NORMAL);
        body.setLineSpacing(0, 1.5f);
        bar.addView(body, new LinearLayout.LayoutParams(0, -2, 1f));
        return bar;
    }

    /** 页面标题块（屏2/3/4 的 page-hd） */
    public LinearLayout pageHeader(String title, String sub) {
        LinearLayout box = new LinearLayout(ctx);
        box.setOrientation(LinearLayout.VERTICAL);
        box.addView(tv(title, 22, t.c(R.color.text_primary), Typeface.BOLD));
        if (sub != null && !sub.isEmpty()) {
            TextView s = tv(sub, 13, t.c(R.color.text_dim), Typeface.NORMAL);
            LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-2, -2);
            slp.setMargins(0, (int) t.dp(3), 0, 0);
            s.setLayoutParams(slp);
            box.addView(s);
        }
        return box;
    }

    /** 分组标题（🐦 推特 KOL (3)） */
    public TextView groupTitle(String icon, String title, int count) {
        TextView g = tv(icon + " " + title, 13, t.c(R.color.text_dim), Typeface.BOLD);
        String c = "  " + count;
        g.setText(icon + " " + title + c);
        return g;
    }
}
