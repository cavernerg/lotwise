// Benachrichtigungen: Bereich der Einstellungen (einstellungenTeil; auch #/meldungen führt dorthin): Regeln (auch aus
// dem Zusammenhang: meldenKnopf), Empfänger (im Code Meldewege: Auswahl des Dienstes, Testnachricht), Nachtruhe, Kurse tagsüber, Verlauf,
// für Verwalter die erlaubten eigenen Server (Routen in api_formate.md 17). Die Adresse eines Meldewegs kommt nie in den
// Browser zurück; Ändern heißt neu eingeben. Nichts wird im Browser gespeichert.
import { erkl } from '../ui/erklaerung.js';
import { el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { STATUS } from '../daten.js';
import { datum, zahlText, zeitpunkt } from '../format.js';
import { adresse, seitenLink } from '../zustand.js';
import { selbstAdresse } from '../ui/beleg.js';
import { T } from '../texte.js';
import { abschnitt, haken, hinweis, knopf, laedtBaender, leereAnsicht, marke, nachtragen } from '../ui/bausteine.js';
import { fehlerAmKnopf, auswahl, fehlerBand, ladeFehler, option, optionen, textFeld, zahlFeld } from '../ui/felder.js';
import { schalter } from '../ui/schalter.js';
import { feldFehler, leerPruefen, warten, zahlPruefen } from '../ui/maske.js';
import { fehlerText, felderMarkieren } from '../ui/meldung.js';
import { formDialog, neuLaden, rueckfrage, zurueckholen } from './aktionen.js';
import { kurseTagRegeln, kurseTagTafel, satz as satzP } from './kurse_tag.js';
import { senden, sendeKnopf } from '../ui/senden.js';
import { zeilenMenue } from '../ui/menue.js';
import { kopf } from '../ui/rahmen.js';

const M = () => T.meldungen;
const STUFEN = ['prozente', 'betraege', 'hinweis'];
const ZUSTAND_ART = { ok: 'ok', gestoert: 'fe', zugang_neu: 'fe', aus: 'ne' };
const REGEL_ART = { scharf: 'ok', ausgeloest: 'ca', pausiert: 'ne', erledigt: 'ne', ruht: 'ne', verwaist: 'fe' };

// Fehler einer Meldungs-Route in Worten (Ziel nicht erlaubt mit Grund, fehlende Felder mit ihren Namen)
function fehlerWorte(e) {
  if (e && e.code === 'ziel_nicht_erlaubt') return abgelehnterServer(e) ? M().serverWeitergeben(abgelehnterServer(e) + (ohneTls(e) ? ' ohne-tls' : ''), e.grund) : M().zielGrund[e.grund] || M().zielGrund.schema;
  if (e && e.code === 'ungueltig' && Object.keys(e.felder || {}).length) return M().feldFehler(Object.keys(e.felder).map(f => M().feld[f] || M().allgFeld[f] || f).join(', '));
  return fehlerText(e);
}
// Eintrag der Liste erlaubter Server, der das abgelehnte Ziel erlauben würde („Name:Port Dienst“), sonst null
const abgelehnterServer = e => (e && e.code === 'ziel_nicht_erlaubt' && e.daten && e.daten.fehler && e.daten.fehler.server) || null;
// Die abgelehnte Adresse ist unverschlüsselt (http://, Mail ohne TLS)
const ohneTls = e => !!(e.daten && e.daten.fehler && e.daten.fehler.ohne_tls);
const mitWorten = async fn => { try { return await fn(); } catch (e) { throw Object.assign(e, { code: 'x', text: fehlerWorte(e), unklar: false }); } };

const neuZeichnen = () => window.dispatchEvent(new HashChangeEvent('hashchange'));
// Angefangene, noch nicht gespeicherte Eingaben (Ruhezeit, Serverliste) überstehen das Neuzeichnen nach einer anderen Aktion
let angefangen = [];
export function angefangenMerken() {
  const alt = document.getElementById('meldungenInhalt');
  if (!alt) angefangen = [];
  else if (alt.dataset.fertig) angefangen = [...alt.querySelectorAll('[data-geaendert]')].map(x => ({ name: x.name, wert: x.value, an: x.checked }));
}
function angefangenZurueck(box) {
  for (const { name, wert, an } of angefangen) {
    const x = box.querySelector(`[name="${name}"]`);
    if (!x) continue;
    if (x.type === 'checkbox') x.checked = an; else x.value = wert;
    x.dataset.geaendert = '1';
    if (x.closest('details')) x.closest('details').open = true;
  }
}

const gescheitert = (box, e) => ersetze(box, e.status === 404 ? abschnitt('h-aus', M().ausTitel, null, satzP(M().aus)) : ladeFehler(T.laden.meldungen, e, () => einstellungenTeil(box)));

// Bereich „Benachrichtigungen“ der Einstellungen
export const einstellungenTeil = box => teilLaden(box).catch(e => gescheitert(box, e));
async function teilLaden(box) {
  const [d, v] = await Promise.all([api('/api/meldungen'), api('/api/meldungen/verlauf?seite=1')]);
  const srv = d.verwalter ? await api('/api/meldungen/server').catch(() => null) : null;
  const gestoert = d.meldewege.filter(w => w.zustand === 'gestoert' || w.zustand === 'zugang_neu'), verlauf = el('div'), neu = !d.meldewege.length && !d.regeln.length;
  ersetze(box,
    gestoert.length ? el('div', { class: 'meldungen-band', role: 'alert' }, gestoert.map(w => el('p', null, el('mark', null, M().gestoertBand(w.name)), ' ', M().gestoertRat, ' ', testKnopf(w, 'band-')))) : null,
    d.verwalter && d.liste_unlesbar ? el('div', { class: 'fehlerband liste-unlesbar', role: 'alert' }, haken('fe', M().listeTitel), el('span', null, M().listeUnlesbar)) : null,
    neu ? leereAnsicht('anfang', { titel: erkl(M().leerTitel, M().leer), satz: M().leerText, titelId: 'h-wege', knoepfe: [wegKnopf(d, 'haupt')] }) : null,
    regelnTafel(d), neu ? null : wegeTafel(d), pauseTafel(d.einstellungen), ruheTafel(d.einstellungen), kurseTagTafel(), abschnitt('h-verlauf', M().verlaufTitel, null, verlauf), srv ? serverTafel(srv) : null);
  verlaufZeigen(verlauf, v);
  if (d.regeln.length) kurseTagRegeln(box);
  angefangenZurueck(box); box.dataset.fertig = '1';
}

// --- Meldewege ---
const testFehler = new Map();   // Meldeweg → Grund der letzten gescheiterten Testmeldung; steht an der Zeile, bis eine ankommt
const testKnopf = (w, k = '') => sendeKnopf(M().test, M().testLaeuft, async () => { const text = await testmeldung(w); return { text: testFehler.has(w.id) ? null : text, danach: neuZeichnen }; }, { class: 'knopf leise mini', 'data-k': k + 'test-' + w.id, worte: testWorte });
const wegKnopf = (d, art) => knopf(M().wegNeu, { id: 'wegNeu', 'data-schreibt': '', onclick: () => wegDialog(d) }, art);
function wegeTafel(d) {
  const zeile = w => el('li', { class: 'meldeweg', 'data-weg': String(w.id) },
    el('span', { class: 'bn-text' }, el('b', null, w.name), ' ', marke(ZUSTAND_ART[w.zustand] || 'ne', M().zustand[w.zustand] || w.zustand),
      el('span', { class: 'es-zusatz' }, w.anzeige + ', ' + M().stufe[w.stufe] + (w.zuletzt_ok ? ', ' + M().zuletztOk(zeitpunkt(w.zuletzt_ok)) : '')),
      testFehler.has(w.id) ? el('span', { class: 'fehlertext block test-fehler', role: 'alert' }, M().testFehler(testFehler.get(w.id))) : null),
    el('span', { class: 'knopfreihe' }, testKnopf(w), zeilenMenue(w.name, 'weg-' + w.id, [
      [M().bearbeiten, () => wegDialog(d, w)], [M().loeschen + ' …', () => wegLoeschen(w)]])));
  return abschnitt('h-wege', M().wegeTitel, M().wegeUnter,
    d.meldewege.length ? el('ul', { class: 'bn-liste' }, d.meldewege.map(zeile)) : null, el('div', { class: 'knopfreihe' }, wegKnopf(d, d.meldewege.length ? '' : 'haupt')));
}

// Sendet eine Testmeldung und gibt in Worten zurück, was daraus wurde
async function testmeldung(w) {
  const r = await sende('/api/meldungen/wege/' + w.id + '/test', {});
  if (r.ok) { testFehler.delete(w.id); return M().testOk; }
  const grund = M().fehler[r.fehler] || M().fehler.dienst_fehler;
  testFehler.set(w.id, grund);
  return grund;
}
const testWorte = e => e.status === 429 ? M().testZuOft : fehlerWorte(e);

function wegLoeschen(w) {
  rueckfrage({ frage: M().wegLoeschenTitel, gegenstand: w.name, folge: M().wegLoeschenFolge, zurueck: M().wegLoeschenZurueck, bleibt: M().loeschText, wartet: T.wartet.loeschen,
    tun: async () => { await mitWorten(() => api('/api/meldungen/wege/' + w.id, { methode: 'DELETE' })); return M().geloescht; } });
}
// Eine Regel kommt mit allem zurück, was sie sich gemerkt hat (schon gemeldet, Ausgangswert): darum ohne Rückfrage
const regelLoeschen = (k, r) => senden(k, T.wartet.loeschen, async () => {
  await api('/api/meldungen/regeln/' + r.id, { methode: 'DELETE' });
  return { text: M().regelGeloescht, rueck: zurueckholen(() => mitWorten(() => sende(`/api/meldungen/regeln/${r.id}/wieder`, {}))), danach: neuLaden };
}, { worte: fehlerWorte });

// Assistent: Dienst wählen; erst danach erscheinen seine Felder, jedes mit Hilfe, Stufe mit Erklärsatz (Vorgabe angekreuzt),
// Testmeldung. Bearbeiten: dieselben Felder leer (die Adresse kommt nie zurück); leer lassen heißt, die Zugangsdaten bleiben.
// nachRegel: zweiter Schritt nach dem Anlegen einer Regel ohne Empfänger; die Regel ist da schon gespeichert
function wegDialog(d, w = null, nachRegel = false) {
  const dienste = Object.fromEntries(d.dienste.map(x => [x.dienst, x]));
  const felder = el('div', { class: 'meldeweg-felder' });
  const folge = Object.keys(M().dienstSatz), platz = x => (folge.indexOf(x.dienst) + 1) || 99;
  const dienstWahl = w ? null : optionen(M().wohin, [...d.dienste].sort((a, b) => platz(a) - platz(b)).map(x =>
    option(el('input', { type: 'radio', name: 'dienst', value: x.dienst }), M().dienst[x.dienst] || x.dienst, M().dienstSatz[x.dienst])), { stumm: true });
  // Je Dienst behalten, was schon eingetragen ist: Wer den Dienst wechselt und zurückkommt, tippt sein Token nicht noch einmal
  let akt = null, eingetragen = {};
  const zeigen = dienst => {
    if (akt) eingetragen[akt] = Object.fromEntries([...felder.querySelectorAll('input')].map(x => [x.name, x.value]));
    akt = dienst;
    ersetze(felder, M().dienstHilfe[dienst] ? el('details', { class: 'auf' }, el('summary', null, M().angabenWoher), M().dienstHilfe[dienst].map(x => el('p', { class: 'hilfe' }, x))) : null,
      dienstes(dienst).felder.map(f => el('div', null, textFeld('f_' + f.name, [feldName(dienst, f.name), f.pflicht || w ? null : ' ' + M().freiwillig],
        { placeholder: w ? M().gespeichertPlatz : null, type: f.geheim ? 'password' : 'text', autocomplete: f.geheim ? 'new-password' : 'off', spellcheck: 'false' }),
        f.name === 'thema' ? el('p', { class: 'hilfe', 'data-satz': 'warnung' }, M().themaWarnung) : null)),
      w ? el('p', { class: 'hilfe' }, M().leerBehaelt) : null,
      dienst === 'apprise' || dienstes(dienst).felder.some(f => f.art === 'server') ? el('p', { class: 'hilfe eigener-server' }, (d.verwalter ? M().eigenerServerVerwalter : M().eigenerServer) + ' ' + M().serverListe(d.server.join(', ') || M().keineServer)) : null);
    for (const [name, wert] of Object.entries(eingetragen[dienst] || {})) if (wert) { const x = felder.querySelector(`[name="${name}"]`); x.value = wert; x.dataset.getippt = '1'; }
  };
  const dienstes = x => dienste[x] || { felder: [] };
  const feldName = (dienst, n) => { const t = (M().feldHilfe[dienst] || {})[n] || M().feldHilfe[n], name = M().feld[n] || n; return t ? erkl(name, t) : name; };
  if (w) zeigen(w.dienst);
  const stufen = optionen(M().stufeTitel, STUFEN.map((s, i) => option(el('input', { type: 'radio', name: 'stufe', value: s, checked: (w ? w.stufe : STUFEN[0]) === s }), M().stufe[s], M().stufeSatz[s], !i)));
  // Verwalter erlauben einen abgelehnten eigenen Server gleich hier; der Dialog bleibt offen, die Eingaben bleiben stehen.
  // Ohne TLS und ohne Zertifikatsprüfung sind eigene Haken, Vorgabe aus.
  const erlauben = e => {
    const eintrag = abgelehnterServer(e);
    const angabe = (name, text, satz) => option(el('input', { type: 'checkbox', 'data-angabe': name }), text, satz);
    const angaben = [angabe('ohne_tls', M().ohneTls, M().ohneTlsSatz), angabe('zertifikat_ungeprueft', M().ungeprueft, M().ungeprueftSatz)];
    const knopfE = knopf(M().serverErlauben, { 'data-schreibt': '', onclick: async () => {
      if (knopfE.getAttribute('aria-disabled')) return;
      warten(knopfE, T.wartet.speichern);
      try { listeZeigen(await sende('/api/meldungen/server', { server: eintrag, ...Object.fromEntries(angaben.map(a => a.querySelector('input')).map(x => [x.dataset.angabe, x.checked])) }), eintrag); dlg.form.requestSubmit(); }
      catch (x) { ersetze(dlg.band, fehlerBand(x.code === 'liste_unlesbar' ? M().listeUnlesbar : fehlerText(x))); }
    } });
    const [server, fuer] = eintrag.split(' ');
    ersetze(dlg.band, el('div', { class: 'feldgruppe frage server-erlauben', role: 'alert' }, el('p', null, el('b', null, e.grund === 'tls' ? M().serverFrageTls(server) : M().serverFrage(server))),
      el('p', { class: 'hilfe', 'data-satz': 'folge' }, M().serverFolge(M().dienst[fuer] || fuer)), ohneTls(e) ? el('p', { class: 'hilfe', 'data-satz': 'warnung' }, M().adresseOhneTls) : null, angaben, el('div', { class: 'knopfreihe' }, knopfE)));
    knopfE.scrollIntoView({ block: 'center' });
  };
  const speichernOderErlauben = async fn => {
    try { return await fn(); } catch (e) {
      if (!d.verwalter || !abgelehnterServer(e)) return mitWorten(() => { throw e; });
      erlauben(e);
      return null;
    }
  };
  const name = textFeld('name', M().wegName, { value: w ? w.name : '', autocomplete: 'off' });
  const rest = el('div', { class: 'felder-box', hidden: !w }, felder, name, stufen,
    w ? el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'aktiv', checked: w.aktiv }), M().aktiv) : null,
    el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'testen', checked: !w }), M().testDanach));
  const erst = dienstWahl ? el('p', { class: 'hilfe', id: 'erstDienst' }, M().dienstFehlt) : null;
  if (dienstWahl) dienstWahl.addEventListener('change', e => {
    dlg.knopfS.disabled = false; dlg.knopfS.setAttribute('aria-describedby', 'esFehlt'); erst.hidden = true;
    const n = name.querySelector('input'), frei = n.value === n.defaultValue;
    ersetze(dlg.band); zeigen(e.target.value); rest.hidden = false;
    if (frei) n.value = n.defaultValue = M().dienst[e.target.value] || '';   // Vorschlag; ein eigener Name bleibt
    felder.scrollIntoView({ block: 'nearest' });
  });
  const dlg = formDialog({ titel: w ? M().bearbeitenTitel : M().wegNeu, unter: w ? w.name + ', ' + w.anzeige : nachRegel ? M().wegNachRegel : M().wegUnter, breit: true,
    inhalt: [dienstWahl, erst, rest], abbrechenText: nachRegel ? M().spaeter : undefined,
    speichernText: M().wegSpeichern, feldnamen: Object.fromEntries(d.dienste.flatMap(x => x.felder).map(x => [x.name, 'f_' + x.name])),
    pruefen: fd => {
      const dienst = w ? w.dienst : fd.get('dienst');
      if (!dienst) return [{ feld: 'dienst', name: M().allgFeld.dienst, satz: M().dienstFehlt }];
      // Beim Ändern bleiben die Zugangsdaten, solange alle Felder leer sind; sonst ersetzt der Server sie im Ganzen
      const f = dienstes(dienst).felder, noetig = w && !f.some(x => String(fd.get('f_' + x.name) || '').trim()) ? [] : f.filter(x => x.pflicht);
      return [...noetig.flatMap(x => leerPruefen(fd, 'f_' + x.name, T.feldPflichtAllg(M().feld[x.name] || x.name))), ...leerPruefen(fd, 'name', T.feldPflicht.name)];
    },
    speichern: async fd => {
      const dienst = w ? w.dienst : fd.get('dienst'), f = {};
      for (const x of dienstes(dienst).felder) { const v = String(fd.get('f_' + x.name) || '').trim(); if (v) f[x.name] = v; }
      const daten = { name: String(fd.get('name') || '').trim(), stufe: fd.get('stufe') };
      let r;
      if (w) r = await speichernOderErlauben(() => sende('/api/meldungen/wege/' + w.id, { ...daten, aktiv: !!fd.get('aktiv'), ...(Object.keys(f).length ? { felder: f } : {}) }, 'PUT'));
      else r = await speichernOderErlauben(() => sende('/api/meldungen/wege', { ...daten, dienst, felder: f }));
      if (!r) return false;
      if (Object.keys(f).length) testFehler.delete(r.meldeweg.id);
      return (w ? M().gespeichert : M().wegAngelegt) + (fd.get('testen') ? ' ' + await testmeldung(r.meldeweg).catch(testWorte) : '');
    } });
  if (erst) { dlg.knopfS.disabled = true; dlg.knopfS.setAttribute('aria-describedby', erst.id); }
  // Geschlossen, gespeichert oder nicht: Zugangsdaten stehen auch im unsichtbaren Fenster in keinem Feld mehr
  dlg.dlg.addEventListener('close', () => { eingetragen = {}; akt = null; for (const x of felder.querySelectorAll('input')) x.value = ''; }, { once: true });
  dlg.form.addEventListener('input', ev => { if (!ev.target.closest('.server-erlauben') && dlg.band.querySelector('.server-erlauben')) ersetze(dlg.band); });   // die Frage gilt genau dem abgelehnten Server
}

// --- Regeln ---
// Zahlen und Tage der Parameter für den Satz (Marke mit Währung, Prozent ohne überflüssige Nullen)
const satz = r => {
  const p = r.parameter || {}, w = p.waehrung === 'EUR' ? '€' : p.waehrung;
  const wert = p.wert == null ? null : p.einheit === 'eur' ? zahlText(p.wert) + ' €' : zahlText(p.wert, 0) + ' %';
  return (M().satz[r.art] || M().satz.andere)({ ...p, wert, marke: p.marke == null ? null : zahlText(p.marke) + ' ' + w, prozent: p.prozent == null ? null : zahlText(p.prozent, 0), datum: p.datum ? datum(p.datum) : null });
};
// Eine Rückkehr zum Einstand wartet, bis der Gewinn einmal darunter lag (ausgeloest ohne Meldung): für den Leser „wartet“
const regelZustand = r => r.zustand === 'ausgeloest' && !r.ausloesungen ? 'scharf' : r.zustand;
function regelnTafel(d) {
  const wegName = id => (d.meldewege.find(w => w.id === id) || {}).name || '?';
  const eintraege = r => [[M().bearbeiten, () => regelAendern(d, r)],
    ...(r.zustand === 'pausiert' ? [[M().weiter, k => regelSetzen(k, r, { pause: null }, M().weiterFertig)]]
      : r.zustand === 'verwaist' ? [] : [[M().pause1d, k => regelSetzen(k, r, { pause: '1d' }, M().pausiert)], [M().pause1w, k => regelSetzen(k, r, { pause: '1w' }, M().pausiert)]]),
    r.zustand === 'erledigt' ? [M().scharf, k => regelSetzen(k, r, { scharf: true }, M().weiterFertig)] : null,
    [M().loeschen, k => regelLoeschen(k, r)]];
  const zeile = r => el('li', { class: 'regel', 'data-regel': String(r.id) },
    el('span', { class: 'bn-text' }, el('b', null, r.name || M().wenn(satz(r))), ' ', marke(REGEL_ART[regelZustand(r)] || 'ne', M().regelZustand[regelZustand(r)] || r.zustand),
      el('span', { class: 'es-zusatz' }, [r.name ? M().wenn(satz(r)) : null, r.wege.length ? M().nurWege(r.wege.map(wegName).join(', ')) : M().alleWege,
        r.zustand === 'pausiert' && r.pause_bis ? M().pausiertBis(zeitpunkt(r.pause_bis)) : null, r.ausloesungen ? M().schonGemeldet(r.ausloesungen) : null,
        r.einmalig ? M().einmaligKurz : null, r.zustand === 'ruht' ? M().ruht : null, r.zustand === 'verwaist' ? M().verwaist : null].filter(Boolean).join(', '))),
    zeilenMenue(r.name || M().wenn(satz(r)), 'regel-' + r.id, eintraege(r)));
  return abschnitt('h-regeln', M().regelnTitel, null, d.regeln.length ? null : leereAnsicht('klein', { satz: M().keineRegeln }),
    d.regeln.length && !d.meldewege.length ? nachtragen(M().ohneEmpfaenger, null, M().ohneEmpfaengerFolge, [knopf(M().wegNeu, { 'data-schreibt': '', onclick: () => wegDialog(d) })], { id: 'ohneEmpfaenger' }) : null,
    d.regeln.length ? el('ul', { class: 'bn-liste' }, d.regeln.map(zeile)) : null,
    el('div', { class: 'knopfreihe' }, knopf(M().regelNeu, { id: 'regelNeu', 'data-schreibt': '', onclick: e => { const k = e.currentTarget; regelDialog(d).catch(x => amKnopf(x, k)); } }, d.meldewege.length ? 'haupt' : '')));
}
// Ändern lassen sich Name und Empfänger; Anlass und Grenze gehören fest zur Regel (der Server merkt sich dazu, was schon gemeldet ist)
function regelAendern(d, r) {
  const { wege, gewaehlt, fehlt } = empfaengerWahl(d, r.wege);
  const dlg = formDialog({ titel: M().regelAendernTitel, unter: M().wenn(satz(r)), inhalt: [textFeld('name', M().regelName + ' ' + M().freiwillig, { value: r.name || '', autocomplete: 'off', maxlength: '80' }), wege, el('p', { class: 'hilfe' }, M().regelAendernHilfe)],
    speichernText: M().regelSpeichern, feldnamen: { wege: 'weg' }, pruefen: fehlt,
    speichern: async fd => {
      await mitWorten(() => sende('/api/meldungen/regeln/' + r.id, { name: String(fd.get('name') || '').trim() || null, ...(wege ? { wege: gewaehlt(fd) } : {}) }, 'PUT'));
      return M().gespeichert;
    } });
  dlg.form.addEventListener('input', ev => { if (ev.target.name === 'wem') wege.zeigen(ev.target.value); });
}
// Wer die Nachricht bekommt: alle oder bestimmte; bei höchstens einem Empfänger gibt es nichts zu wählen
function empfaengerWahl(d, vorher = []) {
  const wahlWege = el('div', { class: 'weg-wahl', hidden: !vorher.length }, d.meldewege.map(w => el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'weg', value: String(w.id), checked: vorher.includes(w.id) }), w.name + ' (' + M().stufe[w.stufe] + (w.zustand === 'ok' ? '' : ', ' + M().zustand[w.zustand]) + ')')));
  const wem = (wert, text, vorgabe) => option(el('input', { type: 'radio', name: 'wem', value: wert, checked: (wert === 'auswahl') === !!vorher.length }), text, null, vorgabe);
  const wege = d.meldewege.length > 1 ? optionen(M().regelWege, [wem('alle', M().anAlle, true), wem('auswahl', M().anBestimmte), wahlWege]) : null;
  if (wege) wege.zeigen = wert => { wahlWege.hidden = wert !== 'auswahl'; };
  const gewaehlt = fd => fd.get('wem') === 'auswahl' ? fd.getAll('weg').map(Number) : [];
  const fehlt = fd => fd.get('wem') === 'auswahl' && !gewaehlt(fd).length ? [{ feld: 'weg', name: M().allgFeld.wege, satz: M().wegFehlt }] : [];
  return { wege, gewaehlt, fehlt };
}
const amKnopf = (e, k) => fehlerAmKnopf(Object.assign(e, { code: 'x', text: fehlerWorte(e), unklar: false }), k);
const regelSetzen = (k, r, daten, text) => senden(k, T.wartet.speichern, async () => { await sende('/api/meldungen/regeln/' + r.id, daten, 'PUT'); return { text, danach: neuZeichnen }; }, { worte: fehlerWorte });
// Aus dem Zusammenhang (Knopf „Benachrichtigen, wenn …“, laden.js)
export async function meldenBei(vor) {
  try { await regelDialog(await api('/api/meldungen'), vor); } catch (e) { amKnopf(e); }
}

// Regel anlegen: Anlass, worauf er sich bezieht (Papier, Depot oder alles, wo es etwas zu wählen gibt), Felder der Art, zugeklappt
// Abstand und eigener Name, Empfänger (nur bei mehreren zu wählen), Vorschau in der Stufe jedes Empfängers. Vorgaben der Felder
// (Marke = letzter Schlusskurs) kommen vom Server, solange niemand etwas einträgt. Gibt es noch keinen Empfänger, ist die Regel
// gespeichert, und danach kommt der Schritt „Wohin sollen wir schreiben?“.
async function regelDialog(d, vor = {}) {
  const arten = vor.arten ? vor.arten.map(x => d.arten.find(a => a.art === x)).filter(Boolean) : d.arten, ziele = Object.fromEntries(arten.map(a => [a.art, a.ziele]));
  const waehlbar = x => !vor.ziel && arten.some(a => a.ziele.includes(x));
  const papiere = waehlbar('papier') ? (await api('/api/papiere')).papiere.filter(p => p.bestand > 0).sort((a, b) => a.name.localeCompare(b.name, 'de')) : [];
  const depots = waehlbar('depot') ? (await api('/api/depots')).depots : [];
  const vorschau = el('div', { class: 'vorschau', 'aria-live': 'polite' }), felder = el('div', { class: 'regel-felder' });
  const { wege, gewaehlt, fehlt } = empfaengerWahl(d);
  const gruppen = [...new Set(arten.map(a => a.gruppe))];
  const wahl = el('div', { role: 'group', 'aria-label': M().artWahl }, gruppen.map(g => optionen(gruppen.length > 1 ? M().gruppe[g] || g : M().artWahl,
    arten.filter(a => a.gruppe === g).map(a => option(el('input', { type: 'radio', name: 'art', value: a.art, checked: a === arten[0] }), M().satz[a.art]({}))), { stumm: gruppen.length < 2 })));
  let art = null, zahlen = {}, einheit = null, lauf = 0, uhr = 0;
  const zahl = (name, label, stellen, geld = false) => {
    const f = zahlen[name] = zahlFeld({ name, art: stellen, label, pflicht: true, geld });
    f.input.addEventListener('input', () => { f.selbst = true; });
    return f.knoten;
  };
  // Felder einer Gewinnregel; Art der Grenze und Einheit bestimmen, welche Zahlen es gibt
  const gewinnFelder = el('div', { class: 'gewinn-felder' }), genauer = el('div', { class: 'gewinn-felder' });
  const abstand = (label, hilfe) => ersetze(genauer, zahl('abstand', erkl(label, hilfe), 'betrag'));
  const gewinnBauen = (fall, ein) => {
    zahlen = {};
    ersetze(gewinnFelder, auswahl('fall', erkl(M().fallWahl, M().gewinnHilfe), [['ab', M().fall.ab], ['einstand', M().fall.einstand]], fall),
      fall === 'ab' ? el('div', { class: 'zwei' }, auswahl('einheit', M().gewinnEinheit, [['prozent', M().inProzent], ['eur', M().inEuro]], ein), zahl('wert', M().gewinnAb(ein === 'eur' ? '€' : '%'), 'betrag', ein === 'eur')) : null);
    abstand(fall === 'ab' && ein === 'eur' ? M().abstandBetrag : M().abstandPunkte, fall === 'ab' ? M().abstandHilfeWert : M().abstandHilfeEinstand);
    return gewinnFelder;
  };
  const bauen = neu => {
    art = neu; zahlen = {}; einheit = null; ersetze(genauer);
    const z = ziele[art], alles = z.includes('alle'), mitDepot = z.includes('depot');
    ersetze(felder,
      !vor.ziel && (z.includes('papier') || (mitDepot && depots.length > 1)) ? auswahl('papier', mitDepot ? M().worauf : M().papierWahl, [...(alles ? [['', mitDepot ? M().allesZusammen : M().allePapiere]] : []),
        ...(mitDepot ? depots.map(x => ['depot:' + x.id, M().depot(x.name || x.id)]) : []), ...(z.includes('papier') ? papiere.map(p => [p.isin, p.name]) : [])], alles ? '' : (papiere[0] || {}).isin) : null,
      !vor.ziel && !alles && z.includes('papier') && !papiere.length ? el('p', { class: 'hilfe' }, M().keinPapier) : null,
      art === 'gewinn' ? gewinnBauen('ab', 'prozent') : null,
      art === 'depot_hoch' ? el('p', { class: 'hilfe' }, erkl(M().hochHilfe, M().entwicklungHilfe)) : null,
      art === 'depot_rueckgang' || art === 'depot_anteil' ? zahl('prozent', art === 'depot_anteil' ? M().prozentAnteil : erkl(M().prozentHoch, M().entwicklungHilfe), 'betrag') : null,
      art === 'rueckblick' ? auswahl('zeitraum', M().zeitraumWahl, [['monat', M().zeitraum.monat], ['quartal', M().zeitraum.quartal]], 'monat') : null,
      art === 'kurs_marke' ? [el('div', { class: 'zwei' }, auswahl('richtung', M().richtungWahl, [['ueber', M().richtung.ueber], ['unter', M().richtung.unter]], 'ueber'), zahl('marke', M().marke, 'kurs')),
        einheit = auswahl('einheit', M().einheitWahl, [['handel', ''], ['eur', M().inEuro]], 'handel')] : null,
      art === 'kurs_tag' ? zahl('prozent', M().prozentTag, 'betrag') : null,
      art === 'kurs_hoch_abstand' ? zahl('prozent', M().prozentHoch, 'betrag') : null,
      art === 'gewinn' || art.startsWith('depot_') || (art.startsWith('kurs_') && z.includes('papier')) ? el('p', { class: 'hilfe' }, M().kursHilfe) : null,
      arten.find(a => a.art === art).einmalig ? el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: 'einmalig' }), M().einmalig) : null);
    if (art === 'depot_hoch') abstand(M().abstandHoch, M().abstandHilfeWert);
    else if (art === 'kurs_marke') abstand(M().abstandMarke, M().abstandHilfe);
    else if (art === 'kurs_hoch_abstand') abstand(M().abstandPunkte, M().abstandHilfe);
    else if (art === 'depot_rueckgang' || art === 'depot_anteil') abstand(M().abstandPunkte, M().abstandHilfeWert);
    if (einheit) einheit.hidden = true;
  };
  // alles: jedes Feld, wie es dasteht (Speichern); sonst nur, was jemand eingetragen hat
  const anfrage = (form, alles) => {
    const fd = new FormData(form), wahl = fd.get('papier') || '', parameter = {};
    if (art === 'gewinn') { parameter.fall = fd.get('fall'); if (fd.get('einheit')) parameter.einheit = fd.get('einheit'); }
    if (art === 'rueckblick') parameter.zeitraum = fd.get('zeitraum');
    if (art === 'kurs_marke') { parameter.richtung = fd.get('richtung'); parameter.einheit = fd.get('einheit'); }
    for (const [name, f] of Object.entries(zahlen)) if ((alles || f.selbst) && f.wert() != null) parameter[name] = f.wert();
    return { art, name: String(fd.get('name') || '').trim() || null, parameter,
      ...(vor.ziel ? { ziel: vor.ziel, ziel_id: vor.ziel_id } : wahl.startsWith('depot:') ? { ziel: 'depot', ziel_id: wahl.slice(6) } : wahl ? { ziel: 'papier', ziel_id: wahl } : {}) };
  };
  const zeigen = async form => {
    const nr = ++lauf, gew = gewaehlt(new FormData(form));
    const an = gew.length ? d.meldewege.filter(w => gew.includes(w.id)) : d.meldewege.filter(w => w.aktiv);
    try {
      const r = await sende('/api/meldungen/vorschau', anfrage(form));
      if (nr !== lauf) return;                       // inzwischen wurde etwas anderes gewählt
      for (const [name, f] of Object.entries(zahlen)) if (!f.selbst && r.parameter[name] != null) {
        f.setze(r.parameter[name]);
        if (document.activeElement === f.input) f.input.select();   // wer schon im Feld steht, ersetzt die Vorgabe beim Tippen
      }
      if (einheit) {
        const w = r.parameter.waehrung, sel = einheit.querySelector('select');
        if (r.parameter.einheit === 'handel') { sel.value = 'handel'; sel.options[0].textContent = M().inWaehrung(w); einheit.hidden = w === 'EUR' || w === '%'; }
        zahlen.marke.knoten.querySelector('span').textContent = M().markeIn(w === 'EUR' ? '€' : w);
      }
      const ohne = !d.meldewege.length;               // noch kein Empfänger: Beispiel in der Vorgabe
      const stumm = d.einstellungen.aus ? M().allesIstAus : ohne || an.some(w => w.zustand === 'ok') ? null : M().keinWegBenutzt;
      ersetze(vorschau, stumm ? hinweis('', 'ca', T.meldung.hinweis, stumm) : null, ohne || an.length ? el('h3', null, M().vorschauTitel) : null, (ohne ? ['prozente'] : [...new Set(an.map(w => w.stufe))]).map(s => el('div', { class: 'vorschau-stufe' },
        ohne ? null : el('p', { class: 'klein muted' }, M().vorschauStufe(M().stufe[s], an.filter(w => w.stufe === s).map(w => w.name).join(', '))),
        el('p', null, el('b', null, r.vorschau[s].titel)), el('p', { class: 'vorschau-text' }, r.vorschau[s].text.split('\n')[0]))));
    } catch (e) { if (nr === lauf) ersetze(vorschau, el('p', { class: 'muted' }, fehlerWorte(e))); }
  };
  const mehr = el('details', { class: 'auf weitere' }, el('summary', null, M().genauer), genauer, textFeld('name', M().regelName + ' ' + M().freiwillig, { autocomplete: 'off', maxlength: '80' }));
  const dlg = formDialog({ titel: vor.titel || M().regelNeu, unter: [M().regelUnter[0], erkl(M().regelUnter[1], M().regelErkl), M().regelUnter[2]], breit: true,
    inhalt: [vor.fuer ? el('p', { class: 'bezug' }, M().bezug, el('b', null, vor.fuer)) : null, wahl, felder, wege, mehr, vorschau],
    speichernText: M().anlegen, nachher: d.meldewege.length ? undefined : () => wegDialog(d, null, true),
    feldnamen: { wege: 'weg', ziel_id: 'papier', ziel: 'papier' },
    pruefen: fd => [...Object.values(zahlen).filter(f => f.selbst || !f.lesen().leer).flatMap(f => zahlPruefen(f, undefined, T.ein.amFeldAllg)), ...fehlt(fd)],   // unberührt leer: die Vorgabe kommt noch
    speichern: async fd => {
      if (Object.values(zahlen).some(f => !f.selbst && f.lesen().leer)) { clearTimeout(uhr); await zeigen(dlg.form); }   // schneller als die Vorgaben des Servers
      const leer = Object.values(zahlen).filter(f => f.lesen().leer);
      if (leer.length) throw feldFehler(Object.fromEntries(leer.map(f => [f.input.name, T.ein.amFeldAllg])));
      await mitWorten(() => sende('/api/meldungen/regeln', { ...anfrage(dlg.form, true), wege: gewaehlt(fd), einmalig: !!fd.get('einmalig') }));
      return M().regelAngelegt;
    } });
  bauen(arten[0].art);
  dlg.form.addEventListener('input', ev => {
    if (ev.target.name === 'art') bauen(ev.target.value);
    if (ev.target.name === 'wem') wege.zeigen(ev.target.value);
    if (art === 'gewinn' && ['fall', 'einheit'].includes(ev.target.name)) {
      const fd = new FormData(dlg.form), name = ev.target.name;
      gewinnBauen(fd.get('fall'), fd.get('einheit') || 'prozent');
      gewinnFelder.querySelector(`select[name=${name}]`).focus();
    }
    clearTimeout(uhr);
    uhr = setTimeout(() => zeigen(dlg.form), ev.target.type === 'text' ? 300 : 0);
  });
  await zeigen(dlg.form);
}

// --- Pause: gilt sofort ---
const pauseTafel = e => abschnitt('h-pause', M().pauseTitel, M().pauseHilfe,
  schalter('aus', M().pausieren, e.aus, { 'data-schreibt': '' }, async aus => { await sende('/api/meldungen/einstellungen', { aus }, 'PUT'); return M().gespeichert; }));
// --- Ruhe und Bündeln ---
function ruheTafel(e) {
  const form = el('form', { class: 'ruhe', novalidate: true },
    el('div', { class: 'zwei' }, textFeld('ruhe_von', M().ruheVon, { type: 'time', value: e.ruhe_von, required: true }), textFeld('ruhe_bis', M().ruheBis, { type: 'time', value: e.ruhe_bis, required: true })),
    el('div', { class: 'zwei' }, textFeld('sammel_min', M().sammel, { type: 'number', min: '0', max: '120', value: String(e.sammel_min) }),
      textFeld('max_tag', M().maxTag, { type: 'number', min: '1', max: '1000', value: String(e.max_tag) })),
    el('div', { class: 'knopfreihe' }, el('button', { type: 'submit', class: 'knopf', 'data-schreibt': '' }, T.akt.speichern)));
  form.onsubmit = ev => { ev.preventDefault(); senden(form.querySelector('.knopfreihe button'), T.wartet.speichern, speichern, { worte: fehlerWorte }); };
  const speichern = async () => {
    const fd = new FormData(form), zahl = name => fd.get(name) === '' ? null : Number(fd.get(name));   // leer ist nicht 0
    try {
      await sende('/api/meldungen/einstellungen', { ruhe_von: fd.get('ruhe_von'), ruhe_bis: fd.get('ruhe_bis'), sammel_min: zahl('sammel_min'),
        max_tag: zahl('max_tag') }, 'PUT');
      for (const x of form.elements) { delete x.dataset.geaendert; if ('defaultValue' in x) x.defaultValue = x.value; }
      return M().gespeichert;
    } catch (err) { if (err.code === 'ungueltig') felderMarkieren(err.felder, form); throw err; }
  };
  return abschnitt('h-ruhe', M().ruheTitel, M().ruheHilfe, form);
}

// --- Verlauf ---
function zielLink(z) {
  if (!z) return null;
  const href = z.art === 'papier' ? seitenLink('papier', z.id) : z.art === 'abgleich' ? seitenLink('abgleich') : z.art === 'von_selbst' ? selbstAdresse()
    : z.art === 'buchung' ? adresse('kaeufe', '', { k: String(z.id) }) : z.art === 'dokument' ? adresse('belege', '', { t: 'alle' }) : seitenLink('belege');
  return el('a', { href }, M().zumZiel[z.art] || M().zumZiel.pruefpunkt);
}
function eintrag(m, einzeln = false) {
  const wege = m.wege.length ? m.wege.map(w => w.name + ': ' + (M().verfallen[w.grund] || M().wegZustand[w.zustand] || w.zustand)).join(', ')
    : m.zustand === 'ausgelassen' ? M().ausgelassen : M().ohneWeg;
  return el(einzeln ? 'div' : 'li', { class: 'verlauf-e' + (m.gelesen ? '' : ' neu'), 'data-meldung': String(m.id) },
    el('span', { class: 'muted klein' }, zeitpunkt(m.zeit)),
    el('span', null, el(einzeln ? 'h2' : 'b', null, einzeln ? m.titel : el('a', { href: '#/meldung/' + m.id }, m.titel)), m.verspaetet ? [' ', marke('ca', M().verspaetet)] : null,
      el('span', { class: 'block meldung-text' }, m.text), el('span', { class: 'muted klein block' }, wege), zielLink(m.ziel)));
}
function verlaufZeigen(box, v, seite = 1) {
  const blaettern = async n => {
    try { verlaufZeigen(box, await api('/api/meldungen/verlauf?seite=' + n), n); const h = document.getElementById('h-verlauf'); h.tabIndex = -1; h.focus(); }   // die neue Seite beginnt oben
    catch (e) { fehlerAmKnopf(e); }
  };
  ersetze(box, v.meldungen.length ? el('ul', { class: 'verlauf' }, v.meldungen.map(m => eintrag(m))) : leereAnsicht('klein', { satz: M().keinVerlauf }),
    v.seiten > 1 ? el('div', { class: 'knopfreihe' }, knopf(M().zurueck, { disabled: seite <= 1, onclick: () => blaettern(seite - 1) }, 'leise'),
      el('span', { class: 'muted klein' }, M().seiteVon(seite, v.seiten)), knopf(M().vor, { disabled: seite >= v.seiten, onclick: () => blaettern(seite + 1) }, 'leise')) : null);
}

// --- erlaubte eigene Server (nur Verwalter) ---
// Ein im Dialog erlaubter Server steht sofort auch in der Tafel: Gespeichert wird dort die ganze Liste, ohne ihn ginge er
// verloren. Angefangene Änderungen bleiben, der Eintrag kommt dazu.
function listeZeigen(r, eintrag) {
  const feld = document.querySelector('textarea[name=server]');
  if (!feld) return;
  const zeilen = feld.value.split('\n').map(x => x.trim()).filter(Boolean);
  const neu = r.server.find(x => (x + ' ').startsWith(eintrag + ' ')) || eintrag;                 // samt seinen Angaben (ohne-tls …)
  if (feld.value === feld.defaultValue) feld.value = feld.defaultValue = r.server.join('\n');
  else feld.value = [...zeilen.filter(x => !(x + ' ').startsWith(eintrag + ' ')), neu].join('\n');
}
function serverTafel(s) {
  const feld = el('textarea', { class: 'feld', name: 'server', rows: '3', spellcheck: 'false', 'aria-label': M().serverFeld, disabled: s.unlesbar }, s.server.join('\n'));
  const speichern = async () => {
    const r = await sende('/api/meldungen/server', { server: feld.value.split(/[\n,]+/).map(x => x.trim()).filter(Boolean) }, 'PUT');
    feld.value = feld.defaultValue = r.server.join('\n'); delete feld.dataset.geaendert;
    return M().gespeichert;
  };
  return el('section', { class: 'abschnitt meld-server', 'aria-labelledby': 'h-server' }, el('h2', { id: 'h-server' }, erkl(M().serverTitel, M().serverHilfe)), satzP(M().serverUnter + '.'),
    el('details', { class: 'auf', open: s.unlesbar }, el('summary', null, M().serverZeigen(s.server.length)), el('p', { class: 'hilfe' }, M().serverForm), el('label', null, el('span', null, M().serverFeld), feld),
    s.umgebung.length ? el('p', { class: 'muted klein' }, M().serverUmgebung(s.umgebung.join(', '))) : null,
    el('div', { class: 'knopfreihe' }, sendeKnopf(T.akt.speichern, T.wartet.speichern, speichern, { disabled: s.unlesbar, worte: e => e.code === 'ungueltig' ? M().serverFalsch : e.code === 'liste_unlesbar' ? M().listeUnlesbar : fehlerText(e) }))));
}

// --- Seite einer Meldung (#/meldung/<id>, Link aus der Nachricht) ---
export function meldungSeite(box, K, id) {
  const inhalt = el('div', { class: 'es-inhalt' }, laedtBaender());
  ersetze(box, kopf(T.seiten.meldung, ''), inhalt);
  api('/api/meldungen/verlauf/' + encodeURIComponent(id)).then(r => {
    ersetze(inhalt, el('section', { class: 'abschnitt' }, eintrag(r.meldung, true)), el('p', null, el('a', { href: seitenLink('einstellungen', 'benachrichtigungen') }, M().alleMeldungen)));
    // erneutes Zeichnen zählt nicht noch einmal
    if (!r.meldung.gelesen && STATUS && STATUS.meldungen && STATUS.meldungen.ungelesen) { STATUS.meldungen.ungelesen--; window.dispatchEvent(new Event('lotwise:glocke')); }
  }).catch(e => ersetze(inhalt, e.status === 404 ? abschnitt('h-weg', M().nichtGefunden, null, el('p', null, el('a', { href: seitenLink('einstellungen', 'benachrichtigungen') }, M().alleMeldungen)))
    : ladeFehler(T.laden.meldungen, e, () => meldungSeite(box, K, id))));
}
