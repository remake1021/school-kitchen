package com.schoolkitchen.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

/**
 * 학교별 주방기구 내용연수 조회 — 안드로이드 껍데기(WebView) 앱.
 *
 * - https://remake1021.github.io/school-kitchen/ 을 그대로 띄운다(앱 안의 화면·데이터는 웹과 같다).
 * - 위치 권한을 런타임으로 요청하고, 웹의 '가까운 순(5km)'이 이 기기의 위치를 쓸 수 있게 한다.
 * - tel: / nmap: / intent: / 외부 https 링크는 해당 앱이나 브라우저로 넘긴다.
 * - 뒤로가기: 웹의 history(상세·팝업)를 먼저 닫고, 최상위 목록에서는 두 번 눌러야 종료 확인창이 뜬다.
 */
public class MainActivity extends Activity {

    private static final String START_URL = "https://remake1021.github.io/school-kitchen/";
    private static final String HOME_HOST = "remake1021.github.io";
    private static final String APP_ID = "com.schoolkitchen.app";
    private static final int REQ_LOCATION = 1001;

    private WebView web;
    private GeolocationPermissions.Callback geoCallback;
    private String geoOrigin;
    private long lastBackAt = 0L;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);

        getWindow().setStatusBarColor(Color.parseColor("#123A6B"));
        getWindow().setNavigationBarColor(Color.parseColor("#123A6B"));

        web = new WebView(this);
        web.setLayoutParams(new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        web.setBackgroundColor(Color.parseColor("#123A6B"));
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setGeolocationEnabled(true);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setSupportMultipleWindows(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setBuiltInZoomControls(false);
        s.setSupportZoom(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + " SchoolKitchenApp/1.0 (" + APP_ID + ")");

        CookieManager.getInstance().setAcceptCookie(true);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleUrl(request.getUrl());
            }

            @Override
            @SuppressWarnings("deprecation")
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return handleUrl(Uri.parse(url));
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback callback) {
                if (checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)
                        == PackageManager.PERMISSION_GRANTED) {
                    callback.invoke(origin, true, false);
                    return;
                }
                geoCallback = callback;
                geoOrigin = origin;
                requestPermissions(new String[]{
                        android.Manifest.permission.ACCESS_FINE_LOCATION,
                        android.Manifest.permission.ACCESS_COARSE_LOCATION}, REQ_LOCATION);
            }
        });

        web.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (ActivityNotFoundException e) {
                toast("내려받을 앱이 없습니다.");
            }
        });

        if (state != null) {
            web.restoreState(state);
        } else {
            web.loadUrl(START_URL);
        }
    }

    /** 웹에서 넘어온 주소를 앱 안/밖으로 나눠 처리한다. true = 이 앱이 처리했다. */
    private boolean handleUrl(Uri uri) {
        if (uri == null) return false;
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase();

        if (scheme.equals("http") || scheme.equals("https")) {
            String host = uri.getHost() == null ? "" : uri.getHost();
            return !host.equalsIgnoreCase(HOME_HOST) && openExternal(uri);
        }
        if (scheme.equals("intent")) {
            return handleIntentUri(uri);
        }
        if (scheme.equals("nmap") || scheme.equals("nmap-web")) {
            if (openExternal(uri)) return true;
            // 네이버 지도 앱이 없으면 지도 웹으로
            return openInWeb("https://map.naver.com/p/search/" + Uri.encode(uri.getQueryParameter("dname")));
        }
        if (scheme.equals("tel")) {
            try {
                startActivity(new Intent(Intent.ACTION_DIAL, uri));
            } catch (ActivityNotFoundException e) {
                toast("전화 앱을 열 수 없습니다.");
            }
            return true;
        }
        if (scheme.equals("mailto") || scheme.equals("sms") || scheme.equals("kakaomap")
                || scheme.equals("market")) {
            return openExternal(uri);
        }
        return openExternal(uri);
    }

    /** intent://... #Intent;scheme=nmap;package=...;S.browser_fallback_url=...;end */
    private boolean handleIntentUri(Uri uri) {
        try {
            Intent it = Intent.parseUri(uri.toString(), Intent.URI_INTENT_SCHEME);
            it.addCategory(Intent.CATEGORY_BROWSABLE);
            it.setComponent(null);
            startActivity(it);
            return true;
        } catch (Exception e) {
            String fallback = null;
            try {
                fallback = Intent.parseUri(uri.toString(), Intent.URI_INTENT_SCHEME)
                        .getStringExtra("browser_fallback_url");
            } catch (Exception ignored) {
            }
            if (fallback != null && !fallback.isEmpty()) return openInWeb(fallback);
            toast("설치된 앱이 없어 열지 못했습니다.");
            return true;
        }
    }

    private boolean openExternal(Uri uri) {
        try {
            Intent it = new Intent(Intent.ACTION_VIEW, uri);
            it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(it);
            return true;
        } catch (ActivityNotFoundException e) {
            return false;
        }
    }

    private boolean openInWeb(String url) {
        if (web != null) {
            web.loadUrl(url);
            return true;
        }
        return false;
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode != REQ_LOCATION || geoCallback == null) return;
        boolean granted = false;
        for (int r : results) {
            if (r == PackageManager.PERMISSION_GRANTED) granted = true;
        }
        geoCallback.invoke(geoOrigin, granted, false);
        geoCallback = null;
        geoOrigin = null;
        if (!granted) toast("위치 권한을 허용해야 '가까운 순'을 쓸 수 있습니다.");
    }

    @Override
    public void onBackPressed() {
        if (web == null) {
            super.onBackPressed();
            return;
        }
        web.evaluateJavascript(
                "(function(){try{return (window.__pkBack&&window.__pkBack())||'0';}catch(e){return '0';}})()",
                value -> {
                    boolean handled = value != null && value.contains("1");
                    if (handled) return;                       // 상세·팝업을 닫았다
                    if (web.canGoBack()) {
                        web.goBack();
                        return;
                    }
                    long now = System.currentTimeMillis();
                    if (now - lastBackAt < 2500L) {
                        askExit();                             // 두 번째 뒤로가기 → 종료 확인
                    } else {
                        lastBackAt = now;
                        toast("뒤로가기를 한 번 더 누르면 종료됩니다");
                    }
                });
    }

    private void askExit() {
        new AlertDialog.Builder(this)
                .setTitle("종료하시겠습니까?")
                .setMessage("주방기구 내용연수 조회를 닫습니다.")
                .setPositiveButton("종료", (d, w) -> finish())
                .setNegativeButton("취소", null)
                .show();
    }

    private void toast(String msg) {
        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (web != null) web.saveState(out);
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.setWebChromeClient(null);
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
