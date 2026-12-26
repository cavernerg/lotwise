// Was eine Frage auf „Belege“ sagt: Titel, der Zweifel in einem Satz, die Rechnung dazu und welche Antwort welchen Rang hat.
// Gesucht wird nach art/unterart (bei Lücken auch nach dem Grund), dann nach art, dann „sonst“ (Art eines neueren Servers).
// Hier entstehen nur Texte und Zahlen, kein HTML; pruefung.js zeichnet daraus und behält die Formulare.
import { D, papier } from '../daten.js';
import { MINUS, VERBORGEN, betrag, datum, eur, stk, waehrung, zahlText } from '../format.js';
import { T } from '../texte.js';

const zahl = x => x == null || x === '' || !isFinite(Number(x)) ? null : Number(x);
// Betrag in der Währung des Belegs
export const geld = (v, w = 'EUR', plus = false) => v == null ? null : !w || w === 'EUR' ? eur(v, 2, plus) : (plus && v > 0 && !VERBORGEN.an ? '+' : '') + betrag(v) + ' ' + waehrung(w);
const stueck = (v, plus) => (VERBORGEN.an ? stk(v) : (v < 0 ? MINUS : plus && v > 0 ? '+' : '') + stk(Math.abs(v))) + ' ' + T.fragen.stueck;

// Rang der Antworten: [Hauptknopf (die erste mögliche), normale (höchstens drei), leise Wege]; was der Server sonst noch annimmt, steht
// leise dahinter. Hervorgehoben ist nur, was nichts Richtiges überschreiben kann: Sagt der Zweifel nicht, was stimmt, ist keine Antwort
// hervorgehoben. Neben den Antworten des Servers gibt es Wege (siehe WEGE): hochladen, die Kursquelle ändern, noch einmal lesen …
// „der Kauf“, „eine weitere Dividende“: nur diese Arten sind männlich
export const MAENNLICH = ['kauf', 'verkauf', 'knockout', 'bezug', 'split', 'kennungswechsel', 'einlieferung', 'auslieferung'];
const BEIDE = [[], ['laut_beleg', 'behalten', 'buchung', 'ignorieren', 'so_buchen', 'werte_buchen']], BETRAG = [[], ['betrag_konto', 'gehoert_zu', 'betrag', 'von_hand']];
const RANG = {
  unbekanntes_layout: [['so_buchen', 'werte_buchen'], []],
  'unbekanntes_layout/layout': [['werte_buchen'], []],
  'unbekanntes_layout/regel': [['werte_buchen'], ['maske']],
  'unbekanntes_layout/luecke/betrag': [[], ['betrag_konto', 'ignorieren', 'betrag']],
  'unbekanntes_layout/luecke/ohne_buchung': [['hochladen'], ['werte_buchen']],
  'unbekanntes_layout/luecke/abweichung': BEIDE,
  'unbekanntes_layout/luecke/ausser_kraft': [['so_buchen'], ['ignorieren']],
  'unbekanntes_layout/luecke/ausser_kraft/anders': [[], ['laut_beleg', 'so_buchen', 'ignorieren']],      // der Beleg nennt andere Werte als die Buchung
  'unbekanntes_layout/luecke/bleibt': BEIDE,
  'unbekanntes_layout/mehrere_belege': [['einzeln'], ['ein_beleg']],
  'unbekanntes_layout/unbekannt': [['werte_buchen'], ['ablegen', 'neu_lesen']],
  'unbekanntes_layout/unlesbar': [['werte_buchen'], ['neu_lesen']],
  'unbekanntes_layout/fehler': [['werte_buchen'], ['neu_lesen']],
  'unbekanntes_layout/neues_depot': [['depot_neu'], ['depot_zu']],
  'unbekanntes_layout/neues_konto': [['depot_zu', 'depot_neu'], ['depot_neu']],
  'unbekanntes_layout/neu_gelesen': [[], ['faellt_weg', 'bleibt']],
  'unbekanntes_layout/derselbe_umsatz': [['ist_derselbe'], ['ist_neu']],
  rechenprobe: [[], ['beleg_stimmt', 'korrigieren']],
  'rechenprobe/gerundet': [['beleg_stimmt'], ['korrigieren']],
  'rechenprobe/fehlt': [['korrigieren'], ['maske']],
  'rechenprobe/saldo': [[], ['korrigieren', 'beleg_stimmt']],      // der fehlende Betrag ist errechnet: nie der Hauptknopf
  'rechenprobe/waehrung': [['korrigieren'], []],
  'rechenprobe/neu_gelesen': [[], ['beleg_stimmt', 'behalten', 'korrigieren']],
  unbekanntes_papier: [['anlegen'], ['kennung_von']],
  doppelt_verdacht: [[], ['gleich', 'laut_beleg', 'behalten', 'weiterer']],
  'doppelt_verdacht/teil': [[], ['gleich', 'laut_beleg', 'weiterer', 'teil']],
  'doppelt_verdacht/zusammenfassung': [[], ['gleich', 'behalten', 'weiterer', 'teil']],
  'doppelt_verdacht/derselbe': [['gleich'], ['weiterer']],
  'doppelt_verdacht/fassung': [[], ['fassung_neu', 'auszug_neu', 'fassung_alt', 'fassung', 'weiterer']],
  'doppelt_verdacht/fassung/ausser_kraft': [['weiterer'], ['fassung']],
  'doppelt_verdacht/kontobuchung': [[], ['dieselbe', 'andere']],
  'doppelt_verdacht/kontobuchung/fehlt': [[], ['andere', 'ausser_kraft']],
  'doppelt_verdacht/anderes_depot': [[], ['ignorieren', 'weiterer'], ['buchung']],
  'doppelt_verdacht/zweimal_gebucht': [['ausser_kraft'], ['erledigt']],
  'doppelt_verdacht/zweimal_gebucht/wieder': [[], ['ausser_kraft', 'erledigt']],      // danach zählte gar keine mehr: nichts empfehlen
  eingang_ohne_beleg: [['hochladen'], ['von_hand', 'gehoert_zu']],
  'eingang_ohne_beleg/storno_ohne_original': [['gehoert_zu', 'von_hand'], ['teil_storniert']],
  'eingang_ohne_beleg/teilstorno': [['gehoert_zu', 'von_hand'], ['teil_storniert']],
  'eingang_ohne_beleg/ohne_papier': [['depot_zu'], []],
  'eingang_ohne_beleg/ohne_depot': [['von_hand'], ['gehoert_zu']],
  'eingang_ohne_beleg/ignoriertes_depot': [[], ['ignorieren'], ['depot']],
  'eingang_ohne_beleg/betrag': BETRAG,
  beleg_fehlt: [['hochladen'], ['von_hand', 'kommt_nicht']],
  'beleg_fehlt/betrag': BETRAG,
  kapitalmassnahme: [['wie_vorschlag', 'andere_art'], ['andere_art', 'maske']],
  'kapitalmassnahme/split': [[], ['wie_vorschlag', 'andere_art', 'ignorieren']],
  'kapitalmassnahme/unechter_split': [[], ['andere_art', 'ignorieren']],
  'kapitalmassnahme/split_verdacht': [[], ['andere_art', 'ignorieren']],
  'kapitalmassnahme/tag_pruefen': [[], ['wie_vorschlag', 'ignorieren', 'anderer_tag']],
  'kapitalmassnahme/steuer_pruefen': [[], ['stimmt', 'andere_art']],
  'kapitalmassnahme/gutschrift_pruefen': [[], ['stimmt', 'andere_art']],
  'kapitalmassnahme/anrecht_pruefen': [[], ['stimmt', 'anderes_papier']],
  einstand_offen: [['wert'], ['marktwert']],
  'einstand_offen/pruefen': [[], ['bestaetigen', 'marktwert', 'wert']],
  'einstand_offen/uebertrag_abweichung': [['uebernehmen'], ['stimmt', 'wert']],
  bestand_abweichung: [['hochladen'], ['von_hand', 'quittieren']],
  kurs_unplausibel: [[], ['kurs_ok', 'sperren', 'handkurs']],
  'kurs_unplausibel/quelle_pruefen': [[], ['bankkurse', 'kurs_ok', 'handkurs'], ['quelle']],
  'kurs_unplausibel/einheitenwechsel': [[], ['prozent', 'je_stueck', 'handkurs']],
  'kurs_unplausibel/waehrungswechsel': [[], ['waehrung_neu', 'waehrung_alt', 'handkurs']],
  'kurs_unplausibel/anderes_papier': [['quelle'], ['kurs_ok', 'sperren']],
  'kurs_unplausibel/keine_kurse': [['handkurs'], ['quelle']],
  'kurs_unplausibel/kurs_veraltet': [['handkurs'], ['quelle']],
};
// Liegt ein Vorschlag des Servers bereit, stehen die übrigen Antworten unter „Andere Angaben“; diese nicht: Sie sind das „Nein“ der Frage
const DANEBEN = { 'unbekanntes_layout/anrecht': ['werte_buchen', 'ignorieren'], bestand_abweichung: ['hochladen'], eingang_ohne_beleg: ['hochladen'], 'eingang_ohne_beleg/ignoriertes_depot': ['ignorieren'], 'kapitalmassnahme/split': ['ignorieren'] };
// Fragen, deren Antwort ein Wert ist (Tag, Betrag, Stück, Kurs, Papier, Depot, Art des Vorgangs): die Antwort, mit der der Nutzer ihn
// selbst eingibt. null: Die Frage hat feste Antworten. Jede Art aus T.fragen.art steht hier (tests/js/fragen.test.js).
export const EIGENE = {
  unbekanntes_layout: 'werte_buchen', 'unbekanntes_layout/luecke': 'werte_buchen', 'unbekanntes_layout/luecke/betrag': 'betrag', 'unbekanntes_layout/luecke/ohne_buchung': 'werte_buchen',
  'unbekanntes_layout/luecke/abweichung': 'buchung', 'unbekanntes_layout/luecke/ausser_kraft': null, 'unbekanntes_layout/luecke/bleibt': 'buchung', 'unbekanntes_layout/luecke/ignoriert': 'werte_buchen',
  'unbekanntes_layout/luecke/ungebucht': 'werte_buchen', 'unbekanntes_layout/unbekannt': 'werte_buchen', 'unbekanntes_layout/unlesbar': 'werte_buchen', 'unbekanntes_layout/fehler': 'werte_buchen',
  'unbekanntes_layout/layout': 'werte_buchen', 'unbekanntes_layout/regel': 'werte_buchen', 'unbekanntes_layout/mehrere_belege': null, 'unbekanntes_layout/neues_depot': 'depot_neu', 'unbekanntes_layout/neues_konto': 'depot_zu',
  'unbekanntes_layout/anrecht': 'werte_buchen', 'unbekanntes_layout/neu_gelesen': null, 'unbekanntes_layout/derselbe_umsatz': null, 'unbekanntes_layout/anrecht_dividende': 'werte_buchen', 'unbekanntes_layout/ankuendigung': 'werte_buchen',
  rechenprobe: 'korrigieren', 'rechenprobe/fehlt': 'korrigieren', 'rechenprobe/saldo': 'korrigieren', 'rechenprobe/neu_gelesen': 'korrigieren', 'rechenprobe/waehrung': 'korrigieren', 'rechenprobe/devisenkurs_fehlt': 'korrigieren',
  unbekanntes_papier: 'kennung_von', doppelt_verdacht: null, 'doppelt_verdacht/fassung': null, 'doppelt_verdacht/fassung/ausser_kraft': null, 'doppelt_verdacht/anderes_depot': null, 'doppelt_verdacht/zusammenfassung': null,
  'doppelt_verdacht/geloest': null, 'doppelt_verdacht/neuabrechnung': null, 'doppelt_verdacht/kontobuchung': null, 'doppelt_verdacht/zweimal_gebucht': null, 'doppelt_verdacht/zweimal_gebucht/wieder': null,
  eingang_ohne_beleg: 'von_hand', 'eingang_ohne_beleg/storno_ohne_original': 'von_hand', 'eingang_ohne_beleg/teilstorno': 'von_hand', 'eingang_ohne_beleg/ohne_papier': 'depot_zu', 'eingang_ohne_beleg/ohne_depot': 'von_hand',
  'eingang_ohne_beleg/ignoriertes_depot': 'von_hand', 'eingang_ohne_beleg/betrag': 'betrag', beleg_fehlt: 'von_hand', 'beleg_fehlt/betrag': 'betrag',
  kapitalmassnahme: 'andere_art', 'kapitalmassnahme/split': 'andere_art', 'kapitalmassnahme/unechter_split': 'andere_art', 'kapitalmassnahme/split_verdacht': 'andere_art', 'kapitalmassnahme/ankuendigung': 'andere_art',
  'kapitalmassnahme/tag_pruefen': 'anderer_tag', 'kapitalmassnahme/steuer_pruefen': 'andere_art', 'kapitalmassnahme/gutschrift_pruefen': 'andere_art', 'kapitalmassnahme/anrecht_pruefen': 'anderes_papier',
  'kapitalmassnahme/rueckzahlung_wartet': 'andere_art', einstand_offen: 'wert', 'einstand_offen/erloes_offen': 'wert', 'einstand_offen/pruefen': 'wert', 'einstand_offen/uebertrag_abweichung': 'wert',
  bestand_abweichung: 'von_hand', 'bestand_abweichung/ueberverkauf': 'von_hand', wahl: 'von_hand',
  kurs_unplausibel: 'handkurs', 'kurs_unplausibel/quelle_pruefen': 'handkurs', 'kurs_unplausibel/anderes_papier': 'handkurs', 'kurs_unplausibel/waehrungswechsel': 'handkurs', 'kurs_unplausibel/keine_kurse': 'handkurs',
  'kurs_unplausibel/kurs_veraltet': 'handkurs', 'kurs_unplausibel/einheitenwechsel': 'handkurs',
};
// Angaben des Servers: die erste mit diesem Feld, in der Quelle bzw. in dem, was eingetragen ist
const inQuelle = (p, ...felder) => ((p.quelle || {}).angaben || []).find(a => felder.includes(a.feld) && a.wert != null) || null;
const imEintrag = (p, ...felder) => ((((p.eintrag || {}).eintraege || [])[0] || {}).angaben || []).find(a => felder.includes(a.feld) && a.wert != null) || null;
// Worin Beleg und Buchung verschieden sind: {betrag, stueck, tag} oder null
export function verschieden(p) {
  const zahl_ = a => a && isFinite(Number(a.wert)) ? Math.abs(Number(a.wert)) : null, anders = (a, b, um) => a != null && b != null && Math.abs(a - b) >= um;
  const tag = (inQuelle(p, 'handelstag', 'zahltag', 'buchungstag') || {}).wert, da = (imEintrag(p, 'datum') || {}).wert;
  const v = { betrag: anders(zahl_(inQuelle(p, 'endbetrag_eur', 'endbetrag', 'kaufpreis') || inQuelle(p, 'betrag')), zahl_(imEintrag(p, 'endbetrag', 'kaufpreis', 'erloes')), 0.005),
    stueck: anders(zahl_(inQuelle(p, 'stueck')), zahl_(imEintrag(p, 'stueck')), 1e-6), tag: !!tag && !!da && tag !== da };
  return v.betrag || v.stueck || v.tag ? v : null;
}
const mitBeleg = p => !!(((p.eintrag || {}).eintraege || [])[0] || {}).belegt;
const stueckIn = a => a && isFinite(Number(a.wert)) ? Math.abs(Number(a.wert)) : null;
export const eingetragenerBetrag = p => { const a = imEintrag(p, 'kaufpreis', 'endbetrag', 'erloes'); return a ? Math.abs(Number(a.wert)) : null; };
export const buchungDerFrage = p => (((p.eintrag || {}).eintraege || []).find(e => e.buchung_id != null) || {}).buchung_id ?? null;
// Betrag vom Konto in Euro, den die Buchung bekommen kann (null: fremde Währung oder keine Zeile)
export const kontoBetrag = p => { const a = (p.eigene || []).some(e => e.antwort === 'betrag') ? inQuelle(p, 'betrag') : null; return a && (!a.waehrung || a.waehrung === 'EUR') ? Math.abs(Number(a.wert)) : null; };
// Aus dem Beleg ist schon gebucht, aber die Buchung ist außer Kraft oder geändert (bleibt): „So eintragen“ trägt dann nichts Neues ein,
// sondern setzt sie wieder in Kraft bzw. lässt sie, wie sie ist
export const gebuchtAls = p => { const d = p.daten || {}; return p.unterart !== 'luecke' ? null : d.ausser_kraft ? 'ausser_kraft' : d.bleibt ? 'bleibt' : null; };
// Eintrag, um den es in der Frage geht; bei einem schon gebuchten Beleg steht er am Beleg
export const buchungNr = (p, dok = null) => { const d = p.daten || {}, als = gebuchtAls(p);
  if (als) return als === 'ausser_kraft' ? d.ausser_kraft[0] : ((dok && dok.buchungen || []).find(b => b.rolle !== 'bestaetigung') || {}).id ?? null;
  return p.buchung_id ?? d.buchung_id ?? ((d.kandidaten || [])[0] || {}).buchung_id ?? (p.unterart === 'luecke' ? buchungDerFrage(p) : null); };
const immer = () => true;
const WEGE = { betrag_konto: p => kontoBetrag(p) != null && buchungDerFrage(p) != null, hochladen: immer, buchung: (p, dok) => buchungNr(p, dok) != null, quelle: immer, einzeln: immer, depot: immer, neu_lesen: p => !!p.dokument_id, bestaetigen: p => p.buchung_id != null,
  bankkurse: p => !!bankVorschlag(p), maske: (p, dok) => p.unterart === 'regel' ? nurStueck(p) : p.art === 'rechenprobe' ? nurEndbetrag(p, dok) : p.art === 'kapitalmassnahme' && !!vorgangStueck(p, dok) };
// Kursfrage: die Kurse der Bank an den Tagen mit Depotauszug, so wie der Server sie vorschlägt
export const bankVorschlag = p => (p.vorschlaege || []).find(v => v.antwort === 'handkurs' && v.werte && v.werte.bankkurse) || null;
// Auf dem Beleg fehlt nur der Endbetrag: ein Feld genügt
export const nurEndbetrag = (p, dok) => { const f = fehlende(p, dok), v = vorgang(dok) || {}; return f.length === 1 && /^(netto|endbetrag)/.test(f[0]) && !!v.art && !!(v.datum || v.zahltag); };
// Nur die Stückzahl des Belegs kann nicht stimmen: auch da genügt ein Feld
export const nurStueck = p => Object.keys((p.daten || {}).felder || {}).join() === 'stueck';
const vorgangStueck = (p, dok) => { const v = vorgang(dok); return p.unterart || !v || !T.art[v.art] ? null : [T.vorschlag.was[v.art] || T.art[v.art], Number(v.stueck) ? T.vorschlag.vonStueck(stk(Number(v.stueck))) : null].filter(Boolean).join(' '); };

const extrakt = dok => (dok && dok.extrakte && dok.extrakte[0]) || null;
export const vorgang = dok => { const ex = extrakt(dok); return (ex && ex.daten && ex.daten.vorgaenge && ex.daten.vorgaenge[0]) || null; };
// Die Proben des Servers: soll = errechnet, ist = gedruckt, fehlt = fehlendes Feld
export const proben = (p, dok) => { const ex = extrakt(dok); return (ex && (ex.proben && ex.proben.length ? ex.proben : ex.daten && ex.daten.proben)) || (p.daten && p.daten.proben) || []; };
export const fehlende = (p, dok) => { const ex = extrakt(dok); return [...new Set([...((ex && ex.daten && ex.daten.fehlend) || []), ...proben(p, dok).filter(x => x.fehlt).map(x => x.fehlt)])]; };
const daneben = (p, dok) => proben(p, dok).filter(x => !x.ok && x.soll != null && x.ist != null);
export const feldName = n => T.pruef.feld[n] || T.felder[n] || n;

// Aktie geteilt (auch durch Gratisaktien) oder eigener Zugang: beides passt zur Bank, nur der Nutzer weiß es
const artVon = v => ((v.werte && v.werte.buchung) || v.bucht || {}).art;
export const istWahl = p => { const vs = (p.vorschlaege || []).filter(v => v.wahl);
  return ['bestand_abweichung', 'eingang_ohne_beleg'].includes(p.art) && vs.length > 1 && vs.some(v => artVon(v) === 'split') && !(p.vorschlaege || []).some(v => v.empfohlen); };
// Gutschrift, deren Art der Leser nicht erkennt: kein fertiger Vorschlag einer Art
export const unklar = p => p.unterart === 'konto' && !!(p.daten && p.daten.vorschlag && p.daten.vorschlag.art === 'kapitalrueckzahlung');

// Nur Antworten anbieten, die zum Ziel führen: „So eintragen“ nur mit gelesenem Vorgang und aufgehender Rechnung, „Gehört zu …“ nur
// mit einem passenden Eintrag, „wie Vorschlag“ nur mit Vorschlag
export function antwortGeht(p, dok, a) {
  const d = p.daten || {}, kand = (d.kandidaten || []).length > 0, storno = ['storno_ohne_original', 'teilstorno'].includes(p.unterart);
  const alle = p.antworten || [], u = p.unterart;
  if (['regel', 'layout'].includes(u) && a === 'so_buchen') return false;           // geht erst mit dem fehlenden Wert bzw. dem Depot
  if (alle.includes('behalten') && u === 'luecke' && ['so_buchen', 'ignorieren', 'werte_buchen'].includes(a)) return false;      // „behalten“ sagt dasselbe, mit dem Wert
  if (a === 'fassung' && alle.includes('fassung_alt')) return false;
  if (a === 'laut_beleg' && p.art === 'doppelt_verdacht') return !!verschieden(p);
  if (a === 'behalten' && p.art === 'doppelt_verdacht') return (d.kandidaten || []).length > 1 || !!verschieden(p);      // gleiche Werte: nichts zu behalten
  if (a === 'gleich' && alle.includes('behalten') && (d.kandidaten || []).length === 1 && mitBeleg(p) && verschieden(p)) return false;      // hat schon ihren Beleg: ein zweiter ändert sie nicht
  if (a === 'teil') { const b = stueckIn(inQuelle(p, 'stueck')), da = stueckIn(imEintrag(p, 'stueck'));      // ein Teil ist kleiner als das Ganze
    if (u === 'anderes_depot' || b != null && da != null && b >= da) return false; }
  if (a === 'beleg_stimmt' && u === 'waehrung') return false;                        // ohne Kurs entsteht kein Betrag in Euro, die Frage bliebe
  if (gebuchtAls(p) && ['so_buchen', 'werte_buchen'].includes(a)) return a === 'so_buchen';   // von Hand entstünde eine zweite Buchung
  // der Beleg hat schon eine Buchung: eine zweite daneben ist nie gemeint, auch der Server lehnt sie ab
  if (p.unterart === 'luecke' && ['abweichung', 'betrag'].includes(d.grund) && buchungDerFrage(p) != null && ['so_buchen', 'werte_buchen'].includes(a)) return false;
  if (a === 'so_buchen') { const ps = proben(p, dok); const v = vorgang(dok);      // ohne Stückzahl, Betrag oder Verhältnis ist nichts einzutragen
    return !!v && ['stueck', 'netto', 'netto_eur', 'brutto', 'endbetrag', 'verh_z'].some(k => v[k] != null) && ps.length > 0 && ps.every(x => x.ok) && !fehlende(p, dok).length; }
  if (a === 'beleg_stimmt' && !p.unterart) return !fehlende(p, dok).length;
  if (a === 'dieselbe') return !!(d.zeilen || []).length;
  if (a === 'wie_vorschlag') return !unklar(p) && !!(p.unterart === 'split' ? (p.vorschlaege || []).some(v => v.antwort === 'wie_vorschlag') : d.vorschlag || p.unterart === 'tag_pruefen');
  if (a === 'gleich' && p.unterart === 'anderes_depot') return false;      // der Server lehnt das ab: der Eintrag steht im anderen Depot
  if (a === 'betrag') return buchungDerFrage(p) != null;
  if (a === 'gehoert_zu' && p.unterart === 'betrag') return buchungDerFrage(p) != null;
  if (['gleich', 'teil'].includes(a) || a === 'gehoert_zu' && !storno) return kand;
  if (a === 'wert_ea') return false;                                        // einen Wert der Bank gibt es nicht: ein Haken am eigenen Betrag
  if (a === 'fassung') return u === 'fassung';                               // sonst täte es dasselbe wie „gleich“ oder „behalten“
  if (a === 'ausser_kraft' && u === 'kontobuchung') return d.grund === 'fehlt';      // steht eine Zeile dazu da, zählt mit „dieselbe“ schon nur sie
  return true;
}

function schluessel(p, dok) {
  const u = p.unterart, d = p.daten || {}, a = T.fragen.art;
  if (p.wartet && a['wartet/' + u]) return 'wartet/' + u;
  if (istWahl(p)) return 'wahl';
  const luecke = gebuchtAls(p) || d.grund;
  if (u === 'luecke' && a[`${p.art}/luecke/${luecke}`]) return `${p.art}/luecke/${luecke}`;
  if (u === 'fassung' && d.ausser_kraft) return `${p.art}/fassung/ausser_kraft`;
  if (u === 'zweimal_gebucht' && !d.beide) return `${p.art}/zweimal_gebucht/wieder`;      // die zurückgenommene zählt nur wieder
  if (p.art === 'rechenprobe' && !u) return daneben(p, dok).some(x => x.name === 'saldo') ? 'rechenprobe/saldo' : fehlende(p, dok).length ? 'rechenprobe/fehlt' : 'rechenprobe';
  if (u && a[`${p.art}/${u}`]) return `${p.art}/${u}`;
  return a[p.art] ? p.art : 'sonst';
}
const wichtigste = (k, p, dok) => { const xs = daneben(p, dok); return (k === 'rechenprobe/saldo' && xs.find(x => x.name === 'saldo')) || xs[0] || null; };
const waehrungVon = (x, dok) => { const e = (extrakt(dok) || {}).daten || {}, v = vorgang(dok) || {};
  return x.name === 'saldo' ? (e.auszug || {}).waehrung : x.name === 'stueck_x_je' ? v.brutto_waehrung : x.name === 'netto' ? v.netto_eur != null || v.brutto_eur != null ? 'EUR' : v.netto_waehrung || v.brutto_waehrung : v[x.name + '_waehrung']; };

// Eine Zeile des Kontoauszugs in einem Knopf: „500,00 € vom 03.03.2026“
export const kontoZeile = z => T.fragen.vom(geld(Math.abs(z.betrag), z.waehrung), datum(z.buchungstag));
// Worte für Titel und Satz: fertig formatiert, oder null, wenn etwas nicht bekannt ist
function worte(k, p, dok) {
  const d = p.daten || {}, v = vorgang(dok) || {}, u = d.umsatz || {}, t = D && p.buchung_id != null ? D.tranchen.find(x => x.id === p.buchung_id) : null;
  // vom Server, nicht aus dem Depot im Speicher: auch für einen Abgang und solange das Depot noch lädt
  const ein = f => p.art === 'einstand_offen' ? (imEintrag(p, f) || {}).wert : null;
  const isin = p.isin || v.isin || u.isin || null, tag = d.stichtag || d.tag || d.datum || u.buchungstag || ein('datum') || (t && t.datum) || (inQuelle(p, 'buchungstag') || {}).wert || v.zahltag || v.datum || null;
  const w = { papier: isin ? papier(isin).name : v.name || u.name || null, tag: tag ? datum(tag) : null, was: T.fragen.kategorie[u.kategorie || p.unterart] || T.fragen.kategorie.sonst };
  const konto = kontoBetrag(p); if (konto != null) w.konto = eur(konto);
  if (u.betrag != null) { const b = Number(u.betrag); w.betrag = geld(Math.abs(b), u.waehrung); w.ein = b >= 0; }
  const seit = u.buchungstag || p.erstellt;
  w.tage = seit ? Math.max(0, Math.floor((Date.now() - Date.parse(seit)) / 864e5)) : null;
  if (d.bank != null && d.app != null) { const x = d.bank - d.app; w.appZahl = stk(d.app); w.bank = stueck(d.bank); w.app = stueck(d.app); w.diff = stk(Math.abs(Math.round(x * 1e6) / 1e6)); w.mehr = x > 0; }
  if (p.unterart === 'kontobuchung') { w.grund = d.grund === 'mehrere' && d.zeilen.length === 1 ? 'eine_zeile' : d.grund; w.ziel = d.ziel_name;
    w.betrag = geld(Math.abs(d.betrag), d.waehrung); w.eintragArt = T.art[d.art];
    const n = w.grund === 'eine_zeile' ? ((p.eintrag || {}).eintraege || []).length + ((p.eintrag || {}).weitere || 0) : 1, zeilen = d.zeilen.reduce((s, z) => s + Math.abs(z.betrag), 0);
    w.zahlungen = T.fragen.zahlwort(n + d.zeilen.length); w.summe = geld(Math.abs(d.betrag) * n + zeilen, d.waehrung);
    w.eigenesKonto = d.bankkonto_name; w.zeilenBetrag = d.zeilen.length ? geld(Math.abs(d.zeilen[0].betrag), d.zeilen[0].waehrung) : null; w.tag = datum(d.buchungstag); }
  w.nummer = d.nummer || d.konto || null;
  w.kennung = d.isin ? 'ISIN ' + d.isin : d.wkn ? 'WKN ' + d.wkn : p.isin ? 'ISIN ' + p.isin : null;
  w.belege = Array.isArray(d.belege) ? d.belege.length : d.belege || 0;
  w.waehrung = d.waehrung || null;
  if (t || ein('stueck')) w.stueck = stk(Number(ein('stueck') || t.stueck));
  if (d.z && d.n) w.verh = T.splits.inWorten(Number(d.z), Number(d.n));
  const vorher = stueckIn(imEintrag(p, 'stueck_vorher')); if (vorher && w.verh) w.splitWird = T.vorschlag.splitWird(stk(vorher), stk(vorher * d.z / d.n));
  if (d.herkunft) w.fremd = (d.herkunft.namen || [])[0] || d.herkunft.symbol || null;
  if (d.alt_ct != null && d.eigen_ct != null) { w.alt = eur(d.alt_ct / 100); w.eigen = eur(d.eigen_ct / 100); w.nurTag = d.alt_ct === d.eigen_ct; }
  if (d.anschaffung) { w.tagNeu = datum(d.anschaffung); const alt = imEintrag(p, 'datum'); w.tagAlt = alt ? datum(alt.wert) : w.tag; }
  const gebucht = imEintrag(p, 'endbetrag', 'kaufpreis', 'erloes'), art = imEintrag(p, 'art'), kurs = p.art === 'kurs_unplausibel' ? inQuelle(p, 'kurs') : null;
  const vom = imEintrag(p, 'datum'), neu = d.aenderungen || [];
  if (vom) w.vom = datum(vom.wert);
  // Was auf beiden Seiten steht, in den Worten der Knöpfe: „9 Stück für 121,40 €“, „Kauf über 134,90 €“, „der Kauf vom 09.03.2026 über 130,00 €“
  const F = T.fragen, geldIn = a => a && Number(a.wert) ? geld(Math.abs(Number(a.wert)), a.waehrung) : null, nenne = a => a && (T.vorschlag.was[a] || T.art[a]) || null;
  const lautBeleg = inQuelle(p, 'endbetrag_eur', 'endbetrag', 'kaufpreis') || inQuelle(p, 'betrag'), sq = stueckIn(inQuelle(p, 'stueck')), se = stueckIn(imEintrag(p, 'stueck'));
  const werte = (s, b) => s && b ? F.fuer(T.papier.stk(stk(s)), b) : s ? T.papier.stk(stk(s)) : b;
  w.belegBetrag = geldIn(lautBeleg); w.belegStueck = sq ? T.papier.stk(stk(sq)) : null; w.belegWerte = werte(sq, w.belegBetrag); w.gebuchtWerte = werte(se, geldIn(gebucht));
  if (w.belegWerte && w.belegWerte === w.gebuchtWerte) {                       // nur der Tag ist anders, sonst nichts, was man nennen könnte
    const tb = (inQuelle(p, 'handelstag', 'zahltag', 'buchungstag') || {}).wert;
    [w.belegWerte, w.gebuchtWerte] = tb && vom && tb !== vom.wert && gebuchtAls(p) !== 'ausser_kraft' ? [F.vom(w.belegWerte, datum(tb)), F.vom(w.gebuchtWerte, w.vom)] : gebuchtAls(p) === 'ausser_kraft' ? [w.belegWerte, w.gebuchtWerte] : [null, null];
  }
  const artB = (inQuelle(p, 'art') || {}).wert || v.art, artE = art && art.wert, vb = !artB && !w.belegBetrag ? null : w.belegBetrag ? F.ueber(nenne(artB) || F.zahlung1, w.belegBetrag) : null;
  if (artE) { const lang = F.vomUeber(nenne(artE), w.vom, geldIn(gebucht)), der = MAENNLICH.includes(artE); w.derGebuchte = F.mitArtikel(lang, der); w.zumGebuchten = F.zuDem(lang, der); w.zumGebuchtenKurz = F.zuDem(F.vom(nenne(artE), w.vom), der); w.gebuchtVom = F.vomUeber(nenne(artE), w.vom); w.gebuchtUeber = geldIn(gebucht) ? F.ueber(nenne(artE), geldIn(gebucht)) : null; }
  if (vb) w.einWeiterer = F.weitererVorgang(vb, MAENNLICH.includes(artB));
  w.gleicheStueck = sq != null && sq === se; w.hatBeleg = mitBeleg(p);
  const ab = p.art === 'doppelt_verdacht' ? verschieden(p) : null;
  if (ab && artE) {                                    // „auf 134,90 € vom 10.03.2026“: nur, was sich ändert
    const tb = datum((inQuelle(p, 'handelstag', 'zahltag', 'buchungstag') || {}).wert), neuW = werte(ab.stueck ? sq : null, ab.betrag ? w.belegBetrag : null);
    w.auf = neuW ? F.vomUeber(neuW, ab.tag ? tb : null) : F.den(tb); w.meinen = F.meinen(nenne(artE), MAENNLICH.includes(artE)); w.behaelt = werte(ab.stueck ? se : null, ab.betrag ? geldIn(gebucht) : null) || F.den(w.vom);
  }
  const saldo = [inQuelle(p, 'saldo_neu'), imEintrag(p, 'saldo_neu')]; if (saldo.every(Boolean) && Number(saldo[0].wert) !== Number(saldo[1].wert)) [w.saldoNeu, w.saldoAlt] = saldo.map(a => geld(Number(a.wert), a.waehrung));
  // Zwei Fassungen eines Kontoauszugs, in denen genau eine Zeile anders ist: Die Knöpfe nennen die zwei Zahlungen, nicht die Kontostände
  const andere = [p.quelle, ((p.eintrag || {}).eintraege || [])[0]].map(s => ((s || {}).angaben || []).filter(a => a.feld === 'andere_zeile'));
  if (andere.every(l => l.length === 1)) [w.zeileNeu, w.zeileAlt] = andere.map(([a]) => geld(Number(a.wert), a.waehrung));
  w.zeilen = Number((inQuelle(p, 'zeilen') || {}).wert) || null;
  const zweite = ((((p.eintrag || {}).eintraege || [])[1] || {}).angaben || []).find(a => a.feld === 'endbetrag'); w.gebucht2 = geldIn(zweite);
  w.depot = (imEintrag(p, 'depot') || {}).wert || null; w.gewaehlt = (d.kandidaten || []).length > 1; w.vorgangStueck = p.art === 'kapitalmassnahme' ? vorgangStueck(p, dok) : null;
  if (p.unterart === 'derselbe_umsatz') w.zeilenBetrag = geldIn(inQuelle(p, 'betrag'));
  w.falsch = Object.keys(d.felder || {}).filter(f => f !== 'buchung'); w.fehlend = fehlende(p, dok); w.bankname = d.bankname || (inQuelle(p, 'name') || {}).wert || null;
  const nummern = ((extrakt(dok) || {}).daten || {}).mehrere; w.belegnummern = ((Array.isArray(nummern) ? nummern : []).map(x => /^(\d+) Belegnummern/.exec(x)).find(Boolean) || [])[1] || null;
  const teilung = (p.vorschlaege || []).map(x => x.werte && x.werte.buchung).find(b => b && b.art === 'split' && Number(b.verh_z) && Number(b.verh_n)); w.zuWahl = teilung ? F.neueFuerAlte(stk(Number(teilung.verh_z)), stk(Number(teilung.verh_n))) : null;
  if (neu.length === 1 && neu[0].feld === 'netto' && neu[0].neu != null) w.neu = eur(Math.abs(Number(neu[0].neu)));
  if (v.datum || v.zahltag) w.belegtag = datum(v.datum || v.zahltag);
  if (gebucht) w.gebucht = eur(Math.abs(Number(gebucht.wert)));
  if (art) { w.eintragArt = T.art[art.wert] || null; w.maennlich = MAENNLICH.includes(art.wert); }
  if (kurs) w.kurs = `${zahlText(Math.round(Number(kurs.wert) * 1e4) / 1e4)} ${waehrung(kurs.waehrung ?? 'EUR')}`.trim();
  if (p.art === 'kurs_unplausibel') {
    const letzter = inQuelle(p, 'letzter_kurs') || (d.tag ? null : imEintrag(p, 'letzter_kurs')); w.letzter = letzter ? datum(letzter.wert) : null;
    const kurz = a => a ? `${zahlText(Math.round(Number(a.wert) * 1e4) / 1e4)} ${waehrung(a.waehrung || 'EUR')}` : null, wort = x => x === 'EUR' ? 'Euro' : x || null;
    w.kursZahl = kurs ? zahlText(Math.round(Number(kurs.wert) * 1e4) / 1e4) : null; w.bankKurs = kurz(kurs); w.quelleKurs = kurz(imEintrag(p, 'kurs')); w.quelleEur = kurz(imEintrag(p, 'kurs_eur'));
    const alt = (imEintrag(p, 'waehrung') || {}).wert; w.kursAlt = kurs && alt ? `${w.kursZahl} ${waehrung(alt)}` : null;
    const da = D && kurs ? D.tranchen.filter(x => x.isin === isin).reduce((s, x) => s + x.rest, 0) : 0;
    if (da > 0) { w.wertProzent = eur(da * Number(kurs.wert) / 100); w.wertJeStueck = eur(da * Number(kurs.wert)); }
    w.waehrungNeu = wort((inQuelle(p, 'waehrung') || {}).wert); w.waehrungAlt = wort((imEintrag(p, 'waehrung') || {}).wert);
  }
  if (v.art) w.vorgang = ergebnis({ art: v.art, stueck: v.stueck, datum: v.datum || v.zahltag });
  w.vorgangBetrag = vb || w.vorgang || null;
  w.text = p.text || null;
  const x = wichtigste(k, p, dok);
  if (x) { const s = Number(x.soll), i = Number(x.ist), ww = waehrungVon(x, dok); w.soll = geld(s, ww); w.ist = geld(i, ww); w.probeDiff = geld(Math.abs(i - s), ww); w.weniger = s < i; }
  w.fehlt = fehlende(p, dok).map(feldName).join(', ') || null;
  w.wessen = T.pruef.fassung.wessen[dok && dok.dokument && dok.dokument.belegart] || T.pruef.fassung.wessen.sonst;
  w.angekuendigt = T.art[d.art] || null;
  return w;
}

// Was nach einer Antwort im Depot steht, für den Knopf: „Kauf von 10 Stück am 12.03.2026“, „Split (aus 1 Stück werden 3) am …“, „Gebühr über 4,50 €“;
// was von einer Steuer oder Gebühr zurückkommt, ist eine Erstattung
export function ergebnis(b, wie = null) {
  const V = T.vorschlag, was = ['steuer', 'gebuehr'].includes(b.art) && Number(b.netto ?? b.betrag) > 0 ? V.erstattung : V.was[b.art] || T.art[b.art] || b.art, tag = b.datum ? datum(b.datum) : null, n = x => Number(x) ? zahlText(Number(x), 0) : null;
  if (b.art === 'split') return V.ergebnis(was, n(b.verh_z) && n(b.verh_n) ? V.klammer(T.splits.inWorten(Number(b.verh_z), Number(b.verh_n))) : null, tag, wie);
  const geldArt = ['dividende', 'ausschuettung', 'kupon', 'kapitalrueckzahlung', 'gebuehr', 'steuer', 'vorabpauschale', 'thesaurierung', 'einzahlung', 'auszahlung'].includes(b.art), n_ = Number(b.netto ?? b.betrag);
  return V.ergebnis(was, geldArt ? (n_ ? V.ueberBetrag(geld(Math.abs(n_), b.waehrung)) : null) : Number(b.stueck) ? V.vonStueck(stk(Number(b.stueck))) : null, tag, wie);
}

// Rechnung: {name, zeilen: [{name, sub, text, zwischen, kurs}], schluss: {name, sub, text, art}}. art 'offen': gestrichelt, das ist zu klären.
const rechnungVon = (k, p, dok) => p.art === 'rechenprobe' ? probeRechnung(wichtigste(k, p, dok), dok) : null;
// Eine Probe, die nicht aufgeht: die Schritte, errechnet, gedruckt, Unterschied
export function probeRechnung(x, dok) {
  if (!x || x.soll == null || x.ist == null) return null;
  const R = T.fragen.re, z = (name, text, mehr = {}) => ({ name, text, ...mehr }), v = vorgang(dok) || {}, e = (extrakt(dok) || {}).daten || {};
  const soll = Number(x.soll), ist = Number(x.ist), ww = waehrungVon(x, dok), a = e.auszug || {}, saldo = x.name === 'saldo';
  let zeilen = [];
  if (saldo) {
    const us = (e.konto_umsaetze || []).map(u => Number(u.betrag)).filter(isFinite), alt = zahl(a.saldo_alt);
    const ein = us.filter(b => b > 0).reduce((s, b) => s + b, 0), aus = us.filter(b => b < 0).reduce((s, b) => s + b, 0);
    // nur, wenn die gelesenen Zeilen wirklich den errechneten Stand ergeben; sonst stünde hier eine Rechnung, die nicht stimmt
    if (alt != null && Math.abs(alt + ein + aus - soll) < 0.005) zeilen = [z(R.saldoAlt, geld(alt, ww), { sub: a.von ? T.fragen.am(datum(a.von)) : null }), z(R.ein, geld(ein, ww, true)), z(R.aus, geld(aus, ww))];
  } else if (x.name === 'stueck_x_je') {
    zeilen = [zahl(v.stueck) != null ? z(feldName('stueck'), stueck(zahl(v.stueck))) : null, zahl(v.je_stueck) != null ? z(feldName('je_stueck'), zahlText(zahl(v.je_stueck)) + ' ' + waehrung(v.je_stueck_waehrung || v.brutto_waehrung || 'EUR'), { kurs: true }) : null];
  } else if (x.name === 'netto') {
    const schritt = (f, minus) => { const inEur = v[f + '_eur'] != null, b = zahl(inEur ? v[f + '_eur'] : v[f]); return b ? z(T.fragen.schritt[f] || feldName(f), geld(minus ? -Math.abs(b) : b, inEur ? 'EUR' : v[f + '_waehrung'] || v.brutto_waehrung)) : null; };
    zeilen = [schritt('brutto'), ...['quellensteuer', 'kest', 'soli', 'kist', 'spesen'].map(f => schritt(f, true))];
  } else if (x.name === 'endbetrag' || x.name === 'kurswert') {
    zeilen = [zahl(v.stueck) != null ? z(feldName('stueck'), stueck(zahl(v.stueck))) : null, zahl(v.kurs) != null ? z(feldName('kurs'), zahlText(zahl(v.kurs)) + ' ' + waehrung(v.kurs_waehrung || 'EUR'), { kurs: true }) : null,
      ...(x.name === 'endbetrag' ? (v.betraege || []).filter(b => b.rolle && zahl(b.betrag) && !/netto|endbetrag|brutto/.test(b.rolle)).slice(0, 6).map(b => z(feldName(b.rolle), geld(zahl(b.betrag), b.waehrung))) : [])];
  }
  zeilen = zeilen.filter(Boolean);
  zeilen.push(z(R.errechnet, geld(soll, ww), { zwischen: zeilen.length > 0 }), z(saldo ? R.lautBank : R.lautBeleg, geld(ist, ww), { sub: saldo && a.bis ? T.fragen.am(datum(a.bis)) : null }));
  return { name: T.pruef.probe[x.name] || R.beleg, zeilen, schluss: z(R.unterschied, geld(Math.round((ist - soll) * 100) / 100, ww, true), { art: 'offen' }) };
}

export function frage(p, dok = null) {
  const k = schluessel(p, dok), a = T.fragen.art[k] || T.fragen.sonst, w = worte(k, p, dok), sag = x => typeof x === 'function' ? x(w) : x;
  const d = p.daten || {}, moeglich = [...new Set([...(p.antworten || []), ...(p.eigene || []).map(e => e.antwort)])].filter(x => x !== 'spaeter' && (k === 'sonst' || antwortGeht(p, dok, x)));
  const wartet = !!p.wartet;
  let haupt = null, neben = [], auch = [];
  if (k === 'sonst') neben = moeglich.slice();
  else if (!wartet) {
    // ein Schreiben, in dem erkennbar nichts zum Eintragen steht: ablegen ist die Antwort
    const nurSchreiben = p.unterart === 'unbekannt' && d.schreiben && !d.vorgang;
    const ps = daneben(p, dok), x = wichtigste(k, p, dok), art = p.art === 'doppelt_verdacht' && k === p.art && moeglich.includes('teil') ? 'doppelt_verdacht/teil' : p.art === 'doppelt_verdacht' && k === p.art && w.gleicheStueck && !w.hatBeleg && !w.gewaehlt && !verschieden(p) ? 'doppelt_verdacht/derselbe'
      : k === 'rechenprobe' && ps.length === 1 && Math.abs(Number(x.ist) - Number(x.soll)) < 0.055 ? 'rechenprobe/gerundet' : p.unterart === 'kontobuchung' && w.grund === 'fehlt' ? k + '/fehlt' : gebuchtAls(p) === 'ausser_kraft' && w.belegWerte && w.gebuchtWerte && w.belegWerte !== w.gebuchtWerte ? k + '/anders' : k;
    const [erst, dann, still = []] = k === 'wahl' ? [[], ['quittieren']] : nurSchreiben ? [['ablegen'], ['werte_buchen', 'neu_lesen']] : RANG[art] || RANG[k] || RANG[`${p.art}/${p.unterart}`] || RANG[p.art];
    const geht = x => x in WEGE ? WEGE[x](p, dok) : moeglich.includes(x);
    haupt = erst.find(geht) || null;
    neben = dann.filter(x => x !== haupt && geht(x)).slice(0, 3);
    auch = still.filter(geht);
  }
  const rest = moeglich.filter(x => x !== haupt && !neben.includes(x));
  const eigen = EIGENE[k] !== undefined ? EIGENE[k] : EIGENE[`${p.art}/${p.unterart}`] ?? EIGENE[p.art] ?? null;
  return { k, worte: w, titel: sag(a.titel), satz: sag(a.satz) || p.text || '', mehr: sag(a.mehr) || null, rechnung: rechnungVon(k, p, dok), haupt, neben, wartet, eigen, daneben: DANEBEN[k] || [],
    leise: [...auch, ...rest.filter(x => x !== 'ignorieren'), 'spaeter', ...rest.filter(x => x === 'ignorieren')],
    name: x => sag((a.knopf || {})[x]) || sag(T.fragen.knopf[x]) || T.pruef.antwort[x] || x, hilfe: x => sag((a.hilfe || {})[x]) || sag(T.fragen.hilfe[x]) || '' };
}

// Zusatz in der Liste und über der Frage: ihr Gegenstand (Name in der Quelle, Papier, Nummer oder Datei), dazu Art, Stück und Tag, damit
// sich viele gleichartige Fragen ohne Aufklappen unterscheiden
export function zusatz(p, dok = null) {
  const w = worte(schluessel(p, dok), p, dok), eingang = dok && dok.dokument, q = (...f) => (inQuelle(p, ...f) || {}).wert || null;
  if (['neues_depot', 'neues_konto'].includes(p.unterart)) return [`${p.unterart === 'neues_konto' ? T.fragen.angabe.konto : T.fragen.angabe.depot} ${w.nummer || q('depot_nummer', 'konto') || ''}`.trim(), w.papier !== p.isin && w.papier !== q('isin') && w.papier || q('name')].filter(Boolean).join(', ');
  const name = p.art === 'unbekanntes_papier' ? (p.daten && p.daten.bankname) || q('name') || w.kennung
    : q('anrecht') || (w.papier !== p.isin && w.papier !== q('isin') && w.papier) || q('name') || w.papier || (eingang && eingang.dateiname) || q('datei', 'text') || (((p.quelle || {}).dokumente || [])[0] || {}).dateiname;
  if (p.unterart === 'kontobuchung') return [w.eintragArt, p.daten.bankkonto_name, w.tag].join(', ');
  const art = imEintrag(p, 'art'), s = p.art === 'kapitalmassnahme' ? imEintrag(p, 'stueck') || inQuelle(p, 'stueck') : null;
  if (p.art === 'kapitalmassnahme' && (art || s)) return [name, art && (T.art[art.wert] || art.wert), s && T.papier.stk(stk(Number(s.wert))), w.tag || (q('buchungstag', 'zahltag', 'handelstag') ? datum(q('buchungstag', 'zahltag', 'handelstag')) : null)].filter(Boolean).join(', ');
  return [name, w.tag || (eingang && eingang.belegdatum ? datum(eingang.belegdatum) : null)].filter(Boolean).join(', ');
}
// Der Zusatz je Frage einer Liste, so dass keine zwei Zeilen gleich sind: Gleiche bekommen nacheinander Art, Stück, Betrag und Datei dazu,
// soweit sie sich darin unterscheiden, zuletzt die Belegnummer. liste: [{ p, dok }]
export function zusaetze(liste) {
  const wert = (p, f) => { const a = imEintrag(p, f) || inQuelle(p, f); return a && a.wert != null ? a : null; };
  const mehr = [({ p }) => { const a = wert(p, 'art'); return a && (T.art[a.wert] || a.wert); },
    ({ p }) => { const s = VERBORGEN.an ? null : wert(p, 'stueck'); return s && T.papier.stk(stk(Number(s.wert))); },
    ({ p }) => { const b = VERBORGEN.an ? null : wert(p, 'betrag'); return b && geld(Number(b.wert), b.waehrung); },
    ({ p, dok }) => dok && dok.dokument ? dok.dokument.dateiname : (((p.quelle || {}).dokumente || [])[0] || {}).dateiname, ({ p }) => p.dokument_id && T.sicher.beleg(p.dokument_id)];
  const z = liste.map(x => ({ x, text: zusatz(x.p, x.dok), titel: frage(x.p, x.dok).titel }));
  for (const was of mehr) {
    const gleiche = new Map();
    for (const e of z) { const k = e.titel + '|' + e.text; gleiche.set(k, [...(gleiche.get(k) || []), e]); }
    for (const l of gleiche.values()) {
      const neu = l.length > 1 ? l.map(e => was(e.x) || '') : [];
      if (new Set(neu).size > 1) l.forEach((e, i) => { if (neu[i] && !e.text.split(', ').includes(neu[i])) e.text = [e.text, neu[i]].filter(Boolean).join(', '); });
    }
  }
  return z.map(e => e.text);
}
