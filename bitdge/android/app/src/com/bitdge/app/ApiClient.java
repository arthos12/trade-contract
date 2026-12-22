package com.bitdge.app;

import android.content.Context;
import android.net.Uri;
import android.content.SharedPreferences;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** 服务端 API 客户端：只读 REST，30s 超时，全部 try/catch。 */
public class ApiClient {

    private static final String TAG = "BitdgeApi";
    private static final int TIMEOUT = 30000;

    private final String base;

    public ApiClient(Context ctx) {
        SharedPreferences sp = ctx.getSharedPreferences("bitdge", Context.MODE_PRIVATE);
        this.base = sp.getString("api_base", ctx.getString(R.string.default_api_base))
                .replaceAll("/+$", "");
    }

    public String getBase() { return base; }

    private JSONObject get(String path) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
        c.setConnectTimeout(TIMEOUT);
        c.setReadTimeout(TIMEOUT);
        c.setRequestProperty("Accept", "application/json");
        int code = c.getResponseCode();
        BufferedReader r = new BufferedReader(new InputStreamReader(
                code < 400 ? c.getInputStream() : c.getErrorStream(), StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = r.readLine()) != null) sb.append(line);
        r.close();
        c.disconnect();
        if (code >= 400) throw new RuntimeException("HTTP " + code + ": " + sb);
        return new JSONObject(sb.toString());
    }

    /** 信号（聚合）；旧服务端无 /api/signals 时回退 /api/alerts。 */
    public JSONObject signals(int limit) {
        try { return get("/api/signals?limit=" + limit); }
        catch (Exception e) {
            Log.w(TAG, "signals: " + e.getMessage());
            return alerts(limit);
        }
    }

    /** 合约面板数据（持仓 + 逐笔成交）。 */
    public JSONObject perp(String name) {
        try { return get("/api/perp/" + Uri.encode(name)); }
        catch (Exception e) { Log.w(TAG, "perp: " + e.getMessage()); return null; }
    }

    /** 通用写请求：返回 HTTP 状态码，响应 JSON 写入 out（可空）。网络异常返回 -1。 */
    public int request(String method, String path, JSONObject body, StringBuilder out) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
            c.setRequestMethod(method);
            c.setConnectTimeout(TIMEOUT);
            c.setReadTimeout(TIMEOUT);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("Content-Type", "application/json");
            if (body != null) {
                c.setDoOutput(true);
                c.getOutputStream().write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
            int code = c.getResponseCode();
            BufferedReader r = new BufferedReader(new InputStreamReader(
                    code < 400 ? c.getInputStream() : c.getErrorStream(), StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = r.readLine()) != null) sb.append(line);
            r.close();
            c.disconnect();
            if (out != null) {
                try { out.append(sb); } catch (Exception ignored) {}
            }
            return code;
        } catch (Exception e) {
            Log.w(TAG, method + " " + path + ": " + e.getMessage());
            return -1;
        }
    }

    /** 管理员请求：带 X-Admin-Token（口令只存内存会话，不落盘）。 */
    public int adminRequest(String method, String path, JSONObject body, String token, StringBuilder out) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
            c.setRequestMethod(method);
            c.setConnectTimeout(TIMEOUT);
            c.setReadTimeout(TIMEOUT);
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("Content-Type", "application/json");
            c.setRequestProperty("X-Admin-Token", token == null ? "" : token);
            if (body != null) {
                c.setDoOutput(true);
                c.getOutputStream().write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
            int code = c.getResponseCode();
            BufferedReader r = new BufferedReader(new InputStreamReader(
                    code < 400 ? c.getInputStream() : c.getErrorStream(), StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = r.readLine()) != null) sb.append(line);
            r.close();
            c.disconnect();
            if (out != null) {
                try { out.append(sb); } catch (Exception ignored) {}
            }
            return code;
        } catch (Exception e) {
            Log.w(TAG, method + " " + path + ": " + e.getMessage());
            return -1;
        }
    }

    public JSONObject feed(String type, int limit) {
        try { return get("/api/feed?type=" + type + "&limit=" + limit); }
        catch (Exception e) { Log.w(TAG, "feed: " + e.getMessage()); return null; }
    }

    public JSONObject alerts(int limit) {
        try { return get("/api/alerts?limit=" + limit); }
        catch (Exception e) { Log.w(TAG, "alerts: " + e.getMessage()); return null; }
    }

    public JSONObject watchlist() {
        try { return get("/api/watchlist"); }
        catch (Exception e) { Log.w(TAG, "watchlist: " + e.getMessage()); return null; }
    }

    public JSONObject aiInsight() {
        try { return get("/api/ai-insight"); }
        catch (Exception e) { Log.w(TAG, "ai: " + e.getMessage()); return null; }
    }

    public static JSONArray optArr(JSONObject o, String k) {
        if (o == null) return new JSONArray();
        return o.optJSONArray(k) != null ? o.optJSONArray(k) : new JSONArray();
    }

    public static JSONObject optObj(JSONObject o, String k) {
        return o != null ? o.optJSONObject(k) : null;
    }
}
