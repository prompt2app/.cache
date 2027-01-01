package dev.prompt2app.update;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Application;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.lang.ref.WeakReference;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;
import java.util.TimeZone;

/**
 * 新版提醒 (put in by the factory when the app is packaged, scripts/app-update.py; not part of the app's source). Asks prompt2app
 * whether the author has listed a newer version and shows a dialog. Sends only the app's id and platform. A provider, so it
 * starts with the app without a change to the app's own code.
 */
public final class P2aUpdate extends ContentProvider implements Application.ActivityLifecycleCallbacks {
    private static final String JOB = "__P2A_JOB__";
    private static final long HOUR = 3600_000L;
    private final Handler main = new Handler(Looper.getMainLooper());
    private WeakReference<Activity> top = new WeakReference<>(null);
    private long checkedAt;

    @Override
    public boolean onCreate() {
        try {
            Context app = getContext() == null ? null : getContext().getApplicationContext();
            if (app instanceof Application) ((Application) app).registerActivityLifecycleCallbacks(this);
        } catch (RuntimeException ignored) {
        }
        return true;
    }

    @Override
    public void onActivityResumed(Activity activity) {
        top = new WeakReference<>(activity);
        long now = System.currentTimeMillis();
        if (checkedAt != 0 && now - checkedAt < 12 * HOUR) return;
        checkedAt = now;
        final Context app = activity.getApplicationContext();
        if (prefs(app).getLong("until", 0) > now) return;
        main.postDelayed(new Runnable() {
            @Override
            public void run() {
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        check(app);
                    }
                }, "p2a-update").start();
            }
        }, 8000);
    }

    @Override
    public void onActivityPaused(Activity activity) {
        if (top.get() == activity) top = new WeakReference<>(null);
    }

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("p2a_update", Context.MODE_PRIVATE);
    }

    private void check(Context app) {
        String zone = TimeZone.getDefault().getID();
        boolean cn = zone.equals("Asia/Shanghai") || zone.equals("Asia/Chongqing") || zone.equals("Asia/Urumqi") || zone.equals("Asia/Harbin");
        String[] hosts = cn ? new String[] {"prompt2app.cn", "prompt2app.dev"} : new String[] {"prompt2app.dev", "prompt2app.cn"};
        for (String host : hosts) {
            try {
                String body = get("https://" + host + "/api/app-update/" + JOB + "?platform=android");
                if (body == null) continue;
                JSONObject u = new JSONObject(body).optJSONObject("update");
                if (u == null) return;
                final String version = u.optString("version");
                final String url = u.optString("url");
                final String notes = u.optString("notes");
                if (version.isEmpty() || version.equals(prefs(app).getString("skip", ""))) return;
                if (!url.startsWith("https://prompt2app.cn/shared/") && !url.startsWith("https://prompt2app.dev/shared/")) return;
                main.post(new Runnable() {
                    @Override
                    public void run() {
                        show(version, notes, url);
                    }
                });
                return;
            } catch (Exception ignored) {
                // no network, or this entry cannot be reached: the other one, else silence
            }
        }
    }

    private static String get(String address) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(address).openConnection();
        try {
            c.setConnectTimeout(10_000);
            c.setReadTimeout(10_000);
            if (c.getResponseCode() != 200) return null;
            InputStream in = c.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int n; (n = in.read(buf)) > 0 && out.size() < 65536; ) out.write(buf, 0, n);
            return out.toString("UTF-8");
        } finally {
            c.disconnect();
        }
    }

    private void show(final String version, String notes, final String url) {
        final Activity a = top.get();
        if (a == null || a.isFinishing() || a.isDestroyed()) {
            checkedAt = 0; // left the app meanwhile: looked at again when it comes back
            return;
        }
        String lang = Locale.getDefault().getLanguage();
        int i = lang.equals("zh") ? 0 : lang.equals("ja") ? 1 : 2;
        String title = new String[] {"有新版本 " + version, "新しいバージョン " + version + " があります", "Version " + version + " is available"}[i];
        String get = new String[] {"去下载", "ダウンロード", "Download"}[i];
        String skip = new String[] {"跳过这版", "スキップ", "Skip"}[i];
        String later = new String[] {"稍后", "後で", "Later"}[i];
        boolean dark = (a.getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        final SharedPreferences p = prefs(a);
        try {
            AlertDialog.Builder b = new AlertDialog.Builder(a, dark ? android.R.style.Theme_DeviceDefault_Dialog_Alert : android.R.style.Theme_DeviceDefault_Light_Dialog_Alert);
            b.setTitle(title);
            if (!notes.isEmpty()) b.setMessage(notes);
            b.setPositiveButton(get, new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface d, int w) {
                    p.edit().putLong("until", System.currentTimeMillis() + 24 * HOUR).apply();
                    try {
                        a.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                    } catch (RuntimeException ignored) {
                    }
                }
            });
            b.setNeutralButton(skip, new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface d, int w) {
                    p.edit().putString("skip", version).apply();
                }
            });
            b.setNegativeButton(later, new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface d, int w) {
                    d.cancel();
                }
            });
            b.setOnCancelListener(new DialogInterface.OnCancelListener() {
                @Override
                public void onCancel(DialogInterface d) {
                    p.edit().putLong("until", System.currentTimeMillis() + 24 * HOUR).apply();
                }
            });
            b.show();
        } catch (RuntimeException ignored) {
        }
    }

    @Override public void onActivityCreated(Activity a, Bundle b) { }
    @Override public void onActivityStarted(Activity a) { }
    @Override public void onActivityStopped(Activity a) { }
    @Override public void onActivitySaveInstanceState(Activity a, Bundle b) { }
    @Override public void onActivityDestroyed(Activity a) { }
    @Override public Cursor query(Uri u, String[] p, String s, String[] a, String o) { return null; }
    @Override public String getType(Uri u) { return null; }
    @Override public Uri insert(Uri u, ContentValues v) { return null; }
    @Override public int delete(Uri u, String s, String[] a) { return 0; }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { return 0; }
}
