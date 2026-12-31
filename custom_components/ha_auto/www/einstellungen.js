/* HA Auto – Einstellungen auf einer Seite: aufklappbare Bereiche, jede Änderung wird sofort gespeichert */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const TAGE = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag'];
  const DOMAIN = { akku: 'sensor', reichweite: 'sensor', kilometerstand: 'sensor', restladezeit: 'sensor', batterietemperatur: 'sensor', aussentemperatur: 'sensor',
    standort: 'device_tracker', handy: 'device_tracker', laedt: 'binary_sensor', stecker: 'binary_sensor', android_auto: 'binary_sensor,input_boolean', wetter: 'weather,sensor' };
  let d = null, el = null, offen = new Set(['fahrer']), zurueckZu = 'fahrten', timer = null, warte = new Set(), status = '';

  /* ------------------------------------------------------------------ Hilfen */
  const holen = (pfad) => pfad.split('.').reduce((o, k) => (o == null ? o : o[k]), d.optionen);
  function setzen(pfad, wert) {
    const teile = pfad.split('.'); let o = d.optionen;
    for (let i = 0; i < teile.length - 1; i++) { if (o[teile[i]] == null) o[teile[i]] = /^\d+$/.test(teile[i + 1]) ? [] : {}; o = o[teile[i]]; }
    o[teile[teile.length - 1]] = wert;
    speichern(teile[0]);
  }
  function speichern(schluessel) {
    warte.add(schluessel); status = 'speichert …'; zeigeStatus();
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const teil = {}; warte.forEach(k => { teil[k] = d.optionen[k]; }); warte = new Set();
      try {
        const r = await T.ha.api('/api/ha_auto/einstellungen', { method: 'POST', body: JSON.stringify({ optionen: teil }) });
        if (r && r.optionen) { const strukturell = 'fahrtarten' in teil; d.optionen = r.optionen; if (strukturell) zeichne(); }
        status = '✓ gespeichert'; zeigeStatus();
        T.daten.konfig = null;
      } catch (e) { status = '⚠ nicht gespeichert: ' + e.message; zeigeStatus(); }
    }, 700);
  }
  function zeigeStatus() { const s = el && el.querySelector('#e-status'); if (s) s.textContent = status; }

  function optionen(domain, aktuell, leer) {
    const liste = domain.split(',').flatMap(x => d.auswahl[x] || []);
    let html = leer ? `<option value="">${esc(leer)}</option>` : '';
    if (aktuell && !liste.some(x => x.id === aktuell)) html += `<option value="${esc(aktuell)}" selected>${esc(aktuell)} (nicht gefunden)</option>`;
    const gruppen = {};
    liste.forEach(x => { (gruppen[x.geraet || 'Ohne Gerät'] = gruppen[x.geraet || 'Ohne Gerät'] || []).push(x); });
    for (const [g, xs] of Object.entries(gruppen)) {
      html += `<optgroup label="${esc(g)}">` + xs.map(x => `<option value="${esc(x.id)}"${x.id === aktuell ? ' selected' : ''}>${esc(x.name)}</option>`).join('') + '</optgroup>';
    }
    return html;
  }
  const auswahl = (pfad, domain, leer) => `<select class="eingabe" data-pfad="${pfad}">${optionen(domain, holen(pfad), leer)}</select>`;
  const feld = (titel, inhalt, hinweis) => `<label class="feld"><span>${titel}</span>${inhalt}${hinweis ? `<small class="e-hinweis">${hinweis}</small>` : ''}</label>`;
  const text = (pfad, platz) => `<input class="eingabe" data-pfad="${pfad}" value="${esc(holen(pfad) ?? '')}" placeholder="${esc(platz || '')}">`;
  const zahl = (pfad, schritt) => `<input class="eingabe" type="number" inputmode="decimal" step="${schritt || 'any'}" data-pfad="${pfad}" data-zahl="1" value="${esc(holen(pfad) ?? '')}">`;
  const schalter = (pfad, titel) => `<label class="e-schalter"><input type="checkbox" data-pfad="${pfad}" data-bool="1"${holen(pfad) ? ' checked' : ''}><span>${titel}</span></label>`;
  const name = (domain, id) => ((d.auswahl[domain] || []).find(x => x.id === id) || {}).name || id || '–';
  const buecher = () => d.optionen.fahrtarten.map(f => ({ key: f.key, name: f.name })).concat([d.privat]);

  function bereich(id, icon, titel, zusammenfassung, inhalt) {
    return `<details class="glass e-bereich" data-bereich="${id}"${offen.has(id) ? ' open' : ''}>
      <summary><span class="e-ico">${icon}</span><span class="e-titel"><b>${titel}</b><small>${zusammenfassung}</small></span><span class="e-pfeil">›</span></summary>
      <div class="e-inhalt">${inhalt}</div></details>`;
  }

  /* ------------------------------------------------------------------ Bereiche */
  /* Gruppen im Bereich „Fahrzeug & Entitäten“ */
  const GRUPPEN = [
    ['🚗', 'Fahrzeugdaten', 'Kommen aus der Integration deines Autos.', ['kilometerstand', 'aussentemperatur', 'wetter']],
    ['📍', 'Standort', 'Wo steht das Auto? Grundlage für Karte, Reichweite und Fahrtenbuch.', ['standort']],
    ['🔋', 'Batterie & Laden', 'Akku, Reichweite und Ladezustand.', ['akku', 'reichweite', 'batterietemperatur', 'laedt', 'stecker', 'restladezeit']],
    ['📱', 'Handy-Schnittstelle', 'Haupt-Handy für Ladewächter, Routen und Benachrichtigungen. Weitere Handys und Fahrer stehen unter „Fahrer & Fahrtenbuch“.', ['handy', 'android_auto']],
  ];
  /* aktueller Wert einer Entität, z. B. „100 %“ – hilft beim Prüfen der Zuordnung */
  function aktuell(rolle) {
    const id = d.optionen[rolle], x = (DOMAIN[rolle] || 'sensor').split(',').flatMap(k => d.auswahl[k] || []).find(e => e.id === id);
    if (!x || x.wert == null) return '';
    const w = { on: 'an', off: 'aus', home: 'zu Hause', not_home: 'unterwegs', unknown: 'unbekannt', unavailable: 'nicht verfügbar' }[x.wert] || x.wert;
    return `aktuell: ${esc(w)}${x.einheit && !/[a-z]/i.test(w) ? ' ' + esc(x.einheit) : ''}${x.seit ? ` · seit ${esc(x.seit)}` : ''}`;
  }

  /* Kurzwert für die zugeklappte Gruppe, z. B. „100 %“, „59871 km“, „zu Hause“ */
  function kurzwert(rolle) {
    const id = d.optionen[rolle], x = (DOMAIN[rolle] || 'sensor').split(',').flatMap(k => d.auswahl[k] || []).find(e => e.id === id);
    if (!x || x.wert == null || ['unknown', 'unavailable'].includes(x.wert)) return '';
    if (rolle === 'laedt') return x.wert === 'on' ? 'lädt' : '';
    if (rolle === 'stecker') return x.wert === 'on' ? 'eingesteckt' : 'nicht eingesteckt';
    if (rolle === 'android_auto') return x.wert === 'on' ? 'AA verbunden' : '';
    if (rolle === 'handy') return x.name || '';
    if (rolle === 'batterietemperatur') return x.wert + (x.einheit ? ' ' + x.einheit : '');
    if (rolle === 'restladezeit' || rolle === 'wetter' || rolle === 'aussentemperatur') return '';
    const w = { home: 'zu Hause', not_home: 'unterwegs' }[x.wert] || x.wert;
    return w + (x.einheit && !/[a-z]/i.test(w) ? ' ' + x.einheit : '');
  }

  function fahrzeug() {
    const o = d.optionen, auto = (d.erkannt.autos || [])[0];
    const abweichend = auto && Object.entries(auto.rollen).some(([k, v]) => o[k] !== v);
    let h = '<p class="e-erkl">Welche Entitäten liefern die Daten deines Autos? HA Auto schlägt passende Geräte selbst vor. Neben jeder Auswahl steht der aktuelle Wert – so siehst du gleich, ob die Zuordnung stimmt.</p>';
    if (auto) h += `<div class="e-vorschlag">🔎 Erkannt: <b>${esc(auto.geraet)}</b> (${esc(auto.plattform)})${abweichend ? ' <button class="btn klein glasknopf" data-aktion-e="auto-uebernehmen">Vorschlag übernehmen</button>' : ' ✓'}</div>`;
    const genutzt = new Set();
    for (const [icon, titel, erkl, rollen] of GRUPPEN) {
      let g = `<p class="e-hinweis">${erkl}</p>`;
      for (const rolle of rollen) {
        if (!d.rollen[rolle]) continue;
        genutzt.add(rolle);
        g += feld(d.rollen[rolle], auswahl(rolle, DOMAIN[rolle] || 'sensor', '– nicht vorhanden –'), aktuell(rolle));
      }
      if (titel === 'Standort') {
        g += schalter('strecken_speichern', 'Fahrstrecken speichern (Karte und GPX je Fahrt)');
        g += schalter('fahrtenbuch_schatten', 'Probelauf: Fahrtenbuch nur nach /media/auto_schatten/ schreiben (nach Neustart)');
      }
      if (titel === 'Batterie & Laden') {
        g += feld('Nutzbare Akku-kWh je % (Ersatzwert)', zahl('kwh_je_prozent', '0.001'), 'Wird genutzt, solange HA Auto noch nichts aus deinen Ladungen gelernt hat.');
        const st = Array.isArray(o.steckertypen) && o.steckertypen.length ? o.steckertypen : ['typ2', 'schuko'];
        g += `<div class="feld"><span>Steckertypen deines Autos</span><div class="e-chips">${Object.entries(d.steckertypen_namen || {}).map(([k, n]) =>
          `<button class="chip${st.includes(k) ? ' aktiv e-an' : ''}" data-stecker="${k}">${esc(n)}</button>`).join('')}</div>
          <small class="e-hinweis">Karte, Android Auto, Ladewächter und Routenplanung zeigen nur Säulen mit diesen Steckern.</small></div>`;
      }
      if (titel === 'Handy-Schnittstelle') g += `<p class="e-hinweis">Benachrichtigungen gehen an ${esc(d.benachrichtigung || '–')} (aus dem Handy ermittelt).</p>`;
      const id = 'fz.' + titel, werte = rollen.map(kurzwert).filter(Boolean).join(' · ');
      h += `<details class="e-karte e-unter e-gruppe"${offen.has(id) ? ' open' : ''} data-unter="${id}"><summary><b>${icon} ${titel}</b><small>${esc(werte) || esc(erkl)}</small></summary>${g}</details>`;
    }
    const rest = Object.keys(d.rollen).filter(k => !genutzt.has(k));
    if (rest.length) { h += `<details class="e-karte e-unter e-gruppe"${offen.has('fz.weitere') ? ' open' : ''} data-unter="fz.weitere"><summary><b>⋯ Weitere</b></summary>${rest.map(k => feld(d.rollen[k], auswahl(k, DOMAIN[k] || 'sensor', '– nicht vorhanden –'), aktuell(k))).join('')}</details>`; }
    return bereich('fahrzeug', '🚗', 'Fahrzeug & Entitäten', auto ? `${esc(auto.geraet)} · Akku, Standort, Handy` : 'Akku, Standort, Handy', h);
  }

  function tarife() {
    const o = d.optionen, wahl = Array.isArray(o.tarife) ? o.tarife : d.karten.map(k => k.name);
    let h = '<p class="e-erkl">Tippe die Ladekarten an, die du hast. Karte, Android Auto und Ladewächter rechnen dann mit deinen Karten und vergleichen mit dem Ad-hoc-Preis der Säule.</p>';
    const gewaehlt = d.karten.filter(k => wahl.includes(k.name)).map(k => k.name);
    h += `<details class="e-karte e-unter e-auswahl"${offen.has('karten') ? ' open' : ''} data-unter="karten"><summary><b>Meine Ladekarten: ${gewaehlt.length ? esc(gewaehlt.join(', ')) : 'keine gewählt'}</b></summary>
      <div class="e-liste">${d.karten.map(k => `<button class="e-zeile${wahl.includes(k.name) ? ' e-an' : ''}" data-karte="${esc(k.name)}" title="${esc(k.zusatz)}"><span class="e-haken">${wahl.includes(k.name) ? '☑' : '☐'}</span><span>${esc(k.name)}<small>${k.eigen != null ? String(k.eigen).replace('.', ',') + ' €/kWh' : ''}${k.grund ? ' · ' + String(k.grund).replace('.', ',') + ' €/Monat' : ' · ohne Grundgebühr'}</small></span></button>`).join('')}</div></details>`;
    h += feld('Strompreis zu Hause (€/kWh)', zahl('strompreis', '0.0001'));
    h += '<h4 class="e-h4">Eigene Tarife</h4>';
    (o.eigene_tarife || []).forEach((t, i) => {
      const p = `eigene_tarife.${i}`;
      h += `<div class="e-karte">${feld('Name', text(p + '.name', 'z. B. Stadtwerke-Ladekarte'))}
        <div class="e-zwei">${feld('Preis eigenes Netz (€/kWh)', zahl(p + '.eigen'))}${feld('Preis anderswo (€/kWh)', zahl(p + '.fremd'), 'leer = geht dort nicht')}</div>
        ${feld('Eigenes Netz (Betreiber, mit Komma)', text(p + '.netz', 'z. B. mark-e, enervie'), 'leer = Preis gilt überall')}
        <div class="e-zwei">${feld('Gebühr je Ladevorgang (€)', zahl(p + '.start'))}${feld('Grundgebühr je Monat (€)', zahl(p + '.grund'))}</div>
        <button class="btn leise e-weg" data-weg="eigene_tarife.${i}">Tarif löschen</button></div>`;
    });
    h += '<button class="btn glasknopf klein" data-neu="eigene_tarife">＋ Eigenen Tarif eintragen</button>';
    const ep = o.eigene_preise || [];
    const eur = x => (x === '' || x == null ? '–' : Number(x).toFixed(2).replace('.', ',')) + ' €';
    h += `<details class="e-karte e-unter e-auswahl"${offen.has('eigene_preise') ? ' open' : ''} data-unter="eigene_preise"><summary><b>Eigene Kartenpreise je Betreiber: ${ep.length ? ep.length + ' eingetragen' : 'noch keine'}</b><small>${ep.length ? esc(ep.slice(0, 3).map(p => `${p.karte} bei ${p.betreiber || '?'}`).join(' · ')) + (ep.length > 3 ? ' …' : '') : 'noch keine Preise eingetragen'}</small></summary>`;
    h += '<p class="e-erkl">Was dir die App deines Anbieters an einer Säule zeigt, z. B. Vattenfall an Mark-E-Säulen. Gilt für alle Säulen dieses Betreibers und geht allen anderen Angaben vor. Schneller geht es im Säulen-Fenster der Karte („✏️ Kartenpreise eintragen“).</p>';
    const kartenNamen = d.karten.map(k => k.name).concat((o.eigene_tarife || []).map(t => t.name));
    ep.forEach((p, i) => {
      const q = `eigene_preise.${i}`, alt = p.datum && (Date.now() - new Date(p.datum)) / 864e5 > 92;
      h += `<details class="e-karte e-unter"${offen.has(q) ? ' open' : ''} data-unter="${q}"><summary><b>${alt ? '⚠ ' : ''}${esc(p.karte)} · ${esc(p.betreiber || '?')}</b><small>${eur(p.preis)}/kWh${p.start ? ' + ' + eur(p.start) + ' Start' : ''}${p.datum ? ' · ' + p.datum.split('-').reverse().join('.') : ''}</small></summary>${feld('Ladekarte', `<select class="eingabe" data-pfad="${q}.karte">${kartenNamen.map(n => `<option${n === p.karte ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`)}
        ${feld('Betreiber der Säulen (mehrere mit Komma)', text(q + '.betreiber', 'z. B. Mark-E'))}
        <div class="e-zwei">${feld('Preis (€/kWh)', zahl(q + '.preis'))}${feld('Startgebühr (€)', zahl(q + '.start'))}</div>
        ${p.datum ? `<small class="e-hinweis">${alt ? '⚠ ' : ''}eingetragen am ${p.datum.split('-').reverse().join('.')}${alt ? ' – bitte prüfen, älter als 3 Monate' : ''}</small>` : ''}
        ${p.preis && p.betreiber && T.beleg ? `<button class="btn leise" data-teilen="${i}">🌍 Mit anderen teilen</button>` : ''}
        <button class="btn leise e-weg" data-weg="${q}">Preis löschen</button></details>`;
    });
    h += '<button class="btn glasknopf klein" data-neu="eigene_preise">＋ Kartenpreis eintragen</button> <button class="btn glasknopf klein" data-beleg="1">🧾 Rechnung oder Screenshot einlesen</button>';
    h += schalter('community_preise', 'Kartenpreise anderer HA-Auto-Nutzer verwenden (Community, von GitHub)') + '</details>';
    const n = wahl.length + (o.eigene_tarife || []).length;
    return bereich('tarife', '⚡', 'Ladetarife & Strompreise', `${n} ${n === 1 ? 'Karte' : 'Karten'} · zu Hause ${String(Math.round((o.strompreis || 0) * 10000) / 100).replace('.', ',')} ct`, h);
  }

  function fahrtarten() {
    const o = d.optionen;
    let h = '<p class="e-erkl">Jede Fahrtart hat ein eigenes Fahrtenbuch. Eine Fahrt bekommt die Fahrtart, wenn ihr Schalter an ist (auch in Android Auto wählbar), sonst automatisch nach Zonen und Uhrzeit. Alle übrigen Fahrten landen in <b>Privat</b>.</p>';
    o.fahrtarten.forEach((f, i) => {
      const p = `fahrtarten.${i}`, z = f.zeit;
      const regel = f.zone_a && f.zone_b ? `${name('zone', f.zone_a)} ↔ ${name('zone', f.zone_b)}${z ? ` · ${TAGE[z.tag_von].slice(0, 2)} ${z.uhr_von} Uhr – ${TAGE[z.tag_bis].slice(0, 2)} ${z.uhr_bis} Uhr` : ''}` : 'nur per Schalter';
      h += `<details class="e-karte e-unter"${offen.has(p) ? ' open' : ''} data-unter="${p}"><summary><b>${esc(f.name)}</b><small>${esc(regel)}</small></summary>
        ${feld('Name', text(p + '.name'))}
        ${feld('Vorhandener Schalter (optional)', auswahl(p + '.schalter', 'input_boolean', '– nur der Schalter von HA Auto –'), 'HA Auto legt immer einen eigenen Schalter an; ein input_boolean wird mitgeschaltet.')}
        <div class="e-zwei">${feld('Automatik: Zone A', auswahl(p + '.zone_a', 'zone', '– keine –'))}${feld('Zone B', auswahl(p + '.zone_b', 'zone', '– keine –'))}</div>
        <label class="e-schalter"><input type="checkbox" data-zeit="${i}"${z ? ' checked' : ''}><span>Automatik nur im Zeitfenster</span></label>
        ${z ? `<div class="e-zwei">${feld('Ab', `<select class="eingabe" data-pfad="${p}.zeit.tag_von" data-int="1">${TAGE.map((t, n) => `<option value="${n}"${n === z.tag_von ? ' selected' : ''}>${t}</option>`).join('')}</select>`)}${feld('Uhr', zahl(p + '.zeit.uhr_von', '1'))}</div>
          <div class="e-zwei">${feld('Bis', `<select class="eingabe" data-pfad="${p}.zeit.tag_bis" data-int="1">${TAGE.map((t, n) => `<option value="${n}"${n === z.tag_bis ? ' selected' : ''}>${t}</option>`).join('')}</select>`)}${feld('Uhr', zahl(p + '.zeit.uhr_bis', '1'))}</div>` : ''}
        <p class="e-hinweis">Fahrtenbuch: ${esc(f.datei || 'wird angelegt')}</p>
        <button class="btn leise e-weg" data-weg="${p}">Fahrtart löschen (das Fahrtenbuch bleibt erhalten)</button></details>`;
    });
    h += '<button class="btn glasknopf klein" data-neu="fahrtarten">＋ Fahrtart hinzufügen</button>';
    return bereich('fahrtarten', '🧾', 'Fahrtarten', esc(o.fahrtarten.map(f => f.name).join(', ')), h);
  }

  function fahrer() {
    const o = d.optionen, bekannt = new Set(o.fahrer.map(f => f.handy));
    let h = '<p class="e-erkl"><b>Jedes Handy kann einer Fahrtart fest zugeordnet werden.</b> Alle Fahrten, die mit diesem Handy aufgezeichnet werden, landen dann im Fahrtenbuch dieser Fahrtart – außer, ein Fahrtart-Schalter ist gedrückt. Erkannt wird der Fahrer am Handy, das sich mit Android Auto verbindet.</p>';
    o.fahrer.forEach((f, i) => {
      const p = `fahrer.${i}`;
      h += `<div class="e-karte"><div class="e-fkopf">📱 <b>${esc(f.name)}</b><small>${esc(name('device_tracker', f.handy))}</small></div>
        <label class="feld e-wichtig"><span>Fahrten mit diesem Handy gehen ins Fahrtenbuch</span>
          <select class="eingabe" data-pfad="${p}.fahrtart"><option value="">automatisch (Schalter/Zonen)</option>${buecher().map(b => `<option value="${esc(b.key)}"${b.key === f.fahrtart ? ' selected' : ''}>${esc(b.name)}</option>`).join('')}</select></label>
        ${feld('Name', text(p + '.name'))}
        ${feld('Handy-Standort', auswahl(p + '.handy', 'device_tracker'))}
        ${feld('Android Auto / CarPlay verbunden', auswahl(p + '.android_auto', 'binary_sensor,input_boolean'), 'iPhone: Helfer (input_boolean), den ein Kurzbefehl bei CarPlay ein- und ausschaltet')}
        ${feld('Adress-Sensor (Abfahrt und Ziel)', auswahl(p + '.adresse', 'sensor', '– keiner –'))}
        ${o.fahrer.length > 1 ? `<button class="btn leise e-weg" data-weg="${p}">Fahrer entfernen</button>` : ''}</div>`;
    });
    const neu = (d.erkannt.handys || []).filter(x => !bekannt.has(x.handy));
    neu.forEach(x => { h += `<button class="btn glasknopf klein" data-handy="${esc(x.handy)}">＋ ${esc(x.name)} hinzufügen (erkannt)</button>`; });
    h += '<button class="btn glasknopf klein" data-neu="fahrer">＋ Weiteres Handy von Hand</button>';
    const fest = o.fahrer.filter(f => f.fahrtart).length;
    return bereich('fahrer', '👤', 'Fahrer & Fahrtenbuch', `${o.fahrer.length} ${o.fahrer.length === 1 ? 'Handy' : 'Handys'}${fest ? ` · ${fest} mit fester Fahrtart` : ' · Fahrtart je Handy festlegbar'}`, h);
  }

  function mail() {
    const o = d.optionen;
    let h = '<p class="e-erkl">Welche Fahrtenbücher sollen wann an wen gehen? Bei „Alle Fahrtenbücher“ enthält die Excel-Datei ein Blatt mit allen Fahrten und je Fahrtart ein weiteres.</p>';
    o.mail.forEach((m, i) => {
      const p = `mail.${i}`, alle = (m.buecher || []).includes('_alle');
      h += `<details class="e-karte e-unter"${offen.has(p) ? ' open' : ''} data-unter="${p}"><summary><b>${esc(m.name)}</b><small>${esc(d.intervalle[m.intervall] || m.intervall)} · ${esc(d.formate[m.format] || m.format)}</small></summary>
        ${feld('Bezeichnung', text(p + '.name'))}
        <div class="feld"><span>Fahrtenbücher</span><div class="e-chips">
          <button class="chip${alle ? ' aktiv e-an' : ''}" data-buch="${i}|_alle">Alle Fahrtenbücher</button>
          ${buecher().map(b => `<button class="chip${!alle && (m.buecher || []).includes(b.key) ? ' aktiv e-an' : ''}" data-buch="${i}|${esc(b.key)}">${esc(b.name)}</button>`).join('')}</div></div>
        <div class="e-zwei">${feld('Intervall', `<select class="eingabe" data-pfad="${p}.intervall">${Object.entries(d.intervalle).map(([k, v]) => `<option value="${k}"${k === m.intervall ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select>`)}
          ${feld('Format', `<select class="eingabe" data-pfad="${p}.format">${Object.entries(d.formate).map(([k, v]) => `<option value="${k}"${k === m.format ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select>`)}</div>
        ${feld('Mail-Konto (SMTP)', auswahl(p + '.dienst', 'notify', '– wählen –'), (d.auswahl.notify || []).length ? '' : 'Zuerst die Integration „SMTP“ einrichten.')}
        <button class="btn leise e-weg" data-weg="${p}">Versand löschen</button></details>`;
    });
    h += '<button class="btn glasknopf klein" data-neu="mail">＋ Mail-Versand hinzufügen</button>';
    return bereich('mail', '✉️', 'Mail-Versand', `${o.mail.length} ${o.mail.length === 1 ? 'Versand' : 'Versände'}`, h);
  }

  /* ------------------------------------------------------------------ Seite */
  function zeichne() {
    if (!el) return;
    const y = window.scrollY;
    el.innerHTML = `<header class="kopf"><div><button class="btn leise e-zurueck" data-aktion-e="zurueck">‹ Zurück</button><h1>Einstellungen</h1>
      <div class="unter" id="e-status">${esc(status || 'Jede Änderung wird sofort gespeichert')}</div></div></header>
      ${d.admin ? '' : '<div class="glass karte warnung">Nur Administratoren können Einstellungen ändern.</div>'}
      ${fahrzeug()}${tarife()}${fahrtarten()}${fahrer()}${mail()}`;
    window.scrollTo({ top: y });
  }

  async function laden(ziel) {
    el = ziel;
    T.ui.laedt(el);
    try { d = await T.ha.api('/api/ha_auto/einstellungen'); zeichne(); }
    catch (e) { el.innerHTML = `<div class="glass karte warnung">Einstellungen nicht abrufbar: ${esc(e.message)}</div>`; }
  }

  function wertVon(x) {
    if (x.dataset.bool) return x.checked;
    if (x.dataset.int) return parseInt(x.value, 10);
    if (x.dataset.zahl) return x.value === '' ? '' : Number(String(x.value).replace(',', '.'));
    return x.value;
  }

  document.addEventListener('input', e => {
    const x = e.target.closest('#s-einstellungen [data-pfad]');
    if (x && (x.tagName === 'INPUT' && !x.dataset.bool)) {
      setzen(x.dataset.pfad, wertVon(x));
      if (/\.name$/.test(x.dataset.pfad)) { const b = x.closest('details.e-unter, .e-karte'); const t = b && b.querySelector('summary b, .e-fkopf b'); if (t) t.textContent = x.value || '–'; }
    }
  });
  document.addEventListener('change', e => {
    const x = e.target.closest('#s-einstellungen [data-pfad]');
    if (x) { setzen(x.dataset.pfad, wertVon(x)); if (x.tagName === 'SELECT' || x.dataset.bool) zeichne(); return; }
    const z = e.target.closest('#s-einstellungen [data-zeit]');
    if (z) {
      const f = d.optionen.fahrtarten[+z.dataset.zeit];
      if (z.checked) f.zeit = { tag_von: 0, uhr_von: 0, tag_bis: 6, uhr_bis: 23 }; else delete f.zeit;
      offen.add('fahrtarten.' + z.dataset.zeit); speichern('fahrtarten'); zeichne();
    }
  });
  document.addEventListener('toggle', e => {
    const t = e.target;
    if (!t.closest || !t.closest('#s-einstellungen')) return;
    const id = t.dataset.bereich || t.dataset.unter;
    if (id) { if (t.open) offen.add(id); else offen.delete(id); }
  }, true);
  document.addEventListener('click', e => {
    const s = document.getElementById('s-einstellungen');
    if (!s || !s.contains(e.target)) return;
    const b = e.target.closest('button'); if (!b) return;
    const o = d.optionen;
    if (b.dataset.aktionE === 'zurueck') { T.ui.zeige(zurueckZu || 'fahrten'); return; }
    if (b.dataset.aktionE === 'auto-uebernehmen') {
      const r = d.erkannt.autos[0].rollen; Object.entries(r).forEach(([k, v]) => { o[k] = v; speichern(k); }); zeichne(); return;
    }
    if (b.dataset.stecker) {
      let w = Array.isArray(o.steckertypen) && o.steckertypen.length ? o.steckertypen.slice() : ['typ2', 'schuko'];
      w = w.includes(b.dataset.stecker) ? w.filter(k => k !== b.dataset.stecker) : w.concat([b.dataset.stecker]);
      if (!w.length) { T.ui.toast('Mindestens ein Steckertyp muss gewählt sein'); return; }
      o.steckertypen = w; speichern('steckertypen'); zeichne(); return;
    }
    if (b.dataset.karte) {
      let wahl = Array.isArray(o.tarife) ? o.tarife.slice() : d.karten.map(k => k.name);
      wahl = wahl.includes(b.dataset.karte) ? wahl.filter(k => k !== b.dataset.karte) : wahl.concat([b.dataset.karte]);
      o.tarife = wahl; offen.add('karten'); speichern('tarife'); zeichne(); return;
    }
    if (b.dataset.buch) {
      const [i, key] = b.dataset.buch.split('|'), m = o.mail[+i];
      let w = (m.buecher || []).filter(k => k !== '_alle');
      if (key === '_alle') w = (m.buecher || []).includes('_alle') ? [] : ['_alle'];
      else w = w.includes(key) ? w.filter(k => k !== key) : w.concat([key]);
      m.buecher = w; speichern('mail'); zeichne(); return;
    }
    if (b.dataset.beleg) { T.beleg.oeffnen(() => { d = null; laden(el); }); return; }
    if (b.dataset.teilen) {
      const p = o.eigene_preise[+b.dataset.teilen];
      T.beleg.melden([{ karte: p.karte, betreiber: p.betreiber, preis: p.preis, start: p.start || 0, datum: p.datum || '' }], 'app')
        .then(r => T.ui.toast(r.github ? 'GitHub-Formular geöffnet' : 'Danke, gemeldet!')).catch(err => T.ui.toast('Nicht gemeldet: ' + err.message));
      return;
    }
    if (b.dataset.weg) {
      const [k, i] = b.dataset.weg.split('.');
      if (!confirm('Wirklich löschen?')) return;
      o[k].splice(+i, 1); speichern(k); zeichne(); return;
    }
    if (b.dataset.handy) {
      const x = d.erkannt.handys.find(h => h.handy === b.dataset.handy);
      o.fahrer.push({ name: x.name, handy: x.handy, android_auto: x.android_auto, adresse: x.adresse || '' });
      offen.add('fahrer'); speichern('fahrer'); zeichne(); return;
    }
    if (b.dataset.neu) {
      const k = b.dataset.neu;
      if (k === 'eigene_tarife') (o.eigene_tarife = o.eigene_tarife || []).push({ name: 'Eigener Tarif', eigen: 0.5, netz: '', start: 0, grund: 0 });
      if (k === 'eigene_preise') { offen.add('eigene_preise'); offen.add('eigene_preise.' + (o.eigene_preise || []).length); }
      if (k === 'eigene_preise') (o.eigene_preise = o.eigene_preise || []).push({ karte: (Array.isArray(o.tarife) && o.tarife[0]) || (d.karten[0] || {}).name || '', betreiber: '', preis: '', start: 0 });
      if (k === 'fahrtarten') { o.fahrtarten.push({ name: 'Neue Fahrtart' }); offen.add('fahrtarten.' + (o.fahrtarten.length - 1)); }
      if (k === 'mail') { o.mail.push({ name: 'Neuer Versand', buecher: ['_alle'], intervall: 'monatlich', format: 'xlsx', dienst: '' }); offen.add('mail.' + (o.mail.length - 1)); }
      if (k === 'fahrer') o.fahrer.push({ name: 'Neues Handy', handy: '', android_auto: '', adresse: '' });
      speichern(k); zeichne();
    }
  });

  T.ui.seiten.einstellungen = { zeichne(ziel) { if (T.ui.seite !== 'einstellungen' || (d && el === ziel)) return; laden(ziel); } };
  T.einstellungen = {
    oeffnen() { if (T.ui.seite && T.ui.seite !== 'einstellungen') zurueckZu = T.ui.seite; d = null; T.ui.zu(); T.ui.zeige('einstellungen'); }
  };
})(window.T);
