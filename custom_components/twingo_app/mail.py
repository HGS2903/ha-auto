"""HA Auto – automatisierte Dokumentation der Fahrtenbücher per Mail.

Versände (Optionen „mail“, siehe konfig.MAIL_STANDARD): Bezeichnung, Fahrtenbücher (oder „_alle“), Intervall
(fahrt, taeglich, woechentlich, monatlich, jaehrlich), Format (csv, xlsx) und Mail-Konto (notify-Entität der SMTP-Integration).

- „nach jeder Fahrt“: beim Event fahrtenbuch_fahrt_eingetragen (Kategorie = Fahrtart) die neueste Fahrt dieses Buchs,
  Text mit allen Angaben, Anhang = vollständige(s) Fahrtenbuch/-bücher.
- Intervalle: täglich um 07:13 für den Vortag, montags für die Vorwoche, am 1. für den Vormonat, am 1.1. für das Vorjahr.
  Nur wenn es im Zeitraum Fahrten gibt.
- Excel: Bei „Alle Fahrtenbücher“ zuerst das Blatt „Alle Fahrten“ (mit Fahrtart in Spalte Kat.), dann ein Blatt je Fahrtart.
  Sonst ein Blatt je gewähltem Buch. Jedes Blatt mit Autofilter und Summe der Distanz. Ohne Fremdbibliothek erzeugt.
"""
from __future__ import annotations

import io
import logging
import os
import time
import zipfile
from datetime import date, datetime, timedelta
from xml.sax.saxutils import escape

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import konfig

_LOGGER = logging.getLogger(__name__)
ALLE = "_alle"
KOPF = ["Datum", "Start", "Ende", "Abfahrt", "Ziel", "Kat.", "Kilometerstand Abfahrt", "Kilometerstand Ankunft",
        "Distanz", "Notiz", "Kosten"]
ORDNER = "ha_auto_mail"


# ---------------------------------------------------------------------- Excel ohne Bibliothek
def _spalte(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _zahl(t):
    try:
        return float(str(t).replace(",", "."))
    except (TypeError, ValueError):
        return None


def xlsx(blaetter: list[tuple[str, list[str], list[list[str]]]]) -> bytes:
    """blaetter = [(Name, Kopf, Zeilen)] → .xlsx (Kopf fett, Autofilter, fixierte Kopfzeile, Summe Distanz)."""
    zahlen = {"Kilometerstand Abfahrt", "Kilometerstand Ankunft", "Distanz", "Kosten"}
    breiten = {"Datum": 11, "Start": 7, "Ende": 7, "Abfahrt": 42, "Ziel": 42, "Kat.": 14, "Kilometerstand Abfahrt": 12,
               "Kilometerstand Ankunft": 12, "Distanz": 9, "Notiz": 50, "Kosten": 9}
    puffer = io.BytesIO()
    z = zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED)
    n = len(blaetter)
    z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
               '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
               + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(n))
               + "</Types>")
    z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
               "</Relationships>")
    namen, gesehen = [], set()
    for name, _, _ in blaetter:
        s = "".join(c for c in name if c not in '[]:*?/\\')[:31] or "Blatt"
        basis, k = s, 2
        while s.lower() in gesehen:
            s = f"{basis[:28]} {k}"
            k += 1
        gesehen.add(s.lower())
        namen.append(s)
    z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
               + "".join(f'<sheet name="{escape(nm)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, nm in enumerate(namen))
               + "</sheets><definedNames>"
               + "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">\'{escape(nm)}\'!$A$1:${_spalte(len(blaetter[i][1]) - 1)}${max(2, len(blaetter[i][2]) + 1)}</definedName>'
                         for i, nm in enumerate(namen))
               + "</definedNames></workbook>")
    z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(n))
               + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
               "</Relationships>")
    z.writestr("xl/styles.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               '<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.00"/></numFmts>'
               '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
               '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
               '<fill><patternFill patternType="solid"><fgColor rgb="FFD7F2FC"/></patternFill></fill></fills>'
               '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
               '<cellXfs count="4"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/>'
               '<xf numFmtId="164" applyNumberFormat="1"/><xf fontId="1" numFmtId="164" applyFont="1" applyNumberFormat="1"/></cellXfs>'
               "</styleSheet>")
    for b, (name, kopf, zeilen) in enumerate(blaetter):
        def zelle(r, c, wert, stil=0, zahl=False):
            ref = f"{_spalte(c)}{r}"
            if zahl and _zahl(wert) is not None:
                return f'<c r="{ref}" s="{stil}"><v>{_zahl(wert)}</v></c>'
            return f'<c r="{ref}" t="inlineStr" s="{stil}"><is><t xml:space="preserve">{escape(str(wert or ""))}</t></is></c>'
        reihen = ["<row r=\"1\">" + "".join(zelle(1, c, k, 1) for c, k in enumerate(kopf)) + "</row>"]
        for r, z_ in enumerate(zeilen, 2):
            reihen.append(f'<row r="{r}">' + "".join(
                zelle(r, c, w, 2 if kopf[c] == "Kosten" else 0, kopf[c] in zahlen) for c, w in enumerate(z_[:len(kopf)])) + "</row>")
        letzte = len(zeilen) + 1
        summe = f'<row r="{letzte + 1}">' + zelle(letzte + 1, 0, "Summe", 1)
        for c, k in enumerate(kopf):
            if k in ("Distanz", "Kosten") and zeilen:
                summe += (f'<c r="{_spalte(c)}{letzte + 1}" s="{3 if k == "Kosten" else 1}"><f>SUM({_spalte(c)}2:{_spalte(c)}{letzte})</f></c>')
        reihen.append(summe + "</row>")
        spalten = "".join(f'<col min="{c + 1}" max="{c + 1}" width="{breiten.get(k, 14)}" customWidth="1"/>' for c, k in enumerate(kopf))
        z.writestr(f"xl/worksheets/sheet{b + 1}.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<sheetViews><sheetView workbookViewId="0"' + (' tabSelected="1"' if b == 0 else "") + '>'
                   '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                   f"<cols>{spalten}</cols><sheetData>{''.join(reihen)}</sheetData>"
                   f'<autoFilter ref="A1:{_spalte(len(kopf) - 1)}{max(2, letzte)}"/></worksheet>')
    z.close()
    return puffer.getvalue()


# ---------------------------------------------------------------------- Versand
class Mailversand:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, "twingo_app_mail")
        self.z: dict = {}
        self._abmelden: list = []
        self._timer = None

    async def starten(self) -> None:
        self.stoppen()
        self.z = await self.store.async_load() or {}
        self.z.setdefault("gemailt", {})
        self.z.setdefault("perioden", {})
        self._abmelden = [
            self.hass.bus.async_listen("fahrtenbuch_fahrt_eingetragen", self._fahrt),
            async_track_time_change(self.hass, self._takt, hour=7, minute=13, second=0),
        ]

    def stoppen(self) -> None:
        for ab in self._abmelden:
            ab()
        self._abmelden = []

    async def _speichern(self) -> None:
        await self.store.async_save(self.z)

    # ---------------------------------------------------------------- Daten
    def _ordner(self) -> str:
        from . import _media  # noqa: PLC0415
        return _media(self.hass)

    def _buecher(self, auswahl: list[str]) -> list[dict]:
        alle = konfig.alle_buecher()
        return alle if ALLE in auswahl else [b for b in alle if b["key"] in auswahl]

    def _zeilen(self, buch: dict) -> list[list[str]]:
        p = os.path.join(self._ordner(), buch["datei"])
        if not os.path.isfile(p):
            return []
        with open(p, encoding="utf-8") as d:
            aus = []
            for z in d.read().split("\n"):
                t = z.split(";")
                if len(t) >= 9 and t[0][:2].isdigit() and len(t[1]) == 5:
                    if len(t) > 11:   # Notiz mit „;“ – Teile wieder zusammenfügen
                        t = t[:9] + [" · ".join(x.strip() for x in t[9:-1] if x.strip())] + [t[-1]]
                    aus.append((t + [""] * 11)[:11])
        return aus

    @staticmethod
    def _beginn(z: list[str]) -> datetime | None:
        try:
            return datetime.strptime(f"{z[0]} {z[1]}", "%d.%m.%Y %H:%M")
        except ValueError:
            return None

    def _anhang(self, auftrag: dict, von: datetime | None, bis: datetime | None, titel: str) -> tuple[str, bytes, str]:
        """(Dateiname, Inhalt, MIME) für die gewählten Bücher im Zeitraum (None = alles)."""
        buecher = self._buecher(auftrag.get("buecher") or [])
        alle_gewaehlt = ALLE in (auftrag.get("buecher") or [])
        teile = []
        for b in buecher:
            zeilen = [z for z in self._zeilen(b)
                      if (von is None or (self._beginn(z) or von) >= von) and (bis is None or (self._beginn(z) or bis) < bis)]
            zeilen.sort(key=lambda z: self._beginn(z) or datetime.min)
            teile.append((b, zeilen))
        stempel = titel.replace(" ", "_").replace(".", "-")
        if auftrag.get("format") == "xlsx":
            blaetter = []
            if alle_gewaehlt or len(teile) > 1:
                gesamt = [z[:5] + [b["name"]] + z[6:] for b, zeilen in teile for z in zeilen]
                gesamt.sort(key=lambda z: self._beginn(z) or datetime.min)
                blaetter.append(("Alle Fahrten", KOPF, gesamt))
            blaetter += [(b["name"], KOPF, zeilen) for b, zeilen in teile]
            return f"HA-Auto_Fahrtenbuch_{stempel}.xlsx", xlsx(blaetter), \
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if len(teile) == 1:
            b, zeilen = teile[0]
            text = ";".join(KOPF) + "\n" + "\n".join(";".join(z) for z in zeilen) + "\n"
            return f"{os.path.splitext(b['datei'])[0]}_{stempel}.csv", text.encode("utf-8"), "text/csv"
        gesamt = [z[:5] + [b["name"]] + z[6:] for b, zeilen in teile for z in zeilen]
        gesamt.sort(key=lambda z: self._beginn(z) or datetime.min)
        text = ";".join(KOPF) + "\n" + "\n".join(";".join(z) for z in gesamt) + "\n"
        return f"HA-Auto_Fahrtenbuch_{stempel}.csv", text.encode("utf-8"), "text/csv"

    def _ablegen(self, name: str, inhalt: bytes) -> str:
        ordner = os.path.join(self._ordner(), ORDNER)
        os.makedirs(ordner, exist_ok=True)
        with open(os.path.join(ordner, name), "wb") as d:
            d.write(inhalt)
        # alte Anhänge (> 30 Tage) aufräumen
        grenze = time.time() - 30 * 86400
        for f in os.listdir(ordner):
            p = os.path.join(ordner, f)
            if os.path.isfile(p) and os.path.getmtime(p) < grenze:
                os.remove(p)
        return f"{ORDNER}/{name}"

    async def _senden(self, auftrag: dict, betreff: str, text: str, anhang: tuple[str, bytes, str] | None,
                      nur_testen: bool = False) -> dict:
        info = {"auftrag": auftrag.get("name"), "an": auftrag.get("dienst"), "betreff": betreff,
                "anhang": anhang[0] if anhang else None, "groesse": len(anhang[1]) if anhang else 0}
        if nur_testen:
            if anhang:
                info["datei"] = await self.hass.async_add_executor_job(self._ablegen, "TEST_" + anhang[0], anhang[1])
            return info
        daten = {"title": betreff, "message": text}
        if anhang:
            pfad = await self.hass.async_add_executor_job(self._ablegen, anhang[0], anhang[1])
            daten["attachments"] = [{"filename": anhang[0], "media_source": {
                "media_content_id": f"media-source://media_source/local/{pfad}", "media_content_type": anhang[2]}}]
        await self.hass.services.async_call("smtp", "send_message", daten, target={"entity_id": auftrag["dienst"]}, blocking=True)
        _LOGGER.info("HA Auto: Mail „%s“ an %s gesendet (%s)", betreff, auftrag.get("dienst"), info["anhang"])
        return info

    # ---------------------------------------------------------------- nach jeder Fahrt
    async def _fahrt(self, event: Event) -> None:
        kat = (event.data or {}).get("kategorie") or "privat"
        await self.nach_fahrt(kat)

    async def nach_fahrt(self, kat: str, nur_testen: bool = False) -> list:
        ergebnisse = []
        for auftrag in konfig.mail_auftraege():
            if auftrag.get("intervall") != "fahrt" or not auftrag.get("dienst"):
                continue
            if ALLE not in (auftrag.get("buecher") or []) and kat not in (auftrag.get("buecher") or []):
                continue
            buch = next((b for b in konfig.alle_buecher() if b["key"] == kat), None)
            if not buch:
                continue
            zeilen = await self.hass.async_add_executor_job(self._zeilen, buch)
            if not zeilen:
                continue
            z = max(zeilen, key=lambda x: self._beginn(x) or datetime.min)
            schluessel = f"{kat}|{z[0]} {z[1]}"
            gemailt = self.z["gemailt"].setdefault(auftrag["name"], [])
            if schluessel in gemailt and not nur_testen:
                continue
            betreff = f"{buch['name']}fahrt {z[0]} {z[1]}" if buch["key"] != "privat" else f"Fahrt {z[0]} {z[1]}"
            text = (f"{buch['name']} am {z[0]}\n\nStart: {z[1]} Uhr, {z[3]}\nEnde: {z[2]} Uhr, {z[4]}\n"
                    f"Kilometerstand: {z[6]} → {z[7]}\nDistanz: {z[8]} km\nNotiz: {z[9]}\n"
                    + (f"Kosten (geschätzt): {z[10]} €\n" if z[10] else "")
                    + "\nIm Anhang das vollständige Fahrtenbuch.\n\n– HA Auto")
            anhang = await self.hass.async_add_executor_job(self._anhang, auftrag, None, None, z[0])
            try:
                ergebnisse.append(await self._senden(auftrag, betreff, text, anhang, nur_testen))
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("HA Auto: Mail „%s“ fehlgeschlagen", betreff)
                ergebnisse.append({"auftrag": auftrag["name"], "fehler": str(err)})
                continue
            if not nur_testen:
                gemailt.append(schluessel)
                self.z["gemailt"][auftrag["name"]] = gemailt[-300:]
        if not nur_testen:
            await self._speichern()
        return ergebnisse

    # ---------------------------------------------------------------- Intervalle
    @staticmethod
    def zeitraum(intervall: str, heute: date) -> tuple[datetime, datetime, str] | None:
        """Abgelaufener Zeitraum, der heute fällig ist: (von, bis, Titel) oder None."""
        h = datetime(heute.year, heute.month, heute.day)
        if intervall == "taeglich":
            v = h - timedelta(days=1)
            return v, h, v.strftime("%d.%m.%Y")
        if intervall == "woechentlich" and heute.weekday() == 0:
            v = h - timedelta(days=7)
            return v, h, f"KW {v.isocalendar()[1]:02d} {v.isocalendar()[0]}"
        if intervall == "monatlich" and heute.day == 1:
            v = (h - timedelta(days=1)).replace(day=1)
            return v, h, v.strftime("%m.%Y")
        if intervall == "jaehrlich" and heute.month == 1 and heute.day == 1:
            v = h.replace(year=h.year - 1)
            return v, h, str(v.year)
        return None

    async def _takt(self, _jetzt=None) -> None:
        await self.periodisch(dt_util.now().date())

    async def periodisch(self, heute: date, nur_testen: bool = False, erzwingen: bool = False) -> list:
        ergebnisse = []
        for auftrag in konfig.mail_auftraege():
            iv = auftrag.get("intervall")
            if iv == "fahrt" or not auftrag.get("dienst"):
                continue
            zr = self.zeitraum(iv, heute)
            if erzwingen and not zr:     # zum Testen: letzten abgeschlossenen Zeitraum nehmen
                for tag in range(0, 400):
                    zr = self.zeitraum(iv, heute - timedelta(days=tag))
                    if zr:
                        break
            if not zr:
                continue
            von, bis, titel = zr
            schluessel = f"{iv}|{titel}"
            if schluessel == self.z["perioden"].get(auftrag["name"]) and not nur_testen:
                continue
            anhang = await self.hass.async_add_executor_job(self._anhang, auftrag, von, bis, titel)
            anzahl = await self.hass.async_add_executor_job(self._anzahl, auftrag, von, bis)
            if not anzahl:
                _LOGGER.info("HA Auto: „%s“ für %s – keine Fahrten, keine Mail", auftrag["name"], titel)
                if not nur_testen:
                    self.z["perioden"][auftrag["name"]] = schluessel
                continue
            buecher = ", ".join(b["name"] for b in self._buecher(auftrag.get("buecher") or []))
            betreff = f"Fahrtenbuch {titel}"
            text = (f"{auftrag['name']}\n\nZeitraum: {titel}\nFahrtenbücher: {buecher}\nFahrten: {anzahl}\n\n"
                    "Im Anhang die Fahrten des Zeitraums.\n\n– HA Auto")
            try:
                ergebnisse.append(await self._senden(auftrag, betreff, text, anhang, nur_testen))
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("HA Auto: Mail „%s“ fehlgeschlagen", betreff)
                ergebnisse.append({"auftrag": auftrag["name"], "fehler": str(err)})
                continue
            if not nur_testen:
                self.z["perioden"][auftrag["name"]] = schluessel
        if not nur_testen:
            await self._speichern()
        return ergebnisse

    def _anzahl(self, auftrag: dict, von: datetime, bis: datetime) -> int:
        return sum(1 for b in self._buecher(auftrag.get("buecher") or []) for z in self._zeilen(b)
                   if (self._beginn(z) or von - timedelta(1)) >= von and (self._beginn(z) or bis) < bis)
