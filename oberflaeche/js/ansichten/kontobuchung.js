// Einzahlung oder Auszahlung auf ein Bankkonto von Hand: eintragen, ändern, zurücknehmen und wieder in Kraft setzen (api_formate 17,
// /api/kontobuchungen). Prüfen und Speichern ist ein Schritt: Steht die Zahlung schon da, antwortet der Server mit 409 und den Zeilen.
import { $, el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { liste } from '../daten.js';
import { VERBORGEN, betrag, datum, eur, heute, zeitpunkt } from '../format.js';
import { T } from '../texte.js';
import { auswahl, fehlerAmKnopf, textFeld, zahlFeld } from '../ui/felder.js';
import { toast } from '../ui/meldung.js';
import { sendeKnopf } from '../ui/senden.js';
import { depotFeld } from '../ui/depotfeld.js';
import { zusammenfassung } from '../ui/maske.js';
import { formDialog, neuLaden, zurueckholen } from './aktionen.js';
import { gegenueber, klaerung } from './fragebild.js';
import { ergebnis } from './fragen.js';
import { WAEHRUNGEN, ablauf, depotFehlt, falsche, feld, fussEl, kopf, mitgenommen, speichernKnopf, zeigen } from './eingabe.js';

const ART = { einzahlung: T.umsaetze.art.einzahlung, auszahlung: T.umsaetze.art.auszahlung }, NEU = 'neu', K = T.kontobuchung;
const pfad = id => `/api/kontobuchungen/${id}`;
const geld = (v, w) => w === 'EUR' ? eur(v) : betrag(v) + ' ' + w;

// Der Weg zurück über den Eintrag im Verlauf
const wiederWieVorher = (id, verlauf) => zurueckholen(() => sende(`${pfad(id)}/ruecknahme`, { verlauf, grund: T.akt.rueckgaengigGrund, trotzdem: true }));
const ausserKraft = id => zurueckholen(() => sende(pfad(id), { grund: T.akt.rueckgaengigGrund }, 'DELETE'));

// Hinweis des Servers vor dem Speichern, im Aufbau jeder Frage: die Eingabe, was schon da ist, zwei Antworten mit ihrem Ergebnis.
// wie: 'eintragen', 'aendern' oder 'wieder' (eine zurückgenommene soll wieder zählen)
const tage = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);
function vorhanden(fehler, b, konto, waehrung, ja, nein, wie = 'eintragen') {
  const zs = fehler.zeilen, betragVon = b.art === 'auszahlung' ? -b.betrag : b.betrag;
  const angaben = (tag, wert, w) => [{ feld: 'buchungstag', typ: 'tag', wert: tag }, { feld: 'betrag', typ: 'betrag', wert, waehrung: w }];
  const eigene = angaben(b.datum, betragVon, waehrung), paare = zs.slice(0, 3).map(z => gegenueber(eigene, angaben(z.buchungstag, z.betrag, z.waehrung)));
  const zurueck = { id: 'zurueck', name: K.nein[wie] || T.ein.doppeltNein, zeile: K.neinZeile, tun: nein }, weiter = { id: 'weiterer', name: K.ja[wie](ergebnis({ ...b, waehrung })), zeile: zs.length ? K.jaZeile : null, tun: ja };
  return klaerung({ class: 'hz-doppelt', role: 'alert', titel: zs.length ? K.weitere : K.stimmt, satz: fehler.grund === 'schon_da' && zs.length === 1 && tage(b.datum, zs[0].buchungstag) ? K.amTag(geld(b.betrag, waehrung), tage(b.datum, zs[0].buchungstag)) : K.hinweis[fehler.grund], mehr: K.hinweisMehr,
    quelle: { art: wie === 'wieder' ? 'zurueckgenommen' : 'eingabe', dokumente: [], angaben: [{ feld: 'art', typ: 'art', wert: b.art }, ...(paare.length ? paare[0][0] : eigene), { feld: 'konto', typ: 'text', wert: konto }] },
    eintrag: { eintraege: paare.map(([, da], i) => ({ angaben: [...da, { feld: 'woher', typ: 'text', wert: zs[i].von_hand ? K.vonHand : K.auszug, bezeichnung: K.steht }, { feld: 'konto', typ: 'text', wert: zs[i].bankkonto_name || konto }] })), weitere: Math.max(0, zs.length - 3) },
    antworten: fehler.grund === 'schon_da' ? [{ ...zurueck, art: 'haupt' }, weiter] : [weiter, zurueck] });
}

// opt: { art, konto?: vorgewähltes Bankkonto, vor?: aus einem anderen Formular mitgenommen } oder { bearbeite: Buchung }
export async function kontobuchungDialog(opt = {}) {
  const alt = opt.bearbeite || null, vor = opt.vor || {};
  let konten;
  try { konten = (await liste('/api/bankkonten')).bankkonten.filter(k => k.umfang === 'alle'); } catch (e) { fehlerAmKnopf(e); return; }
  const vorwahl = alt ? alt.bankkonto : konten.some(k => k.id === opt.konto) ? opt.konto : konten.length === 1 ? konten[0].id : konten.length ? '' : NEU;
  const artFeld = auswahl('art', T.ein.art, Object.entries(ART), alt ? alt.art : opt.art || 'einzahlung'), art = artFeld.querySelector('select');
  const dat = el('input', { class: 'feld', type: 'date', name: 'datum', value: alt ? alt.datum : vor.datum || '', max: heute(), required: true });
  const kontoFeld = auswahl('konto', K.konto, [...(vorwahl ? [] : [['', K.kontoWaehlen]]), ...konten.map(k => [k.id, T.umsaetze.kontoName(k.nummer, k.waehrung, k.name)]), [NEU, K.neuesKonto]], vorwahl);
  const konto = kontoFeld.querySelector('select');
  kontoFeld.hidden = !konten.length;                                         // ohne Auswahl ist nur ein neues möglich
  const name = el('input', { class: 'feld', name: 'name', maxlength: '60', autocomplete: 'off' });
  const waehrung = el('select', { class: 'feld', name: 'waehrung' }, WAEHRUNGEN.map(w => el('option', { value: w }, w)));
  const df = depotFeld({ anlegen: true, beiAenderung: () => lauf.geaendert() });
  const neuBox = el('div', { class: 'hz-felder', role: 'group', 'aria-label': K.neuesKontoAria }, feld(K.name, name), feld(K.waehrung, waehrung), df.knoten);
  const fBetrag = zahlFeld({ name: 'betrag', label: '', pflicht: true, wert: alt ? alt.betrag : null, beiAenderung: () => lauf.geaendert() });
  const notizFeld = textFeld('notiz', K.notiz, { maxlength: '1000', value: alt ? alt.notiz || '' : vor.notiz || '', class: 'feld' + (alt && VERBORGEN.an ? ' ums-geheim' : '') }), notiz = notizFeld.querySelector('input');
  const sp = speichernKnopf(''), summe = zusammenfassung(), fuss = fussEl(summe, sp), form = el('form', { method: 'dialog', id: 'einForm', novalidate: true, 'aria-labelledby': 'h-ein' });
  const istNeu = () => konto.value === NEU, w = () => istNeu() ? waehrung.value : (konten.find(k => k.id === konto.value) || {}).waehrung;
  function offen() {
    const l = [], fehlt = (f, n, satz) => l.push({ feld: f, name: n, satz });
    if (!dat.value) fehlt('datum', T.ein.tag, T.ein.amFeld.datum);
    if (!konto.value) fehlt('konto', K.konto, K.amFeld.konto);
    if (istNeu()) { if (!name.value.trim()) fehlt('name', K.name, K.amFeld.name); l.push(...depotFehlt(df)); }
    if (fBetrag.lesen().leer) fehlt('betrag', T.ein.betrag, K.amFeld.betrag);
    return [...l, ...falsche([[fBetrag, T.ein.betrag, true]])];
  }
  const buchung = () => ({ art: art.value, datum: dat.value, betrag: fBetrag.wert(), notiz: notiz.value.trim() || null,
    ...(istNeu() ? { konto_neu: { name: name.value.trim(), waehrung: waehrung.value, ...(df.wert() ? { depot: df.wert() } : {}) } } : { konto: konto.value }) });
  async function speichern(b, trotzdem) {
    if (alt) { await aendern(alt, b, trotzdem); return; }
    const r = await sende('/api/kontobuchungen', { buchung: b, trotzdem, ...(istNeu() ? df.zusatz() : {}) });
    $('formular').close('ok');
    toast(K.gespeichert(ART[b.art]), ausserKraft(r.buchung.id));
    await neuLaden();
  }
  const lauf = ablauf({ form, sp, fuss, summe, df, offen, buchung, speichern, ohnePruefung: true, beschriftung: { name: K.name, betrag: T.ein.betrag, konto: K.konto },
    nachfrage: (e, b, ja, nein) => e.status === 409 && K.hinweis[e.grund] ? vorhanden(e.daten.fehler, b, istNeu() ? name.value.trim() : konto.selectedOptions[0].textContent, w(), ja, nein, alt ? 'aendern' : 'eintragen') : null });
  function zeichne() {
    form.querySelector('#h-ein').textContent = alt ? K.aendernTitel(ART[alt.art]) : K.titel(ART[art.value]);
    sp.textContent = alt ? T.ein.aenderungSpeichern : K.speichern(ART[art.value]);
    neuBox.hidden = !istNeu();
    fBetrag.knoten.querySelector('span').textContent = w() ? K.betragIn(w()) : T.ein.betrag;
    lauf.geaendert();
  }
  for (const f of [art, konto, waehrung]) f.addEventListener('change', zeichne);
  for (const f of [dat, name, notiz]) f.addEventListener('input', () => lauf.geaendert());
  const mitnehmen = () => ({ datum: dat.value || null, notiz: notiz.value.trim() });
  ersetze(form, kopf(' ', alt || !opt.vor ? null : mitnehmen), mitgenommen(vor), el('div', { class: 'hz-felder' }, artFeld, feld(T.ein.tag, dat)), kontoFeld, neuBox,
    el('div', { class: 'hz-felder' }, fBetrag.knoten, notizFeld), alt ? null : el('p', { class: 'hilfe' }, K.hilfe), lauf.knoten, fuss, alt ? [weg(alt), verlaufEl(alt)] : null);
  zeichne();
  zeigen(form, alt ? fBetrag.input : konten.length ? konto.value ? fBetrag.input : konto : name);
}

// Nur geänderte Felder
async function aendern(alt, b, trotzdem) {
  const jetzt = { art: alt.art, datum: alt.datum, betrag: alt.betrag, notiz: alt.notiz, konto: alt.bankkonto }, aenderungen = Object.fromEntries(Object.entries(b).filter(([k, v]) => (jetzt[k] ?? null) !== v));
  if (!Object.keys(aenderungen).length) { $('formular').close('ok'); toast(T.ein.keineAenderung); return; }
  const r = await sende(`${pfad(alt.id)}/korrekturen`, { aenderungen, grund: T.ein.bearbeitetGrund, trotzdem });
  $('formular').close('ok');
  toast(T.ein.geaendert, wiederWieVorher(alt.id, r.verlauf));
  await neuLaden();
}
const weg = b => el('div', { class: 'knopfreihe' }, sendeKnopf(K.zuruecknehmen, T.wartet.zuruecknehmen, async () => {
  const r = await sende(pfad(b.id), { grund: T.akt.zurueckGrund }, 'DELETE');
  return { text: K.wegFertig, rueck: wiederWieVorher(b.id, r.verlauf), danach: () => { $('formular').close('wechsel'); return neuLaden(); } };
}, {}, 'leise'));

// Verlauf: was sich wann änderte; Beträge und Notizen wie überall (Beträge verbergen)
function wertText(k, v, b) {
  if (v == null || v === '') return '–';
  if (k === 'betrag') return geld(v, b.waehrung);
  if (k === 'datum') return datum(v);
  if (k === 'art') return ART[v];
  return k === 'notiz' && VERBORGEN.an ? T.umsaetze.notizVerborgen : String(v);
}
const verlaufZeile = (v, b) => el('li', null, `${zeitpunkt(v.erstellt)}: ${K.ereignis[v.ereignis]}`, Object.keys(v.neu).filter(k => K.feld[k]).map(k => `; ${K.feld[k]}: ${wertText(k, v.alt[k], b)} → ${wertText(k, v.neu[k], b)}`),
  v.grund ? `; ${T.akt.grund}: ${VERBORGEN.an ? T.umsaetze.textVerborgen : v.grund}` : null);
const verlaufEl = b => el('details', { class: 'auf weitere', id: 'kbVerlauf' }, el('summary', null, T.einordnen.verlauf), el('ul', { class: 'klein' }, b.verlauf.map(v => verlaufZeile(v, b))));

// Eine vorhandene Buchung öffnen: ändern, oder wieder in Kraft setzen, wenn sie zurückgenommen ist
export async function kontobuchungOeffnen(id) {
  let b;
  try { b = (await api(pfad(id))).buchung; } catch (e) { fehlerAmKnopf(e); return; }
  if (b.aktiv) { await kontobuchungDialog({ bearbeite: b }); return; }
  const letzte = b.verlauf.filter(v => v.ereignis === 'ausser_kraft' && !v.zurueckgenommen_durch).pop();
  let trotzdem = false;
  const f = formDialog({ titel: K.ausserKraftTitel(ART[b.art], geld(b.betrag, b.waehrung)), unter: `${datum(b.datum)}, ${b.konto_name}`, inhalt: [el('p', { 'data-satz': 'folge' }, K.wiederFolge(ART[b.art])), verlaufEl(b)], speichernText: K.wieder,
    speichern: async () => {
      try { await sende(`${pfad(id)}/ruecknahme`, { verlauf: letzte.id, trotzdem }); } catch (e) { if (nachfrage(e)) return false; throw e; }
      return { text: K.wiederFertig, rueck: ausserKraft(id) };
    } });
  // Steht dieselbe Zahlung schon da, zuerst fragen; der Fuß weicht, damit nur die Antworten zu sehen sind
  function nachfrage(e) {
    if (e.status !== 409 || !K.hinweis[e.grund]) return false;
    const fuss = f.form.querySelector('.fuss'), weiter = ja => { trotzdem = ja; ersetze(f.band); fuss.hidden = false; if (ja) f.form.requestSubmit(); else f.knopfS.focus(); };
    ersetze(f.band, vorhanden(e.daten.fehler, b, b.konto_name, b.waehrung, () => weiter(true), () => weiter(false), 'wieder'));
    fuss.hidden = true; f.band.querySelector('.knopf').focus();
    return true;
  }
}
