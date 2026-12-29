package io.github.hgs2903.haauto.auto;

import android.content.Intent;

import androidx.annotation.NonNull;
import androidx.car.app.CarAppService;
import androidx.car.app.Screen;
import androidx.car.app.Session;
import androidx.car.app.validation.HostValidator;

/** Einstieg für Android Auto. */
public class HAAutoCarAppService extends CarAppService {
    @Override
    public void onCreate() {
        super.onCreate();
        final Thread.UncaughtExceptionHandler alt = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
            try {
                java.io.StringWriter w = new java.io.StringWriter();
                e.printStackTrace(new java.io.PrintWriter(w));
                String text = w.toString();
                if (text.length() > 6000) text = text.substring(0, 6000);
                getSharedPreferences(Daten.PREFS, MODE_PRIVATE).edit()
                        .putString(Daten.ABSTURZ, "Thread " + t.getName() + " · Version 1.9\n" + text).commit();
            } catch (Throwable ignored) { }
            if (alt != null) alt.uncaughtException(t, e);
        });
    }

    @NonNull
    @Override
    public HostValidator createHostValidator() {
        // private App (nicht aus dem Play Store): jeder Android-Auto-Host darf sie anzeigen
        return HostValidator.ALLOW_ALL_HOSTS_VALIDATOR;
    }

    @NonNull
    @Override
    public Session onCreateSession() {
        return new Session() {
            @NonNull
            @Override
            public Screen onCreateScreen(@NonNull Intent intent) {
                return new StartScreen(getCarContext());
            }
        };
    }
}
