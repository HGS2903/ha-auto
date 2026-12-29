/* HA Auto – Start: Anmeldung, Laden der Daten, regelmäßiges Aktualisieren */
'use strict';
(function (T) {
  const $ = s => document.querySelector(s);
  let timer = null;

  function zeigeLogin(meldung) {
    $('#app').hidden = true; $('#tabs').hidden = true; $('#login').hidden = false;
    $('#l-server').textContent = T.ha.basis.replace(/^https?:\/\//, '');
    const f = $('#l-fehler'); f.hidden = !meldung; f.textContent = meldung || '';
  }
  $('#l-knopf').addEventListener('click', () => T.ha.anmelden());
  try { if (location.hash === '#einstellungen') sessionStorage.setItem('ha_auto_ziel', 'einstellungen'); } catch (e) { /* */ }
  window.addEventListener('hashchange', () => { if (location.hash === '#einstellungen' && T.ha.angemeldet()) T.einstellungen.oeffnen(); });

  async function starteApp() {
    $('#login').hidden = true; $('#app').hidden = false; $('#tabs').hidden = false;
    let seite = 'fahrten';
    try { seite = localStorage.getItem('ha_auto_seite') || 'fahrten'; } catch (e) { /* */ }
    if (!document.getElementById('s-' + seite)) seite = 'fahrten';
    let ziel = location.hash === '#einstellungen';
    try { if (sessionStorage.getItem('ha_auto_ziel') === 'einstellungen') { ziel = true; sessionStorage.removeItem('ha_auto_ziel'); } } catch (e) { /* */ }
    T.ui.seite = seite;
    if (ziel) T.einstellungen.oeffnen(); else T.ui.zeige(seite);
    await T.start.aktualisieren(true);
    clearInterval(timer);
    timer = setInterval(() => { if (!document.hidden) T.start.zustand(); }, 60000);
  }

  T.nachAbmelden = () => { clearInterval(timer); T.daten.geladen = null; zeigeLogin(); };

  T.start = {
    async aktualisieren(meldung) {
      try { await T.daten.ladeAlles(); T.ui.alleNeu(); if (meldung === true && T.daten.geladen) { /* still */ } }
      catch (e) { if (T.ha.angemeldet()) T.ui.toast('Laden fehlgeschlagen: ' + e.message, 5000); }
    },
    async zustand() {
      try { await T.daten.ladeZustand(); if (T.ui.seite === 'fahrzeug' || T.ui.seite === 'verbrauch') T.ui.zeichne(); }
      catch (e) { /* nächster Versuch */ }
    }
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden && T.ha.angemeldet() && T.daten.geladen && Date.now() - T.daten.geladen > 120000) T.start.aktualisieren(); });

  if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js', { scope: './' }).catch(() => {});
  (async () => {
    try { if (await T.ha.rueckkehr()) { starteApp(); return; } }
    catch (e) { zeigeLogin(e.message); return; }
    if (T.ha.angemeldet()) starteApp(); else zeigeLogin();
  })();
})(window.T);
