package io.github.hgs2903.haauto.auto;

import androidx.annotation.NonNull;
import androidx.car.app.CarContext;
import androidx.car.app.CarToast;
import androidx.car.app.Screen;
import androidx.car.app.model.Action;
import androidx.car.app.model.ItemList;
import androidx.car.app.model.ListTemplate;
import androidx.car.app.model.Row;
import androidx.car.app.model.Template;

import android.os.Handler;
import android.os.Looper;

import org.json.JSONArray;
import org.json.JSONObject;

/** Fahrtart der laufenden Fahrt wählen: setzt in HA den Schalter der Fahrtart (die anderen aus). */
public class FahrtartScreen extends Screen {
    private final JSONArray arten;
    private boolean sendet = false;

    FahrtartScreen(@NonNull CarContext ctx, JSONArray arten) {
        super(ctx);
        this.arten = arten;
    }

    @NonNull
    @Override
    public Template onGetTemplate() {
        try { return vorlage(); } catch (Exception e) { return StartScreen.fehlerVorlage(e); }
    }

    private Template vorlage() {
        if (sendet) {
            return new ListTemplate.Builder().setTitle("Fahrtart").setHeaderAction(Action.BACK).setLoading(true).build();
        }
        ItemList.Builder liste = new ItemList.Builder();
        boolean irgendeine = false;
        for (int i = 0; i < arten.length(); i++) {
            JSONObject f = arten.optJSONObject(i);
            if (f != null && f.optBoolean("an")) irgendeine = true;
        }
        liste.addItem(new Row.Builder().setTitle((irgendeine ? "" : "✓ ") + "Automatisch")
                .addText("nach Zonen und Fahrer, sonst Privat")
                .setOnClickListener(() -> waehlen("auto", "Automatisch")).build());
        for (int i = 0; i < arten.length() && i < 5; i++) {
            JSONObject f = arten.optJSONObject(i);
            if (f == null) continue;
            String name = f.optString("name");
            liste.addItem(new Row.Builder().setTitle((f.optBoolean("an") ? "✓ " : "") + name)
                    .setOnClickListener(() -> waehlen(f.optString("key"), name)).build());
        }
        return new ListTemplate.Builder().setTitle("Fahrtart dieser Fahrt").setHeaderAction(Action.BACK)
                .setSingleList(liste.build()).build();
    }

    private void waehlen(String key, String name) {
        sendet = true;
        invalidate();
        Handler haupt = new Handler(Looper.getMainLooper());
        new Thread(() -> {
            String meldung;
            try {
                Daten.senden(getCarContext(), "/api/ha_auto/fahrtart", new JSONObject().put("key", key));
                meldung = "Fahrtart: " + name;
            } catch (Exception e) {
                meldung = "Nicht gespeichert: " + e.getMessage();
            }
            String m = meldung;
            haupt.post(() -> {
                CarToast.makeText(getCarContext(), m, CarToast.LENGTH_SHORT).show();
                setResult(key);
                finish();
            });
        }).start();
    }
}
