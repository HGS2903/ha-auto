/* HA Auto – Reiter „Laden“: Ladevorgänge mit Kosten und kWh, Eingabe der tatsächlichen Werte */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const D = T.daten, fmt = D.fmt;
  const ART_FARBE = { 'Zuhause': '#30d158', 'Ladesäule': '#4c8dff' };
  let filterArt = null;

  function bearbeiten(l) {
    const sh = T.ui.sheet(`<h3>Ladung ${l.datum}, ${l.start} Uhr</h3>
      <p class="unter">${esc(l.ort || '–')} · ${esc(l.art || '')} · Akku ${fmt.zahl(l.von)} → ${fmt.zahl(l.bis)} %</p>
      <table class="detail">
        <tr><td>Dauer</td><td>${l.start}–${l.stop} Uhr</td></tr>
        <tr><td>Kilometerstand</td><td>${fmt.zahl(l.km)}</td></tr>
        <tr><td>Geladen (Akku, geschätzt)</td><td>${fmt.zahl(l.kwh_akku, 2)} kWh</td></tr>
        <tr><td>Preis</td><td>${l.preis === null ? '–' : fmt.zahl(l.preis, 3) + ' €/kWh'}</td></tr>
        <tr><td>Seit letzter Ladung</td><td>${l.km_seit === null ? '–' : fmt.zahl(l.km_seit) + ' km · ' + fmt.zahl(l.verbrauch, 1) + ' kWh/100 km'}</td></tr>
        <tr><td>Temperatur beim Laden</td><td>${l.temp_laden === null ? '–' : fmt.zahl(l.temp_laden, 1) + ' °C'}</td></tr>
      </table>
      <p class="unter">Werte laut Rechnung bzw. Ladesäule eintragen. Home Assistant lernt daraus Durchschnittspreis, Mischpreis und kWh je Akku-% und rechnet alle Fahrtkosten neu.</p>
      <div class="zwei">
        <label class="feld"><span>Geladene kWh ${l.kwh_echt ? '✓' : '(geschätzt)'}</span><input id="e-kwh" type="number" step="0.0001" min="0" inputmode="decimal" value="${l.kwh ?? ''}"></label>
        <label class="feld"><span>Kosten € ${l.kosten_echt ? '✓' : '(geschätzt)'}</span><input id="e-kosten" type="number" step="0.01" min="0" inputmode="decimal" value="${l.kosten ?? ''}"></label>
      </div>
      <p class="fehler" id="e-fehler" hidden></p>
      <div class="zwei"><button class="btn glasknopf" data-aktion="zu">Abbrechen</button><button class="btn primaer" id="e-ok">Übernehmen</button></div>`);
    const q = s => sh.querySelector(s);
    q('#e-ok').onclick = async () => {
      const kwh = parseFloat(String(q('#e-kwh').value).replace(',', '.')), kosten = parseFloat(String(q('#e-kosten').value).replace(',', '.'));
      const kwhNeu = !isNaN(kwh) && kwh > 0 && Math.abs(kwh - (l.kwh || 0)) > 0.00005;
      const kostenNeu = !isNaN(kosten) && kosten > 0 && Math.abs(kosten - (l.kosten || 0)) > 0.004;
      if (!kwhNeu && !kostenNeu) { T.ui.zu(); return; }
      q('#e-ok').disabled = true; q('#e-ok').textContent = 'Wird übernommen …';
      try {
        if (kwhNeu) {
          await T.ha.dienst('input_text', 'set_value', { entity_id: 'input_text.ladekostenkorrektur_ladung', value: l.key });
          await T.ha.dienst('input_number', 'set_value', { entity_id: 'input_number.lademengenkorrektur', value: kwh });
          await new Promise(r => setTimeout(r, 1800));
        }
        if (kostenNeu) {
          await T.ha.dienst('input_text', 'set_value', { entity_id: 'input_text.ladekostenkorrektur_ladung', value: l.key });
          await T.ha.dienst('input_number', 'set_value', { entity_id: 'input_number.ladung_kosten_korrektur', value: kosten });
          await new Promise(r => setTimeout(r, 1800));
        }
        await T.start.aktualisieren();
        T.ui.zu(); T.ui.toast('Übernommen – Preise und Fahrtkosten neu berechnet');
      } catch (e) {
        const f = q('#e-fehler'); f.hidden = false; f.textContent = 'Fehler: ' + e.message;
        q('#e-ok').disabled = false; q('#e-ok').textContent = 'Übernehmen';
      }
    };
  }

  function exportieren(format) {
    const liste = D.ladungen.filter(l => !filterArt || l.art === filterArt);
    const sp = [{ titel: 'Beginn', typ: 'datum', breite: 17 }, { titel: 'Ende', typ: 'text', breite: 7 }, { titel: 'Ort', typ: 'text', breite: 24 },
      { titel: 'Art', typ: 'text', breite: 11 }, { titel: 'Kilometerstand', typ: 'zahl', breite: 12 }, { titel: 'Akku Beginn %', typ: 'zahl', breite: 9 },
      { titel: 'Akku Ende %', typ: 'zahl', breite: 9 }, { titel: 'kWh (Netz)', typ: 'zahl', breite: 10 }, { titel: 'kWh-Quelle', typ: 'text', breite: 11 },
      { titel: 'Preis €/kWh', typ: 'zahl', breite: 10 }, { titel: 'Kosten €', typ: 'eur', breite: 10 }, { titel: 'Kostenquelle', typ: 'text', breite: 11 },
      { titel: 'km seit letzter Ladung', typ: 'zahl', breite: 11 }, { titel: 'Verbrauch kWh/100 km', typ: 'zahl', breite: 11 }, { titel: 'Temperatur beim Laden °C', typ: 'zahl', breite: 11 }];
    const zeilen = liste.map(l => [l.beginn, l.stop, l.ort, l.art, l.km, l.von, l.bis, l.kwh, l.kwh_echt ? 'tatsächlich' : 'geschätzt', l.preis, l.kosten,
      l.kosten_echt ? 'tatsächlich' : 'geschätzt', l.km_seit, l.verbrauch, l.temp_laden]);
    const r = x => Math.round(x * 100) / 100;
    return T.export.datei(format, [{ name: 'Ladevorgänge', spalten: sp, zeilen,
      summe: { 7: r(liste.reduce((s, l) => s + (l.kwh || 0), 0)), 10: r(liste.reduce((s, l) => s + (l.kosten || 0), 0)) } }], 'HA-Auto_Ladevorgaenge');
  }

  function zeichne(el) {
    if (!D.geladen) { el.innerHTML = T.ui.kopf('Laden'); T.ui.laedt(el.appendChild(document.createElement('div'))); return; }
    const jetzt = new Date();
    const monat = D.ladungen.filter(l => l.beginn.getMonth() === jetzt.getMonth() && l.beginn.getFullYear() === jetzt.getFullYear());
    const liste = D.ladungen.filter(l => !filterArt || l.art === filterArt);
    const laeuft = D.wert(D.e('laedt')) === 'on';
    const arten = [...new Set(D.ladungen.map(l => l.art).filter(Boolean))];
    el.innerHTML = T.ui.kopf('Laden', `${D.ladungen.length} Ladevorgänge${laeuft ? ' · <span class="echt">⚡ lädt gerade</span>' : ''}`) + `
      <div class="kacheln">
        <div class="glass kachel"><div class="t">Kosten ${jetzt.toLocaleDateString('de-DE', { month: 'long' })}</div><div class="w">${fmt.eur(monat.reduce((s, l) => s + (l.kosten || 0), 0))}</div><div class="z">${monat.length} Ladungen</div></div>
        <div class="glass kachel"><div class="t">Geladen ${jetzt.toLocaleDateString('de-DE', { month: 'long' })}</div><div class="w">${fmt.zahl(monat.reduce((s, l) => s + (l.kwh || 0), 0), 1)}<small>kWh</small></div><div class="z">aus dem Netz</div></div>
      </div>
      <div class="chips"><button class="chip ${!filterArt ? 'aktiv' : ''}" data-art="" style="${!filterArt ? 'background:var(--akzent)' : ''}">Alle</button>
        ${arten.map(a => `<button class="chip ${filterArt === a ? 'aktiv' : ''}" data-art="${esc(a)}" style="${filterArt === a ? 'background:' + (ART_FARBE[a] || 'var(--akzent)') : ''}"><i class="punkt" style="background:${filterArt === a ? '#fff' : ART_FARBE[a] || '#8e9bb5'}"></i>${esc(a)}</button>`).join('')}
        <button class="chip" data-export style="margin-left:auto">⇩ Export</button></div>
      <div class="liste">${liste.length ? liste.map((l, i) => `
        <div class="glass ladung" data-i="${i}">
          <div class="oben"><div><div class="datum">${fmt.tag(l.beginn)} · ${l.start}</div><div class="ort">${esc(l.ort || '–')}</div></div>
            <span class="marke" style="background:${ART_FARBE[l.art] || '#8e9bb5'}">${esc(l.art || '')}</span></div>
          <div class="akkubalken"><b style="width:${Math.max(0, Math.min(100, l.von || 0))}%"></b><i style="left:${Math.max(0, l.von || 0)}%;width:${Math.max(0, (l.bis || 0) - (l.von || 0))}%"></i></div>
          <div class="werte">
            <div>Akku<b>${fmt.zahl(l.von)} → ${fmt.zahl(l.bis)} %</b></div>
            <div>kWh <span class="${l.kwh_echt ? 'echt' : 'geschaetzt'}">${l.kwh_echt ? '✓' : '≈'}</span><b>${fmt.zahl(l.kwh, l.kwh_echt ? 2 : 1)}</b></div>
            <div>Kosten <span class="${l.kosten_echt ? 'echt' : 'geschaetzt'}">${l.kosten_echt ? '✓' : '≈'}</span><b class="kosten">${fmt.eur(l.kosten)}</b></div>
          </div>
        </div>`).join('') : '<div class="glass leer">Noch keine Ladevorgänge.</div>'}</div>
      <p class="aktualisiert">✓ = laut Rechnung · ≈ = geschätzt · antippen zum Eintragen</p>`;
    el.querySelectorAll('[data-art]').forEach(b => b.onclick = () => { filterArt = b.dataset.art || null; zeichne(el); });
    el.querySelector('[data-export]').onclick = () => T.ui.exportMenue('Ladevorgänge exportieren', exportieren);
    el.querySelectorAll('.ladung').forEach(k => k.onclick = () => bearbeiten(liste[+k.dataset.i]));
  }

  T.ui.seiten.laden = { zeichne };
})(window.T);

