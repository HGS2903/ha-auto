package io.github.hgs2903.haauto;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;

/** HA Auto – Hülle um die Web-App aus Home Assistant (Server-Adresse wird beim ersten Start eingegeben). */
public class MainActivity extends Activity {

    static final String SERVER = "server";
    private String basis;   // z. B. https://mein-ha.example.org:8123
    private String host;
    private String start;
    private static final int DATEI_WAHL = 7;

    private WebView web;
    private ValueCallback<Uri[]> dateiRueckruf;
    private boolean fehlerSeite = false;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle zustand) {
        super.onCreate(zustand);
        FrameLayout wurzel = new FrameLayout(this);
        wurzel.setBackgroundColor(Color.parseColor("#0B1226"));
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#0B1226"));
        wurzel.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(wurzel);

        // Android 15 zeichnet bis unter Status- und Navigationsleiste: Platz dafür freihalten (auch für die Tastatur)
        wurzel.setOnApplyWindowInsetsListener((v, insets) -> {
            int typen = WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime();
            android.graphics.Insets i = Build.VERSION.SDK_INT >= 30 ? insets.getInsets(typen) : null;
            if (i != null) v.setPadding(i.left, i.top, i.right, i.bottom);
            else v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setSupportMultipleWindows(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setAllowFileAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " HAAutoApp/1.1");
        CookieManager.getInstance().setAcceptCookie(true);
        web.addJavascriptInterface(new Bruecke(), "HAAutoAndroid");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest anfrage) {
                Uri u = anfrage.getUrl();
                String sch = u.getScheme();
                if (host != null && ("https".equals(sch) || "http".equals(sch)) && host.equalsIgnoreCase(u.getHost())) return false;
                extern(u);   // Google Maps, OpenStreetMap-Links usw. in der passenden App öffnen
                return true;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest anfrage, WebResourceError fehler) {
                if (anfrage.isForMainFrame()) zeigeFehler(String.valueOf(fehler.getDescription()));
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                CookieManager.getInstance().flush();
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> rueckruf, FileChooserParams p) {
                if (dateiRueckruf != null) dateiRueckruf.onReceiveValue(null);
                dateiRueckruf = rueckruf;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("image/*");
                try {
                    startActivityForResult(Intent.createChooser(i, "Foto wählen"), DATEI_WAHL);
                } catch (ActivityNotFoundException e) {
                    dateiRueckruf = null;
                    return false;
                }
                return true;
            }
        });

        if (!serverLaden()) zeigeEinrichtung("");
        else if (zustand != null) web.restoreState(zustand);
        else web.loadUrl(start);
    }

    /** Gespeicherte Server-Adresse lesen; false = noch keine eingegeben. */
    private boolean serverLaden() {
        basis = getSharedPreferences(io.github.hgs2903.haauto.auto.Daten.PREFS, MODE_PRIVATE).getString(SERVER, "");
        if (basis == null || basis.isEmpty()) { basis = null; host = null; start = null; return false; }
        host = Uri.parse(basis).getHost();
        start = basis + "/ha_auto/";
        return true;
    }

    /** Adresse vereinheitlichen: Schema ergänzen, Pfad und Schrägstrich am Ende weg. */
    static String normalisieren(String eingabe) {
        String t = eingabe == null ? "" : eingabe.trim();
        if (t.isEmpty()) return null;
        if (!t.matches("(?i)^https?://.*")) t = "https://" + t;
        Uri u = Uri.parse(t);
        if (u.getHost() == null || u.getHost().isEmpty()) return null;
        return u.getScheme().toLowerCase() + "://" + u.getHost() + (u.getPort() > 0 ? ":" + u.getPort() : "");
    }

    /** Erster Start bzw. „Server ändern“: Eingabe der Home-Assistant-Adresse. */
    private void zeigeEinrichtung(String hinweis) {
        fehlerSeite = false;
        String alt = basis == null ? "" : android.text.TextUtils.htmlEncode(basis);
        String html = "<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>body{margin:0;min-height:100vh;display:flex;flex-direction:column;justify-content:center;"
                + "background:linear-gradient(#1bbcf1,#8fdcf7 30%,#fff 60%,#e4e7eb);color:#0b1226;font-family:system-ui,sans-serif;padding:28px;box-sizing:border-box}"
                + "h1{font-size:26px;margin:0 0 6px}p{margin:0 0 18px;font-size:15px;color:#33415c}"
                + "input{width:100%;box-sizing:border-box;font-size:17px;padding:14px;border-radius:14px;border:1.5px solid #1bbcf1;margin-bottom:14px}"
                + "button{width:100%;border:0;border-radius:14px;padding:15px;font-size:17px;font-weight:700;color:#fff;background:#1bbcf1}"
                + "small{display:block;margin-top:14px;color:#55607a}.f{color:#c0172b;font-weight:600}</style></head><body>"
                + "<h1>HA Auto einrichten</h1><p>Adresse deines Home Assistant, so wie du sie im Browser öffnest.</p>"
                + (hinweis.isEmpty() ? "" : "<p class='f'>" + android.text.TextUtils.htmlEncode(hinweis) + "</p>")
                + "<input id='a' type='url' autocapitalize='none' autocorrect='off' placeholder='https://mein-ha.example.org' value='" + alt + "'>"
                + "<button onclick=\"HAAutoAndroid.serverSetzen(document.getElementById('a').value)\">Weiter</button>"
                + "<small>Beispiele: https://abc123.ui.nabu.casa · http://192.168.1.20:8123<br>Die Integration HA Auto muss dort installiert sein.</small>"
                + "</body></html>";
        web.loadDataWithBaseURL("https://ha-auto.einrichtung/", html, "text/html", "utf-8", null);
    }

    private void extern(Uri u) {
        try {
            Intent i = "intent".equals(u.getScheme()) ? Intent.parseUri(u.toString(), Intent.URI_INTENT_SCHEME)
                    : new Intent(Intent.ACTION_VIEW, u);
            /* Web-Links wie gehabt; App-Schemata wie osmand.api:// sind nicht als BROWSABLE angemeldet */
            String sch = u.getScheme() == null ? "" : u.getScheme();
            if (sch.equals("http") || sch.equals("https")) i.addCategory(Intent.CATEGORY_BROWSABLE);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        } catch (Exception e) {
            Toast.makeText(this, u.getScheme() != null && u.getScheme().startsWith("osmand") ? "OsmAnd ist nicht installiert" : "Link kann nicht geöffnet werden", Toast.LENGTH_SHORT).show();
        }
    }

    private void zeigeFehler(String grund) {
        fehlerSeite = true;
        String html = "<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;"
                + "background:#0b1226;color:#fff;font-family:system-ui,sans-serif;text-align:center;padding:24px;box-sizing:border-box}"
                + "h1{font-size:22px;margin:0 0 8px}p{color:#b9c3e6;margin:0 0 22px;font-size:15px}"
                + "button{border:0;border-radius:14px;padding:14px 28px;font-size:17px;font-weight:700;color:#fff;"
                + "background:linear-gradient(135deg,#4c8dff,#6a4dff)}</style></head><body>"
                + "<h1>Home Assistant nicht erreichbar</h1><p>Bitte Internetverbindung prüfen.<br><small>"
                + android.text.TextUtils.htmlEncode(grund) + "</small></p>"
                + "<button onclick=\"location.href='" + start + "'\">Erneut versuchen</button>"
                + "<p style='margin-top:18px'><a style='color:#8fdcf7' href='#' onclick='HAAutoAndroid.serverAendern();return false'>Server-Adresse ändern</a></p></body></html>";
        web.loadDataWithBaseURL(basis + "/ha_auto_offline", html, "text/html", "utf-8", null);
    }

    @Override
    protected void onActivityResult(int code, int ergebnis, Intent daten) {
        if (code == DATEI_WAHL && dateiRueckruf != null) {
            Uri[] wahl = null;
            if (ergebnis == RESULT_OK && daten != null && daten.getData() != null) wahl = new Uri[]{daten.getData()};
            dateiRueckruf.onReceiveValue(wahl);
            dateiRueckruf = null;
            return;
        }
        super.onActivityResult(code, ergebnis, daten);
    }

    @Override
    public void onBackPressed() {
        // erst ein offenes Blatt in der App schließen, dann zurück, dann App in den Hintergrund
        web.evaluateJavascript("(function(){var h=document.getElementById('sheet-huelle');"
                + "if(h&&!h.hidden&&window.T&&T.ui){T.ui.zu();return 1}return 0})()", r -> {
            if ("1".equals(r)) return;
            if (web.canGoBack() && !fehlerSeite) web.goBack();
            else moveTaskToBack(true);
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        if (fehlerSeite && start != null) { fehlerSeite = false; web.loadUrl(start); return; }
        web.evaluateJavascript("window.T&&T.start&&T.start.aktualisieren&&T.daten&&T.daten.geladen&&T.start.aktualisieren()", null);
    }

    @Override
    protected void onPause() {
        web.onPause();
        CookieManager.getInstance().flush();
        super.onPause();
    }

    @Override
    protected void onSaveInstanceState(Bundle aus) {
        super.onSaveInstanceState(aus);
        web.saveState(aus);
    }

    /** Wird aus export.js aufgerufen: Datei speichern (Downloads) und Teilen anbieten. */
    private class Bruecke {
        /** Link/App-Schema öffnen (z. B. osmand.api://navigate?… für die direkte Führung in OsmAnd). */
        @JavascriptInterface
        public void oeffnen(String uri) {
            runOnUiThread(() -> {
                try { extern(Uri.parse(uri)); }
                catch (Exception e) { Toast.makeText(MainActivity.this, "Link kann nicht geöffnet werden", Toast.LENGTH_SHORT).show(); }
            });
        }

        @JavascriptInterface
        public void speichern(String name, String base64, String typ) {
            final String sicher = name.replaceAll("[^A-Za-z0-9._ -]", "_");
            try {
                byte[] daten = Base64.decode(base64, Base64.DEFAULT);
                File ordner = new File(getCacheDir(), "export");
                ordner.mkdirs();
                File datei = new File(ordner, sicher);
                try (FileOutputStream f = new FileOutputStream(datei)) { f.write(daten); }
                boolean gespeichert = false;
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues w = new ContentValues();
                    w.put(MediaStore.MediaColumns.DISPLAY_NAME, sicher);
                    w.put(MediaStore.MediaColumns.MIME_TYPE, typ);
                    w.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/HA Auto");
                    Uri ziel = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, w);
                    if (ziel != null) {
                        try (OutputStream o = getContentResolver().openOutputStream(ziel)) { o.write(daten); }
                        gespeichert = true;
                    }
                }
                final boolean ok = gespeichert;
                runOnUiThread(() -> {
                    if (ok) Toast.makeText(MainActivity.this, "Gespeichert unter Downloads/HA Auto", Toast.LENGTH_SHORT).show();
                    Intent teilen = new Intent(Intent.ACTION_SEND);
                    teilen.setType(typ);
                    teilen.putExtra(Intent.EXTRA_STREAM, Uri.parse("content://io.github.hgs2903.haauto.dateien/" + Uri.encode(sicher)));
                    teilen.putExtra(Intent.EXTRA_SUBJECT, sicher);
                    teilen.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    startActivity(Intent.createChooser(teilen, "Exportieren: " + sicher));
                });
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(MainActivity.this, "Export fehlgeschlagen: " + e.getMessage(), Toast.LENGTH_LONG).show());
            }
        }

        /** Anmeldung (Refresh-Token) für die Android-Auto-Ansicht merken; leer = abgemeldet. */
        @JavascriptInterface
        public void anmeldung(String json) {
            getSharedPreferences(io.github.hgs2903.haauto.auto.Daten.PREFS, MODE_PRIVATE).edit()
                    .putString(io.github.hgs2903.haauto.auto.Daten.ANMELDUNG, json == null ? "" : json).apply();
        }

        /** Zuletzt geplante Ziele (für die Zielauswahl im Auto). */
        @JavascriptInterface
        public void ziele(String json) {
            getSharedPreferences(io.github.hgs2903.haauto.auto.Daten.PREFS, MODE_PRIVATE).edit()
                    .putString(io.github.hgs2903.haauto.auto.Daten.ZIELE, json == null ? "[]" : json).apply();
        }

        /** Am Handy geplante Route (mit Ladestopps) für Android Auto merken; Etappe beginnt von vorn. */
        @JavascriptInterface
        public void plan(String json) {
            getSharedPreferences(io.github.hgs2903.haauto.auto.Daten.PREFS, MODE_PRIVATE).edit()
                    .putString(io.github.hgs2903.haauto.auto.Daten.PLAN, json == null ? "" : json)
                    .putInt(io.github.hgs2903.haauto.auto.Daten.ETAPPE, 0).apply();
        }

        @JavascriptInterface
        public String version() { return "1.1.0"; }

        /** Server-Adresse aus der Einrichtungsseite übernehmen. */
        @JavascriptInterface
        public void serverSetzen(String eingabe) {
            String n = normalisieren(eingabe);
            runOnUiThread(() -> {
                if (n == null) { zeigeEinrichtung("Bitte eine gültige Adresse eingeben."); return; }
                getSharedPreferences(io.github.hgs2903.haauto.auto.Daten.PREFS, MODE_PRIVATE).edit().putString(SERVER, n).apply();
                serverLaden();
                web.clearHistory();
                web.loadUrl(start);
            });
        }

        /** Einrichtungsseite erneut zeigen (Menü der App bzw. Fehlerseite). */
        @JavascriptInterface
        public void serverAendern() { runOnUiThread(() -> zeigeEinrichtung("")); }
    }
}
