"""Prüft eine Kartenpreis-Meldung (GitHub-Issue aus dem Formular) und berechnet community/preise.json neu.

Regeln:
- Ladekarte muss in tarife.json stehen, Betreiber angegeben.
- Preis 0,20–1,50 €/kWh, Startgebühr 0–5 €, höchstens ±50 % neben dem Listenpreis der Karte.
- Je Melder zählt nur seine neueste Meldung für dieselbe Karte, denselben Betreiber und dasselbe Land.
- Übernommen wird ein Preis erst, wenn zwei verschiedene Melder denselben Wert melden (±0,02 €/kWh, ±0,05 € Start).
  Gilt jeweils das neueste solche Paar; der Preis der neueren Meldung wird übernommen.
Der GitHub-Name des Melders wird nicht gespeichert, nur ein gekürzter Hash (um gleiche Melder zu erkennen).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone

WURZEL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TARIFE = os.path.join(WURZEL, "custom_components", "ha_auto", "www", "tarife.json")
MELDUNGEN = os.path.join(WURZEL, "community", "meldungen.json")
PREISE = os.path.join(WURZEL, "community", "preise.json")
FELDER = {"Ladekarte": "karte", "Betreiber der Säule": "betreiber", "Preis in €/kWh": "preis",
          "Startgebühr je Ladevorgang in € (falls vorhanden)": "start", "Land": "land", "Hinweis (optional)": "hinweis",
          "Ladepunkt-Nummer (EVSE-ID)": "evse", "Datum": "datum", "Melder": "melder"}
ADHOC = "Ad-hoc (Zahlung direkt an der Säule)"


def evse_code(nr: str) -> str:
    """„DE*AEG*E00041*001“ bzw. „DEAGEE00041“ → „DE*AEG“."""
    t = re.sub(r"[^A-Z0-9*]", "", str(nr or "").upper())
    teile = t.split("*") if "*" in t else [t[:2], t[2:5]] if len(t) >= 6 else []
    return f"{teile[0]}*{teile[1]}" if len(teile) >= 2 and len(teile[0]) == 2 and teile[1] else ""


def lesen(pfad, standard):
    try:
        with open(pfad, encoding="utf-8") as d:
            return json.load(d)
    except (OSError, ValueError):
        return standard


def schreiben(pfad, daten):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w", encoding="utf-8") as d:
        json.dump(daten, d, ensure_ascii=False, indent=1)
        d.write("\n")


def felder(text: str) -> dict:
    aus = {}
    for block in re.split(r"^### ", text or "", flags=re.M)[1:]:
        kopf, _, rest = block.partition("\n")
        wert = rest.strip()
        if wert == "_No response_":
            wert = ""
        if kopf.strip() in FELDER:
            aus[FELDER[kopf.strip()]] = wert
    return aus


def zahl(text: str) -> float | None:
    t = str(text or "").replace("€", "").replace(",", ".").strip()
    if not t:
        return None
    try:
        return float(re.findall(r"-?\d+(?:\.\d+)?", t)[0])
    except (IndexError, ValueError):
        return None


def norm(betreiber: str) -> str:
    return re.sub(r"\s+", " ", betreiber.lower().replace("-", " ")).strip()


def pruefen(m: dict, tarife: dict) -> str | None:
    karte = next((t for t in tarife.get("tarife", []) if t.get("name") == m.get("karte")), None)
    if karte is None and m.get("karte") != ADHOC:
        return "Diese Ladekarte ist nicht in der Tarifliste."
    if (not m.get("betreiber") and not m.get("evse_code")) or len(m.get("betreiber") or "") > 80:
        return "Bitte den Betreiber der Säule oder die Ladepunkt-Nummer angeben."
    p, s = m.get("preis"), m.get("start") or 0
    if p is None or not 0.20 <= p <= 1.50:
        return "Der Preis muss zwischen 0,20 und 1,50 €/kWh liegen."
    if not 0 <= s <= 5:
        return "Die Startgebühr muss zwischen 0 und 5 € liegen."
    werte = [x for x in (karte.get("eigen"), *(karte.get("fremd") or [])) if isinstance(x, (int, float))] if karte else []
    if werte and not (min(werte) * 0.5 <= p <= max(werte) * 1.5):
        return (f"Der Preis weicht mehr als 50 % vom Listenpreis der Karte ab "
                f"({min(werte):.2f}–{max(werte):.2f} €/kWh).".replace(".", ","))
    return None


def berechnen(meldungen: list[dict]) -> list[dict]:
    gruppen: dict[tuple, dict] = {}
    for m in sorted(meldungen, key=lambda x: x["zeit"]):
        k = (m["karte"], m.get("evse_code") or norm(m["betreiber"]), m.get("land") or "DE")
        gruppen.setdefault(k, {})[m["wer"]] = m          # je Melder nur die neueste
    preise = []
    for (karte, _, land), je_melder in gruppen.items():
        liste = sorted(je_melder.values(), key=lambda x: x["zeit"], reverse=True)
        treffer = None
        for i, a in enumerate(liste):
            for b in liste[i + 1:]:
                if abs(a["preis"] - b["preis"]) <= 0.02 and abs((a.get("start") or 0) - (b.get("start") or 0)) <= 0.05:
                    treffer = (a, b)
                    break
            if treffer:
                break
        if not treffer:
            continue
        a = treffer[0]
        gleich = sum(1 for x in liste if abs(x["preis"] - a["preis"]) <= 0.02)
        betreiber = next((x["betreiber"] for x in liste if x.get("betreiber")), "") or a.get("evse_code", "")
        preise.append({"karte": karte, "betreiber": betreiber, "evse_code": a.get("evse_code", ""), "land": land,
                       "preis": a["preis"], "start": a.get("start") or 0, "datum": a.get("datum") or a["zeit"][:10],
                       "meldungen": gleich, "adhoc": karte == ADHOC})
    preise.sort(key=lambda x: (x["karte"], norm(x["betreiber"] or x["evse_code"])))
    return preise


def main() -> None:
    tarife = lesen(TARIFE, {"tarife": []})
    f = felder(os.environ.get("ISSUE_BODY", ""))
    autor = os.environ.get("ISSUE_AUTOR", "")
    # Meldungen über den Cloudflare-Worker kommen alle vom Konto des Repository-Eigentümers; nur dann zählt das Feld „Melder“
    vom_worker = autor and autor == os.environ.get("GITHUB_REPOSITORY_OWNER") and re.fullmatch(r"[0-9a-f]{12}", f.get("melder", "") or "")
    m = {"nr": int(os.environ.get("ISSUE_NUMMER", "0") or 0),
         "wer": ("w" + f["melder"]) if vom_worker else hashlib.sha256(autor.encode()).hexdigest()[:12],
         "zeit": os.environ.get("ISSUE_ZEIT") or datetime.now(timezone.utc).isoformat(),
         "karte": f.get("karte", ""), "betreiber": re.sub(r"\s+", " ", f.get("betreiber", "")).strip(),
         "preis": zahl(f.get("preis")), "start": zahl(f.get("start")) or 0,
         "land": (re.sub(r"[^A-Za-z]", "", f.get("land", "")).upper()[:2] or "DE"),
         "evse_code": evse_code(f.get("evse", "")),
         "datum": f.get("datum", "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f.get("datum", "") or "") else ""}
    fehler = pruefen(m, tarife)
    meldungen = lesen(MELDUNGEN, [])
    if fehler:
        antwort = f"❌ Nicht übernommen: {fehler}\n\nDu kannst eine neue Meldung mit korrigierten Werten anlegen."
    else:
        meldungen = [x for x in meldungen if x.get("nr") != m["nr"]] + [m]   # bearbeitetes Issue ersetzt seine Meldung
        schreiben(MELDUNGEN, meldungen)
        preise = berechnen(meldungen)
        schreiben(PREISE, {"stand": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "hinweis": "Von HA-Auto-Nutzern gemeldete Kartenpreise (AC). Ohne Gewähr.", "preise": preise})
        k = (m["karte"], m["evse_code"] or norm(m["betreiber"]), m["land"])
        drin = next((p for p in preise if (p["karte"], p.get("evse_code") or norm(p["betreiber"]), p["land"]) == k), None)
        wert = f"{m['preis']:.2f} €/kWh".replace(".", ",")
        if drin and abs(drin["preis"] - m["preis"]) <= 0.02:
            antwort = (f"✅ Danke! {m['karte']} bei {m['betreiber'] or m['evse_code']}: {wert} ist jetzt für alle HA-Auto-Nutzer übernommen "
                       f"({drin['meldungen']} gleiche Meldungen). HA Auto lädt die Preise einmal am Tag.")
        else:
            antwort = (f"📝 Danke! {m['karte']} bei {m['betreiber'] or m['evse_code']}: {wert} ist gespeichert. Übernommen wird der Preis, "
                       "sobald ein zweiter Nutzer denselben Wert meldet.")
    with open(os.path.join(WURZEL, "antwort.md"), "w", encoding="utf-8") as d:
        d.write(antwort + "\n")
    print(antwort)


if __name__ == "__main__":
    main()
