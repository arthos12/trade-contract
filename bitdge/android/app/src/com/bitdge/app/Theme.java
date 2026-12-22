package com.bitdge.app;

import android.content.Context;

import org.json.JSONObject;
import android.content.res.Resources;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.text.Spannable;
import android.text.SpannableString;
import android.text.style.ForegroundColorSpan;
import android.text.style.StyleSpan;
import android.graphics.Typeface;
import android.widget.TextView;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 设计 token 工具：颜色、圆角底、$代币高亮、时间缩写。 */
public class Theme {
    private final Resources r;
    public Theme(Context ctx) { this.r = ctx.getResources(); }

    public int c(int id) { return r.getColor(id); }

    public GradientDrawable rounded(int color, float radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    public GradientDrawable roundedStroke(int bg, int stroke, float radiusDp, float wDp) {
        GradientDrawable g = rounded(bg, radiusDp);
        g.setStroke((int) dp(wDp), stroke);
        return g;
    }

    public GradientDrawable pill(int color) { return rounded(color, 99f); }

    public GradientDrawable brandGrad() {
        GradientDrawable g = new GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                new int[]{c(R.color.grad_indigo_a), c(R.color.grad_indigo_b)});
        g.setCornerRadius(dp(9f));
        return g;
    }

    public float dp(float v) {
        return v * r.getDisplayMetrics().density;
    }

    private static final Pattern CASH = Pattern.compile("\\$([A-Za-z][A-Za-z0-9]{1,9})");

    /** 推文正文：$代币 用 indigo 加粗高亮 */
    public void tweetText(TextView tv, String text) {
        if (text == null) text = "";
        SpannableString s = new SpannableString(text);
        Matcher m = CASH.matcher(text);
        while (m.find()) {
            s.setSpan(new ForegroundColorSpan(c(R.color.indigo)), m.start(), m.end(),
                    Spannable.SPAN_EXCLUSIVE_EXCLUSIVE);
            s.setSpan(new StyleSpan(Typeface.BOLD), m.start(), m.end(),
                    Spannable.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        tv.setText(s);
    }

    public static String timeAgo(long tsSec) {
        long d = System.currentTimeMillis() / 1000 - tsSec;
        if (d < 60) return Math.max(1, d) + " 秒前";
        if (d < 3600) return d / 60 + " 分钟前";
        if (d < 86400) return d / 3600 + " 小时前";
        return d / 86400 + " 天前";
    }

    /** 红线 4.1：全站北京时间 UTC+8 精确到分钟，禁相对时间。 */
    public static String fmtTime(long tsSec) {
        try {
            java.text.SimpleDateFormat f =
                    new java.text.SimpleDateFormat("MM-dd HH:mm", java.util.Locale.US);
            f.setTimeZone(java.util.TimeZone.getTimeZone("GMT+8"));
            return f.format(new java.util.Date(tsSec * 1000L));
        } catch (Exception e) {
            return "";
        }
    }

    /** 卡片时间：优先用服务端 time 字段（ISO8601 +08:00），截取到分钟。 */
    public static String cardTime(JSONObject c) {
        String t = c != null ? c.optString("time", "") : "";
        if (!t.isEmpty()) {
            // "2026-12-23 00:16+08:00" -> "12-23 00:16"
            return t.length() >= 16 ? t.substring(5, 16) : t;
        }
        return fmtTime(c != null ? c.optLong("ts", 0) : 0);
    }

    public static String fmtPrice(double v) {
        if (Math.abs(v) >= 1000) return String.format("%,.0f", v);
        if (Math.abs(v) >= 1) return String.format("%,.2f", v);
        return String.format("%.5f", v);
    }

    public static String fmtUsd(double v) {
        double a = Math.abs(v);
        if (a >= 1e8) return String.format("%.2f 亿", v / 1e8);
        if (a >= 1e4) return String.format("%.1f 万", v / 1e4);
        if (a >= 1000) return String.format("%.1fK", v / 1e3);
        return String.format("%.0f", v);
    }

    public static String fmtPnl(double v) {
        return (v >= 0 ? "+$" : "-$") + fmtUsd(Math.abs(v));
    }

    public static String shortAddr(String a) {
        if (a == null) return "";
        if (a.matches("0x[0-9a-fA-F]+") && a.length() > 12) return a.substring(0, 6) + "…" + a.substring(a.length() - 4);
        return a.length() > 12 ? a.substring(0, 10) + "…" : a;
    }

    public static int hashSeed(String s) {
        int h = 0;
        if (s != null) for (int i = 0; i < s.length(); i++) h = (h * 31 + s.charAt(i)) & 0x7fffffff;
        return h;
    }

    /** 头像渐变（avatarClass 四色轮换） */
    public GradientDrawable avatarBg(String seed) {
        int[][] grads = {
                {Color.parseColor("#6366f1"), Color.parseColor("#8b5cf6")},
                {Color.parseColor("#0ea5e9"), Color.parseColor("#3b82f6")},
                {Color.parseColor("#f59e0b"), Color.parseColor("#f97316")},
                {Color.parseColor("#a78bfa"), Color.parseColor("#7c3aed")},
        };
        int[] g = grads[hashSeed(seed) % 4];
        GradientDrawable d = new GradientDrawable(GradientDrawable.Orientation.TL_BR, g);
        d.setShape(GradientDrawable.OVAL);
        return d;
    }
}
