/* HA Auto – Reiter „Verbrauch“: Kennzahlen und Kosten nach Jahr, Monat, Woche, Tag und Fahrtart */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const D = T.daten, fmt = D.fmt;
  const zustand = { art: 'monat', bezug: new Date(), wert: 'kosten' };

  function kennzahlen() {
    const v = D.attr('sensor.ha_auto_verbrauch'), mix = D.attr('sensor.ha_auto_strompreis_mix'), lv = D.attr('sensor.ha_auto_ladevorgaenge');
    const pz = D.num('input_number.strompreis_zuhause'), ps = (lv.preis_gelernt && lv.preis_gelernt['Ladesäule']) || D.num('input_number.strompreis_ladesaule');
    const anteil = mix.anteil_kwh_prozent || {};
    const anteilText = Object.entries(anteil).map(([k, w]) => `${fmt.zahl(w)} % ${k}`).join(' · ') || 'noch keine Ladungen';
    const k = [
      ['Ø Verbrauch', fmt.zahl(D.num('sensor.ha_auto_verbrauch'), 1), 'kWh/100 km', `${fmt.zahl(v.km_gemessen)} km aus ${v.quelle === 'Fahrten' ? 'den Fahrten' : 'den Ladungen'} · aus dem Netz${v.standverlust_kwh ? ` · dazu ${fmt.zahl(v.standverlust_kwh, 1)} kWh Standverluste` : ''}`],
      ['Kosten je 100 km', fmt.zahl(D.num('sensor.ha_auto_kosten_pro_100km'), 2), '€', (D.attr('sensor.twingo_kosten_pro_100km').bisher_je_100km ? `zu erwarten: Ø-Verbrauch × aktueller Mix · bisheriger Ø ${fmt.zahl(D.attr('sensor.twingo_kosten_pro_100km').bisher_je_100km, 2)} € je 100 km` : 'zu erwarten: Ø-Verbrauch × aktueller Mix')],
      ['Strompreis-Mix', fmt.zahl(D.num('sensor.ha_auto_strompreis_mix'), 3), '€/kWh', anteilText],
      ['Preis Zuhause', fmt.zahl(pz, 4), '€/kWh', ''],
      ['Ø Preis Ladesäule', fmt.zahl(ps, 3), '€/kWh', 'aus Rechnungen gelernt'],
      ['kWh je Akku-%', fmt.zahl(lv.kwh_pro_prozent, 3), 'kWh', lv.kwh_pro_prozent_temp !== undefined && lv.kwh_pro_prozent_temp !== null ? `bei ${fmt.zahl(lv.kwh_pro_prozent_temp, 0)} °C` : '']
    ];
    return `<div class="kacheln">${k.map(x => `<div class="glass kachel"><div class="t">${x[0]}</div><div class="w">${x[1]}<small>${x[2]}</small></div><div class="z">${esc(x[3])}</div></div>`).join('')}</div>`;
  }

  function tabellen() {
    const v = D.attr('sensor.ha_auto_verbrauch'), lv = D.attr('sensor.ha_auto_ladevorgaenge');
    const t = v.nach_temperatur || {}, tkm = v.km_nach_temperatur || {}, j = v.nach_jahreszeit || {}, jkm = v.km_nach_jahreszeit || {};
    const f = lv.kwh_pro_prozent_nach_temperatur || {}, fn = lv.rechnungen_nach_temperatur || {};
    const zeile = (a, b) => `<tr><td>${esc(a)}</td><td>${b}</td></tr>`;
    return `<div class="glass karte"><h2>Verbrauch nach Temperatur</h2><table class="tabelle-klein">
        ${Object.keys(t).length ? Object.keys(t).map(k => zeile(k, `${fmt.zahl(t[k], 1)} kWh/100 km <span class="schwach">(${fmt.zahl(tkm[k])} km)</span>`)).join('') : zeile('Noch keine Messungen', '')}</table></div>
      <div class="glass karte"><h2>Verbrauch nach Jahreszeit</h2><table class="tabelle-klein">
        ${Object.keys(j).length ? Object.keys(j).map(k => zeile(k, `${fmt.zahl(j[k], 1)} kWh/100 km <span class="schwach">(${fmt.zahl(jkm[k])} km)</span>`)).join('') : zeile('Noch keine Messungen', '')}</table></div>
      <div class="glass karte"><h2>kWh je Akku-% nach Temperatur beim Laden</h2><table class="tabelle-klein">
        ${Object.keys(f).length ? Object.keys(f).map(k => zeile(k, `${fmt.zahl(f[k], 3)} kWh <span class="schwach">(${fn[k] || 0} Rechnung${fn[k] === 1 ? '' : 'en'})</span>`)).join('') : zeile('Noch keine Rechnungen', '')}</table></div>`;
  }

  function kosten() {
    const z = D.zeitraum(zustand.art, zustand.bezug);
    const a = D.auswerten(z.von, z.bis);
    const stufen = D.stufen(zustand.art, z.von, z.bis).map(s => {
      const x = D.auswerten(s.von, s.bis);
      return Object.assign(s, { w: zustand.wert === 'kosten' ? x.kosten : zustand.wert === 'km' ? x.km : x.ladekosten });
    });
    const max = Math.max(...stufen.map(s => s.w), 0.0001);
    const arten = Object.entries(a.nachArt).filter(([, w]) => w.anzahl);
    const maxArt = Math.max(...arten.map(([, w]) => w.kosten), 0.0001);
    const einheit = w => zustand.wert === 'km' ? fmt.zahl(w) + ' km' : fmt.eur(w);
    return `<div class="glass karte">
      <h2>Kosten</h2>
      <div class="segmente" id="v-art">${[['jahr', 'Jahr'], ['monat', 'Monat'], ['woche', 'Woche'], ['tag', 'Tag']].map(([k, n]) => `<button data-art="${k}" class="${zustand.art === k ? 'aktiv' : ''}">${n}</button>`).join('')}</div>
      <div class="periode"><button class="rund" data-schritt="-1" aria-label="zurück">‹</button><div class="titel">${esc(z.titel)}</div><button class="rund" data-schritt="1" aria-label="vor">›</button></div>
      <div class="kacheln" style="margin-top:12px">
        <div class="glass kachel"><div class="t">Fahrtkosten</div><div class="w">${fmt.eur(a.kosten)}</div><div class="z">${a.fahrten.length} Fahrten</div></div>
        <div class="glass kachel"><div class="t">Strecke</div><div class="w">${fmt.zahl(a.km)}<small>km</small></div><div class="z">${a.km ? fmt.eur(a.kosten / a.km * 100) + ' je 100 km' : '–'}</div></div>
        <div class="glass kachel"><div class="t">Ladekosten</div><div class="w">${fmt.eur(a.ladekosten)}</div><div class="z">${a.ladungen.length} Ladungen · ${fmt.zahl(a.ladekwh, 1)} kWh</div></div>
        <div class="glass kachel"><div class="t">Energie Fahrten</div><div class="w">${fmt.zahl(a.kwh, 1)}<small>kWh</small></div><div class="z">${a.km && a.kwh ? fmt.zahl(a.kwh / a.km * 100, 1) + ' kWh/100 km' : 'gemessen per Akku-%'}</div></div>
      </div>
      ${zustand.art !== 'tag' || a.fahrten.length ? `
      <div class="segmente" id="v-wert" style="margin-top:4px">${[['kosten', 'Fahrtkosten'], ['laden', 'Ladekosten'], ['km', 'Kilometer']].map(([k, n]) => `<button data-wert="${k}" class="${zustand.wert === k ? 'aktiv' : ''}">${n}</button>`).join('')}</div>
      <div class="balken">${stufen.map(s => `<div class="s ${s.w ? '' : 'aus'}" title="${esc(einheit(s.w))}"><i style="height:${Math.max(1.5, s.w / max * 100)}%"></i><span>${esc(s.name)}</span></div>`).join('')}</div>` : ''}
    </div>
    <div class="glass karte"><h2>Kosten nach Fahrtart</h2>
      ${arten.length ? arten.map(([art, w]) => `<div class="art-zeile"><span><i class="punkt" style="background:${D.FARBEN[art]}"></i> ${esc(art)}</span>
        <div class="spur"><i style="width:${w.kosten / maxArt * 100}%;background:${D.FARBEN[art]};box-shadow:0 0 10px ${D.FARBEN[art]}"></i></div>
        <b>${fmt.eur(w.kosten)}</b></div><div class="schwach" style="font-size:12.5px;margin:-6px 0 8px 120px">${w.anzahl} Fahrt${w.anzahl === 1 ? '' : 'en'} · ${fmt.zahl(w.km)} km</div>`).join('')
        : '<div class="leer">Keine Fahrten in diesem Zeitraum.</div>'}
    </div>
    ${zustand.art === 'tag' && a.fahrten.length ? `<div class="glass karte"><h2>Fahrten am ${fmt.datum(z.von)}</h2><table class="tabelle-klein">${a.fahrten.map(f =>
      `<tr><td><span class="marke" style="background:${D.FARBEN[f.buch]}">${esc(f.buch)}</span> ${f.start} ${esc(fmt.stadt(f.von))} → ${esc(fmt.stadt(f.nach))}</td><td>${fmt.eur(f.kosten)}</td></tr>`).join('')}</table></div>` : ''}`;
  }

  function zeichne(el) {
    if (!D.geladen) { el.innerHTML = T.ui.kopf('Verbrauch'); T.ui.laedt(el.appendChild(document.createElement('div'))); return; }
    el.innerHTML = T.ui.kopf('Verbrauch', 'Kennzahlen aus Home Assistant') + kennzahlen() + kosten() + tabellen();
    el.querySelectorAll('[data-art]').forEach(b => b.onclick = () => { zustand.art = b.dataset.art; zeichne(el); });
    el.querySelectorAll('[data-wert]').forEach(b => b.onclick = () => { zustand.wert = b.dataset.wert; zeichne(el); });
    el.querySelectorAll('[data-schritt]').forEach(b => b.onclick = () => { zustand.bezug = D.verschieben(zustand.art, zustand.bezug, +b.dataset.schritt); zeichne(el); });
  }

  T.ui.seiten.verbrauch = { zeichne };
})(window.T);
