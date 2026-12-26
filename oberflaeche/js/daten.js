// Geladener Stand im Speicher (nie dauerhaft im Browser): Depot mit ETag, Status, Einstellungen; Listen je Datenstand.
import { api } from './api.js';
import { DepotEngine } from './engine.js';
import { kurseErgaenzen, schnelleRendite } from './rechnen.js';

export let D = null, E = null, STATUS = null, EINST = { verbrauchsfolge: 'fifo' }, geladenUm = null, DEPOTS = [];
let etag = null, cacheStand = null;
const cache = new Map();

let depotLauf = null;
// Zwei Anfragen können sich überholen: Eine ältere Antwort, die später eintrifft, ersetzt den neueren Stand nie
const reihe = () => { let nr = 0, da = 0; return () => { const n = ++nr; return () => n > da && !!(da = n); }; };
const depotReihe = reihe(), statusReihe = reihe();
export function ladeDepot() {
  const dran = depotReihe(), lauf = depotLauf = (async () => {
    const { json, antwort } = await api('/api/depot', { etag, antwort: true });
    if (!dran()) return false;
    if (antwort.status !== 304) {
      D = kurseErgaenzen(json); E = schnelleRendite(DepotEngine(D)); etag = antwort.headers.get('ETag');
    }
    geladenUm = new Date();
    return antwort.status !== 304;
  })();
  return lauf;
}
// Wartet auf das zuletzt begonnene Laden des Depots (auch eines, das währenddessen neu beginnt); ein Fehler zählt als fertig,
// ihn zeigt die Seite selbst
export async function depotBereit() {
  for (let l = depotLauf; ; l = depotLauf) { try { await l; } catch (e) { /* siehe oben */ } if (l === depotLauf) return; }
}
export async function ladeStatus() { const dran = statusReihe(), s = await api('/api/status'); if (dran()) STATUS = s; return STATUS; }
export async function ladeEinstellungen() { EINST = (await api('/api/einstellungen')).einstellungen; return EINST; }
// Namen der Depots (GET /api/depots); ohne die Route bleibt die Liste leer und angezeigt wird die Kennung
async function ladeDepots() {
  try { DEPOTS = (await api('/api/depots')).depots.map(d => ({ id: d.id, name: d.name || d.id })); } catch (e) { DEPOTS = []; }
}
export const depotName = id => (DEPOTS.find(d => d.id === id) || {}).name || id;
// Depots mit Tranchen, in der Reihenfolge der Depotliste
export function depotsMitTranchen() {
  const ids = new Set(D ? D.tranchen.map(t => t.depot) : []);
  return [...DEPOTS.map(d => d.id).filter(id => ids.has(id)), ...[...ids].filter(id => !DEPOTS.some(d => d.id === id))];
}
// Alles gleichzeitig anfragen; depot und rest (Status, Einstellungen, Depotnamen) getrennt, damit eine Seite ohne Depot nicht
// auf das große Depot wartet
export function ladenBeginnen() {
  return { depot: ladeDepot(), rest: Promise.all([ladeStatus(), ladeEinstellungen(), ladeDepots()]) };
}
export async function allesLaden() {
  const l = ladenBeginnen();
  const [neu] = await Promise.all([l.depot, l.rest]);
  return neu;
}
// Neuester bekannter Datenstand (Depot oder Status; der Status kommt meist zuerst), sonst null
export function datenstand() {
  const s = Math.max(D ? D.datenstand : -Infinity, STATUS && STATUS.datenstand != null ? STATUS.datenstand : -Infinity);
  return isFinite(s) ? s : null;
}
// Liste einer GET-Route, gemerkt bis zum nächsten Datenstand. Fehler werden nicht gemerkt.
export function liste(pfad) {
  // vor dem ersten Stand Geholtes (gleichzeitig mit Depot und Status angefragt) gilt für den ersten Stand
  const stand = datenstand();
  if (stand != null && stand !== cacheStand) { if (cacheStand != null) cache.clear(); cacheStand = stand; }
  if (!cache.has(pfad)) cache.set(pfad, api(pfad).catch(e => { cache.delete(pfad); throw e; }));
  return cache.get(pfad);
}
export const vergessen = () => cache.clear();
// Depots zur Wahl, mit Namen (GET /api/depots). Ein Depot kann leer sein: beim ersten Import ist noch nichts gebucht, die
// Liste darf daher nie aus den Buchungen abgeleitet werden. Ohne die Route (ältere Server) nur die Kennungen aus den Zuordnungen.
export async function depotListe() {
  try { return (await liste('/api/depots')).depots.map(d => ({ id: d.id, name: d.name || d.id })); }
  catch (e) {
    if (e.status !== 404) throw e;
    const { zuordnungen } = await liste('/api/einlesen/zuordnungen');
    const ids = [...new Set([...(D ? D.tranchen.map(t => t.depot) : []), ...zuordnungen.filter(z => z.ziel && z.art === 'depot').map(z => z.ziel)])];
    return ids.map(id => ({ id, name: id }));
  }
}
// Kennung mit dem, was sie ist
export const kennungText = k => (/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(k) ? 'ISIN ' : 'WKN ') + k;
export const papier = isin => (D && D.papiere[isin]) || { isin, name: isin, land: '–', art: '–', anlageklasse: '–', branche: null, waehrung: 'EUR' };

// Buchung → Papier und Betrag aus dem geladenen Depot (Dokumentliste kennt nur Buchungs-IDs)
// einmal je geladenem Depot ein Verzeichnis (lange Belegliste: sonst je Zeile ein Lauf über alle Buchungen); die erste Fundstelle gilt
const BUCHUNGEN = new WeakMap();
export function buchungAusDepot(id) {
  if (!D) return null;
  let m = BUCHUNGEN.get(D);
  if (!m) {
    m = new Map();
    const setze = (k, v) => { if (!m.has(k)) m.set(k, v); };
    for (const t of D.tranchen) {
      if (m.has(t.buchung_id)) m.get(t.buchung_id).betrag -= t.einstand ?? 0;      // Übertrag: ein Eingang aus mehreren Käufen
      else setze(t.buchung_id, { isin: t.isin, betrag: -(t.einstand ?? 0), art: t.herkunft, datum: t.eingang || t.datum });
      for (const a of t.abgaenge) setze(a.buchung_id, { isin: t.isin, betrag: a.netto, art: a.art, datum: a.datum });
      for (const e of t.ertraege) setze(e.buchung_id, { isin: t.isin, betrag: e.netto, art: e.typ, datum: e.datum });
    }
    BUCHUNGEN.set(D, m);
  }
  return m.get(id) || null;
}
