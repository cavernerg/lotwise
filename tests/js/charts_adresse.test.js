// Seite „Charts“: ihre Schlüssel in der Adresse und die Merkmale „Region“ und „Papier“ zum Filtern und Zusammenlegen.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DIM, DIMS, filtere, linienVon } from '../../oberflaeche/js/rechnen.js';
import { T } from '../../oberflaeche/js/texte.js';
import { S, STD, adresse, filterLesen, lesen, seitenLink, wahlLesen, wahlText } from '../../oberflaeche/js/zustand.js';

const auf = hash => { globalThis.location = { hash }; lesen(); };

test('neue Schlüssel: Vorgaben stehen nicht in der Adresse, Gewähltes übersteht Lesen und Schreiben', () => {
  assert.deepEqual([STD.li, STD.ma, STD.wa, STD.hl], ['papier', '', '', '']);
  auf('#/charts/vergleich');
  assert.equal(adresse(), '#/charts/vergleich');
  const h = '#/charts/vergleich?li=land&ma=eur&wa=USA,Japan&hl=USA';
  auf(h);
  assert.equal(adresse(), h);
});

test('ein Seitenwechsel behält Einteilung und Euro, nicht die Wahl der Linien', () => {
  auf('#/charts/vergleich?zr=1j&li=land&ma=eur&wa=USA&hl=USA');
  assert.equal(seitenLink('charts'), '#/charts?zr=1j&li=land&ma=eur');
});

test('angehakte Linien: Vorgabe, keine und Namen mit Sonderzeichen', () => {
  for (const wahl of [null, [], ['ZZ00NORD0002'], ['Öl, Gas; Kohle', 'a:b & 50 %', '–', '-'], ['-'], [',']]) {
    auf('#/charts/vergleich');
    auf(adresse('charts', 'vergleich', { wa: wahlText(wahl) }));
    assert.deepEqual(wahlLesen(), wahl);
  }
});

test('eine verstümmelte Adresse kostet nur die kaputte Angabe', () => {
  auf('#/charts/vergleich?wa=%25e0,USA&hl=%25e0&f=land:%25e0,Japan;region:%25');
  assert.deepEqual([wahlLesen(), filterLesen()], [['USA'], { land: ['Japan'] }]);
  auf('#/charts/%e0?wa=%25');
  assert.deepEqual([wahlLesen(), adresse()], [[], '#/charts?wa=%25']);
});

const PAPIERE = { A: { name: 'Nordlicht Energie AG', isin: 'A', region: 'Europa' }, B: { name: 'Kranich Logistik AG', isin: 'B', region: null } };
const P = isin => PAPIERE[isin], r = (id, isin, wert) => ({ t: { id, isin, datum: '2024-01-02' }, wert });

test('Region und Papier: Region null heißt „ohne Angabe“, beide lassen sich filtern', () => {
  const rs = [r(1, 'A', 10), r(2, 'B', 30), r(3, 'A', 5)], ids = f => filtere(rs, f, '', P).map(x => x.t.id);
  assert.equal(DIM.region(rs[0], P), 'Europa');
  assert.equal(DIM.region(rs[1], P), '–');
  assert.deepEqual(ids({ region: ['Europa'] }), [1, 3]);
  assert.deepEqual(ids({ region: ['–'] }), [2]);
  assert.deepEqual(ids({ papier: ['B'] }), [2]);
  assert.deepEqual(ids({ region: ['Europa'], papier: ['B'] }), []);
  assert.deepEqual(linienVon(rs, [], 'region', P).map(l => [l.schluessel, l.wert]), [['–', 30], ['Europa', 15]]);
});

test('jedes Merkmal hat ein Wort, jede Einteilung der Linien auch', () => {
  assert.deepEqual(DIMS.map(([k]) => k).filter(k => !T.dim[k]), []);
  assert.deepEqual(Object.keys(T.charts.vergleich.je).filter(k => k !== 'kauf' && !DIM[k]), []);
});

test('eine unbekannte Angabe mit festen Werten gilt als nicht gemacht, jede bekannte bleibt', () => {
  auf('#/uebersicht?auf=constructor&t=foo&g=__proto__&constructor=1');
  assert.deepEqual([S.auf, S.t, S.g, Object.hasOwn(S, 'constructor')], ['land', 'pruefen', 'papier', false]);
  auf('#/belege?t=alle&st=toString');
  assert.deepEqual([S.t, S.st], ['alle', 'alle']);
  auf('#/belege?t=bank&st=abw&f=depot:eigen');          // aus einer Adresse von früher: Nur die Liste aller Belege kennt feste Werte
  assert.equal(adresse(), '#/belege?f=depot:eigen&t=bank&st=abw');
  for (const g of ['kauf', ...Object.keys(DIM)]) { auf('#/kaeufe?g=' + g); assert.equal(S.g, g); }
  for (const x of [...Object.keys(T.ueb.aufWahl), 'art', 'region', 'waehrung']) { assert.ok(T.dim[x]); auf('#/uebersicht?auf=' + x); assert.equal(S.auf, x); }
  for (const x of Object.keys(T.belege.filter)) { auf('#/belege?t=alle&st=' + x); assert.deepEqual([S.t, S.st], ['alle', x]); }
  auf('#/kaeufe?g=foo&q=Nord');                        // wie ohne g: Mit einer Suche sind einzelne Käufe gemeint
  assert.equal(S.g, 'kauf');
});
