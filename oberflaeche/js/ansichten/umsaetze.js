// Seite „Konten“: zuerst die Monate (GET /api/bewegungen/monate), dann jede Kontobewegung, dazu Bankkonten und Regeln (uf: a=…). Alles Filtern im Server (GET /api/bewegungen), die Filter stehen in der Adresse
// (uf=…); je Änderung eine Anfrage, Eingaben entprellt. Kontowahl in zwei Gruppen: Bankkonten der Depots und weitere Bankkonten
// (die Depotwahl der App wählt nur vor). „Beträge verbergen“: Beträge, Salden, Summen und Betragsfilter als Platzhalter,
// Verwendungszweck und Gegenpartei privater Zeilen als „Text verborgen“.
import { $, el, ersetze, svg } from '../dom.js';
import { D, STATUS, datenstand, depotName, liste } from '../daten.js';
import { api } from '../api.js';
import { MINUS, PLATZ_Z, VERBORGEN, betrag, datum, eur, heute } from '../format.js';
import { S, adresse, filterLesen, gehe } from '../zustand.js';
import { T } from '../texte.js';
import { erklAn } from '../ui/erklaerung.js';
import { ladeFehler } from '../ui/felder.js';
import { abschnitt, aufklapper, haken, hinweis, kachel, knopf, laedtBaender, laedtText, leereAnsicht, mehrKnopf, reiter, segment } from '../ui/bausteine.js';
import { wahlKnopf } from '../ui/ablage.js';
import { schmal } from '../ui/breite.js';
import { belegWeg } from '../ui/beleg.js';
import { zeilenMenue } from '../ui/menue.js';
import { filterChip, filterKnopf, leiste, schildchen, suchChip, suchFeld } from '../ui/leiste.js';
import { kauftag } from '../rechnen.js';
import { mit } from '../laden.js';
import { senden } from '../ui/senden.js';
import { oeffnen } from '../ui/maske.js';
import { kaufLink, kopf } from '../ui/rahmen.js';
import { blatt } from './pruefung.js';
import { bankkontenTafel, kontobuchungenTafel } from './bankkonten.js';
import { abgleichTafel, artKnopf, einordnenLeiste, fokusWieder, kontobuchungKnopf } from './einordnen.js';

const ARTEN = Object.keys(T.umsaetze.art);
const SCHLUESSEL = ['a', 'bk', 'q', 'von', 'bis', 'min', 'max', 'r', 'art', 'z', 'o'];

// Filter der Seite aus der Adresse (ein Parameter uf, darin eigene Schlüssel) und zurück
export function umsFilter() {
  const p = new URLSearchParams(S.uf || ''), f = {};
  for (const k of SCHLUESSEL) if (p.get(k)) f[k] = p.get(k);
  return f;
}
// Ansicht: ohne Angabe die Monate; wer mit einem Filter kommt (auch von einer Adresse von früher) oder sucht, will die Zeilen sehen
const ANSICHTEN = ['monate', 'liste', 'konten'];
const ansichtVon = f => ANSICHTEN.includes(f.a) && !(f.a === 'monate' && f.q) ? f.a : Object.keys(f).some(k => k !== 'a' && k !== 'bk') ? 'liste' : 'monate';
const setze = (neu, ersetzen = false) => {     // jede Änderung ein Eintrag im Verlauf: „Zurück“ stellt die Filter wieder her
  const f = { ...umsFilter(), ...neu }, p = new URLSearchParams();
  for (const k of SCHLUESSEL) if (f[k]) p.set(k, f[k]);
  gehe({ uf: p.toString() }, ersetzen);
};

// Gewählte Bankkonten: Kennung, Depot (d:<id>), alle weiteren (w) oder alle (''); ohne Wahl wählt die Depotwahl der App vor
// (nur ihr Depot). Wer dann „Alle Bankkonten“ wählt, bekommt sie: das steht als „alle“ in der Adresse.
const vorwahl = () => { const gew = filterLesen().depot || []; return gew.length === 1 ? 'd:' + gew[0] : ''; };
const kontenWahl = f => f.bk === 'alle' ? '' : f.bk || vorwahl();
function apiFilter(f, konten) {
  const q = new URLSearchParams(), bk = kontenWahl(f);
  if (bk.startsWith('d:')) q.set('depot', bk.slice(2));
  else if (bk === 'w') q.set('konto', konten.filter(k => !k.depot && k.umfang === 'alle').map(k => k.id).join(',') || 'konto:keins');
  else if (bk) q.set('konto', bk);
  for (const [k, a] of [['q', 'q'], ['von', 'von'], ['bis', 'bis'], ['min', 'min'], ['max', 'max'], ['r', 'richtung'], ['art', 'art'], ['z', 'zustand']])
    if (f[k]) q.set(a, f[k]);
  if (f.o === 'alt') q.set('folge', 'alt');
  return { q, bk };
}
// gewählte Bankkonten (für Abdeckung und Lücken)
function gewaehlt(bk, konten) {
  const sichtbar = konten.filter(k => k.umfang === 'alle');
  if (!bk) return sichtbar;
  if (bk === 'w') return sichtbar.filter(k => !k.depot);
  if (bk.startsWith('d:')) return sichtbar.filter(k => k.depot === bk.slice(2));
  return sichtbar.filter(k => k.id === bk);
}

// Geld, das sich bewegt, ist kein Gewinn: Beträge stehen hier mit Vorzeichen, nie in Farbe
const zahl = (v, plus) => { const t = betrag(v).replace(/^-/, MINUS); return plus && v > 0 && !VERBORGEN.an ? '+' + t : t; };
const geld = (v, w, plus = false) => w === 'EUR' || !w ? eur(v, 2, plus) : zahl(v, plus) + ' ' + w;
export const geldEl = (v, w, mitVz = true) => el('span', { class: 'num' }, geld(v, w, mitVz));
export const kontoText = k => T.umsaetze.kontoName(k.nummer, k.waehrung, k.name);
const kontoKurz = k => k.name ? kontoText(k) : T.umsaetze.kontoKurz(k.nummer, k.waehrung);
// Vorgang einer Zeile: bei „verbergen“ steht der Vorgang nur da, wenn der Server die Zeile sicher als Wertpapier- oder
// Bankvorgang erkannt hat; sonst kann er der Anfang des Verwendungszwecks sein, dann nur die allgemeine Bezeichnung
const privat = b => !b.wertpapier || b.vorgang_allgemein != null;
const allgemein = v => v === 'Umsatz' ? T.umsaetze.vorgangAllgemein : v;             // der Server nennt Unbekanntes so
// Manche Banken nennen den Vorgang „SEPA Überweisung an“ und den Namen in der nächsten Zeile
const ganzerVorgang = b => { const m = /^(.+) (?:an|von)$/.exec(b.vorgang || ''); return m ? textSichtbar(b) && b.gegenpartei ? `${b.vorgang} ${b.gegenpartei}` : m[1] : b.vorgang; };
export const vorgangText = b => (VERBORGEN.an && allgemein(b.vorgang_allgemein)) || ganzerVorgang(b) || '–';
export const mitPartei = b => !!b.gegenpartei && vorgangText(b).endsWith(' ' + b.gegenpartei);          // dann steht der Name schon da
export const textSichtbar = b => !(VERBORGEN.an && privat(b));

function kontoWahl(f, konten) {
  const sichtbar = konten.filter(k => k.umfang === 'alle'), depots = [...new Set(sichtbar.filter(k => k.depot).map(k => k.depot))];
  const wert = kontenWahl(f);
  const opt = (v, t) => el('option', { value: v, selected: v === wert }, t);
  const weitere = sichtbar.filter(k => !k.depot);
  return el('label', { class: 'ums-wahl' }, el('span', { class: 'vh' }, T.umsaetze.kontoWahl),
    el('select', { class: 'feld', id: 'umsKonto', 'aria-label': T.umsaetze.kontoWahl, onchange: e => setze({ bk: e.target.value || (vorwahl() ? 'alle' : '') }) },
      opt('', T.umsaetze.alleKonten),
      depots.length ? el('optgroup', { label: T.umsaetze.kontenDepots }, depots.map(d => [opt('d:' + d, T.umsaetze.alleVon(depotName(d))),
        sichtbar.filter(k => k.depot === d).map(k => opt(k.id, kontoKurz(k)))])) : null,
      weitere.length ? el('optgroup', { label: T.umsaetze.weitereKonten }, weitere.length > 1 ? opt('w', T.umsaetze.alleWeiteren) : null,
        weitere.map(k => opt(k.id, kontoKurz(k)))) : null));
}

// Betrag, wie man ihn schreibt, als Zahl für die Adresse: „1.234,5“ und „1.234“ mit Tausenderpunkt, „12.55“ mit Dezimalpunkt
function betragGelesen(t) {
  const v = t.trim();
  return v.includes(',') || /^\d{1,3}(\.\d{3})+$/.test(v) ? v.replace(/\./g, '').replace(',', '.') : v;
}
// Betragsfeld: mit Komma angezeigt, bedienbar, bei „verbergen“ ohne Fokus nur als Platzhalter
function betragFeld(id, schl, f, label) {
  const echt = f[schl] || '', anzeige = echt.replace('.', ',');
  const inp = el('input', { type: 'text', inputmode: 'decimal', class: 'feld ums-betrag', id, 'aria-label': label, placeholder: label, autocomplete: 'off' });
  inp.value = VERBORGEN.an && echt ? PLATZ_Z : anzeige;
  inp.onfocus = () => { if (VERBORGEN.an) inp.value = anzeige; };
  inp.onblur = () => { if (VERBORGEN.an && inp.value === anzeige) inp.value = echt ? PLATZ_Z : ''; };
  // Unlesbares bleibt mit Hinweis im Feld stehen; die Liste dahinter ändert sich nicht
  const fehler = el('span', { class: 'feldfehler', id: id + 'Fehler', role: 'alert' });
  inp.onchange = () => {
    if (inp.value === PLATZ_Z) return;
    const v = betragGelesen(inp.value).replace(/^[-−+]\s*/, ''), falsch = v !== '' && !/^\d+(\.\d+)?$/.test(v);
    ersetze(fehler, falsch ? T.umsaetze.betragFalsch : null);
    if (falsch) { inp.setAttribute('aria-invalid', 'true'); inp.setAttribute('aria-describedby', fehler.id); return; }
    inp.removeAttribute('aria-invalid'); inp.removeAttribute('aria-describedby');
    if (v === echt) inp.value = anzeige; else setze({ [schl]: v });
  };
  return [inp, fehler];
}

// Kontowahl und Leiste neu bauen, ohne den Fokus zu verlieren: Suchtext (auch der gerade getippte) und Cursor bleiben. Steht im Feld nur, was
// schon gesucht war, gilt die Adresse: „Zurück“ leert es auch mit dem Fokus darin
let gesucht = '';
function leisteErsetzen(f, konten, a) {
  const alt = document.activeElement, id = alt && ['umsWahl', 'umsFilter'].some(b => $(b).contains(alt)) ? alt.id : '';
  const q = f.q || '', suche = id === 'umsSuche' && (alt.value.trim() === q || alt.value.trim() !== gesucht) ? [alt.value, alt.selectionStart, alt.selectionEnd] : null;
  gesucht = q;
  ersetze($('umsWahl'), konten.length ? [a !== 'konten' ? kontoWahl(f, konten) : null, vonHand(kontenWahl(f), 'leise')] : null);
  ersetze($('umsFilter'), !konten.length || a === 'konten' ? null : a === 'liste' ? filterLeiste(f, konten) : leiste({ suche: sucheFeld(f, a) }, 'ums-werkzeug'));
  const neu = id && (id === 'umsSuche' || !VERBORGEN.an) ? $(id) : null;       // ein Betragsfeld zeigte mit Fokus den Betrag
  if (!neu) return;
  neu.focus({ preventScroll: true });
  if (suche) { neu.value = suche[0]; neu.setSelectionRange(suche[1], suche[2]); }
}

const monatName = m => new Date(+m.slice(0, 4), +m.slice(5) - 1, 1).toLocaleDateString('de-DE', { month: 'long', year: 'numeric' });
const monatEnde = m => m + '-' + String(new Date(+m.slice(0, 4), +m.slice(5), 0).getDate()).padStart(2, '0');
// Monate des gewählten Bankkontos, dieselbe Auswahl von Konten wie in der Liste
function monate(f, konten) {
  const q = new URLSearchParams(), alle = apiFilter(f, konten).q;
  for (const k of ['konto', 'depot']) if (alle.get(k)) q.set(k, alle.get(k));
  return liste('/api/bewegungen/monate' + (q.size ? '?' + q : '')).then(d => d.monate);
}
// Ein Monat statt zweier Datumsfelder; Monate stehen da, sobald sie geladen sind
function monatWahl(f, konten) {
  const m = f.von && f.von.endsWith('-01') && f.bis === monatEnde(f.von.slice(0, 7)) ? f.von.slice(0, 7) : '';
  const sel = el('select', { class: 'feld', id: 'umsMonat', 'aria-label': T.umsaetze.monatWahl, onchange: e => { const v = e.target.value; setze({ von: v && v + '-01', bis: v && monatEnde(v) }); } },
    el('option', { value: '' }, T.umsaetze.alleMonate), m ? el('option', { value: m, selected: true }, monatName(m)) : null);
  monate(f, konten).then(l => {
    ersetze(sel, el('option', { value: '' }, T.umsaetze.alleMonate), [...new Set([...l.map(x => x.monat), ...(m ? [m] : [])])].sort().reverse().map(x => el('option', { value: x }, monatName(x))));
    sel.value = m;
  }).catch(() => {});   // ohne die Liste der Monate bleiben die Datumsfelder
  return sel;
}
// Selten Gebrauchtes ist zugeklappt, bis es wirkt oder jemand es aufklappt
const SELTEN = ['von', 'bis', 'min', 'max', 'r', 'art', 'z'];
let filterAuf = false;
// Bankkonto, Reihenfolge und Ansicht bleiben: Sie sind eine Wahl, kein Filter
const ohneFilter = () => setze({ a: 'liste', ...Object.fromEntries(['q', ...SELTEN].map(k => [k, ''])) });
// Jeder gesetzte Filter als Schildchen; ein Zeitraum ist einer. Das Bankkonto zeigt die Kontowahl.
function gesetzte(f, monat) {
  const U = T.umsaetze, L = T.filterleiste, g = w => betrag(Number(w)), nimm = neu => setze({ a: 'liste', ...neu }), chip = (schl, name, wert) => f[schl] ? filterChip(name, wert(), () => nimm({ [schl]: '' })) : null;
  const spanne = f.von && f.bis ? L.vonBis(datum(f.von), datum(f.bis)) : f.von ? L.ab(datum(f.von)) : f.bis ? L.bis(datum(f.bis)) : '';
  return schildchen([spanne ? filterChip(U.zeitraum, monat ? monatName(monat) : spanne, () => nimm({ von: '', bis: '' })) : null,
    chip('r', U.richtung, () => U.richtungen[f.r] || f.r), chip('min', U.betragVon, () => g(f.min)), chip('max', U.betragBis, () => g(f.max)),
    chip('art', U.artWahl, () => U.art[f.art] || f.art), chip('z', U.zustandWahl, () => U.zustaende[f.z] || f.z), suchChip(f.q, () => nimm({ q: '' }))],
  ohneFilter);
}
// Alle gefilterten Bewegungen als Datei; sie enthält mehr als die geladenen Zeilen, das sagt die Erklärung am Verweis
function csvLink(f, konten) {
  const { q } = apiFilter(f, konten);
  q.delete('folge');
  return erklAn(el('a', { class: 'knopf leise', href: '/api/bewegungen.csv?' + q, download: '' }, T.filterleiste.csv), T.umsaetze.csvHinweis);
}
// Aus den Monaten führt die Suche zur Liste der Treffer; das ist ein Schritt im Verlauf, „Zurück“ zeigt wieder die Monate. In der Liste ersetzt sie nur
function sucheFeld(f, a) {
  return erklAn(suchFeld({ id: 'umsSuche', wert: f.q || '', platz: schmal() ? T.umsaetze.sucheKurz : T.umsaetze.suche, name: T.umsaetze.sucheAria, warte: 300,
    suchen: q => { if (a === 'liste' || q.trim()) setze({ a: 'liste', q: q.trim() }, a === 'liste'); } }), T.umsaetze.sucheHilfe);
}
function filterLeiste(f, konten) {
  const suche = sucheFeld(f, 'liste');
  const jahr = heute().slice(0, 4), vor12 = new Date(Date.now() - 365 * 864e5).toISOString().slice(0, 10);
  const zr = { alle: [null, null], jahr: [jahr + '-01-01', null], zwoelf: [vor12, null] };
  const zrAkt = Object.keys(zr).find(k => (f.von || null) === zr[k][0] && (f.bis || null) === zr[k][1]);
  const datumFeld = (id, schl, label) => el('input', { type: 'date', class: 'feld', id, 'aria-label': label, value: f[schl] || '',
    onchange: e => { const v = e.target.value; if (!v || v >= '1900') setze({ [schl]: v }); } });     // beim Tippen des Jahres steht kurz „0002“ da
  const wahl = (id, label, werte, schl, alle) => el('select', { class: 'feld', id, 'aria-label': label, onchange: e => setze({ [schl]: e.target.value }) },
    el('option', { value: '' }, alle), Object.entries(werte).map(([k, t]) => el('option', { value: k, selected: f[schl] === k }, t)));
  const [von, vonFehler] = betragFeld('umsMin', 'min', f, T.umsaetze.betragVon), [bis, bisFehler] = betragFeld('umsMax', 'max', f, T.umsaetze.betragBis);
  for (const b of [von, bis]) erklAn(b, T.umsaetze.betragHilfe);
  const alt = f.o === 'alt', monat = monatWahl(f, konten), nurMonat = monat.value;
  const aktiv = [...SELTEN.slice(2), 'q'].filter(k => f[k]).length + (f.von || f.bis ? 1 : 0), handy = schmal();   // so viele Schildchen stehen darunter
  const folge = erklAn(knopf([T.umsaetze.folge[alt ? 'alt' : 'neu'], ' ', el('span', { 'aria-hidden': 'true' }, alt ? '↑' : '↓')], { id: 'umsFolge', 'aria-label': T.umsaetze.folgeAria(T.umsaetze.folge[alt ? 'alt' : 'neu']), onclick: () => setze({ o: alt ? '' : 'alt' }) }), T.umsaetze.folgeTitel);
  return [
    leiste({ ansicht: handy ? null : monat, suche,
      mehr: filterKnopf('umsMehr', aktiv, e => { filterAuf = !filterAuf; e.currentTarget.setAttribute('aria-expanded', String(filterAuf)); $('umsFelder').hidden = !filterAuf; }, filterAuf),
      sortierung: handy ? null : folge, ausgabe: handy ? [] : [el('span', { class: 'ums-csv' }, csvLink(f, konten))] }, 'ums-werkzeug'),
    // am Handy bleiben nur Suche und „Filter“ offen; Monat und Reihenfolge stehen mit in den Feldern, die Datei unter der Liste
    el('div', { class: 'ums-mehr', id: 'umsFelder', hidden: !filterAuf || null },
    handy ? el('div', { class: 'werkzeug ums-werkzeug' }, monat, folge) : null,
    el('div', { class: 'werkzeug ums-werkzeug' },
      segment(T.umsaetze.zeitraum, Object.entries(T.umsaetze.zr), zrAkt, k => setze({ von: zr[k][0] || '', bis: zr[k][1] || '' })),
      el('span', { class: 'ums-spanne' }, datumFeld('umsVon', 'von', T.umsaetze.von), '–', datumFeld('umsBis', 'bis', T.umsaetze.bis))),
    el('div', { class: 'werkzeug ums-werkzeug' },
      segment(T.umsaetze.richtung, Object.entries(T.umsaetze.richtungen), f.r || 'alle', k => setze({ r: k === 'alle' ? '' : k })),
      el('span', { class: 'ums-spanne' }, von, '–', bis, vonFehler, bisFehler),
      wahl('umsArt', T.umsaetze.artWahl, Object.fromEntries(ARTEN.map(a => [a, T.umsaetze.art[a]])), 'art', T.umsaetze.alleArten),
      wahl('umsZustand', T.umsaetze.zustandWahl, T.umsaetze.zustaende, 'z', T.umsaetze.alleZustaende))),
    gesetzte(f, nurMonat),
  ];
}

// Hinweise eines Bankkontos, die keine Lücke sind: Nummernsprünge nur als Zahl, Widersprüche einzeln
function hinweisListe(k) {
  const nummern = k.hinweise.filter(h => h.art === 'nummer').length;
  return [...k.hinweise.filter(h => h.art === 'innen').map(h => T.umsaetze.hinweisInnen(datum(h.von), datum(h.bis))),
    ...k.hinweise.filter(h => h.art === 'saldo_fundstellen').map(h => T.umsaetze.hinweisSalden(datum(h.von))),
    ...(nummern ? [T.umsaetze.hinweisNummer(nummern)] : [])];
}
// Auszüge, die zu keiner Kette gehören, weil sie nicht erfasst sind: je einer mit Grund, wo es eine Frage gibt mit Weg zu ihr
const zurPruefliste = (id = null, text = T.umsaetze.zurFrage) => el('a', { href: adresse('belege', '', { t: 'pruefen', p: id || '' }) }, text);
// Einzahlung oder Auszahlung von Hand, mit dem gewählten Bankkonto
const vonHand = (konto, art) => knopf(T.umsaetze.vonHandEintragen, { 'data-schreibt': '', id: 'umsVonHand', onclick: () => mit('kontobuchung', m => m.kontobuchungDialog({ konto })) }, art);
const auszugHoch = () => wahlKnopf({ text: T.umsaetze.auszugHochladen, art: 'leise klein' });
function fehlende(liste) {
  return liste.length ? el('ul', { class: 'ums-abdeckung', id: 'umsFehlend' }, liste.map(x => el('li', { class: 'ums-abd' }, haken('ca', T.umsaetze.fehlt),
    el('span', null, x.von && x.bis ? T.umsaetze.fehltVon(datum(x.von), datum(x.bis), x.nummer) : T.umsaetze.fehltOhneTage(x.nummer), ' ', T.umsaetze.fehltGrund[x.grund],
      ['fehler', 'steht_aus'].includes(x.grund) ? null : [' ', zurPruefliste(x.frage)])))) : null;
}
// Oben einmal, was fehlt; aufgeklappt je Bankkonto die Abdeckung mit ihren Lücken und die nicht erfassten Auszüge
function abdeckung(gew, fehlt) {
  const zeilen = [];
  gew = gew.filter(k => !k.ohne_nummer);               // zu einem Bankkonto ohne Nummer gibt es keine Kontoauszüge
  for (const k of gew) {
    const name = kontoText(k);
    if (!k.abdeckung.von) { zeilen.push(el('li', { class: 'ums-abd' }, haken('ca', T.umsaetze.fehlt), el('span', null, T.umsaetze.keineAuszuege(name), ' ', auszugHoch()))); continue; }
    const nach = k.luecken.filter(l => l.bis > k.abdeckung.bis).length, vor = k.luecken.length - nach, hinweise = hinweisListe(k);
    zeilen.push(el('li', { class: 'ums-abd' }, haken(k.luecken.length ? 'ca' : 'ok', name),
      el('span', null, k.luecken.length ? T.umsaetze.abdeckungLuecken(name, datum(k.abdeckung.von), datum(k.abdeckung.bis), vor, nach) : T.umsaetze.abdeckung(name, datum(k.abdeckung.von), datum(k.abdeckung.bis))),
      k.luecken.length ? el('ul', { class: 'ums-luecken' }, k.luecken.map(l => el('li', null,
        l.art === 'saldo' ? [T.umsaetze.lueckeSaldo(datum(l.von), datum(l.bis), geldEl(l.sprung, k.waehrung)), ' ', auszugHoch()]
          : [T.umsaetze.lueckeUnsicher(datum(l.von), datum(l.bis)), ' ', zurPruefliste()]))) : null,
      hinweise.length ? el('ul', { class: 'ums-luecken ums-hinweise' }, hinweise.map(h => el('li', null, h))) : null));
  }
  // Gezählt werden die Monate, die auch in der Liste stehen; nur was keinen Monat nennt, zählt je Auszug
  const nt = STATUS && STATUS.kontobewegungen, fragen = frageMonate(gew, fehlt).alle.size, monate = fehlListe(gew, fehlt).size - fragen, n = monate || fragen || gew.filter(k => !k.abdeckung.von).length + fehlt.length;
  return [nt && nt.laeuft ? hinweis('', 'ca', T.meldung.hinweis, (nt.schritt === 'nachlesen' ? T.umsaetze.nachlesen : T.umsaetze.nachtragen)(nt.fertig || 0, nt.gesamt || 0), null, { role: 'status', id: 'umsNachtragen' }) : null,
    nt && !nt.laeuft && nt.fehler ? hinweis('', 'fe', T.meldung.fehler, (nt.schritt === 'nachlesen' ? T.umsaetze.nachlesenFehler : T.umsaetze.nachtragenFehler)(nt.fehler), null, { role: 'status' }) : null,
    zeilen.length || fehlt.length ? aufklapper('luecken',
      n ? [el('mark', null, monate ? T.umsaetze.fehlenMonate(n) : fragen ? T.umsaetze.fragenMonate(n) : T.umsaetze.fehlen(n)), ' ', monate && fragen ? T.umsaetze.fragenMonate(fragen) + ' ' : null, fragen ? T.umsaetze.fragenZahlen : monate ? T.umsaetze.fehlenZahlen : T.umsaetze.fehlenFolge, ' ', el('span', { class: 'bk-mehr' }, monate || !fragen ? T.umsaetze.welcheFehlen(n + (monate ? fragen : 0)) : T.umsaetze.welcheFragen(n))]
        : [haken('ok', T.umsaetze.lueckenlos), ' ', T.umsaetze.lueckenlos],
      [zeilen.length ? el('ul', { class: 'ums-abdeckung' }, zeilen) : null, fehlende(fehlt)], { kachel: true, class: 'ums-luecken-auf bk-luecken' }) : null];
}

// Buchung zur Zeile im geladenen Depot: Zugang (Tranche) oder Abgang/Ertrag einer Tranche
export function trancheVon(bid) {
  return (D && D.tranchen.find(t => t.id === bid || (t.abgaenge || []).some(a => a.buchung_id === bid) || (t.ertraege || []).some(e => e.buchung_id === bid))) || null;
}

async function belegZeigen(b) {
  const dlg = $('formular');
  const inhalt = el('form', { method: 'dialog' }, el('h2', { id: 'h-formular' }, T.umsaetze.beleg), laedtText());
  const zu = () => el('div', { class: 'fuss' }, knopf(T.umsaetze.schliessen, { onclick: () => dlg.close() }));
  oeffnen(dlg, { klasse: 'breit ums-belegdlg fester-fuss', titelId: 'h-formular', inhalt });
  try {
    const dok = await liste(`/api/dokumente/${b.fundstelle.dokument_id}`);
    // Den Weg zum Original nennt das Blatt selbst; nur wenn es verborgen ist, steht er hier (dateischutz.js fragt vorher)
    ersetze(inhalt, el('h2', { id: 'h-formular' }, T.umsaetze.beleg), el('p', { class: 'muted klein' }, datum(b.buchungstag), ', ', vorgangText(b)),
      blatt(dok, [{ seite: b.fundstelle.seite, rechteck: b.fundstelle.rechteck }]),
      VERBORGEN.an ? el('p', null, belegWeg(b.fundstelle.dokument_id, { von: datum(b.buchungstag) })) : null, zu());
  } catch (e) { ersetze(inhalt, el('h2', { id: 'h-formular' }, T.umsaetze.beleg), ladeFehler(T.laden.beleg, e, () => belegZeigen(b)), zu()); }
}

// Notiz des Nutzers: bei „verbergen“ wie ein privater Text
const notizEl = b => b.notiz ? el('span', { class: 'sub ums-notiz' }, VERBORGEN.an ? T.umsaetze.notizVerborgen : T.einordnen.notizZeile(b.notiz)) : null;
// Text der Bank mit Schrägstrichen („ZINSEN/DIVIDENDEN“): Hinter jedem darf die Zeile umbrechen, sonst bricht am Handy ein Wort mittendrin
export const mitUmbruch = t => String(t).split(/(?<=\/)/).flatMap((x, i) => i ? [el('wbr'), x] : [x]);
// Langer Text: der Anfang, aufklappbar und wieder zuklappbar
export const langText = (t, schluessel) => t.length > 80 ? aufklapper('text/' + schluessel, [el('span', { class: 'ums-anfang' }, mitUmbruch(t.slice(0, 78) + '…')), el('span', { class: 'ums-weniger' }, T.zeigen.weniger)], el('span', null, mitUmbruch(t)), { class: 'ums-text' })
  : el('span', { class: 'sub' }, mitUmbruch(t));
function textZelle(b) {
  const teile = [el('b', { class: 'ums-vorgang' }, mitUmbruch(vorgangText(b)))];
  if (!textSichtbar(b)) { if (b.text || b.gegenpartei) teile.push(el('span', { class: 'sub ums-verborgen' }, T.umsaetze.textVerborgen)); return teile; }
  if (b.gegenpartei && !mitPartei(b)) teile.push(el('span', { class: 'sub' }, T.umsaetze.gegenpartei(b.gegenpartei)));
  if (b.text && b.text !== b.vorgang) {
    teile.push(langText(b.text, b.id));
  }
  return teile;
}
// Wege einer Zeile: Kauf, Abrechnung, Stelle im Auszug, Buchung von Hand. Höchstens zwei Handlungen sind zu sehen, „Stimmt“ und „Ändern“ zählen mit;
// der Rest liegt im Menü
function zeilenWege(b, t) {
  const U = T.umsaetze, tag = datum(b.buchungstag), beleg = (b.buchungen || []).map(x => x.beleg).find(Boolean);
  const stelle = b.fundstelle ? knopf(U.beleg, { class: 'knopf leise klein ums-beleg', 'aria-label': U.belegAria(tag), onclick: () => belegZeigen(b) }) : null;
  const wege = [t ? el('a', { href: kaufLink(t.id, t.isin) }, U.kaufVom(datum(kauftag(t)))) : null, belegWeg(beleg, { papier: vorgangText(b), tag: b.buchungstag, class: 'ums-abrechnung' }), stelle,
    b.kontobuchung && !b.von_hand ? kontobuchungKnopf(b, U.auchVonHand) : null].filter(Boolean);
  const platz = b.art_quelle === 'vorschlag' ? 0 : b.von_hand ? 1 : 2, rest = wege.slice(platz);
  for (const w of rest) w.classList.remove('knopf', 'leise', 'klein');        // im Menü sehen alle Einträge gleich aus
  return [wege.slice(0, platz), rest.length ? zeilenMenue(U.zeileVom(tag), 'ums-' + b.id, rest) : null];
}
// Eine Zeile: Tag (Bankkonto, Wertstellung), Text samt Art, Kauf und Beleg, Betrag, Kontostand danach; am Handy der Text unter Tag und Betrag
const OHNE_KAUF = new Map();   // Zeilen mit Buchung, gebaut ohne das Depot zum Datenstand (noch keines oder ein altes) → so entsteht ihre neue Fassung
const kaufZu = b => (b.buchungen || []).map(x => trancheVon(x.id)).find(Boolean);
const kaufStand = b => { const t = kaufZu(b); return t ? t.id + ' ' + kauftag(t) : ''; };     // was die Zeile vom Depot zeigt
const depotAlt = () => !D || D.datenstand < datenstand();
function kaeufeNachtragen() {
  for (const [alt, [b, baue, stand]] of [...OHNE_KAUF]) {
    if (alt.isConnected && kaufStand(b) === stand && depotAlt()) continue;     // es kommt noch eines
    OHNE_KAUF.delete(alt);
    if (alt.isConnected && kaufStand(b) !== stand) alt.replaceWith(baue(b));
  }
}
const zeilenBauer = konten => { const baue = b => { const z = bewegungsZeile(konten, b); if (depotAlt() && (b.buchungen || []).length) OHNE_KAUF.set(z, [b, baue, kaufStand(b)]); return z; }; return baue; };
function bewegungsZeile(konten, b) {
  const t = kaufZu(b), k = konten.length > 1 && konten.find(x => x.id === b.bankkonto), U = T.umsaetze;
  return el('tr', { 'data-id': String(b.id) },
    el('th', { scope: 'row', class: 'bk-tag' }, datum(b.buchungstag), k ? el('span', { class: 'sub' }, U.kontoKurz(k.nummer, k.waehrung)) : null, b.valuta && b.valuta !== b.buchungstag ? el('span', { class: 'sub' }, U.valuta(datum(b.valuta))) : null),
    el('td', { class: 'ums-textzelle bk-text' }, textZelle(b), notizEl(b),
      el('div', { class: 'bk-zusatz' }, artKnopf(b), !t && b.zustand ? el('span', null, U.zustand[b.zustand]) : null, zeilenWege(b, t),
        b.fundstellen > 1 ? el('span', null, U.fundstellen(b.fundstellen)) : null, b.von_hand ? el('span', null, U.vonHand) : null)),
    el('td', { class: 'n bk-betrag', 'data-wort': U.sp.betrag }, geldEl(b.betrag, b.waehrung), b.saldo == null ? null : el('span', { class: 'sub nur-schmal' }, U.danach(geld(b.saldo, b.waehrung)))),
    el('td', { class: 'n nb' }, b.saldo == null ? el('span', { class: 'nur-vorlesen' }, U.keine) : geldEl(b.saldo, b.waehrung, false)));
}

function fuss(d) {
  return el('div', { class: 'ums-fuss', id: 'umsFuss' }, el('span', null, T.umsaetze.zeilen(d.anzahl)),
    d.summen.map(s => el('span', { class: 'ums-summe' }, s.waehrung + ': ', T.umsaetze.eingaenge, ' ', geldEl(s.ein, s.waehrung), ', ', T.umsaetze.ausgaenge, ' ',
      geldEl(s.aus, s.waehrung), ', ', T.umsaetze.summe, ' ', el('b', null, geldEl(s.summe, s.waehrung)))));
}

// Wie viele Zeilen zuletzt geladen waren: nach dem Bestätigen weiter unten baut die Seite die Liste ebenso lang wieder auf
let geladenBis = { q: '', n: 0 };
let zurueckgeklappt = false;     // „Weniger zeigen“: Die neue Liste gibt dem Knopf den Fokus wieder
// luecken: Monate ohne Auszug (fehlListe), als Zeile an ihrer Stelle; auf: älteste zuerst. csv: am Handy steht die Ausgabe unter der Liste
function liste_(d, q, konten, luecken, auf, csv, fragen = new Map()) {
  const offen = [...luecken.keys()].sort((a, b) => (a < b ? -1 : 1) * (auf ? 1 : -1)), einzeln = zeilenBauer(konten);
  const luecke = m => el('tr', { class: 'bk-fehlt', 'data-fehlt': m }, el('th', { scope: 'row', colspan: '4' }, fragen.has(m) ? [T.umsaetze.monatFrage(monatName(m)), ' ', zurPruefliste(fragen.get(m), T.umsaetze.frageKlaeren)] : T.umsaetze.monatFehlt(monatName(m)),
    konten.length > 1 && luecken.get(m).size ? el('span', { class: 'sub' }, [...luecken.get(m)].map(k => kontoKurz(k)).join(', ')) : null));
  const zeilen = (l, ende) => {
    const aus = [];
    for (const b of l) { const m = b.buchungstag.slice(0, 7); while (offen.length && (auf ? offen[0] <= m : offen[0] >= m)) aus.push(luecke(offen.shift())); aus.push(einzeln(b)); }
    if (ende) aus.push(...offen.splice(0).map(luecke));
    return aus;
  };
  const koerper = el('tbody', null, zeilen(d.bewegungen, !d.weiter));
  let weiter = d.weiter, geladen = d.bewegungen.length;
  const zaehler = el('span', { class: 'muted klein' }, T.umsaetze.ersteZeilen(geladen, d.anzahl));
  // Nachladen dauert: Der Knopf ist solange gesperrt wie beim Senden, und ein Fehler steht bei ihm
  const laden = e => { const k = e.currentTarget; return senden(k, T.allg.laedt, async () => {
    const n = await api('/api/bewegungen?' + q + '&ab=' + encodeURIComponent(weiter)), neu = zeilen(n.bewegungen, !n.weiter), mitFokus = document.activeElement === k;
    koerper.append(...neu);
    weiter = n.weiter; geladen += n.bewegungen.length; geladenBis = { q, n: geladen };
    zaehler.textContent = T.umsaetze.ersteZeilen(geladen, d.anzahl);
    return { danach: () => { beschriften(); const ziel = neu.map(z => z.querySelector('.ums-art')).find(Boolean); if (mitFokus && ziel) ziel.focus({ preventScroll: true }); } };
  }); };
  const platz = el('span'), mehr = el('div', { class: 'fuss-z', hidden: !weiter && geladen <= 80 }, zaehler, ' ', platz);
  const beschriften = () => ersetze(platz, mehrKnopf(!weiter, T.zeigen.weitere(Math.min(80, d.anzahl - geladen)), laden, () => {
    geladenBis = { q: '', n: 0 }; zurueckgeklappt = true;
    delete $('seite').dataset.ums;                     // Adresse und Datenstand sind gleich: ohne das bliebe die lange Liste stehen
    gehe({}, true);
  }, { id: 'umsWeiter' }));
  beschriften();
  return [kachel('h-liste', T.umsaetze.ansichten.liste, null, null, [fuss(d), el('table', { class: 't schmal bk-tab ums-t' }, el('caption', { class: 'vh' }, T.umsaetze.ansichten.liste),
    el('thead', null, el('tr', null, Object.entries(T.umsaetze.sp).map(([k, t]) => el('th', { scope: 'col', class: ['betrag', 'saldo'].includes(k) ? 'n' : '' }, t)))), koerper), mehr], { stumm: true }), csv ? el('div', { class: 'knopfreihe' }, csv) : null];
}

// Monate, für die ein Kontoauszug fehlt, je Währung. Eine Lücke im Kontostand liegt zwischen zwei Auszügen: ihre Randtage sind belegt.
const tagDanach = (t, n) => { const d = new Date(t + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
function jeLuecke(konten, fehlt, dazu) {   // dazu(Bankkonto oder null, Währung oder null, Monat)
  const waehrungen = [...new Set(konten.map(k => k.waehrung))];
  const je = (k, w, von, bis) => { if (von && bis) for (let m = von.slice(0, 7); m <= bis.slice(0, 7); m = tagDanach(monatEnde(m), 1).slice(0, 7)) dazu(k, w, m); };
  for (const k of konten) for (const l of k.luecken) l.art === 'saldo' ? je(k, k.waehrung, tagDanach(l.von, 1), tagDanach(l.bis, -1)) : je(k, k.waehrung, l.von, l.bis);
  for (const x of fehlt) { const k = konten.find(y => y.id === x.bankkonto) || null; je(k, x.waehrung || (k && k.waehrung) || (waehrungen.length === 1 ? waehrungen[0] : null), x.von, x.bis); }
}
export function fehlMonate(konten, fehlt) {
  const je = new Map();
  jeLuecke(konten, fehlt, (k, w, m) => { if (w) je.set(w, (je.get(w) || new Set()).add(m)); });
  return je;
}
// Dieselben Monate über alle Währungen: Monat → Bankkonten, deren Auszug fehlt. So viele nennt der Hinweis, so viele Zeilen hat die Liste.
export function fehlListe(konten, fehlt) {
  const je = new Map();
  jeLuecke(konten, fehlt, (k, w, m) => { const s = je.get(m) || new Set(); if (k) s.add(k); je.set(m, s); });
  return je;
}
// Monate, in denen nichts fehlt, als dass zu einem hochgeladenen Auszug noch eine Frage offen ist: Monat → Frage (alle), je Währung „EUR|2026-04“ (je)
export function frageMonate(konten, fehlt) {
  const alle = new Map(), je = new Map(), nimm = (m, k, id) => { m.set(k, m.has(k) && m.get(k) == null ? null : id); };
  jeLuecke(konten, [], (k, w, m) => { nimm(alle, m, null); nimm(je, w + '|' + m, null); });
  for (const x of fehlt) jeLuecke(konten.map(k => ({ ...k, luecken: [] })), [x], (k, w, m) => { nimm(alle, m, x.frage ?? null); nimm(je, w + '|' + m, x.frage ?? null); });
  const nur = m => new Map([...m].filter(([, id]) => id != null));
  return { alle: nur(alle), je: nur(je) };
}
// Zwischen zwei Monaten der Liste liegt keine Bewegung und fehlt kein Auszug: eine Zeile für alle, n sagt, für wie viele
export function mitStillen(zeilen) {
  return zeilen.flatMap((x, i) => {
    const spaeter = i && zeilen[i - 1], von = tagDanach(monatEnde(x.monat), 1).slice(0, 7);
    if (!spaeter || von >= spaeter.monat) return [x];
    const bis = tagDanach(spaeter.monat + '-01', -1).slice(0, 7);
    return [{ still: true, von, monat: bis, waehrung: x.waehrung, anzahl: 0, n: (+bis.slice(0, 4) - +von.slice(0, 4)) * 12 + (+bis.slice(5) - +von.slice(5)) + 1 }, x];
  });
}
// Je Währung ein Abschnitt mit eigener Summe, Euro zuerst, dann nach Zahl der Bewegungen; nie zwei Währungen in einer Zahl
export function monatsAbschnitte(monate, fehl) {
  return [...new Set([...monate.map(x => x.waehrung), ...fehl.keys()])].map(w => {
    const da = monate.filter(x => x.waehrung === w), f = fehl.get(w) || new Set(), hat = new Set(da.map(x => x.monat)), su = k => da.reduce((s, x) => s + Math.round(x[k] * 100), 0) / 100;
    const zeilen = [...da.map(x => ({ ...x, fehlt: f.has(x.monat) })), ...[...f].filter(m => !hat.has(m)).map(monat => ({ monat, waehrung: w, ein: 0, aus: 0, summe: 0, anzahl: 0, fehlt: true }))];
    return { waehrung: w, zeilen: zeilen.sort((a, b) => a.monat < b.monat ? 1 : -1), ein: su('ein'), aus: su('aus'), summe: su('summe'), anzahl: da.reduce((s, x) => s + x.anzahl, 0),
      groesster: Math.max(0, ...da.map(x => Math.max(x.ein, -x.aus))) };
  }).sort((a, b) => (b.waehrung === 'EUR') - (a.waehrung === 'EUR') || b.anzahl - a.anzahl);
}
// Links Ausgänge, rechts Eingänge, beide grau: Geld bewegt sich, das ist kein Gewinn
function monatsBalken(x, groesster) {
  const b = v => v ? Math.max(2, 495 * Math.abs(v) / groesster) : 0, l = b(x.aus), r = b(x.ein);
  return svg('svg', { viewBox: '0 0 1000 14', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, svg('rect', { class: 'w-grund', x: 500 - l, y: 1, width: l, height: 12 }), svg('rect', { class: 'w-grund', x: 500, y: 1, width: r, height: 12 }),
    svg('rect', { class: 'bk-mitte', x: 499.2, y: 0, width: 1.6, height: 14 }));
}
const waehrungsNamen = new Intl.DisplayNames(['de'], { type: 'currency' });
const waehrungsName = w => { try { return waehrungsNamen.of(w); } catch (e) { return w; } };
const MONATE = 24;
const alleMonate = new Set();                // Währungen, deren frühere Monate zu sehen sind
function monatsTafel(l, fehl, f, fragen = new Map()) {
  const U = T.umsaetze;
  const ziel = m => adresse('umsaetze', '', { k: '', uf: new URLSearchParams({ a: 'liste', ...(f.bk ? { bk: f.bk } : {}), von: m + '-01', bis: monatEnde(m) }).toString() });
  const nichts = t => el('span', { class: 'nur-vorlesen' }, t), oder = (v, w) => v ? geldEl(v, w) : nichts(U.keine);
  const unten = (x, w) => x.ein && x.aus ? [el('span', { class: 'sub nur-schmal' }, U.eingaenge, ' ', geld(x.ein, x.waehrung || w, true)), el('span', { class: 'sub nur-schmal' }, U.ausgaenge, ' ', geld(x.aus, x.waehrung || w))] : null;
  const spanne = x => x.von === x.monat ? monatName(x.monat) : x.von.slice(0, 4) === x.monat.slice(0, 4) ? U.monatBis(monatName(x.von).replace(/ \d+$/, ''), monatName(x.monat)) : U.monatBis(monatName(x.von), monatName(x.monat));
  const stille = x => el('tr', { class: 'bk-still' }, el('th', { scope: 'row', colspan: '5' }, spanne(x), el('span', { class: 'sub' }, U.nichtsErfasst)));
  const zeile = (x, a) => x.still ? stille(x) : el('tr', { 'data-monat': x.monat, 'data-waehrung': x.waehrung },
    el('th', { scope: 'row' }, x.anzahl ? el('a', { href: ziel(x.monat) }, monatName(x.monat)) : monatName(x.monat), el('span', { class: 'sub' }, [x.anzahl ? U.buchungen(x.anzahl) : null, x.fehlt && !fragen.has(x.waehrung + '|' + x.monat) ? U.auszugFehlt : null].filter(Boolean).join(', '),
      x.fehlt && fragen.has(x.waehrung + '|' + x.monat) ? [x.anzahl ? ', ' : null, U.frageOffen, ' ', zurPruefliste(fragen.get(x.waehrung + '|' + x.monat), U.frageKlaeren)] : null)),
    ...(x.anzahl ? [el('td', { class: 'bk-balken' }, monatsBalken(x, a.groesster)), el('td', { class: 'n nb' }, oder(x.ein, x.waehrung)), el('td', { class: 'n nb' }, oder(x.aus, x.waehrung)), el('td', { class: 'n bk-netto', 'data-wort': U.unterschied }, el('b', null, geldEl(x.summe, x.waehrung)), unten(x))]
      : [el('td', { class: 'bk-balken' }, el('span', { class: 'bk-platz' })), ...['nb', 'nb', 'bk-netto'].map(c => el('td', { class: 'n ' + c }, nichts(U.unbekannt)))]));
  const jeWaehrung = (a, i) => {
    const w = a.waehrung, alle = mitStillen(a.zeilen), zs = alleMonate.has(w) ? alle : alle.slice(0, MONATE), id = 'h-bk-' + w, knopfId = 'umsFruehere' + (i ? '-' + w : ''), rest = alle.slice(zs.length).reduce((s, x) => s + (x.n || 1), 0);
    const mehr = () => {
      alleMonate.add(w); ersetze($('umsInhalt'), monatsTafel(l, fehl, f, fragen));
      const zeileNeu = $(id).closest('section').querySelectorAll('tbody tr')[MONATE], link = zeileNeu.querySelector('a') || zeileNeu;
      if (link === zeileNeu) zeileNeu.tabIndex = -1;
      link.focus();
    };
    return abschnitt(id, U.inWaehrung(waehrungsName(w)), U.monateText,
      el('table', { class: 't schmal bk-tab bk-monate' }, el('caption', { class: 'vh' }, U.monateIn(waehrungsName(w))),
        el('thead', null, el('tr', null, el('th', { scope: 'col' }, U.monat), el('th', { scope: 'col' }, U.balken), el('th', { scope: 'col', class: 'n nb' }, U.eingaenge), el('th', { scope: 'col', class: 'n nb' }, U.ausgaenge), el('th', { scope: 'col', class: 'n' }, U.unterschied))),
        el('tbody', null, zs.map(x => zeile(x, a))),
        el('tfoot', null, el('tr', null, el('th', { scope: 'row' }, U.summe, el('span', { class: 'sub' }, U.buchungen(a.anzahl) + (rest ? ', ' + U.auchFruehere : ''))), el('td', { class: 'nb' }),
          el('td', { class: 'n nb' }, oder(a.ein, w)), el('td', { class: 'n nb' }, oder(a.aus, w)), el('td', { class: 'n bk-netto', 'data-wort': U.unterschied }, geldEl(a.summe, w), unten(a))))),
      alle.length > MONATE ? mehrKnopf(!rest, U.fruehere(rest), mehr, () => { alleMonate.delete(w); ersetze($('umsInhalt'), monatsTafel(l, fehl, f, fragen)); $(knopfId).focus(); }, { id: knopfId, class: 'knopf bk-frueher' }) : null);
  };
  return [monatsAbschnitte(l, fehl).map(jeWaehrung)];
}

const nochNichts = (titel, satz, daneben = null) => leereAnsicht('anfang', { titel, satz, knoepfe: [wahlKnopf({ text: T.umsaetze.hochladen, art: 'haupt' }), daneben] });
function fehler_(box, inhalt, e) {
  const nochmal = () => { delete box.dataset.ums; umsaetze(box); inhalt.tabIndex = -1; inhalt.focus({ preventScroll: true }); };
  return ladeFehler(T.laden.bewegungen, e, nochmal);
}

export function umsaetze(box) {
  const f = umsFilter(), a = ansichtVon(f);
  // Schon gezeichnet mit derselben Ansicht und demselben Datenstand: nicht neu bauen. Kommt das (neue) Depot später als die Liste, trägt es nur „Kauf vom …“ nach; das Drehen am Handy baut neu
  const ansicht = [S.uf, (filterLesen().depot || []).join(','), VERBORGEN.an, datenstand(), S.k, schmal()].join('|');
  if (box.dataset.ums === ansicht && box.querySelector('#umsInhalt')) { kaeufeNachtragen(); return; }
  box.dataset.ums = ansicht; OHNE_KAUF.clear();
  // Steht die Seite schon, bleibt der Rahmen samt Filterleiste stehen (sonst verschwände das Suchfeld mitten im Tippen), auch beim Wechsel der Ansicht
  const reiterNeu = () => reiter(T.seiten.umsaetze, ANSICHTEN.map(x => ({ k: x, text: (schmal() ? T.umsaetze.ansichtenKurz : T.umsaetze.ansichten)[x], href: adresse('umsaetze', '', { k: '', uf: new URLSearchParams({ ...(x === 'monate' ? {} : { a: x }), ...(f.bk ? { bk: f.bk } : {}) }).toString() }) })), a);
  const steht = box.querySelector('#umsInhalt');
  if (!steht) ersetze(box, kopf(T.seiten.umsaetze, el('span', { id: 'umsUnter', role: 'status' }), el('div', { id: 'umsWahl' })), el('div', { id: 'umsAbdeckung' }), reiterNeu(),
    el('div', { id: 'umsFilter' }), el('div', { id: 'umsWerkzeuge' }), el('div', { id: 'umsInhalt', 'data-a': a }));
  else {                                               // die Reiter tragen das gewählte Bankkonto weiter
    const alt = box.querySelector('nav.reiter'), neu = reiterNeu(), mitFokus = alt.contains(document.activeElement);
    neu.hidden = alt.hidden; alt.replaceWith(neu);
    if (steht.dataset.a !== a) { steht.dataset.a = a; ersetze($('umsWerkzeuge')); }
    if (mitFokus) neu.querySelector('[aria-current]').focus({ preventScroll: true });
  }
  const inhalt = box.querySelector('#umsInhalt');
  ersetze(inhalt, laedtBaender());
  liste('/api/bankkonten').then(async ({ bankkonten, fehlende_auszuege: fehlt }) => {
    if (box.dataset.ums !== ansicht) return;
    leisteErsetzen(f, bankkonten, a);
    const { q, bk } = apiFilter(f, bankkonten);
    const gew = gewaehlt(bk, bankkonten), ids = new Set(gew.map(k => k.id));
    fehlt = fehlt.filter(x => !x.bankkonto || ids.has(x.bankkonto));
    if (a !== 'liste') $('umsUnter').textContent = bankkonten.length ? T.umsaetze.nKonten((a === 'konten' ? bankkonten : gew).length) : '';
    ersetze($('umsAbdeckung'), abdeckung(gew, fehlt));
    if (a === 'liste') ersetze($('umsWerkzeuge'), einordnenLeiste(gew, bankkonten));
    box.querySelector('nav.reiter').hidden = !bankkonten.length;   // ohne Konten zeigten alle drei dasselbe
    if (!bankkonten.length) {
      ersetze(inhalt, nochNichts(T.umsaetze.leerTitel, T.umsaetze.leerText, vonHand()));
      performance.mark('lotwise:umsaetze');
      return;
    }
    if (a === 'konten') {
      const sichtbar = bankkonten.filter(k => k.umfang === 'alle');
      ersetze(inhalt, bankkontenTafel(), kontobuchungenTafel(), abschnitt('h-regeln', T.einordnen.regelnTafel, T.einordnen.regelnText,
        einordnenLeiste(sichtbar, bankkonten, true)), abgleichTafel(sichtbar));
      performance.mark('lotwise:umsaetze');
      return;
    }
    if (a === 'monate') {
      const l = await monate(f, bankkonten);
      if (box.dataset.ums !== ansicht) return;
      const fehl = fehlMonate(gew, fehlt);
      ersetze(inhalt, l.length || fehl.size ? monatsTafel(l, fehl, f, frageMonate(gew, fehlt).je) : nochNichts(T.umsaetze.nichtsTitel, T.umsaetze.nichtsText));
      performance.mark('lotwise:umsaetze');
      return;
    }
    const qs = q.toString(), d = await liste('/api/bewegungen?' + qs + (geladenBis.n && geladenBis.q === qs ? '&je_seite=' + Math.min(geladenBis.n, 500) : ''));
    if (box.dataset.ums !== ansicht) return;
    ersetze($('umsUnter'), T.umsaetze.unter(d.anzahl));
    const verdreht = f.von && f.bis && f.von > f.bis ? T.umsaetze.zeitVerdreht : f.min && f.max && Number(f.min) > Number(f.max) ? T.umsaetze.betragVerdreht : null;
    const mitNummer = gew.filter(k => !k.ohne_nummer), luecken = new Map([...fehlListe(mitNummer, fehlt)].filter(([m]) => (!f.von || m >= f.von.slice(0, 7)) && (!f.bis || m <= f.bis.slice(0, 7))));
    const gesetzt = Object.keys(f).filter(k => !['a', 'o', 'bk'].includes(k)), oben = $('umsFilter').querySelector('[data-teil=zurueck]');
    if (oben) oben.hidden = !d.anzahl;                 // passt nichts, steht der Weg zurück in der leeren Ansicht, nicht doppelt
    ersetze(inhalt, d.anzahl ? liste_(d, qs, gew, gesetzt.every(k => k === 'von' || k === 'bis') ? luecken : new Map(), f.o === 'alt', schmal() ? csvLink(f, bankkonten) : null, frageMonate(mitNummer, fehlt).alle) : !gesetzt.length ? nochNichts(T.umsaetze.nichtsTitel, T.umsaetze.nichtsText)
      : gesetzt.join() === 'q' ? leereAnsicht('treffer', { satz: T.umsaetze.nichtsPasst, nurSuche: true, zurueck: () => setze({ q: '' }) })
        : leereAnsicht('treffer', { satz: verdreht || T.umsaetze.nichtsPasst, zurueck: ohneFilter }));
    fokusWieder(inhalt);
    if (zurueckgeklappt && $('umsWeiter')) $('umsWeiter').focus();
    zurueckgeklappt = false;
    performance.mark('lotwise:umsaetze');           // je Ansicht und Datenstand einmal gebaut (Tests zählen das)
  }).catch(e => { if (box.dataset.ums === ansicht) ersetze(inhalt, fehler_(box, inhalt, e)); });
}
