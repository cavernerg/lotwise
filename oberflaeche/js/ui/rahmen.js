// Rahmen: Navigation, „Stand der Zahlen“, Zeitraum, Depotwahl, Filter-Chips, Bänder (Verbindung, Anmeldung, Folge).
import { $, el, ersetze, ikon } from '../dom.js';
import { D, DEPOTS, E, STATUS, EINST, depotName, depotsMitTranchen, geladenUm, papier } from '../daten.js';
import { datum, eur, heute } from '../format.js';
import { alteKurse, geschaetzt, gezaehlt, kurseVom, offenePapiere, ohneKurs, zeitraumMitIndex } from '../rechnen.js';
import { R, S, STD, adresse, filterLesen, filterText, gehe, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { THEMA, ansicht, themaSetzen, versionAusgeblendet } from '../thema.js';
import { haken, hinweis, knopf, leereAnsicht, linkKnopf } from './bausteine.js';
import { filterChip, schildchen, suchChip } from './leiste.js';
import { erkl, erklAn } from './erklaerung.js';
import { toast } from './meldung.js';
import { sperren } from './sperre.js';

export const SEITEN = ['uebersicht', 'kaeufe', 'charts', 'ertraege', 'umsaetze', 'belege', 'einstellungen'];
const MOBIL = ['uebersicht', 'kaeufe', 'ertraege', 'belege', 'mehr'];
const UNTER_MEHR = ['einstellungen', 'konto', 'konten', 'hilfe', 'mehr', 'umsaetze', 'meldungen', 'meldung', 'charts'];

const indexStandard = () => { const ix = (D && D.index) || {}; return D && D.index_standard && ix[D.index_standard] ? D.index_standard : Object.keys(ix)[0]; };
// Gewählter Vergleichsindex: aus der Adresse (nur diese Ansicht), sonst der Standard des Servers (index_standard), sonst der erste
export const indexName = () => {
  const ix = (D && D.index) || {};
  if (S.idx && Object.hasOwn(ix, S.idx)) return S.idx;
  return indexStandard() || null;
};
// Wer angemeldet ist (app.js füllt es aus /api/konto); ohne Konto (Musterdepot) gibt es keinen Namen und kein Abmelden
export const KONTO = { name: '', verwalter: false };
// Eintrag „Mein Konto“, links unten und unter „Mehr“: Symbol und eigener Name. Das Musterdepot ohne Konto zeigt einen erfundenen
const kontoName = () => KONTO.name || (STATUS && STATUS.entwicklung && D && D.muster ? T.konto.musterName : '');
export const kontoInhalt = () => [ikon('person', 20), el('span', { class: 'konto-name' }, kontoName() || T.seiten.konto)];
export const kontoLabel = () => kontoName() ? T.konto.angemeldetAls(kontoName()) : T.seiten.konto;
// Sonne und Mond: die einzige Stelle neben dem Auge, an der ein Symbol ohne Wort steht (docs/gestaltung.md). Gedrückt ist, was gerade gilt.
export function hellDunkel() {
  return el('div', { class: 'hell-dunkel', role: 'group', 'aria-label': T.einst.thema }, [['hell', 'sonne'], ['dunkel', 'mond']].map(([w, symbol]) => {
    const an = ansicht() === w, name = T.app.ansicht[w] + (an && THEMA.wert === 'system' ? T.app.folgtGeraet : '');
    return el('button', { type: 'button', 'data-ansicht': w, 'aria-pressed': String(an), 'aria-label': name, title: name, onclick: () => { themaSetzen(w); dispatchEvent(new Event('lotwise:thema')); } }, ikon(symbol, 20));
  }));
}
// Neuere Version, die auf diesem Gerät nicht ausgeblendet ist, sonst null; der Hinweis steht links unten und am Handy unter „Mehr“
export const neueVersion = () => { const v = STATUS && STATUS.versionspruefung && STATUS.versionspruefung.neu; return v && !versionAusgeblendet(v) ? v : null; };
export const versionLink = () => seitenLink('einstellungen', 'h-version');
// Punkte unter dem eigenen Namen: [Seite, Text]; das Menü links unten und am Handy die Seite „Mehr“ zeigen dieselben
export const kontoPunkte = () => [['konto', T.seiten.konto], ...(KONTO.verwalter ? [['konten', T.seiten.konten]] : []), ['hilfe', T.seiten.hilfe]];
const MIT_GEWINN = new Set(['uebersicht', 'kaeufe', 'papier']);   // dort nennt der Seitenkopf eine abweichende Verkaufsreihenfolge von selbst
export const kopf = (titel, unter, rechts, wahl) => el('header', { class: 'seitenkopf' }, el('div', null, el('h1', null, titel), unter ? el('div', { class: 'unter' }, unter) : null, MIT_GEWINN.has(R.seite) ? rechenHinweis() : null, wahl), rechts ? el('div', { class: 'kopf-rechts' }, rechts) : null);
// „Gerechnet mit: LIFO. Ändern“, nur wenn die Verkaufsreihenfolge von der üblichen abweicht; sonst null
export function rechenHinweis() {
  const folge = (D && D.folge) || EINST.verbrauchsfolge;
  if (!folge || folge === 'fifo') return null;
  return el('p', { class: 'zusatzzeile rechen-hinweis' }, T.rahmen.gerechnetMit, erkl(T.einst.folgeName[folge], T.rahmen.folgeHinweis(T.einst.folgeKurz[folge])), '. ', el('a', { href: seitenLink('einstellungen', 'h-folge') }, T.rahmen.folgeAendern));
}

// Fragen, die eine Antwort brauchen; was sich von selbst löst, zählt nirgends mit
export const offenePruef = () => { const p = (STATUS && STATUS.pruefliste) || {}; return (p.offen || 0) - (p.wartend || 0); };
export const abweichungen = () => (STATUS && STATUS.abgleich && STATUS.abgleich.abweichungen) || 0;

export function navigation() {
  const zahl = { belege: offenePruef() };   // eine Abweichung zur Bank ist dort selbst eine Frage und zählt schon mit
  const akt = R.seite === 'papier' ? 'kaeufe' : R.seite === 'meldung' ? 'einstellungen' : R.seite;
  const punkt = (aktiv, text) => k => el('a', { href: seitenLink(k), 'aria-current': aktiv === k ? 'page' : null, 'aria-keyshortcuts': SEITEN.includes(k) ? String(SEITEN.indexOf(k) + 1) : null,
    'aria-label': T.seiten[k] + (zahl[k] ? ', ' + T.rahmen.offeneFragen(zahl[k]) : '') }, text(k), zahl[k] ? el('span', { class: 'zahl' }, String(zahl[k])) : null);
  for (const a of document.querySelectorAll('.marke>a')) a.href = seitenLink('uebersicht');
  ersetze($('nav'), SEITEN.map(punkt(akt, k => T.seiten[k])));
  // am Handy kurze Namen, vorgelesen wird der volle
  ersetze($('tabbar'), MOBIL.map(punkt(UNTER_MEHR.includes(R.seite) ? 'mehr' : akt, k => T.leiste[k] || T.seiten[k])));
  const hilfe = $('hilfeLink');
  hilfe.textContent = T.seiten.hilfe; hilfe.href = seitenLink('hilfe');
  if (R.seite === 'hilfe') hilfe.setAttribute('aria-current', 'page'); else hilfe.removeAttribute('aria-current');
  const neu = neueVersion(), hinweisNeu = $('versionLink');
  hinweisNeu.hidden = !neu; hinweisNeu.href = versionLink(); hinweisNeu.textContent = neu ? T.app.versionDa(neu) : '';
  // Leiste links, eine Zeile: das Wichtigste aus „Stand der Zahlen“; auf Übersicht und Mehr steht der ganze Stand, die Zahl am Menüpunkt nennt die Fragen
  const l = ['uebersicht', 'mehr'].includes(R.seite) ? [] : vertrauen().filter(v => !v.zahl), v = l.find(x => x.art !== 'ok') || l[0];
  ersetze($('stand'), v ? el('span', null, v.link ? el('a', { href: v.link }, v.was) : v.was) : null);
}

// Link auf einen Kauf (auf der Seite seines Papiers) und auf gefilterte Käufe
const papierVon = id => ((D && D.tranchen.find(t => String(t.id) === String(id))) || {}).isin;
export const kaufLink = (id, isin = papierVon(id)) => adresse(isin ? 'papier' : 'kaeufe', isin || '', { zr: 'seit', f: '', q: '', k: String(id), sel: '' });
const kaeufeLink = f => adresse('kaeufe', '', { zr: 'seit', g: 'kauf', f: filterText(f), q: '', k: '', sel: '' });
// Tranchen ohne Kaufpreis oder Erlös eintragen: eine → gleich der Kauf mit dem Knopf, mehrere → die Liste der offenen
export const offenLink = ids => ids.length === 1 ? kaufLink(ids[0]) : kaeufeLink({ einstand: ['offen'] });
// Was fehlt, steht mit dem Weg zum Eintragen je Seite einmal (OHNE_ID). Der Gewinn der Übersicht sagt es in seiner Erklärung.
export const OHNE_ID = 'ohneKaufpreis';
// Name des Teils, über den Gewinn, Rendite und Index gerechnet sind
export const teilName = os => T.offen.teil(offenePapiere(os).some(p => p.erloes));
// Ein Papier in „Stand der Zahlen“: der Name vor der Nummer
const nennen = isin => { const { name } = D.papiere[isin] || {}; return T.rahmen.papierNennen(name && name !== isin ? name : null, isin); };
// „Stand der Zahlen“: Kursstand, Abgleich, geschätzte und offene Einstände, Prüfliste. gezeigt: nur diese Ergebnisse zählen (Depot, Filter
// und Zeitraum der Übersicht, die Links behalten sie); ohne Angabe alle Käufe.
export function vertrauen(gezeigt) {
  if (!D || !STATUS) return [];
  const l = [], k = STATUS.kurse || {};
  const Dg = gezeigt ? { ...D, tranchen: gezeigt.map(r => r.t) } : D, hier = gezeigt ? { f: filterLesen(), zr: S.zr, q: S.q } : {};
  const kaeufeLink = f => adresse('kaeufe', '', { zr: 'seit', g: 'kauf', q: '', k: '', sel: '', ...hier, f: filterText({ ...hier.f, ...f }) });
  const alt = alteKurse(Dg), bis = kurseVom(D, k.bis);
  // Schlusskurse: ist der letzte Kurs nicht von heute, kommen die heutigen erst mit dem nächtlichen Kurslauf (die Bank zeigt laufende Kurse)
  l.push(!bis ? { art: 'ca', was: T.rahmen.keineKurse, wie: T.rahmen.keineKurseWie, erkl: T.erkl.standKurse } : alt.length ? { art: 'ca', was: T.rahmen.kurseAlt(datum(alt[0].datum), alt.length), wie: T.rahmen.kurseAltWie(nennen(alt[0].isin), datum(alt[0].datum)), link: seitenLink('einstellungen', 'h-pap'), erkl: T.erkl.standKurse }
    : { art: 'ok', was: T.rahmen.kurse(datum(bis)), wie: bis < heute() ? T.rahmen.kurseNacht : T.rahmen.kurseWie, erkl: T.erkl.standKurse });
  if (k.abgelehnt) l.push({ art: 'ca', was: T.rahmen.kurseAbgelehnt, wie: T.rahmen.kurseAbgelehntWie, link: seitenLink('einstellungen', 'h-stand-daten'), erkl: T.erkl.standKurse });
  const a = STATUS.abgleich || {};
  if (!a.letzter_stichtag) l.push({ art: 'ca', was: T.rahmen.keinAbgleich, wie: T.rahmen.keinAbgleichWie, link: seitenLink('abgleich'), erkl: T.erkl.standAbgleich });
  else l.push(a.abweichungen ? { art: 'of', zahl: true, was: T.rahmen.abgleichAbw(datum(a.letzter_stichtag), a.abweichungen), wie: T.rahmen.abgleichAbwWie, link: seitenLink('abgleich'), erkl: T.erkl.standAbgleich }
    : { art: 'ok', was: T.rahmen.abgleichOk(datum(a.letzter_stichtag)), wie: T.rahmen.abgleichOkWie, link: seitenLink('abgleich'), erkl: T.erkl.standAbgleich });
  const ok_ = ohneKurs(Dg, E);
  if (ok_.length) l.push({ art: 'ca', was: T.rahmen.ohneKurs(ok_.length), wie: T.rahmen.ohneKursWie(ok_.length === 1 ? nennen(ok_[0]) : null),
    link: ok_.length === 1 ? seitenLink('papier', ok_[0]) : adresse('kaeufe', '', { g: 'papier', f: filterText({ ...hier.f, kurs: ['ohne'] }), k: '', sel: '' }), erkl: T.erkl.standOhneKurs });
  // offene zählt die nächste Zeile; im Bestand am Ende des gezeigten Zeitraums
  const gs = gezeigt ? gezeigt.filter(r => ['bestand', 'teil'].includes(r.status) && geschaetzt(r.t) && gezaehlt(r.t)).length : D.tranchen.filter(t => t.rest > 0 && geschaetzt(t) && gezaehlt(t)).length;
  if (gs) l.push({ art: 'ca', was: T.rahmen.geschaetzt(gs), wie: T.rahmen.geschaetztWie, link: kaeufeLink({ einstand: ['geschaetzt'], status: ['bestand', 'teil'] }), erkl: T.erkl.standGeschaetzt });
  const of = Dg.tranchen.filter(t => t.einstand_offen || t.erloes_offen);
  if (of.length) l.push({ art: 'of', was: T.rahmen.offenEinstand(of.length), wie: T.rahmen.offenEinstandWie,
    link: offenLink(of.map(t => t.id)), erkl: T.erkl.standOffen });
  const o = offenePruef();
  l.push(o ? { art: 'of', zahl: true, klaeren: true, was: T.rahmen.pruefen(o), wie: T.rahmen.pruefenWie, link: seitenLink('belege'), erkl: T.erkl.standPruefen } : { art: 'ok', klaeren: true, was: T.rahmen.nichtsPruefen, wie: T.rahmen.nichtsPruefenWie, erkl: T.erkl.standPruefen });
  return l;
}
// Seite „Mehr“: dieselben Prüfungen als Liste, erst was fehlt oder zu klären ist, dann Ungenaues; jede Zeile mit Erklärung am Wort
const RANG = { of: 0, ca: 1, ok: 2 };
export const standListe = () => el('ul', { class: 'es-liste es-stand' }, vertrauen().sort((a, b) => RANG[a.art] - RANG[b.art]).map(v => el('li', null, haken(v.art, v.was),
  el('span', null, erkl(v.link ? el('a', { href: v.link }, v.was) : v.was, v.erkl), el('span', { class: 'sub' }, v.wie)))));

// Bänder über jeder Seite: das wichtigste ist sichtbar, weitere klappen darin auf
export const BAND = { offline: false, abgelaufen: false, zusatz: null, stoerungen: null };
const NP_SCHLUESSEL = 'lotwise.neupruefung.gesehen';
const npKennung = np => np.fassung + '|' + np.zeit;
const neupruefungOffen = np => { if (BAND.npWeg === npKennung(np)) return false; try { return localStorage.getItem(NP_SCHLUESSEL) !== npKennung(np); } catch (e) { return true; } };
const neupruefungGesehen = np => { try { localStorage.setItem(NP_SCHLUESSEL, npKennung(np)); } catch (e) { /* ohne Speicher: bis zum Neuladen */ } BAND.npWeg = npKennung(np); };
let bandAuf = false;
export function baender() {
  const [erstes, ...weitere] = baenderListe();
  ersetze($('baender'), erstes, weitere.length ? el('details', { class: 'auf band-weitere', open: bandAuf ? true : null, ontoggle: e => { bandAuf = e.currentTarget.open; } },
    el('summary', null, T.rahmen.weitere(weitere.length)), weitere) : null);
  // Über einem offenen Dialog wäre das Band nicht bedienbar: dort eine eigene Kopie oben einblenden, Eingaben bleiben stehen
  for (const alt of document.querySelectorAll('dialog .dlg-baender')) alt.remove();
  const oben = [...document.querySelectorAll('dialog[open]:not(#warteblatt)')].pop();
  if (oben && (BAND.offline || BAND.abgelaufen)) oben.prepend(el('div', { class: 'dlg-baender baender' }, baenderListe().filter(x => x.classList.contains('fehlerband'))));
  sperren(BAND.offline || BAND.abgelaufen, () => toast(BAND.abgelaufen ? T.rahmen.gesperrtAnmelden : T.rahmen.gesperrt));
}
// Reihenfolge nach Gewicht: Anmeldung, Verbindung, Störung nach einem Update, Hinweise zum Konto, Neuprüfung, Benachrichtigungen
function baenderListe() {
  const b = [];
  if (BAND.abgelaufen) b.push(el('div', { class: 'fehlerband', role: 'alert' }, haken('fe', T.rahmen.abgelaufenTitel), el('span', null, T.rahmen.abgelaufen),
    el('span', { class: 'knopfreihe' }, el('a', { class: 'knopf haupt', href: '/anmeldung/', target: '_blank', rel: 'noopener' }, T.rahmen.neuAnmelden),
      knopf(T.rahmen.erneut, { onclick: () => window.dispatchEvent(new Event('lotwise:neu')) }, 'leise'))));
  if (BAND.offline && !BAND.ohneStand) b.push(         // beim Öffnen ohne Verbindung sagt es die Seite selbst
    el('div', { class: 'fehlerband', role: 'alert' }, haken('fe', T.rahmen.offlineTitel),
    el('span', null, T.rahmen.offline(geladenUm && geladenUm.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }))),
    knopf(T.rahmen.verbinden, { onclick: () => window.dispatchEvent(new Event('lotwise:neu')) })));
  // Neuprüfung oder Umbau nach einem Update gescheitert (eigenes Konto; der Verwalter sieht alle). Lässt sich das eigene Depot nicht
  // öffnen, gibt es keinen Status: dann aus der Fehlerantwort (app.js), das eigene steht schon in deren Text
  const st = ((STATUS ? STATUS.stoerungen : (BAND.stoerungen || []).filter(x => !x.eigen)) || []).slice();
  st.sort((x, y) => (y.art === 'geschlossen') - (x.art === 'geschlossen'));   // der gescheiterte Umbau zuerst
  if (st.length) b.push(hinweis('stoerung', 'fe', T.rahmen.stoerungTitel, [
    st.map(x => el('p', null, (T.rahmen.stoerung[x.art] || T.rahmen.stoerung.neupruefung)(x.eigen ? '' : x.name))),
      el('p', null, st.some(x => !x.eigen) ? T.rahmen.stoerungLog : T.rahmen.stoerungBetreiber)]));
  if (BAND.zusatz && R.seite !== 'konto') b.push(BAND.zusatz());   // Hinweise ans Konto nach der Anmeldung (app.js); auf Mein Konto stehen sie in der Seite
  // Ergebnis der Neuprüfung nach einem Update: einmal je Ergebnis, ausblendbar (gemerkt wird nur, welches gesehen wurde)
  const np = STATUS && STATUS.nachpruefung;
  if (np && (np.berichtigt || np.fragen_neu) && neupruefungOffen(np)) b.push(hinweis('neupruefung', 'ca', T.rahmen.neupruefungTitel, T.rahmen.neupruefung(np.berichtigt || 0, np.fragen_neu || 0), [
    np.fragen_neu ? el('a', { class: 'knopf', href: seitenLink('belege') }, T.rahmen.zurPruefliste) : null,
      np.berichtigt ? el('a', { class: 'knopf leise', href: seitenLink('ertraege') }, T.rahmen.berichtigteAnsehen) : null,
      knopf(T.belege.ausblenden, { onclick: () => { neupruefungGesehen(np); baender(); } }, 'leise')]));
  // Meldungen: gestörter Meldeweg als Hinweis oben (auf der Seite Meldungen und im Reiter Benachrichtigungen der Einstellungen steht das rote Band selbst)
  const mg = STATUS && STATUS.meldungen;
  if (mg && mg.gestoert && R.seite !== 'meldungen' && !(R.seite === 'einstellungen' && R.arg === 'benachrichtigungen')) b.push(hinweis('meldeweg-gestoert', 'fe', T.meldungen.gestoertTitel, T.meldungen.gestoertHinweis(mg.gestoert), [linkKnopf(T.meldungen.zuEmpfaengern, seitenLink('einstellungen', 'benachrichtigungen'))]));
  return b;
}

// Zeitraum: drei Knöpfe und „Mehr …“ (weitere Zeiträume und Kalenderjahre); ein dort gewählter Wert steht anstelle von „Mehr …“
const volleJahre = () => { const l = []; for (let y = +D.stand.slice(0, 4) - 1; y >= +D.tage[0].slice(0, 4); y--) l.push(y); return l; };
export function zeitraumWahl() {
  const zr = T.rahmen.zr, knoepfe = ['seit', 'lj', '1j'], mehr = !knoepfe.includes(S.zr);
  const wahl = (w, t) => el('option', { value: w, selected: S.zr === w }, t);
  return el('div', { class: 'segment pillen zeitraum', role: 'group', 'aria-label': T.rahmen.zeitraum },
    knoepfe.map(k => el('button', { type: 'button', 'aria-pressed': String(S.zr === k), onclick: () => gehe({ zr: k }) }, zr[k])),
    el('select', { 'aria-label': T.rahmen.zeitraumWeitere, class: mehr ? 'an' : null, onchange: e => gehe({ zr: e.target.value || 'seit' }) },
      mehr ? null : el('option', { value: '' }, T.rahmen.zeitraumMehr), ['3j', '5j'].map(k => wahl(k, zr[k])), volleJahre().map(y => wahl('j' + y, String(y)))));
}
export function zrSatz(ZR) {
  if (!ZR.von) return T.rahmen.seitKauf;
  if (S.zr === 'lj') return T.rahmen.imLfdJahr;
  if (/^j\d/.test(S.zr)) return T.rahmen.imJahr(S.zr.slice(1));
  return T.rahmen.inDen(T.rahmen.zrText[S.zr] || '');
}
// Vergleich mit dem Index, überall eine Form, die sagt, wer vorn liegt: „1.087 € mehr als mit dem Muster-Weltindex“; was dahintersteckt,
// steht am Namen des Index. indexMehr: nur „1.087 € mehr“. diff: Gewinn minus Gewinn im Index
export const indexMehr = diff => Math.abs(diff) < 0.5 ? T.index.gleich : [el('span', { class: 'num' }, eur(Math.abs(diff), 0)), diff < 0 ? T.index.weniger : T.index.mehr];
export const indexSatz = (diff, idx, erklaerung) => [...[indexMehr(diff)].flat(), Math.abs(diff) < 0.5 ? T.index.wieMitDem : T.index.alsMitDem, idx ? erkl(idx, erklaerung) : T.index.index];
// Hinter „fehlt der Indexkurs“ (Charts): der Weg zum längsten Zeitraum, in dem alle Käufe aus ts einen haben; null, wenn es keinen gibt.
// name: wofür das Ergebnis an K gemerkt wird, ziel: Bild, das danach den Fokus hat, denn der Verweis verschwindet
export function indexWeg(K, name, ts, ziel) {
  const M = K.merk.indexWeg || (K.merk.indexWeg = new Map());
  if (!M.has(name)) M.set(name, zeitraumMitIndex(E, D, ts, K.OPT.index, ['5j', '3j', '1j', 'lj', ...volleJahre().map(y => 'j' + y)]));
  const zr = M.get(name);
  return zr && [' ', erklAn(el('button', { type: 'button', class: 'ub-link', onclick: () => { ziel.focus({ preventScroll: true }); gehe({ zr }); } }, T.index.zeitraum(T.rahmen.zr[zr] || zr.slice(1))), T.index.zeitraumErkl)];
}
// Anderen Index für diese Ansicht wählen (Übersicht, Charts): „Index wechseln“ klappt die Auswahl daneben auf; bei nur einem führt es zu den Einstellungen.
// namen: Object.keys(D.index), idx: der gewählte
let wahlOffen = false;                                 // nach dem Wechsel des Index bleibt die Auswahl einmal stehen, wo man gerade ist
export function indexWahl(namen, idx) {
  if (namen.length < 2) return [' ', el('a', { href: seitenLink('einstellungen', 'h-index') }, T.ueb.indexWechseln)];
  const feld = el('select', { class: 'feld idx-wahl', id: 'idxWahl', 'aria-label': T.ueb.indexWahl, onchange: e => { wahlOffen = true; gehe({ idx: e.target.value === indexStandard() ? '' : e.target.value }, true); } },
    namen.map(n => el('option', { value: n, selected: n === idx }, n)));
  const platz = el('span', { id: 'index-wahl', hidden: !wahlOffen }, feld);
  const auf = el('button', { type: 'button', class: 'ub-link', 'aria-expanded': String(wahlOffen), 'aria-controls': 'index-wahl', onclick: () => {
    platz.hidden = !platz.hidden; auf.setAttribute('aria-expanded', String(!platz.hidden)); if (!platz.hidden) feld.focus(); } }, T.ueb.indexWechseln);
  wahlOffen = false;
  return [' ', auf, platz];
}
export const dimWert = (k, w) => w === '–' ? T.rahmen.ohneAngabe : k === 'depot' ? depotName(w) : k === 'papier' ? papier(w).name : (T.dimWert[k] && T.dimWert[k][w]) || w;

// Depotwahl im Seitenkopf (nur bei mindestens zwei Depots mit Käufen): ein Auswahlfeld und der Satz zur Wahl; setzt den Filter depot,
// bleibt beim Seitenwechsel
export function depotWahl() {
  const ids = depotsMitTranchen();
  if (ids.length < 2) return null;
  const gew = filterLesen().depot || [];
  const setze = id => { const g = filterLesen(); if (id) g.depot = [id]; else delete g.depot; gehe({ f: filterText(g), k: '', sel: '' }); };
  return [el('select', { class: 'feld depotwahl' + (gew.length ? ' an' : ''), 'aria-label': T.rahmen.depotWahl, onchange: e => setze(e.target.value) },
    el('option', { value: '' }, T.rahmen.alleDepots), ids.map(id => el('option', { value: id, selected: gew.length === 1 && gew[0] === id }, depotName(id)))),
  gew.length ? el('span', { class: 'depot-satz' }, T.rahmen.nurDepot(gew.map(depotName).join(', '))) : null];
}
// Welche Depots die Zahlen umfassen, als Satzteil für die Unterzeile
export function depotSatz() {
  const ids = depotsMitTranchen(), gew = filterLesen().depot || [];
  if (gew.length) return gew.map(depotName).join(', ');
  if (ids.length > 1) return T.rahmen.alleDepotsNamen(ids.map(depotName).join(', '));
  return ids.length ? depotName(ids[0]) : DEPOTS.length ? DEPOTS[0].name : T.rahmen.depot;
}

// Alle gesetzten Filter der Käufe zurück. Das Depot und „vor Steuern“ bleiben: Sie sind eine Wahl oder Ansicht, kein Filter.
const ohneFilter = () => { const d = filterLesen().depot; gehe({ f: d && depotsMitTranchen().length > 1 ? filterText({ depot: d }) : '', q: '', div: STD.div }); };
// Zu dieser Auswahl gibt es nichts (Übersicht, Wertpapiere, Dividenden & Zinsen). sonst: ohne Suche und Filter gäbe es etwas; dann liegt es
// an ihnen, sonst am Zeitraum. So führt der Weg zurück immer zu etwas. Das gewählte Depot bleibt.
export function leereAuswahl(K, sonst, { treffer, zeitraum }) {
  const f = filterLesen(), mitWahl = depotsMitTranchen().length > 1, filter = Object.keys(f).some(k => f[k].length && !(k === 'depot' && mitWahl));
  if (sonst && (S.q || filter)) return leereAnsicht('treffer', { satz: treffer, nurSuche: !filter, zurueck: filter ? ohneFilter : () => gehe({ q: '' }) });
  return K.ZR.von ? leereAnsicht('zeitraum', { satz: zeitraum, zurueck: () => gehe({ zr: 'seit' }) }) : leereAnsicht('klein', { satz: treffer });
}

// Schildchen der Käufe und ihre Zahl (am Knopf „Filter“): dieselbe Liste
const kaufChips = () => {
  const f = filterLesen(), mitWahl = depotsMitTranchen().length > 1;   // das Depot zeigt dann die Depotwahl, kein Schildchen
  const ohne = (k, w) => () => { const g = filterLesen(); g[k] = g[k].filter(x => x !== w); gehe({ f: filterText(g) }); };
  return [...Object.entries(f).flatMap(([k, v]) => k === 'depot' && mitWahl ? [] : v.map(w => filterChip(T.dim[k], dimWert(k, w), ohne(k, w)))),
    suchChip(S.q, () => gehe({ q: '' })),
    S.div === '0' ? { text: T.rahmen.ohneErtraege, weg: () => gehe({ div: '1' }), name: T.rahmen.ohneErtraegeWeg } : null].filter(Boolean);
};
export const chipZahl = () => kaufChips().length;
// Gesetzte Filter der Käufe als Schildchen. ohneWeg: Es passt nichts; der Weg zurück steht dann in der leeren Ansicht darunter, nicht doppelt
export const chips = ({ ohneWeg = false } = {}) => schildchen(kaufChips(), ohneWeg ? null : ohneFilter);
