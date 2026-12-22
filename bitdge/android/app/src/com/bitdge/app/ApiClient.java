package com.bitdge.app;

import android.content.Context;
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

    /** 通用写请求（POST/PATCH/DELETE）。出错抛 RuntimeException，message = 服务端 error 码。 */
    private JSONObject req(String method, String path, JSONObject body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
        c.setConnectTimeout(TIMEOUT);
        c.setReadTimeout(TIMEOUT);
        c.setRequestMethod(method);
        c.setRequestProperty("Accept", "application/json");
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            c.getOutputStream().write(body.toString().getBytes(StandardCharsets.UTF_8));
        }
        int code = c.getResponseCode();
        if (code == 204) { c.disconnect(); return new JSONObject(); }
        BufferedReader r = new BufferedReader(new InputStreamReader(
                code < 400 ? c.getInputStream() : c.getErrorStream(), StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = r.readLine()) != null) sb.append(line);
        r.close();
        c.disconnect();
        if (code >= 400) {
            String msg = "HTTP " + code;
            try {
                String e = new JSONObject(sb.toString()).optString("error");
                if (!e.isEmpty()) msg = e;
            } catch (Exception ignored) { }
            throw new RuntimeException(msg);
        }
        return new JSONObject(sb.toString());
    }

    /** 识别推特账号（预览，无副作用）。 */
    public JSONObject identifyKol(String url) throws Exception {
        return req("POST", "/api/kols/identify", new JSONObject().put("url", url));
    }

    public JSONObject addKol(String url) throws Exception {
        JSONObject b = new JSONObject();
        b.put("type", "kol");
        b.put("url", url);
        return req("POST", "/api/watchlist", b);
    }

    public JSONObject patchKol(String id, String alias, String url, boolean enabled) throws Exception {
        JSONObject b = new JSONObject();
        if (alias != null) b.put("alias", alias);
        if (url != null) b.put("url", url);
        b.put("enabled", enabled);
        return req("PATCH", "/api/watchlist/" + id, b);
    }

    public JSONObject deleteKol(String id) throws Exception {
        return req("DELETE", "/api/watchlist/" + id, null);
    }

    public static JSONArray optArr(JSONObject o, String k) {
        if (o == null) return new JSONArray();
        return o.optJSONArray(k) != null ? o.optJSONArray(k) : new JSONArray();
    }

    public static JSONObject optObj(JSONObject o, String k) {
        return o != null ? o.optJSONObject(k) : null;
    }
}
