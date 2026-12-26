// Alles Sichtbare steht in der Adresse: #/seite/arg?zr=…&g=…&k=…
export const STD = { zr: 'seit', f: '', q: '', steuer: '1', div: '1', g: 'papier', sort: 'gewinn', dir: 'ab', ks: '', k: '', sel: '', t: 'pruefen', p: '', b: '', auf: 'land', st: 'alle', pa: '', idx: '', uf: '', pq: '' };   // ks: Reihenfolge der Käufe auf der Seite eines Papiers; uf: Filter der Seite Bankkonto (ansichten/umsaetze.js)
export let R = { seite: 'uebersicht', arg: '' }, S = { ...STD };
// Einstellungen: ein Reiter je Adresse (#/einstellungen/<reiter>). Sprungmarken (und Verweise auf einen Abschnitt) führen auf
// den Reiter, in dem der Abschnitt heute steht; SPRUNG.ziel merkt ihn, bis die Seite dorthin gesprungen ist (ansichten/einstellungen.js).
// '' ist die Adresse ohne Bereich: am Handy die Liste aller Bereiche, am Rechner der erste.
export const REITER = ['', 'depots', 'papiere', 'berechnung', 'benachrichtigungen', 'daten', 'mcp', 'darstellung', 'ueber'];
const ABSCHNITT = { 'h-zuo': 'depots', 'h-folge': 'berechnung', 'h-steuer': 'berechnung', 'h-index': 'berechnung', 'index-wahl': 'berechnung', 'h-kurse-tag': 'papiere', 'h-pap': 'papiere',
  'h-ie': 'daten', 'import-export': 'daten', exportSchutz: 'daten', 'h-import': 'daten', 'h-stand-daten': 'ueber',
  'h-ki': 'mcp', 'h-ki-schl': 'mcp', 'h-ki-prog': 'mcp', 'h-ki-geheim': 'mcp', 'h-ki-verl': 'mcp' };
const WEITERE = { 'h-rech': 'berechnung', 'einst-meldungen': 'benachrichtigungen', 'h-einst-0': 'benachrichtigungen', 'h-einst-5': 'darstellung', 'h-einst-6': 'darstellung', 'h-einst-7': 'ueber' };
export const SPRUNG = { ziel: '' };
let zeichnen = () => {};
export const beimWechsel = fn => { zeichnen = fn; };

export function lesen() {
  const h = location.hash.replace(/^#\/?/, ''), [pfad, qs] = h.split('?'), [seite, arg] = (pfad || '').split('/');
  R = { seite: seite || 'uebersicht', arg: decodeURIComponent(arg || '') };
  S = { ...STD };
  const da = new URLSearchParams(qs || '');
  da.forEach((v, k) => { if (k in STD) S[k] = v; });
  // Weitere Adressen (Lesezeichen, Verweise in Nachrichten) führen ans richtige Ziel und bekommen gleich die übliche Form.
  // „Papiere“ ohne g meint jeden Kauf: mit Filter, Suche, Auswahl oder Reihenfolge bleibt es dabei.
  if (R.seite === 'kaeufe' && !da.has('g') && MIT_G.some(k => da.has(k))) S.g = 'kauf';
  if (R.seite === 'abgleich') { S.t = 'bank'; S.p = ''; umziehen('belege'); }
  if (R.seite === 'einstellungen' && ['h-bk', 'bankkonten'].includes(R.arg)) { S.uf = 'a=konten'; umziehen('umsaetze'); }
  if (R.seite === 'ki') umziehen('einstellungen', 'mcp');
  if (R.seite === 'meldungen') umziehen('einstellungen', 'benachrichtigungen');
  if (R.seite !== 'einstellungen') SPRUNG.ziel = '';
  else if (!REITER.includes(R.arg)) { SPRUNG.ziel = R.arg in ABSCHNITT ? R.arg : ''; umziehen('einstellungen', ABSCHNITT[R.arg] || WEITERE[R.arg] || REITER[0]); }
}
const MIT_G = ['f', 'q', 'sel', 'sort', 'dir'];
export function umziehen(seite, arg = '') { R = { seite, arg }; history.replaceState(null, '', adresse()); }
export function adresse(seite = R.seite, arg = R.arg, neu = {}) {
  const s = { ...S, ...neu }, q = new URLSearchParams();
  if (seite === 'abgleich') { seite = 'belege'; s.t = 'bank'; s.p = ''; }   // der Vergleich mit der Bank ist ein Reiter dort
  for (const k in STD) if (s[k] !== STD[k]) q.set(k, s[k]);
  if (seite === 'kaeufe' && MIT_G.some(k => q.has(k))) q.set('g', s.g);     // sonst läse lesen() „jeder Kauf“
  const qs = q.toString().replace(/%3A/g, ':').replace(/%2C/g, ',').replace(/%3B/g, ';');
  return '#/' + seite + (arg ? '/' + encodeURIComponent(arg) : '') + (qs ? '?' + qs : '');
}
export const seitenLink = (seite, arg = '') => adresse(seite, arg, { k: '', sel: '', p: '', b: '', t: 'pruefen', st: 'alle', pa: '', pq: '' });
// Ausgangspunkt ist immer die wirkliche Adresse, nicht der zuletzt gezeichnete Stand: ruft ein spätes Ereignis (Kauf zugeklappt,
// Neuladen fertig) hierher, während ein Seitenwechsel schon läuft, ginge der sonst verloren
export function gehe(neu, ersetzen, seite, arg) {
  lesen();
  const h = adresse(seite ?? R.seite, arg ?? R.arg, neu);
  if (ersetzen || h === location.hash) { history.replaceState(null, '', h); zeichnen(); } else location.hash = h;
}
// Nur merken, ohne neu zu zeichnen (die Seite filtert selbst): so überlebt es Neuladen und „Zurück“
export function merke(neu) { lesen(); history.replaceState(null, '', adresse(R.seite, R.arg, neu)); lesen(); }
export function filterLesen() {
  const f = {};
  for (const teil of S.f.split(';')) { if (!teil) continue; const [k, v] = teil.split(':'); if (v) f[k] = v.split(',').map(decodeURIComponent); }
  return f;
}
// Seiten, die zum ersten Anzeigen das Depot nicht brauchen (ein Kauf braucht es immer)
const OHNE_DEPOT = new Set(['belege', 'konto', 'konten', 'hilfe', 'umsaetze', 'meldung']);
export const brauchtDepot = () => !OHNE_DEPOT.has(R.seite) || !!S.k || (R.seite === 'belege' && S.t === 'bank');
export const filterText =f => Object.entries(f).filter(([, v]) => v.length).map(([k, v]) => k + ':' + v.map(encodeURIComponent).join(',')).join(';');
