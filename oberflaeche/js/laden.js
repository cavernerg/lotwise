// Seiten und große Fenster erst laden, wenn sie gebraucht werden: beim Start kommen nur die Grundlage und die Seite der
// Adresse. Über HTTP/2 zählt am Proxy jede gleichzeitige Anfrage (docs/anmeldung.md); tests/oberflaeche/test_start_anfragen.py
// hält die Obergrenze fest. Den Rest holt restLaden() in Paketen hinterher, damit jeder Wechsel sofort geht.
import { mitlaufen } from './api.js';
import { knopf } from './ui/bausteine.js';
import { toast } from './ui/meldung.js';
import { STATUS } from './daten.js';
import { T } from './texte.js';

const HOLEN = {
  uebersicht: () => import('./ansichten/uebersicht.js'), kaeufe: () => import('./ansichten/kaeufe.js'), papier: () => import('./ansichten/papier.js'),
  kauf: () => import('./ansichten/kauf.js'), ertraege: () => import('./ansichten/ertraege.js'), eingabe: () => import('./ansichten/eingabe.js'),
  konto: () => import('./ansichten/konto.js'), ki: () => import('./ansichten/ki.js'), hilfe: () => import('./ansichten/hilfe.js'), meldungen: () => import('./ansichten/meldungen.js'),
  belege: () => import('./ansichten/belege.js'), umsaetze: () => import('./ansichten/umsaetze.js'), einstellungen: () => import('./ansichten/einstellungen.js'),
  hinzufuegen: () => import('./ansichten/hinzufuegen.js'), fragen: () => import('./ansichten/fragen.js'), aktionen: () => import('./ansichten/aktionen.js'),
  kontobuchung: () => import('./ansichten/kontobuchung.js'), charts: () => import('./ansichten/charts.js'), durchsicht: () => import('./ansichten/durchsicht.js'),
};
const DA = {}, LAEUFT = {};
export const geladen = name => DA[name] || null;
// Ein Fehlschlag wird nicht gemerkt (der nächste Aufruf versucht es neu) und nie mit einem Neuladen der Seite beantwortet:
// das entscheidet, wer davor sitzt.
export function lade(name) {
  if (DA[name]) return Promise.resolve(DA[name]);
  return LAEUFT[name] ||= HOLEN[name]().then(m => { DA[name] = m; return m; }).finally(() => { delete LAEUFT[name]; });
}
// Der Rest in Paketen: die Dateien schon holen, während die Zahlen kommen, je Paket so viele, dass mit den Anfragen der Seite nie
// zu viel zugleich offen ist. So ist jede Seite da, bevor jemand sie wählt.
export const REST = [
  ['uebersicht', 'kaeufe', 'papier', 'kauf', 'ertraege', 'aktionen', 'eingabe', 'meldungen', 'kurse_tag', '../ui/diagramme', '../ui/felder', '../ui/maske', '../ui/depotfeld', '../ui/menue', '../zahl'],
  ['belege', 'pruefung', 'vorschlaege', 'papiere', 'splits', 'sicher', 'ablegen', 'zuordnung', '../ordner', 'einstellungen', 'abgleich', 'umsaetze', 'bankkonten', 'einordnen', 'konto'],
  ['../ui/sammel', '../ui/schalter', '../ui/ablage', '../ui/beleg', '../ui/rechnung', '../ui/jahresbild', '../ui/sortieren', 'hinzufuegen', 'hilfe', 'fragen', 'fragebild', 'ki', 'kontobuchung', '../ui/senden'],
  ['charts', 'charts_vergleich', 'durchsicht'],
];
const holen = name => new Promise(fertig => {
  const l = document.createElement('link');
  l.rel = 'modulepreload'; l.href = new URL('./ansichten/' + name + '.js', import.meta.url).href;
  l.onload = l.onerror = () => fertig();
  document.head.append(l);
});
export async function restLaden() {
  for (const paket of REST) await Promise.all(paket.map(holen));
  try { for (const name of Object.keys(HOLEN)) await lade(name); } catch (e) { /* beim Öffnen der Seite noch einmal, dann mit Hinweis */ }
}
// Aufruf in einem Modul, das vielleicht noch fehlt; scheitert das Laden, sagt es eine Meldung mit „Seite neu laden“
export async function mit(name, tun) {
  let m;
  try { m = await mitlaufen(lade(name)); } catch (e) { toast(T.app.teilFehlt, () => location.reload(), T.app.seiteNeu); return undefined; }
  return tun(m);
}
export const eingabeDialog = opt => mit('eingabe', m => m.eingabeDialog(opt));
// Knopf „Melden bei …“ in der Übersicht, an Papier, Kauf, Erträgen, Fragen und Vergleich mit der Bank; ohne Meldungen (abgeschaltet) keiner.
// vor: { arten, ziel?: 'alle' | 'depot' | 'papier' | 'kauf', ziel_id?, fuer?: Name dazu }
export const meldenKnopf = (vor, text = T.meldungen.meldenBei, props = {}) => STATUS && STATUS.meldungen
  ? knopf(text, { class: 'knopf leise mini melden', id: 'meldenBei', 'data-schreibt': '', onclick: () => mit('meldungen', m => m.meldenBei({ ...vor, titel: text.replace(/(?<!wenn) …$/, '') })), ...props }) : null;
