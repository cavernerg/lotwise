// Papiere ohne Kaufpreis (rechnen.js: offeneRechnen, offenerWert, verlaufGesamt, offenePapiere): Der Depotwert enthält sie, Gewinn,
// Rendite, netto eingezahlt und Index rechnen ohne sie und nennen sie. Alle Zahlen von Hand gerechnet, nur erfundene Bestände.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { berechne, ertragJahre, filtere, ggIndex, gruppe, jahresRenditen, kontozahlen, kopfzahlen, kurseErgaenzen, offenePapiere, offeneRechnen, offenerWert, verlaufGesamt } from '../../oberflaeche/js/rechnen.js';

const nah = (ist, soll, was, tol = 1e-6) => assert.ok(ist != null && Math.abs(ist - soll) <= tol, `${was}: ${ist} statt ${soll}`);
const TAGE = Array.from({ length: 900 }, (_, i) => new Date(Date.UTC(2024, 0, 1 + i)).toISOString().slice(0, 10)), STAND = TAGE.at(-1);
let nr = 0;
function tr(isin, i, stueck, einstand, { herkunft = 'kauf', depot = 'd1', abg = [], ert = [] } = {}) {
  const abgaenge = abg.map(a => ({ buchung_id: ++nr, datum: TAGE[a.i], art: a.art || 'verkauf', stueck: a.stueck, brutto: a.netto, netto: a.netto, gebuehren: a.netto == null ? null : 0, steuern: a.netto == null ? null : 0 }));
  return { id: ++nr, depot, isin, datum: TAGE[i], herkunft, stueck, rest: stueck - abg.reduce((s, a) => s + a.stueck, 0), einstand, einstand_offen: einstand == null, erloes_offen: abg.some(a => a.netto == null),
    einstand_quelle: 'marktwert', gebuehren: 0, steuern: 0, abgaenge, ertraege: ert.map(e => ({ buchung_id: ++nr, datum: TAGE[e.i], typ: 'dividende', brutto: e.netto, netto: e.netto })) };
}
// Kurse wechseln am 19.07.2024 (Tag 200); D hat keinen Kurs. Index 100 → 110
const KURSE = { A: [10, 12], B: [50, 40], C: [20, 30] };
const depot = (tranchen, mehr = {}) => kurseErgaenzen({ tage: TAGE, stand: STAND, tranchen, papiere: {}, index: { I: TAGE.map((_, i) => i < 200 ? 100 : 110) },
  kurse: Object.fromEntries(Object.entries(KURSE).map(([k, [a, b]]) => [k, TAGE.map((_, i) => i < 200 ? a : b)])), ...mehr });
// A: 100 Stück für 1.000 €; B: 10 Stück für 500 €; C: 50 Stück eingeliefert, Kaufpreis fehlt (oder 900 €)
const DREI = preis => [tr('A', 0, 100, 1000), tr('B', 100, 10, 500), tr('C', 50, 50, preis, { herkunft: 'einlieferung' })];
function rechne(D, zr = { von: null, bis: STAND }) {
  const E = DepotEngine(D), opt = { ...zr, steuer: true, div: true, index: 'I' }, { rs, offen } = berechne(E, D, opt), os = offeneRechnen(E, offen, opt), ts = rs.map(r => r.t);
  const z = kopfzahlen(E, ts, zr, 'I'), v = verlaufGesamt(E, ts, os.map(r => r.t), opt);
  nah(z.wert - z.anfang - z.netto, z.gewinn, 'Gleichung für den Teil mit Kaufpreis');
  return { E, rs, os, z, v, opt, depotwert: z.wert + offenerWert(os), am: i => { const j = i - v.i0; return [v.wert[j], v.mit[j], z.amTag([TAGE[i]])[0]]; } };
}

test('Drei Papiere, eines ohne Kaufpreis: Wert vollständig, Gewinn über die beiden anderen', () => {
  const { E, rs, os, z, depotwert, am } = rechne(depot(DREI(null)));
  nah(depotwert, 3100, 'Depotwert 100 × 12 + 10 × 40 + 50 × 30');
  nah(z.wert, 1600, 'davon mit Kaufpreis'); nah(z.netto, 1500, 'netto eingezahlt'); nah(z.gewinn, 100, 'Gewinn');
  nah(z.g.rendite, 100 / 1500, 'Rendite');
  const gi = ggIndex(gruppe(E, z.rs));
  nah(gi.diff, 100 - 150, 'ggü. Index: 1.500 € wären 1.650 €'); nah(z.wert - gi.diff, 1650, 'im Index');
  // Tag 60: A 1.000 + C 1.000; Tag 300: alles zu den neuen Kursen. [Depotwert, davon mit Kaufpreis, netto eingezahlt]
  assert.deepEqual(am(60), [2000, 1000, 1000]); assert.deepEqual(am(300), [3100, 1600, 1500]);
  assert.deepEqual(offenePapiere(os), [{ isin: 'C', stueck: 50, kaufpreis: true, erloes: false, ids: [os[0].t.id], ohneWert: 0 }]);
  assert.equal(rs.length, 2);
});

test('Kaufpreis nachgetragen: der Depotwert springt an keinem Tag, die übrigen Zahlen wachsen um das Papier', () => {
  const vor = rechne(depot(DREI(null))), nach = rechne(depot(DREI(900)));
  nah(nach.depotwert, vor.depotwert, 'Depotwert'); nah(nach.z.wert, 3100, 'alles mit Kaufpreis'); assert.deepEqual(nach.os, []);
  assert.deepEqual(Array.from(nach.v.wert), Array.from(vor.v.wert)); assert.deepEqual(Array.from(nach.v.mit), Array.from(nach.v.wert));
  nah(nach.z.netto, 1500 + 900, 'netto eingezahlt'); nah(nach.z.gewinn, 100 + 600, 'Gewinn: C 1.500 − 900');
  nah(nach.z.g.rendite, 700 / 2400, 'Rendite'); nah(ggIndex(gruppe(nach.E, nach.z.rs)).diff, 700 - 240, 'ggü. Index');
});

test('Das älteste Papier ist das ohne Kaufpreis: der Verlauf beginnt mit ihm, der Teil mit Kaufpreis bei 0', () => {
  const { am, v } = rechne(depot([tr('C', 0, 50, null), tr('A', 100, 100, 1000)]));
  assert.equal(v.i0, 0); assert.deepEqual(am(50), [1000, 0, 0]); assert.deepEqual(am(100), [2000, 1000, 1000]);
});

test('Weder Kaufpreis noch Kurs: zählt nirgends mit 0, sondern steht als fehlend da', () => {
  const { os, depotwert, z, am } = rechne(depot([...DREI(900), tr('D', 60, 7, null)]));
  nah(depotwert, 3100, 'Depotwert'); nah(z.gewinn, 700, 'Gewinn'); nah(am(300)[0], 3100, 'Verlauf');
  assert.deepEqual(offenePapiere(os).map(p => [p.isin, p.stueck, p.ohneWert]), [['D', 7, 7]]);
});

test('Dasselbe Papier mit und ohne Kaufpreis: ohne Kurs zählt nur der bekannte Kaufpreis', () => {
  const { depotwert, am } = rechne(depot([tr('D', 0, 10, 300), tr('D', 10, 7, null)]));
  nah(depotwert, 300, 'Depotwert'); nah(am(300)[0], 300, 'Verlauf');
});

test('Papier ohne Kaufpreis ganz verkauft: kein Wert, im Gewinn genannt, in späteren Zeiträumen kein Thema', () => {
  const D = depot([tr('A', 0, 100, 1000), tr('C', 50, 50, null, { abg: [{ i: 250, stueck: 50, netto: 1500 }] })]);
  const { os, depotwert, z, am } = rechne(D);
  nah(depotwert, 1200, 'Depotwert'); nah(z.gewinn, 200, 'Gewinn ohne C'); nah(z.netto, 1000, 'netto ohne den Erlös von C');
  nah(am(240)[0], 1200 + 1500, 'Verlauf vor dem Verkauf'); nah(am(250)[0], 1200, 'danach');
  assert.deepEqual(offenePapiere(os).map(p => [p.stueck, p.ohneWert]), [[50, 0]]);
  assert.deepEqual(rechne(D, { von: '2025-01-01', bis: STAND }).os, [], '2025 war es schon weg');
});

test('Teilverkauf und Zeitraum: gehaltene Stücke zum Kurs am Ende', () => {
  const D = depot([tr('A', 0, 100, 1000), tr('C', 50, 50, null, { abg: [{ i: 250, stueck: 20, netto: 600 }] })]);
  nah(rechne(D).depotwert, 1200 + 30 * 30, 'heute'); nah(rechne(D, { von: null, bis: TAGE[150] }).depotwert, 1000 + 50 * 20, 'Tag 150');
  nah(rechne(D, { von: TAGE[220], bis: TAGE[240] }).depotwert, 1200 + 1500, 'Tag 240');
});

test('Übertrag zwischen eigenen Depots: Eingang ohne Kaufpreis, der Depotwert bleibt', () => {
  const ts = [tr('A', 0, 100, 1000, { abg: [{ i: 300, stueck: 100, netto: 1200, art: 'auslieferung' }] }), tr('A', 300, 100, null, { depot: 'd2', herkunft: 'einlieferung' })];
  const { depotwert, z, am } = rechne(depot(ts));
  nah(depotwert, 1200, 'Depotwert'); nah(am(299)[0], 1200, 'Tag davor'); nah(am(300)[0], 1200, 'am Tag des Übertrags');
  nah(z.wert, 0, 'davon mit Kaufpreis'); nah(z.netto, -200, '1.000 hinein, 1.200 hinaus'); nah(z.gewinn, 200, 'Gewinn');
  ts[1] = { ...ts[1], einstand: 1200, einstand_offen: false };
  const nach = rechne(depot(ts)); nah(nach.depotwert, 1200, 'mit Kaufpreis'); nah(nach.z.netto, 1000, 'weder Ein- noch Auszahlung'); nah(nach.z.gewinn, 200, 'Gewinn');
});

test('Erlös offen: der gehaltene Rest zählt im Depotwert, genannt als fehlender Erlös', () => {
  const { depotwert, os, z } = rechne(depot([tr('A', 0, 100, 1000), tr('C', 50, 50, 900, { abg: [{ i: 250, stueck: 20, netto: null, art: 'auslieferung' }] })]));
  nah(depotwert, 1200 + 900, 'Depotwert'); nah(z.gewinn, 200, 'Gewinn');
  assert.deepEqual(offenePapiere(os).map(p => [p.kaufpreis, p.erloes]), [[false, true]]);
});

test('Filter und Erträge gelten auch für Papiere ohne Kaufpreis; Dividenden brauchen ihn nicht', () => {
  const D = depot([tr('A', 0, 100, 1000, { ert: [{ i: 60, netto: 5 }] }), tr('C', 50, 50, null, { ert: [{ i: 70, netto: 8 }] })]), { rs, os, z } = rechne(D);
  const P = isin => ({ isin, land: isin === 'C' ? 'DE' : 'US' });
  assert.equal(filtere(os, { land: ['DE'] }, '', P).length, 1); assert.equal(filtere(os, { land: ['US'] }, '', P).length, 0);
  assert.equal(filtere(os, { einstand: ['offen'] }, '', P).length, 1); assert.equal(filtere(os, { einstand: ['geschaetzt'] }, '', P).length, 0);
  nah(ertragJahre([...rs, ...os])[0][1].n, 13, 'Erträge'); nah(z.teile.ertraege, 5, 'im Gewinn nur A');
});

test('Netto eingezahlt laut Kontoauszügen gilt erst mit dem Kaufpreis; vorher bleibt es ganz bei der Schätzung', () => {
  // 1.600 € eingezahlt, A und B gekauft, 100 € Guthaben; C zählt mit seinem Kaufpreis von 900 € als Effekteneingang
  const fluss = stufen => ({ kontofluss: { d1: { stufen, guthaben: [[TAGE[0], 600], [TAGE[100], 100]], guthaben_vor: [0], vollstaendig: [[null, STAND]], luecken: [], vorschlaege: [] } } });
  const vorD = depot(DREI(null), fluss([[TAGE[0], 1600]])), vor = rechne(vorD);
  assert.deepEqual(kontozahlen(vor.z, vorD, vor.opt, { offen: vor.os }), { gilt: false, grund: 'offen', fehlt: [] });
  const nachD = depot(DREI(900), fluss([[TAGE[0], 1600], [TAGE[50], 2500]])), nach = rechne(nachD), k = kontozahlen(nach.z, nachD, nach.opt, { offen: nach.os });
  nah(k.netto, 2500, 'netto'); nah(k.wert, 3200, 'Depotwert und Guthaben'); nah(k.gewinn, 700, 'Gewinn'); nah(k.wert - k.guthaben, vor.depotwert, 'Depotwert wie vorher');
});

test('Rendite je Kalenderjahr rechnet ohne das Papier', () => {
  const mit = depot(DREI(null)), ohne = depot(DREI(null).slice(0, 2)), j = D => { const r = rechne(D); return jahresRenditen(r.E, r.rs.map(x => x.t), { von: null, bis: STAND }, STAND).jahre.map(x => x.rendite); };
  assert.deepEqual(j(mit), j(ohne));
});
