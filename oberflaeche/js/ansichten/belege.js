// Belege: Hochladen (Dateien, Ordner, Ziehen) mit Ergebnis je Datei; Reiter Offene Fragen (dahinter die erledigten), Alle Belege,
// Vergleich mit der Bank; endgültig löschen ohne Buchungsbezug.
import { $, el, ersetze } from '../dom.js';
import { ApiFehler, api } from '../api.js';
import { D, STATUS, buchungAusDepot, depotBereit, depotListe, liste, papier } from '../daten.js';
import { VERBORGEN, datum, eur, zeitpunkt } from '../format.js';
import { S, STD, adresse, gehe, seitenLink } from '../zustand.js';
import { kopfZellen, sortWahl, sortiert } from '../ui/sortieren.js';
import { T } from '../texte.js';
import { erkl, erklAn } from '../ui/erklaerung.js';
import { zeilenMenue } from '../ui/menue.js';
import { aufklapper, hinweis, kachel, kachelFlaeche, kachelReihe, knopf, laedtBaender, leereAnsicht, mehrKnopf, reiter, zeigeStelle } from '../ui/bausteine.js';
import { belegWeg, selbstAdresse } from '../ui/beleg.js';
import { schmal } from '../ui/breite.js';
import { filterChip, leiste, schildchen, suchChip, suchFeld } from '../ui/leiste.js';
import { fehlerText, toast } from '../ui/meldung.js';
import { fehlerAmKnopf, ladeFehler } from '../ui/felder.js';
import { warten } from '../ui/maske.js';
import { senden, sendeKnopf } from '../ui/senden.js';
import { neuLaden, rueckfrage, selbstZurueck } from './aktionen.js';
import { nachlauf, pruefFall, titelFokus } from './pruefung.js';
import { frage, gebuchtAls, geld, zusaetze } from './fragen.js';
import { paketSenden } from '../ui/sammel.js';
import { papiereDialog } from './papiere.js';
import { grundVon as splitGrund, passt as splitPasst, splitsDialog } from './splits.js';
import { ablegbar, ablegenDialog } from './ablegen.js';
import { abgleich } from './abgleich.js';
import { sicherDialog } from './sicher.js';
import { zuordnungDialog } from './zuordnung.js';
import { meldenKnopf, mit } from '../laden.js';
import { abweichungen, kopf, offenePruef } from '../ui/rahmen.js';
import { ablage, wahlKnoepfe, wahlKnopf, ziehen } from '../ui/ablage.js';
import { hochladen, laufEl, uploadLaeuft } from './hinzufuegen.js';

export { hochladen, uploadErgebnis } from './hinzufuegen.js';
export { waehlen as belegWaehlen } from '../ui/ablage.js';

// Die Seite: Reiter, dazu im Kopf das Hochladen (Dateien, auf dem Rechner auch ein ganzer Ordner). Dateien lassen sich überall auf die
// Seite ziehen; die Fläche dafür steht da, wenn keine Frage offen ist.
export function belege(box) {
  const offen = offenePruef(), akt = S.t, wort = schmal() ? T.belege.kurz : T.belege;
  const wahl = { dann: dateien => hochladen(dateien), ids: ['datei', 'ordner'] };
  const flaeche = akt === 'pruefen' && !offen ? ablage({ ...wahl, id: 'ablage' }) : null;
  const hilfe = flaeche && el('p', { class: 'muted klein' }, T.belege.ablageHilfe);
  const inhalt = el('div', { id: 'belegInhalt' }, laedtBaender());
  const r = (k, text, zahl) => ({ k, text, zahl, href: adresse('belege', '', { t: k, p: '', b: '' }) });
  const melden = akt === 'bank' ? meldenKnopf({ arten: ['abgleich'] }) : akt === 'pruefen' ? meldenKnopf({ arten: ['pruefpunkt_neu'] }) : null;
  const ein = STATUS && STATUS.eingangsordner, lauf = ein && ein.letzter_lauf;
  const seite = el('div', { class: 'fr-seite' }, kopf(T.seiten.belege, lauf ? T.belege.unter(zeitpunkt(lauf)) : null,
    [flaeche ? null : el('div', { class: 'knopfreihe fr-kopf' }, wahlKnoepfe({ ...wahl, art: '' })), melden]),
  ein && ein.abgewiesen ? hinweis('abstand', 'fe', T.meldung.hinweis, [T.belege.beiseite(ein.abgewiesen), ' ', erkl(T.belege.beiseiteWo, T.belege.beiseiteHilfe)], null, { id: 'beiseite' }) : null,
  laufEl(), reiter(T.seiten.belege, [r('pruefen', wort.zuPruefen, offen), r('alle', wort.alle), r('bank', wort.bank, abweichungen())], akt === 'erledigt' ? 'pruefen' : akt), flaeche, hilfe, inhalt);
  ziehen(seite, flaeche || seite, () => {});
  ersetze(box, seite);
  (akt === 'alle' ? alleBelege : akt === 'bank' ? abgleich : akt === 'erledigt' ? erledigt : zuPruefen)(inhalt, flaeche, hilfe).catch(e => ersetze(inhalt, ladeFehler(akt === 'bank' ? T.laden.bank : akt === 'alle' ? T.laden.belege : T.laden.fragen, e, () => gehe({}, true))));
}

// Offene Fragen in fester Reihenfolge nach dem, was andere mitlöst: zuerst Depots und Konten (Depots vor Konten), dann unbekannte
// Papiere, Splits, sichere Vorschläge, einzelne Fragen, nicht erkannte Dateien; was von selbst wartet, zuletzt. Links die Liste, rechts
// die gewählte Frage; ohne Wahl die erste. Gibt es zu einer Gruppe ein Sammelfenster, steht es vor ihren Fragen wie eine eigene Frage.
const BEREICHE = ['zuordnung', 'papiere', 'splits', 'sicher', 'faelle', 'dateien', 'wartend'];
// Splits aus dem Kurslauf (GET /api/pruefliste/splits) nach Kennung, je Laden; null: nicht geholt (dann alle in die Gruppe Splits).
// Ein Split, der (noch) nicht passt, steht hinten bei den Prüffällen: erst die übrigen Fragen, danach passt er oder erledigt sich.
let SPLITS = null;
const istSplit = p => p.art === 'kapitalmassnahme' && p.unterart === 'split';
const splitWartet = p => istSplit(p) && !!SPLITS && !splitPasst(SPLITS.get(p.id) || {});
// Wartet die Frage auf einen Beleg, der selbst erst eine Antwort braucht? Dann führt ihre Zeile dorthin
const ersteAntwort = p => !!(p.wartet_beleg && p.wartet_beleg.antwort_noetig);
// wartend: Fragen, die im Hintergrund auf einen fehlenden Zugang warten und sich dann von selbst lösen (nichts zu tun)
// sicher: genau ein Vorschlag, der zur Bank passt; Depots, Papiere und Splits behalten ihre eigenen Fenster (das Fenster der
// sicheren Vorschläge bucht ihre Ein-Klick-Fälle trotzdem mit). Gruppe und Rang nennt der Server (lotwise/einlesen/gruppen.py),
// dieselbe Regel gilt für den KI-Zugang.
export const bereichVon = p => p.bereich;
const rang = p => p.rang;
// Split, der noch nicht passt: was zu tun ist
export const splitSatz = p => splitWartet(p) && SPLITS.has(p.id) ? T.splits.wasTun[splitGrund(SPLITS.get(p.id))] : null;
let FOLGE = [];                                       // Fragen in der Reihenfolge der Liste, ohne die wartenden (für „Nächste Frage“)
export const reihenfolge = () => FOLGE;
export const folgeSetzen = ids => { FOLGE = ids; };          // im Vergleich mit der Bank: die Fragen dieses Auszugs
const GRUPPE_AB = 10;                                 // so viele gleichartige Fragen stehen als eine Zeile in der Liste

// Sammelfenster einer Gruppe: { titel, satz, text (Knopf), oeffnen }. Jede Gruppe mit Fenster enthält nur, was dort zu tun ist (Splits
// nur passende, Ablegen nur ablegbare); ist es beim Öffnen doch nichts mehr, führt das Splits-Fenster zur Gruppe danach. Die Fenster
// brauchen das Depot (Namen, Stand): kommt es beim ersten Laden noch, öffnen sie danach.
function sammel(b, ps, sortiert = []) {
  const n = b === 'dateien' ? ps.filter(ablegbar).length : ps.length, t = T.belege.sammel[b];
  if (!t || n < 2) return null;                       // eine einzelne Frage steht selbst in der Liste, mit ihrem Titel
  const fenster = { papiere: () => papiereDialog(), zuordnung: () => zuordnungDialog(), splits: () => splitsDialog(danach(sortiert, b)), sicher: () => sicherDialog(), dateien: () => ablegenDialog(wiederOeffnen) }[b];
  return { n, titel: t.titel(n), satz: t.satz, text: t.knopf, oeffnen: async () => { if (!D) await depotBereit(); fenster(); } };
}
// was nach Gruppe b kommt: ihr Sammelfenster oder die erste Frage
function danach(sortiert, b) {
  const n = sortiert.find(p => ![b, 'wartend'].includes(bereichVon(p)));
  if (!n) return null;
  const nb = bereichVon(n);
  return sammel(nb, sortiert.filter(p => bereichVon(p) === nb), sortiert) || { text: T.fragen.naechste, oeffnen: () => gehe({ t: 'pruefen', pa: '', p: String(n.id) }) };
}
const uploadHinweis = () => el('p', { class: 'muted klein', id: 'schrittWarten', hidden: !uploadLaeuft() }, T.belege.lieberWarten);
// Eine Sammelaufgabe in der Form einer Frage: Titel, ein Satz, Hauptknopf; bei vielen darunter die einzelnen Fragen
function sammelFrage(b, s, einzeln) {
  const satz = el('span', null, s.satz), mehr = el('span');
  if (b === 'zuordnung') liste('/api/pruefliste/zuordnungen').then(r => { mehr.textContent = ' ' + T.belege.haengenAb(r.belege); }).catch(() => {});
  if (b === 'papiere') liste('/api/pruefliste/papiere').then(r => { const n = r.papiere.reduce((x, p) => x + (p.wartend || 0), 0); if (n) mehr.textContent = ' ' + T.belege.haengenAb(n); }).catch(() => {});
  return [el('h2', { id: 'h-frage', tabindex: '-1' }, s.titel), el('p', { class: 'pfall-text schritt-satz' }, satz, mehr),
    el('div', { class: 'knopfreihe fr-antworten' }, knopf(s.text, { id: 'naechsterSchritt', 'data-schreibt': '', onclick: s.oeffnen }, 'haupt')),
    ['zuordnung', 'papiere'].includes(b) ? uploadHinweis() : null, einzeln];
}
async function zuPruefen(box, flaeche, hilfe) {
  const { pruefpunkte: alle } = await liste('/api/pruefliste');
  SPLITS = alle.some(istSplit) ? await liste('/api/pruefliste/splits').then(r => new Map(r.splits.map(s => [s.id, s])), () => null) : null;
  const sortiert = alle.map((p, i) => [p, i]).sort((a, b) => rang(a[0]) - rang(b[0]) || a[1] - b[1]).map(([p]) => p);
  FOLGE = sortiert.filter(p => bereichVon(p) !== 'wartend').map(p => String(p.id));
  const zahl = {}; for (const p of sortiert) zahl[bereichVon(p)] = (zahl[bereichVon(p)] || 0) + 1;
  const pa = BEREICHE.includes(S.pa) && zahl[S.pa] ? S.pa : '', sichtbar = pa ? sortiert.filter(p => bereichVon(p) === pa) : sortiert;
  // Posten der Liste je Gruppe: Sammelaufgabe ('s-…'), viele gleichartige als eine Zeile ('g-…'), sonst die Fragen selbst
  const art = p => [p.art, p.unterart, p.unterart === 'luecke' && (gebuchtAls(p) || p.daten && p.daten.grund)].filter(Boolean).join('.');
  const bereiche = BEREICHE.filter(b => sichtbar.some(p => bereichVon(p) === b)).map(b => {
    const ps = sichtbar.filter(p => bereichVon(p) === b), s = sammel(b, ps, sortiert), gruppen = new Map();
    // die Sammelaufgabe steht schon für alle Fragen ihrer Gruppe: viele stehen dann nur noch rechts
    if (s && s.n >= GRUPPE_AB && b !== 'dateien') return { b, ps, s, einzeln: [], gruppen: [], rechts: ps };
    for (const p of ps) { const k = art(p); if (!gruppen.has(k)) gruppen.set(k, []); gruppen.get(k).push(p); }
    const viele = b === 'wartend' ? [] : [...gruppen].filter(([, gs]) => gs.length >= GRUPPE_AB).sort((x, y) => y[1].length - x[1].length);
    return { b, ps, s, gruppen: viele, einzeln: ps.filter(p => !viele.some(([, gs]) => gs.includes(p))) };
  });
  // Was rechts steht: gewählte Frage, Gruppe oder Sammelaufgabe; ohne Wahl das Erste der Liste (nie etwas, das von selbst wartet)
  const posten = [];
  for (const x of bereiche) if (x.b !== 'wartend') posten.push(...(x.s ? [{ k: 's-' + x.b, x }] : []), ...x.gruppen.map(([k, gs]) => ({ k: 'g-' + k, x, gs })), ...x.einzeln.map(p => ({ k: String(p.id), p })));
  const frei = sichtbar.find(p => String(p.id) === S.p), sel = frei ? { k: S.p, p: frei } : posten.find(q => q.k === S.p) || posten[0] || null;
  const inGruppe = sel && sel.p ? bereiche.flatMap(x => [...(x.rechts ? [['s-' + x.b, x.ps]] : []), ...x.gruppen.map(([k, gs]) => ['g-' + k, gs])]).find(([, gs]) => gs.includes(sel.p)) : null;
  const gewaehlt = k => sel && (sel.k === k || inGruppe && inGruppe[0] === k) ? 'true' : null, link = k => adresse('belege', '', { t: 'pruefen', p: k });
  const zeile = (k, titel, unter, ...mehr) => el('li', null, el('a', { href: link(k), 'aria-current': gewaehlt(k) }, titel, unter, mehr));
  const mitGrund = (n, grund) => grund ? erklAn(n, grund) : n;   // der Grund steht auch offen an der Frage selbst
  const wiederMarke = p => p.wieder_offen ? mitGrund(el('span', { class: 't2 wieder-offen' }, T.belege.wiederOffenMarke), p.wieder_offen.grund) : null;
  // Zeilen einer Liste zusammen: der Zusatz jeder Zeile hängt davon ab, welche anderen neben ihr stehen
  const eintraege = ps => {
    const zeilen = ps.map(p => ({ p, dok: null, t1: el('b', { class: 't1' }), t2: el('span', { class: 't2' }) }));
    const beschrifte = () => zusaetze(zeilen).forEach((text, i) => { const z = zeilen[i]; z.t1.textContent = frage(z.p, z.dok).titel; z.t2.textContent = text; });
    beschrifte();
    return zeilen.map(z => {
      if (z.p.dokument_id) zeileFuellen(z, beschrifte);
      const li = zeile(String(z.p.id), z.t1, z.t2, wiederMarke(z.p), splitWartet(z.p) ? el('span', { class: 't2 wieder-offen' }, T.splits.marke[splitGrund(SPLITS.get(z.p.id))] || T.splits.marke.sonst) : null);
      if (ersteAntwort(z.p)) li.append(el('a', { class: 'fr-zuerst', href: link(String(z.p.wartet_beleg.frage_id)) }, T.belege.wartendWeg));
      return li;
    });
  };
  const gruppenName = (k, n) => { const [a, u] = k.split('.'); return (T.belege.gruppen[a + '/' + u] || T.belege.gruppen[a] || T.belege.gruppen.sonst)(n); };
  // viele Zeilen erst auf Wunsch: jede holt den Namen ihres Belegs
  const lang = ps => {
    const ul = el('ul', { class: 'pliste' }), fuss = el('div');
    const zeige = alle => {
      ersetze(ul, eintraege(alle ? ps : ps.slice(0, 50)));
      ersetze(fuss, ps.length > 50 ? mehrKnopf(alle, T.zeigen.alle(ps.length), () => { zeige(true); ul.children[50].querySelector('a').focus(); }, () => { zeige(false); fuss.firstChild.focus(); }) : null);
    };
    zeige(false);
    return [ul, fuss];
  };
  const einzelne = bereiche.flatMap(x => x.einzeln), zeilenEl = eintraege(einzelne);
  const listeEl = bereiche.map(({ b, ps, s, einzeln, gruppen }) => {
    const ul = einzeln.length ? el('ul', { class: 'pliste' }, einzeln.map(p => zeilenEl[einzelne.indexOf(p)])) : null;
    const worauf = ps.every(ersteAntwort) ? 'antwort' : ps.some(ersteAntwort) ? 'beides' : 'beleg';
    if (b === 'wartend') return el('section', { class: 'pbereich', 'data-bereich': b }, aufklapper('wartend/' + S.p, T.belege.wartend(ps.length, worauf), [el('p', { class: 'muted klein' }, T.belege.wartendSatz[worauf]), ul], { class: 'fr-auf fr-wartend', offen: ps.some(p => sel && p === sel.p) }));   // die gewählte Frage ist immer zu sehen
    const oben = [s ? zeile('s-' + b, el('b', { class: 't1' }, s.titel), null, ps.length === 1 ? wiederMarke(ps[0]) : null) : null, ...gruppen.map(([k, gs]) => zeile('g-' + k, el('b', { class: 't1' }, gruppenName(k, gs.length)), null))].filter(Boolean);
    return el('section', { class: 'pbereich', 'data-bereich': b, 'aria-label': T.belege.bereich[b] }, oben.length ? el('ul', { class: 'pliste pgruppen' }, oben) : null, ul);
  });
  const filter = sortiert.length >= GRUPPE_AB || pa ? el('label', { class: 'pfilter' }, el('span', null, T.belege.nachArt), el('select', { class: 'feld', onchange: e => gehe({ pa: e.target.value, p: '' }, true) },
    el('option', { value: '' }, `${T.belege.alleArten} (${FOLGE.length})`), BEREICHE.filter(b => zahl[b]).map(b => el('option', { value: b, selected: pa === b }, `${T.belege.bereich[b]} (${zahl[b]})`)))) : null;
  const wartend = STATUS && STATUS.belege && STATUS.belege.wartend, offene = FOLGE.length, getan = Object.values(STATUS && STATUS.pruefliste && STATUS.pruefliste.von_selbst || {}).reduce((a, n) => a + n, 0);
  // ohne Liste ist nichts zu fragen: Dann steht die leere Ansicht der ganzen Seite frei auf dem Grund
  const mitListe = sortiert.length || wartend, fall = mitListe ? kachelFlaeche('section', { class: 'pfall', id: 'pfall' }) : el('section', { class: 'pfall', id: 'pfall' });
  ersetze(box, kachelReihe('liste', mitListe ? kachelFlaeche('nav', { class: 'pliste-box', 'aria-label': T.belege.zuPruefen }, offene ? el('h2', { class: 'fr-alle nur-schmal' }, T.fragen.alle(offene)) : null,
    wartend ? el('p', { class: 'muted klein fr-laeuft' }, T.belege.laeuftNoch(wartend)) : null, filter, listeEl) : null, fall),
  el('p', { class: 'klein fr-erledigt' }, el('a', { href: adresse('belege', '', { t: 'erledigt', p: '', b: '' }) }, T.belege.erledigtLink), getan ? el('a', { href: selbstAdresse() }, T.belege.selbst.alle(getan)) : null));
  if (!sel && !wartend && !sortiert.length && await ohneBelege()) {
    nurErsteBelege();
    // die Fläche zum Hochladen zieht mit hinein: ein Hauptknopf je Ansicht
    if (hilfe) hilfe.remove();
    ersetze(fall, ersteBelege(T.belege.ersteFragen, 'h-frage', flaeche)); titelFokus($('h-frage'));
    return;
  }
  if (!sel) {
    const h = el('h2', { id: 'h-frage', tabindex: '-1' }, T.fragen.geklaert);
    ersetze(fall, h, el('p', { class: 'pfall-text' }, T.fragen.geklaertSatz), el('p', null, el('a', { class: 'knopf haupt', href: seitenLink('uebersicht') }, T.fragen.zurUebersicht))); titelFokus(h);
    return;
  }
  if (sel.p) {
    const innen = el('div');
    ersetze(fall, inGruppe && inGruppe[1].length > 1 ? el('p', { class: 'fr-zurueck' }, el('a', { href: link(inGruppe[0]) }, T.belege.zurGruppe(inGruppe[1].length))) : null, ['zuordnung', 'papiere'].includes(bereichVon(sel.p)) ? uploadHinweis() : null, innen);
    await pruefFall(innen, sel.p);
  } else if (sel.gs) {
    const k = sel.k.slice(2), gs = sel.gs, s = sel.x.b === 'dateien' ? sel.x.s : null, f = frage(gs[0]);
    ersetze(fall, el('h2', { id: 'h-frage', tabindex: '-1' }, gruppenName(k, gs.length)), el('p', { class: 'pfall-text' }, T.belege.gruppeText(gs.length, gs.every(p => frage(p).titel === f.titel) ? f.titel : null)),
      s ? el('div', { class: 'knopfreihe fr-antworten' }, knopf(s.text, { id: 'naechsterSchritt', 'data-schreibt': '', onclick: s.oeffnen }, 'haupt')) : null, lang(gs), ignorierenKnopf(gs));
  } else ersetze(fall, sammelFrage(sel.x.b, sel.x.s, sel.x.rechts ? aufklapper('einzeln/' + S.p, T.belege.einzelnBeantworten, [lang(sel.x.ps), ['zuordnung', 'papiere'].includes(sel.x.b) ? null : ignorierenKnopf(sel.x.ps)], { class: 'fr-auf fr-einzeln' }) : null));
  if (!sel.p) titelFokus($('h-frage'));
  // am Handy steht die Frage oben; wer sie unten in der Liste wählt, landet bei ihr
  if (S.p && innerWidth < 760 && fall.isConnected && fall.getBoundingClientRect().top < 0) fall.scrollIntoView({ block: 'start' });
}
// Alle Fragen einer Gruppe weglassen: selten gebraucht und nie der nächste Schritt
function ignorierenKnopf(gs) {
  if (gs.length < 2 || !gs.every(p => p.antworten.includes('ignorieren'))) return null;
  const status = el('p', { class: 'muted klein sammel-status', role: 'status' });
  const k = knopf(T.belege.alleIgnorieren(gs.length), { class: 'knopf leise alle-ignorieren', 'data-schreibt': '', onclick: () => sammelIgnorieren(gs, k, status) });
  if ((SAMMEL.get(sammelArt(gs)) || {}).laeuft) warten(k, T.wartet.weglassen);      // neu gezeichnet, während es noch läuft
  return [el('div', { class: 'knopfreihe fr-leise' }, k), status];
}
// Zeile einer Frage aus ihrem Beleg füllen; höchstens sechs Anfragen zugleich (nur für Zeilen, die auf der Seite stehen)
const WARTESCHLANGE = []; let laufend = 0;
function zeileFuellen(z, beschrifte) {
  WARTESCHLANGE.push(async () => {
    z.dok = await liste(`/api/dokumente/${z.p.dokument_id}`);
    beschrifte();
  });
  weiterFuellen();
}
function weiterFuellen() {
  while (laufend < 6 && WARTESCHLANGE.length) { laufend++; WARTESCHLANGE.shift()().catch(() => {}).finally(() => { laufend--; weiterFuellen(); }); }
}
// Gleichartige Fragen gesammelt weglassen (jede einzeln über die API, rücknehmbar je Frage). Ein Klick genügt, „Rückgängig“ öffnet alle
// wieder. Nach einem Fehler steht der Grund beim Knopf, derselbe Knopf macht beim Rest weiter. Der Stand überlebt ein Neuzeichnen:
// Fragenart → { alle, rest, weg: Nummern der Fragen, laeuft }; weg umfasst auch, was ein früherer Versuch weggelassen hat.
const SAMMEL = new Map(), sammelArt = ps => ps[0].art + '/' + ps[0].unterart;
async function sammelIgnorieren(ps, k, status) {
  const art = sammelArt(ps), bisher = SAMMEL.get(art);
  if (bisher && bisher.laeuft) return;
  const ids = ps.map(p => p.id), l = bisher && ids.every(i => bisher.alle.has(i)) ? bisher : { alle: new Set(ids), rest: new Set(ids), weg: [] }, ohneAntwort = new Set();
  const fertig = p => { l.weg.push(p.id); l.rest.delete(p.id); }, wieder = warten(k, T.wartet.weglassen);
  SAMMEL.set(art, l); l.laeuft = true;
  let r = null;
  for (const p of ps.filter(x => l.rest.has(x.id))) {
    r = await paketSenden([p], {
      senden: async () => {
        try { await api(`/api/pruefliste/${p.id}`, { daten: { antwort: 'ignorieren', werte: {}, grund: T.belege.sammelGrund } }); }
        catch (e) {
          if (e.grund !== 'schon_beantwortet' && e.status !== 404) throw e;
          if (!ohneAntwort.has(p)) { l.rest.delete(p.id); return; }              // woanders beantwortet: nichts zu tun, nichts zurückzunehmen
        }
        fertig(p);
      },
      offene: async () => new Set((await api('/api/pruefliste')).pruefpunkte.map(x => x.id)), id: x => x.id, erledigt: fertig,
      nochmal: v => { ohneAntwort.add(p); status.textContent = T.papiere.nochmal(v); } });
    status.textContent = '';
    if (r) break;
  }
  l.laeuft = false; wieder();
  if (r) {
    const e = new ApiFehler(0, { code: 'x', text: (r.stumm ? T.belege.sammelStumm : fehlerText(r.fehler)) + ' ' + T.belege.sammelRest(l.alle.size - l.rest.size, l.alle.size) });
    if (k.isConnected) fehlerAmKnopf(e, k); else { toast(fehlerText(e)); await neuLaden(); }
    return;
  }
  SAMMEL.delete(art);
  toast(T.belege.sammelFertig(l.weg.length), l.weg.length ? () => wiederOeffnen(l.weg) : null);
  await neuLaden();
}

// Gibt es noch gar keinen Beleg, ist auch nichts geklärt oder erledigt: dann steht überall dieselbe leere Ansicht
export const ohneBelege = async () => !(await liste('/api/dokumente?seite=1')).anzahl;
const ersteBelege = (satz, titelId = null, flaeche = null) => leereAnsicht('anfang', { titel: T.belege.ersteTitel, satz, titelId, flaeche, knoepfe: [wahlKnopf({ art: 'haupt', dann: dateien => hochladen(dateien) })] });
// Dazu fällt weg, was erst mit Belegen Sinn hat: Hochladen oben (es steht in der leeren Ansicht), Benachrichtigen und die erledigten Fragen
export function nurErsteBelege() { for (const n of document.querySelectorAll('.fr-seite :is(.fr-kopf,#meldenBei,.fr-erledigt)')) n.remove(); return null; }
async function erledigt(box) {
  const zurueck = el('p', null, el('a', { class: 'fr-zurueck', href: adresse('belege', '', { t: 'pruefen', p: '', b: '', ...(S.pa === 'selbst' ? { pa: '' } : {}) }) }, T.belege.zuOffenen)), k = (...inhalt) => kachel('h-erledigt', T.belege.erledigtTitel, null, null, inhalt, { klasse: 'fr-erledigt-k' });
  // beantwortet und weggelassen, neueste zuerst
  const { pruefpunkte: alle } = await liste('/api/pruefliste?status=alle');
  const pruefpunkte = alle.filter(p => p.status !== 'offen').sort((a, b) => String(b.erledigt || '').localeCompare(String(a.erledigt || '')));
  if (S.pa === 'selbst') { await selbstErledigt(box, zurueck, k, pruefpunkte.filter(p => p.selbst)); return; }
  if (!pruefpunkte.length) { ersetze(box, zurueck, ...(await ohneBelege() ? [nurErsteBelege(), ersteBelege(T.belege.ersteFragen)] : [k(leereAnsicht('klein', { satz: T.belege.erledigtLeer }))])); return; }
  ersetze(box, zurueck, k(await erledigtListe(pruefpunkte)));
}
// Nur was Lotwise von selbst getan hat: Hierher führen das Ergebnis des Hochladens, die Meldung dazu und jede dieser Buchungen (p: ihre Frage)
async function selbstErledigt(box, zurueck, k, pruefpunkte) {
  const alle = () => gehe({ pa: '', p: '' }), tafel = k(pruefpunkte.length ? await erledigtListe(pruefpunkte) : leereAnsicht('klein', { satz: T.belege.selbst.leer })), h = tafel.querySelector('h2');
  ersetze(box, zurueck, schildchen([filterChip(T.belege.selbst.name, T.belege.selbst.marke, alle)], alle), tafel);
  const z = S.p && box.querySelector(`[data-frage="${CSS.escape(S.p)}"]`); if (z) { zeigeStelle(z).scrollIntoView({ block: 'center' }); z.focus({ preventScroll: true }); }
  else if (h.getBoundingClientRect().top > innerHeight / 2) { h.tabIndex = -1; box.scrollIntoView({ block: 'start' }); h.focus({ preventScroll: true }); }   // darüber steht noch das Ergebnis des Hochladens
}
// Statt der Frage steht da, was Lotwise von selbst getan hat (p.selbst, für alle Arten gleich): was, „von selbst“ mit dem Grund am Wort, der Rückweg
const SELBST = {
  depot: { titel: (p, W, depot) => W.depot(depot(p.selbst.depot)), grund: W => W.grundDepot },
  konto: { titel: (p, W, depot) => W.konto(p.daten.konto, depot(p.selbst.depot)), grund: W => W.grundKonto },
  papier: { titel: (p, W) => W.papier(p.daten.bankname || p.selbst.papier), grund: W => W.grundPapier },
  split: { titel: (p, W) => W.split(T.splits.inWorten(p.daten.z, p.daten.n)), grund: (W, p) => W.grundSplit(datum(p.daten.selbst.danach)) },
  kontozeile: { titel: (p, W) => W.kontozeile(...kontozeile(p, W)), grund: W => W.grundKontozeile } };
function kontozeile(p, W) {
  const d = p.daten, u = d.umsatz || {}, b = Number(u.betrag);
  return [W.art[(d.vorschlag || {}).art], b && !VERBORGEN.an ? geld(Math.abs(b), d.waehrung || u.waehrung) : null];
}
async function erledigtListe(pruefpunkte) {
  const dazu = zusaetze(pruefpunkte.map(p => ({ p }))), W = T.belege.selbst;
  const depots = pruefpunkte.some(p => p.selbst && p.selbst.depot) ? await depotListe() : [], depot = k => (depots.find(d => d.id === k) || {}).name || k;
  // was geschah: von selbst (mit Grund am Wort), nichts mehr zu tun, oder die Antwort
  const wie = p => { const s = (p.daten || {}).selbst || {};
    return p.selbst ? erkl(W.marke, SELBST[p.selbst.art].grund(W, p)) : p.loesung !== 'von selbst' ? T.pruef.antwort[p.loesung] || p.loesung : s.depot ? W.zurueckgenommen : s.papier ? W.zusammen : W.erledigt; };
  const danach = async () => { await neuLaden(); nachlauf(); };
  const weg = p => p.selbst ? p.selbst.rueckweg === 'zusammenfuehren' ? knopf(T.durchsicht.zusammenTitel, { 'data-schreibt': '', onclick: () => mit('durchsicht', m => m.zusammenDialog({ name: p.daten.bankname || p.selbst.papier, isin: p.selbst.papier })) }, 'leise') : selbstZurueck(p.id, danach)
    : p.wieder_oeffenbar ? sendeKnopf(T.belege.wiederOeffnen, T.wartet.oeffnen, () => oeffneWieder([p.id]), { worte: wiederWorte }, 'leise') : null;
  return el('ul', { class: 'erledigt-l fr-erledigt-l' }, pruefpunkte.map((p, i) => el('li', { 'data-frage': p.id, tabindex: String(p.id) === S.p ? '-1' : null }, el('span', null, el('b', null, p.selbst ? SELBST[p.selbst.art].titel(p, W, depot) : frage(p).titel),
    el('span', { class: 'sub' }, wie(p), [p.selbst && !p.selbst.buchung ? null : dazu[i], datum((p.erledigt || '').slice(0, 10)), p.ki && T.ki.ueber(p.ki.zugang)].filter(Boolean).map(x => ', ' + x).join(''))), weg(p))));
}
// Ignorierte oder als erledigt markierte Punkte wieder öffnen (alles oder nichts); nach einer Buchung: 409 gebucht
async function oeffneWieder(ids) {
  const r = await api('/api/pruefliste/wieder_oeffnen', { daten: { ids } });
  return { text: T.belege.wiederOffen(r.pruefpunkte.length, r.verworfen), danach: async () => { await neuLaden(); nachlauf(); } };
}
const wiederWorte = e => e.grund === 'gebucht' ? T.belege.schonGebucht : fehlerText(e);
// Als „Rückgängig“ einer Meldung: Der Knopf ist mit ihr schon weg, darum steht auch der Fehler unten
export async function wiederOeffnen(ids) {
  try { const r = await oeffneWieder(ids); toast(r.text); await r.danach(); }
  catch (e) { toast(wiederWorte(e)); if (e.grund === 'zurueckgenommen') await neuLaden(); }
}


let SEITE = 1, ORDNUNG = { sort: '', dir: 'ab' };      // ohne Wahl: zuletzt eingelesen zuerst
const vonVorn = () => { SEITE = ORDNUNG.sort ? Infinity : 1; };   // sortiert wird immer über alle
const einfach = s => s.toLowerCase().replace(/[äöüß]/g, c => ({ ä: 'ae', ö: 'oe', ü: 'ue', ß: 'ss' })[c]);
const artName = d => T.belege.belegart[d.belegart] || d.belegart || '';
// Gesucht wird auf dem Server, über alle Belege. Die Namen der Belegarten kennt nur die Oberfläche: je Wort die passenden dazu
// (eine Belegart ohne Namen steht mit ihrer Kennung da und wird so gefunden)
function suchTeil(q) {
  const worte = einfach(q).split(/\s+/).filter(Boolean), namen = T.belege.belegart;
  const passend = w => [...Object.keys(namen).filter(k => einfach(namen[k]).includes(w)), ...(w in namen ? [] : [w])].join(',');
  return worte.length ? '&' + new URLSearchParams([['q', worte.join(' ')], ...worte.map(w => ['art', passend(w)])]) : '';
}
async function alleBelege(box) {
  const zustand = S.st === 'alle' ? '' : S.st, q = S.q.trim(), docs = [];
  // Die Leiste steht sofort: Wer tippt, während die Antwort noch aussteht, verliert weder Feld noch Buchstaben
  const suche = erklAn(suchFeld({ id: 'bsuche', wert: S.q, platz: T.belege.suchePlatz, name: T.belege.sucheAria, suchen: text => { vonVorn(); gehe({ q: text }, true); } }), T.belege.sucheHilfe);
  const zustaende = el('select', { class: 'feld fr-zustand', id: 'belegeZustand', 'aria-label': T.belege.zustandAria, onchange: e => { vonVorn(); gehe({ st: e.target.value }, true); } },
    Object.entries(T.belege.filter).map(([k, t]) => el('option', { value: k, selected: S.st === k }, t)));
  const chips = alle => schildchen([zustand ? filterChip(T.belege.zustandAria, T.belege.filter[S.st] || S.st, () => { vonVorn(); gehe({ st: STD.st }); }) : null, suchChip(S.q, () => { vonVorn(); gehe({ q: '' }); })],
    alle && (() => { vonVorn(); gehe({ st: STD.st, q: '' }); }));
  const reihe = leiste({ suche, filter: [zustaende] }), treffer = el('div', null, chips(true), laedtBaender());
  ersetze(box, reihe, treffer);
  const pfad = n => '/api/dokumente?seite=' + n + (zustand ? '&zustand=' + zustand : '') + suchTeil(q);
  let anzahl = 0;
  for (let n = 1; n <= SEITE; n++) { const r = await liste(pfad(n)); anzahl = r.anzahl; docs.push(...r.dokumente); if (r.dokumente.length < 50) break; }
  if (!docs.length && !zustand && !q) { nurErsteBelege(); ersetze(box, ersteBelege(T.belege.ersteText)); return; }
  // zu Belegen mit offener Frage führt der Zustand gleich dorthin
  const fragen = docs.some(d => d.zustand === 'pruefung') ? new Map((await liste('/api/pruefliste').catch(() => ({ pruefpunkte: [] }))).pruefpunkte.filter(p => p.dokument_id).map(p => [p.dokument_id, p.id])) : new Map();
  const spalten = [{ k: 'beleg', text: T.belege.sp.beleg }, { k: 'tag', text: T.belege.sp.tag }, { k: 'papier', text: T.belege.sp.papier }, { k: 'zustand', text: T.belege.sp.zustand }];
  // sortiert wird über alle Belege, nicht nur über die schon gezeigten: darum lädt die Wahl den Rest nach
  const o = { ...ORDNUNG, erste: { beleg: 'auf', papier: 'auf', zustand: 'auf' }, setze: (sort, dir) => { ORDNUNG = { sort, dir }; SEITE = Infinity; gehe({}, true); } };
  const gef = o.sort ? sortiert(docs, o, { beleg: d => d.dateiname, tag: d => d.belegdatum, papier: bezugText, zustand: d => T.belege.zustand[d.zustand] || d.zustand }) : docs;
  // jeder Zustand ist einmal erklärt, in seiner ersten Zeile
  const erklaert = new Set(), status = d => { const t = T.belege.zustand[d.zustand] || d.zustand, warum = !erklaert.has(d.zustand) && erklaert.add(d.zustand) && T.belege.zustandErkl[d.zustand];
    return d.zustand === 'pruefung' && fragen.has(d.id) ? el('a', { href: adresse('belege', '', { t: 'pruefen', p: String(fragen.get(d.id)) }) }, t) : d.zustand === 'fehler' ? el('mark', null, warum ? erkl(t, warum) : t) : warum ? erkl(t, warum) : t; };
  if (gef.length > 1) { const s = sortWahl(o, spalten, 'belegeSortieren', T.belege.zuletztEingelesen); s.dataset.teil = 'sortierung'; reihe.append(s); }
  ersetze(treffer, chips(gef.length > 0),
  gef.length ? kachel('h-alle', T.belege.alle, null, null, [el('table', { class: 't schmal fr-belege', 'aria-label': T.belege.alle }, el('thead', null, el('tr', null, kopfZellen(o, spalten), el('th', { scope: 'col' }, el('span', { class: 'vh' }, T.belege.sp.aktion)))),
    el('tbody', null, gef.map(d => el('tr', null, el('th', { scope: 'row' }, belegWeg(d.id, { text: d.dateiname }), el('span', { class: 'sub' }, [artName(d), d.fassungen ? T.belege.fassungen(d.fassungen) : null].filter(Boolean).join(', '))),
      el('td', null, d.belegdatum ? datum(d.belegdatum) : el('span', { class: 'muted klein' }, T.belege.hochgeladen(datum(d.eingang.slice(0, 10))))), el('td', { class: bezugText(d) ? '' : 'nb' }, bezugText(d) || '–'), el('td', null, status(d)), el('td', { class: 'fr-aktion' }, menueEl(d)))))),
    anzahl > 50 ? el('p', { class: 'fr-mehr' }, mehrKnopf(docs.length >= anzahl, T.zeigen.weitere(Math.min(50, anzahl - docs.length)), () => { SEITE++; gehe({}, true); }, () => { SEITE = 1; gehe({}, true); }, { id: 'belegeWeiter' })) : null], { stumm: true }) : leereAnsicht('treffer', { satz: T.belege.keineText, nurSuche: !zustand, zurueck: () => { vonVorn(); gehe({ q: '', st: 'alle' }, true); } }));
}
// Aktionen eines Belegs; eingelesen am, der gebuchte Betrag und die Fassungen stehen mit darin
function menueEl(d) {
  const b = d.buchungen && d.buchungen[0] ? buchungAusDepot(d.buchungen[0].id) : null, fassungen = el('div');
  // die weiteren Fassungen erst beim Öffnen holen
  const nachladen = () => { if (d.fassungen && !fassungen.childElementCount) liste(`/api/dokumente/${d.id}`).then(r => ersetze(fassungen, r.fassungen.map(f => belegWeg(f.id, { text: T.belege.fassungVom(datum(f.eingang.slice(0, 10))) })))).catch(() => {}); };
  return zeilenMenue(d.dateiname, 'beleg-' + d.id, [belegWeg(d.id, { von: d.dateiname }), fassungen, [T.fragen.knopf.neu_lesen, k => senden(k, T.wartet.lesen, () => nochmalLesen(d))],
    (d.buchungen || []).length ? null : [T.belege.loeschen, () => loeschDialog(d)]],
  { text: (d.buchungen || []).length ? T.belege.neuLesenMenue : T.belege.aktionenMenue, vorab: el('p', { class: 'muted klein' }, T.belege.eingelesenAm(zeitpunkt(d.eingang)), b ? [el('br'), T.belege.sp.betrag + ': ' + eur(b.betrag, 2, true)] : null), beimOeffnen: nachladen });
}
async function nochmalLesen(d) {
  const r = await api(`/api/dokumente/${d.id}/neu_lesen`, { methode: 'POST' });
  return { text: r.geaendert ? T.belege.neuGelesen : T.belege.neuUnveraendert, danach: async () => { await neuLaden(); nachlauf(); } };
}
function bezugText(d) {
  const b = d.buchungen && d.buchungen[0] ? buchungAusDepot(d.buchungen[0].id) : null;
  return b ? papier(b.isin).name : '';
}
// nur Dokumente ohne Buchungsbezug; Fassungen, Extrakte und Datei gehen mit
function loeschDialog(d) {
  rueckfrage({ frage: T.belege.loeschTitel, gegenstand: d.dateiname, folge: T.belege.loeschFolge, zurueck: T.akt.nichtZurueck, bleibt: T.belege.loeschBleibt, tat: T.belege.loeschKnopf, wartet: T.wartet.loeschen,
    tun: async () => { await api(`/api/dokumente/${d.id}`, { methode: 'DELETE', daten: {} }); return T.belege.geloescht; } });
}
