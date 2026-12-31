/* HA Auto – Reiter „Fahrzeug“: alle Entitäten des Auto-Geräts */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const D = T.daten, fmt = D.fmt;
  let PRAEFIX = '.';
  /* gemeinsame Vorsilbe der Objekt-IDs, z. B. „garage_mein_auto_“ → Kurzname „batterie“ */
  function gemeinsam(ids) {
    const o = ids.map(id => id.split('.')[1] || '');
    if (o.length < 2) return PRAEFIX;
    let p = o[0];
    for (const x of o) while (!x.startsWith(p)) p = p.slice(0, -1);
    p = p.slice(0, p.lastIndexOf('_') + 1);
    return p ? '.' + p : '.';
  }
  const UEBERSETZUNG = {
    unplugged: 'nicht angeschlossen', plugged: 'angeschlossen', plugged_waiting_for_charge: 'angeschlossen, wartet', plug_unknown: 'unbekannt', plug_error: 'Fehler',
    not_in_charge: 'lädt nicht', waiting_for_a_planned_charge: 'wartet auf geplantes Laden', charge_ended: 'Laden beendet', waiting_for_current_charge: 'wartet auf Strom',
    energy_flap_opened: 'Ladeklappe offen', charge_in_progress: 'lädt', charge_error: 'Ladefehler', unavailable: 'nicht verfügbar', unknown: '–',
    always: 'sofort laden', delegated: 'delegiert', always_charging: 'sofort laden', schedule_mode: 'nach Zeitplan', scheduled: 'nach Zeitplan', delayed: 'verzögert',
    on: 'an', off: 'aus', home: 'Zuhause', not_home: 'unterwegs'
  };
  const REIHE = ['kilometerstand', 'batterie', 'batteriereichweite', 'verfugbare_energie_der_batterie', 'innentemperatur', 'aussentemperatur', 'batterietemperatur',
    'steckerzustand', 'stecker', 'ladestatus', 'ladezustand', 'verbleibende_ladezeit', 'zulassige_ladeleistung', 'lademodus', 'hlk', 'hlk_soc_schwellenwert'];
  const ICON = { kilometerstand: '🛣️', batterie: '🔋', batteriereichweite: '📍', verfugbare_energie_der_batterie: '⚡', innentemperatur: '🌡️', aussentemperatur: '🌤️',
    batterietemperatur: '🌡️', steckerzustand: '🔌', stecker: '🔌', ladestatus: '⚡', ladezustand: '⚡', verbleibende_ladezeit: '⏱️', zulassige_ladeleistung: '⚡',
    lademodus: '⚙️', hlk: '❄️', hlk_soc_schwellenwert: '❄️', standort: '🗺️' };

  /* „Garage Mein Auto Batterie“ → „Batterie“ (Bereich und Gerätename vorn weglassen) */
  const ohneName = { [Symbol.replace](t) { const n = D.autoName(), i = t.indexOf(n); return i >= 0 && t.length > i + n.length ? t.slice(i + n.length).trim() : t; } };
  const kurz = id => { const i = id.indexOf(PRAEFIX); return i < 0 ? (id.split('.')[1] || id) : id.slice(i + PRAEFIX.length); };
  /* Ersatzwerte, wenn das Auto nichts meldet */
  const kwhJeProzent = () => (D.konfig.zahlen || {}).kwh_je_prozent || 0.19;   // nutzbare Akku-kWh je % (einstellbar)
  function geschaetzt(id) {
    const k = kurz(id);
    if (k === 'verfugbare_energie_der_batterie') {
      const akku = D.num(id.replace(k, 'batterie'));
      if (akku === null) return null;
      return { wert: `${fmt.zahl(akku * kwhJeProzent(), 1)} kWh`, quelle: `geschätzt: ${fmt.zahl(akku)} % × ${fmt.zahl(kwhJeProzent(), 2)} kWh je %` };
    }
    if (k === 'aussentemperatur') {
      const g = D.zustand['sensor.ha_auto_temperatur_am_auto'];
      if (g && D.num('sensor.ha_auto_temperatur_am_auto') !== null && g.attributes.quelle !== 'Auto') {
        const a = g.attributes;
        return { wert: `${fmt.zahl(D.num('sensor.ha_auto_temperatur_am_auto'), 1)} °C`,
          quelle: `vom Wetterdienst am Standort des Autos${a.ort ? ' (' + a.ort + ')' : ''}${a.hinweis ? ' – ' + a.hinweis : ''}` };
      }
      const id = D.e('wetter'), w = D.attr(id);
      const t = id && id.startsWith('sensor.') ? D.num(id) : w.temperature;
      if (t === undefined || t === null) return null;
      return { wert: `${fmt.zahl(t, 1)} °C`, quelle: id && id.startsWith('sensor.') ? `vom Wetterdienst am Standort des Autos${w.ort ? ' (' + w.ort + ')' : ''}` : 'aus dem Wetterdienst (Zuhause)' };
    }
    return null;
  }

  function wertText(s) {
    if (!s) return '–';
    const a = s.attributes || {}, st = s.state;
    if (st === 'unknown' || st === 'unavailable') {
      const g = geschaetzt(s.entity_id);
      if (g) return `≈ ${g.wert}<span class="schaetzung">${esc(g.quelle)}</span>`;
      return '<span class="schwach" style="font-size:16px;font-weight:600">nicht gemeldet</span>';
    }
    if (s.entity_id.startsWith('binary_sensor.')) {
      const dc = a.device_class, an = st === 'on';
      if (dc === 'plug') return an ? 'angeschlossen' : 'getrennt';
      if (dc === 'battery_charging') return an ? 'lädt' : 'lädt nicht';
      return an ? 'an' : 'aus';
    }
    if (UEBERSETZUNG[st] && isNaN(parseFloat(st))) return UEBERSETZUNG[st];
    const n = parseFloat(st);
    if (!isNaN(n) && /^-?\d/.test(st)) {
      const e = a.unit_of_measurement || '';
      const st2 = e === 'km' || e === '%' || e === 'min' ? 0 : 1;
      return `${fmt.zahl(n, n % 1 ? st2 : 0)}${e ? ' ' + esc(e) : ''}`;
    }
    return esc(st);
  }
  function name(s) {
    return esc(((s.attributes || {}).friendly_name || s.entity_id).replace(ohneName, ''));
  }

  async function knopf(id, text) {
    const sh = T.ui.sheet(`<h3>${esc(text)}?</h3><p class="unter">Der Befehl geht über ${esc(D.hersteller() ? 'die ' + D.hersteller() + '-Cloud' : 'die Hersteller-Cloud')} an das Auto. Das kann einige Minuten dauern.</p>
      <div class="zwei"><button class="btn glasknopf" data-aktion="zu">Abbrechen</button><button class="btn primaer" id="k-ok">Ausführen</button></div>`);
    sh.querySelector('#k-ok').onclick = async () => {
      try { await T.ha.dienst('button', 'press', { entity_id: id }); T.ui.zu(); T.ui.toast('Befehl gesendet'); }
      catch (e) { T.ui.zu(); T.ui.toast('Fehler: ' + e.message); }
    };
  }

  function zeichne(el) {
    if (!D.geladen) { el.innerHTML = T.ui.kopf('Fahrzeug'); T.ui.laedt(el.appendChild(document.createElement('div'))); return; }
    const liste = D.konfig.fahrzeug;   // Entitäten des Auto-Geräts (aus der Integration)
    const alle = liste && liste.length ? liste.map(id => D.zustand[id]).filter(Boolean)
      : Object.values(D.zustand).filter(s => s.entity_id.includes(PRAEFIX));
    PRAEFIX = gemeinsam(alle.map(s => s.entity_id));
    const sensoren = alle.filter(s => /^(sensor|binary_sensor)\./.test(s.entity_id))
      .sort((a, b) => { const x = REIHE.indexOf(kurz(a.entity_id)), y = REIHE.indexOf(kurz(b.entity_id)); return (x < 0 ? 99 : x) - (y < 0 ? 99 : y); });
    const knoepfe = T.mama ? [] : alle.filter(s => s.entity_id.startsWith('button.'));
    const auswahl = T.mama ? [] : alle.filter(s => s.entity_id.startsWith('select.'));
    const ort = alle.find(s => s.entity_id.startsWith('device_tracker.'));
    const finde = k => alle.find(s => kurz(s.entity_id) === k && /^sensor\./.test(s.entity_id));
    const akku = finde('batterie'), reichweite = finde('batteriereichweite'), km = finde('kilometerstand');
    const p = akku ? parseFloat(akku.state) : NaN;
    const laedt = D.wert(D.e('laedt')) === 'on';
    const stecker = D.wert(D.e('stecker')) === 'on';
    const foto = T.ui.foto();
    const oa = ort ? ort.attributes || {} : {};
    const ortName = ort ? (UEBERSETZUNG[ort.state] || ort.state) : '–';
    const karte = oa.latitude ? `https://www.google.com/maps/search/?api=1&query=${oa.latitude},${oa.longitude}` : null;
    const stand = akku ? new Date(akku.last_updated || akku.last_changed) : null;

    el.innerHTML = T.ui.kopf('Fahrzeug', [D.hersteller(), D.autoName()].filter(Boolean).join(' ')) + `
      <div class="glass held ${foto ? '' : 'ohne'}" style="${foto ? `background-image:url('${foto}')` : ''}">
        <div class="verlauf"></div>
        <button class="btn glasknopf klein foto-knopf" data-aktion="foto">📷 ${foto ? 'Foto ändern' : 'Foto hinzufügen'}</button>
        <div class="inhalt">
          <div><div class="name">${esc(D.autoName())}</div>
            <div class="ort-text">📍 ${esc(ortName)}${karte ? ` · <a href="${karte}" target="_blank" rel="noopener" style="color:#fff">Karte</a>` : ''}</div>
            <div class="ort-text">${km ? fmt.zahl(parseFloat(km.state)) + ' km' : ''}${reichweite ? ' · Reichweite ' + wertText(reichweite) : ''}</div></div>
          <div class="ring" style="--p:${isNaN(p) ? 0 : p}"><div>${isNaN(p) ? '–' : fmt.zahl(p) + '%'}<small>${laedt ? '⚡ lädt' : stecker ? '🔌 Stecker' : 'Akku'}</small></div></div>
        </div>
      </div>
      <div class="kacheln">${sensoren.map(s => `<div class="glass kachel"><div class="t">${ICON[kurz(s.entity_id)] || '•'} ${name(s)}</div><div class="w" style="font-size:22px">${wertText(s)}</div></div>`).join('')}</div>
      ${auswahl.length ? `<div class="glass karte"><h2>Einstellungen</h2><table class="tabelle-klein">${auswahl.map(s => `<tr><td>${name(s)}</td><td>${wertText(s)}</td></tr>`).join('')}</table></div>` : ''}
      ${knoepfe.length ? `<div class="glass karte"><h2>Befehle</h2><div class="zeile-knoepfe">${knoepfe.map(s => `<button class="btn glasknopf" data-knopf="${s.entity_id}">${name(s)}</button>`).join('')}</div></div>` : ''}
      ${oa.latitude && !T.mama ? `<div class="glass karte"><h2>Standort</h2><table class="tabelle-klein"><tr><td>Ort</td><td>${esc(ortName)}</td></tr>
        <tr><td>Koordinaten</td><td>${fmt.zahl(oa.latitude, 5)}, ${fmt.zahl(oa.longitude, 5)}</td></tr></table>
        <div style="margin-top:12px"><a class="btn glasknopf" style="width:100%;text-decoration:none" href="${karte}" target="_blank" rel="noopener">In Karten öffnen</a></div></div>` : ''}
      <p class="aktualisiert">${esc(D.hersteller() || 'Hersteller')}-Cloud · Stand ${stand ? fmt.datum(stand) + ' ' + fmt.zeit(stand) : '–'} · Anzeige aktualisiert sich jede Minute</p>`;
    el.querySelectorAll('[data-knopf]').forEach(b => b.onclick = () => knopf(b.dataset.knopf, b.textContent));
  }

  T.ui.seiten.fahrzeug = { zeichne };
})(window.T);
