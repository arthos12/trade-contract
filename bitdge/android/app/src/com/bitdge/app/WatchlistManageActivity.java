package com.bitdge.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * 管理推特 KOL（仅从「我的 → 管理推特 KOL」进入）：
 * 进入需管理员口令（服务端校验 BITDGE_ADMIN_TOKEN）；口令只留本次会话内存，不落盘。
 * 写接口携带 X-Admin-Token：POST/PATCH/DELETE /api/admin/kols*，未配置口令服务端 403。
 */
public class WatchlistManageActivity extends Activity {

    private Theme t;
    private Widgets w;
    private ApiClient api;
    private Handler handler;
    private LinearLayout body;
    private LinearLayout listBox;
    private TextView lockTag;
    private String token = "";   // 仅内存会话，不写 SharedPreferences
    private boolean listLoading = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        t = new Theme(this);
        w = new Widgets(this);
        api = new ApiClient(this);
        handler = new Handler(Looper.getMainLooper());

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(t.c(R.color.bg_base));

        LinearLayout top = w.h();
        top.setPadding((int) t.dp(16), (int) t.dp(12), (int) t.dp(16), (int) t.dp(10));
        TextView back = w.tv("‹", 22, t.c(R.color.text_primary), Typeface.NORMAL);
        back.setOnClickListener(v -> finish());
        top.addView(back);
        TextView title = w.tv("管理 KOL", 17, t.c(R.color.text_primary), Typeface.BOLD);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(-2, -2);
        tlp.setMargins((int) t.dp(10), 0, 0, 0);
        title.setLayoutParams(tlp);
        top.addView(title);
        lockTag = w.tv("🔒 未解锁", 11, t.c(R.color.text_dim), Typeface.BOLD);
        lockTag.setBackground(t.rounded(t.c(R.color.bg_elev), 99f));
        lockTag.setPadding((int) t.dp(8), (int) t.dp(3), (int) t.dp(8), (int) t.dp(3));
        LinearLayout.LayoutParams lpl = new LinearLayout.LayoutParams(-2, -2);
        lpl.gravity = Gravity.RIGHT;
        lockTag.setLayoutParams(new LinearLayout.LayoutParams(-1, -2));
        lockTag.setGravity(Gravity.RIGHT);
        top.addView(lockTag);
        root.addView(top);

        ScrollView sv = new ScrollView(this);
        body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding((int) t.dp(14), 0, (int) t.dp(14), (int) t.dp(24));
        sv.addView(body);
        root.addView(sv, new LinearLayout.LayoutParams(-1, 0, 1f));

        setContentView(root);
        showLock();
    }

    // ---------------------------------------------------------------- 口令解锁

    private void showLock() {
        lockTag.setText("🔒 未解锁");
        lockTag.setTextColor(t.c(R.color.text_dim));
        lockTag.setBackground(t.rounded(t.c(R.color.bg_elev), 99f));
        body.removeAllViews();
        body.addView(w.pageHeader("管理推特 KOL", "仅管理员可添加 / 修改 / 暂停 / 删除"));

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 14f, 1f));
        card.setPadding((int) t.dp(16), (int) t.dp(14), (int) t.dp(16), (int) t.dp(16));
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-1, -2);
        clp.setMargins(0, (int) t.dp(12), 0, 0);
        card.setLayoutParams(clp);

        TextView h = w.tv("管理员验证", 16, t.c(R.color.text_primary), Typeface.BOLD);
        card.addView(h);
        TextView sub = w.tv("输入管理员口令解锁；口令只保留在本次会话内存，不写入本机、不进日志。",
                12.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        sub.setLineSpacing(0, 1.5f);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-1, -2);
        slp.setMargins(0, (int) t.dp(4), 0, (int) t.dp(10));
        sub.setLayoutParams(slp);
        card.addView(sub);

        final EditText input = new EditText(this);
        input.setHint("管理员口令");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setSingleLine(true);
        input.setTextColor(t.c(R.color.text_primary));
        input.setHintTextColor(t.c(R.color.text_dim));
        input.setTextSize(14);
        input.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 10f, 1f));
        input.setPadding((int) t.dp(12), (int) t.dp(10), (int) t.dp(12), (int) t.dp(10));
        card.addView(input);

        TextView btn = w.tv("解锁", 14, t.c(R.color.white), Typeface.BOLD);
        btn.setGravity(Gravity.CENTER);
        btn.setBackground(t.brandGrad());
        btn.setPadding(0, (int) t.dp(11), 0, (int) t.dp(11));
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-1, -2);
        blp.setMargins(0, (int) t.dp(12), 0, 0);
        btn.setLayoutParams(blp);
        btn.setOnClickListener(v -> verify(input.getText().toString().trim()));
        card.addView(btn);
        body.addView(card);

        TextView tip = w.tv("写接口需要服务端配置环境变量 BITDGE_ADMIN_TOKEN；未配置时写能力默认关闭（403），网页端与未解锁设备保持只读。",
                11.5f, t.c(R.color.text_dim), Typeface.NORMAL);
        tip.setLineSpacing(0, 1.55f);
        LinearLayout.LayoutParams tlpp = new LinearLayout.LayoutParams(-1, -2);
        tlpp.setMargins(0, (int) t.dp(12), 0, 0);
        tip.setLayoutParams(tlpp);
        body.addView(tip);
    }

    private void verify(String tk) {
        if (tk.isEmpty()) { Toast.makeText(this, "请输入管理员口令", Toast.LENGTH_SHORT).show(); return; }
        new Thread(() -> {
            StringBuilder out = new StringBuilder();
            int code = api.adminRequest("GET", "/api/admin/ping", null, tk, out);
            runOnUiThread(() -> {
                if (code == 200) {
                    token = tk;           // 仅会话内存
                    showList();
                } else if (code == 401) {
                    Toast.makeText(this, "口令错误", Toast.LENGTH_SHORT).show();
                } else if (code == 403) {
                    Toast.makeText(this, "服务端未开启管理员写能力（未配置 BITDGE_ADMIN_TOKEN）", Toast.LENGTH_LONG).show();
                } else if (code == -1) {
                    Toast.makeText(this, "网络错误，请检查连接", Toast.LENGTH_SHORT).show();
                } else {
                    Toast.makeText(this, "解锁失败（HTTP " + code + "）", Toast.LENGTH_SHORT).show();
                }
            });
        }).start();
    }

    // ---------------------------------------------------------------- 名单管理

    private void showList() {
        lockTag.setText("🔓 管理员");
        lockTag.setTextColor(t.c(R.color.amber));
        lockTag.setBackground(t.rounded(t.c(R.color.amber_bg), 99f));
        body.removeAllViews();
        body.addView(w.pageHeader("推特 KOL", "新增 · 改名 · 暂停 / 删除｜改动即时生效"));

        TextView hint = w.tv("🔒 已通过管理员口令验证（本次会话有效）；写请求携带 X-Admin-Token，服务端校验通过才写入服务器 config.json。",
                12, t.c(R.color.text_secondary), Typeface.NORMAL);
        hint.setLineSpacing(0, 1.5f);
        hint.setBackground(t.roundedStroke(t.c(R.color.violet_bg), t.c(R.color.violet), 12f, 1f));
        hint.setPadding((int) t.dp(12), (int) t.dp(10), (int) t.dp(12), (int) t.dp(10));
        LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(-1, -2);
        hlp.setMargins(0, (int) t.dp(10), 0, (int) t.dp(10));
        hint.setLayoutParams(hlp);
        body.addView(hint);

        TextView add = w.tv("＋ 添加 KOL", 14, t.c(R.color.white), Typeface.BOLD);
        add.setGravity(Gravity.CENTER);
        add.setBackground(t.brandGrad());
        add.setPadding(0, (int) t.dp(12), 0, (int) t.dp(12));
        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(-1, -2);
        alp.setMargins(0, 0, 0, (int) t.dp(10));
        add.setLayoutParams(alp);
        add.setOnClickListener(v -> addDialog());
        body.addView(add);

        listBox = new LinearLayout(this);
        listBox.setOrientation(LinearLayout.VERTICAL);
        body.addView(listBox, new LinearLayout.LayoutParams(-1, -2));
        loadWatchlist();
    }

    private void loadWatchlist() {
        if (listLoading) return;
        listLoading = true;
        new Thread(() -> {
            JSONObject wl = api.watchlist();
            runOnUiThread(() -> {
                listLoading = false;
                render(wl != null ? wl.optJSONArray("kols") : null);
            });
        }).start();
    }

    private void render(JSONArray kols) {
        if (listBox == null) return;
        listBox.removeAllViews();
        if (kols == null || kols.length() == 0) {
            TextView empty = w.tv("暂无监控 KOL，点击上方「添加 KOL」", 13, t.c(R.color.text_dim), Typeface.NORMAL);
            empty.setGravity(Gravity.CENTER);
            listBox.addView(empty, new LinearLayout.LayoutParams(-1, (int) t.dp(100)));
            return;
        }
        for (int i = 0; i < kols.length(); i++) {
            JSONObject k = kols.optJSONObject(i);
            if (k == null) continue;
            listBox.addView(kolRow(k));
        }
    }

    private View kolRow(JSONObject k) {
        LinearLayout row = w.h();
        row.setBackground(t.roundedStroke(t.c(R.color.bg_card), t.c(R.color.border), 13f, 1f));
        int pad = (int) t.dp(10);
        row.setPadding(pad, pad, pad, pad);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(-1, -2);
        rlp.setMargins(0, 0, 0, (int) t.dp(8));
        row.setLayoutParams(rlp);

        String handle = k.optString("screen_name", "");
        String name = k.optString("name", handle);
        FrameLayout av = AvatarLoader.avatar(this, t, handle, k.optString("avatar", ""), 38, 15);
        row.addView(av, (int) t.dp(38), (int) t.dp(38));

        LinearLayout info = new LinearLayout(this);
        info.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(0, -2, 1f);
        ilp.setMargins((int) t.dp(10), 0, (int) t.dp(6), 0);
        info.setLayoutParams(ilp);
        TextView nt = w.tv(name + (k.optBoolean("verified") ? " ✓" : ""), 15, t.c(R.color.text_primary), Typeface.BOLD);
        nt.setSingleLine(true);
        info.addView(nt);
        String alias = k.optString("alias", "");
        String sub = "@" + handle + (alias.isEmpty() || alias.equals(name) || alias.equals(handle) ? "" : " · 备注 " + alias);
        info.addView(w.tv(sub, 11.5f, t.c(R.color.text_dim), Typeface.NORMAL));
        row.addView(info);

        boolean on = k.optBoolean("enabled", true);
        TextView st = w.tv(on ? "监控中" : "已暂停", 11,
                on ? t.c(R.color.indigo) : t.c(R.color.text_dim), Typeface.BOLD);
        st.setBackground(t.rounded(on ? t.c(R.color.indigo_bg) : t.c(R.color.bg_elev), 6f));
        st.setPadding((int) t.dp(7), (int) t.dp(3), (int) t.dp(7), (int) t.dp(3));
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-2, -2);
        slp.setMargins(0, 0, (int) t.dp(6), 0);
        st.setLayoutParams(slp);
        row.addView(st);

        TextView edit = w.tv("编辑", 11.5f, t.c(R.color.text_secondary), Typeface.BOLD);
        edit.setBackground(t.roundedStroke(t.c(R.color.bg_elev), t.c(R.color.border), 7f, 1f));
        edit.setPadding((int) t.dp(8), (int) t.dp(4), (int) t.dp(8), (int) t.dp(4));
        edit.setOnClickListener(v -> editDialog(k));
        row.addView(edit);

        TextView del = w.tv("删除", 11.5f, t.c(R.color.danger), Typeface.BOLD);
        del.setBackground(t.roundedStroke(t.c(R.color.danger_bg), t.c(R.color.danger), 7f, 1f));
        del.setPadding((int) t.dp(8), (int) t.dp(4), (int) t.dp(8), (int) t.dp(4));
        LinearLayout.LayoutParams dlp2 = new LinearLayout.LayoutParams(-2, -2);
        dlp2.setMargins((int) t.dp(5), 0, 0, 0);
        del.setLayoutParams(dlp2);
        del.setOnClickListener(v -> deleteConfirm(k));
        row.addView(del);
        return row;
    }

    private EditText inputBox(String hint, String value) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setText(value == null ? "" : value);
        e.setSingleLine(true);
        e.setTextColor(t.c(R.color.text_primary));
        e.setHintTextColor(t.c(R.color.text_dim));
        e.setTextSize(14);
        return e;
    }

    private void addDialog() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) t.dp(20);
        box.setPadding(pad, (int) t.dp(8), pad, 0);
        box.addView(w.tv("推特账号 @handle（必填）", 12, t.c(R.color.text_secondary), Typeface.BOLD));
        final EditText handle = inputBox("@new_kol", "");
        box.addView(handle);
        box.addView(w.tv("备注名（仅后台识别，可选）", 12, t.c(R.color.text_secondary), Typeface.BOLD));
        final EditText name = inputBox("备注名", "");
        box.addView(name);

        new AlertDialog.Builder(this)
                .setTitle("添加 KOL")
                .setView(box)
                .setNegativeButton("取消", null)
                .setPositiveButton("保存", (d, which) -> {
                    String h = handle.getText().toString().trim();
                    if (h.isEmpty()) {
                        Toast.makeText(this, "请输入推特账号", Toast.LENGTH_SHORT).show();
                        return;
                    }
                    try {
                        JSONObject b = new JSONObject();
                        b.put("handle", h);
                        b.put("name", name.getText().toString().trim());
                        b.put("enabled", true);
                        adminCall("POST", "/api/admin/kols", b, "已添加，下一轮采集补抓资料");
                    } catch (Exception ignored) {
                    }
                })
                .show();
    }

    private void editDialog(final JSONObject k) {
        final String handle = k.optString("screen_name", "");
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) t.dp(20);
        box.setPadding(pad, (int) t.dp(8), pad, 0);
        box.addView(w.tv("备注名（config 的 name，仅后台识别）", 12, t.c(R.color.text_secondary), Typeface.BOLD));
        final EditText name = inputBox("备注名", k.optString("alias", ""));
        box.addView(name);
        final CheckBox cb = new CheckBox(this);
        cb.setText("启用监控");
        cb.setChecked(k.optBoolean("enabled", true));
        cb.setTextColor(t.c(R.color.text_primary));
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(-1, -2);
        clp.setMargins(0, (int) t.dp(8), 0, 0);
        cb.setLayoutParams(clp);
        box.addView(cb);

        new AlertDialog.Builder(this)
                .setTitle("编辑 @" + handle)
                .setView(box)
                .setNegativeButton("取消", null)
                .setPositiveButton("保存", (d, which) -> {
                    try {
                        JSONObject b = new JSONObject();
                        b.put("name", name.getText().toString().trim());
                        b.put("enabled", cb.isChecked());
                        adminCall("PATCH", "/api/admin/kols/" + Uri.encode(handle), b, "已保存");
                    } catch (Exception ignored) {
                    }
                })
                .show();
    }

    private void deleteConfirm(final JSONObject k) {
        final String handle = k.optString("screen_name", "");
        new AlertDialog.Builder(this)
                .setTitle("删除 @" + handle)
                .setMessage("删除后停止监控该 KOL；历史动态与已生成信号保留。")
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (d, which) ->
                        adminCall("DELETE", "/api/admin/kols/" + Uri.encode(handle), null, "已删除"))
                .show();
    }

    private void adminCall(String method, String path, JSONObject body, String okMsg) {
        new Thread(() -> {
            StringBuilder out = new StringBuilder();
            int code = api.adminRequest(method, path, body, token, out);
            runOnUiThread(() -> {
                if (code >= 200 && code < 300) {
                    Toast.makeText(this, okMsg, Toast.LENGTH_SHORT).show();
                    loadWatchlist();
                } else if (code == 401) {
                    token = "";
                    Toast.makeText(this, "口令已失效，请重新验证", Toast.LENGTH_SHORT).show();
                    showLock();
                } else if (code == 403) {
                    Toast.makeText(this, "服务端未开启管理员写能力", Toast.LENGTH_SHORT).show();
                } else if (code == 409) {
                    Toast.makeText(this, "该 KOL 已在名单中", Toast.LENGTH_SHORT).show();
                } else if (code == 422) {
                    Toast.makeText(this, "handle 格式不正确（字母数字下划线，1-15 位）", Toast.LENGTH_SHORT).show();
                } else if (code == 404) {
                    Toast.makeText(this, "该 KOL 不存在，列表已刷新", Toast.LENGTH_SHORT).show();
                    loadWatchlist();
                } else if (code == -1) {
                    Toast.makeText(this, "网络错误，请检查连接", Toast.LENGTH_SHORT).show();
                } else {
                    Toast.makeText(this, "操作失败（HTTP " + code + "）", Toast.LENGTH_SHORT).show();
                }
            });
        }).start();
    }
}
