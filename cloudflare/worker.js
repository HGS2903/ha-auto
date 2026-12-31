/*
 * HA Auto – Preismeldungen ohne GitHub-Konto (Cloudflare Worker)
 *
 * Nimmt Meldungen aus HA Auto entgegen (nur Zahlen und Namen, keine Dateien), prüft sie grob,
 * begrenzt die Anzahl je Absender und legt sie als Issue im Repository ab. Die eigentliche
 * Plausibilitätsprüfung (zwei unabhängige Meldungen usw.) macht danach die GitHub Action.
 *
 * Geheimer Wert (Cloudflare → Worker → Einstellungen → Variablen und Geheimnisse):
 *   GITHUB_TOKEN  – Fine-grained Token, nur für HGS2903/ha-auto, Berechtigung „Issues: Read and write“
 * Optional (normale Variable):
 *   REPO          – Standard „HGS2903/ha-auto“
 *
 * Gespeichert wird nichts im Worker. Die IP-Adresse wird nur gekürzt und gehasht zur Begrenzung genutzt.
 */

const REPO_STANDARD = "HGS2903/ha-auto";
const MAX_JE_STUNDE = 10;          // Meldungen je Absender und Stunde
const MAX_JE_ANFRAGE = 8;          // Einträge in einer Meldung (z. B. mehrere Karten eines Betreibers)

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
  "Access-Control-Max-Age": "86400",
};

function antwort(daten, status = 200) {
  return new Response(JSON.stringify(daten), { status, headers: { "Content-Type": "application/json; charset=utf-8", ...CORS } });
}

async function sha(text) {
  const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, "0")).join("");
}

function text(w, max = 80) {
  return String(w ?? "").replace(/[\u0000-\u001f<>`]/g, " ").replace(/\s+/g, " ").trim().slice(0, max);
}

function zahl(w) {
  const v = parseFloat(String(w ?? "").replace(",", "."));
  return Number.isFinite(v) ? Math.round(v * 10000) / 10000 : null;
}

/* Grobe Prüfung; die genauen Regeln stehen in .github/scripts/kartenpreis.py */
function pruefen(e) {
  const m = {
    art: e.art === "adhoc" ? "adhoc" : "karte",
    karte: text(e.karte, 60),
    betreiber: text(e.betreiber, 80),
    evse: text(e.evse, 40).toUpperCase().replace(/[^A-Z0-9*]/g, ""),
    preis: zahl(e.preis),
    start: zahl(e.start) || 0,
    datum: /^\d{4}-\d{2}-\d{2}$/.test(String(e.datum || "")) ? e.datum : "",
    land: text(e.land || "DE", 2).toUpperCase().replace(/[^A-Z]/g, "") || "DE",
    quelle: ["app", "rechnung", "screenshot", "eingabe"].includes(e.quelle) ? e.quelle : "eingabe",
  };
  if (m.art === "adhoc") m.karte = "Ad-hoc (Zahlung direkt an der Säule)";
  if (!m.karte) return [null, "Ladekarte fehlt"];
  if (!m.betreiber && !m.evse) return [null, "Betreiber oder Ladepunkt-Nummer fehlt"];
  if (m.preis === null || m.preis < 0.2 || m.preis > 1.5) return [null, "Preis muss zwischen 0,20 und 1,50 €/kWh liegen"];
  if (m.start < 0 || m.start > 5) return [null, "Startgebühr muss zwischen 0 und 5 € liegen"];
  if (m.datum) {
    const tage = (Date.now() - Date.parse(m.datum)) / 864e5;
    if (tage < -2 || tage > 400) return [null, "Datum liegt zu weit zurück oder in der Zukunft"];
  }
  return [m, null];
}

/* einfache Begrenzung über den Cache des Rechenzentrums (ohne extra Speicher) */
async function begrenzen(schluessel) {
  const cache = caches.default;
  const url = `https://begrenzung.ha-auto.intern/${schluessel}`;
  const alt = await cache.match(url);
  const n = alt ? parseInt(await alt.text(), 10) || 0 : 0;
  if (n >= MAX_JE_STUNDE) return false;
  await cache.put(url, new Response(String(n + 1), { headers: { "Cache-Control": "max-age=3600" } }));
  return true;
}

function issueText(m, melder) {
  const z = v => (v === null || v === undefined || v === "" ? "_No response_" : String(v));
  const euro = v => String(v).replace(".", ",");
  return [
    "### Ladekarte", "", m.karte, "",
    "### Betreiber der Säule", "", z(m.betreiber), "",
    "### Ladepunkt-Nummer (EVSE-ID)", "", z(m.evse), "",
    "### Preis in €/kWh", "", euro(m.preis), "",
    "### Startgebühr je Ladevorgang in € (falls vorhanden)", "", m.start ? euro(m.start) : "_No response_", "",
    "### Land", "", m.land, "",
    "### Datum", "", z(m.datum), "",
    "### Hinweis (optional)", "", `Gemeldet über HA Auto (${m.quelle})`, "",
    "### Melder", "", melder, "",
  ].join("\n");
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    if (req.method === "GET" && url.pathname === "/") return antwort({ dienst: "HA Auto Preismeldungen", ok: true });
    if (req.method !== "POST" || url.pathname !== "/melden") return antwort({ fehler: "Nicht gefunden" }, 404);
    if (!env.GITHUB_TOKEN) return antwort({ fehler: "Worker noch nicht eingerichtet (GITHUB_TOKEN fehlt)" }, 500);

    let daten;
    try {
      if (Number(req.headers.get("Content-Length") || 0) > 20000) throw new Error("zu groß");
      daten = await req.json();
    } catch {
      return antwort({ fehler: "Ungültige Meldung" }, 400);
    }
    const inst = text(daten.installation, 64);
    if (inst.length < 16) return antwort({ fehler: "Installationskennung fehlt" }, 400);
    const ip = (req.headers.get("CF-Connecting-IP") || "").split(/[.:]/).slice(0, 3).join(".");
    if (!(await begrenzen((await sha("ip|" + ip)).slice(0, 24)))) return antwort({ fehler: "Zu viele Meldungen – bitte später erneut" }, 429);

    const eintraege = (Array.isArray(daten.preise) ? daten.preise : [daten]).slice(0, MAX_JE_ANFRAGE);
    const melder = (await sha("inst|" + inst)).slice(0, 12);
    const repo = env.REPO || REPO_STANDARD;
    const ergebnis = [];
    for (const e of eintraege) {
      const [m, fehler] = pruefen(e || {});
      if (!m) { ergebnis.push({ ok: false, fehler }); continue; }
      const titel = `Kartenpreis: ${m.karte} bei ${m.betreiber || m.evse}`.slice(0, 120);
      const r = await fetch(`https://api.github.com/repos/${repo}/issues`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.GITHUB_TOKEN}`,
          Accept: "application/vnd.github+json",
          "User-Agent": "ha-auto-preismeldungen",
          "X-GitHub-Api-Version": "2022-11-28",
        },
        body: JSON.stringify({ title: titel, body: issueText(m, melder) }),
      });
      if (r.ok) {
        const i = await r.json();
        ergebnis.push({ ok: true, nummer: i.number, url: i.html_url });
      } else {
        ergebnis.push({ ok: false, fehler: `GitHub antwortet ${r.status}` });
      }
    }
    return antwort({ ergebnis }, ergebnis.some(x => x.ok) ? 200 : 422);
  },
};
