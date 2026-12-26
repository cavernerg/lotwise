// Schreibende Abläufe, die mehrere Seiten brauchen: neu laden nach dem Schreiben, Rückgängig über Korrekturen,
// Einstand eintragen, Handkurs, Beleg kommt nicht, Kauf zurücknehmen; dazu die zwei Bausteine für Fenster: formDialog und rueckfrage.
import { erkl } from '../ui/erklaerung.js';
import { $, el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { ladenBeginnen, vergessen, papier, D } from '../daten.js';
import { datum, eur, heute, nf2, pct, stk, waehrung } from '../format.js';
import { adresse, brauchtDepot, gehe } from '../zustand.js';
import { T } from '../texte.js';
import { hinweis, knopf } from '../ui/bausteine.js';
import { belegWeg } from '../ui/beleg.js';
import { fehlerAmKnopf, fehlerBand, textFeld, zahlFeld } from '../ui/felder.js';
import { ungesichert } from '../ui/dialogschutz.js';
import { sendeKnopf } from '../ui/senden.js';
import { beanstanden, fuss, oeffnen, vomServer, warten, zahlPruefen, zusammenfassung } from '../ui/maske.js';
import { felderText, fehlerText, toast } from '../ui/meldung.js';

// Alles gleichzeitig neu anfragen. Eine Seite ohne Depot (Belege) wartet nur auf Status und Einstellungen und zeichnet sofort neu,
// ihre Listen kommen gleichzeitig; das Depot lädt im Hintergrund weiter (lotwise:depot zeichnet Seiten mit Zahlen danach neu).
async function laden() {
  const l = ladenBeginnen();
  if (brauchtDepot()) { await Promise.all([l.depot, l.rest]); return; }
  l.depot.then(() => dispatchEvent(new Event('lotwise:depot')), () => {});
  await l.rest;
}
// Was Lotwise von selbst getan hat, überall gleich: der Grund am Wort und derselbe Knopf für den Rückweg (frage: Nummer der erledigten Frage)
export const splitSelbst = s => erkl(T.belege.selbst.gebucht, T.belege.selbst.grundSplit(datum(s.danach)));
export const selbstZurueck = (frage, danach = neuLaden) => sendeKnopf(T.belege.selbst.zurueck, T.wartet.zuruecknehmen, async () => {
  await api('/api/pruefliste/wieder_oeffnen', { daten: { ids: [frage] } });
  return { text: T.belege.selbst.fertig, danach };
}, {}, 'leise');
export async function neuLaden() { vergessen(); await laden(); gehe({}, true); }
// Neuer Stand aus dem Hintergrund (Ende eines Uploads, wartende Belege, Rückkehr in den Tab): Daten laden, die Seite aber nur
// neu aufbauen, wenn dabei nichts verloren geht – keine geänderten, noch nicht gesendeten Eingaben auf der Seite, kein offenes
// Formular. Sonst bleibt die Seite stehen und eine Meldung bietet „Aktualisieren“ an; jeder Seitenwechsel zeigt den neuen Stand.
export async function stillAktualisieren() {
  vergessen(); await laden();
  if (ungesichert()) { toast(T.app.neueDaten, () => gehe({}, true), T.app.aktualisieren); return false; }
  gehe({}, true);
  return true;
}

// Rücknahme einer Korrektur: sie ist eine Einheit, zurückgenommen wird über ihre Hauptzeile (die erste), der Rest geht mit
export async function korrekturenZurueck(ids) {
  try {
    const r = await sende(`/api/korrekturen/${Math.min(...ids)}/ruecknahme`, { grund: T.akt.rueckgaengigGrund });
    toast(r.hinweis || T.akt.zurueckgenommen);
  } catch (e) { if (e.grund !== 'schon_zurueckgenommen') fehlerAmKnopf(e); }
  await neuLaden();
}
export async function buchungZurueck(id) {
  try { await sende(`/api/buchungen/${id}`, { grund: T.akt.rueckgaengigGrund }, 'DELETE'); toast(T.akt.zurueckgenommen); }
  catch (e) { fehlerAmKnopf(e); }
  await neuLaden();
}

// Was sich ganz zurücknehmen lässt, geht ohne Rückfrage mit einem Klick (senden, ui/senden.js); danach bietet die Meldung „Rückgängig“ an.
// Der Weg zurück dahinter: tun() stellt den Stand davor her
export const zurueckholen = (tun, nach = neuLaden) => async () => {
  try { await tun(); toast(T.akt.zurueckgenommen); } catch (e) { fehlerAmKnopf(e); }
  await nach();
};

// Das eine Eingabefenster (docs/gestaltung.md 6). titel: dieselben Worte wie der Knopf, der es öffnet; unter: worum es geht;
// pruefen(fd): was fehlt oder nicht stimmt, [{ feld, name, satz }], vor dem Senden; speichern(fd) schreibt und gibt eine Meldung, false
// (das Fenster bleibt offen) oder wirft: Nennt der Server Felder, steht sein Satz am Feld (feldnamen: { Feld beim Server: Feld hier }),
// sonst über dem Fuß. grund: '' ist „Grund (freiwillig)“ als letztes Feld, ein Text steht zugeklappt unter „Weitere Angaben“;
// danach: was unter den Feldern steht. Eine Frage vor einem Schritt mit Folgen gehört in rueckfrage().
export function formDialog({ titel, unter = null, inhalt, grund = null, danach = null, speichernText, wartet = T.wartet.speichern, pruefen = () => [], speichern, feldnamen = {},
  breit = false, nachher, abbrechenText = T.akt.abbrechen, dlg = $('formular'), neu = true, frage = null }) {
  const nr = dlg.id, summe = zusammenfassung(nr === 'formular' ? 'esFehlt' : 'esFehlt-' + nr), band = el('div', { class: 'band-platz' });
  const knopfS = el('button', { class: 'knopf haupt', type: 'submit', 'data-schreibt': '', 'aria-describedby': summe.knoten.id }, speichernText);
  const ab = knopf(abbrechenText, { onclick: () => dlg.close('ab') }, 'leise'), grundFeld = grund == null ? null : textFeld('grund', T.akt.grund, { value: grund, autocomplete: 'off' });
  const form = el('form', { method: 'dialog', novalidate: true }, el('h2', { id: 'h-' + nr }, titel), unter ? el('p', { class: 'muted klein' }, unter) : null, inhalt,
    grund ? el('details', { class: 'auf weitere' }, el('summary', null, T.ein.weitereAngaben), grundFeld) : grundFeld, danach, band, fuss(summe, ab, knopfS));
  let laeuft = false, gezeigt = false, server = [];
  const beanstandet = l => { gezeigt = true; beanstanden(form, l, summe); };
  const geaendert = () => {
    if (!gezeigt) return;
    server = server.filter(x => (form.querySelector(`[name="${x.feld}"]`) || {}).serverfehler);
    summe.zeige([...pruefen(new FormData(form)), ...server], form);
  };
  form.addEventListener('input', geaendert); form.addEventListener('change', geaendert);
  form.onsubmit = async e => {
    e.preventDefault();
    if (laeuft) return;
    const fd = new FormData(form), fehlt = pruefen(fd);
    ersetze(band); server = [];
    if (fehlt.length) { beanstandet(fehlt); return; }
    summe.zeige([]); gezeigt = false; laeuft = true;
    const wieder = warten(knopfS, wartet);
    try {
      const meldung = await speichern(fd);
      if (meldung === false) { wieder(); return; }
      if (form.isConnected) dlg.close('ok');       // währenddessen geschlossen und etwas anderes geöffnet: das bleibt offen
      if (meldung) toast(meldung.text || meldung, meldung.rueck);
      if (neu) await neuLaden();
      if (nachher) nachher();
    } catch (err) {
      const { am, rest } = vomServer(form, err.felder, feldnamen);
      wieder(); server = am;
      if (am.length) beanstandet(am);
      if (!am.length || Object.keys(rest).length) { ersetze(band, fehlerBand(am.length ? felderText(rest) : fehlerText(err))); band.scrollIntoView({ block: 'center' }); }
    } finally { laeuft = false; }
  };
  if (frage) form.onkeydown = e => { if (e.key === 'Enter' && e.target.matches('input')) e.preventDefault(); };
  oeffnen(dlg, { klasse: [frage ? 'rueck' : 'maske', 'fester-fuss', breit ? 'breit' : ''].filter(Boolean).join(' '), titelId: 'h-' + nr, beschreibung: frage, inhalt: form, fokus: frage ? ab : null });
  return { dlg, form, knopfS, band };
}

// Die eine Rückfrage vor einem Schritt, der sich nicht oder nur zum Teil zurücknehmen lässt (docs/gestaltung.md 6). frage: Tuwort und
// Sache mit Fragezeichen; gegenstand: was genau, allein in einer Zeile; folge, zurueck (lässt es sich zurücknehmen?), bleibt: je ein
// Satz; mehr: Haken und Zahlen dazu; grund: fragt nach „Grund (freiwillig)“; eintippen: der Name, der zur Sicherheit einzutippen ist;
// tat und wartet: Knopf (ohne: die Frage ohne ihr Zeichen) und Knopf beim Warten; tun(fd) wie speichern(fd) von formDialog. Der Fokus
// liegt auf „Abbrechen“, Enter in einem Feld löst nichts aus.
export function rueckfrage({ frage, gegenstand, folge, zurueck, bleibt = null, mehr = null, eintippen = null, grund = false, tat = frage.replace('?', ''), wartet, pruefen = () => [], tun, ...weiter }) {
  const satz = (art, text) => text ? el('p', { class: 'rf-' + art, 'data-satz': art === 'gegenstand' ? null : 'folge' }, text) : null, id = 'rf-text';
  return formDialog({ ...weiter, titel: frage, frage: id, speichernText: tat, wartet, speichern: tun, grund: grund ? '' : null,
    inhalt: [el('div', { class: 'rf-text', id }, satz('gegenstand', gegenstand), satz('folge', folge), satz('zurueck', zurueck), satz('bleibt', bleibt)), mehr,
      eintippen ? textFeld('bestaetigung', T.akt.eintippen(eintippen), { autocomplete: 'off', spellcheck: 'false' }) : null],
    pruefen: fd => [...pruefen(fd), ...(eintippen && String(fd.get('bestaetigung')).trim() !== eintippen ? [{ feld: 'bestaetigung', name: T.akt.eintippenName, satz: T.akt.eintippenSatz(eintippen) }] : [])] });
}

// Einstand eintragen: Korrektur am Einstand der Zugangsbuchung, optional echtes Kaufdatum
export function einstandDialog(t, titel = T.kauf.einstandEintragen) {
  // Bei einem Übertrag kann ein Eingang aus mehreren Käufen bestehen: Eingetragen wird für die ganze Buchung
  const teile = D.tranchen.filter(x => x.buchung_id === t.buchung_id), ganz = teile.some(x => x.einstand == null) ? null : teile.reduce((s, x) => s + x.einstand, 0);
  const eingang = t.herkunft === 'einlieferung' ? t.eingang : null;
  const betrag = zahlFeld({ name: 'einstand', label: t.uebertrag ? erkl(T.akt.einstandLabel, T.akt.einstandUebertrag) : T.akt.einstandLabel, pflicht: true, wert: t.einstand_quelle === 'eigen' ? ganz : null });
  const dat = textFeld('datum', T.akt.kaufdatumLabel, { type: 'date', max: eingang || heute() });
  formDialog({
    titel, unter: T.akt.einstandUnter(papier(t.isin).name, datum(eingang || t.datum), stk(teile.reduce((s, x) => s + x.stueck, 0)), ganz == null ? T.akt.offen : eur(ganz), T.quelle[t.einstand_quelle] || ''),
    inhalt: [betrag.knoten, dat, el('p', { class: 'hilfe' }, T.akt.einstandHilfe)], grund: T.akt.einstandGrund, feldnamen: { netto: 'einstand', kaufdatum: 'datum' },
    speichernText: T.akt.einstandSpeichern, pruefen: () => zahlPruefen(betrag, T.ein.kaufpreis, T.akt.einstandFehlt),
    speichern: async fd => {
      const aenderungen = { netto: betrag.wert() };
      if (fd.get('datum')) aenderungen[eingang ? 'kaufdatum' : 'datum'] = fd.get('datum');
      const r = await sende(`/api/buchungen/${t.buchung_id}/korrekturen`, { aenderungen, grund: fd.get('grund') || '' });
      return { text: T.akt.einstandGespeichert(eur(betrag.wert())), rueck: () => korrekturenZurueck(r.korrekturen) };
    } });
}

// Erlös eintragen: der Betrag, den es für einen Abgang ohne Verkauf gab. Er gilt für die ganze Buchung, auch wenn sie mehrere Käufe trifft
export function erloesDialog(t) {
  const a = t.abgaenge.find(x => x.netto == null), stueck = D.tranchen.flatMap(x => x.abgaenge).filter(x => x.buchung_id === a.buchung_id).reduce((s, x) => s + x.stueck, 0);
  const betrag = zahlFeld({ name: 'erloes', label: T.pruef.erloesEur, pflicht: true });
  formDialog({ titel: T.offen.erloesEintragen, unter: T.akt.erloesUnter(papier(t.isin).name, stk(stueck), datum(a.datum)), inhalt: betrag.knoten, grund: T.akt.erloesGrund, feldnamen: { netto: 'erloes' },
    speichernText: T.akt.erloesSpeichern, pruefen: () => zahlPruefen(betrag, T.pruef.erloesEur, T.akt.erloesFehlt),
    speichern: async fd => {
      const r = await sende(`/api/buchungen/${a.buchung_id}/korrekturen`, { aenderungen: { netto: betrag.wert() }, grund: fd.get('grund') || '' });
      return { text: T.akt.erloesGespeichert(eur(betrag.wert())), rueck: () => korrekturenZurueck(r.korrekturen) };
    } });
}

// Handkurs, wenn ein Kurs fehlt: Warnung über 20 % Abweichung, speichern geht trotzdem. Darunter die Kurse von Hand zum Löschen
export function handkursDialog(isin, letzter) {
  const warn = el('p', { class: 'warn', hidden: true });
  const kurs = zahlFeld({ name: 'kurs', art: 'kurs', label: T.akt.kursLabel(papier(isin).waehrung || 'EUR'), pflicht: true, platz: T.akt.kursPlatz,
    beiAenderung: () => { const v = kurs.wert(), abw = letzter ? v / letzter - 1 : NaN; warn.hidden = !(isFinite(abw) && Math.abs(abw) > .2); warn.textContent = T.akt.kursWarn(pct(abw)); } });
  const bis = new Date().toLocaleDateString('sv');   // heute als JJJJ-MM-TT in Ortszeit; dieselben Grenzen prüft der Server
  const liste = el('div');
  formDialog({
    titel: T.kauf.kursEintragen, unter: T.akt.kursUnter(papier(isin).name, letzter ? `${nf2.format(letzter)} ${waehrung(papier(isin).waehrung || 'EUR')}` : '–'),
    inhalt: [el('div', { class: 'zwei' }, kurs.knoten, textFeld('datum', T.akt.datum, { type: 'date', value: '', min: '1970-01-01', max: bis })), warn], grund: T.akt.kursGrund, danach: liste,
    speichernText: T.akt.kursSpeichern,
    pruefen: fd => { const tag = fd.get('datum') || ''; return [...zahlPruefen(kurs, T.ein.kurs, T.akt.kursFehlt), ...(tag < '1970-01-01' || tag > bis ? [{ feld: 'datum', satz: T.akt.kursDatumFalsch, falsch: !!tag }] : [])]; },
    speichern: async fd => {
      await sende('/api/kurse', { kurs: { isin, datum: fd.get('datum'), kurs: kurs.wert(), waehrung: papier(isin).waehrung || 'EUR' }, grund: fd.get('grund') || '' });
      return T.akt.kursGespeichert(nf2.format(kurs.wert()));
    } });
  api(`/api/kurse?isin=${encodeURIComponent(isin)}`).then(r => {
    const hand = r.kurse.filter(k => k.quelle === 'hand').reverse();
    if (hand.length) ersetze(liste, el('details', { class: 'auf', open: hand.length <= 5 }, el('summary', null, T.akt.kurseVonHand(hand.length)), el('ul', null, hand.map(k => el('li', null, `${datum(k.datum)}: ${nf2.format(k.kurs)} ${k.waehrung} `,
      sendeKnopf(T.akt.kursLoeschen, T.wartet.loeschen, () => handkursLoeschen(isin, k), { 'aria-label': T.akt.kursLoeschenAria(datum(k.datum)) }, 'leise mini'))))));
  }).catch(() => {});   // ohne Liste bleibt das Eintragen möglich
}
async function handkursLoeschen(isin, k) {
  await sende(`/api/kurse?isin=${encodeURIComponent(isin)}&datum=${encodeURIComponent(k.datum)}`, undefined, 'DELETE');
  return { text: T.akt.kursGeloescht, rueck: zurueckholen(() => sende('/api/kurse', { kurs: { isin, datum: k.datum, kurs: k.kurs, waehrung: k.waehrung }, grund: T.akt.rueckgaengigGrund })),
    danach: () => { $('formular').close('wechsel'); return neuLaden(); } };
}

// Die nächsten beiden sind Taten für sendeKnopf: senden und sagen, was danach kommt.
// „Es gibt keinen Beleg“: Korrektur beleg_erwartet=false; keine Hinweise mehr, nie automatisch verknüpft
export async function belegKommtNicht(id) {
  const r = await sende(`/api/buchungen/${id}/korrekturen`, { aenderungen: { beleg_erwartet: false }, grund: T.akt.kommtNichtGrund });
  return { text: T.akt.kommtNichtFertig, rueck: () => korrekturenZurueck(r.korrekturen), danach: neuLaden };
}

// Zurücknehmen = außer Kraft setzen (Buchungen werden nie gelöscht); wieder in Kraft über die Rücknahme der Korrektur
export async function buchungZuruecknehmen(id) {
  const r = await sende(`/api/buchungen/${id}`, { grund: T.akt.zurueckGrund }, 'DELETE');
  gehe({ k: '' });
  return { text: T.akt.zurueckFertig, rueck: () => korrekturenZurueck(r.korrekturen), danach: neuLaden };
}

export const holeKorrekturen = id => api(`/api/korrekturen?buchung=${encodeURIComponent(id)}`);

// Verknüpfung eines Belegs mit einer Buchung lösen (api_formate 4 und 16). Bestätigt ein anderer Beleg die Buchung
// (409 teil_einer_zusammenfassung bzw. bestaetigt_durch), zeigt der Dialog die Schritte in der nötigen Reihenfolge mit Links.
export function loesenDialog(buchungId, dokumentId) {
  const schritte = el('div'), teile = D.tranchen.filter(t => t.buchung_id === buchungId);
  rueckfrage({ frage: T.akt.loesenTitel, gegenstand: teile.length ? T.akt.buchungSatz(papier(teile[0].isin).name, stk(teile.reduce((s, t) => s + t.stueck, 0)), datum(teile[0].eingang || teile[0].datum)) : T.akt.buchungNr(buchungId),
    folge: T.akt.loesenText, zurueck: T.akt.loesenZurueck, mehr: schritte, grund: true, tat: T.akt.loesen, wartet: T.wartet.loesen,
    tun: async fd => {
      ersetze(schritte);
      try { await api(`/api/buchungen/${buchungId}/belege/${dokumentId}`, { methode: 'DELETE', daten: { grund: fd.get('grund') || '' } }); }
      catch (e) {
        const f = e.daten && e.daten.fehler;
        if (!['teil_einer_zusammenfassung', 'bestaetigt_durch'].includes(e.grund) || !f) throw e;
        const buchLink = id => { const tr = D.tranchen.find(t => t.id === id); return tr ? el('a', { href: adresse('kaeufe', '', { k: String(id), sel: '', p: '', t: 'pruefen' }) }, T.akt.buchungNr(id)) : el('span', null, T.akt.buchungNr(id)); };
        const dokLink = belegWeg(f.dokument_id, { text: T.akt.anderenBeleg });
        const liste = (f.buchungen || []).filter(id => id !== buchungId);
        ersetze(schritte, hinweis('', 'ca', T.meldung.hinweis, [el('b', null, T.akt.loesenErst[e.grund]),
          el('ol', { class: 'schritte' },
            liste.length ? el('li', null, T.akt.schrittAusserKraft, ' ', liste.map((id, i) => [i ? ', ' : '', buchLink(id)])) : null,
            el('li', null, T.akt.schrittAnderer, ' ', dokLink),
            el('li', null, T.akt.schrittDieser))]));
        return false;
      }
      return T.akt.geloest;
    } });
}
