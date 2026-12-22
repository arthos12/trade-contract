package com.bitdge.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Outline;
import android.graphics.Typeface;
import android.os.Handler;
import android.os.Looper;
import android.util.LruCache;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.TextView;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * KOL 头像加载（需求 v1.7）：真实头像来自推特采集资料 avatar 字段。
 * 底图 = 首字母渐变圆（离线/加载失败兜底），上层 ImageView 覆盖真实头像，加载成功才显示。
 */
public final class AvatarLoader {

    private static final LruCache<String, Bitmap> CACHE = new LruCache<>(64);
    private static final ExecutorService POOL = Executors.newFixedThreadPool(3);
    private static final Handler UI = new Handler(Looper.getMainLooper());

    private AvatarLoader() {}

    /** 构建头像容器：首字母渐变底 + 网络头像（url 为空 / 失败时只显示首字母）。 */
    public static FrameLayout avatar(Context ctx, Theme t, String seed, String url,
                                     float sizeDp, float textSp) {
        int px = (int) t.dp(sizeDp);
        FrameLayout box = new FrameLayout(ctx);

        TextView letter = new TextView(ctx);
        letter.setText(seed == null || seed.isEmpty() ? "?" : seed.substring(0, 1));
        letter.setTextSize(TypedValue.COMPLEX_UNIT_SP, textSp);
        letter.setTextColor(t.c(R.color.white));
        letter.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        letter.setGravity(Gravity.CENTER);
        letter.setBackground(t.avatarBg(seed));
        box.addView(letter, new FrameLayout.LayoutParams(px, px));

        ImageView iv = new ImageView(ctx);
        iv.setScaleType(ImageView.ScaleType.CENTER_CROP);
        iv.setVisibility(View.INVISIBLE);
        iv.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View view, Outline outline) {
                outline.setOval(0, 0, view.getWidth(), view.getHeight());
            }
        });
        iv.setClipToOutline(true);
        box.addView(iv, new FrameLayout.LayoutParams(px, px));
        load(iv, url);
        return box;
    }

    /** 后台下载 + 内存缓存；失败静默（露出底图首字母）。 */
    public static void load(final ImageView iv, final String url) {
        if (iv == null || url == null || url.isEmpty()) return;
        Bitmap hit = CACHE.get(url);
        if (hit != null) {
            iv.setImageBitmap(hit);
            iv.setVisibility(View.VISIBLE);
            return;
        }
        POOL.execute(new Runnable() {
            @Override
            public void run() {
                InputStream in = null;
                try {
                    HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                    c.setConnectTimeout(8000);
                    c.setReadTimeout(8000);
                    c.setRequestProperty("User-Agent", "Bitdge/1.0");
                    in = c.getInputStream();
                    final Bitmap bm = BitmapFactory.decodeStream(in);
                    if (bm != null) {
                        CACHE.put(url, bm);
                        UI.post(new Runnable() {
                            @Override
                            public void run() {
                                iv.setImageBitmap(bm);
                                iv.setVisibility(View.VISIBLE);
                            }
                        });
                    }
                } catch (Exception ignored) {
                } finally {
                    try { if (in != null) in.close(); } catch (Exception ignored) {}
                }
            }
        });
    }
}
