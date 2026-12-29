// Charts, Reiter „Vergleich“: viele Linien in einem Bild, daneben ihre Liste. Den Rahmen der Seite baut charts.js; box steht schon im Dokument.
// Filter sagt, welche Käufe zählen (K.gef, K.offenGef), S.li, was daraus eine Linie wird, wahlLesen(), welche Linien zu sehen sind.
// Ein Häkchen oder eine Auswahl schreibt nur die Adresse (merke) und zeichnet Bild und Zeilen nach: So bleiben Fokus, Rollstelle und Fadenkreuz.
import { $, el, ersetze } from '../dom.js';
import { D, E, depotName, depotsMitTranchen, papier } from '../daten.js';
import { datum, eur, kompakt, pct } from '../format.js';
import { DIM, annahme, filtere, ggIndex, gruppe, indexReihe, linienVon, ohneLinie, reihen } from '../rechnen.js';
import { S, STD, filterLesen, filterText, gehe, merke, seitenLink, wahlLesen, wahlText } from '../zustand.js';
import { T } from '../texte.js';
import { B, BF, PF, kachel, knopf, leer, leereAnsicht, mehrKnopf, segment } from '../ui/bausteine.js';
import { strichProbe, vieleLinien } from '../ui/diagramme.js';
import { erklAn } from '../ui/erklaerung.js';
import { filterKnopf, leiste, suchFeld } from '../ui/leiste.js';
import { oeffnen } from '../ui/maske.js';
import { chipZahl, chips, dimWert, indexMehr, indexWeg, leereAuswahl, offenLink } from '../ui/rahmen.js';
import { kopfZellen, sortiert } from '../ui/sortieren.js';
import { ttK, ttZ } from '../ui/tooltip.js';
import { kopfVon, ohneVon } from './uebersicht.js';

const ALLES = '*';                                     // Schlüssel von „Alles zusammen“ in der Adresse
const MAX = 50, ANFANG = 10, HEFTE = 4, ZEILEN = 100, AB = 150;
const EINZELN = new Set(['papier', 'kauf']);           // Gruppen beginnen mit allen Linien, Papiere und Käufe mit den größten
// Gilt für diesen Besuch und bis eine Linie etwas anderes ist: Reihenfolge der Liste, angeheftete Linien, Rollstelle, ob alle Zeilen dastehen
const neueSicht = li => ({ li, ordnung: { sort: 'wert', dir: 'ab' }, heft: [], rollen: 0, alle: false });
let SICHT = neueSicht('');
const art = () => Object.hasOwn(T.charts.vergleich.je, S.li) ? S.li : STD.li;

// ---------- Rechnen (rechnen.js), gemerkt in K.merk ----------
// Alle Linien dieser Auswahl, „Alles zusammen“ zuerst. grund: warum es keine Linie gibt (ohneLinie)
function linienDa(K, li) {
  const k = 'vergleich|' + li;
  if (K.merk[k]) return K.merk[k];
  const rs = kopfVon(K).rs, l = linienVon(rs, K.offenGef, li, papier), jeName = new Map();
  for (const x of l) jeName.set(x.name, (jeName.get(x.name) || 0) + 1);
  return K.merk[k] = [{ schluessel: ALLES, name: T.charts.vergleich.alles, ts: rs.map(r => r.t), rs, offene: K.offenGef, gesamt: true, wert: Infinity }, ...l].map(x => {
    const g = x.rs.length ? gruppe(E, x.rs) : null, gi = g && ggIndex(g), an = annahme([...x.rs, ...x.offene]), gleich = !x.gesamt && li === 'kauf' && jeName.get(x.name) > 1;
    const einsatz = gi && !gi.fehlt ? g.einsatz : 0;
    return { ...x, g, gi, an, name: x.gesamt || EINZELN.has(li) ? x.name : dimWert(li, x.name), gleich,
      grund: ohneLinie(x.rs, x.offene, g),
      index: einsatz > 0 ? gi.index / einsatz : null };
  });
}
// Reihen je Tag: jede Linie wird einmal gerechnet, wenn sie das erste Mal zu sehen ist. Alle liegen auf der Achse ab dem ersten Kauf der Auswahl.
function reihenVon(K, li, linien) {
  const M = K.merk.vergleichReihen || (K.merk.vergleichReihen = { je: new Map(), index: new Map(), tage: [] }), k = l => l.gesamt ? ALLES : li + '|' + l.schluessel;
  const neu = linien.filter(l => !M.je.has(k(l)));
  if (neu.length) {
    const erster = kopfVon(K).rs.reduce((a, r) => !a || r.t.datum < a.datum ? r.t : a, null), r = reihen(E, D, [{ schluessel: '', ts: [erster] }, ...neu], K.ZR);
    M.tage = r.tage; neu.forEach((l, i) => M.je.set(k(l), r.linien[i + 1]));
  }
  return { tage: M.tage, von: l => M.je.get(k(l)), index: l => {
    if (!M.index.has(k(l))) M.index.set(k(l), indexReihe(E, D, l.ts, K.ZR, K.OPT.index, M.tage));
    return M.index.get(k(l));
  } };
}
// Käufe und Verkäufe als ▲ und ▼; ein Übertrag zwischen eigenen Depots ist keins von beiden. Was enger als ein Zeichen liegt, bekommt nur eines
function markenVon(l, tage, von) {
  const n = tage.length, i0 = E.tagDecke(tage[0]), stelle = d => Math.min(E.tagDecke(d) - i0, n - 1), aus = [];
  const lege = (form, tageListe) => { let zuletzt = -Infinity; for (const i of tageListe.map(stelle).sort((a, b) => a - b)) if (i >= 0 && i - zuletzt >= n / 100) { aus.push({ i, form }); zuletzt = i; } };
  lege('auf', l.rs.filter(r => !r.t.uebertrag && !(von && r.t.datum < von)).map(r => r.t.datum));
  lege('ab', l.rs.flatMap(r => r.abgIn.filter(a => !a.uebertrag).map(a => a.datum)));
  return aus;
}
// Linien, die alle übrigen flach drücken: höchstens drei, deren größter Ausschlag mehr als das Dreifache des nächsten ist
function ausreisser(linien) {
  const l = linien.filter(x => !x.gesamt).map(x => [x.werte.reduce((a, v) => v == null ? a : Math.max(a, Math.abs(v)), 0), x.schluessel]).sort((a, b) => b[0] - a[0]);
  for (let k = 1; k <= 3 && k < l.length - 1; k++) if (l[k - 1][0] > 1 && l[k - 1][0] > 3 * l[k][0]) return l.slice(0, k).map(x => x[1]);
  return [];
}

// ---------- Der Reiter ----------
export function vergleichReiter(box, K) {
  const C = T.charts.vergleich, li = art(), euro = S.ma === 'eur', mass = euro ? C.gewinn : C.rendite, da = K.gef.length + K.offenGef.length > 0;
  if (SICHT.li !== li) SICHT = neueSicht(li);
  const oben = leiste({
    ansicht: el('select', { class: 'feld', id: 'chLinien', 'aria-label': C.linien, onchange: e => gehe({ li: e.target.value, wa: '', hl: '' }) }, Object.entries(C.je).map(([k, t]) => el('option', { value: k, selected: k === li }, t))),
    suche: suchFeld({ id: 'suche', wert: S.q, platz: T.kaeufe.suchePlatz, name: T.kaeufe.sucheAria, suchen: q => gehe({ q }, true) }),
    mehr: filterKnopf('filterBtn', chipZahl(), () => filterFenster(K)),
    ausgabe: [segment(C.mass, [['', C.prozent], ['eur', C.euro]], euro ? 'eur' : '', ma => gehe({ ma }))],
  });
  if (!da) { ersetze(box, oben, chips({ ohneWeg: true }), leereAuswahl(K, K.alleD.length + K.offenR.length > 0, { treffer: T.leer.keinKauf, zeitraum: T.ueb.keinBestand })); return; }

  const alle = linienDa(K, li), zeichenbar = alle.filter(l => !l.grund), je = new Map(zeichenbar.map(l => [l.schluessel, l])), index = K.OPT.index;
  const groessteVon = (l, n) => l.slice(0, n).map(x => x.schluessel), vorgabeVon = l => groessteVon(l, EINZELN.has(li) ? ANFANG + (l[0] && l[0].gesamt ? 1 : 0) : MAX);
  const groesste = n => groessteVon(zeichenbar, n), vorgabe = vorgabeVon(zeichenbar);
  // Was ohne Suche und Filter angehakt wäre, solange niemand etwas gewählt hat
  const gefiltert = K.gef.length + K.offenGef.length !== K.alleD.length + K.offenR.length;
  const vorgabeAlle = () => gefiltert ? vorgabeVon(linienDa({ ...K, gef: K.alleD, offenGef: K.offenR, merk: K.merk.ohneFilter ||= {} }, li).filter(l => !l.grund)) : vorgabe;
  let drin = new Set(), hl = null, hell = null, bild = null;
  const lies = () => {
    drin = new Set([...new Set(wahlLesen() || vorgabe)].filter(k => je.has(k)).slice(0, MAX));
    hl = drin.has(S.hl) ? S.hl : null;
    SICHT.heft = SICHT.heft.filter(k => drin.has(k));
  };
  // Was der Filter gerade ausblendet, bleibt in der Adresse angehakt. Wer nur eine Linie auswählt, ändert an den Häkchen nichts, und wer wieder
  // bei der Vorgabe ist, hat nichts gewählt: Dann nennt die Adresse keine Linien, und nach einem Wechsel des Filters gilt dessen Vorgabe
  function setze(neu, gewaehlt, ganz) {
    const wie = l => l.length === neu.length && l.every(k => neu.includes(k)), rest = () => (wahlLesen() || vorgabeAlle()).filter(k => !je.has(k));
    merke({ ...(wie([...drin]) ? {} : { wa: !gefiltert && wie(vorgabe) ? '' : wahlText([...neu, ...rest()]) }), hl: gewaehlt || '' });
    lies();
    if (ganz) tabelle();
    stand(); zeilen.forEach(z => z.stelle()); zeichne();
  }
  const voll = () => drin.size >= MAX, haken = k => { if (drin.has(k)) setze([...drin].filter(x => x !== k), k === hl ? null : hl); else if (!voll()) setze([...drin, k], hl); };
  const waehle = k => { if (k == null || k === hl) setze([...drin], null); else if (drin.has(k)) setze([...drin], k); else if (!voll()) setze([...drin, k], k); };

  // ---------- Bild ----------
  const cBild = el('div', { class: 'diagramm', id: 'chBild' }), notiz = el('div', { id: 'chNotiz' });
  const text = euro ? v => eur(v, 0, true) : v => pct(v), achse = euro ? kompakt : v => pct(v, false).replace(',0 %', ' %');   // „20 %“ statt „20,0 %“
  function zeichne() {
    const linien = zeichenbar.filter(l => drin.has(l.schluessel));
    if (!linien.length) {
      for (const a of ['role', 'aria-label', 'tabindex']) cBild.removeAttribute(a);
      cBild.onkeydown = cBild.onblur = null; bild = null;
      ersetze(cBild, leereAnsicht('klein', { satz: zeichenbar.length ? C.keine : C.unmoeglich })); ersetze(notiz);
      return;
    }
    const R = reihenVon(K, li, linien), roh = linien.map(l => R.von(l)), feld = euro ? 'gewinn' : 'rendite';
    // Ohne gewählten Zeitraum reicht das Bild vom ersten bis zum letzten Tag der gezeigten Linien
    const ab = K.ZR.von ? 0 : Math.min(...roh.map(r => r.gewinn.findIndex(v => v != null))), bis = K.ZR.von ? R.tage.length : Math.max(...roh.map(r => r.gewinn.findLastIndex(v => v != null))) + 1;
    const x = R.tage.slice(ab, bis), gezeigt = linien.map((l, i) => ({ schluessel: l.schluessel, name: l.name, gesamt: l.gesamt, werte: roh[i][feld].slice(ab, bis), marken: l.schluessel === hl ? markenVon(l, x, K.ZR.von) : null }));
    const zu = euro || !index ? null : je.get(hl) || (drin.has(ALLES) ? je.get(ALLES) : null), ix = zu && R.index(zu), mitIndex = ix && !ix.fehlt ? ix.rendite.slice(ab, bis) : null;
    const wo = new Map(linien.map((l, i) => [l.schluessel, i])), zeile = (k, i, mitGewinn) => { const n = wo.get(k), v = gezeigt[n].werte[i]; return v == null ? null : ttZ(gezeigt[n].name, mitGewinn && !euro ? [text(v), ', ', eur(roh[n].gewinn[i + ab], 0, true)] : text(v)); };
    bild = vieleLinien(cBild, { x, linien: gezeigt, index: mitIndex ? { name: index, werte: mitIndex } : null, gewaehlt: hl, geheftet: SICHT.heft, fmt: achse, wert: text, titel: C.bild(mass.titel, linien.length),
      tip: (i, k) => [ttK(datum(x[i])), k ? zeile(k, i, true) : null, SICHT.heft.filter(h => h !== k).map(h => zeile(h, i)), mitIndex && mitIndex[i] != null ? ttZ(C.indexWie(index, zu.name), text(mitIndex[i]), 'b-neutral') : null],
      beiHervor: k => { hebe(k, true); if (k) inSicht(k); }, beiWahl: k => { waehle(k); if (k) inSicht(k); } });
    if (hell) bild.hervor(hell);
    const raus = euro ? [] : ausreisser(gezeigt);
    ersetze(notiz, ix && ix.fehlt ? el('p', { class: 'zusatzzeile' }, C.indexFehlt(ix.fehlt), indexWeg(K, li + '|' + zu.schluessel, zu.ts, cBild)) : null,
      raus.length ? el('p', { class: 'zusatzzeile', id: 'chFlach' }, C.flach(raus.map(k => je.get(k).name)), ' ', el('button', { type: 'button', class: 'ub-link', onclick: () => { setze([...drin].filter(k => !raus.includes(k)), raus.includes(hl) ? null : hl); cBild.focus({ preventScroll: true }); } }, C.wegnehmen(raus.length))) : null);
  }
  // Hervorheben zeichnet nur Klassen um; ausBild: Das Bild weiß es schon
  function hebe(k, ausBild) {
    if (k === hell) return;
    for (const [s, an] of [[hell, false], [k, true]]) { const z = zeilen.get(s); if (z) z.tr.classList.toggle('hervor', an); }
    hell = k;
    if (!ausBild && bild) bild.hervor(k);
  }

  // ---------- Liste ----------
  const zeilen = new Map(), rolle = el('div', { class: 'ch-rolle', id: 'chListe', onscroll: () => { SICHT.rollen = rolle.scrollTop; } }), standBox = el('div', { class: 'ch-stand' });
  // nur die Liste rollt, nie die Seite
  function inSicht(k) {
    const z = zeilen.get(k); if (!z) return;
    const t = z.tr.offsetTop, h = z.tr.offsetHeight, kopf = rolle.querySelector('thead').offsetHeight;
    if (t - kopf < rolle.scrollTop) rolle.scrollTop = t - kopf; else if (t + h > rolle.scrollTop + rolle.clientHeight) rolle.scrollTop = t + h - rolle.clientHeight;
  }
  const alleKnopf = knopf('', { id: 'chAlle', onclick: () => { if (alleKnopf.getAttribute('aria-disabled')) return; const w = alleDrin() ? vorgabe : groesste(MAX); setze(w, w.includes(hl) ? hl : null, true); } }, 'leise mini');
  const keineKnopf = knopf(C.keineZeigen, { id: 'chKeine', onclick: () => { if (drin.size) setze([], null); } }, 'leise mini');
  const satz = el('span', { role: 'status' }), grenze = el('p', { class: 'zusatzzeile', id: 'chGrenze' }, C.grenze(MAX));
  const alleDrin = () => groesste(MAX).every(k => drin.has(k));
  function stand() {
    const alles = alleDrin(), viele = zeichenbar.length > MAX, sperre = (k, an) => an ? k.setAttribute('aria-disabled', 'true') : k.removeAttribute('aria-disabled');
    satz.textContent = alles && viele ? C.groesste(drin.size, zeichenbar.length) : C.stand(drin.size, zeichenbar.length);
    alleKnopf.textContent = alles && vorgabe.length < Math.min(MAX, zeichenbar.length) ? C.groessteZeigen(ANFANG) : viele ? C.linienZeigen(MAX) : C.alle;
    sperre(alleKnopf, alles && vorgabe.length >= Math.min(MAX, zeichenbar.length)); sperre(keineKnopf, !drin.size);
    grenze.hidden = !(voll() && viele);
  }
  const weg = (wort, ziel, wohin) => [el('mark', null, wort), ' ', el('a', { href: ziel }, wohin)];
  // Was unter dem Namen steht: warum es keine Linie gibt oder was an ihr anders ist als an den übrigen
  function zusatz(l) {
    const aus = [], halten = [...l.rs, ...l.offene].some(r => r.endStk > 0), t = l.rs.length ? l.rs[0].t : l.offene[0] && l.offene[0].t;
    const verkaeufe = l.rs.flatMap(r => r.abgIn.filter(a => !a.uebertrag).map(a => a.datum)).sort();
    if (l.gleich) aus.push([depotsMitTranchen().length > 1 ? depotName(t.depot) + ', ' : '', T.kaeufe.nStueck(t.stueck.toLocaleString('de-DE', { maximumFractionDigits: 6 }))]);
    if (l.grund === 'preis') aus.push(weg(T.kauf.offenTitel(t), offenLink(l.offene.map(r => r.t.id)), t.erloes_offen ? T.offen.erloesEintragen : T.offen.eintragen));
    else if (l.grund === 'kurs') aus.push(weg(T.kaeufe.kursFehlt, seitenLink('einstellungen', 'h-pap'), T.kaeufe.ergaenzen));
    else if (l.grund === 'uebertragen') aus.push(T.kaeufe.uebertragen);
    else if (l.grund === 'leer') aus.push(C.ohneBestand);
    else if (l.grund === 'null') aus.push(C.nullPreis);
    else if (!halten && verkaeufe.length) aus.push(C.verkauft(datum(verkaeufe.at(-1))));
    if (!l.grund && l.an) aus.push(T.rahmen.ohneKurs(l.an.n));
    if (l.grund !== 'preis' && l.offene.length) aus.push(T.offen.anzahl(l.offene.length, l.offene.some(r => r.t.erloes_offen)));
    if (l.schluessel === '–' && !EINZELN.has(li)) aus.push(el('a', { href: seitenLink('einstellungen', 'h-pap') }, T.ueb.angabenErgaenzen));
    return aus.map(x => el('span', { class: 'sub' }, x));
  }
  function zeile(l) {
    const k = l.schluessel, ohne = l.grund === 'preis' || l.grund === 'kurs', an = el('input', { type: 'checkbox', tabindex: '-1', disabled: !!l.grund, 'aria-label': C.zeigen(l.name), onclick: e => { if (e.currentTarget.getAttribute('aria-disabled')) e.preventDefault(); else haken(k); } });
    const name = l.grund ? el('span', { class: 'ch-name' }, l.name) : el('button', { type: 'button', class: 'ch-name', tabindex: '-1' }, l.name);
    const strich = el('span', { class: 'diagramm ch-strich' }), heftKnopf = knopf('', { onclick: () => { SICHT.heft = SICHT.heft.includes(k) ? SICHT.heft.filter(x => x !== k) : [...SICHT.heft, k]; zeilen.forEach(z => z.stelle()); zeichne(); } }, 'leise mini');
    const heft = el('span', { class: 'sub ch-heft', hidden: true });
    const tr = el('tr', { class: l.grund ? null : 'klick', 'data-linie': k }, el('td', { class: 'wahl' }, an), el('th', { scope: 'row' }, name, zusatz(l), l.grund ? null : heft),
      el('td', { class: 'n' }, ohne ? leer() : euro ? BF(l.g.gewinn) : l.g.rendite == null ? leer() : PF(l.g.rendite)),
      index ? el('td', { class: 'n' }, ohne ? leer() : euro ? l.gi ? indexMehr(l.gi.diff) : leer() : l.index == null ? leer() : el('span', { class: 'num' }, pct(l.index))) : null);
    let zuletzt = '';
    const stelle = () => {
      if (l.grund) return;
      const drinnen = drin.has(k), wahl = k === hl, nr = SICHT.heft.indexOf(k);
      an.checked = drinnen;
      if (!drinnen && voll()) an.setAttribute('aria-disabled', 'true'); else an.removeAttribute('aria-disabled');
      name.setAttribute('aria-pressed', String(wahl)); tr.classList.toggle('aktiv', wahl);
      const zustand = nr >= 0 ? `heft-${nr}-${wahl}` : wahl ? SICHT.heft.length < HEFTE ? 'frei' : 'voll' : '';
      if (zustand === zuletzt) return;
      zuletzt = zustand; heft.hidden = !zustand;
      heftKnopf.textContent = nr >= 0 ? C.loesen : C.anheften; heftKnopf.setAttribute('aria-label', (nr >= 0 ? C.loesenAria : C.anheftenAria)(l.name)); erklAn(heftKnopf, C.heftErkl);
      ersetze(strich, nr >= 0 && !wahl ? strichProbe(nr) : null);
      strich.hidden = nr < 0 || wahl;
      if (zustand === 'voll') ersetze(heft, C.heftVoll); else if (heftKnopf.parentElement !== heft) ersetze(heft, strich, heftKnopf);
    };
    return { l, tr, stelle, ziele: l.grund ? [] : [an, name] };
  }
  // Mit Tab kommt man auf eine Zeile, mit den Pfeilen von Zeile zu Zeile
  function erreichbar(tr) { zeilen.forEach(z => z.ziele.forEach(n => { n.tabIndex = z.tr === tr ? 0 : -1; })); }
  const zeileVon = n => n instanceof Element && n.closest('tr[data-linie]');
  function taste(e) {
    if (!e.target.matches('.ch-name,input')) return;
    const l = [...zeilen.values()].filter(z => z.ziele.length), i = l.findIndex(z => z.tr === zeileVon(e.target)), n = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: l.length - 1 }[e.key];
    if (n != null) { e.preventDefault(); if (l[n]) l[n].ziele[e.target.matches('input') ? 0 : 1].focus(); }
    else if (e.key === ' ' && e.target.matches('button')) { e.preventDefault(); if (!e.repeat) haken(l[i].l.schluessel); }
  }
  function tabelle() {
    const o = { ...SICHT.ordnung, erste: { name: 'auf' }, setze: (sort, dir) => { SICHT.ordnung = { sort, dir }; SICHT.rollen = 0; gehe({}, true); } };
    const wert = { wert: l => l.wert, name: l => l.name, zahl: l => !l.g || l.grund === 'kurs' ? null : euro ? l.g.gewinn : l.g.rendite, index: l => !l.g || l.grund === 'kurs' ? null : euro ? l.gi && l.gi.diff : l.index };
    const [gesamt, ...rest] = alle, ordnung = sortiert(rest, o, wert), kurz = rest.length > AB && !SICHT.alle;
    zeilen.clear();
    for (const l of [gesamt, ...(kurz ? ordnung.filter((l, i) => i < ZEILEN || drin.has(l.schluessel)) : ordnung)]) zeilen.set(l.schluessel, zeile(l));
    const aktiv = zeilen.get(hl) || [...zeilen.values()].find(z => z.ziele.length);
    const klick = e => { const tr = zeileVon(e.target); if (tr && !e.target.closest('a,input,.ch-heft button') && je.has(tr.dataset.linie)) waehle(tr.dataset.linie); };
    ersetze(rolle, el('table', { class: 't' }, el('caption', { class: 'vh' }, C.liste),
      el('thead', null, el('tr', null, el('th', { scope: 'col', class: 'wahl' }, el('span', { class: 'vh' }, C.imBild)),
        kopfZellen(o, [{ k: 'name', text: C.kopf.linie, erkl: EINZELN.has(li) ? null : C.jeErkl }, { k: 'zahl', text: mass.titel, klasse: 'n', erkl: euro ? T.erkl.sp.gewinn : T.erkl.sp.rendite },
          ...(index ? [{ k: 'index', text: euro ? T.kaeufe.kopf.idx : C.kopf.index, klasse: 'n', erkl: euro ? T.erkl.sp.idx : T.erkl.index }] : [])]))),
      el('tbody', { onclick: klick, onkeydown: taste, onpointerover: e => { const tr = zeileVon(e.target); if (tr) hebe(tr.dataset.linie); }, onpointerleave: () => hebe(null),
        onfocusin: e => { const tr = zeileVon(e.target); if (tr) { hebe(tr.dataset.linie); if (e.target.matches('.ch-name,input')) erreichbar(tr); } }, onfocusout: e => { if (!e.currentTarget.contains(e.relatedTarget)) hebe(null); } }, [...zeilen.values()].map(z => z.tr)),
      euro ? fuss(gesamt) : null),
    kurz ? el('div', { class: 'fuss-z' }, mehrKnopf(false, T.zeigen.alle(rest.length), () => { SICHT.alle = true; gehe({}, true); }, null, { id: 'alleZeilen' })) : null);
    if (aktiv) erreichbar(aktiv.tr);
    zeilen.forEach(z => z.stelle());
  }
  // Nur in Euro, denn Prozente addiert man nicht: Summe der Linien, dann was zu keinem Papier gehört, dann der Gewinn wie unter „Papiere“
  function fuss(gesamt) {
    const ohne = ohneVon(K), z = (name, v) => el('tr', null, el('td', { class: 'wahl' }), el('th', { scope: 'row' }, name), el('td', { class: 'n' }, v), index ? el('td') : null);
    if (!gesamt.g) return null;
    return el('tfoot', null, z(C.summe, BF(gesamt.g.gewinn)), ohne.length ? [z(T.ueb.teile.ohne, B(ohne.reduce((s, x) => s + x.betrag, 0))), z(T.kaeufe.gewinnGesamt, BF(kopfVon(K).gewinn))] : null);
  }

  lies(); tabelle(); stand();
  ersetze(standBox, satz, el('span', { class: 'r' }, alleKnopf, keineKnopf), grenze);
  ersetze(box, oben, chips(), kachel('h-ch-vergleich', mass.kachel, mass.erkl, null,
    el('figure', { id: 'cVergleich', class: 'ch-vergleich' + (euro ? ' euro' : '') }, el('div', { class: 'ch-bild' }, cBild, notiz), el('div', { class: 'ch-seite' }, standBox, rolle))));
  rolle.scrollTop = SICHT.rollen;
  zeichne();
}

// Filter: Papier, Branche, Land, Region. Andere Merkmale, die auf „Papiere“ gesetzt sind, bleiben; ihre Schildchen stehen daneben
const MERKMALE = ['branche', 'land', 'region', 'papier'];
function filterFenster(K) {
  const f = filterLesen(), dlg = $('formular'), alle = [...K.alleD, ...K.offenR];
  const merkmal = k => {
    const zahl = new Map(); for (const r of alle) { const w = String(DIM[k](r, papier)); zahl.set(w, (zahl.get(w) || 0) + 1); }
    for (const w of f[k] || []) if (!zahl.has(w)) zahl.set(w, 0);
    return el('fieldset', { class: 'feldgruppe' }, el('legend', null, T.dim[k]), [...zahl.keys()].sort((a, b) => (a === '–') - (b === '–') || dimWert(k, a).localeCompare(dimWert(k, b), 'de')).map(w =>
      el('label', { class: 'schalter' }, el('input', { type: 'checkbox', name: k, value: w, checked: (f[k] || []).includes(w) }), el('span', null, dimWert(k, w), ' ', el('span', { class: 'muted klein' }, String(zahl.get(w)))))));
  };
  const zeigen = el('button', { class: 'knopf haupt', value: 'ok' });
  const form = el('form', { method: 'dialog' }, el('h2', { id: 'h-formular' }, T.kaeufe.filterTitel), el('div', { class: 'wp-merkmale' }, MERKMALE.map(merkmal)),
    el('div', { class: 'fuss' }, knopf(T.filterleiste.zurueck, { onclick: () => { dlg.close(); gehe({ f: filterText(f.depot ? { depot: f.depot } : {}) }); } }, 'leise'), zeigen));
  const gewaehlt = () => { const fd = new FormData(form), nf = { ...f }; for (const k of MERKMALE) nf[k] = fd.getAll(k); return nf; };
  const zaehlen = () => { zeigen.textContent = T.kaeufe.zeigen(filtere(alle, gewaehlt(), S.q, papier).length); };
  form.addEventListener('change', zaehlen); zaehlen();
  oeffnen(dlg, { klasse: 'filter breit wp-filter fester-fuss', titelId: 'h-formular', inhalt: form });
  dlg.onclose = () => { if (dlg.returnValue === 'ok') gehe({ f: filterText(gewaehlt()) }); };
}
