/* HA Auto – Export als Excel (.xlsx), OpenDocument (.ods) und CSV, ohne externe Bibliotheken */
'use strict';
(function (T) {
  const enc = new TextEncoder();

  /* --- ZIP (unkomprimiert) --- */
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  function crc32(b) { let c = 0xFFFFFFFF; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
  function zip(dateien) { // [{name, text}] -> Blob
    const teile = [], zentral = []; let pos = 0;
    const jetzt = new Date();
    const zeit = (jetzt.getHours() << 11) | (jetzt.getMinutes() << 5) | (jetzt.getSeconds() >> 1);
    const tag = ((jetzt.getFullYear() - 1980) << 9) | ((jetzt.getMonth() + 1) << 5) | jetzt.getDate();
    for (const d of dateien) {
      const name = enc.encode(d.name), daten = typeof d.text === 'string' ? enc.encode(d.text) : d.text, crc = crc32(daten);
      const k = new DataView(new ArrayBuffer(30));
      k.setUint32(0, 0x04034b50, true); k.setUint16(4, 20, true); k.setUint16(6, 0x0800, true); k.setUint16(8, 0, true);
      k.setUint16(10, zeit, true); k.setUint16(12, tag, true); k.setUint32(14, crc, true);
      k.setUint32(18, daten.length, true); k.setUint32(22, daten.length, true); k.setUint16(26, name.length, true); k.setUint16(28, 0, true);
      teile.push(new Uint8Array(k.buffer), name, daten);
      const z = new DataView(new ArrayBuffer(46));
      z.setUint32(0, 0x02014b50, true); z.setUint16(4, 20, true); z.setUint16(6, 20, true); z.setUint16(8, 0x0800, true); z.setUint16(10, 0, true);
      z.setUint16(12, zeit, true); z.setUint16(14, tag, true); z.setUint32(16, crc, true); z.setUint32(20, daten.length, true);
      z.setUint32(24, daten.length, true); z.setUint16(28, name.length, true); z.setUint32(42, pos, true);
      zentral.push(new Uint8Array(z.buffer), name);
      pos += 30 + name.length + daten.length;
    }
    const groesse = zentral.reduce((s, x) => s + x.length, 0);
    const e = new DataView(new ArrayBuffer(22));
    e.setUint32(0, 0x06054b50, true); e.setUint16(8, dateien.length, true); e.setUint16(10, dateien.length, true);
    e.setUint32(12, groesse, true); e.setUint32(16, pos, true);
    return new Blob([...teile, ...zentral, new Uint8Array(e.buffer)]);
  }
  const x = s => String(s === null || s === undefined ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '');
  function spalteName(i) { let s = ''; i++; while (i > 0) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; }

  /* tabelle: {name, spalten:[{titel, typ:'text'|'zahl'|'eur'|'datum', breite}], zeilen:[[...]], summe:{index: wert}} */
  function xlsx(blaetter) {
    const dateien = [];
    const blattXml = blaetter.map((b, bi) => {
      const zeilen = [];
      const kopf = b.spalten.map((s, i) => `<c r="${spalteName(i)}1" t="inlineStr" s="1"><is><t>${x(s.titel)}</t></is></c>`).join('');
      zeilen.push(`<row r="1">${kopf}</row>`);
      const alle = b.zeilen.concat(b.summe ? [b.spalten.map((s, i) => i === 0 ? 'Summe' : (b.summe[i] !== undefined ? b.summe[i] : ''))] : []);
      alle.forEach((z, ri) => {
        const r = ri + 2, fett = b.summe && ri === alle.length - 1;
        const zellen = z.map((w, ci) => {
          const s = b.spalten[ci], ref = spalteName(ci) + r;
          if (w === null || w === undefined || w === '') return '';
          if (s.typ === 'datum' && w instanceof Date) {
            const serial = (Date.UTC(w.getFullYear(), w.getMonth(), w.getDate(), w.getHours(), w.getMinutes()) - Date.UTC(1899, 11, 30)) / 864e5;
            return `<c r="${ref}" s="${fett ? 5 : 2}"><v>${serial}</v></c>`;
          }
          if ((s.typ === 'zahl' || s.typ === 'eur') && typeof w === 'number') return `<c r="${ref}" s="${s.typ === 'eur' ? (fett ? 6 : 3) : (fett ? 7 : 4)}"><v>${w}</v></c>`;
          return `<c r="${ref}" t="inlineStr"${fett ? ' s="1"' : ''}><is><t xml:space="preserve">${x(w)}</t></is></c>`;
        }).join('');
        zeilen.push(`<row r="${r}">${zellen}</row>`);
      });
      const cols = b.spalten.map((s, i) => `<col min="${i + 1}" max="${i + 1}" width="${s.breite || 14}" customWidth="1"/>`).join('');
      const letzte = spalteName(b.spalten.length - 1) + (b.zeilen.length + 1);
      return { name: `xl/worksheets/sheet${bi + 1}.xml`, text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>${cols}</cols><sheetData>${zeilen.join('')}</sheetData><autoFilter ref="A1:${letzte}"/></worksheet>` };
    });
    dateien.push({ name: '[Content_Types].xml', text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>${blaetter.map((b, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('')}</Types>` });
    dateien.push({ name: '_rels/.rels', text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>` });
    dateien.push({ name: 'xl/workbook.xml', text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>${blaetter.map((b, i) => `<sheet name="${x(b.name.slice(0, 31))}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join('')}</sheets><definedNames>${blaetter.map((b, i) => `<definedName name="_xlnm._FilterDatabase" localSheetId="${i}" hidden="1">'${x(b.name.slice(0, 31))}'!$A$1:$${spalteName(b.spalten.length - 1)}$${b.zeilen.length + 1}</definedName>`).join('')}</definedNames></workbook>` });
    dateien.push({ name: 'xl/_rels/workbook.xml.rels', text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${blaetter.map((b, i) => `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join('')}<Relationship Id="rId${blaetter.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>` });
    dateien.push({ name: 'xl/styles.xml', text: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><numFmts count="3"><numFmt numFmtId="164" formatCode="dd.mm.yyyy hh:mm"/><numFmt numFmtId="165" formatCode="#,##0.00 &quot;€&quot;"/><numFmt numFmtId="166" formatCode="#,##0.0"/></numFmts><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFDCE6FF"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="8"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/><xf numFmtId="164" applyNumberFormat="1"/><xf numFmtId="165" applyNumberFormat="1"/><xf numFmtId="166" applyNumberFormat="1"/><xf numFmtId="164" fontId="1" applyNumberFormat="1" applyFont="1"/><xf numFmtId="165" fontId="1" applyNumberFormat="1" applyFont="1"/><xf numFmtId="166" fontId="1" applyNumberFormat="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Standard" xfId="0" builtinId="0"/></cellStyles></styleSheet>` });
    return zip(dateien.concat(blattXml));
  }

  function ods(blaetter) {
    const tab = blaetter.map(b => {
      const kopf = '<table:table-row>' + b.spalten.map(s => `<table:table-cell table:style-name="kopf" office:value-type="string"><text:p>${x(s.titel)}</text:p></table:table-cell>`).join('') + '</table:table-row>';
      const alle = b.zeilen.concat(b.summe ? [b.spalten.map((s, i) => i === 0 ? 'Summe' : (b.summe[i] !== undefined ? b.summe[i] : ''))] : []);
      const zeilen = alle.map(z => '<table:table-row>' + z.map((w, i) => {
        const s = b.spalten[i];
        if (w === null || w === undefined || w === '') return '<table:table-cell/>';
        if (s.typ === 'datum' && w instanceof Date) {
          const iso = `${w.getFullYear()}-${String(w.getMonth() + 1).padStart(2, '0')}-${String(w.getDate()).padStart(2, '0')}T${String(w.getHours()).padStart(2, '0')}:${String(w.getMinutes()).padStart(2, '0')}:00`;
          return `<table:table-cell table:style-name="dt" office:value-type="date" office:date-value="${iso}"><text:p>${x(T.daten.fmt.datum(w) + ' ' + T.daten.fmt.zeit(w))}</text:p></table:table-cell>`;
        }
        if (typeof w === 'number') return s.typ === 'eur'
          ? `<table:table-cell table:style-name="eur" office:value-type="currency" office:currency="EUR" office:value="${w}"><text:p>${x(T.daten.fmt.eur(w))}</text:p></table:table-cell>`
          : `<table:table-cell office:value-type="float" office:value="${w}"><text:p>${w}</text:p></table:table-cell>`;
        return `<table:table-cell office:value-type="string"><text:p>${x(w)}</text:p></table:table-cell>`;
      }).join('') + '</table:table-row>').join('');
      const cols = b.spalten.map((s, i) => `<table:table-column table:style-name="sp${i}"/>`).join('');
      return `<table:table table:name="${x(b.name)}">${cols}${kopf}${zeilen}</table:table>`;
    }).join('');
    const spStile = blaetter[0].spalten.map((s, i) => `<style:style style:name="sp${i}" style:family="table-column"><style:table-column-properties style:column-width="${((s.breite || 14) * 0.21).toFixed(2)}cm"/></style:style>`).join('');
    const inhalt = `<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0" office:version="1.2"><office:automatic-styles>${spStile}<number:date-style style:name="d1"><number:day number:style="long"/><number:text>.</number:text><number:month number:style="long"/><number:text>.</number:text><number:year number:style="long"/><number:text> </number:text><number:hours number:style="long"/><number:text>:</number:text><number:minutes number:style="long"/></number:date-style><number:currency-style style:name="c1"><number:number number:decimal-places="2" number:min-integer-digits="1" number:grouping="true"/><number:text> </number:text><number:currency-symbol>€</number:currency-symbol></number:currency-style><style:style style:name="dt" style:family="table-cell" style:data-style-name="d1"/><style:style style:name="eur" style:family="table-cell" style:data-style-name="c1"/><style:style style:name="kopf" style:family="table-cell"><style:table-cell-properties fo:background-color="#dce6ff"/><style:text-properties fo:font-weight="bold"/></style:style></office:automatic-styles><office:body><office:spreadsheet>${tab}</office:spreadsheet></office:body></office:document-content>`;
    return zip([
      { name: 'mimetype', text: 'application/vnd.oasis.opendocument.spreadsheet' },
      { name: 'META-INF/manifest.xml', text: `<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>` },
      { name: 'content.xml', text: inhalt }
    ]);
  }

  function csv(b) {
    const zelle = (w, s) => {
      if (w === null || w === undefined) return '';
      if (w instanceof Date) w = T.daten.fmt.datum(w) + ' ' + T.daten.fmt.zeit(w);
      else if (typeof w === 'number') w = w.toLocaleString('de-DE', { useGrouping: false, maximumFractionDigits: s.typ === 'eur' ? 2 : 3 });
      w = String(w);
      return /[";\n\r]/.test(w) ? '"' + w.replace(/"/g, '""') + '"' : w;
    };
    const z = [b.spalten.map(s => zelle(s.titel, s)).join(';')].concat(b.zeilen.map(r => r.map((w, i) => zelle(w, b.spalten[i])).join(';')));
    return new Blob(['\uFEFF' + z.join('\r\n') + '\r\n'], { type: 'text/csv;charset=utf-8' });
  }

  async function ausgeben(blob, name, typ) {
    if (window.HAAutoAndroid) { /* in der Android-App: Datei an die App übergeben (speichert in Downloads und bietet Teilen an) */
      const b64 = await new Promise((ok, fehler) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(',')[1]); r.onerror = fehler; r.readAsDataURL(blob); });
      window.HAAutoAndroid.speichern(name, b64, typ);
      return 'android';
    }
    const datei = new File([blob], name, { type: typ });
    if (navigator.canShare && navigator.canShare({ files: [datei] }) && T.ui.istHandy()) {
      try { await navigator.share({ files: [datei], title: name }); return 'geteilt'; } catch (e) { if (e.name === 'AbortError') return 'abgebrochen'; }
    }
    const url = URL.createObjectURL(datei);
    const a = document.createElement('a'); a.href = url; a.download = name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 4000);
    return 'gespeichert';
  }

  T.export = {
    async datei(format, blaetter, basisname) {
      const stempel = new Date().toISOString().slice(0, 10);
      if (format === 'xlsx') return ausgeben(xlsx(blaetter), `${basisname}_${stempel}.xlsx`, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
      if (format === 'ods') return ausgeben(ods(blaetter), `${basisname}_${stempel}.ods`, 'application/vnd.oasis.opendocument.spreadsheet');
      return ausgeben(csv(blaetter[0]), `${basisname}_${stempel}.csv`, 'text/csv');
    },
    ausgeben,
    _test: { xlsx, ods, csv, zip }
  };
})(window.T);
