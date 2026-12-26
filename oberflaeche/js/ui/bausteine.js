// Kleine Bausteine: Beträge, Prozente, Prüfzeichen, Marken, Knöpfe, Abschnitte, leere Ansichten, Laden und Fehler.
import { el, ersetze } from '../dom.js';
import { cls, eur, pct } from '../format.js';
import { T } from '../texte.js';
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
// Eine ganze Seite lädt noch: der Satz und graue Bänder, überall gleich
// Ein Teil lädt noch: derselbe Satz ohne Bänder, auch für Vorleseprogramme
export const laedtText = (vor = null, klein = false) => el('p', { class: 'muted' + (klein ? ' klein' : ''), role: 'status' }, vor, T.allg.laedt);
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
// Ein Abschnitt einer Seite: Überschrift, dann der Inhalt; was nur erklärt, steht an der Überschrift. Den Abstand darüber setzt die Klasse.
export const abschnitt = (id, titel, erklaerung, ...inhalt) => el('section', { class: 'abschnitt', 'aria-labelledby': id }, el('h2', { id }, erklaerung ? erkl(titel, erklaerung) : titel), inhalt);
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
