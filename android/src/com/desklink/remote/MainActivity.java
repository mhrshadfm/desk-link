package com.desklink.remote;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.graphics.Insets;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Desk Link Android shell: a full-screen WebView running the bundled client
 * (assets/index.html) plus a small native bridge for things a web page cannot
 * do well: LAN discovery, keeping Wi-Fi/screen awake, haptics, clipboard,
 * rotation and persistent storage.
 */
public class MainActivity extends Activity {
    private static final int DISCOVERY_PORT = 47801;

    private WebView web;
    private WifiManager.WifiLock wifiLock;
    private ConnectivityManager.NetworkCallback netCallback;
    private ConnectivityManager.NetworkCallback wifiCallback;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private boolean firstNetworkCallback = true;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("desklink", MODE_PRIVATE);
        Window w = getWindow();
        w.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);

        web = new WebView(this);
        web.setBackgroundColor(0xFF0B0E1A);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setTextZoom(100);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return !"file".equals(req.getUrl().getScheme());
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                // The page crashed or was killed for memory: rebuild the activity and reconnect.
                recreate();
                return true;
            }
        });
        web.addJavascriptInterface(new Bridge(), "DeskLinkNative");
        setContentView(web);

        if (Build.VERSION.SDK_INT >= 30) {
            // Handle insets ourselves so the on-screen keyboard never covers the page.
            w.setDecorFitsSystemWindows(false);
            View content = findViewById(android.R.id.content);
            content.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets ime = insets.getInsets(WindowInsets.Type.ime());
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, Math.max(ime.bottom, bars.bottom));
                return WindowInsets.CONSUMED;
            });
        }

        WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        if (wm != null) {
            int mode = Build.VERSION.SDK_INT >= 29 ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                    : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
            wifiLock = wm.createWifiLock(mode, "DeskLink");
            wifiLock.setReferenceCounted(false);
        }
        registerNetworkCallback();
        hideSystemBars();
        web.loadUrl("file:///android_asset/index.html");
    }

    private void hideSystemBars() {
        Window w = getWindow();
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = w.getInsetsController();
            if (c != null) {
                c.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            w.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        }
    }

    private void registerNetworkCallback() {
        ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm == null) return;
        netCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                if (firstNetworkCallback) {
                    firstNetworkCallback = false;
                    return;
                }
                js("window.__deskLink && window.__deskLink.onNetwork()");
            }
        };
        try {
            cm.registerDefaultNetworkCallback(netCallback);
        } catch (Exception ignored) {
            netCallback = null;
        }
        // With Tailscale on, the default network stays "VPN", so watch Wi-Fi itself for leaving and coming home.
        final long started = SystemClock.elapsedRealtime();
        wifiCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                if (SystemClock.elapsedRealtime() - started > 3000) changed(); // the first call only reports the current Wi-Fi
            }

            @Override
            public void onLost(Network network) {
                changed();
            }

            private void changed() {
                js("window.__deskLink && window.__deskLink.onNetwork()");
            }
        };
        try {
            cm.registerNetworkCallback(new NetworkRequest.Builder()
                    .addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build(), wifiCallback);
        } catch (Exception ignored) {
            wifiCallback = null;
        }
    }

    private void js(final String code) {
        ui.post(() -> {
            if (web != null) web.evaluateJavascript(code, null);
        });
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemBars();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) {
            web.onResume();
            js("window.__deskLink && window.__deskLink.onResume()");
        }
        hideSystemBars();
    }

    @Override
    protected void onPause() {
        if (web != null) web.onPause(); // pauses animations only; JavaScript keeps running
        super.onPause();
    }

    @Override
    public void onBackPressed() {
        if (web == null) {
            super.onBackPressed();
            return;
        }
        web.evaluateJavascript("(window.__deskLink && window.__deskLink.onBack()) ? 1 : 0", v -> {
            if (!"1".equals(v)) moveTaskToBack(true);
        });
    }

    @Override
    protected void onDestroy() {
        for (ConnectivityManager.NetworkCallback c : new ConnectivityManager.NetworkCallback[]{netCallback, wifiCallback}) {
            if (c == null) continue;
            try {
                ((ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE)).unregisterNetworkCallback(c);
            } catch (Exception ignored) {
            }
        }
        if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }

    // ------------------------------------------------------------------
    private static List<InetAddress> broadcastTargets() {
        List<InetAddress> out = new ArrayList<>();
        try {
            out.add(InetAddress.getByName("255.255.255.255"));
            for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                    InetAddress b = ia.getBroadcast();
                    if (b != null && !out.contains(b)) out.add(b);
                }
            }
        } catch (Exception ignored) {
        }
        return out;
    }

    private static String discoverNow() {
        JSONArray found = new JSONArray();
        Set<String> seen = new HashSet<>();
        try (DatagramSocket sock = new DatagramSocket()) {
            sock.setBroadcast(true);
            sock.setSoTimeout(250);
            byte[] msg = "DESKLINK_DISCOVER".getBytes(StandardCharsets.UTF_8);
            List<InetAddress> targets = broadcastTargets();
            long end = System.currentTimeMillis() + 1800;
            int rounds = 0;
            byte[] buf = new byte[2048];
            while (System.currentTimeMillis() < end) {
                if (rounds < 4) {
                    for (InetAddress a : targets) {
                        try {
                            sock.send(new DatagramPacket(msg, msg.length, a, DISCOVERY_PORT));
                        } catch (Exception ignored) {
                        }
                    }
                    rounds++;
                }
                try {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    sock.receive(p);
                    JSONObject o = new JSONObject(new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8));
                    String id = o.optString("id", "");
                    if (!"DeskLink".equals(o.optString("app")) || !seen.add(id)) continue;
                    JSONObject r = new JSONObject();
                    r.put("name", o.optString("name", "PC"));
                    r.put("id", id);
                    r.put("host", p.getAddress().getHostAddress());
                    r.put("port", o.optInt("port", 47800));
                    found.put(r);
                } catch (SocketTimeoutException ignored) {
                } catch (Exception ignored) {
                }
            }
        } catch (Exception ignored) {
        }
        return found.toString();
    }

    /** Methods callable from JavaScript as window.DeskLinkNative.* (run on a background thread). */
    private class Bridge {
        @JavascriptInterface
        public void discover() {
            new Thread(() -> {
                String json = discoverNow();
                js("window.__deskLink && window.__deskLink.onDiscover(" + JSONObject.quote(json) + ")");
            }, "discovery").start();
        }

        @JavascriptInterface
        public void setConnected(final boolean on) {
            ui.post(() -> {
                if (on) {
                    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    if (wifiLock != null && !wifiLock.isHeld()) wifiLock.acquire();
                } else {
                    getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
                }
            });
        }

        @JavascriptInterface
        public void vibrate(final int ms) {
            ui.post(() -> {
                if (web == null) return;
                int kind = ms >= 20 ? HapticFeedbackConstants.LONG_PRESS
                        : (ms >= 10 ? HapticFeedbackConstants.VIRTUAL_KEY : HapticFeedbackConstants.KEYBOARD_TAP);
                web.performHapticFeedback(kind);
            });
        }

        @JavascriptInterface
        public String getClipboard() {
            final String[] result = {""};
            final CountDownLatch done = new CountDownLatch(1);
            ui.post(() -> {
                try {
                    ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                    if (cm != null && cm.hasPrimaryClip() && cm.getPrimaryClip().getItemCount() > 0) {
                        CharSequence t = cm.getPrimaryClip().getItemAt(0).coerceToText(MainActivity.this);
                        result[0] = t == null ? "" : t.toString();
                    }
                } catch (Exception ignored) {
                }
                done.countDown();
            });
            try {
                done.await(1500, TimeUnit.MILLISECONDS);
            } catch (InterruptedException ignored) {
            }
            return result[0];
        }

        @JavascriptInterface
        public void setClipboard(final String text) {
            ui.post(() -> {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("Desk Link", text));
            });
        }

        @JavascriptInterface
        public String deviceName() {
            String n = null;
            try {
                n = Settings.Global.getString(getContentResolver(), "device_name");
            } catch (Exception ignored) {
            }
            if (n == null || n.trim().isEmpty()) n = Build.MANUFACTURER + " " + Build.MODEL;
            return n;
        }

        @JavascriptInterface
        public void setOrientation(final String mode) {
            ui.post(() -> {
                int o = ActivityInfo.SCREEN_ORIENTATION_FULL_USER;
                if ("landscape".equals(mode)) o = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE;
                else if ("portrait".equals(mode)) o = ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT;
                if (getRequestedOrientation() != o) setRequestedOrientation(o);
            });
        }

        /** Opens the Tailscale app, or its Play Store page when it isn't installed. */
        @JavascriptInterface
        public void openTailscale() {
            ui.post(() -> {
                Intent i = getPackageManager().getLaunchIntentForPackage("com.tailscale.ipn");
                if (i == null) {
                    i = new Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=com.tailscale.ipn"));
                }
                try {
                    startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                } catch (Exception ignored) {
                }
            });
        }

        @JavascriptInterface
        public String storageGet() {
            return prefs.getString("state", "{}");
        }

        @JavascriptInterface
        public void storageSet(String json) {
            prefs.edit().putString("state", json).apply();
        }
    }
}
