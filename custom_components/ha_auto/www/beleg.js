/* HA Auto – Ladepreise aus Rechnungen (PDF) oder Screenshots auslesen und melden.
 * Die Datei bleibt auf dem Gerät: gelesen wird im Browser (pdf.js bzw. Tesseract),
 * gemeldet werden nur die ausgelesenen Angaben (Betreiber, Ladepunkt, Preis, Startgebühr, Datum). */
(function (T) {
  'use strict';

  /* Adresse des Cloudflare-Workers (leer = Meldung über das GitHub-Formular) */
  const MELDESTELLE = 'https://ha-auto-preise.hannesgschroeder.workers.dev';
  const PDFJS = 'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/';
  const TESS = 'https://cdn.jsdelivr.net/npm/tesseract.js@5.1.1/dist/tesseract.min.js';
  const ADHOC = 'Ad-hoc (Zahlung direkt an der Säule)';

  function skript(src) {
    return new Promise((ok, fehler) => {
      if (document.querySelector(`script[src="${src}"]`)) return ok();
      const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = () => fehler(new Error('Lesehilfe nicht ladbar (Internet?)'));
      document.head.appendChild(s);
    });
  }

  async function pdfText(datei) {
    await skript(PDFJS + 'pdf.min.js');
    const lib = window.pdfjsLib; lib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.js';
    const doc = await lib.getDocument({ data: await datei.arrayBuffer() }).promise;
    let text = '';
    for (let i = 1; i <= Math.min(doc.numPages, 5); i++) {
      const inhalt = await (await doc.getPage(i)).getTextContent();
      let y = null;
      inhalt.items.forEach(it => {
        const ny = it.transform ? Math.round(it.transform[5]) : y;
        text += (y !== null && ny !== y ? '\n' : (text && !text.endsWith('\n') ? ' ' : '')) + it.str;
        y = ny; if (it.hasEOL) { text += '\n'; y = null; }
      });
      text += '\n';
    }
    return text;
  }

  /* Bild vorbereiten: Graustufen, dunkle Apps (Dark Mode) umkehren, kleine Bilder vergrößern */
  async function vorbereiten(datei) {
    try {
      const bmp = await createImageBitmap(datei, { imageOrientation: 'from-image' });
      const f = bmp.width < 1000 ? 2 : 1;
      const c = document.createElement('canvas'); c.width = bmp.width * f; c.height = bmp.height * f;
      const x = c.getContext('2d'); x.drawImage(bmp, 0, 0, c.width, c.height);
      const d = x.getImageData(0, 0, c.width, c.height), p = d.data;
      let summe = 0;
      for (let i = 0; i < p.length; i += 4) { const g = 0.299 * p[i] + 0.587 * p[i + 1] + 0.114 * p[i + 2]; p[i] = p[i + 1] = p[i + 2] = g; summe += g; }
      if (summe / (p.length / 4) < 128) for (let i = 0; i < p.length; i += 4) p[i] = p[i + 1] = p[i + 2] = 255 - p[i];
      x.putImageData(d, 0, 0);
      return c;
    } catch (e) { return datei; }
  }

  async function bildText(datei, fortschritt) {
    await skript(TESS);
    const { data } = await window.Tesseract.recognize(await vorbereiten(datei), 'deu', { logger: m => m.status === 'recognizing text' && fortschritt && fortschritt(m.progress) });
    return data.text || '';
  }

  async function lesen(datei, fortschritt) {
    if (/pdf$/i.test(datei.type) || /\.pdf$/i.test(datei.name)) return pdfText(datei);
    if (/^image\//.test(datei.type)) return bildText(datei, fortschritt);
    throw new Error('Bitte eine PDF-Rechnung oder ein Bildschirmfoto wählen');
  }

  /* „1.234,56“ / „0,49“ → Komma ist Dezimal; „0.6900“ (Apps) → Punkt ist Dezimal */
  const zahl = s => { const t = String(s).trim(); return parseFloat(t.includes(',') ? t.replace(/\./g, '').replace(',', '.') : t); };
  const Z = '(\\d{1,3}[.,]\\d{2,4})';
  const runde = (x, n = 2) => Math.round(x * 10 ** n) / 10 ** n;

  /* Text → Vorschlag. Alles wird danach vom Nutzer bestätigt oder korrigiert. */
  /* Bezeichnung → Zahl in derselben Zeile oder in den nächsten zwei Zeilen (so sind Apps und Rechnungen aufgebaut) */
  function nachLabel(zeilen, muster, nichtMuster) {
    for (let i = 0; i < zeilen.length; i++) {
      const m = zeilen[i].match(muster);
      if (!m || (nichtMuster && nichtMuster.test(zeilen[i]))) continue;
      const rest = [zeilen[i].slice(m.index + m[0].length), zeilen[i + 1] || '', zeilen[i + 2] || ''];
      for (const z of rest) {
        const n = z.match(/(?:€|EUR)?\s*(\d{1,3}[.,]\d{2,4})(?!\d)\s*(?:€|EUR|Euro)?/);
        if (n && !/^\s*kWh/i.test(z.slice(n.index + n[0].length))) return zahl(n[1]);   // „15,6858 kWh“ ist eine Menge, kein Preis
      }
    }
    return null;
  }

  function auswerten(roh, bekannte = [], opt = {}) {
    // Zeilenumbrüche, die eine Zahl zerreißen („14,765⏎8 kWh“), wieder zusammenfügen
    const t = String(roh).replace(/\r/g, '').replace(/(\d+,\d+)\s*\n\s*(\d+)\s*kWh/g, '$1$2 kWh').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n')
      .replace(/\bk\s?(?:[il1|vV]|VV|vv|W)\s?[hH]\b/g, 'kWh');   // typische Lesefehler: „kih“, „kVh“, „k Wh“
    const v = { art: 'adhoc', karte: ADHOC, betreiber: '', evse: '', preis: null, start: 0, datum: '', kwh: null, betrag: null, sicher: false };

    const zeilen = t.split('\n').map(z => z.trim()).filter(Boolean);
    const evseLabel = t.match(/(?:Ladeger(?:ä|a)t-?ID|Lader-?ID|Ladepunkt(?:-?ID|-?Nr\.?|nummer)?|EVSE(?:-?ID)?|Charge ?point ?ID|Stations?-?ID)\s*:?\s*([A-Z]{2}\*?[A-Z0-9]{3}\*?E?[A-Z0-9*]{3,30})/i);
    const evse = t.match(/\b([A-Z]{2})\s?\*\s?([A-Z0-9]{3})\s?\*\s?(E[A-Z0-9]{1,30}(?:\*[A-Z0-9]{1,10})*)/)
      || t.match(/(?:EVSE|Ladepunkt)[^A-Z\n]{0,15}\b([A-Z]{2})([A-Z0-9]{3})(E[A-Z0-9]{3,30})\b/);
    if (evse) v.evse = `${evse[1]}*${evse[2]}*${evse[3]}`;
    else if (evseLabel) v.evse = mitStern(evseLabel[1].toUpperCase());
    // gekürzte Nummer aus Apps („DE...907176*3“) – wird mit den Ladepunkten der gewählten Säule abgeglichen
    const teil = !v.evse && t.match(/\b([A-Z]{2})\s?(?:\.{2,}|…)\s?([A-Z0-9][A-Z0-9*]{3,30})/);
    if (teil) v.evse_teil = teil[2];

    const d = t.match(/\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b/);
    if (d) v.datum = `${d[3]}-${d[2].padStart(2, '0')}-${d[1].padStart(2, '0')}`;

    const kwh = [...t.matchAll(/(\d{1,3}(?:[.,]\d{1,4})?)\s*kWh\b(?!\s*\))/gi)].map(m => zahl(m[1])).filter(x => x >= 1 && x <= 150);
    if (kwh.length) v.kwh = kwh[0];

    // Apps: „kWh-Preis 0,59€“, „Tarif pro kWh € 0.6900“, „Transaktionsgebühr 1,19€“, „Pro Sitzung € 0.5000“
    const lKwh = nachLabel(zeilen, /(kWh-?Preis|Preis\s*(?:pro|je|\/)\s*kWh|Tarif\s*(?:pro|je|\/)\s*kWh|Energiepreis|Arbeitspreis|Ladepreis|Strompreis|(?:pro|je)\s*kWh)/i, /Blockier|Minute/i);
    const lStart = nachLabel(zeilen, /(Transaktionsgeb(?:ü|u)hr|Startgeb(?:ü|u)hr|Startpreis|Startpauschale|Sitzungsgeb(?:ü|u)hr|(?:pro|je)\s*(?:Sitzung|Session|Ladevorgang|Vorgang)|Session ?fee|Freischaltgeb(?:ü|u)hr|Autorisierungsgeb(?:ü|u)hr)/i);
    const lBlock = nachLabel(zeilen, /Blockiergeb(?:ü|u)hr(?!\s*(?:pro Minute\s*nach|max))/i, /Maximal/i);
    const lBlockAb = t.match(/(?:nach|ab)\s*(\d{1,4})\s*(?:Min|min)/);
    // ausdrücklicher Preis je kWh („0,49 €/kWh“, „Preis pro kWh 0,49“)
    const jeKwh = t.match(new RegExp(Z + '\\s*(?:€|EUR|Euro)?\\s*(?:/|je|pro)\\s*kWh', 'i')) || t.match(new RegExp('(?:pro|je|/)\\s*kWh[^\\d\\n]{0,25}' + Z, 'i'));
    const start = t.match(/(?:Start(?:pauschale|gebühr|gebuehr|preis)?|(?:pro|je) (?:Sitzung|Session|Ladevorgang|Vorgang)|Sitzungsgebühr|Grundpreis je Ladung)[^\d\n]*(?:\n[^\d\n]*){0,2}?(\d{1,2}[.,]\d{2,4})/i);
    if (start) v.start = runde(zahl(start[1]));
    // Blockiergebühr (nur zur Anzeige): „Nach 240 Minuten … pro Minute € 0.1000“ (Texterkennung verliert oft den Punkt: „01000“)
    const bl = t.match(/(?:nach|ab)\s*(\d{1,3})\s*Min[\s\S]{0,80}?(?:pro|je|\/)\s*Min(?:ute)?[^\d\n]{0,10}(\d[.,]?\d{2,4})/i);
    if (bl) { const w = bl[2].includes('.') || bl[2].includes(',') ? zahl(bl[2]) : parseFloat('0.' + bl[2].slice(1)); if (w > 0 && w < 2) v.blockier = { ab: +bl[1], min: runde(w) }; }
    const betraege = [...t.matchAll(/(\d{1,4},\d{2})\s*(?:€|EUR)/g)].map(m => zahl(m[1]));
    if (betraege.length) v.betrag = Math.max(...betraege);

    // Einzelpreis in der Zeile „Strombezug/Energie“ (erste Zahl 0,20–1,50 nach der Menge)
    let einzel = null;
    const block = t.match(/(?:Strombezug|Energie(?:menge)?|Ladestrom|Verbrauch|Arbeitspreis)([\s\S]{0,80})/i);
    if (block) {
      const z = [...block[1].matchAll(/(\d+,\d{2,4})(?!\d)(?!\s*kWh)/g)].map(m => zahl(m[1])).filter(x => x >= 0.2 && x <= 1.5);
      if (z.length) einzel = z[0];
    }
    const ausBetrag = v.betrag && v.kwh ? runde((v.betrag - (v.start || 0)) / v.kwh) : null;
    // Apps mit Bezeichnungen links und Preisen rechts in eigener Spalte (Vattenfall): Preise in Reihenfolge zuordnen
    let spalteKwh = null, spalteStart = null;
    if (lKwh == null && opt.bild) {
      const werte = zeilen.map(z => z.match(/^(?:€|EUR)?\s*(\d{1,3}[.,]\d{2,4})\s*(?:€|EUR)?$/)).filter(Boolean).map(m => zahl(m[1]));
      if (werte.length && /(?:pro|je|\/)\s*kWh|kWh-?Preis/i.test(t)) {
        if (werte[0] >= 0.2 && werte[0] <= 1.5) spalteKwh = werte[0];
        if (werte.length > 1 && /Sitzung|Transaktion|Startgeb|Ladevorgang/i.test(t) && werte[1] <= 5) spalteStart = werte[1];
      }
    }
    // Cent-Angaben („69 ct/kWh“, „59 Cent pro kWh“) haben Vorrang
    const ct = t.match(/(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:ct|Cent)\s*(?:\/|pro|je)\s*kWh/i);
    v.preis = ct ? runde(zahl(ct[1]) / 100) : lKwh != null ? runde(lKwh) : spalteKwh != null ? runde(spalteKwh) : jeKwh ? runde(zahl(jeKwh[1])) : einzel != null ? runde(einzel) : ausBetrag;
    if (lStart != null && lStart <= 5) v.start = runde(lStart);
    else if (spalteStart != null) v.start = runde(spalteStart);
    const bl2 = t.match(/(\d[.,]\d{2,4})\s*€?\s*\/\s*min(?:ute)?\.?\s*(?:ab|nach)\s*(\d{1,4})/i);
    if (!v.blockier && bl2) v.blockier = { ab: +bl2[2], min: runde(zahl(bl2[1])) };
    if (!v.blockier && lBlock != null && lBlock < 2) v.blockier = { ab: lBlockAb ? +lBlockAb[1] : 0, min: runde(lBlock) };
    // Gegenprobe: Gesamtbetrag ÷ kWh muss passen (sonst eher netto oder falsch gelesen)
    if (v.preis && ausBetrag && Math.abs(ausBetrag - v.preis) > 0.02 && Math.abs(ausBetrag - runde(v.preis * 1.19)) <= 0.02) v.preis = ausBetrag;
    v.sicher = !!(v.preis && ausBetrag && Math.abs(ausBetrag - v.preis) <= 0.02);
    if (v.preis != null && (v.preis < 0.2 || v.preis > 1.5)) v.preis = null;

    // Anbieter: bekannte Namen aus der Tarifliste, sonst erste Zeile
    const klein = t.toLowerCase();
    const treffer = bekannte.find(n => n && klein.includes(String(n).toLowerCase()));
    const op = t.match(/(?:^|\n)\s*(?:Operator|Betreiber(?! der Säule)|Ladepunktbetreiber|CPO)\s*:?\s*\n?\s*([A-Za-zÄÖÜäöüß0-9][^\n]{1,50})/i);
    v.betreiber = (op && op[1].trim()) || treffer || (opt.bild ? '' : t.split('\n').map(z => z.trim()).find(z => /[A-Za-zÄÖÜ]{3}/.test(z) && !/rechnung|seite|datum/i.test(z)) || '').split(',')[0].slice(0, 60);
    v.betreiber = v.betreiber.split(/\s+(?:von|by)\s+/i)[0].trim();   // „TankE GmbH von chargecloud GmbH“ → „TankE GmbH“
    if (v.betreiber.includes(':') && /\d{1,2}:\d{2}/.test(v.betreiber)) v.betreiber = '';   // Statusleiste („13:26 …“)
    return v;
  }

  function installation() {
    try {
      let id = localStorage.getItem('ha_auto_installation');
      if (!id) { id = [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join(''); localStorage.setItem('ha_auto_installation', id); }
      return id;
    } catch (e) { return [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join(''); }
  }

  function githubLink(p) {
    const q = new URLSearchParams({ template: 'kartenpreis.yml', title: `Kartenpreis: ${p.karte} bei ${p.betreiber || p.evse}`, karte: p.karte,
      betreiber: p.betreiber || '', evse: p.evse || '', preis: String(p.preis).replace('.', ','), start: p.start ? String(p.start).replace('.', ',') : '',
      datum: p.datum || '', land: p.land || 'DE' });
    return 'https://github.com/HGS2903/ha-auto/issues/new?' + q.toString();
  }

  /* Meldung an den Worker; ohne Worker öffnet sich das GitHub-Formular */
  async function melden(liste, quelle = 'eingabe') {
    if (!MELDESTELLE) { liste.forEach(p => window.open(githubLink(p), '_blank', 'noopener')); return { github: true }; }
    const r = await fetch(MELDESTELLE.replace(/\/$/, '') + '/melden', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ installation: installation(), preise: liste.map(p => ({ ...p, art: p.karte === ADHOC ? 'adhoc' : 'karte', quelle })) }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok && !(j.ergebnis || []).some(x => x.ok)) throw new Error(j.fehler || ((j.ergebnis || [])[0] || {}).fehler || 'Meldung fehlgeschlagen');
    return j;
  }

  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const k = x => (x === null || x === undefined || x === '' ? '' : String(x).replace('.', ','));

  /* Ablauf: Datei wählen → auslesen → prüfen → „für mich speichern“ und/oder „mit anderen teilen“ */
  /* saeule (optional, aus dem Säulen-Fenster): {betreiber, name, adr, evse: [IDs]} */
  const roh = x => String(x || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  const mitStern = id => { const t = String(id || '').replace(/\s/g, ''); return t.includes('*') || t.length < 6 ? t : t.slice(0, 2) + '*' + t.slice(2, 5) + '*' + t.slice(5); };
  function abgleichen(v, saeule) {
    if (!saeule) return;
    const ids = (saeule.evse || []).filter(Boolean);
    v.saeule = saeule;
    // Betreiber laut Säule; nennt die App einen anderen (z. B. „TankE GmbH von chargecloud“), gelten beide
    if (saeule.betreiber) {
      const app = (v.betreiber || '').split(/\s+(?:von|by)\s+/i)[0].trim();
      v.betreiber = app && !roh(app).includes(roh(saeule.betreiber)) && !roh(saeule.betreiber).includes(roh(app)) ? `${saeule.betreiber}, ${app}` : saeule.betreiber;
    }
    if (!ids.length) return;
    if (v.evse) { v.passt = ids.some(i => roh(i) === roh(v.evse) || roh(i).startsWith(roh(v.evse)) || roh(v.evse).startsWith(roh(i))); return; }
    if (v.evse_teil) {
      const t = roh(v.evse_teil);
      const treffer = ids.filter(i => roh(i).endsWith(t) || roh(i).includes(t));
      if (treffer.length) { v.evse = mitStern(treffer[0]); v.passt = true; } else v.passt = false;
      return;
    }
    if (ids.length === 1) v.evse = mitStern(ids[0]);
  }

  async function oeffnen(nachSpeichern, saeule) {
    const eingabe = document.createElement('input');
    eingabe.type = 'file'; eingabe.accept = 'application/pdf,image/*';
    eingabe.onchange = async () => {
      const datei = eingabe.files && eingabe.files[0]; if (!datei) return;
      const sh = T.ui.sheet('<h3>🧾 Beleg wird gelesen …</h3><p class="unter" id="bl-st">Die Datei bleibt auf deinem Gerät.</p>');
      let text;
      try { text = await lesen(datei, p => { const e = sh.querySelector('#bl-st'); if (e) e.textContent = `Text wird erkannt … ${Math.round(p * 100)} %`; }); }
      catch (e) { T.ui.zu(); T.ui.toast(e.message); return; }
      let tarife = { tarife: [], adhoc: [] };
      try { tarife = await (await fetch('tarife.json', { cache: 'no-cache' })).json(); } catch (e) { /* ohne Liste */ }
      const bekannte = (tarife.adhoc || []).map(a => a.name).concat((tarife.tarife || []).map(t => t.name));
      if (/Ausgelesen\s*[–-]\s*bitte pr(?:ü|u)fen|Mit anderen HA-Auto-Nutzern/i.test(text)) {
        T.ui.zu(); T.ui.toast('Das ist ein Screenshot von HA Auto selbst – bitte den Screenshot aus der Lade-App wählen'); return;
      }
      const v = auswerten(text, bekannte, { bild: datei.type.startsWith('image/') }); v.text = text; abgleichen(v, saeule);
      zeigen(v, tarife, datei.type.startsWith('image/') ? 'screenshot' : 'rechnung', nachSpeichern);
    };
    eingabe.click();
  }

  /* Aus welcher Lade-App stammt der Screenshot? (typische Wörter der Apps) */
  const APPS = [
    { app: 'Shell-App', karte: /shell/i, text: /Transaktionsgeb|Ladeger(?:ä|a)t-?ID|Services vor Ort|Shell Recharge/i },
    { app: 'Vattenfall-App', karte: /vattenfall|incharge/i, text: /Lader-?ID|Siehe Preisdetails|Anschluss ist verf|InCharge/i },
    { app: 'EnBW-App', karte: /enbw/i, text: /Jetzt laden|Öffnungszeiten laut Betreiber|In der Umgebung|mobility\+/i },
    { app: 'Maingau-App', karte: /maingau/i, text: /maingau|EinfachStromLaden/i },
    { app: 'ADAC-App', karte: /adac/i, text: /ADAC e-?Charge/i },
    { app: 'Aral-App', karte: /aral/i, text: /aral pulse/i },
    { app: 'EWE-Go-App', karte: /ewe/i, text: /EWE Go/i },
    { app: 'Elli-App', karte: /elli/i, text: /\bElli\b/i },
  ];
  function appErkennen(text, tarife) {
    for (const a of APPS) {
      if (!a.text.test(text)) continue;
      const passend = (tarife.tarife || []).filter(t => a.karte.test(t.name));
      const k = passend.find(t => t.meine) || passend[0];
      if (k) return { app: a.app, karte: k.name };
    }
    return null;
  }
  const merken = { lesen() { try { return localStorage.getItem('ha_auto_letzte_karte') || ''; } catch (e) { return ''; } },
    schreiben(k) { try { localStorage.setItem('ha_auto_letzte_karte', k); } catch (e) { /* egal */ } } };

  function zeigen(v, tarife, quelle, nachSpeichern) {
    const karten = [ADHOC].concat((tarife.tarife || []).map(t => t.name));
    const bild = quelle === 'screenshot';
    if (bild) {
      const erkannt = appErkennen(v.text || '', tarife);
      v.karte = erkannt ? erkannt.karte : (karten.includes(merken.lesen()) ? merken.lesen() : '');
      v.app = erkannt && erkannt.app;
      if (!v.datum) v.datum = new Date().toISOString().slice(0, 10);
    }
    const hinweis = bild ? (v.app ? `Erkannt: <b>${esc(v.app)}</b> – Werte kurz prüfen, dann speichern oder teilen.` : v.karte ? 'Ladekarte wie beim letzten Mal vorgewählt – bitte kurz prüfen.' : 'Bitte noch wählen, <b>aus welcher App</b> der Preis stammt.')
      : v.sicher ? 'Preis passt zum Rechnungsbetrag.' : '⚠ Nicht alles sicher erkannt – bitte die Werte mit dem Beleg vergleichen.';
    const sh = T.ui.sheet(`<h3>🧾 Ausgelesen – bitte prüfen</h3>
      <p class="unter">${hinweis}${v.kwh ? ` Geladen: ${k(v.kwh)} kWh` : ''}${v.betrag ? ` · Betrag ${k(v.betrag.toFixed(2))} €` : ''}${v.saeule ? `<br>Säule: <b>${esc(v.saeule.name || v.saeule.betreiber || '')}</b>${v.saeule.adr ? ', ' + esc(v.saeule.adr) : ''}${v.passt === true ? ' · ✓ Ladepunkt passt' : v.passt === false ? ` · ⚠ Ladepunkt „${esc(v.evse_teil || v.evse)}“ gehört nicht zu dieser Säule – bitte prüfen` : ''}` : ''}${v.blockier ? `<br>Blockiergebühr erkannt: ${k(v.blockier.min.toFixed(2))} €/Min. ab ${v.blockier.ab} Min. (wird nicht mitgemeldet)` : ''}</p>
      <label class="feld"><span>${bild ? 'Preis gilt für (Ladekarte / App)' : 'Bezahlt mit'}</span><select class="eingabe" id="bl-karte">${bild ? `<option value=""${v.karte ? '' : ' selected'}>– bitte wählen –</option>` : ''}${karten.map(n => `<option${n === v.karte ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select></label>
      <label class="feld"><span>Betreiber der Säule</span><input class="eingabe" id="bl-betr" value="${esc(v.betreiber)}"></label>
      <label class="feld"><span>Ladepunkt-Nummer (EVSE-ID)${bild && !v.evse ? ' – optional, im Screenshot oft gekürzt' : ''}</span><input class="eingabe" id="bl-evse" value="${esc(v.evse)}" placeholder="z. B. DE*AEG*E00041*001"></label>
      <div class="e-zwei" style="display:flex;gap:8px"><label class="feld" style="flex:1"><span>€/kWh (brutto)</span><input class="eingabe" inputmode="decimal" id="bl-preis" value="${k(v.preis)}"></label>
      <label class="feld" style="flex:1"><span>Startgebühr €</span><input class="eingabe" inputmode="decimal" id="bl-start" value="${k(v.start || '')}" placeholder="0"></label></div>
      <label class="feld"><span>Datum</span><input class="eingabe" type="date" id="bl-datum" value="${esc(v.datum)}"></label>
      <button class="btn primaer" id="bl-teilen" style="width:100%;margin-top:8px">💾🌍 Speichern und mit anderen teilen</button>
      <button class="btn glasknopf" id="bl-mir" style="width:100%;margin-top:8px">Nur für mich speichern</button>
      <p class="unter">Geteilt werden nur diese Angaben, nicht der Beleg. Übernommen wird ein Preis, sobald ein zweiter Nutzer denselben meldet.</p>`);
    const wert = () => {
      const z = id => { const x = parseFloat(String(sh.querySelector(id).value).replace(',', '.')); return isNaN(x) ? null : x; };
      const p = { karte: sh.querySelector('#bl-karte').value, betreiber: sh.querySelector('#bl-betr').value.trim(), evse: sh.querySelector('#bl-evse').value.trim().toUpperCase(),
        preis: z('#bl-preis'), start: z('#bl-start') || 0, datum: sh.querySelector('#bl-datum').value, land: (sh.querySelector('#bl-evse').value.slice(0, 2).toUpperCase().match(/^[A-Z]{2}$/) || ['DE'])[0] };
      if (p.karte) merken.schreiben(p.karte);
      if (!p.karte) { T.ui.toast('Bitte wählen, für welche Ladekarte bzw. App der Preis gilt'); return null; }
      if (!p.preis || p.preis < 0.2 || p.preis > 1.5) { T.ui.toast('Bitte einen Preis zwischen 0,20 und 1,50 €/kWh eintragen'); return null; }
      if (!p.betreiber && !p.evse) { T.ui.toast('Bitte Betreiber oder Ladepunkt-Nummer angeben'); return null; }
      return p;
    };
    /* für mich speichern (Kartenpreise); gibt true zurück, wenn gespeichert */
    async function mir(p) {
      if (p.karte === ADHOC) return false;
      const einst = await T.ha.api('/api/ha_auto/einstellungen');
      if (!einst.admin) return false;
      const liste = (einst.optionen.eigene_preise || []).filter(x => !(x.karte === p.karte && String(x.betreiber).toLowerCase() === p.betreiber.toLowerCase()));
      liste.push({ karte: p.karte, betreiber: p.betreiber, preis: p.preis, start: p.start });
      await T.ha.api('/api/ha_auto/einstellungen', { method: 'POST', body: JSON.stringify({ optionen: { eigene_preise: liste } }) });
      return true;
    }
    sh.querySelector('#bl-teilen').onclick = async () => {
      const p = wert(); if (!p) return;
      let gespeichert = false;
      try { gespeichert = p.betreiber ? await mir(p) : false; } catch (e) { /* teilen geht trotzdem */ }
      try {
        const r = await melden([p], quelle); T.ui.zu();
        T.ui.toast((gespeichert ? 'Gespeichert und ' : '') + (r.github ? 'GitHub-Formular geöffnet' : (gespeichert ? 'geteilt – danke!' : 'Danke, gemeldet!')));
      } catch (e) { T.ui.zu(); T.ui.toast((gespeichert ? 'Gespeichert, aber nicht geteilt: ' : 'Nicht gemeldet: ') + e.message); }
      if (gespeichert && nachSpeichern) nachSpeichern();
    };
    sh.querySelector('#bl-mir').onclick = async () => {
      const p = wert(); if (!p) return;
      if (p.karte === ADHOC) { T.ui.toast('Ad-hoc-Preise lassen sich nur teilen'); return; }
      if (!p.betreiber) { T.ui.toast('Bitte den Betreiber der Säule eintragen'); return; }
      try {
        if (!(await mir(p))) { T.ui.toast('Nur Administratoren können Preise speichern'); return; }
        T.ui.zu(); T.ui.toast('Preis gespeichert'); if (nachSpeichern) nachSpeichern();
      } catch (e) { T.ui.toast('Nicht gespeichert: ' + e.message); }
    };
  }

  T.beleg = { lesen, auswerten, abgleichen, appErkennen, melden, oeffnen, githubLink, ADHOC, get mitWorker() { return !!MELDESTELLE; } };
  if (typeof module !== 'undefined') module.exports = T.beleg;
})(typeof window !== 'undefined' ? (window.T = window.T || {}) : {});
