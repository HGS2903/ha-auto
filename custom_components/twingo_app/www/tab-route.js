/* HA Auto – Reiter „Route“: Routenplanung mit Verbrauch, Höhenmetern, Tempo und Ladestopps */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const D = T.daten, fmt = D.fmt;
  const ZULETZT = 'twingo_ziele';
  let karte = null, ebene = null, ziel = null, plan = null, ansicht = null, rechnet = null, suchTimer = null;

  const dauer = min => min >= 60 ? `${Math.floor(min / 60)} Std. ${String(min % 60).padStart(2, '0')} Min.` : `${min} Min.`;
  const zuletzt = () => { try { return JSON.parse(localStorage.getItem(ZULETZT) || '[]'); } catch (e) { return []; } };
  function merken(z) {
    try {
      const l = [z, ...zuletzt().filter(x => Math.abs(x.lat - z.lat) > 1e-4 || Math.abs(x.lon - z.lon) > 1e-4)].slice(0, 6);
      localStorage.setItem(ZULETZT, JSON.stringify(l));
    } catch (e) { /* egal */ }
    anAuto();
  }

  /* Android-App: letzte Ziele und den geplanten Weg auch der Android-Auto-Ansicht geben */
  function anAuto(v) {
    try {
      if (!window.TwingoAndroid) return;
      if (window.TwingoAndroid.ziele) window.TwingoAndroid.ziele(JSON.stringify(zuletzt()));
      if (v && ziel && window.TwingoAndroid.plan) {
        window.TwingoAndroid.plan(JSON.stringify({
          ziel: { titel: ziel.titel, lat: ziel.lat, lon: ziel.lon }, typ: v.typ, km: v.km, gesamt_min: v.gesamt_min,
          ladezeit_min: v.ladezeit_min, ankunft_prozent: v.ankunft_prozent, kwh: v.kwh, stand: Date.now(),
          stopps: v.stopps.map(s => ({ name: s.saeule.n || s.saeule.op || 'Ladesäule', adresse: s.saeule.adr || '', lat: s.saeule.lat, lon: s.saeule.lon,
            ankunft: s.ankunft, laden_bis: s.laden_bis, minuten: s.minuten, kwh: s.kwh_netz, kw: s.kw }))
        }));
      }
    } catch (e) { /* ältere App-Version */ }
  }

  function akkuDaten() {
    return { akku: D.num(D.e('akku')), rw: D.num(D.e('reichweite')) };
  }

  async function suchen(text, liste) {
    const a = T.karte.standort();
    if (text.trim().length < 3) { liste.innerHTML = vorschlaege(zuletzt(), 'Zuletzt'); return; }
    try {
      const d = await T.ha.api(`/api/twingo_app/suche?q=${encodeURIComponent(text)}${a ? `&lat=${a.lat}&lon=${a.lon}` : ''}`);
      liste.innerHTML = d.treffer.length ? vorschlaege(d.treffer) : `<p class="unter">${d.fehler ? 'Adresssuche gerade nicht erreichbar' : 'Nichts gefunden'}</p>`;
    } catch (e) { liste.innerHTML = `<p class="unter">Suche fehlgeschlagen: ${esc(e.message)}</p>`; }
  }
  function vorschlaege(l, titel) {
    if (!l.length) return '';
    return (titel ? `<p class="unter" style="margin:8px 4px 4px">${titel}</p>` : '') + l.map((t, i) =>
      `<button class="treffer" data-i="${i}" data-lat="${t.lat}" data-lon="${t.lon}" data-titel="${esc(t.titel)}" data-unter="${esc(t.unter || '')}">
        <b>${esc(t.titel)}</b>${t.unter ? `<span>${esc(t.unter)}</span>` : ''}</button>`).join('');
  }

  async function planen(el) {
    const a = T.karte.standort(), { akku, rw } = akkuDaten();
    const info = el.querySelector('#rt-ergebnis');
    if (!a || !akku || !rw) { info.innerHTML = '<div class="glass karte-text">Standort, Akkustand oder Reichweite des Autos fehlen.</div>'; return; }
    const url = `/api/twingo_app/route?von_lat=${a.lat}&von_lon=${a.lon}&nach_lat=${ziel.lat}&nach_lon=${ziel.lon}&akku=${akku}&rw=${rw}`;
    const nr = rechnet = Date.now();
    plan = null; ansicht = null; zeichneKarte();
    info.innerHTML = `<div class="glass karte-text"><div class="laden-spinner"></div><p class="unter" style="text-align:center">Route wird berechnet – mehrere Varianten mit Höhenprofil, Tempo und ggf. Ladestopps. Das dauert 20 Sekunden bis wenige Minuten …</p></div>`;
    try {
      for (let i = 0; i < 80; i++) {
        const d = await T.ha.api(url);
        if (rechnet !== nr) return;
        if (d.fehler) { info.innerHTML = `<div class="glass karte-text">${esc(d.fehler)}</div>`; return; }
        if (d.varianten) { plan = d; ansicht = d.gewaehlt; zeige(el); return; }
        await new Promise(r => setTimeout(r, 4000));
      }
      info.innerHTML = '<div class="glass karte-text">Die Berechnung dauert ungewöhnlich lange – bitte später noch einmal versuchen.</div>';
    } catch (e) { info.innerHTML = `<div class="glass karte-text">Routenplanung fehlgeschlagen: ${esc(e.message)}</div>`; }
  }

  /* Google Maps berechnet sonst seine eigene (schnellste) Strecke – Zwischenpunkte entlang unserer Route
     zwingen es auf denselben Weg. Google nimmt in Links höchstens etwa 9 Wegpunkte, Ladestopps zählen mit. */
  const km = (p, q) => { const r = Math.PI / 180, x = (q[1] - p[1]) * r * Math.cos((p[0] + q[0]) * r / 2), y = (q[0] - p[0]) * r; return 6371 * Math.hypot(x, y); };
  function zwischenpunkte(v) {
    const f = v.form || [], frei = 8 - v.stopps.length;
    if (f.length < 3 || frei < 1) return [];
    const kum = [0];
    for (let i = 1; i < f.length; i++) kum.push(kum[i - 1] + km(f[i - 1], f[i]));
    const gesamt = kum[kum.length - 1], n = Math.min(frei, Math.max(1, Math.round(gesamt / 12)));
    const punkte = [];
    for (let k = 1; k <= n; k++) {
      const ziel = gesamt * k / (n + 1);
      const i = kum.findIndex(x => x >= ziel);
      const p = f[Math.max(0, i)];
      if (v.stopps.some(s => km(p, [s.saeule.lat, s.saeule.lon]) < 2)) continue;
      punkte.push({ km: ziel, text: `${p[0].toFixed(5)},${p[1].toFixed(5)}` });
    }
    return punkte;
  }

  function navLink(a, v) {
    const entlang = zwischenpunkte(v);
    const f = v.form || [], kum = [0];
    for (let i = 1; i < f.length; i++) kum.push(kum[i - 1] + km(f[i - 1], f[i]));
    const position = p => { let b = 0, d = Infinity; f.forEach((q, i) => { const x = km(p, q); if (x < d) { d = x; b = i; } }); return kum[b] || 0; };
    const stopps = v.stopps.map(s => ({ km: position([s.saeule.lat, s.saeule.lon]), text: `${s.saeule.lat},${s.saeule.lon}` }));
    const wege = [...entlang, ...stopps].sort((x, y) => x.km - y.km).map(w => w.text).join('|');
    return `https://www.google.com/maps/dir/?api=1&origin=${a.lat},${a.lon}&destination=${ziel.lat},${ziel.lon}${wege ? `&waypoints=${encodeURIComponent(wege)}` : ''}&travelmode=driving`;
  }

  /* GPX-Datei der berechneten Route: OsmAnd kann ihr exakt folgen („Track folgen“, auch mit Android Auto) */
  const xml = t => String(t ?? '').replace(/[<>&"']/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' }[c]));
  function gpx(v) {
    const name = `${D.autoName()} → ${ziel.titel}`;
    const wpt = v.stopps.map((s, i) => `  <wpt lat="${s.saeule.lat}" lon="${s.saeule.lon}"><name>${xml(`Ladestopp ${i + 1}: ${s.saeule.n || s.saeule.op || 'Ladesäule'}`)}</name><desc>${xml(`Ankunft ${s.ankunft} %, laden bis ${s.laden_bis} %`)}</desc></wpt>`)
      .concat(`  <wpt lat="${ziel.lat}" lon="${ziel.lon}"><name>${xml(ziel.titel)}</name></wpt>`).join('\n');
    const pkt = v.form.map(p => `      <trkpt lat="${p[0]}" lon="${p[1]}"/>`).join('\n');
    return `<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="HA Auto" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata><name>${xml(name)}</name><time>${new Date().toISOString()}</time></metadata>
${wpt}
  <trk><name>${xml(name)}</name><type>car</type>
    <trkseg>
${pkt}
    </trkseg>
  </trk>
</gpx>
`;
  }
  async function gpxTeilen(v) {
    const datei = 'HA-Auto_Route_' + String(ziel.titel).replace(/[^A-Za-z0-9äöüÄÖÜß -]/g, '').trim().replace(/\s+/g, '_').slice(0, 40) + '.gpx';
    const r = await T.export.ausgeben(new Blob([gpx(v)], { type: 'application/gpx+xml' }), datei, 'application/gpx+xml');
    if (r === 'gespeichert') T.ui.toast('GPX gespeichert – in OsmAnd öffnen');
  }

  function stoppHtml(s, i) {
    const p = T.karte.preise(s.saeule, s.kwh_netz), best = p[0];
    const kosten = best ? best.preis * s.kwh_netz : null;
    return `<div class="stopp"><div class="stopp-nr" style="background:${T.karte.farbe(best ? best.preis : null)}">${i + 1}</div><div>
      <b>${esc(s.saeule.n || s.saeule.op || 'Ladesäule')}</b><span>${esc([s.saeule.op && s.saeule.n ? s.saeule.op : '', s.saeule.adr].filter(Boolean).join(' · '))}</span>
      <span>Ankunft mit ${s.ankunft} % · laden bis ${s.laden_bis} % · ${fmt.zahl(s.kwh_netz, 1)} kWh · ca. ${dauer(s.minuten)} bei ${fmt.zahl(s.kw)} kW</span>
      ${best ? `<span>günstigster Preis: ${esc(best.text)}/kWh (${esc(best.name)})${kosten !== null ? ` · ≈ ${fmt.eur(kosten)}` : ''}</span>` : '<span>Preis unbekannt</span>'}
      ${s.neben_km >= 0.5 ? `<span>${fmt.zahl(s.neben_km, 1)} km neben der Route</span>` : ''}</div></div>`;
  }

  function zeige(el) {
    const a = T.karte.standort(), info = el.querySelector('#rt-ergebnis');
    const v = plan.varianten[ansicht], andere = plan.varianten.length > 1 ? plan.varianten[1 - ansicht] : null;
    const name = x => x.typ === 'schnell' ? 'Schnellste' : 'Sparsamste';
    const kurz = x => (x.typ === 'schnell' ? 'Schnell' : 'Sparsam') + ' · ' + (x.gesamt_min >= 60 ? `${Math.floor(x.gesamt_min / 60)}:${String(x.gesamt_min % 60).padStart(2, '0')} h` : `${x.gesamt_min} Min.`);
    const ladekosten = v.stopps.reduce((s, x) => { const p = T.karte.preise(x.saeule, x.kwh_netz)[0]; return s + (p ? p.preis * x.kwh_netz : 0); }, 0);
    info.innerHTML = `
      ${plan.varianten.length > 1 ? `<div class="chips">${plan.varianten.map((x, i) => `<button class="chip${i === ansicht ? ' aktiv' : ''}" data-v="${i}"${i === ansicht ? ' style="background:var(--akzent)"' : ''}>${i === plan.gewaehlt ? '★ ' : ''}${kurz(x)}</button>`).join('')}</div>` : ''}
      <div class="glass karte-text">
        <p class="unter" style="margin-top:0">${ansicht === plan.gewaehlt ? '★ ' + esc(plan.grund) : 'Alternative – empfohlen ist die andere Variante'}</p>
        <div class="rt-kpis">
          <div><b>${fmt.zahl(v.km)} km</b><span>Strecke</span></div>
          <div><b>${dauer(v.gesamt_min)}</b><span>${v.ladezeit_min ? `davon ${dauer(v.ladezeit_min)} laden` : 'ohne Ladestopp'}</span></div>
          <div><b>${v.ankunft_prozent} %</b><span>Akku bei Ankunft</span></div>
          <div><b>${fmt.zahl(v.kwh, 1)} kWh</b><span>Verbrauch${ladekosten ? ` · Laden ≈ ${fmt.eur(ladekosten)}` : ''}</span></div>
        </div>
        ${v.hinweise.length ? `<p class="warnung">⚠ ${v.hinweise.map(esc).join('<br>⚠ ')}</p>` : ''}
        ${v.stopps.length ? `<h2 class="rt-h">${v.stopps.length === 1 ? 'Ladestopp' : v.stopps.length + ' Ladestopps'}</h2>${v.stopps.map(stoppHtml).join('')}` : ''}
        ${andere ? `<p class="unter">${name(andere)} Variante: ${fmt.zahl(andere.km)} km · ${dauer(andere.gesamt_min)} · ${fmt.zahl(andere.kwh, 1)} kWh · ${andere.stopps.length ? andere.stopps.length + ' Ladestopp(s)' : 'ohne Ladestopp'}</p>` : ''}
        <a class="btn primaer" style="display:block;text-align:center;text-decoration:none;margin-top:10px" href="${navLink(a, v)}" target="_blank" rel="noopener">In Google Maps navigieren</a>
        <button class="btn glasknopf" id="rt-gpx" style="width:100%;margin-top:8px">Genau diese Route: GPX für OsmAnd</button>
        <p class="unter">Google Maps rechnet trotz Zwischenpunkten oft eigene Wege. Exakt dieselbe Strecke: GPX-Datei in OsmAnd öffnen → „Track folgen“ (funktioniert auch mit Android Auto). Verbrauch: Reichweite ${D.laut()} (${fmt.zahl(plan.verbrauch_kwh_100km, 1)} kWh/100 km im Mittel), Höhenprofil, Tempo, +15 % Sicherheit, mind. 10 % Ankunft.</p>
      </div>`;
    anAuto(v);
    info.querySelectorAll('[data-v]').forEach(b => b.onclick = () => { ansicht = +b.dataset.v; zeige(el); });
    info.querySelector('#rt-gpx').onclick = () => gpxTeilen(v).catch(e => T.ui.toast('GPX fehlgeschlagen: ' + e.message));
    zeichneKarte();
  }

  function zeichneKarte() {
    if (!karte || !window.L) return;
    ebene.clearLayers();
    const a = T.karte.standort(), punkte = [];
    if (a) { L.circleMarker([a.lat, a.lon], { radius: 9, color: '#fff', weight: 3, fillColor: '#4c8dff', fillOpacity: 1 }).addTo(ebene).bindTooltip(esc(D.autoName())); punkte.push([a.lat, a.lon]); }
    if (ziel) { L.circleMarker([ziel.lat, ziel.lon], { radius: 9, color: '#fff', weight: 3, fillColor: '#ff375f', fillOpacity: 1 }).addTo(ebene).bindTooltip(esc(ziel.titel)); punkte.push([ziel.lat, ziel.lon]); }
    if (plan) {
      plan.varianten.forEach((v, i) => {
        if (i === ansicht) return;
        L.polyline(v.form, { color: '#8e9bb5', weight: 4, opacity: .7, dashArray: '6 8' }).addTo(ebene);
      });
      const v = plan.varianten[ansicht];
      L.polyline(v.form, { color: '#ffffff', weight: 8, opacity: .8 }).addTo(ebene);
      L.polyline(v.form, { color: '#4c8dff', weight: 5 }).addTo(ebene);
      v.form.forEach(p => punkte.push(p));
      v.stopps.forEach((s, i) => {
        const p = T.karte.preise(s.saeule, s.kwh_netz)[0];
        L.marker([s.saeule.lat, s.saeule.lon], { icon: L.divIcon({ className: '', iconSize: [26, 26], iconAnchor: [13, 13],
          html: `<div class="stopp-nr karte-nr" style="background:${T.karte.farbe(p ? p.preis : null)}">${i + 1}</div>` }) })
          .addTo(ebene).bindPopup(`<div class="lp">${stoppHtml(s, i)}</div>`, { maxWidth: 300, className: 'twingo-popup' });
      });
    }
    if (punkte.length > 1) karte.fitBounds(punkte, { padding: [24, 24] });
    else if (punkte.length) karte.setView(punkte[0], 11);
  }

  async function karteBauen(el) {
    try { await T.karte.leafletLaden(); await T.karte.tarifeLaden(); } catch (e) { el.querySelector('#rt-karte').innerHTML = `<p class="unter">${esc(e.message)}</p>`; return; }
    if (karte) { karte.remove(); karte = null; }
    karte = L.map(el.querySelector('#rt-karte'), { zoomControl: false, attributionControl: true });
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin',
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende' }).addTo(karte);
    if (T.karte.dunkel) el.querySelector('#rt-karte').classList.add('dunkel');
    ebene = L.layerGroup().addTo(karte);
    zeichneKarte();
    setTimeout(() => karte && karte.invalidateSize(), 80);
  }

  function zeichne(el) {
    if (!D.geladen) { el.innerHTML = T.ui.kopf('Route'); T.ui.laedt(el.appendChild(document.createElement('div'))); return; }
    if (el.querySelector('#rt-karte')) { if (karte) setTimeout(() => karte.invalidateSize(), 60); return; }
    const a = T.karte.standort(), { akku, rw } = akkuDaten();
    el.innerHTML = T.ui.kopf('Route', `Start: ${a ? esc(a.quelle === 'Auto' ? D.autoName() : 'Handy') + (a.name && !/^(home|not_home)$/.test(a.name) ? ' · ' + esc(a.name) : '') : 'unbekannt'} · Akku ${akku ?? '–'} % · ${rw ?? '–'} km`) + `
      <div class="glass rt-suche"><input id="rt-eingabe" class="eingabe" type="search" placeholder="Wohin? Adresse oder Ort" autocomplete="off" enterkeyhint="search">
        <div id="rt-liste" class="rt-liste">${vorschlaege(zuletzt(), 'Zuletzt')}</div></div>
      <div class="glass karte-huelle rt-karte-huelle"><div id="rt-karte"></div></div>
      <div id="rt-ergebnis"></div>`;
    const eingabe = el.querySelector('#rt-eingabe'), liste = el.querySelector('#rt-liste');
    eingabe.oninput = () => { clearTimeout(suchTimer); suchTimer = setTimeout(() => suchen(eingabe.value, liste), 350); };
    eingabe.onkeydown = e => { if (e.key === 'Enter') { clearTimeout(suchTimer); suchen(eingabe.value, liste); } };
    liste.onclick = e => {
      const b = e.target.closest('.treffer'); if (!b) return;
      ziel = { lat: +b.dataset.lat, lon: +b.dataset.lon, titel: b.dataset.titel, unter: b.dataset.unter };
      merken(ziel); eingabe.value = ziel.titel + (ziel.unter ? ', ' + ziel.unter : ''); liste.innerHTML = ''; eingabe.blur();
      planen(el);
    };
    karteBauen(el).then(() => { if (ziel && plan) zeige(el); });
  }

  T.ui.seiten.route = { zeichne };
})(window.T);

