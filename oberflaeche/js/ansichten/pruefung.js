// Eine Frage auf „Belege“ (api_formate.md 1.5, 6): pruefFall() zeichnet jede Art im selben Aufbau aus fragebild.js, rechts der
// Beleg mit den markierten Stellen. Was die Frage sagt und welchen Rang die Antworten haben, steht in fragen.js; hier stehen je Art
// nur, was der Aufbau nicht schon zeigt (Felder, Herleitungen), und was ein Knopf sendet.
import { $, el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { D, E, datenstand, depotBereit, depotListe, depotName, liste, liste as liste_, papier } from '../daten.js';
import { VERBORGEN, betrag, datum, eur, nf2, stk, waehrung, zahlText } from '../format.js';
import { leseZahl } from '../zahl.js';
import { S, adresse, gehe, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { erkl, erklAn } from '../ui/erklaerung.js';
import { haken, knopf, leereAnsicht, linkKnopf } from '../ui/bausteine.js';
import { belegWeg, seitenBild } from '../ui/beleg.js';
import { auswahl, fehlerBand, ladeFehler, textFeld, zahlFeld } from '../ui/felder.js';
import { felderMarkieren, fehlerText, toast } from '../ui/meldung.js';
import { depotFeld } from '../ui/depotfeld.js';
import { kaufLink } from '../ui/rahmen.js';
import { strichEl } from '../ui/rechnung.js';
import { stueckWoher, vorschlaegeEl, zuordnenEl } from './vorschlaege.js';
import { anWahl, aufdecken, eigeneFelder, eintragEl, gleicheFalten, kuerzen, kurzEl, kurzeZeile, quelleEl, wegEl, zweifelEl } from './fragebild.js';
import { schmal } from '../ui/breite.js';
import { neuLaden, rueckfrage, stillAktualisieren } from './aktionen.js';
import { allgemeineMaske, papierWahl } from './eingabe.js';
import { belegWaehlen, reihenfolge, splitSatz } from './belege.js';
import { namenEindeutig, nummerEl } from './zuordnung.js';
import { bankVorschlag, buchungDerFrage, buchungNr, eingetragenerBetrag, ergebnis, fehlende, feldName, frage, gebuchtAls, geld, istWahl, kontoBetrag, kontoZeile, nurEndbetrag, nurStueck, probeRechnung, proben as probenVon, unklar, vorgang, zusatz } from './fragen.js';

// Antwort senden; Wirkung ist über Korrekturen bzw. Buchungen rücknehmbar (api_formate.md 6)
const zeitpunktKurz = s => s ? datum(String(s).slice(0, 10)) : '';
const BUCHT = ['so_buchen', 'werte_buchen', 'weiterer', 'von_hand', 'wie_vorschlag', 'andere_art', 'korrigieren', 'beleg_stimmt'];
// ohne neue Buchung oder Korrektur entschieden: zurück geht es, indem die Frage wieder aufgeht (der Server nimmt die Wirkung mit zurück)
const WERTE_BLEIBEN = ['behalten', 'fassung_alt', 'auszug_neu', 'prozent', 'je_stueck', 'waehrung_neu', 'waehrung_alt'];
const WIEDER = ['ignorieren', 'erledigt', 'ablegen', ...WERTE_BLEIBEN, 'kurs_ok', 'sperren', 'handkurs'];
const GEGENWERTE = [...WERTE_BLEIBEN, 'laut_beleg', 'fassung_neu'];
const TEILUNG = ['split', 'unechter_split', 'split_verdacht'];
// „Nein“ auf eine Frage, die der Knopf ganz beantwortet: sofort, mit „Rückgängig“, ohne Fenster nach einem Grund
const GLEICH_NEIN = ['tag_pruefen', 'anderes_depot', 'ignoriertes_depot', ...TEILUNG];
const FRAGLICH = ['steuer_pruefen', 'gutschrift_pruefen', 'anrecht_pruefen'];
const NACH_ANTWORT = new Map();   // Prüfpunkt-ID → Satz, warum die Frage nach der letzten Antwort offen blieb
// Was gebucht wurde, in einem Satzteil („Split 4:1 für Kranich Logistik AG gebucht“); sonst, was die Antwort bewirkt hat
async function wirkung(p, antwort, buch) {
  // vorhandene Buchung bestätigt, umgehängt oder zurückgenommen: dabei wurde nichts gebucht
  if (p.unterart === 'tag_pruefen') return T.pruef.fertig[antwort === 'ignorieren' ? 'tag_bleibt' : 'anderer_tag'];
  if ((p.eigene || []).some(e => e.antwort === antwort)) return T.pruef.fertig[antwort];
  if (GEGENWERTE.includes(antwort)) return T.pruef.antwort[antwort];
  if (FRAGLICH.includes(p.unterart) && antwort !== 'andere_art') return T.pruef.fraglich.fertig[antwort] || T.pruef.antwort[antwort] || antwort;
  const b = buch.length ? await api(`/api/buchungen/${buch[0]}`).then(r => r.buchung, () => null) : null;
  if (!b || !b.art) return T.pruef.fertig[antwort] || T.pruef.antwort[antwort] || antwort;
  const verh = b.art === 'split' && b.verh_z && b.verh_n ? ` ${zahlText(Number(b.verh_z), 0)}:${zahlText(Number(b.verh_n), 0)}` : '';
  return T.pruef.gebucht((T.art[b.art] || b.art) + verh, b.isin ? papier(b.isin).name : '', buch.length - 1);
}
// Die Frage nach dieser in der Reihenfolge der Liste (sonst die davor); wartende Fragen brauchen keine Antwort
export function naechsteFrage(p) {
  const ids = reihenfolge(), i = ids.indexOf(String(p.id));
  return i < 0 ? '' : ids[i + 1] || ids[i - 1] || '';
}
// Nach einer Antwort steht der Fokus auf dem Titel der nächsten Frage, auch wenn sie noch einmal neu gezeichnet wird; sobald der
// Nutzer selbst etwas tut, nicht mehr
let zumTitel = false;
const selbstTaetig = () => { zumTitel = false; for (const e of ['keydown', 'pointerdown']) document.removeEventListener(e, selbstTaetig, true); };
const fokusNachziehen = () => { zumTitel = true; for (const e of ['keydown', 'pointerdown']) document.addEventListener(e, selbstTaetig, true); };
export const titelFokus = h => { if (zumTitel && h && h.isConnected) h.focus({ preventScroll: true }); };
// Nach einem Sammelfenster: neu laden, der Fokus geht auf den Titel dessen, was jetzt offen ist
export const neuGefragt = () => { fokusNachziehen(); return neuLaden(); };
// „Rückgängig“: Der Server nimmt die Antwort als Ganzes zurück und öffnet die Frage; sie steht wieder da und hat den Fokus
async function antwortZurueck(p, senden, meldung = T.akt.zurueckgenommen) {
  let r;
  try { r = await senden(); } catch (e) { toast(fehlerText(e)); await neuLaden(); return; }
  toast(typeof meldung === 'function' ? meldung(r) : meldung);
  NACH_ANTWORT.delete(p.id);
  fokusNachziehen();
  history.replaceState(null, '', adresse('belege', '', { t: hier(), p: String(p.id), pa: '' }));
  await neuLaden(); nachlauf();
}
// fertig: aus einem Fenster heraus gesendet; es schließt, sobald die Antwort angekommen ist
async function antworte(p, antwort, werte, band, grund, extra = {}, fertig = () => {}) {
  ersetze(band);
  try {
    await depotBereit();   // lädt das Depot nach der letzten Antwort noch im Hintergrund: mit seinem Datenstand senden
    const r = await sende(`/api/pruefliste/${p.id}`, { antwort, werte: werte || {}, grund: grund || T.pruef.antwort[antwort] || antwort, datenstand: D.datenstand, ...extra });
    fertig();
    const korr = r.korrekturen || [], buch = r.buchungen || [];
    // fragliche Buchungen: ersetzt oder zurückgenommen: dafür gibt es keinen Weg zurück in einem Schritt
    const kb = r.kontobuchung;
    const rueck = FRAGLICH.includes(p.unterart) && antwort !== 'anderes_papier' ? null : kb ? kb.verlauf && (() => antwortZurueck(p, () => sende(`/api/kontobuchungen/${kb.id}/ruecknahme`, { verlauf: kb.verlauf, weitere: kb.weitere || [], grund: T.akt.rueckgaengigGrund, trotzdem: true }))) : korr.length || (r.neu || []).length ? () => antwortZurueck(p, () => sende(`/api/pruefliste/${p.id}/rueckgaengig`, { neu: r.neu || [], korrekturen: korr, verbunden: r.verbunden, grund: T.akt.rueckgaengigGrund }))
      : WIEDER.includes(antwort) ? () => antwortZurueck(p, () => api('/api/pruefliste/wieder_oeffnen', { daten: { ids: [p.id] } }), r2 => T.belege.wiederOffen(1, r2.verworfen)) : null;
    // Bleibt die Frage offen oder hat eine buchende Antwort nichts gebucht: nicht stumm zur Liste, sondern an der Frage sagen, warum
    const offen = r.pruefpunkt && r.pruefpunkt.status === 'offen' && antwort !== 'spaeter';
    const nichts = BUCHT.includes(antwort) && !buch.length && !korr.length;
    if (offen) {                       // an der Frage bleiben; der Satz steht oben an ihr, bis sie erledigt ist
      NACH_ANTWORT.set(p.id, r.hinweis || T.pruef.bleibtOffen(T.pruef.antwort[antwort] || antwort));
      toast(T.pruef.gespeichertOffen, rueck);
      await neuLaden(); nachlauf();
      return;
    }
    if (r.wieder_in_kraft) toast(r.hinweis, rueck);
    else if (p.unterart === 'fassung' && antwort === 'weiterer' && !(buch.length && p.daten.ausser_kraft)) toast(T.pruef.erledigt(T.pruef.fassung.fertig), rueck);   // ein Auszug ohne Käufe bucht nichts, eingelesen ist er doch
    else if (nichts) toast(r.hinweis || T.pruef.nichtsGebucht, rueck);
    else toast(T.pruef.erledigt(await wirkung(p, antwort, buch)), rueck);
    NACH_ANTWORT.delete(p.id);
    fokusNachziehen();
    gehe({ p: naechsteFrage(p) });
    await neuLaden();
    nachlauf();
  } catch (e) {
    if (e.grund === 'veraltet') { fertig(); await neuLaden(); toast(T.pruef.veraltet); return; }
    const f = (e.daten && e.daten.fehler) || {};
    if (e.status === 409 && ['mehrere_belege', 'doppelt_verdacht'].includes(e.grund) && !(werte || {}).trotzdem) {
      ersetze(band);
      bedenkenFrage(p, null, antwort, werte, e.grund, f.merkmale && f.merkmale.length ? f.merkmale : [f.text || fehlerText(e)], extra);
      return;
    }
    if (e.status === 409 && e.grund === 'schon_zugeordnet' && f.depot) { ersetze(band, fehlerBand(T.pruef.schonZugeordnet(f.depot))); throw e; }
    if (e.status === 409 && e.grund === 'storno_ohne_feld' && f.felder_offen) { ersetze(band, fehlerBand(T.pruef.stornoOhneFeld(f.felder_offen.map(n => T.felder[n] || n).join(', ')))); throw e; }
    ersetze(band, fehlerBand(fehlerText(e)));
    if (e.code === 'regel' && band.isConnected) felderMarkieren(e.felder, band.parentElement);
    throw e;
  }
}
// Depot der Frage (api_formate 1.5): depot, sonst daten.depot; depots/depot_hinweis für die Auswahl
const frageDepot = p => ({ vorgabe: p.depot !== undefined ? p.depot : (p.daten && p.daten.depot) || null, depots: p.depots || null, hinweis: p.depot_hinweis || null });

// Wartende Belege laufen nach einer Antwort im Hintergrund weiter (api_formate 16): solange der Datenstand wächst, eine
// Zeile „… werden noch verarbeitet“ zeigen und danach einmal neu laden. Zahl, wenn der Status sie nennt (belege.wartend).
let nachlaufAktiv = false, nochmal = false;           // nochmal: eine Antwort kam, während der Lauf davor gerade zu Ende ging
export async function nachlauf() {
  if (nachlaufAktiv) { nochmal = true; return; }
  nachlaufAktiv = true; nochmal = false;
  const zeile = el('div', { class: 'nachlauf', role: 'status' }, T.pruef.nachlauf(null));
  let stand = datenstand(), ruhig = 0, gezeigt = false;
  try {
    for (let i = 0; i < 300 && ruhig < 2; i++) {
      await new Promise(r => setTimeout(r, 2000));
      let st; try { st = await api('/api/status', { keinWiederholen: true }); } catch (e) { break; }
      const wartend = st.belege && st.belege.wartend;
      if (st.datenstand !== stand || wartend > 0) {
        ruhig = 0; stand = st.datenstand;
        zeile.textContent = T.pruef.nachlauf(wartend || null);
        if (!gezeigt) { document.body.append(zeile); gezeigt = true; }
      } else ruhig++;
    }
    if (gezeigt) await stillAktualisieren();
  } finally { zeile.remove(); nachlaufAktiv = false; }
  if (nochmal) nachlauf();
}

// Zusammengefasste Fragen: betroffene Stichtage (Bestandsabgleich) bzw. wartende Belege (Überverkauf) zugeklappt
function betroffenEl(p) {
  const d = p.daten || {};
  const tage = Array.isArray(d.stichtage) && d.stichtage.length > 1 ? d.stichtage : null;
  const belege = Array.isArray(d.belege) && d.belege.length > 1 ? d.belege : null;
  if (!tage && !belege) return null;
  const liste = el('ul', { class: 'ergebnisse kurz' });
  const auf = el('details', { class: 'auf gruppe betroffen' }, el('summary', null, tage ? T.pruef.betroffenTage(tage.length, datum(d.von || tage[0]), datum(d.bis || tage[tage.length - 1]))
    : T.pruef.betroffenBelege(belege.length)), liste);
  auf.addEventListener('toggle', () => {
    if (!auf.open || liste.childElementCount) return;
    if (tage) ersetze(liste, tage.map(t => el('li', null, datum(t))));
    else ersetze(liste, belege.map(id => {
      const name = el('span', { class: 'datei ende' }, el('bdi', null, T.belege.belegNr(id))), weg = belegWeg(id, { von: T.belege.belegNr(id) });
      liste_(`/api/dokumente/${id}`).then(r => { ersetze(name, el('bdi', null, r.dokument.dateiname)); name.title = r.dokument.dateiname; weg.setAttribute('aria-label', `${T.beleg.ansehen}, ${r.dokument.dateiname}`); }).catch(() => {});
      return el('li', null, name, weg);
    }));
  });
  return auf;
}

// ───── eine Frage zeichnen ─────
// Die Aufstellung einer Frage (Daten aus fragen.js): Zeilen, darunter das Ergebnis; ein ungeklärter Unterschied steht im Textmarker
// auf einem gestrichelten Strich
export function aufstellung(r) {
  if (!r) return null;
  const kopf = z => el('th', { scope: 'row', role: 'rowheader' }, z.name, z.sub ? el('span', { class: 'sub' }, z.sub) : null), s = r.schluss;
  return el('table', { class: 're ohne-balken fr-re', role: 'table', 'aria-label': r.name }, el('tbody', { role: 'rowgroup' },
    r.zeilen.map(z => el('tr', { role: 'row', class: z.zwischen ? 'fr-zwischen' : null }, kopf(z), el('td', { class: 'n', role: 'cell' }, el('span', { class: z.kurs ? 'kurs' : 'betrag' }, z.text)))),
    s ? el('tr', { class: 'su', role: 'row' }, kopf(s), el('td', { class: 'n', role: 'cell' }, strichEl({ art: s.art, grund: null }, s.art === 'offen' && s.text ? el('mark', null, s.text) : s.text || el('span', { class: 'platz' })))) : null));
}
const auf = (titel, props, ...inhalt) => el('details', { class: 'auf fr-auf', ...props }, el('summary', null, titel), inhalt);

// Fertige Vorschläge des Servers zuerst; das Formular und die übrigen Antworten zugeklappt darunter
// Bei „Welcher Betrag stimmt?“ stehen die zwei Beträge und der eigene schon als Antworten da
const OHNE_VORSCHLAG = ['tag_pruefen', 'betrag', 'ohne_papier', 'storno_ohne_original', 'teilstorno', 'neues_depot', 'neues_konto', 'quelle_pruefen'];
const mitVorschlag = p => !!(p.vorschlaege && p.vorschlaege.length) && !OHNE_VORSCHLAG.includes(p.unterart);
// die Ansicht erklärt diese Fragen selbst, der Servertext stünde doppelt da
const OHNE_TEXT = ['neues_depot', 'neues_konto', 'fassung', 'zweimal_gebucht'];

// „Betrifft …“ steht als eigene Aufstellung da; im Satz des Servers fällt es dann weg
const ohneBetrifft = (p, text) => betroffenEl(p) ? text.replace(/\s*Betrifft [\d.]+ ((?:Stichtage|Depotauszüge), [\d.]+ bis [\d.]+|Belege)\.?\s*$/, '') : text;
// dieselbe Frage steht auch im Vergleich mit der Bank: von dort geht es zur nächsten dort
const hier = () => S.t === 'bank' ? 'bank' : 'pruefen';
export async function pruefFall(box, p) {
  const band = el('div', { class: 'band-platz' });
  const titel = (f, dok) => { const z = zusatz(p, dok); return [z ? el('p', { class: 'fr-wozu' }, z) : null, el('h2', { id: 'h-frage', tabindex: '-1' }, f.titel)]; };
  if (!box.childElementCount) ersetze(box, titel(frage(p), null), el('p', { class: 'muted' }, T.allg.laedt));
  let dok = null;
  try { if (p.dokument_id) dok = await liste(`/api/dokumente/${p.dokument_id}`); }
  catch (e) { if (e.status !== 404) { ersetze(box, titel(frage(p), null), ladeFehler(T.laden.beleg, e, () => pruefFall(box, p))); return; } }
  // beim ersten Laden kann das Depot noch fehlen (die Liste wartet nicht darauf); die Formulare brauchen es
  if (!D) { await depotBereit(); if (!D) { ersetze(box, titel(frage(p, dok), dok), fehlerBand(T.app.startFehler(''))); return; } }
  const f = frage(p, dok), vorschlag = mitVorschlag(p);
  const fn = ['neues_depot', 'neues_konto'].includes(p.unterart) ? depotWahl : FRAGLICH.includes(p.unterart) ? fraglich : KOERPER[p.art] || allgemein;
  // was die Art dazutut: { wahl: Antworten, die erst nach einer Wahl gehen (anWahl), oben, form (links), felder (Feld zu einer Antwort), rechts, breit (unter beiden Spalten), einzeln, tun, namen, ids, hier, haupt }
  const k = await fn({ p, dok, band, f, vorschlag });
  if (!box.isConnected) return;
  // warum die Frage (wieder) offen ist: nach der eigenen Antwort eben, sonst von selbst wieder geöffnet (wieder_offen des Servers)
  const wo = p.wieder_offen, nach = NACH_ANTWORT.get(p.id) || (wo ? T.pruef.wiederOffen(zeitpunktKurz(wo.am), wo.grund) : null);
  const ursache = T.fragen.ursache[(p.daten || {}).ursache], wasTun = splitSatz(p);
  const eigene = eigeneFelder(p, (a, werte) => antworte(p, a, werte, band).catch(() => {}));
  const tun = { ...standard(p, dok, band, f), ...Object.fromEntries(Object.entries(eigene).map(([a, e]) => [a, e.tun])), ...k.tun }, namen = k.namen || {}, name = a => namen[a] || f.name(a);
  NAMEN = { id: p.id, name };
  // was ein Vorschlag ohne eigene Werte schon anbietet, steht nicht noch einmal unter „Andere Angaben“
  const alsVorschlag = vorschlag ? p.vorschlaege.filter(v => !Object.keys(v.werte || {}).length).map(v => v.antwort) : [];
  const dort = a => (k.hier || []).includes(a) || alsVorschlag.includes(a), geht = a => a && tun[a] !== null && tun[a] !== undefined && !dort(a);
  // Hauptknopf nur einer: liegt ein Vorschlag bereit, ist er es
  const hauptA = k.haupt !== undefined ? k.haupt : f.haupt, neben = [f.haupt, ...f.neben].filter(a => a && a !== hauptA);
  // was die Antwort bewirkt, steht beim Darüberfahren am Knopf und für alle zusammen im Aufklapper darunter
  const bau = (a, art) => erklAn(typeof tun[a] === 'string' ? eigenMarke(linkKnopf(name(a), tun[a], art), a === f.eigen)
    : knopf(name(a), { id: (k.ids || {})[a], 'data-schreibt': '', 'data-antwort': a, 'data-eigen': a === f.eigen ? '' : null, onclick: tun[a] }, art), f.hilfe(a));
  // eine Antwort mit ihrem Feld und einer kurzen Zeile, was sie ändert
  const weg = (a, art) => wegEl(bau(a, art), kurzeZeile(f.hilfe(a)), (k.felder || {})[a] || (eigene[a] || {}).feld || null);
  const spaeter = () => linkKnopf(name('spaeter'), adresse('belege', '', { t: hier(), p: naechsteFrage(p) }), 'leise');
  const leise = f.leise.filter(a => a !== 'spaeter' && geht(a));
  // die eigene Eingabe steht neben den Vorschlägen, nie erst unter „Andere Angaben“
  const offenDaneben = vorschlag ? [...f.daneben, ...Object.keys(eigene)].filter((a, i, l) => geht(a) && l.indexOf(a) === i) : [];
  const wege = l => l.length ? el('div', { class: 'fr-antworten' }, l) : null;
  // „Hast du den Beleg?“: erst Ja (hochladen), dann die Buchung, zu der die Zahlung schon gehören kann, dann Nein (laut Konto eintragen)
  const beleg = vorschlag && p.art === 'beleg_fehlt' && !p.wartet, ja = beleg ? wege([weg('hochladen', 'haupt')]) : null, zu = vorschlag ? zuordnenEl(p, antworte, band) : null;
  const reihe = wege([geht(hauptA) && !beleg && !offenDaneben.includes(hauptA) ? weg(hauptA, vorschlag ? '' : 'haupt') : null, ...neben.filter(a => geht(a) && !offenDaneben.includes(a)).map(a => weg(a, ''))].filter(Boolean));
  const leiseReihe = l => l.length ? el('div', { class: 'knopfreihe fr-leise' }, l) : null;
  // mit Feld, mit einer Wahl davor oder in einer Frage, die wartet: ein ganzer Knopf mit seiner Zeile
  const ganz = a => (k.felder || {})[a] || (k.wahl || {})[a] || p.wartet && a !== 'ignorieren', leiseMitFeld = leise.filter(a => ganz(a) && !offenDaneben.includes(a)).map(a => weg(a, ''));
  const antworten = [reihe, wege(leiseMitFeld), leiseReihe([vorschlag || p.wartet ? null : spaeter(), ...leise.filter(a => !ganz(a) && !offenDaneben.includes(a)).map(a => bau(a, 'leise'))].filter(Boolean))];
  const eigenes = [k.form, k.grund, vorschlag ? null : band, antworten];
  // Aufbau jeder Frage: Quelle und Eintrag (nebeneinander, wo Platz ist), die Herleitung (nur wo gerechnet wird), der Zweifel, die Antworten
  // Eine Rechnung aus Quelle und Eintrag steht gleich unter dem Eintrag; Felder, Bilder und was beim Tippen mitrechnet, bei den Antworten
  const oben = k.oben !== undefined ? k.oben : aufstellung(f.rechnung), rechnung = oben && oben.matches && oben.matches('#probe,.fr-re') ? oben : null;
  // ein Satz Zweifel: Passt ein Split noch nicht, ist es der Grund dafür; wartet die Frage, muss der Nutzer nichts tun
  const wege_ = vorschlag ? [ja, zu, vorschlaegeEl(p, antworte, band, { hauptknopf: !p.wartet && !beleg && p.unterart !== 'ignoriertes_depot', wahl: istWahl(p), nein: beleg }), wege(offenDaneben.map(a => weg(a, ''))), band,
    antworten.some(Boolean) ? el('details', { class: 'auf fr-auf andere-angaben' }, el('summary', null, T.vorschlag.anders), eigenes) : null, p.wartet ? null : leiseReihe([spaeter()])] : eigenes;
  const links = el('div', { class: 'fr-links' }, rechnung ? null : oben,
    wasTun ? kurzEl(wasTun, { class: 'pfall-text', id: 'wasTun' }) : zweifel(ohneBetrifft(p, f.satz), f.mehr), p.wartet && p.wartet_beleg && p.wartet_beleg.antwort_noetig ? el('p', { class: 'pfall-text', id: 'wartetAuf' }, el('a', { href: adresse('belege', '', { t: 'pruefen', p: String(p.wartet_beleg.frage_id), pa: '' }) }, T.fragen.wartetZurFrage))
      : p.wartet ? el('p', { class: 'pfall-text', id: 'wartetAuf' }, T.fragen.wartetSatz, ' ', erkl(T.fragen.mehrDazu, T.fragen.wartetMehr)) : null, ursache && !istWahl(p) ? el('p', null, ursache) : null,
    p.wartet ? auf(T.fragen.trotzdem, { id: 'trotzdem-jetzt' }, wege_) : wege_);
  const alle = [hauptA, ...neben, ...leise, ...(k.hier || []), ...alsVorschlag].filter((a, i, l) => a && l.indexOf(a) === i && (geht(a) || dort(a))), weiter = naechsteFrage(p);
  const satz = OHNE_TEXT.includes(p.unterart) || !p.text || p.text === f.satz ? null : el('p', null, ohneBetrifft(p, p.text.replace(/^Beleg ohne Entscheidung:\s*/, '')));
  ersetze(box, nach ? el('p', { class: 'fr-wieder', role: 'status', id: 'nachAntwort' }, el('mark', null, nach)) : null, titel(f, dok), gleicheFalten(el('div', { class: 'fr-beide' }, quelleEl(p), el('div', null, eintragEl(p, !!rechnung), rechnung))),
    el('div', { class: k.rechts ? 'fr-fall fr-zwei' : 'fr-fall' }, links, schmal() && k.rechts && k.rechts.matches('.blatt') ? auf(T.pruef.vorschauAuf, { id: 'belegVorschau' }, k.rechts) : k.rechts || null), k.breit && schmal() ? auf(T.pruef.beideAuf, { id: 'belegVorschau' }, k.breit) : k.breit || null,
    alle.some(a => f.hilfe(a)) ? auf(T.fragen.hilfeTitel, { id: 'antwortHilfe' }, el('dl', { class: 'antwort-hilfe' }, alle.filter(a => f.hilfe(a)).map(a => [el('dt', null, name(a).replace(/ …$/, '')), el('dd', null, f.hilfe(a))]))) : null,
    auf(T.fragen.einzelheiten, { id: 'einzelheiten' }, satz, k.einzeln || null, betroffenEl(p), el('p', { class: 'muted klein' }, T.pruef.offenSeit(datum((p.erstellt || '').slice(0, 10))))),
    weiter && weiter !== String(p.id) ? el('p', { class: 'nur-schmal fr-weiter' }, el('a', { href: adresse('belege', '', { t: hier(), p: weiter }) }, T.fragen.naechste)) : null);
  for (const [a, w] of Object.entries(k.wahl || {})) anWahl(links.querySelector(`[data-antwort="${a}"]`), w);
  titelFokus(box.querySelector('#h-frage'));
  if (k.nach) k.nach();
}

// ein Satz des Servers (Art, die diese Oberfläche nicht kennt) kann lang sein
const zweifel = (satz, mehr) => { const [kurz, rest] = mehr ? [satz, mehr] : kuerzen(satz); return zweifelEl(kurz || T.fragen.sonstSatz, rest); };
const eigenMarke = (n, ist) => { if (ist) n.dataset.eigen = ''; return n; };
// Was jede Antwort von sich aus tut: Funktion (Knopf), Adresse (Verweis) oder null (hier nicht möglich)
function standard(p, dok, band, f) {
  const d = p.daten || {}, kand = d.kandidaten || [], v = vorgang(dok), nr = buchungNr(p, dok);
  const einfach = a => () => antworte(p, a, {}, band).catch(() => {});
  const saldo = f.k === 'rechenprobe/saldo' ? probenVon(p, dok).find(x => x.name === 'saldo') : null;
  const vor = p.unterart === 'mehrere_belege' || unklar(p) ? {} : saldo ? { netto: Math.round(Math.abs(Number(saldo.ist) - Number(saldo.soll)) * 100) / 100 }
    : TEILUNG.includes(p.unterart) ? { isin: p.isin, datum: d.datum || d.tag, ...(p.unterart === 'split' ? {} : { art: 'split', verh_z: d.z, verh_n: d.n }) } : d.vorschlag || (v ? vorbelegt(v, p) : vomKonto(p));
  const maske = a => () => alsBuchung(p, a, vor, f.name(a));
  const mitGrund = a => () => weglassenFrage(p, dok, a);
  const erste = a => kand.length ? () => antworte(p, a, { buchung_id: kand[0].buchung_id || kand[0] }, band).catch(() => {}) : null;
  const nrFrage = buchungDerFrage(p), konto = kontoBetrag(p), zwei = (p.eigene || []).some(e => e.antwort === 'betrag');      // Konto gegen Buchung
  return { ...Object.fromEntries((p.antworten || []).map(a => [a, einfach(a)])), werte_buchen: maske('werte_buchen'), korrigieren: maske('korrigieren'), von_hand: maske('von_hand'), andere_art: maske('andere_art'),
    maske: p.unterart === 'regel' ? maske('werte_buchen') : p.art === 'kapitalmassnahme' ? () => alsBuchung(p, 'andere_art', { isin: vor.isin, datum: vor.datum }, f.name('maske')) : () => alsBuchung(p, 'korrigieren', vor, f.name('maske')),
    bankkurse: bankVorschlag(p) ? () => antworte(p, 'handkurs', bankVorschlag(p).werte, band).catch(() => {}) : null,
    // „21.09.2023 behalten“ und „129,90 € behalten“ sind Antworten wie die anderen: ohne Rückfrage nach einem Grund
    ignorieren: GLEICH_NEIN.includes(p.unterart) || p.unterart === 'luecke' && zwei ? () => antworte(p, 'ignorieren', {}, band, f.name('ignorieren')).catch(() => {}) : mitGrund('ignorieren'),
    betrag_konto: konto != null ? () => antworte(p, 'betrag', { netto: konto }, band).catch(() => {}) : null,
    quittieren: mitGrund('quittieren'), gehoert_zu: p.unterart === 'betrag' && nrFrage != null ? () => antworte(p, 'gehoert_zu', { buchung_id: nrFrage }, band).catch(() => {}) : erste('gehoert_zu'), teil: erste('teil'),
    hochladen: () => belegWaehlen(), einzeln: () => belegWaehlen(), neu_lesen: () => neuLesen(p, band), buchung: nr != null ? kaufLink(nr, isinVon(nr, p)) : null,
    quelle: seitenLink('einstellungen', 'h-pap'), depot: seitenLink('einstellungen', 'h-zuo') };
}
const isinVon = (nr, p) => { const t = D.tranchen.find(x => x.id === nr); return (t && t.isin) || p.isin || undefined; };
// Zeile des Kontoauszugs als Anfang der Maske: nur, was dort steht, Beträge in fremder Währung nie als Euro
function vomKonto(p) {
  const u = (p.daten || {}).umsatz;
  if (!u) return {};
  const b = { isin: p.isin || u.isin || null, datum: u.buchungstag || u.valuta || null, stueck: zahl(u.stueck), netto: u.betrag != null && (!u.waehrung || u.waehrung === 'EUR') ? Math.abs(Number(u.betrag)) : null };
  const art = { kauf: 'kauf', verkauf: 'verkauf', dividende: 'dividende' }[u.kategorie || p.unterart]; if (art) b.art = art;
  for (const k of Object.keys(b)) if (b[k] == null) delete b[k];
  return b;
}
// Die gespeicherte Datei noch einmal lesen: danach ist die Frage erledigt oder sie bleibt mit neuem Stand offen
async function neuLesen(p, band) {
  ersetze(band);
  try {
    const r = await api(`/api/dokumente/${p.dokument_id}/neu_lesen`, { methode: 'POST' });
    toast(!r.geaendert ? T.fragen.neuGelesen : T.fragen.neuGelesenFertig);
    await neuLaden(); nachlauf();
  } catch (e) { ersetze(band, fehlerBand(fehlerText(e))); }
}
// kurz: Seitenzahl und „Original öffnen“ (Bankkonto, zwei Fassungen); sonst sagt die Unterschrift, woraus der Ausschnitt ist, und der
// Weg zum Beleg steht schon an der Quelle
// Seitenbild mit markierter Fundstelle; Rechteck in PDF-Punkten, Bild in 110 dpi
export function blatt(dok, quellen, kurz = true) {
  if (!dok) return null;
  if (VERBORGEN.an) return el('figure', { class: 'blatt' }, leereAnsicht('klein', { satz: T.pruef.bildVerborgen }));   // das Bild zeigt die Beträge
  let seite = (quellen.find(q => q && q.seite) || { seite: 1 }).seite;
  const n = dok.dokument.seiten || 1;
  const marken = quellen.filter(q => q && q.rechteck && q.seite === seite).map(q => el('span', { class: 'mark-rect', 'data-r': q.rechteck.join(',') }));
  const bild = el('img', { alt: T.pruef.seitenbild(seite, n) }), lade = () => seitenBild(bild, `/api/dokumente/${dok.dokument.id}/seite/${seite}.png`);
  lade();
  const rahmen = el('div', { class: 'blatt-bild' }, bild, marken);
  rahmen.style.aspectRatio = '210 / 297';   // Platz für eine A4-Seite, bis das Bild da ist (ohne Fundstelle: ganze Seite)
  // Ausschnitt um die markierten Zeilen in voller Breite der Tafel; Klick zeigt die ganze Seite und zurück
  let ganz = false;
  const zeige = () => {
    const f = 110 / 72, w = bild.naturalWidth, h = bild.naturalHeight;
    if (!w) return;
    const r = marken.map(m => m.dataset.r.split(',').map(Number));
    let [cx0, cy0, cx1, cy1] = [0, 0, w, h];
    if (r.length && !ganz) {
      cx0 = Math.max(0, (Math.min(...r.map(x => x[0])) - 14) * f); cx1 = Math.min(w, (Math.max(...r.map(x => x[2])) + 14) * f);
      cy0 = Math.max(0, (Math.min(...r.map(x => x[1])) - 40) * f); cy1 = Math.min(h, (Math.max(...r.map(x => x[3])) + 30) * f);
    }
    const cw = cx1 - cx0, ch = cy1 - cy0;
    rahmen.style.aspectRatio = cw + ' / ' + ch;
    Object.assign(bild.style, { position: 'absolute', width: (w / cw * 100) + '%', left: (-cx0 / cw * 100) + '%', top: (-cy0 / ch * 100) + '%', maxWidth: 'none' });
    r.forEach(([x0, y0, x1, y1], i) => Object.assign(marken[i].style, { left: ((x0 * f - cx0) / cw * 100) + '%', top: ((y0 * f - cy0) / ch * 100) + '%',
      width: ((x1 - x0) * f / cw * 100) + '%', height: ((y1 - y0) * f / ch * 100) + '%' }));
    rahmen.setAttribute('aria-pressed', String(ganz));
  };
  bild.onload = zeige;
  rahmen.setAttribute('role', 'button'); rahmen.tabIndex = 0; erklAn(rahmen, T.pruef.ganzeSeite);
  const umschalten = () => { ganz = !ganz; zeige(); };
  rahmen.onclick = umschalten;
  rahmen.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); umschalten(); } };
  bild.onerror = () => ersetze(rahmen, leereAnsicht('klein', { satz: T.pruef.keinBild }));
  // Blättern: andere Seiten ganz zeigen (Markierungen gibt es nur auf der Seite der Fundstelle)
  const von = el('span', null, T.pruef.seiteVon(seite, n));
  const blaettern = d => { seite = Math.min(n, Math.max(1, seite + d)); ganz = true;
    marken.length = 0; rahmen.querySelectorAll('.mark-rect').forEach(m => m.remove());
    lade(); bild.alt = T.pruef.seitenbild(seite, n); von.textContent = T.pruef.seiteVon(seite, n);
    zurueck.disabled = seite <= 1; weiter.disabled = seite >= n; };
  const zurueck = knopf('‹', { class: 'knopf leise mini', 'aria-label': T.pruef.seiteZurueck, disabled: seite <= 1, onclick: () => blaettern(-1) });
  const weiter = knopf('›', { class: 'knopf leise mini', 'aria-label': T.pruef.seiteWeiter, disabled: seite >= n, onclick: () => blaettern(1) });
  const name = dok.dokument.dateiname, marke = marken.length > 0;
  return el('figure', { class: 'blatt', 'aria-label': T.pruef.vorschau }, el('div', { class: 'blatt-scroll' }, rahmen),
    el('figcaption', { class: 'klein muted' }, kurz ? null : el('span', { class: 'fr-aus' }, marke ? T.fragen.ausschnitt(name) : T.fragen.seiteAus(name), ' '), n > 1 || kurz ? [n > 1 ? zurueck : null, von, n > 1 ? weiter : null, ' '] : null,
      kurz ? belegWeg(dok.dokument.id, { von: name }) : null));
}

const belegBild = (dok, quellen) => blatt(dok, quellen, false);

// Gelesene Felder eines Vorgangs (Extrakt-Format 1): Werte als Dezimaltext, Fundstelle je Feld oder je Betrag
const FELDER = ['isin', 'stueck', 'kurs', 'je_stueck', 'devisenkurs', 'brutto', 'brutto_eur', 'quellensteuer_eur', 'kest_eur', 'soli_eur', 'kist_eur', 'spesen_eur', 'netto', 'netto_eur', 'endbetrag', 'konto_betrag'];
// Ein leeres Feld zeigt nur, was der Leser als fehlend meldet (daten.fehlend); alles andere genau wie gelesen
function felder(v, fehlend = []) {
  const fs = (v.fundstellen) || {}, l = [];
  const da = k => k in v && (v[k] != null || fehlend.includes(k) || (v.fehlend || []).includes(k));
  for (const k of FELDER) if (da(k)) l.push({ name: k, wert: v[k], waehrung: v[k + '_waehrung'] || (k.endsWith('_eur') ? 'EUR' : k === 'brutto' ? v.brutto_waehrung : null), quelle: fs[k.replace(/_eur$/, '')] || fs[k] || null });
  if (!l.some(f => /brutto|netto|endbetrag/.test(f.name))) for (const b of v.betraege || []) l.push({ name: b.rolle, text: b.text, wert: b.betrag, waehrung: b.waehrung, quelle: b.quelle || null });
  return l;
}
const zahl = x => x == null || x === '' ? null : Number(x);
const summe = (w, ks) => ks.reduce((s, k) => s + Math.abs(zahl(w[k]) || 0), 0);

// Gelesene Werte wie vom Server; ein Wert aus einer Rechnung, die nicht aufgeht, trägt kein „stimmt“-Zeichen
function werteEl(p, dok) {
  const v = vorgang(dok);
  if (!v) return null;
  const fehlt = fehlende(p, dok), offen = probenVon(p, dok).filter(x => !x.ok), fs = felder(v, fehlt);
  const daneben = f => offen.some(x => x.name === f.name || x.name === 'netto' && /netto/.test(f.name));
  const preis = f => /kurs|je_stueck/.test(f.name);
  const tab = fs.length ? el('table', { class: 'felder', 'aria-label': T.fragen.werteTabelle }, el('tbody', null, fs.map(f => el('tr', null, el('th', { scope: 'row' }, feldName(f.name) || f.text), el('td', { class: 'n' },
    f.wert == null ? el('mark', null, T.pruef.fehlt) : [f.name === 'isin' ? papier(f.wert).name : el('span', { class: preis(f) ? 'kurs' : null }, (preis(f) ? zahlText(Number(f.wert), 4) : f.name === 'stueck' ? stk(Number(f.wert)) : betrag(Number(f.wert))) + (f.waehrung ? ' ' + waehrung(f.waehrung) : '')),
      daneben(f) ? [' ', haken('fe', T.pruef.gehtNichtAuf)] : null]))))) : null;
  const markiert = fs.filter(f => f.wert == null || daneben(f)).map(f => f.quelle).filter(Boolean);
  return { tab, quellen: markiert.length ? markiert : fs.map(f => f.quelle) };
}
// Rechnungen, die nicht aufgehen, und was sich gar nicht nachrechnen lässt
function probenEl(p, dok, f) {
  const offen = probenVon(p, dok).filter(x => !x.ok);
  if (!offen.length) return null;
  const rechnungen = offen.map(x => probeRechnung(x, dok)).filter(Boolean), erste = f.rechnung && p.art === 'rechenprobe' ? f.rechnung : null;
  if (erste) { const i = rechnungen.findIndex(r => r.name === erste.name); if (i >= 0) rechnungen.splice(i, 1); rechnungen.unshift(erste); }
  return rechnungen.length ? el('div', { id: 'probe' }, rechnungen.map(aufstellung)) : null;
}
// So eintragen, wie es auf dem Beleg steht: geht jede Rechnung auf, mit einem Klick; geht eine nicht auf, erst nach ausdrücklicher
// Bestätigung; fehlt ein Wert, gar nicht (der Server trägt dann nie mit den Belegwerten ein)
function belegWie(p, dok, band, antwort) {
  if (!(p.antworten || []).includes(antwort)) return { tun: null };
  const ps = probenVon(p, dok), offen = ps.filter(x => !x.ok), fehlt = fehlende(p, dok), rechnet = offen.filter(x => x.soll != null && x.ist != null);
  if (fehlt.length) return { tun: null };
  if (ps.length && !offen.length) return { tun: () => antworte(p, antwort, {}, band).catch(() => {}), id: 'buchen' };
  if (!offen.length || rechnet.length !== offen.length) return { tun: null, grund: T.pruef.buchenGrund.ohne };
  return { id: 'trotzdem', trotzdem: true, tun: () => trotzdemFrage(p, dok, antwort, rechnet.map(x => ({ beleg: zahl(x.ist), errechnet: zahl(x.soll) }))) };
}
const grundEl = text => text ? el('p', { class: 'muted klein', id: 'buchenGrund' }, text) : null;
const stimmtZeilen = (p, dok) => probenVon(p, dok).filter(x => x.ok && x.soll != null).map(x => el('p', { class: 'fr-stimmt' }, haken('ok', T.pruef.stimmt), ' ', T.pruef.probe[x.name] || feldName(x.name)));

// Zwei Belege mit derselben Nummer, aber nicht gleichem Inhalt: beide Fassungen nebeneinander, zwei gleichrangige Antworten.
// Der Server legt die neue nur dazu, wenn sie dieselben Werte hat (sonst 422); dann bleibt „Beide gelten“.
// Ist nur die Buchung des vorhandenen außer Kraft, sind die Werte gleich: dann der Eintrag gegen den Beleg, einmal daneben.
async function zweiFassungen({ p, dok, band }) {
  const F = T.pruef.fassung, alt = await liste_(`/api/dokumente/${p.daten.dokument_id}`).catch(() => null);
  if (p.daten.ausser_kraft) {
    const w = werteEl(p, dok);
    return { rechts: belegBild(dok, w ? w.quellen : []),
      einzeln: alt && el('p', null, F.alt, ': ', belegWeg(alt.dokument.id, { text: alt.dokument.dateiname }), ', ', F.eingelesen(datum(String(alt.dokument.eingang || '').slice(0, 10)))),
      tun: { fassung: () => antworte(p, 'fassung', { dokument_id: p.daten.dokument_id }, band).catch(() => {}) } };
  }
  const eine = (d, was) => el('section', { class: 'fassung' }, el('h3', null, was), d ? [el('p', { class: 'klein' }, el('span', { class: 'datei' }, d.dokument.dateiname),
    el('span', { class: 'muted block' }, F.eingelesen(datum(String(d.dokument.eingang || '').slice(0, 10))))), blatt(d, [], true)] : el('p', { class: 'muted' }, T.pruef.keinBild));
  // die Bilder unter den Antworten: am Handy stünden sie sonst zwei Bildschirme davor. Links die neue, wie in den Tabellen darüber
  return { oben: null, breit: el('div', { class: 'fassungen' }, eine(dok, F.neu), eine(alt, F.alt)), tun: { fassung: () => antworte(p, 'fassung', { dokument_id: p.daten.dokument_id }, band)
    .catch(e => { if (e.code === 'regel') ersetze(band, fehlerBand(F.abweichend)); }) } };
}

// Gegenüberstellung: Name, eigener Eintrag, Beleg; was abweicht, steht im Textmarker. zeilen: [[name, a, b, kurs?, ohneMarke?]]
const gegenueber = (name, spalten, zeilen) => el('div', { class: 'tab-scroll' }, el('table', { class: 'vergleich gross fr-gegen', 'aria-label': name },
  el('thead', null, el('tr', null, el('td'), spalten.map(s => el('th', { scope: 'col' }, s)))),
  el('tbody', null, zeilen.map(([n, a, b, kurs, ohne]) => el('tr', null, el('th', { scope: 'row' }, n), el('td', { class: kurs ? 'kurs' : null }, a), el('td', { class: [kurs ? 'kurs' : '', a !== b && !ohne ? 'diff' : ''].join(' ').trim() || null }, a !== b && !ohne ? el('mark', null, b) : b))))));
const buchungHolen = id => api(`/api/buchungen/${id}`).then(r => r.buchung).catch(() => null);

const KOERPER = {
  // Rechnung auf dem Beleg geht nicht auf: die Schritte, der Unterschied, daneben der Beleg; Eintragen mit Belegwerten nur bewusst
  async rechenprobe({ p, dok, band, f }) {
    const wie = belegWie(p, dok, band, 'beleg_stimmt'), w = werteEl(p, dok), d = p.daten || {}, v = vorgang(dok) || {};
    const k = { oben: probenEl(p, dok, f), rechts: belegBild(dok, w ? w.quellen : []), grund: grundEl(wie.grund), einzeln: [w && w.tab, stimmtZeilen(p, dok), el('p', { class: 'muted klein' }, T.pruef.korrekturHinweis)],
      tun: { beleg_stimmt: wie.tun }, ids: { beleg_stimmt: wie.id }, namen: {} };
    if (wie.trotzdem && p.unterart === 'neu_gelesen') k.namen.beleg_stimmt = f.name('beleg_stimmt') + ' …';
    if (!wie.trotzdem && !p.unterart && wie.tun) k.namen.beleg_stimmt = f.name('so_buchen');
    if (!p.unterart && nurEndbetrag(p, dok)) {                                // nur der Endbetrag fehlt: ein leeres Feld; was Stück mal Kurs ergäbe, steht mit seiner Herleitung darunter
      const mal = zahl(v.stueck) && zahl(v.kurs) && (v.kurs_waehrung || 'EUR') === 'EUR' ? Math.round(zahl(v.stueck) * zahl(v.kurs) * 100) / 100 : null, df = depotFeld(frageDepot(p));
      const feld = zahlFeld({ name: 'netto', label: T.fragen.angabe.endbetrag_eur, pflicht: true });
      await df.bereit;
      const frei = () => feld.lesen().ok && !df.fehlt(), was = T.vorschlag.was[v.art] || T.art[v.art];
      k.felder = { korrigieren: el('div', { class: 'formular eng' }, df.knoten, feld.knoten, mal == null ? null : el('p', { class: 'hilfe' }, T.pruef.endbetragWoher(T.papier.stk(stk(zahl(v.stueck))), eur(zahl(v.kurs)), eur(mal)))) };
      k.wahl = { korrigieren: { an: [feld.input, df.sel], frei, grund: T.fragen.art['rechenprobe/fehlt'].erst, name: () => T.vorschlag.eintragen(feld.lesen().ok ? T.fragen.ueber(was, eur(feld.wert())) : was) } };
      k.tun.korrigieren = () => antworte(p, 'korrigieren', { buchung: { ...vorbelegt(v, p), netto: feld.wert(), ...(df.wert() ? { depot: df.wert() } : {}) } }, band).catch(() => {});
    }
    const anders = (d.aenderungen || []).filter(a => !['isin', 'art', 'datum', 'stueck', 'netto'].includes(a.feld));      // die stehen schon in Quelle und Eintrag
    if (p.unterart === 'neu_gelesen' && anders.length) {                      // je Wert: eingetragen, neu gelesen
      const wert = (feld, x) => x == null || x === '' ? '–' : feld === 'isin' ? papier(x).name : /^\d{4}-\d\d-\d\d$/.test(x) ? datum(x) : feld === 'stueck' ? stk(Number(x)) : /kurs/.test(feld) ? zahlText(Number(x)) : isFinite(Number(x)) ? eur(Number(x)) : T.art[x] || String(x);
      k.oben = [k.oben, gegenueber(T.fragen.werteTabelle, [T.fragen.re.eingetragen, T.fragen.re.neuGelesen], anders.map(a => [feldName(a.feld), wert(a.feld, a.alt), wert(a.feld, a.neu), /kurs/.test(a.feld)]))];
    }
    if (p.unterart === 'waehrung') {                                         // Betrag durch Kurs = Euro, rechnet beim Tippen mit
      const w1 = d.waehrung || v.netto_waehrung || v.brutto_waehrung, b = zahl(v.netto ?? v.endbetrag ?? v.brutto ?? (d.umsatz || {}).betrag), platz = el('div');
      // eins genügt: Wer in das eine tippt, leert das andere
      const df = depotFeld(frageDepot(p)), W = T.fragen.art['rechenprobe/waehrung'], leere = f => { if (f.input.value) { f.input.value = ''; f.pruefe(); } };
      const kurs = zahlFeld({ name: 'devisenkurs', art: 'kurs', label: T.fragen.kursFeld(w1 || ''), beiAenderung: () => { if (document.activeElement === kurs.input && kurs.input.value) leere(direkt); zeichne(); } });
      const direkt = zahlFeld({ name: 'euro', label: W.euroFeld, beiAenderung: () => { if (document.activeElement === direkt.input && direkt.input.value) leere(kurs); zeichne(); } });
      const euro = () => b == null ? null : direkt.lesen().ok && direkt.wert() > 0 ? Math.sign(b || 1) * direkt.wert() : kurs.lesen().ok && kurs.wert() > 0 ? Math.round(b / kurs.wert() * 100) / 100 : null;
      const zeichne = () => ersetze(platz, euro() == null || !kurs.lesen().ok ? null : aufstellung({ name: T.fragen.re.betrag, zeilen: [{ name: T.fragen.re.betrag, text: geld(b, w1) || '–' }, { name: T.fragen.re.kurs, text: kurs.lesen().ok ? zahlText(kurs.wert(), 4) : '–', kurs: true }], schluss: { name: T.fragen.re.euro, text: euro() == null ? '' : eur(euro()), art: euro() == null ? 'offen' : 'einfach' } }));
      zeichne();
      k.oben = null; await df.bereit; k.form = [el('div', { class: 'formular eng' }, kurs.knoten, direkt.knoten, df.knoten), platz];
      if (b != null) k.wahl = { korrigieren: { an: [kurs.input, direkt.input], frei: () => euro() != null, grund: W.erst, name: () => euro() != null ? W.mitEuro(geld(Math.abs(b), w1), eur(Math.abs(euro()))) : f.name('korrigieren') } };
      k.tun.korrigieren = () => {
        if (b != null && euro() == null) { kurs.input.dataset.beruehrt = '1'; kurs.pruefe(); kurs.input.focus(); return; }
        const vor = vorbelegt(v, p), n = euro(); if (n != null) { if (v.netto != null || v.endbetrag != null || !v.brutto) vor.netto = n; else vor.brutto = n; }
        alsBuchung(p, 'korrigieren', vor, f.name('korrigieren'), { ...frageDepot(p), vorgabe: df.wert() });
      };
    }
    return k;
  },
  async unbekanntes_layout({ p, dok, band, f }) {
    if (p.unterart === 'derselbe_umsatz') return { rechts: belegBild(dok, []), ...derselbeUmsatz({ p, dok, band }) };
    const d = p.daten || {}, v = vorgang(dok), w = werteEl(p, dok), als = gebuchtAls(p);
    // schon gebucht: Eingetragen wird nichts Neues, also hält auch keine Rechnung auf
    const wie = als ? { id: 'buchen', tun: () => antworte(p, 'so_buchen', {}, band).catch(() => {}) } : v && p.antworten.includes('so_buchen') ? belegWie(p, dok, band, 'so_buchen') : { tun: null };
    const k = { rechts: belegBild(dok, w ? w.quellen : [v && v.quelle]), tun: { so_buchen: wie.tun }, ids: { so_buchen: wie.id }, namen: {}, grund: grundEl(wie.grund), einzeln: stimmtZeilen(p, dok) };
    k.oben = als || d.grund === 'betrag' ? null : probenEl(p, dok, f);
    // geht die Rechnung nicht auf, bleibt der bewusste Weg „Trotzdem eintragen“
    if (wie.trotzdem) { k.namen.so_buchen = f.name('beleg_stimmt'); f.neben.push('so_buchen'); }
    if (p.unterart === 'regel' && nurStueck(p) && v && v.art) {                // nur die Stückzahl fehlt: ein Feld, der Rest wie gelesen
      const df = depotFeld(frageDepot(p)), R = T.fragen.art['unbekanntes_layout/regel'], feld = zahlFeld({ name: 'stueck', art: 'stueck', label: T.pruef.feld.stueck, pflicht: true });
      await df.bereit;
      const frei = () => feld.lesen().ok && feld.wert() > 0 && !df.fehlt();
      k.felder = { werte_buchen: el('div', { class: 'formular eng' }, df.knoten, feld.knoten) };
      k.wahl = { werte_buchen: { an: [feld.input, df.sel], frei, grund: R.erst, name: () => frei() ? R.mitStueck(stk(feld.wert())) : T.vorschlag.eintragen(T.vorschlag.was[v.art] || T.art[v.art]) } };
      k.tun.werte_buchen = () => antworte(p, 'werte_buchen', { buchung: { ...vorbelegt(v, p), stueck: feld.wert(), ...(df.wert() ? { depot: df.wert() } : {}) } }, band).catch(() => {});
    }
    if (p.unterart === 'layout') {                                           // erst das Depot, dann die Maske damit vorbelegt
      const df = depotFeld({ ...frageDepot(p), anlegen: false });
      await df.bereit;
      const was = f.name('so_buchen').replace(/ eintragen$/, ''), ziel = () => df.wert() ? `${T.vorschlag.eintragen(T.vorschlag.inDepot(was, df.sel.selectedOptions[0].textContent))} …` : f.name('werte_buchen');
      if (df.knoten.hidden && df.wert()) k.namen.werte_buchen = ziel();      // nur ein Depot: der Knopf nennt es
      else { k.felder = { werte_buchen: el('div', { class: 'formular eng' }, df.knoten) }; k.wahl = { werte_buchen: { an: [df.sel], frei: () => !df.fehlt(), name: ziel, grund: T.vorschlag.erstDepot } }; }
      k.tun.werte_buchen = () => alsBuchung(p, 'werte_buchen', d.vorschlag || (v ? vorbelegt(v, p) : {}), f.name('werte_buchen'), { ...frageDepot(p), vorgabe: df.wert() || frageDepot(p).vorgabe });
    }
    return k;
  },

  // Schon eingetragen?: Beleg und Buchung stehen untereinander; passen mehrere Buchungen, wählt man sie an
  async doppelt_verdacht({ p, dok, band, f }) {
    if (p.unterart === 'kontobuchung') return kontobuchungFrage({ p, band, f });
    if (p.unterart === 'zweimal_gebucht') return { rechts: belegBild(dok, felder(vorgang(dok) || {}).map(f => f.quelle)) };
    if (p.unterart === 'fassung' && p.daten && p.daten.dokument_id && dok) return zweiFassungen({ p, dok, band });
    const kand = (p.daten && p.daten.kandidaten) || [], hand = await Promise.all(kand.map(k => buchungHolen(k.buchung_id)));
    if (p.unterart === 'anderes_depot') f.worte.hierDepot = ((await depotListe().catch(() => [])).find(d => d.id === frageDepot(p).vorgabe) || {}).name || null;
    const v = vorgang(dok) || {}, h = hand.find(Boolean);
    const wahl = kand.length > 1 ? el('fieldset', { class: 'feldgruppe' }, el('legend', { class: 'klein muted' }, T.pruef.kandidaten),
      kand.map((k, i) => el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'kand', value: k.buchung_id }),
        hand[i] ? T.pruef.kandidat(datum(hand[i].datum), hand[i].stueck == null ? null : stk(hand[i].stueck), eur(hand[i].netto)) : '#' + k.buchung_id))) : null;
    const gewaehlt = () => wahl ? [...wahl.querySelectorAll('input:checked')].map(i => Number(i.value)) : kand.map(k => k.buchung_id).slice(0, 1), an = wahl ? [wahl] : [], erst = T.vorschlag.zu.erst;
    const sag = (a, werte) => () => antworte(p, a, werte(), band).catch(() => {});
    return { oben: null, form: wahl, rechts: belegBild(dok, felder(v).map(f => f.quelle)),
      wahl: wahl ? { gleich: { an, frei: () => gewaehlt().length, grund: erst }, ...Object.fromEntries(['teil', 'behalten'].map(a => [a, { an, frei: () => gewaehlt().length === 1, grund: T.vorschlag.zu.eine }])) } : {},
      tun: { behalten: sag('behalten', () => wahl ? { buchung_ids: gewaehlt() } : {}), gleich: sag('gleich', () => ({ buchung_ids: gewaehlt() })), teil: sag('teil', () => ({ buchung_id: gewaehlt()[0] })),
        ...(h && kand.length ? { buchung: kaufLink(h.id, h.isin) } : {}) } };
  },

  async eingang_ohne_beleg(k) {
    const { p, dok } = k;
    if (p.unterart === 'ohne_papier') return ohnePapier(k);
    if (['storno_ohne_original', 'teilstorno'].includes(p.unterart)) return stornoForm(k);
    return (p.daten || {}).umsatz && (p.daten || {}).bank == null ? { rechts: dok ? belegBild(dok, []) : null } : eingangForm(k);
  },
  async bestand_abweichung(k) { return k.p.antworten.includes('von_hand') ? eingangForm(k) : allgemein(k); },

  // Kaufpreis fehlt: eigener Wert (rechnet beim Tippen den Preis je Stück mit), Börsenwert oder Wert der Bank
  async einstand_offen({ p, dok, band, vorschlag }) {
    if (p.unterart === 'uebertrag_abweichung') return { oben: null };
    const R = T.fragen.re, t = D.tranchen.find(x => x.id === p.buchung_id), b = t ? null : p.buchung_id != null ? await buchungHolen(p.buchung_id) : null;
    const isin = (t || b || p).isin, tag = (t || b || {}).datum, s = t ? t.stueck : b ? b.stueck : null, erloes = p.unterart === 'erloes_offen', pruefen = p.unterart === 'pruefen';
    const kurs = E && isin && tag ? E.kursAm(isin, tag) : null, boerse = kurs && s ? Math.round(kurs * s * 100) / 100 : null;
    const heute = eingetragenerBetrag(p) ?? (t ? t.einstand : b ? b.netto : null), platz = el('div');
    const feld = zahlFeld({ name: 'netto', label: erloes ? T.pruef.erloesEur : T.akt.einstandLabel, pflicht: true, beiAenderung: () => zeichne() });
    const zeichne = () => { const w = feld.lesen().ok ? feld.wert() : null;      // eine Rechnung erst, wenn es etwas zu rechnen gibt
      ersetze(platz, w == null ? null : aufstellung({ name: erloes ? R.erloes : R.kaufpreisZeile, zeilen: [{ name: T.pruef.feld.stueck, sub: tag ? datum(tag) : null, text: stk(s) }, { name: R.jeStueck, text: w != null && s ? zahlText(Math.round(w / s * 100) / 100) + ' €' : '–', kurs: true }],
        schluss: { name: erloes ? R.erloes : R.kaufpreisZeile, text: w == null ? '' : eur(w), art: w == null ? 'offen' : 'einfach' } })); };
    if (pruefen) ersetze(platz, heute == null || !boerse ? null : aufstellung({ name: R.kaufpreis, zeilen: [{ name: R.eingetragen, text: eur(heute) }, { name: R.boerse, sub: datum(tag), text: eur(boerse) }], schluss: boerse ? { name: R.unterschied, text: eur(Math.round((heute - boerse) * 100) / 100, 2, true), art: 'offen' } : null }));
    else if (s) zeichne();
    const bank = !erloes && p.antworten.includes('wert_ea') ? el('input', { type: 'checkbox', name: 'jahresuebersicht' }) : null;
    const form = el('form', { class: 'formular eng', novalidate: true, hidden: pruefen ? true : null, onsubmit: e => { e.preventDefault(); speichern(); } }, feld.knoten, bank ? [el('label', { class: 'schalter' }, bank, T.pruef.ausUebersicht), el('p', { class: 'hilfe' }, T.pruef.ausUebersichtHilfe)] : null);
    const speichern = () => { if (!feld.lesen().ok) { feld.input.dataset.beruehrt = '1'; feld.pruefe(); feld.input.focus(); return; } antworte(p, bank && bank.checked ? 'wert_ea' : 'wert', { netto: feld.wert() }, band).catch(() => {}); };
    return { oben: platz, wahl: pruefen || !p.antworten.includes('wert') ? {} : { wert: { an: [feld.input], frei: () => feld.lesen().ok, grund: erloes ? T.pruef.erstErloes : T.pruef.erstPreis } }, felder: { wert: p.antworten.includes('wert') ? form : null }, form: [!boerse && !erloes ? el('p', { class: 'muted klein' }, T.pruef.kursFehlt) : null], rechts: vorschlag ? null : belegBild(dok, []),
      einzeln: t && boerse && T.quelle[t.einstand_quelle] ? el('p', null, T.pruef.quelle + ': ' + T.quelle[t.einstand_quelle]) : null, namen: boerse ? { marktwert: T.pruef.boersenwertKnopf(eur(boerse)) } : {},
      tun: { wert: pruefen ? aufdecken(form, T.fragen.knopf.wert, speichern) : speichern, marktwert: boerse ? () => antworte(p, 'marktwert', {}, band).catch(() => {}) : null,
        bestaetigen: heute != null ? () => antworte(p, 'wert', { netto: heute }, band).catch(() => {}) : null } };
  },

  // Kurs fragwürdig oder ohne Quelle: Bild der letzten Zeit, eigener Kurs (Hinweis über 20 %), Kurs bestätigen oder nicht verwenden
  async kurs_unplausibel({ p, band, vorschlag, f }) {
    const ks = D.kursstand[p.isin] || {}, letzt = E.kursAm(p.isin, ks.datum || D.stand), warn = el('p', { class: 'warn', hidden: true }), ohne = ['keine_kurse', 'kurs_veraltet'].includes(p.unterart);
    const kurs = zahlFeld({ name: 'kurs', art: 'kurs', label: T.akt.kursLabel(papier(p.isin).waehrung || 'EUR'), pflicht: true, platz: T.akt.kursPlatz,
      beiAenderung: () => { const abw = letzt ? kurs.wert() / letzt - 1 : NaN; warn.hidden = !(isFinite(abw) && Math.abs(abw) > .2); warn.textContent = T.akt.kursWarn(zahlText(abw * 100, 1) + ' %'); } });
    const d = p.daten || {}, tag = el('input', { class: 'feld', type: 'date', name: 'tag', max: D.stand > heuteTag() ? D.stand : heuteTag(), value: ohne ? '' : d.tag || d.stichtag || d.datum || D.stand });
    const form = el('form', { class: 'formular eng', novalidate: true, hidden: ohne || vorschlag ? null : true, onsubmit: e => { e.preventDefault(); speichern(); } }, el('div', { class: 'zwei' }, kurs.knoten, el('label', null, el('span', null, T.akt.tagKurs), tag)), warn), bild = el('div', { class: 'fr-kurs diagramm' });
    const speichern = () => { if (!kurs.lesen().ok) { kurs.input.dataset.beruehrt = '1'; kurs.pruefe(); kurs.input.focus(); return; } antworte(p, 'handkurs', { kurs: kurs.wert(), ...(tag.value ? { tag: tag.value } : {}) }, band).catch(() => {}); };
    return { oben: ohne ? null : bild, wahl: ohne && !form.hidden && p.antworten.includes('handkurs') ? { handkurs: { an: [kurs.input, tag], frei: () => kurs.lesen().ok && !!tag.value, grund: T.pruef.erstKurs } } : {},
      felder: { handkurs: p.antworten.includes('handkurs') ? form : null }, tun: { handkurs: form.hidden ? aufdecken(form, T.pruef.antwort.handkurs, speichern) : speichern }, namen: form.hidden ? {} : { handkurs: T.pruef.antwort.handkurs },
      nach: ohne ? null : () => kursBild(bild, p) };
  },

  // Unbekanntes Papier: anlegen oder als Kennung eines vorhandenen Papiers
  async unbekanntes_papier({ p, dok, band }) {
    const d = p.daten || {}, isin = d.isin || p.isin || '', vor = d.vorschlag || {}, da = Object.values(D.papiere);
    const form = el('form', { class: 'formular eng', novalidate: true, onsubmit: e => { e.preventDefault(); anlegen(); } }, el('div', { class: 'zwei' }, textFeld('name', T.pruef.feld.name, { value: vor.name || d.bankname || '' }), textFeld('isin', T.pruef.feld.isinNr, { value: isin, required: true })),
      el('div', { class: 'zwei' }, textFeld('land', `${T.dim.land} ${T.ein.freiwillig}`, { value: vor.land || '' }), textFeld('art', `${T.dim.art} ${T.ein.freiwillig}`, { value: vor.art || '' })), d.wkn ? el('p', { class: 'hilfe' }, T.papiere.wkn(d.wkn)) : null, p.depot_hinweis ? el('p', { class: 'hilfe', 'data-depot': '' }, p.depot ? T.depotFeld.ziel(depotName(p.depot)) + ' ' : '', p.depot_hinweis) : null);
    const anlegen = () => { const fd = new FormData(form), neu = { isin: String(fd.get('isin')).trim().toUpperCase() };
      for (const k of ['name', 'land', 'art']) if (fd.get(k)) neu[k] = fd.get(k);
      antworte(p, 'anlegen', { papier: neu }, band).catch(() => {}); };
    const ziel = auswahl('ziel', T.pruef.gehoertZuPapier, da.map(x => [x.isin, x.name + ' (' + x.isin + ')']), ''), typ = auswahl('typ', T.pruef.kennungTyp, Object.entries(T.pruef.kennungTypen), 'isin');
    const zu = el('div', { class: 'formular eng', hidden: true }, el('div', { class: 'zwei' }, ziel, typ));
    const isinFeld = form.querySelector('[name=isin]');
    return { oben: null, wahl: p.antworten.includes('anlegen') ? { anlegen: { an: [isinFeld], frei: () => isinFeld.value.trim(), grund: T.pruef.erstIsin } } : {}, felder: { anlegen: p.antworten.includes('anlegen') ? form : null, kennung_von: zu }, rechts: belegBild(dok, []), tun: { anlegen, kennung_von: da.length ? aufdecken(zu, T.pruef.antwort.kennung_von, () =>
      antworte(p, 'kennung_von', { isin: ziel.querySelector('select').value, typ: typ.querySelector('select').value }, band).catch(() => {})) : null } };
  },
};
const heuteTag = () => new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
// Kleines Kursbild um den Tag der Frage, in der Einheit der Kursquelle wie in der Tabelle daneben; ein Punkt steht am strittigen Tag
async function kursBild(bild, p) {
  const d = p.daten || {}, tag = d.tag || d.datum || d.stichtag || D.stand, um = n => new Date(Date.parse(tag) + n * 864e5).toISOString().slice(0, 10);
  const alle = (await api('/api/kurse?' + new URLSearchParams({ isin: p.isin, von: um(-90), bis: um(90) })).catch(() => ({ kurse: [] }))).kurse, von = q => alle.filter(k => k.quelle === q && (k.roh ?? k.kurs) != null);
  const ks = [von('yahoo'), alle.filter(k => k.kurs != null)].find(l => l.length > 1);
  if (!ks || !bild.isConnected) return;
  const je = new Map(ks.map(k => [k.datum, k])), x = [...je.keys()].sort(), w = x.map(t => { const k = je.get(t); return Number(k.roh ?? k.kurs); }), wg = p.unterart === 'einheitenwechsel' ? '' : ' ' + waehrung(ks[ks.length - 1].waehrung);
  // ein Kurs, den Lotwise nicht übernommen hat, liegt nicht auf dieser Linie: kein Punkt, sondern ein Satz
  const nichtDrin = ['anderes_papier', 'waehrungswechsel'].includes(p.unterart); if (nichtDrin) bild.after(el('p', { class: 'muted klein' }, T.pruef.kursNichtDrin));
  const punkt = nichtDrin ? -1 : x.findIndex(t => t >= tag), wert = v => zahlText(Math.round(v * 100) / 100) + wg;
  import('../ui/diagramme.js').then(m => m.linien(bild, { x, hoehe: 150, rechts: 8, fmt: v => zahlText(v, 0) + wg, achse: 'kurs', marken: punkt < 0 ? [] : [{ i: punkt, form: 'hier' }], reihen: [{ name: papier(p.isin).name, werte: w, farbe: 's2' }],
    tip: n => el('div', { class: 'kurs' }, datum(x[n]) + ': ' + wert(w[n])) })).catch(() => {});
}

// Storno ohne eindeutigen Eintrag (api_formate 16): Eintrag wählen; „Zuordnen“ hebt ihn ganz auf (nur bei gleicher Stückzahl und
// gleichem Betrag, sonst 422), „Nur ein Teil“ verringert ihn um genau die Werte des Stornos. Vorgewählt nur, wenn es nur einer sein kann.
async function stornoForm({ p, dok, band, f }) {
  const st = (p.daten && p.daten.buchung) || {};
  // Kandidaten vom Server; ohne (Original fehlt) die aktiven Buchungen gleicher Art dieses Papiers, ohne Stornos
  const ids = p.daten && p.daten.kandidaten && p.daten.kandidaten.length ? p.daten.kandidaten.map(k => k.buchung_id || k) : null;
  const isin = st.isin || p.isin, art = st.art && st.art.replace(/^storno_?/, '');
  const kand = ids ? (await Promise.all(ids.map(buchungHolen))).filter(Boolean)
    : isin ? ((await api('/api/buchungen?' + new URLSearchParams({ isin, ...(art ? { art } : {}) }))).buchungen || []).filter(b => !b.storno_von).slice(-30).reverse() : [];
  // zuerst, was in Betrag und Stückzahl zum Storno passt; der Rest steht dahinter, damit er nicht davon ablenkt
  const laut = (...fs) => { const a = ((p.quelle || {}).angaben || []).find(x => fs.includes(x.feld) && x.wert != null); return a ? Math.abs(Number(a.wert)) : null; };
  const sb = laut('endbetrag_eur', 'endbetrag', 'betrag'), ss = laut('stueck'), passt = b => sb != null && Math.abs(Math.abs(b.netto) - sb) < 0.005 && (ss == null || b.stueck != null && Math.abs(Math.abs(b.stueck) - ss) < 1e-6);
  const vorn = kand.filter(passt), rest = vorn.length ? kand.filter(b => !passt(b)) : [];
  const hinweis = el('div'), eine = b => el('label', { class: 'schalter' }, el('input', { type: 'radio', name: 'storno-ziel', value: b.id, checked: kand.length === 1 }),
    el('span', null, T.pruef.kandidat(datum(b.datum), b.stueck == null ? null : stk(b.stueck), eur(b.netto)) + (b.isin ? ', ' + papier(b.isin).name : ''), passt(b) ? [', ', el('span', { class: 'sub' }, T.pruef.storno.passt)] : null));
  const wahl = el('fieldset', { class: 'feldgruppe fr-wahl' }, el('legend', null, T.pruef.storno.welche),
    kand.length ? (vorn.length ? vorn : kand).map(eine) : el('p', { class: 'muted' }, T.pruef.storno.keine), rest.length ? auf(T.pruef.storno.andere(rest.length), {}, rest.map(eine)) : null);
  const ziel = () => { const i = wahl.querySelector('input:checked'); return i && kand.find(b => b.id === Number(i.value)); }, mitZiel = weiter => () => weiter(ziel().id);
  const erst = T.pruef.storno.erstWaehlen, an = kand.length ? [wahl] : [];
  return { oben: null, form: [wahl, hinweis], rechts: belegBild(dok, []),
    wahl: kand.length ? { gehoert_zu: { an, frei: ziel, grund: erst, name: () => { const b = ziel(); return b ? T.pruef.storno.aufheben(T.fragen.vomUeber(T.art[b.art] || b.art, datum(b.datum), eur(Math.abs(b.netto)))) : f.name('gehoert_zu'); } }, teil_storniert: { an, frei: ziel, grund: erst, name: () => { const b = ziel(); return b && sb != null ? T.pruef.storno.teilVon(T.fragen.vomUeber(T.art[b.art] || b.art, datum(b.datum)), eur(sb)) : f.name('teil_storniert'); } } } : {},
    haupt: kand.length || p.wartet ? undefined : 'von_hand', tun: { gehoert_zu: kand.length ? mitZiel(id => antworte(p, 'gehoert_zu', { buchung_id: id }, band).catch(e => {
      if (e.status !== 422) return;
      ersetze(band); ersetze(hinweis, el('p', { class: 'pfall-text' }, el('mark', null, T.pruef.storno.passtNicht)));
      // die naheliegende Antwort ist jetzt „nur ein Teil“: sie wird der Hauptknopf
      for (const k of $('pfall').querySelectorAll('.haupt')) k.classList.remove('haupt');
      const teil = $('pfall').querySelector('[data-antwort=teil_storniert]'); if (teil) teil.className = 'knopf haupt';
    })) : null, teil_storniert: kand.length ? mitZiel(id => antworte(p, 'teil_storniert', { buchung_id: id }, band).catch(() => {})) : null, von_hand: () => alsBuchung(p, 'von_hand', st, f.name('von_hand')) } };
}
// Neu gelesener Kontoauszug: ist die Zeile dieselbe wie eine früher entschiedene? Beide stehen in Quelle und Eintrag; kommen mehrere
// frühere Zeilen in Frage, wählt man die richtige
function derselbeUmsatz({ p, dok, band }) {
  const ex = ((dok && dok.extrakte) || []).slice().sort((a, b) => (b.id || 0) - (a.id || 0));
  const umsatz = (e, pos) => e && ((e.daten && e.daten.konto_umsaetze) || []).find(u => u.position === pos);
  const alte = (p.daten && p.daten.positionen_alt) || [], alt = alte.map(a => umsatz(ex[1], -a) || umsatz(ex[0], a) || {});
  const wahl = alte.length > 1 ? el('fieldset', { class: 'feldgruppe fr-wahl' }, el('legend', null, T.pruef.umsatz.welche), alt.map((u, i) => el('label', { class: 'schalter' }, el('input', { type: 'radio', name: 'alt', value: alte[i] }),
    [u.buchungstag ? datum(u.buchungstag) : T.pruef.umsatz.alt(i + 1), u.betrag != null ? geld(Number(u.betrag), u.waehrung) : null, u.text || u.verwendungszweck].filter(Boolean).join(', ')))) : null;
  const gewaehlt = () => wahl.querySelector('input:checked');
  return { oben: null, form: wahl, wahl: wahl ? { ist_derselbe: { an: [wahl], frei: gewaehlt, grund: T.pruef.umsatz.erstWaehlen } } : undefined,
    tun: { ist_derselbe: () => antworte(p, 'ist_derselbe', wahl ? { position_alt: Number(gewaehlt().value) } : {}, band).catch(() => {}) } };
}

// Einzahlung oder Auszahlung von Hand gegen die Zeilen des Kontoauszugs; passen mehrere, hat jede ihren Knopf
function kontobuchungFrage({ p, band, f }) {
  const d = p.daten, zs = d.zeilen, K = T.kontobuchung, A = T.fragen.art['doppelt_verdacht/kontobuchung'], name = A.dieselbe, hand = ((p.eintrag || {}).eintraege || []).filter(e => e.kontobuchung != null);
  const senden = (z, wohin, fertig) => antworte(p, 'dieselbe', { bewegung: z.bewegung }, wohin, undefined, {}, fertig), dieselbe = z => senden(z, band).catch(() => {});
  if (zs.length > 1) {                       // jede Zeile trägt oben in der Tabelle dieselbe Nummer
    const knopfZu = (z, i) => knopf(name(kontoZeile(z), i + 1), { 'data-schreibt': '', 'data-antwort': 'dieselbe', 'data-zeile': z.bewegung, onclick: () => dieselbe(z) });
    // Zeilen, die sich auch im Text gleichen, haben einen gemeinsamen Knopf: Zwischen ihnen gäbe es nichts zu entscheiden
    const text = i => (((p.quelle || {}).angaben || []).find(a => a.feld === 'text' && (a.bezeichnung || '').startsWith(i + 1 + '. ')) || {}).wert || '', gruppen = new Map();
    zs.forEach((z, i) => { const k = [z.buchungstag, z.betrag, z.waehrung, text(i)].join('|'); gruppen.set(k, [...(gruppen.get(k) || []), [z, i]]); });
    const gemeinsam = l => knopf(A.eineDavon(T.fragen.zahlwort(l.length), geld(Math.abs(l[0][0].betrag), l[0][0].waehrung), datum(l[0][0].buchungstag)), { 'data-schreibt': '', 'data-antwort': 'dieselbe', 'data-zeile': l[0][0].bewegung, 'data-gleiche': l.length, onclick: () => dieselbe(l[0][0]) });
    return { oben: null, form: el('div', { class: 'fr-antworten' }, [...gruppen.values()].map((l, nr) => l.length > 1 ? wegEl(gemeinsam(l), A.eineDavonFolge) : wegEl(knopfZu(...l[0]), nr ? null : kurzeZeile(f.hilfe('dieselbe'))))), hier: ['dieselbe'], tun: { dieselbe: null }, namen: { dieselbe: K.dieselbeAllg } };
  }
  if (d.grund === 'mehrere' && hand.length > 1) {      // eine Zeile, mehrere Buchungen von Hand: je Buchung ein Knopf
    const tag = e => datum(e.angaben.find(a => a.feld === 'buchungstag').wert), n = hand.length + (p.eintrag.weitere || 0), folge = A.danach(T.fragen.zahlwort(n), geld(Math.abs(d.betrag) * n, d.waehrung));
    const knopfZu = e => knopf(A.dieselbeHand(tag(e)), { 'data-schreibt': '', 'data-antwort': 'dieselbe', 'data-buchung': e.kontobuchung, onclick: () => antworte(p, 'dieselbe', { kontobuchung: e.kontobuchung }, band).catch(() => {}) });
    const alleEine = knopf(A.alleEine(T.fragen.zahlwort(n), n, f.worte.zeilenBetrag, datum(zs[0].buchungstag)), { 'data-schreibt': '', 'data-antwort': 'dieselbe', 'data-alle': '', onclick: () => antworte(p, 'dieselbe', { alle: true }, band).catch(() => {}) });
    return { oben: null, form: el('div', { class: 'fr-antworten' }, wegEl(alleEine, A.alleEineFolge(n)), hand.map(e => wegEl(knopfZu(e), folge))), hier: ['dieselbe'], tun: { dieselbe: null }, namen: { dieselbe: K.dieselbeAllg } };
  }
  // zwei Bankkonten zusammenlegen geht nicht zurück: erst fragen
  const vereinen = () => vorher({ frage: K.vereinenTitel, gegenstand: K.vereinenWas(d.bankkonto_name, d.ziel_name), folge: K.vereinenFolge(d.bankkonto_name, d.ziel_name), zurueck: T.akt.nichtZurueck, tat: K.vereinenKnopf, wartet: K.vereinenWartet },
    (ort, fertig) => senden(zs[0], ort, fertig));
  if (d.grund === 'konto' && zs.length) {
    const getrennt = knopf(A.getrennt, { 'data-schreibt': '', 'data-antwort': 'dieselbe', 'data-getrennt': '', onclick: () => antworte(p, 'dieselbe', { getrennt: true }, band).catch(() => {}) });
    const einKonto = knopf(f.name('dieselbe'), { 'data-schreibt': '', 'data-antwort': 'dieselbe', onclick: vereinen });
    return { oben: null, form: el('div', { class: 'fr-antworten' }, wegEl(getrennt, A.getrenntFolge), wegEl(einKonto, kurzeZeile(f.hilfe('dieselbe')))), hier: ['dieselbe'], tun: { dieselbe: null } };
  }
  return { oben: null, tun: { dieselbe: !zs.length ? null : () => dieselbe(zs[0]) } };
}

// Unbekannte Depot- oder Kontonummer (unbekanntes_layout mit Unterart neues_depot/neues_konto): die volle Nummer mit dem, woran
// man sie erkennt; Depots zur Wahl aus GET /api/depots mit Namen (beim ersten Import ist noch nichts gebucht). Je Weg ein Feld mit
// seinem Knopf, für Depot und Konto gleich: erst zuordnen, dann neu anlegen. Hervorgehoben ist beim Konto das Zuordnen, beim Depot nur,
// was der Server vorschlägt.
async function depotWahl({ p, band, f }) {
  const konto = p.unterart === 'neues_konto';
  const [depots, info] = await Promise.all([depotListe(), liste('/api/pruefliste/zuordnungen').then(r => namenEindeutig(r.zuordnungen).find(z => z.id === p.id)).catch(() => null)]);
  const vor = (info && info.vorschlag) || (p.daten && p.daten.vorschlag) || {}, geht = a => p.antworten.includes(a), zuGeht = geht('depot_zu') && depots.length > 0;
  const name = el('input', { class: 'feld', name: 'name', value: konto ? '' : vor.name || '', placeholder: T.pruef.depot.namePlatz });
  const zu = el('select', { class: 'feld', name: 'depot' }, vor.depot ? null : el('option', { value: '' }, T.depotFeld.bitte), depots.map(d => el('option', { value: d.id, selected: d.id === vor.depot }, d.name)));
  const empf = !zuGeht ? 'neu' : vor.antwort === 'depot_zu' ? 'zu' : vor.antwort === 'depot_neu' ? 'neu' : null, art = w => w === empf ? 'haupt' : '';
  const block = (label, feld, a, art, tun) => wegEl(knopf(f.name(a), { 'data-schreibt': '', 'data-antwort': a, 'data-eigen': a === f.eigen ? '' : null, onclick: tun }, art), null, el('label', null, el('span', null, label), feld));
  const zuBlock = zuGeht ? block(T.pruef.depot.zu, zu, 'depot_zu', art('zu'), () => antworte(p, 'depot_zu', { depot: zu.value }, band).catch(() => {})) : null;
  if (zuBlock) anWahl(zuBlock.querySelector('[data-antwort]'), { an: [zu], frei: () => zu.value, name: () => T.pruef.depot.zuKnopf(zu.value ? zu.selectedOptions[0].textContent : null), grund: T.vorschlag.erstDepot });
  const neuBlock = geht('depot_neu') ? block(T.pruef.depot.name, name, 'depot_neu', art('neu'), () => antworte(p, 'depot_neu', name.value.trim() ? { name: name.value.trim() } : {}, band).catch(() => {})) : null;
  const kennt = info ? [info.belege ? T.zuo.belege(info.belege) : null, info.von ? T.zuo.zeitraum(datum(info.von), datum(info.bis)) : null, (info.belegarten || []).map(a => T.belege.belegart[a] || a).join(', ') || null].filter(Boolean).join(', ') : '';
  return { oben: info ? el('p', { class: 'zuo-nr gross' }, el('span', { class: 'muted klein' }, T.zuo.art[p.unterart]), ' ', nummerEl(info.nummer_voll, info.nummer), el('span', { class: 'sub' }, kennt)) : null,
    form: el('div', { class: 'formular eng' }, zuBlock, neuBlock, el('p', { class: 'hilfe' }, T.zuo.spaeterAenderbar)), haupt: null,
    hier: [zuBlock ? 'depot_zu' : null, neuBlock ? 'depot_neu' : null].filter(Boolean), tun: { depot_zu: null, depot_neu: null } };
}

// Erstattungen ohne Papierangabe (eingang_ohne_beleg/ohne_papier): EIN Depot für alle Zeilen, aufklappbar die einzelnen Zeilen
// (Tag, Betrag, Text) mit Auswahl; nur für die gewählten bleibt die Frage mit den übrigen offen.
async function ohnePapier({ p, band, f }) {
  const zeilen = (p.daten && p.daten.zeilen) || [];
  const depots = await depotListe();
  const zu = el('select', { class: 'feld', name: 'depot' }, el('option', { value: '' }, T.depotFeld.bitte), depots.map(d => el('option', { value: d.id }, d.name)));
  const us = zeilen.map(z => z.umsatz || {}), eine = new Set(us.map(u => u.waehrung || 'EUR')), summe_ = us.length && eine.size === 1 && us.every(u => u.betrag != null) ? geld(Math.round(us.reduce((s, u) => s + Number(u.betrag), 0) * 100) / 100, [...eine][0]) : null;
  const boxen = zeilen.map(z => el('input', { type: 'checkbox', class: 'zeile-wahl', 'aria-label': T.pruef.ohnePapier.zeileWahl(datum(z.umsatz && z.umsatz.buchungstag)) }));
  const kNur = knopf(T.pruef.ohnePapier.nurGewaehlte(0), { 'data-schreibt': '', disabled: true, onclick: () => senden(true) });
  const zaehlen = () => { const n = boxen.filter(b => b.checked).length; kNur.textContent = T.pruef.ohnePapier.nurGewaehlte(n); kNur.disabled = !n || !zu.value; };
  zu.addEventListener('change', () => zaehlen());
  boxen.forEach(b => b.addEventListener('change', zaehlen));
  const alle = an => () => { boxen.forEach(b => { b.checked = an; }); zaehlen(); };
  async function senden(nur) {
    const werte = { depot: zu.value };
    if (nur) werte.zeilen = zeilen.filter((z, i) => boxen[i].checked).map(z => [z.dokument_id, z.position]);
    if (!nur || werte.zeilen.length === zeilen.length) return antworte(p, 'depot_zu', { depot: zu.value }, band).catch(() => {});
    ersetze(band);
    try {
      await depotBereit();
      await sende(`/api/pruefliste/${p.id}`, { antwort: 'depot_zu', werte, grund: T.pruef.antwort.depot_zu, datenstand: D.datenstand });
      toast(T.pruef.ohnePapier.teilErledigt(werte.zeilen.length, zeilen.length - werte.zeilen.length));
      await neuLaden();                                  // die Frage bleibt mit den übrigen Zeilen offen und wird neu gezeichnet
      nachlauf();
    } catch (e) {
      if (e.grund === 'veraltet') { await neuLaden(); toast(T.pruef.veraltet); return; }
      ersetze(band, fehlerBand(fehlerText(e)));
    }
  }
  const tabelle = el('div', { class: 'tab-scroll' }, el('table', { class: 't ohne-papier', 'aria-label': T.pruef.ohnePapier.zeilen(zeilen.length) },
    el('thead', null, el('tr', null, el('th', { class: 'wahl' }, el('span', { class: 'vh' }, T.pruef.ohnePapier.alleWaehlen)), el('th', null, T.pruef.ohnePapier.datum), el('th', { class: 'n' }, T.pruef.ohnePapier.betrag), el('th', null, T.pruef.ohnePapier.text))),
    el('tbody', null, zeilen.map((z, i) => el('tr', null, el('td', { class: 'wahl' }, boxen[i]), el('td', null, datum(z.umsatz && z.umsatz.buchungstag)),
      el('td', { class: 'n' }, z.umsatz && z.umsatz.betrag != null ? geld(Number(z.umsatz.betrag), z.umsatz.waehrung) : '–'), el('td', null, z.text || ''))))));
  return { oben: null, felder: { depot_zu: depots.length ? el('div', { class: 'formular eng' }, el('label', null, el('span', null, T.pruef.ohnePapier.depot), zu)) : null }, form: [
    zeilen.length ? auf(T.pruef.ohnePapier.zeilen(zeilen.length), { class: 'auf fr-auf ohne-papier-zeilen' },
      el('div', { class: 'knopfreihe' }, knopf(T.pruef.ohnePapier.alleWaehlen, { onclick: alle(true) }, 'leise mini'), knopf(T.pruef.ohnePapier.keine, { onclick: alle(false) }, 'leise mini')),
      tabelle, depots.length ? el('div', { class: 'knopfreihe' }, kNur) : null) : null],
  tun: { depot_zu: depots.length ? () => senden(false) : null }, namen: { depot_zu: T.pruef.ohnePapier.alle(zeilen.length, null, summe_) },
    wahl: depots.length ? { depot_zu: { an: [zu], frei: () => zu.value, grund: T.vorschlag.erstDepot, name: () => T.pruef.ohnePapier.alle(zeilen.length, zu.value ? zu.selectedOptions[0].textContent : null, summe_) } } : {} };
}

// Vorhandene Buchung, die einem früheren falschen Vorschlag ähnelt: bestätigen oder berichtigen
async function fraglich({ p, band, f }) {
  const d = p.daten || {}, recht = p.unterart === 'anrecht_pruefen';
  const bs = (await Promise.all((d.buchungen || []).map(buchungHolen))).filter(b => b && b.aktiv !== false);
  let isin = null;
  const pw = recht ? papierWahl({ label: T.pruef.fraglich.anderesPapier, id: 'rechtPapier', gewaehlt: i => { isin = i; } }) : null;
  if (pw) pw.input.name = 'isin';
  const zu = pw ? el('div', { class: 'formular eng', hidden: true }, pw.knoten) : null;
  // vorbelegt mit der wahrscheinlicheren Art; gespeichert wird erst in der Maske
  const b = bs[0] || {}, vor = { art: p.unterart === 'steuer_pruefen' ? 'bezug' : 'dividende', isin: b.isin, depot: b.depot, datum: b.datum,
    stueck: b.stueck ?? zahl(d.stueck), netto: b.netto != null ? Math.abs(b.netto) : null };
  return { oben: null, felder: { anderes_papier: zu }, tun: { andere_art: bs.length ? () => alsBuchung(p, 'andere_art', vor, f.name('andere_art')) : null,
      anderes_papier: zu ? aufdecken(zu, T.pruef.fraglich.diesesPapier, () => { if (!isin) { ersetze(band, fehlerBand(T.pruef.fraglich.erstPapier)); pw.input.focus(); return; } antworte(p, 'anderes_papier', { isin }, band).catch(() => {}); }) : null } };
}

// Alle übrigen Arten: Quelle, Eintrag und Antworten genügen; daneben der Beleg
async function allgemein({ p, dok }) {
  const w = werteEl(p, dok);
  return { oben: null, rechts: dok ? belegBild(dok, w ? w.quellen : []) : null, einzeln: w ? w.tab : null };
}
// Vorgang aus dem Extrakt (Dezimaltext) als Buchung in API-Form
export function vorbelegt(v, p) {
  const b = { art: v.art || null, isin: v.isin || p.isin || null, datum: v.zahltag || v.datum || v.valuta || null, ex_tag: v.ex_tag || null, stueck: zahl(v.stueck),
    kurs: zahl(v.kurs), kurs_waehrung: v.kurs_waehrung || null };
  const steuer = summe(v, ['quellensteuer_eur', 'kest_eur', 'soli_eur', 'kist_eur']);
  if (v.brutto_eur != null || v.brutto != null) b.brutto = zahl(v.brutto_eur ?? (v.brutto_waehrung === 'EUR' ? v.brutto : null));
  if (steuer) b.steuern = Math.round(steuer * 100) / 100;
  // Beträge in fremder Währung nie als Euro vorbelegen
  const n = v.netto_eur ?? v.endbetrag_eur ?? (v.endbetrag_waehrung === 'EUR' ? v.endbetrag : null) ?? (v.netto_waehrung === 'EUR' ? v.netto : null);
  if (n != null) b.netto = zahl(n);
  // Steuer ohne Ertrag (wie buchen_aus_extrakt): vor Steuern zählt 0, der Betrag steht mit Vorzeichen im Netto; eine ausgezahlte Thesaurierung nicht
  const bargeldlos = v.buchung === 'keine', belastet = (v.buchung === 'belastung') !== !!v.storno;
  if (v.art === 'vorabpauschale' || v.art === 'thesaurierung' && (bargeldlos || belastet)) {
    delete b.brutto; delete b.steuern;
    if (b.netto) b.netto = v.storno ? Math.abs(b.netto) : -Math.abs(b.netto); else if (bargeldlos) b.netto = 0;
  }
  for (const k of Object.keys(b)) if (b[k] == null) delete b[k];
  return b;
}
// Antwort mit einer ganzen Buchung: allgemeine Maske, vorbelegt; Speichern schickt die Antwort statt POST /api/buchungen
async function alsBuchung(p, antwort, vor, titel, depot = frageDepot(p)) {
  // neu gelesener Beleg: seine Buchung gibt es schon, geändert werden nur ihre Werte
  const da = p.art === 'rechenprobe' && p.unterart === 'neu_gelesen' ? await buchungHolen(p.buchung_id) : null;
  if (da) vor = { ...da, ...vor, art: da.art };
  allgemeineMaske({ vorbelegt: vor, waehlen: true, fest: !!da, titel: (titel || T.pruef.antwort[antwort] || antwort).replace(/ …$/, ''), depot,
    speichern: async buchung => { await antworte(p, antwort, { buchung }, el('div'), undefined, {}, () => $('formular').close('ok')); } });
}
// Was ein Knopf in einem Fenster tut, heißt wie an der Frage: mit den Werten, die eingetragen werden, sonst wie dort
let NAMEN = { id: null, name: null };
const tatVon = (p, antwort, werte) => (werte && werte.buchung && werte.buchung.art ? T.vorschlag.eintragen(ergebnis(werte.buchung)) : NAMEN.id === p.id ? NAMEN.name(antwort) : frage(p).name(antwort)).replace(/ …$/, '');
// Rückfrage vor einer Antwort mit Folgen (rueckfrage, ansichten/aktionen.js). senden(band, fertig, grund) antwortet; fertig schließt das
// Fenster, bevor die nächste Frage gezeichnet wird und den Fokus bekommt. Scheitert es, bleibt das Fenster offen und sagt, warum
function vorher(props, senden) {
  const w = rueckfrage({ ...props, neu: false, tun: fd => senden(el('div'), () => { if (w.form.isConnected) w.dlg.close('ok'); }, fd.get('grund') || '') });
  const h = w.form.querySelector('input[name=bestaetigt]'), sperre = () => { w.knopfS.disabled = !h.checked; };       // gesperrt, bis der Haken darüber sitzt
  if (h) { h.addEventListener('change', sperre); sperre(); }
}
// Worum es geht: bei einer Frage zur ganzen Datei ihr Name, sonst der Gegenstand der Frage
const DATEI_FRAGE = ['mehrere_belege', 'unbekannt', 'unlesbar', 'fehler', 'layout'];
const gegenstandVon = (p, dok) => { const geldA = !VERBORGEN.an && ['storno_ohne_original', 'teilstorno'].includes(p.unterart) && ((p.quelle || {}).angaben || []).find(a => ['endbetrag_eur', 'endbetrag', 'betrag'].includes(a.feld) && a.wert != null);
  return DATEI_FRAGE.includes(p.unterart) && (((p.quelle || {}).dokumente || [])[0] || {}).dateiname || [zusatz(p, dok), geldA ? geld(Math.abs(Number(geldA.wert)), geldA.waehrung) : null].filter(Boolean).join(', '); };
// Der Server hat Bedenken, oder die Rechnung geht nicht auf: erst bestätigen, dass man es geprüft hat
const geprueft = text => el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'bestaetigt' }), el('span', null, text));
const istGeprueft = fd => fd.get('bestaetigt') ? [] : [{ feld: 'bestaetigt', name: T.pruef.bestaetigtName, satz: T.pruef.hakenFehlt }];
// Was der Server gefunden hat (mehrere Belege vermutet, Storno vielleicht doppelt)
function bedenkenFrage(p, dok, antwort, werte, grundWort, punkte, extra) {
  const B = T.pruef.bedenken[grundWort], tat = werte && werte.buchung && werte.buchung.art ? tatVon(p, antwort, werte) : B.tat;
  vorher({ frage: tat + '?', gegenstand: gegenstandVon(p, dok), folge: B.folge, zurueck: T.pruef.gehtZurueck, tat, pruefen: istGeprueft,
    mehr: [el('div', { class: 'merkmale' }, el('p', null, B.gefunden), el('ul', null, punkte.map(t => el('li', null, t)))), geprueft(T.pruef.bedenkenBestaetigen)] },
  (band, fertig) => antworte(p, antwort, { ...(werte || {}), trotzdem: true }, band, '', extra, fertig));
}
// Die Rechnung geht nicht auf: nennt die Abweichung und verlangt eine ausdrückliche zweite Bestätigung
function trotzdemFrage(p, dok, antwort, abweichungen) {
  const tat = tatVon(p, antwort);
  vorher({ frage: tat + '?', gegenstand: gegenstandVon(p, dok), folge: [...abweichungen.map(a => T.pruef.abweichung(eur(a.beleg), eur(a.errechnet), eur(Math.abs(a.beleg - a.errechnet)))), T.pruef.trotzdemFolge].join(' '), zurueck: T.pruef.gehtZurueck, bleibt: T.pruef.trotzdemBleibt, tat, pruefen: istGeprueft,
    mehr: geprueft(T.pruef.trotzdemBestaetigen) },
  (band, fertig) => antworte(p, antwort, { trotzdem: true }, band, T.pruef.trotzdemGrund, {}, fertig));
}
// Weglassen oder so hinnehmen: mit einem Grund, der im Verlauf steht
function weglassenFrage(p, dok, antwort) {
  const hin = antwort === 'quittieren', zahlen = p.daten && p.daten.bank != null && p.daten.app != null ? T.fragen.hinnehmenWas(stk(Number(p.daten.bank)), stk(Number(p.daten.app))) + ' ' : '', beleg = !hin && !!p.dokument_id && p.art !== 'beleg_fehlt' && p.art !== 'eingang_ohne_beleg', tat = antwort === 'ignorieren' && T.fragen.weglassenTat[p.unterart] || tatVon(p, antwort);
  vorher({ frage: tat + '?', gegenstand: gegenstandVon(p, dok), folge: hin ? zahlen + T.fragen.hinnehmenFolge : beleg ? T.pruef.ignorierenFolge : T.fragen.weglassenFolge, zurueck: hin ? T.akt.nichtZurueck : T.fragen.wiederOeffnen,
    tat, grund: true, wartet: hin ? undefined : T.wartet.weglassen }, (band, fertig, grund) => antworte(p, antwort, {}, band, grund, {}, fertig));
}
// Zugang von Hand: Art, Tag, Stück vorbelegt, Kaufpreis mit Hinweis auf den Börsenwert. Unter „Andere Angaben“ steht das Formular gleich
// da, sonst deckt „Von Hand eintragen“ es auf.
function eingangForm({ p, band, f, vorschlag }) {
  const df = depotFeld(frageDepot(p));
  const d = p.daten || {}, isin = p.isin, vor = d.vorschlag || {};
  const fehlt = vor.stueck ?? (d.bank != null && d.app != null ? d.bank - d.app : null);
  const stueck = zahlFeld({ name: 'stueck', art: 'stueck', label: T.pruef.feld.stueck, pflicht: true, wert: fehlt > 0 ? fehlt : null });
  const einstand = zahlFeld({ name: 'netto', label: T.pruef.einstandEur, pflicht: true, platz: T.pruef.einstandPlatz });
  const hilfe = el('p', { class: 'hilfe' });
  const zeitraum = d.von && !d.stichtage;   // bei zusammengefassten Fragen nennen von/bis die Stichtage, nicht den Tag des Eingangs
  // Fragen aus dem Abgleich: der Zugang liegt vor dem ersten betroffenen Stichtag (auch lange davor)
  const dat = el('input', { class: 'feld', type: 'date', name: 'datum', value: vor.datum || (zeitraum ? d.bis : null) || d.stichtag || '',
    min: zeitraum ? d.von : null, max: (zeitraum ? d.bis : null) || d.stichtag || D.stand, required: true });
  const boerse = () => { const k = E.kursAm(isin, dat.value), s = stueck.wert(); hilfe.textContent = k && s ? T.pruef.boersenwertHilfe(eur(k * s)) : ''; };
  const tagHilfe = el('p', { class: 'hilfe', hidden: !!vor.datum || !dat.value }, T.pruef.tagGeschaetzt), stueckHilfe = fehlt > 0 && stueckWoher(p, fehlt) ? el('p', { class: 'hilfe' }, stueckWoher(p, fehlt)) : null;
  dat.oninput = () => { tagHilfe.hidden = true; boerse(); }; stueck.input.addEventListener('input', boerse); setTimeout(boerse);
  const recht = d.ursache === 'recht';      // Recht im Bestand: meist Aktien statt Dividende
  const arten = (recht ? [['wahldividende', T.pruef.wahldividende]] : []).concat(Object.entries(T.pruef.eingangArten));
  const art = auswahl('art', T.pruef.art_, arten, recht ? 'wahldividende' : vor.art === 'einlieferung' ? 'einlieferung' : 'kauf');
  const grund = textFeld('grund', T.akt.grund, { value: T.pruef.eingangGrund });
  const form = el('form', { class: 'formular eng', id: 'eobForm', novalidate: true, hidden: vorschlag ? null : true },
    zeitraum ? el('p', { class: 'hilfe' }, T.pruef.zwischen, ' ', T.pruef.vonBis(datum(d.von), datum(d.bis || d.stichtag))) : null,
    df.knoten, el('div', { class: 'zwei' }, art, el('label', null, el('span', null, T.pruef.tagZugang), dat)), tagHilfe, el('div', { class: 'zwei' }, stueck.knoten, einstand.knoten), stueckHilfe, hilfe, grund,
    el('div', { class: 'knopfreihe' }, el('button', { class: vorschlag ? 'knopf' : 'knopf haupt', 'data-schreibt': '' }, T.pruef.eintragAnlegen)));
  anWahl(form.querySelector('.knopfreihe .knopf'), { an: [stueck.input, einstand.input], frei: () => stueck.lesen().ok && einstand.lesen().ok, grund: T.pruef.erstStueckPreis });
  form.onsubmit = async e => {
    e.preventDefault();
    await df.bereit;
    for (const z of [stueck, einstand]) { z.input.dataset.beruehrt = '1'; z.pruefe(); }
    if (!stueck.lesen().ok || !einstand.lesen().ok) { (stueck.lesen().ok ? einstand : stueck).input.focus(); return; }
    if (df.fehlt()) { ersetze(band, fehlerBand(T.feldPflicht.depot)); felderMarkieren({ depot: 'Pflichtfeld' }, form); return; }
    const fd = new FormData(form), a = fd.get('art');
    const buchung = { art: ['einlieferung', 'wahldividende'].includes(a) ? a : 'kauf', isin, datum: fd.get('datum'), stueck: stueck.wert(), netto: einstand.wert(), notiz: fd.get('grund') || null,
      einstand_quelle: 'eigen', datum_von: zeitraum ? d.von : null, datum_bis: zeitraum ? (d.bis || d.stichtag) : null };
    if (df.wert()) buchung.depot = df.wert();
    antworte(p, 'von_hand', { buchung }, band, fd.get('grund')).catch(() => {});
  };
  // aufgedeckt übernimmt der Knopf im Formular; der in der Reihe verschwindet, und einen Hauptknopf gibt es nur einmal
  form.dataset.eigen = '';
  return { oben: null, form, tun: { von_hand: vorschlag ? null : e => {
    form.hidden = false; const reihe = e.currentTarget.parentElement; e.currentTarget.remove(); reihe.querySelectorAll('.haupt').forEach(k => k.classList.remove('haupt')); stueck.input.focus(); } } };
}
export { leseZahl };
