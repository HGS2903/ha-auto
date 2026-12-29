/* HA Auto – Anmeldung über Home Assistant und API-Zugriff.
   1. Ist HA in diesem Browser schon angemeldet, wird dessen Sitzung mitbenutzt.
   2. Sonst Weiterleitung auf die Anmeldeseite von HA (inkl. 2FA), danach zurück in die App. */
'use strict';
window.T = window.T || {};
T.mama = false;
(function (T) {
  const BASIS = location.origin;
  const APP = BASIS + '/twingo_app/';
  const SPEICHER = 'twingo_auth';
  let auth = null, erneuern = null;

  function laden() {
    try { auth = JSON.parse(localStorage.getItem(SPEICHER) || 'null'); } catch (e) { auth = null; }
    let ohneHa = false;
    try { ohneHa = localStorage.getItem('twingo_ohne_ha') === '1'; } catch (e) { /* */ }
    if (!auth && !ohneHa) {
      try {
        const h = JSON.parse(localStorage.getItem('hassTokens') || sessionStorage.getItem('hassTokens') || 'null');
        if (h && h.refresh_token) auth = { access_token: h.access_token, refresh_token: h.refresh_token, ablauf: h.expires || 0, client_id: h.clientId || BASIS + '/', geteilt: true };
      } catch (e) { /* */ }
    }
  }
  function speichern() { try { if (auth && !auth.geteilt) localStorage.setItem(SPEICHER, JSON.stringify(auth)); } catch (e) { /* */ } anAndroid(); }
  /* Android-App: Anmeldung auch der Android-Auto-Ansicht geben (nur der Refresh-Token, bleibt auf dem Handy) */
  function anAndroid() {
    try {
      if (!window.TwingoAndroid || !window.TwingoAndroid.anmeldung || T.mama) return;
      window.TwingoAndroid.anmeldung(auth && auth.refresh_token ? JSON.stringify({ refresh_token: auth.refresh_token, client_id: auth.client_id, basis: BASIS }) : '');
    } catch (e) { /* ältere App-Version */ }
  }
  const formular = d => Object.entries(d).map(([k, v]) => encodeURIComponent(k) + '=' + encodeURIComponent(v)).join('&');
  async function tokenHolen(daten) {
    const r = await fetch(BASIS + '/auth/token', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: formular(daten) });
    if (!r.ok) throw new Error('Anmeldung abgelaufen (' + r.status + ')');
    return r.json();
  }

  setTimeout(() => { laden(); anAndroid(); }, 0);

  T.ha = {
    basis: BASIS,
    angemeldet() { laden(); return !!(auth && auth.refresh_token); },
    geteilt() { laden(); return !!(auth && auth.geteilt); },

    /* Rückkehr von der HA-Anmeldeseite mit ?code=… */
    async rueckkehr() {
      const p = new URLSearchParams(location.search);
      const code = p.get('code');
      if (!code) return false;
      history.replaceState(null, '', location.pathname);
      let erwartet = null;
      try { erwartet = sessionStorage.getItem('twingo_state'); } catch (e) { /* */ }
      if (erwartet && p.get('state') !== erwartet) throw new Error('Anmeldung ungültig – bitte erneut versuchen.');
      const t = await tokenHolen({ grant_type: 'authorization_code', code, client_id: APP });
      auth = { access_token: t.access_token, refresh_token: t.refresh_token, ablauf: Date.now() + (t.expires_in - 60) * 1000, client_id: APP };
      speichern();
      return true;
    },

    /* Weiter zur Anmeldeseite von Home Assistant (Benutzer, Passwort, 2FA) */
    anmelden() {
      try { localStorage.removeItem('twingo_ohne_ha'); } catch (e) { /* */ }
      const state = Math.random().toString(36).slice(2) + Date.now().toString(36);
      try { sessionStorage.setItem('twingo_state', state); } catch (e) { /* */ }
      location.href = BASIS + '/auth/authorize?' + formular({ response_type: 'code', client_id: APP, redirect_uri: BASIS + location.pathname, state });
    },

    async zugang() {
      laden();
      if (!auth) throw new Error('nicht angemeldet');
      if (auth.access_token && Date.now() < auth.ablauf) return auth.access_token;
      if (!erneuern) {
        erneuern = tokenHolen({ grant_type: 'refresh_token', refresh_token: auth.refresh_token, client_id: auth.client_id })
          .then(t => { auth.access_token = t.access_token; auth.ablauf = Date.now() + (t.expires_in - 60) * 1000; speichern(); return auth.access_token; })
          .finally(() => { erneuern = null; });
      }
      try { return await erneuern; } catch (e) { this.abmelden(true); throw e; }
    },

    /* Abmelden: eigene Anmeldung wird widerrufen, eine mitbenutzte HA-Sitzung bleibt bestehen */
    async abmelden(nurLokal) {
      laden();
      if (!nurLokal && auth && !auth.geteilt && auth.refresh_token) {
        try { await fetch(BASIS + '/auth/token', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: formular({ action: 'revoke', token: auth.refresh_token }) }); } catch (e) { /* */ }
      }
      try { localStorage.removeItem(SPEICHER); if (auth && auth.geteilt) localStorage.setItem('twingo_ohne_ha', '1'); } catch (e) { /* */ }
      auth = null;
      anAndroid();
      if (T.nachAbmelden) T.nachAbmelden();
    },

    async api(pfad, optionen = {}) {
      const tok = await this.zugang();
      const r = await fetch(BASIS + pfad, Object.assign({}, optionen, {
        headers: Object.assign({ Authorization: 'Bearer ' + tok, 'Content-Type': 'application/json' }, optionen.headers || {})
      }));
      if (r.status === 401) { auth.ablauf = 0; speichern(); throw new Error('Sitzung abgelaufen – bitte neu laden'); }
      if (!r.ok) throw new Error(pfad + ' → ' + r.status);
      return r.json();
    },
    zustaende() { return this.api('/api/states'); },
    dienst(domain, service, daten) { return this.api('/api/services/' + domain + '/' + service, { method: 'POST', body: JSON.stringify(daten || {}) }); },
    daten() { return this.api('/api/twingo_app/daten'); }
  };

})(window.T);
