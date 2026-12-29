// Übersicht: frei auf dem Grund der Wert mit seinem Strich, darunter investiertes Kapital, Gewinn, Rendite, Index und Bank; daneben die Hinweise.
// Dann in Kacheln Verlauf, Rechnung, Gewinn je Papier neben „Zuletzt eingegangen“ und Dividenden je Jahr neben der Aufteilung; am Handy klappen alle
// außer dem Verlauf zu. Ohne einen einzigen Kauf: der erste Schritt mit einer leeren Rechnung.
import { $, el, ersetze } from '../dom.js';
import { D, E, STATUS, depotName, kennungText, liste, papier } from '../daten.js';
import { datum, eur, kompakt, nf1, pct, stk } from '../format.js';
import { ggIndex, gruppe, jahresRenditen, kontozahlen, kopfzahlen, kurseVom, kursFehlt, lueckenGruppen, offeneErtraege, offenePapiere, ohnePapier, offenerWert, strich, verlaufGesamt, zahlungen } from '../rechnen.js';
import { S, adresse, filterLesen, filterText, gehe, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { B, BF, PF, kachel, kachelReihe, kasten, knopf, leer, leereAnsicht, segment, sobaldOffen, teil } from '../ui/bausteine.js';
import { erkl } from '../ui/erklaerung.js';
import { balken, linien } from '../ui/diagramme.js';
import { jahresBild, jahresTabelle, zahlungsJahre } from '../ui/jahresbild.js';
import { geprueft, rechnung, strichEl, strichHinweis } from '../ui/rechnung.js';
import { OHNE_ID, chips, depotSatz, depotWahl, dimWert, indexSatz, indexWahl, kaufLink, kopf, leereAuswahl, offenLink, offenePruef, teilName, vertrauen, zeitraumWahl, zrSatz } from '../ui/rahmen.js';
import { ablage, wahlKnopf, ziehen } from '../ui/ablage.js';
import { belegAnhaengen, belegeFehlen, selbstWeg } from '../ui/beleg.js';
import { schmal } from '../ui/breite.js';
import { ttK, ttZ } from '../ui/tooltip.js';
import { eingabeDialog, meldenKnopf } from '../laden.js';

/* ---------- Konto ohne einen einzigen Kauf ---------- */
const fragenHinweis = n => n ? el('div', { class: 'le-fragen' }, el('p', null, T.erster.fragen(n)), el('a', { class: 'knopf haupt', href: seitenLink('belege') }, T.erster.zuFragen)) : null;
function leeresKonto(box) {
  const offen = offenePruef(), z = T.ueb.teile;
  const flaeche = ablage({ art: offen ? '' : 'haupt' });
  const wurzel = el('div', { class: 'le-seite' },
    el('div', null, fragenHinweis(offen), el('h1', null, T.erster.titel), el('p', { class: 'le-text' }, T.erster.text), flaeche,
      el('h2', null, T.erster.andereTitel),
      el('p', null, el('button', { type: 'button', class: 'ub-link', 'data-schreibt': '', onclick: () => eingabeDialog() }, T.erster.vonHand), T.erster.oder, el('a', { href: seitenLink('einstellungen', 'h-import') }, T.erster.csv), '. ',
        el('a', { href: '/api/import/vorlage.csv?sprache=de', download: '' }, T.erster.vorlage)),
      el('h2', null, T.erster.woTitel), el('p', null, T.erster.wo)),
    kachel('h-beispiel', T.erster.rechnungTitel, null, null,
      rechnung({ name: T.erster.rechnungName, balken: false, zeilen: [...[T.ueb.eingezahlt, z.kurs, z.verkauf, z.ertraege, z.kosten].map(name => ({ name, wert: null })), { name: T.ueb.depotwert, wert: null, klasse: 'su' }] })));
  ziehen(wurzel, flaeche);
  ersetze(box, wurzel);
}
// Dasselbe kurz auf den Seiten Papiere und Dividenden & Zinsen
export function ersterSchritt(box, titel, ertraege = false) {
  const offen = offenePruef();
  ersetze(box, kopf(titel, null), fragenHinweis(offen), ertraege ? ersteErtraege(offen) : leereAnsicht('anfang', { titel: T.erster.titelKaeufe, satz: T.erster.textKaeufe,
    knoepfe: [wahlKnopf({ art: offen ? '' : 'haupt' }), knopf(T.erster.kaufVonHand, { onclick: () => eingabeDialog(), 'data-schreibt': '' })] }));
}
export const ersteErtraege = offen => leereAnsicht('anfang', { titel: T.erster.titelErtraege, satz: T.erster.textErtraege, knoepfe: [wahlKnopf({ art: offen ? '' : 'haupt' })] });

/* ---------- Zahlen, einmal je Ansicht ---------- */
// Summe der gefilterten Tranchen in der gewählten Rechenweise (Seite Papiere)
export const summeVon = K => K.merk.summe || (K.merk.summe = gruppe(E, K.gef));
// Sind einzelne Papiere gewählt (Filter oder Suche; die Depotwahl zählt nicht dazu)?
const einzelne = () => !!S.q || Object.keys(filterLesen()).some(k => k !== 'depot');
// Steuern und Entgelte ohne Papier gehören zu einem Depot; sind einzelne Papiere gewählt, bleiben sie weg
export const ohneVon = K => einzelne() ? [] : ohnePapier(D, K.ZR, filterLesen().depot || null);
// Zahlen der Übersicht, immer mit dem wirklich geflossenen Geld (rechnen.js). Je Rechnung eine Marke: Tests zählen, wie oft gerechnet
// wird (app.js reicht beides an die nächste Ansicht weiter, wenn sich nur Steuern oder Erträge geändert haben)
export const kopfVon = K => K.merk.kopf || (performance.mark('lotwise:kopfzahlen'), K.merk.kopf = kopfzahlen(E, K.gef.map(r => r.t), K.ZR, K.OPT.index, ohneVon(K)));
const jahreVon = K => K.merk.jahre || (performance.mark('lotwise:jahre'), K.merk.jahre = jahresRenditen(E, K.gef.map(r => r.t), K.ZR, D.stand));
const gefiltert = K => K.gef.length + K.offenGef.length !== K.alleD.length + K.offenR.length;
// Papiere ohne Kaufpreis (rechnen.js offeneRechnen): Der Depotwert enthält sie, alles übrige nicht. nurOhne: es gibt kein anderes Papier
const nurOhne = K => !K.gef.length && K.offenGef.length > 0;
const offenW = K => offenerWert(K.offenGef);
// Investiertes Kapital laut Kontoauszügen oder {gilt: false, …}, was dafür fehlt. Hängt am Filter, wird darum nie wie merk.kopf weitergereicht.
const kontoVon = K => K.merk.konto || (K.merk.konto = kontozahlen(kopfVon(K), D, K.ZR, { depots: filterLesen().depot || null, offen: K.offenR, teilmenge: gefiltert(K) }));
const endeVorher = K => K.ZR.bis < D.stand;
// Alles, was Wert, Rechnung und Notizen gemeinsam haben; s ist der eine Strich an der großen Zahl und an der Summe
function lageVon(K) {
  const z = kopfVon(K), k = kontoVon(K), wert = (k.gilt ? k.wert : z.wert) + offenW(K), ts = [...K.gef, ...K.offenGef].map(r => r.t);
  const ohneBestand = !ts.length && !k.gilt && !ohneVon(K).length, zeilen = ohneBestand ? [] : zeilenVon(K, z, k);
  const s = strich({ umfang: ohneBestand ? 'neutral' : einzelne() ? 'papier' : 'gesamt', tranchen: ts, papiere: D.papiere, kursstand: D.kursstand, status: STATUS, konto: k,
    teilmenge: gefiltert(K) || einzelne() || !!K.ZR.von || endeVorher(K) });
  return { z, k, wert, ohneBestand, zeilen, s: ohneBestand ? s : geprueft(zeilen, wert, s) };
}

/* ---------- Der Wert ---------- */
// Nach dem ersten Import holt der Server die Kurse nach (GET /api/status → kurse.nachholen {mit_kurs, gesamt, laeuft}); solange
// das läuft, sagt es der Satz am Strich, und die Zahl steht als vorläufig da
const kurseLaufen = () => !!(STATUS && STATUS.kurse && STATUS.kurse.nachholen && STATUS.kurse.nachholen.laeuft);
// Genau ein Satz erklärt den Strich: Kurse kommen noch, dann offene Fragen, sonst der Grund selbst. Vor strichEl() aufrufen.
function satzZumStrich(s) {
  if (kurseLaufen()) {
    const n = STATUS.kurse.nachholen;
    s.satzId = 'kurseHolen';
    return el('p', { class: 'ub-satz kurse-holen', role: 'status', id: s.satzId }, T.ueb.kurseHolen(n.mit_kurs || 0, n.gesamt || 0));
  }
  const offen = offenePruef(), lage = offen && s.art === 'offen' ? { art: 'offen', grund: 'frage', n: offen } : s, satz = strichHinweis(lage, { gross: true });
  s.satzId = lage.satzId;
  return satz;
}
const mitGrund = v => [v.wie, v.wie ? '. ' : null, v.erkl];
function wertTitel(K, k) {
  const tag = kurseVom(D, STATUS && STATUS.kurse && STATUS.kurse.bis, K.ZR.bis);
  if (endeVorher(K)) return erkl((k.gilt ? T.ueb.wertAmKonto : T.ueb.wertAm)(datum(K.ZR.bis)), [k.gilt ? T.erkl.wertKonto : T.erkl.wertHeute, tag ? ' ' + T.rahmen.kurse(datum(tag)) + '.' : null]);
  // immer der Tag der Schlusskurse; Papiere mit altem Kurs nennt ein Hinweis zu den Zahlen (standNotizen)
  const v = { was: tag ? T.rahmen.kurse(datum(tag)) : T.rahmen.keineKurse, wie: '', erkl: T.erkl.standKurse, ...(tag && alterKurs(K) ? {} : vertrauen(gezeigt(K))[0]) };
  const kurse = v.was === T.rahmen.keineKurse ? T.ueb.keineKurse : v.was;
  return [erkl(k.gilt ? T.ueb.wertKonto : T.ueb.depotwert, k.gilt ? T.erkl.wertKonto : T.erkl.wertHeute), ', ', el('span', { class: 'ub-kurse' }, erkl(v.link ? el('a', { href: v.link }, kurse) : kurse, mitGrund(v)))];
}
// Die Rechnung in einem Satz, nur für Vorleseprogramme (aria-describedby der großen Zahl)
function fliesssatz(K, z, k) {
  if (k.gilt) return T.ueb.satzKonto({ anfang: K.ZR.von || Math.abs(k.anfang) >= 0.005 ? B(k.anfang, 0) : null, zr: !!K.ZR.von, netto: B(Math.abs(k.netto), 0), minus: k.netto < -0.005, wert: B(k.wert, 0),
    guthaben: B(k.guthaben, 0), am: endeVorher(K) ? datum(K.ZR.bis) : null });
  const w = B(z.wert, 0), n = B(Math.abs(z.netto), 0), minus = z.netto < -0.005;
  // Summe und Einzahlung im selben Satz nur über dieselben Papiere: steckt im großen Wert etwas ohne Kaufpreis, gilt der Satz dem übrigen Teil
  if (nurOhne(K)) return T.offen.satzNur;
  if (offenW(K)) return T.offen.satz(teilName(K.offenGef), w, K.ZR.von ? B(z.anfang, 0) : null, n, minus);
  return K.ZR.von ? (minus ? T.ueb.satzZrMinus : T.ueb.satzZr)(B(z.anfang, 0), n, w)
    : endeVorher(K) ? (minus ? T.ueb.satzMinusAm : T.ueb.satzAm)(n, w, datum(K.ZR.bis)) : (minus ? T.ueb.satzMinus : T.ueb.satz)(n, w);
}
function wertTeil(K, L) {
  const { z, k, s, wert } = L, satz = satzZumStrich(s), [zahl, vorgelesen] = strichEl(s, eur(wert, 2).slice(0, -2), el('small', null, ' €'));
  zahl.setAttribute('aria-describedby', [zahl.getAttribute('aria-describedby'), 'depotwertSatz'].filter(Boolean).join(' '));
  return [el('p', { class: 'ub-titel' }, wertTitel(K, k)),
    el('p', { class: 'held-wert ub-wert', id: 'depotwert' }, zahl, vorgelesen),
    k.gilt ? el('p', { class: 'ub-davon' }, T.ueb.davonKonto(B(k.guthaben))) : null, satz,
    el('span', { class: 'erkl-text', id: 'depotwertSatz' }, fliesssatz(K, z, k))];
}

/* ---------- Die Rechnung ---------- */
// Was fehlt, je Papier: ein Papier beim Namen, mehrere als Zahl
const fehlName = os => { const l = offenePapiere(os), preis = l.some(p => p.kaufpreis), erloes = l.some(p => p.erloes); return preis && erloes ? T.ueb.beidesFehlt : erloes ? T.ueb.erloesFehlt : T.ueb.kaufpreisFehlt; };
const fehlSatz = (os, einer, viele) => { const l = offenePapiere(os); return l.length === 1 ? einer(stk(l[0].stueck), papier(l[0].isin).name) : viele(l.length); };
function fehlZeile(K, dazu = null) {
  const l = offenePapiere(K.offenGef), p = l[0];
  const weg = l.length > 1 ? [offenLink(l.flatMap(x => x.ids)), T.offen.ansehen]
    : p.ids.length > 1 ? [seitenLink('papier', p.isin), T.offen.ansehen] : [kaufLink(p.ids[0]), p.kaufpreis ? T.offen.eintragen : T.offen.erloesEintragen];
  return { id: OHNE_ID, name: erkl(el('mark', null, fehlName(K.offenGef)), [T.erkl.standOffen, dazu ? [' ', dazu] : null]), sub: [fehlSatz(K.offenGef, T.ueb.stueckVon, T.ueb.nPapiere), '. ', el('a', { href: weg[0] }, weg[1])], wert: offenW(K), offen: true, art: 'offen' };
}
// Investiertes Kapital, einmal für die Kennzahl und für die Zeile der Rechnung: Betrag, Erklärung und wie sicher er ist
function kapitalVon(K, z, k) {
  const zr = !!K.ZR.von;
  return { wert: (k.gilt ? k : z).netto, zusatz: !k.gilt ? T.ueb.geschaetztKurz : k.vorschlaege ? T.ueb.vorlaeufigKurz : k.vonHand ? T.ueb.vonHandKurz : T.ueb.lautAuszug,
    erklaerung: k.gilt ? [zr ? T.erkl.eingezahltKontoZr : T.erkl.eingezahltKonto, ' ', k.vonHand ? T.erkl.vonHandDabei + ' ' : null, T.erkl.eingezahltVergleich(B(z.netto, 0))] : [zr ? T.erkl.eingezahltZr : T.erkl.eingezahlt, ' ', fehltText(k)] };
}
// anfang + Einzahlung + alle Teile des Gewinns + Papiere ohne Kaufpreis = der große Wert, ungerundet aus kopfzahlen() und kontozahlen()
function zeilenVon(K, z, k) {
  // Dividenden aus Käufen ohne Kaufpreis zählen nicht im Gewinn: Sie stehen als Zusatz da, mit der Summe, die „Dividenden & Zinsen“ nennt
  const o = offeneErtraege(K.offenGef), viel = w => Math.abs(w) >= 0.005, dazu = (w, im) => viel(w) ? T.ueb.ausOhne(B(w), fehlSatz(K.offenGef, T.ueb.stueckVon, T.ueb.nPapieren), viel(im) ? B(w + im) : null) : null;
  if (nurOhne(K)) return [fehlZeile(K, dazu(o.ertraege + o.rueck, 0))];
  const t = z.teile, N = T.ueb.teile, Z = T.ueb.zusatz, zr = !!K.ZR.von, { anfang } = k.gilt ? k : z, kapital = kapitalVon(K, z, k), netto = kapital.wert, vorher = zr || Math.abs(anfang) >= 0.005;
  const rueck = z.rs.some(r => r.abgIn.some(a => a.art === 'rueckzahlung' || a.art === 'rueckgabe'));
  const woher = netto < -0.005 ? T.ueb.eingezahltMinus : zr ? T.ueb.seitdem : T.ueb.eingezahltZusatz;
  const mitDazu = (text, w, im) => viel(w) ? [text, ' ', dazu(w, im)].flat() : text, allein = (viel(z.teile.ertraege) ? 0 : o.ertraege) + (viel(z.teile.rueck || 0) ? 0 : o.rueck);
  const posten = (name, wert, text, sub) => wert != null && Math.abs(wert) >= 0.005 ? { name: erkl(name, text), sub, wert } : null;
  return [
    vorher ? { name: erkl(zr ? T.ueb.wertAnfang(datum(K.ZR.von)) : T.ueb.guthabenVorher, zr ? T.erkl.anfang : T.erkl.anfangKonto), sub: k.gilt && zr ? Z.anfangKonto : null, wert: anfang, art: 'grund' } : null,
    { name: erkl(T.ueb.eingezahlt, kapital.erklaerung), sub: woher + kapital.zusatz, wert: netto, art: vorher ? 'neutral' : 'grund' },
    posten(N.kurs, t.kurs, T.erkl.kurs, Z.kurs), posten(N.verkauf, t.verkauf, T.erkl.verkauf, rueck ? Z.verkauf : null),
    posten(N.ertraege, t.ertraege, mitDazu(T.erkl.ertraege(B(z.ertraegeBrutto, 0)), o.ertraege, t.ertraege), viel(o.ertraege) ? Z.ertraegeTeil : Z.ertraege), posten(N.sach, t.sach, [T.ueb.sach(z.sachAus), ' ', T.erkl.sach], Z.sach),
    posten(N.rueck, t.rueck, mitDazu(T.erkl.rueck, o.rueck, t.rueck)), posten(N.kosten, t.kosten, T.erkl.kosten, Z.kosten), posten(N.ohne, t.ohne, T.erkl.ohnePapier), posten(N.bank, k.gilt ? k.bank : null, T.erkl.bank, Z.bank),
    K.offenGef.length ? fehlZeile(K, dazu(allein, 0)) : null].filter(Boolean);
}
// Was für die genaue Zahl aus den Kontoauszügen fehlt: höchstens drei Lücken, der Rest als Zahl
const lueckeText = l => l.konto === undefined ? T.ueb.lueckeViele[l.grund](l.anzahl.toLocaleString('de-DE'), l.von && datum(l.von)) : T.ueb.luecke[l.grund](l.konto ? T.umsaetze.kontoName(l.konto, l.waehrung) : '', T.ueb.lueckeZeit(l.von && datum(l.von), l.bis && datum(l.bis)), l.von && datum(l.von));
const fehltText = k => {
  if (k.grund !== 'luecke' || !k.fehlt.length) return T.ueb.fehltGrund[k.grund] || T.ueb.fehltGrund.unbekannt;
  const gruppen = lueckenGruppen(k.fehlt), rest = gruppen.slice(3).reduce((n, l) => n + (l.anzahl || 1), 0);
  return T.ueb.fehlt(gruppen.slice(0, 3).map(lueckeText).join('; ') + (rest ? T.ueb.fehltMehr(rest) : ''));
};
const umsaetzeLink = (text, uf = {}) => el('a', { href: adresse('umsaetze', '', { k: '', uf: new URLSearchParams(uf).toString() }) }, text);
function kontoHinweis(k) {
  if (k.gilt) return k.vorschlaege ? el('p', { id: 'kontoHinweis' }, T.ueb.vorlaeufig(k.vorschlaege), ' ', umsaetzeLink(T.ueb.vorlaeufigLink, { z: 'vorschlag' })) : null;
  return k.grund === 'luecke' ? el('p', { id: 'kontoHinweis' }, fehltText(k), ' ', umsaetzeLink(T.ueb.zuUmsaetzen)) : null;
}
// Papiere, zu denen Kurs und Kaufpreis fehlen: Sie stecken mit 0 € im Depotwert
const wertlose = K => offenePapiere(K.offenGef).filter(p => p.ohneWert > 0);
function rechnungTeil(K, L) {
  const tabelle = rechnung({ id: 'rechnung', name: T.ueb.rechnungTitel, zeilen: L.zeilen, summe: { name: L.k.gilt ? T.ueb.wertKonto : T.ueb.depotwert, wert: L.wert, strich: L.s } });
  const ziel = tabelle.querySelector('#' + OHNE_ID), wertFehlt = wertlose(K);
  if (ziel) ziel.tabIndex = -1;                        // der Vermerk am Gewinn springt hierher
  return [tabelle, el('div', { class: 'ub-fuss' },
    wertFehlt.length ? el('p', { id: 'wertFehlt' }, el('a', { href: offenLink(wertFehlt.flatMap(p => p.ids)) }, T.offen.wertFehlt(wertFehlt.map(p => [stk(p.ohneWert), papier(p.isin).name])))) : null,
    L.s.art === 'belegt' ? null : kontoHinweis(L.k), S.steuer === '0' || S.div === '0' ? el('p', { id: 'immerEcht' }, erkl(T.ueb.immerEcht, T.ueb.immerEchtErkl)) : null)];
}

// Kernzeile am Handy: der Kursgewinn; ohne ihn der größte andere Posten
function rechnungKern(K, { z, k, ohneBestand }) {
  if (ohneBestand || nurOhne(K)) return null;
  const da = w => w != null && Math.abs(w) >= 0.005;
  if (da(z.teile.kurs)) return [el('b', null, BF(z.teile.kurs)), ' ', erkl(T.ueb.teile.kurs, T.erkl.kurs)];
  const [name, w] = Object.entries({ ...z.teile, bank: k.gilt ? k.bank : 0 }).filter(x => da(x[1])).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))[0] || [];
  return name ? [el('b', null, BF(w)), ' ', T.ueb.teile[name]] : null;
}
function rechnungGelb(K, { zeilen }) {
  const z = zeilen.find(x => x.offen), ohneWert = wertlose(K);
  return z ? [el('mark', null, fehlName(K.offenGef)), ' ', z.sub.at(-1).cloneNode(true),
    ohneWert.length ? [el('br'), el('mark', null, T.offen.nichtImWert(ohneWert.length)), ' ', el('a', { href: offenLink(ohneWert.flatMap(p => p.ids)) }, T.kaeufe.ansehen)] : null] : null;
}

/* ---------- Unter dem Wert: Kapital, Gewinn, Rendite, Index, Bank; daneben die Hinweise ---------- */
const notiz = (id, zahl, ...satz) => el('div', { class: 'ub-notiz', id }, el('p', { class: 'ub-zahl' }, zahl), el('p', null, satz));
function kapitalNotiz(K, { z, k }) {
  const { wert, zusatz, erklaerung } = kapitalVon(K, z, k), name = erkl(T.ueb.eingezahlt, erklaerung);
  return notiz('n-kapital', B(wert), K.ZR.von ? [name, T.ueb.imZeitraum, zusatz] : [el('span', { class: 'ub-wort' }, name, zusatz[0]), zusatz.slice(1)]);   // das Komma bleibt am Wort
}
function gewinnNotiz(K, { z, k }) {
  const zr = !!K.ZR.von, ohne = K.offenGef.length ? [' ', T.ueb.gilt(fehlSatz(K.offenGef, T.ueb.ohneEines, T.ueb.ohneViele)), ' ', T.erkl.ohneFehlende] : null;
  return notiz('n-gewinn', BF((k.gilt ? k : z).gewinn), erkl(T.ueb.gewinn, [k.gilt ? T.erkl.gewinnKonto : zr ? T.erkl.gewinnZr : T.erkl.gewinn, ohne]),
    zr ? T.ueb.imZeitraum : T.ueb.bisher, k.gilt ? T.ueb.gewinnZusatzKonto : null);
}
// Verweis in „Charts“ hinter einem Satz; das Handy hat die Seite nicht
const zuCharts = (id, text) => schmal() ? null : [' ', el('a', { id, class: 'ub-link', href: seitenLink('charts') }, text)];
// Mittel der vollen Kalenderjahre; ohne volles Jahr das laufende bzw. angebrochene. Die einzelnen Jahre zeigt „Charts“. Als kleine Tabelle in der
// Erklärung stehen sie nur, wo die Charts sie nicht zeigen: am Handy und bei Suche oder Filter (die Charts kennen nur die Depotwahl).
function renditeNotiz(K) {
  const j = jahreVon(K), imJahr = j.mittel != null;
  let wert = leer(), satz = '';
  if (imJahr) { wert = PF(j.mittel); satz = j.mittel === -1 ? T.ueb.paTotal(j.total) : T.ueb.paMittel(j.voll) + (j.total ? T.ueb.paOhneTotal(j.total) : ''); }
  else if (j.jahre.length) { const l = j.jahre.filter(x => x.rendite != null).pop() || j.jahre[j.jahre.length - 1]; wert = PF(l.rendite); satz = l.seit11 ? T.ueb.paSeit11 : T.ueb.paAb(datum(l.von)); }
  const zeit = x => x.voll ? '' : x.laufend && x.seit11 ? T.ueb.jahrSeit11 : x.von.slice(5) !== '01-01' ? T.ueb.jahrAb(datum(x.von)) : x.bis.slice(5) !== '12-31' ? T.ueb.jahrBis(datum(x.bis)) : '';
  const hier = schmal() || gefiltert(K);
  const jahre = hier && j.jahre.length ? [el('p', null, T.erkl.paJahre), el('table', { class: 'erkl-jahre' }, el('tbody', null, j.jahre.map(x =>
    el('tr', null, el('th', { scope: 'row' }, String(x.jahr), zeit(x) ? el('span', null, ' ' + zeit(x)) : null), el('td', null, x.rendite == null ? '–' : pct(x.rendite))))))] : null;
  return notiz('n-rendite', wert, imJahr ? el('span', { class: 'nur-vorlesen' }, T.ueb.rendite, ' ') : null, erkl(imJahr ? T.ueb.imJahr : T.ueb.rendite, [jahre, el('p', null, T.erkl.pa)]), satz ? ', ' + satz : null, j.jahre.length ? zuCharts('zuJahren', T.charts.verweis.jahre) : null);
}
// Wie viel mehr oder weniger aus demselben Geld an denselben Tagen im Index geworden wäre (Käufe ohne Indexkurse zählen auf keiner Seite), dazu der Unterschied der Jahresrendite über dieselben Käufe. Den Fonds hinter dem Index nennt
// GET /api/indizes (einmal je Datenstand). index_standard ist null, solange der gewählte Index keine Kurse hat: dann steht bis zum
// nächsten Kurslauf der erste Index mit Kursen da, und ein Satz unter allen vier Zahlen sagt das (in der schmalen Spalte bräche er oft um).
function indexNotiz(K, { z }) {
  const idx = K.OPT.index, fonds = el('span'), ohne = el('p', { class: idx ? 'ub-index-satz' : null, hidden: true }), nachsatz = (...x) => { ersetze(ohne, x); ohne.hidden = false; };
  liste('/api/indizes').then(r => {
    const l = r.indizes || [], x = l.find(i => i.name === idx), std = l.find(i => i.standard);
    if (idx) fonds.textContent = T.erkl.indexFonds(idx, x && x.isin ? kennungText(x.isin) : '');
    if (D.index_standard) return;
    if (std && !std.hat_kurse) nachsatz(T.ueb.indexOhneKurse(std.name, idx));
    else if (!idx) nachsatz(T.ueb.keinIndex, '. ', el('a', { href: seitenLink('einstellungen', 'h-index') }, T.ueb.indexEinrichten));
  }).catch(() => { if (idx) fonds.textContent = T.erkl.indexFonds(idx, ''); });
  if (!idx) return el('div', { id: 'n-index' }, ohne);
  const gi = ggIndex(gruppe(E, z.rs)), gm = gi && gruppe(E, gi.mit), pa = gm ? E.pa(gm) : null, pai = gm ? E.paIdx(gm) : null, d = pa != null && pai != null ? Math.round((pa - pai) * 1000) / 10 : null;
  const satz = indexSatz(gi ? gi.diff : 0, idx, [d == null ? null : T.ueb.indexPP(d, nf1.format(Math.abs(d))) + ' ', T.erkl.index, ' ', gi && gi.fehlt ? T.ueb.indexFehlt(gi.fehlt) + ' ' : null, K.offenGef.length ? T.erkl.ohneFehlende + ' ' : null, fonds]), wahl = indexWahl(Object.keys(D.index || {}), idx);
  if (!gi) return [notiz('n-index', leer(), T.ueb.indexNichts, satz.at(-1), wahl), ohne];
  return [notiz('n-index', satz[0], satz.slice(1), wahl, zuCharts('zumVerlauf', T.charts.verweis.verlauf)), ohne];
}
// Vergleich mit der Bank: je Depot der jüngste Depotauszug, nur für die gezeigten Depots mit Bestand; ein nie verglichenes nennt der Satz.
// Bis die Zahlen da sind, steht nur der Weg zum Vergleich; hat es der Satz am Strich schon gesagt, bleibt die Zeile weg. Sind einzelne
// Papiere gewählt, fehlt sie: Der Auszug vergleicht das ganze Depot. Ist (noch) nicht jedes Depot verglichen, ist sie ein Hinweis zu den Zahlen.
function bankNotiz(K, s) {
  if (einzelne()) return {};
  const gew = filterLesen().depot, mitBestand = new Set(D.tranchen.filter(t => t.rest > 0 && (!gew || gew.includes(t.depot))).map(t => t.depot));
  const verglichen = new Set(((STATUS && STATUS.abgleich && STATUS.abgleich.je_depot) || []).map(x => x.depot_id)), ohne = [...mitBestand].filter(d => !verglichen.has(d));
  const keiner = !verglichen.size || ohne.length === mitBestand.size, weg = text => el('a', { href: seitenLink('abgleich') }, text);
  const p = el('p', { id: 'n-bank' }, erkl(weg(keiner ? T.rahmen.keinAbgleich : T.ueb.bankAnsehen), keiner ? mitGrund({ wie: T.rahmen.keinAbgleichWie, erkl: T.erkl.standAbgleich }) : T.erkl.standAbgleich));
  const gesagt = s.grund === 'abgleich' && !offenePruef() && !kurseLaufen();
  if (keiner) return gesagt ? {} : { hinweis: p };
  p.hidden = gesagt && !ohne.length;
  liste('/api/abgleich').then(r => {
    const je = new Map();
    for (const x of r.stichtage || []) if ((!gew || gew.includes(x.depot)) && (!je.has(x.depot) || x.stichtag > je.get(x.depot).stichtag)) je.set(x.depot, x);
    const l = [...je.values()], n = l.reduce((a, x) => a + x.positionen, 0), ok = l.reduce((a, x) => a + x.ok, 0), einer = new Set(l.map(x => x.stichtag)).size === 1;
    if (!n) return;
    p.hidden = false;
    ersetze(p, T.ueb.bankStimmt(ok, n, ohne.length ? l.map(x => depotName(x.depot)) : null), erkl(einer ? T.ueb.bankAuszug : T.ueb.bankAuszuege, T.erkl.standAbgleich), einer ? T.ueb.bankVom(datum(l[0].stichtag)) : null, T.ueb.bankUeberein, ohne.length ? T.ueb.bankOhne(ohne.map(depotName)) : null, ' ', el('a', { href: seitenLink('abgleich') }, T.ueb.bankAnsehen));
  }).catch(() => {});                                  // dann bleibt der kurze Satz stehen
  return ohne.length ? { hinweis: p } : { vergleich: p };
}
// Was sonst noch zum Stand der Zahlen gehört und nicht schon dasteht: Kurse stehen am Wert, fehlende Kaufpreise in der Rechnung, Fragen am Strich
const gezeigt = K => [...K.gef, ...K.offenGef];
const alterKurs = K => { const v = vertrauen(gezeigt(K))[0]; return !!v && v.art !== 'ok'; };
const standNotizen = K => vertrauen(gezeigt(K)).slice(alterKurs(K) && !endeVorher(K) && kurseVom(D, STATUS && STATUS.kurse && STATUS.kurse.bis, K.ZR.bis) ? 0 : 1).filter(v => ![T.erkl.standAbgleich, T.erkl.standOffen, T.erkl.standPruefen].includes(v.erkl))
  .map(v => el('p', { class: 'ub-stand' }, erkl(v.link ? el('a', { href: v.link }, v.was) : v.was, mitGrund(v))));
// Regel für das, was gerade dasteht: ein gewähltes Depot, sonst alles zusammen (den Rückblick gibt es nur dafür). Für andere Filter
// gibt es keine Regel. Der Gewinn einer Regel gilt seit dem Kauf, passt also nicht zu einem gewählten Zeitraum.
function meldenHier(K) {
  const gew = filterLesen().depot || [];
  if (einzelne() || gew.length > 1 || !D.tranchen.some(t => t.rest > 0)) return null;
  const arten = [...(K.ZR.von || endeVorher(K) ? [] : ['gewinn']), 'depot_hoch', 'depot_rueckgang'];
  return meldenKnopf(gew.length === 1 ? { arten, ziel: 'depot', ziel_id: gew[0], fuer: depotName(gew[0]) } : { arten: [...arten, 'rueckblick'], ziel: 'alle' });
}
// Was an den Zahlen geschätzt, veraltet oder nicht verglichen ist, steht mit seiner Anzahl in einer eigenen Kachel, am Handy anfangs zu
function hinweise(K, bank) {
  const l = [bank.hinweis, ...standNotizen(K)].filter(Boolean);
  if (!l.length) return null;
  const k = kachel('h-hinweise', T.ueb.hinweise(l.length), null, null, el('ul', { class: 'k-baender' }, l.map(x => el('li', null, x))), { klapp: 'zu' });
  k.id = 'zahlenHinweise';
  return k;
}
const notizen = (K, L, bank) => [
  nurOhne(K) ? el('p', { id: 'erstKaufpreis' }, T.ueb.erstKaufpreis) : el('div', { class: 'ub-zahlen' }, teil(() => kapitalNotiz(K, L)), teil(() => gewinnNotiz(K, L)), teil(() => renditeNotiz(K)), teil(() => indexNotiz(K, L))),
  teil(() => bank().vergleich)];

/* ---------- Verlauf ---------- */
// Linie und Fläche rechnen nur mit Papieren, deren Kaufpreis bekannt ist; gibt es keine anderen, steht der Wert allein da
const verlaufVon = K => K.merk.verlauf !== undefined ? K.merk.verlauf : (K.merk.verlauf = nurOhne(K) ? verlaufGesamt(E, [], K.offenGef.map(r => r.t), K.OPT) : verlaufGesamt(E, K.gef.map(r => r.t), [], K.OPT));
function verlaufTeil(K) {
  const v = verlaufVon(K), mitGeld = kontoVon(K).gilt, nur = nurOhne(K);
  return kachel('h-verlauf', K.ZR.von ? T.ueb.verlauf(zrSatz(K.ZR)) : v ? T.ueb.verlaufSeit(D.tage[v.i0].slice(0, 4)) : T.ueb.verlaufNur,
    [mitGeld ? T.erkl.verlaufKonto : T.erkl.verlauf, K.offenGef.length && !nur ? ' ' + fehlSatz(K.offenGef, T.ueb.verlaufOhneEines, T.ueb.verlaufOhneViele) : null], null,
    el('div', { class: 'diagramm', id: 'cVerlauf', tabindex: '0', role: 'img', 'aria-label': T.ueb.verlaufAria }));
}
function verlaufZeichnen(box, K) {
  const v = verlaufVon(K), nur = nurOhne(K);
  if (!v) { ersetze(box, leereAnsicht('klein', { satz: T.ueb.keinBestand })); return; }
  const x = D.tage.slice(v.i0, v.iEnd + 1), k = kontoVon(K), ein = (k.gilt ? k : kopfVon(K)).amTag(x), geld = k.gilt ? k.guthabenAmTag(x) : null, wert = Array.from(v.wert, (w, i) => geld ? w + geld[i] : w);
  const hoehe = schmal() ? 200 : 260, n = x.length - 1, alle = nur ? wert : wert.concat(ein), [lo, hi] = alle.reduce(([a, b], w) => [Math.min(a, w), Math.max(b, w)], [0, 0]);
  const abstand = nur ? 0 : (wert[n] - ein[n]) / (hi - lo || 1) * (hoehe - 36);                              // Höhe der Fläche am Ende, in Pixeln
  linien(box, { x, hoehe, fmt: kompakt, null: true, titel: T.ueb.verlaufAria, wert: v => eur(v, 0),
    reihen: [{ werte: wert, farbe: 's2', breite: 2.2, ende: T.ueb.depotwert }, ...(nur ? [] : [{ werte: ein, farbe: 'neutral', breite: 2, ende: T.ueb.eingezahlt }])],
    flaeche: nur ? null : { oben: 0, unten: 1, name: Math.abs(abstand) < 24 ? null : abstand < 0 ? T.ueb.verlust : T.ueb.gewinn },
    tip: i => [ttK(datum(x[i])), ttZ(geld ? T.ueb.depotwertKonto : T.ueb.depotwert, eur(wert[i], 0), 'b-s2'),
      nur ? null : [ttZ(K.ZR.von ? T.ueb.linieZr : T.ueb.eingezahlt, eur(ein[i], 0), 'b-neutral'), ttZ(T.ueb.gewinnBis, eur(wert[i] - ein[i], 0, true))]] });
}

/* ---------- Gewinn je Papier, Aufteilung, Dividenden je Jahr ---------- */
// [isin, Gewinn, ohne Kurs] je Papier, die größten Beträge zuerst; ohne Kurs ist der Gewinn unbekannt, nicht 0 €
function beitraege(K) {
  if (K.merk.beitrag) return K.merk.beitrag;
  const je = new Map();
  for (const r of kopfVon(K).rs) { if (!je.has(r.t.isin)) je.set(r.t.isin, []); je.get(r.t.isin).push(r); }   // nach Steuern, mit Erträgen wie oben
  return K.merk.beitrag = [...je].map(([isin, rs]) => [isin, gruppe(E, rs).gewinn, rs.some(kursFehlt)]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
}
const beitragKern = K => { const [isin, w] = beitraege(K).find(x => !x[2]) || []; return isin ? [el('b', null, BF(w, 0)), ' ', erkl(w < 0 ? T.ueb.verlust : T.ueb.gewinn, T.erkl.beitrag), ', ', papier(isin).name] : null; };
function beitragZeichnen(box, K) {
  const alle = beitraege(K);
  const hoechstens = schmal() ? 8 : 12, gezeigt = alle.slice(0, hoechstens).sort((a, b) => b[1] - a[1]), rest = alle.slice(hoechstens), summe = rest.reduce((s, x) => s + x[1], 0);
  const os = offenePapiere(K.offenGef);
  balken(box, [...gezeigt.map(([isin, gw, ohne]) => ({ name: el('span', null, el('a', { href: seitenLink('papier', isin) }, papier(isin).name)), wert: ohne ? 0 : gw, inhalt: ohne ? el('span', { class: 'ub-fehlt' }, T.kaeufe.kursFehlt) : BF(gw, 0) })),
    ...(rest.length ? [{ name: el('span', null, T.ueb.uebrige(rest.length)), wert: summe, inhalt: BF(summe, 0) }] : []),
    ...(os.length ? [{ name: el('span', null, el('a', { href: os.length === 1 ? seitenLink('papier', os[0].isin) : offenLink(os.flatMap(p => p.ids)) }, fehlSatz(K.offenGef, T.ueb.stueckVon, T.ueb.nPapiere))), wert: 0,
      inhalt: el('span', { class: 'ub-fehlt' }, T.ueb.gewinnOffen) }] : [])], { divergent: true, leerText: T.ueb.keineKaeufe });
}
// { l: [[Wert des Merkmals, Depotwert]], größter zuerst, „ohne Angabe“ zuletzt; sum }
function aufteilung(K) {
  const merk = 'aufteilung|' + S.auf;
  if (K.merk[merk]) return K.merk[merk];
  const auf = new Map(); let sum = 0;
  for (const r of [...K.gef, ...K.offenGef]) if (r.wert > 0) { const k = papier(r.t.isin)[S.auf] || '–'; auf.set(k, (auf.get(k) || 0) + r.wert); sum += r.wert; }
  return K.merk[merk] = { l: [...auf].sort((a, b) => (a[0] === '–') - (b[0] === '–') || b[1] - a[1]), sum };
}
// Der größte Teil, auch wenn es „ohne Angabe“ ist, das im Bild zuletzt steht
function aufKern(K) {
  const { l, sum } = aufteilung(K);
  if (!l.length) return null;
  const [k, w] = l.reduce((a, x) => x[1] > a[1] ? x : a);
  return [el('b', { class: 'num' }, nf1.format(w / sum * 100) + ' %'), ' ', erkl(T.ueb.anteil, T.erkl.auf), ', ', dimWert(S.auf, k)];
}
function aufteilungZeichnen(box, K) {
  const { l, sum } = aufteilung(K);
  const link = k => adresse('kaeufe', '', { f: filterText({ ...filterLesen(), [S.auf]: [k] }), k: '', sel: '' });
  balken(box, l.map(([k, w]) => ({ name: el('span', null, el('a', { href: link(k) }, dimWert(S.auf, k)), k === '–' ? [el('span', { class: 'sub' }, el('a', { href: seitenLink('einstellungen', 'h-pap') }, T.ueb.angabenErgaenzen))] : null),
    wert: w, inhalt: [nf1.format(w / sum * 100) + ' %', el('span', { class: 'ub-betrag' }, B(w, 0))] })), { neutral: true, leerText: T.ueb.keinBestand });
}
const ertragJahreVon = K => K.merk.ertragJahre || (K.merk.ertragJahre = zahlungsJahre([...K.gef, ...K.offenGef]).slice(-10));
function ertragZeichnen(box, K) {
  const j = ertragJahreVon(K);
  if (!j.length) { ersetze(box, leereAnsicht('klein', { satz: T.ertr.keine })); return; }
  jahresBild(box, j);
}
// Neu gezeichnet wird nur das Bild; die Tabelle mit denselben Zahlen steht einmal darunter
function ertragTabelle(K) { const j = ertragJahreVon(K); return j.length ? jahresTabelle(j) : null; }
const ertragKern = K => { const x = ertragJahreVon(K).at(-1); return x ? [el('b', null, B(x[1].n, 0)), ' ', erkl(T.ertr.ausgezahlt, T.erkl.ertragUeb), ' ' + x[0]] : null; };

/* ---------- Zuletzt eingegangen ---------- */
// Dividenden und Zinsen wie auf „Dividenden & Zinsen“, ohne Steuern und Entgelte: am Rechner die letzten sieben, am Handy fünf
function zuletztKachel(K) {
  const l = zahlungen([...K.gef, ...K.offenGef]).filter(z => z.zahlung), da = l.slice(0, schmal() ? 5 : 7), ohne = da.reduce((n, z) => n + z.fehlt.size, 0);
  const zeile = z => el('li', null, el('span', null, el('a', { href: seitenLink('papier', z.isin) }, papier(z.isin).name),
    el('span', { class: 'sub' }, datum(z.tag), ', ', T.art[z.aus] || T.herkunft[z.aus] || T.art[z.typ] || z.typ, z.selbst_gebucht ? [', ', selbstWeg(z)] : null,
      z.ohne ? [' ', el('mark', null, T.beleg.fehlt), ' ', belegAnhaengen('leise mini')] : z.keiner ? ', ' + T.beleg.keiner : null)), el('span', { class: 'ub-zahlung' }, B(z.n)));
  return kachel('h-zuletzt', T.ueb.zuletztTitel, null, el('a', { href: seitenLink('ertraege') }, T.ueb.alleZahlungen),
    da.length ? el('ul', { class: 'k-baender ub-zuletzt' }, da.map(zeile)) : leereAnsicht('klein', { satz: T.ertr.nichts }),
    { klapp: 'zu', kern: l.length ? [el('b', null, B(l[0].n)), T.ueb.amTag(datum(l[0].tag))] : null,
      gelb: belegeFehlen(ohne) });
}

/* ---------- Die Seite ---------- */
// Für Kernzeile und Gelbes: Scheitert die Rechnung, sagt es schon der Inhalt der Kachel
const still = fn => { try { return fn(); } catch (e) { return null; } };
export function uebersicht(box, K) {
  if (!D.tranchen.length) { leeresKonto(box); return; }
  const n = K.gef.length + K.offenGef.length;
  let lage = null;
  const L = () => lage || (lage = lageVon(K));          // scheitert die Rechnung, erscheinen die übrigen Teile trotzdem
  let gemerkt = null;                                   // der Vergleich mit der Bank steht unter den Zahlen oder zählt als Hinweis
  const bank = () => gemerkt || (gemerkt = bankNotiz(K, L().s));
  const da = teil(() => !L().ohneBestand) !== false;
  const melden = da && schmal();                         // am Handy zuerst die Zahlen, dann „Benachrichtigen, wenn …“
  ersetze(box,
    kopf(T.seiten.uebersicht, T.ueb.unter(depotSatz(), gefiltert(K) ? T.ueb.vonAllen(n, K.alleD.length + K.offenR.length) : T.ueb.kaeufe(n), zrSatz(K.ZR)), [zeitraumWahl(), melden ? null : meldenHier(K)], depotWahl()),
    chips({ ohneWeg: !da }),
    // passt nichts, steht hier nur der Weg zurück: eine große Null sähe aus wie ein leeres Depot
    da ? null : leereAuswahl(K, K.alleD.length + K.offenR.length > 0, { treffer: T.leer.keinKauf, zeitraum: T.ueb.keinBestand }),
    da ? [el('div', { class: 'ub-oben' },
      el('div', null,
        el('section', { class: 'ub-stand-wert' + (kurseLaufen() ? ' vorlaeufig' : ''), 'aria-label': T.ueb.depotwert }, teil(() => wertTeil(K, L()))),
        el('section', { class: 'ub-notizen', 'aria-label': T.ueb.kennzahlen }, teil(() => notizen(K, L(), bank))),
        melden ? meldenHier(K) : null),
      teil(() => hinweise(K, bank()))),
      teil(() => verlaufTeil(K)),
      kachel('h-rechnung', T.ueb.rechnungTitel, null, null, teil(() => rechnungTeil(K, L())), { klasse: 'ub-rechnung', klapp: 'zu', kern: still(() => rechnungKern(K, L())), gelb: still(() => rechnungGelb(K, L())) }),
      kachelReihe('links',
        kachel('h-beitrag', T.ueb.beitragTitel, T.erkl.beitrag, el('a', { href: seitenLink('kaeufe') }, T.ueb.allePapiere(new Set([...K.gef, ...K.offenGef].map(r => r.t.isin)).size)), el('div', { class: 'balken', id: 'cBeitrag' }), { klapp: 'zu', kern: still(() => beitragKern(K)) }),
        teil(() => zuletztKachel(K))),
      kachelReihe('links',
        kachel('h-ertr', T.ueb.ertragTitel, T.erkl.ertragUeb, el('a', { href: seitenLink('ertraege') }, T.ueb.alleErtraege), [el('div', { class: 'diagramm', id: 'cErtrag' }), teil(() => ertragTabelle(K))], { klapp: 'zu', kern: still(() => ertragKern(K)) }),
        kachel('h-auf', schmal() ? T.ueb.aufNach(T.dim[S.auf]) : T.ueb.aufTitel, T.erkl.auf, segment(T.ueb.aufTitel, Object.entries(T.ueb.aufWahl), S.auf, w => gehe({ auf: w }, true)), el('div', { class: 'balken', id: 'cAuf' }), { klapp: 'zu', kern: still(() => aufKern(K)) }))] : null);
  for (const [id, zeichnen] of [['cVerlauf', verlaufZeichnen], ['cBeitrag', beitragZeichnen], ['cAuf', aufteilungZeichnen], ['cErtrag', ertragZeichnen]]) if ($(id)) sobaldOffen($(id), b => kasten(b, x => zeichnen(x, K)));   // erst im Dokument und offen haben sie ihre Breite
}
