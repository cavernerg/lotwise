// Kleine Bausteine: Beträge, Prozente, Prüfzeichen, Marken, Knöpfe, Abschnitte, leere Ansichten, Laden und Fehler.
import { el, ersetze } from '../dom.js';
import { cls, eur, pct } from '../format.js';
import { T } from '../texte.js';
import { R } from '../zustand.js';
import { breiteTabellen, schmal } from './breite.js';
import { erkl } from './erklaerung.js';

export const B = (v, dez = 2, plus = false) => el('span', { class: 'eur num' }, eur(v, dez, plus));
export const BF = (v, dez = 2) => el('span', { class: 'eur num ' + cls(v) }, eur(v, dez, true));
export const PF = v => el('span', { class: 'num ' + cls(v) }, pct(v));
export const leer = () => el('span', { class: 'muted' }, '–');
// Jahresrendite: unter einem Jahr nicht als Zahl; die Erklärung nennt den hochgerechneten Wert
export function paEl(g, pa) {
  if (g.tage < 365) return erkl(T.bau.paKurz, T.bau.paKurzTitel(pct(pa)));
  return PF(pa);
}
const ZEICHEN = { ok: '✓', ca: 'i', of: '!', fe: '×', ha: '✎' };
export const haken = (art, titel) => el('span', { class: 'haken ' + art, role: 'img', 'aria-label': titel }, ZEICHEN[art]);
export const marke = (art, text) => el('span', { class: 'marke-s ' + art }, text);
// Das Eurozeichen bleibt beim Umbruch am Betrag
export const knopf = (text, props = {}, art = '') => el('button', { type: 'button', class: ('knopf ' + art).trim(), ...props }, typeof text === 'string' ? text.replace(/ €/g, '\u00a0€') : text);
// Ein Teil lädt noch: nur der Satz, auch für Vorleseprogramme
export const laedtText = (vor = null, klein = false) => el('p', { class: 'muted' + (klein ? ' klein' : ''), role: 'status' }, vor, T.allg.laedt);
// Eine ganze Seite lädt noch: der Satz und drei leere Kacheln, überall gleich
export const laedtBaender = () => el('div', { class: 'geruest', role: 'status' }, el('p', { class: 'muted' }, T.allg.laedt), [0, 1, 2].map(() => el('div', { class: 'geruest-band', 'aria-hidden': 'true' })));
// Lange Liste: „Alle 71 zeigen“ und zurück „Weniger zeigen“
export const mehrKnopf = (offen, text, auf, zu, props = {}) => knopf(offen ? T.zeigen.weniger : text, { onclick: offen ? zu : auf, ...props });
export const linkKnopf = (text, href, art = '') => el('a', { class: ('knopf ' + art).trim(), href }, text);
// Hinweise im Inhalt, genau zwei Formen. (b) Etwas ist geschehen oder gestört: blauer Kasten mit Zeichen, Satz und höchstens zwei Knöpfen
export function hinweis(art, zeichen, titel, inhalt, knoepfe, props = {}) {
  return el('div', { class: ('hinweis ' + art).trim(), role: 'note', ...props }, haken(zeichen, titel), el('div', null, inhalt), knoepfe && knoepfe.length ? el('div', { class: 'knopfreihe' }, knoepfe) : null);
}
// (a) Etwas fehlt, du kannst es nachtragen: gelbes Wort (die lange Erklärung steht am Wort), ein Satz mit der Folge, dahinter der Weg,
// höchstens zwei: ein Verweis führt zu einer anderen Stelle, ein gewöhnlicher Knopf öffnet ein Fenster
export const nachtragen = (wort, erklaerung, folge, wege = [], props = {}) => el('div', { class: 'fehlt', role: 'note', ...props },
  el('p', null, el('mark', null, erklaerung ? erkl(wort, erklaerung) : wort), ' ', folge), wege);
// Umschalter für wenige Werte: punkte [[wert, text]], gewaehlt, waehlen(wert)
export const segment = (name, punkte, gewaehlt, waehlen, klasse = '') => el('div', { class: ('segment pillen ' + klasse).trim(), role: 'group', 'aria-label': name },
  punkte.map(([w, t]) => el('button', { type: 'button', 'aria-pressed': String(w === gewaehlt), onclick: () => waehlen(w) }, t)));
// Reiter als Verweise: punkte [{ k, text, href, zahl }]; zahl: offene Fragen im Textmarker. Am Handy seitlich verschiebbar.
export const reiter = (name, punkte, gewaehlt) => el('nav', { class: 'reiter', 'aria-label': name },
  punkte.map(p => el('a', { href: p.href, 'aria-current': p.k === gewaehlt ? 'page' : null }, p.text, p.zahl ? el('span', { class: 'zahl' }, String(p.zahl)) : null)));
// ---------- Kacheln (docs/gestaltung.md, Abschnitt 5) ----------
// Eine Kachel: Überschrift mit ihrer Erklärung, dann der Inhalt.
//   daneben   höchstens eins, rechts neben der Überschrift: ein Link, ein Knopf oder ein Umschalter; sonst null
//   inhalt    ein Element, ein Text oder eine Liste davon. Tabellen (table.t, auch in .tab-scroll) und Bandlisten gehen von selbst bis an den
//             Rand, wenn sie unmittelbar in der Kachel stehen oder in einem Kasten der Klasse k-rand, der erst später gefüllt wird
//   stumm     die Überschrift hören nur Vorleseprogramme: Die Seite hat nur diese Kachel, und die h1 sagt schon, worum es geht
//   klasse    eine Klasse der Seite dazu
// Nur am Handy und nur auf Übersicht, Papierseite und „Dividenden & Zinsen“ (docs/gestaltung.md, Abschnitt 11):
//   klapp     'zu' oder 'auf': Die Kachel lässt sich auf- und zuklappen und ist anfangs so; ohne klapp ist sie immer offen und hat keinen Pfeil.
//             titel ist dann ein Text, und die Erklärung entfällt an der Überschrift: Sie hängt mit erkl() am Wort in der Kernzeile
//   kern      Kernzeile: [el('b', null, Zahl), ' höchstens sechs Wörter']; bleibt stehen, wenn die Kachel offen ist
//   gelb      Offenes mit seinem Weg; zu sehen, solange die Kachel zu ist
export function kachel(id, titel, erklaerung, daneben, inhalt, { stumm = false, klasse = '', klapp = null, kern = null, gelb = null } = {}) {
  if (klapp && schmal()) return klappKachel(id, titel, daneben, inhalt, { klasse, klapp, kern, gelb });
  return el('section', { class: ('kachel ' + klasse).trim(), 'aria-labelledby': id },
    el('div', { class: 'k-kopf' + (stumm ? ' vh' : '') }, el('h2', { id }, erklaerung ? erkl(titel, erklaerung) : titel), daneben), el('div', { class: 'k-inhalt' }, inhalt));
}
// Welche Kacheln am Handy offen sind, je Gerät und Seite: { 'papier/h-pv': true }. Gemerkt wird nur auf oder zu, nie eine Zahl.
const OFFEN_SCHLUESSEL = 'lotwise.kacheln';
const gemerkt = () => { try { const o = JSON.parse(localStorage.getItem(OFFEN_SCHLUESSEL)); return o && typeof o === 'object' ? o : {}; } catch (e) { return {}; } };
const OFFEN = gemerkt();
const KLAPPT = new WeakMap();   // Inhalt einer zuklappbaren Kachel → { zeige(auf), stelle(auf): auch gemerkt, wartet: was beim ersten Aufklappen zu zeichnen ist }
function klappKachel(id, titel, daneben, inhalt, { klasse, klapp, kern, gelb }) {
  const schluessel = R.seite + '/' + id, innen = el('div', { class: 'k-inhalt', id: id + '-inhalt' }, daneben ? el('div', { class: 'k-daneben' }, daneben) : null, inhalt);
  const b = el('button', { type: 'button', class: 'k-knopf', 'aria-controls': innen.id, onclick: () => { merkeOffen(schluessel, innen.hidden); stelle(innen.hidden); } }, el('span', null, titel));
  const offenes = gelb ? el('div', { class: 'k-gelb' }, gelb) : null, wartet = [];
  const stelle = auf => {
    b.setAttribute('aria-expanded', String(auf)); innen.hidden = !auf;
    if (offenes) offenes.hidden = auf;
    if (auf && innen.isConnected) { for (const fn of wartet.splice(0)) fn(); breiteTabellen(); }
  };
  stelle(OFFEN[schluessel] ?? klapp === 'auf');
  KLAPPT.set(innen, { zeige: stelle, stelle: auf => { merkeOffen(schluessel, auf); stelle(auf); }, wartet });
  return el('section', { class: ('kachel ' + klasse).trim(), 'aria-labelledby': id },
    el('div', { class: 'k-klappt' }, el('h2', { id }, b), kern ? el('p', { class: 'k-kern' }, kern) : null, offenes), innen);
}
// Nur diese eine Kachel ändern: Ein anderer Tab hat inzwischen vielleicht seine gemerkt
function merkeOffen(schluessel, auf) { OFFEN[schluessel] = auf; try { localStorage.setItem(OFFEN_SCHLUESSEL, JSON.stringify({ ...gemerkt(), [schluessel]: auf })); } catch (e) { /* ohne Speicher: bis zum Neuladen */ } }
// Ein Bild braucht seine Breite: gleich zeichnen, in einer zugeklappten Kachel erst beim Aufklappen. Nach dem Einsetzen in die Seite aufrufen
export function sobaldOffen(box, zeichnen) {
  const innen = box.closest('.k-inhalt[hidden]');
  if (innen) KLAPPT.get(innen).wartet.push(() => zeichnen(box)); else zeichnen(box);
}
// Auf Papier steht jede Kachel offen, mit ihrem Bild; danach ist wieder zu, was zu war. Gemerkt wird davon nichts
let FUER_DRUCK = [];
if (typeof addEventListener === 'function') {
  addEventListener('beforeprint', () => { FUER_DRUCK = [...document.querySelectorAll('#seite .k-inhalt[hidden]')]; for (const k of FUER_DRUCK) KLAPPT.get(k).zeige(true); });
  addEventListener('afterprint', () => { for (const k of FUER_DRUCK.splice(0)) KLAPPT.get(k).zeige(false); });
}
// Vor jedem Sprung: öffnet die zugeklappte Kachel und die Aufklapper, in denen das Ziel steht. Ist es eine Überschrift oder die Kachel selbst, deren Inhalt
export function zeigeStelle(ziel) {
  const k = ziel.closest('.kachel'), innen = k && k.querySelector(':scope>.k-inhalt[hidden]');
  if (innen) KLAPPT.get(innen).stelle(true);
  for (let d = ziel.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
  return ziel;
}
export const abschnitt = (id, titel, erklaerung, ...inhalt) => kachel(id, titel, erklaerung, null, inhalt);
// Kachel ohne eigene Überschrift, wo der Inhalt sie mitbringt oder ein Name genügt: die Frage, die Liste der Fragen, die Auswahl von Käufen
export const kachelFlaeche = (tag, { class: klasse = '', ...props }, ...inhalt) => el(tag, { class: ('kachel ' + klasse).trim(), ...props }, inhalt);
// Aufklapper für selten Gebrauchtes. Was jemand auf- oder zugeklappt hat, bleibt beim Neuzeichnen und beim Drehen so, bis zum Neuladen.
//   schluessel  unterscheidet ihn von den anderen derselben Seite; gehört er zu einer Frage oder Zeile, steckt deren Nummer darin
//   inhalt      Elemente oder eine Funktion, die sie beim ersten Öffnen baut
//   offen       wie er anfangs ist; kachel: Er ist selbst eine Kachel; alles Weitere (id, class) geht an das Element
const AUFGEKLAPPT = new Map();
export function aufklapper(schluessel, aufschrift, inhalt, { offen = false, kachel: alsKachel = false, class: klasse = '', ...props } = {}) {
  const k = [R.seite, R.arg, schluessel].join('/'), war = AUFGEKLAPPT.get(k) ?? !!offen;
  // gemerkt schon beim Klick: „toggle“ kommt später, dazwischen kann die Seite neu zeichnen
  const d = el('details', { class: ['auf', alsKachel && 'kachel', klasse].filter(Boolean).join(' '), open: war, ...props }, el('summary', { onclick: e => { if (!e.defaultPrevented) AUFGEKLAPPT.set(k, !d.open); } }, aufschrift));
  let da = typeof inhalt !== 'function';
  const fuellen = () => { if (d.open && !da) { da = true; d.append(el('div', null, inhalt())); } };
  if (da) d.append(...el('div', null, inhalt).childNodes);
  d.addEventListener('toggle', () => { if (d.open !== war || AUFGEKLAPPT.has(k)) AUFGEKLAPPT.set(k, d.open); fuellen(); });
  fuellen();
  return d;
}
// Zwei Kacheln nebeneinander, gleich hoch; bis 1180 px Breite untereinander. Fehlt eine (null), nimmt die andere die ganze Breite.
//   art       '' gleich breit, 'links' die linke breiter (1,4 zu 1), 'liste' schmale Liste neben ihrem Inhalt: jede so hoch wie nötig, bis 760 px nebeneinander
export const kachelReihe = (art, links, rechts) => el('div', { class: ('k-reihe ' + (art ? 'k-reihe-' + art : '')).trim() }, links, rechts);
// Es gibt gerade nichts zu zeigen, auf jeder Seite in derselben Form (docs/gestaltung.md, Abschnitt 7). lage:
//   anfang     noch nichts da: titel ohne Punkt, satz, knoepfe [Hauptknopf, höchstens ein zweiter]; wo Dateien hingehören, steht statt
//              der Knöpfe die flaeche (ui/ablage.js) mit denselben Knöpfen
//   treffer    Suche oder Filter passen auf nichts: satz und der Weg zurück (nurSuche: „Suche leeren“, sonst „Filter zurücksetzen“)
//   zeitraum   im Zeitraum liegt nichts: satz und „Seit Kauf zeigen“
//   klein      ein Teil einer Seite: nur der Satz
// Ein Fehler ist nie leer: dafür gibt es ladeFehler (ui/felder.js), kasten() und teil().
export function leereAnsicht(lage, { satz, titel = null, knoepfe = [], flaeche = null, zurueck = null, nurSuche = false, id = null, titelId = null, ebene = 'h2' }) {
  if (lage === 'klein') return el('p', { class: 'leere-ansicht', 'data-lage': lage, id }, satz);
  const weg = { treffer: nurSuche ? T.leer.sucheLeeren : T.filterleiste.zurueck, zeitraum: T.leer.seitKauf }[lage];
  // der Knopf verschwindet mit der leeren Ansicht (oft erst einen Augenblick später): weiter geht es im Suchfeld, sonst am Titel der Seite
  const gehen = () => { zurueck(); weiter(100); };
  const weiter = n => {
    if (reihe[0].isConnected) { if (n) setTimeout(() => weiter(n - 1), 20); return; }
    if (document.activeElement !== document.body) return;
    const ziel = nurSuche && document.querySelector('#seite input[type=search]') || document.querySelector('#seite h1');
    if (ziel) { if (ziel.matches('h1')) ziel.tabIndex = -1; ziel.focus({ preventScroll: true }); }
  };
  const reihe = weg ? [knopf(weg, { onclick: gehen })] : knoepfe.filter(Boolean);
  return el('div', { class: 'leere-ansicht', 'data-lage': lage, id }, titel ? el(ebene, { id: titelId, tabindex: titelId ? '-1' : null }, titel) : null,
    el('p', { role: weg ? 'status' : null }, satz), flaeche || (reihe.length ? el('div', { class: 'knopfreihe' }, reihe) : null));
}
export const fehlerBand = (text, ...knoepfe) => el('div', { class: 'fehlerband', role: 'alert' }, haken('fe', T.meldung.fehler), el('span', null, text), knoepfe);
// Jeder Kasten für sich: scheitert sein Inhalt, steht dort der Fehler mit „Noch einmal“ (und in der Konsole), die übrigen erscheinen
export function kasten(box, fn) {
  try { fn(box); } catch (e) {
    console.error(e);
    const role = box.getAttribute('role'), nochmal = () => { if (role) box.setAttribute('role', role); kasten(box, fn); fokusIn(box); };
    box.removeAttribute('role');                       // in einem Bild (role=img) wären Satz und Knopf für Vorleseprogramme nicht da
    ersetze(box, fehlerBand(T.bau.kastenFehler, knopf(T.meldung.nochEinmal, { onclick: nochmal })));
  }
}
export function teil(fn) {
  try { return fn(); } catch (e) {
    console.error(e);
    const band = fehlerBand(T.bau.kastenFehler, knopf(T.meldung.nochEinmal, { onclick: () => {
      const neu = [...el('div', null, teil(fn)).childNodes];
      band.replaceWith(...neu); fokusIn(neu[0]);
    } }));
    return band;
  }
}
// Nach „Noch einmal“ ist der Knopf weg: der Fokus geht zum neuen Inhalt
function fokusIn(n) {
  if (!(n instanceof Element) || document.activeElement !== document.body) return;
  const ziel = n.querySelector('.fehlerband button') || n;
  if (ziel === n && !n.hasAttribute('tabindex')) n.tabIndex = -1;
  ziel.focus({ preventScroll: true });
}
// Sammelfenster nach einem Schritt: ist schon etwas erledigt, heißt der Knopf daneben „Schließen“ statt „Abbrechen“; ist nichts
// mehr auszuwählen, wird der Hauptknopf ein aktives „Schließen“ und der Knopf daneben entfällt (nichts mehr abzubrechen).
// Nie bleibt ein gesperrter Hauptknopf neben „Abbrechen“ als einziger Ausweg.
// danach: beim Schließen (Knopf oder Esc), wenn etwas erledigt ist, die Seite neu laden – sie zeigt dann den neuen Stand, auch
// wenn ein Nachlauf im Hintergrund weiterging, während das Fenster offen war.
export function fussNachSchritt(daneben, haupt, { erledigt, waehlbar, zu, dlg, danach }) {
  if (erledigt) {
    daneben.textContent = T.akt.schliessen;
    if (dlg && danach) dlg.onclose = () => { dlg.onclose = null; if (dlg.returnValue !== 'ok') danach(); };
  }
  if (waehlbar || !haupt.isConnected) return;
  daneben.remove();
  const k = knopf(T.akt.schliessen, { onclick: zu }, 'haupt');
  haupt.replaceWith(k);
  k.focus();
}
