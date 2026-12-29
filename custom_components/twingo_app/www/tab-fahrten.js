/* HA Auto – Reiter „Fahrten“: Tabelle wie in Excel mit Spaltenfiltern, Sortierung und Export */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const D = T.daten, fmt = D.fmt;
  const FI = '<svg viewBox="0 0 24 24"><path d="M3 5h18l-7 8.5V20l-4-2v-4.5z"/></svg>';

  const SPALTEN = [
    { key: 'beginn', titel: 'Datum', typ: 'datum', wert: f => f.beginn, zeige: f => `${fmt.datum(f.beginn).replace(/\.(\d{2})(\d{2})$/, '.$2')} <span class="schwach">${f.start}</span>` },
    { key: 'stop', titel: 'Ende', typ: 'text', wert: f => f.stop, zeige: f => esc(f.stop), ohneFilter: true },
    T.mama ? null : { key: 'buch', titel: 'Art', typ: 'liste', wert: f => f.buch, zeige: f => `<span class="marke" style="background:${D.FARBEN[f.buch]}">${esc(f.buch)}</span>` },
    { key: 'abfahrt', titel: 'Abfahrt', typ: 'liste', wert: f => f.abfahrt, zeige: f => esc(f.abfahrt) },
    { key: 'ziel', titel: 'Ziel', typ: 'liste', wert: f => f.ziel, zeige: f => esc(f.ziel) },
    { key: 'km_ab', titel: 'km Abfahrt', typ: 'zahl', wert: f => f.km_ab, zeige: f => fmt.zahl(f.km_ab) },
    { key: 'km_an', titel: 'km Ankunft', typ: 'zahl', wert: f => f.km_an, zeige: f => fmt.zahl(f.km_an) },
    { key: 'distanz', titel: 'Strecke', typ: 'zahl', wert: f => f.distanz, zeige: f => fmt.zahl(f.distanz, f.distanz % 1 ? 1 : 0) + ' km', summe: true, einheit: ' km' },
    { key: 'kosten', titel: 'Kosten', typ: 'eur', wert: f => f.kosten, zeige: f => `<span class="kosten">${fmt.eur(f.kosten)}</span>`, summe: true },
    { key: 'akku_prozent', titel: 'Akku', typ: 'zahl', wert: f => f.akku_prozent, zeige: f => f.akku_prozent === null ? '<span class="schwach">geschätzt</span>' : `−${fmt.zahl(f.akku_prozent)} %` },
    { key: 'kwh', titel: 'kWh', typ: 'zahl', wert: f => f.kwh, zeige: f => fmt.zahl(f.kwh, 2), summe: true, st: 2 },
    { key: 'verbrauch', titel: 'kWh/100 km', typ: 'zahl', wert: f => f.verbrauch, zeige: f => fmt.zahl(f.verbrauch, 1) },
    { key: 'temp', titel: 'Temp.', typ: 'zahl', wert: f => f.temp, zeige: f => f.temp === null ? '–' : fmt.zahl(f.temp, 1) + ' °C' },
    { key: 'notiz', titel: 'Notiz', typ: 'liste', wert: f => f.notiz, zeige: f => `<span class="schwach">${esc(f.notiz)}</span>` }
  ].filter(Boolean);
  const zahlTyp = s => s.typ === 'zahl' || s.typ === 'eur';

  const zustand = { filter: {}, sort: { key: 'beginn', ab: true } };

  function passt(f, ohne) {
    for (const [k, fl] of Object.entries(zustand.filter)) {
      if (k === ohne) continue;
      const s = SPALTEN.find(x => x.key === k), w = s.wert(f);
      if (fl.werte && !fl.werte.has(w === null || w === undefined ? '' : String(w))) return false;
      if (fl.min !== undefined && fl.min !== null && (w === null || w < fl.min)) return false;
      if (fl.max !== undefined && fl.max !== null && (w === null || w > fl.max)) return false;
      if (fl.von && (!w || w < fl.von)) return false;
      if (fl.bis && (!w || w >= fl.bis)) return false;
    }
    return true;
  }
  function gefiltert() {
    const s = SPALTEN.find(x => x.key === zustand.sort.key);
    return D.fahrten.filter(f => passt(f)).sort((a, b) => {
      let x = s.wert(a), y = s.wert(b);
      if (x === null || x === undefined) return 1; if (y === null || y === undefined) return -1;
      if (x instanceof Date) { x = +x; y = +y; }
      const r = typeof x === 'number' ? x - y : String(x).localeCompare(String(y), 'de');
      return zustand.sort.ab ? -r : r;
    });
  }

  function filterSheet(s) {
    const fl = zustand.filter[s.key] || {};
    let html = `<h3>${esc(s.titel)}</h3><p class="unter">Filter wie in Excel</p>`;
    if (s.typ === 'liste') {
      const zaehler = new Map();
      for (const f of D.fahrten) if (passt(f, s.key)) { const w = s.wert(f) || ''; zaehler.set(w, (zaehler.get(w) || 0) + 1); }
      const werte = [...zaehler.keys()].sort((a, b) => a.localeCompare(b, 'de'));
      html += `<input class="eingabe" id="f-suche" placeholder="Suchen …" autocomplete="off">
        <div class="zeile-knoepfe" style="margin-top:10px"><button class="btn glasknopf klein" id="f-alle">Alle</button><button class="btn glasknopf klein" id="f-keine">Keine</button></div>
        <div class="auswahl">${werte.map(w => `<label data-w="${esc(w.toLowerCase())}"><input type="checkbox" value="${esc(w)}" ${!fl.werte || fl.werte.has(w) ? 'checked' : ''}>
          ${s.key === 'buch' ? `<i class="punkt" style="background:${D.FARBEN[w]}"></i>` : ''}<span>${esc(w || '(leer)')}</span><em>${zaehler.get(w)}</em></label>`).join('')}</div>`;
    } else if (s.typ === 'datum') {
      const iso = d => d ? `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` : '';
      html += `<div class="chips"><button class="chip" data-schnell="monat">Dieser Monat</button><button class="chip" data-schnell="vormonat">Letzter Monat</button>
        <button class="chip" data-schnell="jahr">Dieses Jahr</button><button class="chip" data-schnell="vorjahr">Letztes Jahr</button></div>
        <div class="zwei"><label class="feld"><span>Von</span><input type="date" id="f-von" value="${iso(fl.von)}"></label>
        <label class="feld"><span>Bis einschließlich</span><input type="date" id="f-bis" value="${iso(fl.bis ? new Date(fl.bis - 864e5) : null)}"></label></div>`;
    } else {
      html += `<div class="zwei"><label class="feld"><span>Mindestens</span><input type="number" step="any" inputmode="decimal" id="f-min" value="${fl.min ?? ''}"></label>
        <label class="feld"><span>Höchstens</span><input type="number" step="any" inputmode="decimal" id="f-max" value="${fl.max ?? ''}"></label></div>`;
    }
    html += `<div class="zwei" style="margin-top:6px"><button class="btn glasknopf" id="f-weg">Filter löschen</button><button class="btn primaer" id="f-ok">Anwenden</button></div>`;
    const sh = T.ui.sheet(html);
    const q = x => sh.querySelector(x);
    if (s.typ === 'liste') {
      q('#f-suche').oninput = e => { const t = e.target.value.toLowerCase(); sh.querySelectorAll('.auswahl label').forEach(l => { l.hidden = !l.dataset.w.includes(t); }); };
      q('#f-alle').onclick = () => sh.querySelectorAll('.auswahl label:not([hidden]) input').forEach(i => { i.checked = true; });
      q('#f-keine').onclick = () => sh.querySelectorAll('.auswahl label:not([hidden]) input').forEach(i => { i.checked = false; });
    }
    sh.querySelectorAll('[data-schnell]').forEach(b => b.onclick = () => {
      const j = new Date(), a = b.dataset.schnell; let v, bis;
      if (a === 'monat') { v = new Date(j.getFullYear(), j.getMonth(), 1); bis = new Date(j.getFullYear(), j.getMonth() + 1, 1); }
      if (a === 'vormonat') { v = new Date(j.getFullYear(), j.getMonth() - 1, 1); bis = new Date(j.getFullYear(), j.getMonth(), 1); }
      if (a === 'jahr') { v = new Date(j.getFullYear(), 0, 1); bis = new Date(j.getFullYear() + 1, 0, 1); }
      if (a === 'vorjahr') { v = new Date(j.getFullYear() - 1, 0, 1); bis = new Date(j.getFullYear(), 0, 1); }
      zustand.filter[s.key] = { von: v, bis }; T.ui.zu(); zeichne();
    });
    q('#f-weg').onclick = () => { delete zustand.filter[s.key]; T.ui.zu(); zeichne(); };
    q('#f-ok').onclick = () => {
      if (s.typ === 'liste') {
        const alle = [...sh.querySelectorAll('.auswahl input')], an = alle.filter(i => i.checked).map(i => i.value);
        if (an.length === alle.length) delete zustand.filter[s.key]; else zustand.filter[s.key] = { werte: new Set(an) };
      } else if (s.typ === 'datum') {
        const v = q('#f-von').value, b = q('#f-bis').value;
        const p = t => { const [y, m, d] = t.split('-').map(Number); return new Date(y, m - 1, d); };
        if (!v && !b) delete zustand.filter[s.key];
        else zustand.filter[s.key] = { von: v ? p(v) : null, bis: b ? new Date(p(b).getTime() + 864e5) : null };
      } else {
        const mi = q('#f-min').value, ma = q('#f-max').value;
        if (mi === '' && ma === '') delete zustand.filter[s.key];
        else zustand.filter[s.key] = { min: mi === '' ? null : parseFloat(mi), max: ma === '' ? null : parseFloat(ma) };
      }
      T.ui.zu(); zeichne();
    };
  }

  /* Gefahrene Strecke der Fahrt (aufgezeichnet oder aus dem HA-Verlauf) als Karte + GPX */
  async function strecke(sh, f) {
    const box = sh.querySelector('#f-strecke'), info = sh.querySelector('#f-strecke-info'), knopf = sh.querySelector('#f-gpx');
    let d;
    try {
      d = await T.ha.api(`/api/twingo_app/strecke?key=${encodeURIComponent(f.key)}&ende=${encodeURIComponent(f.stop || '')}`);
    } catch (e) { box.remove(); info.textContent = 'Strecke nicht abrufbar: ' + e.message; knopf.remove(); return; }
    const p = (d && d.punkte) || [];
    if (p.length < 2) { box.remove(); info.textContent = (d && d.hinweis) || 'Keine Strecke gespeichert.'; knopf.remove(); return; }
    info.textContent = `${fmt.zahl(d.km, 1)} km per GPS · ${p.length} Punkte · ${d.quelle || ''}`;
    try { await T.karte.leafletLaden(); } catch (e) { box.innerHTML = `<p class="unter">${esc(e.message)}</p>`; }
    if (window.L && box.isConnected) {
      box.innerHTML = '';
      const k = L.map(box, { zoomControl: false, attributionControl: true });
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin',
        attribution: '© OpenStreetMap' }).addTo(k);
      const linie = L.polyline(p.map(x => [x[0], x[1]]), { color: '#1f6feb', weight: 5, opacity: .9 }).addTo(k);
      L.circleMarker([p[0][0], p[0][1]], { radius: 7, color: '#fff', weight: 2, fillColor: '#2bb673', fillOpacity: 1 }).bindTooltip('Start').addTo(k);
      const z = p[p.length - 1];
      L.circleMarker([z[0], z[1]], { radius: 7, color: '#fff', weight: 2, fillColor: '#e5484d', fillOpacity: 1 }).bindTooltip('Ziel').addTo(k);
      k.fitBounds(linie.getBounds(), { padding: [18, 18] });
      setTimeout(() => k.invalidateSize(), 250);
    }
    knopf.disabled = false;
    knopf.onclick = async () => {
      const zeit = t => new Date(t * 1000).toISOString();
      const name = `Fahrt ${f.datum} ${f.start} ${fmt.stadt(f.von)} → ${fmt.stadt(f.nach)}`;
      const gpx = `<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="HA Auto" xmlns="http://www.topografix.com/GPX/1/1">
<metadata><name>${esc(name)}</name></metadata>
<trk><name>${esc(name)}</name><trkseg>
${p.map(x => `<trkpt lat="${x[0]}" lon="${x[1]}"><time>${zeit(x[2])}</time></trkpt>`).join('\n')}
</trkseg></trk>
</gpx>`;
      const datei = `HA-Auto_Fahrt_${f.datum.split('.').reverse().join('-')}_${f.start.replace(':', '-')}.gpx`;
      const r = await T.export.ausgeben(new Blob([gpx], { type: 'application/gpx+xml' }), datei, 'application/gpx+xml');
      if (r === 'gespeichert') T.ui.toast('GPX gespeichert');
    };
  }

  function detail(f) {
    const zeilen = [['Datum', `${f.datum}, ${f.start}–${f.stop} Uhr`], ['Abfahrt', esc(f.von)], ['Ziel', esc(f.nach)],
      ['Kilometerstand', `${fmt.zahl(f.km_ab)} → ${fmt.zahl(f.km_an)}`], ['Strecke', fmt.zahl(f.distanz, 1) + ' km'],
      ['Kosten', `<b class="kosten">${fmt.eur(f.kosten)}</b>`],
      ['Akku', f.akku_prozent === null ? 'nicht gemessen (Kosten geschätzt)' : `${fmt.zahl(f.akku.von)} % → ${fmt.zahl(f.akku.bis)} % · ${fmt.zahl(f.kwh, 2)} kWh aus dem Netz`],
      ['Verbrauch', f.verbrauch === null ? '–' : fmt.zahl(f.verbrauch, 1) + ' kWh/100 km'], ['Temperatur', f.temp === null ? '–' : fmt.zahl(f.temp, 1) + ' °C']];
    const ueber = t => `<h2 style="font-size:13px;color:var(--text2);text-transform:uppercase;letter-spacing:.06em;margin:16px 0 8px">${t}</h2>`;
    const sh = T.ui.sheet(`<h3>Fahrt ${f.datum}</h3><p class="unter">${esc(fmt.stadt(f.von))} → ${esc(fmt.stadt(f.nach))}</p>
      ${T.mama ? '' : `${ueber('Art der Fahrt')}
      <div class="chips" style="flex-wrap:wrap">${Object.values(D.BUECHER).map(b => `<button class="chip${b === f.buch ? ' aktiv' : ''}" data-buch="${b}"${b === f.buch ? ` style="background:${D.FARBEN[b]}"` : ''}><i class="punkt" style="background:${D.FARBEN[b]}"></i>${esc(D.LANG[b])}</button>`).join('')}</div>
      <p class="unter" style="margin-top:4px">Antippen verschiebt die Fahrt in das andere Fahrtenbuch. Beim Verschieben nach „Dienst“ wird keine Mail an die Dienstadresse geschickt.</p>`}
      ${ueber('Notiz')}
      <textarea id="f-notiz" class="eingabe" rows="3" maxlength="200" placeholder="z. B. Einkauf, Besuch …" style="width:100%;box-sizing:border-box;font:inherit;resize:vertical">${esc(f.notiz || '')}</textarea>
      <button class="btn primaer" id="f-notiz-ok" style="margin-top:8px" disabled>Notiz speichern</button>
      ${ueber('Details')}
      <table class="detail">${zeilen.map(z => `<tr><td>${z[0]}</td><td>${z[1]}</td></tr>`).join('')}</table>
      <p class="unter">Kilometerstände sind nicht änderbar, weil sonst die angrenzenden Fahrten mit angepasst werden müssten.</p>
      ${T.mama ? '' : `${ueber('Gefahrene Strecke')}
      <div id="f-strecke" class="strecke-karte"><div class="laden-spinner"></div></div>
      <p class="unter" id="f-strecke-info"></p>
      <button class="btn glasknopf" id="f-gpx" style="width:100%" disabled>GPX exportieren</button>`}`);
    if (!T.mama) strecke(sh, f);
    const warten = text => { sh.innerHTML = `<div class="griff"></div><div class="laden-spinner"></div><p class="unter" style="text-align:center">${text}</p>`; };
    sh.querySelectorAll('[data-buch]').forEach(b => b.onclick = async () => {
      if (b.dataset.buch === f.buch) return;
      warten('Wird umgebucht …');
      try {
        await T.ha.dienst('input_text', 'set_value', { entity_id: 'input_text.fahrtenbuch_umbuchen', value: `${f.key}-${f.stop}|${f.buch}|${b.dataset.buch}` });
        await new Promise(r => setTimeout(r, 2500));
        await T.start.aktualisieren();
        T.ui.zu(); T.ui.toast(`Fahrt nach „${D.LANG[b.dataset.buch]}“ verschoben`);
      } catch (e) { T.ui.zu(); T.ui.toast('Umbuchen fehlgeschlagen: ' + e.message); }
    });
    const feld = sh.querySelector('#f-notiz'), ok = sh.querySelector('#f-notiz-ok');
    feld.oninput = () => { ok.disabled = feld.value.trim() === (f.notiz || '').trim(); };
    ok.onclick = async () => {
      const text = feld.value.replace(/[;|\n\r]+/g, ', ').replace(/\s+/g, ' ').trim().slice(0, 200);
      warten('Notiz wird gespeichert …');
      try {
        await T.ha.dienst('input_text', 'set_value', { entity_id: 'input_text.fahrtenbuch_notiz', value: `${f.key}|${f.buch}|${text}`.slice(0, 255) });
        await new Promise(r => setTimeout(r, 2500));
        await T.start.aktualisieren();
        T.ui.zu(); T.ui.toast(text ? 'Notiz gespeichert' : 'Notiz gelöscht');
      } catch (e) { T.ui.zu(); T.ui.toast('Speichern fehlgeschlagen: ' + e.message); }
    };
  }

  function exportieren(format) {
    const liste = gefiltert();
    const sp = [{ titel: 'Datum', typ: 'datum', breite: 17 }, { titel: 'Ende', typ: 'text', breite: 7 }, { titel: 'Fahrtenbuch', typ: 'text', breite: 20 },
      { titel: 'Abfahrt', typ: 'text', breite: 44 }, { titel: 'Ziel', typ: 'text', breite: 44 }, { titel: 'Kilometerstand Abfahrt', typ: 'zahl', breite: 12 },
      { titel: 'Kilometerstand Ankunft', typ: 'zahl', breite: 12 }, { titel: 'Distanz km', typ: 'zahl', breite: 10 }, { titel: 'Kosten €', typ: 'eur', breite: 11 },
      { titel: 'Akku Beginn %', typ: 'zahl', breite: 9 }, { titel: 'Akku Ende %', typ: 'zahl', breite: 9 }, { titel: 'kWh (Netz)', typ: 'zahl', breite: 10 },
      { titel: 'Verbrauch kWh/100 km', typ: 'zahl', breite: 11 }, { titel: 'Temperatur °C', typ: 'zahl', breite: 10 }, { titel: 'Notiz', typ: 'text', breite: 40 }];
    const r = x => x === null || x === undefined ? null : Math.round(x * 100) / 100;
    const zeilen = liste.map(f => [f.beginn, f.stop, D.LANG[f.buch], f.von, f.nach, f.km_ab, f.km_an, f.distanz, f.kosten,
      f.akku ? f.akku.von : null, f.akku ? f.akku.bis : null, r(f.kwh), r(f.verbrauch), f.temp, f.notiz]);
    const summe = { 7: r(liste.reduce((s, f) => s + (f.distanz || 0), 0)), 8: r(liste.reduce((s, f) => s + (f.kosten || 0), 0)), 11: r(liste.reduce((s, f) => s + (f.kwh || 0), 0)) };
    const blaetter = [{ name: 'Fahrten', spalten: sp, zeilen, summe }];
    if (format !== 'csv' && !T.mama) {
      for (const b of Object.values(D.BUECHER)) {
        const t = zeilen.filter(z => z[2] === D.LANG[b]);
        if (t.length) blaetter.push({ name: D.LANG[b], spalten: sp, zeilen: t, summe: { 7: r(t.reduce((s, z) => s + (z[7] || 0), 0)), 8: r(t.reduce((s, z) => s + (z[8] || 0), 0)) } });
      }
    }
    return T.export.datei(format, blaetter, 'HA-Auto_Fahrten');
  }

  let ziel;
  function zeichne(el) {
    if (el) ziel = el;
    el = ziel;
    if (!el) return;
    if (!D.geladen) { el.innerHTML = T.ui.kopf('Fahrten'); T.ui.laedt(el.appendChild(document.createElement('div'))); return; }
    const liste = gefiltert();
    const aktiveArten = zustand.filter.buch && zustand.filter.buch.werte;
    const summe = { km: 0, kosten: 0, kwh: 0 };
    for (const f of liste) { summe.km += f.distanz || 0; summe.kosten += f.kosten || 0; summe.kwh += f.kwh || 0; }
    const nFilter = Object.keys(zustand.filter).length;
    el.innerHTML = T.ui.kopf('Fahrten', `${liste.length} von ${D.fahrten.length} Fahrten · ${fmt.zahl(summe.km)} km · ${fmt.eur(summe.kosten)}`) + `
      <div class="chips">${T.mama ? '' : Object.values(D.BUECHER).map(b => {
        const an = aktiveArten && aktiveArten.has(b);
        return `<button class="chip ${an ? 'aktiv' : ''}" data-art="${b}" style="${an ? 'background:' + D.FARBEN[b] : ''}"><i class="punkt" style="background:${an ? '#fff' : D.FARBEN[b]}"></i>${b}</button>`;
      }).join('')}
      ${nFilter ? `<button class="chip" data-reset style="color:var(--rot)">✕ ${nFilter} Filter</button>` : ''}
      <button class="chip" data-export style="margin-left:auto">⇩ Export</button></div>
      <div class="glass tabelle-huelle"><table class="tab"><thead><tr>${SPALTEN.map(s => `<th class="${zahlTyp(s) ? 'zahl' : ''} ${zustand.filter[s.key] ? 'gefiltert' : ''}" data-sort="${s.key}">${s.titel}${zustand.sort.key === s.key ? `<span class="sort">${zustand.sort.ab ? '↓' : '↑'}</span>` : ''}${s.ohneFilter ? '' : `<span class="fi" data-filter="${s.key}">${FI}</span>`}</th>`).join('')}</tr></thead>
      <tbody>${liste.length ? liste.map((f, i) => `<tr data-i="${i}">${SPALTEN.map(s => `<td class="${zahlTyp(s) ? 'zahl' : ''}">${s.zeige(f)}</td>`).join('')}</tr>`).join('')
        : `<tr><td colspan="${SPALTEN.length}" class="leer" style="position:static">Keine Fahrten für diese Filter.</td></tr>`}</tbody>
      <tfoot><tr>${SPALTEN.map((s, i) => `<td class="${zahlTyp(s) ? 'zahl' : ''}">${i === 0 ? 'Summe' : s.key === 'distanz' ? fmt.zahl(summe.km, 1) + ' km' : s.key === 'kosten' ? `<span class="kosten">${fmt.eur(summe.kosten)}</span>` : s.key === 'kwh' ? fmt.zahl(summe.kwh, 1) : ''}</td>`).join('')}</tr></tfoot>
      </table></div>`;
    el.querySelectorAll('[data-art]').forEach(b => b.onclick = () => {
      const a = b.dataset.art, w = zustand.filter.buch && zustand.filter.buch.werte ? new Set(zustand.filter.buch.werte) : new Set();
      if (w.has(a)) w.delete(a); else w.add(a);
      if (!w.size) delete zustand.filter.buch; else zustand.filter.buch = { werte: w };
      zeichne();
    });
    const r = el.querySelector('[data-reset]'); if (r) r.onclick = () => { zustand.filter = {}; zeichne(); };
    el.querySelector('[data-export]').onclick = () => T.ui.exportMenue('Fahrten exportieren', exportieren);
    el.querySelectorAll('th').forEach(th => th.onclick = e => {
      const fi = e.target.closest('[data-filter]');
      if (fi) { filterSheet(SPALTEN.find(s => s.key === fi.dataset.filter)); return; }
      const k = th.dataset.sort;
      zustand.sort = { key: k, ab: zustand.sort.key === k ? !zustand.sort.ab : true };
      zeichne();
    });
    el.querySelectorAll('tbody tr[data-i]').forEach(tr => tr.onclick = () => detail(liste[+tr.dataset.i]));
  }

  T.ui.seiten.fahrten = { zeichne };
})(window.T);

