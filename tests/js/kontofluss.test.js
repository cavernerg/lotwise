// Netto eingezahlt laut Kontoauszügen (rechnen.js: kontozahlen) aus `kontofluss` der Depotantwort. Alle Sollzahlen von Hand
// gerechnet. Die Zahl aus den Auszügen gilt ganz oder gar nicht: fehlt etwas, kommt nur, was fehlt, nie eine halbe Zahl.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { kontozahlen, kopfzahlen, kurseErgaenzen, lueckenGruppen, ohnePapier } from '../../oberflaeche/js/rechnen.js';

const nah = (ist, soll, was, tol = 0.005) => assert.ok(Math.abs(ist - soll) <= tol, `${was}: ${ist} statt ${soll}`);
const TAGE = Array.from({ length: 900 }, (_, i) => new Date(Date.UTC(2024, 0, 1 + i)).toISOString().slice(0, 10)), STAND = TAGE.at(-1);
let nr = 0;
const tranche = (depot, datum, stueck, einstand, { herkunft = 'kauf', abgaenge = [], ertraege = [] } = {}) => ({ id: ++nr, depot, isin: 'A', datum, herkunft, stueck,
  rest: stueck - abgaenge.reduce((s, a) => s + a.stueck, 0), einstand, einstand_offen: false, erloes_offen: false, gebuehren: 0, steuern: 0,
  abgaenge: abgaenge.map(a => ({ buchung_id: ++nr, art: 'verkauf', brutto: a.netto, gebuehren: 0, steuern: 0, ...a })), ertraege: ertraege.map(e => ({ buchung_id: ++nr, typ: 'dividende', brutto: e.netto, ...e })) });
// Kurs 10 bis 18.07.2024, danach 12
const depot = (tranchen, kontofluss) => kurseErgaenzen({ tage: TAGE, stand: STAND, tranchen, kontofluss, kurse: { A: TAGE.map((_, i) => i < 200 ? 10 : 12) }, papiere: {}, index: {} });
const flussVon = o => ({ stufen: [], guthaben: [], guthaben_vor: [0], vollstaendig: [[null, STAND]], luecken: [], vorschlaege: [], ...o });
function rechne(D, zr = 'seit', { depots = null, offen = [], teilmenge = false } = {}) {
  const E = DepotEngine(D), ZR = E.zeitraum(zr), ts = D.tranchen.filter(t => !depots || depots.includes(t.depot));
  const z = kopfzahlen(E, ts, ZR, null, ohnePapier(D, ZR, depots));
  return { z, k: kontozahlen(z, D, ZR, { depots, offen, teilmenge }) };
}
// 1.500 € eingezahlt, 1.000 € angelegt, 40 € Dividende, 3 € Zinsen, 200 € abgehoben, 100 € eingezahlt
const KAUF = () => tranche('eigen', '2024-01-11', 100, 1000, { ertraege: [{ datum: '2025-02-01', netto: 40 }] });
const FLUSS = o => flussVon({ stufen: [['2024-01-05', 1500], ['2025-03-01', 1300], ['2026-01-20', 1400]],
  guthaben: [['2024-01-05', 1500], ['2024-01-11', 500], ['2024-12-31', 503], ['2025-02-01', 543], ['2025-03-01', 343], ['2026-01-20', 443]], ...o });

test('Handrechnung je Zeitraum: Gewinn = Ende − Anfang − netto, mit Guthaben', () => {
  const D = depot([KAUF()], { eigen: FLUSS() });
  //                  Anfang  netto  Ende  Gewinn  davon nur auf dem Bankkonto
  const soll = { seit: [0, 1400, 1643, 243, 3], j2024: [0, 1500, 1703, 203, 3], j2025: [1703, -200, 1543, 40, 0], lj: [1543, 100, 1643, 0, 0], '1j': [1543, 100, 1643, 0, 0] };
  for (const [zr, [anfang, netto, wert, gewinn, bank]] of Object.entries(soll)) {
    const { z, k } = rechne(D, zr);
    assert.equal(k.gilt, true, zr);
    nah(k.anfang, anfang, zr + ' Anfang'); nah(k.netto, netto, zr + ' netto'); nah(k.wert, wert, zr + ' Ende'); nah(k.gewinn, gewinn, zr + ' Gewinn');
    nah(k.bank, bank, zr + ' Zinsen'); nah(k.guthaben, k.wert - z.wert, zr + ' Guthaben');
    nah(Object.values(z.teile).reduce((a, b) => a + b, 0) + k.bank, k.gewinn, zr + ' Teile');
  }
});

test('Steuererstattung ohne Papier: eigene Zeile, mit Kontoauszügen nicht noch einmal unter den Bankkonten', () => {
  // Kauf 1.000 €, Verkauf 1.100 € abzüglich 26,38 € Steuer, Erstattung 26,38 €: 100 € Gewinn, eingezahlt 1.000 €, Guthaben 1.100 €
  const t = tranche('eigen', '2024-01-11', 100, 1000, { abgaenge: [{ datum: '2025-02-01', stueck: 100, brutto: 1100, netto: 1073.62, steuern: 26.38 }] });
  const D = { ...depot([t], { eigen: flussVon({ stufen: [['2024-01-05', 1000]], guthaben: [['2024-01-05', 1000], ['2024-01-11', 0], ['2025-02-01', 1073.62], ['2025-03-03', 1100]] }) }),
    ohne_papier: [{ buchung_id: 900, depot: 'eigen', datum: '2025-03-03', unterart: 'steuererstattung_wertpapier', betrag: 26.38 }, { buchung_id: 901, depot: 'zwei', datum: '2025-03-03', unterart: 'depotentgelt', betrag: -5 }] };
  const { z, k } = rechne(D, 'seit', { depots: ['eigen'] });
  nah(z.gewinn, 100, 'Gewinn geschätzt'); nah(z.teile.ohne, 26.38, 'eigene Zeile'); nah(z.wert - z.anfang - z.netto, z.gewinn, 'Wert − netto');
  assert.equal(k.gilt, true); nah(k.gewinn, 100, 'Gewinn laut Konto'); nah(k.bank, 0, 'Bankkonten: nichts doppelt');
  nah(Object.values(z.teile).reduce((a, b) => a + b, 0) + k.bank, 100, 'Teile');
  nah(rechne(D, 'j2024', { depots: ['eigen'] }).z.gewinn, 0 + 200, '2024 ohne die Erstattung');
  nah(rechne(D, 'seit').z.gewinn, 95, 'beide Depots');
});

test('Verlauf: Linie und Guthaben je Tag, am Ende gleich der Kopfzahl', () => {
  const D = depot([KAUF()], { eigen: FLUSS() }), an = d => TAGE.indexOf(d);
  const { k } = rechne(D), linie = k.amTag(TAGE), geld = k.guthabenAmTag(TAGE);
  nah(linie[an('2024-01-04')], 0, 'vor der Einzahlung'); nah(linie[an('2024-01-05')], 1500, 'eingezahlt'); nah(linie.at(-1), 1400, 'Ende');
  nah(geld[an('2024-01-11')], 500, 'nach dem Kauf'); nah(geld.at(-1), 443, 'Guthaben am Ende');
  const j = rechne(D, 'j2025').k, tage = TAGE.filter(t => t.startsWith('2025'));
  nah(j.amTag(tage)[0], 1703, 'beginnt mit Depotwert und Guthaben'); nah(j.amTag(tage).at(-1), 1503, 'Anfang + netto');
});

test('Lücke im Zeitraum: keine Zahl aus den Auszügen, dafür genau was fehlt; Zeiträume ohne die Lücke gelten weiter', () => {
  const mai = { konto: '…03', waehrung: 'EUR', von: '2025-05-01', bis: '2025-05-31', grund: 'auszug' }, ende = { ...mai, von: '2026-06-01', bis: null };
  const D = depot([KAUF()], { eigen: FLUSS({ vollstaendig: [[null, '2025-04-30'], ['2025-06-01', '2026-05-31']], guthaben_vor: [0, 343], luecken: [mai, ende] }) });
  assert.deepEqual(rechne(D, 'j2025').k, { gilt: false, grund: 'luecke', fehlt: [mai] });
  assert.deepEqual(rechne(D, 'seit').k, { gilt: false, grund: 'luecke', fehlt: [mai, ende] });
  assert.deepEqual(rechne(D, 'lj').k.fehlt, [ende]);
  nah(rechne(D, 'j2024').k.netto, 1500, '2024 bleibt genau');
  nah(rechne(D, 'j2025').z.netto, -40, 'die Schätzung ist davon unberührt');
});

test('Ungültiger Zeitraum ohne passende Lücke in der Antwort: trotzdem keine Zahl', () => {
  assert.deepEqual(rechne(depot([KAUF()], { eigen: FLUSS({ vollstaendig: [] }), zwei: flussVon() })).k, { gilt: false, grund: 'luecke', fehlt: [] });
});

test('Saldo vor dem ersten Auszug ist Guthaben zu Beginn, keine Einzahlung', () => {
  const davor = { konto: '…03', waehrung: 'EUR', von: null, bis: '2024-01-02', grund: 'auszug' };
  const f = flussVon({ stufen: [['2024-01-05', 800]], guthaben: [['2024-01-05', 1500], ['2024-01-11', 500]], guthaben_vor: [700], vollstaendig: [['2024-01-03', STAND]], luecken: [davor] });
  const { k } = rechne(depot([tranche('eigen', '2024-01-11', 100, 1000)], { eigen: f }));
  nah(k.anfang, 700, 'Anfang'); nah(k.netto, 800, 'netto'); nah(k.gewinn, 1200 + 500 - 700 - 800, 'Gewinn');
  const frueher = rechne(depot([tranche('eigen', '2024-01-02', 100, 1000)], { eigen: f })).k;     // Kauf vor dem ersten Auszug: seine Zahlung ist unbekannt
  assert.deepEqual(frueher, { gilt: false, grund: 'luecke', fehlt: [davor] });
});

test('Zwei Depots: „alle“ ist die Summe; fehlt eines, gibt es keine Teilsumme; ein Depot allein gilt für sich', () => {
  const zwei = o => flussVon({ stufen: [['2024-02-01', 300]], guthaben: [['2024-02-01', 300]], ...o });
  const eigen = FLUSS({ stufen: [['2024-01-05', 1500], ['2024-02-01', 1200], ['2025-03-01', 1000], ['2026-01-20', 1100]] });       // 300 € hinüber
  const { k } = rechne(depot([KAUF()], { eigen, zwei: zwei() }));
  nah(k.netto, 1400, 'die Umbuchung hebt sich auf');
  const fehlt = { konto: '…08', waehrung: 'EUR', von: null, bis: null, grund: 'ausgeblendet' };
  const D = depot([KAUF()], { eigen, zwei: zwei({ vollstaendig: [], guthaben_vor: [], guthaben: [], luecken: [fehlt] }) });
  assert.deepEqual(rechne(D).k, { gilt: false, grund: 'luecke', fehlt: [fehlt] });
  nah(rechne(D, 'seit', { depots: ['eigen'] }).k.netto, 1100, 'nur eigen');
});

test('Übertrag zwischen eigenen Depots zählt für „alle“ nicht, auch nicht je Zeitraum', () => {
  const ts = [tranche('eigen', '2024-01-11', 100, 1000, { abgaenge: [{ datum: '2025-01-14', stueck: 100, netto: 1000, art: 'auslieferung', uebertrag: 7, uebertrag_wert: 1000, kaufgebuehren: 0 }] }),
    { ...tranche('zwei', '2025-01-14', 100, 1000, { herkunft: 'einlieferung' }), uebertrag: 7, uebertrag_wert: 1000, seit: '2024-01-11', kaufdatum: '2024-01-11' }];
  const D = depot(ts, { eigen: flussVon({ stufen: [['2024-01-05', 1000], ['2025-01-14', 0]], guthaben: [['2024-01-05', 1000], ['2024-01-11', 0]] }), zwei: flussVon({ stufen: [['2025-01-14', 1000]] }) });
  const { k } = rechne(D);
  nah(k.netto, 1000, 'nur die Einzahlung'); nah(k.gewinn, 200, 'Gewinn = 1.200 − 1.000'); nah(k.amTag(TAGE).at(-1), 1000, 'Verlauf am Ende');
  nah(rechne(D, 'seit', { depots: ['zwei'] }).k.netto, 1000, 'das Zieldepot allein bekommt den Wert');
  // 2025: zu Beginn 1.200 € wert, seither unverändert; das Bankkonto trägt nichts bei, in keinem der Depots
  for (const depots of [null, ['eigen'], ['zwei']]) { const { k: j, z } = rechne(D, 'j2025', { depots }); nah(j.gewinn, 0, depots + ' 2025'); nah(j.bank, 0, depots + ' Bank'); nah(z.gewinn, 0, depots + ' geschätzt'); }
});

test('Teil der Käufe, offener Einstand, kein Bankkonto, ältere Antwort: Schätzung mit ihrem Grund', () => {
  const D = depot([KAUF()], { eigen: FLUSS() });
  assert.deepEqual(rechne(D, 'seit', { teilmenge: true }).k, { gilt: false, grund: 'teilmenge', fehlt: [] });
  assert.deepEqual(rechne(D, 'seit', { offen: [{}] }).k, { gilt: false, grund: 'offen', fehlt: [] });
  const ohne = { konto: null, waehrung: null, von: null, bis: null, grund: 'kein_konto' };
  assert.deepEqual(rechne(depot([KAUF()], { eigen: flussVon({ vollstaendig: [], luecken: [ohne] }) })).k, { gilt: false, grund: 'kein_konto', fehlt: [ohne] });
  assert.deepEqual(rechne(depot([KAUF()], {})).k, { gilt: false, grund: 'unbekannt', fehlt: [] });
  assert.deepEqual(rechne(depot([KAUF()], undefined)).k, { gilt: false, grund: 'unbekannt', fehlt: [] });
});

test('Vorschläge zählen nur im Zeitraum', () => {
  const D = depot([KAUF()], { eigen: FLUSS({ vorschlaege: [['2024-01-05', 2], ['2025-03-01', 3]] }) });
  assert.deepEqual(['seit', 'j2024', 'j2025', 'lj'].map(zr => rechne(D, zr).k.vorschlaege), [5, 2, 3, 0]);
});

test('viele gleichartige Lücken werden eine Angabe mit Zahl und ältestem Tag, wenige bleiben einzeln', () => {
  const auszug = (konto, von) => ({ konto, waehrung: 'EUR', von, bis: null, grund: 'auszug' });
  const buchung = (von, anzahl) => ({ konto: null, waehrung: null, von, bis: von, grund: 'buchung', anzahl });
  const zwei = [auszug('…03', '2026-02-01'), auszug('…04', '2026-03-01')], eine = buchung('2025-04-01', 1);
  assert.deepEqual(lueckenGruppen([...zwei, eine]), [...zwei, eine]);
  // 1 + 2 + 1 = 4 Buchungen an drei Tagen, die älteste steht nicht vorn (zwei Depots hintereinander)
  assert.deepEqual(lueckenGruppen([zwei[0], buchung('2025-04-01', 1), buchung('2025-05-01', 2), zwei[1], buchung('2024-12-30', 1)]),
    [zwei[0], { grund: 'buchung', anzahl: 4, von: '2024-12-30' }, zwei[1]]);
  assert.deepEqual(lueckenGruppen([buchung('2025-05-01', 2)]), [{ grund: 'buchung', anzahl: 2, von: '2025-05-01' }]);
  // ab drei Auszügen; ein offener Anfang hat keinen ältesten Tag
  assert.deepEqual(lueckenGruppen([...zwei, auszug('…05', null)]), [{ grund: 'auszug', anzahl: 3, von: null }]);
});
