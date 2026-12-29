// Alles Sichtbare steht in der Adresse: #/seite/arg?zr=…&g=…&k=…
import { DIM } from './rechnen.js';
import { T } from './texte.js';

export const STD = { zr: 'seit', f: '', q: '', steuer: '1', div: '1', g: 'papier', sort: 'gewinn', dir: 'ab', ks: '', k: '', sel: '', t: 'pruefen', p: '', b: '', auf: 'land', st: 'alle', pa: '', idx: '', uf: '', pq: '', li: 'papier', ma: '', wa: '', hl: '' };   // ks: Reihenfolge der Käufe auf der Seite eines Papiers; uf: Filter der Seite Konten (ansichten/umsaetze.js)
// Seite Charts, Reiter „Vergleich“: li was eine Linie ist (papier, kauf, land, branche, region), ma „eur“ für Euro statt Prozent, wa die angehakten Linien (wahlLesen),
// hl die ausgewählte Linie. Wer li ändert, leert wa und hl: Die Schlüssel der Linien sind dann andere.
export let R = { seite: 'uebersicht', arg: '' }, S = { ...STD };
// Einstellungen: ein Reiter je Adresse (#/einstellungen/<reiter>). Sprungmarken (und Verweise auf einen Abschnitt) führen auf
// den Reiter, in dem der Abschnitt heute steht; SPRUNG.ziel merkt ihn, bis die Seite dorthin gesprungen ist (ansichten/einstellungen.js).
// '' ist die Adresse ohne Bereich: am Handy die Liste aller Bereiche, am Rechner der erste.
export const REITER = ['', 'depots', 'papiere', 'berechnung', 'benachrichtigungen', 'daten', 'mcp', 'darstellung', 'ueber'];
const ABSCHNITT = { 'h-zuo': 'depots', 'h-folge': 'berechnung', 'h-steuer': 'berechnung', 'h-index': 'berechnung', 'index-wahl': 'berechnung', 'h-kurse-tag': 'papiere', 'h-pap': 'papiere',
  'h-ie': 'daten', 'import-export': 'daten', exportSchutz: 'daten', 'h-import': 'daten', 'h-stand-daten': 'ueber', 'h-version': 'ueber',
  'h-ki': 'mcp', 'h-ki-schl': 'mcp', 'h-ki-prog': 'mcp', 'h-ki-geheim': 'mcp', 'h-ki-verl': 'mcp' };
const WEITERE = { 'h-rech': 'berechnung', 'einst-meldungen': 'benachrichtigungen', 'h-einst-0': 'benachrichtigungen', 'h-einst-5': 'darstellung', 'h-einst-6': 'darstellung', 'h-einst-7': 'ueber' };
export const SPRUNG = { ziel: '' };
// Angaben mit festen Werten: Etwas anderes (ein abgeschnittenes oder von Hand geändertes Lesezeichen) gilt als nicht angegeben. sort, li, ks und idx prüfen
// die Seiten selbst. g: die Merkmale aus rechnen.js (DIM) und jeder Kauf; auf: Merkmale eines Papiers, auch die ohne eigenen Knopf. st
// gilt nur für die Liste aller Belege und wird unten geprüft: Anderswo bleibt es stehen, auch aus einer Adresse von früher (#/abgleich?st=…)
const WERTE = { g: v => v === 'kauf' || Object.hasOwn(DIM, v), auf: v => ['land', 'branche', 'anlageklasse', 'art', 'region', 'waehrung'].includes(v), t: v => ['pruefen', 'alle', 'bank', 'erledigt'].includes(v) };
const gut = (k, v) => Object.hasOwn(STD, k) && (!WERTE[k] || WERTE[k](v));
let zeichnen = () => {};
export const beimWechsel = fn => { zeichnen = fn; };

// Eine verstümmelte Adresse (halbes %-Zeichen) soll nur diese Angabe kosten, nicht die Seite
const dekodiert = t => { try { return [decodeURIComponent(t)]; } catch { return []; } };
export function lesen() {
  const h = location.hash.replace(/^#\/?/, ''), [pfad, qs] = h.split('?'), [seite, arg] = (pfad || '').split('/');
  R = { seite: seite || 'uebersicht', arg: dekodiert(arg || '')[0] || '' };
  S = { ...STD };
  const da = new URLSearchParams(qs || '');
  da.forEach((v, k) => { if (gut(k, v)) S[k] = v; });
  // Weitere Adressen (Lesezeichen, Verweise in Nachrichten) führen ans richtige Ziel und bekommen gleich die übliche Form.
  // „Papiere“ ohne g meint jeden Kauf: mit Filter, Suche, Auswahl oder Reihenfolge bleibt es dabei.
  if (R.seite === 'kaeufe' && !(da.has('g') && gut('g', da.get('g'))) && MIT_G.some(k => da.has(k))) S.g = 'kauf';
  if (R.seite === 'abgleich') { S.t = 'bank'; S.p = ''; umziehen('belege'); }
  if (R.seite === 'belege' && S.t === 'alle' && !Object.hasOwn(T.belege.filter, S.st)) S.st = STD.st;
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
export const seitenLink = (seite, arg = '') => adresse(seite, arg, { k: '', sel: '', p: '', b: '', t: 'pruefen', st: 'alle', pa: '', pq: '', wa: '', hl: '' });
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
  for (const teil of S.f.split(';')) { if (!teil) continue; const [k, v] = teil.split(':'); const l = v ? v.split(',').flatMap(dekodiert) : []; if (l.length) f[k] = l; }
  return f;
}
// Angehakte Linien der Charts als Liste ihrer Schlüssel; null: nichts gewählt, es gilt die Vorgabe; []: alle Häkchen sind weg. Dafür steht
// ein Komma allein: In einem Schlüssel ist es immer verschlüsselt, eine Gruppe kann also nicht so heißen
const KEINE = ',';
export const wahlLesen = () => !S.wa ? null : S.wa === KEINE ? [] : S.wa.split(',').filter(Boolean).flatMap(dekodiert);
export const wahlText = l => !l ? '' : l.length ? l.map(encodeURIComponent).join(',') : KEINE;
// Seiten, die zum ersten Anzeigen das Depot nicht brauchen (ein Kauf braucht es immer)
const OHNE_DEPOT = new Set(['belege', 'konto', 'konten', 'hilfe', 'umsaetze', 'meldung']);
export const brauchtDepot = () => !OHNE_DEPOT.has(R.seite) || !!S.k || (R.seite === 'belege' && S.t === 'bank');
export const filterText =f => Object.entries(f).filter(([, v]) => v.length).map(([k, v]) => k + ':' + v.map(encodeURIComponent).join(',')).join(';');
