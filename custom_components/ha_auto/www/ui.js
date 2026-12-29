/* HA Auto – Oberflächen-Grundlagen: Seitenwechsel, Sheets, Toasts, Profilbild */
'use strict';
(function (T) {
  const $ = s => document.querySelector(s);
  const FOTO = 'ha_auto_foto';
  const esc = s => String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  T.ui = {
    esc, $,
    seite: 'fahrten',
    seiten: {},
    istHandy() { return /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent); },

    zeige(name) {
      this.seite = name;
      document.querySelectorAll('.seite').forEach(s => { s.hidden = s.id !== 's-' + name; });
      document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('aktiv', b.dataset.seite === name));
      if (name !== 'einstellungen') { try { localStorage.setItem('ha_auto_seite', name); } catch (e) { /* */ } }
      const tabs = document.getElementById('tabs'); if (tabs) tabs.classList.toggle('e-aus', name === 'einstellungen');
      this.zeichne(name);
      window.scrollTo({ top: 0 });
    },
    zeichne(name) {
      const s = this.seiten[name || this.seite];
      if (s) s.zeichne($('#s-' + (name || this.seite)));
    },
    alleNeu() { for (const n of Object.keys(this.seiten)) if (!$('#s-' + n).hidden) this.zeichne(n); },

    kopf(titel, unter) {
      return `<header class="kopf"><div><h1>${esc(titel)}</h1>${unter ? `<div class="unter">${unter}</div>` : ''}</div>
        <div class="avatar" data-aktion="profil" style="${this.fotoStil()}" title="Profil"></div></header>`;
    },

    /* Profilbild (Foto des Autos) – bleibt auf diesem Gerät gespeichert */
    foto() { try { return localStorage.getItem(FOTO); } catch (e) { return null; } },
    fotoStil() { const f = this.foto(); return f ? `background-image:url('${f}')` : ''; },
    fotoWaehlen() { const i = $('#foto-input'); i.value = ''; i.click(); },
    async fotoGewaehlt(datei) {
      if (!datei) return;
      const bild = await new Promise((ok, fehler) => { const img = new Image(); img.onload = () => ok(img); img.onerror = fehler; img.src = URL.createObjectURL(datei); });
      const max = 1200, f = Math.min(1, max / Math.max(bild.width, bild.height));
      const c = document.createElement('canvas'); c.width = Math.round(bild.width * f); c.height = Math.round(bild.height * f);
      c.getContext('2d').drawImage(bild, 0, 0, c.width, c.height);
      let url = c.toDataURL('image/jpeg', 0.82);
      if (url.length > 1.6e6) url = c.toDataURL('image/jpeg', 0.6);
      try { localStorage.setItem(FOTO, url); this.toast('Profilbild gespeichert'); }
      catch (e) { this.toast('Bild zu groß zum Speichern'); }
      this.alleNeu();
    },
    fotoLoeschen() { try { localStorage.removeItem(FOTO); } catch (e) { /* */ } this.alleNeu(); },

    profil() {
      const u = T.daten.geladen ? T.daten.fmt.zeit(T.daten.geladen) : '–';
      this.sheet(`<h3>HA Auto</h3><p class="unter">Daten von Home Assistant · zuletzt geladen ${u} Uhr</p>
        <div class="menue">
          ${`<button data-aktion="einstellungen"><span class="ico" style="background:linear-gradient(135deg,#1bbcf1,#0b7fb0)">⚙️</span><span>Einstellungen<small>Fahrzeug, Ladetarife, Fahrtarten, Fahrer, Mail</small></span></button>`}
          <button data-aktion="foto"><span class="ico" style="background:linear-gradient(135deg,#4c8dff,#7a5cff)">📷</span><span>Profilbild wählen<small>Foto deines Autos (bleibt auf diesem Gerät)</small></span></button>
          ${this.foto() ? `<button data-aktion="foto-weg"><span class="ico" style="background:#8e9bb5">✕</span><span>Profilbild entfernen</span></button>` : ''}
          ${window.HAAutoAndroid && window.HAAutoAndroid.serverAendern ? `<button data-aktion="server"><span class="ico" style="background:#8e9bb5">🌐</span><span>Server-Adresse ändern<small>Nur in der Android-App</small></span></button>` : ''}
          <button data-aktion="neu-laden"><span class="ico" style="background:#30d158">↻</span><span>Daten neu laden</span></button>
          <button data-aktion="abmelden"><span class="ico" style="background:#ff375f">⏻</span><span>Abmelden<small>${T.ha.geteilt() ? 'Anmeldung von Home Assistant in diesem Browser – HA bleibt angemeldet' : esc(T.ha.basis.replace(/^https?:\/\//, ''))}</small></span></button>
        </div>`);
    },

    sheet(html) {
      $('#sheet').innerHTML = '<div class="griff"></div>' + html;
      $('#sheet-huelle').hidden = false;
      document.body.style.overflow = 'hidden';
      return $('#sheet');
    },
    zu() { $('#sheet-huelle').hidden = true; $('#sheet').innerHTML = ''; document.body.style.overflow = ''; },

    toast(text, ms = 2600) {
      const t = $('#toast'); t.textContent = text; t.hidden = false;
      clearTimeout(this._tt); this._tt = setTimeout(() => { t.hidden = true; }, ms);
    },

    exportMenue(titel, fn) {
      const s = this.sheet(`<h3>${esc(titel)}</h3><p class="unter">Exportiert die aktuell gefilterten Zeilen.</p>
        <div class="menue">
          <button data-format="xlsx"><span class="ico" style="background:#1d6f42">XLS</span><span>Excel (.xlsx)<small>Microsoft Excel, Google Tabellen, Numbers</small></span></button>
          <button data-format="ods"><span class="ico" style="background:#1e88e5">ODS</span><span>OpenDocument (.ods)<small>LibreOffice / OpenOffice Calc</small></span></button>
          <button data-format="csv"><span class="ico" style="background:#6b7280">CSV</span><span>CSV (.csv)<small>Semikolon-getrennt, UTF-8</small></span></button>
        </div>`);
      s.querySelectorAll('[data-format]').forEach(b => b.onclick = async () => {
        this.zu();
        try { const e = await fn(b.dataset.format); if (e === 'gespeichert') this.toast('Datei gespeichert (Downloads)'); }
        catch (err) { this.toast('Export fehlgeschlagen: ' + err.message); }
      });
    },

    laedt(el) { el.innerHTML = '<div class="laden-spinner"></div>'; }
  };

  /* globale Klicks */
  document.addEventListener('click', async e => {
    const b = e.target.closest('[data-aktion]');
    if (!b) { if (e.target.id === 'sheet-huelle') T.ui.zu(); return; }
    const a = b.dataset.aktion;
    if (a === 'profil') T.ui.profil();
    else if (a === 'einstellungen') T.einstellungen.oeffnen();
    else if (a === 'foto') { T.ui.zu(); T.ui.fotoWaehlen(); }
    else if (a === 'foto-weg') { T.ui.zu(); T.ui.fotoLoeschen(); }
    else if (a === 'neu-laden') { T.ui.zu(); T.start.aktualisieren(true); }
    else if (a === 'abmelden') { T.ui.zu(); T.ha.abmelden(); }
    else if (a === 'server') { T.ui.zu(); window.HAAutoAndroid.serverAendern(); }
    else if (a === 'zu') T.ui.zu();
  });
  document.getElementById('foto-input').addEventListener('change', e => T.ui.fotoGewaehlt(e.target.files[0]));
  document.querySelectorAll('#tabs button').forEach(b => b.addEventListener('click', () => T.ui.zeige(b.dataset.seite)));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') T.ui.zu(); });
})(window.T);

