// Rechenkern (engine.js) und seine Anwendung (rechnen.js) gegen die Python-Referenz aus dem Musterdepot.
import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { OBERFLAECHE, referenz } from './helfer.js';
import { DepotEngine } from '../../oberflaeche/js/engine.js';
import { berechne, gezaehlt, kurseErgaenzen } from '../../oberflaeche/js/rechnen.js';

const R = referenz(), D = R.fifo, S = R.soll;
const E = DepotEngine(D);
const opt = (steuer, z = { von: null, bis: D.stand }) => ({ von: z.von, bis: z.bis, steuer, div: true, index: null });
const nah = (ist, soll, tol, was) => assert.ok(Math.abs(ist - soll) <= tol + 1e-9, `${was}: ${ist} statt ${soll}`);
function wieReferenz(g, soll, was) {
  nah(g.einsatz, soll.einsatz, 0.02, was + ' einsatz');
  nah(g.gewinn, soll.gewinn, 0.02, was + ' gewinn');
  nah(g.rendite * 100, soll.rendite, 0.02, was + ' rendite');
  const pa = E.pa(g);
  if (soll.pa == null) assert.equal(pa, null, was + ' pa');
  else nah(pa, soll.pa, 1e-4, was + ' pa');
}

test('engine.js: der Rechenkern zwischen den Marken ist unverändert (Prüfwert)', () => {
  const s = fs.readFileSync(path.join(OBERFLAECHE, 'js', 'engine.js'), 'utf8').replace(/\r\n/g, '\n');
  const m = s.match(/\/\/ ==ENGINE START==\n([\s\S]*?)\/\/ ==ENGINE END==/);
  assert.ok(m, 'Marken fehlen');
  assert.equal(crypto.createHash('sha256').update(m[1]).digest('hex'), 'f6a131e39881645a90ad294fd71cd2f8f972b7547a28cb80f9d2e4c1d4537715');
});

for (const [steuer, s] of [[false, 'vor'], [true, 'nach']]) {
  test(`jede Tranche seit Kauf, ${s} Steuern`, () => {
    const ids = Object.keys(S.tranchen[s]);
    assert.ok(ids.length > 20);
    for (const id of ids) {
      const t = D.tranchen.find(x => String(x.id) === id);
      wieReferenz(E.tranche(t, opt(steuer)), S.tranchen[s][id], 'Tranche ' + id);
    }
  });
  test(`jedes Papier und das Depot seit Kauf, ${s} Steuern`, () => {
    const { rs } = berechne(E, D, opt(steuer));
    for (const [isin, soll] of Object.entries(S.papiere[s])) wieReferenz(E.gruppe(rs.filter(r => r.t.isin === isin)), soll, isin);
    wieReferenz(E.gruppe(rs), S.depot[s], 'Depot');
  });
  test(`Kalenderjahre wie Referenz und zusammen gleich seit Kauf, ${s} Steuern`, () => {
    let summe = 0;
    for (const [j, soll] of Object.entries(S.jahre[s])) {
      const { rs } = berechne(E, D, opt(steuer, E.zeitraum('j' + j)));
      const g = E.gruppe(rs).gewinn;
      nah(g, soll, 0.02, 'Jahr ' + j);
      summe += g;
    }
    nah(summe, E.gruppe(berechne(E, D, opt(steuer)).rs).gewinn, 0.05, 'Summe der Jahre');
  });
}

test('Tranche mit offenem Einstand bleibt aus Summen heraus und wird als offen geführt', () => {
  assert.deepEqual(S.offen.length > 0, true);
  const { rs, offen } = berechne(E, D, opt(false));
  for (const id of S.offen) {
    assert.ok(!rs.some(r => r.t.id === id), 'gerechnet: ' + id);
    assert.ok(offen.some(t => t.id === id), 'nicht als offen geführt: ' + id);
  }
  assert.equal(gezaehlt({ einstand: null, einstand_offen: true }), false);
  assert.equal(gezaehlt({ einstand: 5, erloes_offen: true }), false);
  assert.equal(gezaehlt({ einstand: 5, einstand_offen: false, erloes_offen: false }), true);
});

test('Kurs fehlt am Eingangstag und für immer: Depotgewinn steigt nicht um den ganzen Wert', () => {
  const isin = 'ZZ00WELT0001';
  const zusatz = { ...D.tranchen.find(t => t.isin === isin && t.rest > 0), id: 9999, datum: '2016-01-04', einstand: null, einstand_offen: true, stueck: 1000, rest: 1000, abgaenge: [], ertraege: [] };
  const Dneu = { ...D, tranchen: [...D.tranchen, zusatz] }, Eneu = DepotEngine(Dneu);
  const vorher = E.gruppe(berechne(E, D, opt(false)).rs), nachher = Eneu.gruppe(berechne(Eneu, Dneu, opt(false)).rs);
  assert.equal(nachher.gewinn, vorher.gewinn);
  assert.equal(nachher.wert, vorher.wert);
  const v = Eneu.verlauf(berechne(Eneu, Dneu, opt(false)).rs.map(r => r.t), opt(false));
  assert.ok(v.wert.every(Number.isFinite), 'Verlauf ohne NaN');
});

test('Erlös offen: Tranche bleibt heraus', () => {
  const t = { ...D.tranchen.find(x => x.rest > 0 && x.abgaenge.length), erloes_offen: true };
  const Dneu = { ...D, tranchen: D.tranchen.map(x => x.id === t.id ? t : x) }, Eneu = DepotEngine(Dneu);
  const { rs, offen } = berechne(Eneu, Dneu, opt(false));
  assert.ok(!rs.some(r => r.t.id === t.id) && offen.some(x => x.id === t.id));
});

test('Verbrauchsfolge: je Papier gleiche Zahlungen und gleiche Rendite seit Kauf in allen drei Folgen', () => {
  const je = {};
  for (const f of ['fifo', 'lifo', 'anteilig']) {
    const Df = R[f], Ef = DepotEngine(Df);
    assert.equal(Df.folge, f);
    for (const steuer of [false, true]) {
      const { rs } = berechne(Ef, Df, opt(steuer));
      for (const isin of new Set(rs.map(r => r.t.isin))) {
        const g = Ef.gruppe(rs.filter(r => r.t.isin === isin));
        const k = isin + steuer;
        const ist = { gewinn: g.gewinn, einsatz: g.einsatz, pa: Ef.pa(g) };
        if (!je[k]) je[k] = ist;
        else {
          nah(ist.einsatz, je[k].einsatz, 0.01, f + ' ' + k + ' einsatz');
          nah(ist.gewinn, je[k].gewinn, 0.01, f + ' ' + k + ' gewinn');
          if (je[k].pa != null) nah(ist.pa, je[k].pa, 1e-6, f + ' ' + k + ' pa');
        }
      }
    }
  }
});

// Ein gehaltenes Papier, nur seine Tranchen (für Verlauf ohne fremde Papiere)
const gehalten = D.tranchen.find(t => t.rest > 0 && D.kurse[t.isin] && D.kurse[t.isin].some(v => v != null)).isin;
const nurDiese = Dx => Dx.tranchen.filter(t => t.isin === gehalten && gezaehlt(t));

test('Papier mit Tranche, ohne Reihe: Verlauf und Summen zum Einstand statt Abbruch', () => {
  for (const reihe of ['fehlt', 'nur null']) {
    const kurse = { ...D.kurse };
    if (reihe === 'fehlt') delete kurse[gehalten]; else kurse[gehalten] = D.kurse[gehalten].map(() => null);
    const Dneu = kurseErgaenzen({ ...D, kurse }), Eneu = DepotEngine(Dneu);
    const v = Eneu.verlauf(nurDiese(Dneu), opt(false));
    assert.ok(v && v.wert.length > 0, reihe);
    for (let i = 0; i < v.wert.length; i++) nah(v.wert[i], v.kapital[i], 0.01, reihe + ' Tag ' + i);
    const alle = Eneu.verlauf(berechne(Eneu, Dneu, opt(false)).rs.map(r => r.t), opt(false));
    assert.ok(alle.wert.every(Number.isFinite), reihe + ': Verlauf ohne NaN');
    const r = Eneu.tranche(nurDiese(Dneu).find(t => t.rest > 0), opt(false));
    assert.equal(r.kursEnde, null); assert.ok(r.schaetz, reihe + ': zum Einstand bewertet');
  }
});

test('Reihe beginnt nach dem Kauf: vorher Einstand, danach Kurs', () => {
  const erster = nurDiese(D).reduce((a, t) => t.datum < a ? t.datum : a, '9999');
  const ab = E.tagDecke(erster) + 40, kurse = { ...D.kurse, [gehalten]: D.kurse[gehalten].map((k, i) => i < ab ? null : k) };
  const Dneu = kurseErgaenzen({ ...D, kurse }), Eneu = DepotEngine(Dneu);
  const v = Eneu.verlauf(nurDiese(Dneu), opt(false)), w = E.verlauf(nurDiese(D), opt(false));
  assert.equal(v.i0, w.i0);
  for (let i = v.i0; i <= v.iEnd; i++) {
    if (i < ab) nah(v.wert[i - v.i0], v.kapital[i - v.i0], 0.01, 'vor der Reihe, Tag ' + i);
    else nah(v.wert[i - v.i0], w.wert[i - w.i0], 0.01, 'mit Reihe, Tag ' + i);
  }
});

test('kurseErgaenzen: fehlende Teile werden leer, vorhandene bleiben', () => {
  const x = kurseErgaenzen({ tage: ['2026-01-02', '2026-01-05'], tranchen: [{ isin: 'ZZ00LEER0000' }], kurse: { A: [1, 2] } });
  assert.deepEqual(x.kurse, { A: [1, 2], ZZ00LEER0000: [null, null] });
  assert.deepEqual([x.index, x.kursstand, x.splits, x.papiere], [{}, {}, {}, {}]);
});
