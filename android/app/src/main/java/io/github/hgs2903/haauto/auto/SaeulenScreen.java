package io.github.hgs2903.haauto.auto;

import android.content.Intent;
import android.net.Uri;

import androidx.annotation.NonNull;
import androidx.car.app.CarContext;
import androidx.car.app.CarToast;
import androidx.car.app.Screen;
import androidx.car.app.model.Action;
import androidx.car.app.model.CarColor;
import androidx.car.app.model.CarLocation;
import androidx.car.app.model.ItemList;
import androidx.car.app.model.Metadata;
import androidx.car.app.model.Place;
import androidx.car.app.model.PlaceListMapTemplate;
import androidx.car.app.model.PlaceMarker;
import androidx.car.app.model.Row;
import androidx.car.app.model.Template;

import org.json.JSONArray;
import org.json.JSONObject;

/** Die nächsten Typ-2-Ladesäulen auf der Karte; Antippen startet die Navigation. */
public class SaeulenScreen extends Screen {
    private final JSONObject daten;

    SaeulenScreen(@NonNull CarContext ctx, JSONObject daten) {
        super(ctx);
        this.daten = daten;
    }

    private static CarColor farbe(JSONObject s) {
        if (s.isNull("preis")) return CarColor.DEFAULT;
        double p = s.optDouble("preis");
        if (p <= 0.40) return CarColor.GREEN;
        if (p <= 0.56) return CarColor.YELLOW;
        return CarColor.RED;
    }

    private void navigieren(JSONObject s) {
        try {
            Intent i = new Intent(CarContext.ACTION_NAVIGATE, Uri.parse("geo:" + s.getDouble("lat") + "," + s.getDouble("lon")));
            getCarContext().startCarApp(i);
        } catch (Exception e) {
            CarToast.makeText(getCarContext(), "Navigation konnte nicht gestartet werden", CarToast.LENGTH_LONG).show();
        }
    }

    @NonNull
    @Override
    public Template onGetTemplate() {
        try { return vorlage(); } catch (Exception e) { return StartScreen.fehlerVorlage(e); }
    }

    private Template vorlage() {
        ItemList.Builder liste = new ItemList.Builder();
        JSONArray a = daten.optJSONArray("saeulen");
        for (int i = 0; a != null && i < a.length() && i < 6; i++) {
            final JSONObject s = a.optJSONObject(i);
            if (s == null) continue;
            CharSequence zeile1 = StartScreen.mitEntfernung(s.optDouble("km", 0), s.optString("preis_text", "Preis unbekannt"));
            StringBuilder zeile2 = new StringBuilder();
            zeile2.append(s.isNull("typ2") ? "Stecker nicht eingetragen" : s.optInt("typ2") + "× Typ 2");
            if (!s.optString("kw").isEmpty()) zeile2.append(" · ").append(s.optString("kw"));
            if (!s.optString("adresse").isEmpty()) zeile2.append(" · ").append(s.optString("adresse"));
            Place ort = new Place.Builder(CarLocation.create(s.optDouble("lat"), s.optDouble("lon")))
                    .setMarker(new PlaceMarker.Builder().setColor(farbe(s)).setLabel(String.valueOf(i + 1)).build())
                    .build();
            liste.addItem(new Row.Builder()
                    .setTitle(s.optString("name", "Ladesäule"))
                    .addText(zeile1)
                    .addText(zeile2.toString())
                    .setMetadata(new Metadata.Builder().setPlace(ort).build())
                    .setOnClickListener(() -> navigieren(s))
                    .build());
        }
        if (a == null || a.length() == 0) liste.setNoItemsMessage("Keine Typ-2-Säulen gefunden");
        PlaceListMapTemplate.Builder t = new PlaceListMapTemplate.Builder()
                .setTitle("Ladesäulen (Typ 2)")
                .setHeaderAction(Action.BACK)
                .setItemList(liste.build());
        if (!daten.isNull("lat") && !daten.isNull("lon")) {
            t.setAnchor(new Place.Builder(CarLocation.create(daten.optDouble("lat"), daten.optDouble("lon")))
                    .setMarker(new PlaceMarker.Builder().setColor(CarColor.BLUE).build()).build());
        }
        return t.build();
    }
}
