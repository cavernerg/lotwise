// Einstellungen in acht Bereichen (#/einstellungen/<bereich>): Depots; Papiere & Kurse; Berechnung; Benachrichtigungen; Daten;
// MCP (KI-Zugang); Darstellung; Über Lotwise. Am Rechner Reiter links neben dem Bereich, am Handy erst die Liste, dann der Bereich als eigene Ansicht.
import { $, el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { D, E, EINST, STATUS, kennungText, ladeStatus, liste, papier, vergessen } from '../daten.js';
import { VERBORGEN, betrag, datum, eur, stk, zahlText, zeitpunkt } from '../format.js';
import { R, REITER, S, SPRUNG, STD, adresse, gehe, merke, seitenLink, umziehen } from '../zustand.js';
import { kopfZellen, sortWahl, sortiert } from '../ui/sortieren.js';
import { T } from '../texte.js';
import { abschnitt, hinweis, kachelFlaeche, knopf, laedtBaender, laedtText, leereAnsicht, marke, zeigeStelle } from '../ui/bausteine.js';
import { erkl, erklAn } from '../ui/erklaerung.js';
import { leiste, schildchen, suchChip, suchFeld } from '../ui/leiste.js';
import { wahlKnopf } from '../ui/ablage.js';
import { auswahl, fehlerBand, ladeFehler, option, optionen, textFeld, zahlFeld } from '../ui/felder.js';
import { schalter, sofort } from '../ui/schalter.js';
import { leerPruefen, sendet } from '../ui/maske.js';
import { wartendes } from '../ui/dialogschutz.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { formDialog, neuLaden, rueckfrage } from './aktionen.js';
import { kursText, menge } from './kaeufe.js';
import { gegenueber, klaerung } from './fragebild.js';
import { ergebnis } from './fragen.js';
import { nummerEl } from './zuordnung.js';
import { kopf, neueVersion } from '../ui/rahmen.js';
import { breiteTabellen, schmal } from '../ui/breite.js';
import { uploadErgebnis } from './belege.js';
import { kurseTagBestaetigen, satz } from './kurse_tag.js';
import { senden } from '../ui/senden.js';
import { THEMA, themaSetzen, versionAusblenden } from '../thema.js';
import { geladen, mit } from '../laden.js';

const FOLGEN = ['fifo', 'lifo', 'anteilig'];
const ANDERE = ['pp-depot.csv', 'pp-konto.csv', 'wealthfolio.csv', 'lotwise.csv'];
// Ist der KI-Zugang auf dem Server abgeschaltet (LOTWISE_KI=aus), gibt es seinen Bereich nicht
const bereiche = () => REITER.filter(x => x && (x !== 'mcp' || !STATUS || STATUS.ki !== false));

const laedt = (cls, was = laedtText) => el('div', { class: cls || null }, was());

// Bereich (Schlüssel wie in der Adresse, zustand.js REITER) → { teile, fertig?: worauf ein Sprung zu einem Abschnitt wartet }.
// Nur der gewählte wird gebaut und fragt den Server.
const BAUEN = {
  depots() {
    const zuo = laedt('k-rand');
    return { teile: [abschnitt('h-zuo', T.einst.zuo.titel, T.einst.zuo.unter, zuo)], fertig: [zuordnungen(zuo)] };
  },
  papiere() {
    const fehlen = el('div', { hidden: true }), papiere = laedt('k-rand'), { bis } = STATUS && STATUS.kurse || {};
    return { teile: [fehlen, abschnitt('h-pap', T.einst.kurse, T.einst.kursVonHand, bis ? satz(T.einst.kursStand(datum(bis))) : null, papiere), kurseTagBestaetigen()],
      fertig: [papierTabelle(papiere, fehlen)] };
  },
  berechnung() {
    const index = indexTafel();
    return { teile: [folgeTafel(), steuerTafel(), index.tafel], fertig: [index.fertig] };
  },
  // Den Inhalt baut das Modul der Benachrichtigungen (laden.js holt es bei Bedarf)
  benachrichtigungen() {
    const ort = laedt('es-inhalt', laedtBaender), m = geladen('meldungen');
    ort.id = 'meldungenInhalt';
    return { teile: [ort], fertig: [m ? m.einstellungenTeil(ort) : mit('meldungen', x => x.einstellungenTeil(ort))] };
  },
  daten() {
    const imp = el('div', { class: 'import-bereich' }), stapel = laedt('k-rand');
    importBereich(imp);
    return { teile: [el('div', { class: 'es-inhalt', id: 'import-export' }, sichernTafel(), andereTafel()), abschnitt('h-import', T.einst.import, T.einst.importHilfe, imp), abschnitt('h-stapel', T.einst.stapelTitel, null, stapel)], fertig: [stapelListe(stapel)] };
  },
  mcp() {
    const ort = laedt('es-inhalt es-ki', laedtBaender), m = geladen('ki');
    return { teile: [ort], fertig: [m ? m.einstellungenTeil(ort) : mit('ki', x => x.einstellungenTeil(ort))] };
  },
  darstellung() {
    return { teile: [abschnitt('h-thema', T.einst.thema, null, sofort(optionen(T.einst.thema,
      Object.entries(T.einst.themen).map(([t, text], i) => option(el('input', { type: 'radio', name: 'thema', id: 'thema-' + t, value: t, checked: THEMA.wert === t }), text, null, !i)), { stumm: true }), t => { themaSetzen(t); dispatchEvent(new Event('lotwise:thema')); })),
    kachelFlaeche('section', { id: 'h-verbergen', 'aria-label': T.einst.verbergenHaken }, schalter('verbergen', erkl(T.einst.verbergenHaken, T.einst.verbergenText), VERBORGEN.an, {}, () => { dispatchEvent(new Event('lotwise:verbergen')); }))] };
  },
  ueber: () => ({ teile: [versionTafel(), standTafel(), ueberTafel()] }),
};

export function einstellungen(box) {
  const m = geladen('meldungen'), eng = schmal();
  if (R.arg && !bereiche().includes(R.arg)) umziehen('einstellungen');
  const r = R.arg || (eng ? '' : bereiche()[0]);
  if (r !== 'mcp' && geladen('ki')) geladen('ki').schluesselVergessen();   // auch wenn der Browser den Wechsel nicht meldet
  if (m) m.angefangenMerken();   // angefangene Eingaben überstehen das Neuzeichnen desselben Bereichs
  if (!r) { ersetze(box, kopf(T.seiten.einstellungen, null), bereichListe()); return; }
  const { teile, fertig = [] } = BAUEN[r]();
  const inhalt = el('div', { class: 'es-inhalt es-bereich-' + r, id: 'einstInhalt' }, teile);
  if (eng) ersetze(box, el('a', { class: 'zurueck es-zurueck', href: seitenLink('einstellungen') }, el('span', { 'aria-hidden': 'true' }, '‹\u00a0'), T.einst.alleBereiche), kopf(T.einst.reiter[r], null), inhalt);
  else ersetze(box, kopf(T.seiten.einstellungen, null), el('div', { class: 'es-zwei' }, reiterSpalte(r), inhalt));
  // Adresse mit Abschnitt (#/einstellungen/h-pap): dorthin, sobald steht, was darüber noch lädt
  const ziel = SPRUNG.ziel;
  if (ziel) Promise.allSettled(fertig).then(() => { if (inhalt.isConnected && SPRUNG.ziel === ziel) { SPRUNG.ziel = ''; springe(ziel); } });
}
const bereichListe = () => kachelFlaeche('nav', { class: 'es-wege', 'aria-label': T.seiten.einstellungen }, el('ul', { class: 'es-liste' }, bereiche().map(x => el('li', null,
  el('a', { href: seitenLink('einstellungen', x) }, el('span', null, el('b', null, T.einst.reiter[x]), el('span', { class: 'es-zusatz' }, T.einst.reiterSatz[x])), el('span', { 'aria-hidden': 'true' }, '›'))))));
// Echte Links (neuer Tab, Adresse kopieren), der gewählte Bereich mit aria-current wie in der Leiste
const reiterSpalte = r => el('nav', { class: 'es-reiter', 'aria-label': T.seiten.einstellungen },
  bereiche().map(x => el('a', { href: seitenLink('einstellungen', x), 'aria-current': x === r ? 'page' : null }, T.einst.reiter[x])));
function springe(id) {
  const o = $(id), h = o && (o.matches('h2') ? o : o.querySelector('h2'));
  if (!h) return;
  h.tabIndex = -1;
  zeigeStelle(h).scrollIntoView({ block: 'start' });
  h.focus({ preventScroll: true });
}

// Alles sichern: Gesamtexport und Belege. Viele Belege passen nicht in ein ZIP, das sich wieder einspielen lässt: dann ein Knopf
// je Teil (GET /api/export/belege)
const exportLink = (f, text, frage = '', art = '') => el('a', { class: ('knopf ' + art).trim(), href: '/api/export/' + f + frage, download: '' }, text);
function sichernTafel() {
  const reihe = el('div', { class: 'knopfreihe' }, erklAn(exportLink('gesamt.zip', T.einst.gesamtLaden, '', IMPORT ? '' : 'haupt'), T.einst.gesamtErklaert), exportLink('belege.zip', T.einst.belegeLaden));
  api('/api/export/belege').then(({ teile }) => {
    if (teile > 1) reihe.lastElementChild.replaceWith(...Array.from({ length: teile }, (_, i) => exportLink('belege.zip', T.einst.belegeTeil(i + 1, teile), '?teil=' + (i + 1))));
  }).catch(() => {});   // ohne Antwort bleibt der eine Knopf; der Server sagt dann selbst, dass es Teile gibt
  return abschnitt('h-ie', T.einst.export, T.einst.sichernText, satz(T.bankkonten.exportHinweis, 'folge', { id: 'exportSchutz' }), reihe);
}
// Für ein anderes Programm: Format wählen, ein Knopf. Der Knopf ist ein echter Link, damit die Rückfrage bei verborgenen Beträgen greift
let FORMAT = ANDERE[0];   // bleibt gewählt, wenn sich die Seite neu aufbaut
function andereTafel() {
  const link = exportLink(FORMAT, T.einst.dateiLaden);
  const wahl = el('select', { class: 'feld', id: 'exportFormat', 'aria-label': T.einst.format, onchange: () => { FORMAT = wahl.value; link.setAttribute('href', '/api/export/' + FORMAT); for (const o of wahl.options) o.defaultSelected = o.selected; } }, ANDERE.map(f => el('option', { value: f, selected: f === FORMAT }, T.einst.exporte[f])));
  return abschnitt('h-andere', T.einst.andere, (D.folge || 'fifo') !== 'fifo' ? T.einst.exportFolge(T.einst.folgeKurz[D.folge]) : T.einst.exportHilfe, el('div', { class: 'knopfreihe' }, wahl, link),
    satz([T.einst.tabelle, ' ', el('a', { href: '/api/bewegungen.csv', download: '' }, T.bankkonten.csv)]));
}

// Neue Version: alle sehen, was es gibt, der Verwalter dazu Befehle und Schalter. Die Verweise stehen fest hier; aus der Antwort der
// Registry kommt nur die geprüfte Nummer (betrieb/version.py)
const PROJEKT = 'https://github.com/cavernerg/lotwise';
const neuZeichnen = () => gehe({}, true);
function versionTafel() {
  const v = STATUS && STATUS.versionspruefung, W = T.einst.version;
  if (!v || !v.neu && !v.schalten) return null;
  const zeile = (t, d) => el('div', null, el('dt', null, t), el('dd', null, d)), extern = (href, text, klasse) => el('a', { class: klasse, href, target: '_blank', rel: 'noopener noreferrer' }, text);
  const ausblenden = () => {
    const neu = v.neu;
    versionAusblenden(neu); neuZeichnen(); springe('h-version');
    toast(W.ausgeblendet(neu), () => { versionAusblenden(''); neuZeichnen(); });
  };
  return abschnitt('h-version', W.titel, null,
    v.neu ? [el('dl', { class: 'dl2' }, zeile(W.hier, STATUS.version), zeile(W.neu, v.neu)),
      v.schalten ? [satz(W.aktualisieren), el('pre', { class: 'befehle' }, el('code', null, W.befehle.join('\n'))), el('p', null, extern(PROJEKT + '/blob/main/README.de.md#aktualisieren', W.anleitung, 'allein'))] : satz(W.betreiber),
      el('div', { class: 'knopfreihe' }, extern(PROJEKT + '/releases', W.neuerungen, 'knopf'), neueVersion() ? knopf(W.ausblenden, { onclick: ausblenden }, 'leise') : null)] : null,
    v.schalten ? [schalter('versionspruefung', W.schalter, v.an, { 'data-schreibt': '', disabled: v.fest, 'aria-describedby': 'versionHinaus' },
      an => sende('/api/versionspruefung', { an }, 'PUT').then(() => an ? W.an : W.aus), () => ladeStatus().then(neuZeichnen)),
    satz(v.fest ? W.fest : W.hinaus, v.fest ? 'warnung' : 'einwilligung', { id: 'versionHinaus' }), v.geprueft && v.an ? el('p', { class: 'muted klein' }, W.zuletzt(zeitpunkt(v.geprueft))) : null] : null);
}

// AGPL Abschnitt 13: Lizenz und Quellcode dieser Installation für jeden Nutzer erreichbar
function ueberTafel() {
  const s = STATUS || {}, oben = s.versionspruefung && s.versionspruefung.neu;   // dann nennt die Kachel „Neue Versionen“ die eigene schon
  return abschnitt('h-ueber', T.einst.ueber, null, satz(T.einst.ueberText(oben ? '' : s.version || '')),
    s.leseschutz ? satz(T.einst.leseschutz[s.leseschutz] || T.einst.leseschutz.fehlt, 'warnung', { id: 'leseschutz' }) : null,
    el('div', { class: 'knopfreihe' }, el('a', { class: 'knopf', href: '/anmeldung/lizenz.txt', target: '_blank', rel: 'noopener' }, T.einst.lizenz),
      s.quellcode ? el('a', { class: 'knopf', href: s.quellcode, target: '_blank', rel: 'noopener' }, T.einst.quellcode) : null));
}

// Bis wann die Kurse reichen, wann zuletzt abgerufen wurde und wie viele veraltet oder gesperrt sind (GET /api/status)
function standTafel() {
  const k = (STATUS && STATUS.kurse) || {}, zeile = (t, d) => el('div', null, el('dt', null, t), el('dd', null, d));
  return abschnitt('h-stand-daten', T.einst.standTitel, null, el('dl', { class: 'dl2' }, zeile(T.einst.kurseBis, datum(k.bis)),
    zeile(T.einst.letzterLauf, k.letzter_lauf ? zeitpunkt(k.letzter_lauf) + (k.ergebnis ? ', ' + (T.einst.ergebnis[k.ergebnis] || k.ergebnis) : '') : T.einst.nochNie),
    zeile(T.einst.veraltet, String(k.veraltet ?? 0) + (k.gesperrt ? ', ' + T.einst.gesperrt(k.gesperrt) : ''))));
}

function folgeTafel() {
  const akt = EINST.verbrauchsfolge || 'fifo';
  const setze = f => sende('/api/einstellungen', { einstellungen: { verbrauchsfolge: f } }, 'PUT');
  const wahl = optionen(T.einst.folge, FOLGEN.map((f, i) => option(el('input', { type: 'radio', name: 'folge', id: 'folge-' + f, value: f, checked: f === akt, 'data-schreibt': '' }), T.einst.folgeWahl[f], T.einst.folgeText[f], !i)), { stumm: true });
  return abschnitt('h-folge', T.einst.folge, T.einst.folgeUnter,
    sofort(wahl, async f => { await setze(f); return [T.einst.folgeGesetzt(T.einst.folgeWahl[f]), async () => { await setze(akt); await neuLaden(); }]; }, neuLaden));
}
// Rechenweise der Seite „Papiere“: steht in der Adresse, nicht am Server
function steuerTafel() {
  const wahl = (w, text) => option(el('input', { type: 'radio', name: 'steuer', id: 'steuer-' + w, value: w, checked: S.steuer === w }), text, null, w === STD.steuer);
  return abschnitt('h-steuer', T.einst.steuer, T.einst.steuerText, sofort(optionen(T.einst.steuer, [wahl('1', T.einst.nachSteuern), wahl('0', T.einst.vorSteuern)], { stumm: true }), w => { gehe({ steuer: w }, true); }),
    schalter('div', T.einst.ertraegeMit, S.div === '1', { id: 'steuer-div' }, an => { gehe({ div: an ? '1' : '0' }, true); }));
}

// Vergleichsindex: Standard für Übersicht, Käufe und Papiere (GET /api/indizes, PUT /api/indizes/standard). Vorgaben und eigene
// ISIN oder WKN (api_formate.md 3a): eine Vorgabe ist auch ohne Kurse wählbar (die kommen mit dem nächsten Kurslauf); eine
// eigene Kennung sucht der Server über die Kursquelle: ohne Kurse 422 an kennung, Kursquelle nicht erreichbar 409 kursquelle.
function indexTafel() {
  const box = el('div', null, laedtText());
  const t = abschnitt('h-index', T.einst.index.titel, T.einst.index.unter, box);
  t.id = 'index-wahl';
  const zeigen = async (liste_, meldung) => {
    let indizes = liste_;
    try { if (!indizes) indizes = (await api('/api/indizes')).indizes || []; }
    catch (e) { ersetze(box, ladeFehler(T.laden.indizes, e, () => zeigen())); return; }
    const grund = e => { const f = e.felder || {}; return f.kennung ? T.einst.index.ohneKurse : f.isin || f.wkn ? T.einst.index.kennungFormat : fehlerText(e); };
    const setze = async daten => {
      const r = await sende('/api/indizes/standard', daten, 'PUT');
      vergessen();
      const neu = (r.indizes || []).find(i => i.standard);
      return T.einst.gespeichert + ' ' + (neu && !neu.hat_kurse ? T.einst.index.gesetztOhneKurse(neu.name) : T.einst.index.gesetzt(neu ? neu.name : ''));
    };
    const form = sofort(optionen(T.einst.index.titel, indizes.map((i, n) => option(
      el('input', { type: 'radio', name: 'index', id: 'index-' + i.schluessel, value: i.schluessel, checked: !!i.standard, 'data-schreibt': '' }),
      [i.name, i.eigen ? [' ', marke('', T.einst.index.eigen)] : null],
      [i.isin ? kennungText(i.isin) : '', i.hat_kurse ? '' : T.einst.index.keineKurse].filter(Boolean).join(', '), !n && !i.eigen)), { stumm: true }), schluessel => setze({ schluessel }).catch(e => { throw Object.assign(e, { code: 'x', text: grund(e) }); }), neuLaden);
    const eingabe = el('input', { class: 'feld', name: 'kennung', autocomplete: 'off', spellcheck: 'false', 'aria-describedby': 'index-fehler' });
    const fehler = el('span', { class: 'feldfehler', id: 'index-fehler', role: 'alert' });
    eingabe.oninput = () => { eingabe.removeAttribute('aria-invalid'); ersetze(fehler); };
    const eigen = el('form', { class: 'index-eigen', onsubmit: e => {
      e.preventDefault();
      const k = eingabe.value.trim().toUpperCase().replace(/\s+/g, '');
      if (!k) return;
      const isin = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(k);
      if (!isin && !/^[A-Z0-9]{6}$/.test(k)) { eingabe.setAttribute('aria-invalid', 'true'); ersetze(fehler, T.einst.index.kennungFormat); return; }
      senden(eigen.querySelector('button'), T.wartet.speichern, async () => {
        try { return { text: await setze(isin ? { isin: k } : { wkn: k }), danach: neuLaden }; }
        catch (e) { eingabe.setAttribute('aria-invalid', 'true'); ersetze(fehler, grund(e)); }   // der Grund steht am Feld
      });
    } }, el('label', null, el('span', null, T.einst.index.eigenLabel), eingabe), el('button', { class: 'knopf', 'data-schreibt': '' }, T.einst.index.eigenSetzen), fehler);
    ersetze(box, form, eigen, meldung || null);
  };
  return { tafel: t, fertig: zeigen() };
}

// Namen und Land fehlen, wenn der Server zu einer ISIN nichts wusste: Der Name ist dann die Nummer
const ohneNamen = p => !p.name || p.name === p.isin || p.name === p.wkn;
async function papierTabelle(box, fehlen) {
  try {
    const papiere = (await liste('/api/papiere')).papiere.filter(p => !p.ist_index), leer = papiere.filter(ohneNamen), n = leer.length;
    if (n) {
      fehlen.hidden = false;
      ersetze(fehlen, abschnitt('h-fehlen', T.einst.fehlen.titel, T.einst.fehlen.folge(n), satz(T.einst.fehlen.text(n, leer.every(p => !p.land))),
        el('div', { class: 'knopfreihe' }, knopf(T.einst.fehlen.knopf(n), { 'data-schreibt': '', onclick: () => ergaenzenDialog(leer) }, 'haupt'))));
    }
    if (!papiere.length) {                               // die leere Ansicht hat ihren eigenen Titel: „Kurse“ stünde nur noch einmal darüber
      (box.closest('section') || box).replaceWith(leereAnsicht('anfang', { titel: T.einst.keinePapiereTitel, satz: T.einst.keinePapiere, titelId: 'h-pap', knoepfe: [wahlKnopf({ art: 'haupt' })] }));
      return;
    }
    const imBestand = new Set(D.tranchen.filter(t => t.rest > 0).map(t => t.isin));   // „Stand der Zahlen“ zählt alte Kurse nur für diese
    const kurs = p => {
      const ks = (D.kursstand || {})[p.isin] || p.kursstand || {}, k = E && D.kurse[p.isin] ? E.kursAm(p.isin, D.stand) : null;
      return [k != null ? el('span', { class: 'kurs' }, kursText(p.isin, k)) : ks.datum ? null : '–', ks.datum ? el('span', { class: 'sub' }, T.einst.kursVom(datum(ks.datum)), ks.veraltet ? [', ', imBestand.has(p.isin) ? el('b', null, T.einst.kursAlt) : T.einst.nichtImBestand] : null) : null];
    };
    const zeileVon = p => el('tr', null, el('th', { scope: 'row' }, D.papiere[p.isin] ? el('a', { href: seitenLink('papier', p.isin) }, p.name || p.isin) : p.name || p.isin, el('span', { class: 'sub' }, el('span', { class: 'num' }, p.isin), [p.art, p.land].filter(Boolean).map(x => ', ' + x))),
      el('td', { class: 'nb' }, T.einst.quelle[p.kursquelle] || p.kursquelle || '–', p.symbol ? el('span', { class: 'sub' }, p.symbol) : null),
      el('td', { class: 'n', 'data-wort': T.einst.kurs }, kurs(p)),
      el('td', { class: 'n' }, knopf(T.einst.aendern, { class: 'knopf leise mini', 'aria-label': T.einst.aendernZu(p.name || p.isin), 'data-schreibt': '', onclick: () => papierDialog(p) })));
    const zeilen = new Map(papiere.map(p => [p, zeileVon(p)])), stand = p => ((D.kursstand || {})[p.isin] || p.kursstand || {}).datum;
    const spalten = [{ k: 'papier', text: T.einst.sp.papier }, { k: 'quelle', text: T.einst.sp.quelle, klasse: 'nb' }, { k: 'kurs', text: T.einst.sp.kurs, klasse: 'n', erkl: T.einst.kursSort }];
    let gesucht = S.pq.trim().toLowerCase(), o = { sort: 'papier', dir: 'auf' };
    const suchen = q => { merke({ pq: q }); gesucht = q.trim().toLowerCase(); zeige(); };
    const leeren = () => { suche.value = suche.defaultValue = ''; suchen(''); };
    const zeige = () => {
      const l = papiere.filter(p => !gesucht || [p.name, p.isin, p.wkn, p.symbol].some(x => x && x.toLowerCase().includes(gesucht)));
      ersetze(tab.tBodies[0], (o.sort ? sortiert(l, o, { papier: p => p.name || p.isin, quelle: p => T.einst.quelle[p.kursquelle] || p.kursquelle, kurs: stand }) : l).map(p => zeilen.get(p)));   // nur die Treffer: sonst stimmt der Wechsel der Bänder nicht
      tab.hidden = !l.length;                          // keine Spaltenköpfe ohne Zeilen
      keins.hidden = !!l.length;                       // leer bliebe er das Letzte in der Kachel: Die Tabelle reicht dann nicht bis unten
      ersetze(keins, l.length ? null : leereAnsicht('treffer', { satz: T.einst.keinTreffer, nurSuche: true, zurueck: leeren }));
      ersetze(gesetzt, schildchen([suchChip(S.pq, leeren)], l.length && leeren));
    };
    const koepfe = () => ersetze(tab.tHead.rows[0], kopfZellen(o, spalten), el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.einst.sp.aktion)));
    const setze = (sort, dir) => { const auf = document.activeElement; const i = auf ? [...tab.tHead.querySelectorAll('button')].indexOf(auf) : -1; o = { ...o, sort, dir }; koepfe(); zeige(); if (i >= 0) tab.tHead.querySelectorAll('button')[i].focus(); };
    o.setze = setze; o.erste = { papier: 'auf', quelle: 'auf', kurs: 'auf' };
    const keins = el('div');
    const suche = suchFeld({ id: 'papierSuche', wert: S.pq, platz: T.einst.papierSuche, name: T.einst.papierSuche, suchen }), gesetzt = el('div');
    const tab = el('table', { class: 't schmal', 'aria-labelledby': 'h-pap' }, el('thead', null, el('tr')), el('tbody'));
    koepfe(); zeige();
    ersetze(box, leiste({ suche, sortierung: sortWahl(o, spalten, 'papierSortieren') }), gesetzt, tab, keins);
  } catch (e) { ersetze(box, ladeFehler(T.laden.papiere, e, () => papierTabelle(box, fehlen))); }
}
// „25 Stück“, was davon im Depot liegt: hilft beim Erkennen eines Papiers ohne Namen
const bestandText = isin => { const n = D.tranchen.filter(t => t.isin === isin).reduce((s, t) => s + t.stueck - t.abgaenge.reduce((a, x) => a + x.stueck, 0), 0); return n > 0 ? menge(isin, n) : null; };
// Fehlende Angaben gesammelt: je Papier Name und Land; leer gelassene bleiben, wie sie sind
function ergaenzenDialog(papiere) {
  const offen = new Set(papiere);
  const angaben = (fd, p) => {
    const i = papiere.indexOf(p), neu = {}, name = String(fd.get('name-' + i) || '').trim(), land = String(fd.get('land-' + i) || '').trim();
    if (name) neu.name = name;
    if (land && land !== (p.land || '')) neu.land = land;
    return neu;
  };
  formDialog({ titel: T.einst.fehlen.knopf(papiere.length), unter: T.einst.fehlen.hilfe, breit: true,
    inhalt: papiere.map((p, i) => el('fieldset', { class: 'feldgruppe' }, el('legend', { class: 'num' }, [p.isin, p.bankname, bestandText(p.isin)].filter(Boolean).join(', ')),
      el('div', { class: 'zwei' }, textFeld('name-' + i, T.einst.feld.name, { autocomplete: 'off' }), textFeld('land-' + i, T.einst.feld.land, { value: p.land || '', autocomplete: 'off' })))),
    speichernText: T.einst.fehlen.speichern,
    pruefen: fd => offen.size === papiere.length && papiere.every(p => !Object.keys(angaben(fd, p)).length) ? [{ feld: 'name-0', satz: T.einst.fehlen.nichts }] : [],
    speichern: async fd => {
      for (const p of offen) {
        const neu = angaben(fd, p);
        if (!Object.keys(neu).length) continue;
        try { await sende(`/api/papiere/${encodeURIComponent(p.isin)}`, { felder: neu, grund: T.einst.papierGrund }, 'PUT'); }
        catch (e) { e.felder = Object.fromEntries(Object.entries(e.felder || {}).map(([k, v]) => [k + '-' + papiere.indexOf(p), v])); throw e; }
        offen.delete(p);   // scheitert ein späteres, sendet der nächste Versuch nur den Rest
      }
      return T.einst.fehlen.fertig(papiere.length - offen.size);
    } });
}
// Stammdaten und Kursquelle ändern: je Feld eine Korrektur (PUT /api/papiere/{isin})
function papierDialog(p) {
  const felder = ['name', 'land', 'art', 'anlageklasse', 'branche', 'symbol'], platz = el('div');
  const { dlg } = formDialog({ titel: T.einst.papierTitel, unter: p.isin, breit: true, danach: platz,
    inhalt: el('div', { class: 'zwei' }, felder.map(f => textFeld(f, f === 'name' ? T.einst.feld[f] : `${T.einst.feld[f]} ${T.ein.freiwillig}`, { value: p[f] || '' })),
      auswahl('kursquelle', T.einst.feld.kursquelle, Object.entries(T.einst.quelle), p.kursquelle || 'yahoo')), grund: T.einst.papierGrund,
    speichernText: T.einst.papierSpeichern,
    speichern: async fd => {
      const neu = {};
      for (const f of [...felder, 'kursquelle']) { const v = String(fd.get(f) || '').trim(); if (v !== (p[f] || '')) neu[f] = v || null; }
      if (!Object.keys(neu).length) return T.ein.keineAenderung;
      await sende(`/api/papiere/${encodeURIComponent(p.isin)}`, { felder: neu, grund: fd.get('grund') || '' }, 'PUT');
      return T.einst.papierGespeichert;
    } });
  mit('durchsicht', async m => {
    let verbunden = [];
    try { verbunden = (await api('/api/papiere/' + encodeURIComponent(p.isin))).zusammengefuehrt; } catch (e) { /* ohne die Liste bleibt das Zusammenführen */ }
    ersetze(platz, m.zusammenKnoepfe(p, verbunden, dlg));
  });
}

// Import: erst Vorschau je Zeile, Fragen beantworten, Auswahl ändern, dann übernehmen; Stapel lassen sich zurücknehmen.
// Formate: lotwise, pp-depot, pp-konto, wealthfolio (CSV), gesamt (ZIP des Gesamtexports), belege (ZIP der Belege, eigene Ansicht).
let IMPORT = null, ZIP_ERG = null;
wartendes(() => !!IMPORT);
// Eine auf „Belege“ abgelegte Import-Datei: hierher und gleich die Vorschau laden
export function importAusBelege(f) {
  IMPORT = { datei: f, format: null, optionen: {}, laden: true }; ZIP_ERG = null;
  gehe({}, false, 'einstellungen', 'h-import');
}   // Ergebnis des ZIP-Imports bleibt stehen, auch wenn die Seite neu gezeichnet wird
function importBereich(box) {
  const datei = el('input', { type: 'file', id: 'importDatei', class: 'vh', accept: '.csv,.json,.zip,text/csv,application/json,application/zip' });
  const format = auswahl('format', T.einst.format, [['', T.einst.formatErkennen], ...Object.entries(T.einst.formate)], '');
  const vorschau = el('div', { id: 'importVorschau' });
  datei.onchange = async () => {
    const f = datei.files[0]; if (!f) return;
    IMPORT = { datei: f, format: format.querySelector('select').value || null, optionen: {} };
    datei.value = '';
    await vorschauLaden(vorschau);
  };
  ersetze(box, satz([T.einst.vorlage, ' ', el('a', { href: '/api/import/vorlage.csv?sprache=de', download: '' }, T.einst.vorlageDe), ', ',
      el('a', { href: '/api/import/vorlage.csv?sprache=en', download: '' }, T.einst.vorlageEn), ', ', el('a', { href: '/api/export/lotwise.csv', download: '' }, T.einst.lotwiseExport)]),
    el('div', { class: 'knopfreihe' }, format, el('label', { class: 'knopf', for: 'importDatei', tabindex: '0', 'data-schreibt': '', onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); datei.click(); } } }, T.einst.dateiWaehlen), datei), vorschau);
  if (IMPORT && IMPORT.laden) { IMPORT.laden = false; vorschauLaden(vorschau); }
  else if (IMPORT && IMPORT.antwort) zeigeVorschau(vorschau);
  else if (ZIP_ERG) ersetze(vorschau, uploadErgebnis(ZIP_ERG, () => { ZIP_ERG = null; ersetze(vorschau); }));
}
function formular(extra = {}) {
  const form = new FormData();
  form.append('datei', IMPORT.datei, IMPORT.datei.name);
  const fmt = (IMPORT.antwort && IMPORT.antwort.format) || IMPORT.format;
  if (fmt) form.append('format', fmt);
  if (Object.keys(IMPORT.optionen).length) form.append('optionen', JSON.stringify(IMPORT.optionen));
  for (const [k, v] of Object.entries(extra)) form.append(k, typeof v === 'string' ? v : JSON.stringify(v));
  return form;
}
async function vorschauLaden(box) {
  ersetze(box, el('p', { class: 'muted', role: 'status' }, T.einst.liest(IMPORT.datei.name)));
  // Die Seite kann sich inzwischen neu aufgebaut haben (Übernahme eben fertig): immer ins aktuelle Feld schreiben
  const ziel = () => document.getElementById('importVorschau') || box, dieser = IMPORT;
  try { const a = await api('/api/import?vorschau=1', { form: formular() }); if (IMPORT !== dieser) return; dieser.antwort = a; zeigeVorschau(ziel()); }
  catch (e) { if (IMPORT === dieser) ersetze(ziel(), fehlerBand(fehlerText(e))); }
}
const ERG = { neu: 'ok', schon_gebucht: 'ne', doppelt_verdacht: 'ca', nicht_lesbar: 'fe', papier_unbekannt: 'ca', uebersprungen: 'ne' };
// Solange eine Datei zur Wahl steht, ist ihr Knopf der eine Hauptknopf, sonst „Gesamtexport laden“
const einHauptknopf = () => { const k = document.querySelector('#import-export a[href*="gesamt.zip"]'); if (k) k.classList.toggle('haupt', !IMPORT); };
const verwerfen = box => knopf(T.einst.verwerfen, { onclick: () => { IMPORT = null; ersetze(box); einHauptknopf(); } }, 'leise');
// Eine Frage zur Datei im Aufbau jeder Frage. Der Knopf nennt, wie Lotwise das Beispiel der Datei dann liest; kennt die Oberfläche Frage
// oder Antwort nicht (neuerer Server), stehen die Texte des Servers da
function antwortName(f, o) {
  const A = T.einst.antwort[f.frage], b = String(f.beispiel || '');
  if (f.frage === 'dezimal') {
    if (VERBORGEN.an || !/^-?\d{1,3}(\.\d{3})+$/.test(b)) return o.text;
    const ohne = b.replace(/\./g, '');
    return o.wert === 'komma' ? A(b, zahlText(Number(ohne))) : b.split('.').length === 2 ? A(b, String(Number(b)).replace('.', ',')) : o.text;
  }
  if (f.frage === 'datum') { const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(b); if (!m || !A[o.wert]) return o.text; const [t, mo] = o.wert === 'tag_monat' ? [m[1], m[2]] : [m[2], m[1]]; return A[o.wert](`${t.padStart(2, '0')}.${mo.padStart(2, '0')}.${m[3]}`); }
  if (f.frage === 'umtausch') { const [alt, neu] = b.split(' → '); return neu && A[o.wert] ? A[o.wert](mitName(o.wert === 'damalig' ? alt : neu)) : o.text; }
  const name = A && A[o.wert], g = f.gegenstand || {}, kurs = g.kurs == null ? '' : zahlText(Number(g.kurs));
  if (typeof name !== 'function') return name || o.text;
  if (f.frage === 'betrag_kurs') { const l = (f.zeilen || []).map(z => Number(z[o.wert])); return name(l.length ? l.map(x => eur(x)) : [eur(Number(b))], eur(Math.round(l.reduce((s, x) => s + x, 0) * 100) / 100)); }
  if (f.frage === 'einheit') return name(kurs, new Set((f.betroffen || []).map(x => x.name)).size);
  return name(kurs, (f.betroffen || []).length, /^[A-Z]{3}$/.test(b) ? b : '');
}
// Name und Kennung: „Nordlicht Energie AG (ZZ00NORD0002)“
const mitName = isin => papier(isin).name === isin ? isin : `${papier(isin).name} (${isin})`;
// Gilt eine Antwort für Kurse oder Beträge, steht jede betroffene Zeile da: das Papier, was die Datei nennt und was dabei herauskommt
const ZEILEN_ZEIGEN = 5, fest = x => eur(Number(x)).replace(' ', '\u00a0');      // Betrag und Zeichen bleiben in einer Zeile
function betroffenZeilen(f) {
  const B = T.einst.betroffen, nenne = (l, zeile) => { const z = l.slice(0, ZEILEN_ZEIGEN).map(zeile);
    return l.length > ZEILEN_ZEIGEN ? [...z, { feld: 'weitere', bezeichnung: B.weitere, typ: 'text', wert: String(l.length - ZEILEN_ZEIGEN) }] : z; };
  if (f.frage === 'betrag_kurs') return nenne(f.zeilen || [], z => { const b = [...(f.betroffen || []), f.gegenstand || {}].find(x => x.nr === z.nr) || {};
    return { feld: 'papier', bezeichnung: B.zeile(z.nr, b.name, b.datum && datum(b.datum)), typ: 'text', wert: B.betrag(fest(z.betrag), z.errechnet == null ? null : fest(z.errechnet)) }; });
  const l = f.betroffen || [], text = {
    einheit: b => B.einheit(stk(b.stueck), zahlText(b.kurs), eur(b.stueck * b.kurs / 100), eur(b.stueck * b.kurs)),
    waehrung: b => B.kurs(zahlText(b.kurs), datum(b.datum)) }[f.frage];
  if (!text || f.frage === 'waehrung' && l.length < 2 || l.some(b => b.stueck == null || b.kurs == null)) return [];
  return nenne(l, b => ({ feld: 'papier', bezeichnung: b.name || T.einst.isp.nr + ' ' + b.nr, typ: 'text', wert: text(b) }));
}
// antworten(wert, betraege): betraege nur bei eigenen Beträgen, {Zeile: Betrag}; jede andere Antwort nimmt sie zurück
function dateiFrage(f, antworten) {
  const F = T.einst.frage[f.frage] || { titel: f.text }, zahl = ['dezimal', 'einheit'].includes(f.frage) && VERBORGEN.an, g = f.gegenstand || {}, eigene = IMPORT.optionen.betraege, alle = betroffenZeilen(f), DATEI = { feld: 'datei', typ: 'text', wert: IMPORT.datei.name };
  const knoten = klaerung({ schluessel: f.frage, 'data-frage': f.frage, titel: F.titel, satz: F.satz, mehr: F.mehr, quelle: { art: 'import', dokumente: [], angaben: alle.length ? [DATEI, ...alle] : [DATEI, { feld: 'zeile', typ: 'text', wert: g.nr }, { feld: 'name', typ: 'text', wert: g.name }, { feld: 'tag', typ: 'tag', wert: g.datum }, { feld: 'stueck', typ: 'stueck', wert: g.stueck },
    { feld: 'kurs_datei', typ: 'text', wert: g.kurs == null ? null : zahlText(Number(g.kurs)) }, g.kurs != null && ['einheit', 'waehrung'].includes(f.frage) ? { feld: 'beispiel' } : f.frage === 'betrag_kurs' ? { feld: 'beispiel', typ: 'betrag', wert: Number(f.beispiel) } : { feld: 'beispiel', typ: 'text', wert: zahl ? betrag(0) : f.frage === 'umtausch' ? String(f.beispiel).split(' → ').map(mitName).join(' → ') : f.beispiel }].filter(a => a.wert != null) },
    eintrag: { eintraege: [], weitere: 0 }, antworten: f.antworten.map(o => ({ id: o.wert, name: antwortName(f, o), gewaehlt: IMPORT.optionen[f.frage] === o.wert && !(eigene && f.frage === 'betrag_kurs'), tun: () => antworten(o.wert) }))
      .concat(f.frage === 'betrag_kurs' && f.zeilen ? [{ id: 'eigen', name: T.einst.antwort.betrag_kurs.eigen(f.zeilen.length), gewaehlt: !!eigene, tun: () => { form.hidden = false; felder[0].input.focus(); } }] : []) });
  if (f.frage !== 'betrag_kurs' || !f.zeilen) return knoten;
  const E = T.einst.eigenerBetrag, felder = f.zeilen.map(z => zahlFeld({ name: 'betrag-' + z.nr, label: E.feld(z.nr, eur(Number(z.betrag))), pflicht: true, wert: eigene ? eigene[z.nr] : null })), band = el('div', { role: 'alert' });
  const form = el('div', { class: 'formular eng', hidden: true }, felder.map(x => x.knoten), band, knopf(E.knopf(felder.length), { 'data-schreibt': '', onclick: () => {
    const i = felder.findIndex((x, n) => !x.lesen().ok || f.zeilen[n].errechnet != null && Math.abs(x.wert() - f.zeilen[n].errechnet) > Math.abs(f.zeilen[n].errechnet) * 0.01);
    if (i >= 0) { ersetze(band, fehlerBand(felder[i].lesen().ok ? E.zuWeit(eur(Number(f.zeilen[i].errechnet))) : T.fragen.art['rechenprobe/fehlt'].erst)); felder[i].input.focus(); return; }
    antworten('betrag', Object.fromEntries(f.zeilen.map((z, n) => [z.nr, felder[n].wert()])));
  } }));
  knoten.append(form);
  return knoten;
}
// Eine Antwort merken; eigene Beträge gelten nur, bis eine andere gewählt ist
function merkeAntwort(frage, wert, betraege) { IMPORT.optionen[frage] = wert; if (frage === 'betrag_kurs') { if (betraege) IMPORT.optionen.betraege = betraege; else delete IMPORT.optionen.betraege; } }
// Eine Zeile der Datei gegen die Buchungen, denen sie gleicht; der Haken in der Tabelle und die Antworten hier sind dieselbe Wahl
function zeilenFrage(z, cb, entschieden) {
  const K = T.einst.klaeren, b = z.buchung || {}, treffer = (z.treffer || []).filter(t => t.datum && t.art);
  const angaben = x => [{ feld: 'art', typ: 'art', wert: x.art }, x.isin && { feld: 'name', typ: 'text', wert: papier(x.isin).name }, { feld: 'datum', typ: 'tag', wert: x.datum },
    x.stueck != null && { feld: 'stueck', typ: 'stueck', wert: x.stueck }, x.netto != null && { feld: 'betrag', typ: 'betrag', wert: Math.abs(x.netto) },
    x.betrag != null && { feld: 'betrag', typ: 'betrag', wert: Math.abs(x.betrag), waehrung: x.waehrung }].filter(Boolean);
  const paare = treffer.map(t => gegenueber(angaben(b), angaben({ isin: b.isin, ...t }))), quelle = paare.length ? paare[0][0] : angaben(b);
  const namen = { nein: K.nein(z.nr), ja: T.vorschlag.eintragen(ergebnis(b)) }, waehle = an => () => { cb.checked = an; cb.dispatchEvent(new Event('change')); };
  const knoten = klaerung({ schluessel: 'zeile ' + z.nr, 'data-frage': 'zeile', wozu: K.inZeile(z.nr), titel: K.doppelt, satz: !treffer.length ? K.ohneTreffer[(z.treffer || [{}])[0].stufe] || K.gleichSatz : z.ergebnis === 'schon_gebucht' ? K.gebuchtSatz : K.doppeltSatz, mehr: K.mehr,
    quelle: { art: 'import', dokumente: [], angaben: quelle }, eintrag: { eintraege: paare.slice(0, 3).map(x => ({ angaben: x[1] })), weitere: Math.max(0, paare.length - 3) },
    antworten: [{ id: 'nein', name: namen.nein, zeile: K.neinZeile, tun: waehle(false), gewaehlt: false }, { id: 'ja', name: namen.ja, zeile: K.jaZeile, tun: waehle(true), gewaehlt: false }] });
  const neu = () => { for (const [id, an] of [['ja', cb.checked], ['nein', !cb.checked && entschieden()]]) { const kn = knoten.querySelector(`[data-antwort=${id}]`); kn.setAttribute('aria-pressed', String(!!an)); kn.textContent = an ? T.fragen.gewaehlt(namen[id]) : namen[id]; } };
  neu();
  return { knoten, neu };
}
// Zeilen, über die noch eine Frage offen ist: {Zeile: {name, datum, felder}}. Was die Antwort erst entscheidet, steht in der Tabelle als „offen“
const ENTSCHEIDET = { dezimal: ['stueck', 'betrag'], datum: ['tag'], einheit: ['betrag'], waehrung: ['betrag'], betrag_kurs: ['betrag'], umtausch: ['papier'] };
function nochOffen(fragen) {
  const je = new Map();
  for (const f of fragen) if (!IMPORT.optionen[f.frage]) for (const x of [f.gegenstand, ...(f.betroffen || []), ...(f.zeilen || [])]) if (x && x.nr != null) {
    const da = je.get(x.nr) || { felder: new Set() }; je.set(x.nr, da);
    da.name = da.name || x.name; da.datum = da.datum || x.datum; for (const feld of ENTSCHEIDET[f.frage] || []) da.felder.add(feld);
  }
  return je;
}
function zeigeVorschau(box) {
  einHauptknopf();
  const a = IMPORT.antwort;
  const kopfZ = el('p', null, el('b', null, T.einst.vorschauTitel(IMPORT.datei.name, T.einst.formate[a.format] || a.format)), ' ',
    Object.entries(a.summen || {}).filter(([, n]) => n).map(([k, n]) => n + ' ' + (T.einst.erg[k] || k)).join(', '));
  const offen = (a.zeilen || []).some(z => ['neu', 'doppelt_verdacht', 'papier_unbekannt'].includes(z.ergebnis));
  // Datei schon übernommen: nur stehen lassen, wenn nichts Neues mehr drin ist (sonst Rest später nachholen, in denselben Import)
  if (a.schon_importiert && !offen) return ersetze(box, kopfZ, hinweis('ok', 'ok', T.meldung.hinweis, T.einst.schonImportiert), el('div', { class: 'knopfreihe' }, verwerfen(box)));
  if (a.format === 'belege') {   // ZIP der Belege: läuft wie ein Upload, Ergebnis je Datei wie unter Belege
    return ersetze(box, kopfZ, el('dl', { class: 'dl2 abstand' }, el('div', null, el('dt', null, T.einst.zip.dateien), el('dd', null, String(a.dateien))),
      el('div', null, el('dt', null, T.einst.zip.neu), el('dd', null, String(a.neu))), el('div', null, el('dt', null, T.einst.zip.vorhanden), el('dd', null, String(a.schon_vorhanden))),
      el('div', null, el('dt', null, T.einst.zip.anhaengen), el('dd', null, String(a.anhaengen)))), satz(erkl(T.einst.zip.wie, T.einst.zip.hilfe)),
    el('div', { class: 'knopfreihe' }, knopf(T.einst.zip.einlesen, { 'data-schreibt': '', onclick: e => uebernehmen(e.currentTarget, box, null, {}) }, 'haupt'), verwerfen(box)));
  }
  // Fragen der Datei (Zahlen- und Datumsformat): Antwort lädt die Vorschau neu
  const fragen = (a.fragen || []).map(f => dateiFrage(f, (wert, betraege) => { merkeAntwort(f.frage, wert, betraege); vorschauLaden(box); }));
  const hinweise = [a.verloren && a.verloren.length ? satz(erkl(T.einst.verloren(T.einst.formate[a.format] || a.format), T.einst.verlorenErkl(a.verloren.join(', ')))) : null,
    a.ueberverkauf && a.ueberverkauf.length ? fehlerBand(ueberText(a.ueberverkauf)) : null,
    a.schon_importiert && offen ? hinweis('', 'of', T.meldung.hinweis, erkl(T.einst.restDa, T.einst.restSpaeter)) : null];
  if (!a.zeilen) {   // Gesamtexport: nur in eine leere App
    const knopfU = knopf(T.einst.einlesen, { 'data-schreibt': '', disabled: !a.leer, onclick: e => uebernehmen(e.currentTarget, box, null, {}) }, 'haupt');
    return ersetze(box, kopfZ, el('p', null, erkl(T.einst.gesamt(a.tabellen || {}), T.einst.gesamtErkl)),
      a.schema_version && a.schema_version < SCHEMA ? satz(erkl(T.einst.schemaAlt, T.einst.schemaAltErkl(a.schema_version))) : null, a.leer ? null : fehlerBand(T.einst.nichtLeer), hinweise, el('div', { class: 'knopfreihe' }, knopfU, verwerfen(box)));
  }
  const wahl = new Map(), papiere = {};
  // ohne Auswahl oder mit offener Frage nicht senden (422)
  const knopfU = knopf(T.einst.zeilenEinlesen(0), { 'data-schreibt': '', onclick: () => uebernehmen(knopfU, box, [...wahl].filter(([, c]) => c.checked).map(([n]) => n), papiere).then(knopfAktiv) }, 'haupt');
  const erst = el('p', { class: 'muted klein', id: 'erstFrage', hidden: true });
  const knopfAktiv = () => {
    if (sendet(knopfU)) return;                        // danach zählt er neu
    const n = [...wahl.values()].filter(c => c.checked).length;
    const frageOffen = (a.fragen || []).filter(f => !IMPORT.optionen[f.frage]).length;
    knopfU.textContent = T.einst.zeilenEinlesen(n); knopfU.disabled = !!frageOffen || !n; erst.hidden = !frageOffen; erst.textContent = T.einst.erstFrage(frageOffen);
  };
  const buchungZu = t => t.datum && t.art ? ergebnis(t) : T.felder.buchung;
  const trefferText = z => (z.treffer || []).map(t => t.zeile ? T.einst.gleicheZeile(t.zeile) : !t.buchung_id && !t.kontobuchung && !t.bewegung ? t.grund : T.einst.trefferBuchung(buchungZu(t), T.einst.stufe[t.stufe] || t.stufe)).join('; ');
  const zweifelhaft = a.zeilen.filter(z => z.ergebnis === 'doppelt_verdacht').length;
  const offene = nochOffen(a.fragen || []), nochNicht = was => el('mark', null, (was ? was + ' ' : '') + T.einst.erg.offen);      // was: Zellen, die am Handy ohne ihre Überschrift stehen
  const zeilen = a.zeilen.map(z => {
    // wählbar: neu, doppelt, unbekanntes Papier und (nur ausdrücklich) schon gebucht; vorausgewählt ist nur neu
    const ausDatei = z.uebernommen || (z.hinweise || []).includes('aus dieser Datei schon übernommen');   // schon in diesem Import: nie wählbar
    const waehlbar = ['neu', 'doppelt_verdacht', 'papier_unbekannt', 'schon_gebucht'].includes(z.ergebnis) && !ausDatei;
    // eigene Auswahl bleibt über ein Neuzeichnen der Seite erhalten (IMPORT.wahl je Zeile)
    const gewaehlt = waehlbar && (IMPORT.wahl && z.nr in IMPORT.wahl ? IMPORT.wahl[z.nr] : z.ergebnis === 'neu');
    const cb = el('input', { type: 'checkbox', checked: gewaehlt, disabled: !waehlbar, 'aria-label': T.einst.zeileWaehlen(z.nr) });
    wahl.set(z.nr, cb);
    // Vielleicht oder genau so schon gebucht: die Zeile und die vorhandene Buchung nebeneinander. Bei wenigen Zweifeln gleich offen, sonst auf
    // Wunsch; wer eine schon gebuchte Zeile anhakt, sieht sie auch.
    const vergleich = waehlbar && ['doppelt_verdacht', 'schon_gebucht'].includes(z.ergebnis) ? zeilenFrage(z, cb, () => IMPORT.wahl && z.nr in IMPORT.wahl) : null;
    const unterZeile = vergleich ? el('tr', { class: 'vorschau-z', hidden: true }, el('td', { colspan: '8' }, vergleich.knoten)) : null;
    const klappen = vergleich ? knopf(T.einst.klaeren.vergleichen, { 'aria-expanded': 'false', 'aria-label': T.einst.klaeren.vergleichenAria(z.nr), onclick: () => zeigen(unterZeile.hidden) }, 'leise mini') : null;
    const zeigen = auf => { unterZeile.hidden = !auf; klappen.setAttribute('aria-expanded', String(auf)); klappen.textContent = auf ? T.einst.klaeren.zuklappen : T.einst.klaeren.vergleichen; };
    if (vergleich && (z.ergebnis === 'doppelt_verdacht' ? zweifelhaft <= 3 : cb.checked)) zeigen(true);
    cb.addEventListener('change', () => { (IMPORT.wahl = IMPORT.wahl || {})[z.nr] = cb.checked; if (vergleich) { vergleich.neu(); if (cb.checked && z.ergebnis === 'schon_gebucht') zeigen(true); } knopfAktiv(); });
    // neue Papiere (auch an doppelten Zeilen; Abspaltung: zwei) werden mit der Auswahl der Zeile bestätigt
    if (z.vorschlaege && z.vorschlaege.length) papiere[z.nr] = z.vorschlaege.length === 1 ? z.vorschlaege[0] : z.vorschlaege;
    else if (z.vorschlag) papiere[z.nr] = z.vorschlag;
    const b = z.buchung || {}, o = offene.get(z.nr), offenes = feld => o && o.felder.has(feld), tag = b.datum || o && o.datum;
    const unter = o ? T.einst.offenGrund : z.grund || [z.vorschlag ? T.einst.neuesPapier(z.vorschlag.name || z.vorschlag.isin, z.vorschlag.isin) : '', trefferText(z), ...(z.hinweise || [])].filter(Boolean).join(', ');
    return [el('tr', { class: z.ergebnis === 'uebersprungen' ? 'leise-z' : '' }, el('td', { class: 'wahl' }, el('label', null, cb)), el('td', { class: 'num imp-nr', 'data-wort': T.einst.isp.nr }, String(z.nr)), el('td', { class: 'imp-erg' }, o ? marke('ca', T.einst.erg.offen) : marke(ERG[z.ergebnis] || 'ne', T.einst.erg[z.ergebnis] || z.ergebnis)),
      el('td', { class: 'imp-art' }, b.art ? T.art[b.art] || T.umsaetze.art[b.art] || b.art : el('span', { class: 'nichts' }, '–'), unter ? el('span', { class: 'sub' }, unter) : null, klappen),
      el('td', { class: 'imp-papier' + (b.bankkonto || b.isin || o && (o.name || offenes('papier')) ? '' : ' nichts') }, offenes('papier') ? nochNicht(T.kaeufe.spalten.papier) : b.bankkonto || (b.isin ? (D.papiere[b.isin] ? papier(b.isin).name : (z.vorschlag && z.vorschlag.name) || b.isin) : o && o.name || '–')), el('td', { class: 'nw imp-tag' + (tag || offenes('tag') ? '' : ' nichts') }, offenes('tag') ? nochNicht(T.einst.isp.tag) : datum(tag)), el('td', { class: 'n imp-stk', 'data-wort': b.stueck != null || offenes('stueck') ? T.einst.isp.stueck : null }, offenes('stueck') ? nochNicht() : b.stueck != null ? stk(b.stueck) : ''),
      el('td', { class: 'n imp-betrag', 'data-wort': b.netto != null || b.betrag != null || offenes('betrag') ? T.einst.isp.betrag : null }, offenes('betrag') ? nochNicht() : b.netto != null ? eur(b.netto) : b.betrag == null ? '' : b.waehrung === 'EUR' ? eur(b.betrag) : betrag(b.betrag) + ' ' + b.waehrung)), unterZeile];
  }).flat();
  const neuePapiere = Object.values(papiere).flat().filter((v, i, l) => l.findIndex(x => x.isin === v.isin) === i);
  ersetze(box, kopfZ, fragen, hinweise,
    neuePapiere.length ? hinweis('', 'ca', T.einst.erg.papier_unbekannt, T.einst.papiereBestaetigen(neuePapiere.map(v => (v.name || v.isin) + ' (' + v.isin + ')').join(', '))) : null,
    el('div', { class: 'tabelle-box k-rand' }, el('div', { class: 'tab-scroll' }, el('table', { class: 't schmal imp' }, el('thead', null, el('tr', null, el('th', { class: 'wahl' }, el('span', { class: 'vh' }, T.einst.einlesen)),
      ['nr', 'ergebnis', 'art', 'papier', 'tag', 'stueck', 'betrag'].map(s => el('th', { class: ['stueck', 'betrag'].includes(s) ? 'n' : '' }, T.einst.isp[s])))), el('tbody', null, zeilen)))),
    el('div', { class: 'knopfreihe' }, knopfU, verwerfen(box)), erst);
  breiteTabellen();
  knopfAktiv();
}
const SCHEMA = 1;
// Überverkauf: Zeilen der Datei oder (nr null) vorhandene Buchungen, die erst dadurch überverkauft wären
const ueberText = l => [l.some(u => u.nr != null) ? T.einst.ueberverkauf(l.filter(u => u.nr != null).map(u => u.nr).join(', ')) : '',
  ...l.filter(u => u.nr == null && u.buchung_id).map(u => T.einst.ueberverkaufBuchung(u.buchung_id, stk(u.fehlend)) + '.')].filter(Boolean).join(' ');
// knopfU: der Knopf „… einlesen“; bei ihm steht auch der Fehler
const uebernehmen = (knopfU, box, auswahlNr, papiere) => senden(knopfU, T.wartet.einlesen, () => einlesen(box, auswahlNr, papiere), { worte: e => {
  if (e.grund === 'veraltet') return T.ein.veraltet;
  const f = (e.daten && e.daten.fehler) || {};
  return f.ueberverkauf ? ueberText(f.ueberverkauf) : fehlerText(e) + (f.zeile ? ' ' + T.einst.inZeile(f.zeile) : '');
} });
async function einlesen(box, auswahlNr, papiere) {
  const a = IMPORT.antwort, extra = { datenstand: String(a.datenstand) };
  if (auswahlNr) {
    extra.auswahl = auswahlNr;
    const bestaetigt = {}; for (const n of auswahlNr) if (papiere[n]) bestaetigt[n] = papiere[n];
    extra.papiere = bestaetigt;
  }
  try {
    const r = await api('/api/import', { form: formular(extra) });
    IMPORT = null;
    if (a.format === 'belege') { ZIP_ERG = r; ersetze(box, uploadErgebnis(r, () => { ZIP_ERG = null; ersetze(box); })); return { text: T.einst.zip.fertig(r.dateien.length), danach: neuLaden }; }
    // Teilübernahme: der Rest der Datei geht später (dieselbe Datei noch einmal wählen, kommt in denselben Import)
    const rest = auswahlNr && a.zeilen ? a.zeilen.filter(z => ['neu', 'doppelt_verdacht', 'papier_unbekannt'].includes(z.ergebnis) && !auswahlNr.includes(z.nr)).length : 0;
    return { text: (r.buchungen ? T.einst.uebernommen(r.buchungen.length + (r.kontobuchungen || []).length) : T.einst.wiederhergestellt) + (rest ? ' ' + T.einst.restOffen(rest) : ''), danach: neuLaden };
  } catch (e) {
    // 422 mit offener Frage (z. B. Währung eines neuen Papiers): Frage wie in der Vorschau stellen, danach erneut übernehmen
    const neueFragen = e.status === 422 && e.daten && e.daten.fehler && e.daten.fehler.fragen;
    if (neueFragen && neueFragen.length) setTimeout(() => {
      // als Rückfrage stellen und dieselbe Übernahme (gleiche Auswahl) mit den Antworten erneut senden; es kann eine weitere folgen
      const felder = el('div', { class: 'einst-fragen' }), erst = el('p', { class: 'muted klein', id: 'erstFrageFenster' }), tat = auswahlNr ? T.einst.zeilenEinlesen(auswahlNr.length) : T.einst.einlesen;
      const { knopfS } = formDialog({ titel: T.einst.frageTitel, unter: T.einst.frageVorUebernahme, inhalt: [felder, erst], speichernText: tat, wartet: T.wartet.einlesen,
        speichern: async () => { setTimeout(() => { const b = document.getElementById('importVorschau') || box; uebernehmen(b.querySelector('.knopf.haupt'), b, auswahlNr, papiere); }); return null; } });
      const zeichne = (frage, wert) => {
        ersetze(felder, neueFragen.map(f => dateiFrage(f, (w, betraege) => { merkeAntwort(f.frage, w, betraege); zeichne(f.frage, betraege ? 'eigen' : w); })));
        const offen = neueFragen.filter(f => !IMPORT.optionen[f.frage]).length; knopfS.disabled = !!offen; erst.hidden = !offen; erst.textContent = T.einst.erstFrage(offen);
        const k = frage && felder.querySelector(`[data-frage="${frage}"] [data-antwort="${wert}"]`); (k || felder.querySelector('[data-antwort]')).focus();
      };
      zeichne();
    });
    else throw e;
  }
}
// Depots und Nummern (api_formate 16) in einer Tabelle: je Depot eine Zeile mit seinem Namen (umbenennen, leere löschen), darunter
// seine Nummern; Bankkonten stehen unter „Konten“. Ändern zeigt vorher, was sich dadurch ändert (Vorschau). Nicht verwendete Nummern und Papiere stehen am Ende.
async function zuordnungen(box) {
  try {
    const [{ depots }, { zuordnungen: l }] = await Promise.all([liste('/api/depots'), liste('/api/einlesen/zuordnungen').then(r => ({ zuordnungen: r.zuordnungen.filter(n => n.art !== 'konto') }))]);
    const z = T.einst.zuo, mini = (text, name, onclick) => knopf(text, { class: 'knopf leise mini', 'aria-label': text + ': ' + name, 'data-schreibt': '', onclick });
    const zeile = n => { const nr = n.nummer_voll ? nummerEl(n.nummer_voll, n.nummer) : n.nummer, name = z.arten[n.art] || n.art;
      return el('tr', null, el('th', { scope: 'row' }, name, ' ', nr, n.ziel == null ? el('span', { class: 'sub' }, z.ignoriert) : null), el('td', { class: 'nb' }, z.stehtAuf[n.art] || z.stehtAuf.papier),
        el('td', { class: 'n' }, n.art !== 'papier' ? mini(z.aendern, name + ' ' + n.nummer, () => zuordnungAendern(n, depots)) : null,
          n.ziel == null ? mini(z.zurueck + ' …', name + ' ' + n.nummer, () => nummerVerwenden(n, name)) : null)); };
    const gruppe = d => { const leer = !(d.nummern || []).length && !(d.konten || []).length && !d.buchungen;
      return el('tr', { class: 'es-gruppe' }, el('th', { scope: 'rowgroup', colspan: '2' }, d.name, el('span', { class: 'sub' }, z.buchungen(d.buchungen || 0))),
        el('td', { class: 'n' }, mini(z.umbenennen, d.name, () => umbenennenDialog(d)), leer && depots.length > 1 ? mini(z.loeschen + ' …', d.name, () => depotLoeschen(d)) : null)); };
    const teil = (kopfZ, zeilen) => el('tbody', null, kopfZ, zeilen), ohne = l.filter(n => n.ziel == null);
    ersetze(box, depots.length || l.length ? el('table', { class: 't schmal es-depots', 'aria-labelledby': 'h-zuo' }, el('thead', null, el('tr', null, el('th', { scope: 'col' }, z.art), el('th', { scope: 'col', class: 'nb' }, z.steht),
      el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.einst.sp.aktion)))),
    depots.map(d => teil(gruppe(d), l.filter(n => n.ziel === d.id).map(zeile))),
    ohne.length ? teil(el('tr', { class: 'es-gruppe' }, el('th', { scope: 'rowgroup', colspan: '3' }, z.ohneDepot)), ohne.map(zeile)) : null) : null,
    l.length ? null : leereAnsicht('klein', { satz: z.keine }), el('p', null, el('a', { class: 'allein', href: adresse('umsaetze', '', { uf: 'a=konten' }) }, z.bankkonten)));
  } catch (e) { ersetze(box, ladeFehler(T.laden.depots, e, () => zuordnungen(box))); }
}
function umbenennenDialog(d) {
  formDialog({ titel: T.einst.zuo.umbenennen, unter: d.name, inhalt: textFeld('name', T.einst.zuo.neuerName, { value: d.name, maxlength: 80, autocomplete: 'off' }),
    speichernText: T.akt.namenSpeichern, pruefen: fd => leerPruefen(fd, 'name', T.feldPflicht.name),
    speichern: async fd => { await api('/api/depots/' + encodeURIComponent(d.id), { methode: 'PUT', daten: { name: String(fd.get('name') || '').trim() } }); return T.einst.zuo.umbenannt; } });
}
function depotLoeschen(d) {
  rueckfrage({ frage: T.einst.zuo.loeschenTitel, gegenstand: d.name, folge: T.einst.zuo.loeschenText, zurueck: T.akt.nichtZurueck, bleibt: T.einst.zuo.loeschenBleibt, tat: T.einst.zuo.loeschenKnopf, wartet: T.wartet.loeschen,
    tun: async () => { await api('/api/depots/' + encodeURIComponent(d.id), { methode: 'DELETE' }); return T.einst.zuo.geloescht; } });
}
// Eine Nummer, die nicht verwendet werden sollte, doch verwenden: ihre Belege werden neu entschieden
function nummerVerwenden(n, name) {
  const z = T.einst.zuo;
  rueckfrage({ frage: z.zurueckTitel, gegenstand: name + ' ' + n.nummer, folge: z.zurueckFolge, zurueck: z.zurueckZurueck, tat: z.zurueckKnopf, wartet: T.wartet.uebernehmen,
    tun: async () => { const r = await api('/api/einlesen/zuordnungen/' + encodeURIComponent(n.id), { methode: 'DELETE' }); return z.zurueckFertig((r.dokumente || []).length || r.belege || 0); } });
}
// Zuordnung einer Nummer ändern: Ziel wählen, Vorschau zeigt Belege und Buchungen, die neu entschieden werden, und Hindernisse
export function zuordnungAendern(z, depots) {
  const wahl = auswahl('ziel', T.einst.zuo.neuesZiel, [...depots.map(d => [d.id, d.name]), ['', T.einst.zuo.ignorierenWahl]], z.ziel || '');
  const vorschau = el('div', { class: 'vorschau', 'aria-live': 'polite' });
  const ziel = () => wahl.querySelector('select').value || null;
  // Ziel, zu dem das Fenster schon gesagt hat, was daran hängt: Ein Druck auf den Knopf, der das Ergebnis nennt, ist dann die Antwort
  let gesagt;
  const zeigen = (r, e) => { ersetze(vorschau, folgenEl(r, e)); gesagt = r.trotzdem_moeglich ? ziel() : undefined; };
  const pfad = '/api/einlesen/zuordnungen/' + encodeURIComponent(z.id);
  const zeige = async () => {
    const neu = ziel(), d = depots.find(x => x.id === neu);
    gesagt = undefined; knopfS.textContent = neu === (z.ziel || null) ? T.einst.zuo.aendernSpeichern : d ? T.einst.zuo.zuordnen(z.nummer, d.name) : T.einst.zuo.nichtVerwenden(z.nummer);
    if (neu === (z.ziel || null)) { ersetze(vorschau, el('p', { class: 'muted klein' }, T.einst.zuo.unveraendert)); return; }
    ersetze(vorschau, laedtText(null, true));
    try { const r = await api(pfad + '?vorschau=1', { methode: 'PUT', daten: { ziel: neu } }); if (ziel() === neu) zeigen(r); }
    catch (e) { if (ziel() === neu) zeigen(e.daten && e.daten.fehler || {}, e); }
  };
  wahl.querySelector('select').addEventListener('change', zeige);
  const { knopfS } = formDialog({ titel: T.einst.zuo.aendernTitel, unter: `${T.einst.zuo.arten[z.art]} ${z.nummer_voll ? nummerEl(z.nummer_voll, z.nummer).textContent : z.nummer}`, inhalt: [wahl, vorschau], speichernText: T.einst.zuo.aendernSpeichern,
    speichern: async () => {
      if (ziel() === (z.ziel || null)) return T.ein.keineAenderung;
      try {
        const r = await api(pfad, { methode: 'PUT', daten: { ziel: ziel(), trotzdem: gesagt === ziel() } });
        return T.einst.zuo.geaendert(r.belege || 0, r.buchungen || 0);
      } catch (e) {
        if (e.grund === 'zuordnung_hat_folgen') { zeigen(e.daten.fehler, e); return false; }
        throw e;
      }
    } });
  zeige();
}
function folgenEl(r, e) {
  const h = r.hindernisse || [];
  const link = id => el('a', { href: adresse('kaeufe', '', { k: String(id), sel: '', p: '', t: 'pruefen' }) }, T.akt.buchungNr(id));
  return el('div', null,
    e && !h.length ? el('p', { class: 'fehlertext klein' }, fehlerText(e)) : el('p', null, T.einst.zuo.folgen(r.belege || 0, r.buchungen || 0)),
    h.length ? hinweis('', 'ca', T.meldung.hinweis, [el('b', null, T.einst.zuo.hindernisTitel),
      el('ul', { class: 'merkmale' }, h.map(x => el('li', null, link(x.buchung_id), ': ', T.einst.zuo.hindernis[x.grund] || x.grund))),
      el('p', { class: 'muted klein' }, r.trotzdem_moeglich ? T.einst.zuo.trotzdemHilfe : T.einst.zuo.erstAendern)]) : null);
}
async function stapelListe(box) {
  try {
    const { stapel } = await liste('/api/import/stapel');
    if (!stapel.length) { ersetze(box, leereAnsicht('klein', { satz: T.einst.keineStapel })); return; }
    ersetze(box, el('table', { class: 't schmal', 'aria-labelledby': 'h-stapel' }, el('tbody', null, stapel.map(s => el('tr', null,
      el('th', { scope: 'row' }, T.einst.formate[s.format] || s.format, el('span', { class: 'sub' }, s.zurueckgenommen ? T.einst.zurueckAm(zeitpunkt(s.zurueckgenommen)) : T.einst.stapelText(s.buchungen, s.aktiv))),
      el('td', { class: 'n' }, zeitpunkt(s.erstellt)),
      el('td', { class: 'n' }, s.zurueckgenommen ? null : knopf(T.einst.stapelZurueck + ' …', { class: 'knopf leise mini', 'data-schreibt': '', onclick: () => stapelDialog(s) })))))));
  } catch (e) { ersetze(box, ladeFehler(T.laden.stapel, e, () => stapelListe(box))); }
}
function stapelDialog(s) {
  rueckfrage({ frage: T.einst.stapelZurueckTitel, gegenstand: T.einst.stapelGegenstand(T.einst.formate[s.format] || s.format, zeitpunkt(s.erstellt)), folge: T.einst.stapelZurueckText(s.aktiv), zurueck: T.einst.stapelZurueckZurueck, grund: true,
    wartet: T.wartet.zuruecknehmen,
    tun: async fd => {
      try { await api(`/api/import/stapel/${s.id}`, { methode: 'DELETE', daten: { grund: fd.get('grund') || '' } }); }
      catch (e) {
        const h = e.daten && e.daten.fehler && e.daten.fehler.hindernisse;
        if (e.grund === 'stapel_hindernisse' && h) { e.text = T.einst.hindernisse(h.map(x => '#' + x.buchung_id + ' ' + (T.einst.hindernis[x.hindernis] || x.hindernis)).join(', ')); e.code = 'x'; }
        throw e;
      }
      return T.einst.stapelZurueckFertig;
    } });
}
