package com.longbox.reader;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.*;
import android.graphics.pdf.PdfRenderer;
import android.net.Uri;
import android.os.*;
import android.util.Base64;
import android.view.*;
import android.webkit.*;
import java.io.*;
import java.net.*;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

public class MainActivity extends Activity implements Core.Platform {
    static final String HOST = "longbox.local";
    WebView web;
    Core core;
    boolean reading;
    final ExecutorService work = Executors.newFixedThreadPool(3);
    final ExecutorService scans = Executors.newSingleThreadExecutor();
    private boolean hadAccess;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        core = new Core(this, getCacheDir());
        hadAccess = hasAccess();
        web = new WebView(this);
        web.setBackgroundColor(night() ? 0xFF121B2F : 0xFFE6EBF1);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setTextZoom(100);
        web.addJavascriptInterface(new Bridge(), "Native");
        web.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (!HOST.equals(u.getHost())) return reply(Core.Response.text(403, "Blocked", "text/plain"));
                return reply(core.handle(u.getPath()));
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v, String url) {
                return !HOST.equals(Uri.parse(url).getHost());
            }
        });
        setContentView(web);
        web.loadUrl("https://" + HOST + "/");
    }

    /** The app has a page of its own; nothing it shows may load anything else. */
    static WebResourceResponse reply(Core.Response r) {
        String m = r.mime;
        boolean text = m.startsWith("text/") || m.endsWith("json") || m.endsWith("xml");
        WebResourceResponse w = new WebResourceResponse(m, text ? "utf-8" : null, r.body);
        Map<String, String> h = new HashMap<String, String>();
        h.put("Cache-Control", r.cache ? "max-age=86400" : "no-store");
        if (r.untrusted) h.put("Content-Security-Policy", "default-src 'self' data: 'unsafe-inline'; script-src 'none'; connect-src 'none'");
        w.setStatusCodeAndReasonPhrase(r.status, r.status == 200 ? "OK" : "Not Found");
        w.setResponseHeaders(h);
        return w;
    }

    boolean night() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    void emit(final String name, final String json) {
        runOnUiThread(new Runnable() { public void run() {
            if (web != null) web.evaluateJavascript("window.LB&&LB.on(" + Core.q(name) + "," + json + ")", null);
        } });
    }

    // ---- file access ---------------------------------------------------------

    boolean hasAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            try { return (Boolean) Environment.class.getMethod("isExternalStorageManager").invoke(null); }
            catch (Exception e) { return false; }
        }
        return checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
    }

    void askAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            try { startActivity(new Intent("android.settings.MANAGE_APP_ALL_FILES_ACCESS_PERMISSION", Uri.parse("package:" + getPackageName()))); }
            catch (Exception e) { startActivity(new Intent("android.settings.MANAGE_ALL_FILES_ACCESS_PERMISSION")); }
        } else requestPermissions(new String[] { Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE }, 1);
    }
    @Override public void onRequestPermissionsResult(int c, String[] p, int[] g) { accessCheck(); }
    void accessCheck() {
        boolean now = hasAccess();
        if (now != hadAccess) { hadAccess = now; emit("access", String.valueOf(now)); }
    }

    /** Built-in storage plus any SD card. */
    List<File> volumes() {
        List<File> out = new ArrayList<File>();
        out.add(Environment.getExternalStorageDirectory());
        for (File f : getExternalFilesDirs(null)) {
            if (f == null) continue;
            int i = f.getPath().indexOf("/Android/");
            if (i > 0) { File v = new File(f.getPath().substring(0, i)); if (!out.contains(v)) out.add(v); }
        }
        return out;
    }
    static File comicsDir() { File d = new File(Environment.getExternalStorageDirectory(), "Comics"); d.mkdirs(); return d; }

    // ---- lifecycle -------------------------------------------------------------

    @Override protected void onResume() {
        super.onResume();
        web.onResume();
        accessCheck();
        if (BrowseActivity.saved) { BrowseActivity.saved = false; emit("downloaded", "{}"); }
    }
    @Override protected void onPause() {
        web.evaluateJavascript("window.LB&&LB.flush()", null);
        super.onPause();
    }
    @Override protected void onDestroy() { work.shutdown(); scans.shutdown(); WebView w = web; web = null; w.destroy(); super.onDestroy(); }
    @Override public void onConfigurationChanged(Configuration c) { super.onConfigurationChanged(c); emit("night", String.valueOf(night())); }
    @Override public void onWindowFocusChanged(boolean f) { super.onWindowFocusChanged(f); if (f) bars(); }
    @Override public void onBackPressed() {
        web.evaluateJavascript("!!(window.LB&&LB.back())", new ValueCallback<String>() {
            public void onReceiveValue(String v) { if (!"true".equals(v)) moveTaskToBack(true); }
        });
    }
    @Override public boolean onKeyDown(int k, KeyEvent e) {
        if (reading && (k == KeyEvent.KEYCODE_VOLUME_DOWN || k == KeyEvent.KEYCODE_VOLUME_UP)) {
            emit("key", k == KeyEvent.KEYCODE_VOLUME_DOWN ? "1" : "-1"); return true;
        }
        return super.onKeyDown(k, e);
    }
    @Override public boolean onKeyUp(int k, KeyEvent e) {
        return reading && (k == KeyEvent.KEYCODE_VOLUME_DOWN || k == KeyEvent.KEYCODE_VOLUME_UP) || super.onKeyUp(k, e);
    }

    private boolean dark; private int barColor = 0;
    void bars() {
        View d = getWindow().getDecorView();
        int f = 0;
        if (reading) f = View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE;
        else if (!dark) f = 0x2000 | (Build.VERSION.SDK_INT >= 26 ? 0x10 : 0); // dark icons on light bars
        d.setSystemUiVisibility(f);
        if (barColor != 0) {
            getWindow().setStatusBarColor(barColor);
            getWindow().setNavigationBarColor(!dark && Build.VERSION.SDK_INT < 26 ? 0xFF000000 : barColor);
        }
    }

    // ---- Core.Platform -----------------------------------------------------------

    public InputStream asset(String name) throws IOException { return getAssets().open(name); }

    public byte[] shrink(byte[] img, int maxW) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(img, 0, img.length, o);
        if (o.outWidth <= 0) return null;
        int s = 1;
        while (o.outWidth / (s * 2) >= maxW) s *= 2;
        o.inJustDecodeBounds = false; o.inSampleSize = s; o.inPreferredConfig = Bitmap.Config.RGB_565;
        Bitmap b = BitmapFactory.decodeByteArray(img, 0, img.length, o);
        if (b == null) return null;
        if (b.getWidth() > maxW) {
            Bitmap c = Bitmap.createScaledBitmap(b, maxW, Math.max(1, b.getHeight() * maxW / b.getWidth()), true);
            b.recycle(); b = c;
        }
        return jpeg(b, 84);
    }
    static byte[] jpeg(Bitmap b, int quality) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(1 << 16);
        b.compress(Bitmap.CompressFormat.JPEG, quality, out);
        b.recycle();
        return out.toByteArray();
    }

    private static final Object PDF = new Object();
    public int pdfPages(File f) throws Exception {
        synchronized (PDF) {
            ParcelFileDescriptor fd = ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
            try { PdfRenderer r = new PdfRenderer(fd); try { return r.getPageCount(); } finally { r.close(); } }
            finally { fd.close(); }
        }
    }
    public byte[] pdfPage(File f, int n, int width) throws Exception {
        synchronized (PDF) {
            ParcelFileDescriptor fd = ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
            try {
                PdfRenderer r = new PdfRenderer(fd);
                try {
                    PdfRenderer.Page p = r.openPage(n);
                    try {
                        int h = Math.max(1, Math.min(width * 4, (int) ((long) width * p.getHeight() / p.getWidth())));
                        Bitmap b = Bitmap.createBitmap(width, h, Bitmap.Config.ARGB_8888);
                        b.eraseColor(Color.WHITE);
                        p.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
                        return jpeg(b, 90);
                    } finally { p.close(); }
                } finally { r.close(); }
            } finally { fd.close(); }
        }
    }

    // ---- network -------------------------------------------------------------------

    /** Sign-in for a saved library, sent only to that library's own address. */
    String auth(String url) {
        try {
            URL u = new URL(url);
            JSONArray a = new JSONArray(load("catalogs"));
            for (int i = 0; i < a.length(); i++) {
                JSONObject c = a.getJSONObject(i);
                URL k = new URL(c.getString("url"));
                String user = c.optString("user");
                if (user.length() > 0 && k.getProtocol().equals(u.getProtocol()) && k.getHost().equalsIgnoreCase(u.getHost()) && port(k) == port(u))
                    return "Basic " + Base64.encodeToString((user + ":" + c.optString("pass")).getBytes("UTF-8"), Base64.NO_WRAP);
            }
        } catch (Exception e) { /* no saved sign-in */ }
        return null;
    }
    static int port(URL u) { return u.getPort() < 0 ? u.getDefaultPort() : u.getPort(); }

    HttpURLConnection connect(String url, String cookie, String agent) throws IOException {
        for (int hop = 0; hop < 6; hop++) {
            URL u = new URL(url);
            if (!u.getProtocol().equals("http") && !u.getProtocol().equals("https")) throw new IOException("Unsupported link.");
            HttpURLConnection c = (HttpURLConnection) u.openConnection();
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(15000); c.setReadTimeout(30000);
            c.setRequestProperty("User-Agent", agent != null ? agent : "Longbox/1.0 (Android comic reader)");
            String a = auth(url);
            if (a != null) c.setRequestProperty("Authorization", a);
            if (cookie != null) { String k = android.webkit.CookieManager.getInstance().getCookie(url); if (k != null) c.setRequestProperty("Cookie", k); }
            int code = c.getResponseCode();
            if (code >= 300 && code < 400 && c.getHeaderField("Location") != null) {
                url = new URL(u, c.getHeaderField("Location")).toString(); c.disconnect(); continue;
            }
            if (code == 401 || code == 403) throw new IOException("The library didn't accept that sign-in.");
            if (code >= 400) throw new IOException("The site answered with error " + code + ".");
            return c;
        }
        throw new IOException("Too many redirects.");
    }
    static byte[] capped(InputStream in, int max) throws IOException {
        try {
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            byte[] b = new byte[16384];
            for (int n; (n = in.read(b)) > 0; ) { o.write(b, 0, n); if (o.size() > max) throw new IOException("The answer was too big."); }
            return o.toByteArray();
        } finally { in.close(); }
    }
    public byte[] net(String url) throws Exception { return shrink(capped(connect(url, null, null).getInputStream(), 12 << 20), 420); }

    static String why(Exception e) {
        if (e instanceof UnknownHostException) return "Can't find that address. Check your internet connection.";
        if (e instanceof SocketTimeoutException || e instanceof ConnectException) return "No answer from that address.";
        if (e.getClass() == IOException.class && e.getMessage() != null) return e.getMessage();
        return "The connection failed.";
    }

    interface Progress { void at(long done, long total); }

    static File fetch(HttpURLConnection c, String name, Progress p) throws IOException {
        File dir = comicsDir(), part = File.createTempFile(".get", ".part", dir);
        long total = c.getContentLength(), done = 0, last = 0;
        try {
            InputStream in = c.getInputStream(); FileOutputStream out = new FileOutputStream(part);
            try {
                byte[] b = new byte[1 << 16];
                for (int n; (n = in.read(b)) > 0; ) {
                    out.write(b, 0, n); done += n;
                    long now = SystemClock.uptimeMillis();
                    if (now - last > 250) { last = now; p.at(done, total); }
                }
            } finally { in.close(); out.close(); }
            if (total > 0 && done < total) throw new IOException("The download was cut off. Try again.");
            return Core.place(part, dir, Core.safeName(name));
        } finally { part.delete(); }
    }

    // ---- saved data -------------------------------------------------------------------

    static final List<String> STORES = Arrays.asList("state", "settings", "catalogs");
    String load(String n) {
        if (!STORES.contains(n)) return "";
        try { return new String(Core.readAll(new FileInputStream(new File(getFilesDir(), n + ".json"))), "UTF-8"); }
        catch (IOException e) { return ""; }
    }

    /** What the UI can ask the phone to do. */
    class Bridge {
        @JavascriptInterface public boolean hasAccess() { return MainActivity.this.hasAccess(); }
        @JavascriptInterface public void askAccess() { runOnUiThread(new Runnable() { public void run() { MainActivity.this.askAccess(); } }); }
        @JavascriptInterface public boolean night() { return MainActivity.this.night(); }
        @JavascriptInterface public String load(String n) { return MainActivity.this.load(n); }
        @JavascriptInterface public boolean save(String n, String json) {
            if (!STORES.contains(n)) return false;
            synchronized (STORES) {
                try { Core.write(new File(getFilesDir(), n + ".json"), json.getBytes("UTF-8")); return true; }
                catch (IOException e) { return false; }
            }
        }
        @JavascriptInterface public void scan(final String foldersJson, final boolean everywhere) {
            scans.execute(new Runnable() { public void run() {
                List<File> picked = new ArrayList<File>();
                try { JSONArray a = new JSONArray(foldersJson); for (int i = 0; i < a.length(); i++) picked.add(new File(a.getString(i))); }
                catch (JSONException e) { /* scan without them */ }
                picked.add(new File(Environment.getExternalStorageDirectory(), "Comics"));
                emit("scan", core.scan(everywhere ? MainActivity.this.volumes() : new ArrayList<File>(), picked));
            } });
        }
        @JavascriptInterface public String volumes() {
            StringBuilder b = new StringBuilder("[");
            for (File f : MainActivity.this.volumes()) { if (b.length() > 1) b.append(','); b.append(Core.q(f.getPath())); }
            return b.append("]").toString();
        }
        @JavascriptInterface public String listDirs(String p) { return core.listDirs(p); }
        @JavascriptInterface public boolean remove(String id) { return core.delete(id); }
        @JavascriptInterface public void look(final boolean isDark, final String color, final boolean isReading) {
            runOnUiThread(new Runnable() { public void run() {
                dark = isDark; barColor = Color.parseColor(color); reading = isReading;
                if (isReading) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                bars();
            } });
        }
        @JavascriptInterface public boolean saveThumb(String id, String b64) {
            try { core.saveThumb(id, Base64.decode(b64, 0)); return true; } catch (Exception e) { return false; }
        }
        @JavascriptInterface public boolean rarBegin(String id) { try { core.rarBegin(id); return true; } catch (IOException e) { return false; } }
        @JavascriptInterface public boolean rarPage(String id, String n, String b64) {
            try { core.rarPage(id, n, Base64.decode(b64, 0)); return true; } catch (Exception e) { return false; }
        }
        @JavascriptInterface public boolean rarEnd(String id) { try { return core.rarEnd(id); } catch (IOException e) { return false; } }
        @JavascriptInterface public void rarAbort() { core.rarAbort(); }
        @JavascriptInterface public void http(final String req, final String url) {
            work.execute(new Runnable() { public void run() {
                String out;
                try { out = "{\"req\":" + Core.q(req) + ",\"ok\":true,\"text\":" + Core.q(new String(capped(connect(url, null, null).getInputStream(), 8 << 20), "UTF-8")) + "}"; }
                catch (Exception e) { out = "{\"req\":" + Core.q(req) + ",\"ok\":false,\"text\":" + Core.q(why(e)) + "}"; }
                emit("http", out);
            } });
        }
        @JavascriptInterface public void download(final String req, final String url, final String name) {
            work.execute(new Runnable() { public void run() {
                try {
                    if (!MainActivity.this.hasAccess()) throw new IOException("Allow file access first so the comic can be saved.");
                    File f = fetch(connect(url, null, null), name, new Progress() {
                        public void at(long d, long t) { emit("progress", "{\"req\":" + Core.q(req) + ",\"done\":" + d + ",\"total\":" + t + "}"); }
                    });
                    emit("downloaded", "{\"req\":" + Core.q(req) + ",\"file\":" + Core.q(f.getName()) + "}");
                } catch (Exception e) { emit("failed", "{\"req\":" + Core.q(req) + ",\"why\":" + Core.q(why(e)) + "}"); }
            } });
        }
        @JavascriptInterface public void browse(final String url) {
            runOnUiThread(new Runnable() { public void run() { startActivity(new Intent(MainActivity.this, BrowseActivity.class).putExtra("url", url)); } });
        }
    }
}
