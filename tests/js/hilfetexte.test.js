// Was in Gewinn, Indexvergleich und Kaufpreis steckt und was nicht, steht dort, wo die Zahl erklärt wird.
import test from 'node:test';
import assert from 'node:assert/strict';
import { T } from '../../oberflaeche/js/texte.js';

const enthaelt = (text, satz) => assert.ok(text.includes(satz), `„${satz}“ fehlt in: ${text}`);

test('Gewinn: Steuer auf Kursgewinne gehaltener Papiere ist noch nicht abgezogen', () => {
  for (const t of [T.erkl.gewinn, T.erkl.gewinnZr, T.erkl.gewinnKonto])
    enthaelt(t, 'Abgezogen sind nur bereits einbehaltene Steuern. Auf Kursgewinne gehaltener Papiere kann beim Verkauf noch Steuer anfallen.');
  assert.ok(!T.ueb.immerEcht.includes('wirklich geflossen'));
  enthaelt(T.ueb.immerEchtErkl, 'bereits einbehaltene');
});

test('Index: ohne Steuern und Kosten gerechnet', () => {
  for (const t of [T.erkl.index, T.erkl.sp.idx]) enthaelt(t, 'Der Index ist ohne Steuern und Kosten gerechnet');
});

test('Kaufpreis: mit Gebühren und gezahlten Stückzinsen', () => enthaelt(T.erkl.sp.einsatz, 'Kaufpreis mit Gebühren und gezahlten Stückzinsen'));
