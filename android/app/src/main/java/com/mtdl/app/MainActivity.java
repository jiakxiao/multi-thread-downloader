package com.mtdl.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.webkit.ConsoleMessage;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {

    private static final String PREFS = "mtdl";
    private static final String KEY_SERVER = "server";
    private static final String DEFAULT_SERVER = "http://127.0.0.1:8765";
    private static final int BG = Color.parseColor("#0b0f14");
    private static final int MUTED = Color.parseColor("#9aa4b2");

    private WebView webView;
    private FrameLayout root;
    private View errorView;
    private EditText errorInput;
    private View customView;
    private WebChromeClient.CustomViewCallback customViewCallback;
    private String serverUrl;
    private volatile String clipboardText = "";
    private long lastBackAt = 0L;
    private volatile boolean loadFailed = false;

    @SuppressLint({"SetJavaScriptEnabled", "JavascriptInterface"})
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        SharedPreferences sp = getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        serverUrl = normalize(sp.getString(KEY_SERVER, DEFAULT_SERVER));

        root = new FrameLayout(this);
        root.setBackgroundColor(BG);

        webView = new WebView(this);
        webView.setBackgroundColor(BG);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        errorView = buildErrorView();
        root.addView(errorView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        errorView.setVisibility(View.GONE);

        setContentView(root);

        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setSupportZoom(true);
        ws.setBuiltInZoomControls(true);
        ws.setDisplayZoomControls(false);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        ws.setLoadsImagesAutomatically(true);
        ws.setAllowFileAccess(false);
        ws.setAllowContentAccess(false);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        ws.setUserAgentString(ws.getUserAgentString() + " MtdlApp/2.7.10");
        try {
            CookieManager.getInstance().setAcceptCookie(true);
        } catch (Exception ignored) {
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            webView.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.KITKAT) {
            WebView.setWebContentsDebuggingEnabled(true);
        }

        webView.addJavascriptInterface(new Bridge(), "MtdlApp");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                if (target == null) return false;
                String scheme = target.getScheme() == null ? "" : target.getScheme();
                if (isInternal(target)) return false;
                if (scheme.equals("http") || scheme.equals("https")) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, target));
                    } catch (Exception ignored) {
                    }
                }
                return true;
            }

            @SuppressWarnings("deprecation")
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                Uri target = Uri.parse(url);
                if (isInternal(target)) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, target));
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                // WebView 加载失败后也会回调 onPageFinished（显示自带的错误页），
                // 此时不能把原生错误页藏掉，否则用户看不到「连不上电脑端服务」和地址输入框。
                if (!loadFailed) hideError();
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    loadFailed = true;
                    showError();
                }
            }

            @SuppressWarnings("deprecation")
            @Override
            public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
                loadFailed = true;
                showError();
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onShowCustomView(View view, CustomViewCallback callback) {
                if (customView != null) {
                    try {
                        callback.onCustomViewHidden();
                    } catch (Exception ignored) {
                    }
                    return;
                }
                customView = view;
                customViewCallback = callback;
                root.addView(customView, new FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
                webView.setVisibility(View.GONE);
                errorView.setVisibility(View.GONE);
                applyImmersive(true);
            }

            @Override
            public void onHideCustomView() {
                if (customView == null) return;
                try {
                    root.removeView(customView);
                } catch (Exception ignored) {
                }
                customView = null;
                webView.setVisibility(View.VISIBLE);
                applyImmersive(false);
                if (customViewCallback != null) {
                    try {
                        customViewCallback.onCustomViewHidden();
                    } catch (Exception ignored) {
                    }
                    customViewCallback = null;
                }
            }

            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                return true;
            }
        });

        loadFailed = false;
        webView.loadUrl(serverUrl + "/m");
    }

    // ------------------------------------------------------------ 原生桥（供 mobile.js 调用）

    private class Bridge {
        @JavascriptInterface
        public boolean isApp() {
            return true;
        }

        @JavascriptInterface
        public void openSettings() {
            runOnUiThread(MainActivity.this::showSettingsDialog);
        }

        @JavascriptInterface
        public void rotate() {
            runOnUiThread(MainActivity.this::toggleOrientation);
        }

        @JavascriptInterface
        public void toast(final String msg) {
            runOnUiThread(() -> Toast.makeText(MainActivity.this, msg == null ? "" : msg, Toast.LENGTH_SHORT).show());
        }

        @JavascriptInterface
        public String getClipboard() {
            return clipboardText;
        }

        @JavascriptInterface
        public String getServerUrl() {
            return serverUrl;
        }
    }

    // ------------------------------------------------------------ 方向 / 全屏

    /**
     * 旋转按钮：平时应用跟随系统方向（UNSPECIFIED，自动旋转由系统设置决定）；
     * 按一次强制横屏（方便竖握手机看横屏视频），再按一次恢复跟随系统。
     */
    private void toggleOrientation() {
        int req = getRequestedOrientation();
        if (req == ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                || req == ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
                || getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE) {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
        } else {
            setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
        }
    }

    private void applyImmersive(boolean on) {
        Window w = getWindow();
        View decor = w.getDecorView();
        if (on) {
            w.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        } else {
            w.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
        }
    }

    private void exitVideoFullscreen() {
        if (webView != null) {
            webView.evaluateJavascript(
                    "(function(){try{if(document.fullscreenElement&&document.exitFullscreen)document.exitFullscreen();}catch(e){}" +
                            "var vs=document.querySelectorAll('video');for(var i=0;i<vs.length;i++){try{if(vs[i].webkitDisplayingFullscreen&&vs[i].webkitExitFullscreen)vs[i].webkitExitFullscreen();}catch(e){}}" +
                            "return true;})()", null);
        }
        if (customView != null) {
            try {
                root.removeView(customView);
            } catch (Exception ignored) {
            }
            customView = null;
            webView.setVisibility(View.VISIBLE);
            applyImmersive(false);
            if (customViewCallback != null) {
                try {
                    customViewCallback.onCustomViewHidden();
                } catch (Exception ignored) {
                }
                customViewCallback = null;
            }
        }
    }

    // ------------------------------------------------------------ 返回键

    @Override
    public void onBackPressed() {
        if (customView != null) {
            exitVideoFullscreen();
            return;
        }
        if (webView == null) {
            super.onBackPressed();
            return;
        }
        webView.evaluateJavascript(
                "(window.mtdlHandleBack ? String(window.mtdlHandleBack()) : 'false')",
                value -> {
                    boolean handled = "true".equals(value) || "\"true\"".equals(value);
                    if (!handled) {
                        if (webView.canGoBack()) {
                            webView.goBack();
                        } else {
                            finish();
                        }
                    }
                });
    }

    // ------------------------------------------------------------ 错误页与服务器地址

    private View buildErrorView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        int pad = dp(24);
        box.setPadding(pad, pad, pad, pad);
        box.setBackgroundColor(BG);

        TextView title = new TextView(this);
        title.setText("连不上电脑端服务");
        title.setTextColor(Color.WHITE);
        title.setTextSize(20);
        title.setGravity(Gravity.CENTER);
        box.addView(title);

        TextView hint = new TextView(this);
        hint.setText("手机和电脑要连同一个 Wi-Fi，并先在电脑上运行 MTDownloader.exe。\n如果电脑的 IP 变了，在下面填电脑的地址，例如 http://192.168.1.100:8765");
        hint.setTextColor(MUTED);
        hint.setTextSize(13);
        hint.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams hp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hp.topMargin = dp(10);
        hp.bottomMargin = dp(16);
        box.addView(hint, hp);

        errorInput = new EditText(this);
        errorInput.setSingleLine(true);
        errorInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        errorInput.setHint("http://192.168.1.100:8765");
        errorInput.setTextColor(Color.WHITE);
        errorInput.setHintTextColor(Color.parseColor("#5b6470"));
        errorInput.setTextSize(15);
        box.addView(errorInput, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        Button btn = new Button(this);
        btn.setText("连接");
        btn.setOnClickListener(v -> saveServerAndLoad(errorInput.getText().toString()));
        LinearLayout.LayoutParams bp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        bp.topMargin = dp(12);
        box.addView(btn, bp);

        Button btn2 = new Button(this);
        btn2.setText("复制电脑上显示的地址给我");
        btn2.setOnClickListener(v -> {
            if (errorInput.getText().toString().trim().isEmpty()) {
                errorInput.setText(serverUrl);
            }
        });
        box.addView(btn2, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        return box;
    }

    private void showError() {
        runOnUiThread(() -> {
            if (errorView == null) return;
            if (errorInput != null) errorInput.setText(serverUrl);
            errorView.setVisibility(View.VISIBLE);
            webView.setVisibility(View.GONE);
        });
    }

    private void hideError() {
        runOnUiThread(() -> {
            if (errorView == null) return;
            if (customView == null) webView.setVisibility(View.VISIBLE);
            errorView.setVisibility(View.GONE);
        });
    }

    private void showSettingsDialog() {
        if (customView != null) return;
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setText(serverUrl);
        input.setSelectAllOnFocus(true);
        input.setTextColor(Color.WHITE);
        input.setHintTextColor(Color.parseColor("#5b6470"));

        FrameLayout box = new FrameLayout(this);
        int pad = dp(20);
        box.setPadding(pad, dp(6), pad, 0);
        box.addView(input, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        new AlertDialog.Builder(this)
                .setTitle("电脑端服务地址")
                .setMessage("手机与电脑连同一个 Wi-Fi，地址形如 http://192.168.1.100:8765")
                .setView(box)
                .setPositiveButton("连接", (d, w) -> saveServerAndLoad(input.getText().toString()))
                .setNegativeButton("取消", null)
                .show();
    }

    private void saveServerAndLoad(String raw) {
        String url = normalize(raw);
        serverUrl = url;
        getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY_SERVER, url).apply();
        loadFailed = false;
        hideIme();
        hideError();
        webView.loadUrl(url + "/m");
        Toast.makeText(this, "正在连接 " + url, Toast.LENGTH_SHORT).show();
    }

    private void hideIme() {
        try {
            InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
            View f = getCurrentFocus();
            if (imm != null && f != null) imm.hideSoftInputFromWindow(f.getWindowToken(), 0);
            if (errorInput != null) errorInput.clearFocus();
        } catch (Exception ignored) {
        }
    }

    private static String normalize(String s) {
        if (s == null) return DEFAULT_SERVER;
        s = s.trim();
        if (s.isEmpty()) return DEFAULT_SERVER;
        if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://" + s;
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s;
    }

    private boolean isInternal(Uri target) {
        if (target == null) return false;
        String scheme = target.getScheme();
        if (scheme == null || !(scheme.equals("http") || scheme.equals("https"))) return false;
        String host = target.getHost() == null ? "" : target.getHost();
        String baseHost = Uri.parse(serverUrl).getHost();
        if (baseHost != null && host.equalsIgnoreCase(baseHost)) return true;
        return host.equalsIgnoreCase("127.0.0.1") || host.equalsIgnoreCase("localhost");
    }

    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    // ------------------------------------------------------------ 生命周期

    private void refreshClipboard() {
        try {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null && cm.hasPrimaryClip()) {
                ClipData cd = cm.getPrimaryClip();
                if (cd != null && cd.getItemCount() > 0) {
                    CharSequence t = cd.getItemAt(0).coerceToText(this);
                    if (t != null) clipboardText = t.toString();
                }
            }
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) refreshClipboard();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshClipboard();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            try {
                root.removeView(webView);
                webView.destroy();
            } catch (Exception ignored) {
            }
            webView = null;
        }
        super.onDestroy();
    }
}
