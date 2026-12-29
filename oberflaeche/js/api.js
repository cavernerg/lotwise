// fetch gegen die eigene API: Fehlerformat (api_formate.md 0), 401 = Anmeldung abgelaufen, kein Netz = nur noch lesen.
export class ApiFehler extends Error {
  constructor(status, f = {}, daten = {}) {
    super(f.code || String(status));
    Object.assign(this, { status, code: f.code || (status === 0 ? 'offline' : 'intern'), grund: f.grund || daten.grund || null,
      text: f.text || '', felder: f.felder || {}, kennung: f.kennung || null, daten });
  }
}
const hoerer = { gesperrt: () => false, abgelaufen: () => {}, offline: () => {}, online: () => {}, bleiben: () => false };
export const beiApi = h => Object.assign(hoerer, h);

// opt: methode, daten (JSON), form (FormData), etag (If-None-Match), antwort (gibt {json, antwort})
// 429 mit Retry-After (api_formate 15): so lange warten und einmal selbst wiederholen (nicht bei Uploads, die regeln das selbst)
export async function api(pfad, opt = {}) {
  try { return await einmal(pfad, opt); }
  catch (e) {
    if (e.status !== 429 || opt.form || opt.keinWiederholen || !(e.warten > 0) || e.warten > 30) throw e;
    await new Promise(r => setTimeout(r, e.warten * 1000));
    return einmal(pfad, opt);
  }
}
// Laufende Anfragen stehen an <html data-anfragen="n">; abgebaut erst nach dem Verarbeiten der Antwort (nächster Takt).
// So sieht man (und jeder Test), wann die Seite ruhig ist.
let laufend = 0;
const anfragenZeigen = () => { if (laufend) document.documentElement.dataset.anfragen = String(laufend); else delete document.documentElement.dataset.anfragen; };
export async function mitlaufen(warten) {
  laufend++; anfragenZeigen();
  try { return await warten; }
  finally { setTimeout(() => { laufend--; anfragenZeigen(); }, 0); }
}
const einmal = (pfad, opt) => mitlaufen(anfrage(pfad, opt));
async function anfrage(pfad, opt) {
  const kopf = { Accept: 'application/json' };
  let body;
  if (opt.daten !== undefined) { kopf['Content-Type'] = 'application/json'; body = JSON.stringify(opt.daten); }
  else if (opt.form) body = opt.form;
  if (opt.etag) kopf['If-None-Match'] = opt.etag;
  let r;
  const methode = opt.methode || (body ? 'POST' : 'GET'), schreibend = methode !== 'GET';
  const zu = schreibend && hoerer.gesperrt();                 // „nur lesen“: nichts geht hinaus
  if (zu) throw new ApiFehler(zu === 'offline' ? 0 : 401, { code: zu });
  try {
    r = await fetch(pfad, { method: methode, headers: kopf, body, credentials: 'same-origin', cache: 'no-cache' });
  } catch (e) {
    hoerer.offline();
    const f = new ApiFehler(0);
    f.lesend = !schreibend;
    f.unklar = schreibend;   // die Anfrage kann angekommen sein, nur die Antwort fehlt
    throw f;
  }
  hoerer.online();
  let json = null;
  if (r.status !== 304 && r.status !== 204) {
    const t = await r.text();
    try { json = t ? JSON.parse(t) : {}; } catch (e) { json = {}; }
  }
  // 401 ohne Inhalt = Sitzung abgelaufen; 401 „anmeldung“ = falsches Passwort (api_formate.md 15)
  if (r.status === 401 && !(json && json.fehler && json.fehler.code === 'anmeldung')) { hoerer.abgelaufen(); throw new ApiFehler(401, { code: 'abgelaufen' }); }
  if (!r.ok && r.status !== 304) {
    const e = new ApiFehler(r.status, json && json.fehler, json || {});
    e.lesend = !schreibend;     // beim Lesen kann nichts geändert sein: fehlerText sagt es dann nicht
    const ra = Number(r.headers.get('Retry-After'));
    if (r.status === 429) { e.code = 'bremse'; e.warten = ra > 0 ? ra : (json && json.fehler && json.fehler.warten) || null; }
    // Antwort nicht in unserem Fehlerformat (z. B. 502/504 vom Proxy nach einer Zeitüberschreitung) bei einer schreibenden
    // Anfrage: der Server kann sie trotzdem ausgeführt haben – also nie „nichts geändert“ behaupten
    else if (schreibend && !(json && json.fehler) && ![401, 413].includes(r.status)) e.unklar = true;
    throw e;
  }
  return opt.antwort ? { json, antwort: r } : json;
}
// Nach dem Abmelden steht in diesem Browser nichts mehr vom Depot: Die Seite verschwindet, bevor die Anmeldung kommt, und jeder andere offene
// Tab erfährt es (nur, dass es geschah). ersetzen: „Zurück“ führt nicht in den eben verlassenen Eintrag. Wartet im Tab noch etwas, das nur dort
// steht, geht er nicht weg, sondern verdeckt alles (bleiben in app.js); fremd: abgemeldet hat sich ein anderer Tab.
const WORT = 'abgemeldet';
let FUNK = null;   // einer je Tab: Über einen zweiten hörte er sich selbst und ginge zweimal zur Anmeldung
export function zurAnmeldung(ziel) {
  document.documentElement.hidden = true;
  location.replace('/anmeldung/' + (ziel ? '?ziel=' + encodeURIComponent(ziel) : ''));
}
export function abschied() {
  if (FUNK) FUNK.postMessage(WORT);
  if (!hoerer.bleiben(false)) zurAnmeldung();
}
export function abschiedBeachten() {
  if ('BroadcastChannel' in window) (FUNK = new BroadcastChannel('lotwise')).onmessage = e => { if (e.data === WORT && !hoerer.bleiben(true)) zurAnmeldung(); };
  // Der Browser holt die Seite mit „Zurück“ aus seinem Speicher, samt allem, was sie zeigte: neu laden, der Server entscheidet
  addEventListener('pageshow', e => { if (e.persisted) { document.documentElement.hidden = true; location.reload(); } });
}
export const sende = (pfad, daten, methode = 'POST') => api(pfad, { methode, daten });
