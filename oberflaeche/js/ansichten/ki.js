// Einstellungen › MCP (KI-Zugang): erlauben, Zugangsschlüssel, Programme verbinden, Angaben, die nie hinausgehen, und was KI-Programme geändert haben
// (Routen in api_formate.md 19). Der Klartext eines neuen Schlüssels steht nur im Speicher dieser Ansicht, bis man fertig ist oder sie verlässt.
import { el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { datum, zeitpunkt } from '../format.js';
import { adresse, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { abschnitt, aufklapper, hinweis, knopf, leereAnsicht, mehrKnopf } from '../ui/bausteine.js';
import { erkl, erklAn } from '../ui/erklaerung.js';
import { auswahl, fehlerAmKnopf, ladeFehler, option, optionen, textFeld } from '../ui/felder.js';
import { leerPruefen } from '../ui/maske.js';
import { toast } from '../ui/meldung.js';
import { schmal } from '../ui/breite.js';
import { schalter } from '../ui/schalter.js';
import { sendeKnopf } from '../ui/senden.js';
import { formDialog, rueckfrage } from './aktionen.js';
import { frage } from './fragen.js';
import { frisch, pwFeld, pwNoetig } from './konto.js';
import { satz } from './kurse_tag.js';

let NEU = null;   // {klartext, s, url}: übersteht jedes Neuzeichnen (Rückkehr ins Fenster, Darstellung), denn holen lässt er sich nicht noch einmal
export function schluesselVergessen() { NEU = null; }
addEventListener('hashchange', schluesselVergessen);
const TAGE = [30, 90, 180, 365, 730];

const tag = z => zeitpunkt(z).slice(0, 10);
const kopfzeile = spalten => el('thead', null, el('tr', null, spalten.map(([name, klasse]) => el('th', { scope: 'col', class: klasse || null }, name))));

export const einstellungenTeil = box => laden(box).catch(e => ersetze(box, e.status === 404 || e.status === 400 ? abschnitt('h-leer', T.konto.keinKontoTitel, null, satz(T.ki.keinKonto)) : ladeFehler(T.laden.ki, e, () => einstellungenTeil(box))));
async function laden(box) {
  const [d, k] = await Promise.all([api('/api/ki'), api('/api/konto')]);
  const neu = el('div', { hidden: true }), schluessel = el('div', { class: 'k-rand' }), verlauf = el('div', { class: 'k-rand' });
  const zeichne = () => ersetze(schluessel, schluesselListe(d, k.konto.lokal, () => api('/api/ki').then(stand).catch(fehlerAmKnopf)));
  const stand = s => { d.erlaubt = s.erlaubt; d.schluessel = s.schluessel; zeichne(); };
  ersetze(box,
    neu,
    abschnitt('h-ki', T.seiten.ki, T.ki.was,
      satz(T.ki.anbieter, 'einwilligung', { id: 'kiAnbieter' }),
      d.https ? null : hinweis('', 'of', T.konto.hinweisTitel, [erkl(T.ki.ohneHttps[0], T.ki.ohneHttpsErkl), T.ki.ohneHttps[1]], null, { id: 'kiOhneHttps', 'data-satz': 'warnung' }),
      schalter('erlaubt', T.ki.schalter, d.erlaubt, { id: 'kiErlaubt', 'data-schreibt': '' }, async an => { stand(await sende('/api/ki', { erlaubt: an }, 'PUT')); return an ? T.ki.erlaubt : T.ki.abgeschaltet; })),
    abschnitt('h-ki-schl', T.ki.schluesselTitel, T.ki.schluesselUnter, schluessel),
    abschnitt('h-ki-prog', T.ki.programme, T.ki.programmeText, el('div', { id: 'kiProgramme' }, programme(d))),
    abschnitt('h-ki-geheim', T.ki.geheimTitel, T.ki.geheimText, geheim(d)),
    abschnitt('h-ki-verl', T.ki.verlaufTitel, T.ki.verlaufUnter, verlauf));
  neuerSchluessel(neu, zeichne);
  zeichne();
  verlaufLaden(verlauf, 0);
}

// --- Schlüssel ---
// Gültige als Tabelle, frühere (widerrufen, abgelaufen) zugeklappt darunter
function schluesselListe(d, mitPasswort, danach) {
  const S = T.ki.sp, gueltig = d.schluessel.filter(s => s.gueltig), frueher = d.schluessel.filter(s => !s.gueltig);
  return [gueltig.length ? el('table', { class: 't schmal es-ki-t', id: 'kiSchluessel', 'aria-labelledby': 'h-ki-schl' },
    kopfzeile([[S.schluessel], [S.darf, 'nb'], [erkl(S.betraege, T.ki.betraegeSichtschutz)], [S.bis, 'nb'], [el('span', { class: 'vh' }, S.aktion)]]), el('tbody', null, gueltig.map(s => zeile(s, mitPasswort, danach)))) : leereAnsicht('klein', { satz: T.ki.keineSchluessel }),
  frueher.length ? aufklapper('frueher', T.ki.frueher(frueher.length), el('ul', { class: 'bn-liste' }, frueher.map(s => el('li', null, el('span', { class: 'bn-text' }, el('b', null, s.name), ' ', s.anfang + '…',
    el('span', { class: 'es-zusatz' }, [s.widerrufen ? T.ki.widerrufenAm(tag(s.widerrufen)) : T.ki.abgelaufenAm(tag(s.bis)), benutzt(s), aufrufe(s)].filter(Boolean).join(', ')))))), { id: 'kiFrueher' }) : null,
  el('div', { class: 'knopfreihe' }, knopf(T.ki.anlegen, { id: 'kiAnlegen', 'data-schreibt': '', disabled: !d.erlaubt, 'aria-describedby': d.erlaubt ? null : 'kiWarumNicht', onclick: () => anlegenDialog(d, mitPasswort) }, NEU ? '' : 'haupt')),
  d.erlaubt ? null : satz(T.ki.erstErlauben, null, { id: 'kiWarumNicht' })];
}
const benutzt = s => s.zuletzt ? T.ki.zuletzt(zeitpunkt(s.zuletzt)) : T.ki.nieBenutzt;
function aufrufe(s) {
  const n = s.nutzung.reduce((a, z) => [a[0] + z.aufrufe, a[1] + z.abgelehnt], [0, 0]);
  return n[0] ? T.ki.aufrufe(n[0], n[1]) : null;
}
function zeile(s, mitPasswort, danach) {
  const rueckweg = () => s.ohne_rueckweg ? erkl(T.ki.ohneRueckweg, T.ki.ohneRueckwegErkl) : null;
  return el('tr', null, el('th', { scope: 'row' }, s.name, el('span', { class: 'sub num' }, s.anfang + '…'),
      // am Handy stehen die übrigen Spalten hier
      el('span', { class: 'sub nur-schmal' }, T.ki.recht[s.recht], s.ohne_rueckweg ? [', ', rueckweg()] : null), el('span', { class: 'sub nur-schmal' }, T.ki.bis(tag(s.bis))), el('span', { class: 'sub nur-schmal' }, benutzt(s))),
    el('td', { class: 'nb' }, T.ki.recht[s.recht], s.ohne_rueckweg ? el('span', { class: 'sub' }, rueckweg()) : null),
    el('td', null, erkl((schmal() ? T.ki.betraegeHandy : T.ki.betraege)[s.betraege], T.ki.betraegeErkl[s.betraege]), stufeKnopf(s, mitPasswort, danach)),
    el('td', { class: 'nb' }, tag(s.bis), el('span', { class: 'sub' }, benutzt(s)), el('span', { class: 'sub' }, aufrufe(s))),
    el('td', null, knopf(T.ki.widerrufen, { class: 'knopf leise mini', 'aria-label': T.ki.zu(T.ki.widerrufen, s.name), 'data-schreibt': '', onclick: () => widerrufenDialog(s, danach) })));
}
// Verbergen gilt sofort, Zeigen erst nach Rückfrage
function stufeKnopf(s, mitPasswort, danach) {
  const props = t => ({ class: 'knopf leise mini', 'aria-label': T.ki.zu(t, s.name), 'data-schreibt': '' });
  if (s.betraege !== 'sichtbar') return knopf(T.ki.zeigen, { ...props(T.ki.zeigen), onclick: () => zeigenDialog(s, mitPasswort, danach) });
  return sendeKnopf(T.ki.verbergen, T.wartet.speichern, async () => { await sende('/api/ki/schluessel/' + s.id, { betraege: 'verborgen' }, 'PUT'); return { text: T.ki.jetztVerborgen, danach }; }, props(T.ki.verbergen));
}
function zeigenDialog(s, mitPasswort, danach) {
  const d = rueckfrage({ frage: T.ki.zeigenTitel, gegenstand: s.name, folge: T.ki.zeigenText, zurueck: T.ki.zeigenZurueck, mehr: mitPasswort ? pwFeld('passwort', T.konto.pwBestaetigen, 'current-password') : null, tat: T.ki.zeigen, ...(mitPasswort ? pwNoetig : {}),
    tun: async fd => {
      try { await sende('/api/ki/schluessel/' + s.id, { betraege: 'sichtbar', ...(mitPasswort ? { passwort: fd.get('passwort') } : {}) }, 'PUT'); } catch (e) { throw frisch(e, d, mitPasswort && 'passwort', 'einstellungen', 'mcp'); }
      danach(); return T.ki.jetztSichtbar;
    } });
}
function widerrufenDialog(s, danach) {
  rueckfrage({ frage: T.ki.widerrufenTitel, gegenstand: s.name, folge: T.ki.widerrufenText, zurueck: T.ki.widerrufenZurueck, tat: T.ki.widerrufenKnopf, wartet: T.wartet.widerrufen,
    tun: async () => { await sende('/api/ki/schluessel/' + s.id, undefined, 'DELETE'); danach(); return T.ki.widerrufenFertig; } });
}
function anlegenDialog(stand, mitPasswort) {
  // Unter jedem Recht steht in einem Satz, was daraus folgt; Beispiele und Grenzen stehen in der Erklärung am Wort und in der Hilfe
  const darf = wert => wert === 'alles' ? [T.ki.darf.alles[0], erkl(T.ki.darf.alles[1], T.ki.ohneRueckwegErkl), T.ki.darf.alles[2]] : T.ki.darf[wert];
  const recht = ([wert, name]) => option(el('input', { type: 'radio', name: 'recht', value: wert, checked: wert === 'lesen' }), name, darf(wert), wert === 'lesen');
  const d = formDialog({ titel: T.ki.anlegen, speichernText: T.ki.anlegen, wartet: T.wartet.anlegen, pruefen: fd => [...leerPruefen(fd, 'name', T.feldPflicht.name), ...(mitPasswort ? pwNoetig.pruefen(fd) : [])], inhalt: [
    textFeld('name', T.ki.name, { autocomplete: 'off', maxlength: '60', required: true, placeholder: T.ki.namePlatz }),
    optionen(T.ki.rechtLabel, Object.entries(T.ki.rechtWahl).map(recht)),
    el('label', { class: 'schalter' }, erklAn(el('input', { type: 'checkbox', name: 'verborgen', checked: true }), T.ki.betraegeHilfe), erkl(T.ki.verborgenWahl, T.ki.betraegeHilfe)),
    auswahl('tage', T.ki.tageLabel, TAGE.filter(t => t <= stand.tage_max).map(t => [String(t), T.ki.tage[t]]), String(stand.tage_vorgabe)),
    mitPasswort ? pwFeld('passwort', T.konto.pwBestaetigen, 'current-password') : null],
  speichern: async fd => {
    const wahl = fd.get('recht'), daten = { name: String(fd.get('name') || '').trim(), recht: wahl === 'lesen' ? 'lesen' : 'schreiben', ohne_rueckweg: wahl === 'alles', betraege: fd.has('verborgen') ? 'verborgen' : 'sichtbar', tage: Number(fd.get('tage')),
      ...(mitPasswort ? { passwort: fd.get('passwort') } : {}) };
    let r;
    try { r = await sende('/api/ki/schluessel', daten); } catch (e) { throw frisch(e, d, mitPasswort && 'passwort', 'einstellungen', 'mcp'); }
    NEU = { klartext: r.klartext, s: r.schluessel, url: stand.adresse, blick: true };
    return T.ki.angelegtFertig;
  } });
}
// Zum Kopieren: der Text steht im Feld, damit er sich auch ohne Zwischenablage (Seite ohne https) markieren lässt
function kopierFeld(id, label, text, tat, erklaerung) {
  const feld = el('input', { class: 'feld', id, readonly: true, wert: text, autocomplete: 'off', spellcheck: 'false', onfocus: e => e.target.select() });
  return el('div', { class: 'es-ki-kopie' }, el('label', { for: id }, erklaerung ? erkl(label, erklaerung) : label), feld, knopf(tat, { onclick: async () => {
    try { await navigator.clipboard.writeText(text); toast(T.ki.kopiert); } catch (e) { feld.focus(); feld.select(); toast(T.ki.vonHandKopieren); } } }));
}
function neuerSchluessel(box, danach) {
  if (!NEU) return;
  const { klartext, s, url, blick } = NEU;
  const teil = abschnitt('h-ki-neu', T.ki.neuTitel(s.name), T.ki.neuText, satz(T.ki.neuEinmal, 'folge'), kopierFeld('kiKlartext', T.ki.klartext, klartext, T.ki.klartextKopieren), kopierFeld('kiBefehl', T.ki.befehl, T.ki.befehlZeile(url, klartext), T.ki.befehlKopieren, T.ki.befehlHilfe),
    el('div', { class: 'knopfreihe' }, knopf(T.ki.fertig, { onclick: () => { NEU = null; box.hidden = true; ersetze(box); danach(); document.getElementById('kiAnlegen').focus(); } }, 'haupt')));
  teil.id = 'kiNeu'; teil.tabIndex = -1;
  box.hidden = false;
  ersetze(box, teil);
  if (blick) { NEU.blick = false; teil.scrollIntoView({ block: 'center' }); teil.focus({ preventScroll: true }); }
}

// --- Programme verbinden ---
function programme(d) {
  const schritte = l => el('ol', { class: 'es-ki-punkte' }, l.map(s => el('li', null, s)));
  const auf = (titel, ...kinder) => aufklapper(titel, titel, kinder);
  return [auf(T.ki.code.titel, schritte(T.ki.code.schritte), kopierFeld('kiVorlage', T.ki.vorlage, T.ki.befehlZeile(d.adresse, T.ki.platzhalter), T.ki.vorlageKopieren)),
    auf(T.ki.desktop.titel, el('div', { class: 'knopfreihe' }, el('a', { class: 'knopf', href: '/api/ki/lotwise.mcpb', download: '' }, T.ki.desktop.laden)), schritte(T.ki.desktop.schritte), satz(T.ki.desktop.anleitungen),
      el('ul', { class: 'es-ki-punkte es-ki-laden' }, d.anleitungen.map(a => el('li', null, el('a', { href: `/api/ki/anleitungen/${encodeURIComponent(a.name)}.zip`, download: '' }, a.titel))))),
    auf(T.ki.andere.titel, schritte(T.ki.andere.schritte), kopierFeld('kiAdresse', T.ki.adresse, d.adresse, T.ki.adresseKopieren)),
    auf(T.ki.netz.titel, schritte(T.ki.netz.schritte))];
}

// --- Angaben, die nie hinausgehen ---
function geheim(d) {
  const feld = el('textarea', { class: 'feld', id: 'kiGeheim', rows: '4', spellcheck: 'false', wert: d.geheim.join('\n'), onfocus: e => e.target.scrollIntoView({ block: 'nearest' }) });   // am Handy sonst unter der Leiste: der Browser rollt nur bis zur Schreibmarke
  return [el('label', { for: 'kiGeheim' }, T.ki.geheimLabel), feld,
    el('div', { class: 'knopfreihe' }, sendeKnopf(T.ki.geheimSpeichern, T.wartet.speichern, async () => {
      const r = await sende('/api/ki', { geheim: feld.value.split('\n') }, 'PUT');
      feld.value = r.geheim.join('\n'); delete feld.dataset.geaendert;
      return T.ki.geheimFertig; }))];
}

// --- Verlauf ---
async function verlaufLaden(box, ab, zeilen) {
  try {
    const r = await api('/api/ki/protokoll?ab=' + ab), S = T.ki.sp;
    if (!r.gesamt) { ersetze(box, leereAnsicht('klein', { satz: T.ki.verlaufLeer })); return; }
    const l = zeilen || el('tbody');
    // Fragen heißen wie in ihrer Liste, nicht nach ihrer Nummer
    const fragen = r.vorgaenge.some(v => v.ziele.some(z => z.art === 'frage' && !z.weg)) ? new Map((await api('/api/pruefliste?status=alle')).pruefpunkte.map(p => [p.id, frage(p).titel])) : new Map();
    const neue = r.vorgaenge.map(v => vorgang(v, fragen));
    l.append(...neue);
    if (!zeilen) box.replaceChildren(el('table', { class: 't schmal', id: 'kiVerlauf', 'aria-labelledby': 'h-ki-verl' }, kopfzeile([[S.was], [S.programm, 'nb'], [S.wann]]), l), el('div', { class: 'knopfreihe' }));
    box.lastElementChild.hidden = r.weiter == null;
    ersetze(box.lastElementChild, r.weiter == null ? null : mehrKnopf(false, T.zeigen.aeltere(r.gesamt - r.weiter), () => verlaufLaden(box, r.weiter, l)));
    if (zeilen && neue.length) { neue[0].tabIndex = -1; neue[0].focus(); }   // weiter bei der ersten neuen Zeile
  } catch (e) { if (zeilen) fehlerAmKnopf(e); else ersetze(box, ladeFehler(T.laden.verlauf, e, () => verlaufLaden(box, 0))); }
}
function vorgang(v, fragen) {
  const umfang = Object.entries(v.umfang).filter(([k]) => T.ki.umfang[k]).map(([k, n]) => T.ki.umfang[k](n));
  const links = v.ziele.map(z => zielLink(z, fragen)).filter(Boolean);
  return el('tr', null, el('th', { scope: 'row' }, umfang.join(', ') || T.ki.ohneUmfang, el('span', { class: 'sub nur-schmal' }, v.zugang), links.length ? el('span', { class: 'sub es-ki-ziele' }, links) : null),
    el('td', { class: 'nb' }, v.zugang), el('td', null, zeitpunkt(v.zeit)));
}
function zielLink(z, fragen) {
  if (z.weg) return el('span', null, T.ki.geloescht[z.art] || T.ki.geloescht.sonst);
  if (z.art === 'buchung') {        // in Worten; ihre Nummer steht sonst nirgends
    const was = T.ki.ziel.buchung(T.art[z.was] || z.was, z.name, datum(z.datum));
    return z.isin ? el('a', { href: z.kauf ? adresse('kaeufe', '', { k: String(z.id), sel: '', p: '', t: 'pruefen' }) : seitenLink('papier', z.isin) }, was) : el('span', null, was);
  }
  if (z.art === 'papier') return el('a', { href: seitenLink('papier', z.isin) }, T.ki.ziel.papier(z.isin));
  if (z.art === 'frage') return el('a', { href: adresse('belege', '', z.offen ? { t: 'pruefen', p: String(z.id), k: '' } : { t: 'erledigt', p: '', k: '' }) }, fragen.get(z.id) || T.ki.ziel.frage(z.id));
  if (z.art === 'dokument') return el('a', { href: adresse('belege', '', { t: 'alle', p: '', k: '' }) }, z.dateiname || T.ki.ziel.dokument(z.id));
  if (z.art === 'kontobuchung') return el('a', { href: adresse('umsaetze', '', { k: '', uf: 'a=konten' }) }, T.ki.ziel.kontobuchung);
  return el('a', { href: seitenLink('einstellungen', 'daten') }, T.ki.ziel.stapel(z.id));
}
