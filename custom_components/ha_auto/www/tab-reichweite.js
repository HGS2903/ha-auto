/* HA Auto – Reiter „Reichweite“: Karte mit Reichweite um den Standort und Typ-2-Ladesäulen mit Preisen */
'use strict';
(function (T) {
  const { esc } = T.ui;
  const D = T.daten, fmt = D.fmt;
  const UMWEG = 1.3;      // nur für die vorläufige Anzeige: Straßen ≈ 30 % länger als die Luftlinie
  const TOLERANZ = 0.15;  // Sicherheitsreserve: lieber zu klein als mit leerem Akku stehen bleiben
  let flaecheCache = null, flaecheSchluessel = '';

  /* Fläche nach echten Straßen und Höhenmetern (rechnet HA, ca. 30–60 s beim ersten Mal) */
  async function reichweiteHolen(auto, akku, rw, info) {
    const schluessel = `${auto.lat.toFixed(3)},${auto.lon.toFixed(3)},${Math.round(akku)},${Math.round(rw)}`;
    if (flaecheCache && flaecheSchluessel === schluessel) return flaecheCache;
    const url = `/api/ha_auto/reichweite?lat=${auto.lat}&lon=${auto.lon}&akku=${akku}&rw=${rw}&tol=${TOLERANZ}`;
    for (let i = 0; i < 40; i++) {
      const d = await T.ha.api(url);
      if (d.polygon) { flaecheCache = d; flaecheSchluessel = schluessel; return d; }
      if (d.fehler) { info.innerHTML = `Reichweite nach Straßen nicht berechenbar (${esc(d.fehler)}) – gestrichelt: Schätzung`; return null; }
      if (i === 0) {
        info.innerHTML = '<b>Reichweite wird berechnet</b> – je Richtung wird die sparsamste von mehreren Routen gesucht (Straßen, Höhenmeter, Tempo) – dauert beim ersten Mal 3–4 Minuten …';
        nachtragen(auto, akku, rw, info); return null;
      }
      await new Promise(r => setTimeout(r, 5000));
    }
    return null;
  }
  let wartet = false;
  async function nachtragen(auto, akku, rw, info) {
    if (wartet) return; wartet = true;
    try {
      const url = `/api/ha_auto/reichweite?lat=${auto.lat}&lon=${auto.lon}&akku=${akku}&rw=${rw}&tol=${TOLERANZ}`;
      for (let i = 0; i < 100; i++) {
        await new Promise(r => setTimeout(r, 5000));
        const d = await T.ha.api(url);
        if (d.polygon || d.fehler) {
          for (let k = 0; k < 120 && laeuft; k++) await new Promise(r => setTimeout(r, 500));
          const el = document.querySelector('#s-reichweite'); if (el) aufbauen(el); return;
        }
      }
    } finally { wartet = false; }
  }
  const LEAFLET = 'https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/';
  let karte = null, ebenen = null, tarife = null, ladeDaten = null, ladeSchluessel = '', laeuft = false;
  let nurBestaetigt = false;

  function leafletLaden() {
    if (window.L) return Promise.resolve();
    return new Promise((ok, fehler) => {
      const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = LEAFLET + 'leaflet.css'; document.head.appendChild(css);
      const js = document.createElement('script'); js.src = LEAFLET + 'leaflet.js'; js.onload = ok; js.onerror = () => fehler(new Error('Kartenbibliothek nicht ladbar'));
      document.head.appendChild(js);
    });
  }
  async function tarifeLaden() {
    if (tarife) return tarife;
    try { tarife = await (await fetch('tarife.json', { cache: 'no-cache' })).json(); } catch (e) { tarife = { tarife: [], adhoc: [] }; }
    return tarife;
  }

  function standort() {
    const auto = D.zustand[D.e('standort')];
    const a = auto && auto.attributes;
    if (a && a.latitude) return { lat: a.latitude, lon: a.longitude, quelle: 'Auto', name: auto.state };
    const h = D.zustand[D.e('handy')];
    if (h && h.attributes && h.attributes.latitude) return { lat: h.attributes.latitude, lon: h.attributes.longitude, quelle: 'Handy', name: h.state };
    return null;
  }

  /* Voraussichtlich geladene kWh (aus dem Netz) bei Vollladung auf 100 %:
     Akku bei Ankunft (jetzt minus Weg dorthin) × kWh je % aus den Rechnungen, passend zur Außentemperatur */
  function kwhJeProzent() {
    const a = D.attr('sensor.ha_auto_ladevorgaenge') || {};
    const we = D.e('wetter') || '';
    const t = D.num('sensor.ha_auto_temperatur_am_auto') ?? D.num(D.e('aussentemperatur')) ?? (we.startsWith('sensor.') ? D.num(we) : (D.zustand[we] || { attributes: {} }).attributes.temperature);
    const tab = a.kwh_pro_prozent_nach_temperatur || {};
    if (t !== undefined && t !== null) {
      for (const [k, v] of Object.entries(tab)) {
        const m = k.replace(/−/g, '-').match(/(-?\d+)\s*[–-]\s*(-?\d+)/);
        if (m && t >= +m[1] && t < +m[2] && v) return v;
      }
    }
    if (a.kwh_pro_prozent) return a.kwh_pro_prozent;
    const kap = D.num('input_number.ha_auto_akkukapazitat') || 21.4, wg = (D.num('input_number.ladewirkungsgrad') || 88) / 100;
    return kap / 100 / wg;
  }
  function ladeKwh(s) {
    const akku = D.num(D.e('akku')), rw = D.num(D.e('reichweite'));
    const auto = standort();
    let ankunft = akku ?? 50;
    if (akku && rw && auto && window.L) {
      const weg = L.latLng(auto.lat, auto.lon).distanceTo([s.lat, s.lon]) / 1000 * 1.3;   // Luftlinie → Straße
      ankunft = Math.max(5, akku - weg * akku / rw);
    }
    return Math.max(1, (100 - ankunft) * kwhJeProzent());
  }
  /* Preis je kWh inkl. umgelegter Gebühr je Ladevorgang */
  function mitStart(preis, start, kwh) { return start ? preis + start / kwh : preis; }

  /* Preise je Ladesäule aus Tarif-Tabelle + OSM-Angaben; kwh = voraussichtlich geladene Menge (sonst geschätzt) */
  function preise(s, kwh) {
    kwh = kwh || ladeKwh(s);
    const zeile = (x, start) => {
      if (!start) return x;
      const eff = mitStart(x.preis, start, kwh);
      return { ...x, preis: eff, basis: x.preis, start, text: `≈ ${fmt.eur(eff, 2)}`,
        zusatz: `${x.text} + ${fmt.eur(start, 2)}/Vorgang bei ~${fmt.zahl(kwh, 0)} kWh` };
    };
    const live = liveZu(s);   // Live-/Mobilithek-Standort daneben: dessen Betreiber zählt mit (OSM nennt oft keinen)
    const text = [s.op, s.br, s.n, s.ec, live && live.op, live && evseCodes(live.evse)].filter(Boolean).join(' ').toLowerCase();
    const passt = netz => netz.some(n => text.includes(n));
    const nurAd = (tarife.adhoc || []).find(a => a.nur_adhoc && passt(a.netz || []));   // Säule nimmt keine Ladekarten
    const liste = (nurAd ? [] : (tarife.tarife || [])).filter(t => !t.grund || t.meine).map(t => {
      const eigen = passt(t.netz || []);
      const sonder = (t.sonder || []).find(x => passt(x.netz || []));   /* belegter Preis an bestimmten Betreibern */
      if (sonder) return zeile({ name: t.name, preis: sonder.preis, text: fmt.eur(sonder.preis, 2), grund: t.grund, meine: t.meine, eigen: false, an: sonder.an, zusatz: sonder.zusatz }, sonder.start);
      if (eigen) return zeile({ name: t.name, preis: t.eigen, text: t.eigenText ? t.eigenText + ' €' : fmt.eur(t.eigen, 2), grund: t.grund, meine: t.meine, eigen: true, zusatz: t.zusatz }, t.start);
      const np = (t.netzpreise || []).find(n => passt(n.netz || []));   // belegter Preis für genau dieses Netz
      if (np) return zeile({ name: t.name, preis: np.preis, text: fmt.eur(np.preis, 2), grund: t.grund, meine: t.meine, eigen: false,
        an: 'Roaming · belegt', zusatz: np.zusatz }, np.start);
      const [von, bis] = t.fremd || [];
      if (von === undefined || von === null) return null;
      return zeile({ name: t.name, preis: von, text: bis ? `${fmt.zahl(von, 2)}–${fmt.zahl(bis, 2)} €` : `ab ${fmt.eur(von, 2)}`, grund: t.grund, meine: t.meine, eigen: false, zusatz: t.zusatz }, t.start);
    }).filter(Boolean);
    /* Ad-hoc an der Säule (Bank-/Kreditkarte): Betreiberpreis, sonst OSM-Preis, sonst Ø Deutschland (nur Orientierung) */
    const ad = (tarife.adhoc || []).find(a => passt(a.netz || []));
    /* echter Ad-hoc-Tarif des Betreibers aus der Mobilithek (AFIR, brutto) – geht vor Tabelle und OSM */
    const mk = ad && ad.beleg ? null : live && live.adhoc && live.adhoc.ac;   // Preis aus einer Rechnung geht den Live-Daten vor   // Planung für AC-Laden – DC-Preise gelten nicht
    const mkDauer = kwh / Math.min(22, live && live.kw || 22) / 0.9 * 60;   // Minuten am Ladepunkt (AC max. 22 kW)
    const mkMin = mk && mk.min ? mk.min * Math.max(0, mkDauer - (mk.min_ab || 0)) / kwh : 0;
    const osm = String(s.pr || '').match(/(\d+[.,]\d+)\s*(?:€|eur|euro)?\s*(?:\/|je|pro)\s*kwh/i);
    const osmPreis = osm ? parseFloat(osm[1].replace(',', '.')) : null;
    const osmStart = String(s.pr || '').match(/(\d+(?:[.,]\d+)?)\s*(?:€|eur|euro)?\s*(?:\/|je|pro)\s*(?:ladevorgang|vorgang|session|start|charge)/i);
    const startOsm = osmStart ? parseFloat(osmStart[1].replace(',', '.')) : 0;
    if (mk) liste.push(zeile({ name: 'Ad-hoc ' + ((ad && ad.name) || live.op || ''), preis: mk.kwh + mkMin, text: fmt.eur(mk.kwh + mkMin, 2), grund: 0, eigen: true,
      an: 'an der Säule · Betreiberpreis (' + (String(live.preisquelle || live.quelle || '').startsWith('DOT-NL') ? 'DOT-NL' : 'Mobilithek') + ')',
      zusatz: [mkMin ? `inkl. ${fmt.eur(mk.min, 2)}/Min.${mk.min_ab ? ' ab ' + mk.min_ab + ' Min.' : ''} (≈ ${fmt.eur(mkMin, 2)}/kWh)` : (mk.min && mk.min_ab ? `Blockiergebühr ${fmt.eur(mk.min, 2)}/Min. erst ab ${mk.min_ab} Min.` : ''), ad && ad.nur_adhoc ? 'Nur ad hoc – Ladekarten werden hier nicht akzeptiert' : ''].filter(Boolean).join(' · ') || undefined }, mk.start));
    else if (ad) liste.push(zeile({ name: 'Ad-hoc ' + (ad.name || ''), preis: ad.preis,
      text: ad.bis ? `${fmt.zahl(ad.von, 2)}–${fmt.zahl(ad.bis, 2)} €` : fmt.eur(ad.preis, 2), grund: 0, eigen: true,
      an: ad.bis ? `an der Säule · gerechnet ${fmt.eur(ad.preis, 2)}` : ad.beleg ? 'an der Säule · ' + (ad.beleg_text || 'laut Rechnung') : 'an der Säule',
      zusatz: [ad.nur_adhoc ? 'Nur ad hoc – Ladekarten werden hier nicht akzeptiert' : '',
        ad.blockier ? `Blockiergebühr ${fmt.eur(ad.blockier.min, 2)}/Min. ab ${ad.blockier.ab} Min.${ad.blockier.zeit ? ' (' + ad.blockier.zeit + ')' : ''}` : ''].filter(Boolean).join(' · ') || undefined }, ad.start));
    else if (osmPreis && osmPreis < 2) liste.push(zeile({ name: 'Ad-hoc', preis: osmPreis, text: fmt.eur(osmPreis, 2), grund: 0, eigen: true, an: 'Säulenpreis laut OSM' }, startOsm));
    else if (tarife.adhoc_mittel_ac) liste.push({ name: 'Ad-hoc', preis: tarife.adhoc_mittel_ac.preis, text: '≈ ' + fmt.eur(tarife.adhoc_mittel_ac.preis, 2),
      grund: 0, eigen: true, an: 'Ø Deutschland, Säulenpreis unbekannt', schaetzung: true });
    /* rein nach Preis (Nutzerwunsch) – auch der geschätzte Ad-hoc-Preis zählt, erkennbar am ≈ */
    liste.sort((a, b) => a.preis - b.preis);
    return liste;
  }
  function farbe(p) {
    if (p === null || p === undefined) return '#8e9bb5';
    if (p <= 0.40) return '#30d158';
    if (p <= 0.49) return '#a3e635';
    if (p <= 0.56) return '#fbbf24';
    return '#ff9f0a';
  }

  /* ---------- Navigation: Google Maps oder OsmAnd; der Ladewächter (HA) prüft vorher und unterwegs die Belegung
     und nimmt bei komplett belegter Säule die nächste freie ---------- */
  function navUrl(app, z) {
    const name = encodeURIComponent(z.name || 'Ladesäule');
    if (app === 'osmand') {
      /* OsmAnd startet die Führung direkt (osmand.api); ältere APK/Browser: geo-Link → OsmAnd zeigt den Punkt, dann „Route“ */
      return window.HAAutoAndroid && window.HAAutoAndroid.oeffnen
        ? `osmand.api://navigate?dest_lat=${z.lat}&dest_lon=${z.lon}&dest_name=${name}&profile=car&force=true`
        : `geo:${z.lat},${z.lon}?q=${z.lat},${z.lon}(${name})`;
    }
    return `https://www.google.com/maps/dir/?api=1&destination=${z.lat},${z.lon}&travelmode=driving&dir_action=navigate`;
  }
  function oeffnen(url) {
    if (window.HAAutoAndroid && window.HAAutoAndroid.oeffnen) { window.HAAutoAndroid.oeffnen(url); return; }
    location.href = url;
  }
  async function navigieren(s, app) {
    let z = { lat: s.lat, lon: s.lon, name: [s.op || s.n, s.adr].filter(Boolean).join(' ') || 'Ladesäule' };
    if (!T.mama) {
      try {
        const antwort = await Promise.race([
          T.ha.api('/api/ha_auto/ziel', { method: 'POST', body: JSON.stringify({ ...z, app }) }),
          new Promise(r => setTimeout(() => r(null), 6000))]);
        if (antwort && antwort.ersetzt) {
          T.ui.toast(`Komplett belegt – navigiere zur nächsten freien Säule: ${antwort.name} (${fmt.zahl(antwort.abstand_m / 1000, 1)} km weiter)`);
          z = { lat: antwort.lat, lon: antwort.lon, name: antwort.name };
        } else if (antwort && antwort.hinweis) T.ui.toast('Säule ' + antwort.hinweis);
      } catch (e) { /* ohne Prüfung trotzdem navigieren */ }
    }
    oeffnen(navUrl(app, z));
  }

  /* eigene Scrollleiste: Android blendet die normale aus – diese bleibt sichtbar und lässt sich auch ziehen */
  function scrollleiste(huelle) {
    const rumpf = huelle.querySelector('.lp-rumpf'), leiste = huelle.querySelector('.lp-leiste'), griff = leiste.firstElementChild;
    const neu = () => {
      const h = rumpf.clientHeight, g = rumpf.scrollHeight;
      leiste.style.display = g > h + 2 ? '' : 'none';
      const gh = Math.max(28, h * h / g);
      griff.style.height = gh + 'px';
      griff.style.transform = `translateY(${(h - gh) * rumpf.scrollTop / Math.max(1, g - h)}px)`;
    };
    rumpf.addEventListener('scroll', neu, { passive: true });
    let start = null;
    griff.addEventListener('pointerdown', e => { start = { y: e.clientY, top: rumpf.scrollTop }; griff.setPointerCapture(e.pointerId); e.preventDefault(); e.stopPropagation(); });
    griff.addEventListener('pointermove', e => {
      if (!start) return;
      const h = rumpf.clientHeight, g = rumpf.scrollHeight, gh = Math.max(28, h * h / g);
      rumpf.scrollTop = start.top + (e.clientY - start.y) * (g - h) / Math.max(1, h - gh);
    });
    const ende = () => { start = null; };
    griff.addEventListener('pointerup', ende); griff.addEventListener('pointercancel', ende);
    L.DomEvent.disableScrollPropagation(huelle); L.DomEvent.disableClickPropagation(huelle);
    requestAnimationFrame(neu); setTimeout(neu, 150);
  }

  function popup(s, auto, erreichbar = true) {
    const p = preise(s);
    const best = p.length ? p[0].preis : null;
    const dist = auto ? karte.distance([auto.lat, auto.lon], [s.lat, s.lon]) / 1000 : null;
    const mittel = (D.attr('sensor.ha_auto_ladevorgaenge').preis_gelernt || {})['Ladesäule'];
    const hoehe = Math.max(150, Math.min(480, karte.getSize().y - 300));   // Platz für Kopf, Knöpfe und etwas Karte
    const el = document.createElement('div');
    el.className = 'lp';
    el.innerHTML = `
      <div class="lp-kopf"><div><b>${esc(s.n || s.op || 'Ladesäule')}</b>${s.op && s.n ? `<span>${esc(s.op)}</span>` : ''}</div>
        <button class="lp-zu" aria-label="Schließen">✕</button></div>
      <div class="lp-scroll"><div class="lp-rumpf" style="max-height:${hoehe}px">
      ${s.adr ? `<div class="lp-adr">${esc(s.adr)}</div>` : ''}
      ${liveText(liveZu(s))}
      ${erreichbar ? '' : '<div class="lp-osm" style="color:#ff9f9f">⚠ Mit dem aktuellen Akkustand voraussichtlich nicht erreichbar</div>'}
      <div class="lp-info">${(() => { const l = steckerVon(s); return l.length ? l.map(x => STECKER_NAME[x] || x).join(', ') + (s.stecker_geschaetzt ? ' (angenommen)' : '') : 'Stecker nicht bekannt'; })()}${s.amtlich ? ` · ${s.t2 || '?'} Ladepunkt${s.t2 === 1 ? '' : 'e'}` : ''}${s.kw ? ' · ' + esc(s.kw) : ''}${dist !== null ? ` · ${fmt.zahl(dist, 1)} km Luftlinie` : ''}</div>
      ${(() => { const ev = (liveZu(s) || {}).evse || s.evse || []; if (!ev.length) return '';
        const farbe = { frei: '#30d158', belegt: '#ff3b30', 'gestört': '#ff9f0a' };
        return `<div class="lp-info lp-evse"><b>Ladepunkte</b>${ev.map(([id, st]) => `<div style="display:flex;justify-content:space-between;gap:8px"><code style="font-size:12px;user-select:all">${esc(evseNr(id))}</code><span style="color:${farbe[st] || 'inherit'}">${esc(st === '?' ? 'Status unbekannt' : st)}</span></div>`).join('')}</div>`; })()}
      ${s.oh ? `<div class="lp-info">🕑 ${esc(s.oh)}</div>` : ''}
      ${s.amtlich ? `<div class="lp-osm schwach">Quelle: ${s.register ? 'Ladesäulenregister der Bundesnetzagentur' : esc(String(s.quelle || '').startsWith('DOT-NL') ? 'DOT-NL (Niederlande)' : String(s.quelle || '').startsWith('mobilithek') || /mobilithek/i.test(s.quelle || '') ? 'Mobilithek (Betreiberdaten)' : 'Live-Daten der Betreiber (' + (s.quelle || 'MobiData BW') + ')')}</div>` : '<div class="lp-osm schwach">Quelle: OpenStreetMap (hier gibt es keine amtlichen Daten)</div>'}
      ${s.doppelt && s.doppelt.length ? `<div class="lp-osm schwach">In OpenStreetMap mehrfach eingetragen (auch als „${esc(s.doppelt.join('“, „'))}“) – hier zusammengefasst</div>` : ''}
      ${s.pr ? `<div class="lp-osm">Preis laut OpenStreetMap: <b>${esc(s.pr)}</b></div>` : ''}
      ${s.fee === 'no' ? `<div class="lp-osm schwach">In OpenStreetMap als kostenlos eingetragen – oft veraltet, nicht eingerechnet</div>` : ''}
      <div class="lp-info schwach">Preise je kWh bei Vollladung auf 100 % (~${fmt.zahl(ladeKwh(s), 0)} kWh), günstigster oben</div>
      <table class="lp-tab">${p.map(x => `<tr class="${x.preis === best ? 'bester' : ''}"><td>${x.preis === best ? '★ ' : ''}${esc(x.name)}${x.zusatz ? `<small>${esc(x.zusatz)}</small>` : ''}</td><td>${x.text}<small>${x.an || (x.eigen ? 'eigenes Netz' : 'Roaming')}</small></td></tr>`).join('')}</table>
      ${mittel ? `<div class="lp-info">Dein bisheriger Ø an Ladesäulen: <b>${fmt.eur(mittel, 3)}</b>/kWh</div>` : ''}
      ${T.mama ? '' : `<button class="btn glasknopf lp-preise" style="width:100%;margin-top:8px">✏️ Kartenpreise für ${esc(s.op || s.n || 'diesen Betreiber')} eintragen</button>`}
      </div><div class="lp-leiste"><i></i></div></div>
      <div class="lp-fuss"><button class="lp-nav" data-app="google">In Google Maps navigieren</button>
        <button class="lp-nav lp-nav2" data-app="osmand">Mit OsmAnd navigieren</button>
        ${T.mama ? '' : '<div class="lp-hinweis">Ist die Säule komplett belegt, geht es zur nächsten freien – unterwegs meldet sich der Ladewächter.</div>'}</div>`;
    el.querySelector('.lp-zu').onclick = e => { e.stopPropagation(); karte.closePopup(); };
    el.querySelectorAll('.lp-nav').forEach(b => b.onclick = e => { e.stopPropagation(); navigieren(s, b.dataset.app); });
    const pb = el.querySelector('.lp-preise');
    if (pb) pb.onclick = e => { e.stopPropagation(); karte.closePopup(); preiseEintragen(s); };
    scrollleiste(el);
    return el;
  }

  /* ---------- Live-Belegung (MobiData BW, Open Data) ---------- */
  let belegung = null, belegungRaster = null, belegungZeit = 0, belegungKm = 0, belegungUhr = null;
  const RASTER = 0.01, NAH_M = 90;
  function rasterKey(lat, lon) { return Math.floor(lat / RASTER) + ':' + Math.floor(lon / RASTER); }
  async function belegungLaden(auto, km, neuZeichnen) {
    try {
      const d = await T.ha.api(`/api/ha_auto/belegung?lat=${auto.lat}&lon=${auto.lon}&km=${Math.round(km)}`);
      belegung = d; belegungZeit = Date.now(); belegungKm = km;
      belegungRaster = new Map();
      for (const b of d.standorte || []) {
        if (b.register) continue;   // Register-Einträge haben keine Live-Daten – nur für den Öffentlich-Filter
        const k = rasterKey(b.lat, b.lon);
        if (!belegungRaster.has(k)) belegungRaster.set(k, []);
        belegungRaster.get(k).push(b);
      }
      if (neuZeichnen && karte && ebenen && ladeDaten) zeichneSaeulen(ladeDaten, standort(), document.querySelector('#rw-info'), D.num(D.e('reichweite')));
    } catch (e) { /* Live-Daten sind ein Zusatz – Karte funktioniert auch ohne */ }
    clearTimeout(belegungUhr);
    belegungUhr = setTimeout(() => {   // alle 2 Minuten auffrischen, solange der Reiter offen ist
      const a = standort();
      if (document.querySelector('#rw-info') && !document.hidden && a) belegungLaden(a, belegungKm, true);
    }, 120000);
  }
  function liveZu(s) {
    if (!belegungRaster) return null;
    const la = Math.floor(s.lat / RASTER), lo = Math.floor(s.lon / RASTER);
    let best = null, bestM = NAH_M;
    for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) {
      for (const b of belegungRaster.get((la + i) + ':' + (lo + j)) || []) {
        const m = L.latLng(s.lat, s.lon).distanceTo([b.lat, b.lon]);
        if (m < bestM) { bestM = m; best = b; }
      }
    }
    return best;
  }
  const belegtStatus = b => b && !b.veraltet && b.frei === 0 && b.belegt > 0;
  function liveText(b) {
    if (!b) return '';
    const uhr = b.stand ? new Date(b.stand).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) : '';
    if (b.veraltet) return `<div class="lp-info schwach">Live-Belegung: keine aktuelle Meldung${uhr ? ' (zuletzt ' + uhr + ')' : ''}</div>`;
    const gesamt = b.frei + b.belegt + b.gestoert + b.unbekannt;
    const farbeL = b.frei > 0 ? '#30d158' : (b.belegt > 0 ? '#ff453a' : '#8e9bb5');
    const text = b.frei > 0 ? `${b.frei} von ${gesamt} Ladepunkten frei` : (b.belegt > 0 ? `Belegt (${b.belegt} von ${gesamt} laden)` : 'Kein Ladepunkt verfügbar');
    return `<div class="lp-info"><span style="color:${farbeL}">●</span> <b>${text}</b>${b.gestoert ? ` · ${b.gestoert} gestört` : ''}${uhr ? ` · Stand ${uhr}` : ''}<br><span class="schwach">Live-Daten: ${/^(Mobilithek|DOT-NL)/.test(String(b.quelle || '')) ? esc(b.quelle) : 'MobiData BW (' + esc(b.quelle) + ')'}</span></div>`;
  }

  let saeulenWarten = false;
  async function ladesaeulen(auto, km) {
    const schluessel = `${auto.lat.toFixed(2)},${auto.lon.toFixed(2)},${Math.round(km)}`;
    if (ladeDaten && ladeSchluessel === schluessel && ladeDaten.status !== 'laedt') return ladeDaten;
    const url = `/api/ha_auto/ladesaeulen?lat=${auto.lat}&lon=${auto.lon}&km=${Math.round(km)}`;
    ladeDaten = await T.ha.api(url);
    ladeSchluessel = schluessel;
    if (ladeDaten.status === 'laedt' && !saeulenWarten) {
      /* HA lädt die Kacheln im Hintergrund – nachfragen und die Karte ergänzen */
      saeulenWarten = true;
      (async () => {
        try {
          for (let i = 0; i < 60; i++) {
            await new Promise(r => setTimeout(r, 8000));
            const d = await T.ha.api(url);
            if (ladeSchluessel !== schluessel) return;
            ladeDaten = d;
            if (karte && ebenen) zeichneSaeulen(d, standort(), document.querySelector('#rw-info'), D.num(D.e('reichweite')));
            if (d.status !== 'laedt') return;
          }
        } catch (e) { /* nächster Aufruf versucht es erneut */ } finally { saeulenWarten = false; }
      })();
    }
    return ladeDaten;
  }

  async function aufbauen(el) {
    if (laeuft) return; laeuft = true;
    const info = el.querySelector('#rw-info');
    try {
      await Promise.all([leafletLaden(), tarifeLaden()]);
      const auto = standort();
      const rw = D.num(D.e('reichweite'));
      const akku = D.num(D.e('akku'));
      if (!auto) {
        info.innerHTML = T.mama ? `<b>${fmt.zahl(rw)} km</b> Reichweite ${D.laut()}.` : 'Kein Standort des Autos bekannt.';
        if (karte) { ebenen.auto.clearLayers(); ebenen.zonen.clearLayers(); ebenen.saeulen.clearLayers(); }
        return;
      }
      const dunkel = false;   // App immer hell
      if (!karte) {
        karte = L.map(el.querySelector('#karte'), { preferCanvas: true, zoomControl: false, attributionControl: true, zoomSnap: 0.25 });
        const leg = el.querySelector('.legende');
        const zoomKnopf = () => el.querySelector('.leaflet-control-zoom');
        karte.on('popupopen', () => { leg.style.display = 'none'; if (zoomKnopf()) zoomKnopf().style.display = 'none'; });
        karte.on('popupclose', () => { leg.style.display = ''; if (zoomKnopf()) zoomKnopf().style.display = ''; });
        L.control.zoom({ position: 'topright' }).addTo(karte);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
          maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin',
          attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende'
        }).addTo(karte);
        if (dunkel) el.querySelector('#karte').classList.add('dunkel');
        ebenen = { zonen: L.layerGroup().addTo(karte), teuer: L.layerGroup(), saeulen: L.layerGroup().addTo(karte), auto: L.layerGroup().addTo(karte) };
        karte.on('zoomend moveend', teuerZeigen);
      }
      ebenen.zonen.clearLayers(); ebenen.auto.clearLayers();
      const r = rw ? rw * (1 - TOLERANZ) / UMWEG : 0;
      const flaeche = rw && akku ? await reichweiteHolen(auto, akku, rw, info) : null;
      ebenen.zonen.clearLayers();
      if (flaeche && flaeche.polygon) {
        L.polygon(flaeche.polygon, { color: '#4c8dff', weight: 2.5, fillColor: '#4c8dff', fillOpacity: 0.16, smoothFactor: 1.5, interactive: false }).addTo(ebenen.zonen);
      } else if (r) {
        L.circle([auto.lat, auto.lon], { radius: r * 1000, color: '#4c8dff', weight: 2, dashArray: '6 8', fill: false, interactive: false }).addTo(ebenen.zonen);
      }
      /* Auto-Symbol: App-Symbol im weißen Kreis */
      L.marker([auto.lat, auto.lon], { zIndexOffset: 1000, icon: L.divIcon({ className: 'auto-pin', iconSize: [56, 56], iconAnchor: [28, 28],
        html: '<div></div>' }) })
        .bindPopup(`<div class="lp"><div class="lp-kopf"><b>${esc(D.autoName())}</b><span>${esc(UEBER[auto.name] || auto.name || '')}</span></div>
          <div class="lp-info">Akku ${fmt.zahl(akku)} % · Reichweite ${fmt.zahl(rw)} km ${D.laut()}</div>
          ${flaeche && flaeche.polygon ? `<div class="lp-info">Realistisch erreichbar (Straßen, Höhenmeter, −${fmt.zahl(TOLERANZ * 100)} % Reserve): Ø ${fmt.zahl(flaeche.km_strasse_mittel)} km Straße, ${fmt.zahl(flaeche.km_luft_min)}–${fmt.zahl(flaeche.km_luft_max)} km Luftlinie</div>` : `<div class="lp-info">Gestrichelt: vorläufige Schätzung, die genaue Fläche wird berechnet</div>`}</div>`, { maxWidth: 300, className: 'ha-auto-popup' }).addTo(ebenen.auto);
      karte.invalidateSize();
      window.__haAutoKarte = karte;
      if (!karte._haAutoZentriert || (flaeche && flaeche.polygon && !karte._haAutoFlaeche)) {
        if (flaeche && flaeche.polygon) { karte.fitBounds(L.latLngBounds(flaeche.polygon).extend([auto.lat, auto.lon]), { padding: [12, 12] }); karte._haAutoFlaeche = true; }
        else if (r) karte.fitBounds(L.latLng(auto.lat, auto.lon).toBounds(r * 2000), { padding: [10, 10] }); else karte.setView([auto.lat, auto.lon], 11);
        karte._haAutoZentriert = true;
      }
      info.innerHTML = `<b>${fmt.zahl(rw)} km</b> Reichweite · Akku ${fmt.zahl(akku)} % · Ladesäulen werden geladen …`;
      const weit = flaeche && flaeche.polygon ? Math.max(...flaeche.polygon.map(p => karte.distance([auto.lat, auto.lon], p) / 1000)) : r;
      /* Säulen kommen aus den Live-/Betreiberdaten: beides gleichzeitig laden (OSM nur noch fürs Ausland) */
      const frisch = !belegung || Date.now() - belegungZeit > 110000;
      const [daten] = await Promise.all([ladesaeulen(auto, Math.max(10, weit + 3)), frisch ? belegungLaden(auto, Math.max(10, weit + 3), false) : null]);
      zeichneSaeulen(daten, auto, info, rw);
    } catch (e) {
      info.textContent = 'Fehler: ' + e.message;
    } finally { laeuft = false; }
  }
  const UEBER = { home: 'Zuhause', not_home: 'unterwegs' };

  function innen(pt, poly) {
    let drin = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [yi, xi] = poly[i], [yj, xj] = poly[j];
      if (((yi > pt[0]) !== (yj > pt[0])) && (pt[1] < (xj - xi) * (pt[0] - yi) / (yj - yi) + xi)) drin = !drin;
    }
    return drin;
  }
  /* Ladesäulen erst ab ≤ 15 km breitem Kartenausschnitt (Nutzerwunsch); über 0,49 €/kWh (gelb/orange) zusätzlich klein */
  const TEUER_AB = 0.49, TEUER_KM = 15;
  function teuerZeigen() {
    if (!karte || !ebenen) return;
    const b = karte.getBounds(), lat = karte.getCenter().lat;
    const breite = karte.distance(L.latLng(lat, b.getWest()), L.latLng(lat, b.getEast())) / 1000;
    const an = breite <= TEUER_KM;
    if (an && !karte.hasLayer(ebenen.teuer)) ebenen.teuer.addTo(karte);
    if (!an && karte.hasLayer(ebenen.teuer)) karte.removeLayer(ebenen.teuer);
    const h = document.querySelector('.leg-zoom');
    if (h) h.style.display = an ? 'none' : '';
  }
  /* OSM hat manche Säulen doppelt (z. B. Volmestraße 1 als „Electrodrive“ und als Mark-E). Gehören zwei OSM-Punkte
     ≤ 80 m auseinander zum selben Live-Standort (oder liegen ≤ 15 m beieinander), wird nur einer gezeigt. */
  function ohneDoppelte(liste) {
    const netze = [...(tarife.adhoc || []), ...(tarife.tarife || [])].flatMap(t => t.netz || []);
    const wert = s => { const t = [s.op, s.br, s.n].filter(Boolean).join(' ').toLowerCase();
      return (netze.some(n => t.includes(n)) ? 4 : 0) + (s.kw ? 2 : 0) + (s.t2 ? 1 : 0) + (s.pr ? 1 : 0); };
    const aus = [], proLive = new Map();
    for (const s of liste) {
      const live = liveZu(s);
      let doppel = live ? proLive.get(live) : null;
      if (doppel && karte.distance([doppel.lat, doppel.lon], [s.lat, s.lon]) > 80) doppel = null;
      if (!doppel) doppel = aus.find(a => Math.abs(a.lat - s.lat) < 0.0002 && Math.abs(a.lon - s.lon) < 0.0003 && karte.distance([a.lat, a.lon], [s.lat, s.lon]) <= 15);
      if (!doppel) { const k = { ...s }; aus.push(k); if (live) proLive.set(live, k); continue; }
      const [gut, weg] = wert(s) > wert(doppel) ? [s, doppel] : [doppel, s];
      const name = weg.n || weg.op || weg.br;
      const neu = { ...gut, kw: gut.kw || weg.kw, oh: gut.oh || weg.oh, pr: gut.pr || weg.pr,
        doppelt: [...(doppel.doppelt || []), ...(name ? [name] : [])] };
      Object.keys(doppel).forEach(k => delete doppel[k]); Object.assign(doppel, neu);
    }
    return aus;
  }

  /* Ladesäulen nur aus amtlichen bzw. Betreiber-Quellen (Mobilithek, MobiData BW, Ladesäulenregister, DOT-NL).
     OpenStreetMap nur noch im Ausland ohne solche Daten (z. B. Belgien), wenn ≤ 80 m kein amtlicher Standort liegt. */
  /* Betreiber-Codes aus Ladepunkt-Nummern: „DE*AEG*E00041*001“ → „de*aeg“ (eindeutige Tarif-Zuordnung) */
  function evseNr(id) {   // „DESLGE001502“ → „DE*SLG*E001502“ (manche Quellen lassen die Sternchen weg)
    const t = String(id || '').replace(/\s/g, '');
    return t.includes('*') || t.length < 6 ? t : t.slice(0, 2) + '*' + t.slice(2, 5) + '*' + t.slice(5);
  }
  function evseCodes(evse) {
    return [...new Set((evse || []).map(e => evseNr(e[0] || e).split('*').slice(0, 2).join('*').toLowerCase()).filter(c => /^[a-z]{2}\*/.test(c)))].join(' ');
  }

  /* Steckertypen des Autos (Einstellungen); unbekannte Stecker zählen als passend */
  const STECKER_NAME = { typ2: 'Typ 2', schuko: 'Schuko', ccs: 'CCS', chademo: 'CHAdeMO', typ1: 'Typ 1', ccs1: 'CCS Typ 1', tesla: 'Tesla' };
  const OSM_STECKER = { type2_combo: 'ccs', chademo: 'chademo', schuko: 'schuko', type1: 'typ1', type1_combo: 'ccs1', tesla_supercharger: 'tesla', tesla_standard: 'tesla', nacs: 'tesla' };
  function steckerVon(s) {
    if (s.stecker && s.stecker.length) return s.stecker;
    const l = s.t2 ? ['typ2'] : [];
    (s.and || []).forEach(a => { const k = OSM_STECKER[String(a).split(':')[0]]; if (k && !l.includes(k)) l.push(k); });
    return l;
  }
  function steckerPasst(s) {
    const wahl = (D.konfig && D.konfig.steckertypen) || ['typ2', 'schuko'];
    const l = steckerVon(s);
    return !l.length || l.some(x => wahl.includes(x));
  }

  function nurRegistriert(liste) {
    const alle = (belegung && belegung.standorte) || [];
    const m = (a, b) => karte.distance([a.lat, a.lon], [b.lat, b.lon]);
    const nah = (a, b, max) => Math.abs(a.lat - b.lat) < 0.002 && Math.abs(a.lon - b.lon) < 0.003 && m(a, b) <= max;
    const amtlich = [];
    for (const b of [...alle].sort((x, y) => ((x.register ? 2 : 0) + (x.adhoc ? 0 : 1)) - ((y.register ? 2 : 0) + (y.adhoc ? 0 : 1)))) {
      const d = amtlich.find(x => nah(x, b, 50));
      if (!d) { amtlich.push({ ...b }); continue; }
      /* Register nennt den eigentlichen Betreiber (z. B. Mark-E), Live-Daten oft nur die Plattform (z. B. Ladenetz) */
      if (b.register && b.op && !d.reg_op && !(d.op || '').toLowerCase().includes(b.op.toLowerCase())) d.reg_op = b.op;
      if (b.evse && b.evse.length && !(d.evse && d.evse.length)) d.evse = b.evse;
    }
    const aus = liste.filter(s => s.ausl && !amtlich.some(b => nah(s, b, 80)) && steckerPasst(s));
    for (const b of amtlich) {
      const punkte = (b.frei || 0) + (b.belegt || 0) + (b.gestoert || 0) + (b.unbekannt || 0);
      const geschaetzt = !(b.stecker && b.stecker.length);
      const stecker = geschaetzt ? (!b.kw || b.kw <= 43 ? ['typ2'] : ['ccs']) : b.stecker;
      if (!steckerPasst({ stecker })) continue;
      aus.push({ id: 'r' + b.lat + '_' + b.lon, lat: b.lat, lon: b.lon, n: b.reg_op || b.op || 'Ladesäule', op: b.reg_op || b.op || '',
        br: b.op || '', adr: b.adr || '', t2: stecker.includes('typ2') ? (punkte || 1) : (geschaetzt ? null : 0), stecker, stecker_geschaetzt: geschaetzt, kw: b.kw ? b.kw + ' kW' : '', and: [],
        fee: '', pr: '', oh: '', acc: 'yes', register: !!b.register, amtlich: true, quelle: b.preisquelle || b.quelle || '',
        evse: b.evse || [], ec: evseCodes(b.evse) });
    }
    return aus;
  }

  function zeichneSaeulen(daten, auto, info, rw) {
    ebenen.saeulen.clearLayers(); ebenen.teuer.clearLayers();
    const poly = flaecheCache && flaecheCache.polygon;
    let n = 0, guenstig = null;
    for (const s of nurRegistriert(ohneDoppelte(daten.ladesaeulen || []))) {
      if (nurBestaetigt && (s.stecker_geschaetzt || !steckerVon(s).length)) continue;
      const p = preise(s);
      const ohneAbo = p.filter(x => !x.grund || x.meine);
      const min = ohneAbo.length ? ohneAbo[0].preis : (p.length ? p[0].preis : null);
      const erreichbar = !poly || innen([s.lat, s.lon], poly);
      const teuer = min !== null && min > TEUER_AB;
      const live = liveZu(s);
      /* alle Punkte gleich groß, schwarz umrandet (Nutzerwunsch); rot = komplett belegt */
      const fuell = belegtStatus(live) ? '#ff3b30' : farbe(min);
      const m = L.circleMarker([s.lat, s.lon], { radius: 6, weight: 1.5, color: '#000000', fillColor: fuell,
        fillOpacity: erreichbar ? (s.t2 || belegtStatus(live) ? 0.95 : 0.7) : 0.25, opacity: erreichbar ? 0.9 : 0.35 });
      m.bindPopup(() => popup(s, auto, erreichbar), { maxWidth: 310, minWidth: 260, className: 'ha-auto-popup', closeButton: false, autoPanPadding: [12, 12] });
      m.addTo(ebenen.teuer);
      if (!erreichbar) continue;
      n++;
      if (min !== null && min > 0 && (!guenstig || min < guenstig.preis)) guenstig = { preis: min, s };
    }
    teuerZeigen();
    const alt = daten.status === 'laedt' ? ` · <span class="geschaetzt">lädt weitere Gebiete (${daten.kacheln - daten.fehlend}/${daten.kacheln}) …</span>` : '';
    info.innerHTML = daten.fehler && !n ? `<b>${fmt.zahl(rw)} km</b> Reichweite · <span class="geschaetzt">${esc(daten.fehler)}</span>`
      : `<b>${fmt.zahl(rw)} km</b> ${D.laut()}${poly ? ` · realistisch Ø ${fmt.zahl(flaecheCache.km_strasse_mittel)} km Straße` : ' · <span class="geschaetzt">genaue Fläche wird berechnet …</span>'} · ${n} erreichbare Ladesäulen${guenstig ? ` · ohne Abo ab ${fmt.eur(guenstig.preis)}/kWh` : ''}${alt}`;
  }

  /* Ladepunkt über seine Nummer (EVSE-ID) finden, z. B. von der Säule oder einer Rechnung */
  function nummerSuchen() {
    const sh = T.ui.sheet(`<h3>Ladepunkt suchen</h3><p class="unter">Nummer von der Säule, aus der App oder von einer Rechnung, z. B. DE*AEG*E00041*001. Ein Teil der Nummer genügt.</p>
      <label class="feld"><span>Ladepunkt-Nummer (EVSE-ID)</span><input class="eingabe" id="nr-eingabe" autocapitalize="characters" autocomplete="off" placeholder="DE*…"></label>
      <button class="btn primaer" id="nr-los" style="width:100%">Suchen</button><div id="nr-liste"></div>`);
    const los = async () => {
      const nr = sh.querySelector('#nr-eingabe').value.trim(), ziel = sh.querySelector('#nr-liste');
      if (nr.replace(/[^a-z0-9]/gi, '').length < 5) { ziel.innerHTML = '<p class="unter">Bitte mindestens 5 Zeichen eingeben.</p>'; return; }
      ziel.innerHTML = '<p class="unter">Suche …</p>';
      let r;
      try { r = await T.ha.api('/api/ha_auto/evse?nr=' + encodeURIComponent(nr)); } catch (e) { ziel.innerHTML = `<p class="unter">Fehler: ${esc(e.message)}</p>`; return; }
      if (!r.treffer || !r.treffer.length) { ziel.innerHTML = `<p class="unter">${esc(r.fehler || 'Kein Ladepunkt mit dieser Nummer gefunden.')}</p>`; return; }
      ziel.innerHTML = r.treffer.map((t, i) => `<button class="btn glasknopf" data-i="${i}" style="display:block;width:100%;text-align:left;margin:6px 0"><b>${esc(t.op || t.n || 'Ladesäule')}</b><br><small>${esc(t.adr || '')}</small></button>`).join('');
      ziel.querySelectorAll('[data-i]').forEach(b => b.onclick = () => { T.ui.zu(); zeigeTreffer(r.treffer[+b.dataset.i]); });
    };
    sh.querySelector('#nr-los').onclick = los;
    sh.querySelector('#nr-eingabe').onkeydown = e => { if (e.key === 'Enter') los(); };
    setTimeout(() => sh.querySelector('#nr-eingabe').focus(), 50);
  }

  function zeigeTreffer(t) {
    if (!karte || !ebenen) return;
    /* Live-Daten des Treffers bekannt machen (Preise/Status im Säulen-Fenster), dann Säule öffnen */
    if (belegung && belegung.standorte && !belegung.standorte.some(b => Math.abs(b.lat - t.lat) < 1e-5 && Math.abs(b.lon - t.lon) < 1e-5)) belegung.standorte.push(t);
    const punkte = (t.frei || 0) + (t.belegt || 0) + (t.gestoert || 0) + (t.unbekannt || 0);
    const s = { id: 'nr' + t.lat + '_' + t.lon, lat: t.lat, lon: t.lon, n: t.op || t.n || 'Ladesäule', op: t.op || '', br: t.op || '', adr: t.adr || '',
      t2: !t.kw || t.kw <= 43 ? (punkte || 1) : null, kw: t.kw ? t.kw + ' kW' : '', and: [], fee: '', pr: '', oh: '', acc: 'yes',
      amtlich: true, quelle: t.quelle || 'Mobilithek', evse: t.evse || [], ec: t.ec || evseCodes(t.evse) };
    karte.setView([t.lat, t.lon], Math.max(karte.getZoom(), 16));
    const m = L.circleMarker([t.lat, t.lon], { radius: 9, weight: 3, color: '#1bbcf1', fillColor: '#ffffff', fillOpacity: 0.95 })
      .bindPopup(() => popup(s, standort(), true), { maxWidth: 310, minWidth: 260, className: 'ha-auto-popup', closeButton: false, autoPanPadding: [12, 12] })
      .addTo(ebenen.auto);
    setTimeout(() => m.openPopup(), 300);
  }

  /* Link auf das GitHub-Formular „Kartenpreis melden“, vorausgefüllt */
  function teilenLink(p) {
    const q = new URLSearchParams({ template: 'kartenpreis.yml', title: `Kartenpreis: ${p.karte} bei ${p.betreiber}`, karte: p.karte,
      betreiber: p.betreiber, preis: String(p.preis).replace('.', ','), start: p.start ? String(p.start).replace('.', ',') : '', land: 'DE' });
    return 'https://github.com/HGS2903/ha-auto/issues/new?' + q.toString();
  }
  T.teilenLink = p => (T.beleg ? T.beleg.githubLink(p) : teilenLink(p));

  /* Eigene Kartenpreise je Betreiber eintragen (gelten für alle Säulen dieses Betreibers, vor allen anderen Angaben) */
  async function preiseEintragen(s) {
    let einst;
    try { einst = await T.ha.api('/api/ha_auto/einstellungen'); } catch (e) { T.ui.toast('Einstellungen nicht abrufbar: ' + e.message); return; }
    if (!einst.admin) { T.ui.toast('Nur Administratoren können Preise eintragen'); return; }
    const liste = einst.optionen.eigene_preise || [];
    const betreiber = s.op || s.n || '';
    const karten = (tarife.tarife || []).filter(t => t.meine || !t.grund).map(t => t.name);
    const alt = name => liste.find(p => p.karte === name && String(p.betreiber).toLowerCase() === betreiber.toLowerCase()) || {};
    const z = x => x === undefined || x === null || x === '' ? '' : String(x).replace('.', ',');
    const sh = T.ui.sheet(`<h3>Kartenpreise eintragen</h3>
      <p class="unter">Trag ein, was dir die App des Anbieters an einer Säule dieses Betreibers anzeigt. Der Preis gilt dann für <b>alle</b> Säulen dieses Betreibers und geht allen anderen Angaben vor. Leer lassen = nicht eintragen.</p>
      <label class="feld"><span>Betreiber (mehrere mit Komma)</span><input class="eingabe" id="ep-betr" value="${esc(betreiber)}"></label>
      ${karten.map((k, i) => { const a = alt(k); return `<div class="e-karte" style="margin:10px 0"><b>${esc(k)}</b>${a.datum ? `<small class="unter"> · eingetragen am ${a.datum.split('-').reverse().join('.')}</small>` : ''}
        <div class="e-zwei" style="display:flex;gap:8px"><label class="feld" style="flex:1"><span>€/kWh</span><input class="eingabe" inputmode="decimal" data-ep="${i}" data-feld="preis" value="${z(a.preis)}" placeholder="z. B. 0,55"></label>
        <label class="feld" style="flex:1"><span>Startgebühr €</span><input class="eingabe" inputmode="decimal" data-ep="${i}" data-feld="start" value="${z(a.start || '')}" placeholder="0"></label></div></div>`; }).join('')}
      <button class="btn primaer" id="ep-ok" style="width:100%">Speichern</button>
      ${T.beleg ? '<button class="btn glasknopf" id="ep-beleg" style="width:100%;margin-top:8px">🧾 Stattdessen Rechnung oder Screenshot einlesen</button>' : ''}`);
    const bl = sh.querySelector('#ep-beleg');
    const saeule = { betreiber: s.op || s.n || '', name: s.n || '', adr: s.adr || '', evse: (s.evse || []).map(e => (Array.isArray(e) ? e[0] : e)) };
    if (bl) bl.onclick = () => T.beleg.oeffnen(async () => { tarife = null; await tarifeLaden(); if (karte && ebenen && ladeDaten) zeichneSaeulen(ladeDaten, standort(), document.querySelector('#rw-info'), D.num(D.e('reichweite'))); }, saeule);
    sh.querySelector('#ep-ok').onclick = async () => {
      const neuBetr = sh.querySelector('#ep-betr').value.trim();
      if (!neuBetr) { T.ui.toast('Bitte einen Betreiber angeben'); return; }
      const zahl = x => { const v = parseFloat(String(x).replace(',', '.')); return isNaN(v) ? null : v; };
      const rest = liste.filter(p => String(p.betreiber).toLowerCase() !== betreiber.toLowerCase() && String(p.betreiber).toLowerCase() !== neuBetr.toLowerCase());
      karten.forEach((k, i) => {
        const preis = zahl(sh.querySelector(`[data-ep="${i}"][data-feld="preis"]`).value);
        const start = zahl(sh.querySelector(`[data-ep="${i}"][data-feld="start"]`).value) || 0;
        if (preis) rest.push({ karte: k, betreiber: neuBetr, preis, start });
      });
      try {
        await T.ha.api('/api/ha_auto/einstellungen', { method: 'POST', body: JSON.stringify({ optionen: { eigene_preise: rest } }) });
        tarife = null; await tarifeLaden();
        if (karte && ebenen && ladeDaten) zeichneSaeulen(ladeDaten, standort(), document.querySelector('#rw-info'), D.num(D.e('reichweite')));
        const neu = rest.filter(p => p.betreiber === neuBetr);
        if (!neu.length) { T.ui.zu(); T.ui.toast('Preise gespeichert'); return; }
        const fertig = T.ui.sheet(`<h3>✓ Gespeichert</h3><p class="unter">Magst du die Preise mit anderen HA-Auto-Nutzern teilen? ${T.beleg && T.beleg.mitWorker ? 'Geteilt werden nur Karte, Betreiber und Preis.' : 'Das öffnet ein ausgefülltes Formular auf GitHub (Konto nötig).'} Übernommen wird ein Preis, sobald ihn ein zweiter Nutzer gleich meldet.</p>
          <button class="btn glasknopf" id="ep-teilen" style="width:100%;margin:8px 0">🌍 ${neu.length === 1 ? 'Preis' : neu.length + ' Preise'} teilen</button>
          <button class="btn leise" id="ep-fertig" style="width:100%">Nicht teilen</button>`);
        fertig.querySelector('#ep-fertig').onclick = () => T.ui.zu();
        fertig.querySelector('#ep-teilen').onclick = async () => {
          try { const r = await (T.beleg ? T.beleg.melden(neu.map(p => ({ ...p, datum: new Date().toISOString().slice(0, 10) })), 'app') : (neu.forEach(p => window.open(teilenLink(p), '_blank', 'noopener')), { github: true }));
            T.ui.zu(); T.ui.toast(r.github ? 'GitHub-Formular geöffnet' : 'Danke, gemeldet!'); } catch (e) { T.ui.toast('Nicht gemeldet: ' + e.message); }
        };
      } catch (e) { T.ui.toast('Nicht gespeichert: ' + e.message); }
    };
  }

  function tarifSheet() {
    const t = tarife || { tarife: [], adhoc: [] };
    T.ui.sheet(`<h3>Ladetarife (AC, Typ 2)</h3><p class="unter">Stand ${esc(t.stand || '–')}. ${esc(t.hinweis || '')}</p>
      <table class="detail"><tr><td><b>Tarif</b></td><td><b>eigenes Netz · Roaming</b></td></tr>
      ${(t.tarife || []).slice().sort((a, b) => mitStart(a.eigen, a.start, 15) - mitStart(b.eigen, b.start, 15)).map(x => `<tr><td>${esc(x.name)}<br><span class="schwach">${x.grund ? fmt.eur(x.grund) + '/Monat' : 'keine Grundgebühr'}${x.start ? ` · + ${fmt.eur(x.start, 2)}/Vorgang` : ''}</span></td>
        <td>${x.eigenText ? esc(x.eigenText) + ' €' : fmt.eur(x.eigen)} · ${x.fremd && x.fremd[0] ? (x.fremd[1] ? `${fmt.zahl(x.fremd[0], 2)}–${fmt.zahl(x.fremd[1], 2)} €` : `ab ${fmt.eur(x.fremd[0])}`) : '–'}<br><span class="schwach">${esc(x.quelle || '')}</span></td></tr>`).join('')}
      ${(t.adhoc || []).slice().sort((a, b) => a.preis - b.preis).map(x => `<tr><td>Ad-hoc ${esc(x.name || x.netz[0])}</td><td>${x.bis ? `${fmt.zahl(x.von, 2)}–${fmt.zahl(x.bis, 2)} €` : fmt.eur(x.preis)}<br><span class="schwach">${esc(x.quelle || '')}</span></td></tr>`).join('')}</table>
      <p class="unter">Ladesäulen: OpenStreetMap-Mitwirkende (ODbL), täglich bis 6 Std. zwischengespeichert. Fläche: Reichweite ${D.laut()} minus 15 % Reserve, entlang echter Straßen (Valhalla/OpenStreetMap) mit Höhenprofil – bergauf kostet zusätzlich Energie, bergab wird ein Teil zurückgewonnen.</p>`);
  }

  function zeichne(el) {
    if (!D.geladen) { el.innerHTML = T.ui.kopf('Reichweite'); T.ui.laedt(el.appendChild(document.createElement('div'))); return; }
    if (!el.querySelector('#karte')) {
      if (karte) { karte.remove(); karte = null; }
      el.innerHTML = T.ui.kopf('Reichweite') + `
        <div class="chips"><button class="chip" id="rw-filter"><i class="punkt" style="background:#fff"></i>Nur bestätigte Stecker</button>
          <button class="chip" id="rw-tarife">€ Tarife</button><button class="chip" id="rw-mitte">◎ Zum Auto</button><button class="chip" id="rw-nr">🔎 Ladepunkt-Nr.</button></div>
        <div class="glass karte-huelle"><div id="karte"></div>
          <div class="legende"><span><i style="background:#30d158"></i>≤ 0,40</span><span><i style="background:#a3e635"></i>≤ 0,49</span><span><i style="background:#fbbf24"></i>≤ 0,56</span><span><i style="background:#ff9f0a"></i>teurer</span><span><i style="background:#8e9bb5"></i>unbekannt</span><span><i style="background:#ff3b30"></i>belegt</span><span class="leg-t">Farbe = günstigster Preis ohne Abo (€/kWh)</span><span class="leg-t leg-zoom">Ladesäulen erst ab 15 km Ausschnitt – heranzoomen</span></div></div>
        <p class="aktualisiert" id="rw-info">Karte wird geladen …</p>`;
      el.querySelector('#rw-filter').onclick = e => { nurBestaetigt = !nurBestaetigt; e.currentTarget.classList.toggle('aktiv', nurBestaetigt);
        e.currentTarget.style.background = nurBestaetigt ? 'var(--akzent)' : ''; if (ladeDaten && karte) zeichneSaeulen(ladeDaten, standort(), el.querySelector('#rw-info'), D.num(D.e('reichweite'))); };
      el.querySelector('#rw-tarife').onclick = async () => { await tarifeLaden(); tarifSheet(); };
      el.querySelector('#rw-nr').onclick = () => nummerSuchen();
      el.querySelector('#rw-mitte').onclick = () => { const a = standort(); if (karte && a) { karte._haAutoZentriert = false; aufbauen(el); } };
    }
    aufbauen(el).then(() => { if (karte) setTimeout(() => karte.invalidateSize(), 60); });
  }

  T.ui.seiten.reichweite = { zeichne };
  T.karte = { leafletLaden, tarifeLaden, preise, farbe, standort, get dunkel() { return false; } };
})(window.T);

