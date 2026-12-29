package io.github.hgs2903.haauto.auto;

import android.content.Context;
import android.content.SharedPreferences;

import androidx.annotation.NonNull;
import androidx.car.app.CarContext;
import androidx.car.app.Screen;
import androidx.car.app.model.Action;
import androidx.car.app.model.ItemList;
import androidx.car.app.model.ListTemplate;
import androidx.car.app.model.Row;
import androidx.car.app.model.Template;

import org.json.JSONArray;
import org.json.JSONObject;

/** Zielauswahl im Auto: am Handy geplante Route, eigene Zonen und die zuletzt geplanten Ziele – ohne Tippen. */
public class ZielScreen extends Screen {
    private static final long PLAN_GUELTIG_MS = 12L * 3600_000L;
    private final JSONObject daten;

    ZielScreen(@NonNull CarContext ctx, JSONObject daten) {
        super(ctx);
        this.daten = daten;
    }

    private void weiter(String titel, double lat, double lon, JSONObject fertigerPlan) {
        getScreenManager().push(new PlanScreen(getCarContext(), daten, titel, lat, lon, fertigerPlan));
    }

    @NonNull
    @Override
    public Template onGetTemplate() {
        try { return vorlage(); } catch (Exception e) { return StartScreen.fehlerVorlage(e); }
    }

    private Template vorlage() {
        SharedPreferences p = getCarContext().getSharedPreferences(Daten.PREFS, Context.MODE_PRIVATE);
        ItemList.Builder liste = new ItemList.Builder();
        int n = 0;
        try {
            JSONObject plan = new JSONObject(p.getString(Daten.PLAN, "{}"));
            JSONObject z = plan.optJSONObject("ziel");
            if (z != null && System.currentTimeMillis() - plan.optLong("stand") < PLAN_GUELTIG_MS) {
                int stopps = plan.optJSONArray("stopps") == null ? 0 : plan.optJSONArray("stopps").length();
                liste.addItem(new Row.Builder().setTitle("Am Handy geplant: " + z.optString("titel", "Ziel"))
                        .addText((stopps == 0 ? "ohne Ladestopp" : stopps + (stopps == 1 ? " Ladestopp" : " Ladestopps"))
                                + " · " + StartScreen.zahl(plan, "km", 0) + " km")
                        .setBrowsable(true)
                        .setOnClickListener(() -> weiter(z.optString("titel", "Ziel"), z.optDouble("lat"), z.optDouble("lon"), plan))
                        .build());
                n++;
            }
        } catch (Exception ignored) { /* kein Plan */ }
        JSONArray zonen = daten.optJSONArray("zonen");
        for (int i = 0; zonen != null && i < zonen.length() && n < 6; i++) {
            JSONObject z = zonen.optJSONObject(i);
            if (z == null || z.isNull("lat")) continue;
            liste.addItem(new Row.Builder().setTitle(z.optString("name")).addText("Zone")
                    .setBrowsable(true)
                    .setOnClickListener(() -> weiter(z.optString("name"), z.optDouble("lat"), z.optDouble("lon"), null))
                    .build());
            n++;
        }
        try {
            JSONArray ziele = new JSONArray(p.getString(Daten.ZIELE, "[]"));
            for (int i = 0; i < ziele.length() && n < 6; i++) {
                JSONObject z = ziele.optJSONObject(i);
                if (z == null || z.isNull("lat")) continue;
                liste.addItem(new Row.Builder().setTitle(z.optString("titel", "Ziel")).addText("Zuletzt geplant")
                        .setBrowsable(true)
                        .setOnClickListener(() -> weiter(z.optString("titel", "Ziel"), z.optDouble("lat"), z.optDouble("lon"), null))
                        .build());
                n++;
            }
        } catch (Exception ignored) { /* keine Ziele */ }
        if (n == 0) {
            liste.setNoItemsMessage("Noch keine Ziele – plane eine Route im Reiter „Route“ der Handy-App.");
        }
        return new ListTemplate.Builder().setTitle("Ziel wählen").setHeaderAction(Action.BACK)
                .setSingleList(liste.build()).build();
    }
}
