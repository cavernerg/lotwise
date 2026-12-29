// Der feste Aufbau jeder Frage auf „Belege“ (docs/gestaltung.md, „Fragen in ‚Belege‘“): was in der Quelle steht, was in
// Lotwise eingetragen ist, der Zweifel in einem Satz, dann die Antworten. Alle Arten benutzen diese Teile; eine neue Art gibt nur ihre
// Texte (T.fragen.art) und Antworten (fragen.js) an. Die Angaben leitet der Server ab (`quelle`, `eintrag`; api_formate.md 1.5).
import { el } from '../dom.js';
import { datum, eur, betrag, stk, waehrung, zahlText, zeitpunkt } from '../format.js';
import { T } from '../texte.js';
import { erkl } from '../ui/erklaerung.js';
import { aufklapper, knopf } from '../ui/bausteine.js';
import { belegWeg } from '../ui/beleg.js';
import { zahlFeld } from '../ui/felder.js';
import { schmal } from '../ui/breite.js';

const geldText = (w, wg) => !wg || wg === 'EUR' ? eur(Number(w)) : `${betrag(Number(w))} ${waehrung(wg)}`;
const FORM = { tag: a => datum(a.wert), stueck: a => stk(Number(a.wert)), betrag: a => geldText(a.wert, a.waehrung), art: a => T.art[a.wert] || a.wert,
  kurs: a => el('span', { class: 'kurs' }, `${zahlText(Math.round(Number(a.wert) * 1e4) / 1e4)} ${waehrung(a.waehrung ?? 'EUR')}`.trim()) };
// Der Wert einer Angabe; fehlt er, steht da, warum. Was auf der anderen Seite anders steht, ist markiert und so benannt
function wertEl(a) {
  if (a.wert == null) return el('span', { class: 'muted' }, a.grund);
  const text = (FORM[a.typ] || (x => x.wert))(a);
  if (a.abweichend && a.feld === 'kurs_vorher') return el('mark', null, text);      // „Kurs davor“ steht schon in der Zeile
  return a.abweichend ? [el('mark', null, text), ' ', el('span', { class: 'sub' }, a.grund || T.fragen.weichtAb)] : text;
}
const nameVon = a => a.bezeichnung || T.fragen.angabe[a.feld] || a.feld;
const tabelle = (name, angaben) => el('table', { class: 'felder fr-angaben', 'aria-label': name }, el('tbody', null, angaben.map(a => el('tr', { 'data-feld': a.feld }, el('th', { scope: 'row' }, nameVon(a)), el('td', null, wertEl(a))))));
// ein Beleg: „Beleg ansehen“; mehrere: jeder unter seinem Namen
const belegLinks = doks => doks && doks.length ? el('p', { class: 'klein fr-belege-auf' }, doks.map(d => [belegWeg(d.id, doks.length > 1 ? { text: T.fragen.belegAnsehenName(d.dateiname) } : { von: d.dateiname }), ' '])) : null;

// Buchungen, zu denen die Frage gehören kann (`zu` der Vorschläge), als Angaben: auch, woran man zwei gleiche unterscheidet
export const AEHNLICH_ZEIGEN = 3;
const aehnliche = p => (p.vorschlaege || []).map(v => v.zu).filter(Boolean);
const angabenZu = z => [{ feld: 'art', typ: 'art', wert: z.art }, { feld: 'datum', typ: 'tag', wert: z.datum, abweichend: z.weicht_ab.includes('datum') }, z.stueck != null && { feld: 'stueck', typ: 'stueck', wert: z.stueck, abweichend: z.weicht_ab.includes('stueck') },
  z.netto != null && { feld: 'betrag', typ: 'betrag', wert: Math.abs(Number(z.netto)), abweichend: z.weicht_ab.includes('netto') }, z.depot && { feld: 'depot', typ: 'text', wert: z.depot },
  z.datei ? { feld: 'beleg', typ: 'text', wert: z.datei } : z.erstellt && { feld: 'erfasst', typ: 'text', wert: zeitpunkt(z.erstellt) }].filter(Boolean);

// 2. Quelle: was dort steht, mit dem Weg zum Beleg
export function quelleEl(p) {
  const q = p.quelle;
  if (!q) return null;
  const titel = T.fragen.quelleZu[`${p.art}/${p.unterart}`] || T.fragen.quelle[q.art] || T.fragen.quelle.unbekannt;
  // Nennt der Eintrag seinen Betrag ohne Vorzeichen, steht auch der vom Konto ohne da: Verglichen wird die Höhe
  const zu = aehnliche(p), ab = new Set(zu.flatMap(z => z.weicht_ab)), ZU = { datum: 'buchungstag', stueck: 'stueck', netto: 'betrag' };
  const ohne = zu.length > 0 || (((p.eintrag || {}).eintraege || [])[0] || { angaben: [] }).angaben.some(a => ['endbetrag', 'kaufpreis', 'erloes'].includes(a.feld) && Number(a.wert) > 0);
  const angaben = q.angaben.map(a => ohne && a.feld === 'betrag' && a.wert != null ? { ...a, wert: Math.abs(Number(a.wert)) } : a).map(a => a.wert != null && [...ab].some(f => ZU[f] === a.feld) ? { ...a, abweichend: true } : a);
  return el('section', { class: 'fr-quelle', 'data-quelle': q.art }, el('h3', null, titel), tabelle(titel, angaben), belegLinks(q.dokumente));
}
// 3. In Lotwise: die Buchung, der Bestand, der Kurs oder die frühere Zeile; sonst „Noch nicht eingetragen“
// Mehrere Buchungen tragen eine Nummer; bei einem zweimal gebuchten Beleg steht dabei, welche zählt. rechnung: Darunter folgt eine Rechnung
export function eintragEl(p, rechnung = false) {
  let e = p.eintrag;
  if (!e) return null;
  const zu = e.eintraege.length ? [] : aehnliche(p);
  if (zu.length) e = { eintraege: zu.slice(0, AEHNLICH_ZEIGEN).map(z => ({ angaben: angabenZu(z) })), weitere: Math.max(0, zu.length - AEHNLICH_ZEIGEN) };
  const E = T.fragen.eintrag, zweimal = p.unterart === 'zweimal_gebucht', weg = x => x.angaben.some(a => a.feld === 'stand'), wieder = zweimal && e.eintraege.some(weg);
  const nr = (x, i) => E.nte(i + 1, !zweimal ? null : weg(x) ? E.zurueck : wieder ? E.zaehltWieder : E.zaehlt);
  const eine = (x, i) => e.eintraege.length < 2 ? [tabelle(E.titel, x.angaben), belegLinks(x.dokumente)] : [el('h4', { class: 'fr-nr' }, nr(x, i)), tabelle(nr(x, i), x.angaben.filter(a => !zweimal || a.feld !== 'stand')), belegLinks(x.dokumente)];
  return el('section', { class: 'fr-eintrag' }, el('h3', null, E.titel),
    e.eintraege.length ? e.eintraege.map(eine) : el('p', { class: 'fr-nichts' }, rechnung ? E.rechnet : E.nichts),
    e.weitere ? el('p', { class: 'muted klein' }, T.fragen.eintrag.weitere(e.weitere)) : null);
}
// Am Handy: Was in Quelle und Eintrag gleich ist, steht einmal zugeklappt darunter; offen bleibt, worin sie sich unterscheiden,
// und der Tag des letzten Kurses: Um ihn geht es in der Frage
const TAG = ['datum', 'tag', 'handelstag', 'zahltag', 'buchungstag'], GELD = ['betrag', 'endbetrag', 'kaufpreis', 'erloes'], sorte = f => TAG.includes(f) ? 'tag' : GELD.includes(f) ? 'betrag' : f;
export function gleicheFalten(beide, schluessel) {
  const tab = [...beide.querySelectorAll('.fr-quelle .fr-angaben, .fr-eintrag .fr-angaben')];
  if (!schmal() || tab.length !== 2) return beide;
  const [quelle, eintrag] = tab.map(t => [...t.rows]), wert = z => z.cells[1].textContent.trim();
  const paare = quelle.map(q => [q, q.dataset.feld !== 'letzter_kurs' && !q.querySelector('mark') && eintrag.find(x => !x.querySelector('mark') && sorte(x.dataset.feld) === sorte(q.dataset.feld) && wert(x) === wert(q) && !wert(x).includes('•'))]).filter(p => p[1]);   // Verborgenes sieht immer gleich aus
  if (paare.length < 2) return beide;
  for (const [q] of paare) q.remove();
  const gleich = el('table', { class: 'felder fr-angaben' }, el('tbody', null, paare.map(p => p[1])));
  for (const t of tab) if (!t.rows.length) t.remove();
  return [beide, aufklapper('gleich/' + schluessel, T.fragen.gleich(paare.length), gleich, { class: 'fr-gleich' })];
}
// 4. Der Zweifel in einem Satz; was man dazu wissen muss, am Wort „Warum?“
export const zweifelEl = (satz, mehr) => satz ? el('p', { class: 'pfall-text' }, satz, mehr ? [' ', erkl(T.fragen.warum, mehr)] : null) : null;
// 5. Eine Antwort: ihr Feld, wenn sie eines hat, der Knopf mit dem Ergebnis und höchstens eine kurze Zeile dazu
export const wegEl = (kn, zeile, feld) => el('div', { class: 'fr-weg' }, feld, kn, zeile ? el('p', { class: 'muted klein' }, zeile) : null);
// Eine Antwort, die erst nach einer Wahl geht (Depot, Buchung, Betrag): bis dahin gesperrt, daneben steht der Grund; danach nennt der
// Knopf das Gewählte. an: die Felder, frei: ist gewählt?, name: Aufschrift, grund: Satz (oder ein Element, das ihn schon zeigt)
export function anWahl(kn, { an, frei, name, grund }) {
  if (!kn) return;
  let haupt = kn.classList.contains('haupt');           // hervorgehoben erst, wenn er etwas tut
  const kurz = kn.nextElementSibling, eigen = typeof grund === 'string' ? el('p', { class: 'muted klein', id: 'grund-' + (kn.dataset.antwort || kn.dataset.vorschlag) }, grund) : null, zeile = eigen || grund;
  if (eigen) kn.after(eigen);
  const stand = () => { const ok = !!frei(); if (!kn.disabled) haupt = kn.classList.contains('haupt'); kn.disabled = !ok; kn.classList.toggle('haupt', ok && haupt); zeile.hidden = ok; if (kurz && kurz.tagName === 'P') kurz.hidden = !ok;
    if (ok) kn.removeAttribute('aria-describedby'); else kn.setAttribute('aria-describedby', zeile.id);
    if (name) kn.textContent = name().replace(/ €/g, '\u00a0€'); };
  for (const x of an) for (const was of ['change', 'input']) x.addEventListener(was, stand);
  stand();
}
// Zwei Reihen von Angaben zur selben Sache (Quelle, Eintrag): was unter demselben Feld verschieden ist, ist in beiden markiert
export function gegenueber(a, b) {
  const gleich = (x, y) => x.wert != null && y.wert != null && x.wert !== '' && isFinite(x.wert) && isFinite(y.wert) ? Math.abs(x.wert - y.wert) < (x.typ === 'betrag' ? 0.005 : 1e-6) : String(x.wert) === String(y.wert);
  const mit = (l, andere) => l.map(x => { const y = andere.find(z => z.feld === x.feld); return y ? { ...x, abweichend: !gleich(x, y) } : x; });
  return [mit(a, b), mit(b, a)];
}
// Eine Klärung außerhalb der Fragenliste (Vergleich mit der Bank, Vorschau vor dem Einlesen, „steht schon da“) im Aufbau jeder Frage.
// quelle, eintrag wie vom Server (api_formate 1.5); antworten: [{ id, name, zeile, tun, art, gewaehlt }], das Empfohlene zuerst
export function klaerung({ schluessel, wozu, titel, titelId = null, ebene = 'h3', quelle, eintrag, satz, mehr, antworten, ...props }) {
  return el('section', { ...props, class: ['pfall fr-klaerung', props.class].filter(Boolean).join(' ') }, wozu ? el('p', { class: 'fr-wozu' }, wozu) : null, el(ebene, { class: 'fr-titel', id: titelId }, titel),
    gleicheFalten(el('div', { class: 'fr-beide' }, quelleEl({ quelle }), eintragEl({ eintrag })), schluessel || titel), zweifelEl(satz, mehr),
    el('div', { class: 'fr-antworten' }, antworten.map(a => wegEl(knopf(a.gewaehlt ? T.fragen.gewaehlt(a.name) : a.name, { 'data-schreibt': '', 'data-antwort': a.id, 'aria-pressed': a.gewaehlt == null ? null : String(!!a.gewaehlt), onclick: a.tun }, a.art || ''), a.zeile))));
}
// Ein langer Hinweis: sichtbar ist sein erster Satz, wenn er höchstens 12 Wörter hat (sonst `kurz`), der Rest steht am Wort „Mehr dazu“
export function kuerzen(text, kurz = '') {
  let erster = text, rest = '';
  for (const m of text.matchAll(/[.!?:;](?=\s)/g)) {
    const davor = text.slice(0, m.index);
    if (m[0] === '.' && /(^|[\s(])(\p{L}|\d{1,2}|bzw|ca|Nr)$/u.test(davor)) continue;      // „z. B.“, „10. März“ enden keinen Satz
    erster = davor + (/[:;]/.test(m[0]) ? '.' : m[0]); rest = text.slice(m.index + 1).trim();
    break;
  }
  if (erster.split(/\s+/).length > 12) return [kurz, text];
  return [erster, rest && rest[0].toUpperCase() + rest.slice(1)];
}
export function kurzEl(text, props = {}, kurz = '') {
  const [satz, mehr] = kuerzen(text, kurz);
  return el('p', props, satz, mehr ? [satz ? ' ' : null, erkl(T.fragen.mehrDazu, mehr)] : null);
}
// Die kurze Zeile ist der erste Teilsatz der Erklärung; ist er zu lang, steht er nur unter „Was machen die Antworten?“
export function kurzeZeile(hilfe) {
  const text = String(hilfe || ''), m = text.match(/^(.*?(?:[^\d\s]|\d{3}))[.;](?:\s|$)/), erster = (m ? m[1] : text).trim();      // „die 1. Buchung“ endet keinen Satz
  return erster && erster.split(/\s+/).length <= 13 ? erster + '.' : '';
}

// Erst das Feld zeigen, beim zweiten Druck speichern; der Knopf sagt dann, was er tut
export const aufdecken = (teil, name, speichern) => e => {
  if (!teil.hidden) { speichern(); return; }
  teil.hidden = false; e.currentTarget.textContent = name;
  const i = teil.querySelector('input,select'); if (i) i.focus();
};
// Eigene Eingabe neben den vorgeschlagenen Werten, aus `eigene` des Servers: {Antwort: {feld, tun}}. senden(antwort, werte)
const heute = () => { const t = new Date(); return [t.getFullYear(), String(t.getMonth() + 1).padStart(2, '0'), String(t.getDate()).padStart(2, '0')].join('-'); };
export function eigeneFelder(p, senden) {
  return Object.fromEntries((p.eigene || []).map(({ antwort, feld, typ }) => {
    const E = T.fragen.eigen[typ], speichern = () => { if (pruefe()) senden(antwort, { [feld]: lies() }); };
    let lies, pruefe, knoten;
    if (typ === 'tag') {
      const i = el('input', { class: 'feld', type: 'date', name: feld, max: heute(), onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); speichern(); } } });      // ein Datumsfeld schickt ein Formular ohne eigenen Knopf nicht ab
      lies = () => i.value || null; pruefe = () => true; knoten = el('label', null, el('span', null, E.feld), i);      // was fehlt oder nicht geht, sagt der Server am Feld
    } else {
      const z = zahlFeld({ name: feld, label: E.feld, pflicht: true });
      lies = () => z.wert(); knoten = z.knoten;
      pruefe = () => { if (z.lesen().ok) return true; z.input.dataset.beruehrt = '1'; z.pruefe(); z.input.focus(); return false; };
    }
    const form = el('form', { class: 'formular eng', novalidate: true, hidden: true, onsubmit: e => { e.preventDefault(); speichern(); } }, knoten);
    return [antwort, { feld: form, tun: aufdecken(form, E.knopf, speichern) }];
  }));
}
