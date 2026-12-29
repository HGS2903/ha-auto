package io.github.hgs2903.haauto.auto;

import android.os.Handler;
import android.os.Looper;

import androidx.annotation.NonNull;
import androidx.car.app.CarContext;
import androidx.car.app.Screen;
import androidx.car.app.model.Action;
import androidx.car.app.model.ActionStrip;
import androidx.car.app.model.ItemList;
import androidx.car.app.model.ListTemplate;
import androidx.car.app.model.MessageTemplate;
import androidx.car.app.model.Row;
import androidx.car.app.model.Template;
import androidx.lifecycle.DefaultLifecycleObserver;
import androidx.lifecycle.LifecycleOwner;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.NumberFormat;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Startseite im Auto: Akku, Reichweite, Kilometerstand, Ladezustand – und der Weg zu den Ladesäulen. */
public class StartScreen extends Screen {
    static final NumberFormat DE = NumberFormat.getInstance(Locale.GERMANY);
    private static final long INTERVALL = 60_000;

    private final ExecutorService hintergrund = Executors.newSingleThreadExecutor();
    private final Handler haupt = new Handler(Looper.getMainLooper());
    private JSONObject daten;
    private String fehler;
    private boolean laedt;
    private boolean zwischenstand;   // gespeicherter Stand vom letzten erfolgreichen Abruf
    private final Runnable wiederholen = new Runnable() {
        @Override public void run() { aktualisieren(); haupt.postDelayed(this, INTERVALL); }
    };

    StartScreen(@NonNull CarContext ctx) {
        super(ctx);
        try {
            String roh = ctx.getSharedPreferences(Daten.PREFS, android.content.Context.MODE_PRIVATE).getString(Daten.LETZTE, "");
            if (roh != null && !roh.isEmpty()) { daten = new JSONObject(roh); zwischenstand = true; }
        } catch (Exception ignored) { }
        getLifecycle().addObserver(new DefaultLifecycleObserver() {
            @Override public void onStart(@NonNull LifecycleOwner o) { haupt.post(wiederholen); }
            @Override public void onStop(@NonNull LifecycleOwner o) { haupt.removeCallbacks(wiederholen); }
            @Override public void onDestroy(@NonNull LifecycleOwner o) { hintergrund.shutdownNow(); }
        });
    }

    void aktualisieren() {
        if (laedt) return;
        laedt = true;
        hintergrund.execute(() -> {
            JSONObject d = null;
            String f = null;
            Daten.absturzMelden(getCarContext());
            try {
                d = Daten.holen(getCarContext());
                getCarContext().getSharedPreferences(Daten.PREFS, android.content.Context.MODE_PRIVATE).edit()
                        .putString(Daten.LETZTE, d.toString()).apply();
            } catch (Exception e) { f = e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage(); }
            final JSONObject neu = d;
            final String err = f;
            haupt.post(() -> {
                laedt = false;
                if (neu != null) { daten = neu; fehler = null; zwischenstand = false; } else { fehler = err; }
                invalidate();
            });
        });
    }

    /** Text mit vorangestellter Entfernung als DistanceSpan – PlaceListMapTemplate verlangt das in jeder Zeile. */
    static CharSequence mitEntfernung(double km, String rest) {
        if (Double.isNaN(km) || km < 0) km = 0;
        android.text.SpannableString t = new android.text.SpannableString("  · " + rest);
        int einheit = km < 10 ? androidx.car.app.model.Distance.UNIT_KILOMETERS_P1 : androidx.car.app.model.Distance.UNIT_KILOMETERS;
        t.setSpan(androidx.car.app.model.DistanceSpan.create(androidx.car.app.model.Distance.create(km, einheit)),
                0, 1, android.text.Spanned.SPAN_INCLUSIVE_INCLUSIVE);
        return t;
    }

    /** Luftlinie in km. */
    static double luftlinie(double la1, double lo1, double la2, double lo2) {
        double r = Math.PI / 180, dla = (la2 - la1) * r, dlo = (lo2 - lo1) * r;
        double a = Math.sin(dla / 2) * Math.sin(dla / 2) + Math.cos(la1 * r) * Math.cos(la2 * r) * Math.sin(dlo / 2) * Math.sin(dlo / 2);
        return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    }

    /** Fehler beim Bauen einer Vorlage lesbar anzeigen statt abzustürzen. */
    static Template fehlerVorlage(Exception e) {
        return new MessageTemplate.Builder("Anzeige nicht möglich: " + e.getClass().getSimpleName()
                + (e.getMessage() == null ? "" : " – " + e.getMessage()))
                .setTitle("HA Auto").setHeaderAction(Action.BACK).build();
    }

    static String zahl(JSONObject d, String feld, int stellen) {
        if (d == null || d.isNull(feld)) return "–";
        NumberFormat f = (NumberFormat) DE.clone();
        f.setMaximumFractionDigits(stellen);
        f.setMinimumFractionDigits(0);
        return f.format(d.optDouble(feld));
    }

    @NonNull
    @Override
    public Template onGetTemplate() {
        try { return vorlage(); } catch (Exception e) { return fehlerVorlage(e); }
    }

    private Template vorlage() {
        Action neu = new Action.Builder().setTitle("Aktualisieren").setOnClickListener(this::aktualisieren).build();
        if (daten == null && fehler == null) {
            return new ListTemplate.Builder().setTitle("HA Auto").setHeaderAction(Action.APP_ICON).setLoading(true).build();
        }
        if (daten == null) {
            return new MessageTemplate.Builder(fehler == null ? "Keine Daten" : fehler)
                    .setTitle("HA Auto").setHeaderAction(Action.APP_ICON).addAction(neu).build();
        }
        ItemList.Builder liste = new ItemList.Builder();
        liste.addItem(new Row.Builder().setTitle("Akku " + zahl(daten, "akku", 0) + " %")
                .addText("Reichweite " + zahl(daten, "reichweite", 0) + " km laut Renault").build());
        String laden;
        if (daten.optBoolean("laedt", false)) {
            laden = "Lädt" + (daten.isNull("restladezeit_min") ? "" : " · noch " + zahl(daten, "restladezeit_min", 0) + " Min.");
        } else if (daten.optBoolean("stecker", false)) {
            laden = "Stecker angeschlossen · lädt nicht";
        } else {
            laden = "Stecker getrennt";
        }
        liste.addItem(new Row.Builder().setTitle(laden).addText("Kilometerstand " + zahl(daten, "km", 0) + " km").build());
        if (!daten.isNull("ort")) {
            String ort = daten.optString("ort");
            if ("home".equals(ort)) ort = "Zuhause";
            if ("not_home".equals(ort)) ort = "unterwegs";
            liste.addItem(new Row.Builder().setTitle("Standort: " + ort).build());
        }
        int n = daten.optJSONArray("saeulen") == null ? 0 : daten.optJSONArray("saeulen").length();
        Row.Builder saeulen = new Row.Builder().setTitle("Ladesäulen in der Nähe")
                .addText(n == 0 ? (daten.optBoolean("saeulen_laden") ? "werden geladen – gleich noch einmal versuchen" : "keine gefunden")
                        : n + " Typ-2-Säulen mit Preis und Navigation");
        if (n > 0) saeulen.setBrowsable(true).setOnClickListener(() -> getScreenManager().push(new SaeulenScreen(getCarContext(), daten)));
        liste.addItem(saeulen.build());
        JSONArray arten = daten.optJSONArray("fahrtarten");
        if (arten != null && arten.length() > 0) {
            String gewaehlt = "automatisch";
            for (int i = 0; i < arten.length(); i++) {
                JSONObject f = arten.optJSONObject(i);
                if (f != null && f.optBoolean("an")) { gewaehlt = f.optString("name"); break; }
            }
            liste.addItem(new Row.Builder().setTitle("Fahrtart: " + gewaehlt)
                    .addText("Antippen zum Ändern – gilt für diese Fahrt")
                    .setBrowsable(true)
                    .setOnClickListener(() -> getScreenManager().pushForResult(new FahrtartScreen(getCarContext(), arten),
                            r -> aktualisieren()))
                    .build());
        }
        liste.addItem(new Row.Builder().setTitle("Route mit Ladestopps")
                .addText("Ziel wählen – Ladestopps werden eingeplant")
                .setBrowsable(true)
                .setOnClickListener(() -> getScreenManager().push(new ZielScreen(getCarContext(), daten)))
                .build());
        return new ListTemplate.Builder()
                .setTitle("HA Auto" + (fehler != null || zwischenstand ? " (letzter Stand)" : ""))
                .setHeaderAction(Action.APP_ICON)
                .setActionStrip(new ActionStrip.Builder().addAction(neu).build())
                .setSingleList(liste.build())
                .build();
    }
}
