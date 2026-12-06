# Runs inside GitHub Actions after "cap add android".
#   python3 make-native.py add      -> adds the in-app updater (download + install) and sets the app version
#   python3 make-native.py remove   -> puts the plain Capacitor MainActivity back (used if the build fails)
import glob
import json
import math
import os
import re
import struct
import sys
import wave

APP_ID = "com.pocketly.app"
JAVA_DIR = os.path.join("android", "app", "src", "main", "java", *APP_ID.split("."))
RES = os.path.join("android", "app", "src", "main", "res")
MANIFEST = os.path.join("android", "app", "src", "main", "AndroidManifest.xml")
GRADLE = os.path.join("android", "app", "build.gradle")

PLUGIN = '''package com.pocketly.app;

import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

@CapacitorPlugin(name = "Updater")
public class UpdaterPlugin extends Plugin {

    private static volatile int percent = -1;

    @PluginMethod
    public void widget(PluginCall call) {
        SharedPreferences.Editor e = getContext().getSharedPreferences(TaskWidget.PREFS, Context.MODE_PRIVATE).edit();
        e.putString("title", call.getString("title", "Daily tasks"));
        e.putString("sub", call.getString("sub", ""));
        e.putString("lines", call.getString("lines", ""));
        e.apply();
        TaskWidget.refresh(getContext());
        call.resolve();
    }

    @PluginMethod
    public void pinWidget(PluginCall call) {
        boolean ok = false;
        try {
            if (Build.VERSION.SDK_INT >= 26) {
                AppWidgetManager mgr = (AppWidgetManager) getContext().getSystemService(Context.APPWIDGET_SERVICE);
                if (mgr != null && mgr.isRequestPinAppWidgetSupported()) {
                    ok = mgr.requestPinAppWidget(new ComponentName(getContext(), TaskWidget.class), null, null);
                }
            }
        } catch (Exception ex) {
            ok = false;
        }
        JSObject r = new JSObject();
        r.put("ok", ok);
        call.resolve(r);
    }

    @PluginMethod
    public void progress(PluginCall call) {
        JSObject r = new JSObject();
        r.put("percent", percent);
        call.resolve(r);
    }

    @PluginMethod
    public void download(final PluginCall call) {
        final String link = call.getString("url");
        if (link == null || link.length() == 0) {
            call.reject("no url");
            return;
        }
        percent = 0;
        new Thread(new Runnable() {
            @Override
            public void run() {
                HttpURLConnection c = null;
                try {
                    File out = new File(getContext().getCacheDir(), "update.apk");
                    if (out.exists()) {
                        out.delete();
                    }
                    String cur = link;
                    for (int i = 0; i < 6; i++) {
                        c = (HttpURLConnection) new URL(cur).openConnection();
                        c.setInstanceFollowRedirects(false);
                        c.setConnectTimeout(20000);
                        c.setReadTimeout(30000);
                        int code = c.getResponseCode();
                        if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                            String loc = c.getHeaderField("Location");
                            c.disconnect();
                            if (loc == null) {
                                throw new Exception("bad redirect");
                            }
                            cur = new URL(new URL(cur), loc).toString();
                            continue;
                        }
                        if (code != 200) {
                            throw new Exception("HTTP " + code);
                        }
                        break;
                    }
                    int total = c.getContentLength();
                    InputStream in = c.getInputStream();
                    FileOutputStream fo = new FileOutputStream(out);
                    byte[] buf = new byte[32768];
                    long got = 0;
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        fo.write(buf, 0, n);
                        got += n;
                        if (total > 0) {
                            percent = (int) (got * 100L / total);
                        }
                    }
                    fo.close();
                    in.close();
                    c.disconnect();
                    if (out.length() < 100000) {
                        throw new Exception("file too small");
                    }
                    percent = 100;
                    call.resolve();
                } catch (Exception e) {
                    percent = -1;
                    String m = e.getMessage();
                    call.reject(m == null ? "download failed" : m);
                }
            }
        }).start();
    }

    @PluginMethod
    public void fetchText(final PluginCall call) {
        final String link = call.getString("url");
        if (link == null || link.length() == 0) {
            call.reject("no url");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    HttpURLConnection c = (HttpURLConnection) new URL(link).openConnection();
                    c.setConnectTimeout(15000);
                    c.setReadTimeout(20000);
                    c.setRequestProperty("Accept", "application/vnd.github+json");
                    c.setRequestProperty("User-Agent", "Pocketly");
                    int code = c.getResponseCode();
                    if (code != 200) {
                        throw new Exception("HTTP " + code);
                    }
                    InputStream in = c.getInputStream();
                    ByteArrayOutputStream bo = new ByteArrayOutputStream();
                    byte[] buf = new byte[8192];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        bo.write(buf, 0, n);
                    }
                    in.close();
                    c.disconnect();
                    JSObject r = new JSObject();
                    r.put("body", bo.toString("UTF-8"));
                    call.resolve(r);
                } catch (Exception e) {
                    String m = e.getMessage();
                    call.reject(m == null ? "fetch failed" : m);
                }
            }
        }).start();
    }

    @PluginMethod
    public void latest(final PluginCall call) {
        final String repo = call.getString("repo");
        if (repo == null || repo.length() == 0) {
            call.reject("no repo");
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    HttpURLConnection c = (HttpURLConnection) new URL("https://github.com/" + repo + "/releases/latest").openConnection();
                    c.setInstanceFollowRedirects(true);
                    c.setConnectTimeout(15000);
                    c.setReadTimeout(20000);
                    c.setRequestProperty("User-Agent", "Pocketly");
                    int code = c.getResponseCode();
                    String u = c.getURL().toString();
                    c.disconnect();
                    JSObject r = new JSObject();
                    r.put("url", u);
                    r.put("code", code);
                    call.resolve(r);
                } catch (Exception e) {
                    String m = e.getMessage();
                    call.reject(m == null ? "latest failed" : m);
                }
            }
        }).start();
    }

    @PluginMethod
    public void install(PluginCall call) {
        File f = new File(getContext().getCacheDir(), "update.apk");
        if (!f.exists()) {
            call.reject("no file");
            return;
        }
        if (Build.VERSION.SDK_INT >= 26 && !getContext().getPackageManager().canRequestPackageInstalls()) {
            Intent s = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + getContext().getPackageName()));
            s.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(s);
            call.reject("permission");
            return;
        }
        Uri uri = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".fileprovider", f);
        Intent i = new Intent(Intent.ACTION_VIEW);
        i.setDataAndType(uri, "application/vnd.android.package-archive");
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        getContext().startActivity(i);
        call.resolve();
    }
}
'''

WIDGET = '''package com.pocketly.app;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.view.View;
import android.widget.RemoteViews;

public class TaskWidget extends AppWidgetProvider {

    static final String PREFS = "pk_widget";

    static void update(Context c, AppWidgetManager m, int[] ids) {
        SharedPreferences sp = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        int[] rows = { R.id.wT1, R.id.wT2, R.id.wT3, R.id.wT4, R.id.wT5 };
        String[] lines = sp.getString("lines", "").split("\\n");
        for (int id : ids) {
            RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget_tasks);
            v.setTextViewText(R.id.wTitle, sp.getString("title", "Daily tasks"));
            v.setTextViewText(R.id.wSub, sp.getString("sub", "Open Pocketly to add tasks"));
            for (int i = 0; i < rows.length; i++) {
                String s = i < lines.length ? lines[i] : "";
                v.setTextViewText(rows[i], s);
                v.setViewVisibility(rows[i], s.length() > 0 ? View.VISIBLE : View.GONE);
            }
            Intent in = c.getPackageManager().getLaunchIntentForPackage(c.getPackageName());
            if (in != null) {
                int fl = PendingIntent.FLAG_UPDATE_CURRENT;
                if (Build.VERSION.SDK_INT >= 23) {
                    fl |= PendingIntent.FLAG_IMMUTABLE;
                }
                PendingIntent pi = PendingIntent.getActivity(c, 0, in, fl);
                v.setOnClickPendingIntent(R.id.wRoot, pi);
            }
            m.updateAppWidget(id, v);
        }
    }

    static void refresh(Context c) {
        AppWidgetManager m = AppWidgetManager.getInstance(c);
        int[] ids = m.getAppWidgetIds(new ComponentName(c, TaskWidget.class));
        if (ids != null && ids.length > 0) {
            update(c, m, ids);
        }
    }

    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        update(c, m, ids);
    }
}
'''

def _row(n):
    return ('    <TextView android:id="@+id/wT%d" android:layout_width="match_parent" android:layout_height="wrap_content" '
            'android:textColor="#FFFFFF" android:textSize="13sp" android:maxLines="1" android:ellipsize="end" android:paddingTop="2dp" />\n' % n)


WIDGET_LAYOUT = ('''<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:id="@+id/wRoot"
    android:layout_width="match_parent"
    android:layout_height="match_parent"
    android:orientation="vertical"
    android:padding="14dp"
    android:background="@drawable/widget_bg">
    <TextView android:id="@+id/wTitle" android:layout_width="match_parent" android:layout_height="wrap_content"
        android:textColor="#F4E6C6" android:textSize="15sp" android:textStyle="bold" android:maxLines="1" />
    <TextView android:id="@+id/wSub" android:layout_width="match_parent" android:layout_height="wrap_content"
        android:textColor="#BFD0EA" android:textSize="12sp" android:maxLines="1" android:layout_marginBottom="6dp" />
''' + "".join(_row(i) for i in range(1, 6)) + '''</LinearLayout>
''')

WIDGET_BG = '''<?xml version="1.0" encoding="utf-8"?>
<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <gradient android:angle="315" android:startColor="#0B2140" android:endColor="#2A6BB8" />
    <corners android:radius="22dp" />
</shape>
'''

WIDGET_INFO = '''<?xml version="1.0" encoding="utf-8"?>
<appwidget-provider xmlns:android="http://schemas.android.com/apk/res/android"
    android:minWidth="250dp"
    android:minHeight="180dp"
    android:updatePeriodMillis="1800000"
    android:initialLayout="@layout/widget_tasks"
    android:resizeMode="horizontal|vertical"
    android:widgetCategory="home_screen" />
'''

RECEIVER = '''    <receiver android:name="com.pocketly.app.TaskWidget" android:exported="true">
        <intent-filter>
            <action android:name="android.appwidget.action.APPWIDGET_UPDATE" />
        </intent-filter>
        <meta-data android:name="android.appwidget.provider" android:resource="@xml/task_widget_info" />
    </receiver>
'''

MAIN_WITH = '''package com.pocketly.app;

import android.os.Bundle;
import android.webkit.ValueCallback;
import androidx.activity.OnBackPressedCallback;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(UpdaterPlugin.class);
        super.onCreate(savedInstanceState);
        final BridgeActivity self = this;
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                final OnBackPressedCallback me = this;
                if (getBridge() == null || getBridge().getWebView() == null) {
                    me.setEnabled(false);
                    self.getOnBackPressedDispatcher().onBackPressed();
                    return;
                }
                getBridge().getWebView().evaluateJavascript("(window.__pkBack?window.__pkBack():false)", new ValueCallback<String>() {
                    @Override
                    public void onReceiveValue(String v) {
                        if (!"true".equals(v)) {
                            me.setEnabled(false);
                            self.getOnBackPressedDispatcher().onBackPressed();
                            me.setEnabled(true);
                        }
                    }
                });
            }
        });
    }
}
'''

MAIN_PLAIN = '''package com.pocketly.app;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {}
'''

FILE_PATHS = '''<?xml version="1.0" encoding="utf-8"?>
<paths xmlns:android="http://schemas.android.com/apk/res/android">
    <external-path name="my_images" path="." />
    <cache-path name="my_cache_images" path="." />
    <files-path name="my_files" path="." />
</paths>
'''


def make_alarm_wav(path):
    """Ten 'beep beep' pairs (about 11 seconds), used by the Alarms notification channel."""
    rate = 22050
    frames = bytearray()
    def tone(freq, secs, vol=0.9):
        n = int(rate * secs)
        for i in range(n):
            env = min(1.0, i / 200.0, (n - i) / 200.0)
            v = math.sin(2 * math.pi * freq * i / rate)
            v = 1.0 if v > 0 else -1.0 if vol > 0 else 0
            frames.extend(struct.pack("<h", int(v * vol * env * 20000)))
    def gap(secs):
        frames.extend(b"\x00\x00" * int(rate * secs))
    for _ in range(10):
        tone(1000, 0.16); gap(0.10); tone(1000, 0.16); gap(0.60)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


SOUNDS = json.loads(r'''{"A":[{"n":"Beep Beep","w":"square","p":[[1000,160,100],[1000,160,600]],"r":10},{"n":"Digital","w":"square","p":[[1400,100,100],[1400,100,100],[1400,100,100],[1400,100,800]],"r":8},{"n":"Siren","w":"sine","p":[[900,350,0],[1200,350,0]],"r":12},{"n":"Bell","w":"tri","p":[[880,300,100],[660,300,500]],"r":8},{"n":"Pulse","w":"square","p":[[600,500,300]],"r":10},{"n":"Rapid","w":"square","p":[[1800,70,70],[1800,70,70],[1800,70,70],[1800,70,70],[1800,70,70],[1800,70,500]],"r":9},{"n":"Chime climb","w":"sine","p":[[523,180,40],[659,180,40],[784,180,40],[1047,300,900]],"r":7},{"n":"Retro","w":"square","p":[[440,120,40],[554,120,40],[659,120,40],[880,200,600]],"r":8},{"n":"Double low","w":"tri","p":[[500,250,100],[500,250,800]],"r":8},{"n":"Alert","w":"square","p":[[1000,200,0],[800,200,0],[1000,200,0],[800,200,500]],"r":7}],"N":[{"n":"Ding","w":"sine","p":[[1175,500,0]],"r":1},{"n":"Two tone","w":"sine","p":[[880,150,30],[1175,320,0]],"r":1},{"n":"Pop","w":"sine","p":[[700,110,20],[1000,140,0]],"r":1},{"n":"Drop","w":"sine","p":[[1200,100,10],[900,100,10],[600,220,0]],"r":1},{"n":"Chime","w":"sine","p":[[659,150,20],[880,150,20],[1319,380,0]],"r":1},{"n":"Knock","w":"tri","p":[[300,90,70],[300,110,0]],"r":1},{"n":"Tick tock","w":"sine","p":[[1000,70,140],[800,90,0]],"r":1},{"n":"Glass","w":"sine","p":[[1568,600,0]],"r":1},{"n":"Triple","w":"sine","p":[[1000,90,60],[1000,90,60],[1000,150,0]],"r":1},{"n":"Bubble","w":"sine","p":[[500,90,10],[800,90,10],[1100,180,0]],"r":1}]}''')


def make_sound_wav(path, spec, alarm):
    rate = 22050
    frames = bytearray()
    def tone(freq, ms, wave_kind):
        n = int(rate * ms / 1000.0)
        for i in range(n):
            fade = min(1.0, i / 150.0, (n - i) / 300.0)
            ph = 2 * math.pi * freq * i / rate
            if wave_kind == "square":
                v = 1.0 if math.sin(ph) > 0 else -1.0
                amp = 0.55
            elif wave_kind == "tri":
                v = 2.0 / math.pi * math.asin(math.sin(ph))
                amp = 0.9
            else:
                v = math.sin(ph)
                amp = 0.9
            if not alarm:
                fade *= max(0.15, 1.0 - 0.8 * i / n)
            frames.extend(struct.pack("<h", int(v * amp * fade * 24000)))
    def gap(ms):
        frames.extend(b"\x00\x00" * int(rate * ms / 1000.0))
    for _ in range(spec["r"]):
        for f, d, g in spec["p"]:
            tone(f, d, spec["w"])
            if g:
                gap(g)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


STAT_ICON = """<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp" android:height="24dp"
    android:viewportWidth="24" android:viewportHeight="24">
    <path android:fillColor="#FFFFFFFF" android:pathData="M6,3.5h12a2.5,2.5 0,0 1,2.5 2.5v0.5a2.5,2.5 0,0 1,-2.5 2.5h-12a2.5,2.5 0,0 1,-2.5 -2.5v-0.5a2.5,2.5 0,0 1,2.5 -2.5z"/>
    <path android:fillColor="#FFFFFFFF" android:pathData="M6,10h9a2.5,2.5 0,0 1,2.5 2.5v0.5a2.5,2.5 0,0 1,-2.5 2.5h-9a2.5,2.5 0,0 1,-2.5 -2.5v-0.5a2.5,2.5 0,0 1,2.5 -2.5z"/>
    <path android:fillColor="#FFFFFFFF" android:pathData="M6,16.5h12a2.5,2.5 0,0 1,2.5 2.5v0.5a2.5,2.5 0,0 1,-2.5 2.5h-12a2.5,2.5 0,0 1,-2.5 -2.5v-0.5a2.5,2.5 0,0 1,2.5 -2.5z"/>
</vector>
"""


def main_activity_path():
    found = glob.glob(os.path.join("android", "app", "src", "main", "java", "**", "MainActivity.java"), recursive=True)
    return found[0] if found else os.path.join(JAVA_DIR, "MainActivity.java")


def add():
    write(os.path.join(JAVA_DIR, "UpdaterPlugin.java"), PLUGIN)
    write(main_activity_path(), MAIN_WITH)
    write(os.path.join(JAVA_DIR, "TaskWidget.java"), WIDGET)
    write(os.path.join(RES, "layout", "widget_tasks.xml"), WIDGET_LAYOUT)
    write(os.path.join(RES, "drawable", "widget_bg.xml"), WIDGET_BG)
    write(os.path.join(RES, "drawable", "ic_stat_pocketly.xml"), STAT_ICON)
    write(os.path.join(RES, "xml", "task_widget_info.xml"), WIDGET_INFO)
    write(os.path.join(RES, "xml", "file_paths.xml"), FILE_PATHS)
    make_alarm_wav(os.path.join(RES, "raw", "alarm.wav"))
    for i, sp in enumerate(SOUNDS["A"]):
        make_sound_wav(os.path.join(RES, "raw", "al%d.wav" % (i + 1)), sp, True)
    for i, sp in enumerate(SOUNDS["N"]):
        make_sound_wav(os.path.join(RES, "raw", "nt%d.wav" % (i + 1)), sp, False)

    with open(MANIFEST, encoding="utf-8") as f:
        m = f.read()
    changed = False
    for name in ("REQUEST_INSTALL_PACKAGES", "POST_NOTIFICATIONS", "RECEIVE_BOOT_COMPLETED", "USE_EXACT_ALARM", "SCHEDULE_EXACT_ALARM", "VIBRATE", "WAKE_LOCK"):
        if name not in m:
            m = m.replace("</manifest>", '    <uses-permission android:name="android.permission.' + name + '" />\n</manifest>')
            changed = True
    if "com.pocketly.app.TaskWidget" not in m:
        m = m.replace("</application>", RECEIVER + "    </application>")
        changed = True
    if changed:
        write(MANIFEST, m)

    build = os.environ.get("BUILD_NUM", "").strip()
    if build.isdigit():
        with open(GRADLE, encoding="utf-8") as f:
            g = f.read()
        g = re.sub(r"versionCode\s+\d+", "versionCode " + build, g)
        g = re.sub(r'versionName\s+"[^"]*"', 'versionName "3.9.' + build + '"', g)
        write(GRADLE, g)
    print("updater added")


def remove():
    write(main_activity_path(), MAIN_PLAIN)
    for n in ("UpdaterPlugin.java", "TaskWidget.java"):
        p = os.path.join(JAVA_DIR, n)
        if os.path.exists(p):
            os.remove(p)
    print("updater removed")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "add"
    if mode == "remove":
        remove()
    else:
        add()
