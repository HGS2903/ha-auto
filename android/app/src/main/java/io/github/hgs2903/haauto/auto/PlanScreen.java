package io.github.hgs2903.haauto.auto;

import android.content.Intent;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;

import androidx.annotation.NonNull;
import androidx.car.app.CarContext;
import androidx.car.app.CarToast;
import androidx.car.app.Screen;
import androidx.car.app.model.Action;
import androidx.car.app.model.ActionStrip;
import androidx.car.app.model.CarColor;
import androidx.car.app.model.CarLocation;
import androidx.car.app.model.ItemList;
import androidx.car.app.model.Metadata;
import androidx.car.app.model.Place;
import androidx.car.app.model.PlaceListMapTemplate;
import androidx.car.app.model.PlaceMarker;
import androidx.car.app.model.Row;
import androidx.car.app.model.Template;
import androidx.lifecycle.DefaultLifecycleObserver;
import androidx.lifecycle.LifecycleOwner;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Route mit Ladestopps: Übersicht, Stopps und Ziel auf der Karte; Antippen startet die Navigation dorthin. */
public class PlanScreen extends Screen {
    private static final int MAX_VERSUCHE = 40;

    private final JSONObject daten;
    private final String titel;
    private final double lat, lon;
    private final ExecutorService hintergrund = Executors.newSingleThreadExecutor();
    private final Handler haupt = new Handler(Looper.getMainLooper());
    private JSONObject plan;      // gewählte Variante (Format wie in der Handy-App)
    private String grund = "";
    private String fehler;
    private boolean vomHandy;
    private int versuche;

    PlanScreen(@NonNull CarContext ctx, JSONObject daten, String titel, double lat, double lon, JSONObject fertig) {
        super(ctx);
        this.daten = daten;
        this.titel = titel;
        this.lat = lat;
        this.lon = lon;
        if (fertig != null) { plan = fertig; vomHandy = true; grund = "Am Handy geplant"; }
        getLifecycle().addObserver(new DefaultLifecycleObserver() {
            @Override public void onCreate(@NonNull LifecycleOwner o) { if (plan == null) rechnen(); }
            @Override public void onDestroy(@NonNull LifecycleOwner o) { haupt.removeCallbacksAndMessages(null); hintergrund.shutdownNow(); }
        });
    }

    private void rechnen() {
        if (daten.isNull("lat") || daten.isNull("akku") || daten.isNull("reichweite")) {
            fehler = "Standort, Akku oder Reichweite des Autos unbekannt";
            invalidate();
            return;
        }
        hintergrund.execute(() -> {
            JSONObject r = null;
            String f = null;
            try {
                r = Daten.route(getCarContext(), daten.optDouble("lat"), daten.optDouble("lon"), lat, lon,
                        daten.optDouble("akku"), daten.optDouble("reichweite"));
            } catch (Exception e) { f = e.getMessage(); }
            final JSONObject antwort = r;
            final String err = f;
            haupt.post(() -> auswerten(antwort, err));
        });
    }

    private void auswerten(JSONObject r, String err) {
        if (r == null) { fehler = err == null ? "Keine Antwort" : err; invalidate(); return; }
        if (r.has("fehler")) { fehler = r.optString("fehler"); invalidate(); return; }
        if (!"fertig".equals(r.optString("status"))) {
            if (++versuche > MAX_VERSUCHE) { fehler = "Die Berechnung dauert zu lange – später erneut versuchen"; invalidate(); return; }
            haupt.postDelayed(this::rechnen, 3000);
            return;
        }
        JSONArray v = r.optJSONArray("varianten");
        JSONObject w = v == null ? null : v.optJSONObject(r.optInt("gewaehlt"));
        if (w == null) { fehler = "Keine Route gefunden"; invalidate(); return; }
        // auf das Format der Handy-App bringen
        try {
            JSONArray stopps = new JSONArray();
            JSONArray s = w.optJSONArray("stopps");
            for (int i = 0; s != null && i < s.length(); i++) {
                JSONObject st = s.getJSONObject(i), sa = st.optJSONObject("saeule");
                if (sa == null) sa = new JSONObject();
                stopps.put(new JSONObject().put("name", sa.optString("n", sa.optString("op", "Ladesäule")))
                        .put("adresse", sa.optString("adr")).put("lat", sa.optDouble("lat")).put("lon", sa.optDouble("lon"))
                        .put("ankunft", st.opt("ankunft")).put("laden_bis", st.opt("laden_bis"))
                        .put("minuten", st.opt("minuten")).put("kw", st.opt("kw")));
            }
            plan = new JSONObject().put("km", w.opt("km")).put("gesamt_min", w.opt("gesamt_min"))
                    .put("ladezeit_min", w.opt("ladezeit_min")).put("ankunft_prozent", w.opt("ankunft_prozent"))
                    .put("machbar", w.optBoolean("machbar", true)).put("stopps", stopps);
            grund = r.optString("grund");
        } catch (Exception e) { fehler = e.getMessage(); }
        invalidate();
    }

    private void navigieren(double zLat, double zLon) {
        try {
            getCarContext().startCarApp(new Intent(CarContext.ACTION_NAVIGATE, Uri.parse("geo:" + zLat + "," + zLon)));
        } catch (Exception e) {
            CarToast.makeText(getCarContext(), "Navigation konnte nicht gestartet werden", CarToast.LENGTH_LONG).show();
        }
    }

    private static String dauer(int min) {
        return min >= 60 ? (min / 60) + " Std. " + (min % 60) + " Min." : min + " Min.";
    }

    private Place ort(double la, double lo, CarColor farbe, String label) {
        PlaceMarker.Builder m = new PlaceMarker.Builder().setColor(farbe);
        if (label != null) m.setLabel(label);
        return new Place.Builder(CarLocation.create(la, lo)).setMarker(m.build()).build();
    }

    @NonNull
    @Override
    public Template onGetTemplate() {
        try { return vorlage(); } catch (Exception e) { return StartScreen.fehlerVorlage(e); }
    }

    private double abstand(double la, double lo) {
        if (daten == null || daten.isNull("lat") || daten.isNull("lon")) return 0;
        return StartScreen.luftlinie(daten.optDouble("lat"), daten.optDouble("lon"), la, lo);
    }

    private Template vorlage() {
        PlaceListMapTemplate.Builder t = new PlaceListMapTemplate.Builder()
                .setTitle(titel).setHeaderAction(Action.BACK);
        if (plan == null && fehler == null) return t.setLoading(true).build();
        ItemList.Builder liste = new ItemList.Builder();
        if (plan == null) {
            liste.setNoItemsMessage(fehler);
            return t.setItemList(liste.build()).build();
        }
        if (vomHandy) {
            t.setActionStrip(new ActionStrip.Builder().addAction(new Action.Builder().setTitle("Neu rechnen")
                    .setOnClickListener(() -> { plan = null; vomHandy = false; versuche = 0; fehler = null; invalidate(); rechnen(); })
                    .build()).build());
        }
        JSONArray stopps = plan.optJSONArray("stopps");
        int n = stopps == null ? 0 : stopps.length();
        String kopf = StartScreen.zahl(plan, "km", 0) + " km · " + dauer(plan.optInt("gesamt_min"))
                + (n > 0 ? " inkl. " + dauer(plan.optInt("ladezeit_min")) + " Laden" : "");
        String zeile2 = "Ankunft mit ca. " + StartScreen.zahl(plan, "ankunft_prozent", 0) + " %"
                + (grund.isEmpty() ? "" : " · " + grund);
        if (!plan.optBoolean("machbar", true)) zeile2 = "Achtung: nicht sicher machbar · " + zeile2;
        // Bis zu 5 Stopps + Ziel (Liste ist im Auto auf 6 Einträge begrenzt)
        for (int i = 0; i < n && i < 5; i++) {
            final JSONObject s = stopps.optJSONObject(i);
            if (s == null) continue;
            liste.addItem(new Row.Builder()
                    .setTitle((i + 1) + ". Laden: " + s.optString("name", "Ladesäule"))
                    .addText(StartScreen.mitEntfernung(abstand(s.optDouble("lat"), s.optDouble("lon")),
                            "an mit " + StartScreen.zahl(s, "ankunft", 0) + " % · laden bis " + StartScreen.zahl(s, "laden_bis", 0)
                            + " % · " + StartScreen.zahl(s, "minuten", 0) + " Min."))
                    .addText(i == 0 ? kopf : s.optString("adresse"))
                    .setMetadata(new Metadata.Builder().setPlace(ort(s.optDouble("lat"), s.optDouble("lon"), CarColor.YELLOW,
                            String.valueOf(i + 1))).build())
                    .setOnClickListener(() -> navigieren(s.optDouble("lat"), s.optDouble("lon")))
                    .build());
        }
        liste.addItem(new Row.Builder()
                .setTitle("Ziel: " + titel)
                .addText(StartScreen.mitEntfernung(abstand(lat, lon),
                        n == 0 ? kopf + " · ohne Ladestopp" : (n > 5 ? (n - 5) + " weitere Stopps – Rest am Handy · " : "") + "Ziel"))
                .addText(zeile2)
                .setMetadata(new Metadata.Builder().setPlace(ort(lat, lon, CarColor.GREEN, "Z")).build())
                .setOnClickListener(() -> navigieren(lat, lon))
                .build());
        if (!daten.isNull("lat")) t.setAnchor(ort(daten.optDouble("lat"), daten.optDouble("lon"), CarColor.BLUE, null));
        return t.setItemList(liste.build()).build();
    }
}
