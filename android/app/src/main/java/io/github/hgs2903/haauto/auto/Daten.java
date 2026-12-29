package io.github.hgs2903.haauto.auto;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;

/** Holt die fertig aufbereiteten Daten für Android Auto aus Home Assistant (Anmeldung kommt von der Handy-App). */
public final class Daten {
    public static final String PREFS = "ha_auto";
    public static final String ANMELDUNG = "anmeldung";
    public static final String ZIELE = "ziele";
    public static final String PLAN = "plan";
    public static final String ETAPPE = "etappe";
    public static final String ABSTURZ = "absturz";
    public static final String LETZTE = "letzte_daten";

    private static String zugang;
    private static long ablauf;

    private Daten() { }

    public static class NichtAngemeldet extends Exception {
        NichtAngemeldet() { super("Bitte die HA-Auto-App einmal auf dem Handy öffnen und anmelden."); }
    }

    private static String lesen(HttpURLConnection c) throws Exception {
        InputStream in = c.getResponseCode() < 400 ? c.getInputStream() : c.getErrorStream();
        ByteArrayOutputStream aus = new ByteArrayOutputStream();
        byte[] puffer = new byte[8192];
        int n;
        while (in != null && (n = in.read(puffer)) > 0) aus.write(puffer, 0, n);
        return aus.toString("UTF-8");
    }

    private static synchronized String token(JSONObject a) throws Exception {
        if (zugang != null && System.currentTimeMillis() < ablauf) return zugang;
        String daten = "grant_type=refresh_token&refresh_token=" + URLEncoder.encode(a.getString("refresh_token"), "UTF-8")
                + "&client_id=" + URLEncoder.encode(a.getString("client_id"), "UTF-8");
        HttpURLConnection c = (HttpURLConnection) new URL(a.getString("basis") + "/auth/token").openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(20000);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
        try (OutputStream o = c.getOutputStream()) { o.write(daten.getBytes(StandardCharsets.UTF_8)); }
        if (c.getResponseCode() == 400 || c.getResponseCode() == 401) throw new NichtAngemeldet();
        if (c.getResponseCode() != 200) throw new Exception("Anmeldung bei HA fehlgeschlagen (" + c.getResponseCode() + ")");
        JSONObject t = new JSONObject(lesen(c));
        zugang = t.getString("access_token");
        ablauf = System.currentTimeMillis() + (t.optLong("expires_in", 1800) - 60) * 1000L;
        return zugang;
    }

    /** Blockierend – nur aus einem Hintergrund-Thread aufrufen. */
    public static JSONObject holen(Context ctx) throws Exception {
        return abrufen(ctx, "/api/ha_auto/auto?anzahl=6");
    }

    /** Routenplanung (rechnet in HA im Hintergrund; Antwort {"status":"rechnet"} → später erneut fragen). */
    public static JSONObject route(Context ctx, double vonLat, double vonLon, double nachLat, double nachLon,
                                   double akku, double rw) throws Exception {
        return abrufen(ctx, "/api/ha_auto/route?von_lat=" + vonLat + "&von_lon=" + vonLon + "&nach_lat=" + nachLat
                + "&nach_lon=" + nachLon + "&akku=" + akku + "&rw=" + rw);
    }

    /** Gespeicherten Absturzbericht (falls vorhanden) an HA schicken, dort landet er im Log. */
    public static void absturzMelden(Context ctx) {
        SharedPreferences p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String bericht = p.getString(ABSTURZ, "");
        if (bericht == null || bericht.isEmpty()) return;
        try {
            JSONObject a = new JSONObject(p.getString(ANMELDUNG, "{}"));
            HttpURLConnection c = (HttpURLConnection) new URL(a.getString("basis") + "/api/ha_auto/fehler").openConnection();
            c.setConnectTimeout(10000);
            c.setReadTimeout(15000);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setRequestProperty("Authorization", "Bearer " + token(a));
            c.setRequestProperty("Content-Type", "application/json");
            try (OutputStream o = c.getOutputStream()) {
                o.write(new JSONObject().put("text", bericht).toString().getBytes(StandardCharsets.UTF_8));
            }
            if (c.getResponseCode() == 200) p.edit().remove(ABSTURZ).apply();
        } catch (Exception ignored) { /* nächstes Mal */ }
    }

    /** POST mit JSON-Körper (blockierend). */
    public static JSONObject senden(Context ctx, String pfad, JSONObject koerper) throws Exception {
        SharedPreferences p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String roh = p.getString(ANMELDUNG, "");
        if (roh == null || roh.isEmpty()) throw new NichtAngemeldet();
        JSONObject a = new JSONObject(roh);
        for (int versuch = 0; versuch < 2; versuch++) {
            HttpURLConnection c = (HttpURLConnection) new URL(a.getString("basis") + pfad).openConnection();
            c.setConnectTimeout(12000);
            c.setReadTimeout(20000);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setRequestProperty("Authorization", "Bearer " + token(a));
            c.setRequestProperty("Content-Type", "application/json");
            try (OutputStream o = c.getOutputStream()) {
                o.write(koerper.toString().getBytes(StandardCharsets.UTF_8));
            }
            int code = c.getResponseCode();
            if (code == 401) { zugang = null; continue; }
            if (code != 200) throw new Exception("Home Assistant antwortet nicht (" + code + ")");
            return new JSONObject(lesen(c));
        }
        throw new NichtAngemeldet();
    }

    public static JSONObject abrufen(Context ctx, String pfad) throws Exception {
        try {
            return abrufenEinmal(ctx, pfad);
        } catch (java.net.SocketTimeoutException | java.net.UnknownHostException | java.net.ConnectException e) {
            Thread.sleep(1500);   // schwaches Mobilfunknetz: einmal neu versuchen
            try {
                return abrufenEinmal(ctx, pfad);
            } catch (java.net.SocketTimeoutException e2) {
                throw new Exception("Keine Verbindung zu Home Assistant (Zeitüberschreitung)");
            } catch (java.net.UnknownHostException | java.net.ConnectException e2) {
                throw new Exception("Keine Verbindung zu Home Assistant (kein Netz?)");
            }
        }
    }

    private static JSONObject abrufenEinmal(Context ctx, String pfad) throws Exception {
        SharedPreferences p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String roh = p.getString(ANMELDUNG, "");
        if (roh == null || roh.isEmpty()) throw new NichtAngemeldet();
        JSONObject a = new JSONObject(roh);
        for (int versuch = 0; versuch < 2; versuch++) {
            HttpURLConnection c = (HttpURLConnection) new URL(a.getString("basis") + pfad).openConnection();
            c.setConnectTimeout(12000);
            c.setReadTimeout(30000);
            c.setRequestProperty("Authorization", "Bearer " + token(a));
            int code = c.getResponseCode();
            if (code == 401) { zugang = null; continue; }
            if (code != 200) throw new Exception("Home Assistant antwortet nicht (" + code + ")");
            return new JSONObject(lesen(c));
        }
        throw new NichtAngemeldet();
    }
}
