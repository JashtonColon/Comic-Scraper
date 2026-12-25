package com.longbox.reader;

import android.app.Activity;
import android.net.Uri;
import android.os.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.io.*;
import java.net.*;
import java.util.*;

/**
 * Opens a public-domain comic museum so you can sign in and tap its own download buttons.
 * Whatever you download is saved to the Comics folder. Has no access to the app's data.
 */
public class BrowseActivity extends Activity {
    static final List<String> SITES = Arrays.asList("digitalcomicmuseum.com", "comicbookplus.com");
    static volatile boolean saved;
    WebView web; TextView note;

    static boolean allowed(String url) {
        String h = Uri.parse(url).getHost();
        if (h == null) return false;
        for (String s : SITES) if (h.equals(s) || h.endsWith("." + s)) return true;
        return false;
    }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        String url = getIntent().getStringExtra("url");
        if (url == null || !allowed(url)) { finish(); return; }
        getWindow().setStatusBarColor(0xFF16213A);
        float d = getResources().getDisplayMetrics().density;
        LinearLayout col = new LinearLayout(this); col.setOrientation(LinearLayout.VERTICAL);
        LinearLayout bar = new LinearLayout(this); bar.setBackgroundColor(0xFF16213A); bar.setGravity(Gravity.CENTER_VERTICAL);
        TextView back = new TextView(this);
        back.setText("Done"); back.setTextColor(0xFFFFC72C); back.setTextSize(16); back.setGravity(Gravity.CENTER);
        back.setPadding((int) (18 * d), 0, (int) (18 * d), 0); back.setMinHeight((int) (52 * d));
        back.setOnClickListener(new View.OnClickListener() { public void onClick(View v) { finish(); } });
        note = new TextView(this);
        note.setText("Downloads go straight to your library"); note.setTextColor(0xFFE6EBF1); note.setTextSize(14);
        bar.addView(back); bar.addView(note, new LinearLayout.LayoutParams(0, -2, 1));
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setBuiltInZoomControls(true); web.getSettings().setDisplayZoomControls(false);
        web.getSettings().setUseWideViewPort(true); web.getSettings().setLoadWithOverviewMode(true);
        web.getSettings().setAllowFileAccess(false); web.getSettings().setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, String u) { return !allowed(u); }
        });
        web.setDownloadListener(new DownloadListener() {
            public void onDownloadStart(String u, String agent, String disposition, String mime, long len) { get(u, agent, disposition, mime); }
        });
        col.addView(bar, new LinearLayout.LayoutParams(-1, -2));
        col.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(col);
        web.loadUrl(url);
    }

    void say(final String s) { runOnUiThread(new Runnable() { public void run() { note.setText(s); } }); }

    void get(final String url, final String agent, final String disposition, final String mime) {
        if (!allowed(url)) return;
        say("Starting download");
        new Thread() { public void run() {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setConnectTimeout(15000); c.setReadTimeout(30000);
                c.setRequestProperty("User-Agent", agent);
                String k = android.webkit.CookieManager.getInstance().getCookie(url);
                if (k != null) c.setRequestProperty("Cookie", k);
                if (c.getResponseCode() >= 400) throw new IOException("The site answered with error " + c.getResponseCode() + ".");
                String disp = c.getHeaderField("Content-Disposition");
                File f = MainActivity.fetch(c, URLUtil.guessFileName(url, disp != null ? disp : disposition, mime), new MainActivity.Progress() {
                    public void at(long done, long total) {
                        say(total > 0 ? "Downloading, " + done * 100 / total + "%" : "Downloading, " + (done >> 20) + " MB");
                    }
                });
                saved = true;
                say("Saved " + f.getName());
            } catch (Exception e) { say(MainActivity.why(e)); }
        } }.start();
    }

    @Override public void onBackPressed() { if (web != null && web.canGoBack()) web.goBack(); else super.onBackPressed(); }
    @Override protected void onDestroy() { if (web != null) web.destroy(); super.onDestroy(); }
}
