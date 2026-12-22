package com.bitdge.app;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.widget.ImageView;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** 零依赖图片加载：线程池 + 内存缓存 + 尺寸采样（推文媒体/头像用）。 */
public class Img {

    private static final ExecutorService pool = Executors.newFixedThreadPool(3);
    private static final Map<String, Bitmap> cache = new HashMap<>();

    public static void load(ImageView iv, String url) {
        if (url == null || url.isEmpty()) return;
        iv.setTag(url);
        Bitmap cached = cache.get(url);
        if (cached != null && !cached.isRecycled()) {
            iv.setImageBitmap(cached);
            return;
        }
        pool.execute(() -> {
            try {
                BitmapFactory.Options bounds = new BitmapFactory.Options();
                bounds.inJustDecodeBounds = true;
                HttpURLConnection c1 = (HttpURLConnection) new URL(url).openConnection();
                c1.setConnectTimeout(15000);
                c1.setReadTimeout(15000);
                c1.setRequestProperty("User-Agent", "Mozilla/5.0");
                InputStream in1 = c1.getInputStream();
                BitmapFactory.decodeStream(in1, null, bounds);
                in1.close();
                c1.disconnect();
                int sample = Math.max(1, bounds.outWidth / 800);

                BitmapFactory.Options opts = new BitmapFactory.Options();
                opts.inSampleSize = sample;
                HttpURLConnection c2 = (HttpURLConnection) new URL(url).openConnection();
                c2.setConnectTimeout(15000);
                c2.setReadTimeout(15000);
                c2.setRequestProperty("User-Agent", "Mozilla/5.0");
                Bitmap bmp = BitmapFactory.decodeStream(c2.getInputStream(), null, opts);
                c2.disconnect();
                if (bmp == null) return;
                cache.put(url, bmp);
                iv.post(() -> {
                    if (url.equals(iv.getTag())) iv.setImageBitmap(bmp);
                });
            } catch (Exception ignored) {
            }
        });
    }
}
