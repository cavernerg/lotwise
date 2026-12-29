// Lotwise – Steuerung: Laden, Router, Zeichnen, Tasten, Darstellung, Beträge verbergen.
import { $, el, ersetze, ikon } from './dom.js';
import { abschiedBeachten, api, beiApi, mitlaufen, zurAnmeldung } from './api.js';
import { D, E, STATUS, allesLaden, ladeDepot, ladeStatus, ladenBeginnen, liste, papier } from './daten.js';
import { berechne, filtere, offeneRechnen } from './rechnen.js';
import { R, S, SPRUNG, adresse, beimWechsel, brauchtDepot, filterLesen, lesen, seitenLink, umziehen } from './zustand.js';
import { T } from './texte.js';
import { geraetDunkel, themaSetzen, verbergenSetzen } from './thema.js';
import { VERBORGEN } from './format.js';
import { BAND, KONTO, SEITEN, baender, hellDunkel, indexName, kontoInhalt, kontoLabel, kontoPunkte, kopf, navigation, neueVersion, standListe, versionLink } from './ui/rahmen.js';
import { begriffeBeobachten, erkl, erklAn, erklMerken, erklWeg } from './ui/erklaerung.js';
import { nurLesen } from './ui/sperre.js';
import { ttWeg } from './ui/tooltip.js';
import { abschnitt, fehlerBand, haken, kachelFlaeche, knopf } from './ui/bausteine.js';
import { dialogSchutz, ungesichert, verlassenFragen, wartetHier, warteblatt } from './ui/dialogschutz.js';
import { dateiSchutz } from './ui/dateischutz.js';
import { fokusMerken, fokusVerloren, fokusZurueck, kaufElement } from './ui/fokus.js';
import { breiteTabellen } from './ui/breite.js';
import { fehlerText, toast, toastAnheften } from './ui/meldung.js';
import { geladen, lade, mit, restLaden } from './laden.js';

// Geänderte, noch nicht gesendete Eingaben auf der Seite merken (die Dateiwahl startet sofort)
const merken = e => { const t = e.target; if (t instanceof Element && t.closest('#seite') && t.matches('input:not([type=file]),textarea,select')) t.dataset.geaendert = '1'; };
addEventListener('input', merken, true);
addEventListener('change', merken, true);

const mehrZeile = (k, text) => el('li', null, el('a', { href: k === 'meldungen' ? seitenLink('einstellungen', 'benachrichtigungen') : seitenLink(k), 'aria-label': k === 'konto' ? kontoLabel() : null },
  k === 'konto' ? el('span', { class: 'mit-symbol' }, kontoInhalt()) : text, el('span', { 'aria-hidden': 'true' }, '›')));
const abmelden = () => mit('konto', m => m.abmelden());
function mehr(box) {
  const neu = neueVersion();
  ersetze(box, kopf(T.seiten.mehr, null, hellDunkel()), el('div', { class: 'es-inhalt' },
    kachelFlaeche('section', { class: 'mehr-wege nur-liste', 'aria-label': T.seiten.mehr },
      el('ul', { class: 'es-liste' }, ['charts', 'umsaetze', STATUS && STATUS.meldungen ? 'meldungen' : null, 'einstellungen'].filter(Boolean).map(k => mehrZeile(k, T.seiten[k]))),
      el('div', { class: 'k-rand', id: 'mehrKonto', role: 'group', 'aria-label': T.seiten.konto }, el('ul', { class: 'es-liste' },
        neu ? el('li', null, el('a', { href: versionLink(), id: 'versionMehr' }, T.app.versionDa(neu), el('span', { 'aria-hidden': 'true' }, '›'))) : null, kontoPunkte().map(([k, t]) => mehrZeile(k, t)),
        KONTO.name ? el('li', null, el('button', { type: 'button', onclick: abmelden }, T.konto.abmelden)) : null))),
    abschnitt('h-stand-m', T.rahmen.standTitel, null, standListe())));
}
// Seite → Modul (laden.js) und die Funktion darin; ohne Modul steht sie hier
const SEITE_FN = { uebersicht: ['uebersicht', 'uebersicht'], kaeufe: ['kaeufe', 'kaeufe'], charts: ['charts', 'charts'], ertraege: ['ertraege', 'ertraege'], belege: ['belege', 'belege'],
  umsaetze: ['umsaetze', 'umsaetze'], einstellungen: ['einstellungen', 'einstellungen'], mehr: [null, mehr], konto: ['konto', 'meinKonto'], konten: ['konto', 'konten'], papier: ['papier', 'papierSeite'],
  hilfe: ['hilfe', 'hilfe'], meldung: ['meldungen', 'meldungSeite'] };
// Module, die für diese Adresse noch fehlen (die Seite und, mit gewählten Käufen, der Kauf)
const fehlende = seite => [SEITE_FN[seite][0], S.k ? 'kauf' : null].filter(n => n && !geladen(n));
let TEIL_FEHLT = '';   // Seite, deren Modul sich nicht laden ließ: Hinweis mit Knopf, nie von selbst neu laden
function nachholen(seite, namen) {
  // Liegt es an der Verbindung? Die Anfrage zeigt es und schaltet das Band
  mitlaufen(Promise.all(namen.map(lade))).then(() => { TEIL_FEHLT = ''; }, () => { TEIL_FEHLT = seite; return ladeStatus().catch(() => {}); })
    .then(() => { if (R.seite === seite) zeichne(); });
}

// Gerechnetes je Datenstand und Ansicht (Zeitraum, Rechenweise, Filter, Suche) gemerkt: Seitenwechsel, Thema, Breite und
// Zurück rechnen nicht neu; die Jahresrenditen (xirr) bleiben an den Ergebnissen hängen. merk: weitere Zwischenergebnisse der Seiten.
let KM = { D: null, schluessel: '', K: null, f: '', q: '' };
function kontext() {
  const schluessel = [S.zr, S.steuer, S.div, S.f, S.q, S.idx].join('|');
  if (KM.D === D && KM.schluessel === schluessel) return KM.K;
  const alt = KM, K = rechne();
  // Zahlen der Übersicht rechnen immer nach Steuern mit Erträgen: bei gleichem Datenstand, Zeitraum, Index und denselben
  // gefilterten Käufen gelten sie weiter, auch wenn Steuern oder Erträge umgeschaltet wurden. Die Kopfzahlen enthalten auch Steuern und
  // Entgelte ohne Papier, und die zählen nur ohne Filter und Suche: Mit einer anderen Auswahl werden sie neu gerechnet, auch wenn sie dieselben Käufe trifft
  if (alt.D === D && alt.K && alt.K.ZR.von === K.ZR.von && alt.K.ZR.bis === K.ZR.bis && alt.K.OPT.index === K.OPT.index
    && alt.K.gef.length === K.gef.length && alt.K.gef.every((r, i) => r.t === K.gef[i].t))
    for (const k of alt.f === S.f && alt.q === S.q ? ['kopf', 'jahre'] : ['jahre']) if (alt.K.merk[k]) K.merk[k] = alt.K.merk[k];
  KM = { D, schluessel, K, f: S.f, q: S.q };
  return KM.K;
}
function rechne() {
  const ZR = E.zeitraum(S.zr);
  if (ZR.von) ZR.von = E.isoAus(E.ord(ZR.von));       // ein Jahr vor dem 29. Februar: diesen Tag gibt es meist nicht, dann gilt der 1. März
  const OPT = { von: ZR.von, bis: ZR.bis, steuer: S.steuer === '1', div: S.div === '1', index: indexName() };
  const { rs, offen } = berechne(E, D, OPT), f = filterLesen(), dep = t => !f.depot || f.depot.includes(t.depot);
  // alleD: alle Tranchen des gewählten Depots (ohne die übrigen Filter). offenR, offenGef: dasselbe für die Tranchen ohne Kaufpreis
  // oder Erlös; sie zählen im Wert und bei den Erträgen, nie in Gewinn, Rendite, netto eingezahlt und Index (rechnen.js)
  const offenA = offeneRechnen(E, offen, OPT);
  return { ZR, OPT, alle: rs, alleD: rs.filter(r => dep(r.t)), gef: filtere(rs, f, S.q, papier),
    offenA, offenR: offenA.filter(r => dep(r.t)), offenGef: filtere(offenA, f, S.q, papier), merk: {} };
}
// Seite, die auf das Depot wartet: Kopf und ein ehrlicher Ladezustand statt einer leeren Seite; scheitert das Laden, der Fehler
let DEPOT_FEHLER = null, gezeichnetMit = null;
const titelKopf = seite => el('header', { class: 'seitenkopf' }, el('div', null, el('h1', null, T.seiten[seite] || T.app.name)));
// Was nicht geladen ist: Titel der Seite, der Grund und ein Knopf
const nichtGeladen = (box, seite, text, knopfText) => ersetze(box, titelKopf(seite), el('div', { class: 'fehlerband', role: 'alert' }, el('span', { class: 'haken fe' }, '×'), el('span', null, text),
  el('button', { type: 'button', class: 'knopf', onclick: () => location.reload() }, knopfText)));
const ladeFehler = e => e.status === 0 ? T.app.startOffline : T.app.startFehler(fehlerText(e));
function geruest(box, seite) {
  if (DEPOT_FEHLER && brauchtDepot()) { nichtGeladen(box, seite, ladeFehler(DEPOT_FEHLER), T.rahmen.neuLaden); return; }
  if (TEIL_FEHLT === seite) {
    if (BAND.offline) { const b = fehlerBand(T.app.teilOffline, knopf(T.meldung.nochEinmal, { onclick: () => { TEIL_FEHLT = ''; zeichne(); } })); b.id = 'teilOffline'; ersetze(box, titelKopf(seite), b); } else nichtGeladen(box, seite, T.app.teilFehlt, T.app.seiteNeu);
    return;
  }
  if (box.querySelector('.geruest')) return;   // steht schon: nicht neu aufbauen (die Anzeige läuft weiter)
  const lange = el('p', { class: 'muted klein', hidden: true }, T.app.laedtDepotLange);
  ersetze(box, titelKopf(seite),
    el('div', { class: 'geruest', role: 'status', 'aria-live': 'polite' }, el('p', null, T.app.laedtDepot), lange, [1, 2, 3].map(() => el('div', { class: 'geruest-band', 'aria-hidden': 'true' }))));
  setTimeout(() => { lange.hidden = false; }, 3000);
}
let zuletztBreit = 0, letzteSeite = null, letzteAdresse = '', letzterKauf = '', halten, fokusVorGeruest = null;
const inEinstellungen = s => !!s && s.startsWith('einstellungen/');
// Ein Kauf steht auf der Seite seines Papiers: k= auf jeder anderen Seite führt dorthin, ohne Eintrag im Verlauf („Zurück“ stimmt).
// Die Auswahl mehrerer Käufe (k=auswahl) bleibt, wo sie ist.
function kaufUmleiten() {
  if (!S.k || S.k === 'auswahl' || !D) return false;
  const t = D.tranchen.find(x => String(x.id) === S.k);
  if (t && R.seite === 'papier' && R.arg === t.isin) return false;
  if (t) { location.replace(adresse('papier', t.isin)); return true; }
  history.replaceState(null, '', adresse('kaeufe', '', { k: '' })); lesen();
  setTimeout(() => toast(T.app.kaufWeg));
  return false;
}
function zeichne() {
  if ($('warteblatt')) return;   // abgemeldet: erst wieder, wenn neuHolen es wegnimmt
  const ziel = location.hash;
  lesen();
  if (!Object.hasOwn(SEITE_FN, R.seite)) umziehen('uebersicht');   // eine unbekannte Adresse: die Übersicht, auch in Adresse und Leiste
  if (kaufUmleiten()) return;
  const seite = R.seite, box = $('seite');
  // Reiter oder Seite der Einstellungen verlassen, solange etwas Ungesendetes in einem Feld steht: erst fragen, die Adresse bleibt
  if (inEinstellungen(letzteSeite) && letzteSeite !== seite + '/' + R.arg && !verlassenFragen(() => { location.hash = ziel; })) {
    history.replaceState(null, '', letzteAdresse); lesen(); SPRUNG.ziel = '';
    return;
  }
  if (!D && brauchtDepot() || !STATUS) {   // Status kommt schnell; ohne ihn fehlen Zahlen in Navigation und Reitern
    ttWeg(); navigation(); baender(); geruest(box, seite);
    document.title = (T.seiten[seite] || T.app.name) + ' – ' + T.app.name; letzteSeite = null;
    performance.mark('lotwise:geruest', { detail: seite });
    return;
  }
  const fehlt = fehlende(seite);
  if (fehlt.length) {   // die Seite selbst kommt noch: Gerüst, dann einmal zeichnen
    const gescheitert = TEIL_FEHLT === seite;
    if (letzteSeite === seite + '/' + R.arg) fokusVorGeruest = fokusMerken() || fokusVorGeruest;   // dieselbe Seite: Das Gerüst ersetzt auch den Knopf mit dem Fokus
    ttWeg(); navigation(); baender(); geruest(box, seite);
    document.title = (T.seiten[seite] || T.app.name) + ' – ' + T.app.name;
    if (gescheitert) TEIL_FEHLT = ''; else nachholen(seite, fehlt);
    return;
  }
  gezeichnetMit = D;
  const neueSeite = letzteSeite !== seite + '/' + R.arg, scroll = scrollY, erklaerung = neueSeite ? null : erklMerken();
  erklWeg();
  const fokus = neueSeite ? null : fokusMerken() || (fokusVerloren() ? fokusVorGeruest : null);
  fokusVorGeruest = null;
  if (!neueSeite) { box.style.minHeight = box.offsetHeight + 'px'; clearTimeout(halten); halten = setTimeout(() => box.style.removeProperty('min-height'), zuletztBreit === innerWidth ? 3000 : 300); }
  else box.style.removeProperty('min-height');
  zuletztBreit = innerWidth;                    // nach dem Drehen passt die alte Höhe nicht mehr: Unter der kürzeren Seite bliebe sonst lange ein leerer Rest
  const aufReiter = neueSeite && !!document.activeElement && document.activeElement.matches('.es-reiter a, .reiter a');
  ttWeg(); navigation(); baender();
  const [modul, fn] = SEITE_FN[seite];
  // Scheitert eine Ansicht als Ganzes, steht der Fehler da und nicht „Lädt …“ ohne Ende
  try { const K = D ? kontext() : null; if (modul) geladen(modul)[fn](box, K, R.arg); else fn(box); } catch (e) { console.error(e); nichtGeladen(box, seite, T.bau.kastenFehler, T.rahmen.neuLaden); }
  document.title = (seite === 'papier' && D && Object.hasOwn(D.papiere, R.arg) ? D.papiere[R.arg].name : T.seiten[seite] || T.app.name) + ' – ' + T.app.name;
  if (neueSeite) { scrollTo(0, 0); if (letzteSeite) (aufReiter && box.querySelector(':is(.es-reiter, .reiter) [aria-current]') || $('main')).focus({ preventScroll: true }); } else scrollTo(0, scroll);
  letzteSeite = seite + '/' + R.arg; letzteAdresse = location.hash;
  // Kauf eben zugeklappt: zurück auf seine Zeile; sonst dorthin, wo der Fokus vor dem Zeichnen stand
  const zuKauf = letzterKauf && !S.k ? letzterKauf : '';
  letzterKauf = S.k;
  if (zuKauf && !neueSeite) fokusZurueck(() => kaufElement(zuKauf)); else if (fokus) fokusZurueck(fokus);
  breiteTabellen();
  toastAnheften();
  if (erklaerung) erklaerung();
  performance.mark('lotwise:gezeichnet', { detail: seite });   // je Zeichnen eine Marke: Tests zählen, wie oft gerechnet und gebaut wird
}
beimWechsel(zeichne);
// hängt die Meldung noch in einem Fenster, das gerade schließt, zieht sie mit um; im geschlossenen Fenster wäre sie unsichtbar
for (const d of document.querySelectorAll('dialog')) d.addEventListener('close', toastAnheften);
dialogSchutz();
dateiSchutz();
abschiedBeachten();
begriffeBeobachten();

const GLOCKE = $('glockeBtn');   // steht im Menü am Namen, das bei jedem Öffnen neu gefüllt wird
// Logo: zur Übersicht. Steht man schon dort, geht es nur nach oben, ohne neu zu laden
const zurStartseite = e => { if (R.seite === 'uebersicht' && !(e.ctrlKey || e.metaKey || e.shiftKey)) { e.preventDefault(); scrollTo(0, 0); } };
// Neu gezeichnet behält der gewählte Knopf den Fokus
function hellDunkelZeigen() {
  const ort = $('hellDunkel'), a = document.activeElement, war = ort.contains(a) && a.dataset.ansicht;
  ersetze(ort, hellDunkel());
  if (war) ort.querySelector(`[data-ansicht=${war}]`).focus();
}
function rahmenTexte() {
  for (const m of document.querySelectorAll('.marke')) ersetze(m, el('a', { href: seitenLink('uebersicht'), 'aria-label': T.app.zurStartseite, onclick: zurStartseite }, ikon('siegel', 24), el('span', { class: 'name' }, T.app.name)),
    D && D.muster ? erkl(el('span', { class: 'beispiel' }, T.app.beispiel), T.app.beispielTitel) : null);
  for (const id of ['einBtn', 'einBtn2']) { ersetze($(id), ikon('plus', 16), el('span', { class: 'wort-lang' }, T.app.hinzufuegen)); erklAn($(id), T.app.hinzufuegenTitel); $(id).setAttribute('aria-label', T.app.hinzufuegen); }
  hellDunkelZeigen();
  for (const id of ['verbergenBtn', 'verbergenBtn2']) {
    ersetze($(id), ikon(VERBORGEN.an ? 'auge-zu' : 'auge', 20), el('span', { class: id === 'verbergenBtn2' ? 'nur-vorlesen' : null }, VERBORGEN.an ? T.app.zeigen : T.app.verbergen)); erklAn($(id), VERBORGEN.an ? T.app.zeigenTitel : T.app.verbergenTitel);
  }
  $('sprung').textContent = T.app.zumInhalt;
  ersetze($('nachOben'), ikon('hoch', 20), el('span', { class: 'vh' }, T.app.nachOben)); $('nachOben').title = T.app.nachOben;
  $('nav').setAttribute('aria-label', T.app.navigation); $('tabbar').setAttribute('aria-label', T.app.navigation);
  glocke(); kontoEcke();
}
// Knopf „Nach oben“ für alle Seiten: erst nach mehr als einer Bildschirmhöhe; bei offenem Fenster und unter einer Meldung blendet
// ihn app.css aus. Danach steht der Fokus auf der Überschrift, damit es mit der Tastatur oben weitergeht.
const nachObenZeigen = () => { $('nachOben').hidden = scrollY <= innerHeight; };
addEventListener('scroll', nachObenZeigen, { passive: true });
addEventListener('resize', nachObenZeigen);
$('nachOben').onclick = () => {
  const h = document.querySelector('#seite h1') || $('main');
  h.tabIndex = -1; h.focus({ preventScroll: true });
  scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
};
// Knopf mit kleinem Menü (eigener Name). Öffnen setzt den Fokus auf den ersten Punkt; Esc, ein Klick daneben oder ein
// gewählter Punkt schließen es.
function menue(knopfId, menueId, fuellen) {
  const b = $(knopfId), m = $(menueId);
  const zu = (fokus = false) => { if (m.hidden) return; m.hidden = true; b.setAttribute('aria-expanded', 'false'); if (fokus) b.focus(); };
  b.onclick = () => {
    if (!m.hidden) { zu(); return; }
    fuellen(m);
    m.hidden = false; b.setAttribute('aria-expanded', 'true');
    m.querySelector('a:not([hidden]),button').focus();
  };
  m.addEventListener('click', e => { const x = e.target.closest('a,button'); if (x) zu(x.tagName === 'BUTTON'); }, true);   // zuerst: ein Fenster, das sich öffnet, gibt den Fokus so an den Knopf zurück
  addEventListener('pointerdown', e => { if (!(e.target instanceof Element && (m.contains(e.target) || b.contains(e.target)))) zu(); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !m.hidden) { e.preventDefault(); zu(true); } });
}
// Unten links der eigene Name mit seinem Menü
function kontoEcke() {
  const b = $('kontoBtn'), m = $('kontoMenue');
  const gestoert = STATUS && STATUS.meldungen && STATUS.meldungen.gestoert;
  ersetze(b, kontoInhalt(), gestoert ? haken('fe', T.meldungen.gestoertTitel) : null);
  b.setAttribute('aria-label', [kontoLabel(), gestoert && T.meldungen.gestoertTitel].filter(Boolean).join(', '));
  erklAn(b, T.konto.menue);
  ersetze(m, GLOCKE, kontoPunkte().filter(([k]) => k !== 'hilfe').map(([k, t]) => el('a', { href: seitenLink(k), 'aria-current': R.seite === k ? 'page' : null }, t)),
    KONTO.name ? el('button', { type: 'button', onclick: abmelden }, T.konto.abmelden) : null);
}
// Benachrichtigungen: am Rechner im Menü am Namen mit der Zahl der ungelesenen (GET /api/status); am Handy im Kopf nur, wenn sie
// gestört sind, sonst unter „Mehr“; abgeschaltet: nirgends
function glocke() {
  const m = STATUS && STATUS.meldungen, n = (m && m.ungelesen) || 0, kurz = $('glockeBtn2');
  GLOCKE.hidden = !m; GLOCKE.href = kurz.href = seitenLink('einstellungen', 'benachrichtigungen'); GLOCKE.setAttribute('aria-label', T.meldungen.glocke(n));
  ersetze(GLOCKE, T.meldungen.glockeKurz, n ? el('span', { class: 'anzahl' }, n > 99 ? '99+' : String(n)) : null);
  kurz.hidden = !(m && m.gestoert); kurz.title = T.meldungen.gestoertTitel; kurz.setAttribute('aria-label', T.meldungen.gestoertTitel);
  ersetze(kurz, ikon('glocke'));
}
addEventListener('lotwise:glocke', () => { glocke(); kontoEcke(); });
// Umschalten zeichnet neu: die Formatierer geben dann keine Beträge mehr aus (format.js)
function verbergen() { verbergenSetzen(!VERBORGEN.an); rahmenTexte(); zeichne(); }

addEventListener('lotwise:verbergen', verbergen);   // Haken in den Einstellungen

// Abgemeldet, aber hier wartet etwas (warteblatt): Ab jetzt schickt api() von hier nichts mehr ab. Ist derselbe Nutzer wieder angemeldet, holt neuHolen
// die Seite zurück; bei einem anderen beginnt der Tab von vorn.
function verdecken() { BAND.abgelaufen = true; warteblatt(); document.title = T.app.name; }
const jemandAnderes = async () => !(STATUS && STATUS.entwicklung) && (await api('/api/konto')).konto.name !== KONTO.name;
async function neuHolen() {
  try {
    if (BAND.abgelaufen && await jemandAnderes()) { verdecken(); location.replace('/'); return false; }
    await allesLaden();
    const blatt = $('warteblatt'); if (blatt) blatt.remove();
    BAND.abgelaufen = false; BAND.offline = false; BAND.ohneStand = false; DEPOT_FEHLER = null; rahmenTexte();
    if (ungesichert()) { baender(); toast(T.app.neueDaten, zeichne, T.app.aktualisieren); } else zeichne();   // getippte Werte bleiben
    if (!KONTO.name) kontoHinweise();
    return true;
  }
  catch (e) { baender(); return false; }
}
// Ohne Verbindung von selbst weiter versuchen: sofort, wenn das Gerät wieder ein Netz meldet, sonst nach 3, 6, 12 und dann alle 20
// Sekunden. Steht sie wieder, einmal neu laden: Was dazwischen fehlte, kommt nach, und das Band verschwindet.
let fehlte = false, probeUhr = null, probePause = 0;
async function probe() {
  clearTimeout(probeUhr); probeUhr = null;
  if (!fehlte) return;
  try { await api('/healthz'); } catch (e) { if (e.status === 0) { probePlanen(); return; } }
  fehlte = false;
  if (await neuHolen()) probePause = 0; else { fehlte = true; probePlanen(); }
}
function probePlanen() {
  if (probeUhr) return;
  probePause = Math.min(20, probePause * 2 || 3);
  probeUhr = setTimeout(probe, probePause * 1000);
}
addEventListener('online', probe);
// Was die Seite der Adresse zuerst braucht, gleichzeitig mit dem Depot anfragen (gemerkt in liste, die Seite holt es dort ab)
function vorladen() {
  const still = p => liste(p).catch(() => {});
  if (R.seite !== 'belege') return;
  if (S.t === 'alle') { if (!S.q.trim()) still('/api/dokumente?seite=1' + (S.st === 'alle' ? '' : '&zustand=' + S.st)); }
  else if (S.t === 'bank') still('/api/abgleich');
  else if (S.t === 'erledigt') still('/api/pruefliste?status=alle');
  else still('/api/pruefliste');
}
function startFehler(e) {
  BAND.stoerungen = (e.daten && e.daten.fehler && e.daten.fehler.stoerungen) || null;
  BAND.ohneStand = true;
  nichtGeladen($('seite'), R.seite, ladeFehler(e), T.rahmen.neuLaden);
  baender();
}
// Sofort: Rahmen, Navigation und Seitengerüst. Alle Anfragen gleichzeitig; Seiten ohne Depot erscheinen, sobald der Status da
// ist, die übrigen, sobald auch das Depot da ist. Kommt das Depot später, wird die Seite einmal mit den Namen neu gezeichnet.
// Der Hinweis aus index.html (Neuladen) bleibt stehen, bis hier einmal gezeichnet ist: scheitert vorher ein Modul oder das erste
// Zeichnen, sieht man ihn statt einer leeren Seite.
async function start() {
  themaSetzen();
  lesen(); rahmenTexte(); zeichne();
  const hinweis = $('starthinweis');
  if (hinweis) hinweis.remove();
  const l = ladenBeginnen();
  vorladen();
  lade(SEITE_FN[R.seite][0] || 'uebersicht').catch(() => {}).then(restLaden);   // gleichzeitig mit den Zahlen
  l.depot.catch(e => { DEPOT_FEHLER = e; });
  try { await l.rest; }
  catch (e) {
    // Sitzung beim Öffnen schon abgelaufen (z. B. Seite aus dem Speicher wiederhergestellt): gleich zur Anmeldung, danach zurück
    if (e.code === 'abgelaufen') { zurAnmeldung(location.pathname + location.hash); return; }
    startFehler(e); return;
  }
  if (!D) { rahmenTexte(); zeichne(); }   // ist das Depot schon da, zeichnet unten einmal alles
  kontoHinweise();
  try { await l.depot; }
  catch (e) { if (brauchtDepot()) zeichne(); else baender(); return; }
  rahmenTexte();
  if (brauchtDepot() || !ungesichert()) zeichne(); else { navigation(); baender(); }
}
// Ein Depot, das nach dem Zeichnen ankommt (Laden im Hintergrund nach einer Antwort): Seiten, die es zeigen, neu zeichnen
addEventListener('lotwise:depot', () => {
  if (!D || gezeichnetMit === D || !brauchtDepot() && R.seite !== 'umsaetze') return;   // „Konten“ trägt nur „Kauf vom …“ nach
  if (ungesichert()) { if (brauchtDepot()) toast(T.app.neueDaten, zeichne, T.app.aktualisieren); return; }
  zeichne();
});
// Der eigene Name für die Ecke links unten; dazu nach der Anmeldung deutlich zeigen, was am Zugang geschah (api_formate 15.2).
// Im Entwicklungsmodus gibt es kein Konto.
async function kontoHinweise() {
  if (!STATUS || STATUS.entwicklung) return;
  try {
    const r = await api('/api/konto');
    Object.assign(KONTO, { name: r.konto.name, verwalter: r.konto.verwalter });
    kontoEcke(); if (R.seite === 'mehr') zeichne();
    if (!(r.hinweise || []).length) return;
    await mit('konto', m => { BAND.zusatz = () => m.hinweiseTafel(r.hinweise, () => { BAND.zusatz = null; baender(); }); baender(); });
  } catch (e) { /* ohne Konto keine Hinweise */ }
}
beiApi({
  gesperrt: () => nurLesen() && (BAND.abgelaufen ? 'abgelaufen' : 'offline'),
  abgelaufen: () => { BAND.abgelaufen = true; baender(); },
  offline: () => { fehlte = true; if (!BAND.offline) { BAND.offline = true; baender(); } probePlanen(); },
  online: () => { if (BAND.offline) { BAND.offline = false; baender(); } },
  bleiben: fremd => { if (!wartetHier() && !(fremd && ungesichert())) return false; verdecken(); return true; },
});
addEventListener('lotwise:neu', neuHolen);
addEventListener('hashchange', zeichne);
// Gleichzeitig geändert: beim Zurückkehren neu laden, offene Dialoge bleiben. Ist die Anmeldung inzwischen beendet (abgelaufen, Passwort geändert, auf
// einem anderen Gerät abgemeldet), geht es zur Anmeldung und danach hierher zurück; nur wer gerade etwas eingibt oder einen Upload oder Import offen
// hat, behält die Seite mit dem Band. Hat er sich in einem anderen Tab schon neu angemeldet, geht es gleich weiter
addEventListener('visibilitychange', async () => {
  if (document.hidden || !D && !BAND.abgelaufen) return;
  if (BAND.abgelaufen && (await neuHolen() || $('warteblatt'))) return;
  try { const [neu] = await Promise.all([ladeDepot(), ladeStatus()]); if (neu && !ungesichert()) { zeichne(); toast(T.app.aktualisiert); } } catch (e) { if (e.code === 'abgelaufen' && !ungesichert() && !wartetHier()) zurAnmeldung(location.pathname + location.hash); }
});
addEventListener('focus', () => { if ($('warteblatt')) neuHolen(); });   // angemeldet im Fenster daneben
// Gewählt wird in der Leiste, unter „Mehr“ und unter „Darstellung“: Alle drei zeigen danach denselben Stand
const thema = () => { hellDunkelZeigen(); zeichne(); };
addEventListener('lotwise:thema', thema);
geraetDunkel().addEventListener('change', thema);
$('sprung').onclick = e => { e.preventDefault(); $('main').focus(); };   // die Adresse gehört dem Router, darum kein echter Sprung
menue('kontoBtn', 'kontoMenue', kontoEcke);
const hinzufuegen = () => mit('hinzufuegen', m => m.oeffnen());
$('einBtn').onclick = $('einBtn2').onclick = hinzufuegen;
$('verbergenBtn').onclick = $('verbergenBtn2').onclick = verbergen;
addEventListener('keydown', e => {
  if (e.target.closest('input,select,textarea,[contenteditable]') || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')) return;
  const ziel = SEITEN[e.key - 1];                      // 1 bis 7
  if (ziel) { location.hash = seitenLink(ziel); return; }
  if (e.key === '/') { const s = document.querySelector('#seite [data-suche]'); if (s) { e.preventDefault(); s.focus(); } }
  if (e.key === 'v' || e.key === 'V') verbergen();
  if ((e.key === 'n' || e.key === 'N') && !nurLesen()) { e.preventDefault(); hinzufuegen(); }
});
let uhr, breite = innerWidth;
addEventListener('resize', () => { clearTimeout(uhr); uhr = setTimeout(() => { if (innerWidth !== breite) { breite = innerWidth; zeichne(); } }, 150); });
start();
