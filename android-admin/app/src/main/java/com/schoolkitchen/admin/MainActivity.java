package com.schoolkitchen.admin;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.MediaStore;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * 학교별 주방기구 내용연수 조회 — 관리자 전용 안드로이드 껍데기(WebView) 앱.
 *
 * 직원용 앱(com.schoolkitchen.app)과 별개 앱으로 설치된다.
 * - User-Agent 에 SchoolKitchenAdmin/1.0 을 넣고 SKApp.isAdmin() 이 '1' 을 돌려주므로,
 *   같은 웹 화면이 관리자 모드(백업 저장·불러오기, 숨은 3탭 호감도·메모, 목록 색띠)로 켜진다.
 * - SKApp.saveFile(name, text) 로 내려받기(Download) 폴더에 JSON 백업을 직접 쓴다(Android 10+ MediaStore).
 * - 백업 파일은 새로 만든 것을 포함해 최대 3개만 남기고, 넘치면 가장 오래된 것부터 지운다
 *   (2026-12-05 사용자 요청: "백업파일은 3개 까지 새로생성 이후 최신백업파일 두고 가장오래된 파일 삭제").
 * - 종료 확인창에 '백업 저장' 단추를 두어, 앱을 닫기 전에 지금 기록을 바로 백업할 수 있다.
 * - 같은 확인창의 '불러오기' 단추는 누르면 곧바로 공용 Download 폴더를 초기 위치로 여는
 *   SAF(ACTION_OPEN_DOCUMENT) 파일 선택창을 띄우고(2026-12-05 수정3 — 최근 파일 자동 찾기·재확인 팝업 제거),
 *   고른 백업 JSON 을 더 묻지 않고 바로 읽어 웹의 window.__pkAdminRestore(...) 로 넘겨
 *   담당지역·방문 개월 수·호감도·메모·이력을 되살린다.
 */
public class MainActivity extends Activity {

    private static final String START_URL = "https://remake1021.github.io/school-kitchen/";
    private static final String HOME_HOST = "remake1021.github.io";
    private static final String APP_ID = "com.schoolkitchen.admin";
    private static final String UA_TAG = "SchoolKitchenAdmin/1.0";
    private static final int REQ_LOCATION = 1001;
    private static final int REQ_FILE = 1002;
    private static final int REQ_WRITE = 1003;
    private static final int REQ_PICK_BAK = 1004;

    /* 웹으로 넘길 백업 JSON 의 상한 — 이보다 크면 evaluateJavascript 로 나르기 어렵다 */
    private static final int BAK_READ_MAX = 4 * 1024 * 1024;

    /* 백업 파일 이름 — 웹의 bakFileName() 과 같은 형식(학교주방기구_백업_YYYYMMDD_HHMM.json) */
    private static final String BAK_PREFIX = "학교주방기구_백업_";
    private static final String BAK_SUFFIX = ".json";
    /* 새 백업까지 합쳐 내려받기 폴더에 남길 최대 개수 — 넘으면 가장 오래된 것부터 지운다 */
    private static final int BAK_MAX = 3;

    private WebView web;
    private GeolocationPermissions.Callback geoCallback;
    private String geoOrigin;
    private ValueCallback<Uri[]> fileCallback;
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
        s.setUserAgentString(s.getUserAgentString() + " " + UA_TAG + " (" + APP_ID + ")");

        CookieManager.getInstance().setAcceptCookie(true);

        /* 웹의 window.SKApp — 백업 파일 저장과 관리자 확인 */
        web.addJavascriptInterface(new SkBridge(), "SKApp");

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

            /* 불러오기(.json) 파일 고르기 창 */
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileCallback != null) {
                    fileCallback.onReceiveValue(null);
                    fileCallback = null;
                }
                fileCallback = callback;
                Intent it = new Intent(Intent.ACTION_GET_CONTENT);
                it.addCategory(Intent.CATEGORY_OPENABLE);
                it.setType("*/*");
                it.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                        "application/json", "text/plain", "application/octet-stream", "*/*"});
                try {
                    startActivityForResult(Intent.createChooser(it, "백업 파일 선택"), REQ_FILE);
                    return true;
                } catch (ActivityNotFoundException e) {
                    fileCallback = null;
                    callback.onReceiveValue(null);
                    toast("파일을 고를 수 있는 앱이 없습니다.");
                    return false;
                }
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

    /** 웹에서 부르는 다리 — saveFile 은 내려받기 폴더에 JSON 을 쓴다. */
    private class SkBridge {
        @JavascriptInterface
        public String saveFile(String name, String text) {
            return saveToDownloads(name, text);
        }

        @JavascriptInterface
        public String isAdmin() {
            return "1";
        }

        @JavascriptInterface
        public String appId() {
            return APP_ID;
        }
    }

    /** 내려받기(Download) 폴더에 파일을 쓴다. 성공하면 "ok", 실패하면 빈 문자열. */
    private String saveToDownloads(String name, String text) {
        if (name == null || name.trim().isEmpty() || text == null) return "";
        final String safe = name.replaceAll("[\\\\/:*?\"<>|\\r\\n\\t]", "_");
        try {
            byte[] bytes = text.getBytes(StandardCharsets.UTF_8);
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.MediaColumns.DISPLAY_NAME, safe);
                cv.put(MediaStore.MediaColumns.MIME_TYPE, "application/json");
                cv.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                if (uri == null) return "";
                OutputStream os = getContentResolver().openOutputStream(uri);
                if (os == null) return "";
                try {
                    os.write(bytes);
                    os.flush();
                } finally {
                    os.close();
                }
                /* 새 백업까지 합쳐 3개만 남긴다 — 넘으면 가장 오래된 것부터 지운다 */
                pruneBackupsApi29(BAK_MAX);
                return "ok";
            }
            /* Android 9 이하: 공용 내려받기 폴더에 직접 */
            if (checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE)
                    != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{android.Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_WRITE);
                toast("저장 권한을 허용한 뒤 다시 눌러 주세요.");
                return "";
            }
            File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
            if (!dir.exists() && !dir.mkdirs()) return "";
            File f = new File(dir, safe);
            FileOutputStream fo = new FileOutputStream(f);
            try {
                fo.write(bytes);
                fo.flush();
            } finally {
                fo.close();
            }
            /* 새 백업까지 합쳐 3개만 남긴다 — 넘으면 가장 오래된 것부터 지운다 */
            pruneBackupsLegacy(dir, BAK_MAX);
            return "ok";
        } catch (Exception e) {
            return "";
        }
    }

    private static boolean isBackupName(String name) {
        return name != null && name.startsWith(BAK_PREFIX) && name.toLowerCase().endsWith(BAK_SUFFIX);
    }

    /**
     * Android 10+ (MediaStore) — 내려받기 폴더의 백업 파일 중 최신 keep 개만 남기고 지운다.
     * 파일명이 학교주방기구_백업_YYYYMMDD_HHMM.json 이라 이름 내림차순이 곧 최신순이다.
     * 다른 앱이 만든 파일이면 지우기가 막힐 수 있어(SecurityException) 조용히 넘어간다.
     */
    private void pruneBackupsApi29(final int keep) {
        final List<Uri> uris = new ArrayList<>();
        final List<String> names = new ArrayList<>();
        final String[] proj = {
                MediaStore.MediaColumns._ID,
                MediaStore.MediaColumns.DISPLAY_NAME};
        try (Cursor c = getContentResolver().query(
                MediaStore.Downloads.EXTERNAL_CONTENT_URI, proj,
                MediaStore.MediaColumns.DISPLAY_NAME + " LIKE ?",
                new String[]{BAK_PREFIX + "%" + BAK_SUFFIX}, null)) {
            if (c != null) {
                while (c.moveToNext()) {
                    String nm = c.getString(1);
                    if (!isBackupName(nm)) continue;
                    uris.add(Uri.withAppendedPath(MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                            String.valueOf(c.getLong(0))));
                    names.add(nm);
                }
            }
        } catch (Exception e) {
            return;                              /* 목록을 못 읽으면 정리는 건너뛴다(저장은 그대로) */
        }
        if (names.size() <= keep) return;

        final List<Integer> order = new ArrayList<>();
        for (int i = 0; i < names.size(); i++) order.add(i);
        Collections.sort(order, (a, b) -> names.get(b).compareTo(names.get(a)));   /* 최신 먼저 */

        for (int k = keep; k < order.size(); k++) {
            Uri u = uris.get(order.get(k));
            try {
                getContentResolver().delete(u, null, null);
            } catch (Exception ignored) {
                /* 다른 앱이 만든 파일 등 지울 수 없는 것은 그대로 둔다 */
            }
        }
    }

    /** Android 9 이하 — 내려받기 폴더의 File 목록에서 최신 keep 개만 남기고 지운다. */
    private void pruneBackupsLegacy(File dir, int keep) {
        File[] all = dir.listFiles((d, n) -> isBackupName(n));
        if (all == null || all.length <= keep) return;
        List<File> list = new ArrayList<>();
        Collections.addAll(list, all);
        Collections.sort(list, (a, b) -> {
            int cmp = b.getName().compareTo(a.getName());      /* 이름 내림차순 = 최신 먼저 */
            return cmp != 0 ? cmp : Long.compare(b.lastModified(), a.lastModified());
        });
        for (int k = keep; k < list.size(); k++) {
            try {
                list.get(k).delete();
            } catch (Exception ignored) {
            }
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
        if (requestCode == REQ_LOCATION && geoCallback != null) {
            boolean granted = false;
            for (int r : results) {
                if (r == PackageManager.PERMISSION_GRANTED) granted = true;
            }
            geoCallback.invoke(geoOrigin, granted, false);
            geoCallback = null;
            geoOrigin = null;
            if (!granted) toast("위치 권한을 허용해야 '가까운 순'을 쓸 수 있습니다.");
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_PICK_BAK) {
            if (resultCode != RESULT_OK || data == null || data.getData() == null) return;
            /* 고른 파일을 더 묻지 않고 바로 복원한다(2026-12-05 수정3 — 재확인 팝업 제거) */
            String text = readText(data.getData());
            if (text == null || text.trim().isEmpty()) {
                toast("파일을 읽지 못했습니다.");
                return;
            }
            applyRestore(text);
            return;
        }
        if (requestCode == REQ_FILE) {
            if (fileCallback == null) return;
            Uri[] out = null;
            if (resultCode == RESULT_OK && data != null) {
                Uri u = data.getData();
                if (u != null) out = new Uri[]{u};
            }
            fileCallback.onReceiveValue(out);
            fileCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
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

    /** 종료 확인창 — 본문 위에 '백업 저장'·'불러오기' 단추를 두어 닫기 전에 백업하거나 되살릴 수 있게 한다. */
    private void askExit() {
        float d = getResources().getDisplayMetrics().density;
        int pad = Math.round(16 * d);

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(pad, Math.round(4 * d), pad, 0);

        Button bk = new Button(this);
        bk.setText("백업 저장");
        bk.setAllCaps(false);
        bk.setMinHeight(Math.round(46 * d));
        bk.setOnClickListener(v -> adminBackup());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        box.addView(bk, lp);

        Button ld = new Button(this);
        ld.setText("불러오기");
        ld.setAllCaps(false);
        ld.setMinHeight(Math.round(46 * d));
        ld.setOnClickListener(v -> adminRestoreStart());
        LinearLayout.LayoutParams lp2 = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp2.topMargin = Math.round(6 * d);
        box.addView(ld, lp2);

        AlertDialog dlg = new AlertDialog.Builder(this)
                .setTitle("종료하시겠습니까?")
                .setMessage("주방기구 내용연수 조회를 닫습니다.\n닫기 전에 지금 기록(담당지역·방문 개월 수·호감도·메모)을 백업해 두거나, 내려받기 폴더의 백업 파일로 불러올 수 있습니다.")
                .setView(box)
                .setNegativeButton("취소", null)
                .setPositiveButton("종료", (d2, w) -> finish())
                .create();
        dlg.show();
    }

    /* ---------- 불러오기 — 파일 선택창에서 고른 백업을 바로 복원 ---------- */

    /** '불러오기' — 곧바로 공용 Download 폴더를 초기 위치로 여는 파일 선택창(SAF)을 띄운다. */
    private void adminRestoreStart() {
        if (web == null) return;
        pickBackupFile();
    }

    private String readText(Uri uri) {
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            return in == null ? null : readAll(in);
        } catch (Exception e) {
            return null;
        }
    }

    private static String readAll(InputStream in) throws java.io.IOException {
        ByteArrayOutputStream bo = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) {
            bo.write(buf, 0, n);
            if (bo.size() > BAK_READ_MAX) return null;     /* 너무 큰 파일은 백업으로 보지 않는다 */
        }
        return bo.toString("UTF-8");
    }

    /** SAF 파일 선택창 — 공용 Download 폴더를 초기 위치로 열고, 백업 JSON 을 직접 고르게 한다. */
    private void pickBackupFile() {
        Intent it = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        it.addCategory(Intent.CATEGORY_OPENABLE);
        /* 모든 파일을 보여 준다 — 파일 앱이 백업 JSON 을 application/json·text/plain·octet-stream
           중 무엇으로 알리든 목록에서 빠지지 않게 하고, 백업이 아닌 파일은 __pkAdminRestore 가 걸러 낸다. */
        it.setType("*/*");
        if (Build.VERSION.SDK_INT >= 26) {
            it.putExtra(DocumentsContract.EXTRA_INITIAL_URI,
                    Uri.parse("content://com.android.externalstorage.documents/document/primary%3ADownload"));
        }
        try {
            startActivityForResult(it, REQ_PICK_BAK);   /* 고르면 추가 확인 없이 바로 복원한다 */
        } catch (ActivityNotFoundException e) {
            toast("파일을 고를 수 있는 앱이 없습니다.");
        }
    }

    /** 읽은 JSON 을 웹의 __pkAdminRestore 로 넘겨 복원하고 결과를 토스트로 알린다. */
    private void applyRestore(String json) {
        if (web == null) return;
        if (json == null || json.trim().isEmpty()) {
            toast("백업 내용이 비어 있습니다.");
            return;
        }
        if (json.length() > BAK_READ_MAX) {
            toast("백업 파일이 너무 큽니다.");
            return;
        }
        String arg;
        try {
            arg = JSONObject.quote(json);
        } catch (Exception e) {
            toast("불러오지 못했습니다.");
            return;
        }
        String js = "(function(){try{"
                + "if(!window.__pkAdminRestore) return 'OLD';"
                + "return window.__pkAdminRestore(" + arg + ");"
                + "}catch(e){return 'ERR|화면에서 불러오지 못했습니다.';}})()";
        web.evaluateJavascript(js, value -> {
            String res = jsString(value);
            if (res.startsWith("OK|")) {
                toast("불러왔습니다 · " + res.substring(3));
            } else if (res.startsWith("ERR|")) {
                toast(res.substring(4));
            } else if ("OLD".equals(res)) {
                toast("웹 화면이 아직 새 판이 아닙니다. 잠시 뒤 다시 시도해 주세요.");
            } else {
                toast("불러오지 못했습니다.");
            }
        });
    }

    /** evaluateJavascript 의 결과(JSON 문자열)를 풀어 놓는다 */
    private static String jsString(String v) {
        if (v == null) return "";
        v = v.trim();
        if (v.equals("null")) return "";
        if (v.length() < 2 || !v.startsWith("\"") || !v.endsWith("\"")) return v;
        String s = v.substring(1, v.length() - 1);
        StringBuilder sb = new StringBuilder(s.length());
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '\\' && i + 1 < s.length()) {
                char n = s.charAt(++i);
                switch (n) {
                    case 'n': sb.append('\n'); break;
                    case 'r': sb.append('\r'); break;
                    case 't': sb.append('\t'); break;
                    case 'b': sb.append('\b'); break;
                    case 'f': sb.append('\f'); break;
                    case 'u':
                        if (i + 4 < s.length()) {
                            try {
                                sb.append((char) Integer.parseInt(s.substring(i + 1, i + 5), 16));
                                i += 4;
                            } catch (Exception ignored) {
                            }
                        }
                        break;
                    default: sb.append(n);
                }
            } else {
                sb.append(c);
            }
        }
        return sb.toString();
    }

    /** 웹의 백업 만들기를 불러 내려받기 폴더에 저장하고 토스트로 알린다. 확인창은 그대로 둔다. */
    private void adminBackup() {
        if (web == null) return;
        web.evaluateJavascript(
                "(function(){try{return (window.__pkAdminBackup&&window.__pkAdminBackup())||'';}catch(e){return '';}})()",
                value -> {
                    String name = value == null ? "" : value;
                    if (name.startsWith("\"") && name.endsWith("\"") && name.length() >= 2) {
                        name = name.substring(1, name.length() - 1);
                    }
                    if (!name.isEmpty() && !"null".equals(name)) {
                        toast("내려받기 폴더에 백업 저장 완료");
                    } else {
                        toast("백업을 저장하지 못했습니다. 잠시 뒤 다시 눌러 주세요.");
                    }
                });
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
