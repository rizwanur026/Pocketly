# Runs inside GitHub Actions after "cap add android".
#   python3 make-native.py add      -> adds the in-app updater (download + install) and sets the app version
#   python3 make-native.py remove   -> puts the plain Capacitor MainActivity back (used if the build fails)
import glob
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

import android.content.Intent;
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
    """A loud ~5 second alarm tone (alternating two notes), used by the Alarms notification channel."""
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
    for _ in range(6):
        tone(880, 0.18); gap(0.05); tone(1320, 0.18); gap(0.05); tone(880, 0.18); gap(0.22)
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


def main_activity_path():
    found = glob.glob(os.path.join("android", "app", "src", "main", "java", "**", "MainActivity.java"), recursive=True)
    return found[0] if found else os.path.join(JAVA_DIR, "MainActivity.java")


def add():
    write(os.path.join(JAVA_DIR, "UpdaterPlugin.java"), PLUGIN)
    write(main_activity_path(), MAIN_WITH)
    write(os.path.join(RES, "xml", "file_paths.xml"), FILE_PATHS)
    make_alarm_wav(os.path.join(RES, "raw", "alarm.wav"))

    with open(MANIFEST, encoding="utf-8") as f:
        m = f.read()
    changed = False
    for name in ("REQUEST_INSTALL_PACKAGES", "POST_NOTIFICATIONS", "RECEIVE_BOOT_COMPLETED", "USE_EXACT_ALARM", "SCHEDULE_EXACT_ALARM", "VIBRATE", "WAKE_LOCK"):
        if name not in m:
            m = m.replace("</manifest>", '    <uses-permission android:name="android.permission.' + name + '" />\n</manifest>')
            changed = True
    if changed:
        write(MANIFEST, m)

    build = os.environ.get("BUILD_NUM", "").strip()
    if build.isdigit():
        with open(GRADLE, encoding="utf-8") as f:
            g = f.read()
        g = re.sub(r"versionCode\s+\d+", "versionCode " + build, g)
        g = re.sub(r'versionName\s+"[^"]*"', 'versionName "3.3.' + build + '"', g)
        write(GRADLE, g)
    print("updater added")


def remove():
    write(main_activity_path(), MAIN_PLAIN)
    p = os.path.join(JAVA_DIR, "UpdaterPlugin.java")
    if os.path.exists(p):
        os.remove(p)
    print("updater removed")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "add"
    if mode == "remove":
        remove()
    else:
        add()
