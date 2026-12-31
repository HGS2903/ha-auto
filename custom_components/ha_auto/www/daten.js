/* HA Auto – Daten aus HA aufbereiten: Fahrten, Ladevorgänge, Fahrzeugzustand, Auswertungen */
'use strict';
(function (T) {
  /* Fahrtenbücher (Datei → Name), Farben und lange Namen; werden aus den Fahrtarten der Integration gefüllt */
  const BUECHER = { 'fahrtenbuch_dienst.csv': 'Dienst', 'fahrtenbuch_pendel.csv': 'Pendel', 'fahrtenbuch_privat.csv': 'Privat' };
  const FARBEN = { Dienst: '#ff9f0a', Pendel: '#4c8dff', Privat: '#8e9bb5' };
  const LANG = { Dienst: 'Dienstfahrt', Pendel: 'Pendelfahrt', Privat: 'Privat' };
  const PALETTE = ['#ff9f0a', '#4c8dff', '#bf5af2', '#ff375f', '#30d158', '#64d2ff', '#ffd60a', '#ac8e68'];
  function buecherSetzen(arten) {
    if (!Array.isArray(arten) || !arten.length) return;
    for (const o of [BUECHER, FARBEN, LANG]) for (const k of Object.keys(o)) delete o[k];
    arten.forEach((f, i) => {
      const name = f.name || f.key;
      BUECHER[f.datei || 'fahrtenbuch_' + f.key + '.csv'] = name;
      FARBEN[name] = f.key === 'privat' ? '#8e9bb5' : PALETTE[i % PALETTE.length];
      LANG[name] = f.key === 'dienst' ? 'Dienstfahrt' : name;
    });
  }
  const BAENDER = [[-99, 0, 'unter 0 °C'], [0, 5, '0–5 °C'], [5, 10, '5–10 °C'], [10, 15, '10–15 °C'], [15, 20, '15–20 °C'], [20, 25, '20–25 °C'], [25, 99, 'über 25 °C']];

  function zahl(t) {
    if (t === null || t === undefined) return null;
    const s = String(t).trim().replace(/\s/g, '').replace('€', '');
    if (!s || s === '–' || s === '-') return null;
    const n = parseFloat(s.includes(',') ? s.replace(/\./g, '').replace(',', '.') : s);
    return isNaN(n) ? null : n;
  }
  function datum(d, z) { // "22.12.2026", "17:16" -> Date
    const m = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec(String(d || '').trim());
    if (!m) return null;
    const [h, mi] = String(z || '00:00').split(':').map(x => parseInt(x, 10) || 0);
    return new Date(+m[3], +m[2] - 1, +m[1], h, mi);
  }
  function band(t) { for (const [u, o, n] of BAENDER) if (t >= u && t < o) return n; return BAENDER[BAENDER.length - 1][2]; }

  const fmt = {
    eur(x, st = 2) { return x === null || x === undefined || isNaN(x) ? '–' : x.toLocaleString('de-DE', { minimumFractionDigits: st, maximumFractionDigits: st }) + ' €'; },
    zahl(x, st = 0) { return x === null || x === undefined || isNaN(x) ? '–' : x.toLocaleString('de-DE', { minimumFractionDigits: st, maximumFractionDigits: st }); },
    datum(d) { return d ? d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' }) : '–'; },
    tag(d) { return d ? d.toLocaleDateString('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit' }) : '–'; },
    zeit(d) { return d ? d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) : '–'; },
    ort(a) { // "Hauptstraße 1, 12345 Musterstadt, Deutschland" -> "Hauptstraße 1, Musterstadt"
      const t = String(a || '').split(',').map(s => s.trim()).filter(s => s && s !== 'Deutschland');
      if (t.length < 2) return t[0] || '–';
      return t[0] + ', ' + t[1].replace(/^\d{5}\s*/, '');
    },
    stadt(a) {
      const t = String(a || '').split(',').map(s => s.trim()).filter(s => s && s !== 'Deutschland');
      return (t.length > 1 ? t[1] : t[0] || '–').replace(/^\d{5}\s*/, '');
    }
  };

  T.daten = {
    BUECHER, FARBEN, LANG, fmt, zahl, band,
    fahrten: [], ladungen: [], zustand: {}, geladen: null,
    /* Gewählte Entitäten (Einstellungen der Integration) */
    konfig: { rollen: {}, zahlen: {}, fahrzeug: null },
    STANDARD: {
      wetter: 'sensor.ha_auto_temperatur_am_auto'
    },
    e(rolle) { return (this.konfig.rollen || {})[rolle] || this.STANDARD[rolle]; },
    /* Name und Hersteller des Autos (aus dem Gerät in HA), z. B. „Mein Auto“ / „Hersteller“ */
    autoName() { return ((this.konfig.geraet || {}).name || 'Auto').trim(); },
    hersteller() { return ((this.konfig.geraet || {}).hersteller || '').trim(); },
    laut() { return this.hersteller() ? 'laut ' + this.hersteller() : 'laut Fahrzeug'; },

    async ladeAlles() {
      try { this.konfig = await T.ha.api('/api/ha_auto/konfig'); buecherSetzen(this.konfig.fahrtarten); } catch (e) { /* Standards */ }
      const [roh, zust] = await Promise.all([T.ha.daten(), T.ha.zustaende()]);
      this.zustand = {};
      for (const s of zust) this.zustand[s.entity_id] = s;
      this.aufbereiten(roh);
      this.geladen = new Date();
    },
    async ladeZustand() {
      const zust = await T.ha.zustaende();
      this.zustand = {};
      for (const s of zust) this.zustand[s.entity_id] = s;
    },

    faktor(temp) { // Netz-kWh je Akku-% nach Temperaturband (aus HA gelernt)
      const a = (this.zustand['sensor.ha_auto_ladevorgaenge'] || {}).attributes || {};
      const v = (this.zustand['sensor.ha_auto_verbrauch'] || {}).attributes || {};
      const b = a.kwh_pro_prozent_nach_temperatur || {};
      if (temp !== null && temp !== undefined && b[band(temp)]) return b[band(temp)];
      return v.kwh_pro_prozent || a.kwh_pro_prozent || 0.243;
    },

    aufbereiten(roh) {
      const d = (roh && roh.dateien) || {};
      const akku = {};
      const ak = d['fahrten_akku.csv'];
      if (ak) for (const z of ak.zeilen) {
        akku[z[0]] = { von: zahl(z[1]), bis: zahl(z[2]), kwh: zahl(z[3]), verbrauch: zahl(z[4]), temp: zahl(z[5]) };
      }
      const fahrten = [];
      for (const [datei, buch] of Object.entries(BUECHER)) {
        const inh = d[datei];
        if (!inh) continue;
        for (const z0 of inh.zeilen) {
          if (z0.length < 9) continue;
          const z = z0.concat(Array(11).fill('')).slice(0, 11);
          const beginn = datum(z[0], z[1]);
          if (!beginn) continue;
          let ende = datum(z[0], z[2]);
          if (ende && ende < beginn) ende = new Date(ende.getTime() + 864e5);
          const key = z[0] + ' ' + z[1];
          const a = akku[key] || null;
          const f = {
            key, buch, beginn, ende, datum: z[0], start: z[1], stop: z[2], von: z[3], nach: z[4], kat: z[5],
            km_ab: zahl(z[6]), km_an: zahl(z[7]), distanz: zahl(z[8]) || 0, notiz: z[9], kosten: zahl(z[10]),
            akku: a, akku_prozent: a && a.von !== null && a.bis !== null ? a.von - a.bis : null
          };
          f.kwh = f.akku_prozent !== null ? f.akku_prozent * this.faktor(a.temp) : null;
          f.verbrauch = f.kwh !== null && f.distanz ? f.kwh / f.distanz * 100 : null;
          f.temp = a ? a.temp : null;
          f.abfahrt = fmt.ort(f.von); f.ziel = fmt.ort(f.nach);
          fahrten.push(f);
        }
      }
      fahrten.sort((x, y) => y.beginn - x.beginn);
      this.fahrten = fahrten;

      const lv = d['ladevorgaenge.csv'];
      const ladungen = [];
      if (lv) {
        const k = lv.kopf;
        for (const z of lv.zeilen) {
          const o = {}; k.forEach((n, i) => { o[n] = z[i] !== undefined ? z[i] : ''; });
          const beginn = datum(o['Datum'], o['Beginn']);
          if (!beginn) continue;
          ladungen.push({
            key: o['Datum'] + ' ' + o['Beginn'], beginn, datum: o['Datum'], start: o['Beginn'], stop: o['Ende'],
            ort: o['Ort'], art: o['Art'], km: zahl(o['Kilometerstand']), von: zahl(o['Akku Beginn %']), bis: zahl(o['Akku Ende %']),
            kwh_akku: zahl(o['Geladen Akku kWh']), kwh: zahl(o['Geladen Netz kWh (geschätzt)']), preis: zahl(o['Preis €/kWh']),
            kosten: zahl(o['Kosten €']), km_seit: zahl(o['km seit letzter Ladung']), verbrauch: zahl(o['Verbrauch kWh/100 km']),
            temp: zahl(o['Ø Außentemperatur °C']), jahreszeit: o['Jahreszeit'], temp_laden: zahl(o['Ø Temperatur beim Laden °C']),
            kosten_echt: o['Kostenquelle'] === 'tatsächlich', kwh_echt: o['kWh-Quelle'] === 'tatsächlich'
          });
        }
      }
      ladungen.sort((x, y) => y.beginn - x.beginn);
      this.ladungen = ladungen;
    },

    wert(id) { const s = this.zustand[id]; return s ? s.state : null; },
    num(id) { const s = this.zustand[id]; const n = s ? parseFloat(s.state) : NaN; return isNaN(n) ? null : n; },
    attr(id) { return (this.zustand[id] || {}).attributes || {}; },

    /* Zeitraum [von, bis) für Art jahr/monat/woche/tag um Bezugsdatum */
    zeitraum(art, bezug) {
      const d = new Date(bezug.getFullYear(), bezug.getMonth(), bezug.getDate());
      let von, bis, titel;
      if (art === 'jahr') { von = new Date(d.getFullYear(), 0, 1); bis = new Date(d.getFullYear() + 1, 0, 1); titel = String(d.getFullYear()); }
      else if (art === 'monat') { von = new Date(d.getFullYear(), d.getMonth(), 1); bis = new Date(d.getFullYear(), d.getMonth() + 1, 1);
        titel = von.toLocaleDateString('de-DE', { month: 'long', year: 'numeric' }); }
      else if (art === 'woche') { const wt = (d.getDay() + 6) % 7; von = new Date(d.getFullYear(), d.getMonth(), d.getDate() - wt);
        bis = new Date(von.getFullYear(), von.getMonth(), von.getDate() + 7);
        titel = 'KW ' + this.kw(von) + ' · ' + fmt.datum(von).slice(0, 6) + '–' + fmt.datum(new Date(bis - 864e5)).slice(0, 6); }
      else { von = d; bis = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
        titel = d.toLocaleDateString('de-DE', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }); }
      return { von, bis, titel };
    },
    kw(d) {
      const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
      const n = t.getUTCDay() || 7; t.setUTCDate(t.getUTCDate() + 4 - n);
      const j = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
      return Math.ceil(((t - j) / 864e5 + 1) / 7);
    },
    verschieben(art, bezug, schritt) {
      const d = new Date(bezug);
      if (art === 'jahr') d.setFullYear(d.getFullYear() + schritt);
      else if (art === 'monat') { d.setDate(1); d.setMonth(d.getMonth() + schritt); }
      else if (art === 'woche') d.setDate(d.getDate() + 7 * schritt);
      else d.setDate(d.getDate() + schritt);
      return d;
    },
    auswerten(von, bis) {
      const f = this.fahrten.filter(x => x.beginn >= von && x.beginn < bis);
      const l = this.ladungen.filter(x => x.beginn >= von && x.beginn < bis);
      const nachArt = {};
      for (const b of Object.values(BUECHER)) nachArt[b] = { kosten: 0, km: 0, anzahl: 0 };
      for (const x of f) { const a = nachArt[x.buch]; a.kosten += x.kosten || 0; a.km += x.distanz || 0; a.anzahl++; }
      return {
        fahrten: f, ladungen: l, nachArt,
        kosten: f.reduce((s, x) => s + (x.kosten || 0), 0), km: f.reduce((s, x) => s + (x.distanz || 0), 0),
        ladekosten: l.reduce((s, x) => s + (x.kosten || 0), 0), ladekwh: l.reduce((s, x) => s + (x.kwh || 0), 0),
        kwh: f.reduce((s, x) => s + (x.kwh || 0), 0)
      };
    },
    /* Unterteilung für das Balkendiagramm */
    stufen(art, von, bis) {
      const s = [];
      if (art === 'jahr') for (let m = 0; m < 12; m++) s.push({ von: new Date(von.getFullYear(), m, 1), bis: new Date(von.getFullYear(), m + 1, 1),
        name: new Date(2000, m, 1).toLocaleDateString('de-DE', { month: 'narrow' }) });
      else if (art === 'monat') for (let d = new Date(von); d < bis; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1))
        s.push({ von: d, bis: new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1), name: (d.getDate() % 5 === 1 || d.getDate() === 1) ? String(d.getDate()) : '' });
      else if (art === 'woche') for (let i = 0; i < 7; i++) { const d = new Date(von.getFullYear(), von.getMonth(), von.getDate() + i);
        s.push({ von: d, bis: new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1), name: d.toLocaleDateString('de-DE', { weekday: 'short' }) }); }
      else for (let h = 0; h < 24; h += 3) s.push({ von: new Date(von.getFullYear(), von.getMonth(), von.getDate(), h),
        bis: new Date(von.getFullYear(), von.getMonth(), von.getDate(), h + 3), name: h + ' h' });
      return s;
    }
  };
})(window.T);
