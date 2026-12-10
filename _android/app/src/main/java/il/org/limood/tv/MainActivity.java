package il.org.limood.tv;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.webkit.ServiceWorkerClient;
import android.webkit.ServiceWorkerController;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * The TV board of limood.org.il on the whole screen. The board's files and the site's data are inside
 * the app (LocalSite) and are never loaded from the site, so it works without internet from the first
 * start; when there is internet the app brings the site's newer files by itself, every hour, so a change
 * on the site reaches the screen without a new version of the app. The Google sheet is read over the
 * internet as before, and the page keeps its last copy on the device.
 */
public class MainActivity extends Activity {
    static final String HOME = "https://limood.org.il/tv/?app=1";
    static final String SITE = "limood.org.il";

    private WebView web;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable retry = () -> { if (web != null) web.loadUrl(HOME); };
    private static final long UPDATE_EVERY = 60 * 60 * 1000;
    private final Runnable update = new Runnable() {
        @Override
        public void run() {
            handler.removeCallbacks(this);
            handler.postDelayed(this, UPDATE_EVERY);
            final android.content.Context app = getApplicationContext();
            new Thread(() -> {
                if (LocalSite.update(app)) handler.post(() -> { if (web != null && !isDestroyed()) web.reload(); });
            }, "site-update").start();
        }
    };

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON      // no screen saver
                | WindowManager.LayoutParams.FLAG_FULLSCREEN);

        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(15, 30, 51));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);                 // the board keeps its settings and last data here
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setSupportMultipleWindows(false);           // links that ask for a new window stay here (and are stopped below)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            try {   // a service worker the page registered in an older version answers from the same files
                ServiceWorkerController.getInstance().setServiceWorkerClient(new ServiceWorkerClient() {
                    @Override
                    public WebResourceResponse shouldInterceptRequest(WebResourceRequest req) {
                        return LocalSite.answer(MainActivity.this, req.getUrl(), req.getMethod());
                    }
                });
            } catch (Exception ignored) { }
        }

        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                return LocalSite.answer(MainActivity.this, req.getUrl(), req.getMethod());   // from inside the app
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return !isOurs(req.getUrl());          // the board only — no other site takes over the screen
            }

            @SuppressWarnings("deprecation")
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return !isOurs(Uri.parse(url));
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOffline();
            }

            @SuppressWarnings("deprecation")
            @Override
            public void onReceivedError(WebView view, int code, String description, String url) {
                if (url != null && url.startsWith(HOME)) showOffline();
            }
        });

        setContentView(web);
        web.requestFocus();
        if (state != null) web.restoreState(state);
        else web.loadUrl(HOME);
        askForAutoStart();
        handler.postDelayed(update, 20000);   // the site's newer files, once the board is up
    }

    @Override
    protected void onStart() {
        super.onStart();
        WakeService.start(this);   // runs only while "Display over other apps" is allowed
    }

    static boolean isOurs(Uri u) {
        String h = u == null ? null : u.getHost();
        return h != null && (h.equals(SITE) || h.endsWith("." + SITE));
    }

    /** No internet and no copy of the board yet (the very first start): a message, and a new try every 30 seconds. */
    private void showOffline() {
        String html = "<html dir='rtl'><body style='margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
                + "background:#0f1e33;color:#f3efe6;font:28px sans-serif;text-align:center'><div>"
                + "<div style='font-size:44px;margin-bottom:16px'>אין חיבור לאינטרנט</div>"
                + "<div>הלוח ייטען כשהחיבור יחזור.</div></div></body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
        handler.removeCallbacks(retry);
        handler.postDelayed(retry, 30000);
    }

    /** Android 10+ opens an app by itself only with "Display over other apps". Asked once — turning it off later is the way to stop the auto-open. */
    private void askForAutoStart() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q || Settings.canDrawOverlays(this)) return;
        SharedPreferences p = getSharedPreferences("app", MODE_PRIVATE);
        if (p.getBoolean("askedOverlay", false)) return;
        p.edit().putBoolean("askedOverlay", true).apply();
        new AlertDialog.Builder(this)
                .setTitle("פתיחה אוטומטית כשהטלוויזיה נדלקת")
                .setMessage("כדי שהלוח ייפתח לבד כשהטלוויזיה נדלקת, צריך לאשר לאפליקציה \"הצגה מעל אפליקציות אחרות\" בהגדרות. ביטול האישור מפסיק את הפתיחה האוטומטית.")
                .setPositiveButton("להגדרות", (d, w) -> {
                    try {
                        startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                Uri.parse("package:" + getPackageName())));
                    } catch (Exception e) {
                        try { startActivity(new Intent(Settings.ACTION_SETTINGS)); } catch (Exception ignored) { }
                    }
                })
                .setNegativeButton("לא עכשיו", null)
                .show();
    }

    private void hideSystemBars() {
        web.setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (focus) hideSystemBars();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        hideSystemBars();
    }

    @Override
    protected void onPause() {
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    public boolean onKeyDown(int code, KeyEvent e) {
        if (code == KeyEvent.KEYCODE_BACK && web.canGoBack()) { web.goBack(); return true; }
        return super.onKeyDown(code, e);
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(retry);
        handler.removeCallbacks(update);
        web.destroy();
        super.onDestroy();
    }
}
