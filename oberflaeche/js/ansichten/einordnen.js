// Einordnung der Umsätze (Fenster zur Seite „Bankkonto“): Art und Notiz einer Zeile, Vorschläge eines Bankkontos gesammelt bestätigen
// (vorher steht da, wie viele Zeilen es betrifft; danach zurücknehmbar), Regeln „Text enthält …“ mit Trefferzahl vor dem Anlegen,
// und die Tafel „Abgleich mit den Buchungen“ (nur Anzeige). „Beträge verbergen“: Regelmuster, Notizen und Gründe gelten als Text;
// Eingabefelder dafür sind nur lesbar, solange man darin schreibt (Klasse ums-geheim).
import { $, el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { VERBORGEN, datum, zeitpunkt } from '../format.js';
import { papier } from '../daten.js';
import { adresse, seitenLink } from '../zustand.js';
import { kaufLink } from '../ui/rahmen.js';
import { T } from '../texte.js';
import { erkl, erklAn } from '../ui/erklaerung.js';
import { mit } from '../laden.js';
import { haken, knopf, laedtText, leereAnsicht, marke } from '../ui/bausteine.js';
import { alleHaken, auswahlStand, einleitung, sammelFenster } from '../ui/sammel.js';
import { fehlerAmKnopf, auswahl, fehlerBand, ladeFehler, textFeld } from '../ui/felder.js';
import { sendeKnopf } from '../ui/senden.js';
import { beanstanden, fuss, oeffnen, vomServer, warten, zusammenfassung } from '../ui/maske.js';
import { felderText, fehlerText, toast } from '../ui/meldung.js';
import { formDialog, neuLaden, rueckfrage } from './aktionen.js';
import { geldEl, kontoText, langText, mitPartei, mitUmbruch, textSichtbar, trancheVon, vorgangText } from './umsaetze.js';

const ARTEN = Object.entries(T.umsaetze.art);
const artName = a => T.umsaetze.art[a] || a;
// Was weder Bank noch Buchung erklären, ist nicht „aus dem Kontoauszug“ eingeordnet, sondern gar nicht
const quelleVon = b => b.art === 'sonstiges' && b.art_quelle === 'bank' ? 'offen' : b.art_quelle;
const geheim = () => VERBORGEN.an ? ' ums-geheim' : '';
const geheimText = t => VERBORGEN.an ? T.umsaetze.textVerborgen : t;
const aendern = (id, daten) => sende(`/api/bewegungen/${id}`, daten, 'PUT');
const bestaetigen = daten => sende('/api/bewegungen/bestaetigen', daten);

// Nach dem Neuladen baut die Seite die Liste neu: der Fokus geht wieder auf die Zeile, an der man war
let fokusZeile = null;
export const fokusAuf = id => { fokusZeile = id; };
export function fokusWieder(inhalt) {
  const id = fokusZeile; fokusZeile = null;
  const n = id != null && !document.querySelector('dialog[open]') && inhalt.querySelector(`[data-id="${id}"] .ums-art`);
  if (n) n.focus();
}

// Fehler beim gesammelten Bestätigen: es gilt alles oder nichts; blieb nur die Antwort aus, ist offen, welches von beiden
const sammelFehler = e => e.unklar ? T.einordnen.allesOderNichts : T.einordnen.nichtsGespeichert + ' ' + fehlerText(e);

// Rücknahme: Bestätigungen und von Hand geänderte Arten derselben Aktion
async function zurueck(ids, vonHand = []) {
  try {
    await bestaetigen({ ids, von_hand: vonHand, zuruecknehmen: true });
    toast(T.akt.zurueckgenommen);
  } catch (e) { fehlerAmKnopf(e); }
  await neuLaden();
}

// Art und Notiz wieder wie vorher: von Hand gewählt, bestätigt oder wieder von selbst eingeordnet
async function wiederWie(b, daten) {
  try {
    fokusZeile = b.id;
    await aendern(b.id, { ...('art' in daten ? { art: b.art_quelle === 'hand' ? b.art : null } : {}), ...('notiz' in daten ? { notiz: b.notiz || null } : {}) });
    if ('art' in daten && b.art_quelle === 'bestaetigt') await bestaetigen({ ids: [b.id], arten: { [b.id]: b.art } });
    toast(T.akt.zurueckgenommen);
  } catch (e) { fehlerAmKnopf(e); }
  await neuLaden();
}

// --- eine Zeile ---
// Ein Vorschlag steht im Marker, mit „Stimmt“ und „Ändern“; sonst ist die Art selbst der Knopf
export function artKnopf(b) {
  if (b.von_hand) return kontobuchungKnopf(b, T.einordnen.aendern, ' ums-art');
  const vorschlag = b.art_quelle === 'vorschlag', E = T.einordnen, name = artName(b.art), quelle = E.quelle[quelleVon(b)], aria = E.artAria(name, quelle, datum(b.buchungstag));
  const oeffner = erklAn(el('button', { type: 'button', 'data-schreibt': '', class: 'ums-art' + (vorschlag ? ' knopf leise klein' : ''), 'aria-label': vorschlag ? `${E.aendern}: ${aria}` : aria, onclick: () => artDialog(b) }, vorschlag ? E.aendern : marke('ne', name)), quelle);
  return el('span', { class: 'ums-artzelle' }, vorschlag ? [el('mark', null, E.vermutlich(name)),
    sendeKnopf(E.stimmt, T.wartet.bestaetigen, async () => {
      const r = await bestaetigen({ ids: [b.id], arten: { [b.id]: b.art } });
      fokusZeile = b.id;
      return r.bestaetigt.length ? { text: E.bestaetigt(1), rueck: () => { fokusZeile = b.id; return zurueck([b.id]); }, danach: neuLaden } : { text: E.geaendert(1), danach: neuLaden };
    }, { 'aria-label': E.stimmtAria(name, datum(b.buchungstag)) }, 'leise klein')] : null, oeffner, b.bestaetigt_als ? el('span', { class: 'sub' }, E.frueher(artName(b.bestaetigt_als))) : null);
}

// Zeile, die von Hand eingetragen ist oder eine solche Buchung bestätigt: öffnet die Buchung mit ihrem Verlauf
export const kontobuchungKnopf = (b, text, klasse = '') => el('button', { type: 'button', 'data-schreibt': '', class: 'knopf leise klein' + klasse, 'aria-label': `${text}: ${T.umsaetze.art[b.art]}, ${datum(b.buchungstag)}`,
  onclick: () => { fokusAuf(b.id); return mit('kontobuchung', m => m.kontobuchungOeffnen(b.kontobuchung)); } }, text);

function artDialog(b) {
  const gesperrt = b.art_quelle === 'buchung', vorschlag = b.art_quelle === 'vorschlag', vomNutzer = ['hand', 'bestaetigt'].includes(b.art_quelle);
  const wahl = auswahl('art', T.umsaetze.artWahl, [...(vomNutzer ? [['', T.einordnen.automatisch]] : []), ...ARTEN], b.art, { disabled: gesperrt, 'aria-describedby': 'umsArtHilfe' });
  const notiz = el('textarea', { class: 'feld' + geheim(), name: 'notiz', rows: '2', maxlength: '1000' });
  notiz.value = b.notiz || '';
  const verlauf = el('div', { id: 'umsVerlauf' });
  formDialog({
    titel: T.einordnen.titel, unter: [datum(b.buchungstag), ', ', vorgangText(b), ', ', geldEl(b.betrag, b.waehrung)],
    inhalt: [wahl, el('p', { class: 'hilfe', id: 'umsArtHilfe' }, [gesperrt ? T.einordnen.gesperrt : vorschlag ? T.einordnen.herkunft.vorschlag(artName(b.art)) : T.einordnen.herkunft[quelleVon(b)], b.bestaetigt_als ? ' ' + T.einordnen.frueher(artName(b.bestaetigt_als)) : null]),
      el('label', null, el('span', null, T.einordnen.notiz), notiz),
      gesperrt ? null : textFeld('grund', T.akt.grund, { maxlength: '200', class: 'feld' + geheim(), autocomplete: 'off' })], danach: verlauf,
    speichernText: T.einordnen.speichern,
    speichern: async fd => {
      const daten = {}, art = fd.get('art');                    // gesperrt: nicht im Formular
      if (art != null && art !== b.art) { daten.art = art || null; if (fd.get('grund')) daten.grund = fd.get('grund'); }
      if (notiz.value.trim() !== (b.notiz || '')) daten.notiz = notiz.value.trim() || null;
      if (Object.keys(daten).length) await aendern(b.id, daten);
      const stimmt = vorschlag && art === b.art;               // wer eine vermutete Art so speichert, bestätigt sie
      if (stimmt) await bestaetigen({ ids: [b.id], arten: { [b.id]: b.art } });
      fokusZeile = b.id;
      return stimmt ? { text: T.einordnen.bestaetigt(1), rueck: async () => { if ('notiz' in daten) await aendern(b.id, { notiz: b.notiz || null }); fokusZeile = b.id; return zurueck([b.id]); } }
        : Object.keys(daten).length ? { text: T.einordnen.gespeichert, rueck: () => wiederWie(b, daten) } : '';
    },
  });
  const verlaufLaden = () => api(`/api/bewegungen/${b.id}/verlauf`).then(({ verlauf: v }) => {
    if (v.length) ersetze(verlauf, el('b', { class: 'klein' }, T.einordnen.verlauf), el('ul', { class: 'klein' }, v.map(x => el('li', null,
      T.einordnen.verlaufZeile(zeitpunkt(x.erstellt), artName(x.art_alt), artName(x.art_neu), T.einordnen.quelle[x.quelle_neu]), x.grund ? ', ' + geheimText(x.grund) : ''))));
  }).catch(e => ersetze(verlauf, ladeFehler(T.laden.verlauf, e, verlaufLaden)));
  verlaufLaden();
}

// --- Vorschläge gesammelt ---
// Eigene Hülle, weil diese Fenster nach dem Speichern offen bleiben oder ihren Knopf selbst zählen lassen; Öffnen, Zusammenfassung,
// Satz am Feld und Fuß kommen aus ui/maske.js wie bei jedem Eingabefenster
function fenster(titel, inhalt, tat) {
  const dlg = $('formular'), summe = zusammenfassung(), ab = knopf(T.akt.abbrechen, { onclick: () => dlg.close('ab') }, 'leise');
  const form = el('form', { method: 'dialog', novalidate: true, onsubmit: e => e.preventDefault() }, el('h2', { id: 'h-formular' }, titel), inhalt, fuss(summe, ab, tat));
  oeffnen(dlg, { klasse: 'maske fester-fuss breit', titelId: 'h-formular', inhalt: form });
  return { dlg, form, summe };
}

async function vorschlaegeDialog(k) {
  const status = laedtText(null, true), liste = el('ul', { class: 'ums-vor' }), band = el('div');
  const haupt = knopf(T.einordnen.knopf(0), { id: 'vorBestaetigen', 'data-schreibt': '', disabled: true, hidden: true }, 'haupt');
  const alle = alleHaken(() => zeilen.map(z => z.an), an => { for (const z of zeilen) z.an.checked = an; zaehle(); }), zahl = el('span', { class: 'sammel-zahl' });
  let zeilen = [];
  const { dlg } = sammelFenster({ titel: T.einordnen.sammelTitel, text: kontoText(k), inhalt: [einleitung([T.einordnen.sammelText[0], erkl(T.einordnen.sammelText[1], T.einordnen.sammelErkl), T.einordnen.sammelText[2]]), status, alle.knoten, liste, band], zahl,
    knoepfe: [knopf(T.akt.abbrechen, { onclick: () => dlg.close('ab') }, 'leise'), haupt] });
  let d;
  try { d = await api('/api/bewegungen/vorschlaege?konto=' + encodeURIComponent(k.id)); }
  catch (e) { ersetze(status); ersetze(band, ladeFehler(T.laden.bewegungen, e, () => { dlg.close('wechsel'); vorschlaegeDialog(k); })); return; }
  zeilen = d.bewegungen.map(b => ({ b, an: el('input', { type: 'checkbox', checked: true, id: 'vor-' + b.id, 'aria-label': T.einordnen.waehle(vorgangText(b), datum(b.buchungstag)) }),
    art: el('select', { class: 'feld', 'aria-label': T.einordnen.artVon(vorgangText(b), datum(b.buchungstag)) }, ARTEN.map(([a, t]) => el('option', { value: a, selected: a === b.art }, t))) }));
  const gewaehlt = () => zeilen.filter(z => z.an.checked);
  const zaehle = () => {
    const n = gewaehlt().length;
    haupt.textContent = T.einordnen.knopf(n); haupt.hidden = !zeilen.length;
    auswahlStand(zahl, haupt, n); alle.stand();
  };
  ersetze(liste, zeilen.map(z => {
    z.an.onchange = zaehle;
    const b = z.b, text = b.text !== b.vorgang ? b.text : null, offen = textSichtbar(b);
    return el('li', { 'data-id': String(b.id) }, z.an, el('div', { class: 'ums-vor-text' }, el('label', { for: z.an.id }, el('b', null, mitUmbruch(vorgangText(b))), ' ', geldEl(b.betrag, b.waehrung),
      el('span', { class: 'sub' }, datum(b.buchungstag), offen ? b.gegenpartei && !mitPartei(b) ? ', ' + b.gegenpartei : '' : b.gegenpartei || text ? ', ' + T.umsaetze.textVerborgen : '')),
      offen && text ? langText(text) : null,
      b.bestaetigt_als ? el('span', { class: 'sub' }, T.einordnen.frueher(artName(b.bestaetigt_als))) : null), z.art);
  }));
  ersetze(status, T.einordnen.bereit(d.anzahl, Object.entries(d.arten).map(([a, n]) => `${artName(a)}: ${n.toLocaleString('de-DE')}`).join(', ')),
    d.weiter ? ' ' + T.einordnen.teil(zeilen.length) : null);
  zaehle();
  haupt.onclick = async () => {
    const wahl = gewaehlt(), gleich = wahl.filter(z => z.art.value === z.b.art), anders = wahl.filter(z => z.art.value !== z.b.art);
    if (haupt.getAttribute('aria-disabled')) return;
    let r;
    const wieder = warten(haupt, T.wartet.bestaetigen); ersetze(band);
    // ein Vorgang, der ganz gilt oder gar nicht; nach einem Fehler bleibt die Auswahl stehen, derselbe Knopf setzt gefahrlos fort
    try {
      r = await bestaetigen({ ids: gleich.map(z => z.b.id), arten: Object.fromEntries(gleich.map(z => [z.b.id, z.b.art])), neu: Object.fromEntries(anders.map(z => [z.b.id, z.art.value])) });
    } catch (e) { wieder(); ersetze(band, fehlerBand(sammelFehler(e))); band.scrollIntoView({ block: 'center' }); zaehle(); return; }
    const n = r.bestaetigt.length + r.von_hand.length;
    if (haupt.isConnected && dlg.open) dlg.close('ok');         // währenddessen geschlossen und etwas anderes geöffnet: das bleibt offen
    toast([n ? T.einordnen.bestaetigt(n) : null, r.geaendert.length ? T.einordnen.geaendert(r.geaendert.length) : null].filter(Boolean).join(' ') || T.einordnen.schonBestaetigt,
      n ? () => zurueck(r.bestaetigt, r.von_hand) : null);
    await neuLaden();
  };
}

function zuruecknehmenDialog(k) {
  rueckfrage({
    frage: T.einordnen.zurueckTitel(k.bestaetigt), gegenstand: T.einordnen.zurueckGegenstand(kontoText(k), k.bestaetigt), folge: T.einordnen.zurueckFolge(k.bestaetigt), zurueck: T.einordnen.zurueckZurueck, bleibt: T.einordnen.zurueckBleibt,
    wartet: T.wartet.zuruecknehmen,
    tun: async () => {
      let n = 0;
      for (;;) {                                               // je Aufruf höchstens 500, bis keine mehr da ist
        const r = await bestaetigen({ konto: k.id, zuruecknehmen: true });
        n += r.zurueckgenommen.length;
        if (!r.zurueckgenommen.length) return T.einordnen.zurueckFertig(n);
      }
    },
  });
}

// --- Regeln ---
async function regelnDialog(konten) {
  let geaendert = false, uhr, lauf = 0;
  const liste = el('div', { id: 'regelListe' }, laedtText()), band = el('div'), treffer = el('p', { class: 'hilfe', id: 'regelTreffer', role: 'status' }, T.einordnen.trefferLeer);
  const sichtbar = konten.filter(k => k.umfang === 'alle' && k.depot);        // auf Bankkonten ohne Depot wirkt keine Regel
  const muster = textFeld('muster', T.einordnen.muster, { maxlength: '100', class: 'feld' + geheim(), autocomplete: 'off' });
  const konto = auswahl('konto', T.umsaetze.kontoWahl, [['', T.einordnen.alleKonten], ...sichtbar.map(k => [k.id, kontoText(k)])], '');
  const richtung = auswahl('richtung', T.umsaetze.richtung, Object.entries(T.umsaetze.richtungen).map(([w, t]) => [w === 'alle' ? '' : w, t]), '');
  const art = auswahl('art', T.umsaetze.artWahl, ARTEN, 'einzahlung');
  const anlegen = knopf(T.einordnen.anlegen, { 'data-schreibt': '', 'aria-describedby': 'esFehlt' }, 'haupt');
  const { dlg, form, summe } = fenster(T.einordnen.regelnTitel, [einleitung([T.einordnen.regelnText[0], erkl(T.einordnen.regelnText[1], T.einordnen.regelnErkl), T.einordnen.regelnText[2]]), liste,
    el('div', { class: 'felder-box' }, muster, el('div', { class: 'zwei' }, konto, richtung), art), treffer, band], anlegen);
  dlg.onclose = () => { dlg.onclose = null; lauf++; clearTimeout(uhr); if (geaendert) neuLaden(); };
  const feld = l => l.querySelector('input,select');
  const daten = () => ({ muster: feld(muster).value.trim(), art: feld(art).value, konto: feld(konto).value || null, richtung: feld(richtung).value || null });
  const vorschau = () => {
    clearTimeout(uhr);
    const meiner = ++lauf;
    summe.zeige([]);
    if (daten().muster.length < 3) { ersetze(treffer, T.einordnen.trefferLeer); return; }
    uhr = setTimeout(async () => {
      try {
        const r = await sende('/api/kontoregeln?vorschau=1', daten());
        if (meiner !== lauf) return;                            // inzwischen anders getippt: die Zahl gehört nicht mehr dazu
        ersetze(treffer, T.einordnen.treffer(r.treffer));
      } catch (e) { if (meiner === lauf) ersetze(treffer, el('span', { class: 'fehlertext' }, fehlerText(e))); }
    }, 300);
  };
  for (const l of [muster, konto, richtung, art]) feld(l).addEventListener('input', vorschau);
  const zeigen = async () => {
    try {
      const { regeln } = await api('/api/kontoregeln');
      ersetze(liste, regeln.length ? el('ul', { class: 'ums-regeln' }, regeln.map(r => {
        const k = konten.find(x => x.id === r.konto), text = geheimText(r.muster);
        return el('li', null, el('span', null, T.einordnen.regel(text, artName(r.art)), el('span', { class: 'sub' },
          [k ? kontoText(k) : T.einordnen.alleKonten, r.richtung ? T.umsaetze.richtungen[r.richtung] : null, T.einordnen.regelTreffer(r.treffer)].filter(Boolean).join(', '))),
        sendeKnopf(T.einordnen.loeschen, T.wartet.loeschen, async () => {
          await api(`/api/kontoregeln/${r.id}`, { methode: 'DELETE' }); geaendert = true;
          return { text: T.einordnen.regelGeloescht, danach: async () => { await zeigen(); vorschau(); feld(muster).focus(); }, rueck: async () => {
            try { await sende('/api/kontoregeln', { muster: r.muster, art: r.art, konto: r.konto || null, richtung: r.richtung || null }); } catch (x) { fehlerAmKnopf(x); return; }
            if (dlg.open && liste.isConnected) { geaendert = true; await zeigen(); } else await neuLaden();
          } };
        }, { 'aria-label': T.einordnen.loeschenAria(text) }, 'leise klein'));
      })) : leereAnsicht('klein', { satz: T.einordnen.keineRegel }));
    } catch (e) { ersetze(liste, ladeFehler(T.laden.regeln, e, zeigen)); }
  };
  anlegen.onclick = async () => {
    if (anlegen.getAttribute('aria-disabled')) return;
    ersetze(band);
    if (daten().muster.length < 3) { beanstanden(form, [{ feld: 'muster', satz: T.einordnen.musterFehlt, falsch: !!daten().muster }], summe); return; }
    const wieder = warten(anlegen, T.wartet.anlegen);
    try {
      const r = await sende('/api/kontoregeln', daten());
      geaendert = true; feld(muster).value = '';
      for (const f of dlg.querySelectorAll('[data-getippt]')) delete f.dataset.getippt;      // gespeichert: beim Schließen ist nichts mehr zu verwerfen
      toast(T.einordnen.angelegt(r.treffer));
      await zeigen(); vorschau(); feld(muster).focus();
    } catch (e) {
      const { am, rest } = vomServer(form, e.felder);
      if (am.length) beanstanden(form, am, summe);
      if (!am.length || Object.keys(rest).length) { ersetze(band, fehlerBand(am.length ? felderText(rest) : fehlerText(e))); band.scrollIntoView({ block: 'center' }); }
    } finally { wieder(); }
  };
  form.addEventListener('submit', () => anlegen.click());
  await zeigen();
}

// Leiste der Seite: je gewähltem Bankkonto die offenen Vorschläge und die Bestätigungen, dazu die Regeln
export function einordnenLeiste(gew, konten, mitRegeln = false) {
  if (!mitRegeln && !gew.some(k => k.vorschlaege || k.bestaetigt)) return null;
  const mehrere = gew.filter(k => k.vorschlaege || k.bestaetigt).length > 1;
  const mitName = (text, k) => mehrere ? `${text} (${kontoText(k)})` : text;
  return el('div', { class: 'werkzeug ums-werkzeug', id: 'umsEinordnen', role: 'group', 'aria-label': T.einordnen.leiste },
    gew.filter(k => k.vorschlaege).map(k => knopf(mitName(T.einordnen.oeffnen(k.vorschlaege), k), { 'data-schreibt': '', 'data-k': 'vor-' + k.id, onclick: () => vorschlaegeDialog(k) })),      // data-k: gibt es keine Vorschläge mehr, geht der Fokus zur Rücknahme
    gew.filter(k => k.bestaetigt).map(k => knopf(mitName(T.einordnen.zurueck(k.bestaetigt), k), { 'data-schreibt': '', 'data-k': 'vor-' + k.id, onclick: () => zuruecknehmenDialog(k) }, 'leise')),
    mitRegeln ? knopf(T.einordnen.regeln, { onclick: () => regelnDialog(konten) }) : null);
}

// --- Abgleich mit den Buchungen ---
let abgleichOffen = false;                                      // bleibt beim Neubau der Seite, wie der Nutzer es gelassen hat
const buchungLink = b => {
  const t = trancheVon(b.buchung_id);
  return t ? kaufLink(t.id, t.isin) : b.isin ? seitenLink('papier', b.isin) : null;
};
function buchungEl(b) {
  const text = [T.art[b.art] || b.art, b.isin ? T.sicher.fuer(b.name || papier(b.isin).name) : null, T.sicher.am(datum(b.datum))].filter(Boolean).join(' '), ziel = buchungLink(b);
  return el('span', { class: 'ums-ab-buchung' }, ziel ? el('a', { href: ziel }, text) : text, ', ', geldEl(b.betrag, b.waehrung));
}
// Link zur Zeile: die Liste mit diesem Bankkonto und diesem Tag
const zeileLink = b => el('span', { class: 'ums-ab-zeile' }, el('a', { href: adresse('umsaetze', '', { k: '', uf: new URLSearchParams({ bk: b.bankkonto, von: b.buchungstag, bis: b.buchungstag }).toString() }) },
  `${datum(b.buchungstag)} ${vorgangText(b)}`), ', ', geldEl(b.betrag, b.waehrung));
const mitKomma = (liste, fn) => liste.map((x, i) => [i ? ', ' : '', fn(x)]);

function block(anzahl, titel, hilfe, punkte) {
  if (!anzahl) return null;
  return el('details', { class: 'auf gruppe', open: anzahl <= 10 ? true : null }, el('summary', null, haken('ca', T.einordnen.pruefen), ' ', titel(anzahl)),
    el('p', { class: 'muted klein' }, hilfe), el('ul', { class: 'klein' }, punkte.map(x => el('li', null, x))),
    anzahl > punkte.length ? el('p', { class: 'muted klein' }, T.einordnen.abErste(punkte.length)) : null);
}
function abgleichKonto(k, d) {
  const n = d.anzahl, E = T.einordnen;
  return [el('p', null, el('b', null, kontoText(k)), ', ', E.abMit(d.mit_zeile)),
    !n.ohne_zeile && !n.zeilen_ohne_buchung && !n.abweichungen ? el('p', null, haken('ok', E.abPasst), ' ', E.abPasst) : null,
    block(n.ohne_zeile, E.abOhneZeile, E.abOhneZeileHilfe, d.ohne_zeile.map(buchungEl)),
    block(n.zeilen_ohne_buchung, E.abOhneBuchung, E.abOhneBuchungHilfe, d.zeilen_ohne_buchung.map(zeileLink)),
    block(n.abweichungen, E.abAbweichung, E.abAbweichungHilfe, d.abweichungen.map(x => [E.abUnterschied, ' ', geldEl(x.differenz, k.waehrung), ': ',
      mitKomma(x.buchungen, buchungEl), ' – ', mitKomma(x.bewegungen, zeileLink)]))];
}
// Geladen wird erst beim Aufklappen, ein Bankkonto nach dem anderen
export function abgleichTafel(gew) {
  const konten = gew.filter(k => k.depot && k.zeilen);
  if (!konten.length) return null;
  const inhalt = el('div');
  const laden = async () => {
    if (inhalt.childNodes.length) return;
    const boxen = konten.map(k => el('div', { class: 'ums-ab-konto', 'data-konto': k.id }, laedtText(kontoText(k) + ': ')));
    inhalt.append(...boxen);
    const eines = async (k, box) => {
      try { ersetze(box, abgleichKonto(k, await api(`/api/bankkonten/${encodeURIComponent(k.id)}/abgleich`))); }
      catch (e) { ersetze(box, el('p', null, kontoText(k)), ladeFehler(T.laden.bank, e, () => eines(k, box))); }
    };
    for (const [i, k] of konten.entries()) await eines(k, boxen[i]);
  };
  const d = el('details', { class: 'auf abschnitt bk-vergleich', id: 'umsAbgleich' }, el('summary', null, el('h2', null, T.einordnen.abTitel)), el('p', { class: 'satz' }, erkl(T.einordnen.abText[0], T.einordnen.abErkl), T.einordnen.abText[1]), inhalt);
  d.addEventListener('toggle', () => { if (d.isConnected) { abgleichOffen = d.open; if (d.open) laden(); } });
  if (abgleichOffen) { d.open = true; laden(); }
  return d;
}
